"""Ao vivo com a IA (dono, 17/12): função da conta do escritório (menu entre Atendimento e CRM), do plano Ouro para cima.
Os leads que a IA está atendendo agora, cada um com o progresso da etapa e o que falta ("80%: falta e-mail e CEP"), a
situação da IA (atendendo, passou para a equipe, desativada) e a conversa para abrir o atendimento na hora certa.

Só leitura (select simples no pool; nada de SET de sessão).

GET /api/ao-vivo?horas=24      leads do escritório da sessão com conversa nas últimas `horas`, com o progresso
GET /api/ao-vivo/followup      leads concluídos ou com follow-up na fila: etapa, toque da cadência e o que falta
GET /api/ao-vivo/tempo-real    mapa ao vivo da conta: com quem a IA fala agora e o que está fazendo (rotas_tempo_real)
GET /api/ao-vivo/{id_lead}     conversa recente + checklist da etapa (a tela repete a cada 8 s)

17/12 (dono): lead concluído por falta de interação (app/conclusao.py) sai do Ao vivo e aparece na aba Follow-up.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app import conclusao
from app.cerebro.catalogo import contrato_por_caso
from app.contrato import assinador, escolha
from app.followup import regras as regras_fu
from app.gestao import progresso_ia
from app.gestao.cache_curto import CacheCurto
from app.gestao.leads_de_teste import lead_de_teste
from app.gestao.rotas import TODOS, Contexto, _repo
from app.gestao.rotas_placar import produto_sql


_UUID = re.compile(r"[0-9a-fA-F-]{36}")
LIMITE = 400
_FORA_DA_TELA = ("desqualificado", "assinado")


def agora() -> datetime:
    return datetime.now(timezone.utc)


def _json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            return {}
    return valor if isinstance(valor, dict) else {}


def situacao_ia(estado: str | None, motivo: str | None) -> tuple[str, str | None]:
    """("ativa" | "desativada" | "com_a_equipe", texto do motivo). Desativada = a equipe desligou a IA (botão, painel,
    etiqueta "IA Desativada") ou o motor desligou por lead suspeito; com a equipe = a própria IA passou o lead (pediu
    pessoa, sinal, análise, travas)."""
    from app import ia_controle
    if estado != "pausado":
        return "ativa", None
    if motivo in (ia_controle.MOTIVO, ia_controle.MOTIVO_SUSPEITO):
        return "desativada", ("Desligada por suspeita de robô" if motivo == ia_controle.MOTIVO_SUSPEITO
                              else "IA desativada pela equipe")
    texto = {"pediu_humano": "Lead pediu para falar com a equipe"}.get(motivo or "")
    if not texto and (motivo or "").startswith(("sinal:", "analise_manual:")):
        texto = "IA passou o lead para análise da equipe"
    return "com_a_equipe", texto or "IA passou o lead para a equipe"


def analise_humana(estado: str | None, motivo: str | None, fase: str | None = None) -> bool:
    """A própria IA saiu e pediu a equipe (a etiqueta "🙋 Análise Humana"): sinal, análise, pedido de pessoa ou contrato com
    correção repetida. Quem a equipe assumiu ou desligou por conta própria não entra (dono, 21/12: filtro do painel)."""
    if estado != "pausado":
        return False
    motivo = motivo or ""
    return fase == "analise" or motivo in ("pediu_humano", "contrato_correcao_repetida") \
        or motivo.startswith(("sinal:", "analise_manual:"))


def _motivo_da_analise(motivo: str | None) -> str:
    """O motivo com o nome do aviso ("Não sabe ler"), para o cartão."""
    from app import notificacoes
    motivo = motivo or ""
    return {"pediu_humano": "Pediu para falar com a equipe", "contrato_correcao_repetida": "Dados do contrato com erro repetido",
            "sinal:analise_humana": "A IA pediu análise da equipe"
            }.get(motivo) or notificacoes.NOMES_DE_EVENTO.get(motivo) or "A IA pediu análise da equipe"


def _iso(momento: Any) -> str | None:
    return momento.isoformat() if momento else None


async def _contexto_dos_leads(pool: Any, linhas: list[Any]) -> tuple[dict[str, dict], dict[str, dict], dict[str, dict]]:
    """Fatos vigentes por lead, config por agente e config da ZapSign por escritório (3 consultas para a lista toda)."""
    ids_lead = [r["id"] for r in linhas]
    ids_agente = list({r["id_agente"] for r in linhas if r["id_agente"]})
    ids_esc = list({r["id_escritorio"] for r in linhas})
    # Em sequência de propósito: o pool do banco é pequeno (no máximo 2 conexões por carga, ver o vigia de saúde).
    fatos_linhas = await pool.fetch(
        """select id_lead, chave, valor from agentesia_lead_fatos
            where id_lead = any($1::uuid[]) and substituido_em is null order by criado_em""", ids_lead)
    agentes = await pool.fetch("select id, produto, config from agentesia_agentes where id = any($1::uuid[])", ids_agente)
    zapsign = await pool.fetch(
        "select id_escritorio, tipo, config from agentesia_integracoes where tipo in ('zapsign', 'tramitasign') and id_escritorio = any($1::uuid[])",
        ids_esc)
    fatos: dict[str, dict] = {}
    for f in fatos_linhas:
        fatos.setdefault(str(f["id_lead"]), {})[f["chave"]] = progresso_ia._valor(f["valor"])
    por_agente = {str(a["id"]): {"produto": a["produto"], "config": _json(a["config"])} for a in agentes}
    configs: dict[str, dict] = {}
    for z in zapsign:
        configs.setdefault(str(z["id_escritorio"]), {})[z["tipo"]] = z["config"]
    por_esc = {ident: assinador.unir(c) for ident, c in configs.items()}
    return fatos, por_agente, por_esc


def _progresso(r: Any, fatos: dict, agentes: dict, zapsign: dict) -> dict[str, Any]:
    agente = agentes.get(str(r["id_agente"]), {})
    config, id_agente = zapsign.get(str(r["id_escritorio"])), str(r["id_agente"] or "")
    return progresso_ia.progresso(
        codigo_etapa=r["etapa"], produto=agente.get("produto"), config_agente=agente.get("config"),
        fatos=fatos.get(str(r["id"]), {}), telefone=r["telefone"],
        obrigatorios_contrato=progresso_ia.obrigatorios_do_modelo(config, id_agente),
        modelos_contrato=escolha.modelos_por_caso(config, id_agente, contrato_por_caso(agente.get("config"))))


def _sql_leads(onde: str, limite: int) -> str:
    return f"""
select l.id, l.id_escritorio, l.id_agente, l.estado, l.motivo_estado, l.pausado_ate, l.id_sessao_helena,
       l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em, l.criado_em,
       ct.nome, ct.telefone_normalizado as telefone, et.codigo as etapa, es.nome as escritorio, ag.nome as agente,
       {produto_sql('l')} as produto,
       um.autor as ultimo_autor, um.texto as ultimo_texto, um.tipo as ultimo_tipo, um.enviada_em as ultima_em
  from agentesia_leads l
  join agentesia_contatos ct on ct.id = l.id_contato
  join agentesia_escritorios es on es.id = l.id_escritorio
  left join agentesia_agentes ag on ag.id = l.id_agente
  left join agentesia_agente_etapas et on et.id = l.id_etapa
  left join lateral (select m.autor, m.texto, m.tipo, m.enviada_em from agentesia_mensagens m
                      where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano')
                      order by m.enviada_em desc limit 1) um on true
 where {onde}
 order by greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) desc nulls last
 limit {limite}"""


async def _listar(pool: Any, horas: int, escritorio: str | None) -> dict[str, Any]:
    horas = min(max(horas, 1), 24 * 7)
    linhas = await pool.fetch(_sql_leads(
        "l.estado in ('ativo', 'pausado') and greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) >= $1 "
        f"and ($2::uuid is null or l.id_escritorio = $2::uuid) and not {lead_de_teste('l')} "
        f"and not {conclusao.concluido_sql('l')}", LIMITE),
        agora() - timedelta(hours=horas), escritorio)
    fatos, agentes, zapsign = await _contexto_dos_leads(pool, linhas) if linhas else ({}, {}, {})
    leads = []
    for r in linhas:
        prog = _progresso(r, fatos, agentes, zapsign)
        if prog["fase"] in _FORA_DA_TELA:
            continue
        leads.append({
            "id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"],
            "escritorio": r["escritorio"], "id_escritorio": str(r["id_escritorio"]), "agente": r["agente"],
            "produto": r["produto"], "etapa": r["etapa"], **{k: prog[k] for k in ("fase", "nome_fase", "pct", "feitos", "total", "faltam")},
            "com_a_equipe": r["estado"] == "pausado",
            **dict(zip(("situacao_ia", "motivo_pausa"), situacao_ia(r["estado"], r["motivo_estado"]))),
            "analise_humana": (na_analise := analise_humana(r["estado"], r["motivo_estado"], prog["fase"])),
            "motivo_analise": _motivo_da_analise(r["motivo_estado"]) if na_analise else None,
            "pausado_ate": _iso(r["pausado_ate"]), "tem_atendimento": bool(r["id_sessao_helena"]),
            # Quem falou por último: "lead" = esperando a IA (ou a equipe); "ia" = a IA esperando o lead.
            "ultimo_autor": r["ultimo_autor"], "ultima_em": _iso(r["ultima_em"]),
            "ultimo_texto": (r["ultimo_texto"] or ("[" + (r["ultimo_tipo"] or "mídia") + "]"))[:160] if r["ultimo_autor"] else None,
        })
    contagem = {f: sum(1 for x in leads if x["fase"] == f) for f in ("sdr", "closer", "analise", "contratos", "assinatura")}
    contagem |= {s: sum(1 for x in leads if x["situacao_ia"] == s) for s in ("ativa", "desativada", "com_a_equipe")}
    contagem["analise_humana"] = sum(1 for x in leads if x["analise_humana"])
    return {"liberado": True, "leads": leads, "contagem": contagem, "horas": horas, "limite": LIMITE,
            "agora": agora().isoformat()}


_SQL_FOLLOWUP = f"""
select l.id, {conclusao.concluido_em_sql('l')} as concluido_em,
       (select e.detalhe->>'motivo' from agentesia_eventos e where e.id_lead = l.id and e.tipo = '{conclusao.EVENTO}'
         order by e.criado_em desc limit 1) as motivo_conclusao,
       prox.passo as proximo_passo, prox.agendado_para as proximo_em,
       (select count(*) from agentesia_followups g where g.id_lead = l.id and g.situacao = 'enviado'
         and g.enviado_em > coalesce(l.ultima_mensagem_lead_em, '-infinity'::timestamptz)) as enviados,
       (select max(g.enviado_em) from agentesia_followups g where g.id_lead = l.id and g.situacao = 'enviado') as ultimo_toque_em
  from agentesia_leads l
  left join lateral (select f.passo, f.agendado_para from agentesia_followups f
                      where f.id_lead = l.id and f.situacao in ('pendente', 'reservado')
                      order by f.agendado_para limit 1) prox on true
 where (l.estado = 'ativo' or l.motivo_estado = 'sem_resposta_followup')
   and ($1::uuid is null or l.id_escritorio = $1::uuid)
   and greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) >= now() - interval '45 days'
   and (prox.passo is not null or {conclusao.concluido_sql('l')})
 order by coalesce(prox.agendado_para, 'infinity'::timestamptz)
 limit {LIMITE}"""


async def _followup(pool: Any, escritorio: str | None) -> dict[str, Any]:
    """Leads concluídos (sem falar há 24 h) ou com follow-up na fila: etapa, toque da cadência, próximo envio e o que
    falta. Os concluídos não aparecem no Ao vivo."""
    linhas_fu = await pool.fetch(_SQL_FOLLOWUP, escritorio)
    info = {str(r["id"]): r for r in linhas_fu}
    if not info:
        return {"liberado": True, "leads": [], "contagem": {}, "limite": LIMITE, "agora": agora().isoformat()}
    linhas = await pool.fetch(_sql_leads(f"l.id = any($1::uuid[]) and not {lead_de_teste('l')}", LIMITE), list(info))
    fatos, agentes, zapsign = await _contexto_dos_leads(pool, linhas) if linhas else ({}, {}, {})
    leads = []
    for r in linhas:
        prog = _progresso(r, fatos, agentes, zapsign)
        if prog["fase"] in _FORA_DA_TELA:          # desqualificado e assinado: concluídos, mas sem cadência para mostrar
            continue
        fu = info[str(r["id"])]
        config = regras_fu.Config.de((agentes.get(str(r["id_agente"]), {}).get("config") or {}).get("followup"))
        total = len(config.passos)
        proximo = fu["proximo_passo"]
        leads.append({
            "id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"], "escritorio": r["escritorio"],
            "id_escritorio": str(r["id_escritorio"]), "agente": r["agente"], "produto": r["produto"], "etapa": r["etapa"],
            **{k: prog[k] for k in ("fase", "nome_fase", "pct", "feitos", "total", "faltam")},
            **dict(zip(("situacao_ia", "motivo_pausa"), situacao_ia(r["estado"], r["motivo_estado"]))),
            "com_a_equipe": r["estado"] == "pausado", "tem_atendimento": bool(r["id_sessao_helena"]),
            "pausado_ate": _iso(r["pausado_ate"]),
            "ultimo_autor": r["ultimo_autor"], "ultima_em": _iso(r["ultima_em"]),
            "ultimo_texto": (r["ultimo_texto"] or ("[" + (r["ultimo_tipo"] or "mídia") + "]"))[:160] if r["ultimo_autor"] else None,
            "concluido": bool(fu["concluido_em"]), "concluido_em": _iso(fu["concluido_em"]),
            "motivo_conclusao": fu["motivo_conclusao"] if fu["concluido_em"] else None,
            "toque": (proximo + 1) if proximo is not None and proximo < total else None, "toques": total,
            "enviados": int(fu["enviados"] or 0), "proximo_em": _iso(fu["proximo_em"]) if proximo is not None and proximo < total else None,
            "ultimo_toque_em": _iso(fu["ultimo_toque_em"]),
        })
    leads.sort(key=lambda x: (x["proximo_em"] or "9999"))
    contagem = {f: sum(1 for x in leads if x["fase"] == f) for f in ("sdr", "closer", "analise", "contratos", "assinatura")}
    contagem["concluidos"] = sum(1 for x in leads if x["concluido"])
    return {"liberado": True, "leads": leads, "contagem": contagem, "limite": LIMITE, "agora": agora().isoformat()}


async def _detalhe(pool: Any, id_lead: str, escritorio: str | None) -> dict[str, Any]:
    if not _UUID.fullmatch(id_lead):
        raise HTTPException(404, "Lead não encontrado.")
    r = await pool.fetchrow(_sql_leads("l.id = $1::uuid and ($2::uuid is null or l.id_escritorio = $2::uuid)", 1),
                            id_lead, escritorio)
    if not r:
        raise HTTPException(404, "Lead não encontrado.")
    fatos, agentes, zapsign = await _contexto_dos_leads(pool, [r])
    prog = _progresso(r, fatos, agentes, zapsign)
    mensagens = await pool.fetch(
        """select * from (select id, autor, tipo, texto, texto_extraido, url_midia, enviada_em from agentesia_mensagens
                           where id_lead = $1::uuid and autor in ('lead', 'ia', 'humano')
                           order by enviada_em desc limit 60) x order by enviada_em""", id_lead)
    return {
        "id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"], "escritorio": r["escritorio"],
        "id_escritorio": str(r["id_escritorio"]), "agente": r["agente"], "produto": r["produto"], "etapa": r["etapa"],
        "estado": r["estado"], "com_a_equipe": r["estado"] == "pausado", "tem_atendimento": bool(r["id_sessao_helena"]),
        **dict(zip(("situacao_ia", "motivo_pausa"), situacao_ia(r["estado"], r["motivo_estado"]))),
        "pausado_ate": _iso(r["pausado_ate"]), **prog,
        "mensagens": [{"id": str(m["id"]), "autor": m["autor"], "tipo": m["tipo"],
                       "texto": m["texto"] or m["texto_extraido"], "midia": bool(m["url_midia"]),
                       "em": _iso(m["enviada_em"])} for m in mensagens],
    }


# ------------------------------------------------------------------------------------------------ escritório
# 17/12 (dono): o cliente vê a tela do plano Ouro para cima (Ouro, Diamante). Abaixo, a tela mostra o aviso do plano.
# Mesma régua do Resumo do contrato (cobranca.libera_no_plano: conta sem plano gravado, legado, fica liberada).
api = APIRouter(prefix="/api/ao-vivo")
# O trilho, o pop-up e a Visão geral (e cada atendente com a tela aberta) pedem a mesma lista a cada poucos segundos:
# ela fica 10 s em memória por escritório e período. Qualquer escrita no painel limpa (cache_curto.LimparAoEscrever).
_CACHE_LISTA = CacheCurto(10)
_PLANO = CacheCurto(60)              # a tela Tempo real pergunta a cada 2 s e o trilho a cada 20 s: o plano não vai ao banco toda vez
SEM_PLANO = "Ao vivo com a IA está disponível a partir do plano Ouro. Fale com a equipe LawChat para mudar de plano."


async def _liberado(pool: Any, id_escritorio: str) -> bool:
    from app import cobranca
    return await _PLANO.obter(id_escritorio, lambda: cobranca.libera_no_plano(pool, id_escritorio, cobranca.PLANO_OURO))


@api.get("")
async def ao_vivo_escritorio(pedido: Request, horas: int = 24, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if not await _liberado(pool, ctx.escritorio()):
        return {"liberado": False, "aviso": SEM_PLANO, "leads": [], "contagem": {}, "horas": horas, "limite": LIMITE,
                "agora": agora().isoformat()}
    esc = ctx.escritorio()
    return await _CACHE_LISTA.obter((esc, min(max(horas, 1), 24 * 7)), lambda: _listar(pool, horas, esc))


@api.get("/followup")
async def followup_escritorio(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if not await _liberado(pool, ctx.escritorio()):
        return {"liberado": False, "aviso": SEM_PLANO, "leads": [], "contagem": {}, "limite": LIMITE, "agora": agora().isoformat()}
    esc = ctx.escritorio()
    return await _CACHE_LISTA.obter((esc, "followup"), lambda: _followup(pool, esc))


@api.get("/tempo-real")
async def tempo_real_escritorio(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    from app.gestao import rotas_tempo_real
    pool = _repo(pedido).pool
    if not await _liberado(pool, ctx.escritorio()):
        return {"liberado": False, "aviso": SEM_PLANO, "leads": [], "agentes": [], "fica_s": rotas_tempo_real.FICA_S}
    return {"liberado": True, **await rotas_tempo_real.do_escritorio(pool, ctx.escritorio())}


@api.get("/{id_lead}")
async def lead_ao_vivo_escritorio(id_lead: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if not await _liberado(pool, ctx.escritorio()):
        raise HTTPException(403, SEM_PLANO)
    return await _detalhe(pool, id_lead, ctx.escritorio())
