"""A tela dos três contratos do BPC (GET/PUT /integracoes/contrato-por-caso), nas duas ferramentas de assinatura."""
import os
import uuid

import httpx
import pytest

from app.canal.tramitasign import TramitaSign
from app.canal.zapsign import ZapSign
from app.contrato import escolha
from db.testes.tramitasign_falso import TramitaFalso, _var
from tests.test_gestao import ambiente  # noqa: F401

pytestmark = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")

BASICO = ["NOME", "CPF", "Endereço", "Número", "Bairro", "Cidade", "Estado", "CEP"]
MODELOS = {"m-crianca": BASICO + ["Qual o nome completo do(a) menor?", "Qual o CPF do(a) menor?"], "m-adulto": BASICO + ["Profissão"],
           "m-rogo": BASICO + ["Nome de quem assina a rogo", "CPF de quem assina a rogo", "Testemunha 1", "Testemunha 2"], "m-vazio": ["Foro"]}
TESTEMUNHAS = [{"nome": "Bia Costa", "email": "bia@exemplo.com"}, {"nome": "Leo Dias", "email": "leo@exemplo.com"}]


def _zap(pedido):
    partes = pedido.url.path.strip("/").split("/")
    if len(partes) == 3:
        return httpx.Response(200, json={"results": [{"token": k, "name": f"Contrato {k}"} for k in MODELOS]})
    return httpx.Response(200, json={"inputs": [{"variable": "{{%s}}" % v} for v in MODELOS[partes[3]]]})


async def _conta(cliente, email_admin, pool, monkeypatch, slug="bpc-loas-geral"):
    from app.gestao import rotas, rotas_tramitasign
    from tests.test_gestao import _entrar
    await _entrar(cliente, email_admin, "senha-admin-123")
    esc = (await cliente.post("/api/admin/escritorios", json={"nome": "Casos", "id_conta_helena": str(uuid.uuid4()),
                                                              "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]["id"]
    h = {"x-escritorio": esc}
    produto = (await cliente.post("/api/admin/biblioteca/produtos/padrao", json={"nome": f"{slug} {uuid.uuid4().hex[:4]}", "area_juridica": "Previdenciário", "descricao": "x"})).json()
    await cliente.patch(f"/api/admin/biblioteca/produtos/{produto['id']}", json={"status": "publicado"})
    ativado = (await cliente.post("/api/produtos-ativados/rascunho", headers=h, json={"id_produto_biblioteca": produto["id"]})).json()["id"]
    for tipo in ("zapsign", "tramitasign"):
        s = await pool.fetchval("select vault.create_secret($1, 'teste')", "chave-" + uuid.uuid4().hex)
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao, config) values ($1::uuid, $2, $3, 'ok', '{}')", esc, tipo, s)
    falso = TramitaFalso()
    falso.modelos[310] = {"title": "Contrato a rogo", "variables": [*falso.modelos[303]["variables"], _var("nome_rogado", "Nome de quem assina a rogo", "livre"),
                                                                    _var("cpf_rogado", "CPF de quem assina a rogo", "livre"), _var("foro", "Foro", "livre")]}
    monkeypatch.setattr(rotas, "_zapsign_com", lambda token, amb: ZapSign(token, "https://z", httpx.AsyncClient(transport=httpx.MockTransport(_zap))))
    monkeypatch.setattr(rotas_tramitasign, "cliente",
                        lambda token, u=None: TramitaSign(token, http=httpx.AsyncClient(transport=httpx.MockTransport(falso)), id_usuario=u))
    return h, esc, ativado


@pytest.fixture(autouse=True)
def _todas_liberadas(monkeypatch):
    from app.gestao import rotas_contrato_caso
    monkeypatch.setattr(rotas_contrato_caso, "LIBERADAS", None)


async def test_conta_fora_da_lista_segue_com_um_contrato_so(ambiente, monkeypatch):  # noqa: F811
    from app.gestao import rotas_contrato_caso as r
    cliente, _s, email, banco = ambiente
    h, esc, ativado = await _conta(cliente, email, banco._pool, monkeypatch)
    rota = f"/api/integracoes/contrato-por-caso/zapsign/{ativado}"
    monkeypatch.setattr(r, "LIBERADAS", frozenset({str(uuid.uuid4())}))
    assert (await cliente.get(rota, headers=h)).json() == {"aplica": False}
    dois = {"casos": {"crianca": {"id_modelo": "m-crianca"}, "adulto": {"id_modelo": "m-adulto"}}}
    assert (await cliente.put(rota, headers=h, json=dois)).status_code == 409
    monkeypatch.setattr(r, "LIBERADAS", frozenset({esc}))
    assert (await cliente.get(rota, headers=h)).json()["aplica"]


async def test_zapsign_tres_campos(ambiente, monkeypatch):  # noqa: F811
    cliente, _s, email, banco = ambiente
    h, esc, ativado = await _conta(cliente, email, banco._pool, monkeypatch)
    rota = f"/api/integracoes/contrato-por-caso/zapsign/{ativado}"
    lido = (await cliente.get(rota, headers=h)).json()
    assert lido["aplica"] and lido["casos"] == {} and len(lido["modelos"]) == 4

    async def conferir(uso, m):
        return (await cliente.get(f"{rota}/conferir", headers=h, params={"uso": uso, "id_modelo": m})).json()
    assert (await conferir("crianca", "m-crianca"))["faltam"] == []
    assert (await conferir("crianca", "m-adulto"))["faltam"] == ["nome da criança", "CPF da criança"]
    assert (await conferir("adulto", "m-crianca"))["de_crianca"] and not (await conferir("adulto", "m-adulto"))["de_crianca"]
    assert (await conferir("a_rogo", "m-rogo"))["faltam"] == [] and len((await conferir("a_rogo", "m-adulto"))["faltam"]) == 2

    # Um só: item simples, como sempre foi.
    assert (await cliente.put(rota, headers=h, json={"casos": {"crianca": {"id_modelo": "m-crianca"}}})).status_code == 200
    [item] = (await banco.config_zapsign(esc))["modelos"]
    assert "casos" not in item and item["obrigatorios"] == list(__import__("app.contrato.dados", fromlist=["x"]).OBRIGATORIOS_PADRAO)
    assert set((await cliente.get(rota, headers=h)).json()["casos"]) == {"crianca"}

    tres = {"casos": {"crianca": {"id_modelo": "m-crianca"}, "adulto": {"id_modelo": "m-adulto"}, "a_rogo": {"id_modelo": "m-rogo"}}}
    sem = await cliente.put(rota, headers=h, json=tres)
    assert sem.status_code == 400 and "duas testemunhas" in sem.json()["detail"]
    igual = await cliente.put(rota, headers=h, json={**tres, "testemunhas": [TESTEMUNHAS[0]] * 2})
    assert igual.status_code == 400
    feito = await cliente.put(rota, headers=h, json={**tres, "testemunhas": TESTEMUNHAS})
    assert feito.status_code == 200, feito.text
    config = await banco.config_zapsign(esc)
    [item] = config["modelos"]
    assert set(item["casos"]) == {"crianca", "adulto", "a_rogo"} and item["id_modelo"] == "m-crianca" and item["padrao"]
    assert "cpfdomenor" in item["casos"]["crianca"]["obrigatorios"] and "profissao" in item["casos"]["adulto"]["obrigatorios"]
    assert {"variavel": "CPF de quem assina a rogo", "campo": "rogo_cpf"} in item["casos"]["a_rogo"]["mapeamento"]
    assert escolha.motivo_sem_testemunhas(config) == ""

    # Tela antiga aberta (só conhece um modelo): não apaga os três.
    antiga = await cliente.put(f"/api/integracoes/zapsign/produtos/{ativado}", headers=h, json={"id_modelo": "m-adulto"})
    assert antiga.status_code == 409 and "Recarregue" in antiga.json()["detail"]
    lista = await cliente.put("/api/integracoes/zapsign/config", headers=h, json={"modelos": [{"id_modelo": "m-adulto"}], "lista_completa": True})
    assert lista.status_code == 409 and len((await banco.config_zapsign(esc))["modelos"][0]["casos"]) == 3
    # Os lembretes e o modelo geral continuam salvando.
    assert (await cliente.put("/api/integracoes/zapsign/config", headers=h, json={"modelos": [], "limite_versoes": 4})).status_code == 200
    assert len((await banco.config_zapsign(esc))["modelos"][0]["casos"]) == 3

    # O mesmo modelo nos três campos é um contrato só; modelo sem campo do cliente não entra.
    assert (await cliente.put(rota, headers=h, json={"casos": {u: {"id_modelo": "m-adulto"} for u in tres["casos"]}})).json()["varios"] is False
    assert "casos" not in (await banco.config_zapsign(esc))["modelos"][0]
    assert (await cliente.put(rota, headers=h, json={"casos": {"adulto": {"id_modelo": "m-vazio"}}})).status_code == 400


async def test_tramitasign_tres_campos_e_troca(ambiente, monkeypatch):  # noqa: F811
    cliente, _s, email, banco = ambiente
    h, esc, ativado = await _conta(cliente, email, banco._pool, monkeypatch)
    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "s" * 40)
    rota = f"/api/integracoes/contrato-por-caso/tramitasign/{ativado}"
    zap = {"casos": {"crianca": {"id_modelo": "m-crianca"}, "adulto": {"id_modelo": "m-adulto"}}}
    assert (await cliente.put(rota.replace("tramitasign", "zapsign"), headers=h, json=zap)).status_code == 200
    conf = (await cliente.get(f"{rota}/conferir", headers=h, params={"uso": "a_rogo", "id_modelo": "310"})).json()
    assert [v["nome"] for v in conf["perguntar"]] == ["foro"] and conf["faltam"] == []
    corpo = {"casos": {"adulto": {"id_modelo": "302,303"}, "a_rogo": {"id_modelo": "310"}}, "id_usuario": "user_1",
             "testemunhas": [{"id_usuario": "user_1"}, {"id_usuario": "user_2"}]}
    falta = await cliente.put(rota, headers=h, json=corpo)
    assert falta.status_code == 400 and "Foro" in falta.json()["detail"] and "A rogo" in falta.json()["detail"]
    corpo["casos"]["a_rogo"]["mapeamento"] = [{"variavel": "foro", "campo": "@fixo", "valor": "Goiânia"}]
    feito = await cliente.put(rota, headers=h, json=corpo)
    assert feito.status_code == 200, feito.text
    config = await banco.config_zapsign(esc)
    assert config["provedor"] == "tramitasign" and config["modelos"][0]["casos"]["adulto"]["id_modelo"] == "302,303"
    assert [t["nome"] for t in config["testemunhas"]] == ["Dra. Ana Souza", "Bruno Lima"]
    # De volta à ZapSign, que também tem os casos: pode. Sem eles lá, a troca avisa.
    assert (await cliente.put("/api/integracoes/assinador", headers=h, json={"assinador": "zapsign"})).status_code == 200
    await banco._pool.execute("update agentesia_integracoes set config = config #- '{modelos,0,casos}' where id_escritorio = $1::uuid and tipo = 'tramitasign'", esc)
    trava = await cliente.put("/api/integracoes/assinador", headers=h, json={"assinador": "tramitasign"})
    assert trava.status_code == 409 and "contrato para cada caso" in trava.json()["detail"]


async def test_fora_do_bpc_segue_a_tela_de_um_contrato(ambiente, monkeypatch):  # noqa: F811
    cliente, _s, email, banco = ambiente
    h, _esc, ativado = await _conta(cliente, email, banco._pool, monkeypatch, slug="auxilio-acidente")
    rota = f"/api/integracoes/contrato-por-caso/zapsign/{ativado}"
    assert (await cliente.get(rota, headers=h)).json() == {"aplica": False}
    assert (await cliente.put(rota, headers=h, json={"casos": {"adulto": {"id_modelo": "m-adulto"}}})).status_code == 409
