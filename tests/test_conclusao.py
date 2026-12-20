"""Concluir o lead parado (dono, 17/12, app/conclusao.py).

- 24 h sem resposta (ou nunca respondeu): nota "Lead concluído por falta de interação" + concluir na Helena;
- desqualificado: conclui 15 min depois da última mensagem da IA;
- follow-up de lead concluído: conclui de novo 10 min depois, sem nova nota;
- lead com a equipe, equipe falando por último ou conversa recente: não conclui;
- concluído sai do Ao vivo e aparece na aba Follow-up; quando o lead fala, deixa de estar concluído.
"""

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import conclusao

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
COM_BANCO = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


def test_sql_do_concluido_usa_o_evento_depois_da_fala_do_lead():
    sql = conclusao.concluido_sql("l")
    assert "lead_concluido" in sql and "ultima_mensagem_lead_em" in sql


def test_desligar_pela_variavel(monkeypatch):
    monkeypatch.setenv("AGENTESIA_CONCLUIR_LEADS", "0")
    assert not conclusao.ligado()
    monkeypatch.setenv("AGENTESIA_CONCLUIR_LEADS", "1")
    assert conclusao.ligado()


@pytest.fixture
async def base():
    from app.acoes import Executor
    from app.banco.postgres import RepositorioPostgres
    from app.canal.helena_conta import HelenaConta

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    # Só os leads deste teste: os de outros testes ficam fora (o escritório deles é desligado da conclusão).
    await pool.execute("update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || '{\"concluir_sem_interacao\": false}'::jsonb")
    pedidos: list[tuple[str, str, dict]] = []

    def helena(pedido: httpx.Request) -> httpx.Response:
        pedidos.append((pedido.method, pedido.url.path, json.loads(pedido.content or b"{}")))
        if pedido.method == "GET" and "/chat/v1/message/" in pedido.url.path:
            return httpx.Response(200, json={"id": "m", "sessionId": None})
        return httpx.Response(200, json={"id": "ok"})

    executor = Executor(pool, "https://api.helena.run", helena_por_token=lambda token, url: HelenaConta(
        token, url, httpx.AsyncClient(transport=httpx.MockTransport(helena))))

    async def montar(*, etapa: str = "sdr", ultima: tuple[str, int] = ("ia", 25 * 60), estado: str = "ativo",
                     motivo: str | None = None, followup: bool = False):
        segredo = await pool.fetchval("select vault.create_secret('token-conc', 'teste')")
        esc = await pool.fetchval("insert into agentesia_escritorios (nome, situacao) values ('Conclusão', 'ativo') returning id")
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao) values ($1, 'helena', $2, 'ok')", esc, segredo)
        canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado, id_canal_helena) values ($1, $2, $3) returning id",
                                    esc, "5511" + str(uuid.uuid4().int)[:9], "ch-" + uuid.uuid4().hex[:6])
        agente = await pool.fetchval(
            """insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config, situacao, modo)
               values ($1, $2, 'Ana', 'auxilio_acidente', '{}'::jsonb, 'ativo', 'producao') returning id""", esc, canal)
        id_etapa = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo, principal) values ($1, $2, 0, 'conversa', true) returning id",
                                       agente, etapa)
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, 'Maria', $2) returning id",
                                      esc, "55119" + str(uuid.uuid4().int)[:8])
        agora = datetime.now(timezone.utc)
        fala_lead = agora - timedelta(minutes=ultima[1] + 5)
        sessao = "sessao-" + uuid.uuid4().hex[:6]
        lead = await pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena, estado,
                                            ultima_mensagem_lead_em, ultima_resposta_ia_em, motivo_estado)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) returning id""",
            esc, contato, canal, agente, id_etapa, sessao, estado, fala_lead, agora - timedelta(minutes=ultima[1]), motivo)
        if followup:
            await pool.execute("""insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
                                  values ($1, $2, $3, 3, now(), now() + interval '2 days')""", esc, lead, agente)
        await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) values ($1, $2, 'lead', 'texto', 'oi', $3)",
                           esc, lead, fala_lead)
        await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) values ($1, $2, $3, 'texto', 'Tudo bem?', $4)",
                           esc, lead, ultima[0], agora - timedelta(minutes=ultima[1]))
        # A IA já respondeu em produção (o Ao vivo e a aba Follow-up só mostram lead atendido pela IA).
        await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao) values ($1, $2, 'producao', 'respondido')",
                           esc, lead)
        return {"esc": esc, "lead": lead, "sessao": sessao, "agente": agente}

    async def acoes(d):
        linhas = await pool.fetch("select dados from agentesia_acoes where id_lead = $1 and tipo = 'concluir_atendimento' order by criado_em", d["lead"])
        return [r["dados"] if isinstance(r["dados"], dict) else json.loads(r["dados"]) for r in linhas]

    async def concluido(d) -> bool:
        return await pool.fetchval(f"select {conclusao.concluido_sql('l')} from agentesia_leads l where l.id = $1", d["lead"])

    try:
        yield pool, montar, executor, pedidos, acoes, concluido
    finally:
        await pool.execute("update agentesia_escritorios set config = config - 'concluir_sem_interacao'")
        # Os leads deste teste não podem sobrar "esperando a IA" para a vigia de outros testes.
        await pool.execute("update agentesia_escritorios set ia_desligada = true where nome = 'Conclusão'")
        await repo.fechar()


@COM_BANCO
async def test_24h_sem_resposta_conclui_com_nota_e_reabre_quando_o_lead_fala(base):
    from app.gestao import rotas_ao_vivo

    pool, montar, executor, pedidos, acoes, concluido = base
    d = await montar(followup=True)
    recente = await montar(ultima=("ia", 60))                       # só 1 h: não conclui
    assert await conclusao.enfileirar(pool) == 1
    assert await acoes(recente) == []
    [dados] = await acoes(d)
    assert dados["motivo"] == "sem_interacao" and dados["nota"] == conclusao.NOTA_SEM_INTERACAO
    assert "falta de interação" in dados["nota"]
    await executor.rodar_uma_vez()
    caminhos = [(m, p) for m, p, _ in pedidos]
    assert ("POST", f"/chat/v1/session/{d['sessao']}/note") in caminhos
    assert ("PUT", f"/chat/v1/session/{d['sessao']}/complete") in caminhos
    corpo = next(c for m, p, c in pedidos if p.endswith("/complete"))
    assert corpo["reactivateOnNewMessage"] is True
    assert await concluido(d) and not await concluido(recente)
    assert await conclusao.enfileirar(pool) == 0                      # uma vez por mensagem

    vivo = await rotas_ao_vivo._listar(pool, 24 * 7, str(d["esc"]))
    assert all(x["id"] != str(d["lead"]) for x in vivo["leads"])     # concluído sai do Ao vivo
    fu = await rotas_ao_vivo._followup(pool, str(d["esc"]))
    [item] = fu["leads"]
    assert item["concluido"] and item["motivo_conclusao"] == "sem_interacao"

    # O lead respondeu: deixa de estar concluído (a Helena reabre o atendimento sozinha).
    await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() where id = $1", d["lead"])
    assert not await concluido(d)


@COM_BANCO
async def test_followup_de_lead_concluido_conclui_de_novo_sem_nota(base):
    pool, montar, executor, pedidos, acoes, concluido = base
    d = await montar()
    await conclusao.enfileirar(pool)
    await executor.rodar_uma_vez()
    await pool.execute("update agentesia_eventos set criado_em = now() - interval '1 hour' where id_lead = $1 and tipo = 'lead_concluido'", d["lead"])
    # O follow-up saiu 12 min atrás (e pode ter reaberto o atendimento): conclui de novo, sem nota.
    await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) values ($1, $2, 'ia', 'texto', 'Toque 2', now() - interval '12 minutes')",
                       d["esc"], d["lead"])
    assert await conclusao.enfileirar(pool) == 1
    ultima = (await acoes(d))[-1]
    assert ultima["motivo"] == "followup" and ultima["nota"] is None
    antes = len(pedidos)
    await executor.rodar_uma_vez()
    novos = [(m, p) for m, p, _ in pedidos[antes:]]
    assert ("PUT", f"/chat/v1/session/{d['sessao']}/complete") in novos
    assert not any(p.endswith("/note") for _, p in novos)


@COM_BANCO
async def test_desqualificado_conclui_em_15_min(base):
    pool, montar, _executor, _pedidos, acoes, _concluido = base
    d = await montar(etapa="desqualificado", ultima=("ia", 20))
    cedo = await montar(etapa="desqualificado", ultima=("ia", 5))
    await conclusao.enfileirar(pool)
    [dados] = await acoes(d)
    assert dados["motivo"] == "desqualificado" and dados["nota"] == conclusao.NOTA_DESQUALIFICADO
    assert await acoes(cedo) == []


@COM_BANCO
async def test_desqualificado_que_a_ia_ja_encerrou_tambem_conclui(base):
    """19/12: 589 ficaram abertos; a despedida deixa o lead encerrado (desqualificado:fim) e a regra só via o ativo."""
    pool, montar, executor, pedidos, acoes, concluido = base
    fim = {"etapa": "desqualificado", "estado": "encerrado", "motivo": "desqualificado:fim"}
    d = await montar(**fim, ultima=("ia", 20))
    cedo = await montar(**fim, ultima=("ia", 5))
    lead_falou = await montar(**fim, ultima=("lead", 60))
    equipe = await montar(**fim, ultima=("humano", 60))
    parou = await montar(estado="encerrado", motivo="pediu_para_parar")
    assert await conclusao.enfileirar(pool) == 1
    assert [await acoes(x) for x in (cedo, lead_falou, equipe, parou)] == [[], [], [], []]
    assert (await acoes(d))[0]["nota"] == conclusao.NOTA_DESQUALIFICADO
    await executor.rodar_uma_vez()
    assert await concluido(d)
    assert any(p == f"/chat/v1/session/{d['sessao']}/complete" for _, p, _ in pedidos)
    assert await conclusao.enfileirar(pool) == 0


@COM_BANCO
async def test_nota_so_promete_followup_quando_ha_toque_agendado(base):
    pool, montar, _executor, _pedidos, acoes, _concluido = base
    d = await montar()
    await conclusao.enfileirar(pool)
    assert (await acoes(d))[0]["nota"] == conclusao.NOTA_SEM_FOLLOWUP


@COM_BANCO
async def test_nao_conclui_lead_com_a_equipe(base):
    pool, montar, executor, _pedidos, acoes, concluido = base
    equipe_falou = await montar(ultima=("humano", 25 * 60))
    pausado = await montar(estado="pausado")
    await conclusao.enfileirar(pool)
    assert await acoes(equipe_falou) == [] and await acoes(pausado) == []
    # Entrou na fila e o lead falou antes de executar: não conclui.
    d = await montar()
    await conclusao.enfileirar(pool)
    await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) values ($1, $2, 'lead', 'texto', 'oi de novo', now())",
                       d["esc"], d["lead"])
    await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() where id = $1", d["lead"])
    await executor.rodar_uma_vez()
    assert not await concluido(d)
