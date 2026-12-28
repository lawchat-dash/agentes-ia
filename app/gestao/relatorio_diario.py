"""Relatório diário no grupo de WhatsApp do cliente (Superadmin > Relatório diário, pedido do dono 13/12).

A equipe LawChat liga uma instância da Z-API (o token fica no Vault), sincroniza os grupos, vincula um grupo a cada
escritório e escolhe a hora. Todo dia, nessa hora (Brasília), o servidor manda o resumo com as pequenas conquistas:
contratos fechados pela equipe + IA (a mesma regra do Placar e do Início), honorários projetados (contratos x ticket do
produto), leads novos, conversas atendidas pela IA, o acumulado do mês e o criativo (anúncio) campeão.

Antes do meio-dia o resumo é de ONTEM; do meio-dia em diante, de HOJE. O automático sai uma vez por escritório e dia
(índice único em agentesia_relatorio_envios); dia sem nenhum movimento não manda nada (pular_sem_movimento).
Nada sai sem a equipe ligar o envio do escritório; "Enviar teste agora" manda na hora para o grupo vinculado.

  GET  /api/admin/relatorio-diario                         instância, grupos, modelo e os escritórios com o vínculo
  PUT  /api/admin/relatorio-diario/zapi                    instância e token (testa a conexão)
  POST /api/admin/relatorio-diario/zapi/sincronizar        lê os grupos da instância
  PUT  /api/admin/relatorio-diario/modelo                  modelo padrão da mensagem e "pular dia sem movimento"
  PUT  /api/admin/relatorio-diario/escritorios/{id}        grupo, ligado e hora
  GET  /api/admin/relatorio-diario/escritorios/{id}/previa a mensagem de hoje (sem mandar)
  POST /api/admin/relatorio-diario/escritorios/{id}/enviar manda agora para o grupo vinculado (teste)
  GET  /api/admin/relatorio-diario/envios                  últimos envios
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import random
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

# Tipos de dia (dono, 13/12: "mensagem diferente para cada dia, com dados que realmente temos"). A mensagem é montada
# pelo que aconteceu: dia com contrato mostra o projetado; sem contrato, os leads que avançaram; sem avanço, o que a IA
# atendeu. A redação muda de um dia para o outro (variações em rodízio pela data) para não ficar repetida.
TIPOS_DE_DIA = {
    "fechou": {"nome": "Dia de contrato", "quando": "Fechou pelo menos um contrato",
               "mostra": "Contratos, honorários projetados, leads, acumulado do mês e a conquista"},
    "avancou": {"nome": "Dia de avanço", "quando": "Sem contrato, mas leads passaram para proposta ou contrato",
                "mostra": "Leads que avançaram, quem está aguardando assinatura (e quanto vale), leads e conversas"},
    "atendeu": {"nome": "Dia de atendimento", "quando": "Sem avanço, mas a IA atendeu leads",
                "mostra": "Leads novos, conversas, atendimento fora do horário, rapidez e follow-up"},
    "calmo": {"nome": "Dia calmo", "quando": "Nenhum lead nem conversa no dia",
              "mostra": "Só o acumulado do mês e quem está aguardando assinatura (ou não manda, se a opção estiver marcada)"},
}


# ------------------------------------------------------------------------------------------------ Z-API
HTTP_DE_TESTE: httpx.AsyncClient | None = None     # os testes trocam por um cliente com a Z-API simulada


class ErroZapi(Exception):
    talvez_enviado = False           # o pedido pode ter chegado à Z-API (caiu na resposta): repetir mandaria duas vezes


class ZApi:
    """Cliente mínimo da Z-API: status, grupos e envio de texto (developer.z-api.io)."""

    def __init__(self, instancia: str, token: str, client_token: str | None = None, http: httpx.AsyncClient | None = None) -> None:
        self.base = f"{ZAPI_URL}/instances/{instancia}/token/{token}/"
        self.headers = {"Client-Token": client_token} if client_token else {}
        self.http = http or HTTP_DE_TESTE

    async def _pedir(self, metodo: str, caminho: str, **kw: Any) -> Any:
        cliente = self.http or httpx.AsyncClient(timeout=20)
        kw.setdefault("timeout", 20)
        try:
            resposta = await cliente.request(metodo, self.base + caminho, headers=self.headers, **kw)
        except httpx.HTTPError as erro:
            falha = ErroZapi(f"a Z-API não respondeu ({type(erro).__name__})")
            falha.talvez_enviado = not isinstance(erro, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
            raise falha from erro
        finally:
            if self.http is None:
                await cliente.aclose()
        if resposta.status_code >= 400:
            texto = resposta.text[:200]
            if "client-token" in texto.lower():
                raise ErroZapi("a conta da Z-API pede o Client-Token (Segurança > Token de segurança da conta)")
            falha = ErroZapi(f"HTTP {resposta.status_code}: {texto}")
            falha.talvez_enviado = resposta.status_code in (502, 504)
            raise falha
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

    # ---------------------------------------------------------------- grupo de alerta (033, dono 17/12)
    async def criar_grupo(self, nome: str, telefones: list[str]) -> dict[str, Any]:
        """Cria o grupo (a Z-API exige ao menos um participante; quem não puder ser adicionado recebe convite no
        privado e volta em phonesNotAdded). Devolve phone (id do grupo), invitationLink e phonesNotAdded."""
        dados = await self._pedir("POST", "create-group", json={"autoInvite": True, "groupName": nome, "phones": telefones})
        if not isinstance(dados, dict) or not dados.get("phone"):
            raise ErroZapi(f"a Z-API não criou o grupo ({str(dados)[:150]})")
        return dados

    async def foto_do_grupo(self, id_grupo: str, imagem: str) -> bool:
        dados = await self._pedir("POST", "update-group-photo", json={"groupId": id_grupo, "groupPhoto": imagem})
        return bool((dados or {}).get("value")) if isinstance(dados, dict) else False

    async def descricao_do_grupo(self, id_grupo: str, texto: str) -> bool:
        dados = await self._pedir("POST", "update-group-description", json={"groupId": id_grupo, "groupDescription": texto})
        return bool((dados or {}).get("value")) if isinstance(dados, dict) else False

    async def adicionar_ao_grupo(self, id_grupo: str, telefones: list[str]) -> bool:
        dados = await self._pedir("POST", "add-participant", json={"autoInvite": True, "groupId": id_grupo, "phones": telefones})
        return bool((dados or {}).get("value")) if isinstance(dados, dict) else False

    async def renomear_grupo(self, id_grupo: str, nome: str) -> bool:
        dados = await self._pedir("POST", "update-group-name", json={"groupId": id_grupo, "groupName": nome})
        return bool((dados or {}).get("value")) if isinstance(dados, dict) else False

    async def promover_admin(self, id_grupo: str, telefones: list[str]) -> bool:
        dados = await self._pedir("POST", "add-admin", json={"groupId": id_grupo, "phones": telefones})
        return bool((dados or {}).get("value")) if isinstance(dados, dict) else False

    async def link_do_grupo(self, id_grupo: str) -> str | None:
        dados = await self._pedir("GET", f"group-invitation-link/{id_grupo}")
        return (dados or {}).get("invitationLink") if isinstance(dados, dict) else None

    async def novo_link_do_grupo(self, id_grupo: str) -> str | None:
        dados = await self._pedir("POST", f"redefine-invitation-link/{id_grupo}")
        return (dados or {}).get("invitationLink") if isinstance(dados, dict) else None

    async def enviar_texto(self, destino: str, texto: str) -> dict[str, Any]:
        # "digitando…" por alguns segundos antes de sair, como uma pessoa (cadência anti-banimento, dono 15/12)
        dados = await self._pedir("POST", "send-text", json={"phone": destino, "message": texto,
                                                              "delayTyping": random.randint(4, 9)})
        if not isinstance(dados, dict) or not (dados.get("zaapId") or dados.get("messageId") or dados.get("id")):
            raise ErroZapi(f"a Z-API não confirmou o envio ({str(dados)[:150]})")
        return dados

    async def enviar_documento(self, destino: str, arquivo: bytes, nome: str, legenda: str = "") -> dict[str, Any]:
        """Um PDF, com a mensagem como legenda (relatórios em PDF, 27/12)."""
        dados = await self._pedir("POST", "send-document/pdf", timeout=90, json={
            "phone": destino, "document": "data:application/pdf;base64," + base64.b64encode(arquivo).decode(),
            "fileName": nome.removesuffix(".pdf"), "caption": legenda, "delayMessage": random.randint(4, 9)})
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
    """O cliente do número da LawChat: Evolution (22/12) ou Z-API, conforme agentesia_zapi.provedor."""
    if config.get("provedor") == "evolution":
        return await _cliente_evolution(repo, config, http)
    if not config.get("id_instancia") or not config.get("id_segredo_token"):
        raise ErroZapi("conecte a instância da Z-API primeiro")
    token = await repo.ler_segredo(str(config["id_segredo_token"]))
    client = await repo.ler_segredo(str(config["id_segredo_client"])) if config.get("id_segredo_client") else None
    if not token:
        raise ErroZapi("o token da Z-API não está no cofre; conecte de novo")
    return ZApi(config["id_instancia"], token, client, http)


async def _cliente_evolution(repo: Any, config: dict[str, Any], http: httpx.AsyncClient | None = None) -> ZApi:
    from app.evolution import Evolution
    if not config.get("evolution_url") or not config.get("evolution_instancia") or not config.get("id_segredo_evolution"):
        raise ErroZapi("conecte a Evolution primeiro (endereço, instância e chave)")
    chave = await repo.ler_segredo(str(config["id_segredo_evolution"]))
    if not chave:
        raise ErroZapi("a chave da Evolution não está no cofre; salve de novo")
    return Evolution(config["evolution_url"], config["evolution_instancia"], chave, http)


# ------------------------------------------------------------------------------------------------ números
HORA_PADRAO = 19   # dono, 14/12: o relatório sai às 19h

DIAS_DA_SEMANA = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def janela_do_resumo(agora: datetime, hora_envio: int) -> tuple[datetime, datetime, date, str, bool]:
    """O relatório cobre do envio anterior até agora (dono, 14/12): de segunda a sexta, desde a hora do envio do dia útil
    anterior; sábado e domingo não têm relatório, então o de segunda pega de sexta na hora do envio até agora (o fim de
    semana mais a segunda). Devolve (início, fim, dia do relatório, rótulo do período, é o da segunda)."""
    local = agora.astimezone(BRASILIA)
    anterior = local.date() - timedelta(days=1)
    while anterior.weekday() >= 5:
        anterior -= timedelta(days=1)
    inicio = datetime.combine(anterior, dtime(hour=hora_envio), tzinfo=BRASILIA)
    segunda = local.weekday() == 0
    rotulo = (f"de sexta às {hora_envio}h até agora, com o fim de semana" if segunda
              else f"desde {DIAS_DA_SEMANA[anterior.weekday()]} às {hora_envio}h")
    return inicio, local, local.date(), rotulo, segunda


# Avanço de verdade: o lead conversou no dia (13/12: importações e a varredura do CRM mudavam etapa em lote, e um dia
# aparecia com 648 "avanços" no Gasparotto e 308 no Cláudio).
_CONVERSOU_NO_DIA = ("exists (select 1 from agentesia_mensagens mc where mc.id_lead = h.id_lead and mc.autor in ('lead', 'ia') "
                     "and mc.enviada_em >= $2 and mc.enviada_em < $3)")


def _sql_numeros() -> str:
    from app.gestao.leads_de_teste import leads_de_teste_cte
    from app.gestao.metricas import _em_jogo, _fechados
    from app.gestao.rotas_equipe_ia import FORA_DO_HORARIO_SQL
    from app.gestao.rotas_relatorios import _fase
    _AGUARDANDO = _em_jogo().replace("in ('contratos', 'assinatura')", "= 'assinatura'")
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
              -- Criativo campeão (dono, 13/12: "mostra o link do criativo que mais trouxe"): o link do anúncio que mais
              -- fechou contrato no dia; sem contrato, o que mais trouxe lead. Com o título do anúncio, quando houver.
              (select row_to_json(x) from (
                 select btrim(l.origem->>'url') as url, max(nullif(btrim(l.origem->>'titulo'), '')) as titulo,
                        count(*) filter (where l.id in (select id from fech_valor where quando >= $2 and quando < $3))::int as contratos,
                        count(*) filter (where l.criado_em >= $2 and l.criado_em < $3)::int as leads
                   from agentesia_leads l where l.id_escritorio = $1::uuid and l.id not in (select id from fora)
                    and btrim(coalesce(l.origem->>'url', '')) ~ '^https?://'
                    and (l.criado_em >= $2 and l.criado_em < $3 or l.id in (select id from fech_valor where quando >= $2 and quando < $3))
                  group by 1 order by 3 desc, 4 desc limit 1) x) as criativo,
              -- Leads que avançaram no dia (passaram para proposta, contrato ou assinatura), um por lead.
              (select count(distinct h.id_lead) from agentesia_lead_etapas h where h.id_escritorio = $1::uuid
                  and h.criado_em >= $2 and h.criado_em < $3 and h.id_lead not in (select id from fora) and """ + _CONVERSOU_NO_DIA + """
                  and """ + _fase("h.etapa_para") + """ in ('closer', 'contratos', 'assinatura'))::int as avancaram,
              (select count(distinct h.id_lead) from agentesia_lead_etapas h where h.id_escritorio = $1::uuid
                  and h.criado_em >= $2 and h.criado_em < $3 and h.id_lead not in (select id from fora) and """ + _CONVERSOU_NO_DIA + """
                  and """ + _fase("h.etapa_para") + """ in ('contratos', 'assinatura'))::int as no_contrato,
              -- Aguardando assinatura agora (dono, 13/12): leads na etapa de assinatura que ainda não assinaram (janela de 90 dias
              -- do "em jogo" do Início, só a etapa de assinatura).
              (select count(*) from (""" + _AGUARDANDO + """) j)::int as em_jogo,
              (select coalesce(sum(coalesce((select t.valor from agentesia_produtos_ativados pa join ticket t on t.id_produto = pa.id_produto_biblioteca
                                             where pa.id_agente = j.id_agente and pa.id_escritorio = $1::uuid limit 1), 0)), 0)
                 from (""" + _AGUARDANDO + """) j)::float8 as em_jogo_valor,
              -- Fora do horário comercial (seg-sex 8-18): leads que a IA atendeu com o escritório fechado.
              (select count(distinct m.id_lead) from agentesia_mensagens m where m.id_escritorio = $1::uuid and m.autor = 'ia'
                  and m.enviada_em >= $2 and m.enviada_em < $3 and m.id_lead not in (select id from fora)
                  and """ + FORA_DO_HORARIO_SQL.format(c="m.enviada_em") + """)::int as fora_do_horario,
              (select count(*) from agentesia_followups f where f.id_escritorio = $1::uuid and f.situacao = 'enviado'
                  and f.enviado_em >= $2 and f.enviado_em < $3 and f.id_lead not in (select id from fora))::int as followups,
              (select count(*) from agentesia_followups f where f.id_escritorio = $1::uuid and f.situacao = 'enviado'
                  and f.enviado_em >= $2 and f.enviado_em < $3 and f.id_lead not in (select id from fora)
                  and exists (select 1 from agentesia_mensagens m where m.id_lead = f.id_lead and m.autor = 'lead'
                              and m.enviada_em > f.enviado_em and m.enviada_em < $3))::int as voltaram,
              -- Tempo da 1ª resposta da IA aos leads que chegaram no dia (mediana, em segundos).
              (select percentile_cont(0.5) within group (order by extract(epoch from (x.ia - x.lead)))
                 from (select (select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead') as lead,
                              (select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'ia') as ia
                         from agentesia_leads l where l.id_escritorio = $1::uuid and l.id not in (select id from fora)
                          and l.criado_em >= $2 and l.criado_em < $3) x
                where x.ia >= x.lead)::float8 as resposta_s""")


async def numeros_do_dia(pool: Any, id_escritorio: str, dia: date) -> dict[str, Any]:
    """O dia inteiro (00h às 24h). Usado nas simulações; o envio usa numeros_da_janela."""
    inicio = datetime.combine(dia, dtime.min, tzinfo=BRASILIA)
    return await numeros_da_janela(pool, id_escritorio, inicio, inicio + timedelta(days=1))


async def numeros_da_janela(pool: Any, id_escritorio: str, inicio: datetime, fim: datetime) -> dict[str, Any]:
    mes = datetime.combine(fim.astimezone(BRASILIA).date().replace(day=1), dtime.min, tzinfo=BRASILIA)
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


def _tempo(segundos: float | None) -> str:
    if segundos is None:
        return ""
    s = int(round(segundos))
    return f"{s} segundos" if s < 90 else f"{round(s / 60)} minutos"




def _criativo(n: dict[str, Any]) -> list[str]:
    """O anúncio campeão do dia: título (se houver) e o link numa linha só dele (o WhatsApp mostra a prévia do anúncio)."""
    c = n.get("criativo")
    if isinstance(c, str):
        c = json.loads(c)
    if not c or not c.get("url") or not (c.get("contratos") or c.get("leads")):
        return []
    feito = (f"{_plural(c['contratos'], 'contrato', 'contratos')}" if c.get("contratos")
             else f"{_plural(c['leads'], 'lead', 'leads')}")
    titulo = " ".join(str(c.get("titulo") or "").split())
    titulo = (titulo[:60].rstrip() + "…") if len(titulo) > 60 else titulo
    return ["", f"🎯 *Criativo que mais trouxe resultado* ({feito})" + (f": _{titulo}_" if titulo else ""), c["url"], ""]


def tipo_do_dia(n: dict[str, Any]) -> str:
    if n["contratos"]:
        return "fechou"
    if n["avancaram"] or n["no_contrato"]:
        return "avancou"
    if n["leads"] or n["atendidos"]:
        return "atendeu"
    return "calmo"


def conquista(n: dict[str, Any]) -> str:
    """A pequena conquista do dia de contrato: a maior que couber."""
    c = n["contratos"]
    if c and c > n["melhor_dia_antes"] and n["contratos_mes"] > c:
        return "🏆 Melhor dia do mês em contratos!"
    if c and n["contratos_mes"] == c:
        return "🎉 Primeiros contratos do mês na conta!"
    if c >= 3:
        return f"🔥 {c} contratos num dia só!"
    return ""


def _escolha(dia: date, opcoes: list[str]) -> str:
    """Rodízio pela data: a mesma redação não sai dois dias seguidos."""
    return opcoes[dia.toordinal() % len(opcoes)]


def montar_mensagem(n: dict[str, Any], *, escritorio: str, dia: date, periodo: str,
                    fim_de_semana: bool = False) -> tuple[str, str]:
    """(tipo do dia, texto). Linha sem número (zero ou vazio) não entra. fim_de_semana: o da segunda, que soma sábado e
    domingo (abre com "Fim de semana + segunda")."""
    tipo = tipo_do_dia(n)
    cabeca = [f"📊 *Relatório {'do fim de semana + segunda' if fim_de_semana else 'diário'} · {escritorio}*",
              f"_{DIAS_DA_SEMANA[dia.weekday()].capitalize()}, {dia:%d/%m} · {periodo}_", ""]
    linhas: list[str] = []

    def add(cond: Any, texto: str) -> None:
        if cond:
            linhas.append(texto)

    contratos, leads, atendidos = n["contratos"], n["leads"], n["atendidos"]
    mes = (f"📈 No mês: *{_plural(n['contratos_mes'], 'contrato', 'contratos')}*"
           + (f" · *{dinheiro(n['honorarios_mes'])}* projetados" if n["honorarios_mes"] else "")) if n["contratos_mes"] else ""
    jogo = (f"⏳ *{_plural(n['em_jogo'], 'lead aguardando', 'leads aguardando')} assinatura*"
            + (f" · *{dinheiro(n['em_jogo_valor'])}* em jogo" if n["em_jogo_valor"] else "")) if n["em_jogo"] else ""
    rapida = n.get("resposta_s") is not None and n["resposta_s"] <= 300

    if tipo == "fechou":
        abre = _escolha(dia, ["🎉 *Dia de contrato!*", "✍️ *Mais contrato na conta!*", "🚀 *Contrato fechado, bora pro próximo!*"])
        linhas += [abre, ""]
        add(True, f"✍️ *{_plural(contratos, 'contrato fechado', 'contratos fechados')}* pela equipe + IA")
        add(n["honorarios"], f"💰 *{dinheiro(n['honorarios'])}* em honorários projetados")
        add(leads, f"🙋 *{_plural(leads, 'lead novo atendido', 'leads novos atendidos')}* pela equipe + IA")
        linhas.extend(_criativo(n))
        add(mes or jogo, "")
        add(mes, mes)
        add(jogo, jogo)
        # Segunda: a janela tem 3 dias, então "melhor dia do mês" não vale; a conquista é o fim de semana + segunda.
        fecho = (f"🔥 {contratos} contratos entre o fim de semana e hoje!" if fim_de_semana and contratos >= 2
                 else None if fim_de_semana else conquista(n)) or _escolha(dia, ["Parabéns, equipe! 👏", "Que venham os próximos! 💪", "Excelente trabalho! 🙌"])
    elif tipo == "avancou":
        abre = _escolha(dia, ["🚀 *Dia de avanço no funil!*", "📍 *Leads chegando perto do contrato!*", "🔎 *O funil andou!*"])
        linhas += [abre, ""]
        av = max(n["avancaram"], n["no_contrato"])
        add(av, f"🚀 *{_plural(av, 'lead avançou', 'leads avançaram')}* para proposta ou contrato")
        add(n["no_contrato"], f"📝 *{_plural(n['no_contrato'], 'chegou', 'chegaram')}* na etapa de contrato")
        add(jogo, jogo)
        add(leads, f"🙋 *{_plural(leads, 'lead novo atendido', 'leads novos atendidos')}* pela equipe + IA")
        add(atendidos, f"💬 *{_plural(atendidos, 'conversa', 'conversas')}* com a IA, e a equipe por perto")
        linhas.extend(_criativo(n))
        add(mes, "")
        add(mes, mes)
        fecho = _escolha(dia, ["Os próximos contratos estão a caminho. 💪", "Vale um olhar da equipe em quem está aguardando assinatura. 👀",
                               "Cada avanço de hoje é contrato de amanhã. 🌱"])
    elif tipo == "atendeu":
        abre = _escolha(dia, ["💬 *A IA trabalhou o dia todo!*", "🌱 *Dia de plantar!*", "🤝 *Atendimento em dia!*"])
        linhas += [abre, ""]
        add(leads, f"🙋 *{_plural(leads, 'lead novo atendido', 'leads novos atendidos')}* pela equipe + IA")
        add(atendidos, f"💬 *{_plural(atendidos, 'conversa', 'conversas')}* com a IA, e a equipe por perto")
        if fim_de_semana:
            add(n["fora_do_horario"], f"🌙 *{n['fora_do_horario']}* {'atendido' if n['fora_do_horario'] == 1 else 'atendidos'} à noite e no fim de semana, com a IA de plantão")
        elif dia.weekday() >= 5:
            add(atendidos, "🌙 Fim de semana, e a IA de plantão o dia todo")
        else:
            add(n["fora_do_horario"], f"🌙 *{n['fora_do_horario']}* {'atendido' if n['fora_do_horario'] == 1 else 'atendidos'} fora do horário comercial")
        add(rapida, f"⚡ Primeira resposta em *{_tempo(n.get('resposta_s'))}*")
        add(n["voltaram"], f"🔁 *{_plural(n['voltaram'], 'lead voltou', 'leads voltaram')}* a conversar depois do follow-up")
        linhas.extend(_criativo(n))
        add(jogo, jogo)
        add(mes, "")
        add(mes, mes)
        fecho = _escolha(dia, ["Cada conversa de hoje pode ser o contrato de amanhã. 🌱", "Bora transformar essas conversas em contratos! 🚀",
                               "Equipe + IA, lado a lado: a IA conversa e a equipe fecha. 🤝"])
    else:
        abre = "☕ *Dia mais tranquilo por aqui.*"
        linhas += [abre, ""]
        add(jogo, jogo)
        add(mes, mes)
        fecho = "Equipe + IA de prontidão para os próximos leads. 🤝"
    linhas = [l for i, l in enumerate(linhas) if not (l == "" and (i == 0 or linhas[i - 1] == ""))]   # sem linha em branco dobrada
    while linhas and linhas[-1] == "":
        linhas.pop()
    texto = "\n".join(cabeca + linhas + ["", fecho, "", "_Equipe LawChat_"])
    return tipo, texto


async def preparar(pool: Any, id_escritorio: str, *, agora: datetime | None = None) -> dict[str, Any]:
    """Mensagem do escritório para agora (sem mandar): tipo do dia, texto, dia, período e os números."""
    agora = agora or datetime.now(timezone.utc)
    vinculo = await pool.fetchrow("select hora from agentesia_relatorio_grupos where id_escritorio = $1::uuid", id_escritorio)
    escritorio = await pool.fetchrow("select nome from agentesia_escritorios where id = $1::uuid", id_escritorio)
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    hora = int(vinculo["hora"]) if vinculo else HORA_PADRAO
    inicio, fim, dia, periodo, segunda = janela_do_resumo(agora, hora)
    n = await numeros_da_janela(pool, id_escritorio, inicio, fim)
    tipo, texto = montar_mensagem(n, escritorio=escritorio["nome"], dia=dia, periodo=periodo, fim_de_semana=segunda)
    return {"texto": texto, "tipo": tipo, "tipo_nome": TIPOS_DE_DIA[tipo]["nome"], "dia": dia.isoformat(), "periodo": periodo,
            "numeros": n, "sem_movimento": tipo == "calmo", "fim_de_semana_hoje": dia.weekday() >= 5}


# ------------------------------------------------------------------------------------------------ envio diário
def _espaco_entre_envios() -> float:
    """Pausa sorteada entre um grupo e o próximo (dono, 15/12: disparar tudo de uma vez arrisca banir o número).
    AGENTESIA_RELATORIO_ESPACO_S="min-max" em segundos; padrão 60-150."""
    try:
        mn, mx = (float(x) for x in os.environ.get("AGENTESIA_RELATORIO_ESPACO_S", "60-150").split("-", 1))
    except ValueError:
        mn, mx = 60.0, 150.0
    return random.uniform(min(mn, mx), max(mn, mx))


async def enviar_devidos(pool: Any, repo: Any, agora: datetime | None = None, http: httpx.AsyncClient | None = None,
                         limite: int | None = 1) -> int:
    """Manda o resumo de cada escritório ligado cuja hora chegou e que ainda não recebeu o deste dia. Devolve quantos.
    Cadência anti-banimento (dono, 15/12): por padrão manda UM grupo por rodada; quem chama espera uma pausa sorteada
    antes da próxima rodada, e a ordem dos grupos é sorteada a cada dia."""
    agora = agora or datetime.now(timezone.utc)
    local = agora.astimezone(BRASILIA)
    try:
        config = await _config(pool)
    except HTTPException:
        return 0
    if config.get("situacao") != "ok" or local.weekday() >= 5:      # sábado e domingo não têm relatório (dono, 14/12)
        return 0
    devidos = await pool.fetch(
        """select g.id_escritorio, g.id_grupo, g.hora from agentesia_relatorio_grupos g
             join agentesia_escritorios e on e.id = g.id_escritorio and e.situacao = 'ativo'
             join agentesia_carteiras ca on ca.id_escritorio = e.id and ca.id_plano is not null      -- só cliente com plano ativo
            where g.ativo and g.id_grupo is not null and g.hora <= $1
              and not exists (select 1 from agentesia_relatorio_envios v
                               where v.id_escritorio = g.id_escritorio and v.dia = $2 and v.automatico)
            order by random()""", local.hour, local.date())
    enviados = 0
    zapi: ZApi | None = None
    for d in devidos:
        id_esc = str(d["id_escritorio"])
        dia = local.date()
        # Reserva o envio do dia antes de mandar: com dois servidores no ar, só um manda.
        id_envio = await pool.fetchval(
            """insert into agentesia_relatorio_envios (id_escritorio, dia, automatico, id_grupo) values ($1::uuid, $2, true, $3)
               on conflict (id_escritorio, dia) where automatico do nothing returning id""", id_esc, dia, d["id_grupo"])
        if not id_envio:
            continue
        try:
            # Fecha na hora marcada, mesmo saindo depois (os grupos vão um a um, com 1 a 2,5 min entre eles): o relatório
            # de amanhã começa nessa hora, e o contrato fechado nesse intervalo entrava nos dois.
            marcada = datetime.combine(dia, dtime(hour=d["hora"]), tzinfo=BRASILIA)
            msg = await preparar(pool, id_esc, agora=min(agora, marcada))
            if msg["sem_movimento"] and config.get("pular_sem_movimento", True):
                await pool.execute("update agentesia_relatorio_envios set situacao = 'pulado', numeros = $2::jsonb, erro = 'dia sem movimento' "
                                   "where id = $1", id_envio, json.dumps(msg["numeros"], default=str))
                continue
            zapi = zapi or await _cliente_zapi(repo, config, http)
            await zapi.enviar_texto(d["id_grupo"], msg["texto"])
            await pool.execute("update agentesia_relatorio_envios set situacao = 'enviado', texto = $2, numeros = $3::jsonb where id = $1",
                               id_envio, msg["texto"], json.dumps(msg["numeros"], default=str))
            enviados += 1
            if limite and enviados >= limite:
                break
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
            espera = self.intervalo_s
            try:
                if await enviar_devidos(self.pool, self.repo):
                    espera = _espaco_entre_envios()      # mandou um grupo: pausa sorteada antes do próximo
            except Exception:                        # noqa: BLE001 — tenta no próximo minuto
                log.exception("relatório diário: a rodada falhou")
            try:
                await asyncio.wait_for(self._parar.wait(), timeout=espera)
            except asyncio.TimeoutError:
                pass


# ------------------------------------------------------------------------------------------------ rotas
def _publico(config: dict[str, Any]) -> dict[str, Any]:
    return {"id_instancia": config.get("id_instancia"), "final_token": config.get("final_token"),
            "tem_client_token": bool(config.get("id_segredo_client")), "situacao": config.get("situacao") or "pendente",
            "erro": config.get("erro"), "testado_em": config.get("testado_em"),
            "grupos": config.get("grupos") or [], "grupos_em": config.get("grupos_em"),
            "tipos_de_dia": TIPOS_DE_DIA, "pular_sem_movimento": config.get("pular_sem_movimento", True),
            # 22/12: Evolution API no lugar da Z-API (a chave fica no cofre; só o final volta para a tela)
            "provedor": config.get("provedor") or "zapi", "evolution_url": config.get("evolution_url"),
            "evolution_instancia": config.get("evolution_instancia"), "final_evolution": config.get("final_evolution"),
            "evolution_situacao": config.get("evolution_situacao") or "pendente", "evolution_erro": config.get("evolution_erro"),
            "evolution_testado_em": config.get("evolution_testado_em")}


@api.get("")
async def ver(pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    config = await _config(pool)
    escritorios = await pool.fetch(
        """select e.id, e.nome, e.situacao, pl.nome as plano, g.id_grupo, g.nome_grupo, coalesce(g.ativo, false) as ativo, coalesce(g.hora, 19) as hora,
                  (select row_to_json(x) from (select v.situacao, v.erro, v.criado_em, v.dia, v.automatico from agentesia_relatorio_envios v
                    where v.id_escritorio = e.id order by v.criado_em desc limit 1) x) as ultimo
             from agentesia_escritorios e
             join agentesia_carteiras ca on ca.id_escritorio = e.id and ca.id_plano is not null      -- só cliente com plano ativo (dono, 13/12)
             join agentesia_planos pl on pl.id = ca.id_plano
             left join agentesia_relatorio_grupos g on g.id_escritorio = e.id
            where e.situacao = 'ativo' order by coalesce(g.ativo, false) desc, e.nome""")
    return {**_publico(config),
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


class InstanciaEvolution(BaseModel):
    url: str = Field(min_length=10, max_length=200, pattern=r"^https://")
    instancia: str = Field(min_length=1, max_length=80)
    chave: str | None = Field(default=None, max_length=200)


@api.put("/evolution")
async def conectar_evolution(dados: InstanciaEvolution, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Salva a Evolution (a chave vai para o cofre) e testa a conexão. Não troca o provedor: isso é em /provedor."""
    repo = _repo(pedido)
    pool = repo.pool
    config = await _config(pool)
    chave = (dados.chave or "").strip()
    if not chave and not config.get("id_segredo_evolution"):
        raise HTTPException(400, "Cole a chave (apikey) da Evolution.")
    id_chave = config.get("id_segredo_evolution")
    if chave:
        id_chave = await repo.guardar_segredo("agentesia_evolution_apikey", chave, str(id_chave) if id_chave else None)
    await pool.execute(
        """insert into agentesia_zapi (id, evolution_url, evolution_instancia, id_segredo_evolution, final_evolution, atualizado_em)
           values (1, $1, $2, $3::uuid, $4, now())
           on conflict (id) do update set evolution_url = excluded.evolution_url, evolution_instancia = excluded.evolution_instancia,
             id_segredo_evolution = excluded.id_segredo_evolution,
             final_evolution = coalesce(excluded.final_evolution, agentesia_zapi.final_evolution), atualizado_em = now()""",
        dados.url.strip().rstrip("/"), dados.instancia.strip(), str(id_chave), chave[-4:] if chave else None)
    config = await _config(pool)
    try:
        status = await (await _cliente_evolution(repo, config)).status()
        situacao, erro = ("ok", None) if status.get("connected") else (
            "erro", f"a instância existe, mas o WhatsApp dela não está conectado (estado: {status.get('estado') or '?'}); leia o QR Code na Evolution")
    except ErroZapi as e:
        situacao, erro = "erro", str(e)
    await pool.execute("update agentesia_zapi set evolution_situacao = $1, evolution_erro = $2, evolution_testado_em = now() where id = 1",
                       situacao, erro)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_zapi", id_registro=None,
                                   acao="conectou_evolution", resumo=f"Evolution: instância {dados.instancia.strip()[:20]} ({situacao})")
    return _publico(await _config(pool))


class Provedor(BaseModel):
    provedor: str = Field(pattern=r"^(zapi|evolution)$")


@api.put("/provedor")
async def trocar_provedor(dados: Provedor, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Por onde sai tudo do número da LawChat (relatório, grupos de alerta, avisos ao dono). Só troca para um que está
    conectado; voltar é o mesmo botão."""
    repo = _repo(pedido)
    config = await _config(repo.pool)
    teste = {**config, "provedor": dados.provedor}
    try:
        conectado = bool((await (await _cliente_zapi(repo, teste)).status()).get("connected"))
    except ErroZapi as erro:
        raise HTTPException(409, f"Não troquei: {erro}") from erro
    if not conectado:
        raise HTTPException(409, "Não troquei: o WhatsApp dessa instância não está conectado.")
    await repo.pool.execute("update agentesia_zapi set provedor = $1, atualizado_em = now() where id = 1", dados.provedor)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_zapi", id_registro=None,
                                   acao="trocou_provedor", resumo=f"Número da LawChat passou a sair pela {'Evolution' if dados.provedor == 'evolution' else 'Z-API'}")
    return _publico(await _config(repo.pool))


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
    hora: int = Field(default=HORA_PADRAO, ge=0, le=23)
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
async def previa(id_escritorio: str, pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    return await preparar(_repo(pedido).pool, id_escritorio)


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


_EXEMPLO = {"contratos": 0, "honorarios": 0.0, "contratos_mes": 0, "honorarios_mes": 0.0, "melhor_dia_antes": 0, "leads": 0,
            "atendidos": 0, "criativo": None, "avancaram": 0, "no_contrato": 0, "em_jogo": 0, "em_jogo_valor": 0.0,
            "fora_do_horario": 0, "followups": 0, "voltaram": 0, "resposta_s": None}
_CRIATIVO = {"url": "https://fb.me/exemplo", "titulo": "Sofreu um acidente e ficou com sequelas?", "contratos": 2, "leads": 9}
_EXEMPLOS = {
    "fechou": {**_EXEMPLO, "contratos": 4, "honorarios": 80000, "leads": 47, "criativo": _CRIATIVO, "contratos_mes": 11,
               "honorarios_mes": 220000, "em_jogo": 5, "em_jogo_valor": 100000, "melhor_dia_antes": 2},
    "avancou": {**_EXEMPLO, "avancaram": 3, "no_contrato": 1, "em_jogo": 4, "em_jogo_valor": 80000, "leads": 12, "atendidos": 19,
                "criativo": {**_CRIATIVO, "contratos": 0}, "contratos_mes": 6, "honorarios_mes": 120000},
    "atendeu": {**_EXEMPLO, "leads": 9, "atendidos": 14, "fora_do_horario": 6, "resposta_s": 38, "voltaram": 3,
                "criativo": {**_CRIATIVO, "contratos": 0, "leads": 5}, "em_jogo": 2, "em_jogo_valor": 40000, "contratos_mes": 3,
                "honorarios_mes": 60000},
    "calmo": {**_EXEMPLO, "em_jogo": 2, "em_jogo_valor": 40000, "contratos_mes": 3, "honorarios_mes": 60000},
}


@api.get("/modelos")
async def modelos(_: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    """Os modelos de mensagem de cada tipo de dia, com números de exemplo, nas variações que giram de um dia para o outro."""
    saida = []
    for tipo, n in _EXEMPLOS.items():
        # A segunda (14/12/2026) soma o fim de semana; terça e quarta, desde o envio do dia anterior às 19h.
        dias = (date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)) if tipo != "calmo" else (date(2026, 12, 15),)
        variacoes = []
        for d in dias:
            segunda = d.weekday() == 0
            periodo = (f"de sexta às {HORA_PADRAO}h até agora, com o fim de semana" if segunda
                       else f"desde {DIAS_DA_SEMANA[d.weekday() - 1]} às {HORA_PADRAO}h")
            variacoes.append(montar_mensagem(n, escritorio="Nome do escritório", dia=d, periodo=periodo, fim_de_semana=segunda)[1])
        saida.append({"tipo": tipo, **TIPOS_DE_DIA[tipo], "variacoes": variacoes})
    return saida


@api.get("/envios")
async def envios(pedido: Request, limite: int = 50, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    pool = _repo(pedido).pool
    await _config(pool)
    linhas = await pool.fetch(
        """select v.id, v.id_escritorio, e.nome as escritorio, v.dia, v.automatico, v.situacao, v.erro, v.texto, v.criado_em
             from agentesia_relatorio_envios v join agentesia_escritorios e on e.id = v.id_escritorio
            order by v.criado_em desc limit $1""", max(1, min(limite, 200)))
    return [{**dict(r), "id": str(r["id"]), "id_escritorio": str(r["id_escritorio"])} for r in linhas]
