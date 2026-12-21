"""Saldo infinito (dono, 21/12): conta acima do Diamante mostra ∞ e não conhece a área "Créditos da IA"; só a LawChat vê."""
from __future__ import annotations

import uuid

import pytest

from app import cobranca
from app.cobranca import rotas as rc
from app.cobranca import rotas_pagamento as rp
from tests.test_execucoes import _semear
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

FECHADAS = ["/api/carteira", "/api/carteira/consumo", "/api/carteira/painel", "/api/carteira/conversas",
            "/api/carteira/extrato", "/api/carteira/recargas", "/api/carteira/pagamento"]


async def test_cliente_nao_ve_creditos_e_a_lawchat_ve(ambiente):  # noqa: F811
    cliente, _s, email_admin, banco = ambiente
    pool = banco._pool
    app = cliente._transport.app
    app.include_router(rc.api)
    app.include_router(rp.api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Conta Infinita", f"Ana {uuid.uuid4().hex[:6]}", f"55319{uuid.uuid4().int % 10**8:08d}")
    esc = a["escritorio"]
    admin, gestor = {"x-escritorio": esc}, {"x-escritorio": esc, "x-visao": "gestor"}
    # Sem dinheiro e no pré-pago: a IA estaria pausada.
    await pool.execute("""insert into agentesia_carteiras (id_escritorio, modo, saldo_brl) values ($1::uuid, 'pre_pago', -50)
                          on conflict (id_escritorio) do update set modo = 'pre_pago', saldo_brl = -50""", esc)
    cobranca.esquecer(esc)
    assert await cobranca.bloqueado(pool, esc) is True
    r = (await cliente.get("/api/carteira/estado", headers=gestor)).json()
    assert r["bloqueado"] is True and "infinito" not in r
    for rota in FECHADAS:
        assert (await cliente.get(rota, headers=gestor)).status_code == 200, rota

    r = await cliente.patch(f"/api/admin/carteiras/{esc}", json={"saldo_infinito": True})
    assert r.status_code == 200 and r.json()["infinito"] is True and r.json()["bloqueado"] is False
    rc._CACHE_ESTADO.__init__(15)
    assert await cobranca.bloqueado(pool, esc) is False
    assert await cobranca.percentual_restante(pool, esc) is None
    r = (await cliente.get("/api/carteira/estado", headers=gestor)).json()
    assert r["infinito"] is True and r["ver_creditos"] is False and r["bloqueado"] is False and "disponivel_brl" not in r
    for rota in FECHADAS:
        assert (await cliente.get(rota, headers=gestor)).status_code == 404, rota
        assert (await cliente.get(rota, headers=admin)).status_code == 200, rota
    assert (await cliente.post("/api/carteira/recargas", headers=gestor, json={"valor_brl": 100})).status_code == 404
    assert (await cliente.get("/api/carteira/estado", headers=admin)).json()["ver_creditos"] is True
    linha = next(c for c in (await cliente.get("/api/admin/carteiras")).json() if c["id_escritorio"] == esc)
    assert linha["infinito"] is True
    antes = await pool.fetchval("select count(*) from agentesia_acoes where id_escritorio = $1::uuid and tipo = 'aviso_consumo'", esc)
    await cobranca.mandar_avisos(pool)
    assert await pool.fetchval("select count(*) from agentesia_acoes where id_escritorio = $1::uuid and tipo = 'aviso_consumo'", esc) == antes

    r = await cliente.patch(f"/api/admin/carteiras/{esc}", json={"saldo_infinito": False})
    assert r.json()["infinito"] is False and r.json()["bloqueado"] is True
    assert (await cliente.get("/api/carteira", headers=gestor)).status_code == 200


def test_toda_rota_de_creditos_do_cliente_passa_pela_porta():
    """Rota nova em /api/carteira sem a porta voltaria a mostrar créditos para quem não tem."""
    for rota in [*rc.api.routes, *rp.api.routes]:
        if rota.path.startswith("/api/carteira") and rota.path != "/api/carteira/estado":
            assert any(d.call is rc._creditos for d in rota.dependant.dependencies), rota.path


@pytest.mark.parametrize("infinito,bloqueia", [(True, False), (False, True)])
def test_infinito_nunca_pausa(infinito, bloqueia):
    assert cobranca.Situacao("pre_pago", -500.0, 0.0, 0.0, True, infinito).bloqueado is bloqueia
