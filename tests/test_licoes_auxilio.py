"""Lições das conversas reais do Auxílio (09/12)."""
from __future__ import annotations

from app.cerebro import turno


def _e(novas, ultima):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas),
                         historico=[{"autor": "você", "texto": ultima}, ])


def test_profissao_curta_e_resposta():
    for fala in ("Bancário", "Rodoviário / Cobrador de ônibus", "Só remédios"):
        pergunta = "Você tem algum gasto fixo com o tratamento?" if "remédio" in fala else \
            "E qual era a sua profissão na época do acidente?"
        palavras = turno.normalizar_texto(fala).split()
        assert turno._responde_pergunta_aberta(_e([fala], pergunta), palavras), fala
    assert not turno._responde_pergunta_aberta(_e(["asdfg"], "Qual era a sua profissão?"), ["asdfg"])
    assert not turno._responde_pergunta_aberta(_e(["Prami"], "Você recebe benefício?"), ["prami"])


def test_pergunta_de_lugar_nao_e_golpe():
    assert turno._so_pergunta_de_lugar(turno.normalizar_texto("Onde fica o escritório de vc?"))
    assert turno._so_pergunta_de_lugar(turno.normalizar_texto("Vcs são de onde"))
    assert not turno._so_pergunta_de_lugar(turno.normalizar_texto("Onde fica? Tenho medo de golpe"))
    assert not turno._so_pergunta_de_lugar(turno.normalizar_texto("isso é verdade mesmo?"))


def test_reserva_nunca_pergunta_aposentadoria():
    from types import SimpleNamespace
    produto = SimpleNamespace(config={"familia": "auxilio_acidente"}, beneficio="auxilio_acidente")
    fatos = {"acidente_ano": 2018, "auxilio_doenca": "nao", "sequela": "sim", "vinculo_na_data": "clt"}
    pergunta = turno._proxima_pergunta_do_sdr(produto, "sdr", fatos) or ""
    assert "aposent" not in pergunta.lower()
