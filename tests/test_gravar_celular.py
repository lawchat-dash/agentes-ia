"""Gravar o roteiro pelo celular (app/gestao/rotas_gravar_celular.py): link seguro, sem login, só para o roteiro do
produto do link. Token guardado só como hash; vence em 24 h; cancelar e gerar outro tiram o anterior."""
import base64
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

URL_PG = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL_PG, reason="sem AGENTESIA_TESTE_PG_URL")

if URL_PG:
    from tests.test_gestao import _entrar, ambiente  # noqa: F401
    from tests.test_roteiro_gravacao import _produto

OGG = b"OggS" + b"\x00" * 60


def test_rotas_registradas_no_app():
    from pathlib import Path
    main = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.gestao.rotas_gravar_celular import api as api_gravar_celular" in main


@precisa_pg
async def test_link_do_celular_grava_so_o_roteiro_do_produto(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_gravar_celular import api as api_celular
    from app.gestao.rotas_roteiro_gravacao import api as api_roteiro
    app = cliente._transport.app
    app.include_router(api_roteiro)
    app.include_router(api_celular)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Celular Adv", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": escritorio["id"]}
    a = await _produto(pool, "Auxílio Celular")
    b = await _produto(pool, "BPC Celular")
    await cliente.post(f"/api/admin/biblioteca/produtos/{a}/roteiro/puxar")
    await cliente.post(f"/api/admin/biblioteca/produtos/{b}/roteiro/puxar")

    link = (await cliente.post(f"/api/roteiro-gravacao/{a}/link-celular", headers=h, json={})).json()
    token = link["url"].rsplit("/g/", 1)[1]
    assert len(token) >= 40
    guardado = json.loads(await pool.fetchval("select config::text from agentesia_escritorios where id = $1::uuid", escritorio["id"]))
    assert token not in json.dumps(guardado) and guardado["links_gravacao"][a]["hash"]   # só o hash fica no banco

    # Sem login (outro cliente HTTP, sem cookie): lista o roteiro do produto do link.
    cliente.cookies.clear()
    roteiro = await cliente.get(f"/api/publico/gravar/{token}")
    assert roteiro.status_code == 200, roteiro.text
    dados = roteiro.json()
    assert dados["produto"]["id"] == a and dados["escritorio"] == "Celular Adv" and len(dados["partes"]) == 4
    assert (await cliente.get("/api/publico/gravar/token-que-nao-existe")).status_code == 404

    # Grava uma parte deste produto; parte de OUTRO produto é recusada.
    parte = next(p for p in dados["partes"] if p["tipo"] == "audio")
    g = await cliente.post(f"/api/publico/gravar/{token}/partes/{parte['id']}",
                           json={"conteudo_base64": base64.b64encode(OGG).decode(), "mime": "audio/ogg", "duracao_s": 8})
    assert g.status_code == 200, g.text
    assert g.json()["gravacao"]
    gravou = await pool.fetchval("select count(*) from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid", escritorio["id"])
    assert gravou == 1
    partes_b = await pool.fetch("select id::text from agentesia_roteiro_partes where id_produto_biblioteca = $1::uuid and tipo = 'audio'", b)
    outra = await cliente.post(f"/api/publico/gravar/{token}/partes/{partes_b[0]['id']}",
                               json={"conteudo_base64": base64.b64encode(OGG).decode(), "mime": "audio/ogg"})
    assert outra.status_code == 404

    # Vencido: 410. Cancelado ou trocado por outro: 404.
    await _entrar(cliente, email_admin, "senha-admin-123")
    vencido = dict(guardado["links_gravacao"])
    vencido[a] = {**vencido[a], "expira_em": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}
    await pool.execute("update agentesia_escritorios set config = config || jsonb_build_object('links_gravacao', $2::jsonb) where id = $1::uuid",
                       escritorio["id"], json.dumps(vencido))
    assert (await cliente.get(f"/api/publico/gravar/{token}")).status_code == 410
    novo = (await cliente.post(f"/api/roteiro-gravacao/{a}/link-celular", headers=h, json={})).json()
    token2 = novo["url"].rsplit("/g/", 1)[1]
    assert (await cliente.get(f"/api/publico/gravar/{token}")).status_code == 404
    assert (await cliente.get(f"/api/publico/gravar/{token2}")).status_code == 200
    assert (await cliente.delete(f"/api/roteiro-gravacao/{a}/link-celular", headers=h)).json()["cancelado"] is True
    assert (await cliente.get(f"/api/publico/gravar/{token2}")).status_code == 404
