import json
import urllib.error
import urllib.request


class ErroPortal(Exception):
    pass


def _enviar(url, corpo, cabecalhos, metodo="POST", tempo=60):
    pedido = urllib.request.Request(url, data=corpo, headers=cabecalhos, method=metodo)
    try:
        with urllib.request.urlopen(pedido, timeout=tempo) as resposta:
            return resposta.status, resposta.read()
    except urllib.error.HTTPError as erro:
        return erro.code, b""
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ErroPortal("sem conexão com o servidor") from None


class Portal:
    def __init__(self, url, token):
        self.url = url
        self.token = token

    def chamar(self, corpo):
        status, bruto = _enviar(self.url, json.dumps(corpo).encode(), {"content-type": "application/json", "x-tts-token": self.token})
        if status != 200:
            raise ErroPortal(f"o portal respondeu {status}")
        return json.loads(bruto.decode("utf-8"))

    def status(self):
        return self.chamar({"acao": "status"})

    def proxima(self):
        return self.chamar({"acao": "proxima"}).get("tarefa")

    def concluir(self, tarefa_id, bytes_mp3, duracao):
        return self.chamar({"acao": "concluir", "id": str(tarefa_id), "bytes": str(bytes_mp3), "duracao": f"{duracao:.3f}"})

    def falhar(self, tarefa_id, motivo):
        return self.chamar({"acao": "falhar", "id": str(tarefa_id), "erro": motivo})


def subir(url_assinada, conteudo, tipo):
    status, _ = _enviar(url_assinada, conteudo, {"content-type": tipo, "x-upsert": "true"}, "PUT", 120)
    if status not in (200, 201):
        raise ErroPortal(f"o armazenamento respondeu {status}")
