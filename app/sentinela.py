"""Sentinela do app "ia", rodando no app "painel" (outro contêiner).

Por quê (04/12): o app ia ficou mais de um dia fora do ar (subida quebrada por um pacote novo) e ninguém soube: a vigia
e a central de avisos rodam DENTRO do ia, então caem junto com ele. O painel continuou no ar, então é ele quem vigia.

A cada minuto o painel pede o /saude do ia. Depois de FALHAS_PARA_ALERTAR falhas seguidas (~3 min), manda um WhatsApp
para a equipe; enquanto continuar fora, repete a cada LEMBRAR_A_CADA_S; quando volta, avisa que voltou.
Também avisa quando o ia está no ar mas nenhuma mensagem chega de nenhuma conta há SILENCIO_MIN minutos (webhook
desligado na plataforma), só se nas 24 h anteriores havia movimento.

O envio sai pela conta da própria LawChat na plataforma (token do cofre, como o resto do sistema), por um número não
oficial dela. Nada de token no .env.

.env (todos opcionais):
  AGENTESIA_SENTINELA=0                      desliga
  AGENTESIA_SENTINELA_URL                    /saude do ia (padrão: AGENTESIA_URL_PUBLICA + /saude)
  AGENTESIA_ALERTA_LAWCHAT_PARA              números que recebem, separados por vírgula
  AGENTESIA_SENTINELA_SILENCIO_MIN           minutos sem mensagem para avisar (padrão 120; 0 desliga esse aviso)
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

log = logging.getLogger("agentesia")

INTERVALO_S = 60
FALHAS_PARA_ALERTAR = 3
LEMBRAR_A_CADA_S = 60 * 60
PARA_PADRAO = "5531986936492"

Checar = Callable[[], Awaitable[tuple[bool, str]]]
Enviar = Callable[[str], Awaitable[None]]


def url_da_saude() -> str | None:
    url = os.environ.get("AGENTESIA_SENTINELA_URL", "").strip()
    if url:
        return url
    base = os.environ.get("AGENTESIA_URL_PUBLICA", "").strip().rstrip("/")
    return f"{base}/saude" if base else None


def destinos() -> list[str]:
    from app.notificacoes import normalizar_numero
    bruto = os.environ.get("AGENTESIA_ALERTA_LAWCHAT_PARA", "").strip() or PARA_PADRAO
    return [n for n in (normalizar_numero(x) for x in bruto.split(",")) if n]


def _agora_txt() -> str:
    from app.notificacoes import fuso
    return datetime.now(timezone.utc).astimezone(fuso()).strftime("%d/%m %H:%M")


class Sentinela:
    """Estado da vigia (separado do laço para dar para testar sem esperar o relógio)."""

    def __init__(self, checar: Checar, enviar: Enviar, relogio: Callable[[], float] = time.monotonic) -> None:
        self.checar, self.enviar, self.relogio = checar, enviar, relogio
        self.falhas = 0
        self.fora_desde: str | None = None       # hora (texto) da primeira falha da queda atual
        self.alertou_em: float | None = None     # quando mandou o último alerta da queda atual
        self.motivo = ""

    async def rodada(self) -> str | None:
        """Uma conferência. Devolve o texto enviado (ou None)."""
        ok, motivo = await self.checar()
        if ok:
            voltou = self.alertou_em is not None
            desde = self.fora_desde
            self.falhas, self.fora_desde, self.alertou_em, self.motivo = 0, None, None, ""
            if voltou:
                return await self._mandar(f"✅ *LawChat IA voltou*\nO servidor da IA está respondendo de novo "
                                          f"(estava fora desde {desde}).\n{_agora_txt()}")
            return None
        self.falhas += 1
        self.motivo = motivo
        if self.fora_desde is None:
            self.fora_desde = _agora_txt()
        if self.falhas < FALHAS_PARA_ALERTAR:
            return None
        agora = self.relogio()
        if self.alertou_em is not None and agora - self.alertou_em < LEMBRAR_A_CADA_S:
            return None
        primeira = self.alertou_em is None
        self.alertou_em = agora
        titulo = "🚨 *LawChat IA fora do ar*" if primeira else "🚨 *LawChat IA continua fora do ar*"
        return await self._mandar(
            f"{titulo}\nO servidor da IA não responde desde {self.fora_desde}: os leads não recebem resposta e as "
            f"mensagens não entram. O painel segue no ar.\nMotivo: {motivo}\n"
            "O que fazer: Easypanel › agentes-ia › ia › Logs (e Deploy se estiver parado).\n" + _agora_txt())

    async def _mandar(self, texto: str) -> str | None:
        try:
            await self.enviar(texto)
            return texto
        except Exception as erro:                       # sem envio não há o que fazer além de registrar
            log.error("sentinela: não deu para mandar o alerta (%s)", type(erro).__name__)
            return None


class SilencioDosWebhooks:
    """Avisa uma vez quando nenhuma mensagem chega de nenhuma conta há muito tempo (com movimento no dia anterior)."""

    def __init__(self, contar: Callable[[], Awaitable[tuple[int, int, float | None]]], enviar: Enviar) -> None:
        self.contar, self.enviar = contar, enviar
        self.avisou = False

    async def rodada(self, minutos: float) -> str | None:
        if minutos <= 0:
            return None
        recentes, dia_anterior, idade_min = await self.contar()
        if recentes > 0:
            self.avisou = False
            return None
        if self.avisou or dia_anterior < 20 or idade_min is None or idade_min < minutos:
            return None
        self.avisou = True
        horas = int(idade_min // 60)
        texto = (f"⚠️ *LawChat IA sem mensagens*\nNenhuma mensagem chegou de nenhuma conta há {horas} h "
                 f"(o servidor da IA está no ar). Pode ser o webhook desligado na plataforma: confira Integrações › "
                 f"Testar conexão numa conta.\n{_agora_txt()}")
        try:
            await self.enviar(texto)
        except Exception as erro:
            log.error("sentinela: não deu para mandar o aviso de silêncio (%s)", type(erro).__name__)
            return None
        return texto


async def _checar_http(url: str) -> tuple[bool, str]:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as http:
            r = await http.get(url)
        if r.status_code != 200:
            return False, f"o /saude respondeu {r.status_code}"
        corpo = r.json()
        if not corpo.get("ok", False):
            return False, "o /saude respondeu ok=false"
        return True, ""
    except Exception as erro:
        return False, f"sem resposta ({type(erro).__name__})"


async def _enviar_pela_lawchat(pool: Any, texto: str, para: list[str] | None = None) -> None:
    """Manda pela conta da LawChat na plataforma (escritório da conta AGENTESIA_HELENA_CONTA_LAWCHAT), por um número
    não oficial dela. Sem `para`, vai para a equipe (destinos()). Também usado pelo "Enviar acesso" do Superadmin."""
    from app.banco.postgres import token_helena
    from app.canal.helena_conta import HelenaConta
    from app.notificacoes import canal_envia_aviso

    conta = os.environ.get("AGENTESIA_HELENA_CONTA_LAWCHAT", "").strip()
    if not conta:
        raise RuntimeError("sem AGENTESIA_HELENA_CONTA_LAWCHAT")
    escritorio = await pool.fetchval("select id from agentesia_escritorios where id_conta_helena = $1::uuid "
                                     "order by criado_em limit 1", conta)
    if not escritorio:
        raise RuntimeError("conta da LawChat sem escritório")
    canais = await pool.fetch("""select numero_normalizado, tipo, tipo_helena from agentesia_canais
                                 where id_escritorio = $1 and ativo and numero_normalizado is not null order by criado_em""",
                              escritorio)
    de = next((c["numero_normalizado"] for c in canais if canal_envia_aviso(c["tipo"], c["tipo_helena"])), None)
    token = await token_helena(pool, escritorio)
    if not de or not token:
        raise RuntimeError("conta da LawChat sem número não oficial ou sem token")
    helena = HelenaConta(token, os.environ.get("AGENTESIA_HELENA_URL", "https://api.helena.run"))
    try:
        for numero in (para or destinos()):
            await helena.enviar_sem_atendimento(de=de, para=numero, texto=texto)
    finally:
        fechar = getattr(getattr(helena, "_http", None), "aclose", None)
        if fechar:
            await fechar()


async def _contar_mensagens(pool: Any) -> tuple[int, int, float | None]:
    linha = await pool.fetchrow(
        """select count(*) filter (where recebido_em > now() - interval '15 minutes') as recentes,
                  count(*) filter (where recebido_em > now() - interval '48 hours'
                                     and recebido_em <= now() - interval '24 hours') as dia_anterior,
                  extract(epoch from now() - max(recebido_em)) / 60 as idade_min
           from agentesia_eventos_recebidos where recebido_em > now() - interval '48 hours' and tipo is distinct from 'atendimento'""")
    idade = linha["idade_min"]
    return int(linha["recentes"] or 0), int(linha["dia_anterior"] or 0), float(idade) if idade is not None else 1e9


async def vigiar(pool: Any) -> None:
    """Laço do app painel. Sem URL do ia ou desligado no .env: não faz nada."""
    url = url_da_saude()
    if os.environ.get("AGENTESIA_SENTINELA", "1").strip() == "0" or not url or pool is None:
        log.info("sentinela do ia desligada (sem URL, sem banco ou AGENTESIA_SENTINELA=0)")
        return
    enviar: Enviar = lambda texto: _enviar_pela_lawchat(pool, texto)  # noqa: E731
    sentinela = Sentinela(lambda: _checar_http(url), enviar)
    silencio = SilencioDosWebhooks(lambda: _contar_mensagens(pool), enviar)
    minutos = float(os.environ.get("AGENTESIA_SENTINELA_SILENCIO_MIN", "120") or 0)
    log.info("sentinela do ia ligada: %s a cada %ss", url, INTERVALO_S)
    await asyncio.sleep(INTERVALO_S)                     # dá tempo ao ia de subir junto num deploy
    while True:
        try:
            await sentinela.rodada()
            if sentinela.falhas == 0:
                await silencio.rodada(minutos)
        except asyncio.CancelledError:
            raise
        except Exception as erro:                       # a vigia nunca derruba o painel
            log.error("sentinela: erro na rodada (%s)", type(erro).__name__)
        await asyncio.sleep(INTERVALO_S)
