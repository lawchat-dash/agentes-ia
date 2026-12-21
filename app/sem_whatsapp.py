"""Telefone sem WhatsApp (dono, 21/12: Edio, Gasparotto, digitou o número errado no quiz).

O aviso de falha da Helena chega sem o motivo ("FAILED" e só). Sem ele o motor achava que era falha passageira: mandava o
vídeo de novo e seguia com as outras partes, tudo "Não entregue". Aqui o motivo é perguntado à Helena; quando ele diz que
o número não é de WhatsApp (Z302), a conversa encerra na 1ª falha, sem reenvio e sem follow-up, com uma nota à equipe."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

MOTIVO = "numero_sem_whatsapp"
NOTA = ("📵 Este telefone não tem WhatsApp: nenhuma mensagem chega ao lead, e a IA parou de tentar. "
        "Se tiver outro contato dele, vale conferir o número.")
_SEM_WHATSAPP = re.compile(r"\bZ302\b|n[ãa]o [ée] um n[úu]mero de whatsapp", re.IGNORECASE)


def sem_whatsapp(motivo: str | None) -> bool:
    return bool(_SEM_WHATSAPP.search(motivo or ""))


async def motivo_da_falha(atendimento: Any, escritorio: Any, id_mensagem: str) -> str | None:
    """O motivo que a Helena só conta quando perguntada. Sem resposta: None (vale o aviso de sempre)."""
    from app.canal.helena_conta import HelenaConta
    try:
        cliente = atendimento.helena
        token = await atendimento._token_helena(escritorio)
        if not token or not getattr(cliente, "_url", None):
            return None
        conta = HelenaConta(token, url_base=cliente._url, http=cliente._http)
        return str((await conta.status_da_mensagem(id_mensagem)).get("failureReason") or "")[:300] or None
    except Exception:                                    # noqa: BLE001  o motivo é um extra: nunca derruba o aviso
        log.warning("não deu para ler o motivo da falha da mensagem %s", id_mensagem, exc_info=True)
        return None


async def encerrar(pool: Any, id_escritorio: str, id_lead: str, id_turno: Any, motivo: str) -> bool:
    """True = o número não tem WhatsApp e a conversa está encerrada (agora ou antes): não reenviar nem avisar de novo.
    Quem já escreveu daquele número tem WhatsApp: aí é outra falha e segue o caminho normal."""
    from app.followup import servico
    async with pool.acquire() as conexao, conexao.transaction():
        lead = await conexao.fetchrow(
            """select estado, motivo_estado, exists (select 1 from agentesia_mensagens m where m.id_lead = l.id
                        and m.autor = 'lead' and coalesce(m.id_externo, '') not like 'inlead:%') as ja_escreveu
                 from agentesia_leads l where l.id = $1::uuid and l.id_escritorio = $2::uuid for update""",
            str(id_lead), str(id_escritorio))
        if not lead or lead["ja_escreveu"]:
            return False
        if lead["motivo_estado"] == MOTIVO:
            return True
        if lead["estado"] != "ativo":
            return False
        await conexao.execute("""update agentesia_leads set estado = 'encerrado', motivo_estado = $2, pausado_ate = null
                                  where id = $1::uuid""", str(id_lead), MOTIVO)
        await conexao.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, id_turno, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3::uuid, $4, 'aviso', 'cadastro',
                       'O telefone do lead não tem WhatsApp: a IA parou de tentar.', $5::jsonb)""",
            str(id_escritorio), str(id_lead), str(id_turno) if id_turno else None, MOTIVO,
            json.dumps({"motivo": motivo[:300]}, ensure_ascii=False))
        await conexao.execute(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
               select $1::uuid, id, 'nota', id::text || ':' || $3::text, $4::jsonb from agentesia_leads
                where id = $2::uuid and id_sessao_helena is not null on conflict (chave_unica) do nothing""",
            str(id_escritorio), str(id_lead), MOTIVO, json.dumps({"texto": NOTA}, ensure_ascii=False))
    await servico.cancelar(pool, str(id_lead), MOTIVO)
    return True


async def reabrir(pool: Any, lead: Any) -> None:
    """O lead escreveu de um número dado como sem WhatsApp: ele tem, e a IA atende."""
    await pool.execute("""update agentesia_leads set estado = 'ativo', motivo_estado = null
                           where id = $1::uuid and estado = 'encerrado' and motivo_estado = $2""", lead.id, MOTIVO)
    lead.estado, lead.motivo_estado = "ativo", None
