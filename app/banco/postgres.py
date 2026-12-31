"""Repositório no Postgres (Supabase), nas tabelas agentesia_*.

Só lê e grava tabelas que começam com agentesia_. Toda consulta usa parâmetros;
nenhum valor é colado no texto do SQL.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.banco.tipos import MOTIVO_ARQUIVADO, Agente, Canal, Escritorio, Etapa, Lead, Mensagem  # noqa: F401
from app.modelo import Chamada

_CAMPOS_DO_LEAD = {
    "id_agente", "id_etapa", "estado", "motivo_estado", "pausado_ate", "id_sessao_helena",
    "ultima_mensagem_lead_em", "ultima_resposta_ia_em",
}


def _jsonb(valor: Any) -> str:
    """JSON para coluna jsonb com o Unicode conferido (teste real de 30/11: caractere de controle vindo do modelo fez o
    Postgres recusar o turno, UntranslatableCharacterError, e a IA não respondeu)."""
    from app.modelo import saneado
    return json.dumps(saneado(json.loads(json.dumps(valor, ensure_ascii=False, default=str))), ensure_ascii=False)


def _json(valor: Any) -> dict[str, Any]:
    if valor is None:
        return {}
    return json.loads(valor) if isinstance(valor, str) else dict(valor)


def _texto(valor: Any) -> str | None:
    return None if valor is None else str(valor)


def contrato_pela_etapa(etapa: str | None) -> str:
    """Situação do contrato quando não há contrato gerado no sistema: a etapa do lead decide (regra do n8n)."""
    if etapa in ("contratoassinado", "contrato_assinado"):
        return "consta como JÁ ASSINADO."
    if etapa == "assinatura":
        return "já foi gerado e enviado ao lead. Ainda não consta a assinatura."
    return "ainda não foi gerado."


# Marco em agentesia_eventos (tipo) gravado quando outro produto assume o número do lead (app/gestao/produtos.py,
# _adotar_leads_do_numero): o que a IA lê da conversa (historico, a ficha antiga, a suspeita) começa depois dele.
MARCO_MEMORIA_ZERADA = "memoria_zerada"
# Desde quando a IA lê a conversa do lead $1 (sem marco: desde sempre).
_DESDE_O_MARCO = """coalesce((select max(z.criado_em) from agentesia_eventos z
                              where z.id_lead = $1::uuid and z.tipo = 'memoria_zerada'), '-infinity'::timestamptz)"""

# Mensagens fora da janela do histórico (mesmo filtro e ordem de historico()) depois da marca da ficha.
# $1 lead, $2 janela, $3 limite, $4 corte de cada texto, $5 autores que entram. O corte ($3) vem nas duas consultas
# abaixo: do começo (resumo, a ficha anda em ordem) ou do fim (prompt, as antigas mais perto da janela).
_ANTIGAS_SEM_RESUMO_BASE = """
    with marca as (
      select m.enviada_em, m.registrada_em, m.id
      from agentesia_lead_resumo r join agentesia_mensagens m on m.id = r.ate_id_mensagem
      where r.id_lead = $1::uuid
    ), conversa as (
      select m.id, m.autor, coalesce(nullif(btrim(m.texto_extraido), ''), btrim(m.texto)) as texto,
             m.enviada_em, m.registrada_em,
             row_number() over (order by m.enviada_em desc, m.registrada_em desc, m.id desc) as de_tras
      from agentesia_mensagens m
      where m.id_lead = $1::uuid and not (m.autor = 'lead' and m.id_turno is null)
        and m.registrada_em > """ + _DESDE_O_MARCO + """
    )
    select c.id, c.autor, left(c.texto, $4) as texto, c.enviada_em, c.registrada_em, count(*) over () as pendentes
    from conversa c
    where c.de_tras > $2 and c.autor = any($5::text[]) and coalesce(c.texto, '') <> ''
      and (not exists (select 1 from marca)
           or (c.enviada_em, c.registrada_em, c.id) > (select enviada_em, registrada_em, id from marca))"""
_ANTIGAS_SEM_RESUMO = _ANTIGAS_SEM_RESUMO_BASE + """
    order by c.enviada_em, c.registrada_em, c.id
    limit $3"""
# Para o prompt: as últimas N antigas (as mais perto da janela), devolvidas da mais antiga para a mais nova.
_ANTIGAS_RECENTES_SEM_RESUMO = "select * from (" + _ANTIGAS_SEM_RESUMO_BASE + """
    order by c.enviada_em desc, c.registrada_em desc, c.id desc
    limit $3) t
    order by t.enviada_em, t.registrada_em, t.id"""


async def token_helena(conexao: Any, id_escritorio: Any) -> str | None:
    """Token da Helena do escritório: a integração cadastrada no painel e, como reserva, a coluna antiga.

    Fonte única para o envio do turno, o Executor da fila e o follow-up (nunca um token global do .env)."""
    try:
        return await conexao.fetchval(
            """select s.decrypted_secret
               from agentesia_escritorios e
               left join agentesia_integracoes i on i.id_escritorio = e.id and i.tipo = 'helena'
               join vault.decrypted_secrets s on s.id = coalesce(i.id_segredo_vault, e.id_segredo_helena)
               where e.id = $1::uuid
               limit 1""", str(id_escritorio))
    except (asyncpg.DataError, ValueError):
        return None


# A resposta da IA ganha do eco do próprio envio: se o MESSAGE_SENT (origem API) chegou antes e gravou o mesmo id
# como 'automacao', a linha passa a ser da IA, com o turno (sem isso, a boas-vindas sairia de novo no turno seguinte).
_GRAVAR_MENSAGEM_DA_IA = """insert into agentesia_mensagens (id_escritorio, id_lead, id_turno, id_externo, autor, tipo, texto,
                                                 texto_extraido, url_midia, enviada_em, situacao_envio, erro)
               values ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8, $9, $10, $11, $12)
               on conflict (id_escritorio, id_externo) where id_externo is not null do update
                 set autor = 'ia', id_turno = excluded.id_turno, situacao_envio = excluded.situacao_envio,
                     erro = excluded.erro, texto = coalesce(excluded.texto, agentesia_mensagens.texto),
                     texto_extraido = coalesce(excluded.texto_extraido, agentesia_mensagens.texto_extraido)
                 where agentesia_mensagens.autor = 'automacao'
               returning id"""


# Colunas e tabelas sem as quais o atendimento não funciona (migrações 001 e 002). Faltou: o servidor não sobe.
ESQUEMA_ESSENCIAL = {
    "agentesia_leads": ("responder_apos", "processando_ate"),
    "agentesia_acoes": ("chave_unica", "proxima_em"),
    "agentesia_followups": ("agendado_para",),
    "agentesia_eventos_recebidos": ("id_externo",),
    "agentesia_turnos": ("concluido_em",),
}


def chave_telefone(telefone: str | None) -> str | None:
    """Mesma conta da coluna gerada agentesia_contatos.telefone_chave (migração 006): 55 + DDD + 8 últimos dígitos."""
    import re
    if not telefone or not re.fullmatch(r"55\d{10,11}", telefone):
        return None
    return telefone[:4] + telefone[-8:]


def _segundos_do_env(nome: str, padrao: float) -> float:
    import os
    try:
        return max(1.0, float(os.environ.get(nome, padrao)))
    except ValueError:
        return padrao


async def _sem_reset(_conexao: Any) -> None:
    """Devolução da conexão ao pool sem a consulta de reset (veja _reset_do_pool)."""


def _reset_do_pool() -> Any:
    """Por padrão o asyncpg roda, a cada conexão devolvida ao pool, `SELECT pg_advisory_unlock_all(); CLOSE ALL;
    UNLISTEN *; RESET ALL` — mais uma ida e volta ao banco por consulta (pool.fetch* = consulta + reset). Com o pooler
    do Supabase em modo transação esse estado de sessão nem existe entre transações, e o código só usa estado local da
    transação (set_config(..., true), pg_advisory_xact_lock). Sem a consulta, cada pool.fetch* é uma ida só; uma
    transação aberta esquecida continua sendo desfeita (ROLLBACK) pelo próprio asyncpg. AGENTESIA_BANCO_RESET=1 volta
    ao reset completo."""
    import os
    return None if os.environ.get("AGENTESIA_BANCO_RESET", "").strip() == "1" else _sem_reset


class BancoOcupado(TimeoutError):
    """Nenhuma conexão do pool ficou livre dentro do prazo (AGENTESIA_BANCO_ESPERA_S). Nome próprio: a tela
    Execuções/Erros classifica como erro de banco ("banco ocupado"), e não como timeout da IA ou da plataforma."""


# Monotônico da última consulta que voltou sem erro (qualquer conexão do pool). O /saude lê daqui, sem ir ao banco:
# com o pool cheio de turnos, o "select 1" do /saude esperava conexão, estourava o prazo do HEALTHCHECK e o provedor
# reiniciava o container no meio dos atendimentos.
ULTIMA_CONSULTA_OK: list[float] = [0.0]


def _marcar_consulta(registro: Any) -> None:
    if getattr(registro, "exception", None) is None:
        import time
        ULTIMA_CONSULTA_OK[0] = time.monotonic()


def segundos_desde_a_ultima_consulta_ok() -> float | None:
    import time
    return None if not ULTIMA_CONSULTA_OK[0] else time.monotonic() - ULTIMA_CONSULTA_OK[0]


class PoolComPrazo(asyncpg.Pool):
    """Pool do asyncpg com prazo na espera por conexão: `pool.fetch*`/`execute` e `acquire()` sem timeout esperavam
    para sempre com o pool cheio. Passou do prazo: BancoOcupado (o turno fecha como erro de banco, com evento)."""

    prazo_s: float = 5.0

    async def _acquire(self, timeout):  # type: ignore[override]
        prazo = self.prazo_s if timeout is None else timeout
        try:
            return await super()._acquire(prazo)
        except asyncio.TimeoutError as erro:
            if isinstance(erro, BancoOcupado):
                raise
            raise BancoOcupado(f"nenhuma conexão livre no banco em {prazo:.0f} s "
                               f"(pool de {self.get_max_size()})") from erro


async def _ao_abrir_conexao(conexao: Any) -> None:
    """Cada conexão nova do pool conta as idas ao banco do turno em andamento (app/tempos.py, resposta["tempos"]) e
    marca a última consulta bem-sucedida (o /saude responde sem ir ao banco)."""
    from app import tempos
    conexao.add_query_logger(tempos.contar_ida)
    conexao.add_query_logger(_marcar_consulta)


def _inteiro_do_env(nome: str, padrao: int, minimo: int = 1) -> int:
    import os
    try:
        return max(minimo, int(os.environ.get(nome, padrao)))
    except ValueError:
        return padrao


def conexoes_do_env(padrao: int = 10) -> int:
    """Tamanho do pool: AGENTESIA_BANCO_CONEXOES (padrão 10)."""
    return _inteiro_do_env("AGENTESIA_BANCO_CONEXOES", padrao)


def _cache_config_s() -> float:
    """AGENTESIA_CACHE_CONFIG_S (padrão 30; 0 desliga): quanto tempo a IA guarda em memória o escritório da conta, o
    canal do número, o agente do canal e o token da Helena (lidos a cada webhook e a cada turno)."""
    import os
    try:
        return max(0.0, float(os.environ.get("AGENTESIA_CACHE_CONFIG_S", "30")))
    except ValueError:
        return 30.0


class _CacheDaConfig:
    """Cache curto da configuração lida a cada webhook/turno. Usa o app/gestao/cache_curto.py: no mesmo processo, qualquer
    escrita no painel (/api/) apaga tudo; em processos separados (app "painel" e app "ia"), a mudança vale em até
    AGENTESIA_CACHE_CONFIG_S. None (não achou) não fica guardado: um canal recém-cadastrado vale na hora."""

    def __init__(self) -> None:
        from app.gestao.cache_curto import CacheCurto
        self._cache = CacheCurto(_cache_config_s(), maximo=2000)

    async def obter(self, chave: Any, ler: Any) -> Any:
        if self._cache.segundos <= 0:
            return await ler()
        async def calcular() -> Any:
            valor = await ler()
            if valor is None:
                raise _NaoGuardar()
            return valor
        try:
            return await self._cache.obter(chave, calcular)
        except _NaoGuardar:
            return None


class _NaoGuardar(Exception):
    pass


_CACHE_CONFIG = {nome: _CacheDaConfig() for nome in
                 ("escritorio_por_conta", "canal_por_numero", "agente_do_canal", "token_helena")}


def limpar_cache_da_config() -> None:
    for cache in _CACHE_CONFIG.values():
        cache._cache.limpar()


def _copia(valor: Any) -> Any:
    """Cópia do que está no cache: quem recebe pode mexer (config é dict) sem mudar o guardado."""
    import copy
    return copy.deepcopy(valor) if valor is not None else None


class RepositorioPostgres:
    def __init__(self, pool: asyncpg.Pool, midia_pendente: bool = False, telefone_chave: bool = False) -> None:
        self._pool = pool
        self._midia_pendente = midia_pendente        # a coluna da migração 005 existe?
        self._telefone_chave = telefone_chave        # a coluna da migração 006 existe?

    @classmethod
    async def conectar(cls, url: str, max_conexoes: int = 10, conferir: bool = False) -> "RepositorioPostgres":
        """statement_cache_size=0: necessário com o pooler do Supabase (modo transação). Três prazos:
          - AGENTESIA_BANCO_ESPERA_S (padrão 5): espera por uma conexão LIVRE do pool (PoolComPrazo); passou, BancoOcupado;
          - AGENTESIA_BANCO_TIMEOUT_S (padrão 10): abrir uma conexão nova com o banco (`timeout` do connect);
          - AGENTESIA_BANCO_COMANDO_S (padrão 15): uma consulta pendurada (pooler que não fecha o TCP).
        Tamanho: `max_conexoes` (AGENTESIA_BANCO_CONEXOES, padrão 10); mínimo aberto AGENTESIA_BANCO_CONEXOES_MIN
        (padrão 4, nunca acima do máximo: a 1ª consulta do turno não paga a abertura de conexão); conexão parada há
        mais de AGENTESIA_BANCO_OCIOSA_S (padrão 600) fecha. conferir=True confere as migrações essenciais e falha na
        hora se faltar alguma."""
        max_conexoes = max(1, int(max_conexoes))
        pool = PoolComPrazo(url, min_size=min(max_conexoes, _inteiro_do_env("AGENTESIA_BANCO_CONEXOES_MIN", 4, 0)),
                            max_size=max_conexoes, max_queries=50000,
                            max_inactive_connection_lifetime=_segundos_do_env("AGENTESIA_BANCO_OCIOSA_S", 600),
                            connect=None, setup=None, init=_ao_abrir_conexao, reset=_reset_do_pool(), loop=None,
                            connection_class=asyncpg.Connection, record_class=asyncpg.Record,
                            statement_cache_size=0,
                            timeout=_segundos_do_env("AGENTESIA_BANCO_TIMEOUT_S", 10),
                            command_timeout=_segundos_do_env("AGENTESIA_BANCO_COMANDO_S", 15))
        pool.prazo_s = _segundos_do_env("AGENTESIA_BANCO_ESPERA_S", 5)
        await pool
        repo = cls(pool)
        try:
            repo._midia_pendente = await repo._tem_coluna("agentesia_mensagens", "midia_pendente_desde")
            repo._telefone_chave = await repo._tem_coluna("agentesia_contatos", "telefone_chave")
            if conferir:
                await repo.conferir_esquema()
        except BaseException:
            await repo.fechar()
            raise
        return repo

    async def _tem_coluna(self, tabela: str, coluna: str) -> bool:
        return bool(await self._pool.fetchval(
            """select exists(select 1 from information_schema.columns
                             where table_schema = 'public' and table_name = $1 and column_name = $2)""", tabela, coluna))

    async def conferir_esquema(self) -> None:
        """Falha rápida na subida: sem as migrações 001/002 o webhook gravava a mensagem e dava 500 em seguida."""
        faltando: list[str] = []
        for tabela, colunas in ESQUEMA_ESSENCIAL.items():
            achadas = {r["column_name"] for r in await self._pool.fetch(
                """select column_name from information_schema.columns
                   where table_schema = 'public' and table_name = $1""", tabela)}
            if not achadas:
                faltando.append(tabela)
                continue
            faltando += [f"{tabela}.{c}" for c in colunas if c not in achadas]
        if faltando:
            raise RuntimeError("banco sem as migrações do atendimento (falta: " + ", ".join(faltando)
                               + "). Rode db/migracoes/001 e 002 (e as seguintes) antes de subir o servidor.")

    async def fechar(self) -> None:
        try:
            await asyncio.wait_for(self._pool.close(), 5)
        except asyncio.TimeoutError:                 # alguma conexão não fechou a tempo
            self._pool.terminate()

    # ---- recepção ----
    async def registrar_recebido(self, *, origem, id_externo, tipo, payload, id_escritorio) -> bool:
        linha = await self._pool.fetchrow(
            """insert into agentesia_eventos_recebidos (id_escritorio, origem, id_externo, tipo, payload, situacao, processado_em)
               values ($1::uuid, $2, $3, $4, $5::jsonb, 'processado', now())
               on conflict (origem, id_externo) do nothing returning id""",
            id_escritorio, origem, id_externo, tipo, json.dumps(payload, ensure_ascii=False),
        )
        return linha is not None

    # ---- configuração ----
    @staticmethod
    def _escritorio(linha: asyncpg.Record | None) -> Escritorio | None:
        if not linha:
            return None
        return Escritorio(id=str(linha["id"]), nome=linha["nome"], ia_desligada=linha["ia_desligada"],
                          situacao=linha.get("situacao") or "ativo",
                          id_segredo_helena=_texto(linha["id_segredo_helena"]), config=_json(linha["config"]))

    async def escritorio_por_conta(self, id_conta):
        """Escritório da conta da Helena (cada webhook). Cache curto (CACHE_CONFIG_S): ver _CACHE_CONFIG."""
        async def ler():
            try:
                linha = await self._pool.fetchrow(
                    "select * from agentesia_escritorios where id_conta_helena = $1::uuid", id_conta)
            except (asyncpg.DataError, ValueError):
                return None                          # id de conta que não é uuid
            return self._escritorio(linha)
        return _copia(await _CACHE_CONFIG["escritorio_por_conta"].obter(str(id_conta), ler))

    async def escritorio(self, id_escritorio):
        # O token da Helena vem da integração cadastrada no painel; a coluna antiga fica como reserva.
        return self._escritorio(await self._pool.fetchrow(
            """select e.id, e.nome, (e.ia_desligada or e.situacao <> 'ativo') as ia_desligada, e.situacao, e.config,
                      coalesce(i.id_segredo_vault, e.id_segredo_helena) as id_segredo_helena
               from agentesia_escritorios e
               left join agentesia_integracoes i on i.id_escritorio = e.id and i.tipo = 'helena'
               where e.id = $1::uuid""", id_escritorio))

    @staticmethod
    def _canal(linha: asyncpg.Record | None) -> Canal | None:
        if not linha:
            return None
        return Canal(id=str(linha["id"]), id_escritorio=str(linha["id_escritorio"]),
                     numero_normalizado=linha["numero_normalizado"], id_canal_helena=linha["id_canal_helena"],
                     ativo=linha["ativo"], tipo=linha.get("tipo") or "nao_oficial")

    async def canal_por_numero(self, id_escritorio, numero):
        async def ler():
            return self._canal(await self._pool.fetchrow(
                "select * from agentesia_canais where id_escritorio = $1::uuid and numero_normalizado = $2 and ativo",
                id_escritorio, numero))
        return _copia(await _CACHE_CONFIG["canal_por_numero"].obter((str(id_escritorio), numero), ler))

    async def canal(self, id_canal):
        return self._canal(await self._pool.fetchrow("select * from agentesia_canais where id = $1::uuid", id_canal))

    async def agente_do_canal(self, id_canal):
        """Agente do canal com as etapas. Cache curto (CACHE_CONFIG_S): o envio relê a situação do agente fresca
        (situacao_para_enviar), então pausar o agente vale na hora para o que sai."""
        return _copia(await _CACHE_CONFIG["agente_do_canal"].obter(str(id_canal), lambda: self._agente_do_canal(id_canal)))

    async def _agente_do_canal(self, id_canal):
        # Agente e etapas numa ida só (antes eram duas em fila).
        linha = await self._pool.fetchrow(
            """select a.*, coalesce((select json_agg(json_build_object(
                         'id', e.id, 'codigo', e.codigo, 'principal', e.principal, 'instrucao', e.instrucao,
                         'modelo', e.modelo) order by e.ordem)
                       from agentesia_agente_etapas e where e.id_agente = a.id), '[]'::json) as _etapas
               from agentesia_agentes a
              where a.id = (select v.id_agente from agentesia_v_agente_canais v where v.id_canal = $1::uuid
                            order by v.principal desc limit 1)""", id_canal)
        if not linha:
            return None
        etapas = linha["_etapas"]
        etapas = json.loads(etapas) if isinstance(etapas, str) else list(etapas or [])
        return Agente(
            id=str(linha["id"]), id_escritorio=str(linha["id_escritorio"]), id_canal=str(linha["id_canal"]),
            nome=linha["nome"], produto=linha["produto"], situacao=linha["situacao"], modo=linha["modo"],
            minutos_pausa_humano=linha["minutos_pausa_humano"], config=_json(linha["config"]),
            numeros_teste=list(linha["numeros_teste"] or []),
            etapas=[Etapa(id=str(e["id"]), codigo=e["codigo"], principal=e["principal"],
                          instrucao=e["instrucao"], modelo=e["modelo"]) for e in etapas],
        )

    # ---- lead ----
    _LEAD = """select l.id, l.id_escritorio, l.id_canal, l.id_agente, l.id_etapa, l.estado, l.motivo_estado,
                      l.pausado_ate, l.id_sessao_helena, c.telefone_normalizado as telefone
               from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato"""

    @staticmethod
    def _lead(linha: asyncpg.Record | None, novo: bool = False) -> Lead | None:
        if not linha:
            return None
        return Lead(
            id=str(linha["id"]), id_escritorio=str(linha["id_escritorio"]), id_canal=str(linha["id_canal"]),
            id_agente=_texto(linha["id_agente"]), id_etapa=_texto(linha["id_etapa"]), telefone=linha["telefone"],
            estado=linha["estado"], motivo_estado=linha["motivo_estado"], pausado_ate=linha["pausado_ate"],
            id_sessao_helena=linha["id_sessao_helena"], novo=novo,
        )

    async def _contato_sem_nono_digito(self, conexao, id_escritorio, telefone, nome) -> Any:
        """Contato já gravado com o mesmo número a menos do nono dígito (a Helena às vezes manda sem o 9).
        Prefere o número exato (o insert normal acha); só usa a chave se houver UM contato com ela. Sem a 006, nada."""
        chave = chave_telefone(telefone)
        if not self._telefone_chave or not chave:
            return None
        if await conexao.fetchval(
                "select 1 from agentesia_contatos where id_escritorio = $1::uuid and telefone_normalizado = $2",
                id_escritorio, telefone):
            return None
        achados = await conexao.fetch(
            "select id from agentesia_contatos where id_escritorio = $1::uuid and telefone_chave = $2 limit 2",
            id_escritorio, chave)
        if len(achados) != 1:
            return None
        await conexao.execute(
            "update agentesia_contatos set atualizado_em = now(), nome = coalesce(nome, $2) where id = $1",
            achados[0]["id"], nome)
        return achados[0]["id"]

    async def achar_ou_criar_lead(self, *, escritorio, canal, agente, telefone, id_sessao, nome=None,
                                  numero_de_teste: bool = False) -> Lead:
        """numero_de_teste: o contato é um número de teste do agente. Ele não fica preso no lead arquivado da troca de
        produto: ganha um lead novo, do zero, com o agente de agora (o arquivado continua guardado)."""
        principal = agente.principal() if agente else None
        async with self._pool.acquire() as conexao, conexao.transaction():
            id_contato = await self._contato_sem_nono_digito(conexao, escritorio.id, telefone, nome)
            if id_contato is None:
                id_contato = await conexao.fetchval(
                    """insert into agentesia_contatos (id_escritorio, telefone_normalizado, nome)
                       values ($1::uuid, $2, $3)
                       on conflict (id_escritorio, telefone_normalizado) where telefone_normalizado is not null
                       do update set atualizado_em = now(), nome = coalesce(agentesia_contatos.nome, excluded.nome)
                       returning id""",
                    escritorio.id, telefone, nome)
            # Contato que já conversou com o produto antigo deste número (lead arquivado na troca de produto) e não tem
            # lead vivo: segue no arquivado, onde a IA não responde (decisão do dono, 29/11: nunca a IA nova falando
            # com quem começou no produto antigo). A mensagem fica gravada nele para a equipe ver.
            arquivado = None if numero_de_teste else await conexao.fetchval(
                """select a.id from agentesia_leads a
                    where a.id_canal = $1::uuid and a.id_contato = $2 and a.motivo_estado = 'produto_trocado'
                      and not exists (select 1 from agentesia_leads v where v.id_canal = a.id_canal
                                        and v.id_contato = a.id_contato and v.motivo_estado is distinct from 'produto_trocado')
                    order by a.criado_em desc limit 1""", canal.id, id_contato)
            if arquivado is not None:
                if id_sessao:
                    await conexao.execute("update agentesia_leads set id_sessao_helena = $2 where id = $1", arquivado, id_sessao)
                linha = await conexao.fetchrow(self._LEAD + " where l.id = $1", arquivado)
                lead = self._lead(linha, novo=False)
                assert lead is not None
                return lead
            criado = await conexao.fetchrow(
                """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena)
                   values ($1::uuid, $2, $3::uuid, $4::uuid, $5::uuid, $6)
                   on conflict (id_canal, id_contato) where motivo_estado is distinct from 'produto_trocado' do update
                     set id_sessao_helena = coalesce(excluded.id_sessao_helena, agentesia_leads.id_sessao_helena)
                   returning id, (xmax = 0) as novo""",
                escritorio.id, id_contato, canal.id, agente.id if agente else None,
                principal.id if principal else None, id_sessao)
            linha = await conexao.fetchrow(self._LEAD + " where l.id = $1", criado["id"])
        lead = self._lead(linha, novo=criado["novo"])
        assert lead is not None
        return lead

    async def lead(self, id_lead):
        return self._lead(await self._pool.fetchrow(self._LEAD + " where l.id = $1::uuid", id_lead))

    async def situacao_para_enviar(self, id_lead) -> dict[str, Any] | None:
        """Lead, escritório e agente frescos (sem cache), numa ida só: o envio confere antes de CADA parte se a IA ainda
        pode falar (IA desligada no escritório ou no lead, agente pausado, lead fora do estado ativo)."""
        linha = await self._pool.fetchrow(
            """select l.estado, l.motivo_estado, e.ia_desligada, e.situacao as situacao_escritorio,
                      a.situacao as situacao_agente
               from agentesia_leads l join agentesia_escritorios e on e.id = l.id_escritorio
               left join agentesia_v_agente_canais v on v.id_canal = l.id_canal
               left join agentesia_agentes a on a.id = v.id_agente
               where l.id = $1::uuid""", id_lead)
        return dict(linha) if linha else None

    async def lead_por_sessao(self, id_escritorio, id_sessao):
        """Lead do atendimento da Helena (para a fala do atendente que chega sem o número do contato)."""
        return self._lead(await self._pool.fetchrow(
            self._LEAD + """ where l.id_escritorio = $1::uuid and l.id_sessao_helena = $2
                            order by (l.motivo_estado is not distinct from 'produto_trocado'), l.criado_em desc limit 1""",
            id_escritorio, id_sessao))

    async def lead_do_contato(self, id_escritorio, id_canal, *, id_contato_helena=None, telefone=None):
        """Lead do canal pelo contato da Helena (contactId) ou, de reserva, pelo telefone gravado (dados antigos com os
        dígitos do '@lid'). Para o webhook que chega sem número numa sessão nova."""
        if not id_contato_helena and not telefone:
            return None
        return self._lead(await self._pool.fetchrow(
            self._LEAD + """ where l.id_escritorio = $1::uuid and l.id_canal = $2::uuid
                              and (($3::text is not null and c.id_contato_helena = $3)
                                   or ($4::text is not null and c.telefone_normalizado = $4))
                            order by (l.motivo_estado is not distinct from 'produto_trocado'),
                                     (c.id_contato_helena is not distinct from $3) desc, l.criado_em desc limit 1""",
            id_escritorio, id_canal, id_contato_helena, telefone))

    async def atualizar_lead(self, id_lead, **campos) -> None:
        desconhecidos = set(campos) - _CAMPOS_DO_LEAD
        if desconhecidos:
            raise ValueError(f"campo de lead não permitido: {sorted(desconhecidos)}")
        if not campos:
            return
        nomes = list(campos)                         # nomes vêm da lista fixa acima, nunca de fora
        atribuicoes = ", ".join(
            f"{nome} = ${i + 2}" + ("::uuid" if nome in ("id_etapa", "id_agente") else "") for i, nome in enumerate(nomes))
        await self._pool.execute(
            f"update agentesia_leads set {atribuicoes} where id = $1::uuid", id_lead, *[campos[n] for n in nomes])

    # ---- mensagens ----
    _GRAVAR_MENSAGEM = """insert into agentesia_mensagens (id_escritorio, id_lead, id_turno, id_externo, autor, tipo, texto,
                                                 texto_extraido, url_midia, enviada_em, situacao_envio, erro)
               values ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8, $9, $10, $11, $12)
               on conflict (id_escritorio, id_externo) where id_externo is not null do nothing
               returning id"""

    async def gravar_mensagem(self, *, lead, autor, tipo, texto, texto_extraido, url_midia, enviada_em,
                              id_externo, id_turno=None, situacao_envio="recebida", erro=None):
        id_mensagem = await self._pool.fetchval(
            _GRAVAR_MENSAGEM_DA_IA if autor == "ia" else self._GRAVAR_MENSAGEM,
            lead.id_escritorio, lead.id, id_turno, id_externo, autor, tipo, texto, texto_extraido, url_midia,
            enviada_em, situacao_envio, erro)
        return _texto(id_mensagem)

    async def trocar_previa_da_midia(self, previa, *, lead, autor, tipo, texto, texto_extraido, url_midia, enviada_em,
                                     id_externo, id_turno=None, situacao_envio="enviada", erro=None):
        """Resultado do envio de uma mídia que já estava na conversa como 'pendente' (pipeline._midia_antes_do_envio): a
        linha prévia dá lugar à definitiva, numa transação só. Eco que já pôs o id na prévia: fica como está."""
        async with self._pool.acquire() as conexao, conexao.transaction():
            if await conexao.fetchval("delete from agentesia_mensagens where id = $1::uuid and id_externo is null returning id",
                                      previa) is None:
                return previa
            return _texto(await conexao.fetchval(
                _GRAVAR_MENSAGEM_DA_IA, lead.id_escritorio, lead.id, id_turno, id_externo, autor, tipo, texto, texto_extraido,
                url_midia, enviada_em, situacao_envio, erro))

    async def id_do_eco_na_previa(self, previa) -> str | None:
        return await self._pool.fetchval("select id_externo from agentesia_mensagens where id = $1::uuid", previa)

    async def importado_sem_resposta_da_ia(self, id_lead, id_turno) -> bool:
        """Lead trazido de fluxo antigo (origem.importado_de) que ainda não teve resposta desta IA em produção (fora o
        turno `id_turno`, o atual): o primeiro turno dele aqui faz a entrada que o lead novo faz (etiqueta e equipe)."""
        return bool(await self._pool.fetchval(
            """select coalesce(l.origem->>'importado_de', '') <> ''
                      and not exists (select 1 from agentesia_turnos t where t.id_lead = l.id and t.id <> $2::uuid
                                         and t.situacao = 'respondido' and t.modo = 'producao')
                 from agentesia_leads l where l.id = $1::uuid""", id_lead, id_turno))

    async def lead_ja_escreveu(self, id_lead, *, antes_de=None) -> bool:
        """O lead já tinha mandado alguma mensagem ANTES da `antes_de` (a que acabou de chegar)?

        Só as anteriores contam (ordem: horário do WhatsApp, chegada, id): com duas mensagens quase juntas, cada webhook
        enxergava a outra e nenhum criava o card. Assim exatamente a primeira cria (a fila deduplica por {id_lead}:lead_novo)."""
        if antes_de is None:
            return bool(await self._pool.fetchval(
                "select exists(select 1 from agentesia_mensagens where id_lead = $1::uuid and autor = 'lead')", id_lead))
        return bool(await self._pool.fetchval(
            """select exists(select 1 from agentesia_mensagens m, agentesia_mensagens atual
                              where atual.id = $2::uuid and m.id_lead = $1::uuid and m.autor = 'lead' and m.id <> atual.id
                                and (m.enviada_em, m.registrada_em, m.id) < (atual.enviada_em, atual.registrada_em, atual.id))""",
            id_lead, antes_de))

    async def ultima_mensagem_do_lead(self, id_lead):
        """Quando o lead escreveu pela última vez (janela de 24 h do número oficial)."""
        return await self._pool.fetchval(
            "select max(enviada_em) from agentesia_mensagens where id_lead = $1::uuid and autor = 'lead'", id_lead)

    async def token_helena(self, id_escritorio):
        return await _CACHE_CONFIG["token_helena"].obter(str(id_escritorio),
                                                         lambda: token_helena(self._pool, id_escritorio))

    async def marcar_envio_falhou(self, *, id_escritorio, id_externo, erro) -> dict | None:
        """A Helena avisou (status FAILED) que a mensagem da IA não foi entregue. Devolve a mensagem se mudou agora."""
        linha = await self._pool.fetchrow(
            """update agentesia_mensagens set situacao_envio = 'falhou', erro = $3
               where id_escritorio = $1::uuid and id_externo = $2 and autor = 'ia' and situacao_envio <> 'falhou'
               returning id, id_lead, id_turno, texto, url_midia""", id_escritorio, id_externo, (erro or "")[:500])
        return dict(linha) if linha else None

    async def repetir_midia(self, id_escritorio, linha: dict) -> bool:
        """Mídia que o WhatsApp confirmou que não entregou (linha de marcar_envio_falhou): põe na fila para ir mais uma vez,
        a única (a chave é do turno e da mídia). False = não é mídia, já foi repetida ou o lead saiu da IA: avisa a equipe.
        20/12: o vídeo de abertura que falhava nunca mais saía."""
        import hashlib

        if not linha.get("url_midia") or not linha.get("id_turno") or not linha.get("id_lead"):
            return False
        url, turno = linha["url_midia"], str(linha["id_turno"])
        chave = f"{turno}:midia_de_novo:{hashlib.sha256(url.encode()).hexdigest()[:16]}"
        return bool(await self._pool.fetchval(
            """with nova as (
                 insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                 select $1::uuid, l.id, 'enviar_mensagem', $3, $4::jsonb from agentesia_leads l
                  where l.id = $2::uuid and l.id_escritorio = $1::uuid and l.estado = 'ativo' and l.id_sessao_helena is not null
                 on conflict (chave_unica) do nothing returning id_lead), ev as (
                 insert into agentesia_eventos (id_escritorio, id_lead, id_turno, tipo, gravidade, responsavel, descricao, detalhe)
                 select $1::uuid, id_lead, $5::uuid, 'midia_reenviada', 'info', 'provedor',
                        'O WhatsApp não entregou uma mídia da IA; ela foi mandada mais uma vez.', $4::jsonb from nova)
               select true from nova""", str(id_escritorio), str(linha["id_lead"]), chave,
            json.dumps({"url_arquivo": url, "id_turno_ia": turno, "segunda_tentativa": True}), turno))

    async def registrar_fala_do_atendente(self, *, lead, tipo, texto, texto_extraido, url_midia, enviada_em,
                                          id_externo, pausa, motivo_followup):
        """Atendente falou: grava a fala, cancela o follow-up e pausa a IA numa transação só (tudo ou nada)."""
        from app.followup import servico

        async with self._pool.acquire() as conexao, conexao.transaction():
            id_mensagem = await conexao.fetchval(
                self._GRAVAR_MENSAGEM, lead.id_escritorio, lead.id, None, id_externo, "humano", tipo, texto,
                texto_extraido, url_midia, enviada_em, "recebida", None)
            await servico.cancelar(conexao, lead.id, motivo_followup)
            if pausa:
                await conexao.execute(
                    """update agentesia_leads set estado = $2, motivo_estado = $3, pausado_ate = $4
                       where id = $1::uuid""", lead.id, pausa["estado"], pausa["motivo_estado"], pausa["pausado_ate"])
        return _texto(id_mensagem)

    async def esquecer_recebido(self, *, origem, id_externo, tipo) -> None:
        """Desfaz a marca de recebido: o reenvio do mesmo webhook volta a ser processado."""
        if id_externo is not None:
            await self._pool.execute(
                "delete from agentesia_eventos_recebidos where origem = $1 and id_externo = $2", origem, id_externo)

    async def mensagem_por_id_externo(self, id_escritorio, id_externo):
        linha = await self._pool.fetchrow(
            "select * from agentesia_mensagens where id_escritorio = $1::uuid and id_externo = $2", id_escritorio, id_externo)
        return self._mensagem(linha) if linha else None

    async def ligar_eco_a_ia(self, id_escritorio, id_lead, *, id_externo, texto, url_midia, minutos=15) -> bool:
        """Eco (MESSAGE_SENT de origem API) de uma parte da IA que a Helena não confirmou (situação 'pendente', sem id):
        a linha da IA ganha o id e vira 'enviada', em vez de o eco ser gravado como 'automacao'."""
        if texto is None and url_midia is None:
            return False
        return bool(await self._pool.fetchval(
            """update agentesia_mensagens set id_externo = $3, situacao_envio = 'enviada', erro = null
               where id = (select id from agentesia_mensagens
                            where id_escritorio = $1::uuid and id_lead = $2::uuid and autor = 'ia' and id_externo is null
                              and situacao_envio = 'pendente' and enviada_em >= now() - make_interval(mins => $6)
                              and (($4::text is not null and btrim(texto) = btrim($4))
                                   or ($5::text is not null and url_midia = $5))
                            order by enviada_em limit 1)
               returning id""", id_escritorio, id_lead, id_externo, texto, url_midia, int(minutos)))

    async def eco_sem_dono(self, id_lead, *, texto, url_midia, minutos=15) -> str | None:
        """O eco chegou ANTES de a parte não confirmada ser gravada e virou 'automacao': devolve o id dele, para a parte
        da IA ser gravada com esse id (o upsert de _GRAVAR_MENSAGEM_DA_IA transforma a linha em 'ia')."""
        if texto is None and url_midia is None:
            return None
        return await self._pool.fetchval(
            """select id_externo from agentesia_mensagens
               where id_lead = $1::uuid and autor = 'automacao' and id_externo is not null
                 and enviada_em >= now() - make_interval(mins => $4)
                 and (($2::text is not null and btrim(texto) = btrim($2)) or ($3::text is not null and url_midia = $3))
               order by enviada_em desc limit 1""", id_lead, texto, url_midia, int(minutos))

    async def repete_envio_nosso(self, id_lead, *, texto, minutos=3) -> bool:
        """O texto que chegou como fala da equipe é igual a uma mensagem da IA ou de automação deste lead de poucos
        minutos atrás (12/12, Coelho: o link do contrato chegou duas vezes e a cópia foi gravada como 'humano')."""
        if not texto or len(texto.strip()) < 20:
            return False
        return bool(await self._pool.fetchval(
            """select exists(select 1 from agentesia_mensagens
                             where id_lead = $1::uuid and autor in ('ia', 'automacao') and btrim(texto) = btrim($2)
                               and coalesce(enviada_em, registrada_em) >= now() - make_interval(mins => $3))""",
            id_lead, texto, int(minutos)))

    async def mensagem_e_da_ia(self, id_escritorio, id_externo) -> bool:
        return bool(await self._pool.fetchval(
            "select exists(select 1 from agentesia_mensagens where id_escritorio = $1::uuid and id_externo = $2 and autor = 'ia')",
            id_escritorio, id_externo))

    @staticmethod
    def _mensagem(linha: asyncpg.Record) -> Mensagem:
        return Mensagem(id=str(linha["id"]), autor=linha["autor"], tipo=linha["tipo"], texto=linha["texto"],
                        texto_extraido=linha["texto_extraido"], enviada_em=linha["enviada_em"],
                        id_turno=_texto(linha["id_turno"]), id_externo=linha["id_externo"],
                        url_midia=linha.get("url_midia"), midia_pendente_desde=linha.get("midia_pendente_desde"),
                        situacao_envio=linha.get("situacao_envio"))

    async def mensagens_pendentes(self, id_lead):
        linhas = await self._pool.fetch(
            """select * from agentesia_mensagens
               where id_lead = $1::uuid and autor = 'lead' and id_turno is null
               order by enviada_em, registrada_em""", id_lead)
        return [self._mensagem(l) for l in linhas]

    async def mensagens_para_suspeita(self, id_lead, limite=18):
        """Conversa recente (lead e IA) depois do último disparo do detector de lead suspeito (app/canal/suspeito.py):
        religada a IA, as mensagens antigas não disparam de novo. Uma ida ao banco (índices por lead nas duas tabelas)."""
        linhas = await self._pool.fetch(
            """select * from (
                 select m.* from agentesia_mensagens m
                 where m.id_lead = $1::uuid and m.autor in ('lead', 'ia')
                   and m.registrada_em > coalesce((select max(e.criado_em) from agentesia_eventos e
                                                   where e.id_lead = $1::uuid and e.tipo in ('lead_suspeito', 'memoria_zerada')),
                                                  '-infinity'::timestamptz)
                 order by m.enviada_em desc, m.registrada_em desc limit $2
               ) recentes order by enviada_em, registrada_em""", id_lead, limite)
        return [self._mensagem(l) for l in linhas]

    async def historico(self, id_lead, limite=40):
        linhas = await self._pool.fetch(
            """select * from (
                 select * from agentesia_mensagens
                 where id_lead = $1::uuid and not (autor = 'lead' and id_turno is null)
                   and registrada_em > """ + _DESDE_O_MARCO + """
                 order by enviada_em desc, registrada_em desc limit $2
               ) recentes order by enviada_em, registrada_em""", id_lead, limite)
        return [self._mensagem(l) for l in linhas]

    # ---- memória longa (ficha da conversa antiga) ----
    async def _antigas_sem_resumo(self, id_lead, janela, limite, corte, recentes=False) -> list[asyncpg.Record]:
        from app.memoria import AUTORES
        consulta = _ANTIGAS_RECENTES_SEM_RESUMO if recentes else _ANTIGAS_SEM_RESUMO
        return await self._pool.fetch(consulta, id_lead, janela, limite, corte, list(AUTORES))

    async def comeco_da_conversa(self, id_lead, *, janela=40, limite=60, corte=600) -> dict:
        """Ficha guardada e as antigas fora da janela que ainda não entraram nela (para o prompt): as `limite` mais
        recentes, logo antes da janela, mais antiga primeiro. `pendentes` conta todas, não só as do corte."""
        ficha, linhas = await asyncio.gather(
            self._pool.fetchrow("select resumo, ate_id_mensagem from agentesia_lead_resumo where id_lead = $1::uuid", id_lead),
            self._antigas_sem_resumo(id_lead, janela, limite, corte, recentes=True))
        return {"resumo": ficha["resumo"] if ficha else "", "ate_id_mensagem": _texto(ficha["ate_id_mensagem"]) if ficha else None,
                "antigas": [{"autor": l["autor"], "texto": l["texto"]} for l in linhas],
                "pendentes": int(linhas[0]["pendentes"]) if linhas else 0}

    async def trecho_para_resumir(self, id_lead, *, janela=40, limite=150, corte=1500) -> dict:
        """Ficha anterior e o trecho antigo ainda sem resumo (até 150 mensagens, mais antiga primeiro)."""
        resumo = await self._pool.fetchval("select resumo from agentesia_lead_resumo where id_lead = $1::uuid", id_lead)
        linhas = await self._antigas_sem_resumo(id_lead, janela, limite, corte)
        return {"resumo": resumo or "",
                "mensagens": [{"id": str(l["id"]), "autor": l["autor"], "texto": l["texto"]} for l in linhas]}

    async def gravar_resumo(self, *, id_lead, resumo, ate_id_mensagem, quantidade, modelo, tokens) -> None:
        """Uma ficha por lead. A marca só anda para a frente (o GREATEST do n8n, pela ordem das mensagens)."""
        await self._pool.execute(
            """insert into agentesia_lead_resumo (id_lead, id_escritorio, resumo, ate_id_mensagem, mensagens_resumidas, modelo, tokens)
               select l.id, l.id_escritorio, $2, $3::uuid, $4, $5, $6 from agentesia_leads l where l.id = $1::uuid
               on conflict (id_lead) do update set
                 resumo = excluded.resumo,
                 ate_id_mensagem = case
                   when (select row(m.enviada_em, m.registrada_em, m.id) from agentesia_mensagens m
                          where m.id = agentesia_lead_resumo.ate_id_mensagem)
                      > (select row(n.enviada_em, n.registrada_em, n.id) from agentesia_mensagens n
                          where n.id = excluded.ate_id_mensagem)
                   then agentesia_lead_resumo.ate_id_mensagem else excluded.ate_id_mensagem end,
                 mensagens_resumidas = agentesia_lead_resumo.mensagens_resumidas + excluded.mensagens_resumidas,
                 modelo = excluded.modelo, tokens = excluded.tokens""",
            id_lead, resumo, ate_id_mensagem, quantidade, modelo, tokens)

    async def marcar_no_turno(self, ids_mensagens, id_turno) -> None:
        await self._pool.execute(
            "update agentesia_mensagens set id_turno = $2::uuid where id = any($1::uuid[])", ids_mensagens, id_turno)

    async def devolver_do_turno(self, id_turno) -> None:
        """O turno quebrou sem nada chegar ao lead: as mensagens dele voltam a esperar resposta."""
        await self._pool.execute(
            "update agentesia_mensagens set id_turno = null where id_turno = $1::uuid and id_lead = "
            "(select id_lead from agentesia_turnos where id = $1::uuid) and autor = 'lead'", id_turno)

    # ---- fatos ----
    async def fatos_vigentes(self, id_lead):
        linhas = await self._pool.fetch(
            "select chave, valor from agentesia_lead_fatos where id_lead = $1::uuid and substituido_em is null", id_lead)
        return {l["chave"]: json.loads(l["valor"]) if isinstance(l["valor"], str) else l["valor"] for l in linhas}

    async def gravar_fatos(self, *, lead, id_turno, fatos) -> None:
        chaves = [f["chave"] for f in fatos]
        if fatos and len(set(chaves)) == len(chaves):
            # Caso comum (cada chave uma vez): uma ida só, na mesma transação implícita do comando. Antes eram 2 idas por
            # fato + begin/commit. Mesma conta de antes: a versão antiga recebe substituido_em = now() do mesmo comando
            # em que a nova nasce (criado_em = now()), o que o desfazer_turno usa.
            await self._pool.execute(
                """with antigos as (
                     update agentesia_lead_fatos set substituido_em = now()
                      where id_lead = $2::uuid and chave = any($4::text[]) and substituido_em is null returning id)
                   insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, trecho, fonte, id_turno)
                   select $1::uuid, $2::uuid, n.chave, n.valor, n.trecho, n.fonte, $3::uuid
                     from unnest($4::text[], $5::jsonb[], $6::text[], $7::text[]) as n(chave, valor, trecho, fonte)
                    where (select count(*) from antigos) >= 0""",
                lead.id_escritorio, lead.id, id_turno, chaves,
                [json.dumps(f["valor"], ensure_ascii=False) for f in fatos], [f.get("trecho") for f in fatos],
                [f.get("fonte") or "extrator" for f in fatos])
            return
        async with self._pool.acquire() as conexao, conexao.transaction():
            for fato in fatos:
                await conexao.execute(
                    """update agentesia_lead_fatos set substituido_em = now()
                       where id_lead = $1::uuid and chave = $2 and substituido_em is null""", lead.id, fato["chave"])
                await conexao.execute(
                    """insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, trecho, fonte, id_turno)
                       values ($1::uuid, $2::uuid, $3, $4::jsonb, $5, $6, $7::uuid)""",
                    lead.id_escritorio, lead.id, fato["chave"], json.dumps(fato["valor"], ensure_ascii=False),
                    fato.get("trecho"), fato.get("fonte") or "extrator", id_turno)

    async def desfazer_turno(self, *, lead, id_turno, id_etapa) -> None:
        """Leva 1 (B7): o turno quebrou antes de qualquer mensagem chegar ao lead. Numa transação só:
          * a etapa volta para `id_etapa` (o histórico registra origem 'desfazer', com o id do turno);
          * os fatos que este turno gravou deixam de valer e cada chave devolve a vigência à versão que ele substituiu
            (o banco só aceita um fato vigente por chave). Em gravar_fatos a versão antiga recebe substituido_em =
            now() da mesma transação em que a nova nasce: substituido_em da antiga = criado_em da nova."""
        async with self._pool.acquire() as conexao, conexao.transaction():
            await conexao.execute("select set_config('agentesia.origem_etapa', 'desfazer', true), "
                                  "set_config('agentesia.id_turno', $1::text, true)", str(id_turno))
            await conexao.execute(
                "update agentesia_leads set id_etapa = $2::uuid where id = $1::uuid and id_etapa is distinct from $2::uuid",
                lead.id, id_etapa)
            novos = await conexao.fetch(
                """select id, chave, criado_em from agentesia_lead_fatos
                   where id_lead = $1::uuid and id_turno = $2::uuid and substituido_em is null""", lead.id, id_turno)
            if not novos:
                return
            await conexao.execute(
                "update agentesia_lead_fatos set substituido_em = now() where id = any($1::uuid[])", [n["id"] for n in novos])
            for novo in novos:
                await conexao.execute(
                    """update agentesia_lead_fatos set substituido_em = null
                       where id = (select f.id from agentesia_lead_fatos f
                                   where f.id_lead = $1::uuid and f.chave = $2 and f.id <> $3::uuid
                                     and f.substituido_em = $4 and f.id_turno is distinct from $5::uuid
                                   order by f.criado_em desc limit 1)""",
                    lead.id, novo["chave"], novo["id"], novo["criado_em"], id_turno)

    async def trocas_da_ia(self, id_lead, horas: int = 24) -> int:
        """Leva 1 (B7): turnos da IA que trocaram a etapa deste lead nas últimas `horas` e ficaram (uma linha só no
        histórico, com origem 'ia'). Troca desfeita (linha 'desfazer') ou devolvida na hora (troca sem entrega: duas
        linhas no mesmo turno) não conta; troca da equipe, do contrato ou do sistema também não."""
        return int(await self._pool.fetchval(
            """select count(*) from (
                 select id_turno from agentesia_lead_etapas
                  where id_lead = $1::uuid and id_turno is not null
                    and criado_em > now() - make_interval(hours => $2::int)
                  group by id_turno
                 having bool_and(origem = 'ia') and count(*) = 1) t""", id_lead, int(horas)) or 0)

    # ---- turno, chamadas, eventos ----
    async def abrir_turno(self, *, lead, modo, etapa_antes) -> str:
        return str(await self._pool.fetchval(
            """insert into agentesia_turnos (id_escritorio, id_lead, modo, etapa_antes)
               values ($1::uuid, $2::uuid, $3, $4) returning id""", lead.id_escritorio, lead.id, modo, etapa_antes))

    async def fechar_turno(self, id_turno, *, situacao, motivo, etapa_depois, contexto, resposta) -> None:
        await self._pool.execute(
            """update agentesia_turnos set situacao = $2, motivo = $3, etapa_depois = $4,
                      contexto = $5::jsonb, resposta = $6::jsonb, concluido_em = now()
               where id = $1::uuid""",
            id_turno, situacao, motivo, etapa_depois,
            _jsonb(contexto) if contexto is not None else None,
            _jsonb(resposta) if resposta is not None else None)

    async def fatos_do_sistema(self, id_lead) -> dict:
        # As duas leituras vão juntas (a da releitura da assinatura só é usada sem contrato assinado).
        linha, linha_ia = await asyncio.gather(self._pool.fetchrow(
            """select nullif(btrim(coalesce(ct.nome, ''), ' ''"'), '') as nome, ct.telefone_normalizado, l.criado_em, l.origem,
                      et.codigo as etapa,
                      (select row(k.situacao, k.versao, k.link, k.gerado_em, coalesce(k.lead_assinou_em, k.assinado_em))
                        from agentesia_contratos k where k.id_lead = l.id
                        and k.situacao in ('gerado', 'assinado') order by (k.situacao = 'assinado') desc, k.versao desc limit 1) as contrato,
                      exists (select 1 from agentesia_contratos k where k.id_lead = l.id and k.situacao = 'erro'
                        and coalesce(k.causa_erro, '') not in ('email_recusado', 'pedido_mais_novo', 'fora_do_ar')
                        and k.criado_em = (select max(x.criado_em) from agentesia_contratos x where x.id_lead = l.id)
                        and not exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano'
                                          and m.enviada_em > k.criado_em)) as contrato_falhou
               from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato
               left join agentesia_agente_etapas et on et.id = l.id_etapa
               where l.id = $1::uuid""", id_lead), self._ultima_linha_da_assinatura(id_lead))
        if not linha:
            return {}
        from app.cerebro.contexto import texto_do_contrato
        from app.notificacoes import formatar_telefone, fuso
        contrato = linha["contrato"]
        # Como no n8n: assinado diz quando; gerado e não assinado leva o link vigente; sem contrato, vale a etapa.
        situacao = texto_do_contrato(contrato[0], versao=contrato[1], link=contrato[2], gerado_em=contrato[3],
                                     assinado_em=contrato[4]) if contrato is not None else contrato_pela_etapa(linha["etapa"])
        if contrato is None and linha["contrato_falhou"]:
            from app.cerebro.situacoes import CONTRATO_COM_A_EQUIPE
            situacao = CONTRATO_COM_A_EQUIPE
        fatos = {"nome no WhatsApp": f"{linha['nome']} (pode não ser o nome completo)" if linha["nome"] else None,
                 "telefone": formatar_telefone(linha["telefone_normalizado"]),
                 "primeiro contato": linha["criado_em"].astimezone(fuso()).strftime("%d/%m/%Y %H:%M"), "contrato": situacao}
        if contrato is None or contrato[0] != "assinado":
            # Última releitura do documento na ZapSign (já assinei, lembrete, consulta, aviso): abriu? travou? cancelado?
            # A linha vem pronta de app/contrato/assinatura.linha_para_ia, para a IA responder sem inventar.
            if linha_ia:
                fatos["assinatura do contrato (sistema)"] = linha_ia.removeprefix("ASSINATURA DO CONTRATO (sistema) ")
        origem = linha["origem"] if isinstance(linha["origem"], dict) else json.loads(linha["origem"] or "{}")
        if origem.get("origem") == "anuncio":
            from app.origem import PRODUTOS
            fatos["veio de anúncio"] = " · ".join(x for x in (origem.get("titulo") or origem.get("campanha"),
                                                              PRODUTOS.get(origem.get("produto", "")) if origem.get("produto") not in (None, "nao_sei") else None) if x)
            if fatos["veio de anúncio"]:
                # 22/12 (Elson 2103f123): o anúncio da costureira virou "atrapalhar na costura" para uma auxiliar de limpeza.
                fatos["veio de anúncio"] += (" (texto do ANÚNCIO, escrito pelo escritório: a profissão, a lesão e a história "
                                             "dele não são do lead; só vale o que o lead disser)")
        return fatos

    async def contrato_do_lead(self, id_lead) -> dict | None:
        """O contrato que vale para o lead (assinado, senão o que está com ele): caso, quem assina e parentesco."""
        from app.contrato import escolha
        linha = await self._pool.fetchrow(
            """select situacao, dados from agentesia_contratos where id_lead = $1::uuid and situacao in ('gerado', 'assinado')
               order by (situacao = 'assinado') desc, versao desc limit 1""", id_lead)
        if not linha:
            return None
        dados = linha["dados"] if isinstance(linha["dados"], dict) else json.loads(linha["dados"] or "{}")
        return {"situacao": linha["situacao"], "caso": escolha.caso_dos_dados(dados), "com_caso": bool(dados.get("caso")),
                "assina": escolha.quem_assina(dados), "parentesco": dados.get("rogo_parentesco") or ""}

    async def contrato_largado(self, id_lead, hash_dados: str) -> bool:
        """Já houve um contrato com estes mesmos dados e ele deixou de valer (o lead corrigiu a idade e depois voltou atrás)."""
        return bool(await self._pool.fetchval(
            """select exists (select 1 from agentesia_contratos where id_lead = $1::uuid and dados_hash = $2
                              and situacao in ('substituido', 'cancelado'))""", id_lead, hash_dados))

    async def assinou_pela_equipe(self, id_lead) -> bool:
        """Contrato assinado fora da IA: última conferência do link da equipe diz "assinou" ou o card está em "assinado"."""
        return bool(await self._pool.fetchval(
            """select exists (select 1 from agentesia_crm_espelho x where x.id_lead = $1::uuid and not x.arquivado
                                and x.fase = 'assinado')
                   or coalesce((select (e.detalhe->>'assinou')::boolean from agentesia_eventos e
                                 where e.id_lead = $1::uuid and e.tipo = 'contrato_conferido'
                                 order by e.criado_em desc limit 1), false)""", id_lead))

    async def _ultima_linha_da_assinatura(self, id_lead) -> str | None:
        return await self._pool.fetchval(
            """select a.resultado->>'linha_ia' from agentesia_acoes a
               where a.id_lead = $1::uuid and a.situacao = 'feita' and a.resultado ? 'linha_ia'
                 and a.tipo in ('verificar_assinatura', 'lembrar_assinatura', 'reenviar_link')
               order by a.atualizado_em desc limit 1""", id_lead)

    async def marcar_resposta(self, id_lead, quando) -> None:
        await self._pool.execute("update agentesia_leads set responder_apos = $2 where id = $1::uuid", id_lead, quando)

    async def reservar_lead(self, id_lead, segundos) -> bool:
        linha = await self._pool.fetchrow(
            """update agentesia_leads set processando_ate = now() + make_interval(secs => $2)
               where id = $1::uuid and (processando_ate is null or processando_ate < now()) returning id""", id_lead, float(segundos))
        return linha is not None

    async def renovar_reserva(self, id_lead, segundos) -> None:
        """Estende a reserva de quem já reservou (o envio com pausas de digitação não deixa ela vencer no meio)."""
        await self._pool.execute(
            "update agentesia_leads set processando_ate = now() + make_interval(secs => $2) where id = $1::uuid",
            id_lead, float(segundos))

    async def responder_apos(self, id_lead):
        return await self._pool.fetchval("select responder_apos from agentesia_leads where id = $1::uuid", id_lead)

    async def fechar_turnos_interrompidos(self, minutos=10, orfao_s=20) -> list[dict]:
        """Turnos 'processando' cujo processo morreu no meio (deploy, queda): viram 'erro'. Morto = o lead não tem mais
        reserva viva (o processo vivo renova a reserva a cada 30 s) e o turno tem mais de `orfao_s`; ou o turno tem
        mais de `minutos` de qualquer jeito. O returning garante que só um servidor fecha (e avisa) cada turno.

        Se nenhuma resposta da IA saiu nesse turno, as mensagens do lead voltam para a fila (a IA responde de novo,
        junto com o que o lead mandou nesse meio tempo) e o prazo de resposta vira agora."""
        async with self._pool.acquire() as con, con.transaction():
            linhas = await con.fetch(
                """update agentesia_turnos t set situacao = 'erro', motivo = 'turno_interrompido', concluido_em = now()
                   from agentesia_turnos t0 left join agentesia_leads l on l.id = t0.id_lead
                   where t.id = t0.id and t.situacao = 'processando' and t.concluido_em is null
                     and (t.iniciado_em < now() - make_interval(mins => $1)
                          or (t.modo is distinct from 'laboratorio' and t.id_lead is not null
                              and t.iniciado_em < now() - make_interval(secs => $2)
                              and (l.processando_ate is null or l.processando_ate < now())))
                   returning t.id, t.id_escritorio, t.id_lead, t.iniciado_em""", int(minutos), float(orfao_s))
            fechados = []
            for l in linhas:
                item = {"id_turno": str(l["id"]), "id_escritorio": str(l["id_escritorio"]), "id_lead": _texto(l["id_lead"]),
                        "enviadas": 0, "devolvidas": 0, "novas": 0}
                if l["id_lead"] is not None:
                    item["enviadas"] = int(await con.fetchval(
                        "select count(*) from agentesia_mensagens where id_turno = $1 and autor = 'ia'", l["id"]) or 0)
                    if not item["enviadas"]:
                        item["devolvidas"] = len(await con.fetch(
                            """update agentesia_mensagens set id_turno = null
                               where id_turno = $1 and autor = 'lead' returning id""", l["id"]))
                    item["novas"] = int(await con.fetchval(
                        """select count(*) from agentesia_mensagens where id_lead = $1 and autor = 'lead'
                             and id_turno is null and registrada_em > $2""", l["id_lead"], l["iniciado_em"]) or 0)
                    await con.execute(
                        """update agentesia_leads set responder_apos = least(coalesce(responder_apos, now()), now())
                           where id = $1 and exists (select 1 from agentesia_mensagens m where m.id_lead = $1
                                                     and m.autor = 'lead' and m.id_turno is null)""", l["id_lead"])
                fechados.append(item)
        return fechados

    async def liberar_lead(self, id_lead) -> None:
        await self._pool.execute("update agentesia_leads set processando_ate = null where id = $1::uuid", id_lead)

    async def leads_aguardando(self, limite=200):
        linhas = await self._pool.fetch(
            """select id, responder_apos from agentesia_leads
               where responder_apos is not null and (processando_ate is null or processando_ate < now())
               order by responder_apos limit $1""", limite)
        return [(str(r["id"]), r["responder_apos"]) for r in linhas]

    async def fase_do_card(self, id_lead: str):
        """Fase do card do lead no CRM (espelho), ou None."""
        return await self._pool.fetchval(
            """select fase from agentesia_crm_espelho where id_lead = $1::uuid and not arquivado
                order by atualizado_em_helena desc nulls last limit 1""", id_lead)

    async def religada_em(self, id_lead: str):
        """Quando a equipe religou a IA nesta conversa pela última vez (botão, painel ou etiqueta), ou None."""
        return await self._pool.fetchval(
            """select max(criado_em) from agentesia_alteracoes
                where acao = 'religou_ia' and (id_registro = $1::uuid or depois -> 'leads' ? $1::text)""", id_lead)

    async def equipe_pediu_outra_resposta(self, id_lead, ids) -> bool:
        """A equipe LawChat mandou a IA responder de novo alguma destas mensagens (painel de comandos). Ver app/responder_de_novo.py."""
        return bool(await self._pool.fetchval(
            """select exists(select 1 from agentesia_eventos where id_lead = $1::uuid and tipo = 'reprocessado_pelo_painel'
                                and detalhe ->> 'de_novo' = 'true' and detalhe -> 'ids' ?| $2::text[])""", id_lead, [str(i) for i in ids]))

    async def religar_pausas_vencidas(self, id_lead=None) -> list[str]:
        """Desativação da IA com prazo (30 min, 2 h, 24 h) que acabou: religa, tira a etiqueta e deixa nota."""
        from app import ia_controle
        return await ia_controle.religar_vencidas(self._pool, id_lead)

    async def religar_pausas_humanas(self, id_lead=None) -> list[str]:
        """Pausa por fala da equipe que venceu: a IA volta já, tira a "🟠 IA Pausada" e marca a pendente do lead."""
        from app import ia_controle
        return await ia_controle.religar_pausas_humanas(self._pool, id_lead)

    async def conciliar_etiqueta_pausada(self) -> int:
        from app import ia_controle
        return await ia_controle.conciliar_etiqueta_pausada(self._pool)

    async def card_para_analise_manual(self, id_lead) -> int:
        from app import analise_manual
        return await analise_manual.por(self._pool, str(id_lead))

    async def conciliar_analise_manual(self) -> int:
        from app import analise_manual
        return await analise_manual.conciliar(self._pool)

    async def agendar_followup(self, id_lead, base) -> None:
        from app.followup import servico
        await servico.agendar(self._pool, id_lead, base)

    async def cancelar_followups(self, id_lead, motivo) -> None:
        from app.followup import servico
        await servico.cancelar(self._pool, id_lead, motivo)

    async def agentes_ativos_do_escritorio(self, id_escritorio):
        """Agentes ativos do escritório (id, nome, produto, config): o turno lê a mensagem do anúncio de cada produto."""
        linhas = await self._pool.fetch(
            "select id, nome, produto, config from agentesia_agentes where id_escritorio = $1::uuid and situacao = 'ativo'",
            id_escritorio)
        return [{"id": str(l["id"]), "nome": l["nome"], "produto": l["produto"], "config": _json(l["config"])}
                for l in linhas]

    async def nomes_da_equipe(self, id_escritorio) -> list[str]:
        """Nomes dos usuários ativos do escritório (o turno vê se o lead está chamando alguém da equipe pelo nome)."""
        linhas = await self._pool.fetch(
            "select nome from agentesia_usuarios where id_escritorio = $1::uuid and ativo and nome is not null",
            id_escritorio)
        return [str(l["nome"]) for l in linhas]

    async def nunca_respondeu_a_tirar(self, id_lead) -> str | None:
        """Marca (id da ação ou do evento) da última vez que o lead ganhou a etiqueta "Nunca Respondeu" e que ainda não
        foi tirada; None se não tem (pedido do dono, 13/12: lead que volta a responder perde a etiqueta)."""
        return await self._pool.fetchval(
            """with ganhou as (
                 select a.id::text marca, a.criado_em from agentesia_acoes a
                  where a.id_lead = $1::uuid and a.tipo = 'etiquetar' and a.chave_unica like '%:nunca_respondeu'
                 union all
                 select v.id::text, v.criado_em from agentesia_eventos v
                  where v.id_lead = $1::uuid and v.tipo = 'etiqueta_nunca_respondeu')
               select g.marca from ganhou g
                where not exists (select 1 from agentesia_acoes x where x.id_lead = $1::uuid
                                  and x.chave_unica = $1::text || ':nunca_respondeu_saiu:' || g.marca)
                order by g.criado_em desc limit 1""", id_lead)

    async def followup_no_dia_combinado(self, id_lead, quando, depois_de) -> None:
        from app.followup import servico
        await servico.no_dia_combinado(self._pool, id_lead, quando, depois_de)

    async def adiar_followups_ate(self, id_lead, quando, depois_de) -> None:
        from app.followup import servico
        await servico.adiar_ate(self._pool, id_lead, quando, depois_de)

    async def adiar_followups(self, id_lead, horas, depois_de) -> None:
        from app.followup import servico
        await servico.adiar(self._pool, id_lead, horas, depois_de)

    async def eventos_com_aviso(self, id_escritorio) -> set[str]:
        linhas = await self._pool.fetch(
            "select tipo_evento from agentesia_notificacoes where id_escritorio = $1::uuid and habilitada", id_escritorio)
        return {r["tipo_evento"] for r in linhas}

    async def atualizar_texto_extraido(self, id_mensagem, texto) -> None:
        if self._midia_pendente:                     # leitura terminou: tira a marca de mídia pendente junto
            await self._pool.execute(
                "update agentesia_mensagens set texto_extraido = $2, midia_pendente_desde = null where id = $1::uuid",
                id_mensagem, texto)
            return
        await self._pool.execute("update agentesia_mensagens set texto_extraido = $2 where id = $1::uuid", id_mensagem, texto)

    async def marcar_midia_pendente(self, id_mensagem) -> None:
        if self._midia_pendente:
            await self._pool.execute(
                "update agentesia_mensagens set midia_pendente_desde = now() where id = $1::uuid", id_mensagem)

    async def limpar_midia_pendente(self, id_mensagem) -> None:
        if self._midia_pendente:
            await self._pool.execute(
                "update agentesia_mensagens set midia_pendente_desde = null where id = $1::uuid", id_mensagem)

    async def nota_de_problema(self, *, id_escritorio, id_lead, tipo, texto) -> bool:
        """Nota no chat do lead sobre um problema: no máximo 1 a cada 6 h por conversa e tipo (o evento grava sempre)."""
        from app.notificacoes import fuso

        prefixo = f"{id_lead}:problema:{tipo}:"
        async with self._pool.acquire() as conexao, conexao.transaction():
            await conexao.execute("select pg_advisory_xact_lock(hashtext($1))", prefixo)    # duas mensagens juntas = uma nota
            linha = await conexao.fetchrow(
                """select min(criado_em) as primeira, max(criado_em) as ultima, count(*) as notas from agentesia_acoes
                   where id_lead = $1::uuid and tipo = 'nota' and left(chave_unica, length($2)) = $2""", id_lead, prefixo)
            if linha["ultima"] and linha["ultima"] > datetime.now(timezone.utc) - timedelta(hours=6):
                return False
            if linha["primeira"]:
                ocorrencias = await conexao.fetchval(
                    "select count(*) from agentesia_eventos where id_lead = $1::uuid and tipo = $2 and criado_em >= $3",
                    id_lead, tipo, linha["primeira"])
                texto += (f"\n\nPrimeiro aviso deste problema: {linha['primeira'].astimezone(fuso()):%d/%m %H:%M}. "
                          f"Ocorrências desde então: {ocorrencias}")
            await conexao.execute(
                """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                   values ($1::uuid, $2::uuid, 'nota', $3, $4::jsonb) on conflict (chave_unica) do nothing""",
                id_escritorio, id_lead, prefixo + str(linha["notas"] + 1), json.dumps({"texto": texto}, ensure_ascii=False))
        return True

    async def documentos_do_agente(self, id_agente) -> list[tuple[str, str]]:
        """Só os ainda sem índice (processando/erro): entram pela busca por palavras até o vetor ficar pronto."""
        linhas = await self._pool.fetch(
            """select d.nome, d.texto from agentesia_documentos d
               join agentesia_agentes a on a.id = d.id_agente and a.id_escritorio = d.id_escritorio   -- nunca de outro escritório
               where d.id_agente = $1::uuid and d.ativo and d.situacao <> 'pronto'
                 and d.tipo in ('arquivo', 'texto')             -- FAQ/objeções (virtuais) vêm da config do agente
               order by d.criado_em""", id_agente)
        return [(l["nome"], l["texto"]) for l in linhas]

    async def trechos_do_agente(self, id_agente) -> list[dict]:
        from app.conhecimento_indice import trechos_do_agente
        return await trechos_do_agente(self._pool, id_agente)

    async def registrar_lacuna(self, *, id_escritorio, id_agente, papel, pergunta, id_lead=None, id_turno=None) -> dict | None:
        from app.conhecimento_indice import registrar_lacuna
        return await registrar_lacuna(self._pool, id_escritorio=id_escritorio, id_agente=id_agente, papel=papel,
                                      pergunta=pergunta, id_lead=id_lead, id_turno=id_turno)

    async def reindexar_base(self, id_agente, modelo, dimensoes) -> int:
        from app.conhecimento_indice import marcar_para_reindexar
        return await marcar_para_reindexar(self._pool, id_agente, modelo, dimensoes)

    async def gravar_origem(self, id_lead, origem) -> bool:
        """Só o primeiro toque: não troca a origem de quem já tem."""
        return await self._pool.fetchval(
            """update agentesia_leads set origem = $2::jsonb where id = $1::uuid and origem = '{}'::jsonb returning true""",
            id_lead, json.dumps(origem, ensure_ascii=False)) is True

    async def gasto_desde(self, id_escritorio, desde) -> float:
        return float(await self._pool.fetchval(
            "select coalesce(sum(custo_usd), 0) from agentesia_chamadas_ia where id_escritorio = $1::uuid and criado_em >= $2",
            id_escritorio, desde) or 0)

    async def gravar_chamadas(self, *, id_escritorio, id_turno, chamadas: list[Chamada], id_lead=None) -> None:
        """Ponto único (app.cobranca.gravar_chamadas): tokens, US$ e, pela 007, o R$ com cotação e markup."""
        from app import cobranca
        await cobranca.gravar_chamadas(self._pool, id_escritorio=id_escritorio, chamadas=chamadas, id_turno=id_turno,
                                       id_lead=id_lead)

    async def bloqueado_por_saldo(self, id_escritorio) -> bool:
        """'Pode gastar?' do escritório (pré-pago sem saldo = bloqueado). Sem a 007, nunca bloqueia."""
        from app import cobranca
        return await cobranca.bloqueado(self._pool, id_escritorio)

    async def credito_restante(self, id_escritorio) -> float | None:
        """% dos créditos da IA que ainda restam (pré-pago). None: sem carteira, sem a 007 ou fora do pré-pago."""
        from app import cobranca
        return await cobranca.percentual_restante(self._pool, id_escritorio)

    async def midias_do_roteiro(self, id_escritorio, id_produto) -> dict[str, str]:
        """Áudios dinâmicos (migração 021): nome normalizado do marcador -> URL da mídia de hoje do escritório para o
        produto (gravação própria > áudio atual da voz pronta > nada). Cache de ~30 s por escritório e produto."""
        from app.gestao import midias_do_roteiro
        return await midias_do_roteiro.midias_do_roteiro(self._pool, id_escritorio, id_produto)

    async def nota_recente(self, id_lead, padroes, horas) -> bool:
        """Há nota deste lead com a chave num dos padrões (LIKE) nas últimas `horas`?"""
        return bool(await self._pool.fetchval(
            """select exists(select 1 from agentesia_acoes where id_lead = $1::uuid and tipo = 'nota'
                              and chave_unica like any($2::text[]) and criado_em > now() - make_interval(secs => $3))""",
            id_lead, list(padroes), float(horas) * 3600))

    async def gravar_eventos(self, *, id_escritorio, id_lead, id_turno, eventos) -> None:
        if not eventos:
            return
        await self._pool.executemany(
            """insert into agentesia_eventos (id_escritorio, id_lead, id_turno, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8::jsonb)""",
            [(id_escritorio, id_lead, id_turno, e["tipo"], e.get("gravidade", "aviso"), e.get("responsavel"),
              e.get("descricao"), _jsonb(e.get("detalhe") or {})) for e in eventos])

    async def config_crm(self, id_escritorio):
        valor = await self._pool.fetchval(
            """select config from agentesia_integracoes
               where id_escritorio = $1::uuid and tipo = 'crm' and situacao = 'ok'""", id_escritorio)
        return _json(valor) if valor is not None else None

    async def config_zapsign(self, id_escritorio):
        """Config da integração ZapSign (modelos de contrato com os campos obrigatórios); sem o token."""
        from app.contrato import assinador
        return await assinador.config(self._pool, id_escritorio)      # ZapSign ou TramitaSign: a do assinador em uso

    async def reservar_acao_feita(self, *, id_escritorio, id_lead, tipo, chave_unica, dados) -> bool:
        """Grava a ação já como 'feita' (quem chama faz o envio direto, fora da fila). False se a chave já existe (já foi
        ou vai pela fila): não envia de novo. Se o envio direto falhar, devolver_acao_para_fila põe na fila."""
        return await self._pool.fetchval(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, situacao, resultado)
               values ($1::uuid, $2::uuid, $3, $4, $5::jsonb, 'feita', '{"direto": true}'::jsonb)
               on conflict (chave_unica) do nothing returning true""",
            id_escritorio, id_lead, tipo, chave_unica, json.dumps(dados, ensure_ascii=False)) is not None

    async def devolver_acao_para_fila(self, chave_unica) -> None:
        await self._pool.execute(
            """update agentesia_acoes set situacao = 'pendente', resultado = null, proxima_em = now(), atualizado_em = now()
               where chave_unica = $1 and situacao = 'feita'""", chave_unica)

    async def enfileirar_acoes(self, *, id_escritorio, id_lead, id_turno, acoes) -> None:
        if not acoes:
            return
        await self._pool.executemany(
            """insert into agentesia_acoes (id_escritorio, id_lead, id_turno, tipo, chave_unica, dados, proxima_em)
               values ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6::jsonb, now() + make_interval(secs => $7))
               on conflict (chave_unica) do nothing""",
            [(id_escritorio, id_lead, id_turno, a["tipo"], a["chave_unica"],
              json.dumps(a["dados"], ensure_ascii=False), float(a.get("atraso_s") or 0)) for a in acoes])

    async def segredo(self, id_segredo):
        if not id_segredo:
            return None
        return await self._pool.fetchval(
            "select decrypted_secret from vault.decrypted_secrets where id = $1::uuid", id_segredo)
