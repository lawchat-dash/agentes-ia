"""Contrato: a ação que cai no meio (banco, reinício) termina na nova tentativa (auditoria de 20/12).

Só roda com AGENTESIA_TESTE_PG_URL (node db/testes/servidor_local.mjs PORTA)."""

import json
import uuid

import httpx
import pytest

from app.acoes import Executor
from app.banco.postgres import RepositorioPostgres
from app.canal.helena_conta import HelenaConta
from app.canal.zapsign import ZapSign
from app.contrato import dados as cdados
from tests.test_contrato import FATOS, ZapSignFalsa
from tests.test_robustez_pg import URL, _limpar_fila

pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


@pytest.fixture
async def contrato():
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    await _limpar_fila(pool)
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Contrato no meio') returning id")
    for tipo, config in (("helena", {}), ("zapsign", {"modelos": [{"id_modelo": "modelo-1", "padrao": True}],
                                                      "lembretes": {"ativo": True, "horas": [2]}})):
        segredo = await pool.fetchval("select vault.create_secret($1, 'teste')", f"tok-{uuid.uuid4().hex}")
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao, config) "
                           "values ($1, $2, $3, 'ok', $4::jsonb)", esc, tipo, segredo, json.dumps(config))
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado, id_canal_helena) values ($1, $2, $3) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9], "ch-" + uuid.uuid4().hex[:6])
    agente = await pool.fetchval(
        "insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config) values ($1, $2, 'Júlia', 'auxilio_acidente', $3::jsonb) returning id",
        esc, canal, json.dumps({"funcoes": {"contrato_zapsign": True}}))
    etapas = {}
    for ordem, (codigo, tipo) in enumerate([("coleta_dados", "conversa"), ("assinatura", "conversa"), ("contrato_assinado", "terminal")]):
        etapas[codigo] = await pool.fetchval(
            "insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo, principal) values ($1, $2, $3, $4, $5) returning id",
            agente, codigo, ordem, tipo, ordem == 0)
    contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, 'Maria', '5511988887777') returning id", esc)
    lead = await pool.fetchval(
        "insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena) values ($1, $2, $3, $4, $5, 'sessao-c') returning id",
        esc, contato, canal, agente, etapas["coleta_dados"])
    zapsign, mensagens, notas = ZapSignFalsa(), [], []

    def helena(pedido):
        corpo = json.loads(pedido.content) if pedido.content else {}
        if pedido.url.path.endswith("/message"):
            mensagens.append(corpo.get("text") or corpo.get("fileUrl"))
        if pedido.url.path.endswith("/note"):
            notas.append(corpo.get("text", ""))
        return httpx.Response(200, json={"id": "m-" + uuid.uuid4().hex[:8]})
    executor = Executor(pool, "https://api.helena.run",
                        helena_por_token=lambda t, u: HelenaConta(t, u, httpx.AsyncClient(transport=httpx.MockTransport(helena))),
                        zapsign_por_token=lambda t, u: ZapSign(t, u, httpx.AsyncClient(transport=httpx.MockTransport(zapsign))))
    dados, _ = cdados.validar_dados(cdados.dados_dos_fatos(FATOS), "5511988887777")
    hash_dados = cdados.hash_dados(dados)

    async def pedir():
        await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=str(lead), id_turno=None, acoes=[
            {"tipo": "gerar_contrato", "chave_unica": f"{lead}:contrato:{hash_dados}", "dados": {"dados": dados, "hash": hash_dados}}])

    async def rodar(vezes=1):
        for _ in range(vezes):                           # sem esperar o 1 min da nova tentativa
            await pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and situacao = 'pendente' "
                               "and tipo <> 'lembrar_assinatura' and tentativas > 0", lead)
            await executor.rodar_uma_vez()
    try:
        yield {"pool": pool, "lead": lead, "etapas": etapas, "executor": executor, "zapsign": zapsign, "mensagens": mensagens,
               "notas": notas, "pedir": pedir, "rodar": rodar, "repo": repo, "esc": esc}
    finally:
        await _limpar_fila(pool)
        await repo.fechar()


def _cai_uma_vez(monkeypatch, executor, nome):
    original, caiu = getattr(executor, nome), []

    async def passo(*a, **k):
        if not caiu:
            caiu.append(1)
            raise TimeoutError("banco ocupado")
        return await original(*a, **k)
    monkeypatch.setattr(executor, nome, passo)
    return caiu


async def test_geracao_que_caiu_depois_de_criar_o_contrato_termina(contrato, monkeypatch):
    c = contrato
    caiu = _cai_uma_vez(monkeypatch, c["executor"], "_nota_unica")       # o link já está na fila; a etapa ainda não mudou
    await c["pedir"]()
    await c["rodar"](4)
    assert caiu and len(c["zapsign"].criados) == 1                        # um documento só
    assert await c["pool"].fetchval("select id_etapa from agentesia_leads where id = $1", c["lead"]) == c["etapas"]["assinatura"]
    assert await c["pool"].fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'lembrar_assinatura' "
                                    "and situacao = 'pendente'", c["lead"]) == 1
    assert sum("verificar/1" in (m or "") for m in c["mensagens"]) == 1   # o link vai uma vez
    assert any("acabou de gerar um contrato" in n for n in c["notas"])


async def test_assinatura_que_caiu_no_meio_termina_os_efeitos(contrato, monkeypatch):
    c = contrato
    await c["pedir"]()
    await c["rodar"](3)
    c["zapsign"].assinado = True
    caiu = _cai_uma_vez(monkeypatch, c["executor"], "_disparar")          # contrato já marcado 'assinado', falta o resto
    token = await c["pool"].fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", c["lead"])
    await c["repo"].enfileirar_acoes(id_escritorio=str(c["esc"]), id_lead=str(c["lead"]), id_turno=None, acoes=[
        {"tipo": "verificar_assinatura", "chave_unica": uuid.uuid4().hex, "dados": {"token_documento": token, "origem": "zapsign"}}])
    await c["rodar"](4)
    assert caiu
    assert sum(n.startswith("📄 Contrato Assinado!") for n in c["notas"]) == 1
    assert sum((m or "").startswith("✅ Assinatura confirmada!") for m in c["mensagens"]) == 1
    assert await c["pool"].fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'contrato_assinado'",
                                    c["lead"]) == 1


async def test_segunda_conferencia_de_contrato_assinado_nao_repete_nada(contrato):
    c = contrato
    await c["pedir"]()
    await c["rodar"](3)
    c["zapsign"].assinado = True
    token = await c["pool"].fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", c["lead"])
    for _ in range(2):
        await c["repo"].enfileirar_acoes(id_escritorio=str(c["esc"]), id_lead=str(c["lead"]), id_turno=None, acoes=[
            {"tipo": "verificar_assinatura", "chave_unica": uuid.uuid4().hex, "dados": {"token_documento": token, "origem": "zapsign"}}])
    await c["rodar"](3)
    assert sum((m or "").startswith("✅ Assinatura confirmada!") for m in c["mensagens"]) == 1


async def test_aviso_da_zapsign_que_falhou_pode_ser_reenviado(contrato, monkeypatch):
    from app.contrato import servico
    c = contrato
    await c["pedir"]()
    await c["rodar"](1)
    token = await c["pool"].fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", c["lead"])
    corpo = {"event_type": "doc_signed", "token": token, "signer_who_signed": {"token": "signer-1"}}
    original = servico.quem_assinou_e_o_escritorio

    def cai(_corpo):
        raise TimeoutError("banco ocupado")
    monkeypatch.setattr(servico, "quem_assinou_e_o_escritorio", cai)
    with pytest.raises(TimeoutError):
        await servico.receber_webhook(c["pool"], str(c["esc"]), corpo)
    monkeypatch.setattr(servico, "quem_assinou_e_o_escritorio", original)
    assert await servico.receber_webhook(c["pool"], str(c["esc"]), corpo) == "processado"
    assert await servico.receber_webhook(c["pool"], str(c["esc"]), corpo) == "repetido"


@pytest.mark.parametrize("passo", ["_etapa_trocada", "_disparar"])
async def test_retomada_da_geracao_dispara_a_etapa_assinatura(contrato, monkeypatch, passo):
    """A queda depois de mover o lead: na nova tentativa ele já está na etapa e o gatilho dela não saía nunca mais."""
    c, gatilhos = contrato, []
    original = c["executor"]._disparar

    async def disparar(contexto, lead, quais, *a, **k):
        await original(contexto, lead, quais, *a, **k)
        gatilhos.append(quais)
    monkeypatch.setattr(c["executor"], "_disparar", disparar)
    caiu = _cai_uma_vez(monkeypatch, c["executor"], passo)
    await c["pedir"]()
    await c["rodar"](3)
    assert caiu and gatilhos == [["contrato_gerado", "etapa:assinatura"]]
    assert await c["pool"].fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'etapa_trocada'", c["lead"]) == 1


async def test_retomada_sem_a_etapa_no_agente_nao_inventa_o_gatilho(contrato, monkeypatch):
    c, gatilhos = contrato, []
    await c["pool"].execute("delete from agentesia_agente_etapas where id = $1", c["etapas"]["assinatura"])
    original, caiu = c["executor"]._disparar, []

    async def disparar(contexto, lead, quais, *a, **k):
        gatilhos.append(quais)
        if not caiu:
            caiu.append(1)
            raise TimeoutError("banco ocupado")
        await original(contexto, lead, quais, *a, **k)
    monkeypatch.setattr(c["executor"], "_disparar", disparar)
    await c["pedir"]()
    await c["rodar"](3)
    assert gatilhos == [["contrato_gerado"], ["contrato_gerado"]]


@pytest.mark.parametrize("antes, alerta", [("substituido", "já tinha sido substituída"), ("cancelado", "constava como cancelado")])
async def test_retomada_da_assinatura_mantem_o_alerta_da_versao(contrato, monkeypatch, antes, alerta):
    c = contrato
    await c["pedir"]()
    await c["rodar"](3)
    c["zapsign"].assinado = True
    token = await c["pool"].fetchval("update agentesia_contratos set situacao = $2 where id_lead = $1 returning id_documento_externo",
                                     c["lead"], antes)
    caiu = _cai_uma_vez(monkeypatch, c["executor"], "_disparar")
    await c["repo"].enfileirar_acoes(id_escritorio=str(c["esc"]), id_lead=str(c["lead"]), id_turno=None, acoes=[
        {"tipo": "verificar_assinatura", "chave_unica": uuid.uuid4().hex, "dados": {"token_documento": token, "origem": "zapsign"}}])
    await c["rodar"](4)
    [nota] = [n for n in c["notas"] if n.startswith("📄 Contrato Assinado!")]
    assert caiu and alerta in nota


async def test_aviso_da_zapsign_com_o_banco_fora_ate_para_desfazer_a_marca(contrato):
    from app.contrato import servico
    c = contrato
    await c["pedir"]()
    await c["rodar"](1)
    token = await c["pool"].fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", c["lead"])
    corpo = {"event_type": "doc_signed", "token": token, "signer_who_signed": {"token": "signer-1"}}

    class BancoQueCai:                                   # a marca entra e o banco some (ou o processo morre)
        async def fetchrow(self, sql, *a):
            if "insert into agentesia_eventos_recebidos" in sql:
                return await c["pool"].fetchrow(sql, *a)
            raise ConnectionError("banco fora")

        async def execute(self, *_a):
            raise ConnectionError("banco fora")
    with pytest.raises(ConnectionError):
        await servico.receber_webhook(BancoQueCai(), str(c["esc"]), corpo)
    assert await servico.receber_webhook(c["pool"], str(c["esc"]), corpo) == "processado"
    assert await servico.receber_webhook(c["pool"], str(c["esc"]), corpo) == "repetido"
    assert await c["pool"].fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'verificar_assinatura'", c["lead"]) == 1


@pytest.mark.parametrize("passo", ["_etapa_trocada", "_disparar"])
async def test_geracao_que_caiu_e_ficou_obsoleta_ainda_dispara_a_etapa(contrato, monkeypatch, passo):
    """O lead corrigiu um dado antes da nova tentativa: a ação nova já o acha em 'assinatura' e o gatilho se perdia."""
    c, gatilhos = contrato, []
    original = c["executor"]._disparar

    async def disparar(contexto, lead, quais, *a, **k):
        await original(contexto, lead, quais, *a, **k)
        gatilhos.extend(quais)
    monkeypatch.setattr(c["executor"], "_disparar", disparar)
    caiu = _cai_uma_vez(monkeypatch, c["executor"], passo)
    await c["pedir"]()
    await c["executor"].rodar_uma_vez()
    dados, _ = cdados.validar_dados({**cdados.dados_dos_fatos(FATOS), "nome": "Maria Corrigida Souza"}, "5511988887777")
    h = cdados.hash_dados(dados)
    await c["repo"].enfileirar_acoes(id_escritorio=str(c["esc"]), id_lead=str(c["lead"]), id_turno=None, acoes=[
        {"tipo": "gerar_contrato", "chave_unica": f"{c['lead']}:contrato:{h}", "dados": {"dados": dados, "hash": h}}])
    await c["rodar"](3)
    assert caiu and len(c["zapsign"].criados) == 2
    assert gatilhos.count("etapa:assinatura") == 1
    assert await c["pool"].fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'etapa_trocada'", c["lead"]) == 1


async def test_versao_substituida_entre_a_queda_e_a_nova_tentativa_mantem_o_alerta(contrato, monkeypatch):
    """situacao_antes só vale se o contrato já ficou 'assinado'; senão vale a situação de agora."""
    from app.contrato import servico
    c = contrato
    await c["pedir"]()
    await c["rodar"](3)
    c["zapsign"].assinado = True
    token = await c["pool"].fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", c["lead"])
    caiu = _cai_uma_vez(monkeypatch, servico, "marcar_assinado")
    await c["repo"].enfileirar_acoes(id_escritorio=str(c["esc"]), id_lead=str(c["lead"]), id_turno=None, acoes=[
        {"tipo": "verificar_assinatura", "chave_unica": uuid.uuid4().hex, "dados": {"token_documento": token, "origem": "zapsign"}}])
    await c["executor"].rodar_uma_vez()
    await c["pool"].execute("update agentesia_contratos set situacao = 'substituido' where id_lead = $1", c["lead"])
    await c["rodar"](4)
    [nota] = [n for n in c["notas"] if n.startswith("📄 Contrato Assinado!")]
    assert caiu and "já tinha sido substituída" in nota
