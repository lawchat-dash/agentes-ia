"""Defeitos do Placar de 09/12 (conversas reais, dados inventados): "Não" a "ficou claro?" segura a passagem, zero
"Entendi" na abertura, pergunta já respondida não volta e casa sem número/quadra e lote."""

from __future__ import annotations

from app.cerebro import turno


def _entrada(novas, historico, etapa="closer"):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas),
                         historico=list(historico))


COBRANCA = {"autor": "você", "texto": "Ficou claro pra você como funciona a nossa forma de cobrança?"}


def test_nao_a_ficou_claro_e_nao_entendeu():
    assert turno._nao_entendeu(_entrada(["Não"], [COBRANCA]))
    assert turno._nao_entendeu(_entrada(["não entendi muito bem"], [COBRANCA]))
    assert turno._nao_entendeu(_entrada(["mais ou menos"], [COBRANCA]))


def test_sim_ou_sem_duvida_nao_e_nao_entendeu():
    assert not turno._nao_entendeu(_entrada(["Sim ficou sim"], [COBRANCA]))
    assert not turno._nao_entendeu(_entrada(["não, tudo certo"], [COBRANCA]))
    duvida = {"autor": "você", "texto": "Ficou alguma dúvida sobre os honorários?"}
    assert not turno._nao_entendeu(_entrada(["Não"], [duvida]))          # "não" a "ficou alguma dúvida?" é o sim


def test_entendi_na_abertura_sai():
    msgs = [{"tipo": "texto", "texto": "Entendi, deve estar sendo difícil para o seu filho. Você já tem laudo?"},
            {"tipo": "texto", "texto": "Entendi que seu problema é no joelho e que você saiu da empresa. Só pra eu não "
                                       "errar: foi no trabalho?"},
            {"tipo": "texto", "texto": "Entendi."}]
    final = [m["texto"] for m in turno._sem_entendi_na_abertura(msgs)]
    assert final[0].startswith("Deve estar sendo difícil")
    assert final[1].startswith("Só pra eu não errar")
    assert len(final) == 2                              # 09/12: o balão só "Entendi." sai quando há outro texto
    assert [m["texto"] for m in turno._sem_entendi_na_abertura([{"tipo": "texto", "texto": "Entendi."}])] == ["Entendi."]


def test_pergunta_ja_respondida_volta_e_e_barrada():
    pergunta = "E na sua família, tem alguém com 65 anos ou mais, ou com alguma deficiência que limite o dia a dia?"
    historico = [{"autor": "você", "texto": pergunta}, {"autor": "lead", "texto": "Não"},
                 {"autor": "você", "texto": "Vocês já têm algum laudo ou relatório dessa condição?"}]
    achada = turno._pergunta_ja_respondida_na_resposta(_entrada(["Tem sim"], historico, "sdr"),
                                                       ["E na família, tem alguém com 65 anos ou mais, ou com alguma "
                                                        "deficiência que limite o dia a dia?"])
    assert achada


def test_pergunta_nova_passa():
    historico = [{"autor": "você", "texto": "Qual a sua idade?"}, {"autor": "lead", "texto": "48"}]
    assert turno._pergunta_ja_respondida_na_resposta(_entrada(["ok"], historico, "sdr"),
                                                     ["E você já recebe algum benefício do INSS hoje?"]) is None


def test_casa_sem_numero_e_quadra_lote():
    pedido = {"autor": "você", "texto": "Qual o número da casa? Se tiver complemento, me passa também."}
    for fala, valor in (("Quadra 24lote28", "QD 24 LT 28"), ("Chácara", "S/N"), ("Sem número casa chácara", "S/N"),
                        ("qd 3 lt 15", "QD 3 LT 15")):
        saida = turno.Saida()
        turno._numero_da_casa_pela_resposta(_entrada([fala], [pedido], "contratos"), saida)
        assert saida.fatos_depois.get("numero_casa") == valor, fala


def test_pedido_do_nome_do_filho_vira_o_do_proprio():
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "proprio", "beneficiario_idade": 51})
    msgs = [{"tipo": "texto", "texto": "Excelente! Pra começar, me passa o nome completo do(a) seu(sua) filho(a), do jeito "
                                       "que está no documento?"}]
    final = turno._pedido_do_proprio(saida, msgs)
    assert final[0]["texto"] == ("Excelente! Pra começar, me passa o seu nome completo, do jeito que está no documento?")
    saida2 = turno.Saida()
    saida2.fatos_depois.update({"beneficiario_relacao": "filho", "beneficiario_idade": 7})
    assert turno._pedido_do_proprio(saida2, msgs) == msgs


def test_numero_13_casa_responde_o_complemento():
    """Teste do dono (12/12, Paloma): "numero 13 casa" e a IA perguntou o complemento de novo."""
    pedido = {"autor": "você", "texto": "Achei aqui: Rua X, no bairro Y. Qual o número da casa? Se tiver complemento "
                                        "(apto, bloco, fundos), me manda junto."}
    for fala, valor in (("numero 13 casa", "casa"), ("não tem", "sem complemento"), ("só o número", "sem complemento"),
                        ("13", None), ("apto 12 bloco B", None)):
        saida = turno.Saida()
        turno._numero_da_casa_pela_resposta(_entrada([fala], [pedido], "contratos"), saida)
        turno._complemento_pela_resposta(_entrada([fala], [pedido], "contratos"), saida)
        assert saida.fatos_depois.get("complemento") == valor, fala
    saida = turno.Saida()
    turno._complemento_pela_resposta(_entrada(["casa"], [{"autor": "você", "texto": "Qual o seu e-mail?"}], "contratos"), saida)
    assert "complemento" not in saida.fatos_depois
