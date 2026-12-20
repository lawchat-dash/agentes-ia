"""Revisão de 20/12 do superadmin: o que sai da config do escritório, login de conta cancelada, saída dentro da LawChat."""

import json
import os
import uuid

import pytest

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
com_banco = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


async def _conta(cliente, nome="Revisão Adv"):
    email = f"gestor-{uuid.uuid4().hex[:6]}@escritorio.com"
    criado = (await cliente.post("/api/admin/escritorios", json={"nome": nome, "email_gestor": email})).json()
    return criado["escritorio"]["id"], email, criado["senha_provisoria"]


@com_banco
async def test_token_do_cartao_nao_sai_na_config_nem_no_historico(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, _email, _senha = await _conta(cliente)
    await banco._pool.execute(
        """update agentesia_escritorios set config = '{"asaas": {"cartao": {"token": "tok_secreto"}}, "honorarios": "20%",
             "dominio_helena": "a.wts.chat"}'::jsonb where id = $1::uuid""", esc)
    await banco._pool.execute(
        """insert into agentesia_alteracoes (id_escritorio, tabela, id_registro, acao, resumo, depois)
           values ($1::uuid, 'agentesia_escritorios', $1::uuid, 'alterou', 'antigo',
                   '{"config": {"asaas": {"cartao": {"token": "tok_secreto"}}, "honorarios": "20%"}}'::jsonb)""", esc)
    h = {"x-escritorio": esc, "x-visao": "atendente"}
    visto = await cliente.get("/api/escritorio", headers=h)
    assert visto.status_code == 200 and "tok_secreto" not in visto.text and visto.json()["config"]["honorarios"] == "20%"
    salvo = await cliente.patch("/api/escritorio", headers={"x-escritorio": esc}, json={"honorarios": "30%", "dominio_helena": ""})
    assert salvo.status_code == 200 and "tok_secreto" not in salvo.text
    historico = await cliente.get("/api/alteracoes", headers={"x-escritorio": esc})
    assert "tok_secreto" not in historico.text and "30%" in historico.text
    # o que a tela não mandou continua no banco
    config = json.loads(await banco._pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", esc))
    assert config == {"asaas": {"cartao": {"token": "tok_secreto"}}, "honorarios": "30%"}


@com_banco
async def test_conta_cancelada_nao_entra_com_senha_e_sair_apaga_o_cookie_no_iframe(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, email, senha = await _conta(cliente)
    saida = await cliente.post("/api/sair", headers={"x-forwarded-proto": "https"})
    cookie = saida.headers["set-cookie"].lower()
    assert "samesite=none" in cookie and "secure" in cookie and "max-age=0" in cookie
    cliente.cookies.clear()
    entrar = {"email": email, "senha": senha}
    for situacao, texto in (("encerrado", "cancelada"), ("suspenso", "escritório ativo")):
        await banco._pool.execute("update agentesia_escritorios set situacao = $2 where id = $1::uuid", esc, situacao)
        r = await cliente.post("/api/entrar", json=entrar)
        assert r.status_code == 403 and texto in r.json()["detail"]
        assert (await cliente.get("/api/eu")).status_code == 401
    await banco._pool.execute("update agentesia_escritorios set situacao = 'ativo' where id = $1::uuid", esc)
    assert (await cliente.post("/api/entrar", json=entrar)).status_code == 200


@com_banco
async def test_carteira_mostra_as_entradas_mesmo_com_muito_consumo_e_plano_limpa_a_descricao(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    from app.cobranca.rotas import api as api_cobranca
    from app.gestao.metricas import api as api_metricas
    app = cliente._transport.app
    caminhos = {getattr(r, "path", "") for r in app.router.routes}
    for roteador in (api_cobranca, api_metricas):
        if roteador.routes[0].path not in caminhos:
            app.include_router(roteador)
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc, _email, _senha = await _conta(cliente)
    r = await cliente.post(f"/api/admin/carteiras/{esc}/lancamentos", json={"tipo": "recarga", "valor_brl": 100, "motivo": "pix"})
    assert r.status_code == 200, r.text
    await pool.execute("select agentesia_carteira_lancar($1::uuid, 'consumo', -0.01, 'c:' || g || $2) from generate_series(1, 205) g",
                       esc, esc)
    detalhe = (await cliente.get(f"/api/admin/carteiras/{esc}")).json()
    assert all(m["tipo"] == "consumo" for m in detalhe["extrato"])                 # 200 de consumo escondiam a recarga
    assert [(m["tipo"], m["valor_brl"]) for m in detalhe["entradas"]] == [("recarga", 100.0)]

    # A lista de contas com as chamadas lidas uma vez só: mês, total, pendente e analista batem com as chamadas.
    for papel, usd, dias in (("etapa", 1.0, 0), ("analista_conversa", 2.0, 0), ("etapa", 4.0, 70)):
        await pool.execute("""insert into agentesia_chamadas_ia (id_escritorio, papel, modelo, custo_usd, sucesso, criado_em)
                              values ($1::uuid, $2, 'm', $3, true, now() - make_interval(days => $4))""", esc, papel, usd, dias)
    linha = next(c for c in (await cliente.get("/api/admin/carteiras")).json() if c["id_escritorio"] == esc)
    por_usd = linha["cobrado_brl"] / linha["custo_usd"]
    assert linha["custo_usd"] == pytest.approx(3.0)
    assert linha["pendente_brl"] == pytest.approx(7 * por_usd) and linha["analista_total_brl"] == pytest.approx(2 * por_usd)
    assert linha["custo_real_total_brl"] == pytest.approx(linha["custo_brl_real"] / 3 * 7)
    assert linha["disponivel_brl"] == pytest.approx(100 - 2.05 - 7 * por_usd, abs=0.01)

    codigo = "t" + uuid.uuid4().hex[:8]
    plano = (await cliente.post("/api/admin/planos", json={"codigo": codigo, "nome": "Teste", "descricao": "velha",
                                                           "preco_mensal_brl": 1, "bonus_mensal_brl": 0, "ativo": False})).json()
    mudou = await cliente.patch(f"/api/admin/planos/{plano['id']}", json={"descricao": None, "ordem": 3})
    assert mudou.status_code == 200 and mudou.json()["descricao"] is None and mudou.json()["nome"] == "Teste"
    await cliente.delete(f"/api/admin/planos/{plano['id']}")

    # Custo real em US$: só a equipe LawChat recebe.
    dele = (await cliente.get("/api/inicio/metricas", headers={"x-escritorio": esc, "x-visao": "gestor"})).json()
    nosso = (await cliente.get("/api/inicio/metricas", headers={"x-escritorio": esc})).json()
    assert dele["custo_periodo_usd"] is None and dele["serie"][-1]["custo_usd"] is None and dele["tokens"] == nosso["tokens"]
    assert nosso["custo_periodo_usd"] == pytest.approx(3.0)


async def test_status_mostra_integracao_fora_do_ar(monkeypatch):
    import httpx

    from app.gestao import rotas_status
    original = httpx.AsyncClient

    def cliente_com(status):
        return lambda **k: original(transport=httpx.MockTransport(lambda _p: httpx.Response(status)), **k)
    for status, situacao in ((503, "erro"), (404, "ok")):
        monkeypatch.setattr(httpx, "AsyncClient", cliente_com(status))
        assert (await rotas_status._alcancavel("https://x.exemplo"))[0] == situacao


async def test_varredura_do_crm_segue_depois_de_uma_conta_com_problema(monkeypatch):
    from app.banco import postgres
    from app.gestao import reconciliar_crm as rc
    anotados, varridas = [], []

    async def contas(*_a, **_k):
        return ["ruim", "boa"]

    async def token(*_a):
        return "t"

    async def varrer(_pool, conta, _helena):
        varridas.append(conta)
        if conta == "ruim":
            raise ValueError("card estranho")
        return {"feito": "incremental"}

    async def anotar(_pool, conta, erro):
        anotados.append((conta, erro))
    monkeypatch.setattr(rc, "contas_para_varrer", contas)
    monkeypatch.setattr(postgres, "token_helena", token)
    monkeypatch.setattr(rc, "varrer_escritorio", varrer)
    monkeypatch.setattr(rc, "_anotar_erro", anotar)
    feitos = await rc.Reconciliador(None, "https://api.helena.run").uma_rodada()
    assert varridas == ["ruim", "boa"] and anotados == [("ruim", "ValueError")] and [f["feito"] for f in feitos] == ["erro", "incremental"]


async def test_relatorio_que_sai_atrasado_fecha_na_hora_marcada(monkeypatch):
    """Os grupos saem um a um: o das 19h que sai às 19h40 não pode contar o que é do relatório de amanhã."""
    from datetime import datetime

    from app.gestao import relatorio_diario as rd
    visto = []

    class Pool:
        async def fetchrow(self, *_a):
            return {"situacao": "ok", "pular_sem_movimento": True}

        async def fetch(self, *_a):
            return [{"id_escritorio": "x", "id_grupo": "g", "hora": 19}]

        async def fetchval(self, *_a):
            return "envio"

        async def execute(self, *_a):
            return None

    async def preparar(_pool, _esc, *, agora):
        visto.append(agora)
        return {"sem_movimento": True, "numeros": {}, "texto": ""}
    monkeypatch.setattr(rd, "preparar", preparar)
    await rd.enviar_devidos(Pool(), None, agora=datetime(2026, 12, 15, 19, 40, tzinfo=rd.BRASILIA))
    assert visto == [datetime(2026, 12, 15, 19, 0, tzinfo=rd.BRASILIA)]
    assert rd.janela_do_resumo(visto[0], 19)[1] == datetime(2026, 12, 15, 19, 0, tzinfo=rd.BRASILIA)
