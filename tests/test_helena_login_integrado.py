"""Atendimento: Login integrado da Helena (POST auth/v1/login/authenticate) pelo servidor.

O painel pede o link; o servidor chama a Helena com o token da conta do escritório e devolve o link de uso único.
A Helena é simulada. A parte com banco usa AGENTESIA_TESTE_PG_URL.
"""

import json
import os
import uuid

import httpx
import pytest

from app.canal import helena_conta
from app.gestao.rotas import _link_da_helena_e_seguro
from tests.test_gestao import ambiente  # noqa: F401  (fixture do painel com a Helena simulada)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")


def test_so_aceita_link_https_da_helena():
    assert _link_da_helena_e_seguro("https://web.helena.run/auth/external-login?code=x")
    assert _link_da_helena_e_seguro("https://advmidia.wts.chat/auth/external-login?code=x")
    assert not _link_da_helena_e_seguro("http://web.helena.run/auth/external-login?code=x")       # sem https
    assert not _link_da_helena_e_seguro("https://helena.run.golpe.com/x")                          # domínio parecido
    assert not _link_da_helena_e_seguro("javascript:alert(1)")
    assert not _link_da_helena_e_seguro("")
    # O endereço configurado da Helena (teste local) também vale, com o mesmo esquema.
    assert _link_da_helena_e_seguro("http://127.0.0.1:8020/auth/external-login?code=x", "http://127.0.0.1:8020")
    assert not _link_da_helena_e_seguro("http://outro-host:8020/x", "http://127.0.0.1:8020")


async def test_cliente_manda_email_conta_e_destino():
    pedidos = []

    def helena(pedido: httpx.Request) -> httpx.Response:
        pedidos.append((pedido.url.path, pedido.headers.get("authorization"), json.loads(pedido.content)))
        return httpx.Response(200, json={"urlRedirect": "https://web.helena.run/auth/external-login?code=abc"})

    h = helena_conta.HelenaConta("pn_conta", http=httpx.AsyncClient(transport=httpx.MockTransport(helena)))
    r = await h.login_integrado(email="ana@x.com", id_conta="conta-1", destino="/chat2/sessions")
    assert r["urlRedirect"].startswith("https://web.helena.run/")
    caminho, auth, corpo = pedidos[0]
    assert caminho == "/auth/v1/login/authenticate" and auth == "Bearer pn_conta"
    assert corpo == {"email": "ana@x.com", "tenantId": "conta-1", "redirectUrl": "/chat2/sessions"}


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_rota_abre_lista_e_conversa_e_recusa_o_que_nao_deve(ambiente, monkeypatch):
    from tests.test_gestao import _entrar

    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    chamadas: list[dict] = []
    resposta = {"urlRedirect": "https://advmidia.wts.chat/auth/external-login?code=uso-unico", "expiresIn": "2099-01-01T00:00:00Z"}

    async def login_falso(self, *, email, id_conta, destino=None):
        chamadas.append({"email": email, "id_conta": id_conta, "destino": destino})
        if email == "sem-cadastro@x.com":
            raise helena_conta.ErroHelenaApi("nao_encontrado", "auth", 404)
        return dict(resposta)

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_falso)
    await _entrar(cliente, email_admin, "senha-admin-123")
    conta = str(uuid.uuid4())
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Atendimento", "id_conta_helena": conta, "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": escritorio["id"]}
    rota = "/api/atendimento/entrar"

    # Lista de conversas, como o usuário logado, na conta do escritório.
    r = await cliente.post(rota, headers=h, json={})
    assert r.status_code == 200, r.text
    assert r.json()["url"] == resposta["urlRedirect"]
    assert chamadas[-1] == {"email": email_admin, "id_conta": conta, "destino": "/chat2/sessions"}

    # Conversa de um lead: só ela, sem o menu da Helena.
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1::uuid, $2) returning id",
                                escritorio["id"], "5511" + str(uuid.uuid4().int)[:9])

    async def novo_lead(sessao):
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) "
                                      "values ($1::uuid, 'Maria', $2) returning id", escritorio["id"], "5511" + str(uuid.uuid4().int)[:9])
        return await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_sessao_helena) "
                                   "values ($1::uuid, $2, $3, $4) returning id", escritorio["id"], contato, canal, sessao)

    lead = await novo_lead("sessao-abc-123")
    r = await cliente.post(rota, headers=h, json={"id_lead": str(lead)})
    assert r.status_code == 200 and chamadas[-1]["destino"] == "/chat2/sessions/sessao-abc-123"

    # Lead sem atendimento na Helena, lead de outro escritório ou id estranho: 404, sem chamar a Helena.
    sem_sessao = await novo_lead(None)
    antes = len(chamadas)
    assert (await cliente.post(rota, headers=h, json={"id_lead": str(sem_sessao)})).status_code == 404
    assert (await cliente.post(rota, headers=h, json={"id_lead": str(uuid.uuid4())})).status_code == 404
    assert (await cliente.post(rota, headers=h, json={"id_lead": "../../x"})).status_code == 404
    assert len(chamadas) == antes

    # Link que não é da Helena: recusado (não devolve para o navegador).
    resposta["urlRedirect"] = "https://golpe.com/login"
    assert (await cliente.post(rota, headers=h, json={})).status_code == 502
    resposta["urlRedirect"] = "https://advmidia.wts.chat/auth/external-login?code=uso-unico"

    # Fica no histórico, sem o link (ele tem o código de acesso).
    linha = await pool.fetchrow(
        "select resumo, depois::text as depois from agentesia_alteracoes where id_escritorio = $1::uuid and acao = 'abriu_atendimento' "
        "order by criado_em desc limit 1", escritorio["id"])
    assert "Abriu o atendimento da LawChat" in linha["resumo"] and "uso-unico" not in (linha["depois"] or "")

    # Escritório sem conta Helena: 409.
    outro = (await cliente.post("/api/admin/escritorios", json={"nome": "Sem conta"})).json()["escritorio"]
    assert (await cliente.post(rota, headers={"x-escritorio": outro["id"]}, json={})).status_code == 409

    # Sem sessão no painel: 401.
    await cliente.post("/api/sair")
    cliente.cookies.clear()
    assert (await cliente.post(rota, headers=h, json={})).status_code == 401


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_conta_lawchat_entra_com_o_email_do_atendimento(ambiente, monkeypatch):
    """Na conta da própria LawChat, a equipe LawChat entra no atendimento com AGENTESIA_HELENA_EMAIL_ATENDIMENTO."""
    from tests.test_gestao import _entrar

    cliente, _simulada, email_admin, _banco = ambiente
    chamadas: list[dict] = []

    async def login_falso(self, *, email, id_conta, destino=None):
        chamadas.append({"email": email, "id_conta": id_conta})
        return {"urlRedirect": "https://advmidia.wts.chat/auth/external-login?code=x"}

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_falso)
    conta = str(uuid.uuid4())
    monkeypatch.setenv("AGENTESIA_HELENA_CONTA_LAWCHAT", conta)
    monkeypatch.setenv("AGENTESIA_HELENA_EMAIL_ATENDIMENTO", "atendimento@lawchat.test")
    await _entrar(cliente, email_admin, "senha-admin-123")
    lawchat = (await cliente.post("/api/admin/escritorios", json={
        "nome": "LawChat", "id_conta_helena": conta, "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    outra = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Cliente", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    r = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": lawchat["id"]}, json={})
    assert r.status_code == 200 and chamadas[-1]["email"] == "atendimento@lawchat.test"
    # Em conta de cliente, nunca: vale o próprio e-mail de quem está logado.
    r = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": outra["id"]}, json={})
    assert r.status_code == 200 and chamadas[-1]["email"] == email_admin


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_equipe_lawchat_entra_como_admin_na_conta_do_cliente(ambiente, monkeypatch):
    """Dono, 11/12 ("entrar como o admin"): na conta de um cliente, se o e-mail da equipe LawChat não é usuário da
    conta, entra como o administrador dela e fica registrado. O gestor do cliente nunca entra como outra pessoa."""
    from app.gestao import seguranca, sincronizar_conta
    from tests.test_gestao import _entrar

    cliente, _simulada, email_admin, banco = ambiente
    chamadas: list[str] = []

    async def login_falso(self, *, email, id_conta, destino=None):
        chamadas.append(email)
        if email != "dono@cliente.test":
            raise helena_conta.ErroHelenaApi("nao_encontrado", "OTP_USER_NOT_FOUND", status=400)
        return {"urlRedirect": "https://advmidia.wts.chat/auth/external-login?code=x"}

    async def dados_falsos(_pool, _id):
        return {"conta": {"email_contato": "dono@cliente.test"}}

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_falso)
    monkeypatch.setattr(sincronizar_conta, "ler_dados_helena", dados_falsos)
    monkeypatch.delenv("AGENTESIA_HELENA_CONTA_LAWCHAT", raising=False)
    monkeypatch.setenv("AGENTESIA_HELENA_EMAIL_SUPORTE", "")
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Cliente X", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    r = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={})
    assert r.status_code == 200, r.text
    assert chamadas == [email_admin, "dono@cliente.test"]
    linha = await banco._pool.fetchrow(
        "select resumo, depois->>'entrou_como' as como from agentesia_alteracoes where id_escritorio = $1::uuid "
        "and acao = 'abriu_atendimento' order by criado_em desc limit 1", esc["id"])
    assert linha["como"] == "dono@cliente.test" and "como dono@cliente.test" in linha["resumo"]

    # O e-mail de contato não é usuário (Gasparotto, 11/12): vai para o administrador ativo que a conta lista.
    from app.gestao import usuarios_helena

    async def dados_contato_fora(_pool, _id):
        return {"conta": {"email_contato": "contato@cliente.test"}}

    async def lista_falsa(_helena, **_k):
        return [{"email": "atendente@cliente.test", "papel": "atendente", "ativo": True},
                {"email": "saiu@cliente.test", "papel": "gestor", "ativo": False},
                {"email": "dono@cliente.test", "papel": "gestor", "ativo": True}]

    monkeypatch.setattr(sincronizar_conta, "ler_dados_helena", dados_contato_fora)
    monkeypatch.setattr(usuarios_helena, "listar", lista_falsa)
    chamadas.clear()
    r = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={})
    assert r.status_code == 200, r.text
    assert chamadas == [email_admin, "contato@cliente.test", "dono@cliente.test"]

    # O gestor do cliente, com e-mail fora da conta: 409, sem entrar como o administrador.
    email_g = f"gestor-{uuid.uuid4().hex[:6]}@cliente.test"
    await banco._pool.execute(
        """insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio, trocar_senha)
           values ($1, 'Gestor', $2, 'gestor', $3::uuid, false)""", email_g, seguranca.gerar_hash("senha-gestor-123"), esc["id"])
    await cliente.post("/api/sair")
    cliente.cookies.clear()
    chamadas.clear()
    await _entrar(cliente, email_g, "senha-gestor-123")
    r = await cliente.post("/api/atendimento/entrar", json={})
    assert r.status_code == 409 and chamadas == [email_g]
    assert "ainda não é usuário" in r.json()["detail"]

    # 28/12 (Sousa & Costa): recusa que não é "e-mail não achado" não manda cadastrar quem já é usuário, leva ao login
    # da Central e deixa a causa no log, uma vez (as telas de trás não repetem).
    async def login_negado(self, *, email, id_conta, destino=None):
        raise helena_conta.ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"ACCESS_DENIED","text":"Acesso negado"}', 400)

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_negado)
    r = await cliente.post("/api/atendimento/entrar", json={})
    texto = r.json()["detail"]
    assert r.status_code == 409 and "login integrado" in texto and "Entrar na Central de Atendimento" in texto
    assert "ainda não é usuário" not in texto and "ACCESS_DENIED" not in texto
    assert (await cliente.post("/api/atendimento/entrar", json={"pagina": "modelos"})).status_code == 409
    erros = await banco._pool.fetch("select erro from agentesia_log_plataforma where funcao = 'acesso.atendimento_recusado' "
                                    "and id_escritorio = $1::uuid order by criado_em", esc["id"])
    assert len(erros) == 2 and erros[-1]["erro"] == "ACCESS_DENIED: Acesso negado"


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_login_integrado_desligado_na_conta(ambiente, monkeypatch):
    """EXTERNAL_LOGIN_SETUP (Gasparotto, 11/12): mensagem clara e uma tentativa só, sem passar por outros usuários."""
    from tests.test_gestao import _entrar

    cliente, _simulada, email_admin, _banco = ambiente
    chamadas: list[str] = []

    async def login_falso(self, *, email, id_conta, destino=None):
        chamadas.append(email)
        raise helena_conta.ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"EXTERNAL_LOGIN_SETUP","text":"O login integrado..."}', 400)

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_falso)
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Sem login", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    r = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={})
    assert r.status_code == 409 and "não liberou o login integrado" in r.json()["detail"] and len(chamadas) == 1
    assert "Entrar na Central de Atendimento" in r.json()["detail"]   # 15/12: o botão abre o login da Central
    # 12/12 (943 erros em 2 dias): as outras telas pedidas logo depois respondem na hora, sem chamar a plataforma
    # nem gravar outro erro no log
    from app.gestao import rotas as rotas_gestao
    pool = _banco._pool
    antes = await pool.fetchval("select count(*) from agentesia_log_plataforma where funcao = 'acesso.atendimento_cliente' "
                                "and id_escritorio = $1::uuid", esc["id"])
    for pagina in ("integracoes", "modelos"):
        r2 = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={"pagina": pagina})
        assert r2.status_code == 409 and "não liberou o login integrado" in r2.json()["detail"]
    assert len(chamadas) == 1
    depois = await pool.fetchval("select count(*) from agentesia_log_plataforma where funcao = 'acesso.atendimento_cliente' "
                                 "and id_escritorio = $1::uuid", esc["id"])
    assert depois == antes
    # 16/12 (Gasparotto): o dono liberou o IP. "Tentar de novo" (de_novo) pergunta à plataforma mesmo com a recusa
    # guardada; deu certo, a recusa sai e as outras telas abrem também.

    async def login_liberado(self, *, email, id_conta, destino=None):
        chamadas.append(email)
        return {"urlRedirect": "https://advmidia.wts.chat/auth/external-login?code=x"}

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_liberado)
    r3 = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={})
    assert r3.status_code == 409 # sem de_novo: ainda a recusa guardada
    r4 = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={"de_novo": True})
    assert r4.status_code == 200 and r4.json()["url"]
    r5 = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={"pagina": "modelos"})
    assert r5.status_code == 200
    rotas_gestao._SEM_LOGIN_INTEGRADO.clear()


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_equipe_lawchat_tenta_primeiro_o_usuario_lawchat_da_conta(ambiente, monkeypatch):
    """admin@lawchat.com.br é Super administrador em toda conta (dono, 11/12): vem antes dos usuários do cliente."""
    from tests.test_gestao import _entrar

    cliente, _simulada, email_admin, _banco = ambiente
    chamadas: list[str] = []

    async def login_falso(self, *, email, id_conta, destino=None):
        chamadas.append(email)
        if email != "admin@lawchat.com.br":
            raise helena_conta.ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"OTP_USER_NOT_FOUND"}', 400)
        return {"urlRedirect": "https://advmidia.wts.chat/auth/external-login?code=x"}

    monkeypatch.setattr(helena_conta.HelenaConta, "login_integrado", login_falso)
    monkeypatch.delenv("AGENTESIA_HELENA_EMAIL_SUPORTE", raising=False)
    monkeypatch.delenv("AGENTESIA_HELENA_CONTA_LAWCHAT", raising=False)
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Cliente Y", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    r = await cliente.post("/api/atendimento/entrar", headers={"x-escritorio": esc["id"]}, json={})
    assert r.status_code == 200, r.text
    assert chamadas == [email_admin, "admin@lawchat.com.br"]
