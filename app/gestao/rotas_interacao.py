"""Interação do lead com a IA (pedido do dono, 10/12): de cada 100 leads que a IA atendeu, quantos responderam à 1ª, 2ª,
3ª e 4ª mensagem dela, e quantos voltaram depois de um follow-up. Mostra onde o lead para (no SDR, na abertura) e serve
de régua para as mudanças de roteiro e de follow-up.

Rodadas = turnos da IA respondidos em produção no lead. A 1ª rodada responde à mensagem do anúncio; cada rodada a mais
é o lead respondendo à IA (a 2ª rodada = respondeu à 1ª mensagem da IA, e assim por diante). Só leads que contam no
dashboard (app/gestao/leads_de_teste.py: fora números da LawChat e leads que a IA nunca respondeu).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from app.gestao.leads_de_teste import lead_de_teste
from app.gestao.rotas import GESTAO, Contexto, _repo

api = APIRouter(prefix="/api")

ETAPAS = 4                                   # 1ª a 4ª mensagem da IA
RESPOSTA_FOLLOWUP_H = 72                     # resposta até 72 h depois do lembrete conta como "voltou"


def _sql(onde_agente: str) -> str:
    return f"""
with base as materialized (
  select l.id from agentesia_leads l
   where l.id_escritorio = $1::uuid and l.criado_em >= $2 and l.criado_em < $3 {onde_agente}
     and not {lead_de_teste('l')}
     -- 11/12 (migração do Gasparotto): lead trazido do fluxo antigo conversou com o outro robô; as rodadas daqui não
     -- contam a conversa dele (dava 0% de resposta e 100% parados na abertura). O quadro é da IA daqui.
     and coalesce(l.origem->>'importado_de', '') = ''
), r as (
  select b.id, (select count(*) from agentesia_turnos t where t.id_lead = b.id and t.modo = 'producao'
                 and t.situacao = 'respondido') as rodadas
    from base b
), fu as (
  select f.id_lead, min(f.enviado_em) as enviado_em from agentesia_followups f
    join base b on b.id = f.id_lead where f.situacao = 'enviado' group by 1
)
select (select count(*) from r)::int as leads,
       {", ".join(f"(select count(*) from r where rodadas >= {k + 1})::int as r{k}" for k in range(1, ETAPAS + 1))},
       (select count(*) from fu)::int as fu_leads,
       (select count(*) from fu where exists (select 1 from agentesia_mensagens m where m.id_lead = fu.id_lead
          and m.autor = 'lead' and m.enviada_em > fu.enviado_em
          and m.enviada_em < fu.enviado_em + interval '{RESPOSTA_FOLLOWUP_H} hours'))::int as fu_voltaram"""


def _pct(parte: int, todo: int) -> float | None:
    return round(100.0 * parte / todo, 1) if todo else None


def montar(linha: dict[str, Any], anterior: dict[str, Any] | None = None) -> dict[str, Any]:
    leads = int(linha.get("leads") or 0)
    etapas = []
    for k in range(1, ETAPAS + 1):
        n = int(linha.get(f"r{k}") or 0)
        item: dict[str, Any] = {"mensagem": k, "leads": n, "pct": _pct(n, leads)}
        if anterior:
            antes = _pct(int(anterior.get(f"r{k}") or 0), int(anterior.get("leads") or 0))
            item["pct_anterior"] = antes
        etapas.append(item)
    parou = leads - int(linha.get("r1") or 0)
    fu, voltaram = int(linha.get("fu_leads") or 0), int(linha.get("fu_voltaram") or 0)
    return {"leads": leads, "etapas": etapas, "parou_na_abertura": parou, "parou_na_abertura_pct": _pct(parou, leads),
            "followup": {"leads": fu, "voltaram": voltaram, "pct": _pct(voltaram, fu)}}


@api.get("/inicio/interacao")
async def interacao(pedido: Request, dias: int = 7, id_agente: str | None = None,
                    ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    from datetime import datetime, timedelta, timezone

    dias = max(1, min(int(dias or 7), 90))
    fim = datetime.now(timezone.utc)
    inicio = fim - timedelta(days=dias)
    args: list[Any] = [ctx.escritorio(), inicio, fim]
    onde = ""
    if id_agente:
        args.append(id_agente)
        onde = "and l.id_agente = $4::uuid"
    pool = _repo(pedido).pool
    atual = dict(await pool.fetchrow(_sql(onde), *args) or {})
    antes = dict(await pool.fetchrow(_sql(onde), args[0], inicio - timedelta(days=dias), inicio, *args[3:]) or {})
    return {"dias": dias, **montar(atual, antes)}
