"""Turno que tropeça no banco (auditoria de 20/12): o lead não fica sem resposta nem recebe em dobro."""

import asyncio

import pytest

from app.banco.postgres import BancoOcupado
from tests.test_pipeline import SIMPLES, montar, webhook


async def _tentar_de_novo_ja(atendimento, id_lead):
    """A nova tentativa de 1 minuto, sem esperar o minuto."""
    if (tarefa := atendimento._esperas.get(id_lead)) is not None:
        tarefa.cancel()
        await asyncio.gather(tarefa, return_exceptions=True)
    atendimento._prazos.clear()
    atendimento._agendar(id_lead, 0)
    await atendimento.aguardar_esperas()


async def _primeiro_turno(atendimento):
    await atendimento.receber(webhook("oi, sofri um acidente"))
    await asyncio.sleep(0.3)                             # o turno roda e quebra; a nova tentativa fica para daqui a 1 min
    return next(iter(atendimento.repo.leads))


@pytest.mark.parametrize("erro", [BancoOcupado("pool cheio"), TimeoutError("consulta passou de 15 s")])
async def test_aperto_do_banco_antes_do_envio_e_tentado_de_novo(erro):
    atendimento, repo, helena = montar(SIMPLES)
    original, caiu = repo.canal, []

    async def canal(id_canal):                           # depois de as mensagens entrarem no turno e antes de enviar
        if not caiu:
            caiu.append(1)
            raise erro
        return await original(id_canal)
    repo.canal = canal
    id_lead = await _primeiro_turno(atendimento)
    assert caiu and helena.enviadas == []
    assert len(await repo.mensagens_pendentes(id_lead)) == 1       # a mensagem voltou a esperar
    assert not [a for a in repo.acoes if a["tipo"] == "nota"]        # e a equipe não recebeu "a IA não respondeu"
    await _tentar_de_novo_ja(atendimento, id_lead)
    assert helena.enviadas == ["Oi! Me conta o que aconteceu?"]
    assert id_lead not in atendimento._passageiros


async def test_aperto_do_banco_depois_do_envio_nao_responde_em_dobro():
    atendimento, repo, helena = montar(SIMPLES)
    original, caiu = repo.atualizar_lead, []

    async def atualizar(id_lead, **campos):
        if "ultima_resposta_ia_em" in campos and not caiu:
            caiu.append(1)
            raise BancoOcupado("pool cheio")
        return await original(id_lead, **campos)
    repo.atualizar_lead = atualizar
    id_lead = await _primeiro_turno(atendimento)
    assert caiu and len(helena.enviadas) == 1
    await _tentar_de_novo_ja(atendimento, id_lead)
    assert len(helena.enviadas) == 1


async def test_banco_fora_ate_para_registrar_o_erro_nao_mata_a_espera_do_lead():
    """Com a tarefa morta e o prazo marcado, a varredura pulava o lead e ele ficava mudo até o próximo reinício."""
    atendimento, repo, helena = montar(SIMPLES)
    await atendimento.receber(webhook("oi"))
    id_lead = next(iter(repo.leads))
    original, caiu = atendimento.processar, []

    async def processar(id_do_lead, modo=None):
        if not caiu:
            caiu.append(1)
            atendimento._agendar(id_do_lead, 0)          # mensagem nova chegou durante o turno
            raise BancoOcupado("pool cheio")
        return await original(id_do_lead, modo)
    atendimento.processar = processar
    ler, leu = repo.lead, []

    async def lead(id_do_lead):
        if not leu:
            leu.append(1)
            raise BancoOcupado("pool cheio")
        return await ler(id_do_lead)
    repo.lead = lead
    await atendimento.aguardar_esperas()
    assert caiu and leu and id_lead not in atendimento._prazos
    assert len(helena.enviadas) == 1


async def test_erro_do_banco_que_se_repete_para_com_evento_e_nota():
    """O contador era zerado logo antes do ponto que falhava: um turno pago por minuto, para sempre, sem ninguém saber."""
    atendimento, repo, helena = montar(SIMPLES)
    atendimento.ESPERA_BANCO_S = 0.01

    async def canal(_id):
        raise BancoOcupado("pool cheio")
    repo.canal = canal
    await atendimento.receber(webhook("oi, sofri um acidente"))
    await asyncio.wait_for(atendimento.aguardar_esperas(), 20)
    assert helena.enviadas == [] and len(repo.turnos) == atendimento.TENTATIVAS_BANCO + 1
    assert [e["tipo"] for e in repo.eventos].count("erro_no_turno") == 1
    assert [a for a in repo.acoes if a["tipo"] == "nota" and "responda manualmente" in a["dados"]["texto"]]


async def _banco_cai_depois_do_envio(vezes):
    atendimento, repo, helena = montar(SIMPLES)
    atendimento.ESPERAS_GRAVAR_S = (0.01, 0.01)
    original, caiu, contratos = repo.atualizar_lead, [], []

    async def atualizar(id_lead, **campos):
        if "ultima_resposta_ia_em" in campos and len(caiu) < vezes:
            caiu.append(1)
            raise BancoOcupado("pool cheio")
        return await original(id_lead, **campos)

    async def contrato(*_a, **_k):
        contratos.append(1)
    repo.atualizar_lead, atendimento._acoes_do_contrato = atualizar, contrato
    await _primeiro_turno(atendimento)
    return repo, helena, contratos, list(repo.turnos.values())[-1]


async def test_tropeco_do_banco_depois_do_envio_nao_perde_o_resto_do_turno():
    repo, helena, contratos, turno = await _banco_cai_depois_do_envio(2)
    assert len(helena.enviadas) == 1 and contratos and turno["situacao"] == "respondido"


async def test_banco_fora_depois_do_envio_avisa_a_equipe():
    repo, helena, _contratos, turno = await _banco_cai_depois_do_envio(99)
    assert len(helena.enviadas) == 1 and turno["motivo"] == "erro_interno:BancoOcupado"
    assert "erro_no_turno" in [e["tipo"] for e in repo.eventos]
    [nota] = [a["dados"]["texto"] for a in repo.acoes if a["tipo"] == "nota" and "⚠️" in a["dados"]["texto"]]
    assert "A resposta da IA saiu" in nota               # não manda a equipe responder de novo


async def test_mensagem_travada_no_banco_avisa_e_nao_vira_laco_de_turnos():
    """marcar_no_turno falha sempre (linha travada): o evento e a nota saem e a varredura não recomeça a cada minuto."""
    atendimento, repo, helena = montar(SIMPLES)
    atendimento.ESPERA_BANCO_S = 0.01

    async def marcar(*_a):
        raise TimeoutError("linha travada")
    repo.marcar_no_turno = marcar
    await atendimento.receber(webhook("oi, sofri um acidente"))
    await asyncio.wait_for(atendimento.aguardar_esperas(), 20)
    for _ in range(4):
        await atendimento.retomar_pendentes()
        await asyncio.wait_for(atendimento.aguardar_esperas(), 20)
    id_lead = next(iter(repo.leads))
    assert helena.enviadas == [] and len(repo.turnos) == atendimento.TENTATIVAS_BANCO + 1
    assert [e["tipo"] for e in repo.eventos].count("erro_no_turno") == 1
    assert [a for a in repo.acoes if a["tipo"] == "nota" and "responda manualmente" in a["dados"]["texto"]]
    assert await repo.responder_apos(id_lead) is None and await repo.mensagens_pendentes(id_lead)   # o vigia ainda a acha
