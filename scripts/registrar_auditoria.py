"""Põe no Placar da IA o resultado de uma auditoria de conversas (dono, 20/12: "o motor segurou é vago, quero saber o que
a IA está errando, com base nas auditorias que a gente faz").

Toda auditoria (feita por agentes ou por gente) termina rodando este script. Ele grava em agentesia_eventos:
  erro_auditado      um por erro CONFIRMADO (lido na conversa, com o trecho)
  conversa_auditada  um por conversa LIDA, com erro ou sem (é o que dá o "% sem erro da IA" e o "por que parou")
Nada é enviado a lead nem a cliente. Rodar de novo o mesmo arquivo não duplica.

Arquivo (JSON):
  {"de": "2026-12-13", "ate": "2026-12-19",
   "lidas": [{"id": "<lead>", "por_que_parou": "lead_sumiu_no_meio", "nota": "..."}],
   "erros": [{"id": "<lead>", "quando": "2026-12-18 21:56", "causa": "Travou no contrato ou na assinatura",
              "gravidade": "grave|media|leve", "perdeu_lead": true, "lead_disse": "...", "ia_disse": "...",
              "por_que": "...", "como_corrigir": "..."}]}
Os motivos de parada estão em app/gestao/placar_calculo.py (MOTIVOS_DE_PARADA).

  .venv/Scripts/python scripts/registrar_auditoria.py auditoria.json            mostra o que faria
  .venv/Scripts/python scripts/registrar_auditoria.py auditoria.json --gravar   grava
Banco: AGENTESIA_BANCO_URL (ambiente ou .env.producao). Uma conexão só, em lotes pequenos.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.gestao.placar_base import TIPO_CONVERSA_AUDITADA, TIPO_ERRO_AUDITADO  # noqa: E402
from app.gestao.placar_calculo import MOTIVOS_DE_PARADA  # noqa: E402

GRAVIDADES = ("grave", "media", "leve")
LOTE = 100


def conferir(dados: dict[str, Any]) -> list[str]:
    """Problemas do arquivo (lista vazia = pode gravar)."""
    erros = []
    try:
        de, ate = date.fromisoformat(dados["de"]), date.fromisoformat(dados["ate"])
        if de > ate:
            erros.append("'de' depois de 'ate'")
    except (KeyError, ValueError):
        return ["'de' e 'ate' precisam ser datas AAAA-MM-DD"]
    for i, e in enumerate(dados.get("erros") or []):
        falta = [c for c in ("id", "quando", "causa", "gravidade", "por_que") if not e.get(c)]
        if falta:
            erros.append(f"erro {i}: falta {', '.join(falta)}")
        elif e["gravidade"] not in GRAVIDADES:
            erros.append(f"erro {i}: gravidade {e['gravidade']!r}")
        else:
            try:
                datetime.fromisoformat(e["quando"])
            except ValueError:
                erros.append(f"erro {i}: quando {e['quando']!r}")
    lidas = {c.get("id") for c in dados.get("lidas") or []}
    erros += [f"erro {i}: o lead não está em 'lidas'" for i, e in enumerate(dados.get("erros") or []) if e.get("id") not in lidas]
    for i, c in enumerate(dados.get("lidas") or []):
        if not c.get("id") or (c.get("por_que_parou") or "ainda_em_andamento") not in MOTIVOS_DE_PARADA:
            erros.append(f"lida {i}: id ou por_que_parou inválido")
    return erros


def linhas(dados: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """(lead, tipo, descrição, detalhe) de cada evento; `chave` no detalhe evita duplicar."""
    saida = []
    for e in dados.get("erros") or []:
        chave = hashlib.sha256(f"{e['id']}|{e['quando']}|{e['causa']}".encode()).hexdigest()[:24]
        det = {"chave": chave, **{k: e.get(k) for k in ("quando", "causa", "gravidade", "perdeu_lead", "lead_disse", "ia_disse",
                                                       "por_que", "como_corrigir") if e.get(k) not in (None, "")}}
        saida.append((e["id"], TIPO_ERRO_AUDITADO, f"Erro da IA confirmado na auditoria: {e['causa']}.", json.dumps(det, ensure_ascii=False)))
    for c in dados.get("lidas") or []:
        chave = f"{c['id']}|{dados['de']}|{dados['ate']}"
        det = {"chave": chave, "de": dados["de"], "ate": dados["ate"],
               **{k: c[k] for k in ("por_que_parou", "nota") if c.get(k)}}
        saida.append((c["id"], TIPO_CONVERSA_AUDITADA, "Conversa lida na auditoria.", json.dumps(det, ensure_ascii=False)))
    return saida


async def gravar(conexao: Any, eventos: list[tuple[str, str, str, str]]) -> int:
    novos = 0
    for i in range(0, len(eventos), LOTE):
        lote = eventos[i:i + LOTE]
        async with conexao.transaction():
            r = await conexao.fetch(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                   select l.id_escritorio, l.id, x.tipo, 'info', 'lawchat', x.descricao, x.detalhe::jsonb
                     from unnest($1::uuid[], $2::text[], $3::text[], $4::text[]) as x(lead, tipo, descricao, detalhe)
                     join agentesia_leads l on l.id = x.lead
                    where not exists (select 1 from agentesia_eventos e where e.id_lead = l.id and e.tipo = x.tipo
                                        and e.detalhe->>'chave' = x.detalhe::jsonb->>'chave')
                   returning 1""", *(list(c) for c in zip(*lote)))
        novos += len(r)
    return novos


def _url() -> str:
    if os.environ.get("AGENTESIA_BANCO_URL"):
        return os.environ["AGENTESIA_BANCO_URL"]
    for linha in (RAIZ / ".env.producao").read_text(encoding="utf-8").splitlines():
        if linha.startswith("AGENTESIA_BANCO_URL="):
            return linha.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("Falta AGENTESIA_BANCO_URL.")


async def principal() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("arquivo")
    p.add_argument("--gravar", action="store_true")
    a = p.parse_args()
    dados = json.loads(Path(a.arquivo).read_text(encoding="utf-8"))
    if problemas := conferir(dados):
        raise SystemExit("Arquivo com problema:\n  " + "\n  ".join(problemas[:20]))
    eventos = linhas(dados)
    print(f"{len(dados.get('erros') or [])} erros e {len(dados.get('lidas') or [])} conversas lidas ({dados['de']} a {dados['ate']})")
    if not a.gravar:
        print("Nada gravado. Rode com --gravar.")
        return
    import asyncpg
    c = await asyncpg.connect(_url(), statement_cache_size=0)
    try:
        print(f"{await gravar(c, eventos)} eventos novos gravados.")
    finally:
        await c.close()


if __name__ == "__main__":
    asyncio.run(principal())
