"""Integrações › Inlead (painel/src/telas/IntegracaoInlead.tsx): criar o link (webhook), ligar a um agente ativo,
mudar o campo da etapa final e o texto das perguntas, desligar e apagar. A recepção fica em app/inlead.py."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import inlead
from app.gestao.rotas import GESTAO, Contexto, _repo

api = APIRouter(prefix="/api")

MAX_LINKS = 30


class NovoLink(BaseModel):
    nome: str = Field(default="Quiz Inlead", max_length=80)
    id_agente: str | None = None


class MudarLink(BaseModel):
    nome: str | None = Field(default=None, max_length=80)
    id_agente: str | None = None
    ativo: bool | None = None
    campo_final: str | None = Field(default=None, max_length=80)
    perguntas: dict[str, str] | None = None


async def _tabela_existe(pool: Any) -> bool:
    return bool(await pool.fetchval("select to_regclass('public.agentesia_inlead_links') is not null"))


async def _agente_ok(pool: Any, id_escritorio: str, id_agente: str | None) -> None:
    if not id_agente:
        return
    linha = await pool.fetchrow(
        """select a.id, c.tipo from agentesia_agentes a left join agentesia_canais c on c.id = a.id_canal
            where a.id = $1::uuid and a.id_escritorio = $2::uuid""", id_agente, id_escritorio)
    if not linha:
        raise HTTPException(status_code=404, detail="Agente não encontrado neste escritório.")
    if linha["tipo"] == "oficial":
        raise HTTPException(status_code=400, detail="Este agente usa número oficial (API da Meta): a 1ª mensagem só "
                                                    "sai com modelo aprovado. Escolha um agente de número comum.")


async def _do_escritorio(pool: Any, id_escritorio: str, id_link: str) -> dict[str, Any]:
    ln = await inlead.link(pool, id_link)
    if not ln or ln["id_escritorio"] != str(id_escritorio):
        raise HTTPException(status_code=404, detail="Link não encontrado.")
    return ln


@api.get("/integracoes/inlead")
async def ver(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if not await _tabela_existe(pool):
        return {"liberada": False, "links": [], "recebidos": [], "agentes": []}
    agentes = await pool.fetch(
        """select a.id::text, a.nome, a.situacao, a.modo, c.numero_normalizado as numero, c.tipo as tipo_canal
             from agentesia_agentes a left join agentesia_canais c on c.id = a.id_canal
            where a.id_escritorio = $1::uuid and a.id_canal is not null order by a.criado_em""", ctx.escritorio())
    return {"liberada": True, "links": await inlead.links(pool, ctx.escritorio()),
            "recebidos": await inlead.recebidos(pool, ctx.escritorio()),
            "agentes": [dict(a) for a in agentes]}


@api.post("/integracoes/inlead/links")
async def criar(dados: NovoLink, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    pool = repo.pool
    if not await _tabela_existe(pool):
        raise HTTPException(status_code=503, detail="A integração com a Inlead ainda não foi liberada. Fale com a LawChat.")
    if (await pool.fetchval("select count(*) from agentesia_inlead_links where id_escritorio = $1::uuid",
                            ctx.escritorio())) >= MAX_LINKS:
        raise HTTPException(status_code=400, detail=f"Limite de {MAX_LINKS} links por escritório.")
    await _agente_ok(pool, ctx.escritorio(), dados.id_agente)
    id_link = await pool.fetchval(
        """insert into agentesia_inlead_links (id_escritorio, id_agente, nome) values ($1::uuid, $2::uuid, $3)
           returning id::text""", ctx.escritorio(), dados.id_agente, (dados.nome or "Quiz Inlead").strip() or "Quiz Inlead")
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                   tabela="agentesia_inlead_links", id_registro=id_link, acao="criou",
                                   resumo=f"Link da Inlead criado ({dados.nome})")
    ln = await inlead.link(pool, id_link)
    return {"link": {**(ln or {}), "url": inlead.url_do_link(id_link)}}


@api.patch("/integracoes/inlead/links/{id_link}")
async def mudar(id_link: str, dados: MudarLink, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    pool = repo.pool
    antes = await _do_escritorio(pool, ctx.escritorio(), id_link)
    campos = dados.model_dump(exclude_unset=True)
    if "id_agente" in campos:
        campos["id_agente"] = campos["id_agente"] or None
        await _agente_ok(pool, ctx.escritorio(), campos["id_agente"])
    if campos.get("ativo") and not (campos.get("id_agente", antes.get("id_agente"))):
        raise HTTPException(status_code=400, detail="Escolha o agente antes de ligar o link.")
    if "perguntas" in campos:
        campos["perguntas"] = json.dumps({k.strip(): v.strip() for k, v in (campos["perguntas"] or {}).items()
                                          if k.strip() and v.strip()}, ensure_ascii=False)
    if "campo_final" in campos:
        campos["campo_final"] = (campos["campo_final"] or "").strip()
    if "nome" in campos:
        campos["nome"] = (campos["nome"] or "").strip() or antes["nome"]
    if campos:
        sets, args = [], [id_link]
        for i, (k, v) in enumerate(campos.items(), start=2):
            tipo = "::jsonb" if k == "perguntas" else "::uuid" if k == "id_agente" else ""
            sets.append(f"{k} = ${i}{tipo}")
            args.append(v)
        await pool.execute(f"update agentesia_inlead_links set {', '.join(sets)}, atualizado_em = now() where id = $1::uuid", *args)
        await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                       tabela="agentesia_inlead_links", id_registro=id_link, acao="alterou",
                                       resumo=f"Link da Inlead alterado ({', '.join(campos)})")
    ln = await inlead.link(pool, id_link)
    return {"link": {**(ln or {}), "url": inlead.url_do_link(id_link)}}


@api.delete("/integracoes/inlead/links/{id_link}")
async def apagar(id_link: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    antes = await _do_escritorio(repo.pool, ctx.escritorio(), id_link)
    await repo.pool.execute("delete from agentesia_inlead_links where id = $1::uuid", id_link)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                   tabela="agentesia_inlead_links", id_registro=id_link, acao="apagou",
                                   resumo=f"Link da Inlead apagado ({antes['nome']})")
    return {"ok": True}
