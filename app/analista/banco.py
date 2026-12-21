"""Leitura do analista no Postgres (Supabase).

Pool pequeno e próprio (AGENTESIA_ANALISTA_CONEXOES, padrão 2): uma carga de perguntas nunca toma as conexões do
atendimento. Toda leitura vai numa transação READ ONLY (nada de SET de sessão no pooler, que já deixou o app em só
leitura por 20 min em 09/12). Escritas: o custo da pergunta (app.cobranca.gravar_chamadas) e o id da Helena no contato
que ainda não tinha (_vincular, a mesma regra de app.acoes).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from typing import Any

import asyncpg

from app import cobranca
from app.analista.servico import Contexto
from app.banco.postgres import _reset_do_pool, chave_telefone, token_helena
from app.modelo import Chamada

log = logging.getLogger("agentesia.analista")
LIMITE_DE_MENSAGENS = 3000      # as mais recentes; acima disso o texto já seria cortado pelo tamanho


async def _telefone_na_helena(token: str, id_contato: str) -> str | None:
    """Telefone do contato no cadastro da Helena (core/v1/contact/{id}), já normalizado como o banco grava."""
    import httpx
    from app.canal.helena import normalizar_telefone
    base = os.environ.get("AGENTESIA_HELENA_URL", "https://api.helena.run").rstrip("/")
    async with httpx.AsyncClient(timeout=8) as cliente:
        r = await cliente.get(f"{base}/core/v1/contact/{id_contato}", headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        return None
    dados = r.json() or {}
    for campo in ("phonenumber", "phoneNumber", "phone"):
        if numero := normalizar_telefone(dados.get(campo)):
            return numero
    return None


def _uuid(valor: str | None) -> str | None:
    try:
        return str(uuid.UUID(str(valor))) if valor else None
    except ValueError:
        return None


async def abrir_pool(url: str) -> asyncpg.Pool:
    maximo = max(1, int(os.environ.get("AGENTESIA_ANALISTA_CONEXOES", "2") or 2))
    return await asyncpg.create_pool(url, min_size=0, max_size=maximo, statement_cache_size=0,
                                     max_inactive_connection_lifetime=300, timeout=10, command_timeout=15,
                                     reset=_reset_do_pool())


async def fechar_pool(pool: Any) -> None:
    """Fecha com prazo (como RepositorioPostgres.fechar): conexão que não fecha em 5 s é cortada."""
    try:
        await asyncio.wait_for(pool.close(), 5)
    except asyncio.TimeoutError:
        pool.terminate()


class LeitorPostgres:
    def __init__(self, pool: Any) -> None:
        self.pool = pool
        self._historico: bool | None = None          # a tabela da 025 existe?
        self._historico_ate = 0.0
        self._avaliacao: bool | None = None          # a coluna da 027 existe?
        self._avaliacao_ate = 0.0
        self._vinculados: set[tuple[str, str]] = set()      # (conta, contato da Helena) já achados no banco
        self._sem_vinculo: dict[tuple[str, str], float] = {}  # não achados: não pergunta à Helena de novo por 5 min

    async def _vincular(self, id_conta: str | None, id_contato_helena: str) -> None:
        """Contato sem o id da Helena gravado (os migrados do n8n e os criados pelo telefone: 25 mil de 27 mil leads com
        IA em 16/12) não era achado e o lead com IA aparecia como "sem IA ativa". Pergunta à Helena o telefone desse
        contato, acha o contato do escritório pelo número (exato ou sem o nono dígito) e grava o id nele."""
        chave = (str(id_conta), str(id_contato_helena))
        if not id_conta or not id_contato_helena or chave in self._vinculados \
                or self._sem_vinculo.get(chave, 0) > time.monotonic():
            return
        try:
            async with self.pool.acquire() as conexao:
                async with conexao.transaction(readonly=True):
                    if await self._dono(conexao, id_conta, str(id_contato_helena)) is not None:
                        self._vinculados.add(chave)
                        return
                    escritorios = [l["id"] for l in await conexao.fetch(
                        "select id::text as id from agentesia_escritorios where id_conta_helena = $1::uuid", id_conta)]
            for id_escritorio in escritorios:
                token = await token_helena(self.pool, id_escritorio)
                telefone = await _telefone_na_helena(token, str(id_contato_helena)) if token else None
                if not telefone:
                    continue
                gravado = await self.pool.fetchval(
                    """update agentesia_contatos set id_contato_helena = $3, atualizado_em = now()
                       where id = (select c.id from agentesia_contatos c
                                   where c.id_escritorio = $1::uuid and c.id_contato_helena is null
                                     and (c.telefone_normalizado = $2 or ($4::text is not null and c.telefone_chave = $4))
                                   order by (c.telefone_normalizado = $2) desc,
                                            exists(select 1 from agentesia_leads l where l.id_contato = c.id) desc
                                   limit 1)
                         and not exists (select 1 from agentesia_contatos x
                                         where x.id_escritorio = $1::uuid and x.id_contato_helena = $3)
                       returning id""", id_escritorio, telefone, str(id_contato_helena), chave_telefone(telefone))
                if gravado:
                    log.info("contato %s ligado ao id da Helena pelo telefone", gravado)
                    self._vinculados.add(chave)
                    return
        except Exception:  # noqa: BLE001 - sem o vínculo, segue como antes (contato não achado)
            log.exception("não ligou o contato da Helena ao do banco")
        self._sem_vinculo[chave] = time.monotonic() + 300

    async def ler(self, *, id_conta: str, id_contato: str, id_atendimento: str | None) -> Contexto | None:
        id_conta = _uuid(id_conta)
        if not id_conta:
            return None
        await self._vincular(id_conta, str(id_contato))
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                return await self._ler(conexao, id_conta, str(id_contato), id_atendimento)

    @staticmethod
    async def _dono(conexao: Any, id_conta: str, id_contato_helena: str) -> Any:
        """O contato da Helena dentro do escritório desta conta (nunca o de outro escritório)."""
        return await conexao.fetchrow(
            """select e.id::text as id_escritorio, c.id::text as id_contato
               from agentesia_escritorios e
               join agentesia_contatos c on c.id_escritorio = e.id
               where e.id_conta_helena = $1::uuid and c.id_contato_helena = $2
               limit 1""", id_conta, id_contato_helena)

    async def _ler(self, conexao: Any, id_conta: str, id_contato_helena: str,
                   id_atendimento: str | None) -> Contexto | None:
        dono = await self._dono(conexao, id_conta, id_contato_helena)
        if dono is None:
            return None
        leads = [dict(l) for l in await conexao.fetch(
            """select l.id::text as id, l.id_canal::text as id_canal, l.id_sessao_helena, l.estado,
                      l.motivo_estado as motivo, a.nome as agente, a.produto, et.codigo as etapa
               from agentesia_leads l
               left join agentesia_agentes a on a.id = l.id_agente
               left join agentesia_agente_etapas et on et.id = l.id_etapa
               where l.id_contato = $1::uuid and l.id_escritorio = $2::uuid
               order by coalesce(l.ultima_mensagem_lead_em, l.criado_em) desc""",
            dono["id_contato"], dono["id_escritorio"])]
        if not leads:       # contato do escritório que nunca passou pela IA: a resposta é "lead sem IA"
            return Contexto(id_escritorio=dono["id_escritorio"], id_lead=None, id_contato=dono["id_contato"])
        # O atendimento aberto diz o canal (como o n8n, que só juntava sessões do mesmo canal); sem ele, todos.
        aberto = next((l for l in leads if id_atendimento and l.get("id_sessao_helena") == id_atendimento), None)
        if aberto is not None:
            leads = [l for l in leads if l["id_canal"] == aberto["id_canal"]]
        principal = aberto or leads[0]
        ids = [l["id"] for l in leads]
        mensagens = [dict(m) for m in await conexao.fetch(
            """select * from (
                 select autor, tipo, texto, texto_extraido, enviada_em, registrada_em, id
                 from agentesia_mensagens
                 where id_lead = any($1::uuid[]) and autor <> 'sistema'
                 order by enviada_em desc, registrada_em desc, id desc
                 limit $2) recentes
               order by enviada_em, registrada_em, id""", ids, LIMITE_DE_MENSAGENS)]
        resumo = await conexao.fetchval("select resumo from agentesia_lead_resumo where id_lead = $1::uuid",
                                        principal["id"])
        fatos = [dict(f) for f in await conexao.fetch(
            """select chave, valor, trecho from agentesia_lead_fatos
               where id_lead = $1::uuid and substituido_em is null
               order by criado_em""", principal["id"])]
        for f in fatos:
            if isinstance(f.get("valor"), str):
                try:
                    f["valor"] = json.loads(f["valor"])
                except ValueError:
                    pass
        situacao = [{k: l.get(k) for k in ("agente", "produto", "etapa", "estado", "motivo")} for l in leads]
        return Contexto(id_escritorio=dono["id_escritorio"], id_lead=principal["id"], id_contato=dono["id_contato"],
                        situacao=situacao,
                        resumo=resumo, fatos=fatos, mensagens=mensagens)

    async def token_helena(self, id_escritorio: str) -> str | None:
        """Token da Helena do escritório (só para ler a conversa do lead antigo, sem mensagem no banco)."""
        from app.banco.postgres import token_helena
        async with self.pool.acquire() as conexao:
            return await token_helena(conexao, id_escritorio)

    async def bloqueado(self, id_escritorio: str) -> bool:
        return await cobranca.bloqueado(self.pool, id_escritorio)

    async def gravar_chamadas(self, *, id_escritorio: str, id_lead: str | None, chamadas: list[Chamada]) -> None:
        await cobranca.gravar_chamadas(self.pool, id_escritorio=id_escritorio, chamadas=chamadas, id_lead=id_lead)

    async def gravar_pergunta(self, *, contexto: Contexto, id_atendimento: str | None, pergunta: str, resposta: str,
                              chamadas: list[Chamada]) -> str | None:
        """Guarda a pergunta e a resposta (migração 025) e devolve o id (a tela usa para a nota 👍/👎). Sem a tabela,
        avisa uma vez no log e segue."""
        if not contexto.id_contato or not await self._tem_historico():
            return None
        id_pergunta = await self.pool.fetchval(
            """insert into agentesia_analista_perguntas (id_escritorio, id_contato, id_lead, id_atendimento, pergunta,
                                                          resposta, modelo, tokens, custo_usd, duracao_ms)
               values ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8, $9, $10) returning id::text""",
            contexto.id_escritorio, contexto.id_contato, contexto.id_lead, id_atendimento, pergunta, resposta,
            next((c.modelo for c in chamadas if c.sucesso), chamadas[0].modelo if chamadas else None),
            sum((c.tokens_entrada or 0) + (c.tokens_saida or 0) + (c.tokens_cache or 0) for c in chamadas),
            sum(c.custo_usd or 0 for c in chamadas), sum(c.duracao_ms or 0 for c in chamadas) or None)
        return id_pergunta

    async def avaliar(self, *, id_conta: str, id_contato: str, id_pergunta: str, nota: int | None) -> bool:
        """Nota da equipe (1 útil, -1 não útil, None tira) na pergunta, só se ela é deste contato desta conta (027)."""
        id_conta, id_pergunta = _uuid(id_conta), _uuid(id_pergunta)
        if not id_conta or not id_pergunta or not await self._tem_avaliacao():
            return False
        await self._vincular(id_conta, str(id_contato))
        async with self.pool.acquire() as conexao:
            dono = await self._dono(conexao, id_conta, str(id_contato))
            if dono is None:
                return False
            feito = await conexao.execute(
                """update agentesia_analista_perguntas set avaliacao = $1::smallint, avaliado_em = case when $1::smallint is null then null else now() end
                   where id = $2::uuid and id_contato = $3::uuid and id_escritorio = $4::uuid""",
                nota, id_pergunta, dono["id_contato"], dono["id_escritorio"])
        return feito.endswith(" 1")

    async def _tem_avaliacao(self) -> bool:
        """A coluna da 027 existe? Guardado depois da 1ª resposta positiva; sem ela, confere de novo a cada 5 min."""
        agora = time.monotonic()
        if self._avaliacao is True or (self._avaliacao is False and agora < self._avaliacao_ate):
            return bool(self._avaliacao)
        tem = bool(await self.pool.fetchval(
            """select exists(select 1 from information_schema.columns where table_schema = 'public'
                             and table_name = 'agentesia_analista_perguntas' and column_name = 'avaliacao')"""))
        if not tem:
            log.warning("analista: sem a migração 027 (avaliacao): nota 👍/👎 desligada")
            self._avaliacao_ate = agora + 300
        self._avaliacao = tem
        return tem

    async def historico(self, *, id_conta: str, id_contato: str, limite: int) -> list[dict[str, Any]] | None:
        id_conta = _uuid(id_conta)
        if not id_conta or not await self._tem_historico():
            return None
        # antes de pegar a conexão: conferir a coluna usa outra conexão do pool (com 1 só, travava)
        nota = "avaliacao" if await self._tem_avaliacao() else "null::smallint as avaliacao"
        await self._vincular(id_conta, str(id_contato))
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                dono = await self._dono(conexao, id_conta, str(id_contato))
                if dono is None:
                    return None
                linhas = await conexao.fetch(
                    f"""select * from (
                         select id::text as id, pergunta, resposta, criado_em, duracao_ms, {nota} from agentesia_analista_perguntas
                         where id_contato = $1::uuid and id_escritorio = $2::uuid
                         order by criado_em desc limit $3) recentes
                       order by criado_em""", dono["id_contato"], dono["id_escritorio"], int(limite))
        return [dict(l) for l in linhas]

    async def plano_liberado(self, *, id_escritorio: str | None = None, id_conta: str | None = None) -> bool:
        """O plano da carteira é o Ouro ou um de ordem maior (Diamante)? Sem plano ou conta desconhecida: não."""
        from app.analista.servico import PLANO_MINIMO
        id_conta = _uuid(id_conta) if id_conta else None
        if not id_escritorio and not id_conta:
            return False
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                return bool(await conexao.fetchval(
                    # Sem o plano de código PLANO_MINIMO no catálogo (renomeado ou apagado), a régua é a ordem padrão do
                    # Ouro (40), para o Diamante não perder o acesso calado (revisão de 16/12).
                    """select coalesce(p.ordem >= coalesce((select m.ordem from agentesia_planos m where m.codigo = $3), 40), false)
                       from agentesia_escritorios e
                       join agentesia_carteiras c on c.id_escritorio = e.id
                       join agentesia_planos p on p.id = c.id_plano
                       where e.situacao = 'ativo'          -- conta desabilitada ou cancelada: fechado (21/12)
                         and (($1::uuid is not null and e.id = $1::uuid) or ($2::uuid is not null and e.id_conta_helena = $2::uuid))
                       limit 1""", id_escritorio, id_conta, PLANO_MINIMO))

    async def planos(self, *, id_conta: str) -> dict[str, Any]:
        """Para o cartão do plano: o plano atual da conta e os que liberam o analista (nome e selo/emoji do catálogo)."""
        from app.analista.servico import PLANO_MINIMO
        id_conta = _uuid(id_conta)
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                atual = await conexao.fetchrow(
                    """select p.nome, p.selo from agentesia_escritorios e
                       join agentesia_carteiras c on c.id_escritorio = e.id join agentesia_planos p on p.id = c.id_plano
                       where e.id_conta_helena = $1::uuid limit 1""", id_conta) if id_conta else None
                liberam = await conexao.fetch(
                    """select nome, selo from agentesia_planos
                       where ativo and ordem >= coalesce((select ordem from agentesia_planos where codigo = $1), 40) order by ordem""",
                    PLANO_MINIMO)
        return {"atual": dict(atual) if atual else None, "liberam": [dict(p) for p in liberam]}

    async def tem_ia(self, *, id_conta: str, id_contato: str, id_atendimento: str | None = None) -> bool | None:
        """O contato tem lead com agente de IA? None: contato que não está no LawChat (nunca passou pela IA). Mesma regra
        de `ler` (revisão de 16/12): com o atendimento aberto achado, só o canal dele conta."""
        id_conta = _uuid(id_conta)
        if not id_conta:
            return None
        await self._vincular(id_conta, str(id_contato))
        async with self.pool.acquire() as conexao:
            async with conexao.transaction(readonly=True):
                dono = await self._dono(conexao, id_conta, str(id_contato))
                if dono is None:
                    return None
                return bool(await conexao.fetchval(
                    """with aberto as (select id_canal from agentesia_leads
                                       where id_contato = $1::uuid and id_escritorio = $2::uuid
                                         and $3::text is not null and id_sessao_helena = $3 limit 1)
                       select exists(select 1 from agentesia_leads l
                                     where l.id_contato = $1::uuid and l.id_escritorio = $2::uuid and l.id_agente is not null
                                       and (not exists (select 1 from aberto) or l.id_canal = (select id_canal from aberto)))""",
                    dono["id_contato"], dono["id_escritorio"], id_atendimento))

    async def _tem_historico(self) -> bool:
        """A tabela da 025 existe? Guardado depois da 1ª resposta positiva; sem ela, confere de novo a cada 5 min."""
        agora = time.monotonic()
        if self._historico is True or (self._historico is False and agora < self._historico_ate):
            return bool(self._historico)
        tem = bool(await self.pool.fetchval("select to_regclass('public.agentesia_analista_perguntas') is not null"))
        if not tem:
            log.warning("analista: sem a migração 025 (agentesia_analista_perguntas): histórico desligado")
            self._historico_ate = agora + 300
        self._historico = tem
        return tem
