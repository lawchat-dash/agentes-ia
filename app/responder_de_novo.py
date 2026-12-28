"""A conversa que a IA lê quando uma mensagem já tratada do lead volta para ela ("Responder agora" das Conversas e
"Reexecutar" do painel de comandos; dono, 27/12).

A mensagem que volta é mais antiga que a resposta que a IA já escreveu. O motor lia isso como "o lead escreveu enquanto a IA
respondia" (pipeline._novas_antes_da_pergunta) e mandava responder em uma frase, sem perguntar nem avançar. Para rodar de novo:
  - a resposta que não chegou ao lead (envio que falhou) não entra na conversa: para ele, ela não existiu;
  - a que chegou, quando a equipe pediu outra, fica sem as perguntas: a mensagem do lead respondeu a pergunta anterior, não
    estas. O resto continua lá, e a IA não repete a explicação, o vídeo nem as boas-vindas.
A mensagem que o lead mandou mesmo enquanto a IA respondia segue como antes.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from typing import Any

log = logging.getLogger("agentesia.responder_de_novo")

_FRASE = re.compile(r"(?:[^.!?\n]|[.!?](?=\S))+[.!?]*")
_INFORMA = re.compile(r"https?://|R\$|\d\s*%")          # link, valor ou percentual: fica, mesmo dentro de uma pergunta


def sem_perguntas(texto: str) -> str:
    linhas = (" ".join(f.strip() for f in _FRASE.findall(linha) if "?" not in f or _INFORMA.search(f)) for linha in texto.splitlines())
    return "\n".join(linha for linha in linhas if any(c.isalpha() for c in linha))


async def conversa(repo: Any, id_lead: str, pendentes: list[Any], historico: list[Any]) -> tuple[list[Any], bool]:
    """(o que a IA lê, é outra resposta pedida pela equipe?). No segundo caso nenhuma mensagem "cruzou" com a IA."""
    envios = [m.enviada_em for m in pendentes if getattr(m, "enviada_em", None)]
    depois = {m.id for m in historico if envios and m.autor in ("ia", "automacao") and m.enviada_em and m.enviada_em > max(envios)}
    lida = [m for m in historico if not (m.id in depois and m.autor == "ia" and getattr(m, "situacao_envio", None) == "falhou")]
    perguntas = {m.id for m in lida if m.id in depois and "?" in (m.texto or "")}
    if not perguntas or not await _equipe_pediu(repo, id_lead, [m.id for m in pendentes]):
        return lida, False
    lida = [replace(m, texto=sem_perguntas(m.texto), texto_extraido=None) if m.id in perguntas else m for m in lida]
    return [m for m in lida if m.texto or m.id not in perguntas], True


async def _equipe_pediu(repo: Any, id_lead: str, ids: list[str]) -> bool:
    consulta = getattr(repo, "equipe_pediu_outra_resposta", None)
    if consulta is None:
        return False
    try:
        return bool(await consulta(id_lead, ids))
    except Exception:                                    # a conferência nunca segura o atendimento
        log.exception("falha ao conferir se a equipe pediu outra resposta no lead %s", id_lead)
        return False
