"""Conversa lida da Helena para o lead antigo, sem mensagem no nosso banco (Resumo de conversas e Law IA · Analista).

Dono, 16/12: o lead migrado do n8n não tem agentesia_mensagens (no Cleyton, 2.613 dos 4.139 leads da IA), e o resumo e
o analista diziam "sem mensagens". Sem nada guardado, a conversa vem dos atendimentos do contato na Helena, no mesmo
canal do atendimento aberto, classificada com ler_webhook. Só leitura: nada é gravado em agentesia_mensagens.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from app.canal.helena import ler_webhook

log = logging.getLogger("agentesia.conversa_helena")

AUTOR = {"lead": "lead", "humano": "humano", "api": "ia"}
SESSOES = 6                   # os atendimentos mais recentes do contato
GUARDA_S = 180                # a tela abre e logo pergunta/gera: uma leitura serve às duas
_LIDAS: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def mensagem(item: dict[str, Any], id_sessao: str) -> dict[str, Any] | None:
    """Um item de chat/v1/session/{id}/message no formato de agentesia_mensagens (autor, tipo, texto...)."""
    evento = ler_webhook({"eventType": "MESSAGE_RECEIVED" if item.get("direction") == "FROM_HUB" else "MESSAGE_SENT",
                          "content": {**item, "sessionId": id_sessao}})
    autor = AUTOR.get(evento.classe)
    if not autor or not (evento.texto or evento.texto_extraido):
        return None
    return {"autor": autor, "tipo": evento.tipo, "texto": evento.texto, "texto_extraido": evento.texto_extraido,
            "enviada_em": evento.enviada_em, "id": item.get("id")}


async def conversa_da_helena(helena: Any, token: str, *, id_contato: str, id_atendimento: str | None) -> list[dict[str, Any]]:
    """As mensagens do contato na Helena, em ordem: os atendimentos no mesmo canal do aberto (sem atendimento: todos)."""
    sessoes = await helena.sessoes_do_contato(token=token, id_contato=id_contato)
    canal = next((s.get("channelId") for s in sessoes if s.get("id") == id_atendimento), None)
    escolhidas = [s for s in sessoes if not canal or s.get("channelId") == canal]
    escolhidas.sort(key=lambda s: str(s.get("createdAt") or s.get("startedAt") or ""), reverse=True)
    ids = [s["id"] for s in escolhidas[:SESSOES]]
    if id_atendimento and id_atendimento not in ids:
        ids.insert(0, id_atendimento)
    vistas: set[Any] = set()
    mensagens: list[dict[str, Any]] = []
    for id_sessao in ids:
        for item in await helena.mensagens_da_sessao(token=token, id_sessao=id_sessao):
            if item.get("id") in vistas:
                continue
            vistas.add(item.get("id"))
            m = mensagem(item, id_sessao)
            if m:
                mensagens.append(m)
    minimo = datetime.min.replace(tzinfo=timezone.utc)
    mensagens.sort(key=lambda m: m["enviada_em"] or minimo)
    return mensagens


async def completar(leitor: Any, helena: Any, contexto: Any, *, id_contato: str, id_atendimento: str | None) -> None:
    """Sem mensagem guardada no banco, põe no contexto a conversa lida da Helena. Erro: fica como estava (sem mensagens)."""
    if contexto.mensagens or helena is None or not hasattr(helena, "sessoes_do_contato") or not id_contato:
        return
    chave = (id_contato, id_atendimento or "")
    guardada = _LIDAS.get(chave)
    if guardada and guardada[0] > time.monotonic():
        contexto.mensagens = list(guardada[1])
        return
    try:
        token = await leitor.token_helena(contexto.id_escritorio)
        if not token:
            return
        mensagens = await conversa_da_helena(helena, token, id_contato=id_contato, id_atendimento=id_atendimento)
    except Exception:  # noqa: BLE001
        log.exception("não leu a conversa da Helena (contato %s)", id_contato)
        return
    if len(_LIDAS) > 500:
        _LIDAS.clear()
    _LIDAS[chave] = (time.monotonic() + GUARDA_S, mensagens)
    contexto.mensagens = list(mensagens)
