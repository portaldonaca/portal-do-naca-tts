import hashlib
import json
import urllib.request
from pathlib import Path

import numpy as np

BASE = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main"
ARQUIVOS = {
    "onnx/model_quantized.onnx": "fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478",
    "voices/pf_dora.bin": "3da7b5b2d91847ebf5646f57631af6ececae3c29a89cd300f06edf9aa6cfe9ee",
    "tokenizer.json": "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34",
}
VOZES_PERMITIDAS = {"pf_dora": "voices/pf_dora.bin"}
TAXA = 24000
MAX_TOKENS = 500


def _sha256(caminho):
    resumo = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            resumo.update(bloco)
    return resumo.hexdigest()


def garantir_arquivos(pasta):
    pasta = Path(pasta)
    for nome, esperado in ARQUIVOS.items():
        destino = pasta / nome
        if destino.exists() and _sha256(destino) == esperado:
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(f"{BASE}/{nome}", destino)
        if _sha256(destino) != esperado:
            destino.unlink()
            raise RuntimeError(f"arquivo do modelo não confere: {nome}")


class Kokoro:
    def __init__(self, pasta, voz="pf_dora"):
        import espeakng_loader
        import onnxruntime
        from phonemizer.backend import EspeakBackend
        from phonemizer.backend.espeak.wrapper import EspeakWrapper

        if voz not in VOZES_PERMITIDAS:
            raise ValueError("voz não permitida")
        pasta = Path(pasta)
        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        self.fonemizador = EspeakBackend("pt-br", preserve_punctuation=True, with_stress=True)
        self.vocabulario = json.loads((pasta / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
        opcoes = onnxruntime.SessionOptions()
        opcoes.intra_op_num_threads = 2
        self.sessao = onnxruntime.InferenceSession(str(pasta / "onnx/model_quantized.onnx"), opcoes, providers=["CPUExecutionProvider"])
        self.estilos = np.fromfile(pasta / VOZES_PERMITIDAS[voz], dtype=np.float32).reshape(-1, 1, 256)

    def ids(self, texto):
        fonemas = self.fonemizador.phonemize([texto])[0].strip()
        return [self.vocabulario[letra] for letra in fonemas if letra in self.vocabulario]

    def sintetizar(self, texto):
        ids = self.ids(texto)
        if not ids:
            return np.zeros(0, dtype=np.float32)
        if len(ids) > MAX_TOKENS:
            raise ValueError("trecho longo demais")
        estilo = self.estilos[min(len(ids), len(self.estilos) - 1)]
        entrada = {"input_ids": np.array([[0, *ids, 0]], dtype=np.int64), "style": estilo, "speed": np.array([1.0], dtype=np.float32)}
        return self.sessao.run(None, entrada)[0].reshape(-1)
