"""Trava de publicação: regra que some do código barra o envio para o main (18/12)."""
from scripts.antes_de_publicar import nomes, sumiram


def test_regra_que_some_barra_e_remocao_avisada_passa():
    antes = {"app/a.py": "LINHA = 1\n\n\ndef _linha_da_profissao(x):\n    return x\n\n\ndef outra():\n    pass\n"}
    assert sumiram(antes, {"app/a.py": "LINHA = 2\n\n\ndef outra():\n    pass\n"}) == {"app/a.py": ["_linha_da_profissao"]}
    assert sumiram(antes, {"app/a.py": "LINHA = 2\ndef outra(): pass\n"}, "x\n\nREMOVE: _linha_da_profissao\n") == {}
    mudou = {"app/a.py": "LINHA = 2\ndef outra(): pass\n", "app/b.py": "def _linha_da_profissao(x): pass\n"}
    assert sumiram(antes, mudou) == {}


def test_nomes_pega_funcao_classe_e_constante():
    assert nomes("async def a():\n    b = 1\nclass C:\n    pass\nD: int = 3\r\nE = 4\nif F == 5: pass") == {"a", "C", "D", "E"}
