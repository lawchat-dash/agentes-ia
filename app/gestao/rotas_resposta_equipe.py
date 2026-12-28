"""Placar › Tempo de resposta da equipe (dono, 28/12): quando a IA para e chama a equipe, em quanto tempo alguém responde.

Nasce no Placar (só a equipe LawChat); vai ao cliente depois de validado. Só leitura.

Conta cada lead uma vez, pela primeira vez no período em que a IA parou e chamou a equipe (a marca da pausa que o motor
grava, a mesma da etapa "Análise Manual"). A resposta é a primeira mensagem da equipe depois disso. Quem foi chamado há menos
de 24 h e ainda não teve resposta fica em "ainda no prazo", fora da conta. O tempo do meio só corre no horário comercial
(segunda a sexta, 8 h às 18 h): o chamado da noite não conta contra ninguém. Ligação e conversa por outro número não aparecem.
Chamar a equipe não é erro da IA.

GET /api/admin/resposta-equipe?periodo=7d&escritorio=&produto=&origem=&sistema=&atendimento=
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.gestao import placar_base
from app.gestao import placar_calculo as calc
from app.gestao.cache_curto import CacheCurto
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_placar import _conferir_filtros

api = APIRouter(prefix="/api/admin/resposta-equipe")
PRAZO_H = 24
ABRE, FECHA = 8, 18
FAIXAS = (("1h", "Em até 1 h", 60), ("4h", "De 1 a 4 h", 240), ("24h", "De 4 a 24 h", 1440), ("depois", "Depois de 24 h", None),
          ("nunca", "Ninguém respondeu", None))
_CACHE = CacheCurto(120)

_SQL = """
with chamou as materialized (
  select a.id_lead, min(a.criado_em) as em from agentesia_acoes a
   where a.tipo = 'etiquetar' and a.chave_unica like '%:ia:pausa:%:etiqueta' and a.id_lead is not null
     and a.criado_em >= $1 and a.criado_em < $2 and ($3::uuid is null or a.id_escritorio = $3::uuid)
   group by 1
)
select c.id_lead, c.em, (select min(m.enviada_em) from agentesia_mensagens m
                          where m.id_lead = c.id_lead and m.autor = 'humano' and m.enviada_em >= c.em) as respondeu
  from chamou c"""


def minutos_uteis(de: datetime, ate: datetime) -> float:
    """Minutos de horário comercial entre os dois momentos."""
    de, ate = de.astimezone(calc.BRASILIA), ate.astimezone(calc.BRASILIA)
    total, dia = 0.0, de.date()
    while dia <= ate.date():
        if dia.weekday() < 5:
            abre, fecha = (datetime.combine(dia, time(h), tzinfo=calc.BRASILIA) for h in (ABRE, FECHA))
            total += max(0.0, (min(ate, fecha) - max(de, abre)).total_seconds() / 60)
        dia += timedelta(days=1)
    return total


def _pct(parte: int, todo: int) -> float | None:
    return round(100 * parte / todo, 1) if todo else None


def _faixa(em: datetime, respondeu: datetime | None) -> str:
    if respondeu is None:
        return "nunca"
    minutos = (respondeu - em).total_seconds() / 60
    return next((c for c, _n, ate in FAIXAS if ate and minutos <= ate), "depois")


def resumir(linhas: list[dict[str, Any]], agora: datetime) -> dict[str, Any]:
    """`linhas`: escritorio, nome, em, respondeu, assinou."""
    faixas = {c: {"faixa": c, "nome": n, "n": 0, "assinaram": 0} for c, n, _ in FAIXAS}
    contas: dict[str, dict[str, Any]] = {}
    tempos: list[float] = []
    no_prazo = 0
    for r in linhas:
        if r["respondeu"] is None and agora - r["em"] < timedelta(hours=PRAZO_H):
            no_prazo += 1
            continue
        f = faixas[_faixa(r["em"], r["respondeu"])]
        f["n"] += 1
        f["assinaram"] += int(r["assinou"])
        e = contas.setdefault(r["escritorio"], {"id": r["escritorio"], "nome": r["nome"], "leads": 0, "nunca": 0, "tempos": []})
        e["leads"] += 1
        if r["respondeu"] is None:
            e["nunca"] += 1
        else:
            uteis = minutos_uteis(r["em"], r["respondeu"])
            tempos.append(uteis)
            e["tempos"].append(uteis)
    leads = sum(f["n"] for f in faixas.values())
    nunca = faixas["nunca"]
    respondidos = leads - nunca["n"]
    assinaram = sum(f["assinaram"] for f in faixas.values()) - nunca["assinaram"]
    for e in contas.values():
        t = e.pop("tempos")
        e["minutos"] = round(median(t)) if t else None
        e["nunca_pct"] = _pct(e["nunca"], e["leads"])
    return {
        "leads": leads, "no_prazo": no_prazo, "respondidos": respondidos, "respondidos_pct": _pct(respondidos, leads),
        "nunca": nunca["n"], "nunca_pct": _pct(nunca["n"], leads), "minutos": round(median(tempos)) if tempos else None,
        "assinou_respondido_pct": _pct(assinaram, respondidos), "assinou_nunca_pct": _pct(nunca["assinaram"], nunca["n"]),
        "faixas": [{**f, "pct": _pct(f["n"], leads), "assinou_pct": _pct(f["assinaram"], f["n"])} for f in faixas.values()],
        # conta com poucos chamados vai para o fim: a % dela ainda não diz nada
        "escritorios": sorted(contas.values(), key=lambda e: (e["leads"] < 5, -(e["nunca_pct"] or 0), -e["leads"])),
    }


@api.get("")
async def resposta_da_equipe(pedido: Request, periodo: str = "7d", escritorio: str | None = None, produto: str | None = None,
                             origem: str | None = None, sistema: str = "todos", atendimento: str | None = None,
                             ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    periodo, escritorio, produto, origem, sistema, atendimento = _conferir_filtros(
        periodo, escritorio, produto, origem, sistema, atendimento)
    pool, base, agora = _repo(pedido).pool, placar_base.base(), datetime.now(timezone.utc)
    if not base.pronto:
        placar_base.iniciar(pool)
        return {"preparando": True}
    ini, fim = calc.limites(periodo, agora)
    chamados = await _CACHE.obter((periodo, escritorio), lambda: pool.fetch(_SQL, ini, fim, escritorio))
    nomes = {e["id"]: e["nome"] for e in base.escritorios}
    linhas = []
    for c in chamados:
        r = base.leads.get(str(c["id_lead"]))                    # fora da base: lead de teste ou da LawChat
        if r is None or not calc.passa(r, produto, origem, sistema, atendimento):
            continue
        linhas.append({"escritorio": r["esc"], "nome": nomes.get(r["esc"], "?"), "em": c["em"], "respondeu": c["respondeu"],
                       "assinou": r["assinado_em"] is not None and r["assinado_em"] >= c["em"]})
    return {**resumir(linhas, agora), "nome_periodo": calc.nome_do_periodo(periodo), "prazo_h": PRAZO_H}
