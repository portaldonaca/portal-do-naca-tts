import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tts import main
from tts.portal import ErroPortal, subir


class TesteLotes(unittest.TestCase):
    def setUp(self):
        self.env = {"TTS_URL": "https://example.invalid/teste", "TTS_TOKEN": "somente-teste-local", "GITHUB_EVENT_NAME": "workflow_dispatch", "DORA_REPOSITORIO_PUBLICO": "true", "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1", "MAX_TAREFAS": "5", "MODO_DORA": "gerar"}
        self.tarefa = {"id": 1, "noticia_id": 63, "voz": "pf_dora", "hash": "a" * 32, "paragrafos": ["Texto de teste."]}
        self.gerado = (b"audio-ficticio", [{"inicio": 0, "fim": 1, "texto": "Texto de teste."}], 1.0)

    def portal(self, n=1):
        p = MagicMock()
        estado = {"ativo": True, "pendentes": n, "usado_bytes": 100, "limite_bytes": 50_000_000}
        p.verificar.side_effect = lambda: dict(estado)
        p.iniciar.side_effect = lambda _: dict(estado)
        p.encerrar.side_effect = lambda: dict(estado)
        p.proxima.side_effect = lambda: dict(self.tarefa) if estado["pendentes"] > 0 else None
        p.falhar.side_effect = lambda *args: estado.update(ativo=False)
        p.pausar.side_effect = lambda: estado.update(ativo=False)
        return p, estado

    def executar(self, p, estado, env=None, falha=None, relogio=None):
        def processar(*args):
            if falha:
                raise falha
            estado["pendentes"] -= 1
            return 1, 1.0, 100
        with patch.dict(os.environ, env or self.env, clear=True), patch.object(main, "Portal", return_value=p), patch.object(main.modelo, "garantir_arquivos") as arquivos, patch.object(main.modelo, "Kokoro"), patch.object(main, "processar", side_effect=processar) as proc:
            if relogio:
                with patch.object(main.time, "monotonic", side_effect=relogio):
                    resultado = main.principal()
            else:
                resultado = main.principal()
        return resultado, proc.call_count, arquivos.call_count

    def test_lotes_consecutivos_de_ate_cinco(self):
        p, e = self.portal(12)
        resultado, quantidade, modelos = self.executar(p, e)
        self.assertEqual((resultado, quantidade, modelos), (0, 12, 1))
        self.assertEqual(p.iniciar.call_count, 3)
        self.assertTrue(all(c.args == (5,) for c in p.iniciar.call_args_list))
        self.assertEqual(p.encerrar.call_count, 3)

    def test_rejeita_lote_maior_que_cinco(self):
        p, e = self.portal()
        self.assertEqual(self.executar(p, e, {**self.env, "MAX_TAREFAS": "6"})[0], 2)
        p.iniciar.assert_not_called()

    def test_verificar_nao_gera_nem_abre_lote(self):
        p, e = self.portal()
        self.assertEqual(self.executar(p, e, {**self.env, "MODO_DORA": "verificar"}), (0, 0, 0))
        p.iniciar.assert_not_called()

    def test_agendamento_automatico_permitido(self):
        p, e = self.portal()
        self.assertEqual(self.executar(p, e, {**self.env, "GITHUB_EVENT_NAME": "schedule"})[:2], (0, 1))

    def test_evento_nao_autorizado_recusado(self):
        p, e = self.portal()
        self.assertEqual(self.executar(p, e, {**self.env, "GITHUB_EVENT_NAME": "pull_request"})[0], 2)
        p.verificar.assert_not_called()

    def test_repositorio_privado_recusado(self):
        p, e = self.portal()
        self.assertEqual(self.executar(p, e, {**self.env, "DORA_REPOSITORIO_PUBLICO": "false"})[0], 2)

    def test_erro_interrompe_sem_outra_noticia(self):
        p, e = self.portal(12)
        self.assertEqual(self.executar(p, e, falha=ErroPortal("Falha simulada", "ARMAZENAMENTO"))[:2], (1, 1))
        self.assertEqual(p.proxima.call_count, 1)
        p.falhar.assert_called_once_with(1, "ARMAZENAMENTO")

    def test_cobranca_interrompe(self):
        p, e = self.portal(12)
        self.assertEqual(self.executar(p, e, falha=ErroPortal("Aviso simulado", "COBRANCA_OU_COTA"))[0], 1)
        p.falhar.assert_called_once_with(1, "COBRANCA_OU_COTA")

    def test_fila_vazia_nao_baixa_modelo(self):
        p, e = self.portal(0)
        self.assertEqual(self.executar(p, e), (0, 0, 0))
        p.proxima.assert_not_called()

    def test_pausa_nao_inicia_lote(self):
        p, e = self.portal()
        e["ativo"] = False
        self.assertEqual(self.executar(p, e), (0, 0, 0))
        p.iniciar.assert_not_called()

    def test_tempo_gera_pedido_de_continuacao(self):
        p, e = self.portal(12)
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            out = Path(tmp) / "saida"
            self.assertEqual(self.executar(p, e, {**self.env, "GITHUB_OUTPUT": str(out), "TEMPO_MAX_SEG": "60"}, relogio=iter([0, 0, 0, 60, 60]).__next__)[:2], (0, 1))
            self.assertIn("continuar=true", out.read_text())
        p.encerrar.assert_called_once()

    def test_cadeia_limitada_evitar_continuacao_infinita(self):
        p, e = self.portal(12)
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            out = Path(tmp) / "saida"
            self.executar(p, e, {**self.env, "GITHUB_OUTPUT": str(out), "TEMPO_MAX_SEG": "60", "CADEIA_DORA": "12"}, relogio=iter([0, 0, 0, 60, 60]).__next__)
            self.assertNotIn("continuar=true", out.read_text())

    def test_reserva_recusada_nao_envia(self):
        p, _ = self.portal()
        p.reservar.side_effect = ErroPortal("Limite simulado", "LIMITE")
        with patch.object(main, "gerar", return_value=self.gerado), patch.object(main, "subir") as envio:
            with self.assertRaises(ErroPortal):
                main.processar(p, None, self.tarefa)
            envio.assert_not_called()

    def test_mp3_e_json_medidos_antes_do_envio(self):
        p, _ = self.portal()
        eventos = []
        def reservar(identificador, mp3, js, duracao):
            eventos.append("reserva")
            self.assertEqual(mp3, len(self.gerado[0]))
            self.assertGreater(js, 0)
            return {"autorizado": True, "bytes_mp3": mp3, "bytes_json": js, "envio_mp3": "https://example.invalid/mp3", "envio_json": "https://example.invalid/json"}
        p.reservar.side_effect = reservar
        with patch.object(main, "gerar", return_value=self.gerado), patch.object(main, "subir", side_effect=lambda *a: eventos.append("envio")):
            main.processar(p, None, self.tarefa)
        self.assertEqual(eventos, ["reserva", "envio", "envio"])
        p.concluir.assert_called_once_with(1)

    def test_envio_sem_sobrescrita(self):
        with patch("tts.portal._enviar", return_value=(200, b"{}")) as enviar:
            subir("https://example.invalid/mp3", b"teste", "audio/mpeg")
        self.assertEqual(enviar.call_args.args[2]["x-upsert"], "false")

    def test_cobranca_identificada(self):
        with patch("tts.portal._enviar", return_value=(402, b"payment required")):
            with self.assertRaises(ErroPortal) as ctx:
                subir("https://example.invalid/mp3", b"teste", "audio/mpeg")
        self.assertEqual(ctx.exception.codigo, "COBRANCA_OU_COTA")

    def test_voz_diferente_recusada(self):
        with patch.object(main, "gerar") as gerar:
            with self.assertRaises(ErroPortal):
                main.processar(self.portal()[0], None, {**self.tarefa, "voz": "outra"})
        gerar.assert_not_called()

    def test_perfil_aprovado_preservado(self):
        self.assertEqual((main.PAUSA_FRASE, main.PAUSA_PARAGRAFO, main.LIMITE_CARACTERES, main.modelo.TAXA), (0.28, 0.60, 220, 24000))


if __name__ == "__main__":
    unittest.main()
