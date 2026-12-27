"""O salário mínimo muda pela data (dono, 26/12): 2026 = 1.621, 2027 = 1.743, sem mexer nos textos gravados."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from app import conhecimento
from app.cerebro import base_conhecimento, extrator, salario_minimo as sm, turno
from app.contrato import resumo
from app.followup import agente as followup
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import entrada, extrai, produto, resposta

BR = timezone(timedelta(hours=-3))
VESPERA, ANO_NOVO = datetime(2026, 12, 31, 23, 59, tzinfo=BR), datetime(2027, 1, 1, 0, 1, tzinfo=BR)


@pytest.mark.parametrize("antes, depois", [
    ("até R$ 810,50 por pessoa", "até R$ 871,50 por pessoa"), ("De R$ 810,51 a R$ 1.000", "De R$ 871,51 a R$ 1.000"),
    ("**R$ 405,26 a R$ 810,50**", "**R$ 435,76 a R$ 871,50**"), ("(R$ 405,25)", "(R$ 435,75)"),
    ("no mínimo R$ 6.484 no total.", "no mínimo R$ 6.972 no total."), ("| **R$ 1.621,00** |", "| **R$ 1.743,00** |"),
    ("(R$ 1.621 em 2026)", "(R$ 1.743 em 2027)"), ("Em 2026: **no mínimo R$ 6.484 no total** (4 × R$ 1.621)", "Em 2027: **no mínimo R$ 6.972 no total** (4 × R$ 1.743)"),
    ("R$ 178,31 (11% do salário mínimo de 2026)", "R$ 191,73 (11% do salário mínimo de 2027)"),
    ("R$ 2.500 − R$ 1.621 = **R$ 879**", "R$ 2.500 − R$ 1.743 = **R$ 757**"), ('("um salário mínimo" = 1621; "300" = 300)', '("um salário mínimo" = 1743; "300" = 300)'),
])
def test_cada_valor(antes, depois):
    assert sm.atualizar(antes, VESPERA) == antes
    assert sm.atualizar(antes, ANO_NOVO) == depois


@pytest.mark.parametrize("texto", ["R$ 16.210", "R$ 1.621,50", "R$ 1.621.000", "rua 1621", "R$ 879 de aluguel", "R$ 440", "R$ 1.000",
                                   "O INSS ficou mais rápido em 2026", "https://x.com/1621/6484.ogg"])
def test_o_que_nao_e_salario_fica(texto):
    assert sm.atualizar(texto, ANO_NOVO) == texto


def test_vira_a_meia_noite_de_brasilia_e_ano_sem_decreto_fica_no_ultimo():
    assert (sm.atual(VESPERA), sm.atual(ANO_NOVO), sm.atual(date(2029, 1, 1))) == (1621, 1743, 1743)


def test_honorarios_do_escritorio_e_link_nunca_mudam():
    cadastro = {"honorarios": "Mínimo de R$ 1.621", "faq": [{"resposta": "R$ 6.484"}], "_busca": None, "base": True}
    assert sm.atualizar_tudo(cadastro, ANO_NOVO) == {"honorarios": "Mínimo de R$ 1.621", "faq": [{"resposta": "R$ 6.972"}], "_busca": None, "base": True}


@pytest.mark.parametrize("renda, pessoas, em_2026, em_2027", [
    (1621, 2, "qualifica", "qualifica"), (1743, 2, "gastos", "qualifica"), (1700, 2, "gastos", "qualifica"),
    (1750, 2, "gastos", "gastos"), (2100, 2, "acima", "acima")])
def test_faixa_do_bpc(renda, pessoas, em_2026, em_2027):
    bpc, fatos = produto("bpc-loas-autismo"), {"renda_total_reais": renda, "pessoas_na_casa": pessoas}
    sm.usar_o_dia(VESPERA)
    assert turno._faixa_da_renda_bpc(bpc, fatos) == em_2026
    sm.usar_o_dia(ANO_NOVO)
    assert turno._faixa_da_renda_bpc(bpc, fatos) == em_2027


@pytest.mark.parametrize("fala, em_2026, em_2027", [("um salário mínimo", 1621, 1743), ("dois salários", 3242, 3486), ("meio salário", 810, 871), ("1621", 1621, 1621)])
def test_salario_dito_pelo_lead(fala, em_2026, em_2027):
    assert turno.valor_da_renda(fala) == em_2026
    sm.usar_o_dia(ANO_NOVO)
    assert turno.valor_da_renda(fala) == em_2027


@pytest.mark.parametrize("quando, sim, nao", [(VESPERA, "R$ 810,50", "871,50"), (ANO_NOVO, "R$ 871,50", "810,50")])
async def test_a_ia_le_o_valor_do_dia_e_a_fala_do_lead_fica(quando, sim, nao):
    r = resposta("Entendi. Quantas pessoas moram na casa?")
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [r, r]})
    e = replace(entrada(["minha renda é R$ 1.621"], prod=produto("bpc-loas-autismo")), agora=quando,
                instrucoes={"sdr": "Até R$ 810,50 por pessoa qualifica."})
    await turno.processar(modelo, e)
    pedido = next(p for p in modelo.pedidos if p["papel"] == "etapa")
    assert sim in pedido["sistema"] and nao not in pedido["sistema"] and "R$ 1.621" in pedido["conteudo"]
    leitor = next(p for p in modelo.pedidos if p["papel"] == "extrator")["sistema"]
    assert f'= {sm.atual(quando)}' in leitor
    assert e.instrucoes["sdr"] == "Até R$ 810,50 por pessoa qualifica."


def test_base_followup_e_resumo_do_contrato(monkeypatch):
    monkeypatch.setattr(sm, "_hoje", lambda: ANO_NOVO.date())
    busca = type("B", (), {"trechos": [conhecimento.Trecho("doc", "no mínimo R$ 6.484 no total")], "consultou": True})()
    assert "R$ 6.972" in base_conhecimento.bloco(busca)
    assert followup.preencher("no mínimo R$ 6.484", {}) == "no mínimo R$ 6.972"
    prompt = resumo.configuracao({}, {}, "BPC Autismo")["prompt"]
    assert "R$ 871,50" in prompt and "810,50" not in prompt
    assert "= 1743" in extrator.sistema_do_extrator(produto("bpc-loas-autismo"))


# --------------------------------------------------------------------------- salário-maternidade: quando o total pode sair
@pytest.mark.parametrize("fatos, quando, pode", [
    ({"situacao": "gestante"}, ANO_NOVO, True), ({"situacao": "pos_parto", "evento_mes_ano": "01/2027"}, ANO_NOVO, True),
    ({"situacao": "pos_parto", "evento_mes_ano": "12/2026"}, ANO_NOVO, False), ({"situacao": "pos_parto"}, ANO_NOVO, False),
    ({}, ANO_NOVO, False), ({"situacao": "adocao", "evento_mes_ano": "10/2026"}, VESPERA, True),
    ({"situacao": "pos_parto", "evento_mes_ano": "10/2025"}, VESPERA, False)])
def test_quando_o_total_pode(fatos, quando, pode):
    assert sm.pode_dizer_o_total(fatos, quando) is pode


@pytest.mark.parametrize("texto", [
    "Se for aprovado, o valor nunca é menor que 1 salário mínimo por mês, por 4 meses: no mínimo R$ 6.484 no total. O valor exato depende.",
    "por 4 meses (120 dias). Em 2026: **no mínimo R$ 6.484 no total** (4 × R$ 1.621). Diga sempre", "se for aprovado, são no mínimo R$ 6.972 no total, referentes aos 4 meses de licença.",
    "por 4 meses: **no mínimo R$ 6.484 no total** (não em aborto não criminoso)", "Você pode receber R$ 6.972,00.", "dá pelo menos R$ 6484"])
def test_o_total_sai_e_a_frase_fica_inteira(texto):
    saiu = sm.sem_o_total(texto)
    assert "R$" not in saiu and "por 4 meses: nunca" not in saiu and ("salário mínimo" in saiu or "4 meses" in saiu)
    assert sm.sem_o_total("Os honorários são R$ 6.480 e R$ 1.800") == "Os honorários são R$ 6.480 e R$ 1.800"


async def _maternidade(fatos, quando, texto):
    r = resposta(texto)
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [r, r, r]})
    e = replace(entrada(["quanto vou receber?"], prod=produto("salario-maternidade"), fatos=fatos), agora=quando,
                instrucoes={"sdr": "Diga: por 4 meses: no mínimo R$ 6.484 no total."})
    return await turno.processar(modelo, e), next(p for p in modelo.pedidos if p["papel"] == "etapa")["sistema"]


async def test_parto_de_ano_anterior_nao_ouve_o_total_nem_se_a_ia_repetir():
    saida, sistema = await _maternidade({"situacao": "pos_parto", "evento_mes_ano": "11/2026"}, ANO_NOVO, "Se for aprovado, são no mínimo R$ 6.972 no total.")
    assert "6.972" not in sistema and "6.484" not in sistema
    final = " ".join(str(m.get("texto")) for m in saida.mensagens)
    assert "R$" not in final and sm.SEM_O_TOTAL in final


async def test_gestante_ouve_o_total_do_ano():
    saida, sistema = await _maternidade({"situacao": "gestante"}, ANO_NOVO, "Se for aprovado, são no mínimo R$ 6.972 no total.")
    assert "R$ 6.972" in sistema and "R$ 6.972" in " ".join(str(m.get("texto")) for m in saida.mensagens)
    await _maternidade({"situacao": "pos_parto"}, ANO_NOVO, "Certo.")
    _, sistema = await _maternidade({"situacao": "gestante"}, VESPERA, "Certo.")
    assert "R$ 6.484" in sistema                          # a marca de um lead não passa para o seguinte
