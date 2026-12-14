"""Plano da conta libera produtos (mesma regra do Weaver): sem plano = tudo liberado; plano que não cria agentes
bloqueia; plano mínimo do produto pela ordem. A trava vale no rascunho e na primeira ativação. Banco local + Helena simulada."""

import uuid

from app import cobranca

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)
from tests.test_lixeira_solta_numero import _escritorio, _payload, _produto, pytestmark  # noqa: F401


async def _plano(pool, esc, codigo):
    await pool.execute("insert into agentesia_carteiras (id_escritorio) values ($1::uuid) on conflict do nothing", esc)
    await pool.execute("update agentesia_carteiras set id_plano = (select id from agentesia_planos where codigo = $2) where id_escritorio = $1::uuid",
                       esc, codigo)


async def test_plano_trava_e_libera_a_ativacao(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, zapi, _oficial = await _escritorio(cliente, pool, "Planos", "token-bom-" + uuid.uuid4().hex[:8])

    # Sem plano: liberado (a rota /api/plano manda plano = None para a tela).
    assert await cobranca.plano_da_conta(pool, esc) is None
    id_p, agentes = await _produto(cliente, h, "Auxílio")
    id_catalogo = await pool.fetchval("select id_produto_biblioteca::text from agentesia_produtos_ativados where id = $1::uuid", id_p)

    # Bronze (não cria agentes): bloqueia a ativação e um rascunho novo.
    await _plano(pool, esc, "start")
    r = await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))
    assert r.status_code == 403 and "não permite criar agentes" in r.text
    plano = await cobranca.plano_da_conta(pool, esc)
    assert plano["codigo"] == "start" and plano["cria_agentes"] is False

    # Prata com produto que pede Ouro: inferior.
    await _plano(pool, esc, "pro")
    await pool.execute("update agentesia_biblioteca_produtos set plano_minimo = 'master' where id = $1::uuid", id_catalogo)
    r = await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))
    assert r.status_code == 403 and "inferior ao plano mínimo" in r.text
    r = await cliente.post("/api/produtos-ativados/rascunho", headers=h, json={"id_produto_biblioteca": id_catalogo})
    assert r.status_code == 403

    # Produto que pede Prata: ativa.
    await pool.execute("update agentesia_biblioteca_produtos set plano_minimo = 'pro' where id = $1::uuid", id_catalogo)
    r = await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))
    assert r.status_code == 200, r.text

    # Caiu para Bronze depois de ativado: o agente que existe continua (só barra novas ativações).
    await _plano(pool, esc, "start")
    r = await cliente.post(f"/api/produtos-ativados/{id_p}/sincronizar", headers=h, json=_payload(agentes, zapi))
    assert r.status_code == 200, r.text


async def test_audio_segue_o_plano_prata_plus_libera_prata_nao(ambiente):
    """12/12 (dono): "o Prata Plus tem acesso a áudios". Vale agentesia_planos.midia (019): Prata Plus, Ouro e Diamante
    ativam produto de áudio; Prata e Bronze não."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, _h, _zapi, _oficial = await _escritorio(cliente, pool, "Planos áudio", "token-bom-" + uuid.uuid4().hex[:8])
    for codigo, libera in (("pro", False), ("pro_plus", True), ("master", True), ("enterprise", True)):
        await _plano(pool, esc, codigo)
        motivo = await cobranca.motivo_bloqueio_produto(pool, esc, None, "audio")
        assert (motivo is None) is libera, (codigo, motivo)
        assert await cobranca.motivo_bloqueio_produto(pool, esc, None, "texto") is None
    await _plano(pool, esc, "pro")
    assert "Prata Plus" in await cobranca.motivo_bloqueio_produto(pool, esc, None, "audio")


async def test_produto_de_audio_so_ativa_com_a_escolha_de_voz_salva(ambiente):
    """13/12: produto com roteiro de áudio só ativa com a escolha do escritório salva para ele (agentesia_voz_do_produto).
    A voz em uso em outro produto contava como escolha no painel e nada era salvo: o motor só mandava o já gravado e as
    partes novas (Pedido em Análise na conta LawChat) saíam sem áudio."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, h, zapi, _oficial = await _escritorio(cliente, pool, "Voz salva", "token-bom-" + uuid.uuid4().hex[:8])
    id_p, agentes = await _produto(cliente, h, "Auxílio")
    id_catalogo = await pool.fetchval("select id_produto_biblioteca::text from agentesia_produtos_ativados where id = $1::uuid", id_p)
    await pool.execute("update agentesia_biblioteca_produtos set modo_midia = 'audio' where id = $1::uuid", id_catalogo)
    await pool.execute("""insert into agentesia_roteiro_partes (id_produto_biblioteca, titulo, texto, tipo, secao, marcador, ordem)
                          values ($1::uuid, 'Como funciona', 'Texto', 'audio', 'principais', 'Como Funciona', 1)""", id_catalogo)

    r = await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))
    assert r.status_code == 409 and "Escolha como o agente manda os áudios" in r.text

    await pool.execute("""insert into agentesia_voz_do_produto (id_escritorio, id_produto_biblioteca, modo)
                          values ($1::uuid, $2::uuid, 'gravar')""", esc, id_catalogo)   # o que o PUT .../escolha grava
    r = await cliente.post(f"/api/produtos-ativados/{id_p}/ativar", headers=h, json=_payload(agentes, zapi))
    assert r.status_code == 200, r.text
