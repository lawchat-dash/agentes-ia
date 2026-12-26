"""A conta dos honorários, feita pelo sistema (dono, 26/12): a IA nunca calcula, só envia o exemplo pronto.

Lê a regra do cadastro do escritório (config.conhecimento.honorarios) e monta UM exemplo em reais. Todo número do cadastro
precisa ser entendido: sobrou um percentual, um valor em R$ ou uma quantidade sem explicação, não sai exemplo (None) e a IA
explica como antes. Errar a conta é pior do que não dar exemplo.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

# Vigência -> valor. 2027: Decreto 13.219, de 23/12/2026. Ano sem valor aqui: nenhum exemplo que dependa dele.
SALARIOS_MINIMOS = {2026: Decimal(1621), 2027: Decimal(1743)}
BENEFICIO_DE_EXEMPLO = Decimal(1800)          # redondo em 3, 4, 5 e 6 parcelas divididas por 10 ou 12
ATRASADOS_DE_EXEMPLO = Decimal(10000)
TOTAL_DE_EXEMPLO = Decimal(6000)
ABERTURA = "Um exemplo, só pra ficar fácil de entender:"

_PALAVRAS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8,
             "nove": 9, "dez": 10, "onze": 11, "doze": 12}
_N = r"(\d+|" + "|".join(_PALAVRAS) + r")"


def salario_minimo(quando: date | datetime | None) -> Decimal | None:
    return SALARIOS_MINIMOS.get((quando or date.today()).year)


def _limpo(texto: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", t.replace("*", ""))


def _n(texto: str) -> int:
    return int(texto) if texto.isdigit() else _PALAVRAS[texto]


def reais(valor: Decimal) -> str:
    valor = valor.quantize(Decimal("0.01"), ROUND_HALF_UP)
    inteiro, centavos = f"{valor:,.2f}".split(".")
    return "R$ " + inteiro.replace(",", ".") + ("" if centavos == "00" else "," + centavos)


@dataclass(frozen=True)
class Regra:
    tipo: str                        # parcelas | minimos | primeiro_ano | total
    quantidade: int = 0              # parcelas do benefício ou salários mínimos
    percentual: int = 0              # do primeiro ano ou do total
    piso_minimos: int = 0            # "nunca menos que N salários mínimos"
    vezes: int = 0                   # parcelamento
    atrasados: int = 0               # percentual do escritório
    consultoria: tuple[int, ...] = ()  # até 1 SM, de 1 a 2, mais de 2
    fixo: bool = False               # "parcelado em 12 vezes", sem "até"
    varia: bool = False              # a quantidade de parcelas pode variar
    nada_se_negado: bool = False


_BASES = (
    ("minimos", re.compile(rf"\b(?:cobra|aprovado o beneficio:) {_N} salarios minimos\b")),
    ("parcelas", re.compile(rf"\b{_N} (?:parcelas|salarios) d[oe] (?:valor do )?beneficio\b|\bpaga(?:r)? {_N} beneficios\b")),
    ("primeiro_ano", re.compile(r"\b(\d+)% (?:de 12 parcelas|sobre os valores recebidos durante o primeiro ano)")),
    ("total", re.compile(r"\b(\d+)% do valor total\b")),
)
_PISO = re.compile(rf"\b(?:nunca menos que|inferior(?:es)? a) {_N} salarios minimos\b")
_VEZES = re.compile(rf"\b(?:em ate|em) {_N} ?(?:x|vezes)\b")
_ATRASADOS = (
    re.compile(r"\b(\d+)% (?:ficam com o escritorio|desses atrasados|se houver (?:algum )?valor(?:es)? (?:de )?atrasad)"),
    re.compile(r"\bescritorio (?:fica )?com (?:apenas )?(\d+)%"),
)
_DO_CLIENTE = re.compile(r"\bvoce fica com (\d+)%")
_RECURSO = re.compile(r"se for preciso entrar com recurso, acrescenta [^.]*\.")
_CONSULTORIA = re.compile(r"consultoria juridica inicial, tambem so se ganhar: r\$ (\d+) se o beneficio for de ate um salario minimo, "
                          r"r\$ (\d+) se for de um a dois salarios e r\$ (\d+) se for de mais de dois\.")
_NEGADO = re.compile(r"\bso (?:paga|vamos receber|recebe) se\b|\bnegado\b[^.]*\bnao (?:nos )?(?:deve|devera|paga)\b|"
                     r"nao for aprovado, nao paga")


def _unico(valores: list[int]) -> int | None:
    """O valor, se todas as menções dizem o mesmo; 0 sem menção; None em contradição."""
    return (valores[0] if len(set(valores)) == 1 else None) if valores else 0


def ler_regra(texto: str | None) -> Regra | None:
    """A regra do cadastro, ou None se algum número dele não foi entendido."""
    t = _limpo(texto)
    if not t:
        return None
    consultoria: tuple[int, ...] = ()
    if m := _CONSULTORIA.search(t):
        consultoria = tuple(int(g) for g in m.groups())
        t = _CONSULTORIA.sub(" ", t)
    t = _RECURSO.sub(" ", t)                         # recurso muda o valor: o exemplo é o do caso sem recurso
    if "r$" in t or re.search(r"\bentrada de\b", t):
        return None
    achados = [(tipo, [_n(next(g for g in m.groups() if g)) for m in padrao.finditer(t)]) for tipo, padrao in _BASES]
    achados = [(tipo, _unico(v)) for tipo, v in achados if v]
    if len(achados) != 1 or not achados[0][1]:
        return None
    tipo, valor = achados[0]
    piso = _unico([_n(m[1]) for m in _PISO.finditer(t)])
    vezes = _unico([_n(m[1]) for m in _VEZES.finditer(t)])
    atrasados = _unico([int(m[1]) for p in _ATRASADOS for m in p.finditer(t)])
    if None in (piso, vezes, atrasados):
        return None
    em_percentual = tipo in ("primeiro_ano", "total")
    conhecidos = {atrasados, 100 - atrasados} if atrasados else set()
    if em_percentual:
        conhecidos.add(valor)
    if {int(p) for p in re.findall(r"(\d+)(?:[.,]\d+)? ?%", t)} - conhecidos or re.search(r"\d+[.,]\d+ ?%", t):
        return None
    if any(int(m[1]) != 100 - atrasados for m in _DO_CLIENTE.finditer(t)):
        return None
    quantidades = {_n(m) for m in re.findall(rf"\b{_N} (?:parcelas|salarios|beneficios|mensalidades|boletos)\b", t)}
    if quantidades - ({12} if em_percentual else {valor, piso}):
        return None
    if tipo == "primeiro_ano" and vezes not in (0, 12):
        return None
    if re.search(r"\bate x\b", t):
        vezes = 0                                    # cadastro sem o número de vezes: o exemplo não fala de parcelar
    return Regra(tipo, quantidade=0 if em_percentual else valor, percentual=valor if em_percentual else 0, piso_minimos=piso,
                 vezes=vezes, atrasados=atrasados, consultoria=consultoria,
                 fixo="em ate" not in t, varia="pode variar" in t, nada_se_negado=bool(_NEGADO.search(t)))


def _parcelado(total: Decimal, vezes: int, fixo: bool = False) -> str:
    if not vezes:
        return ""
    cada = total / vezes
    exata = cada == cada.quantize(Decimal("0.01"))
    return f", em {'' if fixo else 'até '}{vezes}x de {'' if exata else 'cerca de '}{reais(cada)}"


def exemplo(texto: str | None, familia: str | None, quando: date | datetime | None = None) -> str | None:
    """O balão pronto com a conta certa, ou None quando não dá para ter certeza."""
    regra = ler_regra(texto)
    minimo = salario_minimo(quando)
    if regra is None or minimo is None:
        return None
    bpc = str(familia or "").startswith(("bpc", "reativacao_bpc"))
    beneficio = minimo if bpc else BENEFICIO_DE_EXEMPLO
    if beneficio < minimo:                           # o mínimo passou do exemplo: o piso valeria e a conta seria outra
        return None
    do_mes = f"Com o BPC, que hoje é de {reais(minimo)} por mês" if bpc else f"Com um benefício de {reais(beneficio)} por mês"
    linhas = [ABERTURA]
    if regra.tipo == "parcelas":
        total = beneficio * regra.quantidade
        if minimo * regra.piso_minimos > total:
            return None
        linhas.append(f"• {do_mes}, os honorários são {regra.quantidade} vezes esse valor: "
                      f"{reais(total)}{_parcelado(total, regra.vezes, regra.fixo)}.")
        if regra.piso_minimos and not bpc:
            linhas.append(f"• O mínimo são {regra.piso_minimos} salários mínimos: hoje, {reais(minimo * regra.piso_minimos)}.")
    elif regra.tipo == "minimos":
        total = minimo * regra.quantidade
        linhas.append(f"• Os honorários são {regra.quantidade} salários mínimos: hoje, {reais(total)}{_parcelado(total, regra.vezes, regra.fixo)}.")
    elif regra.tipo == "primeiro_ano":
        cada = beneficio * regra.percentual / 100
        linhas.append(f"• {do_mes}, o escritório recebe {reais(cada)} por mês durante 12 meses"
                      f"{' (o padrão)' if regra.varia else ''}: {reais(cada * 12)} no total. Depois, o benefício fica inteiro com você.")
    else:
        do_escritorio = TOTAL_DE_EXEMPLO * regra.percentual / 100
        linhas.append(f"• Se o benefício der {reais(TOTAL_DE_EXEMPLO)} no total, {reais(TOTAL_DE_EXEMPLO - do_escritorio)} ficam com você "
                      f"e {reais(do_escritorio)} com o escritório.")
    if regra.consultoria:
        faixa = 0 if beneficio <= minimo else 1 if beneficio <= 2 * minimo else 2
        linhas.append(f"• A consultoria inicial, também só se ganhar, seria {reais(Decimal(regra.consultoria[faixa]))}.")
    if regra.atrasados:
        do_escritorio = ATRASADOS_DE_EXEMPLO * regra.atrasados / 100
        linhas.append(f"• Se houver {reais(ATRASADOS_DE_EXEMPLO)} de atrasados, {reais(ATRASADOS_DE_EXEMPLO - do_escritorio)} ficam com você "
                      f"e {reais(do_escritorio)} com o escritório.")
    fim = "É só um exemplo: o valor certo sai quando o INSS aprovar."
    return "\n".join([*linhas, fim + (" Se for negado, você não paga nada." if regra.nada_se_negado else "")])


_VALOR = re.compile(r"r\$ ?(\d[\d.]*(?:,\d{1,2})?)( mil)?|\b(\d[\d.]*(?:,\d{1,2})?)( mil)?(?: de)? reais\b|\b(\d[\d.]*) mil\b")


def valores_em_reais(texto: str | None) -> set[Decimal]:
    achados = set()
    for m in _VALOR.finditer(_limpo(texto)):
        bruto = (m[1] or m[3] or m[5]).strip(".")
        inteiro, _, centavos = bruto.partition(",")
        numero = Decimal((inteiro.replace(".", "") or "0") + "." + (centavos or "0"))
        achados.add(numero * (1000 if m[2] or m[4] or m[5] else 1))
    return achados
