"""Conferência dos Dados do escritório: o que é texto de modelo ou CNPJ que não confere não vai ao lead.

SM P23 (conversas reais, 01/2026): o CNPJ do exemplo ("00.000.000/0000-00") e "(exemplo)" chegaram ao lead como dados
do escritório. Usado ao salvar no painel (app/gestao/rotas_dados_escritorio.py) e ao montar o bloco DADOS DO
ESCRITÓRIO no turno (app/cerebro/turno.py). Sem dependência de banco nem de rotas.
"""

from __future__ import annotations

import re

MODELO_NAO_PREENCHIDO = re.compile(r"(?i)exemplo|xxx|00\.000\.000/000|\[|\{\{|preencher")
# No texto livre do produto (que pode ter link em markdown, "[site](https://...)"), o "[" só conta como vaga de modelo.
MODELO_NO_TEXTO_LIVRE = re.compile(r"(?i)(?<!por )exemplo|xxx|00\.000\.000/000|\{\{|preencher|\[\s*(?:inserir|insira|seu|sua|"
                                   r"nome|cnpj|endere|telefone|oab|site|instagram|cidade|e-?mail)")
CNPJ = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")


def cnpj_valido(texto: str) -> bool:
    """CNPJ com os dois dígitos verificadores certos (14 dígitos, não todos iguais)."""
    numeros = [int(c) for c in re.sub(r"\D", "", texto or "")]
    if len(numeros) != 14 or len(set(numeros)) == 1:
        return False
    for tamanho in (12, 13):
        pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2] if tamanho == 12 else [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        resto = sum(n * p for n, p in zip(numeros[:tamanho], pesos)) % 11
        if numeros[tamanho] != (0 if resto < 2 else 11 - resto):
            return False
    return True


def motivo_do_dado_invalido(chave: str, valor: str) -> str | None:
    """Por que o valor não pode ir ao lead como dado do escritório (None = pode). `chave` "cnpj" confere o campo
    inteiro; em texto livre (chave vazia), confere cada CNPJ que aparecer."""
    if (MODELO_NAO_PREENCHIDO if chave else MODELO_NO_TEXTO_LIVRE).search(valor or ""):
        return "parece texto de exemplo ou de modelo, não o dado do escritório"
    if chave == "cnpj" and not cnpj_valido(valor):
        return "o CNPJ não confere (dígito verificador inválido)"
    if not chave and any(not cnpj_valido(c) for c in CNPJ.findall(valor or "")):
        return "o CNPJ não confere (dígito verificador inválido)"
    return None
