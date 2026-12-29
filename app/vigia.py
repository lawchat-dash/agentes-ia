"""Vigia: varreduras leves e conservadoras para o que escapou do fluxo normal (roda no laço do follow-up).

A cada AGENTESIA_VIGIA_INTERVALO_MIN (padrão 10) minutos, com uma trava no banco (dois servidores não varrem juntos):

1. Follow-up ausente: lead ativo, IA ligada (escritório, agente em produção), a ÚLTIMA mensagem da conversa é da IA,
   dita há mais de AGENTESIA_FOLLOWUP_AUSENTE_H horas (padrão 2) e há menos de AGENTESIA_FOLLOWUP_AUSENTE_JANELA_H
   (padrão 24: só leads recentes), sem follow-up pendente e sem nenhum follow-up criado depois dessa resposta (a cadência
   que já correu, foi cancelada ou terminou não recomeça). Agenda pelo mesmo caminho do turno (followup._agendar: as
   regras do agente decidem — etapa sem follow-up, follow-up desligado e "pediu para parar" continuam valendo).
   No máximo AGENTESIA_FOLLOWUP_AUSENTE_LIMITE (padrão 10) por rodada. Lead com fala da equipe depois da IA, pausado
   ou encerrado nunca entra. AGENTESIA_FOLLOWUP_AUSENTE_H=0 desliga.
   Depois da equipe (dono, 18/12, Cláudia/Sousa & Costa): a fala da equipe cancela o toque pendente ("equipe_falou") e
   pausa a IA. Quando a pausa acaba e o lead segue calado, followup_depois_da_equipe remarca o MESMO toque para
   AGENTESIA_FOLLOWUP_EQUIPE_H horas (padrão 24; 0 desliga) depois da última fala da equipe. Falou de novo: conta de novo.
   Lead que respondeu depois da IA não entra (a conversa está com a equipe). Só falas a partir de EQUIPE_DESDE.
   Modelo de contrato excluído na ZapSign: ver modelos_de_contrato (no fim do arquivo).
2. Follow-up desligado em produção: agente ativo em produção com o follow-up desligado vira evento de cadastro
   (vai para a central de avisos da equipe LawChat), no máximo 1 por agente a cada AGENTESIA_AVISO_FOLLOWUP_DESLIGADO_DIAS
   (padrão 7; 0 desliga).
3. Escritório sem webhook: escritório ativo, com agente ativo em produção, que recebeu mensagem nos últimos 14 dias mas
   está há AGENTESIA_SEM_WEBHOOK_H horas (padrão 4; 0 desliga) sem nenhuma, contadas dentro do horário comercial de hoje
   (AGENTESIA_SEM_WEBHOOK_HORARIO, padrão "9-18", segunda a sexta, no fuso do escritório): evento 'escritorio_sem_webhook'
   para a equipe LawChat, no máximo 1 por escritório a cada 24 h.
4. Webhook ligado: em cada escritório ativo com a LawChat conectada e o webhook já ligado uma vez, confere na
   plataforma se a assinatura que traz as mensagens continua lá, ativa, com o endereço e os eventos certos. Sumiu ou
   mudou: recria/corrige sozinho. Não deu (token recusado, plataforma fora): marca o webhook como desconectado — a tela
   Integrações e o Início mostram "Reconectar webhook" — e avisa a equipe LawChat. Sem IA, só a API da plataforma.
   AGENTESIA_VIGIA_WEBHOOK=0 desliga.
5. Cadência interrompida: o último toque saiu, ainda há toques na cadência e não ficou nenhum agendado (ou foi cancelado
   pelo antigo limite de quem nunca respondeu): agenda o seguinte (cadencia_interrompida). Dono, 19/12: lead concluído
   tem de ficar com follow-up agendado.
6. Contrato mandado pela equipe: o link da ZapSign que a equipe colou no chat foi assinado? (app/contrato/links_da_equipe.py;
   dono, 20/12). A cada AGENTESIA_LINKS_EQUIPE_MIN minutos (padrão 60; 0 desliga).
7. Etapa "Análise Manual" do CRM (app/analise_manual.py; dono, 27/12): conta sem a etapa ligada (acha pelo nome e liga; senão, 1 aviso por semana) e leads em
   análise há mais de 24 h sem fala da equipe (1 aviso por dia e por conta). Só para a LawChat.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

log = logging.getLogger("agentesia.vigia")

_ultima_rodada = [time.monotonic()]          # a 1ª rodada vem um intervalo depois da subida (sem pico no deploy)
# (id_lead, última resposta da IA) já tentados neste processo: lead cuja etapa não tem follow-up não é relido a cada volta.
_tentados: set[tuple[str, datetime]] = set()
_tentados_equipe: set[str] = set()           # "lead|hora da fala da equipe" já avaliados neste processo
# Regra nova não mexe no passado: os leads parados antes dela só voltam com o ok do dono.
EQUIPE_DESDE = datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc)        # 18/12 18h de Brasília
CADENCIA_JANELA_DIAS = 7                     # cadência parada há mais que isso não volta sozinha (só com o ok do dono)
_tentados_cadencia: set[str] = set()         # "último follow-up|limite do agente" já avaliados neste processo
EQUIPE_JANELA_H = 72                         # servidor parado por dias não ressuscita conversa velha


def _numero(nome: str, padrao: float) -> float:
    try:
        return max(0.0, float(os.environ.get(nome, padrao)))
    except ValueError:
        return padrao


def agora() -> datetime:
    return datetime.now(timezone.utc)


async def rodar_se_for_hora(pool: Any) -> dict[str, int] | None:
    """Chamado a cada volta do Disparador: roda as varreduras de AGENTESIA_VIGIA_INTERVALO_MIN em
    AGENTESIA_VIGIA_INTERVALO_MIN minutos. Devolve o que fez (None = não era hora ou outro servidor está varrendo)."""
    intervalo = _numero("AGENTESIA_VIGIA_INTERVALO_MIN", 10) * 60
    if intervalo <= 0 or time.monotonic() - _ultima_rodada[0] < intervalo:
        return None
    _ultima_rodada[0] = time.monotonic()
    return await rodar(pool)


async def rodar(pool: Any) -> dict[str, int] | None:
    feito = {"modelos_de_contrato_excluidos": 0, "contratos_da_equipe_conferindo": 0, "followups_recuperados": 0, "followups_depois_da_equipe": 0, "cadencias_retomadas": 0, "avisos_followup_desligado": 0, "avisos_sem_webhook": 0, "webhooks_conferidos": 0,
             "leads_retomados": 0, "avisos_ia_em_falha": 0, "avisos_followup_atrasado": 0,
             "avisos_sem_analise_manual": 0, "avisos_analise_esperando": 0}
    tamanho = getattr(pool, "get_max_size", None)
    if callable(tamanho) and tamanho() < 2:
        # Pool de 1 conexão (teste, servidor local): a trava ocuparia a única conexão e cada varredura esperaria por
        # outra até o prazo (7 x 5 s com a conexão presa; o servidor nem conseguia cadastrar nada, 14/12). Um servidor
        # só, sem disputa: varre sem a trava.
        return await _varrer(pool, feito, _so_banco() + _com_rede())
    async with pool.acquire() as trava, trava.transaction():
        if not await trava.fetchval("select pg_try_advisory_xact_lock(hashtext('agentesia_vigia'))"):
            return None
        await _varrer(pool, feito, _so_banco())
    # As que chamam a Helena e a ZapSign, conta por conta (até 20-45 s cada se a plataforma estiver lenta), rodam depois
    # de soltar a trava: dentro dela, uma conexão do pool ficava presa numa transação aberta por minutos.
    return await _varrer(pool, feito, _com_rede())


def _so_banco() -> list[tuple[str, Any]]:
    from app import analise_manual
    return [("followups_recuperados", followup_ausente), ("followups_depois_da_equipe", followup_depois_da_equipe),
            ("cadencias_retomadas", cadencia_interrompida), ("avisos_followup_desligado", followup_desligado),
            ("avisos_sem_webhook", escritorio_sem_webhook), ("leads_retomados", lead_sem_resposta),
            ("avisos_ia_em_falha", ia_falhando), ("avisos_followup_atrasado", followup_atrasado),
            ("avisos_analise_esperando", analise_manual.leads_esperando)]


def _com_rede() -> list[tuple[str, Any]]:
    from app import analise_manual
    return [("webhooks_conferidos", webhooks_ligados), ("modelos_de_contrato_excluidos", modelos_de_contrato),
            ("contratos_da_equipe_conferindo", contratos_da_equipe),
            ("avisos_sem_analise_manual", analise_manual.contas_sem_etapa)]


async def _varrer(pool: Any, feito: dict[str, int], varreduras: list[tuple[str, Any]]) -> dict[str, int]:
    for nome, varrer in varreduras:
        try:
            feito[nome] = await varrer(pool)
        except Exception:                            # uma varredura nunca derruba as outras nem o follow-up
            log.exception("falha na varredura %s", nome)
    return feito


# ---------------------------------------------------------------------------- 6. contrato mandado pela equipe
_links_conferidos_em = [float("-inf")]


async def contratos_da_equipe(pool: Any) -> int:
    minutos = _numero("AGENTESIA_LINKS_EQUIPE_MIN", 60)
    if minutos <= 0 or time.monotonic() - _links_conferidos_em[0] < minutos * 60:
        return 0
    _links_conferidos_em[0] = time.monotonic()
    from app.contrato import links_da_equipe
    links_da_equipe.disparar(pool)                 # tarefa própria: a ZapSign lenta não segura o follow-up nem a trava
    return 1


# ---------------------------------------------------------------------------- 1. follow-up ausente
async def followup_ausente(pool: Any, *, horas: float | None = None, janela_h: float | None = None,
                           limite: int | None = None) -> int:
    horas = _numero("AGENTESIA_FOLLOWUP_AUSENTE_H", 2) if horas is None else horas
    if horas <= 0:
        return 0
    janela_h = max(horas, _numero("AGENTESIA_FOLLOWUP_AUSENTE_JANELA_H", 24) if janela_h is None else janela_h)
    limite = int(_numero("AGENTESIA_FOLLOWUP_AUSENTE_LIMITE", 10) if limite is None else limite)
    if limite <= 0:
        return 0
    linhas = await pool.fetch(
        """select l.id, l.id_escritorio, l.ultima_resposta_ia_em
           from agentesia_leads l
           join agentesia_agentes a on a.id = l.id_agente
           join agentesia_escritorios e on e.id = l.id_escritorio
           where l.estado = 'ativo' and a.situacao = 'ativo' and a.modo = 'producao'
             and not e.ia_desligada and e.situacao = 'ativo'
             and l.ultima_resposta_ia_em < now() - make_interval(secs => $1)
             and l.ultima_resposta_ia_em > now() - make_interval(secs => $2)
             and l.responder_apos is null and (l.processando_ate is null or l.processando_ate < now())
             and not exists (select 1 from agentesia_followups f where f.id_lead = l.id
                             and (f.situacao in ('pendente', 'reservado')
                                  or f.criado_em >= l.ultima_resposta_ia_em - interval '1 minute'))
             and not exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor <> 'ia'
                             and m.enviada_em > l.ultima_resposta_ia_em)
             -- só a MESMA resposta da IA já tentada fica de fora: respondeu de novo (outra etapa), vale tentar outra vez
             and not exists (select 1 from unnest($4::text[], $5::timestamptz[]) as t(id_lead, base)
                             where t.id_lead = l.id::text and t.base = l.ultima_resposta_ia_em)
           order by l.ultima_resposta_ia_em desc
           limit $3""", horas * 3600, janela_h * 3600, limite, [i for i, _ in _tentados], [b for _, b in _tentados])
    from app.followup import servico
    recuperados = 0
    for linha in linhas:
        id_lead, base = str(linha["id"]), linha["ultima_resposta_ia_em"]
        if len(_tentados) > 5000:
            _tentados.clear()
        _tentados.add((id_lead, base))
        quando = await servico._agendar(pool, id_lead, base)
        if quando is None:
            continue                                     # as regras do agente não agendam (etapa sem follow-up etc.)
        recuperados += 1
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, $2, 'followup_recuperado', 'info', 'lawchat', $3, $4::jsonb)""",
            linha["id_escritorio"], linha["id"],
            "O follow-up deste lead não estava agendado depois da última resposta da IA: a varredura agendou.",
            json.dumps({"base": base.isoformat(), "agendado_para": quando.isoformat()}))
    return recuperados


async def followup_depois_da_equipe(pool: Any, *, horas: float | None = None, desde: datetime | None = None,
                                    limite: int = 20) -> int:
    """A equipe falou, a pausa acabou e o lead não respondeu: o toque cancelado volta, `horas` depois da fala da equipe.
    Quem decide se o toque sai continua sendo o disparador, que confere tudo de novo na hora."""
    horas = _numero("AGENTESIA_FOLLOWUP_EQUIPE_H", 24) if horas is None else horas
    if horas <= 0:
        return 0
    desde = max(desde or EQUIPE_DESDE, agora() - timedelta(hours=EQUIPE_JANELA_H))
    linhas = await pool.fetch(
        """select l.id, l.id_escritorio, l.id_agente, u.passo, h.em as equipe_em
           from (select distinct m.id_lead from agentesia_mensagens m
                  where m.autor = 'humano' and m.enviada_em > $1) r
           join agentesia_leads l on l.id = r.id_lead
           join agentesia_agentes a on a.id = l.id_agente
           join agentesia_escritorios e on e.id = l.id_escritorio
           cross join lateral (select f.passo, f.base, f.situacao, f.motivo from agentesia_followups f
                                where f.id_lead = l.id order by f.criado_em desc limit 1) u
           cross join lateral (select max(m.enviada_em) as em from agentesia_mensagens m
                                where m.id_lead = l.id and m.autor = 'humano') h
           where l.estado = 'ativo' and a.situacao = 'ativo' and a.modo = 'producao'
             and not e.ia_desligada and e.situacao = 'ativo'
             and l.responder_apos is null and (l.processando_ate is null or l.processando_ate < now())
             and u.situacao = 'cancelado' and u.motivo = 'equipe_falou'
             and not exists (select 1 from agentesia_mensagens m where m.id_lead = l.id
                             and ((m.autor = 'lead' and m.enviada_em > u.base)
                                  or (m.autor = 'ia' and m.enviada_em > h.em)))
             and not ((l.id::text || '|' || h.em::text) = any($3::text[]))
           order by h.em
           limit $2""", desde, limite, list(_tentados_equipe))
    from app.followup import regras, servico
    remarcados = 0
    for linha in linhas:
        id_lead, equipe_em = str(linha["id"]), linha["equipe_em"]
        lead = await servico._contexto_do_lead(pool, id_lead)
        if not lead or await servico.tem_mensagem_agendada(pool, lead["id_escritorio"], lead["telefone_normalizado"]):
            continue                                     # a equipe programou mensagens: confere de novo na próxima volta
        config = regras.Config.de(lead["config_agente"].get("followup"))
        # base = a fala da equipe: o disparador cancela se alguém (lead ou equipe) falar depois dela.
        f = {"id_lead": linha["id"], "base": equipe_em, "passo": linha["passo"]}
        if await servico.motivo_para_nao_mandar(pool, f, lead, config):
            chave = await pool.fetchval("select $1::text || '|' || ($2::timestamptz)::text", id_lead, equipe_em)
            if len(_tentados_equipe) > 5000:
                _tentados_equipe.clear()
            _tentados_equipe.add(chave)
            continue
        espera = max(horas, config.desistir_apos_horas) if linha["passo"] >= len(config.passos) else horas
        quando = regras.ajustar_ao_horario(max(equipe_em + timedelta(hours=espera), agora()), config, id_lead)
        if (fim := await servico.pausa_do_lead_ate(pool, id_lead)) and fim > quando:
            quando = regras.ajustar_ao_horario(fim, config, id_lead)        # o lead pediu para ser chamado depois
        feito = await pool.fetchval(
            """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
               values ($1, $2, $3, $4, $5, $6) on conflict do nothing returning id""",
            linha["id_escritorio"], linha["id"], linha["id_agente"], linha["passo"], equipe_em, quando)
        if not feito:
            continue
        remarcados += 1
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, $2, 'followup_depois_da_equipe', 'info', 'lawchat', $3, $4::jsonb)""",
            linha["id_escritorio"], linha["id"],
            "A equipe falou, a pausa acabou e o lead não respondeu: o follow-up continua de onde parou.",
            json.dumps({"passo": linha["passo"] + 1, "equipe_em": equipe_em.isoformat(), "agendado_para": quando.isoformat()}))
    return remarcados


async def cadencia_interrompida(pool: Any, *, limite: int = 60) -> int:
    """O último toque saiu, a cadência ainda tem toques e nada ficou agendado: agenda o seguinte. Só quem segue calado
    (a última fala é nossa) e teve o último toque nos últimos CADENCIA_JANELA_DIAS dias. Toque que já passou da hora sai
    espalhado entre 24 h e 96 h a partir de agora, para o número não mandar tudo junto. Quem decide se sai continua
    sendo o disparador, que confere tudo de novo na hora."""
    linhas = await pool.fetch(
        """select l.id, l.id_escritorio, l.id_agente, u.id as id_ultimo, u.situacao, u.passo, u.base,
                  u.id::text || '|' || coalesce(a.config->'followup'->'limites'->>'max_toques_sem_resposta', '') as chave
           from (select distinct f.id_lead from agentesia_followups f
                  where f.atualizado_em > now() - make_interval(days => $1)
                    and (f.situacao = 'enviado' or (f.situacao = 'cancelado' and f.motivo = 'limite_sem_resposta'))) r
           join agentesia_leads l on l.id = r.id_lead
           join agentesia_agentes a on a.id = l.id_agente
           join agentesia_escritorios e on e.id = l.id_escritorio
           cross join lateral (select f.* from agentesia_followups f
                                where f.id_lead = l.id order by f.criado_em desc limit 1) u
           cross join lateral (select m.autor from agentesia_mensagens m
                                where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano', 'automacao')
                                order by m.enviada_em desc limit 1) um
           where l.estado = 'ativo' and a.situacao = 'ativo' and a.modo = 'producao'
             and not e.ia_desligada and e.situacao = 'ativo'
             and l.responder_apos is null and (l.processando_ate is null or l.processando_ate < now())
             and um.autor in ('ia', 'automacao')
             and (u.situacao = 'enviado' or (u.situacao = 'cancelado' and u.motivo = 'limite_sem_resposta'))
             and coalesce(u.enviado_em, u.agendado_para) between now() - make_interval(days => $1) and now() - interval '5 minutes'
             and not ((u.id::text || '|' || coalesce(a.config->'followup'->'limites'->>'max_toques_sem_resposta', '')) = any($3::text[]))
           order by u.atualizado_em desc
           limit $2""", CADENCIA_JANELA_DIAS, limite, list(_tentados_cadencia))
    from app.followup import regras, servico
    retomadas = 0
    for linha in linhas:
        id_lead = str(linha["id"])
        if len(_tentados_cadencia) > 20000:
            _tentados_cadencia.clear()
        _tentados_cadencia.add(linha["chave"])
        lead = await servico._contexto_do_lead(pool, id_lead)
        if not lead:
            continue
        config = regras.Config.de(lead["config_agente"].get("followup"))
        passo = linha["passo"] + 1 if linha["situacao"] == "enviado" else linha["passo"]
        if passo >= config.total_de_toques(await servico.respondeu_a_ia(pool, id_lead)):
            continue                                     # a cadência deste lead terminou
        base, agora_ = linha["base"], agora()
        quando = regras.horario_do_passo(base, passo, config, id_lead)
        if quando is None:
            continue
        if quando < agora_ + timedelta(hours=1):         # já passou da hora: espalha e conta a cadência dali
            espera = 24 + int(linha["id_ultimo"].hex[:6], 16) % (72 * 60) / 60
            quando = regras.ajustar_ao_horario(agora_ + timedelta(hours=espera), config, id_lead)
            base = max(base, min(agora_, quando - timedelta(hours=config.passos[passo].apos_horas)))
        f = {"id_lead": linha["id"], "base": base, "passo": passo}
        if await servico.motivo_para_nao_mandar(pool, f, lead, config):
            continue
        feito = await pool.fetchval(
            """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
               values ($1, $2, $3, $4, $5, $6) on conflict do nothing returning id""",
            linha["id_escritorio"], linha["id"], linha["id_agente"], passo, base, quando)
        if not feito:
            continue
        retomadas += 1
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, $2, 'followup_cadencia_retomada', 'info', 'lawchat', $3, $4::jsonb)""",
            linha["id_escritorio"], linha["id"],
            "O lead estava no meio da cadência sem nenhum follow-up agendado: a varredura agendou o próximo.",
            json.dumps({"passo": passo + 1, "agendado_para": quando.isoformat()}))
    return retomadas


# ---------------------------------------------------------------------------- 2. follow-up desligado em produção
async def followup_desligado(pool: Any, *, dias: float | None = None) -> int:
    dias = _numero("AGENTESIA_AVISO_FOLLOWUP_DESLIGADO_DIAS", 7) if dias is None else dias
    if dias <= 0:
        return 0
    from app.followup import regras
    linhas = await pool.fetch(
        """select a.id, a.id_escritorio, a.nome, a.config
           from agentesia_agentes a join agentesia_escritorios e on e.id = a.id_escritorio
           where a.situacao = 'ativo' and a.modo = 'producao' and e.situacao = 'ativo' and not e.ia_desligada
             and not exists (select 1 from agentesia_eventos v where v.id_escritorio = a.id_escritorio
                             and v.tipo = 'followup_desligado' and v.detalhe ->> 'id_agente' = a.id::text
                             and v.criado_em > now() - make_interval(secs => $1))""", dias * 86400)
    avisos = 0
    for linha in linhas:
        config = linha["config"]
        config = json.loads(config) if isinstance(config, str) else dict(config or {})
        if regras.Config.de(config.get("followup")).ativo:
            continue
        avisos += 1
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, 'followup_desligado', 'aviso', 'cadastro', $2, $3::jsonb)""",
            linha["id_escritorio"],
            f"O agente {linha['nome']} está em produção com o follow-up desligado: os leads que param de responder "
            "não recebem retomada. Confira em Agente › Follow-up.",
            json.dumps({"id_agente": str(linha["id"])}))
    return avisos


# ---------------------------------------------------------------------------- 3. escritório sem webhook
def _horario_comercial() -> tuple[int, int]:
    bruto = os.environ.get("AGENTESIA_SEM_WEBHOOK_HORARIO", "9-18")
    try:
        inicio, fim = (int(x) for x in bruto.split("-", 1))
        if 0 <= inicio < fim <= 24:
            return inicio, fim
    except ValueError:
        pass
    return 9, 18


def silencio_conta(fuso_escritorio: str | None, ultima: datetime, horas: float, momento: datetime | None = None) -> bool:
    """True se agora é horário comercial (seg-sex) e já passaram `horas` de silêncio DENTRO do expediente de hoje."""
    from app.notificacoes import fuso
    momento = momento or agora()
    local = momento.astimezone(fuso(fuso_escritorio or "America/Sao_Paulo"))
    inicio, fim = _horario_comercial()
    if local.weekday() >= 5 or not (inicio <= local.hour < fim):
        return False
    abertura = local.replace(hour=inicio, minute=0, second=0, microsecond=0)
    desde = max(abertura, ultima.astimezone(local.tzinfo))
    return (local - desde) >= timedelta(hours=horas)


async def escritorio_sem_webhook(pool: Any, *, horas: float | None = None, momento: datetime | None = None) -> int:
    horas = _numero("AGENTESIA_SEM_WEBHOOK_H", 4) if horas is None else horas
    if horas <= 0:
        return 0
    linhas = await pool.fetch(
        """select e.id, e.nome, e.config,
                  (select max(r.recebido_em) from agentesia_eventos_recebidos r where r.id_escritorio = e.id
                     and r.tipo is distinct from 'atendimento' and r.recebido_em > now() - interval '14 days') as ultima
           from agentesia_escritorios e
           where e.situacao = 'ativo' and not e.ia_desligada
             and exists (select 1 from agentesia_agentes a join agentesia_canais c on c.id = a.id_canal and c.ativo
                         where a.id_escritorio = e.id and a.situacao = 'ativo' and a.modo = 'producao')
             and not exists (select 1 from agentesia_eventos v where v.id_escritorio = e.id
                             and v.tipo = 'escritorio_sem_webhook' and v.criado_em > now() - interval '24 hours')""")
    avisos = 0
    for linha in linhas:
        if linha["ultima"] is None:
            continue                                     # sem nada em 14 dias: não é queda, é escritório parado
        config = linha["config"]
        config = json.loads(config) if isinstance(config, str) else dict(config or {})
        if not silencio_conta(config.get("fuso"), linha["ultima"], horas, momento):
            continue
        avisos += 1
        parado_h = max(0, int(((momento or agora()) - linha["ultima"]).total_seconds() // 3600))
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, 'escritorio_sem_webhook', 'erro', 'lawchat', $2, $3::jsonb)""",
            linha["id"],
            f"Nenhuma mensagem chega deste escritório há {parado_h} h, em horário comercial. Confira o webhook da "
            "conta (Minha Conta › Integrações › Testar conexão) e se o número está conectado.",
            json.dumps({"ultima_recebida": linha["ultima"].isoformat(), "horas": horas}))
    return avisos


# ---------------------------------------------------------------------------- 4. webhook ligado
async def webhooks_ligados(pool: Any, *, helena_por_token: Any = None, url_helena: str | None = None,
                           so_escritorio: str | None = None) -> int:
    """Confere (e refaz) a assinatura do webhook de cada escritório que já ligou o recebimento. Devolve quantos conferiu.
    Resultado no config da integração helena: webhook_situacao ok | corrigido | desconectado, webhook_conferido_em
    e webhook_erro. webhook_conectado acompanha (false enquanto estiver desconectado)."""
    if os.environ.get("AGENTESIA_VIGIA_WEBHOOK", "1").strip() == "0":
        return 0
    from app.banco.postgres import token_helena
    from app.canal.helena_conta import ErroHelenaApi, HelenaConta
    from app.canal.webhook import url_do_escritorio
    criar = helena_por_token or HelenaConta
    base = url_helena or os.environ.get("AGENTESIA_HELENA_URL", "https://api.helena.run")
    linhas = await pool.fetch(
        """select e.id::text as id, i.config
           from agentesia_escritorios e join agentesia_integracoes i on i.id_escritorio = e.id and i.tipo = 'helena'
           where e.situacao = 'ativo' and i.situacao = 'ok' and ($1::uuid is null or e.id = $1::uuid)
             and (coalesce(i.config ->> 'webhook_conectado', 'false') = 'true' or i.config ->> 'webhook_situacao' = 'desconectado')""",
        so_escritorio)
    conferidos = 0
    for linha in linhas:
        id_escritorio = linha["id"]
        config = linha["config"]
        config = json.loads(config) if isinstance(config, str) else dict(config or {})
        url = url_do_escritorio(id_escritorio)
        token = await token_helena(pool, id_escritorio)
        if not url or not token:
            continue
        helena = criar(token, base)
        mudar: dict[str, Any] = {"webhook_conferido_em": agora().isoformat()}
        try:
            assinatura = await helena.garantir_assinatura(url, config.get("id_assinatura"))
            mudar.update({"webhook_situacao": "ok" if assinatura.get("acao") == "ja_estava_certa" else "corrigido",
                          "webhook_conectado": True, "webhook_erro": None})
            if assinatura.get("id"):
                mudar["id_assinatura"] = assinatura["id"]
            # "so_eventos": as mensagens já chegavam, só entrou um aviso novo na assinatura. Não é queda.
            if assinatura.get("acao") in ("criada", "corrigida") and not assinatura.get("so_eventos"):
                await pool.execute(
                    """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
                       values ($1::uuid, 'webhook_refeito', 'aviso', 'lawchat', $2, $3::jsonb)""",
                    id_escritorio, "O webhook da LawChat tinha caído e foi refeito sozinho pelo vigia.",
                    json.dumps({"acao": assinatura.get("acao")}))
        except (ErroHelenaApi, Exception) as erro:          # qualquer falha da plataforma: marca e segue para o próximo
            motivo = getattr(erro, "motivo", None) or type(erro).__name__
            mudar.update({"webhook_situacao": "desconectado", "webhook_conectado": False,
                          "webhook_erro": "a LawChat recusou o token" if motivo == "token_recusado"
                          else f"a LawChat não respondeu ({motivo})"})
            if config.get("webhook_situacao") != "desconectado":     # avisa a equipe só na virada, não a cada volta
                await pool.execute(
                    """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
                       values ($1::uuid, 'webhook_desconectado', 'erro', 'lawchat', $2, $3::jsonb)""",
                    id_escritorio, "O webhook da LawChat caiu e não deu para refazer sozinho: as mensagens não chegam à IA. "
                    "Abra Integrações e use Reconectar webhook.", json.dumps({"motivo": motivo}))
        finally:
            fechar = getattr(getattr(helena, "_http", None), "aclose", None)
            if fechar:
                try:
                    await fechar()
                except Exception:
                    pass
        await pool.execute(
            """update agentesia_integracoes set config = coalesce(config, '{}'::jsonb) || $2::jsonb
               where id_escritorio = $1::uuid and tipo = 'helena'""", id_escritorio, json.dumps(mudar))
        conferidos += 1
    return conferidos


# ---------------------------------------------------------------------------- 5. lead sem resposta (retomada)
# Tickets (jul–nov/2026): "IA não atendeu" por crédito da OpenAI esgotado, servidor reiniciado no meio do turno ou turno
# que falhou. A mensagem ficava registrada e ninguém respondia, nem depois de o problema passar. Agora: lead ativo cuja
# ÚLTIMA mensagem é dele, há mais de AGENTESIA_SEM_RESPOSTA_MIN minutos (padrão 5) e há menos de 24 h, sem resposta
# agendada nem turno em andamento: a varredura pede a resposta de novo (o mesmo caminho do "Reprocessar"; as regras do
# turno continuam valendo). No máximo 3 tentativas por mensagem, com 30 min entre elas; na 3ª sem sucesso vira aviso
# 'lead_sem_resposta' para a equipe LawChat (central por WhatsApp). AGENTESIA_SEM_RESPOSTA_MIN=0 desliga.
# 20/12: o turno que deu erro já tinha tirado as mensagens da fila, então a varredura marcava a resposta e o turno não
# achava nada para responder. Agora as mensagens presas num turno com erro voltam para a fila junto com a marca. E a
# tentativa que caiu por falta de crédito ou chave recusada não gasta as 3: a queda de 18/12 durou 4 h. O limite de uso
# (429) passa em segundos e pode vir depois de o extrator já ter sido pago: gasta tentativa e não segura as outras contas.
TENTATIVAS_DE_RETOMADA = 3
FALHAS_DA_CONTA_DA_IA = "(sem_credito|chave_recusada)"


async def lead_sem_resposta(pool: Any, *, minutos: float | None = None, limite: int | None = None) -> int:
    minutos = _numero("AGENTESIA_SEM_RESPOSTA_MIN", 5) if minutos is None else minutos
    if minutos <= 0:
        return 0
    limite = int(_numero("AGENTESIA_SEM_RESPOSTA_LIMITE", 20) if limite is None else limite)
    if await pool.fetchval("""select exists (select 1 from agentesia_turnos where iniciado_em > now() - interval '10 minutes'
                              and situacao = 'erro' and motivo ~ $1)""", FALHAS_DA_CONTA_DA_IA):
        limite = min(limite, 1)                          # a conta da IA segue sem crédito: só um lead testa se já voltou
    linhas = await pool.fetch(
        """select * from (
           select l.id, l.id_escritorio, ult.id as id_mensagem, ult.quando,
                  (select count(*) from agentesia_eventos v where v.id_lead = l.id and v.tipo = 'lead_retomado'
                     and v.detalhe->>'id_mensagem' = ult.id::text
                     and not exists (select 1 from agentesia_turnos tf where tf.id_lead = l.id and tf.situacao = 'erro'
                                     and tf.motivo ~ $3 and tf.iniciado_em >= v.criado_em
                                     and tf.iniciado_em < v.criado_em + interval '30 minutes')) as tentativas,
                  (select max(v.criado_em) from agentesia_eventos v where v.id_lead = l.id
                     and v.tipo = 'lead_retomado') as ultima_tentativa,
                  exists (select 1 from agentesia_eventos v where v.id_lead = l.id and v.tipo = 'lead_sem_resposta'
                     and v.detalhe->>'id_mensagem' = ult.id::text) as ja_avisado
           from agentesia_leads l
           join agentesia_agentes a on a.id = l.id_agente
           join agentesia_escritorios e on e.id = l.id_escritorio
           join lateral (select m.id, m.autor, m.id_turno, coalesce(m.enviada_em, m.registrada_em) as quando
                         from agentesia_mensagens m where m.id_lead = l.id
                         order by coalesce(m.enviada_em, m.registrada_em) desc limit 1) ult on true
           where l.estado = 'ativo' and a.situacao = 'ativo' and a.modo = 'producao'
             and not e.ia_desligada and e.situacao = 'ativo'
             and ult.autor = 'lead'
             -- 15/12 (Andre 2f6f464a): a IA ficou calada de propósito (equipe atendendo); não é "sem resposta".
             and not exists (select 1 from agentesia_turnos t where t.id = ult.id_turno and t.situacao = 'silencio')
             and ult.quando < now() - make_interval(secs => $1) and ult.quando > now() - interval '24 hours'
             and l.responder_apos is null and (l.processando_ate is null or l.processando_ate < now())
           ) c
           -- quem já foi avisado ou espera os 30 min não ocupa vaga: os mais antigos seguravam a fila dos outros
           where case when c.tentativas >= $4 then not c.ja_avisado
                      else c.ultima_tentativa is null or c.ultima_tentativa <= now() - interval '30 minutes' end
           order by c.quando limit $2""", minutos * 60, limite, FALHAS_DA_CONTA_DA_IA, TENTATIVAS_DE_RETOMADA)
    retomados = 0
    for linha in linhas:
        detalhe = {"id_mensagem": str(linha["id_mensagem"]), "mensagem_em": linha["quando"].isoformat(),
                   "tentativa": int(linha["tentativas"]) + 1}
        if linha["tentativas"] >= TENTATIVAS_DE_RETOMADA:
            await pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                   values ($1, $2, 'lead_sem_resposta', 'erro', 'lawchat', $3, $4::jsonb)""",
                linha["id_escritorio"], linha["id"],
                f"O lead está sem resposta da IA mesmo depois de {TENTATIVAS_DE_RETOMADA} tentativas automáticas. "
                "Veja a execução do lead e, se preciso, responda manualmente.", json.dumps(detalhe))
            continue
        # Num comando só: o turno que pegar a marca já encontra as mensagens de volta na fila.
        await pool.execute(
            """with presas as (
                 update agentesia_mensagens m set id_turno = null
                  where m.id_lead = $1 and m.autor = 'lead' and m.enviada_em > now() - interval '24 hours'
                    and m.id_turno in (select t.id from agentesia_turnos t where t.id_lead = $1 and t.situacao = 'erro')
                    and m.enviada_em > coalesce((select max(s.enviada_em) from agentesia_mensagens s
                                                  where s.id_lead = $1 and s.autor <> 'lead'), '-infinity'::timestamptz)
                 returning m.id)
               update agentesia_leads set responder_apos = now()
                where id = $1 and responder_apos is null and (select count(*) from presas) >= 0""", linha["id"])
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, $2, 'lead_retomado', 'info', 'lawchat', $3, $4::jsonb)""",
            linha["id_escritorio"], linha["id"],
            "A última mensagem do lead estava sem resposta da IA: a varredura pediu a resposta de novo.",
            json.dumps(detalhe))
        retomados += 1
    return retomados


# ---------------------------------------------------------------------------- 6. IA falhando em série
# Um aviso só, claro, quando a IA do provedor para de responder (crédito esgotado, chave recusada, provedor fora), em vez
# de um aviso por lead. Olha os últimos 15 min; no máximo 1 aviso por hora. Os leads são retomados sozinhos (varredura 5)
# quando o provedor voltar.
TIPOS_DE_FALHA_DA_IA = ("ia_sem_credito", "ia_nao_respondeu")


async def ia_falhando(pool: Any, *, minimo: int | None = None) -> int:
    minimo = int(_numero("AGENTESIA_IA_FALHA_MINIMO", 3) if minimo is None else minimo)
    if minimo <= 0:
        return 0
    linha = await pool.fetchrow(
        """select count(*) as falhas, count(distinct v.id_lead) as leads,
                  count(*) filter (where v.tipo = 'ia_sem_credito'
                                   or v.descricao ilike '%chave_recusada%' or v.descricao ilike '%sem_credito%'
                                   or v.detalhe::text ilike '%credits%' or v.detalhe::text ilike '%quota%') as conta,
                  (array_agg(v.id_escritorio order by v.criado_em desc))[1] as id_escritorio
           from agentesia_eventos v
           where v.tipo = any($1::text[]) and v.criado_em > now() - interval '15 minutes'""", list(TIPOS_DE_FALHA_DA_IA))
    if not linha or not linha["falhas"]:
        return 0
    if linha["conta"] == 0 and linha["falhas"] < minimo:
        return 0                                         # uma falha passageira do provedor não vira alarme
    if await pool.fetchval("""select exists (select 1 from agentesia_eventos where tipo = 'ia_falhando'
                              and criado_em > now() - interval '60 minutes')"""):
        return 0
    causa = ("a conta do provedor de IA está sem crédito ou com a chave recusada: recarregue ou troque a chave"
             if linha["conta"] else "o provedor de IA está falhando seguidamente (fora do ar ou limite de uso)")
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
           values ($1, 'ia_falhando', 'critico', 'lawchat', $2, $3::jsonb)""",
        linha["id_escritorio"],
        f"A IA não está respondendo: {linha['falhas']} falha(s) em {linha['leads']} lead(s) nos últimos 15 min; {causa}. "
        "Quando voltar, as mensagens sem resposta das últimas 24 h são retomadas sozinhas.",
        json.dumps({"falhas": linha["falhas"], "leads": linha["leads"], "falta_de_credito_ou_chave": linha["conta"]}))
    return 1


# ---------------------------------------------------------------------------- 7. follow-up atrasado (fila parada)
# Follow-up pendente vencido há mais de AGENTESIA_FOLLOWUP_ATRASO_MIN minutos (padrão 30) sem sair: o disparador parou
# ou está travado. Um aviso para a equipe LawChat a cada 2 h enquanto durar. 0 desliga.
async def followup_atrasado(pool: Any, *, minutos: float | None = None) -> int:
    minutos = _numero("AGENTESIA_FOLLOWUP_ATRASO_MIN", 30) if minutos is None else minutos
    if minutos <= 0:
        return 0
    linha = await pool.fetchrow(
        """select count(*) as atrasados, min(f.agendado_para) as mais_antigo,
                  (array_agg(f.id_escritorio order by f.agendado_para))[1] as id_escritorio
           from agentesia_followups f
           where f.situacao = 'pendente' and f.agendado_para < now() - make_interval(secs => $1)""", minutos * 60)
    if not linha or not linha["atrasados"]:
        return 0
    if await pool.fetchval("""select exists (select 1 from agentesia_eventos where tipo = 'followup_atrasado'
                              and criado_em > now() - interval '2 hours')"""):
        return 0
    atraso_min = int((agora() - linha["mais_antigo"]).total_seconds() // 60)
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
           values ($1, 'followup_atrasado', 'erro', 'lawchat', $2, $3::jsonb)""",
        linha["id_escritorio"],
        f"{linha['atrasados']} follow-up(s) vencido(s) sem sair; o mais antigo está {atraso_min} min atrasado. "
        "Confira se o disparador está rodando (GET /saude: tarefas) e o horário de envio do agente.",
        json.dumps({"atrasados": linha["atrasados"], "mais_antigo": linha["mais_antigo"].isoformat()}))
    return 1


# ---------------------------------------------------------------------------- modelo de contrato excluído na ZapSign
_modelos_conferidos_em = [float("-inf")]


async def modelos_de_contrato(pool: Any, *, horas: float | None = None, zapsign_por_token: Any = None) -> int:
    """O modelo de contrato que o agente usa ainda existe na ZapSign do escritório? 19/12 (Sousa & Costa): o escritório
    refez os modelos, excluiu o antigo e 4 leads chegaram ao contrato sem ele sair. Confere de AGENTESIA_MODELO_CONTRATO_H
    em AGENTESIA_MODELO_CONTRATO_H horas (padrão 3; 0 desliga) e avisa a equipe LawChat (evento de cadastro vai para a
    central), no máximo 1 por modelo a cada 24 h. Só o 404 da ZapSign conta: fora do ar ou chave recusada não é modelo."""
    horas = _numero("AGENTESIA_MODELO_CONTRATO_H", 3) if horas is None else horas
    if horas <= 0 or time.monotonic() - _modelos_conferidos_em[0] < horas * 3600:
        return 0
    _modelos_conferidos_em[0] = time.monotonic()
    from app.canal.zapsign import URL_PRODUCAO, URL_SANDBOX, ErroZapSign, ZapSign
    from app.contrato import assinador
    from app.contrato.escolha import NOMES
    from app.contrato.modelos import casos_do_item
    linhas = await pool.fetch(
        """select i.id_escritorio, i.tipo, i.config, s.decrypted_secret as token
           from agentesia_integracoes i join agentesia_escritorios e on e.id = i.id_escritorio
           join vault.decrypted_secrets s on s.id = i.id_segredo_vault
           where i.tipo in ('zapsign', 'tramitasign') and e.situacao = 'ativo' and not e.ia_desligada
             -- só o assinador em uso (app/contrato/assinador.py)
             and (i.tipo = 'tramitasign') = exists (select 1 from agentesia_integracoes t where t.id_escritorio = e.id
                                                      and t.tipo = 'tramitasign' and t.config->'ativo' = 'true'::jsonb)
             and exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id and a.situacao = 'ativo'
                         and a.modo = 'producao')""")
    excluidos = 0
    for linha in linhas:
        config = linha["config"]
        config = json.loads(config) if isinstance(config, str) else dict(config or {})
        if linha["tipo"] == "tramitasign":
            from app.canal.tramitasign import TramitaSign
            zapsign = TramitaSign(linha["token"])
        else:
            zapsign = (zapsign_por_token or ZapSign)(linha["token"], URL_SANDBOX if config.get("ambiente") == "sandbox" else URL_PRODUCAO)
        sumiram = []
        try:
            todos = {m["id_modelo"]: m for item in config.get("modelos") or [] if isinstance(item, dict)
                     for m in [item, *({"nome": NOMES[u], **c} for u, c in casos_do_item(item).items())] if m.get("id_modelo")}
            for modelo in todos.values():                 # os três do BPC (criança, adulto, a rogo) também
                try:
                    await zapsign.variaveis_do_modelo(modelo["id_modelo"])
                except ErroZapSign as erro:
                    if erro.status == 404 or erro.motivo == "modelo_excluido":
                        sumiram.append(modelo)
        finally:
            if fechar := getattr(getattr(zapsign, "_http", None), "aclose", None):     # um cliente por conta: sem fechar, vazava
                await fechar()
        for modelo in sumiram:
            excluidos += 1
            await pool.execute(
                """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
                   select $1, 'modelo_de_contrato_excluido', 'erro', 'cadastro', $2, $3::jsonb
                   where not exists (select 1 from agentesia_eventos where id_escritorio = $1 and tipo = 'modelo_de_contrato_excluido'
                                     and detalhe->>'id_modelo' = $4 and criado_em > now() - interval '24 hours')""",
                linha["id_escritorio"],
                assinador.falar(f"O modelo de contrato \"{modelo.get('nome') or modelo['id_modelo']}\" foi excluído na ZapSign: a IA não "
                                "consegue gerar contratos. Escolha o modelo novo em Integrações › ZapSign.", linha["tipo"]),
                json.dumps({"id_modelo": modelo["id_modelo"]}), modelo["id_modelo"])
    return excluidos
