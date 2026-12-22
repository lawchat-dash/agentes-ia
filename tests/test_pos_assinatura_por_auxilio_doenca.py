"""Vídeo pós-assinatura por caso (Kamilla Lacerda, 27/11): quem não recebeu auxílio-doença recebe outro vídeo, e o texto só
sai depois do vídeo."""
import asyncio

import pytest

from app.acoes import Executor

CONFIG = {"midia_pos_assinatura": {"url": "https://x.co/1.mp4"},
          "midia_pos_assinatura_sem_auxilio_doenca": {"url": "https://x.co/2.mp4"}}


def _executor(fatos):
    ex = Executor.__new__(Executor)

    async def ler(id_lead, ate=None):
        if isinstance(fatos, Exception):
            raise fatos
        return fatos
    ex._fatos_do_lead = ler
    return ex


@pytest.mark.parametrize("config,fatos,esperado", [
    (CONFIG, {"auxilio_doenca": "nao"}, "https://x.co/2.mp4"),
    (CONFIG, {"auxilio_doenca": "sim"}, None),
    (CONFIG, {}, None),                                                     # sem resposta: a mídia de sempre
    (CONFIG, RuntimeError("banco"), None),
    ({"midia_pos_assinatura": {"url": "https://x.co/1.mp4"}}, {"auxilio_doenca": "nao"}, None),      # os outros escritórios
    ({"midia_pos_assinatura_sem_auxilio_doenca": {"url": None}}, {"auxilio_doenca": "nao"}, None),
])
def test_video_de_quem_nao_recebeu_auxilio_doenca(config, fatos, esperado):
    assert asyncio.run(_executor(fatos)._midia_sem_auxilio_doenca(config, {"id": "l1"})) == esperado


def test_texto_espera_o_video_chegar():
    assert Executor._espera_da_midia(None) == 0
    assert Executor._espera_da_midia("https://x.co/a.ogg") == 0.05
    assert Executor._espera_da_midia("https://x.co/a.MP4?token=1") == 0.5
