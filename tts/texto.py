import json
import re
from pathlib import Path

LETRAS = r"(?<![\w])"
FIM = r"(?![\w])"
ORDINAIS_M = ["", "primeiro", "segundo", "terceiro", "quarto", "quinto", "sexto", "sétimo", "oitavo", "nono", "décimo"]
ORDINAIS_F = ["", "primeira", "segunda", "terceira", "quarta", "quinta", "sexta", "sétima", "oitava", "nona", "décima"]
MESES = ["", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
ABREVIADOS = {"Sr.": "Senhor", "Sra.": "Senhora", "Dr.": "Doutor", "Dra.": "Doutora", "Prof.": "Professor", "Profa.": "Professora", "nº": "número", "n°": "número"}
PROTEGIDAS = ("Sr.", "Sra.", "Dr.", "Dra.", "Prof.", "Profa.", "F.C.", "E.C.", "nº", "n°", "St.", "Av.", "Ltda.")


def carregar_pronuncias():
    dados = json.loads((Path(__file__).with_name("pronuncias.json")).read_text(encoding="utf-8"))
    return {**dados.get("siglas", {}), **dados.get("regionais", {})}


def _termo(texto):
    return LETRAS + "(" + "|".join(re.escape(t) for t in sorted(texto, key=len, reverse=True)) + ")" + FIM


def normalizar(texto, pronuncias=None):
    """Troca siglas, placares, horas, datas e valores por como se fala. Não altera o texto original."""
    mapa = pronuncias if pronuncias is not None else carregar_pronuncias()
    if mapa:
        texto = re.sub(_termo(mapa.keys()), lambda m: mapa[m.group(1)], texto)
    texto = re.sub(LETRAS + r"(Sra?\.|Dra?\.|Profa?\.|n[º°])", lambda m: ABREVIADOS.get(m.group(1), m.group(0)), texto)
    texto = re.sub(LETRAS + r"(\d{1,2})\s?[xX×]\s?(\d{1,2})" + FIM, lambda m: f"{m.group(1)} a {m.group(2)}", texto)

    def hora(m):
        horas = int(m.group(1))
        minutos = int(m.group(2)) if m.group(2) else 0
        if horas > 24 or minutos > 59:
            return m.group(0)
        saida = f"{horas} " + ("hora" if horas == 1 else "horas")
        if minutos:
            saida += f" e {minutos} " + ("minuto" if minutos == 1 else "minutos")
        return saida

    texto = re.sub(LETRAS + r"(\d{1,2})h(\d{2})?" + FIM, hora, texto)

    def data(m):
        dia, mes = int(m.group(1)), int(m.group(2))
        if not (1 <= dia <= 31 and 1 <= mes <= 12):
            return m.group(0)
        return ("primeiro" if dia == 1 else str(dia)) + f" de {MESES[mes]} de {m.group(3)}"

    texto = re.sub(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])", data, texto)

    def ordinal(m):
        numero = int(m.group(1))
        if not 1 <= numero <= 10:
            return m.group(0)
        return (ORDINAIS_F if m.group(2) == "ª" else ORDINAIS_M)[numero]

    texto = re.sub(LETRAS + r"(\d{1,2})([ºª°])", ordinal, texto)

    def reais(m):
        centavos = ""
        if m.group(2) and m.group(2) != "00":
            valor = int(m.group(2))
            centavos = f" e {valor} " + ("centavo" if valor == 1 else "centavos")
        return m.group(1) + (" real" if m.group(1) == "1" else " reais") + centavos

    return re.sub(r"R\$\s?(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{2}))?" + FIM, reais, texto)


def dividir_frases(paragrafo):
    """Devolve (inicio, fim, texto) de cada frase, em posições do parágrafo original."""
    protegido = paragrafo
    for abreviacao in PROTEGIDAS:
        protegido = protegido.replace(abreviacao, abreviacao.replace(".", "\x00"))
    protegido = re.sub(r"(?<=\d)\.(?=\d)", "\x00", protegido)
    frases = []
    inicio = 0
    for achado in re.finditer(r"[.!?…]+[\"”')\]]*(?=\s+\S|$)", protegido):
        fim = achado.end()
        trecho = paragrafo[inicio:fim].strip()
        if trecho:
            frases.append((inicio + (len(paragrafo[inicio:fim]) - len(paragrafo[inicio:fim].lstrip())), fim, trecho))
        inicio = fim
    resto = paragrafo[inicio:].strip()
    if resto:
        frases.append((inicio + (len(paragrafo[inicio:]) - len(paragrafo[inicio:].lstrip())), len(paragrafo), resto))
    return frases


def partir_longa(texto, limite):
    """Divide uma frase maior que o limite de caracteres em vírgulas, ponto e vírgula ou espaços."""
    if len(texto) <= limite:
        return [texto]
    partes, atual = [], ""
    for pedaco in re.split(r"(?<=[,;:])\s+", texto):
        if atual and len(atual) + len(pedaco) + 1 > limite:
            partes.append(atual)
            atual = ""
        while len(pedaco) > limite:
            corte = pedaco.rfind(" ", 0, limite)
            corte = corte if corte > 0 else limite
            partes.append(pedaco[:corte].strip())
            pedaco = pedaco[corte:].strip()
        atual = (atual + " " + pedaco).strip()
    if atual:
        partes.append(atual)
    return partes
