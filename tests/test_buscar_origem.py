import json

import pytest

from app import acoes


class _Helena:
    def __init__(self, utm):
        self.utm = utm

    async def utm_da_sessao(self, id_sessao):
        return self.utm


class _Pool:
    def __init__(self):
        self.gravado = None

    async def fetchval(self, sql, *args):
        self.gravado = json.loads(args[1])
        return True


@pytest.mark.asyncio
async def test_buscar_origem_grava_o_anuncio_da_sessao():
    ex = acoes.Executor.__new__(acoes.Executor)
    ex._pool = _Pool()
    filas = []

    async def enfileirar(_c, tipo, chave, dados):
        filas.append(tipo)
    ex._enfileirar = enfileirar
    utm = {"source": "facebook", "campaign": "Auxilio Acidente 0.9", "clid": "abc", "sourceId": "123",
           "referralUrl": "https://fb.me/x", "headline": "Sofreu acidente?"}
    ctx = {"helena": _Helena(utm), "lead": {"id": "l1", "id_sessao_helena": "s1", "origem": None}}
    r = await ex._buscar_origem(ctx, {})
    assert r["campanha"] == "Auxilio Acidente 0.9" and ex._pool.gravado["id_anuncio"] == "123"
    assert filas == ["nota", "classificar_origem"]


@pytest.mark.asyncio
async def test_buscar_origem_sem_anuncio_ou_ja_gravada():
    ex = acoes.Executor.__new__(acoes.Executor)
    ex._pool = _Pool()
    assert (await ex._buscar_origem({"helena": _Helena(None), "lead": {"id": "l", "id_sessao_helena": "s"}}, {}))["motivo"] == "sem_anuncio"
    assert (await ex._buscar_origem({"helena": _Helena({}), "lead": {"id": "l", "id_sessao_helena": "s", "origem": {"campanha": "x"}}}, {}))["motivo"] == "ja_tem_origem"
