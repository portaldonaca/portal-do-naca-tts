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


def principal():
    url, token = os.environ.get("TTS_URL", ""), os.environ.get("TTS_TOKEN", "")
    if not url.startswith("https://") or not token:
        log("Os acessos existentes do trabalhador não estão disponíveis.")
        return 2
    # Dupla proteção: o workflow e este arquivo recusam eventos automáticos e repositórios privados.
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or os.environ.get("DORA_REPOSITORIO_PUBLICO") != "true":
        log("Somente execução manual em repositório público é permitida nesta etapa.")
        return 2
    try:
        maximo = int(os.environ.get("MAX_TAREFAS", "5"))
        limite_tempo = max(60, min(1500, int(os.environ.get("TEMPO_MAX_SEG", "1500"))))
    except ValueError:
        log("Quantidade ou tempo inválido.")
        return 2
    if not 1 <= maximo <= 5:
        log("Escolha de uma a cinco notícias.")
        return 2
    execucao = os.environ.get("GITHUB_RUN_ID", "") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", "")
    portal = Portal(url, token, execucao)
    modo = os.environ.get("MODO_DORA", "verificar")
    if modo not in ("verificar", "gerar"):
        log("Modo inválido.")
        return 2
    try:
        situacao = portal.verificar()
        log(f"Armazenamento conferido: {situacao['usado_bytes']} de {situacao['limite_bytes']} bytes.")
        if not situacao.get("ativo"):
            log("Lotes pausados ou limite atingido. Confira o painel do portal.")
            return 1
        if modo == "verificar":
            log("Verificação concluída. Nenhum áudio gerado ou enviado.")
            return 0
        situacao = portal.iniciar(maximo)
    except ErroPortal as erro:
        log(str(erro))
        return 1
    feitas = 0
    inicio = time.monotonic()
    tarefa = None
    try:
        pasta = Path(os.environ.get("MODELO_DIR", "modelo"))
        modelo.garantir_arquivos(pasta)
        kokoro = modelo.Kokoro(pasta, "pf_dora")
        for _ in range(maximo):
            if time.monotonic() - inicio >= limite_tempo:
                log("Tempo reservado ao lote encerrado; as restantes ficam para a próxima execução.")
                break
            tarefa = portal.proxima()
            if not tarefa:
                log("Lote encerrado ou fila sem notícias pendentes.")
                break
            frases, duracao, tamanho = processar(portal, kokoro, tarefa)
            feitas += 1
            log(f"Notícia {tarefa['noticia_id']}: pronta, {frases} frases, {duracao:.1f} s, {tamanho} bytes.")
            tarefa = None
        return 0
    except Exception as erro:
        # Nunca imprime URLs assinadas, textos de notícias ou os acessos do trabalhador.
        codigo = erro.codigo if isinstance(erro, ErroPortal) else "GERACAO"
        log(f"Lote interrompido ({codigo}). Nenhuma próxima notícia será iniciada.")
        try:
            if tarefa:
                portal.falhar(tarefa["id"], codigo)
            else:
                portal.pausar()
        except ErroPortal:
            log("A revisão do lote pode ser necessária no painel.")
        return 1
    finally:
        try:
            portal.encerrar()
        except ErroPortal:
            log("Há uma execução ou um envio pendente de conferência; não inicie outro lote.")
        log(f"Resumo desta execução: {feitas} notícia(s) concluída(s).")


if __name__ == "__main__":
    sys.exit(principal())
