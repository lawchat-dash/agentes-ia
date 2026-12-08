"""O nome "LawChat" nunca sai em mensagem para o lead (regra do dono, 07/12: "nunca fale o nome Lawchat em nenhum
follow up e mensagem"). Vale para tudo o que vai ao lead pela Helena: resposta da IA, follow-up, automações e
parâmetros do modelo oficial. Nota interna da equipe não passa por aqui e pode citar a LawChat.

Caminho conhecido: o nome do contato no WhatsApp do número de teste é "Lawchat" ("Oi, Lawchat!"). Links ficam como
estão (o texto dentro de uma URL não é trocado).
"""

from __future__ import annotations

import re

_MARCA = re.compile(r"(?i)(?:\b(?:d[aoe]|na|no|pela|pelo|com a|com o)\s+)?\blaw[\s_-]*chat(?:\.com(?:\.br)?)?(?:\s+ia\b)?")
_URL = re.compile(r"https?://\S+")


def _limpar_trecho(texto: str) -> str:
    texto = _MARCA.sub("", texto)
    texto = re.sub(r"[ \t]{2,}", " ", texto)
    texto = re.sub(r"\s+([,.!?;:])", r"\1", texto)          # "Oi , !" -> "Oi,!"
    texto = re.sub(r",(?=[!?.])", "", texto)                 # "Oi,!" -> "Oi!"
    texto = re.sub(r"([!?.]),", r"\1", texto)
    return texto


_TRAVESSAO = re.compile(r"\s*[—–]\s*")


def _sem_travessao(texto: str) -> str:
    """Pedido do dono (08/12): o travessão ("Entendi — obrigada") nunca vai ao lead; vira vírgula (no começo da linha,
    sai)."""
    texto = re.sub(r"(?m)^\s*[—–]\s*", "", texto)
    texto = _TRAVESSAO.sub(", ", texto)
    return re.sub(r",\s*([,.!?;:])", r"\1", texto)


def sem_lawchat(texto: str | None) -> str | None:
    """O texto que vai ao lead: sem "LawChat" (qualquer grafia) e sem travessão, fora dos links."""
    if not texto or not (_MARCA.search(texto) or "—" in texto or "–" in texto):
        return texto
    partes, ultimo = [], 0
    for url in _URL.finditer(texto):
        partes.append(_sem_travessao(_limpar_trecho(texto[ultimo:url.start()])))
        partes.append(url.group(0))
        ultimo = url.end()
    partes.append(_sem_travessao(_limpar_trecho(texto[ultimo:])))
    return "".join(partes).strip()
