"""Vídeo tutorial de cada passo dos Primeiros passos (cartão do Painel inicial, painel/src/components/dashboard).

Os vídeos valem para todas as contas: a equipe LawChat (super admin) cola o link no próprio cartão do passo
(tabela agentesia_tutoriais_video, migração 023). O cliente só assiste.

  GET    /api/inicio/tutoriais-video            {videos: {codigo: url}}   qualquer usuário logado
  PUT    /api/admin/tutoriais-video/{codigo}    {url}                     só equipe LawChat
  DELETE /api/admin/tutoriais-video/{codigo}                              só equipe LawChat
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.gestao.primeiros_passos import PASSOS
from app.gestao.rotas import ADMIN, TODOS, Contexto, _repo

api = APIRouter(prefix="/api")
CODIGOS = {codigo for codigo, _ in PASSOS}


class Video(BaseModel):
    url: str = Field(min_length=8, max_length=600)


def _codigo(codigo: str) -> str:
    if codigo not in CODIGOS:
        raise HTTPException(404, "Passo não encontrado.")
    return codigo


def _usuario(ctx: Contexto) -> str | None:
    return str(ctx.usuario.get("id") or "") or None


@api.get("/inicio/tutoriais-video")
async def ver_videos(pedido: Request, _: Contexto = Depends(TODOS)) -> dict[str, Any]:
    try:
        linhas = await _repo(pedido).pool.fetch("select codigo, url from agentesia_tutoriais_video")
    except asyncpg.UndefinedTableError:      # banco ainda sem a 023: nenhum vídeo, o cartão segue normal
        return {"videos": {}}
    return {"videos": {l["codigo"]: l["url"] for l in linhas if l["codigo"] in CODIGOS}}


@api.put("/admin/tutoriais-video/{codigo}")
async def salvar_video(codigo: str, dados: Video, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    codigo = _codigo(codigo)
    url = dados.url.strip()
    partes = urlparse(url)
    if partes.scheme != "https" or not partes.netloc:
        raise HTTPException(400, "Cole o link completo do vídeo, começando com https://")
    try:
        await _repo(pedido).pool.execute(
            """insert into agentesia_tutoriais_video (codigo, url, id_usuario, atualizado_em)
               values ($1, $2, $3::uuid, now())
               on conflict (codigo) do update set url = excluded.url, id_usuario = excluded.id_usuario,
                                                  atualizado_em = now()""", codigo, url, _usuario(ctx))
    except asyncpg.UndefinedTableError:
        raise HTTPException(503, "Falta rodar a migração 023 no banco para guardar os vídeos.")
    return {"codigo": codigo, "url": url}


@api.delete("/admin/tutoriais-video/{codigo}")
async def tirar_video(codigo: str, pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    codigo = _codigo(codigo)
    try:
        await _repo(pedido).pool.execute("delete from agentesia_tutoriais_video where codigo = $1", codigo)
    except asyncpg.UndefinedTableError:
        pass
    return {"codigo": codigo, "url": None}
