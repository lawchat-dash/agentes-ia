"""Tudo que o Mensagem Agendada lê e grava no Postgres (migração 029).

Pool pequeno e próprio no app agendador (AGENTESIA_AGENDADOR_CONEXOES, padrão 2: carga em lote derrubou o banco em
11/12). No painel usa o pool que já existe. Nada de SET de sessão (pooler 6543).

Regras que vieram do sistema antigo e moram aqui:
  - cancelar é UPDATE condicional (situacao aberta no WHERE): quem decide a corrida com o motor é o Postgres;
  - reservar é `for update skip locked` em lote pequeno: mais de uma instância nunca pega o mesmo item;
  - `envio_iniciado_em` é gravado ANTES de chamar a Helena; item 'enviando' com o lock vencido e essa marca = o
    processo caiu no meio do envio → 'conferir' (nunca reenviar às cegas). Sem a marca, nunca foi tentado → volta.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timedelta
from typing import Any

import asyncpg

from app.agendador import regras

INTERROMPIDO = "o envio foi interrompido no meio (o servidor reiniciou); talvez tenha saído"
_COLUNAS_ITEM = """i.id::text, i.id_escritorio::text, i.id_execucao::text, i.passo, i.total_passos, i.id_canal_helena,
    i.tipo_canal, i.numero_canal, i.id_sessao_helena, i.id_contato_helena, i.telefone, i.nome_contato, i.tipo, i.texto,
    i.midia_url, i.midia_nome, i.id_modelo_oficial, i.nome_modelo_oficial, i.parametros, i.agendada_para, i.situacao,
    i.tentativas, i.motivo, i.id_mensagem_helena, i.enviada_em, i.entregue_em, i.lida_em, i.respondeu_em,
    i.cancelada_em, i.cancelada_por, i.origem, i.criado_por, i.criado_em, i.envio_iniciado_em"""


async def abrir_pool(url: str) -> asyncpg.Pool:
    from app.banco.postgres import _reset_do_pool
    maximo = max(1, int(os.environ.get("AGENTESIA_AGENDADOR_CONEXOES", "2") or 2))
    return await asyncpg.create_pool(url, min_size=0, max_size=maximo, statement_cache_size=0,
                                     max_inactive_connection_lifetime=300, timeout=10, command_timeout=30,
                                     reset=_reset_do_pool())


async def fechar_pool(pool: Any) -> None:
    try:
        await asyncio.wait_for(pool.close(), 5)
    except asyncio.TimeoutError:
        pool.terminate()


def _dict(linha: Any) -> dict[str, Any] | None:
    if linha is None:
        return None
    d = dict(linha)
    for chave in ("parametros", "passos", "janela"):
        if isinstance(d.get(chave), str):
            try:
                d[chave] = json.loads(d[chave])
            except ValueError:
                pass
    return d


def _lista(linhas: Any) -> list[dict[str, Any]]:
    return [_dict(l) for l in linhas]   # type: ignore[misc]


class RepoAgendador:
    def __init__(self, pool: Any) -> None:
        self.pool = pool
        self._tem: bool | None = None
        self._tem_ate = 0.0

    # ------------------------------------------------------------------------------------------ geral
    async def liberado(self) -> bool:
        """A migração 029 foi aplicada? Guardado depois do sim; sem ela, confere de novo a cada 5 min."""
        # Só o "sim" fica guardado: o "não" é conferido de novo a cada vez (consulta barata), para a tela liberar assim
        # que a migração é aplicada, sem esperar 5 min nem reiniciar o app (dono, 16/12).
        if self._tem is True:
            return True
        self._tem = bool(await self.pool.fetchval("select to_regclass('public.agentesia_agendador_itens') is not null")) or None
        return bool(self._tem)

    async def escritorio_por_conta(self, id_conta: str) -> dict[str, Any] | None:
        try:
            return _dict(await self.pool.fetchrow(
                """select id::text, nome, fuso, situacao from agentesia_escritorios where id_conta_helena = $1::uuid""",
                str(id_conta)))
        except (asyncpg.DataError, ValueError):
            return None

    async def escritorio(self, id_escritorio: str) -> dict[str, Any] | None:
        return _dict(await self.pool.fetchrow(
            "select id::text, nome, fuso, situacao, id_conta_helena::text from agentesia_escritorios where id = $1::uuid",
            id_escritorio))

    async def token(self, id_escritorio: str) -> str | None:
        from app.banco.postgres import token_helena
        async with self.pool.acquire() as conexao:
            return await token_helena(conexao, id_escritorio)

    async def token_gerado_pela_conta(self, id_escritorio: str, gerar: Any) -> str | None:
        """Escritório sem token: a conta é identificada pelo company id (id_conta_helena) e o token é gerado pelo
        parceiro (`gerar(id_conta)`), guardado no cofre e em Integrações como no cadastro do escritório (dono, 17/12).
        Trava por escritório na transação: dois servidores nunca geram dois tokens; quem chega depois lê o guardado."""
        from app.banco.postgres import token_helena
        async with self.pool.acquire() as conexao:
            async with conexao.transaction():
                await conexao.execute("select pg_advisory_xact_lock(hashtext('agentesia_token_helena:' || $1))",
                                      str(id_escritorio))
                ja = await token_helena(conexao, id_escritorio)
                if ja:
                    return ja
                conta = await conexao.fetchval(
                    "select id_conta_helena::text from agentesia_escritorios where id = $1::uuid", id_escritorio)
                if not conta:
                    return None
                token = (await gerar(conta) or "").strip()
                if not token:
                    return None
                nome = f"agentesia_helena_{id_escritorio}"
                id_segredo = await conexao.fetchval(
                    """select coalesce(
                         (select id_segredo_vault from agentesia_integracoes where id_escritorio = $1::uuid and tipo = 'helena'),
                         (select id from vault.decrypted_secrets where name = $2 limit 1))""", id_escritorio, nome)
                if id_segredo:
                    await conexao.execute("select vault.update_secret($1::uuid, $2)", id_segredo, token)
                else:
                    id_segredo = await conexao.fetchval("select vault.create_secret($1, $2)", token, nome)
                await conexao.execute(
                    """insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, final_segredo, config, situacao, testado_em)
                       values ($1::uuid, 'helena', $2::uuid, $3, '{}'::jsonb, 'ok', now())
                       on conflict (id_escritorio, tipo) do update set id_segredo_vault = excluded.id_segredo_vault,
                         final_segredo = excluded.final_segredo, situacao = 'ok', erro = null, testado_em = now()""",
                    id_escritorio, str(id_segredo), token[-4:])
                return token

    async def canais(self, id_escritorio: str) -> list[dict[str, Any]]:
        return _lista(await self.pool.fetch(
            """select c.id_canal_helena as id, c.numero_normalizado as numero, c.tipo, c.ativo,
                      to_jsonb(c) ->> 'nome_exibicao' as nome, to_jsonb(c) ->> 'tipo_helena' as tipo_helena,
                      exists(select 1 from agentesia_v_agente_canais v where v.id_canal = c.id) as tem_ia
                 from agentesia_canais c where c.id_escritorio = $1::uuid and c.id_canal_helena is not null
                order by c.ativo desc, c.criado_em""", id_escritorio))

    async def canal(self, id_escritorio: str, id_canal_helena: str) -> dict[str, Any] | None:
        return next((c for c in await self.canais(id_escritorio) if c["id"] == str(id_canal_helena)), None)

    # ------------------------------------------------------------------------------------------ modelos próprios
    async def modelos(self, id_escritorio: str) -> list[dict[str, Any]]:
        return _lista(await self.pool.fetch(
            """select id::text, nome, texto, midia_tipo, midia_url, midia_nome, criado_por, atualizado_em
                 from agentesia_agendador_modelos where id_escritorio = $1::uuid order by lower(nome)""", id_escritorio))

    async def salvar_modelo(self, id_escritorio: str, dados: dict[str, Any], id_modelo: str | None = None,
                            quem: str | None = None) -> str:
        if id_modelo:
            feito = await self.pool.fetchval(
                """update agentesia_agendador_modelos set nome = $3, texto = $4, midia_tipo = $5, midia_url = $6,
                          midia_nome = $7, atualizado_em = now()
                    where id = $1::uuid and id_escritorio = $2::uuid returning id::text""",
                id_modelo, id_escritorio, dados["nome"], dados.get("texto"), dados.get("midia_tipo"),
                dados.get("midia_url"), dados.get("midia_nome"))
            if not feito:
                raise regras.ErroAgenda("Modelo não encontrado.")
            return feito
        return await self.pool.fetchval(
            """insert into agentesia_agendador_modelos (id_escritorio, nome, texto, midia_tipo, midia_url, midia_nome, criado_por)
               values ($1::uuid, $2, $3, $4, $5, $6, $7) returning id::text""",
            id_escritorio, dados["nome"], dados.get("texto"), dados.get("midia_tipo"), dados.get("midia_url"),
            dados.get("midia_nome"), quem)

    async def apagar_modelo(self, id_escritorio: str, id_modelo: str) -> bool:
        feito = await self.pool.execute(
            "delete from agentesia_agendador_modelos where id = $1::uuid and id_escritorio = $2::uuid", id_modelo, id_escritorio)
        return feito.endswith(" 1")

    # ------------------------------------------------------------------------------------------ biblioteca de mídia
    # Dono, 16/12: o que sobe pelo agendador fica na Biblioteca de Mídia do escritório (pasta "Mensagens agendadas"),
    # conta no espaço dele e pode ser reaproveitado em outra mensagem ou sequência.
    async def uso_da_biblioteca(self, id_escritorio: str) -> int:
        return int(await self.pool.fetchval(
            """select coalesce(sum(tamanho_bytes), 0) from agentesia_biblioteca_midia where id_escritorio = $1::uuid
                  and not (coalesce(tags, '[]'::jsonb) ? 'voz_pronta')""", id_escritorio) or 0)

    async def guardar_na_biblioteca(self, id_escritorio: str, *, nome: str, tipo: str, url: str, caminho: str, mime: str,
                                    tamanho: int, pasta: str) -> str:
        return await self.pool.fetchval(
            """insert into agentesia_biblioteca_midia (id_escritorio, nome, tipo, url, caminho_storage, mime_type, tamanho_bytes,
                                                       tags, pasta)
               values ($1::uuid, $2, $3, $4, $5, $6, $7, '["mensagem_agendada"]'::jsonb, $8) returning id::text""",
            id_escritorio, nome[:200], tipo, url, caminho, mime, tamanho, pasta)

    async def midias(self, id_escritorio: str, tipo: str | None = None) -> dict[str, Any]:
        itens = _lista(await self.pool.fetch(
            """select id::text, nome, tipo, url, mime_type, tamanho_bytes, pasta, criado_em
                 from agentesia_biblioteca_midia
                where id_escritorio = $1::uuid and not (coalesce(tags, '[]'::jsonb) ? 'voz_pronta')
                  and ($2::text is null or tipo = $2)
                order by criado_em desc limit 300""", id_escritorio, tipo))
        return {"itens": itens, "usado_bytes": await self.uso_da_biblioteca(id_escritorio)}

    async def quem_usa_a_url(self, id_escritorio: str, url: str) -> str | None:
        """Sequência ou mensagem na fila que ainda manda este arquivo (para a Biblioteca não apagar link vivo)."""
        return await self.pool.fetchval(
            """select coalesce(
                 (select 'a sequência “' || nome || '”' from agentesia_agendador_sequencias
                   where id_escritorio = $1::uuid and strpos(passos::text, $2) > 0 limit 1),
                 (select 'uma mensagem agendada para ' || coalesce(nome_contato, telefone) from agentesia_agendador_itens
                   where id_escritorio = $1::uuid and midia_url = $2 and situacao in ('pendente', 'aguardando', 'enviando') limit 1),
                 (select 'o modelo “' || nome || '”' from agentesia_agendador_modelos
                   where id_escritorio = $1::uuid and midia_url = $2 limit 1))""", id_escritorio, url)

    # ------------------------------------------------------------------------------------------ sequências
    async def sequencias(self, id_escritorio: str, *, so_ativas: bool = False) -> list[dict[str, Any]]:
        return _lista(await self.pool.fetch(
            """select s.id::text, s.nome, s.descricao, s.tipo_canal, s.id_canal_helena, s.passos, s.janela, s.etiqueta,
                      s.parar_ao_responder, s.ativa, s.criado_por, s.atualizado_em,
                      (select count(*) from agentesia_agendador_execucoes e where e.id_sequencia = s.id and e.situacao = 'ativa') as ativas,
                      (select count(*) from agentesia_agendador_execucoes e where e.id_sequencia = s.id and e.situacao = 'concluida') as concluidas,
                      (select count(*) from agentesia_agendador_execucoes e where e.id_sequencia = s.id and e.situacao = 'pausada') as pausadas,
                      (select count(*) from agentesia_agendador_execucoes e where e.id_sequencia = s.id
                          and (e.situacao = 'respondeu' or e.respondeu_em is not null)) as responderam,
                      (select count(*) from agentesia_agendador_execucoes e where e.id_sequencia = s.id) as total
                 from agentesia_agendador_sequencias s
                where s.id_escritorio = $1::uuid and ($2::boolean is false or s.ativa)
                order by s.ativa desc, lower(s.nome)""", id_escritorio, so_ativas))

    async def sequencia(self, id_escritorio: str, id_sequencia: str) -> dict[str, Any] | None:
        try:
            return _dict(await self.pool.fetchrow(
                """select id::text, nome, descricao, tipo_canal, id_canal_helena, passos, janela, etiqueta, parar_ao_responder, ativa
                     from agentesia_agendador_sequencias where id = $1::uuid and id_escritorio = $2::uuid""",
                id_sequencia, id_escritorio))
        except (asyncpg.DataError, ValueError):
            return None

    async def salvar_sequencia(self, id_escritorio: str, dados: dict[str, Any], id_sequencia: str | None = None,
                               quem: str | None = None) -> str:
        args = (dados["nome"], dados.get("descricao"), dados["tipo_canal"], json.dumps(dados["passos"], ensure_ascii=False),
                json.dumps(dados.get("janela") or {}), dados.get("etiqueta"), bool(dados.get("parar_ao_responder", True)),
                bool(dados.get("ativa", True)), dados.get("id_canal_helena") or None)
        if id_sequencia:
            feito = await self.pool.fetchval(
                """update agentesia_agendador_sequencias set nome = $3, descricao = $4, tipo_canal = $5, passos = $6::jsonb,
                          janela = $7::jsonb, etiqueta = $8, parar_ao_responder = $9, ativa = $10, id_canal_helena = $11,
                          atualizado_em = now()
                    where id = $1::uuid and id_escritorio = $2::uuid returning id::text""", id_sequencia, id_escritorio, *args)
            if not feito:
                raise regras.ErroAgenda("Sequência não encontrada.")
            return feito
        return await self.pool.fetchval(
            """insert into agentesia_agendador_sequencias (id_escritorio, nome, descricao, tipo_canal, passos, janela,
                                                         etiqueta, parar_ao_responder, ativa, id_canal_helena, criado_por)
               values ($1::uuid, $2, $3, $4, $5::jsonb, $6::jsonb, $7, $8, $9, $10, $11) returning id::text""",
            id_escritorio, *args, quem)

    async def apagar_sequencia(self, id_escritorio: str, id_sequencia: str) -> bool:
        """Sequência com execução ativa não é apagada (arquive): as mensagens já agendadas continuam de qualquer jeito."""
        if await self.pool.fetchval(
                "select exists(select 1 from agentesia_agendador_execucoes where id_sequencia = $1::uuid and situacao in ('ativa', 'pausada'))",
                id_sequencia):
            raise regras.ErroAgenda("Há contatos nesta sequência agora (rodando ou pausados). Arquive em vez de apagar, ou tire os contatos.")
        feito = await self.pool.execute(
            "delete from agentesia_agendador_sequencias where id = $1::uuid and id_escritorio = $2::uuid", id_sequencia, id_escritorio)
        return feito.endswith(" 1")

    # ------------------------------------------------------------------------------------------ agendar
    async def gravar(self, itens: list[dict[str, Any]], execucao: dict[str, Any] | None = None) -> dict[str, Any]:
        """Grava a execução (se houver) e todos os itens numa transação: nunca uma sequência pela metade."""
        async with self.pool.acquire() as conexao, conexao.transaction():
            id_execucao = None
            if execucao:
                id_execucao = await conexao.fetchval(
                    """insert into agentesia_agendador_execucoes (id_escritorio, id_sequencia, nome_sequencia, id_canal_helena,
                           id_sessao_helena, id_contato_helena, telefone, nome_contato, etiqueta, parar_ao_responder, criado_por)
                       values ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11) returning id::text""",
                    execucao["id_escritorio"], execucao.get("id_sequencia"), execucao["nome_sequencia"],
                    execucao["id_canal_helena"], execucao.get("id_sessao_helena"), execucao.get("id_contato_helena"),
                    execucao["telefone"], execucao.get("nome_contato"), execucao.get("etiqueta"),
                    bool(execucao.get("parar_ao_responder", True)), execucao.get("criado_por"))
            ids = []
            for item in itens:
                ids.append(await conexao.fetchval(
                    """insert into agentesia_agendador_itens (id_escritorio, id_execucao, passo, total_passos, id_canal_helena,
                           tipo_canal, numero_canal, id_sessao_helena, id_contato_helena, telefone, nome_contato, tipo, texto,
                           midia_url, midia_nome, id_modelo_oficial, nome_modelo_oficial, parametros, agendada_para, origem,
                           criado_por)
                       values ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17,
                               $18::jsonb, $19, $20, $21) returning id::text""",
                    item["id_escritorio"], id_execucao, item.get("passo"), item.get("total_passos"), item["id_canal_helena"],
                    item["tipo_canal"], item.get("numero_canal"), item.get("id_sessao_helena"), item.get("id_contato_helena"),
                    item["telefone"], item.get("nome_contato"), item["tipo"], item.get("texto"), item.get("midia_url"),
                    item.get("midia_nome"), item.get("id_modelo_oficial"), item.get("nome_modelo_oficial"),
                    json.dumps(item.get("parametros") or {}, ensure_ascii=False), item["agendada_para"],
                    item.get("origem") or "painel", item.get("criado_por")))
        return {"id_execucao": id_execucao, "ids": ids}

    async def marcar_etiqueta_posta(self, id_execucao: str, posta: bool = True, id_contato: str | None = None) -> None:
        await self.pool.execute(
            """update agentesia_agendador_execucoes set etiqueta_posta = $2,
                      id_contato_helena = coalesce(id_contato_helena, $3) where id = $1::uuid""",
            id_execucao, posta, id_contato)

    # ------------------------------------------------------------------------------------------ consultar
    async def itens(self, id_escritorio: str, *, de: datetime | None = None, ate: datetime | None = None,
                    situacoes: list[str] | None = None, id_canal: str | None = None, id_sequencia: str | None = None,
                    busca: str | None = None, telefone: str | None = None, id_execucao: str | None = None,
                    limite: int = 100, deslocamento: int = 0) -> tuple[list[dict[str, Any]], int]:
        filtros, args = ["i.id_escritorio = $1::uuid"], [id_escritorio]

        def arg(valor: Any) -> str:
            args.append(valor)
            return f"${len(args)}"

        if de:
            filtros.append(f"i.agendada_para >= {arg(de)}")
        if ate:
            filtros.append(f"i.agendada_para < {arg(ate)}")
        if situacoes:
            filtros.append(f"i.situacao = any({arg(situacoes)}::text[])")
        if id_canal:
            filtros.append(f"i.id_canal_helena = {arg(id_canal)}")
        if id_sequencia:
            filtros.append(f"e.id_sequencia = {arg(id_sequencia)}::uuid")
        if id_execucao:
            filtros.append(f"i.id_execucao = {arg(id_execucao)}::uuid")
        if telefone:
            filtros.append(f"i.telefone = {arg(telefone)}")
        if busca:
            termo = arg(f"%{busca.strip().lower()}%")
            filtros.append(f"(lower(coalesce(i.nome_contato, '')) like {termo} or i.telefone like {termo} "
                           f"or lower(coalesce(i.texto, '')) like {termo} or lower(coalesce(e.nome_sequencia, '')) like {termo})")
        onde = " and ".join(filtros)
        total = await self.pool.fetchval(
            f"""select count(*) from agentesia_agendador_itens i
                left join agentesia_agendador_execucoes e on e.id = i.id_execucao where {onde}""", *args)
        linhas = await self.pool.fetch(
            f"""select {_COLUNAS_ITEM}, e.nome_sequencia, e.id_sequencia::text, e.situacao as situacao_execucao
                  from agentesia_agendador_itens i left join agentesia_agendador_execucoes e on e.id = i.id_execucao
                 where {onde}
                 order by case when i.situacao in ('pendente', 'aguardando', 'enviando', 'conferir') then 0 else 1 end,
                          case when i.situacao in ('pendente', 'aguardando', 'enviando', 'conferir') then i.agendada_para end asc,
                          i.agendada_para desc
                 limit {int(limite)} offset {int(deslocamento)}""", *args)
        return _lista(linhas), int(total or 0)

    async def item(self, id_escritorio: str, id_item: str) -> dict[str, Any] | None:
        try:
            return _dict(await self.pool.fetchrow(
                f"""select {_COLUNAS_ITEM}, e.nome_sequencia from agentesia_agendador_itens i
                     left join agentesia_agendador_execucoes e on e.id = i.id_execucao
                     where i.id = $1::uuid and i.id_escritorio = $2::uuid""", id_item, id_escritorio))
        except (asyncpg.DataError, ValueError):
            return None

    async def execucoes(self, id_escritorio: str, *, situacao: str | None = None, telefone: str | None = None,
                        id_sequencia: str | None = None, limite: int = 100) -> list[dict[str, Any]]:
        return _lista(await self.pool.fetch(
            """select e.id::text, e.id_sequencia::text, e.nome_sequencia, e.id_canal_helena, e.id_sessao_helena,
                      e.id_contato_helena, e.telefone, e.nome_contato, e.etiqueta, e.etiqueta_posta, e.parar_ao_responder,
                      e.situacao, e.motivo, e.criado_por, e.iniciada_em, e.terminada_em, e.pausada_em,
                      count(i.id) as total,
                      count(i.id) filter (where i.situacao = 'pausado') as faltam,
                      count(i.id) filter (where i.situacao in ('enviada', 'entregue', 'lida')) as enviadas,
                      min(i.agendada_para) filter (where i.situacao in ('pendente', 'aguardando')) as proxima
                 from agentesia_agendador_execucoes e left join agentesia_agendador_itens i on i.id_execucao = e.id
                where e.id_escritorio = $1::uuid and ($2::text is null or e.situacao = $2)
                  and ($3::text is null or e.telefone = $3) and ($4::uuid is null or e.id_sequencia = $4::uuid)
                group by e.id order by e.iniciada_em desc limit $5""",
            id_escritorio, situacao, telefone, id_sequencia, int(limite)))

    async def execucao(self, id_escritorio: str, id_execucao: str) -> dict[str, Any] | None:
        try:
            return _dict(await self.pool.fetchrow(
                """select id::text, id_escritorio::text, id_sequencia::text, nome_sequencia, id_canal_helena,
                          id_sessao_helena, id_contato_helena, telefone, nome_contato, etiqueta, etiqueta_posta,
                          parar_ao_responder, situacao, iniciada_em, pausada_em
                     from agentesia_agendador_execucoes where id = $1::uuid and id_escritorio = $2::uuid""",
                id_execucao, id_escritorio))
        except (asyncpg.DataError, ValueError):
            return None

    # ------------------------------------------------------------------------------------------ cancelar
    async def cancelar_item(self, id_escritorio: str, id_item: str, quem: str | None) -> dict[str, Any] | None:
        """Só o que ainda não saiu (pendente/aguardando). None = não cancelou (já saiu, está saindo, ou não existe)."""
        try:
            return _dict(await self.pool.fetchrow(
                f"""update agentesia_agendador_itens i set situacao = 'cancelada', cancelada_em = now(), cancelada_por = $3,
                           atualizado_em = now()
                     where i.id = $1::uuid and i.id_escritorio = $2::uuid and i.situacao in ('pendente', 'aguardando')
                     returning {_COLUNAS_ITEM}""", id_item, id_escritorio, quem))
        except (asyncpg.DataError, ValueError):
            return None

    async def resolver_conferir(self, id_escritorio: str, id_item: str, saiu: bool, quem: str | None) -> bool:
        """A equipe conferiu a conversa: saiu (enviada) ou não saiu (falhou). Só para item em 'conferir'."""
        feito = await self.pool.execute(
            """update agentesia_agendador_itens set situacao = case when $3 then 'enviada' else 'falhou' end,
                      enviada_em = case when $3 then coalesce(enviada_em, envio_iniciado_em, now()) else enviada_em end,
                      motivo = case when $3 then null else 'conferido pela equipe: não saiu' end,
                      cancelada_por = $4, atualizado_em = now()
                where id = $1::uuid and id_escritorio = $2::uuid and situacao = 'conferir'""",
            id_item, id_escritorio, saiu, quem)
        return feito.endswith(" 1")

    async def encerrar_execucao(self, id_escritorio: str, id_execucao: str, situacao: str, motivo: str | None = None,
                                quem: str | None = None) -> tuple[dict[str, Any] | None, int]:
        """Cancela o que ainda não saiu e fecha a execução. (execução, quantas canceladas); None = já estava fechada."""
        async with self.pool.acquire() as conexao, conexao.transaction():
            execucao = _dict(await conexao.fetchrow(
                """update agentesia_agendador_execucoes set situacao = $3, motivo = $4, terminada_em = now()
                    where id = $1::uuid and id_escritorio = $2::uuid and situacao in ('ativa', 'pausada')
                    returning id::text, id_escritorio::text, nome_sequencia, id_canal_helena, id_sessao_helena,
                              id_contato_helena, telefone, etiqueta, etiqueta_posta""",
                id_execucao, id_escritorio, situacao, motivo))
            if execucao is None:
                return None, 0
            feito = await conexao.execute(
                """update agentesia_agendador_itens set situacao = 'cancelada', cancelada_em = now(), cancelada_por = $2,
                          motivo = $3, atualizado_em = now()
                    where id_execucao = $1::uuid and situacao in ('pendente', 'aguardando', 'pausado')""",
                id_execucao, quem, motivo)
        return execucao, int(feito.split()[-1])

    async def pausar_execucao(self, id_escritorio: str, id_execucao: str, motivo: str, quem: str | None = None,
                              respondeu_em: datetime | None = None) -> tuple[dict[str, Any] | None, int]:
        """Pausa (dono, 17/12): o que ainda não saiu fica 'pausado', guardado para continuar. (execução, quantas
        guardadas); None = não estava ativa. respondeu_em = o contato respondeu (conta na métrica de resposta)."""
        async with self.pool.acquire() as conexao, conexao.transaction():
            execucao = _dict(await conexao.fetchrow(
                """update agentesia_agendador_execucoes set situacao = 'pausada', pausada_em = now(), motivo = $3,
                          respondeu_em = coalesce($4, respondeu_em)
                    where id = $1::uuid and id_escritorio = $2::uuid and situacao = 'ativa'
                    returning id::text, id_escritorio::text, nome_sequencia, id_canal_helena, id_sessao_helena,
                              id_contato_helena, telefone, etiqueta, etiqueta_posta""",
                id_execucao, id_escritorio, motivo, respondeu_em))
            if execucao is None:
                return None, 0
            feito = await conexao.execute(
                """update agentesia_agendador_itens set situacao = 'pausado', motivo = $2, cancelada_por = $3,
                          proxima_tentativa_em = null, atualizado_em = now()
                    where id_execucao = $1::uuid and situacao in ('pendente', 'aguardando')""",
                id_execucao, motivo, quem)
        return execucao, int(feito.split()[-1])

    async def continuar_execucao(self, id_escritorio: str, id_execucao: str, agora: datetime,
                                 reagendar: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Continua de onde parou: os passos guardados voltam à fila com os MESMOS intervalos, contados a partir de
        agora (o próximo sai no intervalo que tinha do último que saiu). `reagendar(horario, janela, fuso)` encaixa
        cada um na janela da sequência. (execução, itens com o novo horário); None = não estava pausada."""
        async with self.pool.acquire() as conexao, conexao.transaction():
            execucao = _dict(await conexao.fetchrow(
                """select e.id::text, e.id_escritorio::text, e.nome_sequencia, e.id_sessao_helena, e.id_contato_helena,
                          e.telefone, e.etiqueta, e.etiqueta_posta, e.iniciada_em, e.retomada_em, s.janela,
                          s.id is not null as tem_sequencia, x.fuso
                     from agentesia_agendador_execucoes e
                     join agentesia_escritorios x on x.id = e.id_escritorio
                     left join agentesia_agendador_sequencias s on s.id = e.id_sequencia
                    where e.id = $1::uuid and e.id_escritorio = $2::uuid and e.situacao = 'pausada' for update of e""",
                id_execucao, id_escritorio))
            if execucao is None:
                return None, []
            guardados = _lista(await conexao.fetch(
                """select id::text, passo, agendada_para from agentesia_agendador_itens
                    where id_execucao = $1::uuid and situacao = 'pausado' order by passo, agendada_para""", id_execucao))
            ultimo = await conexao.fetchval(
                """select max(agendada_para) from agentesia_agendador_itens
                    where id_execucao = $1::uuid and situacao not in ('pausado', 'cancelada')""", id_execucao)
            janela = execucao.get("janela")
            janela = json.loads(janela) if isinstance(janela, str) else (janela or {})
            if not execucao.get("tem_sequencia"):
                janela = regras.JANELA_PADRAO          # a sequência foi apagada: nunca de madrugada nem no domingo
            # a retomada anterior já deslocou os guardados: o intervalo conta dela, não do começo
            base = max(d for d in (ultimo, execucao["iniciada_em"], execucao.get("retomada_em")) if d)
            novos, anterior = [], None
            for g in guardados:
                # nunca no passado (um passo 'aguardando' pode ser anterior ao último que saiu) e sempre depois do
                # anterior: a janela não junta dois passos no mesmo minuto
                quando = reagendar(max(agora + (g["agendada_para"] - base), agora), janela, execucao.get("fuso"))
                if anterior is not None and quando <= anterior:
                    quando = reagendar(anterior + timedelta(minutes=1), janela, execucao.get("fuso"))
                anterior = quando
                novos.append({**g, "agendada_para": quando})
                await conexao.execute(
                    """update agentesia_agendador_itens set situacao = 'pendente', agendada_para = $2, motivo = null,
                              cancelada_por = null, tentativas = 0, atualizado_em = now() where id = $1::uuid""",
                    g["id"], quando)
            await conexao.execute(
                """update agentesia_agendador_execucoes set situacao = 'ativa', pausada_em = null, motivo = null,
                          terminada_em = null, retomada_em = $2 where id = $1::uuid""", id_execucao, agora)
        return execucao, novos

    async def execucoes_que_terminaram(self, limite: int = 50) -> list[dict[str, Any]]:
        """Execuções ativas sem nada por enviar: o motor fecha (concluída ou com falha), tira a etiqueta e anota."""
        return _lista(await self.pool.fetch(
            """select e.id::text, e.id_escritorio::text, e.nome_sequencia,
                      bool_or(i.situacao in ('falhou', 'conferir')) as com_falha,
                      bool_or(i.situacao in ('enviada', 'entregue', 'lida', 'conferir', 'falhou')) as alguma_saiu,
                      count(*) filter (where i.situacao = 'cancelada') as canceladas
                 from agentesia_agendador_execucoes e join agentesia_agendador_itens i on i.id_execucao = e.id
                where e.situacao = 'ativa'
                group by e.id
               having bool_and(i.situacao not in ('pendente', 'aguardando', 'enviando', 'pausado'))
                limit $1""", int(limite)))

    async def pausar_orfas(self) -> int:
        """Execução ativa com passo guardado ('pausado') e nada mais por sair: o motor desistiu de um passo porque
        a sequência pausou e ela foi retomada no meio (ou a pausa caiu no meio). Vira pausada, para a equipe reativar,
        em vez de fechar como concluída e cancelar o passo guardado."""
        feito = await self.pool.execute(
            """update agentesia_agendador_execucoes e set situacao = 'pausada', pausada_em = now(),
                      motivo = coalesce(e.motivo, 'pausada no meio do envio')
                where e.situacao = 'ativa'
                  and exists (select 1 from agentesia_agendador_itens i where i.id_execucao = e.id and i.situacao = 'pausado')
                  and not exists (select 1 from agentesia_agendador_itens i where i.id_execucao = e.id
                                   and i.situacao in ('pendente', 'aguardando', 'enviando'))""")
        return int(feito.split()[-1])

    async def execucoes_ativas_do_contato(self, id_escritorio: str, telefone: str | None,
                                          id_contato: str | None, *, com_pausadas: bool = False) -> list[dict[str, Any]]:
        if not telefone and not id_contato:
            return []
        return _lista(await self.pool.fetch(
            """select id::text, id_sequencia::text, nome_sequencia, id_sessao_helena, id_contato_helena, telefone, etiqueta,
                      etiqueta_posta, parar_ao_responder, situacao, greatest(iniciada_em, retomada_em) as iniciada_em,
                      (select min(x.enviada_em) from agentesia_agendador_itens x where x.id_execucao = e.id
                          and x.enviada_em >= greatest(e.iniciada_em, e.retomada_em)) as marco_resposta
                 from agentesia_agendador_execucoes e
                where id_escritorio = $1::uuid and (situacao = 'ativa' or ($4 and situacao = 'pausada'))
                  and (($2::text is not null and telefone = $2) or ($3::text is not null and id_contato_helena = $3))""",
            id_escritorio, telefone, id_contato, com_pausadas))

    async def etiqueta_em_uso(self, id_escritorio: str, telefone: str, etiqueta: str) -> bool:
        """Outra execução ativa ou pausada do mesmo contato usa a mesma etiqueta? Então ela fica."""
        return bool(await self.pool.fetchval(
            """select exists(select 1 from agentesia_agendador_execucoes where id_escritorio = $1::uuid and telefone = $2
                             and etiqueta = $3 and situacao in ('ativa', 'pausada'))""", id_escritorio, telefone, etiqueta))

    async def marcar_respondeu(self, id_escritorio: str, telefone: str, quando: datetime) -> int:
        """O contato respondeu depois de um envio agendado (até 7 dias): conta na métrica de resposta, só para a última
        mensagem que ele recebeu (uma resposta não vale por todas as da semana)."""
        feito = await self.pool.execute(
            """update agentesia_agendador_itens set respondeu_em = $3, atualizado_em = now()
                where respondeu_em is null and id = (
                  select id from agentesia_agendador_itens
                   where id_escritorio = $1::uuid and telefone = $2
                     and situacao in ('enviada', 'entregue', 'lida') and enviada_em < $3 and enviada_em > $3 - interval '7 days'
                   order by enviada_em desc limit 1)""",
            id_escritorio, telefone, quando)
        return int(feito.split()[-1])

    # ------------------------------------------------------------------------------------------ motor
    async def recuperar_presos(self) -> dict[str, int]:
        """'enviando' com o lock vencido: o processo caiu. Sem a marca de início, nunca foi tentado (volta para a fila);
        com a marca, ninguém sabe se saiu ('conferir', nunca reenvio)."""
        voltou = await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'pendente', reservado_ate = null, atualizado_em = now(),
                      tentativas = greatest(tentativas - 1, 0)
                where situacao = 'enviando' and reservado_ate < now() and envio_iniciado_em is null""")
        conferir = await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'conferir', motivo = $1, atualizado_em = now()
                where situacao = 'enviando' and reservado_ate < now() and envio_iniciado_em is not null""", INTERROMPIDO)
        return {"voltaram": int(voltou.split()[-1]), "conferir": int(conferir.split()[-1])}

    async def reservar(self, limite: int, lock_minutos: int) -> list[dict[str, Any]]:
        """Pega até `limite` itens vencidos de escritórios ativos, de forma atômica (for update skip locked)."""
        return _lista(await self.pool.fetch(
            f"""with alvo as (
                  select i.id from agentesia_agendador_itens i
                    join agentesia_escritorios es on es.id = i.id_escritorio and es.situacao = 'ativo'
                   where i.situacao in ('pendente', 'aguardando') and i.agendada_para <= now()
                     and (i.proxima_tentativa_em is null or i.proxima_tentativa_em <= now())
                   order by i.agendada_para limit $1
                   for update of i skip locked)
                update agentesia_agendador_itens i set situacao = 'enviando', tentativas = i.tentativas + 1,
                       reservado_ate = now() + make_interval(mins => $2), envio_iniciado_em = null, atualizado_em = now()
                  from alvo where i.id = alvo.id
                returning {_COLUNAS_ITEM},
                          (select fuso from agentesia_escritorios where id = i.id_escritorio) as fuso,
                          (select e.parar_ao_responder from agentesia_agendador_execucoes e where e.id = i.id_execucao) as parar_ao_responder,
                          (select (select min(x.enviada_em) from agentesia_agendador_itens x where x.id_execucao = e.id
                          and x.enviada_em >= greatest(e.iniciada_em, e.retomada_em)) from agentesia_agendador_execucoes e where e.id = i.id_execucao) as marco_resposta,
                          (select e.situacao from agentesia_agendador_execucoes e where e.id = i.id_execucao) as situacao_execucao""",
            int(limite), int(lock_minutos)))

    async def cancelar_reservado(self, id_item: str, motivo: str) -> None:
        """O motor desistiu do item antes de chamar a Helena (o contato respondeu): nada saiu."""
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'cancelada', motivo = $2, cancelada_em = now(), reservado_ate = null,
                      atualizado_em = now()
                where id = $1::uuid and situacao = 'enviando' and envio_iniciado_em is null""", id_item, motivo[:500])

    async def guardar_reservado(self, id_item: str, motivo: str) -> None:
        """O motor desistiu do item antes de chamar a Helena porque a sequência pausou: ele fica guardado ('pausado')
        e volta quando a equipe continuar. Nada saiu."""
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'pausado', motivo = $2, reservado_ate = null, atualizado_em = now()
                where id = $1::uuid and situacao = 'enviando' and envio_iniciado_em is null""", id_item, motivo[:500])

    async def marcar_iniciado(self, id_item: str) -> bool:
        """A intenção de enviar, gravada ANTES da Helena. Não gravou = não envia."""
        async with self.pool.acquire() as conexao, conexao.transaction():
            situacao = await conexao.fetchval(
                """select e.situacao from agentesia_agendador_itens i
                     join agentesia_agendador_execucoes e on e.id = i.id_execucao
                    where i.id = $1::uuid for share of e""", id_item)
            if situacao == "pausada":           # o contato respondeu agora há pouco: guarda, não envia
                await conexao.execute(
                    """update agentesia_agendador_itens set situacao = 'pausado', motivo = 'a sequência foi pausada',
                              reservado_ate = null, atualizado_em = now()
                        where id = $1::uuid and situacao = 'enviando' and envio_iniciado_em is null""", id_item)
                return False
            if situacao not in (None, "ativa"):  # tiraram o contato da sequência com o passo já reservado: não envia
                await conexao.execute(
                    """update agentesia_agendador_itens set situacao = 'cancelada', motivo = 'a sequência foi cancelada',
                              cancelada_em = now(), reservado_ate = null, atualizado_em = now()
                        where id = $1::uuid and situacao = 'enviando' and envio_iniciado_em is null""", id_item)
                return False
            feito = await conexao.execute(
                """update agentesia_agendador_itens set envio_iniciado_em = now(), atualizado_em = now()
                    where id = $1::uuid and situacao = 'enviando'""", id_item)
        return feito.endswith(" 1")

    async def marcar_enviado(self, id_item: str, id_mensagem: str | None) -> None:
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'enviada', enviada_em = now(), id_mensagem_helena = $2,
                      motivo = null, reservado_ate = null, atualizado_em = now()
                where id = $1::uuid and situacao in ('enviando', 'conferir')""", id_item, id_mensagem)

    async def marcar_conferir(self, id_item: str, motivo: str, id_mensagem: str | None = None) -> None:
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'conferir', motivo = $2, reservado_ate = null,
                      id_mensagem_helena = coalesce($3, id_mensagem_helena), atualizado_em = now()
                where id = $1::uuid and situacao = 'enviando'""", id_item, motivo[:500], id_mensagem)

    async def marcar_falha(self, id_item: str, motivo: str) -> None:
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'falhou', motivo = $2, reservado_ate = null, atualizado_em = now()
                where id = $1::uuid and situacao = 'enviando'""", id_item, motivo[:500])

    async def adiar(self, id_item: str, motivo: str, espera_segundos: int) -> None:
        """Instabilidade do outro lado: volta para a fila mais tarde (nada saiu)."""
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'aguardando', motivo = $2, reservado_ate = null,
                      envio_iniciado_em = null, proxima_tentativa_em = now() + make_interval(secs => $3), atualizado_em = now()
                where id = $1::uuid and situacao = 'enviando'""", id_item, motivo[:500], int(espera_segundos))

    async def devolver(self, id_item: str) -> None:
        """Não chegou a tentar (sem marca de início): volta para a fila sem gastar tentativa."""
        await self.pool.execute(
            """update agentesia_agendador_itens set situacao = 'pendente', reservado_ate = null,
                      tentativas = greatest(tentativas - 1, 0), atualizado_em = now()
                where id = $1::uuid and situacao = 'enviando' and envio_iniciado_em is null""", id_item)

    async def atualizar_entrega(self, id_escritorio: str, id_mensagem: str, status: str, motivo: str | None = None) -> int:
        """Status da Helena (MESSAGE_UPDATED ou consulta): DELIVERED → entregue, READ → lida, FAILED → falhou."""
        status = str(status or "").upper()
        if status == "DELIVERED":
            sql = """update agentesia_agendador_itens set situacao = 'entregue', entregue_em = coalesce(entregue_em, now()),
                            atualizado_em = now()
                      where id_escritorio = $1::uuid and id_mensagem_helena = $2 and situacao in ('enviada', 'conferir')"""
            args: tuple[Any, ...] = (id_escritorio, id_mensagem)
        elif status in ("READ", "PLAYED"):
            sql = """update agentesia_agendador_itens set situacao = 'lida', lida_em = coalesce(lida_em, now()),
                            entregue_em = coalesce(entregue_em, now()), atualizado_em = now()
                      where id_escritorio = $1::uuid and id_mensagem_helena = $2 and situacao in ('enviada', 'entregue', 'conferir')"""
            args = (id_escritorio, id_mensagem)
        elif status == "FAILED":
            sql = """update agentesia_agendador_itens set situacao = 'falhou', motivo = $3, atualizado_em = now()
                      where id_escritorio = $1::uuid and id_mensagem_helena = $2 and situacao in ('enviada', 'conferir')"""
            args = (id_escritorio, id_mensagem, f"o WhatsApp não entregou: {motivo or 'sem motivo'}"[:500])
        else:
            return 0
        feito = await self.pool.execute(sql, *args)
        return int(feito.split()[-1])

    async def sem_confirmacao(self, limite: int = 30) -> list[dict[str, Any]]:
        """Enviadas nas últimas 6 h sem entrega confirmada (reserva do webhook de status)."""
        return _lista(await self.pool.fetch(
            """select id::text, id_escritorio::text, id_mensagem_helena from agentesia_agendador_itens
                where situacao = 'enviada' and id_mensagem_helena is not null
                  and enviada_em between now() - interval '6 hours' and now() - interval '2 minutes'
                order by enviada_em limit $1""", int(limite)))

    async def escritorios_com_sequencia_ativa(self) -> list[str]:
        return [r["id"] for r in await self.pool.fetch(
            """select distinct id_escritorio::text as id from agentesia_agendador_execucoes
                where situacao = 'ativa' and parar_ao_responder""")]

    # ------------------------------------------------------------------------------------------ números
    async def resultados_da_sequencia(self, id_escritorio: str, id_sequencia: str) -> dict[str, Any]:
        """O detalhe de UMA sequência: execuções por situação e, por passo, quantas saíram, foram lidas e tiveram resposta."""
        execucoes = {r["situacao"]: int(r["n"]) for r in await self.pool.fetch(
            """select situacao, count(*) as n from agentesia_agendador_execucoes
                where id_escritorio = $1::uuid and id_sequencia = $2::uuid group by situacao""", id_escritorio, id_sequencia)}
        passos = _lista(await self.pool.fetch(
            """select i.passo,
                      count(*) filter (where i.situacao in ('pendente', 'aguardando', 'enviando')) as na_fila,
                      count(*) filter (where i.situacao in ('enviada', 'entregue', 'lida')) as enviadas,
                      count(*) filter (where i.situacao = 'lida') as lidas,
                      count(*) filter (where i.respondeu_em is not null) as responderam,
                      count(*) filter (where i.situacao in ('falhou', 'conferir')) as problemas,
                      count(*) filter (where i.situacao = 'cancelada') as canceladas
                 from agentesia_agendador_itens i join agentesia_agendador_execucoes e on e.id = i.id_execucao
                where i.id_escritorio = $1::uuid and e.id_sequencia = $2::uuid and i.passo is not null
                group by i.passo order by i.passo""", id_escritorio, id_sequencia))
        return {"execucoes": execucoes,
                "passos": [{k: int(v or 0) for k, v in p.items()} for p in passos]}

    async def metricas(self, id_escritorio: str, desde: datetime) -> dict[str, Any]:
        cont = _dict(await self.pool.fetchrow(
            """select count(*) filter (where agendada_para >= $2) as agendadas,
                      count(*) filter (where situacao in ('enviada', 'entregue', 'lida') and enviada_em >= $2) as enviadas,
                      count(*) filter (where situacao in ('entregue', 'lida') and enviada_em >= $2) as entregues,
                      count(*) filter (where situacao = 'lida' and enviada_em >= $2) as lidas,
                      count(*) filter (where respondeu_em is not null and enviada_em >= $2) as responderam,
                      count(*) filter (where situacao = 'falhou' and agendada_para >= $2) as falharam,
                      count(*) filter (where situacao = 'cancelada' and agendada_para >= $2) as canceladas,
                      count(*) filter (where situacao in ('pendente', 'aguardando')) as na_fila,
                      count(*) filter (where situacao in ('pendente', 'aguardando') and agendada_para < now() + interval '24 hours') as proximas_24h,
                      count(*) filter (where situacao in ('conferir', 'falhou') and atualizado_em >= now() - interval '7 days') as problemas,
                      round(avg(extract(epoch from (enviada_em - agendada_para))) filter (where enviada_em >= $2)) as atraso_medio_s
                 from agentesia_agendador_itens where id_escritorio = $1::uuid""", id_escritorio, desde)) or {}
        seq = _dict(await self.pool.fetchrow(
            """select count(*) filter (where situacao = 'ativa') as ativas,
                      count(*) filter (where situacao = 'concluida' and terminada_em >= $2) as concluidas,
                      count(*) filter (where situacao = 'pausada') as pausadas,
                      count(*) filter (where (situacao = 'respondeu' and terminada_em >= $2) or respondeu_em >= $2) as responderam,
                      count(*) filter (where situacao = 'cancelada' and terminada_em >= $2) as canceladas,
                      count(*) filter (where iniciada_em >= $2) as iniciadas
                 from agentesia_agendador_execucoes where id_escritorio = $1::uuid""", id_escritorio, desde)) or {}
        por_dia = _lista(await self.pool.fetch(
            """select (enviada_em at time zone 'America/Sao_Paulo')::date as dia, count(*) as enviadas,
                      count(*) filter (where respondeu_em is not null) as responderam
                 from agentesia_agendador_itens
                where id_escritorio = $1::uuid and enviada_em >= $2 and situacao in ('enviada', 'entregue', 'lida')
                group by 1 order by 1""", id_escritorio, desde))
        passo_resposta = _lista(await self.pool.fetch(
            """select passo, count(*) as responderam from agentesia_agendador_itens
                where id_escritorio = $1::uuid and respondeu_em is not null and passo is not null and enviada_em >= $2
                group by passo order by passo""", id_escritorio, desde))
        return {"mensagens": {k: int(v or 0) for k, v in cont.items()}, "sequencias": {k: int(v or 0) for k, v in seq.items()},
                "por_dia": [{"dia": str(d["dia"]), "enviadas": int(d["enviadas"]), "responderam": int(d["responderam"])}
                            for d in por_dia],
                "resposta_por_passo": [{"passo": int(p["passo"]), "responderam": int(p["responderam"])} for p in passo_resposta]}
