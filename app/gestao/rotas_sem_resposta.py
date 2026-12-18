"""Placar › Quem não respondeu (dono, 18/12): a % de leads que deixaram a IA sem resposta.

Nasce no Placar (só a equipe LawChat); vai ao cliente depois de validada. Só leitura.

Conta os leads que chegaram no período e que a IA atendeu há mais de 24 h (quem acabou de chegar ainda pode responder:
fica em "ainda no prazo", fora da conta). Cada lead cai em um grupo só:
- nunca: não mandou nada depois da primeira fala da IA;
- parou: respondeu, mas a última fala é da IA (ou do follow-up) há mais de 24 h, sem desqualificar nem assinar;
- seguiu: o resto (em conversa, com a equipe, desqualificado, assinou).
Não responderam = nunca + parou. Ficam fora os leads de teste e os importados dos fluxos antigos (a data de chegada
deles é a da importação), a não ser que o filtro "sistema" peça os importados.

GET /api/admin/sem-resposta?periodo=7d&escritorio=&produto=&origem=&sistema=&atendimento=
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app import automacoes, conclusao
from app.gestao import progresso_ia
from app.gestao.cache_curto import CacheQuente
from app.gestao.leads_de_teste import lead_de_teste
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_placar import ATENDIMENTOS, ORIGENS, PERIODOS, SISTEMAS, UUID, _filtro_produto, _limites

api = APIRouter(prefix="/api/admin/sem-resposta")
_CACHE = CacheQuente(600.0, laco_max=3)
HORAS = conclusao.HORAS_SEM_RESPOSTA            # a mesma régua que conclui o lead parado
BASE_MINIMA = 10                                # leads para a % de um escritório entrar na comparação
GRUPOS = ("nunca", "parou", "seguiu", "no_prazo")


def _sql(fp: Any) -> str:
    return f"""
with base as materialized (
  select l.id, l.id_escritorio, l.estado, et.codigo as etapa, msg.*
    from agentesia_leads l
    left join agentesia_agente_etapas et on et.id = l.id_etapa
    join lateral (
      select min(m.enviada_em) filter (where m.autor = 'ia') as prim_ia,
             max(m.enviada_em) filter (where m.autor = 'lead') as ult_lead,
             max(m.enviada_em) filter (where m.autor = 'humano') as ult_equipe,
             max(m.enviada_em) filter (where m.autor in ('ia', 'automacao')) as ult_ia
        from agentesia_mensagens m where m.id_lead = l.id) msg on msg.prim_ia is not null
   where l.criado_em >= $1 and l.criado_em < $2 and ($3::uuid is null or l.id_escritorio = $3::uuid)
     and not {lead_de_teste('l')}{fp('l')}
), g as (
  select b.*,
         case when b.prim_ia > now() - make_interval(hours => {HORAS}) then 'no_prazo'
              when coalesce(b.ult_lead, '-infinity'::timestamptz) <= b.prim_ia then 'nunca'
              when b.ult_ia > b.ult_lead and b.ult_ia > coalesce(b.ult_equipe, '-infinity'::timestamptz)
                   and b.ult_ia <= now() - make_interval(hours => {HORAS})
                   and coalesce(b.etapa, '') <> 'desqualificado' and coalesce(b.etapa, '') not like '%assinad%'
                   and not exists (select 1 from agentesia_contratos k where k.id_lead = b.id and k.situacao = 'assinado')
                then 'parou' else 'seguiu' end as grupo,
         (select min(f.enviado_em) from agentesia_followups f where f.id_lead = b.id and f.situacao = 'enviado') as prim_toque,
         exists (select 1 from agentesia_eventos e where e.id_lead = b.id and e.tipo = '{conclusao.EVENTO}'
                    and e.detalhe->>'motivo' = 'sem_interacao') as concluido,
         exists (select 1 from agentesia_acoes a where a.id_lead = b.id and a.tipo = 'etiquetar'
                    and a.chave_unica like '%:nunca_respondeu' and a.situacao = 'feita') as etiquetado
    from base b
)
select g.id_escritorio, es.nome as escritorio, g.etapa, g.grupo, count(*)::int as n,
       count(*) filter (where g.concluido)::int as concluidos, count(*) filter (where g.etiquetado)::int as etiquetados,
       count(*) filter (where g.prim_toque is not null)::int as com_toque,
       count(*) filter (where g.prim_toque is not null and g.ult_lead > g.prim_toque)::int as voltaram
  from g join agentesia_escritorios es on es.id = g.id_escritorio
 group by 1, 2, 3, 4"""


def _pct(parte: int, todo: int) -> float | None:
    return round(100 * parte / todo, 1) if todo else None


def resumir(linhas: list[Any]) -> dict[str, Any]:
    """Soma as linhas (escritório, etapa, grupo) nos números do cartão. A conta é sobre quem já passou das 24 h."""
    grupos = dict.fromkeys(GRUPOS, 0)
    fases: dict[str, int] = {}
    escritorios: dict[str, dict[str, Any]] = {}
    toque = voltaram = concluidos = etiquetados = 0
    for r in linhas:
        grupos[r["grupo"]] += r["n"]
        if r["grupo"] == "no_prazo":
            continue
        toque, voltaram = toque + r["com_toque"], voltaram + r["voltaram"]
        e = escritorios.setdefault(str(r["id_escritorio"]), {"id": str(r["id_escritorio"]), "nome": r["escritorio"],
                                                              "leads": 0, "nunca": 0, "parou": 0})
        e["leads"] += r["n"]
        if r["grupo"] in ("nunca", "parou"):
            e[r["grupo"]] += r["n"]
            concluidos, etiquetados = concluidos + r["concluidos"], etiquetados + r["etiquetados"]
            fase = progresso_ia.fase_do_codigo(r["etapa"])
            fases[fase] = fases.get(fase, 0) + r["n"]
    leads = grupos["nunca"] + grupos["parou"] + grupos["seguiu"]
    nao = grupos["nunca"] + grupos["parou"]
    for e in escritorios.values():
        e["nao_responderam"] = e["nunca"] + e["parou"]
        e["pct"] = _pct(e["nao_responderam"], e["leads"])
    return {
        "leads": leads, "no_prazo": grupos["no_prazo"], "nao_responderam": nao, "pct": _pct(nao, leads),
        "nunca": grupos["nunca"], "nunca_pct": _pct(grupos["nunca"], leads),
        "parou": grupos["parou"], "parou_pct": _pct(grupos["parou"], leads),
        "concluidos": concluidos, "etiquetados": etiquetados,
        "com_toque": toque, "voltaram": voltaram, "voltaram_pct": _pct(voltaram, toque),
        "por_fase": [{"fase": f, "nome": progresso_ia.NOME_FASE.get(f, f), "n": n, "pct": _pct(n, nao)}
                     for f, n in sorted(fases.items(), key=lambda kv: -kv[1])],
        # Conta com poucos leads (1 de 1 = 100%) vai para o fim: a % dela ainda não diz nada.
        "escritorios": sorted(escritorios.values(), key=lambda e: (e["leads"] < BASE_MINIMA, -(e["pct"] or 0), -e["leads"])),
    }


async def calcular(pool: Any, periodo: str, escritorio: str | None, fp: Any) -> dict[str, Any]:
    agora = datetime.now(timezone.utc)
    ini, fim = _limites(periodo, agora)
    r = resumir(await pool.fetch(_sql(fp), ini, fim, escritorio))
    return {**r, "periodo": periodo, "nome_periodo": PERIODOS[periodo], "horas": HORAS,
            "etiqueta": automacoes.ETIQUETA_NUNCA_RESPONDEU}


@api.get("")
async def sem_resposta(pedido: Request, periodo: str = "7d", escritorio: str | None = None, produto: str | None = None,
                       origem: str | None = None, sistema: str = "todos", atendimento: str | None = None,
                       fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    if periodo not in PERIODOS:
        raise HTTPException(400, "Período inválido.")
    if sistema not in SISTEMAS:
        raise HTTPException(400, "Sistema inválido.")
    if escritorio and not UUID.fullmatch(escritorio):
        raise HTTPException(400, "Escritório inválido.")
    produto = (produto or "").strip()[:200] or None
    origem = origem if origem in ORIGENS else None
    atendimento = atendimento if atendimento in ATENDIMENTOS else None
    sistema = "nativo" if sistema == "todos" else sistema       # importado só quando o filtro pede
    pool = _repo(pedido).pool
    return await _CACHE.obter((id(pedido.app), periodo, escritorio or None, produto, origem, sistema, atendimento),
                              lambda: calcular(pool, periodo, escritorio or None,
                                               _filtro_produto(produto, origem, sistema, atendimento)), fresco=fresco)
