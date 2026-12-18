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
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_execucoes import TRAVAS, TITULOS_EXTRA
from app.gestao.rotas_relatorios import _BRASILIA, _lead_sql, _pct, mexeu_desde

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


# 15/12 (Elson 7e706c98): "Agora me passa o seu nome completo (de quem vai assinar...)?" e "... o seu CPF (de quem vai
# assinar...)?" são parecidas no molde, mas pedem dados diferentes: não é a mesma pergunta.
_DADOS = ("nome", "cpf", "rg", "idade", "anos", "endereco", "cep", "numero", "complemento", "bairro", "cidade", "email",
          "estado civil", "profissao", "telefone", "nascimento", "renda", "laudo", "advogado")


def _dados_pedidos(p: str) -> set[str]:
    return {d for d in _DADOS if re.search(rf"\b{d}\b", p)}


def _mesma_pergunta(a: str, b: str) -> bool:
    """Mesma pergunta com outras palavras em volta ("Me conta: você trabalha...?" contra "Você trabalha...?")."""
    da, db = _dados_pedidos(a), _dados_pedidos(b)
    if da and db and not (da & db):
        return False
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
    from app.gestao import placar_base          # a tela recarrega na hora: a base já sabe do resolvido
    placar_base.base().resolvidos.update((x, dados.codigo) for x in leads)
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


def produtos_dos_agentes() -> str:
    """CTE pa (id_agente, nome): o produto de cada agente, calculado uma vez por agente. 17/12 (dono: Placar de 30 dias
    com erro 500): produto_sql por lead custava 1,4 ms x 11 mil leads do período anterior (16 s dos 19 s da consulta)."""
    return (f"pa as materialized (select ag.id_agente, {produto_sql('ag')} as nome "
            f"from (select a_q.id as id_agente from agentesia_agentes a_q) ag)")


def _filtro_produto(produto: str | None, origem: str | None = None, sistema: str | None = None,
                    atendimento: str | None = None):
    """Devolve fp(alias) -> condição SQL extra (" and ...") que prende ao produto, à origem (anúncio), ao sistema e a
    quem atendeu (só a IA ou IA + equipe); vazio sem filtro."""
    if not produto and origem not in ORIGENS and not sistema_sql("l", sistema) and atendimento not in ATENDIMENTOS:
        return lambda _alias: ""
    literal = "'" + (produto or "").replace("'", "''") + "'"

    def fp(alias: str) -> str:
        # 17/12: o produto pelo agente (poucos), não lead a lead (ver produtos_dos_agentes).
        sql = (f" and {alias}.id_agente in (select ag.id_agente from (select a_q.id as id_agente from agentesia_agentes a_q) ag "
               f"where {produto_sql('ag')} = {literal})" if produto else "")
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
    """18/12: sai da base em memória do processo (placar_base), em milissegundos, para qualquer período e filtro.
    Enquanto a base faz a 1ª leitura (logo depois de subir uma versão), devolve {"preparando": true} e a tela espera."""
    from app.gestao import placar_base
    placar_base.iniciar(pool)
    b = placar_base.base()
    if fresco and b.pronto:
        await placar_base.atualizar_agora(pool)
    if not b.pronto:
        return {"preparando": True, "progresso": b.progresso or "começando"}
    r = calcular_da_base(b, periodo, escritorio, None, produto, origem, sistema, atendimento)
    em = b.atualizado_em.astimezone(_BRASILIA).isoformat() if b.atualizado_em else datetime.now(_BRASILIA).isoformat()
    return {**r, "calculado_em": em}


async def aquecer(id_app: int, pool: Any) -> None:
    """Ao subir o painel: liga a leitura da base do Placar em segundo plano (ver placar_base)."""
    from app.gestao import placar_base
    placar_base.iniciar(pool)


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
    from app.gestao import placar_base
    b = placar_base.base()
    if b.pronto:            # 18/12: da base em memória (os mesmos números do cartão)
        return {"contratos": contratos_da_base(b, periodo, escritorio, produto, origem if origem in ORIGENS else None,
                                               sistema, atendimento if atendimento in ATENDIMENTOS else None)}
    return {"contratos": await listar_contratos(_repo(pedido).pool, periodo, escritorio, fp)}


def contratos_da_base(base: Any, periodo: str, escritorio: str | None, produto: str | None, origem: str | None,
                      sistema: str | None, atendimento: str | None, agora: datetime | None = None) -> list[dict[str, Any]]:
    from app.gestao.placar_base import motivo_do_contrato
    from app.gestao.rotas_equipe_ia import NOMES_ETAPA
    inicio, fim = _limites(periodo, agora or datetime.now(_BRASILIA))
    nomes = {e["id"]: e["nome"] for e in base.escritorios}
    linhas = sorted((r for r in base.leads.values()
                     if r["assinado_em"] is not None and inicio <= r["assinado_em"] < fim
                     and (not escritorio or r["esc"] == escritorio) and _passa(r, produto, origem, sistema, atendimento)),
                    key=lambda r: r["assinado_em"], reverse=True)[:500]
    return [{"id": r["id"], "nome": r["nome"], "escritorio": nomes.get(r["esc"], "?"), "produto": r["produto"],
             "assinado_em": r["assinado_em"].isoformat(), "motivo": motivo_do_contrato(r),
             "novo_no_periodo": inicio <= r["criado_em"] < fim,
             "equipe_em": r["equipe_em"].isoformat() if r["equipe_em"] else None,
             "etapa_na_entrada": NOMES_ETAPA.get(r["fase_entrada"], r["fase_entrada"]) if r["fase_entrada"] else None}
            for r in linhas]


async def listar_contratos(pool: Any, periodo: str, escritorio: str | None, fp: Any,
                           agora: datetime | None = None) -> list[dict[str, Any]]:
    from app.gestao.placar_base import motivo_do_contrato
    from app.gestao.rotas_equipe_ia import _BOAS_VINDAS, NOMES_ETAPA
    from app.gestao.rotas_relatorios import _fase
    inicio, fim = _limites(periodo, agora or datetime.now(_BRASILIA))
    args: list[Any] = [inicio, fim]
    # 14/12 (dono): o contrato conta no dia da assinatura, de qualquer lead (o mesmo do cartão: _pela_assinatura).
    onde = "l.criado_em < $2 and " + mexeu_desde("$1")
    if escritorio:
        args.append(escritorio)
        onde += " and l.id_escritorio = $3::uuid"
    extra = (", l.id_escritorio as esc, "
             "(select ct2.nome from agentesia_contatos ct2 where ct2.id = l.id_contato) as nome, "
             "(select e2.nome from agentesia_escritorios e2 where e2.id = l.id_escritorio) as escritorio_nome, "
             "(select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano' "
             f"and coalesce(m.texto, '') !~ '{_BOAS_VINDAS}' and m.enviada_em > (select min(mi.enviada_em) "
             "from agentesia_mensagens mi where mi.id_lead = l.id and mi.autor = 'ia')) as equipe_em")
    fase_entrada = _fase("(select h.etapa_para from agentesia_lead_etapas h where h.id_lead = n.id "
                         "and h.criado_em <= n.equipe_em order by h.criado_em desc limit 1)")
    sql = _lead_sql(onde, extra) + f""" select n.id::text as id, n.nome, n.escritorio_nome, {produto_sql('n')} as produto, n.assinado_em,
           n.equipe_em, case when n.equipe_em is not null then coalesce({fase_entrada}, 'sdr')
                             when coalesce((n.origem->'importacao'->>'ia_mais_humano')::boolean, false)
                             then coalesce({_fase("n.origem->'importacao'->>'etapa_equipe'")}, 'sdr') end as fase_entrada,
           (n.k_assinado is not null) as pelo_contrato, coalesce(n.conferido, false) as pelo_conferido,
           (n.h_equipe_contrato is not null) as pelo_card_equipe,
           (n.h_assinado is not null or n.fase_atual = 'assinado' or n.fase_card = 'assinado') as pelo_card
      from n where n.assinado and n.assinado_em >= $1 and n.assinado_em < $2""" + fp("n") + """
     order by n.assinado_em desc nulls last limit 500"""
    linhas = await pool.fetch(sql, *args)
    saida = []
    for r in linhas:
        motivo = motivo_do_contrato(dict(r))
        saida.append({"id": r["id"], "nome": r["nome"], "escritorio": r["escritorio_nome"], "produto": r["produto"],
                      "assinado_em": r["assinado_em"].isoformat() if r["assinado_em"] else None, "motivo": motivo,
                      "equipe_em": r["equipe_em"].isoformat() if r["equipe_em"] else None,
                      "etapa_na_entrada": NOMES_ETAPA.get(r["fase_entrada"], r["fase_entrada"]) if r["fase_entrada"] else None})
    return saida


# 18/12 (dono: "o Placar fica carregando para sempre"): tudo sai da base em memória (app/gestao/placar_base.py), lida em
# lotes e atualizada a cada minuto só com os leads que mexeram. Cada período e filtro é só um recorte em memória.
def _passa(r: dict[str, Any], produto: str | None, origem: str | None, sistema: str | None,
           atendimento: str | None) -> bool:
    """O lead passa nos filtros do Placar (mesmas regras de _filtro_produto, feitas em memória)."""
    if produto and r["produto"] != produto:
        return False
    if origem == "anuncio" and not r["anuncio"]:
        return False
    if origem == "sem_anuncio" and r["anuncio"]:
        return False
    if sistema and sistema != "todos":
        if sistema == "nativo" and r["sistema_de"]:
            return False
        if sistema != "nativo" and r["sistema_de"] != sistema:
            return False
    if atendimento == "ia_equipe" and not (r["equipe_entrou"] and not r["contrato_ia"]):
        return False
    if atendimento == "so_ia" and not (not r["equipe_entrou"] or r["contrato_ia"]):
        return False
    return True


def _em(valor: Any, de: datetime, ate: datetime) -> bool:
    return valor is not None and de <= valor < ate


def _contagens(linhas: list[dict[str, Any]], de: datetime, ate: datetime) -> dict[str, int]:
    """Números de um grupo de leads no período. Leads = os que ENTRARAM; assinados, qualificados, confeccionados e
    desqualificados = o que ACONTECEU no período, de qualquer lead (dono, 14/12). assinados_antes = assinados no período
    por lead que entrou antes dele (por isso um escritório pode ter contrato sem lead novo)."""
    c = {"leads": 0, "assinados": 0, "assinados_antes": 0, "desq": 0, "qualificados": 0, "confeccionados": 0,
         "ainda_sdr": 0, "em_movimento": 0, "avancaram": 0, "assinados_safra": 0}
    for r in linhas:
        novo = _em(r["criado_em"], de, ate)
        assinou = _em(r["assinado_em"], de, ate)
        c["leads"] += novo
        c["assinados"] += assinou
        c["assinados_antes"] += assinou and not novo
        c["avancaram"] += novo and (r["nivel"] >= 2 or r["analise"]) and not r["desq"]
        c["assinados_safra"] += novo and r["assinado_em"] is not None
        c["desq"] += _em(r["desq_em"], de, ate)
        c["qualificados"] += _em(r["em_n2"], de, ate) and not r["desq"]
        c["confeccionados"] += _em(r["em_n4"], de, ate)
        c["ainda_sdr"] += novo and r["nivel"] <= 1 and not r["desq"] and r["assinado_em"] is None
        c["em_movimento"] += novo or assinou or any(_em(r[k], de, ate) for k in ("em_n2", "em_n3", "em_n4", "desq_em"))
    return c


def _funil_da_safra(linhas: list[dict[str, Any]], de: datetime, ate: datetime) -> tuple[list[dict[str, Any]], int]:
    """18/12 (dono: funil com 130% de Contratos para Assinatura): o funil segue os leads que ENTRARAM no período até
    onde cada um chegou (o nível mais alto, hoje). Cada etapa contém a seguinte, então nunca passa de 100%."""
    from app.gestao.rotas_relatorios import FUNIL
    novos = [r for r in linhas if _em(r["criado_em"], de, ate)]
    chegaram = {"sdr": len(novos),
                "closer": sum(1 for r in novos if r["nivel"] >= 2 or r["analise"]),
                "contratos": sum(1 for r in novos if r["nivel"] >= 3),
                "assinatura": sum(1 for r in novos if r["nivel"] >= 4),
                "assinado": sum(1 for r in novos if r["assinado_em"] is not None)}
    etapas, anterior = [], None
    for fase, nome in FUNIL:
        n = chegaram[fase]
        agora = (sum(1 for r in novos if r["assinado_em"] is not None) if fase == "assinado"
                 else sum(1 for r in novos if r["fase_atual"] == fase and not r["desq"]))
        etapas.append({"fase": fase, "nome": nome, "chegaram": n, "agora": agora, "pct_total": _pct(n, len(novos)),
                       "conversao": _pct(n, anterior) if anterior is not None else None})
        anterior = n
    return etapas, sum(1 for r in novos if r["desq"])


def _custo_por(base: Any, de: datetime, ate: datetime, leads_ok: set[str]) -> tuple[dict[str, float], int]:
    """Custo (US$) por escritório e tokens no período, só das chamadas de leads que passam nos filtros."""
    dia_de, dia_ate = de.astimezone(_BRASILIA).date().isoformat(), (ate - timedelta(seconds=1)).astimezone(_BRASILIA).date().isoformat()
    por_esc: dict[str, float] = {}
    tokens = 0
    for (esc, lead, dia), (usd, tok) in base.custo.items():
        if dia_de <= dia <= dia_ate and lead in leads_ok:
            por_esc[esc] = por_esc.get(esc, 0.0) + usd
            tokens += tok
    return por_esc, tokens


async def calcular_placar(pool: Any, periodo: str, escritorio: str | None,
                          agora: datetime | None = None, produto: str | None = None,
                          origem: str | None = None, sistema: str | None = None,
                          atendimento: str | None = None, base: Any = None) -> dict[str, Any]:
    """Placar de um período e filtros. Sem `base`, lê uma base nova inteira (testes e uso avulso)."""
    from app.gestao.placar_base import BasePlacar
    if base is None:
        base = await BasePlacar().carregar(pool)
    return calcular_da_base(base, periodo, escritorio, agora, produto, origem, sistema, atendimento)


def calcular_da_base(base: Any, periodo: str, escritorio: str | None, agora: datetime | None = None,
                     produto: str | None = None, origem: str | None = None, sistema: str | None = None,
                     atendimento: str | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(_BRASILIA)
    inicio, fim = _limites(periodo, agora)
    dur = fim - inicio
    tem_antes = periodo != "total"
    ant_inicio, ant_fim = (inicio - dur, inicio) if tem_antes else (inicio, inicio)
    sem_inicio = _segunda(agora) - timedelta(weeks=SEMANAS - 1)
    cotacao = base.cotacao or COTACAO_PADRAO
    nomes = {e["id"]: e["nome"] for e in base.escritorios}

    linhas = [r for r in base.leads.values()
              if (not escritorio or r["esc"] == escritorio) and _passa(r, produto, origem, sistema, atendimento)]
    leads_ok = {r["id"] for r in linhas}

    # ---- conversas e defeitos: separados por janela pelo horário da mensagem (período, anterior e semanas)
    def janela_de(em: datetime) -> list[str]:
        saida = []
        if inicio <= em < fim:
            saida.append("atual")
        if tem_antes and ant_inicio <= em < ant_fim:
            saida.append("antes")
        if em >= sem_inicio:
            saida.append("s" + _segunda(em).date().isoformat())
        return saida

    por_janela: dict[tuple[str, str], dict[str, tuple[str, Any]]] = {}
    for lead in leads_ok:
        d = base.analise.get(lead)
        if not d:
            continue
        janelas = {j for em in d["ia_em"] for j in janela_de(em)}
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

    resumo: dict[str, dict[str, Any]] = {}
    for (lead, j), achados in por_janela.items():
        linha_l = base.leads[lead]
        r = resumo.setdefault(j, {"conversas": 0, "com_defeito": 0, "com_defeito_aberto": 0, "por_tipo": {},
                                  "resolvidos": {}, "exemplos": {}, "por_esc": {}, "por_produto": {}})
        r["conversas"] += 1
        pe = r["por_esc"].setdefault(linha_l["esc"], [0, 0])
        pe[0] += 1
        pp = r["por_produto"].setdefault(linha_l["produto"], [0, 0])
        pp[0] += 1
        if achados:
            r["com_defeito"] += 1
            pe[1] += 1
            pp[1] += 1
        abertos = {c: t for c, t in achados.items() if (lead, c) not in base.resolvidos}
        if abertos:
            r["com_defeito_aberto"] += 1
        for codigo in achados:
            if codigo not in abertos:
                r["resolvidos"][codigo] = r["resolvidos"].get(codigo, 0) + 1
        for codigo, (trecho, em) in abertos.items():
            r["por_tipo"][codigo] = r["por_tipo"].get(codigo, 0) + 1
            ex = r["exemplos"].setdefault(codigo, [])
            if len(ex) < MAX_EXEMPLOS:
                ex.append({"id_lead": lead, "id_escritorio": linha_l["esc"], "trecho": trecho or "(sem texto)",
                           "enviada_em": em.isoformat() if hasattr(em, "isoformat") else None})
    for r in resumo.values():                    # exemplos mais recentes primeiro
        for ex in r["exemplos"].values():
            ex.sort(key=lambda x: x["enviada_em"] or "", reverse=True)

    def sem_defeito(j: str) -> float | None:
        r = resumo.get(j)
        return _pct(r["conversas"] - r["com_defeito"], r["conversas"]) if r and r["conversas"] else None

    # ---- KPIs
    def kpis(de: datetime, ate: datetime, janela: str) -> dict[str, Any]:
        t = _contagens(linhas, de, ate)
        cus, tokens = _custo_por(base, de, ate, leads_ok)
        usd = round(sum(cus.values()), 4)
        leads, assinados, desq = t["leads"], t["assinados"], t["desq"]
        # eficiência: dos leads que entraram e passaram do SDR, quantos assinaram (mesmos leads, nunca passa de 100%)
        avancaram, da_safra = t["avancaram"], t["assinados_safra"]
        r = resumo.get(janela) or {}
        return {
            "leads": leads, "assinados": assinados, "assinados_antes": t["assinados_antes"],
            "em_movimento": t["em_movimento"], "confeccionados": t["confeccionados"], "desqualificados": desq,
            "conversao": _pct(assinados, leads), "eficiencia": _pct(da_safra, avancaram),
            "qualificados": t["qualificados"], "qualificado_pct": _pct(t["qualificados"], leads),
            "conversas": int(r.get("conversas") or 0), "com_defeito": int(r.get("com_defeito") or 0),
            "com_defeito_aberto": int(r.get("com_defeito_aberto") or 0),
            "sem_defeito_pct": sem_defeito(janela),
            "custo_usd": usd, "custo_brl": round(usd * cotacao, 2), "tokens": tokens,
            "custo_por_lead_brl": round(usd * cotacao / leads, 2) if leads else None,
            "custo_por_contrato_brl": round(usd * cotacao / assinados, 2) if assinados else None,
            "_custo_esc": cus,
        }

    k_atual = kpis(inicio, fim, "atual")
    k_antes = kpis(ant_inicio, ant_fim, "antes") if tem_antes else None
    custo_esc = k_atual.pop("_custo_esc")
    if k_antes:
        k_antes.pop("_custo_esc")
    variacoes = ({c: _var(k_atual[c], k_antes[c]) for c in ("leads", "assinados", "conversao", "sem_defeito_pct",
                                                            "custo_por_lead_brl", "conversas")} if k_antes else {})

    # ---- defeitos do período
    r_atual = resumo.get("atual") or {"por_tipo": {}, "exemplos": {}}
    r_antes = resumo.get("antes") or {"por_tipo": {}}
    defeitos = sorted(({"codigo": c, "nome": n, "explicacao": e, "conversas": r_atual["por_tipo"].get(c, 0),
                        "resolvidos": (r_atual.get("resolvidos") or {}).get(c, 0),
                        "todas": r_atual["por_tipo"].get(c, 0) + (r_atual.get("resolvidos") or {}).get(c, 0),
                        "antes": (r_antes["por_tipo"].get(c, 0) + (r_antes.get("resolvidos") or {}).get(c, 0))
                        if tem_antes else None,
                        "exemplos": [{**x, "escritorio": nomes.get(x["id_escritorio"], "")}
                                     for x in r_atual["exemplos"].get(c, [])]}
                       for c, (n, e) in DEFEITOS.items()), key=lambda d: -d["conversas"])

    # ---- travas do motor no período (dos leads que passam nos filtros; sem lead, só sem filtro de lead)
    filtra_lead = bool(produto or origem or (sistema and sistema != "todos") or atendimento)
    contagem: dict[str, int] = {}
    for t in base.travas:
        if not (inicio <= t["em"] < fim) or (escritorio and t["esc"] != escritorio):
            continue
        if filtra_lead and t["lead"] not in leads_ok:
            continue
        contagem[t["tipo"]] = contagem.get(t["tipo"], 0) + 1
    travas_lista = sorted(({"tipo": k, "nome": TITULOS_EXTRA.get(k) or _titulo_trava(k), "vezes": v}
                           for k, v in contagem.items()), key=lambda x: -x["vezes"])

    # ---- semanas
    semanas = _semanas_da_base(base, linhas, leads_ok, sem_inicio, resumo, cotacao)

    # ---- por escritório
    por_esc_conv = (resumo.get("atual") or {}).get("por_esc", {})
    grupos_esc: dict[str, list[dict[str, Any]]] = {}
    for r in linhas:
        grupos_esc.setdefault(r["esc"], []).append(r)
    escritorios = []
    for k in set(grupos_esc) | set(custo_esc) | set(por_esc_conv):
        t = _contagens(grupos_esc.get(k, []), inicio, fim)
        if not (t["leads"] or t["assinados"] or t["desq"] or k in custo_esc or k in por_esc_conv):
            continue
        conv, comdef = por_esc_conv.get(k, [0, 0])
        usd = custo_esc.get(k, 0.0)
        escritorios.append({"id": k, "nome": nomes.get(k, "?"), "leads": t["leads"], "assinados": t["assinados"],
                            "assinados_antes": t["assinados_antes"], "desqualificados": t["desq"],
                            "conversao": _pct(t["assinados"], t["leads"]),
                            "conversas": conv, "sem_defeito_pct": _pct(conv - comdef, conv) if conv else None,
                            "custo_brl": round(usd * cotacao, 2),
                            "custo_por_lead_brl": round(usd * cotacao / t["leads"], 2) if t["leads"] else None})
    escritorios.sort(key=lambda e: (-e["assinados"], -e["leads"], -e["conversas"]))

    antes_depois = _antes_depois_da_base(base, linhas, escritorio, agora, nomes)

    # ---- por produto: agentes ligados, escritórios, leads, contratos e qualidade
    grupos_prod: dict[str, list[dict[str, Any]]] = {}
    for r in linhas:
        grupos_prod.setdefault(r["produto"], []).append(r)
    por_produto = []
    por_esc_prod = []
    for nome_p, lista in grupos_prod.items():
        t = _contagens(lista, inicio, fim)
        por_produto.append({"nome": nome_p, "leads": t["leads"], "assinados": t["assinados"], "desq": t["desq"],
                            "assinados_antes": t["assinados_antes"]})
        por_e: dict[str, list[dict[str, Any]]] = {}
        for r in lista:
            por_e.setdefault(r["esc"], []).append(r)
        for id_esc, le in por_e.items():
            te = _contagens(le, inicio, fim)
            if te["leads"] or te["assinados"]:
                por_esc_prod.append({"id": id_esc, "nome": nome_p, "leads": te["leads"], "assinados": te["assinados"],
                                     "assinados_antes": te["assinados_antes"]})
    agentes = [a for a in base.agentes if not escritorio or a["esc"] == escritorio]
    produtos = _montar_produtos(agentes, {"por_produto": por_produto, "por_esc_prod": por_esc_prod},
                                (resumo.get("atual") or {}).get("por_produto", {}), nomes)
    produtos.sort(key=lambda x: (-x["assinados"], -x["leads"], -x["agentes_no_ar"], x["nome"]))
    opcoes_produtos = sorted({p["nome"] for p in produtos} | ({produto} if produto else set()))

    funil, funil_desq = _funil_da_safra(linhas, inicio, fim)
    return {
        "opcoes_escritorios": [{"id": r["id"], "nome": r["nome"], "tem_agente": r["tem_agente"]} for r in base.escritorios],
        "produtos": produtos, "opcoes_produtos": opcoes_produtos, "produto": produto,
        "sistema": sistema or "todos", "opcoes_sistema": list(SISTEMAS),
        "periodo": {"codigo": periodo, "rotulo": PERIODOS[periodo], "de": inicio.isoformat(), "ate": fim.isoformat()},
        "cotacao": cotacao,
        "kpis": k_atual, "anterior": k_antes, "variacoes": variacoes,
        "funil": funil, "funil_desq": funil_desq,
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


def _semanas_da_base(base: Any, linhas: list[dict[str, Any]], leads_ok: set[str], sem_inicio: datetime,
                     resumo: dict[str, dict[str, Any]], cotacao: float) -> list[dict[str, Any]]:
    """As últimas 8 semanas (segunda a domingo): leads que entraram, contratos assinados na semana (a mesma regra do
    KPI, pela data da assinatura), conversas, % sem defeito e custo."""
    def chave(em: datetime) -> str:
        return _segunda(em).date().isoformat()
    leads: dict[str, int] = {}
    assin: dict[str, int] = {}
    for r in linhas:
        if r["criado_em"] >= sem_inicio:
            leads[chave(r["criado_em"])] = leads.get(chave(r["criado_em"]), 0) + 1
        if r["assinado_em"] is not None and r["assinado_em"] >= sem_inicio:
            assin[chave(r["assinado_em"])] = assin.get(chave(r["assinado_em"]), 0) + 1
    custo: dict[str, float] = {}
    dia_ini = sem_inicio.date().isoformat()
    for (_esc, lead, dia), (usd, _tok) in base.custo.items():
        if dia >= dia_ini and lead in leads_ok:
            d = datetime.fromisoformat(dia).replace(tzinfo=_BRASILIA)
            custo[chave(d)] = custo.get(chave(d), 0.0) + usd
    saida = []
    for i in range(SEMANAS):
        seg = sem_inicio + timedelta(weeks=i)
        k = seg.date().isoformat()
        r = resumo.get("s" + k) or {}
        n_leads = leads.get(k, 0)
        usd = custo.get(k, 0.0)
        conversas = int(r.get("conversas") or 0)
        saida.append({
            "semana": k, "rotulo": f"{seg.day:02d}/{seg.month:02d}", "atual": i == SEMANAS - 1,
            "leads": n_leads, "assinados": assin.get(k, 0), "conversas": conversas,
            "com_defeito": int(r.get("com_defeito") or 0),
            "sem_defeito_pct": _pct(conversas - int(r.get("com_defeito") or 0), conversas) if conversas else None,
            "custo_brl": round(usd * cotacao, 2),
            "custo_por_lead_brl": round(usd * cotacao / n_leads, 2) if n_leads else None,
        })
    return saida


def _antes_depois_da_base(base: Any, linhas: list[dict[str, Any]], escritorio: str | None, agora: datetime,
                          nomes: dict[str, str]) -> list[dict[str, Any]]:
    """Por escritório: CRM nos 30 dias antes da IA em código assumir (n8n) contra os últimos 30 dias com a IA nova
    (leads que entraram desde a virada, nos últimos 30 dias, e quantos deles assinaram)."""
    limite = agora - timedelta(days=30)
    saida = []
    for a in base.antes_depois:
        if escritorio and a["id"] != escritorio:
            continue
        desde = max(a["virada"], limite)
        dele = [r for r in linhas if r["esc"] == a["id"] and r["criado_em"] >= desde]
        depois_leads = len(dele)
        depois_assin = sum(1 for r in dele if r["assinado_em"] is not None)
        if not (a["antes_leads"] or depois_leads):
            continue
        antes_c = _pct(a["antes_assinados"], a["antes_leads"])
        depois_c = _pct(depois_assin, depois_leads)
        saida.append({"id": a["id"], "nome": nomes.get(a["id"], "?"), "virada": a["virada"].isoformat(),
                      "dias_com_ia": max(0, (agora - a["virada"]).days),
                      "antes_leads": a["antes_leads"], "antes_assinados": a["antes_assinados"], "antes_conversao": antes_c,
                      "depois_leads": depois_leads, "depois_assinados": depois_assin, "depois_conversao": depois_c,
                      "diferenca": round(depois_c - antes_c, 1) if antes_c is not None and depois_c is not None else None})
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
