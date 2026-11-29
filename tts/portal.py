import json
import os
import urllib.error
import urllib.request

PROTOCOLO = "dora-auto-v3"


class ErroPortal(Exception):
    def __init__(self, mensagem, codigo="FALHA"):
        super().__init__(mensagem)
        self.codigo = codigo


def _enviar(url, corpo, cabecalhos, metodo="POST", tempo=60):
    pedido = urllib.request.Request(url, data=corpo, headers=cabecalhos, method=metodo)
    try:
        with urllib.request.urlopen(pedido, timeout=tempo) as resposta:
            return resposta.status, resposta.read()
    except urllib.error.HTTPError as erro:
        return erro.code, erro.read(4096)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ErroPortal("Sem conexão; o lote será interrompido.", "CONEXAO") from None


class Portal:
    def __init__(self, url, token, execucao=""):
        self.url, self.token, self.execucao = url, token, execucao

    def chamar(self, corpo):
        corpo = {**corpo, "protocolo": PROTOCOLO, "execucao": self.execucao, "origem": os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")}
        status, bruto = _enviar(self.url, json.dumps(corpo).encode(), {"content-type": "application/json", "x-tts-token": self.token})
        try:
            dados = json.loads(bruto.decode("utf-8"))
        except (ValueError, UnicodeError):
            raise ErroPortal("Resposta inválida do portal.", "RESPOSTA") from None
        if status != 200 or not isinstance(dados, dict) or dados.get("erro"):
            codigo = dados.get("codigo", "PORTAL") if isinstance(dados, dict) else "PORTAL"
            raise ErroPortal(f"Operação recusada pelo portal ({status}, {codigo}).", codigo)
        return dados

    def verificar(self):
        return self.chamar({"acao": "verificar"})

    def iniciar(self, maximo):
        return self.chamar({"acao": "iniciar_lote", "max_tarefas": maximo})

    def proxima(self):
        return self.chamar({"acao": "proxima"}).get("tarefa")

    def reservar(self, tarefa_id, bytes_mp3, bytes_json, duracao):
        return self.chamar({"acao": "reservar_envio", "id": str(tarefa_id), "bytes_mp3": bytes_mp3, "bytes_json": bytes_json, "duracao": round(duracao, 3)})

    def concluir(self, tarefa_id):
        return self.chamar({"acao": "concluir", "id": str(tarefa_id)})

    def falhar(self, tarefa_id, motivo="falha"):
        return self.chamar({"acao": "falhar", "id": str(tarefa_id), "tipo": "cobranca" if motivo == "COBRANCA_OU_COTA" else "falha"})

    def pausar(self):
        return self.chamar({"acao": "pausar"})

    def encerrar(self):
        return self.chamar({"acao": "encerrar_lote"})


def subir(url_assinada, conteudo, tipo):
    status, corpo = _enviar(url_assinada, conteudo, {"content-type": tipo, "x-upsert": "false"}, "PUT", 120)
    if status not in (200, 201):
        texto = corpo.decode("utf-8", errors="ignore").lower()
        cobranca = status == 402 or any(t in texto for t in ("billing", "payment required", "over quota", "quota exceeded", "insufficient credit"))
        raise ErroPortal(f"O armazenamento recusou o envio ({status}).", "COBRANCA_OU_COTA" if cobranca else "ARMAZENAMENTO")
