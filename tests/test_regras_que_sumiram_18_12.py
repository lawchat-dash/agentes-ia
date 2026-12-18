"""18/12: regras apagadas sem querer e falas que o motor lia errado (investigação das 22 falhas do main)."""

import pytest

from app.cerebro import resposta_curta, turno
from app.cerebro.extrator import normalizar


def _entrada(*novas, historico=None):
    return turno.Entrada(escritorio={}, agente={}, etapa="sdr", historico=historico or [], fatos={}, novas=list(novas))


@pytest.mark.parametrize("pergunta,fala", [
    ("Quando foi a última vez que você pagou o INSS, mais ou menos?", "a última vez que paguei o INSS foi em junho de 2019"),
    ("Qual foi o mês e ano da sua última contribuição?", "junho de 2019"),
    ("Até quando você pagou o carnê?", "06/2019"),
])
@pytest.mark.parametrize("chave", ["demissao_ano", "demissao_mes"])
def test_data_do_ultimo_pagamento_do_autonomo_vale(chave, pergunta, fala):
    historico = [{"autor": "você", "texto": pergunta}]
    assert not resposta_curta.fora_do_assunto(chave, fala, historico, [fala], normalizar)


@pytest.mark.parametrize("fala", ["Comecei 05.06.80 na consul", "Tem 13 anos que estou procurando meus direitos"])
def test_data_de_outra_coisa_continua_fora(fala):
    historico = [{"autor": "você", "texto": "Você já trabalhou de carteira assinada por mais de 10 anos?"}]
    assert resposta_curta.fora_do_assunto("demissao_ano", fala, historico, [fala], normalizar)


FOTO = "[O lead enviou uma imagem. O que dá para ver:]\n"


@pytest.mark.parametrize("funcao,chave,conteudo", [
    (turno._invalidez_pela_fala, "aposentado", "recebo aposentadoria por invalidez desde 2010"),
    (turno._advogado_pela_fala, "tem_advogado_no_caso", "meu advogado entrou com o processo"),
])
def test_texto_da_foto_nao_e_fala_do_lead(funcao, chave, conteudo):
    saida = turno.Saida(fatos_depois={})
    funcao(_entrada(FOTO + conteudo), saida)
    assert chave not in saida.fatos_depois
    funcao(_entrada(conteudo), saida)
    assert saida.fatos_depois[chave] == "sim"


def test_passagem_com_audio_nao_ganha_a_pergunta_de_licenca():
    saida = turno.Saida(fatos_depois={})
    com_audio = [{"tipo": "texto", "texto": "Nós podemos te ajudar no seu caso."}, {"tipo": "midia", "url": "https://x/a.ogg"}]
    assert turno._passagem_com_pergunta(saida, com_audio, None, "sdr") == com_audio
    assert turno._passagem_com_pergunta(saida, com_audio[:1], None, "sdr")[-1]["texto"].endswith("?")
