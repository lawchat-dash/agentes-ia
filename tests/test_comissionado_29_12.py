"""Dono, 29/12: comissionado do serviço público na data do acidente desqualifica no Auxílio-Acidente, mesmo com INSS."""
from __future__ import annotations

import pytest

from app.cerebro import extrator, turno
from tests.test_auditoria_25_12 import _m
from tests.test_graves_20_12_b import AA, ent
from tests.test_qualifica_14_12 import extrai, resposta
from tests.test_resposta_curta import _produto

VINCULO = "Na época do acidente, você trabalhava de carteira assinada?"
REGIME = "No seu contracheque, o desconto da previdência era do INSS ou de um regime próprio (militar, da prefeitura ou do estado)?"


def _vinculo(historico, novas, produto=None, lido=None):
    ext = extrator.Extracao(bruto={})
    ext.fatos = [extrator.FatoExtraido("vinculo_na_data", lido, novas[0])] if lido else []
    extrator.pela_pergunta(ext, historico, novas, {}, produto or AA)
    return next((f.valor for f in ext.fatos if f.chave == "vinculo_na_data"), None)


@pytest.mark.parametrize("historico,novas", [
    ([_m("você", VINCULO)], ["Eu era cargo comissionado na prefeitura"]),
    ([_m("você", VINCULO)], ["Não, era cargo de confiança do estado, mas descontava INSS"]),
    ([_m("você", VINCULO), _m("lead", "era comissionado na câmara"), _m("você", REGIME)], ["Era INSS"]),
    ([_m("você", VINCULO), _m("lead", "trabalhava na prefeitura"), _m("você", REGIME)], ["INSS, eu era comissionada"]),
])
def test_comissionado_desqualifica_mesmo_com_inss(historico, novas):
    assert _vinculo(historico, novas) == "servidor_estatutario"


@pytest.mark.parametrize("historico,novas", [
    ([_m("você", VINCULO)], ["Era vendedor comissionado numa loja"]),
    ([_m("você", VINCULO)], ["Tinha cargo de confiança na empresa, carteira assinada"]),
    ([_m("você", VINCULO)], ["Sim, de carteira assinada. Hoje sou comissionado na prefeitura"]),
    ([_m("você", VINCULO)], ["Não era comissionado, era contrato temporário da prefeitura"]),
    ([_m("você", VINCULO), _m("lead", "contrato temporário na prefeitura"), _m("você", REGIME)], ["Era INSS"]),
])
def test_quem_nao_e_comissionado_continua(historico, novas):
    assert _vinculo(historico, novas, lido="clt") != "servidor_estatutario"


async def test_a_ia_e_orientada_a_desqualificar():
    from app.modelo import ModeloFalso

    historico = [_m("você", VINCULO), _m("lead", "era comissionado na prefeitura"), _m("você", REGIME)]
    segue = {**resposta("Maravilha!", "Posso te explicar como funciona?"), "transferir_para": "closer"}
    recusa = {**resposta("Pelo que você contou, não vamos conseguir seguir com o seu caso."), "transferir_para": "desqualificado"}
    saida = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": [segue, recusa, recusa]}),
                                  ent(["Era INSS"], historico, fatos={"sequela": "sim", "tem_advogado_no_caso": "nao"}))
    assert saida.fatos_depois["vinculo_na_data"] == "servidor_estatutario" and saida.etapa_depois == "desqualificado"
