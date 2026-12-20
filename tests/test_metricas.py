"""Números da tela Início (/api/inicio/metricas) contra um Postgres local.

Só roda com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py). A Helena é simulada como em test_gestao.
"""

import os
import tempfile
import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.banco.postgres import RepositorioPostgres
from app.canal import helena_conta
from app.config import Configuracao
from app.gestao import seguranca
from app.gestao.metricas import api as api_metricas
from app.gestao.produtos import api as api_produtos
from app.gestao.metricas import uf_do_telefone, variacao
from app.gestao.repositorio import RepositorioGestao
from app.gestao.rotas import api
from tests.test_gestao import HelenaSimulada, _entrar

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")


def test_uf_pelo_ddd():
    assert uf_do_telefone("5511912345678") == "sp"
    assert uf_do_telefone("5531988887777") == "mg"
    assert uf_do_telefone("71988887777") == "ba"
    assert uf_do_telefone("+55 (61) 3333-4444") == "df"
    assert uf_do_telefone("5520912345678") is None          # DDD que não existe
    assert uf_do_telefone(None) is None and uf_do_telefone("123") is None


def test_variacao():
    assert variacao(12, 10) == 20 and variacao(5, 10) == -50
    assert variacao(3, 0) is None


@pytest.fixture
async def ambiente(monkeypatch):
    if not URL:
        pytest.skip("sem AGENTESIA_TESTE_PG_URL")
    simulada = HelenaSimulada()
    original = helena_conta.HelenaConta.__init__

    def init_com_simulacao(self, token, url_base="https://api.helena.run", http=None):
        original(self, token, url_base, httpx.AsyncClient(transport=httpx.MockTransport(simulada)))

    monkeypatch.setattr(helena_conta.HelenaConta, "__init__", init_com_simulacao)
    monkeypatch.setenv("AGENTESIA_URL_PUBLICA", "https://ia.exemplo.com")
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "segredo-do-webhook")
    monkeypatch.setenv("AGENTESIA_PASTA_MIDIA", tempfile.mkdtemp(prefix="midia-teste-"))

    banco = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    app = FastAPI()
    app.include_router(api)
    app.include_router(api_metricas)
    app.include_router(api_produtos)
    app.state.gestao = RepositorioGestao(banco._pool)
    app.state.assinador = seguranca.Assinador("segredo-de-teste")
    app.state.cfg = Configuracao(banco_url=URL, helena_url="https://api.helena.run", modelo_padrao="falso", modelo_falso=True,
                                  espera_minima_s=0, espera_maxima_s=0, espera_padrao_s=0, segundos_por_letra=0, max_reprocessos=2)
    app.state.http_ativacao = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda pedido: httpx.Response(200, json={"ok": True, "feito": "teste"})))

    email_admin = f"admin-{uuid.uuid4().hex[:6]}@lawchat.com"
    await banco._pool.execute(
        "insert into agentesia_usuarios (email, nome, senha_hash, papel) values ($1, 'Equipe', $2, 'admin_lawchat')",
        email_admin, seguranca.gerar_hash("senha-admin-123"))
    cliente = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://painel")
    try:
        yield cliente, email_admin, banco
    finally:
        await cliente.aclose()
        await banco.fechar()


async def test_metricas_do_inicio(ambiente):
    cliente, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Métricas Ltda", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": escritorio["id"]}

    # Sem escritório escolhido a rota pede um; escritório vazio responde com zeros.
    assert (await cliente.get("/api/inicio/metricas")).status_code == 400
    vazio = (await cliente.get("/api/inicio/metricas?dias=7", headers=h)).json()
    assert vazio["dias"] == 7 and len(vazio["serie"]) == 7
    assert vazio["conversas_hoje"] == 0 and vazio["mensagens"] == 0 and vazio["tokens"] == 0
    assert vazio["agentes_total"] == 0 and vazio["atividades"] == [] and vazio["uf"] == {"leads": {}, "contratos": {}}
    assert vazio["consumo"]["gasto_usd"] == 0 and vazio["consumo"]["limite_usd"] is None

    canal = next(c for c in (await cliente.get("/api/integracoes", headers=h)).json()["canais"] if c["tipo"] != "oficial")
    agente = (await cliente.post("/api/agentes", headers=h, json={"nome": "Júlia", "id_canal": canal["id"]})).json()
    await pool.execute("update agentesia_agentes set situacao = 'ativo' where id = $1::uuid", agente["id"])

    async def lead(telefone, *, estado="ativo", dias_atras=0, assinado=False, nome="Contato", atendido=True):
        contato = await pool.fetchval(
            "insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1::uuid, $2, $3) returning id",
            escritorio["id"], nome, telefone)
        id_lead = await pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, estado, criado_em)
               values ($1::uuid, $2, $3::uuid, $4::uuid, $5, now() - make_interval(days => $6)) returning id""",
            escritorio["id"], contato, canal["id"], agente["id"], estado, dias_atras)
        if assinado:
            await pool.execute(
                "insert into agentesia_contratos (id_escritorio, id_lead, versao, situacao, dados, dados_hash, assinado_em) values ($1::uuid, $2, 1, 'assinado', '{}', 'h', now())",
                escritorio["id"], id_lead)
        if atendido:                                      # só conta o lead que a IA respondeu em produção
            await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao) values ($1::uuid, $2, 'producao', 'respondido')",
                               escritorio["id"], id_lead)
        return id_lead

    sp = await lead("5511" + str(uuid.uuid4().int)[:9], nome="Ana")
    await lead("5531" + str(uuid.uuid4().int)[:9], assinado=True, nome="Bruno")
    await lead("5531" + str(uuid.uuid4().int)[:9], estado="pausado", nome="Carla")
    await lead("5571" + str(uuid.uuid4().int)[:9], estado="encerrado", dias_atras=3, nome="Davi")
    await lead("5521" + str(uuid.uuid4().int)[:9], dias_atras=40, nome="Eva")      # fora do período
    await lead("5531" + str(uuid.uuid4().int)[:9], atendido=False, assinado=True, nome="Gil")  # IA não atendeu: não conta
    await lead("553140035627", nome="Suporte LawChat")                           # número de suporte: não conta

    # Mensagens: o lead fala, a IA responde 30 s depois.
    await pool.execute(
        """insert into agentesia_mensagens (id_escritorio, id_lead, autor, texto, enviada_em) values
             ($1::uuid, $2, 'lead', 'oi', now() - interval '60 seconds'),
             ($1::uuid, $2, 'ia', 'olá', now() - interval '30 seconds')""", escritorio["id"], sp)
    await pool.execute(
        "insert into agentesia_chamadas_ia (id_escritorio, papel, modelo, tokens_entrada, tokens_saida, custo_usd, sucesso) values ($1::uuid, 'etapa', 'gpt-4.1', 1000, 200, 0.5, true)",
        escritorio["id"])
    # Follow-up: um pendente e um enviado que o lead respondeu depois.
    await pool.execute(
        """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, enviado_em) values
             ($1::uuid, $2, $3::uuid, 0, now(), now() + interval '1 day', 'pendente', null)""", escritorio["id"], sp, agente["id"])
    outro = await lead("5511" + str(uuid.uuid4().int)[:9], estado="ativo", dias_atras=2, nome="Fábio")
    await pool.execute(
        """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, enviado_em) values
             ($1::uuid, $2, $3::uuid, 0, now() - interval '2 hours', now() - interval '2 hours', 'enviado', now() - interval '2 hours')""",
        escritorio["id"], outro, agente["id"])
    await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, texto, enviada_em) values ($1::uuid, $2, 'lead', 'voltei', now())",
                       escritorio["id"], outro)
    await pool.execute(
        "update agentesia_escritorios set config = jsonb_set(coalesce(config, '{}'::jsonb), '{limite_consumo}', '{\"mensal_usd\": 10}'::jsonb) where id = $1::uuid",
        escritorio["id"])

    m = (await cliente.get("/api/inicio/metricas?dias=30", headers=h)).json()
    assert len(m["serie"]) == 30 and m["serie"][-1]["conv"] == 3 and sum(d["conv"] for d in m["serie"]) == 5
    assert m["conversas_hoje"] == 3 and m["conversas_periodo"] == 5
    assert m["mensagens"] == 3 and m["tokens"] == 1200 and sum(d["tokens"] for d in m["serie"]) == 1200
    assert m["agentes_ativos"] == 1 and m["agentes_total"] == 1
    assert m["ranking_agentes"][0]["nome"] == "Júlia" and m["ranking_agentes"][0]["conversas"] == 5
    assert m["ranking_agentes"][0]["assinados"] == 1
    # Placas de mérito e honorários projetados (10/12): total de contratos e contratos × ticket médio do produto.
    assert m["contratos_total"] >= 1 and m["honorarios"]["total"] == 0
    assert m["atendidos"]["total"] >= 0 and len(m["atendidos"]["serie"]) == 30 and sum(d["n"] for d in m["atendidos"]["serie"]) >= m["atendidos"]["total"]
    biblioteca = await pool.fetchval(
        "insert into agentesia_biblioteca_produtos (nome, slug, status, config_modelo) values ('Auxílio', $1, 'publicado', '{\"ticket_medio\": 2000}'::jsonb) returning id",
        "aux-" + uuid.uuid4().hex[:6])
    await pool.execute(
        "insert into agentesia_produtos_ativados (id_escritorio, id_agente, id_produto_biblioteca, nome, status) values ($1::uuid, $2::uuid, $3, 'Auxílio', 'ativo')",
        escritorio["id"], agente["id"], biblioteca)
    # O ticket médio é da equipe LawChat (produto da biblioteca); o cliente não tem rota para mudar.
    assert (await cliente.put(f"/api/produtos-ativados/{biblioteca}/ticket-medio", json={"valor": 1}, headers=h)).status_code in (404, 405)
    hon = (await cliente.get("/api/inicio/metricas?dias=31", headers=h)).json()["honorarios"]
    assert hon["total"] >= 2000 and hon["total"] % 2000 == 0 and hon["periodo"] == hon["total"] and hon["produtos_com_ticket"] == 1
    # 11/12 (dono): o escritório ajusta o ticket do produto dele (lápis); vazio volta ao da LawChat; produto de outra conta, 404
    contratos = hon["total"] / 2000
    assert hon["produtos"][0]["ticket_padrao"] == 2000 and hon["produtos"][0]["ticket_escritorio"] is None
    assert (await cliente.put("/api/inicio/ticket-medio", json={"id_produto": str(biblioteca), "valor_brl": 3000}, headers=h)).status_code == 200
    hon = (await cliente.get("/api/inicio/metricas?dias=31", headers=h)).json()["honorarios"]
    assert hon["total"] == contratos * 3000 and hon["produtos"][0]["ticket_escritorio"] == 3000
    assert (await cliente.put("/api/inicio/ticket-medio", json={"id_produto": str(biblioteca), "valor_brl": None}, headers=h)).status_code == 200
    assert (await cliente.get("/api/inicio/metricas?dias=31", headers=h)).json()["honorarios"]["total"] == contratos * 2000
    assert (await cliente.put("/api/inicio/ticket-medio", json={"id_produto": str(uuid.uuid4()), "valor_brl": 5}, headers=h)).status_code == 404
    assert {e["estado"]: e["total"] for e in m["estados"]} == {"ativo": 3, "pausado": 1, "encerrado": 1}
    assert m["resposta_media_s"] == 30
    assert m["uf"]["leads"] == {"sp": 2, "mg": 2, "ba": 1} and m["uf"]["contratos"] == {"mg": 1}
    assert m["followup"]["pendentes"] == 1 and m["followup"]["enviados"] == 1 and m["followup"]["taxa_resposta"] == 100
    tipos = {a["nome"]: a["tipo"] for a in m["atividades"]}
    assert tipos["Bruno"] == "contrato_assinado" and tipos["Carla"] == "pausada" and tipos["Davi"] == "encerrada"
    assert tipos["Ana"] == "nova" and tipos["Fábio"] == "em_andamento"
    assert m["consumo"]["gasto_usd"] == 0.5 and m["consumo"]["limite_usd"] == 10 and m["consumo"]["percentual"] == 5.0
    assert not m["consumo"]["bloqueado"]

    # 20/12: o ranking leva só 5 agentes, do que tem mais conversas (antes ordenava pelo NOME do produto, e o agente sem
    # produto passava na frente); os contratos do período somam todos os agentes.
    for i in range(5):
        await pool.execute("insert into agentesia_agentes (id_escritorio, nome, produto) values ($1::uuid, $2, 'catalogo')",
                           escritorio["id"], f"Parado {i}")
    r = (await cliente.get("/api/inicio/metricas?dias=30", headers=h)).json()
    assert len(r["ranking_agentes"]) == 5 and r["ranking_agentes"][0]["nome"] == "Júlia"
    assert r["contratos_periodo"] == 1

    # Atendente vê os números do escritório, mas não o consumo em dólar.
    atendente = (await cliente.get("/api/inicio/metricas", headers={**h, "x-visao": "atendente"})).json()
    assert atendente["consumo"] is None and atendente["conversas_hoje"] == 3
    # 20/12: o gestor também não recebe o custo real (docs/COBRANCA_TOKENS.md); os honorários continuam dele.
    resposta = await cliente.get("/api/inicio/metricas", headers={**h, "x-visao": "gestor"})
    gestor = resposta.json()
    assert gestor["consumo"] is None and gestor["custo_periodo_usd"] is None and "gasto_usd" not in resposta.text
    assert all(d["custo_usd"] is None for d in gestor["serie"]) and gestor["honorarios"]["total"] >= 2000


def test_tempo_poupado_soma_tarefas_vezes_minutos():
    """19/12 (dono): o tempo que a IA poupou é a soma das tarefas × os minutos de referência de cada uma."""
    from app.gestao.metricas import tempo_poupado
    r = tempo_poupado([{"codigo": "resposta", "agora": 100, "antes": 50}, {"codigo": "followup", "agora": 30, "antes": 0},
                       {"codigo": "contrato", "agora": 2, "antes": 0}, {"codigo": "resumo", "agora": 4, "antes": 0},
                       {"codigo": "card", "agora": 10, "antes": 0}])
    assert r["minutos"] == 200 + 60 + 30 + 20 + 5 and r["tarefas"] == 146 and r["variacao"] == 215
    assert [i["minutos"] for i in r["itens"]] == [200, 60, 30, 20, 5]
    vazio = tempo_poupado([])
    assert vazio["minutos"] == 0 and vazio["tarefas"] == 0 and vazio["variacao"] is None


async def test_inicio_mostra_o_tempo_poupado(ambiente):
    from tests.test_execucoes import _semear as semear_turnos
    cliente, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await semear_turnos(cliente, pool, f"Tempo {uuid.uuid4().hex[:5]}", "Rita Tempo", "5531977770055")
    for i, (tipo, situacao) in enumerate((("gerar_contrato", "feita"), ("gerar_contrato", "pendente"), ("mover_card", "feita"), ("nota", "feita"))):
        await pool.execute("""insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, situacao)
                              values ($1::uuid, $2::uuid, $3, $4, '{}'::jsonb, $5)""",
                           a["escritorio"], a["lead"], tipo, f"tempo-{uuid.uuid4().hex}-{i}", situacao)
    t = (await cliente.get("/api/inicio/metricas?dias=30", headers={"x-escritorio": a["escritorio"]})).json()["tempo_poupado"]
    qtd = {i["codigo"]: i["quantidade"] for i in t["itens"]}
    # 1 turno respondido; só o contrato feito conta; nota não é tarefa que a equipe faria
    assert qtd == {"resposta": 1, "followup": 0, "contrato": 1, "resumo": 0, "card": 1}
    assert t["tarefas"] == 3 and t["minutos"] == round(2 + 15 + 0.5)
