"""Pedido do dono (09/12: "o motor trava e a IA fica repetindo, parece lerda"). Dados inventados.

- "Si" (sim escrito errado) não é "mensagem sem conteúdo": a IA não responde "Não entendi bem, pode me explicar?".
- Quando o recorte tira a pergunta no SDR, vai a próxima pergunta que falta na ficha, não o "Tem mais alguma coisa...".
"""

from __future__ import annotations

from app.cerebro import catalogo, turno


def _entrada(novas, historico):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas), historico=list(historico))


def test_si_e_resposta_nao_e_vazio():
    historico = [{"autor": "você", "texto": "Você disse que o acidente foi no finalzinho de 2013, certo?"}]
    for fala in ("Si", "Sm", "Isos", "Naum"):
        assert turno._tipo_de_conteudo(_entrada([fala], historico), turno.Saida()) == "conteudo", fala


class _Auxilio:
    config = {"catalogo": {"slug": "auxilio-acidente-v2"}}


class _Bpc:
    config = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


def test_reserva_e_a_proxima_pergunta_que_falta():
    assert turno._proxima_pergunta_do_sdr(_Auxilio(), "sdr", {"acidente_ano": 2013, "auxilio_doenca": "sim"}) == \
        "O acidente deixou alguma sequela ou limitação, mesmo que leve?"
    assert turno._proxima_pergunta_do_sdr(_Bpc(), "sdr", {"recebe_beneficio": "nenhum"}).startswith("Quantas pessoas")
    assert turno._proxima_pergunta_do_sdr(_Auxilio(), "closer", {}) is None
    completo = {"acidente_ano": 2013, "auxilio_doenca": "sim", "sequela": "sim", "vinculo_na_data": "clt",
                "aposentado": "nao", "tem_advogado_no_caso": "nao"}
    assert turno._proxima_pergunta_do_sdr(_Auxilio(), "sdr", completo) is None
    saida = turno.Saida()
    saida.fatos_depois.update(completo)
    assert turno._pergunta_de_reserva(_entrada(["x"], []), saida, False, False, _Auxilio(), "sdr") == \
        "Posso te explicar como funciona o Auxílio-Acidente?"   # 20/12: tudo respondido = convite


def test_recebi_o_audio_e_documento_de_antes_nao_sao_barrados():
    historico = [{"autor": "lead", "texto": "[O lead enviou uma imagem. O que dá para ver:] laudo de ultrassom"},
                 {"autor": "você", "texto": "Você possui algum documento médico?"}]
    assert not turno._recebeu_sem_arquivo(_entrada(["já te mandei, tá aí"], historico),
                                          ["Recebi os documentos que você mandou, obrigada."])
    com_audio = turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=["já te mandei"], historico=[],
                              novas_de_audio=["já te mandei"])
    assert not turno._recebeu_sem_arquivo(com_audio, ["Recebi seu áudio."])


def test_conta_propria_do_pedido_nao_e_vinculo():
    pergunta = {"autor": "você", "texto": "Esse pedido está com a gente ou você fez por conta própria?"}
    saida = turno.Saida()
    saida.fatos_novos.append({"chave": "vinculo_na_data", "valor": "mei_autonomo_ci", "fonte": "extrator"})
    saida.fatos_depois["vinculo_na_data"] = "mei_autonomo_ci"
    turno._conta_propria_do_pedido(_entrada(["Conta propria"], [pergunta]), saida)
    assert "vinculo_na_data" not in saida.fatos_depois


def test_data_lida_da_foto_e_confirmada_vale():
    pergunta = {"autor": "você", "texto": "Pela foto, a saída do emprego foi em outubro de 2018, é isso mesmo?"}
    saida = turno.Saida()
    turno._data_confirmada_pela_pergunta(_entrada(["Sim"], [pergunta]), saida)
    assert saida.fatos_depois["demissao_mes"] == 10 and saida.fatos_depois["demissao_ano"] == 2018


def test_deste_ano():
    from datetime import datetime
    e = turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=["foi em junho deste ano"], historico=[],
                      agora=datetime(2026, 12, 9))
    saida = turno.Saida()
    saida.fatos_depois["acidente_mes"] = 6
    turno._ano_dito_por_extenso(e, saida)
    assert saida.fatos_depois["acidente_ano"] == 2026
