"""29/12: a data da última carteira era descartada, a conta do período de graça não fechava e a IA chamava a equipe pelo mês."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.cerebro import auxilio_acidente as aa, extrator, resposta_curta as rc, turno
from tests.test_auditoria_25_12 import _codigos, _m, _turno
from tests.test_qualifica_14_12 import resposta
from tests.test_resposta_curta import _produto

ROTEIRO = "Qual foi a última vez que você trabalhou de carteira assinada antes do acidente? Me diz o mês e o ano, pode ser aproximado."
ANTES = "E antes do acidente, você chegou a trabalhar de carteira assinada?"


def _le(pergunta, novas, fatos=(), **conhecidos):
    historico = [_m("lead", "oi"), *[_m("você", p) for p in ([pergunta] if isinstance(pergunta, str) else pergunta)]]
    ext = extrator.Extracao(bruto={})
    ext.fatos = [extrator.FatoExtraido(*f) for f in fatos]
    extrator.pela_pergunta(ext, historico, novas, conhecidos, _produto())
    return {f.chave: f.valor for f in ext.fatos}


@pytest.mark.parametrize("pergunta,novas,espera", [
    (ANTES, ["Muito tempo atras", "2010"], {"demissao_ano": 2010}),
    (ANTES, ["Faz muito tempo"], {"demissao_ha_muitos_anos": "sim"}),
    (ROTEIRO, ["acho que foi em 2007"], {"demissao_ano": 2007}),
    (ROTEIRO, ["Muitos anos"], {"demissao_ha_muitos_anos": "sim"}),
])
def test_resposta_seca_vira_a_saida(pergunta, novas, espera):
    assert _le(pergunta, novas, acidente_ano=2021).items() >= espera.items()


@pytest.mark.parametrize("pergunta,novas,conhecidos", [
    ("Em que ano aconteceu o acidente?", ["2010"], {}),
    ("Depois que saiu do emprego, você recebeu seguro-desemprego?", ["2010"], {"acidente_ano": 2021}),
    (ANTES, ["2023"], {"acidente_ano": 2021}),                       # depois do acidente não é a última antes dele
    (ANTES, ["Sim"], {"acidente_ano": 2021}),
    (ANTES, ["2010"], {"acidente_ano": 2021, "demissao_ano": 2012}),  # já tinha a data
])
def test_o_que_nao_e_a_saida(pergunta, novas, conhecidos):
    assert not {"demissao_ano", "demissao_ha_muitos_anos"} & set(_le(pergunta, novas, **conhecidos))


@pytest.mark.parametrize("pergunta,chave,valor,trecho", [
    (ROTEIRO, "demissao_ha_muitos_anos", "sim", "tem mais de 20 anos"),
    (ROTEIRO, "demissao_meses_antes_do_acidente", 12, "Um ano antes, dizer assim"),
    ("Qual foi a última vez que o seu pai trabalhou de carteira assinada?", "demissao_ano", 1986, "Isso em 1986 apenas"),
    ("E qual era a sua profissão?", "demissao_ano", 2010, "Carteira de trabalho foi dada baixa em março 2010"),
    ([ROTEIRO, "Fica à vontade, fico no aguardo por aqui 😊"], "demissao_ano", 2025, "18/04/2025"),
])
def test_o_que_o_extrator_leu_fica(pergunta, chave, valor, trecho):
    assert _le(pergunta, [trecho], [(chave, valor, trecho)], acidente_ano=2026).get(chave) == valor


def test_data_de_outro_assunto_continua_fora():
    assert "demissao_ano" not in _le("Em que mês e ano aconteceu o acidente?", ["até final de 2008"],
                                     [("demissao_ano", 2008, "até final de 2008")])


@pytest.mark.parametrize("fatos,nao_muda", [
    ({"demissao_ano": 2010, "acidente_ano": 2021, "acidente_mes": 10, "seguro_desemprego": "sim"}, True),
    ({"demissao_ano": 2000, "acidente_ano": 2001, "acidente_mes": 6, "seguro_desemprego": "sim"}, True),
    ({"demissao_ano": 2000, "acidente_ano": 2001, "acidente_mes": 12, "seguro_desemprego": "nao"}, False),
    ({"acidente_ano": 2021}, False),
])
def test_quando_o_mes_muda_a_conta(fatos, nao_muda):
    assert turno._mes_nao_muda_a_conta(fatos, aa.Regras()) is nao_muda


async def test_a_equipe_nao_e_chamada_por_um_mes_que_nao_muda_nada():
    historico = [_m("você", ANTES), _m("lead", "Muito tempo atras"), _m("lead", "2010"),
                 _m("você", "Depois que saiu do emprego em 2010, você recebeu seguro-desemprego?"), _m("lead", "Sim"),
                 _m("você", "Você já tem algum advogado cuidando do pedido de auxílio-acidente?")]
    fatos = {"acidente_ano": 2021, "acidente_mes": 10, "demissao_ano": 2010, "seguro_desemprego": "sim", "sequela": "sim",
             "contribuiu_por_conta_propria": "nao", "ja_foi_clt": "sim", "nome_completo": "Lead Teste", "profissao": "pedreiro"}
    equipe = {**resposta("Como você não lembra o mês da saída do emprego, vou pedir para a nossa equipe olhar seu caso."),
              "notificacao": "analise_humana"}
    confirma = resposta("Só pra eu não errar: sua última carteira assinada antes do acidente terminou em 2010, é isso?")
    saida = await _turno([equipe, confirma, confirma], ["Não"], historico, fatos=fatos, etapa="periododegraca")
    assert "equipe_pelo_mes" in _codigos(saida)
    assert "2010" in str(saida.mensagens) and "analise_humana" not in (saida.sinais or [])
    # A data perto do limite continua com a equipe.
    perto = {**fatos, "demissao_ano": 2019, "seguro_desemprego": "sim"}
    saida = await _turno([equipe, equipe], ["Não lembro"], historico, fatos=perto, etapa="periododegraca")
    assert "equipe_pelo_mes" not in _codigos(saida)
