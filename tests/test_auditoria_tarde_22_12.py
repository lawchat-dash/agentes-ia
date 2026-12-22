"""Auditoria da tarde de 22/12: casos reais anonimizados."""
from app.cerebro import resposta_curta, turno as T
from app.cerebro.extrator import normalizar


def _e(novas, historico=(), fatos=None, etapa="sdr"):
    return T.Entrada(escritorio="e", agente="a", etapa=etapa, novas=list(novas), fatos=dict(fatos or {}),
                     historico=[{"autor": a, "texto": t} for a, t in historico])


def _s(e):
    return T.Saida(fatos_depois=dict(e.fatos))


PERGUNTA_ADV = ("você", "Você já tem algum advogado cuidando do pedido de auxílio-acidente?")


def test_tinha_advogada_que_pediu_exame_e_do_caso():
    e = _e(["Eu tinha uma advogada mas ela pediu um enxame novos eu não tenho condições de fazer um exame no vos"], [PERGUNTA_ADV])
    s = _s(e); T._advogado_pela_fala(e, s)
    assert s.fatos_depois["tem_advogado_no_caso"] == "sim"


def test_laudo_que_sumiu_e_advogado_de_divorcio_nao_contam():
    for fala in ("Tinha um laudo mas ele sumiu", "Tive uma advogada no divórcio", "Não tinha advogado"):
        e = _e([fala], [PERGUNTA_ADV]); s = _s(e); T._advogado_pela_fala(e, s)
        assert "tem_advogado_no_caso" not in s.fatos_depois, fala


def test_ainda_nao_ao_contrato_ou_procuracao_e_sobre_advogado():
    h = [{"autor": "você", "texto": "Você chegou a assinar contrato ou procuração com ele para o Auxílio-Acidente?"}]
    assert not resposta_curta.fora_do_assunto("tem_advogado_no_caso", "Ainda não", h, ["Ainda não"], normalizar)
    h = [{"autor": "você", "texto": "Você conseguiu concluir a assinatura do contrato?"}]
    assert resposta_curta.fora_do_assunto("tem_advogado_no_caso", "Sim", h, ["Sim"], normalizar)
    h = [{"autor": "você", "texto": "Você recebeu auxílio-doença na época?"}]
    assert resposta_curta.fora_do_assunto("tem_advogado_no_caso", "Ainda não", h, ["Ainda não"], normalizar)


def test_ditado_carteira_assim_nada_e_frenetica():
    e = T._conserta_o_ditado(_e(["Como te falei, já trabalhei carteira, assim nada."], [("lead", "Trabalhei com carteira assim, nada.")]))
    assert e.novas == ["Como te falei, já trabalhei carteira assinada."]
    assert e.historico[0]["texto"] == "Trabalhei com carteira assinada."
    e = T._conserta_o_ditado(_e(["Frenética"], [("você", "E qual era a sua profissão na época do acidente?")]))
    assert e.novas == ["Frentista"]
    igual = _e(["Frenética"], [("você", "Como está a rotina?")])
    assert T._conserta_o_ditado(igual) is igual


def test_pede_o_audio_agora_e_responde_amanha():
    assert T._manda_agora_e_responde_depois(["Sim, pode mandando o áudio aí e depois mais tarde te respondo amanhã, tá bem?"])
    for fala in ("Amanhã te respondo", "Pode me mandar mensagem amanhã", "Pode mandar o áudio amanhã que eu te respondo",
                 "Vou mandar o áudio amanhã"):
        assert not T._manda_agora_e_responde_depois([fala]), fala


def test_e_verdade_concordando_nao_e_desconfianca():
    assert not T._lead_desconfia(["E verdade"])
    assert not T._lead_desconfia(["É verdade"])
    assert T._lead_desconfia(["É verdade?"])
    assert T._lead_desconfia(["Isso é verdade"])


def test_nacionalidade_perguntada_duas_vezes_entra_brasileira_no_menor():
    h = [("você", "Qual é a nacionalidade dele e em que cidade/UF ele nasceu?"), ("lead", "Formosa"),
         ("você", "Qual é a nacionalidade do Pedro?")]
    e = _e(["Autismo."], h, {"naturalidade_menor": "Formosa"}, "contratos"); s = _s(e)
    T._nacionalidade_pelo_lugar(e, s)
    assert s.fatos_depois["nacionalidade_menor"] == "brasileira" and "nacionalidade" not in s.fatos_depois
    e = _e(["Autismo."], [*h[:1], ("lead", "Ele nasceu na Bolívia"), h[2]], {"naturalidade_menor": "x"}, "contratos"); s = _s(e)
    T._nacionalidade_pelo_lugar(e, s)
    assert "nacionalidade_menor" not in s.fatos_depois
