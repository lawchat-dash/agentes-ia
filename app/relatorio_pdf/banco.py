"""As tabelas dos relatórios em PDF (migração 038). Quem calcula e imprime é a fila; aqui só se lê e grava."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.relatorio_pdf.tipos import TIPOS

SEM_TABELA = "Os relatórios em PDF ainda não estão no banco: aplique a migração db/migracoes/038_agentesia_relatorios_pdf.sql."
BRASILIA = timezone(timedelta(hours=-3))
MAX_DIAS = 62
SITUACOES = {"na_fila": "Na fila", "gerando": "Gerando", "aguardando_analise": "Aguardando o Claude", "para_revisar": "Para revisar",
             "pronto": "Pronto", "erro": "Não gerou"}
# tudo menos o que pesa (dados, analise e pdf)
_LEVES = """r.id::text, r.id_escritorio::text, r.tipo, r.de, r.ate, r.investimento::float8, r.situacao, r.etapa, r.feito, r.total, r.erro, r.resumo,
  r.analise_por, r.analisado_em, r.versao, r.pdf_versao, r.pdf_erro, r.paginas, r.pdf is not null as tem_pdf, r.automatico, r.criado_em, r.atualizado_em, r.fechado_em"""


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _linha(r: Any) -> dict[str, Any]:
    d = dict(r)
    for campo in ("dados", "analise", "resumo", "ultimo_envio"):
        if campo in d:
            d[campo] = _json(d[campo])
    if "pdf_versao" in d:
        atual = d["pdf_versao"] == d["versao"] and d["versao"] > 0
        d["pdf_em_dia"] = atual and d["tem_pdf"]                   # o PDF guardado é o do texto atual
        d["pdf_arquivado"] = atual and not d["tem_pdf"]            # saiu do banco na limpeza: ao abrir, imprime de novo
    return d


async def listar(pool: Any, limite: int = 80) -> list[dict[str, Any]]:
    linhas = await pool.fetch(
        f"""select {_LEVES}, e.nome as escritorio, u.nome as quem,
               (select row_to_json(x) from (select v.situacao, v.erro, v.criado_em, v.automatico, v.nome_grupo from agentesia_relatorios_pdf_envios v
                 where v.id_relatorio = r.id order by v.criado_em desc limit 1) x) as ultimo_envio
              from agentesia_relatorios_pdf r join agentesia_escritorios e on e.id = r.id_escritorio left join agentesia_usuarios u on u.id = r.id_usuario
             order by r.criado_em desc limit $1""", limite)
    return [_linha(r) for r in linhas]


async def contas(pool: Any) -> list[dict[str, Any]]:
    """As contas ativas com plano, o grupo do cliente e quantos leads de anúncio chegaram nos últimos 7 dias."""
    linhas = await pool.fetch(
        """select e.id::text, e.nome, g.id_grupo, g.nome_grupo, coalesce(a.n, 0)::int as leads_7_dias
             from agentesia_escritorios e
             join agentesia_carteiras ca on ca.id_escritorio = e.id and ca.id_plano is not null
             left join agentesia_relatorio_grupos g on g.id_escritorio = e.id
             left join (select l.id_escritorio, count(*) as n from agentesia_leads l
                         where l.criado_em > now() - interval '7 days' and l.origem->>'origem' = 'anuncio' group by 1) a on a.id_escritorio = e.id
            where e.situacao = 'ativo' order by e.nome""")
    return [dict(r) for r in linhas]


async def abrir(pool: Any, id_relatorio: str, com_dados: bool = True) -> dict[str, Any] | None:
    linha = await pool.fetchrow(
        f"""select {_LEVES}, e.nome as escritorio{', r.dados, r.analise' if com_dados else ''}, g.id_grupo, g.nome_grupo
              from agentesia_relatorios_pdf r join agentesia_escritorios e on e.id = r.id_escritorio
              left join agentesia_relatorio_grupos g on g.id_escritorio = r.id_escritorio where r.id = $1::uuid""", id_relatorio)
    return _linha(linha) if linha else None


async def pdf(pool: Any, id_relatorio: str) -> bytes | None:
    return await pool.fetchval("select pdf from agentesia_relatorios_pdf where id = $1::uuid", id_relatorio)


async def envios(pool: Any, id_relatorio: str) -> list[dict[str, Any]]:
    linhas = await pool.fetch("""select v.situacao, v.erro, v.incerto, v.automatico, v.nome_grupo, v.criado_em, u.nome as quem from agentesia_relatorios_pdf_envios v
                                  left join agentesia_usuarios u on u.id = v.id_usuario where v.id_relatorio = $1::uuid order by v.criado_em desc limit 10""", id_relatorio)
    return [dict(r) for r in linhas]


async def anterior(pool: Any, r: dict[str, Any]) -> dict[str, Any] | None:
    """O último relatório fechado do mesmo tipo e da mesma conta, com os ajustes combinados: é o que este cobra na página 2."""
    linha = await pool.fetchrow(
        """select a.id::text, a.de, a.ate, a.analise->'ajustes' as ajustes from agentesia_relatorios_pdf a
            where a.id_escritorio = $1::uuid and a.tipo = $2 and a.situacao = 'pronto' and a.ate < $3 and a.id <> $4::uuid
            order by a.ate desc, a.fechado_em desc limit 1""", r["id_escritorio"], r["tipo"], r["ate"], r["id"])
    return dict(linha) | {"ajustes": _json(linha["ajustes"]) or []} if linha else None


# ------------------------------------------------------------------ o que muda
def periodo_valido(de: date, ate: date, hoje: date | None = None) -> str | None:
    hoje = hoje or datetime.now(BRASILIA).date()
    if ate < de:
        return "O último dia vem antes do primeiro."
    if ate > hoje:
        return "O período não pode passar de hoje."
    if (ate - de).days + 1 > MAX_DIAS:
        return f"Escolha no máximo {MAX_DIAS} dias."
    return None


async def criar(pool: Any, id_escritorio: str, tipo: str, de: date, ate: date, investimento: float | None = None,
                id_usuario: str | None = None, automatico: bool = False) -> str | None:
    """Entra na fila. None quando o automático desse período já existe."""
    return await pool.fetchval(
        """insert into agentesia_relatorios_pdf (id_escritorio, tipo, de, ate, investimento, id_usuario, automatico)
           values ($1::uuid, $2, $3, $4, $5, $6::uuid, $7) on conflict do nothing returning id::text""",
        id_escritorio, tipo, de, ate, investimento, id_usuario, automatico)


async def refazer(pool: Any, id_relatorio: str, investimento: float | None) -> bool:
    """Números e textos do zero. O texto antigo continua na tela até o novo ficar pronto."""
    return bool(await pool.fetchval(
        """update agentesia_relatorios_pdf set situacao = 'na_fila', etapa = null, feito = null, total = null, erro = null, pdf_erro = null, tentativas = 0,
                  ocupado_ate = null, investimento = $2, fechado_em = null, atualizado_em = now()
            where id = $1::uuid and situacao not in ('gerando', 'pronto') returning id""", id_relatorio, investimento))


async def gravar_numeros(pool: Any, id_relatorio: str, tipo: str, dados: dict[str, Any], analise: dict[str, Any]) -> None:
    await pool.execute(
        """update agentesia_relatorios_pdf set dados = $2::jsonb, analise = $3::jsonb, resumo = $4::jsonb, analise_por = 'regras', analisado_em = now(),
                  situacao = 'aguardando_analise', versao = versao + 1, tentativas = 0, etapa = null, erro = null, pdf_erro = null, ocupado_ate = null, atualizado_em = now()
            where id = $1::uuid""", id_relatorio, json.dumps(dados, ensure_ascii=False), json.dumps(analise, ensure_ascii=False),
        json.dumps(TIPOS[tipo].resumo(dados), ensure_ascii=False))


async def gravar_analise(pool: Any, id_relatorio: str, versao: int, analise: dict[str, Any], por: str) -> int | None:
    """Textos novos (do Claude ou da equipe), já conferidos. Devolve a versão nova; None se alguém mudou o relatório antes."""
    return await pool.fetchval(
        """update agentesia_relatorios_pdf set analise = $3::jsonb, analise_por = $4, analisado_em = now(), situacao = 'para_revisar', versao = versao + 1,
                  tentativas = 0, pdf_erro = null, atualizado_em = now()
            where id = $1::uuid and versao = $2 and situacao in ('aguardando_analise', 'para_revisar') returning versao""",
        id_relatorio, versao, json.dumps(analise | {"por": por}, ensure_ascii=False), por)


async def mudar_situacao(pool: Any, id_relatorio: str, de: tuple[str, ...], para: str, versao: int | None = None) -> bool:
    """`versao`: só muda se o relatório ainda for o que a pessoa leu."""
    return bool(await pool.fetchval(
        """update agentesia_relatorios_pdf set situacao = $3, fechado_em = case when $3 = 'pronto' then now() end, atualizado_em = now()
            where id = $1::uuid and situacao = any($2::text[]) and ($4::int is null or versao = $4) returning id""", id_relatorio, list(de), para, versao))


async def imprimir_de_novo(pool: Any, id_relatorio: str) -> None:
    await pool.execute("update agentesia_relatorios_pdf set pdf_versao = null, pdf_erro = null, tentativas = 0, ocupado_ate = null where id = $1::uuid", id_relatorio)


async def apagar(pool: Any, id_relatorio: str) -> bool:
    return bool(await pool.fetchval("delete from agentesia_relatorios_pdf where id = $1::uuid returning id", id_relatorio))


async def config(pool: Any) -> dict[str, Any]:
    linha = await pool.fetchrow("select gerar_sabado, enviar_sabado, hora_envio from agentesia_relatorios_pdf_config where id = 1")
    return dict(linha) if linha else {"gerar_sabado": False, "enviar_sabado": False, "hora_envio": 9}


async def salvar_config(pool: Any, gerar_sabado: bool, enviar_sabado: bool, hora_envio: int, id_usuario: str | None) -> None:
    await pool.execute(
        """insert into agentesia_relatorios_pdf_config (id, gerar_sabado, enviar_sabado, hora_envio, id_usuario) values (1, $1, $2, $3, $4::uuid)
           on conflict (id) do update set gerar_sabado = excluded.gerar_sabado, enviar_sabado = excluded.enviar_sabado, hora_envio = excluded.hora_envio,
             id_usuario = excluded.id_usuario, atualizado_em = now()""", gerar_sabado, enviar_sabado, hora_envio, id_usuario)
