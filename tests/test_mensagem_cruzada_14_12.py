"""Mensagem do lead que chega na pausa de digitação, depois da última conferência do turno (14/12, Coelho 3395d54d:
"Eu acho que foi 2004" chegou 1,5 s antes do envio e a IA perguntou a data de novo). A resposta não sai; o turno da
mensagem nova responde com tudo. Cortesia ("ok") não para o envio."""
from __future__ import annotations

from tests.test_pipeline import montar, webhook
from tests.test_turno import extrai, fala


def _injetar(atendimento, texto):
    original = atendimento._parar_o_envio
    feito = []

    async def chega_no_meio(lead):
        if not feito:
            feito.append(True)
            await atendimento.receber(webhook(texto))          # o lead manda enquanto a IA "digita"
        return await original(lead)

    atendimento._parar_o_envio = chega_no_meio


async def test_mensagem_nova_na_pausa_de_digitacao_segura_a_resposta():
    atendimento, repo, helena = montar({"extrator": extrai(), "etapa": fala("Em que mês e ano aconteceu o acidente?")})
    _injetar(atendimento, "Eu acho que foi 2004")
    await atendimento.receber(webhook("Boa noite"))
    await atendimento.aguardar_esperas()
    await atendimento.aguardar_esperas()
    turnos = list(repo.turnos.values())
    assert turnos[0]["contexto"]["envio_interrompido"]["motivo"] == "chegou_mensagem_nova"
    assert any(e["tipo"] == "envio_interrompido" for e in repo.eventos)
    # Só a resposta do turno que já viu as duas mensagens saiu.
    assert helena.enviadas == ["Em que mês e ano aconteceu o acidente?"]
    assert len(turnos) == 2


async def test_cortesia_na_pausa_nao_segura_a_resposta():
    atendimento, repo, helena = montar({"extrator": extrai(), "etapa": fala("Em que mês e ano aconteceu o acidente?")})
    _injetar(atendimento, "ok")
    await atendimento.receber(webhook("Boa noite"))
    await atendimento.aguardar_esperas()
    primeiro = next(iter(repo.turnos.values()))
    assert "envio_interrompido" not in primeiro["contexto"]
    assert helena.enviadas[0] == "Em que mês e ano aconteceu o acidente?"
