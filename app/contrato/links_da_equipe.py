"""Contrato mandado pela EQUIPE (link da ZapSign ou, desde 27/12, do TramitaSign no chat): o sistema confere sozinho se o lead assinou (dono, 20/12).

O contrato que a IA gera já avisa quando é assinado. O link que a equipe manda do painel da ZapSign não avisava ninguém:
o lead ficava em "a conferir" no Placar até alguém abrir a conversa (37 parados em 20/12, 8 deles assinados).

De hora em hora: pega o link de cada lead dos últimos 30 dias sem conclusão, pergunta à ZapSign do próprio escritório se
aquele assinante assinou e, se assinou, grava a conferência ("assinou", com a data da assinatura).

O que uma pessoa marcou no Placar manda: "não tem direito" nunca é desfeito, e "não assinou" só muda se a assinatura na
ZapSign for DEPOIS da marca. Quem disse "já assinei" e a ZapSign mostra que não assinou deixa de contar (21/12). O que a auditoria marcou lendo a conversa (por = "auditoria") a ZapSign confirma, ou desfaz
quando todos os links responderam e ninguém assinou.

Vale o mesmo para os dois assinadores: cada link é perguntado a quem o gerou (o escritório pode ter trocado de um para o
outro). No que segue, "ZapSign" = o assinador do link.

Só lê na ZapSign: não fala com o lead, não muda etapa e não mexe no CRM. Link de outra conta (a chave não acha) fica como
estava. Roda numa tarefa própria, com tempo máximo: a ZapSign lenta nunca segura o follow-up.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

import httpx

log = logging.getLogger("agentesia.links_da_equipe")

DIAS = 30
POR_VEZ = 60                     # leads por rodada; os outros entram na próxima (os que esperam há mais tempo primeiro)
LINKS_POR_LEAD = 3
PRAZO_CHAMADA_S = 8.0
PRAZO_RODADA_S = 180.0
AUTOMATICO = ("auditoria", "zapsign")
_LINK = re.compile(r"zapsign\.com\.br/verificar/([0-9a-fA-F-]{36})")
# assinador -> (trecho do link na conversa, código de quem assina)
ASSINADORES = {"zapsign": ("zapsign.com.br/verificar/", _LINK),
               "tramitasign": ("tramitacaointeligente.com.br/assinar/", re.compile(r"tramitacaointeligente\.com\.br/assinar/([0-9a-fA-F-]{36})"))}
_visto_em: dict[str, float] = {}             # lead -> quando foi consultado (rodízio)

# Leads com link do assinador ({trecho}) no chat (mandado pela equipe) ainda sem contrato assinado no sistema.
_SQL = """
select l.id::text as id, l.id_escritorio, i.config, i.id_segredo_vault,
       cf.criado_em as conferido_em, cf.assinou, cf.por, {conversa} as disse_que_assinou,
       exists (select 1 from agentesia_crm_espelho x where x.id_lead = l.id and not x.arquivado and x.fase = 'assinado') as card_assinado,
       (select array_agg(m.texto order by m.enviada_em desc) from agentesia_mensagens m
         where m.id_lead = l.id and m.autor = 'humano' and strpos(m.texto, '{trecho}') > 0) as textos,
       exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano' and strpos(m.texto, '{outro}') > 0) as outro_assinador
  from agentesia_leads l
  join agentesia_integracoes i on i.id_escritorio = l.id_escritorio and i.tipo = '{tipo}' and i.id_segredo_vault is not null
  left join lateral (select e.criado_em, (e.detalhe->>'assinou')::boolean as assinou, e.detalhe->>'por' as por,
                            coalesce((e.detalhe->>'sem_direito')::boolean, false) as sem_direito
                       from agentesia_eventos e where e.id_lead = l.id and e.tipo = 'contrato_conferido'
                      order by e.criado_em desc limit 1) cf on true
 where l.id in (select m.id_lead from agentesia_mensagens m where m.enviada_em > now() - make_interval(days => $1)
                   and m.autor = 'humano' and strpos(m.texto, '{trecho}') > 0)
   and not exists (select 1 from agentesia_contratos k where k.id_lead = l.id and k.situacao = 'assinado')
   and coalesce(cf.sem_direito, false) is false
   and (cf.assinou is not true or cf.por = 'auditoria')"""


def links(textos: list[str] | None, assinador: str = "zapsign") -> list[str]:
    """Os assinantes (token) dos links, do mais novo para o mais antigo, sem repetir."""
    return list(dict.fromkeys(t.lower() for texto in textos or [] for t in ASSINADORES[assinador][1].findall(texto or "")))


class _LinksDoTramita:
    """O TramitaSign só responde por lista de envelopes: uma leitura por escritório em cada rodada, para todos os links dele."""

    def __init__(self, cliente: Any, codigos: set[str]) -> None:
        self._cliente, self._codigos = cliente, codigos
        self._achados: dict[str, Any] | None = None
        self._erro: Exception | None = None

    async def assinante(self, codigo: str) -> Any:
        from app.canal.zapsign import ErroZapSign
        if self._erro:
            raise self._erro
        if self._achados is None:
            try:
                self._achados = await self._cliente.assinantes_dos_links(self._codigos)
            except ErroZapSign as erro:
                self._erro = erro
                raise
            finally:
                await self._cliente.fechar()
        if codigo not in self._achados:
            raise ErroZapSign("nao_encontrado", "link de outra conta ou contrato cancelado")
        return self._achados[codigo]


async def conferir(pool: Any, *, zapsign_por_token: Any = None, tramita_por_token: Any = None) -> int:
    """Uma rodada. Devolve quantas conferências gravou."""
    return await _conferir(pool, "zapsign", zapsign_por_token) + await _conferir(pool, "tramitasign", tramita_por_token)


async def _conferir(pool: Any, assinador: str, por_token: Any) -> int:
    from app.canal.zapsign import URL_PRODUCAO, URL_SANDBOX, ErroZapSign, ZapSign
    from app.gestao.rotas_relatorios import conversa_assinou_sql
    # 21/12 (Emerson, Gasparotto): "já assinei" contava no Placar e a ZapSign só mostrava o link aberto.
    trecho = ASSINADORES[assinador][0]
    outro = next(v[0] for k, v in ASSINADORES.items() if k != assinador)
    sql = _SQL.replace("{tipo}", assinador).replace("{trecho}", trecho).replace("{outro}", outro).replace("{conversa}", conversa_assinou_sql("l.id", "coalesce(cf.criado_em, '-infinity'::timestamptz)"))
    linhas = sorted((dict(r) for r in await pool.fetch(sql, DIAS)), key=lambda r: _visto_em.get(r["id"], float("-inf")))[:POR_VEZ]
    clientes: dict[Any, Any] = {}
    fora_do_ar: set[Any] = set()
    feitos = 0
    async with httpx.AsyncClient(timeout=PRAZO_CHAMADA_S) as http:
        for r in linhas:
            esc = r["id_escritorio"]
            if esc in fora_do_ar:
                continue
            if esc not in clientes:
                token = await pool.fetchval("select decrypted_secret from vault.decrypted_secrets where id = $1", r["id_segredo_vault"])
                if assinador == "tramitasign":
                    from app.gestao.rotas_tramitasign import cliente as tramita
                    dele = {x for y in linhas if y["id_escritorio"] == esc for x in links(y["textos"], assinador)[:LINKS_POR_LEAD]}
                    clientes[esc] = _LinksDoTramita((por_token or tramita)(token or ""), dele)
            if esc not in clientes:
                config = json.loads(r["config"]) if isinstance(r["config"], str) else dict(r["config"] or {})
                url = URL_SANDBOX if config.get("ambiente") == "sandbox" else URL_PRODUCAO
                clientes[esc] = (por_token or ZapSign)(token or "", url, http)
            _visto_em[r["id"]] = time.monotonic()
            todos = links(r["textos"], assinador)
            quem, respondeu_tudo = None, len(todos) <= LINKS_POR_LEAD and not r["outro_assinador"]
            for token_link in todos[:LINKS_POR_LEAD]:
                try:
                    quem = await clientes[esc].assinante(token_link)
                except ErroZapSign as erro:
                    respondeu_tudo = False
                    if erro.motivo in ("fora_do_ar", "limite"):        # insistir agora só gasta tempo: fica para a próxima
                        log.info("links da equipe: %s não respondeu (%s)", assinador, erro.motivo)
                        fora_do_ar.add(esc)
                        break
                    continue
                if quem.status == "signed":
                    break
            if quem is not None and quem.status == "signed":
                if not quem.assinou_em:            # sem a data, contaria (e avisaria o grupo) como se fosse de agora
                    continue
                de_pessoa = r["conferido_em"] is not None and r["por"] not in AUTOMATICO
                if de_pessoa and quem.assinou_em <= r["conferido_em"]:
                    continue
                await _gravar(pool, r, True, quem.assinou_em, assinador)
            elif (r["assinou"] or (r["disse_que_assinou"] and r["por"] in (None, *AUTOMATICO))) and respondeu_tudo and quem is not None and not r["card_assinado"]:
                await _gravar(pool, r, False, None, assinador)
            else:
                continue
            feitos += 1
    return feitos


async def _gravar(pool: Any, r: dict[str, Any], assinou: bool, quando: Any, assinador: str = "zapsign") -> None:
    from app.contrato.assinador import falar
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, resolvido_em)
           values ($1, $2::uuid, 'contrato_conferido', 'info', 'lawchat', $3, $4::jsonb, now())""",
        r["id_escritorio"], r["id"], falar("Contrato da equipe conferido na ZapSign: ", assinador) + ("assinou." if assinou else "ainda não assinou."),
        json.dumps({"assinou": assinou, "por": "zapsign", "assinador": assinador, **({"assinado_em": quando.isoformat()} if assinou and quando else {})}))


_tarefa: asyncio.Task | None = None


def disparar(pool: Any) -> None:
    """Começa uma rodada em segundo plano, se não houver outra andando."""
    global _tarefa
    if _tarefa is not None and not _tarefa.done():
        return

    async def rodada() -> None:
        try:
            async with asyncio.timeout(PRAZO_RODADA_S):
                if n := await conferir(pool):
                    log.info("links da equipe: %d conferências gravadas", n)
        except TimeoutError:
            log.info("links da equipe: passou do tempo da rodada; o resto fica para a próxima")
        except Exception:  # noqa: BLE001 - tenta de novo na próxima hora
            log.warning("links da equipe: falha na rodada", exc_info=True)
    _tarefa = asyncio.get_running_loop().create_task(rodada())
