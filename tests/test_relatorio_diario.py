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


def _n(**k):
    base = {"contratos": 0, "honorarios": 0.0, "contratos_mes": 0, "honorarios_mes": 0.0, "melhor_dia_antes": 0, "leads": 0,
            "atendidos": 0, "campanha": None, "avancaram": 0, "no_contrato": 0, "em_jogo": 0, "em_jogo_valor": 0.0,
            "fora_do_horario": 0, "followups": 0, "voltaram": 0, "resposta_s": None}
    return {**base, **k}


def test_mensagem_muda_com_o_tipo_do_dia():
    from datetime import date
    sexta = date(2026, 12, 11)
    tipo, texto = rd.montar_mensagem(_n(contratos=2, honorarios=40000, leads=8, contratos_mes=5, honorarios_mes=100000,
                                        melhor_dia_antes=1), escritorio="Coelho", dia=sexta, periodo="ontem")
    assert tipo == "fechou" and "*2 contratos fechados* pela equipe + IA" in texto and "*R$ 40 mil* em honorários projetados" in texto
    assert "Melhor dia do mês" in texto and "Relatório diário · Coelho" in texto and "Sexta, 11/12 · ontem" in texto
    # Sem contrato, com avanço: fala dos leads que avançaram e do que está em negociação, nunca de "0 contratos".
    tipo, texto = rd.montar_mensagem(_n(avancaram=3, no_contrato=1, em_jogo=5, em_jogo_valor=100000, leads=6, atendidos=9),
                                     escritorio="Coelho", dia=sexta, periodo="ontem")
    assert tipo == "avancou" and "*3 leads avançaram*" in texto and "⏳ *5 leads aguardando assinatura* · *R$ 100 mil* em jogo" in texto
    assert "contrato fechado" not in texto and "0 " not in texto.replace("100 mil", "")
    # Só atendimento: leads, conversas, fora do horário e rapidez (resposta lenta não aparece).
    tipo, texto = rd.montar_mensagem(_n(leads=4, atendidos=7, fora_do_horario=2, resposta_s=38, voltaram=1),
                                     escritorio="Coelho", dia=sexta, periodo="ontem")
    assert tipo == "atendeu" and "*4 leads novos atendidos* pela equipe + IA" in texto and "*2* atendidos fora do horário" in texto
    assert "*38 segundos*" in texto and "*1 lead voltou*" in texto
    assert "segundos" not in rd.montar_mensagem(_n(leads=1, atendidos=1, resposta_s=900), escritorio="X", dia=sexta, periodo="ontem")[1]
    # Fim de semana: a IA de plantão no lugar do "fora do horário".
    assert "Fim de semana" in rd.montar_mensagem(_n(leads=2, atendidos=2, fora_do_horario=2), escritorio="X", dia=date(2026, 12, 12), periodo="ontem")[1]
    assert rd.montar_mensagem(_n(), escritorio="X", dia=sexta, periodo="ontem")[0] == "calmo"
    # A redação muda de um dia para o outro.
    abre = {rd.montar_mensagem(_n(contratos=1, contratos_mes=3), escritorio="X", dia=date(2026, 12, d), periodo="ontem")[1].splitlines()[3] for d in (8, 9, 10)}
    assert len(abre) == 3
    assert rd.dinheiro(18600) == "R$ 18,6 mil" and rd.dinheiro(950) == "R$ 950" and rd.dinheiro(20000) == "R$ 20 mil"
    agora = datetime(2026, 12, 14, 8, 5, tzinfo=BRASILIA)
    # Janela (dono, 14/12): do envio anterior até agora; a segunda traz o fim de semana (desde sexta na hora do envio).
    segunda = datetime(2026, 12, 14, 19, 1, tzinfo=BRASILIA)
    inicio, fim, dia, rotulo, e_segunda = rd.janela_do_resumo(segunda, 19)
    assert inicio == datetime(2026, 12, 11, 19, 0, tzinfo=BRASILIA) and fim == segunda and e_segunda and "fim de semana" in rotulo
    inicio, _, _, rotulo, e_segunda = rd.janela_do_resumo(segunda + timedelta(days=1), 19)
    assert inicio == datetime(2026, 12, 14, 19, 0, tzinfo=BRASILIA) and not e_segunda and rotulo == "desde segunda às 19h"
    texto = rd.montar_mensagem(_n(contratos=2, contratos_mes=5), escritorio="X", dia=segunda.date(), periodo=rotulo, fim_de_semana=True)[1]
    assert "Relatório do fim de semana + segunda · X" in texto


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
            "id_grupo": grupo["id"], "nome_grupo": grupo["nome"], "ativo": True, "hora": 19})
        assert vinculo.status_code == 200, vinculo.text

        # Ontem: um lead novo, atendido pela IA, que assinou (card em assinado). Ticket do produto: R$ 3.100.
        escritorio = await banco.escritorio(esc)
        canal = await banco.canal(canal_info["id"])
        lead = await banco.achar_ou_criar_lead(escritorio=escritorio, canal=canal, agente=None,
                                               telefone="55119" + str(uuid.uuid4().int)[:8], id_sessao="s-rel")
        # Lead de número COM agente (número sem IA fica fora dos números, 9f9a177).
        agente = await pool.fetchval(
            "insert into agentesia_agentes (id_escritorio, id_canal, nome, situacao, config) values ($1::uuid, $2::uuid, 'Elisa', 'ativo', '{}'::jsonb) returning id",
            esc, canal_info["id"])
        await pool.execute("update agentesia_leads set id_agente = $2 where id = $1::uuid", lead.id, agente)
        momento = datetime.now(BRASILIA) - timedelta(minutes=1)        # dentro da janela de agora e do próximo envio
        await pool.execute("update agentesia_leads set criado_em = $2 where id = $1::uuid", lead.id, momento)
        await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, iniciado_em, concluido_em) "
                           "values ($1::uuid, $2::uuid, 'producao', 'respondido', $3, $3)", esc, lead.id, momento)   # a IA atendeu: conta
        await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) "
                           "values ($1::uuid, $2::uuid, 'ia', 'texto', 'Oi!', $3)", esc, lead.id, momento)
        await pool.execute("insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem, criado_em) "
                           "values ($1::uuid, $2::uuid, 'assinatura', 'assinado', 'equipe', $3)", esc, lead.id, momento)

        previa = await cliente.get(f"/api/admin/relatorio-diario/escritorios/{esc}/previa")
        assert previa.status_code == 200, previa.text
        p = previa.json()
        assert "às 19h" in p["periodo"] and p["numeros"]["leads"] == 1 and p["numeros"]["atendidos"] == 1, p["numeros"]
        assert p["numeros"]["contratos"] == 1, p
        assert p["tipo"] == "fechou" and "*1 contrato fechado* pela equipe + IA" in p["texto"] and "*1 lead novo atendido* pela equipe + IA" in p["texto"]
        assert "{" not in p["texto"]

        # Teste manual: manda para o grupo vinculado.
        teste = await cliente.post(f"/api/admin/relatorio-diario/escritorios/{esc}/enviar")
        assert teste.status_code == 200, teste.text
        assert zapi.enviados[-1]["phone"] == grupo["id"] and "Relatório" in zapi.enviados[-1]["message"]

        def proximo_util(depois_de: datetime) -> datetime:
            """O próximo dia útil às 19:01 depois de `depois_de` (o teste não depende do dia em que roda)."""
            d = depois_de.replace(hour=19, minute=1, second=0, microsecond=0)
            while d <= depois_de or d.weekday() >= 5:
                d = (d + timedelta(days=1)).replace(hour=19, minute=1)
            return d

        # Automático: na hora (19h do dia útil) manda uma vez; a próxima rodada não repete.
        antes = len(zapi.enviados)
        agora = proximo_util(datetime.now(BRASILIA))
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=agora) == 1
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=agora + timedelta(minutes=1)) == 0
        assert len(zapi.enviados) == antes + 1
        historico = (await cliente.get("/api/admin/relatorio-diario/envios")).json()
        meus = [h for h in historico if h["id_escritorio"] == esc]
        assert [h["situacao"] for h in meus][:2] == ["enviado", "enviado"] and {h["automatico"] for h in meus} == {True, False}

        # Sábado e domingo: não sai relatório nenhum.
        sabado = agora + timedelta(days=(5 - agora.weekday()) % 7 or 7)
        linhas = await pool.fetchval("select count(*) from agentesia_relatorio_envios where id_escritorio = $1::uuid", esc)
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=sabado) == 0
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=sabado + timedelta(days=1)) == 0
        assert await pool.fetchval("select count(*) from agentesia_relatorio_envios where id_escritorio = $1::uuid", esc) == linhas

        # Dia útil seguinte sem movimento desde o envio anterior: pulado, nada vai para o grupo.
        depois = len(zapi.enviados)
        seguinte = proximo_util(agora)
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=seguinte) == 0
        assert len(zapi.enviados) == depois
        assert await pool.fetchval("select situacao from agentesia_relatorio_envios where id_escritorio = $1::uuid and automatico "
                                   "order by criado_em desc limit 1", esc) == "pulado"

        # Desligado: não manda.
        await cliente.put(f"/api/admin/relatorio-diario/escritorios/{esc}", json={"id_grupo": grupo["id"], "ativo": False, "hora": 19})
        assert await rd.enviar_devidos(pool, banco_gestao(pool), agora=proximo_util(seguinte)) == 0

        tela = (await cliente.get("/api/admin/relatorio-diario")).json()
        assert token not in json.dumps(tela) and any(e["id"] == esc for e in tela["escritorios"])
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None


def banco_gestao(pool):
    from app.gestao.repositorio import RepositorioGestao
    return RepositorioGestao(pool)
