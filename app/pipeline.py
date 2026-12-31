"""Pipeline do atendimento: do webhook até a mensagem enviada.

1. Recepção: classifica, descarta repetido, acha ou cria o lead, grava a mensagem.
2. Espera: junta as mensagens seguidas do lead (o relógio reinicia a cada mensagem).
3. Turno: confere se a IA pode atender, chama o cérebro, confere de novo, envia e grava.

Uma resposta por vez por lead. Se chegar mensagem nova enquanto a IA pensa, a
resposta é descartada e o turno roda de novo com tudo.
"""

from __future__ import annotations

import asyncio
import difflib
import logging
import os
import re
import time
import unicodedata
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

from app.banco.tipos import MOTIVO_ARQUIVADO, Agente, Canal, Escritorio, Lead, Repositorio
from app.canal import filtro
from app.canal.helena import ClienteHelena, ErroHelena, Evento, _encaminhada, ler_webhook, normalizar_telefone
from app import ajustes, automacoes
from app.followup import regras as followup_regras
from app import ia_controle
from app import tempos
from app import consumo
from app import memoria
from app import midia as midias
from app import responder_de_novo
from app.cerebro import formatador, triagem_bpc
from app.cerebro import turno as cerebro
from app.cerebro import produto as produtos
from app.config import Configuracao
from app.modelo import ErroModelo, Modelo
from app.gestao.leads_de_teste import e_numero_da_lawchat

log = logging.getLogger("agentesia")


def detalhe_do_erro(erro: BaseException) -> dict[str, Any]:
    """O que a tela Execuções precisa para classificar um erro (timeout, 5xx, banco): tipo, módulo, mensagem curta,
    a linha do nosso código onde estourou e o status HTTP quando houver (vai no detalhe do evento 'erro_no_turno')."""
    import traceback
    quadro = next((q for q in reversed(traceback.extract_tb(erro.__traceback__))
                   if "/app/" in q.filename.replace("\\", "/")), None)
    arquivo = quadro.filename.replace("\\", "/").split("/app/")[-1] if quadro else ""
    onde = f"{arquivo}:{quadro.lineno} ({quadro.name})" if quadro else None
    status = getattr(erro, "status_code", None) or getattr(erro, "status", None)
    if status is None and (resposta := getattr(erro, "response", None)) is not None:
        status = getattr(resposta, "status_code", None)
    return {"tipo": type(erro).__name__, "modulo": type(erro).__module__, "mensagem": str(erro)[:300], "onde": onde,
            "status": status if isinstance(status, int) else None}


# Só cortesia, sem nada do caso: não muda a resposta que a IA já escreveu. "Sim", "não", número, pergunta com palavras e
# mídia ficam de fora (podem responder o que a IA perguntou ou trazer fato novo).
# (escritório, número) -> quando o "número que não está na conta" foi registrado pela última vez
_NUMERO_DESCONHECIDO: dict[tuple[str, str], float] = {}

_CORTESIA = re.compile(
    r"(?:ok+|okay|blz|beleza|ta|ta bom|ta certo|certo|entendi|entendido|combinado|show|perfeito|otimo|"
    r"obrigad[oa]s?|obg|brigad[oa]|muito obrigad[oa]|valeu|vlw|grat[oa]|gratidao|amem|deus abencoe|"
    r"aguardo|fico no aguardo|no aguardo|aguardando|kk+|rs+|hum+|hm+|ah|ate mais|bom dia|boa tarde|boa noite|"
    r"oi+|ola|opa|fala)")
_SEPARADOR = re.compile(r"[\s,.!?;:\-–—~*_()]+")


# Contato salvo pela equipe como cliente ("cliente HERNANI ... - AUXILIO ACIDENTE", "Cliente - Maria", "CLIENTE: João").
_NOME_DE_CLIENTE = re.compile(r"^\W*clientes?\b", re.I)


def contato_salvo_como_cliente(nome: str | None) -> bool:
    return bool(nome and _NOME_DE_CLIENTE.search(nome.strip()))


def so_cortesia(mensagens: list[Any]) -> bool:
    """Todas as mensagens são texto de cortesia ("ok", "obrigado", "👍", "Deus abençoe", "??")?"""
    if not mensagens:
        return False
    for m in mensagens:
        if getattr(m, "tipo", "texto") not in ("texto", None) or getattr(m, "url_midia", None):
            return False
        bruto = str(getattr(m, "texto", "") or "").strip().lower()
        if not bruto or len(bruto) > 40:
            return False
        normal = unicodedata.normalize("NFKD", bruto).encode("ascii", "ignore").decode()
        partes = [p for p in _SEPARADOR.split(normal) if p]
        juntas = " ".join(partes)
        if not partes:                       # só emoji ou pontuação ("👍", "??", "🙏🙏")
            continue
        if _CORTESIA.fullmatch(juntas) or all(_CORTESIA.fullmatch(p) for p in partes):
            continue
        return False
    return True


_GENERICAS_DO_ENDERECO = {"rua", "r", "avenida", "av", "travessa", "tv", "alameda", "praca", "estrada", "rodovia", "de",
                          "da", "do", "das", "dos", "e", "sao", "santa", "santo", "conselheiro", "doutor", "dr", "professor"}


def _palavras_do_endereco(texto: Any) -> set[str]:
    """Palavras que identificam a rua (sem tipo, preposição nem título), sem acento e em minúsculas."""
    base = "".join(c for c in unicodedata.normalize("NFKD", str(texto or "").lower()) if not unicodedata.combining(c))
    return {p for p in re.findall(r"[a-z]{3,}", base) if p not in _GENERICAS_DO_ENDERECO}


def cidades_diferentes(do_lead: Any, do_cep: Any, uf_do_cep: str | None = None) -> bool:
    """A cidade que o lead escreveu e a do CEP são outras? "BH", "Rio" e "Belo Horizonte/MG" não contam como diferença.
    Na dúvida (erro de digitação, abreviação, apelido, região do DF) não conta: a pergunta só sai quando é outra cidade."""
    if (uf_do_cep or "").strip().upper() == "DF":
        return False                                     # Ceilândia, Taguatinga...: o CEP é de Brasília e está certo
    def palavras(texto: Any) -> list[str]:
        base = "".join(c for c in unicodedata.normalize("NFKD", str(texto or "").lower()) if not unicodedata.combining(c))
        base = re.sub(r"\s*[/,(-]\s*[a-z]{2}\s*\)?\s*$", "", base.strip())         # a UF no fim
        return [p for p in re.findall(r"[a-z]+", base) if p not in ("de", "da", "do", "das", "dos", "d", "e")]

    lead, cep = palavras(do_lead), palavras(do_cep)
    if not lead or not cep or set(lead) <= set(cep) or set(cep) <= set(lead):
        return False
    if "".join(lead) in ("".join(p[0] for p in cep), "".join(cep)):
        return False

    def parecidas(a: str, b: str) -> bool:
        return a.startswith(b) or b.startswith(a) or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8
    if len(lead) == len(cep) and all(map(parecidas, lead, cep)):
        return False                                     # "Contajem", "S. Paulo", "Belo Orizonte"
    if len(lead) == len(cep) == 1 and lead[0][:5] == cep[0][:5]:
        return False                                     # "Floripa"
    return difflib.SequenceMatcher(None, "".join(lead), "".join(cep)).ratio() < 0.88


def agora() -> datetime:
    return datetime.now(timezone.utc)


def _inteiro_do_env(nome: str, padrao: int) -> int:
    try:
        return max(1, int(os.environ.get(nome, padrao)))
    except ValueError:
        return padrao


def turnos_simultaneos() -> int:
    """AGENTESIA_TURNOS_SIMULTANEOS (padrão 5): turnos rodando ao mesmo tempo neste processo; os outros esperam a vez."""
    return _inteiro_do_env("AGENTESIA_TURNOS_SIMULTANEOS", 5)


def consultas_paralelas() -> int:
    """AGENTESIA_TURNO_CONSULTAS_PARALELAS (padrão 3): idas ao banco em paralelo dentro de um turno."""
    return _inteiro_do_env("AGENTESIA_TURNO_CONSULTAS_PARALELAS", 3)


async def _em_paralelo(*aguardaveis: Any, limite: int | None = None, return_exceptions: bool = False) -> list[Any]:
    """asyncio.gather com no máximo `limite` (consultas_paralelas()) rodando ao mesmo tempo: um turno não ocupa
    9 conexões do pool de uma vez. A ordem dos resultados é a dos aguardáveis."""
    vagas = asyncio.Semaphore(limite or consultas_paralelas())

    async def na_vez(aguardavel: Any) -> Any:
        async with vagas:
            return await aguardavel
    return list(await asyncio.gather(*(na_vez(a) for a in aguardaveis), return_exceptions=return_exceptions))


class ModeloQueAnota:
    """Embrulho do modelo que anota cada chamada de IA (com sucesso ou com erro) numa lista própria, que sobrevive ao
    cancelamento do turno (teto AGENTESIA_TETO_TURNO_S). O resto passa direto para o modelo de verdade."""

    def __init__(self, modelo: Any) -> None:
        self._modelo = modelo
        self.chamadas: list[Any] = []

    async def gerar(self, **pedido: Any) -> Any:
        try:
            resultado = await self._modelo.gerar(**pedido)
        except BaseException as erro:
            self.chamadas.extend(getattr(erro, "chamadas", None) or [])
            raise
        self.chamadas.extend(getattr(resultado, "chamadas", None) or [])
        return resultado

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._modelo, nome)


def _sem_eco_importado(historico: list[Any] | None) -> list[Any]:
    """Migração do n8n (11/12): a mesma fala da IA antiga chegou duas vezes, pelo webhook (autor 'automacao') e pela
    carga (autor 'ia'), com segundos de diferença. A IA via cada pergunta em dobro. Fica a da carga."""
    if not historico:
        return historico or []
    da_ia = [(m.enviada_em, (m.para_a_ia() or "").strip()) for m in historico if getattr(m, "autor", "") == "ia"]
    saida = []
    for m in historico:
        if getattr(m, "autor", "") == "automacao" and m.enviada_em and (texto := (m.para_a_ia() or "").strip()) and any(
                t == texto and quando and abs((quando - m.enviada_em).total_seconds()) <= 180 for quando, t in da_ia):
            continue
        saida.append(m)
    return saida


class Atendimento:
    def __init__(self, repo: Repositorio, modelo: Modelo, config: Configuracao,
                 helena: ClienteHelena | None = None, digitar: bool = True, visao: Any | None = None,
                 http_midia: Any | None = None, vetorizador: Any | None = None) -> None:
        self.vetorizador = vetorizador               # vetores da base de conhecimento (None = só busca por palavras)
        from app.vetores import CacheDeConsultas
        self._cache_consultas = CacheDeConsultas()           # vetores das consultas à base (LRU, 1 hora)
        self.digitar = digitar                       # pausa entre as partes, como quem digita
        self.visao = visao                           # descreve imagem e transcreve áudio (None = não faz)
        self._http_midia = http_midia                # cliente HTTP para baixar arquivos do lead
        self._midias: dict[str, set[asyncio.Task[None]]] = {}   # leituras de arquivo em andamento, por lead
        self.repo = repo
        self.modelo = modelo
        self.config = config
        self.helena = helena
        self._esperas: dict[str, asyncio.Task[None]] = {}   # uma tarefa por lead
        self._prazos: dict[str, float] = {}                  # quando a espera de cada lead vence
        self._ultimo_audio: dict[str, float] = {}           # hora (relógio do loop) do último áudio de cada lead
        self._travas: dict[str, asyncio.Lock] = {}
        self._rajada = filtro.ControleDeRajada()
        self._consumo = consumo.ControleDeConsumo()
        self._avisos_de_consumo: set[str] = set()          # faixas já avisadas neste processo
        self._descartes: dict[str, int] = {}               # turnos descartados seguidos por mensagem nova, por lead
        self._falhas_ia: dict[str, int] = {}               # falhas passageiras da IA seguidas, por lead
        self._passageiros: dict[str, int] = {}             # turnos quebrados por erro passageiro do banco, por lead
        self._prazos_gravados: dict[str, datetime] = {}    # último responder_apos que este processo gravou, por lead
        self._fundo: set[asyncio.Task[None]] = set()       # notas e extras em segundo plano (não atrasam o lead)
        self._reservados: set[str] = set()                 # leads com reserva deste processo (soltas ao desligar)
        self._preparo_do_envio: dict[str, tuple[Any, float | None]] = {}   # por turno: (canal, token), resposta pronta
        # Por turno: as mensagens do lead já vistas na última conferência (só as que chegarem depois param o envio).
        # Turno fora da lista (sem descarte possível, laboratório, testes) nunca é parado por mensagem nova.
        self._vistas_na_conferencia: dict[str, set[Any]] = {}
        self._nota_antes_do_envio: dict[str, tuple[str, str]] = {}          # por turno: (chave, texto) da nota de início
        # Turnos ao mesmo tempo neste processo (AGENTESIA_TURNOS_SIMULTANEOS, padrão 5): cada turno abre várias idas ao
        # banco em paralelo; sem teto, uma rajada de leads esgotava o pool e todo mundo esperava conexão.
        self._turnos_simultaneos = asyncio.Semaphore(turnos_simultaneos())
        # Novas tentativas depois de falha passageira da IA. Com o modelo falso (testes e demonstração), a falha é
        # roteiro que acabou: não repete.
        from app.modelo import ModeloFalso
        falso = getattr(config, "modelo_falso", False) or isinstance(modelo, ModeloFalso)
        self.esperas_nova_tentativa_ia: tuple[float, ...] = () if falso else self.ESPERAS_NOVA_TENTATIVA_S

    # ------------------------------------------------------------------ recepção
    async def receber(self, corpo: dict[str, Any], id_escritorio_esperado: str | None = None) -> dict[str, Any]:
        """Trata um webhook. Rápido: o turno roda depois, em segundo plano.

        id_escritorio_esperado vem da URL do webhook de cada escritório: a conta da mensagem tem de ser dele.
        """
        # Relógio da espera: conta da CHEGADA do webhook. Antes contava do fim da recepção (≈17 idas ao banco depois),
        # e o lead esperava o delay + o tempo da recepção.
        chegada = (asyncio.get_running_loop().time(), agora())
        evento = ler_webhook(corpo)
        if evento.classe == "rastreio" and not (evento.origem and evento.numero_lead):
            return {"feito": "ignorado", "motivo": "rastreio_sem_dados"}
        if evento.classe == "status":
            return await self._status_de_envio(evento, id_escritorio_esperado)
        if evento.classe == "ignorar":
            return {"feito": "ignorado", "motivo": evento.motivo or evento.classe}
        if motivo := filtro.antes_do_banco(evento):
            return {"feito": "ignorado", "motivo": motivo}

        escritorio = await self.repo.escritorio_por_conta(evento.id_conta or "")
        if id_escritorio_esperado and (not escritorio or escritorio.id != id_escritorio_esperado):
            log.warning("webhook do escritório %s trouxe outra conta", id_escritorio_esperado)
            return {"feito": "ignorado", "motivo": "conta_de_outro_escritorio"}
        nova = await self.repo.registrar_recebido(
            origem="helena", id_externo=evento.id_externo, tipo=evento.classe,
            payload=corpo, id_escritorio=escritorio.id if escritorio else None,
        )
        if not nova:
            return {"feito": "ignorado", "motivo": "repetido"}
        if not escritorio:
            return {"feito": "ignorado", "motivo": "conta_nao_cadastrada"}
        try:
            return await self._receber_do_escritorio(escritorio, evento, chegada)
        except Exception:
            # Banco caiu no meio (pool, timeout, reinício): desfaz a marca de recebido e devolve o erro (HTTP 500), para o
            # reenvio da Helena valer. Sem isso a mensagem do lead sumia de vez: o reenvio caía em 'repetido'.
            log.exception("falha ao receber o webhook %s; a marca de recebido foi desfeita", evento.id_externo)
            try:
                await self.repo.esquecer_recebido(origem="helena", id_externo=evento.id_externo, tipo=evento.classe)
            except Exception:
                log.exception("falha ao desfazer a marca de recebido do webhook %s", evento.id_externo)
            raise

    async def _status_de_envio(self, evento: Evento, id_escritorio_esperado: str | None) -> dict[str, Any]:
        """MESSAGE_UPDATED (e outros MESSAGE_*): só FAILED interessa. A mensagem da IA vira 'falhou', com evento
        envio_falhou e nota no chat. Idempotente pela situação (a Helena repete eventos). Entregue/lida: nada no banco."""
        conteudo = (evento.bruto or {}).get("content") or {}
        status = str(conteudo.get("status") or "").upper()
        if status != "FAILED" or not evento.id_externo:
            return {"feito": "ignorado", "motivo": evento.motivo or "status"}
        escritorio = await self.repo.escritorio_por_conta(str(conteudo.get("companyId") or ""))
        if not escritorio and id_escritorio_esperado:
            escritorio = await self.repo.escritorio(id_escritorio_esperado)
        if not escritorio or (id_escritorio_esperado and escritorio.id != id_escritorio_esperado):
            return {"feito": "ignorado", "motivo": "status_sem_escritorio"}
        motivo = str(conteudo.get("failureReason") or (conteudo.get("details") or {}).get("failureReason")
                     or "falha na entrega")[:300]
        linha = await self.repo.marcar_envio_falhou(id_escritorio=escritorio.id, id_externo=str(evento.id_externo),
                                                    erro=f"Helena: {motivo}")
        if not linha:
            return {"feito": "ignorado", "motivo": "status_ja_registrado"}
        id_lead = str(linha.get("id_lead") or "") or None
        if id_lead and (pool := getattr(self.repo, "_pool", None)) is not None:
            from app import sem_whatsapp
            if motivo == "falha na entrega":                 # o aviso da Helena vem sem o motivo: pergunta a ela
                motivo = await sem_whatsapp.motivo_da_falha(self, escritorio, str(evento.id_externo)) or motivo
            if sem_whatsapp.sem_whatsapp(motivo) and await sem_whatsapp.encerrar(
                    pool, escritorio.id, id_lead, linha.get("id_turno"), motivo):
                return {"feito": "status", "motivo": sem_whatsapp.MOTIVO, "id_lead": id_lead}
        if (repetir := getattr(self.repo, "repetir_midia", None)) and await repetir(escritorio.id, linha):
            return {"feito": "status", "motivo": "midia_reenviada", "id_lead": id_lead}    # falhou de novo: aí avisa
        await self.repo.gravar_eventos(id_escritorio=escritorio.id, id_lead=id_lead, id_turno=linha.get("id_turno"), eventos=[{
            "tipo": "envio_falhou", "gravidade": "erro", "responsavel": "provedor",
            "descricao": f"O WhatsApp não entregou uma parte da resposta da IA ({motivo}).",
            "detalhe": {"id_externo": evento.id_externo, "trecho": (linha.get("texto") or linha.get("url_midia") or "")[:200]}}])
        lead = await self.repo.lead(id_lead) if id_lead else None
        if lead:
            await self._nota_de_problema(escritorio, lead, "envio_falhou", motivo, inteiro=True)
        return {"feito": "status", "motivo": "envio_falhou", "id_lead": id_lead}

    async def _receber_do_escritorio(self, escritorio: Escritorio, evento: Evento,
                                     chegada: tuple[float, datetime] | None = None) -> dict[str, Any]:
        canal = await self.repo.canal_por_numero(escritorio.id, evento.numero_canal or "")
        if not canal:
            # 20/12: um registro por número por dia, com o número (antes era um por mensagem: 660 em 4 dias num escritório
            # só, sem dizer qual número).
            chave = (str(escritorio.id), evento.numero_canal or "")
            relogio = time.monotonic()
            if relogio - _NUMERO_DESCONHECIDO.get(chave, -86400.0) >= 86400.0:
                if len(_NUMERO_DESCONHECIDO) >= 500:
                    _NUMERO_DESCONHECIDO.clear()
                _NUMERO_DESCONHECIDO[chave] = relogio
                await self._evento(escritorio.id, None, None, "canal_nao_cadastrado", "aviso", "cadastro",
                                   f"Mensagem no número {evento.numero_canal or 'sem identificação'}, que não está nos números da conta.")
            return {"feito": "ignorado", "motivo": "canal_nao_cadastrado"}
        if evento.classe == "api" and evento.id_externo and not evento.origem \
                and await self.repo.mensagem_e_da_ia(escritorio.id, evento.id_externo):
            # Eco (MESSAGE_SENT) de uma parte que a IA já gravou com o id: nada a fazer, nem achar/criar o lead (antes
            # gastava ~4 idas ao banco por parte enviada).
            return {"feito": "ignorado", "motivo": "eco_da_ia"}
        agente = await self.repo.agente_do_canal(canal.id)
        if agente is None:
            # Dono, 14/12: número sem IA é atendimento só da equipe e fica fora de tudo: nada de lead, mensagem, turno,
            # nota, token nem número no dash. Antes o lead e cada mensagem eram gravados (253 turnos "canal_sem_agente"
            # num dia, contados no funil).
            return {"feito": "ignorado", "motivo": "canal_sem_agente"}
        if evento.numero_lead and not filtro.ddi_aceito(evento.numero_lead, escritorio.config,
                                                         agente.config if agente else None):
            evento.numero_lead = None                    # DDI fora da lista do escritório: não vira lead com número estranho
        if not evento.numero_lead:
            # Sem número (privacidade '@lid' ou número inválido): o lead já ligado a esta sessão segue o fluxo normal.
            lead_da_sessao = await self._lead_da_sessao(escritorio, canal, evento) \
                or await self._lead_do_contato(escritorio, canal, evento)
            if lead_da_sessao is None:
                return await self._sem_numero(escritorio, canal, agente, evento)
            lead = lead_da_sessao
            evento.numero_lead = lead.telefone           # o número que o lead já tinha (filtro, rajada e bloqueio)
        else:
            lead = await self.repo.achar_ou_criar_lead(
                escritorio=escritorio, canal=canal, agente=agente,
                telefone=evento.numero_lead, id_sessao=evento.id_sessao, nome=evento.nome_contato,
            )
        if lead.motivo_estado == MOTIVO_ARQUIVADO and evento.classe in ("lead", "rastreio") and agente is not None \
                and normalizar_telefone(lead.telefone or "") in self._numeros_de_teste(escritorio, agente):
            # 13/12 (o dono ativou a Lorena em teste, mandou "Olá" e ela ficou calada): o número de teste já tinha
            # conversado com os agentes antigos deste número e estava arquivado na troca de produto (a IA não responde
            # arquivado). Número de teste não fica preso nisso: recomeça do zero num lead novo, com o agente de agora.
            # O arquivado continua guardado; cliente de verdade segue arquivado (decisão do dono, 29/11).
            lead = await self.repo.achar_ou_criar_lead(
                escritorio=escritorio, canal=canal, agente=agente, telefone=lead.telefone,
                id_sessao=evento.id_sessao, nome=evento.nome_contato, numero_de_teste=True)
        if evento.origem:
            await self._gravar_origem(escritorio, lead, evento.origem)
        if evento.classe == "rastreio":                # só a origem: quem responde é a mensagem do lead
            if agente and await self._primeiro_contato(lead) and self._vira_card(escritorio, agente, evento):
                await self._lead_novo(escritorio, agente, lead)   # card e etiqueta na chegada, sem esperar a IA
            return {"feito": "origem", "id_lead": lead.id}

        if evento.classe == "api":
            if evento.id_externo and evento.origem and await self.repo.mensagem_e_da_ia(escritorio.id, evento.id_externo):
                return {"feito": "ignorado", "motivo": "eco_da_ia"}
            if evento.id_externo and (ligar := getattr(self.repo, "ligar_eco_a_ia", None)) and await ligar(
                    escritorio.id, lead.id, id_externo=evento.id_externo, texto=evento.texto, url_midia=evento.url_midia,
                    minutos=self.JANELA_DO_ECO_MIN):
                # Eco de uma parte que a Helena não confirmou: a parte chegou. A linha da IA ganha o id (sem 'automacao').
                return {"feito": "ignorado", "motivo": "eco_da_ia"}
            await self._gravar(lead, evento, "automacao")
            return {"feito": "gravado", "autor": "automacao", "id_lead": lead.id}

        if evento.classe == "humano":
            return await self._fala_do_atendente(escritorio, agente, lead, evento)

        # ⚖️ mandado por um número de teste do agente: zera a memória e volta ao SDR, como o botão "Zerar e voltar ao
        # SDR" do painel (pedido do dono, 30/11). Só números da lista do filtro: nunca apaga cliente de verdade.
        if agente and self._e_pedido_de_zerar(evento.texto) and \
                normalizar_telefone(lead.telefone or "") in {normalizar_telefone(n) for n in agente.numeros_teste or []}:
            return await self._zerar_teste(escritorio, agente, lead)

        # Mensagem do lead: grava sempre; o filtro decide se a IA responde.
        # Inlead no número oficial (17/12): o lead respondeu à mensagem aprovada; as respostas do quiz entram na
        # memória agora, logo antes desta mensagem, e o turno lê as duas.
        if lead.motivo_estado == "numero_sem_whatsapp" and getattr(self.repo, "_pool", None) is not None \
                and not str(evento.id_externo or "").startswith("inlead:"):
            from app import sem_whatsapp
            await sem_whatsapp.reabrir(self.repo._pool, lead)
        await self._formulario_do_modelo(lead)
        if lead.novo and not str(evento.id_externo or "").startswith("inlead:"):
            await self._formulario_de_outro_numero(lead, evento)
        if str(evento.id_externo or "").startswith("inlead:") and (pool := getattr(self.repo, "_pool", None)) is not None:
            from app import inlead
            await inlead.ligar_lead(pool, str(evento.id_externo), lead.id)
        id_mensagem = await self._gravar(lead, evento, "lead")
        if lead.id_sessao_helena:
            # Inlead (17/12, Gasparotto: Richard e Natália): o "Olá!" do quiz chegou antes da 1ª parte da IA e o
            # atendimento veio da mensagem do lead; a nota com as respostas (e o card) ficavam para trás.
            await self._completar_inlead(escritorio, agente, lead)
        if id_mensagem is None:
            # Reenvio da Helena depois de uma falha no meio da recepção: a mensagem já está gravada. Se ela ainda não
            # entrou num turno, a recepção segue (agenda a resposta); senão é repetido de verdade.
            existente = await self.repo.mensagem_por_id_externo(escritorio.id, evento.id_externo) \
                if evento.id_externo else None
            if existente is None or existente.autor != "lead" or existente.id_turno is not None:
                return {"feito": "ignorado", "motivo": "repetido"}
            id_mensagem = existente.id
        if lead.novo and self._fora_do_teste(escritorio, agente, lead):
            # Pedido do dono (07/12): quem chega com o agente em teste (filtro de número ligado) entra com a IA
            # desativada e continua assim depois que o filtro é desligado. Antes, a IA começava a responder esse contato
            # na primeira mensagem depois do teste. A equipe religa pela etiqueta, pelo botão ou pelo painel.
            await self._desligar_quem_chegou_no_teste(escritorio, lead)
        if agente and lead.estado == "ativo" and contato_salvo_como_cliente(evento.nome_contato):
            return await self._ja_e_cliente(escritorio, agente, lead, evento)
        decisao = filtro.decidir(evento, filtro.Regras.de(escritorio.config, agente.config if agente else None),
                                 self._rajada, agora())
        if decisao.responder and (resultado := await self._barrar_lead_suspeito(escritorio, agente, lead, evento)):
            return resultado                     # IA desligada (ou já estava) por suspeita: sem ler mídia, sem turno
        if decisao.responder and evento.ruido == "resposta_automatica" and (resultado := await self._resposta_automatica(
                escritorio, agente, lead, evento, id_mensagem)):
            return resultado
        relogio, chegou_em = chegada or (asyncio.get_running_loop().time(), agora())
        em_rajada = self._audio_em_rajada(lead.id, relogio) if evento.tipo == "audio" else False
        # Primeira mensagem de texto de quem nunca escreveu (pedido do dono, 10/12): a IA responde rápido (espera curta).
        # Se o lead mandar a 2ª antes disso, o relógio reinicia com a espera normal e as duas saem juntas.
        primeira = decisao.responder and agente is not None and evento.tipo == "texto"             and await self._primeiro_contato(lead, antes_de=id_mensagem)
        espera = self._tempo_de_espera(escritorio, agente, lead, evento, em_rajada=em_rajada,
                                       agora_s=relogio, primeira=primeira) if decisao.responder else 0.0
        if evento.tipo == "audio":
            if len(self._ultimo_audio) > 1000:          # só a rajada importa: as horas velhas saem
                self._ultimo_audio = {k: v for k, v in self._ultimo_audio.items()
                                      if relogio - v <= self.AUDIOS_EM_RAJADA_S}
            self._ultimo_audio[lead.id] = relogio
        if decisao.responder:
            # Logo depois de gravar: se o processo cair daqui em diante, retomar_pendentes ainda acha a mensagem.
            await self._marcar_resposta(lead.id, chegou_em + timedelta(seconds=espera))
        # Independentes entre si: juntas (uma ida ao banco de espera em vez de três).
        # Corrente encaminhada (helena.ruido_do_lead) não conta como resposta do lead: o relógio e o follow-up ficam.
        resposta_do_lead = evento.ruido != "corrente"
        _, _, primeiro = await self._juntos(
            self.repo.atualizar_lead(lead.id, ultima_mensagem_lead_em=evento.enviada_em) if resposta_do_lead
            else self._nada(),
            self.repo.cancelar_followups(lead.id, "lead_respondeu") if resposta_do_lead else self._nada(),
            self._primeiro_contato(lead, antes_de=id_mensagem) if agente else self._nada(False))
        if resposta_do_lead and evento.ruido != "resposta_automatica" and not lead.novo:
            self._em_segundo_plano("tirar_nunca_respondeu", self._tirar_nunca_respondeu(escritorio, lead),
                                   escritorio, lead, None)
        # Card e etiqueta SDR na PRIMEIRA mensagem do lead, não só na criação da linha: o lead aberto pela atendente
        # ou por API (campanha) já existe quando o contato responde. A fila é idempotente (chave {id_lead}:lead_novo).
        if agente and primeiro and self._vira_card(escritorio, agente, evento, decisao.motivo) \
                and not str(evento.id_externo or "").startswith("inlead:"):
            # Lead da Inlead (app/inlead.py) ainda não tem atendimento na Central: card e etiqueta saem quando a IA o
            # abrir (_abrir_atendimento). Aqui eles falhavam com "lead sem atendimento da Helena" (Gasparotto, 15/12).
            await self._lead_novo(escritorio, agente, lead)       # card e etiqueta na chegada, sem esperar a IA
        if e_numero_da_lawchat(evento.numero_lead):
            # 12/12 (dono): teste da LawChat no número do cliente. A equipe do escritório vê no chat que é teste e não
            # entra na conversa. Uma nota por atendimento da Helena (a chave única não repete).
            await self._nota_segura(escritorio, lead, f"{lead.id}:nota:contato_lawchat:{lead.id_sessao_helena or ''}",
                                    self.NOTA_CONTATO_LAWCHAT)
        if not decisao.responder:
            if decisao.pausar_lead and lead.estado == "ativo":
                volta = agora() + timedelta(hours=1)
                await self.repo.atualizar_lead(lead.id, estado="pausado", motivo_estado=decisao.motivo,
                                               pausado_ate=volta)
                # 14/12 (Elson, d198b6c4): a pausa acabava e ninguém respondia o "ninguém me responde" do lead. A
                # mensagem fica guardada e a resposta, marcada para quando a pausa acabar (retomar_pendentes religa).
                await self._marcar_resposta(lead.id, volta)
            if decisao.avisar:
                await self._evento(escritorio.id, lead.id, None, decisao.motivo, "aviso", "lead", decisao.avisar)
            if decisao.motivo in ("mensagem_atrasada", "rajada") and not self._fora_do_teste(escritorio, agente, lead):
                # A equipe vê no chat que o lead ficou sem resposta (1 nota a cada 6 h por conversa). Sem desculpa automática.
                # Número fora da lista de teste (agente em teste) não ganha nota: é conversa que a IA nem atenderia.
                await self._nota_de_problema(escritorio, lead, decisao.motivo, decisao.detalhe, inteiro=True)
            return {"feito": "gravado", "motivo": decisao.motivo, "id_lead": lead.id}
        sem_ia = self._ia_nao_atende(escritorio, agente, lead)
        if sem_ia == "lead_encerrado" and ((lead.motivo_estado == "engano" and evento.tipo == "audio")
                                           or self._dispensa_com_volta(agente, lead)):
            sem_ia = None                            # pode estar voltando com um assunto (_voltou_do_engano): precisa ser lido
        if self._precisa_ler_midia(evento) and not sem_ia:
            await self._marcar_midia_pendente(id_mensagem)
            ao_transcrever = None
            if evento.tipo == "audio":
                def ao_transcrever(texto: str, escritorio=escritorio, agente=agente, lead=lead, evento=evento,
                                   relogio=relogio, em_rajada=em_rajada) -> None:
                    self._alongar_espera_do_audio(lead.id, relogio, self._tempo_de_espera(
                        escritorio, agente, lead, evento, transcricao=texto, em_rajada=em_rajada))
            self._ler_em_segundo_plano(id_mensagem, lead, agente, evento, ao_transcrever=ao_transcrever)
        # O prazo conta da chegada: o tempo da recepção já gasto sai da espera (assinatura de _agendar inalterada).
        self._agendar(lead.id, max(0.0, espera - (asyncio.get_running_loop().time() - relogio)))
        return {"feito": "agendado", "id_lead": lead.id, "espera_s": espera}

    async def _resposta_automatica(self, escritorio: Escritorio, agente: Agente | None, lead: Lead, evento: Evento,
                                   id_mensagem: str) -> dict[str, Any] | None:
        """Resposta automática do WhatsApp Business do lead ("Agradecemos o seu contato. Retornaremos assim que
        possível."): a IA não responde (nem na 1ª vez depois de falar), a mensagem não conta como resposta do lead (o
        relógio do follow-up não reinicia) e o follow-up já agendado fica 24 h para depois. Na 1ª mensagem da conversa o
        fluxo é o normal (boas-vindas). None = segue o fluxo normal. A mensagem fica gravada para a equipe ver."""
        if not agente or await self._primeiro_contato(lead, antes_de=id_mensagem):
            return None
        if adiar := getattr(self.repo, "adiar_followups", None):
            try:
                await adiar(lead.id, self.HORAS_DEPOIS_DA_RESPOSTA_AUTOMATICA, evento.enviada_em or agora())
            except Exception:                    # o follow-up nunca derruba a recepção
                log.exception("falha ao adiar o follow-up do lead %s", lead.id)
        await self._evento(escritorio.id, lead.id, None, "resposta_automatica_do_lead", "info", "lead",
                           "O WhatsApp do lead mandou uma resposta automática: a IA não respondeu e o follow-up ficou "
                           f"{self.HORAS_DEPOIS_DA_RESPOSTA_AUTOMATICA} h para depois.")
        return {"feito": "gravado", "motivo": "resposta_automatica", "id_lead": lead.id}

    HORAS_DEPOIS_DA_RESPOSTA_AUTOMATICA = 24

    async def _agendar_followup(self, id_lead: str, saida: cerebro.Saida) -> None:
        """Agenda o follow-up a partir desta resposta. Lead que pediu um tempo (intenção pausa_temporaria, BPC P18): o
        follow-up agendado fica as horas que o turno pediu para depois (o lead segue aberto)."""
        base = agora()
        await self.repo.agendar_followup(id_lead, base)
        pausa = saida.contexto.get("pausa_temporaria") or {}
        horas = float(pausa.get("horas") or 0)
        if horas >= followup_regras.HORAS_OUTRO_DIA and (marcar := getattr(self.repo, "followup_no_dia_combinado", None)):
            # Dono, 19/12: pediu outro dia = follow-up futuro; pula os toques curtos e sai o de 24 h, no dia combinado.
            await marcar(id_lead, base + timedelta(hours=horas), base)
        elif horas and (adiar_ate := getattr(self.repo, "adiar_followups_ate", None)):
            await adiar_ate(id_lead, base + timedelta(hours=horas), base)
        elif horas and (adiar := getattr(self.repo, "adiar_followups", None)):
            await adiar(id_lead, horas, base)

    # ------------------------------------------------------------------ lead suspeito (app/canal/suspeito.py)
    async def _barrar_lead_suspeito(self, escritorio: Escritorio, agente: Agente | None, lead: Lead,
                                    evento: Evento) -> dict[str, Any] | None:
        """Antes de gastar (modelo, transcrição, visão, PDF): o lead já marcado como suspeito só tem a mensagem gravada;
        o que dispara agora desliga a IA (etiqueta, follow-ups cancelados, evento e nota interna). None = segue normal.
        Nunca derruba a recepção: falha na checagem vira log e o atendimento segue."""
        from app.canal import suspeito
        if lead.estado == "pausado" and lead.motivo_estado == suspeito.MOTIVO:
            await self.repo.atualizar_lead(lead.id, ultima_mensagem_lead_em=evento.enviada_em)
            return {"feito": "gravado", "motivo": suspeito.MOTIVO, "id_lead": lead.id}
        if lead.novo or lead.estado != "ativo" or not agente or agente.situacao != "ativo" or escritorio.situacao != "ativo" \
                or escritorio.ia_desligada or self._fora_do_teste(escritorio, agente, lead):
            return None                              # a IA não atenderia de qualquer jeito: nada a economizar
        ler = getattr(self.repo, "mensagens_para_suspeita", None)
        regras = suspeito.Regras.de(escritorio.config, agente.config)
        if ler is None or not regras.ligado:
            return None
        try:
            # A conversa lida vai além da janela (o "escreveu sobre o caso" olha toda ela, BPC P01).
            mensagens = await ler(lead.id, regras.janela * 6)
            avancado = self._etapa_avancada(agente, lead)
            veredito = suspeito.avaliar(mensagens, regras, avancado=avancado)
            if veredito is not None and veredito.motivo == "so_midia" and (fatos := getattr(self.repo, "fatos_vigentes", None)):
                # Só agora os fatos (uma ida ao banco a mais só quando ia disparar): condição, idade ou moradores do
                # BPC gravados = lead de verdade mandando os documentos.
                veredito = suspeito.avaliar(mensagens, regras, avancado=avancado, fatos=await fatos(lead.id))
            if veredito is None:
                return None
            await self._desligar_por_suspeita(escritorio, lead, evento, veredito)
        except Exception:
            log.exception("falha na checagem de lead suspeito do lead %s", lead.id)
            return None
        return {"feito": "gravado", "motivo": suspeito.MOTIVO, "suspeita": veredito.motivo, "id_lead": lead.id}

    @staticmethod
    def _etapa_avancada(agente: Agente, lead: Lead) -> bool:
        """Lead fora da etapa inicial (já qualificado, com dados): só repetição literal clara desliga a IA."""
        principal = agente.principal()
        return bool(lead.id_etapa and principal and lead.id_etapa != principal.id)

    async def _ja_e_cliente(self, escritorio: Escritorio, agente: Agente, lead: Lead, evento: Evento) -> dict[str, Any]:
        """Dono, 17/12 (Sousa & Costa, "cliente HERNANI ... - AUXILIO ACIDENTE"): contato que a equipe salvou na
        plataforma com o nome "cliente ..." já fechou com o escritório. A IA não atende: desliga sem mandar nada ao lead
        (sem etiqueta nem nota desde 18/12, como o desligar da equipe) e o aviso de "Cliente antigo" vai para a equipe (ele pode estar
        chamando por outro número ou num atendimento novo). Vale para todos os escritórios."""
        from app import ia_controle

        nome = str(evento.nome_contato or "").strip()[:120]
        pool = getattr(self.repo, "_pool", None) or getattr(self.repo, "pool", None)
        try:
            if pool is not None:
                await ia_controle.mudar_ia(pool, escritorio.id, ligar=False, origem="cliente_pelo_nome", id_lead=lead.id,
                                           de_quem=f"automaticamente: o contato está salvo como cliente (\"{nome}\")")
            else:                                         # repositório em memória (testes)
                await self.repo.atualizar_lead(lead.id, estado="pausado", motivo_estado=ia_controle.MOTIVO,
                                               pausado_ate=None)
            lead.estado, lead.motivo_estado = "pausado", ia_controle.MOTIVO
            await self._marcar_resposta(lead.id, None)
            await self.repo.cancelar_followups(lead.id, "ja_e_cliente")
            await self.repo.gravar_eventos(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, eventos=[{
                "tipo": "cliente_pelo_nome", "gravidade": "aviso", "responsavel": "cliente",
                "descricao": "Contato salvo como cliente na plataforma: a IA foi desligada e a equipe avisada.",
                "detalhe": {"nome": nome}}])
            config_crm, avisos = await self._juntos(self.repo.config_crm(escritorio.id),
                                                    self.repo.eventos_com_aviso(escritorio.id))
            acoes = automacoes.montar_acoes(agente.config, config_crm, ["sinal:cliente_antigo"], id_lead=lead.id,
                                            id_turno=f"cliente_pelo_nome-{self._carimbo()}", avisos=avisos)
            await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=acoes)
        except Exception:
            log.exception("não deu para desligar a IA do contato salvo como cliente %s", lead.id)
        return {"feito": "gravado", "motivo": "ja_e_cliente", "id_lead": lead.id}

    async def _desligar_por_suspeita(self, escritorio: Escritorio, lead: Lead, evento: Evento, veredito: Any) -> None:
        """Mesmo efeito do desligar da equipe (app/ia_controle.py), sem prazo: só a equipe religa. Nada vai ao lead."""
        from app import ia_controle
        from app.canal import suspeito
        if self._prazos.pop(lead.id, None) is not None and (espera := self._esperas.get(lead.id)) and not espera.done():
            espera.cancel()                          # ainda esperando (não começou o turno): acaba sem processar
        for tarefa in list(self._midias.get(lead.id, ())):
            tarefa.cancel()                          # leitura de mídia em andamento: não transcreve nem descreve
        await self._juntos(
            self.repo.atualizar_lead(lead.id, estado="pausado", motivo_estado=suspeito.MOTIVO, pausado_ate=None,
                                     ultima_mensagem_lead_em=evento.enviada_em),
            self._marcar_resposta(lead.id, None),
            self.repo.cancelar_followups(lead.id, suspeito.MOTIVO))
        if limpar := getattr(self.repo, "limpar_midia_pendente", None):
            for mensagem in await self.repo.mensagens_pendentes(lead.id):
                if mensagem.midia_pendente_desde is not None:
                    await limpar(mensagem.id)        # o turno de depois do religamento não espera leitura cancelada
        await self.repo.gravar_eventos(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, eventos=[{
            "tipo": suspeito.MOTIVO, "gravidade": "aviso", "responsavel": "cliente", "descricao": veredito.descricao(),
            "detalhe": {"motivo": veredito.motivo, "razao": veredito.razao, **veredito.contagens}}])
        carimbo = self._carimbo()
        # Dono, 18/12: sem a etiqueta "IA Desativada" (etiqueta não controla mais a IA). Fica só a nota do motivo.
        acoes = []
        if lead.id_sessao_helena:
            acoes.append({"tipo": "nota", "chave_unica": f"{lead.id}:nota:lead_suspeito:{carimbo}",
                          "dados": {"texto": veredito.nota()}})
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=acoes)
        from app.webhooks import registro as webhooks
        await webhooks.da_suspeita(self.repo, escritorio.id, lead.id, suspeito.MOTIVO, carimbo)

    async def _marcar_midia_pendente(self, id_mensagem: str) -> None:
        """Marca no banco que a mídia desta mensagem está sendo lida (outro servidor ou um reinício enxergam)."""
        marcar = getattr(self.repo, "marcar_midia_pendente", None)
        if marcar is None:
            return
        try:
            await marcar(id_mensagem)
        except Exception:                                    # a marca é um extra: nunca derruba a recepção
            log.exception("falha ao marcar a leitura de mídia da mensagem %s", id_mensagem)

    # ------------------------------------------------------------------ mídia do lead
    @staticmethod
    def _detalhes_arquivo(evento: Evento) -> tuple[dict[str, Any], dict[str, Any]]:
        conteudo = (evento.bruto or {}).get("content") or {}
        detalhes = conteudo.get("details") or {}
        return detalhes, detalhes.get("file") or {}

    def _sem_transcricao(self, evento: Evento) -> bool:
        """A Helena não mandou a fala do áudio ou vídeo (ou mandou só ruído, sem fala de verdade, ou o transcritor dela
        entrou em laço: BPC Autismo A22)."""
        from app.midia.extrair import fala_em_laco

        detalhes, _ = self._detalhes_arquivo(evento)
        texto = (detalhes.get("transcription") or {}).get("text")
        return midias.fala_vazia(texto) or fala_em_laco(texto)

    def _precisa_ler_midia(self, evento: Evento, de_quem: str = "lead") -> bool:
        """Mídia que vale baixar e ler. Do atendente só áudio, imagem e vídeo (o n8n também não lia o documento dele)."""
        if evento.tipo == "documento":
            return de_quem == "lead"
        if evento.tipo == "imagem":
            return self.visao is not None
        if evento.tipo in ("audio", "video"):
            return self.visao is not None and self._sem_transcricao(evento)
        return False

    def _ler_em_segundo_plano(self, id_mensagem: str, lead: Lead, agente: Agente | None, evento: Evento,
                              quem: str = "o lead", ao_transcrever: Any = None) -> None:
        """Lê a mídia como tarefa solta; o próximo turno do lead espera por ela (_esperar_midias)."""
        tarefa = asyncio.create_task(self._ler_midia(id_mensagem, lead, agente, evento, quem=quem,
                                                     ao_transcrever=ao_transcrever))
        self._midias.setdefault(lead.id, set()).add(tarefa)
        tarefa.add_done_callback(lambda t, id_lead=lead.id: self._midias.get(id_lead, set()).discard(t))

    async def _ler_midia(self, id_mensagem: str, lead: Lead, agente: Agente | None, evento: Evento,
                         quem: str = "o lead", ao_transcrever: Any = None) -> None:
        """Baixa e lê o arquivo; grava o texto na própria mensagem. Nunca derruba nada.

        Do atendente ('o atendente'), uma falha não sobrescreve o marcador que o webhook já gravou."""
        import httpx

        detalhes, arquivo = self._detalhes_arquivo(evento)
        if self._http_midia is None:
            self._http_midia = httpx.AsyncClient(headers={"User-Agent": "LawChat-IA"})
        nome_modelo = ((agente.config.get("modelos") or {}).get("documento") if agente else None) or "gpt-6-luna"
        if (sem_saldo := getattr(self.repo, "bloqueado_por_saldo", None)) and await sem_saldo(lead.id_escritorio):
            # Sem saldo não transcreve nem descreve (custa): o turno fica em silêncio e não espera por esta leitura.
            if quem == "o lead":
                await self.repo.atualizar_texto_extraido(id_mensagem, "[arquivo não lido: o saldo da IA acabou]")
            elif limpar := getattr(self.repo, "limpar_midia_pendente", None):
                await limpar(id_mensagem)
            return
        try:
            resultado = await midias.tratar_midia(
                tipo=evento.tipo, url=evento.url_midia, mime=arquivo.get("mimeType") or arquivo.get("mimetype"),
                nome=arquivo.get("name"), legenda=evento.texto, transcricao_helena=(detalhes.get("transcription") or {}).get("text"),
                http=self._http_midia, modelo=self.modelo, nome_modelo=nome_modelo,
                descrever_imagem=getattr(self.visao, "descrever_imagem", None),
                transcrever_audio=getattr(self.visao, "transcrever_audio", None),
                ler_pdf=getattr(self.visao, "ler_pdf", None), quem=quem,
                encaminhada=_encaminhada((evento.bruto or {}).get("content") or {}))
            await self.repo.gravar_chamadas(id_escritorio=lead.id_escritorio, id_turno=None, chamadas=resultado.chamadas,
                                            id_lead=lead.id)
            if quem != "o lead":
                if not resultado.erro:
                    await self.repo.atualizar_texto_extraido(id_mensagem, resultado.texto)
                return
            await self.repo.atualizar_texto_extraido(id_mensagem, resultado.texto)
            if ao_transcrever is not None and not resultado.erro and resultado.texto:
                try:
                    ao_transcrever(resultado.texto)      # áudio longo: a espera cresce (nunca encurta)
                except Exception:
                    log.exception("falha ao recalcular a espera do áudio do lead %s", lead.id)
            if resultado.erro and resultado.erro not in ("formato_nao_suportado", "sem_texto", "transcricao_vazia",
                                                         "transcricao_em_laco", "sem_transcritor"):
                await self._evento(lead.id_escritorio, lead.id, None, "midia_" + resultado.erro, "aviso",
                                   "provedor" if resultado.erro in self.ERROS_DE_MIDIA_DO_PROVEDOR else "lead",
                                   f"Não foi possível ler o arquivo do lead ({resultado.erro}); a IA pediu de novo."
                                   + (f" Motivo: {resultado.detalhe}" if getattr(resultado, "detalhe", "") else ""))
        except Exception as erro:
            log.exception("falha ao ler mídia da mensagem %s", id_mensagem)
            try:
                if limpar := getattr(self.repo, "limpar_midia_pendente", None):
                    await limpar(id_mensagem)                # o turno não espera mais por esta leitura
                await self._evento(lead.id_escritorio, lead.id, None, "leitura_de_midia_falhou", "erro", "lawchat",
                                   f"Erro interno ao ler o arquivo do lead ({type(erro).__name__}): a IA respondeu sem "
                                   "conseguir ler. Confira a conversa.")
            except Exception:
                log.exception("falha ao registrar a leitura de mídia que falhou (%s)", id_mensagem)

    # Erros do banco que passam sozinhos (só-leitura do pooler, conexão caída): o turno é refeito, o lead não fica sem resposta.
    # 20/12: pool cheio (BancoOcupado) e consulta que passou do prazo (TimeoutError do asyncpg) são do mesmo tipo: antes o
    # turno virava erro definitivo, com a nota "a IA não respondeu", por um aperto de 5 s.
    ERROS_PASSAGEIROS_DO_BANCO = ("ReadOnlySQLTransactionError", "ConnectionDoesNotExistError", "CannotConnectNowError",
                                  "TooManyConnectionsError", "ConnectionResetError", "InterfaceError", "BancoOcupado",
                                  "TimeoutError")
    TENTATIVAS_BANCO = 5
    ESPERA_BANCO_S = 60.0

    # Problema da conta da LawChat no provedor de IA (crédito, limite, chave): sem nota no atendimento do escritório
    # (pedido do dono, 10/12); o alerta vai só para o superadmin e o lead é retomado quando o provedor volta.
    FALHAS_INTERNAS_DO_PROVEDOR = frozenset({"sem_credito", "limite_de_uso", "chave_recusada", "sem_permissao"})

    # Erros da leitura de mídia que são do provedor (download, link, OpenAI da visão/transcrição), não do lead.
    ERROS_DE_MIDIA_DO_PROVEDOR = ("link_expirado", "download", "visao", "transcricao", "provedor_fora_do_ar",
                                  "sem_conexao", "limite_de_uso", "chave_recusada", "sem_credito")

    async def _esperar_midias(self, id_lead: str) -> None:
        if tarefas := [t for t in self._midias.get(id_lead, set()) if not t.done()]:
            await asyncio.wait(tarefas, timeout=getattr(self.config, "espera_midia_s", 60))

    async def _gravar(self, lead: Lead, evento: Evento, autor: str) -> str | None:
        return await self.repo.gravar_mensagem(
            lead=lead, autor=autor, tipo=evento.tipo, texto=evento.texto,
            texto_extraido=evento.texto_extraido, url_midia=evento.url_midia,
            enviada_em=evento.enviada_em or agora(), id_externo=evento.id_externo,
        )

    async def _formulario_do_modelo(self, lead: Lead) -> None:
        """Número oficial + Inlead: o formulário guardado (situação modelo_enviado) vira a 1ª fala do lead, com a hora
        da chegada do quiz (antes da mensagem aprovada no histórico). Nunca derruba a recepção."""
        pool = getattr(self.repo, "_pool", None)
        if pool is None:
            return
        from app import inlead
        try:
            pendente = await inlead.formulario_aguardando(pool, lead.id)
            if not pendente:
                return
            await self.repo.gravar_mensagem(
                lead=lead, autor="lead", tipo="texto", texto=pendente["texto_ia"], texto_extraido=None, url_midia=None,
                enviada_em=pendente["recebido_em"], id_externo=f"inlead:{pendente['id']}")
            await pool.execute(
                """update agentesia_inlead_recebidos set situacao = 'iniciado',
                          detalhe = 'Respondeu à mensagem aprovada: a IA seguiu o atendimento normal.'
                    where id = $1::uuid""", pendente["id"])
        except Exception:
            log.exception("falha ao pôr o formulário da Inlead na memória do lead %s", lead.id)

    async def _formulario_de_outro_numero(self, lead: Lead, evento: Evento) -> None:
        """Dono, 21/12 (Edio, Gasparotto): errou o telefone no quiz e chamou do número certo 32 s depois; a IA não sabia
        do quiz. As respostas entram na memória da conversa nova e a nota vai para ela. Nunca derruba a recepção."""
        pool = getattr(self.repo, "_pool", None)
        nome = evento.nome_contato
        if pool is None or not nome:
            return
        from app import inlead
        try:
            achado = await inlead.formulario_de_outro_numero(pool, lead.id_escritorio, lead.id, nome)
            if not achado:
                return
            await self.repo.gravar_mensagem(
                lead=lead, autor="lead", tipo="texto", texto=achado["texto"], texto_extraido=None, url_midia=None,
                enviada_em=achado["recebido_em"], id_externo=f"inlead:{achado['id']}:outro_numero")
            if achado["nota"] and lead.id_sessao_helena:
                await self.repo.enfileirar_acoes(id_escritorio=lead.id_escritorio, id_lead=lead.id, id_turno=None, acoes=[{
                    "tipo": "nota", "chave_unica": f"{lead.id}:inlead_outro_numero:{achado['id']}",
                    "dados": {"texto": achado["nota"]}}])
        except Exception:
            log.exception("falha ao trazer o quiz de outro número para o lead %s", lead.id)

    async def _tirar_nunca_respondeu(self, escritorio: Escritorio, lead: Lead) -> None:
        """O lead voltou a responder: sai a etiqueta "Nunca Respondeu" que ele tinha ganhado (pedido do dono, 13/12)."""
        ler = getattr(self.repo, "nunca_respondeu_a_tirar", None)
        if ler is None or not (marca := await ler(lead.id)):
            return
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=[{
            "tipo": "etiquetar", "chave_unica": f"{lead.id}:nunca_respondeu_saiu:{marca}",
            "dados": {"adicionar": [], "remover": [automacoes.ETIQUETA_NUNCA_RESPONDEU], "gatilho": "lead_respondeu"}}])

    async def _lead_ja_falou(self, lead: Lead) -> bool:
        """O contato já mandou alguma mensagem como lead (a IA esteve ou estaria nessa conversa)."""
        try:
            return any(m.autor == "lead" for m in await self.repo.historico(lead.id, 40)) \
                or bool(await self.repo.mensagens_pendentes(lead.id))
        except Exception:
            log.exception("falha ao conferir se o lead %s já falou", lead.id)
            return True

    @classmethod
    def _desligada_de_vez(cls, lead: Lead) -> bool:
        """A equipe desligou a IA desta conversa sem prazo de volta (etiqueta, botão ou painel). Dono, 14/12 (Karina):
        conversa com a IA desligada de vez não recebe nota nenhuma da IA ("o lead escreveu, mas a IA está desativada",
        "IA pausada... volta às", avisos). A única nota é a confirmação de quando a equipe desliga (DES-..., ia_controle)."""
        return lead.estado == "pausado" and lead.motivo_estado == cls.DESATIVADA_PELA_EQUIPE and lead.pausado_ate is None

    @staticmethod
    def _pausa_por_humano(lead: Lead, agente: Agente | None) -> dict[str, Any] | None:
        """Atendente falou: a IA sai da conversa por um tempo. Cada fala reinicia a contagem. None = não mexe."""
        if lead.estado == "encerrado":
            return None
        if lead.estado == "pausado" and lead.pausado_ate is None:
            return None                              # pausa sem volta automática: só a equipe religa
        minutos = agente.minutos_pausa_humano if agente else 15
        sem_volta = bool(agente and agente.config.get("pausa_sem_volta"))   # só a equipe religa a IA
        if lead.estado == "pausado" and lead.motivo_estado == "desativada_pela_equipe" and not sem_volta \
                and lead.pausado_ate > agora() + timedelta(minutes=minutos):
            return None                              # a equipe desligou por mais tempo (2 h, 24 h): vale o prazo dela
        return {"estado": "pausado", "motivo_estado": "humano_assumiu",
                "pausado_ate": None if sem_volta else agora() + timedelta(minutes=minutos)}

    @staticmethod
    def _fala_velha(evento: Evento, agente: Agente | None) -> bool:
        """A fala da equipe chegou tão atrasada que a pausa dela já teria acabado. Agente "pausa sem volta" (só a equipe
        religa): só depois de 24 h, para uma queda curta da Helena não fazer a pausa se perder."""
        if not evento.enviada_em:
            return False
        sem_volta = bool(agente and agente.config.get("pausa_sem_volta"))
        limite = timedelta(hours=24) if sem_volta else timedelta(minutes=agente.minutos_pausa_humano if agente else 15)
        return evento.enviada_em + limite < agora()

    async def _fala_do_atendente(self, escritorio: Escritorio, agente: Agente | None, lead: Lead,
                                 evento: Evento) -> dict[str, Any]:
        """Grava a fala, cancela o follow-up e pausa a IA de uma vez. Se falhar, nada fica pela metade:
        evento crítico 'pausa_falhou' (vai para a central da LawChat) e o reenvio do webhook volta a valer."""
        pausa = self._pausa_por_humano(lead, agente)
        if pausa and evento.enviada_em and (religada := await self._religada_em(lead.id)) and evento.enviada_em < religada:
            # 18/12 (Karina 303f84a2): a equipe falou, religou a IA pelo link e o aviso da fala chegou 17 s atrasado,
            # depois de religar: a IA voltava a pausar sozinha. Fala de antes do religar é gravada e não pausa.
            pausa = None
        texto_ascii = unicodedata.normalize("NFKD", str(evento.texto or "")).encode("ascii", "ignore").decode()
        if self._BOAS_VINDAS_AUTOMATICA.search(texto_ascii) or filtro.AGUARDANDO.search(evento.texto or "") or (
                evento.tipo in ("audio", "video") and await self._midia_automatica(lead)) or (
                evento.tipo == "texto" and await self._repete_envio_nosso(lead, evento.texto)):
            # 13/12 (Coelho): a saudação automática do WhatsApp do escritório era gravada como fala da equipe ('humano').
            # Não pausava mais a IA, mas cancelava o follow-up ("equipe_falou") e 12 leads ativos ficaram sem toque
            # nenhum. Mensagem automática do escritório fica como 'automacao': não pausa nem cancela o follow-up.
            await self._gravar(lead, evento, "automacao")
            return {"feito": "gravado", "autor": "automacao", "id_lead": lead.id}
        if self._fala_velha(evento, agente):
            # 19/12 (Gasparotto, Sousa & Costa): a Helena entregou falas da equipe de 29/11 e 16/12 só agora e a IA
            # pausava 30 min (com a etiqueta) por uma conversa que já acabou. Entra no histórico; não pausa nem cancela
            # o follow-up.
            await self._gravar(lead, evento, "humano")
            return {"feito": "gravado", "autor": "humano", "motivo": "fala_antiga", "id_lead": lead.id}
        try:
            id_mensagem = await self.repo.registrar_fala_do_atendente(
                lead=lead, tipo=evento.tipo, texto=evento.texto, texto_extraido=evento.texto_extraido,
                url_midia=evento.url_midia, enviada_em=evento.enviada_em or agora(), id_externo=evento.id_externo,
                pausa=pausa, motivo_followup="equipe_falou")
        except Exception as erro:
            log.exception("falha ao registrar a fala do atendente no lead %s", lead.id)
            try:
                await self.repo.esquecer_recebido(origem="helena", id_externo=evento.id_externo, tipo=evento.classe)
                await self._evento(escritorio.id, lead.id, None, "pausa_falhou", "critico", "lawchat",
                                   f"O atendente falou, mas a fala não foi gravada e a IA não foi pausada "
                                   f"({type(erro).__name__}). A IA pode responder por cima; confira e pause manualmente "
                                   "(o webhook devolveu 503 para a Helena tentar de novo, se ela tentar).")
            except Exception:
                log.exception("falha ao registrar o evento pausa_falhou do lead %s", lead.id)
            return {"feito": "erro", "motivo": "pausa_falhou", "id_lead": lead.id}
        ja_na_pausa = lead.estado == "pausado" and lead.motivo_estado == "humano_assumiu" and (
            lead.pausado_ate is None or lead.pausado_ate > agora())       # vencida há dias e nunca desfeita: pausa nova
        if pausa and not ja_na_pausa and lead.id_sessao_helena and not self._ia_nao_atende(escritorio, agente, lead) \
                and await self._lead_ja_falou(lead):
            # Dono, 18/12: a fala da equipe que pausa a IA põe a etiqueta laranja "🟠 IA Pausada" no contato (sai quando
            # a IA volta: ia_controle.religar_pausas_humanas). Substitui as notas "IA pausada... volta às" / "IA voltou",
            # que a cada fala da equipe viravam um vai-e-volta no chat. Pausa só renovada não repete. Sem etiqueta em
            # conversa que o lead nunca abriu (disparo da equipe), em número fora da lista de teste nem com o agente ou
            # o escritório desligado (Coelho, 18/12: agente pausado e o contato ganhava "IA Pausada").
            self._em_segundo_plano("etiqueta_ia_pausada", self.repo.enfileirar_acoes(
                id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=[
                    {"tipo": "etiquetar", "chave_unica": f"{lead.id}:ia_pausada:poe:{id_mensagem or self._carimbo()}",
                     "dados": {"adicionar": [ia_controle.ETIQUETA_PAUSADA]}}]), escritorio, lead, None)
        if id_mensagem and agente and self._LINK_DE_CONTRATO.search(evento.texto or ""):
            self._em_segundo_plano("card_aguardando_assinatura",
                                   self._card_aguardando_assinatura(escritorio, agente, lead), escritorio, lead, None)
        if id_mensagem and self._precisa_ler_midia(evento, de_quem="atendente") \
                and not self._ia_nao_atende(escritorio, agente, lead):
            # Áudio, imagem ou vídeo da equipe: lido depois da pausa, sem segurar o webhook (o n8n transcrevia o áudio e
            # descrevia a imagem). Assim a IA sabe o que a atendente disse quando a conversa voltar para ela.
            self._ler_em_segundo_plano(id_mensagem, lead, agente, evento, quem="o atendente")
        return {"feito": "pausado", "autor": "humano", "id_lead": lead.id}

    async def _repete_envio_nosso(self, lead: Lead, texto: str | None) -> bool:
        """12/12 (Coelho): o link do contrato chegou duas vezes; a segunda cópia virou fala da equipe, pausou a IA e a
        pergunta da lead sobre os honorários ficou sem resposta. Cópia de mensagem nossa não é a equipe assumindo."""
        try:
            return bool(await self.repo.repete_envio_nosso(lead.id, texto=texto))
        except Exception:
            log.exception("falha ao conferir se a fala da equipe repete mensagem nossa no lead %s", lead.id)
            return False

    # 11/12 (dono): a equipe mandou o link do contrato na conversa = o lead passou por proposta e contrato e está
    # assinando. O card do CRM vai sozinho para a coluna de assinatura (a mesma da etapa "assinatura" das automações) e
    # fica uma nota curta no atendimento. Uma vez por lead; não volta card que já está em assinatura ou assinado.
    _LINK_DE_CONTRATO = re.compile(r"(?:app\.)?zapsign\.com\.br/(?:verificar|sign|assinar)|zapsign\.com\.br/\S+|tramitacaointeligente\.com\.br/assinar/\S+", re.I)
    NOTA_AGUARDANDO_ASSINATURA = ("🤖✍️ Vi o link do contrato aqui na conversa e movi o card para *Aguardando "
                                  "Assinatura*. Sigo de olho!")

    async def _card_aguardando_assinatura(self, escritorio: Escritorio, agente: Agente, lead: Lead) -> None:
        etapa = next((e.codigo for e in agente.etapas if e.id == lead.id_etapa), None)
        if etapa in ("assinatura", "contrato_assinado"):
            return                                   # a IA já está na assinatura (ela mesma moveu o card)
        config_crm = await self.repo.config_crm(escritorio.id)
        config = automacoes.config_efetiva(agente.config, config_crm)
        regra = (config.get("automacoes") or {}).get("etapa:assinatura") or {}
        id_painel = (config_crm or {}).get("id_painel")
        if not ((config.get("funcoes") or {}).get("crm") and id_painel and regra.get("coluna_crm")):
            return
        ja = getattr(self.repo, "fase_do_card", None)
        if ja is not None and (await ja(lead.id)) in ("assinatura", "assinado"):
            return
        chave = f"{lead.id}:link_contrato:assinatura"
        acoes = [{"tipo": "mover_card", "chave_unica": f"{chave}:card",
                  "dados": {"id_painel": id_painel, "id_etapa_helena": regra["coluna_crm"], "gatilho": "link_contrato"}}]
        if lead.id_sessao_helena:
            acoes.append({"tipo": "nota", "chave_unica": f"{chave}:nota", "dados": {"texto": self.NOTA_AGUARDANDO_ASSINATURA}})
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=acoes)
        await self._evento(escritorio.id, lead.id, None, "card_aguardando_assinatura", "info", "lawchat",
                           "A equipe mandou o link do contrato: o card foi para Aguardando Assinatura.")

    async def _lead_novo(self, escritorio: Escritorio, agente: Agente, lead: Lead) -> None:
        """Lead acabou de chegar: card na coluna SDR e etiqueta SDR já, mesmo que a IA não vá responder
        (IA pausada, fora do horário, modo teste, erro). Sem painel ou coluna: evento e nota no chat."""
        try:
            acoes, problema = automacoes.acoes_do_lead_novo(
                agente.config, await self.repo.config_crm(escritorio.id), id_lead=lead.id)
            # 10/12: o anúncio de origem (utm) vem da sessão da Helena; o TRACK não chega pelo webhook.
            acoes = [*acoes, {"tipo": "buscar_origem", "chave_unica": f"{lead.id}:buscar_origem", "dados": {}}]
            await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=acoes)
            if problema:
                await self._evento(escritorio.id, lead.id, None, "card_nao_criado", "aviso", "cadastro",
                                   "Card do lead não foi criado no CRM: " + problema)
                await self._nota_de_problema(escritorio, lead, "card_nao_criado", problema, inteiro=True)
        except Exception:                                    # o card é um extra: nunca derruba a recepção
            log.exception("falha ao agendar o card do lead novo %s", lead.id)

    # Mensagem que o filtro barra por não ser de lead: não ganha card nem etiqueta de lead no CRM.
    NAO_E_LEAD = ("numero_bloqueado", "conversa_consigo_mesmo")

    @classmethod
    def _vira_card(cls, escritorio: Escritorio, agente: Agente, evento: Evento, motivo: str | None = None) -> bool:
        """O lead novo ganha card e etiqueta SDR? Não para número bloqueado (da equipe), para o próprio número do canal
        nem para escritório suspenso ou encerrado. `motivo` é o do filtro, quando ele já rodou (mensagem do lead)."""
        if escritorio.situacao != "ativo":
            return False
        if motivo is None:                                   # rastreio: o filtro não roda, confere o mesmo aqui
            regras = filtro.Regras.de(escritorio.config, agente.config)
            if evento.numero_lead == evento.numero_canal:
                motivo = "conversa_consigo_mesmo"
            elif evento.numero_lead in regras.numeros_bloqueados:
                motivo = "numero_bloqueado"
        return motivo not in cls.NAO_E_LEAD

    async def _primeiro_contato(self, lead: Lead, antes_de: str | None = None) -> bool:
        """É a primeira vez que o lead aparece (linha nova) ou que ele mesmo escreve (fora a mensagem `antes_de`)?"""
        if lead.novo:
            return True
        try:
            return not await self.repo.lead_ja_escreveu(lead.id, antes_de=antes_de)
        except Exception:                                    # o card é um extra: nunca derruba a recepção
            log.exception("falha ao conferir a primeira mensagem do lead %s", lead.id)
            return False

    async def _lead_da_sessao(self, escritorio: Escritorio, canal: Canal, evento: Evento) -> Lead | None:
        """Webhook sem número do contato: o lead já ligado a este atendimento da Helena, no mesmo canal.
        Vale para a mensagem do lead e a fala do atendente; API (integração ou a própria IA) não procura."""
        if evento.classe not in ("lead", "humano") or not evento.id_sessao:
            return None
        lead = await self.repo.lead_por_sessao(escritorio.id, evento.id_sessao)
        return lead if lead and lead.id_canal == canal.id else None

    async def _lead_do_contato(self, escritorio: Escritorio, canal: Canal, evento: Evento) -> Lead | None:
        """Sem número e sem lead nesta sessão (lead antigo que volta numa sessão NOVA já como '@lid'): o lead pelo id do
        contato da Helena (contactId -> agentesia_contatos.id_contato_helena) ou, de reserva, pelos dígitos do '@lid'
        (dados antigos gravaram o lead com eles). Achou: o lead passa a apontar para a sessão nova."""
        from app.canal.helena import digitos_do_lid, id_contato_do_webhook

        if evento.classe not in ("lead", "humano") or not (buscar := getattr(self.repo, "lead_do_contato", None)):
            return None
        conteudo = (evento.bruto or {}).get("content") or {}
        id_contato, digitos = id_contato_do_webhook(conteudo), digitos_do_lid(conteudo)
        if not id_contato and not digitos:
            return None
        lead = await buscar(escritorio.id, canal.id, id_contato_helena=id_contato, telefone=digitos)
        if lead and evento.id_sessao and lead.id_sessao_helena != evento.id_sessao:
            await self.repo.atualizar_lead(lead.id, id_sessao_helena=evento.id_sessao)
            lead.id_sessao_helena = evento.id_sessao
        return lead

    async def _sem_numero(self, escritorio: Escritorio, canal: Canal, agente: Agente | None,
                          evento: Evento) -> dict[str, Any]:
        """A Helena não mandou o número do contato e não há lead ligado à sessão (ver _lead_da_sessao). Lead: evento e
        nota. Atendente sem lead: ignora. API (integração ou a própria IA): ignora calado, não é problema de ninguém."""
        if evento.classe == "lead":
            await self._contato_sem_numero(escritorio, evento)
        return {"feito": "ignorado", "motivo": "contato_sem_numero"}

    async def _contato_sem_numero(self, escritorio: Escritorio, evento: Evento) -> None:
        """O WhatsApp escondeu o número do lead: não há lead. Evento e nota pela sessão do webhook."""
        await self._evento(escritorio.id, None, None, "contato_sem_numero", "aviso", "lead",
                           "O WhatsApp não informou o contato desta conversa (privacidade de número). "
                           "O lead não foi criado e a IA não respondeu.")
        if not evento.id_sessao:
            return
        janela = int(agora().timestamp() // (6 * 3600))           # mesma trava das notas: 1 a cada 6 h por conversa
        try:
            await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=None, id_turno=None, acoes=[{
                "tipo": "nota", "chave_unica": f"sessao:{evento.id_sessao}:problema:contato_sem_numero:{janela}",
                "dados": {"texto": self.NOTAS_DE_PROBLEMA["contato_sem_numero"], "id_sessao": evento.id_sessao}}])
        except Exception:
            log.exception("falha ao agendar a nota de contato sem número")

    def _tempo_de_espera(self, escritorio: Escritorio, agente: Agente | None, lead: Lead, evento: Evento,
                         transcricao: str | None = None, em_rajada: bool | None = None,
                         agora_s: float | None = None, primeira: bool = False) -> float:
        if lead.telefone in self._numeros_de_teste(escritorio, agente):
            return float(escritorio.config.get("espera_teste_s", 1))
        if primeira and evento.tipo == "texto":
            # 1ª mensagem do lead: a espera curta do agente (padrão ESPERA_PRIMEIRA_S), nunca maior que a escolhida.
            curta = float((agente.config.get("espera_primeira_s") if agente else None) or self.ESPERA_PRIMEIRA_S)
            normal = self._tempo_de_espera(escritorio, agente, lead, evento, transcricao, em_rajada, agora_s)
            return min(curta, normal)
        if agente and agente.config.get("espera_s"):
            fixo = float(agente.config["espera_s"])         # o escritório escolheu um tempo fixo de resposta
            if evento.tipo == "audio" or evento.tipo in self.MIDIAS_EM_RAJADA:
                # 10/12: o fixo é o mínimo; áudio e foto seguem a regra deles (60 s, ou a máxima com vários seguidos),
                # para a IA não responder ao 1º áudio enquanto o lead grava o 2º.
                return max(fixo, self._tempo_de_espera(escritorio, None, lead, evento, transcricao, em_rajada, agora_s))
            return fixo
        if evento.tipo == "audio":
            # Acidente A02 (conversas reais): o lead fala em vários áudios seguidos, e a IA respondia ao 1º enquanto ele
            # gravava o 2º. Depois de um áudio a espera é pelo menos espera_audio_s (ou a proporcional à fala); outro
            # áudio nos últimos AUDIOS_EM_RAJADA_S vai à espera máxima. O canal não manda a duração nem o "gravando".
            if em_rajada is None:
                em_rajada = self._audio_em_rajada(lead.id, agora_s)
            if em_rajada:
                return self.config.espera_maxima_s
            fala = self._transcricao_do_evento(evento) if transcricao is None else transcricao
            proporcional = len(fala) * self.config.segundos_por_letra
            return min(self.config.espera_maxima_s, max(self.config.espera_padrao_s,
                                                        float(getattr(self.config, "espera_audio_s", 60)), proporcional))
        texto = evento.texto or ""
        if evento.tipo in self.MIDIAS_EM_RAJADA:
            # Rajada de fotos (BPC P01, 01/2026: 15 fotos de laudo em mais de 40 s): a foto com legenda curta esperava só
            # 15 s e a seguinte, mandada 20 s depois, abria outro turno (duas respostas para um envio só). A mídia
            # espera pelo menos a espera padrão e mais um pouco, dentro da espera máxima.
            proporcional = len(texto) * self.config.segundos_por_letra
            return min(self.config.espera_maxima_s,
                       max(self.config.espera_padrao_s + self.ESPERA_EXTRA_DA_MIDIA_S, proporcional))
        if not texto:
            return self.config.espera_padrao_s
        proporcional = len(texto) * self.config.segundos_por_letra
        return max(self.config.espera_minima_s, min(self.config.espera_maxima_s, proporcional))

    MIDIAS_EM_RAJADA = ("imagem", "video", "documento")
    ESPERA_PRIMEIRA_S = 10.0     # 1ª mensagem de texto do lead (o mínimo do painel)
    ESPERA_EXTRA_DA_MIDIA_S = 20.0
    AUDIOS_EM_RAJADA_S = 180.0

    def _audio_em_rajada(self, id_lead: str, agora_s: float | None = None) -> bool:
        """O lead mandou outro áudio há menos de AUDIOS_EM_RAJADA_S (antes deste)."""
        anterior = getattr(self, "_ultimo_audio", {}).get(id_lead)
        if anterior is None:
            return False
        agora_s = time.monotonic() if agora_s is None else agora_s
        return 0 <= agora_s - anterior <= self.AUDIOS_EM_RAJADA_S

    def _transcricao_do_evento(self, evento: Evento) -> str:
        """A fala do áudio que já chegou com o evento (transcrição da Helena); marcador de mídia não conta."""
        detalhes, _ = self._detalhes_arquivo(evento)
        fala = str((detalhes.get("transcription") or {}).get("text") or "").strip()
        if not fala and evento.texto_extraido and not str(evento.texto_extraido).startswith("["):
            fala = str(evento.texto_extraido)
        return fala

    def _alongar_espera_do_audio(self, id_lead: str, chegada_s: float, espera: float) -> None:
        """A transcrição em segundo plano terminou com o prazo ainda pendente: aplica a espera recalculada só se ela
        for MAIOR (nunca encurta). Só o prazo deste processo; o do banco fica (serve só para retomar depois de uma
        queda, e outro servidor pode ter gravado um prazo maior)."""
        prazo = self._prazos.get(id_lead)
        if prazo is not None and chegada_s + espera > prazo:
            self._prazos[id_lead] = chegada_s + espera

    @staticmethod
    def _e_pedido_de_zerar(texto: str | None) -> bool:
        """A mensagem é só o ⚖️ (com ou sem o seletor de emoji, repetido ou com espaços)."""
        resto = re.sub(r"[\s⚖️]", "", texto or "")
        return bool(texto) and "⚖" in texto and not resto

    async def _zerar_teste(self, escritorio: Escritorio, agente: Agente, lead: Lead) -> dict[str, Any]:
        """Apaga a memória da IA sobre este número de teste (mesma rotina do botão) e cancela a espera em andamento."""
        from app.gestao.rotas_filtro import zerar_numero_de_teste

        self._prazos.pop(lead.id, None)
        if (tarefa := self._esperas.pop(lead.id, None)) is not None and not tarefa.done():
            tarefa.cancel()
        pool = getattr(self.repo, "_pool", None) or getattr(self.repo, "pool", None)
        if pool is None:                                  # repositório em memória (testes): só apaga o lead
            apagar = getattr(self.repo, "apagar_lead", None)
            if apagar:
                await apagar(lead.id)
            return {"feito": "zerado", "id_lead": lead.id}
        resultado = await zerar_numero_de_teste(pool, escritorio.id, agente.id,
                                                normalizar_telefone(lead.telefone or ""), self.config.helena_url)
        log.info("número de teste zerado pelo ⚖️: %s leads apagados", resultado.get("leads_apagados"))
        return {"feito": "zerado", **resultado}

    async def _desligar_quem_chegou_no_teste(self, escritorio: Escritorio, lead: Lead) -> None:
        from app import ia_controle

        pool = getattr(self.repo, "_pool", None) or getattr(self.repo, "pool", None)
        try:
            if pool is not None:
                await ia_controle.mudar_ia(pool, escritorio.id, ligar=False, origem="filtro_teste", id_lead=lead.id)
            else:                                         # repositório em memória (testes)
                await self.repo.atualizar_lead(lead.id, estado="pausado", motivo_estado=ia_controle.MOTIVO,
                                               pausado_ate=None)
            lead.estado, lead.motivo_estado = "pausado", ia_controle.MOTIVO
        except Exception:
            log.exception("não deu para desativar a IA do lead que chegou no teste %s", lead.id)

    def _ia_nao_atende(self, escritorio: Escritorio, agente: Agente | None, lead: Lead) -> str | None:
        """11/12 (dono: "IA desativada não tem por que gastar token"): o motivo de a IA não ir atender este lead, para
        não ler (e cobrar) áudio, imagem e documento à toa. None = a IA atende (ou volta sozinha de uma pausa com hora
        marcada, e aí a leitura serve na volta)."""
        if agente is None:
            return "canal_sem_agente"
        # Filtro de números de teste ligado: fora dele não se gasta token nenhum (dono, 11/12), só se grava a conversa.
        if self._fora_do_teste(escritorio, agente, lead):
            return "modo_teste"
        if getattr(escritorio, "situacao", "ativo") != "ativo" or getattr(escritorio, "ia_desligada", False):
            return "ia_desligada_no_escritorio"
        if getattr(agente, "situacao", "ativo") != "ativo":
            return "agente_pausado"
        if lead.estado == "encerrado":
            return "lead_encerrado"
        if lead.estado == "pausado" and lead.pausado_ate is None:
            return "ia_desligada"
        return None

    def _fora_do_teste(self, escritorio: Escritorio, agente: Agente | None, lead: Lead) -> bool:
        """Agente em modo teste e este número não está na lista de teste: a IA não atenderia (sem nota no chat)."""
        return bool(agente and agente.modo == "teste"
                    and lead.telefone not in self._numeros_de_teste(escritorio, agente))

    @staticmethod
    def _numeros_de_teste(escritorio: Escritorio, agente: Agente | None) -> set[str]:
        """Números de teste do agente e, se houver, os do escritório inteiro."""
        brutos = list(escritorio.config.get("numeros_teste", [])) + list(agente.numeros_teste if agente else [])
        return {n for n in (normalizar_telefone(x) for x in brutos) if n}

    # ------------------------------------------------------------------ espera
    def _agendar(self, id_lead: str, espera: float) -> None:
        """Mensagem nova reinicia o relógio do lead. Nunca interrompe um turno em andamento."""
        self._prazos[id_lead] = asyncio.get_running_loop().time() + espera
        tarefa = self._esperas.get(id_lead)
        if tarefa is None or tarefa.done():
            self._esperas[id_lead] = asyncio.create_task(self._esperar_e_processar(id_lead))

    async def _esperar_e_processar(self, id_lead: str) -> None:
        relogio = asyncio.get_running_loop()
        while (prazo := self._prazos.get(id_lead)) is not None:
            falta = prazo - relogio.time()
            if falta > 0:
                await asyncio.sleep(falta)           # o prazo pode ter mudado: confere de novo
                continue
            del self._prazos[id_lead]
            try:
                await self.processar(id_lead)
            except Exception as erro:                # nunca deixa a tarefa morrer calada
                log.exception("falha ao processar o lead %s", id_lead)
                # Tipo, mensagem e a linha do código onde falhou: aparece na tela de Erros (sem precisar do log).
                import traceback
                quadro = next((q for q in reversed(traceback.extract_tb(erro.__traceback__))
                               if "/app/" in q.filename.replace("\\", "/")), None)
                onde = f" em {q_arquivo}:{quadro.lineno} ({quadro.name})" if quadro and (
                    q_arquivo := quadro.filename.replace("\\", "/").split("/app/")[-1]) else ""
                try:
                    lead = await self.repo.lead(id_lead)
                    await self._evento(lead.id_escritorio if lead else None, id_lead, None, "erro_no_turno",
                                       "critico", "lawchat",
                                       f"Erro inesperado ao processar o turno: {type(erro).__name__}: {str(erro)[:200]}{onde}.")
                except Exception:
                    # Banco fora também para o evento: se a tarefa morresse aqui com um prazo já marcado (mensagem nova no
                    # meio), a varredura pulava este lead ("tem prazo") e ele ficava sem resposta até o próximo reinício.
                    log.exception("falha ao registrar o erro do lead %s", id_lead)

    async def aguardar_esperas(self) -> None:
        """Só para testes: espera todos os turnos agendados (e as notas em segundo plano) terminarem."""
        # As leituras de mídia em segundo plano também (a da equipe não tem turno esperando por ela).
        while tarefas := [t for t in [*self._esperas.values(), *self._fundo,
                                      *(m for grupo in self._midias.values() for m in grupo)] if not t.done()]:
            await asyncio.gather(*tarefas, return_exceptions=True)

    @staticmethod
    async def _juntos(*aguardaveis: Any) -> list[Any]:
        """asyncio.gather que espera TODOS terminarem antes de subir o primeiro erro: nada fica rodando solto depois de
        uma falha (o desfazer do turno, por exemplo, só roda com as gravações paradas)."""
        resultados = await asyncio.gather(*aguardaveis, return_exceptions=True)
        for resultado in resultados:
            if isinstance(resultado, BaseException):
                raise resultado
        return list(resultados)

    @staticmethod
    async def _nada(valor: Any = None) -> Any:
        return valor

    def _em_segundo_plano(self, nome: str, passo: Any, escritorio: Escritorio, lead: Lead, id_turno: str | None) -> None:
        """Extra que não pode atrasar o lead nem derrubar nada (nota interna): roda como tarefa; a falha vira log e
        evento (_passo_seguro), nunca some calada. O desligamento (encerrar) espera estas tarefas também."""
        tarefa = asyncio.create_task(self._passo_seguro(nome, passo, escritorio, lead, id_turno))  # type: ignore[arg-type]
        self._fundo.add(tarefa)
        tarefa.add_done_callback(self._fundo.discard)

    # ------------------------------------------------------------------ turno
    # Reserva do lead no banco enquanto o turno roda: curta e renovada a cada RENOVAR_S pelo próprio turno. Se o
    # processo morrer (deploy, queda), ela vence em segundos e outro servidor retoma o lead.
    RESERVA_S = 90
    RENOVAR_S = 30.0
    # Motivos de falha da IA que costumam passar sozinhos: o turno é refeito depois (60 s e 300 s) antes de desistir.
    FALHAS_PASSAGEIRAS = ("provedor_fora_do_ar", "sem_conexao", "limite_de_uso")
    ESPERAS_NOVA_TENTATIVA_S = (60.0, 300.0)

    def _teto_do_turno(self) -> float:
        """Tempo máximo da IA num turno (todas as chamadas). AGENTESIA_TETO_TURNO_S, padrão 180 s."""
        try:
            return max(5.0, float(os.environ.get("AGENTESIA_TETO_TURNO_S", "180")))
        except ValueError:
            return 180.0

    async def _marcar_resposta(self, id_lead: str, quando: datetime | None) -> None:
        """Grava o prazo de resposta no banco (sobrevive a um reinício) e lembra o que este processo gravou."""
        await self.repo.marcar_resposta(id_lead, quando)
        if quando is None:
            self._prazos_gravados.pop(id_lead, None)
        else:
            self._prazos_gravados[id_lead] = quando

    async def _falta_para_responder(self, id_lead: str) -> float:
        """Quanto o prazo do banco passou do que este processo gravou (0 se não passou). O banco é a verdade: a mensagem
        nova pode ter caído em outro servidor, que adiou o prazo. Sem prazo próprio (reinício), compara com agora."""
        ler = getattr(self.repo, "responder_apos", None)
        if ler is None:
            return 0.0
        try:
            quando = await ler(id_lead)
        except Exception:                                    # sem o prazo do banco, segue com o do processo
            log.exception("falha ao ler o prazo de resposta do lead %s", id_lead)
            return 0.0
        if not quando:
            return 0.0
        meu = self._prazos_gravados.get(id_lead)
        falta = (quando - meu).total_seconds() if meu is not None else (quando - agora()).total_seconds()
        if falta > 1:
            self._prazos_gravados[id_lead] = quando          # o novo prazo passa a ser o deste processo também
        return max(0.0, falta)

    async def processar(self, id_lead: str, modo: str | None = None) -> cerebro.Saida | None:
        """Roda o turno do lead. Devolve a saída do cérebro, ou None se a IA não atendeu.

        Reserva o lead no banco antes: com dois servidores, só um responde; o outro tenta de novo em 15 s."""
        trava = self._travas.setdefault(id_lead, asyncio.Lock())
        async with trava:
            if modo == "laboratorio":
                return await self._processar_na_vez(id_lead, modo)
            async with self._turnos_simultaneos:         # teto de turnos ao mesmo tempo (o banco tem 10 conexões)
                return await self._processar_na_vez(id_lead, modo)

    async def _processar_na_vez(self, id_lead: str, modo: str | None) -> cerebro.Saida | None:
        if modo != "laboratorio":
            # A reserva e a leitura do prazo vão juntas (uma ida ao banco de espera em vez de duas).
            reservou, falta = await self._juntos(self.repo.reservar_lead(id_lead, self.RESERVA_S),
                                                 self._falta_para_responder(id_lead))
            if not reservou:
                self._agendar(id_lead, 15)
                return None
            if falta > 1:
                # O lead ainda está escrevendo (a mensagem nova pode ter chegado por outro servidor): espera o prazo.
                await self.repo.liberar_lead(id_lead)
                self._agendar(id_lead, falta)
                return None
        saida: cerebro.Saida | None = None
        batimento: asyncio.Task[None] | None = None
        if modo != "laboratorio":
            self._reservados.add(id_lead)
            if getattr(self.repo, "renovar_reserva", None):
                batimento = asyncio.create_task(self._manter_reserva(id_lead))
        try:
            for tentativa in range(self.config.max_reprocessos + 1):
                pode_descartar = tentativa < self.config.max_reprocessos \
                    and self._descartes.get(id_lead, 0) < self.config.max_reprocessos
                saida, repetir = await self._um_turno(id_lead, modo, pode_descartar=pode_descartar)
                if not repetir:
                    break
                if modo != "laboratorio" and (falta := await self._falta_para_responder(id_lead)) > 1:
                    self._agendar(id_lead, falta)        # mensagem nova de outro servidor: responde no prazo dela
                    break
        finally:
            if batimento is not None:
                batimento.cancel()
            self._reservados.discard(id_lead)
            if modo != "laboratorio":
                _, restantes = await self._juntos(self.repo.liberar_lead(id_lead),
                                                  self.repo.mensagens_pendentes(id_lead))
                if not restantes and id_lead not in self._prazos:
                    await self._marcar_resposta(id_lead, None)
        return saida

    CONCILIAR_ETIQUETA_S = 300
    _etiqueta_conciliada_em = float("-inf")

    async def retomar_pendentes(self) -> int:
        """Depois de um reinício (e a cada minuto): agenda de novo as respostas que ficaram esperando no banco e fecha os
        turnos que ficaram 'processando' (processo caiu no meio do envio), com evento e nota para a equipe."""
        await self._fechar_turnos_interrompidos()
        if religar := getattr(self.repo, "religar_pausas_vencidas", None):
            try:                                         # desativação com prazo que acabou: a IA volta sozinha
                await religar()
            except Exception:
                log.exception("falha ao religar as desativações vencidas")
        if religar_humanas := getattr(self.repo, "religar_pausas_humanas", None):
            try:                                         # pausa da equipe que venceu: a IA volta já (dono, 18/12)
                await religar_humanas()
            except Exception:
                log.exception("falha ao religar as pausas da equipe vencidas")
        conciliar = getattr(self.repo, "conciliar_etiqueta_pausada", None)
        if conciliar and time.monotonic() - self._etiqueta_conciliada_em >= self.CONCILIAR_ETIQUETA_S:
            self._etiqueta_conciliada_em = time.monotonic()
            try:                                         # "🟠 IA Pausada" presa (contrato assinado, encerrado na pausa)
                await conciliar()
            except Exception:
                log.exception("falha ao conciliar a etiqueta de IA pausada")
            if conciliar_card := getattr(self.repo, "conciliar_analise_manual", None):
                try:                                     # card na etapa "Análise Manual" x lead em análise (dono, 27/12)
                    await conciliar_card()
                except Exception:
                    log.exception("falha ao conciliar a etapa Análise Manual")
        retomados = 0
        for id_lead, quando in await self.repo.leads_aguardando():
            tarefa = self._esperas.get(id_lead)
            if id_lead in self._prazos or (tarefa is not None and not tarefa.done()):
                continue
            if (quando - agora()).total_seconds() > 60:
                # Prazo longe (IA desligada até 14:30): entra numa das próximas voltas. Sem dormir horas em memória,
                # religar antes pelo painel (que adianta o prazo no banco) é atendido na volta seguinte.
                continue
            self._agendar(id_lead, max(0.0, (quando - agora()).total_seconds()))
            retomados += 1
        return retomados

    TURNO_INTERROMPIDO_MIN = 10

    async def _fechar_turnos_interrompidos(self) -> None:
        fechar = getattr(self.repo, "fechar_turnos_interrompidos", None)
        if fechar is None:
            return
        try:
            interrompidos = await fechar(self.TURNO_INTERROMPIDO_MIN)
        except Exception:
            log.exception("falha ao fechar turnos interrompidos")
            return
        for item in interrompidos:                   # o update com returning garante: só um servidor avisa
            try:
                await self.repo.gravar_eventos(
                    id_escritorio=item["id_escritorio"], id_lead=item["id_lead"], id_turno=item["id_turno"], eventos=[{
                        "tipo": "turno_interrompido", "gravidade": "erro", "responsavel": "lawchat",
                        "descricao": self.texto_do_corte(item),
                        "detalhe": {k: item.get(k) for k in ("enviadas", "devolvidas", "novas")}}])
                # Sem nota no chat (26/11: "Parte da resposta não foi entregue" assustava): fica só em Erros.
            except Exception:
                log.exception("falha ao avisar o turno interrompido %s", item.get("id_turno"))

    @staticmethod
    def texto_do_corte(item: dict[str, Any]) -> str:
        """Texto do erro 'turno_interrompido' na tela de Erros: o que aconteceu, o que já saiu e o que a IA vai fazer."""
        partes = ["O servidor reiniciou (deploy ou queda) no meio da resposta da IA."]
        if item.get("enviadas", 1):
            partes.append("Parte da resposta já tinha saído e pode ter ficado pela metade: confira a conversa.")
        else:
            partes.append("Nenhuma mensagem da IA tinha saído: ela responde de novo agora, sozinha.")
        if item.get("novas"):
            partes.append(f"O lead mandou {item['novas']} mensagem(ns) nesse meio tempo: entram na resposta.")
        return " ".join(partes)

    async def _manter_reserva(self, id_lead: str) -> None:
        """Batimento do turno: renova a reserva do lead enquanto o turno roda (a IA pode levar minutos)."""
        while True:
            await asyncio.sleep(self.RENOVAR_S)
            await self._renovar_reserva(id_lead)

    async def encerrar(self, teto_s: float = 30.0) -> None:
        """Desligamento: espera os turnos e leituras de mídia em andamento terminarem (até `teto_s`) e cancela o resto.
        O que for cortado vira 'turno_interrompido' na varredura do próximo servidor."""
        vivas = [t for t in self._esperas.values() if not t.done()]
        vivas += [t for tarefas in self._midias.values() for t in tarefas if not t.done()]
        vivas += [t for t in self._fundo if not t.done()]
        if not vivas:
            await self._soltar_reservas()
            return
        feitas, restantes = await asyncio.wait(vivas, timeout=teto_s)
        for tarefa in restantes:
            tarefa.cancel()
        if restantes:
            await asyncio.gather(*restantes, return_exceptions=True)
            log.warning("desligamento: %d tarefa(s) de atendimento cortadas no meio", len(restantes))
        await self._soltar_reservas()

    async def _soltar_reservas(self) -> None:
        """Desligando: solta as reservas que este processo ainda segura, para o servidor novo retomar esses leads em
        segundos (e não esperar a reserva vencer). O turno cortado vira 'turno_interrompido' na varredura dele."""
        for id_lead in list(self._reservados):
            try:
                await self.repo.liberar_lead(id_lead)
                if await self.repo.mensagens_pendentes(id_lead):
                    await self.repo.marcar_resposta(id_lead, agora())
            except Exception:
                log.exception("desligamento: falha ao soltar a reserva do lead %s", id_lead)
        self._reservados.clear()

    # ------------------------------------------------------------------ mídia pendente (banco)
    MIDIA_RECENTE_S = 60.0                            # marca mais nova que isto: outro servidor pode estar lendo

    async def _adiar_pela_midia(self, lead: Lead, agente: Agente | None, pendentes: list[Any]) -> bool:
        """Mensagem do lead com leitura de mídia pendente no banco. Sem tarefa local (reinício): lê aqui mesmo, com
        teto. Marca recente sem tarefa local (outro servidor lendo): adia 10 s. Ainda pendente e dentro do teto
        (3 x espera_midia_s): adia 15 s em vez de responder com o marcador. Passou do teto: segue com o provisório."""
        marcadas = [m for m in pendentes if getattr(m, "midia_pendente_desde", None)]
        if not marcadas:
            return False
        espera = float(getattr(self.config, "espera_midia_s", 60))
        locais = any(not t.done() for t in self._midias.get(lead.id, set()))
        for m in marcadas:
            idade = (datetime.now(timezone.utc) - m.midia_pendente_desde).total_seconds()
            if locais:
                continue
            if idade < self.MIDIA_RECENTE_S:
                self._agendar(lead.id, 10)
                return True
            if idade < 3 * espera:
                evento = Evento("lead", id_externo=m.id_externo, tipo=m.tipo, texto=m.texto, texto_extraido=m.texto_extraido,
                                url_midia=getattr(m, "url_midia", None), bruto=None)
                try:
                    await asyncio.wait_for(self._ler_midia(m.id, lead, agente, evento), timeout=espera)
                except asyncio.TimeoutError:
                    log.warning("leitura de mídia refeita no turno passou de %.0f s (mensagem %s)", espera, m.id)
        pendentes_agora = await self.repo.mensagens_pendentes(lead.id)
        ainda = [m for m in pendentes_agora if getattr(m, "midia_pendente_desde", None)]
        if not ainda:
            return False
        if all((datetime.now(timezone.utc) - m.midia_pendente_desde).total_seconds() >= 3 * espera for m in ainda):
            limpar = getattr(self.repo, "limpar_midia_pendente", None)
            for m in ainda:
                if limpar:
                    await limpar(m.id)                   # passou do teto: o turno segue com o texto provisório
            return False
        self._agendar(lead.id, 15)
        return True

    async def _reparar_etapa(self, lead: Lead, agente: Agente | None) -> Lead:
        """Lead criado quando o canal ainda não tinha agente (ou com etapa que não é do agente do canal): passa para o
        agente do canal, na etapa principal. Sem isso ficava em 'agente_sem_etapa' para sempre."""
        if agente is None or (lead.id_agente == agente.id and lead.id_etapa is not None):
            return lead                              # etapa de fora da lista (ex.: terminal) não é reparada aqui
        if lead.motivo_estado == MOTIVO_ARQUIVADO:
            # 13/12: lead arquivado na troca de produto fica como estava (agente e etapa antigos, para a equipe ver de
            # onde veio). O reparo passava o arquivado para o agente novo a cada mensagem, e a IA nem responde ele.
            return lead
        principal = agente.principal()
        if principal is None:
            return lead
        try:
            await self.repo.atualizar_lead(lead.id, id_agente=agente.id, id_etapa=principal.id)
            await self._evento(lead.id_escritorio, lead.id, None, "etapa_reparada", "info", "lawchat",
                               f"O lead estava sem agente ou com etapa de outro agente: foi para a etapa "
                               f"{principal.codigo} do agente {agente.nome}.")
        except Exception:
            log.exception("falha ao reparar a etapa do lead %s", lead.id)
            return lead
        lead.id_agente, lead.id_etapa = agente.id, principal.id
        return lead

    # ------------------------------------------------------------------ turno
    async def _um_turno(self, id_lead: str, modo: str | None, pode_descartar: bool) -> tuple[cerebro.Saida | None, bool]:
        """Um turno, medido: a duração de cada passo e as idas ao banco vão em resposta["tempos"] (app/tempos.py)."""
        _medicao, ficha = tempos.comecar()
        try:
            return await self._um_turno_medido(id_lead, modo, pode_descartar)
        finally:
            tempos.terminar(ficha)

    async def _um_turno_medido(self, id_lead: str, modo: str | None,
                               pode_descartar: bool) -> tuple[cerebro.Saida | None, bool]:
        with tempos.passo("esperar_midias"):
            await self._esperar_midias(id_lead)          # arquivo do lead lido antes de a IA responder
        with tempos.passo("carregar_contexto"):
            # Leituras independentes juntas: cada ida ao banco custa ~200 ms em produção.
            lead, pendentes = await self._juntos(self.repo.lead(id_lead), self.repo.mensagens_pendentes(id_lead))
            if not lead or not pendentes:
                return None, False
            escritorio, agente = await self._juntos(self.repo.escritorio(lead.id_escritorio),
                                                    self.repo.agente_do_canal(lead.id_canal))
            assert escritorio is not None
            historico: list[Any] | None = None
            if modo != "laboratorio":
                if await self._adiar_pela_midia(lead, agente, pendentes):
                    return None, False
                # Releitura das pendentes (textos lidos agora), reparo da etapa e o histórico do turno, juntos. O histórico
                # serve à conferência "a equipe falou por último" (as 20 últimas), às travas (as 40) e ao prompt (todas).
                relidas, lead, historico = await self._juntos(
                    self.repo.mensagens_pendentes(id_lead), self._reparar_etapa(lead, agente),
                    self.repo.historico(id_lead, memoria.CONVERSA_INTEIRA))
                pendentes = relidas or pendentes

            # A pausa venceu: a IA volta (sem nota; a etiqueta "🟠 IA Pausada" sai, dono 18/12).
            lead = await self._religar_se_venceu(lead)
            if modo != "laboratorio":
                lead = await self._voltou_do_engano(escritorio, agente, lead, pendentes, historico)
        return await self._um_turno_decidir(escritorio, agente, lead, pendentes, historico, modo, pode_descartar)

    async def _um_turno_decidir(self, escritorio: Escritorio, agente: Agente | None, lead: Lead, pendentes: list[Any],
                                historico: list[Any] | None, modo: str | None,
                                pode_descartar: bool) -> tuple[cerebro.Saida | None, bool]:
        id_lead = lead.id
        if modo != "laboratorio" and lead.estado == "pausado" and lead.motivo_estado in ("desativada_pela_equipe",
                                                                                          "rajada") \
                and lead.pausado_ate:
            # IA desligada pela equipe até um horário: a mensagem fica guardada e a IA responde quando o prazo acabar
            # (retomar_pendentes religa e agenda). Responder agora passaria por cima da equipe. Pausa por rajada (1 h):
            # o mesmo, sem nota (a da rajada já foi); antes, o turno em silêncio "gastava" as mensagens e a última
            # ficava sem resposta depois da pausa (14/12, Elson).
            await self._marcar_resposta(id_lead, lead.pausado_ate)
            if lead.motivo_estado == "desativada_pela_equipe":
                await self._nota_ia_desativada(escritorio, agente, lead, modo)
            return None, False
        etapa = agente.etapa_por_id(lead.id_etapa) if agente else None
        modo = modo or (agente.modo if agente else "teste")
        fora_do_horario = None
        if modo == "producao":
            from app import horario
            fora_do_horario, abre_em = horario.decidir(escritorio.config)
            if fora_do_horario == "fora_do_horario" and abre_em \
                    and await self._janela_fecha_antes(lead, pendentes, abre_em):
                # Número oficial: depois de 24 h da última mensagem do lead, só modelo aprovado. Segurar a resposta
                # até segunda-feira faria a Helena aceitar e a Meta recusar, sem ninguém saber. Silêncio com nota.
                fora_do_horario = "janela_fechada"
            if fora_do_horario == "fora_do_horario" and abre_em:
                # Segura a mensagem: a resposta fica marcada no banco para a hora em que o escritório abre.
                await self._marcar_resposta(id_lead, abre_em)
                self._agendar(id_lead, max(1.0, (abre_em - agora()).total_seconds()))
                if not self._por_que_nao_atende(escritorio, agente, lead, etapa, modo):
                    # Uma nota por abertura (as mensagens seguintes até lá não repetem): a equipe sabe quando ela responde.
                    await self._nota_segura(escritorio, lead, f"{lead.id}:nota:fora_do_horario:{abre_em:%Y%m%d%H%M}",
                                            self.NOTA_FORA_DO_HORARIO.format(quando=self._quando(escritorio, abre_em)))
                return None, False
        if modo != "laboratorio" and lead.estado == "ativo" and not fora_do_horario \
                and await self._equipe_falou_por_ultimo(id_lead, pendentes, historico):
            fora_do_horario = "equipe_respondeu"     # guardadas na desativação e já respondidas pela equipe: silêncio
        if modo != "laboratorio" and lead.estado == "ativo" and not fora_do_horario \
                and self._equipe_atendendo(sorted([*(historico or []), *pendentes],
                                                  key=lambda m: m.enviada_em or agora()),
                                           self._horas_equipe_atendendo(agente), await self._religada_em(lead.id)):
            fora_do_horario = "equipe_atendendo"     # a equipe está conduzindo a conversa: a IA não fala por cima
        abrir =self.repo.abrir_turno(lead=lead, modo=modo, etapa_antes=etapa.codigo if etapa else None)
        preparo: dict[str, Any] | None = None
        if self._por_que_nao_atende(escritorio, agente, lead, etapa, modo) or fora_do_horario:
            id_turno = await abrir                   # a IA não atende: nada mais a ler
        else:
            # Abre o turno e, junto, confere o saldo e lê o que o prompt precisa (fatos, ficha, base, contrato). Erro de
            # leitura fica guardado e sobe dentro do turno aberto (mesmo caminho de antes: turno fecha como 'erro').
            with tempos.passo("carregar_contexto"):
                assert agente is not None
                id_turno, preparo = await self._juntos(abrir, self._ler_para_o_turno(escritorio, agente, lead, historico))
        ids_lote = [m.id for m in pendentes]
        try:
            return await self._turno_aberto(escritorio, agente, lead, etapa, modo, fora_do_horario, pendentes, ids_lote,
                                            id_turno, pode_descartar, preparo=preparo)
        except Exception as erro:
            # Erro inesperado (dado ruim, bug, banco): o turno fecha como 'erro', as mensagens saem da fila (sem laço a
            # cada minuto pagando IA) e a equipe recebe evento e nota para responder manualmente.
            await self._turno_quebrou(escritorio, lead, id_turno, ids_lote, erro)
            if modo == "laboratorio":
                raise
            return None, False

    async def _turno_quebrou(self, escritorio: Escritorio, lead: Lead, id_turno: str, ids_lote: list[str],
                             erro: Exception) -> None:
        log.error("erro inesperado no turno %s do lead %s", id_turno, lead.id, exc_info=erro)
        nome = type(erro).__name__
        partes_que_sairam = getattr(erro, "depois_do_envio", None)
        # Depois do envio não há o que tentar de novo (a mensagem já foi respondida): é erro de verdade, com evento e nota.
        if partes_que_sairam is None and nome in self.ERROS_PASSAGEIROS_DO_BANCO and self._passageiros.get(lead.id, 0) < self.TENTATIVAS_BANCO:
            # 09/12 (17:28-17:49): o banco ficou só-leitura uns 20 min e 5 leads ficaram sem resposta. Erro passageiro
            # do banco não descarta as mensagens: elas seguem esperando resposta e a IA tenta de novo em 1 minuto.
            self._passageiros[lead.id] = self._passageiros.get(lead.id, 0) + 1
            try:
                await self.repo.fechar_turno(id_turno, situacao="erro", motivo=f"banco_passageiro:{nome}",
                                             etapa_depois=None, contexto=None, resposta=None)
                if getattr(erro, "nada_saiu", False) and (devolver := getattr(self.repo, "devolver_do_turno", None)):
                    # O erro veio depois de as mensagens entrarem no turno e antes do envio: sem devolver, a nova
                    # tentativa não achava nada para responder e o lead ficava sem resposta, sem aviso nenhum.
                    await devolver(id_turno)
                    await self._marcar_resposta(lead.id, agora() + timedelta(seconds=self.ESPERA_BANCO_S))
            except Exception:
                log.exception("banco ainda sem escrita ao fechar o turno %s", id_turno)
            self._agendar(lead.id, self.ESPERA_BANCO_S)
            return
        try:
            if chamadas := list(getattr(erro, "chamadas", None) or []):
                await self.repo.gravar_chamadas(id_escritorio=escritorio.id, id_turno=id_turno, chamadas=chamadas)
                self._consumo.somar(escritorio.id, sum(c.custo_usd or 0 for c in chamadas))
        except Exception:
            log.exception("falha ao gravar as chamadas do turno quebrado %s", id_turno)
        # Cada passo no próprio try, o aviso primeiro: uma linha travada em marcar_no_turno engolia o evento e a nota.
        try:
            detalhe = detalhe_do_erro(erro)          # tipo, módulo, linha e status: a tela Execuções classifica
            await self.repo.gravar_eventos(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, eventos=[{
                "tipo": "erro_no_turno", "gravidade": "critico", "responsavel": "lawchat", "detalhe": detalhe,
                "descricao": f"Erro inesperado no turno da IA ({nome}). " + (
                    "A resposta saiu, mas o resto do turno (etapa, contrato, follow-up, passagem para a equipe) pode não "
                    "ter sido gravado." if partes_que_sairam else "O lead ficou sem resposta.")}])
        except Exception:
            log.exception("falha ao registrar o evento do turno quebrado %s", id_turno)
        await self._nota_de_problema(escritorio, lead, "turno_incompleto" if partes_que_sairam else "ia_nao_respondeu",
                                     f"erro interno: {nome}", inteiro=True)      # nunca levanta
        try:
            await self.repo.fechar_turno(id_turno, situacao="erro", motivo=f"erro_interno:{nome}", etapa_depois=None,
                                         contexto=None, resposta=None)
        except Exception:
            log.exception("falha ao fechar o turno quebrado %s", id_turno)
        try:
            await self.repo.marcar_no_turno(ids_lote, id_turno)
            self._passageiros.pop(lead.id, None)
        except Exception:
            # As mensagens seguem na fila: com o prazo no banco a varredura recomeçaria um turno pago por minuto. Sem prazo,
            # quem retoma é o vigia (lead sem resposta: no máximo 3 vezes, de 30 em 30 min, e depois avisa).
            log.exception("falha ao tirar da fila as mensagens do turno quebrado %s", id_turno)
            try:
                await self._marcar_resposta(lead.id, None)
            except Exception:
                log.exception("falha ao tirar o prazo de resposta do lead %s", lead.id)
        self._descartes.pop(lead.id, None)
        self._falhas_ia.pop(lead.id, None)

    async def _turno_aberto(self, escritorio: Escritorio, agente: Agente | None, lead: Lead, etapa: Any, modo: str,
                            fora_do_horario: str | None, pendentes: list[Any], ids_lote: list[str], id_turno: str,
                            pode_descartar: bool, preparo: dict[str, Any] | None = None
                            ) -> tuple[cerebro.Saida | None, bool]:
        id_lead = lead.id
        # Primeira conferência: a IA pode atender este lead?
        motivo = self._por_que_nao_atende(escritorio, agente, lead, etapa, modo) or fora_do_horario
        if not motivo and modo != "laboratorio" and await self._assinou_pela_equipe(lead.id):
            # Auditoria de 20/12 (Sousa & Costa b648ea57): a cliente assinou pelo link que a equipe mandou, a equipe
            # confirmou, mas a etapa ficou em "contratos". No dia seguinte a IA refez as perguntas, mostrou os dados e
            # disse "Estamos gerando o seu contrato". Assinou (conferido na ZapSign, pela auditoria ou card em
            # "assinado"): é cliente, a IA não atende, como na etapa de contrato assinado.
            motivo = "etapa_terminal"
        if not motivo:                               # vale também no modo teste: teste também gasta
            motivo = self._valor(preparo["consumo"]) if preparo else await self._conferir_consumo(escritorio)
        if motivo:
            volta = lead.pausado_ate if (motivo == "lead_pausado" and lead.motivo_estado == "humano_assumiu"
                                         and modo != "laboratorio") else None
            if volta:
                # Dono (16/12, Viana CCIA-2973): o lead escreveu durante a pausa da equipe. A mensagem fica pendente e,
                # quando a pausa vence, a IA responde (se a equipe responder antes, o turno fica em "equipe_respondeu").
                # A varredura de cada minuto (retomar_pendentes) pega o prazo gravado no banco: nada fica em memória.
                await self._marcar_resposta(id_lead, max(volta, agora()) + timedelta(seconds=30))
            else:
                await self.repo.marcar_no_turno(ids_lote, id_turno)
            await self.repo.fechar_turno(id_turno, situacao="silencio", motivo=motivo,
                                         etapa_depois=etapa.codigo if etapa else None, contexto=None, resposta=None)
            self._descartes.pop(id_lead, None)
            if registro := self.SEM_ATENDIMENTO.get(motivo):
                # A IA não atende, mas registra assim mesmo: evento na central e nota no chat (quando há modelo).
                gravidade, responsavel, descricao = registro
                await self._evento(escritorio.id, lead.id, id_turno, motivo, gravidade, responsavel,
                                   descricao.format(etapa=etapa.codigo if etapa else "-"))
                if not (motivo in self.SO_QUEM_ELA_ATENDERIA and self._fora_do_teste(escritorio, agente, lead)):
                    if motivo == "agente_pausado" and agente:
                        await self._nota_de_problema(escritorio, lead, motivo, agente.nome, inteiro=True)
                    else:
                        await self._nota_de_problema(escritorio, lead, motivo, motivo)
                if motivo == "etapa_terminal" and (aviso := await self._corrigiu_depois_de_assinar(lead, pendentes)):
                    await self._nota_de_problema(escritorio, lead, "contrato_de_outro_caso", aviso, inteiro=True)
            elif motivo == "lead_encerrado" and (aviso := await self._corrigiu_depois_de_assinar(lead, pendentes)):
                await self._nota_de_problema(escritorio, lead, "contrato_de_outro_caso", aviso, inteiro=True)
            elif motivo == "lead_pausado" and lead.motivo_estado == self.DESATIVADA_PELA_EQUIPE:
                await self._nota_ia_desativada(escritorio, agente, lead, modo)
            elif motivo == "horario_da_equipe":
                # Modo "só fora do horário": no horário quem atende é a equipe. Uma nota por conversa por dia.
                await self._nota_segura(escritorio, lead, f"{lead.id}:nota:horario_da_equipe:{self._dia(escritorio)}",
                                        self.NOTA_HORARIO_DA_EQUIPE)
            return None, False
        if modo != "laboratorio" and preparo:
            self._avisar_credito(escritorio, lead, preparo.get("credito"))
        assert agente is not None and etapa is not None

        with tempos.passo("carregar_contexto"):
            entrada = await self._montar_entrada(escritorio, agente, lead, etapa.codigo, pendentes, lidos=preparo)
        # Caderno das chamadas de IA do turno, fora do cérebro: se o teto do turno cortar no meio, as chamadas já pagas
        # (extrator, auditor...) ainda são gravadas e cobradas (antes sumiam junto com a tarefa cancelada).
        caderno = ModeloQueAnota(self.modelo)
        try:
            with tempos.passo("ia_total"):           # extrator + auditor + agente (+ correção), detalhados no cérebro
                saida = await asyncio.wait_for(cerebro.processar(caderno, entrada), timeout=self._teto_do_turno())
        except asyncio.TimeoutError:
            # A IA pendurou (conexão lenta): falha do modelo, pelo mesmo caminho das outras (evento e nota).
            saida = cerebro._falha(cerebro.Saida(etapa_antes=entrada.etapa, etapa_depois=entrada.etapa,
                                                 fatos_depois=dict(entrada.fatos)),
                                   "turno", ErroModelo("sem_conexao", f"a IA passou de {self._teto_do_turno():.0f} s"))
            saida.chamadas = list(caderno.chamadas) + list(saida.chamadas)
        pronta_em = asyncio.get_running_loop().time()      # a resposta existe: a pausa de digitação conta daqui
        with tempos.passo("conferencia"):
            await self._depois_da_busca(agente, entrada, saida)     # custo do embedding da consulta entra no consumo
            self._classificar_falha_da_ia(saida)
            if saida.situacao == "respondido" and not saida.mensagens and not saida.estado_lead:
                saida.eventos.append({"tipo": "resposta_vazia", "gravidade": "erro", "responsavel": "lawchat",
                                      "descricao": "A IA devolveu uma resposta vazia.", "detalhe": {}})
            # As chamadas pagas são gravadas junto da segunda conferência (chegou mensagem nova? o atendente assumiu? a
            # etapa mudou?): três idas ao banco ao mesmo tempo.
            _, agora_pendentes, lead_agora = await self._juntos(
                self.repo.gravar_chamadas(id_escritorio=escritorio.id, id_turno=id_turno, chamadas=saida.chamadas),
                self.repo.mensagens_pendentes(id_lead), self.repo.lead(id_lead))
        self._consumo.somar(escritorio.id, sum(c.custo_usd or 0 for c in saida.chamadas))

        if await self._tentar_de_novo_depois(escritorio, lead, id_turno, saida, modo):
            return None, False
        self._formato_invalido(entrada, saida)              # B3: fora do formato vira mensagem fixa + equipe

        if lead_agora and lead_agora.estado != "ativo":
            if lead_agora.motivo_estado == "rajada" and lead_agora.pausado_ate:
                # A rajada chegou no meio do turno: o lote continua esperando e a IA responde quando a pausa acabar.
                await self._marcar_resposta(id_lead, lead_agora.pausado_ate)
            else:
                await self.repo.marcar_no_turno(ids_lote, id_turno)
            await self._fechar(id_turno, saida, "descartado", "estado_mudou:" + (lead_agora.motivo_estado or lead_agora.estado))
            return None, False
        if lead_agora and lead_agora.id_etapa != lead.id_etapa:
            # Outro processo (contrato gerado, troca pela fila) mudou a etapa enquanto a IA pensava: a resposta foi
            # pensada pelo agente da etapa antiga. O próximo turno relê a etapa.
            if not pode_descartar:
                await self.repo.marcar_no_turno(ids_lote, id_turno)
            await self._fechar(id_turno, saida, "descartado", "etapa_mudou")
            return None, pode_descartar
        novas_no_meio = [m for m in agora_pendentes if m.id not in set(ids_lote)]
        if pode_descartar and novas_no_meio and saida.situacao == "respondido" and saida.mensagens \
                and so_cortesia(novas_no_meio):
            # Auditoria de 11/12: resposta pronta (e paga) jogada fora porque o lead mandou só "ok", "obrigado", 👍
            # no meio. Cortesia não muda a resposta: ela vai assim mesmo e a cortesia entra neste turno.
            ids_lote = ids_lote + [m.id for m in novas_no_meio]
        elif pode_descartar and len(agora_pendentes) > len(pendentes):
            await self._fechar(id_turno, saida, "descartado", "chegou_mensagem_nova")
            self._descartes[id_lead] = self._descartes.get(id_lead, 0) + 1
            # Quem responde é a espera da mensagem nova (o lead ainda pode estar digitando). Só repete aqui quando a
            # mensagem nova caiu em outro servidor (sem prazo neste processo).
            return None, id_lead not in self._prazos

        # Grava o que o turno decidiu e envia.
        self._descartes.pop(id_lead, None)
        self._falhas_ia.pop(id_lead, None)
        with tempos.passo("gravacoes"):
            await self._juntos(self.repo.marcar_no_turno(ids_lote, id_turno),
                               self._limitar_trocas(entrada, lead, saida))   # B7: no máximo 4 trocas da IA por lead em 24 h
        if saida.estado_lead == "pausado":
            self._por_ficha(agente, entrada, saida)         # B2: ficha do caso em toda passagem para humano
        saida.contexto["partes_entregues"] = 0
        if pode_descartar:
            self._vistas_na_conferencia[id_turno] = {m.id for m in agora_pendentes}
        try:
            feito = await self._gravar_e_enviar(escritorio, agente, lead, etapa, modo, entrada, saida, id_turno,
                                                pronta_em=pronta_em)
            # Só o turno que chegou ao fim zera a conta: zerando antes de gravar (onde o banco costuma falhar), o limite
            # nunca chegava e o lead gerava um turno pago por minuto, sem fim e sem aviso.
            self._passageiros.pop(id_lead, None)
            return feito
        except Exception as erro:
            if not saida.contexto.get("partes_entregues") and not saida.contexto.get("envio_feito"):
                await self._desfazer_turno(escritorio, lead, id_turno, saida)
                erro.nada_saiu = True                    # type: ignore[attr-defined]  (_turno_quebrou devolve as mensagens)
            else:
                erro.depois_do_envio = int(saida.contexto.get("partes_entregues") or 0)      # type: ignore[attr-defined]
            raise
        finally:
            self._vistas_na_conferencia.pop(id_turno, None)

    async def _gravar_e_enviar(self, escritorio: Escritorio, agente: Agente, lead: Lead, etapa: Any, modo: str,
                               entrada: cerebro.Entrada, saida: cerebro.Saida, id_turno: str,
                               pronta_em: float | None = None) -> tuple[cerebro.Saida | None, bool]:
        id_lead = lead.id
        self._guardar_link_de_avaliacao(agente, entrada, saida)   # link do Google: uma vez e nunca a desqualificado
        # Gravações antes do envio (fatos, troca de etapa, renovação da reserva) e as leituras do envio (canal, token),
        # todas juntas: elas correm enquanto a pausa de digitação da 1ª parte já conta (pronta_em). Uma falha em fatos ou
        # etapa ainda impede o envio (o turno é desfeito com tudo parado: _juntos espera todas terminarem).
        escritas: list[Any] = []
        if saida.fatos_novos:
            escritas.append(self.repo.gravar_fatos(lead=lead, id_turno=id_turno, fatos=saida.fatos_novos))
        campos: dict[str, Any] = {}
        nova_etapa = agente.etapa(saida.etapa_depois)
        if saida.etapa_depois != saida.etapa_antes:
            if nova_etapa:
                campos["id_etapa"] = nova_etapa.id
            else:
                saida.eventos.append({"tipo": "etapa_nao_cadastrada", "gravidade": "erro", "responsavel": "cadastro",
                                      "descricao": f"O agente não tem a etapa {saida.etapa_depois}.", "detalhe": {}})
        if "id_etapa" in campos:
            # A troca de etapa é gravada antes do envio: um reinício no meio do envio não volta o lead para a etapa antiga.
            escritas.append(self.repo.atualizar_lead(lead.id, id_etapa=campos.pop("id_etapa")))
            trocou_etapa = True
        else:
            trocou_etapa = False
        if not saida.mensagens:
            with tempos.passo("gravacoes"):
                await self._juntos(*escritas)
        if saida.estado_lead:
            campos.update(estado=saida.estado_lead, motivo_estado=saida.motivo_estado, pausado_ate=None)

        if saida.mensagens:
            # A frase de entrada de outro agente ("Maravilha!…") sai sempre sozinha, numa mensagem só dela.
            papeis_cfg = ((agente.config.get("catalogo") or {}).get("papeis") or {})
            saida.mensagens = formatador.isolar_frases(
                saida.mensagens, [str((c or {}).get("mensagem_troca") or "") for c in papeis_cfg.values() if isinstance(c, dict)])
            # Tamanho das mensagens escolhido no agente (Curtas/Médias/Longas/Uma só): reparte os textos nesse tamanho.
            tamanho = int(agente.config.get("caracteres_por_mensagem") or 0)
            if tamanho > 0:
                saida.mensagens = formatador.redividir(saida.mensagens, tamanho)
            # Teto de balões por turno (agente.config["max_baloes"], padrão 5): 9 balões de até 8 s parecem robô.
            # Com tamanho escolhido, juntar nunca passa desse tamanho (pode sobrar balão: conteúdo nunca é cortado).
            saida.mensagens = formatador.juntar_excedente(
                saida.mensagens, teto=int(agente.config.get("max_baloes") or formatador.TETO_DE_BALOES),
                limite=tamanho if tamanho > 0 else formatador.LIMITE_DO_BALAO_JUNTADO)
            if modo != "laboratorio" and getattr(self.repo, "renovar_reserva", None):
                escritas.append(self._renovar_reserva(id_lead))  # o envio (pausas de digitação) não deixa a reserva vencer
            de_verdade = modo != "laboratorio" and self.helena is not None
            with tempos.passo("gravacoes"):
                _, canal, token = await self._juntos(
                    self._juntos(*escritas), self.repo.canal(lead.id_canal),
                    self._token_helena(escritorio) if de_verdade else self._nada(None))
            # Canal e token já lidos e o instante da resposta pronta vão por fora da assinatura de _enviar (os testes
            # trocam _enviar por uma função com a assinatura antiga).
            self._preparo_do_envio[id_turno] = ((canal, token), pronta_em)
            if de_verdade and lead.id_sessao_helena and not any(m.get("autor") == "você" for m in entrada.historico):
                # Primeira resposta da IA a este lead: a nota "Atendimento iniciado" vai ANTES da 1ª parte (_enviar).
                self._nota_antes_do_envio[id_turno] = (f"{lead.id}:nota:atendimento_iniciado",
                                                       self._texto_atendimento_iniciado(escritorio, agente, entrada, saida))
            try:
                with tempos.passo("envio"):
                    completo, entregues = await self._enviar(escritorio, agente, lead, id_turno, saida, modo)
            finally:
                self._preparo_do_envio.pop(id_turno, None)
                self._nota_antes_do_envio.pop(id_turno, None)
            if entregues:
                campos["ultima_resposta_ia_em"] = agora()
            elif trocou_etapa:
                # Nada chegou ao lead (Helena fora, sem token): ele não ouviu a frase de troca. Fica na etapa antiga.
                await self.repo.atualizar_lead(lead.id, id_etapa=lead.id_etapa)
                saida.eventos.append({"tipo": "troca_sem_entrega", "gravidade": "aviso", "responsavel": "provedor",
                                      "descricao": f"A IA ia trocar a etapa ({saida.etapa_antes} → {saida.etapa_depois}), "
                                                   "mas nenhuma parte da resposta foi entregue: o lead ficou na etapa "
                                                   f"{saida.etapa_antes}.", "detalhe": {}})
                saida.etapa_depois = saida.etapa_antes
                trocou_etapa = False
            if not completo:
                # O atendente assumiu no meio do envio: a pausa dele vale (o estado da saída não passa por cima dela).
                for chave in ("estado", "motivo_estado", "pausado_ate"):
                    campos.pop(chave, None)
        saida.contexto["envio_feito"] = True                 # daqui em diante o turno não é mais desfeito (B7)
        if campos:
            await self._insistir(lambda: self.repo.atualizar_lead(lead.id, **campos))
        if trocou_etapa:
            # Histórico de trocas de etapa (quem trocou, de onde para onde e por quê), na central de eventos.
            catalogo_ctx = saida.contexto.get("catalogo") or {}
            saida.eventos.append({"tipo": "etapa_trocada", "gravidade": "info", "responsavel": "lawchat",
                                  "descricao": f"Etapa do lead: {saida.etapa_antes} → {saida.etapa_depois}.",
                                  "detalhe": {"de": saida.etapa_antes, "para": saida.etapa_depois,
                                              "origem": catalogo_ctx.get("origem_destino") or "ia",
                                              "id_turno": id_turno, "motivo": saida.motivo}})
        # Depois do envio: cada passo isolado (um que falha não impede os outros nem o fechamento do turno) e todos ao
        # mesmo tempo (antes, um atrás do outro: ~25 idas ao banco em fila). Continuam dentro do turno, com o lead
        # reservado: um follow-up agendado depois da próxima mensagem do lead (que cancela os follow-ups) seria errado.
        def seguro(nome: str, passo: Any) -> Any:
            return self._passo_seguro(nome, passo, escritorio, lead, id_turno)

        passos = [seguro("contrato", self._acoes_do_contrato(escritorio, agente, lead, id_turno, saida, modo)),
                  seguro("automacoes", self._automacoes(escritorio, agente, lead, id_turno, entrada, saida, modo))]
        parou_antes_de_tudo = bool(saida.contexto.get("envio_interrompido")) and not saida.contexto.get("partes_entregues")
        if saida.mensagens and modo != "laboratorio" and not parou_antes_de_tudo:
            # O relógio do follow-up começa na última resposta da IA (envio parado antes da 1ª parte: nada saiu).
            passos.append(seguro("followup", self._agendar_followup(lead.id, saida)))
            # 20+ mensagens antigas fora da janela sem resumo: refaz a ficha pela fila (não atrasa nem derruba nada).
            passos.append(seguro("resumo", memoria.pedir_resumo_se_preciso(
                self.repo, id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, comeco=entrada.comeco_conversa)))
        elif saida.contexto.get("despedida_ja_dada") and modo != "laboratorio":
            # A mensagem do lead cancelou o follow-up e a IA não respondeu (22/12): ele volta a ser marcado.
            passos.append(seguro("followup", self._agendar_followup(lead.id, saida)))
        passos.append(seguro("lacuna", self._registrar_lacuna(escritorio, agente, lead, id_turno, saida)))
        if (modo != "laboratorio" and saida.estado_lead == "pausado" and lead.estado == "ativo"
                and (enfileirar := getattr(self.repo, "enfileirar_acoes", None))):
            # Teste do dono (30/11): a IA saiu da conversa por um aviso (sinal, análise da equipe, pediu pessoa) e o
            # contato ficou sem a etiqueta "🤖 IA Desativada". Agora toda pausa da LawChat põe a etiqueta, e tirar a
            # etiqueta religa (ia_controle.PAUSAS_DA_LAWCHAT). A chave com ":ia:" faz o eco do webhook ser ignorado.
            from app import ia_controle
            passos.append(seguro("etiqueta_ia_desativada", enfileirar(
                id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno,
                acoes=[{"tipo": "etiquetar", "chave_unica": f"{lead.id}:ia:pausa:{id_turno}:etiqueta",
                        "dados": {"adicionar": [ia_controle.ETIQUETA_ANALISE], "remover": []}}])))
        if (modo != "laboratorio" and saida.motivo_estado == "engano" and saida.estado_lead == "encerrado"
                and (enfileirar := getattr(self.repo, "enfileirar_acoes", None))):
            # Dono, 20/12: "quem falar isso, colocar tag, não responde e ignora". A IA fica calada e o contato ganha a
            # etiqueta "🤷 Engano" (uma vez por lead).
            passos.append(seguro("etiqueta_engano", enfileirar(
                id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno,
                acoes=[{"tipo": "etiquetar", "chave_unica": f"{lead.id}:engano:etiqueta",
                        "dados": {"adicionar": [automacoes.ETIQUETA_ENGANO], "remover": []}}])))
        notas = []
        provedor_interno = bool(set((saida.motivo or "").split(":")) & self.FALHAS_INTERNAS_DO_PROVEDOR)
        for evento in saida.eventos:
            if self._automacao_ja_anota(agente, evento["tipo"], saida.etapa_depois):
                continue                                 # a nota configurada pelo escritório já vai: sem nota dobrada
            if provedor_interno and evento["tipo"] in ("ia_nao_respondeu", "ia_sem_credito") \
                    and self._chave_do_servidor(saida):
                continue                                 # conta da LawChat sem crédito/limite/chave: nada no chat do cliente
                                                         # (com a chave do próprio escritório, a nota é dele e segue)
            # Sinal que só avisa (pausa=False: deficiência auditiva, mais de um beneficiário): a IA segue na conversa,
            # então a nota não pode dizer que ela saiu nem leva a ficha de passagem.
            sem_pausa = (evento.get("detalhe") or {}).get("pausa") is False
            ficha_do_caso = saida.ficha if self._e_passagem(evento["tipo"]) and not sem_pausa else None
            if evento["tipo"] == "sinal_contrato_manual" and (por_que := saida.contexto.get("motivo_do_contrato")):
                # Contrato que o sistema passou para a equipe (curador, não decide por si): a nota diz por quê, antes da ficha.
                ficha_do_caso = "📄 Por que o contrato é da equipe: " + por_que + ("\n\n" + ficha_do_caso if ficha_do_caso else "")
            notas.append((evento["tipo"], evento.get("descricao") or "", ficha_do_caso, sem_pausa))

        async def eventos_e_notas() -> None:
            # Os eventos antes das notas: a nota repetida conta as ocorrências do problema na tabela de eventos.
            await seguro("eventos", self.repo.gravar_eventos(
                id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, eventos=saida.eventos))
            await _em_paralelo(*(self._nota_de_problema(escritorio, lead, tipo, descricao, ficha=ficha, sem_pausa=sem_pausa)
                                 for tipo, descricao, ficha, sem_pausa in notas))
        passos.append(eventos_e_notas())
        if modo != "laboratorio" and saida.contexto.get("partes_entregues") \
                and not any(m.get("autor") == "você" for m in entrada.historico):
            # Primeira resposta da IA a este lead (lead novo ou número de teste zerado): nota interna, uma vez por lead.
            passos.append(seguro("nota_atendimento_iniciado", self._nota_interna(
                escritorio, lead, f"{lead.id}:nota:atendimento_iniciado",
                self._texto_atendimento_iniciado(escritorio, agente, entrada, saida))))
        if modo != "laboratorio" and saida.contexto.get("partes_entregues") \
                and sum(m.get("autor") == "você" for m in entrada.historico) < 8:
            # 16/12 (Viana "jose carlos"): a 1ª resposta foi cortada por um deploy, as partes saíram pela retomada e a
            # etiqueta do agente nunca entrou. Nas primeiras respostas ela é conferida de novo (a chave única da ação
            # impede repetir).
            passos.append(seguro("etiqueta_do_agente", self._etiqueta_do_agente(escritorio, agente, lead)))
        if modo != "laboratorio" and lead.id_sessao_helena:
            passos.append(seguro("nota_dados_contrato", self._nota_dados_contrato(escritorio, agente, lead, saida)))
        with tempos.passo("pos_envio"):
            await _em_paralelo(*passos)              # cada um já se protege; no máximo 3 ao mesmo tempo
        if (modo != "laboratorio" and saida.estado_lead == "pausado" and lead.estado == "ativo"
                and (para_analise := getattr(self.repo, "card_para_analise_manual", None))):
            # Dono, 27/12: o card também vai para a etapa "Análise Manual". Depois dos outros passos: se a etapa trocou
            # neste mesmo turno, o card passa por ela e termina em Análise Manual (a fila segue a ordem de criação).
            await seguro("card_analise_manual", para_analise(lead.id))
        await self._insistir(lambda: self._fechar(id_turno, saida, saida.situacao, saida.motivo))
        return saida, False

    ESPERAS_GRAVAR_S = (1.0, 4.0)

    async def _insistir(self, gravar: Any) -> None:
        """Gravação de depois do envio: um aperto do banco não pode perder a pausa, o contrato e o follow-up do turno.
        Repete duas vezes (a reserva do lead segue renovada); não passou, o erro sobe e vira evento e nota."""
        for espera in self.ESPERAS_GRAVAR_S:
            try:
                return await gravar()
            except Exception as erro:
                if type(erro).__name__ not in self.ERROS_PASSAGEIROS_DO_BANCO:
                    raise
                log.warning("banco falhou depois do envio (%s); tenta de novo em %.0f s", type(erro).__name__, espera)
            await asyncio.sleep(espera)
        await gravar()

    async def _renovar_reserva(self, id_lead: str) -> None:
        try:
            await self.repo.renovar_reserva(id_lead, self.RESERVA_S)     # type: ignore[attr-defined]
        except Exception:
            log.exception("falha ao renovar a reserva do lead %s", id_lead)

    # ------------------------------------------------------------------ notas internas do atendimento
    NOTA_ATENDIMENTO_INICIADO = "🤖 Atendimento iniciado pelo agente {agente} às {hora}"
    # Ponte para a equipe quando a IA recebeu a mensagem e não respondeu (ou algo relevante aconteceu sem nota).
    NOTA_FORA_DO_HORARIO = ("🌙 O lead escreveu fora do horário de atendimento da IA. A mensagem ficou guardada e ela "
                            "responde quando o escritório abrir, {quando}.")
    NOTA_HORARIO_DA_EQUIPE = ("👥 A IA não respondeu: neste horário quem atende é a equipe (a IA só atende fora do "
                              "horário do escritório). Responda manualmente.")
    NOTA_CREDITOS_ACABANDO = "⚠️ Créditos da IA acabando (restam {restam}). Recarregue para a IA não parar."
    NOTA_DESQUALIFICADO = "🚫 Lead desqualificado pela IA{motivo}. Se a equipe discordar, assuma a conversa."
    CREDITO_AVISAR_PCT = 20                      # restando isto ou menos, nota "créditos acabando" (1 por conversa por dia)
    DESATIVADA_PELA_EQUIPE = "desativada_pela_equipe"     # app.ia_controle.MOTIVO
    # Motivos cuja nota só faz sentido se a IA atenderia este número (agente em teste: só a lista de teste).
    SO_QUEM_ELA_ATENDERIA = ("agente_pausado", "ia_desligada_no_escritorio", "agente_sem_etapa")

    @staticmethod
    def _carimbo() -> str:
        return agora().strftime("%Y%m%d%H%M%S%f")

    @staticmethod
    def _local(escritorio: Escritorio, quando: datetime) -> datetime:
        from app.notificacoes import fuso
        return quando.astimezone(fuso(escritorio.config.get("fuso") or "America/Sao_Paulo"))

    def _dia(self, escritorio: Escritorio) -> str:
        return self._local(escritorio, agora()).strftime("%Y-%m-%d")

    def _quando(self, escritorio: Escritorio, quando: datetime) -> str:
        """'hoje às 08:00', 'amanhã às 08:00' ou '01/12 às 08:00' no fuso do escritório."""
        local, hoje = self._local(escritorio, quando), self._local(escritorio, agora()).date()
        dias = (local.date() - hoje).days
        dia = "hoje" if dias == 0 else "amanhã" if dias == 1 else local.strftime("%d/%m")
        return f"{dia} às {local:%H:%M}"

    async def _nota_segura(self, escritorio: Escritorio, lead: Lead, chave: str, texto: str) -> None:
        """Nota interna que nunca derruba o turno (a nota é um extra)."""
        try:
            await self._nota_interna(escritorio, lead, chave, texto)
        except Exception:
            log.exception("falha ao agendar a nota %s", chave)

    async def _nota_ia_desativada(self, escritorio: Escritorio, agente: Agente | None, lead: Lead,
                                  modo: str | None) -> None:
        """O lead escreveu com a IA desativada nesta conversa pela equipe. Sem nota se a equipe desativou (ou mexeu na
        IA desta conversa) há menos de 6 h (a nota DES-... está logo acima) e no máximo 1 a cada 6 h (_nota_de_problema).
        Número fora da lista de teste ou IA que não atenderia de qualquer jeito (agente pausado...): sem nota."""
        modo = modo or (agente.modo if agente else "teste")
        if modo == "laboratorio" or not lead.id_sessao_helena or self._desligada_de_vez(lead):
            return
        etapa = agente.etapa_por_id(lead.id_etapa) if agente else None
        if self._por_que_nao_atende(escritorio, agente, replace(lead, estado="ativo", motivo_estado=None), etapa, modo):
            return
        try:
            recente = getattr(self.repo, "nota_recente", None)
            if recente and await recente(lead.id, [f"{lead.id}:ia:%"], 6):
                return
        except Exception:
            log.exception("falha ao conferir as notas recentes do lead %s", lead.id)
            return
        if lead.pausado_ate:
            await self._nota_de_problema(escritorio, lead, "ia_desativada_ate", self._quando(escritorio, lead.pausado_ate),
                                         inteiro=True)
        else:
            await self._nota_de_problema(escritorio, lead, "ia_desativada", "", inteiro=True)

    @staticmethod
    def _motivo_da_nota(motivo: str | None) -> str:
        """Linha "Motivo:" das notas das automações. A troca de agente comum ("transferencia:closer", "catalogo") não
        leva motivo: a nota já diz para onde o lead foi, e o código cru ficava no chat da equipe em toda troca."""
        motivo = str(motivo or "").strip()
        if not motivo or motivo == "catalogo" or motivo.startswith("transferencia:"):
            return ""
        if motivo in automacoes.GATILHOS_FIXOS or motivo in automacoes.INTENCOES_FIXAS:
            return ""                     # "pediu_humano" etc.: a nota do momento já diz isso (e o código não vaza)
        return f"Motivo: {motivo}"

    def _texto_desqualificado(self, agente: Agente, saida: cerebro.Saida) -> str:
        """Nota do lead desqualificado, com o motivo legível quando há (fato que desqualificou ou motivo do funil)."""
        motivo = ""
        try:
            if agente.produto == "catalogo":
                from app.cerebro import catalogo
                if achado := catalogo.motivo_de_desqualificar(agente.config, saida.fatos_depois or {}):
                    motivo = f"{achado[0]}: {achado[1]}"
            if not motivo:
                bruto = (saida.motivo_estado or "").partition(":")[2]
                motivo = "" if bruto in ("", "catalogo") or bruto.startswith("transferencia") else bruto
        except Exception:
            log.exception("falha ao ler o motivo da desqualificação")
        motivo = motivo.replace("_", " ").strip()
        return self.NOTA_DESQUALIFICADO.format(motivo=f" (motivo: {motivo})" if motivo else "")

    def _avisar_credito(self, escritorio: Escritorio, lead: Lead, restante: Any) -> None:
        """Créditos da IA acabando (pré-pago): nota no atendimento, uma vez por conversa por dia (segundo plano)."""
        if isinstance(restante, BaseException) or restante is None or restante > self.CREDITO_AVISAR_PCT:
            return
        restam = "menos de 1%" if restante < 1 else f"{int(restante)}%"
        self._em_segundo_plano("nota_creditos", self._nota_interna(
            escritorio, lead, f"{lead.id}:nota:creditos_acabando:{self._dia(escritorio)}",
            self.NOTA_CREDITOS_ACABANDO.format(restam=restam)), escritorio, lead, None)

    @staticmethod
    def _hora(escritorio: Escritorio, quando: datetime) -> str:
        """HH:MM no fuso do escritório (padrão: Brasília)."""
        from app.notificacoes import fuso
        return quando.astimezone(fuso(escritorio.config.get("fuso") or "America/Sao_Paulo")).strftime("%H:%M")

    def _texto_atendimento_iniciado(self, escritorio: Escritorio, agente: Agente, entrada: cerebro.Entrada,
                                    saida: cerebro.Saida) -> str:
        codigo = saida.etapa_antes or entrada.etapa
        if agente.produto == "catalogo":
            from app.cerebro import catalogo
            etapa = catalogo.NOMES.get(codigo, codigo)
        else:
            etapa = next((e.nome for e in getattr(entrada.produto, "etapas", []) if e.codigo == codigo), codigo)
        nome = f"{agente.nome} ({etapa})" if etapa and etapa != agente.nome else agente.nome
        return self.NOTA_ATENDIMENTO_INICIADO.format(agente=nome, hora=self._hora(escritorio, agora()))

    async def _nota_dados_contrato(self, escritorio: Escritorio, agente: Agente, lead: Lead, saida: cerebro.Saida) -> None:
        """O lead terminou de mandar os dados do contrato (todos os obrigatórios válidos): nota organizada no atendimento,
        uma vez por conjunto de dados (se ele corrigir algo, sai outra com o dado novo)."""
        from app.contrato import dados as cdados
        from app.contrato import escolha
        brutos = cdados.dados_dos_fatos(saida.fatos_depois or {})
        if not brutos.get("nome") or not brutos.get("cpf"):
            return
        obrigatorios, modelos = await self._contrato_do_agente(escritorio, agente)
        dados, erros = escolha.conferir(saida.fatos_depois or {}, lead.telefone, obrigatorios, modelos)
        if erros:
            return
        nota = cdados.nota_dos_dados(dados)
        if caso := escolha.NOMES.get(dados.get("caso", "")):
            nota += f"\n\n📄 Contrato deste caso: {caso}"
        await self._nota_interna(escritorio, lead, f"{lead.id}:nota:dados_contrato:{cdados.hash_dados(dados)[:16]}", nota)

    async def _etiqueta_do_agente(self, escritorio: Escritorio, agente: Agente, lead: Lead) -> None:
        """Etiqueta do agente no contato (ideia do dono, 06/12: "🦺 Júlia · Auxílio-Acidente"), na 1ª resposta da IA ao
        lead, pela fila. Tira as etiquetas dos outros agentes do escritório (troca de produto no mesmo número: fica só a
        do agente que atende agora). O escritório desliga com config["etiqueta_por_agente"] = false."""
        if not lead.id_sessao_helena or (escritorio.config or {}).get("etiqueta_por_agente") is False:
            return
        # Mesma regra das etiquetas das etapas: só com o CRM ligado no agente (ou o automático do escritório).
        ler_crm = getattr(self.repo, "config_crm", None)
        config_crm = await ler_crm(escritorio.id) if ler_crm else None
        if not (automacoes.config_efetiva(agente.config or {}, config_crm).get("funcoes") or {}).get("crm"):
            return
        etiqueta = automacoes.etiqueta_do_agente(agente.nome, agente.config)
        outras: list[str] = []
        if ler := getattr(self.repo, "agentes_ativos_do_escritorio", None):
            try:
                outras = [e for a in await ler(escritorio.id) if str(a.get("id")) != str(agente.id)
                          and (e := automacoes.etiqueta_do_agente(a.get("nome"), a.get("config"))) != etiqueta]
            except Exception:                                # a lista é um extra: sem ela, só põe a do agente
                log.exception("falha ao ler os agentes do escritório %s", escritorio.id)
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=[
            {"tipo": "etiquetar", "chave_unica": f"{lead.id}:etiqueta_agente:{agente.id}",
             "dados": {"adicionar": [etiqueta], "remover": sorted(set(outras))}}])

    async def _nota_interna(self, escritorio: Escritorio, lead: Lead, chave: str, texto: str) -> None:
        """Nota interna no atendimento da Helena, pela fila (mesmo caminho das notas de aviso): não gasta IA e a chave
        única impede a nota repetida. Sem atendimento aberto na Helena não há onde anotar.
        Canal sem agente de IA não recebe nota nenhuma (dono, 14/12: é atendimento manual; "IA pausada" no número sem IA
        da Karina). A fila também barra (acoes._nota), para as notas que entram por outros caminhos."""
        if not lead.id_sessao_helena:
            return
        if lead.id_canal and await self.repo.agente_do_canal(lead.id_canal) is None:
            return
        if self._desligada_de_vez(lead):
            return
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=[
            {"tipo": "nota", "chave_unica": chave, "dados": {"texto": texto}}])

    async def _passo_seguro(self, nome: str, passo: Any, escritorio: Escritorio, lead: Lead, id_turno: str) -> None:
        """Roda um passo depois do envio sem deixar a falha dele derrubar o resto do turno."""
        try:
            await passo
        except Exception as erro:
            log.exception("falha no passo %s do turno %s", nome, id_turno)
            try:
                await self._evento(escritorio.id, lead.id, id_turno, "pos_envio_falhou:" + nome, "erro", "lawchat",
                                   f"A resposta saiu, mas o passo '{nome}' falhou ({type(erro).__name__}).")
            except Exception:
                log.exception("falha ao registrar o passo %s que falhou", nome)

    async def _tentar_de_novo_depois(self, escritorio: Escritorio, lead: Lead, id_turno: str, saida: cerebro.Saida,
                                     modo: str) -> bool:
        """IA fora do ar, sem conexão ou no limite de uso: em vez de deixar o lead sem resposta para sempre, fecha o turno
        como 'erro' sem tirar as mensagens da fila e tenta de novo em 60 s e depois em 300 s. Na 3ª falha segue o
        caminho normal (evento e nota 'responda manualmente')."""
        if modo == "laboratorio" or saida.situacao != "erro":
            return False
        if saida.motivo.partition(":")[2] not in self.FALHAS_PASSAGEIRAS:
            return False
        vezes = self._falhas_ia.get(lead.id, 0)
        if vezes >= len(self.esperas_nova_tentativa_ia):
            self._falhas_ia.pop(lead.id, None)
            return False
        espera = self.esperas_nova_tentativa_ia[vezes]
        self._falhas_ia[lead.id] = vezes + 1
        await self._fechar(id_turno, saida, "erro", saida.motivo + ":nova_tentativa")
        await self._marcar_resposta(lead.id, agora() + timedelta(seconds=espera))
        self._agendar(lead.id, espera)
        return True

    # ------------------------------------------------------------------ leva 1 (25/11): B2, B3 e B7
    # Erros de formato da resposta da IA (depois das tentativas do modelo): melhor uma pessoa do que silêncio.
    FORMATO_QUEBRADO = ("saida_invalida", "saida_cortada", "recusa_do_modelo")
    # Trocas de etapa feitas pela IA por lead em 24 h; a seguinte é segurada e a conversa vai para a equipe.
    LIMITE_TROCAS_IA_24H = 4
    # 26/12: o lead disse "sim" à ficha e a 5ª troca do dia o mandou para a equipe. Seguir para o contrato não é
    # vai e volta: ali o limite é o dobro.
    TROCAS_PARA_O_CONTRATO = (("closer", "contratos"), ("contratos", "assinatura"))
    # Eventos de passagem para humano: a nota deles leva a ficha do caso e o detalhe ganha o campo "ficha".
    PASSAGENS = ("pediu_humano", "trava_persistente", "pedido_repetido", "analise_manual", "contrato_correcao_repetida",
                 "formato_invalido", "trocas_demais", "fora_do_tema_repetido")

    @classmethod
    def _e_passagem(cls, tipo: str) -> bool:
        return tipo in cls.PASSAGENS or (tipo.startswith("sinal_") and tipo != "sinal_recusado")

    def _formato_invalido(self, entrada: cerebro.Entrada, saida: cerebro.Saida) -> None:
        """B3. A IA respondeu fora do formato (JSON inválido, cortado ou recusa) mesmo depois das tentativas: em vez de
        silêncio, o lead recebe a mensagem fixa e educada e a IA pausa neste lead, com a ficha para a equipe."""
        if saida.situacao != "erro" or saida.motivo.partition(":")[2] not in self.FORMATO_QUEBRADO:
            return
        original = saida.motivo
        detalhe = next((e.get("detalhe") for e in saida.eventos if e.get("tipo") == "ia_nao_respondeu"), None)
        saida.eventos = [e for e in saida.eventos if e.get("tipo") != "ia_nao_respondeu"]
        saida.situacao, saida.motivo = "respondido", "formato_invalido"
        saida.estado_lead, saida.motivo_estado = "pausado", "formato_invalido"
        saida.etapa_depois = saida.etapa_antes
        saida.mensagens = cerebro._fixa(entrada, "formato_invalido")
        saida.eventos.append({"tipo": "formato_invalido", "gravidade": "erro", "responsavel": "provedor",
                              "descricao": f"A IA respondeu fora do formato depois das tentativas ({original}); o lead "
                                           "recebeu a mensagem padrão e a conversa foi para a equipe.",
                              "detalhe": {"motivo": original, "erro": detalhe}})

    async def _limitar_trocas(self, entrada: cerebro.Entrada, lead: Lead, saida: cerebro.Saida) -> None:
        """B7. Pingue-pongue de etapa: com 4 trocas feitas pela IA neste lead nas últimas 24 h, a 5ª é segurada e a
        conversa vai para a equipe com a ficha (evento trocas_demais). Trocas da equipe e do contrato não contam."""
        if saida.etapa_depois == saida.etapa_antes or saida.estado_lead:
            return
        contar = getattr(self.repo, "trocas_da_ia", None)
        if contar is None:
            return
        try:
            feitas = await contar(lead.id, 24)
        except Exception:                                    # a contagem nunca derruba o turno
            log.exception("falha ao contar as trocas de etapa do lead %s", lead.id)
            return
        fechando = (saida.etapa_antes, saida.etapa_depois) in self.TROCAS_PARA_O_CONTRATO
        if feitas < self.LIMITE_TROCAS_IA_24H * (2 if fechando else 1):
            return
        destino = saida.etapa_depois
        saida.etapa_depois = saida.etapa_antes
        saida.estado_lead, saida.motivo_estado = "pausado", "trocas_demais"
        saida.motivo = "trocas_demais"
        saida.mensagens = cerebro._fixa(entrada, "equipe_continua")
        saida.fatos_novos = [f for f in saida.fatos_novos if f.get("chave") != cerebro.MARCA_BOAS_VINDAS]
        saida.eventos.append({"tipo": "trocas_demais", "gravidade": "aviso", "responsavel": "lawchat",
                              "descricao": f"A IA já trocou este lead de etapa {feitas} vezes em 24 h; a troca "
                                           f"{saida.etapa_antes} → {destino} foi segurada e a conversa foi para a equipe.",
                              "detalhe": {"de": saida.etapa_antes, "para": destino, "trocas_24h": feitas}})

    # Passagens em que a lista da etapa não serve: já é cliente, é contato interno ou o caso é de outro benefício.
    _SEM_FALTA_NA_FICHA = ("cliente_antigo", "contato_interno", "outro_beneficio")

    @classmethod
    def _falta_na_etapa(cls, agente: Agente, entrada: cerebro.Entrada, saida: cerebro.Saida, etapa: str) -> list[str]:
        """O "Falta descobrir" da ficha com o portão de fatos desligado (18/12: 0 de 25 fichas tinham o bloco): a mesma
        lista do "Falta" do Ao vivo (progresso_ia). Só rótulos, nunca o dado do lead; não muda nada na conversa."""
        from app.gestao import progresso_ia

        if any(m in (saida.motivo_estado or "") for m in cls._SEM_FALTA_NA_FICHA):
            return []
        return progresso_ia.progresso(
            codigo_etapa=etapa, produto=agente.produto, config_agente=getattr(entrada.produto, "config", None) or {},
            fatos=saida.fatos_depois or {}, telefone=(entrada.fatos_sistema or {}).get("telefone"),
            obrigatorios_contrato=entrada.obrigatorios_contrato, modelos_contrato=getattr(entrada, "modelos_contrato", None))["faltam"]

    def _por_ficha(self, agente: Agente, entrada: cerebro.Entrada, saida: cerebro.Saida) -> None:
        """B2. Ficha do caso na passagem para humano: vai em saida.ficha, no detalhe dos eventos de passagem ("ficha",
        para os avisos à equipe) e na nota da Helena."""
        from app import conhecimento
        from app.cerebro import catalogo, ficha

        try:
            produto = entrada.produto
            etapa = saida.etapa_depois or saida.etapa_antes
            faltando = list(saida.faltam)
            if agente.produto == "catalogo" and not faltando:
                faltando = catalogo.faltam_para_seguir(getattr(produto, "config", {}), etapa, saida.fatos_depois)
            if not faltando:
                faltando = self._falta_na_etapa(agente, entrada, saida, etapa)
            nome_etapa = catalogo.NOMES.get(etapa, etapa) if agente.produto == "catalogo" else \
                next((e.nome for e in getattr(produto, "etapas", []) if e.codigo == etapa), etapa)
            # O nome do contato vem em fatos_do_sistema como "nome no WhatsApp" (não "nome"): sem isto a ficha dizia
            # "Lead: sem nome" em toda passagem para humano em que o lead não digitou o nome. O nome dito na conversa
            # (fato nome / nome_completo) continua valendo antes do nome do WhatsApp.
            sistema = entrada.fatos_sistema or {}
            do_whatsapp = str(sistema.get("nome") or sistema.get("nome no WhatsApp") or "").split(" (pode não ser")[0].strip()
            dito = (saida.fatos_depois or {}).get("nome_completo") or (saida.fatos_depois or {}).get("nome")
            lead = {"nome": None if dito else (do_whatsapp or None),
                    "beneficio": getattr(produto, "beneficio", None) or getattr(produto, "nome", None)}
            texto = ficha.montar_ficha(lead, saida.fatos_depois, nome_etapa, saida.motivo_estado,
                                       conhecimento.ultima_pergunta_da_ia(entrada.historico), faltando)
        except Exception:                                    # a ficha é um extra: nunca derruba a passagem
            log.exception("falha ao montar a ficha do caso")
            return
        saida.ficha = texto
        for evento in saida.eventos:
            if self._e_passagem(str(evento.get("tipo") or "")):
                evento.setdefault("detalhe", {})
                if isinstance(evento["detalhe"], dict):
                    evento["detalhe"]["ficha"] = texto

    async def _desfazer_turno(self, escritorio: Escritorio, lead: Lead, id_turno: str, saida: cerebro.Saida) -> None:
        """B7. O turno quebrou depois de gravar etapa/fatos e antes de qualquer mensagem chegar ao lead: a etapa volta
        e cada fato do turno devolve a vigência à versão anterior (uma transação no banco). Falha aqui só registra."""
        desfazer = getattr(self.repo, "desfazer_turno", None)
        if desfazer is None:
            return
        try:
            await desfazer(lead=lead, id_turno=id_turno, id_etapa=lead.id_etapa)
            await self._evento(escritorio.id, lead.id, id_turno, "turno_desfeito", "erro", "lawchat",
                               "O turno quebrou antes de qualquer mensagem chegar ao lead: a etapa e os fatos do turno "
                               "voltaram ao que eram.")
        except Exception:
            log.exception("falha ao desfazer o turno %s", id_turno)

    # Evento do turno -> gatilhos de automação que já deixam nota no chat quando o escritório os configurou.
    @staticmethod
    def _automacao_ja_anota(agente: Agente, tipo: str, etapa: str | None = None) -> bool:
        if not (agente.config.get("funcoes") or {}).get("avisos"):
            return False                                 # sem a função de avisos a nota da automação não sai
        regras = agente.config.get("automacoes") or {}
        if tipo.startswith("sinal_") and tipo != "sinal_recusado":
            gatilhos = ["sinal:" + tipo.removeprefix("sinal_"), "sinal"]
        else:
            gatilhos = {"pediu_humano": ["pediu_humano"], "trava_persistente": ["trava"],
                        "pediu_para_parar": ["pediu_para_parar"],
                        "analise_manual": [f"etapa:{etapa}" if etapa else "etapa:analise_manual"]}.get(tipo, [])
        return any((regras.get(g) or {}).get("nota") for g in gatilhos)

    async def _automacoes(self, escritorio: Escritorio, agente: Agente, lead: Lead, id_turno: str,
                          entrada: cerebro.Entrada, saida: cerebro.Saida, modo: str) -> None:
        """Quando isto acontecer, faça aquilo: põe na fila as ações configuradas no agente (CRM, nota...).

        Os "Avisos à equipe" (sinal de videochamada, não sabe ler...) valem mesmo sem automação nenhuma no agente:
        basta a função de avisos ligada. Cada gatilho gera no máximo um aviso por turno (montar_acoes)."""
        if modo == "laboratorio":
            return
        # Sem regras no agente, o CRM automático (colunas fixas da conta) ainda vale: montar_acoes decide.
        gatilhos = automacoes.gatilhos_do_turno(
            primeira_resposta=not any(m["autor"] == "você" for m in entrada.historico),
            etapa_antes=saida.etapa_antes, etapa_depois=saida.etapa_depois,
            motivo_estado=saida.motivo_estado, situacao=saida.situacao, sinais=saida.sinais,
            intencoes=saida.intencoes,
        )
        from app.webhooks import registro as webhooks          # 27/12: sistema do escritório (nunca levanta erro)
        await webhooks.do_turno(self.repo, escritorio.id, agente, lead, id_turno, saida, gatilhos, modo)
        entrada_do_importado = modo == "producao" and await self._entrada_do_importado(lead, id_turno, saida)
        if not gatilhos and not entrada_do_importado:
            return
        config_crm, avisos = await self._juntos(self.repo.config_crm(escritorio.id),
                                                self.repo.eventos_com_aviso(escritorio.id))
        acoes = automacoes.montar_acoes(
            agente.config, config_crm, gatilhos,
            id_lead=lead.id, id_turno=id_turno, contexto=self._motivo_da_nota(saida.motivo), avisos=avisos,
        )
        if lead.id_sessao_helena and "desqualific" in (saida.etapa_depois or "") \
                and saida.etapa_depois != saida.etapa_antes and not any(a["tipo"] == "nota" for a in acoes):
            # Lead desqualificado sem nota de automação (a do CRM automático ou a configurada já explicam): ponte própria.
            acoes.append({"tipo": "nota", "chave_unica": f"{lead.id}:{id_turno}:nota:desqualificado",
                          "dados": {"texto": self._texto_desqualificado(agente, saida)}})
        from app import conferencia_desq, supervisor
        if supervisor.julga(saida.etapa_antes, saida.etapa_depois) and "supervisor" not in saida.contexto \
                and supervisor.modo() != "desligado" and agente.config.get("supervisor") is not False:
            # Supervisor em silêncio (as primeiras trocas): julga logo depois, sem mudar nada para o lead.
            acoes.append(supervisor.acao(lead.id, id_turno, saida.etapa_antes, saida.etapa_depois))
        if "desqualific" in (saida.etapa_depois or "") and saida.etapa_depois != saida.etapa_antes and conferencia_desq.ligada():
            # 19/12 (dono, Altanair): todo desqualificado é relido por um modelo mais forte 3 min depois.
            acoes.append(conferencia_desq.acao(lead.id, id_turno))
        from app.contrato import resumo_closer
        if lead.id_sessao_helena and resumo_closer.ligado(agente.config) \
                and resumo_closer.entrou_qualificado(saida.etapa_antes, saida.etapa_depois):
            # 11/12 (dono): lead qualificado foi para o Closer: resumo da conversa para quem assume (uma vez por lead).
            acoes.append({"tipo": resumo_closer.CHAVE, "chave_unica": f"{lead.id}:{resumo_closer.CHAVE}", "dados": {}})
        if entrada_do_importado:
            acoes.extend(self._acoes_da_entrada_do_importado(agente, config_crm, lead, saida.etapa_depois))
            await self._etiqueta_do_agente(escritorio, agente, lead)
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, acoes=acoes)
        saida.contexto["automacoes"] = {"gatilhos": gatilhos, "acoes": [a["tipo"] for a in acoes]}

    async def _entrada_do_importado(self, lead: Lead, id_turno: str, saida: cerebro.Saida) -> bool:
        """11/12 (dono, migração do Gasparotto): lead trazido do fluxo antigo que volta a conversar passa pela entrada
        que o lead novo tem: na 1ª resposta desta IA (em produção) ganha a etiqueta e a coluna da etapa em que está, a
        etiqueta do agente e vai para a equipe da IA. Quem a equipe atende (pausado) não responde e não passa aqui; as
        equipes dos outros ficam como estão."""
        if saida.situacao != "respondido" or not saida.etapa_depois:
            return False
        try:
            if not await self.repo.importado_sem_resposta_da_ia(lead.id, id_turno):
                return False
        except Exception:                                   # é um extra: nunca derruba o turno
            log.exception("falha ao conferir o lead importado %s", lead.id)
            return False
        return True

    @staticmethod
    def _acoes_da_entrada_do_importado(agente: Agente, config_crm: dict[str, Any] | None, lead: Lead,
                                       etapa: str) -> list[dict[str, Any]]:
        """Só a parte do CRM da regra da etapa atual (etiqueta e coluna do card) e a equipe da IA: sem nota nem aviso
        ("entrou no Closer"), porque o lead já estava nessa etapa. Chaves por lead: uma vez só."""
        config = automacoes.config_efetiva(agente.config or {}, config_crm)
        if not (config.get("funcoes") or {}).get("crm"):
            return []
        regra = (config.get("automacoes") or {}).get(f"etapa:{etapa}") or {}
        id_painel = (config_crm or {}).get("id_painel")
        base = f"{lead.id}:entrada_importado"
        acoes: list[dict[str, Any]] = []
        if id_painel and regra.get("coluna_crm"):
            acoes.append({"tipo": "mover_card", "chave_unica": f"{base}:card",
                          "dados": {"id_painel": id_painel, "id_etapa_helena": regra["coluna_crm"], "gatilho": f"etapa:{etapa}"}})
        if regra.get("adicionar_etiquetas") or regra.get("remover_etiquetas"):
            acoes.append({"tipo": "etiquetar", "chave_unica": f"{base}:etiquetas",
                          "dados": {"adicionar": regra.get("adicionar_etiquetas", []),
                                    "remover": regra.get("remover_etiquetas", []), "gatilho": f"etapa:{etapa}"}})
        if lead.id_sessao_helena:
            from app.gestao.sincronizar_conta import EQUIPE_IA
            acoes.append({"tipo": "transferir", "chave_unica": f"{base}:transferir", "dados": {"equipe_nome": EQUIPE_IA}})
        return acoes

    async def _acoes_do_contrato(self, escritorio: Escritorio, agente: Agente, lead: Lead, id_turno: str,
                                 saida: cerebro.Saida, modo: str) -> None:
        """Lead confirmou os dados: gera o contrato. Lead disse que assinou: confere na ZapSign. Tudo pela fila."""
        if modo == "laboratorio" or not (agente.config.get("funcoes") or {}).get("contrato_zapsign"):
            return
        from app.contrato import dados as cdados
        from app.contrato import escolha

        acoes: list[dict[str, Any]] = []
        if mudou := saida.contexto.get("caso_do_contrato_mudou"):
            # O lead corrigiu a idade com o link na mão (app/cerebro/caso_do_contrato.py): o contrato errado deixa de valer já.
            acoes.append({"tipo": "largar_contrato", "chave_unica": f"{lead.id}:{id_turno}:largar_contrato",
                          "dados": {"caso": mudou["para"] if mudou["para"] in escolha.NOMES else "", "motivo": mudou["motivo"]}})
        if saida.motivo == "dados_confirmados":
            # Mesmos campos obrigatórios que a ação gerar_contrato usa: com o padrão, um modelo que exige e-mail
            # enfileirava sempre a mesma chave (descartada) e o lead sem e-mail nunca recebia link nem ia à equipe.
            # Agente com 2 ou 3 modelos: `dados` já leva o caso (criança, adulto, a rogo), que escolhe o modelo na geração.
            obrigatorios, modelos = await self._contrato_do_agente(escritorio, agente)
            dados, erros = escolha.conferir(saida.fatos_depois, lead.telefone, obrigatorios, modelos)
            if not erros or any(e.campo == escolha.EQUIPE for e in erros):
                # Caso da equipe (curador, não decide por si): a ação não gera, avisa a equipe com o motivo.
                hash_dados = cdados.hash_dados(dados)
                # 10 anos, 19 e de novo 10: volta aos dados de um contrato já largado, e a chave igual seria descartada.
                do_turno = f":{id_turno}" if modelos and not erros and await self._contrato_largado(lead.id, hash_dados) else ""
                acoes.append({"tipo": "gerar_contrato", "chave_unica": f"{lead.id}:contrato:{hash_dados}{do_turno}",
                              "dados": {"dados": dados, "hash": hash_dados}})
            else:
                # Dado faltando ou inválido para o modelo do agente: pede a correção ao lead (qualquer produto; no clássico
                # nada ia para a fila e o lead ficava mudo, sem link e sem equipe).
                acoes.append({"tipo": "enviar_mensagem", "chave_unica": f"{lead.id}:{id_turno}:corrigir",
                              "dados": {"texto": cdados.pedir_correcao(erros)}})
                if agente.produto != "catalogo" and lead.id_sessao_helena:
                    # No clássico a equipe também fica sabendo, como fazia a ação gerar_contrato (uma nota só).
                    acoes.append({"tipo": "nota", "chave_unica": f"{lead.id}:contrato:nota_corrigir",
                                  "dados": {"texto": "A IA não gerou o contrato porque dados não conferem ("
                                                     + ", ".join(e.campo for e in erros) + "). Ela pediu a correção ao lead."}})
        if saida.intencoes.get("pediu_link") and saida.etapa_depois == "assinatura" and saida.estado_lead != "encerrado":
            acoes.append({"tipo": "reenviar_link", "chave_unica": f"{lead.id}:{id_turno}:link", "dados": {}})
        if saida.motivo == "diz_que_assinou":
            acoes.append({"tipo": "verificar_assinatura", "chave_unica": f"{lead.id}:{id_turno}:verificar",
                          "dados": {"origem": "verificacao"}})
        if acoes:
            await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, acoes=acoes)
            saida.contexto["contrato"] = [a["tipo"] for a in acoes]

    async def _obrigatorios_do_contrato(self, escritorio: Escritorio, agente: Agente) -> tuple[str, ...]:
        """Campos obrigatórios do modelo de contrato do agente (o mesmo que a ação gerar_contrato escolhe), ou o padrão."""
        return (await self._contrato_do_agente(escritorio, agente))[0]

    async def _contrato_do_agente(self, escritorio: Escritorio, agente: Agente) -> tuple[tuple[str, ...], dict[str, Any]]:
        """(campos obrigatórios, modelos por caso). O segundo vem vazio no agente com um modelo só (app/contrato/escolha.py)."""
        from app.cerebro.catalogo import contrato_por_caso
        from app.contrato import escolha

        config, id_agente = await self.repo.config_zapsign(escritorio.id), str(agente.id or "")
        return escolha.obrigatorios_do_agente(config, id_agente), \
            escolha.modelos_por_caso(config, id_agente, contrato_por_caso(agente.config))

    @staticmethod
    async def _enriquecer_por_cep(fatos: dict[str, Any]) -> list[dict[str, Any]]:
        """Lead passou o CEP e ainda falta endereço: completa rua, bairro, cidade e UF pelo CEP (antigo fluxo BUSCAR CEP)."""
        from app.contrato.dados import normalizar_uf
        from app.ferramentas import cep as ferramenta_cep

        def vazio(chave: str) -> bool:
            # UF que não é sigla nem nome de estado ("XX", texto solto) conta como vazia: o CEP corrige.
            # A cidade NÃO é trocada pela do CEP quando diverge: seria apagar a correção do lead (CEP geral, distrito).
            return not fatos.get(chave) or (chave == "uf" and not normalizar_uf(fatos.get(chave)))

        # Com tudo preenchido a busca roda igual (uma vez por CEP, ver turno._enriquecer): a rua anotada pode não ser a do
        # CEP (13/12, contrato com "Republica" no lugar de "Rua Conselheiro Nébias").
        if not fatos.get("cep"):
            return []
        endereco = await ferramenta_cep.consultar(fatos["cep"])
        # Situação da busca para o turno (não vira fato): sem ela a IA dizia "buscamos nos Correios" sem busca nenhuma.
        situacao = {"chave": "_busca_cep", "valor": {"cep": endereco.cep, "encontrado": bool(endereco.valido),
                                                     "mensagem": endereco.mensagem, "tipo": endereco.tipo,
                                                     "falhou": bool(getattr(endereco, "falhou", False)),
                                                     "cidade": endereco.cidade, "uf": endereco.uf}, "fonte": "sistema"}
        if cidades_diferentes(fatos.get("cidade"), endereco.cidade, endereco.uf):
            situacao["valor"]["cidade_do_lead"] = str(fatos["cidade"])       # a IA pergunta qual vale (turno._cidade_do_cep_diverge)
        if not endereco.valido:
            if endereco.tipo == "geral":
                # CEP geral da cidade: não tem rua, mas a cidade e a UF valem (só onde o lead não disse outra coisa).
                trecho = f"(pelo CEP geral {endereco.cep}, fonte {endereco.origem})"
                novos = {"cidade": endereco.cidade, "uf": endereco.uf}
                return [{"chave": k, "valor": v, "trecho": trecho, "fonte": "sistema"}
                        for k, v in novos.items() if v and vazio(k)] + [situacao]
            return [situacao]
        trecho = f"(pelo CEP {endereco.cep}, fonte {endereco.origem})"
        novos = {"endereco": endereco.logradouro, "bairro": endereco.bairro, "cidade": endereco.cidade, "uf": endereco.uf}
        # 13/12 (Coelho, contrato assinado): o lead escreveu "Conselheiro nebias / Republica / Centro de SP" antes do CEP e a
        # IA gravou "Republica" como rua. CEP de rua (não geral) manda: a rua anotada que não tem nada da rua do CEP é
        # bairro ou referência, e cede lugar (o bairro junto). Rua que bate com a do CEP fica como o lead escreveu.
        rua_cep = _palavras_do_endereco(endereco.logradouro)
        if fatos.get("endereco") and rua_cep and not (_palavras_do_endereco(fatos["endereco"]) & rua_cep):
            if re.match(r"(?i)\s*(?:rua|r\.|avenida|av\b|travessa|alameda|estrada|rodovia)", str(fatos["endereco"])):
                situacao["valor"]["rua_do_lead"] = str(fatos["endereco"])    # 28/12: ele escreveu outra rua; a IA pergunta qual vale
            return [{"chave": k, "valor": v, "trecho": trecho, "fonte": "sistema"} for k, v in novos.items()
                    if v and (k in ("endereco", "bairro") or vazio(k))] + [situacao]
        # A cidade vem do CEP agora: a UF que já estava gravada não é do endereço (veio da naturalidade, "nasceu em
        # Montes Claros/MG"); vale a do CEP. Reteste BPC de 26/11: contrato com "São Paulo/MG".
        # 28/12: a cidade nova ficou com a UF da cidade antiga e o contrato foi assinado com o estado errado. Mesma cidade e UF
        # diferente: vale a UF do CEP.
        mesma_cidade = not cidades_diferentes(fatos.get("cidade"), endereco.cidade, endereco.uf)
        troca_uf = bool((vazio("cidade") or mesma_cidade) and endereco.uf and normalizar_uf(fatos.get("uf")) not in (None, endereco.uf))
        return [{"chave": k, "valor": v, "trecho": trecho, "fonte": "sistema"} for k, v in novos.items()
                if v and (vazio(k) or (k == "uf" and troca_uf))] + [situacao]

    async def _gravar_origem(self, escritorio: Escritorio, lead: Lead, origem: dict[str, Any]) -> None:
        """Primeiro toque: guarda a origem uma vez e deixa a nota do anúncio no atendimento."""
        from app.origem import nota_da_origem
        if not await self.repo.gravar_origem(lead.id, origem):
            return
        acoes = []
        if lead.id_sessao_helena:
            acoes.append({"tipo": "nota", "chave_unica": f"{lead.id}:origem", "dados": {"texto": nota_da_origem(origem)}})
        if any(origem.get(c) for c in ("campanha", "titulo", "conteudo", "termo")):
            acoes.append({"tipo": "classificar_origem", "chave_unica": f"{lead.id}:origem:produto", "dados": {}})
        await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=None, acoes=acoes)

    NOTAS_DE_PROBLEMA = {
        # Sem o código técnico no chat (o detalhe fica em Erros): a equipe só precisa saber o que fazer.
        "ia_nao_respondeu": "⚠️ A IA não conseguiu responder esta mensagem agora. O problema ficou registrado em Erros; "
                            "por favor, responda manualmente.",
        "turno_incompleto": "⚠️ A resposta da IA saiu, mas o sistema falhou logo depois: a passagem para a equipe, o "
                            "contrato ou o follow-up deste lead podem não ter sido registrados. Confira a conversa.",
        "envio_falhou": "📭 Uma mensagem da IA não chegou ao lead (o WhatsApp não entregou). Vale dar uma olhada na "
                        "conversa e reenviar, se fizer falta.",
        "midia_quebrada": "⚠️ A IA não enviou uma mídia do roteiro ({detalhe}). Se precisar, envie manualmente e "
                          "corrija o link no roteiro.",
        "envio_sem_confirmacao": "📭 O WhatsApp não confirmou a entrega de uma mensagem da IA. Vale conferir se ela "
                                 "chegou ao lead; se não chegou, envie manualmente.",
        "limite_de_consumo": "🚫 A IA não respondeu: o limite de consumo da IA deste mês acabou. Responda manualmente.",
        "sem_saldo": "⛔ Os tokens da IA acabaram e ela pausou: recebeu a mensagem mas não respondeu. A equipe pode "
                     "seguir com este lead normalmente. Para a IA voltar, faça a recarga em Créditos da IA no painel ou "
                     "fale com a equipe LawChat.",
        "agente_sem_etapa": "⚠️ A IA não respondeu: o agente deste número está sem etapa configurada. Responda manualmente.",
        "sem_prompt": "⚠️ A IA não respondeu: a etapa em que este lead está não tem instruções no agente. Responda "
                      "manualmente; a configuração do agente precisa ser completada.",
        "card_nao_criado": automacoes.NOTA_CARD_NAO_CRIADO,
        "agente_pausado": "⏸️ A IA não respondeu: o agente {detalhe} está pausado. Religue o agente no painel para ela "
                          "voltar a atender.",
        "ia_desligada_no_escritorio": "⏸️ A IA não respondeu: a IA está desligada neste escritório. Religue no painel "
                                      "para ela voltar a atender.",
        "ia_desativada_ate": "⏸️ O lead escreveu, mas a IA está desativada nesta conversa até {detalhe}. A mensagem "
                             "ficou guardada: ela responde quando voltar.",
        "ia_desativada": "⏸️ O lead escreveu, mas a IA está desativada nesta conversa. Responda manualmente.",
        "rajada": "🚦 A IA saiu desta conversa por 1 hora: chegaram mensagens demais em pouco tempo (parece robô ou "
                  "spam). Quando a pausa acabar, ela responde a última mensagem. Se for um cliente de verdade, pode "
                  "responder manualmente antes.",
        "pediu_para_parar": "🛑 O lead pediu para não receber mais mensagens. A IA encerrou o atendimento desta conversa.",
        "engano": "🤷 O lead disse que foi engano (não procurou o escritório). A IA não respondeu e encerrou o atendimento desta conversa.",
        "contato_sem_numero": "🤖 A IA não iniciou a conversa com este contato: o WhatsApp não informou o número dele "
                              "(privacidade).\nResponda manualmente.",
        "ia_sem_credito": "🤖 A IA não conseguiu responder este lead agora.\nA mensagem do lead ficou registrada. "
                          "A equipe LawChat já foi avisada. Se for urgente, responda manualmente.",
        "ia_conversa_longa": "⚠️ A IA não conseguiu responder esta conversa (a conversa ficou maior que o limite do modelo). "
                             "Responda manualmente.",
        "resposta_vazia": "🤖 A IA não conseguiu montar uma resposta para este lead. A mensagem ficou registrada. "
                          "Vale responder manualmente.",
        "contrato_correcao_repetida": "⚠️ A IA parou de tentar gerar o contrato: pediria ao lead a mesma correção de novo, "
                                      "sem dado novo (campos: {detalhe}). Finalize o contrato manualmente.",
        "pedido_repetido": "⚠️ A IA parou: repetiria ao lead um pedido que ele já respondeu ({detalhe}). "
                           "Continue a conversa manualmente.",
        "mensagem_atrasada": "⏰ Esta mensagem do lead chegou com {detalhe} de atraso e a IA não respondeu para não "
                             "falar fora de hora. Responda manualmente.",
        "janela_fechada": "⏰ O lead escreveu fora do horário e a janela de 24 h do número oficial fecha antes do "
                          "escritório abrir. Responda com modelo aprovado.",
        "etapa_terminal": "🏁 O lead está no fim do funil (contrato assinado) e mandou mensagem: a IA não responde "
                          "nesta etapa. Responda manualmente.",
        # Passagem para humano: a IA saiu da conversa (pausa sem volta automática). Sem a nota ninguém sabia na Helena.
        "pediu_humano": "🙋 O lead pediu para falar com uma pessoa. A IA saiu da conversa: responda manualmente.",
        "trava_persistente": "⚠️ A IA foi barrada duas vezes pelas travas de segurança e saiu da conversa. "
                             "Responda manualmente.",
        "analise_manual": "🔎 Caso para a equipe avaliar ({detalhe}). A IA saiu da conversa: responda manualmente.",
        "sinal": "🔔 O lead precisa de atenção da equipe ({detalhe}). A IA saiu da conversa: responda manualmente.",
        # Dono (14/12): a IA não manda nada a quem não sabe ler; a nota diz isso e pede o atendimento por áudio.
        "sinal_nao_sabe_ler": "📵 Lead não sabe ler: a IA não enviou mensagem e saiu da conversa. Responda por áudio.",
        "contrato_de_outro_caso": "⚠️ Atenção: {detalhe}.",
        "sinal_sem_pausa": "🔔 Atenção da equipe: o lead {detalhe}. A IA segue a conversa; acompanhe por aqui.",
        # Leva 1 (25/11): passagens decididas pelo código (B3, B6, B7), sempre com a ficha do caso.
        "formato_invalido": "⚠️ A IA respondeu fora do formato e saiu da conversa (o lead recebeu a mensagem padrão). "
                            "Continue manualmente.",
        "trocas_demais": "⚠️ A IA trocou o lead de etapa vezes demais em 24 h e saiu da conversa. Confira a etapa e "
                         "continue manualmente.",
        "fora_do_tema_repetido": "🙋 O lead insistiu em assunto fora do tema e a IA saiu da conversa. Continue "
                                 "manualmente.",
        "barreira_manipulacao": "🛡️ O lead tentou mudar as regras da IA (ver o prompt, ignorar instruções ou se passar "
                                "por outra pessoa). A IA deu a resposta padrão e segue no atendimento.",
    }

    # Notas de quando a IA sai da conversa: dizem que ela foi desativada e como religar (teste do dono, 30/11).
    NOTAS_QUE_PAUSAM = frozenset({"pediu_humano", "trava_persistente", "analise_manual", "sinal", "sinal_nao_sabe_ler",
                                  "formato_invalido",
                                  "trocas_demais", "fora_do_tema_repetido", "pedido_repetido"})
    # Pedido do dono (09/12): sem "para religar, tire a etiqueta" (por ora não há opção de reativar por ali).
    RELIGAR_PELA_ETIQUETA = " 🙋 A IA saiu desta conversa (etiqueta \"🙋 Análise Humana\")."

    # A IA não atende este lead: (gravidade, responsável, descrição do evento). O motivo vira o tipo do evento.
    SEM_ATENDIMENTO = {
        "agente_sem_etapa": ("aviso", "cadastro", "A IA não respondeu por problema de cadastro: agente_sem_etapa"),
        # canal_sem_agente fica de fora de propósito (pedido do dono, 06/12): número sem agente é atendimento manual
        # do escritório, não erro. Silêncio total: sem evento em Erros e sem nota no chat.
        "limite_de_consumo": ("info", "cliente", "A IA não respondeu: o limite de consumo do mês acabou."),
        "sem_saldo": ("info", "cliente", "A IA não respondeu: o saldo da IA do escritório acabou."),
        "agente_pausado": ("aviso", "cliente", "Agente pausado: o lead mandou mensagem e não foi respondido."),
        "ia_desligada_no_escritorio": ("aviso", "cliente",
                                       "IA desligada no escritório: o lead mandou mensagem e não foi respondido."),
        "sem_prompt": ("aviso", "cadastro", "A etapa {etapa} do lead não tem prompt: a IA não responde nesta etapa."),
        "etapa_terminal": ("aviso", "cliente", "O lead está na etapa {etapa} (fim do funil): a IA não responde. "
                                               "Responda manualmente."),
        "janela_fechada": ("aviso", "cliente", "O lead escreveu fora do horário no número oficial e a janela de 24 h "
                                               "fecha antes de o escritório abrir: a IA não respondeu (precisa de modelo aprovado)."),
    }

    async def _nota_de_problema(self, escritorio: Escritorio, lead: Lead, tipo: str, detalhe: str,
                                inteiro: bool = False, ficha: str | None = None, sem_pausa: bool = False) -> None:
        """Avisa a equipe dentro da conversa, na Helena, no máximo 1 vez a cada 6 h por problema.

        inteiro=True usa o detalhe todo (um motivo escrito para a equipe); senão só o fim do código ('onde:motivo').
        Os sinais ('sinal_quer_videochamada', 'sinal_analise_humana'...) usam um modelo só, com o nome do sinal.
        Na passagem para humano a nota leva a ficha do caso (B2) inteira, depois do aviso."""
        trava = tipo                                         # cada sinal tem a própria trava de 6 h
        if tipo.startswith("sinal_") and tipo != "sinal_recusado":
            sinal = tipo.removeprefix("sinal_")
            tipo, detalhe, inteiro = ("sinal_sem_pausa" if sem_pausa else
                                      "sinal_nao_sabe_ler" if sinal == "nao_sabe_ler" else "sinal",
                                      automacoes.NOMES_SINAIS.get(sinal, sinal.replace("_", " ")), True)
        modelo = self.NOTAS_DE_PROBLEMA.get(tipo)
        if not modelo or not lead.id_sessao_helena or self._desligada_de_vez(lead):
            return
        if tipo in self.NOTAS_QUE_PAUSAM:
            modelo += self.RELIGAR_PELA_ETIQUETA
        detalhe = detalhe.strip()[:300] if inteiro else detalhe.split(":")[-1].strip()[:120]
        try:
            await self.repo.nota_de_problema(id_escritorio=escritorio.id, id_lead=lead.id, tipo=trava,
                                             texto=modelo.format(detalhe=detalhe or tipo) + (f"\n\n{ficha}" if ficha else ""))
        except Exception:                                    # a nota é um extra: nunca derruba o turno
            log.exception("falha ao agendar a nota de problema %s", tipo)

    # Conversa maior que o limite do modelo (OpenAI: context_length_exceeded; Anthropic: prompt is too long).
    _CONVERSA_LONGA = re.compile(r"context_length_exceeded|maximum context length|context (?:length|window)|"
                                 r"prompt is too long|too many tokens|exceeds? (?:the )?context", re.IGNORECASE)
    _CHAVE_DO_PROVEDOR = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}

    def _classificar_falha_da_ia(self, saida: cerebro.Saida) -> None:
        """Afina o evento 'ia_nao_respondeu' do cérebro: conversa longa e falta de crédito viram tipos próprios,
        e chave recusada/sem crédito com a chave do servidor é problema da LawChat (vai para a central)."""
        for evento in saida.eventos:
            if evento.get("tipo") != "ia_nao_respondeu":
                continue
            onde, _, motivo = (saida.motivo or "").partition(":")
            if self._CONVERSA_LONGA.search(f"{evento.get('descricao') or ''} {evento.get('detalhe') or ''}"):
                motivo = "conversa_longa"
                saida.motivo = f"{onde}:{motivo}"
                evento.update(tipo="ia_conversa_longa", responsavel="lawchat",
                              descricao=f"Falha no {onde}: conversa_longa (a conversa ficou maior que o limite do modelo). "
                                        "O lead ficou sem resposta.")
            elif motivo == "sem_credito":
                evento["tipo"] = "ia_sem_credito"
            if motivo in ("chave_recusada", "sem_credito", "sem_permissao") and self._chave_do_servidor(saida):
                evento["responsavel"] = "lawchat"

    def _chave_do_servidor(self, saida: cerebro.Saida) -> bool:
        """A IA sempre chama o provedor com a chave do .env do servidor (OPENAI_API_KEY / ANTHROPIC_API_KEY)."""
        falhas = [c for c in saida.chamadas if not c.sucesso] or saida.chamadas
        nome = (falhas[-1].modelo if falhas else None) or self.config.modelo_padrao or ""
        provedor = "anthropic" if nome.startswith("claude") else "openai"
        return bool(os.environ.get(self._CHAVE_DO_PROVEDOR[provedor]))

    async def _conferir_consumo(self, escritorio: Escritorio) -> str | None:
        """Limite mensal do escritório: avisa uma vez por faixa e, se configurado, deixa a IA em silêncio."""
        if (sem_saldo := getattr(self.repo, "bloqueado_por_saldo", None)) and await sem_saldo(escritorio.id):
            return "sem_saldo"                       # pré-pago sem saldo (app/cobranca): o bloqueio único
        if not consumo.config_do_limite(escritorio.config)["mensal_usd"]:
            return None
        inicio = consumo.inicio_do_mes()
        mes = inicio.strftime("%Y-%m")
        gasto = self._consumo.em_cache(escritorio.id, mes)
        if gasto is None:
            gasto = await self.repo.gasto_desde(escritorio.id, inicio)
            self._consumo.guardar(escritorio.id, mes, gasto)
        situacao = consumo.avaliar(gasto, escritorio.config)
        chave = f"consumo:{escritorio.id}:{mes}:{situacao.faixa}"
        if situacao.faixa and chave not in self._avisos_de_consumo:
            self._avisos_de_consumo.add(chave)
            await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=None, id_turno=None, acoes=[{
                "tipo": "aviso_consumo", "chave_unica": chave,
                "dados": {"texto": consumo.texto_do_aviso(escritorio.nome, situacao, escritorio.config),
                          "faixa": situacao.faixa, "mes": mes, "gasto_usd": situacao.gasto_usd, "limite_usd": situacao.limite_usd}}])
        return "limite_de_consumo" if situacao.bloqueado else None

    JANELA_OFICIAL = timedelta(hours=24)

    async def _janela_fecha_antes(self, lead: Lead, pendentes: list[Any], quando: datetime) -> bool:
        """Canal oficial (API da Meta): em `quando` já terão passado 24 h da última mensagem do lead?"""
        canal = await self.repo.canal(lead.id_canal)
        if not canal or getattr(canal, "tipo", "nao_oficial") != "oficial":
            return False
        ultima = max((m.enviada_em for m in pendentes if m.enviada_em), default=None)
        return ultima is not None and quando - ultima >= self.JANELA_OFICIAL

    @staticmethod
    def _dispensa_com_volta(agente: Agente | None, lead: Lead) -> bool:
        """Dispensado num escritório com regra própria de BPC, que disse "quando tiver o laudo (ou 64 anos), me chama"."""
        from app.cerebro import catalogo

        return bool(agente and lead.motivo_estado == "desqualificado:fim" and catalogo.triagem_bpc(agente.config))

    async def _voltou_do_engano(self, escritorio: Escritorio, agente: Agente | None, lead: Lead, pendentes: list[Any],
                                historico: list[Any] | None) -> Lead:
        """20/12 (Paloma 1dd4dcea): "foi um engano", a IA disse "se precisar, é só chamar" e a dúvida que veio logo depois
        ficou em silêncio. O encerrado por engano que traz um assunto volta para a IA, uma vez."""
        voltou = self._dispensa_com_volta(agente, lead) and triagem_bpc.voltou_com_novidade([m.para_a_ia() or "" for m in pendentes])
        if self._ia_nao_atende(escritorio, agente, lead) != "lead_encerrado" or (not voltou and lead.motivo_estado != "engano"):
            return lead
        if not voltou and not cerebro.reabre_depois_do_engano([(m.autor, m.para_a_ia() or "") for m in historico or []],
                                                       [m.para_a_ia() or "" for m in pendentes]):
            return lead
        await self.repo.atualizar_lead(lead.id, estado="ativo", motivo_estado=None, pausado_ate=None)
        lead.estado, lead.motivo_estado, lead.pausado_ate = "ativo", None, None
        return lead

    async def _religar_se_venceu(self, lead: Lead) -> Lead:
        """A pausa por atendente (ou a desativação com prazo) acabou: a IA volta, sem mandar nada sozinha."""
        if lead.estado == "pausado" and lead.pausado_ate and lead.pausado_ate <= agora():
            religar = getattr(self.repo, "religar_pausas_vencidas", None)
            religar_humana = getattr(self.repo, "religar_pausas_humanas", None)
            # Mesmo caminho da volta a cada minuto: desativação com prazo e pausa da equipe (esta tira a "🟠 IA Pausada").
            if not ((lead.motivo_estado == "desativada_pela_equipe" and religar and await religar(lead.id)) or (
                    lead.motivo_estado == ia_controle.MOTIVO_HUMANO and religar_humana and await religar_humana(lead.id))):
                await self.repo.atualizar_lead(lead.id, estado="ativo", motivo_estado=None, pausado_ate=None)
            lead.estado, lead.motivo_estado, lead.pausado_ate = "ativo", None, None
        return lead

    # 09/12 (Coelho, 9 conversas): a pausa por atendente dura 15 min; a equipe leva mais que isso entre uma mensagem e
    # outra e a IA voltava no meio do atendimento (se apresentava de novo, perguntava o que a equipe já tinha perguntado).
    # Enquanto a equipe falou de verdade nas últimas horas, a IA fica calada. A saudação automática do WhatsApp da equipe
    # ("Olá! É um prazer conversar com você!") não conta.
    HORAS_EQUIPE_ATENDENDO = 3
    NOTA_CONTATO_LAWCHAT = ("🧪 Contato da LawChat (teste do atendimento da IA). Não precisa responder nem interferir: "
                            "esta conversa não entra nos números do escritório.")
    # Só a mensagem de boas-vindas do WhatsApp do escritório (texto fixo, sai sozinha): não pausa a IA.
    _BOAS_VINDAS_AUTOMATICA = re.compile(r"prazer (?:em )?conversar com voce.{0,80}me conta,? o que aconteceu", re.I | re.S)
    _SAUDACAO_AUTOMATICA = re.compile(r"prazer (?:em )?conversar com voce|seja bem.?vind|recebemos sua mensagem|"
                                      r"em breve (?:um|uma|retornaremos|vamos)|obrigad[ao] pelo contato", re.I)

    @classmethod
    def _fala_real_da_equipe(cls, m: Any, primeira_do_lead: Any = None) -> bool:
        if getattr(m, "autor", None) != "humano":
            return False
        bruto = str(getattr(m, "texto", "") or "")
        if filtro.AGUARDANDO.search(bruto):
            return False                         # "🕘 Aguardando mensagem": aviso do WhatsApp, não a equipe (11/12)
        if (getattr(m, "tipo", "") in ("audio", "video") and primeira_do_lead is not None and m.enviada_em
                and m.enviada_em <= primeira_do_lead + timedelta(minutes=cls.MINUTOS_MIDIA_AUTOMATICA)):
            return False                         # áudio automático do escritório logo na chegada do lead (11/12)
        texto = unicodedata.normalize("NFKD", bruto).encode("ascii", "ignore").decode()
        return not cls._SAUDACAO_AUTOMATICA.search(texto)

    MINUTOS_MIDIA_AUTOMATICA = 3

    async def _midia_automatica(self, lead: Lead) -> bool:
        """Áudio ou vídeo da "equipe" que chega nos 3 primeiros minutos da 1ª mensagem do lead, sem fala escrita da
        equipe antes: é o fluxo automático do escritório (boas-vindas em áudio), não alguém assumindo."""
        try:
            historico = await self.repo.historico(lead.id, 20)
        except Exception:
            log.exception("falha ao ler o histórico do lead %s", lead.id)
            return False
        do_lead = [m.enviada_em for m in historico if getattr(m, "autor", None) == "lead" and m.enviada_em]
        if not do_lead:
            return False
        primeira = min(do_lead)
        if agora() > primeira + timedelta(minutes=self.MINUTOS_MIDIA_AUTOMATICA):
            return False
        return not any(getattr(m, "autor", None) == "humano" and getattr(m, "tipo", "") == "texto"
                       and self._fala_real_da_equipe(m) for m in historico)

    @classmethod
    def _horas_equipe_atendendo(cls, agente: Agente | None) -> float:
        try:
            return float((agente.config or {}).get("horas_equipe_atendendo", cls.HORAS_EQUIPE_ATENDENDO)) if agente                 else float(cls.HORAS_EQUIPE_ATENDENDO)
        except (TypeError, ValueError):
            return float(cls.HORAS_EQUIPE_ATENDENDO)

    @classmethod
    def _equipe_atendendo(cls, historico: list[Any] | None, horas: float | None = None, desde: Any = None) -> bool:
        # Só conta a fala da equipe que responde ao lead (depois de uma mensagem dele): um disparo da equipe para um
        # contato que ainda não falou (campanha, remarketing) não tira a IA da conversa.
        horas = cls.HORAS_EQUIPE_ATENDENDO if horas is None else horas
        if horas <= 0:
            return False                             # agente com horas_equipe_atendendo = 0: vale só a pausa configurada
        limite = agora() - timedelta(hours=horas)
        if desde is not None and desde > limite:
            # A equipe religou a IA (botão ou painel): o que ela falou antes disso não segura mais a IA (teste e2e, 10/12:
            # religada pelo botão, a IA ficou calada por "equipe_atendendo").
            limite = desde
        # Dono (16/12, Viana): passou a pausa e a equipe não respondeu a última mensagem do lead, a IA volta e responde.
        # Só segura a IA a fala da equipe que veio DEPOIS da última mensagem do lead (a equipe respondeu e segue).
        lead_ja_falou = False
        primeira_do_lead = None
        equipe_depois_do_lead = False
        equipe_recente = False
        so_confirmou = True             # o que o lead mandou depois da última fala da equipe é só "ok", "tá bom"...
        for m in (historico or [])[-40:]:
            autor = getattr(m, "autor", None)
            if autor == "lead":
                lead_ja_falou = True
                primeira_do_lead = primeira_do_lead or m.enviada_em
                equipe_depois_do_lead = False
                so_confirmou = so_confirmou and cls._so_confirmacao(m)
            elif lead_ja_falou and cls._fala_real_da_equipe(m, primeira_do_lead) and m.enviada_em and m.enviada_em >= limite:
                equipe_depois_do_lead = True
                equipe_recente = True
                so_confirmou = True
        # 16/12 (noite, Coelho f17a196b e 72557780): a equipe encerrou ("não conseguimos lhe auxiliar", "vou te mandar
        # as redes sociais"), o lead respondeu "Tá bom" / "Sim entendi" e, vencida a pausa, a IA voltou a perguntar o
        # caso. Confirmação curta à fala da equipe não é pergunta pendente: a conversa segue com a equipe.
        return equipe_depois_do_lead or (equipe_recente and so_confirmou)

    _CONFIRMACAO = re.compile(
        r"^(?:(?:ok|okay|okey|blz|beleza|ta|ta bom|ta certo|tudo bem|tudo certo|certo|combinado|entendi|entendido|"
        r"sim|sim entendi|ah ta|ata|show|perfeito|otimo|obrigad[oa]|muito obrigad[oa]|obg|brigad[oa]|valeu|vlw|"
        r"amem|gratidao|de nada|ok obrigad[oa]|deus abencoe|fico no aguardo|aguardo|bom dia|boa tarde|boa noite)"
        r"[\s,.!]*)+$")

    @classmethod
    def _so_confirmacao(cls, m: Any) -> bool:
        if getattr(m, "tipo", "texto") not in (None, "texto"):
            return False                     # áudio, imagem, documento: pode ser pedido, não é "ok"
        texto = unicodedata.normalize("NFKD", str(getattr(m, "texto", "") or "").lower())
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        texto = re.sub(r"[^\w\s,.!]", " ", texto).strip()     # emojis viram espaço
        return not texto or bool(cls._CONFIRMACAO.match(texto))

    async def _religada_em(self, id_lead: str) -> Any:
        ler = getattr(self.repo, "religada_em", None)
        if ler is None:
            return None
        try:
            return await ler(id_lead)
        except Exception:
            log.exception("falha ao ler quando a IA foi religada no lead %s", id_lead)
            return None

    async def _equipe_falou_por_ultimo(self, id_lead: str, pendentes: list[Any],
                                       historico: list[Any] | None = None) -> bool:
        """A equipe respondeu depois da última mensagem do lead que espera resposta (guardada durante a desativação).
        historico: o do turno (40 últimas, já lido); as 20 últimas dele são exatamente historico(id_lead, 20)."""
        ultima_do_lead = max((m.enviada_em for m in pendentes if m.enviada_em), default=None)
        if ultima_do_lead is None:
            return False
        if historico is not None:
            return any(self._resposta_da_equipe(m, ultima_do_lead) for m in historico[-20:])
        try:
            historico = await self.repo.historico(id_lead, 20)
        except Exception:
            log.exception("falha ao ler o histórico do lead %s", id_lead)
            return False
        return any(self._resposta_da_equipe(m, ultima_do_lead) for m in historico)

    @classmethod
    def _resposta_da_equipe(cls, m: Any, depois_de: Any) -> bool:
        """Fala da equipe depois da mensagem do lead; a boas-vindas automática do WhatsApp não é resposta (09/12) e o
        aviso "🕘 Aguardando mensagem" também não (11/12: dois leads da Coelho ficaram sem resposta por ele, um com
        pergunta aberta). Mesmo filtro da equipe atendendo (_fala_real_da_equipe)."""
        texto = unicodedata.normalize("NFKD", str(getattr(m, "texto", "") or "")).encode("ascii", "ignore").decode()
        return getattr(m, "autor", None) == "humano" and bool(m.enviada_em) and m.enviada_em > depois_de \
            and not cls._BOAS_VINDAS_AUTOMATICA.search(texto) and cls._fala_real_da_equipe(m)

    async def _assinou_pela_equipe(self, id_lead: str) -> bool:
        """O contrato foi assinado fora do que a IA gerou (link da equipe conferido, card em "assinado")."""
        consulta = getattr(self.repo, "assinou_pela_equipe", None)
        if consulta is None:
            return False
        try:
            return bool(await consulta(id_lead))
        except Exception:                            # a conferência nunca segura o atendimento
            log.exception("conferência de contrato assinado pela equipe falhou")
            return False

    def _por_que_nao_atende(self, escritorio: Escritorio, agente: Agente | None, lead: Lead,
                            etapa: Any, modo: str) -> str | None:
        if modo == "laboratorio":
            return None if (agente and etapa) else "agente_sem_etapa"
        if escritorio.situacao != "ativo":
            return "escritorio_inativo"              # cliente suspenso ou encerrado: silêncio, sem evento nem nota no chat dele
        # IA desligada ou agente pausado só viram nota quando o lead está ativo: com humano ou encerrado,
        # a IA não atenderia de qualquer jeito (como no n8n, que olhava primeiro a IA do próprio lead).
        if escritorio.ia_desligada:
            return "ia_desligada_no_escritorio" if lead.estado == "ativo" else "lead_" + lead.estado
        if not agente:
            return "canal_sem_agente"
        if agente.situacao != "ativo":
            return "agente_pausado" if lead.estado == "ativo" else "lead_" + lead.estado
        # Antes do estado do lead: quem chega no teste já entra com a IA desativada (07/12), e o motivo do turno segue
        # sendo o teste enquanto o filtro estiver ligado.
        if modo == "teste" and lead.telefone not in self._numeros_de_teste(escritorio, agente):
            return "modo_teste"
        if lead.estado != "ativo":
            return "lead_" + lead.estado
        if not etapa:
            return "agente_sem_etapa"
        if agente.produto == "catalogo":
            if etapa.codigo not in produtos.carregar(agente.produto, agente.config).papeis:
                # Contrato assinado (ou outra etapa fora dos papéis): sem papel não há agente. Antes o turno caía no
                # papel inicial, o SDR recomeçava a qualificação e a etapa e o card voltavam para SDR.
                return "etapa_terminal"
            if not self._instrucao_do_catalogo(agente, etapa):
                return "sem_prompt"                  # sem prompt a IA responderia só com o bloco de formato
        return None

    @staticmethod
    def _instrucao_do_catalogo(agente: Agente, etapa: Any) -> str:
        """Instrução do papel do lead no agente do catálogo (vazio quando a etapa não é um papel: nunca o inicial)."""
        produto = produtos.carregar(agente.produto, agente.config)
        if etapa.codigo not in produto.papeis:
            return ""
        usada = agente.etapa(etapa.codigo)
        return ((usada.instrucao if usada else None) or "").strip()

    async def _ler_base(self, agente: Agente) -> tuple[Any, Any]:
        """Trechos indexados e documentos ainda sem índice do agente, juntos."""
        trechos, sem_indice = await self._juntos(self.repo.trechos_do_agente(agente.id),
                                                 self.repo.documentos_do_agente(agente.id))
        return trechos, sem_indice

    async def _conhecimento(self, agente: Agente, pendentes: list[Any], historico: list[Any],
                            papel: str | None = None, lidos_base: Any = None) -> dict[str, Any]:
        """Base de conhecimento do turno (docs/BASE_DE_CONHECIMENTO.md): o que é pequeno fica fixo no sistema; a busca
        pela fala nova do lead começa aqui, como tarefa, e roda junto do extrator (o turno espera em "_busca")."""
        from app import conhecimento as base
        from app import conhecimento_indice as indice
        from app.cerebro.sinais import tem_audio_de_pedido

        config = dict(agente.config.get("conhecimento") or {})
        try:
            if lidos_base is None:
                lidos_base = await self._ler_base(agente)               # escopo: agente (= escritório + produto)
            if isinstance(lidos_base, BaseException):
                raise lidos_base
            trechos, sem_indice = lidos_base
            real = self.vetorizador is not None and not getattr(self.vetorizador, "falso", False)
            preparo = indice.preparar(config, papel, indexados=trechos, sem_indice=sem_indice,
                                      modelo_vetor=getattr(self.vetorizador, "modelo", None) if real else None)
            limites = indice.limites(config)
        except Exception:                            # noqa: BLE001 - a base nunca derruba o turno
            log.warning("base de conhecimento indisponível; turno segue com o conhecimento da config", exc_info=True)
            return {**{k: config[k] for k in ("dados_escritorio", "faq", "objecoes") if config.get(k)},
                    "_tem_audio_de_pedido": tem_audio_de_pedido(config)}
        ultima = base.ultima_pergunta_da_ia([{"autor": m.autor, "texto": m.para_a_ia()} for m in historico])
        busca = asyncio.create_task(indice.buscar(
            preparo.candidatos, [m.para_a_ia() for m in pendentes if m.para_a_ia()], papel=papel, ultima_pergunta_ia=ultima,
            vetorizador=self.vetorizador, cache=self._cache_consultas, minimo=limites["minimo"], teto=limites["teto"],
            quantos=limites["quantos"]))
        return {**preparo.fixo, "base": True, "_busca": busca, "_tem_audio_de_pedido": tem_audio_de_pedido(config)}

    async def _depois_da_busca(self, agente: Agente, entrada: cerebro.Entrada, saida: cerebro.Saida) -> None:
        """Custo do embedding da consulta no consumo do turno; busca que o turno não usou é cancelada; dimensão errada avisa."""
        pendente = (entrada.conhecimento or {}).get("_busca")
        if isinstance(pendente, asyncio.Task):
            if not pendente.done():
                pendente.cancel()                    # o turno saiu antes de usar (pedido de humano, sinal, falha)
                return
            pendente = None if pendente.cancelled() or pendente.exception() else pendente.result()
        if pendente is None:
            return
        if pendente.chamada is not None:
            saida.chamadas.append(pendente.chamada)
        saida.contexto.setdefault("conhecimento", pendente.para_contexto())
        if pendente.dimensao_diferente:
            saida.eventos.append({"tipo": "base_dimensao_diferente", "gravidade": "aviso", "responsavel": "lawchat",
                                  "descricao": "Os vetores da base foram gerados com outro modelo; a busca usou palavras "
                                               "e a base volta para a reindexação.", "detalhe": {}})
            if reindexar := getattr(self.repo, "reindexar_base", None):
                await reindexar(agente.id, getattr(self.vetorizador, "modelo", ""), getattr(self.vetorizador, "dimensoes", 0))

    async def _registrar_lacuna(self, escritorio: Escritorio, agente: Agente, lead: Lead, id_turno: str,
                                saida: cerebro.Saida) -> None:
        """Pergunta que a IA não achou na base (base.sem_resposta) vira lacuna para o painel (soma "vezes")."""
        registro = saida.contexto.get("conhecimento") or {}
        registrar = getattr(self.repo, "registrar_lacuna", None)
        if not registro.get("sem_resposta") or registrar is None:
            return
        try:
            await registrar(id_escritorio=escritorio.id, id_agente=agente.id, papel=registro.get("papel"),
                            pergunta=registro["sem_resposta"], id_lead=lead.id, id_turno=id_turno)
        except Exception:                            # noqa: BLE001 - a lacuna nunca derruba o turno
            log.warning("falha ao registrar a pergunta sem resposta", exc_info=True)

    async def _ler_para_o_turno(self, escritorio: Escritorio, agente: Agente, lead: Lead,
                                historico: list[Any] | None, consumo: bool = True) -> dict[str, Any]:
        """Tudo o que o turno lê do banco antes da IA, ao mesmo tempo (antes: ~9 idas em fila). Cada resultado pode ser
        a exceção da leitura: quem usa decide (_valor sobe o erro; a base cai no conhecimento da config, como antes)."""
        funcoes = agente.config.get("funcoes") or {}
        nomes = ("consumo", "historico", "fatos", "fatos_sistema", "comeco", "base", "contrato", "credito",
                 "midias_roteiro")
        credito = getattr(self.repo, "credito_restante", None)
        # Áudios dinâmicos (migração 021): a mídia de hoje de cada marcador do roteiro (agente do catálogo com produto).
        midias = getattr(self.repo, "midias_do_roteiro", None)
        id_produto = ((agente.config.get("catalogo") or {}).get("id_produto_biblioteca")
                      if isinstance(agente.config.get("catalogo"), dict) else None)
        resultados = await _em_paralelo(
            self._conferir_consumo(escritorio) if consumo else self._nada(None),
            self._nada(historico) if historico is not None else self.repo.historico(lead.id, memoria.CONVERSA_INTEIRA),
            self.repo.fatos_vigentes(lead.id),
            self.repo.fatos_do_sistema(lead.id),
            memoria.ler_comeco(self.repo, lead.id),
            self._ler_base(agente),
            self._contrato_do_agente(escritorio, agente) if funcoes.get("contrato_zapsign") else self._nada(None),
            credito(escritorio.id) if (consumo and credito) else self._nada(None),     # créditos acabando: nota
            midias(escritorio.id, str(id_produto)) if (midias and id_produto) else self._nada({}),
            return_exceptions=True)
        for resultado in resultados:
            if isinstance(resultado, asyncio.CancelledError):
                raise resultado
        return dict(zip(nomes, resultados))

    @staticmethod
    def _valor(resultado: Any) -> Any:
        if isinstance(resultado, BaseException):
            raise resultado
        return resultado

    @staticmethod
    def _midias_do_roteiro(resultado: Any) -> dict[str, str]:
        """Mapa marcador -> URL lido para o turno. Erro na leitura nunca derruba o turno: os marcadores saem e a IA
        segue em texto nesses pontos."""
        if isinstance(resultado, BaseException):
            log.warning("falha ao ler as mídias do roteiro: %s", type(resultado).__name__, exc_info=resultado)
            return {}
        return dict(resultado) if isinstance(resultado, dict) else {}

    @staticmethod
    def _novas_antes_da_pergunta(pendentes: list[Any], historico: list[Any] | None) -> bool:
        """Todas as mensagens novas do lead saíram antes da última pergunta da IA (chegaram enquanto ela respondia)."""
        envios = [m.enviada_em for m in pendentes if getattr(m, "enviada_em", None)]
        pergunta = max((m.enviada_em for m in historico or [] if getattr(m, "autor", None) == "ia"
                        and "?" in str(getattr(m, "texto", "") or "") and getattr(m, "enviada_em", None)), default=None)
        return bool(envios) and pergunta is not None and len(envios) == len(pendentes) and max(envios) < pergunta

    async def _contrato_do_lead(self, id_lead: str) -> dict[str, Any] | None:
        """O contrato que está com o lead: de qual caso é e quem assina (só no agente com mais de um modelo)."""
        ler = getattr(self.repo, "contrato_do_lead", None)
        return await ler(id_lead) if ler else None

    async def _contrato_largado(self, id_lead: str, hash_dados: str) -> bool:
        ler = getattr(self.repo, "contrato_largado", None)
        return bool(await ler(id_lead, hash_dados)) if ler else False

    async def _corrigiu_depois_de_assinar(self, lead: Lead, pendentes: list[Any]) -> str:
        """Já assinou e agora diz outra idade ("na verdade ele tem 19"): a IA não atende mais, mas a equipe precisa saber que o
        contrato assinado é do caso errado. "" = nada a avisar."""
        from app.cerebro import leitura_do_caso
        from app.contrato import escolha

        try:
            falas = [m.para_a_ia() for m in pendentes if m.para_a_ia() and not m.para_a_ia().startswith("[")]
            lida = leitura_do_caso.ler(leitura_do_caso.perguntado([]), falas, {}).get("beneficiario_idade")
            contrato = await self._contrato_do_lead(lead.id) if lida else None
        except Exception:                                # aqui a IA já não atende: um aviso a menos nunca derruba o turno
            log.exception("não deu para conferir o contrato assinado do lead %s", lead.id)
            return ""
        if not contrato or contrato["situacao"] != "assinado" or not contrato["com_caso"]:
            return ""
        if (lida[0] < 18) == (contrato["caso"] == "crianca"):
            return ""
        return (f"o lead já assinou o contrato de {escolha.NOMES[contrato['caso']]} e agora falou em {lida[0]} anos. Confira a idade "
                "de quem vai receber: se for essa, o contrato precisa ser refeito")

    async def _montar_entrada(self, escritorio: Escritorio, agente: Agente, lead: Lead,
                              etapa: str, pendentes: list[Any], lidos: dict[str, Any] | None = None) -> cerebro.Entrada:
        if lidos is None:
            lidos = await self._ler_para_o_turno(escritorio, agente, lead, None, consumo=False)
        gravado = self._valor(lidos["historico"]) or []
        lido, outra_resposta = await responder_de_novo.conversa(self.repo, lead.id, pendentes, gravado)
        completo = _sem_eco_importado(lido)
        historico = _sem_eco_importado(lido[-memoria.JANELA:])

        def falas(mensagens: list[Any]) -> list[dict[str, Any]]:
            # "quando" é do motor (quem volta horas depois com "bom dia"); a IA lê só autor e texto.
            return [{"autor": "você" if m.autor == "ia" else ("atendente" if m.autor == "humano" else m.autor),
                     "texto": m.para_a_ia(), "quando": getattr(m, "enviada_em", None)} for m in mensagens if m.para_a_ia()]
        modelos = agente.config.get("modelos", {})
        produto = produtos.carregar(agente.produto, agente.config)
        etapa_atual = agente.etapa(etapa)
        from app import supervisor
        pool = getattr(self.repo, "_pool", None) or getattr(self.repo, "pool", None)
        # Supervisor ativo (dono, 20/12): julga a troca antes de ela valer. Em silêncio, julga depois, pela fila.
        modelo_supervisor = supervisor.modelo() if (not self.config.modelo_falso and pool is not None
                                                    and agente.config.get("supervisor") is not False
                                                    and await supervisor.ativo(pool)) else None
        obrigatorios_contrato, modelos_contrato = self._valor(lidos["contrato"]) or (None, None)
        return cerebro.Entrada(
            modelo_supervisor=modelo_supervisor,
            escritorio=escritorio.nome,
            agente=agente.nome,
            etapa=etapa,
            novas=[m.para_a_ia() for m in pendentes if m.para_a_ia()] or ["(mensagem vazia)"],
            fatos=self._valor(lidos["fatos"]),
            historico=falas(historico),
            conversa_inteira=falas(completo),
            conversa_cortada=len(gravado) >= memoria.CONVERSA_INTEIRA,
            instrucoes={e.codigo: ajustes.instrucao(agente.config, e.codigo, e.instrucao) for e in agente.etapas},
            honorarios=agente.config.get("honorarios") or escritorio.config.get("honorarios"),
            midias={chave: m.get("descricao", "") for chave, m in agente.config.get("midias", {}).items()},
            produto=produto,
            mensagens_fixas=agente.config.get("mensagens_fixas", {}),
            modelo_extrator=modelos.get("extrator") or self.config.modelo_padrao,
            conhecimento=await self._conhecimento(agente, pendentes, historico, papel=(
                etapa if agente.produto != "catalogo" or etapa in produto.papeis else produto.etapa_inicial()),
                lidos_base=lidos["base"]),
            fatos_sistema=self._valor(lidos["fatos_sistema"]),
            comeco_conversa=self._valor(lidos["comeco"]),
            temperatura=agente.config.get("temperatura") if agente.produto == "catalogo" else None,
            enriquecer=self._enriquecer_por_cep if (agente.config.get("funcoes") or {}).get("buscar_cep") else None,
            obrigatorios_contrato=obrigatorios_contrato,
            modelos_contrato=modelos_contrato or None,
            contrato_atual=await self._contrato_do_lead(lead.id) if modelos_contrato else None,
            modelo_auditor=None if (self.config.modelo_falso or agente.config.get("auditor") is False)
                           else (modelos.get("auditor") or os.environ.get("AGENTESIA_MODELO_AUDITOR", "gpt-6-luna")),
            # Verificador antes do envio (11/12): pergunta que o lead já respondeu não sai. `verificador: false` desliga.
            modelo_verificador=None if (self.config.modelo_falso or agente.config.get("verificador") is False)
                               else (modelos.get("verificador") or os.environ.get("AGENTESIA_MODELO_VERIFICADOR",
                                                                                  "gpt-6-luna")),
            modelo_etapa=(etapa_atual.modelo if etapa_atual and etapa_atual.modelo else None)
                         or modelos.get("etapa") or self.config.modelo_padrao,
            esforco_etapa=modelos.get("esforco", "medium"),
            midias_roteiro=ajustes.midias(agente.config, self._midias_do_roteiro(lidos.get("midias_roteiro", {}))),
            # A origem de cada mensagem nova (AA P34): o nome dito só no áudio transcrito não vai para o cumprimento.
            novas_de_audio=[m.para_a_ia() for m in pendentes if m.tipo == "audio" and m.para_a_ia()],
            novas_antes_da_pergunta=not outra_resposta and self._novas_antes_da_pergunta(pendentes, historico),
            anuncios_de_outros=await self._anuncios_de_outros(escritorio, agente, historico),
            nomes_da_equipe=await self._nomes_da_equipe(escritorio, pendentes),
        )

    async def _nomes_da_equipe(self, escritorio: Escritorio, pendentes: list[Any]) -> list[str]:
        """Nomes dos usuários ativos do escritório, só quando o lead chama alguém pelo nome ("oi Manu", 14/12): quem fala
        com a equipe não é lead (cerebro._contato_interno). Falha na leitura = lista vazia."""
        ler = getattr(self.repo, "nomes_da_equipe", None)
        if ler is None or not cerebro.chamados_pelo_nome([m.para_a_ia() or "" for m in pendentes]):
            return []
        try:
            return list(await ler(escritorio.id) or [])
        except Exception:
            log.exception("falha ao ler a equipe do escritório %s", escritorio.id)
            return []

    NOME_DA_FAMILIA = {"auxilio_acidente": "Auxílio-Acidente", "salario_maternidade": "Salário-Maternidade",
                       "bpc_infantil": "BPC/LOAS", "bpc_idoso": "BPC/LOAS", "bpc_geral": "BPC/LOAS",
                       "reativacao_bpc": "BPC suspenso", "pedido_em_analise": "Pedido em Análise"}

    async def _anuncios_de_outros(self, escritorio: Escritorio, agente: Agente, historico: list[Any]) -> list[dict[str, Any]]:
        """Na 1ª resposta da conversa: a mensagem do anúncio de cada OUTRO produto ativo do escritório (outra família).
        O motor não troca de produto nem de agente (decisão 1): se a 1ª mensagem for o anúncio de outro produto, a IA
        acolhe e o sinal outro_beneficio avisa a equipe (app/cerebro/entrada_do_lead.py). Falha na leitura = lista vazia."""
        ler = getattr(self.repo, "agentes_ativos_do_escritorio", None)
        if ler is None or agente.produto != "catalogo" or any(m.autor == "ia" for m in historico):
            return []
        from app.cerebro import catalogo as cat
        try:
            outros = await ler(escritorio.id)
        except Exception:
            log.exception("falha ao ler os produtos do escritório %s", escritorio.id)
            return []
        minha = cat.familia_do_produto(agente.config)
        anuncios: list[dict[str, Any]] = []
        for outro in outros or []:
            config = outro.get("config") or {}
            if str(outro.get("id")) == str(agente.id) or outro.get("produto") != "catalogo":
                continue
            familia = cat.familia_do_produto(config)
            if familia == minha or (cat.e_bpc(familia) and cat.e_bpc(minha)):
                continue
            padroes = [p.pattern for p in cat.mensagens_do_anuncio(config, familia, geral=False)]
            nome = str((config.get("catalogo") or {}).get("nome") or self.NOME_DA_FAMILIA.get(familia) or "").strip()
            if padroes and nome:
                anuncios.append({"nome": nome, "familia": familia, "padroes": padroes})
        return anuncios

    async def _mensagem_nova_antes_de_enviar(self, lead: Lead, id_turno: str) -> bool:
        """Mensagem do lead que chegou depois da última conferência do turno (o lote do turno já foi marcado). Cortesia
        ("ok", "obrigado", 👍) não muda a resposta. Falha na leitura nunca impede o envio."""
        vistas = self._vistas_na_conferencia.get(id_turno)
        if vistas is None:
            return False
        try:
            novas = [m for m in await self.repo.mensagens_pendentes(lead.id) if m.id not in vistas]
        except Exception:
            log.exception("falha ao conferir mensagem nova antes do envio (lead %s)", lead.id)
            return False
        return bool(novas) and not so_cortesia(novas)

    async def _enviar(self, escritorio: Escritorio, agente: Agente, lead: Lead, id_turno: str,
                      saida: cerebro.Saida, modo: str, lidos: tuple[Any, str | None] | None = None,
                      pronta_em: float | None = None) -> tuple[bool, int]:
        """Envia cada parte. Uma parte que falha não para as outras. Devolve (completo, partes entregues); completo é False quando o envio parou porque
        o lead saiu da IA (atendente assumiu entre uma parte e outra).

        Token: só o do próprio escritório (integração e, como reserva, a coluna antiga; a mesma fonte do Executor e
        do follow-up). Sem token não há envio nem nota possível: evento de cadastro (vai para a central) e as partes
        ficam gravadas como 'falhou'. O token global do .env só vale no modo de laboratório (AGENTESIA_MODO_LAB=1).

        lidos: (canal, token) já lidos junto das gravações do turno. pronta_em: instante (relógio do loop) em que a
        resposta ficou pronta; a pausa de digitação da 1ª parte conta dali (o tempo das gravações entra nela)."""
        de_verdade = modo != "laboratorio" and self.helena is not None
        if lidos is None and id_turno in self._preparo_do_envio:
            lidos, pronta_em = self._preparo_do_envio[id_turno]
        if lidos is None:
            canal, token = await self._juntos(self.repo.canal(lead.id_canal),
                                              self._token_helena(escritorio) if de_verdade else self._nada(None))
        else:
            canal, token = lidos
        relogio = asyncio.get_running_loop()
        gravando: list[asyncio.Future[Any]] = []             # gravação de cada parte, enquanto a próxima "digita"
        primeira = [True]

        async def pausar(parte: dict[str, Any]) -> None:
            # Pausa de digitação. A da 1ª parte conta de quando a resposta ficou pronta: as gravações do turno já
            # gastaram parte dela (o lead não espera as duas coisas uma depois da outra).
            espera = float(parte.get("espera_s", 0))
            if primeira[0] and pronta_em is not None:
                espera = max(0.0, espera - (relogio.time() - pronta_em))
            primeira[0] = False
            await asyncio.sleep(espera)
        if de_verdade and not token:
            saida.eventos.append({"tipo": "escritorio_sem_token_helena", "gravidade": "erro", "responsavel": "cadastro",
                                  "descricao": "O escritório não tem a integração do WhatsApp cadastrada: a resposta da IA "
                                               "não foi enviada. Cadastre a integração no painel.", "detalhe": {}})
        enviadas: list[str] = []
        entregues = 0
        partes = list(saida.mensagens)
        interrompido = False
        if de_verdade and token and lead.id_sessao_helena and len(partes) > 1:
            # Rede para o reinício no meio do envio (deploy): a fila, que fica no banco, confere daqui a 90 s e manda o
            # que faltou se o turno tiver sido cortado (acoes._retomar_envio). Envio completo: ela não faz nada.
            try:
                await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, acoes=[{
                    "tipo": "retomar_envio", "chave_unica": f"{id_turno}:retomar", "atraso_s": self.ESPERA_RETOMAR_ENVIO_S,
                    "dados": {"id_turno": id_turno, "partes": [
                        {"texto": p.get("texto")} if p["tipo"] == "texto" else
                        {"url": p.get("url") or agente.config.get("midias", {}).get(p.get("chave", ""), {}).get("url")}
                        for p in partes]}}])
            except Exception:                                # a rede é um extra: nunca derruba o envio
                log.exception("falha ao agendar a retomada do envio do turno %s", id_turno)
        for posicao, parte in enumerate(partes):
            texto = parte.get("texto") if parte["tipo"] == "texto" else None
            url = (parte.get("url") or agente.config.get("midias", {}).get(parte.get("chave", ""), {}).get("url")) if parte["tipo"] == "midia" else None
            if url and self._ptv_fora_do_horario(url, parte, agente, escritorio):
                # Vídeo de apresentação (ptv.mp4) só das 8h às 20h, como no n8n: fora disso a parte é pulada.
                saida.contexto.setdefault("midia_pulada", []).append({"url": url, "motivo": "fora_do_horario_comercial"})
                continue
            if url and de_verdade and token and await self._midia_quebrada(escritorio, lead, url, saida):
                continue                                 # link quebrado: não envia, avisa a equipe e segue com o texto
            id_externo, situacao, erro = None, "enviada", None
            ja_esperou, previa = False, None
            if de_verdade and token and lead.id_sessao_helena:
                # Antes de CADA parte (a 1ª também: a IA pensou por segundos e as gravações correram) o atendente pode ter
                # assumido ou a equipe desligado a IA (no lead, no agente ou no escritório): a pausa de digitação
                # acontece primeiro e lead, agente e escritório são relidos frescos. As partes que faltam não são
                # gravadas como mensagem (o lead não as viu; situacao_envio não tem 'cancelada') e ficam no contexto.
                if self.digitar:
                    await pausar(parte)
                ja_esperou = True
                if motivo := await self._parar_o_envio(lead):
                    restantes = [p.get("texto") if p["tipo"] == "texto" else (p.get("url") or p.get("chave"))
                                 for p in partes[posicao:]]
                    saida.contexto["envio_interrompido"] = {"motivo": motivo, "partes_nao_enviadas": restantes}
                    saida.eventos.append({"tipo": "envio_interrompido", "gravidade": "info", "responsavel": "lawchat",
                                          "descricao": f"A IA parou de enviar a resposta no meio: o lead saiu da IA "
                                                       f"({motivo}). {len(restantes)} parte(s) não foram enviadas.",
                                          "detalhe": {"motivo": motivo, "partes_nao_enviadas": len(restantes)}})
                    interrompido = True
                    break
                if not enviadas and not entregues and await self._mensagem_nova_antes_de_enviar(lead, id_turno):
                    # 14/12 (Coelho 3395d54d): "Eu acho que foi 2004" chegou 1,5 s depois da última conferência, durante
                    # a pausa de digitação, e a IA mandou "Em que mês e ano aconteceu o acidente?". Antes da 1ª parte, a
                    # resposta que não viu a mensagem nova não sai: o turno da mensagem nova responde com tudo.
                    saida.contexto["envio_interrompido"] = {"motivo": "chegou_mensagem_nova", "partes_nao_enviadas": len(partes)}
                    saida.eventos.append({"tipo": "envio_interrompido", "gravidade": "info", "responsavel": "lawchat",
                                          "descricao": "A IA não enviou a resposta: o lead mandou mensagem nova enquanto "
                                                       "ela digitava. A próxima resposta já considera a mensagem nova.",
                                          "detalhe": {"motivo": "chegou_mensagem_nova", "partes_nao_enviadas": len(partes)}})
                    interrompido = True
                    break
            if de_verdade and not token:
                situacao, erro = "falhou", "sem token da Helena"
            elif de_verdade:
                try:
                    if not lead.id_sessao_helena:
                        # Lead da Inlead (app/inlead.py): ninguém escreveu ainda, é a IA quem começa. A parte abre o
                        # atendimento na Central; qualquer outro lead sem atendimento continua sendo falha.
                        if not (canal and lead.telefone and await self._abre_atendimento(lead)):
                            raise ErroHelena("lead sem atendimento aberto")
                        if self.digitar and not ja_esperou:
                            await pausar(parte)
                        # Sem a marca prévia da mídia aqui: a retomada não sabe abrir atendimento, e a marca deixaria o
                        # lead do quiz sem resposta se o servidor caísse neste envio. Sem ela, o turno inteiro recomeça.
                        id_externo = await self._abrir_atendimento(escritorio, agente, lead, canal, token, texto, url)
                    else:
                        if self.digitar and not ja_esperou:
                            await pausar(parte)
                        if id_turno in self._nota_antes_do_envio:
                            await self._nota_antes_da_primeira_parte(escritorio, lead, id_turno, token)
                        previa = await self._midia_antes_do_envio(lead, id_turno, url)
                        id_externo = await self.helena.enviar(           # type: ignore[union-attr]
                            token=token, id_sessao=lead.id_sessao_helena,
                            id_canal=canal.id_canal_helena if canal else None, texto=texto, url_arquivo=url,
                        )
                    tempos.marcar("primeira_parte_enviada")
                except asyncio.CancelledError:
                    raise
                except Exception as falha:              # ErroHelena e qualquer outro: uma parte nunca para as outras
                    detalhe = str(falha) if isinstance(falha, ErroHelena) else f"erro interno: {type(falha).__name__}"
                    if not isinstance(falha, ErroHelena):
                        log.exception("erro inesperado ao enviar parte do turno %s", id_turno)
                    if detalhe.startswith("sem_confirmacao"):
                        # Timeout depois de enviado, 502/504: a Helena pode já ter aceitado. É 'talvez enviada', não
                        # falha: conta como entregue (não desfaz a troca de etapa nem marca NÃO ENTREGUE no histórico).
                        # O eco MESSAGE_SENT liga a linha ao id real (ligar_eco_a_ia); se ele já chegou, adota o id.
                        id_externo = await self._eco_ja_chegou(lead, texto, url, previa)
                        if id_externo:
                            situacao, erro = "enviada", None
                        else:
                            situacao, erro = "pendente", detalhe
                            saida.eventos.append({
                                "tipo": "envio_sem_confirmacao", "gravidade": "aviso", "responsavel": "provedor",
                                "descricao": f"O WhatsApp não confirmou o envio de uma parte da resposta ({detalhe}); "
                                             "ela pode ter chegado ao lead. Confira a conversa.",
                                "detalhe": {"trecho": (texto or url or "")[:200]}})
                    else:
                        situacao, erro = "falhou", detalhe
                        saida.eventos.append({"tipo": "envio_falhou", "gravidade": "erro", "responsavel": "provedor",
                                              "descricao": f"Parte da resposta não foi enviada ({detalhe}).",
                                              "detalhe": {"trecho": (texto or url or "")[:200]}})
            # Mídia: o tipo pela extensão e a URL inteira no histórico (a regra "não envie de novo se o link já está no
            # histórico" do roteiro compara o link; o prefixo "[mídia enviada:" é lido pelo painel e pela avaliação).
            # Parte que não chegou ao lead entra no histórico marcada: a IA não pode presumir que ele viu.
            if situacao == "falhou":
                extraido = "[NÃO ENTREGUE ao lead] " + (texto if texto is not None else f"mídia {url or parte.get('chave')}")
            else:
                extraido = None if texto is not None else f"[mídia enviada: {url or parte.get('chave')}]"
            # A gravação da parte corre enquanto a próxima parte "digita" (enviada_em é o de agora: a ordem fica certa).
            gravando.append(asyncio.ensure_future(self._gravar_parte(
                lead=lead, autor="ia", tipo="texto" if texto is not None else self.tipo_da_midia(url),
                texto=texto, texto_extraido=extraido,
                url_midia=url, enviada_em=agora(), id_externo=id_externo, id_turno=id_turno,
                situacao_envio=situacao, erro=erro, **({"previa": previa} if previa else {}),
            )))
            if situacao in ("enviada", "pendente"):           # 'pendente' = talvez enviada (sem confirmação)
                entregues += 1
                # B7: o turno que quebrar depois daqui não é desfeito (o lead já ouviu parte da resposta).
                saida.contexto["partes_entregues"] = int(saida.contexto.get("partes_entregues") or 0) + 1
            if id_externo:
                enviadas.append(id_externo)
                if url and self.digitar and posicao < len(partes) - 1:
                    # A Helena e o WhatsApp baixam o arquivo antes de entregar: sem esta pausa, o texto seguinte chegava
                    # antes do vídeo (o n8n esperava depois de cada envio e 10 s depois do vídeo de apresentação).
                    await asyncio.sleep(self._espera_depois_da_midia(url, parte, agente))
        if gravando:
            await asyncio.gather(*gravando)                  # cada uma já registra a própria falha
        if enviadas:
            # O envio é assíncrono (a Helena só diz que entrou na fila): 1 min depois, a fila confere a entrega e
            # transforma FAILED em 'falhou' + envio_falhou + nota (mídia apagada, URL renomeada...).
            try:
                await self.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=lead.id, id_turno=id_turno, acoes=[{
                    "tipo": "conferir_entrega", "chave_unica": f"{id_turno}:entrega", "atraso_s": self.ATRASO_CONFERIR_ENTREGA_S,
                    "dados": {"ids": enviadas, "id_turno": id_turno}}])
            except Exception:                                # conferir é um extra: nunca derruba o turno
                log.exception("falha ao agendar a conferência de entrega do turno %s", id_turno)
        return not interrompido, entregues

    async def _abre_atendimento(self, lead: Lead) -> bool:
        """O lead veio de um formulário da Inlead e espera a IA começar (pode abrir o atendimento)."""
        pool = getattr(self.repo, "_pool", None)
        if pool is None or not hasattr(self.helena, "abrir_atendimento"):
            return False
        from app import inlead
        try:
            return await inlead.abre_atendimento(pool, lead.id)
        except Exception:
            log.exception("falha ao conferir se o lead %s veio da Inlead", lead.id)
            return False

    async def _abrir_atendimento(self, escritorio: Escritorio, agente: Agente, lead: Lead, canal: Any, token: str,
                                 texto: str | None, url: str | None, id_modelo: str | None = None,
                                 parametros: dict[str, str] | None = None) -> str | None:
        """Envia a parte abrindo o atendimento; guarda o atendimento no lead e põe a nota com as respostas do
        formulário. Sem o id do atendimento a parte foi enviada do mesmo jeito: a próxima parte tenta de novo.
        No número oficial a parte é a mensagem aprovada (id_modelo) escolhida no link da Inlead."""
        id_externo, id_sessao = await self.helena.abrir_atendimento(       # type: ignore[union-attr]
            token=token, de=canal.numero_normalizado, para=lead.telefone or "",
            id_canal=canal.id_canal_helena, texto=texto, url_arquivo=url, id_modelo=id_modelo, parametros=parametros)
        if id_sessao:
            lead.id_sessao_helena = id_sessao
            await self.repo.atualizar_lead(lead.id, id_sessao_helena=id_sessao)
            await self._completar_inlead(escritorio, agente, lead, token)
        else:
            log.warning("atendimento aberto para o lead %s, mas a Helena não devolveu o id", lead.id)
        return id_externo

    async def _completar_inlead(self, escritorio: Escritorio, agente: Agente, lead: Lead, token: str | None = None) -> None:
        """Lead da Inlead que acabou de ganhar atendimento (pela 1ª parte da IA, pela mensagem aprovada ou pela mensagem
        do próprio lead): card na coluna SDR e etiqueta SDR (a recepção da Inlead os deixou para cá; a fila não repete)
        e a nota com as respostas do quiz. Uma vez só: depois da nota, nada a fazer. Nunca derruba a recepção."""
        pool = getattr(self.repo, "_pool", None)
        if pool is None or not lead.id_sessao_helena or self.helena is None:
            return
        from app import inlead
        try:
            pendente = await inlead.nota_pendente(pool, lead.id)
            if not pendente:
                return
            await inlead.comecou(pool, pendente[0])
            if await inlead.lead_novo_da_inlead(pool, pendente[0]):
                await self._lead_novo(escritorio, agente, lead)
            token = token or await self._token_helena(escritorio)
            if token:
                await self.helena.nota(token=token, id_sessao=lead.id_sessao_helena, texto=pendente[1])
                await inlead.nota_enviada(pool, pendente[0])
        except Exception:                                    # a nota é um extra: nunca derruba
            log.exception("falha ao completar o lead da Inlead %s (nota e card)", lead.id)

    VARIAVEL_LINK_AVALIACAO = "LINK AVALIACAO GOOGLE"

    def _guardar_link_de_avaliacao(self, agente: Agente, entrada: cerebro.Entrada, saida: cerebro.Saida) -> None:
        """O link de avaliação do Google (variável {{LINK AVALIACAO GOOGLE}} do agente) sai no máximo uma vez por
        conversa e nunca para quem foi desqualificado (nesta resposta ou antes). A linha com o link sai do balão; o
        balão que fica vazio sai da resposta. agente.config["avaliacao_google_ao_desqualificado"] = true libera o envio
        ao desqualificado (o padrão é bloquear)."""
        from app.cerebro import catalogo

        link = catalogo.valores_das_variaveis(None, None, None, agente.config).get(self.VARIAVEL_LINK_AVALIACAO, "")
        chave = self._chave_do_link(link)
        if len(chave) < 8 or not saida.mensagens:
            return
        com_link = [m for m in saida.mensagens if m.get("tipo") == "texto" and chave in self._chave_do_link(m.get("texto"))]
        if not com_link:
            return
        desqualificado = ("desqualificado" in (saida.etapa_antes, saida.etapa_depois, entrada.etapa)
                          and not agente.config.get("avaliacao_google_ao_desqualificado"))
        ja_enviado = any(m.get("autor") == "você" and chave in self._chave_do_link(m.get("texto"))
                         for m in entrada.historico)
        if not (desqualificado or ja_enviado):
            return
        mensagens: list[dict[str, Any]] = []
        for m in saida.mensagens:
            if m in com_link:
                linhas = [l for l in str(m.get("texto") or "").split("\n") if chave not in self._chave_do_link(l)]
                texto = "\n".join(linhas).strip()
                if not texto:
                    continue
                m = {**m, "texto": texto}
            mensagens.append(m)
        saida.mensagens = mensagens
        motivo = "lead desqualificado" if desqualificado else "o link já tinha sido enviado nesta conversa"
        saida.contexto["link_avaliacao_bloqueado"] = motivo
        saida.eventos.append({"tipo": "link_avaliacao_bloqueado", "gravidade": "info", "responsavel": "lawchat",
                              "descricao": f"O link de avaliação do Google saiu da resposta da IA ({motivo}).",
                              "detalhe": {"motivo": motivo}})

    @staticmethod
    def _chave_do_link(texto: Any) -> str:
        """Texto para comparar links: sem protocolo, sem www, sem barra final, em minúsculas."""
        return re.sub(r"https?://(www\.)?", "", str(texto or "").strip().lower()).rstrip("/")

    NOTA_ANTES_TETO_S = 4.0

    async def _nota_antes_da_primeira_parte(self, escritorio: Escritorio, lead: Lead, id_turno: str, token: str) -> None:
        """A nota "Atendimento iniciado" direto na Helena, logo antes da 1ª parte (pela fila ela chegava DEPOIS da
        mensagem). A chave da fila é reservada como 'feita' antes (nunca sai duas vezes); se a nota falhar ou passar de
        NOTA_ANTES_TETO_S, volta para a fila (sai depois, como antes) e o envio da resposta segue sem esperar."""
        chave, texto = self._nota_antes_do_envio.pop(id_turno)
        nota = getattr(self.helena, "nota", None)
        reservar = getattr(self.repo, "reservar_acao_feita", None)
        if nota is None or reservar is None:
            return                                       # sem nota direta: a nota vai pela fila depois do envio
        try:
            if not await reservar(id_escritorio=escritorio.id, id_lead=lead.id, tipo="nota", chave_unica=chave,
                                  dados={"texto": texto}):
                return                                   # já anotada (ou na fila) por outro turno
        except Exception:
            log.exception("falha ao reservar a nota de início do lead %s", lead.id)
            return
        try:
            await asyncio.wait_for(nota(token=token, id_sessao=lead.id_sessao_helena, texto=texto), self.NOTA_ANTES_TETO_S)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("nota de início direta falhou no lead %s: vai pela fila", lead.id, exc_info=True)
            try:
                await self.repo.devolver_acao_para_fila(chave)   # type: ignore[attr-defined]
            except Exception:
                log.exception("falha ao devolver a nota de início do lead %s para a fila", lead.id)

    async def _parar_o_envio(self, lead: Lead) -> str | None:
        """Motivo para parar o envio agora (lead saiu da IA, IA desligada no escritório, agente pausado), ou None.
        Leitura fresca (sem cache). Falha na leitura não para o envio (o turno já conferiu tudo antes da IA)."""
        try:
            if ler := getattr(self.repo, "situacao_para_enviar", None):
                atual = await ler(lead.id)
                if not atual:
                    return None
                estado, motivo_estado = atual.get("estado"), atual.get("motivo_estado")
                ia_desligada = bool(atual.get("ia_desligada")) or (atual.get("situacao_escritorio") or "ativo") != "ativo"
                agente_parado = (atual.get("situacao_agente") or "ativo") != "ativo"
            else:                                        # repositório sem a leitura junta
                atual_lead = await self.repo.lead(lead.id)
                if not atual_lead:
                    return None
                estado, motivo_estado = atual_lead.estado, atual_lead.motivo_estado
                ia_desligada = agente_parado = False
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("falha ao reler o lead %s antes de enviar uma parte", lead.id)
            return None
        if estado != "ativo":
            return motivo_estado or "humano_assumiu_durante_envio"
        if ia_desligada:
            return "ia_desligada_no_escritorio"
        if agente_parado:
            return "agente_pausado"
        return None

    async def _midia_antes_do_envio(self, lead: Lead, id_turno: str, url: str | None) -> str | None:
        """A mídia entra na conversa como 'pendente' (talvez enviada) ANTES de ir para a Helena. 20/12: o servidor
        reiniciava entre o envio e a gravação, a nova versão não via o vídeo de abertura e mandava de novo. Na dúvida se
        saiu, não repete: o resto da resposta segue dali. Falha aqui nunca segura o envio."""
        if not url or not hasattr(self.repo, "trocar_previa_da_midia"):
            return None
        try:
            return await self.repo.gravar_mensagem(
                lead=lead, autor="ia", tipo=self.tipo_da_midia(url), texto=None, texto_extraido=f"[mídia enviada: {url}]",
                url_midia=url, enviada_em=agora(), id_externo=None, id_turno=id_turno, situacao_envio="pendente", erro=None)
        except Exception:
            log.exception("falha ao gravar a mídia antes do envio no turno %s", id_turno)
            return None

    async def _gravar_parte(self, previa: str | None = None, **campos: Any) -> None:
        try:
            if previa:
                await self.repo.trocar_previa_da_midia(previa, **campos)     # type: ignore[attr-defined]
            else:
                await self.repo.gravar_mensagem(**campos)
        except Exception:
            log.exception("falha ao gravar a parte enviada no turno %s", campos.get("id_turno"))

    ATRASO_CONFERIR_ENTREGA_S = 60
    ESPERA_RETOMAR_ENVIO_S = 90
    JANELA_DO_ECO_MIN = 15                                # eco de parte sem confirmação: até 15 min depois

    async def _eco_ja_chegou(self, lead: Lead, texto: str | None, url: str | None, previa: str | None = None) -> str | None:
        """Parte sem confirmação cujo eco (MESSAGE_SENT, origem API) chegou antes e foi gravado como 'automacao':
        devolve o id dele (a parte é gravada com esse id e a linha vira da IA). Mídia gravada antes do envio (previa): o
        eco pode já ter posto o id nela."""
        if not (buscar := getattr(self.repo, "eco_sem_dono", None)):
            return None
        try:
            if previa and (id_do_eco := await self.repo.id_do_eco_na_previa(previa)):     # type: ignore[attr-defined]
                return id_do_eco
            return await buscar(lead.id, texto=texto, url_midia=url, minutos=self.JANELA_DO_ECO_MIN)
        except Exception:                                    # reconciliar é um extra: nunca derruba o envio
            log.exception("falha ao procurar o eco da parte sem confirmação do lead %s", lead.id)
            return None

    # Pausa depois de uma mídia enviada, antes da parte seguinte, pelo tipo do arquivo (valor único, sem config).
    # Conferência do link da mídia antes do envio (app/midia/link.py: HEAD curto, com cache). None = não confere
    # (testes, laboratório, avaliação); o app de produção liga em app/main.py.
    conferir_midia: Any | None = None

    async def _midia_quebrada(self, escritorio: Escritorio, lead: Lead, url: str, saida: cerebro.Saida) -> bool:
        """True se o link da mídia não abre (apagada, renomeada, página no lugar do arquivo, grande demais): a parte não
        vai, a equipe recebe nota na conversa e o cadastro recebe o evento. Falha da conferência nunca barra o envio."""
        if self.conferir_midia is None:
            return False
        try:
            motivo = await self.conferir_midia(url, self.tipo_da_midia(url))
        except Exception:
            log.exception("falha ao conferir o link da mídia %s", url)
            return False
        if not motivo:
            return False
        nome = self.tipo_da_midia(url).replace("audio", "áudio").replace("video", "vídeo")
        saida.contexto.setdefault("midia_pulada", []).append({"url": url, "motivo": motivo})
        saida.eventos.append({"tipo": "midia_quebrada", "gravidade": "erro", "responsavel": "cadastro",
                              "descricao": f"A IA não enviou um {nome} do roteiro: {motivo}. Troque o link no roteiro "
                                           "ou suba o arquivo de novo na biblioteca de mídia.",
                              "detalhe": {"url": url, "motivo": motivo}})
        await self._nota_de_problema(escritorio, lead, "midia_quebrada", f"{nome}: {motivo}", inteiro=True)
        return True

    # O WhatsApp baixa o arquivo antes de entregar: áudio e vídeo chegavam DEPOIS do texto seguinte (26/11: áudio de
    # 1:49 dos honorários chegou depois da pergunta "Conseguiu entender?"). Só depois de mídia, nunca depois do último.
    ESPERA_DEPOIS_DA_MIDIA_S = {"video": 12.0, "audio": 10.0, "imagem": 3.0}
    ESPERA_DEPOIS_DO_PTV_S = 10.0                         # vídeo de apresentação (VIDEO INICIAL do n8n)
    HORARIO_DO_PTV = (8, 20)                              # das 8h às 20h, no fuso do escritório
    _EXTENSOES_DA_MIDIA = {"audio": (".ogg", ".oga", ".opus", ".mp3", ".m4a", ".aac", ".wav", ".flac"),
                           "imagem": (".jpg", ".jpeg", ".png", ".webp", ".gif")}

    @classmethod
    def tipo_da_midia(cls, url: str | None) -> str:
        """'audio', 'imagem' ou 'video', pela extensão do caminho da URL (sem a query)."""
        from urllib.parse import unquote, urlparse

        caminho = unquote(urlparse(url or "").path).lower()
        if "/midia/" in caminho and (achado := re.search(r"/midia/[0-9a-f-]{36}/(audio|video|imagem)/", caminho)):
            return achado.group(1)                        # biblioteca do escritório: a pasta já diz o tipo
        return next((tipo for tipo, extensoes in cls._EXTENSOES_DA_MIDIA.items() if caminho.endswith(extensoes)), "video")

    @staticmethod
    def _config_da_midia(url: str, parte: dict[str, Any], agente: Agente) -> dict[str, Any]:
        """A entrada de config.midias desta parte (pela chave ou pela URL), ou {}."""
        midias_cfg = agente.config.get("midias") or {}
        if isinstance(midias_cfg.get(parte.get("chave") or ""), dict):
            return midias_cfg[parte["chave"]]
        return next((m for m in midias_cfg.values() if isinstance(m, dict) and m.get("url") == url), {})

    def _e_ptv(self, url: str, parte: dict[str, Any], agente: Agente) -> bool:
        from urllib.parse import unquote, urlparse

        if bool(self._config_da_midia(url, parte, agente).get("so_horario_comercial")):
            return True
        return unquote(urlparse(url).path).lower().endswith("ptv.mp4")

    def _ptv_fora_do_horario(self, url: str, parte: dict[str, Any], agente: Agente, escritorio: Escritorio) -> bool:
        from app.notificacoes import fuso

        if not self._e_ptv(url, parte, agente):
            return False
        hora = agora().astimezone(fuso(escritorio.config.get("fuso") or "America/Sao_Paulo")).hour
        return not (self.HORARIO_DO_PTV[0] <= hora < self.HORARIO_DO_PTV[1])

    def _espera_depois_da_midia(self, url: str, parte: dict[str, Any], agente: Agente) -> float:
        if self._e_ptv(url, parte, agente):
            return self.ESPERA_DEPOIS_DO_PTV_S
        return self.ESPERA_DEPOIS_DA_MIDIA_S.get(self.tipo_da_midia(url), self.ESPERA_DEPOIS_DA_MIDIA_S["video"])

    async def _token_helena(self, escritorio: Escritorio) -> str | None:
        token = await self.repo.token_helena(escritorio.id)
        if not token and os.environ.get("AGENTESIA_MODO_LAB", "").strip() == "1":
            token = os.environ.get("AGENTESIA_HELENA_TOKEN")       # só demonstração local, nunca em produção
        return token

    async def _fechar(self, id_turno: str, saida: cerebro.Saida, situacao: str, motivo: str) -> None:
        resposta = {
            "mensagens": saida.mensagens, "fatos_novos": saida.fatos_novos, "fatos_rejeitados": saida.fatos_rejeitados,
            "decisoes": saida.decisoes, "faltam": saida.faltam, "reprovacoes": saida.reprovacoes,
            "sinais": saida.sinais, "intencoes": saida.intencoes,
            "estado_lead": saida.estado_lead, "motivo_estado": saida.motivo_estado, "ficha": saida.ficha,
        }
        if (medicao := tempos.atual()) is not None:
            resposta["tempos"] = medicao.como_dict()       # duração de cada passo e idas ao banco do turno
        await self.repo.fechar_turno(id_turno, situacao=situacao, motivo=motivo, etapa_depois=saida.etapa_depois,
                                     contexto=saida.contexto, resposta=resposta)

    async def _evento(self, id_escritorio: str | None, id_lead: str | None, id_turno: str | None,
                      tipo: str, gravidade: str, responsavel: str, descricao: str) -> None:
        await self.repo.gravar_eventos(
            id_escritorio=id_escritorio, id_lead=id_lead, id_turno=id_turno,
            eventos=[{"tipo": tipo, "gravidade": gravidade, "responsavel": responsavel,
                      "descricao": descricao, "detalhe": {}}],
        )
