"""Servidor web: recebe o webhook da Helena, serve a API e o painel de gestão.

Rodar:  .venv/Scripts/python -m uvicorn app.main:app --port 8000
"""

from __future__ import annotations

import asyncio
import functools
import hmac
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import config as configuracao
from app.banco.memoria import RepositorioMemoria
from app.banco.tipos import Agente, Canal, Escritorio, Etapa
from app.canal.helena import ClienteHelena
from app.cerebro import agente as agente_ia
from app.cerebro import auxilio_acidente as produto
from app.modelo import Modelo, ModeloFalso, ModeloPorNome
from app.gestao.laboratorio import Laboratorios
from app.gestao.rotas import api as api_gestao
from app.gestao.rotas import entrada as entrada_helena
from app.gestao.seguranca import Assinador
from app.pipeline import Atendimento

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("agentesia")
from app.canal.webhook import proteger_logs_de_acesso  # noqa: E402
proteger_logs_de_acesso()                          # ?segredo= nunca vai para o log de acesso

LAB_ESCRITORIO, LAB_CANAL = "lab-escritorio", "lab-canal"


def _modelo(cfg: configuracao.Configuracao) -> Modelo:
    if cfg.modelo_falso:
        # Sem chamar a IA: serve só para ver a página funcionando.
        return ModeloFalso({
            "extrator": lambda _s, _c: {"fatos": [], "sinais": [], "intencoes": {n: False for n in produto.INTENCOES}},
            "etapa": lambda _s, _c: {"mensagens": [{"tipo": "texto", "chave": "",
                                                    "texto": "(modelo de mentira) Me conta o que aconteceu?"}]},
            "resumo_conversa": lambda _s, _c: {"resumo": "- Caso: (modelo de mentira) resumo do começo da conversa."},
        })
    return ModeloPorNome()


def _montar_laboratorio(repo: RepositorioMemoria) -> None:
    """Escritório e agente fictícios, com as instruções padrão de cada etapa."""
    repo.cadastrar(
        Escritorio(id=LAB_ESCRITORIO, nome="Escritório Modelo", config={}),
        Canal(id=LAB_CANAL, id_escritorio=LAB_ESCRITORIO, numero_normalizado="5500000000000"),
        Agente(
            id="lab-agente", id_escritorio=LAB_ESCRITORIO, id_canal=LAB_CANAL, nome="Júlia",
            situacao="ativo", modo="laboratorio",
            config={"honorarios": "30% do valor recebido, pagos só ao final e só se der certo. Nenhum valor adiantado."},
            etapas=[Etapa(id=f"lab-{codigo}", codigo=codigo, principal=(codigo == "sdr")) for codigo in produto.ETAPAS],
        ),
    )


@asynccontextmanager
async def _ciclo(app: FastAPI):
    cfg = configuracao.carregar()
    modelo = _modelo(cfg)

    # Laboratório: sempre em memória, nunca envia nada.
    repo_lab = RepositorioMemoria()
    _montar_laboratorio(repo_lab)
    app.state.lab = Atendimento(repo_lab, modelo, cfg, helena=None, digitar=False)
    app.state.repo_lab = repo_lab

    # Painel de gestão: sessão assinada e laboratório por agente.
    app.state.assinador = Assinador()
    if app.state.assinador.provisorio:
        log.warning("sem AGENTESIA_SEGREDO_SESSAO: as sessões do painel caem quando o servidor reinicia")
    app.state.laboratorios = Laboratorios(modelo, cfg)

    # Atendimento de verdade e painel: só ligam se houver banco configurado.
    app.state.atendimento = None
    app.state.gestao = None
    app.state.tarefas = {}
    app.state.visao = False
    repo = None
    if cfg.banco_url:
        from app.banco.postgres import RepositorioPostgres
        from app.gestao.repositorio import RepositorioGestao

        import httpx

        # conferir=True: sem as migrações essenciais o servidor não sobe (antes subia e perdia as mensagens).
        repo = await RepositorioPostgres.conectar(cfg.banco_url, int(os.environ.get("AGENTESIA_BANCO_CONEXOES", "10")),
                                                  conferir=True)
        if not repo._midia_pendente:
            log.warning("banco sem a migração 005 (midia_pendente_desde): a leitura de mídia não é vista por outro "
                        "servidor nem refeita depois de um reinício")
        http = httpx.AsyncClient(timeout=20)       # um cliente só para o Executor e o follow-up (fechado no fim)
        visao = None
        if not cfg.modelo_falso and os.environ.get("OPENAI_API_KEY"):
            from app.midia.openai_visao import VisaoOpenAI
            visao = VisaoOpenAI()                  # imagem e áudio do lead viram texto
        elif not cfg.modelo_falso:
            log.warning("visão desligada (sem OPENAI_API_KEY): imagem e áudio sem transcrição da Helena não serão lidos")
        app.state.visao = visao is not None
        from app import central_avisos
        if central_avisos.configurada() is None:
            log.warning("central de avisos da LawChat desligada (AGENTESIA_HELENA_TOKEN_LAWCHAT / "
                        "AGENTESIA_ALERTA_LAWCHAT_DE / AGENTESIA_ALERTA_LAWCHAT_PARA): erros graves não viram WhatsApp")
        from app import vetores
        vetorizador = vetores.VetorizadorFalso() if cfg.modelo_falso else vetores.VetorizadorOpenAI()
        app.state.atendimento = Atendimento(repo, modelo, cfg, helena=ClienteHelena(cfg.helena_url), visao=visao,
                                            vetorizador=vetorizador)
        from app.midia.link import ConferirLink
        app.state.atendimento.conferir_midia = ConferirLink()    # link de mídia quebrado não vai ao lead
        app.state.gestao = RepositorioGestao(repo._pool)
        from app.acoes import Executor

        executor = Executor(repo._pool, cfg.helena_url, modelo=modelo, http=http)
        tarefa_executor = asyncio.create_task(executor.rodar())
        from app.followup.servico import MODELO_PADRAO as MODELO_DO_FOLLOWUP, Disparador
        disparador = Disparador(repo._pool, modelo, cfg.helena_url,
                                modelo_padrao=os.environ.get("AGENTESIA_MODELO_FOLLOWUP") or MODELO_DO_FOLLOWUP, http=http)
        tarefa_followup = asyncio.create_task(disparador.rodar())

        async def retomar_esperas() -> None:
            # Respostas que ficaram agendadas no banco (reinício ou outro servidor que caiu) voltam para a fila.
            while True:
                try:
                    await app.state.atendimento.retomar_pendentes()
                except Exception:
                    log.exception("falha ao retomar respostas pendentes")
                await asyncio.sleep(30)        # turno cortado por deploy é retomado em até ~30 s

        tarefa_esperas = asyncio.create_task(retomar_esperas())

        async def central_de_avisos() -> None:
            # Erros graves da LawChat/provedor viram WhatsApp para a equipe (1 por problema a cada 30 min).
            from app import central_avisos
            desde = central_avisos.inicio_padrao()
            while True:
                try:
                    _, desde = await central_avisos.varrer(repo._pool, desde)
                except Exception:
                    log.exception("falha na central de avisos")
                await asyncio.sleep(60)

        tarefa_central = asyncio.create_task(central_de_avisos())

        app.state.indexar_agora = asyncio.Event()

        async def indexar_conhecimento() -> None:
            # Documentos novos da base de conhecimento viram trechos com vetor (na hora do envio ou a cada 30 s).
            # A cada 10 min, o FAQ e as objeções de todos os agentes viram documento da base (10/12): o que mudou pela
            # ativação ou pela sincronização do produto também ganha vetor, sem depender de salvar o agente.
            import time
            from app.conhecimento_indice import indexar_pendentes, sincronizar_virtuais_de_todos
            ultima_sincronia = float("-inf")
            while True:
                if time.monotonic() - ultima_sincronia >= 600:
                    ultima_sincronia = time.monotonic()
                    try:
                        await sincronizar_virtuais_de_todos(repo._pool)
                    except Exception:
                        log.exception("falha ao sincronizar o FAQ e as objeções na base")
                try:
                    await indexar_pendentes(repo._pool, vetorizador)
                except Exception:
                    log.exception("falha ao indexar a base de conhecimento")
                try:
                    await asyncio.wait_for(app.state.indexar_agora.wait(), 30)
                except asyncio.TimeoutError:
                    pass
                app.state.indexar_agora.clear()

        tarefa_indice = asyncio.create_task(indexar_conhecimento())
        # Cobrança em R$: débito em lote do consumo, bônus do plano do mês e avisos de saldo (app/cobranca).
        from app.cobranca import Cobrador
        cobrador = Cobrador(repo._pool, float(os.environ.get("AGENTESIA_COBRANCA_INTERVALO_S", "60")))
        tarefa_cobranca = asyncio.create_task(cobrador.rodar())
        # Relatórios: varredura leve dos cards do CRM de cada conta (o que o webhook de card não trouxe e os antigos).
        from app.gestao.reconciliar_crm import Reconciliador
        reconciliador = Reconciliador(repo._pool, cfg.helena_url, http=http)
        tarefa_crm = asyncio.create_task(reconciliador.rodar())
        # Contas: sincronização diária com a LawChat (12/12): cria as novas e encerra a que foi cancelada lá.
        from app.gestao.sincronizar_conta import SincronizadorDiario
        tarefa_contas = asyncio.create_task(SincronizadorDiario(
            repo._pool, cfg.helena_url, int(os.environ.get("AGENTESIA_SYNC_CONTAS_HORA", "6"))).rodar())
        # Relatório diário no grupo de WhatsApp do cliente (13/12): confere a cada minuto quem tem resumo para receber.
        from app.gestao.relatorio_diario import EnvioDiario
        envio_diario = EnvioDiario(repo._pool, RepositorioGestao(repo._pool))
        tarefa_relatorio = asyncio.create_task(envio_diario.rodar())
        # Contrato fechado fora da ZapSign do sistema (card, equipe, conversa): aviso no grupo de alerta (dono, 18/12).
        from app import aviso_contrato_fechado
        tarefa_fechados = asyncio.create_task(aviso_contrato_fechado.rodar(repo._pool))
        # Usuários do painel (15/12): a cada AGENTESIA_SYNC_USUARIOS_H horas traz os usuários novos de cada conta e dá a
        # eles a senha provisória da conta (Superadmin › Contas › Acesso ao painel).
        from app.gestao.acesso_senha import SincronizadorUsuarios
        tarefa_usuarios = asyncio.create_task(SincronizadorUsuarios(
            repo._pool, cfg.helena_url, float(os.environ.get("AGENTESIA_SYNC_USUARIOS_H", "6"))).rodar())
        # Webhooks do escritório (27/12, 040): fila própria, fora da fila de ações da IA.
        from app.webhooks.fila import Carteiro, pool_do_carteiro
        pool_webhooks = await pool_do_carteiro(cfg.banco_url, repo._pool)
        carteiro = Carteiro(pool_webhooks)
        tarefa_webhooks = asyncio.create_task(carteiro.rodar())
        # Resumo da fila no grupo de alerta (dono, 28/12): desligado em todas as contas até ligar uma a uma.
        from app.gestao import resumo_da_fila
        tarefa_fila = asyncio.create_task(resumo_da_fila.rodar(repo._pool))
        app.state.tarefas = {"resumo_fila": tarefa_fila, "executor": tarefa_executor, "followup": tarefa_followup, "retomar": tarefa_esperas,
                             "central": tarefa_central, "indice": tarefa_indice, "cobranca": tarefa_cobranca,
                             "crm": tarefa_crm, "contas": tarefa_contas, "relatorio": tarefa_relatorio,
                             "usuarios": tarefa_usuarios, "fechados": tarefa_fechados, "webhooks": tarefa_webhooks}
        log.info("atendimento, painel e executor de ações ligados ao banco")
    else:
        log.info("sem AGENTESIA_BANCO_URL: só o Laboratório está disponível")
    app.state.cfg = cfg
    yield
    if repo:
        executor.parar()
        disparador.parar()
        tarefa_esperas.cancel()
        tarefa_central.cancel()
        tarefa_fechados.cancel()
        tarefa_fila.cancel()
        tarefa_indice.cancel()
        tarefa_contas.cancel()
        tarefa_usuarios.cancel()
        cobrador.parar()
        reconciliador.parar()
        envio_diario.parar()
        carteiro.parar()
        await asyncio.gather(tarefa_executor, tarefa_followup, tarefa_esperas, tarefa_central, tarefa_indice, tarefa_cobranca,
                             tarefa_crm, tarefa_contas, tarefa_relatorio, tarefa_usuarios, tarefa_fechados, tarefa_fila, tarefa_webhooks,
                             return_exceptions=True)
        # Turnos em andamento terminam (até 30 s) antes de fechar o banco; o que for cortado vira 'turno_interrompido'.
        try:
            await app.state.atendimento.encerrar(teto_s=float(os.environ.get("AGENTESIA_DESLIGAR_TETO_S", "8")))
        except Exception:
            log.exception("falha ao encerrar os turnos em andamento")
        for cliente in (http, getattr(app.state.atendimento.helena, "_http", None),
                        getattr(app.state.atendimento, "_http_midia", None)):
            if cliente is not None:
                try:
                    await cliente.aclose()
                except Exception:
                    log.exception("falha ao fechar um cliente HTTP")
        if pool_webhooks is not repo._pool:
            pool_webhooks.terminate()
        await repo.fechar()


app = FastAPI(title="LawChat IA", lifespan=_ciclo)
# Compacta o painel e a API do painel acima de 1 KB (o JS tem ~2,5 MB sem compressão; o JSON das listas encolhe ~80%).
# Só /assets e /api: a mídia (/midia, áudio com Range) e os webhooks seguem como estão.
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402


class _GzipDoPainel:
    def __init__(self, aplicativo: Any) -> None:
        self._direto = aplicativo
        self._gzip = GZipMiddleware(aplicativo, minimum_size=1024, compresslevel=6)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        caminho = scope.get("path", "") if scope["type"] == "http" else ""
        alvo = self._gzip if caminho.startswith(("/assets/", "/api/")) else self._direto
        await alvo(scope, receive, send)


app.add_middleware(_GzipDoPainel)
from app.gestao.cache_curto import LimparAoEscrever  # noqa: E402
app.add_middleware(LimparAoEscrever)                  # escrita em /api/ apaga os caches curtos (app/gestao/cache_curto.py)
app.include_router(api_gestao)
from app.gestao.produtos import api as api_produtos, pasta_midia  # noqa: E402
app.include_router(api_produtos)
from app.gestao.rotas_followup import api as api_followup  # noqa: E402
from app.gestao.rotas_interacao import api as api_interacao; app.include_router(api_interacao)  # noqa: E402,E702  Início: interação do lead com a IA
from app.gestao.rotas_equipe_ia import api as api_equipe_ia; app.include_router(api_equipe_ia)  # noqa: E402,E702  Equipe × IA (Relatórios e Placar)
from app.gestao.rotas_contrato_caso import api as api_contrato_caso; app.include_router(api_contrato_caso)  # noqa: E402,E702  Contrato de criança, adulto e a rogo
from app.gestao.rotas_tramitasign import api as api_tramitasign; app.include_router(api_tramitasign)  # noqa: E402,E702  Integrações: TramitaSign e a escolha do assinador
from app.gestao.rotas_ao_vivo import api as api_ao_vivo; app.include_router(api_ao_vivo)  # noqa: E402,E702  Ao vivo com a IA (conta do escritório, Ouro+)
from app.gestao.rotas_supervisao import api as api_supervisao; app.include_router(api_supervisao)  # noqa: E402,E702  Atendimento: versão nova da supervisão (quem espera a equipe e contratos)
from app.gestao.rotas_resposta_equipe import api as api_resposta_equipe; app.include_router(api_resposta_equipe)  # noqa: E402,E702  Placar: tempo de resposta da equipe
from app.gestao.resumo_da_fila import api as api_resumo_fila; app.include_router(api_resumo_fila)  # noqa: E402,E702  Superadmin > Configurações > Resumo da fila
from app.gestao.rotas_sem_resposta import api as api_sem_resposta; app.include_router(api_sem_resposta)  # noqa: E402,E702  Placar: quem não respondeu
from app.gestao.rotas_analise_manual import api as api_analise_manual; app.include_router(api_analise_manual)  # noqa: E402,E702  Superadmin: etapa Análise Manual do CRM
from app.gestao.rotas_tempo_real import api as api_tempo_real; app.include_router(api_tempo_real)  # noqa: E402,E702  Superadmin > Tempo real
app.include_router(api_followup)                      # follow-up padrão: ativação, "Ligar com o padrão" e admin
from app.gestao.metricas import api as api_metricas  # noqa: E402
app.include_router(api_metricas)                      # números da tela Início
from app.gestao.rotas_conta import api as api_conta  # noqa: E402
app.include_router(api_conta)                         # onboarding e "Sincronizar conta" da Helena
from app.cobranca.rotas import api as api_cobranca  # noqa: E402
app.include_router(api_cobranca)                      # carteira, recargas, planos, cotação e markup (cobrança em R$)
from app.cobranca.rotas_pagamento import api as api_pagamento  # noqa: E402
app.include_router(api_pagamento)                     # pagamento online da recarga pelo Asaas (Pix, cartão, automática)
from app.gestao.rotas_contrato import api as api_contrato  # noqa: E402
app.include_router(api_contrato)                      # contratos do lead e prompt do resumo do contrato assinado
from app.gestao.rotas_rascunho import api as api_rascunho; app.include_router(api_rascunho)  # noqa: E402,E702  testar o rascunho e versões
from app.gestao.rotas_roteiros import api as api_roteiros; app.include_router(api_roteiros)  # noqa: E402,E702  Ferramentas > Roteiros (áudios)
from app.gestao.rotas_roteiro_gravacao import api as api_roteiro_gravacao; app.include_router(api_roteiro_gravacao)  # noqa: E402,E702  roteiro de gravação por produto (019)
from app.gestao.rotas_vozes_prontas import api as api_vozes_prontas; app.include_router(api_vozes_prontas)  # noqa: E402,E702  vozes prontas do roteiro (020)
from app.gestao.rotas_filtro import api as api_filtro; app.include_router(api_filtro)  # noqa: E402,E702  filtro de número por agente (teste)
from app.gestao.rotas_tutoriais import api as api_tutoriais; app.include_router(api_tutoriais)  # noqa: E402,E702  vídeos dos Primeiros passos (023)
from app.gestao.rotas_enviar_acesso import api as api_enviar_acesso; app.include_router(api_enviar_acesso)  # noqa: E402,E702  Superadmin > Escritórios > Enviar acesso
from app.gestao.rotas_execucoes import api as api_execucoes; app.include_router(api_execucoes)  # noqa: E402,E702  Superadmin > Execuções (cada turno da IA)
from app.gestao.rotas_log_plataforma import api as api_log_plataforma; app.include_router(api_log_plataforma)  # noqa: E402,E702  Superadmin > Logs (log da plataforma)
from app.gestao.rotas_placar import api as api_placar; app.include_router(api_placar)  # noqa: E402,E702  Superadmin > Placar da IA (qualidade, contratos e custo por semana)
from app.gestao.rotas_placar_escritorios import api as api_placar_esc; app.include_router(api_placar_esc)  # noqa: E402,E702  Placar da IA > Performance dos escritórios (12/12)
from app.gestao.relatorio_diario import api as api_relatorio_diario; app.include_router(api_relatorio_diario)  # noqa: E402,E702  Superadmin > Relatório diário (024)
from app.relatorio_pdf.rotas import api as api_relatorios_pdf; app.include_router(api_relatorios_pdf)  # noqa: E402,E702  Superadmin > Configurações > Relatórios em PDF (038)
from app.gestao.rotas_relatorios_atendimento import api as api_relatorios_atendimento; app.include_router(api_relatorios_atendimento)  # noqa: E402,E702  Superadmin > Configurações > Relatório de atendimento (039)
from app.gestao.rotas_status import api as api_status; app.include_router(api_status)  # noqa: E402,E702  Superadmin > Status da plataforma (13/12)
from app.gestao.rotas_relatorios import api as api_relatorios; app.include_router(api_relatorios)  # noqa: E402,E702  Relatórios: Dashboard e Rastreamento de campanhas
from app.gestao.rotas_controle_ia import api as api_controle_ia; app.include_router(api_controle_ia)  # noqa: E402,E702  bolinha da IA na Central
from app.gestao.rotas_avisos import api as api_avisos; app.include_router(api_avisos)  # noqa: E402,E702  Avisos no WhatsApp (conta e catálogo)
from app.gestao.rotas_inlead import api as api_inlead; app.include_router(api_inlead)  # noqa: E402,E702  Integrações › Inlead (026)
from app.gestao.rotas_webhooks import api as api_webhooks; app.include_router(api_webhooks)  # noqa: E402,E702  Integrações › Webhooks (040)
from app.gestao.rotas_agendador import api as api_agendador; app.include_router(api_agendador)  # noqa: E402,E702  Mensagens agendadas (029)
from app.gestao.rotas_dados_escritorio import api as api_dados_escritorio; app.include_router(api_dados_escritorio)  # noqa: E402,E702  Dados do escritório e etapas do CRM (Primeiros passos)
from app.gestao.rotas_resumo_contrato import api as api_resumo_contrato; app.include_router(api_resumo_contrato)  # noqa: E402,E702  Ferramentas > Resumo de contrato
from app.gestao.rotas_reprocessar import api as api_reprocessar; app.include_router(api_reprocessar)  # noqa: E402,E702  Conversas > Responder agora
from app.gestao.rotas_comandos import api as api_comandos; app.include_router(api_comandos)  # noqa: E402,E702  painel de comandos da equipe LawChat (app externo)
from app.gestao.login_codigo import api as api_login_codigo; app.include_router(api_login_codigo)  # noqa: E402,E702  entrar com o código da plataforma
from app.gestao.rotas_central_notificacoes import api as api_central_notificacoes; app.include_router(api_central_notificacoes)  # noqa: E402,E702  sino do topo: central de notificações
from app.gestao.rotas_push_celular import api as api_push_celular; app.include_router(api_push_celular)  # noqa: E402,E702  notificações no celular
from app.gestao.rotas_guia import api as api_guia; app.include_router(api_guia)  # noqa: E402,E702  guia de ativação do cliente (/guia)
from app.gestao.rotas_gravar_celular import api as api_gravar_celular; app.include_router(api_gravar_celular)  # noqa: E402,E702  gravar o roteiro pelo celular (/g/{token})
if os.environ.get("AGENTESIA_PAINEL_CRM_LIGADO", "").strip() == "1":
    # Painel padrão do CRM pela API interna da Helena (impersonate): desligado por padrão. Se um dia o recebimento de
    # webhooks virar um app separado, este router NÃO entra nele.
    from app.gestao.rotas_painel_crm import api as api_painel_crm  # noqa: E402
    app.include_router(api_painel_crm)
from app import armazenamento as _armazenamento  # noqa: E402
# Modo supabase: a mídia mora no bucket (URL pública do Storage) e o /midia local não existe. Valor inválido derruba a
# subida com a mensagem do erro.
MIDIA_LOCAL = _armazenamento.modo() == "local"
if MIDIA_LOCAL:
    pasta_midia().mkdir(parents=True, exist_ok=True)


def registrar_tipos_de_midia() -> None:
    """O StaticFiles usa mimetypes, que depende do sistema (no Windows .webp sai None e vira text/plain; .opus/.oga
    variam): o tipo certo de cada formato da biblioteca, para a Helena e o WhatsApp entregarem como mídia."""
    import mimetypes

    for mime, extensao in (("audio/ogg", ".ogg"), ("audio/ogg", ".oga"), ("audio/ogg", ".opus"), ("audio/mpeg", ".mp3"),
                           ("audio/mp4", ".m4a"), ("video/mp4", ".mp4"), ("image/jpeg", ".jpg"), ("image/jpeg", ".jpeg"),
                           ("image/png", ".png"), ("image/webp", ".webp")):
        mimetypes.add_type(mime, extensao)


registrar_tipos_de_midia()
if MIDIA_LOCAL:
    app.mount("/midia", StaticFiles(directory=pasta_midia()), name="midia")   # mídia dos prompts (links públicos)
app.include_router(entrada_helena)


@functools.lru_cache(maxsize=1)
def versao_do_codigo() -> str:
    """Impressão do código que está rodando (todos os .py do app): muda a cada publicação. `python -m app.versao` dá a do seu código."""
    from app.versao import do_codigo
    return do_codigo()


@app.get("/saude")
async def saude() -> Any:
    """Saúde para o HEALTHCHECK, SEM ir ao banco: processo vivo, tarefas de fundo vivas e o "banco ok" guardado da
    última consulta bem-sucedida (qualquer conexão do pool; os laços de fundo consultam a cada 30-60 s). Antes o
    "select 1" disputava o pool com os turnos: com o pool cheio passava do prazo do HEALTHCHECK e o provedor reiniciava
    o container no meio dos atendimentos. 503 só quando uma tarefa de fundo morreu. Diagnóstico com o banco:
    GET /saude/banco."""
    from fastapi.responses import JSONResponse

    atendimento = app.state.atendimento
    corpo: dict[str, Any] = {"ok": True, "versao": versao_do_codigo(), "atendimento": atendimento is not None, "modelo": app.state.cfg.modelo_padrao,
                             "visao": bool(getattr(app.state, "visao", False))}
    if atendimento is None:
        return corpo
    from app import central_avisos
    from app.banco import postgres
    tarefas = getattr(app.state, "tarefas", {}) or {}
    corpo["tarefas"] = {nome: not t.done() for nome, t in tarefas.items()}
    corpo["central"] = central_avisos.configurada() is not None
    idade = postgres.segundos_desde_a_ultima_consulta_ok()
    corpo["banco"] = idade is not None and idade < float(os.environ.get("AGENTESIA_SAUDE_BANCO_S", "180"))
    corpo["banco_ultima_consulta_ok_s"] = None if idade is None else int(idade)
    if not all(corpo["tarefas"].values()):
        corpo["ok"] = False
    return corpo if corpo["ok"] else JSONResponse(corpo, status_code=503)


@app.get("/saude/banco")
async def saude_do_banco() -> Any:
    """Diagnóstico com o banco (não é o HEALTHCHECK): "select 1", atraso da fila de ações e leads sem resposta, com
    prazo de 2 s cada. 503 quando o banco não responde."""
    from fastapi.responses import JSONResponse

    atendimento = app.state.atendimento
    corpo: dict[str, Any] = {"ok": True, "atendimento": atendimento is not None}
    if atendimento is None:
        return corpo
    pool = atendimento.repo._pool
    if hasattr(pool, "get_size"):
        corpo["pool"] = {"tamanho": pool.get_size(), "livres": pool.get_idle_size(), "maximo": pool.get_max_size()}
    try:
        corpo["banco"] = await asyncio.wait_for(pool.fetchval("select 1"), 2) == 1
        corpo["fila_acoes_atraso_s"] = int(await asyncio.wait_for(pool.fetchval(
            """select coalesce(extract(epoch from now() - min(proxima_em)), 0) from agentesia_acoes
               where situacao = 'pendente' and proxima_em <= now()"""), 2) or 0)
        corpo["leads_sem_resposta"] = int(await asyncio.wait_for(pool.fetchval(
            """select count(*) from agentesia_leads where responder_apos < now() - interval '5 minutes'
               and (processando_ate is null or processando_ate < now())"""), 2) or 0)
    except Exception as erro:                                 # banco fora ou pendurado
        corpo.update(ok=False, banco=False, erro=type(erro).__name__)
    return corpo if corpo["ok"] else JSONResponse(corpo, status_code=503)


# ----------------------------------------------------------------------------- webhook
@app.post("/webhook/helena/{id_escritorio}")
async def webhook_helena_do_escritorio(id_escritorio: str, pedido: Request) -> dict[str, Any]:
    """Webhook de um escritório só. O segredo é derivado do id: vazar a URL de um escritório não abre os outros,
    e mensagem de outra conta que chegue aqui é descartada."""
    from app.canal.webhook import segredo_do_escritorio
    esperado = segredo_do_escritorio(id_escritorio)
    recebido = pedido.query_params.get("segredo") or pedido.headers.get("x-agentesia-segredo", "")
    if not esperado or not hmac.compare_digest(esperado.encode(), recebido.encode()):
        raise HTTPException(status_code=401, detail="segredo do webhook ausente ou errado")
    if pedido.query_params.get("teste") == "1":
        return {"ok": True, "feito": "teste"}               # usado na ativação para provar que a URL chega aqui
    if app.state.atendimento is None:
        raise HTTPException(status_code=503, detail="banco não configurado")
    from app.gestao import desabilitar_conta
    if app.state.gestao is not None and await desabilitar_conta.conta_encerrada(app.state.gestao.pool, id_escritorio):
        return {"ok": True, "feito": "ignorado", "motivo": "conta_desabilitada"}
    corpo = await pedido.json()
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400, detail="corpo inválido")
    from app import atendimento_helena
    atendimento = (await atendimento_helena.receber(app.state.gestao.pool, id_escritorio, corpo)
                   if app.state.gestao is not None else None)
    if atendimento is not None:                                 # a equipe assumiu, transferiu ou encerrou a conversa na Helena
        return {"ok": True, **atendimento}
    from app import ia_controle
    etiqueta = (await ia_controle.receber_evento_de_etiqueta(app.state.gestao.pool, id_escritorio, corpo)
                if app.state.gestao is not None else None)
    if etiqueta is not None:                                    # etiqueta "IA Desativada" no contato
        await ia_controle.registrar_evento_de_etiqueta(app.state.gestao.pool, id_escritorio, corpo, etiqueta)
        return {"ok": True, **etiqueta}
    from app import troca_etapa
    card = (await troca_etapa.receber_evento_de_card(app.state.gestao.pool, id_escritorio, corpo)
            if app.state.gestao is not None else None)
    if card is not None:                                        # a equipe moveu o card de coluna no CRM da Helena
        return {"ok": True, **card}
    resultado = await app.state.atendimento.receber(corpo, id_escritorio_esperado=id_escritorio)
    if resultado.get("feito") == "erro":
        # A fala do atendente não foi gravada e a IA não foi pausada (o recebido já foi apagado): 503 para a Helena
        # reenviar, se ela reenviar. Com 200 o reenvio nunca vinha e a IA seguia ativa por cima do atendente.
        raise HTTPException(status_code=503, detail=resultado.get("motivo") or "erro")
    return {"ok": True, **resultado}


def ler_acao_ia(corpo: dict[str, Any]) -> dict[str, Any]:
    """Corpo do botão "IA" da Helena em qualquer dos dois formatos: o nosso {acao, sessionId, phone, minutes} ou o do
    botão como no n8n {utm: {id_do_atendimento, telefone_do_contato, ...}, minutes} (sem 'acao' = desligar)."""
    utm = corpo.get("utm") if isinstance(corpo.get("utm"), dict) else {}
    acao = str(corpo.get("acao") or ("desligar" if utm else "")).strip().lower()
    try:
        minutos = int(float(corpo.get("minutes") or corpo.get("minutos") or 0))
    except (TypeError, ValueError):
        minutos = 0
    return {"acao": acao,
            "id_sessao": str(corpo.get("sessionId") or utm.get("id_do_atendimento") or "") or None,
            "telefone": str(corpo.get("phone") or utm.get("telefone_do_contato") or "") or None,
            "minutos": max(0, minutos)}


@app.post("/webhook/helena/{id_escritorio}/ia")
async def webhook_ia(id_escritorio: str, pedido: Request) -> dict[str, Any]:
    """Botão ou automação na Helena: desliga ou religa a IA de uma conversa (mesmo segredo do webhook do escritório)."""
    from app import ia_controle
    from app.canal.webhook import segredo_do_escritorio
    esperado = segredo_do_escritorio(id_escritorio)
    recebido = pedido.query_params.get("segredo") or pedido.headers.get("x-agentesia-segredo", "")
    if not esperado or not hmac.compare_digest(esperado.encode(), recebido.encode()):
        raise HTTPException(status_code=401, detail="segredo do webhook ausente ou errado")
    try:
        corpo = await pedido.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="corpo inválido") from None
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400, detail="corpo inválido")
    dados = ler_acao_ia(corpo)
    if dados["acao"] not in ("desligar", "ligar"):
        raise HTTPException(status_code=400, detail="acao deve ser desligar ou ligar")
    if app.state.gestao is None:
        raise HTTPException(status_code=503, detail="banco não configurado")
    from app.gestao import desabilitar_conta
    if app.state.gestao is not None and await desabilitar_conta.conta_encerrada(app.state.gestao.pool, id_escritorio):
        return {"ok": True, "feito": "ignorado", "motivo": "conta_desabilitada"}
    return {"ok": True, **await ia_controle.mudar_ia(app.state.gestao.pool, id_escritorio, ligar=dados["acao"] == "ligar",
                                                     origem="botao", id_sessao=dados["id_sessao"], telefone=dados["telefone"],
                                                     minutos=dados["minutos"])}


@app.post("/webhook/zapsign/{id_escritorio}")
async def webhook_zapsign(id_escritorio: str, pedido: Request) -> dict[str, Any]:
    """Aviso de assinatura da ZapSign. Responde na hora; a releitura do documento roda na fila."""
    from app.canal.webhook import segredo_do_escritorio
    from app.contrato.servico import receber_webhook
    esperado = segredo_do_escritorio(id_escritorio, "zapsign")
    recebido = (pedido.query_params.get("segredo") or pedido.headers.get("x-agentesia-segredo")
                or pedido.headers.get("x-webhook-secret", ""))           # o cabeçalho que a ZapSign deixa configurar
    if not esperado or not hmac.compare_digest(esperado.encode(), recebido.encode()):
        raise HTTPException(status_code=401, detail="segredo do webhook ausente ou errado")
    if app.state.gestao is None:
        raise HTTPException(status_code=503, detail="banco não configurado")
    try:
        corpo = await pedido.json()
    except ValueError:                                   # JSON quebrado: 400 (500 faria a ZapSign repetir à toa)
        raise HTTPException(status_code=400, detail="corpo inválido") from None
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400, detail="corpo inválido")
    from app.gestao import desabilitar_conta
    if app.state.gestao is not None and await desabilitar_conta.conta_encerrada(app.state.gestao.pool, id_escritorio):
        return {"ok": True, "feito": "ignorado", "motivo": "conta_desabilitada"}
    return {"ok": True, "feito": await receber_webhook(app.state.gestao.pool, id_escritorio, corpo)}


@app.post("/webhook/tramitasign/{id_escritorio}")
async def webhook_tramitasign(id_escritorio: str, pedido: Request) -> dict[str, Any]:
    """Aviso de assinatura do TramitaSign. Só põe a releitura do envelope na fila: quem decide é a releitura."""
    from app.canal.webhook import segredo_do_escritorio
    from app.contrato.servico import receber_webhook_tramitasign
    esperado, recebido = segredo_do_escritorio(id_escritorio, "tramitasign"), pedido.query_params.get("segredo") or ""
    if not esperado or not hmac.compare_digest(esperado.encode(), recebido.encode()):
        raise HTTPException(status_code=401, detail="segredo do webhook ausente ou errado")
    if app.state.gestao is None:
        raise HTTPException(status_code=503, detail="banco não configurado")
    try:
        corpo = await pedido.json()
    except ValueError:
        corpo = None
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400, detail="corpo inválido")
    from app.gestao import desabilitar_conta
    if await desabilitar_conta.conta_encerrada(app.state.gestao.pool, id_escritorio):
        return {"ok": True, "feito": "ignorado", "motivo": "conta_desabilitada"}
    return {"ok": True, "feito": await receber_webhook_tramitasign(app.state.gestao.pool, id_escritorio, corpo)}


@app.post("/webhook/inlead/{id_link}")
async def webhook_inlead(id_link: str, pedido: Request) -> dict[str, Any]:
    """Lead que terminou um quiz da Inlead (app/inlead.py). Cada link tem o próprio segredo; responde rápido."""
    from app import inlead
    esperado = inlead.segredo_do_link(id_link)
    recebido = pedido.query_params.get("segredo") or pedido.headers.get("x-agentesia-segredo", "")
    if not esperado or not hmac.compare_digest(esperado.encode(), recebido.encode()):
        await _log_inlead(id_link, None, {"feito": "recusado", "motivo": "segredo_errado"}, "erro")
        raise HTTPException(status_code=401, detail="segredo do webhook ausente ou errado")
    if app.state.atendimento is None or app.state.gestao is None:
        raise HTTPException(status_code=503, detail="banco não configurado")
    try:
        corpo = await pedido.json()
    except ValueError:                                   # a Inlead manda JSON; formulário vira dict pelo form
        try:
            corpo = dict(await pedido.form())
        except Exception:
            raise HTTPException(status_code=400, detail="corpo inválido") from None
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400, detail="corpo inválido")
    if isinstance(corpo.get("body"), dict) and "code" not in corpo:    # reenvio no formato do n8n ({body: {...}})
        corpo = corpo["body"]
    try:
        resposta = await inlead.receber(app.state.atendimento, app.state.gestao.pool, id_link, corpo)
    except Exception as falha:
        await _log_inlead(id_link, corpo, {"feito": "erro", "motivo": type(falha).__name__}, "erro", falha)
        raise
    await _log_inlead(id_link, corpo, resposta)
    return {"ok": True, **resposta}


async def _log_inlead(id_link: str, corpo: Any, resposta: dict[str, Any], status: str = "ok",
                      erro: Any = None) -> None:
    """Todo aviso da Inlead fica no log da plataforma, inclusive os ignorados (etapa do meio, link desligado,
    repetido, segredo errado): sem isso não dá para saber se a Inlead mandou ou não (dono, 15/12)."""
    gestao = getattr(app.state, "gestao", None)
    if gestao is None:
        return
    from app import inlead
    from app.gestao import log_plataforma
    id_escritorio = None
    try:
        ln = await inlead.link(gestao.pool, id_link)
        id_escritorio = ln and ln.get("id_escritorio")
    except Exception:                                    # noqa: BLE001  id inválido ou banco fora: loga sem escritório
        pass
    motivo = resposta.get("motivo") or resposta.get("feito") or "?"
    await log_plataforma.registrar(gestao.pool, funcao="inlead.webhook", rotulo=f"Inlead: {motivo}",
                                   id_escritorio=id_escritorio, referencia=id_link, payload=corpo,
                                   resultado=resposta, status=status, erro=erro)


# ----------------------------------------------------------------------------- laboratório
def _exigir_senha_do_lab(pedido: Request) -> None:
    senha = os.environ.get("AGENTESIA_LAB_SENHA", "")
    if senha and not hmac.compare_digest(senha.encode(), pedido.headers.get("x-lab-senha", "").encode()):
        raise HTTPException(status_code=401, detail="senha do Laboratório ausente ou errada")


class NovaMensagem(BaseModel):
    id_conversa: str
    texto: str


class NovaConfig(BaseModel):
    honorarios: str | None = None
    instrucoes: dict[str, str] | None = None
    modelo: str | None = None
    nome: str | None = None
    escritorio: str | None = None


@app.get("/lab", response_class=HTMLResponse)
async def pagina_do_lab() -> str:
    return (Path(__file__).parent / "web" / "lab.html").read_text(encoding="utf-8")


def _config_do_lab() -> dict[str, Any]:
    repo: RepositorioMemoria = app.state.repo_lab
    agente = repo.agentes[LAB_CANAL]
    return {
        "nome": agente.nome,
        "escritorio": repo.escritorios[LAB_ESCRITORIO].nome,
        "honorarios": agente.config.get("honorarios") or "",
        "modelo": agente.config.get("modelos", {}).get("etapa") or app.state.cfg.modelo_padrao,
        "instrucoes": {e.codigo: e.instrucao or agente_ia.INSTRUCOES.get(e.codigo, "") for e in agente.etapas},
        "modelo_falso": app.state.cfg.modelo_falso,
    }


@app.get("/lab/api/config")
async def ler_config(pedido: Request) -> dict[str, Any]:
    _exigir_senha_do_lab(pedido)
    return _config_do_lab()


@app.post("/lab/api/config")
async def gravar_config(pedido: Request, nova: NovaConfig) -> dict[str, Any]:
    _exigir_senha_do_lab(pedido)
    repo: RepositorioMemoria = app.state.repo_lab
    agente = repo.agentes[LAB_CANAL]
    if nova.honorarios is not None:
        agente.config["honorarios"] = nova.honorarios.strip() or None
    if nova.modelo:
        agente.config["modelos"] = {"extrator": nova.modelo, "etapa": nova.modelo}
    if nova.nome:
        agente.nome = nova.nome.strip()
    if nova.escritorio:
        repo.escritorios[LAB_ESCRITORIO].nome = nova.escritorio.strip()
    for codigo, texto in (nova.instrucoes or {}).items():
        etapa = agente.etapa(codigo)
        if etapa:
            padrao = agente_ia.INSTRUCOES.get(codigo, "")
            etapa.instrucao = None if texto.strip() == padrao.strip() else texto
    return _config_do_lab()


@app.post("/lab/api/conversa")
async def nova_conversa(pedido: Request) -> dict[str, Any]:
    _exigir_senha_do_lab(pedido)
    repo: RepositorioMemoria = app.state.repo_lab
    lead = await repo.achar_ou_criar_lead(
        escritorio=repo.escritorios[LAB_ESCRITORIO], canal=repo.canais[LAB_CANAL], agente=repo.agentes[LAB_CANAL],
        telefone="lab-" + uuid.uuid4().hex[:10], id_sessao=None,
    )
    return {"id_conversa": lead.id, "etapa": "sdr"}


@app.post("/lab/api/mensagem")
async def mensagem_do_lab(pedido: Request, nova: NovaMensagem) -> dict[str, Any]:
    """Roda um turno na hora, sem espera e sem enviar nada, e devolve tudo o que aconteceu por dentro."""
    _exigir_senha_do_lab(pedido)
    repo: RepositorioMemoria = app.state.repo_lab
    lead = await repo.lead(nova.id_conversa)
    if not lead or not nova.texto.strip():
        raise HTTPException(status_code=400, detail="conversa ou texto inválido")
    await repo.gravar_mensagem(
        lead=lead, autor="lead", tipo="texto", texto=nova.texto.strip(), texto_extraido=None, url_midia=None,
        enviada_em=datetime.now(timezone.utc), id_externo=None,
    )
    saida = await app.state.lab.processar(lead.id, modo="laboratorio")
    lead = await repo.lead(lead.id)
    agente = repo.agentes[LAB_CANAL]
    etapa = agente.etapa_por_id(lead.id_etapa) if lead else None
    return {
        "turno": saida.como_dict() if saida else None,
        "etapa": etapa.codigo if etapa else None,
        "estado": lead.estado if lead else None,
        "motivo_estado": lead.motivo_estado if lead else None,
        "fatos": await repo.fatos_vigentes(nova.id_conversa),
    }


# ----------------------------------------------------------------------------- painel (front compilado)
_PAINEL = Path(__file__).resolve().parent.parent / "painel" / "dist"


class _AssetsImutaveis(StaticFiles):
    """Os arquivos de painel/dist/assets têm o hash no nome: o navegador guarda por 1 ano e não pergunta de novo a cada
    tela (o index.html continua no-cache e aponta para os nomes novos depois de publicar)."""

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        resposta = super().file_response(*args, **kwargs)
        resposta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resposta


if (_PAINEL / "assets").is_dir():
    app.mount("/assets", _AssetsImutaveis(directory=_PAINEL / "assets"), name="assets")


# Aplicativo na tela inicial do celular: a ficha dele e o arquivo das notificações são conferidos a cada abertura, para o
# celular nunca ficar preso numa versão antiga. O tipo vai escrito: o mimetypes do Windows não conhece .webmanifest.
_SEMPRE_CONFERIDOS = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript", "index.html": "text/html"}


# HEAD também: `curl -I` (e alguns monitores) recebiam 405 sem o Cache-Control do index.html.
@app.api_route("/{caminho:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def painel(caminho: str) -> Any:
    """Entrega o painel; rotas do painel (/agentes, /erros...) caem no index.html."""
    if caminho.startswith(("api/", "webhook/", "lab")):
        raise HTTPException(404)
    arquivo = (_PAINEL / caminho).resolve()
    if caminho and arquivo.is_file() and _PAINEL in arquivo.parents:
        if caminho in _SEMPRE_CONFERIDOS:
            return FileResponse(arquivo, media_type=_SEMPRE_CONFERIDOS[caminho], headers={"Cache-Control": "no-cache"})
        # Ícones e imagens da raiz do dist (sem hash no nome): 1 hora, para não perguntar de novo a cada tela.
        return FileResponse(arquivo, headers={"Cache-Control": "public, max-age=3600"})
    indice = _PAINEL / "index.html"
    if not indice.is_file():
        raise HTTPException(404, "Painel ainda não compilado (cd painel && npm run build).")
    # no-cache: depois de publicar uma versão nova, o navegador confere o index.html (que aponta para os assets novos)
    # em vez de seguir com a versão velha do painel. Os assets têm hash no nome e continuam em cache.
    return FileResponse(indice, headers={"Cache-Control": "no-cache"})
