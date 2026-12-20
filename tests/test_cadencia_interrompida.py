"""Dono, 19/12: lead concluído por 24 h sem resposta tem de ficar com follow-up agendado. Quem parou no meio da cadência
(o antigo limite de 2 toques de quem nunca respondeu) volta de onde parou (app/vigia.cadencia_interrompida)."""

import os
from datetime import datetime, timedelta, timezone

import pytest

from app import vigia
from app.banco import postgres
from tests.test_capacidade_e_lacunas import _cenario

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


def _ha(**k):
    return datetime.now(timezone.utc) - timedelta(**k)


async def _toque(pool, passo, base, enviado, situacao="enviado", motivo=None):
    c = await _cenario(pool)
    await pool.execute("""update agentesia_agentes set config = jsonb_set(config, '{followup,passos}',
                          '[{"apos_horas": 1}, {"apos_horas": 24}, {"apos_horas": 72}, {"apos_horas": 168}]'::jsonb) where id = $1""", c.agente)
    await pool.execute("update agentesia_mensagens set enviada_em = $2::timestamptz - interval '1 minute' where id_lead = $1", c.lead, base)
    await pool.execute("update agentesia_mensagens set enviada_em = $2 where id_lead = $1 and autor = 'ia'", c.lead, enviado)
    await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = $2::timestamptz - interval '1 minute' where id = $1", c.lead, base)
    await pool.execute("""insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, motivo, enviado_em)
                          values ($1, $2, $3, $4, $5, $6, $7, $8, $9)""", c.esc, c.lead, c.agente, passo, base, enviado, situacao,
                       motivo, enviado if situacao == "enviado" else None)
    return c


async def _pendente(pool, c):
    return await pool.fetchrow("select * from agentesia_followups where id_lead = $1 and situacao = 'pendente'", c.lead)


@pytest.fixture
async def pool():
    repo = await postgres.RepositorioPostgres.conectar(URL, max_conexoes=1)
    vigia._tentados_cadencia.clear()
    yield repo._pool
    await repo.fechar()


async def test_agenda_o_proximo_no_horario_da_cadencia_e_so_uma_vez(pool):
    base = _ha(hours=30)
    c = await _toque(pool, 1, base, _ha(hours=6))
    await vigia.cadencia_interrompida(pool, limite=500)
    f = await _pendente(pool, c)
    assert f["passo"] == 2 and f["base"] == base and f["agendado_para"] >= base + timedelta(hours=71)
    vigia._tentados_cadencia.clear()
    await vigia.cadencia_interrompida(pool, limite=500)
    assert await pool.fetchval("select count(*) from agentesia_followups where id_lead = $1 and situacao = 'pendente'", c.lead) == 1


async def test_toque_que_passou_da_hora_sai_espalhado(pool):
    c = await _toque(pool, 2, _ha(days=5), _ha(days=4), "cancelado", "limite_sem_resposta")
    await vigia.cadencia_interrompida(pool, limite=500)
    f = await _pendente(pool, c)
    assert f["passo"] == 2 and f["agendado_para"] > datetime.now(timezone.utc) + timedelta(hours=23)
    assert f["base"] <= datetime.now(timezone.utc)


async def test_quem_nao_entra(pool):
    base, saiu = _ha(hours=30), _ha(hours=6)
    terminou = await _toque(pool, 3, base, saiu)
    respondeu, equipe, parar, pausado = [await _toque(pool, 1, base, saiu) for _ in range(4)]
    antigo = await _toque(pool, 1, _ha(days=12), _ha(days=11))
    recusou = await _toque(pool, 1, base, saiu, "cancelado", "lead_recusou_seguir")
    for c, autor in ((respondeu, "lead"), (equipe, "humano")):
        await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                              values ($1, $2, $3, 'texto', 'oi', now())""", c.esc, c.lead, autor)
    await pool.execute("update agentesia_mensagens set texto = 'pare de me mandar mensagem' where id_lead = $1 and autor = 'lead'", parar.lead)
    await pool.execute("update agentesia_leads set estado = 'pausado', motivo_estado = 'humano_assumiu' where id = $1", pausado.lead)
    await vigia.cadencia_interrompida(pool, limite=500)
    for c in (terminou, respondeu, equipe, parar, pausado, antigo, recusou):
        assert await _pendente(pool, c) is None


async def test_limite_do_escritorio_vale_e_reavalia_quando_ele_muda(pool):
    c = await _toque(pool, 1, _ha(hours=30), _ha(hours=6))
    limite = "update agentesia_agentes set config = jsonb_set(config, '{followup,limites}', $2::jsonb) where id = $1"
    await pool.execute(limite, c.agente, '{"max_toques_sem_resposta": 2}')
    await vigia.cadencia_interrompida(pool, limite=500)
    assert await _pendente(pool, c) is None
    await pool.execute(limite, c.agente, '{"max_toques_sem_resposta": 0}')
    await vigia.cadencia_interrompida(pool, limite=500)
    assert (await _pendente(pool, c))["passo"] == 2
