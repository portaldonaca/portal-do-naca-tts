import os
import unittest
from unittest.mock import MagicMock, patch

from tts import main
from tts.portal import ErroPortal, subir


class TesteLotes(unittest.TestCase):
    def setUp(self):
        self.tarefa = {"id": 1, "noticia_id": 63, "voz": "pf_dora", "hash": "a" * 32, "paragrafos": ["Texto de teste."]}
        self.gerado = (b"audio-ficticio", [{"inicio": 0, "fim": 1, "texto": "Texto de teste."}], 1.0)
        self.env = {"TTS_URL": "https://example.invalid/teste", "TTS_TOKEN": "somente-teste-local", "GITHUB_EVENT_NAME": "workflow_dispatch", "DORA_REPOSITORIO_PUBLICO": "true", "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1", "MAX_TAREFAS": "5", "MODO_DORA": "gerar"}

    def portal(self):
        p = MagicMock()
        p.verificar.return_value = {"ativo": True, "usado_bytes": 100, "limite_bytes": 50_000_000}
        p.iniciar.return_value = {"ativo": True, "voz": "pf_dora"}
        p.proxima.return_value = self.tarefa
        return p

    def executar(self, p, ambiente=None, falha=None):
        with patch.dict(os.environ, ambiente or self.env, clear=True), patch.object(main, "Portal", return_value=p), patch.object(main.modelo, "garantir_arquivos"), patch.object(main.modelo, "Kokoro"), patch.object(main, "processar", return_value=(1, 1.0, 100), side_effect=falha) as processar:
            resultado = main.principal()
        return resultado, processar.call_count

    def test_maximo_cinco_noticias(self):
        p = self.portal()
        resultado, quantidade = self.executar(p)
        self.assertEqual((resultado, quantidade, p.proxima.call_count), (0, 5, 5))
        p.iniciar.assert_called_once_with(5)
        p.encerrar.assert_called_once()

    def test_rejeita_lote_maior_que_cinco(self):
        p = self.portal()
        resultado, quantidade = self.executar(p, {**self.env, "MAX_TAREFAS": "6"})
        self.assertEqual((resultado, quantidade), (2, 0))
        p.iniciar.assert_not_called()

    def test_verificar_nao_gera_nem_abre_lote(self):
        p = self.portal()
        resultado, quantidade = self.executar(p, {**self.env, "MODO_DORA": "verificar"})
        self.assertEqual((resultado, quantidade), (0, 0))
        p.iniciar.assert_not_called()
        p.proxima.assert_not_called()

    def test_evento_automatico_recusado(self):
        p = self.portal()
        resultado, quantidade = self.executar(p, {**self.env, "GITHUB_EVENT_NAME": "schedule"})
        self.assertEqual((resultado, quantidade), (2, 0))
        p.verificar.assert_not_called()

    def test_repositorio_privado_recusado(self):
        p = self.portal()
        resultado, quantidade = self.executar(p, {**self.env, "DORA_REPOSITORIO_PUBLICO": "false"})
        self.assertEqual((resultado, quantidade), (2, 0))

    def test_erro_interrompe_antes_da_proxima_noticia(self):
        p = self.portal()
        resultado, quantidade = self.executar(p, falha=ErroPortal("Falha simulada", "ARMAZENAMENTO"))
        self.assertEqual((resultado, quantidade, p.proxima.call_count), (1, 1, 1))
        p.falhar.assert_called_once_with(1, "ARMAZENAMENTO")
        p.encerrar.assert_called_once()

    def test_cobranca_interrompe_lote(self):
        p = self.portal()
        resultado, quantidade = self.executar(p, falha=ErroPortal("Aviso simulado", "COBRANCA_OU_COTA"))
        self.assertEqual((resultado, quantidade), (1, 1))
        p.falhar.assert_called_once_with(1, "COBRANCA_OU_COTA")

    def test_fila_vazia_nao_gera(self):
        p = self.portal()
        p.proxima.return_value = None
        resultado, quantidade = self.executar(p)
        self.assertEqual((resultado, quantidade), (0, 0))

    def test_reserva_recusada_nao_envia_arquivos(self):
        p = self.portal()
        p.reservar.side_effect = ErroPortal("Limite simulado", "LIMITE")
        with patch.object(main, "gerar", return_value=self.gerado), patch.object(main, "subir") as envio:
            with self.assertRaises(ErroPortal):
                main.processar(p, None, self.tarefa)
            envio.assert_not_called()
            p.concluir.assert_not_called()

    def test_mp3_e_json_medidos_antes_do_envio(self):
        p = self.portal()
        eventos = []
        def reservar(identificador, mp3, json_bytes, duracao):
            eventos.append("reserva")
            self.assertEqual(mp3, len(self.gerado[0]))
            self.assertGreater(json_bytes, 0)
            return {"autorizado": True, "bytes_mp3": mp3, "bytes_json": json_bytes, "envio_mp3": "https://example.invalid/mp3", "envio_json": "https://example.invalid/json"}
        p.reservar.side_effect = reservar
        with patch.object(main, "gerar", return_value=self.gerado), patch.object(main, "subir", side_effect=lambda *a: eventos.append("envio")):
            main.processar(p, None, self.tarefa)
        self.assertEqual(eventos, ["reserva", "envio", "envio"])
        p.concluir.assert_called_once_with(1)

    def test_envio_sem_sobrescrita(self):
        with patch("tts.portal._enviar", return_value=(200, b"{}")) as enviar:
            subir("https://example.invalid/mp3", b"teste", "audio/mpeg")
        self.assertEqual(enviar.call_args.args[2]["x-upsert"], "false")

    def test_cobranca_no_armazenamento_identificada(self):
        with patch("tts.portal._enviar", return_value=(402, b"payment required")):
            with self.assertRaises(ErroPortal) as ctx:
                subir("https://example.invalid/mp3", b"teste", "audio/mpeg")
        self.assertEqual(ctx.exception.codigo, "COBRANCA_OU_COTA")

    def test_voz_diferente_recusada(self):
        with patch.object(main, "gerar") as gerar:
            with self.assertRaises(ErroPortal):
                main.processar(self.portal(), None, {**self.tarefa, "voz": "outra"})
        gerar.assert_not_called()

    def test_perfil_aprovado_preservado(self):
        self.assertEqual((main.PAUSA_FRASE, main.PAUSA_PARAGRAFO, main.LIMITE_CARACTERES), (0.28, 0.60, 220))
        self.assertEqual(main.modelo.TAXA, 24000)


if __name__ == "__main__":
    unittest.main()
