"""Sentinela do app ia rodando no painel: avisa a queda depois de 3 falhas, lembra de hora em hora e avisa a volta."""

import pytest

from app import sentinela
from app.sentinela import FALHAS_PARA_ALERTAR, LEMBRAR_A_CADA_S, Sentinela, SilencioDosWebhooks


class Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _montar(respostas):
    enviados: list[str] = []
    fila = list(respostas)

    async def checar():
        return fila.pop(0)

    async def enviar(texto):
        enviados.append(texto)

    relogio = Relogio()
    return Sentinela(checar, enviar, relogio), enviados, relogio


@pytest.mark.asyncio
async def test_avisa_a_queda_so_depois_de_tres_falhas_e_avisa_a_volta():
    fora = (False, "o /saude respondeu 502")
    s, enviados, _ = _montar([fora] * FALHAS_PARA_ALERTAR + [(True, "")])
    for _ in range(FALHAS_PARA_ALERTAR - 1):
        assert await s.rodada() is None
    texto = await s.rodada()
    assert texto and "fora do ar" in texto and "502" in texto
    volta = await s.rodada()
    assert volta and "voltou" in volta
    assert len(enviados) == 2


@pytest.mark.asyncio
async def test_falha_solta_nao_vira_alerta_e_queda_longa_lembra_de_hora_em_hora():
    fora = (False, "sem resposta (ConnectError)")
    s, enviados, relogio = _montar([fora, (True, "")] + [fora] * 10)
    await s.rodada()
    assert await s.rodada() is None                     # voltou antes de alertar: nada de "voltou" também
    for _ in range(FALHAS_PARA_ALERTAR):
        await s.rodada()
    assert len(enviados) == 1
    await s.rodada()
    assert len(enviados) == 1                           # dentro da hora: não repete
    relogio.t += LEMBRAR_A_CADA_S + 1
    texto = await s.rodada()
    assert texto and "continua fora do ar" in texto


@pytest.mark.asyncio
async def test_envio_que_falha_nao_derruba_a_vigia():
    async def checar():
        return False, "502"

    async def enviar(texto):
        raise RuntimeError("plataforma fora")

    s = Sentinela(checar, enviar, Relogio())
    for _ in range(FALHAS_PARA_ALERTAR):
        assert await s.rodada() is None


@pytest.mark.asyncio
async def test_silencio_dos_webhooks_avisa_uma_vez_e_so_com_movimento_no_dia_anterior():
    enviados: list[str] = []
    estado = {"v": (0, 50, 200.0)}

    async def contar():
        return estado["v"]

    async def enviar(texto):
        enviados.append(texto)

    silencio = SilencioDosWebhooks(contar, enviar)
    assert await silencio.rodada(120) is not None
    assert await silencio.rodada(120) is None           # não repete
    estado["v"] = (3, 50, 1.0)                          # voltou a chegar: rearma
    assert await silencio.rodada(120) is None
    estado["v"] = (0, 5, 500.0)                         # dia anterior parado: não é queda, é conta sem movimento
    assert await silencio.rodada(120) is None
    assert len(enviados) == 1


def test_url_e_destinos(monkeypatch):
    monkeypatch.delenv("AGENTESIA_SENTINELA_URL", raising=False)
    monkeypatch.setenv("AGENTESIA_URL_PUBLICA", "https://ia.exemplo/")
    assert sentinela.url_da_saude() == "https://ia.exemplo/saude"
    monkeypatch.delenv("AGENTESIA_ALERTA_LAWCHAT_PARA", raising=False)
    assert sentinela.destinos() == ["5531986936492"]
