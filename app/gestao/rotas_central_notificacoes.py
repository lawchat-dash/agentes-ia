"""Central de notificações do sino do painel: o que está acontecendo dentro da IA, "pingando" no topo.

  GET  /api/central-notificacoes?desde=&limite=   lista (mais novas primeiro) + quantas não lidas
  POST /api/central-notificacoes/lidas {ate?}     marca como lidas até agora (ou até `ate`)

(/api/notificacoes já é a configuração dos Avisos no WhatsApp; esta é outra coisa: a lista do sino.)

Nada é gravado de novo: as notificações saem das MESMAS fontes dos Avisos no WhatsApp (app/notificacoes.py):
  - lead qualificado       agentesia_lead_etapas, troca para o Closer ("etapa:closer" = Lead qualificado)
  - IA pausada / sinal     agentesia_eventos do turno: pediu_humano, pediu_para_parar, lead_suspeito, analise_manual,
                           trava_persistente, pedido_repetido, fora_do_tema_repetido e sinal_* (o lead sinalizou algo)
  - IA desligada à mão     agentesia_alteracoes 'desligou_ia' (app/ia_controle.mudar_ia); a do próprio usuário não entra
  - contrato               agentesia_contratos: gerado_em (enviado) e lead_assinou_em/assinado_em (assinado)
Erros técnicos (agentesia_eventos de erro, responsável LawChat) NUNCA entram aqui: eles ficam na tela de erros da
equipe LawChat. Toda consulta filtra o escritório da sessão (ctx.escritorio()) e confere que o lead é desse mesmo
escritório (join por id e id_escritorio). O "lido" é a data da última leitura do usuário naquele escritório
(agentesia_notificacoes_leitura, migração 015); quem nunca leu tem como lidas as de mais de 24 h.

"Precisa de você" (aba padrão do sino): cada item traz `precisa` = pede ação da pessoa (IA pausada, pediu atendente,
lead suspeito, sinais) e ninguém da equipe respondeu naquela conversa depois do aviso; e `sessao` (o atendimento do
lead na plataforma, para o painel abrir a conversa direto na Central). `precisam` são todos os da semana que ainda pedem
ação (até PRECISAM_MAX), mesmo os que já saíram da lista dos mais recentes. Além dos itens, `alertas` traz o que não é de
um lead: saldo acabando/acabou (pré-pago) e número em uso desconectado ou sem receber mensagens há 2 dias ou mais
(só para quem gere; o saldo zerado todos veem). Os alertas ficam guardados 60 s por escritório e papel.
"""

from __future__ import annotations

import asyncio

from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.gestao.cache_curto import CacheCurto
from app.gestao.leads_de_teste import lead_da_lawchat
from app.gestao.rotas import TODOS, Contexto, _repo
from app.gestao.supervisao import REABERTO, RESOLVIDO
from app.notificacoes import NOMES_DE_EVENTO

api = APIRouter(prefix="/api/central-notificacoes")

JANELA_DIAS = 7                 # a lista mostra a última semana
NUNCA_LEU_H = 24                # sem leitura gravada: só as últimas 24 h contam como novas
LIMITE_PADRAO = 30
PRECISAM_MAX = 50               # "Precisa de você": pedidos da semana ainda sem resposta da equipe
SALDO_DIAS_AVISO = 7            # avisa quando, no ritmo dos últimos 7 dias, o saldo acaba em até 7 dias
NUMERO_PARADO_H = 48            # número em uso sem receber mensagem de lead há 48 h ou mais
FUSO = "America/Sao_Paulo"

PAUSAS = {
    "pediu_humano": "IA pausada: o lead pediu um atendente",
    "pediu_para_parar": "IA saiu da conversa: o lead pediu para parar",
    "lead_suspeito": "IA pausada: lead suspeito (robô, repetição ou só figurinhas)",
    "analise_manual": "IA pausada: caso para a equipe analisar",
    "trava_persistente": "IA pausada: a conversa precisa da equipe",
    "pedido_repetido": "IA pausada: o lead repetiu o mesmo pedido",
    "fora_do_tema_repetido": "IA pausada: conversa fora do tema",
}

_SQL = """
with itens as (
  select 'q:' || le.id::text as chave, 'lead_qualificado' as tipo, le.criado_em as momento, l.id as id_lead,
         c.nome, a.nome as extra
    from agentesia_lead_etapas le
    join agentesia_leads l on l.id = le.id_lead and l.id_escritorio = le.id_escritorio
    join agentesia_contatos c on c.id = l.id_contato
    left join agentesia_agentes a on a.id = l.id_agente
   where le.id_escritorio = $1::uuid and le.etapa_para = 'closer' and le.etapa_de is distinct from 'closer'
     and le.etapa_de is not null and le.origem is distinct from 'importacao_n8n'   -- lead que ENTROU já na etapa (carga) não é troca
     and le.criado_em >= $2
  union all
  select 'e:' || ev.id::text, ev.tipo, ev.criado_em, l.id, c.nome, a.nome
    from agentesia_eventos ev
    join agentesia_leads l on l.id = ev.id_lead and l.id_escritorio = ev.id_escritorio
    join agentesia_contatos c on c.id = l.id_contato
    left join agentesia_agentes a on a.id = l.id_agente
   where ev.id_escritorio = $1::uuid and ev.criado_em >= $2
     and (ev.tipo = any($3::text[]) or (ev.tipo like 'sinal\\_%' and ev.tipo <> 'sinal_recusado'))
  union all
  select 'd:' || al.id::text, 'ia_desativada', al.criado_em, l.id, c.nome, u.nome
    from agentesia_alteracoes al
    join agentesia_leads l on l.id_escritorio = al.id_escritorio
     and l.id::text = coalesce(al.id_registro::text, al.depois -> 'leads' ->> 0)
    join agentesia_contatos c on c.id = l.id_contato
    left join agentesia_usuarios u on u.id = al.id_usuario
   where al.id_escritorio = $1::uuid and al.acao = 'desligou_ia' and al.tabela = 'agentesia_leads'
     and al.criado_em >= $2 and al.id_usuario is distinct from $4::uuid
  union all
  select 'g:' || k.id::text, 'contrato_enviado', k.gerado_em, l.id, c.nome, a.nome
    from agentesia_contratos k
    join agentesia_leads l on l.id = k.id_lead and l.id_escritorio = k.id_escritorio
    join agentesia_contatos c on c.id = l.id_contato
    left join agentesia_agentes a on a.id = l.id_agente
   where k.id_escritorio = $1::uuid and k.gerado_em >= $2
  union all
  select 's:' || k.id::text, 'contrato_assinado', coalesce(k.lead_assinou_em, k.assinado_em), l.id, c.nome, a.nome
    from agentesia_contratos k
    join agentesia_leads l on l.id = k.id_lead and l.id_escritorio = k.id_escritorio
    join agentesia_contatos c on c.id = l.id_contato
    left join agentesia_agentes a on a.id = l.id_agente
   where k.id_escritorio = $1::uuid and coalesce(k.lead_assinou_em, k.assinado_em) >= $2
     and not @@TESTE_LAWCHAT@@
)
"""

# "Já resolvi" na lista "Fale agora" do Atendimento (27/12) vale como a equipe ter falado; desfeito, o pedido volta.
_RESOLVIDO_EM = f"""(select case when a.acao = '{RESOLVIDO}' then a.criado_em end from agentesia_alteracoes a
                      where a.tabela = 'agentesia_leads' and a.id_registro = i.id_lead and a.acao in ('{RESOLVIDO}', '{REABERTO}')
                      order by a.criado_em desc limit 1)"""


def _grupo(tipo: str) -> str:
    if tipo == "lead_qualificado":
        return "qualificado"
    if tipo.startswith("contrato_"):
        return "contrato"
    if tipo.startswith("sinal_"):
        return "sinal"
    return "pausa"


def _texto(tipo: str, nome: str, extra: str | None) -> tuple[str, str]:
    """(título, detalhe) em português simples. O detalhe leva o nome do lead e, quando há, o agente."""
    agente = f" · {extra}" if extra else ""
    if tipo == "lead_qualificado":
        return f"Lead qualificado: {nome}", (extra or "Passou para a proposta")
    if tipo == "contrato_enviado":
        return f"Contrato de honorários enviado para {nome}", (extra or "Aguardando assinatura")
    if tipo == "contrato_assinado":
        return f"Contrato assinado por {nome}", (extra or "Contrato de honorários")
    if tipo == "ia_desativada":
        return "IA desativada em uma conversa", f"{nome} · por {extra}" if extra else f"{nome} · pela equipe"
    if tipo.startswith("sinal_"):
        sinal = tipo.removeprefix("sinal_")
        return NOMES_DE_EVENTO.get(f"sinal:{sinal}", "O lead sinalizou algo para a equipe"), nome + agente
    return PAUSAS.get(tipo, "IA pausada em uma conversa"), nome + agente


# Pedem ação da pessoa (vão para "Precisa de você"); "pediu para parar" e "IA desativada" são só informação.
PEDEM_ACAO = {"pediu_humano", "lead_suspeito", "analise_manual", "trava_persistente", "pedido_repetido",
              "fora_do_tema_repetido"}


def pede_acao(tipo: str) -> bool:
    return tipo in PEDEM_ACAO or tipo.startswith("sinal_")


def _numero_mascarado(numero: str | None) -> str:
    """5511987657788 -> "(11) 9••••-7788" (o número inteiro não precisa aparecer no sino)."""
    d = "".join(ch for ch in str(numero or "") if ch.isdigit())
    if d.startswith("55") and len(d) >= 12:
        d = d[2:]
    if len(d) < 10:
        return "Número de WhatsApp"
    ddd, resto = d[:2], d[2:]
    return f"({ddd}) {resto[0]}{'•' * 4}-{resto[-4:]}"


def _dias_texto(minutos: int) -> str:
    dias = minutos // (60 * 24)
    return f"{dias} dias" if dias >= 2 else f"{minutos // 60} horas"


async def _alerta_saldo(pool: Any, id_escritorio: str, pode_gerir: bool, agora: datetime) -> dict[str, Any] | None:
    from app import cobranca
    from app.cobranca.rotas import _carteira
    if not await cobranca.tem_cobranca(pool):
        return None
    carteira = await _carteira(pool, id_escritorio)
    if carteira.get("infinito") or carteira.get("modo") != "pre_pago":
        return None
    acao = {"rotulo": "Recarregar", "destino": "/consumo"} if pode_gerir else None
    if carteira["bloqueado"]:
        return {"id": "saldo:acabou", "tipo": "saldo_acabou", "titulo": "O saldo acabou",
                "detalhe": "A IA está pausada e as mensagens novas ficam com a equipe. Recarregue para ela voltar.",
                "momento": agora.isoformat(), "acao": acao}
    if not pode_gerir:
        return None
    gasto = await pool.fetchval(
        """select coalesce(sum(custo_brl), 0)::float8 from agentesia_chamadas_ia
            where id_escritorio = $1::uuid and cobranca <> 'isenta' and criado_em >= now() - interval '7 days'""",
        id_escritorio)
    por_dia = (gasto or 0) / 7
    if por_dia <= 0:
        return None
    dias = carteira["disponivel_brl"] / por_dia
    if dias > SALDO_DIAS_AVISO:
        return None
    from zoneinfo import ZoneInfo
    fim = (agora + timedelta(days=max(0.0, dias))).astimezone(ZoneInfo(FUSO))
    return {"id": "saldo:acabando", "tipo": "saldo_acabando", "titulo": "Saldo acabando",
            "detalhe": f"No ritmo atual o saldo acaba em {fim:%d/%m}. Recarregue para a IA não parar.",
            "momento": agora.isoformat(), "acao": acao}


async def _alertas_numero(pool: Any, id_escritorio: str) -> list[dict[str, Any]]:
    from app.gestao import saude_numero
    dados = await saude_numero.numeros(pool, id_escritorio)
    saida = []
    for c in dados["canais"]:
        if not c.get("id_agente"):
            continue                                   # número sem agente: não atende ninguém, não é problema
        titulo = f"Número {_numero_mascarado(c.get('numero_normalizado'))}"
        acao = {"rotulo": "Ver integração", "destino": "/integracoes"}
        if not c.get("ativo"):
            saida.append({"id": f"numero:{c['id']}:desconectado", "tipo": "numero_desconectado", "titulo": titulo,
                          "detalhe": (f"Está desconectado: o agente {c['nome_agente']} não recebe mensagens."
                                      if c.get("nome_agente") else "Está desconectado e não recebe mensagens."),
                          "momento": dados["agora"], "acao": acao})
            continue
        selo = c.get("selo") or {}
        minutos = selo.get("minutos")
        if selo.get("tipo") == "parado" and minutos is not None and minutos >= NUMERO_PARADO_H * 60:
            saida.append({"id": f"numero:{c['id']}:parado", "tipo": "numero_parado", "titulo": titulo,
                          "detalhe": f"Sem receber mensagens há {_dias_texto(minutos)}. Vale testar a conexão.",
                          "momento": dados["agora"], "acao": acao})
    return saida


async def _alertas_webhooks(pool: Any, id_escritorio: str) -> list[dict[str, Any]]:
    """Webhook que o sistema desligou ou que está sem conseguir entregar há mais de uma hora (Integrações › Webhooks)."""
    from app.webhooks import acesso
    if not await acesso.liberada(pool, id_escritorio):
        return []
    linhas = await pool.fetch(
        """select id::text as id, nome, ativo, coalesce(desligado_em, falhando_desde) as desde from agentesia_webhooks
            where id_escritorio = $1::uuid and ((ativo and falhando_desde < now() - interval '1 hour')
                  or (not ativo and motivo_desligado in ('falhas', 'endereco_desativado')))
            order by desde desc""", id_escritorio)
    return [{"id": f"webhook:{w['id']}:{'falhando' if w['ativo'] else 'desligado'}", "tipo": "webhook",
             "titulo": f"Webhook “{w['nome']}”",
             "detalhe": ("O sistema de vocês não está aceitando os envios. Continuamos tentando." if w["ativo"] else
                         "Foi desligado porque o sistema de vocês parou de receber. Confira o endereço e ligue de novo."),
             "momento": w["desde"].isoformat(), "acao": {"rotulo": "Ver webhook", "destino": "/integracoes"}} for w in linhas]


_CACHE_ALERTAS = CacheCurto(60)


async def _alertas(pool: Any, id_escritorio: str, pode_gerir: bool) -> list[dict[str, Any]]:
    """Saldo e números. Cada parte que falhar (tabela que ainda não existe, por exemplo) só fica de fora."""
    agora = datetime.now(timezone.utc)
    saida: list[dict[str, Any]] = []
    try:
        saldo = await _alerta_saldo(pool, id_escritorio, pode_gerir, agora)
        if saldo:
            saida.append(saldo)
    except Exception:  # noqa: BLE001  (o sino nunca quebra por causa do alerta)
        pass
    if pode_gerir:
        try:
            saida.extend(await _alertas_numero(pool, id_escritorio))
        except Exception:  # noqa: BLE001
            pass
        try:
            saida.extend(await _alertas_webhooks(pool, id_escritorio))
        except Exception:  # noqa: BLE001
            pass
    return saida


def _iso(momento: datetime | None) -> str | None:
    return momento.isoformat() if momento else None


async def _lido_ate(pool: Any, id_usuario: str, id_escritorio: str) -> datetime | None:
    try:
        return await pool.fetchval(
            "select lido_ate from agentesia_notificacoes_leitura where id_usuario = $1::uuid and id_escritorio = $2::uuid",
            id_usuario, id_escritorio)
    except asyncpg.UndefinedTableError:      # migração 015 ainda não aplicada: o sino funciona, só sem guardar o "lido"
        return None


async def _nao_lidas(pool: Any, params: tuple, sem_leitura: datetime, inicio: datetime) -> int:
    """Quantas novas desde o "lido" da pessoa (sem leitura gravada: as últimas NUNCA_LEU_H horas), numa consulta só."""
    try:
        return await pool.fetchval(
            _SQL + """ select count(*)::int from itens where momento > greatest(
                         coalesce((select lido_ate from agentesia_notificacoes_leitura
                                    where id_usuario = $4::uuid and id_escritorio = $1::uuid), $5), $6)""",
            *params, sem_leitura, inicio)
    except asyncpg.UndefinedTableError:      # migração 015 ainda não aplicada
        return await pool.fetchval(_SQL + " select count(*)::int from itens where momento > greatest($5::timestamptz, $6)",
                                   *params, sem_leitura, inicio)


@api.get("")
async def listar(pedido: Request, desde: datetime | None = None, limite: int = Query(LIMITE_PADRAO, ge=1, le=100),
                 ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    id_escritorio = ctx.escritorio()
    agora = datetime.now(timezone.utc)
    inicio = agora - timedelta(days=JANELA_DIAS)
    if desde is not None:
        desde = desde if desde.tzinfo else desde.replace(tzinfo=timezone.utc)
        inicio = max(inicio, desde)
    params = (id_escritorio, inicio, list(PAUSAS), ctx.id_usuario)
    # As três leituras ao mesmo tempo (cada ida ao banco custa ~120 ms): a conta das não lidas usa a data do "lido"
    # dentro do próprio SQL, em vez de esperar a primeira leitura voltar.
    sem_leitura = agora - timedelta(hours=NUNCA_LEU_H)
    lido, linhas, nao_lidas = await asyncio.gather(
        _lido_ate(pool, ctx.id_usuario, id_escritorio),
        pool.fetch(
            _SQL + """ select i.*, l.id_sessao_helena as sessao,
                              greatest((select max(m.enviada_em) from agentesia_mensagens m
                                where m.id_lead = i.id_lead and m.id_escritorio = $1::uuid and m.autor = 'humano'), """ + _RESOLVIDO_EM + """) as ultima_equipe
                         from itens i join agentesia_leads l on l.id = i.id_lead
                        where i.momento is not null order by i.momento desc limit $5""",
            *params, limite),
        _nao_lidas(pool, params, sem_leitura, inicio))
    # 20/12: "Precisa de você" saía só dos `limite` mais recentes; em conta movimentada, 30 avisos novos (qualificados,
    # contratos) empurravam para fora quem ainda esperava a equipe, e o sino dizia "Nada esperando por você". Lista cheia =
    # pode haver pedido mais antigo: busca direto os que estão sem resposta.
    pendentes = [] if len(linhas) < limite else await pool.fetch(
        _SQL + """ select i.*, l.id_sessao_helena as sessao, null::timestamptz as ultima_equipe
                     from itens i join agentesia_leads l on l.id = i.id_lead
                    where (i.tipo = any($5::text[]) or i.tipo like 'sinal\\_%')
                      and not exists (select 1 from agentesia_mensagens m where m.id_lead = i.id_lead
                                         and m.id_escritorio = $1::uuid and m.autor = 'humano' and m.enviada_em >= i.momento)
                      and coalesce(""" + _RESOLVIDO_EM + """, '-infinity') < i.momento
                    order by i.momento desc limit $6""", *params, sorted(PEDEM_ACAO), PRECISAM_MAX)
    base_nao_lidas = lido or sem_leitura

    def item(linha: Any) -> dict[str, Any]:
        nome = (linha["nome"] or "").strip() or "Lead sem nome"
        titulo, detalhe = _texto(linha["tipo"], nome, linha["extra"])
        return {
            "id": linha["chave"], "tipo": linha["tipo"], "grupo": _grupo(linha["tipo"]),
            "titulo": titulo, "detalhe": detalhe, "nome": nome, "momento": _iso(linha["momento"]),
            "id_lead": str(linha["id_lead"]), "lida": linha["momento"] <= base_nao_lidas,
            "sessao": str(linha["sessao"]) if linha["sessao"] else None,
            "precisa": pede_acao(linha["tipo"]) and (linha["ultima_equipe"] is None or linha["ultima_equipe"] < linha["momento"]),
        }
    itens = [item(linha) for linha in linhas]
    precisam = [item(linha) for linha in pendentes] if pendentes else [i for i in itens if i["precisa"]]
    pode_gerir = ctx.papel != "atendente"
    alertas = await _CACHE_ALERTAS.obter((id(pedido.app), id_escritorio, pode_gerir),
                                         lambda: _alertas(pool, id_escritorio, pode_gerir))
    return {"itens": itens, "precisam": precisam, "nao_lidas": nao_lidas or 0, "lido_ate": _iso(lido), "agora": _iso(agora),
            "alertas": alertas}


class Lidas(BaseModel):
    ate: datetime | None = None


@api.post("/lidas")
async def marcar_lidas(pedido: Request, dados: Lidas | None = None, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Marca tudo como lido até agora (ou até `ate`, se vier e não for no futuro). A data só anda para a frente."""
    pool = _repo(pedido).pool
    agora = datetime.now(timezone.utc)
    ate = dados.ate if dados and dados.ate else agora
    ate = ate if ate.tzinfo else ate.replace(tzinfo=timezone.utc)
    ate = min(ate, agora)
    lido = await pool.fetchval(
        """insert into agentesia_notificacoes_leitura (id_usuario, id_escritorio, lido_ate)
           values ($1::uuid, $2::uuid, $3)
           on conflict (id_usuario, id_escritorio)
           do update set lido_ate = greatest(agentesia_notificacoes_leitura.lido_ate, excluded.lido_ate)
           returning lido_ate""", ctx.id_usuario, ctx.escritorio(), ate)
    return {"ok": True, "lido_ate": _iso(lido)}


# =============================================================================================================
# Feed ao vivo (Ferramentas › Central de notificações, dono 11/12): tudo o que está acontecendo com os leads, com
# filtro de período e de etapa e um botão para abrir a conversa. Mesmas fontes do sino, mais as etapas do funil:
#
#   novo            lead que chegou (agentesia_leads.criado_em)
#   qualificado     troca para o Closer
#   elaboracao      troca para 'contratos' (o lead está passando os dados do contrato)
#   assinatura      troca para 'assinatura' ou contrato enviado (sem a troca de etapa perto, para não repetir)
#   assinado        contrato assinado (ou card movido para 'contrato_assinado' sem contrato da plataforma perto)
#   desqualificado  troca para 'desqualificado'
#   intervencao     IA pausada, sinais do lead e IA desligada pela equipe (os mesmos do sino)
#
# Troca de etapa só conta quando o lead MUDOU de etapa (etapa_de preenchida): a carga de leads antigos (Gasparotto,
# 11/12: 2.645 "desqualificados" e 444 "closer" em minutos) grava o lead já entrando na etapa, e isso não é novidade.
# Sem divisão "IA" x "equipe" aqui: para o cliente o resultado é sempre da equipe com a IA.
# =============================================================================================================

GRUPOS_FEED = ("novo", "qualificado", "elaboracao", "assinatura", "assinado", "desqualificado", "intervencao")
PERIODOS = ("hoje", "ontem", "7d", "30d", "todos")
TODOS_DIAS = 90

_ETAPA_GRUPO = {"closer": "qualificado", "contratos": "elaboracao", "assinatura": "assinatura",
                "contrato_assinado": "assinado", "desqualificado": "desqualificado"}

_SQL_FEED = """
with base as (
  select 'n:' || l.id::text as chave, 'lead_novo' as tipo, 'novo' as grupo, l.criado_em as momento, l.id as id_lead,
         null::uuid as id_usuario
    from agentesia_leads l
   where l.id_escritorio = $1::uuid and l.criado_em >= $2 and l.criado_em < $3
  union all
  select 't:' || le.id::text, 'etapa_' || le.etapa_para,
         case le.etapa_para when 'closer' then 'qualificado' when 'contratos' then 'elaboracao'
              when 'assinatura' then 'assinatura' when 'contrato_assinado' then 'assinado' else 'desqualificado' end,
         le.criado_em, le.id_lead, null::uuid
    from agentesia_lead_etapas le
   where le.id_escritorio = $1::uuid and le.criado_em >= $2 and le.criado_em < $3
     and le.etapa_para in ('closer', 'contratos', 'assinatura', 'contrato_assinado', 'desqualificado')
     and le.etapa_de is not null and le.etapa_de is distinct from le.etapa_para
     and le.origem is distinct from 'importacao_n8n'
     -- a troca para assinatura/assinado que veio do próprio contrato da plataforma já aparece pelo contrato
     and not (le.etapa_para in ('assinatura', 'contrato_assinado') and exists (
           select 1 from agentesia_contratos k
            where k.id_lead = le.id_lead and k.id_escritorio = le.id_escritorio
              and abs(extract(epoch from (case when le.etapa_para = 'assinatura' then k.gerado_em
                                               else coalesce(k.lead_assinou_em, k.assinado_em) end) - le.criado_em)) < 7200))
  union all
  select 'g:' || k.id::text, 'contrato_enviado', 'assinatura', k.gerado_em, k.id_lead, null::uuid
    from agentesia_contratos k
   where k.id_escritorio = $1::uuid and k.gerado_em >= $2 and k.gerado_em < $3
  union all
  select 's:' || k.id::text, 'contrato_assinado', 'assinado', coalesce(k.lead_assinou_em, k.assinado_em), k.id_lead,
         null::uuid
    from agentesia_contratos k
    join agentesia_leads l on l.id = k.id_lead
   where k.id_escritorio = $1::uuid and coalesce(k.lead_assinou_em, k.assinado_em) >= $2
     and coalesce(k.lead_assinou_em, k.assinado_em) < $3
     and not @@TESTE_LAWCHAT@@
  union all
  select 'e:' || ev.id::text, ev.tipo, 'intervencao', ev.criado_em, ev.id_lead, null::uuid
    from agentesia_eventos ev
   where ev.id_escritorio = $1::uuid and ev.criado_em >= $2 and ev.criado_em < $3 and ev.id_lead is not null
     and (ev.tipo = any($4::text[]) or (ev.tipo like 'sinal\\_%' and ev.tipo <> 'sinal_recusado'))
  union all
  select 'd:' || al.id::text, 'ia_desativada', 'intervencao', al.criado_em,
         coalesce(al.id_registro::text, al.depois -> 'leads' ->> 0)::uuid, al.id_usuario
    from agentesia_alteracoes al
   where al.id_escritorio = $1::uuid and al.acao = 'desligou_ia' and al.tabela = 'agentesia_leads'
     and al.criado_em >= $2 and al.criado_em < $3 and al.id_usuario is distinct from $5::uuid
     and coalesce(al.id_registro::text, al.depois -> 'leads' ->> 0) ~ '^[0-9a-fA-F-]{36}$'
),
itens as (
  select b.* from base b
    join agentesia_leads l on l.id = b.id_lead and l.id_escritorio = $1::uuid
   where b.momento is not null
)
"""


def _janela(periodo: str, agora: datetime) -> tuple[datetime, datetime]:
    """(início, fim) do período no fuso de Brasília. 'todos' = últimos TODOS_DIAS dias."""
    from app.notificacoes import fuso
    local = agora.astimezone(fuso(FUSO))
    meia_noite = local.replace(hour=0, minute=0, second=0, microsecond=0)
    fim = agora + timedelta(minutes=1)
    if periodo == "hoje":
        return meia_noite, fim
    if periodo == "ontem":
        return meia_noite - timedelta(days=1), meia_noite
    if periodo == "7d":
        return meia_noite - timedelta(days=6), fim
    if periodo == "30d":
        return meia_noite - timedelta(days=29), fim
    return agora - timedelta(days=TODOS_DIAS), fim


_ACAO_FEED = {
    "lead_novo": "chegou como lead novo",
    "etapa_closer": "virou lead qualificado",
    "etapa_contratos": "está passando os dados do contrato",
    "etapa_assinatura": "está na etapa de assinatura",
    "contrato_enviado": "recebeu o contrato para assinar",
    "contrato_assinado": "assinou o contrato",
    "etapa_contrato_assinado": "teve o contrato assinado",
    "etapa_desqualificado": "foi desqualificado",
    "ia_desativada": "teve a IA desativada na conversa",
}


def texto_feed(tipo: str, extra: str | None = None) -> str:
    """O que aconteceu, para vir depois do nome do lead ("Maria Souza virou lead qualificado")."""
    if tipo in _ACAO_FEED:
        return _ACAO_FEED[tipo] + (f" por {extra}" if tipo == "ia_desativada" and extra else "")
    if tipo.startswith("sinal_"):
        nome = NOMES_DE_EVENTO.get(f"sinal:{tipo.removeprefix('sinal_')}")
        if not nome:
            return "sinalizou algo para a equipe"
        return nome[5:] if nome.startswith("Lead ") else "sinalizou: " + nome[0].lower() + nome[1:]
    return _PAUSA_FEED.get(tipo, "teve a IA pausada na conversa")


_PAUSA_FEED = {
    "pediu_humano": "pediu para falar com uma pessoa (IA pausada)",
    "pediu_para_parar": "pediu para parar (a IA saiu da conversa)",
    "lead_suspeito": "parece robô, repetição ou só figurinhas (IA pausada)",
    "analise_manual": "precisa de análise da equipe (IA pausada)",
    "trava_persistente": "travou a conversa e precisa da equipe (IA pausada)",
    "pedido_repetido": "repetiu o mesmo pedido (IA pausada)",
    "fora_do_tema_repetido": "saiu do tema do atendimento (IA pausada)",
}


# 12/12 (dono): contrato de número de teste da LawChat não aparece na Central (era o "1 assinado" da Baruffi).
_SQL = _SQL.replace("@@TESTE_LAWCHAT@@", lead_da_lawchat("l"))
_SQL_FEED = _SQL_FEED.replace("@@TESTE_LAWCHAT@@", lead_da_lawchat("l"))

_SEM_RESPOSTA = """(i.tipo = any($6::text[]) or i.tipo like 'sinal\\_%')
       and not exists (select 1 from agentesia_mensagens m where m.id_lead = i.id_lead and m.id_escritorio = $1::uuid
                         and m.autor = 'humano' and m.enviada_em >= i.momento)"""


@api.get("/feed")
async def feed(pedido: Request, periodo: str = "hoje", grupos: str | None = None, antes: datetime | None = None,
               esperando: bool = False, limite: int = Query(50, ge=1, le=200), contar: bool = True,
               ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Lista (mais novas primeiro) + quantas de cada grupo no período, quantas por hora do dia e quem está esperando a
    equipe. `grupos` = lista separada por vírgula (vazio = todos); `antes` = para "carregar mais" (momento do último
    item já mostrado); `esperando` = só o que pede ação e ninguém da equipe respondeu (últimos 7 dias, qualquer período).
    `contar=false` = só a lista, sem contagens, horas e esperando (a faixa de avisos do Atendimento, que repete a cada
    20 s por pessoa: 1 consulta em vez de 4).

    "Esperando" (o círculo grande da tela): leads com aviso que pede ação (IA pausada, pediu atendente, sinais) nos
    últimos JANELA_DIAS dias sem mensagem da equipe depois do aviso; conta leads, não avisos."""
    pool = _repo(pedido).pool
    id_escritorio = ctx.escritorio()
    agora = datetime.now(timezone.utc)
    periodo = periodo if periodo in PERIODOS else "hoje"
    inicio, fim = _janela(periodo, agora)
    filtro = [g for g in (grupos or "").split(",") if g in GRUPOS_FEED] or list(GRUPOS_FEED)
    teto = fim
    if antes is not None:
        antes = antes if antes.tzinfo else antes.replace(tzinfo=timezone.utc)
        teto = min(fim, antes)
    pedem = sorted(PEDEM_ACAO)
    params = (id_escritorio, inicio, fim, list(PAUSAS), ctx.id_usuario)
    params_espera = (id_escritorio, agora - timedelta(days=JANELA_DIAS), fim, list(PAUSAS), ctx.id_usuario)
    filtro_lista = f"i.grupo = any($7::text[]) and i.momento < $8" + (f" and {_SEM_RESPOSTA}" if esperando else "")
    lista_params = (params_espera if esperando else params) + (pedem, filtro, teto, limite + 1)
    lista = pool.fetch(
        _SQL_FEED + f"""
            select i.chave, i.tipo, i.grupo, i.momento, i.id_lead, c.nome, c.telefone_normalizado as telefone,
                   a.nome as agente, l.id_sessao_helena as sessao,
                   u.nome as quem,
                   (select max(m.enviada_em) from agentesia_mensagens m
                     where m.id_lead = i.id_lead and m.id_escritorio = $1::uuid and m.autor = 'humano') as ultima_equipe
              from itens i
              join agentesia_leads l on l.id = i.id_lead
              join agentesia_contatos c on c.id = l.id_contato
              left join agentesia_agentes a on a.id = l.id_agente
              left join agentesia_usuarios u on u.id = i.id_usuario
             where $6::text[] is not null and {filtro_lista}
             order by i.momento desc, i.chave limit $9""",
        *lista_params)
    linhas, contagem, horas, espera = (await lista, [], [], None) if not contar else await asyncio.gather(
        lista,
        pool.fetch(_SQL_FEED + " select grupo, count(*)::int as n from itens group by grupo", *params),
        pool.fetch(_SQL_FEED + f""" select extract(hour from i.momento at time zone '{FUSO}')::int as hora, i.grupo,
                                          count(*)::int as n
                                     from itens i where i.grupo = any($6::text[]) group by 1, 2""", *params, filtro),
        pool.fetchrow(_SQL_FEED + f""" select count(distinct i.id_lead)::int as leads, min(i.momento) as mais_antiga
                                         from itens i where {_SEM_RESPOSTA}""", *params_espera, pedem))
    mais = len(linhas) > limite
    itens = []
    for linha in linhas[:limite]:
        nome = (linha["nome"] or "").strip() or "Lead sem nome"
        itens.append({
            "id": linha["chave"], "tipo": linha["tipo"], "grupo": linha["grupo"], "nome": nome,
            "acao": texto_feed(linha["tipo"], linha["quem"]), "agente": linha["agente"],
            "telefone": linha["telefone"], "momento": _iso(linha["momento"]), "id_lead": str(linha["id_lead"]),
            "sessao": str(linha["sessao"]) if linha["sessao"] else None,
            "precisa": pede_acao(linha["tipo"]) and (linha["ultima_equipe"] is None or linha["ultima_equipe"] < linha["momento"]),
        })
    por_hora = [{g: 0 for g in GRUPOS_FEED} for _ in range(24)]
    for h in horas:
        por_hora[h["hora"] % 24][h["grupo"]] = h["n"]
    return {"itens": itens, "mais": mais, "contagem": {g: 0 for g in GRUPOS_FEED} | {r["grupo"]: r["n"] for r in contagem},
            "por_hora": por_hora, "esperando": {"leads": espera["leads"] if espera else 0,
                                                "mais_antiga": _iso(espera["mais_antiga"]) if espera else None},
            "periodo": periodo, "inicio": _iso(inicio), "agora": _iso(agora)}
