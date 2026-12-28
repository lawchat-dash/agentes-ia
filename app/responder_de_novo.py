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

import re
from dataclasses import replace
from typing import Any

_FRASE = re.compile(r"(?:[^.!?\n]|[.!](?=\S))+[.!?]*")


def sem_perguntas(texto: str) -> str:
    linhas = (" ".join(f.strip() for f in _FRASE.findall(linha) if "?" not in f) for linha in texto.splitlines())
    return "\n".join(linha for linha in linhas if linha.strip())


async def conversa(repo: Any, id_lead: str, pendentes: list[Any], historico: list[Any]) -> list[Any]:
    envios = [m.enviada_em for m in pendentes if getattr(m, "enviada_em", None)]
    depois = [m for m in historico if envios and m.autor == "ia" and m.enviada_em and m.enviada_em > max(envios)]
    if not depois:
        return historico
    nao_chegou = {m.id for m in depois if getattr(m, "situacao_envio", None) == "falhou"}
    # Link com "?" não é pergunta: fica inteiro.
    perguntas = {m.id for m in depois if m.id not in nao_chegou and "?" in (m.texto or "") and "http" not in m.texto}
    pediu = getattr(repo, "equipe_pediu_outra_resposta", None)
    if perguntas and not (pediu and await pediu(id_lead)):
        perguntas = set()
    lida = []
    for m in historico:
        if m.id in perguntas:
            m = replace(m, texto=sem_perguntas(m.texto), texto_extraido=None)
        if m.id not in nao_chegou and not (m.id in perguntas and not m.texto):
            lida.append(m)
    return lida
