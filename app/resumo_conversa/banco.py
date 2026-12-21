"""Banco do resumo de conversas (Postgres/Supabase).

A leitura da conversa é a mesma do analista (LeitorPostgres: conta + contato do mesmo escritório, canal do atendimento,
mensagens, ficha e fatos). Pool pequeno e próprio (AGENTESIA_RESUMO_CONEXOES, padrão 2) e leitura em transação READ
ONLY, sem SET de sessão no pooler. Escreve só o custo (cobranca.gravar_chamadas), o histórico e os pedidos salvos (028).
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from typing import Any

import asyncpg

from app import cobranca
from app.analista.banco import LeitorPostgres, _uuid
from app.banco.postgres import _reset_do_pool, token_helena
from app.resumo_conversa.servico import PLANO_MINIMO

log = logging.getLogger("agentesia.resumo")


async def abrir_pool(url: str) -> asyncpg.Pool:
    maximo = max(1, int(os.environ.get("AGENTESIA_RESUMO_CONEXOES", "2") or 2))
    return await asyncpg.create_pool(url, min_size=0, max_size=maximo, statement_cache_size=0,
                                     max_inactive_connection_lifetime=300, timeout=10, command_timeout=20,
                                     reset=_reset_do_pool())


async def fechar_pool(pool: Any) -> None:
    try:
        await asyncio.wait_for(pool.close(), 5)
    except asyncio.TimeoutError:
        pool.terminate()


class LeitorResumo(LeitorPostgres):
    def __init__(self, pool: Any) -> None:
        super().__init__(pool)
        self._tabelas: bool | None = None            # as tabelas da 028 existem?
        self._tabelas_ate = 0.0

    async def saldo(self, id_escritorio: str) -> float | None:
        """Disponível da carteira (saldo + bônus - consumo ainda não debitado). None: sem carteira."""
        async with self.pool.acquire() as conexao:
            atual = await cobranca.situacao(conexao, id_escritorio)
        if atual and atual.infinito:                  # saldo infinito (21/12): a tela não fala de saldo nem de custo
            return math.inf
        return round(atual.disponivel_brl, 2) if atual else None

    async def escritorio(self, *, id_conta: str, id_contato: str) -> str | None:
        id_conta = _uuid(id_conta)
        if not id_conta:
            return None
        await self._vincular(id_conta, str(id_contato))
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                dono = await self._dono(conexao, id_conta, str(id_contato))
        return dono["id_escritorio"] if dono else None

    async def preco(self, id_escritorio: str) -> tuple[float, float]:
        """Cotação do dólar e markup que o gatilho agentesia_precificar_chamada vai usar nesta conta."""
        linha = await self.pool.fetchrow(
            """select v.cotacao_usd_brl::float8 as cotacao, coalesce(c.markup, v.markup)::float8 as markup
               from agentesia_cobranca_vigente() v
               left join agentesia_carteiras c on c.id_escritorio = $1::uuid""", id_escritorio)
        return (linha["cotacao"], linha["markup"]) if linha else (None, None)

    async def token_helena(self, id_escritorio: str) -> str | None:
        async with self.pool.acquire() as conexao:
            return await token_helena(conexao, id_escritorio)

    async def plano_ok(self, *, id_escritorio: str | None = None, id_conta: str | None = None) -> bool:
        """O plano da carteira é o Ouro ou um de ordem maior (Diamante)? Sem plano ou conta desconhecida: não."""
        id_conta = _uuid(id_conta) if id_conta else None
        if not id_escritorio and not id_conta:
            return False
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                return bool(await conexao.fetchval(
                    """select coalesce(p.ordem >= (select m.ordem from agentesia_planos m where m.codigo = $3), false)
                       from agentesia_escritorios e
                       join agentesia_carteiras c on c.id_escritorio = e.id
                       join agentesia_planos p on p.id = c.id_plano
                       where e.situacao = 'ativo'          -- conta desabilitada ou cancelada: fechado (21/12)
                         and (($1::uuid is not null and e.id = $1::uuid) or ($2::uuid is not null and e.id_conta_helena = $2::uuid))
                       limit 1""", id_escritorio, id_conta, PLANO_MINIMO))

    async def planos_que_liberam(self, *, id_conta: str) -> dict[str, Any]:
        id_conta = _uuid(id_conta)
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                atual = await conexao.fetchrow(
                    """select p.nome, p.selo from agentesia_escritorios e
                       join agentesia_carteiras c on c.id_escritorio = e.id join agentesia_planos p on p.id = c.id_plano
                       where e.id_conta_helena = $1::uuid limit 1""", id_conta) if id_conta else None
                liberam = await conexao.fetch(
                    """select nome, selo from agentesia_planos
                       where ativo and ordem >= (select ordem from agentesia_planos where codigo = $1) order by ordem""",
                    PLANO_MINIMO)
        return {"atual": dict(atual) if atual else None, "liberam": [dict(p) for p in liberam]}

    # ------------------------------------------------------------------ 028
    async def _tem_tabelas(self) -> bool:
        """As tabelas da 028 existem? Guardado depois da 1ª resposta positiva; sem elas, confere de novo a cada 5 min."""
        agora = time.monotonic()
        if self._tabelas is True or (self._tabelas is False and agora < self._tabelas_ate):
            return bool(self._tabelas)
        tem = bool(await self.pool.fetchval(
            "select to_regclass('public.agentesia_resumos') is not null and to_regclass('public.agentesia_resumo_prompts') is not null"))
        if not tem:
            log.warning("resumo: sem a migração 028 (agentesia_resumos): histórico e pedidos salvos desligados")
            self._tabelas_ate = agora + 300
        self._tabelas = tem
        return tem

    async def gravar_resumo(self, *, id_escritorio: str, id_contato: str | None, id_lead: str | None,
                            id_atendimento: str | None, tipo: str, titulo: str, pedido: str | None, texto: str,
                            autor: str | None, nota_enviada: bool, modelo: str | None, tokens: int, custo_usd: float,
                            duracao_ms: int | None, custo_brl: float | None = None) -> str | None:
        if not id_contato or not await self._tem_tabelas():
            return None
        return await self.pool.fetchval(
            """insert into agentesia_resumos (id_escritorio, id_contato, id_lead, id_atendimento, tipo, titulo, pedido,
                                               texto, autor, nota_enviada, modelo, tokens, custo_usd, duracao_ms, custo_brl)
               values ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
               returning id::text""",
            id_escritorio, id_contato, id_lead, id_atendimento, tipo, titulo, pedido, texto, autor, nota_enviada,
            modelo, int(tokens or 0), float(custo_usd or 0), duracao_ms, custo_brl)

    async def historico(self, *, id_conta: str, id_contato: str, limite: int,
                        id_atendimento: str | None = None) -> list[dict[str, Any]] | None:
        """Resumos do contato; com o atendimento, só os pedidos nele (o chat aberto)."""
        id_conta = _uuid(id_conta)
        if not id_conta or not await self._tem_tabelas():
            return None
        await self._vincular(id_conta, str(id_contato))
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                dono = await self._dono(conexao, id_conta, str(id_contato))
                if dono is None:
                    return None
                linhas = await conexao.fetch(
                    """select id::text as id, tipo, titulo, texto, autor, nota_enviada, custo_brl::float8 as custo_brl, criado_em
                       from agentesia_resumos where id_contato = $1::uuid and id_escritorio = $2::uuid
                         and ($4::text is null or id_atendimento = $4)
                       order by criado_em desc limit $3""", dono["id_contato"], dono["id_escritorio"], int(limite),
                    id_atendimento)
        return [dict(l) for l in linhas]

    async def pedidos(self, *, id_escritorio: str) -> list[dict[str, Any]]:
        if not await self._tem_tabelas():
            return []
        linhas = await self.pool.fetch(
            """select id::text as id, titulo, texto, autor from agentesia_resumo_prompts
               where id_escritorio = $1::uuid and ativo order by lower(titulo)""", id_escritorio)
        return [dict(l) for l in linhas]

    async def salvar_pedido(self, *, id_escritorio: str, id_pedido: str | None, titulo: str, texto: str,
                            autor: str | None) -> str | None:
        if not await self._tem_tabelas():
            return None
        if id_pedido:
            if not _uuid(id_pedido):
                return None
            return await self.pool.fetchval(
                """update agentesia_resumo_prompts set titulo = $3, texto = $4, autor = coalesce($5, autor),
                          atualizado_em = now()
                   where id = $1::uuid and id_escritorio = $2::uuid and ativo returning id::text""",
                id_pedido, id_escritorio, titulo, texto, autor)
        return await self.pool.fetchval(
            """insert into agentesia_resumo_prompts (id_escritorio, titulo, texto, autor)
               values ($1::uuid, $2, $3, $4) returning id::text""", id_escritorio, titulo, texto, autor)

    async def apagar_pedido(self, *, id_escritorio: str, id_pedido: str) -> bool:
        if not _uuid(id_pedido) or not await self._tem_tabelas():
            return False
        feito = await self.pool.execute(
            """update agentesia_resumo_prompts set ativo = false, atualizado_em = now()
               where id = $1::uuid and id_escritorio = $2::uuid and ativo""", id_pedido, id_escritorio)
        return feito.endswith(" 1")
