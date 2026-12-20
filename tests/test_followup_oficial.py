"""Follow-up no número oficial (docs/API_OFICIAL.md, 5.2, fase 1).

- o escritório escolhe as mensagens aprovadas por etapa (config.followup.oficial.por_etapa), sem regra de nome;
- o disparador reveza: tira as que o lead já recebeu e as que deixaram de estar aprovadas; sem nenhuma, usa a reserva
  geral (modelo_oficial); sem reserva, falha com aviso para a etapa;
- a Helena lista as mensagens de UM número (ChannelId), com a situação traduzida;
- salvar a aba sem o bloco "oficial" não apaga a escolha.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.canal.helena_conta import HelenaConta, categoria_do_modelo, situacao_do_modelo
from app.followup import padrao, regras
from tests.test_followup_padrao import COM_BANCO, disparo  # noqa: F401  (fixture do disparador com a Helena simulada)

M1 = {"id": "m1", "texto": "Oi {{1}}, conseguiu ver a análise?"}
M2 = {"id": "m2", "texto": "{{1}}, ficou alguma dúvida?"}


def test_escolher_modelo_reveza_sem_repetir_e_so_aprovado():
    assert regras.escolher_modelo([M1, M2], {"m1"}, None) == M2               # o lead já recebeu a m1
    assert regras.escolher_modelo([M1, M2], set(), {"m2"}) == M2              # a m1 deixou de estar aprovada
    assert regras.escolher_modelo([M1, M2], {"m1", "m2"}, None) is None       # já recebeu todas
    assert regras.escolher_modelo([], set(), None) is None
    # A semente (lead + passo) espalha entre as livres: leads diferentes não caem todos na mesma.
    escolhas = {regras.escolher_modelo([M1, M2], set(), None, f"lead-{i}:2")["id"] for i in range(20)}
    assert escolhas == {"m1", "m2"}


def test_config_guarda_por_etapa_e_salvar_sem_o_bloco_nao_apaga():
    bruto = {"passos": [{"apos_horas": 1}], "oficial": {"por_etapa": {"sdr": [M1, M2, M1, {"id": ""}, "m3"], "closer": []}}}
    limpo = regras.validar(bruto)
    assert limpo["oficial"]["por_etapa"] == {"sdr": [M1, M2, {"id": "m3", "texto": ""}]}      # sem repetida nem vazia
    assert regras.Config.de(limpo).oficial_por_etapa["sdr"][0] == M1
    # Tela que não manda "oficial" (outra aba salvando): guarda a escolha anterior.
    assert regras.validar({"passos": [{"apos_horas": 1}]}, anterior=limpo)["oficial"] == limpo["oficial"]
    many = {"oficial": {"por_etapa": {"sdr": [{"id": f"x{i}"} for i in range(45)]}}}
    assert len(regras.validar(many)["oficial"]["por_etapa"]["sdr"]) == regras.MAX_MENSAGENS_POR_ETAPA
    assert padrao.tem_mensagem_oficial(limpo) and not padrao.tem_mensagem_oficial({})
    assert padrao.tem_mensagem_oficial({"modelo_oficial": {"id_modelo": "r1"}})


def test_situacao_e_categoria_do_modelo():
    assert [situacao_do_modelo(s) for s in ("APPROVED", "PENDING", "PAUSED", "DISABLED", "REJECTED", None)] == [
        "aprovado", "em_analise", "pausado", "desativado", "rejeitado", "desconhecido"]
    assert categoria_do_modelo("MARKETING") == "marketing" and categoria_do_modelo("UTILITY") == "utilidade"


async def test_helena_lista_mensagens_so_do_numero():
    pedidos = []

    def resposta(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return httpx.Response(200, json={"items": [
            {"id": "a", "name": "x", "text": "Oi {{1}}", "status": "APPROVED", "category": "MARKETING", "channelId": "ch-1",
             "params": [{"name": "nome"}]},
            {"id": "b", "name": "y", "text": "Outro número", "status": "APPROVED", "channelId": "ch-2"},
            {"id": "c", "name": "z", "text": "Em análise", "status": "PENDING", "channelId": "ch-1"}]})

    helena = HelenaConta("token", "https://api.helena.run", httpx.AsyncClient(transport=httpx.MockTransport(resposta)))
    modelos = await helena.modelos_do_canal("ch-1")
    assert pedidos[0].url.params["ChannelId"] == "ch-1"
    assert [(m["id"], m["situacao"], m["categoria"]) for m in modelos] == [("a", "aprovado", "marketing"), ("c", "em_analise", None)]
    assert modelos[0]["parametros"] == ["nome"]


@COM_BANCO
async def test_disparador_reveza_mensagens_da_etapa(disparo):  # noqa: F811
    pool, montar, rodar_tudo, _servico = disparo

    async def rodar(d):
        linha, saidas = await rodar_tudo(d)
        return linha, [s for s in saidas if not s["caminho"].endswith("/template")]     # sem a consulta das mensagens

    async def oficial_com(por_etapa, reserva=None):
        d = await montar(tipo_canal="oficial")
        fu = {"oficial": {"por_etapa": por_etapa}}
        if reserva:
            fu["modelo_oficial"] = {"id_modelo": reserva, "nome": "reserva"}
        await pool.execute("update agentesia_agentes set config = jsonb_set(config, '{followup}', (config->'followup') || $2::jsonb) where id = $1",
                           d["agente"], json.dumps(fu))
        await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() - interval '30 hours' where id = $1", d["lead"])
        return d

    async def ja_recebeu(d, *ids):
        await pool.execute(
            """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, mensagens, enviado_em)
               values ($1, $2, $3, 9, now() - interval '3 days', now() - interval '3 days', 'enviado', $4::jsonb, now() - interval '3 days')""",
            d["esc"], d["lead"], d["agente"], json.dumps([f"modelo:{i}" for i in ids]))

    # Janela fechada: sai uma das mensagens escolhidas para a etapa do lead, como mensagem aprovada (templateId).
    d = await oficial_com({"sdr": [M1, M2]})
    linha, saidas = await rodar(d)
    assert linha["situacao"] == "enviado" and saidas[0]["templateId"] in {"m1", "m2"}
    gravada = await pool.fetchval("select texto from agentesia_mensagens where id_lead = $1 and autor = 'ia' order by enviada_em desc limit 1", d["lead"])
    assert gravada.startswith("[mensagem aprovada]")

    # Já recebeu a m1: vai a m2 (nunca a mesma mensagem duas vezes para a mesma pessoa).
    d = await oficial_com({"sdr": [M1, M2]})
    await ja_recebeu(d, "m1")
    _linha, saidas = await rodar(d)
    assert saidas[0]["templateId"] == "m2"

    # Recebeu todas da etapa: usa a reserva geral (o modelo único de antes).
    d = await oficial_com({"sdr": [M1]}, reserva="r1")
    await ja_recebeu(d, "m1")
    _linha, saidas = await rodar(d)
    assert saidas[0]["templateId"] == "r1"

    # Mensagens só de outra etapa e sem reserva: não sai nada e a equipe é avisada.
    d = await oficial_com({"closer": [M1]})
    assert await rodar(d) == ({"situacao": "falhou", "motivo": "janela_fechada_sem_modelo"}, [])
    assert await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'followup_janela_fechada_sem_modelo'", d["lead"]) == 1

    # 18/12 (Sousa & Costa): a mensagem escolhida para a etapa não veio como aprovada na leitura da Helena: o toque tenta
    # de novo em 1 h em vez de encerrar (a leitura de 270+ modelos às vezes falha).
    d = await oficial_com({"sdr": [M1]})
    original = _servico.Disparador._aprovados_do_canal

    async def sem_a_escolhida(self, lead, helena):
        return {"outra"}
    _servico.Disparador._aprovados_do_canal = sem_a_escolhida
    try:
        linha, saidas = await rodar(d)
    finally:
        _servico.Disparador._aprovados_do_canal = original
    assert linha["situacao"] == "pendente" and saidas == []
    assert await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'followup_janela_fechada_sem_modelo'", d["lead"]) == 0

    # 17/12 (agente com vários números): só a mensagem do número em que o lead está; a de outro número fica de fora.
    d = await oficial_com({"sdr": [M1, M2]})
    canal = await pool.fetchval("select ca.id_canal_helena from agentesia_leads l join agentesia_canais ca on ca.id = l.id_canal where l.id = $1", d["lead"])
    await pool.execute("update agentesia_agentes set config = jsonb_set(config, '{followup,oficial,por_etapa,sdr}', $2::jsonb) where id = $1",
                       d["agente"], json.dumps([{**M1, "canal": "canal-de-outro-numero"}, {**M2, "canal": canal}]))
    _linha, saidas = await rodar(d)
    assert saidas[0]["templateId"] == "m2"
    d = await oficial_com({"sdr": [{**M1, "canal": "canal-de-outro-numero", "numero": "5531900000000"}]})
    assert await rodar(d) == ({"situacao": "falhou", "motivo": "janela_fechada_sem_modelo"}, [])
    assert regras.validar({"oficial": {"por_etapa": {"sdr": [{**M1, "canal": "c1", "numero": "553199"}]}}})["oficial"]["por_etapa"]["sdr"] == \
        [{**M1, "canal": "c1", "numero": "553199"}]

    # Dentro da janela de 24 h, a IA escreve (não usa mensagem aprovada).
    d = await oficial_com({"sdr": [M1]})
    await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = $2 where id = $1", d["lead"], d["base"] - timedelta(minutes=1))
    _linha, saidas = await rodar(d)
    assert saidas and "templateId" not in saidas[0]


def test_numero_oficial_sempre_tem_o_toque_de_22h():
    """Dono, 20/12: "todo mundo da API oficial cria um follow-up de 22 horas", o último antes de a janela fechar."""
    from app.followup import padrao
    assert padrao.para_numero_oficial([1, 24, 72, 168]) == [1, 22, 72, 168]
    assert padrao.para_numero_oficial([1, 22, 48]) == [1, 22, 48]
    assert padrao.para_numero_oficial([1, 20, 24]) == [1, 22]          # sem repetir
    assert padrao.para_numero_oficial([2, 12, 30]) == [2, 12, 22, 30]  # não tinha: ganha um
    oficial = padrao.config_do_produto({}, ativo=True, oficial=True)
    assert [p["apos_horas"] for p in oficial["passos"]] == [1, 5, 22, 72, 168]
    comum = padrao.config_do_produto({}, ativo=True)
    assert [p["apos_horas"] for p in comum["passos"]] == [1, 5, 24, 72, 168]
    escolhidas = padrao.config_do_produto({}, ativo=True, horas=[1, 24], oficial=True)
    assert [p["apos_horas"] for p in escolhidas["passos"]] == [1, 22]


def test_quem_parou_a_noite_recebe_o_toque_de_22h_antes_de_a_janela_fechar():
    """20/12: quem parou à noite recebia o 1º toque às 8 h e o de 20 h caía no dia seguinte, com a janela fechada."""
    from app.followup import regras
    fuso = regras.fuso()

    def cfg(*horas):
        return regras.Config.de({"ativo": True, "passos": [{"apos_horas": h} for h in horas]})
    noite = datetime(2026, 12, 14, 22, 0, tzinfo=fuso)                       # segunda, 22 h
    oito = datetime(2026, 12, 15, 8, 5, tzinfo=fuso)                         # o 1º toque saiu terça às 8h05
    passo, quando = regras.toque_antes_de_fechar(cfg(1, 22, 72), 1, noite, oito)
    assert passo == 1 and quando.astimezone(fuso).strftime("%d %H:%M") == "15 19:45"
    assert quando < regras.fim_da_janela(noite)
    # Com um toque de 5 h no meio: pula o do meio (nada de 3 toques no mesmo dia) e vai para o de 22 h.
    passo, quando = regras.toque_antes_de_fechar(cfg(1, 5, 22, 72), 1, noite, oito)
    assert passo == 2 and quando.astimezone(fuso).hour == 19
    # Parou de dia: a cadência normal cabe (o do meio sai na hora dele; o de 22 h, 22 h depois).
    tarde = datetime(2026, 12, 14, 14, 0, tzinfo=fuso)
    assert regras.toque_antes_de_fechar(cfg(1, 5, 22, 72), 1, tarde, tarde + timedelta(hours=1)) is None
    passo, quando = regras.toque_antes_de_fechar(cfg(1, 22, 72), 1, tarde, tarde + timedelta(hours=1))
    assert passo == 1 and quando.astimezone(fuso).strftime("%d %H:%M") == "15 12:00"
    # Sem toque dentro da janela, ou já passou dele: a regra comum.
    assert regras.toque_da_janela(cfg(1, 72)) is None
    assert regras.toque_antes_de_fechar(cfg(1, 22, 72), 2, tarde, tarde + timedelta(hours=22)) is None

def test_parametros_so_os_que_a_mensagem_declara():
    from app.followup import regras
    assert regras.parametros_do_modelo([], "Ana") == {}                 # sem parâmetro: vai só o templateId
    assert regras.parametros_do_modelo(None, "Ana") == {}
    assert regras.parametros_do_modelo(["NOME"], "Ana") == {"NOME": "Ana"}
    assert regras.parametros_do_modelo(["1"], "Ana") == {"1": "Ana"}
    assert regras.parametros_do_modelo(["ATENDENTE"], "Ana") == {}


def test_toque_do_oficial_nao_passa_de_24h_por_causa_do_horario():
    from datetime import datetime, timedelta
    from app.followup import regras
    fuso = regras.fuso()
    cfg = regras.Config.de({"ativo": True, "passos": [{"apos_horas": 1}, {"apos_horas": 20}, {"apos_horas": 72}],
                            "horario": {"inicio": 8, "fim": 18, "dias": [0, 1, 2, 3, 4]}})
    base = datetime(2026, 12, 14, 23, 0, tzinfo=fuso)                     # segunda, 23 h (IA falou à noite)
    comum = regras.horario_do_passo(base, 1, cfg, "x")                     # 20 h = terça 19 h -> fora -> quarta 8 h
    assert comum - base > timedelta(hours=24)
    oficial = regras.horario_do_passo(base, 1, cfg, "x", oficial=True)
    assert oficial - base <= timedelta(hours=24) and regras.no_horario(oficial, cfg)
    assert oficial.astimezone(fuso).hour == 17                              # último horário permitido antes de fechar
    # Já dentro do horário: não muda.
    base2 = datetime(2026, 12, 14, 10, 0, tzinfo=fuso)
    assert regras.horario_do_passo(base2, 1, cfg, "x", oficial=True) == regras.horario_do_passo(base2, 1, cfg, "x")
    # 72 h: é mensagem aprovada de qualquer jeito, não puxa.
    assert regras.horario_do_passo(base, 2, cfg, "x", oficial=True) == regras.horario_do_passo(base, 2, cfg, "x")
    # Sexta 23 h: sábado e domingo sem expediente -> não há horário dentro da janela, fica como estava.
    sexta = datetime(2026, 12, 18, 23, 0, tzinfo=fuso)
    assert regras.horario_do_passo(sexta, 1, cfg, "x", oficial=True) == regras.horario_do_passo(sexta, 1, cfg, "x")


async def test_modelos_do_canal_le_todas_as_paginas():
    """17/12 (Sousa & Costa): número com mais de 100 modelos; a cadência estava na 2ª página e sumia da tela."""
    paginas = []

    def resposta(pedido: httpx.Request) -> httpx.Response:
        n = int(pedido.url.params["PageNumber"])
        paginas.append(n)
        if n == 1:
            return httpx.Response(200, json={"items": [{"id": f"m{i}", "name": f"modelo {i}", "status": "APPROVED",
                                                         "channelId": "ch-1"} for i in range(100)]})
        if n == 2:
            return httpx.Response(200, json={"items": [{"id": "cad01", "name": "01 GENÉRICO - CADÊNCIA", "status": "APPROVED",
                                                         "channelId": "ch-1"}]})
        return httpx.Response(200, json={"items": []})

    helena = HelenaConta("token", "https://api.helena.run", httpx.AsyncClient(transport=httpx.MockTransport(resposta)))
    modelos = await helena.modelos_do_canal("ch-1")
    assert paginas == [1, 2] and len(modelos) == 101 and modelos[-1]["id"] == "cad01"

    # a Helena que ignora a paginação (devolve sempre a mesma página cheia) não vira laço infinito
    paginas.clear()
    repete = lambda p: (paginas.append(1), httpx.Response(200, json={"items": [{"id": f"m{i}", "status": "APPROVED"} for i in range(100)]}))[1]  # noqa: E731
    helena = HelenaConta("token", "https://api.helena.run", httpx.AsyncClient(transport=httpx.MockTransport(repete)))
    assert len(await helena.modelos_do_canal("ch-1")) == 100 and len(paginas) == 2


def test_modelo_em_revisao_na_helena_e_em_analise():
    """17/12 (Sousa & Costa): o modelo recém-enviado volta da Helena como INREVISION; não é "desconhecido"."""
    assert situacao_do_modelo("INREVISION") == situacao_do_modelo("IN_REVIEW") == "em_analise"


def test_mensagem_do_tempo_do_toque():
    """17/12 (Sousa & Costa): "[SDR]_..._3dias" só no toque de 3 dias; "..._30dias" só no de 30."""
    tres = {"id": "a3", "texto": "3 dias", "horas": 72}
    sete = {"id": "a7", "texto": "7 dias", "horas": 168}
    trinta = {"id": "a30", "texto": "1 mês", "horas": 720}
    livre = {"id": "l", "texto": "qualquer"}
    assert regras.do_toque([tres, sete, trinta, livre], 72) == [tres]
    assert regras.do_toque([tres, sete, trinta], 160) == [sete]
    assert regras.do_toque([tres, trinta], 20) == [tres]           # sem um de 20 h: o mais perto
    assert regras.do_toque([livre], 72) == [livre]                  # nenhuma com tempo: todas valem
    assert regras.do_toque([tres, livre], None) == [tres, livre]
    limpo = regras.validar({"oficial": {"por_etapa": {"sdr": [{**M1, "horas": "72"}, {**M2, "horas": "x"}]}}})
    assert limpo["oficial"]["por_etapa"]["sdr"] == [{**M1, "horas": 72.0}, M2]


def test_tempo_no_nome_do_modelo():
    assert regras.horas_do_nome("[SDR]_Mensagem01_3dias_Lawchat") == 72
    assert regras.horas_do_nome("[CLOSER]_Mensagem02_24horas_Lawchat") == 24
    assert regras.horas_do_nome("[CONTRATO]_Mensagem01_15Dias_Lawchat") == 360
    assert regras.horas_do_nome("164 Podemos retomar a nossa conversa hoje") is None


def test_limite_de_mensagens_e_por_numero():
    """18/12 (Sousa & Costa): 5 números com 16 mensagens no SDR. O limite na soma deixava o 2025, o 6225 e o 8892 sem
    nenhuma, e o follow-up deles falhava como "sem mensagem aprovada"."""
    lista = [{"id": f"{n}-{i}", "texto": "oi", "canal": f"c{n}"} for n in range(5) for i in range(16)]
    config = {"oficial": {"por_etapa": {"sdr": lista}}}
    lidas = regras.Config.de(config).oficial_por_etapa["sdr"]
    assert [sum(1 for m in lidas if m["canal"] == f"c{n}") for n in range(5)] == [16] * 5
    assert len(regras.validar(config)["oficial"]["por_etapa"]["sdr"]) == 80
    muitas = [{"id": f"x{i}", "texto": "oi", "canal": "c1"} for i in range(40)]
    assert len(regras.validar({"oficial": {"por_etapa": {"sdr": muitas}}})["oficial"]["por_etapa"]["sdr"]) == 30
