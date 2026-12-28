"""O trabalho de exportar: o que a tela mostra, a geração em segundo plano e a guarda do PDF pronto.

A tela pede (`iniciar`), acompanha (`andamento`) e baixa (`pronto`). O PDF fica só na memória, com um código sorteado,
por VALIDADE_S; passou disso, é gerar de novo. Por isso o app roda com UMA réplica: a outra não teria o arquivo.
O registro do servidor leva números e situações, nunca texto, nome, telefone ou endereço de arquivo da conversa.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import time
import traceback
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Mapping

import httpx

from app.canal.helena_conta import ErroHelenaApi
from app.exportar_conversa import conversa, imagens, pdf
from app.exportar_conversa.acesso import Aberto, ErroAcesso, Ids, Porteiro
from app.exportar_conversa.compartilhar import DIAS, Compartilhada, Lacre
from app.exportar_conversa.texto import nome as nome_limpo, simples
from app.notificacoes import fuso

log = logging.getLogger("agentesia.exportar")

BRASILIA = fuso("America/Sao_Paulo")
VALIDADE_S = 15 * 60
PRAZO_S = 12 * 60
MAX_GUARDADO = 200 * 1024 * 1024
MAX_MENSAGENS = 30_000
AO_MESMO_TEMPO = 2                       # PDFs sendo feitos no app inteiro; os outros esperam a vez
POR_CONTA = 3                            # na mesma conta: um sendo feito e os outros na fila dela
JANELA_S, POR_JANELA = 600, 30           # o limite de uso da Helena é da conta e o motor da IA divide com a gente
ESCOPOS = ("completa", "atendimento", "periodo")
CANAIS = (("whatsapp", "WhatsApp"), ("cloudapi", "WhatsApp"), ("instagram", "Instagram"), ("messenger", "Messenger"),
          ("facebook", "Messenger"), ("telegram", "Telegram"), ("web", "chat do site"), ("mail", "e-mail"))


LINK_VENCIDO = "Este link não está mais disponível. Peça um novo para quem enviou."


class ErroPedido(Exception):
    """O pedido não pode ser feito assim; o texto é o que a pessoa lê."""


# ----------------------------------------------------------------------------------------------------- o pedido
@dataclass(frozen=True)
class Opcoes:
    escopo: str = "completa"
    de: date | None = None
    ate: date | None = None
    fotos: bool = True
    marcar_ia: bool = True
    nome: str = ""                       # o nome do contato no PDF, quando a pessoa troca
    corte: datetime | None = None        # link compartilhado: nada depois da hora em que ele foi criado


def _dia(valor: Any) -> date | None:
    try:
        dia = date.fromisoformat(str(valor or "").strip()[:10])
    except ValueError:
        return None
    return dia if 2010 <= dia.year <= 2100 else None


def _sim(valor: Any, padrao: bool) -> bool:
    if isinstance(valor, bool):
        return valor
    return padrao if valor is None else str(valor).strip().lower() in ("1", "true", "sim")


def ler_opcoes(corpo: Mapping[str, Any]) -> Opcoes:
    escopo = str(corpo.get("escopo") or "completa")
    if escopo not in ESCOPOS:
        raise ErroPedido("Escolha o que exportar.")
    de, ate = (_dia(corpo.get("de")), _dia(corpo.get("ate"))) if escopo == "periodo" else (None, None)
    if escopo == "periodo":
        if not de or not ate:
            raise ErroPedido("Escolha a data de início e a data final.")
        if de > ate:
            raise ErroPedido("A data de início está depois da data final.")
    return Opcoes(escopo=escopo, de=de, ate=ate, fotos=_sim(corpo.get("fotos"), True),
                  marcar_ia=_sim(corpo.get("marcar_ia"), True), nome=nome_limpo(corpo.get("nome")))


@dataclass
class Trabalho:
    codigo: str
    id_escritorio: str
    criado: float
    fase: str = "lendo"                  # fila | lendo | fotos | montando | pronto | erro
    feito: int = 0
    total: int = 0
    erro: str = ""
    nome: str = ""
    pdf: bytes = b""
    numeros: dict[str, Any] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    acabou: float | None = None
    link: str = ""                       # o código do "Copiar link"; vazio para quem abriu por um

    @property
    def rodando(self) -> bool:
        return self.acabou is None

    def publico(self) -> dict[str, Any]:
        dados: dict[str, Any] = {"codigo": self.codigo, "fase": self.fase, "feito": self.feito, "total": self.total,
                                 **self.numeros}
        if self.fase == "erro":
            dados["erro"] = self.erro
        if self.fase == "pronto":
            dados.update(nome=self.nome, bytes=len(self.pdf), avisos=self.avisos, minutos=VALIDADE_S // 60)
            if self.link:
                dados.update(link=self.link, link_dias=DIAS)
        return dados


# ------------------------------------------------------------------------------------------- o que a conversa diz
def nome_do_contato(aberto: Aberto) -> str:
    """O nome cadastrado. Nome sem nenhuma letra (".", "🌻") não diz quem é: vai o telefone."""
    c, enfeite = aberto.contato, ""
    for valor in (c.get("name"), c.get("nameWhatsapp"), c.get("nameInstagram"), c.get("nameMessenger"),
                  aberto.atendimento.get("title")):
        nome = nome_limpo(valor)
        if any(map(str.isalpha, nome)):
            return nome
        enfeite = enfeite or (conversa.telefone_legivel(nome) if len(re.sub(r"\D", "", nome)) >= 8 else "")
    return enfeite or identificacao(aberto) or "Contato"


def identificacao(aberto: Aberto) -> str:
    """O telefone; no Instagram, o perfil."""
    c = aberto.contato
    fone = conversa.telefone_legivel(c.get("phonenumber") or c.get("phoneNumber")) or simples(
        c.get("phonenumberFormatted") or c.get("phoneNumberFormatted"), 40)
    perfil = simples(c.get("instagram"), 60)
    return fone or (perfil if perfil.startswith("@") or not perfil else "@" + perfil)


def em_grupo(aberto: Aberto) -> bool:
    return str(aberto.atendimento.get("type") or "").upper() == "GROUP"


def canal_da_conversa(aberto: Aberto) -> str:
    tipo = " ".join(str(v or "") for v in (aberto.atendimento.get("channelType"), aberto.canal.get("platform"),
                                           aberto.canal.get("provider"))).lower()
    nome = next((nome for chave, nome in CANAIS if chave in tipo), "")
    if em_grupo(aberto):
        return f"Grupo do {nome}" if nome else "Grupo"
    return f"Conversa pelo {nome}" if nome else "Conversa"


def numero_do_escritorio(aberto: Aberto) -> str:
    c = aberto.canal
    return conversa.telefone_legivel(c.get("number") or c.get("humanId")) or simples(c.get("humanId"), 40)


async def atendimentos_da_conversa(aberto: Aberto) -> tuple[list[str], int]:
    """(os atendimentos desta pessoa neste número, contando o aberto; quantos ela tem em outros números).

    Cada um é conferido: tem de ser do mesmo contato e do mesmo número. Se a Helena não disser, pergunta de um em um; o
    que não for da pessoa fica de fora (nunca entra conversa de outra no PDF)."""
    aberta, contato = aberto.atendimento, str(aberto.atendimento.get("contactId") or "")
    canal, ids, outros = str(aberta.get("channelId") or ""), [str(aberta["id"])], 0
    if not contato:
        return ids, 0
    numeros: dict[str, str] | None = None
    for s in await aberto.helena.atendimentos_do_contato(contato):
        if str(s["id"]) in ids:
            continue
        if not s.get("contactId") or (canal and not s.get("channelId")):
            s = await aberto.helena.atendimento(str(s["id"]))
        if str(s.get("contactId") or "") != contato:
            continue
        deste = str(s.get("channelId") or "")
        if deste != canal:
            if numeros is None:                                # só pergunta quando aparece outro canal
                numeros = await aberto.helena.numeros_dos_canais()
            if not numeros.get(canal) or numeros.get(deste) != numeros[canal]:
                outros += 1
                continue
        ids.append(str(s["id"]))
    return ids, outros


def _onde(erro: BaseException) -> str:
    """Tipo do erro e a linha do código: sem a mensagem, que pode trazer pedaço da conversa."""
    passos = traceback.extract_tb(erro.__traceback__)
    return f"{type(erro).__name__} em {os.path.basename(passos[-1].filename)}:{passos[-1].lineno}" if passos else type(erro).__name__


def _plural(n: int, um: str, muitos: str) -> str:
    return f"{n:,} {um if n == 1 else muitos}".replace(",", ".")


# ------------------------------------------------------------------------------------------------------ exportador
class Exportador:
    def __init__(self, porteiro: Porteiro, *, http: httpx.AsyncClient, conferir_endereco: Any = None, chave: str = "",
                 agora: Callable[[], float] = time.monotonic) -> None:
        self.porteiro, self.banco, self.http, self._agora = porteiro, porteiro.banco, http, agora
        self._conferir = conferir_endereco
        self.lacre = Lacre(chave)
        self._do_link: dict[str, str] = {}                     # código do link -> o PDF que já saiu dele
        self.trabalhos: dict[str, Trabalho] = {}
        self._pedidos: dict[str, deque[float]] = {}
        self._tarefas: set[asyncio.Task[None]] = set()
        juntos = int(os.environ.get("AGENTESIA_EXPORTAR_JUNTOS", "") or AO_MESMO_TEMPO)
        self._vez = asyncio.Semaphore(max(1, juntos))
        self._vez_da_conta: dict[str, asyncio.Semaphore] = {}
        self._vagas = imagens.Vagas()

    # ------------------------------------------------------------------------------------------------- a tela
    async def estado(self, ids: Ids) -> dict[str, Any]:
        """O que a tela mostra ao abrir. Os números são ajuda: sem eles, dá para exportar do mesmo jeito."""
        aberto = await self.porteiro.abrir(ids)
        mensagens = atendimentos = None
        outros, sem_ia, dias = 0, False, []
        try:
            itens, inteiro = await aberto.helena.amostra(str(aberto.atendimento["id"]))
            ids_deste, outros = await atendimentos_da_conversa(aberto)
            atendimentos = len(ids_deste)
            if inteiro:
                visiveis = [i for i in itens if not conversa.interna(i)]
                mensagens = len(visiveis)
                if atendimentos == 1:                          # já li tudo: dá para saber se a IA falou aqui
                    do_banco = await self.banco.completar(aberto.escritorio["id"], [str(i["id"]) for i in itens if i.get("id")])
                    sem_ia = not any(m.get("autor") == "ia" for m in do_banco.values())
                    dias = sorted(h.astimezone(BRASILIA).date().isoformat() for i in visiveis if (h := conversa.hora_da_mensagem(i)))
        except ErroHelenaApi as erro:
            log.info("exportar: a tela abriu sem os números (%s)", erro.motivo)
        contato, telefone = nome_do_contato(aberto), identificacao(aberto)
        return {"situacao": "ok", "escritorio": nome_limpo(aberto.escritorio["nome"], 120), "contato": contato,
                "telefone": "" if telefone == contato else telefone, "canal": canal_da_conversa(aberto),
                "grupo": em_grupo(aberto), "mensagens": mensagens,
                "atendimentos": atendimentos, "outros_numeros": outros, "sem_ia": sem_ia,
                "de": dias[0] if dias else None, "ate": dias[-1] if dias else None,
                "hoje": datetime.now(BRASILIA).date().isoformat()}

    async def iniciar(self, ids: Ids, corpo: Mapping[str, Any]) -> Trabalho:
        aberto = await self.porteiro.abrir(ids)                # antes de tudo: sem permissão, o app não trabalha
        opcoes = ler_opcoes(corpo)
        link = self.lacre.fechar(Compartilhada(
            aberto.escritorio["id_conta"], ids.sessao, datetime.now(timezone.utc), opcoes.escopo, opcoes.de, opcoes.ate,
            opcoes.fotos, opcoes.marcar_ia, opcoes.nome))
        return self._comecar(aberto, opcoes, link)

    async def iniciar_pelo_link(self, codigo: str) -> Trabalho:
        """Quem recebeu o link: a mesma conferência de conta, plano e atendimento, e só o que o link diz. Abrir de novo
        enquanto o PDF está guardado devolve o mesmo, para o link não gastar o limite da conta."""
        dados = self.lacre.abrir(codigo)
        if dados is None or datetime.now(timezone.utc) > dados.vence:
            raise ErroAcesso("link_vencido", LINK_VENCIDO, 410)
        self._limpar()
        feito = self._ja_feito(codigo)
        if feito is None:
            try:
                aberto = await self.porteiro.abrir(Ids(conta=dados.conta, sessao=dados.sessao, nome_usuario="link compartilhado"))
            except ErroAcesso as erro:
                if erro.situacao == "erro":                    # falha passageira: dá para tentar de novo
                    raise
                raise ErroAcesso("link_vencido", LINK_VENCIDO, 410) from erro
            feito = self._ja_feito(codigo)                     # dois toques juntos: um PDF só
        if feito is None:
            feito = self._comecar(aberto, Opcoes(dados.escopo, dados.de, dados.ate, dados.fotos, dados.marcar_ia, dados.nome,
                                                 corte=dados.criado))
            self._do_link[codigo] = feito.codigo
        return feito

    def _ja_feito(self, codigo: str) -> Trabalho | None:
        feito = self.trabalhos.get(self._do_link.get(codigo, ""))
        return feito if feito and feito.fase != "erro" else None

    def _comecar(self, aberto: Aberto, opcoes: Opcoes, link: str = "") -> Trabalho:
        self._limpar()
        self._conferir_limite(aberto.escritorio["id"])
        trabalho = Trabalho(secrets.token_urlsafe(24), aberto.escritorio["id"], self._agora(), link=link)
        self.trabalhos[trabalho.codigo] = trabalho
        tarefa = asyncio.create_task(self._fazer(trabalho, aberto, opcoes))
        self._tarefas.add(tarefa)
        tarefa.add_done_callback(self._tarefas.discard)
        return trabalho

    def andamento(self, codigo: str) -> Trabalho | None:
        self._limpar()
        return self.trabalhos.get(codigo)

    async def fechar(self) -> None:
        for tarefa in list(self._tarefas):
            tarefa.cancel()
        await asyncio.gather(*self._tarefas, return_exceptions=True)
        self.trabalhos.clear()

    # ------------------------------------------------------------------------------------------------ limites
    def _conferir_limite(self, id_escritorio: str) -> None:
        if sum(1 for t in self.trabalhos.values() if t.id_escritorio == id_escritorio and t.rodando) >= POR_CONTA:
            raise ErroAcesso("muitos", "Já tem PDFs desta conta sendo gerados. Espere um terminar e tente de novo.", 429)
        agora, recentes = self._agora(), self._pedidos.setdefault(id_escritorio, deque())
        while recentes and agora - recentes[0] > JANELA_S:
            recentes.popleft()
        if len(recentes) >= POR_JANELA:
            raise ErroAcesso("muitos", "Esta conta exportou muitas conversas agora há pouco. Tente em alguns minutos.", 429)
        recentes.append(agora)

    def _limpar(self) -> None:
        agora = self._agora()
        for codigo, t in list(self.trabalhos.items()):
            if t.acabou is not None and agora - t.acabou > VALIDADE_S:
                del self.trabalhos[codigo]
        self._do_link = {link: codigo for link, codigo in self._do_link.items() if codigo in self.trabalhos}
        prontos = sorted((t for t in self.trabalhos.values() if t.pdf), key=lambda t: t.acabou or 0)
        guardado = sum(len(t.pdf) for t in prontos)
        while guardado > MAX_GUARDADO and len(prontos) > 1:
            velho = prontos.pop(0)
            guardado -= len(velho.pdf)
            self.trabalhos.pop(velho.codigo, None)

    # ------------------------------------------------------------------------------------------------ o trabalho
    async def _fazer(self, t: Trabalho, aberto: Aberto, opcoes: Opcoes) -> None:
        inicio = self._agora()
        try:
            da_conta = self._vez_da_conta.setdefault(t.id_escritorio, asyncio.Semaphore(1))
            if self._vez.locked() or da_conta.locked():
                t.fase = "fila"
            async with da_conta, self._vez:                    # uma conta não ocupa o lugar das outras
                await asyncio.wait_for(self._gerar(t, aberto, opcoes), PRAZO_S)
            t.fase = "pronto"
        except (ErroPedido, ErroAcesso) as erro:
            t.fase, t.erro = "erro", str(erro)
        except ErroHelenaApi as erro:
            t.fase, t.erro = "erro", ("O sistema está com muito uso agora. Tente de novo em alguns minutos."
                                      if erro.motivo == "limite_de_uso" else
                                      "Não consegui ler a conversa inteira agora. Tente de novo em 1 minuto.")
            log.warning("exportar: não leu a conversa (%s)", erro.motivo)
        except asyncio.CancelledError:
            t.fase, t.erro = "erro", "O servidor reiniciou. Gere de novo."
            raise
        except (asyncio.TimeoutError, pdf.PassouDoPrazo):
            t.fase, t.erro = "erro", "A conversa é longa e demorou demais. " + (
                "Tente de novo mais tarde." if opcoes.escopo == "atendimento" else "Exporte só este atendimento.")
            log.warning("exportar: passou do prazo")
        except Exception as erro:  # noqa: BLE001
            t.fase, t.erro = "erro", "Não consegui gerar o PDF agora. Tente de novo; se continuar, fale com o suporte."
            log.error("exportar: falhou (%s)%s", _onde(erro), f": {erro}" if isinstance(erro, pdf.ErroPdf) else "")
        finally:
            t.acabou = self._agora()
            asyncio.get_running_loop().call_later(VALIDADE_S + 1, self._limpar)      # some no prazo, com ou sem visita
            await self._registrar(t, aberto, opcoes, t.acabou - inicio)

    async def _gerar(self, t: Trabalho, aberto: Aberto, opcoes: Opcoes) -> None:
        t.fase = "lendo"
        itens, faltam = await self._ler(t, aberto, opcoes)
        aberto.equipe = equipe = conversa.Equipe(await aberto.helena.equipe())
        do_banco = await self.banco.completar(aberto.escritorio["id"], [str(i["id"]) for i in itens if i.get("id")])
        contato, telefone = opcoes.nome or nome_do_contato(aberto), identificacao(aberto)
        inicio = fim = None
        if opcoes.de and opcoes.ate:
            inicio = datetime(opcoes.de.year, opcoes.de.month, opcoes.de.day, tzinfo=BRASILIA)
            depois = opcoes.ate + timedelta(days=1)
            fim = datetime(depois.year, depois.month, depois.day, tzinfo=BRASILIA)
        if opcoes.corte:
            fim = min(fim, opcoes.corte) if fim else opcoes.corte
        falas = await asyncio.to_thread(conversa.montar, itens, nome_contato=contato, equipe=equipe, do_banco=do_banco,
                                        grupo=em_grupo(aberto), inicio=inicio, fim=fim)
        if not falas:
            raise ErroPedido("Não tem mensagem nesse período." if opcoes.escopo == "periodo" else
                             "Este atendimento ainda não tem mensagem." if opcoes.escopo == "atendimento" else
                             "Esta conversa ainda não tem mensagem.")
        capa = pdf.Capa(escritorio=aberto.escritorio["nome"], contato=contato, telefone="" if telefone == contato else telefone,
                        canal=canal_da_conversa(aberto), numero=numero_do_escritorio(aberto),
                        exportado_em=datetime.now(BRASILIA), mostrar_ia=opcoes.marcar_ia, grupo=em_grupo(aberto))
        if opcoes.de and opcoes.ate:
            capa.periodo_pedido = (f"{opcoes.de:%d/%m/%Y} a {opcoes.ate:%d/%m/%Y}" if opcoes.de != opcoes.ate
                                   else f"{opcoes.de:%d/%m/%Y}")
        if faltam:
            nao_lidas = _plural(faltam, "mensagem não pôde ser lida", "mensagens não puderam ser lidas")
            capa.avisos.append(f"Atenção: {nao_lidas} nesta exportação.")
            t.avisos.append(f"{nao_lidas}. Gere de novo em alguns minutos para tentar pegar tudo.")

        fotos = await self._fotos(t, falas, capa, aberto, opcoes)
        t.fase, t.feito, t.total = "montando", 0, 0

        def montou(parte: int, partes: int) -> None:           # só na conversa muito longa, montada em partes
            t.feito, t.total = parte, partes

        numeros = conversa.contar(falas)
        t.numeros = {"mensagens": numeros["mensagens"], "da_ia": numeros.get("ia", 0)}
        parada = pdf.Parada()
        try:
            t.pdf = await asyncio.to_thread(pdf.gerar, falas, capa, fotos, BRASILIA, avisar=montou, parada=parada)
        finally:
            parada.parar()                                     # prazo vencido ou app parando: o montador para junto
        t.nome = pdf.nome_do_arquivo(contato, datetime.now(BRASILIA))
        t.numeros["paginas"] = await asyncio.to_thread(pdf.paginas, t.pdf)
        mudos = [f for f in falas if f.tipo == "audio" and not f.transcricao]
        if mudos and all(any(a.link for a in f.arquivos) for f in mudos):
            t.avisos.append(_plural(len(mudos), "áudio sem transcrição sai com o link para ouvir.", "áudios sem transcrição saem com o link para ouvir."))
        elif mudos := numeros["audios_sem_texto"]:
            t.avisos.append(_plural(mudos, "áudio sem transcrição aparece só como indicação.",
                                    "áudios sem transcrição aparecem só como indicação."))

    async def _ler(self, t: Trabalho, aberto: Aberto, opcoes: Opcoes) -> tuple[list[dict[str, Any]], int]:
        ids = [str(aberto.atendimento["id"])]
        if opcoes.escopo != "atendimento":
            ids, _ = await atendimentos_da_conversa(aberto)
        itens: list[dict[str, Any]] = []
        faltam = 0

        def avisar(quantas: int) -> None:
            t.feito = len(itens) + quantas
            if t.feito > MAX_MENSAGENS:
                raise ErroPedido("Este atendimento é grande demais para um PDF. Fale com o suporte." if opcoes.escopo == "atendimento"
                                 else "A conversa é grande demais para um PDF só. Exporte só este atendimento.")

        for ident in ids:
            novas, sem = await aberto.helena.mensagens(ident, avisar)
            itens += novas
            faltam += sem
        return itens, faltam

    async def _fotos(self, t: Trabalho, falas: list[conversa.Fala], capa: pdf.Capa, aberto: Aberto, opcoes: Opcoes
                     ) -> dict[str, bytes]:
        conferir = {"conferir": self._conferir} if self._conferir else {}
        prontas: dict[str, bytes] = {}
        if opcoes.fotos:
            def avisar(feitas: int, total: int) -> None:
                t.fase, t.feito, t.total = "fotos", feitas, total

            prontas, fora = await imagens.preparar(falas, self.http, avisar=avisar, vagas=self._vagas, **conferir)
            if fora:
                t.avisos.append(_plural(fora, "foto não pôde ser incluída e aparece só como indicação.",
                                        "fotos não puderam ser incluídas e aparecem só como indicação."))
        if marca := await imagens.logo(str(aberto.escritorio.get("logo") or ""), self.http, **conferir):
            nome, conteudo, largura, altura = marca
            prontas[nome] = conteudo
            capa.logo = (nome, largura, altura)
        return prontas

    async def _registrar(self, t: Trabalho, aberto: Aberto, opcoes: Opcoes, segundos: float) -> None:
        """Uma linha em Superadmin › Logs: quem exportou, qual atendimento e o tamanho. Nada da conversa."""
        log.info("exportar: %s em %.0f s (%s mensagens, %d KB)", t.fase, segundos, t.numeros.get("mensagens", 0), len(t.pdf) // 1024)
        try:
            await self.banco.registrar(
                funcao="conversa.exportada", rotulo="Conversa exportada em PDF", id_escritorio=t.id_escritorio,
                referencia=aberto.ids.sessao, status="ok" if t.fase == "pronto" else "erro", erro=t.erro or None,
                payload={"escopo": opcoes.escopo, "fotos": opcoes.fotos, "marcar_ia": opcoes.marcar_ia,
                         "por": self._quem(aberto)},
                resultado={**t.numeros, "kb": len(t.pdf) // 1024, "avisos": len(t.avisos)}, duracao_ms=segundos * 1000)
        except Exception as erro:  # noqa: BLE001 - o registro nunca derruba o PDF que já está pronto
            log.warning("exportar: não registrou a exportação (%s)", type(erro).__name__)

    @staticmethod
    def _quem(aberto: Aberto) -> str:
        """O nome do atendente que abriu, quando o botão manda o id dele."""
        nome = aberto.equipe.nome(aberto.ids.usuario) if aberto.equipe and aberto.ids.usuario else ""
        return nome or aberto.ids.nome_usuario or "não informado"
