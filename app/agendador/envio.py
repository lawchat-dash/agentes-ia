"""O motor do Mensagem Agendada: a cada AGENTESIA_AGENDADOR_INTERVALO_S (padrão 60 s) uma rodada.

  1. recupera os presos ('enviando' com lock vencido: volta para a fila ou vai para 'conferir');
  2. reserva poucos itens por vez (for update skip locked) e envia em paralelo (AGENTESIA_AGENDADOR_CONCORRENCIA);
  3. fecha as execuções que terminaram (tira a etiqueta, nota de conclusão);
  4. a cada 5 rodadas, consulta a entrega do que saiu sem confirmação (reserva do webhook de status).

A REGRA QUE MANDA (herdada do sistema antigo, que aprendeu na dor):
  depois que a Helena aceitou, o item NUNCA volta para a fila — retry seria mensagem em dobro no WhatsApp do cliente.
  - a intenção é gravada ANTES da chamada (`envio_iniciado_em`); não gravou, não envia;
  - timeout ou queda no meio do POST ("talvez_enviado") → 'conferir' (a equipe confere a conversa);
  - 429 / falta de conexão antes do envio / 5xx → 'aguardando' (tenta de novo, nada saiu);
  - token recusado (401/403) → esquece o token guardado e 'aguardando' (pode ter sido trocado agora há pouco);
  - outros 4xx → 'falhou' com o motivo (repetir dá o mesmo);
  - anexo saiu e a legenda não → 'conferir' (nunca marca 'enviada' o que saiu pela metade);
  - mensagem atrasada demais (AGENTESIA_AGENDADOR_IDADE_MAX_H, padrão 24 h) não sai: 'falhou' com o motivo.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import timedelta
from typing import Any

from app.agendador import regras
from app.agendador.servico import Agendador, ErroAcesso
from app.canal.helena_conta import ErroHelenaApi

log = logging.getLogger("agentesia.agendador")


def _numero(nome: str, padrao: int) -> int:
    try:
        return int(os.environ.get(nome, "") or padrao)
    except ValueError:
        return padrao


class Motor:
    def __init__(self, agendador: Agendador, *, intervalo_s: int | None = None, concorrencia: int | None = None,
                 lock_minutos: int | None = None, idade_max_h: int | None = None, max_tentativas: int | None = None,
                 limite_por_rodada: int | None = None) -> None:
        self.ag = agendador
        self.repo = agendador.repo
        self.intervalo_s = intervalo_s or _numero("AGENTESIA_AGENDADOR_INTERVALO_S", 60)
        self.concorrencia = concorrencia or _numero("AGENTESIA_AGENDADOR_CONCORRENCIA", 4)
        self.lock_minutos = lock_minutos or _numero("AGENTESIA_AGENDADOR_LOCK_MIN", 15)
        self.idade_max_h = idade_max_h if idade_max_h is not None else _numero("AGENTESIA_AGENDADOR_IDADE_MAX_H", 24)
        self.max_tentativas = max_tentativas or _numero("AGENTESIA_AGENDADOR_MAX_TENTATIVAS", 4)
        self.limite_por_rodada = limite_por_rodada or _numero("AGENTESIA_AGENDADOR_LIMITE_RODADA", 200)
        self._parar = asyncio.Event()
        self._rodadas = 0
        self._sem_registro: dict[str, str | None] = {}     # saiu, mas o banco não gravou: tenta fechar nas próximas
        self.ultima: dict[str, Any] = {}

    # ---------------------------------------------------------------------------------------- laço
    async def rodar(self) -> None:
        log.info("agendador: motor ligado (a cada %ss, %s por vez)", self.intervalo_s, self.concorrencia)
        while not self._parar.is_set():
            try:
                self.ultima = await self.rodada()
            except Exception:  # noqa: BLE001
                log.exception("agendador: rodada falhou")
            try:
                await asyncio.wait_for(self._parar.wait(), self.intervalo_s)
            except asyncio.TimeoutError:
                pass

    def parar(self) -> None:
        self._parar.set()

    async def rodada(self) -> dict[str, Any]:
        inicio = time.monotonic()
        prazo = self.lock_minutos * 60 * 0.6               # nunca passa do lock: o que sobrar fica para a próxima
        resultado = {"enviadas": 0, "falharam": 0, "conferir": 0, "adiadas": 0, "paradas": 0, "presos": {}, "fechadas": 0}
        await self._fechar_sem_registro()
        resultado["presos"] = await self.repo.recuperar_presos()
        total = 0
        while not self._parar.is_set() and total < self.limite_por_rodada and time.monotonic() - inicio < prazo:
            lote = await self.repo.reservar(self.concorrencia, self.lock_minutos)
            if not lote:
                break
            total += len(lote)
            for desfecho in await asyncio.gather(*(self.processar(item) for item in lote)):
                resultado[desfecho] = resultado.get(desfecho, 0) + 1
        resultado["fechadas"] = await self.ag.fechar_execucoes_terminadas()
        self._rodadas += 1
        if self._rodadas % 5 == 1:
            resultado["confirmadas"] = await self.confirmar_entregas()
        if self._rodadas % 360 == 1:                      # ~6 h: o webhook do "parar ao responder" segue assinado
            for id_escritorio in await self.repo.escritorios_com_sequencia_ativa():
                await self.ag.garantir_webhook(id_escritorio)
        if total:
            log.info("agendador: rodada %s", resultado)
        return resultado

    # ---------------------------------------------------------------------------------------- um item
    async def processar(self, item: dict[str, Any]) -> str:
        id_item = item["id"]
        agora = regras.agora_utc()
        if self.idade_max_h and item["agendada_para"] < agora - timedelta(hours=self.idade_max_h):
            await self.repo.marcar_falha(id_item, f"não enviada: atrasou demais (era para {item['agendada_para']:%d/%m %H:%M} UTC)")
            return "falharam"
        try:
            helena = await self.ag.helena(item["id_escritorio"])
        except ErroAcesso as erro:
            await self.repo.marcar_falha(id_item, f"token: {erro}")
            return "falharam"
        # Segunda trava do "parar ao responder" (dono, 16/12): antes de cada passo de sequência, confere na própria
        # conversa se o contato falou depois que a sequência começou. Pega o caso em que o webhook da Helena se perdeu.
        if item.get("id_execucao"):
            if item.get("situacao_execucao") == "pausada":           # pausou com ele já reservado: fica guardado
                await self.repo.guardar_reservado(id_item, "a sequência foi pausada")
                return "adiadas"
            if item.get("situacao_execucao") not in (None, "ativa"):
                await self.repo.cancelar_reservado(id_item, "a sequência já tinha terminado")
                return "adiadas"
            # o marco é a 1ª mensagem da sequência que saiu (desde o começo ou a retomada): antes dela, resposta não pausa
            if item.get("parar_ao_responder") and item.get("id_sessao_helena") and item.get("marco_resposta"):
                try:
                    ultima = await helena.ultima_do_contato(item["id_sessao_helena"])
                except ErroHelenaApi:
                    ultima = None                       # não deu para conferir: segue (o webhook continua valendo)
                if ultima and ultima > item["marco_resposta"]:
                    await self.repo.guardar_reservado(id_item, "o contato respondeu")   # pausa: ele fica para continuar
                    # dois passos da mesma sequência na mesma rodada: só o primeiro pausa (e conta) a sequência
                    parou = await self.ag.parar_por_resposta(item["id_escritorio"], item["id_execucao"])
                    return "paradas" if parou else "cortadas"
        # janela de 24 h do número oficial: texto/mídia só com a janela aberta (antes da marca: nada sai)
        if item["tipo_canal"] == "oficial" and item["tipo"] != "modelo_oficial":
            if not item.get("id_sessao_helena"):
                await self.repo.marcar_falha(id_item, "janela de 24 h: sem atendimento, o número oficial só envia modelo aprovado")
                return "falharam"
            try:
                sessao = await helena.sessao_completa(item["id_sessao_helena"])
            except ErroHelenaApi as erro:
                return await self._erro_antes(item, erro)
            if str(sessao.get("janela") or "").upper() == "EXPIRED":
                await self.repo.marcar_falha(id_item, "janela de 24 h fechada: fora dela o número oficial só envia modelo aprovado")
                return "falharam"
        try:
            marcou = await self.repo.marcar_iniciado(id_item)
        except Exception as erro:  # noqa: BLE001
            log.warning("agendador: não gravou a intenção de %s (%s): não envia", id_item, erro)
            await self._devolver(id_item)
            return "adiadas"
        if not marcou:
            return "adiadas"
        id_mensagem: str | None = None
        saiu_algo = False
        try:
            if item["tipo"] == "modelo_oficial":
                if item.get("id_sessao_helena"):
                    id_mensagem = await helena.enviar_modelo_no_atendimento(item["id_sessao_helena"], item["id_modelo_oficial"],
                                                                            item.get("parametros") or None)
                else:
                    id_mensagem = await helena.enviar_por_numero(de=item["numero_canal"], para=item["telefone"],
                                                                 id_modelo=item["id_modelo_oficial"],
                                                                 parametros=item.get("parametros") or None)
            elif item["tipo"] in regras.TIPOS_MIDIA:
                id_mensagem = await self._enviar(helena, item, url_arquivo=item["midia_url"])
                saiu_algo = True
                if item.get("texto"):
                    id_mensagem = await self._enviar(helena, item, texto=item["texto"]) or id_mensagem
            else:
                id_mensagem = await self._enviar(helena, item, texto=item["texto"])
        except ErroHelenaApi as erro:
            if saiu_algo:
                await self.repo.marcar_conferir(id_item, f"o anexo saiu e a legenda não ({erro})", id_mensagem)
                return "conferir"
            return await self._erro_no_envio(item, erro)
        except Exception as erro:  # noqa: BLE001
            await self.repo.marcar_conferir(id_item, f"erro inesperado no envio: {type(erro).__name__}", id_mensagem)
            log.exception("agendador: erro inesperado ao enviar %s", id_item)
            return "conferir"
        await self._registrar_enviado(id_item, id_mensagem)
        return "enviadas"

    async def _enviar(self, helena: Any, item: dict[str, Any], *, texto: str | None = None,
                      url_arquivo: str | None = None) -> str | None:
        if item.get("id_sessao_helena"):
            return await helena.enviar_no_atendimento(item["id_sessao_helena"], texto=texto, url_arquivo=url_arquivo,
                                                      id_canal=item["id_canal_helena"])
        return await helena.enviar_por_numero(de=item["numero_canal"], para=item["telefone"], texto=texto,
                                              url_arquivo=url_arquivo)

    async def _erro_antes(self, item: dict[str, Any], erro: ErroHelenaApi) -> str:
        """Erro antes de marcar a intenção (nada saiu): adia ou falha, sem risco de duplicar."""
        if erro.motivo in ("limite_de_uso", "sem_conexao", "talvez_enviado") or (erro.status or 0) >= 500:
            return await self._adiar_ou_falhar(item, erro)
        if erro.motivo == "token_recusado":
            return await self._token_recusado(item, erro)
        await self.repo.marcar_falha(item["id"], _motivo(erro))
        return "falharam"

    async def _erro_no_envio(self, item: dict[str, Any], erro: ErroHelenaApi) -> str:
        if erro.motivo == "talvez_enviado":
            await self.repo.marcar_conferir(item["id"], f"sem resposta da LawChat no envio ({erro.detalhe}); talvez tenha saído")
            return "conferir"
        if erro.motivo in ("limite_de_uso", "sem_conexao") or (erro.status or 0) >= 500:
            return await self._adiar_ou_falhar(item, erro)
        if erro.motivo == "token_recusado":
            return await self._token_recusado(item, erro)
        await self.repo.marcar_falha(item["id"], _motivo(erro))
        return "falharam"

    async def _token_recusado(self, item: dict[str, Any], erro: ErroHelenaApi) -> str:
        """Nada saiu. O escritório pode ter trocado o token e o antigo ainda estar guardado aqui: esquece e tenta de
        novo com o do cadastro; recusado em todas as tentativas, falha."""
        self.ag.esquecer_token(item["id_escritorio"])
        return await self._adiar_ou_falhar(item, erro)

    async def _adiar_ou_falhar(self, item: dict[str, Any], erro: ErroHelenaApi) -> str:
        if int(item.get("tentativas") or 0) >= self.max_tentativas:
            await self.repo.marcar_falha(item["id"], f"LawChat instável em {self.max_tentativas} tentativas: {_motivo(erro)}")
            return "falharam"
        await self.repo.adiar(item["id"], _motivo(erro), 60 * int(item.get("tentativas") or 1))
        return "adiadas"

    async def _devolver(self, id_item: str) -> None:
        try:
            await self.repo.devolver(id_item)
        except Exception:  # noqa: BLE001
            pass                                            # o lock vence e recuperar_presos devolve (sem a marca)

    async def _registrar_enviado(self, id_item: str, id_mensagem: str | None) -> None:
        for espera in (0, 0.4, 0.8, 1.6):
            try:
                if espera:
                    await asyncio.sleep(espera)
                await self.repo.marcar_enviado(id_item, id_mensagem)
                return
            except Exception as erro:  # noqa: BLE001
                ultimo = erro
        log.error("agendador: %s SAIU mas não foi registrado (%s); fica 'enviando' até fechar", id_item, ultimo)
        self._sem_registro[id_item] = id_mensagem

    async def _fechar_sem_registro(self) -> None:
        for id_item, id_mensagem in list(self._sem_registro.items()):
            try:
                await self.repo.marcar_enviado(id_item, id_mensagem)
                self._sem_registro.pop(id_item, None)
            except Exception:  # noqa: BLE001
                return

    # ---------------------------------------------------------------------------------------- entrega
    async def confirmar_entregas(self) -> int:
        mudou = 0
        for item in await self.repo.sem_confirmacao():
            try:
                status = await (await self.ag.helena(item["id_escritorio"])).status_da_mensagem(item["id_mensagem_helena"])
            except (ErroHelenaApi, ErroAcesso):
                continue
            mudou += await self.repo.atualizar_entrega(item["id_escritorio"], item["id_mensagem_helena"],
                                                       str(status.get("status") or ""), status.get("failureReason"))
        return mudou


def _motivo(erro: ErroHelenaApi) -> str:
    textos = {"token_recusado": "token da LawChat recusado", "nao_encontrado": "atendimento ou canal não encontrado",
              "limite_de_uso": "limite de chamadas da LawChat (429)", "sem_conexao": "sem conexão com a LawChat"}
    base = textos.get(erro.motivo) or "recusada pela LawChat"
    return f"{base}: {erro.detalhe}"[:500] if erro.detalhe else base
