"""Enviar acesso (Superadmin › Escritórios): confere a pessoa na conta e só manda no segundo clique."""

import pytest
from fastapi import HTTPException

from app.gestao import rotas_enviar_acesso as m

ID = "11111111-2222-3333-4444-555555555555"


class Repo:
    def __init__(self, situacao="ativo"):
        self.pool = object()
        self.situacao = situacao
        self.alteracoes = []

    async def escritorio(self, _id):
        return {"id": ID, "nome": "Silva Advocacia", "situacao": self.situacao}

    async def registrar_alteracao(self, **kw):
        self.alteracoes.append(kw)


class Ctx:
    id_usuario = "admin"


def _montar(monkeypatch, usuarios, repo=None):
    repo = repo or Repo()
    enviados = []

    async def helena(*_a):
        return object()

    async def listar(_h):
        return usuarios

    async def enviar(_pool, texto, para):
        enviados.append((texto, para))

    monkeypatch.setattr(m, "_repo", lambda _p: repo)
    monkeypatch.setattr(m, "_helena_do_escritorio", helena)
    monkeypatch.setattr(m.usuarios_helena, "listar", listar)
    import app.sentinela
    monkeypatch.setattr(app.sentinela, "_enviar_pela_lawchat", enviar)
    return repo, enviados


ANA = {"id_usuario": "u1", "nome": "Ana Souza", "email": "ana@silva.adv.br", "papel": "gestor", "ativo": True}


@pytest.mark.asyncio
async def test_previa_nao_manda_e_envio_manda_para_o_numero(monkeypatch):
    repo, enviados = _montar(monkeypatch, [ANA])
    dados = m.EnviarAcesso(email=" Ana@Silva.adv.br ", whatsapp="(31) 98888-7777")
    r = await m.enviar_acesso(ID, dados, None, Ctx())
    assert r["ok"] and not r["enviado"] and r["papel"] == "gestor" and enviados == []
    assert "Olá, Ana!" in r["mensagem"] and "WTS Chat" in r["mensagem"] and "ana@silva.adv.br" in r["mensagem"]
    assert "Não tem senha" in r["mensagem"] and "/ajuda" in r["mensagem"]
    dados.enviar = True
    r = await m.enviar_acesso(ID, dados, None, Ctx())
    assert r["enviado"] and enviados == [(r["mensagem"], ["5531988887777"])]
    assert repo.alteracoes[-1]["acao"] == "enviou_acesso" and "ana@" not in repo.alteracoes[-1]["resumo"]


@pytest.mark.asyncio
async def test_quem_nao_esta_na_conta_ou_esta_desativado_nao_recebe(monkeypatch):
    _, enviados = _montar(monkeypatch, [dict(ANA, ativo=False)])
    r = await m.enviar_acesso(ID, m.EnviarAcesso(email="outra@x.com", whatsapp="31988887777", enviar=True), None, Ctx())
    assert not r["ok"] and r["motivo"] == "nao_achou"
    r = await m.enviar_acesso(ID, m.EnviarAcesso(email="ana@silva.adv.br", whatsapp="31988887777", enviar=True), None, Ctx())
    assert not r["ok"] and r["motivo"] == "inativo"
    assert enviados == []


@pytest.mark.asyncio
async def test_recusa_numero_ruim_e_escritorio_inativo(monkeypatch):
    _montar(monkeypatch, [ANA], Repo(situacao="pausado"))
    with pytest.raises(HTTPException) as e:
        await m.enviar_acesso(ID, m.EnviarAcesso(email="ana@silva.adv.br", whatsapp="31988887777"), None, Ctx())
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        await m.enviar_acesso(ID, m.EnviarAcesso(email="ana@silva.adv.br", whatsapp="1234567890123456"), None, Ctx())
    assert e.value.status_code == 422
