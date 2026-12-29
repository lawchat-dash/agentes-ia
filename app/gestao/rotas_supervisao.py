"""Supervisão do Atendimento (dono, 27/12): a versão nova da aba Atendimento. As regras (o que fazer, ordem, grupos) estão
em app/gestao/supervisao.py; aqui é a leitura do banco e as rotas.

GET    /api/supervisao/versao               a versão nova está liberada para quem pede? Qual abre primeiro?
GET    /api/supervisao                      quem espera uma pessoa ("Fale agora") e os contratos que ainda não fecharam
GET    /api/supervisao/pulso                mudou alguma coisa na plataforma desde a última vez?
GET    /api/supervisao/busca?q=             qualquer lead da conta, por nome ou telefone, e onde ele está
GET    /api/supervisao/{id_lead}            o que já sabemos do caso e o que falta
POST   /api/supervisao/{id_lead}/resolvido  tira o lead da lista (volta sozinho se ele escrever de novo)
DELETE /api/supervisao/{id_lead}/resolvido  desfaz (o "Já resolvi" e o "Lembrar depois")
POST   /api/supervisao/{id_lead}/lembrar    tira o lead da lista até a hora escolhida (dono, 28/12)
POST   /api/supervisao/{id_lead}/ia         devolve a conversa para a IA (dono, 28/12)

Quem espera uma pessoa:
  - IA fora da conversa (passou para a equipe, foi desligada ou a equipe assumiu) e o lead falou por último;
  - a IA passou para a equipe, avisou o lead e ninguém da equipe falou depois;
  - o contrato não saiu e a equipe precisa fazer;
  - a IA da conta ou do número está desligada e o lead falou por último;
  - a IA está ligada e não respondeu em 15 min (rede de segurança: quase nunca acontece);
  - deu sinal de risco à vida e ninguém da equipe falou depois: entra mesmo com a IA conversando, desqualificado ou assinado.
Não entra: caso já assinado, desqualificado ou resolvido no CRM; "ok, obrigado" depois da equipe; quem a equipe marcou
como resolvido; conversa em andamento (a equipe falou agora há pouco), por 10 minutos; quem pediu um tempo, com a IA
desligada, até a hora que combinou; número sem agente, com o agente ainda em teste, bloqueado no filtro, da LawChat ou do
próprio escritório.
"Com a equipe" (28/12): quem uma pessoa assumiu na plataforma ou respondeu por último. Sai sozinho das outras abas.

Só leitura do banco; as escritas são as marcas de "Já resolvi" e "Lembrar depois", no histórico (agentesia_alteracoes), sem
tabela nova. Devolver para a IA passa pelo mesmo serviço do botão da conversa (app/ia_controle.mudar_ia).
A situação da conversa na plataforma (já encerrada? com quem está?) chega na hora pelos avisos dela (dono, 29/12:
app/atendimento_helena.py) e é conferida em segundo plano, pouca coisa por vez; se ela não responder, a lista sai só com o banco.

Quem vê: todas as contas com o Ao vivo (Ouro para cima), desde 28/12 (dono). A tela de antes saiu do painel.
Config "supervisao": "atual" no escritório segura uma conta no trilho simples; AGENTESIA_SUPERVISAO_NOVA=0 segura todas.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app import atendimento_helena, conclusao
from app.followup.servico import _voltou_a_conversar
from app.gestao import placar_base, progresso_ia, supervisao as regra
from app.gestao.cache_curto import CacheCurto
from app.gestao.leads_de_teste import _chave, lead_da_lawchat, lead_de_teste
from app.gestao.rotas import TODOS, Contexto, _repo
from app.gestao.rotas_ao_vivo import _contexto_dos_leads, _iso, _liberado, _progresso, agora
from app.pipeline import contato_salvo_como_cliente

log = logging.getLogger(__name__)
api = APIRouter(prefix="/api/supervisao")

_UUID = re.compile(r"[0-9a-fA-F-]{36}")
LIMITE = 500                                 # a maior conta tinha 93 esperando e 211 antigos em todas (27/12)
MAX_ANTIGOS = 100
CONVERSANDO_MIN = 10                         # equipe e lead falando agora: só entra se ficar 10 min sem resposta
CONTRATO_DIAS = 15
RESOLVIDO, REABERTO = regra.RESOLVIDO, regra.REABERTO
_CARD_RESOLVIDO = ("assinado", "desqualificado", "nao_assinou")
_FASE_RESOLVIDA = ("desqualificado", "assinado")
# Pausas em que a equipe entrou por conta própria: a IA falar por último não quer dizer que alguém está esperando.
_DA_EQUIPE = ("desativada_pela_equipe", "lead_suspeito", "humano_assumiu")
_IA_FORA = ("ia_desligada", "desativada_pela_equipe")          # na conta inteira ou só nesta conversa
# Erro de contrato que se resolve sozinho ou que o lead resolve (mesma lista de banco/postgres.fatos_do_sistema).
_ERRO_PASSAGEIRO = ("email_recusado", "pedido_mais_novo", "fora_do_ar")
# Como terminou o turno que leu a última mensagem, quando ninguém ficou esperando: engano, despedida ou a conversa é da equipe
# (e "so_ruido:..."). Nos dois últimos, na época quem atendia era outro sistema. Calada por outro motivo (sem saldo, janela
# fechada, etapa sem texto) é lead esperando de verdade.
_NINGUEM_ESPERA = ("engano", "despedida_ja_dada", "equipe_respondeu", "equipe_atendendo", "modo_teste", "importado_n8n")


def _lista_sql(valores: Any) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _codigos(fase: str) -> str:
    return _lista_sql(c for c, f in progresso_ia._FASE.items() if f == fase)


_CHAVE_ETAPA = "regexp_replace(lower(coalesce(et.codigo, 'sdr')), '[^a-z]', '', 'g')"
_CARD = """left join lateral (select x.fase from agentesia_crm_espelho x where x.id_lead = {l}.id and not x.arquivado
                    order by x.atualizado_em_helena desc nulls last limit 1) cd on true"""
_ULTIMO_CONTRATO = """left join lateral (select k.situacao, coalesce(k.causa_erro, '') as causa, k.criado_em, k.gerado_em,
                             case when k.situacao = 'gerado' then nullif(btrim(k.link), '') end as link
                      from agentesia_contratos k where k.id_lead = {l}.id order by k.versao desc limit 1) k on true"""
# O que a IA anotou da conversa: sinal de risco à vida, até quando o lead pediu para esperar e quando disse que não quer seguir.
_AVISOS = f"""left join lateral (
    select max(v.criado_em) filter (where v.tipo in ({_lista_sql(regra.SINAIS_DE_RISCO)})) as risco_em,
           max(v.criado_em) filter (where v.tipo = 'lead_recusou_seguir') as recusou_em,
           max(v.criado_em) filter (where v.tipo = 'pausa_temporaria') as pediu_em,
           (array_agg(v.criado_em + substring(v.detalhe->>'horas' from '^[0-9]+')::int * interval '1 hour' order by v.criado_em desc)
              filter (where v.tipo = 'pausa_temporaria'))[1] as esperar_ate
      from agentesia_eventos v where v.id_lead = {{l}}.id
       and v.tipo in ('pausa_temporaria', 'lead_recusou_seguir', {_lista_sql(regra.SINAIS_DE_RISCO)})) av on true"""
_SQL_DEPOIS_DO_AVISO = """
select m.id_lead, a.em, m.autor, coalesce(nullif(btrim(m.texto), ''), m.texto_extraido) as texto, m.enviada_em
  from unnest($1::uuid[], $2::timestamptz[]) a(id_lead, em)
  join agentesia_mensagens m on m.id_lead = a.id_lead and m.enviada_em > a.em
 order by m.enviada_em"""
_SEM_ASSINADO = "not exists (select 1 from agentesia_contratos z where z.id_lead = {l}.id and z.situacao = 'assinado')"
_NO_AR = "(es.situacao = 'ativo' and ag.modo <> 'teste')"
_IA_LIGADA = f"({_NO_AR} and not es.ia_desligada and ag.situacao = 'ativo')"
_NUMERO_DA_CASA = f"""exists (select 1 from agentesia_contatos ct_p join agentesia_canais ca_p on ca_p.id_escritorio = ct_p.id_escritorio
                 where ct_p.id = l.id_contato and {_chave('ca_p.numero_normalizado')} = {_chave('ct_p.telefone_normalizado')})"""
# "numeros_bloqueados" do filtro (app/canal/filtro.py): a conta disse que ali não é lead
_BLOQUEADO = f"""exists (select 1 from jsonb_array_elements_text(coalesce(ag.config->'filtro'->'numeros_bloqueados', '[]'::jsonb)
                                                   || coalesce(es.config->'filtro'->'numeros_bloqueados', '[]'::jsonb)) nb(numero)
                 where nullif({_chave('nb.numero')}, '') = {_chave('ct.telefone_normalizado')})"""

# As conversas da conta em 30 dias -> a última fala de cada uma -> só quem espera alguém -> o resto dos dados. Nessa ordem
# para as leituras caras (primeira mensagem sem resposta, histórico, card) rodarem só para quem está na fila.
_SQL_FILA = f"""
with risco as materialized (
  select distinct ev.id_lead from agentesia_eventos ev
   where ev.id_escritorio = $1::uuid and ev.tipo in ({_lista_sql(regra.SINAIS_DE_RISCO)}) and ev.id_lead is not null
     and ev.criado_em >= $2::timestamptz - interval '{regra.ANTIGOS_DIAS} days'
     and not exists (select 1 from agentesia_mensagens h where h.id_lead = ev.id_lead and h.autor = 'humano' and h.enviada_em > ev.criado_em)
), base as materialized (
  select l.id, l.id_escritorio, l.id_agente, l.id_contato, l.id_canal, l.estado, coalesce(l.motivo_estado, '') as motivo,
         l.pausado_ate, l.responder_apos, l.id_sessao_helena, l.ultima_mensagem_lead_em as lead_em, et.codigo as etapa,
         {_NO_AR} as no_ar, {_IA_LIGADA} as ia_ligada, l.id in (select id_lead from risco) as sem_ajuda
    from agentesia_leads l
    join agentesia_escritorios es on es.id = l.id_escritorio
    join agentesia_agentes ag on ag.id = l.id_agente
    left join agentesia_agente_etapas et on et.id = l.id_etapa
   where l.id_escritorio = $1::uuid
     and greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) >= $2::timestamptz - interval '{regra.ANTIGOS_DIAS} days'
     and (l.id in (select id_lead from risco) or (l.estado in ('ativo', 'pausado')
     and {_CHAVE_ETAPA} not in ({_codigos('desqualificado')}, {_codigos('assinado')})
     -- sem pausa, só interessa quem falou por último ou está com o contrato em erro (o resto é a IA atendendo)
     and (l.estado = 'pausado' or l.ultima_resposta_ia_em is null or l.ultima_mensagem_lead_em >= l.ultima_resposta_ia_em
          or exists (select 1 from agentesia_contratos k0 where k0.id_lead = l.id and k0.situacao = 'erro'))))
     -- "lead de teste" inclui quem a IA nunca respondeu; com o agente no ar, esse é justamente quem não pode passar em branco
     and not {lead_da_lawchat('l')}
     and (not {lead_de_teste('l')} or (l.ultima_resposta_ia_em is null and {_NO_AR} and not {_NUMERO_DA_CASA}))
), ultima as materialized (
  select b.*, um.autor as ult_autor, um.enviada_em as ult_em, um.id_turno as ult_turno
    from base b
    join lateral (select m.autor, m.enviada_em, m.id_turno from agentesia_mensagens m
                   where m.id_lead = b.id and m.autor in ('lead', 'ia', 'humano') order by m.enviada_em desc limit 1) um on true
), com_contrato as materialized (
  select u.*, k.criado_em as contrato_em, k.link as contrato_link,
         (k.situacao = 'erro' and k.causa not in ({_lista_sql(_ERRO_PASSAGEIRO)})
           and not exists (select 1 from agentesia_mensagens h where h.id_lead = u.id and h.autor = 'humano' and h.enviada_em > k.criado_em)
         ) is true as contrato_falhou
    from ultima u {_ULTIMO_CONTRATO.format(l='u')}
), espera as materialized (
  select * from com_contrato u
   where contrato_falhou or sem_ajuda
      or (estado = 'pausado' and (ult_autor = 'lead' or (ult_autor = 'ia' and motivo not in ({_lista_sql(_DA_EQUIPE)}))))
      or (estado = 'ativo' and no_ar and ult_autor = 'lead'
          -- com a IA ligada, os primeiros minutos são o tempo normal de ela responder
          and (not ia_ligada or (ult_em < $2::timestamptz - interval '{regra.IA_SEM_RESPONDER_MIN} minutes'
               and (responder_apos is null or responder_apos < $2::timestamptz - interval '{regra.IA_SEM_RESPONDER_MIN} minutes')))
          and not exists (select 1 from agentesia_turnos t where t.id = u.ult_turno
                             and (t.motivo like 'so_ruido:%' or t.motivo in ({_lista_sql(_NINGUEM_ESPERA)}))))
)
select e.*, nullif(btrim(ct.nome), '') as nome, ct.telefone_normalizado as telefone, ca.tipo as tipo_canal, rs.em as resolvido_em,
       sa.autor as saida_autor, ld.desde as lead_desde, ld.quantas, ld.tipos, ld.textos, hu.em as equipe_em,
       le.tipo as fala_tipo, le.texto as fala_texto, le.texto_extraido as fala_extraida, cd.fase as card,
       av.risco_em, av.recusou_em, av.pediu_em, av.esperar_ate, lb.lembrar_em, lb.lembrar_ate,
       -- quem encerrou a conversa na plataforma foi o próprio sistema (24 h sem o lead falar), não uma pessoa
       exists (select 1 from agentesia_eventos ev where ev.id_lead = e.id and ev.tipo = '{conclusao.EVENTO}'
                  and ev.criado_em > coalesce(e.lead_em, '-infinity')) as concluiu_sozinha
  from espera e
  join agentesia_escritorios es on es.id = e.id_escritorio
  join agentesia_agentes ag on ag.id = e.id_agente
  join agentesia_contatos ct on ct.id = e.id_contato
  left join agentesia_canais ca on ca.id = e.id_canal
  left join lateral (select case when a.acao = '{RESOLVIDO}' then a.criado_em end as em from agentesia_alteracoes a
                      where a.tabela = 'agentesia_leads' and a.id_registro = e.id and a.acao in ('{RESOLVIDO}', '{REABERTO}')
                      order by a.criado_em desc limit 1) rs on true
  left join lateral (select a.criado_em as lembrar_em, case when a.acao = '{regra.LEMBRAR}' then (a.depois->>'ate')::timestamptz end as lembrar_ate
                       from agentesia_alteracoes a where a.tabela = 'agentesia_leads' and a.id_registro = e.id
                        and a.acao in ('{regra.LEMBRAR}', '{RESOLVIDO}', '{REABERTO}') order by a.criado_em desc limit 1) lb on true
  -- a última palavra de cá: mensagem da IA, da equipe ou o "Já resolvi" (resolveu por telefone, por exemplo)
  left join lateral (select x.autor, x.em from (
                       (select m.autor, m.enviada_em as em from agentesia_mensagens m where m.id_lead = e.id and m.autor in ('ia', 'humano')
                         order by m.enviada_em desc limit 1)
                       union all select 'humano', rs.em where rs.em is not null) x order by x.em desc limit 1) sa on true
  -- as mensagens do lead que ninguém respondeu ainda: desde quando espera, e se é só "ok, obrigado"
  left join lateral (select min(m.enviada_em) as desde, count(*)::int as quantas, (array_agg(m.tipo order by m.enviada_em desc))[1:6] as tipos,
                            (array_agg(coalesce(m.texto, '') order by m.enviada_em desc))[1:6] as textos
                       from agentesia_mensagens m where m.id_lead = e.id and m.autor = 'lead'
                        and m.enviada_em > coalesce(sa.em, '-infinity'::timestamptz)) ld on true
  left join lateral (select max(m.enviada_em) as em from agentesia_mensagens m where m.id_lead = e.id and m.autor = 'humano') hu on true
  -- o cartão mostra a última fala do lead, mesmo quando a IA falou depois ("vou avisar a equipe" não ajuda quem vai atender)
  left join lateral (select m.tipo, m.texto, m.texto_extraido from agentesia_mensagens m where m.id_lead = e.id and m.autor = 'lead'
                      order by m.enviada_em desc limit 1) le on true
  {_CARD.format(l='e')}
  {_AVISOS.format(l='e')}
 where (e.sem_ajuda or (coalesce(cd.fase, '') not in ({_lista_sql(_CARD_RESOLVIDO)}) and {_SEM_ASSINADO.format(l='e')})) and not {_BLOQUEADO}
 order by e.ult_em desc
 limit {LIMITE}"""

# Contratos que ainda não fecharam: sem assinatura (15 dias, pelo link, pela etapa da IA ou pelo card que a equipe moveu) ou
# parados nos dados (7 dias).
_SQL_CONTRATOS = f"""
with base as materialized (
  select l.id, greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) as mexeu
    from agentesia_leads l
   where l.id_escritorio = $1::uuid and l.estado in ('ativo', 'pausado')
     and (greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) >= $2::timestamptz - interval '{CONTRATO_DIAS} days'
          or l.id in (select k0.id_lead from agentesia_contratos k0 where k0.id_escritorio = $1::uuid and k0.situacao = 'gerado'
                         and k0.gerado_em >= $2::timestamptz - interval '{CONTRATO_DIAS} days'))
)
select l.id, l.id_escritorio, l.id_agente, (l.estado = 'ativo' and {_IA_LIGADA}) as ia_ligada, et.codigo as etapa, cd.fase as card,
       nullif(btrim(ct.nome), '') as nome, ct.telefone_normalizado as telefone, (k.situacao = 'gerado') is true as com_link, k.gerado_em,
       k.link as contrato_link,
       (k.situacao = 'cancelado') is true as cancelado, um.autor as ult_autor, um.enviada_em as ult_em,
       av.recusou_em, av.pediu_em, av.esperar_ate
  from base b
  join agentesia_leads l on l.id = b.id
  join agentesia_escritorios es on es.id = l.id_escritorio
  join agentesia_agentes ag on ag.id = l.id_agente
  join agentesia_contatos ct on ct.id = l.id_contato
  left join agentesia_agente_etapas et on et.id = l.id_etapa
  {_ULTIMO_CONTRATO.format(l='l')}
  {_CARD.format(l='l')}
  left join lateral (select m.autor, m.enviada_em from agentesia_mensagens m
                      where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano') order by m.enviada_em desc limit 1) um on true
  {_AVISOS.format(l='l')}
 where ((k.situacao = 'gerado' and k.gerado_em >= $2::timestamptz - interval '{CONTRATO_DIAS} days')
        or (b.mexeu >= $2::timestamptz - interval '{CONTRATO_DIAS} days' and ({_CHAVE_ETAPA} in ({_codigos('assinatura')}) or cd.fase = 'assinatura'))
        or (b.mexeu >= $2::timestamptz - interval '{regra.FILA_DIAS} days' and ({_CHAVE_ETAPA} in ({_codigos('contratos')}) or cd.fase = 'contratos')))
   and {_CHAVE_ETAPA} not in ({_codigos('desqualificado')}, {_codigos('assinado')})
   and coalesce(cd.fase, '') not in ({_lista_sql(_CARD_RESOLVIDO)})
   and {_SEM_ASSINADO.format(l='l')}
   and not {lead_de_teste('l')}
 limit {LIMITE}"""

# "Com a equipe": quem uma pessoa assumiu na plataforma ($3) ou quem a equipe respondeu por último.
EQUIPE_DIAS = 3
_SQL_EQUIPE = f"""
with base as materialized (
  select l.id, l.id_sessao_helena = any($3::text[]) as pega
    from agentesia_leads l
   where l.id_escritorio = $1::uuid and l.estado in ('ativo', 'pausado') and l.id_agente is not null
     and (l.id_sessao_helena = any($3::text[]) or l.estado = 'pausado')
     and greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) >= $2::timestamptz - interval '{regra.FILA_DIAS} days'
)
select l.id, l.id_escritorio, l.id_agente, et.codigo as etapa, cd.fase as card, nullif(btrim(ct.nome), '') as nome,
       ct.telefone_normalizado as telefone, l.id_sessao_helena, um.autor as ult_autor, um.enviada_em as ult_em
  from base b
  join agentesia_leads l on l.id = b.id
  join agentesia_contatos ct on ct.id = l.id_contato
  left join agentesia_agente_etapas et on et.id = l.id_etapa
  join lateral (select m.autor, m.enviada_em from agentesia_mensagens m
                 where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano') order by m.enviada_em desc limit 1) um on true
  {_CARD.format(l='l')}
 where ((b.pega and um.enviada_em >= $2::timestamptz - interval '{EQUIPE_DIAS} days')
        or (um.autor = 'humano' and um.enviada_em >= $2::timestamptz - interval '{regra.VEZ_DO_LEAD_H} hours'))
   and {_CHAVE_ETAPA} not in ({_codigos('desqualificado')}, {_codigos('assinado')})
   and coalesce(cd.fase, '') not in ({_lista_sql(_CARD_RESOLVIDO)})
   and {_SEM_ASSINADO.format(l='l')}
   and not {lead_da_lawchat('l')}
 order by um.enviada_em desc
 limit {LIMITE}"""

_SQL_IA_DA_CONTA = f"""select exists (select 1 from agentesia_agentes ag join agentesia_escritorios es on es.id = ag.id_escritorio
                                where es.id = $1::uuid and {_IA_LIGADA})"""


def _horas(desde: datetime, momento: datetime) -> float:
    return max(0.0, (momento - desde).total_seconds() / 3600)


def _so_confirmou(r: Any) -> bool:
    """A equipe falou por último e o lead só agradeceu: ninguém está esperando resposta."""
    if r["saida_autor"] != "humano" or r["ult_autor"] != "lead" or not r["tipos"] or r["quantas"] > len(r["tipos"]):
        return False
    return all(t == "figurinha" or (t == "texto" and regra.so_confirmou(x)) for t, x in zip(r["tipos"], r["textos"]))


def _conversando(r: Any, desde: datetime, momento: datetime) -> bool:
    """A equipe falou há menos de 1 h antes desta mensagem: é uma conversa em andamento, dá 10 min para ela responder."""
    return (r["ult_autor"] == "lead" and r["saida_autor"] == "humano" and r["equipe_em"] is not None
            and desde - r["equipe_em"] < timedelta(hours=1) and momento - desde < timedelta(minutes=CONVERSANDO_MIN))


def _resolvido(r: Any) -> bool:
    """O "Já resolvi" vale até o lead escrever de novo (ou até outro contrato não sair)."""
    marcos = [d for d in (r["lead_em"], r["contrato_em"] if r["contrato_falhou"] else None) if d]
    return r["resolvido_em"] is not None and all(r["resolvido_em"] >= d for d in marcos)


def _lembrete(r: Any) -> datetime | None:
    """Até quando o "Lembrar depois" vale. O lead escreveu de novo ou a equipe já falou: não vale mais."""
    marcos = [d for d in (r["lead_em"], r["equipe_em"], r["contrato_em"] if r["contrato_falhou"] else None) if d]
    return r["lembrar_ate"] if r["lembrar_ate"] and all(r["lembrar_em"] >= d for d in marcos) else None


def _motivo(r: Any, momento: datetime) -> str:
    if regra.em_risco(r["risco_em"], r["equipe_em"], momento):
        return regra.RISCO
    if r["contrato_falhou"]:
        return "contrato_falhou"
    if r["estado"] == "ativo":
        return "ia_sem_responder" if r["ia_ligada"] else "ia_desligada"
    # Contato salvo como "cliente ..." (17/12): a IA se desligou sozinha porque a pessoa já fechou com o escritório.
    if r["motivo"] == "desativada_pela_equipe" and contato_salvo_como_cliente(r["nome"]):
        return "sinal:cliente_antigo"
    return r["motivo"]


def item_da_fila(r: Any, momento: datetime, esperar_ate: datetime | None = None) -> dict[str, Any] | None:
    """Uma linha do banco -> um cartão da lista (ou None, quando ninguém está esperando de verdade)."""
    fase = regra.fase_de_verdade(progresso_ia.fase_do_codigo(r["etapa"]), r["card"])
    motivo = _motivo(r, momento)
    # Com a IA desligada, "Responda ao lead" não vale antes da hora que ele pediu.
    if motivo != regra.RISCO and fase in _FASE_RESOLVIDA or motivo in _IA_FORA and esperar_ate:
        return None
    if motivo == regra.RISCO and (r["equipe_em"] is None or r["equipe_em"] < r["risco_em"]):
        desde = r["risco_em"]                                 # a IA pode ter continuado a conversa: a espera é por uma pessoa
    elif motivo == "contrato_falhou" and r["ult_autor"] != "lead":
        desde = r["contrato_em"]
    else:
        desde = (r["lead_desde"] if r["ult_autor"] == "lead" else None) or r["ult_em"]
        if motivo != "contrato_falhou" and (_so_confirmou(r) or _conversando(r, desde, momento)):
            return None
    espera = _horas(desde, momento)
    situacao_janela, ate = regra.janela(r["tipo_canal"], r["lead_em"], momento)
    fazer, porque = regra.o_que_fazer(motivo)
    grupo = regra.grupo("" if contato_salvo_como_cliente(r["nome"]) else fase, motivo, espera)      # já fechou: não está perto de fechar
    return {
        "id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"],
        "fase": fase, "grupo": grupo, "fazer": fazer, "porque": porque, "icone": regra.icone(motivo), "ligar": regra.vale_ligar(motivo),
        "espera_desde": _iso(desde), "ultima_em": _iso(r["ult_em"]), "ultimo_autor": r["ult_autor"],
        "ultimo_texto": regra.previa(r["fala_tipo"], r["fala_texto"], r["fala_extraida"]) if r["fala_tipo"] else None,
        "sem_resposta": r["quantas"] if r["ult_autor"] == "lead" else 0,          # mensagens do lead que ninguém respondeu
        # Número oficial do WhatsApp: depois de 24 h, a conversa só recomeça com mensagem modelo.
        "janela": situacao_janela, "janela_ate": _iso(ate),
        "link_contrato": r["contrato_link"],                      # o de assinar, para mandar de novo a quem não achou
        "ia_volta_em": _iso(r["pausado_ate"]) if r["estado"] == "pausado" and r["pausado_ate"] and r["pausado_ate"] > momento else None,
        "lembrete": _lembrete(r) is not None,                     # a hora que a pessoa marcou chegou
        "ia_pode": r["estado"] == "pausado" and r["ia_ligada"] and situacao_janela != "fechada" and not contato_salvo_como_cliente(r["nome"])
                   and regra.ia_pode_retomar(motivo, r["lead_em"], momento),
        "_sessao": r["id_sessao_helena"], "_equipe_em": r["equipe_em"], "_lead_em": r["lead_em"], "_concluiu_sozinha": r["concluiu_sozinha"],
        "_ordem": regra.ordem(grupo, fase, espera, situacao_janela == "fechando"),
    }


def item_do_contrato(r: Any, prog: dict[str, Any], momento: datetime, disse_que_assinou: bool = False,
                     esperar_ate: datetime | None = None, recusou: bool = False) -> dict[str, Any]:
    fase = regra.fase_de_verdade(prog["fase"], r["card"])
    falta_assinar = bool(r["com_link"] or fase == "assinatura")
    situacao = "falta_assinar" if falta_assinar else "faltam_dados"
    desde = (r["gerado_em"] if r["com_link"] else None) or r["ult_em"] or momento
    horas, ia_ligada = _horas(desde, momento), r["ia_ligada"]
    equipe_h = _horas(r["ult_em"], momento) if r["ult_autor"] == "humano" else None
    # com a equipe à frente da IA, a lista da IA não vale: a equipe já pode ter pedido esses dados
    faltam = [] if falta_assinar or fase != prog["fase"] else prog["faltam"]
    parado = regra.contrato_parado(horas, ia_ligada, equipe_h)
    fazer = regra.ajuda_no_contrato(situacao, horas, faltam, ia_ligada, equipe_h, r["cancelado"])
    porque = "O contrato enviado não vale mais" if r["cancelado"] else None
    da_equipe = not regra.vez_do_lead(equipe_h)                      # a equipe acabou de falar: agora é esperar a resposta
    if disse_que_assinou and da_equipe:
        fazer, porque, parado = "Confira se a assinatura saiu", "Disse que já assinou", True
    elif esperar_ate:                                                # dono, 27/12: quem pede para esperar não é cobrado
        fazer, porque, parado = f"Espere até {regra.ate_quando(esperar_ate, momento)}", "Pediu um tempo", False
    elif recusou and da_equipe:
        fazer, porque, parado = "Decida se vale tentar de novo", "Disse que não quer seguir", True
    elif r["cancelado"] and da_equipe:
        parado = True
    return {
        "id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"],
        "fase": "assinatura" if falta_assinar else "contratos", "pct": prog["pct"] if fase == prog["fase"] else None,
        "situacao": situacao, "desde": _iso(desde), "com_link": bool(r["com_link"]), "link_contrato": r["contrato_link"],
        "parado": parado, "fazer": fazer, **({"porque": porque} if porque else {}),
        "faltam": faltam, "ia_ligada": ia_ligada, "ultimo_autor": r["ult_autor"], "ultima_em": _iso(r["ult_em"]), "_horas": horas,
    }


def item_da_equipe(r: Any, prog: dict[str, Any]) -> dict[str, Any]:
    """Quem já está com uma pessoa e não espera resposta (quem espera vem da fila, com o "espera_desde")."""
    fase = regra.fase_de_verdade(prog["fase"], r["card"])
    return {"id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"], "fase": fase, **_andamento(fase, prog),
            "espera_desde": None, "ultimo_autor": r["ult_autor"], "ultima_em": _iso(r["ult_em"]), "_sessao": r["id_sessao_helena"]}


def _andamento(fase: str, prog: dict[str, Any]) -> dict[str, Any]:
    """O % e o que falta na etapa. A equipe já passou da etapa da IA: o que a IA não sabe não quer dizer que falta."""
    return {"pct": prog["pct"], "faltam": prog["faltam"]} if fase == prog["fase"] else {"pct": None, "faltam": []}


def _no_placar(id_lead: Any) -> str | None:
    """O lead já fechou, pela régua do Placar? É a base que ele mantém em memória, atualizada a cada minuto; sem ela (painel
    acabou de subir) vale o banco. "fechado": desqualificado, não assinou, ou assinou de verdade (pelo sistema, pelo card ou
    conferido). "card_equipe" e "conversa": o Placar conta como contrato, mas a assinatura ainda não foi confirmada."""
    placar = placar_base.base()
    r = placar.leads.get(str(id_lead)) if placar.pronto else None
    if r is None:
        return None
    if r["desq"] or r["nao_assinou"]:
        return "fechado"
    if r["assinado_em"] is None:
        return None
    motivo = placar_base.motivo_do_contrato(r)
    return motivo if motivo in ("card_equipe", "conversa") else "fechado"


async def _avisos(pool: Any, linhas: list[Any], momento: datetime) -> tuple[dict[Any, datetime], set[Any]]:
    """Quem pediu para esperar (e até quando) e quem disse que não quer seguir. Vale até a pessoa voltar a conversar: "ok, obrigado"
    não conta. É a regra que segura o follow-up e o lembrete do contrato (dono, 27/12: quem pede para esperar não é cobrado)."""
    avisos = [(r["id"], r["pediu_em"], r["esperar_ate"]) for r in linhas if r["esperar_ate"] and r["esperar_ate"] > momento]
    avisos += [(r["id"], r["recusou_em"], None) for r in linhas if r["recusou_em"]]
    depois = defaultdict(list)
    if marcos := list({(id_lead, em) for id_lead, em, _ in avisos}):
        for m in await pool.fetch(_SQL_DEPOIS_DO_AVISO, [i for i, _ in marcos], [em for _, em in marcos]):
            depois[m["id_lead"], m["em"]].append(m)
    valem = [(i, ate) for i, em, ate in avisos if not _voltou_a_conversar(depois[i, em], em)]
    return {i: ate for i, ate in valem if ate}, {i for i, ate in valem if not ate}


async def _ler(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """Fila e contratos da conta, só com o banco. As duas leituras grandes vão juntas; o resto, em sequência: o pool é pequeno."""
    momento = agora()
    linhas_f, contratos_lidos = await asyncio.gather(pool.fetch(_SQL_FILA, id_escritorio, momento), pool.fetch(_SQL_CONTRATOS, id_escritorio, momento))
    linhas_k = [(r, placar) for r in contratos_lidos
                if (placar := _no_placar(r["id"])) not in ("fechado", "card_equipe") and not contato_salvo_como_cliente(r["nome"])]
    esperar, recusou = await _avisos(pool, [r for r, _ in linhas_k] + [r for r in linhas_f if _motivo(r, momento) in _IA_FORA], momento)
    fila, resolvidos, lembrados = [], [], []
    for r in linhas_f:
        # Esperando uma pessoa, só sai da fila quem fechou de verdade: "já assinei" sem a assinatura confirmada continua aqui.
        if _no_placar(r["id"]) == "fechado" and _motivo(r, momento) != regra.RISCO:
            continue
        if _resolvido(r):
            if momento - r["resolvido_em"] < timedelta(hours=regra.HOJE_H):
                resolvidos.append({"id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"], "resolvido_em": _iso(r["resolvido_em"])})
        elif i := item_da_fila(r, momento, esperar.get(r["id"])):
            ate = _lembrete(r)
            if ate and ate > momento and i["grupo"] != "risco":               # risco à vida não fica para depois
                lembrados.append({"id": i["id"], "nome": i["nome"], "telefone": i["telefone"], "lembrar_ate": _iso(ate)})
            else:
                fila.append(i)
    fila.sort(key=lambda i: i["_ordem"])
    resolvidos.sort(key=lambda i: i["resolvido_em"], reverse=True)
    lembrados.sort(key=lambda i: i["lembrar_ate"])
    pegas = _pegas(id_escritorio, momento)
    fora = {i["id"] for i in (*resolvidos, *lembrados)}
    linhas_e = [r for r in await pool.fetch(_SQL_EQUIPE, id_escritorio, momento, list(pegas))
                if str(r["id"]) not in fora and _no_placar(r["id"]) != "fechado" and not contato_salvo_como_cliente(r["nome"])]
    da_fila = {str(r["id"]): r for r in linhas_f}
    na_lista = [da_fila[i["id"]] for i in fila if i["grupo"] != "antigo"]
    todas = [r for r, _ in linhas_k] + na_lista + linhas_e
    fatos, agentes, zapsign = await _contexto_dos_leads(pool, todas) if todas else ({}, {}, {})
    for i in fila:
        i.update(_andamento(i["fase"], _progresso(da_fila[i["id"]], fatos, agentes, zapsign)) if i["grupo"] != "antigo" else {"pct": None, "faltam": []})
    ja = {i["id"] for i in fila}
    equipe = [item_da_equipe(r, _progresso(r, fatos, agentes, zapsign)) for r in linhas_e if str(r["id"]) not in ja]
    contratos = [item_do_contrato(r, _progresso(r, fatos, agentes, zapsign), momento, placar == "conversa", esperar.get(r["id"]), r["id"] in recusou)
                 for r, placar in linhas_k]
    # Falta assinar primeiro. Em cada parte: quem já passou das 4 h, do mais recente para o mais antigo; depois os de agora.
    contratos.sort(key=lambda c: (c["situacao"] != "falta_assinar", not c["parado"], c["_horas"]))
    return {"fila": fila, "resolvidos": resolvidos, "lembrados": lembrados, "contratos": contratos, "equipe": equipe, "momento": momento,
            "ia_ligada": bool(await pool.fetchval(_SQL_IA_DA_CONTA, id_escritorio))}


# ------------------------------------------------------------------ a conversa na plataforma (já encerrada? com quem está?)
# A equipe assume, transfere e encerra a conversa por lá, e o nosso banco não fica sabendo. Em segundo plano, enquanto alguém
# está com a tela aberta, a cada 30 s por conta: a lista de quem está em atendimento (o "Meus" e o "Outros" de lá, 100 por
# página) e, das conversas da fila, 12 por vez para saber quais foram encerradas. A plataforma permite 1.000 leituras a cada
# 5 min, e quem responde o lead usa a mesma cota. Erro ou limite: espera 10 min e a lista segue só com o banco.
POR_RODADA, JUNTOS, ENTRE_RODADAS_S, VALE_S, DESCANSO_S = 12, 3, 30.0, 600.0, 600.0
PEGAS_VALE_S = 300.0             # ninguém olhou a tela nesse tempo: a lista de antes não vale mais
ABERTA_VALE_S = 8.0              # a conversa que a pessoa abriu por aqui é conferida na hora
_ENCERRADA = atendimento_helena.ENCERRADA
_NUNCA = datetime.min.replace(tzinfo=timezone.utc)
_conversas: dict[str, tuple[datetime, bool, str | None]] = {}       # atendimento -> (lida em, encerrada, id de quem atende)
_atendendo: dict[str, tuple[datetime, dict[str, str], bool]] = {}    # conta -> (lida em, {atendimento: quem atende}, veio inteira)
_proxima_rodada: dict[str, float] = {}
_sem_lista: dict[str, float] = {}
_lista_provada: set[str] = set()     # contas em que a lista já foi lida desde que o servidor subiu (fica uma linha no log)
_avisados: dict[str, dict[str, tuple[datetime, str | None]]] = {}    # conta -> {atendimento: (avisado em, quem atende)}
_avisos_em: dict[str, datetime] = {}                                  # atendimento -> hora do último aviso já aplicado
_avisos_ate: dict[str, datetime] = {}                                 # conta -> hora do último aviso já lido
_empurrado: dict[str, float] = {}
_tarefas: set[Any] = set()
_nomes_da_equipe = CacheCurto(300)


AVISOS_DE_ANTES = timedelta(minutes=15)      # na primeira leitura; o que é mais velho vem da lista da plataforma
_SQL_AVISOS = """select substr(id_externo, 13) as id_sessao, payload, recebido_em from agentesia_eventos_recebidos
 where id_escritorio = $1::uuid and recebido_em > $2::timestamptz and tipo = 'atendimento' order by recebido_em desc limit 500"""


async def _ler_avisos(pool: Any, id_escritorio: str) -> str:
    """Quem assumiu, transferiu ou encerrou desde a última leitura, pelos avisos da plataforma. Devolve a marca da última
    mudança: a tela pergunta por ela a cada 5 s e só busca a lista quando ela muda."""
    desde = _avisos_ate.get(id_escritorio) or agora() - AVISOS_DE_ANTES
    try:
        # 5 s para trás: dois avisos gravados juntos podem aparecer no banco fora de ordem
        linhas = [r for r in await pool.fetch(_SQL_AVISOS, id_escritorio, desde - timedelta(seconds=5))
                  if r["id_sessao"] not in _avisos_em or r["recebido_em"] > _avisos_em[r["id_sessao"]]]
    except Exception:  # noqa: BLE001 - complemento: sem os avisos, vale a leitura de 30 em 30 s
        log.warning("supervisão: não deu para ler os avisos da plataforma", exc_info=True)
        linhas = []
    da_conta = _avisados.setdefault(id_escritorio, {})
    for r in reversed(linhas):
        dados = json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]
        id_sessao, em = r["id_sessao"], r["recebido_em"]
        if dados.get("completo"):
            quem = dados.get("id_usuario") if dados.get("situacao") == "IN_PROGRESS" else None
            da_conta[id_sessao] = (em, quem)
            _conversas[id_sessao] = (em, dados.get("situacao") in _ENCERRADA, quem)
        else:                                                    # o aviso não disse com quem ficou: pergunta à plataforma
            _conversas.pop(id_sessao, None)
            _perguntar_logo(id_escritorio)
        _avisos_em[id_sessao] = em
        _avisos_ate[id_escritorio] = max(em, _avisos_ate.get(id_escritorio, em))
    if linhas:
        if len(_avisos_em) > 5000:                               # só importa o que ainda cabe nos 5 s
            _avisos_em.clear()
        _CACHE.esquecer(id_escritorio)
        velhos = agora() - timedelta(seconds=PEGAS_VALE_S * 2)
        for id_sessao in [s for s, (em, _) in da_conta.items() if em < velhos]:
            del da_conta[id_sessao]
    return _iso(_avisos_ate.get(id_escritorio)) or ""


def _perguntar_logo(id_escritorio: str) -> None:
    """Adianta a próxima leitura da lista (no máximo de 10 em 10 s, e nunca durante o descanso)."""
    t = time.monotonic()
    if _proxima_rodada.get(id_escritorio, 0.0) <= t + ENTRE_RODADAS_S and _empurrado.get(id_escritorio, -99.0) < t - 10:
        _empurrado[id_escritorio] = t
        _proxima_rodada[id_escritorio] = t


def _pegas(id_escritorio: str, momento: datetime) -> dict[str, str]:
    """A lista da plataforma, com o que os avisos disseram depois dela."""
    lida = _atendendo.get(id_escritorio)
    vale = lida is not None and (momento - lida[0]).total_seconds() < PEGAS_VALE_S
    pegas = dict(lida[1]) if vale else {}
    for id_sessao, (em, quem) in _avisados.get(id_escritorio, {}).items():
        if (momento - em).total_seconds() < PEGAS_VALE_S * 2 and not (vale and lida[0] >= em):
            pegas.pop(id_sessao, None)
            if quem:
                pegas[id_sessao] = quem
    return pegas


def _com_quem(id_escritorio: str, id_sessao: str, momento: datetime) -> str | None:
    """Quem está com a conversa na plataforma, pela leitura mais nova (a da lista ou a da própria conversa)."""
    lida, lista = _conversas.get(id_sessao), _atendendo.get(id_escritorio)
    if lista and (momento - lista[0]).total_seconds() < PEGAS_VALE_S and (lida is None or lista[0] >= lida[0]):
        if id_sessao in lista[1] or lista[2]:
            return lista[1].get(id_sessao)
    return lida[2] if lida else None


def _a_conferir(fila: list[dict[str, Any]], momento: datetime) -> list[str]:
    """Primeiro quem nunca foi lido, na ordem da lista; depois a leitura mais velha (fila grande: ninguém fica para trás)."""
    saida: dict[str, datetime] = {}
    for i in fila:
        lida = _conversas.get(i["_sessao"] or "")
        if i["_sessao"] and i["grupo"] != "antigo" and (
                lida is None or (momento - lida[0]).total_seconds() > VALE_S or (i["_lead_em"] and i["_lead_em"] > lida[0])):
            saida[i["_sessao"]] = lida[0] if lida else _NUNCA
    return sorted(saida, key=saida.__getitem__)[:POR_RODADA]


async def _conferir(pedido: Request, id_escritorio: str, sessoes: list[str], com_lista: bool = True) -> None:
    from app.canal.helena_conta import ErroHelenaApi, HelenaConta

    def descansar() -> None:
        _proxima_rodada[id_escritorio] = time.monotonic() + ENTRE_RODADAS_S + DESCANSO_S

    async def uma(helena: Any, vez: asyncio.Semaphore, id_sessao: str) -> None:
        async with vez:
            if _proxima_rodada.get(id_escritorio, 0.0) > time.monotonic() + ENTRE_RODADAS_S:
                return                                           # outra leitura desta rodada já pediu descanso
            try:
                dados = await helena.sessao_completa(id_sessao)
            except ErroHelenaApi as erro:
                if erro.motivo != "nao_encontrado":
                    descansar()
                    return
                dados = {}                                       # conversa apagada por lá: não há o que mostrar dela
            situacao = str(dados.get("status") or "").upper()
            # Pendente com nome de alguém ainda é "Novos" na plataforma: só conta quem começou a atender.
            _conversas[id_sessao] = (agora(), situacao in _ENCERRADA, dados.get("id_usuario") if situacao == "IN_PROGRESS" else None)

    async def lista(helena: Any) -> None:
        try:
            pegas, inteira = await helena.em_atendimento()
        except ErroHelenaApi as erro:
            # Sem a lista, vale a leitura de cada conversa. Fica no log (Superadmin › Logs), uma vez por descanso.
            _sem_lista[id_escritorio] = time.monotonic() + DESCANSO_S
            from app.gestao import log_plataforma
            await log_plataforma.registrar(pedido, funcao="supervisao.em_atendimento", ctx=None, id_escritorio=id_escritorio, status="erro",
                                           rotulo="Não deu para ler quem está atendendo na plataforma", erro=erro.motivo)
            return
        _atendendo[id_escritorio] = (agora(), pegas, inteira)
        if id_escritorio not in _lista_provada:
            _lista_provada.add(id_escritorio)
            from app.gestao import log_plataforma
            await log_plataforma.registrar(pedido, funcao="supervisao.em_atendimento", ctx=None, id_escritorio=id_escritorio,
                                           rotulo="Leu quem está atendendo na plataforma", resultado={"em_atendimento": len(pegas), "inteira": inteira})

    try:
        repo = _repo(pedido)
        token = await repo.ler_segredo((await repo.integracao(id_escritorio, "helena") or {}).get("id_segredo_vault"))
        if not token:
            descansar()
            return
        if len(_conversas) > 5000:                               # não cresce sem limite: sai o que já venceu
            for velha in [s for s, lida in _conversas.items() if (agora() - lida[0]).total_seconds() > VALE_S]:
                del _conversas[velha]
        async with httpx.AsyncClient(timeout=8) as http:
            helena, vez = HelenaConta(token, pedido.app.state.cfg.helena_url, http=http), asyncio.Semaphore(JUNTOS)
            if com_lista and _sem_lista.get(id_escritorio, 0.0) <= time.monotonic():
                await lista(helena)
            await asyncio.gather(*(uma(helena, vez, s) for s in sessoes))
    except Exception:  # noqa: BLE001 - é um complemento: a lista continua valendo só com o banco
        descansar()
        log.warning("supervisão: não deu para conferir as conversas na plataforma", exc_info=True)


def _conferir_em_fundo(pedido: Request, id_escritorio: str, fila: list[dict[str, Any]], momento: datetime) -> None:
    if _proxima_rodada.get(id_escritorio, 0.0) > time.monotonic():
        return
    sessoes = _a_conferir(fila, momento)
    _proxima_rodada[id_escritorio] = time.monotonic() + ENTRE_RODADAS_S
    tarefa = asyncio.ensure_future(_conferir(pedido, id_escritorio, sessoes))
    _tarefas.add(tarefa)                                         # sem isto o coletor de lixo pode matar a tarefa no meio
    tarefa.add_done_callback(_tarefas.discard)


async def _conferir_aberta(pedido: Request, pool: Any, id_escritorio: str, id_lead: str, momento: datetime) -> None:
    """A pessoa abriu esta conversa por aqui: confere na hora se ela assumiu ou encerrou, para a lista andar junto."""
    if not _UUID.fullmatch(id_lead) or _proxima_rodada.get(id_escritorio, 0.0) > time.monotonic() + ENTRE_RODADAS_S:
        return
    sessao = await pool.fetchval("select id_sessao_helena from agentesia_leads where id = $1::uuid and id_escritorio = $2::uuid", id_lead, id_escritorio)
    lida = _conversas.get(sessao or "")
    if not sessao or (lida and (momento - lida[0]).total_seconds() < ABERTA_VALE_S):
        return
    try:
        await asyncio.wait_for(_conferir(pedido, id_escritorio, [sessao], com_lista=False), 3)
    except asyncio.TimeoutError:
        pass


async def _nomes(pool: Any, id_escritorio: str) -> dict[str, tuple[str, str]]:
    async def ler() -> dict[str, tuple[str, str]]:
        return {str(r["na_plataforma"]): (str(r["id"]), r["nome"]) for r in await pool.fetch(
            "select id, id_usuario_helena as na_plataforma, nome from agentesia_usuarios where id_escritorio = $1::uuid and id_usuario_helena is not null",
            id_escritorio)}
    return await _nomes_da_equipe.obter(id_escritorio, ler)


async def _com_a_plataforma(pool: Any, id_escritorio: str, fila: list[dict[str, Any]], id_usuario: Any) -> list[dict[str, Any]]:
    """Junta o que já foi lido por lá: conversa encerrada sai da conta (grupo próprio, recolhido) e o nome de quem atende."""
    momento = agora()
    if not any(i["_sessao"] in _conversas for i in fila) and not _pegas(id_escritorio, momento):
        return fila
    nomes = await _nomes(pool, id_escritorio)
    saida = []
    for i in fila:
        if i["_sessao"]:
            pegou = _com_quem(id_escritorio, i["_sessao"], momento)
            quem, nome = nomes.get(pegou or "", (None, None))
            i = {**i, "atendente": nome, "alguem_pegou": bool(pegou), "com_voce": quem is not None and quem == str(id_usuario)}
        lida = _conversas.get(i["_sessao"] or "")
        if lida and i.get("grupo") not in (None, "risco", "antigo") and lida[1] and not i["alguem_pegou"]:
            # O lead escreveu depois da leitura: a plataforma reabre a conversa sozinha, então ela não vale mais como encerrada.
            # E a que o próprio sistema concluiu (24 h sem o lead falar) não foi ninguém que encerrou.
            if not i["_concluiu_sozinha"] and not (i["_lead_em"] and i["_lead_em"] > lida[0]):
                i["grupo"] = "encerrada"
        saida.append(i)
    return saida


def _foi_para_a_equipe(i: dict[str, Any]) -> bool:
    """Alguém assumiu a conversa: sai de "Fale agora" e vai para "Com a equipe" (dono, 28/12). Quem deu sinal de risco à vida
    só sai depois que uma pessoa falar com ele."""
    return bool(i.get("alguem_pegou")) and i["grupo"] not in ("antigo", "encerrada") and (i["grupo"] != "risco" or i["_equipe_em"] is not None)


# ------------------------------------------------------------------ rotas
_CACHE = CacheCurto(10)
_CACHE_VERSAO = CacheCurto(60)


def _para_todos() -> bool:
    """Liberada para todas as contas (dono, 28/12: "pode colocar em todos"). AGENTESIA_SUPERVISAO_NOVA=0 volta todos à de antes."""
    return os.environ.get("AGENTESIA_SUPERVISAO_NOVA", "1").strip().lower() not in ("0", "false", "nao", "não", "off")


async def _versao(pool: Any, ctx: Contexto) -> dict[str, Any]:
    """{disponivel, padrao}: a equipe LawChat sempre pode abrir a nova; o cliente, desde 28/12 (o plano e a conta podem segurar)."""
    esc = ctx.escritorio()
    if not await _liberado(pool, esc):                           # plano sem o Ao vivo: continua a tela de hoje, com o aviso
        return {"disponivel": False, "padrao": "atual"}

    async def ler() -> str:
        return str(await pool.fetchval("select config->>'supervisao' from agentesia_escritorios where id = $1::uuid", esc) or "")
    escolha = await _CACHE_VERSAO.obter(esc, ler)
    liberada = escolha == "nova" or (_para_todos() and escolha != "atual")
    return {"disponivel": liberada or ctx.admin, "padrao": "nova" if liberada else "atual"}


async def _so_se_disponivel(pedido: Request, ctx: Contexto) -> Any:
    pool = _repo(pedido).pool
    if not (await _versao(pool, ctx))["disponivel"]:
        raise HTTPException(404, "Esta tela ainda não está disponível para a sua conta.")
    return pool


@api.get("/versao")
async def versao(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    return await _versao(_repo(pedido).pool, ctx)


def _publico(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if not k.startswith("_")}


_CACHE_PULSO = CacheCurto(4)


@api.get("/pulso")
async def pulso(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, str]:
    """A marca da última mudança que a plataforma avisou. Uma leitura pequena, dividida por quem está com a tela aberta."""
    pool = await _so_se_disponivel(pedido, ctx)
    esc = ctx.escritorio()
    return {"marca": await _CACHE_PULSO.obter(esc, lambda: _ler_avisos(pool, esc))}


@api.get("")
async def supervisao(pedido: Request, aberto: str = "", ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """`aberto`: o lead que a pessoa abriu por aqui."""
    pool = await _so_se_disponivel(pedido, ctx)
    esc = ctx.escritorio()
    if aberto:
        await _conferir_aberta(pedido, pool, esc, aberto, agora())
    await _CACHE_PULSO.obter(esc, lambda: _ler_avisos(pool, esc))
    lido = await _CACHE.obter(esc, lambda: _ler(pool, esc))
    _conferir_em_fundo(pedido, esc, lido["fila"], lido["momento"])
    fila = await _com_a_plataforma(pool, esc, lido["fila"], ctx.id_usuario)
    # Cada lead fica numa aba só: quem está com uma pessoa sai das outras.
    esperando = [i for i in fila if _foi_para_a_equipe(i)]
    fila = [i for i in fila if not _foi_para_a_equipe(i)]
    equipe = sorted(esperando, key=lambda i: i["espera_desde"] or "") + await _com_a_plataforma(pool, esc, lido["equipe"], ctx.id_usuario)
    com_pessoa = {i["id"] for i in equipe}
    na_fila = {i["id"]: i for i in fila if i["grupo"] not in ("antigo", "encerrada")}
    conta = {g: sum(1 for i in fila if i["grupo"] == g) for g in (*regra.GRUPOS, "encerrada")}
    antigos = [i for i in fila if i["grupo"] == "antigo"][:MAX_ANTIGOS]
    # Quem também está em "Fale agora" diz a mesma coisa nas duas listas.
    contratos = [{**_publico(c), "na_fila": c["id"] in na_fila,
                  **({"fazer": na_fila[c["id"]]["fazer"], "porque": na_fila[c["id"]]["porque"], "parado": True} if c["id"] in na_fila else {})}
                 for c in lido["contratos"] if c["id"] not in com_pessoa]
    return {
        "ia_ligada": lido["ia_ligada"],
        "fila": [_publico(i) for i in fila if i["grupo"] != "antigo"], "antigos": [_publico(i) for i in antigos],
        "equipe": [_publico(i) for i in equipe],
        "resolvidos": lido["resolvidos"], "lembrados": lido["lembrados"], "contratos": contratos,
        "numeros": {**conta, "agora": sum(conta[g] for g in regra.DE_AGORA), "esperando": len(na_fila), "equipe": len(equipe),
                    "falta_assinar": sum(1 for c in contratos if c["situacao"] == "falta_assinar"),
                    "faltam_dados": sum(1 for c in contratos if c["situacao"] == "faltam_dados")},
    }


# ------------------------------------------------------------------ o endereço das conversas, para o clique ir direto
# O navegador guarda (só em memória) o endereço da conversa dos primeiros leads de cada aba. Abrir a conversa de verdade por
# antecipação não dá: a plataforma marcaria tudo como lido. As mensagens só vão para a tela de antes de 29/12, que ainda
# pode estar aberta no navegador de alguém (ela mostrava uma cópia da conversa; o dono trocou por um carregamento pequeno).
CONVERSAS_POR_VEZ, MENSAGENS_POR_CONVERSA = 15, 20
_SQL_ULTIMAS = f"""
select l.id, l.id_sessao_helena, m.autor, m.tipo, m.texto, m.texto_extraido, m.enviada_em
  from agentesia_leads l
  left join lateral (select x.autor, x.tipo, x.texto, x.texto_extraido, x.enviada_em from agentesia_mensagens x
                      where x.id_lead = l.id and x.autor in ('lead', 'ia', 'humano') order by x.enviada_em desc limit {MENSAGENS_POR_CONVERSA}) m on true
 where l.id = any($1::uuid[]) and l.id_escritorio = $2::uuid
 order by l.id, m.enviada_em"""


class Conversas(BaseModel):
    ids: list[str]
    so_endereco: bool = False


@api.post("/conversas")
async def conversas(dados: Conversas, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    pool = await _so_se_disponivel(pedido, ctx)
    ids = [i for i in dict.fromkeys(dados.ids) if _UUID.fullmatch(i)][:CONVERSAS_POR_VEZ]
    saida: dict[str, Any] = {}

    def endereco(r: Any) -> str | None:
        sessao = str(r["id_sessao_helena"] or "")
        return sessao if re.fullmatch(r"[0-9A-Za-z-]{1,64}", sessao) else None
    if dados.so_endereco:
        return {"conversas": {str(r["id"]): {"sessao": endereco(r)} for r in await pool.fetch(
            "select id, id_sessao_helena from agentesia_leads where id = any($1::uuid[]) and id_escritorio = $2::uuid", ids, ctx.escritorio())}}
    for r in await pool.fetch(_SQL_ULTIMAS, ids, ctx.escritorio()) if ids else []:
        c = saida.setdefault(str(r["id"]), {"sessao": endereco(r), "mensagens": []})
        if r["autor"]:
            texto = (r["texto"] or "").strip()[:1500] if (r["tipo"] or "texto") == "texto" else regra.previa(r["tipo"], r["texto"], r["texto_extraido"], 600)
            c["mensagens"].append({"autor": r["autor"], "texto": texto, "em": _iso(r["enviada_em"])})
    return {"conversas": saida}


# ------------------------------------------------------------------ busca: qualquer lead da conta e onde ele está
BUSCA_MAX = 8
_NOME_SEM_ACENTO = "translate(lower(coalesce(ct.nome, '')), 'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn')"
_SQL_BUSCA = f"""
with achados as materialized (
  select l.id, l.id_contato, l.id_etapa, l.estado, coalesce(l.motivo_estado, '') as motivo, l.ultima_mensagem_lead_em as lead_em,
         greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) as mexeu
    from agentesia_contatos ct
    join agentesia_leads l on l.id_contato = ct.id and l.id_escritorio = $1::uuid
   where ct.id_escritorio = $1::uuid
     and ({_NOME_SEM_ACENTO} like '%' || $2 || '%' or ($3::text <> '' and ct.telefone_normalizado like '%' || $3 || '%'))
     -- número sem agente não tem IA; "produto_trocado" é a ficha antiga de quem trocou de produto
     and l.id_agente is not null and coalesce(l.motivo_estado, '') <> 'produto_trocado' and not {lead_da_lawchat('l')}
   order by (l.estado = 'encerrado'), greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em) desc nulls last
   limit {BUSCA_MAX}
)
select a.id, a.estado, a.motivo, et.codigo as etapa, cd.fase as card, nullif(btrim(ct.nome), '') as nome, ct.telefone_normalizado as telefone,
       um.autor as ult_autor, um.enviada_em as ult_em, not {_SEM_ASSINADO.format(l='a')} as assinou,
       exists (select 1 from agentesia_eventos ev where ev.id_lead = a.id and ev.tipo = '{conclusao.EVENTO}'
                  and ev.criado_em > coalesce(a.lead_em, '-infinity')) as concluido
  from achados a
  join agentesia_contatos ct on ct.id = a.id_contato
  left join agentesia_agente_etapas et on et.id = a.id_etapa
  {_CARD.format(l='a')}
  left join lateral (select m.autor, m.enviada_em from agentesia_mensagens m
                      where m.id_lead = a.id and m.autor in ('lead', 'ia', 'humano') order by m.enviada_em desc limit 1) um on true
 order by (a.estado = 'encerrado'), a.mexeu desc nulls last"""


@api.get("/busca")
async def busca(pedido: Request, q: str = "", ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Quem procura alguém que não está em "Fale agora" descobre onde a pessoa está e abre a conversa."""
    pool = await _so_se_disponivel(pedido, ctx)
    termo = regra.sem_acento(re.sub(r"[%_\\]", "", q.strip())[:60]).strip()
    digitos = re.sub(r"\D", "", termo)
    if len(termo) < 2:
        return {"leads": []}
    return {"leads": [{
        "id": str(r["id"]), "nome": r["nome"] or "Sem nome", "telefone": r["telefone"], "ultima_em": _iso(r["ult_em"]),
        "situacao": regra.onde_esta(r["estado"], r["motivo"], progresso_ia.fase_do_codigo(r["etapa"]), r["card"], r["ult_autor"],
                                    assinou=r["assinou"], concluido=r["concluido"]),
    } for r in await pool.fetch(_SQL_BUSCA, ctx.escritorio(), termo, digitos if len(digitos) >= 4 else "")]}


async def _do_escritorio(pool: Any, id_lead: str, id_escritorio: str) -> Any:
    """O lead, só se for desta conta."""
    linha = _UUID.fullmatch(id_lead or "") and await pool.fetchrow(
        f"""select l.id, l.id_escritorio, l.id_agente, et.codigo as etapa, ct.telefone_normalizado as telefone, cd.fase as card
             from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato
             left join agentesia_agente_etapas et on et.id = l.id_etapa
             {_CARD.format(l='l')}
            where l.id = $1::uuid and l.id_escritorio = $2::uuid""", id_lead, id_escritorio)
    if not linha:
        raise HTTPException(404, "Lead não encontrado.")
    return linha


@api.get("/{id_lead}")
async def caso(id_lead: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    pool = await _so_se_disponivel(pedido, ctx)
    r = await _do_escritorio(pool, id_lead, ctx.escritorio())
    fatos, agentes, zapsign = await _contexto_dos_leads(pool, [r])
    prog = _progresso(r, fatos, agentes, zapsign)
    fase = regra.fase_de_verdade(prog["fase"], r["card"])
    # A equipe já passou da etapa da IA: o que a IA não sabe não quer dizer que falta.
    faltam = prog["faltam"] if fase == prog["fase"] else ["assinatura do contrato"] if fase == "assinatura" else []
    return {"id": str(r["id"]), "sabemos": regra.resumo_do_caso(fatos.get(str(r["id"]), {})), "faltam": faltam, "fase": fase}


async def _marcar(id_lead: str, pedido: Request, ctx: Contexto, acao: str, resumo: str, depois: Any = None) -> dict[str, Any]:
    pool = await _so_se_disponivel(pedido, ctx)
    r = await _do_escritorio(pool, id_lead, ctx.escritorio())
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_leads",
                                            id_registro=str(r["id"]), acao=acao, resumo=resumo, depois=depois)
    _CACHE.limpar()
    return {"ok": True}


@api.post("/{id_lead}/resolvido")
async def resolver(id_lead: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """"Já resolvi": sai da lista. Não mexe na IA nem na conversa; se o lead escrever de novo, ele volta."""
    return await _marcar(id_lead, pedido, ctx, RESOLVIDO, "Lead marcado como resolvido na lista Fale agora")


@api.delete("/{id_lead}/resolvido")
async def reabrir(id_lead: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    return await _marcar(id_lead, pedido, ctx, REABERTO, "Lead devolvido à lista Fale agora")


class Lembrar(BaseModel):
    quando: Literal["1h", "3h", "amanha"]


@api.post("/{id_lead}/lembrar")
async def lembrar(id_lead: str, dados: Lembrar, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """"Lembrar depois": sai da lista e volta sozinho na hora escolhida, ou antes, se o lead escrever."""
    ate = regra.lembrar_ate(dados.quando, agora())
    feito = await _marcar(id_lead, pedido, ctx, regra.LEMBRAR, f"Lead para lembrar {regra.ate_quando(ate, agora())} na lista Fale agora",
                          {"ate": _iso(ate)})
    return {**feito, "lembrar_ate": _iso(ate)}


@api.post("/{id_lead}/ia")
async def deixar_com_a_ia(id_lead: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """"Deixar a IA responder". A regra é conferida de novo aqui: a lista da tela pode ter mudado."""
    from app import ia_controle

    pool = await _so_se_disponivel(pedido, ctx)
    esc = ctx.escritorio()
    r = await _do_escritorio(pool, id_lead, esc)
    item = next((i for i in (await _ler(pool, esc))["fila"] if i["id"] == str(r["id"])), None)
    if not item or not item["ia_pode"]:
        raise HTTPException(409, "Esta conversa precisa de uma pessoa agora.")
    feito = await ia_controle.mudar_ia(pool, esc, ligar=True, origem="painel", id_lead=str(r["id"]), id_usuario=ctx.id_usuario)
    _CACHE.limpar()
    if not feito.get("alterados"):
        raise HTTPException(409, "Não deu para devolver a conversa agora. Tente de novo.")
    return {"ok": True}
