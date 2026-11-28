"""Logo e cor do produto ativado em cada agente (ícone e gradiente do catálogo), para os cartões do painel.

O agente do catálogo guarda config.catalogo.id_produto_biblioteca; o produto da biblioteca tem icone (emoji ou nome de
ícone), capa_gradiente e categoria. Agente sem produto da biblioteca: None (o painel usa o ícone da categoria).
"""

from __future__ import annotations

import json
from typing import Any


def _config(valor: Any) -> dict[str, Any]:
    if isinstance(valor, dict):
        return valor
    try:
        return json.loads(valor or "{}")
    except (TypeError, ValueError):
        return {}


def id_do_produto(config_agente: Any) -> str | None:
    catalogo = _config(config_agente).get("catalogo")
    valor = catalogo.get("id_produto_biblioteca") if isinstance(catalogo, dict) else None
    return str(valor) if valor else None


async def dos_agentes(pool: Any, agentes: list[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:
    """{id do agente: {icone, gradiente, categoria, nome}} numa consulta só."""
    produto_de = {str(a["id"]): id_do_produto(a.get("config")) for a in agentes}
    ids = sorted({p for p in produto_de.values() if p})
    if not ids:
        return {k: None for k in produto_de}
    try:
        linhas = await pool.fetch(
            "select id::text as id, nome, icone, capa_gradiente, categoria from agentesia_biblioteca_produtos where id::text = any($1::text[])",
            ids)
    except Exception:                                      # visual é enfeite: nunca derruba a tela
        return {k: None for k in produto_de}
    por_id = {r["id"]: {"icone": r["icone"], "gradiente": r["capa_gradiente"], "categoria": r["categoria"], "nome": r["nome"]}
              for r in linhas}
    return {k: por_id.get(p) if p else None for k, p in produto_de.items()}
