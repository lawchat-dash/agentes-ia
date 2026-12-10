"""Vigia dos problemas que já foram eliminados (pedido do dono, 09/12: "se aparecer, você tem que reportar").

Só leitura (SELECT) no banco de produção. Olha as últimas N horas (padrão 3) e imprime um relatório curto:
- leads com a IA ligada e mensagem do lead sem resposta há mais de 10 min;
- turnos com erro (fora deploy e erro passageiro do banco, que a IA refaz sozinha);
- eventos críticos/erro novos;
- defeitos do placar nas mensagens novas da IA (pergunta repetida, fala de robô, rajada, envio que falhou);
- pergunta de aposentadoria feita pela IA sem o lead ter falado do assunto (Auxílio).

Uso: .venv/Scripts/python.exe avaliacao/ferramentas/vigia_erros.py [horas]
"""
from __future__ import annotations

import asyncio
import collections
import os
import re
import sys
from datetime import datetime, timedelta, timezone

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, RAIZ)
sys.stdout.reconfigure(encoding="utf-8")

import asyncpg  # noqa: E402

from app.gestao.rotas_placar import DEFEITOS, ocorrencias_de_defeitos  # noqa: E402


def _url() -> str:
    with open(os.path.join(RAIZ, ".env.producao"), encoding="utf-8") as f:
        for linha in f:
            if linha.startswith("AGENTESIA_BANCO_URL="):
                return linha.split("=", 1)[1].strip()
    raise SystemExit("sem AGENTESIA_BANCO_URL em .env.producao")


async def main(horas: float) -> None:
    c = await asyncpg.connect(_url(), statement_cache_size=0)
    desde = datetime.now(timezone.utc) - timedelta(hours=horas)
    linhas: list[str] = []

    sem_resposta = await c.fetch(
        """with u as (
             select l.id, e.nome esc,
               (select max(enviada_em) from agentesia_mensagens where id_lead=l.id and autor='lead') ul,
               (select max(enviada_em) from agentesia_mensagens where id_lead=l.id and (autor='humano' or
                  (autor in ('ia','automacao') and coalesce(situacao_envio,'enviada')<>'falhou'))) ur,
               (select count(*) from agentesia_mensagens where id_lead=l.id and autor='lead' and id_turno is null) pend
             from agentesia_leads l join agentesia_escritorios e on e.id=l.id_escritorio
             join agentesia_agentes a on a.id=l.id_agente
             where a.situacao='ativo' and a.modo='producao' and l.estado='ativo')
           select * from u where ul > $1 and pend > 0 and ul < now() - interval '10 minutes'
             and (ur is null or ul > ur)""", desde)
    if sem_resposta:
        linhas.append(f"🔴 {len(sem_resposta)} lead(s) sem resposta da IA há mais de 10 min:")
        linhas += [f"   - {str(r['id'])[:8]} ({r['esc']}), última do lead {r['ul'].astimezone():%d/%m %H:%M}"
                   for r in sem_resposta]

    esperando = await c.fetch(
        """with u as (
             select l.id, e.nome esc, l.motivo_estado,
               (select max(enviada_em) from agentesia_mensagens where id_lead=l.id and autor='lead') ul,
               (select max(enviada_em) from agentesia_mensagens where id_lead=l.id and autor in ('humano','ia','automacao')
                  and coalesce(texto,'') not ilike '%prazer conversar com voc%') ur
             from agentesia_leads l join agentesia_escritorios e on e.id=l.id_escritorio
             join agentesia_agentes a on a.id=l.id_agente
             where a.situacao='ativo' and a.modo='producao' and l.estado='pausado')
           select * from u where ul > $1 and ul < now() - interval '60 minutes' and (ur is null or ul > ur)""", desde)
    if esperando:
        linhas.append(f"🟠 {len(esperando)} lead(s) com a equipe e sem resposta há mais de 1 h:")
        linhas += [f"   - {str(r['id'])[:8]} ({r['esc']}, {r['motivo_estado']}), última do lead {r['ul'].astimezone():%d/%m %H:%M}"
                   for r in esperando]

    erros = await c.fetch(
        """select t.motivo, e.nome esc, count(*) n from agentesia_turnos t join agentesia_escritorios e on e.id=t.id_escritorio
           where t.situacao='erro' and t.modo='producao' and t.iniciado_em > $1
             and coalesce(t.motivo,'') <> 'turno_interrompido' and coalesce(t.motivo,'') not like 'banco_passageiro:%'
           group by 1,2 order by 3 desc""", desde)
    if erros:
        linhas.append("🔴 Turnos com erro:")
        linhas += [f"   - {r['motivo']} ({r['esc']}): {r['n']}x" for r in erros]

    eventos = await c.fetch(
        """select tipo, gravidade, count(*) n, max(left(descricao,140)) d from agentesia_eventos
           where criado_em > $1 and gravidade in ('critico','erro') and resolvido_em is null
             and tipo not in ('turno_interrompido') group by 1,2 order by 3 desc limit 12""", desde)
    if eventos:
        linhas.append("🟠 Eventos críticos/erro novos:")
        linhas += [f"   - [{r['gravidade']}] {r['tipo']} ({r['n']}x): {r['d']}" for r in eventos]

    leads = await c.fetch(
        """select distinct m.id_lead, e.nome esc, a.config->'catalogo'->>'slug' slug from agentesia_mensagens m
           join agentesia_leads l on l.id=m.id_lead join agentesia_agentes a on a.id=l.id_agente
           join agentesia_escritorios e on e.id=l.id_escritorio
           where m.autor='ia' and m.registrada_em > $1 and a.modo='producao'""", desde)
    por_tipo: dict[str, list[str]] = collections.defaultdict(list)
    aposentadoria = []
    for l in leads:
        ms = await c.fetch("""select autor, texto, situacao_envio, coalesce(enviada_em, registrada_em) enviada_em
                              from agentesia_mensagens where id_lead=$1 order by registrada_em""", l["id_lead"])
        for codigo, em, trecho in ocorrencias_de_defeitos([dict(x) for x in ms]):
            if em and em > desde:
                por_tipo[codigo].append(f"{str(l['id_lead'])[:8]} ({l['esc']}): {trecho[:110]}")
        if (l["slug"] or "").startswith("auxilio"):
            falou = False
            for x in ms:
                t = (x["texto"] or "").lower()
                if x["autor"] == "lead" and "aposent" in t:
                    falou = True
                if x["autor"] == "ia" and x["enviada_em"] and x["enviada_em"] > desde and not falou \
                        and re.search(r"aposentad\w*[^?]{0,40}\?|aposentadoria hoje\?", t):
                    aposentadoria.append(f"{str(l['id_lead'])[:8]} ({l['esc']}): {(x['texto'] or '')[:110]}")
    for codigo, itens in por_tipo.items():
        linhas.append(f"🟡 {DEFEITOS[codigo][0]}: {len(itens)}")
        linhas += [f"   - {i}" for i in itens[:6]]
    if aposentadoria:
        linhas.append(f"🔴 IA perguntou de aposentadoria sem o lead falar disso (Auxílio): {len(aposentadoria)}")
        linhas += [f"   - {i}" for i in aposentadoria[:6]]

    await c.close()
    cab = f"Vigia LawChat — últimas {horas:g} h ({len(leads)} conversas com a IA)"
    print(cab + ("\n✅ Nada novo: nenhum dos problemas eliminados voltou." if not linhas else "\n" + "\n".join(linhas)))


if __name__ == "__main__":
    asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 3))
