"""App "analista" do Easypanel: a equipe pergunta sobre a conversa de um lead pelo botão do CRM da Helena.

Rodar:  uvicorn app.entrada_analista:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*

GET / (ou /resumos-panel): a tela de chat, com os ids no endereço.
GET /historico?id_da_conta=...&id_do_contato=...: as perguntas já feitas sobre o contato (migração 025).
POST /perguntar (e o caminho antigo do n8n, /webhook/sqlchatmemorianovo) com o mesmo corpo que o botão já manda:
  {"pergunta": "...", "id_da_conta": "<companyId>", "id_do_contato": "<contactId>", "id_do_atendimento": "<sessionId>"}
Responde em texto puro (igual ao n8n), sempre com 200; a situação vai no
cabeçalho x-analista-situacao. Só responde se a conta for de um escritório nosso e o contato for desse escritório. Com AGENTESIA_ANALISTA_CHAVE, exige também a chave (cabeçalho x-chave ou ?chave=).

Ambiente: AGENTESIA_BANCO_URL, OPENAI_API_KEY, AGENTESIA_ANALISTA_MODELO (padrão gpt-6-luna),
AGENTESIA_ANALISTA_CONEXOES (padrão 2), AGENTESIA_ANALISTA_CHAVE (opcional).
"""

from __future__ import annotations

import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from app.analista import servico

log = logging.getLogger("agentesia.analista")
TELA = Path(__file__).parent / "analista" / "tela.html"   # o chat que o botão do CRM abre


def criar_app(leitor: Any = None, modelo: Any = None) -> FastAPI:
    """leitor/modelo prontos: testes. Sem eles, abre o pool do banco e usa o modelo real na subida."""

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        pool = None
        if app.state.leitor is None:
            from app import config
            from app.analista.banco import LeitorPostgres, abrir_pool, fechar_pool

            url = config.carregar().banco_url
            if not url:
                raise RuntimeError("AGENTESIA_BANCO_URL não configurada")
            pool = await abrir_pool(url)
            app.state.leitor = LeitorPostgres(pool)
        if app.state.modelo is None:
            from app.modelo import ModeloPorNome
            app.state.modelo = ModeloPorNome()
        try:
            yield
        finally:
            if pool is not None:
                await fechar_pool(pool)

    app = FastAPI(title="LawChat analista da conversa", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.leitor = leitor
    app.state.modelo = modelo
    # O painel do CRM da Helena chama de um iframe (origin "null"): CORS aberto. Quem protege é a conta + o contato
    # (e a chave, se configurada); a resposta nunca sai para um contato de outro escritório.
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "OPTIONS"],
                       allow_headers=["*"], expose_headers=["x-analista-situacao", "x-analista-id"])

    @app.get("/saude")
    async def saude() -> JSONResponse:
        return JSONResponse({"ok": True, "app": "analista", "modelo": servico.modelo_do_analista()})

    async def tela() -> HTMLResponse:
        return HTMLResponse(TELA.read_text(encoding="utf-8"), headers={"cache-control": "no-cache"})

    # A tela: o botão do CRM abre /?id_da_conta=...&id_do_atendimento=...&id_do_contato=... (/resumos-panel é o
    # caminho do painel antigo do n8n).
    app.add_api_route("/", tela, methods=["GET"])
    app.add_api_route("/resumos-panel", tela, methods=["GET"])

    def chave_ok(pedido: Request) -> bool:
        chave = os.environ.get("AGENTESIA_ANALISTA_CHAVE", "").strip()
        if not chave:
            return True
        dada = pedido.headers.get("x-chave") or pedido.query_params.get("chave") or ""
        return hmac.compare_digest(dada.encode(), chave.encode())

    async def historico(pedido: Request) -> JSONResponse:
        """Perguntas já feitas sobre este contato (a tela mostra ao abrir). Mesmos ids do endereço da tela."""
        if not chave_ok(pedido):
            return JSONResponse({"itens": [], "situacao": "chave", "erro": "Chave inválida."}, status_code=401)
        corpo = dict(pedido.query_params)
        situacao = await servico.situacao_do_lead(app.state.leitor, corpo)
        itens = await servico.historico(app.state.leitor, corpo) if situacao == "ok" else []
        resposta: dict[str, Any] = {"itens": itens, "situacao": situacao}
        if situacao == "sem_plano":
            resposta["planos"] = await servico.planos_do_cartao(app.state.leitor, corpo)
        return JSONResponse(resposta, headers={"cache-control": "no-store"})

    app.add_api_route("/historico", historico, methods=["GET"])

    async def responder(pedido: Request) -> PlainTextResponse:
        if not chave_ok(pedido):
            return PlainTextResponse("Chave inválida.", status_code=401)
        try:
            corpo = await pedido.json()
        except ValueError:
            corpo = dict(await pedido.form())
        if not isinstance(corpo, dict):
            corpo = {}
        if isinstance(corpo.get("body"), dict):        # chamada copiada do n8n com o corpo dentro de "body"
            corpo = corpo["body"]
        try:
            resposta = await servico.perguntar(app.state.leitor, app.state.modelo, corpo)
        except Exception:  # noqa: BLE001
            log.exception("analista: falhou ao responder")
            return PlainTextResponse(servico.FALHOU)
        if resposta.status != 200:
            log.info("analista: resposta %s (%s)", resposta.status, resposta.texto)
        # Sempre 200: o painel do CRM mostra o texto da resposta, e um aviso ("sem saldo", "não achei") precisa aparecer.
        cabecalhos = {"x-analista-situacao": str(resposta.status)}
        if resposta.id_pergunta:
            cabecalhos["x-analista-id"] = resposta.id_pergunta
        return PlainTextResponse(resposta.texto, headers=cabecalhos)

    async def avaliar(pedido: Request) -> JSONResponse:
        """A nota da equipe numa resposta: {id_pergunta, nota: 1 | -1 | 0, id_da_conta, id_do_contato}."""
        if not chave_ok(pedido):
            return JSONResponse({"ok": False, "erro": "Chave inválida."}, status_code=401)
        try:
            corpo = await pedido.json()
        except ValueError:
            corpo = {}
        return JSONResponse({"ok": await servico.avaliar(app.state.leitor, corpo if isinstance(corpo, dict) else {})})

    app.add_api_route("/avaliar", avaliar, methods=["POST"])

    app.add_api_route("/perguntar", responder, methods=["POST"])
    app.add_api_route("/webhook/sqlchatmemorianovo", responder, methods=["POST"])
    return app


app = criar_app()
