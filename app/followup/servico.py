"""Follow-up contra o banco: agendar, cancelar e o disparador (roda em segundo plano no servidor).

A cada AGENTESIA_FOLLOWUP_INTERVALO_S (padrão 60 s) o disparador:
1. reserva até 5 envios vencidos ("for update skip locked": dois servidores nunca pegam o mesmo);
2. confere TUDO de novo na hora (lead respondeu? equipe falou? lead pausado/encerrado/desqualificado? IA ou agente
   desligado? saldo acabou? limite de tentativas? fora do horário? intervalo mínimo?);
3. monta o plano do toque (agente.planejar): o ponto de contato pelo tempo, o que já foi enviado neste silêncio e as
   abordagens que ainda servem para o lead; o agente de follow-up (agente.py) DECIDE: enviar (e em qual abordagem),
   adiar (o lead pediu para ser chamado depois) ou não enviar;
4. o agente do lead (o da etapa atual, com a voz dele) escreve a mensagem (ou sai o texto fixo / modelo aprovado);
   a abordagem fica gravada (evento followup_estrategia): é a memória que impede repetir e a base da medição;
5. confere de novo logo antes de enviar, envia pela conta do escritório, grava na conversa (memória da IA), deixa a
   nota "Follow-up N de T enviado" no atendimento e agenda o passo seguinte (ou, no fim, a desistência).

Regras da OAB e da Meta (regras.py): quem nunca respondeu à IA recebe no máximo `max_toques_sem_resposta`; o penúltimo
toque oferece parar; pedido para parar na última mensagem do lead cancela tudo (lead_pediu_para_parar). O aviso de lead parado saiu (dono, 14/12).

Depois de cada turno o agendar também chama o gancho da nota do lead (automacoes.depois_do_turno).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.canal.helena import normalizar_telefone
from app.canal.helena_conta import ErroHelenaApi, HelenaConta
from app.cerebro import burnout
from app.followup import agente as agente_fu, estrategia, regras
from app.modelo import ErroModelo, Modelo

log = logging.getLogger("agentesia.followup")
RESERVA_MIN = 15
MAX_TENTATIVAS = 3
# 13/12 (varredura): a reserva "Passando para saber se ficou alguma dúvida" saía igual ao toque genérico que os ângulos
# por etapa vieram trocar. A reserva só retoma a conversa, sem pergunta de "dúvida".
# 20/12: só sai se não sobrou nenhuma mensagem pronta nova para o lead (estrategia.reserva).
TEXTO_RESERVA = "Oi{virgula}{nome}! Suas respostas continuam guardadas aqui comigo.\n\nPodemos seguir de onde paramos?"
# "Obrigado", "ok", emoji: cortesia depois de um pedido de tempo não desfaz a pausa (13/12, Coelho: "🤝 obrigado" apagou a
# pausa de 30 dias e a cadência normal voltou no dia seguinte).
_SO_CORTESIA = re.compile(r"^(?:\W|_|ok|okay|blz|beleza|obrigad[oa]|obg|valeu|vlw|ta|ta bom|certo|combinado|amem|"
                          r"deus abencoe|tmj|show|top|joia|sim|s)*$")

# 14/12 (Elson, b365da17): o lembrete da ZapSign saiu às 12:34 e o follow-up da IA às 13:05, o mesmo recado duas vezes
# em 30 min. Depois do lembrete da automação de assinatura, o follow-up da IA espera estas horas.
HORAS_DEPOIS_DO_LEMBRETE_DE_ASSINATURA = 3.0


# O "sim" a uma pergunta do atendimento é resposta, não cortesia: o lead voltou a conversar.
_ACEITOU_A_PERGUNTA = re.compile(r"^(?:sim|pode|quero|claro|aceito|vamos|bora|podemos|com certeza)\b")


def _so_cortesia(texto: Any) -> bool:
    from app.cerebro import espera

    return bool(_SO_CORTESIA.match(regras._sem_acento(str(texto or "")).strip())) or espera.so_confirmou(texto)


def _voltou_a_conversar(mensagens: list[Any], desde: datetime) -> bool:
    """Depois do pedido de tempo, o lead disse algo além de "ok" e "obrigado"? 27/12 (Sousa & Costa 35137c7c): "Obgdo 🙌" acabava
    com a pausa, e o lembrete do contrato saiu antes da hora que ele tinha marcado."""
    from app.cerebro import espera

    perguntou = False
    for m in mensagens:
        texto = str(m["texto"] or "")
        if m.get("autor", "lead") != "lead":
            perguntou = perguntou or espera.pergunta_do_roteiro(texto)
            continue
        if not _so_cortesia(texto) or perguntou and _ACEITOU_A_PERGUNTA.match(regras._sem_acento(texto).strip()) \
                or espera.so_saudacao(texto) and m.get("enviada_em") and m["enviada_em"] - desde >= timedelta(hours=2):
            return True
        perguntou = False
    return False


async def pausa_do_lead_ate(conexao: Any, id_lead: Any, agora_: datetime | None = None) -> datetime | None:
    """Fim da pausa que o lead pediu ("até a tarde te respondo", evento pausa_temporaria do turno) se ela ainda vale:
    não venceu e, depois dela, o lead só mandou cortesia ("ok", "obrigado"). None = sem pausa valendo. É a mesma pausa
    que adia o follow-up da IA; aqui ela segura também os lembretes da assinatura (14/12, Alves 4e003cd7)."""
    linha = await conexao.fetchrow(
        """select criado_em, detalhe from agentesia_eventos where id_lead = $1::uuid and tipo = 'pausa_temporaria'
           order by criado_em desc limit 1""", str(id_lead))
    if not linha:
        return None
    detalhe = linha["detalhe"]
    if isinstance(detalhe, str):
        try:
            detalhe = json.loads(detalhe or "{}")
        except ValueError:
            detalhe = {}
    try:
        horas = float((detalhe or {}).get("horas") or 0)
    except (TypeError, ValueError):
        horas = 0.0
    fim = linha["criado_em"] + timedelta(hours=horas)
    if horas <= 0 or fim <= (agora_ or agora()):
        return None
    depois = await conexao.fetch(
        """select autor, coalesce(nullif(btrim(texto), ''), texto_extraido) as texto, enviada_em from agentesia_mensagens
           where id_lead = $1::uuid and enviada_em > $2 order by enviada_em""", str(id_lead), linha["criado_em"])
    if _voltou_a_conversar(depois, linha["criado_em"]):
        return None                                   # o lead voltou a conversar: a pausa acabou
    return fim


async def ultimo_lembrete_de_assinatura(conexao: Any, id_lead: Any) -> datetime | None:
    """Quando a automação de assinatura (lembrete da ZapSign) mandou o último lembrete a este lead."""
    return await conexao.fetchval(
        """select max(atualizado_em) from agentesia_acoes where id_lead = $1::uuid and tipo = 'lembrar_assinatura'
           and situacao = 'feita' and resultado ->> 'lembrete' = 'enviado'""", str(id_lead))


ESQUEMA = agente_fu.ESQUEMA_MENSAGENS
INTERVALO_PADRAO_S = 60.0
# 20/12: a conversa foi para o GPT-6 Luna em 14/12 e o follow-up tinha ficado no GPT-4.1 mini (pior e 4 vezes mais caro).
MODELO_PADRAO = "gpt-6-luna"
FALHAS_PARA_PAUSAR = 4
ERROS_DO_PROVEDOR = frozenset({"sem_conexao", "provedor_fora_do_ar", "limite_de_uso", "sem_credito", "chave_recusada", "sem_permissao"})
PAUSA_DA_IA_MIN = 10
LOTE = 8                             # toques por rodada
CONTAS_AO_MESMO_TEMPO = 4            # escritórios em paralelo; dentro do mesmo escritório, um por vez
RODADAS_POR_CICLO = 12               # fila cheia (segunda às 8 h): emenda as rodadas em vez de esperar 60 s entre elas
HISTORICO = 40                       # mensagens da conversa que os dois agentes leem
NOTA_ENVIO = "🔁 Follow-up {n} de {total} enviado às {hora} pelo agente {agente} (etapa {etapa})."
NOTA_ABORDAGEM = " Abordagem: {abordagem}."
# 27/12 (dono, painel de comandos): a equipe LawChat escolheu o dia e a hora do toque. É ordem: nada o empurra para
# outro dia. As regras que protegem o lead (parou, recusou, assinou, desqualificado...) seguem valendo.
MOTIVO_DA_EQUIPE = "agendado_pela_equipe"
COM_DATA_MARCADA = ("lead_pediu_para_esperar", MOTIVO_DA_EQUIPE)      # o dia veio do lead ou da equipe


class IAIndisponivel(Exception):
    """O provedor de IA não respondeu: o toque espera e tenta de novo, em vez de sair um texto de robô (18/12: 166 leads
    receberam "Sigo aqui para continuar o seu atendimento" quando o crédito da IA acabou)."""


async def tem_mensagem_agendada(conexao: Any, id_escritorio: Any, telefone: str | None) -> bool:
    """O contato tem mensagem na fila do Mensagem Agendada (ainda por sair) ou está numa sequência rodando? Sem a
    migração 029 (tabelas do agendador), responde não."""
    if not telefone:
        return False
    try:
        return bool(await conexao.fetchval(
            """select exists(select 1 from agentesia_agendador_itens where id_escritorio = $1::uuid and telefone = $2
                             and situacao in ('pendente', 'aguardando', 'enviando'))
                   or exists(select 1 from agentesia_agendador_execucoes where id_escritorio = $1::uuid and telefone = $2
                             and situacao = 'ativa')""", str(id_escritorio), telefone))
    except asyncpg.UndefinedTableError:
        return False


def _fuso() -> Any:
    from app.notificacoes import fuso
    return fuso()


def agora() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ agendar / cancelar
async def cancelar(pool: asyncpg.Pool, id_lead: str, motivo: str) -> int:
    resultado = await pool.execute(
        """update agentesia_followups set situacao = 'cancelado', motivo = $2
           where id_lead = $1::uuid and situacao in ('pendente', 'reservado')""", id_lead, motivo)
    return int(resultado.split()[-1])


async def adiar(pool: asyncpg.Pool, id_lead: str, horas: float, depois_de: datetime) -> int:
    """Resposta automática do WhatsApp do lead: o follow-up pendente fica `horas` para depois e a base passa para a hora
    dela, para a resposta automática não contar como fala do lead (o envio cancela se o lead falou depois da base)."""
    resultado = await pool.execute(
        """update agentesia_followups set agendado_para = agendado_para + make_interval(secs => $2),
                  base = greatest(base, $3)
           where id_lead = $1::uuid and situacao = 'pendente'""", id_lead, float(horas) * 3600, depois_de)
    return int(resultado.split()[-1])


async def adiar_ate(pool: asyncpg.Pool, id_lead: str, quando: datetime, depois_de: datetime) -> int:
    """O lead pediu um tempo: o follow-up pendente não sai antes de `quando`. 31/12: somar as horas ao horário já levado para a
    abertura do dia seguinte jogava "te retorno amanhã à tarde" para a manhã de depois de amanhã."""
    resultado = await pool.execute(
        """update agentesia_followups set agendado_para = greatest(agendado_para, $2), base = greatest(base, $3)
           where id_lead = $1::uuid and situacao = 'pendente'""", id_lead, quando, depois_de)
    return int(resultado.split()[-1])


async def no_dia_combinado(pool: asyncpg.Pool, id_lead: str, quando: datetime, depois_de: datetime) -> datetime | None:
    """Dono, 19/12: o lead pediu para falar em outro dia ("segunda", "daqui uns dias"). O follow-up pendente pula os toques
    curtos: vira o de 24 h, no dia combinado (no expediente). Os seguintes contam a partir dele (_proximo)."""
    async with pool.acquire() as conexao, conexao.transaction():
        lead = await _contexto_do_lead(conexao, id_lead)
        if not lead:
            return None
        config = regras.Config.de(lead["config_agente"].get("followup"))
        momento = regras.ajustar_ao_horario(quando, config, str(id_lead))
        return await conexao.fetchval(
            """update agentesia_followups set passo = $2, agendado_para = $3, base = greatest(base, $4), motivo = 'lead_pediu_para_esperar'
               where id_lead = $1::uuid and situacao = 'pendente' returning agendado_para""",
            id_lead, regras.passo_de_outro_dia(config), momento, depois_de)


async def passo_da_equipe(conexao: Any, lead: dict[str, Any], config: regras.Config, quando: datetime) -> int | None:
    """Em que ponto da cadência entra o toque que a equipe marcou: com um dia ou mais de silêncio, o de 24 h (a mesma régua
    do dia combinado com o lead); se neste silêncio já saiu toque, o seguinte ao último. None: o lead nunca respondeu e já
    recebeu o máximo que a OAB e a Meta permitem."""
    respondeu = await respondeu_a_ia(conexao, lead["id"])
    total, fala = config.total_de_toques(respondeu), lead.get("ultima_mensagem_lead_em")
    enviados = await conexao.fetch(
        """select passo, enviado_em from agentesia_followups where id_lead = $1 and situacao = 'enviado'
             and motivo is distinct from 'desistencia'""", lead["id"])
    if total < 1 or not respondeu and config.max_sem_resposta and len(enviados) >= total:
        return None
    neste_silencio = [e["passo"] for e in enviados if not fala or e["enviado_em"] and e["enviado_em"] > fala]
    outro_dia = not fala or quando - fala >= timedelta(hours=regras.HORAS_OUTRO_DIA)
    return min(max(regras.passo_de_outro_dia(config) if outro_dia else 0, max(neste_silencio, default=-1) + 1), total - 1)


async def agendar_pela_equipe(pool: asyncpg.Pool, id_lead: str, quando: datetime) -> dict[str, Any]:
    """Painel de comandos: a equipe escolheu o dia e a hora do follow-up que a IA escreve. Troca o toque que esperava (um só
    por lead) por este, dentro do expediente do follow-up. {"feito": True, "quando", "passo", "antes"} ou {"feito": False,
    "motivo"}: lead_inexistente, saindo_agora (o disparador já reservou o que esperava) ou limite_sem_resposta."""
    async with pool.acquire() as conexao, conexao.transaction():
        if not await conexao.fetchval("select 1 from agentesia_leads where id = $1::uuid for update", id_lead):
            return {"feito": False, "motivo": "lead_inexistente"}
        lead = await _contexto_do_lead(conexao, id_lead)
        assert lead is not None
        config = regras.Config.de(lead["config_agente"].get("followup"))
        momento = regras.ajustar_ao_horario(quando, config, str(id_lead))
        passo = await passo_da_equipe(conexao, lead, config, momento)
        if passo is None:
            return {"feito": False, "motivo": "limite_sem_resposta"}
        antes = await conexao.fetchrow(
            """update agentesia_followups set situacao = 'cancelado', motivo = 'trocado_pela_equipe'
               where id_lead = $1::uuid and situacao = 'pendente' returning passo, agendado_para""", id_lead)
        marcado = await conexao.fetchval(
            """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, motivo)
               values ($1, $2, $3, $4, now(), $5, $6) on conflict do nothing returning agendado_para""",
            lead["id_escritorio"], lead["id"], lead["id_agente"], passo, momento, MOTIVO_DA_EQUIPE)
        if marcado is None:                               # um por lead: o que estava lá já foi reservado para sair
            return {"feito": False, "motivo": "saindo_agora"}
        return {"feito": True, "quando": marcado, "passo": passo, "antes": dict(antes) if antes else None}


def _lista(valor: Any) -> list[Any]:
    """jsonb de agentesia_followups.mensagens (lista, ou texto JSON) como lista."""
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            return []
    return valor if isinstance(valor, list) else []


# 13/12: a migração (n8n/Weaver) agendou toques com a base antiga (última fala da IA em 29/11 a 06/12) e 63 deles iam
# sair juntos na segunda às 08h para leads calados há semanas. Toque do SDR que já passou mais de 3 dias da hora dele não
# sai (vira conversa fria, risco para o número). Do Closer em diante (lead quente, decisão do dono) sai mesmo atrasado.
HORAS_TOQUE_VELHO = 72
ETAPAS_DE_TOPO = ("sdr", "periododegraca")


def toque_velho_do_sdr(f: dict[str, Any], etapa: str | None, config: regras.Config, agora_: datetime | None = None) -> bool:
    if (etapa or "sdr") not in ETAPAS_DE_TOPO or f["passo"] >= len(config.passos):
        return False
    if f.get("motivo") in COM_DATA_MARCADA:
        return False                 # 20/12: "semana que vem a gente conversa" era cancelado justamente no dia combinado
    devido = f["base"] + timedelta(hours=config.passos[f["passo"]].apos_horas)
    return ((agora_ or agora()) - devido) > timedelta(hours=HORAS_TOQUE_VELHO)


async def ultima_do_lead(conexao: Any, id_lead: Any) -> str | None:
    return await conexao.fetchval(
        """select coalesce(nullif(btrim(texto), ''), texto_extraido) from agentesia_mensagens
           where id_lead = $1::uuid and autor = 'lead' order by enviada_em desc limit 1""", str(id_lead))


async def respondeu_a_ia(conexao: Any, id_lead: Any) -> bool:
    """O lead já mandou alguma mensagem depois da primeira mensagem da IA? (quem nunca respondeu tem menos toques)"""
    return bool(await conexao.fetchval(
        """select exists(select 1 from agentesia_mensagens m where m.id_lead = $1::uuid and m.autor = 'lead'
                         and m.enviada_em > (select min(i.enviada_em) from agentesia_mensagens i
                                             where i.id_lead = $1::uuid and i.autor = 'ia'))""", str(id_lead)))


async def _contexto_do_lead(conexao: Any, id_lead: str) -> dict[str, Any] | None:
    linha = await conexao.fetchrow(
        """select l.id, l.id_escritorio, l.id_agente, l.estado, l.ultima_mensagem_lead_em, l.id_sessao_helena,
                  ct.nome, ct.telefone_normalizado, ca.tipo as tipo_canal, ca.id_canal_helena, ca.numero_normalizado as numero_canal,
                  ag.config as config_agente, ag.situacao as situacao_agente, ag.modo, ag.numeros_teste, ag.nome as nome_agente,
                  ag.produto, et.codigo as etapa, et.tipo as tipo_etapa, et.instrucao as instrucao_etapa,
                  es.nome as escritorio, es.ia_desligada, es.situacao as situacao_escritorio, es.config as config_escritorio
           from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato
           join agentesia_canais ca on ca.id = l.id_canal
           join agentesia_escritorios es on es.id = l.id_escritorio
           left join agentesia_agentes ag on ag.id = l.id_agente
           left join agentesia_agente_etapas et on et.id = l.id_etapa
           where l.id = $1::uuid""", id_lead)
    if not linha:
        return None
    lead = dict(linha)
    # Teste real (07/12, Elson): o follow-up saiu "Oi, Lawchat!" com o nome do contato no WhatsApp. O nome que o lead
    # disse na conversa (fato "nome", ou o nome completo do contrato) é o único usado nos textos; sem ele, o texto sai sem
    # nome. O do contato fica só para o modelo oficial do WhatsApp, que exige a variável preenchida.
    lead["nome_contato"] = lead.get("nome")
    lead["nome"] = None
    from app.cerebro.catalogo import nome_valido
    ditos = await conexao.fetch(
        """select valor #>> '{}' as valor from agentesia_lead_fatos
           where id_lead = $1::uuid and chave in ('nome', 'nome_completo') and substituido_em is null
             and coalesce(valor #>> '{}', '') <> ''
           order by (chave = 'nome') desc, criado_em desc""", id_lead) or []
    dito = next((v for v in (nome_valido(d["valor"]) for d in ditos) if v), None)
    if dito:
        lead["nome"] = dito
    anotados = await conexao.fetch(
        """select chave, valor #>> '{}' as valor from agentesia_lead_fatos
           where id_lead = $1::uuid and chave not like '\\_%' and substituido_em is null order by criado_em""", id_lead) or []
    lead["fatos_ditos"] = {a["chave"]: a["valor"] for a in anotados if "chave" in a.keys()}
    outros = {str(lead["fatos_ditos"].get(c) or "").split(" ")[0].lower() for c in ("acidentado_nome", "beneficiario_nome", "nome_menor")}
    if lead["nome"] and lead["nome"].split(" ")[0].lower() in outros:
        lead["nome"] = None                           # 20/12: a esposa era chamada pelo nome do marido; na dúvida, sem nome
    for chave in ("config_agente", "config_escritorio"):
        if isinstance(lead.get(chave), str):
            lead[chave] = json.loads(lead[chave] or "{}")
        lead[chave] = lead.get(chave) or {}
    from app import ajustes
    lead["instrucao_etapa"] = ajustes.instrucao(lead["config_agente"], lead.get("etapa"), lead.get("instrucao_etapa"))
    return lead


def _etapas_de_conversa(lead: dict[str, Any]) -> set[str]:
    """Etapas em que o follow-up vale por padrão. Desqualificado fica de fora (no catálogo é um papel de conversa, e o
    lead que acabou de ouvir que não tem direito recebia "ainda tem interesse?"); listado em config.etapas, vale."""
    from app.cerebro import produto as produtos
    produto = produtos.carregar(lead.get("produto"), lead.get("config_agente"))
    return {e.codigo for e in produto.etapas if e.tipo == "conversa" and e.codigo != "desqualificado"}


def _e_auxilio_acidente(lead: dict[str, Any]) -> bool:
    texto = (str(lead.get("produto") or "") + str((lead.get("config_agente") or {}).get("catalogo") or "")).lower()
    return "acidente" in texto


ETAPAS_DE_VENDA = ("sdr", "periododegraca", "closer")


def _caso_que_nao_cabe(lead: dict[str, Any]) -> str | None:
    """Fato anotado que desqualifica (régua do dono), com o lead ainda em etapa de venda."""
    if lead.get("etapa") not in ETAPAS_DE_VENDA:
        return None
    fatos = lead.get("fatos_ditos") or {}
    if str(fatos.get("tem_advogado_no_caso")) == "sim":
        return "o lead disse que já tem advogado neste caso"
    if _e_auxilio_acidente(lead) and str(fatos.get("aposentado")) == "sim":
        return "o lead disse que já é aposentado"
    if _e_auxilio_acidente(lead) and str(fatos.get("ja_recebe_auxilio_acidente")) == "sim":
        return "o lead disse que já recebe o auxílio-acidente"
    return None


def _nome_da_etapa(lead: dict[str, Any]) -> str:
    from app.cerebro import produto as produtos
    codigo = lead.get("etapa") or ""
    try:
        produto = produtos.carregar(lead.get("produto"), lead.get("config_agente"))
        return next((e.nome for e in produto.etapas if e.codigo == codigo), codigo) or "conversa"
    except Exception:
        return codigo or "conversa"


async def agendar(pool: asyncpg.Pool, id_lead: str, base: datetime) -> datetime | None:
    """Depois de cada resposta da IA: troca o follow-up pendente pelo primeiro passo a partir de agora. Depois (fora da
    transação, sem derrubar o agendamento) roda o gancho de fim de turno: a nota do lead."""
    quando = await _agendar(pool, id_lead, base)
    from app import automacoes
    try:
        await automacoes.depois_do_turno(pool, str(id_lead))
    except Exception:                                  # a nota do lead nunca atrapalha o follow-up
        log.exception("falha ao calcular a nota do lead %s", id_lead)
    return quando


async def _agendar(pool: asyncpg.Pool, id_lead: str, base: datetime) -> datetime | None:
    async with pool.acquire() as conexao, conexao.transaction():
        lead = await _contexto_do_lead(conexao, id_lead)
        pausa_antes = await conexao.fetchval(
            """select max(agendado_para) from agentesia_followups
               where id_lead = $1::uuid and situacao in ('pendente', 'reservado')""", id_lead)
        await conexao.execute(
            """update agentesia_followups set situacao = 'cancelado', motivo = 'nova_resposta_da_ia'
               where id_lead = $1::uuid and situacao in ('pendente', 'reservado')""", id_lead)
        if not lead:
            return None
        config = regras.Config.de(lead["config_agente"].get("followup"))
        if not config.ativo or lead["estado"] != "ativo" or not config.vale_para(lead["etapa"], _etapas_de_conversa(lead)):
            return None
        ultima = await ultima_do_lead(conexao, id_lead)
        if regras.pediu_para_parar(ultima):
            # Pediu para parar: não agenda e deixa marcado (o painel mostra o motivo na lista do follow-up).
            await conexao.execute(
                """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, motivo)
                   values ($1, $2, $3, 0, $4, $4, 'cancelado', 'lead_pediu_para_parar')""",
                lead["id_escritorio"], lead["id"], lead["id_agente"], base)
            return None
        quando = regras.horario_do_passo(base, 0, config, str(id_lead), oficial=lead["tipo_canal"] == "oficial",
                                         fala_do_lead=lead["ultima_mensagem_lead_em"])
        if quando is None:
            return None
        passo, sem_pausa = 0, quando
        maior = max((p.apos_horas for p in config.passos), default=0)
        if pausa_antes and pausa_antes > quando + timedelta(hours=maior) and _so_cortesia(ultima):
            quando = pausa_antes            # pausa pedida pelo lead continua: só cortesia depois dela
        if (fim_da_pausa := await pausa_do_lead_ate(conexao, id_lead)) and fim_da_pausa > quando:
            # 14/12 (Elson, b365da17): "Vou abrir na hora do almoço" (pausa de 4 h) + "Ok" e o follow-up voltou para 1 h
            # depois (a regra acima só guarda pausa mais longa que a cadência). Pausa curta também vale até o fim.
            quando = fim_da_pausa
        if quando != sem_pausa and quando - base >= timedelta(hours=regras.HORAS_OUTRO_DIA - 1):
            passo = regras.passo_de_outro_dia(config)     # "segunda a gente fala" + "ok": continua o de 24 h, na segunda
            quando = regras.ajustar_ao_horario(quando, config, str(id_lead))
        await conexao.execute(
            """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
               values ($1, $2, $3, $6, $4, $5)""", lead["id_escritorio"], lead["id"], lead["id_agente"], base, quando, passo)
        return quando


async def reprogramar_do_agente(pool: asyncpg.Pool, id_agente: str, antes: dict[str, Any] | None,
                                depois: dict[str, Any] | None) -> dict[str, int]:
    """Depois de salvar a cadência: os follow-ups já agendados (pendentes) deste agente passam a seguir a nova.

    - toque que ainda existe na cadência nova: novo horário (base + tempo novo, dentro do horário permitido), menos o
      adiado a pedido do lead;
    - toque que deixou de existir (cadência encurtou): cancelado com motivo 'cadencia_alterada';
    - desistência agendada (passo = nº de toques antigo): segue só se a desistência continua ligada (vira o passo da
      desistência na cadência nova); desligada, é cancelada.
    Reservados (sendo enviados agora) não mudam. Follow-up desligado: quem chama já cancelou tudo."""
    novo = regras.Config.de(depois)
    if not novo.ativo:
        return {"reprogramados": 0, "cancelados": 0}
    antigo = regras.Config.de(antes)
    linhas = await pool.fetch(
        """select f.id, f.id_lead, f.passo, f.base, f.agendado_para, f.motivo, f.criado_em, c.tipo as tipo_canal,
                  l.ultima_mensagem_lead_em from agentesia_followups f join agentesia_leads l on l.id = f.id_lead
           left join agentesia_canais c on c.id = l.id_canal where f.id_agente = $1::uuid and f.situacao = 'pendente'""", id_agente)
    reprogramados = cancelados = 0
    for r in linhas:
        if r["passo"] >= len(antigo.passos):                 # era a desistência
            if not novo.desistir_ativo:
                await pool.execute("update agentesia_followups set situacao = 'cancelado', motivo = 'cadencia_alterada' "
                                   "where id = $1 and situacao = 'pendente'", r["id"])
                cancelados += 1
                continue
            # A desistência foi agendada logo depois do último toque (criado_em): segue o tempo e o horário novos
            # (antes só o passo mudava e o "desistir após X h" novo não valia para quem já estava esperando).
            quando = r["agendado_para"]
            if r["motivo"] not in COM_DATA_MARCADA:
                quando = regras.ajustar_ao_horario(r["criado_em"] + timedelta(hours=novo.desistir_apos_horas), novo,
                                                   str(r["id_lead"]))
                quando = max(quando, r["criado_em"] + timedelta(minutes=novo.intervalo_minimo_min))
            if r["passo"] != len(novo.passos) or abs((quando - r["agendado_para"]).total_seconds()) >= 60:
                await pool.execute("update agentesia_followups set passo = $2, agendado_para = $3 "
                                   "where id = $1 and situacao = 'pendente'", r["id"], len(novo.passos), quando)
                reprogramados += 1
            continue
        oficial = r["tipo_canal"] == "oficial"
        if oficial and r["passo"] == regras.toque_da_janela(antigo) and r["agendado_para"] <= regras.fim_da_janela(
                r["ultima_mensagem_lead_em"] or r["base"]) and regras.toque_da_janela(novo) == r["passo"]:
            continue                                        # já está na vaga antes de a janela de 24 h fechar
        quando = regras.horario_do_passo(r["base"], r["passo"], novo, str(r["id_lead"]), oficial=oficial,
                                         fala_do_lead=r["ultima_mensagem_lead_em"])
        if quando is not None and 0 < r["passo"] < len(novo.passos):
            # Toque do meio: a mesma folga do _proximo, contada do envio do toque anterior (criado_em): metade do
            # espaço da cadência e o intervalo mínimo. Sem isso, encurtar a cadência mandava dois lembretes seguidos.
            metade = (novo.passos[r["passo"]].apos_horas - novo.passos[r["passo"] - 1].apos_horas) / 2
            quando = max(quando, regras.ajustar_ao_horario(r["criado_em"] + timedelta(hours=metade), novo,
                                                           f"{r['id_lead']}:{r['passo']}"))
            quando = max(quando, r["criado_em"] + timedelta(minutes=novo.intervalo_minimo_min))
        if quando is not None and r["motivo"] in COM_DATA_MARCADA:
            continue                                        # o lead pediu para esperar (ou a equipe marcou): guarda o dia
        if quando is None:
            await pool.execute("update agentesia_followups set situacao = 'cancelado', motivo = 'cadencia_alterada' "
                               "where id = $1 and situacao = 'pendente'", r["id"])
            cancelados += 1
        elif abs((quando - r["agendado_para"]).total_seconds()) >= 60:
            await pool.execute("update agentesia_followups set agendado_para = $2 where id = $1 and situacao = 'pendente'",
                               r["id"], quando)
            reprogramados += 1
    return {"reprogramados": reprogramados, "cancelados": cancelados}


# ------------------------------------------------------------------ disparador
async def motivo_para_nao_mandar(pool: Any, f: dict[str, Any], lead: dict[str, Any], config: regras.Config) -> str | None:
    """Por que o toque `f` não pode sair agora (None = pode). Usado pelo disparador e pela vigia (volta depois da equipe)."""
    if not config.ativo:
        return "followup_desligado"
    if lead["estado"] != "ativo":
        return f"lead_{lead['estado']}"
    if lead["ia_desligada"] or lead["situacao_escritorio"] != "ativo":
        return "ia_desligada_no_escritorio"
    if lead["situacao_agente"] != "ativo":
        return "agente_pausado"
    if lead["modo"] == "teste":
        teste = {normalizar_telefone(n) for n in list(lead["numeros_teste"] or []) + list(lead["config_escritorio"].get("numeros_teste") or [])}
        if lead["telefone_normalizado"] not in teste:
            return "modo_teste"
    if lead["etapa"] == "desqualificado":
        return "lead_desqualificado"
    if regras.pediu_para_parar(await ultima_do_lead(pool, f["id_lead"])):
        return "lead_pediu_para_parar"
    if lead["etapa"] == "contrato_assinado" or await pool.fetchval(
            "select 1 from agentesia_contratos where id_lead = $1 and situacao = 'assinado' limit 1", f["id_lead"]):
        return "contrato_assinado"
    # 23/12 (Cleyton 23e5541a): a equipe pôs o card em "assinado", o lembrete saiu mesmo assim, o lead respondeu e a IA, que não
    # atende quem já assinou, ficou calada. A mesma régua do atendimento (postgres.assinou_pela_equipe).
    if await pool.fetchval(
            """select exists (select 1 from agentesia_crm_espelho x where x.id_lead = $1::uuid and not x.arquivado and x.fase = 'assinado')
                   or coalesce((select (e.detalhe->>'assinou')::boolean from agentesia_eventos e
                                 where e.id_lead = $1::uuid and e.tipo = 'contrato_conferido'
                                 order by e.criado_em desc limit 1), false)""", f["id_lead"]):
        return "contrato_assinado"
    if not config.vale_para(lead["etapa"], _etapas_de_conversa(lead)):
        return "etapa_sem_followup"
    if lead["ultima_mensagem_lead_em"] and lead["ultima_mensagem_lead_em"] > f["base"]:
        return "lead_respondeu"
    equipe = await pool.fetchval(
        "select 1 from agentesia_mensagens where id_lead = $1 and autor = 'humano' and enviada_em > $2 limit 1", f["id_lead"], f["base"])
    if equipe:
        return "equipe_falou"
    if await pool.fetchval(
            """select 1 from agentesia_contratos c where c.id_lead = $1 and c.situacao = 'erro'
                 and c.criado_em = (select max(x.criado_em) from agentesia_contratos x where x.id_lead = $1)""", f["id_lead"]):
        # 19/12 (Sousa & Costa 6919b8af): a ZapSign falhou, o lead ouviu "a nossa equipe vai te enviar o link" e já
        # tinha o link da equipe; a IA cobrou 3 vezes a conferência dos dados "para gerar o contrato".
        return "contrato_com_a_equipe"
    if toque_velho_do_sdr(f, lead["etapa"], config):
        return "toque_atrasado_demais"
    if not lead["id_sessao_helena"]:
        return "lead_sem_atendimento"
    # Conversa real (09/12): as 5 mensagens da IA falharam na entrega (número que não recebe) e o follow-up saiu
    # mesmo assim. Se as últimas mensagens nossas não chegaram, o follow-up também não chegaria.
    envios = await pool.fetch(
        "select situacao_envio from agentesia_mensagens where id_lead = $1 and autor in ('ia', 'automacao') "
        "order by registrada_em desc limit 3", f["id_lead"])
    if envios and all(e["situacao_envio"] == "falhou" for e in envios):
        return "whatsapp_nao_entrega"
    if await tem_mensagem_agendada(pool, lead["id_escritorio"], lead["telefone_normalizado"]):
        # Dono, 16/12: a equipe programou mensagens (Mensagem Agendada) para este contato. O follow-up da IA não
        # entra no meio: cancela o toque (a cadência recomeça na próxima resposta da IA, como em equipe_falou).
        return "mensagem_agendada"
    from app import cobranca
    if await cobranca.bloqueado(pool, lead["id_escritorio"]):
        # Saldo da IA acabou: cancela (não adia). Quando o crédito voltar não sai uma rajada de follow-ups
        # atrasados; a cadência recomeça na próxima resposta da IA.
        return cobranca.MOTIVO
    return None


class Disparador:
    def __init__(self, pool: asyncpg.Pool, modelo: Modelo, url_helena: str, helena_por_token=HelenaConta,
                 modelo_padrao: str = MODELO_PADRAO, http: Any = None) -> None:
        if http is not None and helena_por_token is HelenaConta:     # cliente HTTP compartilhado (fechado no desligamento)
            helena_por_token = lambda token, url: HelenaConta(token, url, http=http)    # noqa: E731
        self._pool = pool
        self._modelo = modelo
        self._url = url_helena
        self._helena_por_token = helena_por_token
        self._modelo_padrao = modelo_padrao
        self._parar = asyncio.Event()
        self._cache_modelos: dict[str, tuple[datetime, set[str]]] = {}     # mensagens aprovadas por número (10 min)
        self._parametros_modelos: dict[str, list[str]] = {}                  # id da mensagem -> parâmetros que ela declara
        self._falhas_da_ia = 0
        self._ia_volta_em: datetime | None = None

    async def rodar(self, intervalo_s: float | None = None) -> None:
        """Laço de fundo (app/main.py, lifespan): de intervalo_s em intervalo_s confere a fila e os leads parados."""
        if intervalo_s is None:
            try:
                intervalo_s = max(5.0, float(os.environ.get("AGENTESIA_FOLLOWUP_INTERVALO_S", INTERVALO_PADRAO_S)))
            except ValueError:
                intervalo_s = INTERVALO_PADRAO_S
        while not self._parar.is_set():
            try:
                for _ in range(RODADAS_POR_CICLO):
                    if await self.rodar_uma_vez(LOTE) < LOTE or self._parar.is_set():
                        break
            except Exception:
                log.exception("falha no disparador de follow-up")
            try:
                await marcar_nunca_respondeu(self._pool)
            except Exception:
                log.exception("falha na etiqueta Nunca Respondeu")
            try:                                       # concluir o lead parado (app/conclusao.py, dono 17/12)
                from app import conclusao
                await conclusao.enfileirar(self._pool, sempre=False)
            except Exception:
                log.exception("falha ao concluir os leads parados")
            try:                                       # follow-up ausente e avisos (app/vigia.py), de 10 em 10 min
                from app import vigia
                await vigia.rodar_se_for_hora(self._pool)
            except Exception:
                log.exception("falha na vigia (follow-up ausente / avisos)")
            try:
                await asyncio.wait_for(self._parar.wait(), intervalo_s)
            except asyncio.TimeoutError:
                pass

    def parar(self) -> None:
        self._parar.set()

    async def rodar_uma_vez(self, limite: int = 5) -> int:
        """Reserva os toques vencidos e processa. 20/12: um por um, com 60 s entre lotes de 5, a manhã já batia no teto (3 por
        minuto) e o último lead das 8 h saía perto das 10 h. Agora os escritórios andam em paralelo, e dentro de cada um a fila
        segue em ordem, uma mensagem por vez. Número oficial com a janela de 24 h fechando passa na frente."""
        if self._ia_volta_em and self._ia_volta_em > agora():
            return 0
        reservados = await self._pool.fetch(
            """update agentesia_followups f set situacao = 'reservado', reservado_ate = now() + make_interval(mins => $2),
                      tentativas = tentativas + 1
               where f.id in (select p.id from agentesia_followups p
                              left join agentesia_leads l on l.id = p.id_lead left join agentesia_canais c on c.id = l.id_canal
                              where (p.situacao = 'pendente' and p.agendado_para <= now())
                                 or (p.situacao = 'reservado' and p.reservado_ate < now())
                              order by (coalesce(c.tipo, '') = 'oficial' and l.ultima_mensagem_lead_em
                                        between now() - interval '24 hours' and now() - interval '20 hours') desc nulls last,
                                       p.agendado_para
                              limit $1 for update of p skip locked)
               returning f.*""", limite, RESERVA_MIN)
        filas: dict[Any, list[dict[str, Any]]] = {}
        for linha in sorted(reservados, key=lambda r: r["agendado_para"]):
            filas.setdefault(linha["id_escritorio"], []).append(dict(linha))
        vez = asyncio.Semaphore(CONTAS_AO_MESMO_TEMPO)

        async def andar(fila: list[dict[str, Any]]) -> None:
            async with vez:
                for f in fila:
                    try:
                        # A reserva conta do começo do lote: renova e confere se a linha ainda é desta rodada.
                        if not await self._pool.fetchval(
                                """update agentesia_followups set reservado_ate = now() + make_interval(mins => $3)
                                   where id = $1 and situacao = 'reservado' and tentativas = $2 returning id""",
                                f["id"], f["tentativas"], RESERVA_MIN):
                            continue
                        await self._processar(f)
                    except Exception as erro:          # nunca deixa preso em "reservado"
                        log.exception("erro no follow-up %s", f["id"])
                        try:
                            await self._adiar_ou_falhar(f, f"erro interno: {type(erro).__name__}")
                        except Exception:              # banco fora: a reserva vence sozinha e outro ciclo pega
                            log.exception("falha ao remarcar o follow-up %s", f["id"])

        await asyncio.gather(*(andar(fila) for fila in filas.values()), return_exceptions=True)
        return len(reservados)

    # ---------------------------------------------------------------- um envio
    async def _processar(self, f: dict[str, Any]) -> None:
        lead = await _contexto_do_lead(self._pool, str(f["id_lead"]))
        if not lead:
            return await self._fechar(f, "cancelado", "lead_inexistente")
        config = regras.Config.de(lead["config_agente"].get("followup"))
        motivo = await self._por_que_nao(f, lead, config)
        if motivo == "lead_pediu_para_parar":
            return await self._fechar(f, "cancelado", motivo, evento=(
                "lead", "O lead pediu para não receber mais mensagens: os follow-ups dele foram cancelados."))
        if motivo:
            return await self._fechar(f, "cancelado", motivo)
        total = config.total_de_toques(await respondeu_a_ia(self._pool, f["id_lead"]))
        if total <= f["passo"] < len(config.passos):
            # Nunca respondeu à IA e já recebeu o máximo (regras da OAB e da Meta): para aqui.
            return await self._fechar(f, "cancelado", "limite_sem_resposta")
        if f["passo"] < len(config.passos) and f["tentativas"] > 1 and await self._ja_saiu(f):
            # O servidor caiu entre o envio e a marcação: a mensagem deste passo já está na conversa. Não reenvia.
            await self._pool.execute("update agentesia_followups set situacao = 'enviado', enviado_em = now(), motivo = 'enviado_antes_da_queda' "
                                     "where id = $1 and situacao = 'reservado'", f["id"])
            return await self._proximo(f, lead, config, total)
        momento = agora()
        dentro = regras.ajustar_ao_horario(momento, config, str(f["id_lead"]))
        if dentro > momento + timedelta(minutes=1):
            return await self._reagendar(f, dentro, "fora_do_horario")
        ultima_saida = await self._pool.fetchval(
            "select max(enviada_em) from agentesia_mensagens where id_lead = $1 and autor in ('ia', 'automacao', 'humano')", f["id_lead"])
        if ultima_saida and momento - ultima_saida < timedelta(minutes=config.intervalo_minimo_min):
            return await self._reagendar(f, ultima_saida + timedelta(minutes=config.intervalo_minimo_min), "intervalo_minimo")
        lembrete = await ultimo_lembrete_de_assinatura(self._pool, f["id_lead"])
        if lembrete and momento - lembrete < timedelta(hours=HORAS_DEPOIS_DO_LEMBRETE_DE_ASSINATURA):
            # A automação de assinatura acabou de lembrar o lead: a IA não manda o mesmo recado logo em seguida.
            depois = regras.ajustar_ao_horario(lembrete + timedelta(hours=HORAS_DEPOIS_DO_LEMBRETE_DE_ASSINATURA), config,
                                               str(f["id_lead"]))
            return await self._reagendar(f, depois, "lembrete_de_assinatura_recente")

        if f["passo"] >= len(config.passos):
            if not config.desistir_ativo:
                # A cadência encurtou ou a desistência foi desligada depois que esta linha nasceu: não encerra o lead.
                return await self._fechar(f, "cancelado", "cadencia_alterada")
            return await self._desistir(f, lead, config)

        helena = await self._helena(lead)
        if helena is None:
            return await self._fechar(f, "falhou", "escritorio_sem_conexao_whatsapp", evento=(
                "cadastro", "Follow-up não enviado: a conexão do WhatsApp do escritório não está configurada."))
        passo = config.passos[f["passo"]]
        janela_fechada = lead["tipo_canal"] == "oficial" and (
            not lead["ultima_mensagem_lead_em"] or momento - lead["ultima_mensagem_lead_em"] >= timedelta(hours=24))
        modelo_aprovado = janela_fechada or passo.modo == "modelo"
        escolhido: dict[str, str] | None = None
        if modelo_aprovado:
            escolhido = await self._escolher_modelo(f, lead, config, helena)
            if not escolhido and self._tem_escolhidas(lead, config):
                # 18/12 (Sousa & Costa, 2025 e 8892): havia mensagem aprovada escolhida para a etapa, mas a leitura da
                # Helena não a trouxe (lista de 270+ modelos em 3 páginas). Lê de novo daqui a 1 h em vez de encerrar o
                # toque; na 3ª tentativa desiste deste passo e segue a cadência.
                self._cache_modelos.pop(str(lead.get("id_canal_helena") or ""), None)
                return await self._adiar_ou_falhar(f, "mensagem aprovada não encontrada na Helena")
            if not escolhido:
                return await self._fechar(f, "falhou", "janela_fechada_sem_modelo", evento=(
                    "cadastro", f"Follow-up no número oficial depois de 24 h sem mensagem aprovada para a etapa "
                                f"{_nome_da_etapa(lead)}: escolha as mensagens em Agente › Follow-up."))
        id_modelo = (escolhido or {}).get("id")
        sem_ia = await self._consumo_estourado(lead)
        historico = await self._historico(f["id_lead"])
        # A fala que vale (pula "ok" e "obrigado") e a hora dela: todo prazo que o lead deu conta da hora em que ELE falou.
        momento_local = agora().astimezone(_fuso())
        ultima_fala, dita_em = agente_fu.fala_que_vale(historico, lead.get("ultima_mensagem_lead_em"))
        dita_em = (dita_em or agora()).astimezone(_fuso())
        da_equipe = f.get("motivo") == MOTIVO_DA_EQUIPE
        if agente_fu.luto_na_fala(ultima_fala) and not da_equipe and not await self._ja_adiou(f):
            # BPC Idoso P04 (conversas reais): "minha mãe faleceu" recebia o lembrete do dia seguinte. A retomada fica
            # {{DIAS PAUSA LUTO}} dias para depois (padrão 7); se o lead escrever antes, a conversa segue normal.
            return await self._adiar(f, config, agente_fu.Decisao("adiar_followup", agente_fu.horas_do_luto(lead),
                                                                  agente_fu.MOTIVO_LUTO, decidiu=True), ultima_fala)
        if agente_fu.nao_quer_contato(historico):
            return await self._fechar(f, "cancelado", "lead_pediu_para_parar", evento=(
                "lead", "Retomada não enviada: o lead pediu para parar/bloquear ou disse que escreveu sem querer."),
                gravidade="info")
        if agente_fu.nao_sabe_ler(historico, de_outra_pessoa=await self._contrato_por_caso(f["id_lead"])):
            return await self._fechar(f, "cancelado", "lead_nao_sabe_ler", evento=(
                "lead", "Retomada não enviada: o lead disse que não sabe ler, e a retomada é escrita. Vale a equipe chamar por "
                        "áudio ou ligação."), gravidade="info")
        if agente_fu.casa_encerrou(historico):
            return await self._fechar(f, "cancelado", "conversa_encerrada")
        if lead["etapa"] in ETAPAS_DE_VENDA and _e_auxilio_acidente(lead) \
                and not burnout.e_burnout(lead.get("config_agente")) and agente_fu.disse_que_nao_teve_acidente(historico):
            return await self._fechar(f, "cancelado", "lead_sem_acidente", evento=(
                "lead", "Retomada não enviada: o lead disse que não teve acidente (o Auxílio-Acidente não cabe)."),
                gravidade="info")
        if motivo_fora := _caso_que_nao_cabe(lead):
            # 20/12: a etapa seguia SDR/Closer e a retomada vendia o benefício a quem já tem advogado ou já se aposentou.
            return await self._fechar(f, "cancelado", "caso_para_conferir", evento=(
                "lead", f"Retomada não enviada: {motivo_fora}. Confira o caso antes de chamar de novo."), gravidade="info")
        if lead["etapa"] == "assinatura" and not await self._tem_link_do_contrato(f["id_lead"], historico):
            # 20/12: "conseguiu abrir o link?" para quem nunca recebeu link nenhum. A pendência é da casa.
            return await self._fechar(f, "cancelado", "contrato_sem_link", evento=(
                "lead", "Retomada não enviada: o lead está em Assinatura, mas não há link de contrato na conversa. Confira se o "
                        "contrato foi gerado e enviado."))
        if agente_fu.presencial_ou_desistiu(agente_fu.falas_finais_do_lead(historico)):
            return await self._fechar(f, "cancelado", "lead_quer_presencial", evento=(
                "lead", "Retomada não enviada: o lead disse que quer atendimento presencial ou que não segue pelo "
                        "online. A equipe decide se chama; a cadência volta na próxima resposta da IA."), gravidade="info")
        if agente_fu.recusa_na_fala(ultima_fala, agente_fu.pergunta_antes_da_fala(historico)) or agente_fu.disse_nao_a_ajuda(historico):
            return await self._fechar(f, "cancelado", "lead_recusou_seguir", evento=(
                "lead", "Retomada não enviada: na última mensagem o lead disse que não quer seguir. A cadência volta na "
                        "próxima resposta da IA."), gravidade="info")
        if agente_fu.recusou_seguir(historico) or await self._recusou_no_atendimento(f["id_lead"]):
            return await self._fechar(f, "cancelado", "lead_recusou_seguir", evento=(
                "lead", "Retomada não enviada: o lead disse que não quer seguir. A cadência volta na próxima resposta da IA."),
                gravidade="info")
        if (falta := agente_fu.pendencia_da_casa(historico)) and not (
                falta == "contrato" and await self._tem_link_do_contrato(f["id_lead"], historico)):
            # 25/12 (Viana a50bb16d, Sousa & Costa c91bd5f0): a bola está com a casa; cobrar o lead só irrita.
            return await self._fechar(f, "cancelado", "pendencia_da_casa", evento=(
                "lead", "Retomada não enviada: " + (
                    "o lead pediu a OAB ou o nome do advogado responsável e ainda não recebeu." if falta == "oab"
                    else "a equipe prometeu enviar o contrato e ele ainda não foi enviado.") + " A equipe precisa responder."))
        if not da_equipe and (espera := agente_fu.esperar_ate(historico, dita_em, momento_local)):
            # Dono, 19/12 e 20/12: quem pede um tempo é follow-up futuro, na hora que ele disse; vencida, sai agora.
            if await self._esperar(f, lead, config, *espera):
                return
        toque = await self._planejar(f, lead, config, total, historico)
        decisao = agente_fu.Decisao() if sem_ia or not config.decidir or modelo_aprovado and passo.modo == "modelo" \
            else await self._decidir(f, lead, config, total, historico, toque)
        if da_equipe or decisao.funcao == "nao_enviar" and toque.enviados:
            decisao.funcao = "enviar_followup"           # o lead não disse nada de novo: quem barra daqui em diante são as regras
        decisao.abordagem = agente_fu.abordagem_do_toque(decisao, toque, historico)
        if decisao.funcao == "adiar_followup" and not await self._ja_adiou(f):
            return await self._adiar(f, config, decisao, ultima_fala, dita_em)
        if decisao.funcao == "nao_enviar" and not await self._ja_adiou(f):
            # 20/12 (revisão): as paradas do agente eram quase sempre engano ("tem não" = sem dúvida) ou pendência da casa. As
            # regras já param quem recusou; aqui o lead volta em 2 dias e a equipe fica sabendo do que a IA viu.
            await self._pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
                   values ($1, $2, 'followup_conferir_com_a_equipe', 'aviso', 'lawchat', $3)""", f["id_escritorio"], f["id_lead"],
                f"A IA achou melhor não retomar agora{': ' + decisao.motivo if decisao.motivo else ''}. Se a pendência é do escritório, "
                "responda o lead; senão, a retomada volta em 2 dias.")
            return await self._adiar(f, config, agente_fu.Decisao("adiar_followup", 48, decisao.motivo, decidiu=True), None)
        if decisao.funcao == "nao_enviar":
            return await self._fechar(f, "cancelado", "agente_decidiu_nao_enviar", evento=(
                "lead", "O agente de follow-up decidiu não mandar a retomada agora"
                        + (f": {decisao.motivo}" if decisao.motivo else ".") + " A cadência volta na próxima resposta da IA."),
                gravidade="info")
        try:
            textos = [] if modelo_aprovado else await self._textos(f, lead, config, passo, total, historico=historico,
                                                                    decisao=decisao, sem_ia=sem_ia, toque=toque)
        except IAIndisponivel as erro:
            self._falhas_da_ia += str(erro) in ERROS_DO_PROVEDOR
            if self._falhas_da_ia >= FALHAS_PARA_PAUSAR:
                # Queda geral: para a fila por uns minutos sem gastar a tentativa de ninguém (18/12: 166 leads no mesmo apagão).
                self._ia_volta_em = agora() + timedelta(minutes=PAUSA_DA_IA_MIN)
                self._falhas_da_ia = FALHAS_PARA_PAUSAR - 1           # na volta, a 1ª falha já para de novo
                log.error("IA indisponível em %s toques seguidos (%s): fila do follow-up parada por %s min", self._falhas_da_ia, erro, PAUSA_DA_IA_MIN)
                return await self._reagendar(f, agora() + timedelta(minutes=PAUSA_DA_IA_MIN), "ia_indisponivel")
            return await self._adiar_ou_falhar(f, f"ia_indisponivel: {erro}", minutos=20 if f["tentativas"] < 2 else 60)
        if textos and config.leva_opcao_de_parar(f["passo"], total):
            textos = regras.com_opcao_de_parar(textos)         # penúltimo toque: "se preferir que eu não mande mais..."
        # A IA levou segundos escrevendo: o lead (ou a equipe) pode ter falado nesse meio tempo, ou o follow-up pode ter
        # sido cancelado. Confere tudo num comando só, logo antes de enviar.
        if not await self._ainda_vale(f):
            return
        # 15/12 (dono): a nota "Follow-up N de T" aparece ANTES da mensagem na conversa. Vai direto para o atendimento
        # agora; se não der, vai pela fila depois do envio (como antes).
        abordagem = decisao.abordagem if not modelo_aprovado and passo.modo == "ia" else None
        nota_antes = await self._nota_antes_do_envio(helena, f, lead, total, abordagem)
        enviadas: list[str] = []
        try:
            if modelo_aprovado:
                parametros = regras.parametros_do_modelo(
                    self._parametros_modelos.get(str(id_modelo)), (lead["nome"] or lead.get("nome_contato") or "").split(" ")[0])
                id_msg = await self._enviar_ao_lead(
                    helena, lead, lambda: helena.enviar_modelo_no_atendimento(lead["id_sessao_helena"], id_modelo, parametros),
                    id_modelo=id_modelo, parametros=parametros)
                await self._gravar_mensagem(lead, f"[mensagem aprovada] {(escolhido or {}).get('texto') or (escolhido or {}).get('nome') or id_modelo}", id_msg)
                enviadas.append(f"modelo:{id_modelo}")
            else:
                for texto in textos:
                    id_msg = await self._enviar_ao_lead(
                        helena, lead, lambda t=texto: helena.enviar_no_atendimento(lead["id_sessao_helena"], texto=t,
                                                                                   id_canal=lead["id_canal_helena"]),
                        texto=texto)
                    await self._gravar_mensagem(lead, texto, id_msg)
                    enviadas.append(texto)
        except ErroHelenaApi as erro:
            if modelo_aprovado and not enviadas and "131049" in f"{erro.detalhe} {erro}":
                # Limite de marketing por pessoa da Meta: tentar de novo no mesmo dia piora a nota do número. Não
                # reenvia; o lead fica para a equipe (docs/API_OFICIAL.md, 5.2).
                return await self._fechar(f, "cancelado", "meta_limite_por_pessoa", evento=(
                    "lead", "A Meta segurou a mensagem aprovada para este lead (limite de mensagens de marketing por "
                            "pessoa). O follow-up não tenta de novo; a equipe pode retomar o contato."), gravidade="info")
            if not enviadas and erro.motivo != "talvez_enviado":
                return await self._adiar_ou_falhar(f, f"envio: {erro.motivo}")
            # Uma parte saiu (ou pode ter saído): a cadência conta como feita e nada é reenviado (senão o lead
            # receberia a 1ª mensagem de novo uma hora depois). A equipe fica sabendo pelo evento.
            await self._pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
                   values ($1, $2, 'followup_envio_parcial', 'aviso', 'provedor', $3)""", f["id_escritorio"], f["id_lead"],
                f"Follow-up enviado pela metade ({len(enviadas)} de {len(textos) or 1} mensagem(ns)): {erro.motivo}. "
                "Não será reenviado; confira a conversa.")
        atualizado = await self._pool.fetchval(
            """update agentesia_followups set situacao = 'enviado', enviado_em = now(), mensagens = $2::jsonb, motivo = null
               where id = $1 and situacao = 'reservado' returning id""", f["id"], json.dumps(enviadas, ensure_ascii=False))
        if atualizado:                                 # cancelado no meio do envio: não agenda o passo seguinte
            if abordagem:
                await self._guardar_estrategia(f, lead, toque, decisao)
            if not nota_antes:
                await self._nota_do_envio(f, lead, total, abordagem)
            await self._proximo(f, lead, config, total)

    async def _enviar_ao_lead(self, helena: Any, lead: dict[str, Any], no_atendimento: Any, *, texto: str | None = None,
                              id_modelo: str | None = None, parametros: dict[str, str] | None = None) -> str | None:
        """Envia no atendimento do lead. Lead concluído (app/conclusao.py) cujo atendimento a Helena não aceita mais:
        manda pelo número (abre um atendimento novo, que a conclusão fecha de novo 10 min depois)."""
        try:
            return await no_atendimento()
        except ErroHelenaApi as erro:
            if erro.motivo == "talvez_enviado" or not (erro.status and 400 <= erro.status < 500) \
                    or not lead.get("numero_canal") or not lead.get("telefone_normalizado"):
                raise
            from app import conclusao
            if not await self._pool.fetchval(f"select {conclusao.concluido_sql('l')} from agentesia_leads l where l.id = $1",
                                             lead["id"]):
                raise
            log.info("follow-up do lead %s: atendimento concluído não aceitou o envio; vai pelo número", lead["id"])
            return await helena.enviar_por_numero(de=lead["numero_canal"], para=lead["telefone_normalizado"], texto=texto,
                                                  id_modelo=id_modelo, parametros=parametros)

    # ---------------------------------------------------------------- número oficial: rodízio das mensagens aprovadas
    async def _escolher_modelo(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config,
                               helena: Any) -> dict[str, str] | None:
        """Mensagem aprovada para este toque: as escolhidas para a etapa do lead (sem as que ele já recebeu e sem as que
        deixaram de estar aprovadas); sem nenhuma, a reserva geral (modelo_oficial). Ver regras.escolher_modelo."""
        canal = str(lead.get("id_canal_helena") or "")
        # Agente com vários números: só as mensagens do número em que o lead está (as de outro número a Meta recusa).
        candidatos = [c for c in config.oficial_por_etapa.get(lead.get("etapa") or "", [])
                      if not c.get("canal") or not canal or c["canal"] == canal]
        reserva = config.modelo_oficial.get("id_modelo")
        if lead.get("etapa") == "closer" and any(agente_fu.modelo_fala_de_contrato(c) for c in candidatos) \
                and not agente_fu.honorarios_apresentados(await self._historico(f["id_lead"])):
            # 18/12 (Cleyton f18f4202): migrado já em Closer, ainda na pergunta do ano do acidente, recebeu "não tivemos
            # retorno sobre o contrato, vou liberar a sua vaga". Sem os honorários na conversa, não se fala de contrato.
            candidatos = [c for c in candidatos if not agente_fu.modelo_fala_de_contrato(c)] or [
                c for c in config.oficial_por_etapa.get("sdr", [])
                if (not c.get("canal") or not canal or c["canal"] == canal) and not agente_fu.modelo_fala_de_contrato(c)]
        if not candidatos and not reserva:
            return None
        ja = await self._pool.fetch(
            "select mensagens from agentesia_followups where id_lead = $1 and situacao = 'enviado' and mensagens is not null",
            f["id_lead"])
        recebidos = {str(m)[len("modelo:"):] for linha in ja for m in _lista(linha["mensagens"]) if str(m).startswith("modelo:")}
        aprovados = await self._aprovados_do_canal(lead, helena)
        # O tempo do toque escolhe só entre as já aprovadas (17/12: o escritório liga as mensagens ainda em análise na
        # Meta; enquanto não aprovam, o toque usa a aprovada de tempo mais perto em vez de ficar sem nenhuma).
        if aprovados is not None:
            candidatos = [c for c in candidatos if str(c.get("id")) in aprovados]
        passo = f.get("passo")
        horas = config.passos[passo].apos_horas if isinstance(passo, int) and 0 <= passo < len(config.passos) else None
        candidatos = regras.do_toque(candidatos, horas)
        escolhido = regras.escolher_modelo(candidatos, recebidos, aprovados, f"{f['id_lead']}:{f['passo']}")
        if escolhido is None and reserva:
            # Reserva geral (o modelo único de antes): pode repetir para o mesmo lead, como sempre fez.
            escolhido = regras.escolher_modelo([{"id": str(reserva), "texto": "", "nome": str(config.modelo_oficial.get("nome") or "")}],
                                               set(), aprovados)
        return escolhido

    @staticmethod
    def _tem_escolhidas(lead: dict[str, Any], config: regras.Config) -> bool:
        """Há mensagem aprovada escolhida para a etapa do lead neste número (ou a reserva geral)."""
        canal = str(lead.get("id_canal_helena") or "")
        return bool(config.modelo_oficial.get("id_modelo")) or any(
            not c.get("canal") or not canal or c["canal"] == canal
            for c in config.oficial_por_etapa.get(lead.get("etapa") or "", []))

    async def _aprovados_do_canal(self, lead: dict[str, Any], helena: Any) -> set[str] | None:
        """Ids aprovados do número (cache de 10 min). None = não deu para saber (segue sem filtrar; a Helena recusa)."""
        chave = str(lead.get("id_canal_helena") or "")
        guardado = self._cache_modelos.get(chave)
        if guardado and guardado[0] > agora():
            return guardado[1]
        try:
            modelos = await helena.modelos_do_canal(lead.get("id_canal_helena"))
        except Exception:                                   # noqa: BLE001 - sem a lista, não filtra
            return None
        if not modelos:
            return None
        aprovados = {m["id"] for m in modelos if m["situacao"] == "aprovado"}
        self._parametros_modelos.update({m["id"]: list(m.get("parametros") or []) for m in modelos})
        self._cache_modelos[chave] = (agora() + timedelta(minutes=10), aprovados)
        return aprovados

    # ---------------------------------------------------------------- agente de follow-up (decide)
    async def _tem_link_do_contrato(self, id_lead: Any, historico: list[dict[str, Any]]) -> bool:
        if any("zapsign" in (t := str(m.get("texto") or "").lower()) or "tramitacaointeligente" in t or ("contrato" in t or "assin" in t) and "http" in t
               for m in historico if m.get("autor") != "lead"):
            return True
        return bool(await self._pool.fetchval(
            "select 1 from agentesia_contratos where id_lead = $1 and coalesce(link, '') <> '' limit 1", id_lead))

    async def _recusou_no_atendimento(self, id_lead: Any) -> bool:
        """26/12: o atendimento leu que o lead não quer seguir (evento lead_recusou_seguir do turno) e ele não falou depois disso."""
        return bool(await self._pool.fetchval(
            """select exists (select 1 from agentesia_eventos e where e.id_lead = $1::uuid and e.tipo = 'lead_recusou_seguir'
                 and not exists (select 1 from agentesia_mensagens m where m.id_lead = e.id_lead and m.autor = 'lead'
                                 and m.enviada_em > e.criado_em))""", str(id_lead)))

    async def _planejar(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config, total: int,
                        historico: list[dict[str, Any]]) -> agente_fu.Toque:
        """O plano do toque com a memória deste silêncio: os toques já enviados desde a última resposta da IA (a mesma
        base) e a abordagem de cada um. Só do próprio lead: nada passa de uma conta ou de um lead para outro."""
        # Desde a última fala do lead (a base muda com fala da equipe e com a vigia; o silêncio é o mesmo).
        desde = min(f["base"], lead.get("ultima_mensagem_lead_em") or f["base"])
        enviados = await self._pool.fetch(
            """select mensagens from agentesia_followups where id_lead = $1 and situacao = 'enviado' and enviado_em > $2
               and mensagens is not null order by enviado_em""", f["id_lead"], desde)
        usadas = await self._pool.fetch(
            """select detalhe ->> 'abordagem' as abordagem, criado_em > $2 as deste_silencio from agentesia_eventos
               where id_lead = $1 and tipo = 'followup_estrategia' and criado_em > now() - interval '7 days'
               order by criado_em""", f["id_lead"], desde)
        return agente_fu.planejar(
            lead, config, f["passo"], total, historico,
            enviados=["\n".join(str(m) for m in _lista(r["mensagens"]) if not str(m).startswith("modelo:")) for r in enviados],
            usadas=[r["abordagem"] for r in usadas if r["abordagem"] and r["deste_silencio"]],
            recentes=[r["abordagem"] for r in usadas if r["abordagem"] and not r["deste_silencio"]], agora=agora().astimezone(_fuso()))

    async def _guardar_estrategia(self, f: dict[str, Any], lead: dict[str, Any], toque: agente_fu.Toque,
                                  decisao: agente_fu.Decisao) -> None:
        """A memória do motor: qual abordagem saiu neste toque, para quem estava calado por quê. Sem texto do lead."""
        try:
            nome = estrategia.ABORDAGENS[decisao.abordagem].nome
            await self._pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                   values ($1, $2, 'followup_estrategia', 'info', 'lawchat', $3, $4::jsonb)""", f["id_escritorio"], f["id_lead"],
                f"Follow-up {f['passo'] + 1}: {nome}.",
                json.dumps({"id_followup": str(f["id"]), "toque": f["passo"] + 1, "horas": toque.horas,
                            "momento": estrategia.momento(toque.horas), "etapa": lead.get("etapa"), "familia": toque.familia,
                            "abordagem": decisao.abordagem, "silencio": decisao.silencio or None}, ensure_ascii=False))
        except Exception:                                  # a memória nunca desfaz o envio
            log.exception("falha ao guardar a estratégia do follow-up %s", f["id"])

    async def _decidir(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config, total: int,
                       historico: list[dict[str, Any]], toque: agente_fu.Toque | None = None) -> agente_fu.Decisao:
        """Roda o agente de follow-up. Sem resposta dele (erro, saída estranha), segue com a 1ª abordagem do menu."""
        from app.cerebro import contexto
        sistema = agente_fu.sistema_do_decisor(lead, config)
        try:
            resultado = await self._modelo.gerar(
                papel="followup_decisor", sistema=sistema, esquema=agente_fu.ESQUEMA_DECISAO,
                conteudo=agente_fu.conteudo_do_decisor(historico, config, f["passo"], total, contexto.linha_de_hoje(),
                                                     lead.get("etapa"), toque),
                modelo=self._nome_modelo(lead, config), esforco="low")
        except ErroModelo as erro:
            await self._gravar_chamadas(lead, getattr(erro, "chamadas", []))     # a tentativa que falhou também foi paga
            return agente_fu.Decisao()
        await self._gravar_chamadas(lead, resultado.chamadas)
        return agente_fu.ler_decisao(resultado.dados)

    async def _ja_adiou(self, f: dict[str, Any]) -> bool:
        """Adia uma vez só por ciclo (desde a última resposta da IA): depois disso o agente não adia de novo."""
        return bool(await self._pool.fetchval(
            "select 1 from agentesia_eventos where id_lead = $1 and tipo = 'followup_adiado' and criado_em > $2 limit 1",
            f["id_lead"], f["base"]))

    async def _esperar(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config, ate: datetime, motivo: str) -> bool:
        """O lead pediu um tempo: o toque vai para quando ele disse. Espera de um dia ou mais troca o toque curto pelo de 24 h
        (a pessoa não "se distraiu"). No número oficial, quem só disse "vou pensar" (sem dia nem hora) é chamado antes de a
        janela fechar; se já está na última vaga dela, False: o toque sai agora."""
        if lead.get("tipo_canal") == "oficial" and motivo in ("lead pediu para esperar", "a IA combinou de esperar") \
                and lead.get("ultima_mensagem_lead_em"):
            fim = regras.fim_da_janela(lead["ultima_mensagem_lead_em"])
            if ate > fim and fim > agora():
                vaga = regras.ultima_vaga(fim, config, agora() + timedelta(hours=1))
                if vaga is None:
                    return False
                ate = vaga
        quando = regras.ajustar_ao_horario(ate, config, str(f["id_lead"]))
        passo = f["passo"]
        if quando - agora() >= timedelta(hours=regras.HORAS_OUTRO_DIA):
            passo = max(passo, regras.passo_de_outro_dia(config))
        await self._reagendar(f, quando, "lead_pediu_para_esperar", passo)
        await self._evento_adiado(f, motivo, None, quando)
        return True

    async def _adiar(self, f: dict[str, Any], config: regras.Config, decisao: agente_fu.Decisao,
                     ultima_fala: str | None = None, dita_em: datetime | None = None) -> None:
        # Horário dito pelo lead ("depois das 18") vale mais que as horas do agente (AA P01), sempre no expediente.
        quando = regras.ajustar_ao_horario(agente_fu.adiar_para(decisao, ultima_fala, agora().astimezone(_fuso()), dita_em),
                                           config, str(f["id_lead"]))
        await self._reagendar(f, quando, "lead_pediu_para_esperar")
        await self._evento_adiado(f, decisao.motivo, decisao.horas, quando)

    async def _evento_adiado(self, f: dict[str, Any], motivo: str, horas: float | None, quando: datetime) -> None:
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, $2, 'followup_adiado', 'info', 'lead', $3, $4::jsonb)""", f["id_escritorio"], f["id_lead"],
            f"O lead pediu para ser chamado depois: o follow-up {f['passo'] + 1} foi adiado"
            + (f" ({motivo})" if motivo else "") + ".",
            json.dumps({"id_followup": str(f["id"]), "horas": horas, "para": quando.isoformat()}, ensure_ascii=False))

    async def _ja_saiu(self, f: dict[str, Any]) -> bool:
        """Reserva retomada depois de vencer: a IA já escreveu ao lead depois que esta linha nasceu?"""
        return bool(await self._pool.fetchval(
            "select 1 from agentesia_mensagens where id_lead = $1 and autor = 'ia' and enviada_em > $2 limit 1",
            f["id_lead"], f["criado_em"]))

    def _texto_da_nota(self, f: dict[str, Any], lead: dict[str, Any], total: int, abordagem: str | None = None) -> str:
        from app.notificacoes import fuso
        hora = agora().astimezone(fuso((lead.get("config_escritorio") or {}).get("fuso") or "America/Sao_Paulo"))
        texto = NOTA_ENVIO.format(n=f["passo"] + 1, total=total, etapa=_nome_da_etapa(lead),
                                  hora=f"{hora:%H:%M}", agente=lead.get("nome_agente") or "da IA")
        achada = estrategia.ABORDAGENS.get(abordagem or "")
        return texto + (NOTA_ABORDAGEM.format(abordagem=achada.nome) if achada else "")

    async def _nota_antes_do_envio(self, helena: Any, f: dict[str, Any], lead: dict[str, Any], total: int,
                                   abordagem: str | None = None) -> bool:
        """Põe a nota direto no atendimento, logo antes de mandar o follow-up. True se foi; nunca impede o envio."""
        try:
            if not lead.get("id_sessao_helena"):
                return False
            await helena.nota(lead["id_sessao_helena"], self._texto_da_nota(f, lead, total, abordagem))
            return True
        except Exception:                                  # noqa: BLE001 - fica para a fila, depois do envio
            log.warning("nota do follow-up %s não foi antes do envio; vai pela fila", f["id"])
            return False

    async def _nota_do_envio(self, f: dict[str, Any], lead: dict[str, Any], total: int, abordagem: str | None = None) -> None:
        """Nota no atendimento para a equipe ver que o follow-up saiu (como o "realizado na cadência" do n8n)."""
        try:
            texto = self._texto_da_nota(f, lead, total, abordagem)
            await self._pool.execute(
                """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                   values ($1, $2, 'nota', $3, $4::jsonb) on conflict (chave_unica) do nothing""",
                f["id_escritorio"], f["id_lead"], f"{f['id_lead']}:followup:{f['id']}:enviado",
                json.dumps({"texto": texto}, ensure_ascii=False))
        except Exception:                                  # a nota nunca desfaz o envio
            log.exception("falha ao pôr a nota do follow-up %s", f["id"])

    async def _ainda_vale(self, f: dict[str, Any]) -> bool:
        """Ainda reservado e ninguém falou desde a base? Renova a reserva no mesmo comando. Se o lead ou a equipe falou,
        cancela (sem enviar)."""
        ok = await self._pool.fetchval(
            """update agentesia_followups set reservado_ate = now() + make_interval(mins => $4)
               where id = $1 and situacao = 'reservado'
                 and not exists (select 1 from agentesia_mensagens m where m.id_lead = $2 and m.autor in ('lead', 'humano')
                                 and m.enviada_em > $3)
                 and exists (select 1 from agentesia_leads l join agentesia_escritorios e on e.id = l.id_escritorio
                             left join agentesia_agentes a on a.id = l.id_agente
                             where l.id = $2 and l.estado = 'ativo' and not e.ia_desligada and e.situacao = 'ativo'
                               and coalesce(a.situacao, 'ativo') = 'ativo')
               returning id""", f["id"], f["id_lead"], f["base"], RESERVA_MIN)
        if ok:
            return True
        # IA desligada (lead, agente ou escritório) enquanto a IA escrevia também cancela: o follow-up não sai.
        await self._pool.execute(
            """update agentesia_followups set situacao = 'cancelado',
                      motivo = case when exists (select 1 from agentesia_leads l
                                                 join agentesia_escritorios e on e.id = l.id_escritorio
                                                 left join agentesia_agentes a on a.id = l.id_agente
                                                 where l.id = $2 and l.estado = 'ativo' and not e.ia_desligada
                                                   and e.situacao = 'ativo' and coalesce(a.situacao, 'ativo') = 'ativo')
                                    then 'respondeu_durante_o_envio' else 'ia_desligada_durante_o_envio' end
               where id = $1 and situacao = 'reservado'""", f["id"], f["id_lead"])
        return False

    async def _por_que_nao(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config) -> str | None:
        return await motivo_para_nao_mandar(self._pool, f, lead, config)

    async def _contrato_por_caso(self, id_lead: Any) -> bool:
        """Conta com mais de um modelo de contrato e benefício para outra pessoa: "ela não sabe ler" não é de quem escreve. O motor
        marca a conversa que já passou por essa escolha (app/cerebro/caso_do_contrato.py)."""
        return bool(await self._pool.fetchval(
            """select exists (select 1 from agentesia_lead_fatos where id_lead = $1 and chave in ('titular_assina', '_caso_relido')
                                and substituido_em is null)
                  and not exists (select 1 from agentesia_lead_fatos where id_lead = $1 and chave = 'beneficiario_relacao'
                                    and substituido_em is null and valor #>> '{}' = 'proprio')""", id_lead))

    async def _historico(self, id_lead: Any) -> list[dict[str, Any]]:
        linhas = await self._pool.fetch(
            """select autor, coalesce(texto_extraido, texto) as texto, enviada_em as quando from agentesia_mensagens
               where id_lead = $1 and coalesce(texto_extraido, texto) is not null
                 and registrada_em > coalesce((select max(z.criado_em) from agentesia_eventos z   -- produto trocado
                                               where z.id_lead = $1 and z.tipo = 'memoria_zerada'), '-infinity'::timestamptz)
               order by enviada_em desc limit $2""",
            id_lead, HISTORICO)
        historico = [dict(m) for m in reversed(linhas)]
        if len(historico) >= HISTORICO and not agente_fu.honorarios_apresentados(historico):
            # 27/12: em conversa longa, os honorários ditos antes das últimas 40 mensagens contavam como não ditos, e o
            # follow-up oferecia a explicação de novo (48 vezes em 10 dias). A fala que os explicou entra no começo.
            antigas = await self._pool.fetch(
                """select autor, coalesce(texto_extraido, texto) as texto, enviada_em as quando from agentesia_mensagens
                   where id_lead = $1 and autor <> 'lead' and coalesce(texto_extraido, texto) is not null and enviada_em < $2
                     and registrada_em > coalesce((select max(z.criado_em) from agentesia_eventos z
                                                   where z.id_lead = $1 and z.tipo = 'memoria_zerada'), '-infinity'::timestamptz)
                   order by enviada_em""", id_lead, historico[0]["quando"])
            antigas = [dict(m) for m in antigas]            # a fala sozinha, ou a mídia sem nome com a pergunta de conferência
            trechos = [antigas[max(0, i - n):i + 1] for n in (0, 3) for i in range(len(antigas))]
            historico = next((t for t in trechos if agente_fu.honorarios_apresentados(t)), []) + historico
        return historico

    def _nome_modelo(self, lead: dict[str, Any], config: regras.Config) -> str:
        return config.modelo or (lead["config_agente"].get("modelos") or {}).get("followup") or self._modelo_padrao

    async def _textos(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config, passo: regras.Passo,
                      total: int | None = None, *, historico: list[dict[str, Any]] | None = None,
                      decisao: agente_fu.Decisao | None = None, sem_ia: bool | None = None,
                      toque: agente_fu.Toque | None = None) -> list[str]:
        """A mensagem: texto fixo do passo ou o agente do lead escrevendo na abordagem do toque. Cada versão passa por
        agente.problema_da_mensagem; se nenhuma serve, ele reescreve uma vez sabendo o porquê; se ainda não serve, vai a
        mensagem pronta da abordagem. Nunca mais o texto genérico de robô."""
        if passo.modo == "texto" and passo.texto:
            return [regras.preencher(passo.texto, nome=lead["nome"])]
        historico = historico if historico is not None else await self._historico(f["id_lead"])
        total = total or len(config.passos)
        toque = toque or await self._planejar(f, lead, config, total, historico)
        if decisao is None:
            decisao = agente_fu.Decisao()
            decisao.abordagem = agente_fu.abordagem_do_toque(decisao, toque, historico)
        if sem_ia if sem_ia is not None else await self._consumo_estourado(lead):
            return self._mensagem_pronta(f, lead, historico, toque, decisao)      # limite do mês acabou: sem gastar IA
        toque.atual = decisao.abordagem or (toque.opcoes[0] if toque.opcoes else "")
        sistema = agente_fu.sistema_do_agente_do_lead(lead, config, f["passo"], total, decisao.orientacao, historico,
                                                      toque, decisao)
        if sabidos := [rotulo for _, rotulo in agente_fu.fatos_ja_ditos(lead.get("fatos_ditos"))]:
            sistema += "\n\n(sistema) A pessoa JÁ informou: " + "; ".join(sabidos) + ". Não pergunte isso de novo."
        conversa = "Conversa até aqui:\n" + agente_fu.conversa_em_texto(historico)
        conteudo = conversa
        guardada: list[str] = []
        for tentativa in range(2):
            try:
                resultado = await self._modelo.gerar(papel="followup", sistema=sistema, esquema=ESQUEMA, conteudo=conteudo,
                                                     modelo=self._nome_modelo(lead, config), esforco="medium")
            except ErroModelo as erro:
                await self._gravar_chamadas(lead, getattr(erro, "chamadas", []))     # a tentativa que falhou também foi paga
                if tentativa == 0 and f["tentativas"] < MAX_TENTATIVAS and not toque.ultima_da_janela:
                    raise IAIndisponivel(erro.motivo) from erro
                if guardada:
                    return guardada
                break
            await self._gravar_chamadas(lead, resultado.chamadas)
            self._falhas_da_ia = 0                         # só a IA respondendo zera a contagem
            motivos: list[str] = []
            quase: list[str] = []
            for versao in agente_fu.versoes(resultado.dados):
                textos = agente_fu.arrumar(agente_fu.limpar_mensagens(versao))
                if not textos:
                    continue
                motivo = agente_fu.problema_da_mensagem(textos, historico, sistema, toque)
                if not motivo and not (motivo := agente_fu.retoque(textos, toque)):
                    return agente_fu.com_emoji(textos, decisao.abordagem, toque.enviados)
                quase = quase or ([] if agente_fu.problema_da_mensagem(textos, historico, sistema, toque) else textos)
                motivos.append(f"\"{textos[0]}\" -> {motivo}")
            guardada = quase or guardada
            if tentativa == 1 and guardada:
                return agente_fu.com_emoji(guardada, decisao.abordagem, toque.enviados)      # só defeito leve: melhor que a pronta
            log.info("follow-up do lead %s reescrito: %s", f["id_lead"], " | ".join(motivos)[:400] or "vazio")
            conteudo = (conversa + "\n\n(sistema) Estas versões foram recusadas:\n" + "\n".join(motivos or ["(vazia)"])
                        + "\nEscreva outras duas, corrigindo exatamente isso.")
        return self._mensagem_pronta(f, lead, historico, toque, decisao)

    @staticmethod
    def _mensagem_pronta(f: dict[str, Any], lead: dict[str, Any], historico: list[dict[str, Any]], toque: agente_fu.Toque,
                         decisao: agente_fu.Decisao) -> list[str]:
        """Sem IA: no 1º toque, a pergunta parada; depois, a mensagem pronta da abordagem (ou da próxima do menu que este
        lead ainda não recebeu)."""
        primeiro = (lead["nome"] or "").split(" ")[0]
        if estrategia.momento(toque.horas) == "primeiro" and (
                pergunta := agente_fu.reserva_da_retomada(historico, primeiro, lead.get("fatos_ditos"), lead.get("etapa"))):
            decisao.abordagem = "pergunta_com_motivo"
            return [pergunta]
        casa = toque.enviados + [str(m.get("texto") or "") for m in historico if m.get("autor") != "lead"]
        for codigo in dict.fromkeys([decisao.abordagem, *toque.opcoes, *estrategia.ABORDAGENS]):
            if codigo in toque.opcoes or codigo == decisao.abordagem or codigo in ("decisao", "pergunta_com_motivo"):
                pronta = estrategia.reserva(codigo, familia=toque.familia, fatos=toque.fatos, etapa=toque.etapa, nome=primeiro,
                                            enviados=casa, semente=sum(str(f["id_lead"]).encode()))
                if pronta:
                    decisao.abordagem = codigo
                    return [pronta]
        return [TEXTO_RESERVA.format(virgula=", " if primeiro else "", nome=primeiro)]

    async def _consumo_estourado(self, lead: dict[str, Any]) -> bool:
        from app import consumo

        config = lead.get("config_escritorio") or {}
        try:
            if not consumo.config_do_limite(config)["mensal_usd"]:
                return False
            gasto = float(await self._pool.fetchval(
                "select coalesce(sum(custo_usd), 0) from agentesia_chamadas_ia where id_escritorio = $1 and criado_em >= $2",
                lead["id_escritorio"], consumo.inicio_do_mes()) or 0)
            return bool(consumo.avaliar(gasto, config).bloqueado)
        except Exception:                                # sem conseguir conferir, segue como antes
            log.exception("falha ao conferir o consumo no follow-up")
            return False

    async def _proximo(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config, total: int | None = None) -> None:
        """Agenda o toque seguinte ou, depois do último (do total deste lead), a desistência (passo = nº de passos)."""
        total = len(config.passos) if total is None else total
        seguinte = f["passo"] + 1
        if seguinte < total:
            oficial = lead.get("tipo_canal") == "oficial"
            quando = regras.horario_do_passo(f["base"], seguinte, config, str(f["id_lead"]), oficial=oficial, minimo=agora())
            if quando is not None and f["passo"] < len(config.passos):
                # Atrasou (servidor fora do ar, adiamento, noite): o toque seguinte guarda o espaço inteiro da
                # cadência. Com metade, quem parou à noite recebia 3 toques no mesmo dia (08h, 10h30, 19h40; 12/12).
                espaco = config.passos[seguinte].apos_horas - config.passos[f["passo"]].apos_horas
                quando = max(quando, regras.ajustar_ao_horario(agora() + timedelta(hours=espaco), config, f"{f['id_lead']}:{seguinte}"))
                if oficial and (na_janela := regras.toque_antes_de_fechar(config, seguinte, lead.get("ultima_mensagem_lead_em"),
                                                                          agora())):
                    if na_janela[0] < total:
                        seguinte, quando = na_janela
                elif oficial and (pulo := regras.pula_o_do_meio(config, seguinte, quando, lead.get("ultima_mensagem_lead_em"))) \
                        and pulo < total:
                    # O mesmo horário que o de 22 h teria sem o toque do meio.
                    espaco = config.passos[pulo].apos_horas - config.passos[f["passo"]].apos_horas
                    quando = max(regras.horario_do_passo(f["base"], pulo, config, str(f["id_lead"]), oficial=True, minimo=agora()) or agora(),
                                 regras.ajustar_ao_horario(agora() + timedelta(hours=espaco), config, f"{f['id_lead']}:{pulo}"))
                    seguinte = pulo
        elif seguinte == total and config.desistir_ativo:
            seguinte = len(config.passos)
            quando = regras.ajustar_ao_horario(agora() + timedelta(hours=config.desistir_apos_horas), config, str(f["id_lead"]))
        else:
            return
        quando = max(quando or agora(), agora() + timedelta(minutes=config.intervalo_minimo_min))
        base = f["base"]
        if f.get("motivo") in COM_DATA_MARCADA and f["passo"] < len(config.passos):
            # Saiu dias depois, a pedido do lead ou da equipe: os próximos contam daqui, senão morriam como "toque_atrasado_demais".
            base = max(base, agora() - timedelta(hours=config.passos[f["passo"]].apos_horas))
        await self._pool.execute(
            """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
               values ($1, $2, $3, $4, $5, $6) on conflict do nothing""",
            f["id_escritorio"], f["id_lead"], f["id_agente"], seguinte, base, quando)

    async def _desistir(self, f: dict[str, Any], lead: dict[str, Any], config: regras.Config) -> None:
        """Último passo sem resposta: encerra a IA para o lead, deixa nota e dispara as automações de desistência."""
        from app import automacoes

        await self._pool.execute(
            "update agentesia_leads set estado = 'encerrado', motivo_estado = 'sem_resposta_followup' where id = $1 and estado = 'ativo'",
            f["id_lead"])
        acoes = [{"tipo": "nota", "chave_unica": f"{f['id_lead']}:followup:{f['id']}:nota", "dados": {"texto": config.desistir_nota}}]
        crm = await self._pool.fetchval(
            "select config from agentesia_integracoes where id_escritorio = $1 and tipo = 'crm'", f["id_escritorio"])
        avisos = {r["tipo_evento"] for r in await self._pool.fetch(
            "select tipo_evento from agentesia_notificacoes where id_escritorio = $1 and habilitada", f["id_escritorio"])}
        acoes += automacoes.montar_acoes(lead["config_agente"], crm if isinstance(crm, dict) else json.loads(crm or "{}"),
                                         ["followup_desistiu"], id_lead=str(f["id_lead"]), id_turno=f"followup-{f['id']}", avisos=avisos)
        for a in acoes:
            await self._pool.execute(
                """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                   values ($1, $2, $3, $4, $5::jsonb) on conflict (chave_unica) do nothing""",
                f["id_escritorio"], f["id_lead"], a["tipo"], a["chave_unica"], json.dumps(a["dados"], ensure_ascii=False))
        await self._fechar(f, "enviado", "desistencia")
        from app.webhooks import registro as webhooks
        await webhooks.dos_gatilhos(self._pool, f["id_escritorio"], {"id": f["id_lead"], "etapa": lead.get("etapa")},
                                    ["followup_desistiu"], f"followup-{f['id']}")

    # ---------------------------------------------------------------- apoio
    async def _helena(self, lead: dict[str, Any]) -> HelenaConta | None:
        from app.banco.postgres import token_helena
        token = await token_helena(self._pool, lead["id_escritorio"])   # mesma fonte do envio do turno e do Executor
        return self._helena_por_token(token, self._url) if token else None

    async def _gravar_mensagem(self, lead: dict[str, Any], texto: str, id_externo: str | None) -> None:
        await self._pool.execute(
            """insert into agentesia_mensagens (id_escritorio, id_lead, id_externo, autor, tipo, texto, enviada_em, situacao_envio)
               values ($1, $2, $3, 'ia', 'texto', $4, now(), 'enviada')
               on conflict (id_escritorio, id_externo) where id_externo is not null do update
                 set autor = 'ia', situacao_envio = 'enviada', texto = coalesce(excluded.texto, agentesia_mensagens.texto)
                 where agentesia_mensagens.autor = 'automacao'""",
            lead["id_escritorio"], lead["id"], id_externo, texto)

    async def _gravar_chamadas(self, lead: dict[str, Any], chamadas: list[Any]) -> None:
        from app import cobranca
        await cobranca.gravar_chamadas(self._pool, id_escritorio=str(lead["id_escritorio"]), chamadas=chamadas,
                                       id_lead=str(lead["id"]), id_agente=str(lead["id_agente"]) if lead.get("id_agente") else None,
                                       codigo_etapa=lead.get("etapa"))

    async def _fechar(self, f: dict[str, Any], situacao: str, motivo: str, evento: tuple[str, str] | None = None,
                      gravidade: str = "aviso") -> None:
        await self._pool.execute("update agentesia_followups set situacao = $2, motivo = $3 where id = $1", f["id"], situacao, motivo)
        if evento:
            await self._pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
                   values ($1, $2, $3, $4, $5, $6)""", f["id_escritorio"], f["id_lead"], f"followup_{motivo}", gravidade,
                evento[0], evento[1])

    async def _reagendar(self, f: dict[str, Any], quando: datetime, motivo: str, passo: int | None = None) -> None:
        await self._pool.execute(
            """update agentesia_followups set situacao = 'pendente', agendado_para = $2, reservado_ate = null,
                      motivo = case when motivo in ('lead_pediu_para_esperar', 'agendado_pela_equipe') then motivo else $3 end,   -- o dia marcado fica
                      passo = coalesce($4, passo), tentativas = greatest(tentativas - 1, 0) where id = $1""",
            f["id"], quando, motivo, passo)

    async def _adiar_ou_falhar(self, f: dict[str, Any], erro: str, minutos: int = 60) -> None:
        """Falha de envio: tenta de novo em 1 hora (a IA fora do ar, em 20 min); na 3ª, desiste deste passo e segue a
        cadência."""
        if await self._pool.fetchval("select situacao from agentesia_followups where id = $1", f["id"]) != "reservado":
            return                                     # já foi enviado/cancelado (erro depois do envio): não mexe
        if f["tentativas"] >= MAX_TENTATIVAS:
            await self._fechar(f, "falhou", erro[:200], evento=("provedor", f"Follow-up não enviado depois de {MAX_TENTATIVAS} tentativas ({erro[:120]})."))
            lead = await _contexto_do_lead(self._pool, str(f["id_lead"]))
            if lead:
                config = regras.Config.de(lead["config_agente"].get("followup"))
                await self._proximo(f, lead, config, config.total_de_toques(await respondeu_a_ia(self._pool, f["id_lead"])))
            return
        await self._pool.execute(
            """update agentesia_followups set situacao = 'pendente', agendado_para = now() + make_interval(mins => $3),
                      motivo = case when motivo in ('lead_pediu_para_esperar', 'agendado_pela_equipe') then motivo else $2 end, reservado_ate = null where id = $1 and situacao = 'reservado'""", f["id"], erro[:200], minutos)


# ------------------------------------------------------------------ etiqueta "Nunca Respondeu"
# Dono (13/12, reposto em 14/12): quem passou pelos follow-ups sem responder ganha a etiqueta "🔕 Nunca Respondeu" em
# todos os escritórios, para filtro e métrica. Só a etiqueta: a nota e o aviso de "lead parado" saíram em 14/12 (e
# levaram a etiqueta junto, sem querer). Sai sozinha quando o lead volta a responder (pipeline._tirar_nunca_respondeu).
_NUNCA_RESPONDEU = """
    -- 20/12: os dois números do agente saem uma vez por agente. Antes a configuração inteira (grande) era lida de novo a
    -- cada follow-up enviado: era a consulta mais pesada do banco.
    with a as materialized (
      select id, coalesce((config->'followup'->'limites'->>'lead_parado_apos')::int, $2) as apos,
             jsonb_array_length(coalesce(config->'followup'->'passos', '[]'::jsonb)) as passos
      from agentesia_agentes)
    select f.id, f.id_escritorio, f.id_lead
    from agentesia_followups f
    join agentesia_leads l on l.id = f.id_lead
    join a on a.id = f.id_agente
    left join agentesia_agente_etapas et on et.id = l.id_etapa
    where f.situacao = 'enviado' and f.enviado_em <= now() - make_interval(hours => $1)
      and f.enviado_em > now() - interval '30 days'
      and a.apos > 0 and f.passo < a.passos
      -- o 3º toque ou o último que este lead recebeu, se o ciclo acabou antes (quem nunca respondeu recebe só 2)
      and (f.passo + 1 = a.apos
           or (f.passo + 1 < a.apos and not exists (
                 select 1 from agentesia_followups g where g.id_lead = f.id_lead and g.base = f.base and g.passo > f.passo
                   and g.passo < a.passos
                   and g.situacao in ('pendente', 'reservado', 'enviado'))))
      and (l.estado = 'ativo' or l.motivo_estado = 'sem_resposta_followup')
      and coalesce(et.codigo, '') not in ('desqualificado', 'contrato_assinado')
      and not exists (select 1 from agentesia_mensagens m where m.id_lead = f.id_lead and m.autor in ('lead', 'humano')
                      and m.enviada_em > f.base)
      and not exists (select 1 from agentesia_contratos k where k.id_lead = f.id_lead and k.situacao = 'assinado')
      and not exists (select 1 from agentesia_acoes x
                      where x.chave_unica = f.id_lead::text || ':lead_parado:' || f.id::text || ':nunca_respondeu')
    order by f.enviado_em limit $3"""


async def marcar_nunca_respondeu(pool: asyncpg.Pool, limite: int = 20) -> int:
    """24 h depois do 3º toque (ou do último, se o lead recebeu menos) sem resposta do lead nem da equipe, põe na fila
    a etiqueta "🔕 Nunca Respondeu". Uma vez por ciclo de follow-up (a chave leva o id do toque). Devolve quantos."""
    from app import automacoes

    linhas = await pool.fetch(_NUNCA_RESPONDEU, regras.LEAD_PARADO_ESPERA_H, regras.LEAD_PARADO_APOS, limite)
    feitos = 0
    for r in linhas:
        feito = await pool.fetchval(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
               values ($1, $2, 'etiquetar', $3, $4::jsonb) on conflict (chave_unica) do nothing returning true""",
            r["id_escritorio"], r["id_lead"], f"{r['id_lead']}:lead_parado:{r['id']}:nunca_respondeu",
            json.dumps({"adicionar": [automacoes.ETIQUETA_NUNCA_RESPONDEU], "remover": [], "gatilho": "nunca_respondeu"},
                       ensure_ascii=False))
        feitos += bool(feito)
    return feitos
