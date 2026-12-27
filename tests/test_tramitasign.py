"""TramitaSign, o segundo assinador: o cliente da API, a escolha (um ou outro) e o caminho inteiro pela fila.

A API é a de mentira (db/testes/tramitasign_falso.py), escrita pela documentação pública. As partes com banco usam
AGENTESIA_TESTE_PG_URL."""

import json
import os
import uuid

import httpx
import pytest

from app.acoes import Executor
from app.canal import tramitasign as ctramita
from app.canal.helena_conta import HelenaConta
from app.canal.tramitasign import LinkPendente, TramitaSign
from app.canal.zapsign import ErroZapSign
from app.contrato import assinador, assinatura, servico
from app.contrato import dados as cdados
from db.testes.tramitasign_falso import TramitaFalso
from tests.test_contrato import FATOS
from tests.test_gestao import ambiente  # noqa: F401

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
com_banco = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
MAPA = [{"variavel": "data_do_contrato", "campo": "@data_geracao"}, {"variavel": "foro", "campo": "@fixo", "valor": "Goiânia"}]


def _cliente(falso, usuario="user_1"):
    return TramitaSign("chave-boa", http=httpx.AsyncClient(transport=httpx.MockTransport(falso)), id_usuario=usuario)


def _dados(**extra):
    dados, erros = cdados.validar_dados({**cdados.dados_dos_fatos(FATOS), "estado_civil": "solteira", **extra}, "5511988887777")
    assert erros == []
    return dados


async def _gerar(c, acao="a1", ids="301,302", profissao="Pedreiro", **extra):
    d = _dados(**({"profissao": profissao} if profissao else {}), **extra)
    return await c.criar_de_modelo(id_modelo=ids, id_externo="k", nome=d["nome"], telefone=d["telefone"], email=None, dados=d, acao=acao,
                                   variaveis=[("data_do_contrato", "22-12-2026 15:30"), ("foro", "Goiânia")],
                                   obrigatorios=[*cdados.OBRIGATORIOS_PADRAO, "estado_civil", "profissao"])


# ------------------------------------------------------------------ cliente da API
async def test_gera_espera_o_link_e_retoma_o_mesmo_envelope():
    falso = TramitaFalso()
    c = _cliente(falso)
    with pytest.raises(LinkPendente) as espera:
        await _gerar(c)
    antes = len(falso.pedidos)
    doc = await c.criar_de_modelo(id_modelo="301,302", id_externo="k", nome="", telefone=None, email=None, variaveis=[], envelope=espera.value.envelope)
    assert len(falso.pedidos) == antes + 1                    # só leu o envelope
    assert doc.link.startswith("https://planilha.tramitacaointeligente.com.br/assinar/") and doc.status == "pending"
    cliente = next(iter(falso.clientes.values()))
    assert cliente["cpf_cnpj"] == "52998224725" and cliente["phone_mobile"] == "11988887777" and cliente["street"] == "Avenida Paulista"
    assert [d["block_id"] for d in falso.envelopes[41]["documents"]] == [500, 501]
    assert falso.documentos[500]["values"] == {"data_do_contrato": "22/12/2026", "foro": "Goiânia"}


async def test_repetir_a_mesma_acao_nao_cria_nada_em_dobro():
    falso = TramitaFalso()
    falso.fora_do_ar = {"v2/assinaturas/41/envio"}
    c = _cliente(falso)
    for _ in range(2):
        with pytest.raises(LinkPendente):
            await _gerar(c)
        falso.envelopes[41]["leituras"] = 0
    assert (len(falso.clientes), len(falso.documentos), len(falso.envelopes)) == (1, 2, 1)


async def test_cliente_antigo_recebe_o_endereco_que_o_lead_confirmou():
    falso = TramitaFalso()
    falso.clientes[7] = {"id": 7, "name": "Maria", "cpf_cnpj": "52998224725", "street": "Rua Velha", "profession": "Costureira"}
    with pytest.raises(LinkPendente):
        await _gerar(_cliente(falso), profissao=None)
    assert falso.clientes[7]["street"] == "Avenida Paulista" and falso.clientes[7]["profession"] == "Costureira" and len(falso.clientes) == 1


async def test_dado_exigido_em_branco_barra_e_rg_nao():
    falso = TramitaFalso()
    with pytest.raises(LinkPendente):                          # RG em branco passa
        await _gerar(_cliente(falso))
    with pytest.raises(ErroZapSign, match="cliente_profissao"):
        await _gerar(_cliente(TramitaFalso()), profissao=None)
    falso.modelos[302]["variables"].append({"name": "advogado_oab", "label": "OAB", "group": "advogado", "free": False, "type": None})
    with pytest.raises(ErroZapSign) as erro:
        await _gerar(_cliente(falso), acao="a2", profissao="Pedreiro")
    assert erro.value.motivo == "dados_em_branco" and erro.value.do_escritorio and "advogado_oab" in erro.value.detalhe


async def test_erros_viram_o_motivo_certo():
    falso = TramitaFalso()
    falso.sem_cota = True
    with pytest.raises(ErroZapSign) as erro:
        await _gerar(_cliente(falso), profissao="Pedreiro")
    assert erro.value.motivo == "limite" and erro.value.do_escritorio
    falso.sem_permissao = {"customers"}
    with pytest.raises(ErroZapSign) as erro:
        await _gerar(_cliente(falso), acao="a3")
    assert erro.value.motivo == "chave" and "Clientes" in erro.value.detalhe
    with pytest.raises(ErroZapSign) as erro:
        await _gerar(_cliente(TramitaFalso(), usuario=None))
    assert erro.value.motivo == "modelo"


async def test_situacoes_do_envelope():
    falso = TramitaFalso(leituras_ate_o_link=1)
    c = _cliente(falso)
    doc = await _gerar(c, profissao="Pedreiro")
    assert assinatura.ler(doc, doc.assinantes[0]).abertura == "nunca_abriu"
    e = falso.envelopes[int(doc.token)]
    e["signers"][0].update(viewed_documents_count=2, last_viewed_documents_at="2026-12-22T15:00:00Z")
    lido = await c.documento(doc.token)
    assert assinatura.ler(lido, lido.assinantes[0]).abertura == "abriu_sem_assinar"
    falso.assinar(doc.token, concluir=False)                 # o lead terminou; o PDF ainda está sendo montado
    lido = await c.documento(doc.token)
    assert assinatura.ler(lido, lido.assinantes[0]).situacao == "assinado" and lido.arquivo_assinado is None
    falso.assinar(doc.token)
    lido = await c.documento(doc.token)
    from pypdf import PdfReader
    import io
    assert len(PdfReader(io.BytesIO(await c.baixar(lido.arquivo_assinado))).pages) == 2
    e["signers"][0]["all_documents_signed"] = False
    for status, esperado in (("cancelado", "cancelado"), ("recusado", "cancelado"), ("expirado", "expirado"), ("falhou", "cancelado")):
        e["status"] = status
        lido = await c.documento(doc.token)
        assert assinatura.ler(lido, lido.assinantes[0]).situacao == esperado, status


async def test_a_chave_nao_sai_para_outro_endereco():
    vistos = []

    def rede(p):
        vistos.append((p.url.host, "authorization" in p.headers))
        if p.url.host == "planilha.tramitacaointeligente.com.br":
            return httpx.Response(302, headers={"location": "https://arquivos.exemplo.com/x.pdf"})
        return httpx.Response(200, content=b"%PDF-1")
    c = TramitaSign("chave-boa", http=httpx.AsyncClient(transport=httpx.MockTransport(rede)))
    assert await c._pdf(ctramita.URL_BASE + "/v2/x") == b"%PDF-1"
    assert vistos == [("planilha.tramitacaointeligente.com.br", True), ("arquivos.exemplo.com", False)]


# ------------------------------------------------------------------ um ou outro
def test_um_assinador_de_cada_vez():
    zap = {"modelos": [{"id_modelo": "z"}], "mensagens": {"link": "oi {link}"}, "ambiente": "sandbox"}
    tra = {"modelos": [{"id_modelo": "301"}], "id_usuario": "user_1"}
    assert assinador.do_escritorio({}) == assinador.do_escritorio({"zapsign": zap, "tramitasign": tra}) == "zapsign"
    assert assinador.unir({"zapsign": zap, "tramitasign": tra}) == zap
    unida = assinador.unir({"zapsign": json.dumps(zap), "tramitasign": {**tra, "ativo": True}})
    assert unida["modelos"] == tra["modelos"] and unida["mensagens"] == zap["mensagens"] and "ambiente" not in unida
    assert assinador.unir({"zapsign": zap, "tramitasign": {"ativo": True}}).get("modelos") is None      # nunca o modelo da outra
    assert assinador.falar("Confira na ZapSign. A ZapSign recusou, conta da ZapSign", unida) == \
        "Confira no TramitaSign. O TramitaSign recusou, conta do TramitaSign"
    assert assinador.falar("Confira na ZapSign", zap) == "Confira na ZapSign"


async def _montar(pool, config_tramita):
    async def segredo(v):
        return await pool.fetchval("select vault.create_secret($1, 'teste')", v)
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Tramita') returning id")
    for tipo, token, config in (("helena", "token-helena", {}), ("zapsign", "zap-" + uuid.uuid4().hex, {"modelos": [{"id_modelo": "z1", "padrao": True}], "lembretes": {"ativo": True, "horas": [2]}}),
                                ("tramitasign", "chave-" + uuid.uuid4().hex, config_tramita)):
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao, config) values ($1, $2, $3, 'ok', $4::jsonb)",
                           esc, tipo, await segredo(token), json.dumps(config))
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado, id_canal_helena) values ($1, $2, $3) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9], "ch-" + uuid.uuid4().hex[:6])
    agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config) values ($1, $2, 'Júlia', 'auxilio_acidente', $3::jsonb) returning id",
                                 esc, canal, json.dumps({"funcoes": {"contrato_zapsign": True}}))
    etapas = {}
    for ordem, (codigo, tipo) in enumerate([("coleta_dados", "conversa"), ("assinatura", "conversa"), ("contrato_assinado", "terminal")]):
        etapas[codigo] = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo, principal) values ($1, $2, $3, $4, $5) returning id",
                                             agente, codigo, ordem, tipo, ordem == 0)
    contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, 'Maria', '5511988887777') returning id", esc)
    lead = await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena) values ($1, $2, $3, $4, $5, 'sessao-t') returning id",
                               esc, contato, canal, agente, etapas["coleta_dados"])
    return esc, lead


def _executor(pool, falso, mensagens, notas):
    def helena(p):
        if p.url.path.endswith("/message"):
            mensagens.append(json.loads(p.content))
        if p.url.path.endswith("/note"):
            notas.append(json.loads(p.content).get("text", ""))
        return httpx.Response(200, json={"id": "m"})

    def zap(p):
        raise AssertionError("a ZapSign não pode ser chamada")
    from app.canal.zapsign import ZapSign
    return Executor(pool, "https://api.helena.run", helena_por_token=lambda t, u: HelenaConta(t, u, httpx.AsyncClient(transport=httpx.MockTransport(helena))),
                    zapsign_por_token=lambda t, u: ZapSign(t, u, httpx.AsyncClient(transport=httpx.MockTransport(zap))),
                    tramitasign_por_token=lambda t, usuario: _cliente(falso, usuario))


async def _pedir_contrato(repo, esc, lead, **extra):
    dados = _dados(**extra)
    h = cdados.hash_dados(dados)
    await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=str(lead), id_turno=None, acoes=[
        {"tipo": "gerar_contrato", "chave_unica": f"{lead}:contrato:{h}", "dados": {"dados": dados, "hash": h}}])


async def _passar_o_tempo(pool, lead):
    await pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and situacao = 'pendente' and tipo <> 'lembrar_assinatura'", lead)


ATIVO = {"ativo": True, "id_usuario": "user_1", "modelos": [{"id_modelo": "301,302", "nome": "Contrato + Procuração", "padrao": True, "mapeamento": MAPA}]}


@com_banco
async def test_do_pedido_ao_contrato_assinado_pela_fila():
    from app.banco.postgres import RepositorioPostgres
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        falso, mensagens, notas = TramitaFalso(leituras_ate_o_link=3), [], []
        esc, lead = await _montar(pool, ATIVO)
        falso.numero = uuid.uuid4().int % 10**9
        executor = _executor(pool, falso, mensagens, notas)
        await _pedir_contrato(repo, esc, lead)
        await executor.rodar_uma_vez()
        acao = await pool.fetchrow("select situacao, tentativas, dados from agentesia_acoes where id_lead = $1 and tipo = 'gerar_contrato'", lead)
        assert (acao["situacao"], acao["tentativas"]) == ("pendente", 0) and json.loads(acao["dados"])["envelope"]
        assert mensagens == [] and await pool.fetchval("select situacao from agentesia_contratos where id_lead = $1", lead) == "reservado"
        for _ in range(4):
            await _passar_o_tempo(pool, lead)
            await executor.rodar_uma_vez()
        k = await pool.fetchrow("select * from agentesia_contratos where id_lead = $1", lead)
        assert (k["situacao"], k["provedor"], k["versao"]) == ("gerado", "tramitasign", 1) and len(falso.envelopes) == 1
        assert [m["text"] for m in mensagens if "contrato" in (m.get("text") or "")] == [f"Segue o link de contrato:\n{k['link']}"]
        assert await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'lembrar_assinatura'", lead) == 1

        # O escritório volta para a ZapSign: o contrato que já saiu continua sendo lido no TramitaSign.
        await pool.execute("update agentesia_integracoes set config = config || '{\"ativo\": false}' where id_escritorio = $1 and tipo = 'tramitasign'", esc)
        falso.assinar(k["id_documento_externo"])
        corpo = {"event_type": "envelope.signed", "payload": {"envelope": {"id": int(k["id_documento_externo"])}, "signer": {"id": "s"}}}
        assert await servico.receber_webhook_tramitasign(pool, str(esc), corpo) == "na_fila"
        assert await servico.receber_webhook_tramitasign(pool, str(esc), corpo) == "repetido"
        assert await servico.receber_webhook_tramitasign(pool, str(uuid.uuid4()), corpo) == "ignorado:documento_desconhecido"
        for _ in range(3):
            await _passar_o_tempo(pool, lead)
            await executor.rodar_uma_vez()
        k = await pool.fetchrow("select * from agentesia_contratos where id_lead = $1", lead)
        assert k["situacao"] == "assinado" and not str(k["arquivo_assinado"] or "").startswith("tramitasign:")
        assert any((m.get("text") or "").startswith("✅ Assinatura confirmada!") for m in mensagens)
    finally:
        await repo.fechar()


@com_banco
async def test_correcao_no_meio_da_espera_cancela_o_envelope_velho():
    from app.banco.postgres import RepositorioPostgres
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        falso, mensagens, notas = TramitaFalso(leituras_ate_o_link=2), [], []
        falso.numero = uuid.uuid4().int % 10**9
        esc, lead = await _montar(pool, ATIVO)
        executor = _executor(pool, falso, mensagens, notas)
        await _pedir_contrato(repo, esc, lead)
        await executor.rodar_uma_vez()
        velho = max(falso.envelopes)
        falso.envelopes[velho]["status"] = "aguardando_assinaturas"
        await _pedir_contrato(repo, esc, lead, numero_casa="2000", numero="2000")
        for _ in range(5):
            await _passar_o_tempo(pool, lead)
            await executor.rodar_uma_vez()
        assert falso.envelopes[velho]["status"] == "cancelado" and len(falso.envelopes) == 2
        gerados = await pool.fetch("select * from agentesia_contratos where id_lead = $1 and situacao = 'gerado'", lead)
        assert len(gerados) == 1 and gerados[0]["id_documento_externo"] == str(max(falso.envelopes))
        assert sum("Segue o link" in (m.get("text") or "") for m in mensagens) == 1
    finally:
        await repo.fechar()


@com_banco
async def test_sem_cota_avisa_a_equipe_com_o_motivo_e_o_nome_certo():
    from app.banco.postgres import RepositorioPostgres
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        falso, mensagens, notas = TramitaFalso(), [], []
        falso.sem_cota = True
        esc, lead = await _montar(pool, ATIVO)
        executor = _executor(pool, falso, mensagens, notas)
        await _pedir_contrato(repo, esc, lead)
        for _ in range(2):
            await executor.rodar_uma_vez()
        assert any("a conta do TramitaSign atingiu o limite" in n and "Os envelopes do mês acabaram" in n for n in notas), notas
        assert not any("ZapSign" in n for n in notas)
        assert any("nossa equipe" in (m.get("text") or "") for m in mensagens)
    finally:
        await repo.fechar()


# ------------------------------------------------------------------ a tela
@com_banco
async def test_conectar_escolher_e_trocar_pela_tela(ambiente, monkeypatch):  # noqa: F811
    from app.gestao import rotas_tramitasign
    from tests.test_gestao import _entrar
    cliente, _s, email_admin, banco = ambiente
    pool, falso = banco._pool, TramitaFalso()
    monkeypatch.setattr(rotas_tramitasign, "cliente", lambda token, u=None: TramitaSign(token, http=httpx.AsyncClient(transport=httpx.MockTransport(falso)), id_usuario=u))
    monkeypatch.setenv("AGENTESIA_URL_PUBLICA", "https://ia.exemplo.com")
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "s" * 40)
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc = (await cliente.post("/api/admin/escritorios", json={"nome": "Tramita Tela", "id_conta_helena": str(uuid.uuid4()),
                                                              "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h, r = {"x-escritorio": esc["id"]}, "/api/integracoes/tramitasign"
    assert (await cliente.get("/api/integracoes", headers=h)).json()["assinador"] == "zapsign"
    assert (await cliente.put("/api/integracoes/assinador", headers=h, json={"assinador": "tramitasign"})).status_code == 409
    assert (await cliente.put(r, headers=h, json={"token": "errada-123"})).status_code == 400
    falso.sem_permissao = {"signatures", "users"}
    recusa = await cliente.put(r, headers=h, json={"token": "chave-incompleta"})
    assert recusa.status_code == 400 and "Assinaturas" in recusa.json()["detail"] and "Usuários" in recusa.json()["detail"]
    falso.sem_permissao = set()
    chave = "chave-" + uuid.uuid4().hex
    conectou = await cliente.put(r, headers=h, json={"token": chave})
    assert conectou.status_code == 200 and chave not in conectou.text
    assert (await cliente.get("/api/integracoes", headers=h)).json()["assinador"] == "zapsign"      # conectar não troca nada sozinho
    lido = (await cliente.get(r + "/modelos", headers=h)).json()
    assert len(lido["modelos"]) == 4 and lido["usuarios"][0]["nome"] == "Dra. Ana Souza"
    campos = (await cliente.get(r + "/modelos?ids=301,304", headers=h)).json()
    assert {v["nome"]: v["campo"] for v in campos["livres"]} == {"data_do_contrato": "@data_geracao", "foro": None}
    assert {v["nome"]: v["campo"] for v in campos["do_cliente"]}["cliente_pis"] is None
    corpo = {"ids_modelos": ["301", "302"], "id_usuario": "user_1", "mapeamento": MAPA[:1]}
    falta = await cliente.put(r + "/contrato", headers=h, json=corpo)
    assert falta.status_code == 400 and "Foro" in falta.json()["detail"]
    salvo = await cliente.put(r + "/contrato", headers=h, json={**corpo, "mapeamento": MAPA})
    assert salvo.status_code == 200, salvo.text
    assert salvo.json()["modelo"]["nome"] == "Contrato de honorários + Procuração" and "estado_civil" in salvo.json()["modelo"]["obrigatorios"]
    assert salvo.json()["aviso_de_assinatura"] is None and falso.webhooks[0]["url"].startswith(f"https://ia.exemplo.com/webhook/tramitasign/{esc['id']}?segredo=")
    assert (await cliente.get("/api/integracoes", headers=h)).json()["assinador"] == "tramitasign"
    assert (await banco.config_zapsign(esc["id"]))["modelos"][0]["id_modelo"] == "301,302"
    assert (await cliente.put("/api/integracoes/assinador", headers=h, json={"assinador": "zapsign"})).status_code == 409   # sem ZapSign conectada
    # As mensagens e os lembretes do contrato têm onde ser salvos mesmo sem ZapSign.
    assert (await cliente.put("/api/integracoes/zapsign/config", headers=h, json={"lembretes": {"ativo": True, "horas": [5]}})).status_code == 200
    assert (await banco.config_zapsign(esc["id"]))["lembretes"]["horas"] == [5]
    falso.webhooks.append({"id": "do-escritorio", "url": "https://n8n.exemplo.com/x", "enabled": True})
    assert (await cliente.request("DELETE", r + "/token", headers=h)).json() == {"removido": True}
    assert [w["id"] for w in falso.webhooks] == ["do-escritorio"]        # sai só o nosso aviso
    assert (await cliente.get("/api/integracoes", headers=h)).json()["assinador"] == "zapsign"
    assert await pool.fetchval("select count(*) from vault.decrypted_secrets where decrypted_secret = $1", chave) == 0


def test_variaveis_reais_do_cadastro_sao_reconhecidas():
    """Nomes lidos na conta do primeiro cliente (22/12): a tela dizia que o CPF sairia em branco."""
    from app.canal.tramitasign import campo_do_cliente

    nomes = "nome estado_civil profissao cpf_cnpj rg rua numero bairro cidade estado cep telefone email".split()
    assert [n for n in nomes if not campo_do_cliente("cliente_" + n)] == []
    assert campo_do_cliente("cliente_cpf_cnpj", "CPF/CNPJ do cliente") == "cpf"
    assert campo_do_cliente("cliente_pis") is None


async def test_telefone_sai_certo_no_contrato_mesmo_repetindo_a_acao():
    """27/12: nos 5 contratos assinados saiu "(55) 21987-6543" no lugar de "(21) 98765-4321"."""
    falso = TramitaFalso()
    falso.fora_do_ar = {"v2/assinaturas/41/envio", "v1/documentos/500"}     # a 1ª tentativa grava o telefone e cai no envio
    c = _cliente(falso)
    for _ in range(2):
        with pytest.raises(LinkPendente):
            await _gerar(c)
        falso.envelopes[41]["leituras"] = 0
    for i in (500, 501):
        assert falso.documentos[i]["content"] == "<p>Telefone: (11) 98888-7777, escritório (55) 99999-1234</p>"
        assert falso.documentos[i]["lock_version"] == 1


def test_so_troca_o_telefone_cortado():
    from app.canal.tramitasign import com_o_telefone_certo as certo
    assert certo("(55) 21987-6543,", "5521987654321") == "(21) 98765-4321,"
    assert certo("(55) 21333-3444", "2133334444") == "(21) 3333-4444"          # fixo
    assert certo("(55) 55991-2345", "55991234567") == "(55) 99123-4567"         # DDD 55 de verdade, cortado
    for igual, tel in (("(21) 98765-4321", "21987654321"), ("(55) 99123-4567", "55991234567"), ("(55) 99999-1234", "21987654321"), ("(55) 21987-6543", None)):
        assert certo(igual, tel) == igual


async def test_acha_quem_assinou_pelo_link_que_a_equipe_mandou():
    from app.contrato.links_da_equipe import links
    falso = TramitaFalso()
    c = _cliente(falso)
    with pytest.raises(LinkPendente):
        await _gerar(c)
    codigo = "00000000-0000-4000-8000-000000000041"
    assert links([f"Segue: https://tramitacaointeligente.com.br/assinar/{codigo}", None], "tramitasign") == [codigo]
    assert links([f"https://planilha.tramitacaointeligente.com.br/assinar/{codigo.upper()}/documentos"], "tramitasign") == [codigo]
    achado = await c.assinantes_dos_links({codigo, "de-outra-conta"})
    assert list(achado) == [codigo] and achado[codigo].status != "signed" and achado[codigo].assinou_em is None
    falso.assinar(41)
    quem = (await c.assinantes_dos_links({codigo}))[codigo]
    assert quem.status == "signed" and quem.assinou_em.isoformat() == "2026-12-24T15:49:03-03:00"
