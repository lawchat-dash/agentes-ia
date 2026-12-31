"""31/12: as cinco causas que se repetiram na conferência geral (frases inventadas no mesmo formato)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.cerebro import situacoes as s, turno
from app.followup import agente as fu

BR = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 29, 15, 0, tzinfo=BR)


def ia(*textos):
    return [{"autor": "lead", "texto": "oi"}] + [{"autor": "você", "texto": t} for t in textos]


def entrada(novas, historico=(), **k):
    return SimpleNamespace(**{"novas": novas, "historico": list(historico), "agora": AGORA, "fatos": {}, "etapa": "closer", **k})


# ------------------------------------------------------------------ 1. ofereceu, o lead aceitou, a explicação tem de vir
@pytest.mark.parametrize("oferta,novas,triagem", [
    ("Ainda com dúvidas? Se quiser, posso te explicar o que costuma ser necessário pra seguir com o pedido.", ["Sim pode me explicar"], False),
    ("Quer que eu explique aqui como funciona o Auxílio-Acidente?", ["Eu recebi quando saí da firma", "quero"], True),
    ("Quer que eu continue por essa parte da CAT?", ["Sim"], False),
])
def test_explicacao_aceita(oferta, novas, triagem):
    assert "Explique AGORA" in s.linha_explicacao_aceita(ia(oferta), novas, triagem)


@pytest.mark.parametrize("oferta,novas", [
    ("Se quiser, posso te explicar o que costuma ser necessário.", ["Não precisa"]),
    ("Quer que eu explique como funciona a CAT?", ["quero", "mas agora estou ocupado"]),
    ("Em que ano foi o acidente?", ["Sim"]),
])
def test_explicacao_nao_aceita(oferta, novas):
    assert s.linha_explicacao_aceita(ia(oferta), novas) is None


def test_equipe_oferecida_e_aceita():
    casa = ia("Se preferir, a equipe pode conversar com você e explicar esse dado. *Você prefere esse contato?*")
    assert "analise_humana" in s.linha_equipe_aceita(casa, ["Sim"])
    assert s.linha_equipe_aceita(casa, ["Não, por aqui mesmo"]) is None
    assert s.linha_equipe_aceita(ia("A equipe pode falar com você por vídeo. Você prefere esse contato?"), ["Sim"]) is None
    assert s.linha_equipe_aceita(ia("A equipe explica no contrato. Posso começar a sua ficha?"), ["Sim"]) is None


def test_desculpa_pela_demora_nao_e_pedido_de_tempo():
    casa = ia("Posso explicar os honorários?")
    assert turno._aceitou_e_se_desculpou(entrada(["Sim", "Desculpa é que tô meio ocupado"], casa))
    assert not turno._aceitou_e_se_desculpou(entrada(["Tô meio ocupado"], casa))
    assert not turno._aceitou_e_se_desculpou(entrada(["Sim", "agora tô ocupado, depois eu vejo"], casa))


# ------------------------------------------------------------------ 2. a data que o lead deu
@pytest.mark.parametrize("fala,dia", [
    ("Vamos deixar para dia 1º de janeiro, tá bom?", (1, 1)),
    ("Estou de férias, só volto de viagem dia 06/01", (1, 6)),
    ("A loja está fechada, só depois dos dias final de ano", (1, 5)),
    ("Posso te enviar quinta feira ok", (12, 31)),
])
def test_dia_pedido(fala, dia):
    e = entrada([fala], ia("Qual dia fica melhor para retomarmos?"))
    assert turno._pediu_outro_dia(e.novas, e.historico) or turno._deu_a_data_da_volta(e)
    quando = AGORA + timedelta(hours=turno._horas_ate_o_dia(e))
    assert (quando.month, quando.day) == dia
    alvo = fu.esperar_ate([{"autor": "lead", "texto": fala, "quando": AGORA}], AGORA, AGORA)
    assert (alvo[0].month, alvo[0].day) == dia


@pytest.mark.parametrize("fala", ["Vou fazer a cirurgia dia 10/01, depois do dia 10 fico parado", "Foi depois do dia 5 de março que eu caí",
                                  "Voltei a trabalhar dia 04/01", "Só depois da perícia do dia 08/01"])
def test_relato_com_data_nao_adia(fala):
    assert not turno._deu_a_data_da_volta(entrada([fala], ia("O que aconteceu?")))


def test_enviar_na_quinta_na_triagem_e_resposta_e_a_cobranca_espera():
    e = entrada(["Posso te enviar na quinta"], ia("Você tem algum documento médico?"))
    assert not turno._deu_a_data_da_volta(e) and not turno._pediu_outro_dia(e.novas, e.historico)
    assert fu.esperar_ate([{"autor": "lead", "texto": "No domingo eu vou lá e pegarei o papel", "quando": AGORA}], AGORA, AGORA)[0].day == 3


def test_mais_tranquilo_espera_dois_dias():
    assert fu.espera_na_fala("Na hora que eu tiver mais tranquilo eu te chamo") == 48


@pytest.mark.asyncio
async def test_pausa_curta_vai_para_a_hora_dita_e_nao_soma():
    from app.followup import servico
    feito = {}

    class Pool:
        async def execute(self, sql, *args):
            feito.update(sql=sql, args=args)
            return "UPDATE 1"
    assert await servico.adiar_ate(Pool(), "l", AGORA, AGORA) == 1
    assert "greatest(agendado_para, $2)" in feito["sql"] and feito["args"][1] == AGORA


# ------------------------------------------------------------------ 3. dúvida que decide
@pytest.mark.parametrize("fala,trecho", [
    ("Os 30% são sobre o valor bruto ou líquido?", "regras do contrato"),
    ("Existem despesas adicionais além das parcelas?", "regras do contrato"),
    ("E se eu desistir no meio?", "regras do contrato"),
    ("Antes de assinar gostaria de saber dos riscos", "riscos de assinar"),
    ("Vocês têm parceria com engenheiros?", "parceria"),
    ("Se eu ajudar a pessoa eu vou ganhar comissão?", "parceria"),
])
def test_duvida_que_decide(fala, trecho):
    assert any(trecho in l for l in s.linhas_da_duvida_que_decide([], [fala], True))


@pytest.mark.parametrize("fala", ["Quase desisti de procurar, será que tenho direito?", "deu problema para assinar", "o problema é assinar minha carteira em março", "eu recebia comissão da empresa",
                                  "qual o valor?"])
def test_duvida_comum_nao_muda(fala):
    assert s.linhas_da_duvida_que_decide([], [fala], True) == []


def test_segunda_duvida_deixada_para_depois_chama_a_equipe():
    casa = ia("Esse detalhe o escritório explica certinho quando cuidar do seu caso.")
    assert "analise_humana" in s.linhas_da_duvida_que_decide(casa, ["e quanto tempo dura isso?"], False)[0]
    assert s.linhas_da_duvida_que_decide(casa, ["foi em 2019"], False) == []


@pytest.mark.parametrize("fala,trecho", [("Vou ter que me deslocar para a audiência?", "presencial"), ("Como eu faço para prorrogar?", "135"),
                                         ("Eu recebo o décimo terceiro?", "abono anual"), ("E o seguro obrigatório?", "DPVAT")])
def test_duvidas_com_resposta(fala, trecho):
    assert any(trecho in l for l in s.linhas_de_duvida([fala]))


# ------------------------------------------------------------------ 4. advogado
def test_acha_que_assinou_com_outro():
    casa = ia("Você chegou a assinar contrato ou procuração com essa advocacia?")
    assert s.acha_que_assinou(casa, ["Provavelmente sim, faz um tempo"])
    assert s.acha_que_assinou(casa, ["Eu acho que eu assinei sim"])
    assert not s.acha_que_assinou(casa, ["Acho que não assinei"])
    assert not s.acha_que_assinou(ia("Você tem laudo?"), ["Acho que sim"])


def test_advogado_que_esta_recorrendo():
    assert turno._ADVOGADO_NA_FALA.search("negaram e o advogado esta tentando recorrer")
    assert not turno._ADVOGADO_NA_FALA.search("quero um advogado para recorrer")


def test_conseguiu_o_loas():
    assert s.recebe_bpc_proprio([], ["ano passado eu consegui o loas"])
    assert not s.recebe_bpc_proprio([], ["nunca consegui o loas"])
    assert not s.recebe_bpc_proprio([], ["consegui o loas da minha mãe"])


# ------------------------------------------------------------------ 5. motivo certo para quem paga o MEI
def test_motivo_de_quem_contribui_por_conta():
    linha = s.linha_do_motivo({"vinculo_na_data": "mei_autonomo_ci"})
    assert "por conta própria" in linha and "NÃO diga que ele não estava coberto" in linha
    assert s.linha_do_motivo({"vinculo_na_data": "desempregado"}) == s.LINHA_MOTIVO_DA_COBERTURA
    assert turno._motivo_inventado(["O auxílio-acidente não é pago a quem contribui por conta própria."], {}) is None
