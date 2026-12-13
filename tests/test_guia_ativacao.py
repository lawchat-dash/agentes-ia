"""Guia de ativação do cliente (app/gestao/rotas_guia.py): progresso em config.guia, situação de cada etapa e as
etiquetas/equipe criadas pelo próprio cliente. Também o agente da Biblioteca nascendo em modo teste (Ativar.modo_inicial).

Os testes com banco só rodam com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py).
"""

import os
import uuid

import pytest

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a plataforma simulada)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


def test_modelo_de_ativar_aceita_modo_teste():
    from app.gestao.produtos import Ativar
    padrao = Ativar()
    assert padrao.modo_inicial == "producao" and padrao.numeros_teste is None
    guia = Ativar(modo_inicial="teste", numeros_teste=["(31) 99876-5432"])
    assert guia.modo_inicial == "teste" and guia.numeros_teste == ["(31) 99876-5432"]
    with pytest.raises(Exception):
        Ativar(modo_inicial="qualquer")


def test_rotas_do_guia_registradas_no_app():
    from pathlib import Path
    main = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.gestao.rotas_guia import api as api_guia" in main
    from app.gestao.rotas_guia import api
    caminhos = {(m, r.path) for r in api.routes for m in r.methods}
    assert {("GET", "/api/guia"), ("PUT", "/api/guia"), ("POST", "/api/guia/etiquetas"), ("POST", "/api/guia/equipe")} <= caminhos


def _incluir_rotas(cliente):
    from app.gestao.rotas_guia import api as api_guia
    app = cliente._transport.app
    if not any(getattr(r, "path", "") == "/api/guia" for r in app.router.routes):
        app.include_router(api_guia)


async def _conta(cliente, nome):
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": nome, "id_conta_helena": str(uuid.uuid4()), "token_helena": f"token-bom-{uuid.uuid4().hex[:8]}"})).json()["escritorio"]
    return escritorio["id"], {"x-escritorio": escritorio["id"]}


@pg
async def test_progresso_do_guia_e_situacao(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    _incluir_rotas(cliente)
    await _entrar(cliente, email_admin, "senha-admin-123")
    id_escritorio, h = await _conta(cliente, f"Guia {uuid.uuid4().hex[:4]}")

    inicio = (await cliente.get("/api/guia", headers=h)).json()
    assert inicio["etapas"] == 5 and inicio["etapa"] == 1 and inicio["concluido"] is False
    assert set(inicio["situacao"]) == {"canais", "crm", "dados", "agentes_ativos", "agentes_total"}

    r = (await cliente.put("/api/guia", json={"etapa": 4, "parte": 2}, headers=h)).json()
    assert r["etapa"] == 4 and r["parte"] == 2 and r["concluido"] is False
    # O progresso não apaga o resto do config (os dados do escritório continuam lá).
    await cliente.put("/api/escritorio/dados", json={"valores": {"nome": "Silva Advocacia"}, "nao_tem": []}, headers=h)
    fim = (await cliente.put("/api/guia", json={"etapa": 5, "parte": 1, "concluido": True}, headers=h)).json()
    assert fim["concluido"] is True and fim["concluido_em"]
    # Concluir de novo não troca a data.
    de_novo = (await cliente.put("/api/guia", json={"etapa": 5, "concluido": True}, headers=h)).json()
    assert de_novo["concluido_em"] == fim["concluido_em"]
    assert (await cliente.put("/api/guia", json={"etapa": 9}, headers=h)).status_code == 422


@pg
async def test_etiquetas_e_equipe_pelo_cliente(ambiente, monkeypatch):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao import sincronizar_conta

    async def equipe_falsa(_helena, _equipes=None):     # a Helena simulada não tem equipes (departamentos)
        return {"id": "dep-ia", "nome": sincronizar_conta.EQUIPE_IA, "criada": True}

    monkeypatch.setattr(sincronizar_conta, "criar_equipe_ia", equipe_falsa)
    _incluir_rotas(cliente)
    await _entrar(cliente, email_admin, "senha-admin-123")
    _id, h = await _conta(cliente, f"Guia etiquetas {uuid.uuid4().hex[:4]}")
    r = await cliente.post("/api/guia/etiquetas", headers=h)
    assert r.status_code == 200, r.text
    corpo = r.json()
    total = len(sincronizar_conta.ETIQUETAS_PADRAO)
    assert corpo["total"] == total and len(corpo["etiquetas"]) == total
    assert len(corpo["criadas"]) + len(corpo["ja_existiam"]) == total
    r = await cliente.post("/api/guia/equipe", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"id": "dep-ia", "nome": sincronizar_conta.EQUIPE_IA, "criada": True}
    ids = await banco._pool.fetchval("select dados_helena -> 'ids' from agentesia_escritorios where id = $1::uuid", _id)
    assert "dep-ia" in str(ids) and "etiquetas" in str(ids)


@pg
async def test_agente_do_guia_nasce_em_modo_teste(ambiente):  # noqa: F811
    from tests.test_lixeira_solta_numero import _escritorio, _payload, _produto

    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, zapi, _oficial = await _escritorio(cliente, pool, "Guia teste", "token-bom-444444-" + uuid.uuid4().hex[:6])
    id_a, agentes = await _produto(cliente, h, "Guia")
    corpo = {**_payload(agentes, zapi), "modo_inicial": "teste", "numeros_teste": ["(31) 99876-5432"]}
    ativado = await cliente.post(f"/api/produtos-ativados/{id_a}/ativar", headers=h, json=corpo)
    assert ativado.status_code == 200, ativado.text
    linha = await pool.fetchrow("select modo, situacao, numeros_teste from agentesia_agentes where id = $1::uuid",
                                ativado.json()["id_agente"])
    assert linha["modo"] == "teste" and linha["situacao"] == "ativo"
    assert list(linha["numeros_teste"]) == ["5531998765432"]
    # Sem o campo, segue como antes: produção.
    id_b, agentes_b = await _produto(cliente, h, "Normal")
    normal = await cliente.post(f"/api/produtos-ativados/{id_b}/ativar", headers=h, json=_payload(agentes_b, _oficial))
    assert normal.status_code == 200, normal.text
    assert await pool.fetchval("select modo from agentesia_agentes where id = $1::uuid", normal.json()["id_agente"]) == "producao"


@pg
async def test_guia_obrigatorio_mesmo_com_agente_ativado(ambiente):  # noqa: F811
    """11/12 (dono): conta nova passa pelo guia mesmo com o agente já ativado pela equipe LawChat; 12/12: conta antiga com
    agente também trava (aplicar a todos os clientes); guia concluído destrava."""
    from tests.test_lixeira_solta_numero import _escritorio, _payload, _produto

    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    _incluir_rotas(cliente)
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, zapi, _oficial = await _escritorio(cliente, pool, "Guia obrig", "token-bom-555555-" + uuid.uuid4().hex[:6])
    assert (await cliente.get("/api/guia", headers=h)).json()["obrigatorio"] is True
    id_a, agentes = await _produto(cliente, h, "Obrig")
    ativado = await cliente.post(f"/api/produtos-ativados/{id_a}/ativar", headers=h, json=_payload(agentes, zapi))
    assert ativado.status_code == 200, ativado.text
    g = (await cliente.get("/api/guia", headers=h)).json()
    assert g["situacao"]["agentes_total"] >= 1 and g["obrigatorio"] is True
    # Conta antiga com agente: também trava (12/12).
    await pool.execute("update agentesia_escritorios set criado_em = '2026-11-26' where id = $1::uuid", esc)
    assert (await cliente.get("/api/guia", headers=h)).json()["obrigatorio"] is True
    # Conta nova com o guia concluído: não trava.
    await pool.execute("update agentesia_escritorios set criado_em = now() where id = $1::uuid", esc)
    fim = (await cliente.put("/api/guia", json={"etapa": 5, "parte": 1, "concluido": True}, headers=h)).json()
    assert fim["obrigatorio"] is False
