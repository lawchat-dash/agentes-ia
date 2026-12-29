"""Grupo de alerta por conta (dono, 17/12; migração 033).

O número da LawChat (Z-API) cria UM grupo por conta, "Alerta de Contrato | <escritório>", com o titular dentro, a foto
da LawChat e a descrição com o link de convite. Todos os avisos da conta saem UMA vez no grupo, pelo número da LawChat,
com canal oficial ou não (a Helena não entra no envio). Z-API e Helena simuladas.
"""

import json
import os
import uuid

import httpx
import pytest

from app import grupo_alerta, notificacoes
from app.gestao import relatorio_diario as rd

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
GRUPO = "120363999000000001-group"


class ZapiFalsa:
    def __init__(self) -> None:
        self.pedidos: list[tuple[str, dict]] = []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        caminho = pedido.url.path.split("/token/", 1)[-1].split("/", 1)[-1]
        corpo = json.loads(pedido.content) if pedido.content else {}
        self.pedidos.append((caminho, corpo))
        if caminho == "status":
            return httpx.Response(200, json={"connected": True})
        if caminho == "create-group":
            return httpx.Response(200, json={"phone": GRUPO, "invitationLink": "https://chat.whatsapp.com/LINK1", "phonesNotAdded": []})
        if caminho == "groups":
            return httpx.Response(200, json=[{"phone": "120363888000000002-group", "name": "IA - AVISO DE CONTRATO", "isGroup": True}])
        if caminho.startswith("group-invitation-link/"):
            return httpx.Response(200, json={"invitationLink": "https://chat.whatsapp.com/VELHO"})
        if caminho in ("update-group-photo", "update-group-description", "add-participant", "add-admin", "update-group-name"):
            return httpx.Response(200, json={"value": True})
        if caminho.startswith("redefine-invitation-link/"):
            return httpx.Response(200, json={"invitationLink": "https://chat.whatsapp.com/LINK2"})
        if caminho == "send-text":
            return httpx.Response(200, json={"zaapId": "z1", "messageId": "m1", "id": "m1"})
        return httpx.Response(404, json={"error": caminho})

    def de(self, caminho: str) -> list[dict]:
        return [c for p, c in self.pedidos if p == caminho]


# ----------------------------------------------------------------------------- sem banco
def test_nome_descricao_e_foto():
    assert grupo_alerta.nome_do_grupo("Duarte & Prado") == "Alerta de Contrato | Duarte & Prado"
    assert len(grupo_alerta.nome_do_grupo("x" * 300)) == grupo_alerta.MAX_NOME
    texto = grupo_alerta.descricao("Duarte & Prado", "https://chat.whatsapp.com/ABC")
    assert "Duarte & Prado" in texto and "https://chat.whatsapp.com/ABC" in texto and "LawChat" in texto
    assert "Convite" not in grupo_alerta.descricao("X", None)
    assert (grupo_alerta.foto_base64() or "").startswith("data:image/jpeg;base64,")
    assert grupo_alerta.numero_valido("(31) 99999-0000") == "5531999990000" and grupo_alerta.numero_valido("123") is None


# ----------------------------------------------------------------------------- com banco
async def _ligar_zapi(cliente) -> None:
    resposta = await cliente.put("/api/admin/relatorio-diario/zapi", json={"id_instancia": "INSTANCIA123", "token": "TOKEN-" + uuid.uuid4().hex})
    assert resposta.status_code == 200, resposta.text


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_painel_cria_grupo_adiciona_e_troca_link(ambiente):
    from tests.test_gestao import _entrar
    from tests.test_lixeira_solta_numero import _escritorio

    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    zapi = ZapiFalsa()
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zapi))
    try:
        await pool.execute("delete from agentesia_zapi")
        # Os ids de grupo são fixos: sem limpar, a 2ª rodada no mesmo banco acha o vínculo da 1ª.
        await pool.execute("delete from agentesia_grupo_alerta where id_grupo = any($1::text[])", [GRUPO, "120363888000000002-group"])
        esc, h, _canal, _oficial = await _escritorio(cliente, pool, "Prado " + uuid.uuid4().hex[:4], "token-" + uuid.uuid4().hex[:8])

        # Sem Z-API conectada: avisa, não cria nada.
        sem = await cliente.post("/api/avisos/grupo", headers=h, json={"titular": "(31) 99999-0000"})
        assert sem.status_code == 503, sem.text
        await _ligar_zapi(cliente)

        tela = (await cliente.get("/api/avisos", headers=h)).json()
        assert tela["grupo"] is None and tela["grupo_nome_sugerido"].startswith("Alerta de Contrato | ")
        assert (await cliente.post("/api/avisos/grupo", headers=h, json={"titular": "123"})).status_code == 400

        criado = await cliente.post("/api/avisos/grupo", headers=h, json={"titular": "(31) 99999-0000", "extras": ["31 98888-1111", ""]})
        assert criado.status_code == 200, criado.text
        [pedido] = zapi.de("create-group")
        assert pedido["phones"] == ["5531999990000", "5531988881111", "553140035627"] and pedido["groupName"] == tela["grupo_nome_sugerido"]
        assert zapi.de("add-admin") == [{"groupId": GRUPO, "phones": ["553140035627"]}]          # equipe LawChat como admin
        assert zapi.de("update-group-photo")[0]["groupPhoto"].startswith("data:image/jpeg;base64,")
        assert "https://chat.whatsapp.com/LINK1" in zapi.de("update-group-description")[0]["groupDescription"]
        grupo = (await cliente.get("/api/avisos", headers=h)).json()["grupo"]
        assert grupo["link"] == "https://chat.whatsapp.com/LINK1" and grupo["foto_ok"] and grupo["descricao_ok"]

        # Um grupo por conta.
        assert (await cliente.post("/api/avisos/grupo", headers=h, json={"titular": "(31) 99999-0000"})).status_code == 409

        membros = await cliente.post("/api/avisos/grupo/membros", headers=h, json={"numeros": ["(11) 97777-2222"]})
        assert membros.status_code == 200, membros.text
        assert zapi.de("add-participant")[-1] == {"autoInvite": True, "groupId": GRUPO, "phones": ["5511977772222"]}

        novo = await cliente.post("/api/avisos/grupo/novo-link", headers=h)
        assert novo.json()["link"] == "https://chat.whatsapp.com/LINK2"
        assert "LINK2" in zapi.de("update-group-description")[-1]["groupDescription"]
        assert (await cliente.get("/api/avisos", headers=h)).json()["grupo"]["link"] == "https://chat.whatsapp.com/LINK2"
        assert esc

        # Equipe LawChat: usar um grupo que já existe numa OUTRA conta (troca nome, foto, descrição; LawChat admin).
        esc2, h2, _c2, _o2 = await _escritorio(cliente, pool, "Costa " + uuid.uuid4().hex[:4], "token-" + uuid.uuid4().hex[:8])
        grupos = (await cliente.get("/api/admin/grupo-alerta/grupos")).json()
        existente = next(g for g in grupos if g["id"] == "120363888000000002-group")
        assert existente["usado_por"] is None
        assert (await cliente.post(f"/api/admin/grupo-alerta/{esc2}/vincular", json={"id_grupo": GRUPO})).status_code == 409   # de outra conta
        vinculo = await cliente.post(f"/api/admin/grupo-alerta/{esc2}/vincular", json={"id_grupo": existente["id"], "titular": "(31) 99449-1260"})
        assert vinculo.status_code == 200, vinculo.text
        assert all(vinculo.json()["passos"].values()), vinculo.json()
        assert zapi.de("update-group-name")[-1]["groupId"] == existente["id"]
        assert zapi.de("add-participant")[-1]["phones"] == ["5531994491260", "553140035627"]
        assert "VELHO" in zapi.de("update-group-description")[-1]["groupDescription"]
        assert (await cliente.get("/api/avisos", headers=h2)).json()["grupo"]["link"] == "https://chat.whatsapp.com/VELHO"
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_aviso_sai_uma_vez_no_grupo_pela_lawchat_mesmo_com_canal_oficial():
    from app.acoes import Executor
    from app.banco.postgres import RepositorioPostgres
    from app.canal.helena_conta import HelenaConta

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    zapi = ZapiFalsa()
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zapi))
    try:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        segredo_zapi = await pool.fetchval("select vault.create_secret('TOKEN-Z', 'teste-zapi')")
        await pool.execute("""insert into agentesia_zapi (id, id_instancia, id_segredo_token, situacao) values (1, 'INST', $1, 'ok')
                              on conflict (id) do update set id_instancia = 'INST', id_segredo_token = excluded.id_segredo_token""", segredo_zapi)
        segredo = await pool.fetchval("select vault.create_secret('token-grupo', 'teste')")
        esc = await pool.fetchval("insert into agentesia_escritorios (nome, config) values ('Grupo', $1::jsonb) returning id",
                                  json.dumps({"avisos_janela_h": 0}))
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao) values ($1, 'helena', $2, 'ok')",
                           esc, segredo)
        # Só canal OFICIAL na conta: pela lista antiga o aviso não sairia; pelo grupo sai pela LawChat.
        canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado, tipo, tipo_helena) "
                                    "values ($1, $2, 'oficial', 'CloudAPI') returning id", esc, "5511" + str(uuid.uuid4().int)[:9])
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) "
                                      "values ($1, 'Rosa', '5511966665555') returning id", esc)
        lead = await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_sessao_helena) "
                                   "values ($1, $2, $3, 'sessao-grupo') returning id", esc, contato, canal)
        await pool.execute("""insert into agentesia_notificacoes (id_escritorio, tipo_evento, nome, modelo_mensagem, destinatarios, habilitada)
                              values ($1, 'sinal:quer_videochamada', 'Videochamada', $2, '[]'::jsonb, true)""", esc, notificacoes.MODELO_PADRAO)
        await pool.execute("insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome) values ($1, $2, 'Alerta de Contrato | Grupo')",
                           esc, GRUPO)
        await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=str(lead), id_turno=None, acoes=[
            {"tipo": "preparar_aviso", "chave_unica": f"{lead}:grupo:aviso", "dados": {"evento": "sinal:quer_videochamada"}}])

        helena: list[httpx.Request] = []

        def falsa(pedido: httpx.Request) -> httpx.Response:
            helena.append(pedido)
            return httpx.Response(200, json={"id": "h1"})

        executor = Executor(pool, "https://api.helena.run", helena_por_token=lambda token, url: HelenaConta(
            token, url, httpx.AsyncClient(transport=httpx.MockTransport(falsa))))
        await executor.rodar_uma_vez()                     # prepara
        await executor.rodar_uma_vez()                     # envia
        [envio] = zapi.de("send-text")
        assert envio["phone"] == GRUPO and "Rosa" in envio["message"]
        assert not [p for p in helena if p.url.path == "/chat/v1/message/send"]
        situacao = await pool.fetch("select tipo, situacao, dados from agentesia_acoes where id_lead = $1 order by criado_em", lead)
        assert [(s["tipo"], s["situacao"]) for s in situacao] == [("preparar_aviso", "feita"), ("notificar", "feita")]
        assert not await pool.fetchval("select exists(select 1 from agentesia_eventos where id_escritorio = $1 and tipo = 'aviso_numero_oficial')", esc)
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None
        await repo.fechar()


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_segundo_grupo_so_do_contrato_assinado():
    """29/12 (Sousa & Costa): o contrato assinado sai nos dois grupos; os outros avisos, só no de sempre."""
    from app.acoes import Executor
    from app.banco.postgres import RepositorioPostgres
    from tests.test_zapsign_agente import _montar

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool, zapi, normal = repo._pool, ZapiFalsa(), "120363777000000003-group"
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zapi))
    try:
        esc, lead, _ = await _montar(pool)
        segredo = await pool.fetchval("select vault.create_secret('TOKEN-Z', 'teste-zapi')")
        await pool.execute("""insert into agentesia_zapi (id, id_instancia, id_segredo_token, situacao) values (1, 'INST', $1, 'ok')
                              on conflict (id) do update set id_instancia = 'INST', id_segredo_token = excluded.id_segredo_token""", segredo)
        await pool.execute("delete from agentesia_grupo_alerta where id_grupo = $1", normal)
        await pool.execute("insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome) values ($1, $2, 'Sempre')", esc, normal)
        await pool.execute("update agentesia_escritorios set config = '{\"avisos_janela_h\": 0}'::jsonb where id = $1", esc)
        for evento in ("contrato_assinado", "sinal:quer_videochamada"):
            await pool.execute("""insert into agentesia_notificacoes (id_escritorio, tipo_evento, nome, modelo_mensagem, destinatarios, habilitada)
                                  values ($1, $2, $2, $3, '[]'::jsonb, true)""", esc, evento, notificacoes.MODELO_PADRAO)
        executor = Executor(pool, "https://api.helena.run")

        async def rodar(tipo, dados, chave):
            await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=None if tipo == "criar_grupo_assinado" else str(lead), id_turno=None,
                                        acoes=[{"tipo": tipo, "chave_unica": f"{lead}:{chave}", "dados": dados}])
            antes = len(zapi.de("send-text"))
            for _ in range(3):
                await executor.rodar_uma_vez()
            return sorted(p["phone"] for p in zapi.de("send-text")[antes:])

        assert await rodar("preparar_aviso", {"evento": "contrato_assinado"}, "a") == [normal]        # sem o 2º grupo, igual a antes
        for vez in ("c1", "c2"):                                                                       # pedir de novo não cria outro
            await rodar("criar_grupo_assinado", {"numeros": ["31 98888-1111", "12"]}, vez)
        [pedido] = zapi.de("create-group")
        assert pedido["groupName"] == "Alerta de Contrato Assinado | ZapSign agente" and pedido["phones"] == ["5531988881111", "553140035627"]
        guardado = grupo_alerta.dados_json(await pool.fetchval("select config from agentesia_escritorios where id = $1", esc))
        assert guardado["avisos_janela_h"] == 0 and guardado["grupo_contrato_assinado"]["link"] == "https://chat.whatsapp.com/LINK1"
        assert await rodar("preparar_aviso", {"evento": "contrato_assinado"}, "b") == sorted([normal, GRUPO])
        assert await rodar("preparar_aviso", {"evento": "sinal:quer_videochamada"}, "v") == [normal]
    finally:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None
        await repo.fechar()


# fixture do painel (Helena simulada); importada aqui para o pytest achar
from tests.test_gestao import ambiente  # noqa: E402,F401
