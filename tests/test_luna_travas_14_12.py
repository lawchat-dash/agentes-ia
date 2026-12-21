"""Travas do teste do GPT-6 Luna (14/12, conversas simuladas): o período de graça coberto que ficava "conferindo o
vínculo", o "dá para seguir" a quem não tem documento médico (Coelho), a volta atrás no Desqualificado e o áudio de "já
tentei e negaram" para quem só deu entrada no pedido."""
from __future__ import annotations

from types import SimpleNamespace

from app.cerebro import turno

AA = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})


def _entrada(etapa="sdr", fatos=None, novas=None):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, novas=novas or ["oi"], historico=[], fatos=fatos or {})


def _saida(fatos):
    return turno.Saida(fatos_depois=dict(fatos), fatos_novos=[])


def test_desqualificado_nao_pede_desculpas_e_volta_atras():
    fatos = {"documento_medico": "nao"}
    e = _entrada("desqualificado", fatos, ["entao nao tem mais jeito ne"])
    textos = ["Entendo, Joao, e peço desculpas pela informação anterior: não ter documento médico em mãos, por si só, "
              "não é motivo para dizer que não há mais jeito. Alguma dessas informações mudou?"]
    assert turno._desfaz_desqualificacao(e, AA, _saida(fatos), textos)
    assert not turno._desfaz_desqualificacao(e, AA, _saida(fatos),
                                             ["Entendo, Joao. Se surgir algum documento novo, pode me chamar aqui."])


def test_periodo_coberto_nao_fica_conferindo_o_vinculo():
    fatos = {"acidente_mes": 10, "acidente_ano": 2023, "demissao_mes": 3, "demissao_ano": 2023,
             "seguro_desemprego": "sim"}
    e = _entrada("periododegraca", fatos)
    parado = ["Primeiro preciso concluir a conferência do seu vínculo com o INSS."]
    assert turno._periodo_coberto_parado(e, AA, _saida(fatos), parado)
    assert not turno._periodo_coberto_parado(e, AA, _saida(fatos), ["Posso te explicar como funciona o benefício?"])
    fora = dict(fatos, demissao_ano=2015, seguro_desemprego="nao")
    assert not turno._periodo_coberto_parado(_entrada("periododegraca", fora), AA, _saida(fora), parado)


def test_dar_entrada_no_pedido_nao_e_negado():
    padrao = dict((c, r) for c, r, _t in turno._OBJECOES_DO_LEAD)["negaram"]
    norm = turno.normalizar_texto
    assert not padrao.search(norm("Eu ja dei entrada sozinha pelo Meu INSS em agosto"))
    assert not padrao.search(norm("já pedi no INSS e está em análise"))
    assert padrao.search(norm("ja tentei no inss e negaram"))
    assert padrao.search(norm("foi negado pela perícia"))
    assert padrao.search(norm("meu pedido foi indeferido"))
