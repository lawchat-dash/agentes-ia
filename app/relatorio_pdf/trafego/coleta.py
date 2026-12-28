"""Relatório de tráfego: de onde saem os leads. Só leitura, com a regra única do Placar (_lead_sql) para contrato e etapa.

Nenhum nome, telefone, CPF ou texto de conversa sai daqui: o telefone vira o estado (DDD) e some, e dos fatos do lead só
vêm os da lista FATOS.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from app.relatorio_pdf.trafego import calculo

LOTE = 600                          # cada consulta em produção tem 15 s
FATOS = ("sequela", "acidente_ano", "vinculo_na_data", "auxilio_doenca", "documento_medico", "profissao", "tem_advogado_no_caso",
         "ja_foi_clt", "contribuiu_por_conta_propria", "aposentado", "ja_recebe_auxilio_acidente", "recebe_beneficio",
         "beneficiario_relacao", "pedido_bpc")

# Quem voltou a escrever depois da 1ª resposta (da IA ou da equipe) e quando a conversa andou pela última vez.
_CONVERSA = """, (select count(*) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead'
        and m.enviada_em > (select min(i.enviada_em) from agentesia_mensagens i where i.id_lead = l.id and i.autor in ('ia', 'humano')))::int as resp,
      (select max(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead') as ultima_em,
      extract(epoch from (select min(i.enviada_em) from agentesia_mensagens i where i.id_lead = l.id and i.autor in ('ia', 'humano'))
                       - (select min(p.enviada_em) from agentesia_mensagens p where p.id_lead = l.id and p.autor = 'lead'))::float8 as resposta_s"""


def _sql_leads() -> str:
    from app.gestao.rotas_placar import produto_sql
    from app.gestao.rotas_relatorios import _lead_sql
    return _lead_sql("l.id = any($1::uuid[])", f"{_CONVERSA}, {produto_sql('l')} as produto") + """
      select mv.id::text as id, mv.criado_em, mv.tel, mv.origem, mv.plataforma, mv.nivel, mv.analise, mv.desq, mv.assinado_em,
             -- card em "Não assinou" vale nível 4, mas só recebeu contrato quem tem registro dele (mesma conta do Placar)
             case when mv.fase_card = 'nao_assinou' and coalesce(mv.h_n4, mv.k_gerado_em, mv.assinado_em) is null then null else mv.em_n4 end as em_n4,
             mv.estado, mv.motivo_estado, mv.resp, mv.ultima_em, mv.resposta_s, mv.produto
        from mv"""


def _dict(v: Any) -> dict[str, Any]:
    v = json.loads(v) if isinstance(v, str) else v
    return v if isinstance(v, dict) else {}


async def leads(con: Any, id_escritorio: str, de: date, ate: date,
                avisar: Callable[[str, int, int], Awaitable[None]] | None = None) -> list[dict[str, Any]]:
    """Leads que entraram no período ou antes dele (as 4 semanas do acumulado e do costume do cliente; num período longo, só o
    anterior do mesmo tamanho), e os que assinaram no período. `con`: pool ou conexão."""
    from app.gestao.metricas import uf_do_telefone
    from app.gestao.rotas_relatorios import mexeu_desde
    ini, fim = calculo.limites(de, ate)
    dias = (fim - ini).days
    antes = ini - timedelta(days=dias * calculo.BLOCOS_ANTES if dias <= 7 else dias)
    ids = [str(r["id"]) for r in await con.fetch(
        f"""select l.id from agentesia_leads l where l.id_escritorio = $1::uuid and l.criado_em < $3
             and (l.criado_em >= $4 or {mexeu_desde('$2')})""", id_escritorio, ini, fim, antes)]
    saida: list[dict[str, Any]] = []
    for i in range(0, len(ids), LOTE):
        if avisar:
            await avisar("Lendo os leads", min(i + LOTE, len(ids)), len(ids))
        for r in await con.fetch(_sql_leads(), ids[i:i + LOTE]):
            d = dict(r)
            d["origem"], d["uf"] = _dict(d["origem"]), uf_do_telefone(d.pop("tel"))
            saida.append(d)
    dos_anuncios = [l["id"] for l in saida if calculo.eh_anuncio(l) and ini <= l["criado_em"] < fim]
    fatos: dict[str, dict[str, Any]] = {}
    textos: dict[str, str] = {}
    for i in range(0, len(dos_anuncios), LOTE):
        lote = dos_anuncios[i:i + LOTE]
        for r in await con.fetch("""select f.id_lead::text as id, jsonb_object_agg(f.chave, f.valor) as fatos from agentesia_lead_fatos f
                                     where f.id_lead = any($1::uuid[]) and f.substituido_em is null and f.chave = any($2::text[]) group by 1""",
                                 lote, list(FATOS)):
            fatos[r["id"]] = _dict(r["fatos"])
        for r in await con.fetch("""select distinct on (e.id_lead) e.id_lead::text as id, e.detalhe->>'motivo_usado' as motivo from agentesia_eventos e
                                     where e.id_lead = any($1::uuid[]) and e.tipo in ('desqualificacao_conferida', 'desqualificacao_a_rever')
                                     order by e.id_lead, e.criado_em desc""", lote):
            textos[r["id"]] = r["motivo"] or ""
    for l in saida:
        l["fatos"], l["motivo_texto"] = fatos.get(l["id"], {}), textos.get(l["id"])
    return saida


async def inlead(con: Any, id_escritorio: str, de: date, ate: date) -> list[dict[str, Any]]:
    """Quem respondeu o quiz da Inlead no período (só conta que usa), com a etapa pela mesma regra dos outros leads. Do que a
    Inlead manda, só saem a campanha, o anúncio e a posição: nome, telefone e respostas ficam lá."""
    ini, fim = calculo.limites(de, ate)
    if not await con.fetchval("select to_regclass('public.agentesia_inlead_recebidos') is not null"):
        return []                                     # banco sem a migração 026
    linhas = await con.fetch("""select distinct on (coalesce(r.id_lead::text, r.code)) r.id_lead::text as id, r.recebido_em,
                 r.payload->>'utm_campaign' as campanha, r.payload->>'utm_content' as anuncio, r.payload->>'utm_term' as termo, r.payload->>'utm_medium' as meio
            from agentesia_inlead_recebidos r where r.id_escritorio = $1::uuid and r.recebido_em >= $2 and r.recebido_em < $3
           order by coalesce(r.id_lead::text, r.code), r.recebido_em""", id_escritorio, ini, fim)
    etapas: dict[str, dict[str, Any]] = {}
    ids = [r["id"] for r in linhas if r["id"]]
    for i in range(0, len(ids), LOTE):
        etapas |= {r["id"]: dict(r) for r in await con.fetch(_sql_leads(), ids[i:i + LOTE])}
    vazio = {"resp": 0, "nivel": 0, "analise": None, "desq": None, "em_n4": None, "assinado_em": None}
    saida = []
    for r in linhas:
        l = {k: (etapas.get(r["id"]) or vazio)[k] for k in vazio}
        if l["assinado_em"] and l["assinado_em"] < r["recebido_em"]:
            l["assinado_em"] = None                   # já era cliente antes do quiz: o contrato não é dele
        saida.append(l | {k: r[k] for k in ("campanha", "anuncio", "termo", "meio")})
    return saida


async def montar(con: Any, id_escritorio: str, de: date, ate: date, avisar: Any = None, agora: datetime | None = None,
                 com_imagens: bool = False) -> dict[str, Any]:
    """Os números do relatório. `com_imagens`: busca também a imagem dos criativos (abre o navegador) e junta os anúncios que
    usam o mesmo vídeo."""
    from app.relatorio_pdf.trafego import criativos
    nome = await con.fetchval("select nome from agentesia_escritorios where id = $1::uuid", id_escritorio)
    if not nome:
        raise LookupError("Escritório não encontrado.")
    agora = agora or datetime.now(timezone.utc)
    lista = await leads(con, id_escritorio, de, ate, avisar)
    # em outra thread: conta grande leva segundos, e o painel atende os clientes no mesmo processo
    d = await asyncio.to_thread(calculo.montar, lista, de, ate, agora, nome_limpo(nome))
    do_quiz = await inlead(con, id_escritorio, de, ate)
    if com_imagens and d["criativos"]:
        await criativos.completar(con, id_escritorio, d["criativos"], avisar)
        if iguais := await criativos.impressoes(con, id_escritorio, [i for c in d["criativos"] for i in c["ids"]]):
            d = await asyncio.to_thread(calculo.montar, lista, de, ate, agora, nome_limpo(nome), iguais)
    return d | {"inlead": calculo.inlead(do_quiz)}


def nome_limpo(nome: str) -> str:
    """"Sousa & Costa Advogados Oficial" é o nome interno da conta; no relatório sai sem o "Oficial"."""
    import re
    nome = re.sub(r"\s+", " ", re.sub(r"\boficial\b", "", nome, flags=re.I)).strip()
    return nome.title() if nome.isupper() else nome

