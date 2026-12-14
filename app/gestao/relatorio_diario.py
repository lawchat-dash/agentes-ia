"""Relatório diário no grupo de WhatsApp do cliente (Superadmin > Relatório diário, pedido do dono 13/12).

A equipe LawChat liga uma instância da Z-API (o token fica no Vault), sincroniza os grupos, vincula um grupo a cada
escritório e escolhe a hora. Todo dia, nessa hora (Brasília), o servidor manda o resumo com as pequenas conquistas:
contratos fechados pela equipe + IA (a mesma regra do Placar e do Início), honorários projetados (contratos x ticket do
produto), leads novos, conversas atendidas pela IA, o acumulado do mês e a campanha campeã.

Antes do meio-dia o resumo é de ONTEM; do meio-dia em diante, de HOJE. O automático sai uma vez por escritório e dia
(índice único em agentesia_relatorio_envios); dia sem nenhum movimento não manda nada (pular_sem_movimento).
Nada sai sem a equipe ligar o envio do escritório; "Enviar teste agora" manda na hora para o grupo vinculado.

  GET  /api/admin/relatorio-diario                         instância, grupos, modelo e os escritórios com o vínculo
  PUT  /api/admin/relatorio-diario/zapi                    instância e token (testa a conexão)
  POST /api/admin/relatorio-diario/zapi/sincronizar        lê os grupos da instância
  PUT  /api/admin/relatorio-diario/modelo                  modelo padrão da mensagem e "pular dia sem movimento"
  PUT  /api/admin/relatorio-diario/escritorios/{id}        grupo, ligado, hora, tratamento e modelo próprio
  GET  /api/admin/relatorio-diario/escritorios/{id}/previa a mensagem de hoje (sem mandar)
  POST /api/admin/relatorio-diario/escritorios/{id}/enviar manda agora para o grupo vinculado (teste)
  GET  /api/admin/relatorio-diario/envios                  últimos envios
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any

import asyncpg
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.gestao.rotas import ADMIN, Contexto, _repo

log = logging.getLogger("agentesia.relatorio_diario")
api = APIRouter(prefix="/api/admin/relatorio-diario")

BRASILIA = timezone(timedelta(hours=-3))           # sem horário de verão desde 2019
ZAPI_URL = "https://api.z-api.io"
SEM_TABELA = "O relatório diário ainda não está no banco: aplique a migração db/migracoes/024_agentesia_relatorio_diario.sql."

MODELO_PADRAO = """{saudacao_emoji} *{saudacao}, {nome}!*
Olha como foi {periodo} ({data}) no *{escritorio}*:

✍️ *{contratos_texto}* pela equipe + IA
💰 *{honorarios}* em honorários projetados
🙋 *{leads_texto}* chegaram
💬 *{atendidos_texto}* pela IA
🏆 Campanha que mais trouxe resultado: *{campanha}*

📈 No mês já são *{contratos_mes_texto}* · *{honorarios_mes}* projetados

{conquista}

Seguimos juntos! 🚀
_Equipe LawChat_"""

VARIAVEIS = {
    "saudacao": "Bom dia / Boa tarde / Boa noite", "saudacao_emoji": "☀️ de manhã, 🌤️ à tarde, 🌙 à noite",
    "nome": "Tratamento do grupo (ex.: Dr. Rafael)", "escritorio": "Nome do escritório",
    "periodo": "ontem ou hoje", "data": "Data do resumo (13/12)",
    "contratos": "Contratos fechados no dia (número)", "contratos_texto": "6 contratos fechados",
    "honorarios": "Honorários projetados do dia (R$ 18,6 mil)", "leads": "Leads novos (número)",
    "leads_texto": "47 leads novos", "atendidos": "Conversas atendidas pela IA (número)",
    "atendidos_texto": "52 conversas atendidas", "contratos_mes": "Contratos no mês (número)",
    "contratos_mes_texto": "18 contratos", "honorarios_mes": "Honorários projetados no mês",
    "campanha": "Campanha que mais fechou (some se não houver)", "conquista": "A pequena conquista do dia (automática)",
}


# ------------------------------------------------------------------------------------------------ Z-API
HTTP_DE_TESTE: httpx.AsyncClient | None = None     # os testes trocam por um cliente com a Z-API simulada


class ErroZapi(Exception):
    pass


class ZApi:
    """Cliente mínimo da Z-API: status, grupos e envio de texto (developer.z-api.io)."""

    def __init__(self, instancia: str, token: str, client_token: str | None = None, http: httpx.AsyncClient | None = None) -> None:
        self.base = f"{ZAPI_URL}/instances/{instancia}/token/{token}/"
        self.headers = {"Client-Token": client_token} if client_token else {}
        self.http = http or HTTP_DE_TESTE

    async def _pedir(self, metodo: str, caminho: str, **kw: Any) -> Any:
        cliente = self.http or httpx.AsyncClient(timeout=20)
        try:
            resposta = await cliente.request(metodo, self.base + caminho, headers=self.headers, timeout=20, **kw)
        except httpx.HTTPError as erro:
            raise ErroZapi(f"a Z-API não respondeu ({type(erro).__name__})") from erro
        finally:
            if self.http is None:
                await cliente.aclose()
        if resposta.status_code >= 400:
            texto = resposta.text[:200]
            if "client-token" in texto.lower():
                raise ErroZapi("a conta da Z-API pede o Client-Token (Segurança > Token de segurança da conta)")
            raise ErroZapi(f"HTTP {resposta.status_code}: {texto}")
        try:
            return resposta.json()
        except ValueError:
            return None

    async def status(self) -> dict[str, Any]:
        dados = await self._pedir("GET", "status")
        return dados if isinstance(dados, dict) else {}

    async def grupos(self) -> list[dict[str, str]]:
        """Grupos da instância: /groups; se a versão não tiver, os chats que são grupo (/chats)."""
        achados: dict[str, str] = {}
        for caminho in ("groups?page=1&pageSize=1000", "chats?page=1&pageSize=1000"):
            try:
                dados = await self._pedir("GET", caminho)
            except ErroZapi:
                if caminho.startswith("chats") and not achados:
                    raise
                continue
            for c in dados if isinstance(dados, list) else []:
                if not isinstance(c, dict):
                    continue
                fone = str(c.get("phone") or c.get("id") or "")
                if not fone or not (c.get("isGroup") or fone.endswith("-group") or "-" in fone):
                    continue
                achados.setdefault(fone, str(c.get("name") or c.get("subject") or fone))
            if achados:
                break
        return sorted(({"id": k, "nome": v} for k, v in achados.items()), key=lambda g: g["nome"].lower())

    async def enviar_texto(self, destino: str, texto: str) -> dict[str, Any]:
        dados = await self._pedir("POST", "send-text", json={"phone": destino, "message": texto})
        if not isinstance(dados, dict) or not (dados.get("zaapId") or dados.get("messageId") or dados.get("id")):
            raise ErroZapi(f"a Z-API não confirmou o envio ({str(dados)[:150]})")
        return dados


async def _config(pool: Any) -> dict[str, Any]:
    try:
        linha = await pool.fetchrow("select * from agentesia_zapi where id = 1")
    except asyncpg.UndefinedTableError as erro:
        raise HTTPException(503, SEM_TABELA) from erro
    config = dict(linha) if linha else {}
    if isinstance(config.get("grupos"), str):
        config["grupos"] = json.loads(config["grupos"])
    return config


async def _cliente_zapi(repo: Any, config: dict[str, Any], http: httpx.AsyncClient | None = None) -> ZApi:
    if not config.get("id_instancia") or not config.get("id_segredo_token"):
        raise ErroZapi("conecte a instância da Z-API primeiro")
    token = await repo.ler_segredo(str(config["id_segredo_token"]))
    client = await repo.ler_segredo(str(config["id_segredo_client"])) if config.get("id_segredo_client") else None
    if not token:
        raise ErroZapi("o token da Z-API não está no cofre; conecte de novo")
    return ZApi(config["id_instancia"], token, client, http)


# ------------------------------------------------------------------------------------------------ números
def dia_do_resumo(agora: datetime, hora_envio: int) -> tuple[date, str]:
    """Antes do meio-dia: o resumo é de ontem. Do meio-dia em diante: de hoje."""
    hoje = agora.astimezone(BRASILIA).date()
    return (hoje - timedelta(days=1), "ontem") if hora_envio < 12 else (hoje, "hoje")


def _sql_numeros() -> str:
    from app.gestao.leads_de_teste import leads_de_teste_cte
    from app.gestao.metricas import _fechados
    from app.gestao.rotas_relatorios import CAMPANHA_SQL
    return ("with " + leads_de_teste_cte("l.id_escritorio = $1::uuid") + ",\nfech as materialized (" + _fechados() + "),\n"
            """ticket as (
                 select distinct on (pa.id_produto_biblioteca) pa.id_produto_biblioteca as id_produto,
                        coalesce(nullif(e.config->'ticket_medio_produtos'->>(pa.id_produto_biblioteca::text), '')::numeric,
                                 nullif(b.config_modelo->>'ticket_medio', '')::numeric, 0)::float8 as valor
                   from agentesia_produtos_ativados pa
                   join agentesia_biblioteca_produtos b on b.id = pa.id_produto_biblioteca
                   join agentesia_escritorios e on e.id = pa.id_escritorio
                  where pa.id_escritorio = $1::uuid
                  order by pa.id_produto_biblioteca, pa.criado_em desc),
               fech_valor as (
                 select f.id, f.quando, coalesce((select t.valor from agentesia_produtos_ativados pa join ticket t on t.id_produto = pa.id_produto_biblioteca
                                                   where pa.id_agente = f.id_agente and pa.id_escritorio = $1::uuid limit 1), 0) as valor
                   from fech f)
            select
              (select count(*) from fech_valor where quando >= $2 and quando < $3)::int as contratos,
              (select coalesce(sum(valor), 0) from fech_valor where quando >= $2 and quando < $3)::float8 as honorarios,
              (select count(*) from fech_valor where quando >= $4 and quando < $3)::int as contratos_mes,
              (select coalesce(sum(valor), 0) from fech_valor where quando >= $4 and quando < $3)::float8 as honorarios_mes,
              (select coalesce(max(n), 0) from (select count(*) as n from fech_valor where quando >= $4 and quando < $2
                  group by (quando at time zone 'America/Sao_Paulo')::date) d)::int as melhor_dia_antes,
              (select count(*) from agentesia_leads l where l.id_escritorio = $1::uuid and l.id not in (select id from fora)
                  and l.criado_em >= $2 and l.criado_em < $3)::int as leads,
              (select count(distinct m.id_lead) from agentesia_mensagens m where m.id_escritorio = $1::uuid and m.autor = 'ia'
                  and m.enviada_em >= $2 and m.enviada_em < $3 and m.id_lead not in (select id from fora))::int as atendidos,
              (select c from (select """ + CAMPANHA_SQL + """ as c, count(*) filter (where l.id in (select id from fech_valor where quando >= $2 and quando < $3)) as k,
                                     count(*) as n
                                from agentesia_leads l where l.id_escritorio = $1::uuid and l.id not in (select id from fora)
                                 and (l.criado_em >= $2 and l.criado_em < $3 or l.id in (select id from fech_valor where quando >= $2 and quando < $3))
                               group by 1) x where c <> '(sem campanha)' order by k desc, n desc limit 1) as campanha""")


async def numeros_do_dia(pool: Any, id_escritorio: str, dia: date) -> dict[str, Any]:
    inicio = datetime.combine(dia, dtime.min, tzinfo=BRASILIA)
    fim = inicio + timedelta(days=1)
    mes = datetime.combine(dia.replace(day=1), dtime.min, tzinfo=BRASILIA)
    linha = await pool.fetchrow(_sql_numeros(), id_escritorio, inicio, fim, mes)
    return {k: linha[k] for k in linha.keys()}


def dinheiro(valor: float) -> str:
    """R$ 18,6 mil / R$ 1,2 mi / R$ 950."""
    v = float(valor or 0)
    if v >= 1_000_000:
        return f"R$ {v / 1_000_000:.1f} mi".replace(".", ",")
    if v >= 10_000:
        return f"R$ {v / 1000:.1f} mil".replace(".", ",").replace(",0 mil", " mil")
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def conquista(n: dict[str, Any]) -> str:
    """A pequena conquista do dia: a maior que couber."""
    c, leads, atendidos = n["contratos"], n["leads"], n["atendidos"]
    if c and c > n["melhor_dia_antes"] and n["contratos_mes"] > c:
        return f"🏆 Melhor dia do mês em contratos! Parabéns para a equipe."
    if c and n["contratos_mes"] == c:
        return "🎉 Primeiros contratos do mês na conta. Que venham muitos!"
    if c >= 3:
        return f"🔥 {c} contratos num dia só. A equipe + IA está voando!"
    if c:
        return "🎉 Mais contrato na conta. Bora manter o ritmo!"
    if atendidos:
        return f"💪 A IA conversou com {_plural(atendidos, 'pessoa', 'pessoas')} enquanto a equipe cuidava do resto."
    if leads:
        return f"🌱 {_plural(leads, 'nova oportunidade chegou', 'novas oportunidades chegaram')}. Hoje é dia de fechar!"
    return ""


def montar_texto(modelo: str, valores: dict[str, str]) -> str:
    """Troca as {variáveis}. Linha com variável vazia sai inteira (ex.: sem campanha, sem conquista)."""
    linhas = []
    for linha in (modelo or MODELO_PADRAO).splitlines():
        nomes = re.findall(r"\{(\w+)\}", linha)
        if any(n in valores and not str(valores[n]).strip() for n in nomes):
            continue
        linhas.append(re.sub(r"\{(\w+)\}", lambda m: str(valores.get(m.group(1), m.group(0))), linha))
    texto = "\n".join(linhas)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def valores_da_mensagem(n: dict[str, Any], *, escritorio: str, tratamento: str | None, dia: date, periodo: str,
                        agora: datetime) -> dict[str, str]:
    hora = agora.astimezone(BRASILIA).hour
    saudacao, emoji = ("Bom dia", "☀️") if hora < 12 else ("Boa tarde", "🌤️") if hora < 18 else ("Boa noite", "🌙")
    return {
        "saudacao": saudacao, "saudacao_emoji": emoji, "nome": (tratamento or "").strip() or "equipe",
        "escritorio": escritorio, "periodo": periodo, "data": dia.strftime("%d/%m"),
        "contratos": str(n["contratos"]),
        "contratos_texto": _plural(n["contratos"], "contrato fechado", "contratos fechados") if n["contratos"] else "",
        "honorarios": dinheiro(n["honorarios"]) if n["honorarios"] else "",
        "leads": str(n["leads"]), "leads_texto": _plural(n["leads"], "lead novo", "leads novos") if n["leads"] else "",
        "atendidos": str(n["atendidos"]),
        "atendidos_texto": _plural(n["atendidos"], "conversa atendida", "conversas atendidas") if n["atendidos"] else "",
        "contratos_mes": str(n["contratos_mes"]),
        "contratos_mes_texto": _plural(n["contratos_mes"], "contrato", "contratos") if n["contratos_mes"] else "",
        "honorarios_mes": dinheiro(n["honorarios_mes"]) if n["honorarios_mes"] else "",
        "campanha": n.get("campanha") or "", "conquista": conquista(n),
    }


async def preparar(pool: Any, id_escritorio: str, *, agora: datetime | None = None, modelo: str | None = None) -> dict[str, Any]:
    """Mensagem do escritório para agora (sem mandar): texto, dia, período e os números."""
    agora = agora or datetime.now(timezone.utc)
    config = await _config(pool)
    vinculo = await pool.fetchrow("select * from agentesia_relatorio_grupos where id_escritorio = $1::uuid", id_escritorio) or {}
    escritorio = await pool.fetchrow("select nome from agentesia_escritorios where id = $1::uuid", id_escritorio)
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    hora = int(vinculo["hora"]) if vinculo else 8
    dia, periodo = dia_do_resumo(agora, hora)
    n = await numeros_do_dia(pool, id_escritorio, dia)
    valores = valores_da_mensagem(n, escritorio=escritorio["nome"], tratamento=vinculo.get("tratamento") if vinculo else None,
                                  dia=dia, periodo=periodo, agora=agora)
    texto = montar_texto(modelo or (vinculo.get("modelo") if vinculo else None) or config.get("modelo_padrao") or MODELO_PADRAO, valores)
    sem_movimento = not (n["contratos"] or n["leads"] or n["atendidos"])
    return {"texto": texto, "dia": dia.isoformat(), "periodo": periodo, "numeros": n, "sem_movimento": sem_movimento}


# ------------------------------------------------------------------------------------------------ envio diário
async def enviar_devidos(pool: Any, repo: Any, agora: datetime | None = None, http: httpx.AsyncClient | None = None) -> int:
    """Manda o resumo de cada escritório ligado cuja hora chegou e que ainda não recebeu o deste dia. Devolve quantos."""
    agora = agora or datetime.now(timezone.utc)
    local = agora.astimezone(BRASILIA)
    try:
        config = await _config(pool)
    except HTTPException:
        return 0
    if config.get("situacao") != "ok":
        return 0
    devidos = await pool.fetch(
        """select g.id_escritorio, g.id_grupo, g.hora from agentesia_relatorio_grupos g
             join agentesia_escritorios e on e.id = g.id_escritorio and e.situacao = 'ativo'
             join agentesia_carteiras ca on ca.id_escritorio = e.id and ca.id_plano is not null      -- só cliente com plano ativo
            where g.ativo and g.id_grupo is not null and g.hora <= $1""", local.hour)
    enviados = 0
    zapi: ZApi | None = None
    for d in devidos:
        id_esc = str(d["id_escritorio"])
        dia, _ = dia_do_resumo(agora, d["hora"])
        # Reserva o envio do dia antes de mandar: com dois servidores no ar, só um manda.
        id_envio = await pool.fetchval(
            """insert into agentesia_relatorio_envios (id_escritorio, dia, automatico, id_grupo) values ($1::uuid, $2, true, $3)
               on conflict (id_escritorio, dia) where automatico do nothing returning id""", id_esc, dia, d["id_grupo"])
        if not id_envio:
            continue
        try:
            msg = await preparar(pool, id_esc, agora=agora)
            if msg["sem_movimento"] and config.get("pular_sem_movimento", True):
                await pool.execute("update agentesia_relatorio_envios set situacao = 'pulado', numeros = $2::jsonb, erro = 'dia sem movimento' "
                                   "where id = $1", id_envio, json.dumps(msg["numeros"], default=str))
                continue
            zapi = zapi or await _cliente_zapi(repo, config, http)
            await zapi.enviar_texto(d["id_grupo"], msg["texto"])
            await pool.execute("update agentesia_relatorio_envios set situacao = 'enviado', texto = $2, numeros = $3::jsonb where id = $1",
                               id_envio, msg["texto"], json.dumps(msg["numeros"], default=str))
            enviados += 1
        except Exception as erro:                    # noqa: BLE001 — um escritório não trava os outros
            log.warning("relatório diário do escritório %s falhou: %s", id_esc, erro)
            await pool.execute("update agentesia_relatorio_envios set situacao = 'erro', erro = $2 where id = $1",
                               id_envio, str(erro)[:500])
    return enviados


class EnvioDiario:
    """Confere a cada minuto quem tem relatório para receber (a hora de cada escritório, horário de Brasília)."""

    def __init__(self, pool: Any, repo: Any, intervalo_s: float = 60.0) -> None:
        self.pool, self.repo, self.intervalo_s = pool, repo, intervalo_s
        self._parar = asyncio.Event()

    def parar(self) -> None:
        self._parar.set()

    async def rodar(self) -> None:
        while not self._parar.is_set():
            try:
                await enviar_devidos(self.pool, self.repo)
            except Exception:                        # noqa: BLE001 — tenta no próximo minuto
                log.exception("relatório diário: a rodada falhou")
            try:
                await asyncio.wait_for(self._parar.wait(), timeout=self.intervalo_s)
            except asyncio.TimeoutError:
                pass


# ------------------------------------------------------------------------------------------------ rotas
def _publico(config: dict[str, Any]) -> dict[str, Any]:
    return {"id_instancia": config.get("id_instancia"), "final_token": config.get("final_token"),
            "tem_client_token": bool(config.get("id_segredo_client")), "situacao": config.get("situacao") or "pendente",
            "erro": config.get("erro"), "testado_em": config.get("testado_em"),
            "grupos": config.get("grupos") or [], "grupos_em": config.get("grupos_em"),
            "modelo_padrao": config.get("modelo_padrao") or MODELO_PADRAO, "modelo_de_fabrica": MODELO_PADRAO,
            "pular_sem_movimento": config.get("pular_sem_movimento", True)}


@api.get("")
async def ver(pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    config = await _config(pool)
    escritorios = await pool.fetch(
        """select e.id, e.nome, e.situacao, pl.nome as plano, g.id_grupo, g.nome_grupo, coalesce(g.ativo, false) as ativo, coalesce(g.hora, 8) as hora,
                  g.tratamento, g.modelo,
                  (select row_to_json(x) from (select v.situacao, v.erro, v.criado_em, v.dia, v.automatico from agentesia_relatorio_envios v
                    where v.id_escritorio = e.id order by v.criado_em desc limit 1) x) as ultimo
             from agentesia_escritorios e
             join agentesia_carteiras ca on ca.id_escritorio = e.id and ca.id_plano is not null      -- só cliente com plano ativo (dono, 13/12)
             join agentesia_planos pl on pl.id = ca.id_plano
             left join agentesia_relatorio_grupos g on g.id_escritorio = e.id
            where e.situacao = 'ativo' order by coalesce(g.ativo, false) desc, e.nome""")
    return {**_publico(config), "variaveis": VARIAVEIS,
            "escritorios": [{**dict(r), "id": str(r["id"]),
                             "ultimo": json.loads(r["ultimo"]) if isinstance(r["ultimo"], str) else r["ultimo"]} for r in escritorios]}


class Instancia(BaseModel):
    id_instancia: str = Field(min_length=8, max_length=80)
    token: str | None = Field(default=None, max_length=200)
    client_token: str | None = Field(default=None, max_length=200)


@api.put("/zapi")
async def conectar(dados: Instancia, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    pool = repo.pool
    config = await _config(pool)
    instancia = dados.id_instancia.strip()
    token = (dados.token or "").strip()
    if not token and not config.get("id_segredo_token"):
        raise HTTPException(400, "Cole o token da instância.")
    id_token = config.get("id_segredo_token")
    if token:
        id_token = await repo.guardar_segredo("agentesia_zapi_token", token, str(id_token) if id_token else None)
    id_client = config.get("id_segredo_client")
    if dados.client_token is not None:
        if dados.client_token.strip():
            id_client = await repo.guardar_segredo("agentesia_zapi_client_token", dados.client_token.strip(),
                                                   str(id_client) if id_client else None)
        else:
            id_client = None
    await pool.execute(
        """insert into agentesia_zapi (id, id_instancia, id_segredo_token, final_token, id_segredo_client, atualizado_em)
           values (1, $1, $2::uuid, $3, $4::uuid, now())
           on conflict (id) do update set id_instancia = excluded.id_instancia, id_segredo_token = excluded.id_segredo_token,
             final_token = coalesce(excluded.final_token, agentesia_zapi.final_token), id_segredo_client = excluded.id_segredo_client,
             atualizado_em = now()""",
        instancia, str(id_token), token[-4:] if token else None, str(id_client) if id_client else None)
    config = await _config(pool)
    try:
        status = await (await _cliente_zapi(repo, config)).status()
        conectado = bool(status.get("connected"))
        situacao, erro = ("ok", None) if conectado else ("erro", "a instância existe, mas o WhatsApp dela está desconectado (leia o QR Code na Z-API)")
    except ErroZapi as e:
        situacao, erro = "erro", str(e)
    await pool.execute("update agentesia_zapi set situacao = $1, erro = $2, testado_em = now() where id = 1", situacao, erro)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_zapi", id_registro=None,
                                   acao="conectou", resumo=f"Z-API do relatório diário: instância {instancia[:6]}… ({situacao})")
    return _publico(await _config(pool))


@api.post("/zapi/sincronizar")
async def sincronizar_grupos(pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    config = await _config(repo.pool)
    try:
        grupos = await (await _cliente_zapi(repo, config)).grupos()
    except ErroZapi as erro:
        raise HTTPException(502, f"Não deu para ler os grupos: {erro}") from erro
    await repo.pool.execute("update agentesia_zapi set grupos = $1::jsonb, grupos_em = now() where id = 1", json.dumps(grupos))
    return _publico(await _config(repo.pool))


class Modelo(BaseModel):
    modelo_padrao: str | None = Field(default=None, max_length=4000)
    pular_sem_movimento: bool | None = None


@api.put("/modelo")
async def salvar_modelo(dados: Modelo, pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    await _config(pool)
    await pool.execute(
        """insert into agentesia_zapi (id, modelo_padrao, pular_sem_movimento) values (1, $1, coalesce($2, true))
           on conflict (id) do update set modelo_padrao = coalesce($1, agentesia_zapi.modelo_padrao),
             pular_sem_movimento = coalesce($2, agentesia_zapi.pular_sem_movimento), atualizado_em = now()""",
        (dados.modelo_padrao or "").strip() or None if dados.modelo_padrao is not None else None, dados.pular_sem_movimento)
    return _publico(await _config(pool))


class Vinculo(BaseModel):
    id_grupo: str | None = Field(default=None, max_length=120)
    nome_grupo: str | None = Field(default=None, max_length=200)
    ativo: bool = False
    hora: int = Field(default=8, ge=0, le=23)
    tratamento: str | None = Field(default=None, max_length=80)
    modelo: str | None = Field(default=None, max_length=4000)


@api.put("/escritorios/{id_escritorio}")
async def vincular(id_escritorio: str, dados: Vinculo, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    await _config(repo.pool)
    if dados.ativo and not dados.id_grupo:
        raise HTTPException(400, "Escolha o grupo antes de ligar o envio.")
    try:
        linha = await repo.pool.fetchrow(
            """insert into agentesia_relatorio_grupos (id_escritorio, id_grupo, nome_grupo, ativo, hora, tratamento, modelo, id_usuario, atualizado_em)
               values ($1::uuid, $2, $3, $4, $5, $6, $7, $8::uuid, now())
               on conflict (id_escritorio) do update set id_grupo = excluded.id_grupo, nome_grupo = excluded.nome_grupo,
                 ativo = excluded.ativo, hora = excluded.hora, tratamento = excluded.tratamento, modelo = excluded.modelo,
                 id_usuario = excluded.id_usuario, atualizado_em = now()
               returning *""",
            id_escritorio, dados.id_grupo or None, dados.nome_grupo or None, dados.ativo, dados.hora,
            (dados.tratamento or "").strip() or None, (dados.modelo or "").strip() or None, ctx.id_usuario)
    except (asyncpg.ForeignKeyViolationError, asyncpg.DataError) as erro:
        raise HTTPException(404, "Escritório não encontrado.") from erro
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_relatorio_grupos",
                                   id_registro=id_escritorio, acao="alterou",
                                   resumo=f"Relatório diário {'ligado' if dados.ativo else 'desligado'}"
                                          f"{f' no grupo {dados.nome_grupo}' if dados.nome_grupo else ''} às {dados.hora}h")
    return {k: (str(v) if k in ("id_escritorio", "id_usuario") and v else v) for k, v in dict(linha).items()}


@api.get("/escritorios/{id_escritorio}/previa")
async def previa(id_escritorio: str, pedido: Request, modelo: str | None = None, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    return await preparar(_repo(pedido).pool, id_escritorio, modelo=modelo)


@api.post("/escritorios/{id_escritorio}/enviar")
async def enviar_agora(id_escritorio: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Teste: manda a mensagem de agora para o grupo vinculado (fica no histórico como manual)."""
    repo = _repo(pedido)
    pool = repo.pool
    config = await _config(pool)
    grupo = await pool.fetchval("select id_grupo from agentesia_relatorio_grupos where id_escritorio = $1::uuid", id_escritorio)
    if not grupo:
        raise HTTPException(400, "Vincule um grupo a este escritório antes de enviar.")
    msg = await preparar(pool, id_escritorio)
    situacao, erro = "enviado", None
    try:
        await (await _cliente_zapi(repo, config)).enviar_texto(grupo, msg["texto"])
    except ErroZapi as e:
        situacao, erro = "erro", str(e)
    await pool.execute(
        """insert into agentesia_relatorio_envios (id_escritorio, dia, automatico, id_grupo, texto, numeros, situacao, erro, id_usuario)
           values ($1::uuid, $2, false, $3, $4, $5::jsonb, $6, $7, $8::uuid)""",
        id_escritorio, date.fromisoformat(msg["dia"]), grupo, msg["texto"], json.dumps(msg["numeros"], default=str),
        situacao, erro, ctx.id_usuario)
    if erro:
        raise HTTPException(502, f"A Z-API não mandou: {erro}")
    return {"ok": True, "texto": msg["texto"]}


@api.get("/envios")
async def envios(pedido: Request, limite: int = 50, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    pool = _repo(pedido).pool
    await _config(pool)
    linhas = await pool.fetch(
        """select v.id, v.id_escritorio, e.nome as escritorio, v.dia, v.automatico, v.situacao, v.erro, v.texto, v.criado_em
             from agentesia_relatorio_envios v join agentesia_escritorios e on e.id = v.id_escritorio
            order by v.criado_em desc limit $1""", max(1, min(limite, 200)))
    return [{**dict(r), "id": str(r["id"]), "id_escritorio": str(r["id_escritorio"])} for r in linhas]
