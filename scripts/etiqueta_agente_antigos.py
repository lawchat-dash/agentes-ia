"""Etiqueta do agente nos leads que a IA já atendeu antes do commit 6e9e567 (pedido do dono, 06/12).

Mesma regra do pipeline (_etiqueta_do_agente): lead com sessão na Helena, que já teve resposta da IA, não arquivado na
troca de produto, agente existente, CRM efetivo ligado no agente e escritório sem etiqueta_por_agente = false. Põe a
etiqueta do agente e tira a dos outros agentes ativos do escritório. Chave igual à do pipeline: rodar de novo (ou o
lead voltar a falar) não duplica. As ações saem espaçadas (ESPACO_S) para não segurar a fila das conversas ao vivo.

Uso: python scripts/etiqueta_agente_antigos.py            (só conta, não grava nada)
     python scripts/etiqueta_agente_antigos.py --gravar   (enfileira em agentesia_acoes)"""
import asyncio, json, os, sys
from collections import Counter

import asyncpg

sys.stdout.reconfigure(encoding="utf-8")
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from app import automacoes  # noqa: E402

URL = next(l.split("=", 1)[1].strip() for l in open(os.path.join(REPO, ".env.producao"), encoding="utf-8")
           if l.startswith("AGENTESIA_BANCO_URL="))
ESPACO_S = 1.5


def _json(v):
    return v if isinstance(v, dict) else json.loads(v or "{}")


async def main(gravar: bool) -> None:
    c = await asyncpg.connect(URL, statement_cache_size=0)
    try:
        escritorios = {str(r["id"]): r for r in await c.fetch("select id, nome, config from agentesia_escritorios")}
        crm = {str(r["id_escritorio"]): _json(r["config"]) for r in await c.fetch(
            "select id_escritorio, config from agentesia_integracoes where tipo = 'crm' and situacao = 'ok'")}
        agentes = {str(r["id"]): r for r in await c.fetch(
            "select id, id_escritorio, nome, config, situacao from agentesia_agentes")}
        leads = await c.fetch(
            """select id, id_escritorio, id_agente from agentesia_leads
               where id_sessao_helena is not null and ultima_resposta_ia_em is not null and id_agente is not null
                 and coalesce(motivo_estado, '') <> 'produto_trocado'
               order by ultima_resposta_ia_em desc""")
        ja = {r["chave_unica"] for r in await c.fetch(
            "select chave_unica from agentesia_acoes where chave_unica like '%:etiqueta_agente:%'")}

        etiqueta_de, outras_de, pulo = {}, {}, Counter()
        acoes, por_escritorio, por_etiqueta = [], Counter(), Counter()
        for lead in leads:
            id_esc, id_ag = str(lead["id_escritorio"]), str(lead["id_agente"])
            agente, esc = agentes.get(id_ag), escritorios.get(id_esc)
            if not agente or not esc:
                pulo["agente ou escritório apagado"] += 1; continue
            if _json(esc["config"]).get("etiqueta_por_agente") is False:
                pulo["escritório desligou"] += 1; continue
            cfg = _json(agente["config"])
            if not (automacoes.config_efetiva(cfg, crm.get(id_esc)).get("funcoes") or {}).get("crm"):
                pulo["sem CRM"] += 1; continue
            chave = f"{lead['id']}:etiqueta_agente:{id_ag}"
            if chave in ja:
                pulo["já tem"] += 1; continue
            if id_ag not in etiqueta_de:
                etiqueta_de[id_ag] = automacoes.etiqueta_do_agente(agente["nome"], cfg)
            if id_esc not in outras_de:
                outras_de[id_esc] = {a: automacoes.etiqueta_do_agente(r["nome"], _json(r["config"]))
                                     for a, r in agentes.items() if str(r["id_escritorio"]) == id_esc and r["situacao"] == "ativo"}
            etiqueta = etiqueta_de[id_ag]
            outras = sorted({e for a, e in outras_de[id_esc].items() if a != id_ag and e != etiqueta})
            acoes.append((id_esc, str(lead["id"]), "etiquetar", chave,
                          json.dumps({"adicionar": [etiqueta], "remover": outras}, ensure_ascii=False),
                          len(acoes) * ESPACO_S))
            por_escritorio[esc["nome"]] += 1
            por_etiqueta[(esc["nome"], etiqueta)] += 1

        print(f"Leads atendidos pela IA com sessão na Helena: {len(leads)}")
        print(f"Recebem a etiqueta: {len(acoes)}  (fila leva ~{len(acoes) * ESPACO_S / 60:.0f} min)")
        for motivo, n in pulo.most_common():
            print(f"  ficam de fora ({motivo}): {n}")
        print("\nPor escritório e etiqueta:")
        for (nome, etiqueta), n in sorted(por_etiqueta.items()):
            print(f"  {nome}: {etiqueta} — {n}")
        if not gravar:
            print("\nSimulação: nada gravado. Rode com --gravar para enfileirar.")
            return
        await c.executemany(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, proxima_em)
               values ($1::uuid, $2::uuid, $3, $4, $5::jsonb, now() + make_interval(secs => $6))
               on conflict (chave_unica) do nothing""", acoes)
        print(f"\nEnfileiradas: {len(acoes)}")
    finally:
        await c.close()


if __name__ == "__main__":
    asyncio.run(main("--gravar" in sys.argv))
