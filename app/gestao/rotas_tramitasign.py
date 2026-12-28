"""Integrações › TramitaSign: chave, responsável, modelos por produto e a escolha do assinador (ZapSign ou TramitaSign).

A escolha é uma só por escritório: ligar um desliga o outro (dono, 22/12: "não tem como ativar os dois"). Desligar não
apaga a chave nem os modelos: dá para voltar sem refazer nada, e o contrato já enviado segue no assinador em que nasceu.
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.canal.tramitasign import TramitaSign, URL_BASE
from app.canal.zapsign import ErroZapSign
from app.contrato import assinador
from app.contrato import dados as cdados
from app.contrato import modelos as cmodelos
from app.gestao.rotas import (GESTAO, Contexto, _final, _mudar_config_zapsign, _normalizar_modelos, _produto_ativado, _repo)

api = APIRouter(prefix="/api")
TIPO = "tramitasign"
# O que a IA coleta quando dá, mas não segura o contrato (igual à ZapSign): sem ele o campo sai em branco.
_NAO_OBRIGA = {"rg", "complemento", "telefone", "email", "@data_geracao", "@fixo"}


class Chave(BaseModel):
    token: str = Field(min_length=8, max_length=500)


class Escolha(BaseModel):
    assinador: Literal["zapsign", "tramitasign"]


class ContratoTramita(BaseModel):
    ids_modelos: list[str] = Field(min_length=1, max_length=20)
    id_usuario: str = Field(min_length=1, max_length=100)
    mapeamento: list[dict[str, Any]] = Field(default_factory=list)


def cliente(token: str, id_usuario: str | None = None) -> TramitaSign:
    # Só para teste local; em produção a variável não existe.
    return TramitaSign(token, os.environ.get("AGENTESIA_TRAMITASIGN_URL_TESTE", "").strip() or URL_BASE, id_usuario=id_usuario)


def _explicar(erro: ErroZapSign) -> str:
    if erro.motivo == "chave":
        return erro.detalhe if erro.detalhe.startswith("falta a permissão") else "O TramitaSign recusou a chave. Confira se copiou inteira."
    if erro.motivo in ("pagamento", "limite"):
        return f"O plano do TramitaSign não permite: {erro.detalhe or 'a API exige um plano pago, a partir do Essencial'}."
    if erro.motivo == "fora_do_ar":
        return "O TramitaSign não respondeu agora. Tente de novo em instantes."
    return f"O TramitaSign recusou o pedido: {erro.detalhe or erro.motivo}."


async def _do_escritorio(repo: Any, id_escritorio: str) -> tuple[TramitaSign, dict[str, Any]]:
    integracao = await repo.integracao(id_escritorio, TIPO) or {}
    token = await repo.ler_segredo(integracao.get("id_segredo_vault"))
    if not token:
        raise HTTPException(409, "Cole a chave do TramitaSign primeiro.")
    return cliente(token), integracao


async def _testar(c: TramitaSign) -> str | None:
    """Uma leitura de cada área que o contrato usa: diz de uma vez TODAS as permissões que faltam (só a de leitura dá para
    testar sem gravar nada na conta)."""
    async def ler(caminho: str) -> ErroZapSign | None:
        try:
            await c._pedir("GET", caminho, tentativas=2, params={"per_page": 1})
        except ErroZapSign as erro:
            return erro
        return None

    erros = [e for e in await asyncio.gather(ler("v1/documentos"), ler("v1/clientes"), ler("v2/assinaturas"), ler("v2/usuarios"),
                                             ler("v1/webhooks/endpoints")) if e]
    if not erros:
        return None
    permissoes = [e.detalhe.removeprefix("falta a permissão ").removesuffix(" na chave") for e in erros if e.detalhe.startswith("falta a permissão")]
    if permissoes and len(permissoes) == len(erros):
        return "A chave está certa, mas faltam permissões nela: " + ", ".join(dict.fromkeys(permissoes)) + "."
    return _explicar(next(e for e in erros if not e.detalhe.startswith("falta a permissão")))


async def _garantir_linha_do_contrato(repo: Any, id_escritorio: str) -> None:
    """Mensagens, lembretes e mídia pós-assinatura moram na linha 'zapsign': sem ela não haveria onde salvar."""
    await repo.pool.execute(
        """insert into agentesia_integracoes (id_escritorio, tipo, config, situacao) values ($1::uuid, 'zapsign', '{}'::jsonb, 'pendente')
           on conflict (id_escritorio, tipo) do nothing""", id_escritorio)


async def _ligar(repo: Any, ctx: Contexto, qual: str) -> None:
    linhas = await repo.integracoes(ctx.escritorio())
    alvo = linhas.get(qual) or {}
    if alvo.get("situacao") != "ok" or not alvo.get("tem_segredo"):
        raise HTTPException(409, f"Conecte a conta {'do TramitaSign' if qual == TIPO else 'da ZapSign'} antes de usar.")
    config = alvo.get("config") or {}
    if qual == TIPO and not (config.get("id_usuario") and cmodelos.validos(config.get("modelos"))):
        raise HTTPException(409, "Escolha os modelos e o responsável no TramitaSign antes de usar.")
    antes = assinador.do_escritorio({t: l.get("config") for t, l in linhas.items()})
    if antes == qual or TIPO not in linhas:
        return
    _, integracao = await _mudar_config_zapsign(repo, ctx.escritorio(), lambda c: {**c, "ativo": qual == TIPO}, tipo=TIPO)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_integracoes",
                                   id_registro=integracao["id"], acao="alterou",
                                   resumo=f"Assinador dos contratos: {assinador.NOMES[antes]} → {assinador.NOMES[qual]}")


async def _so_no_outro(repo: Any, ctx: Contexto, para: str) -> str:
    """Produtos com contrato de criança, adulto e a rogo no assinador em uso e sem isso no outro: trocar mandaria, calado, um
    contrato só em todos os casos."""
    linhas = await repo.integracoes(ctx.escritorio())
    configs = {t: (l or {}).get("config") or {} for t, l in linhas.items()}
    de = assinador.do_escritorio(configs)
    if de == para:
        return ""
    la = configs.get(para, {}).get("modelos")
    faltam = [m.get("id_ativado") for m in cmodelos.validos(configs.get(de, {}).get("modelos")) if m.get("casos")
              and not (cmodelos.modelo_do_produto(la, m.get("id_ativado"), m.get("id_agente")) or {}).get("casos")]
    if not faltam:
        return ""
    nomes = await repo.pool.fetch("select nome from agentesia_produtos_ativados where id = any($1::uuid[]) and excluido_em is null",
                                  [f for f in faltam if f])
    return ", ".join(n["nome"] for n in nomes)


async def _ligar_ao_salvar(repo: Any, ctx: Contexto) -> str | None:
    """Salvar o contrato no TramitaSign passa o escritório para ele, a não ser que outro produto ficasse sem os contratos de cada
    caso. Aí o contrato fica salvo, nada troca, e a tela diz o que falta."""
    if nomes := await _so_no_outro(repo, ctx, TIPO):
        return f"Os contratos continuam saindo pela ZapSign: escolha também no TramitaSign os contratos de {nomes}."
    await _ligar(repo, ctx, TIPO)
    return None


@api.put("/integracoes/assinador")
async def escolher(dados: Escolha, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    if nomes := await _so_no_outro(repo, ctx, dados.assinador):
        raise HTTPException(409, f"{nomes} tem um contrato para cada caso e no {assinador.NOMES[dados.assinador]} ainda não. "
                                 "Abra o contrato do produto e escolha os modelos lá antes de trocar.")
    await _ligar(repo, ctx, dados.assinador)
    return {"assinador": dados.assinador}


@api.put("/integracoes/tramitasign")
async def salvar_chave(dados: Chave, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Testa a chave antes de guardar: recusada, nada muda."""
    repo, token = _repo(pedido), dados.token.strip()
    if await repo.pool.fetchval(
            """select true from agentesia_integracoes i join vault.decrypted_secrets s on s.id = i.id_segredo_vault
               where i.tipo = $3 and i.id_escritorio <> $1::uuid and s.decrypted_secret = $2 limit 1""", ctx.escritorio(), token, TIPO):
        raise HTTPException(409, "Esta chave do TramitaSign já está ligada a outro escritório. Cada escritório usa a chave da própria conta.")
    if problema := await _testar(cliente(token)):
        raise HTTPException(400, problema)
    atual = await repo.integracao(ctx.escritorio(), TIPO)
    antes = await repo.ler_segredo((atual or {}).get("id_segredo_vault")) if atual else None
    id_segredo = await repo.guardar_segredo(f"agentesia_tramitasign_{ctx.escritorio()}", token, (atual or {}).get("id_segredo_vault"))
    config = {} if (antes or "").strip() == token else {"webhook_id": None, "webhook_em": None}
    try:
        integracao = await repo.salvar_integracao(ctx.escritorio(), TIPO, id_segredo_vault=id_segredo, final_segredo=_final(token),
                                                  situacao="ok", config=config)
    except asyncpg.CheckViolationError as erro:
        raise HTTPException(503, "O TramitaSign ainda não foi liberado neste servidor (falta a migração 036).") from erro
    await _garantir_linha_do_contrato(repo, ctx.escritorio())
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_integracoes",
                                   id_registro=integracao["id"], acao="conectou",
                                   resumo=f"Chave do TramitaSign salva (final {integracao['final_segredo']})")
    return integracao


@api.delete("/integracoes/tramitasign/token")
async def remover_chave(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Apaga a chave do cofre e deixa de usar o TramitaSign; os modelos escolhidos ficam."""
    repo = _repo(pedido)
    atual = await repo.integracao(ctx.escritorio(), TIPO)
    if not atual or not atual.get("id_segredo_vault"):
        return {"removido": False}
    # O aviso cadastrado na conta do escritório sai junto. Se a chave já não valer, segue: aviso sem dono é ignorado aqui.
    from app.canal.webhook import url_do_escritorio
    token, url = await repo.ler_segredo(atual["id_segredo_vault"]), url_do_escritorio(ctx.escritorio(), TIPO)
    if token and url:
        try:
            await cliente(token).remover_webhook(url)
        except ErroZapSign:
            pass
    integracao = await repo.salvar_integracao(ctx.escritorio(), TIPO, id_segredo_vault=None, final_segredo=None, situacao="pendente",
                                              config={"ativo": False, "webhook_id": None, "webhook_em": None})
    await repo.pool.execute("select vault.update_secret($1::uuid, '')", atual["id_segredo_vault"])
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_integracoes",
                                   id_registro=integracao["id"], acao="desconectou",
                                   resumo=f"Chave do TramitaSign removida (final {atual.get('final_segredo') or '?'})")
    return {"removido": True}


@api.get("/integracoes/tramitasign/modelos")
async def modelos(pedido: Request, ids: str | None = None, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Sem ids: os modelos e as pessoas da conta. Com ids ("301,302"): o que esses modelos pedem, já ligado aos dados do lead."""
    c, _ = await _do_escritorio(_repo(pedido), ctx.escritorio())
    try:
        if not ids:
            lista, pessoas = await asyncio.gather(c.modelos(), c.usuarios())
            return {"modelos": lista, "usuarios": pessoas}
        lido = await c.campos_dos_modelos(ids)
    except ErroZapSign as erro:
        raise HTTPException(502, _explicar(erro)) from erro
    for v in lido["livres"]:
        v["campo"] = cdados.campo_da_variavel(v["nome"]) or cdados.campo_da_variavel(v["rotulo"])
    return {**lido, "campos": {**{k: cdados.PEDIR.get(k, k) for k in cdados.CAMPOS},
                               "@data_geracao": "data da geração", "@fixo": "texto fixo"}}


@api.get("/integracoes/tramitasign/contrato")
async def contrato(pedido: Request, id_ativado: str | None = None, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """O contrato salvo: do produto (id_ativado) e o padrão do escritório."""
    repo = _repo(pedido)
    config = (await repo.integracao(ctx.escritorio(), TIPO) or {}).get("config") or {}
    proprio = None
    if id_ativado:
        produto = await _produto_ativado(repo, ctx.escritorio(), id_ativado)
        proprio = cmodelos.modelo_do_produto(config.get("modelos"), produto["id"], produto["id_agente"])
    return {"modelo": proprio, "padrao": cmodelos.padrao(config.get("modelos")), "id_usuario": config.get("id_usuario")}


@api.put("/integracoes/tramitasign/contrato")
async def salvar_contrato(dados: ContratoTramita, pedido: Request, id_ativado: str | None = None,
                          ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Grava os documentos que o lead assina (do produto, ou o padrão do escritório) e passa a usar o TramitaSign.
    O que o modelo pede vem da conta, não da tela: campo sem ligação ou modelo com erro nunca é salvo."""
    repo = _repo(pedido)
    c, integracao = await _do_escritorio(repo, ctx.escritorio())
    ids = list(dict.fromkeys(i.strip() for i in dados.ids_modelos if i.strip().isdigit()))
    if not ids:
        raise HTTPException(400, "Escolha pelo menos um modelo.")
    try:
        lido, lista, pessoas = await asyncio.gather(c.campos_dos_modelos(",".join(ids)), c.modelos(), c.usuarios())
    except ErroZapSign as erro:
        raise HTTPException(502, _explicar(erro)) from erro
    if not any(p["id"] == dados.id_usuario for p in pessoas):
        raise HTTPException(400, "Escolha o responsável pelos contratos (uma pessoa da sua conta do TramitaSign).")
    if lido["erros"]:
        raise HTTPException(400, "Corrija o modelo no TramitaSign antes: " + "; ".join(lido["erros"])[:300])
    enviados = {str(m.get("variavel") or ""): m for m in dados.mapeamento}
    sem = [v["rotulo"] for v in lido["livres"] if not (enviados.get(v["nome"]) or {}).get("campo")
           or (enviados[v["nome"]].get("campo") == "@fixo" and not str(enviados[v["nome"]].get("valor") or "").strip())]
    if sem:
        raise HTTPException(400, "Falta dizer de onde vem: " + ", ".join(sem) + ".")
    fora = [v["rotulo"] for v in lido["livres"] if v["opcoes"] and enviados[v["nome"]].get("campo") == "@fixo"
            and enviados[v["nome"]].get("valor") not in v["opcoes"]]
    if fora:
        raise HTTPException(400, f"\"{fora[0]}\" só aceita uma das opções do modelo.")
    mapeamento = [{"variavel": v["nome"], "campo": enviados[v["nome"]]["campo"], "valor": enviados[v["nome"]].get("valor")} for v in lido["livres"]]
    pedidos = {m["campo"] for m in mapeamento} | {v["campo"] for v in lido["do_cliente"] if v["campo"]}
    nomes = {m["id"]: m["nome"] for m in lista}
    item = _normalizar_modelos([{
        "id_modelo": ",".join(ids), "nome": " + ".join(nomes.get(i, f"Modelo {i}") for i in ids), "mapeamento": mapeamento,
        "obrigatorios": list(dict.fromkeys([*cdados.OBRIGATORIOS_PADRAO, *sorted(pedidos - _NAO_OBRIGA)]))}])[0]
    produto = await _produto_ativado(repo, ctx.escritorio(), id_ativado) if id_ativado else None

    def mudar(atual: dict[str, Any]) -> dict[str, Any]:
        novos = cmodelos.salvar_do_produto(atual.get("modelos"), item, produto["id"], produto["id_agente"]) if produto \
            else cmodelos.juntar_da_tela(atual.get("modelos"), [{**item, "padrao": True}], False)
        if cmodelos.perde_casos(atual.get("modelos"), novos):
            raise HTTPException(409, cmodelos.PERDERIA_CASOS)
        return {**atual, "modelos": novos, "id_usuario": dados.id_usuario}

    async def reler(conexao: Any) -> None:
        if produto:                                      # a ativação pode ter criado o agente enquanto a tela estava aberta
            novo = await conexao.fetchval("select id_agente from agentesia_produtos_ativados where id = $1::uuid", produto["id"])
            produto["id_agente"] = str(novo) if novo else None

    antes, integracao = await _mudar_config_zapsign(repo, ctx.escritorio(), mudar, ao_travar=reler, tipo=TIPO)
    if produto and produto["id_agente"]:
        from app.gestao.produtos import contrato_do_agente
        await contrato_do_agente(repo.pool, produto["id_agente"], True)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_integracoes",
                                   id_registro=integracao["id"], acao="alterou",
                                   resumo=f"Contrato (TramitaSign) {('do produto ' + produto['nome']) if produto else 'padrão do escritório'}: {item['nome']}",
                                   antes={"modelos": antes.get("modelos")}, depois={"modelos": integracao["config"].get("modelos")})
    faltam = await _ligar_ao_salvar(repo, ctx)
    aviso = await _ligar_aviso(repo, ctx, c)
    return {"modelo": item, "assinador": TIPO, "aviso_de_assinatura": aviso, "nao_trocou": faltam}


async def _ligar_aviso(repo: Any, ctx: Contexto, c: TramitaSign) -> str | None:
    """Cadastra o aviso de assinatura na conta (uma vez). Devolve o problema, ou None. Sem ele a consulta de 30 em 30 min cobre."""
    from app.canal.webhook import url_do_escritorio

    config = (await repo.integracao(ctx.escritorio(), TIPO) or {}).get("config") or {}
    if config.get("webhook_id"):
        return None
    url = url_do_escritorio(ctx.escritorio(), TIPO)
    if not url or not url.startswith("https://"):
        return "o servidor ainda não tem endereço público"
    try:
        ident = await c.criar_webhook(url)
    except ErroZapSign as erro:
        return _explicar(erro)
    await _mudar_config_zapsign(repo, ctx.escritorio(), lambda a: {
        **a, "webhook_id": ident or "cadastrado", "webhook_em": datetime.now(timezone.utc).isoformat()}, tipo=TIPO)
    return None
