"""Pagamento online da recarga pelo Asaas (11/12). Regras em app/cobranca/asaas.py.

  GET    /api/carteira/pagamento                  o que está ligado: cartão salvo (bandeira e final), recarga automática, Pix Automático
  POST   /api/carteira/pagar                      recarga agora: pix | cartao (novo) | cartao_salvo | link
  GET    /api/carteira/recargas/{id}/situacao     acompanha a recarga (a tela consulta enquanto o Pix não cai)
  DELETE /api/carteira/cartao                     esquece o cartão salvo (desliga a recarga automática)
  PUT    /api/carteira/recarga-automatica         liga/desliga: gatilho (saldo abaixo de), valor, teto do mês
  POST   /api/carteira/pix-automatico             cria a autorização mensal (devolve o QR do primeiro Pix)
  DELETE /api/carteira/pix-automatico             cancela a autorização

Os dados do cartão só passam por aqui para virar token no Asaas: não são gravados nem registrados em log.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import cobranca
from app.cobranca import asaas
from app.gestao import cache_curto
from app.gestao.repositorio import _linha
from app.gestao.rotas import GESTAO, Contexto, _repo

api = APIRouter(prefix="/api")


def _pool(pedido: Request) -> Any:
    return _repo(pedido).pool


def _ip(pedido: Request) -> str:
    return (pedido.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (pedido.client.host if pedido.client else "") or "127.0.0.1")


def _erro(erro: asaas.ErroAsaas) -> HTTPException:
    status = 422 if erro.status in (400, 422) or erro.codigo in ("sem_documento", "sem_cartao") else 502
    return HTTPException(status, erro.mensagem)


def _exigir_ligado() -> None:
    if not asaas.ligado():
        raise HTTPException(503, "Pagamento online ainda não ligado. Use \"Pedir recarga\" que a equipe LawChat envia o pagamento.")


async def _nome(pool: Any, id_escritorio: str) -> str:
    return str(await pool.fetchval("select nome from agentesia_escritorios where id = $1::uuid", id_escritorio) or "Escritório")


@api.get("/carteira/pagamento")
async def ver_pagamento(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    cfg = await asaas.config_asaas(pool, ctx.escritorio())
    titular = asaas.titular_para_painel(await asaas.dados_titular(pool, ctx.escritorio()))
    return {"ligado": asaas.ligado(), **asaas.para_painel(cfg), "titular": titular}


class Cartao(BaseModel):
    numero: str = Field(min_length=12, max_length=23)
    titular: str = Field(min_length=3, max_length=60)
    mes: int = Field(ge=1, le=12)
    ano: int = Field(ge=2024, le=2100)
    cvv: str = Field(min_length=3, max_length=4)


class Titular(BaseModel):
    """Só o que a conta não tem (o resto vem dos dados da conta: app/cobranca/asaas.py dados_titular)."""
    nome: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=120)
    cpf_cnpj: str | None = Field(default=None, max_length=18)
    cep: str | None = Field(default=None, max_length=9)
    numero_endereco: str | None = Field(default=None, max_length=10)
    telefone: str | None = Field(default=None, max_length=15)


class Pagar(BaseModel):
    valor_brl: float = Field(ge=20, le=20000)
    metodo: str = Field(pattern="^(pix|cartao|cartao_salvo|link)$")
    documento: str | None = Field(default=None, max_length=18)
    cartao: Cartao | None = None
    titular: Titular | None = None
    salvar_cartao: bool = True


@api.post("/carteira/pagar")
async def pagar(dados: Pagar, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    _exigir_ligado()
    pool = _pool(pedido)
    id_escritorio = ctx.escritorio()
    valor = round(dados.valor_brl, 2)
    if dados.documento and not asaas.documento_valido(dados.documento):
        raise HTTPException(422, "CPF ou CNPJ inválido.")
    if dados.metodo == "cartao" and not dados.cartao:
        raise HTTPException(422, "Preencha os dados do cartão.")
    nome = await _nome(pool, id_escritorio)
    api_asaas = asaas.ApiAsaas()
    metodo_recarga = {"pix": "pix", "cartao": "cartao", "cartao_salvo": "cartao", "link": "boleto"}[dados.metodo]
    cartao_antes: dict[str, Any] | None = None
    devolver_cartao = False
    async with pool.acquire() as conexao:
        recarga = dict(await conexao.fetchrow(
            """insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, pedido_por, observacao, detalhe)
               values ($1::uuid, $2, 'asaas', $3, $4::uuid, $5, $6::jsonb)
               returning id, id_escritorio, valor_brl::float8 as valor_brl""",
            id_escritorio, valor, metodo_recarga, ctx.id_usuario, "Pagamento online",
            json.dumps({"forma": dados.metodo})))
        try:
            if dados.metodo == "pix":
                cob = await asaas.cobrar_pix(conexao, api_asaas, recarga, nome, dados.documento)
            elif dados.metodo == "link":
                cob = await asaas.cobrar_link(conexao, api_asaas, recarga, nome, dados.documento)
            else:
                if dados.metodo == "cartao":
                    if not dados.salvar_cartao:          # cartão só desta vez: o que já estava salvo volta no fim
                        cartao_antes = (await asaas.config_asaas(conexao, id_escritorio)).get("cartao")
                        devolver_cartao = True
                    t = dados.titular or Titular()
                    await asaas.tokenizar_cartao(
                        conexao, api_asaas, id_escritorio, dados.cartao.model_dump(),
                        {"name": t.nome, "email": t.email, "cpfCnpj": asaas.so_digitos(t.cpf_cnpj),
                         "postalCode": asaas.so_digitos(t.cep), "addressNumber": t.numero_endereco,
                         "phone": asaas.so_digitos(t.telefone)}, _ip(pedido))
                cob = await asaas.cobrar_cartao_salvo(conexao, api_asaas, recarga, nome, ip=_ip(pedido))
        except asaas.ErroAsaas as erro:
            await conexao.execute(
                """update agentesia_recargas set situacao = 'cancelada', encerrada_em = now(), detalhe = detalhe || $2::jsonb
                    where id = $1""", recarga["id"], json.dumps({"erro": erro.mensagem[:300]}))
            raise _erro(erro) from erro
        finally:
            if devolver_cartao:                          # também na recusa: o cliente não pediu para guardar este
                await asaas.gravar_config(conexao, id_escritorio, {"cartao": cartao_antes})
        linha = _linha(await conexao.fetchrow(
            """update agentesia_recargas set id_externo = $2, metodo = $3, url_pagamento = $4, pix_copia_cola = $5,
                      pix_qr_base64 = $6, vencimento = $7, atualizado_em = now()
                where id = $1
                returning id, valor_brl::float8 as valor_brl, situacao, metodo, url_pagamento, pix_copia_cola,
                          pix_qr_base64, vencimento, criado_em""",
            recarga["id"], cob["id_externo"], cob["metodo"], cob.get("url_pagamento"), cob.get("pix_copia_cola"),
            cob.get("pix_qr_base64"), cob.get("vencimento")))
        if cob.get("status") in asaas.PAGO:           # cartão aprovado na hora: credita já (o webhook não credita de novo)
            await cobranca.confirmar_recarga(conexao, str(recarga["id"]), id_externo=cob["id_externo"],
                                             detalhe={"gateway": "asaas", "evento": "cartao_aprovado"})
            linha["situacao"] = "paga"
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_recargas", id_registro=str(linha["id"]),
        acao="pagou_recarga" if linha["situacao"] == "paga" else "gerou_cobranca",
        resumo=f"Recarga de R$ {valor:.2f} ({dados.metodo})")
    return linha


@api.get("/carteira/recargas/{id_recarga}/situacao")
async def situacao_da_recarga(id_recarga: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """A tela consulta enquanto espera o Pix. Se o webhook ainda não chegou, pergunta ao Asaas (e credita uma vez só)."""
    pool = _pool(pedido)
    linha = _linha(await pool.fetchrow(
        """select id, situacao, gateway, id_externo, valor_brl::float8 as valor_brl, paga_em from agentesia_recargas
            where id = $1::uuid and id_escritorio = $2::uuid""", id_recarga, ctx.escritorio()))
    if not linha:
        raise HTTPException(404, "Recarga não encontrada.")
    if linha["situacao"] == "pendente" and linha["gateway"] == "asaas" and linha["id_externo"] and asaas.ligado():
        try:
            pagamento = await asaas.ApiAsaas().pedir("GET", f"payments/{linha['id_externo']}")
        except asaas.ErroAsaas:
            pagamento = {}
        if pagamento.get("status") in asaas.PAGO:
            async with pool.acquire() as conexao, conexao.transaction():
                await cobranca.confirmar_recarga(conexao, id_recarga, id_externo=linha["id_externo"],
                                                 detalhe={"gateway": "asaas", "evento": "consulta"})
            linha["situacao"] = "paga"
    if linha["situacao"] == "paga":
        # Este GET (ou o webhook) creditou: a tela recarrega o saldo logo em seguida e não pode receber a cópia de antes.
        cache_curto.limpar_todos()
    carteira = await pool.fetchrow(
        """select (saldo_brl + bonus_brl)::float8 as disponivel from agentesia_carteiras where id_escritorio = $1::uuid""",
        ctx.escritorio())
    return {"id": str(linha["id"]), "situacao": linha["situacao"], "valor_brl": linha["valor_brl"],
            "disponivel_brl": float(carteira["disponivel"]) if carteira else None}


@api.delete("/carteira/cartao")
async def esquecer_cartao(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    cfg = await asaas.config_asaas(pool, ctx.escritorio())
    auto = {**(cfg.get("recarga_auto") or {}), "ligada": False}
    await asaas.gravar_config(pool, ctx.escritorio(), {"cartao": None, "recarga_auto": auto})
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                            tabela="agentesia_escritorios", id_registro=ctx.escritorio(),
                                            acao="removeu_cartao", resumo="Removeu o cartão da recarga")
    return {"ok": True}


class RecargaAuto(BaseModel):
    ligada: bool
    gatilho_brl: float | None = None
    valor_brl: float | None = None
    limite_mes_brl: float | None = None


@api.put("/carteira/recarga-automatica")
async def configurar_recarga_automatica(dados: RecargaAuto, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    cfg = await asaas.config_asaas(pool, ctx.escritorio())
    try:
        novo = asaas.validar_recarga_auto(dados.model_dump())
    except asaas.ErroAsaas as erro:
        raise _erro(erro) from erro
    if novo["ligada"]:
        _exigir_ligado()
        cartao = cfg.get("cartao") or {}
        if not cartao.get("token") or cartao.get("valido") is False:
            raise HTTPException(422, "Cadastre um cartão válido para ligar a recarga automática.")
    novo["falhas"] = 0
    await asaas.gravar_config(pool, ctx.escritorio(), {"recarga_auto": novo})
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_escritorios",
        id_registro=ctx.escritorio(), acao="recarga_automatica",
        resumo=(f"Ligou a recarga automática: R$ {novo['valor_brl']:.2f} quando o saldo ficar abaixo de "
                f"R$ {novo['gatilho_brl']:.2f}") if novo["ligada"] else "Desligou a recarga automática")
    return asaas.para_painel(await asaas.config_asaas(pool, ctx.escritorio()))


class PixAutomatico(BaseModel):
    valor_brl: float = Field(ge=50, le=20000)


@api.post("/carteira/pix-automatico")
async def criar_pix_automatico(dados: PixAutomatico, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    _exigir_ligado()
    pool = _pool(pedido)
    nome = await _nome(pool, ctx.escritorio())
    try:
        async with pool.acquire() as conexao:
            await asaas.criar_pix_automatico(conexao, asaas.ApiAsaas(), ctx.escritorio(), dados.valor_brl, nome)
    except asaas.ErroAsaas as erro:
        raise _erro(erro) from erro
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_escritorios",
        id_registro=ctx.escritorio(), acao="pix_automatico", resumo=f"Pediu Pix Automático de R$ {dados.valor_brl:.2f}/mês")
    return asaas.para_painel(await asaas.config_asaas(pool, ctx.escritorio()))


@api.delete("/carteira/pix-automatico")
async def cancelar_pix_automatico(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    try:
        async with pool.acquire() as conexao:
            await asaas.cancelar_pix_automatico(conexao, asaas.ApiAsaas(), ctx.escritorio())
    except asaas.ErroAsaas as erro:
        raise _erro(erro) from erro
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_escritorios",
        id_registro=ctx.escritorio(), acao="pix_automatico", resumo="Cancelou o Pix Automático")
    return asaas.para_painel(await asaas.config_asaas(pool, ctx.escritorio()))
