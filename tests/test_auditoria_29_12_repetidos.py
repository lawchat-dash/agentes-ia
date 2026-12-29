"""29/12: "Vi que você deseja tratar sobre outro assunto... me conte mais" saiu 27 vezes em 7 dias, repetida para quem já tinha
contado e para quem recusou, chegou por engano ou já recebe o auxílio-acidente. Só orienta; a IA decide a fala."""
import pytest

from app.cerebro.situacoes import linha_outro_assunto

PERGUNTA = {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"}
FRASE = {"autor": "ia", "texto": "Vi que você deseja tratar sobre outro assunto que não é o Auxílio acidente, se possível me conte mais."}


@pytest.mark.parametrize("fala", ["Quero não, obrigado", "não quero conferir nada", "Não é comigo não", "foi engano"])
def test_recusa_ou_engano_despede(fala):
    assert "despeça-se" in linha_outro_assunto([PERGUNTA], [fala])


def test_quem_ja_recebe_segue_a_regra_dele():
    assert "quem já recebe" in linha_outro_assunto([PERGUNTA], ["Eu ganhei o benefício do INSS do auxílio-acidente"])


def test_nao_repete_a_frase():
    assert "Não peça de novo" in linha_outro_assunto([PERGUNTA, {"autor": "lead", "texto": "é do BPC"}, FRASE], ["já fiz três perícias"])


@pytest.mark.parametrize("fala", ["foi em 2019, caí da moto", "quero ver minha aposentadoria", "nunca recebi o auxílio-acidente",
                                  "recebo o auxílio-acidente se eu voltar a trabalhar?", "não quero perder o prazo"])
def test_conversa_normal_nao_muda(fala):
    assert linha_outro_assunto([PERGUNTA], [fala]) is None
