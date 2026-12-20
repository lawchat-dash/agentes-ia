"""Concluir o lead parado (dono, 17/12: "função master da IA").

A fila de atendimento da equipe fica só com quem está conversando. Concluímos o atendimento na Helena
(PUT chat/v1/session/{id}/complete, reactivateOnNewMessage=true: se o lead voltar a falar, ele reabre e a IA volta):

- 24 h sem resposta: a IA (ou a automação) falou por último há 24 h e o lead não respondeu. Vale também para quem
  nunca respondeu. Antes de concluir vai a nota "Lead concluído por falta de interação".
- Desqualificado: a IA encerrou a conversa (etapa desqualificado) e o lead não respondeu em 15 min. Vale também depois
  da despedida, quando o motor já encerrou o lead (motivo desqualificado:fim): até 19/12 esses ficavam abertos.
- Follow-up de lead já concluído: cada toque pode reabrir o atendimento; 10 min depois ele é concluído de novo, sem
  nova nota. O follow-up segue a cadência normal com o lead concluído.

Nunca conclui: lead com a equipe (estado fora do ativo, exceto os de MOTIVOS_DA_IA), equipe falando por último,
contrato assinado, agente fora do ar ou em teste, escritório com a IA desligada, leads de teste.

O estado "concluído" não tem coluna própria: é o evento 'lead_concluido' depois da última mensagem do lead
(concluido_sql). Quando o lead fala, a última mensagem dele passa a ser mais nova e ele volta a estar aberto.

Desligar: AGENTESIA_CONCLUIR_LEADS=0 (todos) ou config do escritório "concluir_sem_interacao": false.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

HORAS_SEM_RESPOSTA = 24
MIN_DESQUALIFICADO = 15
MIN_RECONCLUIR = 10
EVENTO = "lead_concluido"
INTERVALO_S = 120          # confere de 2 em 2 min (o laço do follow-up roda mais vezes)
LIMITE_POR_RODADA = 60     # no máximo 60 por rodada: o acúmulo da primeira vez sai aos poucos, sem pesar na Helena
_ultima_rodada = 0.0
# Lead fora do ativo porque a própria IA terminou (não porque a equipe assumiu): também é concluído.
MOTIVOS_DA_IA = ("sem_resposta_followup", "desqualificado:fim")

NOTA_SEM_INTERACAO = ("🔒 Lead concluído por falta de interação: 24 h sem resposta. O follow-up continua normalmente; "
                      "se o lead responder, o atendimento reabre sozinho e a IA volta a atender.")
# Cadência terminada, ou lead antigo que nunca teve follow-up: a nota não promete toque que não existe (19/12).
NOTA_SEM_FOLLOWUP = ("🔒 Lead concluído por falta de interação: 24 h sem resposta. Não há mais follow-up agendado; "
                     "se o lead responder, o atendimento reabre sozinho e a IA volta a atender.")
NOTA_DESQUALIFICADO = ("🔒 Atendimento concluído: lead desqualificado e conversa encerrada. Se ele voltar a falar, "
                       "o atendimento reabre sozinho.")

MOTIVOS = {"sem_interacao": "Concluído por falta de interação (24 h sem resposta)",
           "desqualificado": "Concluído: lead desqualificado",
           "followup": "Concluído de novo depois do follow-up"}


def ligado() -> bool:
    return os.environ.get("AGENTESIA_CONCLUIR_LEADS", "1").strip().lower() not in ("0", "false", "nao", "não", "off")


def concluido_sql(l: str = "l") -> str:
    """Expressão SQL (boolean): o lead do alias `l` está concluído (sem falar desde a última conclusão)."""
    return (f"exists (select 1 from agentesia_eventos ev_c where ev_c.id_lead = {l}.id and ev_c.tipo = '{EVENTO}' "
            f"and ev_c.criado_em > coalesce({l}.ultima_mensagem_lead_em, '-infinity'::timestamptz))")


def concluido_em_sql(l: str = "l") -> str:
    """Expressão SQL: quando o lead foi concluído neste ciclo (a primeira conclusão depois da última fala dele)."""
    return (f"(select min(ev_c.criado_em) from agentesia_eventos ev_c where ev_c.id_lead = {l}.id and ev_c.tipo = '{EVENTO}' "
            f"and ev_c.criado_em > coalesce({l}.ultima_mensagem_lead_em, '-infinity'::timestamptz))")


_DESQUALIFICADO = "(coalesce(et.codigo, '') = 'desqualificado' or coalesce(l.motivo_estado, '') = 'desqualificado:fim')"


def _candidatos() -> str:
    from app.gestao.leads_de_teste import lead_da_lawchat
    return f"""
select l.id, l.id_escritorio, um.enviada_em as ultima_saida, et.codigo as etapa,
       {concluido_sql('l')} as ja_concluido, {_DESQUALIFICADO} as desqualificado,
       exists (select 1 from agentesia_followups f where f.id_lead = l.id and f.situacao in ('pendente', 'reservado')) as tem_followup
  from agentesia_leads l
  join agentesia_escritorios es on es.id = l.id_escritorio
  join agentesia_agentes ag on ag.id = l.id_agente
  left join agentesia_agente_etapas et on et.id = l.id_etapa
  join lateral (select m.autor, m.enviada_em from agentesia_mensagens m
                 where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano', 'automacao')
                 order by m.enviada_em desc limit 1) um on true
 where l.id_sessao_helena is not null and not {lead_da_lawchat('l')}
   and (l.estado = 'ativo' or l.motivo_estado = any($5::text[]))
   and greatest(l.ultima_resposta_ia_em, l.ultima_mensagem_lead_em, l.criado_em) > now() - interval '45 days'
   and es.situacao = 'ativo' and not es.ia_desligada
   and coalesce(es.config->>'concluir_sem_interacao', 'true') <> 'false'
   and ag.situacao = 'ativo' and coalesce(ag.modo, '') <> 'teste'
   and coalesce(et.codigo, '') not like '%assinad%'
   and not exists (select 1 from agentesia_contratos k where k.id_lead = l.id and k.situacao = 'assinado')
   and um.autor in ('ia', 'automacao')
   and um.enviada_em > now() - interval '45 days'
   -- ainda não concluído depois desta última mensagem
   and not exists (select 1 from agentesia_eventos e where e.id_lead = l.id and e.tipo = '{EVENTO}'
                    and e.criado_em > um.enviada_em)
   -- já pedido para esta mesma mensagem (na fila, pulado ou falhou): a chave única não deixaria entrar de novo, mas a
   -- linha ocupava uma das vagas da rodada. Uma conta com o token recusado travava a conclusão de todas as outras.
   and not exists (select 1 from agentesia_acoes a where a.id_lead = l.id and a.tipo = 'concluir_atendimento'
                    and (a.dados->>'desde')::timestamptz = um.enviada_em)
   and (um.enviada_em <= now() - make_interval(hours => $1)
        or ({_DESQUALIFICADO} and um.enviada_em <= now() - make_interval(mins => $2))
        or ({concluido_sql('l')} and um.enviada_em <= now() - make_interval(mins => $3)))
 order by um.enviada_em
 limit $4"""


def _motivo(linha: Any) -> str:
    if linha["ja_concluido"]:
        return "followup"
    if linha["desqualificado"]:
        return "desqualificado"
    return "sem_interacao"


def _nota(motivo: str, tem_followup: bool) -> str | None:
    if motivo == "followup":
        return None
    if motivo == "desqualificado":
        return NOTA_DESQUALIFICADO
    return NOTA_SEM_INTERACAO if tem_followup else NOTA_SEM_FOLLOWUP


async def enfileirar(pool: Any, limite: int = LIMITE_POR_RODADA, sempre: bool = True) -> int:
    """Põe na fila de ações (agentesia_acoes) a conclusão dos leads parados. Devolve quantos entraram.
    sempre=False: só se já passou INTERVALO_S desde a última rodada (o laço do follow-up chama assim)."""
    global _ultima_rodada
    if not ligado():
        return 0
    if not sempre and time.monotonic() - _ultima_rodada < INTERVALO_S:
        return 0
    _ultima_rodada = time.monotonic()
    linhas = await pool.fetch(_candidatos(), HORAS_SEM_RESPOSTA, MIN_DESQUALIFICADO, MIN_RECONCLUIR, limite,
                              list(MOTIVOS_DA_IA))
    feitos = 0
    for r in linhas:
        motivo = _motivo(r)
        nota = _nota(motivo, r["tem_followup"])
        feito = await pool.fetchval(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
               values ($1, $2, 'concluir_atendimento', $3, $4::jsonb) on conflict (chave_unica) do nothing returning true""",
            r["id_escritorio"], r["id"], f"{r['id']}:concluir:{r['ultima_saida'].isoformat()}",
            json.dumps({"motivo": motivo, "nota": nota, "desde": r["ultima_saida"].isoformat()}, ensure_ascii=False))
        feitos += bool(feito)
    return feitos
