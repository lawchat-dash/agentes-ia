"""Superadmin › Escritórios › Conferir contas: cada passo que o cliente usa, conta por conta."""

from datetime import datetime, timedelta, timezone

from app.gestao import conferencia_contas as cc


class _Pool:
    def __init__(self, usuarios, ultimo):
        self.usuarios, self.ultimo = usuarios, ultimo

    async def fetch(self, *_a):
        return self.usuarios

    async def fetchval(self, *_a):
        return self.ultimo


class _Repo:
    def __init__(self, token, usuarios, ultimo):
        self.token, self.pool = token, _Pool(usuarios, ultimo)

    async def integracao(self, _id, _tipo):
        return {"id_segredo_vault": "v"} if self.token else None

    async def ler_segredo(self, _v):
        return self.token


async def test_conta_boa_e_conta_com_problemas(monkeypatch):
    links = []

    async def equipes(self):
        if self._token == "ruim":
            raise RuntimeError("401")
        return [{"id": "d1"}]

    async def login_integrado(self, *, email, id_conta, destino=None):
        links.append(email)
        return {"urlRedirect": "https://app.wts.chat/x?code=segredo"}

    monkeypatch.setattr(cc.HelenaConta, "equipes", equipes)
    monkeypatch.setattr(cc.HelenaConta, "login_integrado", login_integrado)
    monkeypatch.setattr(cc.HelenaConta, "__init__", lambda self, token, url: setattr(self, "_token", token))

    agora = datetime.now(timezone.utc)
    boa = await cc.conferir_uma(_Repo("bom", [{"email": "ana@x.com", "papel": "gestor"}], agora - timedelta(minutes=5)),
                                "https://api", {"id": "e1", "nome": "Boa", "id_conta_helena": "c1"})
    assert boa["situacao"] == "ok", boa
    assert [i["codigo"] for i in boa["itens"]] == ["conta", "token", "usuarios", "atendimento", "mensagens"]
    assert links == ["ana@x.com"] and "segredo" not in str(boa)                 # o link nunca volta para a tela

    ruim = await cc.conferir_uma(_Repo("ruim", [{"email": "x@lawchat.helena.local", "papel": "gestor"}], None),
                                 "https://api", {"id": "e2", "nome": "Ruim", "id_conta_helena": "c2"})
    por = {i["codigo"]: i["situacao"] for i in ruim["itens"]}
    assert ruim["situacao"] == "erro" and por["token"] == "erro" and por["usuarios"] == "erro"
    assert por["atendimento"] == "aviso" and por["mensagens"] == "aviso"

    sem = await cc.conferir_uma(_Repo(None, [], None), "https://api", {"id": "e3", "nome": "Sem", "id_conta_helena": None})
    assert {i["codigo"]: i["situacao"] for i in sem["itens"]}["conta"] == "erro" and sem["situacao"] == "erro"


import os  # noqa: E402

import pytest  # noqa: E402

from tests.test_gestao import ambiente  # noqa: E402,F401


@pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")
async def test_rota_so_para_a_equipe_lawchat(ambiente):
    from tests.test_gestao import _entrar

    cliente, _simulada, email_admin, _banco = ambiente
    assert (await cliente.post("/api/admin/escritorios/conferir", json={})).status_code in (401, 403)
    await _entrar(cliente, email_admin, "senha-admin-123")
    r = await cliente.post("/api/admin/escritorios/conferir", json={})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert "contas" in corpo and "login_codigo" in corpo
    for conta in corpo["contas"]:
        assert conta["situacao"] in ("ok", "aviso", "erro") and conta["itens"]
        assert "code=" not in str(conta)


async def test_onboarding_login_integrado_recusa_do_email_da_lawchat_prova_que_esta_liberado():
    from app.canal.helena_conta import ErroHelenaApi
    from app.gestao import onboarding

    class Falsa:
        def __init__(self, chave): self.chave = chave
        async def login_integrado(self, **_):
            raise ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"%s"}' % self.chave, 400)

    situacao = {c: (await onboarding.conferir_login_integrado(Falsa(c), "conta"))[0]
                for c in ("ACCESS_DENIED", "OTP_USER_NOT_FOUND", "EXTERNAL_LOGIN_SETUP", "OUTRA")}
    assert situacao == {"ACCESS_DENIED": "ok", "OTP_USER_NOT_FOUND": "ok", "EXTERNAL_LOGIN_SETUP": "aviso", "OUTRA": "aviso"}

    class Recusa:
        def __init__(self, texto): self.texto = texto
        async def login_integrado(self, **_):
            raise ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"EXTERNAL_LOGIN_SETUP","text":"%s"}' % self.texto, 400)

    falta_ip = await onboarding.conferir_login_integrado(Recusa("A chave utilizada não possui configuração de IPs."), "c")
    falta_liberar = await onboarding.conferir_login_integrado(
        Recusa("O login integrado não está disponível para esta conta."), "c")
    assert falta_ip[0] == falta_liberar[0] == "aviso"
    assert "cadastre o IP" in falta_ip[1] and "WTS" not in falta_ip[1]
    assert "WTS" in falta_liberar[1] and "cadastre o IP" not in falta_liberar[1]
