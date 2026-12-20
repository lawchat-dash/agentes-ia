"""Tempo real (dono, 19/12): os leads com quem a IA está conversando NESTE momento, por escritório e agente,
e o que ela está fazendo com cada um. Só leitura; nada muda no motor: tudo sai do que ele já grava.

Fases (a primeira que valer):
  pensando    turno aberto e nenhuma parte da resposta saiu ainda (lendo, pensando, conferindo)
  enviando    turno aberto com a resposta pronta saindo em partes (a pausa de quem digita está aqui)
  esperando   o lead escreveu e a IA aguarda o prazo que junta as mensagens (responder_apos)
  equipe      a IA acabou de passar o lead para a equipe
  respondeu   resposta entregue; o lead fica na tela por 3 minutos (FICA_S) e some se não escrever
  erro        o último turno falhou (também some em 3 minutos)

GET /api/admin/tempo-real             leads ao vivo + agentes ligados (a tela repete a cada 2 s)
GET /api/ao-vivo/tempo-real           o mesmo, só da conta da sessão (app/gestao/rotas_ao_vivo.py, plano Ouro para cima)
GET /api/admin/tempo-real/{id_lead}   conversa do lead e as partes que ainda vão sair
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.gestao.cache_curto import CacheCurto
from app.gestao.leads_de_teste import NUMEROS_LAWCHAT
from app.gestao.rotas import ADMIN, Contexto, _repo

api = APIRouter(prefix="/api/admin/tempo-real")
FICA_S = 180                # segundos na tela depois da última ação (dono, 19/12: era 1 minuto, 3 deixa o painel mais cheio)
LIMITE = 300
# O turno dura até 3 min de IA mais o envio em partes; aberto há mais que isto, o processo caiu (o motor fecha depois).
TURNO_VIVO_MIN = 8
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_CACHE = CacheCurto(1.5)            # várias pessoas com a tela aberta = uma leitura só
_CACHE_AGENTES = CacheCurto(60)

# Parte do turno já gravada como fala da IA, ou a rede do envio em partes agendada ("<turno>:retomar", criada logo antes
# da 1ª parte): a resposta está pronta e saindo.
_SQL = f"""
with turno as materialized (
  select distinct on (t.id_lead) t.id, t.id_lead, t.situacao, t.iniciado_em, t.concluido_em
    from agentesia_turnos t
   where t.iniciado_em > now() - interval '{TURNO_VIVO_MIN + 2} minutes' and t.modo <> 'laboratorio'
   order by t.id_lead, t.iniciado_em desc
), espera as materialized (
  select l.id from agentesia_leads l
   where l.responder_apos between now() - interval '5 minutes' and now() + interval '5 minutes' and l.estado = 'ativo'
), vivos as (
  select id_lead as id from turno
   where (situacao = 'processando' and iniciado_em > now() - interval '{TURNO_VIVO_MIN} minutes')
      or (situacao in ('respondido', 'erro', 'descartado') and concluido_em > now() - interval '{FICA_S} seconds')
  union
  select id from espera
)
select l.id, l.id_escritorio, l.id_agente, l.estado, es.nome as escritorio, ag.nome as agente, ct.nome,
       ct.telefone_normalizado as telefone, et.codigo as etapa, t.id as id_turno, t.situacao,
       e.id is not null as em_espera,
       extract(epoch from now() - t.iniciado_em) as turno_ha_s,
       extract(epoch from now() - t.concluido_em) as fim_ha_s,
       extract(epoch from l.responder_apos - now()) as falta_s,
       extract(epoch from now() - l.ultima_mensagem_lead_em) as lead_ha_s,
       (select count(*) from agentesia_mensagens p where p.id_lead = l.id and p.id_turno = t.id and p.autor = 'ia') as partes,
       (select jsonb_array_length(a.dados->'partes') from agentesia_acoes a where a.chave_unica = t.id::text || ':retomar') as total_partes,
       um.autor as ultimo_autor, coalesce(um.texto, um.texto_extraido) as ultimo_texto, um.tipo as ultimo_tipo
  from vivos v
  join agentesia_leads l on l.id = v.id
  join agentesia_escritorios es on es.id = l.id_escritorio
  join agentesia_agentes ag on ag.id = l.id_agente
  join agentesia_contatos ct on ct.id = l.id_contato
  left join agentesia_agente_etapas et on et.id = l.id_etapa
  left join turno t on t.id_lead = l.id
  left join espera e on e.id = l.id
  left join lateral (select m.autor, m.texto, m.texto_extraido, m.tipo from agentesia_mensagens m
                      where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano')
                      order by m.enviada_em desc limit 1) um on true
 where ($1::uuid is null or l.id = $1::uuid)
 order by es.nome, ag.nome, l.id
 limit {LIMITE}"""

_SQL_AGENTES = """
select a.id, a.nome, a.id_escritorio, a.produto, a.config, es.nome as escritorio
  from agentesia_agentes a join agentesia_escritorios es on es.id = a.id_escritorio
 where a.situacao = 'ativo' and es.situacao = 'ativo' and a.id_canal is not null
 order by es.nome, a.nome"""


def fase(r: Any) -> tuple[str, int | None]:
    """(fase, segundos): em "esperando", o que falta do prazo; em "pensando" e "enviando", há quanto tempo o turno roda;
    nas demais, quanto falta para o lead sair da tela."""
    if r["situacao"] == "processando" and (r["turno_ha_s"] or 0) < TURNO_VIVO_MIN * 60:
        saindo = (r["partes"] or 0) > 0 or r["total_partes"] is not None
        return ("enviando" if saindo else "pensando"), int(r["turno_ha_s"] or 0)
    if r["em_espera"]:
        return "esperando", max(0, int(r["falta_s"] or 0))
    resta = max(0, int(FICA_S - float(r["fim_ha_s"] or 0)))
    if r["situacao"] == "erro":
        return "erro", resta
    return ("equipe" if r["estado"] == "pausado" else "respondeu"), resta


def _previa(r: Any) -> str | None:
    if not r["ultimo_autor"]:
        return None
    return re.sub(r"\s+", " ", r["ultimo_texto"] or f"[{r['ultimo_tipo'] or 'mídia'}]").strip()[:140]


def montar_lead(r: Any) -> dict[str, Any]:
    nome_fase, segundos = fase(r)
    return {"id": str(r["id"]), "id_agente": str(r["id_agente"]), "id_escritorio": str(r["id_escritorio"]),
            "agente": r["agente"], "escritorio": r["escritorio"], "nome": r["nome"] or "Sem nome", "etapa": r["etapa"],
            "fase": nome_fase, "segundos": segundos, "partes": int(r["partes"] or 0), "total_partes": r["total_partes"],
            "ultimo_autor": r["ultimo_autor"], "ultimo_texto": _previa(r),
            "teste": re.sub(r"\D", "", r["telefone"] or "")[-8:] in {n[-8:] for n in NUMEROS_LAWCHAT}}


async def _agora(pool: Any) -> dict[str, Any]:
    leads = [montar_lead(r) for r in await pool.fetch(_SQL, None)]
    agentes = await _CACHE_AGENTES.obter("agentes", lambda: _agentes(pool))
    return {"leads": leads, "agentes": agentes, "fica_s": FICA_S, "lido_em": time.time()}


async def _agentes(pool: Any) -> list[dict[str, Any]]:
    from app.gestao import visual_produto
    linhas = [dict(a) for a in await pool.fetch(_SQL_AGENTES)]
    visual = await visual_produto.dos_agentes(pool, linhas)          # logo e cor do produto de cada agente
    return [{"id": str(a["id"]), "nome": a["nome"], "id_escritorio": str(a["id_escritorio"]), "escritorio": a["escritorio"],
             "produto_visual": visual.get(str(a["id"]))} for a in linhas]


async def agora(pool: Any) -> dict[str, Any]:
    """Uma leitura só para todo mundo (equipe LawChat e escritórios com a tela aberta)."""
    return await _CACHE.obter("agora", lambda: _agora(pool))


async def do_escritorio(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """O mapa de uma conta: só os leads e os agentes dela. Falha técnica de resposta fica só para a equipe LawChat."""
    d = await agora(pool)
    return {**d, "leads": [x for x in d["leads"] if x["id_escritorio"] == id_escritorio and x["fase"] != "erro"],
            "agentes": [a for a in d["agentes"] if a["id_escritorio"] == id_escritorio]}


@api.get("")
async def tempo_real(pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    return await agora(_repo(pedido).pool)


_TIPO_DA_EXTENSAO = {**dict.fromkeys(("ogg", "oga", "opus", "mp3", "m4a", "wav", "aac"), "audio"),
                     **dict.fromkeys(("mp4", "mov", "webm", "3gp"), "video"),
                     **dict.fromkeys(("jpg", "jpeg", "png", "webp", "gif"), "imagem")}
_FALA = re.compile(r"\[O lead enviou [^\]]*?(?:O que se ouve|O que ele fala): (.*?)\]\s*$", re.S)
_LEITURA = re.compile(r"\[O lead enviou [^\]]*\]\s*(.+)", re.S)


def tipo_do_arquivo(url: str) -> str:
    extensao = url.split("?")[0].rsplit(".", 1)[-1].lower()
    return _TIPO_DA_EXTENSAO.get(extensao, "documento")


def montar_mensagem(m: Any) -> dict[str, Any]:
    """A mensagem como a tela mostra: o arquivo separado do texto, e o que a IA entendeu dele (transcrição do áudio,
    leitura da foto ou do documento) sem os marcadores internos ("[mídia enviada: ...]", "[O lead enviou ...]")."""
    from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO, juntar_repeticoes

    texto, extra = (m["texto"] or "").strip(), (m["texto_extraido"] or "").replace(NOTA_FIM_NAO_TRANSCRITO, "").strip()
    url = m["url_midia"] if str(m["url_midia"] or "").startswith(("https://", "http://")) else None
    entendido = None
    if m["autor"] == "lead" and m["tipo"] != "texto" and extra:
        if achou := _FALA.match(extra) or _LEITURA.match(extra):
            entendido = achou.group(1).strip()
        elif not extra.startswith("["):
            entendido = extra
        if entendido and m["tipo"] in ("audio", "video"):
            entendido = juntar_repeticoes(entendido)[0]           # gravadas antes da correção de 19/12 ainda têm o laço
        if entendido and texto and entendido.removeprefix("Legenda:").strip() == texto:
            entendido = None                                      # só repetia a legenda
    if not texto and not url and not entendido:
        aviso = re.sub(r"^\[(?:mídia enviada: )?|\]$", "", extra.split("\n")[0])
        texto = re.split(r"(?<=[a-zà-ú])\. ", aviso)[0] or f"({m['tipo']})"
    return {"id": str(m["id"]), "autor": m["autor"], "tipo": tipo_do_arquivo(url) if url and m["tipo"] == "texto" else m["tipo"],
            "texto": texto or None, "url": url, "entendido": entendido, "falhou": m["situacao_envio"] == "falhou",
            "em": m["enviada_em"].isoformat()}


@api.get("/{id_lead}")
async def conversa(id_lead: str, pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Conversa do lead aberto na tela. Continua funcionando depois que ele sai do mapa (vivo = null)."""
    if not _UUID.fullmatch(id_lead):
        raise HTTPException(404, "Lead não encontrado.")
    pool = _repo(pedido).pool
    lead = await pool.fetchrow(
        """select ct.nome, es.nome as escritorio, ag.nome as agente from agentesia_leads l
             join agentesia_contatos ct on ct.id = l.id_contato join agentesia_escritorios es on es.id = l.id_escritorio
             left join agentesia_agentes ag on ag.id = l.id_agente where l.id = $1::uuid""", id_lead)
    if not lead:
        raise HTTPException(404, "Lead não encontrado.")
    linha = await pool.fetchrow(_SQL, id_lead)
    mensagens = await pool.fetch(
        """select * from (select id, autor, tipo, texto, texto_extraido, url_midia, situacao_envio, enviada_em from agentesia_mensagens
                           where id_lead = $1::uuid and autor in ('lead', 'ia', 'humano')
                           order by enviada_em desc limit 40) x order by enviada_em""", id_lead)
    vivo = montar_lead(linha) if linha else None
    a_enviar: list[dict[str, Any]] = []
    if vivo and vivo["fase"] == "enviando" and linha["id_turno"]:
        dados = await pool.fetchval("select dados from agentesia_acoes where chave_unica = $1", f"{linha['id_turno']}:retomar")
        partes = (json.loads(dados) if isinstance(dados, str) else dados or {}).get("partes") or []
        a_enviar = [{"texto": p.get("texto"), "url": p.get("url"), "tipo": tipo_do_arquivo(p["url"]) if p.get("url") else "texto"}
                    for p in partes[vivo["partes"]:]]
    return {"id": id_lead, "nome": lead["nome"] or "Sem nome", "escritorio": lead["escritorio"], "agente": lead["agente"],
            "vivo": vivo, "a_enviar": a_enviar,
            "mensagens": [montar_mensagem(m) for m in mensagens]}
