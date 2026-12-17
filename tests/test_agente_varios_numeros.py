"""Um agente para vários números (migração 031, dono 17/12, Sousa & Costa). O número extra acha o mesmo agente, o lead
fica no número em que escreveu, o número sai da lista de livres e não pode ir para outro agente. Tirar o extra: a IA
para de responder nele. Só roda com AGENTESIA_TESTE_PG_URL (banco local). A Helena é simulada.
"""

import uuid

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)
from tests.test_lixeira_solta_numero import _disponivel, _escritorio, _payload, _produto, pytestmark  # noqa: F401


async def test_numero_extra_atende_com_o_mesmo_agente(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, zapi, oficial = await _escritorio(cliente, pool, "Vários números", "token-bom-" + uuid.uuid4().hex[:8])
    id_p, agentes = await _produto(cliente, h, "Auxílio")
    ativado = await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))
    assert ativado.status_code == 200, ativado.text
    id_agente = ativado.json()["id_agente"]
    assert await banco.agente_do_canal(oficial["id"]) is None

    lidos = (await cliente.get(f"/api/agentes/{id_agente}/numeros", headers=h)).json()
    assert lidos["principal"]["id"] == zapi["id"] and lidos["extras"] == []
    assert oficial["id"] in {n["id"] for n in lidos["livres"]}

    salvo = await cliente.put(f"/api/agentes/{id_agente}/numeros", headers=h, json={"ids": [oficial["id"], zapi["id"]]})
    assert salvo.status_code == 200, salvo.text
    assert [n["id"] for n in salvo.json()["extras"]] == [oficial["id"]]          # o principal não vira extra
    assert not await _disponivel(cliente, h, oficial)
    agente = await banco.agente_do_canal(oficial["id"])
    assert agente is not None and agente.id == id_agente
    extras = (await cliente.get(f"/api/agentes/{id_agente}", headers=h)).json()["numeros_extras"]
    assert [x["id"] for x in extras] == [oficial["id"]]

    # O lead que escreveu no número extra fica nele, com este agente, e o envio enxerga o agente.
    escritorio = await banco.escritorio(esc)
    lead = await banco.achar_ou_criar_lead(escritorio=escritorio, canal=await banco.canal(oficial["id"]), agente=agente,
                                           telefone="55119" + str(uuid.uuid4().int)[:8], id_sessao="sessao-extra")
    assert lead.id_canal == oficial["id"] and lead.id_agente == id_agente
    assert (await banco.situacao_para_enviar(lead.id))["situacao_agente"] is not None

    # Outro agente não pega o número extra como principal (nem como extra).
    id_p2, agentes2 = await _produto(cliente, h, "BPC")
    outro = await cliente.post(f"/api/produtos-ativados/{id_p2}/ativar", headers=h, json=_payload(agentes2, oficial))
    assert outro.status_code == 409, outro.text

    # Tirar o extra: o número volta a ficar livre e sem agente.
    tirado = await cliente.put(f"/api/agentes/{id_agente}/numeros", headers=h, json={"ids": []})
    assert tirado.status_code == 200 and tirado.json()["extras"] == []
    assert await _disponivel(cliente, h, oficial)
    assert await pool.fetchval("select count(*) from agentesia_agente_canais where id_agente = $1::uuid", id_agente) == 0


async def test_numero_de_outro_escritorio_ou_principal_de_outro_agente_e_recusado(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, zapi, oficial = await _escritorio(cliente, pool, "Recusa A", "token-bom-" + uuid.uuid4().hex[:8])
    _esc2, _h2, zapi_b, _oficial_b = await _escritorio(cliente, pool, "Recusa B", "token-bom-" + uuid.uuid4().hex[:8])
    id_p, agentes = await _produto(cliente, h, "Auxílio")
    id_agente = (await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))).json()["id_agente"]
    id_p2, agentes2 = await _produto(cliente, h, "BPC")
    ativado2 = await cliente.post(f"/api/produtos-ativados/{id_p2}/ativar", headers=h, json=_payload(agentes2, oficial))
    assert ativado2.status_code == 200, ativado2.text

    de_fora = await cliente.put(f"/api/agentes/{id_agente}/numeros", headers=h, json={"ids": [zapi_b["id"]]})
    assert de_fora.status_code == 400
    do_outro = await cliente.put(f"/api/agentes/{id_agente}/numeros", headers=h, json={"ids": [oficial["id"]]})
    assert do_outro.status_code == 409
    assert await pool.fetchval("select count(*) from agentesia_agente_canais where id_agente = $1::uuid", id_agente) == 0
