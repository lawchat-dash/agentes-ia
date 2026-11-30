"""Mídias do roteiro de hoje do escritório para um produto (áudios dinâmicos, migração 021).

O prompt do agente guarda o marcador ([[audio:Honorários]]) e o motor troca, na hora de cada resposta, pela mídia de
hoje do escritório para a parte do roteiro com aquele marcador (agentesia_roteiro_partes.marcador, só partes ativas):
  - modo 'pronta' (o escritório escolheu os áudios prontos): SÓ a voz escolhida, com o áudio ATUAL dela para a parte
    (parte nova que a LawChat subir entra sozinha; numa parte geral, o áudio da voz em outra parte com a mesma
    chave_geral). Parte que a voz não tem ou que o escritório deixou em texto (partes_em_texto): nada. A gravação própria
    não entra (não mistura a voz da IA com a do escritório: decisão do dono, 29/11).
  - modo 'gravar' (vai gravar com a própria voz): SÓ as gravações do escritório (origem 'propria', agentesia_roteiro_
    gravacoes, chave 'geral:<chave_geral>' ou 'parte:<id>'). Parte ainda não gravada: nada (nunca a voz pronta).
  - sem escolha (antes da 021): o que estiver gravado; a gravação 'pronta' manda o áudio ATUAL da voz dela.
  Nada = o marcador sai (catalogo.sem_marcadores_de_midia) e a IA segue em texto.
Voz inativa não vale. Sem a 021 no banco (produção antes de aplicar), vale a mesma regra sem a escolha; sem a 020, só
a gravação própria; sem a 019, nada.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import asyncpg

from app.cerebro.catalogo import normalizar_marcador
from app.gestao import cache_curto
from app.gestao.cache_curto import CacheCurto

log = logging.getLogger("agentesia")

# A parte geral "contrato_assinado" (áudio de parabéns depois da assinatura): mesma chave de
# app/gestao/rotas_roteiro_gravacao.py (CHAVE_POS_ASSINATURA). A ZapSign manda essa mídia quando o escritório não
# escolheu outra (app/acoes.py).
CHAVE_POS_ASSINATURA = "contrato_assinado"
CACHE_S = 30.0
_CACHE = CacheCurto(CACHE_S, maximo=2000)
_ERROS_DE_ESQUEMA = (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError)

# Escolha do escritório para o produto (021). Sem a tabela, a versão vazia (nenhuma linha).
_ESCOLHA = """select e.modo, e.id_voz, e.partes_em_texto from agentesia_voz_do_produto e
                where e.id_escritorio = $1::uuid and e.id_produto_biblioteca = $2::uuid"""
_SEM_ESCOLHA = "select null::text as modo, null::uuid as id_voz, '{}'::uuid[] as partes_em_texto where false"

# Áudio de uma voz para a parte: o da própria parte antes; numa parte geral, o de outra parte com a mesma chave_geral
# (a voz gravada uma vez vale para todos os produtos que têm a parte). Só voz ativa.
_AUDIO_DA_VOZ = """select a.url, a.tipo from agentesia_voz_pronta_audios a
                     join agentesia_vozes_prontas v on v.id = a.id_voz and v.ativo
                     join agentesia_roteiro_partes o on o.id = a.id_parte
                    where a.id_voz = {voz}
                      and (a.id_parte = pt.id or (pt.chave_geral is not null and o.chave_geral = pt.chave_geral
                                                  and o.ativo))
                    order by (a.id_parte = pt.id) desc, (a.id_parte = {parte_da_gravacao}) desc nulls last,
                             a.criado_em desc limit 1"""

_SQL = """with partes as (
              select p.id, p.marcador, p.chave_geral, p.tipo, p.secao, p.ordem, p.criado_em,
                     case when p.chave_geral is not null then 'geral:' || p.chave_geral else 'parte:' || p.id::text end as chave
                from agentesia_roteiro_partes p
               where p.id_produto_biblioteca = $2::uuid and p.ativo
          ), escolha as ({escolha})
          select pt.id::text as id_parte, pt.marcador, pt.chave_geral, pt.tipo as tipo_parte,
                 {origem} as origem, m.url as url_biblioteca, m.tipo as tipo_biblioteca,
                 pronta.url as url_pronta, pronta.tipo as tipo_pronta,
                 voz.url as url_voz, voz.tipo as tipo_voz, {id_voz} as id_voz_gravacao, e.id_voz as id_voz_escolha,
                 e.modo, coalesce(pt.id = any(e.partes_em_texto), false) as em_texto
            from partes pt
            left join escolha e on true
            left join agentesia_roteiro_gravacoes g on g.id_escritorio = $1::uuid and g.chave = pt.chave
            left join agentesia_biblioteca_midia m on m.id = g.id_midia
            {juntas}
           order by array_position(array['videos','principais','objecoes'], pt.secao), pt.ordem, pt.criado_em"""

_JUNTAS_VOZES = ("left join lateral (" + _AUDIO_DA_VOZ.format(voz="g.id_voz", parte_da_gravacao="g.id_parte")
                 + ") pronta on g.origem = 'pronta'\n"
                 "            left join lateral (" + _AUDIO_DA_VOZ.format(voz="e.id_voz", parte_da_gravacao="null")
                 + ") voz on e.modo = 'pronta'")
_JUNTAS_SEM_VOZES = ("left join lateral (select null::text as url, null::text as tipo) pronta on true\n"
                     "            left join lateral (select null::text as url, null::text as tipo) voz on true")

# Do esquema mais novo ao mais velho: com a 021; só a 020 (sem escolha); só a 019 (tudo é gravação própria).
_VERSOES = (
    _SQL.format(escolha=_ESCOLHA, origem="g.origem", id_voz="g.id_voz", juntas=_JUNTAS_VOZES),
    _SQL.format(escolha=_SEM_ESCOLHA, origem="g.origem", id_voz="g.id_voz", juntas=_JUNTAS_VOZES),
    _SQL.format(escolha=_SEM_ESCOLHA, origem="'propria'::text", id_voz="null::uuid", juntas=_JUNTAS_SEM_VOZES),
)
# A versão que deu certo por último: sem a 021 (produção antes de aplicar), cada leitura sem cache seriam duas idas ao
# banco (uma com erro, que ainda suja o log do Postgres). Guarda por REVER_S e depois tenta a mais nova de novo (a
# migração aplicada com o servidor no ar passa a valer sozinha). Só com o cache ligado (os testes apagam e recriam a 021).
REVER_S = 300.0
_VERSAO = {"indice": 0, "desde": 0.0}


def _uuid(valor: Any) -> str | None:
    try:
        return str(uuid.UUID(str(valor)))
    except (ValueError, TypeError, AttributeError):
        return None


def _resolver(linha: Any) -> dict[str, Any] | None:
    """A mídia de hoje da parte (ver o topo). None = a parte vai em texto. "url_biblioteca" é o link guardado na gravação
    (na 'pronta', o do áudio da voz no dia em que o escritório a usou): a ZapSign compara com ele.
    Com a escolha do escritório para o produto (021) NÃO se mistura voz (decisão do dono, 29/11): modo 'pronta' = só os
    áudios da voz escolhida; modo 'gravar' = só as gravações do próprio escritório. Sem escolha: a regra antiga."""
    origem = linha["origem"] or "propria"
    if linha["modo"] == "pronta":
        if linha["em_texto"] or not linha["url_voz"]:
            return None                  # em texto, voz inativa ou sem esse áudio: vai em texto (nunca a gravação própria)
        # "url_biblioteca": o link da gravação da parte (de qualquer origem), para a ZapSign reconhecer o link do roteiro.
        return {"url": linha["url_voz"], "tipo": linha["tipo_voz"] or linha["tipo_parte"], "origem": "voz",
                "id_parte": linha["id_parte"], "url_biblioteca": linha["url_biblioteca"]}
    if linha["modo"] == "gravar":
        if linha["url_biblioteca"] and origem != "pronta":
            return {"url": linha["url_biblioteca"], "tipo": linha["tipo_biblioteca"] or linha["tipo_parte"],
                    "origem": "propria", "id_parte": linha["id_parte"], "url_biblioteca": linha["url_biblioteca"]}
        return None                      # ainda não gravou: vai em texto (nunca a voz pronta)
    # Sem escolha (antes da 021 ou escritório que nunca escolheu): o que estiver gravado.
    if not linha["url_biblioteca"]:
        return None
    if origem != "pronta":
        return {"url": linha["url_biblioteca"], "tipo": linha["tipo_biblioteca"] or linha["tipo_parte"],
                "origem": "propria", "id_parte": linha["id_parte"], "url_biblioteca": linha["url_biblioteca"]}
    return {"url": linha["url_pronta"] or linha["url_biblioteca"],
            "tipo": (linha["tipo_pronta"] if linha["url_pronta"] else linha["tipo_biblioteca"]) or linha["tipo_parte"],
            "origem": "pronta", "id_parte": linha["id_parte"], "url_biblioteca": linha["url_biblioteca"]}


async def _partes_resolvidas(pool_ou_conexao: Any, id_escritorio: Any, id_produto: Any) -> list[tuple[Any, dict[str, Any]]]:
    """[(linha da parte, mídia)] das partes ativas do produto que têm mídia hoje. Uma consulta (outra só se faltar a
    021 ou a 020 no banco)."""
    escritorio, produto = _uuid(id_escritorio), _uuid(id_produto)
    if not escritorio or not produto:
        return []
    lembrar = cache_curto.LIGADO
    inicio = (_VERSAO["indice"] if lembrar and _VERSAO["indice"] and time.monotonic() - _VERSAO["desde"] < REVER_S
              else 0)
    linhas, indice = None, inicio
    for indice in range(inicio, len(_VERSOES)):
        try:
            linhas = await pool_ou_conexao.fetch(_VERSOES[indice], escritorio, produto)
            break
        except _ERROS_DE_ESQUEMA:
            continue                     # migração mais nova ainda não aplicada: tenta a versão anterior
    else:
        indice = len(_VERSOES)
    if lembrar and (indice != _VERSAO["indice"] or indice > inicio):
        _VERSAO.update(indice=indice, desde=time.monotonic())
    if linhas is None:                   # sem a 019: não há roteiro
        return []
    saida = []
    for linha in linhas:
        if midia := _resolver(linha):
            saida.append((linha, midia))
    return saida


async def mapa_de_midias(pool_ou_conexao: Any, id_escritorio: Any, id_produto: Any) -> dict[str, dict[str, Any]]:
    """Nome normalizado do marcador -> {"url", "tipo", "origem": "propria"|"pronta"|"voz", "id_parte"}. Parte sem
    marcador fica fora; dois com o mesmo nome: vale o primeiro na ordem do roteiro."""
    mapa: dict[str, dict[str, Any]] = {}
    for linha, midia in await _partes_resolvidas(pool_ou_conexao, id_escritorio, id_produto):
        nome = normalizar_marcador(linha["marcador"])
        if nome and nome not in mapa:
            mapa[nome] = midia
    return mapa


async def midias_do_roteiro(pool_ou_conexao: Any, id_escritorio: Any, id_produto: Any) -> dict[str, str]:
    """Nome normalizado -> URL, com cache curto (~30 s) por escritório e produto: uma gravação nova ou a correção de um
    áudio da voz pronta vale em até 30 s sem ir ao banco a cada resposta. Erro de banco sobe (quem chama decide)."""
    if not id_escritorio or not id_produto:
        return {}

    async def ler() -> dict[str, str]:
        return {nome: m["url"] for nome, m in (await mapa_de_midias(pool_ou_conexao, id_escritorio, id_produto)).items()}

    return dict(await _CACHE.obter((str(id_escritorio), str(id_produto)), ler))


async def midia_da_parte_geral(pool_ou_conexao: Any, id_escritorio: Any, id_produto: Any,
                               chave_geral: str) -> dict[str, Any] | None:
    """A mídia de hoje da parte geral do produto (ex.: contrato_assinado, que não tem marcador), pela mesma regra."""
    for linha, midia in await _partes_resolvidas(pool_ou_conexao, id_escritorio, id_produto):
        if linha["chave_geral"] == chave_geral:
            return midia
    return None


async def link_do_roteiro(pool_ou_conexao: Any, id_escritorio: Any, url: str) -> bool:
    """O link é de uma gravação do roteiro do escritório ou de um áudio de voz pronta? (a ZapSign guarda o link que o
    roteiro pôs lá; outro link é escolha do escritório.)"""
    escritorio = _uuid(id_escritorio)
    if not url or not escritorio:
        return False
    for sql in ("""select 1 from agentesia_roteiro_gravacoes g join agentesia_biblioteca_midia m on m.id = g.id_midia
                    where g.id_escritorio = $1::uuid and m.url = $2 limit 1""",
                "select 1 from agentesia_voz_pronta_audios where url = $2 and $1::uuid is not null limit 1"):
        try:
            if await pool_ou_conexao.fetchval(sql, escritorio, url):
                return True
        except _ERROS_DE_ESQUEMA:
            continue
    return False


def id_produto_do_config(config: Any) -> str | None:
    """O produto da biblioteca do agente do catálogo (config.catalogo.id_produto_biblioteca)."""
    if not isinstance(config, dict):
        return None
    catalogo = config.get("catalogo")
    valor = catalogo.get("id_produto_biblioteca") if isinstance(catalogo, dict) else None
    return str(valor) if valor else None
