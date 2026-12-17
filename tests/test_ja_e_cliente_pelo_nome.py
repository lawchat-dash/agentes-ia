"""Dono, 17/12 (Sousa & Costa, "cliente HERNANI MARCOS DOS SANTOS - AUXILIO ACIDENTE"): contato salvo na plataforma
com o nome "cliente ..." já fechou com o escritório. A IA não responde, desliga (etiqueta e nota) e a equipe recebe o
aviso de "Cliente antigo". Vale para todos os escritórios."""

from app.pipeline import contato_salvo_como_cliente
from tests.test_pipeline import SIMPLES, montar, webhook

LEAD = "5531986642904"


def test_nome_salvo_como_cliente():
    assert contato_salvo_como_cliente("cliente HERNANI MARCOS DOS SANTOS - AUXILIO ACIDENTE")
    assert contato_salvo_como_cliente("Cliente - Maria")
    assert contato_salvo_como_cliente("CLIENTE: João")
    assert contato_salvo_como_cliente("🟢 Cliente Ana")
    assert not contato_salvo_como_cliente("Clientela Souza")
    assert not contato_salvo_como_cliente("Maria cliente")
    assert not contato_salvo_como_cliente(None)


async def test_contato_salvo_como_cliente_nao_recebe_resposta_e_a_ia_desliga():
    atendimento, repo, helena = montar(SIMPLES, numeros_teste=(LEAD,))
    corpo = webhook("Boa tarde", de=LEAD)
    corpo["content"]["contact"] = {"name": "cliente HERNANI MARCOS DOS SANTOS - AUXILIO ACIDENTE"}
    resultado = await atendimento.receber(corpo)
    await atendimento.aguardar_esperas()
    assert resultado.get("motivo") == "ja_e_cliente"
    assert helena.enviadas == []
    lead = next(l for l in repo.leads.values() if LEAD in str(l.telefone))
    assert lead.estado == "pausado"


async def test_contato_comum_segue_normal():
    atendimento, repo, helena = montar(SIMPLES, numeros_teste=(LEAD,))
    corpo = webhook("Boa tarde", de=LEAD)
    corpo["content"]["contact"] = {"name": "Hernani Marcos"}
    await atendimento.receber(corpo)
    await atendimento.aguardar_esperas()
    assert len(helena.enviadas) >= 1
