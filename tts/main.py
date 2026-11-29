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
    mp3, frases, duracao = gerar(kokoro, tarefa["paragrafos"])
    marcas = {"versao": 1, "voz": tarefa["voz"], "hash": tarefa["hash"], "noticia_id": tarefa["noticia_id"], "duracao": round(duracao, 3), "sincronizacao": "frase", "frases": frases}
    subir(tarefa["envio_mp3"], mp3, "audio/mpeg")
    subir(tarefa["envio_json"], json.dumps(marcas, ensure_ascii=False).encode("utf-8"), "application/json")
    portal.concluir(tarefa["id"], len(mp3), duracao)
    return len(frases), duracao, len(mp3)


def principal():
    url, token = os.environ.get("TTS_URL", ""), os.environ.get("TTS_TOKEN", "")
    if not url.startswith("https://") or not token:
        log("Configuração ausente: defina os segredos TTS_URL e TTS_TOKEN.")
        return 2
    maximo = max(1, min(int(os.environ.get("MAX_TAREFAS", "3")), 20))
    limite_tempo = max(60, int(os.environ.get("TEMPO_MAX_SEG", "1500")))
    inicio = time.monotonic()
    portal = Portal(url, token)
    try:
        situacao = portal.status()
    except ErroPortal as erro:
        log(f"Falha ao consultar o portal: {erro}")
        return 1
    if not situacao.get("ativo"):
        log("Geração desativada no portal. Nada a fazer.")
        return 0
    pasta = Path(os.environ.get("MODELO_DIR", "modelo"))
    modelo.garantir_arquivos(pasta)
    kokoro = modelo.Kokoro(pasta, situacao.get("voz", "pf_dora"))
    feitas = falhas = 0
    while feitas + falhas < maximo and time.monotonic() - inicio < limite_tempo:
        try:
            tarefa = portal.proxima()
        except ErroPortal as erro:
            log(f"Falha ao pegar tarefa: {erro}")
            return 1
        if not tarefa:
            log("Fila vazia.")
            break
        etiqueta = f"tarefa {tarefa['id']} (notícia {tarefa['noticia_id']}, tentativa {tarefa['tentativa']})"
        t0 = time.monotonic()
        try:
            frases, duracao, tamanho = processar(portal, kokoro, tarefa)
            feitas += 1
            log(f"{etiqueta}: pronta, {frases} frases, {duracao:.1f} s de áudio, {tamanho} bytes, gerada em {time.monotonic() - t0:.1f} s.")
        except Exception as erro:
            falhas += 1
            motivo = f"erro {type(erro).__name__}"
            log(f"{etiqueta}: falhou ({motivo}).")
            try:
                portal.falhar(tarefa["id"], motivo)
            except ErroPortal:
                log("Não foi possível registrar a falha; a tarefa volta sozinha após o prazo de trava.")
    log(f"Resumo: {feitas} prontas, {falhas} falhas, {time.monotonic() - inicio:.0f} s.")
    return 1 if falhas and not feitas else 0


if __name__ == "__main__":
    sys.exit(principal())
