"""Relatório de atendimento (Superadmin > Configurações): a fila, a revisão guardada e o PDF que a equipe baixa e manda ao cliente.

Um relatório é conta + tipo + período e mora numa linha de agentesia_relatorios_atendimento (migração 039): os dados, o que foi mudado
na revisão e o PDF. Cada tipo entra em TIPOS com duas funções:

  montar(pool, conta, de, ate, avisar) -> dict      busca e calcula; avisar(etapa, feito, total) conta o andamento
  desenhar(dados) -> bytes                          o PDF; pode ser async

A geração roda dentro do painel, um relatório por vez. A cada passo a linha ganha a hora (batida): se uma versão nova subir no
meio, quem abrir a tela depois retoma de onde parou, sem ler de novo o que já foi lido. Nada daqui é enviado a ninguém.
"""

from __future__ import annotations

import asyncio
import inspect
import io
import json
import logging
from dataclasses import dataclass
from datetime import date
from typing import Any, Awaitable, Callable

log = logging.getLogger("agentesia.relatorios_atendimento")

SEM_TABELA = "O relatório de atendimento ainda não foi liberado: aplique a migração db/migracoes/039_agentesia_relatorios_atendimento.sql."
SEM_SINAL_S = 120                # sem batida por este tempo: a geração morreu com o processo e pode ser retomada
BATER_A_CADA_S = 25
MAX_TENTATIVAS = 3
VIVAS = ("na_fila", "gerando")


@dataclass(frozen=True)
class Tipo:
    nome: str
    arquivo: str                                            # começo do nome do arquivo baixado
    montar: Callable[..., Awaitable[dict[str, Any]]]
    desenhar: Callable[[dict[str, Any]], Any]
    resumo: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] = lambda dados, edicoes: {}
    revisar: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None       # None: a tela mostra só o PDF
    com_leitura: bool = False                               # lê conversas com IA: aceita anterior, guardar e com_leitura


def _atendimento() -> Tipo:
    from app.gestao import atendimento_pdf, atendimento_relatorio as r
    return Tipo("Atendimento", "Relatório de atendimento", r.montar, atendimento_pdf.desenhar, r.resumo, r.para_revisar, com_leitura=True)


# O tipo novo entra aqui com uma linha. A função só é chamada na hora de usar: um tipo com defeito não derruba os outros.
TIPOS: dict[str, Callable[[], Tipo]] = {"atendimento": _atendimento}
NOMES = {"atendimento": "Atendimento"}


class Cancelado(Exception):
    """A linha saiu de "gerando" (cancelaram, apagaram ou outro servidor assumiu): para sem gravar."""


def _j(valor: Any) -> Any:
    return json.loads(valor) if isinstance(valor, str) else valor


def _texto(valor: Any) -> str:
    return json.dumps(_guardavel(valor), ensure_ascii=False, default=str)


def _guardavel(v: Any) -> Any:
    """O Postgres não guarda o caractere nulo nem metade de um emoji em jsonb; os dois aparecem em texto lido de PDF e imagem."""
    if isinstance(v, str):
        return v.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(v, dict):
        return {_guardavel(k): _guardavel(x) for k, x in v.items()}
    return [_guardavel(x) for x in v] if isinstance(v, (list, tuple)) else v


_CABECALHO = """r.id, r.id_escritorio::text as conta, e.nome as conta_nome, r.tipo, r.de, r.ate, r.situacao, r.opcoes, r.andamento, r.resumo, r.custo,
                r.paginas, r.erro, r.criado_em, r.concluido_em, r.edicoes <> '{}'::jsonb as editado, r.dados is not null as tem_dados,
                r.situacao = 'gerando' and coalesce(r.batida, r.atualizado_em) < now() - make_interval(secs => %d) as parado, u.nome as criado_por""" % SEM_SINAL_S
_DE_ONDE = """from agentesia_relatorios_atendimento r join agentesia_escritorios e on e.id = r.id_escritorio
              left join agentesia_usuarios u on u.id = r.criado_por"""


def _cabecalho(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("opcoes", "andamento", "resumo", "custo"):
        d[k] = _j(d[k])
    for k in ("de", "ate", "criado_em", "concluido_em"):
        d[k] = d[k].isoformat() if d[k] else None
    return d | {"tipo_nome": NOMES.get(d["tipo"], d["tipo"])}


async def listar(con: Any, limite: int = 200) -> list[dict[str, Any]]:
    return [_cabecalho(r) for r in await con.fetch(f"select {_CABECALHO} {_DE_ONDE} order by r.criado_em desc, r.id desc limit $1", limite)]


async def cabecalho(con: Any, id_relatorio: int) -> dict[str, Any] | None:
    r = await con.fetchrow(f"select {_CABECALHO} {_DE_ONDE} where r.id = $1", id_relatorio)
    return _cabecalho(r) if r else None


async def buscar(con: Any, id_relatorio: int) -> dict[str, Any] | None:
    """O relatório inteiro, com os dados e as edições (sem o PDF)."""
    r = await con.fetchrow("""select id, id_escritorio::text as id_escritorio, tipo, de, ate, situacao, opcoes, dados, parcial, edicoes
                                from agentesia_relatorios_atendimento where id = $1""", id_relatorio)
    if r is None:
        return None
    return dict(r) | {k: _j(r[k]) for k in ("opcoes", "dados", "parcial", "edicoes")}


async def pedir(con: Any, conta: str, tipo: str, de: date, ate: date, opcoes: dict[str, Any], usuario: str | None) -> tuple[int, bool]:
    """(id, é novo). Conta, tipo e período têm uma linha só: pedir de novo devolve a que já existe, sem mexer nela."""
    novo = await con.fetchval("""insert into agentesia_relatorios_atendimento (id_escritorio, tipo, de, ate, opcoes, criado_por)
                                 values ($1::uuid, $2, $3, $4, $5::jsonb, $6::uuid)
                                 on conflict (id_escritorio, tipo, de, ate) do nothing returning id""", conta, tipo, de, ate, _texto(opcoes), usuario)
    if novo is not None:
        return novo, True
    return await con.fetchval("select id from agentesia_relatorios_atendimento where id_escritorio = $1::uuid and tipo = $2 and de = $3 and ate = $4",
                              conta, tipo, de, ate), False


async def de_novo(con: Any, id_relatorio: int, opcoes: dict[str, Any] | None = None) -> bool:
    """Põe na fila outra vez. O que já foi lido e o que foi editado continuam valendo."""
    return bool(await con.fetchval("""update agentesia_relatorios_atendimento set situacao = 'na_fila', tentativas = 0, erro = null, andamento = '{}'::jsonb,
                                             batida = null, opcoes = coalesce($2::jsonb, opcoes), atualizado_em = now()
                                       where id = $1 and (situacao not in ('na_fila', 'gerando') or coalesce(batida, atualizado_em) < now() - make_interval(secs => $3))
                                       returning id""", id_relatorio, _texto(opcoes) if opcoes is not None else None, SEM_SINAL_S))


async def cancelar(con: Any, id_relatorio: int) -> str | None:
    """Para a geração. Se já havia um relatório pronto antes, ele volta; se não, a linha sai da lista."""
    if await con.fetchval("""update agentesia_relatorios_atendimento set situacao = 'para_revisar', erro = null, andamento = '{}'::jsonb, atualizado_em = now()
                              where id = $1 and situacao in ('na_fila', 'gerando') and concluido_em is not null returning id""", id_relatorio):
        return "voltou"
    if await con.fetchval("delete from agentesia_relatorios_atendimento where id = $1 and situacao in ('na_fila', 'gerando') returning id", id_relatorio):
        return "apagado"
    return None


async def guardar(con: Any, id_relatorio: int, dados: dict[str, Any], pdf: bytes, vez: int | None = None) -> bool:
    """O relatório fechado (pela geração ou pela leitura feita no Claude Code) entra na linha, para revisar. `vez` é a senha da geração."""
    linha = await con.fetchrow("select tipo, edicoes from agentesia_relatorios_atendimento where id = $1", id_relatorio)
    if linha is None:
        return False
    tipo, edicoes = TIPOS[linha["tipo"]](), _j(linha["edicoes"]) or {}
    if edicoes:                                             # o PDF que chegou pode não ter as edições
        pdf = await desenhar(tipo, dados, edicoes)
    leitura = dados.get("leitura") if isinstance(dados.get("leitura"), dict) else {}
    return bool(await con.fetchval(
        """update agentesia_relatorios_atendimento set situacao = 'para_revisar', dados = $2::jsonb, parcial = null,
                  pdf = case when edicoes = $8::jsonb then $3::bytea end, paginas = case when edicoes = $8::jsonb then $4::int end, resumo = $5::jsonb, custo = $6::jsonb,
                  erro = null, andamento = '{}'::jsonb, atualizado_em = now(), concluido_em = now()
            where id = $1 and ($7::int is null or (situacao = 'gerando' and vez = $7)) returning id""",
        id_relatorio, await asyncio.to_thread(_texto, dados), pdf, await asyncio.to_thread(contar_paginas, pdf), _texto(tipo.resumo(dados, edicoes)),
        _texto(leitura["custo"]) if leitura.get("custo") else None, vez, _texto(edicoes)))


async def guardar_edicoes(con: Any, id_relatorio: int, edicoes: dict[str, Any], antes: dict[str, Any] | None = None) -> bool:
    """Com `antes`, só grava se ninguém mudou a revisão desde então.
    O PDF guardado deixa de valer: desenha de novo quando alguém abrir. Editou depois de aprovar, volta para revisar."""
    linha = await con.fetchrow("select tipo, dados from agentesia_relatorios_atendimento where id = $1 and situacao in ('para_revisar', 'pronto')", id_relatorio)
    if linha is None or linha["dados"] is None:
        return False
    resumo = TIPOS[linha["tipo"]]().resumo(_j(linha["dados"]), edicoes)
    return bool(await con.fetchval(
        """update agentesia_relatorios_atendimento set edicoes = $2::jsonb, resumo = $3::jsonb, pdf = null, paginas = null, situacao = 'para_revisar', atualizado_em = now()
            where id = $1 and situacao in ('para_revisar', 'pronto') and ($4::jsonb is null or edicoes = $4::jsonb) returning id""",
        id_relatorio, _texto(edicoes), _texto(resumo), _texto(antes) if antes is not None else None))


async def arquivo(con: Any, id_relatorio: int) -> bytes | None:
    """O PDF guardado; se a revisão mudou alguma coisa, desenha e guarda."""
    r = await con.fetchrow("select tipo, pdf, atualizado_em from agentesia_relatorios_atendimento where id = $1", id_relatorio)
    if r is None:
        return None
    if r["pdf"] is not None:
        return r["pdf"]
    completo = await buscar(con, id_relatorio)
    if completo is None or not completo["dados"] or completo["situacao"] in VIVAS:
        return None
    pdf = await desenhar(TIPOS[r["tipo"]](), completo["dados"], completo["edicoes"] or {})
    # só grava se ninguém editou enquanto desenhava
    await con.execute("update agentesia_relatorios_atendimento set pdf = $2, paginas = $3 where id = $1 and atualizado_em = $4",
                      id_relatorio, pdf, await asyncio.to_thread(contar_paginas, pdf), r["atualizado_em"])
    return pdf


# ------------------------------------------------------------------ desenho
def contar_paginas(pdf: bytes) -> int | None:
    from pypdf import PdfReader
    try:
        return len(PdfReader(io.BytesIO(pdf)).pages)
    except Exception:                                       # noqa: BLE001 — a conta de páginas é só informação
        return None


_desenhando = asyncio.Semaphore(1)


async def desenhar(tipo: Tipo, dados: dict[str, Any], edicoes: dict[str, Any]) -> bytes:
    completo = {**dados, "edicoes": edicoes}
    async with _desenhando:                                 # um por vez: o desenho usa memória, o painel atende todo mundo
        if inspect.iscoroutinefunction(tipo.desenhar):
            return await tipo.desenhar(completo)
        return await asyncio.to_thread(tipo.desenhar, completo)


# ------------------------------------------------------------------ a fila
_trabalho: asyncio.Task[None] | None = None


def acordar(pool: Any) -> None:
    """Começa a trabalhar na fila, se ninguém estiver trabalhando neste servidor."""
    global _trabalho
    if _trabalho is None or _trabalho.done():
        _trabalho = asyncio.create_task(_trabalhar(pool))


async def _trabalhar(pool: Any) -> None:
    try:
        while (linha := await _pegar(pool)) is not None:
            await _gerar(pool, linha)
    except Exception:                                       # noqa: BLE001 — a próxima abertura da tela tenta de novo
        log.exception("relatório de atendimento: a fila parou")


async def _pegar(pool: Any) -> dict[str, Any] | None:
    await pool.execute("""update agentesia_relatorios_atendimento set situacao = case when concluido_em is null then 'erro' else 'para_revisar' end, atualizado_em = now(),
                                  erro = 'A geração parou no meio mais de uma vez. Tente de novo.'
                           where situacao = 'gerando' and tentativas >= $1 and coalesce(batida, atualizado_em) < now() - make_interval(secs => $2)""",
                       MAX_TENTATIVAS, SEM_SINAL_S)
    r = await pool.fetchrow("""update agentesia_relatorios_atendimento set situacao = 'gerando', batida = now(), tentativas = tentativas + 1, vez = vez + 1, atualizado_em = now()
                                where id = (select id from agentesia_relatorios_atendimento
                                             where situacao = 'na_fila' or (situacao = 'gerando' and coalesce(batida, atualizado_em) < now() - make_interval(secs => $1))
                                             order by criado_em limit 1 for update skip locked)
                                returning id, id_escritorio::text as conta, tipo, de, ate, opcoes, vez, coalesce(parcial, dados) as anterior""", SEM_SINAL_S)
    return dict(r) | {k: _j(r[k]) for k in ("opcoes", "anterior")} if r else None


async def _bater(pool: Any, id_relatorio: int, vez: int, andamento: dict[str, Any] | None = None) -> None:
    """`vez` sobe a cada retomada: se outro servidor assumiu, este para em vez de ler (e pagar) junto."""
    vivo = await pool.fetchval("""update agentesia_relatorios_atendimento set batida = now(), andamento = coalesce($2::jsonb, andamento)
                                   where id = $1 and situacao = 'gerando' and vez = $3 returning id""", id_relatorio, _texto(andamento) if andamento else None, vez)
    if vivo is None:
        raise Cancelado


async def _gerar(pool: Any, linha: dict[str, Any]) -> None:
    id_, vez, trabalho = linha["id"], linha["vez"], asyncio.create_task(_montar(pool, linha))

    async def pulso() -> None:
        while True:
            await asyncio.sleep(BATER_A_CADA_S)
            try:
                await _bater(pool, id_, vez)
            except Cancelado:                               # cancelaram durante uma espera longa: não gasta mais nada
                trabalho.cancel()
                return
            except Exception:                               # noqa: BLE001 — banco fora do ar por um instante
                log.warning("relatório %s: sem conseguir marcar a hora", id_)

    coracao = asyncio.create_task(pulso())
    try:
        await trabalho
    except (Cancelado, asyncio.CancelledError):
        trabalho.cancel()
        if (eu := asyncio.current_task()) is not None and eu.cancelling():
            raise                                           # o servidor está saindo: a linha fica "gerando" e o próximo retoma
        log.info("relatório %s cancelado", id_)
    except Exception as erro:                               # noqa: BLE001 — um relatório com defeito não trava a fila
        log.exception("relatório %s falhou", id_)
        await pool.execute("update agentesia_relatorios_atendimento set situacao = case when concluido_em is null then 'erro' else 'para_revisar' end, erro = $2, "
                           "atualizado_em = now() where id = $1 and situacao = 'gerando' and vez = $3", id_, explicar(erro), vez)
    finally:
        coracao.cancel()


async def _montar(pool: Any, linha: dict[str, Any]) -> None:
    id_, vez, tipo, extra = linha["id"], linha["vez"], TIPOS[linha["tipo"]](), {}

    async def avisar(etapa: str, feito: int = 0, total: int = 0) -> None:
        await _bater(pool, id_, vez, {"etapa": etapa, "feito": feito, "total": total})

    async def guardar_parte(parte: dict[str, Any]) -> None:          # à parte: se cancelarem, a versão pronta está inteira
        await pool.execute("update agentesia_relatorios_atendimento set parcial = $2::jsonb, batida = now() where id = $1 and situacao = 'gerando' and vez = $3",
                           id_, await asyncio.to_thread(_texto, parte), vez)

    if tipo.com_leitura:
        extra = {"anterior": linha["anterior"], "guardar": guardar_parte, "com_leitura": (linha["opcoes"] or {}).get("com_leitura", True)}
    dados = await tipo.montar(pool, linha["conta"], linha["de"], linha["ate"], avisar, **extra)
    await avisar("Montando o PDF")
    pdf = await desenhar(tipo, dados, {})
    await _bater(pool, id_, vez)                                 # cancelado enquanto desenhava: não guarda
    if not await guardar(pool, id_, dados, pdf, vez):
        raise Cancelado


def explicar(erro: Exception) -> str:
    if type(erro) is ValueError and str(erro):                        # os nossos, já escritos para a tela
        return str(erro)[:300]
    if isinstance(erro, KeyError) and erro.args and erro.args[0] in NOMES:
        return f"O relatório de {NOMES[erro.args[0]].lower()} ainda não está pronto."
    return f"Não deu para montar o relatório ({type(erro).__name__}). Tente de novo; se repetir, veja o log do painel."
