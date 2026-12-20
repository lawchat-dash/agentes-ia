"""App "agendador" do Easypanel: o Mensagem Agendada (dono, 16/12). Vale para todo escritório, com ou sem IA.

Rodar:  uvicorn app.entrada_agendador:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*

GET  /                        a tela que o botão da conversa na Helena abre:
                              /?id_da_conta={companyId}&id_da_sessao={sessionId}&id_do_usuario={userId}
                              (aceita também id_da_sessão / id_do_atendimento, como o link antigo)
GET  /api/contexto            contato, número, janela de 24 h, o que já está agendado, sequências e modelos
POST /api/agendar             {quando, conteudo}               mensagem avulsa
POST /api/agendar-sequencia   {id_sequencia, primeira?}        sequência (etiqueta + nota + parar ao responder)
POST /api/cancelar            {id_item}       POST /api/cancelar-sequencia {id_execucao}
POST /api/conferido           {id_item, saiu}                   item em "conferir": a equipe olhou a conversa
POST /api/arquivo             corpo = o arquivo; cabeçalhos content-type e x-nome
POST /webhook/{id_escritorio}?segredo=...   webhook próprio na Helena (MESSAGE_RECEIVED/UPDATED): para a sequência
                              quando o contato responde e atualiza entregue/lida
GET  /saude

Quem protege a tela: a conta precisa ser de um escritório nosso e o atendimento é lido na Helena com o token DESSE
escritório (atendimento de outra conta não abre). Com AGENTESIA_AGENDADOR_CHAVE, exige também a chave (?chave=).

Ambiente: AGENTESIA_BANCO_URL, AGENTESIA_AGENDADOR_URL_PUBLICA (endereço deste app, para o webhook),
AGENTESIA_WEBHOOK_SEGREDO, AGENTESIA_AGENDADOR_MOTOR=1 (liga o envio; UMA instância só por segurança, embora a reserva
seja atômica), AGENTESIA_AGENDADOR_CONEXOES (padrão 2), AGENTESIA_MIDIA_ARMAZENAMENTO=supabase + chaves do storage.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from app.agendador import regras
from app.agendador.banco import RepoAgendador
from app.agendador.servico import Agendador, ErroAcesso, publico

log = logging.getLogger("agentesia.agendador")
TELA = Path(__file__).parent / "agendador" / "tela.html"
CONTEXTO_CACHE_S = 120.0


def _ids(origem: dict[str, Any]) -> tuple[str, str, str]:
    conta = str(origem.get("id_da_conta") or origem.get("companyId") or "").strip()
    sessao = str(origem.get("id_da_sessao") or origem.get("id_da_sessão") or origem.get("id_do_atendimento")
                 or origem.get("sessionId") or "").strip()
    usuario = str(origem.get("id_do_usuario") or origem.get("userId") or "").strip()
    return conta, sessao, usuario


def _quando(valor: Any) -> datetime:
    try:
        momento = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except (TypeError, ValueError) as erro:
        raise regras.ErroAgenda("Data e hora inválidas.") from erro
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=regras.fuso())
    return momento.astimezone(timezone.utc)


def criar_app(repo: RepoAgendador | None = None, agendador: Agendador | None = None, *, motor: bool | None = None) -> FastAPI:

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        pool = http = tarefa = None
        if app.state.agendador is None:
            from app import config
            from app.agendador.banco import abrir_pool, fechar_pool
            url = config.carregar().banco_url
            if not url:
                raise RuntimeError("AGENTESIA_BANCO_URL não configurada")
            pool = await abrir_pool(url)
            http = httpx.AsyncClient(timeout=30)
            app.state.agendador = Agendador(RepoAgendador(pool), helena_url=config.carregar().helena_url, http=http)
        ligar = motor if motor is not None else os.environ.get("AGENTESIA_AGENDADOR_MOTOR", "").strip() in ("1", "true", "sim")
        if ligar:
            from app.agendador.envio import Motor
            app.state.motor = Motor(app.state.agendador)
            tarefa = asyncio.create_task(app.state.motor.rodar())
        try:
            yield
        finally:
            if tarefa is not None:
                app.state.motor.parar()
                try:
                    await asyncio.wait_for(tarefa, 8)          # o Easypanel mata em 10 s: a marca no banco cobre o resto
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    tarefa.cancel()
            if http is not None:
                await http.aclose()
            if pool is not None:
                await fechar_pool(pool)

    app = FastAPI(title="LawChat Mensagem Agendada", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.agendador = agendador or (Agendador(repo) if repo else None)
    app.state.motor = None
    app.state.contextos: dict[tuple[str, str], tuple[float, Any]] = {}
    app.state.nomes: dict[tuple[str, str], str] = {}
    # A Helena abre a tela num iframe/aba: CORS aberto; quem protege é conta + atendimento (+ chave).
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"])

    def ag() -> Agendador:
        return app.state.agendador

    def chave_ok(pedido: Request) -> bool:
        chave = os.environ.get("AGENTESIA_AGENDADOR_CHAVE", "").strip()
        if not chave:
            return True
        dada = pedido.headers.get("x-chave") or pedido.query_params.get("chave") or ""
        return hmac.compare_digest(dada.encode(), chave.encode())

    async def contexto(pedido: Request, corpo: dict[str, Any] | None = None, *, novo: bool = False):
        """(escritório, destino, quem) da conversa aberta. Erro vira ErroAcesso com a mensagem da tela."""
        if not chave_ok(pedido):
            raise ErroAcesso("Chave inválida.", 401)
        if not await ag().repo.liberado():
            raise ErroAcesso("O Mensagem Agendada ainda não foi liberado (falta a migração 029).", 503)
        conta, sessao, usuario = _ids({**dict(pedido.query_params), **(corpo or {})})
        chave = (conta, sessao)
        guardado = app.state.contextos.get(chave)
        if guardado and not novo and time.monotonic() - guardado[0] < CONTEXTO_CACHE_S:
            escritorio, destino = guardado[1]
        else:
            escritorio, destino = await ag().destino_da_conversa(conta, sessao)
            if len(app.state.contextos) > 2000:
                app.state.contextos.clear()
            app.state.contextos[chave] = (time.monotonic(), (escritorio, destino))
        return escritorio, destino, await nome_do_usuario(escritorio["id"], usuario)

    async def nome_do_usuario(id_escritorio: str, id_usuario: str) -> str | None:
        if not id_usuario:
            return None
        chave = (id_escritorio, id_usuario)
        if chave not in app.state.nomes:
            try:
                atendente = await (await ag().helena(id_escritorio)).atendente(id_usuario)
                app.state.nomes[chave] = (atendente or {}).get("nome") or "Equipe"
            except Exception:  # noqa: BLE001
                return "Equipe"
        return app.state.nomes[chave]

    def erro(e: Exception) -> JSONResponse:
        if isinstance(e, ErroAcesso):
            return JSONResponse({"ok": False, "erro": str(e)}, status_code=e.status)
        if isinstance(e, regras.ErroAgenda):
            return JSONResponse({"ok": False, "erro": str(e)}, status_code=400)
        log.exception("agendador: erro na tela")
        return JSONResponse({"ok": False, "erro": "Algo deu errado. Tente de novo."}, status_code=500)

    async def corpo_json(pedido: Request) -> dict[str, Any]:
        try:
            corpo = await pedido.json()
        except ValueError:
            return {}
        return corpo if isinstance(corpo, dict) else {}

    # ------------------------------------------------------------------------------------------------ tela
    @app.get("/saude")
    async def saude() -> JSONResponse:
        m = app.state.motor
        return JSONResponse({"ok": True, "app": "agendador", "motor": bool(m),
                             "ultima_rodada": m.ultima if m else None})

    async def tela() -> HTMLResponse:
        return HTMLResponse(TELA.read_text(encoding="utf-8"), headers={"cache-control": "no-cache"})

    app.add_api_route("/", tela, methods=["GET"])
    app.add_api_route("/agendar", tela, methods=["GET"])

    @app.get("/api/contexto")
    async def api_contexto(pedido: Request) -> JSONResponse:
        try:
            escritorio, destino, quem = await contexto(pedido, novo=True)
            repo = ag().repo
            itens, _ = await repo.itens(escritorio["id"], telefone=destino["telefone"], limite=60)
            # rodando e pausadas (dono, 17/12: a pausada mostra "Continuar" de onde parou)
            execucoes = (await repo.execucoes(escritorio["id"], situacao="ativa", telefone=destino["telefone"])
                         + await repo.execucoes(escritorio["id"], situacao="pausada", telefone=destino["telefone"]))
            # Só as sequências deste tipo de número e, se presas a um número, deste número (modelos são de cada número).
            sequencias = [s for s in await repo.sequencias(escritorio["id"], so_ativas=True)
                          if s["tipo_canal"] == destino["tipo_canal"]
                          and (not s.get("id_canal_helena") or s["id_canal_helena"] == destino["id_canal_helena"])]
            modelos = await repo.modelos(escritorio["id"]) if destino["tipo_canal"] == "nao_oficial" else []
            oficiais: list[dict[str, Any]] = []
            if destino["tipo_canal"] == "oficial":
                try:
                    oficiais = await ag().modelos_oficiais(escritorio["id"], destino["id_canal_helena"], so_aprovados=False)
                except Exception as e:  # noqa: BLE001
                    log.warning("agendador: modelos oficiais de %s: %s", escritorio["id"], e)
            return JSONResponse({
                "ok": True, "escritorio": {"nome": escritorio["nome"], "fuso": escritorio.get("fuso")},
                "usuario": quem, "destino": _json({k: destino.get(k) for k in (
                    "telefone", "nome_contato", "tipo_canal", "numero_canal", "nome_canal", "janela", "janela_ate")}),
                "itens": [publico(i) for i in itens], "execucoes": [_json(e) for e in execucoes],
                "sequencias": [_json(s) for s in sequencias], "modelos": [_json(m) for m in modelos],
                "modelos_oficiais": oficiais, "janela_padrao": regras.JANELA_PADRAO,
            }, headers={"cache-control": "no-store"})
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/agendar")
    async def api_agendar(pedido: Request) -> JSONResponse:
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            return JSONResponse(await ag().agendar(escritorio, destino, corpo.get("conteudo") or {}, _quando(corpo.get("quando")),
                                                   quem=quem, origem="conversa"))
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/agendar-sequencia")
    async def api_agendar_sequencia(pedido: Request) -> JSONResponse:
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            inicio = _quando(corpo["inicio"]) if corpo.get("inicio") else None
            primeira = _quando(corpo["primeira"]) if corpo.get("primeira") else None
            return JSONResponse(await ag().agendar_sequencia(escritorio, destino, str(corpo.get("id_sequencia") or ""),
                                                             inicio=inicio, primeira=primeira, quem=quem,
                                                             origem="conversa"))
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/sequencias")
    async def api_criar_sequencia(pedido: Request) -> JSONResponse:
        """Monta uma sequência pela tela do botão (no oficial, só com modelos aprovados), salva para o escritório e, com
        iniciar=true, já começa neste contato. Horário: o padrão (seg a sex, 8h–20h)."""
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            nome = str(corpo.get("nome") or "").strip()[:80]
            if not nome:
                raise regras.ErroAgenda("Dê um nome para a sequência.")
            dados = {"nome": nome, "tipo_canal": destino["tipo_canal"], "id_canal_helena": destino["id_canal_helena"],
                     "passos": regras.passos_limpos(corpo.get("passos"), destino["tipo_canal"]),
                     "janela": regras.JANELA_PADRAO, "etiqueta": str(corpo.get("etiqueta") or "").strip()[:60] or None,
                     "parar_ao_responder": bool(corpo.get("parar_ao_responder", True)), "ativa": True}
            id_sequencia = await ag().repo.salvar_sequencia(escritorio["id"], dados, quem=quem)
            if not corpo.get("iniciar"):
                return JSONResponse({"ok": True, "id": id_sequencia, "itens": []})
            try:
                feito = await ag().agendar_sequencia(escritorio, destino, id_sequencia, quem=quem, origem="conversa")
            except regras.ErroAgenda:       # não começou (nada foi agendado): a pessoa corrige e clica de novo, sem cópia
                await ag().repo.apagar_sequencia(escritorio["id"], id_sequencia)
                raise
            return JSONResponse({**feito, "id": id_sequencia})
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/cancelar")
    async def api_cancelar(pedido: Request) -> JSONResponse:
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            item = await ag().repo.item(escritorio["id"], str(corpo.get("id_item") or ""))
            if not item or item["telefone"] != destino["telefone"]:
                raise regras.ErroAgenda("Mensagem não encontrada neste contato.")
            return JSONResponse(await ag().cancelar(escritorio["id"], item["id"], quem=quem))
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/cancelar-sequencia")
    async def api_cancelar_sequencia(pedido: Request) -> JSONResponse:
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            execucao = await ag().repo.execucao(escritorio["id"], str(corpo.get("id_execucao") or ""))
            if not execucao or execucao["telefone"] != destino["telefone"]:
                raise regras.ErroAgenda("Sequência não encontrada neste contato.")
            return JSONResponse(await ag().cancelar_execucao(escritorio["id"], execucao["id"], quem=quem))
        except Exception as e:  # noqa: BLE001
            return erro(e)

    async def _sobre_execucao(pedido: Request, acao: str) -> JSONResponse:
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            execucao = await ag().repo.execucao(escritorio["id"], str(corpo.get("id_execucao") or ""))
            if not execucao or execucao["telefone"] != destino["telefone"]:
                raise regras.ErroAgenda("Sequência não encontrada neste contato.")
            feito = getattr(ag(), acao)
            return JSONResponse(_json(await feito(escritorio["id"], execucao["id"], quem=quem)))
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/pausar-sequencia")
    async def api_pausar_sequencia(pedido: Request) -> JSONResponse:
        return await _sobre_execucao(pedido, "pausar_execucao")

    @app.post("/api/continuar-sequencia")
    async def api_continuar_sequencia(pedido: Request) -> JSONResponse:
        return await _sobre_execucao(pedido, "continuar_execucao")

    @app.post("/api/conferido")
    async def api_conferido(pedido: Request) -> JSONResponse:
        corpo = await corpo_json(pedido)
        try:
            escritorio, destino, quem = await contexto(pedido, corpo)
            item = await ag().repo.item(escritorio["id"], str(corpo.get("id_item") or ""))
            if not item or item["telefone"] != destino["telefone"]:
                raise regras.ErroAgenda("Mensagem não encontrada neste contato.")
            ok = await ag().repo.resolver_conferir(escritorio["id"], item["id"], bool(corpo.get("saiu")), quem)
            return JSONResponse({"ok": ok})
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.get("/api/midias")
    async def api_midias(pedido: Request) -> JSONResponse:
        """A Biblioteca de Mídia do escritório: o que já subiu (por aqui ou pelo painel) para reaproveitar."""
        try:
            escritorio, _, _ = await contexto(pedido)
            tipo = pedido.query_params.get("tipo") or None
            if tipo and tipo not in regras.TIPOS_MIDIA:
                raise regras.ErroAgenda("Tipo inválido.")
            return JSONResponse({"ok": True, **_json(await ag().repo.midias(escritorio["id"], tipo))},
                                headers={"cache-control": "no-store"})
        except Exception as e:  # noqa: BLE001
            return erro(e)

    @app.post("/api/arquivo")
    async def api_arquivo(pedido: Request) -> JSONResponse:
        try:
            escritorio, _, _ = await contexto(pedido)
            bruto = await pedido.body()
            from urllib.parse import unquote
            nome = unquote(pedido.headers.get("x-nome") or "arquivo")
            return JSONResponse({"ok": True, **await ag().guardar_arquivo(
                escritorio["id"], nome, pedido.headers.get("content-type") or "", bruto)})
        except Exception as e:  # noqa: BLE001
            return erro(e)

    # ------------------------------------------------------------------------------------------------ webhook
    @app.post("/webhook/{id_escritorio}")
    async def webhook(id_escritorio: str, pedido: Request) -> JSONResponse:
        from app.canal.webhook import segredo_do_escritorio
        esperado = segredo_do_escritorio(id_escritorio, "agendador")
        dado = pedido.query_params.get("segredo") or ""
        if not esperado or not hmac.compare_digest(dado.encode(), esperado.encode()):
            return JSONResponse({"ok": False}, status_code=403)
        corpo = await corpo_json(pedido)
        try:
            if not await ag().repo.liberado():
                return JSONResponse({"ok": True, "feito": "sem_migracao"})
            return JSONResponse({"ok": True, **await ag().receber_webhook(id_escritorio.lower(), corpo)})
        except Exception:  # noqa: BLE001
            log.exception("agendador: webhook falhou")
            return JSONResponse({"ok": False}, status_code=200)      # 200: a Helena não fica reenviando

    return app


def _json(linha: Any) -> Any:
    if isinstance(linha, list):
        return [_json(x) for x in linha]
    if isinstance(linha, dict):
        return {k: _json(v) for k, v in linha.items()}
    return linha.isoformat() if isinstance(linha, datetime) else linha


app = criar_app()
