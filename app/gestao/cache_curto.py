"""Cache curto em memória para as leituras mais chamadas do painel (Início, selo dos números, catálogo, saldo).

Com o banco em us-west-2 cada ida custa ~200 ms; o painel pede as mesmas leituras a cada troca de tela. Regras:
  - cada cache tem um tempo curto (segundos) e uma chave que inclui o escritório (e o papel, quando a resposta muda
    com ele);
  - QUALQUER escrita na API do painel (POST/PUT/PATCH/DELETE em /api/) apaga todos os caches deste processo, antes e
    depois de responder (ver `LimparAoEscrever`): o que a pessoa muda aparece na hora;
  - o que muda por fora (o app "ia" atendendo, um webhook de pagamento) aparece em até o tempo do cache.
Cada processo tem os seus (o painel e a IA são processos separados).
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

# Os testes desligam (tests/conftest.py): os apps de teste não passam pelo middleware que limpa ao escrever.
LIGADO = True
_TODOS: list["CacheCurto"] = []
_METODOS_QUE_ESCREVEM = {"POST", "PUT", "PATCH", "DELETE"}
# POSTs que não mudam dado do painel (só geram o link de entrada na LawChat; a camada de telas da LawChat chama vários
# ao abrir o painel; a prévia dos webhooks só monta um exemplo). Mesma lista em painel/src/api.ts.
# Painel de comandos (27/12): só o "executar" muda dado; os outros são leituras com corpo.
# /api/supervisao/conversas (29/12) só lê as últimas mensagens: sem isto, a aba Atendimento aberta apagava os caches de todos.
_NAO_ALTERAM = {"/api/atendimento/entrar", "/api/supervisao/conversas", "/api/notificacoes-celular/conferir", "/api/integracoes/webhooks/previa", "/api/comandos/entrar",
                "/api/comandos/abrir", "/api/comandos/previa", "/api/comandos/andamento"}


class CacheCurto:
    def __init__(self, segundos: float, maximo: int = 500) -> None:
        self.segundos = segundos
        self.maximo = maximo
        self._itens: dict[Any, tuple[float, int, Any]] = {}
        self._calculando: dict[Any, asyncio.Future[Any]] = {}
        _TODOS.append(self)

    async def obter(self, chave: Any, calcular: Callable[[], Awaitable[Any]]) -> Any:
        if not LIGADO:
            return await calcular()
        guardado = self._itens.get(chave)
        if guardado and time.monotonic() - guardado[0] < self.segundos and guardado[1] == _geracao[0]:
            return guardado[2]
        geracao = _geracao[0]
        # 20/12: a mesma leitura pedida junto (duas abas, dois blocos da tela) espera a que já está rodando em vez de
        # repetir a consulta no banco. Depois de uma escrita a geração muda e ninguém espera por leitura antiga.
        em_curso = (chave, geracao)
        tarefa = self._calculando.get(em_curso)
        if tarefa is None:
            tarefa = asyncio.ensure_future(calcular())
            self._calculando[em_curso] = tarefa
            tarefa.add_done_callback(lambda _t: self._calculando.pop(em_curso, None))
        # shield: quem fecha a tela no meio não cancela a leitura de quem continua esperando.
        valor = await asyncio.shield(tarefa)
        # Uma escrita durante o cálculo pode ter deixado o valor velho: só guarda se nada foi escrito no meio.
        if geracao == _geracao[0]:
            if len(self._itens) >= self.maximo:
                self._itens.clear()
            self._itens[chave] = (time.monotonic(), geracao, valor)
        return valor

    def esquecer(self, chave: Any) -> None:
        self._itens.pop(chave, None)

    def limpar(self) -> None:
        self._itens.clear()
        self._calculando.clear()          # quem pedir agora lê de novo; a leitura em curso só serve a quem já a esperava


_geracao = [0]


def limpar_todos() -> None:
    _geracao[0] += 1
    for cache in _TODOS:
        cache.limpar()


class LimparAoEscrever:
    """Middleware ASGI: escrita em /api/ apaga os caches curtos (antes de começar e depois de terminar)."""

    def __init__(self, aplicativo: Any) -> None:
        self.aplicativo = aplicativo

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        escreve = (scope["type"] == "http" and scope.get("method") in _METODOS_QUE_ESCREVEM
                   and scope.get("path", "").startswith("/api/") and scope.get("path") not in _NAO_ALTERAM)
        if not escreve:
            await self.aplicativo(scope, receive, send)
            return
        limpar_todos()
        try:
            await self.aplicativo(scope, receive, send)
        finally:
            limpar_todos()



# 20/12: os painéis do superadmin recalculavam a noite inteira, de 10 em 10 minutos, sem ninguém com a tela aberta
# (metade do trabalho do banco na madrugada). Às 6h voltam a ser renovados e, ao abrir de manhã, já estão prontos.
MADRUGADA = (23, 6)                     # horário de Brasília
MADRUGADA_OLHANDO_S = 1800.0
VELHO_DEMAIS_S = 1800.0                 # guardado há mais que isto não é entregue: a tela espera o cálculo


def _madrugada(agora: datetime | None = None) -> bool:
    hora = (agora or datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=-3))).hour
    return hora >= MADRUGADA[0] or hora < MADRUGADA[1]


class CacheQuente:
    """Cache dos painéis pesados (Placar da IA, Equipe × IA), 11/12 (dono: "carregar de 10 em 10 minutos e abrir rápido").

    - Entrega o que está guardado na hora. Passados `segundos`, entrega o guardado e recalcula em segundo plano.
    - Guardado há mais de 30 min (a pausa da madrugada deixa assim): calcula na hora, para não mostrar número de horas
      atrás.
    - Um laço recalcula a cada `segundos` as visões abertas nas últimas 24 h (as 12 mais recentes): ao abrir, já está pronto.
    - NÃO é apagado pelas escritas do painel (seria recalcular a cada clique); quem muda o que ele mostra chama limpar().
    - `fresco=True` (botão Atualizar) recalcula na hora.
    """

    def __init__(self, segundos: float = 600.0, maximo: int = 80, janela_s: float = 86400.0, laco_max: int = 12) -> None:
        self.segundos, self.maximo, self.janela_s, self.laco_max = segundos, maximo, janela_s, laco_max
        self._itens: dict[Any, tuple[float, Any]] = {}
        self._usados: dict[Any, tuple[float, Callable[[], Awaitable[Any]]]] = {}
        self._calculando: dict[Any, Any] = {}
        self._laco: Any = None

    async def obter(self, chave: Any, calcular: Callable[[], Awaitable[Any]], fresco: bool = False) -> Any:
        if not LIGADO:
            return await calcular()
        agora = time.monotonic()
        self._usados[chave] = (agora, calcular)
        self._garantir_laco()
        guardado = self._itens.get(chave)
        if guardado and not fresco and agora - guardado[0] < VELHO_DEMAIS_S:
            if agora - guardado[0] >= self.segundos:
                self._em_fundo(chave, calcular)
            return guardado[1]
        return await self._calcular(chave, calcular)

    async def _calcular(self, chave: Any, calcular: Callable[[], Awaitable[Any]]) -> Any:
        import asyncio
        andamento = self._calculando.get(chave)
        if andamento is not None:            # o mesmo cálculo já está rodando: espera por ele
            return await asyncio.shield(andamento)
        tarefa = asyncio.ensure_future(calcular())
        self._calculando[chave] = tarefa
        geracao = self._geracao
        try:
            valor = await tarefa
        finally:
            if self._calculando.get(chave) is tarefa:
                del self._calculando[chave]
        if geracao == self._geracao:         # limpar() no meio: o valor pode estar velho, não guarda
            if len(self._itens) >= self.maximo:
                self._itens.clear()
            self._itens[chave] = (time.monotonic(), valor)
        return valor

    _geracao = 0

    def _em_fundo(self, chave: Any, calcular: Callable[[], Awaitable[Any]]) -> None:
        import asyncio
        if chave in self._calculando:
            return

        async def rodar() -> None:
            try:
                await self._calcular(chave, calcular)
            except Exception:  # noqa: BLE001 - o próximo pedido tenta de novo
                import logging
                logging.getLogger(__name__).warning("cache quente: falha ao recalcular", exc_info=True)
        asyncio.ensure_future(rodar())

    def _garantir_laco(self) -> None:
        import asyncio
        if self._laco is not None and not self._laco.done():
            return

        async def laco() -> None:
            while True:
                await asyncio.sleep(self.segundos)
                limite = time.monotonic() - self.janela_s
                for chave, (quando, _calc) in list(self._usados.items()):
                    if quando < limite:
                        self._usados.pop(chave, None)
                recentes = sorted(self._usados.items(), key=lambda kv: -kv[1][0])[: self.laco_max]
                if _madrugada():             # 20/12: das 23h às 6h só renova o que alguém está olhando agora
                    agora = time.monotonic()
                    recentes = [x for x in recentes if agora - x[1][0] < MADRUGADA_OLHANDO_S]
                for chave, (_quando, calcular) in recentes:
                    try:
                        await self._calcular(chave, calcular)
                    except Exception:  # noqa: BLE001
                        import logging
                        logging.getLogger(__name__).warning("cache quente: falha no laço", exc_info=True)
        try:
            self._laco = asyncio.get_running_loop().create_task(laco())
        except RuntimeError:
            self._laco = None

    def limpar(self) -> None:
        self._geracao += 1
        self._itens.clear()
        self._calculando.clear()             # quem pedir agora não pega carona num cálculo que começou antes da mudança

    def trocar(self, chave: Any, mudar: Callable[[Any], Any]) -> None:
        """Corrige o valor guardado sem recalcular (e descarta um cálculo que esteja no meio, lido antes da mudança)."""
        guardado = self._itens.get(chave)
        self._geracao += 1
        self._calculando.pop(chave, None)
        if guardado:
            self._itens[chave] = (guardado[0], mudar(guardado[1]))
