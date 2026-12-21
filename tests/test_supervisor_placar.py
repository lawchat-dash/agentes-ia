"""Placar › Supervisor (dono, 20/12): tudo o que o supervisor julgou aparece, com o caminho até ligar sozinho."""
from __future__ import annotations

import json
import uuid

from app import supervisor
from app.gestao import rotas_placar as pl
from tests.test_execucoes import _semear
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)


async def test_quadro_do_supervisor(ambiente, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AGENTESIA_SUPERVISOR", "auto")
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(pl.api)
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Supervisor A", f"Maria Sup {uuid.uuid4().hex[:6]}", "5531977770091")
    vazio = (await cliente.get(f"/api/admin/placar/supervisor?escritorio={a['escritorio']}")).json()
    assert vazio["julgadas"] == 0
    for veredito, de, para, agiu in (("certa", "sdr", "closer", ""), ("errada", "sdr", "desqualificado", ""),
                                      ("errada", "sdr", "closer", "segurou"), ("duvida", "closer", "desqualificado", "")):
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3, 'info', 'lawchat', 'x', $4::jsonb)""", a["escritorio"], a["lead"], supervisor.EVENTO,
            json.dumps({"veredito": veredito, "de": de, "para": para, "modo": "silencioso", "agiu": agiu,
                        "explicacao": f"exp {veredito}", "prova": "", "pergunta": "", "custo_usd": 0.01, "modelo": supervisor.modelo()}))
    supervisor._contagem.update(em=float("-inf"))
    r = await cliente.get(f"/api/admin/placar/supervisor?escritorio={a['escritorio']}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["julgadas"], d["certa"], d["errada"], d["duvida"], d["segurou"]) == (4, 1, 2, 1, 1)
    assert d["ligar_depois_de"] == 30 and d["faltam"] == max(0, 30 - d["julgadas_geral"]) and d["custo_usd"] == 0.04
    assert {(t["de"], t["para"]) for t in d["trocas"]} == {("sdr", "closer"), ("sdr", "desqualificado"), ("closer", "desqualificado")}
    assert len(d["discordou"]) == 3 and all(x["veredito"] != "certa" for x in d["discordou"])
    assert (await cliente.get("/api/admin/placar/supervisor?escritorio=xx")).status_code == 400
    await cliente.post("/api/sair")
    assert (await cliente.get("/api/admin/placar/supervisor")).status_code in (401, 403)
    supervisor._contagem.update(em=float("-inf"))
