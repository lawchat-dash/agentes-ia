"""Escritório sem token da LawChat (dono, 17/12): o agendador identifica a conta pelo company id (id_conta_helena),
gera o token pelo parceiro uma vez só (mesmo com dois pedidos ao mesmo tempo), guarda no cofre e em Integrações.
Só roda com AGENTESIA_TESTE_PG_URL."""

import asyncio
import json
import os
import uuid

import httpx
import pytest

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


@pytest.mark.asyncio
async def test_sem_token_gera_pelo_company_id_uma_vez(monkeypatch):
    from app.agendador.banco import RepoAgendador, abrir_pool, fechar_pool
    from app.agendador.servico import Agendador
    from app.banco.postgres import token_helena

    pedidos: list[tuple[str, str, dict]] = []

    def helena(pedido: httpx.Request) -> httpx.Response:
        corpo = json.loads(pedido.content or b"{}") if pedido.content else {}
        pedidos.append((pedido.method, pedido.url.path, corpo, pedido.headers.get("authorization")))
        if pedido.method == "POST" and pedido.url.path.endswith("/tokens"):
            return httpx.Response(200, json={"token": "tok-gerado-1234"})
        return httpx.Response(404, json={})

    monkeypatch.setenv("AGENTESIA_HELENA_TOKEN_PARCEIRO", "pn_parceiro")
    pool = await abrir_pool(URL)
    conta = str(uuid.uuid4())
    esc = await pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena) values ('Sem token', $1::uuid) returning id::text", conta)
    sem_conta = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Sem conta') returning id::text")
    http = httpx.AsyncClient(transport=httpx.MockTransport(helena))
    try:
        ag = Agendador(RepoAgendador(pool), helena_url="https://helena.teste", http=http)
        a, b = await asyncio.gather(ag.helena(esc), Agendador(RepoAgendador(pool), helena_url="https://helena.teste", http=http).helena(esc))
        assert a._token == b._token == "Bearer tok-gerado-1234"
        criados = [p for p in pedidos if p[0] == "POST"]
        assert len(criados) == 1, criados                                  # dois pedidos, um token só
        assert criados[0][1] == f"/core/v1/company/{conta}/tokens"
        assert criados[0][2] == {"name": "IA LawChat"} and criados[0][3] == "Bearer pn_parceiro"
        async with pool.acquire() as c:
            assert await token_helena(c, esc) == "tok-gerado-1234"
        integ = await pool.fetchrow("select situacao, final_segredo from agentesia_integracoes where id_escritorio = $1::uuid and tipo = 'helena'", esc)
        assert integ["situacao"] == "ok" and integ["final_segredo"] == "1234"

        # sem company id não há o que gerar: continua pedindo o cadastro, sem chamar a Helena
        from app.agendador.servico import ErroAcesso
        with pytest.raises(ErroAcesso):
            await ag.helena(sem_conta)
        assert len([p for p in pedidos if p[0] == "POST"]) == 1

        # sem token de parceiro no servidor: nada é gerado
        monkeypatch.delenv("AGENTESIA_HELENA_TOKEN_PARCEIRO")
        outro = await pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena) values ('Outro', $1::uuid) returning id::text", str(uuid.uuid4()))
        with pytest.raises(ErroAcesso):
            await Agendador(RepoAgendador(pool), helena_url="https://helena.teste", http=http).helena(outro)
        await pool.execute("delete from agentesia_escritorios where id = $1::uuid", outro)
    finally:
        await http.aclose()
        await pool.execute("delete from agentesia_integracoes where id_escritorio = any($1::uuid[])", [esc, sem_conta])
        await pool.execute("delete from agentesia_escritorios where id = any($1::uuid[])", [esc, sem_conta])
        await fechar_pool(pool)
