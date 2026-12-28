"""O salário mínimo do dia (dono, 26/12). Os roteiros, a FAQ e a base de conhecimento foram escritos com os valores de 2026:
aqui eles são lidos com o valor do ano corrente, sem mexer no texto gravado. Só textos do escritório e do sistema passam por
aqui; a fala do lead e a regra dos honorários nunca são trocadas."""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import is_dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.cerebro.conta_honorarios import SALARIOS_MINIMOS, reais

ANO_DOS_TEXTOS = 2026
_dia: ContextVar[date | datetime | None] = ContextVar("dia_do_salario", default=None)
# Salário-maternidade (dono, 26/12): "no mínimo R$ X no total" só para gestante ou parto deste ano. Parto de ano anterior (ou
# sem data) pode ter parcela pelo salário antigo, e o total prometeria a mais: fica "1 salário mínimo por mês, por 4 meses".
_sem_total: ContextVar[bool] = ContextVar("maternidade_sem_total", default=False)
SEM_O_TOTAL = "nunca menos que 1 salário mínimo por mês, por 4 meses"


def _hoje() -> date:
    from app.cerebro.contexto import agora_em_brasilia

    return agora_em_brasilia().date()


def usar_o_dia(quando: date | datetime | None) -> None:
    """O turno marca o dia dele (os testes fixam a data)."""
    _dia.set(quando)


def _ano(quando: date | datetime | None = None) -> int:
    ano = (quando or _dia.get() or _hoje()).year
    return max((a for a in SALARIOS_MINIMOS if a <= ano), default=min(SALARIOS_MINIMOS))     # ano sem decreto: o último


def atual(quando: date | datetime | None = None) -> Decimal:
    return SALARIOS_MINIMOS[_ano(quando)]


def _derivados(minimo: Decimal) -> list[Decimal]:
    centavo = Decimal("0.01")
    return [minimo, minimo * 4, minimo / 2, minimo / 2 + centavo, minimo / 4, minimo / 4 + centavo,
            (minimo * Decimal("0.11")).quantize(centavo),        # a guia de contribuição: 11% do mínimo
            (minimo * Decimal("0.30")).quantize(centavo),        # honorários de 30% sobre uma parcela de 1 mínimo (28/12)
            2500 - minimo]                                        # exemplo do excedente na base: 2.500 - o mínimo


_BASE = [reais(v)[3:] for v in _derivados(SALARIOS_MINIMOS[ANO_DOS_TEXTOS])]
_VALOR = re.compile(r"(R\$\s?|= )(" + "|".join(re.escape(b) for b in sorted([*_BASE, "1621", "6484"], key=len, reverse=True))
                    + r")(,00)?(?![\d]|[.,]\d)")
_ANO_DITO = re.compile(r"\b(em|de) 2026\b", re.I)
_PERTO = 45


_TOTAIS = r"R\$\s?(?:" + "|".join(re.escape(reais(v * 4)[3:]) + "|" + str(v * 4) for v in SALARIOS_MINIMOS.values()) + r")(?:,00)?(?![\d]|[.,]\d)"
_RESTO = r"\**(?:,? no total)?\**(?: em \d{4})?(?: \(4 × R\$ [\d.]+\))?(?:,? (?:referentes a|pel)os 4 meses(?: de licença)?)?"
_DEPOIS_DOS_4_MESES = re.compile(r"(4 meses\**(?: \(120 dias\))?)(?:: |, |\. Em \d{4}: |\. )(?:ou seja, )?\**(?:são )?(?:de )?(?:no mínimo|pelo menos) (?:de )?"
                                 + _TOTAIS + _RESTO, re.I)
_MINIMO_TOTAL = re.compile(r"(?:\bsão )?(?:\bde )?\b(?:no mínimo|pelo menos),? (?:de )?" + _TOTAIS + _RESTO, re.I)
_TOTAL_SOLTO = re.compile(_TOTAIS + _RESTO, re.I)


def sem_o_total(texto: str) -> str:
    texto = _DEPOIS_DOS_4_MESES.sub(r"\1", texto or "")
    return _TOTAL_SOLTO.sub("4 parcelas de pelo menos 1 salário mínimo", _MINIMO_TOTAL.sub(SEM_O_TOTAL, texto))


def pode_dizer_o_total(fatos: dict[str, Any], quando: date | datetime | None = None) -> bool:
    if str(fatos.get("situacao") or "") == "gestante":
        return True
    ano = re.search(r"(\d{4})$", str(fatos.get("evento_mes_ano") or ""))
    return bool(ano) and int(ano[1]) >= _ano(quando)


def atualizar(texto: str, quando: date | datetime | None = None) -> str:
    texto = _no_ano(texto, quando)
    return sem_o_total(texto) if texto and _sem_total.get() else texto


def _no_ano(texto: str, quando: date | datetime | None = None) -> str:
    ano = _ano(quando)
    if not texto or ano == ANO_DOS_TEXTOS or not _VALOR.search(texto):
        return texto
    novos = dict(zip(_BASE, (reais(v)[3:] for v in _derivados(SALARIOS_MINIMOS[ano]))))
    novos |= {"1621": str(SALARIOS_MINIMOS[ano]), "6484": str(SALARIOS_MINIMOS[ano] * 4)}

    def linha(t: str) -> str:
        achados = [m.span() for m in _VALOR.finditer(t)]
        if not achados:
            return t
        # "em 2026" colado no valor vira o ano novo; outro 2026 (uma lei, um prazo do INSS) fica. O 879 só muda no exemplo dos 2.500.
        t2 = _ANO_DITO.sub(lambda m: f"{m[1]} {ano}" if any(m.start() - f <= _PERTO and i - m.end() <= _PERTO for i, f in achados)
                           else m[0], t)
        return _VALOR.sub(lambda m: m[0] if m[2] == "879" and "2.500" not in t else m[1] + novos[m[2]] + (m[3] or ""), t2)

    return "\n".join(linha(t) for t in texto.split("\n"))


def atualizar_tudo(valor: Any, quando: date | datetime | None = None) -> Any:
    """O mesmo em todos os textos de um cadastro. "honorarios" fica: é regra do escritório, não valor do governo."""
    if isinstance(valor, str):
        return atualizar(valor, quando)
    if isinstance(valor, dict):
        return {k: v if k == "honorarios" else atualizar_tudo(v, quando) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return type(valor)(atualizar_tudo(v, quando) for v in valor)
    if is_dataclass(valor) and not isinstance(valor, type) and isinstance(getattr(valor, "texto", None), str):
        return replace(valor, texto=atualizar(valor.texto, quando))
    return valor


def na_entrada(entrada: Any) -> Any:
    """A Entrada do turno com roteiro, regras e conhecimento no valor do dia."""
    from app.cerebro import catalogo

    usar_o_dia(entrada.agora)
    maternidade = catalogo.familia_do_produto(getattr(entrada.produto, "config", None) or {}) == "salario_maternidade"
    _sem_total.set(maternidade and not pode_dizer_o_total(entrada.fatos))
    if _ano() == ANO_DOS_TEXTOS and not _sem_total.get():
        return entrada
    produto = entrada.produto
    if is_dataclass(produto) and isinstance(getattr(produto, "config", None), dict):
        produto = replace(produto, config=atualizar_tudo(produto.config))
    return replace(entrada, instrucoes=atualizar_tudo(entrada.instrucoes), conhecimento=atualizar_tudo(entrada.conhecimento),
                   produto=produto)


def na_saida(mensagens: list[dict[str, Any]], entrada: Any, fatos: dict[str, Any]) -> list[dict[str, Any]]:
    """A resposta também: a IA pode repetir o total do histórico, ou a mãe contar a data do parto agora."""
    from app.cerebro import catalogo

    if catalogo.familia_do_produto(getattr(entrada.produto, "config", None) or {}) != "salario_maternidade" \
            or pode_dizer_o_total(fatos):
        return mensagens
    return [{**m, "texto": sem_o_total(m["texto"])} if isinstance(m.get("texto"), str) else m for m in mensagens]
