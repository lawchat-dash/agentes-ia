"""Exporta, anonimizadas, as conversas com mensagem do lead desde uma data (só leitura no banco de produção).

Uso:  .venv/Scripts/python.exe avaliacao/ferramentas/varredura_conversas.py 2026-12-09T08:00-03:00 PASTA_DE_SAIDA
Lê AGENTESIA_BANCO_URL do .env.producao (fora do git). Só SELECT. Cada lead vira lead_NNN.txt (mensagens com autor,
fatos vigentes, eventos e turnos com troca de etapa ou falha) e _indice.txt; os eventos abertos do período vão em
_eventos.txt. CPF, telefone, e-mail e o nome do contato saem trocados por [NUM], [EMAIL] e [NOME].
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from datetime import datetime

import asyncpg


def _url() -> str:
    return next(linha.split("=", 1)[1].strip() for linha in open(".env.producao", encoding="utf-8")
                if linha.startswith("AGENTESIA_BANCO_URL="))


def _anon(texto: str | None, nomes: list[str]) -> str:
    if not texto:
        return texto or ""
    texto = re.sub(r"\d[\d.\-/ ]{7,}\d", "[NUM]", texto)
    texto = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[EMAIL]", texto)
    for nome in nomes:
        if nome and len(nome) > 2:
            texto = re.sub(re.escape(nome), "[NOME]", texto, flags=re.I)
    return texto


async def main(desde: datetime, saida: str) -> None:
    os.makedirs(saida, exist_ok=True)
    con = await asyncpg.connect(_url(), statement_cache_size=0)
    leads = await con.fetch(
        """select l.id, l.estado, l.motivo_estado, a.nome || ' - ' || coalesce(a.config->'catalogo'->>'slug', a.produto, '')
                  agente, a.modo, e.nome esc, et.codigo etapa, ct.nome contato
             from agentesia_leads l join agentesia_agentes a on a.id = l.id_agente
             join agentesia_escritorios e on e.id = l.id_escritorio
             left join agentesia_agente_etapas et on et.id = l.id_etapa
             left join agentesia_contatos ct on ct.id = l.id_contato
            where exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead'
                            and m.registrada_em > $1)""", desde)
    indice = []
    for i, lead in enumerate(leads):
        nomes = [p for p in (lead["contato"] or "").split() if len(p) > 2]
        msgs = await con.fetch("select autor, tipo, texto, texto_extraido, situacao_envio, erro, registrada_em "
                               "from agentesia_mensagens where id_lead = $1 order by registrada_em", lead["id"])
        fatos = await con.fetch("select chave, valor::text v, fonte from agentesia_lead_fatos where id_lead = $1 "
                                "and substituido_em is null order by criado_em", lead["id"])
        eventos = await con.fetch("select tipo, gravidade, descricao from agentesia_eventos where id_lead = $1 "
                                  "order by criado_em", lead["id"])
        turnos = await con.fetch("select etapa_antes, etapa_depois, situacao, motivo from agentesia_turnos where id_lead = $1 "
                                 "and (etapa_antes is distinct from etapa_depois or situacao not in ('respondido', 'silencio')) "
                                 "order by iniciado_em", lead["id"])
        ia = sum(1 for m in msgs if m["autor"] == "ia")
        nome = f"lead_{i + 1:03d}.txt"
        with open(os.path.join(saida, nome), "w", encoding="utf-8") as arq:
            arq.write(f"LEAD {i + 1} | id {lead['id']} | agente {lead['agente']} ({lead['esc']}, modo {lead['modo']}) | "
                      f"etapa {lead['etapa']} | estado {lead['estado']} {lead['motivo_estado'] or ''}\n\n")
            for m in msgs:
                texto = m["texto"] or ""
                if m["texto_extraido"]:
                    texto += f"  [conteúdo da mídia: {m['texto_extraido']}]"
                envio = (f" (envio:{m['situacao_envio']} {m['erro'] or ''})"
                         if m["situacao_envio"] not in (None, "enviada", "recebida") else "")
                arq.write(f"[{m['registrada_em'].astimezone().strftime('%d/%m %H:%M')}] {m['autor']} ({m['tipo']}){envio}: "
                          f"{_anon(texto, nomes)}\n")
            arq.write("\nFATOS: " + "; ".join(f"{f['chave']}={_anon(f['v'], nomes)}({f['fonte']})" for f in fatos) + "\n")
            arq.write("EVENTOS: " + "; ".join(f"{e['tipo']}/{e['gravidade']}: {_anon(e['descricao'], nomes)}"
                                              for e in eventos) + "\n")
            arq.write("TURNOS (trocas/falhas): " + "; ".join(f"{t['etapa_antes']}->{t['etapa_depois']} {t['situacao']} "
                                                            f"{t['motivo'] or ''}" for t in turnos) + "\n")
        indice.append(f"{nome} {lead['agente']} | {lead['esc']} | modo {lead['modo']} | msgs={len(msgs)} ia={ia} "
                      f"estado={lead['estado']}")
    with open(os.path.join(saida, "_indice.txt"), "w", encoding="utf-8") as arq:
        arq.write("\n".join(indice))
    abertos = await con.fetch(
        """select tipo, gravidade, count(*) n, min(left(descricao, 160)) exemplo from agentesia_eventos
            where criado_em > $1 and resolvido_em is null and gravidade in ('erro', 'critico', 'aviso')
            group by 1, 2 order by (gravidade = 'critico') desc, (gravidade = 'erro') desc, 3 desc""", desde)
    with open(os.path.join(saida, "_eventos.txt"), "w", encoding="utf-8") as arq:
        arq.write("\n".join(f"{e['gravidade']:8} {e['n']:4}  {e['tipo']}: {e['exemplo']}" for e in abertos))
    await con.close()
    print(f"{len(leads)} leads exportados em {saida}; {sum(1 for x in indice if ' ia=0 ' not in x)} com resposta da IA")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(datetime.fromisoformat(sys.argv[1]), sys.argv[2]))
