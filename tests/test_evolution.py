"""Evolution API no lugar da Z-API (dono, 22/12): o mesmo número da LawChat, os mesmos grupos.

Evolution simulada. Confere: ids dos grupos continuam no formato da Z-API (nada vinculado muda), o número da própria
instância não entra como participante, foto em base64 puro, envio com "digitando", erro de desconexão que a fila
entende, e a troca de provedor pela tela levando o grupo de alerta junto.
"""

import json
import os
import uuid
from datetime import datetime, timezone

import httpx
import pytest

from app import acoes, grupo_alerta
from app.evolution import Evolution, para_evolution, para_zapi
from app.gestao import relatorio_diario as rd
from tests.test_gestao import ambiente  # noqa: F401  (fixture)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
MEU = "553140035627"
JID = "120363777000000001@g.us"


class EvolutionFalsa:
    def __init__(self, conectada: bool = True) -> None:
        self.pedidos: list[tuple[str, str, dict]] = []
        self.conectada = conectada

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        caminho = pedido.url.path.strip("/")
        corpo = json.loads(pedido.content) if pedido.content else {}
        self.pedidos.append((caminho.rsplit("/", 1)[0], pedido.url.params.get("groupJid") or "", corpo))
        assert pedido.headers.get("apikey") == "CHAVE-EVO-123", "a chave vai no header apikey"
        if not self.conectada and not caminho.startswith("instance/"):
            return httpx.Response(400, json={"status": 400, "error": "Bad Request", "response": {"message": ["Connection Closed"]}})
        if caminho.startswith("instance/connectionState"):
            return httpx.Response(200, json={"instance": {"instanceName": "Lawchat", "state": "open" if self.conectada else "close"}})
        if caminho.startswith("instance/fetchInstances"):
            return httpx.Response(200, json=[{"name": "Lawchat", "ownerJid": MEU + "@s.whatsapp.net"}])
        if caminho.startswith("group/fetchAllGroups"):
            return httpx.Response(200, json=[{"id": "120363888000000002@g.us", "subject": "IA - AVISO DE CONTRATO"},
                                             {"id": "553199990000-1623281429@g.us", "subject": "Grupo antigo"}])
        if caminho.startswith("group/create"):
            return httpx.Response(201, json={"id": JID, "subject": corpo["subject"],
                                             "participants": [{"id": p + "@s.whatsapp.net"} for p in corpo["participants"][:1]]})
        if caminho.startswith("group/inviteCode"):
            return httpx.Response(200, json={"inviteUrl": "https://chat.whatsapp.com/EVO1", "inviteCode": "EVO1"})
        if caminho.startswith("group/revokeInviteCode"):
            return httpx.Response(201, json={"revoked": True, "inviteCode": "EVO2"})
        if caminho.startswith("group/updateParticipant"):
            return httpx.Response(201, json={"updateParticipants": [{"status": "200", "jid": p + "@s.whatsapp.net"} for p in corpo["participants"]]})
        if caminho.startswith(("group/updateGroupPicture", "group/updateGroupDescription", "group/updateGroupSubject")):
            return httpx.Response(201, json={"update": "success"})
        if caminho.startswith("message/sendText"):
            return httpx.Response(201, json={"key": {"id": "EVO-MSG-1", "remoteJid": corpo["number"]}, "status": "PENDING"})
        return httpx.Response(404, json={"error": caminho})

    def de(self, rota: str) -> list[tuple[str, dict]]:
        return [(g, c) for p, g, c in self.pedidos if p == rota]


def _cliente(falsa: EvolutionFalsa) -> Evolution:
    return Evolution("https://evo.exemplo", "Lawchat", "CHAVE-EVO-123", httpx.AsyncClient(transport=httpx.MockTransport(falsa)))


def test_ids_dos_grupos_ida_e_volta():
    for zapi in ("120363999000000001-group", "553199990000-1623281429"):
        assert para_zapi(para_evolution(zapi)) == zapi
    assert para_evolution("120363999000000001-group") == "120363999000000001@g.us"
    assert para_evolution("553199990000-1623281429") == "553199990000-1623281429@g.us"
    assert para_evolution("(31) 98693-6492") == "31986936492" and para_evolution(JID) == JID


async def test_cliente_faz_o_que_a_zapi_fazia():
    falsa = EvolutionFalsa()
    evo = _cliente(falsa)
    assert (await evo.status())["connected"] is True
    grupos = await evo.grupos()
    assert {g["id"] for g in grupos} == {"120363888000000002-group", "553199990000-1623281429"}   # formato que o sistema guarda
    criado = await evo.criar_grupo("Alerta de Contrato | X", ["5531999990000", MEU])
    assert criado["phone"] == "120363777000000001-group"
    [(_, corpo)] = falsa.de("group/create")
    assert corpo["participants"] == ["5531999990000"], "o número da própria instância não entra como participante"
    assert await evo.link_do_grupo(criado["phone"]) == "https://chat.whatsapp.com/EVO1"
    assert await evo.novo_link_do_grupo(criado["phone"]) == "https://chat.whatsapp.com/EVO2"
    assert await evo.foto_do_grupo(criado["phone"], "data:image/jpeg;base64,QUJD")
    [(grupo, corpo)] = falsa.de("group/updateGroupPicture")
    assert grupo == JID and corpo == {"image": "QUJD"}
    await evo.promover_admin(criado["phone"], [MEU, "5531988881111"])
    [(_, corpo)] = falsa.de("group/updateParticipant")
    assert corpo == {"action": "promote", "participants": ["5531988881111"]}
    enviado = await evo.enviar_texto(criado["phone"], "Olá, ação: contrato assinado ✅")
    [(_, corpo)] = falsa.de("message/sendText")
    assert corpo["number"] == JID and corpo["text"] == "Olá, ação: contrato assinado ✅" and 4000 <= corpo["delay"] <= 9000
    assert corpo["linkPreview"] is False                       # o link do anúncio não vira cartão com foto no aviso
    assert enviado["messageId"] == "EVO-MSG-1"


async def test_desconectado_faz_o_aviso_esperar_na_fila():
    evo = _cliente(EvolutionFalsa(conectada=False))
    with pytest.raises(rd.ErroZapi) as erro:
        await evo.enviar_texto("120363777000000001-group", "oi")
    # a fila prefixa "Z-API:" no erro do envio pelo número da LawChat; desconectado = espera a volta, não descarta
    assert acoes.zapi_fora("notificar", f"Z-API: {erro.value}", datetime.now(timezone.utc))


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_troca_pela_tela_e_o_grupo_de_alerta_sai_pela_evolution(ambiente):
    from tests.test_gestao import _entrar
    from tests.test_grupo_alerta import ZapiFalsa
    from tests.test_lixeira_solta_numero import _escritorio

    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    evo, zapi = EvolutionFalsa(), ZapiFalsa()

    def rede(pedido: httpx.Request) -> httpx.Response:
        return (zapi if "/instances/" in pedido.url.path else evo)(pedido)

    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(rede))
    try:
        await pool.execute("delete from agentesia_zapi")
        await pool.execute("delete from agentesia_grupo_alerta where id_grupo = $1", "120363777000000001-group")
        assert (await cliente.put("/api/admin/relatorio-diario/zapi", json={"id_instancia": "INSTANCIA123", "token": "TOKEN-" + uuid.uuid4().hex})).status_code == 200
        # Não troca para a Evolution antes de ela estar salva e conectada.
        assert (await cliente.put("/api/admin/relatorio-diario/provedor", json={"provedor": "evolution"})).status_code == 409
        r = await cliente.put("/api/admin/relatorio-diario/evolution",
                              json={"url": "https://evo.exemplo/", "instancia": "Lawchat", "chave": "CHAVE-EVO-123"})
        assert r.status_code == 200 and r.json()["evolution_situacao"] == "ok" and r.json()["final_evolution"] == "-123"
        assert "CHAVE-EVO-123" not in r.text and r.json()["provedor"] == "zapi"
        r = await cliente.put("/api/admin/relatorio-diario/provedor", json={"provedor": "evolution"})
        assert r.status_code == 200 and r.json()["provedor"] == "evolution"

        esc, h, _canal, _oficial = await _escritorio(cliente, pool, "Evo " + uuid.uuid4().hex[:4], "token-" + uuid.uuid4().hex[:8])
        criado = await cliente.post("/api/avisos/grupo", headers=h, json={"titular": "(31) 99999-0000"})
        assert criado.status_code == 200, criado.text
        assert evo.de("group/create") and not zapi.de("create-group"), "criou pela Evolution, não pela Z-API"
        grupo = (await cliente.get("/api/avisos", headers=h)).json()["grupo"]
        assert grupo["link"] == "https://chat.whatsapp.com/EVO1" and grupo["foto_ok"] and grupo["descricao_ok"]
        assert await pool.fetchval("select id_grupo from agentesia_grupo_alerta where id_escritorio = $1::uuid", esc) == "120363777000000001-group"
        assert await grupo_alerta.enviar(pool, "120363777000000001-group", "teste")
        assert evo.de("message/sendText")[-1][1]["number"] == JID

        # Volta para a Z-API: o mesmo grupo continua valendo.
        r = await cliente.put("/api/admin/relatorio-diario/provedor", json={"provedor": "zapi"})
        assert r.status_code == 200 and r.json()["provedor"] == "zapi"
        await grupo_alerta.enviar(pool, "120363777000000001-group", "teste z-api")
        assert zapi.de("send-text")[-1]["phone"] == "120363777000000001-group"
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None
        await pool.execute("update agentesia_zapi set provedor = 'zapi' where id = 1")


async def test_lista_de_grupos_demorada_nao_derruba_a_tela(monkeypatch):
    """26/12: a Evolution leva mais de 20 s para listar os grupos; a busca segue por trás e a tela pergunta de novo."""
    import asyncio

    from app import grupo_alerta

    solta, buscas = asyncio.Event(), []

    class Lenta:
        async def grupos(self):
            buscas.append(1)
            await solta.wait()
            return [{"id": "1-group", "nome": "Alerta"}]

    async def cliente(_pool, _http=None):
        return Lenta()

    monkeypatch.setattr(grupo_alerta, "cliente", cliente)
    monkeypatch.setattr(grupo_alerta, "ESPERA_DOS_GRUPOS_S", 0.02)
    monkeypatch.setattr(grupo_alerta, "_busca_dos_grupos", None)
    monkeypatch.setattr(grupo_alerta, "_grupos_guardados", None)
    for _ in range(2):
        with pytest.raises(grupo_alerta.ListandoGrupos):
            await grupo_alerta._grupos_do_numero(None)
    solta.set()
    assert (await grupo_alerta._grupos_do_numero(None))[0]["nome"] == "Alerta"
    assert (await grupo_alerta._grupos_do_numero(None))[0]["nome"] == "Alerta"
    assert len(buscas) == 1                       # uma busca só no WhatsApp para todos os pedidos
