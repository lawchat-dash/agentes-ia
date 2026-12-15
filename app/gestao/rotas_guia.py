"""Guia de ativação do cliente (tela cheia /guia no painel, desenho em design-novo/jornada/guia-ativacao.html).

O guia do primeiro login tem 5 etapas (boas-vindas, como funciona, WhatsApp, CRM/etiquetas/equipe e dados do
escritório). O progresso fica em agentesia_escritorios.config.guia (NÃO no `onboarding`, que o onboarding do admin
regrava inteiro). Etiquetas e equipe da IA usam as mesmas funções do onboarding do admin, agora pelo próprio cliente.

  GET  /api/guia              progresso + situação de cada etapa (canais, CRM, dados, agentes)
  PUT  /api/guia              {etapa, parte, concluido}
  POST /api/guia/etiquetas    cria as 7 etiquetas padrão que faltam na conta
  POST /api/guia/equipe       acha ou cria a equipe da IA
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.gestao import sincronizar_conta
from app.gestao.rotas import GESTAO, Contexto, _helena_do_escritorio, _repo

api = APIRouter(prefix="/api")

ETAPAS = 5                       # 01 boas-vindas · 02 como funciona · 03 WhatsApp · 04 CRM · 05 dados do escritório
# 11/12 (dono): toda conta passa pelo guia, mesmo quando a equipe LawChat já ativou o agente antes do 1º acesso do cliente.
# 12/12 (dono, "aplicar esse update em todos os clientes"): vale também para as contas antigas (criadas em 26/11 e 01/12,
# Gasparotto, Karina, Coelho, Elson), que antes só travavam sem nenhum agente e por isso nunca viam o guia.


class Progresso(BaseModel):
    etapa: int = Field(ge=1, le=ETAPAS)
    parte: int = Field(default=1, ge=1, le=5)
    concluido: bool = False


def _json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
        except ValueError:
            return {}
    return valor if isinstance(valor, dict) else {}


async def _situacao(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """O que já está feito na conta, lido do banco (rápido, sem chamar a LawChat/Helena)."""
    linha = await pool.fetchrow("select config, criado_em from agentesia_escritorios where id = $1::uuid", id_escritorio)
    config = _json(linha["config"]) if linha else {}
    canais = await pool.fetchval(
        "select count(*) from agentesia_canais where id_escritorio = $1::uuid and ativo", id_escritorio) or 0
    crm = await pool.fetchval(
        "select config from agentesia_integracoes where id_escritorio = $1::uuid and tipo = 'crm'", id_escritorio)
    crm = _json(crm)
    etapas = crm.get("etapas_por_tipo") or {}
    agentes = await pool.fetchval(
        "select count(*) from agentesia_agentes where id_escritorio = $1::uuid and situacao = 'ativo'", id_escritorio) or 0
    # Agentes de qualquer situação (pausado, teste, ativo): conta que já teve agente não é travada pelo guia.
    # Arquivado não conta: é o que sobra de um produto excluído que já tinha conversa (só guarda o histórico).
    agentes_total = await pool.fetchval(
        "select count(*) from agentesia_agentes where id_escritorio = $1::uuid and situacao <> 'arquivado'", id_escritorio) or 0
    dados = config.get("dados_escritorio") or {}
    if not dados.get("nome"):       # 15/12: conta antiga com os dados só nas variáveis do agente
        from app.gestao.rotas_dados_escritorio import dados_dos_agentes
        dados = await dados_dos_agentes(pool, id_escritorio, config)
    return {
        "canais": int(canais),
        "crm": bool(crm.get("id_painel") and etapas.get("SDR")),
        "dados": bool(dados.get("nome")),
        "agentes_ativos": int(agentes),
        "agentes_total": int(agentes_total),
        "guia": config.get("guia") or {},
    }


@api.get("/guia")
async def ler_guia(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    situacao = await _situacao(_repo(pedido).pool, ctx.escritorio())
    guia = situacao.pop("guia")
    concluido = bool(guia.get("concluido_em"))
    # Trava o painel até o guia terminar. 15/12 (dono, Renata): conta que já está no ar (número, CRM e agente ativo)
    # não precisa do guia e não é mais forçada para ele.
    pronta = situacao["canais"] > 0 and situacao["crm"] and situacao["agentes_ativos"] > 0
    obrigatorio = not concluido and not pronta
    return {"obrigatorio": obrigatorio,"etapas": ETAPAS, "etapa": guia.get("etapa") or 1, "parte": guia.get("parte") or 1,
            "concluido": bool(guia.get("concluido_em")), "concluido_em": guia.get("concluido_em"),
            "atualizado_em": guia.get("atualizado_em"), "situacao": situacao}


@api.put("/guia")
async def salvar_guia(dados: Progresso, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    agora = datetime.now(timezone.utc).isoformat()
    atual = (await _situacao(pool, ctx.escritorio()))["guia"]
    novo: dict[str, Any] = {**atual, "etapa": dados.etapa, "parte": dados.parte, "atualizado_em": agora}
    if dados.concluido and not atual.get("concluido_em"):
        novo["concluido_em"] = agora
    await pool.execute(
        """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || jsonb_build_object('guia', $2::jsonb)
            where id = $1::uuid""", ctx.escritorio(), json.dumps(novo, ensure_ascii=False))
    return await ler_guia(pedido, ctx)


@api.post("/guia/etiquetas")
async def criar_etiquetas(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    helena = await _helena_do_escritorio(pedido, repo, ctx.escritorio())
    try:
        existentes = list(await helena.etiquetas())
        feitas = await sincronizar_conta.garantir_etiquetas_padrao(helena, existentes)
    except HTTPException:
        raise
    except Exception as erro:
        raise HTTPException(502, f"Não deu para criar as etiquetas agora: {str(erro)[:160]}") from erro
    todas = existentes + [c for c in feitas["criadas"] if isinstance(c, dict)]
    ids = sincronizar_conta.ids_das_etiquetas_padrao(todas)
    if ids:
        await sincronizar_conta.salvar_dados_helena(repo.pool, ctx.escritorio(), ids={"etiquetas": ids})
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_escritorios",
                                   id_registro=ctx.escritorio(), acao="alterou",
                                   resumo=f"Guia: etiquetas padrão ({len(feitas['criadas'])} criadas)")
    return {"total": len(sincronizar_conta.ETIQUETAS_PADRAO),
            "criadas": [c.get("nome") if isinstance(c, dict) else c for c in feitas["criadas"]],
            "ja_existiam": feitas["ja_existiam"],
            "etiquetas": [nome for nome, _cor in sincronizar_conta.ETIQUETAS_PADRAO]}


@api.post("/guia/equipe")
async def criar_equipe(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    helena = await _helena_do_escritorio(pedido, repo, ctx.escritorio())
    try:
        equipe = await sincronizar_conta.criar_equipe_ia(helena)
    except HTTPException:
        raise
    except Exception as erro:
        raise HTTPException(502, f"Não deu para criar a equipe agora: {str(erro)[:160]}") from erro
    if equipe.get("id"):
        await sincronizar_conta.salvar_dados_helena(repo.pool, ctx.escritorio(), ids={"id_departamento": equipe["id"]})
    if equipe.get("criada"):
        await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_escritorios",
                                       id_registro=ctx.escritorio(), acao="alterou", resumo="Guia: equipe da IA criada")
    return {"id": equipe.get("id"), "nome": equipe.get("nome") or sincronizar_conta.EQUIPE_IA, "criada": bool(equipe.get("criada"))}
