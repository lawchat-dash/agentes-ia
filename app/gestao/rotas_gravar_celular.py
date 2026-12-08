"""Gravar o roteiro pelo celular (pedido do dono, 07/12 e 08/12; plano em design-novo/jornada/plano-gravar-pelo-celular.md).

No computador, a pessoa gera um link (QR code). Aberto no celular, ele mostra SÓ o roteiro daquele produto e deixa gravar
cada parte, sem login. Por dentro, ler e gravar usam a mesma lógica da tela de Roteiros (roteiro_para_gravar e
gravar_parte), com o escritório e o usuário de quem gerou o link.

Segurança:
- Token aleatório de 32 bytes; no banco fica só o sha256 dele (agentesia_escritorios.config -> 'links_gravacao', um por
  produto). Sem tabela nova: nada para migrar no banco de produção.
- Vale 24 h, pode ser cancelado, e gerar outro cancela o anterior do mesmo produto.
- Só serve para ver as partes do roteiro e enviar gravação de uma parte DESTE produto. Não abre mais nada da conta.
- O plano do escritório continua valendo (gravar_parte confere a liberação).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.gestao.rotas import GESTAO, Contexto, _repo
from app.gestao.rotas_roteiro_gravacao import Gravacao, _uuid, gravar_parte, roteiro_para_gravar

api = APIRouter(prefix="/api")

VALIDADE = timedelta(hours=24)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _obj(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
        except ValueError:
            return {}
    return valor if isinstance(valor, dict) else {}


async def _gravar_links(pool: Any, id_escritorio: str, links: dict[str, Any]) -> None:
    await pool.execute(
        """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || jsonb_build_object('links_gravacao', $2::jsonb)
            where id = $1::uuid""", id_escritorio, json.dumps(links))


async def _links(pool: Any, id_escritorio: str) -> dict[str, Any]:
    config = await pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", id_escritorio)
    return _obj(_obj(config).get("links_gravacao"))


def _url_publica(pedido: Request) -> str:
    import os
    base = os.environ.get("AGENTESIA_URL_PAINEL", "").strip().rstrip("/")
    if base:
        return base
    origem = pedido.headers.get("origin") or ""
    return origem.rstrip("/") or str(pedido.base_url).rstrip("/")


@api.post("/roteiro-gravacao/{id_produto}/link-celular")
async def criar_link(id_produto: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Gera o link do celular para este produto (cancela o anterior). O token só aparece aqui, uma vez."""
    id_produto = _uuid(id_produto, "Produto")
    pool = _repo(pedido).pool
    if not await pool.fetchval("select true from agentesia_biblioteca_produtos where id = $1::uuid", id_produto):
        raise HTTPException(404, "Produto não encontrado.")
    token = secrets.token_urlsafe(32)
    agora = datetime.now(timezone.utc)
    links = await _links(pool, ctx.escritorio())
    links[id_produto] = {"hash": _hash(token), "criado_por": ctx.id_usuario, "criado_em": agora.isoformat(),
                         "expira_em": (agora + VALIDADE).isoformat(), "usos": 0}
    await _gravar_links(pool, ctx.escritorio(), links)
    return {"url": f"{_url_publica(pedido)}/g/{token}", "expira_em": links[id_produto]["expira_em"]}


@api.delete("/roteiro-gravacao/{id_produto}/link-celular")
async def cancelar_link(id_produto: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    id_produto = _uuid(id_produto, "Produto")
    pool = _repo(pedido).pool
    links = await _links(pool, ctx.escritorio())
    existia = links.pop(id_produto, None) is not None
    await _gravar_links(pool, ctx.escritorio(), links)
    return {"cancelado": existia}


async def _pelo_token(pedido: Request, token: str) -> tuple[Contexto, str]:
    """Contexto (escritório + quem gerou o link) e o produto do link. Link inválido, vencido ou cancelado: 404/410."""
    if not token or len(token) > 100:
        raise HTTPException(404, "Link não encontrado.")
    pool = _repo(pedido).pool
    alvo = _hash(token)
    linha = await pool.fetchrow(
        """select e.id::text as id_escritorio, l.key as id_produto, l.value as link
             from agentesia_escritorios e, jsonb_each(coalesce(e.config->'links_gravacao', '{}'::jsonb)) l
            where l.value->>'hash' = $1 limit 1""", alvo)
    if not linha:
        raise HTTPException(404, "Este link não vale mais. Gere outro no computador.")
    link = _obj(linha["link"])
    try:
        vence = datetime.fromisoformat(str(link.get("expira_em")))
    except ValueError:
        vence = datetime.now(timezone.utc)
    if vence <= datetime.now(timezone.utc):
        raise HTTPException(410, "Este link venceu (vale 24 horas). Gere outro no computador.")
    usuario = await pool.fetchrow("select id::text as id, papel, nome, email from agentesia_usuarios where id = $1::uuid and ativo",
                                  str(link.get("criado_por") or "00000000-0000-0000-0000-000000000000"))
    if not usuario:
        raise HTTPException(404, "Este link não vale mais. Gere outro no computador.")
    return Contexto(dict(usuario), linha["id_escritorio"]), str(linha["id_produto"])


@api.get("/publico/gravar/{token}")
async def roteiro_pelo_link(token: str, pedido: Request) -> dict[str, Any]:
    """Tela do celular: o escritório, o produto e as partes do roteiro (com o que já foi gravado)."""
    ctx, id_produto = await _pelo_token(pedido, token)
    roteiro = await roteiro_para_gravar(id_produto, pedido, ctx)
    nome = await _repo(pedido).pool.fetchval(
        "select coalesce(config->'dados_escritorio'->>'nome', nome) from agentesia_escritorios where id = $1::uuid",
        ctx.escritorio())
    return {**roteiro, "escritorio": nome or ""}


@api.post("/publico/gravar/{token}/partes/{id_parte}")
async def gravar_pelo_link(token: str, id_parte: str, dados: Gravacao, pedido: Request) -> dict[str, Any]:
    """Envia a gravação de uma parte pelo celular. Só partes do produto do link."""
    ctx, id_produto = await _pelo_token(pedido, token)
    do_produto = await _repo(pedido).pool.fetchval(
        "select id_produto_biblioteca::text from agentesia_roteiro_partes where id = $1::uuid", _uuid(id_parte))
    if do_produto != id_produto:
        raise HTTPException(404, "Parte não encontrada.")
    resposta = await gravar_parte(id_parte, dados, pedido, ctx)
    pool = _repo(pedido).pool
    links = await _links(pool, ctx.escritorio())
    if id_produto in links:
        links[id_produto]["usos"] = int(links[id_produto].get("usos") or 0) + 1
        links[id_produto]["ultimo_uso_em"] = datetime.now(timezone.utc).isoformat()
        await _gravar_links(pool, ctx.escritorio(), links)
    return resposta
