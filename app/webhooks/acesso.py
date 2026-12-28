"""Quem vê os Webhooks no painel (tabela agentesia_webhooks_acesso, uma linha só).

Nasce em 'ninguem': só a equipe LawChat vê, até o dono aprovar. Depois ele escolhe: só Ouro e Diamante ou todas as contas;
e pode liberar uma conta antes das outras. Só controla a TELA (e a API dela): webhook que já existe continua enviando até
alguém desligar.
"""

from __future__ import annotations

from typing import Any

from app.webhooks.registro import tabela_existe

ALCANCES = {"ninguem": "Só a equipe LawChat", "ouro": "Contas Ouro e Diamante", "todos": "Todas as contas"}


async def ler(pool: Any) -> dict[str, Any]:
    linha = await pool.fetchrow("select alcance, escritorios::text[] as escritorios from agentesia_webhooks_acesso where id = 1")
    return {"alcance": linha["alcance"], "escritorios": list(linha["escritorios"])} if linha else {"alcance": "ninguem", "escritorios": []}


def liberada_a_parte(atual: dict[str, Any], id_escritorio: str) -> bool:
    return str(id_escritorio).lower() in {e.lower() for e in atual["escritorios"]}


async def liberada(pool: Any, id_escritorio: str) -> bool:
    """A conta (os usuários dela) pode usar? A equipe LawChat não passa por aqui: vê sempre."""
    if not await tabela_existe(pool):
        return False
    atual = await ler(pool)
    if atual["alcance"] == "todos" or liberada_a_parte(atual, id_escritorio):
        return True
    if atual["alcance"] != "ouro":
        return False
    from app import cobranca

    return await cobranca.libera_no_plano(pool, id_escritorio, cobranca.PLANO_OURO)


async def gravar(pool: Any, *, id_usuario: str | None, alcance: str | None = None, conta: str | None = None,
                 liberar: bool | None = None) -> dict[str, Any]:
    """Muda o alcance geral ou libera/tira uma conta só. Devolve como ficou. Cria a linha se ela não existir."""
    linha = await pool.fetchrow(
        """insert into agentesia_webhooks_acesso as a (id, alcance, escritorios, id_usuario)
           values (1, coalesce($1::text, 'ninguem'), case when $3::boolean then array[$2::uuid] else '{}'::uuid[] end, $4::uuid)
           on conflict (id) do update
              set alcance = coalesce($1::text, a.alcance),
                  escritorios = case when $3::boolean is null then a.escritorios
                                     when $3 then array_append(array_remove(a.escritorios, $2::uuid), $2::uuid)
                                     else array_remove(a.escritorios, $2::uuid) end,
                  id_usuario = excluded.id_usuario, atualizado_em = now()
           returning alcance, escritorios::text[] as escritorios""", alcance, conta, liberar, id_usuario)
    return {"alcance": linha["alcance"], "escritorios": list(linha["escritorios"])}
