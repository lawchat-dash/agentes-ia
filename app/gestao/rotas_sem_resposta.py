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

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request

from app import automacoes, conclusao
from app.gestao import placar_base, progresso_ia
from app.gestao import placar_calculo as calc
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_placar import _conferir_filtros

api = APIRouter(prefix="/api/admin/sem-resposta")
HORAS = conclusao.HORAS_SEM_RESPOSTA            # a mesma régua que conclui o lead parado
BASE_MINIMA = 10                                # leads para a % de um escritório entrar na comparação
ORDEM_PONTO = ("abertura", "sdr", "closer", "analise", "contratos", "assinatura")
NOMES_PONTO = {"abertura": "Na primeira pergunta", "sdr": "No meio da qualificação", "closer": "Na proposta",
               "analise": "Com a equipe analisando", "contratos": "Nos dados do contrato", "assinatura": "Na assinatura"}
NOMES_PERGUNTA = {c: n for c, n, _p in placar_base.ASSUNTOS} | {"outra": "Outra pergunta", "sem_pergunta": "A IA não deixou pergunta"}
GRUPOS = ("nunca", "parou", "seguiu", "no_prazo")


def linhas_da_base(base: Any, ini: datetime, fim: datetime, escritorio: str | None, filtros: tuple[Any, ...],
                   agora: datetime) -> list[dict[str, Any]]:
    """Uma linha por lead, no grupo dele, pela base do Placar em memória (20/12: a consulta levava 6 a 9 s por filtro)."""
    nomes = {e["id"]: e["nome"] for e in base.escritorios}
    limite = agora - timedelta(hours=HORAS)
    saida = []
    for r in calc.indice(base).desde(ini, escritorio):
        a = base.analise.get(r["id"])
        if not (ini <= r["criado_em"] < fim) or not a or not a["ia_em"] or not calc.passa(r, *filtros):
            continue
        prim, ult_ia = a["ia_em"][0], a["ia_em"][-1]
        ult_lead = a["lead_em"][-1] if a["lead_em"] else None
        if prim > limite:
            grupo = "no_prazo"
        elif ult_lead is None or ult_lead <= prim:
            grupo = "nunca"
        elif (ult_ia > ult_lead and (a["equipe_ult"] is None or ult_ia > a["equipe_ult"]) and ult_ia <= limite
              and not r["desq"] and r["assinado_em"] is None):
            grupo = "parou"
        else:
            grupo = "seguiu"
        toque = r["prim_toque"]
        saida.append({"id_escritorio": r["esc"], "escritorio": nomes.get(r["esc"], "?"), "etapa": r["fase_atual"], "grupo": grupo, "parada": a.get("parada"),
                      "n": 1, "concluidos": int(bool(r["concluido"])), "etiquetados": int(bool(r["etiquetado"])),
                      "com_toque": int(toque is not None),
                      "voltaram": int(toque is not None and ult_lead is not None and ult_lead > toque)})
    return saida


def _pct(parte: int, todo: int) -> float | None:
    return round(100 * parte / todo, 1) if todo else None


def resumir(linhas: list[Any]) -> dict[str, Any]:
    """Soma as linhas (escritório, etapa, grupo) nos números do cartão. A conta é sobre quem já passou das 24 h."""
    grupos = dict.fromkeys(GRUPOS, 0)
    fases: dict[str, int] = {}
    pontos: dict[str, dict[str, int]] = {}          # etapa em que parou -> {assunto da pergunta sem resposta: leads}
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
            ponto = "abertura" if r["grupo"] == "nunca" else fase
            par = pontos.setdefault(ponto, {})
            par[r.get("parada") or "outra"] = par.get(r.get("parada") or "outra", 0) + r["n"]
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
        # 20/12 (dono): a etapa, na ordem do funil, e em qual pergunta da IA o lead parou de responder
        "pontos": [{"ponto": p, "nome": NOMES_PONTO.get(p, p), "n": sum(v.values()), "pct": _pct(sum(v.values()), nao),
                    "perguntas": [{"assunto": a, "nome": NOMES_PERGUNTA.get(a, a), "n": n}
                                  for a, n in sorted(v.items(), key=lambda kv: -kv[1])]}
                   for p, v in sorted(pontos.items(), key=lambda kv: ORDEM_PONTO.index(kv[0]) if kv[0] in ORDEM_PONTO else 99)],
        # Conta com poucos leads (1 de 1 = 100%) vai para o fim: a % dela ainda não diz nada.
        "escritorios": sorted(escritorios.values(), key=lambda e: (e["leads"] < BASE_MINIMA, -(e["pct"] or 0), -e["leads"])),
    }


def calcular(base: Any, periodo: str, escritorio: str | None, *filtros: Any) -> dict[str, Any]:
    """`filtros`: produto, origem, sistema, atendimento."""
    agora = datetime.now(timezone.utc)
    ini, fim = calc.limites(periodo, agora)
    r = resumir(linhas_da_base(base, ini, fim, escritorio, filtros, agora))
    return {**r, "periodo": periodo, "nome_periodo": calc.nome_do_periodo(periodo), "horas": HORAS,
            "etiqueta": automacoes.ETIQUETA_NUNCA_RESPONDEU}


@api.get("")
async def sem_resposta(pedido: Request, periodo: str = "7d", escritorio: str | None = None, produto: str | None = None,
                       origem: str | None = None, sistema: str = "todos", atendimento: str | None = None,
                       fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    periodo, escritorio, produto, origem, sistema, atendimento = _conferir_filtros(
        periodo, escritorio, produto, origem, sistema, atendimento)
    sistema = "nativo" if sistema == "todos" else sistema       # importado só quando o filtro pede
    base = placar_base.base()
    if not base.pronto:
        placar_base.iniciar(_repo(pedido).pool)
        return {"preparando": True}
    return calcular(base, periodo, escritorio, produto, origem, sistema, atendimento)
