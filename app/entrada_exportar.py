"""App "exportar" do Easypanel: o botão do atendimento na Helena abre a tela e a conversa sai em PDF.

Rodar:  uvicorn app.entrada_exportar:app --host 0.0.0.0 --port 8000 --no-access-log --proxy-headers --forwarded-allow-ips=*
        (sem registro de acesso: o endereço traz a assinatura da conta)

GET  /                     a tela, com os ids no endereço:
                           ?id_da_conta=<companyId>&id_do_atendimento=<sessionId>&id_do_usuario=<userId>&assinatura=<da conta>
POST /estado               a situação: contato, quantas mensagens, ou por que não abre (plano, permissão, conta)
POST /gerar                {escopo: completa|atendimento|periodo, de?, ate?, fotos?, marcar_ia?, nome?, + os ids} -> código
GET  /andamento/{codigo}   em que pé está
GET  /baixar/{codigo}      o PDF (?ver=1 abre na aba em vez de baixar)
GET  /fonte/{nome}         as letras da tela (nada vem de fora)
GET  /saude

Vale para toda conta do plano Ouro em diante, em qualquer atendimento, com ou sem IA. Quem protege: a assinatura da conta
no link, o plano, e o atendimento lido com o token daquela conta (app/exportar_conversa/acesso.py).

Ambiente: AGENTESIA_BANCO_URL, AGENTESIA_EXPORTAR_SEGREDO (assina o link de cada conta) ou AGENTESIA_EXPORTAR_CHAVE (uma
chave para todas, mais fraca), AGENTESIA_HELENA_URL (padrão https://api.helena.run), AGENTESIA_HELENA_TOKEN_PARCEIRO
(opcional), AGENTESIA_EXPORTAR_CONEXOES (padrão 2), AGENTESIA_EXPORTAR_JUNTOS (PDFs ao mesmo tempo, padrão 2).
UMA réplica só: o PDF pronto fica na memória até ser baixado.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import unicodedata
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from app.exportar_conversa import acesso
from app.exportar_conversa.servico import ErroPedido, Exportador

log = logging.getLogger("agentesia.exportar")
TELA = Path(__file__).parent / "exportar_conversa" / "tela.html"
FONTES = Path(__file__).parent / "recursos" / "fontes"
LETRAS = ("inter-400.woff2", "inter-600.woff2", "inter-700.woff2")
CORPO_MAXIMO = 20_000


def _politica(html: str) -> str:
    """Só o script que está na própria tela roda, e nada sai para outro endereço."""
    scripts = [base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()
               for s in re.findall(r"<script>(.*?)</script>", html, re.S)]
    return ("default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; "
            "base-uri 'none'; form-action 'none'; script-src " + " ".join(f"'sha256-{s}'" for s in scripts))


def _json(dados: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dados, status_code=status)


def _recusa(erro: acesso.ErroAcesso) -> JSONResponse:
    return _json({"situacao": erro.situacao, "erro": erro.texto, **erro.extra}, erro.status)


def criar_app(exportador: Exportador | None = None) -> FastAPI:
    """`exportador` pronto: testes e demonstração. Sem ele, abre o banco e a Helena de verdade."""

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        pool = http = None
        if app.state.exportador is None:
            from app import config
            from app.exportar_conversa.banco import LeitorExportar, abrir_pool

            cfg = config.carregar()
            if not cfg.banco_url:
                raise RuntimeError("AGENTESIA_BANCO_URL não configurada")
            pool = await abrir_pool(cfg.banco_url)
            http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=20, max_keepalive_connections=5))
            app.state.exportador = Exportador(
                acesso.Porteiro(LeitorExportar(pool), helena_url=cfg.helena_url, http=http), http=http)
        if not acesso.configurado():
            log.error("exportar: falta AGENTESIA_EXPORTAR_SEGREDO (ou AGENTESIA_EXPORTAR_CHAVE): ninguém consegue abrir")
        try:
            yield
        finally:
            await app.state.exportador.fechar()
            if http is not None:
                await http.aclose()
            if pool is not None:
                from app.exportar_conversa.banco import fechar_pool
                await fechar_pool(pool)

    app = FastAPI(title="LawChat · Exportar conversa", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.exportador = exportador
    html = TELA.read_text(encoding="utf-8")
    politica = _politica(html)

    @app.middleware("http")
    async def cabecalhos(pedido: Request, seguir: Any) -> Response:
        resposta = await seguir(pedido)
        resposta.headers.setdefault("cache-control", "no-store")
        resposta.headers["referrer-policy"] = "no-referrer"          # o endereço da tela traz a assinatura
        resposta.headers["x-content-type-options"] = "nosniff"
        resposta.headers["x-robots-tag"] = "noindex, nofollow"
        return resposta

    async def corpo_de(pedido: Request) -> dict[str, Any]:
        bruto = b""
        async for parte in pedido.stream():
            bruto += parte
            if len(bruto) > CORPO_MAXIMO:                             # nem termina de ler: ninguém manda tanto pela tela
                return {}
        try:
            corpo = json.loads(bruto or b"{}")
        except ValueError:
            return {}
        return corpo if isinstance(corpo, dict) else {}

    @app.get("/")
    async def tela() -> HTMLResponse:
        return HTMLResponse(html, headers={"content-security-policy": politica})

    @app.get("/fonte/{nome}")
    async def fonte(nome: str) -> Response:
        if nome not in LETRAS:
            return Response(status_code=404)
        return FileResponse(FONTES / nome, media_type="font/woff2", headers={"cache-control": "public, max-age=604800"})

    @app.get("/saude")
    async def saude() -> JSONResponse:
        return _json({"ok": True, "app": "exportar", "acesso": "assinatura por conta" if acesso.segredo() else
                      "chave única" if acesso.chave_unica() else "FECHADO: falta AGENTESIA_EXPORTAR_SEGREDO"})

    @app.post("/estado")
    async def estado(pedido: Request) -> JSONResponse:
        try:
            return _json(await app.state.exportador.estado(acesso.ler_ids(await corpo_de(pedido))))
        except acesso.ErroAcesso as erro:
            return _recusa(erro)
        except Exception as erro:  # noqa: BLE001
            log.error("exportar: a tela não abriu (%s)", type(erro).__name__)
            return _json({"situacao": "erro", "erro": "Não consegui abrir agora. Tente de novo."}, 500)

    @app.post("/gerar")
    async def gerar(pedido: Request) -> JSONResponse:
        corpo = await corpo_de(pedido)
        try:
            return _json((await app.state.exportador.iniciar(acesso.ler_ids(corpo), corpo)).publico(), 202)
        except acesso.ErroAcesso as erro:
            return _recusa(erro)
        except ErroPedido as erro:
            return _json({"situacao": "pedido", "erro": str(erro)}, 400)
        except Exception as erro:  # noqa: BLE001
            log.error("exportar: não começou (%s)", type(erro).__name__)
            return _json({"situacao": "erro", "erro": "Não consegui começar agora. Tente de novo."}, 500)

    @app.get("/andamento/{codigo}")
    async def andamento(codigo: str) -> JSONResponse:
        trabalho = app.state.exportador.andamento(codigo)
        if trabalho is None:
            return _json({"fase": "erro", "erro": "Este PDF não está mais guardado. Gere de novo."}, 404)
        return _json(trabalho.publico())

    @app.get("/baixar/{codigo}")
    async def baixar(codigo: str, ver: int = 0) -> Response:
        trabalho = app.state.exportador.andamento(codigo)
        if trabalho is None or not trabalho.pdf:
            return HTMLResponse("<!doctype html><meta charset=utf-8><title>PDF vencido</title><p style='font:16px sans-serif;"
                                "margin:40px'>Este PDF não está mais guardado. Volte ao atendimento e gere de novo.", 404)
        sem_acento = unicodedata.normalize("NFKD", trabalho.nome).encode("ascii", "ignore").decode().replace('"', "")
        return Response(trabalho.pdf, media_type="application/pdf", headers={
            "content-disposition": f"{'inline' if ver else 'attachment'}; filename=\"{sem_acento}\"; "
                                   f"filename*=UTF-8''{quote(trabalho.nome)}"})

    return app


app = criar_app()
