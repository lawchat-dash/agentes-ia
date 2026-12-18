"""Central de avisos da equipe LawChat (antigo "ALERTAS - Central de avisos").

A cada minuto lê os eventos graves (erro/crítico) que são da LawChat ou do provedor, e os alertas de cadastro
(canal não cadastrado, etapa sem prompt, card não criado...) de qualquer gravidade, e põe na fila um aviso por
WhatsApp para a equipe. O mesmo problema (tipo, escritório, lead) passa no máximo 1 vez a cada 30 minutos; o de
cadastro é do escritório, então conta 1 por tipo e escritório (sem repetir lead a lead).
O envio sai pela conta da LawChat na Helena.

.env: AGENTESIA_HELENA_TOKEN_LAWCHAT (token da conta LawChat), AGENTESIA_ALERTA_LAWCHAT_DE (número que envia)
      e AGENTESIA_ALERTA_LAWCHAT_PARA (números que recebem, separados por vírgula). Sem eles a central fica desligada.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.notificacoes import formatar_telefone, fuso, normalizar_numero

JANELA_S = 30 * 60
# Cobrança: pedido de recarga do cliente e saldo esgotado vão para a LawChat qualquer que seja a gravidade.
TIPOS_COMERCIAIS = ("pedido_recarga", "saldo_esgotado")


def configurada() -> dict[str, Any] | None:
    token = os.environ.get("AGENTESIA_HELENA_TOKEN_LAWCHAT", "").strip()
    de = normalizar_numero(os.environ.get("AGENTESIA_ALERTA_LAWCHAT_DE", ""))
    para = [n for n in (normalizar_numero(x) for x in os.environ.get("AGENTESIA_ALERTA_LAWCHAT_PARA", "").split(",")) if n]
    if not (token and de and para):
        return None
    return {"token": token, "de": de, "para": para}


TEXTO_SEM_CREDITO = (
    "🚨🚨🚨 *ATENÇÃO: A IA PAROU* 🚨🚨🚨\n\n"
    "*ACABOU O CRÉDITO DA OPENAI*\n"
    "Nenhum lead está recebendo resposta agora.\n\n"
    "👉 *O que fazer:* coloque crédito em platform.openai.com → Settings → Billing.\n"
    "Assim que o crédito entrar, a IA volta sozinha e responde quem ficou esperando (últimas 24 h).\n\n"
    "{detalhe}\n{quando}")


def texto_do_aviso(evento: dict[str, Any]) -> str:
    quando = evento["criado_em"].astimezone(fuso()).strftime("%d/%m %H:%M")
    descricao = str(evento.get("descricao") or "")
    if evento["tipo"] in ("ia_falhando", "ia_sem_credito") and ("sem crédito" in descricao or "sem_credito" in descricao
                                                                 or "credit" in descricao.lower()):
        # 10/12: a OpenAI ficou sem crédito das 09:03 às 10:00 e ninguém soube; o aviso de crédito é grande e diz o que fazer.
        return TEXTO_SEM_CREDITO.format(detalhe=descricao[:300], quando=quando)
    gravidade = {"critico": "CRÍTICO", "erro": "erro"}.get(evento["gravidade"], evento["gravidade"] or "aviso")
    quem = {"provedor": "provedor", "cadastro": "cadastro"}.get(evento["responsavel"], "LawChat")
    linhas = [f"🚨 *LawChat IA · {gravidade}*",
              f"Escritório: {evento.get('escritorio') or '—'}",
              f"Problema: {evento['tipo']} ({quem})"]
    if evento.get("descricao"):
        linhas.append(str(evento["descricao"])[:500])
    if evento.get("telefone"):
        linhas.append(f"Lead: {formatar_telefone(evento['telefone'])}")
    linhas.append(quando)
    return "\n".join(linhas)


async def varrer(pool: asyncpg.Pool, desde: datetime) -> tuple[int, datetime]:
    """Põe na fila os avisos dos eventos novos desde `desde`. Devolve (quantos, até onde leu)."""
    cfg = configurada()
    eventos = await pool.fetch(
        """select v.id, v.id_escritorio, v.id_lead, v.tipo, v.gravidade, v.responsavel, v.descricao, v.criado_em,
                  e.nome as escritorio, c.telefone_normalizado as telefone
           from agentesia_eventos v join agentesia_escritorios e on e.id = v.id_escritorio
           left join agentesia_leads l on l.id = v.id_lead left join agentesia_contatos c on c.id = l.id_contato
           where v.criado_em > $1
             and ((v.gravidade in ('erro', 'critico') and v.responsavel in ('lawchat', 'provedor')) or v.responsavel = 'cadastro'
                  or v.tipo = any($2::text[]))
           order by v.criado_em limit 500""", desde, list(TIPOS_COMERCIAIS))
    ate = max([e["criado_em"] for e in eventos], default=desde)
    novos = await avisar_dono(pool, eventos) if eventos else 0      # Z-API: vale mesmo sem a central da Helena
    if not cfg or not eventos:
        return novos, ate
    for evento in eventos:
        janela = int(evento["criado_em"].timestamp() // JANELA_S)
        lead = "-" if evento["responsavel"] == "cadastro" else (evento["id_lead"] or "-")    # cadastro: 1 por escritório
        chave = f"lawchat:{evento['tipo']}:{evento['id_escritorio']}:{lead}:{janela}"
        feito = await pool.fetchval(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
               values ($1, $2, 'alertar_lawchat', $3, $4::jsonb) on conflict (chave_unica) do nothing returning true""",
            evento["id_escritorio"], evento["id_lead"], chave,
            json.dumps({"texto": texto_do_aviso(dict(evento)), "id_evento": str(evento["id"])}, ensure_ascii=False))
        novos += bool(feito)
    return novos, ate


# Dono (18/12): a OpenAI ficou sem crédito das 08:16 às 12:01 e ninguém soube (a central pela Helena não está
# configurada no servidor). Falha da conta da LawChat no provedor (crédito, limite, chave) avisa o dono pela Z-API da
# LawChat (a mesma do relatório diário e dos grupos de alerta): 1 aviso a cada 30 min, para todas as contas juntas.
DONO_PADRAO = "5531986936492"
FALHAS_DO_PROVEDOR = ("sem_credito", "sem crédito", "insufficient_quota", "limite_de_uso", "chave_recusada", "credit")


def numeros_do_dono() -> list[str]:
    bruto = os.environ.get("AGENTESIA_ALERTA_DONO", DONO_PADRAO)
    return [n for n in (normalizar_numero(x) for x in bruto.split(",")) if n]


def falha_do_provedor(evento: dict[str, Any]) -> bool:
    if evento["tipo"] not in ("ia_sem_credito", "ia_falhando", "ia_nao_respondeu"):
        return False
    texto = f"{evento['tipo']} {evento.get('descricao') or ''}".lower()
    return any(m in texto for m in FALHAS_DO_PROVEDOR)


async def avisar_dono(pool: asyncpg.Pool, eventos: list[Any]) -> int:
    """Enfileira 'alertar_dono' (Z-API) para falha do provedor: 1 por tipo a cada 30 min, todas as contas juntas."""
    novos = 0
    for evento in eventos:
        if not falha_do_provedor(dict(evento)):
            continue
        janela = int(evento["criado_em"].timestamp() // JANELA_S)
        contas = await pool.fetchval(
            """select count(distinct id_escritorio) from agentesia_eventos where tipo = $1 and criado_em > now() - interval '30 minutes'""",
            evento["tipo"])
        descricao = str(evento.get("descricao") or "")
        quando = evento["criado_em"].astimezone(fuso()).strftime("%d/%m %H:%M")
        credito = evento["tipo"] == "ia_sem_credito" or any(m in descricao.lower() for m in ("credit", "crédito", "quota"))
        texto = TEXTO_SEM_CREDITO.format(detalhe=descricao[:300], quando=quando) if credito else texto_do_aviso(dict(evento))
        texto += f"\nContas afetadas na última meia hora: {contas or 1}"
        for numero in numeros_do_dono():
            feito = await pool.fetchval(
                """insert into agentesia_acoes (id_escritorio, tipo, chave_unica, dados)
                   values ($1, 'alertar_dono', $2, $3::jsonb) on conflict (chave_unica) do nothing returning true""",
                evento["id_escritorio"], f"dono:{evento['tipo']}:{numero}:{janela}",
                json.dumps({"para": numero, "texto": texto, "id_evento": str(evento["id"])}, ensure_ascii=False))
            novos += bool(feito)
    return novos


def inicio_padrao() -> datetime:
    return datetime.now(timezone.utc) - timedelta(minutes=10)
