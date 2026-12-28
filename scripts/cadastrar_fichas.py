"""Cadastra no app de resumo de conversas (aba Modelos, tabela resumodeconversa_modelos) as fichas dos produtos que não tinham:
Salário-Maternidade, Pedido em Análise, Acidente de Trabalho, Auxílio-Acidente Burnout e BPC Suspenso (dono, 27/12).

    python scripts/cadastrar_fichas.py              # só mostra o que faria
    python scripts/cadastrar_fichas.py --aplicar    # cadastra as que faltam
    python scripts/cadastrar_fichas.py --desfazer   # apaga as que este script criou e ninguém editou

Banco: AGENTESIA_BANCO_URL. Uma conexão, sem SET de sessão. Só INSERE: nunca muda um modelo que já existe (as fichas do
Auxílio-Acidente e do BPC são as do dono). Entram como não publicadas: não aparecem para quem usa aquele app até o dono clicar em
Publicar, e a ficha do contrato assinado (app/contrato/ficha.py) as usa do mesmo jeito. Depois de cadastradas, o texto que vale é
o de lá: editar em docs/ficha_cadastral/modelos não muda mais nada em produção."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from app.contrato import ficha  # noqa: E402

PASTA = RAIZ / "docs" / "ficha_cadastral" / "modelos"
NOVAS = {"salario_maternidade": "Ficha Cadastral (Salário-Maternidade)", "pedido_em_analise": "Ficha Cadastral (Pedido em Análise)",
         "acidente_de_trabalho": "Ficha Cadastral (Acidente de Trabalho)",
         "auxilio_acidente_burnout": "Ficha Cadastral (Auxílio-Acidente Burnout)", "bpc_suspenso": "Ficha Cadastral (BPC Suspenso)"}


def texto(familia: str) -> str:
    return (PASTA / f"{familia}.txt").read_text(encoding="utf-8").strip()


async def aplicar(conexao, gravar: bool) -> list[str]:
    """Cadastra as que faltam. Devolve o que fez (ou faria), uma linha por ficha."""
    ja = [dict(m) for m in await conexao.fetch("select id::text as id, nome, prompt, ativo, ordem from public.resumodeconversa_modelos")]
    ordem, feito = max((m["ordem"] for m in ja), default=-1), []
    for familia, nome in NOVAS.items():
        campos = len(ficha.ler_modelo(nome, texto(familia)).campos)
        if campos < ficha.MINIMO_DE_CAMPOS:
            raise SystemExit(f"{familia}: o modelo não foi entendido ({campos} campos)")
        if tem := ficha.escolher_modelo(ja, familia.replace("_", " ")):
            feito.append(f"já existe: {tem['nome']}")
            continue
        ordem += 1
        if gravar:
            await conexao.execute(
                """insert into public.resumodeconversa_modelos (id, nome, prompt, icone, ativo, ordem)
                   values ($1::uuid, $2, $3, 'FileText', false, $4) on conflict (id) do nothing""",
                ficha.MODELOS[familia], nome, texto(familia), ordem)
        feito.append(f"{'cadastrada' if gravar else 'cadastraria'}: {nome} ({campos} campos, ordem {ordem}, não publicada)")
    return feito


async def desfazer(conexao, gravar: bool) -> list[str]:
    feito = []
    for familia, nome in NOVAS.items():
        atual = await conexao.fetchval("select prompt from public.resumodeconversa_modelos where id = $1::uuid", ficha.MODELOS[familia])
        if atual is None or atual != texto(familia):
            feito.append(f"{'não está lá' if atual is None else 'editada depois, fica'}: {nome}")
            continue
        if gravar:
            await conexao.execute("delete from public.resumodeconversa_modelos where id = $1::uuid and prompt = $2", ficha.MODELOS[familia], atual)
        feito.append(f"apagada: {nome}")
    return feito


async def principal(gravar: bool, voltar: bool) -> None:
    import asyncpg

    conexao = await asyncpg.connect(os.environ["AGENTESIA_BANCO_URL"], statement_cache_size=0, timeout=20, command_timeout=30)
    try:
        async with conexao.transaction():
            for linha in await (desfazer if voltar else aplicar)(conexao, gravar):
                print(linha)
    finally:
        await conexao.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--aplicar", action="store_true")
    p.add_argument("--desfazer", action="store_true")
    a = p.parse_args()
    asyncio.run(principal(a.aplicar or a.desfazer, a.desfazer))
