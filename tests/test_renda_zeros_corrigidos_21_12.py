"""21/12 (Elson 2f5e2305): "15000" / "1500,00" à pergunta da renda da casa virou R$ 16.500 (o motor somou a correção)."""
from __future__ import annotations

import pytest

from app.cerebro import turno
from tests.test_lembretes_e_renda_14_12 import _entrada
from tests.test_varredura_09_12 import _ProdutoBpc

PERGUNTA = "Somando tudo, quanto entra de renda na casa por mês, mais ou menos?"


@pytest.mark.parametrize("falas, total", [
    (["15000", "1500,00"], 1500), (["150", "1500"], 1500), (["R$ 15.000", "1.500 reais"], 1500),   # corrigiu os zeros
    (["1500", "1621"], 3121), (["1500", "1500"], 3000),                                               # duas rendas de verdade
    (["Meu marido 3000", "eu 300"], 3300)])                                                           # com dono: são duas rendas
def test_corrigir_os_zeros_nao_soma(falas, total):
    saida = turno.Saida(fatos_depois={"pessoas_na_casa": 3})
    turno._renda_listada_pela_fala(_entrada(falas, [{"autor": "você", "texto": PERGUNTA}], {"pessoas_na_casa": 3}), _ProdutoBpc(), saida)
    assert saida.fatos_depois.get("renda_total_reais") == total
