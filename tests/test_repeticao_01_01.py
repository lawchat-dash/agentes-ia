"""01/01: por que a pergunta repetida escapava (frases inventadas no mesmo formato)."""
from types import SimpleNamespace

import pytest

from app.cerebro import situacoes as s, turno


def entrada(novas, historico=(), **k):
    return SimpleNamespace(**{"novas": novas, "historico": list(historico), "fatos": {}, "etapa": "sdr", **k})


@pytest.mark.parametrize("a,b", [
    ("Você recebeu auxílio-doença na época do acidente?", "E qual era a sua profissão na época do acidente?"),
    ("Você possui algum documento médico da época do acidente?", "E qual era a sua profissão na época do acidente?"),
    ("Na época do acidente, você pagava o INSS por conta própria, como MEI, autônomo ou carnê?", "Qual era sua profissão na época do acidente?"),
    ("Por quanto tempo você recebeu o auxílio-doença?", "Você recebeu auxílio-doença na época do acidente?"),
    ("Para preencher o contrato, qual é o seu CPF?", "Para preencher o contrato, qual é o seu estado civil?"),
    ("Para incluir seus dados no contrato, qual é a sua profissão?", "Para incluir seus dados no contrato, qual é o seu CPF?"),
])
def test_perguntas_diferentes_nao_contam_como_a_mesma(a, b):
    assert not turno._mesmo_assunto_da_pergunta(a, b)


@pytest.mark.parametrize("a,b", [
    ("Você recebeu auxílio-doença na época do acidente?", "Na época do acidente, você recebeu auxílio-doença?"),
    ("Você tem algum documento médico da época do acidente?", "Você possui algum documento médico da época do acidente?"),
    ("Para preencher o contrato, qual é seu estado civil?", "Para incluir no contrato, qual é o seu estado civil?"),
    ("Em que mês e ano foi o acidente?", "Em que mês e ano aconteceu o acidente?"),
    ("Qual foi a última vez que você trabalhou de carteira assinada antes do acidente?",
     "E antes do acidente, você chegou a trabalhar de carteira assinada?"),
])
def test_a_mesma_pergunta_continua_contando(a, b):
    assert turno._mesmo_assunto_da_pergunta(a, b)


def test_a_correcao_mostra_o_que_o_lead_ja_respondeu():
    p = "Você lembra mais ou menos em que mês e ano saiu da fábrica?"
    hist = [{"autor": "você", "texto": p}, {"autor": "lead", "texto": "tem 3 anos"}, {"autor": "você", "texto": p},
            {"autor": "lead", "texto": "[O lead enviou uma imagem.]"}]
    texto = turno._com_as_respostas("Não repita.", entrada(["por aí mesmo"], hist), p)
    assert texto == 'Não repita. Ele já respondeu: "tem 3 anos"; "por aí mesmo".'
    assert turno._com_as_respostas("Não repita.", entrada(["oi"], []), p) == "Não repita."
    assert "Reformule" not in turno.ORIENTACAO_PERGUNTA_IGUAL_SEGUIDA


def test_confirmacao_do_papel_rural_diz_o_que_confirma():
    assert "rural" in turno.PERGUNTA_DO_MOTIVO["documentos_rurais"]


@pytest.mark.parametrize("fala", ["Ultimamente pintor, trabalho pra mim mesmo", "Era descontado no meu pagamento", "Sou policial",
                                  "Eu nunca trabalhei de carteira assinada", "Eles pagavam meu INSS na época", "era contrato com a prefeitura"])
def test_trabalho_ja_dito(fala):
    linha = s.linha_trabalho_ja_dito([{"autor": "lead", "texto": fala}], ["ok"], {})
    assert linha and fala in linha
    assert s.linha_trabalho_ja_dito([{"autor": "lead", "texto": fala}], ["ok"], {"vinculo_na_data": "clt"}) is None


@pytest.mark.parametrize("fala", ["Não sou autônomo", "Eu era pedreiro", "Precisa ser por conta própria?", "caí da escada na firma",
                                  "Tirei o gesso por conta própria", "Um carro do bombeiro bateu na moto"])
def test_trabalho_ja_dito_nao_dispara(fala):
    assert s.linha_trabalho_ja_dito([{"autor": "lead", "texto": fala}], [], {}) is None
