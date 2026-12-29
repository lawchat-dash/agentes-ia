"""Os avisos da plataforma sobre a conversa: alguém assumiu, transferiu ou encerrou (dono, 29/12: a aba Atendimento anda junto
com a lateral da plataforma, o "Meus" e o "Outros").

O aviso chega no app da IA (/webhook/helena/{id_escritorio}) e o painel é outro processo: a situação fica numa linha por
atendimento em agentesia_eventos_recebidos (tipo 'atendimento', id_externo 'atendimento:<id>'), que o painel lê (rotas_supervisao).
Só ids: nada do contato nem da conversa. O corpo não é documentado: quando não dá para saber com quem a conversa ficou, a linha
diz só que algo mudou ("completo": false) e o painel pergunta à plataforma.

Não liga nem desliga a IA: quem faz isso continua sendo a fala da equipe e a tela do site.
AGENTESIA_AVISOS_DA_EQUIPE=0 ignora os avisos (a aba volta a depender só da leitura de 30 em 30 segundos).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

log = logging.getLogger(__name__)

EVENTOS = ("SESSION_UPDATE", "SESSION_COMPLETE")
TIPO = "atendimento"
ENCERRADA = ("COMPLETED", "CLOSED", "FINISHED", "CANCELED", "CANCELLED")
REPETE_S = 600.0                             # a mesma situação de novo (a plataforma avisa a cada mensagem) não vai ao banco
SEM_DADOS_S = 20.0                           # aviso que só diz "mudou": no máximo um a cada 20 s por conversa
_ID = re.compile(r"[0-9A-Za-z-]{1,64}")
_vistos: dict[str, tuple[float, tuple[Any, ...]]] = {}


def ligado() -> bool:
    return os.environ.get("AGENTESIA_AVISOS_DA_EQUIPE", "1").strip() != "0"


def _dic(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def ler_evento(corpo: dict[str, Any]) -> dict[str, Any] | None:
    """O aviso em qualquer dos formatos prováveis (a conversa no próprio `content` ou em `content.session`). None = não é desse aviso."""
    evento = str(corpo.get("eventType") or "").upper()
    if evento not in EVENTOS:
        return None
    conteudo = _dic(corpo.get("content"))
    s = _dic(conteudo.get("session")) or conteudo
    situacao = "COMPLETED" if evento == "SESSION_COMPLETE" else str(s.get("status") or "").upper()
    tem_usuario = "userId" in s or isinstance(s.get("user"), dict)
    usuario = str(s.get("userId") or _dic(s.get("user")).get("id") or "")
    id_sessao = str(s.get("id") or s.get("sessionId") or conteudo.get("sessionId") or "")
    return {"id_sessao": id_sessao if _ID.fullmatch(id_sessao) else None, "situacao": situacao, "id_usuario": usuario if _ID.fullmatch(usuario) else None,
            "id_conta": str(s.get("companyId") or conteudo.get("companyId") or corpo.get("companyId") or "").lower() or None,
            "completo": situacao in ENCERRADA or bool(situacao and tem_usuario), "campos": sorted(str(k)[:40] for k in s)[:60]}


async def receber(pool: Any, id_escritorio: str, corpo: dict[str, Any]) -> dict[str, Any] | None:
    """None = não é aviso de atendimento. Nunca derruba o webhook: é um complemento da aba."""
    aviso = ler_evento(corpo)
    if aviso is None:
        return None
    if not ligado() or not aviso["id_sessao"]:
        return {"feito": "ignorado", "motivo": "atendimento_sem_uso"}
    chave, estado, momento = f"{id_escritorio}:{aviso['id_sessao']}", (aviso["completo"], aviso["situacao"], aviso["id_usuario"]), time.monotonic()
    visto = _vistos.get(chave)
    if visto and visto[1] == estado and momento - visto[0] < (REPETE_S if aviso["completo"] else SEM_DADOS_S):
        return {"feito": "ignorado", "motivo": "atendimento_igual"}
    try:
        if aviso["id_conta"] and aviso["id_conta"] != str(await pool.fetchval(
                "select id_conta_helena::text from agentesia_escritorios where id = $1::uuid", id_escritorio) or "").lower():
            return {"feito": "ignorado", "motivo": "conta_de_outro_escritorio"}
        # Os nomes dos campos só ficam quando faltou dado: é o que mostra o formato real para corrigir a leitura.
        dados = {"situacao": aviso["situacao"], "id_usuario": aviso["id_usuario"], "completo": aviso["completo"],
                 **({} if aviso["completo"] else {"campos": aviso["campos"]})}
        await pool.execute(
            """insert into agentesia_eventos_recebidos (id_escritorio, origem, id_externo, tipo, payload, situacao, processado_em)
               values ($1::uuid, 'helena', $2, $3, $4::jsonb, 'processado', now())
               on conflict (origem, id_externo) do update set payload = excluded.payload, recebido_em = now(), processado_em = now()
                where agentesia_eventos_recebidos.id_escritorio = excluded.id_escritorio""",
            id_escritorio, f"{TIPO}:{aviso['id_sessao']}", TIPO, json.dumps(dados))
    except Exception:  # noqa: BLE001
        log.warning("aviso de atendimento não gravado", exc_info=True)
        return {"feito": "ignorado", "motivo": "atendimento_nao_gravado"}
    if len(_vistos) > 20000:
        _vistos.clear()
    _vistos[chave] = (momento, estado)
    return {"feito": "atendimento"}
