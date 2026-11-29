import io
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import soundfile

from . import modelo, texto
from .portal import ErroPortal, Portal, subir

PAUSA_FRASE = 0.28
PAUSA_PARAGRAFO = 0.60
LIMITE_CARACTERES = 220


def log(mensagem):
    print(mensagem, flush=True)


def gerar(kokoro, paragrafos):
    """Gera o áudio e as marcações por frase. Só devolve contagens e tempos, nunca o texto."""
    pronuncias = texto.carregar_pronuncias()
    pedacos, frases, relogio = [], [], 0.0
    for indice, paragrafo in enumerate(paragrafos):
        for inicio, fim, frase in texto.dividir_frases(paragrafo):
            partes = texto.partir_longa(frase, LIMITE_CARACTERES)
            inicio_frase = relogio
            for parte in partes:
                onda = kokoro.sintetizar(texto.normalizar(parte, pronuncias))
                if onda.size:
                    pedacos.append(onda)
                    relogio += onda.size / modelo.TAXA
            if relogio == inicio_frase:
                continue
            frases.append({"paragrafo": indice, "inicio_char": inicio, "fim_char": fim, "inicio": round(inicio_frase, 3), "fim": round(relogio, 3), "texto": frase})
            silencio = PAUSA_PARAGRAFO if (fim >= len(paragrafo.rstrip())) else PAUSA_FRASE
            pedacos.append(np.zeros(int(silencio * modelo.TAXA), dtype=np.float32))
            relogio += silencio
    if not frases:
        raise ValueError("nada para narrar")
    onda = np.concatenate(pedacos)
    memoria = io.BytesIO()
    soundfile.write(memoria, onda, modelo.TAXA, format="MP3")
    return memoria.getvalue(), frases, onda.size / modelo.TAXA


def processar(portal, kokoro, tarefa):
    if tarefa.get("voz") != "pf_dora":
        raise ErroPortal("Voz diferente da Dora aprovada.", "VOZ")
    mp3, frases, duracao = gerar(kokoro, tarefa["paragrafos"])
    marcas = {"versao": 1, "voz": tarefa["voz"], "hash": tarefa["hash"], "noticia_id": tarefa["noticia_id"], "duracao": round(duracao, 3), "sincronizacao": "frase", "frases": frases}
    json_bytes = json.dumps(marcas, ensure_ascii=False).encode("utf-8")
    if not mp3 or not json_bytes or len(mp3) + len(json_bytes) > 50_000_000:
        raise ErroPortal("Arquivos acima da trava; nada foi enviado.", "LIMITE")
    # O tamanho final já é conhecido: o portal mede todos os arquivos e reserva o espaço.
    envio = portal.reservar(tarefa["id"], len(mp3), len(json_bytes), duracao)
    if not envio.get("autorizado") or envio.get("bytes_mp3") != len(mp3) or envio.get("bytes_json") != len(json_bytes):
        raise ErroPortal("Reserva de armazenamento inválida.", "RESERVA")
    subir(envio["envio_mp3"], mp3, "audio/mpeg")
    subir(envio["envio_json"], json_bytes, "application/json")
    portal.concluir(tarefa["id"])
    return len(frases), duracao, len(mp3) + len(json_bytes)


def saida(continuar=False, cadeia=0):
    caminho = os.environ.get("GITHUB_OUTPUT")
    if caminho:
        with open(caminho, "a", encoding="utf-8") as arquivo:
            arquivo.write(f"continuar={'true' if continuar else 'false'}\nproxima_cadeia={cadeia + 1}\n")


def principal():
    saida()
    url, token = os.environ.get("TTS_URL", ""), os.environ.get("TTS_TOKEN", "")
    if not url.startswith("https://") or not token:
        log("Os acessos existentes do trabalhador não estão disponíveis.")
        return 2
    if os.environ.get("GITHUB_EVENT_NAME") not in ("workflow_dispatch", "schedule") or os.environ.get("DORA_REPOSITORIO_PUBLICO") != "true":
        log("Evento ou repositório não permitido.")
        return 2
    try:
        maximo = int(os.environ.get("MAX_TAREFAS", "5"))
        limite_tempo = max(60, min(1500, int(os.environ.get("TEMPO_MAX_SEG", "1500"))))
        cadeia = int(os.environ.get("CADEIA_DORA", "0"))
    except ValueError:
        log("Quantidade ou tempo inválido.")
        return 2
    if not 1 <= maximo <= 5 or not 0 <= cadeia <= 12:
        log("Limite de segurança inválido.")
        return 2
    prefixo = os.environ.get("GITHUB_RUN_ID", "") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", "")
    portal = Portal(url, token, prefixo + "-0")
    modo = os.environ.get("MODO_DORA", "verificar")
    if modo not in ("verificar", "gerar"):
        log("Modo inválido.")
        return 2
    try:
        estado = portal.verificar()
        log(f"Armazenamento conferido: {estado['usado_bytes']} de {estado['limite_bytes']} bytes.")
        if modo == "verificar":
            log("Verificação concluída. Nenhum áudio gerado ou enviado.")
            return 0
        if not estado.get("ativo"):
            log("Processamento desligado ou pausado no portal. Nenhum áudio gerado.")
            return 0
    except ErroPortal as erro:
        log(str(erro))
        return 1
    inicio = time.monotonic()
    feitas = removidos = lotes = 0
    kokoro = None
    vazios = 0
    try:
        while lotes < 100 and time.monotonic() - inicio < limite_tempo:
            lotes += 1
            portal.execucao = prefixo + "-" + str(lotes)
            tarefa = None
            aberto = False
            feitas_lote = 0
            try:
                estado = portal.iniciar(maximo)
                aberto = True
                removidos += estado.get("removidos", 0)
                if estado.get("limpeza_pendente"):
                    log("Manutenção avançou; continuando a conferência antes de gerar.")
                    continue
                if not estado.get("ativo") or estado.get("pendentes", 0) == 0:
                    log("Fila atual sem notícias elegíveis para geração.")
                    break
                if kokoro is None:
                    pasta = Path(os.environ.get("MODELO_DIR", "modelo"))
                    modelo.garantir_arquivos(pasta)
                    kokoro = modelo.Kokoro(pasta, "pf_dora")
                for _ in range(maximo):
                    if time.monotonic() - inicio >= limite_tempo:
                        break
                    tarefa = portal.proxima()
                    if not tarefa:
                        break
                    try:
                        frases, duracao, tamanho = processar(portal, kokoro, tarefa)
                    except ErroPortal as erro:
                        if erro.codigo == "CONTEUDO_ALTERADO":
                            log("Uma notícia mudou durante a geração; a fila será atualizada.")
                            tarefa = None
                            continue
                        raise
                    feitas += 1
                    feitas_lote += 1
                    log(f"Notícia {tarefa['noticia_id']}: pronta, {frases} frases, {duracao:.1f} s, {tamanho} bytes.")
                    tarefa = None
            except Exception as erro:
                codigo = erro.codigo if isinstance(erro, ErroPortal) else "GERACAO"
                log(f"Processamento interrompido ({codigo}). Nenhuma próxima notícia será iniciada.")
                if aberto:
                    try:
                        if tarefa:
                            portal.falhar(tarefa["id"], codigo)
                        else:
                            portal.pausar()
                    except ErroPortal:
                        log("A revisão do lote pode ser necessária no painel.")
                return 1
            finally:
                if aberto:
                    try:
                        estado = portal.encerrar()
                    except ErroPortal:
                        log("Há uma execução ou envio pendente de conferência. Continuação interrompida.")
                        return 1
            log(f"Lote {lotes}: {feitas_lote} notícia(s) concluída(s).")
            if not estado.get("ativo") or estado.get("pendentes", 0) == 0:
                break
            vazios = vazios + 1 if feitas_lote == 0 else 0
            if vazios >= 2:
                log("Fila sem avanço; aguardando o próximo ciclo de segurança.")
                break
        continuar = estado.get("ativo", False) and estado.get("pendentes", 0) > 0 and (feitas > 0 or removidos > 0) and vazios < 2
        if continuar and cadeia < 12:
            saida(True, cadeia)
            log("Fila restante será continuada automaticamente em outra execução.")
        elif continuar:
            log("Limite de continuações deste ciclo alcançado; o agendamento retomará a fila.")
        log(f"Resumo: {feitas} notícia(s) concluída(s), {lotes} lote(s), {removidos} arquivo(s) obsoleto(s) removido(s).")
        return 0
    except Exception:
        log("Execução interrompida por falha de controle; não haverá continuação imediata.")
        return 1


if __name__ == "__main__":
    sys.exit(principal())
