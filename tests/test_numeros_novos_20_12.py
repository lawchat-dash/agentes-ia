"""20/12: número que não está na conta é registrado uma vez por dia (com o número), e a rotina diária traz os números
novos sem desligar nenhum que já atende."""

import asyncio
import os

import pytest

from app import pipeline
from tests.test_pipeline import SIMPLES, montar, webhook


async def test_numero_desconhecido_registra_uma_vez():
    pipeline._NUMERO_DESCONHECIDO.clear()
    atendimento, repo, _ = montar(SIMPLES)
    for texto in ("oi", "tem alguém?", "olá"):
        assert (await atendimento.receber(webhook(texto, para="5511000000000")))["motivo"] == "canal_nao_cadastrado"
    avisos = [e for e in repo.eventos if e["tipo"] == "canal_nao_cadastrado"]
    assert len(avisos) == 1 and "5511000000000" in avisos[0]["descricao"]


URL = os.environ.get("AGENTESIA_TESTE_PG_URL")


@pytest.mark.skipif(not URL, reason="sem banco de teste")
def test_rotina_diaria_acrescenta_e_nao_desliga():
    import asyncpg
    from app.gestao.repositorio import RepositorioGestao

    async def rodar():
        pool = await asyncpg.create_pool(URL, min_size=1, max_size=2, statement_cache_size=0)
        try:
            esc = str(await pool.fetchval("insert into agentesia_escritorios (nome) values ('Números 20/12') returning id"))
            repo = RepositorioGestao(pool)
            c1 = {"id": "c1-2012", "numero_normalizado": "5548900000001", "tipo": "nao_oficial", "ativo": True}
            c2 = {"id": "c2-2012", "numero_normalizado": "5548900000002", "tipo": "nao_oficial", "ativo": True}
            await repo.sincronizar_canais(esc, [c1])
            # a lista veio sem o c1 (ou com ele "desligado"): continua ligado, e o novo entra
            r = await repo.sincronizar_canais(esc, [c2], desligar=False)
            assert {x["numero_normalizado"]: x["ativo"] for x in r} == {"5548900000001": True, "5548900000002": True}
            r = await repo.sincronizar_canais(esc, [{**c1, "ativo": False}], desligar=False)
            assert all(x["ativo"] for x in r)
            # o botão Sincronizar continua valendo como antes
            r = await repo.sincronizar_canais(esc, [c2])
            assert {x["numero_normalizado"]: x["ativo"] for x in r} == {"5548900000001": False, "5548900000002": True}
            await pool.execute("delete from agentesia_canais where id_escritorio = $1::uuid", esc)
            await pool.execute("delete from agentesia_escritorios where id = $1::uuid", esc)
        finally:
            await pool.close()
    asyncio.run(rodar())
