"""Desabilitar conta (dono, 21/12): "é um cliente cancelado, mas queremos manter as métricas do que ele fechou com a gente".

Desabilitar para TUDO da conta: agentes pausados, webhooks (LawChat, ZapSign, Inlead, agendador) ignorados, follow-ups,
ações da fila e mensagens agendadas cancelados, recarga automática sem cobrar, analista e resumo fechados e o painel do
cliente sem acesso (inclusive quem já estava com a sessão aberta). Nada é apagado: leads, contratos, custos e recargas
seguem no Placar e nos relatórios do superadmin.

A situação vira 'encerrado' (a mesma da conta cancelada na LawChat, que os outros módulos já respeitam) e a marca
config.desabilitada guarda quem, quando, o motivo e quais agentes estavam ligados. Reabilitar devolve a situação e liga de
novo só esses agentes; o que foi cancelado na fila não volta (mensagem velha não sai de repente).
"""

from __future__ import annotations

import json
import time
from typing import Any

MOTIVO = "conta_desabilitada"
_INATIVAS: dict[str, tuple[float, bool]] = {}
_INATIVAS_S = 30.0


async def desligar_tudo(conexao: Any, id_escritorio: str, motivo: str) -> dict[str, Any]:
    """Para o que roda sozinho na conta, dentro da transação de quem chama. Devolve o que parou."""
    agentes = [str(r["id"]) for r in await conexao.fetch(
        "update agentesia_agentes set situacao = 'pausado' where id_escritorio = $1::uuid and situacao = 'ativo' returning id",
        id_escritorio)]
    followups = await conexao.execute(
        """update agentesia_followups set situacao = 'cancelado', motivo = $2
            where id_escritorio = $1::uuid and situacao in ('pendente', 'reservado')""", id_escritorio, motivo)
    acoes = await conexao.execute(
        """update agentesia_acoes set situacao = 'cancelada', erro = $2, atualizado_em = now()
            where id_escritorio = $1::uuid and situacao = 'pendente'""", id_escritorio, motivo)
    agendadas = "UPDATE 0"
    if await conexao.fetchval("select to_regclass('public.agentesia_agendador_itens') is not null"):
        agendadas = await conexao.execute(
            """update agentesia_agendador_itens set situacao = 'cancelada', motivo = $2
                where id_escritorio = $1::uuid and situacao in ('pendente', 'aguardando')""", id_escritorio, motivo)
        await conexao.execute(
            """update agentesia_agendador_execucoes set situacao = 'cancelada', motivo = $2, terminada_em = now()
                where id_escritorio = $1::uuid and situacao in ('ativa', 'pausada')""", id_escritorio, motivo)
    return {"agentes": agentes, "followups": int(followups.split()[-1]), "acoes": int(acoes.split()[-1]),
            "agendadas": int(agendadas.split()[-1])}


async def desabilitar(pool: Any, id_escritorio: str, *, id_usuario: str | None, nome_usuario: str, motivo: str) -> dict[str, Any] | None:
    """None = a conta já não estava ativa."""
    async with pool.acquire() as conexao, conexao.transaction():
        ativa = await conexao.fetchval(
            "select true from agentesia_escritorios where id = $1::uuid and situacao = 'ativo' for update", id_escritorio)
        if not ativa:
            return None
        parou = await desligar_tudo(conexao, id_escritorio, MOTIVO)
        marca = {"por": nome_usuario, "id_usuario": id_usuario, "motivo": motivo, "agentes": parou["agentes"]}
        await conexao.execute(
            """update agentesia_escritorios set situacao = 'encerrado', atualizado_em = now(),
                      config = jsonb_set(coalesce(config, '{}'::jsonb), '{desabilitada}', $2::jsonb || jsonb_build_object('em', now()))
                where id = $1::uuid""", id_escritorio, json.dumps(marca, ensure_ascii=False))
        # Cobrança recorrente do Pix automático mora no Asaas: o sistema avisa, quem cancela é uma pessoa.
        pix = await conexao.fetchval(
            """select upper(coalesce(config->'asaas'->'pix_automatico'->>'status', '')) in ('ACTIVE', 'CREATED')
                 from agentesia_escritorios where id = $1::uuid""", id_escritorio)
    esquecer(id_escritorio)
    return {**parou, "agentes": len(parou["agentes"]), "pix_automatico_ativo": bool(pix)}


async def reabilitar(pool: Any, id_escritorio: str) -> dict[str, Any] | None:
    """Só a conta desabilitada pelo botão (a cancelada na LawChat volta por lá). None = não estava desabilitada assim."""
    async with pool.acquire() as conexao, conexao.transaction():
        marca = await conexao.fetchval(
            "select config->'desabilitada' from agentesia_escritorios where id = $1::uuid and situacao = 'encerrado' for update",
            id_escritorio)
        marca = json.loads(marca) if isinstance(marca, str) else marca
        if not marca:
            return None
        await conexao.execute(
            "update agentesia_escritorios set situacao = 'ativo', atualizado_em = now(), config = config - 'desabilitada' where id = $1::uuid",
            id_escritorio)
        ligados = await conexao.execute(
            """update agentesia_agentes set situacao = 'ativo'
                where id_escritorio = $1::uuid and situacao = 'pausado' and id::text = any($2::text[])""",
            id_escritorio, list(marca.get("agentes") or []))
    esquecer(id_escritorio)
    return {"agentes": int(ligados.split()[-1])}


def esquecer(id_escritorio: str | None = None) -> None:
    if id_escritorio is None:
        _INATIVAS.clear()
    else:
        _INATIVAS.pop(str(id_escritorio), None)


async def conta_encerrada(pool: Any, id_escritorio: str) -> bool:
    """Os webhooks da conta desabilitada (ou cancelada) são ignorados sem gravar nada. Guardado por 30 s; se o banco falhar,
    segue o caminho normal (não perde mensagem de quem está ativo)."""
    chave = str(id_escritorio).lower()
    item = _INATIVAS.get(chave)
    if item and item[0] > time.monotonic():
        return item[1]
    try:
        encerrada = await pool.fetchval("select situacao = 'encerrado' from agentesia_escritorios where id::text = $1", chave) is True
    except Exception:  # noqa: BLE001
        return False
    _INATIVAS[chave] = (time.monotonic() + _INATIVAS_S, encerrada)
    return encerrada
