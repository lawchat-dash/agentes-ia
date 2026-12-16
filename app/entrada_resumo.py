"""App "resumo" do Easypanel: o pop-up de resumo de conversas e anotações que o botão do CRM da Helena abre.

Rodar:  uvicorn app.entrada_resumo:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*

GET / (ou /resumos-panel, /anotacao-panel): a tela, com os ids no endereço
  ?id_da_conta=<companyId>&id_do_contato=<contactId>&id_do_atendimento=<sessionId>&nome_usuario=<atendente>
GET  /estado     situação (plano, lead com IA), modelos prontos, pedidos salvos, histórico e saldo
POST /gerar      {tipo: 1h|24h|7d|total|modelo|personalizado, modelo?, pedido?, titulo?, + os ids}
POST /anotar     {texto, + os ids}: nota no atendimento, sem IA e sem custo
POST /pedidos    salva um pedido próprio {titulo, pedido, id?}; POST /pedidos/apagar {id}
Só atende conta de um escritório nosso com o contato desse escritório, no plano Ouro em diante. Com
AGENTESIA_RESUMO_CHAVE, exige também a chave (cabeçalho x-chave ou ?chave=).

Ambiente: AGENTESIA_BANCO_URL, OPENAI_API_KEY, AGENTESIA_HELENA_URL (padrão https://api.helena.run),
AGENTESIA_RESUMO_MODELO (padrão gpt-6-luna), AGENTESIA_RESUMO_CONEXOES (padrão 2), AGENTESIA_RESUMO_CHAVE (opcional).
"""

from __future__ import annotations

import hmac
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from app.resumo_conversa import servico

log = logging.getLogger("agentesia.resumo")
TELA = Path(__file__).parent / "resumo_conversa" / "tela.html"


def _json(valor: Any) -> Any:
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return float(valor)
    raise TypeError(type(valor).__name__)


def _resposta(dados: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(json.loads(json.dumps(dados, default=_json)), status_code=status,
                        headers={"cache-control": "no-store"})


def criar_app(leitor: Any = None, modelo: Any = None, helena: Any = None) -> FastAPI:
    """leitor/modelo/helena prontos: testes. Sem eles, abre o pool do banco, o modelo real e o cliente da Helena."""

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        pool = None
        cliente = None
        if app.state.leitor is None:
            from app import config
            from app.resumo_conversa.banco import LeitorResumo, abrir_pool

            cfg = config.carregar()
            if not cfg.banco_url:
                raise RuntimeError("AGENTESIA_BANCO_URL não configurada")
            pool = await abrir_pool(cfg.banco_url)
            app.state.leitor = LeitorResumo(pool)
            if app.state.helena is None:
                from app.canal.helena import ClienteHelena
                cliente = app.state.helena = ClienteHelena(cfg.helena_url)
        if app.state.modelo is None:
            from app.modelo import ModeloPorNome
            app.state.modelo = ModeloPorNome()
        try:
            yield
        finally:
            if cliente is not None:
                await cliente.fechar()
            if pool is not None:
                from app.resumo_conversa.banco import fechar_pool
                await fechar_pool(pool)

    app = FastAPI(title="LawChat · Resumo de conversas", lifespan=ciclo, docs_url=None, redoc_url=None)
    app.state.leitor = leitor
    app.state.modelo = modelo
    app.state.helena = helena
    # O CRM da Helena abre a tela num iframe: CORS aberto. Quem protege é a conta + o contato (e a chave, se houver).
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"])

    @app.get("/saude")
    async def saude() -> JSONResponse:
        return JSONResponse({"ok": True, "app": "resumo", "modelo": servico.modelo_do_resumo()})

    async def tela() -> HTMLResponse:
        return HTMLResponse(TELA.read_text(encoding="utf-8"), headers={"cache-control": "no-cache"})

    for caminho in ("/", "/resumos-panel", "/anotacao-panel"):
        app.add_api_route(caminho, tela, methods=["GET"])

    def chave_ok(pedido: Request) -> bool:
        chave = os.environ.get("AGENTESIA_RESUMO_CHAVE", "").strip()
        if not chave:
            return True
        dada = pedido.headers.get("x-chave") or pedido.query_params.get("chave") or ""
        return hmac.compare_digest(dada.encode(), chave.encode())

    async def corpo_de(pedido: Request) -> dict[str, Any]:
        try:
            corpo = await pedido.json()
        except ValueError:
            corpo = {}
        return corpo if isinstance(corpo, dict) else {}

    sem_chave = {"ok": False, "situacao": 401, "texto": "Chave inválida.", "erro": "Chave inválida."}

    @app.get("/estado")
    async def estado(pedido: Request) -> JSONResponse:
        if not chave_ok(pedido):
            return _resposta(sem_chave, 401)
        return _resposta(await servico.estado(app.state.leitor, dict(pedido.query_params)))

    @app.post("/gerar")
    async def gerar(pedido: Request) -> JSONResponse:
        if not chave_ok(pedido):
            return _resposta(sem_chave, 401)
        try:
            resposta = await servico.gerar(app.state.leitor, app.state.modelo, app.state.helena, await corpo_de(pedido))
        except Exception:  # noqa: BLE001
            log.exception("resumo: falhou ao gerar")
            resposta = servico.Resposta(servico.FALHOU, 500)
        if resposta.status != 200:
            log.info("resumo: resposta %s (%s)", resposta.status, resposta.texto)
        return _resposta(resposta.json())          # sempre 200: a tela mostra o aviso; a situação vai no corpo

    @app.post("/anotar")
    async def anotar(pedido: Request) -> JSONResponse:
        if not chave_ok(pedido):
            return _resposta(sem_chave, 401)
        try:
            resposta = await servico.anotar(app.state.leitor, app.state.helena, await corpo_de(pedido))
        except Exception:  # noqa: BLE001
            log.exception("resumo: falhou ao anotar")
            resposta = servico.Resposta(servico.ANOTACAO_FALHOU, 500)
        return _resposta(resposta.json())

    @app.post("/pedidos")
    async def salvar_pedido(pedido: Request) -> JSONResponse:
        if not chave_ok(pedido):
            return _resposta(sem_chave, 401)
        try:
            return _resposta(await servico.salvar_pedido(app.state.leitor, await corpo_de(pedido)))
        except Exception:  # noqa: BLE001
            log.exception("resumo: falhou ao salvar o pedido")
            return _resposta({"ok": False, "erro": "Não consegui salvar agora. Tente de novo."})

    @app.post("/pedidos/apagar")
    async def apagar_pedido(pedido: Request) -> JSONResponse:
        if not chave_ok(pedido):
            return _resposta(sem_chave, 401)
        try:
            return _resposta(await servico.apagar_pedido(app.state.leitor, await corpo_de(pedido)))
        except Exception:  # noqa: BLE001
            log.exception("resumo: falhou ao apagar o pedido")
            return _resposta({"ok": False})

    return app


app = criar_app()
