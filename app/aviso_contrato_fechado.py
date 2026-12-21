"""Aviso "contrato assinado" também para o contrato que NÃO passou pela ZapSign do sistema (dono, 18/12: o painel
mostrava 6 contratos hoje e o grupo de alerta só recebeu o da ZapSign).

Conta como fechado pela MESMA regra do Placar e do Dashboard (app/gestao/metricas._fechados): contrato do sistema,
card em assinado, card que a equipe moveu para contrato, assinatura vista na conversa ou conferido "assinou". O
contrato da ZapSign do sistema já tem o aviso dele (depois do resumo); aqui entram só os outros.

A cada VARREDURA_S, nas contas com o aviso "contrato assinado" ligado: lead que fechou nas últimas JANELA_H horas,
sem contrato assinado no sistema e sem aviso de contrato assinado ainda, ganha a ação 'aviso_contrato_fechado' (uma por
lead): a IA faz o resumo do caso (prompt do produto, custo na conta do cliente) e o aviso vai para o grupo de alerta.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

log = logging.getLogger("agentesia.aviso_contrato_fechado")

VARREDURA_S = float(os.environ.get("AGENTESIA_AVISO_FECHADO_S", "180"))
JANELA_H = float(os.environ.get("AGENTESIA_AVISO_FECHADO_JANELA_H", "6"))


# 20/12: quem pode ter fechado na janela, numa ida só para todas as contas. Todo sinal de fechamento (contrato, etapa,
# card, conferido, mensagem "assinei") deixa rastro com data; lead sem nenhum rastro na janela não fechou nela. Antes a
# varredura refazia a conta do Placar em TODOS os leads de cada conta a cada 3 minutos (1,4 s por conta, quase sempre
# para não achar nada).
_CANDIDATOS = """
    select l.id_escritorio::text as esc, array_agg(l.id) as ids
      from agentesia_leads l
     where l.id_escritorio = any($1::uuid[]) and l.id in (
        select x.id from agentesia_leads x
         where x.id_escritorio = any($1::uuid[]) and x.atualizado_em > now() - make_interval(secs => $2)
        union select h.id_lead from agentesia_lead_etapas h
         where h.id_escritorio = any($1::uuid[]) and h.criado_em > now() - make_interval(secs => $2)
        union select c.id_lead from agentesia_crm_espelho c
         where c.id_escritorio = any($1::uuid[]) and c.atualizado_em_helena > now() - make_interval(secs => $2)
        union select k.id_lead from agentesia_contratos k
         where k.id_escritorio = any($1::uuid[]) and k.atualizado_em > now() - make_interval(secs => $2)
        union select v.id_lead from agentesia_eventos v
         where v.id_escritorio = any($1::uuid[]) and v.criado_em > now() - make_interval(secs => $2)
        union select m.id_lead from agentesia_mensagens m
         where m.id_escritorio = any($1::uuid[]) and m.enviada_em > now() - make_interval(secs => $2)
           and m.autor in ('lead', 'humano'))
     group by 1"""


def _sql() -> str:
    from app.gestao.rotas_relatorios import _lead_sql
    # A mesma regra de app/gestao/metricas._fechados (o _lead_sql já tira os leads de teste), só nos candidatos.
    return ("with f as (select n.id, n.assinado_em as quando from ("
            + _lead_sql("l.id_escritorio = $1::uuid and l.id = any($3::uuid[])")
            + """ select id, assinado_em from n where assinado) n)
        select f.id::text as id_lead from f
         where f.quando > now() - make_interval(secs => $2)
           and not exists (select 1 from agentesia_contratos k where k.id_lead = f.id and k.situacao = 'assinado')
           and not exists (select 1 from agentesia_acoes a where a.id_lead = f.id
                            and (a.tipo = 'aviso_contrato_fechado'
                                 or (a.tipo in ('preparar_aviso', 'notificar')
                                     and a.dados->>'evento' in ('contrato_assinado', 'etapa:contrato_assinado'))))""")


async def varrer(pool: Any, janela_h: float = JANELA_H) -> int:
    """Põe na fila o aviso dos contratos fechados fora do sistema. Devolve quantos."""
    contas = await pool.fetch(
        """select distinct id_escritorio::text from agentesia_notificacoes
           where id_escritorio in (select e.id from agentesia_escritorios e where e.situacao = 'ativo') and habilitada and tipo_evento in ('contrato_assinado', 'etapa:contrato_assinado')""")
    if not contas:
        return 0
    total = 0
    sql = _sql()
    for conta in await pool.fetch(_CANDIDATOS, [c["id_escritorio"] for c in contas], janela_h * 3600):
        esc = conta["esc"]
        try:
            leads = await pool.fetch(sql, esc, janela_h * 3600, conta["ids"])
        except Exception:
            log.exception("varredura de contrato fechado falhou na conta %s", esc)
            continue
        for linha in leads:
            feito = await pool.fetchval(
                """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                   values ($1::uuid, $2::uuid, 'aviso_contrato_fechado', $3, '{}'::jsonb)
                   on conflict (chave_unica) do nothing returning id""", esc, linha["id_lead"], f"{linha['id_lead']}:contrato_fechado")
            total += 1 if feito else 0
    return total


async def rodar(pool: Any) -> None:
    while True:
        try:
            n = await varrer(pool)
            if n:
                log.info("contrato fechado fora do sistema: %s aviso(s) na fila", n)
        except Exception:
            log.exception("falha na varredura de contrato fechado")
        await asyncio.sleep(VARREDURA_S)
