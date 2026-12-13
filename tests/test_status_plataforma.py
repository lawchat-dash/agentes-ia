"""Superadmin > Status da plataforma (app/gestao/rotas_status.py): rota registrada, menu e leitura com banco.

O teste com banco só roda com AGENTESIA_TESTE_PG_URL. Nenhuma chamada sai para a internet (integrações simuladas).
"""

import os
from pathlib import Path

import pytest

from app.gestao import rotas_status as rs
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
RAIZ = Path(__file__).resolve().parent.parent
pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
SITUACOES = {"ok", "atencao", "erro", "desconhecido"}


def test_rota_registrada_menu_e_sem_helena_na_tela():
    from app.entrada_painel import app as painel
    from app.main import app
    from app.servidor import _caminhos
    for aplicacao in (app, painel):
        assert "/api/admin/status" in set().union(*(_caminhos(r) for r in aplicacao.router.routes))
    estrutura = (RAIZ / "painel" / "src" / "componentes" / "Estrutura.tsx").read_text(encoding="utf-8")
    superadmin = estrutura[estrutura.index('titulo: "Superadmin"'):]
    assert '{ para: "/admin/status", rotulo: "Monitoramento"' in superadmin[:2000]  # 13/12: o Status abre o Monitoramento
    assert 'path="/admin/status"' in (RAIZ / "painel" / "src" / "main.tsx").read_text(encoding="utf-8")
    assert "Helena" not in (RAIZ / "painel" / "src" / "telas" / "AdminStatus.tsx").read_text(encoding="utf-8")


async def test_servidor_responde_sem_banco_e_sem_segredo(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-segredo-que-nao-pode-aparecer")

    async def alcancavel(_url):
        return "ok", "Respondendo (HTTP 200, 1 ms)"
    monkeypatch.setattr(rs, "_alcancavel", alcancavel)
    r = await rs.calcular(None, "https://exemplo.invalid")
    assert [s["codigo"] for s in r["secoes"]] == ["servidor", "banco", "ia", "integracoes"]
    assert all(c["situacao"] in SITUACOES for s in r["secoes"] for c in s["checks"])
    assert r["geral"]["total"] == sum(len(s["checks"]) for s in r["secoes"])
    assert r["geral"]["situacao"] == "erro"          # sem banco
    assert "sk-segredo" not in str(r)


@pg
async def test_status_com_banco(ambiente, monkeypatch):  # noqa: F811
    cliente, _simulada, email_admin, _banco = ambiente
    cliente._transport.app.include_router(rs.api)

    async def alcancavel(_url):
        return "ok", "Respondendo (HTTP 200, 1 ms)"
    monkeypatch.setattr(rs, "_alcancavel", alcancavel)

    assert (await cliente.get("/api/admin/status")).status_code in (401, 403)
    await _entrar(cliente, email_admin, "senha-admin-123")
    resposta = await cliente.get("/api/admin/status?fresco=1")
    assert resposta.status_code == 200, resposta.text
    r = resposta.json()
    secoes = {s["codigo"]: s for s in r["secoes"]}
    assert set(secoes) == {"servidor", "banco", "ia", "integracoes"}
    banco = {c["codigo"]: c for c in secoes["banco"]["checks"]}
    assert banco["latencia"]["situacao"] in ("ok", "atencao")
    ia = {c["codigo"]: c for c in secoes["ia"]["checks"]}
    assert ia["followups"]["situacao"] != "desconhecido"
    assert all(c["situacao"] in SITUACOES for s in r["secoes"] for c in s["checks"])
    assert r["geral"]["total"] >= 15 and r["verificado_em"]
