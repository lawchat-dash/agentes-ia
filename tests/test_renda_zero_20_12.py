"""BPC (20/12): renda zero só quando o lead disse que não tem renda (Elson 64343fd6, 1fa52db2, d5b52f79)."""
from types import SimpleNamespace

import pytest

from app.cerebro import turno

BPC = SimpleNamespace(config={"familia": "bpc_autismo", "catalogo": {"slug": "bpc-loas-autismo-v2"}}, codigo="catalogo", versao="1")


def _roda(fala, pergunta, fatos=None, extrator_zero=True):
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=[fala], fatos=dict(fatos or {}),
                      historico=[{"autor": "você", "texto": pergunta}])
    novos = [{"chave": "renda_total_reais", "valor": 0, "trecho": fala}] if extrator_zero else []
    s = turno.Saida(fatos_depois={**(fatos or {}), **({"renda_total_reais": 0} if extrator_zero else {})}, fatos_novos=novos)
    turno._renda_total_pela_fala(e, BPC, s)
    return s.fatos_depois.get("renda_total_reais")


@pytest.mark.parametrize("fala", ["Que não dá um salário", "Eu tenho 60 anos só eu trabalho",
                                  "meu marido que tem 69 aposentado por invalidez", "Menos de um salário", "faço uns bicos"])
def test_quem_tem_renda_nao_fica_com_zero(fala):
    assert _roda(fala, "E você trabalha ou recebe algum dinheiro por mês? Mais ou menos quanto?") in (None, "")


@pytest.mark.parametrize("fala", ["Não trabalho", "Não recebo nada", "Ninguém trabalha em casa", "Nada", "estou desempregado"])
def test_quem_nao_tem_renda_continua_zero(fala):
    assert _roda(fala, "E você trabalha ou recebe algum dinheiro por mês? Mais ou menos quanto?") == 0


def test_so_bolsa_familia_na_pergunta_do_beneficio_nao_zera_a_casa():
    pergunta = "Você recebe hoje algum benefício do INSS, como BPC, aposentadoria ou pensão?"
    assert _roda("Só bolsa família", pergunta, {"pessoas_na_casa": 3}, False) in (None, "")
    assert _roda("Só bolsa família", "E quem trabalha ou recebe algum dinheiro por mês?", {"pessoas_na_casa": 3}, False) == 0
