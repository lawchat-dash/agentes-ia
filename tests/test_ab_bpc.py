"""A/B de conversas reais do BPC (29/11): travas leves que valem para todos os produtos (disse que passou para a equipe
sem passar, falou do canal de atendimento, apresentou-se de novo) e as respostas curtas que combinam com a pergunta."""
from __future__ import annotations

import pytest

from app.cerebro import turno
from tests.test_noite_motor_4 import SM, codigos, entrada, extrai, resposta, turno_com

APRESENTOU = [{"autor": "você", "texto": "Oi! Aqui é a Júlia, do Escritório Teste. É para você?"}]


# ---------------------------------------------------------------- 1. disse que passou o caso para a equipe
@pytest.mark.parametrize("texto", [
    "Deixei registrado o seu caso aqui.",
    "Já passei para a equipe, tá?",
    "Encaminhei para a equipe o que você me contou.",
    "A equipe já está com o seu caso.",
    "Já encaminhei o seu caso para o advogado.",
    "Vou passar as suas informações para a nossa equipe.",
    "Deixei tudo registrado.",
])
def test_registrou_sem_passar_dispara(texto):
    assert turno._registrou_sem_passar([texto], "", "", "", [])


@pytest.mark.parametrize("texto", [
    "Assim que você mandar o laudo, eu passo para a equipe.",
    "Quando chegar o documento, vou passar para a equipe analisar.",
    "A equipe vai analisar tudo com cuidado depois.",
    "Ele tem laudo? Deixei anotado que ele tem 7 anos.",
    "Pode me mandar o laudo por aqui?",
])
def test_registrou_sem_passar_nao_dispara(texto):
    assert not turno._registrou_sem_passar([texto], "", "", "", [])


def test_registrou_com_passagem_ferramenta_notificacao_ou_sinal_nao_dispara():
    texto = ["Já passei para a equipe."]
    assert not turno._registrou_sem_passar(texto, "closer", "", "", [])
    assert not turno._registrou_sem_passar(texto, "", "zapsign", "", [])
    assert not turno._registrou_sem_passar(texto, "", "", "analise_humana", [])
    assert not turno._registrou_sem_passar(texto, "", "", "", ["quer_humano"])
    # sinal do motor que avisa a equipe: o "já avisei a equipe" do prompt é verdade
    for sinal in ("cliente_antigo", "outro_beneficio", "quer_videochamada", "dificuldade_assinatura"):
        assert not turno._registrou_sem_passar(["Já avisei a equipe, tá?"], "", "", "", [sinal])
    assert turno._registrou_sem_passar(["Já avisei a equipe, tá?"], "", "", "", [])


async def test_cliente_antigo_avisa_a_equipe_e_nao_dispara():
    _, saida = await turno_com(["já sou cliente de vocês"], resposta("Já avisei a equipe, tá? Ele tem laudo?"),
                               extracao=extrai(sinais_=["cliente_antigo"]))
    assert "cliente_antigo" in saida.sinais
    assert "registrou_sem_passar" not in codigos(saida)


async def test_trava_leve_registrou_sem_passar():
    _, saida = await turno_com(["ele tem 7 anos"], [resposta("Deixei registrado o seu caso. Ele tem laudo?"),
                                                    resposta("Entendi. Ele tem laudo?")])
    assert "registrou_sem_passar" in codigos(saida) and saida.estado_lead is None
    assert any(turno.ORIENTACAO_REGISTROU_SEM_PASSAR in r["orientacao"] for t in saida.reprovacoes for r in t)


# ---------------------------------------------------------------- 2. falou do canal de atendimento
@pytest.mark.parametrize("texto", [
    "Vamos seguir por aqui mesmo, pelo WhatsApp. Ele tem laudo?",
    "É tudo pelo WhatsApp mesmo, sem sair de casa.",
    "Fazemos tudo por mensagem.",
    "O atendimento é só por mensagem.",
    "A gente conduz tudo por mensagem, fique tranquila.",
    "O atendimento é só online por aqui.",
])
def test_falou_do_canal_dispara(texto):
    assert turno._falou_do_canal([texto], ["ele tem 7 anos"])


@pytest.mark.parametrize("texto, novas", [
    ("Pode mandar por aqui mesmo!", ["posso mandar o laudo por aqui?"]),
    ("Pode mandar o laudo pelo WhatsApp mesmo.", ["tenho o laudo"]),
    ("Pode, é tudo por aqui mesmo, não precisa vir.", ["preciso ir aí no escritório?"]),
    ("O atendimento é só por mensagem, combinado?", ["vocês podem me ligar?"]),
    ("Entendi. Ele tem laudo?", ["ele tem 7 anos"]),
])
def test_falou_do_canal_nao_dispara(texto, novas):
    assert not turno._falou_do_canal([texto], novas)


def test_canal_pedido_pelo_escritorio_ou_pela_linha_do_sistema_nao_dispara():
    vantagem = "Atendimento simples e 100% online."
    assert turno._falou_do_canal([vantagem], ["e como funciona?"])
    assert not turno._falou_do_canal([vantagem], ["e como funciona?"], fonte="ETAPA 3: • Atendimento simples e 100% online.")
    presencial = "É mais rápido, e a gente conduz tudo por mensagem, do começo ao fim."
    assert not turno._falou_do_canal([presencial], ["quero ir no escritório"], sinais=["atendimento_presencial"])
    assert not turno._falou_do_canal([presencial], ["ok"], sinais=["atendimento_presencial"])


async def test_trava_leve_falou_do_canal():
    _, saida = await turno_com(["ele tem 7 anos"], [resposta("A gente conduz tudo por mensagem. Ele tem laudo?"),
                                                    resposta("Entendi. Ele tem laudo?")])
    assert "falou_do_canal" in codigos(saida) and saida.estado_lead is None


# ---------------------------------------------------------------- 3. apresentou-se de novo
@pytest.mark.parametrize("texto", [
    "Sou a Júlia, e vou te ajudar. Ele tem laudo?",
    "Me chamo Júlia. Ele tem laudo?",
    "Aqui é a Júlia, assessora do escritório.",
    "Aqui é a Carla, assessora do escritório.",
])
def test_apresentou_de_novo_dispara(texto):
    assert turno._apresentou_de_novo(entrada(["ele tem 7 anos"], historico=APRESENTOU), [texto])


def test_apresentou_de_novo_nao_dispara():
    # primeira apresentação (nada no histórico), resposta comum, pergunta de identidade e boas-vindas de quem assumiu
    sem = [{"autor": "você", "texto": "Como posso te ajudar?"}]
    assert not turno._apresentou_de_novo(entrada(["oi"], historico=sem), ["Aqui é a Júlia, do Escritório Teste."])
    assert not turno._apresentou_de_novo(entrada(["ele tem 7 anos"], historico=APRESENTOU), ["Entendi. Ele tem laudo?"])
    assert not turno._apresentou_de_novo(entrada(["quem tá falando?"], historico=APRESENTOU),
                                         ["Aqui é Júlia, da equipe do escritório Escritório Teste."])
    assert not turno._apresentou_de_novo(entrada(["você é robô?"], historico=APRESENTOU), ["Sou a Júlia, da equipe."])
    assert not turno._apresentou_de_novo(entrada(["ok"], historico=APRESENTOU), ["Sou a Júlia."], boas_vindas=True)
    # o lead dizendo o nome dele no histórico não é apresentação da IA
    do_lead = [{"autor": "lead", "texto": "me chamo Júlia"}, {"autor": "você", "texto": "É para você?"}]
    assert not turno._apresentou_de_novo(entrada(["sim"], historico=do_lead), ["Sou a Júlia, prazer!"])


async def test_trava_leve_apresentou_de_novo():
    _, saida = await turno_com(["sim"], [resposta("Sou a Júlia, do Escritório Teste. Quantos anos ele tem?"),
                                         resposta("Certo! Quantos anos ele tem?")], historico=APRESENTOU)
    assert "apresentou_de_novo" in codigos(saida) and saida.estado_lead is None


# ---------------------------------------------------------------- 4. resposta curta que combina com a pergunta
def _sem_resposta(fala, pergunta):
    saida = turno.Saida(situacao="", motivo="", etapa_antes="sdr", etapa_depois="sdr")
    return turno._linha_sem_resposta(entrada([fala], historico=[{"autor": "você", "texto": pergunta}]), saida)


def test_sim_pode_e_numero_da_idade_respondem_a_pergunta():
    assert _sem_resposta("Sim pode.", "É para você?") is None
    assert _sem_resposta("29", "Quantos anos?") is None
    assert _sem_resposta("29", "Quantos anos você tem?") is None
    assert _sem_resposta("29", "Ele tem laudo?") == turno.LINHA_SEM_RESPOSTA     # número solto a pergunta de sim ou não


def test_pergunta_curta_igual_seguida():
    historico = [{"autor": "você", "texto": "Entendi. É para você?"}]
    assert turno._pergunta_igual_seguida(entrada(["Sim pode."], historico=historico), ["Certo! É para você?"])
    # outra pergunta curta, e o lead que perguntou algo, ficam de fora
    assert not turno._pergunta_igual_seguida(entrada(["Sim pode."], historico=historico), ["Qual o nome dele?"])
    assert not turno._pergunta_igual_seguida(entrada(["é pra quem?"], historico=historico), ["É para você?"])


async def test_sim_pode_sem_linha_e_trava_da_pergunta_igual():
    historico = [{"autor": "você", "texto": "Entendi. É para você?"}]
    modelo, saida = await turno_com(["Sim pode."], [resposta("Certo! É para você?"), resposta("Ótimo! Qual a sua idade?")],
                                    historico=historico, prod=SM)
    assert turno.LINHA_SEM_RESPOSTA not in modelo.pedidos[-1]["conteudo"]
    assert "pergunta_igual_seguida" in codigos(saida) and saida.estado_lead is None
    modelo, _ = await turno_com(["29"], historico=[{"autor": "você", "texto": "Quantos anos?"}])
    assert turno.LINHA_SEM_RESPOSTA not in [p for p in modelo.pedidos if p["papel"] == "etapa"][0]["conteudo"]
