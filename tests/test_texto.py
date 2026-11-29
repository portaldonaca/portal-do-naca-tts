import unittest

from tts import texto


class TestesTexto(unittest.TestCase):
    def test_placar_hora_data(self):
        self.assertEqual(texto.normalizar("venceu por 3 x 1, às 19h30, em 01/12/2026", {}), "venceu por 3 a 1, às 19 horas e 30 minutos, em primeiro de dezembro de 2026")

    def test_siglas_e_valores(self):
        mapa = texto.carregar_pronuncias()
        self.assertEqual(texto.normalizar("O Nacional FC recorreu ao STJD por R$ 1.500,50", mapa), "O Nacional Futebol Clube recorreu ao S T J D por 1.500 reais e 50 centavos")

    def test_ordinais_e_abreviacoes(self):
        self.assertEqual(texto.normalizar("o 1º jogo, Dr. Silva", {}), "o primeiro jogo, Doutor Silva")

    def test_nao_altera_numeros_comuns(self):
        self.assertEqual(texto.normalizar("Aos 31 anos, 2027, 25h", {}), "Aos 31 anos, 2027, 25h")

    def test_frases_com_posicoes(self):
        paragrafo = "Aos 31 anos, o Dr. Silva chegou. Vai jogar? Sim! Termina aqui"
        frases = texto.dividir_frases(paragrafo)
        self.assertEqual([f[2] for f in frases], ["Aos 31 anos, o Dr. Silva chegou.", "Vai jogar?", "Sim!", "Termina aqui"])
        for inicio, fim, trecho in frases:
            self.assertEqual(paragrafo[inicio:fim].strip(), trecho)

    def test_decimais_nao_quebram(self):
        self.assertEqual(len(texto.dividir_frases("Custou 1.500 reais. Fim.")), 2)

    def test_frase_longa_e_dividida(self):
        longa = ", ".join(["palavra " * 6] * 12)
        partes = texto.partir_longa(longa, 220)
        self.assertTrue(all(len(p) <= 220 for p in partes))
        self.assertEqual(" ".join(" ".join(partes).split()), " ".join(longa.split()))


if __name__ == "__main__":
    unittest.main()
