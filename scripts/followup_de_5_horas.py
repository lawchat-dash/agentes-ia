"""Toque de 5 horas, com urgência, em todos os clientes (dono, 20/12: "os contratos fecham rápido, crie um follow de 5 horas").

    python scripts/followup_de_5_horas.py                           # só mostra o que mudaria
    python scripts/followup_de_5_horas.py --aplicar --backup X.json # grava, depois de salvar o antes em X.json
    python scripts/followup_de_5_horas.py --desfazer X.json         # volta ao que estava

Quem tem um toque entre 4 h e 7 h passa esse toque para 5 h; quem não tem ganha um. O resto da cadência, o horário, as
etapas e os textos do escritório ficam como estão. Quem está no meio da cadência não perde o lugar: o número do passo dos
toques já enviados e dos agendados anda junto (inclusive o cancelado porque a equipe falou: a
vigia volta por esse número). Agente com toque saindo agora é pulado: rode fora do horário de envio, ou de novo. Banco: AGENTESIA_BANCO_URL. Uma conexão, sem SET de sessão.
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

from app.followup import padrao, regras  # noqa: E402

HORAS = 5.0


def _obj(valor: Any) -> dict[str, Any]:
    return json.loads(valor) if isinstance(valor, str) else dict(valor or {})


def passos_com_5h(passos: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[int, int]]:
    """(passos novos, número velho -> número novo). Sem passo nenhum, nada muda."""
    antigos = sorted((dict(p) for p in passos), key=lambda p: float(p["apos_horas"]))
    if not antigos or any(float(p["apos_horas"]) == HORAS for p in antigos):
        return antigos, {i: i for i in range(len(antigos) + 1)}
    marcados = [{**p, "_era": i} for i, p in enumerate(antigos)]
    perto = [p for p in marcados if 4 <= float(p["apos_horas"]) <= 7]
    if perto:
        perto[0]["apos_horas"] = HORAS
    else:
        marcados.append({"apos_horas": HORAS, "modo": "ia", "instrucao": "", "texto": ""})
    marcados.sort(key=lambda p: float(p["apos_horas"]))
    mapa = {p["_era"]: i for i, p in enumerate(marcados) if "_era" in p}
    mapa[len(antigos)] = len(marcados)                                   # a desistência vem depois do último
    return [{k: v for k, v in p.items() if k != "_era"} for p in marcados], mapa


def cadencia_com_5h(cadencia: list[Any]) -> list[dict[str, Any]]:
    """A cadência do produto da biblioteca ([{"order": 1, "delay": "1h"}, ...]) com as 5 h."""
    itens = [{**(i if isinstance(i, dict) else {"delay": i}), "_h": padrao.horas_do_atraso(i)} for i in cadencia]
    itens = [i for i in itens if i["_h"] is not None]
    if not itens or any(i["_h"] == HORAS for i in itens):
        return cadencia
    perto = [i for i in itens if 4 <= i["_h"] <= 7]
    if perto:
        perto[0].update(delay="5h", _h=HORAS)
    else:
        itens.append({"delay": "5h", "_h": HORAS})
    itens.sort(key=lambda i: i["_h"])
    return [{**{k: v for k, v in i.items() if k != "_h"}, "order": n} for n, i in enumerate(itens, 1)]


def followup_novo(atual: dict[str, Any]) -> tuple[dict[str, Any], dict[int, int]] | None:
    passos, mapa = passos_com_5h(list(atual.get("passos") or []))
    if passos == sorted(atual.get("passos") or [], key=lambda p: float(p["apos_horas"])):
        return None
    novo = {**atual, "passos": passos}
    limites = atual.get("limites")
    if isinstance(limites, dict) and len(passos) > len(atual["passos"]):
        # A etiqueta "Nunca Respondeu" espera o mesmo toque de antes, e quem tem máximo de toques não perde o último deles:
        # só anda quem conta toques que vêm depois do de 5 h.
        andou = {c: n + 1 for c in ("lead_parado_apos", "max_toques_sem_resposta")
                 if (n := int(limites.get(c) or 0)) and mapa.get(n - 1, n) != n - 1}
        if andou:
            novo["limites"] = {**limites, **andou}
    regras.validar(novo, anterior=atual)                                # o que a tela recusaria não é gravado
    return novo, mapa


async def mover_passos(conexao: Any, id_agente: str, mapa: dict[int, int]) -> int:
    """O toque enviado ou agendado guarda o número do passo: anda junto com a cadência (uma ida só, sem passar duas vezes)."""
    pares = {a: b for a, b in mapa.items() if a != b}
    if not pares:
        return 0
    feito = await conexao.execute(
        """update agentesia_followups f set passo = m.novo from unnest($2::int[], $3::int[]) as m(velho, novo)
           where f.id_agente = $1::uuid and f.passo = m.velho
             and (f.situacao in ('pendente', 'reservado', 'enviado') or f.motivo in ('limite_sem_resposta', 'equipe_falou'))""",
        id_agente, list(pares), list(pares.values()))
    return int(feito.split()[-1])


async def aplicar(conexao: Any, *, backup: str | None, gravar: bool) -> dict[str, int]:
    produtos = await conexao.fetch("select id::text as id, slug, padrao_followup from agentesia_biblioteca_produtos order by slug")
    agentes = await conexao.fetch(
        """select a.id::text as id, a.id_escritorio::text as id_escritorio, a.nome, a.situacao, a.config, e.nome as escritorio
           from agentesia_agentes a join agentesia_escritorios e on e.id = a.id_escritorio
           where a.situacao <> 'arquivado' order by e.nome, a.nome""")
    mudam_p = []
    for p in produtos:
        atual = _obj(p["padrao_followup"])
        nova = cadencia_com_5h(list(atual.get("cadence") or []))
        if nova != list(atual.get("cadence") or []):
            mudam_p.append((p, atual, {**atual, "cadence": nova}))
    mudam_a = []
    pulados = 0
    for a in agentes:
        atual = _obj(a["config"]).get("followup")
        if not isinstance(atual, dict):
            continue
        try:
            r = followup_novo(atual)
        except regras.ErroConfig as erro:         # um cliente com texto que a tela não aceita mais não para os outros
            print(f"PULADO      {a['escritorio'][:34]:34} {a['nome'][:14]:14} {erro}")
            pulados += 1
            continue
        if r:
            mudam_a.append((a, atual, *r))
    for p, _, novo in mudam_p:
        print(f"biblioteca  {p['slug'][:40]:40} {[i['delay'] for i in novo['cadence']]}")
    for a, atual, novo, _ in mudam_a:
        print(f"agente      {a['escritorio'][:34]:34} {a['nome'][:14]:14} {a['situacao']:8} "
              f"{[x['apos_horas'] for x in atual['passos']]} -> {[x['apos_horas'] for x in novo['passos']]}")
    total = {"produtos": len(mudam_p), "agentes": len(mudam_a), "toques_movidos": 0, "pulados": pulados}
    if not gravar or not (mudam_p or mudam_a):
        return total
    if not backup:
        raise SystemExit("Para gravar, diga onde guardar o antes: --backup arquivo.json")
    if Path(backup).exists():
        raise SystemExit(f"{backup} já existe: é o antes de uma rodada anterior. Escolha outro nome.")
    Path(backup).write_text(json.dumps({
        "biblioteca": [{"id": p["id"], "slug": p["slug"], "cadence": atual["cadence"]} for p, atual, _ in mudam_p],
        "agentes": [{"id": a["id"], "escritorio": a["escritorio"], "nome": a["nome"], "passos": atual["passos"],
                     "limites": atual.get("limites"), "passos_novos": novo["passos"], "mapa": mapa}
                    for a, atual, novo, mapa in mudam_a]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    async with conexao.transaction():
        for p, _, novo in mudam_p:
            await conexao.execute("update agentesia_biblioteca_produtos set padrao_followup = jsonb_set(padrao_followup, '{cadence}', $2::jsonb) "
                                  "where id = $1::uuid", p["id"], json.dumps(novo["cadence"]))
        for a, atual, novo, mapa in mudam_a:
            # Relê com a linha travada: se o escritório salvou agora, ou se há toque saindo neste instante (o disparador já
            # tem o número velho na memória), este agente fica para outra rodada.
            agora_esta = _obj(await conexao.fetchval("select config from agentesia_agentes where id = $1::uuid for update", a["id"]))
            saindo = await conexao.fetchval("select exists(select 1 from agentesia_followups where id_agente = $1::uuid "
                                            "and situacao = 'reservado')", a["id"])
            if agora_esta.get("followup") != atual or saindo:
                print(f"PULADO      {a['escritorio'][:34]:34} {a['nome'][:14]:14} "
                      f"{'há toque saindo agora' if saindo else 'mudou agora na tela'}: rode de novo")
                total["pulados"] += 1
                total["agentes"] -= 1
                continue
            # Só as chaves que mudam.
            await conexao.execute(
                """update agentesia_agentes set config = jsonb_set(config, '{followup}', (config->'followup') || $2::jsonb)
                   where id = $1::uuid""", a["id"],
                json.dumps({c: novo[c] for c in ("passos", "limites") if novo.get(c) != atual.get(c)}, ensure_ascii=False))
            total["toques_movidos"] += await mover_passos(conexao, a["id"], mapa)
            await padrao.registrar(conexao, id_usuario=None, id_escritorio=a["id_escritorio"], id_agente=a["id"],
                                   resumo_txt=f"Follow-up de {a['nome']}: toque de 5 horas com urgência (pedido do dono, 20/12)",
                                   antes=atual, depois=novo)
    return total


async def desfazer(conexao: Any, arquivo: str) -> None:
    pulados = 0
    antes = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    async with conexao.transaction():
        for p in antes["biblioteca"]:
            await conexao.execute("update agentesia_biblioteca_produtos set padrao_followup = jsonb_set(padrao_followup, '{cadence}', $2::jsonb) "
                                  "where id = $1::uuid", p["id"], json.dumps(p["cadence"]))
        for a in antes["agentes"]:
            atual = _obj(await conexao.fetchval("select config from agentesia_agentes where id = $1::uuid for update", a["id"])).get("followup") or {}
            if atual.get("passos") != a["passos_novos"]:      # já desfeito, pulado na gravação, ou mudado pelo escritório depois
                print(f"PULADO      {a['escritorio'][:34]:34} {a['nome'][:14]:14} a cadência de agora não é a que este script gravou")
                pulados += 1
                continue
            volta = {"passos": a["passos"], **({"limites": a["limites"]} if a.get("limites") is not None else {})}
            await conexao.execute(
                """update agentesia_agentes set config = jsonb_set(config, '{followup}', (config->'followup') || $2::jsonb)
                   where id = $1::uuid""", a["id"], json.dumps(volta, ensure_ascii=False))
            # O toque de 5 h que já saiu ou está agendado vira o 1º da cadência antiga.
            inverso = {int(novo): int(velho) for velho, novo in a["mapa"].items()}
            for n in range(max(inverso)):
                inverso.setdefault(n, max((v for k, v in inverso.items() if k < n), default=0))
            await mover_passos(conexao, a["id"], inverso)
    print(f"Desfeito: {len(antes['biblioteca'])} produtos e {len(antes['agentes']) - pulados} agentes; {pulados} pulados.")


async def principal(opcoes: argparse.Namespace) -> None:
    import asyncpg

    conexao = await asyncpg.connect(os.environ["AGENTESIA_BANCO_URL"], statement_cache_size=0)
    try:
        if opcoes.desfazer:
            await desfazer(conexao, opcoes.desfazer)
            return
        total = await aplicar(conexao, backup=opcoes.backup, gravar=opcoes.aplicar)
        print(f"{total['produtos']} produtos e {total['agentes']} agentes {'gravados' if opcoes.aplicar else 'mudariam'}; "
              f"{total['toques_movidos']} toques mudaram de número; {total['pulados']} pulados.")
    finally:
        await conexao.close()


if __name__ == "__main__":
    for saida in (sys.stdout, sys.stderr):
        saida.reconfigure(encoding="utf-8")
    leitor = argparse.ArgumentParser()
    leitor.add_argument("--aplicar", action="store_true")
    leitor.add_argument("--backup")
    leitor.add_argument("--desfazer")
    asyncio.run(principal(leitor.parse_args()))
