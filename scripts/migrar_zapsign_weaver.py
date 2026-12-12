"""Traz o token da ZapSign de um cliente do Weaver para o escritório no sistema novo, sem o dono colar de novo
(pedido do dono, 12/12, migração da Paloma: "não ficar pedindo o token da ZapSign").

  python scripts/migrar_zapsign_weaver.py <id_conta no Weaver (sistemaia_contas.id)> <id_escritorio no sistema novo>

Mesmo caminho do painel (PUT /integracoes/zapsign): cofre do Supabase (vault), trava de isolamento (o mesmo token em
outro escritório é recusado), teste lendo os modelos e registro em agentesia_alteracoes. O token nunca é impresso nem
gravado em arquivo: vai do banco do Weaver (lido pela API do Supabase) direto para o cofre.

Ambiente: SUPABASE_ACCESS_TOKEN (lê o Weaver) e AGENTESIA_BANCO_URL (produção, 1 conexão, sem SET de sessão).
Depois: no painel, ZapSign › escolher o modelo do produto e Concluir (cadastra o aviso de assinatura).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import urllib.request

WEAVER = "iufswlfeceviybrbpbaq"


def _ler_token_weaver(id_conta: str) -> str:
    sql = (f"select config->>'api_token' t from sistemaia_integracoes where id_conta = '{id_conta}'::uuid "
           "and provedor = 'zapsign' and ativo order by updated_at desc nulls last limit 1")
    pedido = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{WEAVER}/database/query",
        data=json.dumps({"query": sql, "read_only": True}).encode(),
        headers={"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"], "Content-Type": "application/json",
                 "User-Agent": "lawchat-migracao"}, method="POST")
    linhas = json.load(urllib.request.urlopen(pedido, timeout=60))
    token = (linhas[0]["t"] if linhas else "") or ""
    if not token.strip():
        sys.exit("O Weaver não tem token da ZapSign ativo para esta conta.")
    return token.strip()


async def main(id_conta: str, id_escritorio: str) -> None:
    import asyncpg

    from app.canal.zapsign import URL_PRODUCAO, ErroZapSign, ZapSign
    from app.gestao.repositorio import RepositorioGestao

    token = _ler_token_weaver(id_conta)
    pool = await asyncpg.create_pool(os.environ["AGENTESIA_BANCO_URL"], min_size=1, max_size=1, statement_cache_size=0)
    try:
        repo = RepositorioGestao(pool)
        if await pool.fetchval(
                """select true from agentesia_integracoes i join vault.decrypted_secrets s on s.id = i.id_segredo_vault
                   where i.tipo = 'zapsign' and i.id_escritorio <> $1::uuid and s.decrypted_secret = $2 limit 1""",
                id_escritorio, token):
            sys.exit("Este token da ZapSign já está em outro escritório (isolamento): nada foi gravado.")
        atual = await repo.integracao(id_escritorio, "zapsign")
        id_segredo = await repo.guardar_segredo(f"agentesia_zapsign_{id_escritorio}", token,
                                                (atual or {}).get("id_segredo_vault"))
        final = token[-4:]
        await repo.salvar_integracao(id_escritorio, "zapsign", id_segredo_vault=id_segredo, final_segredo=final,
                                     situacao="pendente", config={"ambiente": "producao", "webhook_id": None,
                                                                  "webhook_em": None, "webhook_final": None})
        try:
            modelos = await ZapSign(token, URL_PRODUCAO).modelos()
            integracao = await repo.salvar_integracao(id_escritorio, "zapsign", situacao="ok",
                                                      config={"modelos_na_conta": len(modelos)})
        except ErroZapSign as erro:
            modelos = []
            integracao = await repo.salvar_integracao(id_escritorio, "zapsign", situacao="erro",
                                                      erro=f"A ZapSign respondeu com erro ({erro.motivo}).")
        await repo.registrar_alteracao(
            id_usuario=None, id_escritorio=id_escritorio, tabela="agentesia_integracoes", id_registro=integracao["id"],
            acao="conectou", resumo=f"Token da ZapSign trazido do Weaver na migração (final {final}): {integracao['situacao']}")
        print(f"ZapSign: {integracao['situacao']} (final {final}); modelos na conta: {len(modelos)}")
        for m in modelos:
            print(f"  - {m['nome']}")
    finally:
        await pool.close()


if __name__ == "__main__":
    if len(sys.argv) != 3 or not all(re.fullmatch(r"[0-9a-f-]{36}", a) for a in sys.argv[1:]):
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2]))
