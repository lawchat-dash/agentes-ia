"""20/12: na primeira escolha do painel do CRM a tela promete ligar sozinha as colunas com o nome das etapas."""
import uuid

from tests.test_gestao import ambiente  # noqa: F401
from tests.test_gestao import _entrar
from tests.test_telas_ativacao_20_12 import _escritorio


async def test_primeira_escolha_do_painel_ja_liga_as_colunas(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Primeira", "token-bom-" + uuid.uuid4().hex[:8])
    r = await cliente.put("/api/integracoes/crm", headers=h, json={"id_painel": "painel-1", "titulo_painel": "Comercial"})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["etapas_por_tipo"] == {"SDR": "s1", "COMERCIAL": "s2"}


async def test_mensagem_do_contrato_com_campo_errado_nao_salva(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    _esc, h, _zapi, _oficial = await _escritorio(cliente, banco._pool, "Mensagem", "token-bom-" + uuid.uuid4().hex[:8])
    r = await cliente.put("/api/integracoes/zapsign/config", headers=h, json={"mensagens": {"link": "Pronto!"}})
    assert r.status_code == 400 and "falta o {link}" in r.json()["detail"] and "Envio do link" in r.json()["detail"]
