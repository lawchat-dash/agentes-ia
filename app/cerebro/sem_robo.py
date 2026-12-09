"""Fala de robô (pedido do dono, 09/12): sai antes do envio, nas respostas da IA e nos follow-ups.

- "Só pra eu não errar:", "Só pra confirmar," e parecidos: a pergunta fica, o enfeite sai.
- "Fico à disposição...", "Estou à disposição...", "Posso ajudar em algo mais?": a frase sai quando sobra outro texto.
- Markdown vazado: "**negrito**" vira o do WhatsApp ("*negrito*") e "### Título" perde o "###".
"""
from __future__ import annotations

import re
from typing import Any

TIRAR_ENFEITE_DE_CONFIRMACAO = False
_ENFEITE_DE_CONFIRMACAO = re.compile(
    r"(?:(?<=^)|(?<=[.!?]\s)|(?<=\n))\s*(?:(?:Oi|Ol[áa]|Agora|Perfeito|Certo|Tudo bem)(?:,?\s+[A-ZÀ-Ý][a-zà-ÿ]+)?[!,.]?\s+)?"
    r"(?:[Aa]gora,?\s+)?[Ss][óo] (?:pra|para) (?:eu )?(?:n[ãa]o errar|confirmar)(?: rapidinho| certinho)?\s*[:,]?\s*")
_FECHO_DE_TELEMARKETING = re.compile(
    r"[^.!?\n]*\b(?:fico|estou|seguimos|sigo) (?:a|à) (?:sua )?disposi[çc][ãa]o[^.!?\n]*[.!?]*"
    r"|[^.!?\n]*\bposso (?:te )?ajudar em (?:algo|mais alguma coisa)[^.!?\n]*[.!?]*", re.I)
_NEGRITO_MARKDOWN = re.compile(r"\*\*(.+?)\*\*")
_TITULO_MARKDOWN = re.compile(r"^#{1,4}\s+", re.M)


def limpar_texto(texto: str) -> str:
    novo = _NEGRITO_MARKDOWN.sub(r"*\1*", texto)
    novo = _TITULO_MARKDOWN.sub("", novo)

    def _sem_enfeite(achado: re.Match[str]) -> str:
        return ""

    # 09/12 (dono, revendo o placar): "Só pra confirmar..." às vezes é a confirmação certa: não sai mais da mensagem.
    if TIRAR_ENFEITE_DE_CONFIRMACAO:
        partes = []
        for linha in novo.split("\n"):
            limpa = _ENFEITE_DE_CONFIRMACAO.sub(_sem_enfeite, linha)
            if limpa != linha:
                limpa = re.sub(r"(^|[.!?]\s+)([a-zà-ÿ])", lambda m: m.group(1) + m.group(2).upper(), limpa.strip())
            partes.append(limpa)
        novo = "\n".join(partes)
    sem_fecho = _FECHO_DE_TELEMARKETING.sub("", novo)
    if sem_fecho.strip() and sem_fecho != novo:
        novo = re.sub(r"[ \t]{2,}", " ", sem_fecho).strip()
    return novo


def sem_fala_de_robo(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mensagens no formato do motor ({tipo, texto}). O balão que ficaria vazio (só o fecho) sai se houver outro texto."""
    com_texto = sum(1 for m in mensagens if m.get("tipo") == "texto" and str(m.get("texto") or "").strip())
    saida = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and texto:
            if com_texto > 1 and not _FECHO_DE_TELEMARKETING.sub("", texto).strip(" .!?\n"):
                com_texto -= 1
                continue
            novo = limpar_texto(texto)
            if novo != texto and novo.strip():
                m = {**m, "texto": novo}
        saida.append(m)
    return saida


def limpar_lista(textos: list[str]) -> list[str]:
    """Mesma limpeza para listas de texto (follow-up)."""
    return [str(m["texto"]) for m in sem_fala_de_robo([{"tipo": "texto", "texto": t} for t in textos])]
