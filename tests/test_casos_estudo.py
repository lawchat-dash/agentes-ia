"""Casos para estudo (dono, 12/12): o lead marcado "Não tem direito" na conferência vai para a lista do Placar com o
motivo; "estudado" tira dos pendentes e dá para reabrir; desfazer a conferência tira da lista. Só a equipe LawChat.

Só roda com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py).
"""

import os
import uuid

import pytest

from app.gestao.rotas_equipe_ia import api as api_equipe
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")


@pg
async def test_sem_direito_vai_para_estudo(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(api_equipe)
    pool = banco._pool
    marca = uuid.uuid4().hex[:6]
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"Estudo {marca}")
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9])
    agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome) values ($1, $2, 'Laura') returning id", esc, canal)
    contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, $2, $3) returning id",
                                  esc, f"Eilane {marca}", "5511" + str(uuid.uuid4().int)[:9])
    lead = str(await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente) values ($1, $2, $3, $4) returning id",
                                   esc, contato, canal, agente))
    await _entrar(cliente, email_admin, "senha-admin-123")
    h = {"x-escritorio": str(esc)}

    r = await cliente.post("/api/equipe-ia/conferir", headers=h,
                           json={"id_lead": lead, "assinou": True, "sem_direito": True, "motivo": "sem documentação médica"})
    assert r.status_code == 200, r.text
    d = (await cliente.get("/api/admin/equipe-ia/estudo", params={"escritorio": str(esc)})).json()
    assert d["a_estudar"] == 1 and d["casos"][0]["id"] == lead and d["casos"][0]["motivo"] == "sem documentação médica"
    assert d["casos"][0]["agente"] == "Laura" and d["casos"][0]["estudado"] is False
    # sem_direito força "não assinou", mesmo se vier assinou=true
    assert await pool.fetchval("select (detalhe->>'assinou')::boolean from agentesia_eventos where id_lead = $1::uuid "
                               "and tipo = 'contrato_conferido' order by criado_em desc limit 1", lead) is False

    assert (await cliente.post(f"/api/admin/equipe-ia/estudo/{lead}", headers=h, json={"estudado": True})).status_code == 200
    d = (await cliente.get("/api/admin/equipe-ia/estudo", params={"escritorio": str(esc)})).json()
    assert d["a_estudar"] == 0 and d["casos"][0]["estudado"] is True
    await cliente.post(f"/api/admin/equipe-ia/estudo/{lead}", headers=h, json={"estudado": False})
    assert (await cliente.get("/api/admin/equipe-ia/estudo", params={"escritorio": str(esc)})).json()["a_estudar"] == 1

    # Desfez a conferência: sai da lista.
    await cliente.post("/api/equipe-ia/conferir", headers=h, json={"id_lead": lead, "assinou": None})
    assert (await cliente.get("/api/admin/equipe-ia/estudo", params={"escritorio": str(esc)})).json()["casos"] == []
