"""Bateria da conta de renda do BPC (pedido do dono, 07/12: "nunca errar conta de renda").

Regra: a conta é sempre do sistema. Para cada jeito real de o lead falar a renda, o motor precisa (a) gravar o número
certo em renda_total_reais ou (b) não gravar nada quando não dá para ter certeza. Número ERRADO nunca. A faixa usa
R$ 810,50 (qualifica) e R$ 1.000 (gastos). A IA nunca fala de limite, faixa ou conta com o lead.
Tudo com dados inventados; nenhum dado de lead real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import catalogo, turno

AGORA = datetime(2026, 12, 7, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
PERGUNTA_QUEM = {"autor": "você", "texto": "E dessas pessoas, quem trabalha ou recebe algum dinheiro por mês?"}
PERGUNTA_QUANTO = {"autor": "você", "texto": "E quanto recebe por mês, mais ou menos?"}
NAO_GRAVA = None


class _ProdutoBpc:
    config = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


BPC = catalogo.carregar({"catalogo": {"slug": "bpc-loas-autismo-v2", "portao_de_fatos": False,
                                      "papeis": {"sdr": {"destinos": ["closer", "desqualificado"]}}}})


def _renda(quem: str, quanto: str, renda_casa: str, pessoas: int = 3, extra_hist=(), fatos_extra=None):
    """O lead responde "quem tem renda" e depois "quanto"; o extrator só anotou renda_casa (o caso real)."""
    historico = [PERGUNTA_QUEM, {"autor": "lead", "texto": quem}, PERGUNTA_QUANTO, *extra_hist]
    dados = turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=[quanto], produto=BPC,
                          instrucoes={"sdr": "Siga o roteiro."}, agora=AGORA, fatos={}, modelo_extrator="gpt-4.1-mini",
                          historico=historico)
    saida = turno.Saida()
    saida.fatos_depois.update({"pessoas_na_casa": pessoas, "renda_casa": renda_casa, **(fatos_extra or {})})
    turno._renda_total_pela_fala(dados, _ProdutoBpc(), saida)
    return saida.fatos_depois.get("renda_total_reais")


# (quem tem renda, quanto, renda_casa do extrator, esperado)
CASOS_UMA_RENDA = [
    ("Somente eu.", "1200", "1200", 1200),                        # o caso real de 07/12
    ("só eu", "1.200", "1.200", 1200),
    ("so eu", "R$1200,00", "R$1200,00", 1200),
    ("apenas eu", "1200 reais", "1200 reais", 1200),
    ("só eu", "uns 1200", "uns 1200", 1200),
    ("só eu", "1200 por mês", "1200 por mês", 1200),
    ("só eu trabalho", "1621", "1621", 1621),
    ("eu", "1200", "1200", 1200),                                 # "eu" sozinho à pergunta "quem trabalha"
    ("Eu", "1500", "1500", 1500),
    ("eu só", "1200", "1200", 1200),
    ("só eu", "mil e duzentos", "mil e duzentos", 1200),
    ("só eu", "1,2 mil", "1,2 mil", 1200),
    ("só eu", "1.2k", "1.2k", 1200),
    ("só eu", "um salário", "um salário", 1621),
    ("só eu", "salário mínimo", "salário mínimo", 1621),
    ("só eu", "1 salário mínimo", "1 salário mínimo", 1621),
    ("só eu", "meio salário", "meio salário", 810),
    ("só eu", "dois salários", "dois salários", 3242),
    ("só o meu marido", "2000", "2000", 2000),
    ("só meu marido", "2000", "2000", 2000),
    ("só o pai dele", "2000", "2000", 2000),
    ("somente o pai", "2000", "2000", 2000),
    ("só ele", "2000", "2000", 2000),
    ("o pai dele, só ele", "2000", "2000", 2000),
]


@pytest.mark.parametrize("quem,quanto,renda_casa,esperado", CASOS_UMA_RENDA)
def test_uma_renda_vira_numero_certo(quem, quanto, renda_casa, esperado):
    assert _renda(quem, quanto, renda_casa) == esperado


# Renda zero: muito comum e precisa virar 0 (qualifica).
CASOS_ZERO = [
    ("ninguém trabalha", "nada", "nenhuma"),
    ("ninguém", "não temos renda", "não temos renda"),
    ("ninguém tem renda", "zero", "0"),
    ("nenhum", "nada", "nada"),
]


@pytest.mark.parametrize("quem,quanto,renda_casa", CASOS_ZERO)
def test_renda_zero_vira_zero(quem, quanto, renda_casa):
    assert _renda(quem, quanto, renda_casa) == 0


# Quando NÃO dá para ter certeza, o motor não grava (fica para o extrator ou a IA pergunta). Número errado nunca.
CASOS_INCERTOS = [
    ("só eu", "300 por semana", "300 por semana"),                # semanal: não é 300 por mês
    ("só eu", "50 por dia", "50 por dia"),
    ("só eu", "entre 800 e 1000", "entre 800 e 1000"),
    ("só eu", "1200 e o bolsa família", "1200 e o bolsa família"),
    ("só eu", "depende do mês", "depende do mês"),
    ("eu e meu marido", "1200", "1200"),                          # é só a de um dos dois
    ("meu marido trabalha", "1200", "1200"),
    ("eu e o pai dele", "1200 e 800", "1200 e 800"),              # dois valores: soma é do extrator, não 1200
]


@pytest.mark.parametrize("quem,quanto,renda_casa", CASOS_INCERTOS)
def test_renda_incerta_nao_vira_numero_errado(quem, quanto, renda_casa):
    assert _renda(quem, quanto, renda_casa) is NAO_GRAVA


def test_segunda_renda_contada_depois_nao_vira_so_ela():
    """"Somente eu", "1200" e depois "esqueci, meu marido ganha 800": o extrator pôs renda_casa = "800". Gravar 800
    (ou manter 1200) é conta errada; o certo é 2000 ou não gravar."""
    hist = [{"autor": "lead", "texto": "1200"}, {"autor": "você", "texto": "Certo! Você já tem advogado?"}]
    valor = _renda("Somente eu", "esqueci, meu marido ganha 800", "800", extra_hist=hist)
    assert valor in (2000, None)


def test_correcao_da_renda_recalcula():
    """O sistema gravou 1200 e o lead corrige: "na verdade é 2000". A conta não pode ficar com o valor velho."""
    dados = turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=["na verdade é 2000"],
                          produto=BPC, instrucoes={"sdr": "Siga o roteiro."}, agora=AGORA, fatos={},
                          modelo_extrator="gpt-4.1-mini",
                          historico=[PERGUNTA_QUEM, {"autor": "lead", "texto": "só eu"}, PERGUNTA_QUANTO,
                                     {"autor": "lead", "texto": "1200"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"pessoas_na_casa": 3, "renda_casa": "2000", "renda_total_reais": 1200})
    turno._renda_total_pela_fala(dados, _ProdutoBpc(), saida)
    assert saida.fatos_depois.get("renda_total_reais") in (2000, None)


@pytest.mark.parametrize("renda,pessoas,faixa", [
    (1200, 3, "qualifica"), (0, 4, "qualifica"), (1621, 2, "qualifica"), (810.5, 1, "qualifica"),
    (810.51, 1, "gastos"), (1000, 1, "gastos"), (3000, 3, "gastos"), (1000.01, 1, "acima"), (6500, 3, "acima"),
])
def test_faixas_nas_bordas(renda, pessoas, faixa):
    assert turno._faixa_da_renda_bpc(_ProdutoBpc(), {"renda_total_reais": renda, "pessoas_na_casa": pessoas}) == faixa


# A IA nunca mostra a conta nem fala de limite/faixa com o lead (renda que qualifica ou sem conta ainda).
FALAS_PROIBIDAS = [
    "Com essa renda para 3 pessoas na casa, a conta fica um pouco acima do limite para o BPC.",
    "A renda passa do limite, infelizmente.",
    "Pela renda, ultrapassa o limite do BPC.",
    "Fica fora da faixa do benefício.",
    "A renda de vocês ficou um pouco alta para o BPC.",
    "Dá R$ 400 por pessoa, o que está dentro do limite.",
    "A renda per capita fica em R$ 600.",
    "Está acima do permitido pela lei.",
    "Pela renda, vocês não se enquadram.",
    "O limite de renda do BPC é de 1/4 do salário mínimo.",
]


@pytest.mark.parametrize("fala", FALAS_PROIBIDAS)
def test_fala_de_limite_ou_conta_e_barrada(fala):
    assert turno._FALA_DE_LIMITE.search(turno.normalizar_texto(fala)), fala


@pytest.mark.parametrize("fala", ["Quantas pessoas moram na casa?", "E quanto você recebe por mês, mais ou menos?",
                                  "Você já tem advogado cuidando desse pedido do BPC dela?"])
def test_perguntas_normais_nao_sao_barradas(fala):
    assert not turno._FALA_DE_LIMITE.search(turno.normalizar_texto(fala)), fala
