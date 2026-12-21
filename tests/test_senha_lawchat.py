"""Senha LawChat por conta (dono, 21/12): a equipe entra no usuário de qualquer pessoa da conta para dar manutenção."""
from __future__ import annotations

import uuid

from app.gestao import acesso_senha, rotas, rotas_enviar_acesso, seguranca
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)


async def _conta(cliente, pool, nome):
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": f"{nome} {uuid.uuid4().hex[:5]}", "id_conta_helena": str(uuid.uuid4()),
        "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]["id"]
    email = f"{nome.lower()}{uuid.uuid4().hex[:8]}@exemplo.com"
    await pool.execute("""insert into agentesia_usuarios (id_escritorio, email, nome, papel, senha_hash, ativo, trocar_senha)
                          values ($1::uuid, $2, 'Pessoa', 'gestor', $3, true, true)""", esc, email, seguranca.gerar_hash("senha-dela-1"))
    return esc, email


async def test_senha_lawchat_entra_em_qualquer_usuario_so_da_conta(ambiente):  # noqa: F811
    cliente, _s, email_admin, banco = ambiente
    pool = banco._pool
    if not any(getattr(r, "path", "").endswith("/acessos/senha-lawchat") for r in cliente._transport.app.routes):
        cliente._transport.app.include_router(rotas_enviar_acesso.api)
    rotas._FALHAS_LOGIN.clear()
    await _entrar(cliente, email_admin, "senha-admin-123")
    a, email_a = await _conta(cliente, pool, "Alfa")
    b, email_b = await _conta(cliente, pool, "Beta")
    rota = "/api/admin/escritorios/{}/acessos/senha-lawchat"
    sa = (await cliente.post(rota.format(a), json={})).json()["senha"]
    sb = (await cliente.post(rota.format(b), json={})).json()["senha"]
    assert sa != sb and sa.startswith("LawChat-") and (await cliente.post(rota.format(a), json={})).json()["senha"] == sa
    r = await cliente.get(f"/api/escritorios/{a}")
    assert acesso_senha.CHAVE_LAWCHAT not in r.text and sa not in r.text

    # Outra conta e a equipe LawChat não abrem com ela.
    assert (await cliente.post("/api/entrar", json={"email": email_b, "senha": sa})).status_code == 401
    assert (await cliente.post("/api/entrar", json={"email": email_admin, "senha": sa})).status_code == 401
    hash_antes = await pool.fetchval("select senha_hash from agentesia_usuarios where email = $1", email_a)
    r = await cliente.post("/api/entrar", json={"email": email_a, "senha": sa})
    assert r.status_code == 200 and r.json()["trocar_senha"] is False
    eu = (await cliente.get("/api/eu")).json()
    assert (eu["email"], eu["papel"], eu["suporte"], eu["trocar_senha"]) == (email_a, "gestor", True, False)
    # Entrou como a pessoa: não vê a senha LawChat, não troca a senha dela, não conta como acesso dela.
    assert (await cliente.post(rota.format(a), json={})).status_code == 403
    assert (await cliente.post("/api/senha", json={"nova": "outra-senha-9"})).status_code == 403
    linha = await pool.fetchrow("select senha_hash, trocar_senha, ultimo_acesso_em from agentesia_usuarios where email = $1", email_a)
    assert linha["senha_hash"] == hash_antes and linha["trocar_senha"] is True and linha["ultimo_acesso_em"] is None
    assert await pool.fetchval("""select count(*) from agentesia_alteracoes where acao = 'entrou_com_senha_lawchat'
                                  and id_escritorio = $1::uuid""", a) == 1
    # A pessoa segue entrando com a senha dela, e aí o painel pede para criar a própria.
    r = await cliente.post("/api/entrar", json={"email": email_a, "senha": "senha-dela-1"})
    assert r.status_code == 200 and r.json()["trocar_senha"] is True
    assert (await cliente.get("/api/eu")).json()["suporte"] is False

    # Senha nova derruba a antiga; conta desabilitada e pessoa desativada não abrem.
    await _entrar(cliente, email_admin, "senha-admin-123")
    nova = (await cliente.post(rota.format(a), json={"nova": True})).json()["senha"]
    assert nova != sa and (await cliente.post("/api/entrar", json={"email": email_a, "senha": sa})).status_code == 401
    assert (await cliente.post("/api/entrar", json={"email": email_a, "senha": nova})).status_code == 200
    await pool.execute("update agentesia_escritorios set situacao = 'encerrado' where id = $1::uuid", a)
    assert (await cliente.post("/api/entrar", json={"email": email_a, "senha": nova})).status_code == 403
    await pool.execute("update agentesia_usuarios set ativo = false where email = $1", email_b)
    assert (await cliente.post("/api/entrar", json={"email": email_b, "senha": sb})).status_code == 401


def test_sessao_de_suporte_vem_assinada():
    a = seguranca.Assinador("s" * 32)
    assert a.ler(a.criar("u")).suporte is False and a.ler(a.criar("u", 60, suporte=True)).suporte is True
