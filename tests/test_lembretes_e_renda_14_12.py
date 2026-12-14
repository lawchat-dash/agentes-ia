"""Conversas reais de 14/12 (dados inventados): lembretes que não respeitavam pausa nem ofensa, e renda do BPC errada.

- "Até a tarde te dou uma resposta" / "assim q tiver uma folga vou olhar com calma" são pausa (de horas), não pergunta
  nova do roteiro;
- ofensa, ameaça ou acusação de golpe na assinatura: a IA não responde, pausa e a equipe é avisada (sinal);
- pausa do lead vale também para o lembrete da ZapSign; o follow-up da IA espera depois do lembrete da assinatura;
- a mesma renda dita duas vezes ("um salário mínimo do meu esposo / ele trabalhou 30 anos para receber um salário
  mínimo") conta uma vez; "1:8067" não vira valor; a IA não sugere valor ao lead.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import automacoes
from app.cerebro import catalogo, extrator, turno
from app.modelo import ModeloFalso

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
AGORA = datetime(2026, 12, 14, 11, 0, tzinfo=timezone(timedelta(hours=-3)))
BPC = catalogo.carregar({"catalogo": {"slug": "bpc-loas-idoso-v2", "portao_de_fatos": False,
                                      "papeis": {"sdr": {"destinos": ["closer", "desqualificado"]}}}})


class _ProdutoBpc:
    config = {"catalogo": {"slug": "bpc-loas-idoso-v2"}}


def _entrada(novas, historico=(), fatos=None, etapa="sdr"):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas), produto=BPC,
                         instrucoes={etapa: "Siga o roteiro."}, agora=AGORA, fatos=dict(fatos or {}),
                         modelo_extrator="gpt-4.1-mini", historico=list(historico))


# ----------------------------------------------------------------------------- 1. pausa e ofensa
@pytest.mark.parametrize("novas, horas", [
    (["Até  atarde te dou uma resposta", "Convinado"], 4),
    (["Estou em horário de trabalho assim q tiver uma folga vou olhar com calma"], 4),
    (["Vou abrir na hora do almoço tô fazendo um bico"], 4),
])
def test_aviso_de_que_responde_depois_e_pausa_de_horas(novas, horas):
    assert turno._sai_e_volta_depois(novas)
    assert turno.horas_da_pausa(novas) == horas


@pytest.mark.parametrize("fala", ["Já assinei", "qual o valor?", "Sim", "trabalho de carteira assinada"])
def test_resposta_comum_nao_e_pausa(fala):
    assert not turno._sai_e_volta_depois([fala])


@pytest.mark.parametrize("fala, tipo", [
    ("A polícia ja te rastreou fdp", "ofensa"),
    ("vou denunciar vocês na polícia", "ameaca"),
    ("isso é golpe", "acusacao_de_golpe"),
    ("vocês são golpistas", "ofensa"),
    ("Será que é golpe?", None),
    ("tenho medo de golpe", None),
    ("não é golpe né", None),
    ("Travou na selfie", None),
])
def test_ofensa_na_assinatura(fala, tipo):
    assert turno.ofensa_na_assinatura([fala]) == tipo


async def test_ofensa_na_assinatura_pausa_sem_responder_e_avisa_a_equipe():
    historico = [{"autor": "você", "texto": "Conseguiu acessar o contrato direitinho?"},
                 {"autor": "lead", "texto": "Até a tarde te dou uma resposta"},
                 {"autor": "você", "texto": "Combinado, fico no aguardo 💛"}]
    modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": {}},
                          "etapa": {"mensagens": [{"texto": "Entendo a preocupação."}], "transferir_para": "",
                                    "ferramenta": "", "notificacao": ""}})
    saida = await turno.processar(modelo, _entrada(["A polícia ja te rastreou fdp"], historico, etapa="assinatura"))
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "sinal:ofensa_na_assinatura")
    assert saida.mensagens == []
    assert not [p for p in modelo.pedidos if p["papel"] == "etapa"]          # a IA nem foi chamada
    assert any(e["tipo"] == "sinal_ofensa_na_assinatura" and e["gravidade"] == "aviso" for e in saida.eventos)
    gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes="assinatura",
                                            etapa_depois="assinatura", motivo_estado=saida.motivo_estado,
                                            situacao=saida.situacao, sinais=saida.sinais)
    assert "sinal:ofensa_na_assinatura" in gatilhos


async def test_ofensa_fora_da_assinatura_segue_a_regra_de_antes():
    modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": {}},
                          "etapa": {"mensagens": [{"texto": "Entendo a preocupação. Se quiser seguir, é só me chamar."}],
                                    "transferir_para": "", "ferramenta": "", "notificacao": ""}})
    saida = await turno.processar(modelo, _entrada(["isso é golpe"]))
    assert saida.estado_lead != "pausado"


# ----------------------------------------------------------------------------- 2. renda
def test_mesma_renda_dita_duas_vezes_conta_uma():
    fala = ("Um salário minimo do meu esposo\nEle trabalhou por 30 anos para receber um salário mínimo. É uma "
            "injustiça, né? Nossa, meu Deus do céu.")
    assert turno.renda_listada(fala) == turno.SALARIO_MINIMO_REAIS
    pergunta = {"autor": "você", "texto": "Quanto, em média, vocês recebem por mês na casa?"}
    saida = turno.Saida()
    turno._renda_listada_pela_fala(_entrada(fala.split("\n"), [pergunta], {"pessoas_na_casa": 2}), _ProdutoBpc(), saida)
    assert saida.fatos_depois["renda_total_reais"] == turno.SALARIO_MINIMO_REAIS          # 1.621 para 2 = 810,50


@pytest.mark.parametrize("fala, esperado", [
    ("Meu marido recebe um salário. Ela recebe um salário também", 2 * turno.SALARIO_MINIMO_REAIS),   # outra pessoa
    ("Meu marido ganha 1500. Ele ganha 1200", None),                  # a mesma pessoa com dois valores: não soma
])
def test_pronome_com_outro_valor_ou_tambem(fala, esperado):
    assert turno.renda_listada(fala) == esperado


def test_numero_com_dois_pontos_nao_vira_valor():
    assert turno.valores_em_reais("O salário do meu marido é de 1:8067") == []
    extracao = extrator.Extracao(fatos=[extrator.FatoExtraido("renda_total_reais", 18067,
                                                              "O salário do meu marido é de 1:8067")])
    extrator._conferir_bpc(extracao, [], ["O salário do meu marido é de 1:8067"], _ProdutoBpc(),
                           "o salario do meu marido e de 1 8067")
    assert extracao.fatos == []
    assert extracao.rejeitados[0]["motivo"] == extrator.MOTIVO_VALOR_ILEGIVEL


async def test_valor_ilegivel_pede_de_novo_sem_sugerir():
    historico = [{"autor": "você", "texto": "Seu marido recebe aposentadoria? Quanto ele recebe por mês?"}]
    modelo = ModeloFalso({"extrator": {"fatos": [{"chave": "renda_total_reais", "valor": 18067,
                                                  "trecho": "O salário do meu marido é de 1:8067"}],
                                       "sinais": [], "intencoes": {}},
                          "etapa": {"mensagens": [{"texto": "Quanto ele recebe por mês, certinho?"}],
                                    "transferir_para": "", "ferramenta": "", "notificacao": ""}})
    saida = await turno.processar(modelo, _entrada(["O salário do meu marido é de 1:8067"], historico,
                                                   {"pessoas_na_casa": 2, "renda_casa": "aposentadoria do marido"}))
    assert "renda_total_reais" not in saida.fatos_depois
    conteudo = [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"][0]
    assert turno.LINHA_VALOR_ILEGIVEL in conteudo


def test_so_renda_do_grupo_quando_ha_gente_fora_do_grupo():
    assert "não tem a renda perguntada nem contada" in turno.LINHA_SO_RENDA_DO_GRUPO


def test_ia_nao_sugere_valor():
    historico = [{"autor": "você", "texto": "Quanto você gasta por mês com gasolina e remédios?"},
                 {"autor": "lead", "texto": "Não faço ideia"}]
    entrada = _entrada(["Não sou de somar contas"], historico)
    sugerido = ["Só pra eu não errar: esses gastos com gasolina e remédios dão uns R$ 100 por mês?"]
    assert turno._valor_sugerido_ao_lead(entrada, _ProdutoBpc(), sugerido, "roteiro: até R$ 810,50 por pessoa")
    # Valor que veio do lead ou da conta do sistema pode ser confirmado.
    entrada2 = _entrada(["uns 300 por mês"], historico)
    assert not turno._valor_sugerido_ao_lead(entrada2, _ProdutoBpc(), ["Então dá uns R$ 300 por mês, certo?"], "")
    assert not turno._valor_sugerido_ao_lead(entrada, _ProdutoBpc(), ["Então ela recebe uns R$ 1.527,68 por mês?"],
                                             "(sistema) Conta do sistema: ... = R$ 1.527,68 da outra pessoa.")
    assert not turno._valor_sugerido_ao_lead(entrada, _ProdutoBpc(), ["Mais ou menos quanto vocês gastam por mês?"], "")


# ----------------------------------------------------------------------------- 1. lembretes (banco)
@precisa_pg
async def test_pausa_do_lead_segura_o_lembrete_da_assinatura():
    from app.banco.postgres import RepositorioPostgres
    from tests.test_zapsign_agente import FATOS, ZapSignFalsa, _drenar, _executor, _montar, _pedir_contrato

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        esc, lead, _ = await _montar(pool)
        zapsign, mensagens, notas = ZapSignFalsa(), [], []
        executor = _executor(pool, zapsign, mensagens, notas)
        await _pedir_contrato(repo, esc, lead, FATOS)
        await _drenar(executor)
        # O lead pediu um tempo ("até a tarde te dou uma resposta"): o turno gravou a pausa de 4 h.
        await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                              values ($1, $2, 'pausa_temporaria', 'info', 'lead', 'pausa', '{"horas": 4}'::jsonb)""", esc, lead)
        await pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and tipo = 'lembrar_assinatura'", lead)
        antes = len(mensagens)
        await _drenar(executor)
        assert len(mensagens) == antes
        resultado = await pool.fetchval("select resultado ->> 'lembrete' from agentesia_acoes where id_lead = $1 and "
                                        "tipo = 'lembrar_assinatura' and situacao = 'feita'", lead)
        assert resultado == "pausa_do_lead"

        # O lead voltou a conversar ("pronto, consegui abrir"): a pausa acabou e o lembrete seguinte sai.
        await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                              values ($1, $2, 'lead', 'texto', 'pronto, consegui abrir', now())""", esc, lead)
        from app.followup import servico
        assert await servico.pausa_do_lead_ate(pool, lead) is None
    finally:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        await repo.fechar()


async def _lead_na_assinatura_com_followup(pool):
    await pool.execute("update agentesia_followups set situacao = 'cancelado' where situacao in ('pendente', 'reservado')")
    segredo = await pool.fetchval("select vault.create_secret('token-fu-ass', 'teste')")
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Follow-up assinatura') returning id")
    await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao) values ($1, 'helena', $2, 'ok')", esc, segredo)
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado, id_canal_helena) values ($1, $2, $3) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9], "ch-" + uuid.uuid4().hex[:6])
    config = {"followup": {"ativo": True, "horario": {"inicio": 0, "fim": 24, "dias": [0, 1, 2, 3, 4, 5, 6]},
                           "intervalo_minimo_min": 30, "etapas": ["sdr", "assinatura"],
                           "passos": [{"apos_horas": 1, "modo": "texto", "texto": "Conseguiu assinar o contrato?"}]}}
    agente = await pool.fetchval(
        """insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config, situacao, modo)
           values ($1, $2, 'Júlia', 'auxilio_acidente', $3::jsonb, 'ativo', 'producao') returning id""",
        esc, canal, json.dumps(config))
    etapa = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem, principal) values ($1, 'assinatura', 0, true) returning id", agente)
    contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, 'Lead Teste', $2) returning id",
                                  esc, "5511" + str(uuid.uuid4().int)[:9])
    base = datetime.now(timezone.utc) - timedelta(hours=2)
    lead = await pool.fetchval(
        """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena, ultima_mensagem_lead_em)
           values ($1, $2, $3, $4, $5, 'sessao-fu-ass', $6) returning id""", esc, contato, canal, agente, etapa, base - timedelta(minutes=1))
    return esc, lead, base


@precisa_pg
async def test_followup_da_ia_espera_depois_do_lembrete_da_assinatura():
    from app.banco.postgres import RepositorioPostgres
    from app.canal.helena_conta import HelenaConta
    from app.followup import servico

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        esc, lead, base = await _lead_na_assinatura_com_followup(pool)
        await servico.agendar(pool, str(lead), base)
        # A automação de assinatura lembrou o lead há 35 min (passou o intervalo mínimo de 30).
        await pool.execute("""insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, situacao, resultado, atualizado_em)
                              values ($1, $2, 'lembrar_assinatura', $3, '{}'::jsonb, 'feita', '{"lembrete": "enviado"}'::jsonb,
                                      now() - interval '35 minutes')""", esc, lead, f"{lead}:lembrete:teste")
        await pool.execute("update agentesia_followups set agendado_para = now() where id_lead = $1 and situacao = 'pendente'", lead)
        enviadas = []

        def helena(pedido: httpx.Request) -> httpx.Response:
            if pedido.url.path.endswith("/message"):
                enviadas.append(json.loads(pedido.content))
                return httpx.Response(200, json={"id": f"fu-{uuid.uuid4().hex[:8]}"})
            return httpx.Response(404)

        disparador = servico.Disparador(pool, ModeloFalso({}), "https://api.helena.run", helena_por_token=lambda t, u: HelenaConta(
            t, u, httpx.AsyncClient(transport=httpx.MockTransport(helena))))
        await disparador.rodar_uma_vez()
        assert enviadas == []
        linha = await pool.fetchrow("select situacao, motivo, agendado_para from agentesia_followups where id_lead = $1 "
                                    "order by criado_em desc limit 1", lead)
        assert (linha["situacao"], linha["motivo"]) == ("pendente", "lembrete_de_assinatura_recente")
        assert linha["agendado_para"] > datetime.now(timezone.utc) + timedelta(hours=2)
    finally:
        await pool.execute("update agentesia_followups set situacao = 'cancelado' where situacao in ('pendente', 'reservado')")
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        await repo.fechar()


@precisa_pg
async def test_pausa_curta_com_ok_depois_segura_o_followup_da_ia():
    from app.banco.postgres import RepositorioPostgres
    from app.followup import servico

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        esc, lead, _ = await _lead_na_assinatura_com_followup(pool)
        # "Vou abrir na hora do almoço" virou pausa de 4 h; depois o lead mandou só "Ok" e a IA respondeu.
        await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                              values ($1, $2, 'pausa_temporaria', 'info', 'lead', 'pausa', '{"horas": 4}'::jsonb)""", esc, lead)
        await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                              values ($1, $2, 'lead', 'texto', 'Ok', now() + interval '1 second')""", esc, lead)
        quando = await servico.agendar(pool, str(lead), datetime.now(timezone.utc))
        assert quando > datetime.now(timezone.utc) + timedelta(hours=3, minutes=50)
    finally:
        await pool.execute("update agentesia_followups set situacao = 'cancelado' where situacao in ('pendente', 'reservado')")
        await repo.fechar()
