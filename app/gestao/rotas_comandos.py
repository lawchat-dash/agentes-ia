"""Painel de comandos da equipe LawChat (app/comandos), a parte que executa. Montada no app "painel".

  GET  /api/comandos/situacao    o app externo confere se o sistema está no ar com esta versão (não diz mais nada)
  POST /api/comandos/entrar      {email, senha, guardar}             → token deste painel (só a equipe LawChat)
  POST /api/comandos/abrir       {conversa}                          → o lead aberto na tela, as etapas e as bolinhas
  POST /api/comandos/previa      {funcao, conversa, id_lead, dados}  → o que vai acontecer (não muda nada)
  POST /api/comandos/executar    + {chave, visto}                    → faz
  POST /api/comandos/andamento   {conversa, id_lead, desde}          → o que a IA fez desde o comando

Em toda rota, menos situacao e entrar, a pessoa é conferida no banco (acesso.conferir) e o lead é procurado só dentro da
conta que está na tela. Para ver a prévia e executar, o id do lead mandado pelo navegador só vale se for o mesmo desta
conversa. Um comando por vez em cada lead, e a chave do pop-up não deixa o clique repetido fazer duas vezes (nem depois de
o servidor reiniciar: ela fica no histórico).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
import weakref
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.comandos import acesso, registro
from app.comandos import lead as do_lead
from app.comandos.base import Comando, Recusa, feito, texto_da_mensagem
from app.comandos.etapa import etapas_do_agente
from app.comandos.followup import mensagens_na_fila
from app.comandos.reexecutar import andamento as andamento_da_ia
from app.gestao import log_plataforma
from app.gestao.rotas import _anotar_falha_login, _chaves_login, _FALHAS_LOGIN, _login_bloqueado, _repo
from app.gestao.rotas_controle_ia import NAO_ACHOU, _achar, _dentro_do_limite, _limpo
from app.gestao.rotas_execucoes import mascarar_telefone

log = logging.getLogger("agentesia")
api = APIRouter(prefix="/api/comandos")

SEM_CONVERSA = "Abra o painel pelo botão de dentro de uma conversa."
POR_MINUTO = 150                      # pedidos por pessoa (o acompanhamento da resposta pergunta a cada 3 s)
_travas: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
_feitos: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()          # (lead, chave) → resultado


class Entrar(BaseModel):
    email: str = Field(max_length=200)
    senha: str = Field(max_length=200)
    guardar: bool = False


class Conversa(BaseModel):
    """O que o botão da Helena põe no link."""
    conta: str = Field("", max_length=200)
    sessao: str = Field("", max_length=200)
    contato: str = Field("", max_length=200)
    telefone: str = Field("", max_length=200)


class Abrir(BaseModel):
    conversa: Conversa


class Pedido(Abrir):
    id_lead: uuid.UUID
    funcao: str = Field("", max_length=40)
    dados: dict[str, Any] = {}


class Executar(Pedido):
    chave: uuid.UUID                  # uma por pop-up aberto
    visto: dict[str, str] = {}


class Andamento(Pedido):
    desde: datetime


async def _quem(pedido: Request) -> dict[str, Any]:
    try:
        usuario = await acesso.conferir(_repo(pedido).pool, pedido.app.state.assinador, pedido.headers.get("authorization"))
    except acesso.SemAcesso as sem:
        raise HTTPException(sem.status, sem.texto) from sem
    if not _dentro_do_limite(f"comandos:{usuario['id']}", POR_MINUTO):
        raise HTTPException(429, "Muitos pedidos em sequência. Espere um minuto.")
    return usuario


async def _escritorio(pedido: Request, conversa: Conversa) -> dict[str, Any]:
    try:
        conta = str(uuid.UUID(_limpo(conversa.conta)))
    except ValueError:
        raise HTTPException(400, SEM_CONVERSA) from None
    linha = await _repo(pedido).pool.fetchrow(
        "select id::text, nome from agentesia_escritorios where id_conta_helena = $1::uuid order by criado_em limit 1", conta)
    if linha is None:
        raise HTTPException(404, "Esta conta ainda não está cadastrada na IA da LawChat.")
    return {"id": linha["id"], "nome": linha["nome"], "conta": conta}


async def _quem_e_onde(pedido: Request, conversa: Conversa) -> tuple[dict[str, Any], dict[str, Any]]:
    """(pessoa, escritório da conta aberta). As duas idas ao banco vão juntas, mas quem não é da equipe ouve só isso: nem
    se a conta existe."""
    usuario, escritorio = await asyncio.gather(_quem(pedido), _escritorio(pedido, conversa), return_exceptions=True)
    for resultado in (usuario, escritorio):
        if isinstance(resultado, BaseException):
            raise resultado
    return usuario, escritorio            # type: ignore[return-value]


async def _comando(pedido: Request, conversa: Conversa, id_lead: uuid.UUID | None = None, funcao: str = "",
                   chave: str = "") -> Comando:
    """O lead sai da conversa que está na tela, dentro da conta dela. id_lead: o que a tela mostrou, para conferir."""
    usuario, escritorio = await _quem_e_onde(pedido, conversa)
    pool = _repo(pedido).pool
    sessao, contato, telefone = _limpo(conversa.sessao), _limpo(conversa.contato), _limpo(conversa.telefone, 30)
    if not (sessao or contato or telefone):
        raise HTTPException(400, SEM_CONVERSA)
    achado, lead = await asyncio.gather(
        _achar(pool, escritorio["id"], sessao, contato, telefone),
        do_lead.carregar(pool, escritorio["id"], str(id_lead)) if id_lead else asyncio.sleep(0))
    if not achado:
        raise HTTPException(404, NAO_ACHOU)
    aberto = str(achado[0]["id"])
    if id_lead and aberto != str(id_lead):
        raise HTTPException(409, "A conversa aberta agora é de outro lead. Atualize o painel.")
    lead = lead or await do_lead.carregar(pool, escritorio["id"], aberto)
    if lead is None:
        raise HTTPException(404, NAO_ACHOU)
    return Comando(pedido, usuario, escritorio, lead, sessao, funcao, chave)


def _funcao(id_funcao: str) -> Any:
    funcao = registro.POR_ID.get(id_funcao)
    if funcao is None:
        raise HTTPException(404, "Esta função não existe mais. Atualize o painel.")
    return funcao


def _erro(status: int, texto: str, **mais: Any) -> JSONResponse:
    return JSONResponse({"erro": texto, **mais}, status_code=status)


def _falha(erro: Exception) -> str:
    return f"{type(erro).__name__}: {erro}"[:500]


# ------------------------------------------------------------------------------------------------ entrada
@api.get("/situacao")
async def situacao() -> dict[str, Any]:
    return {"ok": True, "funcoes": len(registro.FUNCOES)}


@api.post("/entrar")
async def entrar(dados: Entrar, pedido: Request) -> dict[str, Any]:
    pool = _repo(pedido).pool
    # O app externo diz o IP de quem está na tela (x-comandos-ip); o deste pedido é o do próprio app. Quem segura a senha
    # errada é o limite por e-mail, que é o mesmo do painel.
    chaves = _chaves_login(pedido, dados.email.strip())[:1]
    chaves.append(f"ip:comandos:{(pedido.headers.get('x-comandos-ip') or '?')[:60]}")
    if _login_bloqueado(chaves):
        raise HTTPException(429, "Muitas tentativas erradas. Espere 15 minutos e tente de novo.")
    try:
        token, usuario = await acesso.entrar(pool, pedido.app.state.assinador, dados.email, dados.senha, guardar=dados.guardar)
    except acesso.SemAcesso as sem:
        if sem.status == 401:
            _anotar_falha_login(chaves)
        await log_plataforma.registrar(pedido, funcao="comandos.entrar", rotulo="Painel de comandos: entrada recusada",
                                       referencia=dados.email, status="erro", erro=sem.texto)
        raise HTTPException(sem.status, sem.texto) from sem
    for chave in chaves:
        _FALHAS_LOGIN.pop(chave, None)
    await log_plataforma.registrar(pedido, funcao="comandos.entrar", rotulo="Painel de comandos: entrou",
                                   id_usuario=usuario["id"], papel=usuario["papel"])
    return {"token": token, "nome": usuario["nome"]}


# ------------------------------------------------------------------------------------------------ o painel
@api.post("/abrir")
async def abrir(dados: Abrir, pedido: Request) -> dict[str, Any]:
    c = await _comando(pedido, dados.conversa)
    lead = c.lead
    etapas, lead["agendadas"] = await asyncio.gather(
        etapas_do_agente(c.pool, lead), mensagens_na_fila(c.pool, c.id_escritorio, lead["telefone"]))
    ia, motivo, tom = do_lead.estado_da_ia(lead)
    funcoes = []
    for f in registro.FUNCOES:
        legenda, tom_da_legenda = f.legenda(lead)
        funcoes.append({"id": f.id, "nome": f.nome, "frase": f.frase, "icone": f.icone, "cor": f.cor, "consulta": f.consulta,
                        "legenda": legenda, "tom": tom_da_legenda})
    return {
        "usuario": c.usuario["nome"], "escritorio": c.escritorio["nome"], "funcoes": funcoes, "etapas": etapas,
        "lead": {"id": c.id_lead, "nome": lead["nome"] or "Sem nome", "telefone": mascarar_telefone(lead["telefone"]),
                 "agente": lead["agente"] or "Sem agente", "ia": ia, "ia_motivo": motivo, "ia_tom": tom,
                 "esperando": lead["sem_resposta"], "ultima": lead["fala_em"].isoformat() if lead["fala_em"] else None,
                 "fala": texto_da_mensagem(lead["fala_tipo"], lead["fala_texto"], lead["fala_extraido"], 220) if lead["fala_em"] else ""}}


@api.post("/previa")
async def ver_previa(dados: Pedido, pedido: Request) -> Any:
    c = await _comando(pedido, dados.conversa, dados.id_lead, dados.funcao)
    funcao = _funcao(dados.funcao)
    try:
        quadro = await funcao.previa(c, dados.dados)
    except Recusa as recusa:
        return _erro(recusa.status, recusa.texto)
    except Exception as erro:
        log.exception("painel de comandos: a prévia de %s falhou no lead %s", funcao.id, c.id_lead)
        return _erro(500, f"Deu erro ao conferir o lead: {_falha(erro)}")
    return {**quadro, "visto": do_lead.visto(c.lead)}


@api.post("/executar")
async def executar(dados: Executar, pedido: Request) -> Any:
    chave, inicio = str(dados.chave), time.monotonic()
    trava = _travas.setdefault(str(dados.id_lead), asyncio.Lock())
    async with trava:                                       # o segundo clique espera o primeiro e recebe o resultado dele
        c = await _comando(pedido, dados.conversa, dados.id_lead, dados.funcao, chave)
        funcao = _funcao(dados.funcao)
        if pronto := _feitos.get((c.id_lead, chave)):
            return pronto
        if await c.pool.fetchval(
                """select 1 from agentesia_alteracoes where tabela = 'agentesia_leads' and id_registro = $1::uuid and situacao = 'ok'
                     and depois ->> 'chave' = $2 and criado_em > now() - interval '1 day' limit 1""", c.id_lead, chave):
            return feito("Este comando já foi feito", "O clique repetido não fez nada de novo.")
        agora_visto = do_lead.visto(c.lead)
        mudou = [do_lead.MUDOU[k] for k in funcao.olha if dados.visto.get(k) != agora_visto[k]]
        if mudou:
            return _erro(409, f"Enquanto você olhava, {' e '.join(mudou)}. Confira de novo antes de confirmar.", mudou=True)

        async def anotar(**como: Any) -> None:
            await log_plataforma.registrar(
                pedido, funcao=f"comandos.{funcao.id}", rotulo=f"Painel de comandos: {funcao.nome}", ctx=c.ctx, referencia=c.id_lead,
                payload=dados.dados, duracao_ms=(time.monotonic() - inicio) * 1000, **como)
        try:
            resultado = await funcao.executar(c, dados.dados)
        except Recusa as recusa:
            await anotar(resultado={"recusado": recusa.texto})
            return _erro(recusa.status, recusa.texto)
        except Exception as erro:
            log.exception("painel de comandos: %s falhou no lead %s", funcao.id, c.id_lead)
            texto = _falha(erro)
            try:
                await c.registrar(funcao.id, f"{funcao.nome}: falhou", situacao="erro", erro=texto)
            except Exception:                               # o banco pode ser a própria falha
                log.exception("a falha não foi para o histórico do lead %s", c.id_lead)
            await anotar(status="erro", erro=texto)
            return _erro(500, f"Deu erro no sistema: {texto}. Confira a conversa antes de tentar de novo.")
        _feitos[(c.id_lead, chave)] = resultado
        while len(_feitos) > 500:
            _feitos.popitem(last=False)
        await anotar(resultado={"titulo": resultado["titulo"], "texto": resultado["texto"]})
        return resultado


@api.post("/andamento")
async def ver_andamento(dados: Andamento, pedido: Request) -> dict[str, Any]:
    _, escritorio = await _quem_e_onde(pedido, dados.conversa)
    pool, id_lead = _repo(pedido).pool, str(dados.id_lead)
    if not await pool.fetchval("select 1 from agentesia_leads where id = $1::uuid and id_escritorio = $2::uuid", id_lead,
                               escritorio["id"]):
        raise HTTPException(404, NAO_ACHOU)
    desde = dados.desde if dados.desde.tzinfo else dados.desde.replace(tzinfo=timezone.utc)
    return await andamento_da_ia(pool, id_lead, desde)
