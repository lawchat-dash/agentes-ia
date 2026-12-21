"""Bolsa Família no BPC (dono, 20/12): entra na conta pela regra de hoje, mas só por ele ninguém é desqualificado."""
from types import SimpleNamespace

from app.cerebro import turno
from app.contrato import resumo_modelos


def test_barra_so_a_frase_errada():
    for t in ("O Bolsa Família não entra na análise da renda do BPC.", "Não contamos o Bolsa Família na renda."):
        assert turno._diz_bolsa_fora_da_conta([t])
    for t in ("Hoje o Bolsa Família entra na conta, mas pedir o BPC não corta o Bolsa Família.",
              "O Bolsa Família não impede a análise.", "O BPC do seu irmão não conta. E o Bolsa Família, vocês recebem?"):
        assert not turno._diz_bolsa_fora_da_conta([t])


def test_linha_entra_quando_o_assunto_aparece():
    def e(novas, h=()):
        return SimpleNamespace(novas=novas, historico=[{"autor": "você", "texto": t} for t in h])
    assert turno._fala_do_bolsa_familia(e(["só recebendo o bolsa família"]))
    assert turno._fala_do_bolsa_familia(e(["sim"], ["Recebe o Bolsa Família hoje?"]))
    assert not turno._fala_do_bolsa_familia(e(["moro com minha filha"], ["Quantas pessoas moram na casa?"]))


def test_resumo_da_equipe_mostra_o_bolsa():
    assert "Valem R$ 0: Bolsa Família" not in open(resumo_modelos.__file__, encoding="utf-8").read()
