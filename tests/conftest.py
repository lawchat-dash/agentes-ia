"""Opções do teste do agente (app/avaliacao). Sem --real, nada chama a IA de verdade.

  --real          libera os testes marcados com @pytest.mark.ia (custam)
  --rodadas N     rodadas por cenário no modo real
  --teto-usd X    teto de custo da bateria (obrigatório com --real)
  --regravar      no modo real, regrava os cassetes (avaliacao/cassetes/) e as transcrições
"""

from types import SimpleNamespace

import pytest


def pytest_addoption(parser):
    grupo = parser.getgroup("avaliacao", "teste do agente (app/avaliacao)")
    grupo.addoption("--real", action="store_true", default=False, help="roda os testes que chamam o modelo real (custa)")
    grupo.addoption("--rodadas", type=int, default=1, help="rodadas por cenário no modo real")
    grupo.addoption("--teto-usd", type=float, default=None, dest="teto_usd", help="teto de custo da bateria em US$")
    grupo.addoption("--regravar", action="store_true", default=False, help="regrava os cassetes no modo real")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--real"):
        return
    pular = pytest.mark.skip(reason="chama o modelo real (custa): rode com --real --teto-usd X")
    for item in items:
        if item.get_closest_marker("ia") is not None:
            item.add_marker(pular)


@pytest.fixture
def opcoes_avaliacao(request):
    opcao = request.config.getoption
    return SimpleNamespace(real=opcao("--real"), rodadas=opcao("--rodadas"), teto_usd=opcao("teto_usd"),
                           regravar=opcao("--regravar"))


@pytest.fixture(autouse=True)
def _salario_de_2026(monkeypatch):
    """As contas dos testes são com o salário mínimo de 2026, mesmo rodando noutro ano."""
    from datetime import date

    from app.cerebro import salario_minimo

    monkeypatch.setattr(salario_minimo, "_hoje", lambda: date(2026, 12, 20))
    salario_minimo.usar_o_dia(None)
    salario_minimo._sem_total.set(False)


@pytest.fixture(autouse=True)
def _sem_cache_curto(monkeypatch):
    """Os apps dos testes montam só os routers (sem o middleware que apaga o cache curto ao escrever): sem cache aqui.
    tests/test_cache_curto.py liga de novo para testar o próprio cache."""
    from app.gestao import cache_curto
    monkeypatch.setattr(cache_curto, "LIGADO", False)
    cache_curto.limpar_todos()


@pytest.fixture(autouse=True)
def _limite_negativo_zero(monkeypatch, request):
    """Os testes antigos de saldo pausam em R$ 0; a margem de -R$ 20 (dono, 11/12) tem testes próprios (marca 'limite20')."""
    if request.node.get_closest_marker("limite20"):
        return
    from app import cobranca
    monkeypatch.setattr(cobranca, "LIMITE_NEGATIVO_BRL", 0.0)


# 20/12: no Auxílio-Acidente a passagem ao Closer espera as perguntas obrigatórias (sequela, documento, carteira,
# advogado). Estes arquivos testam OUTRA coisa (troca de etapa, portão, contrato, avaliador) com um lead de uma frase só ou
# um roteiro de teste que nunca faz essas perguntas. A regra tem testes próprios em test_auditoria_7dias_qualificacao.py.
_SEM_AS_PERGUNTAS_ANTES_DO_CLOSER = (
    "test_avaliacao", "test_correcoes_avaliacao_avisos", "test_leva1_motor", "test_e2e_", "test_pontes_ponta_a_ponta",
    "test_resposta_curta")


@pytest.fixture(autouse=True)
def _perguntas_antes_do_closer(monkeypatch, request):
    if request.node.path.name.startswith(_SEM_AS_PERGUNTAS_ANTES_DO_CLOSER):
        from app.cerebro import turno
        monkeypatch.setattr(turno, "_falta_antes_do_closer_aa", lambda *_: [])
        monkeypatch.setattr(turno, "_renda_nunca_perguntada_bpc", lambda *_: None)      # BPC: a renda da casa


@pytest.fixture(autouse=True)
def _lembrete_a_qualquer_hora(monkeypatch, request):
    """O lembrete do contrato só sai das 8h às 20h: os testes do envio não podem depender da hora em que rodam."""
    if "auditoria_26_12" not in request.node.nodeid:
        from app import acoes
        monkeypatch.setattr(acoes, "minutos_ate_o_horario", lambda agora: 0)
