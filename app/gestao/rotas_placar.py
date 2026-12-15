"""Placar da IA (Superadmin): como a IA está indo, para acompanhar cada pequena vitória. Só a equipe LawChat (ADMIN).

  GET /api/admin/placar?periodo=hoje|ontem|3d|7d|30d|total&escritorio=<id>

Devolve, para todos os escritórios (ou um só):
  kpis         leads, contratos assinados, confeccionados (contrato gerado), desqualificados, conversão, eficiência,
               % qualificado, conversas que a IA atendeu, % de conversas sem defeito, custo da IA (US$ e R$), custo por
               lead e por contrato; cada um com o período anterior do mesmo tamanho para comparar
  funil        SDR > Closer > Contratos > Assinatura > Assinado (mesma regra do Dashboard de Relatórios) + desqualificados
  defeitos     os defeitos da lista de problemas recorrentes, achados automaticamente nas mensagens que a IA mandou
               (quantas conversas tiveram cada um e alguns exemplos com o trecho)
  travas       quantas vezes o motor segurou um erro antes de chegar ao lead (eventos de trava do turno)
  semanas      as últimas 8 semanas (segunda a domingo): leads, contratos, conversas, % sem defeito, custo por lead
  escritorios  por escritório: leads, contratos, conversão, conversas, % sem defeito, custo
  antes_depois por escritório: o CRM nos 30 dias antes da IA em código assumir (era do n8n) contra os últimos 30 dias
  vitorias     frases curtas do que melhorou (semana contra a anterior, contratos, recordes)

Só leitura. Conta só os leads que a IA atendeu de fato (app/gestao/leads_de_teste.py: fora o teste, a IA desligada
e o número de suporte da LawChat). Os defeitos são achados por regra
(texto das mensagens), não por leitura humana: servem para ver a tendência, não como nota final de cada conversa.
"""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.cobranca import COTACAO_PADRAO
from app.gestao.cache_curto import CacheQuente
from app.gestao.leads_de_teste import chamada_que_conta, lead_de_teste
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_execucoes import TRAVAS, TITULOS_EXTRA
from app.gestao.rotas_relatorios import _AGREGADOS_FUNIL, _BRASILIA, _TOTAIS, _funil, _lead_sql, _lista, _pct, _um

api = APIRouter(prefix="/api/admin/placar")

UUID = re.compile(r"[0-9a-fA-F-]{36}")
PERIODOS = {"hoje": "Hoje", "ontem": "Ontem", "3d": "3 dias", "7d": "7 dias", "30d": "30 dias", "total": "Total"}
SEMANAS = 8
MAX_DIAS_DEFEITOS = 90          # as mensagens lidas para achar defeitos vão no máximo até 90 dias atrás
_CACHE = CacheQuente(600.0)   # 11/12: renova sozinho a cada 10 min (ver CacheQuente)

# ------------------------------------------------------------------ defeitos (regra sobre o texto da IA)
DEFEITOS = {
    "pergunta_repetida": ("Pergunta repetida", "A IA fez de novo uma pergunta que já tinha feito na conversa."),
    # 09/12 (dono): abrir com "Entendi"/"Certo", confirmar ("Só pra confirmar") e "Fico à disposição" na despedida não
    # são erro. Fala de robô é o que soa como sistema: "Posso ajudar em algo mais?", Markdown vazado e "sou uma IA".
    "fala_de_robo": ("Fala de robô", "Fecho de telemarketing (\"Posso ajudar em algo mais?\"), marcação vazada (**, ###) "
                                    "ou a IA dizendo que é IA ou assistente virtual."),
    "baloes_demais": ("Mensagens demais seguidas", "6 ou mais mensagens da IA em sequência (em menos de 30 min), sem o lead responder."),
    "acento_quebrado": ("Acento quebrado", "Texto com caractere estragado (ex.: \"rE1pidas\", \"Ã§\")."),
    "envio_falhou": ("Mensagem não chegou", "Uma mensagem da IA falhou no envio pelo WhatsApp."),
    "erro_no_turno": ("Erro na resposta", "A IA deu erro ao responder (o lead pode ter ficado sem resposta)."),
}
_ROBO = re.compile(r"posso (?:te )?ajudar em (?:algo|mais alguma coisa)|\*\*|^#{1,4} |"
                   r"\b(?:sou|como) (?:uma|um) (?:ia|intelig[eê]ncia artificial|assistente virtual|rob[oô])\b",
                   re.I | re.M)
_ACENTO = re.compile(r"[a-z][A-F][0-9][a-z]|Ã[\u0080-¿§£©¡³ª]")
BALOES_SEGUIDOS = 6
JANELA_RAJADA_S = 30 * 60
MAX_EXEMPLOS = 50               # conversas listadas por defeito (para abrir e marcar como resolvida)
# Defeito que a equipe conferiu e marcou como resolvido (pedido do dono, 09/12): um evento 'info' por conversa e tipo
# (não aparece em Erros). O defeito daquela conversa sai da contagem em aberto; o % sem defeito segue com todos.
TIPO_RESOLVIDO = "defeito_resolvido"


async def defeitos_resolvidos(pool: Any) -> set[tuple[str, str]]:
    linhas = await pool.fetch("select id_lead::text as lead, detalhe->>'codigo' as codigo from agentesia_eventos "
                              "where tipo = $1 and id_lead is not null", TIPO_RESOLVIDO)
    return {(r["lead"], r["codigo"]) for r in linhas}


def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9? ]", " ", t)).strip()


def _pergunta(texto: str) -> str | None:
    """A última frase com "?" da mensagem, normalizada (curta demais não conta: "ok?", "certo?")."""
    frases = [f for f in re.split(r"(?<=[?!.])\s+|\n+", texto or "") if "?" in f]
    if not frases:
        return None
    p = _normalizar(frases[-1])
    return p if len(p) >= 18 else None


def _mesma_pergunta(a: str, b: str) -> bool:
    """Mesma pergunta com outras palavras em volta ("Me conta: você trabalha...?" contra "Você trabalha...?")."""
    curta, longa = sorted((a, b), key=len)
    if curta in longa:
        return True
    if len(curta) < 0.8 * len(longa):              # tamanhos muito diferentes nunca chegam a 0,9
        return False
    m = SequenceMatcher(None, a, b)
    return m.real_quick_ratio() >= 0.9 and m.quick_ratio() >= 0.9 and m.ratio() >= 0.9


_SAUDACAO = re.compile(r"^(?:oi+|ola|bom dia|boa tarde|boa noite|tudo bem|opa|e ai|ok|oie)(?: [a-z]+)?$")


def _respondeu(texto: str) -> bool:
    normal = _normalizar(texto)
    return bool(normal) and "?" not in texto and not _SAUDACAO.match(normal.replace("?", "").strip())


# 11/12 (dono): o pedido da nota de avaliação no encerramento pode voltar (outro encerramento) e não é defeito.
_PODE_REPETIR = re.compile(r"(?i)avaliar com uma nota|nota de 1 a 5|avalie (?:o|nosso) atendimento")

def ocorrencias_de_defeitos(msgs: list[dict[str, Any]]) -> list[tuple[str, Any, str]]:
    """Cada defeito da conversa com o horário da mensagem: [(codigo, enviada_em, trecho)]. Uma passada só.

    msgs em ordem ({autor, texto, situacao_envio, enviada_em}). Só olha o que a IA mandou; o erro de turno entra por
    fora. A mesma regra vale para qualquer janela: o placar separa por horário depois (período, anterior, semanas).
    """
    achados: list[tuple[str, Any, str]] = []
    perguntas: list[str] = []
    lead_falou_depois = False
    seguidas = 0
    anterior_ia = None
    for m in msgs:
        if m.get("autor") == "lead":
            # 09/12 (Coelho): repetir a pergunta depois de um "Oi" ou de responder a uma pergunta do lead ("Onde fica o
            # escritório?") não é defeito: o lead ainda não respondeu. Só conta quando ele disse outra coisa.
            if _respondeu(m.get("texto") or ""):
                lead_falou_depois = True
            seguidas = 0
            continue
        if m.get("autor") != "ia":
            seguidas = 0
            continue
        texto = m.get("texto") or ""
        em = m.get("enviada_em")
        # Rajada: balões a menos de 30 min um do outro. Retomadas (follow-ups) horas depois não somam (09/12).
        if em and anterior_ia and (em - anterior_ia).total_seconds() > JANELA_RAJADA_S:
            seguidas = 0
        anterior_ia = em or anterior_ia
        seguidas += 1
        if seguidas == BALOES_SEGUIDOS:
            achados.append(("baloes_demais", em, texto[:160]))
        if m.get("situacao_envio") == "falhou":
            achados.append(("envio_falhou", em, texto[:160] or "(mídia)"))
        if _ROBO.search(texto):
            achados.append(("fala_de_robo", em, texto[:160]))
        if _ACENTO.search(texto):
            achados.append(("acento_quebrado", em, texto[:160]))
        p = _pergunta(texto)
        if p:
            if lead_falou_depois and not _PODE_REPETIR.search(texto) and any(_mesma_pergunta(p, q) for q in perguntas[-40:]):
                achados.append(("pergunta_repetida", em, texto[:160]))
            perguntas.append(p)
            lead_falou_depois = False
    return achados


def defeitos_da_conversa(msgs: list[dict[str, Any]]) -> dict[str, str]:
    """{codigo: trecho do 1º exemplo} da conversa inteira (atalho de ocorrencias_de_defeitos)."""
    achados: dict[str, str] = {}
    for codigo, _em, trecho in ocorrencias_de_defeitos(msgs):
        achados.setdefault(codigo, trecho)
    return achados


# ------------------------------------------------------------------ marcar como resolvido
class DefeitoResolvido(BaseModel):
    codigo: str
    leads: list[str] = Field(min_length=1, max_length=MAX_EXEMPLOS)


@api.post("/defeitos/resolver")
async def resolver_defeitos(dados: DefeitoResolvido, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Marca o defeito destas conversas como resolvido (conferido pela equipe). Pode marcar de novo sem duplicar."""
    if dados.codigo not in DEFEITOS:
        raise HTTPException(400, "Defeito inválido.")
    leads = sorted({x for x in dados.leads if UUID.fullmatch(x)})
    if not leads:
        raise HTTPException(400, "Nenhuma conversa válida.")
    pool = _repo(pedido).pool
    feitos = await pool.fetchval(
        """with novos as (
             insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe,
                                            resolvido_em, resolvido_por)
             select l.id_escritorio, l.id, $1, 'info', 'lawchat', $2, jsonb_build_object('codigo', $3::text), now(),
                    $5::uuid
               from agentesia_leads l
              where l.id = any($4::uuid[])
                and not exists (select 1 from agentesia_eventos e where e.id_lead = l.id and e.tipo = $1
                                  and e.detalhe->>'codigo' = $3)
             returning 1)
           select count(*)::int from novos""",
        TIPO_RESOLVIDO, f"Defeito marcado como resolvido: {DEFEITOS[dados.codigo][0]}", dados.codigo, leads,
        ctx.id_usuario)
    _CACHE.limpar()
    return {"ok": True, "marcados": feitos}


# ------------------------------------------------------------------ períodos
def _limites(periodo: str, agora: datetime) -> tuple[datetime, datetime]:
    hoje = agora.astimezone(_BRASILIA).replace(hour=0, minute=0, second=0, microsecond=0)
    if periodo == "hoje":
        return hoje, hoje + timedelta(days=1)
    if periodo == "ontem":
        return hoje - timedelta(days=1), hoje
    if periodo == "total":
        return datetime(2024, 1, 1, tzinfo=_BRASILIA), hoje + timedelta(days=1)
    dias = int(periodo[:-1])
    return hoje - timedelta(days=dias - 1), hoje + timedelta(days=1)


def _segunda(dia: datetime) -> datetime:
    d = dia.astimezone(_BRASILIA).replace(hour=0, minute=0, second=0, microsecond=0)
    return d - timedelta(days=d.weekday())


def _var(atual: float | None, anterior: float | None) -> float | None:
    if atual is None or anterior is None or not anterior:
        return None
    return round((atual - anterior) / anterior * 100)


# ------------------------------------------------------------------ produto
def produto_sql(l: str = "l") -> str:
    """Nome do produto do lead (alias `l`): o do catálogo que o agente ativou; senão o código do produto do agente."""
    return f"""(select coalesce(bp.nome,
                                (select bs.nome from agentesia_biblioteca_produtos bs
                                  where bs.slug in (a_p.config->'catalogo'->>'slug', replace(a_p.produto, '_', '-')) limit 1),
                                nullif(initcap(replace(a_p.produto, '_', ' ')), ''), 'Sem produto')
                  from agentesia_agentes a_p
                  left join agentesia_biblioteca_produtos bp on bp.id::text = a_p.config->'catalogo'->>'id_produto_biblioteca'
                 where a_p.id = {l}.id_agente)"""


# Origem do lead (10/12, pedido do dono): "anuncio" = veio de anúncio com campanha/UTM gravada (agentesia_leads.origem,
# lida da sessão da Helena); "sem_anuncio" = sem origem gravada. A marca da migração dos fluxos antigos (chaves
# importado_de e importacao, ver SISTEMAS) não conta como anúncio.
_SEM_IMPORTACAO = "(coalesce({a}.origem, '{{}}'::jsonb) - 'importado_de' - 'importacao')"
ORIGENS = {"anuncio": _SEM_IMPORTACAO + " <> '{{}}'::jsonb",
           "sem_anuncio": _SEM_IMPORTACAO + " = '{{}}'::jsonb"}

# Sistema de onde o lead veio (filtro do placar, pedido do dono 10/12): os leads trazidos dos fluxos antigos levam
# origem.importado_de ('n8n' = fluxo por escritório, como o Gasparotto; 'weaver' = fluxos 99); "nativo" = chegou direto
# na IA nova. Ver docs/MIGRACAO_CLIENTES_ANTIGOS_OURO.md (6d) e scripts/migrar_n8n.py.
SISTEMAS = ("todos", "nativo", "n8n", "weaver")


def sistema_sql(alias: str, sistema: str | None) -> str:
    """Condição extra (" and ...") que prende ao sistema de onde o lead veio; vazio em "todos"."""
    if not sistema or sistema == "todos" or sistema not in SISTEMAS:
        return ""
    if sistema == "nativo":
        return f" and coalesce({alias}.origem->>'importado_de', '') = ''"
    return f" and {alias}.origem->>'importado_de' = '{sistema}'"


# Quem atendeu (11/12, pedido do dono): "ia_equipe" = a equipe falou na conversa depois que a IA começou (a boas-vindas
# automática do WhatsApp não conta) e o contrato não saiu da IA; "so_ia" = só a IA conduziu ou a IA gerou o contrato.
# Lead migrado de fluxo antigo (11/12): a equipe desligou a IA no n8n e atendeu direto no WhatsApp, sem deixar mensagem
# na memória; a importação marca origem.importacao.ia_mais_humano (e a etapa em que a equipe entrou, etapa_equipe).
_EQUIPE_ENTROU = ("(exists (select 1 from agentesia_mensagens mh_q where mh_q.id_lead = {a}.id and mh_q.autor = 'humano' "
                  "and coalesce(mh_q.texto, '') !~ '^\\s*Olá! 😊 É um prazer' and mh_q.enviada_em > "
                  "(select min(mi_q.enviada_em) from agentesia_mensagens mi_q where mi_q.id_lead = {a}.id and mi_q.autor = 'ia')) "
                  "or coalesce(({a}.origem->'importacao'->>'ia_mais_humano')::boolean, false))")
# 11/12 (dono): contrato que a IA gerou no sistema (agentesia_contratos) conta como da IA, mesmo que a equipe tenha
# falado na conversa: se o lead assinou o contrato da IA, o fechamento é dela.
_CONTRATO_DA_IA = "exists (select 1 from agentesia_contratos kq where kq.id_lead = {a}.id)"
ATENDIMENTOS = {"ia_equipe": f"({_EQUIPE_ENTROU} and not {_CONTRATO_DA_IA})",
                "so_ia": f"(not {_EQUIPE_ENTROU} or {_CONTRATO_DA_IA})"}


def _filtro_produto(produto: str | None, origem: str | None = None, sistema: str | None = None,
                    atendimento: str | None = None):
    """Devolve fp(alias) -> condição SQL extra (" and ...") que prende ao produto, à origem (anúncio), ao sistema e a
    quem atendeu (só a IA ou IA + equipe); vazio sem filtro."""
    if not produto and origem not in ORIGENS and not sistema_sql("l", sistema) and atendimento not in ATENDIMENTOS:
        return lambda _alias: ""
    literal = "'" + (produto or "").replace("'", "''") + "'"

    def fp(alias: str) -> str:
        sql = f" and {produto_sql(alias)} = {literal}" if produto else ""
        if origem in ORIGENS:
            sql += " and " + ORIGENS[origem].format(a=alias)
        if atendimento in ATENDIMENTOS:
            sql += " and " + ATENDIMENTOS[atendimento].format(a=alias)
        return sql + sistema_sql(alias, sistema)
    return fp


def _chamada_do_produto(fp) -> str:
    sem = fp("l_p")
    return (f" and exists (select 1 from agentesia_turnos t_p join agentesia_leads l_p on l_p.id = t_p.id_lead "
            f"where t_p.id = id_turno{sem})") if sem else ""


# ------------------------------------------------------------------ rota
@api.get("")
async def placar(pedido: Request, periodo: str = "7d", escritorio: str | None = None, produto: str | None = None,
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
    pool = _repo(pedido).pool
    atendimento = atendimento if atendimento in ATENDIMENTOS else None

    return await _guardado(id(pedido.app), pool, periodo, escritorio, produto, origem, sistema, atendimento, fresco)


async def _guardado(id_app: int, pool: Any, periodo: str, escritorio: str | None, produto: str | None,
                    origem: str | None, sistema: str, atendimento: str | None, fresco: bool = False) -> dict[str, Any]:
    async def calcular() -> dict[str, Any]:
        r = await calcular_placar(pool, periodo, escritorio, produto=produto, origem=origem, sistema=sistema,
                                  atendimento=atendimento)
        return {**r, "calculado_em": datetime.now(_BRASILIA).isoformat()}
    return await _CACHE.obter((id_app, periodo, escritorio, produto, origem, sistema, atendimento), calcular,
                              fresco=fresco)


async def aquecer(id_app: int, pool: Any) -> None:
    """12/12 (dono: Placar lento): o cache vive na memória e zera a cada versão nova no ar. O painel calcula a visão
    de abertura (7 dias, sem filtro) logo ao subir, e o laço do CacheQuente a mantém renovada: abre na hora."""
    await _analise_defeitos(pool)
    # o 7 dias (abertura) primeiro; depois os outros períodos sem filtro, para trocar de período abrir na hora
    for periodo in ("7d", "hoje", "ontem", "3d", "30d", "total"):
        await _guardado(id_app, pool, periodo, None, None, None, "todos", None)


@api.get("/contratos")
async def contratos_do_placar(pedido: Request, periodo: str = "7d", escritorio: str | None = None,
                              produto: str | None = None, origem: str | None = None, sistema: str = "todos",
                              atendimento: str | None = None, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """11/12 (dono): a lista por trás do cartão "Contratos assinados" do topo, com os mesmos filtros e a mesma regra
    (_lead_sql): cada lead, quando assinou, por que conta e, se a equipe entrou, em que etapa o humano assumiu."""
    if periodo not in PERIODOS or sistema not in SISTEMAS:
        raise HTTPException(400, "Filtro inválido.")
    if escritorio and not UUID.fullmatch(escritorio):
        raise HTTPException(400, "Escritório inválido.")
    produto = (produto or "").strip()[:200] or None
    fp = _filtro_produto(produto, origem if origem in ORIGENS else None, sistema,
                         atendimento if atendimento in ATENDIMENTOS else None)
    return {"contratos": await listar_contratos(_repo(pedido).pool, periodo, escritorio, fp)}


async def listar_contratos(pool: Any, periodo: str, escritorio: str | None, fp: Any,
                           agora: datetime | None = None) -> list[dict[str, Any]]:
    from app.gestao.rotas_equipe_ia import _BOAS_VINDAS, NOMES_ETAPA
    from app.gestao.rotas_relatorios import _fase
    inicio, fim = _limites(periodo, agora or datetime.now(_BRASILIA))
    args: list[Any] = [inicio, fim]
    # 14/12 (dono): o contrato conta no dia da assinatura, de qualquer lead (o mesmo do cartão: _pela_assinatura).
    onde = "l.criado_em < $2"
    if escritorio:
        args.append(escritorio)
        onde += " and l.id_escritorio = $3::uuid"
    extra = (f", l.id_escritorio as esc, {produto_sql('l')} as produto, "
             "(select ct2.nome from agentesia_contatos ct2 where ct2.id = l.id_contato) as nome, "
             "(select e2.nome from agentesia_escritorios e2 where e2.id = l.id_escritorio) as escritorio_nome, "
             "(select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano' "
             f"and coalesce(m.texto, '') !~ '{_BOAS_VINDAS}' and m.enviada_em > (select min(mi.enviada_em) "
             "from agentesia_mensagens mi where mi.id_lead = l.id and mi.autor = 'ia')) as equipe_em")
    fase_entrada = _fase("(select h.etapa_para from agentesia_lead_etapas h where h.id_lead = n.id "
                         "and h.criado_em <= n.equipe_em order by h.criado_em desc limit 1)")
    sql = _lead_sql(onde, extra) + f""" select n.id::text as id, n.nome, n.escritorio_nome, n.produto, n.assinado_em,
           n.equipe_em, case when n.equipe_em is not null then coalesce({fase_entrada}, 'sdr')
                             when coalesce((n.origem->'importacao'->>'ia_mais_humano')::boolean, false)
                             then coalesce({_fase("n.origem->'importacao'->>'etapa_equipe'")}, 'sdr') end as fase_entrada,
           (n.k_assinado is not null) as pelo_contrato, coalesce(n.conferido, false) as pelo_conferido,
           (n.h_equipe_contrato is not null) as pelo_card_equipe, (n.conversa_assinou is not null) as pela_conversa
      from n where n.assinado and n.assinado_em >= $1 and n.assinado_em < $2""" + fp("n") + """
     order by n.assinado_em desc nulls last limit 500"""
    linhas = await pool.fetch(sql, *args)
    saida = []
    for r in linhas:
        motivo = ("contrato_ia" if r["pelo_contrato"] else "conferido" if r["pelo_conferido"]
                  else "card_equipe" if r["pelo_card_equipe"] else "conversa" if r["pela_conversa"] else "card")
        saida.append({"id": r["id"], "nome": r["nome"], "escritorio": r["escritorio_nome"], "produto": r["produto"],
                      "assinado_em": r["assinado_em"].isoformat() if r["assinado_em"] else None, "motivo": motivo,
                      "equipe_em": r["equipe_em"].isoformat() if r["equipe_em"] else None,
                      "etapa_na_entrada": NOMES_ETAPA.get(r["fase_entrada"], r["fase_entrada"]) if r["fase_entrada"] else None})
    return saida


# 12/12 (dono: "deixa os outros filtros do Placar rápidos"): ler 8-13 semanas de mensagens e passar o detector levava
# ~4 s em QUALQUER período ou filtro. A análise é feita uma vez (90 dias, todos os escritórios, sem os leads de teste),
# guardada e renovada a cada 10 min pelo CacheQuente; cada período/filtro só recorta por lead, escritório e horário.
_CACHE_ANALISE = CacheQuente(600.0)


async def _analise_defeitos(pool: Any, fresco: bool = False) -> dict[str, dict[str, Any]]:
    async def calcular() -> dict[str, dict[str, Any]]:
        return await analisar_defeitos(pool, datetime.now(_BRASILIA) - timedelta(days=MAX_DIAS_DEFEITOS))
    return await _CACHE_ANALISE.obter(id(pool), calcular, fresco=fresco)


async def analisar_defeitos(pool: Any, desde: datetime) -> dict[str, dict[str, Any]]:
    """lead -> {esc, produto, ia_em (horários das mensagens da IA), ocorrencias [(codigo, em, trecho)], erros [em]}."""
    msgs, erros = await asyncio.gather(
        pool.fetch(f"""with ld as materialized (
                          select l.id, {produto_sql('l')} as produto from agentesia_leads l
                           where l.id in (select distinct m0.id_lead from agentesia_mensagens m0 where m0.enviada_em >= $1)
                             and not {lead_de_teste('l')})
                        select m.id_lead::text as lead, m.id_escritorio::text as esc, m.autor, ld.produto,
                               case when m.autor in ('ia', 'lead') then left(coalesce(m.texto, ''), 400) end as texto,  -- o do lead: só para saber se respondeu (09/12)
                               m.situacao_envio, m.enviada_em
                          from agentesia_mensagens m
                          join ld on ld.id = m.id_lead
                         where m.enviada_em >= $1 and m.autor in ('lead', 'ia', 'humano')
                           -- 11/12 (migração do Gasparotto): a conversa trazida do fluxo antigo (id_externo
                           -- "n8n:..." ou "weaver:...") é do robô antigo, não desta IA: não entra nos defeitos
                           and coalesce(m.id_externo, '') !~ '^(n8n|weaver):'
                         order by m.id_lead, m.enviada_em""", desde),
        pool.fetch("""select t.id_lead::text as lead, t.iniciado_em as em from agentesia_turnos t
                       where t.iniciado_em >= $1 and t.situacao = 'erro' and t.modo = 'producao'
                         -- 09/12: o deploy reiniciou o servidor no meio da resposta e o sistema retomou o
                         -- envio sozinho (o lead recebeu a resposta): não é erro da IA.
                         and coalesce(t.motivo, '') <> 'turno_interrompido'
                         -- erro passageiro do banco: a IA refaz o turno sozinha (09/12)
                         and coalesce(t.motivo, '') not like 'banco_passageiro:%'
                         -- provedor de IA sem crédito, fora do ar ou no limite (10/12, OpenAI sem crédito
                         -- 09:03-09:57): não é erro da IA; os leads são retomados quando o provedor volta
                         and coalesce(t.motivo, '') !~ '(limite_de_uso|sem_credito|chave_recusada|provedor_fora_do_ar|sem_conexao)'
                         and t.id_lead is not null""", desde))
    por_lead: dict[str, list[Any]] = {}
    for m in msgs:
        por_lead.setdefault(m["lead"], []).append(m)
    erros_do_lead: dict[str, list[Any]] = {}
    for e in erros:
        erros_do_lead.setdefault(e["lead"], []).append(e["em"])
    analise: dict[str, dict[str, Any]] = {}
    for lead, lista in por_lead.items():
        lista_d = [dict(m) for m in lista]
        analise[lead] = {"esc": lista[0]["esc"], "produto": lista[-1]["produto"] or "Sem produto",
                         "ia_em": [m["enviada_em"] for m in lista if m["autor"] == "ia"],
                         "ocorrencias": ocorrencias_de_defeitos(lista_d), "erros": erros_do_lead.get(lead, [])}
    return analise


# 12/12: a série das 8 semanas, o antes x depois e os agentes por produto não dependem do período: guardados por
# escritório + filtros (10 min, renovados sozinhos), para trocar de período não recalcular o que não muda.
_CACHE_FIXOS = CacheQuente(600.0)


async def _fixos(pool: Any, escritorio: str | None, sem_inicio: datetime, fp: Any, filtros: tuple, agora: datetime,
                 ) -> tuple[Any, Any, Any]:
    async def calcular() -> tuple[Any, Any, Any]:
        return await asyncio.gather(_semanas_dados(pool, escritorio, sem_inicio, fp),
                                    _antes_depois(pool, escritorio, agora, {}), _agentes_por_produto(pool, escritorio))
    return tuple(await _CACHE_FIXOS.obter((id(pool), escritorio, sem_inicio, filtros), calcular))


async def _leads_do_filtro(pool: Any, ids: list[str], fp: Any) -> set[str]:
    """Os leads da análise que passam no filtro de produto, origem, sistema e atendimento (fp)."""
    if not ids:
        return set()
    linhas = await pool.fetch(f"select l.id::text as id from agentesia_leads l where l.id = any($1::uuid[]){fp('l')}", ids)
    return {r["id"] for r in linhas}


async def calcular_placar(pool: Any, periodo: str, escritorio: str | None,
                          agora: datetime | None = None, produto: str | None = None,
                          origem: str | None = None, sistema: str | None = None,
                          atendimento: str | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(_BRASILIA)
    fp = _filtro_produto(produto, origem, sistema, atendimento)
    inicio, fim = _limites(periodo, agora)
    dur = fim - inicio
    ant_inicio, ant_fim = (inicio - dur, inicio) if periodo != "total" else (inicio, inicio)
    sem_inicio = _segunda(agora) - timedelta(weeks=SEMANAS - 1)

    # ---- funil e totais (safra do período e do anterior), mesma regra do Dashboard
    async def totais(de: datetime, ate: datetime) -> dict[str, Any]:
        args: list[Any] = [de, ate]
        onde = "l.criado_em >= $1 and l.criado_em < $2"          # _lead_sql já tira os leads que não contam
        if escritorio:
            args.append(escritorio)
            onde += " and l.id_escritorio = $3::uuid"
        onde += fp("l")
        sql = _lead_sql(onde, f", l.id_escritorio as esc, {produto_sql('l')} as produto") + " select " + ",\n".join([
            _um(_TOTAIS) + " as totais",
            _lista("""select esc::text as id, count(*)::int as leads, count(*) filter (where assinado)::int as assinados,
                             count(*) filter (where desq)::int as desq from n group by 1""") + " as por_esc",
            _lista("""select count(*) filter (where k_gerado)::int as gerados from n""") + " as gerados",
            _lista("""select produto as nome, count(*)::int as leads, count(*) filter (where assinado)::int as assinados,
                             count(*) filter (where desq)::int as desq, count(distinct esc)::int as escritorios
                        from n group by 1""") + " as por_produto",
            _lista("""select esc::text as id, produto as nome, count(*)::int as leads,
                             count(*) filter (where assinado)::int as assinados from n group by 1, 2""") + " as por_esc_prod",
        ])
        # 14/12 (dono): "o contrato assinado no dia conta no dia", pelo dia da assinatura, não pelo dia em que o lead
        # entrou. Os leads continuam pela entrada; os assinados vêm de qualquer lead que assinou no período (mesma
        # regra _lead_sql). O filtro (produto, origem, sistema, atendimento) vai por fora, sobre n (ver _semanas_dados).
        f_esc = " and l.id_escritorio = $3::uuid" if escritorio else ""
        sql_assin = _lead_sql("l.criado_em < $2" + f_esc, f", l.id_escritorio as esc, {produto_sql('l')} as produto") + \
            """ select esc::text as id, produto as nome, count(*)::int as n from n
                 where assinado and assinado_em >= $1 and assinado_em < $2""" + fp("n") + " group by 1, 2"
        linha, assin = await asyncio.gather(pool.fetchrow(sql, *args), pool.fetch(sql_assin, *args))
        linha = dict(linha)
        t = _j(linha["totais"], {})
        return _pela_assinatura({"t": t, "por_esc": _j(linha["por_esc"], []), "por_produto": _j(linha["por_produto"], []),
                                 "por_esc_prod": _j(linha["por_esc_prod"], []),
                                 "gerados": (_j(linha["gerados"], [{}]) or [{}])[0].get("gerados", 0)},
                                [dict(r) for r in assin])


    # ---- custo da IA
    async def custo(de: datetime, ate: datetime) -> dict[str, float]:
        args: list[Any] = [de, ate]
        filtro = ""
        if escritorio:
            args.append(escritorio)
            filtro = " and id_escritorio = $3::uuid"
        linhas = await pool.fetch(f"""select id_escritorio::text as id, coalesce(sum(custo_usd), 0)::float8 as usd,
                                             coalesce(sum(tokens_entrada + tokens_saida), 0)::bigint as tokens
                                        from agentesia_chamadas_ia where criado_em >= $1 and criado_em < $2{filtro}
                                         and {chamada_que_conta()}{_chamada_do_produto(fp)}
                                       group by 1""", *args)
        return {r["id"]: float(r["usd"]) for r in linhas} | {"_tokens": float(sum(r["tokens"] for r in linhas))}


    # ---- conversas e defeitos: a análise das mensagens (90 dias, todos os escritórios) é a mesma para qualquer período
    # e filtro; vem do cache compartilhado (_analise_defeitos) e aqui só se recorta (12/12, Placar lento nos filtros).
    tem_antes = periodo != "total"
    args = [agora - timedelta(days=MAX_DIAS_DEFEITOS)]
    filtro = ""
    if escritorio:
        args.append(escritorio)
        filtro = " and m.id_escritorio = $2::uuid"
    q_travas = pool.fetch(f"""select e.tipo, e.id_escritorio::text as esc, e.criado_em as em from agentesia_eventos e
                                   where e.criado_em >= $1 and e.tipo = any($%d::text[]){filtro.replace('m.', 'e.')}
                                   {"and exists (select 1 from agentesia_leads l_e where l_e.id = e.id_lead" + fp('l_e') + ")" if fp('l_e') else ""}"""
                              % (len(args) + 1), *args, sorted(TRAVAS))

    async def nada(valor: Any = None) -> Any:
        return valor

    q_esc = pool.fetch("""select e.id::text as id, e.nome,
                                 exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id) as tem_agente
                            from agentesia_escritorios e order by lower(e.nome)""")
    (atual, antes, custo_atual, custo_antes, cotacao, analise, travas, resolvidos, todos_esc,
     (sem_dados, ad_linhas, ag_linhas)) = await asyncio.gather(
        totais(inicio, fim), totais(ant_inicio, ant_fim) if tem_antes else nada(),
        custo(inicio, fim), custo(ant_inicio, ant_fim) if tem_antes else nada({}), _cotacao(pool),
        _analise_defeitos(pool), q_travas, defeitos_resolvidos(pool), q_esc,
        _fixos(pool, escritorio, sem_inicio, fp, (produto, origem, sistema, atendimento), agora))
    nomes = {r["id"]: r["nome"] for r in todos_esc}

    # agrupa por lead (uma passada do detector por conversa) e separa por janela pelo horário:
    # janela = semana (para a série) e período atual/anterior
    def janela_de(em: datetime) -> list[str]:
        nomes = []
        if inicio <= em < fim:
            nomes.append("atual")
        if antes and ant_inicio <= em < ant_fim:
            nomes.append("antes")
        if em >= sem_inicio:
            nomes.append("s" + _segunda(em).date().isoformat())
        return nomes

    permitidos = await _leads_do_filtro(pool, list(analise), fp) if fp("l") else None
    esc_do_lead: dict[str, str] = {}
    produto_do_lead: dict[str, str] = {}
    # (lead, janela) -> {codigo: (trecho, horário da mensagem)}; o horário abre a conversa naquela mensagem (11/12)
    por_janela: dict[tuple[str, str], dict[str, tuple[str, Any]]] = {}
    for lead, d in analise.items():
        if (escritorio and d["esc"] != escritorio) or (permitidos is not None and lead not in permitidos):
            continue
        esc_do_lead[lead] = d["esc"]
        produto_do_lead[lead] = d["produto"]
        janelas = {j for em in d["ia_em"] for j in janela_de(em)}
        if not janelas:
            continue
        for j in janelas:
            por_janela[(lead, j)] = {}
        for codigo, em, trecho in d["ocorrencias"]:
            for j in janela_de(em):
                if j in janelas:
                    por_janela[(lead, j)].setdefault(codigo, (trecho, em))
        for em in d["erros"]:
            for j in janela_de(em):
                if j in janelas:
                    por_janela[(lead, j)].setdefault("erro_no_turno", ("", em))

    # janela -> {conversas, com_defeito (todos, para o % sem defeito), com_defeito_aberto, por_tipo (em aberto),
    #            resolvidos (por tipo), exemplos (em aberto), por_esc}
    resumo: dict[str, dict[str, Any]] = {}
    for (lead, j), achados in por_janela.items():
        r = resumo.setdefault(j, {"conversas": 0, "com_defeito": 0, "com_defeito_aberto": 0, "por_tipo": {},
                                  "resolvidos": {}, "exemplos": {}, "por_esc": {}, "por_produto": {}})
        r["conversas"] += 1
        pe = r["por_esc"].setdefault(esc_do_lead[lead], [0, 0])
        pe[0] += 1
        pp = r["por_produto"].setdefault(produto_do_lead.get(lead, "Sem produto"), [0, 0])
        pp[0] += 1
        if achados:
            r["com_defeito"] += 1
            pe[1] += 1
            pp[1] += 1
        abertos = {c: t for c, t in achados.items() if (lead, c) not in resolvidos}
        if abertos:
            r["com_defeito_aberto"] += 1
        for codigo in achados:
            if codigo not in abertos:
                r["resolvidos"][codigo] = r["resolvidos"].get(codigo, 0) + 1
        for codigo, (trecho, em) in abertos.items():
            r["por_tipo"][codigo] = r["por_tipo"].get(codigo, 0) + 1
            ex = r["exemplos"].setdefault(codigo, [])
            if len(ex) < MAX_EXEMPLOS:
                ex.append({"id_lead": lead, "id_escritorio": esc_do_lead[lead], "trecho": trecho or "(sem texto)",
                           "enviada_em": em.isoformat() if hasattr(em, "isoformat") else None})

    def sem_defeito(j: str) -> float | None:
        r = resumo.get(j)
        return _pct(r["conversas"] - r["com_defeito"], r["conversas"]) if r and r["conversas"] else None


    # ---- KPIs
    def kpis(tot: dict[str, Any], gerados: int, cus: dict[str, float], janela: str) -> dict[str, Any]:
        leads = int(tot.get("leads") or 0)
        assinados = int(tot.get("assinados") or 0)
        desq = int(tot.get("desqualificados") or 0)
        usd = round(sum(v for k, v in cus.items() if not k.startswith("_")), 4)
        base_ef = leads - int(tot.get("ainda_sdr") or 0) - desq
        r = resumo.get(janela) or {}
        return {
            "leads": leads, "assinados": assinados, "confeccionados": int(gerados or 0), "desqualificados": desq,
            "conversao": _pct(assinados, leads), "eficiencia": _pct(assinados, base_ef) if base_ef > 0 else None,
            "qualificados": int(tot.get("qualificados") or 0), "qualificado_pct": _pct(int(tot.get("qualificados") or 0), leads),
            "conversas": int(r.get("conversas") or 0), "com_defeito": int(r.get("com_defeito") or 0),
            "com_defeito_aberto": int(r.get("com_defeito_aberto") or 0),
            "sem_defeito_pct": sem_defeito(janela),
            "custo_usd": usd, "custo_brl": round(usd * cotacao, 2), "tokens": int(cus.get("_tokens") or 0),
            "custo_por_lead_brl": round(usd * cotacao / leads, 2) if leads else None,
            "custo_por_contrato_brl": round(usd * cotacao / assinados, 2) if assinados else None,
        }

    k_atual = kpis(atual["t"], atual["gerados"], custo_atual, "atual")
    k_antes = kpis(antes["t"], antes["gerados"], custo_antes, "antes") if antes else None
    variacoes = ({c: _var(k_atual[c], k_antes[c]) for c in ("leads", "assinados", "conversao", "sem_defeito_pct",
                                                            "custo_por_lead_brl", "conversas")} if k_antes else {})

    # ---- defeitos do período
    r_atual = resumo.get("atual") or {"por_tipo": {}, "exemplos": {}}
    r_antes = resumo.get("antes") or {"por_tipo": {}}
    defeitos = sorted(({"codigo": c, "nome": n, "explicacao": e, "conversas": r_atual["por_tipo"].get(c, 0),
                        "resolvidos": (r_atual.get("resolvidos") or {}).get(c, 0),
                        # Com os resolvidos (o que aconteceu de fato): para comparar com o período anterior.
                        "todas": r_atual["por_tipo"].get(c, 0) + (r_atual.get("resolvidos") or {}).get(c, 0),
                        "antes": (r_antes["por_tipo"].get(c, 0) + (r_antes.get("resolvidos") or {}).get(c, 0))
                        if antes else None,
                        "exemplos": [{**x, "escritorio": nomes.get(x["id_escritorio"], "")}
                                     for x in r_atual["exemplos"].get(c, [])]}
                       for c, (n, e) in DEFEITOS.items()), key=lambda d: -d["conversas"])

    # ---- travas do motor no período
    contagem: dict[str, int] = {}
    for t in travas:
        if inicio <= t["em"] < fim:
            contagem[t["tipo"]] = contagem.get(t["tipo"], 0) + 1
    travas_lista = sorted(({"tipo": k, "nome": TITULOS_EXTRA.get(k) or _titulo_trava(k), "vezes": v}
                           for k, v in contagem.items()), key=lambda x: -x["vezes"])

    # ---- semanas
    semanas = _semanas(sem_dados, sem_inicio, resumo, cotacao)

    # ---- por escritório
    custo_esc = {k: v for k, v in custo_atual.items() if not k.startswith("_")}
    por_esc_conv = (resumo.get("atual") or {}).get("por_esc", {})
    linhas_esc: dict[str, dict[str, Any]] = {}
    for r in atual["por_esc"]:
        linhas_esc[r["id"]] = {"leads": r["leads"], "assinados": r["assinados"], "desqualificados": r["desq"]}
    for k in set(custo_esc) | set(por_esc_conv):
        linhas_esc.setdefault(k, {"leads": 0, "assinados": 0, "desqualificados": 0})
    escritorios = []
    for k, v in linhas_esc.items():
        conv, comdef = por_esc_conv.get(k, [0, 0])
        usd = custo_esc.get(k, 0.0)
        escritorios.append({"id": k, "nome": nomes.get(k, "?"), **v, "conversao": _pct(v["assinados"], v["leads"]),
                            "conversas": conv, "sem_defeito_pct": _pct(conv - comdef, conv) if conv else None,
                            "custo_brl": round(usd * cotacao, 2),
                            "custo_por_lead_brl": round(usd * cotacao / v["leads"], 2) if v["leads"] else None})
    escritorios.sort(key=lambda e: (-e["assinados"], -e["leads"], -e["conversas"]))

    antes_depois = [{**a, "nome": nomes.get(a["id"], "?")} for a in ad_linhas]

    # ---- por produto: agentes ligados (em produção), escritórios, leads, contratos e qualidade
    produtos = _montar_produtos(ag_linhas, atual, (resumo.get("atual") or {}).get("por_produto", {}), nomes)
    produtos.sort(key=lambda x: (-x["assinados"], -x["leads"], -x["agentes_no_ar"], x["nome"]))
    opcoes_produtos = sorted({p["nome"] for p in produtos} | ({produto} if produto else set()))

    return {
        "opcoes_escritorios": [{"id": r["id"], "nome": r["nome"], "tem_agente": r["tem_agente"]} for r in todos_esc],
        "produtos": produtos, "opcoes_produtos": opcoes_produtos, "produto": produto,
        "sistema": sistema or "todos", "opcoes_sistema": list(SISTEMAS),
        "periodo": {"codigo": periodo, "rotulo": PERIODOS[periodo], "de": inicio.isoformat(), "ate": fim.isoformat()},
        "cotacao": cotacao,
        "kpis": k_atual, "anterior": k_antes, "variacoes": variacoes,
        "funil": _funil(atual["t_funil"], int(atual["t"].get("leads") or 0)),
        "defeitos": defeitos, "travas": travas_lista, "travas_total": sum(contagem.values()),
        "semanas": semanas, "escritorios": escritorios, "antes_depois": antes_depois,
        "vitorias": vitorias(k_atual, k_antes, semanas, defeitos),
        "aviso_defeitos": (f"Defeitos lidos das mensagens dos últimos {MAX_DIAS_DEFEITOS} dias."
                           if periodo == "total" else None),
    }


def _titulo_trava(tipo: str) -> str:
    return tipo.replace("_", " ").capitalize()


def _j(valor: Any, vazio: Any) -> Any:
    if valor is None:
        return vazio
    return json.loads(valor) if isinstance(valor, str) else valor


async def _cotacao(pool: Any) -> float:
    try:
        v = await pool.fetchval("select cotacao_usd_brl::float8 from agentesia_cobranca_vigente()")
        return float(v or COTACAO_PADRAO)
    except Exception:
        return COTACAO_PADRAO


async def _agentes_por_produto(pool: Any, escritorio: str | None) -> list[Any]:
    """Um registro por agente ligado: produto, escritório, nome do agente, modo e o visual do catálogo (ícone e cor)."""
    args: list[Any] = []
    f_ag = ""
    if escritorio:
        args.append(escritorio)
        f_ag = " and a.id_escritorio = $1::uuid"
    return await pool.fetch(f"""
        select {produto_sql('a')} as nome, a.id_escritorio::text as esc, a.nome as agente, a.modo,
               (select json_build_object('icone', b.icone, 'gradiente', b.capa_gradiente, 'categoria', b.categoria)
                  from agentesia_biblioteca_produtos b
                 where b.id::text = a.config->'catalogo'->>'id_produto_biblioteca'
                    or b.slug in (a.config->'catalogo'->>'slug', replace(a.produto, '_', '-'))
                 order by (b.id::text = coalesce(a.config->'catalogo'->>'id_produto_biblioteca', '')) desc limit 1) as visual
          from agentesia_agentes a where a.situacao = 'ativo'{f_ag}
         order by a.nome""".replace("a_p.id = a.id_agente", "a_p.id = a.id"), *args)


SEM_PRODUTO = "Sem produto"


def _montar_produtos(ag_linhas: list[Any], atual: dict[str, Any], por_prod_conv: dict[str, list[int]],
                     nomes: dict[str, str]) -> list[dict[str, Any]]:
    """Cartões por produto, cada um com a lista dos escritórios que têm o produto (agentes ligados, leads e contratos).
    Agente sem produto reconhecido (nome vazio) entra como "Sem produto": o vazio quebrava a ordenação da tela (14/12)."""
    def _n(nome: Any) -> str:
        return str(nome) if nome else SEM_PRODUTO

    por_prod_conv = {_n(k): v for k, v in por_prod_conv.items()}
    agentes: dict[str, list[dict[str, Any]]] = {}
    visual: dict[str, Any] = {}
    for r in ag_linhas:
        agentes.setdefault(_n(r["nome"]), []).append(dict(r))
        if r["visual"] and _n(r["nome"]) not in visual:
            visual[_n(r["nome"])] = _j(r["visual"], None)
    linhas_prod = {_n(r["nome"]): r for r in atual["por_produto"]}
    esc_prod: dict[str, dict[str, dict[str, int]]] = {}
    for r in atual.get("por_esc_prod", []):
        esc_prod.setdefault(_n(r["nome"]), {})[r["id"]] = r
    produtos = []
    for nome_p in set(linhas_prod) | set(por_prod_conv) | set(agentes):
        lp = linhas_prod.get(nome_p) or {}
        ags = agentes.get(nome_p, [])
        conv, comdef = por_prod_conv.get(nome_p, [0, 0])
        leads_p, assin_p = int(lp.get("leads") or 0), int(lp.get("assinados") or 0)
        lista: dict[str, dict[str, Any]] = {}
        for a in ags:
            item = lista.setdefault(a["esc"], {"id": a["esc"], "nome": nomes.get(a["esc"], "?"), "agentes": [], "leads": 0, "assinados": 0})
            item["agentes"].append({"nome": a["agente"] or "Agente", "no_ar": a["modo"] == "producao"})
        for id_esc, r in esc_prod.get(nome_p, {}).items():
            item = lista.setdefault(id_esc, {"id": id_esc, "nome": nomes.get(id_esc, "?"), "agentes": [], "leads": 0, "assinados": 0})
            item["leads"], item["assinados"] = int(r["leads"]), int(r["assinados"])
        escs = sorted(lista.values(), key=lambda e: (-e["assinados"], -e["leads"], -sum(a["no_ar"] for a in e["agentes"]), e["nome"].lower()))
        produtos.append({"nome": nome_p, "visual": visual.get(nome_p),
                         "agentes_no_ar": sum(1 for a in ags if a["modo"] == "producao"),
                         "agentes_em_teste": sum(1 for a in ags if a["modo"] != "producao"),
                         "escritorios": len({a["esc"] for a in ags}), "lista_escritorios": escs,
                         "leads": leads_p, "assinados": assin_p,
                         "desqualificados": int(lp.get("desq") or 0), "conversao": _pct(assin_p, leads_p),
                         "conversas": conv, "sem_defeito_pct": _pct(conv - comdef, conv) if conv else None})
    return produtos


def _pela_assinatura(tot: dict[str, Any], assin: list[dict[str, Any]]) -> dict[str, Any]:
    """Troca os assinados da safra (leads que entraram no período e já assinaram) pelos assinados no período (dia da
    assinatura, qualquer lead): total, por escritório, por produto e por escritório + produto. O funil segue a safra
    (t_funil: onde os leads do período chegaram)."""
    por_esc: dict[str, int] = {}
    por_prod: dict[str, int] = {}
    por_ep: dict[tuple[str, str], int] = {}
    for r in assin:
        por_esc[r["id"]] = por_esc.get(r["id"], 0) + r["n"]
        por_prod[r["nome"]] = por_prod.get(r["nome"], 0) + r["n"]
        por_ep[(r["id"], r["nome"])] = por_ep.get((r["id"], r["nome"]), 0) + r["n"]
    t = dict(tot["t"])
    t_funil = dict(t)
    t["assinados_safra"] = int(t.get("assinados") or 0)
    t["assinados"] = sum(por_esc.values())

    def trocar(linhas: list[dict[str, Any]], valores: dict[Any, int], chave: Any, novo: Any) -> list[dict[str, Any]]:
        saida, vistos = [], set()
        for r in linhas:
            k = chave(r)
            vistos.add(k)
            saida.append({**r, "assinados": valores.get(k, 0)})
        saida += [novo(k, v) for k, v in valores.items() if k not in vistos]
        return saida

    return {**tot, "t": t, "t_funil": t_funil,
            "por_esc": trocar(tot["por_esc"], por_esc, lambda r: r["id"],
                              lambda k, v: {"id": k, "leads": 0, "assinados": v, "desq": 0}),
            "por_produto": trocar(tot["por_produto"], por_prod, lambda r: r["nome"],
                                  lambda k, v: {"nome": k, "leads": 0, "assinados": v, "desq": 0, "escritorios": 0}),
            "por_esc_prod": trocar(tot["por_esc_prod"], por_ep, lambda r: (r["id"], r["nome"]),
                                   lambda k, v: {"id": k[0], "nome": k[1], "leads": 0, "assinados": v})}


async def _semanas_dados(pool: Any, escritorio: str | None, sem_inicio: datetime, fp=lambda _a: "") -> tuple[Any, Any, Any]:
    args: list[Any] = [sem_inicio]
    f_l = f_c = ""
    if escritorio:
        args.append(escritorio)
        f_l, f_c = " and l.id_escritorio = $2::uuid", " and id_escritorio = $2::uuid"
    onde = "l.criado_em >= $1" + f_l + fp("l")
    sql = _lead_sql(onde) + f""" select to_char(date_trunc('week', criado_em at time zone 'America/Sao_Paulo'), 'YYYY-MM-DD') as s,
                                 count(*)::int as leads, count(*) filter (where assinado)::int as assinados_safra
                                 from n group by 1"""
    # 12/12 (dono): o assinado da semana é a mesma conta do KPI (_lead_sql: ZapSign, card, histórico, n8n, conversa,
    # conferido), pela data da assinatura; antes só o contrato da ZapSign (o n8n e o card da equipe não apareciam).
    # 12/12 (filtro "IA N8N" dava erro 500 depois de 15 s): com o filtro do sistema dentro do CTE o banco errava o plano
    # (18 s); sem filtro, a mesma conta sobre todos os leads leva ~2 s. O filtro (produto, origem, sistema, atendimento)
    # vai para fora, sobre n (que tem id, id_agente e origem). Mesmo resultado.
    q_assin = _lead_sql("true" + f_l) + """ select to_char(date_trunc('week', assinado_em at time zone
                   'America/Sao_Paulo'), 'YYYY-MM-DD') as s, count(*)::int as n
              from n where assinado and assinado_em >= $1""" + fp("n") + """ group by 1"""
    q_custo = f"""select to_char(date_trunc('week', criado_em at time zone 'America/Sao_Paulo'), 'YYYY-MM-DD') as s,
                   sum(custo_usd)::float8 as usd from agentesia_chamadas_ia where criado_em >= $1{f_c}
                   and {chamada_que_conta()}{_chamada_do_produto(fp)} group by 1"""
    l_leads, l_assin, l_custo = await asyncio.gather(pool.fetch(sql, *args), pool.fetch(q_assin, *args),
                                                     pool.fetch(q_custo, *args))
    return ({r["s"]: r for r in l_leads}, {r["s"]: r["n"] for r in l_assin}, {r["s"]: float(r["usd"]) for r in l_custo})


def _semanas(dados: tuple[Any, Any, Any], sem_inicio: datetime, resumo: dict[str, dict[str, Any]],
             cotacao: float) -> list[dict[str, Any]]:
    leads, assin, custo = dados
    saida = []
    for i in range(SEMANAS):
        seg = sem_inicio + timedelta(weeks=i)
        chave = seg.date().isoformat()
        r = resumo.get("s" + chave) or {}
        n_leads = int((leads.get(chave) or {}).get("leads") or 0)
        usd = custo.get(chave, 0.0)
        conversas = int(r.get("conversas") or 0)
        saida.append({
            "semana": chave, "rotulo": f"{seg.day:02d}/{seg.month:02d}", "atual": i == SEMANAS - 1,
            "leads": n_leads, "assinados": int(assin.get(chave) or 0), "conversas": conversas,
            "com_defeito": int(r.get("com_defeito") or 0),
            "sem_defeito_pct": _pct(conversas - int(r.get("com_defeito") or 0), conversas) if conversas else None,
            "custo_brl": round(usd * cotacao, 2),
            "custo_por_lead_brl": round(usd * cotacao / n_leads, 2) if n_leads else None,
        })
    return saida


async def _antes_depois(pool: Any, escritorio: str | None, agora: datetime,
                        nomes: dict[str, str]) -> list[dict[str, Any]]:
    """Por escritório: CRM nos 30 dias antes da IA em código assumir (n8n) contra os últimos 30 dias com a IA nova."""
    args: list[Any] = []
    filtro = ""
    if escritorio:
        args.append(escritorio)
        filtro = " where v.id_escritorio = $1::uuid"
    linhas = await pool.fetch(f"""
        with v as (select t.id_escritorio, min(t.iniciado_em) as virada from agentesia_turnos t
                    where t.modo = 'producao' group by 1)
        select v.id_escritorio::text as id, v.virada,
               (select count(*) from agentesia_crm_espelho c where c.id_escritorio = v.id_escritorio and not c.arquivado
                  and coalesce(c.criado_em_helena, c.atualizado_em_helena) >= v.virada - interval '30 days'
                  and coalesce(c.criado_em_helena, c.atualizado_em_helena) < v.virada)::int as antes_leads,
               (select count(*) from agentesia_crm_espelho c where c.id_escritorio = v.id_escritorio and not c.arquivado
                  and c.fase = 'assinado'
                  and coalesce(c.criado_em_helena, c.atualizado_em_helena) >= v.virada - interval '30 days'
                  and coalesce(c.criado_em_helena, c.atualizado_em_helena) < v.virada)::int as antes_assinados,
               (select count(*) from agentesia_leads l
                 where l.id_escritorio = v.id_escritorio and not {lead_de_teste('l')} and l.criado_em >= greatest(v.virada, now() - interval '30 days'))::int
                 as depois_leads,
               0 as depois_assinados
          from v{filtro}""", *args)
    # 12/12 (dono): o "depois" conta o assinado pela mesma regra do KPI (_lead_sql), não só o contrato da ZapSign.
    assinados = await pool.fetch(_lead_sql("l.criado_em >= now() - interval '30 days'" + (
        " and l.id_escritorio = $1::uuid" if escritorio else ""), ", l.id_escritorio") +
        " select id_escritorio::text as id, criado_em from n where assinado", *args)
    linhas = [{**dict(r), "depois_assinados": sum(1 for x in assinados if x["id"] == r["id"]
                                                  and x["criado_em"] >= r["virada"])} for r in linhas]
    saida = []
    for r in linhas:
        if not (r["antes_leads"] or r["depois_leads"]):
            continue
        a = _pct(r["antes_assinados"], r["antes_leads"])
        d = _pct(r["depois_assinados"], r["depois_leads"])
        saida.append({"id": r["id"], "nome": nomes.get(r["id"], "?"), "virada": r["virada"].isoformat(),
                      "dias_com_ia": max(0, (agora - r["virada"]).days),
                      "antes_leads": r["antes_leads"], "antes_assinados": r["antes_assinados"], "antes_conversao": a,
                      "depois_leads": r["depois_leads"], "depois_assinados": r["depois_assinados"], "depois_conversao": d,
                      "diferenca": round(d - a, 1) if a is not None and d is not None else None})
    saida.sort(key=lambda x: -(x["depois_leads"] + x["antes_leads"]))
    return saida


def _br(valor: float, casas: int) -> str:
    return f"{valor:.{casas}f}".replace(".", ",")


def vitorias(k: dict[str, Any], antes: dict[str, Any] | None, semanas: list[dict[str, Any]],
             defeitos: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Frases curtas do que melhorou (as pequenas vitórias). Só fatos que os números mostram."""
    v: list[dict[str, str]] = []
    if k["assinados"]:
        v.append({"tipo": "contrato", "texto": f"{k['assinados']} contrato{'s' if k['assinados'] > 1 else ''} "
                                               f"assinado{'s' if k['assinados'] > 1 else ''} no período."})
    if antes:
        if k["sem_defeito_pct"] is not None and antes["sem_defeito_pct"] is not None \
                and k["sem_defeito_pct"] > antes["sem_defeito_pct"]:
            v.append({"tipo": "qualidade", "texto": f"Conversas sem erro da IA subiram de {antes['sem_defeito_pct']:.0f}% "
                                                    f"para {k['sem_defeito_pct']:.0f}%."})
        if k["conversao"] is not None and antes["conversao"] is not None and k["conversao"] > antes["conversao"]:
            v.append({"tipo": "conversao", "texto": f"Conversão subiu de {_br(antes['conversao'], 1)}% "
                                                    f"para {_br(k['conversao'], 1)}%."})
        if k["custo_por_lead_brl"] and antes["custo_por_lead_brl"] and k["custo_por_lead_brl"] < antes["custo_por_lead_brl"]:
            v.append({"tipo": "custo", "texto": f"Cada lead custou menos: R$ {_br(antes['custo_por_lead_brl'], 2)} → "
                                                f"R$ {_br(k['custo_por_lead_brl'], 2)}."})
        for d in defeitos:
            feitas_tipo = d.get("todas", d["conversas"])
            if d["antes"] and feitas_tipo < d["antes"]:
                v.append({"tipo": "defeito", "texto": f"{d['nome']}: {d['antes']} → {feitas_tipo} conversas."})
    feitas = [s for s in semanas if s["sem_defeito_pct"] is not None]
    if len(feitas) >= 3 and feitas[-1]["sem_defeito_pct"] == max(s["sem_defeito_pct"] for s in feitas):
        v.append({"tipo": "recorde", "texto": f"Melhor semana de qualidade das últimas {len(feitas)}: "
                                              f"{feitas[-1]['sem_defeito_pct']:.0f}% sem erro da IA."})
    if len(semanas) >= 2 and semanas[-1]["assinados"] > max(s["assinados"] for s in semanas[:-1]):
        v.append({"tipo": "recorde", "texto": f"Semana com mais contratos assinados: {semanas[-1]['assinados']}."})
    return v[:8]
