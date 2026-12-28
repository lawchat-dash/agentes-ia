"""API da cobrança em R$ (docs/COBRANCA_TOKENS.md).

Cliente (gestor; a LawChat também, olhando o escritório):
  GET  /api/carteira                         saldo, bônus do mês, plano e consumo do mês em R$
  GET  /api/carteira/estado                  todos os papéis: a IA está pausada por saldo? (sem valores para o atendente)
  GET  /api/carteira/consumo?dias=30         por dia, agente, etapa e função em R$ (detalhe=1: + chamadas e tokens)
  GET  /api/carteira/painel?dias=30          tela Créditos: totais, série, por função, por agente (R$, conversas, contratos), créditos
  GET  /api/carteira/conversas?dias=30&ordem=custo|recente|tokens   conversas que mais gastaram / histórico (telefone mascarado)
  GET  /api/carteira/extrato                 movimentos do livro
  GET  /api/carteira/recargas                pedidos de recarga
  POST /api/carteira/recargas                "Pedir recarga" (aviso para a LawChat; sem pagamento online por enquanto)
  POST /api/carteira/recargas/{id}/cancelar
O cliente nunca vê US$, cotação nem markup.

Equipe LawChat (/api/admin/...): carteiras de todos, lançamentos com motivo, planos, cotação e markup com histórico,
recargas (confirmar/cancelar) e consumo por escritório com custo real × cobrado (margem).
Webhook do gateway: POST /api/pagamentos/asaas/webhook (desligado sem AGENTESIA_ASAAS_WEBHOOK_TOKEN).
"""

from __future__ import annotations

import asyncio

import json
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import cobranca
from app.cobranca import gateways
from app.gestao import log_plataforma
from app.gestao.cache_curto import CacheCurto
from app.gestao.log_plataforma import registrado
from app.gestao.leads_de_teste import lead_da_lawchat
from app.gestao.repositorio import _linha, _linhas
from app.gestao.rotas import ADMIN, GESTAO, TODOS, Contexto, _repo

api = APIRouter(prefix="/api")
FUSO = "America/Sao_Paulo"

NOMES_TIPO = {"recarga": "Recarga", "bonus_plano": "Bônus do plano", "bonus_manual": "Bônus LawChat",
              "consumo": "Consumo da IA", "ajuste": "Ajuste", "expira_bonus": "Bônus expirado", "estorno": "Estorno"}
NOMES_PAPEL = {"etapa": "Conversa", "supervisor": "Supervisor", "extrator": "Leitura da mensagem", "auditor": "Revisão da resposta",
               "followup": "Follow-up", "transcrever_audio": "Áudio", "descrever_imagem": "Imagem", "ler_pdf": "Documento",
               "conhecimento": "Base de conhecimento", "conhecimento_consulta": "Busca na base",
               "contrato_resumo": "Resumo do contrato", "contrato_ficha": "Ficha do contrato", "resumo_conversa": "Memória da conversa",
               "origem_produto": "Origem do anúncio", "followup_decisor": "Decisão do follow-up",
               "resumo_documento": "Resumo de documento",
               "analista_conversa": "Law IA · Analista de conversa",
               "resumo_atendimento": "Resumo de conversas", "resumo_qualificacao": "Resumo para o Closer"}


def _pool(pedido: Request) -> Any:
    return _repo(pedido).pool


async def _exigir_007(pool: Any) -> None:
    if not await cobranca.tem_cobranca(pool):
        raise HTTPException(503, "Cobrança ainda não instalada no banco (migração 007).")


async def _creditos(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> Contexto:
    """Porta da área "Créditos da IA". Conta com saldo infinito (dono, 21/12: Sousa & Costa, acima do Diamante) não tem
    essa área: o cliente não vê saldo, consumo, extrato nem recarga em lugar nenhum. A equipe LawChat continua vendo."""
    if not ctx.admin and ctx.id_escritorio and await cobranca.saldo_infinito(_pool(pedido), ctx.id_escritorio):
        raise HTTPException(404, "Esta conta não usa créditos da IA.")
    return ctx


CREDITOS = Depends(_creditos)


def _inicio_mes_sql() -> str:
    return f"date_trunc('month', now() at time zone '{FUSO}') at time zone '{FUSO}'"


async def _carteira(pool: Any, id_escritorio: str) -> dict[str, Any]:
    linha = _linha(await pool.fetchrow(
        f"""select c.modo, c.saldo_brl::float8 as saldo_brl, c.bonus_brl::float8 as bonus_brl,
                   c.bonus_do_mes_brl::float8 as bonus_do_mes_brl, c.bonus_mes, c.pausado_por_saldo, c.pausado_em,
                   c.religado_em, c.markup::float8 as markup, c.id_plano,
                   p.nome as plano, p.codigo as plano_codigo, p.preco_mensal_brl::float8 as plano_preco_brl,
                   p.bonus_mensal_brl::float8 as plano_bonus_brl, p.bonus_acumula,
                   coalesce((e.config->>'saldo_infinito')::boolean, false) as infinito,
                   (select coalesce(sum(ch.custo_brl), 0)::float8 from agentesia_chamadas_ia ch
                     where ch.id_escritorio = c.id_escritorio and ch.cobranca = 'pendente') as pendente_brl,
                   (select coalesce(sum(ch.custo_brl), 0)::float8 from agentesia_chamadas_ia ch
                     where ch.id_escritorio = c.id_escritorio and ch.cobranca <> 'isenta'
                       and ch.criado_em >= {_inicio_mes_sql()}) as consumo_mes_brl
            from agentesia_carteiras c join agentesia_escritorios e on e.id = c.id_escritorio
            left join agentesia_planos p on p.id = c.id_plano
            where c.id_escritorio = $1::uuid""", id_escritorio))
    if not linha:
        linha = {"modo": "so_registrar", "saldo_brl": 0.0, "bonus_brl": 0.0, "bonus_do_mes_brl": 0.0, "bonus_mes": None,
                 "pausado_por_saldo": False, "pausado_em": None, "religado_em": None, "markup": None, "id_plano": None,
                 "plano": None, "plano_codigo": None, "plano_preco_brl": None, "plano_bonus_brl": None,
                 "bonus_acumula": None, "infinito": False, "pendente_brl": 0.0, "consumo_mes_brl": 0.0}
    disponivel = round(linha["saldo_brl"] + linha["bonus_brl"] - linha["pendente_brl"], 2)
    base = linha["bonus_do_mes_brl"] or 0
    return {**linha, "disponivel_brl": disponivel,
            "bonus_usado_pct": round((base - linha["bonus_brl"]) / base * 100, 1) if base > 0 else None,
            "bloqueado": not linha["infinito"] and linha["modo"] == "pre_pago" and disponivel <= -cobranca.LIMITE_NEGATIVO_BRL,
            "limite_negativo_brl": cobranca.LIMITE_NEGATIVO_BRL, "mes": cobranca.mes_atual()}


def _para_cliente(carteira: dict[str, Any]) -> dict[str, Any]:
    """Tira markup e o que não é do cliente."""
    return {k: v for k, v in carteira.items() if k not in ("markup", "id_plano")}


# ============================================================================ cliente

# Toda chamada à IA pertence a um agente (dono, 10/12: "Sem agente" não existe). Chamada sem agente gravado (transcrição,
# leitura de imagem, resumo) vai para o agente do lead da conversa; sem lead, para o agente principal do escritório.
_AGENTE_DA_CHAMADA = """coalesce(c.id_agente,
    (select l.id_agente from agentesia_leads l where l.id = c.id_lead),
    (select a0.id from agentesia_agentes a0 where a0.id_escritorio = c.id_escritorio
      order by (a0.situacao = 'ativo') desc, a0.criado_em limit 1))"""

@api.get("/carteira")
async def ver_carteira(pedido: Request, ctx: Contexto = CREDITOS) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    # A carteira e as recargas pendentes são independentes: em paralelo (uma espera pelo banco em vez de duas).
    carteira, pendentes = await asyncio.gather(_carteira(pool, ctx.escritorio()), pool.fetch(
        """select id, valor_brl::float8 as valor_brl, situacao, metodo, url_pagamento, pix_copia_cola, vencimento, criado_em
           from agentesia_recargas where id_escritorio = $1::uuid and situacao = 'pendente' order by criado_em desc""",
        ctx.escritorio()))
    pendentes = _linhas(pendentes)
    return {**_para_cliente(carteira), "recargas_pendentes": pendentes}


@api.get("/carteira/estado")
async def estado_da_carteira(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Para o aviso no topo do painel: todos os papéis veem se a IA está pausada; valores só quem gere.
    Guardado por 15 s por escritório e papel (o topo pede em toda abertura; escrita no painel apaga a cópia)."""
    return await _CACHE_ESTADO.obter((id(pedido.app), ctx.escritorio(), ctx.papel), lambda: _estado_da_carteira(pedido, ctx))


_CACHE_ESTADO = CacheCurto(15)


async def _estado_da_carteira(pedido: Request, ctx: Contexto) -> dict[str, Any]:
    pool = _pool(pedido)
    if not await cobranca.tem_cobranca(pool):
        return {"bloqueado": False, "motivo": None}
    carteira = await _carteira(pool, ctx.escritorio())
    corpo: dict[str, Any] = {"bloqueado": carteira["bloqueado"], "motivo": cobranca.MOTIVO if carteira["bloqueado"] else None,
                             "modo": carteira["modo"], "pode_pedir_recarga": ctx.papel != "atendente"}
    # Saldo infinito: o topo mostra ∞, sem valor nem "Recarregar"; a área de créditos só existe para a equipe LawChat.
    if carteira["infinito"]:
        return {**corpo, "infinito": True, "pode_pedir_recarga": False, "ver_creditos": ctx.admin}
    if ctx.papel != "atendente":
        corpo.update(disponivel_brl=carteira["disponivel_brl"], bonus_usado_pct=carteira["bonus_usado_pct"])
    return corpo


@api.get("/carteira/consumo")
async def consumo_da_carteira(pedido: Request, dias: int = 30, detalhe: bool = False,
                              ctx: Contexto = CREDITOS) -> dict[str, Any]:
    """Consumo em R$ cobrado (o que sai da carteira). Detalhe: número de chamadas e tokens por função."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    dias = max(1, min(int(dias), 366))
    filtro = "c.id_escritorio = $1::uuid and c.cobranca <> 'isenta' and c.criado_em >= now() - make_interval(days => $2)"
    # As quatro somas são independentes: em paralelo.
    por_dia, por_agente, por_etapa, por_funcao = map(_linhas, await asyncio.gather(pool.fetch(
        f"""select (c.criado_em at time zone '{FUSO}')::date::text as dia, sum(c.custo_brl)::float8 as valor_brl
            from agentesia_chamadas_ia c where {filtro} group by 1 order by 1""", ctx.escritorio(), dias), pool.fetch(
        f"""select coalesce(a.nome, 'Agente removido') as agente, sum(c.custo_brl)::float8 as valor_brl
            from agentesia_chamadas_ia c left join agentesia_agentes a on a.id = {_AGENTE_DA_CHAMADA}
            where {filtro} group by 1 order by 2 desc""", ctx.escritorio(), dias), pool.fetch(
        f"""select coalesce(c.codigo_etapa, 'fora da conversa') as etapa, sum(c.custo_brl)::float8 as valor_brl
            from agentesia_chamadas_ia c where {filtro} group by 1 order by 2 desc""", ctx.escritorio(), dias), pool.fetch(
        f"""select c.papel, sum(c.custo_brl)::float8 as valor_brl, count(*)::int as chamadas,
                   sum(c.tokens_entrada + c.tokens_saida)::bigint as tokens
            from agentesia_chamadas_ia c where {filtro} group by 1 order by 2 desc""", ctx.escritorio(), dias)))
    for f in por_funcao:
        f["nome"] = NOMES_PAPEL.get(f["papel"], f["papel"])
        if not detalhe:
            f.pop("chamadas", None)
            f.pop("tokens", None)
    return {"dias": dias, "total_brl": round(sum(d["valor_brl"] or 0 for d in por_dia), 2), "por_dia": por_dia,
            "por_agente": por_agente, "por_etapa": por_etapa, "por_funcao": por_funcao}


# ---------------------------------------------------------------------------- tela "Créditos & Consumo"
# Tudo em R$ cobrado (cobranca <> 'isenta'), só do escritório da sessão. Conversa = lead com consumo no período.
_CACHE_PAINEL = CacheCurto(30)
def _assinados() -> str:
    """11/12 (dono: "aqui não está contabilizando todos os contratos"): contratos pela mesma regra do Placar e do Painel
    (rotas_relatorios._lead_sql: contrato assinado, card da equipe, conferido, conversa). id_lead e assinado_em; usa $1."""
    from app.gestao.rotas_relatorios import _lead_sql
    return "(" + _lead_sql("l.id_escritorio = $1::uuid") + " select id as id_lead, assinado_em from n where assinado)"


# 20/12: essa leitura (todos os leads do escritório, com histórico, card e conversa) rodava 4 vezes ao mesmo tempo para abrir
# a tela Créditos e mais uma em cada lista de conversas. Agora roda uma vez, e os números usam a lista pronta.
_CACHE_ASSINADOS = CacheCurto(30)


async def _leads_assinados(pool: Any, esc: str) -> tuple[list[Any], list[Any]]:
    """(ids dos leads, quando assinaram), na mesma ordem: vão como parâmetros das consultas (ver _ctr)."""
    async def ler() -> tuple[list[Any], list[Any]]:
        linhas = await pool.fetch(f"select k.id_lead, k.assinado_em from {_assinados()} k", esc)
        return [r["id_lead"] for r in linhas], [r["assinado_em"] for r in linhas]
    return await _CACHE_ASSINADOS.obter((id(pool), esc), ler)


def _ctr(n: int) -> str:
    """Os contratos de _leads_assinados como tabela k(id_lead, assinado_em): parâmetros $n e $n+1."""
    return f"unnest(${n}::uuid[], ${n + 1}::timestamptz[]) as k(id_lead, assinado_em)"


_FILTRO_PERIODO = ("c.id_escritorio = $1::uuid and c.cobranca <> 'isenta' "
                   "and c.criado_em >= now() - make_interval(hours => $2)")


def _horas(dias: int) -> int:
    """24h, 7d, 30d, 90d (até 366 dias)."""
    return max(1, min(int(dias), 366)) * 24


def mascarar_telefone(numero: str | None) -> str | None:
    """5521987654321 -> (21) 9****-4321. Nunca manda o número inteiro para a tela de consumo."""
    digitos = "".join(ch for ch in (numero or "") if ch.isdigit())
    if len(digitos) < 8:
        return None
    if digitos.startswith("55") and len(digitos) >= 12:
        digitos = digitos[2:]
    ddd, resto = (digitos[:2], digitos[2:]) if len(digitos) >= 10 else ("", digitos)
    oculto = resto[0] + "*" * max(0, len(resto) - 5) + "-" + resto[-4:]
    return f"({ddd}) {oculto}" if ddd else oculto


@api.get("/carteira/painel")
async def painel_de_consumo(pedido: Request, dias: int = 30, ctx: Contexto = CREDITOS) -> dict[str, Any]:
    """Tudo o que a tela Créditos precisa numa ida: totais, série no tempo, por função, por agente (gasto, conversas,
    contratos), comparativos, média diária e os créditos que entraram (recargas e bônus). Guardado por 30 s."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    horas = _horas(dias)
    return await _CACHE_PAINEL.obter((id(pedido.app), ctx.escritorio(), horas),
                                     lambda: _painel_de_consumo(pool, ctx.escritorio(), horas))


async def _painel_de_consumo(pool: Any, esc: str, horas: int) -> dict[str, Any]:
    f = _FILTRO_PERIODO
    por_hora = horas <= 24
    grao = (f"date_trunc('hour', c.criado_em at time zone '{FUSO}')::text" if por_hora
            else f"(c.criado_em at time zone '{FUSO}')::date::text")
    ini = _inicio_mes_sql()
    ini_ant = f"(date_trunc('month', now() at time zone '{FUSO}') - interval '1 month') at time zone '{FUSO}'"
    ctr = await _leads_assinados(pool, esc)
    (totais, serie, por_funcao, por_agente, semanas, creditos, por_mes, carteira, mes, mes_agentes) = await asyncio.gather(
        # Contrato do período = assinado no período, de um lead que teve consumo no período.
        pool.fetchrow(
            f"""with base as (select c.* from agentesia_chamadas_ia c where {f})
                select coalesce(sum(custo_brl), 0)::float8 as creditos_brl, count(*)::int as chamadas,
                       coalesce(sum(tokens_entrada), 0)::bigint as tokens_entrada,
                       coalesce(sum(tokens_saida), 0)::bigint as tokens_saida,
                       coalesce(sum(tokens_cache), 0)::bigint as tokens_cache,
                       count(distinct id_lead)::int as conversas,
                       (select count(distinct k.id_lead) from {_ctr(3)}
                         where true
                           and k.assinado_em >= now() - make_interval(hours => $2)
                           and k.id_lead in (select b.id_lead from base b where b.id_lead is not null))::int as contratos
                from base""", esc, horas, *ctr),
        pool.fetch(
            f"""select {grao} as quando, sum(c.custo_brl)::float8 as valor_brl,
                       sum(c.tokens_entrada + c.tokens_saida)::bigint as tokens, count(distinct c.id_lead)::int as conversas
                from agentesia_chamadas_ia c where {f} group by 1 order by 1""", esc, horas),
        pool.fetch(
            f"""select c.papel, sum(c.custo_brl)::float8 as valor_brl, count(*)::int as chamadas,
                       sum(c.tokens_entrada + c.tokens_saida)::bigint as tokens
                from agentesia_chamadas_ia c where {f} group by 1 order by 2 desc""", esc, horas),
        pool.fetch(
            f"""with base as (select {_AGENTE_DA_CHAMADA} as id_agente, c.id_lead, c.custo_brl, c.tokens_entrada + c.tokens_saida as tokens
                                from agentesia_chamadas_ia c where {f})
                select b.id_agente, coalesce(a.nome, 'Agente removido') as agente, sum(b.custo_brl)::float8 as valor_brl,
                       sum(b.tokens)::bigint as tokens, count(*)::int as chamadas,
                       count(distinct b.id_lead)::int as conversas,
                       (select count(distinct k.id_lead) from {_ctr(3)}
                         where true
                           and k.assinado_em >= now() - make_interval(hours => $2)
                           and k.id_lead in (select b2.id_lead from base b2
                                              where b2.id_agente is not distinct from b.id_agente and b2.id_lead is not null))::int as contratos
                from base b left join agentesia_agentes a on a.id = b.id_agente
                group by b.id_agente, a.nome order by valor_brl desc""", esc, horas, *ctr),
        pool.fetchrow(
            """select coalesce(sum(c.custo_brl) filter (where c.criado_em >= now() - interval '7 days'), 0)::float8 as ultimos_7,
                      coalesce(sum(c.custo_brl) filter (where c.criado_em < now() - interval '7 days'
                                                     and c.criado_em >= now() - interval '14 days'), 0)::float8 as anteriores_7,
                      coalesce(sum(c.custo_brl) filter (where c.criado_em >= now() - interval '30 days'), 0)::float8 as ultimos_30,
                      min(c.criado_em) as primeiro_consumo
               from agentesia_chamadas_ia c
               where c.id_escritorio = $1::uuid and c.cobranca <> 'isenta' and c.criado_em >= now() - interval '30 days'""", esc),
        pool.fetch(
            """select m.tipo, count(*)::int as quantidade, coalesce(sum(m.valor_brl), 0)::float8 as valor_brl
               from agentesia_carteira_movimentos m
               where m.id_escritorio = $1::uuid and m.valor_brl > 0 and m.tipo in ('recarga', 'bonus_plano', 'bonus_manual', 'estorno', 'ajuste')
                 and m.criado_em >= now() - make_interval(hours => $2)
               group by 1""", esc, horas),
        pool.fetch(
            f"""select to_char(m.criado_em at time zone '{FUSO}', 'YYYY-MM') as mes,
                       coalesce(sum(m.valor_brl) filter (where m.tipo = 'recarga'), 0)::float8 as recargas_brl,
                       coalesce(sum(m.valor_brl) filter (where m.tipo in ('bonus_plano', 'bonus_manual')), 0)::float8 as bonus_brl
                from agentesia_carteira_movimentos m
                where m.id_escritorio = $1::uuid and m.valor_brl > 0 and m.tipo in ('recarga', 'bonus_plano', 'bonus_manual')
                  and m.criado_em >= (date_trunc('month', now() at time zone '{FUSO}') - interval '11 months') at time zone '{FUSO}'
                group by 1 order by 1""", esc),
        _carteira(pool, esc),
        # Mês do calendário (desde o dia 1º) e o mês anterior: gasto, tokens e contratos (assinados no mês, de lead com
        # consumo no mesmo mês). Independe do período escolhido na tela.
        pool.fetchrow(
            f"""with base as (select c.id_lead, c.custo_brl, c.tokens_entrada + c.tokens_saida as tokens, c.criado_em >= {ini} as atual
                              from agentesia_chamadas_ia c
                              where c.id_escritorio = $1::uuid and c.cobranca <> 'isenta' and c.criado_em >= {ini_ant})
                select coalesce(sum(custo_brl) filter (where atual), 0)::float8 as creditos_brl,
                       coalesce(sum(tokens) filter (where atual), 0)::bigint as tokens,
                       coalesce(sum(custo_brl) filter (where not atual), 0)::float8 as creditos_ant_brl,
                       (select count(distinct k.id_lead) from {_ctr(2)}
                         where true and k.assinado_em >= {ini}
                           and k.id_lead in (select b.id_lead from base b where b.atual and b.id_lead is not null))::int as contratos,
                       (select count(distinct k.id_lead) from {_ctr(2)}
                         where true
                           and k.assinado_em >= {ini_ant} and k.assinado_em < {ini}
                           and k.id_lead in (select b.id_lead from base b where not b.atual and b.id_lead is not null))::int as contratos_ant
                from base""", esc, *ctr),
        pool.fetch(
            f"""with base as (select {_AGENTE_DA_CHAMADA} as id_agente, c.custo_brl from agentesia_chamadas_ia c
                                where c.id_escritorio = $1::uuid and c.cobranca <> 'isenta' and c.criado_em >= {ini})
                select b.id_agente, coalesce(a.nome, 'Agente removido') as agente,
                       (select pa.nome from agentesia_produtos_ativados pa
                         where pa.id_agente = b.id_agente and pa.excluido_em is null order by pa.criado_em desc limit 1) as produto,
                       sum(b.custo_brl)::float8 as valor_brl
                from base b left join agentesia_agentes a on a.id = b.id_agente
                group by b.id_agente, a.nome order by valor_brl desc""", esc))
    t = _linha(totais) or {}
    total = round(t.get("creditos_brl") or 0, 6)
    conversas, contratos = t.get("conversas") or 0, t.get("contratos") or 0
    funcoes = _linhas(por_funcao)
    for linha in funcoes:
        linha["nome"] = NOMES_PAPEL.get(linha["papel"], linha["papel"])
    agentes = _linhas(por_agente)
    for a in agentes:
        a["custo_por_conversa_brl"] = round(a["valor_brl"] / a["conversas"], 4) if a["conversas"] else None
        a["custo_por_contrato_brl"] = round(a["valor_brl"] / a["contratos"], 2) if a["contratos"] else None
        a["conversao_pct"] = round(a["contratos"] / a["conversas"] * 100, 1) if a["conversas"] else None
        a["participacao_pct"] = round(a["valor_brl"] / total * 100, 1) if total else 0.0
        a["custo_por_lead_brl"] = a["custo_por_conversa_brl"]
    sem = _linha(semanas) or {}
    # Média por dia: dos últimos 30 dias, contando só a partir do primeiro consumo (escritório novo não fica subestimado).
    media_dia = None
    if sem.get("primeiro_consumo") and sem.get("ultimos_30"):
        primeiro = sem["primeiro_consumo"]
        if isinstance(primeiro, str):
            primeiro = datetime.fromisoformat(primeiro)
        dias_com_dado = max(1.0, min(30.0, (datetime.now(timezone.utc) - primeiro).total_seconds() / 86400))
        media_dia = round(sem["ultimos_30"] / dias_com_dado, 4)
    entradas = {l["tipo"]: l for l in _linhas(creditos)}
    por_lead = await _custo_por_lead(pool, esc, total, conversas, carteira.get("markup"))
    m = _linha(mes) or {}
    gasto_mes, gasto_ant = round(m.get("creditos_brl") or 0, 6), round(m.get("creditos_ant_brl") or 0, 6)
    ctr_mes, ctr_ant = m.get("contratos") or 0, m.get("contratos_ant") or 0
    agentes_mes = _linhas(mes_agentes)
    for a in agentes_mes:
        a["participacao_pct"] = round(a["valor_brl"] / gasto_mes * 100, 1) if gasto_mes else 0.0
    bloco_mes = {
        "creditos_brl": gasto_mes, "tokens": m.get("tokens") or 0, "contratos": ctr_mes,
        "custo_por_contrato_brl": round(gasto_mes / ctr_mes, 2) if ctr_mes else None,
        "anterior": {"creditos_brl": gasto_ant, "contratos": ctr_ant,
                     "custo_por_contrato_brl": round(gasto_ant / ctr_ant, 2) if ctr_ant else None},
        "por_agente": agentes_mes}
    disponivel = max(0.0, carteira.get("disponivel_brl") or 0.0)
    por_lead["leads_com_saldo"] = int(disponivel / por_lead["valor_brl"] + 1e-9) if por_lead["valor_brl"] else None
    return {
        "custo_por_lead": por_lead,
        "dias": horas // 24, "granularidade": "hora" if por_hora else "dia",
        "carteira": {k: carteira.get(k) for k in ("disponivel_brl", "saldo_brl", "bonus_brl", "bonus_do_mes_brl", "bonus_usado_pct",
                                                  "consumo_mes_brl", "modo", "bloqueado", "pausado_por_saldo", "plano", "mes")},
        "totais": {"creditos_brl": total, "chamadas": t.get("chamadas") or 0,
                   "tokens": (t.get("tokens_entrada") or 0) + (t.get("tokens_saida") or 0),
                   "tokens_entrada": t.get("tokens_entrada") or 0, "tokens_saida": t.get("tokens_saida") or 0,
                   "tokens_cache": t.get("tokens_cache") or 0, "conversas": conversas, "contratos": contratos,
                   "custo_por_conversa_brl": round(total / conversas, 4) if conversas else None,
                   "custo_por_contrato_brl": round(total / contratos, 2) if contratos else None,
                   "conversao_pct": round(contratos / conversas * 100, 1) if conversas else None},
        "serie": _linhas(serie), "por_funcao": funcoes, "por_agente": agentes,
        "comparativo": {"ultimos_7_brl": sem.get("ultimos_7") or 0.0, "anteriores_7_brl": sem.get("anteriores_7") or 0.0,
                        "ultimos_30_brl": sem.get("ultimos_30") or 0.0},
        "media_dia_brl": media_dia,
        "mes": bloco_mes,
        "creditos": {
            "recargas_brl": (entradas.get("recarga") or {}).get("valor_brl", 0.0),
            "recargas": (entradas.get("recarga") or {}).get("quantidade", 0),
            "bonus_brl": sum((entradas.get(k) or {}).get("valor_brl", 0.0) for k in ("bonus_plano", "bonus_manual")),
            "bonus": sum((entradas.get(k) or {}).get("quantidade", 0) for k in ("bonus_plano", "bonus_manual")),
            "outros_brl": sum((entradas.get(k) or {}).get("valor_brl", 0.0) for k in ("estorno", "ajuste")),
            "por_mes": _linhas(por_mes)},
    }


MINIMO_REFERENCIA = {"escritorios": 3, "leads": 20}   # abaixo disso a média da plataforma não é confiável


async def _custo_por_lead(pool: Any, esc: str, total: float, conversas: int, markup_escritorio: float | None) -> dict[str, Any]:
    """Custo médio por lead (conversa) em R$ cobrado, na ordem:
      periodo          - do próprio escritório no período escolhido (dado real);
      historico_90d    - do próprio escritório nos últimos 90 dias (dado real, outro período);
      referencia_modelo- estimativa: média real da plataforma por lead com o mesmo modelo dos agentes do escritório
                         (custo real em R$ × o markup DESTE escritório), só com >= 3 escritórios e >= 20 leads;
      None             - sem base: a tela diz que ainda não dá para estimar (nada inventado)."""
    if conversas and total > 0:
        return {"valor_brl": round(total / conversas, 4), "fonte": "periodo", "estimativa": False}
    linha = await pool.fetchrow(
        """select coalesce(sum(custo_brl), 0)::float8 as valor, count(distinct id_lead)::int as leads
           from agentesia_chamadas_ia where id_escritorio = $1::uuid and cobranca <> 'isenta'
             and criado_em >= now() - interval '90 days' and id_lead is not null""", esc)
    if linha and linha["leads"] and linha["valor"] > 0:
        return {"valor_brl": round(linha["valor"] / linha["leads"], 4), "fonte": "historico_90d", "estimativa": False}
    padrao = "gpt-6-luna"
    modelos = [r["modelo"] for r in await pool.fetch(
        """select distinct coalesce(nullif(config -> 'modelos' ->> 'etapa', ''), $2) as modelo
           from agentesia_agentes where id_escritorio = $1::uuid""", esc, padrao)] or [padrao]
    ref = await pool.fetchrow(
        """with por_lead as (
               select c.id_lead, min(c.id_escritorio::text) as esc, sum(c.custo_brl_real) as real_brl
               from agentesia_chamadas_ia c
               where c.criado_em >= now() - interval '90 days' and c.id_lead is not null and c.cobranca <> 'isenta'
                 and c.id_lead in (select e.id_lead from agentesia_chamadas_ia e
                                    where e.papel = 'etapa' and e.modelo = any($1::text[]) and e.id_lead is not null
                                      and e.criado_em >= now() - interval '90 days')
               group by c.id_lead)
           select avg(real_brl)::float8 as real_brl, count(*)::int as leads, count(distinct esc)::int as escritorios
           from por_lead""", modelos)
    if (ref and ref["real_brl"] and ref["leads"] >= MINIMO_REFERENCIA["leads"]
            and ref["escritorios"] >= MINIMO_REFERENCIA["escritorios"]):
        markup = markup_escritorio or (await _vigente(pool))["markup"]
        return {"valor_brl": round(ref["real_brl"] * markup, 4), "fonte": "referencia_modelo", "estimativa": True,
                "modelos": modelos}
    return {"valor_brl": None, "fonte": None, "estimativa": True}


@api.get("/carteira/conversas")
async def conversas_que_consumiram(pedido: Request, dias: int = 30, ordem: str = "custo", limite: int = 20,
                                   deslocamento: int = 0, id_agente: str | None = None,
                                   ctx: Contexto = CREDITOS) -> dict[str, Any]:
    """Conversas (leads) com consumo no período: contato, telefone mascarado, agente, mensagens, turnos, tokens e R$.
    ordem=custo (as que mais gastaram) ou recente (histórico). Só do escritório da sessão."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    if ordem not in ("custo", "recente", "tokens"):
        raise HTTPException(400, "ordem: custo, recente ou tokens.")
    horas, limite, deslocamento = _horas(dias), max(1, min(int(limite), 200)), max(0, int(deslocamento))
    chave = (id(pedido.app), ctx.escritorio(), horas, ordem, limite, deslocamento, id_agente)
    return await _CACHE_PAINEL.obter(chave, lambda: _conversas_que_consumiram(
        pool, ctx.escritorio(), horas, ordem, limite, deslocamento, id_agente))


async def _conversas_que_consumiram(pool: Any, esc: str, horas: int, ordem: str, limite: int, deslocamento: int,
                                    id_agente: str | None) -> dict[str, Any]:
    ordenar = {"custo": "valor_brl desc", "recente": "ultimo_em desc", "tokens": "tokens desc"}[ordem]
    assinados, _ = await _leads_assinados(pool, esc)
    linhas = _linhas(await pool.fetch(
        f"""with base as (
                select c.id_lead, sum(c.custo_brl)::float8 as valor_brl, sum(c.tokens_entrada + c.tokens_saida)::bigint as tokens,
                       count(*)::int as chamadas, count(distinct c.id_turno)::int as turnos,
                       min(c.criado_em) as primeiro_em, max(c.criado_em) as ultimo_em,
                       (array_agg(c.id_agente order by c.criado_em desc) filter (where c.id_agente is not null))[1] as id_agente_chamada,
                       count(*) over ()::int as total_linhas
                from agentesia_chamadas_ia c
                where {_FILTRO_PERIODO} and c.id_lead is not null
                  and ($3::uuid is null or c.id_agente = $3::uuid)
                group by c.id_lead)
            select b.id_lead, b.valor_brl, b.tokens, b.chamadas, b.turnos, b.primeiro_em, b.ultimo_em, b.total_linhas,
                   ct.nome as contato, ct.telefone_normalizado as telefone, ca.numero_normalizado as canal,
                   coalesce(a.nome, 'Agente removido') as agente, coalesce(b.id_agente_chamada, l.id_agente) as id_agente,
                   (select count(*)::int from agentesia_mensagens m where m.id_lead = b.id_lead
                     and m.enviada_em >= now() - make_interval(hours => $2)) as mensagens,
                   b.id_lead = any($6::uuid[]) as contrato_assinado
            from base b
            join agentesia_leads l on l.id = b.id_lead and l.id_escritorio = $1::uuid and not {lead_da_lawchat('l')}
            left join agentesia_contatos ct on ct.id = l.id_contato
            left join agentesia_canais ca on ca.id = l.id_canal
            left join agentesia_agentes a on a.id = coalesce(b.id_agente_chamada, l.id_agente)
            order by {ordenar} limit $4 offset $5""", esc, horas, id_agente, limite, deslocamento, assinados))
    total = linhas[0]["total_linhas"] if linhas else 0
    for l in linhas:
        l.pop("total_linhas", None)
        l["telefone"] = mascarar_telefone(l.get("telefone"))
        l["canal"] = mascarar_telefone(l.get("canal"))
    return {"dias": horas // 24, "ordem": ordem, "total": total, "conversas": linhas}


async def _extrato(pool: Any, id_escritorio: str, limite: int, admin: bool, tipos: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    linhas = _linhas(await pool.fetch(
        """select m.id, m.tipo, m.valor_brl::float8 as valor_brl, m.parte_saldo::float8 as parte_saldo,
                  m.parte_bonus::float8 as parte_bonus, m.saldo_depois::float8 as saldo_depois,
                  m.bonus_depois::float8 as bonus_depois, m.motivo, m.detalhe, m.criado_em, u.nome as usuario
           from agentesia_carteira_movimentos m left join agentesia_usuarios u on u.id = m.id_usuario
           where m.id_escritorio = $1::uuid and ($3::text[] is null or m.tipo = any($3::text[]))
           order by m.criado_em desc limit $2""", id_escritorio, limite, list(tipos) if tipos else None))
    for l in linhas:
        l["nome_tipo"] = NOMES_TIPO.get(l["tipo"], l["tipo"])
        detalhe = l.get("detalhe") or {}
        if isinstance(detalhe, str):
            detalhe = json.loads(detalhe or "{}")
        if not admin:                                    # o cliente não vê o custo real em US$ nem em R$
            detalhe = {k: v for k, v in detalhe.items() if k not in ("custo_usd", "custo_brl_real")}
        l["detalhe"] = detalhe
    return linhas


@api.get("/carteira/extrato")
async def extrato_da_carteira(pedido: Request, limite: int = 100, ctx: Contexto = CREDITOS) -> list[dict[str, Any]]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    return await _extrato(pool, ctx.escritorio(), max(1, min(int(limite), 500)), admin=False)


@api.get("/carteira/recargas")
async def recargas_do_escritorio(pedido: Request, ctx: Contexto = CREDITOS) -> list[dict[str, Any]]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    return _linhas(await pool.fetch(
        """select r.id, r.valor_brl::float8 as valor_brl, r.situacao, r.gateway, r.metodo, r.url_pagamento,
                  r.pix_copia_cola, r.vencimento, r.paga_em, r.criado_em, r.observacao, u.nome as pedido_por,
                  (m.saldo_depois + m.bonus_depois)::float8 as saldo_depois_brl
           from agentesia_recargas r left join agentesia_usuarios u on u.id = r.pedido_por
           left join agentesia_carteira_movimentos m on m.id = r.id_movimento
           where r.id_escritorio = $1::uuid order by r.criado_em desc limit 100""", ctx.escritorio()))


class PedidoRecarga(BaseModel):
    valor_brl: float = Field(gt=0, le=100000)
    observacao: str | None = Field(default=None, max_length=500)


_CAMPOS_CARTEIRA = ("modo", "plano", "markup", "saldo_brl", "bonus_brl", "disponivel_brl", "bloqueado")


def _resumo_carteira(_a: dict[str, Any], r: Any) -> dict[str, Any]:
    carteira = (r or {}).get("carteira", r) if isinstance(r, dict) else {}
    return {k: carteira.get(k) for k in _CAMPOS_CARTEIRA if k in carteira}


@api.post("/carteira/recargas")
@registrado("cobranca.recarga_pedida", "Recarga pedida pelo cliente", referencia=lambda a: f"R$ {a['dados'].valor_brl:.2f}",
            payload=lambda a: a["dados"],
            resultado=lambda _a, r: {k: (r or {}).get(k) for k in ("id", "valor_brl", "situacao", "gateway", "repetida")})
async def pedir_recarga(dados: PedidoRecarga, pedido: Request, ctx: Contexto = CREDITOS) -> dict[str, Any]:
    """Pede a recarga: fica pendente e a LawChat é avisada (central de avisos). O crédito só entra quando a recarga
    for confirmada (manual pelo admin, ou webhook do gateway quando estiver ligado)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    id_escritorio = ctx.escritorio()
    valor = round(dados.valor_brl, 2)
    repetida = _linha(await pool.fetchrow(
        """select id, valor_brl::float8 as valor_brl, situacao, criado_em from agentesia_recargas
           where id_escritorio = $1::uuid and situacao = 'pendente' and valor_brl = $2 and criado_em > now() - interval '10 minutes'
           order by criado_em desc limit 1""", id_escritorio, valor))
    if repetida:                                        # clique duplo: não cria outro pedido nem outro aviso
        return {**repetida, "repetida": True}
    gw = gateways.gateway()
    escritorio = _linha(await pool.fetchrow("select id, nome from agentesia_escritorios where id = $1::uuid", id_escritorio)) or {}
    try:
        cob = await gw.criar_cobranca({"valor_brl": valor}, escritorio)
    except NotImplementedError:
        gw = gateways.GatewayManual()
        cob = await gw.criar_cobranca({"valor_brl": valor}, escritorio)
    recarga = _linha(await pool.fetchrow(
        """insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, id_externo, url_pagamento,
                                           pix_copia_cola, pix_qr_base64, vencimento, pedido_por, observacao, detalhe)
           values ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10::uuid, $11, $12::jsonb)
           returning id, valor_brl::float8 as valor_brl, situacao, gateway, metodo, url_pagamento, pix_copia_cola,
                     vencimento, criado_em""",
        id_escritorio, valor, gw.nome, cob.metodo, cob.id_externo, cob.url_pagamento, cob.pix_copia_cola,
        cob.pix_qr_base64, cob.vencimento, ctx.id_usuario, dados.observacao, json.dumps(cob.detalhe, ensure_ascii=False)))
    carteira = await _carteira(pool, id_escritorio)
    texto = (f"Pedido de recarga de R$ {valor:.2f} por {ctx.usuario.get('nome') or 'gestor'}. Disponível agora: "
             f"R$ {carteira['disponivel_brl']:.2f}{' (IA pausada por saldo)' if carteira['bloqueado'] else ''}."
             + (f" Obs.: {dados.observacao}" if dados.observacao else ""))
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
           values ($1::uuid, 'pedido_recarga', 'aviso', 'lawchat', $2, $3::jsonb)""",
        id_escritorio, texto, json.dumps({"id_recarga": str(recarga["id"]), "valor_brl": valor}))
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio,
                                            tabela="agentesia_recargas", id_registro=str(recarga["id"]),
                                            acao="pediu_recarga", resumo=f"Pediu recarga de R$ {valor:.2f}")
    return recarga


@api.post("/carteira/recargas/{id_recarga}/cancelar")
@registrado("cobranca.recarga_cancelada", "Recarga cancelada pelo cliente", referencia=lambda a: a["id_recarga"])
async def cancelar_recarga_do_cliente(id_recarga: str, pedido: Request, ctx: Contexto = CREDITOS) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    feita = await pool.fetchval(
        """update agentesia_recargas set situacao = 'cancelada', encerrada_em = now()
           where id = $1::uuid and id_escritorio = $2::uuid and situacao = 'pendente' returning id""", id_recarga, ctx.escritorio())
    if not feita:
        raise HTTPException(404, "Pedido de recarga pendente não encontrado.")
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                            tabela="agentesia_recargas", id_registro=id_recarga, acao="cancelou_recarga",
                                            resumo="Cancelou um pedido de recarga")
    return {"situacao": "cancelada"}


# ============================================================================ admin: cotação e markup
class ConfigCobranca(BaseModel):
    cotacao_usd_brl: float
    markup: float | None = None
    markup_percentual: float | None = None
    motivo: str | None = Field(default=None, max_length=300)


async def _vigente(pool: Any) -> dict[str, Any]:
    linha = _linha(await pool.fetchrow(
        "select cotacao_usd_brl::float8 as cotacao_usd_brl, markup::float8 as markup, vigente_desde from agentesia_cobranca_vigente()"))
    return linha or {"cotacao_usd_brl": cobranca.COTACAO_PADRAO, "markup": cobranca.MARKUP_PADRAO, "vigente_desde": None}


@api.get("/admin/cobranca/config")
async def ver_config(pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    historico = _linhas(await pool.fetch(
        """select c.id, c.cotacao_usd_brl::float8 as cotacao_usd_brl, c.markup::float8 as markup, c.vigente_desde, c.motivo,
                  c.criado_em, u.nome as usuario
           from agentesia_cobranca_config c left join agentesia_usuarios u on u.id = c.id_usuario
           order by c.vigente_desde desc, c.criado_em desc limit 50"""))
    vigente = await _vigente(pool)
    return {"vigente": {**vigente, "markup_percentual": round((vigente["markup"] - 1) * 100, 2)}, "historico": historico}


@api.post("/admin/cobranca/config")
@registrado("cobranca.config_alterada", "Cotação e markup alterados", payload=lambda a: a["dados"],
            resultado=lambda _a, r: (r or {}).get("vigente"), escritorio=None)
async def mudar_config(dados: ConfigCobranca, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Nova cotação/markup (vale para as chamadas a partir de agora; as já gravadas guardam os delas)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    try:
        cotacao = cobranca.validar_cotacao(dados.cotacao_usd_brl)
        markup = cobranca.markup_de(dados.markup, dados.markup_percentual)
    except ValueError as erro:
        raise HTTPException(400, str(erro)) from erro
    antes = await _vigente(pool)
    await pool.execute(
        "insert into agentesia_cobranca_config (cotacao_usd_brl, markup, motivo, id_usuario) values ($1, $2, $3, $4::uuid)",
        cotacao, markup, dados.motivo, ctx.id_usuario)
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_cobranca_config", id_registro=None, acao="alterou",
        resumo=f"Cotação R$ {cotacao:.4f} por US$ e markup {markup:.4f}x", antes=antes,
        depois={"cotacao_usd_brl": cotacao, "markup": markup, "motivo": dados.motivo})
    return await ver_config(pedido, ctx)


# ============================================================================ plano da conta (liberação na tela)
@api.get("/plano")
async def plano_da_conta(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Plano do escritório e a escada de planos, para a Biblioteca mostrar o que está liberado. plano = None: conta sem
    plano (tudo liberado). A trava de verdade é no servidor (cobranca.motivo_bloqueio_produto)."""
    pool = _pool(pedido)
    if not await cobranca.tem_cobranca(pool):
        return {"plano": None, "planos": []}
    plano = await cobranca.plano_da_conta(pool, ctx.escritorio())
    planos = []
    if plano is not None:
        planos = _linhas(await pool.fetch("select codigo, nome, ordem from agentesia_planos where ativo or codigo = $1 order by ordem",
                                          plano["codigo"]))
    return {"plano": plano, "planos": planos}


# ============================================================================ admin: planos
class Plano(BaseModel):
    codigo: str = Field(pattern=r"^[a-z0-9_-]{2,40}$")
    nome: str = Field(min_length=2, max_length=80)
    descricao: str | None = None
    preco_mensal_brl: float = Field(ge=0, le=1_000_000)
    bonus_mensal_brl: float = Field(ge=0, le=1_000_000)
    bonus_acumula: bool = False
    ativo: bool = True
    ordem: int = 0
    preco_anual_brl: float | None = Field(default=None, ge=0, le=10_000_000)
    sob_proposta: bool = False
    usuarios: int = Field(default=1, ge=0, le=9999)
    canais_whatsapp: int = Field(default=1, ge=0, le=9999)
    canais_instagram: int = Field(default=0, ge=0, le=9999)
    cria_agentes: bool = False
    ia_inclusa: bool = False
    selo: str | None = Field(default=None, max_length=8)
    icone: str | None = Field(default=None, max_length=20)
    midia: bool = False                       # libera o roteiro de gravação dos produtos de mídia (migração 019)


class AlterarPlano(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=80)
    descricao: str | None = None
    preco_mensal_brl: float | None = Field(default=None, ge=0, le=1_000_000)
    bonus_mensal_brl: float | None = Field(default=None, ge=0, le=1_000_000)
    bonus_acumula: bool | None = None
    ativo: bool | None = None
    ordem: int | None = None
    preco_anual_brl: float | None = Field(default=None, ge=0, le=10_000_000)
    limpar_preco_anual: bool = False          # volta para "12 meses com desconto" (preco_anual_brl = null)
    sob_proposta: bool | None = None
    usuarios: int | None = Field(default=None, ge=0, le=9999)
    canais_whatsapp: int | None = Field(default=None, ge=0, le=9999)
    canais_instagram: int | None = Field(default=None, ge=0, le=9999)
    cria_agentes: bool | None = None
    ia_inclusa: bool | None = None
    selo: str | None = Field(default=None, max_length=8)
    icone: str | None = Field(default=None, max_length=20)
    midia: bool | None = None


_RECURSOS_PLANO = ("preco_anual_brl", "sob_proposta", "usuarios", "canais_whatsapp", "canais_instagram", "cria_agentes",
                   "ia_inclusa", "selo", "icone")

_COLUNAS_PLANO_017 = """, preco_anual_brl::float8 as preco_anual_brl, sob_proposta, usuarios, canais_whatsapp, canais_instagram,
                    cria_agentes, ia_inclusa, selo, icone"""


async def _tem_017(pool: Any) -> bool:
    return bool(await pool.fetchval(
        "select 1 from information_schema.columns where table_schema = 'public' and table_name = 'agentesia_planos'"
        " and column_name = 'cria_agentes'"))


async def _tem_019(pool: Any) -> bool:
    """A 019 trouxe agentesia_planos.midia (o plano libera o roteiro de gravação; a biblioteca de mídia é de todos)."""
    return bool(await pool.fetchval(
        "select 1 from information_schema.columns where table_schema = 'public' and table_name = 'agentesia_planos'"
        " and column_name = 'midia'"))


async def _colunas_do_plano(pool: Any) -> tuple[str, bool, bool]:
    """(colunas do select/returning, tem 017, tem 019): o que o banco tiver."""
    tem17, tem19 = await _tem_017(pool), await _tem_019(pool)
    return f"{_COLUNAS_PLANO}{_COLUNAS_PLANO_017 if tem17 else ''}{', midia' if tem19 else ''}", tem17, tem19


async def _exigir_017(pool: Any) -> None:
    if not await _tem_017(pool):
        raise HTTPException(503, "Recursos dos planos ainda não instalados no banco (migração 017).")


_COLUNAS_PLANO = """id, codigo, nome, descricao, preco_mensal_brl::float8 as preco_mensal_brl,
                    bonus_mensal_brl::float8 as bonus_mensal_brl, bonus_acumula, ativo, ordem, criado_em, atualizado_em,
                    (select count(*)::int from agentesia_carteiras c where c.id_plano = agentesia_planos.id) as escritorios"""


@api.get("/admin/planos")
async def listar_planos(pedido: Request, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    cols, _tem17, _tem19 = await _colunas_do_plano(pool)
    return _linhas(await pool.fetch(f"select {cols} from agentesia_planos order by ordem, nome"))


@api.post("/admin/planos")
@registrado("cobranca.plano_criado", "Plano criado", referencia=lambda a: getattr(a["dados"], "nome", None),
            payload=lambda a: a["dados"], resultado=lambda _a, r: r, escritorio=None)
async def criar_plano(dados: Plano, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    if await pool.fetchval("select 1 from agentesia_planos where codigo = $1", dados.codigo):
        raise HTTPException(409, "Já existe um plano com esse código.")
    cols, tem17, tem19 = await _colunas_do_plano(pool)
    valores = dados.model_dump()
    valores["nome"] = dados.nome.strip()
    colunas = ["codigo", "nome", "descricao", "preco_mensal_brl", "bonus_mensal_brl", "bonus_acumula", "ativo", "ordem"]
    if tem17:
        colunas += list(_RECURSOS_PLANO)
    if tem19:
        colunas.append("midia")
    marcas = ", ".join(f"${i}" for i in range(1, len(colunas) + 1))
    plano = _linha(await pool.fetchrow(
        f"insert into agentesia_planos ({', '.join(colunas)}) values ({marcas}) "
        f"returning {cols}", *[valores[c] for c in colunas]))
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_planos",
                                            id_registro=str(plano["id"]), acao="criou", resumo=f"Plano {dados.nome} criado",
                                            depois=dados.model_dump())
    return plano


@api.patch("/admin/planos/{id_plano}")
@registrado("cobranca.plano_alterado", "Plano alterado", referencia=lambda a: a["id_plano"],
            payload=lambda a: a["dados"].model_dump(exclude_none=True), resultado=lambda _a, r: r, escritorio=None)
async def alterar_plano(id_plano: str, dados: AlterarPlano, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Mudar o bônus vale a partir do mês seguinte (o bônus do mês já creditado não muda)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    cols, tem17, tem19 = await _colunas_do_plano(pool)
    antes = _linha(await pool.fetchrow(f"select {cols} from agentesia_planos where id = $1::uuid", id_plano))
    if not antes:
        raise HTTPException(404, "Plano não encontrado.")
    bruto = dados.model_dump()
    limpar_anual = bruto.pop("limpar_preco_anual")
    mudancas = {k: v for k, v in bruto.items()
                if v is not None and (tem17 or k not in _RECURSOS_PLANO) and (tem19 or k != "midia")}
    for k in ("selo", "icone"):
        if k in mudancas:
            mudancas[k] = mudancas[k] or None
    if "descricao" in dados.model_fields_set:          # campo apagado na tela vem null: antes a descrição antiga ficava
        mudancas["descricao"] = dados.descricao or None
    if limpar_anual and tem17:
        mudancas["preco_anual_brl"] = None
    if not mudancas:
        return antes
    sets = ", ".join(f"{k} = ${i}" for i, k in enumerate(mudancas, 2))
    plano = _linha(await pool.fetchrow(
        f"update agentesia_planos set {sets}, atualizado_em = now() where id = $1::uuid returning {cols}",
        id_plano, *mudancas.values()))
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_planos",
                                            id_registro=id_plano, acao="alterou", resumo=f"Plano {plano['nome']} alterado",
                                            antes={k: antes.get(k) for k in mudancas}, depois=mudancas)
    return plano


@api.delete("/admin/planos/{id_plano}")
async def excluir_plano(id_plano: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Só exclui plano que nenhum escritório usa (senão: desative)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    plano = _linha(await pool.fetchrow(f"select {_COLUNAS_PLANO} from agentesia_planos where id = $1::uuid", id_plano))
    if not plano:
        raise HTTPException(404, "Plano não encontrado.")
    if plano["escritorios"]:
        raise HTTPException(409, f"{plano['escritorios']} escritório(s) usam este plano. Desative em vez de excluir.")
    await pool.execute("delete from agentesia_planos where id = $1::uuid", id_plano)
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_planos",
                                            id_registro=id_plano, acao="apagou", resumo=f"Plano {plano['nome']} excluído",
                                            antes={k: plano.get(k) for k in ("codigo", "nome", "preco_mensal_brl")})
    return {"ok": True}


# ============================================================================ admin: adicionais (sempre mensais)
class Adicional(BaseModel):
    codigo: str = Field(pattern=r"^[a-z0-9_-]{2,40}$")
    nome: str = Field(min_length=2, max_length=80)
    descricao: str | None = None
    preco_mensal_brl: float = Field(ge=0, le=1_000_000)
    icone: str | None = Field(default=None, max_length=20)
    ativo: bool = True
    ordem: int = 0


class AlterarAdicional(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=80)
    descricao: str | None = None
    preco_mensal_brl: float | None = Field(default=None, ge=0, le=1_000_000)
    icone: str | None = Field(default=None, max_length=20)
    ativo: bool | None = None
    ordem: int | None = None


_COLUNAS_ADICIONAL = ("id, codigo, nome, descricao, preco_mensal_brl::float8 as preco_mensal_brl, icone, ativo, ordem, "
                      "criado_em, atualizado_em")


@api.get("/admin/adicionais")
async def listar_adicionais(pedido: Request, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    pool = _pool(pedido)
    if not await _tem_017(pool):
        return []
    return _linhas(await pool.fetch(f"select {_COLUNAS_ADICIONAL} from agentesia_adicionais order by ordem, nome"))


@api.post("/admin/adicionais")
async def criar_adicional(dados: Adicional, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_017(pool)
    if await pool.fetchval("select 1 from agentesia_adicionais where codigo = $1", dados.codigo):
        raise HTTPException(409, "Já existe um adicional com esse código.")
    item = _linha(await pool.fetchrow(
        f"""insert into agentesia_adicionais (codigo, nome, descricao, preco_mensal_brl, icone, ativo, ordem)
            values ($1, $2, $3, $4, $5, $6, $7) returning {_COLUNAS_ADICIONAL}""",
        dados.codigo, dados.nome.strip(), dados.descricao, dados.preco_mensal_brl, dados.icone, dados.ativo, dados.ordem))
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_adicionais",
                                            id_registro=str(item["id"]), acao="criou", resumo=f"Adicional {dados.nome} criado",
                                            depois=dados.model_dump())
    return item


@api.patch("/admin/adicionais/{id_adicional}")
async def alterar_adicional(id_adicional: str, dados: AlterarAdicional, pedido: Request,
                            ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_017(pool)
    antes = _linha(await pool.fetchrow(f"select {_COLUNAS_ADICIONAL} from agentesia_adicionais where id = $1::uuid", id_adicional))
    if not antes:
        raise HTTPException(404, "Adicional não encontrado.")
    mudancas = {k: v for k, v in dados.model_dump().items() if v is not None}
    mudancas |= {k: getattr(dados, k) or None for k in ("descricao", "icone") if k in dados.model_fields_set}   # apagar vale
    if not mudancas:
        return antes
    sets = ", ".join(f"{k} = ${i}" for i, k in enumerate(mudancas, 2))
    item = _linha(await pool.fetchrow(
        f"update agentesia_adicionais set {sets}, atualizado_em = now() where id = $1::uuid returning {_COLUNAS_ADICIONAL}",
        id_adicional, *mudancas.values()))
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_adicionais",
                                            id_registro=id_adicional, acao="alterou", resumo=f"Adicional {item['nome']} alterado",
                                            antes={k: antes.get(k) for k in mudancas}, depois=mudancas)
    return item


@api.delete("/admin/adicionais/{id_adicional}")
async def excluir_adicional(id_adicional: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_017(pool)
    item = _linha(await pool.fetchrow(f"select {_COLUNAS_ADICIONAL} from agentesia_adicionais where id = $1::uuid", id_adicional))
    if not item:
        raise HTTPException(404, "Adicional não encontrado.")
    await pool.execute("delete from agentesia_adicionais where id = $1::uuid", id_adicional)
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_adicionais",
                                            id_registro=id_adicional, acao="apagou", resumo=f"Adicional {item['nome']} excluído",
                                            antes={"codigo": item["codigo"], "nome": item["nome"]})
    return {"ok": True}


# ============================================================================ admin: carteiras
@api.get("/admin/carteiras")
async def listar_carteiras(pedido: Request, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    """Todos os escritórios: saldo, bônus, plano, modo, pausa e o mês (custo real × cobrado)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    return _linhas(await pool.fetch(
        f"""select e.id as id_escritorio, e.nome, coalesce(c.modo, 'so_registrar') as modo,
                   coalesce(c.saldo_brl, 0)::float8 as saldo_brl, coalesce(c.bonus_brl, 0)::float8 as bonus_brl,
                   -- 14/12 (dono: "o saldo está errado"): o saldo de verdade é recargas + bônus - consumo ainda não lançado,
                   -- o mesmo que o cliente vê em Créditos e que pausa a IA. As telas mostravam só o saldo_brl (sem o bônus).
                   round((coalesce(c.saldo_brl, 0) + coalesce(c.bonus_brl, 0)
                          - pe.pendente)::numeric, 2)::float8 as disponivel_brl,
                   coalesce(c.bonus_do_mes_brl, 0)::float8 as bonus_do_mes_brl, coalesce(c.pausado_por_saldo, false) as pausado_por_saldo,
                   c.pausado_em, c.markup::float8 as markup, c.id_plano, p.nome as plano,
                   pe.pendente::float8 as pendente_brl, m.custo_usd, m.custo_brl_real, m.cobrado_brl,
                   (select count(*)::int from agentesia_recargas r where r.id_escritorio = e.id and r.situacao = 'pendente') as recargas_pendentes,
                   coalesce((e.config->>'saldo_infinito')::boolean, false) as infinito,
                   e.situacao, coalesce(nullif(e.dados_helena->'conta'->>'foto', ''), nullif(e.config->'dados_escritorio'->>'logo', '')) as foto, coalesce(c.markup, (select markup from agentesia_cobranca_config where vigente_desde <= now()
                                                     order by vigente_desde desc, criado_em desc limit 1), 1)::float8 as markup_efetivo,
                   t.recarregado_brl, t.recargas, t.ultima_recarga_em, t.bonus_total_brl, t.gasto_total_brl,
                   m.custo_real_total_brl,
                   -- 15/12: Law IA · Analista de conversa (perguntas da equipe), separado do atendimento
                   m.analista_total_brl
            from agentesia_escritorios e
            left join agentesia_carteiras c on c.id_escritorio = e.id
            left join agentesia_planos p on p.id = c.id_plano
            -- 13/12 (dono, Financeiro): o que cada conta já recarregou, ganhou de bônus e gastou desde o início (livro).
            left join lateral (select coalesce(sum(mv.valor_brl) filter (where mv.tipo = 'recarga'), 0)::float8 as recarregado_brl,
                                      count(*) filter (where mv.tipo = 'recarga')::int as recargas,
                                      max(mv.criado_em) filter (where mv.tipo = 'recarga') as ultima_recarga_em,
                                      coalesce(sum(mv.valor_brl) filter (where mv.tipo in ('bonus_plano', 'bonus_manual')), 0)::float8 as bonus_total_brl,
                                      coalesce(-sum(mv.valor_brl) filter (where mv.tipo = 'consumo'), 0)::float8 as gasto_total_brl
                                 from agentesia_carteira_movimentos mv where mv.id_escritorio = e.id) t on true
            -- 20/12: as chamadas de IA de cada conta lidas uma vez só (o mês, o total e o analista eram três leituras da
            -- tabela inteira por conta, em toda abertura de Contas e do Financeiro). O pendente usa o índice dele.
            left join lateral (select coalesce(sum(ch.custo_brl), 0) as pendente from agentesia_chamadas_ia ch
                                where ch.id_escritorio = e.id and ch.cobranca = 'pendente') pe on true
            left join lateral (select coalesce(sum(ch.custo_usd) filter (where ch.criado_em >= {_inicio_mes_sql()}), 0)::float8 as custo_usd,
                                      coalesce(sum(ch.custo_brl_real) filter (where ch.criado_em >= {_inicio_mes_sql()}), 0)::float8 as custo_brl_real,
                                      coalesce(sum(ch.custo_brl) filter (where ch.criado_em >= {_inicio_mes_sql()}), 0)::float8 as cobrado_brl,
                                      coalesce(sum(ch.custo_brl_real), 0)::float8 as custo_real_total_brl,
                                      coalesce(sum(ch.custo_brl) filter (where ch.papel = 'analista_conversa'), 0)::float8 as analista_total_brl
                                 from agentesia_chamadas_ia ch
                                where ch.id_escritorio = e.id and ch.cobranca <> 'isenta') m on true
            order by e.nome"""))


class AlterarCarteira(BaseModel):
    id_plano: str | None = None
    tirar_plano: bool = False
    modo: str | None = None
    markup: float | None = None
    markup_percentual: float | None = None
    usar_markup_global: bool = False
    saldo_infinito: bool | None = None      # ∞: sem saldo, sem recarga, sem pausa; o cliente não vê créditos (21/12)
    perdoar_negativo: bool = False          # ao ligar o pré-pago: zera o saldo negativo do período "só registrar"


@api.get("/admin/carteiras/{id_escritorio}")
async def ver_carteira_admin(id_escritorio: str, pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    carteira = await _carteira(pool, id_escritorio)
    conferencia = _linha(await pool.fetchrow(
        """select diferenca::float8 as diferenca, movimentos::int as movimentos from agentesia_v_carteira_conferencia
           where id_escritorio = $1::uuid""", id_escritorio)) or {"diferenca": 0.0, "movimentos": 0}
    return {**carteira, "conferencia": conferencia, "extrato": await _extrato(pool, id_escritorio, 200, admin=True),
            # Recargas, bônus e ajustes à parte: o consumo sai de minuto em minuto, e numa conta em uso os 200 últimos
            # movimentos são só ele (o detalhe da conta dizia "Nenhuma recarga ou bônus ainda").
            "entradas": await _extrato(pool, id_escritorio, 12, admin=True,
                                       tipos=("recarga", "bonus_plano", "bonus_manual", "ajuste")),
            "analista": await gasto_do_analista(pool, id_escritorio)}


PAPEL_ANALISTA = "analista_conversa"


async def gasto_do_analista(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """Law IA · Analista de conversa (dono, 15/12): o que a conta gastou com as perguntas da equipe, no mês e no total
    (cobrado e custo real), com perguntas e tokens. Só chamadas cobradas (a isenta, de número da LawChat, fica de fora)."""
    linha = _linha(await pool.fetchrow(
        f"""select coalesce(sum(c.custo_brl) filter (where c.criado_em >= {_inicio_mes_sql()}), 0)::float8 as mes_brl,
                   coalesce(sum(c.custo_brl), 0)::float8 as total_brl,
                   coalesce(sum(c.custo_brl_real), 0)::float8 as custo_real_total_brl,
                   count(*) filter (where c.sucesso and c.criado_em >= {_inicio_mes_sql()})::int as perguntas_mes,
                   count(*) filter (where c.sucesso)::int as perguntas,
                   coalesce(sum(c.tokens_entrada + c.tokens_saida), 0)::bigint as tokens,
                   max(c.criado_em) as ultima_em
            from agentesia_chamadas_ia c
            where c.id_escritorio = $1::uuid and c.papel = $2 and c.cobranca <> 'isenta'""", id_escritorio, PAPEL_ANALISTA))
    return linha or {"mes_brl": 0.0, "total_brl": 0.0, "custo_real_total_brl": 0.0, "perguntas_mes": 0, "perguntas": 0,
                     "tokens": 0, "ultima_em": None}


@api.patch("/admin/carteiras/{id_escritorio}")
@registrado("cobranca.carteira_alterada", "Plano e cobrança da conta alterados", referencia=lambda a: a["id_escritorio"],
            payload=lambda a: a["dados"].model_dump(exclude_defaults=True), resultado=_resumo_carteira)
async def alterar_carteira(id_escritorio: str, dados: AlterarCarteira, pedido: Request,
                           ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    if not await pool.fetchval("select 1 from agentesia_escritorios where id = $1::uuid", id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    if dados.modo is not None and dados.modo not in cobranca.MODOS:
        raise HTTPException(400, "Modo: pre_pago ou so_registrar.")
    markup = None
    if dados.markup is not None or dados.markup_percentual is not None:
        try:
            markup = cobranca.markup_de(dados.markup, dados.markup_percentual)
        except ValueError as erro:
            raise HTTPException(400, str(erro)) from erro
    if dados.id_plano and not await pool.fetchval("select 1 from agentesia_planos where id = $1::uuid and ativo", dados.id_plano):
        raise HTTPException(400, "Plano não encontrado ou inativo.")
    antes = await _carteira(pool, id_escritorio)
    resumo: list[str] = []
    async with pool.acquire() as conexao, conexao.transaction():
        await conexao.execute("insert into agentesia_carteiras (id_escritorio) values ($1::uuid) on conflict do nothing",
                              id_escritorio)
        if dados.id_plano or dados.tirar_plano:
            await conexao.execute("update agentesia_carteiras set id_plano = $2::uuid where id_escritorio = $1::uuid",
                                  id_escritorio, None if dados.tirar_plano else dados.id_plano)
            resumo.append("sem plano" if dados.tirar_plano else "plano trocado")
        if markup is not None or dados.usar_markup_global:
            await conexao.execute("update agentesia_carteiras set markup = $2 where id_escritorio = $1::uuid",
                                  id_escritorio, None if dados.usar_markup_global else markup)
            resumo.append("markup global" if dados.usar_markup_global else f"markup próprio {markup:.4f}x")
        if dados.perdoar_negativo:
            saldo = await conexao.fetchval("select saldo_brl from agentesia_carteiras where id_escritorio = $1::uuid", id_escritorio)
            if saldo is not None and saldo < 0:
                await cobranca.lancar(conexao, id_escritorio, "ajuste", float(-saldo), id_usuario=ctx.id_usuario,
                                      motivo="Consumo do período 'só registrar' perdoado ao ligar o pré-pago")
                resumo.append(f"perdoado R$ {float(-saldo):.2f} negativo")
        if dados.modo:
            await conexao.execute("update agentesia_carteiras set modo = $2 where id_escritorio = $1::uuid", id_escritorio, dados.modo)
            resumo.append(f"modo {dados.modo}")
        if dados.saldo_infinito is not None:
            await conexao.execute(
                """update agentesia_escritorios set atualizado_em = now(),
                          config = case when $2 then coalesce(config, '{}'::jsonb) || '{"saldo_infinito": true}'::jsonb
                                        else coalesce(config, '{}'::jsonb) - 'saldo_infinito' end
                    where id = $1::uuid""", id_escritorio, dados.saldo_infinito)
            resumo.append("saldo infinito ligado" if dados.saldo_infinito else "saldo infinito desligado")
    if dados.id_plano:
        await cobranca.renovar_bonus(pool, id_escritorio=id_escritorio)     # bônus do mês na hora, se ainda não teve
    cobranca.esquecer(id_escritorio)
    depois = await _carteira(pool, id_escritorio)
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_carteiras", id_registro=id_escritorio,
        acao="alterou", resumo="Carteira: " + (", ".join(resumo) or "sem mudança"),
        antes={k: antes.get(k) for k in ("modo", "plano", "markup", "saldo_brl", "infinito")},
        depois={k: depois.get(k) for k in ("modo", "plano", "markup", "saldo_brl", "infinito")})
    return depois


class Lancamento(BaseModel):
    tipo: str
    valor_brl: float
    motivo: str = Field(min_length=3, max_length=300)


@api.post("/admin/carteiras/{id_escritorio}/lancamentos")
@registrado(lambda a: "cobranca.creditos_lancados" if a["dados"].tipo != "ajuste" else "cobranca.ajuste_lancado",
            lambda a: {"bonus_manual": "Créditos (bônus) lançados", "recarga": "Recarga lançada à mão"}.get(a["dados"].tipo, "Ajuste na carteira"),
            referencia=lambda a: f"R$ {a['dados'].valor_brl:.2f}", payload=lambda a: a["dados"], resultado=_resumo_carteira)
async def lancar_na_carteira(id_escritorio: str, dados: Lancamento, pedido: Request,
                             ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Crédito/bônus/ajuste à mão, sempre com motivo. bonus_manual e recarga entram no saldo (não expiram)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    if dados.tipo not in cobranca.TIPOS_MANUAIS:
        raise HTTPException(400, "Tipo: bonus_manual, recarga ou ajuste.")
    valor = round(dados.valor_brl, 2)
    if valor == 0 or abs(valor) > 100000 or (dados.tipo != "ajuste" and valor < 0):
        raise HTTPException(400, "Valor inválido (crédito positivo; só o ajuste pode ser negativo).")
    if not await pool.fetchval("select 1 from agentesia_escritorios where id = $1::uuid", id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    movimento = await cobranca.lancar(pool, id_escritorio, dados.tipo, valor, motivo=dados.motivo.strip(),
                                      id_usuario=ctx.id_usuario)
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_carteira_movimentos",
        id_registro=str(movimento["id"]) if movimento else None, acao="lancou",
        resumo=f"{NOMES_TIPO[dados.tipo]} de R$ {valor:.2f}: {dados.motivo.strip()}", depois=dados.model_dump())
    return {"movimento": movimento, "carteira": await _carteira(pool, id_escritorio)}


# ============================================================================ admin: recargas
@api.get("/admin/recargas")
async def listar_recargas(pedido: Request, situacao: str | None = None, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    return _linhas(await pool.fetch(
        """select r.id, r.id_escritorio, e.nome as escritorio, r.valor_brl::float8 as valor_brl, r.situacao, r.gateway,
                  r.metodo, r.id_externo, r.vencimento, r.paga_em, r.criado_em, r.observacao, u.nome as pedido_por,
                  c.nome as confirmada_por
           from agentesia_recargas r join agentesia_escritorios e on e.id = r.id_escritorio
           left join agentesia_usuarios u on u.id = r.pedido_por left join agentesia_usuarios c on c.id = r.confirmada_por
           where ($1::text is null or r.situacao = $1) order by (r.situacao = 'pendente') desc, r.criado_em desc limit 300""",
        situacao))


@api.get("/admin/recargas/historico")
async def historico_recargas(pedido: Request, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    """13/12 (dono, Financeiro › Recargas): todo dinheiro que entrou como recarga, de todas as contas. Pedidos do
    Asaas/manuais (qualquer situação) e créditos de recarga lançados à mão no livro. Bônus NÃO é recarga e não entra."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    return _linhas(await pool.fetch(
        """select * from (
             select r.id, r.id_escritorio, e.nome as escritorio, coalesce(nullif(e.dados_helena->'conta'->>'foto', ''), nullif(e.config->'dados_escritorio'->>'logo', '')) as foto, r.valor_brl::float8 as valor_brl, r.situacao,
                    r.gateway as origem, r.metodo, coalesce(r.paga_em, r.criado_em) as data, r.criado_em, r.paga_em,
                    r.observacao as motivo
               from agentesia_recargas r join agentesia_escritorios e on e.id = r.id_escritorio
             union all
             select m.id, m.id_escritorio, e.nome, coalesce(nullif(e.dados_helena->'conta'->>'foto', ''), nullif(e.config->'dados_escritorio'->>'logo', '')), m.valor_brl::float8, 'paga', 'manual', 'lançamento', m.criado_em,
                    m.criado_em, m.criado_em, m.motivo
               from agentesia_carteira_movimentos m join agentesia_escritorios e on e.id = m.id_escritorio
              where m.tipo = 'recarga' and m.id_recarga is null
           ) x order by data desc limit 1000"""))


@api.get("/admin/faturamento")
async def faturamento(pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """13/12 (dono): quanto entra por mês pelos planos (cada conta ativa × preço mensal do plano), com as recargas e
    o consumo de IA do mês ao lado. Diamante é sob proposta (sem valor no catálogo) e aparece à parte."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    contas = _linhas(await pool.fetch(
        f"""select e.id as id_escritorio, e.nome, coalesce(nullif(e.dados_helena->'conta'->>'foto', ''), nullif(e.config->'dados_escritorio'->>'logo', '')) as foto, p.id as id_plano, p.nome as plano, p.selo, p.ordem,
                   coalesce(p.preco_mensal_brl, 0)::float8 as mensal_brl, coalesce(p.sob_proposta, false) as sob_proposta,
                   coalesce(p.bonus_mensal_brl, 0)::float8 as bonus_mensal_brl,
                   (select coalesce(sum(m.valor_brl), 0)::float8 from agentesia_carteira_movimentos m where m.id_escritorio = e.id
                      and m.tipo = 'recarga' and m.criado_em >= {_inicio_mes_sql()}) as recargas_mes_brl,
                   (select coalesce(sum(ch.custo_brl), 0)::float8 from agentesia_chamadas_ia ch where ch.id_escritorio = e.id
                      and ch.cobranca <> 'isenta' and ch.criado_em >= {_inicio_mes_sql()}) as consumo_mes_brl,
                   (select coalesce(sum(ch.custo_brl_real), 0)::float8 from agentesia_chamadas_ia ch where ch.id_escritorio = e.id
                      and ch.cobranca <> 'isenta' and ch.criado_em >= {_inicio_mes_sql()}) as custo_real_mes_brl
            from agentesia_escritorios e
            left join agentesia_carteiras c on c.id_escritorio = e.id
            left join agentesia_planos p on p.id = c.id_plano
           where e.situacao = 'ativo'
           order by p.ordem nulls last, e.nome"""))
    por_plano: dict[str, dict[str, Any]] = {}
    for c in contas:
        chave = c["plano"] or "Sem plano"
        item = por_plano.setdefault(chave, {"plano": chave, "selo": c["selo"], "ordem": c["ordem"] if c["ordem"] is not None else 999,
                                            "contas": 0, "mensal_brl": c["mensal_brl"], "sob_proposta": c["sob_proposta"], "total_brl": 0.0})
        item["contas"] += 1
        item["total_brl"] += 0 if c["sob_proposta"] else c["mensal_brl"]
    mrr = round(sum(0 if c["sob_proposta"] else c["mensal_brl"] for c in contas), 2)
    return {"mrr_brl": mrr, "arr_brl": round(mrr * 12, 2), "contas": contas,
            "por_plano": sorted(por_plano.values(), key=lambda x: x["ordem"]),
            "sem_plano": sum(1 for c in contas if not c["plano"]),
            "sob_proposta": sum(1 for c in contas if c["sob_proposta"]),
            "recargas_mes_brl": round(sum(c["recargas_mes_brl"] for c in contas), 2),
            "consumo_mes_brl": round(sum(c["consumo_mes_brl"] for c in contas), 2),
            "custo_real_mes_brl": round(sum(c["custo_real_mes_brl"] for c in contas), 2)}


@api.post("/admin/recargas/{id_recarga}/confirmar")
async def confirmar_recarga(id_recarga: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Gateway manual: o dinheiro caiu, a LawChat confirma. Credita uma vez só (clicar de novo não credita)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    recarga = _linha(await pool.fetchrow(
        "select id, id_escritorio, valor_brl::float8 as valor_brl, situacao from agentesia_recargas where id = $1::uuid", id_recarga))
    if not recarga:
        raise HTTPException(404, "Recarga não encontrada.")
    if recarga["situacao"] in ("cancelada", "estornada"):
        raise HTTPException(409, f"Recarga {recarga['situacao']} não pode ser confirmada.")
    ja_paga = recarga["situacao"] == "paga"
    id_movimento = await cobranca.confirmar_recarga(pool, id_recarga, id_usuario=ctx.id_usuario,
                                                    detalhe={"confirmada_no_painel": True})
    if not ja_paga:
        await _repo(pedido).registrar_alteracao(
            id_usuario=ctx.id_usuario, id_escritorio=str(recarga["id_escritorio"]), tabela="agentesia_recargas",
            id_registro=id_recarga, acao="confirmou_recarga", resumo=f"Recarga de R$ {recarga['valor_brl']:.2f} confirmada")
        await log_plataforma.registrar(
            pedido, ctx=ctx, id_escritorio=str(recarga["id_escritorio"]), funcao="cobranca.recarga_confirmada",
            rotulo="Recarga confirmada (créditos liberados)", referencia=f"R$ {recarga['valor_brl']:.2f} · {id_recarga[:8]}",
            payload={"id_recarga": id_recarga}, resultado={"id_movimento": id_movimento, "valor_brl": recarga["valor_brl"]})
    return {"id_movimento": id_movimento, "ja_estava_paga": ja_paga,
            "carteira": await _carteira(pool, str(recarga["id_escritorio"]))}


@api.post("/admin/recargas/{id_recarga}/cancelar")
async def cancelar_recarga(id_recarga: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _exigir_007(pool)
    linha = await pool.fetchrow(
        """update agentesia_recargas set situacao = 'cancelada', encerrada_em = now()
           where id = $1::uuid and situacao in ('pendente', 'expirada') returning id_escritorio""", id_recarga)
    if not linha:
        raise HTTPException(409, "Só recarga pendente ou expirada pode ser cancelada.")
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=str(linha["id_escritorio"]),
                                            tabela="agentesia_recargas", id_registro=id_recarga, acao="cancelou_recarga",
                                            resumo="Recarga cancelada pela LawChat")
    await log_plataforma.registrar(pedido, ctx=ctx, id_escritorio=str(linha["id_escritorio"]), funcao="cobranca.recarga_cancelada",
                                   rotulo="Recarga cancelada pela LawChat", referencia=id_recarga, payload={"id_recarga": id_recarga})
    return {"situacao": "cancelada"}


# ============================================================================ admin: consumo e margem
@api.get("/admin/cobranca/consumo")
async def consumo_admin(pedido: Request, dias: int = 30, id_escritorio: str | None = None,
                        _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Custo real (US$ e R$) × valor cobrado (R$) e a margem, por escritório e por modelo. 'Sem preço' = chamadas
    com tokens e custo zero (modelo fora da tabela de preços: cobrança subcontada)."""
    pool = _pool(pedido)
    await _exigir_007(pool)
    dias = max(1, min(int(dias), 366))
    filtro = ("c.criado_em >= now() - make_interval(days => $1) and c.cobranca <> 'isenta'"
              " and ($2::uuid is null or c.id_escritorio = $2::uuid)")
    soma = """count(*)::int as chamadas, sum(c.tokens_entrada + c.tokens_saida)::bigint as tokens,
              sum(c.custo_usd)::float8 as custo_usd, sum(c.custo_brl_real)::float8 as custo_brl_real,
              sum(c.custo_brl)::float8 as cobrado_brl, (sum(c.custo_brl) - sum(c.custo_brl_real))::float8 as margem_brl"""
    por_escritorio = _linhas(await pool.fetch(
        f"""select e.id as id_escritorio, e.nome, {soma}
            from agentesia_chamadas_ia c join agentesia_escritorios e on e.id = c.id_escritorio
            where {filtro} group by e.id, e.nome order by cobrado_brl desc nulls last""", dias, id_escritorio))
    por_modelo = _linhas(await pool.fetch(
        f"""select c.modelo, {soma}, count(*) filter (where c.sem_preco)::int as sem_preco
            from agentesia_chamadas_ia c where {filtro} group by 1 order by cobrado_brl desc nulls last""", dias, id_escritorio))
    por_funcao = _linhas(await pool.fetch(
        f"""select c.papel, {soma} from agentesia_chamadas_ia c where {filtro}
            group by 1 order by cobrado_brl desc nulls last""", dias, id_escritorio))
    for linha in por_funcao:
        linha["nome"] = NOMES_PAPEL.get(linha["papel"], linha["papel"])
    sem_preco = await pool.fetchval(
        f"select count(*)::int from agentesia_chamadas_ia c where c.sem_preco and c.criado_em >= now() - make_interval(days => $1) "
        "and ($2::uuid is null or c.id_escritorio = $2::uuid)", dias, id_escritorio)
    total = {k: round(sum((l.get(k) or 0) for l in por_escritorio), 6)
             for k in ("custo_usd", "custo_brl_real", "cobrado_brl", "margem_brl")}
    return {"dias": dias, "total": total, "por_escritorio": por_escritorio, "por_modelo": por_modelo, "por_funcao": por_funcao,
            "chamadas_sem_preco": sem_preco or 0}


# ============================================================================ webhook do gateway (Asaas)
@api.post("/pagamentos/asaas/webhook")
async def webhook_asaas(pedido: Request) -> dict[str, Any]:
    """Desenhado e testado com payload falso; só vale com AGENTESIA_ASAAS_WEBHOOK_TOKEN (o mesmo token configurado no
    webhook do Asaas). Sem o token: 401 para tudo. Nunca chama a API do Asaas."""
    gw = gateways.GatewayAsaas()
    corpo_bruto = await pedido.body()
    if not gw.webhook_autentico(dict(pedido.headers), corpo_bruto):
        raise HTTPException(401, "Webhook sem o token do Asaas.")
    try:
        corpo = json.loads(corpo_bruto or b"{}")
    except json.JSONDecodeError as erro:
        raise HTTPException(400, "Corpo inválido.") from erro
    pool = _pool(pedido)
    await _exigir_007(pool)
    evento = gw.ler_webhook(corpo)
    resultado = await gateways.processar_evento(pool, gw.nome, evento, corpo)
    return {"recebido": True, "resultado": resultado}

