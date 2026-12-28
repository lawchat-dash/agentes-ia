"""Relatórios em PDF no Superadmin (Configurações > Relatórios em PDF). Só a equipe LawChat.

  GET    /api/admin/relatorios-pdf                 contas, relatórios, tipos e a configuração do sábado
  POST   /api/admin/relatorios-pdf                 gera um: conta, tipo, de, ate e, se houver, o investimento
  POST   /api/admin/relatorios-pdf/semana          gera o da última semana fechada para cada conta com anúncio
  PUT    /api/admin/relatorios-pdf/config          sábado: gerar sozinho e enviar sozinho (os dois começam desligados)
  GET    /api/admin/relatorios-pdf/{id}            os textos, os números da revisão, o combinado anterior e os envios
  PUT    /api/admin/relatorios-pdf/{id}/analise    textos editados pela equipe: passam pela mesma conferência dos do Claude
  GET    /api/admin/relatorios-pdf/{id}/previa     a página com animação
  GET    /api/admin/relatorios-pdf/{id}/pdf        o arquivo
  POST   /api/admin/relatorios-pdf/{id}/fechar     pronto para o cliente; /reabrir volta para a revisão
  POST   /api/admin/relatorios-pdf/{id}/refazer    números e textos do zero
  POST   /api/admin/relatorios-pdf/{id}/imprimir   tenta o PDF de novo
  POST   /api/admin/relatorios-pdf/{id}/enviar     manda para o grupo do cliente (só o fechado, e com o grupo confirmado na tela)
  DELETE /api/admin/relatorios-pdf/{id}
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import quote

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from app.gestao.rotas import ADMIN, Contexto, _repo
from app.relatorio_pdf import banco, envio, fila, navegador
from app.relatorio_pdf.tipos import TIPOS, nome_ascii, nome_do_arquivo

log = logging.getLogger("agentesia.relatorio_pdf")
api = APIRouter(prefix="/api/admin/relatorios-pdf")

ID = Path(pattern=r"^[0-9a-fA-F-]{36}$")
_TRANCADA = {"Content-Security-Policy": "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'self'",
             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


class _ComTabela:
    """Sem a migração 038, a tela recebe um aviso claro em vez de erro 500."""

    async def __aenter__(self) -> None: ...

    async def __aexit__(self, tipo: Any, erro: Any, tb: Any) -> None:
        if isinstance(erro, asyncpg.UndefinedTableError):
            raise HTTPException(503, banco.SEM_TABELA) from erro


async def _abrir(pool: Any, id_relatorio: str, com_dados: bool = True) -> dict[str, Any]:
    async with _ComTabela():
        r = await banco.abrir(pool, id_relatorio, com_dados)
    if not r:
        raise HTTPException(404, "Relatório não encontrado. Atualize a página.")
    return r


async def _registrar(repo: Any, ctx: Contexto, r: dict[str, Any], acao: str, o_que: str, erro: str | None = None) -> None:
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=r["id_escritorio"], tabela="agentesia_relatorios_pdf", id_registro=r["id"], acao=acao,
                                   resumo=f"{TIPOS[r['tipo']].nome} de {r['de']:%d/%m} a {r['ate']:%d/%m}: {o_que}", situacao="erro" if erro else "ok", erro=erro)


@api.get("")
async def ver(pedido: Request, leve: bool = False, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """`leve`: só a lista, para a tela acompanhar o que está sendo gerado."""
    from app.relatorio_pdf.trafego.calculo import ultima_semana_fechada
    pool = _repo(pedido).pool
    async with _ComTabela():
        relatorios = await banco.listar(pool)
        if leve:
            return {"relatorios": relatorios}
        cfg = await banco.config(pool)
    hoje = datetime.now(timezone.utc).astimezone(banco.BRASILIA).date()
    de, ate = ultima_semana_fechada(hoje)
    return {"relatorios": relatorios, "contas": await banco.contas(pool), "config": cfg, "situacoes": banco.SITUACOES, "max_dias": banco.MAX_DIAS, "hoje": hoje,
            "tipos": [{"codigo": t.codigo, "nome": t.nome} for t in TIPOS.values()], "semana": {"de": de, "ate": ate}, "gera_pdf": navegador.disponivel()}


class Pedido(BaseModel):
    id_escritorio: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    tipo: str = "trafego"
    de: date
    ate: date
    investimento: float | None = Field(default=None, gt=0, le=10_000_000)


@api.post("")
async def gerar(dados: Pedido, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    if dados.tipo not in TIPOS:
        raise HTTPException(400, "Esse tipo de relatório não existe.")
    if motivo := banco.periodo_valido(dados.de, dados.ate):
        raise HTTPException(400, motivo)
    async with _ComTabela():
        try:
            novo = await banco.criar(repo.pool, dados.id_escritorio, dados.tipo, dados.de, dados.ate, dados.investimento, ctx.id_usuario)
        except asyncpg.ForeignKeyViolationError as erro:
            raise HTTPException(404, "Conta não encontrada.") from erro
    r = await _abrir(repo.pool, str(novo), False)
    await _registrar(repo, ctx, r, "criou", "pedido na tela")
    fila.acordar(repo.pool)
    return r


class PedidoSemana(BaseModel):
    tipo: str = "trafego"


@api.post("/semana")
async def gerar_da_semana(dados: PedidoSemana, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if dados.tipo not in TIPOS:
        raise HTTPException(400, "Esse tipo de relatório não existe.")
    async with _ComTabela():
        criados = await fila.gerar_os_da_semana(pool, dados.tipo, ctx.id_usuario)
    fila.acordar(pool)
    return {"criados": len(criados)}


class Config(BaseModel):
    gerar_sabado: bool
    enviar_sabado: bool
    hora_envio: int = Field(ge=7, le=20)


@api.put("/config")
async def salvar_config(dados: Config, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    async with _ComTabela():
        await banco.salvar_config(repo.pool, dados.gerar_sabado, dados.enviar_sabado, dados.hora_envio, ctx.id_usuario)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_relatorios_pdf_config", id_registro=None, acao="alterou",
                                   resumo=f"Relatórios em PDF aos sábados: gerar {'ligado' if dados.gerar_sabado else 'desligado'}, enviar "
                                          f"{f'ligado às {dados.hora_envio}h' if dados.enviar_sabado else 'desligado'}")
    return await banco.config(repo.pool)


@api.get("/{id_relatorio}")
async def abrir(pedido: Request, id_relatorio: str = ID, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    r = await _abrir(pool, id_relatorio)
    if r["pdf_arquivado"]:                           # saiu do banco na limpeza: quem abre quer ver
        await banco.imprimir_de_novo(pool, id_relatorio)
        fila.acordar(pool)
        r["pdf_arquivado"] = False
    dados = r.pop("dados")
    if not dados:
        return r | {"analise": None, "tela": None, "conferencia": None, "anterior": None, "envios": []}
    tipo = TIPOS[r["tipo"]]
    return r | {"tela": tipo.tela(dados), "conferencia": tipo.conferir(dados, r["analise"]), "anterior": await banco.anterior(pool, r), "envios": await banco.envios(pool, r["id"])}


class Textos(BaseModel):
    versao: int
    analise: dict[str, Any]


@api.put("/{id_relatorio}/analise")
async def salvar_textos(dados: Textos, pedido: Request, id_relatorio: str = ID, ctx: Contexto = Depends(ADMIN)) -> Any:
    repo = _repo(pedido)
    r = await _abrir(repo.pool, id_relatorio)
    if r["situacao"] == "pronto":
        raise HTTPException(409, "Este relatório está fechado. Reabra para editar.")
    if not r["dados"] or r["situacao"] not in ("aguardando_analise", "para_revisar"):
        raise HTTPException(409, "Os números ainda não ficaram prontos.")
    resultado = TIPOS[r["tipo"]].conferir(r["dados"], dados.analise)
    if resultado["problemas"]:
        return JSONResponse({"detail": "Alguns textos precisam de ajuste.", **resultado}, status_code=422)
    versao = await banco.gravar_analise(repo.pool, id_relatorio, dados.versao, dados.analise, "equipe")
    if versao is None:
        raise HTTPException(409, "O relatório mudou enquanto você editava. Abra de novo para não perder o texto novo.")
    fila.acordar(repo.pool)
    await _registrar(repo, ctx, r, "alterou", "textos editados")
    return {"versao": versao, **resultado}


@api.get("/{id_relatorio}/previa")
async def previa(pedido: Request, id_relatorio: str = ID, _: Contexto = Depends(ADMIN)) -> HTMLResponse:
    pool = _repo(pedido).pool
    r = await _abrir(pool, id_relatorio)
    if not r["dados"]:
        raise HTTPException(409, "Os números ainda não ficaram prontos.")
    return HTMLResponse(await TIPOS[r["tipo"]].desenhar(pool, r["id_escritorio"], r["dados"], r["analise"], True), headers=_TRANCADA)


@api.get("/{id_relatorio}/pdf")
async def baixar(pedido: Request, id_relatorio: str = ID, ver_na_tela: bool = False, _: Contexto = Depends(ADMIN)) -> Response:
    pool = _repo(pedido).pool
    r = await _abrir(pool, id_relatorio)
    arquivo = await banco.pdf(pool, id_relatorio) if r["pdf_em_dia"] else None
    if not arquivo:
        if r["pdf_arquivado"]:                       # saiu do banco na limpeza: imprime de novo
            await banco.imprimir_de_novo(pool, id_relatorio)
            fila.acordar(pool)
        raise HTTPException(409, r["pdf_erro"] or "O PDF está sendo impresso. Tente de novo em um minuto.")
    nome = nome_do_arquivo(r["tipo"], (r["dados"] or {}).get("escritorio") or r["escritorio"], r["de"], r["ate"])
    return Response(arquivo, media_type="application/pdf", headers={
        "Content-Disposition": f"{'inline' if ver_na_tela else 'attachment'}; filename=\"{nome_ascii(nome)}\"; filename*=UTF-8''{quote(nome)}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


class Fechar(BaseModel):
    versao: int                                      # a que a pessoa leu na tela


@api.post("/{id_relatorio}/fechar")
async def fechar(dados: Fechar, pedido: Request, id_relatorio: str = ID, ctx: Contexto = Depends(ADMIN)) -> Any:
    repo = _repo(pedido)
    r = await _abrir(repo.pool, id_relatorio)
    if not r["dados"]:
        raise HTTPException(409, "Os números ainda não ficaram prontos.")
    if r["versao"] != dados.versao:
        raise HTTPException(409, "Chegou um texto novo para este relatório. Leia antes de fechar.")
    resultado = TIPOS[r["tipo"]].conferir(r["dados"], r["analise"])
    if resultado["problemas"]:
        return JSONResponse({"detail": "Alguns textos precisam de ajuste.", **resultado}, status_code=422)
    if not await banco.mudar_situacao(repo.pool, id_relatorio, ("aguardando_analise", "para_revisar"), "pronto", dados.versao):
        raise HTTPException(409, "Este relatório já está fechado ou está sendo gerado de novo.")
    await _registrar(repo, ctx, r, "alterou", "fechado para o cliente")
    return {"ok": True}


@api.post("/{id_relatorio}/reabrir")
async def reabrir(pedido: Request, id_relatorio: str = ID, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    r = await _abrir(repo.pool, id_relatorio, False)
    if not await banco.mudar_situacao(repo.pool, id_relatorio, ("pronto",), "para_revisar"):
        raise HTTPException(409, "Só o relatório fechado pode ser reaberto.")
    await _registrar(repo, ctx, r, "alterou", "reaberto")
    return {"ok": True}


class Refazer(BaseModel):
    investimento: float | None = Field(default=None, gt=0, le=10_000_000)


@api.post("/{id_relatorio}/refazer")
async def refazer(dados: Refazer, pedido: Request, id_relatorio: str = ID, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    r = await _abrir(repo.pool, id_relatorio, False)
    if r["situacao"] == "pronto":
        raise HTTPException(409, "Este relatório está fechado. Reabra para gerar de novo.")
    if not await banco.refazer(repo.pool, id_relatorio, dados.investimento):
        raise HTTPException(409, "Este relatório já está sendo gerado.")
    await _registrar(repo, ctx, r, "alterou", "gerado de novo")
    fila.acordar(repo.pool)
    return {"ok": True}


@api.post("/{id_relatorio}/imprimir")
async def imprimir(pedido: Request, id_relatorio: str = ID, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    r = await _abrir(pool, id_relatorio, False)
    if not r["versao"]:
        raise HTTPException(409, "Os números ainda não ficaram prontos.")
    await banco.imprimir_de_novo(pool, id_relatorio)
    fila.acordar(pool)
    return {"ok": True}


class Envio(BaseModel):
    id_grupo: str = Field(min_length=3, max_length=120)      # o grupo que a tela mostrou: se mudou no meio, não manda
    mensagem: str = Field(default="", max_length=900)
    reenviar: bool = False                                   # a pessoa viu que já saiu e quer mandar outra vez


@api.post("/{id_relatorio}/enviar")
async def enviar(dados: Envio, pedido: Request, id_relatorio: str = ID, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    r = await _abrir(repo.pool, id_relatorio, False)
    if r["id_grupo"] != dados.id_grupo:
        raise HTTPException(409, "O grupo desta conta mudou. Confira de novo antes de enviar.")
    try:
        await envio.enviar(repo, id_relatorio, dados.mensagem, ctx.id_usuario, reenviar=dados.reenviar)
    except envio.JaEnviado as erro:
        raise HTTPException(409, str(erro)) from erro
    except envio.ErroEnvio as erro:
        await _registrar(repo, ctx, r, "enviou", f"não saiu para o grupo {r['nome_grupo'] or 'do cliente'}", str(erro))
        raise HTTPException(502, str(erro)) from erro
    await _registrar(repo, ctx, r, "enviou", f"enviado para o grupo {r['nome_grupo'] or 'do cliente'}")
    return {"ok": True}


@api.delete("/{id_relatorio}")
async def apagar(pedido: Request, id_relatorio: str = ID, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    r = await _abrir(repo.pool, id_relatorio, False)
    await banco.apagar(repo.pool, id_relatorio)
    await _registrar(repo, ctx, r, "excluiu", "apagado")
    return {"ok": True}
