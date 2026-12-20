"""Recarga pelo Asaas (app/cobranca/asaas.py): referência filtrável, documento, cliente, Pix, cartão salvo, recarga
automática (gatilho, uma por vez, teto, recusa desliga), Pix Automático e webhook. O Asaas é falso (httpx.MockTransport)."""

import json
import os
import uuid

import httpx
import pytest

from app.cobranca import asaas, gateways

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
com_banco = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


# ============================================================================ sem banco
def test_referencia_filtravel_e_documento():
    rid = str(uuid.uuid4())
    assert asaas.referencia(rid) == f"recarga_ia:{rid}" and asaas.id_da_referencia(asaas.referencia(rid)) == rid
    assert asaas.id_da_referencia(rid) == rid and asaas.id_da_referencia("056984") is None and asaas.id_da_referencia(None) is None
    assert asaas.documento_valido("11.222.333/0001-81") and asaas.documento_valido("529.982.247-25")
    assert not asaas.documento_valido("11.222.333/0001-80") and not asaas.documento_valido("111.111.111-11")
    assert asaas._descricao("Coelho", 150).startswith("Créditos de IA LawChat · Coelho")


def test_validar_recarga_automatica():
    assert asaas.validar_recarga_auto({"ligada": True, "gatilho_brl": 20, "valor_brl": 100})["valor_brl"] == 100
    assert asaas.validar_recarga_auto({"ligada": False})["ligada"] is False
    for ruim in ({"ligada": True, "gatilho_brl": 1, "valor_brl": 100}, {"ligada": True, "gatilho_brl": 20},
                 {"ligada": True, "gatilho_brl": 20, "valor_brl": 100, "limite_mes_brl": 50}):
        with pytest.raises(asaas.ErroAsaas):
            asaas.validar_recarga_auto(ruim)


def test_painel_nunca_ve_o_token_do_cartao():
    cfg = {"cartao": {"token": "tok_secreto", "bandeira": "VISA", "final": "1234", "titular": "ANA"},
           "recarga_auto": {"ligada": True, "gatilho_brl": 10, "valor_brl": 50}}
    painel = asaas.para_painel(cfg)
    assert "tok_secreto" not in json.dumps(painel) and painel["cartao"]["final"] == "1234"


def test_webhook_le_a_referencia_com_prefixo():
    rid = str(uuid.uuid4())
    ev = gateways.GatewayAsaas("x").ler_webhook(
        {"id": "evt_9", "event": "PAYMENT_CONFIRMED", "payment": {"id": "pay_9", "externalReference": f"recarga_ia:{rid}"}})
    assert (ev.tipo, ev.id_recarga) == ("paga", rid)
    assert gateways.GatewayAsaas("x").ler_webhook({"event": "PAYMENT_CREDIT_CARD_INVALID", "payment": {}}).tipo == "cartao_invalido"


async def test_erro_do_asaas_vira_mensagem():
    def responder(pedido: httpx.Request) -> httpx.Response:
        assert pedido.headers["access_token"] == "chave"
        return httpx.Response(400, json={"errors": [{"code": "invalid_creditCard", "description": "Cartão recusado."}]})
    api = asaas.ApiAsaas("chave", "https://falso", httpx.AsyncClient(transport=httpx.MockTransport(responder)))
    with pytest.raises(asaas.ErroAsaas) as erro:
        await api.pedir("POST", "payments", {})
    assert erro.value.mensagem == "Cartão recusado." and erro.value.codigo == "invalid_creditCard"
    with pytest.raises(asaas.ErroAsaas):
        await asaas.ApiAsaas("", "https://falso").pedir("GET", "customers")


# ============================================================================ Asaas falso
class AsaasFalso:
    def __init__(self) -> None:
        self.pedidos: list[tuple[str, str, dict]] = []
        self.recusar_cartao = False
        self.n = 0
        self.prefixo = uuid.uuid4().hex[:8]

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        corpo = json.loads(pedido.content) if pedido.content else {}
        caminho = pedido.url.path
        self.pedidos.append((pedido.method, caminho, corpo))
        self.n += 1
        if caminho.endswith("/customers") and pedido.method == "GET":
            return httpx.Response(200, json={"object": "list", "data": []})
        if caminho.endswith("/customers"):
            return httpx.Response(200, json={"id": "cus_1", **corpo})
        if caminho.endswith("/pixQrCode"):
            return httpx.Response(200, json={"payload": "000201PIX", "encodedImage": "QUJD", "expirationDate": "2026-12-12 23:59:59"})
        if caminho.endswith("/creditCard/tokenizeCreditCard"):
            return httpx.Response(200, json={"creditCardToken": "tok_1", "creditCardBrand": "VISA", "creditCardNumber": "4444"})
        if caminho.endswith("/payments") and pedido.method == "POST":
            if corpo.get("billingType") == "CREDIT_CARD" and self.recusar_cartao:
                return httpx.Response(400, json={"errors": [{"code": "invalid", "description": "Transação não autorizada."}]})
            status = "CONFIRMED" if corpo.get("billingType") == "CREDIT_CARD" else "PENDING"
            return httpx.Response(200, json={"id": f"pay_{self.prefixo}_{self.n}", "status": status, "invoiceUrl": "https://asaas/i/1",
                                             "dueDate": corpo.get("dueDate")})
        if "pix/automatic/authorizations" in caminho:
            return httpx.Response(200, json={"id": f"aut_{self.prefixo}", "status": "CREATED", "payload": "PIXAUTO",
                                             "encodedImage": "QR", "subscriptionId": f"sub_{self.prefixo}"})
        return httpx.Response(404, json={})


def _api(falso: AsaasFalso) -> asaas.ApiAsaas:
    return asaas.ApiAsaas("chave", "https://falso", httpx.AsyncClient(transport=httpx.MockTransport(falso)))


async def _repo():
    from app.banco.postgres import RepositorioPostgres
    return await RepositorioPostgres.conectar(URL, max_conexoes=1)


async def _escritorio(pool) -> str:
    esc = str(await pool.fetchval(
        """insert into agentesia_escritorios (nome, dados_helena) values ('Asaas Adv',
           '{"conta": {"razao_social": "Asaas Advocacia", "documento": "11222333000181", "email_contato": "a@b.com"}}'::jsonb)
           returning id"""))
    await pool.execute("insert into agentesia_carteiras (id_escritorio, modo) values ($1::uuid, 'pre_pago')", esc)
    return esc


async def _saldo(pool, esc) -> float:
    return float(await pool.fetchval("select saldo_brl from agentesia_carteiras where id_escritorio = $1::uuid", esc))


@com_banco
async def test_pix_identificado_e_webhook_credita_uma_vez():
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        falso = AsaasFalso()
        rid = await pool.fetchval(
            "insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo) values ($1::uuid, 150, 'asaas', 'pix') returning id", esc)
        async with pool.acquire() as c:
            cob = await asaas.cobrar_pix(c, _api(falso), {"id": rid, "id_escritorio": esc, "valor_brl": 150}, "Asaas Adv")
        assert cob["pix_copia_cola"] == "000201PIX" and cob["pix_qr_base64"] == "QUJD"
        cliente = next(c for m, p, c in falso.pedidos if p.endswith("/customers") and m == "POST")
        assert cliente["groupName"] == "LawChat IA" and cliente["externalReference"] == f"lawchat_escritorio:{esc}"
        pagamento = next(c for m, p, c in falso.pedidos if p.endswith("/payments"))
        assert pagamento["description"].startswith("Créditos de IA LawChat") and pagamento["externalReference"] == f"recarga_ia:{rid}"
        await pool.execute("update agentesia_recargas set id_externo = $2 where id = $1", rid, cob["id_externo"])
        # o cliente fica guardado: a segunda cobrança não cria outro
        async with pool.acquire() as c:
            assert await asaas.garantir_cliente(c, _api(falso), esc) == "cus_1"
        corpo = {"id": "evt_" + uuid.uuid4().hex[:6], "event": "PAYMENT_RECEIVED",
                 "payment": {"id": cob["id_externo"], "externalReference": f"recarga_ia:{rid}"}}
        ev = gateways.GatewayAsaas("x").ler_webhook(corpo)
        assert await gateways.processar_evento(pool, "asaas", ev, corpo) == "creditada"
        assert await gateways.processar_evento(pool, "asaas", ev, corpo) == "repetido"
        assert await _saldo(pool, esc) == pytest.approx(150)
    finally:
        await repo.fechar()


@com_banco
async def test_recarga_automatica_no_cartao(monkeypatch):
    monkeypatch.setenv("AGENTESIA_GATEWAY_RECARGA", "asaas")
    monkeypatch.setenv("AGENTESIA_ASAAS_API_KEY", "chave")
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        falso = AsaasFalso()
        async with pool.acquire() as c:
            await asaas.tokenizar_cartao(c, _api(falso), esc, {"numero": "4444 4444 4444 4444", "titular": "ANA", "mes": 1,
                                                               "ano": 2030, "cvv": "123"},
                                         {"postalCode": "30140000", "addressNumber": "10", "phone": "31999999999"}, "1.2.3.4")
            await asaas.gravar_config(c, esc, {"recarga_auto": {"ligada": True, "gatilho_brl": 20, "valor_brl": 100,
                                                                "limite_mes_brl": 150}})
        cfg = json.dumps(await asaas.config_asaas(pool, esc))
        assert "4444 4444" not in cfg and "123" not in cfg.replace("1.2.3.4", "")
        # saldo 0 < gatilho 20: cobra R$ 100 no cartão e credita na hora
        async def pagas() -> int:
            return await pool.fetchval("select count(*) from agentesia_recargas where id_escritorio = $1::uuid and situacao = 'paga'", esc)
        await asaas.verificar_recargas_automaticas(pool, _api(falso))
        assert await _saldo(pool, esc) == pytest.approx(100) and await pagas() == 1
        # saldo 100 >= gatilho: nada
        await asaas.verificar_recargas_automaticas(pool, _api(falso))
        assert await pagas() == 1
        # saldo volta a 0: dentro dos 20 min não cobra de novo
        await pool.execute("select agentesia_carteira_lancar($1::uuid, 'ajuste', -100, null, 'teste')", esc)
        await asaas.verificar_recargas_automaticas(pool, _api(falso))
        assert await pagas() == 1
        # depois do intervalo, o teto do mês (150) segura a segunda de 100
        await pool.execute("update agentesia_recargas set criado_em = now() - interval '1 hour' where id_escritorio = $1::uuid", esc)
        await asaas.verificar_recargas_automaticas(pool, _api(falso))
        assert await pagas() == 1
        # sem teto: cartão recusado 3 vezes desliga e avisa
        auto = (await asaas.config_asaas(pool, esc))["recarga_auto"]
        await asaas.gravar_config(pool, esc, {"recarga_auto": {**auto, "limite_mes_brl": None}})
        falso.recusar_cartao = True
        for _ in range(3):
            await pool.execute("update agentesia_recargas set criado_em = now() - interval '1 hour' where id_escritorio = $1::uuid", esc)
            await asaas.verificar_recargas_automaticas(pool, _api(falso))
        assert await pagas() == 1
        auto = (await asaas.config_asaas(pool, esc))["recarga_auto"]
        assert auto["ligada"] is False and auto["falhas"] == 3
        assert await pool.fetchval("select count(*) from agentesia_eventos where id_escritorio = $1::uuid and tipo = 'recarga_automatica_recusada'", esc) == 3
    finally:
        await repo.fechar()


@com_banco
async def test_pix_automatico_credita_a_cobranca_do_mes():
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        falso = AsaasFalso()
        async with pool.acquire() as c:
            pix = await asaas.criar_pix_automatico(c, _api(falso), esc, 300, "Asaas Adv")
        assert pix["payload"] == "PIXAUTO" and pix["status"] == "CREATED"
        corpo = {"id": f"evt_a1{falso.prefixo}", "event": "PIX_AUTOMATIC_RECURRING_AUTHORIZATION_ACTIVATED",
                 "authorization": {"id": f"aut_{falso.prefixo}", "status": "ACTIVE"}}
        ev = gateways.GatewayAsaas("x").ler_webhook(corpo)
        assert await gateways.processar_evento(pool, "asaas", ev, corpo) == "pix_automatico_active"
        assert (await asaas.config_asaas(pool, esc))["pix_automatico"]["status"] == "ACTIVE"
        corpo = {"id": f"evt_a2{falso.prefixo}", "event": "PAYMENT_RECEIVED",
                 "payment": {"id": f"pay_mes{falso.prefixo}", "value": 300, "subscription": f"sub_{falso.prefixo}",
                             "externalReference": None}}
        ev = gateways.GatewayAsaas("x").ler_webhook(corpo)
        assert await gateways.processar_evento(pool, "asaas", ev, corpo) == "creditada"
        assert await _saldo(pool, esc) == pytest.approx(300)
        # pagamento de outra coisa da conta Asaas (sem referência e sem assinatura nossa): ignorado
        corpo = {"id": f"evt_a3{falso.prefixo}", "event": "PAYMENT_RECEIVED",
                 "payment": {"id": f"pay_outro{falso.prefixo}", "value": 99, "subscription": "sub_x"}}
        ev = gateways.GatewayAsaas("x").ler_webhook(corpo)
        assert await gateways.processar_evento(pool, "asaas", ev, corpo) == "recarga_nao_encontrada"
    finally:
        await repo.fechar()


@com_banco
async def test_cliente_achado_pelo_cnpj_e_titular_da_conta():
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        pedidos = []

        def responder(pedido: httpx.Request) -> httpx.Response:
            pedidos.append((pedido.method, pedido.url.path, dict(pedido.url.params)))
            if pedido.url.path.endswith("/customers") and pedido.url.params.get("cpfCnpj"):
                return httpx.Response(200, json={"data": [{"id": "cus_ja_existe"}]})
            if pedido.url.path.endswith("/customers"):
                return httpx.Response(200, json={"data": []})
            return httpx.Response(404, json={})
        api = asaas.ApiAsaas("chave", "https://falso", httpx.AsyncClient(transport=httpx.MockTransport(responder)))
        async with pool.acquire() as c:
            assert await asaas.garantir_cliente(c, api, esc) == "cus_ja_existe"
            assert not any(m == "POST" for m, _p, _q in pedidos)          # não criou outro cliente
            titular = await asaas.dados_titular(c, esc)
            assert titular["cpfCnpj"] == "11222333000181" and titular["email"] == "a@b.com"
            painel = asaas.titular_para_painel(titular)
            assert "11222333000181" not in json.dumps(painel) and set(painel["faltando"]) == {"postalCode", "addressNumber", "phone"}
            with pytest.raises(asaas.ErroAsaas):
                await asaas.tokenizar_cartao(c, api, esc, {"numero": "4111111111111111", "titular": "ANA", "mes": 1, "ano": 2030,
                                                           "cvv": "123"}, {}, "1.2.3.4")
    finally:
        await repo.fechar()

# ============================================================================ 20/12: revisão da cobrança
async def _evento(pool, tipo: str, rid, id_externo: str) -> str:
    corpo = {"id": "evt_" + uuid.uuid4().hex, "event": tipo, "payment": {"id": id_externo, "externalReference": f"recarga_ia:{rid}"}}
    return await gateways.processar_evento(pool, "asaas", gateways.GatewayAsaas("x").ler_webhook(corpo), corpo)


@com_banco
async def test_pagamento_de_recarga_cancelada_aqui_credita_e_nao_trava_o_webhook():
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        rid = await pool.fetchval(
            """insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, situacao, encerrada_em)
               values ($1::uuid, 150, 'asaas', 'pix', 'cancelada', now()) returning id""", esc)
        pay = "pay_" + uuid.uuid4().hex
        assert await _evento(pool, "PAYMENT_CONFIRMED", rid, pay) == "creditada"
        assert await _evento(pool, "PAYMENT_RECEIVED", rid, pay) == "creditada"      # o segundo aviso não credita de novo
        assert await _saldo(pool, esc) == pytest.approx(150)
        assert await _evento(pool, "PAYMENT_REFUNDED", rid, pay) == "estornada"
        assert await _evento(pool, "PAYMENT_RECEIVED", rid, pay) == "ja_estornada"   # fora de ordem: não devolve o crédito
        assert await _saldo(pool, esc) == pytest.approx(0)
    finally:
        await repo.fechar()


@com_banco
async def test_recarga_automatica_respeita_quem_desligou_no_meio_e_nao_fica_presa(monkeypatch):
    monkeypatch.setenv("AGENTESIA_GATEWAY_RECARGA", "asaas")
    monkeypatch.setenv("AGENTESIA_ASAAS_API_KEY", "chave")
    from app.banco.postgres import RepositorioPostgres
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=3)
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        auto = {"ligada": True, "gatilho_brl": 20, "valor_brl": 100, "falhas": 1}
        async with pool.acquire() as c:
            await asaas.gravar_config(c, esc, {"cliente_id": "cus_1", "cartao": {"token": "t"}, "recarga_auto": auto})
        # o servidor caiu no meio de uma cobrança há dois dias: não segura as próximas
        await pool.execute("""insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, detalhe, criado_em)
                              values ($1::uuid, 100, 'asaas', 'cartao', '{"automatica": true}', now() - interval '2 days')""", esc)
        falso = AsaasFalso()
        original = asaas.cobrar_cartao_salvo

        async def cobrar(*a, **k):
            await asaas.gravar_config(pool, esc, {"recarga_auto": {**auto, "ligada": False}})   # o cliente desliga agora
            return await original(*a, **k)
        monkeypatch.setattr(asaas, "cobrar_cartao_salvo", cobrar)
        assert await asaas._talvez_recarregar(pool, _api(falso), esc, "Asaas Adv") == 1
        depois = (await asaas.config_asaas(pool, esc))["recarga_auto"]
        assert depois["ligada"] is False and depois["falhas"] == 0
    finally:
        await repo.fechar()


@com_banco
async def test_pagar_com_cartao_sem_salvar_devolve_o_cartao_que_estava_salvo(monkeypatch):
    from types import SimpleNamespace

    from app.cobranca import rotas_pagamento as rp
    monkeypatch.setenv("AGENTESIA_GATEWAY_RECARGA", "asaas")
    monkeypatch.setenv("AGENTESIA_ASAAS_API_KEY", "chave")
    from app.banco.postgres import RepositorioPostgres
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=3)
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        async with pool.acquire() as c:
            await asaas.gravar_config(c, esc, {"cliente_id": "cus_1", "cartao": {"token": "salvo", "final": "1111"}})
        falso = AsaasFalso()
        api_falsa = _api(falso)
        monkeypatch.setattr(rp.asaas, "ApiAsaas", lambda: api_falsa)

        async def nada(**_k):
            return None
        monkeypatch.setattr(rp, "_repo", lambda _p: SimpleNamespace(pool=pool, registrar_alteracao=nada))
        dados = rp.Pagar(valor_brl=50, metodo="cartao", salvar_cartao=False,
                         cartao=rp.Cartao(numero="4444444444444444", titular="ANA", mes=1, ano=2030, cvv="123"),
                         titular=rp.Titular(cep="30140000", numero_endereco="10", telefone="31999999999"))
        pedido = SimpleNamespace(headers={}, client=None)
        ctx = SimpleNamespace(escritorio=lambda: esc, id_usuario=None)
        feito = await rp.pagar(dados, pedido, ctx)
        assert feito["situacao"] == "paga"
        assert next(c for _m, p, c in falso.pedidos if p.endswith("/payments"))["creditCardToken"] == "tok_1"
        assert (await asaas.config_asaas(pool, esc))["cartao"]["token"] == "salvo"
        # 20/12: o aviso de cartão inválido dessa cobrança é do cartão avulso, não do salvo
        async def invalido(rid) -> bool:
            pay = await pool.fetchval("select id_externo from agentesia_recargas where id = $1::uuid", str(rid))
            assert await _evento(pool, "PAYMENT_CREDIT_CARD_INVALID", rid, pay) == "cartao_invalido"
            return (await asaas.config_asaas(pool, esc))["cartao"].get("valido") is False
        assert not await invalido(feito["id"])
        no_salvo = await rp.pagar(rp.Pagar(valor_brl=50, metodo="cartao_salvo"), pedido, ctx)
        assert await invalido(no_salvo["id"])
        falso.recusar_cartao = True
        with pytest.raises(Exception):
            await rp.pagar(dados, pedido, ctx)
        assert (await asaas.config_asaas(pool, esc))["cartao"]["token"] == "salvo"
    finally:
        await repo.fechar()


def _app(pool, esc):
    from types import SimpleNamespace

    from fastapi import FastAPI

    from app.cobranca import rotas_pagamento
    from app.gestao.repositorio import RepositorioGestao
    from app.gestao.rotas import contexto, Contexto

    app = FastAPI()
    app.include_router(rotas_pagamento.api)
    app.state.gestao = RepositorioGestao(pool)
    app.state.cfg = SimpleNamespace()
    app.dependency_overrides[contexto] = lambda: Contexto({"id": None, "nome": "Gestor", "papel": "gestor"}, esc)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://painel")


@com_banco
async def test_recarga_paga_limpa_a_copia_do_saldo():
    """20/12: o Pix caía, a tela dizia "entrou no seu saldo" e o saldo do topo continuava o de antes (cópia de até 30 s)."""
    from app.gestao import cache_curto
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        rid = await pool.fetchval(
            "insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo) values ($1::uuid, 50, 'asaas', 'pix') returning id", esc)
        async with _app(pool, esc) as cliente:
            antes = cache_curto._geracao[0]
            assert (await cliente.get(f"/api/carteira/recargas/{rid}/situacao")).json()["situacao"] == "pendente"
            assert cache_curto._geracao[0] == antes                                  # esperando: não mexe nas cópias
            await pool.execute("update agentesia_recargas set situacao = 'paga' where id = $1", rid)      # webhook
            assert (await cliente.get(f"/api/carteira/recargas/{rid}/situacao")).json()["situacao"] == "paga"
            assert cache_curto._geracao[0] > antes
    finally:
        await repo.fechar()


@com_banco
async def test_estorno_que_chega_antes_da_confirmacao_nao_credita():
    """20/12: estorno de recarga ainda não creditada não marcava nada, e a confirmação atrasada creditava dinheiro devolvido."""
    repo = await _repo()
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        for situacao in ("cancelada", "pendente", "expirada"):
            for tipo in ("PAYMENT_REFUNDED", "PAYMENT_CHARGEBACK_REQUESTED"):
                rid = await pool.fetchval(
                    """insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, situacao)
                       values ($1::uuid, 150, 'asaas', 'pix', $2) returning id""", esc, situacao)
                pay = "pay_" + uuid.uuid4().hex
                assert await _evento(pool, tipo, rid, pay) == "estornada"
                assert await _evento(pool, "PAYMENT_CONFIRMED", rid, pay) == "ja_estornada"
        assert await _saldo(pool, esc) == pytest.approx(0)
        # devolução de só uma parte não segura o crédito inteiro
        rid = await pool.fetchval(
            "insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo) values ($1::uuid, 150, 'asaas', 'pix') returning id", esc)
        pay = "pay_" + uuid.uuid4().hex
        await _evento(pool, "PAYMENT_PARTIALLY_REFUNDED", rid, pay)
        assert await _evento(pool, "PAYMENT_CONFIRMED", rid, pay) == "creditada"
    finally:
        await repo.fechar()


@com_banco
async def test_dois_pagamentos_avulsos_juntos_nao_trocam_o_cartao_salvo(monkeypatch):
    """20/12: o cartão avulso passava pela config durante a cobrança; dois ao mesmo tempo deixavam um avulso salvo."""
    import asyncio
    from types import SimpleNamespace

    from app.cobranca import rotas_pagamento as rp
    monkeypatch.setenv("AGENTESIA_GATEWAY_RECARGA", "asaas")
    monkeypatch.setenv("AGENTESIA_ASAAS_API_KEY", "chave")
    from app.banco.postgres import RepositorioPostgres
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=3)
    pool = repo._pool
    try:
        esc = await _escritorio(pool)
        async with pool.acquire() as c:
            await asaas.gravar_config(c, esc, {"cliente_id": "cus_1", "cartao": {"token": "salvo", "final": "1111"}})
        falso, cobrados, salvo_durante = AsaasFalso(), [], []

        async def responder(pedido: httpx.Request) -> httpx.Response:
            corpo = json.loads(pedido.content) if pedido.content else {}
            if pedido.url.path.endswith("/creditCard/tokenizeCreditCard"):
                return httpx.Response(200, json={"creditCardToken": "tok_" + corpo["creditCard"]["number"][-1]})
            if pedido.url.path.endswith("/payments"):
                cobrados.append(corpo["creditCardToken"])
                while len(cobrados) < 2:                                  # os dois no meio da cobrança ao mesmo tempo
                    await asyncio.sleep(0.02)
                salvo_durante.append((await asaas.config_asaas(pool, esc))["cartao"]["token"])
            return falso(pedido)
        api_falsa = asaas.ApiAsaas("chave", "https://falso", httpx.AsyncClient(transport=httpx.MockTransport(responder)))
        monkeypatch.setattr(rp.asaas, "ApiAsaas", lambda: api_falsa)

        async def nada(**_k):
            return None
        monkeypatch.setattr(rp, "_repo", lambda _p: SimpleNamespace(pool=pool, registrar_alteracao=nada))
        ctx = SimpleNamespace(escritorio=lambda: esc, id_usuario=None)

        def pagar(final: str, salvar: bool = False):
            return rp.pagar(rp.Pagar(
                valor_brl=50, metodo="cartao", salvar_cartao=salvar,
                cartao=rp.Cartao(numero="444444444444444" + final, titular="ANA", mes=1, ano=2030, cvv="123"),
                titular=rp.Titular(cep="30140000", numero_endereco="10", telefone="31999999999")),
                SimpleNamespace(headers={}, client=None), ctx)
        await asyncio.wait_for(asyncio.gather(pagar("1"), pagar("2")), 20)
        assert sorted(cobrados) == ["tok_1", "tok_2"] and salvo_durante == ["salvo", "salvo"]
        assert (await asaas.config_asaas(pool, esc))["cartao"]["token"] == "salvo"
        await pagar("3", salvar=True)                                     # pediu para guardar: troca
        assert (await asaas.config_asaas(pool, esc))["cartao"]["token"] == "tok_3"
    finally:
        await repo.fechar()
