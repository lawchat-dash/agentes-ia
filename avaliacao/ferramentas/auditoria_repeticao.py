"""Auditoria de pergunta repetida — régua fixa do MARCO de 11/12 (ver avaliacao/MARCO_11_12.md).

Três passos, só leitura no banco de produção (transação readonly; nada é enviado a lead nenhum):
  casos    tira do banco todos os casos reais de pergunta repetida (detector do Placar) de leads em produção
  replay   reexecuta o turno de cada caso com a IA real e o código atual (custa ~US$ 0,21 para 65 casos; --teto)
  juiz     o GPT-6 Luna julga cada resposta reexecutada: perguntou o que o lead já respondeu? (~US$ 0,01)

Os arquivos ficam em avaliacao/resultados/marco/ (fora do git: têm conversas reais).
  .venv/Scripts/python avaliacao/ferramentas/auditoria_repeticao.py casos
  .venv/Scripts/python avaliacao/ferramentas/auditoria_repeticao.py replay --rotulo 2026-12-18 --teto 0.30
  .venv/Scripts/python avaliacao/ferramentas/auditoria_repeticao.py juiz --rotulo 2026-12-18
"""
import argparse, asyncio, collections, datetime as dt, json, os, sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
PASTA = RAIZ / "avaliacao" / "resultados" / "marco"
CASOS = PASTA / "casos_repeticao.json"


def _ambiente() -> None:
    arquivo = Path(os.environ.get("AGENTESIA_ENV_PRODUCAO") or RAIZ / ".env.producao")
    if not arquivo.exists():
        return
    for linha in open(arquivo, encoding="utf-8"):
        if "=" in linha and not linha.startswith("#"):
            k, v = linha.strip().split("=", 1)
            if k in ("OPENAI_API_KEY", "AGENTESIA_BANCO_URL", "AGENTESIA_MODELO") and k not in os.environ:
                os.environ[k] = v.strip().strip('"')


async def casos() -> None:
    import asyncpg
    from app.gestao.rotas_placar import ocorrencias_de_defeitos
    c = await asyncpg.connect(os.environ["AGENTESIA_BANCO_URL"], statement_cache_size=0)
    async with c.transaction(readonly=True):
        rows = await c.fetch("""select m.id_lead::text lead, l.id_agente::text agente, m.autor, m.tipo,
            coalesce(nullif(m.texto,''), m.texto_extraido, '') texto, coalesce(m.enviada_em,m.registrada_em) enviada_em,
            m.id_turno::text turno
            from agentesia_mensagens m join agentesia_leads l on l.id=m.id_lead
            join agentesia_agentes ag on ag.id=l.id_agente and ag.modo='producao'
            where m.autor in ('lead','ia','humano') order by m.id_lead, coalesce(m.enviada_em,m.registrada_em)""")
        turnos = {r["id"]: dict(r) for r in await c.fetch("""select id::text id, id_lead::text lead, iniciado_em, etapa_antes,
            resposta->'fatos_novos' fn from agentesia_turnos""")}
    await c.close()
    por = collections.defaultdict(list)
    for r in rows:
        por[r["lead"]].append(dict(r))
    por_lead_turnos = collections.defaultdict(list)
    for t in turnos.values():
        por_lead_turnos[t["lead"]].append(t)
    saida = []
    for lead, l in por.items():
        so = [x for x in l if x["autor"] in ("lead", "ia")]
        if not any(x["autor"] == "ia" for x in so):
            continue
        for cod, em, trecho in ocorrencias_de_defeitos(so):
            if cod != "pergunta_repetida":
                continue
            msg = next(x for x in l if x["enviada_em"] == em and x["autor"] == "ia")
            t = turnos.get(msg["turno"] or "")
            if not t:
                continue
            do_turno = [x for x in l if x["turno"] == msg["turno"]]
            primeira = min(x["enviada_em"] for x in do_turno)
            fatos = {}
            for tt in sorted((x for x in por_lead_turnos[lead] if x["iniciado_em"] < t["iniciado_em"]), key=lambda x: x["iniciado_em"]):
                for f in json.loads(tt["fn"] or "[]") or []:
                    if isinstance(f, dict) and f.get("chave"):
                        fatos[f["chave"]] = f.get("valor")
            saida.append({"lead": lead[:8], "agente": l[0]["agente"], "etapa": t["etapa_antes"],
                          "historico": [{"autor": "você" if x["autor"] == "ia" else ("atendente" if x["autor"] == "humano" else "lead"),
                                         "texto": x["texto"]} for x in l if x["enviada_em"] < primeira and x["texto"]][-60:],
                          "novas": [x["texto"] for x in do_turno if x["autor"] == "lead" and x["texto"]] or ["(mensagem vazia)"],
                          "fatos": fatos, "repetida": trecho, "quando": em.isoformat()})
    PASTA.mkdir(parents=True, exist_ok=True)
    json.dump(saida, open(CASOS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(saida)} casos reais de pergunta repetida em {len(por)} leads -> {CASOS}")


async def replay(rotulo: str, teto: float, verificador: str | None) -> None:
    import asyncpg
    from app.cerebro import produto as produtos, turno
    from app.modelo import ModeloPorNome
    lista = json.load(open(CASOS, encoding="utf-8"))
    c = await asyncpg.connect(os.environ["AGENTESIA_BANCO_URL"], statement_cache_size=0)
    agentes = {}
    async with c.transaction(readonly=True):
        for i in {x["agente"] for x in lista}:
            r = await c.fetchrow("""select a.nome, a.produto, a.config::text config, e.nome esc from agentesia_agentes a
                join agentesia_escritorios e on e.id=a.id_escritorio where a.id=$1::uuid""", i)
            et = await c.fetch("select codigo, instrucao, modelo from agentesia_agente_etapas where id_agente=$1::uuid", i)
            agentes[i] = {"nome": r["nome"], "produto": r["produto"], "config": json.loads(r["config"]), "esc": r["esc"],
                          "etapas": {e["codigo"]: dict(e) for e in et}}
    await c.close()
    modelo, total, sem = ModeloPorNome(), 0.0, asyncio.Semaphore(6)

    async def um(i, caso):
        nonlocal total
        async with sem:
            if total > teto:
                return None
            ag = agentes[caso["agente"]]
            m = ag["config"].get("modelos", {})
            padrao = os.environ.get("AGENTESIA_MODELO") or "gpt-4.1-mini"
            et = ag["etapas"].get(caso["etapa"])
            e = turno.Entrada(escritorio=ag["esc"], agente=ag["nome"], etapa=caso["etapa"], novas=caso["novas"],
                              fatos=dict(caso["fatos"]), historico=caso["historico"],
                              instrucoes={k: v["instrucao"] for k, v in ag["etapas"].items()},
                              honorarios=ag["config"].get("honorarios"), produto=produtos.carregar(ag["produto"], ag["config"]),
                              modelo_extrator=m.get("extrator") or padrao,
                              modelo_etapa=(et["modelo"] if et and et["modelo"] else None) or m.get("etapa") or padrao,
                              esforco_etapa=m.get("esforco", "medium"), modelo_auditor=None, modelo_verificador=verificador,
                              temperatura=ag["config"].get("temperatura"))
            try:
                s = await turno.processar(modelo, e)
            except Exception as erro:
                return {"i": i, "lead": caso["lead"], "erro": repr(erro)[:200]}
            total += sum(float(getattr(ch, "custo_usd", 0) or 0) for ch in s.chamadas)
            textos = [x.get("texto") or "" for x in s.mensagens if x.get("tipo") == "texto"]
            return {"i": i, "lead": caso["lead"], "etapa": caso["etapa"], "etapa_depois": s.etapa_depois, "agora": textos,
                    "parou": s.etapa_depois == caso["etapa"] and caso["etapa"] not in turno.ETAPAS_SEM_PERGUNTA_NO_FIM
                             and not turno._resposta_pede_algo([{"tipo": "texto", "texto": t} for t in textos])}
    res = [r for r in await asyncio.gather(*(um(i, x) for i, x in enumerate(lista))) if r]
    json.dump(res, open(PASTA / f"replay_{rotulo}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = [r for r in res if "erro" not in r]
    print(f"replay {rotulo}: {len(ok)} casos, {sum(r['parou'] for r in ok)} sem pergunta nem pedido no fim, "
          f"erros {len(res) - len(ok)}, custo US$ {total:.3f}")


async def juiz(rotulo: str, nome_modelo: str) -> None:
    from app.cerebro import verificador
    from app.modelo import ModeloPorNome
    lista = json.load(open(CASOS, encoding="utf-8"))
    pares = [(lista[r["i"]], r) for r in json.load(open(PASTA / f"replay_{rotulo}.json", encoding="utf-8")) if "erro" not in r]
    m, sem, custo = ModeloPorNome(), asyncio.Semaphore(8), 0.0

    async def um(caso, r):
        nonlocal custo
        async with sem:
            v = await verificador.verificar(m, historico=caso["historico"], novas=caso["novas"], resposta=r["agora"],
                                            nome_modelo=nome_modelo)
            custo += sum(float(getattr(ch, "custo_usd", 0) or 0) for ch in v.chamadas)
            return caso["lead"], v
    out = await asyncio.gather(*(um(c, r) for c, r in pares))
    rep = [(l, v) for l, v in out if v.repete]
    print(f"juiz {rotulo}: {len(rep)}/{len(out)} perguntaram o que o lead já respondeu ({100 * len(rep) / max(1, len(out)):.0f}%), "
          f"custo US$ {custo:.4f}")
    for l, v in rep:
        print(f"  {l} | IA: {v.pergunta[:90]} | lead já disse: {v.prova[:80]}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("passo", choices=["casos", "replay", "juiz"])
    p.add_argument("--rotulo", default=dt.date.today().isoformat())
    p.add_argument("--teto", type=float, default=0.30)
    p.add_argument("--verificador", default="gpt-6-luna", help="'' desliga (para medir sem ele)")
    p.add_argument("--modelo-juiz", default="gpt-6-luna")
    a = p.parse_args()
    _ambiente()
    if a.passo == "casos":
        asyncio.run(casos())
    elif a.passo == "replay":
        asyncio.run(replay(a.rotulo, a.teto, a.verificador or None))
    else:
        asyncio.run(juiz(a.rotulo, a.modelo_juiz))


if __name__ == "__main__":
    main()
