"""Motor (piloto real, 29/11, gpt-4.1-mini com os prompts enxutos): a mesma pergunta pelo ASSUNTO (paráfrase), o "não
sei" do lead, o "Recebi" sem arquivo, o "não sei" repetido que desligava a IA como lead suspeito (B2068, rodada 9), o
outro benefício pedido com as palavras do lead e o Closer que seguia vendendo o BPC recusado (B0392)."""
from __future__ import annotations

import pytest

from app.canal import suspeito
from app.cerebro import turno
from tests.test_noite_motor_4 import SM, codigos, entrada, extrai, produto, resposta, turno_com

GERAL = produto("bpc-loas-geral-v2")
AA = produto("auxilio-acidente-v2")

# B2068: a mesma pergunta do impacto do autismo com outras palavras.
IMPACTO_1 = "Me conta um pouco mais: ele tem dificuldades para falar, brincar, lidar com barulho, crises, sono ou higiene?"
IMPACTO_2 = ("Entendo, Josefa. O que importa para o benefício é como o autismo afeta o dia a dia dele. Você pode me contar "
             "se ele tem alguma dificuldade para falar, brincar, lidar com barulho, crises, sono ou higiene?")
IMPACTO_3 = "Entendo. Ele tem dificuldades para falar, brincar, lidar com barulho, crises, sono ou higiene?"
# B0392: a renda 3 vezes seguidas.
RENDA_1 = "Entendi que só você trabalha com atividade rural. Quanto você recebe por mês com esse trabalho?"
RENDA_2 = "Entendi, depende do serviço. E mais ou menos quanto você tira por mês com esse trabalho rural?"
RENDA_3 = ("Entendi, depende muito do serviço. E mais ou menos, somando tudo, quanto você acha que recebe por mês com o "
           "trabalho rural?")


@pytest.mark.parametrize("atual, anterior, igual", [
    (RENDA_3, RENDA_2, True),
    (RENDA_3, "Quanto você recebe por mês com esse trabalho?", False),                       # a 1ª tem só 2 palavras de conteúdo (recebe, trabalho)
    ("Você estava trabalhando de carteira assinada (CLT) quando o acidente aconteceu?", "Em qual ano aconteceu o acidente?",
     False),
    (IMPACTO_2, IMPACTO_1, True),
    ("E essa condição impede você de trabalhar com carteira assinada hoje?",
     "Essa condição impede você de trabalhar com carteira assinada hoje?", True),
    # perguntas diferentes do roteiro não são o mesmo assunto
    (RENDA_3, "Dessas pessoas que moram aí, quem trabalha ou recebe algum dinheiro?", False),
    ("Vocês já têm algum laudo ou relatório médico sobre essa condição na perna?",
     "Essa condição impede você de trabalhar com carteira assinada hoje?", False),
    ("Ele faz terapia, como fono ou terapia ocupacional, com laudo médico?", "Ele tem laudo médico com CID do autismo?",
     False),
    ("Qual a data de nascimento da criança?", "Qual o nome completo da criança?", False),
    ("Dessas pessoas que moram aí, quem trabalha ou recebe algum dinheiro?", "Quem mora com você na mesma casa?", False),
    (IMPACTO_1, "Me conta um pouco dele: quando veio o diagnóstico e como isso afeta o dia a dia, na rotina, na escola?",
     False),
])
def test_mesmo_assunto_pelas_palavras_de_conteudo(atual, anterior, igual):
    assert turno._mesmo_assunto_da_pergunta(atual, anterior) is igual


def test_pergunta_seguida_pega_parafrase_e_o_nao_sei_longo():
    hist = [{"autor": "você", "texto": RENDA_2}]
    assert turno._pergunta_igual_seguida(entrada(["Não sei certinho depende muito do serviço"], historico=hist), [RENDA_3])
    hist = [{"autor": "você", "texto": IMPACTO_1}]
    fala = "Não sei explicar muito bem essas coisas, ele é autista nível 1"         # 11 palavras: o "não sei" vale
    assert turno._pergunta_igual_seguida(entrada([fala], historico=hist), [IMPACTO_2])
    # relato longo sem "não sei", pedido de explicação e outra pergunta seguem liberados
    assert not turno._pergunta_igual_seguida(entrada(["ele grita muito quando tem barulho e não dorme direito à noite"],
                                                     historico=hist), [IMPACTO_2])
    assert not turno._pergunta_igual_seguida(entrada(["não entendi"], historico=hist), [IMPACTO_2])
    assert not turno._pergunta_igual_seguida(entrada(["não sei"], historico=hist), ["Ele tem laudo com CID?"])


def test_terceira_vez_pega_parafrase_e_respeita_as_liberacoes():
    hist = [{"autor": "você", "texto": IMPACTO_1}, {"autor": "lead", "texto": "não sei"},
            {"autor": "você", "texto": IMPACTO_3}, {"autor": "lead", "texto": "Quero falar com a doutora"}]
    assert turno._pergunta_pela_terceira_vez(entrada(["ok"], historico=hist), [IMPACTO_2])
    assert not turno._pergunta_pela_terceira_vez(entrada(["pode repetir?"], historico=hist), [IMPACTO_2])
    assert not turno._pergunta_pela_terceira_vez(entrada(["ok"], historico=hist[:2]), [IMPACTO_2])
    conferencia = [{"autor": "você", "texto": "Está tudo correto? Posso gerar o contrato?"}] * 2
    assert not turno._pergunta_pela_terceira_vez(entrada(["sim"], historico=conferencia),
                                                 ["Está tudo correto? Posso gerar o contrato?"])


async def test_nao_sei_na_segunda_vez_manda_aceitar_e_seguir_mesmo_com_fato_novo():
    hist = [{"autor": "você", "texto": IMPACTO_1}]
    # o extrator gravou um fato que não responde a pergunta (o remédio): a trava roda mesmo assim
    _, saida = await turno_com(["Não sei explicar muito bem essas coisas, ele toma risperidona"],
                               [resposta(IMPACTO_2), resposta("Tudo bem, o laudo e a equipe ajudam nisso. Quem mora com ele?")],
                               historico=hist, extracao=extrai(("medicacao", "risperidona", "toma risperidona")))
    reprovacoes = [r for tentativa in saida.reprovacoes for r in tentativa]
    assert any(r["codigo"] == "pergunta_igual_seguida" and r["orientacao"] == turno.ORIENTACAO_LEAD_NAO_SABE
               for r in reprovacoes), reprovacoes
    assert saida.estado_lead is None


def test_fato_do_assunto_libera_e_o_que_nao_e_do_assunto_nao():
    pergunta = "Em qual cidade você mora hoje, com o CEP?"
    novo = [{"chave": "cidade", "valor": "Campinas", "fonte": "extrator"}]
    assert turno._fatos_respondem(entrada(["é Campinas"]), novo, pergunta)
    assert not turno._fatos_respondem(entrada(["é Campinas"]), [{"chave": "medicacao", "valor": "risperidona"}], pergunta)
    assert not turno._fatos_respondem(entrada(["é Campinas"]), [{**novo[0], "fonte": "sistema"}], pergunta)
    assert not turno._fatos_respondem(entrada(["não sei a cidade"]), novo, pergunta)


# ---------------------------------------------------------------- "Recebi" sem arquivo (B0392, rodada 19)
@pytest.mark.parametrize("novas, texto, barra", [
    (["Sim tenho os laudos médicos"], "Recebi, obrigada! Para seguir agora, não precisa mandar mais nada.", True),
    (["tenho sim"], "Obrigada por enviar! Você já tem advogado?", True),
    (["mandei agora"], "Chegou aqui certinho. Você já tem advogado?", True),
    (["[O lead enviou uma imagem: laudo médico]"], "Recebi, obrigada! Você já tem advogado?", False),
    (["[O lead enviou o documento laudo.pdf]"], "Recebemos o laudo. Você já tem advogado?", False),
    (["oi, tudo bem?"], "Recebi sua mensagem! Como posso te ajudar?", False),
    (["Sim tenho os laudos médicos"], "Que bom! Você já tem advogado cuidando desse pedido?", False),
])
def test_recebeu_sem_arquivo(novas, texto, barra):
    assert turno._recebeu_sem_arquivo(entrada(novas), [texto]) is barra


async def test_trava_leve_do_recebeu_sem_arquivo():
    _, saida = await turno_com(["Sim tenho os laudos médicos"],
                               [resposta("Recebi, obrigada! Você já tem advogado?"), resposta("Ótimo! Você já tem advogado?")])
    assert "recebeu_sem_arquivo" in codigos(saida) and saida.estado_lead is None


# ---------------------------------------------------------------- B2068, rodada 9: "não sei" repetido não é robô
def _do_lead(*textos):
    conversa = []
    for t in textos:
        conversa += [{"autor": "lead", "tipo": "texto", "texto": t},
                     {"autor": "ia", "tipo": "texto", "texto": "Ele tem dificuldades para falar ou brincar?"}]
    return conversa


def test_nao_sei_repetido_nao_desliga_como_suspeito():
    nao_sei = "Não sei explicar muito bem essas coisas, ele é autista nível 1"
    conversa = _do_lead("Ele tem 8 anos, é autista nível 1 e toma risperidona. Não sei explicar muito bem as dificuldades",
                        nao_sei, "Não sei explicar muito bem, ele é autista nível 1", nao_sei, nao_sei, nao_sei)
    assert suspeito.avaliar(conversa) is None
    # a repetição de robô continua pegando
    robo = "Olá, este é um atendimento da loja, aguarde um instante por favor"
    assert suspeito.avaliar(_do_lead(*[robo] * 6)).motivo == "repetidas"


# ---------------------------------------------------------------- outro benefício pelas palavras do lead (B0392)
@pytest.mark.parametrize("fala, pede", [
    ("Olá, vim pelo anúncio. Gostaria de saber mais do auxílio acidente.", True),          # R1
    ("Não é BPC, é auxílio acidente mesmo", True),                                         # R4
    ("É pra mim mesmo\nMas queria saber do auxílio acidente", True),                       # R5
    ("Não tenho advogado\nMas eu quero saber do auxílio acidente", True),                  # R20
    ("Queria ver se vocês conseguem mexer pra mim no auxílio acidente", True),
    ("Doutora boa tarde você trabalha com auxílio reclusão??", False),                     # pergunta: outro assunto
    ("eu recebi auxílio doença em 2020", False),
    ("quero saber se o auxílio doença que eu recebo atrapalha", False),
    ("quero saber do BPC pro meu filho", False),
    ("não recebo nada do INSS", False),
])
def test_pede_outro_beneficio_no_bpc(fala, pede):
    assert turno._pede_outro_beneficio([fala], "bpc_geral") is pede


def test_pede_outro_beneficio_por_familia():
    assert turno._pede_outro_beneficio(["queria o BPC do meu filho"], "auxilio_acidente")
    assert not turno._pede_outro_beneficio(["queria saber do auxílio acidente"], "auxilio_acidente")
    assert not turno._pede_outro_beneficio(["Não é BPC, é auxílio acidente"], "previdenciario")


async def test_outro_beneficio_pelo_texto_avisa_uma_vez_e_tira_a_ia():
    # Pedido do dono (07/12): o aviso de outro benefício sempre tira a IA (com a etiqueta), em todos os produtos. A
    # resposta deste turno sai e a pausa vem depois dela (como no anúncio de outro produto).
    modelo, saida = await turno_com(["Olá, vim pelo anúncio. Gostaria de saber mais do auxílio acidente."], prod=GERAL)
    assert "outro_beneficio" in saida.sinais and saida.mensagens
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "sinal:outro_beneficio")
    evento = next(e for e in saida.eventos if e["tipo"] == "sinal_outro_beneficio")
    assert evento["detalhe"].get("pausa") is not False
    assert saida.fatos_depois.get(turno.MARCA_AVISO_OUTRO_BENEFICIO)
    assert any(p["papel"] == "etapa" for p in modelo.pedidos)                    # o turno foi respondido pela etapa
    # uma vez por conversa
    _, saida = await turno_com(["Não é BPC, é auxílio acidente mesmo"], prod=GERAL,
                               fatos={turno.MARCA_AVISO_OUTRO_BENEFICIO: True})
    assert "outro_beneficio" not in saida.sinais and saida.estado_lead is None
    _, saida = await turno_com(["É pra mim mesmo"], prod=GERAL)
    assert saida.estado_lead is None and "outro_beneficio" not in saida.sinais


async def test_outro_beneficio_do_extrator_segue_pausando_como_hoje():
    _, saida = await turno_com(["Não é BPC, é auxílio acidente mesmo"], prod=GERAL,
                               extracao=extrai(sinais_=["outro_beneficio"]))
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "sinal:outro_beneficio")
    assert not any(e["tipo"] == "sinal_outro_beneficio" and e["detalhe"].get("pausa") is False for e in saida.eventos)


# ---------------------------------------------------------------- Closer do BPC recusado (B0392, rodadas 26 a 28)
BENEFICIOS = "✅ Renda fixa de um salário mínimo todo mês.\n\n✅ Não precisa ter contribuído com o INSS."


@pytest.mark.parametrize("fala, textos, notificacao, barra", [
    (["Sim faria diferença", "Mas eu quero seguir com auxílio acidente não BPC"], [BENEFICIOS], "", True),
    (["Não queria saber do BPC não"], ["Os honorários são 30% só se aprovar. Faz sentido?"], "", True),
    (["Não queria saber do BPC não"], ["Entendi! A equipe vai ver o seu pedido."], "analise_humana", False),
    (["Não queria saber do BPC não"], ["Entendi, você não quer o BPC. A equipe vai ver o seu pedido."], "", False),
    (["Sim entendi"], [BENEFICIOS], "", False),
])
def test_segue_vendendo_bpc(fala, textos, notificacao, barra):
    assert turno._segue_vendendo_bpc(entrada(fala, etapa="closer"), textos, notificacao) is barra


async def test_trava_leve_do_closer_que_segue_vendendo_o_bpc():
    _, saida = await turno_com(["Não queria saber do BPC não"],
                               [resposta(BENEFICIOS), resposta("Entendi! A equipe vai ver o seu pedido.",
                                                               notificacao="analise_humana")],
                               etapa="closer")
    assert "segue_vendendo_bpc" in codigos(saida)
    _, saida = await turno_com(["Não queria saber do BPC não"], [resposta(BENEFICIOS)], etapa="closer", prod=AA)
    assert "segue_vendendo_bpc" not in codigos(saida)


# ---------------------------------------------------------------- Maternidade: assunto trabalhista registrado
REGISTRADO = "Deixei registrado esse assunto para o escritório ver."


@pytest.mark.parametrize("fala, dispara", [
    ("minha empresa não depositou o FGTS", True),
    ("ainda não recebi a rescisão", True),
    ("foi uma demissão injusta, me mandaram embora grávida", True),
    ("quero entrar com processo trabalhista", True),
    ("fui demitida sem justa causa em março", False),         # fato do caso (desemprego), não assunto à parte
    ("trabalhei de carteira assinada até 2024", False),
])
async def test_assunto_trabalhista_avisa_sem_pausar_e_a_frase_passa(fala, dispara):
    _, saida = await turno_com([fala], [resposta(REGISTRADO + " Qual a data de nascimento do bebê?"),
                                        resposta("Qual a data de nascimento do bebê?")], prod=SM)
    assert ("assunto_trabalhista" in saida.sinais) is dispara and saida.estado_lead is None
    assert ("registrou_sem_passar" in codigos(saida)) is not dispara       # sem o aviso, a frase seria falsa
    if dispara:
        evento = next(e for e in saida.eventos if e["tipo"] == "sinal_assunto_trabalhista")
        assert evento["detalhe"]["pausa"] is False


async def test_assunto_trabalhista_avisa_uma_vez_por_conversa():
    _, saida = await turno_com(["e o FGTS?"], prod=SM, fatos={turno.MARCA_AVISO_TRABALHISTA: True})
    assert "assunto_trabalhista" not in saida.sinais