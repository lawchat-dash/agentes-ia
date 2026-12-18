"""Dono, 18/12 (Cláudia, Sousa & Costa): a equipe falou, a pausa acabou e o lead não respondeu. O toque cancelado volta
de onde parou, 24 h depois da última fala da equipe (app/vigia.followup_depois_da_equipe)."""

import os
from datetime import datetime, timedelta, timezone

import pytest

from app import vigia
from app.banco import postgres
from app.followup import servico
from tests.test_capacidade_e_lacunas import _cenario

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
DESDE = datetime(2020, 1, 1, tzinfo=timezone.utc)


async def _fala(pool, c, autor, quando, texto="x"):
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1, $2, $3, 'texto', $4, $5)""", c.esc, c.lead, autor, texto, quando)


async def _equipe_falou(pool, passo=0, ha=timedelta(hours=1)):
    c = await _cenario(pool)
    c.equipe = datetime.now(timezone.utc) - ha
    await pool.execute("""insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, motivo)
                          values ($1, $2, $3, $4, $5, now(), 'cancelado', 'equipe_falou')""", c.esc, c.lead, c.agente, passo, c.fala_ia)
    await _fala(pool, c, "humano", c.equipe, "gravei um vídeo")
    return c


async def _pendente(pool, c):
    return await pool.fetchrow("select * from agentesia_followups where id_lead = $1 and situacao = 'pendente'", c.lead)


@pytest.fixture
async def pool():
    repo = await postgres.RepositorioPostgres.conectar(URL, max_conexoes=1)
    vigia._tentados_equipe.clear()
    yield repo._pool
    await repo.fechar()


async def _varrer(pool):
    return await vigia.followup_depois_da_equipe(pool, horas=24, desde=DESDE, limite=500)


async def test_volta_de_onde_parou_24h_depois_da_equipe_e_so_uma_vez(pool):
    c = await _equipe_falou(pool, passo=0)
    await _varrer(pool)
    f = await _pendente(pool, c)
    assert f["passo"] == 0 and f["base"] == c.equipe
    assert timedelta(hours=24) <= f["agendado_para"] - c.equipe < timedelta(hours=25)
    await _varrer(pool)
    assert await pool.fetchval("select count(*) from agentesia_followups where id_lead = $1", c.lead) == 2
    assert await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'followup_depois_da_equipe'", c.lead) == 1


async def test_equipe_falou_de_novo_conta_de_novo(pool):
    c = await _equipe_falou(pool)
    await _varrer(pool)
    await servico.cancelar(pool, str(c.lead), "equipe_falou")
    nova = datetime.now(timezone.utc)
    await _fala(pool, c, "humano", nova)
    await _varrer(pool)
    assert (await _pendente(pool, c))["base"] == nova


async def test_quem_nao_entra(pool):
    pausado, respondeu, parar, desq, assinado, outro_motivo = [await _equipe_falou(pool) for _ in range(6)]
    await pool.execute("update agentesia_leads set estado = 'pausado', motivo_estado = 'humano_assumiu' where id = $1", pausado.lead)
    await _fala(pool, respondeu, "lead", datetime.now(timezone.utc))
    await pool.execute("update agentesia_mensagens set texto = 'pare de me mandar mensagem' where id_lead = $1 and autor = 'lead'", parar.lead)
    etapa = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, 'desqualificado', 5) returning id",
                                desq.agente)
    await pool.execute("update agentesia_leads set id_etapa = $2 where id = $1", desq.lead, etapa)
    await pool.execute("""insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao)
                          values ($1, $2, 1, '{}'::jsonb, 'h', 'assinado')""", assinado.esc, assinado.lead)
    await pool.execute("update agentesia_followups set motivo = 'limite_sem_resposta' where id_lead = $1", outro_motivo.lead)
    await _varrer(pool)
    for c in (pausado, respondeu, parar, desq, assinado, outro_motivo):
        assert await _pendente(pool, c) is None


async def test_espera_a_mensagem_agendada_da_equipe(pool, monkeypatch):
    c = await _equipe_falou(pool)

    async def tem(*_a):
        return True
    with monkeypatch.context() as m:
        m.setattr(servico, "tem_mensagem_agendada", tem)
        await _varrer(pool)
    assert await _pendente(pool, c) is None
    await _varrer(pool)                                  # a fila da equipe acabou: agora entra
    assert await _pendente(pool, c) is not None


async def test_nao_mexe_no_que_e_de_antes_da_regra(pool):
    c = await _equipe_falou(pool)
    await vigia.followup_depois_da_equipe(pool, horas=24, desde=datetime.now(timezone.utc), limite=500)
    assert await _pendente(pool, c) is None
