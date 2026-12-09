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
from app.gestao.cache_curto import CacheCurto
from app.gestao.leads_de_teste import chamada_que_conta, lead_de_teste
from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_execucoes import TRAVAS, TITULOS_EXTRA
from app.gestao.rotas_relatorios import _AGREGADOS_FUNIL, _BRASILIA, _TOTAIS, _funil, _lead_sql, _lista, _pct, _um

api = APIRouter(prefix="/api/admin/placar")

UUID = re.compile(r"[0-9a-fA-F-]{36}")
PERIODOS = {"hoje": "Hoje", "ontem": "Ontem", "3d": "3 dias", "7d": "7 dias", "30d": "30 dias", "total": "Total"}
SEMANAS = 8
MAX_DIAS_DEFEITOS = 90          # as mensagens lidas para achar defeitos vão no máximo até 90 dias atrás
_CACHE = CacheCurto(120.0, maximo=60)

# ------------------------------------------------------------------ defeitos (regra sobre o texto da IA)
DEFEITOS = {
    "pergunta_repetida": ("Pergunta repetida", "A IA fez de novo uma pergunta que já tinha feito na conversa."),
    "fala_de_robo": ("Fala de robô", "Abriu a mensagem com \"Entendi\", \"Anotado\", \"Anotei\", \"Certo,\" ou "
                                    "\"Obrigada por compartilhar\"."),
    "baloes_demais": ("Mensagens demais seguidas", "6 ou mais mensagens da IA em sequência, sem o lead responder."),
    "acento_quebrado": ("Acento quebrado", "Texto com caractere estragado (ex.: \"rE1pidas\", \"Ã§\")."),
    "envio_falhou": ("Mensagem não chegou", "Uma mensagem da IA falhou no envio pelo WhatsApp."),
    "erro_no_turno": ("Erro na resposta", "A IA deu erro ao responder (o lead pode ter ficado sem resposta)."),
}
_ROBO = re.compile(r"^\s*(entendi|anotado|anotei|certo\s*,|obrigad[ao] por (compartilhar|me contar))", re.I)
_ACENTO = re.compile(r"[a-z][A-F][0-9][a-z]|Ã[\u0080-¿§£©¡³ª]")
BALOES_SEGUIDOS = 6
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
    return curta in longa or SequenceMatcher(None, a, b).ratio() >= 0.9


def defeitos_da_conversa(msgs: list[dict[str, Any]]) -> dict[str, str]:
    """Defeitos de uma conversa a partir das mensagens em ordem ({autor, texto, situacao_envio}).

    Devolve {codigo: trecho de exemplo}. Só olha o que a IA mandou; o erro de turno entra por fora.
    """
    achados: dict[str, str] = {}
    perguntas: list[str] = []
    lead_falou_depois = False
    seguidas = 0
    for m in msgs:
        if m.get("autor") == "lead":
            lead_falou_depois = True
            seguidas = 0
            continue
        if m.get("autor") != "ia":
            seguidas = 0
            continue
        texto = m.get("texto") or ""
        seguidas += 1
        if seguidas >= BALOES_SEGUIDOS:
            achados.setdefault("baloes_demais", texto[:160])
        if m.get("situacao_envio") == "falhou":
            achados.setdefault("envio_falhou", texto[:160] or "(mídia)")
        if _ROBO.match(texto):
            achados.setdefault("fala_de_robo", texto[:160])
        if _ACENTO.search(texto):
            achados.setdefault("acento_quebrado", texto[:160])
        p = _pergunta(texto)
        if p:
            if lead_falou_depois and any(_mesma_pergunta(p, q) for q in perguntas):
                achados.setdefault("pergunta_repetida", texto[:160])
            perguntas.append(p)
            lead_falou_depois = False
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


# ------------------------------------------------------------------ rota
@api.get("")
async def placar(pedido: Request, periodo: str = "7d", escritorio: str | None = None,
                 ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    if periodo not in PERIODOS:
        raise HTTPException(400, "Período inválido.")
    if escritorio and not UUID.fullmatch(escritorio):
        raise HTTPException(400, "Escritório inválido.")
    pool = _repo(pedido).pool
    return await _CACHE.obter((id(pedido.app), periodo, escritorio),
                              lambda: calcular_placar(pool, periodo, escritorio))


async def calcular_placar(pool: Any, periodo: str, escritorio: str | None,
                          agora: datetime | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(_BRASILIA)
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
        sql = _lead_sql(onde, ", l.id_escritorio as esc") + " select " + ",\n".join([
            _um(_TOTAIS) + " as totais",
            _lista("""select esc::text as id, count(*)::int as leads, count(*) filter (where assinado)::int as assinados,
                             count(*) filter (where desq)::int as desq from n group by 1""") + " as por_esc",
            _lista("""select count(*) filter (where k_gerado)::int as gerados from n""") + " as gerados",
        ])
        linha = dict(await pool.fetchrow(sql, *args))
        t = _j(linha["totais"], {})
        return {"t": t, "por_esc": _j(linha["por_esc"], []), "gerados": (_j(linha["gerados"], [{}]) or [{}])[0].get("gerados", 0)}

    atual = await totais(inicio, fim)
    antes = await totais(ant_inicio, ant_fim) if periodo != "total" else None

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
                                         and {chamada_que_conta()}
                                       group by 1""", *args)
        return {r["id"]: float(r["usd"]) for r in linhas} | {"_tokens": float(sum(r["tokens"] for r in linhas))}

    custo_atual = await custo(inicio, fim)
    custo_antes = await custo(ant_inicio, ant_fim) if antes else {}
    cotacao = await _cotacao(pool)

    # ---- conversas e defeitos (mensagens da IA e do lead, por lead)
    ler_desde = max(min(inicio, ant_inicio if antes else inicio, sem_inicio), agora - timedelta(days=MAX_DIAS_DEFEITOS))
    args = [ler_desde]
    filtro = ""
    if escritorio:
        args.append(escritorio)
        filtro = " and m.id_escritorio = $2::uuid"
    msgs = await pool.fetch(f"""select m.id_lead::text as lead, m.id_escritorio::text as esc, m.autor,
                                       left(coalesce(m.texto, ''), 400) as texto, m.situacao_envio, m.enviada_em
                                  from agentesia_mensagens m
                                  join agentesia_leads l on l.id = m.id_lead
                                 where m.enviada_em >= $1 and m.autor in ('lead', 'ia', 'humano'){filtro}
                                   and not {lead_de_teste('l')}
                                 order by m.id_lead, m.enviada_em""", *args)
    erros = await pool.fetch(f"""select t.id_lead::text as lead, t.iniciado_em as em from agentesia_turnos t
                                  where t.iniciado_em >= $1 and t.situacao = 'erro' and t.modo = 'producao'
                                  {filtro.replace('m.', 't.')}""", *args)
    travas = await pool.fetch(f"""select e.tipo, e.id_escritorio::text as esc, e.criado_em as em from agentesia_eventos e
                                   where e.criado_em >= $1 and e.tipo = any($%d::text[]){filtro.replace('m.', 'e.')}"""
                              % (len(args) + 1), *args, sorted(TRAVAS))

    # agrupa por (lead, janela): janela = semana (para a série) e período atual/anterior
    def janela_de(em: datetime) -> list[str]:
        nomes = []
        if inicio <= em < fim:
            nomes.append("atual")
        if antes and ant_inicio <= em < ant_fim:
            nomes.append("antes")
        if em >= sem_inicio:
            nomes.append("s" + _segunda(em).date().isoformat())
        return nomes

    por_janela: dict[tuple[str, str], list[dict[str, Any]]] = {}
    esc_do_lead: dict[str, str] = {}
    for m in msgs:
        esc_do_lead[m["lead"]] = m["esc"]
        for j in janela_de(m["enviada_em"]):
            por_janela.setdefault((m["lead"], j), []).append(dict(m))
    erro_janela: set[tuple[str, str]] = {(e["lead"], j) for e in erros for j in janela_de(e["em"])}
    resolvidos = await defeitos_resolvidos(pool)

    # janela -> {conversas, com_defeito (todos, para o % sem defeito), com_defeito_aberto, por_tipo (em aberto),
    #            resolvidos (por tipo), exemplos (em aberto), por_esc}
    resumo: dict[str, dict[str, Any]] = {}
    for (lead, j), lista in por_janela.items():
        if not any(x["autor"] == "ia" for x in lista):
            continue
        achados = defeitos_da_conversa(lista)
        if (lead, j) in erro_janela:
            achados.setdefault("erro_no_turno", "")
        r = resumo.setdefault(j, {"conversas": 0, "com_defeito": 0, "com_defeito_aberto": 0, "por_tipo": {},
                                  "resolvidos": {}, "exemplos": {}, "por_esc": {}})
        r["conversas"] += 1
        pe = r["por_esc"].setdefault(esc_do_lead[lead], [0, 0])
        pe[0] += 1
        if achados:
            r["com_defeito"] += 1
            pe[1] += 1
        abertos = {c: t for c, t in achados.items() if (lead, c) not in resolvidos}
        if abertos:
            r["com_defeito_aberto"] += 1
        for codigo in achados:
            if codigo not in abertos:
                r["resolvidos"][codigo] = r["resolvidos"].get(codigo, 0) + 1
        for codigo, trecho in abertos.items():
            r["por_tipo"][codigo] = r["por_tipo"].get(codigo, 0) + 1
            ex = r["exemplos"].setdefault(codigo, [])
            if len(ex) < MAX_EXEMPLOS:
                ex.append({"id_lead": lead, "id_escritorio": esc_do_lead[lead], "trecho": trecho or "(sem texto)"})

    def sem_defeito(j: str) -> float | None:
        r = resumo.get(j)
        return _pct(r["conversas"] - r["com_defeito"], r["conversas"]) if r and r["conversas"] else None

    # ---- nomes dos escritórios
    todos_esc = await pool.fetch("""select e.id::text as id, e.nome,
                                         exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id) as tem_agente
                                    from agentesia_escritorios e order by lower(e.nome)""")
    nomes = {r["id"]: r["nome"] for r in todos_esc}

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
    semanas = await _semanas(pool, escritorio, sem_inicio, agora, resumo, cotacao)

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

    antes_depois = await _antes_depois(pool, escritorio, agora, nomes)

    return {
        "opcoes_escritorios": [{"id": r["id"], "nome": r["nome"], "tem_agente": r["tem_agente"]} for r in todos_esc],
        "periodo": {"codigo": periodo, "rotulo": PERIODOS[periodo], "de": inicio.isoformat(), "ate": fim.isoformat()},
        "cotacao": cotacao,
        "kpis": k_atual, "anterior": k_antes, "variacoes": variacoes,
        "funil": _funil(atual["t"], int(atual["t"].get("leads") or 0)),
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


async def _semanas(pool: Any, escritorio: str | None, sem_inicio: datetime, agora: datetime,
                   resumo: dict[str, dict[str, Any]], cotacao: float) -> list[dict[str, Any]]:
    args: list[Any] = [sem_inicio]
    f_l = f_c = ""
    if escritorio:
        args.append(escritorio)
        f_l, f_c = " and l.id_escritorio = $2::uuid", " and id_escritorio = $2::uuid"
    onde = "l.criado_em >= $1" + f_l
    sql = _lead_sql(onde) + f""" select to_char(date_trunc('week', criado_em at time zone 'America/Sao_Paulo'), 'YYYY-MM-DD') as s,
                                 count(*)::int as leads, count(*) filter (where assinado)::int as assinados_safra
                                 from n group by 1"""
    leads = {r["s"]: r for r in await pool.fetch(sql, *args)}
    assin = {r["s"]: r["n"] for r in await pool.fetch(
        f"""select to_char(date_trunc('week', coalesce(k.assinado_em, k.concluido_em, k.atualizado_em) at time zone
                   'America/Sao_Paulo'), 'YYYY-MM-DD') as s, count(distinct k.id_lead)::int as n
              from agentesia_contratos k join agentesia_leads l on l.id = k.id_lead
             where k.situacao = 'assinado' and coalesce(k.assinado_em, k.concluido_em, k.atualizado_em) >= $1{f_l}
               and not {lead_de_teste('l')}
             group by 1""", *args)}
    custo = {r["s"]: float(r["usd"]) for r in await pool.fetch(
        f"""select to_char(date_trunc('week', criado_em at time zone 'America/Sao_Paulo'), 'YYYY-MM-DD') as s,
                   sum(custo_usd)::float8 as usd from agentesia_chamadas_ia where criado_em >= $1{f_c}
                   and {chamada_que_conta()} group by 1""",
        *args)}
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
               (select count(distinct k.id_lead) from agentesia_contratos k join agentesia_leads l on l.id = k.id_lead
                 where l.id_escritorio = v.id_escritorio and k.situacao = 'assinado' and not {lead_de_teste('l')}
                   and l.criado_em >= greatest(v.virada, now() - interval '30 days'))::int as depois_assinados
          from v{filtro}""", *args)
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
