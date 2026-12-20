"""Dono, 19/12: "Te chamo na segunda" é gatilho de follow-up futuro: pula os toques curtos e sai o de 24 h, no dia."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from app.banco import postgres
from app.followup import agente as agente_fu, regras, servico
from tests.test_capacidade_e_lacunas import _cenario

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


def _config(*horas):
    return regras.Config(ativo=True, passos=[regras.Passo(h) for h in horas])


@pytest.mark.parametrize("horas, passo", [((1, 24, 72, 168), 1), ((1, 6, 24, 72), 2), ((1, 5, 20, 72, 168), 2), ((1, 3), 1)])
def test_o_toque_de_outro_dia_e_o_de_24_horas(horas, passo):
    assert regras.passo_de_outro_dia(_config(*horas)) == passo


def test_a_retomada_lembra_o_combinado():
    conversa = [{"autor": "ia", "texto": "Qual era a sua profissão?"}, {"autor": "lead", "texto": "Podemos falar segunda-feira"},
                {"autor": "ia", "texto": "Combinado, Sidney! Te chamo na segunda-feira."}]
    assert "Como combinamos" in agente_fu.ponto_da_retomada(conversa, "sdr")
    assert "Como combinamos" in agente_fu.ponto_da_retomada(conversa + [{"autor": "lead", "texto": "ok"}], "sdr")
    # O toque já saiu: o seguinte não lembra o combinado de novo.
    depois = conversa + [{"autor": "ia", "texto": "Oi, Sidney! Como combinamos, voltei. Qual era a sua profissão?"}]
    assert "Como combinamos" not in agente_fu.ponto_da_retomada(depois, "sdr")


@pytest.fixture
async def pool():
    repo = await postgres.RepositorioPostgres.conectar(URL, max_conexoes=1)
    yield repo._pool
    await repo.fechar()


async def _pendente(pool, c):
    return await pool.fetchrow("select * from agentesia_followups where id_lead = $1 and situacao = 'pendente'", c.lead)


async def _com_cadencia(pool, c, *horas):
    await pool.execute("update agentesia_agentes set config = jsonb_set(config, '{followup}', $2::jsonb) where id = $1", c.agente,
                       json.dumps({"ativo": True, "passos": [{"apos_horas": h, "modo": "ia"} for h in horas]}))


@precisa_pg
async def test_sai_o_de_24_horas_no_dia_combinado_e_o_ok_nao_desfaz(pool):
    c = await _cenario(pool)
    await _com_cadencia(pool, c, 1, 6, 24, 72)
    base = datetime.now(timezone.utc)
    alvo = base + timedelta(days=3)
    await servico.agendar(pool, str(c.lead), base)
    await servico.no_dia_combinado(pool, str(c.lead), alvo, base)
    f = await _pendente(pool, c)
    assert f["passo"] == 2 and f["agendado_para"] >= alvo - timedelta(seconds=5) and f["agendado_para"] < alvo + timedelta(days=2)

    # O lead só agradece e a IA responde: continua o toque de 24 h, no dia combinado.
    await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, criado_em)
                          values ($1, $2, 'pausa_temporaria', 'info', 'lead', 'x', '{"horas": 72}', $3)""", c.esc, c.lead, base)
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1, $2, 'lead', 'texto', 'ok', $3)""", c.esc, c.lead, base + timedelta(seconds=30))
    await servico.agendar(pool, str(c.lead), base + timedelta(minutes=1))
    f = await _pendente(pool, c)
    assert f["passo"] == 2 and f["agendado_para"] >= alvo - timedelta(seconds=5)


@precisa_pg
async def test_pausa_curta_continua_no_primeiro_toque(pool):
    c = await _cenario(pool)
    await _com_cadencia(pool, c, 1, 24, 72)
    base = datetime.now(timezone.utc)
    await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, criado_em)
                          values ($1, $2, 'pausa_temporaria', 'info', 'lead', 'x', '{"horas": 4}', $3)""", c.esc, c.lead, base)
    await servico.agendar(pool, str(c.lead), base)
    assert (await _pendente(pool, c))["passo"] == 0


async def test_o_motor_marca_o_dia_e_nao_adia_o_toque_curto():
    from types import SimpleNamespace

    from app.pipeline import Atendimento
    from tests.test_pipeline import SIMPLES, montar

    atendimento, repo, _ = montar(SIMPLES)
    repo.followups = []
    await Atendimento._agendar_followup(atendimento, "l1", SimpleNamespace(contexto={"pausa_temporaria": {"horas": 42}}))
    assert [x[0] for x in repo.followups] == ["agendar", "outro_dia"]
    assert timedelta(hours=41) < repo.followups[1][2] - datetime.now(timezone.utc) <= timedelta(hours=42)
    repo.followups = []
    await Atendimento._agendar_followup(atendimento, "l1", SimpleNamespace(contexto={"pausa_temporaria": {"horas": 4}}))
    assert [x[0] for x in repo.followups] == ["agendar", "adiar"]
