"""Revisão cética do plano do motor (noite): falsos positivos que calavam ou pausavam lead de verdade.

Lista numerada do lead e comentário sobre "mensagem automática" não são resposta automática; sintoma do TEA não é
risco à vida; confirmação curta ("Beleza", 👍) não é lote sem conteúdo; "tô no trabalho" de hoje não tira os áudios do
roteiro para sempre; o tempo fora do emprego (período de graça) é motivo de verdade no encerramento. Tudo com fakes;
nenhum dado é de lead real.
"""

from __future__ import annotations

from datetime import timedelta

from app.canal import helena
from app.cerebro import turno
from tests.test_noite_motor_5 import AGORA, MIDIAS, ROTEIRO, AUDIO, resposta, turno_com


def test_lista_numerada_do_lead_e_comentario_nao_sao_resposta_automatica():
    assert helena.ruido_do_lead("1- RG\n2- CPF\n3- comprovante de residência") is None
    assert helena.ruido_do_lead("Achei que era mensagem automática kkk") is None
    assert helena.ruido_do_lead("Agradecemos o seu contato. Retornaremos assim que possível.") == "resposta_automatica"
    assert helena.ruido_do_lead("Digite 1 para vendas\n2 - suporte\n3 - financeiro") == "resposta_automatica"


def test_sintoma_do_tea_nao_e_risco_de_terceiro():
    assert not turno._risco_de_terceiro(["ele se morde quando fica nervoso"])
    assert not turno._risco_de_terceiro(["ele quer pular o dia todo, não para quieto"])
    assert turno._risco_de_terceiro(["meu filho fala em se matar"])
    assert turno._risco_de_terceiro(["ela tentou pular da janela"])


def _saida_vazia():
    return turno.Saida(etapa_antes="sdr")


def test_confirmacao_curta_e_emoji_de_sim_sao_conteudo():
    for texto in ("Beleza", "Combinado", "Perfeito", "👍", "Amém"):
        entrada = turno.Entrada(escritorio="E", agente="J", etapa="sdr", novas=[texto])
        assert turno._tipo_de_conteudo(entrada, _saida_vazia()) == "conteudo", texto
    entrada = turno.Entrada(escritorio="E", agente="J", etapa="sdr", novas=["😊"])
    assert turno._tipo_de_conteudo(entrada, _saida_vazia()) == "vazio"


async def test_marca_de_audio_indisponivel_vence_sozinha():
    antiga = (AGORA - timedelta(hours=turno.HORAS_AUDIO_INDISPONIVEL + 1)).isoformat()
    _, saida = await turno_com(["oi, voltei"], instrucao=ROTEIRO, midias_roteiro=MIDIAS,
                               fatos={turno.MARCA_AUDIO_INDISPONIVEL: True, turno.MARCA_AUDIO_INDISPONIVEL_EM: antiga},
                               resposta_da_ia=resposta(AUDIO, "Quantas pessoas moram com ele?"))
    assert saida.fatos_depois.get(turno.MARCA_AUDIO_INDISPONIVEL) is False
    assert any(m["tipo"] == "midia" for m in saida.mensagens)
    recente = (AGORA - timedelta(hours=1)).isoformat()
    _, saida = await turno_com(["oi"], instrucao=ROTEIRO, midias_roteiro=MIDIAS,
                               fatos={turno.MARCA_AUDIO_INDISPONIVEL: True, turno.MARCA_AUDIO_INDISPONIVEL_EM: recente},
                               resposta_da_ia=resposta(AUDIO, "Quantas pessoas moram com ele?"))
    assert not any(m["tipo"] == "midia" for m in saida.mensagens)


def test_me_manda_mensagem_amanha_nao_e_pedido_de_texto():
    assert not turno._NAO_PODE_OUVIR.search("pode me manda mensagem amanha")
    assert turno._NAO_PODE_OUVIR.search("manda por escrito")


def test_tempo_fora_do_emprego_e_motivo_de_verdade_no_encerramento():
    lead = ["caí em 1999"]
    assert turno._motivo_inventado(["Como você saiu do emprego há muitos anos antes do acidente, não estava coberto."],
                                   {}, lead, "auxilio_acidente") is None
    assert turno._motivo_inventado(["Como o acidente foi há muitos anos, prescreveu."], {}, lead, "auxilio_acidente")
    assert turno._motivo_inventado(["Faz muitos anos do acidente, então não dá."], {}, lead, "auxilio_acidente")
