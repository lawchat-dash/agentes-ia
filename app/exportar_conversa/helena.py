"""Leitura completa da conversa na Helena, com o token do escritório (só leitura).

O limite de uso da Helena é da conta inteira (1.000 pedidos em 5 min) e o motor da IA usa o mesmo: aqui os pedidos vão
um de cada vez, num ritmo que é da conta (Ritmo) e não de cada exportação, e se ela pedir calma (429) a leitura espera.
Conversa de 3.000 mensagens são 30 pedidos.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Awaitable, Callable

import httpx

from app.canal.helena_conta import ErroHelenaApi, HelenaConta

log = logging.getLogger("agentesia.exportar")

ESPERAS_NO_LIMITE = (3.0, 7.0, 15.0, 30.0, 35.0)         # soma 90 s: a tela segue mostrando que está lendo
ESPERAS_NA_QUEDA = (1.0, 3.0)                             # a Helena caiu ou não respondeu
# A paginação da Helena pula item quando vários têm a mesma hora (visto nos cards, 12/12). Veio menos do que ela diz que
# existe: lê de novo em outra ordem e com outro tamanho de página, e junta pelo id.
PASSADAS = (("ASCENDING", 100), ("DESCENDING", 100), ("ASCENDING", 73), ("DESCENDING", 59))
MAX_PAGINAS = 600                                         # 60 mil mensagens num atendimento só
# Os primeiros vão direto; depois, no ritmo. Em 5 min dá uns 510 no máximo: metade do limite fica para o motor da IA.
RAJADA, POR_SEGUNDO = 60, 1.5
_IDENT = re.compile(r"[A-Za-z0-9_-]{6,64}")

Aviso = Callable[[int], None]


def ident_valido(valor: Any) -> bool:
    """Id que pode entrar num endereço da API (letras, números, - e _): nada de "../" vindo do link."""
    return bool(_IDENT.fullmatch(str(valor or "")))


class Ritmo:
    """Os pedidos de uma conta, somando todas as leituras dela."""

    def __init__(self, agora: Callable[[], float] = time.monotonic) -> None:
        self._agora, self._saldo, self._em = agora, float(RAJADA), agora()

    def espera(self) -> float:
        """Gasta um pedido e diz quantos segundos esperar antes de fazer."""
        agora = self._agora()
        self._saldo = min(float(RAJADA), self._saldo + (agora - self._em) * POR_SEGUNDO) - 1
        self._em = agora
        return max(0.0, -self._saldo / POR_SEGUNDO)


def _lista(dados: Any) -> list[dict[str, Any]]:
    itens = dados.get("items") if isinstance(dados, dict) else dados
    return [i for i in itens or [] if isinstance(i, dict)] if isinstance(itens, list) else []


def _pagina_certa(dados: Any) -> bool:
    """É mesmo uma página da lista? Resposta 200 vazia ou de outro jeito não pode virar "não tem mensagem"."""
    if isinstance(dados, dict):
        return isinstance(dados.get("items"), list) or ("items" in dados and dados.get("totalItems") == 0)
    return isinstance(dados, list)


def _chave(item: dict[str, Any]) -> str:
    """O id da mensagem; sem ele, o conteúdo (as passadas leem a mesma mensagem mais de uma vez)."""
    return str(item.get("id") or "|".join(str(item.get(c)) for c in ("createdAt", "timestamp", "direction", "type", "text", "fileId")))


def _tem_mais(dados: Any, pagina: int, vieram: int, tamanho: int) -> bool:
    if not isinstance(dados, dict) or not vieram:
        return False
    if isinstance(dados.get("hasMorePages"), bool):
        return dados["hasMorePages"]
    if dados.get("totalPages"):
        return pagina < int(dados["totalPages"])
    return vieram >= tamanho


class LeituraHelena(HelenaConta):
    def __init__(self, token: str, url_base: str = "https://api.helena.run", http: httpx.AsyncClient | None = None,
                 dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep, ritmo: Ritmo | None = None) -> None:
        super().__init__(token, url_base, http)
        self._dormir, self._ritmo = dormir, ritmo or Ritmo()

    async def _pedir(self, *args: Any, **kwargs: Any) -> Any:
        if espera := self._ritmo.espera():
            await self._dormir(espera)
        return await super()._pedir(*args, **kwargs)

    async def _ler_pagina(self, caminho: str, params: Any) -> Any:
        for espera in (*ESPERAS_NA_QUEDA, None):
            if _pagina_certa(dados := await self._ler(caminho, params)):
                return dados
            if espera is not None:
                await self._dormir(espera)
        raise ErroHelenaApi("resposta_invalida", "a lista veio vazia ou de outro jeito")

    async def _ler(self, caminho: str, params: Any = None) -> Any:
        no_limite, na_queda = iter(ESPERAS_NO_LIMITE), iter(ESPERAS_NA_QUEDA)
        while True:
            try:
                return await self._pedir("GET", caminho, params=params)
            except ErroHelenaApi as erro:
                fila = no_limite if erro.motivo == "limite_de_uso" else na_queda if (
                    erro.motivo == "sem_conexao" or (erro.status or 0) >= 500) else iter(())
                espera = next(fila, None)
                if espera is None:
                    raise
                await self._dormir(espera)

    # ------------------------------------------------------------------------------------------- atendimentos
    async def atendimento(self, id_sessao: str) -> dict[str, Any]:
        """O atendimento com o contato e o número. ErroHelenaApi("nao_encontrado") se não é desta conta."""
        if not ident_valido(id_sessao):
            raise ErroHelenaApi("nao_encontrado", "id de atendimento inválido", 404)
        dados = await self._ler(f"chat/v2/session/{id_sessao}",
                                [("includeDetails", "ContactDetails"), ("includeDetails", "ChannelDetails")])
        if not isinstance(dados, dict) or not dados.get("id"):
            raise ErroHelenaApi("nao_encontrado", "atendimento", 404)
        return dados

    async def atendimentos_do_contato(self, id_contato: str) -> list[dict[str, Any]]:
        """Todos os atendimentos do contato, de todos os números (quem chama escolhe o número)."""
        achados: dict[str, dict[str, Any]] = {}
        for pagina in range(1, 41):                       # 2.000 atendimentos do mesmo contato
            dados = await self._ler_pagina("chat/v1/session", {"ContactId": id_contato, "PageSize": 50, "PageNumber": pagina})
            itens = _lista(dados)
            if any(s.get("contactId") and str(s["contactId"]) != id_contato for s in itens):
                raise ErroHelenaApi("resposta_invalida", "a lista veio com atendimentos de outros contatos")
            novos = [s for s in itens if s.get("id") and str(s["id"]) not in achados]
            achados.update({str(s["id"]): s for s in novos})
            if not novos or not _tem_mais(dados, pagina, len(itens), 50):
                break
        return list(achados.values())

    async def numeros_dos_canais(self) -> dict[str, str]:
        """O número de cada canal da conta. O mesmo número pode ter dois canais: o antigo e o oficial, depois da troca."""
        try:
            return {str(c["id"]): re.sub(r"\D", "", str(c["numero"])) for c in await self.canais() if c.get("id") and c.get("numero")}
        except ErroHelenaApi as erro:
            log.warning("exportar: não leu os números da conta (%s)", erro.motivo)
            return {}

    # ---------------------------------------------------------------------------------------------- mensagens
    async def amostra(self, id_sessao: str) -> tuple[list[dict[str, Any]], bool]:
        """(as primeiras 100 mensagens, é o atendimento inteiro?), num pedido só: para a tela dizer o que tem ali."""
        dados = await self._ler_pagina(f"chat/v1/session/{id_sessao}/message", {"PageSize": 100, "PageNumber": 1})
        itens = _lista(dados)
        total = dados.get("totalItems") if isinstance(dados, dict) else None
        return itens, int(total) <= len(itens) if isinstance(total, (int, float)) else not _tem_mais(dados, 1, len(itens), 100)

    async def mensagens(self, id_sessao: str, avisar: Aviso | None = None) -> tuple[list[dict[str, Any]], int]:
        """(todas as mensagens do atendimento, quantas faltaram pelas contas da Helena)."""
        if not ident_valido(id_sessao):
            raise ErroHelenaApi("nao_encontrado", "id de atendimento inválido", 404)
        achadas: dict[str, dict[str, Any]] = {}
        total = 0
        for ordem, tamanho in PASSADAS:
            antes = len(achadas)
            total = max(total, await self._passada(id_sessao, ordem, tamanho, achadas, avisar))
            if len(achadas) >= total or (antes and len(achadas) == antes):     # tem tudo, ou reler não trouxe mais nada
                break
        faltam = max(0, total - len(achadas))
        if faltam:
            log.warning("exportar: a Helena diz %d mensagens e entregou %d", total, len(achadas))
        return list(achadas.values()), faltam

    async def _passada(self, id_sessao: str, ordem: str, tamanho: int, achadas: dict[str, dict[str, Any]],
                       avisar: Aviso | None) -> int:
        total, anterior = 0, None
        for pagina in range(1, MAX_PAGINAS + 1):
            dados = await self._ler_pagina(f"chat/v1/session/{id_sessao}/message",
                                           {"PageSize": tamanho, "PageNumber": pagina, "OrderDirection": ordem})
            itens = _lista(dados)
            for item in itens:
                achadas.setdefault(_chave(item), item)
            if isinstance(dados, dict) and isinstance(dados.get("totalItems"), (int, float)):
                total = max(total, int(dados["totalItems"]))
            if avisar:
                avisar(len(achadas))
            if not _tem_mais(dados, pagina, len(itens), tamanho):
                break
            if (chaves := [_chave(i) for i in itens]) == anterior:             # a mesma página de novo: não sai do lugar
                if not total:
                    raise ErroHelenaApi("resposta_invalida", "a mesma página repetida, sem dizer o total")
                break
            anterior = chaves
        return total

    # ------------------------------------------------------------------------------------------------- equipe
    async def equipe(self) -> list[dict[str, Any]]:
        """Os atendentes da conta, para o nome de quem falou. Sem a lista, a fala sai como "Equipe": não impede o PDF."""
        try:
            return _lista(await self._ler("core/v1/agent"))
        except ErroHelenaApi as erro:
            log.warning("exportar: não leu a lista de atendentes (%s)", erro.motivo)
            return []
