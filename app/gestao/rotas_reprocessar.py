"""Botão "Responder agora" de uma conversa (POST /api/conversas/{id_lead}/reprocessar).

Para quando o lead ficou sem resposta (webhook perdido no meio, turno que quebrou, IA desligada na hora e religada): as
mensagens do lead depois da última fala da IA ou da equipe (até REPROCESSAR_JANELA_H, padrão 48 h) voltam a esperar
resposta e o lead é marcado para responder agora. Quem responde é o app "ia" (retomar_pendentes, em até ~30 s), pelo
caminho normal do turno: todas as conferências valem (IA desligada, agente pausado, horário, modo teste, saldo).

Pode: equipe LawChat e gestor do próprio escritório. A conversa precisa estar com a IA (estado ativo).
Mensagem que nunca chegou ao banco (webhook que a plataforma não entregou) não é buscada na plataforma: a API usada aqui
não lista as mensagens de um atendimento com segurança. Nesse caso a resposta diz que não há mensagem para responder.

O serviço (responder_agora) é o mesmo do painel de comandos da equipe LawChat (app/comandos): um caminho só.
"""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.gestao.rotas import GESTAO, Contexto, _repo

api = APIRouter(prefix="/api")

# O que já chegou ao lead pela casa: IA entregue, equipe ou outro sistema da casa pela API, como a IA antiga numa migração
# (12/12, a Maria Anesia recebeu de novo o pedido que o Weaver já tinha feito).
CASA_FALOU = """(s.autor in ('humano', 'automacao')
                                                   or (s.autor = 'ia' and coalesce(s.situacao_envio, 'enviada') <> 'falhou'))"""


class NaoResponde(Exception):
    """Por que a última mensagem do lead não volta para a IA (codigo para quem chama, texto para a tela)."""

    def __init__(self, codigo: str, texto: str) -> None:
        super().__init__(texto)
        self.codigo, self.texto = codigo, texto


def _janela_h() -> float:
    try:
        return max(1.0, float(os.environ.get("AGENTESIA_REPROCESSAR_JANELA_H", "48")))
    except ValueError:
        return 48.0


async def mensagens_para_responder(conexao: Any, id_lead: str, *, de_novo: bool = False,
                                   janela_h: float | None = None) -> list[Any]:
    """Ids das mensagens do lead que a IA responderia: as que vieram depois da última fala da casa (nada = já respondidas).
    de_novo: a última leva do lead mesmo que a IA já tenha respondido (as que vieram depois da fala anterior da casa).
    janela_h: idade máxima delas (padrão: _janela_h)."""
    ate = ("and s.enviada_em < (select max(u.enviada_em) from agentesia_mensagens u where u.id_lead = $1::uuid "
           "and u.autor = 'lead')") if de_novo else ""
    return [r["id"] for r in await conexao.fetch(
        f"""select m.id from agentesia_mensagens m
           where m.id_lead = $1::uuid and m.autor = 'lead' and m.enviada_em > now() - make_interval(secs => $2)
             and m.enviada_em > coalesce((select max(s.enviada_em) from agentesia_mensagens s
                                          where s.id_lead = $1::uuid and {CASA_FALOU} {ate}), '-infinity'::timestamptz)
           order by m.enviada_em""", id_lead, (janela_h or _janela_h()) * 3600)]


async def responder_agora(pool: Any, id_escritorio: str, id_lead: str, *, de_novo: bool = False,
                          janela_h: float | None = None, quem: str = "pelo painel") -> int:
    """As mensagens do lead que ficaram sem resposta voltam a esperar e a IA responde já (app "ia", em até ~30 s). Devolve
    quantas; NaoResponde diz por que não. Uma transação com o lead travado: dois pedidos juntos não passam os dois."""
    async with pool.acquire() as conexao, conexao.transaction():
        lead = await conexao.fetchrow(
            """select estado, coalesce(processando_ate > now(), false) as ocupado from agentesia_leads
               where id = $1::uuid and id_escritorio = $2::uuid for update""", id_lead, id_escritorio)
        if lead is None:
            raise NaoResponde("nao_encontrada", "Conversa não encontrada.")
        if lead["estado"] != "ativo":
            raise NaoResponde("ia_desligada", "A IA não está atendendo esta conversa (pausada ou encerrada). Devolva para "
                                              "a IA antes.")
        if lead["ocupado"]:
            raise NaoResponde("respondendo", "A IA está respondendo esta conversa agora. Espere um minuto e confira.")
        ids = await mensagens_para_responder(conexao, id_lead, de_novo=de_novo, janela_h=janela_h)
        if not ids:
            raise NaoResponde("sem_mensagem", "Não há mensagem do lead esperando resposta nesta conversa (a última fala é da "
                                              "IA ou da equipe). Se o lead escreveu e a mensagem não aparece aqui, ela não "
                                              "chegou ao sistema: fale com a equipe LawChat.")
        await conexao.execute("update agentesia_mensagens set id_turno = null where id = any($1::uuid[])", ids)
        await conexao.execute("update agentesia_leads set responder_apos = now() where id = $1::uuid", id_lead)
        await conexao.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, 'reprocessado_pelo_painel', 'info', 'lawchat', $3, jsonb_build_object('de_novo', $4::bool, 'ids', $5::text[]))""",
            id_escritorio, id_lead, f"Responder agora {quem}: {len(ids)} mensagem(ns) do lead voltaram para a IA.", de_novo,
            [str(i) for i in ids])
    return len(ids)


def acordar_a_ia(estado: Any, id_lead: str) -> None:
    """Mesmo processo da IA (papel "tudo"): agenda já. Nos apps separados quem pega é a varredura do app "ia"."""
    atendimento = getattr(estado, "atendimento", None)
    if atendimento is not None:
        atendimento._agendar(id_lead, 0)


@api.post("/conversas/{id_lead}/reprocessar")
async def reprocessar_conversa(id_lead: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", id_lead):
        raise HTTPException(404, "Conversa não encontrada.")
    repo = _repo(pedido)
    try:
        quantas = await responder_agora(repo.pool, ctx.escritorio(), id_lead)
    except NaoResponde as nao:
        raise HTTPException(404 if nao.codigo == "nao_encontrada" else 409, nao.texto) from nao
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_leads",
                                   id_registro=id_lead, acao="reprocessar", resumo="IA do lead: responder agora")
    acordar_a_ia(pedido.app.state, id_lead)
    return {"ok": True, "mensagens": quantas}
