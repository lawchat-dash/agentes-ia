"""O material da ficha cadastral (app/contrato/ficha.py) e a prova de cada dado.

Só entra na ficha o que está no contrato assinado ou o que o CLIENTE disse, mandou ou confirmou. Aqui ficam os dados do
contrato, as datas e os números em qualquer jeito de escrever, a senha (tirada antes de a conversa ir para a IA) e a procura do
trecho que a IA copiou (Material.achar). Tudo puro: sem banco, sem rede e sem log."""

from __future__ import annotations

import bisect
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from app.notificacoes import fuso

FUSO = fuso("America/Sao_Paulo")
LETRAS_DA_CONVERSA = 90_000                  # acima disso encurta as mensagens enormes; depois fica o começo (o caso) e o fim
LETRAS_DO_TRECHO = 1_500                     # o que a IA copia como prova; mais que isso é saída estragada
OMITIDA = "[senha omitida]"
VAZIOS = {"nao informado", "nao informada", "nao consta", "sem informacao", "desconhecido", "nao mencionado", "nao sei"}


# ---------------------------------------------------------------------------- texto
def sem_acento(texto: Any) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def normal(texto: Any) -> str:
    """Minúsculas, sem acento, só letras e números: o que serve para comparar."""
    return re.sub(r"[^a-z0-9]+", " ", sem_acento(texto)).strip()


def uma_linha(texto: Any) -> str:
    return " ".join(str(texto or "").split())


def digitos(texto: Any) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def dia_escrito(quando: Any) -> str:
    if not isinstance(quando, datetime):
        return ""
    return f"{(quando.astimezone(FUSO) if quando.tzinfo else quando):%d/%m/%Y}"


# Palavras que não trazem dado do caso: as de ligação e o jeito de escrever da ficha ("nascido em", "continua").
_COMUNS = set("""para pela pelo pelos pelas pra pro como mais muito muita menos bem mal quando onde que qual quem esta este essa
    esse isso isto aqui ali depois antes ainda tambem porque pois mas sobre entre desde ate com sem por dos das uma uns umas
    aos nos nas num numa seu sua seus suas meu minha meus minhas dele dela deles delas voce ele ela eles elas eu nao sim
    ser ter foi era sou sao tem tinha tenho teve estava estou sido seja ficou fica fez faz fazer vai vou ano anos mes meses
    dia dias hoje outro outra outros outras todo toda todos so ja cliente clientes atendente informado informada informou disse
    relata relatou conforme cerca aproximadamente devido durante apos atualmente momento reais janeiro fevereiro marco abril
    maio junho julho agosto setembro outubro novembro dezembro
    nascido nascida idade data desde continua continuam segue permanece possui realiza realizou utiliza usa apresenta refere
    necessita referente valor mensal mensais junto junta alem demais pessoa pessoas morador moradores requerente titular
    segurado segurada representante proprio propria caso situacao atual contou explicou motivo tipo feito feita total minimo
    minimos partir perguntou relato""".split())
# O jeito de escrever da ficha para o que o cliente fala: "fratura" vale para "quebrei", "queda" para "caí".
_MESMA_COISA = {
    "fratu": ("quebr", "trinc"), "queda": ("cai", "caiu", "cair", "caind"), "cirur": ("oper", "opera", "opero", "opere"),
    "opera": ("cirur",), "opero": ("cirur",), "ruptu": ("rompe", "rompi", "estou", "arreb"), "placa": ("plaqu",),
    "dific": ("consi", "diffi"), "limit": ("consi",), "dores": ("dor", "doi", "doe"), "dor": ("dores", "doi", "doe"),
    "marid": ("espos",), "espos": ("marid", "mulhe"), "filho": ("filha", "menin", "bebe", "crian"),
    "filha": ("filho", "menin", "bebe"), "curad": ("curat",), "curat": ("curad",), "tutor": ("tutel",), "tutel": ("tutor",),
    "morte": ("finad", "falec", "morre", "morri", "obito", "viuv"), "falec": ("finad", "morre", "morri", "morte", "obito", "viuv"),
    "salar": ("ganha", "ganho", "receb"), "renda": ("ganha", "ganho", "receb", "salar"), "liqui": ("sobra", "limpo"),
    "demis": ("mand", "embor", "demit", "sai", "dispe"), "demit": ("mand", "embor", "dispe"), "dispe": ("mand", "embor", "demit"),
    "saida": ("sai", "saiu", "embor", "demit"), "desem": ("parad",), "traba": ("servi", "empre"), "empre": ("traba", "firma"),
    "cartei": ("clt", "regis"), "carte": ("clt", "regis"), "clt": ("carte", "regis"), "regis": ("carte", "clt"),
    "domes": ("baba", "faxin", "cuida", "patro"), "moto": ("motoc",), "motoc": ("moto",), "motor": ("uber", "aplic", "taxi"),
    "uber": ("motor", "aplic"), "autis": ("tea", "espec"), "tea": ("autis", "espec"),
    "gesta": ("gravi",), "gravi": ("gesta",), "parto": ("nasc", "nasce"), "nasci": ("nasce", "parto"), "medic": ("remed",),
    "remed": ("medic",), "acomp": ("trata", "terap", "consu", "psico", "medic"),
    "trata": ("acomp", "terap", "psico", "medic", "remed", "fisio", "cura"),
    "dra": ("douto",), "douto": ("dra",), "aluga": ("alugu",), "proce": ("justi", "judic", "acao"), "justi": ("proce", "judic"),
    "judic": ("proce", "justi"), "acao": ("proce", "justi"), "reque": ("pedi", "pedid", "entra", "solic"),
    "pedid": ("pedi", "entra", "reque", "solic"), "pediu": ("entra", "reque", "solic"), "negad": ("indef", "negar", "recus"),
    "negat": ("negad", "negar", "indef", "recus"), "indef": ("negad", "negar"), "recur": ("recor",), "recor": ("recur",),
    "doenc": ("afast", "encos"), "afast": ("encos", "doenc", "parad", "licen", "atest"), "rural": ("roca", "sitio", "lavou", "fazen"),
    "escol": ("creche", "crech"), "pagam": ("pago", "pagou", "cai"), "contr": ("paga", "pagu", "pago", "carne", "guia", "recol"),
    "defes": ("respo", "conte", "recor", "recur", "justi"), "cadun": ("cad", "unico", "cras"),
    "defic": ("espec", "autis", "laudo", "tea", "down", "cadei", "esqui", "retar", "sindr", "paral", "cego", "surd", "epile", "doenc"),
    "acess": ("senha", "entra", "login", "gov", "aplic"), "negou": ("negad", "negar", "indef", "recus"), "ctps": ("carte", "regis"), "fisio": ("trata",)}
# Palavra que muda o caso (lado, gravidade, parte do corpo, diagnóstico): só entra se foi dita perto da prova.
_MUDA_O_CASO = re.compile(
    r"^(?:direit[oa]s?|esquerd[oa]s?|bilatera\w*|ambos|ambas|amputa\w*|cronic[oa]|graves?|permanent\w*|definitiv[oa]|parcial|"
    r"placas?|pinos?|parafusos?|hastes?|proteses?|expost[oa]|judicia\w*|trajeto|registrad[oa]|registro|clt|mei|autonom[oa]|"
    r"deficien\w*|invalid\w*|"
    r"cabeca|crani\w*|olhos?|visao|ouvidos?|audicao|pescoco|cervical|ombros?|clavicula|escapula|bracos?|antebracos?|cotovel\w*|"
    r"punhos?|maos?|dedos?|polegar\w*|costelas?|coluna|lombar|vertebra\w*|bacia|quadril|femur|coxas?|joelhos?|patela|menisc\w*|"
    r"ligament\w*|tibia|fibula|pernas?|panturrilha\w*|tornozel\w*|calcanhar\w*|tenda\w*|umero|radio|ulna|pes?|"
    r"autis\w*|tea|tdah|epileps\w*|convuls\w*|depress\w*|ansied\w*|panico|burnout|bipolar\w*|esquizo\w*|sindrome|down|paralis\w*|"
    r"ceg[oa]|cegueira|surd\w*|hernia\w*|tendinit\w*|artros\w*|artrit\w*|bursit\w*|fibromial\w*|lupus|cancer|tumor\w*|diabet\w*|"
    r"avc|derrame|infart\w*|cardiac\w*|hiv|hanseni\w*|tuberculos\w*|alzheimer|parkinson|demenc\w*|microcefal\w*|hidrocefal\w*|"
    r"retardo|osteo\w*|trombos\w*|infecc\w*|necros\w*|escoliose|covid)$")
PARENTES = re.compile(r"^(?:mae|pai|avo|avos|tio|tia|irma|irmao|irmaos|filh[oa]s?|net[oa]s?|espos[oa]|marido|mulher|sogr[oa]|prim[oa]|"
                       r"cunhad[oa]|sobrinh[oa]s?|madrasta|padrasto|entead[oa]|companheir[oa]|genro|nora|curador\w*|tutor\w*)$")
# Resposta que não traz dado nenhum: sozinha não prova nem vai para o campo.
SEM_DADO = set("""entendi entendido entendeu obrigado obrigada beleza blz certo certa certinho isso exato exatamente claro perfeito
    combinado pode quero vamos aham uhum okay bom boa tarde noite ola positivo valeu gostaria saber pronto show otimo mesmo
    correto confirmo confirmado verdade certeza ficou""".split())
_NEGACAO = re.compile(r"\b(?:nao|nunca|sem|nenhum\w*|nada|nem|jamais)\b")
_NEGACAO_DITA = re.compile(r"\b(?:nao|naum|n|nn|nunca|sem|nenhum\w*|nada|nem|jamais|par(?:ou|ei|ado|ada)|perd\w*|falt\w*|deix\w*|neg\w*|"
                           r"indefer\w*|dific\w*|impossiv\w*|acab\w*|cort\w*|sumi\w*)\b")
_VERBOS = {"consegue": r"cons[ei]g\w*", "recebe": r"receb\w*", "recebeu": r"receb\w*", "trabalha": r"trabalh\w*", "tem": r"te(?:m|nho)",
           "possui": r"te(?:m|nho)", "paga": r"pag\w*", "sabe": r"sei|sab\w*", "anda": r"and\w*", "fala": r"fal\w*"}


def palavras(texto: Any) -> list[str]:
    """As palavras que dizem alguma coisa do caso."""
    return [p for p in normal(texto).split()
            if (len(p) >= 3 or p == "pe") and p not in _COMUNS and p not in _NUMEROS and not p.isdigit()]


def diz_algo(texto: str) -> bool:
    """"sim", "ok entendi" e "pode ser" não trazem dado nenhum."""
    return bool(set(palavras(texto)) - SEM_DADO) or bool(digitos(texto))


def _iguais(p: str, comecos: set[str]) -> bool:
    """A palavra (ou outro jeito de dizer) está entre as ditas, sem aceitar só o comecinho parecido."""
    return p[:5] in comecos or any(s in comecos for s in _MESMA_COISA.get(p[:5], ()))


def mesmo_assunto(a: Any, b: Any, fora: frozenset[str] = frozenset()) -> bool:
    """Os dois textos falam da mesma coisa: uma palavra (ou outro jeito de dizer) ou um número em comum."""
    x, y = ({p for p in palavras(t) if p[:5] not in fora} for t in (a, b))
    comecos = {p[:n] for p in y for n in (3, 4, 5)}
    curtos = {p for p in normal(b).split() if p in ("cat", "rg", "cpf", "nis", "mei", "clt", "cid", "nb")}
    return any(_iguais(p, comecos) for p in x) or bool(curtos & set(normal(a).split())) or bool(numeros(a) & numeros(b))


# ---------------------------------------------------------------------------- números e datas
_MESES = {m: i for i, m in enumerate(("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro",
                                      "outubro", "novembro", "dezembro"), 1)}
_NOMES_DOS_MESES = ("", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
                    "novembro", "dezembro")
NOME_MES = "|".join(_MESES)
_NUMEROS = {n: i for i, n in enumerate(("", "um", "dois", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze",
                                        "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove", "vinte")) if n}
_NUMEROS |= {"uma": 1, "duas": 2, "catorze": 14, "primeiro": 1, "primeira": 1, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
             "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100, "cento": 100, "duzentos": 200, "duzentas": 200, "trezentos": 300,
             "trezentas": 300, "quatrocentos": 400, "quinhentos": 500, "seiscentos": 600, "setecentos": 700, "oitocentos": 800,
             "novecentos": 900}
_SEP = r"\s*[/.\-]\s*"
_ANTES, _DEPOIS = r"(?<!\d)(?<!\d[.\-/])", r"(?![.\-/]?\d)"        # número de processo (5001234-56.2023.4.03.6100) não é data
_DIA_MES_ANO = re.compile(rf"{_ANTES}(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}(\d{{4}}|\d{{2}}){_DEPOIS}")
_DIA_DE_MES = re.compile(rf"(?<!\d)(\d{{1,2}}|primeiro)o?\s+(?:de\s+)?({NOME_MES})\s*(?:de|do|/|,)?\s*(\d{{4}}|\d{{2}})(?!\d)")
_MES_ANO = re.compile(rf"{_ANTES}(\d{{1,2}})(?:{_SEP}|\s+de\s+)(\d{{4}}){_DEPOIS}")
_MES_DE_ANO = re.compile(rf"\b({NOME_MES})\s*(?:(?:de|do|/|,)?\s*(\d{{4}})|(?:de|do|/)\s*(\d{{2}}))(?!\d)(?!\s*(?:anos?|dias?|mes))")
_DIA_E_MES = re.compile(rf"{_ANTES}(\d{{1,2}})\s*/\s*(\d{{1,2}})(?!\s*[/.\-]?\s*\d)")
_MILHAR = re.compile(r"(?<=\d)\.(?=\d{3}(?!\d))")


def _ano(texto: str) -> int:
    a = int(texto)
    return a if a > 99 else (2000 + a if a <= datetime.now(FUSO).year % 100 + 1 else 1900 + a)


def _achar_datas(t: str) -> Iterator[tuple[int, int, int | None, int, int]]:
    """(começo, fim, dia ou None, mês, ano) de cada data de um texto sem acento, em qualquer jeito de escrever."""
    usados: list[tuple[int, int]] = []
    for padrao in (_DIA_MES_ANO, _DIA_DE_MES, _MES_ANO, _MES_DE_ANO):
        for m in padrao.finditer(t):
            partes = [g for g in m.groups() if g]
            dia = (_NUMEROS.get(partes[0]) or int(partes[0])) if len(partes) == 3 else None
            mes, ano = _MESES.get(partes[-2]) or int(partes[-2]), _ano(partes[-1])
            if not 1 <= mes <= 12 or not 1900 <= ano <= datetime.now(FUSO).year + 2 or (dia is not None and not 1 <= dia <= 31) \
                    or any(a < m.end() and m.start() < b for a, b in usados):
                continue
            usados.append(m.span())
            yield m.start(), m.end(), dia, mes, ano


def datas(texto: Any) -> tuple[set[tuple[int, int, int]], set[tuple[int, int]], str]:
    """(dias completos, mês/ano, o texto sem as datas)."""
    t = sem_acento(texto)
    dias, meses, resto = set(), set(), list(t)
    for a, b, dia, mes, ano in _achar_datas(t):
        meses.add((mes, ano))
        if dia is not None:
            dias.add((dia, mes, ano))
        resto[a:b] = " " * (b - a)
    return dias, meses, "".join(resto)


def sem_milhar(texto: str) -> str:
    """"1.800,00" -> "1800"."""
    return re.sub(r"(?<=\d),00(?!\d)", "", _MILHAR.sub("", texto))


def _por_extenso(texto: str) -> set[int]:
    """"mil e quinhentos" -> 1500, "2 mil e 300" -> 2300, "sessenta e sete" -> 67 (e cada parte sozinha)."""
    lista = re.findall(r"[a-z]+|\d+|[^\sa-z\d]", texto)            # a vírgula separa: "quinhentos, 2 mil"
    achados: set[int] = set()
    total = parte = cabe = 0                                       # `cabe`: até quanto o próximo número ainda soma neste
    for p in lista:
        if p == "e":
            continue
        n = int(p) if p.isdigit() and len(p) <= 3 else _NUMEROS.get(p)
        if p == "mil":
            total, parte, cabe = 1000 * (parte or 1), 0, 1000
            achados.add(total)
        elif n is None:
            total = parte = cabe = 0
        else:
            total, parte = (total, parte + n) if n < cabe else (0, n)
            cabe = 100 if n >= 100 and n % 100 == 0 else 10 if n >= 20 and n % 10 == 0 else 0
            achados |= {n, total + parte}
    return achados


def numeros(texto: Any) -> set[int]:
    """Os números ditos, em algarismo, por extenso ou como mês; "em 19" e "sou de 59" valem também como ano."""
    t = sem_milhar(sem_acento(texto))
    achados = {int(n) for n in re.findall(r"\d+", t) if len(n) <= 15}
    achados |= {_ano(n) for n in re.findall(r"(?:\b(?:de|em|ano|desde|ate)\s+|[/\-'])(\d{2})(?!\d|\s*(?:anos?|dias?|mes|horas?|h\b|reais|%))", t)}
    lista = normal(t).split()
    if re.search(r"\bano\w* e meio\b", t):
        achados.add(6)                                             # "um ano e meio": 1 ano e 6 meses
    return achados | _por_extenso(t) | {_MESES[p] for p in lista if p in _MESES}


def idade_em(nascimento: tuple[int, int, int], quando: datetime | None) -> int | None:
    if quando is None:
        return None
    dia, mes, ano = nascimento
    return quando.year - ano - ((quando.month, quando.day) < (mes, dia))


class Ditas:
    """O que um texto diz, pronto para comparar com o valor da ficha."""

    def __init__(self, texto: str) -> None:
        self.texto, self.normal = texto, normal(texto)
        t = self.normal
        self.comecos = {p[:n] for p in t.split() if len(p) >= 3 or p == "pe" for n in (3, 4, 5)}
        self.numeros = numeros(texto)
        self.dias, self.meses, _ = datas(texto)
        self.nomes_de_mes = {_MESES[p] for p in t.split() if p in _MESES} | {m for m, _ in self.meses}
        self.nomes_de_mes |= {int(m) for d, m in _DIA_E_MES.findall(texto) if 1 <= int(m) <= 12 and 1 <= int(d) <= 31}
        self.sequencias = [digitos(s) for s in re.findall(r"\d[\d.\-/() ]{3,}\d", texto)]
        self.nega = bool(_NEGACAO_DITA.search(t))

    def tem_sequencia(self, valor: Any) -> bool:
        """CPF, telefone, CEP, NB, processo e valores: só os algarismos, sem os pontos de cada jeito de escrever."""
        d = digitos(valor)
        d = d[2:] if len(d) in (12, 13) and d.startswith("55") else d
        return bool(d) and any(d in s or (len(s) >= 8 and s in d) for s in self.sequencias)


def so_datas_ditas(valor: str, perto: Ditas, anos: set[int]) -> tuple[str, bool]:
    """(o valor com cada data só no que foi dito, alguma data ninguém disse?). "15/03/2019" de quem disse "março de 2019" vira
    "03/2019"; "09/2025" de quem só disse "setembro" vira "setembro". Data completa sai em DD/MM/AAAA."""
    valor = unicodedata.normalize("NFC", valor)
    t = sem_acento(valor)
    if len(t) != len(valor):
        return valor, False
    trocas, faltou = [], False
    for a, b, dia, mes, ano in _achar_datas(t):
        tem_ano = ano in perto.numeros or ano in anos
        tem_mes = mes in perto.nomes_de_mes
        tem_dia = dia is not None and dia in perto.numeros
        if (dia, mes, ano) in perto.dias or (tem_dia and tem_mes and tem_ano):
            novo = f"{dia:02d}/{mes:02d}/{ano}"
        elif tem_mes and tem_ano:                                  # "novembro de 2023" já está bom; "15/03/2019" vira "03/2019"
            novo = valor[a:b] if dia is None and re.match(NOME_MES, t[a:b]) else f"{mes:02d}/{ano}"
        elif tem_mes and not any(m == mes and a != ano for m, a in perto.meses):      # "março" de quem só disse o mês
            novo = f"{dia:02d}/{mes:02d}" if tem_dia else _NOMES_DOS_MESES[mes]
        elif tem_ano and not any(a == ano and m != mes for m, a in perto.meses):
            novo = str(ano)
        else:
            novo, faltou = valor[a:b], True
        trocas.append((a, b, novo))
    for a, b, novo in sorted(trocas, reverse=True):
        valor = valor[:a] + novo + valor[b:]
    return valor, faltou


def numero_sem_prova(valor: str, perto: Ditas, longe: Ditas | None = None, *, anos: frozenset[int] = frozenset(),
                     idades: frozenset[int] = frozenset()) -> bool:
    """O valor traz número ou mês que não foi dito. `longe`: onde número grande e ano também podem estar (observações).
    `anos`: os ditos de outro jeito ("ano passado"). `idades`: as que batem com uma data de nascimento dita."""
    resto = datas(sem_milhar(valor))[2]
    if any(p in _MESES and _MESES[p] not in perto.nomes_de_mes | (longe.nomes_de_mes if longe else set()) for p in normal(resto).split()):
        return True
    for p in normal(resto).split():
        if _NUMEROS.get(p, 0) > 1 and _NUMEROS[p] not in perto.numeros:
            return True
    for m in re.finditer(r"\d[\d.\-/]*\d|\d", resto):
        d = digitos(m.group(0))
        if len(d) >= 5:
            if not any(onde.tem_sequencia(d) or int(d) in onde.numeros for onde in (perto, longe) if onde):
                return True
            continue
        ditos = {int(n) for n in re.findall(r"\d+", m.group(0))}
        if ditos <= perto.numeros | anos or (longe and all(n >= 100 for n in ditos) and ditos <= longe.numeros):
            continue
        if ditos <= idades and re.match(r"\s*anos?\b", resto[m.end():]):
            continue
        return True
    return False


def palavras_novas(valor: str, perto: Ditas, firme: Ditas, tudo: Ditas, rotulo: str = "") -> tuple[int, int, bool]:
    """(palavras do valor que ninguém disse, as que foram ditas, alguma das novas muda o caso?)."""
    do_rotulo = {p[:5] for p in palavras(rotulo)}
    nomes = {normal(p) for p in re.findall(r"(?<=\s)[A-ZÀ-Ý][\wÀ-ÿ]{2,}", valor)}
    novas, ditas, muda = 0, 0, False
    for p in palavras(valor):
        if PARENTES.match(p):                                      # parentesco vale dito em qualquer lugar da conversa
            dita, pesa = _iguais(p, tudo.comecos), True
        elif _MUDA_O_CASO.match(p):
            dita, pesa = _iguais(p, firme.comecos), True
        else:                                                      # "saiu"/"sair": basta o começo
            dita, pesa = p[:3 if len(p) <= 5 else 4] in perto.comecos or _iguais(p, perto.comecos) or p[:5] in do_rotulo \
                or (p in nomes and p[:5] in tudo.comecos), False
        novas, ditas, muda = novas + (not dita), ditas + dita, muda or (pesa and not dita)
    return novas, ditas, muda


def inverteu(valor: str, prova: Ditas) -> bool:
    """O valor nega o que ninguém negou ("não trabalha"), ou afirma o que o cliente negou ("consegue andar")."""
    v, p = normal(valor), normal(prova.texto)
    if _NEGACAO.search(v):
        return not prova.nega
    for verbo, dito in _VERBOS.items():
        if re.search(rf"\b{verbo}\b", v) and re.search(rf"\bnao (?:\w+ )?(?:{dito})\b", p) \
                and not re.search(rf"(?<!nao )\b(?:{dito})\b", re.sub(rf"\bnao \w+ (?:{dito})\b", " ", p)):
            return True
    return False


# ---------------------------------------------------------------------------- dados do contrato
NOMES_DOS_DADOS = {"nome": "Nome completo", "cpf": "CPF", "rg": "RG", "estado_civil": "Estado civil", "profissao": "Profissão",
                   "nacionalidade": "Nacionalidade", "naturalidade": "Naturalidade", "filiacao": "Filiação",
                   "endereco": "Endereço completo", "telefone": "Telefone", "email": "E-mail"}


def telefone(valor: Any) -> str:
    d = digitos(valor)
    d = d[2:] if len(d) in (12, 13) and d.startswith("55") else d
    return f"({d[:2]}) {d[2:-4]}-{d[-4:]}" if len(d) in (10, 11) else uma_linha(valor)


def _endereco(d: dict[str, Any]) -> str:
    v = {k: uma_linha(d.get(k)) for k in ("endereco", "numero", "complemento", "bairro", "cidade", "estado", "cep")}
    if not v["endereco"]:
        return ""
    cep = digitos(v["cep"])
    cep = f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else v["cep"]
    cidade = "/".join(p for p in (v["cidade"], v["estado"]) if p)
    return ", ".join(p for p in (v["endereco"], v["numero"], v["complemento"], v["bairro"], cidade, f"CEP {cep}" if cep else "") if p)


def pessoas_do_contrato(dados: Any) -> tuple[dict[str, str], dict[str, str]]:
    """(quem assinou, o menor titular do benefício) a partir de agentesia_contratos.dados. Sem menor: segundo vazio."""
    from app.contrato.dados import formatar_cpf

    d = {k: "" if normal(v) in VAZIOS else v for k, v in (dados if isinstance(dados, dict) else {}).items()}   # "Não informado" é vazio
    assinou = {k: uma_linha(d.get(k)) for k in ("nome", "rg", "email", "estado_civil", "profissao", "nacionalidade",
                                                "naturalidade", "filiacao")}
    assinou |= {"cpf": formatar_cpf(d.get("cpf")) or uma_linha(d.get("cpf")), "endereco": _endereco(d),
                "telefone": telefone(d.get("telefone")) if d.get("telefone") else ""}
    menor = {"nome": uma_linha(d.get("nomecompletomenor")),
             "cpf": formatar_cpf(d.get("cpfdomenor")) or uma_linha(d.get("cpfdomenor")),
             **{k: uma_linha(d.get(f"{k}domenor")) for k in ("nacionalidade", "naturalidade", "filiacao")}}
    menor = menor if menor["nome"] and normal(menor["nome"]) != normal(assinou["nome"]) else {}      # adulto no modelo de criança
    return {k: v for k, v in assinou.items() if v}, {k: v for k, v in menor.items() if v}


def caso_do_contrato(dados: Any) -> tuple[str, dict[str, str]]:
    """(criança, adulto ou a rogo, quem assina no lugar do titular). Só existe em conta com mais de um modelo de contrato."""
    from app.contrato.dados import formatar_cpf

    d = dados if isinstance(dados, dict) else {}
    caso = str(d.get("caso") or "")
    if caso != "a_rogo":
        return caso, {}
    rogo = {"nome": uma_linha(d.get("rogo_nome")), "cpf": formatar_cpf(d.get("rogo_cpf")) or uma_linha(d.get("rogo_cpf"))}
    return caso, {k: v for k, v in rogo.items() if v}


# ---------------------------------------------------------------------------- senha
_SENHA = re.compile(r"\bsenhas?\b", re.IGNORECASE)
_SENHA_E = re.compile(r"\bsenhas?\b(?:[^\n.!?:=]|\.(?=\S)){0,40}?(\s(?:é|eh|era|ficou|e)\s+|\s*[:=>]\s*|\s[-–]\s)(?=\S)", re.IGNORECASE)
_SENHA_NUMERO = re.compile(r"\bsenhas?\b(?:(?!\b(?:em|desde|ano|de)\b)[^\n.!?\d]){0,40}(\d{3,10})\b"
                           r"(?!\s*(?:d[ií]gito|n[uú]mero|letra|vez|dia|ano|tentativa|caracter))", re.IGNORECASE)
_VAI_MANDAR = re.compile(r"\b(?:vou|posso|quer|passar?|mandar?|mando|enviar?)\b")
# Depois de "a senha é": o que não é a senha ("a senha é a mesma", "é do meu marido", "é difícil").
_NAO_E_SENHA = set("""a o as os um uma e que qual quais essa esta esse este isso aquela aquele do da de dos das dele dela deles no na meu minha
    seu sua nao n sim pra para por com sem muito muita mais menos so tudo toda todas quando porque onde quem igual diferente mesma mesmo
    outra outro nova novo antiga antigo errada errado certa certo correta invalida incorreta bloqueada provisoria temporaria pessoal
    dificil facil complicada importante necessaria obrigatoria segura secreta gov inss celular email cpf usuario login grande curta longa
    simples fraca forte preciso precisa tenho tem eu ele ela voce nunca ainda ja aqui agora depois""".split())
_RESPOSTA_COMUM = _NAO_E_SENHA | SEM_DADO | set("""esqueci perdi lembro sabia pera perai calma momento espera aguarda aguenta mando mandei segue
    enviei consegui consigo quero queria oi opa bom boa moca moço senhora senhor desculpa amanha hoje nenhuma nada recuperei recuperar
    resetar trocar kkk kkkk rsrs assinei assinado pronto""".split())


def _parece_senha(palavra: str) -> bool:
    """Letra com número ou com símbolo ("Juca1985", "Maria@Silva"). E-mail, CPF, CID, data, valor, "10h" e "6x" não são."""
    p = palavra.strip(".,;:!?\"'“”()[]")
    if len(p) < 4 or re.search(r"[^@\s]+@[^@\s]+\.\w", p) or "http" in p.lower() or "www." in p.lower() or p.upper().startswith("R$"):
        return False
    letras, tem_numero = re.search(r"[^\W\d_]", p), re.search(r"\d", p)
    if not letras or re.fullmatch(r"(?i)[a-z]{1,2}\d{1,3}(?:[.\-/]\w{1,3})*|\d+[a-zºª°%]{1,4}\d{0,2}|[a-z]{2}-?\d[\d.\-]+", p):
        return False
    return bool(tem_numero or re.search(r"[@#$%&*_]|!(?=.)", p))


def _so_algarismos(palavra: str) -> bool:
    from app.contrato.dados import cpf_valido

    d = palavra.strip(".,;:!?")
    return d.isdigit() and 3 <= len(d) <= 12 and not cpf_valido(d) and not re.fullmatch(r"(?:55)?[1-9]\d9\d{8}", d)


def _pedido_de_senha(falas: list[tuple[str, str]], i: int) -> tuple[bool, bool]:
    """(a mensagem vem logo depois de alguém falar em senha?, a última pergunta do atendente é a da senha?)."""
    j = i - 1
    while j >= 0 and i - j <= 4 and falas[j][0] == "lead":         # o próprio cliente avisou: "vou te passar a senha"
        if _SENHA.search(falas[j][1]):
            return True, False
        j -= 1
    fim = j
    while j >= 0 and fim - j < 4 and falas[j][0] != "lead":
        if _SENHA.search(falas[j][1]):
            return True, not any("?" in t for _, t in falas[j + 1:fim + 1])
        j -= 1
    return bool(j >= 0 and _SENHA.search(falas[j][1]) and _VAI_MANDAR.search(normal(falas[j][1]))), False


def _sem_a_senha(texto: str, depois_do_pedido: bool, responde_o_pedido: bool, do_cliente: bool, nomes: set[str]) -> tuple[str, list[str]]:
    """(a mensagem sem a senha, as palavras tiradas). Lista vazia: ninguém deu senha nesta mensagem."""
    lista = texto.split()
    if not _SENHA.search(texto) and not depois_do_pedido:
        return texto, []
    suspeitas = [p for p in lista if _parece_senha(p)]
    if _SENHA.search(texto):
        m = _SENHA_E.search(texto)
        primeira = texto[m.end():].split()[0] if m else ""
        limpa = normal(primeira)
        e_sem_acento = bool(m) and m.group(1).strip().lower() == "e"          # "a senha e o CPF" não é "a senha é"
        deu = bool(m) and (_parece_senha(primeira) or digitos(primeira) == primeira.strip(".,;!?") != ""
                           or (do_cliente and not e_sem_acento and limpa and limpa.split()[0] not in _NAO_E_SENHA))
        if deu:                                                    # daí até o fim da frase: a senha pode ter espaço ou vir soletrada
            resto = texto[m.end():]
            corte = re.search(r"[.!?](?=\s)", resto)
            fim = min(corte.end() if corte else len(resto), len(" ".join(resto.split(" ")[:15])))
            novo = f"{texto[:m.end()]}{OMITIDA} {resto[fim:].strip()}".strip()
            for p in suspeitas:
                novo = novo.replace(p, OMITIDA)
            return novo, [primeira, *suspeitas]
        if m := _SENHA_NUMERO.search(texto):
            return texto[:m.start(1)] + OMITIDA + texto[m.end(1):], [m.group(1)]
    elif len(lista) <= 3:
        so_palavra = responde_o_pedido and len(lista) == 1 and len(normal(texto)) >= 4 and normal(texto).isalpha() \
            and normal(texto) not in _RESPOSTA_COMUM | nomes
        if do_cliente and (suspeitas or so_palavra or any(_so_algarismos(p) for p in lista)):
            return OMITIDA, lista
    if not suspeitas:
        return texto, []
    novo = texto
    for p in suspeitas:
        novo = novo.replace(p, OMITIDA)
    return novo, suspeitas


def sem_senhas(falas: list[tuple[str, str]], nomes: set[str] = frozenset()) -> tuple[list[str], bool]:
    """A conversa sem as senhas (nem a IA vê) e se alguém mandou alguma. `falas`: (autor, texto); `nomes`: os do contrato."""
    saida, segredos = [], set()
    for i, (autor, texto) in enumerate(falas):
        novo, tirou = _sem_a_senha(texto, *_pedido_de_senha(falas, i), autor == "lead", set(nomes))
        saida.append(novo)
        segredos |= {p.strip(".,;:!?\"'()") for p in tirou if _parece_senha(p)}
        segredos |= {""} if tirou else set()
    for s in segredos - {""}:                                      # a mesma senha repetida em outra mensagem, de quem for
        saida = [re.sub(re.escape(s), OMITIDA, t, flags=re.IGNORECASE) for t in saida]
    return saida, bool(segredos)


# ---------------------------------------------------------------------------- material
@dataclass(frozen=True)
class Linha:
    autor: str                               # contrato | menor (dado do contrato que é do menor) | lead | atendente
    texto: str
    quando: datetime | None = None
    tipo: str = ""                           # foto, documento, áudio, vídeo
    corrigida: bool = False                  # o cliente corrigiu depois alguma coisa desta mensagem


@dataclass(frozen=True)
class Achado:
    linhas: tuple[Linha, ...]                # as mensagens onde o trecho está
    texto: str                               # o texto delas
    perto: Ditas                             # o que vale delas e das vizinhas, para conferir as palavras do valor
    firme: Ditas                             # idem, para número e palavra que muda o caso (ver Material._provas)
    anos: frozenset[int]                     # anos ditos de outro jeito: "ano passado", "em que mês de 2024?"

    @property
    def do_cliente(self) -> list[Linha]:
        return [l for l in self.linhas if l.autor == "lead"]


_SIM_CLARO = re.compile(r"^(?:sim+|s+|isso\w*|exat\w+|corret\w+|cert(?:o|a|inho|inha|issimo)|ta cert\w+|esta cert\w+|esta corret\w+|"
                        r"tudo (?:cert\w+|corret\w+|ok)|positivo|aham|ahan|uhum|ok|okay|confirm\w+|perfeito|com certeza|verdade|claro|logico|"
                        r"e (?:isso|sim|mesmo|verdade|claro)|eh|tambem|tb|tbm|foi sim|foi isso)\b|^e$")
_SIM_FRACO = re.compile(r"^(?:e|foi|era|ja|tenho|tem|tinha|tive|estava|tava|estou|to|fiquei|fico|fiz|sou|recebi|recebo|recebia|moro|mora|fui|"
                        r"trabalhava|trabalho|pago|pagava|possuo|consigo)\b")
_CORRIGE = re.compile(r"^(?:mas|nao|na verdade|alias|quer dizer|errei|desculpa|digo|ops|opa)\b")
NAO_RESPONDIDO = re.compile(r"^(?:nao|naum|n+|nunca|jamais|nem|nada|nenhum\w*|(?:ainda|infelizmente|tambem|acho que|que eu saiba) nao)\b")
_FIM_DE_FRASE = re.compile(r"(?<=[.!?…])\s+")
_EXEMPLO = re.compile(r"\b(?:exemplo|digamos|imagin\w*|supon\w*|(?:outr|noss)[oa]s? client\w*|client\w* noss[oa]s?)\b|"
                      r"\bquem (?:ganha\w*|recebia\w*|recebe|tinha|tem|contribu\w*)\b[^?]*\d")
_EXEMPLO_SEM_PERGUNTA = re.compile(r"\bquem (?:ganha\w*|recebe\w*|recebia\w*|tinha|contribu\w*)|\b(?:geralmente|normalmente|em media)\b")
_CONFERENCIA = re.compile(r"\b(?:confere\w*|conferir|confirm\w*|corret\w+|cert[oa]s?|certinh[oa]s?|isso mesmo|e isso)\b")
_DADO_DITO = re.compile(r"\b(?:nome|cpf|rg|endereco|cep|nascimento|telefone|e mail|estado civil|profissao|dados)\b")
# "É isso?" pergunta pela frase de antes: o resumo que o atendente fez do caso. "Ficou claro?" e "tudo certo?" não.
_E_ISSO = re.compile(r"^(?:e )?(?:isso(?: mesmo)?|foi isso(?: mesmo)?|confere|correto|certo|esta (?:certo|correto)|ta certo|confirma|"
                     r"pode confirmar|entendi (?:certo|direito))(?: \w+)?$")
_EXPLICA = re.compile(r"\b(?:honorari\w*|contrato|beneficio (?:e|paga|vale)|paga|r|por cento|por mes|prazo|demora\w*|escritorio|equipe|"
                      r"gratu\w*|direito)\b")
_PERGUNTA_ABERTA = re.compile(r"\b(?:qual|quais|quando|quant[oa]s?|quem|onde|como|em que|que (?:mes|ano|dia))\b")
_LADO = re.compile(r"\b(?:direit[oa]|esquerd[oa])\b")
# "não foi em 2019", "março não, abril", "esquerdo não, direito": o que o cliente disse que está errado.
_ERRADO = rf"({NOME_MES}|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|\d{{1,4}}|direit[oa]|esquerd[oa])"
_ANTES_DO_LADO = r"(?:o|a|os|as|no|na|do|da|lado|pe|mao|braco|joelho|perna|ombro|punho|tornozelo|olho|dedo|quadril|cotovelo)"
_ANTES_DO_ERRADO = rf"(?:(?:em|dia|de|mes|ano|bem|exatamente|mais|so|{_ANTES_DO_LADO}) )*"
_NEGOU = re.compile(rf"\bnao (?:foi|era|e|eh) {_ANTES_DO_ERRADO}{_ERRADO}(?![\d/])(?![^.!;]*\?)|"
                    rf"(?:^|[,.;!?]\s*|\bfoi ){_ANTES_DO_ERRADO}{_ERRADO} nao(?=\s*(?:[,.;!]|$))")
_TIPOS = {"imagem": "foto", "documento": "documento", "audio": "áudio", "video": "vídeo"}
_ROTULO = re.compile(r"\b(?:cliente|atendente)(?:\s*\([^)\n]{0,12}\))?\s*:", re.IGNORECASE)


def _contradiz(resposta: str, pergunta: str) -> bool:
    """"foi em abril" para quem perguntou março; "foi o esquerdo" para quem perguntou o direito."""
    r, p = Ditas(resposta), Ditas(pergunta)

    def outro(a: set[int], b: set[int]) -> bool:
        return bool(a and b and not a & b)
    anos = [{n for n in d.numeros if 1900 <= n <= 2100} for d in (r, p)]
    if outro(*anos) or outro(r.nomes_de_mes, p.nomes_de_mes):
        return True
    lados = [{c for c in ("direi", "esque") if c in d.comecos} for d in (r, p)]
    soltos = [d.numeros - a - d.nomes_de_mes for d, a in zip((r, p), anos)]
    return outro(*lados) or (not any(anos) and not (r.nomes_de_mes or p.nomes_de_mes) and outro(*soltos))


def confirma(resposta: str, pergunta: str = "", depois: str = "") -> bool:
    """O cliente confirmou a pergunta: "é", "foi sim", "tava". "foi não", "certo, mas foi o outro" e "foi em abril" (de quem
    perguntou março) não confirmam. `depois`: a mensagem seguinte dele, que pode corrigir."""
    if resposta.strip()[:1] in ("👍", "✅", "👌"):
        return True
    r = normal(resposta)
    claro = bool(_SIM_CLARO.match(r))
    if not claro and not (_SIM_FRACO.match(r) and (r[:2] != "e " or resposta.strip()[:1].lower() == "é")):
        return False
    lista = r.split()[:6]
    if set(lista[:5]) & {"nao", "naum", "n", "nunca", "mas", "porem", "nada", "nenhum", "nenhuma", "errado", "errada"} or " so que " in f" {' '.join(lista)} ":
        return False
    return not _CORRIGE.match(normal(depois)) and not (_contradiz(resposta, pergunta) if pergunta else False)


def _anos_relativos(texto: str, quando: datetime | None) -> set[int]:
    """"abril desse ano" e "ano passado", pelo dia da mensagem."""
    if quando is None:
        return set()
    t, anos = normal(texto), set()
    if re.search(r"\b[dn]?es[st]e ano\b|\bagora em\b", t):
        anos.add(quando.year)
    if re.search(r"\bano passado\b", t):
        anos.add(quando.year - 1)
    if re.search(r"\bano retrasado\b", t):
        anos.add(quando.year - 2)
    return anos


def _encurtar(texto: str, teto: int) -> str:
    return texto if len(texto) <= teto else f"{texto[:teto * 2 // 3]} [...] {texto[-(teto // 3):]}"


def _que_cabem(linhas: list[Linha]) -> list[Linha]:
    """Conversa longa demais: primeiro encurta documento e áudio enormes; depois ficam 2/3 do começo e 1/3 do fim."""
    for teto in (0, 8000, 3000):
        linhas = [replace(l, texto=_encurtar(l.texto, teto)) for l in linhas] if teto else linhas
        if sum(len(l.texto) for l in linhas) <= LETRAS_DA_CONVERSA:
            return linhas
    comeco, fim, soma = [], [], 0
    for l in linhas:
        if (soma := soma + len(l.texto)) > LETRAS_DA_CONVERSA * 2 // 3:
            break
        comeco.append(l)
    soma = 0
    for l in reversed(linhas[len(comeco):]):
        if (soma := soma + len(l.texto)) > LETRAS_DA_CONVERSA // 3:
            break
        fim.insert(0, l)
    return comeco + fim


def _errados(fala: str) -> set[str]:
    """O que esta fala do cliente diz que estava errado. "Falaram que não é direito meu" não fala do lado do corpo."""
    t, achados = sem_acento(fala), set()
    for m in _NEGOU.finditer(t):
        qual = 1 if m.group(1) else 2
        if m.group(qual)[:5] in ("direi", "esque") and qual == 1 and not _LADO.search(t[m.end():m.end() + 40]) \
                and not re.search(rf"\b{_ANTES_DO_LADO} $", t[:m.start(qual)]):
            continue
        achados.add(m.group(qual))
    return achados


class Material:
    """O contrato e a conversa, para a IA ler (texto) e para o sistema conferir de onde veio cada dado (achar)."""

    def __init__(self, contrato: Any, mensagens: list[dict[str, Any]] | None, *, whatsapp: Any = None,
                 assinado_em: datetime | None = None, fatos: dict[str, Any] | None = None) -> None:
        self.assinou, self.menor = pessoas_do_contrato(contrato)
        self.caso, self.rogo = caso_do_contrato(contrato)
        self.whatsapp = telefone(whatsapp) if whatsapp else ""
        self.assinado_em, self.fatos = assinado_em, fatos or {}    # fatos: o que o atendimento guardou (de quem é o benefício)
        self.senha_na_conversa = False
        ficou = [Linha("contrato", f"{NOMES_DOS_DADOS[k]}: {v}") for k, v in self.assinou.items() if k in NOMES_DOS_DADOS]
        menor = [Linha("menor", f"{NOMES_DOS_DADOS[k]} do menor: {v}") for k, v in self.menor.items()]
        if self.whatsapp:
            ficou.append(Linha("contrato", f"WhatsApp do atendimento: {self.whatsapp}"))
        conversa = self._conversa(mensagens)
        self.tem_conversa = any(l.autor == "lead" for l in conversa)
        self.texto = "\n".join([
            "DADOS DO CONTRATO ASSINADO (de quem assinou)", *[l.texto for l in ficou],
            *(["Titular do benefício, menor de idade (quem assinou é o responsável):", *[l.texto for l in menor]] if menor else []),
            *([f"Contrato assinado em: {dia_escrito(assinado_em)}"] if assinado_em else []), "",
            "CONVERSA DO ATENDIMENTO", *[self._escrita(l) for l in conversa]])
        self.linhas = [*ficou, *menor, *conversa]
        self._preparar()

    # ------------------------------------------------------------ montagem
    def _conversa(self, mensagens: list[dict[str, Any]] | None) -> list[Linha]:
        linhas: list[Linha] = []
        for m in mensagens or []:
            if not isinstance(m, dict) or not (texto := uma_linha(m.get("texto"))):
                continue
            quando = m.get("enviada_em")
            quando = quando.astimezone(FUSO) if isinstance(quando, datetime) and quando.tzinfo else quando
            linhas.append(Linha("lead" if m.get("autor") == "lead" else "atendente", texto,
                                quando if isinstance(quando, datetime) else None, _TIPOS.get(str(m.get("tipo") or ""), "")))
        nomes = set(normal(f"{self.assinou.get('nome')} {self.menor.get('nome')}").split())
        textos, self.senha_na_conversa = sem_senhas([(l.autor, l.texto) for l in linhas], nomes)
        return _que_cabem([replace(l, texto=t) for l, t in zip(linhas, textos)])

    @staticmethod
    def _escrita(l: Linha) -> str:
        quando = f"[{l.quando:%d/%m/%Y %H:%M}] " if l.quando else ""
        tipo = f" ({l.tipo})" if l.tipo and l.autor == "lead" else ""
        return f"{quando}{'Cliente' if l.autor == 'lead' else 'Atendente'}{tipo}: {l.texto}"

    def _provas(self) -> None:
        """O que de cada linha serve de prova. Do contrato e do cliente, tudo. Do atendente, só a pergunta que o cliente respondeu
        (`_dito`), e para número e palavra que muda o caso só a que ele confirmou (`_firme`): "foi o joelho direito?", "sim".
        O resumo do caso ("você caiu em 2019 e operou o pé. É isso?") e os dados para conferir ("Nome: ..., CPF: ... Confere?")
        valem inteiros se ele confirmou. Explicação, exemplo com valor e "direito ou esquerdo?" nunca provam nada."""
        self._dito = [l.texto for l in self.linhas]
        self._firme = list(self._dito)
        self._anos = [_anos_relativos(l.texto, l.quando) if l.autor == "lead" else set() for l in self.linhas]
        i, n = 0, len(self.linhas)
        while i < n:
            if self.linhas[i].autor != "atendente":
                i += 1
                continue
            fim = i
            while fim < n and self.linhas[fim].autor == "atendente":      # os balões seguidos são uma fala só
                fim += 1
            resposta = self.linhas[fim].texto if fim < n else ""
            depois = self.linhas[fim + 1].texto if fim + 1 < n and self.linhas[fim + 1].autor == "lead" else ""
            frases = [(k, f) for k in range(i, fim) for f in _FIM_DE_FRASE.split(self.linhas[k].texto)
                      if not _EXEMPLO.search(normal(f)) and ("?" in f or not _EXEMPLO_SEM_PERGUNTA.search(normal(f)))]
            dados = len(set(_DADO_DITO.findall(normal(" ".join(f for _, f in frases))))) >= 2
            conferiu = dados and confirma(resposta, "", depois) and any("?" in f and _CONFERENCIA.search(normal(f)) for _, f in frases)
            resumo = set()                                         # as frases de antes de um "é isso?" confirmado
            for j, (_, f) in enumerate(frases):
                if "?" in f and _E_ISSO.match(normal(f)) and confirma(resposta, "", depois):
                    a = j - 1
                    while a >= 0 and "?" not in frases[a][1]:
                        resumo |= set() if _EXPLICA.search(normal(frases[a][1])) or "%" in frases[a][1] else {a}
                        a -= 1
            for k in range(i, fim):
                dito, firme = [], []
                for j, (onde, f) in enumerate(frases):
                    if onde != k or not (conferiu or j in resumo or ("?" in f and resposta)):
                        continue
                    dito.append(f)
                    uma_so = " ou " not in f" {normal(f)} "
                    if conferiu or j in resumo or (uma_so and confirma(resposta, f, depois)):
                        firme.append(f)
                    elif len(_LADO.findall(normal(f))) == 2 and _LADO.search(normal(resposta)):
                        firme.append(_LADO.sub(" ", sem_acento(f)))     # "joelho direito ou esquerdo?" "esquerdo": o joelho está dito
                    elif uma_so and _PERGUNTA_ABERTA.search(normal(f)) and not NAO_RESPONDIDO.match(normal(resposta)):
                        ditos = {a for a in numeros(f) if 1900 <= a <= 2100}      # "em que mês de 2024?" "outubro"
                        self._anos[k] |= set() if {a for a in numeros(resposta) if 1900 <= a <= 2100} - ditos else ditos
                self._dito[k], self._firme[k] = " ".join(dito), " ".join(firme)
            i = fim

    def _sem_o_que_ele_corrigiu(self) -> None:
        """O que o cliente disse que estava errado deixa de ser prova, nesta mensagem e nas de pouco antes."""
        for k, l in enumerate(self.linhas):
            for errado in _errados(l.texto) if l.autor == "lead" else ():
                alvo = re.compile(rf"(?<![\w/]){re.escape(errado)}(?![\w/])")
                for j in range(max(0, k - (2 if re.fullmatch(r"\d{1,3}", errado) else 8)), k + 1):       # "dia 15 não": só logo antes
                    if self.linhas[j].autor not in ("lead", "atendente") or not alvo.search(sem_acento(self._dito[j])):
                        continue
                    self._dito[j], self._firme[j] = alvo.sub(" ", sem_acento(self._dito[j])), alvo.sub(" ", sem_acento(self._firme[j]))
                    self._anos[j] = self._anos[j] - {int(errado) if errado.isdigit() else 0}
                    if j < k:
                        self.linhas[j] = replace(self.linhas[j], corrigida=True)

    def _preparar(self) -> None:
        self._provas()
        self._sem_o_que_ele_corrigiu()
        self.tudo = Ditas("\n".join(self._firme))                  # tudo o que o cliente e o contrato dizem
        self._palavras: list[str] = []
        self._de: list[int] = []
        for i, l in enumerate(self.linhas):
            for p in normal(l.texto).split():
                self._palavras.append(p)
                self._de.append(i)
        self._corrido = " " + " ".join(self._palavras) + " "
        self._comeco, pos = [], 1
        self._onde: dict[str, list[int]] = {}
        for i, p in enumerate(self._palavras):
            self._comeco.append(pos)
            pos += len(p) + 1
            self._onde.setdefault(p, []).append(i)

    # ------------------------------------------------------------ prova
    def achar(self, trecho: Any, nomes: set[str] = frozenset()) -> Achado | None:
        """Onde o trecho está no material. Aceita pontuação, acento e pequenas trocas; None = não está lá. `nomes`: pessoas de quem o
        valor fala; as mensagens do cliente que falam delas também valem como prova."""
        t = re.sub(r"\[[^\[\]]{0,40}\d{1,2}:\d{2}[^\[\]]{0,40}\]", " ", str(trecho or "")[:LETRAS_DO_TRECHO])
        partes = [p for p in (normal(p).split() for p in re.split(r"\.{3,}|…|\n", _ROTULO.sub("\n", t))) if p]
        inteiro = [p for parte in partes for p in parte]
        if not partes:
            return None
        faixa = self._exata(inteiro)
        faixas = [faixa] if faixa else self._por_partes(partes) if len(partes) > 1 else []
        if not faixas:
            faixa = self._parecida(inteiro)
            if faixa is None:
                return None
            faixas = [faixa]
        indices = sorted({self._de[i] for a, b in faixas for i in range(a, b)})
        vizinhas = {j for i in indices for j in range(max(0, i - 2), min(len(self.linhas), i + 3))}
        if nomes:
            falam = [i for i, l in enumerate(self.linhas) if l.autor != "atendente" and nomes & set(normal(l.texto).split())]
            vizinhas |= {j for i in falam for j in (i, i + 1) if j < len(self.linhas) and self.linhas[j].autor != "atendente"}
            if set(normal(self.assinou.get("nome")).split()[:1]) & nomes:  # do contrato, tudo é de quem assinou
                vizinhas |= {i for i, l in enumerate(self.linhas) if l.autor == "contrato"}
        ordem = sorted(vizinhas)
        return Achado(tuple(self.linhas[i] for i in indices), "\n".join(self.linhas[i].texto for i in indices),
                      Ditas("\n".join(self._dito[i] for i in ordem)), Ditas("\n".join(self._firme[i] for i in ordem)),
                      frozenset(a for i in ordem for a in self._anos[i]))

    def _por_partes(self, partes: list[list[str]]) -> list[tuple[int, int]]:
        """Cada pedaço do trecho ("pergunta ... sim"): o maior primeiro, e os outros o mais perto dele, do lado certo."""
        ancora = max(range(len(partes)), key=lambda i: len(partes[i]))
        base = self._exata(partes[ancora]) or self._parecida(partes[ancora])
        if base is None:
            return []
        faixas = [base]
        for i, parte in enumerate(partes):
            if i != ancora:
                faixa = self._exata(parte, perto_de=base, depois=i > ancora) or self._parecida(parte)
                if faixa is None:
                    return []
                faixas.append(faixa)
        return faixas

    def _exata(self, lista: list[str], perto_de: tuple[int, int] | None = None, depois: bool = True) -> tuple[int, int] | None:
        """A faixa de palavras igual à do trecho. Repetida: a do cliente; com `perto_de`, a mais próxima ("sim" é a resposta daquela
        pergunta, não o primeiro "sim" da conversa)."""
        alvo, n = " " + " ".join(lista) + " ", len(lista)
        faixas, onde = [], self._corrido.find(alvo)
        while onde >= 0 and len(faixas) < 400:
            i = bisect.bisect_left(self._comeco, onde + 1)
            faixas.append((i, i + n))
            onde = self._corrido.find(alvo, onde + 1)

        def ordem(f: tuple[int, int]) -> tuple[bool, bool, int]:
            do_cliente = any(self.linhas[self._de[k]].autor != "atendente" for k in range(*f))
            if perto_de is None:
                return False, not do_cliente, f[0]
            certo = f[0] >= perto_de[1] if depois else f[1] <= perto_de[0]
            return not certo, not do_cliente, abs(f[0] - perto_de[0])
        return min(faixas, key=ordem) if faixas else None

    def _parecida(self, lista: list[str]) -> tuple[int, int] | None:
        """Quase igual: 80% das palavras do trecho, juntas."""
        n = len(lista)
        if n < 4:
            return None
        quero = Counter(lista)
        for rara in sorted(quero, key=lambda p: len(self._onde.get(p, ())) or 10**6)[:3]:
            for i in self._onde.get(rara, ())[:60]:
                achei = [k for k in range(max(0, i - n), min(len(self._palavras), i + n)) if self._palavras[k] in quero]
                if sum((Counter(self._palavras[k] for k in achei) & quero).values()) >= 0.8 * n:
                    return achei[0], achei[-1] + 1
        return None

    @staticmethod
    def vale_como_prova(achado: Achado | None, trecho: str) -> bool:
        """O contrato diz, o cliente disse, ou o atendente perguntou exatamente aquilo e o cliente confirmou."""
        if achado is None:
            return False
        if any(l.autor != "atendente" for l in achado.linhas):
            return True
        novas, ditas, _ = palavras_novas(trecho[:LETRAS_DO_TRECHO], achado.firme, achado.firme, achado.firme)
        return novas + ditas > 0 and novas <= ditas
