"""Notificações do painel no celular (app/push_celular.py e app/gestao/rotas_push_celular.py).

Os testes com banco só rodam com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py). Nada sai para a internet: o serviço
de notificação é um transporte falso do httpx.
"""

import json
import os
import uuid

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import push_celular as push
from app.gestao import rotas_push_celular
from tests.test_central_notificacoes import _escritorio, _semear_tudo
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")


def _privada(texto: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(push._de_b64(texto), "big"), ec.SECP256R1())


# ------------------------------------------------------------------ sem banco
def test_cifra_igual_ao_exemplo_da_rfc_8291():
    """Apêndice A da RFC 8291: mesmo sal e mesma chave efêmera têm de dar exatamente a mesma mensagem."""
    cifrado = push.cifrar(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg",
        sal=push._de_b64("DGv6ra1nlYgDCS1FRnbzlw"), efemera=_privada("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
    assert push._b64(cifrado) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95b"
        "Qpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_so_aceita_os_servicos_dos_navegadores():
    for bom in ("https://fcm.googleapis.com/fcm/send/abc", "https://web.push.apple.com/QABC", "https://updates.push.services.mozilla.com/wpush/v2/x",
                "https://db5p.notify.windows.com/w/?token=x"):
        assert push.endereco_valido(bom), bom
    for ruim in ("http://fcm.googleapis.com/x", "https://exemplo.com/x", "https://fcm.googleapis.com.exemplo.com/x", "https://127.0.0.1/x",
                 "https://a@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "https://fcm.googleapis.com:porta/x", "lixo"):
        assert not push.endereco_valido(ruim), ruim


def _ev(n, tipo="pediu_humano", escritorio="Escritório A"):
    return {"chave": f"e:{n}", "tipo": tipo, "id_lead": f"lead-{n}", "id_escritorio": "esc-1", "escritorio": escritorio}


def test_texto_nao_leva_dado_do_lead_e_muitos_viram_um():
    [(chaves, corpo)] = push.montar([_ev(1)], lawchat=True)
    n = json.loads(corpo)["notification"]
    assert chaves == ["e:1"] and n["title"] == "🙋 Um lead precisa da equipe" and n["body"] == "🏢 Conta: Escritório A"
    assert n["navigate"] == "https://painel.lawchat.com.br/atendimento?lead=lead-1&escritorio=esc-1"
    assert json.loads(corpo)["web_push"] == 8030
    n = json.loads(push.montar([_ev(1)], lawchat=False)[0][1])["notification"]        # cliente: só tem a conta dele
    assert "escritorio" not in n["navigate"] and n["body"] == "Toque para abrir a conversa"
    varios = push.montar([_ev(i) for i in range(5)] + [_ev(9, "contrato_assinado")], lawchat=True)
    textos = [json.loads(v[1])["notification"] for v in varios]
    assert [t["title"] for t in textos] == ["📝 Alerta de contrato assinado", "🙋 5 leads precisam da equipe"] and textos[0]["body"] == "🏢 Conta: Escritório A"
    # Contrato assinado nunca é juntado para a equipe LawChat, e é o único que já vem marcado para ela (dono, 29/12).
    assert len(push.montar([_ev(i, "contrato_assinado") for i in range(6)], lawchat=True)) == 6
    assert push.padrao(True) == ("assinado",) and push.padrao(False) == ("precisa", "assinado")


def test_sem_chave_fica_desligado(monkeypatch):
    monkeypatch.delenv("AGENTESIA_PUSH_CHAVE", raising=False)
    assert push.chave() is None
    monkeypatch.setenv("AGENTESIA_PUSH_CHAVE", "isto não é chave")
    assert push.chave() is None


def test_por_enquanto_so_a_equipe_lawchat(monkeypatch):
    monkeypatch.delenv("AGENTESIA_PUSH_CLIENTES", raising=False)
    assert push.liberado("dono_lawchat") and push.liberado("admin_lawchat") and not push.liberado("gestor")
    monkeypatch.setenv("AGENTESIA_PUSH_CLIENTES", "1")
    assert push.liberado("atendente")


# ------------------------------------------------------------------ com banco
def _aparelho(caminho):
    publica = push._b64(push._ponto(ec.generate_private_key(ec.SECP256R1()).public_key()))
    return {"endereco": f"https://fcm.googleapis.com/fcm/send/{caminho}-{uuid.uuid4().hex}", "chave": publica,
            "segredo": push._b64(os.urandom(16)), "aparelho": "Android"}


class _Servico:
    """Faz o papel do Google/Apple: guarda o que chegou e responde o que o teste mandar."""

    def __init__(self):
        self.pedidos, self.situacao = [], 201

    def __call__(self, pedido):
        self.pedidos.append(pedido)
        return httpx.Response(self.situacao)

    def cliente(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pg
async def test_liga_recebe_uma_vez_e_some_ao_sair(ambiente, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AGENTESIA_PUSH_CHAVE", push._b64(os.urandom(32)))
    monkeypatch.setenv("AGENTESIA_PUSH_CLIENTES", "1")
    cliente, _simulada, _email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_push_celular.api)
    pool = banco._pool
    await pool.execute("delete from agentesia_push_inscricoes")
    marca = uuid.uuid4().hex[:6]
    esc_a, canal_a, agente_a, email_a = await _escritorio(pool, f"Push A {marca}")
    esc_b, canal_b, agente_b, _ = await _escritorio(pool, f"Push B {marca}")
    await _entrar(cliente, email_a, "senha-gestor-123")
    d = (await cliente.get("/api/notificacoes-celular")).json()
    assert d["disponivel"] and d["escolhidos"] == ["precisa", "assinado"] and d["opcoes_contas"] is None      # cliente não vê contas
    meu = _aparelho("a")
    assert (await cliente.post("/api/notificacoes-celular/ligar", json=meu)).status_code == 200
    assert (await cliente.post("/api/notificacoes-celular/ligar", json={**meu, "endereco": "https://exemplo.com/x/y"})).status_code == 422
    assert (await cliente.post("/api/notificacoes-celular/ligar", json=meu, headers={"origin": "https://outro.site"})).status_code == 403

    await _semear_tudo(pool, esc_a, canal_a, agente_a, marca)
    await _semear_tudo(pool, esc_b, canal_b, agente_b, marca)              # outra conta: não chega a este gestor
    servico = _Servico()
    async with servico.cliente() as http:
        assert await push.varrer(pool, http) == 2                          # pediu atendente + contrato assinado
        assert await push.varrer(pool, http) == 0                          # já saíram
    assert {str(p.url) for p in servico.pedidos} == {meu["endereco"]}
    assert servico.pedidos[0].headers["authorization"].startswith("vapid t=") and servico.pedidos[0].headers["ttl"] == "14400"

    # Falha passageira: tenta de novo na próxima passada. Aparelho que saiu (410): apaga.
    await pool.execute("delete from agentesia_push_enviados")
    servico.situacao = 503
    async with servico.cliente() as http:
        assert await push.varrer(pool, http) == 0
        servico.situacao = 201
        assert await push.varrer(pool, http) == 2
        await pool.execute("delete from agentesia_push_enviados")
        servico.situacao = 410
        assert await push.varrer(pool, http) == 0
    assert await pool.fetchval("select count(*) from agentesia_push_inscricoes") == 0

    await cliente.post("/api/notificacoes-celular/ligar", json=meu)
    assert (await cliente.post("/api/notificacoes-celular/conferir", json={"endereco": meu["endereco"]})).json() == {"ligado": True}
    await cliente.post("/api/notificacoes-celular/desligar", json={"endereco": meu["endereco"]})
    assert await pool.fetchval("select count(*) from agentesia_push_inscricoes") == 0


@pg
async def test_aparelho_que_troca_de_pessoa_e_contas_da_lawchat(ambiente, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AGENTESIA_PUSH_CHAVE", push._b64(os.urandom(32)))
    monkeypatch.delenv("AGENTESIA_PUSH_CLIENTES", raising=False)
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_push_celular.api)
    pool = banco._pool
    await pool.execute("delete from agentesia_push_inscricoes")
    marca = uuid.uuid4().hex[:6]
    esc_a, canal_a, agente_a, email_a = await _escritorio(pool, f"Push C {marca}")
    esc_b, canal_b, agente_b, _ = await _escritorio(pool, f"Push D {marca}")

    await _entrar(cliente, email_admin, "senha-admin-123")
    d = (await cliente.get("/api/notificacoes-celular")).json()
    assert d["contas"] is None and {esc_a, esc_b} <= {c["id"] for c in d["opcoes_contas"]}
    meu = _aparelho("lawchat")
    await cliente.post("/api/notificacoes-celular/ligar", json=meu)
    r = await cliente.put("/api/notificacoes-celular/preferencias", json={"grupos": ["precisa", "inventado"], "contas": [esc_a, str(uuid.uuid4())]})
    assert r.json() == {"ok": True, "escolhidos": ["precisa"], "contas": [esc_a]}
    await _semear_tudo(pool, esc_a, canal_a, agente_a, marca)
    await _semear_tudo(pool, esc_b, canal_b, agente_b, marca)
    servico = _Servico()
    async with servico.cliente() as http:
        assert await push.varrer(pool, http) == 1                          # só a conta A, só "precisa"

    # Cliente ainda não liberado: não liga. E o celular que era de outra pessoa deixa de receber os avisos dela.
    await cliente.post("/api/sair")
    await _entrar(cliente, email_a, "senha-gestor-123")
    assert (await cliente.get("/api/notificacoes-celular")).json() == {"disponivel": False}
    assert (await cliente.post("/api/notificacoes-celular/ligar", json=_aparelho("b"))).status_code == 403
    assert (await cliente.post("/api/notificacoes-celular/conferir", json={"endereco": meu["endereco"]})).json() == {"ligado": False}
    assert await pool.fetchval("select count(*) from agentesia_push_inscricoes") == 0


def test_ficha_do_aplicativo_e_arquivo_das_notificacoes():
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    ficha = json.loads((raiz / "painel" / "public" / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert ficha["display"] == "standalone" and ficha["start_url"] == "/" and ficha["scope"] == "/"
    for icone in ficha["icons"]:
        assert (raiz / "painel" / "public" / icone["src"].split("?")[0].lstrip("/")).is_file()
    sw = (raiz / "painel" / "public" / "sw.js").read_text(encoding="utf-8")
    # guarda só os arquivos do painel: nada de /api (dado de lead) nem de mídia no aparelho
    assert 'startsWith("/assets/")' in sw and "/^\\/(api|midia" in sw


def test_pedido_que_so_le_nao_esvazia_o_cache():
    """29/12: a lista do Atendimento lê as conversas por POST a cada atualização; isso apagava o cache da tela e do servidor."""
    from pathlib import Path

    from app.gestao import cache_curto
    tela = (Path(__file__).resolve().parent.parent / "painel" / "src" / "api.ts").read_text(encoding="utf-8")
    lista = tela.split("const NAO_ALTERAM = [")[1].split("]")[0]
    for caminho in ("/supervisao/conversas", "/notificacoes-celular/conferir"):
        assert f'"{caminho}"' in lista and f"/api{caminho}" in cache_curto._NAO_ALTERAM
    from app.main import _SEMPRE_CONFERIDOS
    assert {"sw.js", "manifest.webmanifest"} <= set(_SEMPRE_CONFERIDOS)


def test_a_de_teste_da_equipe_e_igual_a_de_contrato_assinado():
    n = json.loads(push.mensagem_de_teste(True))["notification"]
    assert n["title"] == "📝 Alerta de contrato assinado" and n["body"] == "🏢 Conta: Escritório de exemplo (teste)"
    assert n["tag"].startswith("teste:")
    assert json.loads(push.mensagem_de_teste(False))["notification"]["title"] == "Notificações ligadas"


@pg
async def test_de_teste_vai_para_todos_os_aparelhos_da_pessoa_e_diz_a_resposta(ambiente, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AGENTESIA_PUSH_CHAVE", push._b64(os.urandom(32)))
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_push_celular.api)
    pool = banco._pool
    await pool.execute("delete from agentesia_push_inscricoes")
    await _entrar(cliente, email_admin, "senha-admin-123")
    um, dois, servico = _aparelho("um"), _aparelho("dois"), _Servico()
    real = httpx.AsyncClient
    monkeypatch.setattr(push.httpx, "AsyncClient", lambda **_: real(transport=httpx.MockTransport(servico)))
    assert (await cliente.post("/api/notificacoes-celular/testar", json={})).json() == {"ok": False, "aparelhos": []}
    for a in (um, dois):
        await cliente.post("/api/notificacoes-celular/ligar", json=a)
    r = (await cliente.post("/api/notificacoes-celular/testar", json={})).json()
    assert r["ok"] and [a["resposta"] for a in r["aparelhos"]] == [201, 201]
    assert {str(p.url) for p in servico.pedidos} == {um["endereco"], dois["endereco"]} and um["endereco"] not in json.dumps(r)
    assert len((await cliente.post("/api/notificacoes-celular/testar", json={"endereco": um["endereco"]})).json()["aparelhos"]) == 1
    servico.situacao = 403
    assert (await cliente.post("/api/notificacoes-celular/testar", json={"endereco": um["endereco"]})).status_code == 502
    assert (await cliente.post("/api/notificacoes-celular/testar", json={})).json()["aparelhos"][0]["resposta"] == 403
