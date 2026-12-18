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


def _sql() -> str:
    from app.gestao.leads_de_teste import leads_de_teste_cte
    from app.gestao.metricas import _fechados
    return ("with " + leads_de_teste_cte("l.id_escritorio = $1::uuid") + ", f as (" + _fechados() + """)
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
           where habilitada and tipo_evento in ('contrato_assinado', 'etapa:contrato_assinado')""")
    total = 0
    sql = _sql()
    for conta in contas:
        esc = conta["id_escritorio"]
        try:
            leads = await pool.fetch(sql, esc, janela_h * 3600)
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
