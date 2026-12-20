"""CacheQuente (11/12): entrega o guardado na hora, recalcula em segundo plano quando velho, `fresco` recalcula já,
limpar() apaga. E as frases de assinatura percebida na conversa (Equipe × IA e contratos do Placar)."""
import asyncio
import re
import time

import pytest

from app.gestao import cache_curto
from app.gestao.rotas_relatorios import ASSINOU_EQUIPE, ASSINOU_LEAD, NEGA_ASSINOU


@pytest.fixture(autouse=True)
def _ligado(monkeypatch):
    monkeypatch.setattr(cache_curto, "LIGADO", True)


def test_cache_quente_guarda_renova_e_limpa():
    async def rodar():
        c = cache_curto.CacheQuente(segundos=0.05)
        n = {"v": 0}

        async def calcular():
            n["v"] += 1
            return n["v"]
        assert await c.obter("k", calcular) == 1
        assert await c.obter("k", calcular) == 1            # guardado
        await asyncio.sleep(0.06)
        assert await c.obter("k", calcular) == 1            # velho: entrega o guardado e recalcula no fundo
        await asyncio.sleep(0.01)
        assert await c.obter("k", calcular) == 2
        assert await c.obter("k", calcular, fresco=True) == 3
        c.limpar()
        assert await c.obter("k", calcular) == 4
        if c._laco:
            c._laco.cancel()
    asyncio.run(rodar())


def test_cache_quente_um_calculo_por_vez():
    async def rodar():
        c = cache_curto.CacheQuente(segundos=60)
        n = {"v": 0}

        async def calcular():
            n["v"] += 1
            await asyncio.sleep(0.02)
            return n["v"]
        a, b = await asyncio.gather(c.obter("k", calcular), c.obter("k", calcular))
        assert a == b == 1 and n["v"] == 1
        if c._laco:
            c._laco.cancel()
    asyncio.run(rodar())


def _pg(padrao: str) -> str:
    # \m e \M (início/fim de palavra no Postgres) viram \b no Python, só para testar as frases aqui.
    return padrao.replace(r"\m", r"\b").replace(r"\M", r"\b")


def _assinou(autor: str, texto: str) -> bool:
    if re.search(_pg(NEGA_ASSINOU), texto, re.I):
        return False
    return bool(re.search(_pg(ASSINOU_LEAD if autor == "lead" else ASSINOU_EQUIPE), texto, re.I))


@pytest.mark.parametrize("autor,texto,esperado", [
    ("lead", "Assinei", True), ("lead", "já assinei doutor", True), ("lead", "Pronto, assinado", True),
    ("lead", "tá assinado já", True), ("lead", "assinado!", True),
    ("lead", "ainda não assinei", False), ("lead", "assinei?", False), ("lead", "vou assinar amanhã", False),
    ("lead", "não consegui assinar", False),
    # 11/12 (Gasparotto): carteira, rescisão, "me assinei" (machuquei) e descrição de imagem não são o contrato
    ("lead", "Nunca assinei carteira de trabalho", False), ("lead", "Assinei a rescisão dia 19 de dezembro", False),
    ("lead", "Eu trabalhei como carteira assinada", False), ("lead", "me assinei jogando bola", False),
    ("lead", "Usuário enviou uma imagem, descrição da imagem: documento assinado", False),
    ("lead", "Pronto já assinei demorou só na assinatura", True), ("lead", "Já está assinado senhora!", True),
    ("humano", "Recebi a assinatura, obrigado!", True), ("humano", "Contrato assinado com sucesso", True),
    ("humano", "Obrigado por assinar", True), ("humano", "Assim que o contrato for assinado eu te aviso", False),
    ("humano", "precisa assinar o contrato", False),
])
def test_frases_de_assinatura(autor, texto, esperado):
    assert _assinou(autor, texto) is esperado


def test_cache_quente_nao_entrega_valor_de_horas_atras():
    """20/12: com a pausa da madrugada, a primeira abertura da manhã mostrava o número da noite anterior."""
    async def rodar():
        c = cache_curto.CacheQuente(segundos=600)
        n = {"v": 0}

        async def calcular():
            n["v"] += 1
            return n["v"]
        assert await c.obter("k", calcular) == 1
        quando, valor = c._itens["k"]
        c._itens["k"] = (quando - 29 * 60, valor)
        assert await c.obter("k", calcular) == 1            # passou dos 10 min: entrega e renova no fundo
        await asyncio.sleep(0.05)
        assert n["v"] == 2
        quando, valor = c._itens["k"]
        c._itens["k"] = (quando - 31 * 60, valor)
        assert await c.obter("k", calcular) == 3            # mais de 30 min: calcula na hora
        if c._laco:
            c._laco.cancel()
    asyncio.run(rodar())
