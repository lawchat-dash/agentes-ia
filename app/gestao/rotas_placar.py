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
from app.gestao import placar_calculo as calc
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_execucoes import TITULOS_EXTRA
from app.gestao.rotas_relatorios import _BRASILIA, _lead_sql, _pct, mexeu_desde

api = APIRouter(prefix="/api/admin/placar")

UUID = re.compile(r"[0-9a-fA-F-]{36}")
PERIODOS, SEMANAS = calc.PERIODOS, calc.SEMANAS
MAX_DIAS_DEFEITOS = 90          # as mensagens lidas para achar defeitos vão no máximo até 90 dias atrás
# 20/12 (dono: "a cada 5 minutos pré-carregar todos os tipos de filtro"): respostas prontas por filtro. `precalcular` refaz
# em segundo plano, a cada PRONTO_S, os períodos e visões do geral e os períodos de cada escritório com agente; o filtro que
# não estiver pronto é calculado na hora. Conferir um contrato, marcar um erro e o botão Atualizar limpam tudo.
PRONTO_S = 300.0
_CACHE: dict[tuple[Any, ...], tuple[float, str, dict[str, Any]]] = {}
_precalculado_em = [float("-inf")]
_CACHE_MAX = 3000
NOMES_TRAVA = {
    "duvida_do_lead_ignorada": "Ia ignorar a dúvida do lead", "pergunta_ja_respondida_barrada": "Ia perguntar o que o lead já respondeu",
    "objecao_de_golpe_fora": "Ia falar de golpe sem o lead desconfiar", "frase_repetida_retirada": "Ia repetir a mesma frase",
    "trava_pergunta_de_dado_informado": "Ia pedir dado já informado", "trava_midia_do_roteiro_faltando": "Ia pular o áudio do roteiro",
    "trava_pergunta_pela_terceira_vez": "Ia fazer a mesma pergunta pela 3ª vez", "trava_sem_pergunta_no_fim": "Ia terminar sem próximo passo",
    "trava_pergunta_igual_seguida": "Ia repetir a pergunta em seguida", "trava_balao_ja_enviado": "Ia mandar mensagem já enviada",
    "trava_duas_perguntas": "Ia fazer duas perguntas juntas", "trava_apresentacao_faltando": "Ia começar sem se apresentar",
    "trava_pergunta_respondida_de_novo": "Ia perguntar de novo o já respondido", "balao_repetido_retirado": "Ia repetir um balão",
    "retroativo_sem_auxilio_doenca_tirado": "Ia prometer atrasados sem base", "barreira_fora_do_tema": "Ia responder fora do tema",
    "trava_desqualificacao_sem_motivo": "Ia desqualificar sem motivo", "trava_recebeu_sem_arquivo": "Ia dizer que recebeu arquivo que não veio",
    "trava_emocao_ignorada": "Ia ignorar o que o lead sentiu", "trava_desqualificou_sem_explicar": "Ia desqualificar sem explicar",
    "trava_closer_com_motivo_de_desqualificar": "Ia aprovar quem não tem direito", "trava_falou_do_canal": "Ia falar do próprio sistema",
}
# O que o motor barrou antes de sair para o lead (eventos do turno). Só nomes fixos do código: nada vem de fora.
TRAVAS_SQL = ("((e.tipo like 'trava\\_%' or e.tipo like 'barreira\\_%' or e.tipo like '%\\_barrada' "
              "or e.tipo in ('pergunta_ja_respondida', 'frase_repetida_retirada', 'balao_repetido_retirado', "
              "'objecao_de_golpe_fora', 'retroativo_sem_auxilio_doenca_tirado', 'duvida_do_lead_ignorada')) "
              "and e.tipo <> 'trava_esgotada_recortada')")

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
    _CACHE.clear()
    from app.gestao import placar_base          # a tela recarrega na hora: a base já sabe do resolvido
    placar_base.base().resolvidos.update((x, dados.codigo) for x in leads)
    return {"ok": True, "marcados": feitos}


# ------------------------------------------------------------------ períodos
# 20/12: aceita também um dia ("2026-12-18") ou intervalo ("2026-12-15..2026-12-18"). Ver placar_calculo.
_limites = calc.limites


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
def _conferir_filtros(periodo: str, escritorio: str | None, produto: str | None, origem: str | None, sistema: str,
                      atendimento: str | None) -> tuple[str, str | None, str | None, str | None, str, str | None]:
    if not calc.periodo_valido(periodo):
        raise HTTPException(400, "Período inválido.")
    if sistema not in SISTEMAS:
        raise HTTPException(400, "Sistema inválido.")
    if escritorio and not UUID.fullmatch(escritorio):
        raise HTTPException(400, "Escritório inválido.")
    return (periodo, escritorio or None, (produto or "").strip()[:200] or None, origem if origem in ORIGENS else None, sistema,
            atendimento if atendimento in ATENDIMENTOS else None)


@api.get("")
async def placar(pedido: Request, periodo: str = "7d", escritorio: str | None = None, produto: str | None = None,
                 origem: str | None = None, sistema: str = "todos", atendimento: str | None = None, visao: str = "tudo",
                 fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """18/12: sai da base em memória do processo (placar_base), para qualquer período, visão e filtro. Enquanto a base
    faz a 1ª leitura (só quando não há retrato guardado), devolve {"preparando": true} e a tela espera."""
    from app.gestao import placar_base
    filtros = _conferir_filtros(periodo, escritorio, produto, origem, sistema, atendimento)
    if visao not in calc.VISOES:
        raise HTTPException(400, "Visão inválida.")
    pool = _repo(pedido).pool
    placar_base.iniciar(pool)
    b = placar_base.base()
    if fresco and b.pronto:
        await placar_base.atualizar_agora(pool)
        _CACHE.clear()
    if not b.pronto:
        return {"preparando": True, "progresso": b.progresso or "começando"}
    return await _pronto(b, filtros, visao)


async def _pronto(b: Any, filtros: tuple[Any, ...], visao: str, refazer: bool = False) -> dict[str, Any]:
    """A resposta do filtro: a guardada, se tem menos de PRONTO_S e o dia não virou; senão calcula (numa thread) e guarda."""
    import asyncio
    import time
    chave, hoje = (*filtros, visao), datetime.now(_BRASILIA).date().isoformat()
    guardada = _CACHE.get(chave)
    if guardada and not refazer and time.monotonic() - guardada[0] < PRONTO_S + 60 and guardada[1] == hoje:
        return guardada[2]
    periodo, escritorio, produto, origem, sistema, atendimento = filtros
    versao = b.versao
    r = await asyncio.to_thread(calcular_da_base, b, periodo, escritorio, None, produto, origem, sistema, atendimento, visao)
    em = b.atualizado_em or datetime.now(_BRASILIA)
    r["calculado_em"] = em.astimezone(_BRASILIA).isoformat()
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.clear()
    if versao == b.versao:                        # mudou no meio da conta (alguém conferiu): entrega, mas não guarda
        _CACHE[chave] = (time.monotonic(), hoje, r)
    return r


async def precalcular(b: Any) -> None:
    """A cada PRONTO_S deixa prontos os filtros mais usados: os 6 períodos e as 4 visões no geral, e os 6 períodos de cada
    escritório com agente. Cada conta roda numa thread, com uma folga entre elas, para não segurar as outras telas."""
    import asyncio
    import time
    if not b.pronto or time.monotonic() - _precalculado_em[0] < PRONTO_S:
        return
    _precalculado_em[0] = time.monotonic()
    alvos = [((p, None, None, None, "todos", None), v) for v in calc.VISOES for p in PERIODOS]
    alvos += [((p, e["id"], None, None, "todos", None), "tudo") for e in b.escritorios if e["tem_agente"] for p in PERIODOS]
    for filtros, visao in alvos:
        await _pronto(b, filtros, visao, refazer=True)
        await asyncio.sleep(0.05)


async def aquecer(id_app: int, pool: Any) -> None:
    """Ao subir o painel: liga a leitura da base do Placar em segundo plano (ver placar_base)."""
    from app.gestao import placar_base
    placar_base.iniciar(pool)


@api.get("/contratos")
async def contratos_do_placar(pedido: Request, periodo: str = "7d", escritorio: str | None = None,
                              produto: str | None = None, origem: str | None = None, sistema: str = "todos",
                              atendimento: str | None = None, visao: str = "tudo",
                              ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """11/12 (dono): a lista por trás do cartão "Contratos assinados" do topo, com os mesmos filtros e a mesma regra
    (_lead_sql): cada lead, quando assinou, por que conta e, se a equipe entrou, em que etapa o humano assumiu."""
    periodo, escritorio, produto, origem, sistema, atendimento = _conferir_filtros(
        periodo, escritorio, produto, origem, sistema, atendimento)
    fp = _filtro_produto(produto, origem, sistema, atendimento)
    from app.gestao import placar_base
    b = placar_base.base()
    if b.pronto:            # 18/12: da base em memória (os mesmos números do cartão)
        return {"contratos": contratos_da_base(b, periodo, escritorio, produto, origem, sistema, atendimento,
                                               visao=visao if visao in calc.VISOES else "tudo")}
    return {"contratos": await listar_contratos(_repo(pedido).pool, periodo, escritorio, fp)}


def contratos_da_base(base: Any, periodo: str, escritorio: str | None, produto: str | None, origem: str | None,
                      sistema: str | None, atendimento: str | None, agora: datetime | None = None,
                      visao: str = "tudo") -> list[dict[str, Any]]:
    """Os contratos que o cartão contou, na mesma visão."""
    from app.gestao.placar_base import motivo_do_contrato
    from app.gestao.rotas_equipe_ia import NOMES_ETAPA
    inicio, fim = _limites(periodo, agora or datetime.now(_BRASILIA))
    nomes = {e["id"]: e["nome"] for e in base.escritorios}
    linhas = sorted((r for r in calc.indice(base).desde(inicio, escritorio)
                     if r["assinado_em"] is not None and calc.passa(r, produto, origem, sistema, atendimento)
                     and (calc.contar_lead(r, base.analise.get(r["id"]), inicio, fim, visao) or {}).get("assinados")),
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
# lotes e atualizada a cada minuto só com os leads que mexeram. 20/12: as contas ficam em app/gestao/placar_calculo.py.
async def calcular_placar(pool: Any, periodo: str, escritorio: str | None,
                          agora: datetime | None = None, produto: str | None = None,
                          origem: str | None = None, sistema: str | None = None,
                          atendimento: str | None = None, base: Any = None, visao: str = "tudo") -> dict[str, Any]:
    """Placar de um período e filtros. Sem `base`, lê uma base nova inteira (testes e uso avulso)."""
    from app.gestao.placar_base import BasePlacar
    if base is None:
        base = await BasePlacar().carregar(pool)
    return calcular_da_base(base, periodo, escritorio, agora, produto, origem, sistema, atendimento, visao)


def _com_taxas(c: dict[str, int]) -> dict[str, Any]:
    """As contas de um grupo com as % que a tela mostra."""
    return {**c, "conversao": _pct(c["assinados"], c["leads"]), "eficiencia": _pct(c["avancaram"], c["leads"]),
            "taxa_assinatura": _pct(c["gerados_assinados"], c["gerados"]),
            "so_primeira_pct": _pct(c["so_primeira"], c["atendidos"])}


def calcular_da_base(base: Any, periodo: str, escritorio: str | None, agora: datetime | None = None,
                     produto: str | None = None, origem: str | None = None, sistema: str | None = None,
                     atendimento: str | None = None, visao: str = "tudo") -> dict[str, Any]:
    agora = agora or datetime.now(_BRASILIA)
    inicio, fim = _limites(periodo, agora)
    contra = calc.comparar_com(periodo, agora)
    cotacao = base.cotacao or COTACAO_PADRAO
    nomes = {e["id"]: e["nome"] for e in base.escritorios}
    ind = calc.indice(base)

    def aceita(r: Any) -> bool:
        return calc.passa(r, produto, origem, sistema, atendimento)

    def aceito(lead: str) -> bool:
        r = base.leads.get(lead)
        return r is not None and (not escritorio or r["esc"] == escritorio) and aceita(r)

    # ---- uma passada só: cada lead entra nos totais, no escritório dele, no produto e no par produto+escritório
    tudo = calc.zerado()
    por_esc: dict[str, dict[str, int]] = {}
    por_prod: dict[str, dict[str, int]] = {}
    por_par: dict[tuple[str, str], dict[str, int]] = {}
    etapas = dict.fromkeys((e for e, _n in calc.ETAPAS), 0)
    movimentaram = 0
    for r in ind.desde(inicio, escritorio):
        if not aceita(r):
            continue
        c = calc.contar_lead(r, base.analise.get(r["id"]), inicio, fim, visao, agora=agora)
        if c is None:
            continue
        for grupo in (tudo, por_esc.setdefault(r["esc"], calc.zerado()), por_prod.setdefault(r["produto"], calc.zerado()),
                      por_par.setdefault((r["produto"], r["esc"]), calc.zerado())):
            calc.somar(grupo, c)
        if c["leads"]:
            etapas[calc.etapa_agora(r)] += 1
        movimentaram += bool(c["assinados"] or c["desq"] or c["gerados"] or c["foram_closer"] or c["foram_contrato"])

    # ---- o mesmo período antes (para as setas), visto como estava no mesmo ponto
    antes = calc.zerado()
    antes_esc: dict[str, dict[str, int]] = {}
    if contra:
        a_ini, a_fim, volta, _nome = contra
        for r in ind.desde(a_ini, escritorio):
            if aceita(r) and (c := calc.contar_lead(r, base.analise.get(r["id"]), a_ini, a_fim, visao, agora - volta)):
                calc.somar(antes, c)
                calc.somar(antes_esc.setdefault(r["esc"], calc.zerado()), c)

    custo, tokens = _custo_por(ind, inicio, min(fim, agora + timedelta(seconds=1)), aceito)
    usd = round(sum(custo.values()), 4)
    erros = calc.resumo_dos_erros(base, inicio, fim, aceito)
    erros_antes = calc.resumo_dos_erros(base, contra[0], contra[1], aceito) if contra else None
    defeitos, com_defeito = _suspeitas(base, ind, inicio, fim, escritorio, aceita, nomes)

    k_atual = _com_taxas(tudo)
    k_atual.update({
        "desqualificados": tudo["desq"], "movimentaram": movimentaram,
        "sem_erro_pct": erros["sem_erro_pct"], "lidas": erros["lidas"], "com_erro": erros["com_erro"],
        "com_defeito": com_defeito, "custo_usd": usd, "custo_brl": round(usd * cotacao, 2), "tokens": tokens,
        "custo_por_lead_brl": round(usd * cotacao / tudo["novos"], 2) if tudo["novos"] else None,
        "custo_por_contrato_brl": round(usd * cotacao / tudo["assinados"], 2) if tudo["assinados"] else None})
    k_antes = None
    if contra:
        k_antes = {**_com_taxas(antes), "desqualificados": antes["desq"],
                   "sem_erro_pct": erros_antes["sem_erro_pct"] if erros_antes and erros_antes["lidas"] >= 10 else None,
                   # o custo é guardado por dia: só compara período que já fechou (com hoje no meio, o dia inteiro de antes
                   # dividido pelos leads da manhã daria uma queda que não existe)
                   "custo_por_lead_brl": (round(sum(_custo_por(ind, contra[0], contra[1], aceito)[0].values()) * cotacao / antes["novos"], 2)
                                          if antes["novos"] and fim <= agora else None)}
    variacoes = ({c: calc.variacao(k_atual[c], k_antes[c]) for c in
                  ("leads", "assinados", "desqualificados", "conversao", "eficiencia", "gerados", "so_primeira_pct",
                   "sem_erro_pct", "conversas")} if k_antes else {})

    # ---- por escritório e por produto
    erros_esc: dict[str, int] = {}
    com_erro: set[str] = set()
    for e in base.erros:
        if inicio <= e["em"] < fim:
            if e["gravidade"] != "leve":
                com_erro.add(e["lead"])
            if e["gravidade"] == "grave" and not e["resolvido"] and aceito(e["lead"]):
                erros_esc[e["esc"]] = erros_esc.get(e["esc"], 0) + 1
    lidas_esc: dict[str, list[int]] = {}
    for lead in set(calc.auditadas_no_periodo(base, inicio, fim, aceito)) | {
            e["lead"] for e in base.erros if inicio <= e["em"] < fim and aceito(e["lead"])}:
        par = lidas_esc.setdefault(base.leads[lead]["esc"], [0, 0])
        par[0] += 1
        par[1] += lead in com_erro
    escritorios = []
    vazio = calc.zerado()
    # quem parou de receber lead não teria linha, mas o alerta de queda precisa dele
    sumiram = {k for k, c in antes_esc.items() if c["novos"] >= 10}
    for k in set(por_esc) | set(custo) | sumiram:
        c = _com_taxas(por_esc.get(k) or vazio)
        lidas, errados = lidas_esc.get(k, [0, 0])
        valor = custo.get(k, 0.0) * cotacao
        escritorios.append({"id": k, "nome": nomes.get(k, "?"), **c, "desqualificados": c["desq"],
                            "graves": erros_esc.get(k, 0), "lidas": lidas, "sem_erro_pct": _pct(lidas - errados, lidas),
                            "antes_leads": (antes_esc.get(k) or vazio)["novos"] if contra else None,
                            "custo_brl": round(valor, 2),
                            "custo_por_lead_brl": round(valor / c["novos"], 2) if c["novos"] else None})
    escritorios.sort(key=lambda e: (-e["assinados"], -e["leads"], -e["conversas"], e["nome"]))

    no_ar = {a["esc"] for a in base.agentes if a["modo"] == "producao"}
    agentes = [a for a in base.agentes if not escritorio or a["esc"] == escritorio]
    produtos = _montar_produtos(
        agentes, {"por_produto": [{"nome": n, **c} for n, c in por_prod.items()],
                  "por_esc_prod": [{"id": e, "nome": n, **c} for (n, e), c in por_par.items() if c["leads"] or c["assinados"]]},
        {n: c["conversas"] for n, c in por_prod.items()}, nomes)
    produtos.sort(key=lambda x: (-x["assinados"], -x["leads"], -x["agentes_no_ar"], x["nome"]))
    opcoes_produtos = sorted({p["nome"] for p in produtos} | ({produto} if produto else set()))

    series = _series(base, ind, escritorio, (produto, origem, sistema, atendimento), aceita, agora, cotacao, nomes)
    compara_erros = bool(erros_antes and erros_antes["lidas"] >= 30 and erros["lidas"] >= 30)
    return {
        "opcoes_escritorios": [{"id": r["id"], "nome": r["nome"], "tem_agente": r["tem_agente"]} for r in base.escritorios],
        "produtos": produtos, "opcoes_produtos": opcoes_produtos, "produto": produto,
        "sistema": sistema or "todos", "opcoes_sistema": list(SISTEMAS), "visao": visao,
        "periodo": {"codigo": periodo, "rotulo": calc.nome_do_periodo(periodo), "de": inicio.isoformat(), "ate": fim.isoformat()},
        "comparado_com": contra[3] if contra else None, "cotacao": cotacao,
        "kpis": k_atual, "anterior": k_antes, "variacoes": variacoes,
        "funil": [{"fase": f, "nome": n, "agora": etapas[f], "pct_total": _pct(etapas[f], tudo["leads"])}
                  for f, n in calc.ETAPAS if etapas[f] or f not in calc.SO_COM_ALGUEM],
        "movimento": {"closer": tudo["foram_closer"], "contratos": tudo["foram_contrato"], "gerados": tudo["gerados"],
                      "assinados": tudo["assinados"], "desqualificados": tudo["desq"]},
        "erros": erros, "defeitos": defeitos,
        "travas": _travas_do_periodo(base, inicio, fim, escritorio, aceito,
                                     bool(produto or origem or atendimento or (sistema or "todos") != "todos")),
        # agente pausado ou em teste não é assunto para conversa com o escritório (o Coelho, parado de propósito)
        "alertas": [] if escritorio else calc.alertas([e for e in escritorios if e["id"] in no_ar], antes_esc,
                                                      contra[3] if contra else None),
        "escritorios": [e for e in escritorios if e["leads"] or e["assinados"] or e["desq"] or e["conversas"] or e["custo_brl"]],
        **series,
        "vitorias": vitorias(k_atual, k_antes, series["semanas"], [
            {"nome": c["causa"], "conversas": c["erros"],
             "antes": next((x["erros"] for x in erros_antes["causas"] if x["causa"] == c["causa"]), None)}
            for c in erros["causas"]] if compara_erros else []),
        "aviso_defeitos": f"Lidas das mensagens dos últimos {MAX_DIAS_DEFEITOS} dias." if periodo == "total" else None,
    }


def _custo_por(ind: Any, de: datetime, ate: datetime, aceito: Any) -> tuple[dict[str, float], int]:
    """Custo (US$) por escritório e tokens no período, só das chamadas de leads que passam nos filtros."""
    dia_de = de.astimezone(_BRASILIA).date().isoformat()
    dia_ate = (ate - timedelta(seconds=1)).astimezone(_BRASILIA).date().isoformat()
    por_esc: dict[str, float] = {}
    tokens = 0
    for dia, linhas in ind.custo_por_dia.items():
        if dia_de <= dia <= dia_ate:
            for esc, lead, usd, tok in linhas:
                if aceito(lead):
                    por_esc[esc] = por_esc.get(esc, 0.0) + usd
                    tokens += tok
    return por_esc, tokens


def _suspeitas(base: Any, ind: Any, inicio: datetime, fim: datetime, escritorio: str | None, aceita: Any,
               nomes: dict[str, str]) -> tuple[list[dict[str, Any]], int]:
    """O detector automático (regra sobre o texto): SUSPEITAS para olhar, não erros confirmados (esses vêm da auditoria)."""
    por_tipo: dict[str, list[dict[str, Any]]] = {}
    resolvidos: dict[str, int] = {}
    leads: set[str] = set()
    for r in ind.desde(inicio, escritorio):
        a = base.analise.get(r["id"])
        if not a or not (a["ocorrencias"] or a["erros"]) or not aceita(r):
            continue
        achados: dict[str, tuple[str, datetime]] = {}
        for codigo, em, trecho in [*a["ocorrencias"], *(("erro_no_turno", em, "") for em in a["erros"])]:
            if em and inicio <= em < fim:
                achados.setdefault(codigo, (trecho, em))
        for codigo, (trecho, em) in achados.items():
            if (r["id"], codigo) in base.resolvidos:
                resolvidos[codigo] = resolvidos.get(codigo, 0) + 1
                continue
            leads.add(r["id"])
            por_tipo.setdefault(codigo, []).append({
                "id_lead": r["id"], "id_escritorio": r["esc"], "trecho": trecho or "(sem texto)",
                "enviada_em": em.isoformat(), "escritorio": nomes.get(r["esc"], "")})
    lista = []
    for codigo, (nome, explicacao) in DEFEITOS.items():
        ex = sorted(por_tipo.get(codigo, []), key=lambda x: x["enviada_em"], reverse=True)
        lista.append({"codigo": codigo, "nome": nome, "explicacao": explicacao, "conversas": len(ex),
                      "resolvidos": resolvidos.get(codigo, 0), "exemplos": ex[:MAX_EXEMPLOS]})
    return sorted(lista, key=lambda d: -d["conversas"]), len(leads)


def _travas_do_periodo(base: Any, inicio: datetime, fim: datetime, escritorio: str | None, aceito: Any,
                       filtra_lead: bool) -> list[dict[str, Any]]:
    """O que o motor barrou antes de chegar ao lead. 20/12: lia uma lista de nomes antigos que o motor quase não usa
    mais; agora lê as travas de verdade (trava_*, barreira_*, *_barrada...)."""
    from app.gestao.rastro import titulo_do_evento
    contagem: dict[str, int] = {}
    for t in base.travas:
        if (inicio <= t["em"] < fim and (not escritorio or t["esc"] == escritorio)
                and (not filtra_lead or (t["lead"] and aceito(t["lead"])))):
            contagem[t["tipo"]] = contagem.get(t["tipo"], 0) + 1
    nome = lambda k: NOMES_TRAVA.get(k) or TITULOS_EXTRA.get(k) or titulo_do_evento(k).replace("Trava: ", "").capitalize()  # noqa: E731
    return sorted(({"tipo": k, "nome": nome(k), "vezes": v} for k, v in contagem.items()), key=lambda x: -x["vezes"])


def _series(base: Any, ind: Any, escritorio: str | None, filtros: tuple, aceita: Any, agora: datetime, cotacao: float,
            nomes: dict[str, str]) -> dict[str, Any]:
    """Dia a dia, 8 semanas e antes x depois: não mudam com o período nem com a visão; guardados por filtro no índice."""
    chave = (escritorio, filtros, agora.astimezone(_BRASILIA).date())
    if chave not in ind.series:
        sem_inicio = calc.segunda(agora) - timedelta(weeks=SEMANAS - 1)
        linhas = [r for r in ind.desde(sem_inicio, escritorio) if aceita(r)]
        if len(ind.series) > 400:
            ind.series.clear()
        ind.series[chave] = {"dias": calc.serie_de_dias(base, linhas, agora),
                             "semanas": _semanas_da_base(base, ind, linhas, sem_inicio, cotacao, aceita, escritorio),
                             "antes_depois": _antes_depois_da_base(base, linhas, escritorio, agora, nomes)}
    return ind.series[chave]


# ------------------------------------------------------------------ janelas que abrem do Placar (20/12)
LISTA_MAX = 400


def _do_filtro(base: Any, periodo: str, escritorio: str | None, produto: str | None, origem: str | None,
               sistema: str | None, atendimento: str | None, agora: datetime) -> tuple[Any, ...]:
    inicio, fim = _limites(periodo, agora)
    linhas = [r for r in calc.indice(base).desde(inicio, escritorio) if calc.passa(r, produto, origem, sistema, atendimento)]
    return inicio, fim, linhas, {e["id"]: e["nome"] for e in base.escritorios}


def primeira_mensagem(base: Any, periodo: str, escritorio: str | None, produto: str | None = None, origem: str | None = None,
                      sistema: str | None = None, atendimento: str | None = None, agora: datetime | None = None,
                      visao: str = "tudo") -> dict[str, Any]:
    """Leads novos que a IA respondeu: quantos mandaram só a 1ª mensagem, quantos pararam em até 3 e quantos seguiram;
    por escritório, por mensagem de chegada e a lista. "No prazo" = a IA respondeu há menos de 24 h (ainda pode voltar)."""
    agora = agora or datetime.now(_BRASILIA)
    inicio, fim, linhas, nomes = _do_filtro(base, periodo, escritorio, produto, origem, sistema, atendimento, agora)
    tot: dict[str, Any] = {"leads": 0, "so_primeira": 0, "ate_tres": 0, "seguiram": 0, "no_prazo": 0, "sdr": 0}
    zeros = dict(tot)
    escs: dict[str, dict[str, Any]] = {}
    origens = {True: [0, 0], False: [0, 0]}
    chegadas: dict[str, list[int]] = {}
    nome_etapa = dict(calc.ETAPAS)
    lista = []
    for r in linhas:
        a = base.analise.get(r["id"])
        if not (calc.contar_lead(r, a, inicio, fim, visao) or {}).get("atendidos"):
            continue
        respostas = calc.respostas(a)
        e = escs.setdefault(r["esc"], {"id": r["esc"], "nome": nomes.get(r["esc"], "?"), **zeros})
        faixa = "so_primeira" if respostas == 0 else "ate_tres" if respostas <= 2 else "seguiram"
        recente = faixa == "so_primeira" and a["ia_em"][0] > agora - timedelta(hours=24)
        etapa = calc.etapa_agora(r)
        for g in (tot, e):
            g["leads"] += 1
            g[faixa] += 1
            g["no_prazo"] += recente
            g["sdr"] += etapa == "sdr"
        for par in (origens[bool(r["anuncio"])], chegadas.setdefault(a["abertura"][:90] or "(áudio ou mídia)", [0, 0])):
            par[0] += 1
            par[1] += faixa == "so_primeira"
        if faixa != "seguiram":
            lista.append({"id": r["id"], "nome": r["nome"], "escritorio": nomes.get(r["esc"], "?"), "produto": r["produto"],
                          "chegou_em": r["criado_em"].isoformat(), "faixa": faixa, "no_prazo": recente,
                          "abertura": a["abertura"], "etapa": nome_etapa[etapa]})
    for g in (tot, *escs.values()):
        g["so_primeira_pct"], g["ate_tres_pct"] = _pct(g["so_primeira"], g["leads"]), _pct(g["ate_tres"], g["leads"])
        g["sdr_pct"] = _pct(g["sdr"], g["leads"])
    lista.sort(key=lambda x: x["chegou_em"], reverse=True)
    return {**tot, "periodo": calc.nome_do_periodo(periodo),
            "escritorios": sorted(escs.values(), key=lambda e: (-e["so_primeira"], -e["leads"])),
            "por_origem": [{"nome": "Leads de anúncio" if k else "Sem anúncio gravado", "leads": v[0], "so_primeira": v[1],
                            "pct": _pct(v[1], v[0])} for k, v in origens.items() if v[0]],
            "chegadas": [{"texto": t, "leads": n, "so_primeira": s, "pct": _pct(s, n)}
                         for t, (n, s) in sorted(chegadas.items(), key=lambda kv: -kv[1][0])[:8] if n >= 3],
            "lista": lista[:LISTA_MAX], "lista_total": len(lista)}


def assinaturas(base: Any, periodo: str, escritorio: str | None, produto: str | None = None, origem: str | None = None,
                sistema: str | None = None, atendimento: str | None = None, agora: datetime | None = None,
                visao: str = "tudo") -> dict[str, Any]:
    """Contratos gerados no período (link de assinatura mandado): quantos assinaram, por escritório, e quem falta."""
    agora = agora or datetime.now(_BRASILIA)
    inicio, fim, linhas, nomes = _do_filtro(base, periodo, escritorio, produto, origem, sistema, atendimento, agora)
    tot: dict[str, Any] = {"gerados": 0, "assinados": 0, "esperando": 0, "desistiram": 0}
    zeros = dict(tot)
    escs: dict[str, dict[str, Any]] = {}
    lista = []
    for r in linhas:
        if not (calc.contar_lead(r, base.analise.get(r["id"]), inicio, fim, visao) or {}).get("gerados"):
            continue
        e = escs.setdefault(r["esc"], {"id": r["esc"], "nome": nomes.get(r["esc"], "?"), **zeros, "mais_antigo": 0})
        faixa = "assinados" if r["assinado_em"] is not None else "desistiram" if r["desq"] or r["nao_assinou"] else "esperando"
        dias = (agora - r["em_n4"]).days
        for g in (tot, e):
            g["gerados"] += 1
            g[faixa] += 1
        if faixa == "esperando":
            e["mais_antigo"] = max(e["mais_antigo"], dias)
            lista.append({"id": r["id"], "nome": r["nome"], "escritorio": nomes.get(r["esc"], "?"), "produto": r["produto"],
                          "gerado_em": r["em_n4"].isoformat(), "dias": dias})
    for g in (tot, *escs.values()):
        g["taxa"] = _pct(g["assinados"], g["gerados"])
    lista.sort(key=lambda x: x["gerado_em"], reverse=True)
    return {**tot, "periodo": calc.nome_do_periodo(periodo),
            "escritorios": sorted(escs.values(), key=lambda e: (-e["esperando"], -e["gerados"])),
            "lista": lista[:LISTA_MAX], "lista_total": len(lista)}


def erros_da_ia(base: Any, periodo: str, escritorio: str | None, produto: str | None = None, origem: str | None = None,
                sistema: str | None = None, atendimento: str | None = None, agora: datetime | None = None,
                visao: str = "tudo") -> dict[str, Any]:
    """Cada erro confirmado na auditoria, com o que o lead disse, o que a IA disse, por que é erro e como corrigir."""
    inicio, fim = _limites(periodo, agora or datetime.now(_BRASILIA))
    nomes = {e["id"]: e["nome"] for e in base.escritorios}

    def aceito(lead: str) -> bool:
        r = base.leads.get(lead)
        return (r is not None and (not escritorio or r["esc"] == escritorio)
                and calc.passa(r, produto, origem, sistema, atendimento))
    campos = ("id", "lead", "causa", "gravidade", "lead_disse", "ia_disse", "por_que", "como_corrigir", "perdeu_lead", "resolvido")
    lista = [{**{k: e[k] for k in campos}, "em": e["em"].isoformat(), "nome": base.leads[e["lead"]]["nome"],
              "escritorio": nomes.get(e["esc"], "?"), "produto": base.leads[e["lead"]]["produto"]}
             for e in sorted(base.erros, key=lambda e: ("grave", "media", "leve").index(e["gravidade"]))   # grave primeiro, depois o mais novo
             if inicio <= e["em"] < fim and aceito(e["lead"])]
    return {**calc.resumo_dos_erros(base, inicio, fim, aceito), "periodo": calc.nome_do_periodo(periodo),
            "lista": lista[:1000], "lista_total": len(lista)}


JANELAS = {"primeira-mensagem": primeira_mensagem, "assinaturas": assinaturas, "erros": erros_da_ia}


@api.get("/janela/{qual}")
async def janela(qual: str, pedido: Request, periodo: str = "7d", escritorio: str | None = None, produto: str | None = None,
                 origem: str | None = None, sistema: str = "todos", atendimento: str | None = None, visao: str = "tudo",
                 ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """As janelas do Placar, com os mesmos filtros da tela: só a 1ª mensagem, gerados x assinados e erros da IA."""
    from app.gestao import placar_base
    import asyncio
    if qual not in JANELAS:
        raise HTTPException(404, "Janela desconhecida.")
    if visao not in calc.VISOES:
        raise HTTPException(400, "Visão inválida.")
    filtros = _conferir_filtros(periodo, escritorio, produto, origem, sistema, atendimento)
    b = placar_base.base()
    if not b.pronto:
        placar_base.iniciar(_repo(pedido).pool)
        return {"preparando": True, "progresso": b.progresso or "começando"}
    return await asyncio.to_thread(JANELAS[qual], b, *filtros, visao=visao)


class ErroResolvido(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)
    resolvido: bool = True


@api.post("/erros/resolver")
async def resolver_erros(dados: ErroResolvido, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Marca o erro da auditoria como corrigido (ou reabre). Ele continua na conta do período em que aconteceu."""
    from app.gestao import placar_base
    ids = sorted({x for x in dados.ids if UUID.fullmatch(x)})
    if not ids:
        raise HTTPException(400, "Nenhum erro válido.")
    await _repo(pedido).pool.execute(
        """update agentesia_eventos set resolvido_em = case when $2 then now() end, resolvido_por = case when $2 then $3::uuid end
            where id = any($1::uuid[]) and tipo = $4""", ids, dados.resolvido, ctx.id_usuario, placar_base.TIPO_ERRO_AUDITADO)
    for e in placar_base.base().erros:
        if e["id"] in ids:
            e["resolvido"] = dados.resolvido
    _CACHE.clear()
    return {"ok": True}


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


def _montar_produtos(ag_linhas: list[Any], atual: dict[str, Any], por_prod_conv: dict[str, int],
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
        conv = por_prod_conv.get(nome_p, 0)
        leads_p, assin_p = int(lp.get("leads") or 0), int(lp.get("assinados") or 0)
        lista: dict[str, dict[str, Any]] = {}
        for a in ags:
            item = lista.setdefault(a["esc"], {"id": a["esc"], "nome": nomes.get(a["esc"], "?"), "agentes": [], "leads": 0, "assinados": 0})
            item["agentes"].append({"nome": a["agente"] or "Agente", "no_ar": a["modo"] == "producao"})
        for id_esc, r in esc_prod.get(nome_p, {}).items():
            item = lista.setdefault(id_esc, {"id": id_esc, "nome": nomes.get(id_esc, "?"), "agentes": [], "leads": 0, "assinados": 0})
            item["leads"], item["assinados"] = int(r["leads"]), int(r["assinados"])
            item["assinados_antes"] = int(r["assinados_antes"])
        escs = sorted(lista.values(), key=lambda e: (-e["assinados"], -e["leads"], -sum(a["no_ar"] for a in e["agentes"]), e["nome"].lower()))
        produtos.append({"nome": nome_p, "visual": visual.get(nome_p),
                         "agentes_no_ar": sum(1 for a in ags if a["modo"] == "producao"),
                         "agentes_em_teste": sum(1 for a in ags if a["modo"] != "producao"),
                         "escritorios": len({a["esc"] for a in ags}), "lista_escritorios": escs,
                         "leads": leads_p, "assinados": assin_p,
                         "desqualificados": int(lp.get("desq") or 0), "conversao": _pct(assin_p, leads_p),
                         "conversas": conv, "so_primeira_pct": _pct(int(lp.get("so_primeira") or 0), int(lp.get("atendidos") or 0))})
    return produtos


def _semanas_da_base(base: Any, ind: Any, linhas: list[Any], sem_inicio: datetime, cotacao: float, aceita: Any,
                     escritorio: str | None) -> list[dict[str, Any]]:
    """As últimas 8 semanas (segunda a domingo): leads que entraram, contratos gerados e assinados na semana (a mesma
    regra do cartão), conversas, % sem erro na auditoria (com 30 conversas lidas ou mais) e custo."""
    semanas: list[dict[str, Any]] = [
        {"de": sem_inicio + timedelta(weeks=i), "ate": sem_inicio + timedelta(weeks=i + 1), "leads": 0, "assinados": 0,
         "gerados": 0, "conversas": 0} for i in range(SEMANAS)]

    def pos(em: datetime | None) -> int | None:
        i = (em - sem_inicio).days // 7 if em is not None and em >= sem_inicio else None
        return i if i is not None and i < SEMANAS else None
    for r in linhas:
        for campo, conta in (("criado_em", "leads"), ("assinado_em", "assinados"), ("em_n4", "gerados")):
            if (i := pos(r[campo])) is not None:
                semanas[i][conta] += 1
        a = base.analise.get(r["id"])
        for i in {pos(em) for em in a["ia_em"]} if a else ():
            if i is not None:
                semanas[i]["conversas"] += 1

    def aceito(lead: str) -> bool:
        r = base.leads.get(lead)
        return r is not None and (not escritorio or r["esc"] == escritorio) and aceita(r)
    saida = []
    for i, s in enumerate(semanas):
        usd = sum(_custo_por(ind, s["de"], s["ate"], aceito)[0].values())
        erros = calc.resumo_dos_erros(base, s["de"], s["ate"], aceito)
        saida.append({"semana": s["de"].date().isoformat(), "rotulo": s["de"].strftime("%d/%m"), "atual": i == SEMANAS - 1,
                      "leads": s["leads"], "assinados": s["assinados"], "gerados": s["gerados"], "conversas": s["conversas"],
                      "conversao": _pct(s["assinados"], s["leads"]), "lidas": erros["lidas"],
                      "sem_erro_pct": erros["sem_erro_pct"] if erros["lidas"] >= 30 else None,
                      "custo_brl": round(usd * cotacao, 2),
                      "custo_por_lead_brl": round(usd * cotacao / s["leads"], 2) if s["leads"] else None})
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
        if k["sem_erro_pct"] is not None and antes["sem_erro_pct"] is not None \
                and k["sem_erro_pct"] > antes["sem_erro_pct"]:
            v.append({"tipo": "qualidade", "texto": f"Conversas sem erro da IA subiram de {antes['sem_erro_pct']:.0f}% "
                                                    f"para {k['sem_erro_pct']:.0f}%."})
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
    if len(semanas) >= 2 and semanas[-1]["assinados"] > max(s["assinados"] for s in semanas[:-1]):
        v.append({"tipo": "recorde", "texto": f"Semana com mais contratos assinados: {semanas[-1]['assinados']}."})
    return v[:8]


# ---------------------------------------------------------------- supervisor das trocas (dono, 20/12)
@api.get("/supervisor")
async def placar_supervisor(pedido: Request, escritorio: str | None = None, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Tudo o que o supervisor julgou (app/supervisor.py): em silêncio até a 30ª troca, depois decidindo. Desde o início."""
    from app import supervisor
    if escritorio and not UUID.fullmatch(escritorio):
        raise HTTPException(400, "Escritório inválido.")
    pool = _repo(pedido).pool
    linhas = await pool.fetch(
        """select e.criado_em, e.id_lead::text as id_lead, e.detalhe, es.id::text as id_escritorio, es.nome as escritorio,
                  coalesce(c.nome, '') as nome
           from agentesia_eventos e join agentesia_escritorios es on es.id = e.id_escritorio
           left join agentesia_leads l on l.id = e.id_lead left join agentesia_contatos c on c.id = l.id_contato
           where e.tipo = $1 and ($2::uuid is null or e.id_escritorio = $2::uuid)
           order by e.criado_em desc limit 5000""", supervisor.EVENTO, escritorio)
    total_geral = await supervisor.julgadas(pool)
    ativo = await supervisor.ativo(pool)
    itens = []
    for r in linhas:
        d = r["detalhe"] if isinstance(r["detalhe"], dict) else json.loads(r["detalhe"] or "{}")
        itens.append({**{k: d.get(k, "") for k in ("veredito", "de", "para", "modo", "agiu", "explicacao", "prova", "pergunta")},
                      "custo_usd": float(d.get("custo_usd") or 0), "quando": r["criado_em"].astimezone(_BRASILIA).isoformat(),
                      "id_lead": r["id_lead"], "nome": r["nome"], "escritorio": r["escritorio"], "id_escritorio": r["id_escritorio"]})

    def contar(lista: list[dict[str, Any]]) -> dict[str, int]:
        return {v: sum(1 for x in lista if x["veredito"] == v) for v in ("certa", "errada", "duvida")}
    grupos: dict[tuple[str, str], list[dict[str, Any]]] = {}
    por_esc: dict[str, list[dict[str, Any]]] = {}
    for x in itens:
        grupos.setdefault((x["de"], x["para"]), []).append(x)
        por_esc.setdefault(x["id_escritorio"], []).append(x)
    return {
        "modo": supervisor.modo(), "ativo": ativo, "ligar_depois_de": supervisor.LIGAR_DEPOIS_DE, "julgadas_geral": total_geral,
        "faltam": max(0, supervisor.LIGAR_DEPOIS_DE - total_geral), "julgadas": len(itens), **contar(itens),
        "refez": sum(1 for x in itens if x["agiu"] == "refez"), "segurou": sum(1 for x in itens if x["agiu"] == "segurou"),
        "custo_usd": round(sum(x["custo_usd"] for x in itens), 4),
        "trocas": sorted(({"de": de, "para": para, "n": len(v), **contar(v)} for (de, para), v in grupos.items()),
                         key=lambda t: -t["n"]),
        "escritorios": sorted(({"id": k, "nome": v[0]["escritorio"], "n": len(v), **contar(v)} for k, v in por_esc.items()),
                              key=lambda t: (-t["errada"], -t["n"])),
        "discordou": [x for x in itens if x["veredito"] != "certa"][:60],
    }
