"""Leitura do analista no Postgres (Supabase).

Pool pequeno e próprio (AGENTESIA_ANALISTA_CONEXOES, padrão 2): uma carga de perguntas nunca toma as conexões do
atendimento. Toda leitura vai numa transação READ ONLY (nada de SET de sessão no pooler, que já deixou o app em só
leitura por 20 min em 09/12). A única escrita é o custo da pergunta (app.cobranca.gravar_chamadas).
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from typing import Any

import asyncpg

from app import cobranca
from app.analista.servico import Contexto
from app.banco.postgres import _reset_do_pool
from app.modelo import Chamada

LIMITE_DE_MENSAGENS = 3000      # as mais recentes; acima disso o texto já seria cortado pelo tamanho


def _uuid(valor: str | None) -> str | None:
    try:
        return str(uuid.UUID(str(valor))) if valor else None
    except ValueError:
        return None


async def abrir_pool(url: str) -> asyncpg.Pool:
    maximo = max(1, int(os.environ.get("AGENTESIA_ANALISTA_CONEXOES", "2") or 2))
    return await asyncpg.create_pool(url, min_size=0, max_size=maximo, statement_cache_size=0,
                                     max_inactive_connection_lifetime=300, timeout=10, command_timeout=15,
                                     reset=_reset_do_pool())


async def fechar_pool(pool: Any) -> None:
    """Fecha com prazo (como RepositorioPostgres.fechar): conexão que não fecha em 5 s é cortada."""
    try:
        await asyncio.wait_for(pool.close(), 5)
    except asyncio.TimeoutError:
        pool.terminate()


class LeitorPostgres:
    def __init__(self, pool: Any) -> None:
        self.pool = pool

    async def ler(self, *, id_conta: str, id_contato: str, id_atendimento: str | None) -> Contexto | None:
        id_conta = _uuid(id_conta)
        if not id_conta:
            return None
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                return await self._ler(conexao, id_conta, str(id_contato), id_atendimento)

    async def _ler(self, conexao: Any, id_conta: str, id_contato_helena: str,
                   id_atendimento: str | None) -> Contexto | None:
        dono = await conexao.fetchrow(
            """select e.id::text as id_escritorio, c.id::text as id_contato
               from agentesia_escritorios e
               join agentesia_contatos c on c.id_escritorio = e.id
               where e.id_conta_helena = $1::uuid and c.id_contato_helena = $2
               limit 1""", id_conta, id_contato_helena)
        if dono is None:
            return None
        leads = [dict(l) for l in await conexao.fetch(
            """select l.id::text as id, l.id_canal::text as id_canal, l.id_sessao_helena, l.estado,
                      l.motivo_estado as motivo, a.nome as agente, a.produto, et.codigo as etapa
               from agentesia_leads l
               left join agentesia_agentes a on a.id = l.id_agente
               left join agentesia_agente_etapas et on et.id = l.id_etapa
               where l.id_contato = $1::uuid and l.id_escritorio = $2::uuid
               order by coalesce(l.ultima_mensagem_lead_em, l.criado_em) desc""",
            dono["id_contato"], dono["id_escritorio"])]
        if not leads:
            return None
        # O atendimento aberto diz o canal (como o n8n, que só juntava sessões do mesmo canal); sem ele, todos.
        aberto = next((l for l in leads if id_atendimento and l.get("id_sessao_helena") == id_atendimento), None)
        if aberto is not None:
            leads = [l for l in leads if l["id_canal"] == aberto["id_canal"]]
        principal = aberto or leads[0]
        ids = [l["id"] for l in leads]
        mensagens = [dict(m) for m in await conexao.fetch(
            """select * from (
                 select autor, tipo, texto, texto_extraido, enviada_em, registrada_em, id
                 from agentesia_mensagens
                 where id_lead = any($1::uuid[]) and autor <> 'sistema'
                 order by enviada_em desc, registrada_em desc, id desc
                 limit $2) recentes
               order by enviada_em, registrada_em, id""", ids, LIMITE_DE_MENSAGENS)]
        resumo = await conexao.fetchval("select resumo from agentesia_lead_resumo where id_lead = $1::uuid",
                                        principal["id"])
        fatos = [dict(f) for f in await conexao.fetch(
            """select chave, valor, trecho from agentesia_lead_fatos
               where id_lead = $1::uuid and substituido_em is null
               order by criado_em""", principal["id"])]
        for f in fatos:
            if isinstance(f.get("valor"), str):
                try:
                    f["valor"] = json.loads(f["valor"])
                except ValueError:
                    pass
        situacao = [{k: l.get(k) for k in ("agente", "produto", "etapa", "estado", "motivo")} for l in leads]
        return Contexto(id_escritorio=dono["id_escritorio"], id_lead=principal["id"], situacao=situacao,
                        resumo=resumo, fatos=fatos, mensagens=mensagens)

    async def bloqueado(self, id_escritorio: str) -> bool:
        return await cobranca.bloqueado(self.pool, id_escritorio)

    async def gravar_chamadas(self, *, id_escritorio: str, id_lead: str | None, chamadas: list[Chamada]) -> None:
        await cobranca.gravar_chamadas(self.pool, id_escritorio=id_escritorio, chamadas=chamadas, id_lead=id_lead)
