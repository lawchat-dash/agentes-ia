"""Quem pode abrir o app, e só a conversa da própria conta. Tudo é conferido no servidor, a cada pedido.

1. O link traz a assinatura da conta: um código que só o servidor sabe fazer (HMAC do id da conta com
   AGENTESIA_EXPORTAR_SEGREDO). O link de um escritório não vale para outro, nem trocando o id no endereço. Sem poder pôr
   um link por conta, serve a chave única (AGENTESIA_EXPORTAR_CHAVE), mais fraca. Sem nenhuma das duas, o app fica
   fechado: a conversa tem dado de saúde, então faltar configuração nunca pode abrir.
2. A conta é de um escritório nosso, ativo, no plano Ouro ou acima. Erro na conferência fecha.
3. O atendimento é lido com o token DAQUELE escritório, e a Helena tem de dizer que ele é da mesma conta.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import httpx

from app.canal.helena_conta import ErroHelenaApi
from app.exportar_conversa.helena import ident_valido, LeituraHelena, Ritmo

log = logging.getLogger("agentesia.exportar")

TOKEN_CACHE_S = 300.0
NOME_DO_TOKEN = "IA LawChat"


class ErroAcesso(Exception):
    """Não abre. `situacao` diz à tela o que mostrar; o texto é o que a pessoa lê."""

    def __init__(self, situacao: str, texto: str, status: int = 403, **extra: Any) -> None:
        super().__init__(texto)
        self.situacao, self.texto, self.status, self.extra = situacao, texto, status, extra


SEM_PERMISSAO = "Este link não tem permissão para abrir a conversa. Abra pelo botão do atendimento."
NAO_ACHADO = "Não encontrei este atendimento na sua conta. Abra de novo pelo botão do atendimento."


# ----------------------------------------------------------------------------------------------- link assinado
def segredo() -> str:
    return os.environ.get("AGENTESIA_EXPORTAR_SEGREDO", "").strip()


def chave_unica() -> str:
    return os.environ.get("AGENTESIA_EXPORTAR_CHAVE", "").strip()


def configurado() -> bool:
    return bool(segredo() or chave_unica())


def assinar(id_conta: str, chave: str | None = None) -> str:
    chave = segredo() if chave is None else chave
    return hmac.new(chave.encode(), f"exportar:{id_conta.strip().lower()}".encode(), hashlib.sha256).hexdigest()[:32]


def _iguais(dada: str, certa: str) -> bool:
    return hmac.compare_digest(dada.strip().encode(), certa.encode())


def permitido(id_conta: str, assinatura: str, chave: str) -> bool:
    """Com segredo, vale a assinatura desta conta e nada mais; a chave única só vale quando não há segredo."""
    if segredo():
        return bool(assinatura) and _iguais(assinatura.lower(), assinar(id_conta))
    return bool(chave_unica()) and bool(chave) and _iguais(chave, chave_unica())


# ---------------------------------------------------------------------------------------------------- ids do link
@dataclass(frozen=True)
class Ids:
    conta: str = ""
    sessao: str = ""
    usuario: str = ""
    nome_usuario: str = ""
    assinatura: str = ""
    chave: str = ""


def _valor(origem: Mapping[str, Any], *nomes: str) -> str:
    """O primeiro campo preenchido. "{companyId}" é o botão que não trocou o campo: conta como vazio."""
    for nome in nomes:
        valor = origem.get(nome)
        valor = "" if valor is None else str(valor).strip()
        if valor and "{" not in valor and valor.lower() not in ("undefined", "null", "none"):
            return valor[:200]
    return ""


def ler_ids(origem: Mapping[str, Any]) -> Ids:
    """Os ids do endereço ou do corpo do pedido, com os nomes do botão antigo e os da Helena."""
    return Ids(conta=_valor(origem, "id_da_conta", "companyId", "id_conta").lower(),
               sessao=_valor(origem, "id_do_atendimento", "id_da_sessao", "id_da_sessão", "sessionId"),
               usuario=_valor(origem, "id_do_usuario", "id_do_usuário", "userId"),
               nome_usuario=_valor(origem, "nome_usuario", "nome_do_usuario")[:80],
               assinatura=_valor(origem, "assinatura"), chave=_valor(origem, "chave"))


def _uuid(valor: str) -> str | None:
    try:
        return str(uuid.UUID(valor))
    except ValueError:
        return None


# -------------------------------------------------------------------------------------------------------- abrir
@dataclass
class Aberto:
    """O atendimento conferido, pronto para ler."""

    escritorio: dict[str, Any]
    atendimento: dict[str, Any]
    helena: LeituraHelena
    ids: Ids
    contato: dict[str, Any] = field(default_factory=dict)
    canal: dict[str, Any] = field(default_factory=dict)
    equipe: Any = None                       # conversa.Equipe, lida uma vez por exportação


class Porteiro:
    """`banco`: LeitorExportar (ou um falso nos testes). `criar_leitura(token)`: o cliente da Helena."""

    def __init__(self, banco: Any, *, helena_url: str = "https://api.helena.run", http: httpx.AsyncClient | None = None,
                 criar_leitura: Callable[[str], Any] | None = None, agora: Callable[[], float] = time.monotonic) -> None:
        self.banco, self.http, self.helena_url, self._agora = banco, http, helena_url, agora
        self._criar_leitura = criar_leitura or (lambda token: LeituraHelena(
            token, helena_url, http, ritmo=self._ritmos.setdefault(token, Ritmo())))
        self._ritmos: dict[str, Ritmo] = {}                   # um por conta: soma tudo que o app pede com o token dela
        self._tokens: dict[str, tuple[float, str]] = {}
        self._donos: dict[str, tuple[str, str]] = {}          # escritório -> (token, conta dona dele)

    async def abrir(self, ids: Ids) -> Aberto:
        escritorio = await self.escritorio(ids)
        if not ids.sessao:
            raise ErroAcesso("sem_ids", "Abra pelo botão do atendimento.", 400)
        if not ident_valido(ids.sessao):
            raise ErroAcesso("nao_achado", NAO_ACHADO, 404)
        helena = self._criar_leitura(await self._token(escritorio["id"]))
        try:
            atendimento = await helena.atendimento(ids.sessao)
            dono = str(atendimento.get("companyId") or "").strip().lower() or await self._dono_do_token(escritorio["id"], helena)
        except ErroHelenaApi as erro:
            raise self._erro_da_helena(erro, escritorio["id"]) from erro
        if dono != escritorio["id_conta"]:
            # O token guardado é de outra conta, ou a Helena não confirmou o dono: não mostra nada.
            log.error("exportar: atendimento fora da conta do link (escritório %s)", escritorio["id"])
            raise ErroAcesso("nao_achado", NAO_ACHADO, 404)
        return Aberto(escritorio, atendimento, helena, ids,
                      contato=atendimento.get("contactDetails") if isinstance(atendimento.get("contactDetails"), dict) else {},
                      canal=atendimento.get("channelDetails") if isinstance(atendimento.get("channelDetails"), dict) else {})

    async def escritorio(self, ids: Ids) -> dict[str, Any]:
        """A conta do link, conferida: permissão, cadastro e plano."""
        if not configurado():
            log.error("exportar: falta AGENTESIA_EXPORTAR_SEGREDO (ou AGENTESIA_EXPORTAR_CHAVE): o app fica fechado")
            raise ErroAcesso("nao_configurado", "O app ainda não foi configurado. Fale com o suporte da LawChat.", 503)
        if not ids.conta:
            raise ErroAcesso("sem_ids", "Abra pelo botão do atendimento.", 400)
        conta = _uuid(ids.conta)
        if conta is None or not permitido(ids.conta, ids.assinatura, ids.chave):
            raise ErroAcesso("sem_permissao", SEM_PERMISSAO, 401)
        escritorio = await self.banco.escritorio(conta)
        if escritorio is None or not escritorio.get("ativo"):
            raise ErroAcesso("sem_conta", "Esta conta não está ativa na LawChat. Fale com o suporte.", 403)
        if escritorio.get("liberado") is not True:
            raise ErroAcesso("sem_plano", "Disponível a partir do plano Ouro.", 403,
                             planos=await self.banco.planos_que_liberam(escritorio))
        return {**escritorio, "id_conta": conta}

    # ---------------------------------------------------------------------------------------------------- token
    async def _token(self, id_escritorio: str) -> str:
        guardado = self._tokens.get(id_escritorio)
        if guardado and self._agora() - guardado[0] < TOKEN_CACHE_S:
            return guardado[1]
        token = await self.banco.token(id_escritorio) or await self._token_pelo_parceiro(id_escritorio)
        if not token:
            raise ErroAcesso("sem_token", "A integração da conta com a LawChat ainda não está pronta. Fale com o suporte.", 409)
        self._tokens[id_escritorio] = (self._agora(), token)
        return token

    async def _token_pelo_parceiro(self, id_escritorio: str) -> str | None:
        """Conta sem token guardado: gera pelo id da conta, do jeito aprovado para a Mensagem Agendada (dono, 17/12)."""
        parceiro = os.environ.get("AGENTESIA_HELENA_TOKEN_PARCEIRO", "").strip()
        if not parceiro or not hasattr(self.banco, "token_gerado_pela_conta"):
            return None
        from app.canal.helena_conta import HelenaParceiro

        async def gerar(id_conta: str) -> str:
            return await HelenaParceiro(parceiro, self.helena_url, http=self.http).criar_token(id_conta, NOME_DO_TOKEN)

        try:
            return await self.banco.token_gerado_pela_conta(id_escritorio, gerar)
        except ErroHelenaApi as erro:
            log.warning("exportar: token da conta não gerado (escritório %s): %s", id_escritorio, erro.motivo)
            return None

    async def _dono_do_token(self, id_escritorio: str, helena: Any) -> str:
        """A conta dona do token, quando o atendimento não diz de que conta é. Guardada enquanto o token for o mesmo."""
        token = self._tokens.get(id_escritorio, (0.0, ""))[1]
        guardado = self._donos.get(id_escritorio)
        if not guardado or guardado[0] != token:
            guardado = self._donos[id_escritorio] = (token, str(await helena.id_da_conta() or "").strip().lower())
        return guardado[1]

    def _erro_da_helena(self, erro: ErroHelenaApi, id_escritorio: str) -> ErroAcesso:
        if erro.motivo == "nao_encontrado":
            return ErroAcesso("nao_achado", NAO_ACHADO, 404)
        if erro.motivo == "token_recusado":
            self._tokens.pop(id_escritorio, None)                 # token trocado no painel: a próxima tentativa lê o novo
            log.warning("exportar: a Helena recusou o token (escritório %s)", id_escritorio)
            return ErroAcesso("sem_token", "A LawChat recusou a integração desta conta. Tente de novo em 1 minuto; se "
                                           "continuar, fale com o suporte.", 409)
        if erro.motivo == "limite_de_uso":
            return ErroAcesso("erro", "O sistema está com muito uso agora. Tente de novo em alguns minutos.", 429)
        return ErroAcesso("erro", "Não consegui abrir o atendimento agora. Tente de novo.", 502)
