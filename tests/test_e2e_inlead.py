"""Ponta a ponta da Inlead (15/12): POST do quiz -> lead na memória da IA -> a IA começa a conversa (1ª parte abre o
atendimento na Helena, as outras vão no atendimento) -> nota com as respostas. Mesmo banco local e Helena falsa da
bateria tests/test_e2e_helena.py (pulada sem node)."""

from __future__ import annotations

import uuid

import httpx
import pytest

from tests.test_e2e_helena import Cenario, HelenaFalsa, banco_local, e2e, responde  # noqa: F401  (fixtures)

SESSAO = "sessao-inlead-" + uuid.uuid4().hex[:8]


@pytest.fixture
def helena_abre_sessao(monkeypatch):
    """A Helena falsa devolve o atendimento novo no envio para um telefone (forceStartSession)."""
    original = HelenaFalsa.__call__

    def chamar(self, pedido: httpx.Request) -> httpx.Response:
        if pedido.method == "POST" and pedido.url.path == "/chat/v1/message/send":
            resposta = original(self, pedido)
            return httpx.Response(200, json={**resposta.json(), "sessionId": SESSAO})
        if pedido.method == "POST" and pedido.url.path == "/core/v1/contact":
            self.chamadas.append({"metodo": "POST", "caminho": "/core/v1/contact", "corpo": httpx.Response(200, content=pedido.content).json()})
            return httpx.Response(200, json={"id": self.id_contato})
        return original(self, pedido)

    monkeypatch.setattr(HelenaFalsa, "__call__", chamar)


async def _link(e2e: Cenario, **campos) -> str:
    return await e2e.pool.fetchval(
        "insert into agentesia_inlead_links (id_escritorio, id_agente, nome, campo_final) values ($1::uuid, $2::uuid, $3, $4) returning id::text",
        e2e.ids["escritorio"], campos.get("id_agente", e2e.ids["agente"]), "Quiz auxílio", campos.get("campo_final", "lead_completo"))


def _quiz(e2e: Cenario, code: str, **extra) -> dict:
    d = e2e.telefone[2:]
    return {"tracking.screen": "1536x864", "score": 3, "name": "Carla Mendes", "celular": f"+55 ({d[:2]}) {d[2:7]}-{d[7:]}",
            "afastamento_inss": "sim", "tempo_alta": "menos_6m", "4l5CJz": "clicked", "cidade": "Belo Horizonte",
            "estado": "MG", "lead_completo": "clicked", "code": code, **extra}


async def _postar(e2e: Cenario, id_link: str, corpo: dict) -> dict:
    from app import inlead
    r = await e2e.http.post(f"/webhook/inlead/{id_link}?segredo={inlead.segredo_do_link(id_link)}", json=corpo)
    assert r.status_code == 200, r.text
    await e2e.esperar()
    await e2e.rodar_fila()
    return r.json()


async def test_quiz_completo_a_ia_comeca_a_conversa(e2e: Cenario, helena_abre_sessao):
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Aqui é a Ana, do Sousa e Costa. Recebi suas respostas do formulário.",
                                           "Em que mês e ano aconteceu o acidente?")
    id_link = await _link(e2e)

    # Etapa do meio do quiz: nada acontece.
    meio = await _postar(e2e, id_link, {"name": "Carla", "celular": "31 977770000", "code": "MEIO01"})
    assert meio["motivo"] == "etapa_intermediaria"

    feito = await _postar(e2e, id_link, _quiz(e2e, "Ab3Cd9"))
    assert feito["feito"] == "iniciado" and feito["id_lead"]

    # 1ª parte abre o atendimento pelo número do agente; a 2ª vai no atendimento aberto.
    abertura = [c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]
    assert len(abertura) == 1
    corpo = abertura[0]["corpo"]
    assert (corpo["from"], corpo["to"]) == (e2e.ids["numero_canal"], e2e.telefone)
    assert corpo["body"]["text"].startswith("Oi, Carla!") and corpo["options"]["forceStartSession"] is True
    seguintes = e2e.helena.textos(SESSAO)                 # o formatador pode quebrar a 1ª fala em balões
    assert seguintes and seguintes[-1] == "Em que mês e ano aconteceu o acidente?"

    # Lead: atendimento guardado, 1ª "fala" é o formulário (a IA viu as respostas), nota com as respostas.
    lead = await e2e.lead()
    assert lead["id_sessao_helena"] == SESSAO and lead["etapa"] == "sdr" and "\"fonte\": \"inlead\"" in str(lead["origem"]).replace("'", "\"")
    mensagens = await e2e.mensagens()
    assert mensagens[0]["autor"] == "lead" and mensagens[0]["texto"].startswith("[Formulário do quiz")
    assert {m["situacao_envio"] for m in mensagens[1:]} == {"enviada"} and len(mensagens) == 2 + len(seguintes)
    assert "Afastamento INSS? Sim" in e2e.pedidos("etapa")[0]["conteudo"]
    assert "Afastamento INSS? Sim" in e2e.pedidos("extrator")[0]["conteudo"]          # vira fato pelo extrator
    notas = [n for n in e2e.helena.notas() if n.startswith("📝 Lead do formulário Inlead")]
    assert len(notas) == 1 and "Quiz auxílio" in notas[0] and "Tempo alta? menos 6m" in notas[0]
    recebido = await e2e.pool.fetchrow("select * from agentesia_inlead_recebidos where code = 'Ab3Cd9'")
    assert recebido["situacao"] == "iniciado" and recebido["nota_enviada_em"] is not None
    # Card na coluna SDR (fluxo normal do lead novo) e o contato com a etiqueta do formulário.
    criados = [c for c in e2e.helena.chamadas if c["metodo"] == "POST" and c["caminho"] == "/crm/v2/panel/card"]
    assert len(criados) == 1 and criados[0]["corpo"]["stepId"] == "col-sdr" and criados[0]["corpo"]["sessionId"] == SESSAO
    assert ("InsertIfNotExists", ("📞 SDR",)) in e2e.helena.etiquetas()
    assert not [e for e in await e2e.eventos() if e["tipo"] in ("acao_falhou_etiquetar", "card_nao_criado")]   # Gasparotto 15/12
    contato = [c for c in e2e.helena.chamadas if c["caminho"] == "/core/v1/contact"]
    assert contato and contato[0]["corpo"]["options"]["tagNames"] == ["📝Formulário"]

    # O mesmo lead de novo (a Inlead reenviou): nada novo.
    assert (await _postar(e2e, id_link, _quiz(e2e, "Ab3Cd9")))["motivo"] == "repetido"
    # Outro quiz do mesmo número já em conversa: não abre outra, só registra.
    outro = await _postar(e2e, id_link, _quiz(e2e, "Zz9Yy8"))
    assert outro["feito"] == "ja_era_lead"
    assert len([c for c in e2e.helena.chamadas if c["metodo"] == "POST" and c["caminho"] == "/crm/v2/panel/card"]) == 1   # já tinha card
    assert len([c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]) == 1


async def test_link_desligado_ou_sem_agente_nao_inicia(e2e: Cenario, helena_abre_sessao):
    id_link = await _link(e2e, id_agente=None)
    r = await _postar(e2e, id_link, _quiz(e2e, "Sem001"))
    assert r["motivo"] == "sem_agente"
    await e2e.pool.execute("update agentesia_inlead_links set ativo = false where id = $1::uuid", id_link)
    assert (await _postar(e2e, id_link, _quiz(e2e, "Sem002")))["motivo"] == "link_desligado"
    assert not [c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]


async def test_agente_pausado_ou_em_teste_nao_comeca(e2e: Cenario, helena_abre_sessao):
    id_link = await _link(e2e)
    await e2e.pool.execute("update agentesia_agentes set situacao = 'pausado' where id = $1::uuid", e2e.ids["agente"])
    assert (await _postar(e2e, id_link, _quiz(e2e, "Pau001")))["motivo"] == "agente_pausado"
    await e2e.pool.execute("update agentesia_agentes set situacao = 'ativo', modo = 'teste' where id = $1::uuid", e2e.ids["agente"])
    assert (await _postar(e2e, id_link, _quiz(e2e, "Tes001")))["motivo"] == "fora_do_teste"
    assert await e2e.lead() is None                                  # nenhum lead criado (a IA ficaria desligada nele)
    # Mesmo sem a IA começar, o contato ganha a etiqueta do formulário (dono, 17/12: sempre filtrar).
    await e2e.esperar()
    contatos = [c for c in e2e.helena.chamadas if c["caminho"] == "/core/v1/contact"]
    assert len(contatos) == 2 and all(c["corpo"]["options"]["tagNames"] == ["📝Formulário"] for c in contatos)
    assert not [c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]


async def test_numero_oficial_comeca_pela_mensagem_aprovada_e_a_ia_segue_na_resposta(e2e: Cenario, helena_abre_sessao):
    """Número oficial (17/12, Sousa & Costa): sai a mensagem aprovada com o nome do lead (a IA não fala antes); o
    formulário entra na memória quando o lead responde, antes da resposta dele, e aí a IA faz a abertura normal."""
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Aqui é a Ana. Recebi suas respostas do formulário.",
                                           "Em que mês e ano aconteceu o acidente?")
    await e2e.pool.execute("update agentesia_canais set tipo = 'oficial' where numero_normalizado = $1", e2e.ids["numero_canal"])
    id_link = await _link(e2e)
    assert (await _postar(e2e, id_link, _quiz(e2e, "Ofi000")))["motivo"] == "sem_modelo"     # sem mensagem escolhida
    await e2e.pool.execute(
        """update agentesia_inlead_links set modelo = $2::jsonb where id = $1::uuid""", id_link,
        '{"id": "tpl-1", "nome": "inicio_formulario", "texto": "Olá, *[NOME]* tudo bem? Recebemos seu formulário preenchido, vamos dar continuidade?", "parametros": []}')

    feito = await _postar(e2e, id_link, _quiz(e2e, "Ofi001"))
    assert feito["feito"] == "modelo_enviado" and feito["id_lead"]
    envios = [c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]
    assert len(envios) == 1
    corpo = envios[0]["corpo"]
    assert corpo["body"] == {"templateId": "tpl-1", "parameters": {"NOME": "Carla"}} and corpo["options"]["forceStartSession"]
    assert not e2e.pedidos("etapa")                                   # a IA não falou: o lead ainda não respondeu
    lead = await e2e.lead()
    assert lead["id_sessao_helena"] == SESSAO
    mensagens = await e2e.mensagens()
    assert [m["autor"] for m in mensagens] == ["ia"]
    assert mensagens[0]["texto"] == "[mensagem aprovada] Olá, *Carla* tudo bem? Recebemos seu formulário preenchido, vamos dar continuidade?"
    notas = [n for n in e2e.helena.notas() if n.startswith("📝 Lead do formulário Inlead")]
    assert len(notas) == 1 and "mensagem aprovada" in notas[0]
    criados = [c for c in e2e.helena.chamadas if c["metodo"] == "POST" and c["caminho"] == "/crm/v2/panel/card"]
    assert len(criados) == 1 and criados[0]["corpo"]["sessionId"] == SESSAO
    recebido = await e2e.pool.fetchrow("select * from agentesia_inlead_recebidos where code = 'Ofi001'")
    assert recebido["situacao"] == "modelo_enviado" and recebido["texto_ia"].startswith("[Formulário do quiz")

    # O lead responde: o formulário entra antes da resposta e a IA segue.
    e2e.sessao = SESSAO
    await e2e.chega(e2e.do_lead("Sim, podemos"))
    mensagens = await e2e.mensagens()
    assert [m["autor"] for m in mensagens[:3]] == ["lead", "ia", "lead"]
    assert mensagens[0]["texto"].startswith("[Formulário do quiz preenchido pelo lead (Inlead). A conversa começou pela mensagem aprovada")
    assert mensagens[2]["texto"] == "Sim, podemos"
    conteudo = e2e.pedidos("etapa")[0]["conteudo"]
    assert "Afastamento INSS? Sim" in conteudo and "Sim, podemos" in conteudo
    assert e2e.helena.textos(SESSAO)[-1] == "Em que mês e ano aconteceu o acidente?"
    assert (await e2e.pool.fetchval("select situacao from agentesia_inlead_recebidos where code = 'Ofi001'")) == "iniciado"
    # O painel mostra em que passo o lead está e os contadores do link oficial.
    from app import inlead
    linha = [r for r in await inlead.recebidos(e2e.pool, e2e.ids["escritorio"]) if r["code"] == "Ofi001"][0]
    assert linha["pela_mensagem_aprovada"] and linha["etapa"] == "sdr" and linha["ultima_resposta_ia_em"]
    assert "a IA seguiu" in linha["detalhe"]
    ln = await inlead.link(e2e.pool, id_link)
    assert (ln["modelos_enviados"], ln["responderam_modelo"]) == (1, 1)
    # Outra mensagem do lead: o formulário não entra de novo.
    await e2e.chega(e2e.do_lead("Foi em 2021"))
    assert len([m for m in await e2e.mensagens() if (m["texto"] or "").startswith("[Formulário")]) == 1


async def test_agente_com_varios_numeros_usa_o_numero_do_link(e2e: Cenario, helena_abre_sessao):
    """Agente com vários números (031): o link escolhe o número; a 1ª mensagem sai por ele."""
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla!", "Em que mês e ano aconteceu o acidente?")
    extra = await e2e.pool.fetchval(
        """insert into agentesia_canais (id_escritorio, id_canal_helena, numero_normalizado) values ($1::uuid, $2, $3)
           returning id::text""", e2e.ids["escritorio"], "canal-extra-" + uuid.uuid4().hex[:6], "5531955550000")
    await e2e.pool.execute("insert into agentesia_agente_canais (id_canal, id_agente, id_escritorio) values ($1::uuid, $2::uuid, $3::uuid)",
                           extra, e2e.ids["agente"], e2e.ids["escritorio"])
    id_link = await _link(e2e)
    await e2e.pool.execute("update agentesia_inlead_links set id_canal = $2::uuid where id = $1::uuid", id_link, extra)
    assert (await _postar(e2e, id_link, _quiz(e2e, "Var001")))["feito"] == "iniciado"
    envio = [c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"][0]["corpo"]
    assert envio["from"] == "5531955550000"
    lead_canal = await e2e.pool.fetchval(
        "select l.id_canal::text from agentesia_leads l join agentesia_inlead_recebidos r on r.id_lead = l.id where r.code = 'Var001'")
    assert lead_canal == extra


async def test_lead_escreve_antes_da_ia_ganha_nota_e_card(e2e: Cenario, helena_abre_sessao):
    """17/12 (Gasparotto, Richard e Natália): o "Olá!" do quiz chegou antes da 1ª parte da IA; o atendimento veio da
    mensagem do lead e a nota com as respostas e o card não saíam."""
    from app import inlead
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Recebi suas respostas.", "Em que mês e ano aconteceu o acidente?")
    id_link = await _link(e2e)
    r = await e2e.http.post(f"/webhook/inlead/{id_link}?segredo={inlead.segredo_do_link(id_link)}", json=_quiz(e2e, "Ant001"))
    assert r.status_code == 200 and r.json()["feito"] == "iniciado"
    # O lead manda o texto pronto do quiz antes de a IA falar: a Helena já traz o atendimento dele.
    await e2e.chega(e2e.do_lead("Olá! Quero saber se tenho direito ao auxílio-acidente."), fila=False)
    lead = await e2e.lead()
    assert lead["id_sessao_helena"] == e2e.sessao
    notas = [n for n in e2e.helena.notas() if n.startswith("📝 Lead do formulário Inlead")]
    assert len(notas) == 1
    await e2e.esperar()
    await e2e.rodar_fila()
    criados = [c for c in e2e.helena.chamadas if c["metodo"] == "POST" and c["caminho"] == "/crm/v2/panel/card"]
    assert len(criados) == 1 and criados[0]["corpo"]["stepId"] == "col-sdr"
    assert ("InsertIfNotExists", ("📞 SDR",)) in e2e.helena.etiquetas()
    # A nota não se repete nas próximas mensagens.
    await e2e.chega(e2e.do_lead("Foi em 2021"))
    assert len([n for n in e2e.helena.notas() if n.startswith("📝 Lead do formulário Inlead")]) == 1


async def test_ja_era_lead_sem_card_ganha_card_e_etiqueta(e2e: Cenario, helena_abre_sessao):
    """Dono, 17/12: lead do formulário sempre tem card e etiqueta, mesmo quem já conversava (sem card ainda)."""
    e2e.ia.etapa = lambda _s, _c: responde("Oi!", "Em que mês e ano aconteceu o acidente?")
    await e2e.chega(e2e.do_lead("Oi, vi o anúncio"))                # já conversa com a IA
    await e2e.pool.execute("delete from agentesia_crm_cards")       # ficou sem card (ex.: CRM ligado depois)
    antes = len([c for c in e2e.helena.chamadas if c["metodo"] == "POST" and c["caminho"] == "/crm/v2/panel/card"])
    id_link = await _link(e2e)
    assert (await _postar(e2e, id_link, _quiz(e2e, "Jah001")))["feito"] == "ja_era_lead"
    depois = [c for c in e2e.helena.chamadas if c["metodo"] == "POST" and c["caminho"] == "/crm/v2/panel/card"]
    assert len(depois) == antes + 1 and depois[-1]["corpo"]["stepId"] == "col-sdr"
    assert [c for c in e2e.helena.chamadas if c["caminho"] == "/core/v1/contact"]


async def test_lead_importado_do_n8n_sem_mensagem_e_ja_era_lead(e2e: Cenario, helena_abre_sessao):
    """18/12 (Sousa & Costa, Givanilde): lead trazido do n8n, sem mensagem no nosso banco e com a IA desligada pela
    equipe, não recebe a 1ª mensagem como se fosse novo: só a nota, a etiqueta e o card (se faltar)."""
    e2e.ia.etapa = lambda _s, _c: responde("Oi!", "Em que mês e ano aconteceu o acidente?")
    lead = await e2e.repo.achar_ou_criar_lead(
        escritorio=await e2e.repo.escritorio(e2e.ids["escritorio"]), canal=await e2e.repo.canal_por_numero(e2e.ids["escritorio"], e2e.ids["numero_canal"]),
        agente=await e2e.repo.agente_do_canal((await e2e.repo.canal_por_numero(e2e.ids["escritorio"], e2e.ids["numero_canal"])).id),
        telefone=e2e.telefone, id_sessao=None, nome="Carla")
    await e2e.pool.execute("""update agentesia_leads set origem = '{"importado_de": "n8n"}'::jsonb, estado = 'pausado',
                              motivo_estado = 'desativada_pela_equipe' where id = $1::uuid""", lead.id)
    id_link = await _link(e2e)
    r = await _postar(e2e, id_link, _quiz(e2e, "Imp001"))
    assert r["feito"] == "ja_era_lead" and r["id_lead"] == lead.id
    assert not [c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]
    assert not e2e.pedidos("etapa")


async def test_reenvio_do_quiz_vale_quando_a_primeira_vez_falhou(e2e: Cenario, helena_abre_sessao, monkeypatch):
    """20/12: a 1ª vez caiu (banco) e devolveu erro; o reenvio da Inlead era tratado como repetido e o lead nunca era chamado."""
    from app import inlead
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    id_link = await _link(e2e)
    original, caiu = type(e2e.atendimento)._receber_do_escritorio, []

    async def receber(self, escritorio, evento, *a):
        if not caiu:
            caiu.append(1)
            raise TimeoutError("banco ocupado")
        return await original(self, escritorio, evento, *a)
    monkeypatch.setattr(type(e2e.atendimento), "_receber_do_escritorio", receber)
    with pytest.raises(TimeoutError):
        await e2e.http.post(f"/webhook/inlead/{id_link}?segredo={inlead.segredo_do_link(id_link)}", json=_quiz(e2e, "Re1nv0"))
    feito = await _postar(e2e, id_link, _quiz(e2e, "Re1nv0"))
    assert feito["feito"] == "iniciado"
    assert (await _postar(e2e, id_link, _quiz(e2e, "Re1nv0")))["motivo"] == "repetido"     # começou: aí sim não repete
    assert len([c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]) == 1


async def _um_envio_so(e2e, id_link, code):
    feito = await _postar(e2e, id_link, _quiz(e2e, code))
    assert feito["feito"] == "iniciado", feito
    await e2e.atendimento.retomar_pendentes()
    await e2e.esperar()
    assert len([c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]) == 1
    assert not await e2e.pool.fetchval("select count(*) from agentesia_inlead_recebidos where id_link = $1::uuid and situacao = 'ja_era_lead'", id_link)


async def test_reenvio_do_quiz_quando_caiu_depois_de_gravar_a_mensagem(e2e: Cenario, helena_abre_sessao, monkeypatch):
    """A própria mensagem do formulário contava como "já conversou": o reenvio não chamava o lead."""
    from app import inlead
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    id_link = await _link(e2e)
    classe = type(e2e.atendimento)
    original, caiu = classe._marcar_resposta, []

    async def marcar(self, *a):
        if not caiu:
            caiu.append(1)
            raise TimeoutError("banco ocupado")
        return await original(self, *a)
    monkeypatch.setattr(classe, "_marcar_resposta", marcar)
    with pytest.raises(TimeoutError):
        await e2e.http.post(f"/webhook/inlead/{id_link}?segredo={inlead.segredo_do_link(id_link)}", json=_quiz(e2e, "Grv4da"))
    await _um_envio_so(e2e, id_link, "Grv4da")


@pytest.mark.parametrize("gravou", [False, True])
async def test_reenvio_do_quiz_quando_o_servidor_morreu_no_meio(e2e: Cenario, helena_abre_sessao, monkeypatch, gravou):
    from app import inlead
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    id_link = await _link(e2e)
    classe, nome = type(e2e.atendimento), "_marcar_resposta" if gravou else "_receber_do_escritorio"
    original, caiu = getattr(classe, nome), []

    class Morreu(BaseException):
        pass

    async def passo(self, *a):
        if not caiu:
            caiu.append(1)
            raise Morreu
        return await original(self, *a)
    monkeypatch.setattr(classe, nome, passo)
    with pytest.raises(BaseException):
        await inlead.receber(e2e.atendimento, e2e.pool, id_link, _quiz(e2e, "M0rreu"))
    assert (await _postar(e2e, id_link, _quiz(e2e, "M0rreu")))["motivo"] == "repetido"     # pode ainda estar rodando
    await e2e.pool.execute("update agentesia_inlead_recebidos set recebido_em = now() - interval '3 minutes' where id_link = $1::uuid", id_link)
    await _um_envio_so(e2e, id_link, "M0rreu")
    assert (await _postar(e2e, id_link, _quiz(e2e, "M0rreu")))["motivo"] == "repetido"


@pytest.mark.parametrize("onde, falha", [("depois_da_marca", "morreu"), ("depois_da_marca", "banco"), ("antes_da_marca", "morreu")])
@pytest.mark.parametrize("reenvia", [True, False])
async def test_quiz_que_caiu_no_meio_e_retomado_pela_varredura_chama_o_lead(e2e: Cenario, helena_abre_sessao, monkeypatch,
                                                                           onde, falha, reenvia):
    """A varredura roda antes do reenvio (deploy): o turno dela tem de conseguir abrir o atendimento. Antes o lead só era
    ligado ao quiz no fim da recepção e a resposta ficava "lead sem atendimento aberto", para sempre."""
    from app import inlead
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    id_link = await _link(e2e)
    classe = type(e2e.atendimento)
    original, caiu = classe._marcar_resposta, []

    class Morreu(BaseException):
        pass

    async def marcar(self, *a):
        if not caiu:
            caiu.append(1)
            if onde == "depois_da_marca":
                await original(self, *a)
            raise Morreu() if falha == "morreu" else TimeoutError("banco ocupado")
        return await original(self, *a)
    monkeypatch.setattr(classe, "_marcar_resposta", marcar)
    with pytest.raises(BaseException):
        await inlead.receber(e2e.atendimento, e2e.pool, id_link, _quiz(e2e, "V4rred"))
    if onde == "antes_da_marca":                         # quem retoma é o vigia (lead sem resposta)
        await e2e.pool.execute("update agentesia_leads set responder_apos = now() where id = (select id_lead from "
                               "agentesia_mensagens where id_externo like 'inlead:%' order by registrada_em desc limit 1)")
    await e2e.pool.execute("update agentesia_leads set responder_apos = now() where responder_apos is not null")
    await e2e.atendimento.retomar_pendentes()
    await e2e.esperar()
    if reenvia:
        await e2e.pool.execute("update agentesia_inlead_recebidos set recebido_em = now() - interval '3 minutes' where id_link = $1::uuid", id_link)
        await _postar(e2e, id_link, _quiz(e2e, "V4rred"))
    assert len([c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]) == 1
    linha = await e2e.pool.fetchrow("select situacao, id_lead from agentesia_inlead_recebidos where id_link = $1::uuid", id_link)
    assert linha["situacao"] == "iniciado" and linha["id_lead"]


async def test_reenvio_do_quiz_com_a_fala_da_ia_nao_entregue_tenta_de_novo(e2e: Cenario, helena_abre_sessao):
    """Só fala entregue conta como conversa começada; sem ela o reenvio devolve a mensagem do quiz à fila."""
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    id_link = await _link(e2e)
    original = e2e.atendimento.helena.abrir_atendimento

    async def fora(**_k):
        from app.canal.helena import ErroHelena
        raise ErroHelena("HTTP 500")
    e2e.atendimento.helena.abrir_atendimento = fora
    assert (await _postar(e2e, id_link, _quiz(e2e, "N4oEnt")))["feito"] == "iniciado"
    e2e.atendimento.helena.abrir_atendimento = original
    await e2e.pool.execute("update agentesia_inlead_recebidos set recebido_em = now() - interval '3 minutes' where id_link = $1::uuid", id_link)
    assert (await _postar(e2e, id_link, _quiz(e2e, "N4oEnt")))["feito"] == "iniciado"
    assert len([c for c in e2e.helena.chamadas if c["caminho"] == "/chat/v1/message/send"]) == 1
    await e2e.pool.execute("update agentesia_inlead_recebidos set recebido_em = now() - interval '3 minutes' where id_link = $1::uuid", id_link)
    assert (await _postar(e2e, id_link, _quiz(e2e, "N4oEnt")))["motivo"] == "repetido"


async def _falhou(e2e: Cenario, id_externo: str) -> dict:
    """O aviso da Helena como ele chega de verdade: FAILED, sem o motivo."""
    return await e2e.chega({"eventType": "MESSAGE_UPDATED", "content": {
        "id": id_externo, "companyId": e2e.ids["conta"], "status": "FAILED", "direction": "TO_HUB", "origin": "API"}})


async def test_telefone_sem_whatsapp_para_na_primeira_falha_e_o_quiz_vai_para_o_numero_certo(e2e: Cenario, helena_abre_sessao):
    """21/12 (Edio): vídeo duas vezes e tudo "Não entregue"; ele chamou do número certo e a IA não sabia do quiz."""
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla!", "Em que mês e ano aconteceu o acidente?")
    feito = await _postar(e2e, await _link(e2e), _quiz(e2e, "Ed1o00", fbclid="IwZXh0bgNhZW0"))
    errado = feito["id_lead"]
    e2e.helena.status_mensagem, e2e.helena.motivo_da_falha = "FAILED", "Z302 - O número de telefone do contato não é um número de WhatsApp."
    ids = [r["id_externo"] for r in await e2e.pool.fetch(
        "select id_externo from agentesia_mensagens where id_lead = $1::uuid and autor = 'ia' order by enviada_em", errado)]
    for i in ids:
        assert (await _falhou(e2e, i))["motivo"] == "numero_sem_whatsapp"
    lead = await e2e.pool.fetchrow("select estado, motivo_estado from agentesia_leads where id = $1::uuid", errado)
    assert tuple(lead) == ("encerrado", "numero_sem_whatsapp")
    contar = lambda sql: e2e.pool.fetchval(sql, errado)      # noqa: E731
    assert await contar("select count(*) from agentesia_eventos where id_lead = $1::uuid and tipo = 'numero_sem_whatsapp'") == 1
    assert not await contar("select count(*) from agentesia_eventos where id_lead = $1::uuid and tipo in ('envio_falhou', 'midia_reenviada')")
    assert not await contar("select count(*) from agentesia_followups where id_lead = $1::uuid and situacao = 'pendente'")
    assert await contar("select count(*) from agentesia_acoes where id_lead = $1::uuid and tipo = 'nota' and dados->>'texto' like '📵%'") == 1

    # Segundos depois a mesma pessoa chama do número certo.
    e2e.helena.status_mensagem, e2e.helena.motivo_da_falha = "DELIVERED", None
    e2e.telefone = e2e.telefone[:-4] + f"{(int(e2e.telefone[-4:]) + 1) % 10000:04d}"
    novo = (await e2e.chega(e2e.do_lead("Olá! Quero saber se tenho direito")))["id_lead"]
    assert novo != errado
    falas = [r["texto"] for r in await e2e.pool.fetch(
        "select texto from agentesia_mensagens where id_lead = $1::uuid and autor = 'lead' order by enviada_em", novo)]
    assert len(falas) == 2 and "com outro telefone" in falas[0] and "Afastamento" in falas[0]
    assert "bclid" not in falas[0] and "Ele ainda NÃO escreveu" not in falas[0]


async def test_falha_por_outro_motivo_segue_como_antes(e2e: Cenario, helena_abre_sessao):
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    feito = await _postar(e2e, await _link(e2e), _quiz(e2e, "0utr0M"))
    e2e.helena.status_mensagem, e2e.helena.motivo_da_falha = "FAILED", "131042 - A Meta recusou enviar sua mensagem"
    i = await e2e.pool.fetchval("select id_externo from agentesia_mensagens where id_lead = $1::uuid and autor = 'ia' limit 1", feito["id_lead"])
    assert (await _falhou(e2e, i))["motivo"] == "envio_falhou"
    assert await e2e.pool.fetchval("select estado from agentesia_leads where id = $1::uuid", feito["id_lead"]) == "ativo"
    assert "131042" in await e2e.pool.fetchval(
        "select descricao from agentesia_eventos where id_lead = $1::uuid and tipo = 'envio_falhou'", feito["id_lead"])


async def test_quem_escreve_do_numero_dado_como_sem_whatsapp_volta_a_ser_atendido(e2e: Cenario, helena_abre_sessao):
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Em que ano foi o acidente?")
    feito = await _postar(e2e, await _link(e2e), _quiz(e2e, "V0lt0u"))
    await e2e.pool.execute("update agentesia_leads set estado = 'encerrado', motivo_estado = 'numero_sem_whatsapp' where id = $1::uuid", feito["id_lead"])
    assert (await e2e.chega(e2e.do_lead("oi")))["feito"] == "agendado"
    assert await e2e.pool.fetchval("select estado from agentesia_leads where id = $1::uuid", feito["id_lead"]) == "ativo"
