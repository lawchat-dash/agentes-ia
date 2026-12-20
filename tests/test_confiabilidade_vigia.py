"""Vigia e conclusão do lead parado (auditoria de 20/12): a retomada do lead sem resposta funciona de fato, uma conta
quebrada não ocupa as vagas das outras e nenhuma conexão fica presa durante chamada HTTP.

Só roda com AGENTESIA_TESTE_PG_URL (node db/testes/servidor_local.mjs PORTA)."""

import json

import pytest

from app import conclusao, vigia
from app.banco.postgres import RepositorioPostgres
from tests.test_conclusao import base  # noqa: F401  (fixture)
from tests.test_robustez_pg import URL, _base

pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


@pytest.fixture
async def banco():
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=2)
    pool = repo._pool
    # Só os leads deste teste entram na varredura.
    await pool.execute("update agentesia_escritorios set ia_desligada = true")
    await pool.execute("delete from agentesia_turnos where situacao = 'erro' and motivo ~ 'sem_credito'")
    feitos = []

    async def lead(minutos=30, situacao="erro", motivo="extrator:pedido_invalido"):
        b = await _base(pool)
        feitos.append(b["esc"])
        b["turno"] = await pool.fetchval(
            """insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, iniciado_em, concluido_em)
               values ($1, $2, 'producao', $3, $4, now() - make_interval(mins => $5), now()) returning id""",
            b["esc"], b["lead"], situacao, motivo, minutos)
        b["msg"] = await pool.fetchval(
            """insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em, id_turno)
               values ($1, $2, 'lead', 'texto', 'quero saber do meu caso', now() - make_interval(mins => $3), $4) returning id""",
            b["esc"], b["lead"], minutos, b["turno"])
        return b
    try:
        yield repo, pool, lead
    finally:
        await pool.execute("update agentesia_escritorios set ia_desligada = (id = any($1::uuid[]))", feitos)
        await repo.fechar()


async def _passou(pool, b, minutos):
    await pool.execute("update agentesia_eventos set criado_em = criado_em - make_interval(mins => $2) where id_lead = $1", b["lead"], minutos)
    await pool.execute("update agentesia_turnos set iniciado_em = iniciado_em - make_interval(mins => $2) where id_lead = $1", b["lead"], minutos)
    await pool.execute("update agentesia_leads set responder_apos = null where id = $1", b["lead"])


async def test_mensagem_presa_num_turno_com_erro_volta_para_a_fila(banco):
    """Antes a varredura só marcava a resposta; a mensagem seguia no turno quebrado e o turno novo não achava nada."""
    repo, pool, lead = banco
    b = await lead()
    assert await repo.mensagens_pendentes(str(b["lead"])) == []
    assert await vigia.lead_sem_resposta(pool) == 1
    assert [m.id for m in await repo.mensagens_pendentes(str(b["lead"]))] == [str(b["msg"])]
    assert await repo.responder_apos(str(b["lead"])) is not None


async def test_mensagem_ja_respondida_nao_volta(banco):
    repo, pool, lead = banco
    b = await lead(minutos=60)
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1, $2, 'humano', 'texto', 'já te respondo', now() - interval '50 minutes')""", b["esc"], b["lead"])
    nova = await pool.fetchval("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em, id_turno)
                                  values ($1, $2, 'lead', 'texto', 'e agora?', now() - interval '20 minutes', $3) returning id""",
                               b["esc"], b["lead"], b["turno"])
    assert await vigia.lead_sem_resposta(pool) == 1
    assert [m.id for m in await repo.mensagens_pendentes(str(b["lead"]))] == [str(nova)]       # só a de depois da equipe


async def test_lead_ja_avisado_nao_ocupa_a_vaga_dos_outros(banco):
    _repo, pool, lead = banco
    velho = await lead(minutos=600)
    for volta in range(4):                               # 3 tentativas e o aviso
        await vigia.lead_sem_resposta(pool)
        await _passou(pool, velho, 31)
    assert await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'lead_sem_resposta'", velho["lead"]) == 1
    novo = await lead(minutos=20)
    assert await vigia.lead_sem_resposta(pool, limite=1) == 1
    assert await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'lead_retomado'", novo["lead"]) == 1


async def test_queda_de_horas_do_credito_nao_gasta_as_tentativas(banco):
    repo, pool, lead = banco
    b = await lead(minutos=20, motivo="extrator:sem_credito")
    outro = await lead(minutos=15, motivo="extrator:sem_credito")
    await pool.execute("update agentesia_turnos set iniciado_em = now() - interval '2 minutes' where id = $1", b["turno"])
    terceiro = await _base(pool)                         # outra conta, que segue batendo na falta de crédito
    for _ in range(5):                                   # 5 x 31 min sem crédito
        assert await vigia.lead_sem_resposta(pool) == 1  # só um lead testa por vez
        for l in (b, outro):                             # o turno da tentativa também caiu por falta de crédito
            if await repo.responder_apos(str(l["lead"])) is None:
                continue
            t = await pool.fetchval("""insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
                                       values ($1, $2, 'producao', 'erro', 'extrator:sem_credito', now()) returning id""", l["esc"], l["lead"])
            await pool.execute("update agentesia_mensagens set id_turno = $2 where id = $1", l["msg"], t)
        for l in (b, outro):
            await _passou(pool, l, 31)
        await pool.execute("""insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
                              values ($1, $2, 'producao', 'erro', 'extrator:sem_credito', now())""", terceiro["esc"], terceiro["lead"])
    assert not await pool.fetchval("select count(*) from agentesia_eventos where tipo = 'lead_sem_resposta' and id_lead = any($1::uuid[])",
                                   [b["lead"], outro["lead"]])
    await pool.execute("update agentesia_turnos set iniciado_em = iniciado_em - interval '20 minutes' where motivo ~ 'sem_credito'")
    assert await vigia.lead_sem_resposta(pool) == 2      # o crédito voltou: os dois são respondidos


async def test_conta_quebrada_nao_trava_a_conclusao_das_outras(base):  # noqa: F811
    pool, montar, _executor, _pedidos, acoes, _concluido = base
    quebrado = await montar(ultima=("ia", 30 * 60))      # a ação dele falhou de vez (token recusado)
    assert await conclusao.enfileirar(pool) == 1
    await pool.execute("update agentesia_acoes set situacao = 'falhou' where id_lead = $1", quebrado["lead"])
    outro = await montar(ultima=("ia", 25 * 60))
    assert await conclusao.enfileirar(pool, limite=1) == 1
    assert len(await acoes(outro)) == 1


async def test_vigia_nao_segura_conexao_durante_as_chamadas_http(banco, monkeypatch):
    _repo, pool, _lead = banco
    presas = []

    async def rede(_pool):
        presas.append(pool.get_size() - pool.get_idle_size())
        return 0

    async def nada(_pool):
        return 0
    for nome in ("followup_ausente", "followup_depois_da_equipe", "cadencia_interrompida", "followup_desligado",
                 "escritorio_sem_webhook", "lead_sem_resposta", "ia_falhando", "followup_atrasado"):
        monkeypatch.setattr(vigia, nome, nada)
    monkeypatch.setattr(vigia, "webhooks_ligados", rede)
    monkeypatch.setattr(vigia, "modelos_de_contrato", rede)
    assert await vigia.rodar(pool) is not None
    assert presas == [0, 0]


async def test_resposta_nova_sem_followup_e_tentada_de_novo(banco):
    """O lead numa etapa sem follow-up ficava fora da varredura para sempre, mesmo depois de ir para outra etapa."""
    _repo, pool, _lead = banco
    vigia._tentados.clear()
    b = await _base(pool, followup={"ativo": False})
    for autor, atras in (("lead", "3 hours 5 minutes"), ("ia", "3 hours")):
        await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                              values ($1, $2, $3, 'texto', 'x', now() - $4::text::interval)""", b["esc"], b["lead"], autor, atras)
    await pool.execute("update agentesia_leads set ultima_resposta_ia_em = now() - interval '3 hours' where id = $1", b["lead"])
    assert await vigia.followup_ausente(pool) == 0       # follow-up desligado: anotado como tentado
    await pool.execute("update agentesia_agentes set config = $2::jsonb where id = $1", b["agente"], json.dumps({"followup": {"ativo": True}}))
    assert await vigia.followup_ausente(pool) == 0       # a mesma resposta: não relê
    await pool.execute("update agentesia_leads set ultima_resposta_ia_em = now() - interval '2 hours 30 minutes' where id = $1", b["lead"])
    assert await vigia.followup_ausente(pool) == 1       # respondeu de novo: volta a valer


async def test_devolver_do_turno_no_banco(banco):
    repo, _pool, lead = banco
    b, outro = await lead(), await lead()
    await repo.devolver_do_turno(str(b["turno"]))
    assert [m.id for m in await repo.mensagens_pendentes(str(b["lead"]))] == [str(b["msg"])]
    assert await repo.mensagens_pendentes(str(outro["lead"])) == []


async def test_limite_de_uso_passageiro_nao_segura_as_outras_contas_e_gasta_tentativa(banco):
    """Um 429 de uma conta reduzia a retomada de todas a 1 lead por rodada, e o 429 repetido nunca gastava as 3 vezes."""
    _repo, pool, lead = banco
    a, b = await lead(minutos=20), await lead(minutos=15)
    terceiro = await _base(pool)
    await pool.execute("""insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
                          values ($1, $2, 'producao', 'erro', 'etapa:limite_de_uso', now())""", terceiro["esc"], terceiro["lead"])
    assert await vigia.lead_sem_resposta(pool) == 2
    for _ in range(3):
        for l in (a, b):
            t = await pool.fetchval("""insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
                                       values ($1, $2, 'producao', 'erro', 'etapa:limite_de_uso', now()) returning id""", l["esc"], l["lead"])
            await pool.execute("update agentesia_mensagens set id_turno = $2 where id = $1", l["msg"], t)
            await _passou(pool, l, 31)
        await vigia.lead_sem_resposta(pool)
    assert await pool.fetchval("select count(*) from agentesia_eventos where tipo = 'lead_sem_resposta' and id_lead = any($1::uuid[])",
                               [a["lead"], b["lead"]]) == 2
