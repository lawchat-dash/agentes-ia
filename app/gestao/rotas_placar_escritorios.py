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


def _etapa_agora(r: dict[str, Any]) -> str:
    """O mesmo de _ETAPA_SQL, sobre a linha do lead da base do Placar."""
    if r["assinado_em"] is not None:
        return "assinado"
    if r["desq"]:
        return "desq"
    n = r["nivel"]
    return "assinatura" if n >= 4 else "confeccao" if n == 3 else "closer" if n == 2 else "sdr"


def _contagens_da_base(base: Any, limites: dict[str, tuple[datetime, datetime]]) -> dict[str, dict[str, int]]:
    por_esc: dict[str, dict[str, int]] = {}
    for r in base.leads.values():
        d = por_esc.setdefault(r["esc"], {"id": r["esc"]})
        etapa = _etapa_agora(r)
        for p, (de, ate) in limites.items():
            if de <= r["criado_em"] < ate:
                d[f"{p}_leads"] = d.get(f"{p}_leads", 0) + 1
                if r["assinado_em"] is not None:
                    d[f"{p}_assinados"] = d.get(f"{p}_assinados", 0) + 1
                d[f"{p}_{etapa}"] = d.get(f"{p}_{etapa}", 0) + 1
    return por_esc


async def calcular(pool: Any, agora: datetime | None = None, base: Any = None) -> dict[str, Any]:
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
    # 18/12: com a base do Placar em memória pronta (placar_base), não roda a regra sobre os 45 mil leads de novo.
    if base is not None and base.pronto:
        escritorios = await _ler_escritorios(pool)
        por_esc = _contagens_da_base(base, limites)
    else:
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
            nivel, motivo = 0, ("Conta desabilitada" if e.get("desabilitada") else
                                "Agente criado, ainda não está no ar" if e["agentes"] else "Ainda sem agente")
            for item in periodos.values():
                if not item["leads"]:
                    item["cor"], item["diagnostico"] = "cinza", (f"{motivo}." if e.get("desabilitada") else f"{motivo} — em implantação.")
        else:
            nivel, motivo = _nivel(periodos, True)
        resultado.append({"id": e["id"], "nome": e["nome"], "foto": e["foto"], "agentes_no_ar": e["agentes_no_ar"],
                          "agentes": e["agentes"], "ultimo_lead_em": e["ultimo_lead_em"].isoformat() if e["ultimo_lead_em"] else None,
                          "nivel": nivel, "nivel_motivo": motivo, "desabilitada": bool(e.get("desabilitada")), "periodos": periodos})
    resultado.sort(key=lambda x: (x["nivel"] or 9, -x["periodos"]["30d"]["assinados"], -x["periodos"]["30d"]["leads"], x["nome"].lower()))
    return {"escritorios": resultado, "periodos": PERIODOS, "etapas": [{"codigo": c, "nome": n} for c, n in ETAPAS],
            "calculado_em": datetime.now(_BRASILIA).isoformat()}


async def _ler(pool: Any, sql: str, args: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    import asyncio
    return tuple(await asyncio.gather(pool.fetch(sql, *args), _ler_escritorios(pool)))  # type: ignore[return-value]


async def _ler_escritorios(pool: Any) -> list[dict[str, Any]]:
    escs = await pool.fetch(f"""
        select e.id::text as id, e.nome,
               coalesce(nullif(e.dados_helena->'conta'->>'foto', ''), nullif(e.config->'dados_escritorio'->>'logo', ''),
                        nullif(e.dados_helena->'foto_canal'->>'url', '')) as foto,
               (select count(*) from agentesia_agentes a where a.id_escritorio = e.id)::int as agentes,
               (select count(*) from agentesia_agentes a where a.id_escritorio = e.id and a.situacao = 'ativo'
                  and a.modo = 'producao')::int as agentes_no_ar,
               (select max(l.criado_em) from agentesia_leads l where l.id_escritorio = e.id and not {lead_de_teste('l')})
                  as ultimo_lead_em, (e.situacao <> 'ativo') as desabilitada
          from agentesia_escritorios e
         -- 21/12 (dono): a conta desabilitada continua aqui com o que fechou no tempo com a gente
         where e.situacao = 'ativo' or e.config ? 'desabilitada'
         order by (e.situacao <> 'ativo'), lower(e.nome)""")
    escritorios = []
    for r in escs:
        d = dict(r)
        d["foto"] = _foto_real(d.get("foto"))
        escritorios.append(d)
    return escritorios


@api.get("")
async def desempenho_escritorios(pedido: Request, fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool

    async def calc() -> dict[str, Any]:
        from app.gestao import placar_base
        return await calcular(pool, base=placar_base.base())
    return await _CACHE.obter(id(pool), calc, fresco=fresco)


# ------------------------------------------------------------------------------------- foto do escritório (13/12)
# A empresa na LawChat quase nunca tem foto (pictureUrl vazio nas 34 contas); a foto de perfil do WhatsApp do número
# tem. Lida com o token de cada escritório e guardada em dados_helena.foto_canal ({url, em}); o link do WhatsApp
# vence com o tempo, por isso é relido a cada FOTO_VALIDADE_H (a tela cai nas iniciais se a imagem não abrir).
FOTO_VALIDADE_H = 12
FOTO_LEITURAS_JUNTAS = 2


def _foto_real(url: Any) -> str | None:
    """https e não a imagem padrão da LawChat para número sem foto (cdn.flw.chat/static/whatsapp-mini.png)."""
    texto = str(url or "").strip()
    if not texto.startswith("https://") or len(texto) > 2000 or "/static/" in texto:
        return None
    return texto


def _foto_do_canal(canais: list[dict[str, Any]], preferidos: set[str]) -> str | None:
    """Foto https do número: primeiro o número com agente, depois qualquer número ativo."""
    def ok(c: dict[str, Any]) -> str | None:
        return _foto_real(c.get("foto"))
    ordem = sorted((c for c in canais if c.get("ativo", True)), key=lambda c: str(c.get("id")) not in preferidos)
    return next((ok(c) for c in ordem if ok(c)), None)


async def atualizar_fotos(repo: Any, helena_url: str, *, todas: bool = False) -> int:
    """Relê a foto do WhatsApp dos escritórios ativos com token da LawChat cuja foto venceu. Devolve quantas mudaram.
    Falha de um escritório não para os outros (fica sem foto e a tela mostra as iniciais)."""
    import asyncio
    import json
    from app.canal.helena_conta import HelenaConta
    pool = repo.pool
    linhas = await pool.fetch(f"""
        select e.id::text as id, i.id_segredo_vault::text as segredo,
               coalesce(e.dados_helena->'foto_canal'->>'url', '') as atual,
               (select array_agg(distinct c.id_canal_helena) from agentesia_agentes a
                  join agentesia_canais c on c.id = a.id_canal where a.id_escritorio = e.id) as preferidos
          from agentesia_escritorios e
          join agentesia_integracoes i on i.id_escritorio = e.id and i.tipo = 'helena' and i.id_segredo_vault is not null
         where e.situacao = 'ativo'
           and ($1 or coalesce((e.dados_helena->'foto_canal'->>'em')::timestamptz, 'epoch') < now() - interval '{FOTO_VALIDADE_H} hours')""",
        todas)
    vez = asyncio.Semaphore(FOTO_LEITURAS_JUNTAS)
    mudaram = 0

    async def uma(r: Any) -> None:
        nonlocal mudaram
        async with vez:
            try:
                token = await repo.ler_segredo(r["segredo"])
                if not token:
                    return
                canais = await asyncio.wait_for(HelenaConta(token, helena_url).canais(), 15)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - sem foto agora; tenta de novo na próxima volta
                return
            url = _foto_do_canal(canais, set(r["preferidos"] or []))
            await pool.execute(
                """update agentesia_escritorios set dados_helena = coalesce(dados_helena, '{}'::jsonb)
                     || jsonb_build_object('foto_canal', $2::jsonb) where id = $1::uuid""",
                r["id"], json.dumps({"url": url, "em": datetime.now(_BRASILIA).isoformat()}))
            if (url or "") != r["atual"]:
                mudaram += 1
    await asyncio.gather(*(uma(r) for r in linhas))
    return mudaram


async def aquecer(pool: Any, fresco: bool = False) -> None:
    async def calc() -> dict[str, Any]:
        from app.gestao import placar_base
        return await calcular(pool, base=placar_base.base())
    await _CACHE.obter(id(pool), calc, fresco=fresco)
