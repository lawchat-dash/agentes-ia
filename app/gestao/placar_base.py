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
import json
import logging
import re
import sys
import time
import zlib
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
    from app import conclusao
    from app.gestao.rotas_equipe_ia import _BOAS_VINDAS
    from app.gestao.rotas_placar import ORIGENS, produto_sql, _EQUIPE_ENTROU, _CONTRATO_DA_IA
    from app.gestao.rotas_relatorios import _fase, _lead_sql
    extra = (f", l.id_escritorio as esc, {produto_sql('l')} as produto, ({ORIGENS['anuncio'].format(a='l')}) as anuncio, "
             "coalesce(l.origem->>'importado_de', '') as sistema_de, "
             f"({_EQUIPE_ENTROU.format(a='l')}) as equipe_entrou, ({_CONTRATO_DA_IA.format(a='l')}) as contrato_ia, "
             "(select ct2.nome from agentesia_contatos ct2 where ct2.id = l.id_contato) as nome, "
             "(select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano' "
             f"and coalesce(m.texto, '') !~ '{_BOAS_VINDAS}' and m.enviada_em > (select min(mi.enviada_em) "
             "from agentesia_mensagens mi where mi.id_lead = l.id and mi.autor = 'ia')) as equipe_em, "
             "(select min(f.enviado_em) from agentesia_followups f where f.id_lead = l.id and f.situacao = 'enviado') as prim_toque, "
             f"exists (select 1 from agentesia_eventos e where e.id_lead = l.id and e.tipo = '{conclusao.EVENTO}' "
             "and e.detalhe->>'motivo' = 'sem_interacao') as concluido, "
             "exists (select 1 from agentesia_acoes a where a.id_lead = l.id and a.tipo = 'etiquetar' "
             "and a.chave_unica like '%:nunca_respondeu' and a.situacao = 'feita') as etiquetado")
    fase_entrada = _fase("(select h.etapa_para from agentesia_lead_etapas h where h.id_lead = mv.id "
                         "and h.criado_em <= mv.equipe_em order by h.criado_em desc limit 1)")
    return _lead_sql("l.id = any($1::uuid[])", extra) + f"""
      select mv.id::text as id, mv.esc::text as esc, coalesce(nullif(mv.produto, ''), 'Sem produto') as produto,
             mv.anuncio, mv.sistema_de, mv.equipe_entrou, mv.contrato_ia, mv.nome, mv.criado_em,
             mv.fase_atual, mv.nivel, mv.analise, mv.desq, mv.assinado_em, mv.em_n2,
             -- 20/12: card em "Não assinou" ou "Não seguiu" vale nível 4, mas só recebeu contrato quem tem registro dele
             case when mv.fase_card = 'nao_assinou' and coalesce(mv.h_n3, mv.k_gerado_em, mv.assinado_em) is null then null else mv.em_n3 end as em_n3,
             case when mv.fase_card = 'nao_assinou' and coalesce(mv.h_n4, mv.k_gerado_em, mv.assinado_em) is null then null else mv.em_n4 end as em_n4,
             (mv.fase_card = 'nao_assinou' and mv.assinado_em is null) is true as nao_assinou,
             mv.desq_em, mv.equipe_em, mv.prim_toque, mv.concluido, mv.etiquetado,
             (mv.k_assinado is not null) as pelo_contrato, coalesce(mv.conferido, false) as pelo_conferido,
             (mv.h_equipe_contrato is not null) as pelo_card_equipe,
             (mv.h_assinado is not null or mv.fase_atual = 'assinado' or mv.fase_card = 'assinado') as pelo_card,
             case when mv.equipe_em is not null then coalesce({fase_entrada}, 'sdr')
                  when coalesce((mv.origem->'importacao'->>'ia_mais_humano')::boolean, false)
                  then coalesce({_fase("mv.origem->'importacao'->>'etapa_equipe'")}, 'sdr') end as fase_entrada
        from mv"""


CAMPOS = ("id", "esc", "produto", "anuncio", "sistema_de", "equipe_entrou", "contrato_ia", "nome", "criado_em",
          "fase_atual", "nivel", "analise", "desq", "assinado_em", "em_n2", "em_n3", "em_n4", "nao_assinou", "desq_em", "equipe_em",
          "prim_toque", "concluido", "etiquetado", "pelo_contrato", "pelo_conferido", "pelo_card_equipe", "pelo_card", "fase_entrada")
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
                           case when m.autor = 'ia' then right(coalesce(m.texto, ''), 300) end as fim,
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
                      or exists (select 1 from agentesia_turnos t where t.id_lead = l.id and t.iniciado_em >= $1)
                      or l.id in (select a.id_lead from agentesia_acoes a where a.tipo = 'etiquetar' and a.situacao = 'feita'
                                   and a.atualizado_em >= $1)"""


def resumo_da_conversa(lista: list[dict[str, Any]]) -> dict[str, Any]:
    """Os horários da conversa que o Placar usa (20/12): quando a IA e o lead falaram, quando o lead respondeu
    depois da 1ª fala da IA (balões seguidos contam uma vez) e a mensagem com que ele chegou."""
    ia_em = [m["enviada_em"] for m in lista if m["autor"] == "ia"]
    lead_em = [m["enviada_em"] for m in lista if m["autor"] == "lead"]
    resp_em, anterior, ia_falou = [], None, False
    for m in lista:
        if m["autor"] == "lead" and ia_falou and anterior != "lead":
            resp_em.append(m["enviada_em"])
        ia_falou = ia_falou or m["autor"] == "ia"
        anterior = m["autor"]
    abertura = next(((m["texto"] or "").strip() for m in lista if m["autor"] == "lead" and (m["texto"] or "").strip()), "")
    return {"ia_em": ia_em, "lead_em": lead_em, "parada": pergunta_parada(lista), "resp_em": resp_em, "abertura": " ".join(abertura.split())[:120],
            "equipe_ult": max((m["enviada_em"] for m in lista if m["autor"] == "humano"), default=None)}


# 20/12 (dono: "não dá clareza na etapa em que eles estão parando de responder"): a pergunta da IA que ficou sem resposta,
# pelo assunto. Vale o primeiro que casar; a ordem separa o que se parece (laudo do autismo, carteira x documento).
ASSUNTOS = [(c, n, re.compile(p, re.I)) for c, n, p in (
    ("assinatura", "Assinar o contrato", r"assinar|assinatura|abr(?:ir|iu) o link|link do contrato"),
    ("dados", "Dados para o contrato", r"nome completo|\bcpf\b|\brg\b|\bcep\b|endere[cç]o|e-?mail|estado civil|profiss[aã]o|n[uú]mero da (?:casa|resid)|"
                                       r"iniciar a (?:coleta|ficha)|come[cç]ar a sua ficha|seus dados"),
    ("honorarios", "Honorários", r"honor[aá]rio|condi[cç][oõ]es|30 ?%|sal[aá]rios? do benef|faz sentido|de acordo"),
    ("explicacao", "Explicação do benefício", r"te explicar|explicar como|ficou claro|entendeu|deu pra entender|posso te mostrar"),
    ("advogado", "Se já tem advogado", r"advogad|outro escrit[oó]rio|algu[eé]m cuidando"),
    ("renda", "Renda da casa", r"renda|quanto (?:voc[eê]s? )?ganha|quantas pessoas|mora(?:m)? (?:com|na casa)|cad[uú]nico|cadastro [uú]nico|gastos?\b"),
    ("recebe", "Se já recebe benefício", r"receb\w+ (?:algum|o|hoje|benef|aux)|aposentad|j[aá] (?:pediu|deu entrada|fez o pedido)|inss"),
    ("documento", "Documento médico", r"laudo|exame|atestado|documento|prontu[aá]rio|raio|receita"),
    ("trabalho", "Trabalho na época", r"carteira|\bclt\b|registrad|trabalha|emprego|\bmei\b|contribu|aut[oô]nom"),
    ("sequela", "Sequela ou limitação", r"sequela|limita[cç]|dificuldade|\bdor(?:es)?\b|ficou (?:com|alguma)|for[cç]a|movimento"),
    ("data", "Data do acidente", r"quando (?:foi|aconteceu|ocorreu|se)|(?:em )?que (?:m[eê]s|ano|[eé]poca|data)|qual (?:m[eê]s|ano|data)|h[aá] quanto tempo|m[eê]s e (?:o )?ano"),
    ("relato", "Contar o que aconteceu", r"o que aconteceu|como (?:foi|aconteceu)|me cont[ae]|conta pra mim|que tipo de acidente"),
    ("condicao", "Condição de saúde", r"diagn[oó]stic|autis|tdah|\btod\b|doen[cç]a|condi[cç][aã]o de sa[uú]de|defici[eê]ncia"),
    ("quem", "Para quem é o benefício", r"pra quem|para quem|[eé] (?:pra|para) voc[eê]|idade|quantos anos"),
    ("nome", "Nome do lead", r"(?:seu|qual o|qual [eé] o) nome|com quem (?:eu )?(?:falo|estou)|como (?:voc[eê] )?se chama|te chamar"),
)]
_CUMPRIMENTO = timedelta(minutes=20)


def pergunta_parada(lista: list[dict[str, Any]]) -> str | None:
    """Assunto da pergunta que a IA fez logo depois da última fala do lead (o follow-up, horas depois, não conta). None =
    a última fala é do lead."""
    ult = max((i for i, m in enumerate(lista) if m["autor"] == "lead"), default=-1)
    ia = [m for m in lista[ult + 1:] if m["autor"] == "ia"]
    if not ia:
        return None
    inicio = ia[0]["enviada_em"]
    fala = " ".join((m.get("fim") or m["texto"] or "") for m in ia if m["enviada_em"] - inicio <= _CUMPRIMENTO)
    perguntas = re.findall(r"[^.!?\n]*\?", fala)
    for texto in ([perguntas[-1]] if perguntas else []) + [fala]:
        for codigo, _nome, padrao in ASSUNTOS:
            if padrao.search(texto):
                return codigo
    return "outra" if perguntas else "sem_pergunta"


# 20/12 (dono): o que a auditoria das conversas achou. Um evento por erro confirmado e um por conversa lida (com o
# período lido e por que a conversa parou). Gravados por scripts/registrar_auditoria.py; gravidade 'info' no evento para
# não misturar com os erros do sistema (a gravidade do erro vai no detalhe).
TIPO_ERRO_AUDITADO = "erro_auditado"
TIPO_CONVERSA_AUDITADA = "conversa_auditada"
_SQL_AUDITORIA = """select e.id::text as id, e.tipo, e.id_lead::text as lead, e.id_escritorio::text as esc, e.detalhe,
                           e.resolvido_em is not null as resolvido
                      from agentesia_eventos e where e.tipo = any($1::text[]) and e.id_lead is not null"""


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
        self.erros: list[dict[str, Any]] = []                  # erros confirmados na auditoria (20/12)
        self.auditadas: dict[str, list[dict[str, Any]]] = {}   # lead -> [{de, ate, motivo, nota}] (conversas lidas)
        self.sem_retrato = True                                # guarda o 1º retrato logo depois da 1ª leitura
        self.versao = 0                                        # muda a cada leitura (o cache dos filtros depende dela)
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
                      "erros", "auditadas", "cotacao", "atualizado_em"):
            setattr(self, campo, getattr(nova, campo))
        self.versao += 1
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
        # meia-noite de BRASÍLIA: em UTC apagava o dia inteiro e relia só das 21h em diante (20/12)
        inicio_custo = (agora_banco.astimezone(_BRT) - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
        await self._ler_custo(pool, inicio_custo, agora_banco + timedelta(days=1))
        self.atualizado_em = agora_banco
        self.versao += 1
        return len(ids)

    async def _ler_fixos(self, pool: Any) -> None:
        from app.gestao.rotas_placar import TIPO_RESOLVIDO, TRAVAS_SQL, _agentes_por_produto, _cotacao
        self.escritorios = [dict(r) for r in await pool.fetch(
            """select e.id::text as id, e.nome,
                      exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id) as tem_agente
                 from agentesia_escritorios e order by lower(e.nome)""")]
        self.agentes = [dict(r) for r in await _agentes_por_produto(pool, None)]
        self.cotacao = await _cotacao(pool)
        self.travas = [dict(r) for r in await pool.fetch(
            """select e.tipo, e.id_escritorio::text as esc, e.id_lead::text as lead, e.criado_em as em
                 from agentesia_eventos e where e.criado_em >= now() - make_interval(days => $1) and """ + TRAVAS_SQL, DIAS_DEFEITOS)]
        self.resolvidos = {(r["lead"], r["codigo"]) for r in await pool.fetch(
            "select id_lead::text as lead, detalhe->>'codigo' as codigo from agentesia_eventos "
            "where tipo = $1 and id_lead is not null", TIPO_RESOLVIDO)}
        self.erros, self.auditadas = _auditoria(await pool.fetch(_SQL_AUDITORIA, [TIPO_ERRO_AUDITADO, TIPO_CONVERSA_AUDITADA]))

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
            if lead not in self.leads or lead not in por_lead:
                self.analise.pop(lead, None)

        def analisar() -> dict[str, dict[str, Any]]:
            return {lead: {**resumo_da_conversa(lista), "ocorrencias": ocorrencias_de_defeitos(lista),
                           "erros": erros_do_lead.get(lead, [])}
                    for lead, lista in por_lead.items() if lead in achados}
        # 20/12: comparar as perguntas da conversa custa CPU; numa thread, o painel segue respondendo as outras telas.
        self.analise.update(await asyncio.to_thread(analisar))

    async def _ler_custo(self, pool: Any, de: datetime, ate: datetime) -> None:
        escs = [e["id"] for e in self.escritorios]
        dia_de = de.astimezone(_BRT).date().isoformat()
        novo = {k: v for k, v in self.custo.items() if k[2] < dia_de}
        # por mês, para cada consulta ficar curta
        passo = de
        while passo < ate:
            prox = min(ate, passo + timedelta(days=31))
            for r in await pool.fetch(_SQL_CUSTO, escs, passo, prox):
                chave = (r["esc"], r["lead"], r["dia"])
                usd, tok = novo.get(chave, (0.0, 0))
                novo[chave] = (usd + float(r["usd"]), tok + int(r["tokens"]))
            passo = prox
        self.custo = novo                          # troca de uma vez: consulta que falha no meio não deixa buraco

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


def _data_brt(texto: Any) -> datetime | None:
    """'AAAA-MM-DD' ou 'AAAA-MM-DD HH:MM' (Brasília) ou ISO com fuso."""
    try:
        d = datetime.fromisoformat(str(texto).strip())
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=_BRT)


def _auditoria(linhas: list[Any]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    erros: list[dict[str, Any]] = []
    auditadas: dict[str, list[dict[str, Any]]] = {}
    for r in linhas:
        d = r["detalhe"]
        d = json.loads(d) if isinstance(d, str) else dict(d or {})
        if r["tipo"] == TIPO_CONVERSA_AUDITADA:
            de, ate = _data_brt(d.get("de")), _data_brt(d.get("ate"))
            if de and ate:                                   # "ate" é o último dia lido, inteiro
                auditadas.setdefault(r["lead"], []).append({"de": de, "ate": ate + timedelta(days=1),
                                                            "motivo": d.get("por_que_parou"), "nota": d.get("nota") or ""})
            continue
        em = _data_brt(d.get("quando"))
        if em and d.get("gravidade") in ("grave", "media", "leve"):
            erros.append({"id": r["id"], "lead": r["lead"], "esc": r["esc"], "em": em, "resolvido": bool(r["resolvido"]),
                          **{k: d.get(k) or "" for k in ("causa", "gravidade", "lead_disse", "ia_disse", "por_que",
                                                         "como_corrigir")}, "perdeu_lead": bool(d.get("perdeu_lead"))})
    erros.sort(key=lambda e: e["em"], reverse=True)
    return erros, auditadas


# ------------------------------------------------------------------ retrato guardado (20/12)
# Cada versão nova no ar zerava a base e o Placar ficava 3 a 4 min em "Preparando". Agora a base é guardada no banco
# (migração 034) de tempos em tempos; ao subir, o painel abre com ela na hora e relê só o que mexeu desde então.
RETRATO_VERSAO = 2          # 2: a pergunta em que o lead parou (20/12)
RETRATO_A_CADA_S = 1800.0
RETRATO_VALE = timedelta(hours=24)
_DATAS = {"criado_em", "assinado_em", "em_n2", "em_n3", "em_n4", "desq_em", "equipe_em", "prim_toque"}


def empacotar(b: "BasePlacar") -> bytes:
    def iso(v: Any) -> Any:
        return v.isoformat() if isinstance(v, datetime) else v
    dados = {"leads": [[iso(r[c]) for c in CAMPOS] for r in list(b.leads.values())],
             "analise": {k: {**a, "ia_em": [iso(x) for x in a["ia_em"]], "lead_em": [iso(x) for x in a["lead_em"]],
                             "resp_em": [iso(x) for x in a["resp_em"]],
                             "erros": [iso(x) for x in a["erros"]], "equipe_ult": iso(a["equipe_ult"]),
                             "ocorrencias": [[c, iso(em), t] for c, em, t in a["ocorrencias"]]} for k, a in list(b.analise.items())},
             "custo": [[*k, *v] for k, v in list(b.custo.items())],
             "antes_depois": [{k: iso(v) for k, v in x.items()} for x in b.antes_depois],
             "atualizado_em": iso(b.atualizado_em), "campos": list(CAMPOS)}
    return zlib.compress(json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode(), 6)


def desempacotar(bruto: bytes) -> "BasePlacar | None":
    d = json.loads(zlib.decompress(bruto))
    if d.get("campos") != list(CAMPOS):
        return None
    ler = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
    b = BasePlacar()
    for linha in d["leads"]:
        r = Linha({c: ler(v) if c in _DATAS else v for c, v in zip(CAMPOS, linha)})
        b.leads[r["id"]] = r
    b.analise = {k: {**a, "ia_em": [ler(x) for x in a["ia_em"]], "lead_em": [ler(x) for x in a["lead_em"]],
                     "resp_em": [ler(x) for x in a["resp_em"]],
                     "erros": [ler(x) for x in a["erros"]], "equipe_ult": ler(a["equipe_ult"]),
                     "ocorrencias": [(c, ler(em), t) for c, em, t in a["ocorrencias"]]} for k, a in d["analise"].items()}
    b.custo = {(e, lead, dia): (usd, tok) for e, lead, dia, usd, tok in d["custo"]}
    b.antes_depois = [{**x, "virada": ler(x["virada"])} for x in d["antes_depois"]]
    b.atualizado_em = ler(d["atualizado_em"])
    return b


async def guardar_retrato(pool: Any, b: "BasePlacar") -> None:
    if not b.pronto:
        return
    bruto = await asyncio.to_thread(empacotar, b)
    await pool.execute("""insert into agentesia_placar_retrato (chave, versao, dados, atualizado_em) values ('base', $1, $2, now())
                          on conflict (chave) do update set versao = excluded.versao, dados = excluded.dados, atualizado_em = now()""",
                       RETRATO_VERSAO, bruto)


async def abrir_retrato(pool: Any, b: "BasePlacar") -> bool:
    """Põe na base o retrato guardado (se for desta versão e tiver menos de 24 h) e relê o que mexeu desde ele."""
    bruto = await pool.fetchval("select dados from agentesia_placar_retrato where chave = 'base' and versao = $1 "
                                "and atualizado_em > now() - $2::interval", RETRATO_VERSAO, RETRATO_VALE)
    nova = await asyncio.to_thread(desempacotar, bytes(bruto)) if bruto else None
    if nova is None or not nova.leads:
        return False
    nova.pronto = True
    await nova.atualizar(pool)
    for campo in ("leads", "analise", "custo", "travas", "resolvidos", "escritorios", "agentes", "antes_depois", "erros",
                  "auditadas", "cotacao", "atualizado_em"):
        setattr(b, campo, getattr(nova, campo))
    b.versao += 1
    b.pronto = True
    b.carga_total_em = time.monotonic() - RECARGA_TOTAL_S + 900      # relê tudo em 15 min, sem pressa, com a tela no ar
    return True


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


async def reler(pool: Any, *ids: str) -> None:
    """Relê estes leads agora (depois de conferir um contrato): o número muda na hora, sem esperar a próxima leitura."""
    if not _BASE.pronto:
        return
    try:
        await _BASE._ler_leads(pool, list(ids), await pool.fetchval("select now()"))
        _BASE.versao += 1
        from app.gestao import rotas_placar
        rotas_placar._CACHE.clear()
    except Exception:  # noqa: BLE001 - a leitura de cada minuto pega
        log.warning("placar: falha ao reler o lead", exc_info=True)


def iniciar(pool: Any) -> None:
    """Liga o laço de fundo (uma vez por processo): carga completa, depois só o que mexeu a cada INTERVALO_S."""
    global _LACO
    if _LACO is not None and not _LACO.done():
        return

    async def laco() -> None:
        guardado_em = time.monotonic()
        try:
            async with _TRAVA:
                t = time.monotonic()
                if not _BASE.pronto and await abrir_retrato(pool, _BASE):
                    log.info("placar: base aberta do retrato (%d leads) em %.1f s", len(_BASE.leads), time.monotonic() - t)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - sem retrato (ou sem a migração 034), lê tudo como antes
            log.warning("placar: não deu para abrir o retrato guardado", exc_info=True)
        while True:
            t = time.monotonic()
            try:
                async with _TRAVA:
                    if not _BASE.pronto or time.monotonic() - _BASE.carga_total_em >= RECARGA_TOTAL_S:
                        await _BASE.carregar(pool)
                        await _BASE.atualizar(pool)      # o que mexeu (ou foi conferido) durante a leitura
                        log.info("placar: base carregada (%d leads) em %.1f s", len(_BASE.leads), time.monotonic() - t)
                    else:
                        n = await _BASE.atualizar(pool)
                        if n:
                            log.info("placar: %d leads relidos em %.1f s", n, time.monotonic() - t)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - tenta de novo no próximo ciclo; a tela segue com a base anterior
                log.warning("placar: falha ao ler a base", exc_info=True)
            try:
                from app.gestao import rotas_placar
                await rotas_placar.precalcular(_BASE)
                if _BASE.pronto and (time.monotonic() - guardado_em >= RETRATO_A_CADA_S or _BASE.sem_retrato):
                    _BASE.sem_retrato = False
                    guardado_em = time.monotonic()
                    await guardar_retrato(pool, _BASE)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a tela calcula na hora; o próximo ciclo tenta de novo
                log.warning("placar: falha ao pré-calcular ou guardar o retrato", exc_info=True)
            await asyncio.sleep(INTERVALO_S)

    _LACO = asyncio.get_running_loop().create_task(laco())
