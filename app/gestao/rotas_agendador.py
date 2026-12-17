"""Mensagens agendadas no painel (painel/src/telas/MensagensAgendadas.tsx), dono 16/12. Para todo escritório, com ou
sem IA, em qualquer plano (não gasta token).

  GET    /api/agendador                        situação: liberado (migração 029), números do escritório, cartões
  GET    /api/agendador/itens                  o índice: tudo que está e esteve agendado (filtros e página)
  POST   /api/agendador/itens/{id}/cancelar    POST /api/agendador/itens/{id}/conferido {saiu}
  GET    /api/agendador/execucoes              quem está em qual sequência
  POST   /api/agendador/execucoes/{id}/cancelar
  POST   /api/agendador/execucoes/{id}/pausar      guarda o que falta (dono, 17/12)
  POST   /api/agendador/execucoes/{id}/continuar   retoma de onde parou, com os mesmos intervalos
  POST   /api/agendador/agendar                pelo painel: número + telefone + (conteúdo e quando | sequência)
  GET/POST/PATCH/DELETE /api/agendador/sequencias[/{id}]
  GET/POST/PATCH/DELETE /api/agendador/modelos[/{id}]
  GET    /api/agendador/canais?sincronizar=1   números da conta (copiados da Helena)
  GET    /api/agendador/canais/{id}/modelos-oficiais
  POST   /api/agendador/arquivo                corpo = o arquivo (content-type, x-nome)
  GET    /api/agendador/metricas?dias=30

O envio não acontece aqui: o app agendador (app/entrada_agendador.py) tem o motor. O painel só grava na fila.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.agendador import regras
from app.agendador.banco import RepoAgendador
from app.agendador.servico import Agendador, ErroAcesso, publico, url_publica_do_app
from app.canal.helena_conta import ErroHelenaApi
from app.gestao.rotas import TODOS, Contexto, _repo

api = APIRouter(prefix="/api")

SEM_TABELA = "O Mensagem Agendada ainda não foi liberado: aplique a migração db/migracoes/029_agentesia_agendador.sql."


def _agendador(pedido: Request) -> Agendador:
    estado = pedido.app.state
    pool = _repo(pedido).pool
    atual = getattr(estado, "agendador_painel", None)
    if atual is None or atual.repo.pool is not pool:
        atual = Agendador(RepoAgendador(pool), helena_url=estado.cfg.helena_url)
        estado.agendador_painel = atual
    return atual


async def _liberado(pedido: Request) -> Agendador:
    ag = _agendador(pedido)
    if not await ag.repo.liberado():
        raise HTTPException(503, SEM_TABELA)
    return ag


def _quem(ctx: Contexto) -> str:
    return str(ctx.usuario.get("nome") or ctx.usuario.get("email") or "Equipe")


def _json(valor: Any) -> Any:
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, dict):
        return {k: _json(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_json(v) for v in valor]
    return valor


def _erro(e: Exception) -> HTTPException:
    if isinstance(e, ErroAcesso):
        return HTTPException(e.status, str(e))
    if isinstance(e, regras.ErroAgenda):
        return HTTPException(400, str(e))
    if isinstance(e, ErroHelenaApi):
        return HTTPException(502, f"A LawChat não respondeu ({e.motivo}). Tente de novo em instantes.")
    raise e


def _data(valor: str | None) -> datetime | None:
    if not valor:
        return None
    try:
        d = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError as erro:
        raise HTTPException(400, "Data inválida.") from erro
    return (d if d.tzinfo else d.replace(tzinfo=regras.fuso())).astimezone(timezone.utc)


# ---------------------------------------------------------------------------------------------- visão geral
@api.get("/agendador")
async def visao(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = _agendador(pedido)
    if not await ag.repo.liberado():
        return {"liberado": False, "aviso": SEM_TABELA}
    canais = await ag.repo.canais(ctx.escritorio())
    agora = regras.agora_utc()
    metricas = await ag.repo.metricas(ctx.escritorio(), agora - timedelta(days=30))
    return {"liberado": True, "canais": canais, "metricas": metricas, "janela_padrao": regras.JANELA_PADRAO,
            "parar_ao_responder_ligado": bool(url_publica_do_app())}


@api.get("/agendador/metricas")
async def metricas(pedido: Request, dias: int = 30, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    dias = max(1, min(int(dias), 365))
    return await ag.repo.metricas(ctx.escritorio(), regras.agora_utc() - timedelta(days=dias))


# ---------------------------------------------------------------------------------------------- índice
@api.get("/agendador/itens")
async def itens(pedido: Request, de: str | None = None, ate: str | None = None, situacao: str | None = None,
                canal: str | None = None, sequencia: str | None = None, busca: str | None = None, execucao: str | None = None,
                pagina: int = 1, por_pagina: int = 50, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    grupos = {"problemas": ["conferir", "falhou"], "abertas": ["pendente", "aguardando", "enviando"],
              "saiu": list(regras.SAIRAM)}
    situacoes = grupos.get(situacao or "") or ([s for s in (situacao or "").split(",") if s in regras.SITUACOES] or None)
    por_pagina = max(10, min(int(por_pagina), 200))
    pagina = max(1, int(pagina))
    lista, total = await ag.repo.itens(ctx.escritorio(), de=_data(de), ate=_data(ate), situacoes=situacoes, id_canal=canal,
                                       id_sequencia=sequencia, busca=busca, id_execucao=execucao, limite=por_pagina,
                                       deslocamento=(pagina - 1) * por_pagina)
    return {"itens": [_json(publico(i)) for i in lista], "total": total, "pagina": pagina, "por_pagina": por_pagina}


@api.post("/agendador/itens/{id_item}/cancelar")
async def cancelar(id_item: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return await ag.cancelar(ctx.escritorio(), id_item, quem=_quem(ctx))
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e


class Conferido(BaseModel):
    saiu: bool


@api.post("/agendador/itens/{id_item}/conferido")
async def conferido(id_item: str, dados: Conferido, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    return {"ok": await ag.repo.resolver_conferir(ctx.escritorio(), id_item, dados.saiu, _quem(ctx))}


@api.get("/agendador/execucoes")
async def execucoes(pedido: Request, situacao: str | None = None, sequencia: str | None = None,
                    ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    return {"execucoes": _json(await ag.repo.execucoes(ctx.escritorio(), situacao=situacao or None,
                                                       id_sequencia=sequencia or None, limite=200))}


@api.post("/agendador/execucoes/{id_execucao}/cancelar")
async def cancelar_execucao(id_execucao: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return await ag.cancelar_execucao(ctx.escritorio(), id_execucao, quem=_quem(ctx))
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e


@api.post("/agendador/execucoes/{id_execucao}/pausar")
async def pausar_execucao(id_execucao: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return await ag.pausar_execucao(ctx.escritorio(), id_execucao, quem=_quem(ctx))
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e


@api.post("/agendador/execucoes/{id_execucao}/continuar")
async def continuar_execucao(id_execucao: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return await ag.continuar_execucao(ctx.escritorio(), id_execucao, quem=_quem(ctx))
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e


# ---------------------------------------------------------------------------------------------- agendar pelo painel
class AgendarPainel(BaseModel):
    id_canal: str
    telefone: str = Field(max_length=30)
    nome: str | None = Field(default=None, max_length=120)
    quando: str | None = None
    conteudo: dict[str, Any] | None = None
    id_sequencia: str | None = None
    inicio: str | None = None
    primeira: str | None = None


@api.post("/agendador/agendar")
async def agendar(dados: AgendarPainel, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    escritorio = await ag.repo.escritorio(ctx.escritorio())
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    try:
        destino = await ag.destino_por_telefone(escritorio["id"], dados.id_canal, dados.telefone, dados.nome)
        if dados.id_sequencia:
            resposta = await ag.agendar_sequencia(escritorio, destino, dados.id_sequencia, inicio=_data(dados.inicio),
                                                  primeira=_data(dados.primeira), quem=_quem(ctx))
        else:
            quando = _data(dados.quando)
            if not quando:
                raise regras.ErroAgenda("Escolha quando enviar.")
            resposta = await ag.agendar(escritorio, destino, dados.conteudo or {}, quando, quem=_quem(ctx))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e
    return _json(resposta)


# ---------------------------------------------------------------------------------------------- sequências
class Sequencia(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    id_canal_helena: str | None = None
    descricao: str | None = Field(default=None, max_length=300)
    tipo_canal: str = "nao_oficial"
    passos: list[dict[str, Any]]
    janela: dict[str, Any] | None = None
    etiqueta: str | None = Field(default=None, max_length=60)
    parar_ao_responder: bool = True
    ativa: bool = True


def _sequencia_limpa(dados: Sequencia) -> dict[str, Any]:
    if dados.tipo_canal not in ("oficial", "nao_oficial"):
        raise regras.ErroAgenda("Tipo de número inválido.")
    if dados.tipo_canal == "oficial" and not dados.id_canal_helena:
        raise regras.ErroAgenda("Escolha o número oficial da sequência (os modelos aprovados são de cada número).")
    return {"nome": dados.nome.strip(), "descricao": (dados.descricao or "").strip() or None, "tipo_canal": dados.tipo_canal,
            "id_canal_helena": dados.id_canal_helena or None,
            "passos": regras.passos_limpos(dados.passos, dados.tipo_canal), "janela": regras.janela_limpa(dados.janela),
            "etiqueta": (dados.etiqueta or "").strip() or None, "parar_ao_responder": dados.parar_ao_responder,
            "ativa": dados.ativa}


@api.get("/agendador/sequencias")
async def sequencias(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    return {"sequencias": _json(await ag.repo.sequencias(ctx.escritorio()))}


@api.get("/agendador/sequencias/{id_sequencia}/resultados")
async def resultados_da_sequencia(id_sequencia: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    if not await ag.repo.sequencia(ctx.escritorio(), id_sequencia):
        raise HTTPException(404, "Sequência não encontrada.")
    return await ag.repo.resultados_da_sequencia(ctx.escritorio(), id_sequencia)


@api.post("/agendador/sequencias")
async def criar_sequencia(dados: Sequencia, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        limpa = _sequencia_limpa(dados)
    except regras.ErroAgenda as e:
        raise HTTPException(400, str(e)) from e
    id_sequencia = await ag.repo.salvar_sequencia(ctx.escritorio(), limpa, quem=_quem(ctx))
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                            tabela="agentesia_agendador_sequencias", id_registro=id_sequencia,
                                            acao="criou", resumo=f"Sequência criada ({limpa['nome']})")
    return {"id": id_sequencia}


@api.patch("/agendador/sequencias/{id_sequencia}")
async def mudar_sequencia(id_sequencia: str, dados: Sequencia, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        limpa = _sequencia_limpa(dados)
        await ag.repo.salvar_sequencia(ctx.escritorio(), limpa, id_sequencia, quem=_quem(ctx))
    except regras.ErroAgenda as e:
        raise HTTPException(400, str(e)) from e
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                            tabela="agentesia_agendador_sequencias", id_registro=id_sequencia,
                                            acao="alterou", resumo=f"Sequência alterada ({limpa['nome']})")
    return {"id": id_sequencia}


@api.delete("/agendador/sequencias/{id_sequencia}")
async def apagar_sequencia(id_sequencia: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        ok = await ag.repo.apagar_sequencia(ctx.escritorio(), id_sequencia)
    except regras.ErroAgenda as e:
        raise HTTPException(409, str(e)) from e
    if ok:
        await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(),
                                                tabela="agentesia_agendador_sequencias", id_registro=id_sequencia,
                                                acao="apagou", resumo="Sequência apagada")
    return {"ok": ok}


# ---------------------------------------------------------------------------------------------- modelos próprios
class Modelo(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    texto: str | None = Field(default=None, max_length=4000)
    midia_tipo: str | None = None
    midia_url: str | None = None
    midia_nome: str | None = Field(default=None, max_length=200)


def _modelo_limpo(dados: Modelo) -> dict[str, Any]:
    if dados.midia_tipo and dados.midia_tipo not in regras.TIPOS_MIDIA:
        raise HTTPException(400, "Tipo de anexo inválido.")
    if dados.midia_tipo and not (dados.midia_url or "").startswith(("https://", "http://")):
        raise HTTPException(400, "Anexe o arquivo.")
    if not (dados.texto or "").strip() and not dados.midia_url:
        raise HTTPException(400, "Escreva o texto ou anexe um arquivo.")
    return {"nome": dados.nome.strip(), "texto": (dados.texto or "").strip() or None,
            "midia_tipo": dados.midia_tipo if dados.midia_url else None, "midia_url": dados.midia_url or None,
            "midia_nome": dados.midia_nome if dados.midia_url else None}


@api.get("/agendador/modelos")
async def modelos(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    return {"modelos": _json(await ag.repo.modelos(ctx.escritorio()))}


@api.post("/agendador/modelos")
async def criar_modelo(dados: Modelo, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    return {"id": await ag.repo.salvar_modelo(ctx.escritorio(), _modelo_limpo(dados), quem=_quem(ctx))}


@api.patch("/agendador/modelos/{id_modelo}")
async def mudar_modelo(id_modelo: str, dados: Modelo, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return {"id": await ag.repo.salvar_modelo(ctx.escritorio(), _modelo_limpo(dados), id_modelo)}
    except regras.ErroAgenda as e:
        raise HTTPException(404, str(e)) from e


@api.delete("/agendador/modelos/{id_modelo}")
async def apagar_modelo(id_modelo: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    return {"ok": await ag.repo.apagar_modelo(ctx.escritorio(), id_modelo)}


# ---------------------------------------------------------------------------------------------- números e arquivos
@api.get("/agendador/canais")
async def canais(pedido: Request, sincronizar: bool = False, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    if sincronizar:
        try:
            return {"canais": await ag.sincronizar_canais(ctx.escritorio()), "sincronizado": True}
        except Exception as e:  # noqa: BLE001
            raise _erro(e) from e
    return {"canais": await ag.repo.canais(ctx.escritorio())}


@api.get("/agendador/canais/{id_canal}/modelos-oficiais")
async def modelos_oficiais(id_canal: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return {"modelos": await ag.modelos_oficiais(ctx.escritorio(), id_canal)}
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e


@api.get("/agendador/midias")
async def midias(pedido: Request, tipo: str | None = None, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """A Biblioteca de Mídia do escritório, para escolher um arquivo que já subiu (sequência, modelo ou mensagem)."""
    ag = await _liberado(pedido)
    if tipo and tipo not in regras.TIPOS_MIDIA:
        raise HTTPException(400, "Tipo inválido.")
    from app.agendador.servico import COTA_BIBLIOTECA
    return {**_json(await ag.repo.midias(ctx.escritorio(), tipo)), "limite_bytes": COTA_BIBLIOTECA}


@api.post("/agendador/arquivo")
async def arquivo(pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    ag = await _liberado(pedido)
    try:
        return await ag.guardar_arquivo(ctx.escritorio(), unquote(pedido.headers.get("x-nome") or "arquivo"),
                                        pedido.headers.get("content-type") or "", await pedido.body())
    except Exception as e:  # noqa: BLE001
        raise _erro(e) from e
