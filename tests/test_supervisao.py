"""Supervisão do Atendimento (dono, 27/12): quem espera uma pessoa, o que fazer e em que ordem.

As regras (app/gestao/supervisao.py) rodam sempre; as rotas só com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py).
Nomes e falas são inventados.
"""

import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import atendimento_helena
from app.cerebro import comando, sinais
from app.gestao import rotas_central_notificacoes, rotas_supervisao, supervisao as regra
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")
AGORA = datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------ o que fazer
def test_todo_sinal_da_ia_diz_o_que_fazer():
    """Sinal novo no motor sem texto aqui cairia no genérico: este teste cobra a frase."""
    faltam = [s for s in sinais.SINAIS if s not in regra._SINAIS]
    assert not faltam, f"escreva o que a equipe deve fazer em app/gestao/supervisao.py: {faltam}"


def test_todo_motivo_que_tira_a_ia_da_conversa_tem_uma_frase():
    for motivo in ("pediu_humano", "humano_assumiu", "desativada_pela_equipe", "lead_suspeito", "contrato_correcao_repetida",
                   "analise_manual:faltam_fatos", "analise_manual:contato_interno", "analise_manual:desqualificacao",
                   "trava_persistente", "pedido_repetido", "formato_invalido", "trocas_demais", "rajada", "", None, "motivo_novo",
                   *regra._MOTIVOS):
        fazer, porque = regra.o_que_fazer(motivo)
        assert fazer and porque, motivo
        # O cliente lê isto: sem palavra técnica e sem culpar a IA.
        for palavra in ("trava", "formato", "erro", "falh", "motor", "sinal", "sistema"):
            assert palavra not in f"{fazer} {porque}".lower(), (motivo, palavra)


def test_contrato_que_nao_vale_mais_tem_frase_propria():
    """Os três jeitos de o documento morrer no assinador (o motor pausa a IA com "contrato_<situação>")."""
    from app.canal.zapsign import DocumentoZapSign
    from app.contrato.assinatura import situacao_da_assinatura
    ontem = datetime.now(timezone.utc) - timedelta(days=1)
    for doc in (DocumentoZapSign("t", "refused", None, []), DocumentoZapSign("t", "pending", None, [], excluido=True),
                DocumentoZapSign("t", "pending", None, [], prazo=ontem)):
        motivo = "contrato_" + situacao_da_assinatura(doc, None)
        assert motivo in regra._MOTIVOS, motivo
        assert "contrato" in regra.o_que_fazer(motivo)[0] and regra.icone(motivo) == "contrato" and regra.grupo("sdr", motivo, 2) == "perto"


def test_dois_pedidos_na_mesma_mensagem_viram_uma_acao_e_dois_porques():
    assert regra.sinais_do("sinal:quer_audio,ligacao_telefonica") == ["ligacao_telefonica", "quer_audio"]
    assert regra.o_que_fazer("sinal:quer_audio,ligacao_telefonica") == ("Ligue para o lead", "Pediu uma ligação e pediu resposta em áudio")
    assert regra.o_que_fazer("sinal:nunca_vi")[0] == regra._PADRAO[0]
    assert regra.sinais_do("pediu_humano") == [] and regra.sinais_do(None) == []


def test_icone_segue_o_que_fazer():
    assert regra.icone("sinal:quer_audio,ligacao_telefonica") == "ligar" and regra.icone("sinal:nunca_vi") == "responder"
    assert regra.icone("analise_manual:faltam_fatos") == "ler" and regra.icone(None) == "responder"
    assert regra.vale_ligar("sinal:nao_sabe_ler") and regra.vale_ligar("sinal:ligacao_telefonica,quer_audio")
    assert not regra.vale_ligar("sinal:quer_audio") and not regra.vale_ligar(None)
    conhecidos = {"assinar", "contrato", "ligar", "video", "visita", "audio", "ler", "responder", "socorro"}       # os que a tela sabe desenhar
    assert set(regra._ICONE.values()) | {"responder"} == conhecidos


# ------------------------------------------------------------------ grupos e ordem
def test_card_mais_adiantado_que_a_etapa_da_ia():
    assert regra.fase_de_verdade("sdr", "assinatura") == "assinatura" and regra.fase_de_verdade("closer", "contratos") == "contratos"
    # o card que ficou para trás não puxa o lead de volta, e fase que não é da venda não conta
    assert regra.fase_de_verdade("assinatura", "contratos") == "assinatura" and regra.fase_de_verdade("contratos", None) == "contratos"
    assert regra.fase_de_verdade("sdr", "outra") == "sdr" and regra.fase_de_verdade("analise", "closer") == "closer"


def test_grupo_perto_do_contrato_vem_antes_de_quem_escreveu_hoje():
    assert regra.grupo("assinatura", "pediu_humano", 50) == "perto"
    assert regra.grupo("sdr", "sinal:contrato_manual", 2) == "perto"
    assert regra.grupo("sdr", "contrato_falhou", 2) == "perto"
    assert regra.grupo("closer", "pediu_humano", 2) == "hoje"
    assert regra.grupo("closer", "pediu_humano", 24) == "atrasado"
    assert regra.grupo("assinatura", "pediu_humano", 7 * 24) == "antigo"


def test_risco_a_vida_vem_antes_de_todos():
    """A IA indica o CVV e para. Daí em diante é com uma pessoa, e não pode ficar no meio da lista."""
    assert set(regra.SINAIS_DE_RISCO) <= set(comando.DURO)                                   # os nomes que o motor grava
    assert regra.o_que_fazer(regra.RISCO) == ("Fale com o lead agora", "Pode haver risco à vida")
    assert regra.vale_ligar(regra.RISCO) and regra.icone(regra.RISCO) == "socorro"
    assert regra.grupo("sdr", regra.RISCO, 2) == regra.grupo("assinatura", regra.RISCO, 20 * 24) == "risco"
    assert regra.ordem("risco", "sdr", 20 * 24, False) < regra.ordem("perto", "assinatura", 1, True)
    dias = lambda n: AGORA - timedelta(days=n)  # noqa: E731
    assert regra.em_risco(dias(20), None, AGORA) and regra.em_risco(dias(20), dias(21), AGORA)      # ninguém falou depois
    assert regra.em_risco(dias(2), dias(1), AGORA)                                           # a equipe falou, mas foi agora há pouco
    assert not regra.em_risco(dias(20), dias(19), AGORA) and not regra.em_risco(None, None, AGORA)


def test_ordem_janela_acabando_etapa_e_espera():
    def chave(fase, espera, fechando=False, motivo="pediu_humano"):
        return regra.ordem(regra.grupo(fase, motivo, espera), fase, espera, fechando)

    certo = [chave("closer", 21, fechando=True), chave("sdr", 20), chave("closer", 9), chave("sdr", 3), chave("closer", 1)]
    assert sorted(certo[::-1]) == certo                          # hoje: janela acabando; depois só o tempo de espera, seja qual for a etapa
    velhos = [chave("sdr", 26), chave("closer", 30), chave("closer", 90), chave("sdr", 100)]
    assert sorted(velhos[::-1]) == velhos                        # atrasados: o mais recente primeiro (ainda está quente)
    assert chave("contratos", 100) < chave("closer", 1)          # perto do contrato vem antes, mesmo mais antigo
    perto = [chave("assinatura", 2), chave("contratos", 20), chave("contratos", 5), chave("assinatura", 30)]
    assert sorted(perto[::-1]) == perto                          # e ali a assinatura vem antes dos dados


def test_janela_de_24h_so_no_numero_oficial():
    assert regra.janela("nao_oficial", AGORA, AGORA) == (None, None)
    assert regra.janela(None, AGORA, AGORA) == (None, None)
    assert regra.janela("oficial", AGORA - timedelta(hours=2), AGORA)[0] == "aberta"
    situacao, ate = regra.janela("oficial", AGORA - timedelta(hours=21), AGORA)
    assert situacao == "fechando" and ate == AGORA + timedelta(hours=3)
    assert regra.janela("oficial", AGORA - timedelta(hours=24), AGORA)[0] == "fechada"
    assert regra.janela("oficial", None, AGORA) == ("fechada", None)


# ------------------------------------------------------------------ "ok, obrigado"
@pytest.mark.parametrize("texto", ["ok", "Ok, obrigada", "Tá bom, obrigado doutora!", "👍", "🙏🙏", "Bom dia, obrigada", "Entendi", "Combinado",
                                   "Certo, até amanhã", "Deus abençoe", "Muito obrigado pela atenção"])
def test_agradecimento_nao_pede_resposta(texto):
    assert regra.so_confirmou(texto)


@pytest.mark.parametrize("texto", ["sim", "quero", "não", "oi", "Bom dia", "boa noite", "ok?", "Obrigado, mas e o meu caso?", "ok 10h", "", None,
                                   "ok vou mandar a foto", "obrigado " * 12])
def test_resposta_de_verdade_continua_na_lista(texto):
    assert not regra.so_confirmou(texto)


def test_previa_da_ultima_mensagem():
    assert regra.previa("texto", "  oi \n tudo bem ", None) == "oi tudo bem"
    assert regra.previa("audio", None, "eu caí da escada") == "🎤 Áudio: eu caí da escada"
    assert regra.previa("audio", None, None) == "🎤 Áudio"
    assert regra.previa("imagem", "https://arquivo/foto.jpg", "texto lido da foto") == "📷 Foto"      # documento não aparece aqui
    assert regra.previa("documento", "meu laudo", None) == "📄 Documento: meu laudo"
    longa = regra.previa("texto", "a" * 500, None)
    assert len(longa) == 180 and longa.endswith("…")


def test_ajuda_no_contrato():
    assert regra.ajuda_no_contrato("falta_assinar", 1, []) == "A IA está acompanhando"
    assert "ajuda para assinar" in regra.ajuda_no_contrato("falta_assinar", 5, [])
    assert regra.ajuda_no_contrato("faltam_dados", 5, ["CPF"]) == "Peça o que falta: CPF"
    assert regra.ajuda_no_contrato("faltam_dados", 5, ["CPF", "CEP", "número da casa"]) == "Peça o que falta: CPF, CEP e número da casa"
    assert regra.ajuda_no_contrato("faltam_dados", 5, ["a", "b", "c", "d"]) == "Peça os 4 dados que faltam"
    assert regra.ajuda_no_contrato("faltam_dados", 5, []) == "Confira os dados e envie o contrato"
    assert regra.ajuda_no_contrato("faltam_dados", 1, ["CPF"]) == "A IA está pedindo os dados"
    # com a IA desligada ninguém está acompanhando: a mão é da equipe desde já
    assert "ajuda para assinar" in regra.ajuda_no_contrato("falta_assinar", 1, [], ia_ligada=False)
    assert regra.ajuda_no_contrato("faltam_dados", 1, ["CPF"], ia_ligada=False) == "Peça o que falta: CPF"
    # a equipe acabou de falar: é a vez do lead; no dia seguinte, sem resposta, volta a pedir a mão da equipe
    assert regra.ajuda_no_contrato("falta_assinar", 30, [], ia_ligada=False, equipe_h=0.1) == "Espere a resposta"
    assert not regra.contrato_parado(30, False, equipe_h=0.1) and regra.contrato_parado(30, False, equipe_h=25)
    assert "ajuda para assinar" in regra.ajuda_no_contrato("falta_assinar", 30, [], ia_ligada=False, equipe_h=25)


def test_contrato_que_nao_vale_mais_nao_pede_assinatura():
    assert regra.ajuda_no_contrato("falta_assinar", 30, [], cancelado=True) == "Faça outro contrato e envie"
    assert regra.ajuda_no_contrato("falta_assinar", 30, [], ia_ligada=False, equipe_h=1, cancelado=True) == "Espere a resposta"


def test_ate_quando_o_lead_pediu_para_esperar():
    oito_da_noite = datetime(2026, 12, 27, 23, 0, tzinfo=timezone.utc)          # 20h em Brasília: lá fora já é quase o dia seguinte
    ate = {h: regra.ate_quando(oito_da_noite + timedelta(hours=h), oito_da_noite) for h in (.7, 2, 4, 20, 48)}
    assert ate == {.7: "hoje às 20:42", 2: "hoje às 22:00", 4: "amanhã", 20: "amanhã", 48: "29/12"}


def test_onde_esta_quem_nao_e_da_lista():
    def onde(estado="ativo", motivo=None, fase="sdr", card=None, ultimo="ia", **x):
        return regra.onde_esta(estado, motivo, fase, card, ultimo, **x)

    assert onde() == "A IA respondeu" and onde(ultimo="lead") == "A IA está atendendo"
    assert onde(ultimo="humano") == "A equipe respondeu" == onde("pausado", "humano_assumiu", ultimo="humano")
    assert onde("pausado", "pediu_humano", ultimo="lead") == "Está com a equipe" == onde("pausado", "pediu_humano")
    assert onde(concluido=True) == "Parou de responder" == onde("encerrado", "sem_resposta_followup")
    assert onde("encerrado", "desqualificado:fim") == "Desqualificado" == onde(card="desqualificado") == onde(fase="desqualificado")
    assert onde(assinou=True) == "Contrato assinado" == onde("encerrado", "contrato_assinado", fase="assinado") == onde(card="assinado")
    assert onde(card="nao_assinou") == "Não assinou o contrato" and onde("encerrado", "outro") == "Conversa encerrada"


def test_resumo_do_caso_nao_mostra_dado_pessoal():
    resumo = regra.resumo_do_caso({"nome": "Fulano", "cpf": "52998224725", "email": "a@b.com", "cep": "01001000", "vinculo_na_data": "clt",
                                   "beneficiario_idade": 7, "_interno": "x", "chave_que_nao_existe": "y", "tem_advogado_no_caso": "nao"})
    texto = json.dumps(resumo, ensure_ascii=False).lower()
    for proibido in ("fulano", "52998224725", "a@b.com", "01001000", "chave_que_nao_existe"):
        assert proibido not in texto
    assert resumo and all(set(x) == {"rotulo", "valor"} and x["valor"] for x in resumo)


# ------------------------------------------------------------------ rotas
class Conta:
    """Um escritório de teste com agente em produção; cada lead nasce com as mensagens que o teste pedir."""

    def __init__(self, pool):
        self.pool, self.marca, self.etapas = pool, uuid.uuid4().hex[:6], {}

    async def criar(self, tipo_canal="nao_oficial", nome="Supervisão"):
        self.id = await self.pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"{nome} {self.marca}")
        self.canal = await self.pool.fetchval(
            "insert into agentesia_canais (id_escritorio, numero_normalizado, tipo) values ($1, $2, $3) returning id", self.id, self._numero(), tipo_canal)
        self.agente = await self.pool.fetchval(
            """insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, situacao, modo, config)
               values ($1, $2, 'Laura', 'catalogo', 'ativo', 'producao', $3::jsonb) returning id""",
            self.id, self.canal, json.dumps({"catalogo": {"slug": "bpc-loas-autismo-v2"}}))
        for ordem, codigo in enumerate(("sdr", "closer", "coleta_dados", "acompanhamento_assinatura", "desqualificado"), 1):
            self.etapas[codigo] = await self.pool.fetchval(
                "insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, $2, $3) returning id", self.agente, codigo, ordem)
        return self

    @staticmethod
    def _numero():
        return "5511" + str(uuid.uuid4().int)[:9]

    async def lead(self, nome, falas, *, motivo=None, etapa="sdr", estado=None, respondido=True, sessao=None):
        """falas = [(minutos atrás, autor, texto)], da mais antiga para a mais nova."""
        estado = estado or ("pausado" if motivo else "ativo")
        contato = await self.pool.fetchval(
            "insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, $2, $3) returning id",
            self.id, nome, self._numero())
        do_lead = [m for m, a, _t in falas if a == "lead"]
        da_ia = [m for m, a, _t in falas if a == "ia"]
        lead = await self.pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, estado, motivo_estado, id_sessao_helena,
                                            ultima_mensagem_lead_em, ultima_resposta_ia_em)
               values ($1, $2, $3, $4, $5, $6, $7, $8, now() - $9::int * interval '1 minute', now() - $10::int * interval '1 minute') returning id""",
            self.id, contato, self.canal, self.agente, self.etapas[etapa], estado, motivo, sessao or str(uuid.uuid4()),
            min(do_lead) if do_lead else None, min(da_ia) if da_ia else None)
        if respondido:
            await self.pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, iniciado_em) "
                                    "values ($1, $2, 'producao', 'respondido', now() - interval '40 days')", self.id, lead)
        for minutos, autor, texto in falas:
            await self.fala(lead, minutos, autor, texto)
        return str(lead)

    async def turno(self, lead, situacao, motivo):
        """Como terminou o turno que leu a última mensagem do lead."""
        turno = await self.pool.fetchval("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo) "
                                         "values ($1, $2::uuid, 'producao', $3, $4) returning id", self.id, lead, situacao, motivo)
        await self.pool.execute("update agentesia_mensagens set id_turno = $2 where id = (select id from agentesia_mensagens "
                                "where id_lead = $1::uuid and autor = 'lead' order by enviada_em desc limit 1)", lead, turno)

    async def fala(self, lead, minutos, autor, texto):
        await self.pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) "
                                "values ($1, $2::uuid, $3, 'texto', $4, now() - $5::int * interval '1 minute')", self.id, lead, autor, texto, minutos)

    async def contrato(self, lead, situacao, minutos=60, causa=None, versao=1):
        await self.pool.execute(
            """insert into agentesia_contratos (id_escritorio, id_lead, versao, situacao, causa_erro, dados, dados_hash, criado_em, gerado_em, link)
               values ($1, $2::uuid, $3, $4, $5, '{}'::jsonb, 'teste-' || $3::int, now() - $6::int * interval '1 minute',
                       case when $4 = 'gerado' then now() - $6::int * interval '1 minute' end, case when $4 = 'gerado' then 'https://exemplo/c' end)""",
            self.id, lead, versao, situacao, causa, minutos)

    async def evento(self, lead, tipo, minutos, **detalhe):
        """O que a IA anotou da conversa."""
        await self.pool.execute("insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, detalhe, criado_em) values "
                                "($1, $2::uuid, $3, 'info', 'cliente', $4::jsonb, now() - $5::int * interval '1 minute')",
                                self.id, lead, tipo, json.dumps(detalhe), minutos)

    async def card(self, lead, fase):
        """O card do lead no CRM, como a equipe deixou."""
        await self.pool.execute(
            """insert into agentesia_crm_espelho (id_escritorio, id_card_helena, id_painel_helena, etapa_titulo, fase, id_lead, atualizado_em_helena)
               values ($1, $2, 'painel', $3, $3, $4::uuid, now())""", self.id, str(uuid.uuid4()), fase, lead)

    async def plano(self, codigo):
        await self.pool.execute("""insert into agentesia_carteiras (id_escritorio, id_plano)
                                   values ($1::uuid, (select id from agentesia_planos where codigo = $2))
                                   on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", self.id, codigo)


@pytest.fixture(autouse=True)
def _sem_restos(monkeypatch):
    """O que foi lido da plataforma fica em memória: cada teste começa do zero, e nenhum vai à rede sem pedir."""
    monkeypatch.setenv("AGENTESIA_SUPERVISAO_NOVA", "0")
    monkeypatch.setattr(rotas_supervisao, "_conversas", {})
    monkeypatch.setattr(rotas_supervisao, "_proxima_rodada", {})
    monkeypatch.setattr(rotas_supervisao, "_atendendo", {})
    monkeypatch.setattr(rotas_supervisao, "_sem_lista", {})
    monkeypatch.setattr(rotas_supervisao, "_lista_provada", set())
    for nome in ("_avisados", "_avisos_em", "_avisos_ate", "_empurrado"):
        monkeypatch.setattr(rotas_supervisao, nome, {})
    monkeypatch.setattr(atendimento_helena, "_vistos", {})


async def _preparar(ambiente, **kwargs):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_supervisao.api)
    conta = await Conta(banco._pool).criar(**kwargs)
    await _entrar(cliente, email_admin, "senha-admin-123")
    return cliente, conta, {"x-escritorio": str(conta.id)}


async def _ver(cliente, h):
    """A resposta da tela, sem o que ficou em memória de uma leitura anterior."""
    r = await cliente.get("/api/supervisao", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


H, D = 60, 24 * 60


@pg
async def test_quem_entra_na_lista_e_em_que_ordem(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    # entram, já na ordem esperada
    contrato = await c.lead("Assinatura parada", [(9 * H, "ia", "o link é este"), (8 * H, "lead", "não consigo abrir")],
                            motivo="sinal:dificuldade_assinatura", etapa="acompanhamento_assinatura")
    ligacao = await c.lead("Ligação", [(7 * H, "lead", "me liga"), (6 * H, "ia", "vou avisar a equipe")], motivo="sinal:ligacao_telefonica")
    desligada = await c.lead("Desligada", [(4 * H, "humano", "oi"), (3 * H, "lead", "quero continuar"), (170, "lead", "tem alguém aí")],
                             motivo="desativada_pela_equipe")
    proposta = await c.lead("Proposta", [(5 * H, "ia", "vou chamar a equipe"), (2 * H, "lead", "e aí?")], motivo="pediu_humano", etapa="closer")
    ia_quieta = await c.lead("IA quieta", [(50, "ia", "qual a idade?"), (40, "lead", "7 anos")])
    atrasado = await c.lead("Atrasado", [(2 * D, "lead", "alguém?")], motivo="sinal:analise_humana")
    antigo = await c.lead("Antigo", [(9 * D, "lead", "oi")], motivo="pediu_humano")
    # não entram
    await c.lead("IA atendendo", [(30, "lead", "oi"), (29, "ia", "olá")])
    await c.lead("IA vai responder", [(30, "ia", "olá"), (3, "lead", "oi")])
    await c.lead("Equipe respondeu", [(3 * H, "lead", "me liga"), (2 * H, "humano", "liguei")], motivo="sinal:ligacao_telefonica")
    await c.lead("Só agradeceu", [(3 * H, "humano", "tudo certo?"), (2 * H, "lead", "Ok, obrigada")], motivo="humano_assumiu")
    await c.lead("Conversando agora", [(6, "humano", "pode falar"), (2, "lead", "então, eu caí")], motivo="humano_assumiu")
    await c.lead("IA falou e a equipe desligou", [(3 * H, "lead", "oi"), (2 * H, "ia", "olá")], motivo="desativada_pela_equipe")
    await c.lead("Desqualificado", [(2 * H, "lead", "e agora?")], motivo="pediu_humano", etapa="desqualificado")
    await c.lead("Encerrado", [(2 * H, "lead", "oi")], motivo="contrato_assinado", estado="encerrado")
    await c.lead("Muito antigo", [(40 * D, "lead", "oi")], motivo="pediu_humano")
    assinou = await c.lead("Assinou", [(2 * H, "lead", "assinei")], motivo="pediu_humano", etapa="acompanhamento_assinatura")
    await c.contrato(assinou, "assinado")

    r = await cliente.get("/api/supervisao", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [i["id"] for i in d["fila"]] == [contrato, ligacao, desligada, proposta, ia_quieta, atrasado], [(i["nome"], i["grupo"]) for i in d["fila"]]
    assert [i["id"] for i in d["antigos"]] == [antigo]
    assert [i["nome"] for i in d["equipe"]] == ["Equipe respondeu"] and d["equipe"][0]["espera_desde"] is None      # respondeu: muda de aba sozinho
    assert d["numeros"] == {"risco": 0, "perto": 1, "hoje": 4, "atrasado": 1, "antigo": 1, "encerrada": 0, "agora": 5, "esperando": 6, "equipe": 1,
                            "falta_assinar": 1, "faltam_dados": 0}
    por = {i["id"]: i for i in d["fila"]}
    assert por[ligacao]["fazer"] == "Ligue para o lead" and por[ligacao]["sem_resposta"] == 0       # a última fala foi da IA
    assert por[ligacao]["ultimo_texto"] == "me liga" and por[ligacao]["icone"] == "ligar"        # a fala do lead, não a da IA
    assert por[desligada]["sem_resposta"] == 2 and por[desligada]["ultimo_texto"] == "tem alguém aí"
    espera = datetime.now(timezone.utc) - datetime.fromisoformat(por[desligada]["espera_desde"])
    assert timedelta(hours=2, minutes=58) < espera < timedelta(hours=3, minutes=2)           # conta da 1ª mensagem sem resposta, não da última
    assert por[ia_quieta]["fazer"] == "Responda ao lead" and por[contrato]["grupo"] == "perto" and por[atrasado]["grupo"] == "atrasado"
    assert not any(k.startswith("_") for i in d["fila"] for k in i)


@pg
async def test_sinal_de_risco_a_vida_abre_a_lista(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    assinando = await c.lead("Assinando", [(2 * H, "lead", "não abre")], motivo="sinal:dificuldade_assinatura", etapa="acompanhamento_assinatura")
    esquecido = await c.lead("Ninguém falou", [(12 * D, "lead", "uma fala"), (12 * D - 1, "ia", "o CVV atende no 188")], motivo="sinal:analise_humana")
    cuidado = await c.lead("A equipe já cuidou", [(12 * D, "lead", "uma fala"), (11 * D, "humano", "estamos aqui"), (3 * H, "lead", "e o meu processo?")],
                           motivo="humano_assumiu")
    for lead in (esquecido, cuidado):
        await c.evento(lead, "risco_a_vida", 12 * D - 1)
    d = await _ver(cliente, h)
    assert [(i["id"], i["grupo"]) for i in d["fila"]] == [(esquecido, "risco"), (assinando, "perto"), (cuidado, "hoje")]
    assert d["fila"][0]["fazer"] == "Fale com o lead agora" and d["fila"][0]["ligar"] and d["fila"][0]["telefone"]
    assert d["fila"][2]["fazer"] == "Continue a conversa" and d["numeros"]["agora"] == d["numeros"]["esperando"] == 3

    # A IA seguiu a conversa, ou o caso foi desqualificado ou assinado: continua esperando uma pessoa, desde o sinal.
    seguiu = await c.lead("A IA seguiu", [(9 * H, "lead", "uma fala"), (8 * H, "ia", "o CVV atende no 188"), (20, "lead", "oi"), (19, "ia", "olá")])
    sem_direito = await c.lead("Sem direito", [(5 * H, "lead", "uma fala"), (4 * H, "ia", "até logo")], motivo="desqualificado:fim",
                               etapa="desqualificado", estado="encerrado")
    assinou = await c.lead("Assinou", [(3 * H, "lead", "uma fala"), (3 * H - 1, "ia", "o CVV atende no 188")], etapa="acompanhamento_assinatura")
    await c.contrato(assinou, "assinado")
    for lead, minutos in ((seguiu, 8 * H), (sem_direito, 5 * H - 1), (assinou, 3 * H - 1)):
        await c.evento(lead, "risco_a_vida", minutos)
    rotas_supervisao._CACHE.limpar()
    d = await _ver(cliente, h)
    assert [i["id"] for i in d["fila"] if i["grupo"] == "risco"] == [seguiu, sem_direito, assinou, esquecido]
    espera = datetime.now(timezone.utc) - datetime.fromisoformat(d["fila"][0]["espera_desde"])
    assert timedelta(hours=7, minutes=58) < espera < timedelta(hours=8, minutes=2)
    for lead in (seguiu, sem_direito, assinou):
        await c.fala(lead, 1, "humano", "estamos aqui")
    rotas_supervisao._CACHE.limpar()
    assert not {seguiu, sem_direito, assinou} & {i["id"] for i in (await _ver(cliente, h))["fila"]}

    # Resolvido por telefone: sai. Escreveu de novo: volta para o topo.
    assert (await cliente.post(f"/api/supervisao/{esquecido}/resolvido", headers=h)).status_code == 200
    assert esquecido not in [i["id"] for i in (await _ver(cliente, h))["fila"]]
    await c.fala(esquecido, 0, "lead", "oi")
    await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() + interval '1 second' where id = $1::uuid", esquecido)
    rotas_supervisao._CACHE.limpar()
    assert (await _ver(cliente, h))["fila"][0]["id"] == esquecido


@pg
async def test_ia_calada_por_escolha_ou_porque_nao_pode(ambiente):  # noqa: F811
    """Engano, despedida e conversa que a equipe conduz: ninguém espera. Sem saldo, janela fechada ou turno perdido: espera."""
    cliente, c, h = await _preparar(ambiente)
    espera = {}
    for nome, situacao, motivo, fica in (
            ("Ruído", "silencio", "so_ruido:figurinha", False), ("Despedida", "silencio", "despedida_ja_dada", False),
            ("Engano", "respondido", "engano", False), ("Equipe conduz", "silencio", "equipe_atendendo", False),
            ("Outro sistema", "descartado", "importado_n8n", False), ("Sem saldo", "silencio", "sem_saldo", True),
            ("Janela", "silencio", "janela_fechada", True), ("Sem texto", "silencio", "sem_prompt", True),
            ("Turno perdido", "descartado", "chegou_mensagem_nova", True), ("Não saiu", "erro", None, True)):
        lead = await c.lead(nome, [(50, "ia", "até logo"), (40, "lead", "certo, e agora")])
        await c.turno(lead, situacao, motivo)
        espera[lead] = fica
    assert {i["id"] for i in (await _ver(cliente, h))["fila"]} == {lead for lead, fica in espera.items() if fica}


@pg
async def test_lead_que_a_ia_nunca_respondeu_nao_passa_em_branco(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    novo = await c.lead("Nunca respondido", [(30, "lead", "olá, vi o anúncio")], respondido=False)
    desligado = await c.lead("Desligado antes", [(60, "lead", "olá")], respondido=False, motivo="desativada_pela_equipe")
    # O número do próprio escritório e o bloqueado no filtro não são leads, mesmo pausados ou nunca respondidos.
    da_casa = await c.lead("Recepção", [(60, "lead", "teste")], respondido=False)
    await c.pool.execute("update agentesia_contatos set telefone_normalizado = (select numero_normalizado from agentesia_canais where id = $2) "
                         "where id = (select id_contato from agentesia_leads where id = $1::uuid)", da_casa, c.canal)
    bloqueado = await c.lead("Fornecedor", [(60, "lead", "segue o boleto")], motivo="pediu_humano")
    numero = await c.pool.fetchval("select ct.telefone_normalizado from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato "
                                   "where l.id = $1::uuid", bloqueado)
    await c.pool.execute("""update agentesia_agentes set config = config || jsonb_build_object('filtro', jsonb_build_object('numeros_bloqueados', jsonb_build_array($2::text)))
                             where id = $1""", c.agente, f"({numero[2:4]}) {numero[4:]}")
    assert {i["id"] for i in (await _ver(cliente, h))["fila"]} == {novo, desligado}
    # Com o agente ainda em teste quem atende é outro sistema: a lista não fala de quem ele nunca respondeu.
    await c.pool.execute("update agentesia_agentes set modo = 'teste' where id = $1", c.agente)
    d = await _ver(cliente, h)
    assert d["fila"] == [] and d["ia_ligada"] is False


@pg
@pytest.mark.parametrize("como", ["conta", "agente"])
async def test_ia_desligada_quem_escreve_espera_a_equipe(ambiente, como):  # noqa: F811
    """Nada de "Tudo em dia" com a IA desligada: quem escreveu por último está esperando uma pessoa."""
    cliente, c, h = await _preparar(ambiente)
    escreveu = await c.lead("Escreveu", [(50, "ia", "qual a idade?"), (2, "lead", "7 anos")])
    novo = await c.lead("Chegou agora", [(1, "lead", "olá, vi o anúncio")], respondido=False)
    await c.lead("IA falou por último", [(50, "lead", "oi"), (49, "ia", "qual a idade?")])
    assinar = await c.lead("Link agora", [(70, "lead", "sim"), (60, "ia", "segue o link")], etapa="acompanhamento_assinatura")
    await c.contrato(assinar, "gerado", 60)
    d = await _ver(cliente, h)
    assert d["ia_ligada"] is True and d["fila"] == [] and d["contratos"][0]["fazer"] == "A IA está acompanhando"
    await c.pool.execute("update agentesia_escritorios set ia_desligada = true where id = $1" if como == "conta"
                         else "update agentesia_agentes set situacao = 'pausado' where id_escritorio = $1", c.id)
    d = await _ver(cliente, h)
    assert d["ia_ligada"] is False and [i["id"] for i in d["fila"]] == [escreveu, novo]
    assert d["fila"][0]["fazer"] == "Responda ao lead" and "desligada" in d["fila"][0]["porque"]
    assert "ajuda para assinar" in d["contratos"][0]["fazer"] and not d["contratos"][0]["ia_ligada"]       # ninguém está acompanhando


@pg
async def test_contato_salvo_como_cliente_ja_fechou(ambiente):  # noqa: F811
    """17/12: a equipe salvou o contato como "Cliente ...". A IA se desliga sozinha, mas a pessoa continua esperando resposta."""
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Cliente Joana Exemplo", [(3 * H, "lead", "como está meu processo?")], motivo="desativada_pela_equipe",
                        etapa="acompanhamento_assinatura")
    d = await _ver(cliente, h)
    assert [(i["id"], i["fazer"], i["grupo"]) for i in d["fila"]] == [(lead, "Responda sobre o processo", "hoje")]
    assert d["contratos"] == []


@pg
async def test_contrato_que_nao_saiu_vira_tarefa_da_equipe(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Contrato não saiu", [(70, "lead", "pode fazer"), (60, "ia", "vou preparar")], etapa="coleta_dados")
    await c.contrato(lead, "erro", 55, causa="modelo")
    passageiro = await c.lead("E-mail recusado", [(70, "lead", "pode fazer"), (60, "ia", "me confirma o e-mail?")], etapa="coleta_dados")
    await c.contrato(passageiro, "erro", 55, causa="email_recusado")
    fila = (await cliente.get("/api/supervisao", headers=h)).json()["fila"]
    assert [i["id"] for i in fila] == [lead] and fila[0]["fazer"] == "Faça o contrato e envie" and fila[0]["grupo"] == "perto"
    # A equipe falou depois: já está cuidando.
    await c.fala(lead, 20, "humano", "estou preparando o seu contrato")
    assert (await cliente.get("/api/supervisao", headers=h)).json()["fila"] == []


@pg
async def test_janela_do_numero_oficial_acabando_vem_primeiro(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente, tipo_canal="oficial")
    proposta = await c.lead("Proposta", [(3 * H, "lead", "e aí?")], motivo="pediu_humano", etapa="closer")
    acabando = await c.lead("Acabando", [(22 * H, "lead", "oi")], motivo="pediu_humano")
    fechada = await c.lead("Fechada", [(30 * H, "lead", "oi")], motivo="pediu_humano")
    fila = (await cliente.get("/api/supervisao", headers=h)).json()["fila"]
    assert [i["id"] for i in fila] == [acabando, proposta, fechada]
    assert [i["janela"] for i in fila] == ["fechando", "aberta", "fechada"] and fila[0]["janela_ate"]


@pg
async def test_ja_resolvi_desfazer_e_volta_se_o_lead_escrever(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Resolver", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")

    async def na_fila():
        return [i["id"] for i in (await cliente.get("/api/supervisao", headers=h)).json()["fila"]]

    assert await na_fila() == [lead]
    assert (await cliente.post(f"/api/supervisao/{lead}/resolvido", headers=h)).status_code == 200
    assert await na_fila() == []
    assert (await cliente.delete(f"/api/supervisao/{lead}/resolvido", headers=h)).status_code == 200
    assert await na_fila() == [lead]
    await cliente.post(f"/api/supervisao/{lead}/resolvido", headers=h)
    # Não mexe na conversa: a IA continua como estava.
    assert await c.pool.fetchval("select estado || ':' || motivo_estado from agentesia_leads where id = $1::uuid", lead) == "pausado:sinal:ligacao_telefonica"
    await c.fala(lead, 0, "lead", "ninguém me ligou")
    await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() + interval '1 second' where id = $1::uuid", lead)
    assert await na_fila() == [lead]
    # Fica no histórico quem marcou.
    assert await c.pool.fetchval("""select count(*) from agentesia_alteracoes where id_registro = $1::uuid and id_usuario is not null
                                      and acao in ('supervisao_resolvido', 'supervisao_reaberto')""", lead) == 3


@pg
async def test_ja_resolvi_e_a_ultima_palavra_da_equipe(ambiente):  # noqa: F811
    """Resolveu por telefone: o "ok, obrigada" de depois não devolve o lead, e a pergunta nova conta a espera a partir dela."""
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Por telefone", [(5 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    await cliente.post(f"/api/supervisao/{lead}/resolvido", headers=h)
    await c.pool.execute("update agentesia_alteracoes set criado_em = now() - interval '4 hours' where id_registro = $1::uuid", lead)
    d = await _ver(cliente, h)
    assert d["fila"] == [] and [r["id"] for r in d["resolvidos"]] == [lead] and d["resolvidos"][0]["resolvido_em"]

    async def escreveu(minutos, texto):
        await c.fala(lead, minutos, "lead", texto)
        await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() - $2::int * interval '1 minute' where id = $1::uuid", lead, minutos)
        return await _ver(cliente, h)

    d = await escreveu(3 * H, "Ok, obrigada")
    assert d["fila"] == [] and d["resolvidos"] == []
    d = await escreveu(2 * H, "e quando eu levo os papéis?")
    assert [(i["id"], i["sem_resposta"]) for i in d["fila"]] == [(lead, 2)]
    espera = datetime.now(timezone.utc) - datetime.fromisoformat(d["fila"][0]["espera_desde"])
    assert timedelta(hours=2, minutes=58) < espera < timedelta(hours=3, minutes=2)


@pg
async def test_ja_resolvi_vale_tambem_no_sino(ambiente):  # noqa: F811
    """Resolvido na lista sai de "Precisa de você" no sino; desfeito, volta. Nas duas leituras do sino (curta e cheia)."""
    cliente, c, h = await _preparar(ambiente)
    cliente._transport.app.include_router(rotas_central_notificacoes.api)
    lead = await c.lead("Ligar", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    await c.pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, criado_em)
                            values ($1, $2::uuid, 'sinal_ligacao_telefonica', 'aviso', 'lead', now() - interval '3 hours')""", c.id, lead)

    async def no_sino():
        return [[i["id_lead"] for i in (await cliente.get(f"/api/central-notificacoes?limite={n}", headers=h)).json()["precisam"]] for n in (1, 30)]

    assert await no_sino() == [[lead], [lead]]
    await cliente.post(f"/api/supervisao/{lead}/resolvido", headers=h)
    assert await no_sino() == [[], []]
    await cliente.delete(f"/api/supervisao/{lead}/resolvido", headers=h)
    assert await no_sino() == [[lead], [lead]]


@pg
async def test_contratos_que_ainda_nao_fecharam(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    recente = await c.lead("Link agora", [(70, "lead", "sim"), (60, "ia", "segue o link")], etapa="acompanhamento_assinatura")
    await c.contrato(recente, "gerado", 60)
    parado = await c.lead("Link de ontem", [(27 * H, "lead", "sim"), (26 * H, "ia", "segue o link")], etapa="acompanhamento_assinatura")
    await c.contrato(parado, "gerado", 26 * H)
    dados = await c.lead("Dados", [(2 * D, "lead", "vou ver o CPF"), (2 * D - 1, "ia", "combinado")], etapa="coleta_dados")
    assinado = await c.lead("Assinado", [(70, "lead", "assinei")], etapa="acompanhamento_assinatura")
    await c.contrato(assinado, "assinado")
    await c.lead("Proposta", [(70, "lead", "quanto custa"), (60, "ia", "é no final")], etapa="closer")
    velho = await c.lead("Link antigo", [(20 * D, "lead", "sim"), (20 * D, "ia", "segue o link")], etapa="closer")
    await c.contrato(velho, "gerado", 20 * D)
    # Está nas duas listas: diz a mesma coisa em "Fale agora" e em "Contratos", mesmo com o link de 1 hora atrás.
    travado = await c.lead("Travou", [(62, "ia", "segue o link"), (50, "lead", "não consigo assinar")], etapa="acompanhamento_assinatura",
                           motivo="sinal:dificuldade_assinatura")
    await c.contrato(travado, "gerado", 62)

    # O documento foi excluído no assinador: não há o que assinar.
    morto = await c.lead("Contrato excluído", [(5 * H, "ia", "segue o link"), (4 * H, "humano", "vou refazer")], etapa="acompanhamento_assinatura",
                         motivo="contrato_excluido")
    await c.contrato(morto, "cancelado", 5 * H)
    await c.pool.execute("update agentesia_mensagens set enviada_em = now() - interval '30 hours' where id_lead = $1::uuid and autor = 'humano'", morto)
    await c.pool.execute("update agentesia_mensagens set enviada_em = now() - interval '31 hours' where id_lead = $1::uuid and autor = 'ia'", morto)
    # A equipe falou há 20 minutos: não manda ela falar de novo.
    falado = await c.lead("Equipe falou", [(30 * H, "ia", "segue o link"), (20, "humano", "conseguiu abrir?")], etapa="acompanhamento_assinatura",
                          motivo="humano_assumiu")
    await c.contrato(falado, "gerado", 30 * H)

    d = (await cliente.get("/api/supervisao", headers=h)).json()
    por = {k["id"]: k for k in d["contratos"]}
    assert [i["id"] for i in d["fila"]] == [travado]
    assert falado not in por and [i["id"] for i in d["equipe"]] == [falado]
    assert por[travado]["na_fila"] and por[travado]["parado"] and por[travado]["fazer"] == d["fila"][0]["fazer"] == "Ajude a assinar o contrato"
    assert por[travado]["porque"] == d["fila"][0]["porque"] and "porque" not in por[recente]
    assert [k["id"] for k in d["contratos"]] == [travado, parado, morto, recente, dados]
    assert (por[morto]["fazer"], por[morto]["porque"]) == ("Faça outro contrato e envie", "O contrato enviado não vale mais")
    assert por[parado]["parado"] and "ajuda para assinar" in por[parado]["fazer"] and por[parado]["com_link"]
    assert not por[recente]["parado"] and por[recente]["fazer"] == "A IA está acompanhando"
    # o link para mandar de novo, nas duas listas; o do contrato cancelado não serve para nada
    assert por[parado]["link_contrato"] == d["fila"][0]["link_contrato"] == "https://exemplo/c"
    assert por[morto]["link_contrato"] is None and por[dados]["link_contrato"] is None
    assert por[dados]["situacao"] == "faltam_dados" and por[dados]["faltam"] and por[dados]["na_fila"] is False
    assert (d["numeros"]["falta_assinar"], d["numeros"]["faltam_dados"]) == (4, 1)


@pg
async def test_quem_pediu_para_esperar_ou_recusou_nao_e_cobrado(ambiente):  # noqa: F811
    """A IA não cobra quem pediu um tempo (dono, 27/12); a lista também não pode mandar a equipe cobrar."""
    cliente, c, h = await _preparar(ambiente)

    async def com_link(nome, tipo, horas_atras, **detalhe):
        lead = await c.lead(nome, [(30 * H, "ia", "segue o link"), (horas_atras * H, "lead", "um recado")], etapa="acompanhamento_assinatura")
        await c.fala(lead, horas_atras * H - 2, "ia", "combinado")
        await c.contrato(lead, "gerado", 30 * H)
        await c.evento(lead, tipo, horas_atras * H - 1, **detalhe)
        return lead

    async def ver():
        rotas_supervisao._CACHE.limpar()
        return {k["id"]: (k["fazer"], k.get("porque"), k["parado"]) for k in (await _ver(cliente, h))["contratos"]}
    espera, venceu = await com_link("Pediu um tempo", "pausa_temporaria", 5, horas=72), await com_link("Tempo venceu", "pausa_temporaria", 26, horas=20)
    desistiu, normal = await com_link("Não quer", "lead_recusou_seguir", 5, trecho="x"), await com_link("Normal", "outro_evento", 5)
    ajude = ("Ofereça ajuda para assinar", None, True)
    d = await ver()
    assert d[espera][0].startswith("Espere até ") and d[espera][1:] == ("Pediu um tempo", False)
    assert d[desistiu] == ("Decida se vale tentar de novo", "Disse que não quer seguir", True)
    assert d[venceu] == d[normal] == ajude

    # "Agora não quero, depois te chamo": as duas coisas na mesma mensagem. Primeiro espera; passou a hora, a equipe decide.
    depois = await com_link("Agora não", "lead_recusou_seguir", 5)
    await c.evento(depois, "pausa_temporaria", 5 * H - 1, horas=20)
    assert (await ver())[depois][1:] == ("Pediu um tempo", False)
    await c.pool.execute("update agentesia_eventos set detalhe = jsonb_build_object('horas', 2) where id_lead = $1::uuid and tipo = 'pausa_temporaria'", depois)
    assert (await ver())[depois] == d[desistiu]

    # "Obrigado" e um emoji não mudam nada. Com a IA desligada, quem pediu um tempo também não vira "Responda ao lead".
    for lead, texto in ((espera, "obrigado"), (desistiu, "\U0001F64F")):
        await c.fala(lead, 60, "lead", texto)
        await c.turno(lead, "silencio", "despedida_ja_dada")
        await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() - interval '60 minutes' where id = $1::uuid", lead)
    agora_ = await ver()
    assert agora_[espera][1:] == ("Pediu um tempo", False) and agora_[desistiu] == d[desistiu]
    await c.fala(espera, 50, "lead", "ok")
    await c.pool.execute("update agentesia_escritorios set ia_desligada = true where id = $1", c.id)
    assert (await ver())[espera][1:] == ("Pediu um tempo", False)
    assert espera not in [i["id"] for i in (await _ver(cliente, h))["fila"]]
    await c.pool.execute("update agentesia_escritorios set ia_desligada = false where id = $1", c.id)
    # o mesmo com a IA desativada só nesta conversa
    await c.pool.execute("update agentesia_leads set estado = 'pausado', motivo_estado = 'desativada_pela_equipe' where id = $1::uuid", espera)
    assert (await ver())[espera][1:] == ("Pediu um tempo", False)
    assert espera not in [i["id"] for i in (await _ver(cliente, h))["fila"]]
    await c.pool.execute("update agentesia_leads set estado = 'ativo', motivo_estado = null where id = $1::uuid", espera)

    # Voltar ao assunto acaba com a espera e com a recusa.
    for lead in (espera, desistiu):
        await c.fala(lead, 30, "lead", "consegui falar com a minha filha, pode mandar o link")
        await c.fala(lead, 29, "ia", "segue de novo")
        await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() - interval '30 minutes' where id = $1::uuid", lead)
    d = await ver()
    assert d[espera] == d[desistiu] == ajude


@pg
async def test_equipe_moveu_o_card_a_mao(ambiente):  # noqa: F811
    """O contrato feito pela equipe não passa pela IA: quem diz que falta assinar é o card (o Placar conta igual)."""
    cliente, c, h = await _preparar(ambiente)
    esperando = await c.lead("Equipe mandou", [(10 * D, "lead", "ok"), (9 * D, "humano", "enviei o contrato")], motivo="desativada_pela_equipe")
    await c.card(esperando, "assinatura")
    fazendo = await c.lead("Equipe fazendo", [(3 * D, "lead", "meus dados"), (2 * D, "humano", "vou fazer")], motivo="desativada_pela_equipe")
    await c.card(fazendo, "contratos")
    perguntou = await c.lead("Perguntou", [(5 * H, "humano", "enviei"), (4 * H, "lead", "onde eu clico?")], motivo="humano_assumiu")
    await c.card(perguntou, "assinatura")
    for nome, fase in (("Assinou no card", "assinado"), ("Não assinou", "nao_assinou"), ("Sem direito", "desqualificado")):
        fora = await c.lead(nome, [(4 * H, "lead", "e agora?")], motivo="humano_assumiu", etapa="acompanhamento_assinatura")
        await c.card(fora, fase)

    d = (await cliente.get("/api/supervisao", headers=h)).json()
    assert [(i["id"], i["grupo"], i["fase"]) for i in d["fila"]] == [(perguntou, "perto", "assinatura")]
    por = {k["id"]: k for k in d["contratos"]}
    assert {i: k["situacao"] for i, k in por.items()} == {esperando: "falta_assinar", perguntou: "falta_assinar", fazendo: "faltam_dados"}
    assert not por[esperando]["com_link"] and "ajuda para assinar" in por[esperando]["fazer"]
    # A IA não sabe o que a equipe já pediu: não manda pedir tudo de novo.
    assert por[fazendo]["faltam"] == [] and por[fazendo]["fazer"] == "Confira os dados e envie o contrato"
    caso = (await cliente.get(f"/api/supervisao/{perguntou}", headers=h)).json()
    assert caso["fase"] == "assinatura" and caso["faltam"] == ["assinatura do contrato"]


@pg
async def test_quem_ja_fechou_no_placar_sai_das_listas(ambiente, monkeypatch):  # noqa: F811
    """A mesma régua do Placar, pela base que ele mantém em memória. Mas quem só DISSE que assinou e está esperando uma pessoa
    continua na fila: às vezes a assinatura não completou."""
    from app.gestao import placar_base
    cliente, c, h = await _preparar(ambiente)
    hoje = {"assinado_em": datetime.now(timezone.utc)}
    situacoes = {"aberto": {}, "conversa": hoje, "card da equipe": {**hoje, "pelo_card_equipe": True}, "card": {**hoje, "pelo_card": True},
                 "conferido": {**hoje, "pelo_conferido": True}, "pelo sistema": {**hoje, "pelo_contrato": True},
                 "desqualificado": {"desq": True}, "não assinou": {"nao_assinou": True}}
    leads = {nome: await c.lead(nome, [(4 * H, "lead", "e agora?")], motivo="humano_assumiu", etapa="acompanhamento_assinatura") for nome in situacoes}
    base = placar_base.BasePlacar()
    monkeypatch.setattr(placar_base, "_BASE", base)

    async def nas_listas():
        d = await _ver(cliente, h)
        nome = {lead: n for n, lead in leads.items()}
        return {nome[i["id"]] for i in d["fila"]}, {nome[k["id"]] for k in d["contratos"]}, {nome[k["id"]]: k for k in d["contratos"]}

    base.leads = {leads[n]: {"assinado_em": None, "desq": False, "nao_assinou": False, **x} for n, x in situacoes.items()}
    assert (await nas_listas())[:2] == (set(leads), set(leads))  # a base ainda não foi lida: vale o banco
    base.pronto = True
    fila, contratos, _ = await nas_listas()
    assert fila == {"aberto", "conversa", "card da equipe"} and contratos == {"aberto", "conversa"}
    # Fora da fila (a equipe já respondeu ontem), o contrato pede a conferência em vez de "ajude a assinar".
    await c.fala(leads["conversa"], 30 * H, "humano", "vou ver")
    await c.pool.execute("delete from agentesia_mensagens where id_lead = $1::uuid and autor = 'lead'", leads["conversa"])
    fila, _, por = await nas_listas()
    assert "conversa" not in fila and (por["conversa"]["fazer"], por["conversa"]["porque"]) == ("Confira se a assinatura saiu", "Disse que já assinou")


@pg
async def test_o_que_ja_sabemos_do_caso(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Caso", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    for chave, valor in (("beneficiario_idade", 7), ("cpf", "52998224725")):
        await c.pool.execute("insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, fonte) values ($1, $2::uuid, $3, $4::jsonb, 'extrator')",
                             c.id, lead, chave, json.dumps(valor))
    d = (await cliente.get(f"/api/supervisao/{lead}", headers=h)).json()
    assert d["sabemos"] and "52998224725" not in json.dumps(d) and "se já tem advogado" in d["faltam"]
    outra = await Conta(c.pool).criar(nome="Outra")
    assert (await cliente.get(f"/api/supervisao/{lead}", headers={"x-escritorio": str(outra.id)})).status_code == 404
    assert (await cliente.post(f"/api/supervisao/{lead}/resolvido", headers={"x-escritorio": str(outra.id)})).status_code == 404
    assert (await cliente.get("/api/supervisao/nao-e-id", headers=h)).status_code == 404
    assert (await cliente.get("/api/supervisao", headers={"x-escritorio": str(outra.id)})).json()["fila"] == []


@pg
async def test_busca_diz_onde_o_lead_esta(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    jose = await c.lead("José Exemplo", [(30, "lead", "oi"), (29, "ia", "olá")])
    joana = await c.lead("Joana Exemplo", [(3 * H, "lead", "me liga"), (2 * H, "humano", "liguei")], motivo="sinal:ligacao_telefonica")
    assinou = await c.lead("Josefa Exemplo", [(4 * H, "lead", "assinei")], etapa="acompanhamento_assinatura")
    await c.contrato(assinou, "assinado")
    outra = await Conta(c.pool).criar(nome="Outra")
    await outra.lead("José de Outra Conta", [(30, "lead", "oi")])
    telefone = await c.pool.fetchval("select ct.telefone_normalizado from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato "
                                     "where l.id = $1::uuid", joana)

    async def buscar(q):
        r = await cliente.get("/api/supervisao/busca", params={"q": q}, headers=h)
        assert r.status_code == 200, r.text
        return [(x["id"], x["situacao"]) for x in r.json()["leads"]]

    assert await buscar("jose") == [(jose, "A IA respondeu"), (assinou, "Contrato assinado")]      # sem acento, só desta conta
    assert await buscar("JOANA ex") == [(joana, "A equipe respondeu")] == await buscar(telefone[-8:])
    assert await buscar("j") == [] == await buscar("%%") == await buscar("ninguém com esse nome")
    await c.plano("pro_plus")                                    # plano sem o Ao vivo: a tela nova não existe, nem a busca
    assert (await cliente.get("/api/supervisao/busca", params={"q": "jose"}, headers=h)).status_code == 404


@pg
async def test_atendente_de_outra_conta_nao_ve_nem_mexe(ambiente, monkeypatch):  # noqa: F811
    from app.gestao.seguranca import gerar_hash
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Lead", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    outra = await Conta(c.pool).criar(nome="Outra")
    await outra.plano("master")
    monkeypatch.setenv("AGENTESIA_SUPERVISAO_NOVA", "1")
    email = f"atendente-{c.marca}@exemplo.com"
    await c.pool.execute("insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio) values ($1, 'Atendente', $2, 'atendente', $3)",
                         email, gerar_hash("senha-atendente-123"), outra.id)
    await _entrar(cliente, email, "senha-atendente-123")
    assert (await _ver(cliente, h))["fila"] == []                # o cabeçalho de outra conta não vale para quem é do escritório
    assert (await cliente.get(f"/api/supervisao/{lead}", headers=h)).status_code == 404
    for metodo in ("POST", "DELETE"):
        assert (await cliente.request(metodo, f"/api/supervisao/{lead}/resolvido", headers=h)).status_code == 404


@pg
async def test_cliente_so_ve_a_versao_nova_depois_da_liberacao(ambiente, monkeypatch):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Lead", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    await c.plano("master")
    visao = {**h, "x-visao": "gestor"}

    async def ver(cabecalho):
        return (await cliente.get("/api/supervisao/versao", headers=cabecalho)).json()

    # Sem liberação: a equipe LawChat pode abrir, e a tela que abre sozinha continua a de hoje.
    assert await ver(h) == {"disponivel": True, "padrao": "atual"}
    assert await ver(visao) == {"disponivel": False, "padrao": "atual"}
    assert (await cliente.get("/api/supervisao", headers=visao)).status_code == 404
    assert (await cliente.post(f"/api/supervisao/{lead}/resolvido", headers=visao)).status_code == 404

    # Piloto numa conta só.
    await c.pool.execute("update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || '{\"supervisao\": \"nova\"}' where id = $1", c.id)
    assert await ver(visao) == {"disponivel": True, "padrao": "nova"}
    assert len((await cliente.get("/api/supervisao", headers=visao)).json()["fila"]) == 1

    # Todas as contas, segurando uma na tela de antes.
    await c.pool.execute("update agentesia_escritorios set config = config - 'supervisao' where id = $1", c.id)
    monkeypatch.delenv("AGENTESIA_SUPERVISAO_NOVA")                 # sem a variável: liberada
    assert await ver(visao) == {"disponivel": True, "padrao": "nova"}
    await c.pool.execute("update agentesia_escritorios set config = config || '{\"supervisao\": \"atual\"}' where id = $1", c.id)
    assert await ver(visao) == {"disponivel": False, "padrao": "atual"}

    # Plano sem o Ao vivo: continua a tela de hoje (com o aviso do plano), mesmo com a liberação geral.
    await c.pool.execute("update agentesia_escritorios set config = config - 'supervisao' where id = $1", c.id)
    await c.plano("pro_plus")
    assert await ver(h) == {"disponivel": False, "padrao": "atual"}
    assert (await cliente.get("/api/supervisao", headers=h)).status_code == 404


async def _esperar_conferencia():
    for tarefa in list(rotas_supervisao._tarefas):
        await tarefa
    await asyncio.sleep(0)


@pg
async def test_conversa_encerrada_na_plataforma_e_quem_esta_atendendo(ambiente, monkeypatch):  # noqa: F811
    from app import conclusao
    from app.canal import helena_conta
    from app.gestao.seguranca import gerar_hash
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_supervisao.api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    criado = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Com plataforma", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()
    c = Conta(banco._pool)
    modelo = await c.criar()
    novo = uuid.UUID(criado["escritorio"]["id"])
    for tabela in ("agentesia_canais", "agentesia_agentes"):
        await c.pool.execute(f"update {tabela} set id_escritorio = $1 where id_escritorio = $2", novo, modelo.id)
    c.id = novo
    h = {"x-escritorio": str(novo)}
    paula, email_paula = str(uuid.uuid4()), f"paula-{uuid.uuid4().hex[:6]}@exemplo.com"
    await c.pool.execute("insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio, id_usuario_helena) values ($1, 'Paula', $4, 'atendente', $2, $3)",
                         email_paula, novo, paula, gerar_hash("senha-paula-123"))
    encerrada, com_paula, sem_ninguem, do_sistema = (str(uuid.uuid4()) for _ in range(4))
    a = await c.lead("Encerrada", [(5 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica", sessao=encerrada)
    b = await c.lead("Com a Paula", [(4 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica", sessao=com_paula)
    s = await c.lead("Sem ninguém", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica", sessao=sem_ninguem)
    # O contrato não saiu, o lead parou de falar e o próprio sistema concluiu a conversa em 24 h: a tarefa continua da equipe.
    k = await c.lead("Contrato não saiu", [(27 * H, "lead", "pode fazer"), (26 * H, "ia", "vou preparar")], etapa="coleta_dados", sessao=do_sistema)
    await c.contrato(k, "erro", 26 * H, causa="modelo")
    await c.evento(k, conclusao.EVENTO, 2 * H)
    k_ia = await c.lead("IA e a Paula", [(50, "lead", "oi"), (49, "ia", "olá")], sessao="sessao-da-ia")
    lidas, pegas = [], {com_paula: paula, "sessao-da-ia": paula, "de-um-cliente-antigo": paula}

    async def em_atendimento(self):
        return dict(pegas), True

    monkeypatch.setattr(helena_conta.HelenaConta, "em_atendimento", em_atendimento)

    async def sessao_completa(self, id_sessao):
        lidas.append(id_sessao)
        return {"id": id_sessao, "status": "COMPLETED" if id_sessao in (encerrada, do_sistema) else "IN_PROGRESS",
                "id_usuario": paula if id_sessao == com_paula else None}

    monkeypatch.setattr(helena_conta.HelenaConta, "sessao_completa", sessao_completa)

    # O resumo do grupo sai sem ninguém com a tela aberta: confere na hora e não cobra quem a Paula assumiu nem o que foi encerrado.
    from app.gestao import resumo_da_fila as rf
    texto = await rf.preparar(cliente._transport.app, str(novo))
    assert "*Sem ninguém*" in texto and sem_ninguem in texto and "*Contrato não saiu*" in texto and "Paula" not in texto and "Encerrada" not in texto
    for memoria in (lidas, rotas_supervisao._conversas, rotas_supervisao._atendendo, rotas_supervisao._lista_provada, rotas_supervisao._proxima_rodada):
        memoria.clear()
    await c.pool.execute("delete from agentesia_log_plataforma where id_escritorio = $1::uuid", str(c.id))

    # A 1ª leitura sai só com o banco; a conferência acontece por trás (uma só, mesmo com várias telas abertas) e aparece na próxima.
    d, _ = await asyncio.gather(_ver(cliente, h), _ver(cliente, h))
    assert [i["id"] for i in d["fila"]] == [k, a, b, s] and d["numeros"]["encerrada"] == 0
    await _esperar_conferencia()
    assert sorted(lidas) == sorted([encerrada, com_paula, sem_ninguem, do_sistema])
    rotas_supervisao._CACHE.limpar()
    d = await _ver(cliente, h)
    por = {i["id"]: i for i in d["fila"]}
    # Quem a Paula assumiu saiu de "Fale agora" e foi para "Com a equipe": primeiro quem espera resposta dela.
    assert [i["id"] for i in d["equipe"]] == [b, k_ia] and b not in por
    com = {i["id"]: i for i in d["equipe"]}
    assert com[b]["atendente"] == "Paula" and com[b]["espera_desde"] and not com[b]["com_voce"] and com[k_ia]["espera_desde"] is None
    assert por[a]["grupo"] == "encerrada"
    assert por[s]["atendente"] is None and not por[s]["alguem_pegou"]
    assert por[k]["grupo"] == "perto" and por[k]["fazer"] == "Faça o contrato e envie"
    assert (d["numeros"]["encerrada"], d["numeros"]["esperando"], d["numeros"]["agora"]) == (1, 2, 2)
    # A leitura que deu certo fica no log uma vez, para saber de fora que ela funciona.
    assert await c.pool.fetchval("select count(*) from agentesia_log_plataforma where funcao = 'supervisao.em_atendimento' and status = 'ok' and id_escritorio = $1::uuid", str(c.id)) == 1
    # Não lê de novo a cada atualização da tela.
    rotas_supervisao._proxima_rodada.clear()
    await cliente.get("/api/supervisao", headers=h)
    await _esperar_conferencia()
    assert len(lidas) == 4

    # O lead escreveu depois de encerrada: volta para a lista na hora, sem esperar a próxima leitura.
    await c.fala(a, 0, "lead", "oi, ninguém ligou")
    await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() + interval '1 second' where id = $1::uuid", a)
    por = {i["id"]: i for i in (await cliente.get("/api/supervisao", headers=h)).json()["fila"]}
    assert por[a]["grupo"] == "hoje"

    # A própria Paula abre a tela: a conversa dela aparece como dela.
    monkeypatch.setenv("AGENTESIA_SUPERVISAO_NOVA", "1")
    await _entrar(cliente, email_paula, "senha-paula-123")
    d = await _ver(cliente, {})
    assert {i["id"]: i["com_voce"] for i in d["equipe"]} == {b: True, k_ia: True} and all(not i.get("com_voce") for i in d["fila"])

    # A Paula abre outra conversa por aqui e assume: a lista anda na hora, sem esperar a próxima rodada.
    pegas[sem_ninguem] = paula
    async def assumiu(self, id_sessao):  # noqa: E306
        return {"id": id_sessao, "status": "IN_PROGRESS", "id_usuario": paula}
    monkeypatch.setattr(helena_conta.HelenaConta, "sessao_completa", assumiu)
    rotas_supervisao._conversas.pop(sem_ninguem)
    d = (await cliente.get(f"/api/supervisao?aberto={s}")).json()
    assert s in [i["id"] for i in d["equipe"]] and s not in [i["id"] for i in d["fila"]]
    await _esperar_conferencia()


def test_conferencia_le_primeiro_quem_nunca_foi_lido(monkeypatch):
    velha, nova, vencida = AGORA - timedelta(hours=3), AGORA - timedelta(minutes=2), AGORA - timedelta(hours=1)
    monkeypatch.setattr(rotas_supervisao, "_conversas", {"velha": (velha, False, None), "nova": (nova, False, None), "vencida": (vencida, False, None),
                                                        "escreveu": (nova, True, None)})
    fila = [{"_sessao": s, "grupo": g, "_lead_em": em} for s, g, em in (
        ("vencida", "hoje", None), ("nova", "hoje", None), ("nunca 1", "hoje", None), ("velha", "hoje", None), (None, "hoje", None),
        ("nunca 2", "atrasado", None), ("de antes", "antigo", None), ("escreveu", "hoje", AGORA))]
    assert rotas_supervisao._a_conferir(fila, AGORA) == ["nunca 1", "nunca 2", "velha", "vencida", "escreveu"]


@pg
async def test_plataforma_fora_do_ar_nao_derruba_a_lista(ambiente, monkeypatch):  # noqa: F811
    from app.canal import helena_conta
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_supervisao.api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    criado = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Fora do ar", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()
    c = Conta(banco._pool)
    await c.criar()
    novo = uuid.UUID(criado["escritorio"]["id"])
    for tabela in ("agentesia_canais", "agentesia_agentes"):
        await c.pool.execute(f"update {tabela} set id_escritorio = $1 where id_escritorio = $2", novo, c.id)
    c.id = novo
    for n in range(6):
        await c.lead(f"Lead {n}", [((n + 1) * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    vezes = []

    async def sessao_completa(self, id_sessao):
        vezes.append(id_sessao)
        raise helena_conta.ErroHelenaApi("limite", "429", 429)

    monkeypatch.setattr(helena_conta.HelenaConta, "sessao_completa", sessao_completa)
    h = {"x-escritorio": str(novo)}
    for _ in range(3):
        d = (await cliente.get("/api/supervisao", headers=h)).json()
        await _esperar_conferencia()
        assert d["numeros"]["esperando"] == 6
    # Parou nas primeiras recusas (3 ao mesmo tempo) e não insistiu nas outras atualizações.
    assert len(vezes) <= rotas_supervisao.JUNTOS


# ------------------------------------------------------------------ 28/12: lembrar depois, deixar com a IA, resumo no grupo, tempo da equipe
def test_a_ia_so_retoma_o_que_nao_pede_uma_pessoa():
    ha = lambda h: AGORA - timedelta(hours=h)  # noqa: E731
    for motivo in ("humano_assumiu", "desativada_pela_equipe", "sinal:muitas_objecoes", "", None):
        assert regra.ia_pode_retomar(motivo, ha(2), AGORA), motivo
    for motivo in (regra.RISCO, "pediu_humano", "sinal:ligacao_telefonica", "sinal:muitas_objecoes,ligacao_telefonica", "sinal:contrato_manual",
                   "sinal:nao_sabe_ler", "contrato_falhou", "lead_suspeito", "motivo_novo"):
        assert not regra.ia_pode_retomar(motivo, ha(2), AGORA), motivo
    assert not regra.ia_pode_retomar("humano_assumiu", ha(25), AGORA) and not regra.ia_pode_retomar("humano_assumiu", None, AGORA)


def test_quando_lembrar():
    assert regra.lembrar_ate("1h", AGORA) == AGORA + timedelta(hours=1) and regra.lembrar_ate("3h", AGORA) == AGORA + timedelta(hours=3)
    assert regra.lembrar_ate("amanha", AGORA) == datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)      # 9 h de Brasília
    assert regra.lembrar_ate("outro", AGORA) is None


def _item(n, grupo, horas=2, nome=None):
    return {"id": str(n), "grupo": grupo, "nome": nome or f"Pessoa {n}", "telefone": "5511900001234", "fazer": "Ligue para o lead",
            "porque": "Pediu uma ligação", "espera_desde": (AGORA - timedelta(hours=horas)).isoformat()}


def test_texto_do_resumo_da_fila():
    from app.gestao.resumo_da_fila import montar
    com_link = {**_item(1, "risco", nome="Ana *x*"), "_sessao": "sessao-1"}
    texto = montar([com_link, *(_item(n, "hoje") for n in range(2, 12)), _item(12, "atrasado", 30)], {}, AGORA)
    assert texto.startswith("🚨 *Leads que precisam de atenção e ninguém da equipe entrou em ação*\n")
    assert "1. *Ana x* (Pediu uma ligação, espera há 2 h)\nhttps://advmidia.wts.chat/redirect?type=SESSION&id=sessao-1\n" in texto
    assert "10. *Pessoa 10*" in texto and "Pessoa 11" not in texto and "E mais 2 na aba" in texto
    assert "espera há 1 dia" in montar([_item(1, "atrasado", 30)], None, AGORA)
    # alguém assumiu, alguém falou hoje, encerrada ou antiga: não é cobrada
    fora = [{**_item(1, "hoje"), "alguem_pegou": True}, {**_item(2, "perto"), "_equipe_em": AGORA - timedelta(hours=3)},
            _item(3, "encerrada"), _item(4, "antigo", 200)]
    assert montar(fora, {}, AGORA) is None and montar([], {}, AGORA) is None
    assert "Pessoa 5" in montar([*fora, {**_item(5, "hoje"), "_equipe_em": AGORA - timedelta(days=3)}], {}, AGORA)
    assert "Lead com final 1234" in montar([_item(1, "hoje", nome="Sem nome")], {}, AGORA)


def test_tempo_da_equipe_so_corre_no_horario_comercial():
    from app.gestao.placar_calculo import BRASILIA
    from app.gestao.rotas_resposta_equipe import minutos_uteis, resumir
    em = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=BRASILIA)  # noqa: E731
    assert minutos_uteis(em(28, 9), em(28, 9, 30)) == 30
    assert minutos_uteis(em(24, 17, 30), em(28, 8, 15)) == 30 + 600 + 15             # quinta, sexta inteira e segunda cedo
    assert minutos_uteis(em(26, 10), em(27, 20)) == 0                                # fim de semana
    linha = lambda chamou, respondeu, assinou=False, esc="a": {"escritorio": esc, "nome": esc, "em": chamou, "respondeu": respondeu, "assinou": assinou}  # noqa: E731
    r = resumir([linha(em(28, 9), em(28, 9, 20), True), linha(em(22, 9), em(24, 9)), linha(em(22, 9), None), linha(em(28, 11), None)], em(28, 12))
    assert (r["leads"], r["no_prazo"], r["respondidos"], r["nunca"]) == (3, 1, 2, 1)
    assert {f["faixa"]: f["n"] for f in r["faixas"]} == {"1h": 1, "4h": 0, "24h": 0, "depois": 1, "nunca": 1}
    assert r["assinou_respondido_pct"] == 50.0 and r["assinou_nunca_pct"] == 0.0
    assert resumir([], em(28, 12))["respondidos_pct"] is None


@pg
async def test_lembrar_depois_sai_e_volta(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Depois", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    r = await cliente.post(f"/api/supervisao/{lead}/lembrar", headers=h, json={"quando": "3h"})
    assert r.status_code == 200 and r.json()["lembrar_ate"]
    d = await _ver(cliente, h)
    assert d["fila"] == [] and [i["id"] for i in d["lembrados"]] == [lead]
    # "Voltar agora"
    assert (await cliente.delete(f"/api/supervisao/{lead}/resolvido", headers=h)).status_code == 200
    d = await _ver(cliente, h)
    assert [i["id"] for i in d["fila"]] == [lead] and d["lembrados"] == [] and not d["fila"][0]["lembrete"]
    # a hora chegou: volta sozinho, com o aviso
    await cliente.post(f"/api/supervisao/{lead}/lembrar", headers=h, json={"quando": "1h"})
    await c.pool.execute("""update agentesia_alteracoes set depois = jsonb_build_object('ate', now() - interval '1 minute')
                             where id_registro = $1::uuid and acao = 'supervisao_lembrar'""", lead)
    d = await _ver(cliente, h)
    assert [(i["id"], i["lembrete"]) for i in d["fila"]] == [(lead, True)]
    # escreveu antes da hora: volta na mesma hora
    await cliente.post(f"/api/supervisao/{lead}/lembrar", headers=h, json={"quando": "amanha"})
    assert (await _ver(cliente, h))["fila"] == []
    await c.fala(lead, 0, "lead", "ninguém me ligou")
    await c.pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() + interval '1 second' where id = $1::uuid", lead)
    assert [i["id"] for i in (await _ver(cliente, h))["fila"]] == [lead]
    assert (await cliente.post(f"/api/supervisao/{lead}/lembrar", headers=h, json={"quando": "nunca"})).status_code == 422


@pg
async def test_risco_nao_fica_para_depois(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    lead = await c.lead("Risco", [(2 * H, "lead", "não aguento mais")], motivo="pediu_humano")
    await c.evento(lead, "risco_a_vida", 2 * H)
    await cliente.post(f"/api/supervisao/{lead}/lembrar", headers=h, json={"quando": "3h"})
    d = await _ver(cliente, h)
    assert [(i["id"], i["grupo"], i["ia_pode"]) for i in d["fila"]] == [(lead, "risco", False)] and d["lembrados"] == []


@pg
async def test_deixar_com_a_ia(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    pode = await c.lead("Pode", [(3 * H, "humano", "oi"), (2 * H, "lead", "e aí?")], motivo="humano_assumiu")
    nao = await c.lead("Não pode", [(2 * H, "lead", "quero falar com gente")], motivo="pediu_humano")
    assert {i["id"]: i["ia_pode"] for i in (await _ver(cliente, h))["fila"]} == {pode: True, nao: False}
    assert (await cliente.post(f"/api/supervisao/{nao}/ia", headers=h)).status_code == 409
    assert (await cliente.post(f"/api/supervisao/{pode}/ia", headers=h)).status_code == 200
    estado = lambda i: c.pool.fetchval("select estado from agentesia_leads where id = $1::uuid", i)  # noqa: E731
    assert await estado(pode) == "ativo" and await estado(nao) == "pausado"
    assert [i["id"] for i in (await _ver(cliente, h))["fila"]] == [nao]


@pg
async def test_resumo_da_fila_no_grupo(ambiente):  # noqa: F811
    from app.gestao import resumo_da_fila as rf
    cliente, c, h = await _preparar(ambiente)
    app = cliente._transport.app
    app.include_router(rf.api)
    await c.lead("Espera", [(2 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica")
    segunda = datetime(2026, 12, 28, 12, 10, tzinfo=timezone.utc)                    # 9h10 em Brasília
    chave = f"{c.id}:{rf.EVENTO}:2026-12-28"
    acoes = lambda: c.pool.fetch("select situacao, dados from agentesia_acoes where id_escritorio = $1 and dados->>'evento' = $2", c.id, rf.EVENTO)  # noqa: E731
    url = f"/api/admin/resumo-fila/{c.id}"
    # nasce desligado, e sem grupo não liga
    await rf.enviar_devidos(app, segunda)
    assert await acoes() == []
    assert (await cliente.put(url, headers=h, json={"ligado": True, "hora": 9})).status_code == 400
    await c.pool.execute("insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome, ativo) values ($1, 'grupo-de-teste', 'Alertas', true)", c.id)
    await rf.enviar_devidos(app, segunda)
    assert await acoes() == []                                                       # ter grupo não basta
    assert (await cliente.put(url, headers=h, json={"ligado": True, "hora": 9})).json() == {"ligado": True, "hora": 9}
    assert "Pediu uma ligação" in (await cliente.get(url + "/previa", headers=h)).json()["texto"]
    assert await acoes() == []                                                       # ver o texto não manda nada
    await rf.enviar_devidos(app, segunda - timedelta(hours=1))                    # ainda não deu a hora
    await rf.enviar_devidos(app, segunda + timedelta(hours=5))                    # passou muito da hora
    assert await acoes() == []
    await rf.enviar_devidos(app, segunda)
    await rf.enviar_devidos(app, segunda + timedelta(minutes=1))                  # uma vez por dia
    feitas = await acoes()
    assert len(feitas) == 1 and feitas[0]["situacao"] == "pendente"
    dados = json.loads(feitas[0]["dados"])
    assert dados["via"] == "grupo" and dados["grupo"] == "grupo-de-teste" and "*Espera*" in dados["texto"]
    assert await c.pool.fetchval("select count(*) from agentesia_acoes where chave_unica = $1", chave) == 1
    conta = next(x for x in (await cliente.get("/api/admin/resumo-fila", headers=h)).json() if x["id"] == str(c.id))
    assert conta["ligado"] and conta["grupo"] == "Alertas" and conta["ultimo"]["situacao"] == "pendente"
    assert (await cliente.put(url, headers=h, json={"ligado": False, "hora": 9})).status_code == 200
    await rf.enviar_devidos(app, segunda + timedelta(days=1))
    assert len(await acoes()) == 1
    await cliente.put(url, headers=h, json={"ligado": True, "hora": 9})
    await rf.enviar_devidos(app, segunda + timedelta(days=5))                        # sábado também sai
    assert len(await acoes()) == 2


@pg
async def test_consulta_do_tempo_da_equipe(ambiente):  # noqa: F811
    from app.gestao.rotas_resposta_equipe import _SQL
    _cliente, c, _h = await _preparar(ambiente)
    lead = await c.lead("Chamado", [(5 * H, "humano", "antes"), (3 * H, "lead", "me liga"), (1 * H, "humano", "liguei")], motivo="pediu_humano")
    mudo = await c.lead("Sem resposta", [(3 * H, "lead", "me liga")], motivo="pediu_humano")
    for i in (lead, mudo):
        await c.pool.execute("insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, situacao, criado_em) values "
                             "($1, $2::uuid, 'etiquetar', $3, '{}'::jsonb, 'feita', now() - interval '2 hours')", c.id, i, f"{i}:ia:pausa:t:etiqueta")
    agora = datetime.now(timezone.utc)
    linhas = {str(r["id_lead"]): r for r in await c.pool.fetch(_SQL, agora - timedelta(days=1), agora, str(c.id))}
    assert set(linhas) == {lead, mudo} and linhas[mudo]["respondeu"] is None
    assert timedelta(minutes=59) < linhas[lead]["respondeu"] - linhas[lead]["em"] < timedelta(minutes=61)


@pg
async def test_ultimas_mensagens_para_abrir_na_hora(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    a = await c.lead("Com conversa", [(30 - n, "lead" if n % 2 else "ia", f"fala {n}") for n in range(25)], sessao="sessao-1")
    outra = await Conta(c.pool).criar(nome="Outra")
    de_fora = await outra.lead("De fora", [(5, "lead", "segredo")])
    r = await cliente.post("/api/supervisao/conversas", headers=h, json={"ids": [a, de_fora, "nao-e-id"]})
    assert r.status_code == 200, r.text
    d = r.json()["conversas"]
    assert list(d) == [a] and d[a]["sessao"] == "sessao-1"                       # lead de outra conta nunca vem
    assert [m["texto"] for m in d[a]["mensagens"]] == [f"fala {n}" for n in range(5, 25)]
    r = await cliente.post("/api/supervisao/conversas", headers=h, json={"ids": [a, de_fora, "nao-e-id"], "so_endereco": True})
    assert r.json() == {"conversas": {a: {"sessao": "sessao-1"}}}


async def test_lista_de_quem_esta_atendendo_confere_a_situacao():
    """Pendente com nome de alguém ainda é "Novos" na plataforma: não conta, mesmo se o filtro de lá for ignorado."""
    from app.canal.helena_conta import HelenaConta
    paginas = {1: {"items": [{"id": "a", "userId": "u1", "status": "IN_PROGRESS"}, {"id": "b", "userId": "u1", "status": "PENDING"},
                             {"id": "c", "userId": None, "status": "IN_PROGRESS"}], "hasMorePages": True},
               2: {"items": [{"id": "d", "userId": "u2", "status": "IN_PROGRESS"}], "hasMorePages": False}}

    class Falsa(HelenaConta):
        def __init__(self):
            pass

        async def _pedir(self, metodo, caminho, **kw):
            return paginas[kw["params"]["PageNumber"]]
    assert await Falsa().em_atendimento() == ({"a": "u1", "d": "u2"}, True)
    assert await Falsa().em_atendimento(max_paginas=1) == ({"a": "u1"}, False)


# ------------------------------------------------------------------ os avisos da plataforma (dono, 29/12)
def _aviso(id_sessao, status="IN_PROGRESS", quem=None, evento="SESSION_UPDATE", **mais):
    return {"eventType": evento, "date": "2026-12-29T15:00:00Z", "content": {"id": id_sessao, "status": status, "userId": quem, **mais}}


def test_aviso_de_atendimento_em_qualquer_formato():
    ler = atendimento_helena.ler_evento
    assert ler({"eventType": "MESSAGE_SENT", "content": {"id": "m1"}}) is None and ler({}) is None
    a = ler(_aviso("s1", quem="u1", companyId="ABC"))
    assert (a["id_sessao"], a["situacao"], a["id_usuario"], a["id_conta"], a["completo"]) == ("s1", "IN_PROGRESS", "u1", "abc", True)
    assert ler({"eventType": "SESSION_UPDATE", "content": {"session": {"id": "s2", "status": "PENDING", "user": {"id": "u2"}}}})["id_usuario"] == "u2"
    # encerrou: não importa o que mais veio. Sem dizer com quem está: só "mudou"
    assert ler({"eventType": "SESSION_COMPLETE", "content": {"sessionId": "s3"}})["completo"]
    pobre = ler({"eventType": "SESSION_UPDATE", "content": {"id": "s4", "status": "IN_PROGRESS"}})
    assert not pobre["completo"] and pobre["campos"] == ["id", "status"]
    assert ler({"eventType": "SESSION_UPDATE", "content": None})["id_sessao"] is None


@pytest.mark.parametrize("url_certa, eventos_de_antes, fica", [
    (True, "base", "ja_estava_certa"), (False, "base", "corrigida"), (None, None, "criada")])
async def test_plataforma_que_recusa_os_avisos_nao_derruba_as_mensagens(url_certa, eventos_de_antes, fica):
    from app.canal.helena_conta import EVENTOS_DA_EQUIPE, EVENTOS_DO_ATENDIMENTO, ErroHelenaApi, HelenaConta, NOME_DA_ASSINATURA
    gravados = []

    class Falsa(HelenaConta):
        def __init__(self):
            pass

        async def _pedir(self, metodo, caminho, *, params=None, json=None, **k):  # noqa: A002
            if metodo == "GET":
                return [] if url_certa is None else [{"id": "w", "name": NOME_DA_ASSINATURA, "url": "https://a" if url_certa else "https://velha",
                                                      "enabled": True, "events": EVENTOS_DO_ATENDIMENTO}]
            if set(EVENTOS_DA_EQUIPE) & set(json["events"]):
                raise ErroHelenaApi("erro_helena", "evento desconhecido", 400)
            gravados.append(json["events"])
            return {"id": "w"}

    assert (await Falsa().garantir_assinatura("https://a"))["acao"] == fica
    assert gravados == ([] if url_certa else [EVENTOS_DO_ATENDIMENTO])


@pg
async def test_a_aba_anda_junto_com_a_plataforma(ambiente):  # noqa: F811
    cliente, c, h = await _preparar(ambiente)
    paula, sessao = "usuario-paula", "s-" + uuid.uuid4().hex
    a = await c.lead("Espera", [(3 * H, "lead", "me liga")], motivo="sinal:ligacao_telefonica", sessao=sessao)

    async def marca():
        return (await cliente.get("/api/supervisao/pulso", headers=h)).json()["marca"]

    async def onde():
        d = await _ver(cliente, h)
        return "fila" if a in [i["id"] for i in d["fila"] if i["grupo"] != "encerrada"] else "equipe" if a in [i["id"] for i in d["equipe"]] else None

    async def chega(corpo):
        return (await atendimento_helena.receber(c.pool, str(c.id), corpo))["feito"]

    antes = await marca()
    assert await onde() == "fila"
    assert await chega(_aviso(sessao, quem=paula)) == "atendimento" and await chega(_aviso(sessao, quem=paula)) == "ignorado"      # repetido
    depois = await marca()
    assert depois != antes and await marca() == depois and await onde() == "equipe"
    assert await chega(_aviso(sessao, "PENDING")) == "atendimento"                      # devolveu para "Novos": volta a esperar alguém
    assert await marca() > depois and await onde() == "fila"
    assert await chega(_aviso(sessao, evento="SESSION_COMPLETE")) == "atendimento" and await onde() is None

    # Uma linha por atendimento, sem dado do contato; de outra conta não entra.
    linhas = await c.pool.fetch("select payload from agentesia_eventos_recebidos where id_escritorio = $1::uuid and tipo = 'atendimento'", str(c.id))
    assert len(linhas) == 1 and set(json.loads(linhas[0]["payload"])) == {"situacao", "id_usuario", "completo"}
    assert await chega(_aviso("s-outra", quem=paula, companyId=str(uuid.uuid4()))) == "ignorado"
    # Aviso que não diz com quem ficou: a leitura da lista é adiantada.
    rotas_supervisao._proxima_rodada[str(c.id)] = rotas_supervisao.time.monotonic() + 25
    await chega({"eventType": "SESSION_UPDATE", "content": {"id": "s-pobre"}})
    await marca()
    assert rotas_supervisao._proxima_rodada[str(c.id)] <= rotas_supervisao.time.monotonic()


async def test_aviso_nunca_derruba_o_webhook():
    class Fora:
        async def execute(self, *a):
            raise ConnectionError
    assert (await atendimento_helena.receber(Fora(), str(uuid.uuid4()), _aviso("s-x")))["motivo"] == "atendimento_nao_gravado"
    assert await atendimento_helena.receber(Fora(), str(uuid.uuid4()), {"eventType": "MESSAGE_RECEIVED"}) is None
