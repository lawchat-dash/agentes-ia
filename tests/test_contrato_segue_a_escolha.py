"""A função de contrato do agente segue a ESCOLHA feita no produto, não só a ZapSign do escritório (13/12).

Auditoria da ativação: o agente nascia com o contrato ligado sempre que o escritório tinha a ZapSign conectada, mesmo
com "Seguir sem contrato por enquanto", e gerava o contrato com o modelo padrão do escritório (o de OUTRO produto).
E todo salvar do produto regravava a função com a situação da ZapSign naquele instante.

- usar_contrato False na ativação: o agente nasce sem contrato.
- Salvar o produto de novo não religa nem desliga (quem desligou em Agente > Funções continua desligado; "a ZapSign não
  respondeu" na hora do salvar não desliga o contrato de quem tinha).
- Salvar o contrato do produto liga a função; "Não usar contrato neste agente" desliga na hora.
Só roda com AGENTESIA_TESTE_PG_URL (banco local). A Helena é simulada.
"""

import os
import uuid

import pytest

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)
from tests.test_lixeira_solta_numero import _escritorio, _payload, _produto

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


async def _contrato(pool, id_agente) -> bool:
    return await pool.fetchval(
        "select coalesce((config->'funcoes'->>'contrato_zapsign')::boolean, false) from agentesia_agentes where id = $1::uuid", id_agente)


async def test_contrato_do_agente_segue_a_escolha_do_produto(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, zapi, oficial = await _escritorio(cliente, pool, "Contrato escolha", "token-bom-" + uuid.uuid4().hex[:8])

    # Produto A: contrato próprio salvo antes de ativar. Quem não manda a escolha (painel antigo) segue a ZapSign.
    id_a, agentes_a = await _produto(cliente, h, "Auxílio")
    assert (await cliente.put(f"/api/integracoes/zapsign/produtos/{id_a}", headers=h,
                              json={"id_modelo": "modelo-a", "nome": "Contrato A"})).status_code == 200
    ativado_a = await cliente.post(f"/api/produtos-ativados/{id_a}/ativar", headers=h, json=_payload(agentes_a, zapi))
    assert ativado_a.status_code == 200, ativado_a.text
    agente_a = ativado_a.json()["id_agente"]
    assert await _contrato(pool, agente_a) is True

    # Produto B: "Seguir sem contrato por enquanto". O escritório tem a ZapSign conectada e o modelo padrão é o do A:
    # o agente do B nasce SEM contrato (antes nascia com, e o lead do B recebia o contrato do A).
    id_b, agentes_b = await _produto(cliente, h, "BPC")
    ativado_b = await cliente.post(f"/api/produtos-ativados/{id_b}/ativar", headers=h,
                                   json=_payload(agentes_b, oficial, usar_contrato=False))
    assert ativado_b.status_code == 200, ativado_b.text
    agente_b = ativado_b.json()["id_agente"]
    assert await _contrato(pool, agente_b) is False
    # A escolha não fica no payload guardado para reenviar (o agente que já existe manda).
    guardado = await pool.fetchval("select rascunho->'payload_ativacao' ? 'usar_contrato' from agentesia_produtos_ativados where id = $1::uuid", id_b)
    assert guardado is False

    # Salvar o produto de novo (sem a escolha) não religa.
    assert (await cliente.post(f"/api/produtos-ativados/{id_b}/sincronizar", headers=h, json=_payload(agentes_b, oficial))).status_code == 200
    assert await _contrato(pool, agente_b) is False

    # O contrato do B é salvo na tela do produto: a função liga junto, e o salvar seguinte mantém.
    assert (await cliente.put(f"/api/integracoes/zapsign/produtos/{id_b}", headers=h,
                              json={"id_modelo": "modelo-b", "nome": "Contrato B"})).status_code == 200
    assert await _contrato(pool, agente_b) is True
    assert (await cliente.post(f"/api/produtos-ativados/{id_b}/sincronizar", headers=h, json=_payload(agentes_b, oficial))).status_code == 200
    assert await _contrato(pool, agente_b) is True

    # Desligado em Agente > Funções: o salvar do produto não religa.
    await pool.execute("update agentesia_agentes set config = jsonb_set(config, '{funcoes,contrato_zapsign}', 'false') where id = $1::uuid", agente_b)
    assert (await cliente.post(f"/api/produtos-ativados/{id_b}/sincronizar", headers=h, json=_payload(agentes_b, oficial))).status_code == 200
    assert await _contrato(pool, agente_b) is False

    # "A ZapSign não respondeu" na hora do salvar: quem tinha contrato continua com ele (a conferência é que acusa).
    await pool.execute("update agentesia_integracoes set situacao = 'erro' where id_escritorio = $1::uuid and tipo = 'zapsign'", esc)
    assert (await cliente.post(f"/api/produtos-ativados/{id_a}/sincronizar", headers=h, json=_payload(agentes_a, zapi))).status_code == 200
    assert await _contrato(pool, agente_a) is True
    assert (await cliente.post(f"/api/produtos-ativados/{id_a}/sincronizar", headers=h,
                               json=_payload(agentes_a, zapi, usar_contrato=True))).status_code == 200
    assert await _contrato(pool, agente_a) is True
    # Sem a ZapSign conectada, a escolha "com contrato" não liga quem estava sem.
    assert (await cliente.post(f"/api/produtos-ativados/{id_b}/sincronizar", headers=h,
                               json=_payload(agentes_b, oficial, usar_contrato=True))).status_code == 200
    assert await _contrato(pool, agente_b) is False
    await pool.execute("update agentesia_integracoes set situacao = 'ok' where id_escritorio = $1::uuid and tipo = 'zapsign'", esc)
    assert (await cliente.post(f"/api/produtos-ativados/{id_b}/sincronizar", headers=h,
                               json=_payload(agentes_b, oficial, usar_contrato=True))).status_code == 200
    assert await _contrato(pool, agente_b) is True
    # E a escolha "sem contrato" numa atualização (guia: voltou ao passo do contrato) desliga.
    assert (await cliente.post(f"/api/produtos-ativados/{id_b}/sincronizar", headers=h,
                               json=_payload(agentes_b, oficial, usar_contrato=False))).status_code == 200
    assert await _contrato(pool, agente_b) is False

    # "Não usar contrato neste agente" (a tela grava enabled=false na linha do produto): vale na hora para o agente.
    ligada = {"zapsign": {"enabled": True, "template_id": "modelo-a", "templates": []}}
    assert (await cliente.patch(f"/api/produtos-ativados/{id_a}", headers=h, json={"integracoes": ligada})).status_code == 200
    assert await _contrato(pool, agente_a) is True                      # gravar "ligada" não muda nada sozinho
    assert (await cliente.patch(f"/api/produtos-ativados/{id_a}", headers=h, json={"integracoes": {"zapsign": {"enabled": False}}})).status_code == 200
    assert await _contrato(pool, agente_a) is False
    # O resto do config do agente fica como estava.
    funcoes = await pool.fetchval("select config->'funcoes'->>'buscar_cep' from agentesia_agentes where id = $1::uuid", agente_a)
    assert funcoes == "true"
