"""11/12 (dono): acidente quando o lead era menor de idade (anonimizado)."""
from app.cerebro import turno


def test_idade_do_proprio_lead():
    assert turno._idade_do_lead_no_acidente(["sofri um acidente de trabalho quando tinha 14 anos hoje estou com 50 anos"]) == 14
    assert turno._idade_do_lead_no_acidente(["Foi quando eu tinha 12 anos, ajudava meu pai na roça"]) == 12
    assert turno._idade_do_lead_no_acidente(["aos 16 anos sofri um acidente na obra"]) == 16


def test_nao_e_idade_do_lead_no_acidente():
    assert turno._idade_do_lead_no_acidente(["eu tinha 12 anos de empresa"]) is None
    assert turno._idade_do_lead_no_acidente(["meu filho quando tinha 7 anos caiu"]) is None
    assert turno._idade_do_lead_no_acidente(["tenho 45 anos"]) is None
    assert turno._idade_do_lead_no_acidente(["quando eu tinha 30 anos caí da escada"]) is None


class _E:
    def __init__(self, fatos):
        self.fatos = fatos


class _S:
    def __init__(self, fatos, novos=()):
        self.fatos_depois, self.fatos_novos = fatos, list(novos)


def test_menos_de_14_nao_cai_com_roca():
    fatos = {turno.MARCA_ACIDENTE_CRIANCA: True, turno.MARCA_IDADE_NO_ACIDENTE: 12, "vinculo_na_data": "rural"}
    assert turno._crianca_nao_vale(_E(dict(fatos)), _S(dict(fatos))) is False


def test_menos_de_14_cai_quando_troca_o_acidente():
    fatos = {turno.MARCA_ACIDENTE_CRIANCA: True, turno.MARCA_IDADE_NO_ACIDENTE: 12, "acidente_ano": 1990}
    novos = [{"chave": "acidente_ano", "valor": 2019, "fonte": "extrator"}]
    assert turno._crianca_nao_vale(_E(dict(fatos)), _S({**fatos, "acidente_ano": 2019}, novos)) is True
