"""Resumo de conversas (app/resumo_conversa, app/entrada_resumo.py): o pop-up do botão do CRM da Helena.

Sem banco: períodos, pedido ao modelo, bloqueios (plano, lead sem IA, saldo), nota no atendimento, anotação, pedidos
salvos e o app HTTP com leitor, modelo e Helena falsos.
Com AGENTESIA_TESTE_PG_URL: o histórico e os pedidos de verdade (028) e a régua do plano.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.analista.servico import Contexto
from app.entrada_resumo import criar_app
from app.modelo import Chamada, ModeloFalso
from app.resumo_conversa import servico

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
AGORA = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


def _msg(autor, texto, horas_atras=0.0, tipo="texto"):
    return {"autor": autor, "tipo": tipo, "texto": texto, "texto_extraido": None,
            "enviada_em": AGORA - timedelta(hours=horas_atras)}


def _contexto(**extra):
    base = dict(id_escritorio="esc", id_lead="lead", id_contato="ctt",
                situacao=[{"agente": "Júlia", "produto": "BPC", "etapa": "sdr", "estado": "ativo"}],
                mensagens=[_msg("lead", "Oi, sou o João, faz 10 dias", 240), _msg("ia", "Olá João!", 239.9),
                           _msg("lead", "Mandei o laudo hoje", 0.5), _msg("ia", "Recebido!", 0.4)])
    base.update(extra)
    return Contexto(**base)


class LeitorFalso:
    def __init__(self, contexto=None, *, bloqueado=False, plano=True, token="tk", saldo=42.5):
        self.contexto, self._bloqueado, self.plano, self.token, self._saldo = contexto, bloqueado, plano, token, saldo
        self.custos, self.resumos, self.lista_pedidos = [], [], []

    async def ler(self, *, id_conta, id_contato, id_atendimento):
        return self.contexto

    async def bloqueado(self, id_escritorio):
        return self._bloqueado

    async def saldo(self, id_escritorio):
        return self._saldo

    async def gravar_chamadas(self, *, id_escritorio, id_lead, chamadas):
        self.custos.append((id_escritorio, id_lead, chamadas))

    async def plano_ok(self, *, id_escritorio=None, id_conta=None):
        return self.plano

    async def planos_que_liberam(self, *, id_conta):
        return {"atual": {"nome": "Prata", "selo": "🥈"}, "liberam": [{"nome": "Ouro", "selo": "🥇"}]}

    async def tem_ia(self, *, id_conta, id_contato):
        return None if self.contexto is None else any(s.get("agente") for s in self.contexto.situacao)

    async def escritorio(self, *, id_conta, id_contato):
        return self.contexto.id_escritorio if self.contexto else None

    async def token_helena(self, id_escritorio):
        return self.token

    async def gravar_resumo(self, **dados):
        self.resumos.append({**dados, "id": f"r{len(self.resumos) + 1}", "criado_em": AGORA})
        return self.resumos[-1]["id"]

    async def historico(self, *, id_conta, id_contato, limite):
        return list(reversed(self.resumos))[:limite] if self.contexto else None

    async def pedidos(self, *, id_escritorio):
        return list(self.lista_pedidos)

    async def salvar_pedido(self, *, id_escritorio, id_pedido, titulo, texto, autor):
        if id_pedido:
            for p in self.lista_pedidos:
                if p["id"] == id_pedido:
                    p.update(titulo=titulo, texto=texto)
                    return id_pedido
            return None
        self.lista_pedidos.append({"id": f"p{len(self.lista_pedidos) + 1}", "titulo": titulo, "texto": texto, "autor": autor})
        return self.lista_pedidos[-1]["id"]

    async def apagar_pedido(self, *, id_escritorio, id_pedido):
        antes = len(self.lista_pedidos)
        self.lista_pedidos = [p for p in self.lista_pedidos if p["id"] != id_pedido]
        return len(self.lista_pedidos) < antes


class HelenaFalsa:
    def __init__(self, falha=False):
        self.notas, self.falha = [], falha

    async def nota(self, *, token, id_sessao, texto):
        if self.falha:
            raise RuntimeError("HTTP 500")
        self.notas.append({"token": token, "sessao": id_sessao, "texto": texto})


IDS = {"id_da_conta": str(uuid.uuid4()), "id_do_contato": "c1", "id_do_atendimento": "s1", "nome_usuario": "Carla"}


def _modelo(texto="Situação: BPC, segue respondendo."):
    return ModeloFalso({servico.PAPEL: lambda _s, _c: {"resumo": texto}})


# ----------------------------------------------------------------------------- texto
def test_periodo_filtra_pela_data_da_mensagem():
    msgs = _contexto().mensagens
    assert len(servico.mensagens_do_periodo(msgs, timedelta(hours=1), AGORA)) == 2
    assert len(servico.mensagens_do_periodo(msgs, timedelta(days=7), AGORA)) == 2
    assert len(servico.mensagens_do_periodo(msgs, timedelta(days=11), AGORA)) == 4
    assert servico.mensagens_do_periodo(msgs, None, AGORA) == msgs


def test_pedido_leva_situacao_conversa_e_o_pedido():
    ctx = _contexto(fatos=[{"chave": "nome", "valor": "João", "trecho": "sou o João"}])
    texto = servico.montar_pedido(ctx, ctx.mensagens[2:], "Liste os documentos", periodo="Última 1 hora")
    assert "SITUAÇÃO NO SISTEMA:\n- agente: Júlia; produto: BPC" in texto
    assert "CONVERSA (Última 1 hora):" in texto and "Mandei o laudo hoje" in texto and "sou o João, faz" not in texto
    assert 'nome: João (trecho do lead: "sou o João")' in texto
    assert texto.endswith("PEDIDO:\nListe os documentos")


def test_nota_tem_titulo_e_assinatura_e_cabe_na_helena():
    assert servico.texto_da_nota("Últimas 24 horas", "Resumo", "Carla") == \
        "📝 Resumo da conversa · Últimas 24 horas\n\nResumo\n\n— Pedido por: Carla"
    assert servico.texto_da_nota("Anotação", "Ligar amanhã", None, anotacao=True) == "📌 Anotação\n\nLigar amanhã"
    assert len(servico.texto_da_nota("Período total", "x" * 9000, "Carla")) <= 4000


def test_papel_proprio_no_consumo():
    from app.cobranca.rotas import NOMES_PAPEL
    assert servico.PAPEL != "resumo_conversa"            # esse é a memória interna da IA
    assert NOMES_PAPEL[servico.PAPEL] == "Resumo de conversas"


# ----------------------------------------------------------------------------- gerar
async def test_gera_cobra_poe_nota_e_guarda():
    leitor, helena, modelo = LeitorFalso(_contexto()), HelenaFalsa(), _modelo()
    r = await servico.gerar(leitor, modelo, helena, {**IDS, "tipo": "24h"}, agora=AGORA)
    assert r.status == 200 and r.nota_enviada and r.aviso is None
    assert r.texto == "Situação: BPC, segue respondendo." and r.titulo == "Últimas 24 horas"
    assert helena.notas == [{"token": "tk", "sessao": "s1",
                             "texto": "📝 Resumo da conversa · Últimas 24 horas\n\nSituação: BPC, segue respondendo.\n\n— Pedido por: Carla"}]
    assert leitor.custos[0][:2] == ("esc", "lead")
    assert leitor.resumos[0]["tipo"] == "24h" and leitor.resumos[0]["autor"] == "Carla" and leitor.resumos[0]["nota_enviada"]
    pedido = modelo.pedidos[0]
    assert pedido["papel"] == servico.PAPEL and "Mandei o laudo" in pedido["conteudo"] and "faz 10 dias" not in pedido["conteudo"]


@pytest.mark.parametrize("corpo, esperado", [
    ({"tipo": "modelo", "modelo": "ficha_cadastral"}, "FICHA CADASTRAL"),
    ({"tipo": "personalizado", "pedido": "Qual a cidade?", "titulo": "Cidade"}, "Qual a cidade?"),
])
async def test_modelo_pronto_e_personalizado_usam_a_conversa_toda(corpo, esperado):
    leitor, modelo = LeitorFalso(_contexto()), _modelo()
    r = await servico.gerar(leitor, modelo, HelenaFalsa(), {**IDS, **corpo}, agora=AGORA)
    assert r.status == 200
    assert esperado in modelo.pedidos[0]["conteudo"] and "faz 10 dias" in modelo.pedidos[0]["conteudo"]


@pytest.mark.parametrize("corpo, texto", [
    ({"tipo": "semana"}, servico.TIPO_INVALIDO),
    ({"tipo": "modelo", "modelo": "nao_existe"}, servico.TIPO_INVALIDO),
    ({"tipo": "personalizado", "pedido": "  "}, servico.SEM_PEDIDO),
])
async def test_pedido_invalido_nao_chama_ia(corpo, texto):
    leitor, modelo = LeitorFalso(_contexto()), _modelo()
    r = await servico.gerar(leitor, modelo, HelenaFalsa(), {**IDS, **corpo})
    assert (r.status, r.texto) == (400, texto) and not modelo.pedidos and not leitor.custos


@pytest.mark.parametrize("leitor, status, texto", [
    (LeitorFalso(None), 404, servico.NAO_ACHOU),
    (LeitorFalso(_contexto(), plano=False), 403, servico.SEM_PLANO),
    (LeitorFalso(_contexto(situacao=[{"estado": "ativo"}])), 409, servico.SEM_IA),
    (LeitorFalso(_contexto(), bloqueado=True), 402, servico.SEM_SALDO),
])
async def test_bloqueios_antes_da_ia_sem_custo(leitor, status, texto):
    modelo, helena = _modelo(), HelenaFalsa()
    r = await servico.gerar(leitor, modelo, helena, {**IDS, "tipo": "total"}, agora=AGORA)
    assert (r.status, r.texto) == (status, texto)
    assert not modelo.pedidos and not leitor.custos and not helena.notas and not leitor.resumos


async def test_sem_mensagens_no_periodo_nao_cobra():
    leitor, modelo = LeitorFalso(_contexto(mensagens=[_msg("lead", "oi", 30)])), _modelo()
    r = await servico.gerar(leitor, modelo, HelenaFalsa(), {**IDS, "tipo": "1h"}, agora=AGORA)
    assert (r.status, r.texto) == (200, servico.SEM_MENSAGENS) and not modelo.pedidos and not leitor.custos


async def test_falha_do_modelo_cobra_o_que_gastou_e_avisa():
    leitor = LeitorFalso(_contexto())
    r = await servico.gerar(leitor, ModeloFalso({}), HelenaFalsa(), {**IDS, "tipo": "total"}, agora=AGORA)
    assert (r.status, r.texto) == (502, servico.FALHOU)
    assert leitor.custos and not leitor.custos[0][2][0].sucesso and not leitor.resumos


async def test_nota_que_falha_nao_perde_o_resumo():
    leitor = LeitorFalso(_contexto())
    r = await servico.gerar(leitor, _modelo(), HelenaFalsa(falha=True), {**IDS, "tipo": "total"}, agora=AGORA)
    assert r.status == 200 and not r.nota_enviada and r.aviso == servico.NOTA_FALHOU
    assert leitor.resumos[0]["nota_enviada"] is False


async def test_sem_atendimento_ou_sem_token_fica_so_na_tela():
    sem_sessao = {**IDS, "id_do_atendimento": ""}
    leitor, helena = LeitorFalso(_contexto()), HelenaFalsa()
    r = await servico.gerar(leitor, _modelo(), helena, {**sem_sessao, "tipo": "total"}, agora=AGORA)
    assert r.status == 200 and r.aviso == servico.SEM_ATENDIMENTO and not helena.notas
    leitor = LeitorFalso(_contexto(), token=None)
    r = await servico.gerar(leitor, _modelo(), helena, {**IDS, "tipo": "total"}, agora=AGORA)
    assert r.status == 200 and not r.nota_enviada and not helena.notas


# ----------------------------------------------------------------------------- anotação e pedidos
async def test_anotacao_vira_nota_sem_ia_e_sem_custo():
    leitor, helena = LeitorFalso(_contexto()), HelenaFalsa()
    r = await servico.anotar(leitor, helena, {**IDS, "texto": "Ligar amanhã às 10h"})
    assert r.status == 200 and r.nota_enviada
    assert helena.notas[0]["texto"] == "📌 Anotação\n\nLigar amanhã às 10h\n\n— Anotação feita por: Carla"
    assert leitor.resumos[0]["tipo"] == "anotacao" and leitor.resumos[0]["tokens"] == 0 and not leitor.custos


@pytest.mark.parametrize("leitor, corpo, status", [
    (LeitorFalso(_contexto()), {**IDS, "texto": ""}, 400),
    (LeitorFalso(_contexto()), {**IDS, "id_do_atendimento": "", "texto": "x"}, 400),
    (LeitorFalso(_contexto(), plano=False), {**IDS, "texto": "x"}, 403),
])
async def test_anotacao_bloqueada(leitor, corpo, status):
    helena = HelenaFalsa()
    r = await servico.anotar(leitor, helena, corpo)
    assert r.status == status and not helena.notas and not leitor.resumos


async def test_anotacao_que_nao_entra_na_helena_avisa_e_nao_guarda():
    leitor = LeitorFalso(_contexto())
    r = await servico.anotar(leitor, HelenaFalsa(falha=True), {**IDS, "texto": "x"})
    assert (r.status, r.texto) == (502, servico.ANOTACAO_FALHOU) and not leitor.resumos


async def test_pedidos_salvos_por_escritorio_com_limite():
    leitor = LeitorFalso(_contexto())
    r = await servico.salvar_pedido(leitor, {**IDS, "titulo": "Cidade", "pedido": "Qual a cidade?"})
    assert r["ok"] and r["pedidos"][0]["titulo"] == "Cidade"
    r = await servico.salvar_pedido(leitor, {**IDS, "id": r["id"], "titulo": "Cidade e UF", "pedido": "Cidade e UF?"})
    assert r["ok"] and len(r["pedidos"]) == 1 and r["pedidos"][0]["titulo"] == "Cidade e UF"
    leitor.lista_pedidos = [{"id": f"x{i}", "titulo": "t", "texto": "t"} for i in range(servico.PEDIDOS_SALVOS_MAXIMO)]
    assert not (await servico.salvar_pedido(leitor, {**IDS, "titulo": "a", "pedido": "b"}))["ok"]
    assert (await servico.apagar_pedido(leitor, {**IDS, "id": "x0"}))["ok"]
    assert not (await servico.salvar_pedido(LeitorFalso(_contexto(), plano=False), {**IDS, "titulo": "a", "pedido": "b"}))["ok"]


async def test_estado_da_tela():
    leitor = LeitorFalso(_contexto())
    await servico.anotar(leitor, HelenaFalsa(), {**IDS, "texto": "x"})
    e = await servico.estado(leitor, IDS)
    assert e["situacao"] == "ok" and e["saldo_brl"] == 42.5 and len(e["historico"]) == 1
    assert {m["codigo"] for m in e["modelos"]} == set(servico.MODELOS) and "pedido" not in e["modelos"][0]
    assert (await servico.estado(LeitorFalso(_contexto(), plano=False), IDS))["situacao"] == "sem_plano"
    assert (await servico.estado(LeitorFalso(_contexto(situacao=[{}])), IDS))["situacao"] == "sem_ia"
    assert (await servico.estado(LeitorFalso(None), IDS))["situacao"] == "sem_ia"
    assert (await servico.estado(leitor, {}))["situacao"] == "sem_ids"


# ----------------------------------------------------------------------------- HTTP
def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://resumo")


async def test_app_tela_estado_gerar_e_anotar():
    leitor, helena = LeitorFalso(_contexto()), HelenaFalsa()
    app = criar_app(leitor, _modelo(), helena)
    async with _cliente(app) as c:
        for caminho in ("/", "/resumos-panel", "/anotacao-panel"):
            tela = await c.get(caminho)
            assert tela.status_code == 200 and "Resumo de conversas" in tela.text
        assert (await c.get("/saude")).json()["app"] == "resumo"
        assert (await c.get("/estado", params=IDS)).json()["situacao"] == "ok"
        r = (await c.post("/gerar", json={**IDS, "tipo": "total"})).json()
        assert r["ok"] and r["nota_enviada"] and r["id"] == "r1"
        r = (await c.post("/anotar", json={**IDS, "texto": "ok"})).json()
        assert r["ok"] and len(helena.notas) == 2
        r = (await c.post("/gerar", json={**IDS, "tipo": "nada"})).json()
        assert not r["ok"] and r["situacao"] == 400


async def test_app_exige_a_chave_quando_configurada(monkeypatch):
    monkeypatch.setenv("AGENTESIA_RESUMO_CHAVE", "segredo")
    app = criar_app(LeitorFalso(_contexto()), _modelo(), HelenaFalsa())
    async with _cliente(app) as c:
        assert (await c.post("/gerar", json={**IDS, "tipo": "total"})).status_code == 401
        assert (await c.get("/estado", params=IDS)).status_code == 401
        ok = await c.post("/gerar", json={**IDS, "tipo": "total"}, headers={"x-chave": "segredo"})
        assert ok.json()["ok"]


# ----------------------------------------------------------------------------- banco de verdade
@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_banco_historico_pedidos_e_plano():
    import asyncpg

    from app.resumo_conversa.banco import LeitorResumo, fechar_pool

    pool = await asyncpg.create_pool(URL, min_size=1, max_size=2, statement_cache_size=0)
    try:
        if not await pool.fetchval("select to_regclass('public.agentesia_resumos') is not null"):
            from pathlib import Path        # o servidor de teste ainda não roda a 028: ela só acrescenta, aplica aqui
            await pool.execute((Path(__file__).parents[1] / "db" / "migracoes" / "028_agentesia_resumos.sql")
                               .read_text(encoding="utf-8"))
        conta, contato = str(uuid.uuid4()), f"ctt-{uuid.uuid4().hex[:8]}"
        id_esc = await pool.fetchval(
            "insert into agentesia_escritorios (nome, id_conta_helena) values ('Teste Resumo', $1::uuid) returning id::text", conta)
        id_ctt = await pool.fetchval(
            """insert into agentesia_contatos (id_escritorio, id_contato_helena)
               values ($1::uuid, $2) returning id::text""", id_esc, contato)
        try:
            leitor = LeitorResumo(pool)
            assert await leitor.escritorio(id_conta=conta, id_contato=contato) == id_esc
            assert await leitor.escritorio(id_conta=str(uuid.uuid4()), id_contato=contato) is None
            assert not await leitor.plano_ok(id_conta=conta)                       # sem carteira/plano: bloqueado
            ouro = await pool.fetchval("select id from agentesia_planos where codigo = 'master'")
            prata = await pool.fetchval("select id from agentesia_planos where codigo = 'pro'")
            if ouro and prata:
                await pool.execute("""insert into agentesia_carteiras (id_escritorio, id_plano) values ($1::uuid, $2)
                                      on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", id_esc, prata)
                assert not await leitor.plano_ok(id_escritorio=id_esc)
                await pool.execute("update agentesia_carteiras set id_plano = $2 where id_escritorio = $1::uuid", id_esc, ouro)
                assert await leitor.plano_ok(id_escritorio=id_esc) and await leitor.plano_ok(id_conta=conta)
            id_r = await leitor.gravar_resumo(id_escritorio=id_esc, id_contato=id_ctt, id_lead=None, id_atendimento="s1",
                                              tipo="24h", titulo="Últimas 24 horas", pedido="24h", texto="Resumo",
                                              autor="Carla", nota_enviada=True, modelo="gpt-6-luna", tokens=900,
                                              custo_usd=0.001, duracao_ms=1500)
            assert id_r
            hist = await leitor.historico(id_conta=conta, id_contato=contato, limite=10)
            assert [h["titulo"] for h in hist] == ["Últimas 24 horas"] and hist[0]["nota_enviada"]
            assert await leitor.historico(id_conta=str(uuid.uuid4()), id_contato=contato, limite=10) is None
            id_p = await leitor.salvar_pedido(id_escritorio=id_esc, id_pedido=None, titulo="Cidade", texto="Qual a cidade?", autor="Carla")
            assert [p["titulo"] for p in await leitor.pedidos(id_escritorio=id_esc)] == ["Cidade"]
            outro = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Outro') returning id::text")
            try:
                assert not await leitor.apagar_pedido(id_escritorio=outro, id_pedido=id_p)     # de outro escritório: não
                assert await leitor.salvar_pedido(id_escritorio=outro, id_pedido=id_p, titulo="x", texto="y", autor=None) is None
            finally:
                await pool.execute("delete from agentesia_escritorios where id = $1::uuid", outro)
            assert await leitor.apagar_pedido(id_escritorio=id_esc, id_pedido=id_p)
            assert await leitor.pedidos(id_escritorio=id_esc) == []
        finally:
            await pool.execute("delete from agentesia_escritorios where id = $1::uuid", id_esc)
    finally:
        await fechar_pool(pool)
