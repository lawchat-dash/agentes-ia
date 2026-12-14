"""Travas do teste do GPT-6 Luna (14/12, conversas simuladas): o período de graça coberto que ficava "conferindo o
vínculo", o "dá para seguir" a quem não tem documento médico (Coelho), a volta atrás no Desqualificado e o áudio de "já
tentei e negaram" para quem só deu entrada no pedido."""
from __future__ import annotations

from types import SimpleNamespace

from app.cerebro import turno

AA = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})
AA_COELHO = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}, "desqualifica_sem_documento_medico": True})


def _entrada(etapa="sdr", fatos=None, novas=None):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, novas=novas or ["oi"], historico=[], fatos=fatos or {})


def _saida(fatos):
    return turno.Saida(fatos_depois=dict(fatos), fatos_novos=[])


def test_dar_para_seguir_sem_documento_so_barra_com_a_opcao():
    textos = ["Dá para seguir: depois do contrato, a gente ajuda a buscar os documentos da época no hospital."]
    assert turno._promete_seguir_sem_documento(AA_COELHO, _saida({"documento_medico": "nao"}), textos)
    assert not turno._promete_seguir_sem_documento(AA, _saida({"documento_medico": "nao"}), textos)
    assert not turno._promete_seguir_sem_documento(AA_COELHO, _saida({"documento_medico": "sim"}), textos)
    assert not turno._promete_seguir_sem_documento(AA_COELHO, _saida({"documento_medico": "nao"}),
                                                   ["Você já possui advogado atuando no Auxílio-Acidente?"])


def test_frase_de_seguir_sem_documento_sai_no_recorte():
    e, s = _entrada(), _saida({"documento_medico": "nao"})
    assert turno._frase_barrada(e, s, "Dá para seguir mesmo assim.", {"seguir_sem_documento"}, {})
    assert not turno._frase_barrada(e, s, "Você já possui advogado?", {"seguir_sem_documento"}, {})
    assert "seguir_sem_documento" in turno.TRAVAS_COM_RECORTE and "desfaz_desqualificacao" in turno.TRAVAS_COM_RECORTE


def test_desqualificado_nao_pede_desculpas_e_volta_atras():
    fatos = {"documento_medico": "nao"}
    e = _entrada("desqualificado", fatos, ["entao nao tem mais jeito ne"])
    textos = ["Entendo, Joao, e peço desculpas pela informação anterior: não ter documento médico em mãos, por si só, "
              "não é motivo para dizer que não há mais jeito. Alguma dessas informações mudou?"]
    assert turno._desfaz_desqualificacao(e, AA_COELHO, _saida(fatos), textos)
    assert not turno._desfaz_desqualificacao(e, AA_COELHO, _saida(fatos),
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


def test_reteste_desculpa_e_ajudar_a_procurar():
    """Reteste (14/12): "desculpa pela informação anterior: não ter os documentos não impede a busca. Depois do contrato,
    posso ajudar a procurar" escapou das duas travas."""
    fatos = {"documento_medico": "nao"}
    frase = ("Entendo, Joao, e desculpa pela informação anterior: não ter os documentos médicos em mãos não impede a "
             "busca. Depois do contrato, posso ajudar a procurar esses registros no hospital.")
    e = _entrada("desqualificado", fatos, ["entao nao tem jeito"])
    assert turno._desfaz_desqualificacao(e, AA_COELHO, _saida(fatos), [frase])
    assert turno._promete_seguir_sem_documento(AA_COELHO, _saida(fatos), [frase])
