"""Quem trabalha nos relatórios em PDF. Roda no app do painel, que tem o navegador; o atendimento (app ia) não passa por aqui.

Um relatório por vez, reservado no banco por alguns minutos: se o servidor reiniciar no meio, o próximo retoma. Primeiro o que
só falta imprimir (segundos), depois o que falta calcular (um ou dois minutos).

  rodar()    o laço do painel: a fila, o sábado, a coleta de imagem (de hora em hora) e a limpeza dos PDFs antigos
  acordar()  as rotas chamam depois de gravar, para ninguém esperar o próximo minuto
"""

from __future__ import annotations

import asyncio
import io
import logging
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.relatorio_pdf import banco, navegador
from app.relatorio_pdf.tipos import TIPOS

log = logging.getLogger("agentesia.relatorio_pdf")

INTERVALO_S = 30
RESERVA = "interval '4 minutes'"         # mais que o maior passo sem aviso (imprimir: 2 minutos)
MAX_TENTATIVAS = 3
GUARDAR_PDF_DIAS = 14                    # depois disso o PDF sai do banco; ao abrir, imprime de novo
HORA_DE_GERAR = 5                        # sábado de madrugada, com pouca gente no sistema
COLETA_S, COLETA_POR_VEZ = 3600, 6
GERAR_A_CADA_S = 1800                    # no sábado, de quanto em quanto tempo procura conta que ainda não tem o da semana
ERROS_DO_AUTOMATICO = 3                  # depois disso fica para a equipe mandar

_acordar: asyncio.Event | None = None
_avulso: asyncio.Task[Any] | None = None


def acordar(pool: Any) -> None:
    """Chama o laço agora. Sem laço neste processo (servidor de desenvolvimento), trabalha aqui mesmo se houver navegador."""
    global _avulso
    if _acordar is not None:
        _acordar.set()
    elif navegador.disponivel() and (_avulso is None or _avulso.done()):
        _avulso = asyncio.create_task(trabalhar(pool))


# ------------------------------------------------------------------ um relatório
async def _pegar(pool: Any) -> dict[str, Any] | None:
    linha = await pool.fetchrow(
        f"""update agentesia_relatorios_pdf set ocupado_ate = now() + {RESERVA}, tentativas = tentativas + 1,
                   situacao = case when situacao = 'na_fila' then 'gerando' else situacao end
             where id = (select id from agentesia_relatorios_pdf
                          where (ocupado_ate is null or ocupado_ate < now()) and tentativas < {MAX_TENTATIVAS}
                            and (situacao in ('na_fila', 'gerando') or (situacao <> 'erro' and dados is not null and pdf_versao is distinct from versao))
                          order by situacao in ('na_fila', 'gerando'), criado_em for update skip locked limit 1)
         returning id::text, id_escritorio::text, tipo, de, ate, investimento::float8, situacao, versao, tentativas""")
    return dict(linha) if linha else None


async def _calcular(pool: Any, r: dict[str, Any]) -> None:
    tipo = TIPOS[r["tipo"]]

    async def avisar(etapa: str, feito: int, total: int) -> None:
        await pool.execute(f"update agentesia_relatorios_pdf set etapa = $2, feito = $3, total = $4, ocupado_ate = now() + {RESERVA} where id = $1::uuid",
                           r["id"], etapa, feito, total)
    try:
        await avisar("Lendo os leads", 0, 0)
        dados = await tipo.montar(pool, r, avisar)
        motivo = tipo.vazio(dados)
        if not motivo:
            await avisar("Escrevendo os textos", 0, 0)
            await banco.gravar_numeros(pool, r["id"], r["tipo"], dados, tipo.analisar(dados))
            return
    except asyncio.CancelledError:
        raise
    except Exception as erro:  # noqa: BLE001 - um relatório não para a fila
        log.exception("relatório %s: a conta falhou", r["id"])
        if r["tentativas"] < MAX_TENTATIVAS and not isinstance(erro, LookupError):
            await pool.execute("update agentesia_relatorios_pdf set etapa = 'Tentando de novo', ocupado_ate = now() + interval '20 seconds' where id = $1::uuid", r["id"])
            return
        motivo = str(erro) if isinstance(erro, LookupError) else "Não deu para calcular os números. Tente de novo."
    await pool.execute("update agentesia_relatorios_pdf set situacao = 'erro', erro = $2, etapa = null, ocupado_ate = null, atualizado_em = now() where id = $1::uuid",
                       r["id"], motivo[:500])


def _conferir_pdf(pdf: bytes) -> tuple[bytes, int, str | None]:
    """(o PDF, quantas páginas, aviso). O script do visual escreve no título as páginas em que o texto não coube; aqui o
    aviso vai para a tela e o título fica limpo."""
    from pypdf import PdfReader, PdfWriter
    leitor = PdfReader(io.BytesIO(pdf))
    titulo = str((leitor.metadata or {}).get("/Title") or "")
    m = re.search(r" \[não coube: ([\d, ]+)\]", titulo)
    if not m:
        return pdf, len(leitor.pages), None
    limpo, saida = PdfWriter(clone_from=leitor), io.BytesIO()
    limpo.add_metadata({"/Title": titulo[:m.start()]})
    limpo.write(saida)
    return saida.getvalue(), len(leitor.pages), f"O texto não coube inteiro na página {m.group(1)}. Encurte os textos dela."


async def _imprimir(pool: Any, r: dict[str, Any]) -> None:
    if not navegador.disponivel():
        await pool.execute("update agentesia_relatorios_pdf set ocupado_ate = null, tentativas = $2, pdf_erro = $3 where id = $1::uuid", r["id"], MAX_TENTATIVAS,
                           "Este servidor não tem o navegador que gera o PDF. Abra a prévia e use Imprimir > Salvar como PDF.")
        return
    completo = await banco.abrir(pool, r["id"])
    if not completo or not completo["dados"]:
        return
    try:
        html = await TIPOS[r["tipo"]].desenhar(pool, r["id_escritorio"], completo["dados"], completo["analise"], False)
        pdf = await navegador.html_para_pdf(html)
        pdf, paginas, aviso = await asyncio.to_thread(_conferir_pdf, pdf)
    except asyncio.CancelledError:
        raise
    except Exception as erro:  # noqa: BLE001
        log.warning("relatório %s: o PDF falhou (%s)", r["id"], erro, exc_info=not isinstance(erro, navegador.ErroNavegador))
        motivo = str(erro) if isinstance(erro, navegador.ErroNavegador) else "O PDF não ficou pronto. Tente de novo."
        await pool.execute(f"update agentesia_relatorios_pdf set pdf_erro = $2, ocupado_ate = now() + interval '{20 * r['tentativas']} seconds' where id = $1::uuid", r["id"], motivo[:300])
        return
    # se o texto mudou enquanto imprimia, este PDF não vale: a fila imprime o novo
    await pool.execute("""update agentesia_relatorios_pdf set ocupado_ate = null,
                            pdf = case when versao = $2 then $3 else pdf end, pdf_em = now(), paginas = case when versao = $2 then $4 else paginas end,
                            pdf_erro = case when versao = $2 then $5 else pdf_erro end, pdf_versao = case when versao = $2 then $2 else pdf_versao end,
                            tentativas = 0 where id = $1::uuid""", r["id"], completo["versao"], pdf, paginas, aviso)


async def trabalhar(pool: Any) -> int:
    """Esvazia a fila. Devolve quantos passos fez."""
    await pool.execute("""update agentesia_relatorios_pdf set situacao = 'erro', erro = 'O servidor reiniciou no meio, mais de uma vez. Tente de novo.', etapa = null
                           where situacao = 'gerando' and tentativas >= $1 and ocupado_ate < now()""", MAX_TENTATIVAS)
    feitos = 0
    while r := await _pegar(pool):
        feitos += 1
        await (_calcular if r["situacao"] == "gerando" else _imprimir)(pool, r)
    return feitos


# ------------------------------------------------------------------ o sábado
async def gerar_os_da_semana(pool: Any, tipo: str, id_usuario: str | None = None, automatico: bool = False, agora: datetime | None = None) -> list[str]:
    """Põe na fila o relatório da última semana fechada (sábado a sexta) de cada conta ativa que recebeu lead de anúncio e
    ainda não tem um desse período."""
    from app.relatorio_pdf.trafego.calculo import limites, ultima_semana_fechada
    de, ate = ultima_semana_fechada((agora or datetime.now(timezone.utc)).astimezone(banco.BRASILIA).date())
    ini, fim = limites(de, ate)
    contas = await pool.fetch(
        """select e.id::text from agentesia_escritorios e join agentesia_carteiras ca on ca.id_escritorio = e.id and ca.id_plano is not null
            where e.situacao = 'ativo'
              and exists (select 1 from agentesia_leads l where l.id_escritorio = e.id and l.criado_em >= $1 and l.criado_em < $2 and l.origem->>'origem' = 'anuncio')
              and not exists (select 1 from agentesia_relatorios_pdf r where r.id_escritorio = e.id and r.tipo = $3 and r.de = $4 and r.ate = $5 and r.situacao <> 'erro')
            order by e.nome""", ini, fim, tipo, de, ate)
    criados = [await banco.criar(pool, c["id"], tipo, de, ate, id_usuario=id_usuario, automatico=automatico) for c in contas]
    return [i for i in criados if i]


async def _sabado(repo: Any, agora: datetime, pode_enviar: bool, pode_gerar: bool = True) -> str | None:
    """Gera os da semana e, se o envio estiver ligado, manda UM por vez: o fechado da última semana, uma vez por conta e tipo.
    Devolve "enviou", "falhou" (espera mais: o número pode estar fora) ou None."""
    from app.relatorio_pdf import envio
    from app.relatorio_pdf.trafego.calculo import ultima_semana_fechada
    local = agora.astimezone(banco.BRASILIA)
    if local.weekday() != 5 or local.hour < HORA_DE_GERAR:
        return None
    pool, cfg = repo.pool, await banco.config(repo.pool)
    if cfg["gerar_sabado"] and pode_gerar:
        for tipo in TIPOS:
            await gerar_os_da_semana(pool, tipo, automatico=True, agora=agora)
    if not cfg["enviar_sabado"] or not pode_enviar or not cfg["hora_envio"] <= local.hour <= 20:
        return None
    de, ate = ultima_semana_fechada(local.date())
    id_relatorio = await pool.fetchval(
        """select r.id::text from agentesia_relatorios_pdf r join agentesia_relatorio_grupos g on g.id_escritorio = r.id_escritorio and g.id_grupo is not null
             join agentesia_escritorios e on e.id = r.id_escritorio and e.situacao = 'ativo'
            where r.situacao = 'pronto' and r.pdf_versao = r.versao and r.pdf is not null and r.de = $1 and r.ate = $2
              and not exists (select 1 from agentesia_relatorios_pdf_envios v join agentesia_relatorios_pdf o on o.id = v.id_relatorio
                               where o.id_escritorio = r.id_escritorio and o.tipo = r.tipo and o.de = r.de and o.ate = r.ate and (v.situacao <> 'erro' or v.incerto))
              and (select count(*) from agentesia_relatorios_pdf_envios v where v.id_relatorio = r.id) < $3
            order by random() limit 1""", de, ate, ERROS_DO_AUTOMATICO)
    if not id_relatorio:
        return None
    try:
        await envio.enviar(repo, id_relatorio, automatico=True)
        return "enviou"
    except envio.ErroEnvio as erro:
        log.warning("relatório %s: o envio de sábado falhou: %s", id_relatorio, erro)
        return "falhou"


# ------------------------------------------------------------------ imagens e limpeza
async def coletar_imagens(pool: Any, maximo: int = COLETA_POR_VEZ) -> int:
    """A imagem dos anúncios novos, aos poucos: o post pode sair do ar antes de alguém pedir o relatório."""
    from app.relatorio_pdf.trafego import criativos
    if not navegador.disponivel():
        return 0
    linhas = await pool.fetch(
        """select a.id_escritorio::text, a.id_anuncio, a.links from (
             select l.id_escritorio, l.origem->>'id_anuncio' as id_anuncio, count(*) as n, array_agg(distinct l.origem->>'url') filter (where l.origem->>'url' is not null) as links,
                    min(l.origem->>'titulo') || '|' || min(left(l.origem->>'conteudo', 90)) as texto
               from agentesia_leads l join agentesia_carteiras ca on ca.id_escritorio = l.id_escritorio and ca.id_plano is not null
              where l.criado_em > now() - interval '7 days' and l.origem->>'origem' = 'anuncio' and coalesce(l.origem->>'id_anuncio', '') <> ''
              group by 1, 2) a
             left join agentesia_criativos c on c.id_escritorio = a.id_escritorio and c.id_anuncio = a.id_anuncio
            where a.links is not null and a.n >= 2 and c.imagem is null and coalesce(c.tentativas, 0) < $1
              and (c.tentado_em is null or c.tentado_em < now() - interval '12 hours')
            order by a.n desc limit $2""", criativos.MAX_TENTATIVAS, maximo)
    novas = 0
    async with criativos.cliente_http() as http:
        for l in linhas:
            novas += await criativos.coletar(pool, l["id_escritorio"], l["id_anuncio"], sorted(l["links"], key=lambda u: "instagram.com" not in u), http)
            await asyncio.sleep(1)
    return novas


async def limpar(pool: Any) -> None:
    await pool.execute(f"""update agentesia_relatorios_pdf set pdf = null
                            where pdf is not null and coalesce(pdf_em, atualizado_em) < now() - interval '{GUARDAR_PDF_DIAS} days'""")


async def rodar(repo: Any) -> None:
    global _acordar
    _acordar = asyncio.Event()
    pool, coleta_em, envio_em, gera_em = repo.pool, time.monotonic() + 180, 0.0, 0.0
    try:
        while True:
            espera = INTERVALO_S
            _acordar.clear()
            try:
                gerar = time.monotonic() >= gera_em
                if gerar:
                    gera_em = time.monotonic() + GERAR_A_CADA_S
                try:
                    saiu = await _sabado(repo, datetime.now(timezone.utc), time.monotonic() >= envio_em, gerar)
                except (asyncpg.UndefinedTableError, asyncio.CancelledError):
                    raise
                except Exception:  # noqa: BLE001 - o sábado com problema não para a fila
                    log.exception("relatórios em PDF: o sábado falhou")
                    saiu = "falhou"
                if saiu:                             # um grupo por vez, com pausa sorteada; falhou, espera bem mais
                    envio_em = time.monotonic() + (random.uniform(60, 150) if saiu == "enviou" else 1200)
                await trabalhar(pool)
                if time.monotonic() >= coleta_em:
                    coleta_em = time.monotonic() + COLETA_S
                    await limpar(pool)
                    await coletar_imagens(pool)
            except asyncio.CancelledError:
                raise
            except asyncpg.UndefinedTableError:
                espera = 600                         # a migração 038 ainda não foi aplicada
            except Exception:  # noqa: BLE001 - tenta na próxima rodada
                log.exception("relatórios em PDF: a rodada falhou")
            try:
                await asyncio.wait_for(_acordar.wait(), espera)
            except asyncio.TimeoutError:
                pass
    finally:
        _acordar = None
