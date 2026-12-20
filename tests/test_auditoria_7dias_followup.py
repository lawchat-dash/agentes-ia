"""Auditoria de 13 a 19/12 (1.756 leads), tema follow-up: só o que o follow-up com estratégia (dono, 20/12) ainda não
cobria. Falas reais encurtadas, sem dados pessoais."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import turno
from app.followup import agente

BRT = timezone(timedelta(hours=-3))
SEXTA = datetime(2026, 12, 18, 11, 0, tzinfo=BRT)
DATA = "Em que mês e ano aconteceu o acidente?"
ANUNCIO = "Olá! Sofri um acidente e gostaria de saber se possuo direito?"
HONORARIOS = "[mídia enviada: https://midia.invalid/04-honorarios.ogg]"


def _lead(t):
    return {"autor": "lead", "texto": t}


def _ia(t):
    return {"autor": "ia", "texto": t}


def _ate(fala, agora=SEXTA):
    espera = agente.esperar_ate([_ia(DATA), _lead(fala)], SEXTA, agora)
    return espera[0] if espera else None


@pytest.mark.parametrize("fala, dia, hora", [
    ("Sim eu posso mandar pra vc as 18:00 horas pq é a hora que vou tá chegando em casa", 18, 18),     # 504a435a
    ("Aí meio-dia eu respondo a senhora.", 18, 12),                                                   # 6581295e
    ("meu filho está chegando de viagem até às 16 horas eu te mando", 18, 16),                        # 8b3b1eae
    ("Então eu vou chegar em casa à noite, vou ler e vou assinar em casa.", 18, 19),                  # 43f4a13c
    ("Amanhã te chamo", 19, 11),                                                                      # c6d78808
    ("amanhã apartir das 11:40", 19, 11),                                                             # b7cc904b
    ("assim que ele chegar, eu vou tirar a foto do documento dele e mando.", 19, 11),                 # dddb41aa
    ("vou dar uma olhada nos documentos e entro em contato ok", 19, 11),                              # 7e746b8e
    ("Só um instante estou no hospital com esposa", 19, 11),                                          # 9bbcc464
    ("Vou falar com meu esposo aí volto a falar com vc", 19, 11),                                     # 219f84ef
    ("Outra hora eu respondo vc pode ser?", 19, 11),                                                  # af314275
    ("estou dirigindo", 18, 15),                                                                      # d3485a9c
    ("Só vou ter o papel dia 30, só dia 30", 30, 9),
    ("vou esperar a perícia depois eu volto te procurar.", 25, 11)])                                   # 5b34d036
def test_a_espera_conta_da_hora_da_fala(fala, dia, hora):
    ate = _ate(fala)
    assert ate is not None and (ate.day, ate.hour) == (dia, hora), fala


def test_prazo_em_dias_vale_e_tem_teto():
    assert _ate("Então eu vou esperar mais uns 15 dias para poder entrar") == SEXTA + timedelta(days=15)            # a28695f0
    assert _ate("vou aguardar 90 dias") == SEXTA + timedelta(days=30)
    # Vencido o prazo, a retomada sai; a espera não é contada de novo.
    assert _ate("Aí meio-dia eu respondo a senhora.", SEXTA + timedelta(hours=2)) is None


@pytest.mark.parametrize("fala", [
    "O acidente foi às 18 horas, voltando do serviço", "Trabalho das 8 às 18 horas", "Foi em 2019", "sim", "Tenho 45 anos",
    "Depois do acidente eu passo mal quando ando", "Fiquei internado 15 dias", "quanto tempo demora?",
    "Fiquei 15 dias afastado pelo INSS", "Quando eu ando dói o joelho", "Não consigo trabalhar de noite",
    "Trabalhei até dia 10"])
def test_relato_nao_e_pedido_de_espera(fala):
    assert _ate(fala) is None


@pytest.mark.parametrize("fala, horas", [
    ("Então eu vou esperar mais uns 15 dias para poder entrar", 360), ("Aí meio-dia eu respondo a senhora.", 1),
    ("posso mandar às 18:00", 7), ("vou pensar um pouco", 48), ("por enquanto não posso", 48), ("mais tarde", 4),
    ("Não me mande mensagem por agora, vou cuidar da minha mãe; vou retomar sim", 720), ("semana que vem eu vejo", 168)])
def test_pausa_do_turno_le_a_hora_e_os_dias(fala, horas):
    assert turno.horas_da_pausa([fala], SEXTA) == horas


# ------------------------------------------------------------------ quem não deve receber retomada
def test_nao_le_presencial_engano_e_conversa_encerrada():
    assert agente.nao_sabe_ler([_lead("Eu sou analfabeto, não entendo muito bem isso")])                           # 2597c24d
    assert agente.nao_sabe_ler([_lead("Olá, não sei ler. Tem que ser por áudio.")])
    for fala in ("minha mãe é analfabeta", "meu filho não sabe ler", "eu não sei escrever direito",
                 "eu não sei escrever mensagem, só sei gravar áudio"):
        assert not agente.nao_sabe_ler([_lead(fala)]), fala
    for fala in ("Olha não faço nada assim tenho que ir no seu escritório", "Não só passo meus dados pessoalment"):
        assert agente.presencial_ou_desistiu(fala), fala
    for fala in ("não faço nada o dia todo, só fico em casa", "O INSS não faz nada por mim", "Eu tenho que ir no escritório?"):
        assert not agente.presencial_ou_desistiu(fala), fala
    assert agente.nao_quer_contato([_lead("Mandei mensagem para vocês errado")])
    assert agente.disse_que_nao_teve_acidente([_lead("na verdade não é sobre acidente. É sobre outro assunto.")])
    assert agente.casa_encerrou([_lead("para"), _ia("Tudo bem, vou encerrar por aqui.")])                          # ebe0a802
    assert not agente.casa_encerrou([_ia("Vou encerrar por aqui."), _lead("oi"), _ia("Oi! Posso te ajudar?")])


# ------------------------------------------------------------------ o que a retomada não diz
def test_aposentadoria_so_se_o_lead_falou_dela():
    h = [_lead("Batida de moto"), _ia("O acidente deixou alguma sequela?"), _lead("sinto dor")]
    pergunta = ["Oi! Vi aqui o seu caso. Você já se aposentou?"]
    assert "aposentadoria" in agente.retomada_insegura(pergunta, h, etapa="sdr")
    assert agente.retomada_insegura(pergunta, h + [_lead("vou me aposentar esse ano")], etapa="sdr") is None
    bpc = [_lead("é para minha mãe, BPC"), _ia("Alguém na casa sofreu acidente?")]
    assert not agente.aposentadoria_a_toa(["Alguém na casa recebe aposentadoria?"], bpc)
    assert not agente.aposentadoria_a_toa(["Você recebe algum benefício hoje, como auxílio-doença, aposentadoria ou outro?"], h)
    # A pergunta errada de uma retomada anterior não é a que fica pendente.
    assert agente.pergunta_pendente([*h, _ia("Na época do acidente, estava registrado?"), *map(_ia, pergunta)]).startswith("Na época")


def test_reacao_a_resposta_que_nao_veio():
    h = [_lead(ANUNCIO), _ia(DATA), _lead("2022")]
    for texto in ("Tudo bem. Agora me conta, qual era a sua profissão?", "Boa! Me conta só a idade da pessoa?",
                  "Tudo bem, vou seguir sem isso. Ficou alguma sequela?"):
        assert agente.retomada_insegura([texto], h, etapa="sdr"), texto
    for texto in ("Tudo bem com você? Ficou alguma sequela?", "Tudo bem, Ana? Ficou alguma sequela?"):
        assert agente.retomada_insegura([texto], h, etapa="sdr") is None, texto


def test_pergunta_do_opa_e_continua_trabalhando():
    h = [_lead("Opa"), _ia(DATA), _lead("Opa"), _ia("Pode me explicar o que quis dizer com \"Opa\"?")]
    assert "quis dizer" not in agente.ponto_da_retomada(h, "sdr")                                                  # 61a8ba67
    assert agente.retomada_insegura(["Oi! O que você quis dizer com \"Opa\"?"], h, etapa="sdr")
    texto = ["Oi! É um valor mensal que você recebe mesmo continuando a trabalhar. Quer ver o seu caso?"]
    assert agente.retomada_insegura(texto, [_lead("Depois do acidente não consegui trabalhar mais")], etapa="sdr")  # 16e3cbbb
    assert agente.retomada_insegura(texto, [_lead("trabalho de pedreiro até hoje")], etapa="sdr") is None


@pytest.mark.parametrize("fala, trava", [
    ("o medo de expor meus dados sem ter certeza da veracidade", "medo"), ("Vcs são honesto tem muito golpista", "medo"),
    ("4 salários + 30%??", "preco"), ("Não compensa", "preco"), ("Pq eu achei Meio puxado o valor", "preco"),
    ("Entendi, são 30% dos atrasados", None), ("Sim, entendi", None), ("Estou confiante em vocês", None),
    ("Não, tô com medo de desligar.", None), ("Cara, entendi sim", None), ("Eu ganhava 2 salários", None)])
def test_medo_e_preco_nao_recebem_pedido_de_dado(fala, trava):
    h = [_ia(HONORARIOS), _ia("Conseguiu entender as condições?"), _lead(fala), _ia("Posso começar a sua ficha?")]
    assert agente.trava_do_lead(h, "closer") == trava
    assert agente.trava_do_lead(h, "sdr") is None
    pede = agente.retomada_insegura(["Oi! Preciso do seu nome completo e CPF. Posso começar a ficha?"], h, etapa="closer")
    assert bool(pede) is bool(trava)
    assert ("não peça ficha" in agente.ponto_da_retomada(h, "closer")) is bool(trava)


def test_trava_acaba_quando_o_lead_aceita_ou_manda_o_dado():
    caro = [_ia(HONORARIOS), _lead("achei muito caro"), _ia("Entendo. Só paga se for aprovado. Ficou claro?")]
    assert agente.trava_do_lead(caro + [_lead("ok")], "closer") == "preco"
    for fala in ("Sim", "José da Silva Souza"):                                                                   # 75e1cb84
        assert agente.trava_do_lead(caro + [_lead(fala), _ia("Me passa o seu CPF?")], "contratos") is None


def test_campos_vazios():
    for h in ([], None, [_lead(None)], [_ia(None)], [_lead(""), _ia("")]):
        agente.reserva_da_retomada(h or [], "", None, None)
        agente.ponto_da_retomada(h or [], None)
        assert not agente.nao_sabe_ler(h) and not agente.casa_encerrou(h) and agente.trava_do_lead(h, "closer") is None
    assert agente.prazo_combinado(None, SEXTA) is None
