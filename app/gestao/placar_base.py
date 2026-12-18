"""Base do Placar da IA em memória (18/12, dono: "o Placar fica carregando para sempre").

Antes, cada abertura do Placar rodava de uma vez a regra do contrato (_lead_sql) para o período e o anterior, a série
de 8 semanas sobre TODOS os leads, o antes x depois e a leitura de 90 dias de mensagens (238 mil) para achar defeitos.
Em produção cada consulta tem 15 s (AGENTESIA_BANCO_COMANDO_S): a série levava ~29 s, o antes x depois ~24 s e a leitura
das mensagens passava de 2 min. Qualquer uma estourando derrubava a tela inteira (carregando sem fim, sobretudo nos
filtros, que não estavam pré-calculados).

Agora:
  - uma linha por lead (a MESMA regra de _lead_sql: contrato, etapas, desqualificação, datas) e a análise de defeitos
    por conversa ficam em memória, carregadas em lotes de LOTE_LEADS leads (cada consulta poucos segundos);
  - a cada INTERVALO_S só os leads que mexeram (mensagem, etapa, card, contrato, conferência, turno) são relidos;
  - a cada RECARGA_TOTAL_S tudo é relido (pega o que a leitura por mudança não vê, ex.: número que virou de teste);
  - o Placar, qualquer período e qualquer filtro, sai desta base em memória (milissegundos).
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from datetime import datetime, timedelta
from typing import Any

from app.gestao.rotas_relatorios import _BRASILIA as _BRT

log = logging.getLogger("agentesia.placar")

LOTE_LEADS = 1500
DIAS_DEFEITOS = 90
INTERVALO_S = 60.0
RECARGA_TOTAL_S = 3 * 3600.0
MARGEM = timedelta(minutes=3)        # releitura por mudança: volta um pouco no tempo para não perder nada no limite


def _sql_linhas() -> str:
    """Linha do Placar por lead, para os ids de $1 (os leads de teste saem dentro de _lead_sql)."""
    from app.gestao.rotas_equipe_ia import _BOAS_VINDAS
    from app.gestao.rotas_placar import ORIGENS, produto_sql, _EQUIPE_ENTROU, _CONTRATO_DA_IA
    from app.gestao.rotas_relatorios import _fase, _lead_sql
    extra = (f", l.id_escritorio as esc, {produto_sql('l')} as produto, ({ORIGENS['anuncio'].format(a='l')}) as anuncio, "
             "coalesce(l.origem->>'importado_de', '') as sistema_de, "
             f"({_EQUIPE_ENTROU.format(a='l')}) as equipe_entrou, ({_CONTRATO_DA_IA.format(a='l')}) as contrato_ia, "
             "(select ct2.nome from agentesia_contatos ct2 where ct2.id = l.id_contato) as nome, "
             "(select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano' "
             f"and coalesce(m.texto, '') !~ '{_BOAS_VINDAS}' and m.enviada_em > (select min(mi.enviada_em) "
             "from agentesia_mensagens mi where mi.id_lead = l.id and mi.autor = 'ia')) as equipe_em")
    fase_entrada = _fase("(select h.etapa_para from agentesia_lead_etapas h where h.id_lead = mv.id "
                         "and h.criado_em <= mv.equipe_em order by h.criado_em desc limit 1)")
    return _lead_sql("l.id = any($1::uuid[])", extra) + f"""
      select mv.id::text as id, mv.esc::text as esc, coalesce(nullif(mv.produto, ''), 'Sem produto') as produto,
             mv.anuncio, mv.sistema_de, mv.equipe_entrou, mv.contrato_ia, mv.nome, mv.criado_em,
             mv.fase_atual, mv.nivel, mv.analise, mv.desq, mv.assinado_em, mv.em_n2, mv.em_n3, mv.em_n4,
             mv.desq_em, mv.equipe_em,
             (mv.k_assinado is not null) as pelo_contrato, coalesce(mv.conferido, false) as pelo_conferido,
             (mv.h_equipe_contrato is not null) as pelo_card_equipe,
             (mv.h_assinado is not null or mv.fase_atual = 'assinado' or mv.fase_card = 'assinado') as pelo_card,
             case when mv.equipe_em is not null then coalesce({fase_entrada}, 'sdr')
                  when coalesce((mv.origem->'importacao'->>'ia_mais_humano')::boolean, false)
                  then coalesce({_fase("mv.origem->'importacao'->>'etapa_equipe'")}, 'sdr') end as fase_entrada
        from mv"""


CAMPOS = ("id", "esc", "produto", "anuncio", "sistema_de", "equipe_entrou", "contrato_ia", "nome", "criado_em",
          "fase_atual", "nivel", "analise", "desq", "assinado_em", "em_n2", "em_n3", "em_n4", "desq_em", "equipe_em",
          "pelo_contrato", "pelo_conferido", "pelo_card_equipe", "pelo_card", "fase_entrada")
_REPETIDOS = ("esc", "produto", "sistema_de", "fase_atual", "fase_entrada")


class Linha:
    """Linha de um lead na base (45 mil na memória do painel): com __slots__ e textos repetidos compartilhados ocupa
    menos da metade de um dict. Lê como dict (r["campo"], r.get)."""
    __slots__ = CAMPOS

    def __init__(self, d: Any) -> None:
        for k in CAMPOS:
            v = d[k]
            setattr(self, k, sys.intern(v) if k in _REPETIDOS and isinstance(v, str) else v)

    def __getitem__(self, k: str) -> Any:
        return getattr(self, k)

    def get(self, k: str, padrao: Any = None) -> Any:
        return getattr(self, k, padrao)


def motivo_do_contrato(r: Any) -> str:
    """Por que o lead conta como assinado (mesma ordem da regra de _lead_sql)."""
    if r.get("pelo_contrato"):
        return "contrato_ia"
    if r.get("pelo_conferido"):
        return "conferido"
    if r.get("pelo_card"):
        return "card"
    if r.get("pelo_card_equipe"):
        return "card_equipe"
    return "conversa"


_SQL_MENSAGENS = """select m.id_lead::text as lead, m.autor,
                           case when m.autor in ('ia', 'lead') then left(coalesce(m.texto, ''), 400) end as texto,
                           m.situacao_envio, m.enviada_em
                      from agentesia_mensagens m
                     where m.id_lead = any($1::uuid[]) and m.enviada_em >= $2 and m.autor in ('lead', 'ia', 'humano')
                       -- a conversa trazida do fluxo antigo (n8n:/weaver:) é do robô antigo, não desta IA (11/12)
                       and coalesce(m.id_externo, '') !~ '^(n8n|weaver):'
                     order by m.id_lead, m.enviada_em"""

# Erro de turno que é da IA (o mesmo filtro de antes): deploy no meio, banco passageiro e provedor fora não contam.
_SQL_ERROS = """select t.id_lead::text as lead, t.iniciado_em as em from agentesia_turnos t
                 where t.id_lead = any($1::uuid[]) and t.iniciado_em >= $2 and t.situacao = 'erro' and t.modo = 'producao'
                   and coalesce(t.motivo, '') <> 'turno_interrompido'
                   and coalesce(t.motivo, '') not like 'banco_passageiro:%'
                   and coalesce(t.motivo, '') !~ '(limite_de_uso|sem_credito|chave_recusada|provedor_fora_do_ar|sem_conexao)'"""

# Custo da IA por escritório, lead e dia (Brasília). Conta como antes (chamada_que_conta): chamada de turno em produção
# de lead que conta; o "lead que conta" é decidido em memória (está na base).
_SQL_CUSTO = """select c.id_escritorio::text as esc, t.id_lead::text as lead,
                       to_char(c.criado_em at time zone 'America/Sao_Paulo', 'YYYY-MM-DD') as dia,
                       coalesce(sum(c.custo_usd), 0)::float8 as usd,
                       coalesce(sum(c.tokens_entrada + c.tokens_saida), 0)::bigint as tokens
                  from agentesia_chamadas_ia c
                  join agentesia_turnos t on t.id = c.id_turno and t.modo = 'producao' and t.id_lead is not null
                 where c.id_escritorio = any($1::uuid[]) and c.criado_em >= $2 and c.criado_em < $3
                 group by 1, 2, 3"""

# Lead que mexeu desde $1: o que muda a linha do lead ou a análise da conversa.
_SQL_MEXERAM = """select l.id::text as id from agentesia_leads l
                   where l.criado_em >= $1 or l.atualizado_em >= $1
                      or exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.enviada_em >= $1)
                      or exists (select 1 from agentesia_lead_etapas h where h.id_lead = l.id and h.criado_em >= $1)
                      or exists (select 1 from agentesia_contratos k where k.id_lead = l.id
                                  and greatest(k.assinado_em, k.gerado_em, k.atualizado_em, k.criado_em) >= $1)
                      or exists (select 1 from agentesia_crm_espelho x where x.id_lead = l.id and x.atualizado_em_helena >= $1)
                      or exists (select 1 from agentesia_eventos e where e.id_lead = l.id and e.criado_em >= $1)
                      or exists (select 1 from agentesia_turnos t where t.id_lead = l.id and t.iniciado_em >= $1)"""


class BasePlacar:
    def __init__(self) -> None:
        self.leads: dict[str, Linha] = {}
        self.analise: dict[str, dict[str, Any]] = {}
        self.custo: dict[tuple[str, str, str], tuple[float, int]] = {}   # (esc, lead, dia) -> (usd, tokens)
        self.travas: list[dict[str, Any]] = []
        self.resolvidos: set[tuple[str, str]] = set()
        self.escritorios: list[dict[str, Any]] = []
        self.agentes: list[dict[str, Any]] = []
        self.antes_depois: list[dict[str, Any]] = []
        self.cotacao: float = 0.0
        self.pronto = False
        self.atualizado_em: datetime | None = None    # horário do banco da última leitura completa ou por mudança
        self.carga_total_em = 0.0
        self.progresso = ""

    # ------------------------------------------------------------------ leitura
    async def carregar(self, pool: Any) -> "BasePlacar":
        """Lê tudo (em lotes). Monta numa base nova e só troca no fim: quem estiver lendo vê a anterior inteira."""
        nova = BasePlacar()
        agora_banco = await pool.fetchval("select now()")
        await nova._ler_fixos(pool)
        ids = [r["id"] for r in await pool.fetch("select id::text as id from agentesia_leads order by criado_em")]
        for i in range(0, len(ids), LOTE_LEADS):
            self.progresso = f"{min(i + LOTE_LEADS, len(ids))} de {len(ids)} leads"
            await nova._ler_leads(pool, ids[i:i + LOTE_LEADS], agora_banco)
        await nova._ler_custo(pool, datetime(2024, 1, 1, tzinfo=agora_banco.tzinfo), agora_banco + timedelta(days=1))
        await nova._ler_antes_depois(pool)
        nova.atualizado_em = agora_banco
        for campo in ("leads", "analise", "custo", "travas", "resolvidos", "escritorios", "agentes", "antes_depois",
                      "cotacao", "atualizado_em"):
            setattr(self, campo, getattr(nova, campo))
        self.pronto = True
        self.carga_total_em = time.monotonic()
        self.progresso = ""
        return self

    async def atualizar(self, pool: Any) -> int:
        """Relê só os leads que mexeram desde a última leitura (e o custo dos últimos 2 dias). Devolve quantos."""
        if not self.pronto or self.atualizado_em is None:
            await self.carregar(pool)
            return len(self.leads)
        agora_banco = await pool.fetchval("select now()")
        desde = self.atualizado_em - MARGEM
        ids = [r["id"] for r in await pool.fetch(_SQL_MEXERAM, desde)]
        await self._ler_fixos(pool)
        for i in range(0, len(ids), LOTE_LEADS):
            await self._ler_leads(pool, ids[i:i + LOTE_LEADS], agora_banco)
        inicio_custo = (agora_banco - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
        await self._ler_custo(pool, inicio_custo, agora_banco + timedelta(days=1))
        self.atualizado_em = agora_banco
        return len(ids)

    async def _ler_fixos(self, pool: Any) -> None:
        from app.gestao.rotas_execucoes import TRAVAS
        from app.gestao.rotas_placar import TIPO_RESOLVIDO, _agentes_por_produto, _cotacao
        self.escritorios = [dict(r) for r in await pool.fetch(
            """select e.id::text as id, e.nome,
                      exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id) as tem_agente
                 from agentesia_escritorios e order by lower(e.nome)""")]
        self.agentes = [dict(r) for r in await _agentes_por_produto(pool, None)]
        self.cotacao = await _cotacao(pool)
        self.travas = [dict(r) for r in await pool.fetch(
            """select e.tipo, e.id_escritorio::text as esc, e.id_lead::text as lead, e.criado_em as em
                 from agentesia_eventos e where e.criado_em >= now() - make_interval(days => $1) and e.tipo = any($2::text[])""",
            DIAS_DEFEITOS, sorted(TRAVAS))]
        self.resolvidos = {(r["lead"], r["codigo"]) for r in await pool.fetch(
            "select id_lead::text as lead, detalhe->>'codigo' as codigo from agentesia_eventos "
            "where tipo = $1 and id_lead is not null", TIPO_RESOLVIDO)}

    async def _ler_leads(self, pool: Any, ids: list[str], agora_banco: datetime) -> None:
        from app.gestao.rotas_placar import ocorrencias_de_defeitos
        if not ids:
            return
        desde = agora_banco - timedelta(days=DIAS_DEFEITOS)
        linhas = await pool.fetch(_sql_linhas(), ids)
        msgs = await pool.fetch(_SQL_MENSAGENS, ids, desde)
        erros = await pool.fetch(_SQL_ERROS, ids, desde)
        achados = {r["id"]: Linha(r) for r in linhas}
        for lead in ids:                       # quem não voltou virou de teste (ou foi apagado): sai da base
            if lead in achados:
                self.leads[lead] = achados[lead]
            else:
                self.leads.pop(lead, None)
                self.analise.pop(lead, None)
        por_lead: dict[str, list[dict[str, Any]]] = {}
        for m in msgs:
            por_lead.setdefault(m["lead"], []).append(dict(m))
        erros_do_lead: dict[str, list[Any]] = {}
        for e in erros:
            erros_do_lead.setdefault(e["lead"], []).append(e["em"])
        for lead in ids:
            linha = self.leads.get(lead)
            lista = por_lead.get(lead)
            if not linha or not lista:
                self.analise.pop(lead, None)
                continue
            self.analise[lead] = {"esc": linha["esc"], "produto": linha["produto"],
                                  "ia_em": [m["enviada_em"] for m in lista if m["autor"] == "ia"],
                                  "ocorrencias": ocorrencias_de_defeitos(lista), "erros": erros_do_lead.get(lead, [])}

    async def _ler_custo(self, pool: Any, de: datetime, ate: datetime) -> None:
        escs = [e["id"] for e in self.escritorios]
        dia_de = de.astimezone(_BRT).date().isoformat()
        for chave in [k for k in self.custo if k[2] >= dia_de]:
            del self.custo[chave]
        # por mês, para cada consulta ficar curta
        passo = de
        while passo < ate:
            prox = min(ate, passo + timedelta(days=31))
            for r in await pool.fetch(_SQL_CUSTO, escs, passo, prox):
                chave = (r["esc"], r["lead"], r["dia"])
                usd, tok = self.custo.get(chave, (0.0, 0))
                self.custo[chave] = (usd + float(r["usd"]), tok + int(r["tokens"]))
            passo = prox

    async def _ler_antes_depois(self, pool: Any) -> None:
        """Por escritório: quando a IA nova entrou no ar (1º turno em produção) e o CRM nos 30 dias antes."""
        self.antes_depois = [dict(r) for r in await pool.fetch("""
            with v as (select e.id as id_escritorio,
                              (select min(t.iniciado_em) from agentesia_turnos t
                                where t.id_escritorio = e.id and t.modo = 'producao') as virada
                         from agentesia_escritorios e)
            select v.id_escritorio::text as id, v.virada,
                   (select count(*) from agentesia_crm_espelho c where c.id_escritorio = v.id_escritorio and not c.arquivado
                      and coalesce(c.criado_em_helena, c.atualizado_em_helena) >= v.virada - interval '30 days'
                      and coalesce(c.criado_em_helena, c.atualizado_em_helena) < v.virada)::int as antes_leads,
                   (select count(*) from agentesia_crm_espelho c where c.id_escritorio = v.id_escritorio and not c.arquivado
                      and c.fase = 'assinado'
                      and coalesce(c.criado_em_helena, c.atualizado_em_helena) >= v.virada - interval '30 days'
                      and coalesce(c.criado_em_helena, c.atualizado_em_helena) < v.virada)::int as antes_assinados
              from v where v.virada is not null""")]


# ------------------------------------------------------------------ a base do processo (painel)
_BASE = BasePlacar()
_LACO: asyncio.Task | None = None
_TRAVA = asyncio.Lock()


def base() -> BasePlacar:
    return _BASE


async def atualizar_agora(pool: Any) -> None:
    """Botão Atualizar: relê o que mexeu agora. Se o laço já está lendo, não espera por ele (a tela mostra a base atual)."""
    if _TRAVA.locked():
        return
    async with _TRAVA:
        await _BASE.atualizar(pool)


def iniciar(pool: Any) -> None:
    """Liga o laço de fundo (uma vez por processo): carga completa, depois só o que mexeu a cada INTERVALO_S."""
    global _LACO
    if _LACO is not None and not _LACO.done():
        return

    async def laco() -> None:
        while True:
            t = time.monotonic()
            try:
                async with _TRAVA:
                    if not _BASE.pronto or time.monotonic() - _BASE.carga_total_em >= RECARGA_TOTAL_S:
                        await _BASE.carregar(pool)
                        log.info("placar: base carregada (%d leads) em %.1f s", len(_BASE.leads), time.monotonic() - t)
                    else:
                        n = await _BASE.atualizar(pool)
                        if n:
                            log.info("placar: %d leads relidos em %.1f s", n, time.monotonic() - t)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - tenta de novo no próximo ciclo; a tela segue com a base anterior
                log.warning("placar: falha ao ler a base", exc_info=True)
            await asyncio.sleep(INTERVALO_S)

    _LACO = asyncio.get_running_loop().create_task(laco())
