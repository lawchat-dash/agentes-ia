"""Causas da queda de contratos de 23 a 26/12: insistir no que o lead não lembra ou não tem, passar por cima do dia combinado, pausar quem
disse sim à ficha, contrato com erro sem ninguém falar a verdade ao lead; e o que apareceu na conta com TramitaSign."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest

from app.cerebro import situacoes as s, turno as t
from app.contrato import assinador, dados as cdados
from app.followup import agente as a
from app.pipeline import Atendimento as Pipeline

SP = timezone(timedelta(hours=-3))
SABADO = datetime(2026, 12, 26, 14, tzinfo=SP)
PEDE_DATA = "Qual foi a última vez que você trabalhou de carteira assinada antes do acidente? Me diz o mês e o ano, pode ser aproximado."


def ia(texto):
    return {"autor": "você", "texto": texto}


def lead(texto):
    return {"autor": "lead", "texto": texto}


def entrada(historico, *novas, etapa="closer"):
    return N(historico=historico, novas=list(novas), etapa=etapa, agora=SABADO)


# --- 1. não lembra, não tem
@pytest.mark.parametrize("fala", [
    "Não lembro", "Puxa, nao lembro nao. Acho que em casa eu vejo isso",
    "Olha, é complicado. Eu não sei o mês, também não lembro o ano da saída daquele emprego."])
def test_nao_lembra_conta_na_primeira_e_na_segunda(fala):
    assert s.vezes_sem_lembrar_da_saida([ia(PEDE_DATA)], [fala]) == 1
    assert not s.nao_lembra_da_saida([ia(PEDE_DATA)], [fala])
    assert s.nao_lembra_da_saida([ia(PEDE_DATA), lead(fala), ia(PEDE_DATA)], ["Não lembro"])


def test_quem_deu_o_ano_nao_conta_como_nao_lembra():
    assert s.vezes_sem_lembrar_da_saida([ia(PEDE_DATA)], ["O mês eu não lembro, mas foi em 2019"]) == 0


def test_papel_que_nao_tem():
    pede = ia("Você tem algum documento da época que comprove o trabalho na roça?")
    assert s.disse_que_nao_tem_papel([pede, lead("Tenho não")])
    assert not s.disse_que_nao_tem_papel([pede, lead("Tenho não"), ia("Certo. Qual era a profissão?"), lead("achei um laudo aqui")])
    assert not s.disse_que_nao_tem_papel([ia("Você já tem advogado?"), lead("Não")])


def _toque(**k):
    return N(familia="auxilio_acidente", etapa="sdr", nome="Pedro", fatos={}, enviados=[], atual="", **k)


def test_lembrete_nao_pede_o_papel_de_novo():
    historico = [ia("Você tem algum documento da época que comprove o trabalho na roça?"), lead("Tenho não")]
    motivo = a.problema_da_mensagem(["Pedro, algum familiar tem algum registro ou documento da roça?"], historico, "", _toque())
    assert motivo and "documento" in motivo


def test_lembrete_nao_insiste_no_mes_com_o_ano_dito():
    pergunta = ["Foi mais no começo, no meio ou no fim de 2021?"]
    assert a.pergunta_o_que_ja_sabe(["Você lembra em que mês de 2021 aconteceu?"], {"acidente_ano": "2021"})
    assert a.pergunta_o_que_ja_sabe(pergunta, {"acidente_ano": "2021"})
    # Período de Graça: o mês faz parte da conta
    assert not a.pergunta_o_que_ja_sabe(pergunta, {"acidente_ano": "2021", "vinculo_na_data": "sem_vinculo"})
    assert not a.pergunta_o_que_ja_sabe(["Em que mês você saiu do emprego?"], {"acidente_ano": "2021"})


# --- 2. dia combinado
def test_segunda_e_melhor():
    fala = "Na segunda e melhor, vou ver isso com a minha filha"
    assert t._pediu_outro_dia([fala], [ia("Você quer conhecer as condições dos honorários?")])
    assert a.quando_pediu([fala], SABADO) == datetime(2026, 12, 28, 9, tzinfo=SP)


def test_depois_da_virada_do_ano():
    novas = ["Entao nos falamos quando eu voltar de viagem", "Depois da virada de ano novo"]
    assert t._pediu_outro_dia(novas, []) and a.quando_pediu(novas, SABADO) == datetime(2027, 1, 5, 9, tzinfo=SP)
    assert not a.pediu_outro_dia("Queria informações, eu esperava isso depois do ano novo.")


@pytest.mark.parametrize("fala", ["Ok fico no aguardo", "👍", "Ok", "Pra vc tambem, boas festas",
                                  "[O lead enviou uma figurinha. Trate como reação, não como informação do caso.]"])
def test_ok_ao_combinado_nao_traz_o_roteiro_de_volta(fala):
    historico = [ia("Posso te explicar?"), lead("Podemos nos falar na segunda feira?"), ia("Combinado, Carlos! Te chamo na segunda-feira.")]
    e = entrada(historico, fala)
    assert t._ok_ao_dia_combinado(e) and t._horas_do_combinado(e) == 43


@pytest.mark.parametrize("fala", ["Quero seguir agora", "Quanto custa?", "Trabalhava de pedreiro"])
def test_quem_volta_com_assunto_segue_a_conversa(fala):
    assert not t._ok_ao_dia_combinado(entrada([lead("segunda a gente fala"), ia("Combinado! Te chamo na segunda-feira.")], fala))


def test_figurinha_depois_da_despedida_fica_sem_resposta():
    historico = [lead("Mais tarde eu te chamo"), ia("Claro, com calma. Quando puder, é só me chamar aqui."),
                 lead("Certo"), ia("Combinado! Fico no aguardo por aqui 😊")]
    assert t._despedida_ja_dada(entrada(historico, "[O lead enviou uma figurinha. Trate como reação, não como informação do caso.]"))


# --- 3. sim à ficha
def _trocar(de, para, feitas):
    async def contar(_id, _horas):
        return feitas
    saida = N(etapa_antes=de, etapa_depois=para, estado_lead=None, motivo_estado=None, motivo="", mensagens=[], fatos_novos=[], eventos=[])
    eu = N(repo=N(trocas_da_ia=contar), LIMITE_TROCAS_IA_24H=Pipeline.LIMITE_TROCAS_IA_24H, TROCAS_PARA_O_CONTRATO=Pipeline.TROCAS_PARA_O_CONTRATO)
    asyncio.run(Pipeline._limitar_trocas(eu, N(mensagens_fixas={}, fatos={}, historico=[], novas=[]), N(id="x"), saida))
    return saida


def test_sim_a_ficha_nao_pausa():
    assert _trocar("closer", "contratos", 4).etapa_depois == "contratos"
    assert _trocar("contratos", "assinatura", 5).estado_lead is None
    assert _trocar("closer", "contratos", 8).estado_lead == "pausado"        # vai e volta de verdade ainda vai para a equipe


# --- 4. contrato com erro
def test_contrato_com_erro_nao_promete_link():
    assert "link" not in cdados.TEXTOS["equipe_envia"] and "em breve" not in cdados.TEXTOS["equipe_envia"]
    for ruim in ("Pode ficar tranquilo. O documento segue em finalização por aqui.", "Estamos finalizando o seu documento.",
                 "Você recebeu alguma mensagem nova com as orientações para assinar?", "O contrato já foi enviado."):
        assert s.promete_o_contrato([ruim])
    assert not s.promete_o_contrato(["Bom dia! A nossa equipe está cuidando do seu contrato e fala com você por aqui."])


# --- TramitaSign
def _validar(**k):
    base = {"nome": "Maria Teste Silva", "cpf": "529.982.247-25"}
    return cdados.validar_dados({**base, **k}, "11999998888", ["nome", "cpf"])[0]


def test_email_com_acento_e_consertado():
    assert _validar(email="Exêmplo@exemplo.com.br")["email"] == "exemplo@exemplo.com.br"
    assert "email" not in _validar(email="não tenho")


def test_profissao_sem_o_local_do_trabalho():
    assert _validar(profissao="vigilante patrimonial, na empresa Alfa, no Banco Beta, escala 5x2")["profissao"].lower() == "vigilante patrimonial"
    assert _validar(profissao="pedreiro, pintor")["profissao"] == "pedreiro, pintor"


RESUMO = ("Vamos confirmar juntos os seus dados:\nNome completo: Maria Teste Silva\nCPF: 529.982.247-25\nEndereço: Rua Exemplo, Centro, Cidade Exemplo/SP\n"
          "CEP: 01001-000\nNúmero: 1\nProfissão: vigilante\nEstá tudo certo para eu gerar o seu contrato?")


def test_falar_do_emprego_nao_refaz_o_resumo():
    for fala in ("A empresa Alfa virou Beta, a razão social foi mudada em 2015", "Trabalho no Banco Beta em uma escala 5x2",
                 "Trabalho atualmente no Banco Beta, como Vigilante Patrimonial"):
        assert s.so_conta_do_emprego([fala], "vigilante"), fala
    for fala in ("Agora trabalho numa loja e sou vendedor", "Não, o CEP da empresa é outro", "Sim", "O número é 107"):
        assert not s.so_conta_do_emprego([fala], "vigilante"), fala


def test_sim_depois_do_emprego_ainda_vale_para_o_resumo():
    historico = [ia(RESUMO), lead("Trabalho no Banco Beta em uma escala 5x2"), ia("Obrigada por contar! Posso gerar o seu contrato?")]
    assert "529.982.247-25" in t._bloco_do_resumo(entrada(historico, "Sim", etapa="contratos"))


def test_aviso_diz_o_nome_do_assinador():
    config = {"provedor": "tramitasign"}
    assert assinador.falar("⚠️ *ERRO NA ZAPSIGN: CONTRATO NÃO GERADO*, mas a ZapSign não gerou", config) == \
        "⚠️ *ERRO NO TRAMITASIGN: CONTRATO NÃO GERADO*, mas o TramitaSign não gerou"
    assert "ZAPSIGN" in assinador.falar("ERRO NA ZAPSIGN", {})
