"""Integração Inlead (15/12): leitura do POST do quiz, etapa final, segredo do link e o atendimento aberto pela IA."""

from __future__ import annotations

import httpx
import pytest

from app import inlead
from app.canal.helena import ClienteHelena, _sessao_mais_nova

# Payloads reais (n8n do André e do Frederico, 15/12), sem nada pessoal além do que o próprio teste inventa.
ANDRE = {"tracking.screen": "1536x864", "tracking.platform": "Win32", "score": 1, "responses": "yes",
         "opcoes_e85T0g": "yes", "score.opcoes_e85T0g": 1, "responses.opcoes_e85T0g": "yes|*", "4l5CJz": "clicked",
         "TKyEXY": "clicked", "LS8dpA": "clicked", "3Bk7au": "clicked", "PnUB8s": "loaded", "name": "JEFFERSON",
         "cidade": "João Pessoa", "estado": "PB", "celular": "+55 (83) 99651-5643", "lead_completo": "clicked", "code": "a1Fjn7"}
FREDERICO = {"tracking.screen": "1920x1080", "score": 4006, "responses": "sim|clt", "nome": "Rogerio Dias",
             "celular": "+55 (31) 99449-8635", "clique_calculo": "clicked", "afastamento_inss": "sim",
             "score.afastamento_inss": 1, "responses.afastamento_inss": "sim|*", "vinculo_trabalho": "clt",
             "causa_acidente": "acidente_esportivo", "tempo_alta": "menos_6m", "syJFtY": "é rio de janeiro",
             "lead_completo": "clicked", "code": "UlnfKw"}


def test_le_contato_e_tira_o_que_nao_e_resposta():
    f = inlead.ler_formulario(ANDRE)
    assert (f.code, f.nome, f.telefone, f.localizacao) == ("a1Fjn7", "JEFFERSON", "5583996515643", "João Pessoa / PB")
    assert f.primeiro_nome == "Jefferson"
    # Só a resposta de verdade: ids de componente com "clicked"/"loaded", score.*, responses.*, tracking.* saem.
    # Quiz sem nenhuma pergunta com nome: o campo padrão da Inlead fica, dito como pergunta sem nome.
    assert f.respostas == [{"campo": "opcoes_e85T0g", "pergunta": "Resposta numa pergunta sem nome no quiz:", "resposta": "Sim"}]


def test_quiz_com_perguntas_nomeadas_acentos_e_sem_o_campo_padrao():
    """Formato do quiz do Gasparotto (15/12): cada pergunta com nome; o "opcoes_e85T0g" padrão sai."""
    f = inlead.ler_formulario({"opcoes_e85T0g": "yes", "responses": "yes|Sim|Sim|Sim|Não", "Sofreu_algum_acidente": "Sim",
                               "score.Sofreu_algum_acidente": 1, "ficou_com_limitacao": "Sim", "trabalhava_registrado": "Sim",
                               "aposentado": "Não", "name": "Costa (teste)", "celular": "+55 (83) 99651-5643",
                               "lead_completo": "clicked", "code": "ntVBF6"})
    assert [(r["pergunta"], r["resposta"]) for r in f.respostas] == [
        ("Sofreu algum acidente?", "Sim"), ("Ficou com limitação?", "Sim"), ("Trabalhava registrado?", "Sim"),
        ("Aposentado?", "Não")]
    assert "valem como já respondidas" in inlead.texto_para_ia(f)
    g = inlead.ler_formulario({"sequela": "lesao_coluna", "pensao": "nao", "celular": "83996515643"})
    assert [(r["pergunta"], r["resposta"]) for r in g.respostas] == [("Sequela?", "lesão coluna"), ("Pensão?", "Não")]


def test_texto_configurado_da_pergunta_e_opcoes_legiveis():
    f = inlead.ler_formulario(ANDRE, {"opcoes_e85T0g": "Sofreu algum acidente?"})
    assert f.respostas[0]["pergunta"] == "Sofreu algum acidente?"
    g = inlead.ler_formulario(FREDERICO)
    pares = {r["campo"]: (r["pergunta"], r["resposta"]) for r in g.respostas}
    assert pares["afastamento_inss"] == ("Afastamento INSS?", "Sim")
    assert pares["causa_acidente"][1] == "acidente esportivo"
    assert pares["tempo_alta"][1] == "menos 6m"
    assert pares["syJFtY"] == ("Resposta escrita pelo lead?", "é rio de janeiro")     # texto livre fica
    assert "clique_calculo" not in pares                                               # botão não é resposta
    assert g.telefone == "5531994498635"


def test_texto_para_ia_diz_que_a_ia_comeca_e_nota_lista_respostas():
    f = inlead.ler_formulario(FREDERICO)
    texto = inlead.texto_para_ia(f)
    assert texto.startswith("[Formulário do quiz") and "é você quem começa" in texto
    assert "- Afastamento INSS? Sim" in texto and "Nome informado: Rogerio Dias" in texto
    nota = inlead.nota_para_equipe(f, "Quiz auxílio")
    assert "Quiz auxílio" in nota and "ref. Inlead: UlnfKw" in nota and "Pontuação no quiz: 4006" in nota


def test_etapa_final():
    assert inlead.etapa_final(ANDRE, None)
    assert not inlead.etapa_final({"name": "x", "celular": "1"}, "lead_completo")
    assert inlead.etapa_final({"name": "x"}, "")                     # vazio: todo POST vale
    assert inlead.etapa_final({"fim": "clicked"}, "fim")


def test_chave_sem_code_usa_telefone_do_dia():
    f = inlead.ler_formulario({"celular": "11987654321"})
    assert f.code is None and inlead.chave_do_lead(f).startswith("sem-code:")
    assert inlead.chave_do_lead(f) == inlead.chave_do_lead(inlead.ler_formulario({"celular": "11987654321"}))


def test_segredo_e_url_por_link(monkeypatch):
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "mestre")
    monkeypatch.setenv("AGENTESIA_URL_PUBLICA", "https://ia.exemplo.com/")
    a, b = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    assert inlead.segredo_do_link(a) and inlead.segredo_do_link(a) != inlead.segredo_do_link(b)
    assert inlead.url_do_link(a) == f"https://ia.exemplo.com/webhook/inlead/{a}?segredo={inlead.segredo_do_link(a)}"
    assert inlead.segredo_do_link("nao-e-uuid") is None


def test_sessao_mais_nova_do_canal():
    lista = {"items": [{"id": "velha", "channelId": "c1", "status": "COMPLETED", "createdAt": "2026-12-01"},
                       {"id": "outra", "channelId": "c2", "status": "IN_PROGRESS", "createdAt": "2026-12-15"},
                       {"id": "nova", "channelId": "c1", "status": "PENDING", "createdAt": "2026-12-14"}]}
    assert _sessao_mais_nova(lista, "c1") == "nova"
    assert _sessao_mais_nova({"items": []}, "c1") is None
    # Só o antigo, concluído por inatividade: nenhum (Gasparotto 15/12: a nota e 2 partes foram para o antigo).
    assert _sessao_mais_nova({"items": [{"id": "velha", "channelId": "c1", "status": "COMPLETED"}]}, "c1") is None


@pytest.mark.asyncio
async def test_abrir_atendimento_usa_o_atendimento_da_propria_mensagem():
    def responder(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/chat/v1/message/send":
            return httpx.Response(200, json={"id": "msg1"})
        if req.url.path == "/chat/v1/message/msg1":
            return httpx.Response(200, json={"id": "msg1", "sessionId": "nova"})
        if req.url.path == "/chat/v1/session":                  # a lista traria o antigo: não deve nem ser lida
            raise AssertionError("não devia listar os atendimentos")
        return httpx.Response(404)

    cliente = ClienteHelena("https://api.helena.run", http=httpx.AsyncClient(transport=httpx.MockTransport(responder)))
    assert await cliente.abrir_atendimento(token="t", de="5511999990000", para="5583996515643", texto="Oi") == ("msg1", "nova")


@pytest.mark.asyncio
async def test_abrir_atendimento_procura_a_sessao_quando_o_envio_nao_traz():
    pedidos: list[tuple[str, str]] = []

    def responder(req: httpx.Request) -> httpx.Response:
        pedidos.append((req.method, req.url.path))
        if req.url.path == "/chat/v1/message/send":
            return httpx.Response(200, json={"id": "msg1"})
        if req.url.path.startswith("/core/v1/contact/phonenumber/"):
            return httpx.Response(200, json={"id": "ct1"})
        if req.url.path == "/chat/v1/session":
            assert req.url.params["ContactId"] == "ct1"
            return httpx.Response(200, json={"items": [{"id": "s9", "channelId": "can", "status": "IN_PROGRESS"}]})
        return httpx.Response(404)

    cliente = ClienteHelena("https://api.helena.run", http=httpx.AsyncClient(transport=httpx.MockTransport(responder)))

    async def sem_pausa(_s):
        return None
    cliente._pausa = sem_pausa
    id_msg, id_sessao = await cliente.abrir_atendimento(token="t", de="5511999990000", para="5583996515643",
                                                        id_canal="can", texto="Olá! LawChat aqui")
    assert (id_msg, id_sessao) == ("msg1", "s9")
    assert pedidos[0] == ("POST", "/chat/v1/message/send")


@pytest.mark.asyncio
async def test_webhook_sem_segredo_e_recusado(monkeypatch):
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "mestre")
    from app.main import app
    transporte = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://t") as c:
        r = await c.post("/webhook/inlead/11111111-1111-4111-8111-111111111111?segredo=errado", json=ANDRE)
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_webhook_guarda_no_log_ate_o_aviso_ignorado(monkeypatch):
    """Todo aviso da Inlead vai para o log da plataforma, inclusive etapa do meio e segredo errado (15/12)."""
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "mestre")
    from app import inlead
    from app.gestao import log_plataforma
    from app.main import app
    id_link = "11111111-1111-4111-8111-111111111111"
    gravados: list[dict] = []

    async def registrar(origem, **kw):
        gravados.append(kw)
        return True

    async def receber(atendimento, pool, link_id, corpo):
        return {"feito": "ignorado", "motivo": "etapa_intermediaria"}

    async def link(pool, link_id):
        return {"id_escritorio": "22222222-2222-4222-8222-222222222222"}

    class Gestao:
        pool = object()

    monkeypatch.setattr(log_plataforma, "registrar", registrar)
    monkeypatch.setattr(inlead, "receber", receber)
    monkeypatch.setattr(inlead, "link", link)
    monkeypatch.setattr(app.state, "gestao", Gestao(), raising=False)
    monkeypatch.setattr(app.state, "atendimento", object(), raising=False)
    transporte = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://t") as c:
        ok = await c.post(f"/webhook/inlead/{id_link}?segredo={inlead.segredo_do_link(id_link)}", json=ANDRE)
        ruim = await c.post(f"/webhook/inlead/{id_link}?segredo=errado", json=ANDRE)
    assert ok.status_code == 200 and ruim.status_code == 401
    assert [g["rotulo"] for g in gravados] == ["Inlead: etapa_intermediaria", "Inlead: segredo_errado"]
    assert gravados[0]["payload"] == ANDRE and gravados[0]["referencia"] == id_link
    assert gravados[0]["id_escritorio"] == "22222222-2222-4222-8222-222222222222"
    assert gravados[1]["status"] == "erro" and gravados[1]["payload"] is None


def test_nome_da_mensagem_aprovada_sai_mesmo_sem_a_lista_de_parametros():
    """17/12, Sousa & Costa: 'Olá, *[NOME]* tudo bem?...' pode vir da Helena sem params; o n8n mandava {NOME: nome}."""
    from app import inlead
    from app.followup import regras
    modelo = {"id": "85747ca9", "texto": "Olá, *[NOME]* tudo bem? Recebemos seu formulário preenchido, vamos dar continuidade?",
              "parametros": []}
    assert inlead.parametros_declarados(modelo) == ["NOME"]
    parametros = regras.parametros_do_modelo(inlead.parametros_declarados(modelo), "Divino")
    assert parametros == {"NOME": "Divino"}
    assert inlead.texto_do_modelo(modelo, parametros).startswith("Olá, *Divino* tudo bem?")
    # Com a lista da Helena e {{1}} no texto: não repete o parâmetro.
    assert inlead.parametros_declarados({"texto": "Oi {{1}}", "parametros": ["1"]}) == ["1"]
    assert inlead.parametros_declarados({"texto": "Sem variável", "parametros": []}) == []
    # Como a Helena devolve a mensagem do Sousa & Costa (17/12): parâmetro "[NOME]" com colchetes.
    assert inlead.parametros_declarados({"texto": "Olá, *[NOME]* tudo bem?", "parametros": ["[NOME]"]}) == ["NOME"]


# ---------------------------------------------------------------- 21/12: Edio (Gasparotto)
def test_codigo_do_anuncio_nao_vira_resposta():
    f = inlead.ler_formulario({"name": "Edio Ribeiro", "celular": "16999998888", "aposentado": "nao",
                               "fbclid": "IwZXh0bgNhZW0", "tracking.gclid": "abc", "utm_source": "ig"})
    assert [r["campo"] for r in f.respostas] == ["aposentado"]


@pytest.mark.parametrize("quiz, zap, igual", [
    ("EDIO WILSON RIBEIRO", "Edio Wilson Ribeiro", True), ("Marlúcia Pereira da Silva", "Marlucia Pereira", True),
    ("Edio Wilson", "Edio", False), ("Maria", "Maria", False), ("Maria Souza", "Maria Silva", False), (None, "Ana Lima", False)])
def test_mesma_pessoa_pede_nome_e_sobrenome(quiz, zap, igual):
    assert inlead.mesma_pessoa(quiz, zap) is igual


def test_so_a_recusa_por_falta_de_whatsapp_encerra():
    from app.sem_whatsapp import sem_whatsapp
    assert sem_whatsapp("Helena: Z302 - O número de telefone do contato não é um número de WhatsApp.")
    assert not sem_whatsapp("131042 - A Meta recusou enviar sua mensagem") and not sem_whatsapp("falha na entrega")
    assert not sem_whatsapp(None)
