"""Texto da mensagem pronto para a página do PDF.

Lê a formatação do WhatsApp (*negrito*, _itálico_, ~riscado~, `código`, ```bloco```, listas e citação), deixa o link
clicável, põe o emoji na fonte certa e abre lugar para quebrar palavra comprida, que senão vaza da página.

O que a pessoa escreveu nunca vira marcação do Typst: sai daqui como dado, uma lista de linhas, e o molde só escreve.
  linha  = {"r": [trechos], "k": "" | "li" | "q", "m": marcador da lista}
  trecho = {"t": texto, "b"|"i"|"s"|"m"|"e": 1 (negrito, itálico, riscado, código, emoji), "l": endereço do link}
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from typing import Any

# Sinais que não se veem e atrapalham: controles, inversores de direção (escondem ou trocam a ordem do que está
# escrito), marca de ordem de bytes, hífen opcional, espaço de largura zero (o PDF põe os dele), marcador de objeto e
# área de uso privado. O U+200D (emoji composto) e o U+FE0F (versão colorida) ficam.
_INVISIVEIS = re.compile(
    "[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\u00ad\u061c\u180e\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f"
    "\ufe00-\ufe0e\ufeff\ufffc\ufff9-\ufffb\ue000-\uf8ff\U000f0000-\U0010ffff\ud800-\udfff]")
_QUEBRAS = re.compile("\r\n|[\r\x0b\x0c\x85\u2028\u2029]")
_ESPACOS = re.compile("[\t\u00a0\u2000-\u200a\u202f\u205f\u3000]")
LINHAS_VAZIAS = 2                        # em sequência: quem manda 300 linhas em branco não ganha páginas em branco


# Letra enfeitada (𝓜𝓪𝓻𝓲𝓪, Ｍａｒｉａ, 🅼🅰🆁🅸🅰, ᗰᗩᖇIᗩ), comum em nome de WhatsApp: vira letra normal, que dá para ler e buscar.
_ENFEITADAS = re.compile("[\U0001d400-\U0001d7ff\uff01-\uff5e\U0001f130-\U0001f149]+")
_NO_QUADRADO = re.compile("[\U0001f150-\U0001f169]+|[\U0001f170-\U0001f189]{2,}")
_PARECIDAS = str.maketrans("ᗩᗷᑕᗪᗴᖴᘜᕼᒍᛕᒪᗰᑎᑭᑫᖇᔕᑌᐯᗯ᙭ᘔ➀➁➂➃➄➅➆➇➈➉➊➋➌➍➎➏➐➑➒➓",
                           "ABCDEFGHJKLMNPQRSUVWXZ①②③④⑤⑥⑦⑧⑨⑩❶❷❸❹❺❻❼❽❾❿")


def _letras_comuns(texto: str) -> str:
    texto = _ENFEITADAS.sub(lambda a: unicodedata.normalize("NFKC", a.group(0)), texto.translate(_PARECIDAS))
    return _NO_QUADRADO.sub(lambda a: "".join(
        chr(65 + ord(c) - (0x1f150 if ord(c) < 0x1f170 else 0x1f170)) for c in a.group(0)), texto)


def limpar(valor: Any) -> str:
    """O texto como a pessoa vê, sem o que não aparece e sem linhas em branco demais."""
    texto = _QUEBRAS.sub("\n", str(valor if valor is not None else ""))
    texto = _letras_comuns(_ESPACOS.sub(" ", _INVISIVEIS.sub("", texto)))
    # Linha por linha: com expressão regular, milhares de espaços seguidos prendiam o processador por segundos.
    texto = "\n".join(linha.rstrip(" ") for linha in texto.split("\n"))
    texto = re.sub(r"\n{%d,}" % (LINHAS_VAZIAS + 2), "\n" * (LINHAS_VAZIAS + 1), texto)
    return texto.strip()


# ------------------------------------------------------------------------------------------------------- emojis
# Os que a letra do PDF também tem, em preto: sem marcar, o ❤ e o ⚠ saíam sem cor.
_DE_DOIS_JEITOS = "\u203c\u2049\u2600\u2665\u26a0\u2764\u2b06\u25b6\u25c0\u21a9\u21aa\u24c2\u23cf"
# Os antigos que já nascem coloridos, sem o U+FE0F: ✅ ❌ ⭐ ⏰ ⚡ ❗ ✨...
_COLORIDOS = ("\u231a\u231b\u23e9-\u23ec\u23f0\u23f3\u25fd\u25fe\u2614\u2615\u2648-\u2653\u267f\u2693\u26a1\u26aa\u26ab"
              "\u26bd\u26be\u26c4\u26c5\u26ce\u26d4\u26ea\u26f2\u26f3\u26f5\u26fa\u26fd\u2705\u2728\u274c\u274e"
              "\u2753-\u2755\u2757\u2795-\u2797\u27b0\u27bf\u2b1b\u2b1c\u2b50\u2b55")
_COR_DA_PELE = "\U0001f3fb-\U0001f3ff"
_SINAL = "[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2190-\u21ff\u2300-\u23ff\u24c2\u25a0-\u25ff\u2600-\u27bf\u2900-\u297f" \
         "\u2b00-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff]"
_UM = f"{_SINAL}(?:\ufe0f|[{_COR_DA_PELE}])?"
EMOJI = re.compile(
    f"[\U0001f1e6-\U0001f1ff]{{2}}"                                           # bandeira
    "|[0-9#*]\ufe0f?\u20e3"                                                  # tecla: 1️⃣
    f"|{_SINAL}(?:\ufe0f|[{_COR_DA_PELE}])?(?:\u200d{_UM})+(?:[\U000e0020-\U000e007f]+)?"   # composto: 👩‍⚕️, 👨‍👩‍👧
    f"|\U0001f3f4[\U000e0020-\U000e007f]+"                                    # bandeira de região
    f"|{_SINAL}\ufe0f"                                                       # ⚠️
    f"|[\U0001f000-\U0001faff][{_COR_DA_PELE}]?"                              # 😊, 👍🏽
    f"|[\u261d\u26f9\u270a-\u270d][{_COR_DA_PELE}]"
    f"|[{_DE_DOIS_JEITOS}{_COLORIDOS}]")
SO_EMOJI = 3                             # mensagem só com até 3 emojis sai maior, como no WhatsApp

# O que as fontes do PDF não desenham: lista tirada delas (a Inter, a Noto Color Emoji e as que vêm no Typst). São quase
# todos os alfabetos da Ásia e da África, enfeites e emojis lançados depois da fonte. Sem isto sai uma caixinha com
# defeito no lugar de cada letra. O teste `test_tudo_que_sai_tem_desenho` acusa se as fontes mudarem.
_SEM_DESENHO = (
    "\u0500-\u050f\u0514-\u0519\u051e-\u052e\u0530-\u0590\u05f6-\u0605\u060d-\u0614\u0616-\u061a\u061c-\u061e"
    "\u0620\u063b-\u063f\u0656-\u0659\u065b-\u065f\u066e-\u0673\u0675-\u0678\u067c-\u067d\u0681-\u0682\u0685"
    "\u0688-\u0690\u0692-\u0697\u0699-\u06a3\u06a5-\u06a8\u06aa-\u06ae\u06b0-\u06bd\u06bf-\u06cb\u06cd-\u06ef"
    "\u06fa-\u08ff\u0980-\u0e3e\u0e40-\u1cff\u2187-\u2188\u218a-\u218f\u2400-\u245f\u2630-\u2637\u268c-\u268f"
    "\u269d-\u269f\u26a8-\u26a9\u26b3-\u26bc\u26bf-\u26c3\u26c6-\u26c7\u26c9-\u26cd\u26d0\u26d2\u26d5-\u26e8"
    "\u26eb-\u26ef\u26f6\u26fb-\u26fc\u26fe-\u2700\u275f-\u2760\u2789-\u2793\u2c00-\u2c5f\u2c80-\u2e01"
    "\u2e06-\u2e07\u2e0b-\u2e16\u2e19-\u2e1e\u2e20-\u2e21\u2e26-\u2e2d\u2e2f-\u302f\u3031-\u303c\u303e-\u3296"
    "\u3298\u329a-\ufaff\ufb50-\ufb51\ufb82-\ufb89\ufb96-\ufb9d\ufba0-\ufba9\ufbae-\ufbe7\ufbea-\ufbfb"
    "\ufc00-\ufdff\ufe10-\ufe1f\ufe30-\ufe65\ufe67-\ufe6f\uff00-\ufff8\ufffe-\U0001d3ff\U0001d800-\U0001f003"
    "\U0001f005-\U0001f0ce\U0001f0d0-\U0001f12e\U0001f14a-\U0001f169\U0001f16c-\U0001f16f\U0001f172-\U0001f17d"
    "\U0001f180-\U0001f18d\U0001f18f-\U0001f190\U0001f19b-\U0001f1e5\U0001f200\U0001f203-\U0001f219"
    "\U0001f21b-\U0001f22e\U0001f230-\U0001f231\U0001f23b-\U0001f24f\U0001f252-\U0001f2ff\U0001f322-\U0001f323"
    "\U0001f394-\U0001f395\U0001f398\U0001f39c-\U0001f39d\U0001f3f1-\U0001f3f2\U0001f3f6\U0001f4fe"
    "\U0001f53e-\U0001f548\U0001f54f\U0001f568-\U0001f56e\U0001f571-\U0001f572\U0001f57b-\U0001f586"
    "\U0001f588-\U0001f589\U0001f58e-\U0001f58f\U0001f591-\U0001f594\U0001f597-\U0001f5a3\U0001f5a6-\U0001f5a7"
    "\U0001f5a9-\U0001f5b0\U0001f5b3-\U0001f5bb\U0001f5bd-\U0001f5c1\U0001f5c5-\U0001f5d0\U0001f5d4-\U0001f5db"
    "\U0001f5df-\U0001f5e0\U0001f5e2\U0001f5e4-\U0001f5e7\U0001f5e9-\U0001f5ee\U0001f5f0-\U0001f5f2"
    "\U0001f5f4-\U0001f5f9\U0001f650-\U0001f67f\U0001f6c6-\U0001f6ca\U0001f6d3-\U0001f6d4\U0001f6da-\U0001f6db"
    "\U0001f6e6-\U0001f6e8\U0001f6ea\U0001f6ed-\U0001f6ef\U0001f6f1-\U0001f6f2\U0001f6fd-\U0001f77f"
    "\U0001f7d9-\U0001f7df\U0001f7ec-\U0001f7ef\U0001f7f1-\U0001f7fe\U0001f80c-\U0001f80f\U0001f848-\U0001f84f"
    "\U0001f85a-\U0001f85f\U0001f888-\U0001f88f\U0001f8ae-\U0001f8af\U0001f8bc-\U0001f90b\U0001f93b\U0001f946"
    "\U0001fa00-\U0001fa6f\U0001fa7d-\U0001fa7f\U0001fac7-\U0001facb\U0001fade\U0001faec-\U0001faee"
    "\U0001fafb-\U000dffff")
_SEM_LETRA = re.compile(rf"""[{_SEM_DESENHO}](?:[\s\d.,;:!?'"()-]*[{_SEM_DESENHO}])*""")
_SEM_ITALICO = re.compile("[\u064b-\u0655\u2607\u2608\u2715\u2727\u2729]")      # só têm desenho em pé
OUTRO_ALFABETO = "[texto em outro alfabeto]"


def _indicar(achado: re.Match[str]) -> str:
    """Palavra em outro alfabeto ganha a indicação; enfeite solto vira um quadradinho."""
    return OUTRO_ALFABETO if sum(map(str.isalpha, achado.group(0))) >= 2 else "□"


def so_emojis(texto: str) -> bool:
    """A mensagem é só emoji (até SO_EMOJI)?"""
    achados = EMOJI.findall(texto)
    return 0 < len(achados) <= SO_EMOJI and not EMOJI.sub("", texto).replace("\ufe0f", "").strip()


# ----------------------------------------------------------------------------------------------- palavra comprida
_COMPRIDA = re.compile(r"[^\s\u200b]{32,}")
_COLADO = re.compile(f"[\u200d\ufe0f\u20e3{_COR_DA_PELE}\U000e0020-\U000e007f]")
_SEPARA = frozenset("/?&=.-_,;:|+%#@\\")   # depois destes a quebra fica natural num endereço
_PEDACO = 5, 24                          # o menor pedaço que sobra numa quebra natural e o maior sem quebra nenhuma


def _com_quebras(texto: str) -> str:
    """Palavra comprida (link, código, "kkkkkk...") ganha pontos invisíveis onde o PDF pode mudar de linha."""

    def abrir(achado: re.Match[str]) -> str:
        palavra, partes, inicio = achado.group(0), [], 0
        for i in range(1, len(palavra)):
            antes, aqui, tamanho = palavra[i - 1], palavra[i], i - inicio
            natural = tamanho >= _PEDACO[0] and antes in _SEPARA and aqui not in _SEPARA
            if not natural and tamanho < _PEDACO[1]:
                continue
            if unicodedata.combining(aqui) or _COLADO.match(aqui) or antes == "\u200d":
                continue                               # não separa letra do acento dela nem emoji composto
            partes.append(palavra[inicio:i])
            inicio = i
        partes.append(palavra[inicio:])
        return "\u200b".join(partes)

    return _COMPRIDA.sub(abrir, texto)


# -------------------------------------------------------------------------------------------------------- links
_LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"“”]+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{2,63}){1,4}")


def _fim_do_link(endereco: str) -> int:
    """Onde o link termina: a pontuação da frase e o sinal de formatação do fim ficam de fora."""
    fim = len(endereco)
    while fim and endereco[fim - 1] in ".,;:!?'’*_~`)]}…":
        if endereco[fim - 1] in ")]}":
            abre = {")": "(", "]": "[", "}": "{"}[endereco[fim - 1]]
            if endereco.count(abre, 0, fim) >= endereco.count(endereco[fim - 1], 0, fim):
                break                                                         # .../Lei_(Brasil): o parêntese é do link
        fim -= 1
    return fim


def _links(linha: str) -> list[tuple[int, int, str]]:
    """(início, fim, endereço) de cada link da linha, sem encavalar."""
    achados = []
    for a in _LINK.finditer(linha):
        fim = _fim_do_link(a.group(0))
        endereco = a.group(0)[:fim]
        if len(endereco.split("://", 1)[-1]) < 4 or "." not in endereco:
            continue
        achados.append((a.start(), a.start() + fim, endereco if "://" in endereco else "https://" + endereco))
    ocupado = [(i, f) for i, f, _ in achados]
    for a in _EMAIL.finditer(linha):
        if not any(i < a.end() and a.start() < f for i, f in ocupado):
            achados.append((a.start(), a.end(), "mailto:" + a.group(0)))
    return sorted(achados)


# --------------------------------------------------------------------------------------------------- formatação
_MARCAS = {"*": "b", "_": "i", "~": "s", "`": "m"}


class _Linha:
    """Uma linha com os lugares onde cada sinal pode fechar já achados: linha enorme cheia de * não fica lenta."""

    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.links = _links(texto)
        self._inicios = [i for i, _, _ in self.links]
        self.fecha: dict[str, list[int]] = {}
        for i, c in enumerate(texto):
            if c in _MARCAS and i and not texto[i - 1].isspace() and self._solto(i + 1) and not self._no_link(i):
                self.fecha.setdefault(c, []).append(i)

    def _solto(self, i: int) -> bool:
        """O caractere é o começo ou o fim da linha, espaço ou pontuação (não letra nem número)?"""
        return not (0 <= i < len(self.texto)) or not self.texto[i].isalnum()

    def _no_link(self, i: int) -> bool:
        n = bisect_left(self._inicios, i + 1) - 1
        return n >= 0 and i < self.links[n][1]

    def abre(self, i: int, fim: int) -> bool:
        return (i + 2 < fim and self._solto(i - 1) and not self.texto[i + 1].isspace()
                and self.texto[i + 1] != self.texto[i] and not self._no_link(i))

    def fechamento(self, i: int, fim: int) -> int | None:
        lista = self.fecha.get(self.texto[i]) or []
        n = bisect_left(lista, i + 2)
        return lista[n] if n < len(lista) and lista[n] < fim else None

    def trechos(self, inicio: int = 0, fim: int | None = None, estilo: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        fim = len(self.texto) if fim is None else fim
        saida: list[dict[str, Any]] = []
        i = solto = inicio
        while i < fim:
            c = self.texto[i]
            if c in _MARCAS and _MARCAS[c] not in estilo and "m" not in estilo and self.abre(i, fim):
                j = self.fechamento(i, fim)
                if j is not None:
                    saida += self._sem_marca(solto, i, estilo)
                    saida += self.trechos(i + 1, j, (*estilo, _MARCAS[c]))
                    i = solto = j + 1
                    continue
            i += 1
        return saida + self._sem_marca(solto, fim, estilo)

    def _sem_marca(self, inicio: int, fim: int, estilo: tuple[str, ...]) -> list[dict[str, Any]]:
        saida: list[dict[str, Any]] = []
        i = inicio
        for a, b, endereco in self.links:
            if b <= inicio or a >= fim:
                continue
            a, b = max(a, inicio), min(b, fim)
            saida += _emojis(self.texto[i:a], estilo)
            saida += _emojis(self.texto[a:b], estilo, endereco)
            i = b
        return saida + _emojis(self.texto[i:fim], estilo)


def _emojis(texto: str, estilo: tuple[str, ...], endereco: str | None = None) -> list[dict[str, Any]]:
    """Separa o emoji do resto do trecho (cada um vai com a sua fonte)."""
    saida: list[dict[str, Any]] = []

    def por(parte: str, emoji: bool) -> None:
        if not parte:
            return
        emoji = emoji and not _SEM_LETRA.match(parte)              # emoji mais novo que a fonte vira quadradinho
        escrito = parte if emoji else _com_quebras(_SEM_LETRA.sub(_indicar, parte.replace("\ufe0f", "")))
        if not escrito:
            return
        trecho: dict[str, Any] = {"t": escrito}
        trecho.update({e: 1 for e in estilo if not (emoji and e == "m") and not (e == "i" and _SEM_ITALICO.search(escrito))})
        if emoji:
            trecho["e"] = 1
        if endereco:
            trecho["l"] = endereco
        saida.append(trecho)

    i = 0
    for achado in EMOJI.finditer(texto):
        por(texto[i:achado.start()], False)
        if saida and saida[-1].get("e") and i == achado.start():
            saida[-1]["t"] += achado.group(0)
        else:
            por(achado.group(0), True)
        i = achado.end()
    por(texto[i:], False)
    return saida


_ITEM = re.compile(r"^\s*([-*•·])\s+(?=\S)")
_NUMERADO = re.compile(r"^\s*(\d{1,3}[.)])\s+(?=\S)")
_CITACAO = re.compile(r"^>\s?(?=\S)")
_BLOCO = re.compile(r"```(.+?)```", re.S)


def _linha(texto: str) -> dict[str, Any]:
    if achado := _CITACAO.match(texto):
        return {"r": _Linha(texto[achado.end():]).trechos(), "k": "q"}
    if achado := _ITEM.match(texto):
        return {"r": _Linha(texto[achado.end():]).trechos(), "k": "li", "m": "•"}
    if achado := _NUMERADO.match(texto):
        return {"r": _Linha(texto[achado.end():]).trechos(), "k": "li", "m": achado.group(1)}
    return {"r": _Linha(texto).trechos(), "k": ""}


def linhas(texto: Any) -> list[dict[str, Any]]:
    """O texto inteiro em linhas prontas para o molde. Texto vazio devolve []."""
    limpo = limpar(texto)
    if not limpo:
        return []
    saida: list[dict[str, Any]] = []
    i = 0
    for bloco in _BLOCO.finditer(limpo):
        if antes := limpo[i:bloco.start()].strip("\n"):
            saida += [_linha(l) for l in antes.split("\n")]
        saida += [{"r": _emojis(l, ("m",)), "k": ""} for l in bloco.group(1).strip("\n").split("\n")]
        i = bloco.end()
    if resto := limpo[i:].strip("\n"):
        saida += [_linha(l) for l in resto.split("\n")]
    return saida


def simples(texto: Any, limite: int = 0) -> str:
    """Uma linha só, sem os sinais de formatação (citação, título). `limite`: corta com reticências."""
    pedacos = []
    for linha in linhas(texto):
        if escrito := "".join(t["t"] for t in linha["r"]).replace("\u200b", "").strip():
            pedacos.append(escrito)
    unido = " ".join(" ".join(pedacos).split())
    if limite and len(unido) > limite:
        corte = unido[:limite].rstrip()
        # Não corta um emoji composto nem a letra do acento.
        while corte and (_COLADO.match(unido[len(corte):len(corte) + 1] or " ") or corte[-1] == "\u200d"
                         or unicodedata.combining(unido[len(corte):len(corte) + 1] or " ")):
            corte = corte[:-1]
        unido = corte.rstrip() + "…"
    return unido


def nome(valor: Any, limite: int = 80) -> str:
    """Nome de pessoa ou de escritório: uma linha só, sem o enfeite que o PDF não desenha (꧁༺ Maria ༻꧂ vira Maria)."""
    return simples(_SEM_LETRA.sub(" ", limpar(str(valor if valor is not None else "")[:600])), limite)


def trechos_simples(texto: Any, limite: int = 0) -> list[dict[str, Any]]:
    """Uma linha para o molde (nome, título, citação): sem formatação nem link, com o emoji na fonte dele."""
    return _emojis(simples(texto, limite), ())
