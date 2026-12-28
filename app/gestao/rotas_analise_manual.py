"""Superadmin: etapa "Análise Manual" do CRM (app/analise_manual.py).

GET  /api/admin/analise-manual                          por conta: quem está em análise, na etapa, fora dela e a espera
POST /api/admin/analise-manual/{id_escritorio}/ligar    acha a coluna no painel da conta e guarda o id
POST /api/admin/analise-manual/{id_escritorio}/mover    {limite}: leva quem já estava em análise, em lote pequeno
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import analise_manual
from app.gestao.rotas import ADMIN, Contexto, _repo

api = APIRouter(prefix="/api/admin/analise-manual")


@api.get("")
async def ver(pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    return {"contas": await analise_manual.situacao(_repo(pedido).pool)}


async def _registrar(repo: Any, ctx: Contexto, id_escritorio: str, resumo: str, depois: dict[str, Any]) -> None:
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_integracoes",
                                   id_registro=None, acao="alterou", resumo=resumo, antes=None, depois=depois)


@api.post("/{id_escritorio}/ligar")
async def ligar(id_escritorio: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    from app.gestao.rotas import _consulta_helena
    repo = _repo(pedido)

    async def ler(helena: Any) -> str | None:
        return await analise_manual.ligar_etapa(repo.pool, id_escritorio, helena)
    coluna = await _consulta_helena(pedido, id_escritorio, "analise_manual", ler, True)
    if not coluna:
        raise HTTPException(404, "O painel desta conta não tem a etapa \"Análise Manual\".")
    await _registrar(repo, ctx, id_escritorio, "Etapa Análise Manual ligada no CRM", {"ANALISE_MANUAL": coluna})
    return {"id_etapa": coluna}


class Lote(BaseModel):
    limite: int = Field(default=20, ge=1, le=50)


@api.post("/{id_escritorio}/mover")
async def mover(id_escritorio: str, lote: Lote, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    feito = await analise_manual.mover_antigos(repo.pool, id_escritorio, lote.limite)
    await _registrar(repo, ctx, id_escritorio, f"{feito['na_fila']} card(s) de antes levados para Análise Manual", feito)
    return feito
