"""29/12 (teste do Burnout): quem não pode ouvir o áudio não ficou com dúvida; MEI que diz que nunca teve carteira já
respondeu. Falas inventadas."""
from __future__ import annotations

import pytest

from app.cerebro import turno
from tests.test_graves_20_12_e import AA, h
from tests.test_noite_motor_4 import conteudos, entrada, resposta, tipos, turno_com

ENTENDEU = "Conseguiu entender certinho como funciona o benefício?"


@pytest.mark.parametrize("fala", ["não consigo ouvir áudio agora", "não posso escutar agora", "não estou conseguindo ouvir"])
async def test_quem_nao_pode_ouvir_recebe_por_escrito_sem_perguntar_a_parte_confusa(fala):
    modelo, _ = await turno_com([fala], resposta("Sem problema!"), etapa="closer", historico=h(ENTENDEU))
    assert turno.ASSUNTO_DO_AUDIO in conteudos(modelo)[0]
    assert turno.LINHA_NAO_ENTENDEU not in conteudos(modelo)[0]


@pytest.mark.parametrize("fala", ["não entendi", "ouvi mas não entendi", "não consegui ouvir direito e não entendi", "Não"])
async def test_quem_nao_entendeu_continua_igual(fala):
    modelo, _ = await turno_com([fala], resposta("Vou explicar melhor."), etapa="closer", historico=h(ENTENDEU))
    assert "não ouviu o áudio que você" not in conteudos(modelo)[0]


async def test_audio_dos_honorarios_que_nao_ouviu_vai_por_escrito():
    modelo, _ = await turno_com(["não consigo ouvir agora"], resposta("Sem problema!"), etapa="closer",
                                historico=h("Conseguiu entender certinho as condições dos honorários?"))
    assert turno.ASSUNTO_DOS_HONORARIOS in conteudos(modelo)[0] and turno.ASSUNTO_DO_AUDIO not in conteudos(modelo)[0]


async def test_quem_nao_ouviu_os_honorarios_nao_vai_para_o_contrato():
    _, saida = await turno_com(["não consigo ouvir agora"], {**resposta("Vamos começar."), "transferir_para": "contratos"},
                               etapa="closer", historico=h("Conseguiu entender certinho as condições dos honorários?"))
    assert saida.etapa_depois == "closer"


def _saida(**fatos):
    return turno.Saida(fatos_depois=dict(fatos))


@pytest.mark.parametrize("fala,vinculo,passa", [
    ("nunca trabalhei registrada", "mei_autonomo_ci", True),
    ("nunca tive carteira assinada", "mei_autonomo_ci", True),
    ("nunca trabalhei registrada", "empregado_sem_registro", False),
    ("não sei te dizer", "mei_autonomo_ci", False),
    ("já trabalhei registrada numa loja", "mei_autonomo_ci", False),
])
def test_mei_que_nunca_teve_carteira_nao_e_perguntado_de_novo(fala, vinculo, passa):
    e = entrada([fala], etapa="sdr", historico=h("Só pra eu não errar: antes de ser MEI, você nunca trabalhou de carteira assinada?"))
    motivo = turno._desqualificacao_sem_motivo(e, AA, _saida(vinculo_na_data=vinculo), "desqualificado")
    assert (motivo is None) is passa
