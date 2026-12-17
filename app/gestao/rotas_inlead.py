"""Integrações › Inlead (painel/src/telas/IntegracaoInlead.tsx): criar o link (webhook), ligar a um agente ativo,
mudar o campo da etapa final e o texto das perguntas, desligar e apagar. A recepção fica em app/inlead.py."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import inlead
from app.canal.helena_conta import ErroHelenaApi
from app.gestao.rotas import GESTAO, Contexto, _erro_helena, _helena_do_escritorio, _repo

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
    id_canal: str | None = None                  # número do agente (vários números, 031); vazio = o principal
    modelo: dict[str, Any] | None = None         # número oficial: a mensagem aprovada que começa a conversa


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
    # Número oficial também vale (17/12): a conversa começa pela mensagem aprovada escolhida no link.


async def _numero_do_agente(pool: Any, id_agente: str | None, id_canal: str | None) -> dict[str, Any] | None:
    if not id_agente or not id_canal:
        return None
    linha = await pool.fetchrow(
        """select c.id::text as id, c.tipo, c.id_canal_helena from agentesia_v_agente_canais v
             join agentesia_canais c on c.id = v.id_canal where v.id_agente = $1::uuid and v.id_canal = $2::uuid""",
        id_agente, id_canal)
    return dict(linha) if linha else None


def _modelo_limpo(bruto: dict[str, Any] | None) -> str | None:
    if not bruto or not str(bruto.get("id") or "").strip():
        return None
    return json.dumps({"id": str(bruto["id"]).strip()[:80], "nome": str(bruto.get("nome") or "")[:200],
                       "texto": str(bruto.get("texto") or "")[:2000],
                       "parametros": [str(p)[:60] for p in (bruto.get("parametros") or [])][:10]}, ensure_ascii=False)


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
    # Todos os números de cada agente (principal primeiro): o link escolhe por qual o lead é atendido.
    numeros = await pool.fetch(
        """select v.id_agente::text, c.id::text as id_canal, c.numero_normalizado as numero, c.tipo, c.nome_exibicao as nome,
                  v.principal, c.ativo
             from agentesia_v_agente_canais v join agentesia_canais c on c.id = v.id_canal
             join agentesia_agentes a on a.id = v.id_agente
            where a.id_escritorio = $1::uuid order by v.principal desc, c.numero_normalizado""", ctx.escritorio())
    por_agente: dict[str, list[dict[str, Any]]] = {}
    for n in numeros:
        por_agente.setdefault(n["id_agente"], []).append({k: n[k] for k in ("id_canal", "numero", "tipo", "nome",
                                                                            "principal", "ativo")})
    return {"liberada": True, "links": await inlead.links(pool, ctx.escritorio()),
            "recebidos": await inlead.recebidos(pool, ctx.escritorio()),
            "agentes": [{**dict(a), "numeros": por_agente.get(a["id"], [])} for a in agentes]}


@api.get("/integracoes/inlead/modelos")
async def modelos(id_agente: str, id_canal: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Mensagens aprovadas pela Meta do número oficial escolhido no link (só as aprovadas podem começar conversa)."""
    repo = _repo(pedido)
    await _agente_ok(repo.pool, ctx.escritorio(), id_agente)
    numero = await _numero_do_agente(repo.pool, id_agente, id_canal)
    if not numero:
        raise HTTPException(status_code=404, detail="Este número não é do agente.")
    if numero["tipo"] != "oficial":
        return {"oficial": False, "modelos": []}
    helena = await _helena_do_escritorio(pedido, repo, ctx.escritorio())
    try:
        lista = await helena.modelos_do_canal(numero["id_canal_helena"])
    except ErroHelenaApi as erro:
        raise _erro_helena(erro) from erro
    aprovados = sorted((m for m in lista if m["situacao"] == "aprovado"), key=lambda m: (m["nome"] or "").lower())
    return {"oficial": True, "modelos": [{k: m[k] for k in ("id", "nome", "texto", "categoria", "parametros")}
                                         for m in aprovados]}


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
        if campos["id_agente"] != antes.get("id_agente"):     # outro agente: número e mensagem voltam ao padrão
            campos.setdefault("id_canal", None)
            campos.setdefault("modelo", None)
    agente_final = campos.get("id_agente", antes.get("id_agente"))
    if campos.get("id_canal"):
        if not await _numero_do_agente(pool, agente_final, campos["id_canal"]):
            raise HTTPException(status_code=400, detail="Este número não é do agente do link.")
    elif "id_canal" in campos:
        campos["id_canal"] = None
    if "modelo" in campos:
        campos["modelo"] = _modelo_limpo(campos["modelo"])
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
            tipo = "::jsonb" if k in ("perguntas", "modelo") else "::uuid" if k in ("id_agente", "id_canal") else ""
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
