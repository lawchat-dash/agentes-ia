"""Auxílio-Acidente (Coelho, conversas reais de 09/12, dados inventados): documento médico já enviado não é pedido de
novo; "Sim" a "não registraram..., MAS estava afastado com auxílio-doença, correto?" é sim; dezembro na virada para
janeiro de 2014 é dezembro de 2013; "trabalhava na empresa X" não é carteira assinada; eco sozinho com "certo?" é barrado."""

from __future__ import annotations

from app.cerebro import resposta_curta, turno
from app.cerebro.extrator import normalizar


def _entrada(novas, historico=(), fatos=None):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas), historico=list(historico),
                         fatos=dict(fatos or {}))


RELATORIO = ("[O lead enviou uma imagem. O que dá para ver:] Esta é uma imagem de um relatório médico para afastamento do "
             "trabalho, com dores no joelho esquerdo devido a trauma por acidente de trabalho.")


def test_documento_ja_enviado_nao_e_pedido_de_novo():
    historico = [{"autor": "lead", "texto": RELATORIO},
                 {"autor": "você", "texto": "Agora, me conta como aconteceu o acidente?"}]
    pergunta = ["Você possui algum documento médico da época do acidente?"]
    assert turno._pede_documento_ja_enviado(_entrada(["Sim"], historico), pergunta)
    assert turno._pede_documento_ja_enviado(
        _entrada(["Eu te mandei aí agora, o relatório médico tá aí"], [{"autor": "você", "texto": "Oi"}]), pergunta)
    assert not turno._pede_documento_ja_enviado(_entrada(["Sim"], [{"autor": "lead", "texto": "Oi"}]), pergunta)


def test_sim_a_pergunta_com_mas_e_sim():
    pergunta = normalizar("Você disse que não registraram como acidente de trabalho, mas você estava afastado pelo INSS "
                          "com auxílio-doença, correto?")
    assert not resposta_curta.pergunta_negativa(pergunta)
    assert resposta_curta.pergunta_negativa(normalizar("Você não tem advogado cuidando do caso, correto?"))


def test_dezembro_na_virada_para_janeiro():
    saida = turno.Saida()
    saida.fatos_depois.update({"acidente_mes": 12, "acidente_ano": 2014})
    saida.fatos_novos += [{"chave": "acidente_mes", "valor": 12, "fonte": "extrator"},
                          {"chave": "acidente_ano", "valor": 2014, "fonte": "extrator"}]
    turno._data_na_virada_do_ano(_entrada(["Foi no finalzinho de 2013, não sei se foi dezembro, foi de dezembro para "
                                           "janeiro mais ou menos de 2014."]), saida)
    assert saida.fatos_depois["acidente_ano"] == 2013 and saida.fatos_depois["acidente_mes"] == 12


def test_trabalhar_na_empresa_nao_e_carteira():
    saida = turno.Saida()
    saida.fatos_depois["vinculo_na_data"] = "clt"
    saida.fatos_novos.append({"chave": "vinculo_na_data", "valor": "clt", "fonte": "extrator"})
    turno._vinculo_sem_confirmacao(_entrada(["Trabalhava em uma empresa chamada Coprest Engenharia"]), saida)
    assert "vinculo_na_data" not in saida.fatos_depois
    saida2 = turno.Saida()
    saida2.fatos_depois["vinculo_na_data"] = "clt"
    saida2.fatos_novos.append({"chave": "vinculo_na_data", "valor": "clt", "fonte": "extrator"})
    turno._vinculo_sem_confirmacao(_entrada(["Sim, carteira assinada. Com certeza."]), saida2)
    assert saida2.fatos_depois["vinculo_na_data"] == "clt"


def test_eco_sozinho_e_barrado():
    assert turno._so_eco_do_lead(_entrada(["Auxiliar de refrigeração"]),
                                 ["Você era auxiliar de refrigeração na época, certo?"])
    assert not turno._so_eco_do_lead(_entrada(["Auxiliar de refrigeração"]),
                                     ["E você recebeu auxílio-doença na época do acidente?"])
    assert not turno._so_eco_do_lead(_entrada(["acho que foi em 2013 ou 2014"]),
                                     ["Foi em 2013, certo?"])
