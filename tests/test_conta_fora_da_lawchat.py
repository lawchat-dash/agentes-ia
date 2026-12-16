"""16/12 (dono, Cibelle e Eloisa): conta cancelada na LawChat some da lista do parceiro e ficava 'ativo' aqui.
Agora a sincronização encerra a conta que saiu da lista, mas só se não tem plano nem agente ativo."""

from __future__ import annotations

import os
import uuid

import asyncpg
import pytest

from app.gestao import sincronizar_conta as sc

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


async def test_conta_que_saiu_da_lista_e_encerrada_so_sem_ia():
    pool = await asyncpg.create_pool(URL, min_size=1, max_size=2, statement_cache_size=0)
    try:
        sumiu, com_plano = str(uuid.uuid4()), str(uuid.uuid4())
        id_sumiu = await pool.fetchval(
            "insert into agentesia_escritorios (nome, id_conta_helena, situacao) values ('Sumiu Teste', $1::uuid, 'ativo') returning id", sumiu)
        id_plano = await pool.fetchval(
            "insert into agentesia_escritorios (nome, id_conta_helena, situacao) values ('Com Plano Teste', $1::uuid, 'ativo') returning id", com_plano)
        plano = await pool.fetchval("select id from agentesia_planos limit 1")
        await pool.execute("insert into agentesia_carteiras (id_escritorio, id_plano) values ($1, $2) "
                           "on conflict (id_escritorio) do update set id_plano = excluded.id_plano", id_plano, plano)
        # A lista da LawChat traz todas as outras contas ativas do banco de teste, menos as duas daqui.
        outras = [str(r[0]) for r in await pool.fetch(
            "select id_conta_helena from agentesia_escritorios where situacao = 'ativo' and id_conta_helena is not null "
            "and id not in ($1, $2)", id_sumiu, id_plano)]
        lista = [{"id": i} for i in outras] + [{"id": str(uuid.uuid4())} for _ in range(5)]
        saida = await sc._contas_que_sairam(pool, lista, None)
        assert "Sumiu Teste" in saida["encerradas"]
        assert "Com Plano Teste" in saida["com_ia"]
        assert await pool.fetchval("select situacao from agentesia_escritorios where id = $1", id_sumiu) == "encerrado"
        assert await pool.fetchval("select situacao from agentesia_escritorios where id = $1", id_plano) == "ativo"
        # Lista curta demais (resposta ruim da LawChat): não encerra nada.
        assert await sc._contas_que_sairam(pool, [{"id": str(uuid.uuid4())}], None) == {"encerradas": [], "com_ia": []}
    finally:
        await pool.execute("update agentesia_escritorios set situacao = 'encerrado' where nome in ('Com Plano Teste')")
        await pool.close()
