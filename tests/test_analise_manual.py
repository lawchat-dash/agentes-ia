"""Etapa "Análise Manual" do CRM (dono, 27/12): o card entra quando a IA passa o lead para a equipe e sai quando ela volta.

A Helena é falsa: nada sai da máquina. Só roda com AGENTESIA_TESTE_PG_URL (node db/testes/servidor_local.mjs)."""

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import analise_manual, ia_controle, troca_etapa, vigia
from app.acoes import Executor
from app.banco import postgres
from app.gestao import reconciliar_crm, sincronizar_conta
from app.gestao.metricas import _sql_tarefas
from app.gestao.rotas_relatorios import _lead_sql
from tests.test_capacidade_e_lacunas import _cenario

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
PG = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


class HelenaFalsa:
    movimentos: list = []

    def __init__(self, *_a, **_k):
        pass

    async def mover_card(self, card, etapa):
        HelenaFalsa.movimentos.append((card, etapa))

    async def etiquetar(self, *_a, **_k):
        return None

    async def nota(self, *_a, **_k):
        return None

    async def criar_card(self, **_k):
        raise AssertionError("a etapa Análise Manual nunca cria card")

    async def card_do_contato(self, *_a):
        raise AssertionError("não procura card: usa só o que já está ligado ao lead")


@pytest.fixture
async def pool():
    repo = await postgres.RepositorioPostgres.conectar(URL, max_conexoes=1)
    HelenaFalsa.movimentos = []
    await repo._pool.execute("update agentesia_acoes set situacao = 'feita' where situacao in ('pendente', 'executando')")
    yield repo._pool
    await repo.fechar()


async def _lead(pool, *, coluna="sdr", com_etapa=True, com_card=True):
    c = await _cenario(pool, followup_ativo=False)
    s = uuid.uuid4().hex[:6]
    c.col = {t: f"{t}-{s}" for t in ("sdr", "com", "ana", "ctr", "ass", "ok", "dq")}
    c.card, c.painel = f"card-{s}", f"painel-{s}"
    tipos = {"SDR": "sdr", "COMERCIAL": "com", "CONTRATO": "ctr", "AGUARDANDO_ASSINATURA": "ass", "CONTRATO_ASSINADO": "ok",
             "DESQUALIFICADO": "dq", **({"ANALISE_MANUAL": "ana"} if com_etapa else {})}
    c.crm = {"id_painel": c.painel, "etapas_por_tipo": {t: c.col[k] for t, k in tipos.items()}}
    await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, situacao, config) values ($1, 'crm', 'ok', $2::jsonb)",
                       c.esc, json.dumps(c.crm))
    c.closer = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, 'closer', 1) returning id", c.agente)
    await pool.execute("update agentesia_contatos set id_contato_helena = $2 where id = (select id_contato from agentesia_leads where id = $1)",
                       c.lead, "ct-" + s)
    if com_card:
        await pool.execute("""insert into agentesia_crm_cards (id_escritorio, id_lead, id_card_helena, id_painel_helena, id_etapa_helena, situacao)
                              values ($1, $2, $3, $4, $5, 'ok')""", c.esc, c.lead, c.card, c.painel, c.col[coluna])
        await _espelhar(pool, c, coluna, datetime.now(timezone.utc) - timedelta(days=3))
    return c


async def _espelhar(pool, c, coluna, quando):
    """O que a varredura do CRM (15 em 15 min) grava ao ver o card nesta coluna."""
    nome = {"ana": "Análise Manual"}.get(coluna, coluna)
    await reconciliar_crm._gravar(
        pool, str(c.esc), c.card, c.painel, c.col[coluna], nome,
        reconciliar_crm.fase_do_card(c.col[coluna], nome, c.crm["etapas_por_tipo"]), None, "Lead", None, False,
        quando, quando, "Painel", None, None, None, None, [], [], None)


async def _pausar(pool, c, motivo="sinal:analise_humana"):
    """O que o turno grava ao passar o lead para a equipe: estado, etiqueta 🙋 e, por fim, o card."""
    await pool.execute("update agentesia_leads set estado = 'pausado', motivo_estado = $2, pausado_ate = null where id = $1", c.lead, motivo)
    await pool.execute("""insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                          values ($1, $2, 'etiquetar', $3, '{"adicionar": ["🙋 Análise Humana"], "remover": []}')""",
                       c.esc, c.lead, f"{c.lead}:ia:pausa:{uuid.uuid4()}:etiqueta")
    return await analise_manual.por(pool, str(c.lead))


async def _rodar(pool):
    executor = Executor(pool, "http://falsa", helena_por_token=HelenaFalsa)
    while await executor.rodar_uma_vez():
        pass


async def _religar(pool, c):
    return await ia_controle.mudar_ia(pool, str(c.esc), ligar=True, origem="painel", id_lead=str(c.lead))


async def _coluna(pool, c):
    return await pool.fetchval("select id_etapa_helena from agentesia_crm_cards where id_lead = $1", c.lead)


async def _evento_da_helena(pool, c, coluna):
    return await troca_etapa.receber_evento_de_card(pool, str(c.esc), {
        "eventType": "PANEL_CARD_STEP_CHANGE", "date": uuid.uuid4().hex,
        "content": {"id": c.card, "stepId": c.col[coluna], "panelId": c.painel}})


async def _movido_pela_equipe(pool, c):
    return await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'card_movido_pela_equipe'", c.lead)


@PG
async def test_entra_ao_pausar_e_volta_ao_religar(pool):
    c = await _lead(pool, coluna="com")
    assert await _pausar(pool, c) == 1
    await _rodar(pool)
    assert HelenaFalsa.movimentos == [(c.card, c.col["ana"])] and await _coluna(pool, c) == c.col["ana"]
    await _evento_da_helena(pool, c, "ana")                        # o aviso do nosso próprio movimento
    assert await analise_manual.conciliar(pool) == 0              # nada a acertar, e não repete

    await _religar(pool, c)
    await _rodar(pool)
    assert HelenaFalsa.movimentos[-1] == (c.card, c.col["com"]) and len(HelenaFalsa.movimentos) == 2
    await _evento_da_helena(pool, c, "com")
    assert await _movido_pela_equipe(pool, c) == 0
    assert await analise_manual.conciliar(pool) == 0

    assert await _pausar(pool, c, "pediu_humano") == 1             # nova pausa: entra de novo
    await _rodar(pool)
    assert HelenaFalsa.movimentos[-1] == (c.card, c.col["ana"])


@PG
async def test_etapa_que_mudou_durante_a_analise_decide_a_volta(pool):
    c = await _lead(pool)
    await _pausar(pool, c)
    await _rodar(pool)
    await pool.execute("update agentesia_leads set id_etapa = $2 where id = $1", c.lead, c.closer)
    await _religar(pool, c)
    await _rodar(pool)
    assert HelenaFalsa.movimentos[-1] == (c.card, c.col["com"])


@PG
async def test_a_equipe_vale_mais(pool):
    tirou = await _lead(pool)
    await _pausar(pool, tirou)
    await _rodar(pool)
    await _evento_da_helena(pool, tirou, "ana")
    await _evento_da_helena(pool, tirou, "ctr")                    # a equipe tirou da coluna
    assert await _movido_pela_equipe(pool, tirou) == 1
    feitos = len(HelenaFalsa.movimentos)
    await analise_manual.conciliar(pool)
    await _religar(pool, tirou)
    await _rodar(pool)
    assert len(HelenaFalsa.movimentos) == feitos and await _coluna(pool, tirou) == tirou.col["ctr"]

    pos = await _lead(pool)                                        # a equipe pôs o card lá com a IA atendendo
    await _evento_da_helena(pool, pos, "ana")
    await analise_manual.conciliar(pool)
    await _rodar(pool)
    assert len(HelenaFalsa.movimentos) == feitos and await _coluna(pool, pos) == pos.col["ana"]
    conta = (await analise_manual.situacao(pool, str(pos.esc)))[0]
    assert conta["na_etapa_sem_estar_em_analise"] == 1 and conta["em_analise"] == 0


@PG
async def test_equipe_que_moveu_antes_da_fila_rodar(pool):
    c = await _lead(pool)
    await _pausar(pool, c)
    await _evento_da_helena(pool, c, "ctr")
    await _rodar(pool)
    assert HelenaFalsa.movimentos == [] and await _coluna(pool, c) == c.col["ctr"]


@PG
@pytest.mark.parametrize("coluna", ["ok", "dq"])
async def test_assinado_e_desqualificado_nunca_saem(pool, coluna):
    c = await _lead(pool, coluna=coluna)
    await _pausar(pool, c)
    await _rodar(pool)
    assert HelenaFalsa.movimentos == []


@PG
async def test_contrato_assinado_durante_a_analise_nao_volta(pool):
    c = await _lead(pool)
    await _pausar(pool, c)
    await _rodar(pool)
    await pool.execute("update agentesia_leads set estado = 'encerrado', motivo_estado = 'contrato_assinado' where id = $1", c.lead)
    await pool.execute("update agentesia_crm_cards set id_etapa_helena = $2 where id_lead = $1", c.lead, c.col["ok"])
    assert await analise_manual.conciliar(pool) == 1               # a saída é registrada, mas não mexe no card
    await _rodar(pool)
    assert HelenaFalsa.movimentos == [(c.card, c.col["ana"])] and await _coluna(pool, c) == c.col["ok"]


@PG
async def test_equipe_desligou_a_ia_com_prazo_o_card_espera(pool):
    c = await _lead(pool)
    await _pausar(pool, c)
    await _rodar(pool)
    await ia_controle.mudar_ia(pool, str(c.esc), ligar=False, origem="painel", id_lead=str(c.lead), minutos=30)
    assert await analise_manual.conciliar(pool) == 0               # ainda está com a equipe
    await pool.execute("update agentesia_leads set pausado_ate = now() - interval '1 minute' where id = $1", c.lead)
    await ia_controle.religar_vencidas(pool, str(c.lead))
    assert await analise_manual.conciliar(pool) == 1
    await _rodar(pool)
    assert HelenaFalsa.movimentos[-1] == (c.card, c.col["sdr"])


@PG
async def test_conta_sem_a_etapa_segue_so_com_a_etiqueta_e_avisa_uma_vez(pool):
    c = await _lead(pool, com_etapa=False)
    assert await _pausar(pool, c) == 0
    await _rodar(pool)
    assert HelenaFalsa.movimentos == []
    colunas = [{"id": c.col["sdr"], "titulo": "📞SDR"}, {"id": c.col["com"], "titulo": "🛒 Comercial"}]

    class ComPaineis(HelenaFalsa):
        async def paineis(self):
            return [{"id": c.painel, "titulo": "CRM", "etapas": colunas}]

    await analise_manual.contas_sem_etapa(pool, ComPaineis)
    await analise_manual.contas_sem_etapa(pool, ComPaineis)
    assert await pool.fetchval("select count(*) from agentesia_eventos where id_escritorio = $1 and tipo = 'crm_sem_analise_manual'", c.esc) == 1
    assert (await analise_manual.situacao(pool, str(c.esc)))[0]["fora_da_etapa"] == {"conta_sem_etapa": 1}

    colunas.append({"id": c.col["ana"], "titulo": "Análise Manual"})   # criaram a etapa: liga sozinha, sem mexer nas outras
    await analise_manual.contas_sem_etapa(pool, ComPaineis)
    crm = json.loads(await pool.fetchval("select config from agentesia_integracoes where id_escritorio = $1 and tipo = 'crm'", c.esc))
    assert crm == {**c.crm, "etapas_por_tipo": {**c.crm["etapas_por_tipo"], "ANALISE_MANUAL": c.col["ana"]}}
    assert await analise_manual.conciliar(pool) == 1                  # e o lead que esperava entra


@PG
async def test_sem_card_crm_desligado_e_outra_pausa_nao_entram(pool):
    sem_card = await _lead(pool, com_card=False)
    desligado = await _lead(pool)
    await pool.execute("update agentesia_agentes set config = config || '{\"funcoes\": {\"crm\": false}}' where id = $1", desligado.agente)
    humano = await _lead(pool)
    assert [await _pausar(pool, sem_card), await _pausar(pool, desligado), await _pausar(pool, humano, "humano_assumiu")] == [0, 0, 0]


@PG
async def test_quem_ja_estava_em_analise_so_entra_quando_mandam(pool):
    c = await _lead(pool)
    await _pausar(pool, c)
    await pool.execute("delete from agentesia_acoes where id_lead = $1 and tipo = 'mover_card'", c.lead)
    await pool.execute("update agentesia_acoes set criado_em = $2 where id_lead = $1", c.lead, analise_manual.DESDE - timedelta(days=5))
    assert await analise_manual.por(pool, str(c.lead)) == 0
    assert (await analise_manual.situacao(pool, str(c.esc)))[0]["fora_da_etapa"] == {"antigo_sem_mover": 1}
    assert await analise_manual.mover_antigos(pool, str(c.esc), 5) == {"na_fila": 1, "faltam": 0}
    assert await analise_manual.mover_antigos(pool, str(c.esc), 5) == {"na_fila": 0, "faltam": 0}
    await _rodar(pool)
    assert HelenaFalsa.movimentos == [(c.card, c.col["ana"])]


@PG
@pytest.mark.parametrize("coluna", ["sdr", "com", "ctr", "ass"])
async def test_nenhum_numero_do_placar_muda_na_ida_nem_na_volta(pool, coluna):
    c = await _lead(pool, coluna=coluna)

    # Só conta no Placar o lead que a IA já respondeu em produção.
    await pool.execute("""insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao)
                          values ($1, $2, 'producao', 'respondido')""", c.esc, c.lead)

    async def numeros():
        r = await pool.fetchrow(f"{_lead_sql('l.id = $1::uuid')} select nivel, desq, analise, assinado, assinado_em, em_n2, em_n3, "
                                "em_n4, desq_em, fase_card, card_em from mv", str(c.lead))
        return dict(r)

    async def cards_poupados():
        linhas = await pool.fetch("with fora as (select null::uuid as id where false), " + _sql_tarefas().removeprefix("with "),
                                  str(c.esc), datetime.now(timezone.utc) - timedelta(days=1), datetime.now(timezone.utc) - timedelta(days=2))
        return next(r["agora"] for r in linhas if r["codigo"] == "card")

    antes = await numeros()
    assert antes["fase_card"] == {"sdr": "sdr", "com": "closer", "ctr": "contratos", "ass": "assinatura"}[coluna]
    await _pausar(pool, c)
    await _rodar(pool)
    await _evento_da_helena(pool, c, "ana")                        # aviso na hora
    assert await numeros() == antes
    await _espelhar(pool, c, "ana", datetime.now(timezone.utc))    # varredura
    assert await numeros() == antes
    assert await pool.fetchval("select etapa_titulo from agentesia_crm_espelho where id_card_helena = $1", c.card) == "Análise Manual"
    await _religar(pool, c)
    await _rodar(pool)
    await _evento_da_helena(pool, c, coluna)
    await _espelhar(pool, c, coluna, datetime.now(timezone.utc))
    assert await numeros() == antes and await cards_poupados() == 0
    # Movimento de verdade depois disso volta a contar.
    destino = "ass" if coluna != "ass" else "dq"
    await _espelhar(pool, c, destino, datetime.now(timezone.utc) + timedelta(minutes=1))
    assert (await numeros())["fase_card"] == {"ass": "assinatura", "dq": "desqualificado"}[destino]


@PG
async def test_espera_da_equipe_vira_um_aviso_por_dia(pool):
    c = await _lead(pool)
    await _pausar(pool, c)
    await pool.execute("update agentesia_acoes set criado_em = now() - interval '30 hours' where id_lead = $1 and tipo = 'etiquetar'", c.lead)
    conta = (await analise_manual.situacao(pool, str(c.esc)))[0]
    assert conta["sem_fala_ha_mais_de_24h"] == 1 and conta["maior_espera_h"] == 30
    contar = "select count(*) from agentesia_eventos where id_escritorio = $1 and tipo = 'analise_manual_esperando'"
    await analise_manual.leads_esperando(pool)
    await analise_manual.leads_esperando(pool)
    assert await pool.fetchval(contar, c.esc) == 1
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1, $2, 'humano', 'texto', 'oi', now())""", c.esc, c.lead)
    assert (await analise_manual.situacao(pool, str(c.esc)))[0]["sem_fala_da_equipe"] == 0


def test_a_coluna_e_reconhecida_pelo_nome_e_nao_atrapalha_as_outras():
    painel = {"etapas": [{"id": str(i), "titulo": t} for i, t in enumerate(
        ["📞SDR", "🛒 Comercial", "🕵️‍♂️ Análise Manual", "📄 Contrato em Elaboração", "✍️ Aguardando Assinatura", "✅ Contrato Assinado",
         "❌ Desqualificado"])]}
    assert sincronizar_conta.mapear_etapas(painel) == {
        "SDR": "0", "COMERCIAL": "1", "CONTRATO": "3", "AGUARDANDO_ASSINATURA": "4", "CONTRATO_ASSINADO": "5",
        "DESQUALIFICADO": "6", "ANALISE_MANUAL": "2"}
    assert "ANALISE_MANUAL" not in sincronizar_conta.mapear_etapas({"etapas": [{"id": "1", "titulo": "Em análise"}]})


def test_a_condicao_no_banco_e_a_da_etiqueta():
    for motivo in ia_controle.PAUSAS_DA_LAWCHAT:
        assert f"'{motivo}'" in analise_manual.EM_ANALISE
    nomes = [n for n, _ in vigia._so_banco() + vigia._com_rede()]
    assert "avisos_sem_analise_manual" in nomes and "avisos_analise_esperando" in nomes
