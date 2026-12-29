"""Peças comuns do painel de comandos: o pedido já conferido, a função (uma por bolinha) e o que a tela desenha."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import Request

from app.gestao.atendimento_dados import fala_limpa
from app.gestao.rotas import Contexto, _repo
from app.gestao.rotas_execucoes import mascarar_texto
from app.notificacoes import fuso

DE_QUEM = "pela equipe LawChat"          # como o comando aparece no histórico (a pessoa vai junto, pelo usuário)
DIAS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
MIDIAS = {"audio": "🎤 Áudio", "imagem": "📷 Imagem", "video": "🎬 Vídeo", "documento": "📎 Documento",
          "figurinha": "Figurinha", "localizacao": "📍 Localização", "contato": "Contato"}
QUEM_FALOU = {"lead": "Lead", "ia": "IA", "humano": "Equipe", "automacao": "Mensagem automática", "sistema": "Sistema"}


class Recusa(Exception):
    """O comando não pode ser feito agora e o texto diz por quê. Não é falha do sistema."""

    def __init__(self, texto: str, status: int = 409) -> None:
        super().__init__(texto)
        self.texto, self.status = texto, status


@dataclass
class Comando:
    """Um pedido da tela já conferido: quem pediu, de qual conta e sobre qual lead."""

    pedido: Request
    usuario: dict[str, Any]
    escritorio: dict[str, Any]            # id, nome, conta (id da conta na Helena)
    lead: dict[str, Any]                  # foto do lead (lead.carregar)
    sessao: str = ""                      # atendimento aberto na tela
    funcao: str = ""
    chave: str = ""                       # uma por pop-up aberto: o clique repetido chega com a mesma

    @property
    def repo(self) -> Any:
        return _repo(self.pedido)

    @property
    def pool(self) -> Any:
        return self.repo.pool

    @property
    def estado(self) -> Any:
        return self.pedido.app.state

    @property
    def id_lead(self) -> str:
        return self.lead["id"]

    @property
    def id_escritorio(self) -> str:
        return self.escritorio["id"]

    @property
    def ctx(self) -> Contexto:
        return Contexto(self.usuario, self.id_escritorio)

    @property
    def marca(self) -> dict[str, Any]:
        """Vai no histórico junto com o "depois": qual comando foi e a chave do clique (não deixa repetir)."""
        return {"comando": self.funcao, "chave": self.chave}

    async def registrar(self, acao: str, resumo: str, antes: Any = None, depois: dict[str, Any] | None = None,
                        **falha: Any) -> None:
        await self.repo.registrar_alteracao(
            id_usuario=self.usuario["id"], id_escritorio=self.id_escritorio, tabela="agentesia_leads",
            id_registro=self.id_lead, acao=acao, resumo=resumo, antes=antes, depois={**(depois or {}), **self.marca}, **falha)


class Funcao:
    """Uma bolinha. previa() diz o que vai acontecer, sem mudar nada; executar() faz e devolve feito(...)."""

    id = ""
    nome = ""
    frase = ""                            # uma linha: o que ela faz
    icone = ""
    cor = ""                              # cor da bolinha (hex)
    consulta = False                      # só mostra: não tem o que confirmar
    olha: tuple[str, ...] = ()            # o que não pode ter mudado entre a prévia e o clique (chaves de lead.visto)

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        """(texto curto embaixo do nome, tom): normal | atencao | apagada."""
        return "", "normal"

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        raise Recusa("Esta função só mostra informação.", 400)


def previa(titulo: str, *, texto: str = "", confirmar: str = "", impede: str = "", falas: Any = (), linhas: Any = (),
           campos: Any = (), acontece: Any = (), avisos: Any = (), itens: Any = (),
           atalho: tuple[str, str] | None = None) -> dict[str, Any]:
    """O pop-up. texto: a resposta em uma frase (consultas); confirmar: texto do botão; impede: por que não dá (o botão
    some); atalho: (função, texto) sugerido."""
    return {"titulo": titulo, "texto": texto, "pode": bool(confirmar) and not impede, "confirmar": confirmar, "impede": impede,
            "falas": [f for f in falas if f], "linhas": [i for i in linhas if i], "campos": [i for i in campos if i],
            "acontece": [i for i in acontece if i], "avisos": [i for i in avisos if i], "itens": list(itens),
            "atalho": {"funcao": atalho[0], "nome": atalho[1]} if atalho else None}


def feito(titulo: str, texto: str = "", *, linhas: Any = (), acompanhar: datetime | None = None,
          atalho: tuple[str, str] | None = None) -> dict[str, Any]:
    """O resultado. acompanhar: a IA vai falar; a tela segue perguntando o que houve desde esta hora (rota andamento)."""
    return {"ok": True, "titulo": titulo, "texto": texto, "linhas": [i for i in linhas if i],
            "acompanhar": acompanhar.isoformat() if acompanhar else None,
            "atalho": {"funcao": atalho[0], "nome": atalho[1]} if atalho else None}


def linha(rotulo: str, valor: Any, tom: str = "") -> dict[str, str] | None:
    """tom: "" | bom | atencao | ruim."""
    return {"rotulo": rotulo, "valor": str(valor), "tom": tom} if valor not in (None, "") else None


def aviso(texto: str, tom: str = "atencao") -> dict[str, str]:
    return {"texto": texto, "tom": tom}


def agora() -> datetime:
    return datetime.now(timezone.utc)


def quando(momento: datetime | None) -> str:
    """'hoje às 14:02', 'amanhã às 09:00', 'seg, 29/12 às 09:00', no horário de Brasília."""
    if momento is None:
        return ""
    local, hoje = momento.astimezone(fuso()), agora().astimezone(fuso()).date()
    dia = {0: "hoje", 1: "amanhã", -1: "ontem"}.get((local.date() - hoje).days)
    if dia is None:
        dia = f"{DIAS[local.weekday()]}, {local:%d/%m}" + (f"/{local:%Y}" if local.year != hoje.year else "")
    return f"{dia} às {local:%H:%M}"


def faz(momento: datetime) -> str:
    """'há 12 min', 'há 3 h', 'há 5 dias'."""
    minutos = max(0, int((agora() - momento).total_seconds() // 60))
    if minutos < 60:
        return f"há {minutos} min" if minutos else "agora"
    horas = minutos // 60
    return f"há {horas} h" if horas < 48 else f"há {horas // 24} dias"


# O recado que app/midia escreve para a IA em volta do arquivo: "[O lead enviou uma imagem. O que dá para ver:]".
_DITO_NO_ARQUIVO = re.compile(r"^\[O (?:lead|atendente) enviou [^\n:]*?O que (?:se ouve|diz|ele disse|ele fala no vídeo): (.*)\]", re.S)
_CABECALHO = re.compile(r"^\[O (?:lead|atendente) enviou [^\n]*:\]\n")
_SEM_CONTEUDO = re.compile(r"^\[O (?:lead|atendente) enviou ([^\]]*)\]\s*")


def sem_recado(texto: str) -> str:
    """O texto sem o recado interno da IA e sem marcação: do arquivo fica só o que ele diz ou mostra."""
    if _DITO_NO_ARQUIVO.match(texto):
        texto = _DITO_NO_ARQUIVO.sub(lambda m: m[1], texto)
    elif _CABECALHO.match(texto):
        linhas = [re.sub(r"^\s*[-•]\s+", "", x) for x in fala_limpa(_CABECALHO.sub("", texto)).splitlines()]
        return re.sub(r"^Tipo:\s*(?:outr[ao]\s*[—–-]\s*)?", "", "\n".join(linhas))
    elif m := _SEM_CONTEUDO.match(texto):
        resto = re.sub(r"^Legenda do \w+: ", "", texto[m.end():])
        return "\n".join(x for x in ("a IA não conseguiu abrir" if " não " in m[1] else "", resto) if x)
    return fala_limpa(texto)


def texto_da_mensagem(tipo: str | None, texto: str | None, extraido: str | None, tamanho: int = 600) -> str:
    """O que a pessoa lê: o texto, a transcrição do áudio ou o tipo do arquivo. CPF e RG mascarados."""
    midia = MIDIAS.get(tipo or "")
    dito = "\n".join(" ".join(parte.split()) for parte in sem_recado((texto or "").strip() or extraido or "").splitlines() if parte.strip())
    dito = mascarar_texto(dito if len(dito) <= tamanho else dito[:tamanho].rstrip() + "…")
    if midia:
        return f"{midia}: {dito}" if dito else f"{midia} (sem transcrição)"
    return dito or "(mensagem vazia)"


def fala(m: Any, nome_do_lead: str | None = None) -> dict[str, Any]:
    """Uma mensagem da conversa (linha de agentesia_mensagens) para a tela."""
    quem = QUEM_FALOU.get(m["autor"], m["autor"])
    return {"quem": m["autor"], "nome": (nome_do_lead or quem) if m["autor"] == "lead" else quem,
            "texto": texto_da_mensagem(m["tipo"], m["texto"], m["texto_extraido"]), "quando": quando(m["enviada_em"]),
            "falhou": m["situacao_envio"] == "falhou"}
