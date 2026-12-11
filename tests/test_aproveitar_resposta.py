"""Barreiras da auditoria de 11/12: resposta já paga não vai para o lixo à toa.

1. Lead manda só cortesia ("ok", "obrigado", 👍) enquanto a IA pensa: a resposta pronta vai assim mesmo.
2. Saída cortada: a 2ª tentativa muda (mais espaço e, no gpt-4, um pouco de temperatura) em vez de repetir igual.
"""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import memoria
from app.modelo import ModeloFalso, ModeloOpenAI, proxima_tentativa_cortada
from app.pipeline import so_cortesia
from tests.test_modelo import ESQUEMA, ClienteGptFalso, resposta_gpt
from tests.test_pipeline import montar, webhook
from tests.test_turno import extrai, fala


def _m(texto, tipo="texto", url=None):
    return SimpleNamespace(texto=texto, tipo=tipo, url_midia=url)


@pytest.mark.parametrize("texto", ["ok", "Ok!", "obrigado", "Muito obrigada 🙏", "👍", "??", "Tá bom", "Deus abençoe",
                                   "blz, valeu", "Fico no aguardo", "kkk", "Bom dia"])
def test_cortesia(texto):
    assert so_cortesia([_m(texto)])


@pytest.mark.parametrize("texto", ["sim", "não", "foi em 2022", "Tenho laudo da época", "Fala comigo amanhã",
                                   "ok mas e o valor?", "Colocou", ""])
def test_nao_e_cortesia(texto):
    assert not so_cortesia([_m(texto)])


def test_midia_nunca_e_cortesia():
    assert not so_cortesia([_m(None, tipo="audio", url="https://x/a.ogg")])
    assert not so_cortesia([_m("ok"), _m(None, tipo="imagem", url="https://x/i.jpg")])
    assert not so_cortesia([])


async def _rodar_com_mensagem_no_meio(texto_no_meio):
    atendimento, repo, helena = montar({})
    chamadas = {"n": 0}

    async def etapa(_sistema, _conteudo):
        chamadas["n"] += 1
        if chamadas["n"] == 1:                                      # durante a 1ª resposta, chega outra mensagem
            lead = next(iter(repo.leads.values()))
            await repo.gravar_mensagem(lead=lead, autor="lead", tipo="texto", texto=texto_no_meio,
                                       texto_extraido=None, url_midia=None,
                                       enviada_em=datetime.now(timezone.utc), id_externo="extra-1")
        return fala("Entendi. Ficou com alguma sequela?")

    atendimento.modelo = ModeloFalso({"extrator": extrai(), "etapa": etapa})
    await atendimento.receber(webhook("caí da moto"))
    await atendimento.aguardar_esperas()
    await asyncio.sleep(0)
    return atendimento, repo, helena, chamadas


async def test_cortesia_no_meio_aproveita_a_resposta_pronta():
    atendimento, repo, helena, chamadas = await _rodar_com_mensagem_no_meio("ok, obrigado")
    assert helena.enviadas == ["Entendi. Ficou com alguma sequela?"]
    assert [t["situacao"] for t in repo.turnos.values()] == ["respondido"]   # nada descartado, nada pago de novo
    assert chamadas["n"] == 1
    lead = next(iter(repo.leads.values()))
    assert await repo.mensagens_pendentes(lead.id) == []                    # o "ok" entrou no turno


async def test_mensagem_com_conteudo_no_meio_continua_refazendo():
    _, repo, helena, chamadas = await _rodar_com_mensagem_no_meio("esqueci: foi em 2022")
    assert len(helena.enviadas) == 1 and chamadas["n"] == 2
    assert [t["situacao"] for t in repo.turnos.values()] == ["descartado", "respondido"]


def test_proxima_tentativa_cortada():
    assert proxima_tentativa_cortada("extrator", "gpt-4.1-mini", None, 1500) == (3000, 0.3)
    assert proxima_tentativa_cortada("resumo_conversa", "gpt-4.1-mini", 0.2, 900) == (1800, 0.3)
    assert proxima_tentativa_cortada("etapa", "gpt-4.1", None, None) == (4000, 0.4)
    assert proxima_tentativa_cortada("etapa", "gpt-5-mini", None, 3000) == (4000, None)


async def test_saida_cortada_nao_repete_o_mesmo_pedido():
    cliente = ClienteGptFalso([resposta_gpt(parada="length"), resposta_gpt()])
    resultado = await ModeloOpenAI(cliente).gerar(papel="extrator", sistema="s", conteudo="c", esquema=ESQUEMA,
                                                  modelo="gpt-4.1-mini", esforco="low", max_tokens=1500)
    assert resultado.dados == {"ok": True}
    primeiro, segundo = cliente.pedidos
    assert (primeiro["temperature"], primeiro["max_completion_tokens"]) == (0, 1500)
    assert (segundo["temperature"], segundo["max_completion_tokens"]) == (0.3, 3000)


async def test_saida_invalida_repete_igual():
    cliente = ClienteGptFalso([resposta_gpt(texto="não é json"), resposta_gpt()])
    await ModeloOpenAI(cliente).gerar(papel="extrator", sistema="s", conteudo="c", esquema=ESQUEMA,
                                      modelo="gpt-4.1-mini", esforco="low", max_tokens=1500)
    assert [p["max_completion_tokens"] for p in cliente.pedidos] == [1500, 1500]


def test_ficha_da_memoria_tem_espaco_para_220_palavras():
    assert memoria.MAX_TOKENS >= 900
