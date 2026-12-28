"""Números da tela Início (dashboard): série por dia, KPIs, agentes, estados, atividades, UF e consumo.

GET /api/inicio/metricas?dias=30. Tudo sai das tabelas agentesia_* do escritório em uso; nada inventado.
Períodos no horário de Brasília. "Conversa" aqui é um lead (um contato num canal).
"""

from __future__ import annotations

import functools
import json
from datetime import datetime, timedelta, timezone
from datetime import time as dtime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.gestao.cache_curto import CacheCurto
from app.gestao.leads_de_teste import chamada_fora, leads_de_teste_cte
from app.gestao.rotas import GESTAO, TODOS, Contexto, _repo

api = APIRouter(prefix="/api")

FUSO = "America/Sao_Paulo"
PAPEIS_QUE_VEEM_HONORARIOS = ("dono_lawchat", "admin_lawchat", "gestor")

# DDD -> UF (Anatel). O telefone do contato fica como 55 + DDD + número.
_DDD_UF: dict[str, str] = {}
for _uf, _ddds in {
    "sp": "11 12 13 14 15 16 17 18 19", "rj": "21 22 24", "es": "27 28", "mg": "31 32 33 34 35 37 38",
    "pr": "41 42 43 44 45 46", "sc": "47 48 49", "rs": "51 53 54 55", "df": "61", "go": "62 64", "to": "63",
    "mt": "65 66", "ms": "67", "ac": "68", "ro": "69", "ba": "71 73 74 75 77", "se": "79", "pe": "81 87",
    "al": "82", "pb": "83", "rn": "84", "ce": "85 88", "pi": "86 89", "pa": "91 93 94", "am": "92 97",
    "rr": "95", "ap": "96", "ma": "98 99",
}.items():
    for _ddd in _ddds.split():
        _DDD_UF[_ddd] = _uf


def uf_do_telefone(telefone: str | None) -> str | None:
    """UF pelo DDD. Aceita com ou sem o 55 na frente; devolve None se não der para saber."""
    digitos = "".join(c for c in (telefone or "") if c.isdigit())
    if digitos.startswith("55") and len(digitos) >= 12:
        digitos = digitos[2:]
    if len(digitos) < 10:
        return None
    return _DDD_UF.get(digitos[:2])


def variacao(atual: float, anterior: float) -> int | None:
    """Variação percentual inteira; sem base (anterior 0) não há variação."""
    if not anterior:
        return None
    return round((atual - anterior) / anterior * 100)


# Quem volta ao Início (ou recarrega) dentro de METRICAS_CACHE_S recebe a mesma resposta, sem ir ao banco de novo; uma
# escrita no painel apaga a cópia (app/gestao/cache_curto.py). A chave inclui escritório, período e papel (o atendente
# não vê consumo).
METRICAS_CACHE_S = 20.0
_METRICAS_CACHE = CacheCurto(METRICAS_CACHE_S)


@api.get("/inicio/metricas")
async def metricas(pedido: Request, dias: int = 30, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    chave = (id(pedido.app), ctx.escritorio(), max(1, min(int(dias), 365)), ctx.papel)
    return await _METRICAS_CACHE.obter(chave, lambda: _calcular_metricas(pedido, dias, ctx))


class TicketDoEscritorio(BaseModel):
    id_produto: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    valor_brl: float | None = Field(default=None, ge=0, le=10_000_000)   # None = volta ao valor da LawChat


@api.put("/inicio/ticket-medio")
async def ajustar_ticket(dados: TicketDoEscritorio, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """11/12 (dono): o escritório ajusta o ticket médio de um produto dele (lápis no cartão Honorários projetados)."""
    pool = _repo(pedido).pool
    esc = ctx.escritorio()
    if not await pool.fetchval(
            """select 1 from agentesia_produtos_ativados where id_escritorio = $1::uuid and id_produto_biblioteca = $2::uuid
                and excluido_em is null limit 1""", esc, dados.id_produto):
        raise HTTPException(404, "Produto não encontrado nesta conta.")
    if dados.valor_brl:
        await pool.execute(
            """update agentesia_escritorios
                  set config = coalesce(config, '{}'::jsonb) || jsonb_build_object('ticket_medio_produtos',
                        coalesce(config->'ticket_medio_produtos', '{}'::jsonb) || jsonb_build_object($2::text, round($3::numeric, 2)))
                where id = $1::uuid""", esc, dados.id_produto, dados.valor_brl)
    else:
        await pool.execute("update agentesia_escritorios set config = config #- array['ticket_medio_produtos', $2::text] where id = $1::uuid",
                           esc, dados.id_produto)
    _METRICAS_CACHE.limpar()
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=esc, tabela="agentesia_escritorios", id_registro=esc, acao="ticket_medio",
        resumo=f"Ticket médio do produto ajustado para R$ {dados.valor_brl:.2f}" if dados.valor_brl else "Ticket médio voltou ao valor da LawChat")
    return {"ok": True}


FUNIL_PADRAO = {"ativo": False, "protocolo": 70, "procedencia": 50}


def funil_do_escritorio(config: Any) -> dict[str, Any]:
    """Funil completo dos honorários (dono, 11/12): desligado por padrão; ligado, o valor projetado considera a taxa de
    protocolo e a procedência das causas (contratos × protocolo% × procedência% × ticket)."""
    config = (json.loads(config) if isinstance(config, str) else config) or {}
    salvo = config.get("funil_honorarios") or {}
    return {"ativo": bool(salvo.get("ativo", False)),
            "protocolo": int(salvo.get("protocolo") or FUNIL_PADRAO["protocolo"]),
            "procedencia": int(salvo.get("procedencia") or FUNIL_PADRAO["procedencia"])}


class FunilDoEscritorio(BaseModel):
    ativo: bool
    protocolo: int = Field(ge=1, le=100)
    procedencia: int = Field(ge=1, le=100)


@api.put("/inicio/funil-honorarios")
async def ajustar_funil(dados: FunilDoEscritorio, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Liga/desliga o funil completo do cartão Honorários projetados e guarda as duas taxas."""
    esc = ctx.escritorio()
    await _repo(pedido).pool.execute(
        """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || jsonb_build_object('funil_honorarios', $2::jsonb)
            where id = $1::uuid""", esc, json.dumps(dados.model_dump()))
    _METRICAS_CACHE.limpar()
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=esc, tabela="agentesia_escritorios", id_registro=esc, acao="funil_honorarios",
        resumo=(f"Funil completo dos honorários ligado: protocolo {dados.protocolo}%, procedência {dados.procedencia}%"
                if dados.ativo else "Funil completo dos honorários desligado"))
    return {"ok": True}


# Brasília não tem horário de verão desde 2019: UTC-3 fixo (os limites do período saem daqui, sem ida ao banco).
_BRASILIA = timezone(timedelta(hours=-3))


def _por_dia(tabela: str, coluna: str, valores: str = "count(*)::bigint as n") -> str:
    return (f"select to_char({coluna} at time zone '{FUSO}', 'YYYY-MM-DD') as dia, {valores} "
            f"from {tabela} where id_escritorio = $1::uuid and {coluna} >= $2 and {_SEM_TESTE[tabela]} group by 1")


# Leads de teste fora dos números (app/gestao/leads_de_teste.py): cada tabela por dia filtra do seu jeito.
_SEM_TESTE = {"agentesia_leads": "id not in (select id from fora)",
              "agentesia_mensagens": "id_lead not in (select id from fora)",
              "agentesia_chamadas_ia": chamada_fora()}


def _lista(sql: str) -> str:
    return f"(select coalesce(json_agg(t), '[]'::json) from ({sql}) t)"


def _um(sql: str) -> str:
    return f"(select row_to_json(t) from ({sql}) t)"


# Todos os números do Início numa consulta só (cada parte vira uma coluna JSON): antes eram 12 consultas em sequência,
# e com o banco em us-west-2 cada ida custa ~200 ms. Parâmetros: $1 escritório, $2 início do período, $3 início do
# período anterior, $4 hoje 00:00 e $5 ontem 00:00 (Brasília).
# Contrato fechado para o cliente (dono, 10/12: "IA + equipe, sempre"; só o superadmin vê "só da IA", no Placar):
# contrato assinado no sistema, card que a EQUIPE moveu para contrato/assinatura/assinado ou conferido "assinou"; o que foi
# conferido "não assinou" sai. Mesma regra do Placar (rotas_equipe_ia). Um por lead; "quando" = a assinatura, senão o card.

def _fechados() -> str:
    """11/12 (dono: "Conquistas 4 e contratos 6 não batem"): a MESMA regra do Placar e do Dashboard (_lead_sql de
    rotas_relatorios): contrato assinado no sistema, card em assinado, card que a equipe moveu para contrato, conferido
    "assinou" no Placar ou assinatura vista na conversa; conferido "não assinou" sai. Um por lead; quando = a assinatura."""
    from app.gestao.rotas_relatorios import _lead_sql   # aqui dentro: rotas_relatorios importa este módulo
    return ("select n.id, n.id_agente, n.assinado_em as quando from ("
            + _lead_sql("l.id_escritorio = $1::uuid and l.id not in (select id from fora)")
            + " select id, id_agente, assinado_em from n where assinado) n")


EM_JOGO_DIAS = 90   # janela do "em jogo" (dono, 12/12: 90 dias, vale para todos)


def _em_jogo() -> str:
    """Honorários em jogo (dono, 11/12): leads já qualificados cujo card está em "Contrato em elaboração" ou "Aguardando
    assinatura" (ou a IA os levou a essas etapas) e que ainda não contam como fechados.
    12/12 (dono): só quem teve movimento nos últimos EM_JOGO_DIAS (conversa do lead, resposta da IA ou card mexido). Sem a
    janela, lead parado havia meses contava (Gasparotto R$ 4,1 mi, 148 parados há +90 dias; Meire R$ 1,94 mi).
    Usa as CTEs `fora` e `fech` de quem chama (20/12: refazer aqui a conta dos fechados dobrava o tempo da tela)."""
    return """select l.id, l.id_agente from agentesia_leads l
     left join agentesia_agente_etapas e on e.id = l.id_etapa
    where l.id_escritorio = $1::uuid and l.id not in (select id from fora) and l.estado <> 'encerrado'
      and l.id not in (select id from fech)
      and greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em,
                   (select max(x.atualizado_em_helena) from agentesia_crm_espelho x where x.id_lead = l.id))
          >= now() - interval '""" + str(EM_JOGO_DIAS) + """ days'
      and (e.codigo in ('contratos', 'assinatura')
           or (select x.fase from agentesia_crm_espelho x where x.id_lead = l.id and not x.arquivado
                order by x.atualizado_em_helena desc nulls last limit 1) in ('contratos', 'assinatura'))"""


# Tempo que a IA poupou da equipe (dono, 19/12): cada tarefa que a IA fez no período × os minutos que uma pessoa levaria
# para fazer a mesma coisa à mão. São tempos de referência, de propósito conservadores; a tela mostra a conta.
#   resposta   abrir a conversa, ler, pensar e escrever (a resposta mediana da IA tem ~110 letras)
#   followup   achar o lead parado, reler onde parou e escrever o lembrete
#   contrato   copiar os dados do lead para o modelo, conferir e mandar o link de assinatura
#   resumo     reler a conversa inteira e escrever o resumo do caso para a equipe
#   card       abrir o CRM e mudar o card de etapa
TAREFAS_DA_IA = [("resposta", "Respostas aos leads", 2.0), ("followup", "Follow-ups enviados", 2.0),
                 ("contrato", "Contratos preparados", 15.0), ("resumo", "Resumos de conversa", 5.0),
                 ("card", "Cards movidos no CRM", 0.5)]


def _sql_tarefas() -> str:
    """Quantas tarefas de cada tipo a IA fez no período ($2 em diante) e no anterior ($3 até $2), sem lead de teste."""
    def par(quando: str, onde: str = "true") -> str:
        return f"count(*) filter (where {onde} and {quando} >= $2)::int, count(*) filter (where {onde} and {quando} < $2)::int"
    acoes = " union all ".join(
        f"select '{codigo}', {par('a.criado_em', f'a.tipo in ({tipos})')} from acoes a"
        for codigo, tipos in (("contrato", "'gerar_contrato'"), ("card", "'mover_card'"),
                              ("resumo", "'resumir_conversa', 'resumir_qualificacao', 'resumir_contrato'")))
    return f"""with acoes as materialized (
                 select a.tipo, a.criado_em from agentesia_acoes a
                  where a.id_escritorio = $1::uuid and a.situacao = 'feita' and a.criado_em >= $3
                    and a.tipo in ('gerar_contrato', 'mover_card', 'resumir_conversa', 'resumir_qualificacao', 'resumir_contrato')
                    -- a etapa "Análise Manual" (27/12) não conta: é a passagem para a equipe, não trabalho poupado
                    and not (a.tipo = 'mover_card' and coalesce(a.dados->>'gatilho', '') like 'analise_manual%')
                    and a.id_lead is not null and a.id_lead not in (select id from fora))
               select t.codigo, t.agora, t.antes from (
                 select 'resposta' as codigo, {par('t.iniciado_em')} from agentesia_turnos t
                  where t.id_escritorio = $1::uuid and t.iniciado_em >= $3 and t.modo = 'producao' and t.situacao = 'respondido'
                    and t.id_lead not in (select id from fora)
                 union all
                 select 'followup', {par('f.enviado_em')} from agentesia_followups f
                  where f.id_escritorio = $1::uuid and f.situacao = 'enviado' and f.enviado_em >= $3
                    and f.id_lead not in (select id from fora)
                 union all {acoes}) t(codigo, agora, antes)"""


def tempo_poupado(linhas: list[dict[str, Any]]) -> dict[str, Any]:
    """{minutos, variacao, tarefas, itens}: a soma das tarefas × os minutos de referência de cada uma."""
    por = {r["codigo"]: r for r in linhas}
    itens = []
    antes = 0.0
    for codigo, nome, cada in TAREFAS_DA_IA:
        n = int((por.get(codigo) or {}).get("agora") or 0)
        antes += int((por.get(codigo) or {}).get("antes") or 0) * cada
        itens.append({"codigo": codigo, "nome": nome, "quantidade": n, "minutos_cada": cada, "minutos": round(n * cada)})
    minutos = round(sum(i["quantidade"] * i["minutos_cada"] for i in itens))
    return {"minutos": minutos, "variacao": variacao(minutos, antes), "tarefas": sum(i["quantidade"] for i in itens),
            "itens": itens}


@functools.lru_cache(maxsize=1)
def _sql_metricas() -> str:
    _FECHADOS = _fechados()
    # fech: os contratos fechados (IA + equipe) uma vez só, para o total, o ranking dos agentes, as atividades e os produtos.
    return ("with " + leads_de_teste_cte("l.id_escritorio = $1::uuid") + ",\nfech as materialized (" + _FECHADOS + ")"
            + "\nselect " + ",\n".join([
        _lista(_por_dia("agentesia_leads", "criado_em")) + " as leads_dia",
        _lista(_por_dia("agentesia_mensagens", "enviada_em")) + " as msgs_dia",
        _lista(_por_dia("agentesia_chamadas_ia", "criado_em",
                        "sum(tokens_entrada + tokens_saida)::bigint as tokens, sum(custo_usd)::float8 as custo")) + " as ia_dia",
        _um("""select
                 (select count(*) from agentesia_leads where id_escritorio = $1::uuid and id not in (select id from fora) and criado_em >= $4)::int as conv_hoje,
                 (select count(*) from agentesia_leads where id_escritorio = $1::uuid and id not in (select id from fora) and criado_em >= $5 and criado_em < $4)::int as conv_ontem,
                 (select count(*) from agentesia_leads where id_escritorio = $1::uuid and id not in (select id from fora) and criado_em >= $2)::int as conv,
                 (select count(*) from agentesia_leads where id_escritorio = $1::uuid and id not in (select id from fora) and criado_em >= $3 and criado_em < $2)::int as conv_antes,
                 (select count(*) from agentesia_mensagens where id_escritorio = $1::uuid and id_lead not in (select id from fora) and enviada_em >= $2)::int as msgs,
                 (select count(*) from agentesia_mensagens where id_escritorio = $1::uuid and id_lead not in (select id from fora) and enviada_em >= $3 and enviada_em < $2)::int as msgs_antes,
                 (select coalesce(sum(tokens_entrada + tokens_saida), 0) from agentesia_chamadas_ia where id_escritorio = $1::uuid and """ + chamada_fora() + """ and criado_em >= $2)::bigint as tokens,
                 (select coalesce(sum(tokens_entrada + tokens_saida), 0) from agentesia_chamadas_ia where id_escritorio = $1::uuid and """ + chamada_fora() + """ and criado_em >= $3 and criado_em < $2)::bigint as tokens_antes,
                 (select coalesce(sum(custo_usd), 0) from agentesia_chamadas_ia where id_escritorio = $1::uuid and """ + chamada_fora() + """ and criado_em >= $2)::float8 as custo_usd""") + " as totais",
        _lista("""select a.id, a.nome, a.situacao, a.modo, a.produto,
                      (select b.nome from agentesia_produtos_ativados pa join agentesia_biblioteca_produtos b on b.id = pa.id_produto_biblioteca
                        where pa.id_agente = a.id and pa.excluido_em is null order by pa.criado_em desc limit 1) as produto_nome,
                      (select count(*) from agentesia_leads l where l.id_agente = a.id and l.id not in (select id from fora) and l.criado_em >= $2)::int as conversas,
                      (select count(*) from agentesia_leads l where l.id_agente = a.id and l.id not in (select id from fora) and l.criado_em >= $3 and l.criado_em < $2)::int as conversas_antes,
                      -- 12/12 (dono: "a conversão não bate"): mesma safra do Dashboard e do círculo de Conversão do Painel
                      -- inicial (dos leads que chegaram no período, quantos assinaram). Antes contava toda assinatura do
                      -- período, também de lead antigo, e dividia pelos leads novos (Karina: 6/144 = 4,2% contra 4/144 = 2,8%).
                      (select count(*) from fech f join agentesia_leads lf on lf.id = f.id
                        where f.id_agente = a.id and lf.criado_em >= $2)::int as assinados
               from agentesia_agentes a where a.id_escritorio = $1::uuid
               -- pelo nome da coluna: com a posição, o nome do produto (6ª) virou o critério e a tela mostra só os 5 primeiros
               order by conversas desc, assinados desc, a.criado_em""") + " as agentes",
        _lista("""select estado, count(*)::int as total from agentesia_leads
               where id_escritorio = $1::uuid and id not in (select id from fora) and (criado_em >= $2 or ultima_mensagem_lead_em >= $2)
               group by 1 order by 2 desc""") + " as estados",
        """(select avg(extract(epoch from (x.ia - x.lead)))::float8 from (
                 -- 12/12 (migrações): conversa trazida do sistema antigo (id_externo "n8n:..."/"weaver:...") não mede esta
                 -- IA; a Meire mostrava 1h49 de resposta média, que era o tempo do n8n.
                 select (select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead'
                           and coalesce(m.id_externo, '') !~ '^(n8n|weaver):') as lead,
                        (select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'ia'
                           and coalesce(m.id_externo, '') !~ '^(n8n|weaver):') as ia
                 from agentesia_leads l where l.id_escritorio = $1::uuid and l.id not in (select id from fora) and l.criado_em >= $2) x
               where x.lead is not null and x.ia is not null and x.ia >= x.lead) as resposta""",
        _lista("""select l.id, l.estado, l.motivo_estado, l.criado_em, c.nome, c.telefone_normalizado as telefone,
                      a.id as id_agente, a.nome as agente, e.codigo as etapa,
                      l.id in (select id from fech) as assinado,
                      l.criado_em > now() - interval '24 hours' as recente,
                      greatest(l.atualizado_em, coalesce(l.ultima_mensagem_lead_em, l.criado_em),
                               coalesce(l.ultima_resposta_ia_em, l.criado_em)) as momento
               from agentesia_leads l
               join agentesia_contatos c on c.id = l.id_contato
               left join agentesia_agentes a on a.id = l.id_agente
               left join agentesia_agente_etapas e on e.id = l.id_etapa
               where l.id_escritorio = $1::uuid and l.id not in (select id from fora)
               order by momento desc limit 8""") + " as atividades",
        _um("""select count(*) filter (where f.situacao in ('pendente', 'reservado'))::int as pendentes,
                      count(*) filter (where f.situacao = 'enviado' and f.enviado_em >= $2)::int as enviados,
                      count(*) filter (where f.situacao = 'enviado' and f.enviado_em >= $2 and exists (
                        select 1 from agentesia_mensagens m where m.id_lead = f.id_lead and m.autor = 'lead' and m.enviada_em > f.enviado_em))::int as respondidos,
                      count(*) filter (where f.situacao = 'enviado' and f.enviado_em >= $3 and f.enviado_em < $2)::int as enviados_antes,
                      count(*) filter (where f.situacao = 'enviado' and f.enviado_em >= $3 and f.enviado_em < $2 and exists (
                        select 1 from agentesia_mensagens m where m.id_lead = f.id_lead and m.autor = 'lead' and m.enviada_em > f.enviado_em))::int as respondidos_antes
               from agentesia_followups f where f.id_escritorio = $1::uuid and f.id_lead not in (select id from fora)""") + " as followup",
        _um("select count(*)::int as total from fech") + " as contratos_total",
        _lista(_sql_tarefas()) + " as tarefas",
        # Atendidos de fato (dono, 11/12): leads que receberam resposta da IA no período (o que gasta token), por dia e no total.
        _lista(f"""select to_char(m.enviada_em at time zone '{FUSO}', 'YYYY-MM-DD') as dia, count(distinct m.id_lead)::int as n
               from agentesia_mensagens m where m.id_escritorio = $1::uuid and m.autor = 'ia' and m.enviada_em >= $2
                 and m.id_lead not in (select id from fora) group by 1""") + " as atendidos_dia",
        _um("""select count(distinct m.id_lead)::int as n from agentesia_mensagens m
               where m.id_escritorio = $1::uuid and m.autor = 'ia' and m.enviada_em >= $2 and m.id_lead not in (select id from fora)""") + " as atendidos",
        # 11/12 (dono): o escritório pode ajustar o ticket do produto (config.ticket_medio_produtos[id do produto]);
        # sem ajuste vale o da equipe LawChat (Admin › Produtos).
        _lista("""select coalesce(pa.id_produto_biblioteca::text, pa.id::text) as id_produto,
                      count(*)::int as total, count(*) filter (where f.quando >= $2)::int as periodo
               from fech f
               join agentesia_produtos_ativados pa on pa.id_agente = f.id_agente and pa.id_escritorio = $1::uuid
               group by 1""") + " as contratos_por_produto",
        _lista("""select coalesce(pa.id_produto_biblioteca::text, pa.id::text) as id_produto, count(*)::int as n
               from (""" + _em_jogo() + """) j
               join agentesia_produtos_ativados pa on pa.id_agente = j.id_agente and pa.id_escritorio = $1::uuid
               group by 1""") + " as em_jogo",
        _lista("""select distinct on (pa.id_produto_biblioteca) pa.id_produto_biblioteca::text as id_produto, b.nome,
                      coalesce(nullif(b.config_modelo->>'ticket_medio', '')::numeric, 0)::float8 as ticket_padrao,
                      nullif(e.config->'ticket_medio_produtos'->>(pa.id_produto_biblioteca::text), '')::float8 as ticket_escritorio
               from agentesia_produtos_ativados pa join agentesia_biblioteca_produtos b on b.id = pa.id_produto_biblioteca
               join agentesia_escritorios e on e.id = pa.id_escritorio
               where pa.id_escritorio = $1::uuid and pa.excluido_em is null
               order by pa.id_produto_biblioteca, pa.criado_em desc""") + " as produtos_ticket",
        _um("""select count(*) filter (where p.status = 'ativo')::int as ativos, count(*)::int as total,
                      coalesce(array_agg(distinct b.nome) filter (where p.status = 'ativo' and b.nome is not null), '{}') as nomes
               from agentesia_produtos_ativados p left join agentesia_biblioteca_produtos b on b.id = p.id_produto_biblioteca
               where p.id_escritorio = $1::uuid and p.excluido_em is null""") + " as produtos",
        _lista("""select c.telefone_normalizado as telefone, count(*)::int as leads,
                      count(*) filter (where l.id in (select id from fech))::int as contratos
               from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
               where l.id_escritorio = $1::uuid and l.id not in (select id from fora) and l.criado_em >= $2 and c.telefone_normalizado is not null
               group by 1""") + " as por_ddd",
    ]))


def _json(valor: Any, vazio: Any) -> Any:
    if valor is None:
        return vazio
    return json.loads(valor) if isinstance(valor, str) else valor


async def _calcular_metricas(pedido: Request, dias: int, ctx: Contexto) -> dict[str, Any]:
    import asyncio

    from app import consumo

    repo = _repo(pedido)
    id_escritorio = ctx.escritorio()
    dias = max(1, min(int(dias), 365))
    hoje = datetime.now(_BRASILIA).date()

    def meia_noite(dia: Any) -> datetime:
        return datetime.combine(dia, dtime.min, tzinfo=_BRASILIA)

    inicio, anterior = meia_noite(hoje - timedelta(days=dias - 1)), meia_noite(hoje - timedelta(days=2 * dias - 1))
    ve_honorarios = ctx.papel in PAPEIS_QUE_VEEM_HONORARIOS
    # O custo real e o limite em US$ são só da equipe LawChat (docs/COBRANCA_TOKENS.md: o cliente nunca vê US$, cotação
    # nem markup).
    ve_custo = ctx.admin
    inicio_mes = consumo.inicio_do_mes()

    async def sem_consumo() -> None:
        return None

    # Três leituras independentes em paralelo: o escritório (limite), os números (uma consulta) e o consumo do mês.
    escritorio, linha, dados_consumo = await asyncio.gather(
        repo.escritorio(id_escritorio),
        repo.pool.fetchrow(_sql_metricas(), id_escritorio, inicio, anterior, meia_noite(hoje), meia_noite(hoje - timedelta(days=1))),
        repo.consumo_do_mes(id_escritorio, inicio_mes) if ve_custo else sem_consumo())
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")

    contratos_total = int((_json(linha["contratos_total"], {}) or {}).get("total") or 0)
    atendidos_dia = {r["dia"]: r["n"] for r in _json(linha["atendidos_dia"], [])}
    atendidos = int((_json(linha["atendidos"], {}) or {}).get("n") or 0)
    # Honorários projetados (pedido do dono, 10/12): contratos assinados de cada produto × o ticket médio que a equipe
    # LawChat definiu no produto da biblioteca (Admin › Produtos, config_modelo.ticket_medio). Só quem gere a conta vê.
    produtos_ticket = _json(linha["produtos_ticket"], [])
    ticket_de = {p["id_produto"]: (p["ticket_escritorio"] or p["ticket_padrao"] or 0) for p in produtos_ticket}
    por_produto = [{**r, "ticket": ticket_de.get(r["id_produto"], 0)} for r in _json(linha["contratos_por_produto"], [])]
    contratos_de = {r["id_produto"]: r for r in por_produto}
    honorarios = {
        "periodo": round(sum(r["periodo"] * (r["ticket"] or 0) for r in por_produto), 2),
        "total": round(sum(r["total"] * (r["ticket"] or 0) for r in por_produto), 2),
        "produtos_com_ticket": sum(1 for v in ticket_de.values() if v and v > 0),
        "contratos_sem_ticket": sum(r["total"] for r in por_produto if not r["ticket"]),
        "em_jogo": round(sum(r["n"] * ticket_de.get(r["id_produto"], 0) for r in _json(linha["em_jogo"], [])), 2),
        "leads_em_jogo": sum(r["n"] for r in _json(linha["em_jogo"], [])),
        "funil": funil_do_escritorio(escritorio.get("config")),
        "produtos": [{"id_produto": p["id_produto"], "nome": p["nome"], "ticket_padrao": p["ticket_padrao"] or None,
                      "ticket_escritorio": p["ticket_escritorio"], "contratos": (contratos_de.get(p["id_produto"]) or {}).get("total", 0),
                      "contratos_periodo": (contratos_de.get(p["id_produto"]) or {}).get("periodo", 0)}
                     for p in produtos_ticket],
    } if ve_honorarios else None
    leads_dia = {r["dia"]: r["n"] for r in _json(linha["leads_dia"], [])}
    msgs_dia = {r["dia"]: r["n"] for r in _json(linha["msgs_dia"], [])}
    ia_dia = {r["dia"]: (r["tokens"], r["custo"]) for r in _json(linha["ia_dia"], [])}
    serie = []
    for i in range(dias):
        dia = (hoje - timedelta(days=dias - 1 - i)).isoformat()
        tokens, custo = ia_dia.get(dia, (0, 0.0))
        serie.append({"date": dia, "conv": int(leads_dia.get(dia, 0)), "msgs": int(msgs_dia.get(dia, 0)),
                      "tokens": int(tokens or 0), "custo_usd": round(float(custo or 0), 4) if ve_custo else None})
    totais = _json(linha["totais"], {}) or {}
    agentes = _json(linha["agentes"], [])
    estados = _json(linha["estados"], [])
    resposta = linha["resposta"]
    atividades = _json(linha["atividades"], [])
    for item in atividades:
        if item["assinado"]:
            item["tipo"] = "contrato_assinado"
        elif item["estado"] == "encerrado":
            item["tipo"] = "encerrada"
        elif item["estado"] == "pausado":
            item["tipo"] = "pausada"
        elif item["recente"]:
            item["tipo"] = "nova"
        else:
            item["tipo"] = "em_andamento"
    followup = _json(linha["followup"], {}) or {}
    poupado = tempo_poupado(_json(linha["tarefas"], []))
    produtos = _json(linha["produtos"], {}) or {}
    por_ddd = _json(linha["por_ddd"], [])

    geo_leads: dict[str, int] = {}
    geo_contratos: dict[str, int] = {}
    for linha in por_ddd:
        uf = uf_do_telefone(linha["telefone"])
        if uf:
            geo_leads[uf] = geo_leads.get(uf, 0) + linha["leads"]
            if linha["contratos"]:
                geo_contratos[uf] = geo_contratos.get(uf, 0) + linha["contratos"]

    # ---------------------------------------------------------- consumo do mês (só a equipe LawChat)
    consumo_mes = None
    if ve_custo and dados_consumo is not None:
        dados = dados_consumo
        config = escritorio.get("config") or {}
        config = config if isinstance(config, dict) else json.loads(config)
        situacao = consumo.avaliar(dados["gasto_usd"], config)
        limite = consumo.config_do_limite(config)
        dias_no_mes = max(1, hoje.day)
        media = situacao.gasto_usd / dias_no_mes
        previsao = None
        if limite["mensal_usd"] and media > 0:
            previsao = max(0, int((limite["mensal_usd"] - situacao.gasto_usd) / media))
        consumo_mes = {"gasto_usd": situacao.gasto_usd, "limite_usd": limite["mensal_usd"], "ao_estourar": limite["ao_estourar"],
                       "percentual": situacao.percentual, "bloqueado": situacao.bloqueado,
                       "media_dia_usd": round(media, 4), "previsao_dias": previsao, "mes": inicio_mes.strftime("%Y-%m")}

    ativos = [a for a in agentes if a["situacao"] == "ativo"]
    enviados = followup.get("enviados") or 0
    enviados_antes = followup.get("enviados_antes") or 0
    taxa = round((followup.get("respondidos") or 0) / enviados * 100) if enviados else None
    taxa_antes = round((followup.get("respondidos_antes") or 0) / enviados_antes * 100) if enviados_antes else None
    return {
        "dias": dias,
        "serie": serie,
        "conversas_hoje": totais.get("conv_hoje", 0),
        "conversas_ontem": totais.get("conv_ontem", 0),
        "conversas_hoje_variacao": variacao(totais.get("conv_hoje", 0), totais.get("conv_ontem", 0)),
        "conversas_periodo": totais.get("conv", 0),
        "conversas_variacao": variacao(totais.get("conv", 0), totais.get("conv_antes", 0)),
        "mensagens": totais.get("msgs", 0),
        "mensagens_variacao": variacao(totais.get("msgs", 0), totais.get("msgs_antes", 0)),
        "tokens": int(totais.get("tokens") or 0),
        "tokens_variacao": variacao(int(totais.get("tokens") or 0), int(totais.get("tokens_antes") or 0)),
        "custo_periodo_usd": round(float(totais.get("custo_usd") or 0), 4) if ve_custo else None,
        "agentes_ativos": len(ativos),
        # Ligados de verdade (fora do modo teste): o Painel inicial só sai da tela "Ative o seu primeiro agente" com um.
        "agentes_no_ar": len([a for a in ativos if (a.get("modo") or "producao") != "teste"]),
        "agentes_total": len(agentes),
        # De todos os agentes (o ranking abaixo leva só os 5 primeiros).
        "contratos_periodo": sum(int(a["assinados"] or 0) for a in agentes),
        "ranking_agentes": [{"id": a["id"], "nome": a["nome"], "situacao": a["situacao"], "modo": a["modo"],
                             "produto": a.get("produto_nome") or None,
                             "conversas": a["conversas"], "assinados": a["assinados"],
                             "variacao": variacao(a["conversas"], a["conversas_antes"])} for a in agentes[:5]],
        "estados": estados,
        "resposta_media_s": round(resposta) if resposta is not None else None,
        "atividades": [{k: item[k] for k in ("id", "tipo", "estado", "motivo_estado", "nome", "telefone",
                                              "id_agente", "agente", "etapa", "momento", "criado_em")} for item in atividades],
        "followup": {"pendentes": followup.get("pendentes", 0), "enviados": enviados,
                     "respondidos": followup.get("respondidos", 0), "taxa_resposta": taxa,
                     "taxa_variacao": (taxa - taxa_antes) if taxa is not None and taxa_antes is not None else None},
        # Placas de mérito do Painel inicial (10/12): contratos assinados de todo o tempo (um por lead).
        "contratos_total": contratos_total,
        "tempo_poupado": poupado,
        "atendidos": {"total": atendidos, "serie": [{"dia": d["date"], "n": int(atendidos_dia.get(d["date"], 0))} for d in serie]},
        "honorarios": honorarios,
        "produtos": {"ativos": produtos.get("ativos", 0), "total": produtos.get("total", 0), "nomes": list(produtos.get("nomes") or [])},
        "uf": {"leads": geo_leads, "contratos": geo_contratos},
        "consumo": consumo_mes,
    }
