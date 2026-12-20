"""19/12 (dono): ao voltar depois da equipe a IA segue de onde ela parou, combina quem quer falar outro dia e não pede dado
a quem acabou de recusar. Conversas reais: Sousa & Costa 9687e620 e 5ec321cc, Paloma eba454ba."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.cerebro import turno
from app.cerebro.contexto import agora_em_brasilia
from app.followup import agente as agente_fu
from tests.test_recorte_rajada_14_12 import ModeloFalso, entrada_sm, resposta

OFERTA = {"autor": "você", "texto": "Pode conversar com calma. Posso retomar com você daqui a alguns dias?"}
EQUIPE = [{"autor": "lead", "texto": "oi"},
          {"autor": "atendente", "texto": "Conseguiu entender como funciona nosso honorários?"}, {"autor": "lead", "texto": "Sim"},
          {"autor": "atendente", "texto": "O senhor conseguiu conversar em casa e podemos seguir com a formalização?"}]


def _entrada(novas, historico=(), agora=None):
    return turno.Entrada(escritorio="X", agente="Ana", etapa="sdr", novas=list(novas), historico=list(historico), agora=agora)


@pytest.mark.parametrize("novas", [["Vou aguasdar uhs dias", "Boa noite"], ["Vou esperar uns dias"], ["Na segunda-feira voltamos a conversar"],
                                   ["Podemos falar segunda-feira, aí marcar um horário, se eu quiser eu vou lá no seu escritório"],
                                   ["vamos conversar amanhã"], ["a gente fala semana que vem"]])
def test_pedido_de_outro_dia(novas):
    assert turno._combinou_outro_dia(_entrada(novas, [{"autor": "você", "texto": "Qual era a sua profissão?"}]))


@pytest.mark.parametrize("novas", [["Sim"], ["Segunda cirurgia foi em 2020"], ["Vou falar da segunda cirurgia"], ["Trabalho de segunda a sexta"],
                                   ["Segunda a gente fala, mas quanto custa?"], ["fiquei uns dias internado"],
                                   ["Posso falar com a doutora?"], ["sim, amanhã faz 2 anos do acidente"], []])
def test_nao_e_pedido_de_outro_dia(novas):
    assert not turno._combinou_outro_dia(_entrada(novas, [{"autor": "você", "texto": "Qual era a sua profissão?"}]))


def test_sim_a_oferta_de_retomar_depois_e_combinado():
    assert turno._combinou_outro_dia(_entrada(["Sim"], [OFERTA]))
    assert turno._horas_ate_o_dia(_entrada(["Sim"], [OFERTA])) == 72
    assert not turno._combinou_outro_dia(_entrada(["Sim, foi em 2020"], [OFERTA]))
    assert not turno._combinou_outro_dia(_entrada(["Sim"], [{"autor": "você", "texto": "Podemos retomar agora ou amanhã?"}]))


def test_follow_up_espera_o_dia_que_o_lead_disse():
    sabado = agora_em_brasilia(datetime(2026, 12, 19, 15, 9))
    sidney = ["Podemos falar segunda-feira, aí marcar um horário, se eu quiser eu vou lá no seu escritório, eu tenho a perícia"]
    assert turno._horas_ate_o_dia(_entrada(sidney, agora=sabado)) == 42          # segunda, 9 h
    assert turno._horas_ate_o_dia(_entrada(["Vou aguasdar uhs dias", "Boa noite"], agora=sabado)) == 72


async def test_combinar_outro_dia_nao_vira_pergunta_do_roteiro():
    modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": {}},
                          "etapa": resposta("Combinado, Antônio. Falamos daqui a alguns dias.", "Em que mês e ano aconteceu o acidente?")})
    saida = await turno.processar(modelo, entrada_sm(["Sim"], historico=EQUIPE + [{"autor": "lead", "texto": "Vou esperar"}, OFERTA]))
    assert [m["texto"] for m in saida.mensagens] == ["Combinado, Antônio. Falamos daqui a alguns dias."]
    assert saida.contexto["pausa_temporaria"] == {"horas": 72}
    pedidos = [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"]
    assert turno.LINHA_OUTRO_DIA in pedidos[0] and not any("terminou sem pergunta" in p for p in pedidos)


async def test_aviso_da_equipe_continua_depois_da_primeira_resposta():
    async def conteudo(historico):
        modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": {}}, "etapa": resposta("Certo! Podemos seguir?")})
        await turno.processar(modelo, entrada_sm(["tenho uma dúvida"], historico=historico))
        return [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"][0]
    depois = EQUIPE + [{"autor": "lead", "texto": "Ainda não"}, {"autor": "você", "texto": "Sem pressa. Ficou alguma dúvida?"}]
    assert turno.LINHA_EQUIPE_HA_POUCO in await conteudo(depois) and turno.LINHA_DEPOIS_DA_EQUIPE in await conteudo(EQUIPE)
    so_ia = [{"autor": "lead", "texto": "oi"}, {"autor": "você", "texto": "Qual o seu nome?"}]
    assert turno.PONTO_DA_EQUIPE not in await conteudo(so_ia)


def test_recusou_os_dados_nao_recebe_outro_pedido_de_dado():
    entrada = turno.Entrada(escritorio="X", agente="Ana", etapa="contratos", novas=["Ele não quer", "E eu não vou te dar meus dados"])
    saida = turno.Saida()
    assert turno._recusa_dados_pelo_chat(entrada, saida) is None and saida.contexto["recusou_dados_agora"]
    msgs = [{"tipo": "midia", "url": "https://x/golpe.ogg"},
            {"tipo": "texto", "texto": "Entendo o seu receio. Os dados ficam protegidos. Qual é o CPF do Lucca?"},
            {"tipo": "texto", "texto": "Agora me passa seu nome completo, por favor?"}]
    final = turno._sem_pedir_dados(entrada, saida, msgs, "contratos")
    assert [m.get("texto") for m in final] == [None, "Entendo o seu receio. Os dados ficam protegidos."]
    assert [m["texto"] for m in turno._sem_pedir_dados(entrada, saida, msgs[2:], "contratos")] == [turno.PERGUNTA_DO_RECEIO]
    assert turno._pergunta_de_reserva(entrada, saida, True, True) == turno.PERGUNTA_DO_RECEIO


def test_dados_do_escritorio_ficam_na_resposta():
    texto = "Sousa e Costa Advogados\nCNPJ: 44.326.345/0001-05\nEndereço: R. Rebelo Horta, 104\nO que deixou você com receio?"
    msgs = [{"tipo": "texto", "texto": texto}]
    assert turno._sem_pedir_dados(_entrada(["x"]), turno.Saida(), msgs, "contratos") == msgs


def test_nao_conseguir_mandar_agora_nao_e_recusa():
    saida = turno.Saida()
    turno._recusa_dados_pelo_chat(turno.Entrada(escritorio="X", agente="Ana", etapa="contratos",
                                                novas=["não consigo mandar os documentos agora"]), saida)
    assert not saida.contexto.get("recusou_dados_agora")


def test_follow_up_retoma_a_proposta_da_equipe():
    conversa = [{**m, "autor": {"atendente": "humano", "você": "ia"}.get(m["autor"], m["autor"])} for m in EQUIPE] \
        + [{"autor": "lead", "texto": "Depois falamos"}, {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"}]
    ponto = agente_fu.ponto_da_retomada(conversa, "sdr")
    assert "retome a proposta dela" in ponto and "PERGUNTA PENDENTE" not in ponto
    assert "PERGUNTA PENDENTE" in agente_fu.ponto_da_retomada(conversa, "contratos")


async def test_outro_dia_nao_leva_o_audio_da_etapa():
    """Sousa & Costa 6d9055fb: "Na segunda-feira voltamos a conversar" e o áudio da explicação ia junto."""
    modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": {}},
                          "etapa": resposta("https://x.supabase.co/storage/v1/object/public/m/audio/03-como-funciona.ogg",
                                            "Combinado, até segunda.")})
    saida = await turno.processar(modelo, entrada_sm(["Na segunda-feira voltamos a conversar"], historico=EQUIPE))
    assert [(m["tipo"], m.get("texto")) for m in saida.mensagens] == [("texto", "Combinado, até segunda.")]
