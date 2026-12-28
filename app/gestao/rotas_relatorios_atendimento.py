"""Superadmin > Configurações > Relatório de atendimento (dono, 27/12): escolher conta e período, gerar, revisar e baixar.

  GET    /api/relatorios-atendimento                         a tela: contas, tipos, relatórios já gerados e se a leitura está ligada
  GET    /api/relatorios-atendimento/previa                  o que a conta teve no período, antes de gerar
  POST   /api/relatorios-atendimento                         gera (conta, tipo, de, ate); se já existe um igual, devolve o id dele
  GET    /api/relatorios-atendimento/{id}                    a revisão: pontos, textos e quem chamar, com as edições
  PUT    /api/relatorios-atendimento/{id}/edicoes            guarda o que mudou na revisão
  POST   /api/relatorios-atendimento/{id}/gerar              gera de novo ou continua a leitura
  POST   /api/relatorios-atendimento/{id}/aprovar            marca como pronto (ou volta para revisar)
  POST   /api/relatorios-atendimento/{id}/cancelar           para a geração
  DELETE /api/relatorios-atendimento/{id}
  GET    /api/relatorios-atendimento/{id}/pdf                o arquivo (?baixar=1 para salvar)
  GET    /api/relatorios-atendimento/{id}/conversa/{lead}    a conversa que prova um ponto

Só a equipe LawChat entra. Nada é enviado ao cliente por aqui.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError

from app.gestao import relatorios_atendimento as casca
from app.gestao.rotas import ADMIN, Contexto, _repo

api = APIRouter(prefix="/api/relatorios-atendimento")
BRASILIA = timezone(timedelta(hours=-3))
MAX_DIAS = 31
MAX_EDICOES = 400_000                       # letras: ~250 conversas com texto trocado cabem com folga


def _hoje() -> date:
    return datetime.now(BRASILIA).date()


def _pool(pedido: Request) -> Any:
    return _repo(pedido).pool


def _leitura() -> dict[str, Any]:
    from app.gestao import atendimento_leitura as leitura
    return {"ligada": leitura.leitor_do_servidor() is not None}


async def _achar(pool: Any, id_relatorio: int) -> dict[str, Any]:
    if id_relatorio >= 2**63:
        raise HTTPException(404, "Este relatório não existe mais.")
    try:
        r = await casca.cabecalho(pool, id_relatorio)
    except asyncpg.UndefinedTableError as erro:
        raise HTTPException(503, casca.SEM_TABELA) from erro
    if r is None:
        raise HTTPException(404, "Este relatório não existe mais.")
    return r


# ------------------------------------------------------------------ a tela
@api.get("")
async def tela(pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    contas = [dict(r) for r in await pool.fetch(
        """select e.id::text as id, e.nome, pl.nome as plano
             from agentesia_escritorios e left join agentesia_carteiras ca on ca.id_escritorio = e.id left join agentesia_planos pl on pl.id = ca.id_plano
            where e.situacao = 'ativo' and (ca.id_plano is not null or exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id))
            order by lower(e.nome)""")]
    fora = {"contas": contas, "hoje": _hoje().isoformat(), "max_dias": MAX_DIAS, "leitura": _leitura(), "cotacao": _cotacao()}
    try:
        relatorios = await casca.listar(pool)
    except asyncpg.UndefinedTableError:
        return fora | {"liberado": False, "aviso": casca.SEM_TABELA, "relatorios": []}
    if any(r["situacao"] == "na_fila" or r["parado"] for r in relatorios):
        casca.acordar(pool)                 # retoma o que ficou no meio quando o painel reiniciou
    return fora | {"liberado": True, "aviso": None, "relatorios": relatorios}


def _cotacao() -> float | None:
    """Dólar do Placar, para mostrar o gasto da leitura em reais (só na tela interna)."""
    from app.gestao import placar_base
    return placar_base.base().cotacao or None


def _periodo(de: date, ate: date) -> None:
    if de.year < 2024:
        raise HTTPException(422, "Escolha um período a partir de 2024.")
    if ate < de:
        raise HTTPException(422, "A data final vem antes da inicial.")
    if ate > _hoje():
        raise HTTPException(422, "O período não pode passar de hoje.")
    if (ate - de).days + 1 > MAX_DIAS:
        raise HTTPException(422, f"Escolha até {MAX_DIAS} dias por relatório.")


@api.get("/previa")
async def previa(pedido: Request, conta: UUID, de: date, ate: date, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Leads, contratos e conversas do período pela base do Placar, que já está na memória do painel. Sem ela, não conta."""
    from app.gestao import atendimento_dados, placar_base
    from app.gestao.atendimento_relatorio import janela
    from app.gestao.placar_calculo import dentro
    _periodo(de, ate)
    base = placar_base.base()
    if not base.pronto:
        return {"pronto": False}
    ini, fim = janela(de, ate)
    linhas = [r for r in base.leads.values() if r["esc"] == str(conta)]
    return {"pronto": True, "leads": sum(dentro(r["criado_em"], ini, fim) for r in linhas), "contratos": sum(dentro(r["assinado_em"], ini, fim) for r in linhas),
            "conversas": len(atendimento_dados.ids_com_movimento(base, str(conta), ini, fim))}


class Pedido(BaseModel):
    conta: UUID
    tipo: str = Field(max_length=20)
    de: date
    ate: date
    com_leitura: bool = True


@api.post("")
async def criar(dados: Pedido, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    if dados.tipo not in casca.TIPOS:
        raise HTTPException(422, f"O relatório de {casca.NOMES[dados.tipo].lower()} ainda não está pronto." if dados.tipo in casca.NOMES else "Tipo de relatório desconhecido.")
    _periodo(dados.de, dados.ate)
    if not await pool.fetchval("select 1 from agentesia_escritorios where id = $1::uuid", str(dados.conta)):
        raise HTTPException(404, "Conta não encontrada.")
    try:
        id_, novo = await casca.pedir(pool, str(dados.conta), dados.tipo, dados.de, dados.ate, {"com_leitura": dados.com_leitura}, ctx.id_usuario)
    except asyncpg.UndefinedTableError as erro:
        raise HTTPException(503, casca.SEM_TABELA) from erro
    if novo:
        casca.acordar(pool)
    return {"novo": novo, "relatorio": await _achar(pool, id_)}


# ------------------------------------------------------------------ um relatório
@api.get("/{id_relatorio}")
async def revisar(id_relatorio: int, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    cabeca = await _achar(pool, id_relatorio)
    if cabeca["situacao"] == "na_fila" or cabeca["parado"]:
        casca.acordar(pool)                 # o painel reiniciou com esta tela aberta
    if cabeca["situacao"] in casca.VIVAS or not cabeca["tem_dados"]:
        return {"relatorio": cabeca, "revisao": None, "edicoes": {}, "leitura": _leitura(), "cotacao": _cotacao()}
    completo = await casca.buscar(pool, id_relatorio)
    tipo = casca.TIPOS[cabeca["tipo"]]()
    revisao = tipo.revisar(completo["dados"], completo["edicoes"] or {}) if tipo.revisar and completo else None
    return {"relatorio": cabeca, "revisao": revisao, "edicoes": (completo or {}).get("edicoes") or {}, "leitura": _leitura(), "cotacao": _cotacao()}


class TextoDoItem(BaseModel):
    titulo: str = Field(default="", max_length=120)
    texto: str = Field(default="", max_length=400)


class MudancaDoPonto(BaseModel):
    incluir: bool | None = None
    o_que_houve: str | None = Field(default=None, max_length=700)
    detalhe: str | None = Field(default=None, max_length=700)
    o_que_fazer: str | None = Field(default=None, max_length=300)


class MudancaDoRetorno(BaseModel):
    incluir: bool | None = None
    motivo: str | None = Field(default=None, max_length=400)
    mensagem: str | None = Field(default=None, max_length=700)


class TextoDoGrupo(BaseModel):
    explica: str | None = Field(default=None, max_length=500)
    fazer: str | None = Field(default=None, max_length=400)


class Textos(BaseModel):
    resumo: dict[str, str] = Field(default_factory=dict)
    grupos: dict[str, TextoDoGrupo] = Field(default_factory=dict)
    bons: list[TextoDoItem] | None = Field(default=None, max_length=8)
    plano_equipe: list[TextoDoItem] | None = Field(default=None, max_length=8)
    plano_lawchat: list[TextoDoItem] | None = Field(default=None, max_length=8)


class Edicoes(BaseModel):
    """Só o que mudou. Campo que não veio continua como o relatório escreveu."""
    textos: Textos = Field(default_factory=Textos)
    pontos: dict[str, MudancaDoPonto] = Field(default_factory=dict)
    retornos: dict[str, MudancaDoRetorno] = Field(default_factory=dict)
    bons: dict[str, MudancaDoPonto] = Field(default_factory=dict)
    antes: dict[str, Any] | None = None     # as edições que a tela tinha ao abrir: se outra aba salvou no meio, avisa em vez de apagar


def _sem_vazio(mudanca: dict[str, Any], podem: tuple[str, ...] = ()) -> dict[str, Any]:
    return {k: v for k, v in mudanca.items() if v != "" or k in podem}


def _enxuto(edicoes: dict[str, Any]) -> dict[str, Any]:
    """Texto apagado volta para o original: não fica guardado como vazio."""
    from app.gestao.atendimento_relatorio import _PODE_FICAR_VAZIO
    for parte in ("pontos", "retornos", "bons"):
        if parte in edicoes:
            edicoes[parte] = {k: y for k, v in edicoes[parte].items() if (y := _sem_vazio(v, tuple(_PODE_FICAR_VAZIO)))}
    t = edicoes.get("textos") or {}
    if "resumo" in t:
        t["resumo"] = _sem_vazio(t["resumo"])
    if "grupos" in t:
        t["grupos"] = {k: y for k, v in t["grupos"].items() if (y := _sem_vazio(v))}
    if t:
        edicoes["textos"] = {k: v for k, v in t.items() if v or isinstance(v, list)}
    return {k: v for k, v in edicoes.items() if v}


@api.put("/{id_relatorio}/edicoes")
async def editar(id_relatorio: int, dados: Edicoes, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    if any(len(v) > 500 for v in dados.textos.resumo.values()):
        raise HTTPException(422, "O texto da capa passou de 500 letras.")
    edicoes = _enxuto(dados.model_dump(exclude={"antes"}, exclude_none=True, exclude_defaults=True))
    antes = None
    if dados.antes is not None:                       # na mesma forma em que foi guardado: a tela manda o texto como estava escrito
        try:
            antes = _enxuto(Edicoes.model_validate(dados.antes).model_dump(exclude={"antes"}, exclude_none=True, exclude_defaults=True))
        except ValidationError:
            raise HTTPException(422, "Não entendi a versão anterior da revisão. Recarregue a página.") from None
    if len(json.dumps(edicoes, ensure_ascii=False)) > MAX_EDICOES:
        raise HTTPException(422, "Texto demais numa revisão só.")
    await _achar(pool, id_relatorio)
    if not await casca.guardar_edicoes(pool, id_relatorio, edicoes, antes):
        if (await _achar(pool, id_relatorio))["situacao"] in ("para_revisar", "pronto"):
            raise HTTPException(409, "Esta revisão mudou em outra aba. Copie o que você escreveu e recarregue a página.")
        raise HTTPException(409, "O relatório está sendo gerado. Espere terminar para editar.")
    return await revisar(id_relatorio, pedido, ctx)


class DeNovo(BaseModel):
    com_leitura: bool | None = None


@api.post("/{id_relatorio}/gerar")
async def gerar(id_relatorio: int, dados: DeNovo, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _achar(pool, id_relatorio)
    if not await casca.de_novo(pool, id_relatorio, {"com_leitura": dados.com_leitura} if dados.com_leitura is not None else None):
        raise HTTPException(409, "Este relatório já está sendo gerado.")
    casca.acordar(pool)
    return {"relatorio": await _achar(pool, id_relatorio)}


class Aprovar(BaseModel):
    aprovado: bool = True


@api.post("/{id_relatorio}/aprovar")
async def aprovar(id_relatorio: int, dados: Aprovar, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _achar(pool, id_relatorio)
    if not await pool.fetchval("""update agentesia_relatorios_atendimento set situacao = $2, atualizado_em = now()
                                   where id = $1 and situacao in ('para_revisar', 'pronto') returning id""", id_relatorio, "pronto" if dados.aprovado else "para_revisar"):
        raise HTTPException(409, "O relatório ainda não terminou de ser gerado.")
    return {"relatorio": await _achar(pool, id_relatorio)}


@api.post("/{id_relatorio}/cancelar")
async def cancelar(id_relatorio: int, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _achar(pool, id_relatorio)
    if (fim := await casca.cancelar(pool, id_relatorio)) is None:
        raise HTTPException(409, "Este relatório não está sendo gerado.")
    return {"ok": True, "apagado": fim == "apagado"}


@api.delete("/{id_relatorio}")
async def apagar(id_relatorio: int, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    await _achar(pool, id_relatorio)
    await pool.execute("delete from agentesia_relatorios_atendimento where id = $1", id_relatorio)
    return {"ok": True}


def nome_do_arquivo(r: dict[str, Any], comeco: str) -> str:
    de, ate = date.fromisoformat(r["de"]), date.fromisoformat(r["ate"])
    conta = re.sub(r'[\\/:*?"<>|\r\n]+', " ", r["conta_nome"]).strip()
    return f"{comeco} - {conta} - {de:%d-%m} a {ate:%d-%m-%Y}.pdf" if de != ate else f"{comeco} - {conta} - {de:%d-%m-%Y}.pdf"


@api.get("/{id_relatorio}/pdf")
async def baixar(id_relatorio: int, pedido: Request, baixar: bool = False, ctx: Contexto = Depends(ADMIN)) -> Response:
    pool = _pool(pedido)
    r = await _achar(pool, id_relatorio)
    pdf = await casca.arquivo(pool, id_relatorio)
    if pdf is None:
        raise HTTPException(409, "O PDF ainda não está pronto.")
    nome = nome_do_arquivo(r, casca.TIPOS[r["tipo"]]().arquivo)
    simples = re.sub(r"[^\x20-\x7e]", "_", nome).replace('"', "'")
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"{'attachment' if baixar else 'inline'}; filename=\"{simples}\"; filename*=UTF-8''{quote(nome)}",
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------------ a conversa que prova o ponto
_SQL_CONVERSA = """select m.id, m.id_externo, m.autor, m.tipo, coalesce(nullif(m.texto_extraido, ''), m.texto) as texto, m.texto as original, m.url_midia,
                          m.enviada_em, m.situacao_envio, m.id_turno is null as sem_turno
                     from agentesia_mensagens m
                    where m.id_lead = $1::uuid and coalesce(m.id_externo, '') !~ '^(n8n|weaver):'
                    order by m.enviada_em desc, m.id desc limit 600"""


@api.get("/{id_relatorio}/conversa/{id_lead}")
async def conversa(id_relatorio: int, id_lead: UUID, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """A conversa inteira do lead, com o id de cada mensagem (a tela destaca as que provam o ponto) e os avisos à equipe."""
    from app.cerebro.sinais import link_da_conversa
    from app.gestao.atendimento_dados import CHAMADOS, fala_limpa, nome_do_lead, nome_para_ver
    from app.gestao.rotas_equipe_ia import _BOAS_VINDAS, _completar_midias
    pool = _pool(pedido)
    r = await _achar(pool, id_relatorio)
    lead = await pool.fetchrow("""select l.id, c.nome, l.id_sessao_helena, e.config from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
                                    join agentesia_escritorios e on e.id = l.id_escritorio where l.id = $1::uuid and l.id_escritorio = $2::uuid""", str(id_lead), r["conta"])
    if lead is None:
        raise HTTPException(404, "Conversa não encontrada nesta conta.")
    linhas = [dict(m) for m in await pool.fetch(_SQL_CONVERSA, str(id_lead))][::-1]
    await _completar_midias(pedido, pool, r["conta"], linhas)
    boas_vindas = re.compile(_BOAS_VINDAS)

    def autor(m: dict[str, Any]) -> tuple[str, bool]:
        if m["autor"] == "humano" and boas_vindas.match(m["original"] or ""):
            return "automacao", False
        return m["autor"], m["autor"] == "ia" and m["sem_turno"]

    mensagens = [{"id": str(m["id"]), "autor": (a := autor(m))[0], "lembrete": a[1], "tipo": m["tipo"], "url_midia": m["url_midia"],
                  "texto": fala_limpa(m["texto"]) if (m["texto"] or "").startswith("[") else m["texto"],
                  "enviada_em": m["enviada_em"].isoformat() if m["enviada_em"] else None, "falhou": m["situacao_envio"] == "falhou"} for m in linhas]
    eventos = await pool.fetch("""select tipo, criado_em from agentesia_eventos where id_lead = $1::uuid and tipo = any($2::text[]) order by criado_em""",
                               str(id_lead), sorted(CHAMADOS) + ["contrato_assinado"])
    contratos = await pool.fetch("select gerado_em, coalesce(lead_assinou_em, assinado_em) as assinado_em from agentesia_contratos where id_lead = $1::uuid and gerado_em is not null",
                                 str(id_lead))
    marcos = [{"em": e["criado_em"].isoformat(), "texto": f"A IA chamou a equipe: {CHAMADOS[e['tipo']]}"} for e in eventos if e["tipo"] in CHAMADOS]
    marcos += [{"em": k["gerado_em"].isoformat(), "texto": "Contrato enviado"} for k in contratos]
    marcos += [{"em": k["assinado_em"].isoformat(), "texto": "Contrato assinado"} for k in contratos if k["assinado_em"]]
    config = lead["config"]
    return {"nome": nome_para_ver(nome_do_lead(lead["nome"])), "link": link_da_conversa(json.loads(config) if isinstance(config, str) else dict(config or {}), lead["id_sessao_helena"]),
            "mensagens": mensagens, "marcos": sorted(marcos, key=lambda x: x["em"]), "cortada": len(linhas) == 600}
