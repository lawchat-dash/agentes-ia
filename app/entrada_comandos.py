"""App "comandos" do Easypanel: o painel de comandos da equipe LawChat, aberto pelo botão da conversa na Helena (dono, 27/12).

Rodar:  uvicorn app.entrada_comandos:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*

GET  /             a tela (app/comandos/tela.html). O botão manda a conversa no endereço:
                   /?id_da_conta={{companyId}}&id_da_sessao={{sessionId}}
POST /api/{rota}   entrar, abrir, previa, executar e andamento: repassa ao sistema (app "painel", app/gestao/rotas_comandos),
                   que confere quem é e executa. Nada é decidido aqui.
GET  /saude        este app está no ar, e se o sistema responde já com os comandos

Este app não tem banco, chave nem segredo: quem abrir o endereço dele sem ser da equipe só vê a tela de entrada.
Ambiente: AGENTESIA_URL_PAINEL (endereço do app "painel"; padrão https://painel.lawchat.com.br).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

log = logging.getLogger("agentesia.comandos")
TELA = Path(__file__).parent / "comandos" / "tela.html"
FONTES = Path(__file__).parent / "recursos" / "fontes"
LETRAS = frozenset({"inter-400.woff2", "inter-600.woff2", "inter-700.woff2"})
ROTAS = frozenset({"entrar", "abrir", "previa", "executar", "andamento"})
MAX_CORPO = 64 * 1024
ESPERA_S = 45.0
SAUDE_CACHE_S = 30.0

FORA_DO_AR = "O sistema da LawChat não está respondendo. Tente de novo em um minuto."
SEM_CERTEZA = ("O sistema demorou para responder e o comando pode ter sido feito. Pode tentar de novo por aqui: o que já foi "
               "feito não se repete.")
VERSAO_ANTIGA = "O app painel ainda está na versão sem os comandos. Faça o deploy dele no Easypanel."


def endereco() -> str:
    return (os.environ.get("AGENTESIA_URL_PAINEL") or "https://painel.lawchat.com.br").strip().rstrip("/")


def _protecoes(html: str) -> dict[str, str]:
    """Só o script e o estilo desta tela rodam, e ela só fala com este app: um texto do lead nunca vira código."""
    def resumos(marca: str) -> str:
        blocos = re.findall(rf"<{marca}>(.*?)</{marca}>", html, re.S)
        return " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(b.encode()).digest()).decode()}'" for b in blocos)
    return {
        "content-security-policy": f"default-src 'none'; script-src {resumos('script')}; style-src {resumos('style')}; "
                                   "connect-src 'self'; font-src 'self'; img-src data:; base-uri 'none'; form-action 'none'",
        "referrer-policy": "no-referrer", "x-content-type-options": "nosniff", "x-robots-tag": "noindex",
        "cache-control": "no-cache"}


def _json(dados: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dados, status_code=status, headers={"cache-control": "no-store"})


async def _corpo(pedido: Request) -> bytes | None:
    """O corpo do pedido, ou None se passar do limite (para de ler ali)."""
    lido = bytearray()
    async for parte in pedido.stream():
        lido += parte
        if len(lido) > MAX_CORPO:
            return None
    return bytes(lido)


def criar_app(http: httpx.AsyncClient | None = None) -> FastAPI:
    """http: cliente de teste. Sem ele, o app abre o próprio."""

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        if http is None:
            app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(ESPERA_S, connect=8.0))
        try:
            yield
        finally:
            if http is None:
                await app.state.http.aclose()

    app = FastAPI(title="LawChat · Painel de comandos", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.http = http
    app.state.sistema = (0.0, "")                       # (até quando vale, situação)
    html = TELA.read_text(encoding="utf-8")
    protecoes = _protecoes(html)

    @app.get("/")
    async def tela() -> HTMLResponse:
        return HTMLResponse(html, headers=protecoes)

    @app.get("/fonte/{nome}")
    async def fonte(nome: str) -> Response:
        if nome not in LETRAS:
            return _json({"erro": "Não existe."}, 404)
        return FileResponse(FONTES / nome, media_type="font/woff2", headers={"cache-control": "public, max-age=604800"})

    @app.post("/api/{rota}")
    async def repassar(rota: str, pedido: Request) -> Response:
        if rota not in ROTAS:
            return _json({"erro": "Não existe."}, 404)
        corpo = await _corpo(pedido)
        if corpo is None:
            return _json({"erro": "Texto grande demais."}, 413)
        cabecalhos = {"content-type": "application/json", "x-comandos-ip": pedido.client.host if pedido.client else "?"}
        if autorizacao := pedido.headers.get("authorization"):
            cabecalhos["authorization"] = autorizacao
        try:
            r = await app.state.http.post(f"{endereco()}/api/comandos/{rota}", content=corpo, headers=cabecalhos)
            dados = r.json()
        except (httpx.HTTPError, json.JSONDecodeError, UnicodeDecodeError) as erro:
            log.warning("comandos: %s sem resposta do sistema (%s)", rota, type(erro).__name__)
            nem_saiu = isinstance(erro, (httpx.ConnectError, httpx.ConnectTimeout))
            return _json({"erro": SEM_CERTEZA if rota == "executar" and not nem_saiu else FORA_DO_AR}, 502)
        if r.status_code in (404, 405) and dados == {"detail": "Not Found" if r.status_code == 404 else "Method Not Allowed"}:
            return _json({"erro": VERSAO_ANTIGA}, 502)  # a rota não existe lá: resposta padrão, não a de um lead não achado
        return _json(dados, r.status_code)

    async def situacao_do_sistema() -> str:
        vale_ate, situacao = app.state.sistema
        if time.monotonic() < vale_ate:
            return situacao
        try:
            r = await app.state.http.get(f"{endereco()}/api/comandos/situacao", timeout=3.0)
            situacao = "ok" if r.status_code == 200 else VERSAO_ANTIGA if r.status_code == 404 else f"respondeu {r.status_code}"
        except httpx.HTTPError as erro:
            situacao = f"não respondeu ({type(erro).__name__})"
        app.state.sistema = (time.monotonic() + SAUDE_CACHE_S, situacao)
        return situacao

    @app.get("/saude")
    async def saude() -> JSONResponse:
        """Sempre 200: com o sistema fora do ar, reiniciar este app não adianta."""
        return _json({"ok": True, "app": "comandos", "sistema": await situacao_do_sistema()})

    return app


app = criar_app()
