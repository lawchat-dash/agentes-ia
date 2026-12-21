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


async def test_trocar_o_modelo_na_ativacao_chega_nas_etapas(ambiente):  # noqa: F811
    cliente, pool, _esc, h, _zapi, _oficial, _id, _agentes, id_agente = await _ativado(ambiente, "Modelo")
    extrator = json.loads(await pool.fetchval("select config->'modelos' from agentesia_agentes where id = $1::uuid", id_agente))["extrator"]

    async def etapas():
        return {r["codigo"]: r["modelo"] for r in await pool.fetch(
            "select codigo, modelo from agentesia_agente_etapas where id_agente = $1::uuid", id_agente)}

    antes = await etapas()
    # Salvar outra coisa (a tela manda o modelo junto) não mexe em modelo nenhum.
    assert (await cliente.patch(f"/api/agentes/{id_agente}", headers=h, json={"nome": "Lia", "modelo": "gpt-6-luna"})).status_code == 200
    assert await etapas() == antes
    modelos = json.loads(await pool.fetchval("select config->'modelos' from agentesia_agentes where id = $1::uuid", id_agente))
    assert modelos["extrator"] == extrator
    # Outro modelo mandado por uma tela antiga não entra.
    assert (await cliente.patch(f"/api/agentes/{id_agente}", headers=h, json={"modelo": "gpt-4.1-mini"})).status_code == 200
    assert set((await etapas()).values()) == {"gpt-6-luna"}      # 21/12 (dono): tela antiga também grava o Luna


async def test_numero_trocado_na_ativacao_aparece_no_produto(ambiente):  # noqa: F811
    cliente, _pool, _esc, h, zapi, oficial, id_produto, _agentes, id_agente = await _ativado(ambiente, "Número")
    r = await cliente.patch(f"/api/agentes/{id_agente}", headers=h, json={"id_canal": oficial["id"]})
    assert r.status_code == 200, r.text
    assert (await cliente.get(f"/api/produtos-ativados/{id_produto}", headers=h)).json()["numero_ia"] == oficial["numero"]
    assert await _disponivel(cliente, h, zapi) and not await _disponivel(cliente, h, oficial)


async def test_agente_sem_numero_diz_que_falta_escolher(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Sem número", "token-bom-" + uuid.uuid4().hex[:8])
    id_produto, agentes = await _produto(cliente, h, "Sem número")
    ativado = await cliente.post(f"/api/produtos-ativados/{id_produto}/ativar", headers=h, json={"nome": "Júlia", "agentes": agentes, "usar_contrato": False})
    assert ativado.status_code == 200, ativado.text
    r = await cliente.post(f"/api/agentes/{ativado.json()['id_agente']}/ativacao", headers=h, json={"situacao": "ativo", "modo": "producao"})
    assert r.status_code == 409 and "sem número" in r.json()["detail"]


async def test_preparacao_nao_apaga_o_que_foi_salvo_no_meio(ambiente, monkeypatch):  # noqa: F811
    cliente, pool, _esc, h, _zapi, _oficial, _id, _agentes, id_agente = await _ativado(ambiente, "Meio")
    from app.gestao import ativacao
    original = ativacao.preparar

    async def lenta(**kw):
        resultado = await original(**kw)          # enquanto a LawChat responde, outra tela salva a FAQ
        await pool.execute(
            """update agentesia_agentes set config = jsonb_set(config, '{conhecimento,faq}', '[{"pergunta": "Onde fica?", "resposta": "Centro"}]')
               where id = $1::uuid""", id_agente)
        return resultado
    monkeypatch.setattr(ativacao, "preparar", lenta)
    assert (await cliente.post(f"/api/agentes/{id_agente}/ativacao/preparar", headers=h)).status_code == 200
    agente = (await cliente.get(f"/api/agentes/{id_agente}", headers=h)).json()
    assert agente["conhecimento"]["faq"][0]["pergunta"] == "Onde fica?" and agente["ultima_preparacao"]["passos"]


async def test_lixeira_solta_tambem_os_numeros_extras(ambiente):  # noqa: F811
    cliente, _pool, _esc, h, zapi, oficial, id_produto, _agentes, id_agente = await _ativado(ambiente, "Extras")
    assert (await cliente.put(f"/api/agentes/{id_agente}/numeros", headers=h, json={"ids": [oficial["id"]]})).status_code == 200
    assert not await _disponivel(cliente, h, oficial)
    assert (await cliente.patch(f"/api/produtos-ativados/{id_produto}", headers=h, json={"excluido_em": "agora"})).status_code == 200
    assert await _disponivel(cliente, h, zapi) and await _disponivel(cliente, h, oficial)


async def test_ativar_o_que_nasceu_pausado_liga_o_agente(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, zapi, _oficial = await _escritorio(cliente, banco._pool, "Depois", "token-bom-" + uuid.uuid4().hex[:8])
    id_produto, agentes = await _produto(cliente, h, "Depois")
    url = f"/api/produtos-ativados/{id_produto}/ativar"
    r = await cliente.post(url, headers=h, json=_payload(agentes, zapi, usar_contrato=False, ativar_imediatamente=False))
    assert r.status_code == 200, r.text
    agente = f"/api/agentes/{r.json()['id_agente']}"
    assert (await cliente.get(agente, headers=h)).json()["situacao"] == "pausado" and await _status(cliente, h, id_produto) == "rascunho"
    r = await cliente.post(url, headers=h, json=_payload(agentes, zapi, usar_contrato=False))
    assert r.status_code == 200, r.text
    assert await _status(cliente, h, id_produto) == "ativo"
    assert (await cliente.get(agente, headers=h)).json()["situacao"] == "ativo"


async def test_token_recusado_nao_derruba_a_conta_conectada(ambiente, monkeypatch):  # noqa: F811
    import httpx

    from tests.test_zapsign_aviso_assinatura import _simular_zapsign
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    bom = "token-bom-" + uuid.uuid4().hex[:8]
    esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Token", bom)
    r = await cliente.put("/api/integracoes/helena", headers=h, json={"token": "token-ruim-" + uuid.uuid4().hex[:8]})
    assert r.status_code == 502 and "recusou o token" in r.json()["detail"] and "continua em uso" in r.json()["detail"]
    antes = (await cliente.get("/api/integracoes", headers=h)).json()["integracoes"]
    assert antes["helena"]["situacao"] == "ok" and antes["helena"]["final_segredo"] == bom[-4:]

    async def segredo(tipo):
        return await banco._pool.fetchval(
            """select s.decrypted_secret from agentesia_integracoes i join vault.decrypted_secrets s on s.id = i.id_segredo_vault
               where i.id_escritorio = $1::uuid and i.tipo = $2""", esc, tipo)
    assert await segredo("helena") == bom
    zap = await segredo("zapsign")
    _simular_zapsign(monkeypatch, lambda p: httpx.Response(403, text="forbidden"))
    r = await cliente.put("/api/integracoes/zapsign", headers=h, json={"token": "token-errado-123"})
    assert r.status_code == 400 and "continua em uso" in r.json()["detail"]
    assert await segredo("zapsign") == zap
    assert (await cliente.get("/api/integracoes", headers=h)).json()["integracoes"]["zapsign"]["situacao"] == "ok"


async def test_trocar_o_painel_do_crm_nao_deixa_as_colunas_do_antigo(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Painel", "token-bom-" + uuid.uuid4().hex[:8])
    await banco._pool.execute(
        """insert into agentesia_integracoes (id_escritorio, tipo, situacao, config) values ($1::uuid, 'crm', 'ok',
           '{"id_painel": "painel-velho", "etapas_por_tipo": {"SDR": "v1", "COMERCIAL": "v2", "CONTRATO": "v3"}}')""", esc)
    assert (await cliente.put("/api/integracoes/crm", headers=h, json={"id_painel": "nao-existe"})).status_code == 404
    r = await cliente.put("/api/integracoes/crm", headers=h, json={"id_painel": "painel-1", "titulo_painel": "Comercial"})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["etapas_por_tipo"] == {"SDR": "s1", "COMERCIAL": "s2"}


async def test_painel_do_crm_sem_coluna_reconhecida_e_recusado(ambiente, monkeypatch):  # noqa: F811
    from app.canal import helena_conta
    cliente, _simulada, email_admin, banco = ambiente
    certo = {"id": "A", "titulo": "Comercial IA", "tipo": "SALE", "etapas": [{"id": "s1", "titulo": "SDR"}, {"id": "s2", "titulo": "Comercial"}]}
    sem = {"id": "B", "titulo": "Financeiro", "tipo": "SALE", "etapas": [{"id": "x1", "titulo": "Boletos"}]}

    async def paineis(self):
        return [certo, sem]
    monkeypatch.setattr(helena_conta.HelenaConta, "paineis", paineis)
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Sem coluna", "token-bom-" + uuid.uuid4().hex[:8])
    await banco._pool.execute(
        """insert into agentesia_integracoes (id_escritorio, tipo, situacao, config) values ($1::uuid, 'crm', 'ok',
           '{"id_painel": "A", "etapas_por_tipo": {"SDR": "s1", "COMERCIAL": "s2"}}')""", esc)

    async def config():
        return (await cliente.get("/api/integracoes", headers=h)).json()["integracoes"]["crm"]["config"]
    # A -> B sem colunas: recusa com aviso e o A continua inteiro.
    r = await cliente.put("/api/integracoes/crm", headers=h, json={"id_painel": "B", "titulo_painel": "Financeiro"})
    assert r.status_code == 400 and "Financeiro" in r.json()["detail"] and "continua em uso" in r.json()["detail"]
    assert await config() == {"id_painel": "A", "etapas_por_tipo": {"SDR": "s1", "COMERCIAL": "s2"}}
    # Conta que já tinha ficado no B com o mapa vazio: voltar ao A religa.
    await banco._pool.execute(
        """update agentesia_integracoes set config = '{"id_painel": "B", "etapas_por_tipo": {}}' where id_escritorio = $1::uuid and tipo = 'crm'""", esc)
    r = await cliente.put("/api/integracoes/crm", headers=h, json={"id_painel": "A", "titulo_painel": "Comercial IA"})
    assert r.status_code == 200, r.text
    assert (await config())["id_painel"] == "A" and (await config())["etapas_por_tipo"] == {"SDR": "s1", "COMERCIAL": "s2"}


async def test_numero_de_teste_invalido_nao_deixa_agente_criado(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, zapi, _oficial = await _escritorio(cliente, banco._pool, "Inválido", "token-bom-" + uuid.uuid4().hex[:8])
    corpo = {"nome": "Júlia", "id_canal": zapi["id"], "numeros_teste": ["98888-7777"]}
    assert (await cliente.post("/api/agentes", headers=h, json=corpo)).status_code == 400
    assert (await cliente.get("/api/agentes", headers=h)).json() == []
    assert (await cliente.post("/api/agentes", headers=h, json={**corpo, "numeros_teste": ["(11) 98888-7777"]})).status_code == 200


async def test_conta_cancelada_nao_entra_com_senha(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Cancelada", "token-bom-" + uuid.uuid4().hex[:8])
    email = f"gestor-{uuid.uuid4().hex[:6]}@x.com"
    criado = (await cliente.post("/api/escritorio/usuarios", headers=h, json={"email": email, "nome": "Gestor"})).json()
    corpo = {"email": email, "senha": criado["senha_provisoria"]}
    assert (await cliente.post("/api/entrar", json=corpo)).status_code == 200
    await banco._pool.execute("update agentesia_escritorios set situacao = 'encerrado' where id = $1::uuid", esc)
    r = await cliente.post("/api/entrar", json=corpo)
    assert r.status_code == 403 and "cancelada" in r.json()["detail"]
