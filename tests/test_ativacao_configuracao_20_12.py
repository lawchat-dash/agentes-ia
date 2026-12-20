"""Defeitos de ativação e configuração achados na revisão de 20/12: a tela e o banco contavam histórias diferentes.

Só roda com AGENTESIA_TESTE_PG_URL (banco local). A Helena é simulada.
"""

import json
import uuid

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)
from tests.test_lixeira_solta_numero import _disponivel, _escritorio, _payload, _produto, pytestmark  # noqa: F401


async def _ativado(ambiente, nome):  # noqa: F811
    cliente, simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, zapi, oficial = await _escritorio(cliente, banco._pool, f"{nome} {uuid.uuid4().hex[:4]}", "token-bom-" + uuid.uuid4().hex[:8])
    id_produto, agentes = await _produto(cliente, h, nome)
    ativado = await cliente.post(f"/api/produtos-ativados/{id_produto}/ativar", headers=h, json=_payload(agentes, zapi, usar_contrato=False))
    assert ativado.status_code == 200, ativado.text
    return cliente, banco._pool, esc, h, zapi, oficial, id_produto, agentes, ativado.json()["id_agente"]


async def _status(cliente, h, id_produto):
    return (await cliente.get(f"/api/produtos-ativados/{id_produto}", headers=h)).json()["status"]


async def test_ligar_e_pausar_pela_ativacao_muda_o_cartao_do_produto(ambiente):  # noqa: F811
    cliente, _pool, _esc, h, _zapi, _oficial, id_produto, _agentes, id_agente = await _ativado(ambiente, "Cartão")
    assert await _status(cliente, h, id_produto) == "ativo"
    r = await cliente.post(f"/api/agentes/{id_agente}/ativacao", headers=h, json={"situacao": "pausado"})
    assert r.status_code == 200, r.text
    assert await _status(cliente, h, id_produto) == "pausado"
    r = await cliente.post(f"/api/agentes/{id_agente}/ativacao", headers=h, json={"situacao": "ativo", "modo": "producao"})
    assert r.status_code == 200, r.text
    assert await _status(cliente, h, id_produto) == "ativo"
