"""O Mensagem Agendada em ações: agendar (avulsa ou sequência), cancelar, parar quando o lead responde, fechar a
execução (etiqueta + nota) e guardar o arquivo. Usado pelo app agendador (tela da conversa, webhook e motor) e pelas
rotas do painel (app/gestao/rotas_agendador.py).

Notas e etiquetas são best-effort: a fila já está gravada quando a Helena é chamada, e falhar ao anotar nunca desfaz
um agendamento nem um cancelamento (vira aviso no log).
"""

from __future__ import annotations

import logging
import mimetypes
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.agendador import regras
from app.agendador.banco import RepoAgendador
from app.canal.helena import id_contato_do_webhook, ler_webhook, normalizar_telefone
from app.canal.helena_conta import ErroHelenaApi, HelenaConta

log = logging.getLogger("agentesia.agendador")

NOME_DO_WEBHOOK = "LawChat Mensagem Agendada"
EVENTOS_DO_WEBHOOK = ["MESSAGE_RECEIVED", "MESSAGE_UPDATED"]
TOKEN_CACHE_S = 300.0
NOME_DO_TOKEN = "IA LawChat"          # mesmo nome do token gerado no cadastro do escritório (app/gestao/rotas.py)
WEBHOOK_CONFERIDO_S = 6 * 3600.0
LIMITE_ARQUIVO = 16 * 1024 * 1024          # o WhatsApp não entrega mais que isso
LIMITE_ENTRADA = 60 * 1024 * 1024          # bruto antes de converter (vídeo do celular)
RUIDO_QUE_NAO_E_RESPOSTA = ("nao_chegou", "resposta_automatica")
COTA_BIBLIOTECA = 200 * 1024 * 1024      # o mesmo espaço da Biblioteca de Mídia (app/gestao/produtos.COTA_MIDIA)
PASTA_DA_BIBLIOTECA = "Mensagens agendadas"


class ErroAcesso(Exception):
    """Conta, atendimento ou escritório que não pode usar o agendador (a tela mostra a mensagem)."""

    def __init__(self, mensagem: str, status: int = 403) -> None:
        super().__init__(mensagem)
        self.status = status


def url_publica_do_app() -> str:
    return os.environ.get("AGENTESIA_AGENDADOR_URL_PUBLICA", "").rstrip("/")


def url_do_webhook(id_escritorio: str) -> str | None:
    from app.canal.webhook import segredo_do_escritorio
    base, segredo = url_publica_do_app(), segredo_do_escritorio(id_escritorio, "agendador")
    if not base or not segredo:
        return None
    return f"{base}/webhook/{id_escritorio.lower()}?segredo={segredo}"


def tipo_do_arquivo(mime: str, nome: str) -> str:
    mime = (mime or mimetypes.guess_type(nome or "")[0] or "").lower()
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("image/"):
        return "imagem"
    if mime.startswith("video/"):
        return "video"
    return "documento"


class Agendador:
    def __init__(self, repo: RepoAgendador, *, helena_url: str = "https://api.helena.run",
                 http: httpx.AsyncClient | None = None, helena_por_token: Any = None) -> None:
        self.repo = repo
        self.helena_url = helena_url
        self.http = http
        self._helena_por_token = helena_por_token or (lambda token, url: HelenaConta(token, url, http=self.http))
        self._tokens: dict[str, tuple[float, str | None]] = {}
        self._webhook_ok: dict[str, float] = {}

    # ---------------------------------------------------------------------------------------- Helena
    async def helena(self, id_escritorio: str) -> HelenaConta:
        agora = time.monotonic()
        guardado = self._tokens.get(id_escritorio)
        if guardado and agora - guardado[0] < TOKEN_CACHE_S:
            token = guardado[1]
        else:
            token = await self.repo.token(id_escritorio) or await self._token_pelo_parceiro(id_escritorio)
            self._tokens[id_escritorio] = (agora, token)
        if not token:
            raise ErroAcesso("O escritório ainda não tem o token da LawChat cadastrado (Integrações).", 409)
        return self._helena_por_token(token, self.helena_url)

    async def _token_pelo_parceiro(self, id_escritorio: str) -> str | None:
        """Sem token cadastrado: gera pelo company id da conta com o token de parceiro (AGENTESIA_HELENA_TOKEN_PARCEIRO)."""
        parceiro = (os.environ.get("AGENTESIA_HELENA_TOKEN_PARCEIRO") or "").strip()
        if not parceiro or not hasattr(self.repo, "token_gerado_pela_conta"):
            return None
        from app.canal.helena_conta import HelenaParceiro

        async def gerar(id_conta: str) -> str:
            return await HelenaParceiro(parceiro, self.helena_url, http=self.http).criar_token(id_conta, NOME_DO_TOKEN)
        try:
            token = await self.repo.token_gerado_pela_conta(id_escritorio, gerar)
        except ErroHelenaApi as erro:
            log.warning("token da conta não gerado pelo parceiro (escritório %s): %s", id_escritorio, erro.motivo)
            return None
        if token:
            log.info("token da LawChat gerado pelo company id da conta (escritório %s)", id_escritorio)
        return token

    def esquecer_token(self, id_escritorio: str) -> None:
        self._tokens.pop(id_escritorio, None)

    async def sincronizar_canais(self, id_escritorio: str) -> list[dict[str, Any]]:
        """Copia os números da conta da Helena para agentesia_canais (o mesmo de "Sincronizar conta")."""
        from app.gestao.repositorio import RepositorioGestao
        from app.gestao.sincronizar_conta import gravar_detalhes_canais
        canais = await (await self.helena(id_escritorio)).canais()
        await RepositorioGestao(self.repo.pool).sincronizar_canais(id_escritorio, [
            {**c, "numero_normalizado": normalizar_telefone(c["numero"]) or c["numero"]} for c in canais if c["id"]])
        await gravar_detalhes_canais(self.repo.pool, id_escritorio, canais)
        return await self.repo.canais(id_escritorio)

    async def canal(self, id_escritorio: str, id_canal_helena: str) -> dict[str, Any]:
        canal = await self.repo.canal(id_escritorio, id_canal_helena)
        if canal is None:                        # número novo na conta: sincroniza uma vez e procura de novo
            try:
                await self.sincronizar_canais(id_escritorio)
            except ErroHelenaApi as erro:
                log.warning("agendador: não sincronizou os canais de %s: %s", id_escritorio, erro)
            canal = await self.repo.canal(id_escritorio, id_canal_helena)
        if canal is None:
            raise ErroAcesso("Este número de WhatsApp não está na conta. Sincronize os números e tente de novo.", 404)
        return canal

    async def modelos_oficiais(self, id_escritorio: str, id_canal_helena: str, *, so_aprovados: bool = True) -> list[dict[str, Any]]:
        """Modelos (templates da Meta) do número. so_aprovados=False traz todos, com a situação, para a tela mostrar a
        lista inteira (aprovado, em análise, rejeitado) como na Helena; só o aprovado pode ser agendado."""
        modelos = await (await self.helena(id_escritorio)).modelos_do_canal(id_canal_helena)
        ordem = {"aprovado": 0, "em_analise": 1, "pausado": 2, "rejeitado": 3, "desativado": 4}
        modelos.sort(key=lambda m: (ordem.get(m.get("situacao"), 5), str(m.get("nome") or "").lower()))
        return modelos if not so_aprovados else [m for m in modelos if m.get("situacao") == "aprovado"]

    # ---------------------------------------------------------------------------------------- a conversa
    async def destino_da_conversa(self, id_conta: str, id_sessao: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """(escritório, destino) do atendimento aberto na Helena. A sessão é lida com o token DO escritório: se ela
        não for desta conta, a Helena não devolve e ninguém agenda em nome de outro escritório."""
        escritorio = await self.repo.escritorio_por_conta(id_conta) if id_conta else None
        if not escritorio:
            raise ErroAcesso("Esta conta ainda não está cadastrada na plataforma nova. Fale com a equipe LawChat.")
        if escritorio.get("situacao") != "ativo":
            raise ErroAcesso("A conta deste escritório está desativada.")
        if not id_sessao:
            raise ErroAcesso("Abra pelo botão de dentro de uma conversa.", 400)
        helena = await self.helena(escritorio["id"])
        try:
            sessao = await helena.sessao_completa(id_sessao)
        except ErroHelenaApi as erro:
            if erro.motivo in ("nao_encontrado", "token_recusado"):
                raise ErroAcesso("Não achei este atendimento nesta conta.", 404) from erro
            raise ErroAcesso("A LawChat não respondeu agora. Tente de novo em instantes.", 502) from erro
        canal = await self.canal(escritorio["id"], str(sessao.get("id_canal") or ""))
        telefone = normalizar_telefone(sessao.get("telefone"))
        janela_ate = None
        if canal["tipo"] == "oficial" and str(sessao.get("janela") or "").upper() == "ACTIVE":
            # A janela de 24 h fecha 24 h depois da última mensagem do contato: até lá dá para agendar mensagem comum.
            try:
                ultima = await helena.ultima_do_contato(sessao["id"])
                janela_ate = ultima + timedelta(hours=24) if ultima else None
            except ErroHelenaApi as erro:
                log.warning("agendador: não li a última mensagem do contato (%s): %s", sessao["id"], erro)
        if not telefone:
            raise ErroAcesso("O contato deste atendimento não tem telefone.", 400)
        return escritorio, {
            "id_canal_helena": canal["id"], "tipo_canal": canal["tipo"], "numero_canal": canal["numero"],
            "nome_canal": canal.get("nome"), "id_sessao_helena": sessao["id"], "id_contato_helena": sessao.get("id_contato"),
            "telefone": telefone, "nome_contato": sessao.get("nome_contato"), "janela": sessao.get("janela"),
            "janela_ate": janela_ate,
        }

    async def destino_por_telefone(self, id_escritorio: str, id_canal_helena: str, telefone: str,
                                   nome: str | None = None) -> dict[str, Any]:
        """Destino escolhido no painel (sem atendimento aberto): envia pelo número e abre o atendimento."""
        canal = await self.canal(id_escritorio, id_canal_helena)
        if not canal.get("ativo"):
            raise regras.ErroAgenda("Este número está desligado na conta.")
        numero = normalizar_telefone(telefone)
        if not numero or len(numero) < 12:
            raise regras.ErroAgenda("Telefone inválido. Use DDD + número.")
        return {"id_canal_helena": canal["id"], "tipo_canal": canal["tipo"], "numero_canal": canal["numero"],
                "nome_canal": canal.get("nome"), "id_sessao_helena": None, "id_contato_helena": None,
                "telefone": numero, "nome_contato": (nome or "").strip()[:120] or None, "janela": None}

    # ---------------------------------------------------------------------------------------- agendar
    @staticmethod
    def _conferir_oficial(destino: dict[str, Any], conteudos: list[dict[str, Any]], quando: datetime | None = None) -> None:
        """Número oficial: mensagem comum só dentro da janela de 24 h (até ela fechar); fora dela, só modelo aprovado."""
        if destino["tipo_canal"] != "oficial" or all(c["tipo"] == "modelo_oficial" for c in conteudos):
            return
        if not destino.get("id_sessao_helena") or str(destino.get("janela") or "").upper() != "ACTIVE":
            raise regras.ErroAgenda("A janela de 24 h deste número oficial está fechada: só dá para agendar modelo aprovado.")
        fecha = destino.get("janela_ate")
        if fecha and quando and quando > fecha:
            raise regras.ErroAgenda(f"A janela de 24 h fecha {regras.data_legivel(fecha)}: depois disso só sai modelo "
                                    "aprovado. Escolha um horário antes ou use um modelo.")

    def _item(self, id_escritorio: str, destino: dict[str, Any], conteudo: dict[str, Any], quando: datetime,
              quem: str | None, origem: str, **extra: Any) -> dict[str, Any]:
        return {"id_escritorio": id_escritorio, **{k: destino.get(k) for k in (
            "id_canal_helena", "tipo_canal", "numero_canal", "id_sessao_helena", "id_contato_helena", "telefone",
            "nome_contato")}, **conteudo, "agendada_para": quando, "criado_por": quem, "origem": origem, **extra}

    async def agendar(self, escritorio: dict[str, Any], destino: dict[str, Any], bruto: dict[str, Any],
                      quando: datetime, *, quem: str | None, origem: str = "painel") -> dict[str, Any]:
        agora = regras.agora_utc()
        if quando < agora - timedelta(minutes=2):
            raise regras.ErroAgenda("Escolha um horário no futuro.")
        if quando > agora + timedelta(days=400):
            raise regras.ErroAgenda("No máximo um ano à frente.")
        conteudo = regras.preencher_modelo(regras.conteudo_limpo(bruto, destino["tipo_canal"]), destino.get("nome_contato"))
        self._conferir_oficial(destino, [conteudo], max(quando, agora))
        item = self._item(escritorio["id"], destino, conteudo, max(quando, agora), quem, origem)
        gravado = await self.repo.gravar([item])
        item["id"] = gravado["ids"][0]
        nota = await self._anotar(escritorio["id"], destino.get("id_sessao_helena"),
                                  regras.nota_avulsa(item, agora, escritorio.get("fuso")))
        await self.garantir_webhook(escritorio["id"])       # é por ele que a resposta do contato chega
        return {"ok": True, "item": _publico(item), "nota": nota}

    async def agendar_sequencia(self, escritorio: dict[str, Any], destino: dict[str, Any], id_sequencia: str, *,
                                inicio: datetime | None = None, primeira: datetime | None = None,
                                quem: str | None, origem: str = "painel") -> dict[str, Any]:
        """primeira (dono, 17/12): a 1ª mensagem sai nessa data e hora ("volta a falar comigo dia 20 de janeiro") e as
        outras seguem os mesmos intervalos da sequência contados a partir dela, dentro da janela."""
        sequencia = await self.repo.sequencia(escritorio["id"], id_sequencia)
        if not sequencia or not sequencia.get("ativa"):
            raise regras.ErroAgenda("Sequência não encontrada (ou arquivada).")
        if sequencia.get("id_canal_helena") and sequencia["id_canal_helena"] != destino["id_canal_helena"]:
            raise regras.ErroAgenda("Esta sequência é de outro número (os modelos aprovados são de cada número). "
                                    "Use uma sequência deste número.")
        if sequencia["tipo_canal"] != destino["tipo_canal"]:
            raise regras.ErroAgenda("Esta sequência é para número " + ("oficial" if sequencia["tipo_canal"] == "oficial"
                                    else "comum (não oficial)") + "; o contato está em outro tipo de número.")
        ativas = await self.repo.execucoes_ativas_do_contato(escritorio["id"], destino["telefone"], None, com_pausadas=True)
        # pelo id também: renomeada com o contato dentro, o nome guardado na execução é o antigo
        mesma = next((e for e in ativas if e.get("id_sequencia") == sequencia["id"]
                      or e["nome_sequencia"] == sequencia["nome"]), None)
        if mesma:
            raise regras.ErroAgenda(f"Este contato já está na sequência “{sequencia['nome']}”"
                                    + (" (pausada). Use Reativar sequência, ou tire o contato antes."
                                       if mesma.get("situacao") == "pausada" else ". Tire o contato dela antes."))
        passos = regras.passos_limpos(sequencia["passos"], sequencia["tipo_canal"])
        self._conferir_oficial(destino, passos)
        agora = regras.agora_utc()
        base = max(inicio or agora, agora)
        janela, nome_fuso = sequencia.get("janela") or {}, escritorio.get("fuso")
        if primeira is not None:
            primeira = primeira.astimezone(timezone.utc).replace(second=0, microsecond=0)
            if primeira < agora - timedelta(minutes=1):
                raise regras.ErroAgenda("A data da 1ª mensagem já passou. Escolha uma data futura.")
            # o começo "de mentira": a 1ª cai exatamente na data escolhida e o resto mantém os intervalos
            base = regras.somar(primeira.astimezone(regras.fuso(nome_fuso)), -int(passos[0].get("qtd") or 0),
                                str(passos[0].get("unidade") or "dia"))
        itens, anterior = [], None
        for i, passo in enumerate(passos, start=1):
            conteudo = regras.preencher_modelo({k: v for k, v in passo.items() if k not in ("qtd", "unidade")},
                                               destino.get("nome_contato"))
            if primeira is not None and i == 1:
                quando = primeira  # escolhida pela equipe: sai na hora marcada
            elif primeira is not None and str(passo.get("unidade") or "dia") == str(passos[0].get("unidade") or "dia"):
                quando = regras.ajustar_a_janela(regras.somar(
                    primeira.astimezone(regras.fuso(nome_fuso)), int(passo.get("qtd") or 0) - int(passos[0].get("qtd") or 0),
                    str(passo.get("unidade") or "dia")), janela, nome_fuso)
                if anterior is not None and quando <= anterior:
                    quando = regras.ajustar_a_janela(anterior + timedelta(minutes=1), janela, nome_fuso)
            else:
                quando = regras.horario_do_passo(base, passo, janela, nome_fuso)
                if anterior is not None and quando <= anterior:
                    quando = regras.ajustar_a_janela(anterior + timedelta(minutes=1), janela, nome_fuso)
            anterior = quando
            itens.append(self._item(escritorio["id"], destino, conteudo, quando, quem, origem, passo=i, total_passos=len(passos)))
        etiqueta = (sequencia.get("etiqueta") or "").strip() or None
        gravado = await self.repo.gravar(itens, {
            "id_escritorio": escritorio["id"], "id_sequencia": sequencia["id"], "nome_sequencia": sequencia["nome"],
            "id_canal_helena": destino["id_canal_helena"], "id_sessao_helena": destino.get("id_sessao_helena"),
            "id_contato_helena": destino.get("id_contato_helena"), "telefone": destino["telefone"],
            "nome_contato": destino.get("nome_contato"), "etiqueta": etiqueta,
            "parar_ao_responder": sequencia["parar_ao_responder"], "criado_por": quem})
        for item, id_item in zip(itens, gravado["ids"]):
            item["id"] = id_item
        id_execucao = gravado["id_execucao"]
        etiqueta_ok = None
        if etiqueta:
            etiqueta_ok = await self._por_etiqueta(escritorio["id"], id_execucao, destino, etiqueta)
        if sequencia["parar_ao_responder"]:
            await self.garantir_webhook(escritorio["id"])
        nota = await self._anotar(escritorio["id"], destino.get("id_sessao_helena"), regras.nota_sequencia(
            sequencia["nome"], itens, agora, etiqueta=etiqueta, parar_ao_responder=sequencia["parar_ao_responder"],
            nome_fuso=nome_fuso))
        return {"ok": True, "id_execucao": id_execucao, "itens": [_publico(i) for i in itens], "nota": nota,
                "etiqueta": etiqueta_ok}

    # ---------------------------------------------------------------------------------------- cancelar
    async def cancelar(self, id_escritorio: str, id_item: str, *, quem: str | None) -> dict[str, Any]:
        item = await self.repo.cancelar_item(id_escritorio, id_item, quem)
        if item is None:
            atual = await self.repo.item(id_escritorio, id_item)
            if atual is None:
                raise regras.ErroAgenda("Mensagem não encontrada.")
            explicacao = {"enviando": "Essa mensagem está sendo enviada agora.",
                          "cancelada": "Essa mensagem já estava cancelada."}.get(atual["situacao"],
                                                                                 "Essa mensagem já saiu (ou falhou).")
            return {"ok": False, "erro": explicacao, "situacao": atual["situacao"]}
        escritorio = await self.repo.escritorio(id_escritorio) or {}
        nota = await self._anotar(id_escritorio, item.get("id_sessao_helena"),
                                  regras.nota_cancelamento(item, quem=quem, nome_fuso=escritorio.get("fuso")))
        # o último passo aberto de uma sequência cancelado à mão: o motor fecha a execução na próxima rodada
        return {"ok": True, "nota": nota}

    async def cancelar_execucao(self, id_escritorio: str, id_execucao: str, *, quem: str | None) -> dict[str, Any]:
        execucao, canceladas = await self.repo.encerrar_execucao(id_escritorio, id_execucao, "cancelada",
                                                                 f"cancelada por {quem}" if quem else "cancelada", quem)
        if execucao is None:
            return {"ok": False, "erro": "Esta sequência já tinha terminado."}
        await self._depois_de_encerrar(execucao, "cancelada", canceladas, quem)
        return {"ok": True, "canceladas": canceladas}

    async def _depois_de_encerrar(self, execucao: dict[str, Any], situacao: str, canceladas: int,
                                  quem: str | None = None) -> None:
        id_escritorio = execucao["id_escritorio"]
        if execucao.get("etiqueta") and execucao.get("etiqueta_posta") and execucao.get("id_contato_helena") \
                and not await self.repo.etiqueta_em_uso(id_escritorio, execucao["telefone"], execucao["etiqueta"]):
            try:
                await (await self.helena(id_escritorio)).etiquetar(execucao["id_contato_helena"], [execucao["etiqueta"]],
                                                                   remover=True)
                await self.repo.marcar_etiqueta_posta(execucao["id"], False)
            except (ErroHelenaApi, ErroAcesso) as erro:
                log.warning("agendador: não tirou a etiqueta da execução %s: %s", execucao["id"], erro)
        await self._anotar(id_escritorio, execucao.get("id_sessao_helena"),
                           regras.nota_fim_da_sequencia(execucao["nome_sequencia"], situacao, canceladas=canceladas, quem=quem))

    async def fechar_execucoes_terminadas(self) -> int:
        fechadas = 0
        try:
            await self.repo.pausar_orfas()
        except Exception:  # noqa: BLE001
            log.exception("agendador: não conferiu execuções com passo guardado")
        for linha in await self.repo.execucoes_que_terminaram():
            situacao = ("com_falha" if linha.get("com_falha") else "concluida") if linha.get("alguma_saiu", True) else "cancelada"
            execucao, _ = await self.repo.encerrar_execucao(linha["id_escritorio"], linha["id"], situacao)
            if execucao is not None:
                fechadas += 1
                await self._depois_de_encerrar(execucao, situacao, int(linha.get("canceladas") or 0))
        return fechadas

    # ---------------------------------------------------------------------------------------- o lead respondeu
    async def receber_webhook(self, id_escritorio: str, corpo: dict[str, Any]) -> dict[str, Any]:
        """Webhook próprio do agendador: o contato respondeu (para a sequência) ou o status de entrega mudou.
        Não grava lead, mensagem nem turno: o pipeline da IA não é tocado (canal sem IA continua ignorado lá)."""
        evento = ler_webhook(corpo if isinstance(corpo, dict) else {})
        escritorio = await self.repo.escritorio(id_escritorio)
        if not escritorio:
            return {"feito": "ignorado", "motivo": "escritorio"}
        if escritorio.get("situacao") == "encerrado":
            return {"feito": "ignorado", "motivo": "conta_desabilitada"}
        if evento.id_conta and escritorio.get("id_conta_helena") and str(evento.id_conta) != escritorio["id_conta_helena"]:
            return {"feito": "ignorado", "motivo": "outra_conta"}
        if evento.classe == "status" and evento.id_externo:
            conteudo = (corpo.get("content") or {}) if isinstance(corpo, dict) else {}
            status = conteudo.get("status") or (conteudo.get("details") or {}).get("status")
            motivo = conteudo.get("failureReason") or (conteudo.get("details") or {}).get("failureReason")
            mudou = await self.repo.atualizar_entrega(id_escritorio, str(evento.id_externo), str(status or ""), motivo)
            return {"feito": "status" if mudou else "ignorado", "motivo": str(status or "")}
        if evento.classe != "lead" or evento.ruido in RUIDO_QUE_NAO_E_RESPOSTA:
            return {"feito": "ignorado", "motivo": evento.classe if evento.classe != "lead" else evento.ruido}
        quando = evento.enviada_em or regras.agora_utc()
        telefone = evento.numero_lead
        id_contato = id_contato_do_webhook((corpo.get("content") or {}) if isinstance(corpo, dict) else {})
        if telefone:
            await self.repo.marcar_respondeu(id_escritorio, telefone, quando)
        paradas = 0
        for execucao in await self.repo.execucoes_ativas_do_contato(id_escritorio, telefone, id_contato):
            # dono, 18/12: só conta resposta depois que uma mensagem da sequência saiu. O "ok, obrigado" logo depois de
            # agendar ("fala comigo dia 4") não pausa: a sequência ainda nem começou a falar.
            marco = execucao.get("marco_resposta")
            if not execucao["parar_ao_responder"] or marco is None or quando <= marco:
                continue
            if await self.parar_por_resposta(id_escritorio, execucao["id"], evento.id_sessao, quando=quando):
                paradas += 1
        return {"feito": "resposta", "paradas": paradas}

    async def parar_por_resposta(self, id_escritorio: str, id_execucao: str, id_sessao: str | None = None, *,
                                 quando: datetime | None = None) -> bool:
        """O contato respondeu: a sequência PAUSA (dono, 17/12), não cancela. O que falta fica guardado e a equipe
        continua de onde parou. A etiqueta fica (o contato segue na sequência) e a nota avisa como retomar."""
        pausada, guardadas = await self.repo.pausar_execucao(id_escritorio, id_execucao, "o contato respondeu",
                                                             respondeu_em=quando or regras.agora_utc())
        if pausada is None:
            return False
        await self._anotar(id_escritorio, pausada.get("id_sessao_helena") or id_sessao,
                           regras.nota_pausa(pausada["nome_sequencia"], guardadas, respondeu=True))
        return True

    async def pausar_execucao(self, id_escritorio: str, id_execucao: str, *, quem: str | None) -> dict[str, Any]:
        pausada, guardadas = await self.repo.pausar_execucao(id_escritorio, id_execucao,
                                                             f"pausada por {quem}" if quem else "pausada", quem)
        if pausada is None:
            return {"ok": False, "erro": "Esta sequência não está rodando."}
        await self._anotar(id_escritorio, pausada.get("id_sessao_helena"),
                           regras.nota_pausa(pausada["nome_sequencia"], guardadas, respondeu=False, quem=quem))
        return {"ok": True, "guardadas": guardadas}

    async def continuar_execucao(self, id_escritorio: str, id_execucao: str, *, quem: str | None) -> dict[str, Any]:
        """Retoma a pausada de onde parou: a próxima mensagem sai no mesmo intervalo que teria depois da última que
        saiu, contado de agora, e as seguintes mantêm os intervalos (sempre dentro da janela da sequência)."""
        agora = regras.agora_utc()
        execucao, itens = await self.repo.continuar_execucao(id_escritorio, id_execucao, agora, regras.ajustar_a_janela)
        if execucao is None:
            return {"ok": False, "erro": "Esta sequência não está pausada."}
        if not itens:      # nada guardado: o motor fecha como concluída na próxima rodada
            return {"ok": True, "itens": 0, "proxima": None}
        await self._anotar(id_escritorio, execucao.get("id_sessao_helena"),
                           regras.nota_continuacao(execucao["nome_sequencia"], itens, agora, quem=quem,
                                                   nome_fuso=execucao.get("fuso")))
        return {"ok": True, "itens": len(itens), "proxima": itens[0]["agendada_para"].isoformat()}

    async def garantir_webhook(self, id_escritorio: str, *, forcar: bool = False) -> dict[str, Any] | None:
        """A assinatura do agendador na conta (MESSAGE_RECEIVED + MESSAGE_UPDATED). Conferida no máximo a cada 6 h."""
        agora = time.monotonic()
        if not forcar and agora - self._webhook_ok.get(id_escritorio, -1e9) < WEBHOOK_CONFERIDO_S:
            return None
        url = url_do_webhook(id_escritorio)
        if not url:
            log.warning("agendador: sem AGENTESIA_AGENDADOR_URL_PUBLICA ou AGENTESIA_WEBHOOK_SEGREDO: "
                        "parar ao responder não funciona")
            return None
        try:
            feito = await (await self.helena(id_escritorio)).garantir_assinatura(url, nome=NOME_DO_WEBHOOK,
                                                                                eventos=EVENTOS_DO_WEBHOOK)
        except Exception as erro:  # noqa: BLE001 (a mensagem já está gravada: um erro aqui faria a pessoa agendar em dobro)
            log.warning("agendador: não assinou o webhook de %s: %s", id_escritorio, erro)
            return None
        self._webhook_ok[id_escritorio] = agora
        return feito

    # ---------------------------------------------------------------------------------------- arquivo
    async def guardar_arquivo(self, id_escritorio: str, nome: str, mime: str, bruto: bytes) -> dict[str, Any]:
        """Sobe o anexo e o guarda na Biblioteca de Mídia do escritório (pasta "Mensagens agendadas", conta no espaço
        dele). Áudio vira Ogg/Opus (chega como mensagem de voz); vídeo fora de MP4 vira MP4."""
        from app import armazenamento
        if not bruto:
            raise regras.ErroAgenda("Arquivo vazio.")
        if len(bruto) > LIMITE_ENTRADA:
            raise regras.ErroAgenda("Arquivo grande demais (máximo 16 MB).")
        nome = os.path.basename(nome or "arquivo")[:120] or "arquivo"
        tipo = tipo_do_arquivo(mime, nome)
        extensao = os.path.splitext(nome)[1].lower().lstrip(".")
        try:
            if tipo == "audio" and extensao not in ("mp3", "m4a") and not (extensao == "ogg" and "opus" in (mime or "")):
                bruto, mime, extensao = await _para_ogg(bruto, extensao), "audio/ogg", "ogg"
            elif tipo == "video" and extensao not in ("mp4",):
                from app.midia.conversao import para_mp4
                bruto, mime, extensao = await para_mp4(bruto, f".{extensao or 'webm'}"), "video/mp4", "mp4"
        except Exception as erro:  # noqa: BLE001
            raise regras.ErroAgenda(f"Não consegui converter o arquivo: {erro}") from erro
        if len(bruto) > LIMITE_ARQUIVO:
            raise regras.ErroAgenda("Arquivo grande demais (máximo 16 MB).")
        if await self.repo.uso_da_biblioteca(id_escritorio) + len(bruto) > COTA_BIBLIOTECA:
            raise regras.ErroAgenda("O espaço da Biblioteca de Mídia (200 MB) acabou. Apague arquivos antigos em "
                                    "Ferramentas › Biblioteca de Mídia, ou escolha um arquivo que já está lá.")
        base = os.path.splitext(nome)[0][:80] or "arquivo"
        caminho = f"{id_escritorio}/{tipo}/{uuid.uuid4().hex}-{_seguro(base)}.{extensao or 'bin'}"
        try:
            destino = armazenamento.do_ambiente()
            url = await destino.enviar(caminho, bruto, mime or "application/octet-stream")
        except armazenamento.ErroArmazenamento as erro:
            raise regras.ErroAgenda(str(erro)) from erro
        try:
            id_midia = await self.repo.guardar_na_biblioteca(
                id_escritorio, nome=base, tipo=tipo, url=url, caminho=caminho, mime=mime or "application/octet-stream",
                tamanho=len(bruto), pasta=PASTA_DA_BIBLIOTECA)
        except Exception:
            try:                                         # sem a linha, o arquivo ficaria órfão no bucket
                await destino.apagar(caminho)
            except armazenamento.ErroArmazenamento:
                pass
            raise
        return {"midia_url": url, "midia_nome": f"{base}.{extensao}" if extensao else base, "tipo": tipo,
                "tamanho": len(bruto), "id_midia": id_midia}

    # ---------------------------------------------------------------------------------------- auxiliares
    async def _anotar(self, id_escritorio: str, id_sessao: str | None, texto: str) -> bool:
        if not id_sessao:
            return False
        try:
            await (await self.helena(id_escritorio)).nota(id_sessao, texto)
            return True
        except (ErroHelenaApi, ErroAcesso) as erro:
            log.warning("agendador: nota não entrou no atendimento %s: %s", id_sessao, erro)
            return False

    async def _por_etiqueta(self, id_escritorio: str, id_execucao: str, destino: dict[str, Any], etiqueta: str) -> bool:
        try:
            helena = await self.helena(id_escritorio)
            id_contato = destino.get("id_contato_helena")
            if id_contato:
                await helena.etiquetar(id_contato, [etiqueta])
            else:
                id_contato = await helena.contato_com_etiqueta(telefone=destino["telefone"], nome=destino.get("nome_contato"),
                                                               etiquetas=[etiqueta])
            await self.repo.marcar_etiqueta_posta(id_execucao, True, id_contato)
            return True
        except (ErroHelenaApi, ErroAcesso) as erro:
            log.warning("agendador: não pôs a etiqueta na execução %s: %s", id_execucao, erro)
            return False


def _seguro(texto: str) -> str:
    import re
    import unicodedata
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_-]+", "-", texto).strip("-")[:60] or "arquivo"


async def _para_ogg(bruto: bytes, extensao: str) -> bytes:
    from app.midia.conversao import para_ogg
    if extensao == "webm":
        from app.midia.webm_para_ogg import ErroConversao, webm_para_ogg
        try:
            return webm_para_ogg(bruto)
        except ErroConversao:
            pass
    return await para_ogg(bruto, f".{extensao or 'wav'}")


def _publico(item: dict[str, Any]) -> dict[str, Any]:
    """O item como a tela recebe (datas em ISO, sem campos internos)."""
    saida = {k: v for k, v in item.items() if k not in ("envio_iniciado_em", "id_escritorio")}
    for chave, valor in list(saida.items()):
        if isinstance(valor, datetime):
            saida[chave] = valor.isoformat()
    saida["resumo"] = regras.resumo_do_conteudo(item)
    if "situacao" in item:
        saida["motivo_legivel"] = regras.motivo_legivel(item)
    return saida


publico = _publico
