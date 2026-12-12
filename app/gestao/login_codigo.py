"""Entrar no painel com o código que a plataforma manda (e-mail ou telefone), sem senha nossa.

Usa o mesmo login da tela oficial da plataforma (API interna, a mesma de painel_crm.py):

  enviar       POST {login}/auth/v2/login/send-otp
               e-mail:   {"email","type":"EMAIL","website":"","partnerId"}
               telefone: {"phoneNumber","type":"PHONENUMBER","website":"","partnerId"}   (DDD + número, sem 55)
  confirmar    POST {login}/auth/v2/login/authenticate
               {"grantType":"OTP","partnerId","internalDeviceId": id do navegador,"email"|"phoneNumber","password": código}
               -> accessToken (JWT) e refreshToken
  empresas     GET  {login}/core/v4/company/filter/me?pageSize=50&page=1&orderBy=name&userId=…&searchableText=
               &includeDetails=ALL   Authorization: Bearer <accessToken>
               ids das empresas = id_conta_helena dos nossos escritórios

Cabeçalhos: Content-Type/Accept json, Origin e Referer = AGENTESIA_HELENA_PARCEIRO_ORIGEM (ex.: https://advmidia.wts.chat).

O accessToken só PROVA a identidade: lemos o payload do JWT (sem validar a assinatura, que é da plataforma; ele veio
direto dela por TLS) para pegar id/e-mail/telefone/nome e conferir que bate com o que a pessoa digitou, usamos o token
na consulta de empresas e o descartamos na mesma requisição. Nunca vai para banco, log, exceção ou resposta. O código
digitado também nunca vai para log. Em log só entram as CHAVES das respostas (para ajustar o formato), nunca valores.

Quem entra:
  1. usuário nosso ligado ao id da plataforma (id_usuario_helena) ou com o mesmo e-mail;
     equipe LawChat (papéis *_lawchat) entra se já existir; cliente precisa do escritório ativo;
  2. senão, o primeiro escritório ativo cuja conta está nas empresas da pessoa: cria o usuário ligado a ele
     (gestor se o perfil na empresa for admin/dono, senão atendente; sem senha utilizável; trocar_senha falso).
     Reserva: se a consulta de empresas falhar, procura a pessoa (id/e-mail) nos usuários de cada conta ativa, com o
     token permanente do escritório (usuarios_helena.listar).

Configuração (ambiente): AGENTESIA_HELENA_LOGIN_URL (valor certo: https://api.wts.chat, o mesmo do n8n; wapi.wts.chat
vira api.wts.chat, com o wapi só de reserva; sem ela usa
AGENTESIA_HELENA_INTERNA_URL), AGENTESIA_HELENA_PARCEIRO_ID, AGENTESIA_HELENA_PARCEIRO_ORIGEM.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import time
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.canal.helena_conta import ErroHelenaApi, HelenaConta
from app.gestao import usuarios_helena
from app.gestao.rotas import (PAPEIS_LAWCHAT, _anotar_falha_login, _chaves_login, _FALHAS_LOGIN, _gravar_sessao,
                              _login_bloqueado, _repo)

log = logging.getLogger("agentesia")
api = APIRouter(prefix="/api")

TIMEOUT_S = 15.0
TIMEOUT_LISTA_S = 8.0
# Nos testes: um httpx.MockTransport no lugar da rede.
TRANSPORTE: httpx.AsyncBaseTransport | None = None

# Nome do campo do telefone nos dois pedidos (fácil de ajustar se a plataforma mudar).
CAMPO_TELEFONE = "phoneNumber"
TIPO_TELEFONE = "PHONENUMBER"

NAVEGADOR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/140.0.0.0 Safari/537.36")

GENERICO = "Se este acesso tiver permissão, o código chega em instantes."
FORA_DO_AR = "Não foi possível falar com a plataforma agora. Tente de novo em instantes."
CODIGO_ERRADO = "Código errado ou vencido. Confira os 6 dígitos ou peça um novo código."
SEM_ESCRITORIO = "Este acesso não está ligado a nenhum escritório ativo no LawChat. Fale com o responsável do escritório."
CONTA_CANCELADA = "A conta deste escritório está cancelada no LawChat, e o acesso foi encerrado. Para voltar, fale com a equipe LawChat."

# Envio de código: por e-mail/telefone 5 em 15 min; por IP 20 em 15 min.
_ENVIOS: dict[str, list[float]] = {}
_JANELA_ENVIO_S, _MAX_ENVIOS_ID, _MAX_ENVIOS_IP = 15 * 60, 5, 20


# ============================================================================ configuração
def configuracao() -> dict[str, str]:
    def ler(nome: str) -> str:
        # Sem espaços nem aspas coladas no valor (no painel de variáveis é fácil colar "valor" com aspas).
        return (os.environ.get(nome) or "").strip().strip("\"'").strip()

    url = ler("AGENTESIA_HELENA_LOGIN_URL") or ler("AGENTESIA_HELENA_INTERNA_URL")
    return {"url": url.rstrip("/"), "parceiro": ler("AGENTESIA_HELENA_PARCEIRO_ID").lower(),
            "origem": ler("AGENTESIA_HELENA_PARCEIRO_ORIGEM").rstrip("/")}


def _cfg() -> dict[str, str]:
    cfg = configuracao()
    if not all(cfg.values()):
        raise HTTPException(503, "A entrada por código ainda não está configurada. Use \"Entrar com senha\".")
    return cfg


def _cabecalhos(cfg: dict[str, str], token: str | None = None) -> dict[str, str]:
    # Os mesmos cabeçalhos da tela oficial (navegador): sem User-Agent de navegador, a borda da plataforma pode recusar.
    cab = {"Content-Type": "application/json", "Accept": "application/json, text/plain, */*",
           "Accept-Language": "pt-BR,pt;q=0.9", "Origin": cfg["origem"], "Referer": cfg["origem"] + "/",
           "User-Agent": NAVEGADOR}
    if token:
        cab["Authorization"] = f"Bearer {token}"
    return cab


# A plataforma responde nos dois endereços; o firewall dela (CloudFront/AWS) às vezes barra o servidor num deles com um
# 403 em HTML. O n8n, que roda num servidor, usa o api.wts.chat. Barrou num, tenta o outro, e lembra o que funcionou.
_GEMEOS = {"wapi.wts.chat": "api.wts.chat", "api.wts.chat": "wapi.wts.chat"}
_URL_BOA: dict[str, str] = {}


def _enderecos(url: str) -> list[str]:
    base = url.rstrip("/")
    esquema, _, host = base.partition("://")
    outro = _GEMEOS.get(host)
    lista = [base] + ([f"{esquema}://{outro}"] if outro else [])
    if outro:                                  # sempre o api.wts.chat primeiro (o do n8n); o wapi fica de reserva
        lista = [f"{esquema}://api.wts.chat", f"{esquema}://wapi.wts.chat"]
    preferido = _URL_BOA.get(base)
    return [preferido] + [u for u in lista if u != preferido] if preferido in lista else lista


def _barrado(resposta: httpx.Response) -> bool:
    """403/401/429 que não veio da API (página HTML do firewall), não um "não" da plataforma."""
    tipo = resposta.headers.get("content-type", "")
    return resposta.status_code in (401, 403, 429) and "json" not in tipo


async def _post(http: httpx.AsyncClient, cfg: dict[str, str], caminho: str, corpo: dict[str, Any],
                token: str | None = None) -> httpx.Response:
    """POST na plataforma, com o endereço gêmeo de reserva. Atualiza cfg["url"] com o endereço que respondeu."""
    ultimo_erro: httpx.HTTPError | None = None
    resposta: httpx.Response | None = None
    original = cfg["url"]
    for url in _enderecos(original):
        try:
            resposta = await http.post(f"{url}{caminho}", headers=_cabecalhos(cfg, token), content=json.dumps(corpo).encode())
        except httpx.HTTPError as erro:
            ultimo_erro = erro
            log.warning("login por código: %s sem resposta (%s) em %s", caminho.rsplit("/", 1)[-1], type(erro).__name__, url)
            continue
        if _barrado(resposta):
            log.warning("login por código: %s barrado HTTP %s (%s) em %s", caminho.rsplit("/", 1)[-1],
                        resposta.status_code, resposta.headers.get("content-type", "-"), url)
            continue
        cfg["url"] = url
        _URL_BOA[original] = url
        return resposta
    if resposta is not None:
        return resposta
    raise ultimo_erro or httpx.ConnectError("sem endereço")


# ============================================================================ verificação
# O painel confere sozinho (ao ligar e a cada INTERVALO_CONFERIR_S) se a plataforma de login responde, sem mandar código
# a ninguém: um send-otp com corpo vazio só devolve "telefone inválido" em JSON. Resposta em JSON = caminho aberto;
# 403 em HTML = firewall barrando o servidor; sem resposta = rede. O resultado fica em ESTADO (a tela de entrar e o
# /saude leem), escolhe o endereço que funciona e, quando muda, vai para Superadmin › Logs.
INTERVALO_CONFERIR_S = 15 * 60
# 11/12 (dono: "o aviso de instável aparece à toa"): uma falha solta não acende o aviso; só FALHAS_PARA_AVISAR seguidas.
# Depois de uma falha, confere de novo em INTERVALO_REFAZER_S (não espera 15 min com a tela avisando).
FALHAS_PARA_AVISAR = 2
INTERVALO_REFAZER_S = 2 * 60
ESTADO: dict[str, Any] = {"ok": None, "endereco": None, "detalhe": {}, "conferido_em": None, "falhas_seguidas": 0}


async def conferir_plataforma(http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Confere os endereços da plataforma (sem enviar código) e atualiza ESTADO. Nunca levanta exceção."""
    cfg = configuracao()
    if not cfg["url"]:
        ESTADO.update(ok=None, endereco=None, detalhe={"config": "sem AGENTESIA_HELENA_LOGIN_URL"}, conferido_em=time.time())
        return dict(ESTADO)
    detalhe: dict[str, str] = {}
    bom: str | None = None
    proprio = http is None
    http = http or _cliente()
    try:
        for url in _enderecos(cfg["url"]):
            try:
                r = await http.post(f"{url}/auth/v2/login/send-otp", headers=_cabecalhos(cfg), content=b"{}")
            except httpx.HTTPError as erro:
                detalhe[url] = f"sem resposta ({type(erro).__name__})"
                continue
            if _barrado(r):
                detalhe[url] = f"barrado pelo firewall (HTTP {r.status_code})"
                continue
            detalhe[url] = f"responde (HTTP {r.status_code})"
            bom = bom or url
    finally:
        if proprio:
            await http.aclose()
    if bom:
        _URL_BOA[cfg["url"].rstrip("/")] = bom
    falhas = 0 if bom else int(ESTADO.get("falhas_seguidas") or 0) + 1
    ESTADO.update(ok=bom is not None or falhas < FALHAS_PARA_AVISAR, endereco=bom, detalhe=detalhe,
                  conferido_em=time.time(), falhas_seguidas=falhas)
    return dict(ESTADO)


async def vigiar_plataforma(pool: Any = None) -> None:
    """Laço leve do painel: confere a plataforma de login de tempos em tempos e registra quando cai ou volta."""
    from app.gestao import log_plataforma

    antes: bool | None = None
    while True:
        estado = await conferir_plataforma()
        if estado["ok"] is not None and estado["ok"] != antes:
            if estado["ok"]:
                log.info("login por código: plataforma responde em %s", estado["endereco"])
            else:
                log.error("login por código: a plataforma NÃO responde ao servidor (%s). Quem tentar entrar com código vai "
                          "ver o aviso para usar a senha.", "; ".join(f"{u}: {d}" for u, d in estado["detalhe"].items()))
            # No Log: toda mudança, e já a primeira conferência se ela falhar (o painel ligou com o login fora).
            if pool is not None and (antes is not None or not estado["ok"]):
                await log_plataforma.registrar(
                    pool, funcao="login_codigo.plataforma",
                    rotulo="Login por código voltou" if estado["ok"] else "Login por código fora: a plataforma não responde ao servidor",
                    resultado=estado["detalhe"], status="ok" if estado["ok"] else "erro",
                    erro=None if estado["ok"] else "; ".join(f"{u}: {d}" for u, d in estado["detalhe"].items()))
            antes = estado["ok"]
        await asyncio.sleep(INTERVALO_REFAZER_S if estado.get("falhas_seguidas") else INTERVALO_CONFERIR_S)


def _cliente() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT_S, transport=TRANSPORTE) if TRANSPORTE else httpx.AsyncClient(timeout=TIMEOUT_S)


# ============================================================================ identificador
class Pedido(BaseModel):
    email: str | None = None
    telefone: str | None = None


class Confirmar(Pedido):
    codigo: str
    dispositivo: str | None = None


_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")


def telefone_normalizado(bruto: str) -> str | None:
    """DDD + número (10 ou 11 dígitos), sem o 55."""
    digitos = re.sub(r"\D", "", bruto or "")
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        digitos = digitos[2:]
    return digitos if len(digitos) in (10, 11) and not digitos.startswith("0") else None


def _identificador(dados: Pedido) -> tuple[str, str]:
    """('email', e-mail) ou ('telefone', DDD+número). 400 se nenhum dos dois for válido."""
    if dados.email and dados.email.strip():
        email = dados.email.strip().lower()
        if not _EMAIL.match(email):
            raise HTTPException(400, "Digite um e-mail válido.")
        return "email", email
    if dados.telefone and dados.telefone.strip():
        telefone = telefone_normalizado(dados.telefone)
        if not telefone:
            raise HTTPException(400, "Digite o celular com DDD (ex.: 31 98693-6492).")
        return "telefone", telefone
    raise HTTPException(400, "Digite o e-mail ou o celular.")


def _campo(tipo: str, valor: str) -> dict[str, str]:
    return {"email": valor} if tipo == "email" else {CAMPO_TELEFONE: valor}


def _chaves(pedido: Request, tipo: str, valor: str) -> list[str]:
    """Chaves do limite de tentativas (as mesmas do login por senha para e-mail e IP)."""
    return _chaves_login(pedido, valor if tipo == "email" else f"tel:{valor}")


def _mascarar(tipo: str, valor: str) -> str:
    if tipo == "email":
        nome, _, dominio = valor.partition("@")
        return nome[:2] + "…@" + dominio
    return "…" + valor[-4:]


def _dispositivo(bruto: str | None, pedido: Request, valor: str) -> str:
    """Id do navegador (o front gera um UUID e guarda). Sem ele, um UUID derivado do navegador e do acesso."""
    if bruto and re.fullmatch(r"[0-9a-fA-F-]{32,36}", bruto.strip()):
        return bruto.strip().lower()
    base = f"{pedido.headers.get('user-agent', '')}|{valor}".encode()
    return str(uuid.UUID(hashlib.sha256(base).hexdigest()[:32]))


# ============================================================================ token (só leitura do payload)
def claims_do_token(token: str) -> dict[str, Any]:
    """Payload do JWT sem validar a assinatura. Nada aqui vai para log."""
    try:
        parte = token.split(".")[1]
        parte += "=" * (-len(parte) % 4)
        dados = json.loads(base64.urlsafe_b64decode(parte.encode()))
        return dados if isinstance(dados, dict) else {}
    except (IndexError, ValueError):
        return {}


def _texto(claims: dict[str, Any], *chaves: str) -> str | None:
    for chave in chaves:
        valor = claims.get(chave)
        if isinstance(valor, str) and valor.strip():
            return valor.strip()
    return None


def identidade(claims: dict[str, Any]) -> dict[str, str | None]:
    telefone = _texto(claims, "phone_number", "phoneNumber")
    if telefone:                                     # "+55|31986936492"
        telefone = telefone_normalizado(telefone.split("|")[-1])
    email = _texto(claims, "email")
    return {"id": _texto(claims, "nameid", "id", "sub", "userId"), "email": email.lower() if email else None,
            "telefone": telefone, "nome": _texto(claims, "unique_name", "name", "given_name")}


def _token(dados: Any) -> str | None:
    if isinstance(dados, dict):
        for chave in ("accessToken", "access_token", "token"):
            if isinstance(dados.get(chave), str) and dados[chave]:
                return dados[chave]
    return None


def _chaves_de(dados: Any) -> list[str]:
    return sorted(dados.keys()) if isinstance(dados, dict) else [type(dados).__name__]


# ============================================================================ rotas
@api.get("/entrar/codigo/estado")
async def estado_do_codigo() -> dict[str, Any]:
    """Para a tela de entrar: o código está disponível? (sem dado nenhum além disso)."""
    configurado = all(configuracao().values())
    return {"configurado": configurado, "disponivel": configurado and ESTADO["ok"] is not False}


@api.post("/entrar/codigo")
async def pedir_codigo(dados: Pedido, pedido: Request) -> dict[str, Any]:
    cfg = _cfg()
    tipo, valor = _identificador(dados)
    chave_id, chave_ip = _chaves(pedido, tipo, valor)
    agora = time.time()
    for chave, limite in ((chave_id, _MAX_ENVIOS_ID), (chave_ip, _MAX_ENVIOS_IP)):
        recentes = [t for t in _ENVIOS.get(chave, []) if agora - t < _JANELA_ENVIO_S]
        _ENVIOS[chave] = recentes
        if len(recentes) >= limite:
            raise HTTPException(429, "Muitos códigos pedidos seguidos. Espere 15 minutos e tente de novo.")
    if _login_bloqueado([chave_id, chave_ip]):
        raise HTTPException(429, "Muitas tentativas erradas. Espere 15 minutos e tente de novo.")
    for chave in (chave_id, chave_ip):
        _ENVIOS.setdefault(chave, []).append(agora)

    corpo = {**_campo(tipo, valor), "type": "EMAIL" if tipo == "email" else TIPO_TELEFONE, "website": "",
             "partnerId": cfg["parceiro"]}
    try:
        async with _cliente() as http:
            resposta = await _post(http, cfg, "/auth/v2/login/send-otp", corpo)
    except httpx.HTTPError as erro:
        log.warning("login por código: send-otp sem resposta (%s) em %s", type(erro).__name__, cfg["url"])
        raise HTTPException(503, FORA_DO_AR) from None
    if resposta.status_code < 400:
        # Com parceiro errado a plataforma também responde 200 e o código não chega: o log mostra o final do parceiro,
        # a origem e o endereço usados, para conferir com a tela oficial (parceiro certo termina em …8b47).
        log.warning("login por código: send-otp aceito HTTP %s para %s (parceiro …%s, origem %s, em %s)",
                    resposta.status_code, _mascarar(tipo, valor), cfg["parceiro"][-4:], cfg["origem"], cfg["url"])
        return {"ok": True, "mensagem": GENERICO}

    try:
        erro_json = resposta.json()
    except ValueError:
        erro_json = None
    erro_json = erro_json if isinstance(erro_json, dict) else {}
    chave = str(erro_json.get("key") or "")
    texto = str(erro_json.get("text") or "")[:160]
    # Nunca o telefone/e-mail inteiro: só o status, a chave e o texto da plataforma (e o tipo de conteúdo, se não for JSON).
    log.warning("login por código: send-otp recusado HTTP %s key=%s text=%r tipo=%s para %s em %s",
                resposta.status_code, chave or "-", texto or "-", resposta.headers.get("content-type", "-"),
                _mascarar(tipo, valor), cfg["url"])
    espera = (erro_json.get("customData") or {}).get("waitSecondsUntilNextOtp") \
        if isinstance(erro_json.get("customData"), dict) else None
    if isinstance(espera, (int, float)) and espera > 0:
        # A plataforma só manda um código por minuto (e responde 500 com a espera).
        raise HTTPException(429, f"Um código acabou de ser enviado. Aguarde {int(espera)} segundos para pedir outro.")
    if not erro_json and resposta.status_code in (401, 403, 429):
        asyncio.create_task(conferir_plataforma())       # o firewall barrou: atualiza o estado já (a tela passa a avisar)
    if resposta.status_code >= 500 or (not erro_json and resposta.status_code in (401, 403, 429)):
        # 5xx ou bloqueio na borda (403/429 sem JSON da API): o código não saiu, e a pessoa precisa saber.
        raise HTTPException(503, FORA_DO_AR)
    # Acesso que a plataforma não conhece: mesma resposta (não revela quem tem conta).
    return {"ok": True, "mensagem": GENERICO}


@api.post("/entrar/codigo/confirmar")
async def confirmar_codigo(dados: Confirmar, pedido: Request, resposta: Response) -> dict[str, Any]:
    cfg = _cfg()
    tipo, valor = _identificador(dados)
    chaves = _chaves(pedido, tipo, valor)
    if _login_bloqueado(chaves):
        raise HTTPException(429, "Muitas tentativas erradas. Espere 15 minutos e tente de novo.")
    codigo = re.sub(r"\s", "", dados.codigo or "")
    if not re.fullmatch(r"\d{4,8}", codigo):
        _anotar_falha_login(chaves)
        raise HTTPException(401, CODIGO_ERRADO)
    repo = _repo(pedido)

    corpo = {"grantType": "OTP", "partnerId": cfg["parceiro"],
             "internalDeviceId": _dispositivo(dados.dispositivo, pedido, valor), **_campo(tipo, valor),
             "password": codigo}
    async with _cliente() as http:
        try:
            r = await _post(http, cfg, "/auth/v2/login/authenticate", corpo)
        except httpx.HTTPError as erro:
            log.warning("login por código: authenticate sem resposta (%s)", type(erro).__name__)
            raise HTTPException(503, FORA_DO_AR) from None
        del corpo, codigo
        if _barrado(r):
            raise HTTPException(503, FORA_DO_AR)
        if r.status_code in (400, 401, 403, 404, 422):
            _anotar_falha_login(chaves)
            raise HTTPException(401, CODIGO_ERRADO)
        if r.status_code >= 400:
            log.warning("login por código: authenticate HTTP %s", r.status_code)
            raise HTTPException(503, FORA_DO_AR)
        try:
            dados_login = r.json()
        except ValueError:
            dados_login = None
        token = _token(dados_login)
        log.info("login por código: authenticate devolveu as chaves %s", _chaves_de(dados_login))
        del dados_login, r
        if not token:
            raise HTTPException(503, "A plataforma não confirmou o acesso. Peça um novo código.")

        quem = identidade(claims_do_token(token))
        # O que a plataforma diz que é a pessoa precisa bater com o que ela digitou.
        if (tipo == "email" and quem["email"] and quem["email"] != valor) or \
                (tipo == "telefone" and quem["telefone"] and quem["telefone"] != valor):
            token = None
            _anotar_falha_login(chaves)
            raise HTTPException(401, "A plataforma confirmou outro acesso. Peça um novo código.")
        if tipo == "email":
            quem["email"] = valor
        contas = await _empresas_da_pessoa(http, cfg, token, quem["id"])
        token = None                                  # descartado: não sai desta requisição
    del token

    usuario = await _achar_ou_criar(pedido, repo, quem, contas)
    for chave in chaves:
        _FALHAS_LOGIN.pop(chave, None)
    _gravar_sessao(pedido, resposta, usuario["id"])
    await repo.registrar_acesso(usuario["id"])
    lawchat = usuario["papel"] in PAPEIS_LAWCHAT
    return {"ok": True, "trocar_senha": False, "destino": "/admin/escritorios" if lawchat else "/"}


# ============================================================================ quem é a pessoa
_PERFIS_GESTOR = {"ADMIN", "ADMINISTRATOR", "ADMINISTRADOR", "OWNER", "DONO", "MANAGER", "GESTOR"}


def _papel_na_empresa(empresa: dict[str, Any]) -> str:
    """gestor se algum campo de perfil da pessoa na empresa disser admin/dono/gestor; senão atendente."""
    candidatos: list[Any] = [empresa]
    for chave in ("user", "currentUser", "agent", "me", "member", "details", "userDetails"):
        if isinstance(empresa.get(chave), dict):
            candidatos.append(empresa[chave])
    for c in candidatos:
        if c.get("isOwner") is True or c.get("isAdmin") is True:
            return "gestor"
        for chave in ("profile", "role", "userProfile", "userRole", "profileName"):
            if str(c.get(chave) or "").strip().upper() in _PERFIS_GESTOR:
                return "gestor"
    return "atendente"


async def _empresas_da_pessoa(http: httpx.AsyncClient, cfg: dict[str, str], token: str,
                              id_pessoa: str | None) -> dict[str, str] | None:
    """{id da conta (minúsculo): papel}. None se a consulta falhou (aí vale a reserva pelos usuários das contas)."""
    params = {"pageSize": 50, "page": 1, "orderBy": "name", "searchableText": "", "includeDetails": "ALL"}
    if id_pessoa:
        params["userId"] = id_pessoa
    try:
        r = await http.get(f"{cfg['url']}/core/v4/company/filter/me", headers=_cabecalhos(cfg, token), params=params)
    except httpx.HTTPError as erro:
        log.warning("login por código: empresas sem resposta (%s)", type(erro).__name__)
        return None
    if r.status_code >= 400:
        log.warning("login por código: empresas HTTP %s", r.status_code)
        return None
    try:
        dados = r.json()
    except ValueError:
        return None
    itens = dados.get("items") or dados.get("data") or [] if isinstance(dados, dict) else dados or []
    if isinstance(itens, list) and itens and isinstance(itens[0], dict):
        log.info("login por código: empresas devolveu %s item(ns) com as chaves %s", len(itens), _chaves_de(itens[0]))
    contas: dict[str, str] = {}
    for item in itens if isinstance(itens, list) else []:
        if isinstance(item, dict) and item.get("id"):
            contas.setdefault(str(item["id"]).lower(), _papel_na_empresa(item))
    return contas


async def _escritorios_ativos(repo: Any) -> list[dict[str, Any]]:
    """Escritórios ativos com conta da plataforma, menos a conta da própria LawChat (lá ninguém vira cliente)."""
    linhas = await repo.pool.fetch(
        """select e.id::text as id, e.nome, e.id_conta_helena::text as id_conta, i.id_segredo_vault::text as segredo
           from agentesia_escritorios e
           left join agentesia_integracoes i on i.id_escritorio = e.id and i.tipo = 'helena'
           where e.situacao = 'ativo' and e.id_conta_helena is not null order by e.criado_em""")
    conta_lawchat = os.environ.get("AGENTESIA_HELENA_CONTA_LAWCHAT", "").strip().lower()
    return [dict(l) for l in linhas if l["id_conta"].lower() != conta_lawchat]


async def _procurar_nas_contas(pedido: Request, repo: Any, ativos: list[dict[str, Any]],
                               quem: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Reserva: a pessoa (pelo id ou e-mail) nos usuários de cada conta ativa, com o token permanente do escritório."""
    limite = asyncio.Semaphore(5)

    async def uma(esc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
        async with limite:
            token = await repo.ler_segredo(esc.get("segredo"))
            if not token:
                return None
            try:
                async with httpx.AsyncClient(timeout=TIMEOUT_LISTA_S) as http:
                    lista = await usuarios_helena.listar(HelenaConta(token, pedido.app.state.cfg.helena_url, http=http),
                                                         timeout=TIMEOUT_LISTA_S, limite_paginas=5)
            except (ErroHelenaApi, httpx.HTTPError):
                return None
            for a in lista:
                if a["ativo"] and ((quem["id"] and a["id_usuario"] == quem["id"]) or
                                   (quem["email"] and a["email"] == quem["email"])):
                    return esc, a
            return None

    return [r for r in await asyncio.gather(*(uma(e) for e in ativos)) if r]


async def _achar_ou_criar(pedido: Request, repo: Any, quem: dict[str, Any],
                          contas: dict[str, str] | None) -> dict[str, Any]:
    usuario = None
    if quem["id"]:
        linhas = await repo.pool.fetch("select id::text as id from agentesia_usuarios where id_usuario_helena = $1 "
                                       "order by ativo desc, criado_em", quem["id"])
        if linhas:
            usuario = await repo.usuario(linhas[0]["id"])
    if not usuario and quem["email"]:
        achado = await repo.usuario_por_email(quem["email"])
        usuario = await repo.usuario(achado["id"]) if achado else None
    if usuario:
        if not usuario["ativo"]:
            raise HTTPException(403, "Seu acesso está desativado. Fale com o responsável do escritório.")
        if quem["id"] and not usuario.get("id_usuario_helena"):
            # Liga ao usuário da plataforma (abas embutidas abrem logadas como a pessoa); o e-mail não muda.
            await repo.vincular_usuario_helena(usuario["id"], quem["id"], usuario["nome"])
            usuario = await repo.usuario(usuario["id"]) or usuario
        if usuario["papel"] in PAPEIS_LAWCHAT:
            return usuario
        situacao = await repo.pool.fetchval("select situacao from agentesia_escritorios where id = $1::uuid",
                                            usuario["id_escritorio"])
        if situacao == "ativo":
            return usuario
        if situacao == "encerrado":
            raise HTTPException(403, CONTA_CANCELADA)
        raise HTTPException(403, SEM_ESCRITORIO)

    ativos = await _escritorios_ativos(repo)
    if contas is not None:
        achados = [(e, {"id_usuario": quem["id"], "nome": quem["nome"], "email": quem["email"],
                        "papel": contas[e["id_conta"].lower()]}) for e in ativos if e["id_conta"].lower() in contas]
    else:
        achados = await _procurar_nas_contas(pedido, repo, ativos, quem)
        achados = [(e, {**a, "papel": a["papel"] or "atendente"}) for e, a in achados]
    if not achados or not (quem["id"] or achados[0][1].get("id_usuario")):
        log.info("login por código: %s sem escritório ativo", _mascarar("email", quem["email"]) if quem["email"] else "telefone")
        raise HTTPException(403, SEM_ESCRITORIO)

    escritorio, pessoa = achados[0]
    id_plataforma = pessoa.get("id_usuario") or quem["id"]
    email = pessoa.get("email") or quem["email"]
    if not email or await repo.usuario_por_email(email):
        email = f"helena-{id_plataforma}@{escritorio['id'][:8]}.helena.local"
    nome = pessoa.get("nome") or quem["nome"] or (email.split("@")[0])
    criado = await repo.criar_usuario_da_helena(
        id_escritorio=escritorio["id"], id_usuario_helena=str(id_plataforma), email=email, nome=nome[:200],
        papel=pessoa["papel"] if pessoa["papel"] in ("gestor", "atendente") else "atendente",
        senha_hash=usuarios_helena.SEM_SENHA)
    resumo = f"{nome} entrou pela primeira vez com o código da plataforma, como {criado['papel']}"
    if len(achados) > 1:
        outros = ", ".join(e["nome"] for e, _ in achados[1:])
        resumo += f"; também está em outro(s) escritório(s): {outros} (ligado só a este)"
    await repo.registrar_alteracao(id_usuario=criado["id"], id_escritorio=escritorio["id"], tabela="agentesia_usuarios",
                                   id_registro=criado["id"], acao="criou", resumo=resumo)
    return await repo.usuario(criado["id"]) or criado
