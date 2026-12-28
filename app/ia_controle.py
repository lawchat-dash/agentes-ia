"""Desligar e religar a IA de uma conversa. Ver docs/LIGAR_DESLIGAR_IA.md.

Dono, 18/12: a ÚNICA forma de ligar e desligar a IA é a tela do site (app "Controle da IA" / link da conversa e o
painel). A etiqueta "🤖 IA Desativada" não liga nem desliga mais nada (o evento de etiqueta é ignorado) e o
desligar/religar não põe etiqueta nem deixa nota no atendimento. Fica só o registro em agentesia_alteracoes.

Caminhos que chegam aqui (mudar_ia): o site/link (rotas_controle_ia), o painel (POST /api/conversas/{id}/ia), o
endpoint de automação POST /webhook/helena/{escritorio}/ia e os desligamentos automáticos do motor (contato salvo como
cliente, filtro de teste). A desativação com prazo volta sozinha (religar_vencidas, a cada minuto), sem mandar nada.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime
from typing import Any

import asyncpg

from app.canal.helena import normalizar_telefone

ETIQUETA = "🤖 IA Desativada"
# Dono (14/12): quando a PRÓPRIA IA sai da conversa por um aviso (sinal, análise, pediu pessoa, travas), o contato ganha
# esta etiqueta, não a "IA Desativada" (que fica para a equipe). Tirar uma ou outra religa a pausa da LawChat.
ETIQUETA_ANALISE = "🙋 Análise Humana"
ETIQUETAS_DE_PAUSA = (ETIQUETA, ETIQUETA_ANALISE)
# Dono, 18/12: alguém da equipe falou na conversa e a IA pausou (motivo humano_assumiu). Enquanto ela está parada o
# contato fica com esta etiqueta laranja; quando a IA volta (prazo vencido, religada no site), a etiqueta sai. Só mostra
# o estado: não liga nem desliga nada. Substitui a nota "IA pausada... volta às" (era ruído).
ETIQUETA_PAUSADA = "🟠 IA Pausada"
# Dono, 18/12 (noite, Cláudia): na volta, além de tirar a etiqueta, a nota: a equipe precisa ter certeza de que a IA
# foi reativada. O follow-up cancelado pela fala da equipe volta pela vigia (followup_depois_da_equipe).
NOTA_VOLTOU = "🤖 IA voltou a atender: a pausa da equipe acabou. Quando o lead escrever, ela responde."
MOTIVO_HUMANO = "humano_assumiu"
MOTIVO = "desativada_pela_equipe"
MOTIVO_SUSPEITO = "lead_suspeito"    # IA desligada sozinha por comportamento suspeito (app/canal/suspeito.py)
# Pausas que a própria LawChat faz ao sair da conversa (sinal, análise da equipe, pediu pessoa, travas): também põem a
# etiqueta (pipeline, teste do dono 30/11), então tirar a etiqueta religa.
PAUSAS_DA_LAWCHAT = ("pediu_humano", "sinal:", "analise_manual:", "trava_persistente", "pedido_repetido",
                     "contrato_correcao_repetida", "fora_do_tema_repetido", "formato_invalido", "trocas_demais")


def pausa_da_lawchat(motivo: str | None) -> bool:
    return bool(motivo) and any(motivo == m or (m.endswith(":") and motivo.startswith(m)) for m in PAUSAS_DA_LAWCHAT)
ECO_MINUTOS = 3                      # etiqueta mexida pela LawChat há menos que isto: o evento é o eco dela
# Vão na nota do chat e no histórico: sem o nome da plataforma ("Helena"), como todas as notas (a equipe só vê LawChat).
ORIGENS = {"etiqueta": "pela etiqueta \"🤖 IA Desativada\" no contato", "botao": "pelo botão da IA na conversa",
           "painel": "pelo painel",
           "link": "pelo link da conversa", "prazo": "porque o prazo acabou",
           "filtro_teste": "porque o contato chegou enquanto o agente estava em teste (filtro de número)"}


def _tem_etiqueta(tags: Any) -> bool:
    nomes = []
    for t in tags or []:
        nomes.append(str(t.get("name") or t.get("nome") or "") if isinstance(t, dict) else str(t))
    alvos = [e.lower().replace("🤖", "").replace("🙋", "").strip() for e in ETIQUETAS_DE_PAUSA]
    return any(alvo in n.lower().replace("🤖", "").replace("🙋", "").strip() for n in nomes for alvo in alvos)


def _quando(momento: datetime | None) -> str:
    """'25/11 às 14:30' no horário de Brasília."""
    from app.notificacoes import fuso
    return momento.astimezone(fuso()).strftime("%d/%m às %H:%M") if momento else ""


async def _enfileirar(conexao: Any, id_escritorio: str, id_lead: Any, tipo: str, chave: str, dados: dict[str, Any]) -> None:
    await conexao.execute(
        """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
           values ($1::uuid, $2, $3, $4, $5::jsonb) on conflict (chave_unica) do nothing""",
        id_escritorio, id_lead, tipo, chave, json.dumps(dados, ensure_ascii=False))


async def _eco_da_lawchat(conexao: Any, id_contato: Any, desligar: bool) -> bool:
    """Evento de etiqueta que é o eco de uma etiqueta que a LawChat mesma pôs (desligar) ou tirou (religar) há pouco
    em algum lead deste contato. Sem isso, desligar e religar rápido pelo painel virava liga-desliga-liga."""
    return bool(await conexao.fetchval(
        """select true from agentesia_acoes a join agentesia_leads l on l.id = a.id_lead
           where l.id_contato = $1 and a.tipo = 'etiquetar' and a.chave_unica like '%:ia:%'
             and a.atualizado_em > now() - make_interval(mins => $3)
             and (case when $2 then a.dados->'adicionar' else a.dados->'remover' end) ?| $4::text[]
           limit 1""", id_contato, desligar, ECO_MINUTOS, list(ETIQUETAS_DE_PAUSA)))


async def _responder_o_que_esperava(conexao: Any, id_lead: Any) -> bool:
    """Mensagem do lead guardada durante a desativação com prazo: a IA responde já (sem esperar a próxima)."""
    return bool(await conexao.fetchval(
        """update agentesia_leads set responder_apos = now()
           where id = $1 and exists (select 1 from agentesia_mensagens m where m.id_lead = $1 and m.autor = 'lead'
                                     and m.id_turno is null)
           returning true""", id_lead))


async def _tem_etiqueta_pausada(conexao: Any, id_lead: Any) -> bool:
    """A LawChat pôs a "🟠 IA Pausada" neste lead e ainda não tirou (a última ação de pôr é mais nova que a de tirar)."""
    return bool(await conexao.fetchval(
        """select coalesce(max(criado_em) filter (where chave_unica like $2 || ':ia_pausada:poe:%'), '-infinity')
                > coalesce(max(criado_em) filter (where chave_unica like $2 || ':ia_pausada:tira:%'), '-infinity')
           from agentesia_acoes where id_lead = $1::uuid and tipo = 'etiquetar'""", str(id_lead), str(id_lead)))


async def tirar_etiqueta_pausada(conexao: Any, id_escritorio: Any, id_lead: Any) -> bool:
    """A IA saiu da pausa da equipe: tira a "🟠 IA Pausada" (só se a LawChat pôs). Pela fila de ações."""
    if not await _tem_etiqueta_pausada(conexao, id_lead):
        return False
    await _enfileirar(conexao, str(id_escritorio), id_lead, "etiquetar",
                      f"{id_lead}:ia_pausada:tira:{secrets.token_hex(4)}", {"remover": [ETIQUETA_PAUSADA]})
    return True


async def _descartar_guardadas(conexao: Any, id_lead: Any, id_escritorio: Any) -> int:
    """Religar depois do detector de lead suspeito: o que o lead mandou durante a suspeita (robô, figurinhas) não é
    respondido. As mensagens ficam num turno 'descartado' (saem da fila e as mídias não são lidas); a IA volta a
    responder na próxima mensagem do lead."""
    ids = await conexao.fetch(
        """select id from agentesia_mensagens where id_lead = $1 and autor = 'lead' and id_turno is null""", id_lead)
    if not ids:
        return 0
    id_turno = await conexao.fetchval(
        """insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
           values ($1, $2, 'producao', 'descartado', $3, now()) returning id""", id_escritorio, id_lead, MOTIVO_SUSPEITO)
    await conexao.execute(
        """update agentesia_mensagens set id_turno = $2, midia_pendente_desde = null
           where id = any($1::uuid[])""", [l["id"] for l in ids], id_turno)
    await conexao.execute("update agentesia_leads set responder_apos = null where id = $1", id_lead)
    return len(ids)


async def mudar_ia(pool: asyncpg.Pool, id_escritorio: str, *, ligar: bool, origem: str,
                   id_sessao: str | None = None, telefone: str | None = None, minutos: int = 0,
                   id_lead: str | None = None, id_usuario: str | None = None, de_quem: str | None = None,
                   extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Liga ou desliga a IA dos leads da conversa (pelo atendimento, pelo telefone ou, no painel, pelo id do lead).
    `minutos` > 0 ao desligar = desativação com prazo: depois dele a IA volta sozinha (religar_vencidas).
    `de_quem` troca o "pelo painel" da nota e do histórico (ex.: "pelo link da conversa (Ana)"); `extra` vai junto no
    registro do histórico (ex.: o id do usuário da plataforma que clicou)."""
    telefone = normalizar_telefone(telefone) if telefone else None
    if not id_sessao and not telefone and not id_lead:
        return {"encontrados": 0, "alterados": 0, "motivo": "sem_sessao_nem_telefone"}
    minutos = max(0, min(int(minutos or 0), 10080)) if not ligar else 0
    codigo = ("ATV-" if ligar else "DES-") + secrets.token_hex(3).upper()
    de_quem = de_quem or ORIGENS.get(origem, origem)
    async with pool.acquire() as conexao, conexao.transaction():
        leads = await conexao.fetch(
            """select l.id, l.id_contato, l.estado, l.motivo_estado, l.pausado_ate, l.id_sessao_helena
               from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
               where l.id_escritorio = $1::uuid and l.estado <> 'encerrado'
                 and (($4::uuid is not null and l.id = $4::uuid)
                      or ($4::uuid is null and (($2::text is not null and l.id_sessao_helena = $2)
                                                or ($3::text is not null and c.telefone_normalizado = $3))))
               for update of l""", id_escritorio, id_sessao, telefone, id_lead)
        alterados: list[dict[str, Any]] = []
        for lead in leads:
            if origem == "etiqueta" and await _eco_da_lawchat(conexao, lead["id_contato"], not ligar):
                continue
            if lead["estado"] == "pausado" and lead["motivo_estado"] == MOTIVO_HUMANO:
                # Religada ou desligada de vez pelo site: deixa de ser a pausa da equipe (a desativação não tem etiqueta).
                await tirar_etiqueta_pausada(conexao, id_escritorio, lead["id"])
            # Pela etiqueta só desfaz o que a equipe fez (mexer em outra etiqueta não encerra a pausa do atendente).
            # Pelo botão e pelo painel é a equipe decidindo: religa qualquer pausa (pediu humano, sinal, trava, rajada...).
            # O desligamento automático por lead suspeito (app/canal/suspeito.py) também põe a etiqueta: tirar religa.
            religavel = (lead["motivo_estado"] in (MOTIVO, MOTIVO_SUSPEITO) or pausa_da_lawchat(lead["motivo_estado"])
                         ) if origem == "etiqueta" else True
            ja_desligada = lead["estado"] == "pausado" and (lead["motivo_estado"] in (MOTIVO, MOTIVO_SUSPEITO)
                                                            or pausa_da_lawchat(lead["motivo_estado"]))
            if ligar and lead["estado"] == "pausado" and religavel:
                await conexao.execute(
                    "update agentesia_leads set estado = 'ativo', motivo_estado = null, pausado_ate = null where id = $1",
                    lead["id"])
                from app import analise_manual           # dono, 27/12: o card sai de "Análise Manual" junto
                await analise_manual.tirar_ao_religar(conexao, lead["id"])
                if lead["motivo_estado"] == MOTIVO_SUSPEITO:
                    descartadas = await _descartar_guardadas(conexao, lead["id"], id_escritorio)
                    alterados.append({**dict(lead), "esperando": False, "descartadas": descartadas})
                else:
                    esperando = await _responder_o_que_esperava(conexao, lead["id"])
                    alterados.append({**dict(lead), "esperando": esperando})
            elif not ligar and not (ja_desligada and (origem == "etiqueta" or (not minutos and lead["pausado_ate"] is None))):
                # Etiqueta repetida não mexe; botão ou painel numa conversa já desligada só valem para trocar o prazo.
                ate = await conexao.fetchval(
                    """update agentesia_leads set estado = 'pausado', motivo_estado = $3,
                              pausado_ate = case when $2::int > 0 then now() + make_interval(mins => $2::int) end,
                              responder_apos = null where id = $1 returning pausado_ate""", lead["id"], minutos, MOTIVO)
                await conexao.execute(
                    """update agentesia_followups set situacao = 'cancelado', motivo = 'ia_desativada'
                       where id_lead = $1 and situacao in ('pendente', 'reservado')""", lead["id"])
                alterados.append({**dict(lead), "ate": ate})
        if alterados:                         # a Helena repete eventos: só registra o que mudou de fato
            await conexao.execute(
                """insert into agentesia_alteracoes (id_escritorio, id_usuario, tabela, id_registro, acao, resumo, depois)
                   values ($1::uuid, $2::uuid, 'agentesia_leads', $3::uuid, $4, $5, $6::jsonb)""",
                id_escritorio, id_usuario, str(alterados[0]["id"]) if len(alterados) == 1 else None,
                "religou_ia" if ligar else "desligou_ia",
                f"IA {'religada' if ligar else 'desativada'} {de_quem} em {len(alterados)} conversa(s)"
                + (f" por {minutos} min" if minutos else "") + f" — {codigo}",
                json.dumps({**(extra or {}), "codigo": codigo, "origem": origem, "minutos": minutos or None,
                            "ate": alterados[0].get("ate").isoformat() if alterados[0].get("ate") else None,
                            "leads": [str(l["id"]) for l in alterados]}))
    if alterados and not ligar:
        from app.webhooks import registro as webhooks
        await webhooks.ia_desligada(pool, id_escritorio, alterados, origem, codigo)
    primeiro = alterados[0] if alterados else {}
    return {"encontrados": len(leads), "alterados": len(alterados), "codigo": codigo,
            "pausado_ate": primeiro.get("ate").isoformat() if primeiro.get("ate") else None}


async def religar_vencidas(pool: asyncpg.Pool, id_lead: str | None = None) -> list[str]:
    """A desativação com prazo acabou: a IA volta sozinha, sem mandar nada ao lead (sem nota nem etiqueta). Registra; se o lead escreveu durante a pausa, a resposta fica marcada para já. Devolve os leads religados.
    O update com returning garante que só um servidor (ou só o turno que chegou na hora) faz isso."""
    async with pool.acquire() as conexao, conexao.transaction():
        linhas = await conexao.fetch(
            """update agentesia_leads set estado = 'ativo', motivo_estado = null, pausado_ate = null
               where estado = 'pausado' and motivo_estado = $1 and pausado_ate is not null and pausado_ate <= now()
                 and ($2::uuid is null or id = $2::uuid)
               returning id, id_escritorio""", MOTIVO, id_lead)
        for linha in linhas:
            codigo = "ATV-" + secrets.token_hex(3).upper()
            await _responder_o_que_esperava(conexao, linha["id"])
            await conexao.execute(
                """insert into agentesia_alteracoes (id_escritorio, tabela, id_registro, acao, resumo, depois)
                   values ($1, 'agentesia_leads', $2, 'religou_ia', $3, $4::jsonb)""",
                linha["id_escritorio"], linha["id"], f"IA religada sozinha (acabou o prazo da desativação) — {codigo}",
                json.dumps({"codigo": codigo, "origem": "prazo", "leads": [str(linha["id"])]}))
    return [str(l["id"]) for l in linhas]


# A varredura só religa a pausa que venceu há pouco (o normal é ~1 min). Pausa vencida há mais tempo (de antes de
# 18/12, quando a volta só acontecia com o lead escrevendo) fica para a próxima mensagem do lead: religar todas de uma
# vez faria a IA responder mensagens de dias atrás (Coelho, 31 leads com pendente de 15-16/12).
HORAS_VOLTA_SOZINHA = 6


# A IA atende neste número: agente do canal ativo e escritório ligado (l = agentesia_leads).
_IA_LIGADA_NO_CANAL = """(exists (select 1 from agentesia_v_agente_canais v join agentesia_agentes ag on ag.id = v.id_agente
                                    where v.id_canal = l.id_canal and ag.situacao = 'ativo')
                          and exists (select 1 from agentesia_escritorios e where e.id = l.id_escritorio
                                      and e.situacao = 'ativo' and not e.ia_desligada))"""


async def religar_pausas_humanas(pool: asyncpg.Pool, id_lead: str | None = None) -> list[str]:
    """A pausa por fala da equipe (humano_assumiu) venceu: a IA volta na hora, sem esperar o lead escrever de novo.
    Tira a "🟠 IA Pausada", deixa a nota NOTA_VOLTOU e, se o lead mandou mensagem que ainda não entrou num turno, marca a resposta para já: o turno
    confere se a equipe respondeu depois dele (aí fica calada, "vida que segue") ou responde a pendente.
    Dono, 18/12: antes a volta só acontecia quando o lead escrevia, e o estado ficava "pausado" com o prazo vencido."""
    async with pool.acquire() as conexao, conexao.transaction():
        linhas = await conexao.fetch(
            f"""update agentesia_leads l set estado = 'ativo', motivo_estado = null, pausado_ate = null
               where estado = 'pausado' and motivo_estado = $1 and pausado_ate is not null and pausado_ate <= now()
                 and (($2::uuid is null and pausado_ate > now() - make_interval(hours => $3))
                      or id = $2::uuid)
               returning id, id_escritorio, id_sessao_helena, {_IA_LIGADA_NO_CANAL} as ia_ligada""", MOTIVO_HUMANO, id_lead, HORAS_VOLTA_SOZINHA)
        for linha in linhas:
            await _responder_o_que_esperava(conexao, linha["id"])
            await tirar_etiqueta_pausada(conexao, linha["id_escritorio"], linha["id"])
            if linha["id_sessao_helena"] and linha["ia_ligada"]:     # agente pausado: ela não voltou a atender
                await _enfileirar(conexao, str(linha["id_escritorio"]), linha["id"], "nota",
                                  f"{linha['id']}:ia_voltou:{secrets.token_hex(4)}", {"texto": NOTA_VOLTOU})
    return [str(l["id"]) for l in linhas]


async def conciliar_etiqueta_pausada(pool: asyncpg.Pool) -> int:
    """A cada 5 min a "🟠 IA Pausada" é acertada com o estado do lead. Devolve quantas mandou pôr ou tirar.

    Tira: a última ação foi de pôr, mas o lead já não está na pausa da equipe (contrato assinado, encerrado...), a pausa
    venceu há mais de HORAS_VOLTA_SOZINHA (servidor parado) ou o agente/escritório está desligado.
    Põe: lead na pausa da equipe, com a IA ligada no número, sem a etiqueta (pausado antes de 18/12; Karina, em que só
    a equipe religa). Mesmas condições da fala da equipe: o lead já escreveu e há atendimento na Helena.
    As chaves vêm da última ação do lead: dois servidores juntos não repetem."""
    async with pool.acquire() as conexao, conexao.transaction():
        ultima = """with ultima as (
             select distinct on (id_lead) id_lead, chave_unica, id from agentesia_acoes
              where tipo = 'etiquetar' and chave_unica like '%:ia\\_pausada:%' order by id_lead, criado_em desc)"""
        tiradas = await conexao.fetch(
            f"""{ultima}
               insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
               select l.id_escritorio, l.id, 'etiquetar', replace(u.chave_unica, ':ia_pausada:poe:', ':ia_pausada:tira:'),
                      $2::jsonb
                 from ultima u join agentesia_leads l on l.id = u.id_lead
                where u.chave_unica like '%:ia\\_pausada:poe:%'
                  and not (l.estado = 'pausado' and l.motivo_estado is not distinct from $1
                           and (l.pausado_ate is null or l.pausado_ate > now() - make_interval(hours => $3))
                           and {_IA_LIGADA_NO_CANAL})
               on conflict (chave_unica) do nothing returning id""",
            MOTIVO_HUMANO, json.dumps({"remover": [ETIQUETA_PAUSADA]}, ensure_ascii=False), HORAS_VOLTA_SOZINHA)
        postas = await conexao.fetch(
            f"""{ultima}
               insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
               select l.id_escritorio, l.id, 'etiquetar',
                      l.id::text || ':ia_pausada:poe:conferencia-' || coalesce(u.id::text, 'primeira'), $2::jsonb
                 from agentesia_leads l left join ultima u on u.id_lead = l.id
                where l.estado = 'pausado' and l.motivo_estado = $1 and l.id_sessao_helena is not null
                  and (l.pausado_ate is null or l.pausado_ate > now())
                  and coalesce(u.chave_unica, '') not like '%:ia\\_pausada:poe:%'
                  and {_IA_LIGADA_NO_CANAL}
                  and exists (select 1 from agentesia_v_agente_canais v join agentesia_agentes ag on ag.id = v.id_agente
                               where v.id_canal = l.id_canal and ag.modo = 'producao')
                  and exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead')
               on conflict (chave_unica) do nothing returning id""",
            MOTIVO_HUMANO, json.dumps({"adicionar": [ETIQUETA_PAUSADA]}, ensure_ascii=False))
    return len(tiradas) + len(postas)


async def registrar_evento_de_etiqueta(pool: asyncpg.Pool, id_escritorio: str, corpo: dict[str, Any],
                                      resultado: dict[str, Any]) -> None:
    """Guarda cada evento de etiqueta e o que foi decidido (desligou, religou, ignorado e por quê). 14/12 (Karina): a
    equipe punha a etiqueta e a IA não desligava, sem rastro nenhum do motivo. Nunca derruba o webhook."""
    try:
        conteudo = corpo.get("content") or {}
        tags = conteudo.get("tags") if isinstance(conteudo.get("tags"), list) else conteudo.get("tagNames")
        fone = str(conteudo.get("phonenumber") or conteudo.get("phoneNumber") or "")
        resumo = {"tipo": corpo.get("eventType"), "tags": tags, "telefone_final": fone[-4:] if fone else None,
                  "chaves": sorted(conteudo.keys())[:30], "resultado": resultado}
        mexeu = resultado.get("feito") == "ia" and int(resultado.get("alterados") or 0) > 0
        await pool.execute(
            """insert into agentesia_eventos_recebidos (id_escritorio, origem, id_externo, tipo, payload, situacao, motivo, processado_em)
               values ($1::uuid, 'helena', $2, $3, $4::jsonb, $5, $6, now())""",
            id_escritorio, "etiqueta:" + secrets.token_hex(8), str(corpo.get("eventType") or "")[:40],
            json.dumps(resumo, ensure_ascii=False, default=str), "processado" if mexeu else "ignorado",
            str(resultado.get("motivo") or ("sem_mudanca" if resultado.get("feito") == "ia" else resultado.get("feito") or ""))[:120])
    except Exception:                                              # noqa: BLE001 — rastro é extra
        logging.getLogger("agentesia").exception("falha ao registrar o evento de etiqueta")


async def receber_evento_de_etiqueta(pool: asyncpg.Pool, id_escritorio: str, corpo: dict[str, Any]) -> dict[str, Any] | None:
    """CONTACT_TAG_UPDATE / CONTACT_UPDATE: ignorado desde 18/12 (a etiqueta não controla a IA)."""
    tipo = str(corpo.get("eventType") or "").upper()
    if tipo not in ("CONTACT_TAG_UPDATE", "CONTACT_UPDATE"):
        return None
    # Dono, 18/12: etiqueta não liga nem desliga a IA; só a tela do site. O evento fica registrado como ignorado.
    return {"feito": "ignorado", "motivo": "etiqueta_nao_controla_ia"}
    conteudo = corpo.get("content") or {}
    # Isolamento: veio a conta (companyId) no evento, tem de ser a do escritório desta URL; senão não mexe em nada.
    conta_evento = str(conteudo.get("companyId") or corpo.get("companyId") or "").strip().lower()
    if conta_evento:
        conta = await pool.fetchval("select id_conta_helena::text from agentesia_escritorios where id = $1::uuid",
                                    id_escritorio)
        if conta_evento != str(conta or "").lower():
            return {"feito": "ignorado", "motivo": "conta_de_outro_escritorio"}
    telefone = conteudo.get("phonenumber") or conteudo.get("phoneNumber")
    # Só decide com a lista de etiquetas do contato. Sem ela (evento que traz só a tag alterada, ou CONTACT_UPDATE de
    # outro campo) "sem etiqueta" religaria o lead que a equipe tirou da IA. Lista vazia explícita vale: tiraram todas.
    tags = (conteudo.get("tags") if isinstance(conteudo.get("tags"), list)
            else conteudo.get("tagNames") if isinstance(conteudo.get("tagNames"), list) else None)
    if tags is None:
        return {"feito": "ignorado", "motivo": "evento_sem_lista_de_tags"}
    if not telefone:
        return {"feito": "ignorado", "motivo": "contato_sem_telefone"}
    return {"feito": "ia", **await mudar_ia(pool, id_escritorio, ligar=not _tem_etiqueta(tags), origem="etiqueta", telefone=telefone)}
