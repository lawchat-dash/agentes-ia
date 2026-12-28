"""O que a casa já disse dos honorários e quais valores em reais aparecem num texto.

O exemplo em reais que o sistema calculava e mandava depois do áudio (26/12) saiu em 28/12, a pedido do dono: ficou confuso.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

# Vigência -> valor. 2027: Decreto 13.219, de 23/12/2026.
SALARIOS_MINIMOS = {2026: Decimal(1621), 2027: Decimal(1743)}
# Começo do exemplo antigo: quem já o recebeu pode perguntar dos valores dele.
ABERTURA = "Um exemplo, só pra ficar fácil de entender:"

_PALAVRAS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8,
             "nove": 9, "dez": 10, "onze": 11, "doze": 12}
_N = r"(\d+|" + "|".join(_PALAVRAS) + r")"


def salario_minimo(quando: date | datetime | None) -> Decimal | None:
    return SALARIOS_MINIMOS.get((quando or date.today()).year)


def _limpo(texto: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", t.replace("*", ""))


def reais(valor: Decimal) -> str:
    valor = valor.quantize(Decimal("0.01"), ROUND_HALF_UP)
    inteiro, centavos = f"{valor:,.2f}".split(".")
    return "R$ " + inteiro.replace(",", ".") + ("" if centavos == "00" else "," + centavos)


# 27/12 (Sousa & Costa a3c6e205 e 82053ebc): os dois assinaram sem ouvir os honorários. O lembrete "parcelas de mais de 5 anos
# podem ficar de fora" fala de parcela e tem número: passava por honorários explicados, a IA recebia "já foram apresentados" e
# ia direto para a ficha. Só conta a frase que diz QUANTO o escritório cobra; parcelar em 12 vezes, sozinho, não diz.
_DE_2 = r"(?:\d+|" + "|".join(p for p, n in _PALAVRAS.items() if n > 1) + r")"        # "um benefício mensal" não é quantidade
_QUANTO = re.compile(rf"\b\d+ ?%|\bpor cento\b|r\$ ?\d|\b{_DE_2} (?:\w+ ){{0,2}}?(?:parcelas?|beneficios?|salarios?|mensalidades?|valores|meses do beneficio)\b|"
                     rf"\b{_DE_2} vezes (?:o|esse|este) valor\b")
_QUEM_COBRA = re.compile(
    r"\bhonorari\w*|\bcobr(?:a|amos|am|anca|ad[oa]s?)\b|\bescritorio (?:\w+ )?(?:recebe|fica|ficam|ganha|com)\b|\b(?:com|para|pro|ao) (?:o )?escritorio\b|"
    r"\b(?:nos )?ficamos com\b|\b(?:voces?|so|se|ha|nos) (?:so )?paga\w*\b|\bpag(?:o|a|os|as) (?:so |somente |apenas )?(?:no final|ao final|quando|depois|se)\b|"
    r"\bdevid[oa]s?\b|\bparcelas? (?:sao )?(?:mensais |do valor )?(?:do |de )(?:proprio |seu )?(?:beneficio|auxilio)\b|\d+ ?% de 12 parcelas|"
    r"\d+ ?% (?:d[oe]s? |sobre |em cima )?(?:os |eventua\w+ |valor(?:es)? )*(?:atrasad|retroativ)")
# "O Auxílio-Acidente é 50% do salário de benefício": é o valor do lead, não o que o escritório cobra.
_VALOR_DO_LEAD = re.compile(r"\b(?:50 ?%|cinquenta por cento|metade) (?:d[oae]s? )(?:\w+ ){0,3}?(?:salarios?|media|base)\b")
_SO_O_PARCELAMENTO = re.compile(rf"\b(?:em )?ate {_N} ?(?:x|vezes|parcelas)\b|\b(?:em )?{_N} ?(?:x|vezes)(?= sem juros| no boleto| iguais)")
_PARCELA_ANTIGA = re.compile(r"\bantig\w+|\bde fora\b|\b(?:mais de|ultimos|ate) (?:5|cinco) anos\b|\bseguro[ -]?desemprego\b|\bauxilio[ -]?doenca\b")
_FRASES = re.compile(r"(?<=[.!?;])\s+|\n+")


def diz_quanto_cobra(texto: str | None) -> bool:
    """A mensagem explica as condições dos honorários (percentual, parcelas do benefício, salários ou valor)."""
    for frase in _FRASES.split(str(texto or "")):
        t = _limpo(frase)
        if _PARCELA_ANTIGA.search(t) and not re.search(r"\bhonorari|\bescritorio\b|%", t):
            continue
        t = _VALOR_DO_LEAD.sub(" ", _SO_O_PARCELAMENTO.sub(" ", t))
        if _QUANTO.search(t) and _QUEM_COBRA.search(t):
            return True
    return False


def fala_das_condicoes(texto: str | None) -> bool:
    """Diz quanto cobra ou como se paga ("os honorários podem ser divididos em até 12 vezes"): o que o áudio explica."""
    return diz_quanto_cobra(texto) or any(
        _SO_O_PARCELAMENTO.search(t) and re.search(r"\bhonorari|\bcobra|\bpagamento\b|\besse valor\b", t)
        for t in map(_limpo, _FRASES.split(str(texto or ""))))


# "[mídia enviada: URL]" é a nossa; as outras vieram do n8n com o nome do arquivo ("[áudio enviado: honorarios-5salarios]").
_NOME_DA_MIDIA = re.compile(r"\[(?:m[ií]dia enviada|[áa]udio enviado|v[ií]deo enviado|voc[êe] enviou [^\]:]*):[^\]]*honorari", re.I)
_MIDIA = re.compile(r"\[(?:m[ií]dia enviada|[áa]udio enviado|v[ií]deo enviado|voc[êe] enviou)\b|https?://\S+\.(?:ogg|mp3|mp4|m4a|opus)\b", re.I)
_CONFERIU = re.compile(r"\bentend\w+\b.{0,40}\b(?:honorari\w*|nossa cobranca)\b.*\?", re.S)


def ja_apresentados(falas_da_casa: list[str]) -> bool:
    """O áudio, o vídeo ou o texto dos honorários já saiu. `falas_da_casa`: só as mensagens da casa, na ordem."""
    falas = [str(f or "") for f in falas_da_casa]
    for i, fala in enumerate(falas):
        if _NOME_DA_MIDIA.search(fala) or diz_quanto_cobra(fala):
            return True
        # Mídia trazida de outro sistema vem sem nome: vale a pergunta de conferência logo depois dela.
        if _CONFERIU.search(_limpo(fala)) and any(_MIDIA.search(f) for f in falas[max(0, i - 3):i]):
            return True
    return False


_VALOR = re.compile(r"r\$ ?(\d[\d.]*(?:,\d{1,2})?)( mil)?|\b(\d[\d.]*(?:,\d{1,2})?)( mil)?(?: de)? reais\b|\b(\d[\d.]*) mil\b")


def valores_em_reais(texto: str | None) -> set[Decimal]:
    achados = set()
    for m in _VALOR.finditer(_limpo(texto)):
        bruto = (m[1] or m[3] or m[5]).strip(".")
        inteiro, _, centavos = bruto.partition(",")
        numero = Decimal((inteiro.replace(".", "") or "0") + "." + (centavos or "0"))
        achados.add(numero * (1000 if m[2] or m[4] or m[5] else 1))
    return achados
