"""Controle da IA na Central (app/gestao/rotas_controle_ia.py): achar o lead da conversa aberta, desativar/reativar
pelo mesmo serviço da tela Conversas (nota, etiqueta, histórico) sem nota duplicada no clique repetido, e a busca.

Os testes com banco só rodam com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py).
"""

import os
import uuid
from pathlib import Path

import pytest

from app.gestao import rotas_controle_ia as ci
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
RAIZ = Path(__file__).resolve().parent.parent
pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


# ------------------------------------------------------------------ sem banco
def test_partes_do_telefone():
    assert ci._partes_do_telefone("5543991398139") == ("5543991398139", "43", "91398139")
    assert ci._partes_do_telefone("554391398139") == ("5543991398139", "43", "91398139")   # sem o nono dígito
    assert ci._partes_do_telefone("(43) 99139-8139") == ("5543991398139", "43", "91398139")
    assert ci._partes_do_telefone("91398139") == (None, None, "91398139")
    with pytest.raises(Exception):
        ci._partes_do_telefone("1234")


def test_rota_registrada_ponte_e_sem_nome_da_plataforma():
    main = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.gestao.rotas_controle_ia import api as api_controle_ia" in main
    from app.servidor import criar_app, rotas_montadas
    caminhos = rotas_montadas(criar_app("painel"))
    assert {"/api/controle-ia/lead", "/api/controle-ia/desativar", "/api/controle-ia/reativar",
            "/api/controle-ia/buscar"} <= caminhos
    entrada = (RAIZ / "painel" / "src" / "entrada.tsx").read_text(encoding="utf-8")
    assert "/controle-ia/ponte" in entrada
    # As páginas avulsas e o painel são baixados à parte: a entrada não importa tela nenhuma de forma estática.
    for tela in ("./main", "./componentes/PonteControleIA", "./pages/GravarCelular", "./ajuda/CentralAjuda"):
        assert f'import("{tela}")' in entrada and f'from "{tela}"' not in entrada
    for arquivo in ("ControleIA.tsx", "PonteControleIA.tsx"):
        texto = (RAIZ / "painel" / "src" / "componentes" / arquivo).read_text(encoding="utf-8")
        assert "Helena" not in texto and "MENSAGEM_CONVERSA" in texto
    controle = (RAIZ / "painel" / "src" / "componentes" / "ControleIA.tsx").read_text(encoding="utf-8")
    assert 'MENSAGEM_CONVERSA = "lawchat-conversa-aberta"' in controle
    assert "e.origin !== window.location.origin" in controle          # só aceita aviso do próprio painel


# ------------------------------------------------------------------ com banco
async def _semear(cliente, pool, nome_conta):
    conta = str(uuid.uuid4())
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": nome_conta, "id_conta_helena": conta,
        "token_helena": f"token-bom-{uuid.uuid4().hex[:8]}"})).json()["escritorio"]
    h = {"x-escritorio": escritorio["id"]}
    canal = next(c for c in (await cliente.get("/api/integracoes", headers=h)).json()["canais"] if c["tipo"] != "oficial")
    agente = (await cliente.post("/api/agentes", headers=h, json={"nome": "Júlia", "id_canal": canal["id"]})).json()
    return escritorio["id"], h, canal["id"], agente["id"], conta


async def _lead(pool, id_escritorio, id_canal, id_agente, nome, telefone, sessao=None, contato_ext=None, estado="ativo"):
    contato = await pool.fetchval(
        """insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado, id_contato_helena)
           values ($1::uuid, $2, $3, $4) returning id""", id_escritorio, nome, telefone, contato_ext)
    return str(await pool.fetchval(
        """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, estado, id_sessao_helena,
                                        id_etapa)
           values ($1::uuid, $2, $3::uuid, $4::uuid, $5, $6,
                   (select id from agentesia_agente_etapas where id_agente = $4::uuid and principal limit 1))
           returning id""", id_escritorio, contato, id_canal, id_agente, estado, sessao))


async def _notas(pool, id_lead):
    """Mudanças de verdade registradas (desde 18/12 o liga/desliga não deixa nota nem etiqueta: só o histórico)."""
    assert not await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1::uuid and tipo in ('nota', 'etiquetar')",
                                   id_lead), "liga/desliga não põe nota nem etiqueta (dono, 18/12)"
    return await pool.fetchval(
        """select count(*) from agentesia_alteracoes where acao in ('desligou_ia', 'religou_ia')
           and depois->'leads' ? $1""", str(id_lead))


@pg
async def test_achar_desativar_reativar_e_buscar(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(ci.api)
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    marca = uuid.uuid4().hex[:6]
    esc, h, canal, agente, conta = await _semear(cliente, pool, f"Controle IA {marca}")
    fone = "55439" + str(uuid.uuid4().int)[:8]
    sessao, contato_ext = f"sess-{marca}", f"cont-{marca}"
    id_lead = await _lead(pool, esc, canal, agente, f"Maria Controle {marca}", fone, sessao, contato_ext)

    # Achar: pela sessão, pelo contato, pelo telefone exato e pelo telefone sem o nono dígito (DDD + 8 últimos).
    async def achar(**params):
        return await cliente.get("/api/controle-ia/lead", params=params, headers=h)
    r = await achar(sessao=sessao, contato="x", telefone="1")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["id_lead"], d["por"], d["ia_ligada"], d["agente"]) == (id_lead, "sessao", True, "Júlia")
    assert d["telefone"] == f"({fone[2:4]}) *****-{fone[-4:]}" and fone not in r.text
    assert (await achar(sessao="outra", contato=contato_ext)).json()["por"] == "contato"
    assert (await achar(telefone=fone)).json()["por"] == "telefone"
    sem_nono = fone[:4] + fone[5:]
    assert (await achar(sessao="outra", telefone=sem_nono)).json()["id_lead"] == id_lead
    nao = await achar(sessao="nao-existe")
    assert nao.status_code == 404 and "não tem lead" in nao.json()["detail"]
    assert (await achar()).status_code == 400
    # Ponte aberta fora do painel (equipe LawChat sem escritório escolhido): vale a conta da plataforma (id_da_conta).
    pela_conta = await cliente.get("/api/controle-ia/lead", params={"sessao": sessao, "conta": conta})
    assert pela_conta.status_code == 200 and pela_conta.json()["id_lead"] == id_lead, pela_conta.text

    # Outro escritório não acha nem mexe.
    esc2, h2, _c2, _a2, _conta2 = await _semear(cliente, pool, f"Controle IA outro {marca}")
    assert (await cliente.get("/api/controle-ia/lead", params={"sessao": sessao}, headers=h2)).status_code == 404
    assert (await cliente.post("/api/controle-ia/desativar", json={"id_lead": id_lead}, headers=h2)).status_code == 404

    # Desativar até religar: mesmo serviço da tela Conversas (estado, nota, etiqueta, histórico).
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": id_lead, "minutos": 0}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["mudou"] is True and r.json()["lead"]["ia_ligada"] is False and "desativada" in r.json()["mensagem"]
    assert await _notas(pool, id_lead) == 1
    assert await pool.fetchval(
        "select count(*) from agentesia_acoes where id_lead = $1::uuid and tipo = 'etiquetar'", id_lead) == 0
    assert (await achar(sessao=sessao)).json()["ia_ligada"] is False

    # Clique repetido: não muda nada e não deixa outra nota.
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": id_lead, "minutos": 0}, headers=h)
    assert r.json()["mudou"] is False and "já estava desativada" in r.json()["mensagem"]
    assert await _notas(pool, id_lead) == 1

    # Trocar para um prazo (30 min) vale; o mesmo prazo de novo logo em seguida é repetição.
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": id_lead, "minutos": 30}, headers=h)
    assert r.json()["mudou"] is True and r.json()["lead"]["pausado_ate"] and "30 minutos" in r.json()["mensagem"]
    assert await _notas(pool, id_lead) == 2
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": id_lead, "minutos": 30}, headers=h)
    assert r.json()["mudou"] is False and await _notas(pool, id_lead) == 2
    assert (await cliente.post("/api/controle-ia/desativar", json={"id_lead": id_lead, "minutos": 45},
                               headers=h)).status_code == 422

    # Reativar (e de novo: sem nota nova).
    r = await cliente.post("/api/controle-ia/reativar", json={"id_lead": id_lead}, headers=h)
    assert r.json()["mudou"] is True and r.json()["lead"]["ia_ligada"] is True and "religada" in r.json()["mensagem"]
    assert await _notas(pool, id_lead) == 3
    r = await cliente.post("/api/controle-ia/reativar", json={"id_lead": id_lead}, headers=h)
    assert r.json()["mudou"] is False and "já estava ligada" in r.json()["mensagem"] and await _notas(pool, id_lead) == 3
    historico = {x["acao"] for x in (await cliente.get("/api/alteracoes", headers=h)).json()}
    assert {"desligou_ia", "religou_ia"} <= historico

    # Conversa encerrada: mensagem clara.
    encerrado = await _lead(pool, esc, canal, agente, f"João Encerrado {marca}", "55439" + str(uuid.uuid4().int)[:8],
                            estado="encerrado")
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": encerrado}, headers=h)
    assert r.status_code == 409 and "encerrada" in r.json()["detail"]
    assert (await cliente.post("/api/controle-ia/reativar", json={"id_lead": "x"}, headers=h)).status_code == 404

    # Plano B: busca por nome e por telefone, só do escritório.
    achados = (await cliente.get("/api/controle-ia/buscar", params={"q": f"Controle {marca}"}, headers=h)).json()
    assert [a["id_lead"] for a in achados] == [id_lead]
    assert [a["id_lead"] for a in (await cliente.get("/api/controle-ia/buscar", params={"q": fone[-8:]},
                                                        headers=h)).json()] == [id_lead]
    assert (await cliente.get("/api/controle-ia/buscar", params={"q": f"Controle {marca}"}, headers=h2)).json() == []
    # Rodinha do celular (29/12): sem acento acha com acento (e o contrário), e o telefone inteiro vale com ou sem o 9.
    for q, quem in ((f"joao encerrado {marca}", encerrado), (f"JOÃO ENCERRADO {marca}", encerrado), (f"({fone[2:4]}) 9{fone[4:]}", id_lead)):
        assert [a["id_lead"] for a in (await cliente.get("/api/controle-ia/buscar", params={"q": q}, headers=h)).json()] == [quem], q
    ultimas = (await cliente.get("/api/controle-ia/recentes", headers=h)).json()
    assert id_lead in [a["id_lead"] for a in ultimas] and "falou_em" in ultimas[0]
    assert id_lead not in [a["id_lead"] for a in (await cliente.get("/api/controle-ia/recentes", headers=h2)).json()]
    assert (await cliente.get("/api/controle-ia/buscar", params={"q": "%"}, headers=h)).json() == []


# ------------------------------------------------------------------ link da conversa (sem login)
def test_limpo_ignora_variavel_nao_preenchida():
    assert ci._limpo("{{id_do_card}}") == "" and ci._limpo("  ") == "" and ci._limpo(" abc ") == "abc"


def test_rotas_publicas_e_cartao_do_link():
    from app.servidor import criar_app, rotas_montadas
    caminhos = rotas_montadas(criar_app("painel"))
    assert {"/api/controle-ia/publico/lead", "/api/controle-ia/publico/desativar",
            "/api/controle-ia/publico/reativar"} <= caminhos
    # O cartão do link saiu da tela Integrações (pedido do dono, 3e35fca) e o componente, que não era usado em lugar
    # nenhum, foi apagado na limpeza de 12/12; as rotas e a ponte continuam.
    assert not (RAIZ / "painel" / "src" / "componentes" / "LinkControleIA.tsx").exists()
    assert "LinkControleIA" not in (RAIZ / "painel" / "src" / "telas" / "Integracoes.tsx").read_text(encoding="utf-8")
    ponte = (RAIZ / "painel" / "src" / "componentes" / "PonteControleIA.tsx").read_text(encoding="utf-8")
    assert "/api/controle-ia/publico" in ponte and "Não achamos este contato na IA" in ponte
    assert 'segredo: v("segredo")' in ponte and "p.conta ? <ControlePeloLink" in ponte


def test_segredo_do_link_por_escritorio(monkeypatch):
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "mestre")
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    from app.canal.webhook import segredo_do_escritorio
    assert ci.segredo_do_link(a) and ci.segredo_do_link(a) != ci.segredo_do_link(b)
    assert ci.segredo_do_link(a) != segredo_do_escritorio(a)            # não é o mesmo do webhook de mensagens
    monkeypatch.delenv("AGENTESIA_WEBHOOK_SEGREDO")
    assert ci.segredo_do_link(a) is None                                 # sem segredo geral: link nunca abre


@pg
async def test_link_da_conversa_sem_login(ambiente, monkeypatch):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(ci.api)
    pool = banco._pool
    ci._pedidos.clear()
    await _entrar(cliente, email_admin, "senha-admin-123")
    marca = uuid.uuid4().hex[:6]
    esc, h, canal, agente, conta = await _semear(cliente, pool, f"Link IA {marca}")
    esc2, _h2, _c2, _a2, conta2 = await _semear(cliente, pool, f"Link IA outro {marca}")
    segredo, segredo2 = ci.segredo_do_link(esc), ci.segredo_do_link(esc2)
    # O painel mostra o segredo do escritório em Integrações (é ele que vai no link).
    assert (await cliente.get("/api/integracoes", headers=h)).json()["segredo_controle_ia"] == segredo
    fone = "55439" + str(uuid.uuid4().int)[:8]
    sessao, contato_ext = f"sess-l-{marca}", f"cont-l-{marca}"
    id_lead = await _lead(pool, esc, canal, agente, f"Ana Link {marca}", fone, sessao, contato_ext)
    usuario_plataforma = str(uuid.uuid4())
    await pool.execute(
        """insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio, id_usuario_helena)
           values ($1, 'Bruna Atendente', 'x', 'atendente', $2::uuid, $3)""",
        f"bruna-{marca}@exemplo.com", esc, usuario_plataforma)
    cliente.cookies.clear()                                    # o link funciona sem sessão do painel

    def q(**extra):
        return {"id_da_conta": conta, "segredo": segredo, "id_do_atendimento": sessao,
                "id_do_contato": "{{id_do_contato}}", "telefone_do_contato": fone, **extra}

    # Sem segredo, com segredo errado ou com o segredo de OUTRO escritório: recusa (só o id da conta não basta).
    for errado in ("", "{{segredo}}", "x" * 40, segredo2):
        r = await cliente.get("/api/controle-ia/publico/lead", params=q(segredo=errado))
        # Vazio ou não preenchido = link sem segredo: aí vale a conferência na plataforma (este atendimento não existe lá).
        assert r.status_code == 401 and ("segredo" in r.json()["detail"] or "confirmar" in r.json()["detail"]), (errado, r.text)
    r = await cliente.post("/api/controle-ia/publico/desativar",
                           json={**q(), "segredo": segredo2, "minutos": 0, "id_do_contato": ""})
    assert r.status_code == 401 and await _notas(pool, id_lead) == 0

    # Conta certa: acha pelo atendimento, sem devolver o id do lead nem o telefone inteiro.
    r = await cliente.get("/api/controle-ia/publico/lead", params=q())
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["por"] == "sessao" and d["ia_ligada"] is True and "id_lead" not in d and fone not in r.text
    # Sem atendimento: pelo telefone.
    assert (await cliente.get("/api/controle-ia/publico/lead",
                              params=q(id_do_atendimento=""))).json()["por"] == "telefone"
    # Conta de outro escritório (com o segredo dele): o lead não existe lá. Com telefone, aparece como contato novo
    # (dá para desativar); sem telefone, "não tem lead".
    r = await cliente.get("/api/controle-ia/publico/lead", params=q(id_da_conta=conta2, segredo=segredo2))
    assert r.status_code == 200 and r.json()["sem_cadastro"] is True and r.json()["ia_ligada"] is True, r.text
    r = await cliente.get("/api/controle-ia/publico/lead",
                          params=q(id_da_conta=conta2, segredo=segredo2, telefone_do_contato=""))
    assert r.status_code == 404 and "não tem lead" in r.json()["detail"]
    # Conta desconhecida, inválida ou ausente.
    r = await cliente.get("/api/controle-ia/publico/lead", params=q(id_da_conta=str(uuid.uuid4())))
    assert r.status_code == 404 and "não está ligada" in r.json()["detail"]
    assert (await cliente.get("/api/controle-ia/publico/lead", params=q(id_da_conta="abc"))).status_code == 404
    r = await cliente.get("/api/controle-ia/publico/lead", params=q(id_da_conta="{{id_da_conta}}"))
    assert r.status_code == 400 and "id_da_conta" in r.json()["detail"]
    # Sem dados da conversa.
    assert (await cliente.get("/api/controle-ia/publico/lead",
                              params={"id_da_conta": conta, "segredo": segredo})).status_code == 400
    # id_lead vindo do navegador é ignorado: sem os dados da conversa nada muda.
    r = await cliente.post("/api/controle-ia/publico/desativar", json={"id_da_conta": conta, "segredo": segredo, "id_lead": id_lead})
    assert r.status_code == 400
    assert await _notas(pool, id_lead) == 0

    # Desativar pelo link (2 h) com o atendente da plataforma: nota e histórico dizem "pelo link da conversa".
    corpo = {"id_da_conta": conta, "segredo": segredo, "id_do_atendimento": sessao, "id_do_contato": contato_ext,
             "telefone_do_contato": fone, "id_do_usuario": usuario_plataforma}
    r = await cliente.post("/api/controle-ia/publico/desativar", json={**corpo, "minutos": 120})
    assert r.status_code == 200, r.text
    assert r.json()["mudou"] is True and r.json()["lead"]["ia_ligada"] is False and "id_lead" not in r.json()["lead"]
    nota = await pool.fetchval(
        "select resumo from agentesia_alteracoes where id_registro = $1::uuid and acao = 'desligou_ia'", id_lead)
    assert "pelo link da conversa (Bruna Atendente)" in nota and "120 min" in nota
    alteracao = await pool.fetchrow(
        """select id_usuario, resumo, depois from agentesia_alteracoes
           where id_registro = $1::uuid and acao = 'desligou_ia'""", id_lead)
    assert "pelo link da conversa" in alteracao["resumo"] and alteracao["id_usuario"] is not None
    assert usuario_plataforma in str(alteracao["depois"]) and '"link"' in str(alteracao["depois"])
    # Repetido logo em seguida: sem nota nova.
    r = await cliente.post("/api/controle-ia/publico/desativar", json={**corpo, "minutos": 120})
    assert r.json()["mudou"] is False and await _notas(pool, id_lead) == 1
    # Pela conta de outro escritório não mexe.
    r = await cliente.post("/api/controle-ia/publico/reativar", json={**corpo, "id_da_conta": conta2, "segredo": segredo2})
    assert r.status_code == 404 and await _notas(pool, id_lead) == 1

    # Reativar sem id_do_usuario preenchido: nota "pelo link da conversa", sem nome.
    r = await cliente.post("/api/controle-ia/publico/reativar", json={**corpo, "id_do_usuario": "{{id_do_usuario}}"})
    assert r.status_code == 200 and r.json()["mudou"] is True and r.json()["lead"]["ia_ligada"] is True
    notas = [x["t"] for x in await pool.fetch(
        "select resumo as t from agentesia_alteracoes where id_registro = $1::uuid and acao in ('desligou_ia', 'religou_ia') order by criado_em",
        id_lead)]
    assert len(notas) == 2 and "religada" in notas[1] and "pelo link da conversa " in notas[1] and "(" not in notas[1].split(" em ")[0]

    # Conversa encerrada: mensagem clara.
    fone2 = "55439" + str(uuid.uuid4().int)[:8]
    await _lead(pool, esc, canal, agente, f"Encerrado Link {marca}", fone2, estado="encerrado")
    r = await cliente.post("/api/controle-ia/publico/desativar", json={"id_da_conta": conta, "segredo": segredo,
                                                                         "telefone_do_contato": fone2})
    assert r.status_code == 409 and "encerrada" in r.json()["detail"]

    # Limite de taxa por conta (a outra conta segue livre).
    ci._pedidos.clear()
    monkeypatch.setattr(ci, "LIMITE_POR_CONTA", 3)
    codigos = [(await cliente.get("/api/controle-ia/publico/lead", params=q())).status_code for _ in range(4)]
    assert codigos == [200, 200, 200, 429]
    assert (await cliente.get("/api/controle-ia/publico/lead",
                              params=q(id_da_conta=conta2, segredo=segredo2))).status_code == 200   # contato novo lá
    # Limite por IP (contas inventadas não escapam).
    ci._pedidos.clear()
    monkeypatch.setattr(ci, "LIMITE_POR_IP", 2)
    codigos = [(await cliente.get("/api/controle-ia/publico/lead", params=q(id_da_conta=str(uuid.uuid4())))).status_code
               for _ in range(3)]
    assert codigos == [404, 404, 429]
    ci._pedidos.clear()


# ------------------------------------------------------------------ contato que a IA ainda não atendeu (07/12)
@pg
async def test_desativar_contato_sem_lead_grava_desativado(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(ci.api)
    pool = banco._pool
    ci._pedidos.clear()
    await _entrar(cliente, email_admin, "senha-admin-123")
    marca = uuid.uuid4().hex[:6]
    esc, h, canal, _agente, conta = await _semear(cliente, pool, f"Sem lead {marca}")
    segredo = ci.segredo_do_link(esc)
    fone = "55439" + str(uuid.uuid4().int)[:8]
    sessao, contato_ext = f"sess-n-{marca}", f"cont-n-{marca}"
    cliente.cookies.clear()
    corpo = {"id_da_conta": conta, "segredo": segredo, "id_do_atendimento": sessao, "id_do_contato": contato_ext,
             "telefone_do_contato": fone}

    r = await cliente.get("/api/controle-ia/publico/lead", params=corpo)
    assert r.status_code == 200 and r.json()["sem_cadastro"] is True and fone not in r.text, r.text
    assert not await pool.fetchval("select count(*) from agentesia_contatos where telefone_normalizado = $1", fone)

    # Reativar quem não existe: continua "não tem lead" (nada a religar).
    assert (await cliente.post("/api/controle-ia/publico/reativar", json=corpo)).status_code == 404

    r = await cliente.post("/api/controle-ia/publico/desativar", json={**corpo, "minutos": 0})
    assert r.status_code == 200, r.text
    assert r.json()["mudou"] is True and r.json()["lead"]["ia_ligada"] is False
    lead = await pool.fetchrow(
        """select l.id, l.estado, l.motivo_estado, l.id_sessao_helena, l.id_canal, l.origem, c.id_contato_helena
           from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
           where c.id_escritorio = $1::uuid and c.telefone_normalizado = $2""", esc, fone)
    assert (lead["estado"], lead["motivo_estado"], lead["id_sessao_helena"], lead["id_contato_helena"]) ==         ("pausado", "desativada_pela_equipe", sessao, contato_ext)
    assert str(lead["id_canal"]) == str(canal) and "controle_ia" in str(lead["origem"])
    assert await _notas(pool, str(lead["id"])) == 1

    # Agora o lead existe: o link acha, mostra desativada, e o reativar funciona.
    r = await cliente.get("/api/controle-ia/publico/lead", params=corpo)
    assert r.status_code == 200 and r.json()["ia_ligada"] is False and "sem_cadastro" not in r.json()
    r = await cliente.post("/api/controle-ia/publico/reativar", json=corpo)
    assert r.status_code == 200 and r.json()["lead"]["ia_ligada"] is True

    # Pelo painel (sessão): contato sem lead e sem id_lead, pelos dados da conversa.
    await _entrar(cliente, email_admin, "senha-admin-123")
    fone2 = "55439" + str(uuid.uuid4().int)[:8]
    r = await cliente.get("/api/controle-ia/lead", params={"telefone": fone2}, headers=h)
    assert r.status_code == 200 and r.json()["sem_cadastro"] is True and r.json()["id_lead"] == ""
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": "", "telefone": fone2, "minutos": 30}, headers=h)
    assert r.status_code == 200 and r.json()["lead"]["ia_ligada"] is False and r.json()["lead"]["id_lead"], r.text
    # Sem telefone nenhum: não tem como guardar.
    r = await cliente.post("/api/controle-ia/desativar", json={"id_lead": "", "sessao": "nada"}, headers=h)
    assert r.status_code == 400


@pg
async def test_link_sem_segredo_confere_o_atendimento_na_plataforma(ambiente):  # noqa: F811
    """Link único cadastrado na plataforma (sem segredo, 07/12): vale se o atendimento existe na plataforma com o
    token do escritório da conta e é do contato do link. Funciona sem login no painel."""
    from app.banco.postgres import token_helena
    cliente, simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(ci.api)
    pool = banco._pool
    ci._pedidos.clear()
    ci._conferidos.clear()
    await _entrar(cliente, email_admin, "senha-admin-123")
    marca = uuid.uuid4().hex[:6]
    esc, _h, canal, agente, conta = await _semear(cliente, pool, f"Sem segredo {marca}")
    _esc2, _h2, _c2, _a2, conta2 = await _semear(cliente, pool, f"Sem segredo outro {marca}")
    fone = "55439" + str(uuid.uuid4().int)[:8]
    sessao, contato_ext = f"sess-s-{marca}", f"cont-s-{marca}"
    id_lead = await _lead(pool, esc, canal, agente, f"Rita {marca}", fone, sessao, contato_ext)
    token = await token_helena(pool, esc)
    simulada.sessoes[sessao] = (f"Bearer {token}", contato_ext)
    cliente.cookies.clear()                                     # atendente da plataforma, sem login no painel
    q = {"id_da_conta": conta, "id_do_atendimento": sessao, "id_do_contato": contato_ext, "telefone_do_contato": fone,
         "segredo": "{{segredo}}"}

    r = await cliente.get("/api/controle-ia/publico/lead", params=q)
    assert r.status_code == 200 and r.json()["por"] == "sessao" and r.json()["ia_ligada"] is True, r.text
    r = await cliente.post("/api/controle-ia/publico/desativar", json={**q, "minutos": 30})
    assert r.status_code == 200 and r.json()["lead"]["ia_ligada"] is False, r.text
    assert await _notas(pool, id_lead) == 1
    # Conferido uma vez só (o popup atualiza a cada 30 s: não pergunta de novo à plataforma).
    assert sum(1 for _m, c in simulada.pedidos if c == f"/chat/v2/session/{sessao}") == 1

    # Mesma conversa pela conta de outro escritório: a plataforma não acha o atendimento com o token dele.
    r = await cliente.post("/api/controle-ia/publico/reativar", json={**q, "id_da_conta": conta2})
    assert r.status_code == 401 and "confirmar" in r.json()["detail"]
    # Contato que não é o do atendimento, sem atendimento, atendimento inventado: recusa.
    r = await cliente.get("/api/controle-ia/publico/lead", params={**q, "id_do_contato": "outro-contato"})
    assert r.status_code == 401 and "confirmar" in r.json()["detail"]
    r = await cliente.get("/api/controle-ia/publico/lead", params={**q, "id_do_atendimento": "{{id_do_atendimento}}"})
    assert r.status_code == 401 and "atendimento" in r.json()["detail"]
    r = await cliente.get("/api/controle-ia/publico/lead", params={**q, "id_do_atendimento": f"inventado-{marca}"})
    assert r.status_code == 401
    assert await _notas(pool, id_lead) == 1
    ci._conferidos.clear()


@pg
async def test_atalhos_da_rodinha_do_celular(ambiente, monkeypatch):  # noqa: F811
    """Só os apps que a conta tem, com os dados da conversa; lead de outro escritório não aparece (29/12)."""
    from urllib.parse import parse_qs, urlsplit
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(ci.api)
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    marca = uuid.uuid4().hex[:6]
    esc, h, canal, agente, conta = await _semear(cliente, pool, f"Rodinha {marca}")
    _e2, h2, _c2, _a2, _conta2 = await _semear(cliente, pool, f"Rodinha outro {marca}")
    sessao = f"sess-r-{marca}"
    lead = await _lead(pool, esc, canal, agente, f"Rita {marca}", "55439" + str(uuid.uuid4().int)[:8], sessao, f"cont-r-{marca}")
    sem_conversa = await _lead(pool, esc, canal, agente, f"Sem {marca}", "55439" + str(uuid.uuid4().int)[:8])

    async def pedir(quem, cab=h):
        return await cliente.get("/api/controle-ia/atalhos", params={"id_lead": quem}, headers=cab)
    liberado = {"sim": False}

    async def libera(*_a, **_k):
        return liberado["sim"]
    monkeypatch.setattr(ci.cobranca, "libera_no_plano", libera)
    d = (await pedir(lead)).json()
    assert [a["codigo"] for a in d["apps"]] == ["agendar", "comandos"] and d["sessao"] == sessao      # abaixo do Ouro
    liberado["sim"] = True
    monkeypatch.setenv("AGENTESIA_ANALISTA_SEGREDO", "s")
    d = (await pedir(lead)).json()
    assert [a["codigo"] for a in d["apps"]] == ["resumo", "agendar", "analista", "exportar", "comandos"]
    for a in d["apps"]:
        campos = parse_qs(urlsplit(a["url"]).query)
        assert campos["id_da_conta"] == [conta] and campos["id_do_atendimento"] == [sessao], a
        assert ("assinatura" in campos) == (a["codigo"] == "analista")
    assert (await pedir(sem_conversa)).json()["apps"] == []
    # 02/01: sem atendimento vinculado, o botão IA da rodinha dava erro; agora vale o próprio lead, só do escritório dele.
    async def lead_dele(quem, cab=h):
        return await cliente.get("/api/controle-ia/lead", params={"id_lead": quem}, headers=cab)
    assert (await lead_dele(sem_conversa)).json()["id_lead"] == str(sem_conversa)
    assert (await lead_dele(sem_conversa, h2)).status_code == 404 and (await lead_dele("x")).status_code == 400
    assert (await pedir(lead, h2)).status_code == 404 and (await pedir("x")).status_code == 400
    # Quem é do escritório não vê o painel de comandos, que é da equipe LawChat.
    from app.gestao.rotas import Contexto
    assert "lawchat" in Contexto.__dict__ and ("comandos", "lawchat") in {(a[0], a[3]) for a in ci._APPS}
