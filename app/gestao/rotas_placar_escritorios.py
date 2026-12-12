"""Placar da IA › Performance dos escritórios (Superadmin, dono 12/12): todos os escritórios de uma vez.

  GET /api/admin/placar/escritorios            [?fresco=1]

Uma leitura só para os 6 períodos (hoje, ontem, 3d, 7d, 30d, total) e todos os escritórios ativos: a mesma regra do
Dashboard e do Placar (_lead_sql: safra pela data de criação do lead, assinatura por ZapSign, card, histórico, n8n,
conversa ou conferência; fora os leads de teste). A tela troca de período e abre o detalhe sem pedir de novo.

Por escritório e período: leads, onde cada lead está agora (SDR, Closer, Confecção, Assinatura, Assinado, Desqualificado;
somam os leads), contratos assinados, conversão e % parados no SDR. Mais: último lead, agentes no ar, o nível de saúde
(N1 saudável, N2 atenção, N3 crítico, pelos últimos 7 e 30 dias, igual em qualquer período;
0 = em implantação, sem agente no ar) e um diagnóstico curto.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.gestao.cache_curto import CacheQuente
from app.gestao.leads_de_teste import lead_de_teste
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_placar import PERIODOS, _limites
from app.gestao.rotas_relatorios import _BRASILIA, _lead_sql, _pct

api = APIRouter(prefix="/api/admin/placar/escritorios")

_CACHE = CacheQuente(600.0)
ETAPAS = [("sdr", "SDR"), ("closer", "Closer"), ("confeccao", "Confecção"), ("assinatura", "Assinatura"),
          ("assinado", "Assinado"), ("desq", "Desqual.")]
# Onde o lead está agora: assinado e desqualificado primeiro; senão o nível mais alto que alcançou (1 SDR ... 4 Assinatura).
_ETAPA_SQL = ("case when assinado then 'assinado' when desq then 'desq' when nivel >= 4 then 'assinatura' "
              "when nivel = 3 then 'confeccao' when nivel = 2 then 'closer' else 'sdr' end")


def _diagnostico(p: dict[str, Any]) -> tuple[str, str]:
    """(cor, texto) do período: vermelho, amarelo ou verde."""
    leads, ass = p["leads"], p["assinados"]
    if not leads:
        return "vermelho", "Nenhum lead novo no período — o topo do funil parou."
    sdr_pct = p["parados_sdr_pct"] or 0
    desq_pct = _pct(p["etapas"]["desq"], leads) or 0
    partes = []
    if sdr_pct >= 70:
        partes.append(f"Funil travado no SDR — {round(sdr_pct)}% dos leads presos sem avançar")
    elif sdr_pct >= 50:
        partes.append(f"Fluxo lento, {round(sdr_pct)}% ainda parados no SDR")
    if desq_pct >= 40:
        partes.append(f"muitas desqualificações ({round(desq_pct)}%)")
    if ass:
        partes.append(f"{ass} {'contrato fechado' if ass == 1 else 'contratos fechados'} ({_br(p['conversao'])}% de conversão)")
        cor = "amarelo" if sdr_pct >= 70 or desq_pct >= 40 else "verde"
    else:
        partes.append("nenhum contrato fechado ainda")
        cor = "amarelo" if leads >= 3 else "vermelho"
    texto = "; ".join(partes)
    return cor, texto[0].upper() + texto[1:] + "."


def _br(valor: float | None) -> str:
    return f"{valor or 0:.1f}".replace(".", ",")


def _nivel(periodos: dict[str, dict[str, Any]], tem_agente_no_ar: bool) -> tuple[int, str]:
    """N1 saudável: contrato nos últimos 7 dias e conversão de 30 dias de 3% ou mais.
    N3 crítico: sem agente no ar, sem lead nos últimos 3 dias, ou leads em 30 dias sem nenhum contrato.
    N2 atenção: o resto (tem leads, mas fecha pouco)."""
    p3, p7, p30 = periodos["3d"], periodos["7d"], periodos["30d"]
    if not tem_agente_no_ar:
        return 3, "Sem agente no ar"
    if not p3["leads"]:
        return 3, "Sem lead nos últimos 3 dias"
    if p30["leads"] and not p30["assinados"]:
        return 3, "Nenhum contrato em 30 dias"
    if p7["assinados"] and (p30["conversao"] or 0) >= 3:
        return 1, "Fechando contratos"
    return 2, "Fecha pouco"


async def calcular(pool: Any, agora: datetime | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(_BRASILIA)
    limites = {p: _limites(p, agora) for p in PERIODOS}
    args: list[Any] = []
    colunas = []
    for i, (p, (de, ate)) in enumerate(limites.items()):
        args += [de, ate]
        a, b = f"${2 * i + 1}", f"${2 * i + 2}"
        dentro = f"criado_em >= {a} and criado_em < {b}"
        colunas.append(f"count(*) filter (where {dentro})::int as \"{p}_leads\"")
        colunas.append(f"count(*) filter (where {dentro} and assinado)::int as \"{p}_assinados\"")
        for e, _n in ETAPAS:
            colunas.append(f"count(*) filter (where {dentro} and etapa_agora = '{e}')::int as \"{p}_{e}\"")
    sql = _lead_sql("true", ", l.id_escritorio as esc") + f""", m as (select n.*, {_ETAPA_SQL} as etapa_agora from n)
        select esc::text as id, {", ".join(colunas)} from m group by 1"""
    linhas, escritorios = await _ler(pool, sql, args)
    por_esc = {r["id"]: dict(r) for r in linhas}

    resultado = []
    for e in escritorios:
        r = por_esc.get(e["id"], {})
        periodos: dict[str, dict[str, Any]] = {}
        for p in PERIODOS:
            leads = int(r.get(f"{p}_leads") or 0)
            ass = int(r.get(f"{p}_assinados") or 0)
            etapas = {k: int(r.get(f"{p}_{k}") or 0) for k, _n in ETAPAS}
            item = {"leads": leads, "assinados": ass, "conversao": _pct(ass, leads), "etapas": etapas,
                    "parados_sdr_pct": _pct(etapas["sdr"], leads)}
            item["cor"], item["diagnostico"] = _diagnostico(item)
            periodos[p] = item
        if e["agentes_no_ar"] == 0:
            # sem agente no ar: em implantação (ou com a IA parada); não é nota ruim, é outra fila (dono, 12/12)
            nivel, motivo = 0, ("Agente criado, ainda não está no ar" if e["agentes"] else "Ainda sem agente")
            for item in periodos.values():
                if not item["leads"]:
                    item["cor"], item["diagnostico"] = "cinza", f"{motivo} — em implantação."
        else:
            nivel, motivo = _nivel(periodos, True)
        resultado.append({"id": e["id"], "nome": e["nome"], "foto": e["foto"], "agentes_no_ar": e["agentes_no_ar"],
                          "agentes": e["agentes"], "ultimo_lead_em": e["ultimo_lead_em"].isoformat() if e["ultimo_lead_em"] else None,
                          "nivel": nivel, "nivel_motivo": motivo, "periodos": periodos})
    resultado.sort(key=lambda x: (x["nivel"] or 9, -x["periodos"]["30d"]["assinados"], -x["periodos"]["30d"]["leads"], x["nome"].lower()))
    return {"escritorios": resultado, "periodos": PERIODOS, "etapas": [{"codigo": c, "nome": n} for c, n in ETAPAS],
            "calculado_em": datetime.now(_BRASILIA).isoformat()}


async def _ler(pool: Any, sql: str, args: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    import asyncio
    linhas, escs = await asyncio.gather(pool.fetch(sql, *args), pool.fetch(f"""
        select e.id::text as id, e.nome,
               coalesce(nullif(e.dados_helena->'conta'->>'foto', ''), nullif(e.config->'dados_escritorio'->>'logo', '')) as foto,
               (select count(*) from agentesia_agentes a where a.id_escritorio = e.id)::int as agentes,
               (select count(*) from agentesia_agentes a where a.id_escritorio = e.id and a.situacao = 'ativo'
                  and a.modo = 'producao')::int as agentes_no_ar,
               (select max(l.criado_em) from agentesia_leads l where l.id_escritorio = e.id and not {lead_de_teste('l')})
                  as ultimo_lead_em
          from agentesia_escritorios e
         where e.situacao = 'ativo'
         order by lower(e.nome)"""))
    escritorios = []
    for r in escs:
        d = dict(r)
        foto = d.get("foto") or ""
        d["foto"] = foto if foto.startswith("https://") else None
        escritorios.append(d)
    return linhas, escritorios


@api.get("")
async def desempenho_escritorios(pedido: Request, fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool

    async def calc() -> dict[str, Any]:
        return await calcular(pool)
    return await _CACHE.obter(id(pool), calc, fresco=fresco)


async def aquecer(pool: Any) -> None:
    async def calc() -> dict[str, Any]:
        return await calcular(pool)
    await _CACHE.obter(id(pool), calc)
