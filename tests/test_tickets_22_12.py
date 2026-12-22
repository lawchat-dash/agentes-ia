"""Casos da auditoria de 21 e 22/12 (dono, 22/12)."""

from datetime import datetime, timedelta, timezone

from app import acoes
from app.cerebro import extrator, turno
from tests.test_qualifica_14_12 import entrada, produto


def test_zapi_fora_so_vale_para_aviso_da_equipe():
    agora = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
    bloqueio = 'indisponivel: Z-API: HTTP 403: {"error":"You are blocked, contact support."}'
    assert acoes.zapi_fora("notificar", bloqueio, agora - timedelta(hours=3), agora)
    assert acoes.zapi_fora("alertar_dono", bloqueio, agora, agora)
    assert not acoes.zapi_fora("notificar", bloqueio, agora - timedelta(hours=49), agora)
    assert not acoes.zapi_fora("enviar_mensagem", bloqueio, agora, agora)
    assert not acoes.zapi_fora("notificar", "indisponivel: Z-API: HTTP 500: erro", agora, agora)


# ---- casos reais (nomes trocados)
def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _e(novas, historico=(), **k):
    e = entrada(novas, historico=list(historico), **k)
    e.historico = list(historico)
    return e


def test_giria_e_resposta_a_equipe_nao_sao_contato_interno():
    e = _e(["mas agora eu tô bem e tal, cara"])
    e.nomes_da_equipe = ["Carolina S.", "Fernando A."]
    assert not turno._contato_interno(e)
    equipe = [_ia("Posso te explicar como funciona?"), {"autor": "atendente", "texto": "[O atendente enviou um áudio ao lead.]"}]
    e = _e(["Bom dia Fernando. Estarei disponível as 16:30"], equipe)
    e.nomes_da_equipe = ["Fernando A."]
    assert not turno._contato_interno(e)
    e = _e(["oi Fernando"])
    e.nomes_da_equipe = ["Fernando A."]
    assert turno._contato_interno(e) == "chamou fernando"            # 1º contato chamando a equipe: segue valendo


def test_ano_colado_na_palavra_vale_como_data():
    for trecho in ("2019acho", "foi 2019acho porque", "agosto desse ano", "comeco desse ano"):
        assert not extrator._data_sem_prova("acidente_ano", trecho), trecho
    for trecho in ("faz tempo", "r 12019 x", "nao lembro"):
        assert extrator._data_sem_prova("acidente_ano", trecho), trecho


def test_nao_desisti_nao_e_recusa():
    assert not turno._recusou_ou_vai_pensar(_e(["Faz 9 anos que não desisti", "Pago pra um salário"]))
    assert turno._recusou_ou_vai_pensar(_e(["Desisti"]))


def test_complemento_da_pergunta_sai_junto_com_ela():
    padrao = turno._COMPLEMENTO_DA_PERGUNTA
    assert padrao.match("se nao lembrar, me diz mais ou menos ha quantos anos foi.")
    assert not padrao.match("se nao assinar hoje, sem problema.")


def test_sim_ao_contrato_com_advogado():
    p = "Karina, vocês assinaram contrato ou procuração com esse advogado para o pedido do BPC?"
    assert turno._assinou_com_outro_advogado(_e(["Sim"], [_ia(p)]))
    assert not turno._assinou_com_outro_advogado(_e(["Não"], [_ia(p)]))
    assert not turno._assinou_com_outro_advogado(_e(["Sim"], [_ia("Você já tem advogado cuidando desse pedido?")]))
    assert not turno._assinou_com_outro_advogado(_e(["Sim"], [_ia("Podemos te enviar o contrato para assinar?")]))


def test_nome_do_lead_e_nome_de_quem_recebe(monkeypatch):
    monkeypatch.setattr(turno, "_e_bpc", lambda f: True)
    F = extrator.FatoExtraido
    e = _e(["meu nome é Tatiana", "o nome Dela é iara Barros Pereira", "Sim"], [_ia("Qual é o nome dela?")],
           fatos={"nome": "Iara Barros Pereira", "nome_completo": "Iara Barros Pereira"})
    x = extrator.Extracao(fatos=[F("nome", "Tatiana", "meu nome é Tatiana")])
    turno._nome_de_quem_recebe(e, produto(), x, turno.Saida())
    assert {f.chave: f.valor for f in x.fatos} == {"nome": "Tatiana", "beneficiario_nome": "Iara Barros Pereira",
                                                   "nome_completo": "Tatiana"}
    x = extrator.Extracao(fatos=[F("nome", "Iara Barros", "Iara Barros")])
    turno._nome_de_quem_recebe(_e(["Iara Barros"], [_ia("Qual é o nome dela?")]), produto(), x, turno.Saida())
    assert [f.chave for f in x.fatos] == ["beneficiario_nome"]
