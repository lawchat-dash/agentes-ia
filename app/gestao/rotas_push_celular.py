"""Notificações do painel no celular (Mais > Notificações). O envio fica em app/push_celular.py.

  GET  /api/notificacoes-celular               o que dá para ligar, a chave pública e as escolhas da pessoa
  POST /api/notificacoes-celular/ligar         guarda este aparelho para quem está logado
  POST /api/notificacoes-celular/conferir      este aparelho ainda é desta pessoa? (o de outra é apagado)
  POST /api/notificacoes-celular/desligar      apaga este aparelho (também ao sair do painel)
  PUT  /api/notificacoes-celular/preferencias  o que recebe e, para a equipe LawChat, de quais contas
  POST /api/notificacoes-celular/testar        manda uma de teste para este aparelho (sem endereço: para todos os da pessoa)
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import push_celular
from app.gestao.rotas import TODOS, Contexto, _repo

api = APIRouter(prefix="/api/notificacoes-celular")
APARELHOS_MAX = 10


class Aparelho(BaseModel):
    endereco: str = Field(min_length=10, max_length=1000)


class Teste(BaseModel):
    endereco: str | None = Field(default=None, min_length=10, max_length=1000)


class NovoAparelho(Aparelho):
    chave: str = Field(min_length=20, max_length=200)
    segredo: str = Field(min_length=10, max_length=100)
    aparelho: str | None = Field(default=None, max_length=40)


class Preferencias(BaseModel):
    grupos: list[str]
    contas: list[str] | None = None


def _mesma_origem(pedido: Request) -> None:
    """O cookie do painel vai junto num pedido feito por outro site: só aceita o que saiu do próprio painel."""
    origem = pedido.headers.get("origin")
    if origem and urlparse(origem).netloc != pedido.headers.get("host", pedido.url.netloc):
        raise HTTPException(403, "Origem do pedido não confere.")


def _pode(ctx: Contexto) -> bool:
    # Entrada de suporte (equipe LawChat no lugar do cliente): o aviso é da pessoa, não de quem está olhando por ela.
    return push_celular.chave() is not None and not ctx.usuario.get("suporte") and push_celular.liberado(ctx.usuario["papel"])


async def _guarda(pedido: Request, ctx: Contexto = Depends(TODOS)) -> Contexto:
    _mesma_origem(pedido)
    if not _pode(ctx):
        raise HTTPException(403, "As notificações no celular ainda não estão liberadas para este usuário.")
    return ctx


@api.get("")
async def ler(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    if not _pode(ctx):
        return {"disponivel": False}
    pool = _repo(pedido).pool
    try:
        pref = await pool.fetchrow(
            "select grupos, contas::text[] as contas from agentesia_push_preferencias where id_usuario = $1::uuid", ctx.id_usuario)
    except asyncpg.UndefinedTableError:                  # migração 041 ainda não aplicada
        return {"disponivel": False}
    saida: dict[str, Any] = {"disponivel": True, "chave": push_celular.chave().publica, "grupos": push_celular.GRUPOS,  # type: ignore[union-attr]
                             "escolhidos": list(pref["grupos"] if pref else push_celular.padrao(bool(ctx.lawchat))), "contas": None, "opcoes_contas": None}
    if ctx.lawchat:
        saida["contas"] = pref["contas"] if pref else None
        saida["opcoes_contas"] = [{"id": str(r["id"]), "nome": r["nome"]} for r in await pool.fetch(
            "select id, nome from agentesia_escritorios where situacao is distinct from 'encerrado' order by lower(nome)")]
    return saida


@api.post("/ligar")
async def ligar(pedido: Request, dados: NovoAparelho, ctx: Contexto = Depends(_guarda)) -> dict[str, Any]:
    if not push_celular.endereco_valido(dados.endereco) or not push_celular.chaves_validas(dados.chave, dados.segredo):
        raise HTTPException(422, "O navegador deste celular não devolveu um endereço de notificação válido.")
    pool = _repo(pedido).pool
    # O aparelho é de quem está logado agora: se era de outra pessoa, passa a ser desta.
    await pool.execute(
        """insert into agentesia_push_inscricoes (id_usuario, endereco, chave, segredo, aparelho) values ($1::uuid, $2, $3, $4, $5)
           on conflict (endereco) do update set id_usuario = excluded.id_usuario, chave = excluded.chave, segredo = excluded.segredo,
             aparelho = excluded.aparelho, falhas = 0,
             criado_em = case when agentesia_push_inscricoes.id_usuario = excluded.id_usuario
                              then agentesia_push_inscricoes.criado_em else now() end""",
        ctx.id_usuario, dados.endereco, dados.chave, dados.segredo, dados.aparelho)
    await pool.execute(
        """delete from agentesia_push_inscricoes where id_usuario = $1::uuid and id not in (
             select id from agentesia_push_inscricoes where id_usuario = $1::uuid order by criado_em desc limit $2)""",
        ctx.id_usuario, APARELHOS_MAX)
    return {"ok": True}


@api.post("/conferir")
async def conferir(pedido: Request, dados: Aparelho, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    _mesma_origem(pedido)
    pool = _repo(pedido).pool
    try:
        dona = await pool.fetchval("select id_usuario::text from agentesia_push_inscricoes where endereco = $1", dados.endereco)
        if dona and (dona != str(ctx.id_usuario) or not _pode(ctx)):
            await pool.execute("delete from agentesia_push_inscricoes where endereco = $1", dados.endereco)
            dona = None
    except asyncpg.UndefinedTableError:
        dona = None
    return {"ligado": bool(dona)}


@api.post("/desligar")
async def desligar(pedido: Request, dados: Aparelho, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    _mesma_origem(pedido)
    try:
        await _repo(pedido).pool.execute(
            "delete from agentesia_push_inscricoes where endereco = $1 and id_usuario = $2::uuid", dados.endereco, ctx.id_usuario)
    except asyncpg.UndefinedTableError:
        pass
    return {"ok": True}


@api.put("/preferencias")
async def preferencias(pedido: Request, dados: Preferencias, ctx: Contexto = Depends(_guarda)) -> dict[str, Any]:
    grupos = [g for g in push_celular.CODIGOS if g in dados.grupos]
    pool = _repo(pedido).pool
    contas = None
    if ctx.lawchat and dados.contas is not None:
        existentes = {str(r["id"]) for r in await pool.fetch("select id from agentesia_escritorios")}
        contas = [c for c in dict.fromkeys(dados.contas) if c in existentes]
    await pool.execute(
        """insert into agentesia_push_preferencias (id_usuario, grupos, contas) values ($1::uuid, $2, $3::uuid[])
           on conflict (id_usuario) do update set grupos = excluded.grupos, contas = excluded.contas, atualizado_em = now()""",
        ctx.id_usuario, grupos, contas)
    return {"ok": True, "escolhidos": grupos, "contas": contas}


@api.post("/testar")
async def testar(pedido: Request, dados: Teste, ctx: Contexto = Depends(_guarda)) -> dict[str, Any]:
    """Manda a de teste no mesmo texto do alerta de contrato assinado."""
    aparelhos = await push_celular.testar(_repo(pedido).pool, ctx.id_usuario, dados.endereco, bool(ctx.lawchat))
    if dados.endereco and not any(a["ok"] for a in aparelhos):
        raise HTTPException(502, "Não deu para mandar a notificação de teste. Desligue e ligue de novo neste celular.")
    return {"ok": any(a["ok"] for a in aparelhos), "aparelhos": aparelhos}
