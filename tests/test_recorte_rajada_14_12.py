"""Leads reais de 14/12 (dados inventados): resposta recortada, "Não entendi bem" para resposta clara, rajada de quem
escreve de verdade, texto quebrado no envio e balão repetido seguido."""

from datetime import datetime, timedelta, timezone

from app.canal import filtro
from tests.test_pipeline import SIMPLES, montar, webhook


def _lead(repo):
    return next(iter(repo.leads.values()))


# ----------------------------------------------------------------------------- rajada (Elson, d198b6c4)
DESABAFO = ["Bom dia", "Td bem", "Será que você poderia", "Pra entrar no inss", "Ver isso aí pra mim",
            "To esperando o RG", "Pago aluguel", "Na garagem", "É meu direito", "Ver aí pra mim por favor",
            "Os documentos", "Por favor 🙏", "Ta obrigado", "Ninguém me responde", "Ai"]


def test_texto_variado_de_gente_nao_e_rajada():
    regras = filtro.Regras(rajada_mensagens=5, rajada_segundos=60)
    rajada = filtro.ControleDeRajada()
    assert not any(rajada.registrar("c:l", regras, agora=i, texto=t) for i, t in enumerate(DESABAFO))


def test_texto_repetido_e_rajada_e_texto_variado_demais_tambem():
    regras = filtro.Regras(rajada_mensagens=5, rajada_segundos=60)
    rajada = filtro.ControleDeRajada()
    assert [rajada.registrar("c:l", regras, agora=i, texto="promo") for i in range(7)][-1] is True
    rajada = filtro.ControleDeRajada()
    textos = [f"mensagem numero {i}" for i in range(16)]
    assert [rajada.registrar("c:2", regras, agora=i, texto=t) for i, t in enumerate(textos)][-1] is True
    rajada = filtro.ControleDeRajada()               # mídia (sem texto) conta como antes
    assert [rajada.registrar("c:3", regras, agora=i) for i in range(7)][-1] is True


async def test_depois_da_pausa_de_rajada_a_ultima_mensagem_e_respondida():
    atendimento, repo, helena = montar(SIMPLES)
    repo.escritorios["esc-1"].config["filtro"] = {"rajada": {"mensagens": 2, "segundos": 60}}
    for _ in range(4):
        await atendimento.receber(webhook("spam"))
    await atendimento.aguardar_esperas()
    lead = _lead(repo)
    assert lead.estado == "pausado" and lead.motivo_estado == "rajada"
    assert await repo.responder_apos(lead.id) == lead.pausado_ate          # a resposta fica marcada para a volta
    enviadas = len(helena.enviadas)
    await atendimento.receber(webhook("ninguém me responde"))               # durante a pausa: fica guardada
    await atendimento.aguardar_esperas()
    assert len(helena.enviadas) == enviadas
    assert await repo.responder_apos(lead.id) == lead.pausado_ate
    assert any(m.texto == "ninguém me responde" for m in await repo.mensagens_pendentes(lead.id))
    lead.pausado_ate = datetime.now(timezone.utc) - timedelta(seconds=1)    # a pausa acabou
    await repo.marcar_resposta(lead.id, lead.pausado_ate)
    await atendimento.retomar_pendentes()
    await atendimento.aguardar_esperas()
    assert _lead(repo).estado == "ativo"
    assert len(helena.enviadas) > enviadas


# ----------------------------------------------------------------------------- "Não entendi bem" para resposta clara
from types import SimpleNamespace  # noqa: E402

from app.cerebro import formatador, turno  # noqa: E402
from app.modelo import ModeloFalso  # noqa: E402
from tests.test_noite_motor_1 import entrada as entrada_sm, produto, resposta  # noqa: E402


def _tipo(fala, pergunta):
    e = SimpleNamespace(novas=[fala], historico=[{"autor": "você", "texto": pergunta}])
    return turno._tipo_de_conteudo(e, SimpleNamespace(fatos_novos=[], intencoes={}, sinais=[]))


def test_respostas_claras_de_14_12_sao_conteudo():
    assert _tipo("Por favor", "Posso te enviar os dados completos do escritório?") == "conteudo"
    assert _tipo("Tbom", "Conseguiu abrir o link?") == "conteudo"
    assert _tipo("Oque", "Essas vantagens fariam diferença no seu dia a dia?") == "conteudo"
    assert _tipo("Se assim pudermos conversar melhor,", "Posso te passar os dados completos?") == "conteudo"
    assert _tipo("Uma vez só Mas pouco dias", "Você já pagou INSS por muitos anos?") == "conteudo"


def test_teclado_com_numeros_nao_e_conteudo():
    pergunta = "Em que mês e ano aconteceu o acidente?"
    assert _tipo("2yiodiiitott j4ii5dtslreppoteve53po7f tri4iitu5t4oy4iu4yj4i", pergunta) != "conteudo"
    assert _tipo("1111111111", pergunta) != "conteudo"
    assert _tipo("foi em 2015", pergunta) == "conteudo"
    assert _tipo("lalala lelele", pergunta) == "desconexo"            # a regra dos 3 lotes desconexos continua


def _linha_do_sem_conteudo(fala, pergunta):
    e = turno.Entrada(escritorio="E", agente="J", etapa="sdr", novas=[fala],
                      historico=[{"autor": "lead", "texto": "oi"}, {"autor": "você", "texto": pergunta}])
    return turno._sem_conteudo(e, None, turno.Saida(etapa_antes="sdr"), primeira=False).get("linha") or ""


def test_palavra_que_o_motor_nao_conhece_nao_vira_nao_entendi():
    # 14/12 (Coelho): "Amputação" a "Em que mês e ano aconteceu o acidente?" virou "Não entendi bem".
    assert "não ficou clara" not in _linha_do_sem_conteudo("Amputação", "Em que mês e ano aconteceu o acidente?")
    # letras soltas continuam pedindo explicação (07/12: "AHV" tentando escrever HIV)
    assert "não ficou clara" in _linha_do_sem_conteudo("AHV", "Ele tem alguma doença?")


# ----------------------------------------------------------------------------- recorte: complemento e reserva
def test_complemento_da_pergunta_tirada_sai_mesmo_em_outro_balao():
    msgs = [{"tipo": "texto", "texto": "Você recebeu o seguro-desemprego, tudo bem."},
            {"tipo": "texto", "texto": "Em que mês e ano aconteceu o acidente?"},
            {"tipo": "texto", "texto": "Pode ser o mês e o ano, mesmo que aproximado."}]
    ficam = turno._sem_a_pergunta(msgs, "Em que mês e ano aconteceu o acidente?")
    assert [m["texto"] for m in ficam] == ["Você recebeu o seguro-desemprego, tudo bem."]
    # frase curta que não é complemento, em outro balão, fica
    msgs[2] = {"tipo": "texto", "texto": "Fico no aguardo."}
    assert [m["texto"] for m in turno._sem_a_pergunta(msgs, "Em que mês e ano aconteceu o acidente?")][-1] == \
        "Fico no aguardo."
    assert turno._complemento_da_anterior("Pode ser aproximado, mês e ano.", outro_balao=True)
    assert not turno._complemento_da_anterior("Tudo bem.", outro_balao=True)


def test_tirar_a_pergunta_mantem_as_quebras_de_linha():
    msgs = [{"tipo": "texto", "texto": "Resumo:\nAcidente em 2011\nSem carteira na época\nIsso mudou?\nAté logo."}]
    assert turno._sem_a_pergunta(msgs, "Isso mudou?")[0]["texto"] == \
        "Resumo:\nAcidente em 2011\nSem carteira na época\nAté logo."


async def test_repeticao_so_na_segunda_tentativa_fica_com_a_ia():
    # 14/12 (Fernando, 6ef72c88): a 1ª tentativa tinha 2 perguntas; a 2ª repetiu a pergunta já respondida, ela saiu,
    # sobrou "Entendi." e a conversa parou. 20/12 (dono: a IA manda): o conselho vai uma vez, a 2ª resposta sai como está e o
    # verificador nem é chamado de novo.
    historico = [{"autor": "lead", "texto": "oi"}, {"autor": "você", "texto": "Quem mora com você?"},
                 {"autor": "lead", "texto": "só eu e meu esposo"}]
    modelo = ModeloFalso({
        "extrator": {"fatos": [], "sinais": [], "intencoes": {}},
        "etapa": [resposta("Entendi.", "Quem mora com você? E qual a sua idade?"),
                  resposta("Entendi.", "Quem mora com você na mesma casa?")],
        "verificador": [{"repete": False, "pergunta": "", "prova": "", "motivo": "", "duvida_ignorada": ""},
                        {"repete": True, "pergunta": "Quem mora com você na mesma casa?",
                         "prova": "só eu e meu esposo", "motivo": "já respondeu", "duvida_ignorada": ""}],
    })
    e = entrada_sm(["ok"], prod=produto(), historico=historico, modelo_verificador="falso")
    saida = await turno.processar(modelo, e)
    textos = [m["texto"] for m in saida.mensagens if m.get("tipo") == "texto"]
    assert textos and textos[-1] == "Quem mora com você na mesma casa?"


# ----------------------------------------------------------------------------- texto quebrado no envio
def test_eco_com_valor_em_reais_sai_inteiro():
    msgs = [{"tipo": "texto", "texto": "E o seu esposo recebe R$ 1.500, certo?"},
            {"tipo": "texto", "texto": "Vocês têm algum gasto fixo com remédios?"}]
    saida = turno.Saida(etapa_antes="sdr")
    ficam = turno._sem_eco_de_confirmacao(saida, msgs, "", False)
    assert all("R$ 1." not in m["texto"] for m in ficam)
    assert ficam[-1]["texto"] == "Vocês têm algum gasto fixo com remédios?"


def test_eco_tirado_nao_cola_as_linhas():
    msgs = [{"tipo": "texto", "texto": "Resumo do que entendi:\nAcidente em 2011\nSaiu da última empresa em 1993\n"
                                       "O acidente foi em 2011, certo?\nAntes de encerrar, pode me avaliar de 1 a 5?"}]
    ficam = turno._sem_eco_de_confirmacao(turno.Saida(etapa_antes="desqualificado"), msgs, "", False)
    assert "1993\nAntes de encerrar" in ficam[0]["texto"]


def test_marca_de_parte_nao_vaza_e_endereco_nao_se_parte():
    assert formatador.limpar("[1/2] Você já recebe algum benefício do INSS hoje?") == \
        "Você já recebe algum benefício do INSS hoje?"
    bloco = ("Escritório Exemplo Advocacia\nCNPJ: 11.222.333/0001-44\n📍 Endereço Av. Brasil Central, 1000, sala 200, "
             "Centro, Cidade Inventada/RJ, CEP 20000-000\n📧 E-mail: contato@exemplo.com\n📞 Telefone: (21) 90000-0000\n"
             "Você pode conferir nosso trabalho no Google: https://maps.app.goo.gl/exemplo\nAtendemos o Brasil todo de "
             "forma online, com segurança e transparência.")
    partes = formatador.dividir(bloco)
    assert any("Av. Brasil Central, 1000" in p for p in partes)
    assert all(not p.endswith("Av.") for p in partes)
    assert "\n".join(partes).count("\n") >= 5                         # as linhas do bloco continuam linhas


# ----------------------------------------------------------------------------- aviso de que sai e volta depois
def test_aviso_de_que_sai_e_volta_depois_e_pausa():
    assert turno._sai_e_volta_depois(["Oi bom dia sim estou indo trabalhar agora só no horário de almoço falo com vc"])
    assert turno._sai_e_volta_depois(["mais tarde eu te respondo"])
    assert not turno._sai_e_volta_depois(["retorno do inss depois de 2 meses"])
    assert not turno._sai_e_volta_depois(["trabalho de carteira assinada"])
    assert not turno._sai_e_volta_depois(["depois te respondo, mas quanto custa?"])


async def test_sai_e_volta_depois_vira_pausa_com_resposta_curta():
    # 14/12 (Coelho, 85a7f4c5): o extrator não marcou a pausa e a IA seguiu com a próxima pergunta do roteiro.
    historico = [{"autor": "lead", "texto": "oi"},
                 {"autor": "você", "texto": "O acidente deixou alguma sequela ou limitação, mesmo que leve?"}]
    modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": {}},
                          "etapa": resposta("Combinado, fico no aguardo 💛")})
    saida = await turno.processar(modelo, entrada_sm(
        ["Oi bom dia sim estou indo trabalhar agora só no horário de almoço falo com vc"], historico=historico))
    assert saida.intencoes.get("pausa_temporaria")
    conteudo = [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"][0]
    assert turno.LINHA_PAUSA_VOLTA_DEPOIS in conteudo
    assert [m["texto"] for m in saida.mensagens] == ["Combinado, fico no aguardo 💛"]


def test_marca_de_citacao_sai_da_fala():
    from app.cerebro import formatador
    assert formatador.limpar("o que conta é como você trabalhava na época. [1]") == "o que conta é como você trabalhava na época."
    assert "[1/3]" not in formatador.limpar("[1/3] Oi")
