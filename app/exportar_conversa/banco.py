"""O que o app lê do nosso banco (Postgres/Supabase): conta, plano, token e o que completa a conversa.

Só leitura, em transação READ ONLY, com pool pequeno e próprio (AGENTESIA_EXPORTAR_CONEXOES, padrão 2) e sem SET de
sessão no pooler. As duas exceções são de peças que já existem: o registro em Superadmin › Logs e o token gerado pela
conta (com AGENTESIA_HELENA_TOKEN_PARCEIRO), guardado no cofre como no cadastro do escritório.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import asyncpg

from app.banco.postgres import _reset_do_pool, token_helena

log = logging.getLogger("agentesia.exportar")

PLANO_MINIMO = "master"              # Ouro: vale ele e os de ordem maior (Diamante)
ORDEM_DO_OURO = 40                   # se o plano mudar de código, a régua continua valendo
LOTE = 1000


async def abrir_pool(url: str) -> asyncpg.Pool:
    maximo = max(1, int(os.environ.get("AGENTESIA_EXPORTAR_CONEXOES", "2") or 2))
    return await asyncpg.create_pool(url, min_size=0, max_size=maximo, statement_cache_size=0,
                                     max_inactive_connection_lifetime=300, timeout=10, command_timeout=20,
                                     reset=_reset_do_pool())


async def fechar_pool(pool: Any) -> None:
    try:
        await asyncio.wait_for(pool.close(), 5)
    except asyncio.TimeoutError:
        pool.terminate()


class LeitorExportar:
    def __init__(self, pool: Any) -> None:
        self.pool = pool

    async def escritorio(self, id_conta: str) -> dict[str, Any] | None:
        """O escritório da conta, com `ativo` e `liberado` (plano). Sem carteira ou sem plano: não liberado."""
        async with self.pool.acquire() as conexao, conexao.transaction(readonly=True):
            linha = await conexao.fetchrow(
                """select e.id::text as id,
                          coalesce(nullif(btrim(e.config->'dados_escritorio'->>'nome'), ''), e.nome) as nome,
                          coalesce(nullif(btrim(e.config->'dados_escritorio'->>'logo'), ''),
                                   nullif(btrim(e.dados_helena->'conta'->>'foto'), '')) as logo,
                          coalesce(e.situacao = 'ativo', false) as ativo, p.nome as plano, p.selo as selo_do_plano,
                          coalesce(p.ordem >= coalesce((select m.ordem from agentesia_planos m where m.codigo = $2), $3),
                                   false) as liberado
                     from agentesia_escritorios e
                     left join agentesia_carteiras c on c.id_escritorio = e.id
                     left join agentesia_planos p on p.id = c.id_plano
                    where e.id_conta_helena = $1::uuid""", id_conta, PLANO_MINIMO, ORDEM_DO_OURO)
        return dict(linha) if linha else None

    async def planos_que_liberam(self, escritorio: dict[str, Any]) -> dict[str, Any]:
        """O plano da conta e os que abrem o app, para o cartão da tela."""
        async with self.pool.acquire() as conexao, conexao.transaction(readonly=True):
            liberam = await conexao.fetch(
                """select nome, selo from agentesia_planos
                    where ativo and ordem >= coalesce((select ordem from agentesia_planos where codigo = $1), $2)
                    order by ordem""", PLANO_MINIMO, ORDEM_DO_OURO)
        atual = {"nome": escritorio["plano"], "selo": escritorio.get("selo_do_plano")} if escritorio.get("plano") else None
        return {"atual": atual, "liberam": [dict(p) for p in liberam]}

    async def contas_liberadas(self) -> list[dict[str, Any]]:
        """As contas que podem usar (para gerar os links): escritório ativo, com conta na Helena, no Ouro ou acima."""
        async with self.pool.acquire() as conexao, conexao.transaction(readonly=True):
            linhas = await conexao.fetch(
                """select e.nome, e.id_conta_helena::text as id_conta, p.nome as plano
                     from agentesia_escritorios e
                     join agentesia_carteiras c on c.id_escritorio = e.id
                     join agentesia_planos p on p.id = c.id_plano
                    where e.situacao = 'ativo' and e.id_conta_helena is not null
                      and p.ordem >= coalesce((select ordem from agentesia_planos where codigo = $1), $2)
                    order by lower(e.nome)""", PLANO_MINIMO, ORDEM_DO_OURO)
        return [dict(l) for l in linhas]

    async def token(self, id_escritorio: str) -> str | None:
        async with self.pool.acquire() as conexao, conexao.transaction(readonly=True):
            return await token_helena(conexao, id_escritorio)

    async def token_gerado_pela_conta(self, id_escritorio: str, gerar: Any) -> str | None:
        from app.agendador.banco import RepoAgendador
        return await RepoAgendador(self.pool).token_gerado_pela_conta(id_escritorio, gerar)

    async def completar(self, id_escritorio: str, ids: list[str]) -> dict[str, dict[str, Any]]:
        """Pelo id da mensagem na Helena: quem falou (ia, humano, automacao), o nome do agente e a fala do áudio.

        Conversa sem IA não tem linha nenhuma: devolve {} e o PDF sai igual, só com o que a Helena diz."""
        achadas: dict[str, dict[str, Any]] = {}
        for i in range(0, len(ids), LOTE):
            async with self.pool.acquire() as conexao, conexao.transaction(readonly=True):
                linhas = await conexao.fetch(
                    """select m.id_externo, m.autor, case when m.autor = 'ia' then a.nome end as agente,
                              case when m.tipo in ('audio', 'video') then m.texto_extraido end as texto_extraido
                         from agentesia_mensagens m
                         left join agentesia_leads l on l.id = m.id_lead
                         left join agentesia_agentes a on a.id = l.id_agente
                        where m.id_escritorio = $1::uuid and m.id_externo is not null and m.id_externo = any($2::text[])""",
                    id_escritorio, ids[i:i + LOTE])
            achadas.update({l["id_externo"]: dict(l) for l in linhas})
        return achadas

    async def registrar(self, **dados: Any) -> None:
        """Quem exportou, quando e o tamanho, em Superadmin › Logs. Nunca o conteúdo, o nome ou o telefone do contato."""
        from app.gestao.log_plataforma import registrar
        await registrar(self.pool, **dados)
