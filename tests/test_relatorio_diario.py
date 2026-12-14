"""Relatório diário no grupo de WhatsApp do cliente (Superadmin > Relatório diário, 13/12).

Z-API simulada: conectar (token no cofre, nunca devolvido), sincronizar os grupos, vincular um grupo ao escritório,
prévia com os números de ontem (contrato da equipe + IA, honorários pelo ticket, leads, conversas), envio de teste,
envio automático uma vez só por dia e "dia sem movimento" pulado.
Só roda com AGENTESIA_TESTE_PG_URL (banco local com a migração 024). A Helena é simulada.
"""

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.gestao import relatorio_diario as rd
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)
from tests.test_lixeira_solta_numero import _escritorio

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")

BRASILIA = timezone(timedelta(hours=-3))


class ZapiFalsa:
    def __init__(self) -> None:
        self.enviados: list[dict] = []
        self.pedidos: list[httpx.Request] = []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        caminho = pedido.url.path
        if caminho.endswith("/status"):
            return httpx.Response(200, json={"connected": True, "session": True})
        if caminho.endswith("/groups"):
            return httpx.Response(200, json=[{"phone": "120363000000000001-group", "name": "Duarte & Prado | LawChat", "isGroup": True}])
        if caminho.endswith("/send-text"):
            self.enviados.append(json.loads(pedido.content))
            return httpx.Response(200, json={"zaapId": "z1", "messageId": "m1", "id": "m1"})
        return httpx.Response(404, json={"error": "nao achou"})


def test_montar_texto_tira_linha_vazia_e_conquista():
    texto = rd.montar_texto("Oi {nome}\n🏆 Campanha: {campanha}\n{conquista}\nfim", {"nome": "Dr. Rafael", "campanha": "", "conquista": ""})
    assert texto == "Oi Dr. Rafael\nfim"
    assert rd.dinheiro(18600) == "R$ 18,6 mil" and rd.dinheiro(950) == "R$ 950" and rd.dinheiro(20000) == "R$ 20 mil"
    base = {"contratos": 0, "leads": 0, "atendidos": 0, "contratos_mes": 0, "melhor_dia_antes": 0}
    assert rd.conquista(base) == ""
    assert "Melhor dia do mês" in rd.conquista({**base, "contratos": 3, "contratos_mes": 5, "melhor_dia_antes": 1})
    assert "Primeiros contratos do mês" in rd.conquista({**base, "contratos": 1, "contratos_mes": 1})
    agora = datetime(2026, 12, 14, 8, 5, tzinfo=BRASILIA)
    assert rd.dia_do_resumo(agora, 8) == (datetime(2026, 12, 13).date(), "ontem")
    assert rd.dia_do_resumo(agora.replace(hour=19), 19) == (datetime(2026, 12, 14).date(), "hoje")


async def test_relatorio_diario_conecta_vincula_e_envia_uma_vez(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    await pool.execute("delete from agentesia_relatorio_envios")
    await pool.execute("delete from agentesia_relatorio_grupos")
    await pool.execute("delete from agentesia_zapi")
    zapi = ZapiFalsa()
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zapi))
    try:
        esc, _h, canal_info, _oficial = await _escritorio(cliente, pool, "Duarte & Prado " + uuid.uuid4().hex[:4], "token-bom-" + uuid.uuid4().hex[:8])

        # Só cliente com plano ativo aparece e recebe (dono, 13/12): sem plano, fora da lista.
        assert all(e["id"] != esc for e in (await cliente.get("/api/admin/relatorio-diario")).json()["escritorios"])
        plano = await pool.fetchval("select id from agentesia_planos order by criado_em limit 1")
        await pool.execute("insert into agentesia_carteiras (id_escritorio, id_plano) values ($1::uuid, $2) "
                           "on conflict (id_escritorio) do update set id_plano = excluded.id_plano", esc, plano)

        # Conectar: o token vai para o cofre e nunca volta na resposta.
        token = "TOKEN-" + uuid.uuid4().hex
        conectado = await cliente.put("/api/admin/relatorio-diario/zapi", json={"id_instancia": "3E82976INSTANCIA", "token": token})
        assert conectado.status_code == 200, conectado.text
        assert conectado.json()["situacao"] == "ok" and token not in conectado.text and conectado.json()["final_token"] == token[-4:]
        assert token in str(zapi.pedidos[-1].url)
        grupos = await cliente.post("/api/admin/relatorio-diario/zapi/sincronizar")
        assert grupos.status_code == 200, grupos.text
        [grupo] = grupos.json()["grupos"]
        assert grupo["id"] == "120363000000000001-group"

        # Ligar sem grupo: não.
        assert (await cliente.put(f"/api/admin/relatorio-diario/escritorios/{esc}", json={"ativo": True})).status_code == 400
        vinculo = await cliente.put(f"/api/admin/relatorio-diario/escritorios/{esc}", json={
            "id_grupo": grupo["id"], "nome_grupo": grupo["nome"], "ativo": True, "hora": 8, "tratamento": "Dr. Rafael"})
        assert vinculo.status_code == 200, vinculo.text

        # Ontem: um lead novo, atendido pela IA, que assinou (card em assinado). Ticket do produto: R$ 3.100.
        escritorio = await banco.escritorio(esc)
        canal = await banco.canal(canal_info["id"])
        lead = await banco.achar_ou_criar_lead(escritorio=escritorio, canal=canal, agente=None,
                                               telefone="55119" + str(uuid.uuid4().int)[:8], id_sessao="s-rel")
        ontem = datetime.now(BRASILIA).replace(hour=15, minute=0, second=0, microsecond=0) - timedelta(days=1)
        await pool.execute("update agentesia_leads set criado_em = $2 where id = $1::uuid", lead.id, ontem)
        await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, iniciado_em, concluido_em) "
                           "values ($1::uuid, $2::uuid, 'producao', 'respondido', $3, $3)", esc, lead.id, ontem)   # a IA atendeu: conta
        await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) "
                           "values ($1::uuid, $2::uuid, 'ia', 'texto', 'Oi!', $3)", esc, lead.id, ontem)
        await pool.execute("insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem, criado_em) "
                           "values ($1::uuid, $2::uuid, 'assinatura', 'assinado', 'equipe', $3)", esc, lead.id, ontem + timedelta(hours=1))

        previa = await cliente.get(f"/api/admin/relatorio-diario/escritorios/{esc}/previa")
        assert previa.status_code == 200, previa.text
        p = previa.json()
        assert p["periodo"] == "ontem" and p["numeros"]["leads"] == 1 and p["numeros"]["atendidos"] == 1
        assert p["numeros"]["contratos"] == 1, p
        assert "Dr. Rafael" in p["texto"] and "*1 contrato fechado* pela equipe + IA" in p["texto"] and "*1 lead novo* chegaram" in p["texto"]
        assert "{" not in p["texto"]

        # Teste manual: manda para o grupo vinculado.
        teste = await cliente.post(f"/api/admin/relatorio-diario/escritorios/{esc}/enviar")
        assert teste.status_code == 200, teste.text
        assert zapi.enviados[-1]["phone"] == grupo["id"] and "Dr. Rafael" in zapi.enviados[-1]["message"]

        # Automático: na hora (8h de hoje) manda uma vez; a próxima rodada não repete.
        antes = len(zapi.enviados)
        agora = datetime.now(BRASILIA).replace(hour=8, minute=1)
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=agora) == 1
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=agora + timedelta(minutes=1)) == 0
        assert len(zapi.enviados) == antes + 1
        # Antes da hora nada sai (outro escritório às 9h, ainda 8h).
        historico = (await cliente.get("/api/admin/relatorio-diario/envios")).json()
        meus = [h for h in historico if h["id_escritorio"] == esc]
        assert [h["situacao"] for h in meus][:2] == ["enviado", "enviado"] and {h["automatico"] for h in meus} == {True, False}

        # Dia sem movimento: pulado, nada vai para o grupo.
        depois = len(zapi.enviados)
        amanha = agora + timedelta(days=1)
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=amanha) == 0
        assert len(zapi.enviados) == depois
        assert await pool.fetchval("select situacao from agentesia_relatorio_envios where id_escritorio = $1::uuid and automatico "
                                   "order by criado_em desc limit 1", esc) == "pulado"

        # Desligado: não manda.
        await cliente.put(f"/api/admin/relatorio-diario/escritorios/{esc}", json={"id_grupo": grupo["id"], "ativo": False, "hora": 8})
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=agora + timedelta(days=2)) == 0

        tela = (await cliente.get("/api/admin/relatorio-diario")).json()
        assert token not in json.dumps(tela) and any(e["id"] == esc for e in tela["escritorios"])
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None


def banco_gestao(pool):
    from app.gestao.repositorio import RepositorioGestao
    return RepositorioGestao(pool)
