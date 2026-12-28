"""Grava os prompts de follow-up de app/followup/prompts_por_produto.py na biblioteca e nos agentes do catálogo, e põe o
toque de 22 h em todo agente de número oficial (dono, 20/12).

    python scripts/aplicar_prompts_followup.py                          # só mostra o que mudaria
    python scripts/aplicar_prompts_followup.py --aplicar --backup X.json # grava, depois de salvar o antes em X.json
    python scripts/aplicar_prompts_followup.py --desfazer X.json         # volta ao que estava

Banco: AGENTESIA_BANCO_URL. Uma conexão, sem SET de sessão. Só mexe em followup.prompt, followup.por_etapa e, no oficial,
followup.passos: horário, limites, etapas e mensagens aprovadas do escritório ficam como estão. Cada agente mudado fica em
agentesia_alteracoes com o antes e o depois.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.cerebro import bpc_tod, catalogo  # noqa: E402
from app.followup import padrao, prompts_por_produto as pp, regras  # noqa: E402


def _obj(valor: Any) -> dict[str, Any]:
    return json.loads(valor) if isinstance(valor, str) else dict(valor or {})


def padrao_novo(atual: dict[str, Any], slug: str) -> dict[str, Any] | None:
    """padrao_followup do produto com os prompts novos. None se a família não tem."""
    config = {"catalogo": {"slug": slug}}
    etapas = pp.PROMPTS.get(bpc_tod.chave_do_followup(catalogo.familia_do_produto(config), config))
    if not etapas:
        return None
    agentes = {k: dict(v or {}) for k, v in _obj(atual.get("agentes")).items()}
    for estagio, texto in etapas.items():
        agentes.setdefault(estagio, {"habilitado_padrao": True})["prompt"] = texto
    return {**atual, "agentes": agentes}


def passos_do_oficial(passos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """O toque entre 18 h e 24 h vira o de 22 h; sem nenhum, ganha um. Os outros (e as instruções deles) ficam iguais."""
    novos: list[dict[str, Any]] = []
    for p in passos:
        horas = padrao.TOQUE_OFICIAL_H if 18 <= float(p.get("apos_horas") or 0) <= regras.JANELA_OFICIAL_H else p.get("apos_horas")
        if horas not in [n["apos_horas"] for n in novos]:
            novos.append({**p, "apos_horas": horas})
    if padrao.TOQUE_OFICIAL_H not in [n["apos_horas"] for n in novos]:
        novos.append({"apos_horas": padrao.TOQUE_OFICIAL_H, "modo": "ia", "instrucao": "", "texto": ""})
    return sorted(novos, key=lambda n: n["apos_horas"])


def followup_novo(config: dict[str, Any], oficial: bool) -> dict[str, Any] | None:
    """config.followup com os prompts da família; None se não há o que mudar (sem follow-up ou fora do catálogo)."""
    atual = config.get("followup")
    textos = pp.por_etapa(bpc_tod.chave_do_followup(catalogo.familia_do_produto(config), config))
    if not isinstance(atual, dict) or not textos:
        return None
    novo = {**atual, "prompt": regras.PROMPT_PADRAO, "por_etapa": textos}
    if oficial:
        novo["passos"] = passos_do_oficial(list(atual.get("passos") or []))
    return novo if novo != atual else None


async def principal(aplicar: bool, backup: str | None, desfazer: str | None) -> None:
    import asyncpg

    conexao = await asyncpg.connect(os.environ["AGENTESIA_BANCO_URL"], statement_cache_size=0)
    try:
        if desfazer:
            antes = json.loads(Path(desfazer).read_text(encoding="utf-8"))
            async with conexao.transaction():
                for p in antes["biblioteca"]:
                    await conexao.execute("update agentesia_biblioteca_produtos set padrao_followup = $2::jsonb where id = $1::uuid",
                                          p["id"], json.dumps(p["padrao_followup"], ensure_ascii=False))
                for a in antes["agentes"]:
                    await conexao.execute("update agentesia_agentes set config = jsonb_set(config, '{followup}', $2::jsonb) where id = $1::uuid",
                                          a["id"], json.dumps(a["followup"], ensure_ascii=False))
            print(f"Desfeito: {len(antes['biblioteca'])} produtos e {len(antes['agentes'])} agentes.")
            return
        produtos = await conexao.fetch("select id::text as id, slug, padrao_followup from agentesia_biblioteca_produtos order by slug")
        agentes = await conexao.fetch(
            """select a.id::text as id, a.id_escritorio::text as id_escritorio, a.nome, a.situacao, a.config, e.nome as escritorio, c.tipo
               from agentesia_agentes a join agentesia_escritorios e on e.id = a.id_escritorio
               left join agentesia_canais c on c.id = a.id_canal where a.situacao <> 'arquivado' order by e.nome, a.nome""")
        mudam_p = [(p, atual, novo) for p in produtos if (atual := _obj(p["padrao_followup"])) is not None
                   and (novo := padrao_novo(atual, p["slug"])) and novo != atual]
        mudam_a = [(a, _obj(a["config"])["followup"], novo) for a in agentes
                   if (novo := followup_novo(_obj(a["config"]), a["tipo"] == "oficial"))]
        for p, _, _ in mudam_p:
            print(f"biblioteca  {p['slug']}")
        for a, atual, novo in mudam_a:
            tempos = [x["apos_horas"] for x in novo["passos"]]
            print(f"agente      {a['escritorio'][:34]:34} {a['nome'][:14]:14} {a['situacao']:8} {a['tipo'] or '-':12} {tempos}")
        print(f"{len(mudam_p)} produtos e {len(mudam_a)} agentes {'mudam' if not aplicar else 'mudando'}.")
        if not aplicar:
            return
        if not backup:
            raise SystemExit("Para gravar, diga onde guardar o antes: --backup arquivo.json")
        Path(backup).write_text(json.dumps({
            "biblioteca": [{"id": p["id"], "slug": p["slug"], "padrao_followup": atual} for p, atual, _ in mudam_p],
            "agentes": [{"id": a["id"], "escritorio": a["escritorio"], "nome": a["nome"], "followup": atual} for a, atual, _ in mudam_a]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        async with conexao.transaction():
            for p, _, novo in mudam_p:
                await conexao.execute("update agentesia_biblioteca_produtos set padrao_followup = $2::jsonb where id = $1::uuid",
                                      p["id"], json.dumps(novo, ensure_ascii=False))
            for a, atual, novo in mudam_a:
                if novo["passos"] != atual.get("passos"):
                    # O toque agendado guarda o número do passo: acha o novo número pelo tempo que ele tinha.
                    antes, depois = [[p["apos_horas"] for p in c.get("passos") or []] for c in (atual, novo)]
                    mapa = {i: min(range(len(depois)), key=lambda j, h=h: abs(depois[j] - h)) for i, h in enumerate(antes)}
                    mapa[len(antes)] = len(depois)                  # a desistência
                    if any(i != j for i, j in mapa.items()):
                        await conexao.execute(
                            """update agentesia_followups f set passo = m.novo from unnest($2::int[], $3::int[]) as m(velho, novo)
                               where f.id_agente = $1::uuid and f.situacao = 'pendente' and f.passo = m.velho""",
                            a["id"], list(mapa), list(mapa.values()))
                # Só as chaves que mudam: não pisa no que o escritório salvar ao mesmo tempo.
                await conexao.execute(
                    """update agentesia_agentes set config = jsonb_set(config, '{followup}', (config->'followup') || $2::jsonb)
                       where id = $1::uuid""", a["id"],
                    json.dumps({c: novo[c] for c in ("prompt", "por_etapa", "passos") if novo.get(c) != atual.get(c)}, ensure_ascii=False))
                await padrao.registrar(conexao, id_usuario=None, id_escritorio=a["id_escritorio"], id_agente=a["id"],
                                       resumo_txt=f"Follow-up de {a['nome']}: prompts por etapa refeitos e abordagem por ponto de contato "
                                                  "(pedido do dono, 20/12)", antes=atual, depois=novo)
        print(f"Gravado. O antes está em {backup}.")
    finally:
        await conexao.close()


if __name__ == "__main__":
    for saida in (sys.stdout, sys.stderr):
        saida.reconfigure(encoding="utf-8")
    leitor = argparse.ArgumentParser()
    leitor.add_argument("--aplicar", action="store_true")
    leitor.add_argument("--backup")
    leitor.add_argument("--desfazer")
    opcoes = leitor.parse_args()
    asyncio.run(principal(opcoes.aplicar, opcoes.backup, opcoes.desfazer))
