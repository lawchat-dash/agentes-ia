"""Relatórios em PDF (dono, 27/12): tela, fila, revisão, impressão, envio ao grupo e o sábado, contra um Postgres local.

O navegador e o WhatsApp são simulados; só o último teste imprime de verdade, e pula onde não houver navegador. As contas e os
textos do relatório de tráfego estão em tests/test_relatorio_trafego.py.
"""

import asyncio
import base64
import io
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.gestao import relatorio_diario as rd
from app.relatorio_pdf import banco, envio, fila, navegador, rotas
from app.relatorio_pdf.trafego import calculo, criativos, desenho, regras
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

com_banco = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")
ROTA = "/api/admin/relatorios-pdf"
GRUPO = "120363000000000009-group"
INSTA = {"origem": "anuncio", "fonte": "instagram", "id_anuncio": "111", "titulo": "Sofreu acidente de moto?", "url": "https://www.instagram.com/p/abc/",
         "conteudo": "Entenda o que a lei prevê para quem ficou com limitação depois de um acidente de moto."}
FACE = {"origem": "anuncio", "fonte": "facebook", "id_anuncio": "222", "titulo": "Perda de dedo no trabalho", "url": "https://fb.me/xyz",
        "conteudo": "Lesão na mão e trabalho manual: veja o que a perícia observa."}


def um_pdf(paginas=3, titulo="Relatório de tráfego pago"):
    from pypdf import PdfWriter
    w, saida = PdfWriter(), io.BytesIO()
    for _ in range(paginas):
        w.add_blank_page(width=595, height=842)
    w.add_metadata({"/Title": titulo})
    w.write(saida)
    return saida.getvalue()


class Navegador:
    """Guarda o HTML que iria para o navegador e devolve um PDF em branco."""

    def __init__(self):
        self.paginas: list[str] = []
        self.erro: Exception | None = None
        self.titulo = "Relatório de tráfego pago"
        self.no_meio = None                      # algo que acontece enquanto imprime

    async def __call__(self, html):
        self.paginas.append(html)
        if self.erro:
            raise self.erro
        if self.no_meio:
            await self.no_meio()
        return um_pdf(titulo=self.titulo)


class WhatsApp:
    def __init__(self):
        self.documentos: list[dict] = []
        self.resposta = httpx.Response(200, json={"zaapId": "z1", "messageId": "m1"})

    def __call__(self, pedido):
        if pedido.url.path.endswith("/send-document/pdf"):
            self.documentos.append(json.loads(pedido.content))
            return self.resposta
        return httpx.Response(200, json={"connected": True, "session": True})


@pytest.fixture
async def painel(ambiente, monkeypatch):  # noqa: F811
    cliente, _simulada, email_admin, repo = ambiente
    cliente._transport.app.include_router(rotas.api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool, nav = repo._pool, Navegador()
    for tabela in ("agentesia_relatorios_pdf", "agentesia_criativos", "agentesia_relatorio_grupos", "agentesia_carteiras"):
        await pool.execute(f"delete from {tabela}")
    await pool.execute("update agentesia_relatorios_pdf_config set gerar_sabado = false, enviar_sabado = false, hora_envio = 9")

    async def sem_rede(link, http):
        raise criativos.ErroCriativo("o post saiu do ar ou não é público")
    monkeypatch.setattr(navegador, "disponivel", lambda: True)
    monkeypatch.setattr(navegador, "html_para_pdf", nav)
    monkeypatch.setattr(criativos, "buscar", sem_rede)
    monkeypatch.setattr(fila, "acordar", lambda pool: None)         # o teste decide quando a fila trabalha
    yield cliente, pool, nav


async def _conta(cliente, pool, nome="Silva & Souza", leads=((INSTA, 12, 2), (FACE, 8, 0)), plano=True):
    """Conta com leads na última semana fechada: (origem, quantos, quantos assinaram). Todos responderam uma vez."""
    esc = (await cliente.post("/api/admin/escritorios", json={"nome": f"{nome} {uuid.uuid4().hex[:4]}", "id_conta_helena": str(uuid.uuid4()),
                                                              "token_helena": f"token-bom-{uuid.uuid4().hex[:8]}"})).json()["escritorio"]["id"]
    h = {"x-escritorio": esc}
    canal = next(c for c in (await cliente.get("/api/integracoes", headers=h)).json()["canais"] if c["tipo"] != "oficial")
    agente = (await cliente.post("/api/agentes", headers=h, json={"nome": "Sara", "id_canal": canal["id"]})).json()["id"]
    etapas = {}
    for i, codigo in enumerate(("sdr", "closer", "contratos", "assinatura", "contrato_assinado"), start=1):
        etapas[codigo] = await pool.fetchval("""insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1::uuid, $2, $3)
                                                on conflict (id_agente, codigo) do update set ordem = agentesia_agente_etapas.ordem returning id""", agente, codigo, i)
    if plano:
        p = await pool.fetchval("select id from agentesia_planos order by criado_em limit 1")
        await pool.execute("""insert into agentesia_carteiras (id_escritorio, id_plano) values ($1::uuid, $2)
                              on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", esc, p)
    de, _ate = calculo.ultima_semana_fechada(datetime.now(banco.BRASILIA).date())
    for origem, quantos, assinaram in leads:
        for i in range(quantos):
            em = calculo.limites(de, de)[0] + timedelta(days=i % 5, hours=9 + i % 8, minutes=i)
            contato = await pool.fetchval("""insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado, id_contato_helena)
                                             values ($1::uuid, 'Fulana de Tal', $2, $3) returning id""", esc, "55319" + str(uuid.uuid4().int)[:8], uuid.uuid4().hex[:10])
            lead = await pool.fetchval("""insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, origem, criado_em)
                                          values ($1::uuid, $2, $3::uuid, $4::uuid, $5, $6::jsonb, $7) returning id""",
                                       esc, contato, canal["id"], agente, etapas["sdr"], json.dumps(origem), em)
            await pool.execute("""insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, iniciado_em) values ($1::uuid, $2, 'producao', 'respondido', $3)""", esc, lead, em)
            for autor, depois in (("lead", 0), ("ia", 20), ("lead", 90)):
                await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                                      values ($1::uuid, $2, $3, 'texto', 'Meu CPF é 111.222.333-44', $4)""", esc, lead, autor, em + timedelta(seconds=depois))
            if i < assinaram:
                for codigo in ("closer", "contratos", "assinatura", "contrato_assinado"):
                    await pool.execute("update agentesia_leads set id_etapa = $2 where id = $1", lead, etapas[codigo])
                await pool.execute("""insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao, assinado_em)
                                      values ($1::uuid, $2, 1, '{}'::jsonb, 'h', 'assinado', $3)""", esc, lead, em + timedelta(hours=5))
    return esc


async def _gerar(cliente, pool, esc, **mais):
    de, ate = calculo.ultima_semana_fechada(datetime.now(banco.BRASILIA).date())
    r = await cliente.post(ROTA, json={"id_escritorio": esc, "de": de.isoformat(), "ate": ate.isoformat()} | mais)
    assert r.status_code == 200, r.text
    assert await fila.trabalhar(pool) == 2                            # calcular e imprimir
    return r.json()["id"]


async def _fechar(cliente, id_rel, versao=None):
    versao = versao or (await _abrir(cliente, id_rel))["versao"]
    return await cliente.post(f"{ROTA}/{id_rel}/fechar", json={"versao": versao})


async def _abrir(cliente, id_rel):
    r = await cliente.get(f"{ROTA}/{id_rel}")
    assert r.status_code == 200, r.text
    return r.json()


async def _grupo(pool, esc, id_grupo=GRUPO):
    await pool.execute("insert into agentesia_relatorio_grupos (id_escritorio, id_grupo, nome_grupo) values ($1::uuid, $2, 'Silva | LawChat')", esc, id_grupo)


# ------------------------------------------------------------------ do pedido ao grupo do cliente
@com_banco
async def test_do_pedido_ao_grupo_do_cliente(painel):
    cliente, pool, nav = painel
    esc = await _conta(cliente, pool)
    tela = (await cliente.get(ROTA)).json()
    assert [(c["id"], c["id_grupo"]) for c in tela["contas"]] == [(esc, None)] and tela["relatorios"] == [] and tela["gera_pdf"] is True
    assert tela["config"] == {"gerar_sabado": False, "enviar_sabado": False, "hora_envio": 9}
    assert date.fromisoformat(tela["semana"]["de"]).weekday() == 5 and date.fromisoformat(tela["semana"]["ate"]).weekday() == 4

    id_rel = await _gerar(cliente, pool, esc)
    r = await _abrir(cliente, id_rel)
    assert (r["situacao"], r["analise_por"], r["versao"], r["pdf_em_dia"], r["paginas"], r["pdf_erro"]) == ("aguardando_analise", "regras", 1, True, 3, None)
    assert r["resumo"] == {"leads": 20, "qualificados": 2, "contratos": 2, "conversao": 10.0, "criativos": 2} and "dados" not in r and "pdf" not in r
    assert r["conferencia"]["problemas"] == [] and len(r["analise"]["ajustes"]) >= 4 and r["tela"]["min_ajustes"] == 4
    assert {c["nome"]: (c["leads"], c["contratos"]) for c in r["tela"]["criativos"]} == {"Sofreu acidente de moto?": (12, 2)}     # só os que viram cartão

    # nenhum dado de lead sai do banco para o relatório
    guardado = await pool.fetchval("select dados::text || analise::text from agentesia_relatorios_pdf where id = $1::uuid", id_rel)
    assert not any(x in guardado + nav.paginas[-1] for x in ("Fulana", "55319", "111.222"))

    # a prévia abre trancada (sem rede) e com animação; o PDF baixa com o nome do cliente
    p = await cliente.get(f"{ROTA}/{id_rel}/previa")
    assert p.status_code == 200 and "default-src 'none'" in p.headers["content-security-policy"] and "Sofreu acidente de moto?" in p.text
    a = await cliente.get(f"{ROTA}/{id_rel}/pdf")
    assert a.status_code == 200 and a.content.startswith(b"%PDF") and "attachment" in a.headers["content-disposition"] and "Silva%20%26%20Souza" in a.headers["content-disposition"]
    assert "inline" in (await cliente.get(f"{ROTA}/{id_rel}/pdf?ver_na_tela=true")).headers["content-disposition"]

    # texto com número inventado não entra; o certo entra, sobe a versão e o PDF antigo deixa de valer
    analise = r["analise"]
    analise["resumo"]["funcionou"] = "O anúncio da moto trouxe 77 contratos."
    ruim = await cliente.put(f"{ROTA}/{id_rel}/analise", json={"versao": 1, "analise": analise})
    assert ruim.status_code == 422 and "77" in ruim.json()["problemas"][0] and ruim.json()["numeros"] == ruim.json()["problemas"]
    analise["resumo"]["funcionou"] = "O anúncio da moto fechou 2 contratos em 12 leads."
    bom = await cliente.put(f"{ROTA}/{id_rel}/analise", json={"versao": 1, "analise": analise})
    assert bom.status_code == 200 and bom.json()["versao"] == 2, bom.text
    assert (await cliente.put(f"{ROTA}/{id_rel}/analise", json={"versao": 1, "analise": analise})).status_code == 409
    r = await _abrir(cliente, id_rel)
    assert (r["situacao"], r["analise_por"], r["pdf_em_dia"]) == ("para_revisar", "equipe", False)
    assert (await cliente.get(f"{ROTA}/{id_rel}/pdf")).status_code == 409
    assert await fila.trabalhar(pool) == 1 and "fechou 2 contratos em 12 leads" in nav.paginas[-1]

    # só vai para o cliente fechado, com o grupo que a tela mostrou
    zap = WhatsApp()
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zap))
    try:
        await pool.execute("delete from agentesia_zapi")
        assert (await cliente.put("/api/admin/relatorio-diario/zapi", json={"id_instancia": "INSTANCIA123", "token": "TOKEN-" + uuid.uuid4().hex})).status_code == 200
        await _grupo(pool, esc)
        pedido = {"id_grupo": GRUPO, "mensagem": "Bom dia! Segue o relatório da semana."}
        aberto = await cliente.post(f"{ROTA}/{id_rel}/enviar", json=pedido)
        assert aberto.status_code == 502 and "Feche" in aberto.json()["detail"] and not zap.documentos
        assert (await _fechar(cliente, id_rel, 1)).status_code == 409 and (await _abrir(cliente, id_rel))["situacao"] == "para_revisar"      # não é a versão que a pessoa leu
        assert (await _fechar(cliente, id_rel)).status_code == 200
        assert (await cliente.post(f"{ROTA}/{id_rel}/refazer", json={})).status_code == 409                                                     # fechado: tem de reabrir
        assert (await _fechar(cliente, id_rel)).status_code == 409
        assert (await cliente.put(f"{ROTA}/{id_rel}/analise", json={"versao": 2, "analise": analise})).status_code == 409
        assert (await cliente.post(f"{ROTA}/{id_rel}/enviar", json=pedido | {"id_grupo": "outro-grupo"})).status_code == 409 and not zap.documentos
        assert (await cliente.post(f"{ROTA}/{id_rel}/enviar", json=pedido)).status_code == 200
        [doc] = zap.documentos
        assert doc["phone"] == GRUPO and doc["caption"] == "Bom dia! Segue o relatório da semana." and doc["fileName"].startswith("Relatório de tráfego pago - Silva & Souza")
        assert base64.b64decode(doc["document"].split(",")[1]).startswith(b"%PDF")

        # falha no meio do caminho: diz que pode ter chegado, para ninguém mandar duas vezes sem olhar
        zap.resposta = httpx.Response(504, text="gateway")
        repetido = await cliente.post(f"{ROTA}/{id_rel}/enviar", json=pedido)
        assert repetido.status_code == 409 and "já foi enviado" in repetido.json()["detail"] and len(zap.documentos) == 1
        falhou = await cliente.post(f"{ROTA}/{id_rel}/enviar", json=pedido | {"reenviar": True})
        assert falhou.status_code == 502 and "confira o grupo" in falhou.json()["detail"]
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None
    r = await _abrir(cliente, id_rel)
    assert [e["situacao"] for e in r["envios"]] == ["erro", "enviado"] and r["situacao"] == "pronto"
    assert (await cliente.get(ROTA)).json()["relatorios"][0]["ultimo_envio"]["situacao"] == "erro"

    # reabrir volta para a revisão; refazer começa de novo sem apagar o que estava; excluir leva os envios junto
    assert (await cliente.post(f"{ROTA}/{id_rel}/reabrir")).status_code == 200
    assert (await cliente.post(f"{ROTA}/{id_rel}/refazer", json={"investimento": 1000})).status_code == 200
    assert await fila.trabalhar(pool) == 2
    r = await _abrir(cliente, id_rel)
    assert (r["situacao"], r["analise_por"], r["versao"], r["investimento"]) == ("aguardando_analise", "regras", 3, 1000.0) and "R$ 500" in nav.paginas[-1]
    assert (await cliente.delete(f"{ROTA}/{id_rel}")).status_code == 200 and (await cliente.get(f"{ROTA}/{id_rel}")).status_code == 404
    assert await pool.fetchval("select count(*) from agentesia_relatorios_pdf_envios") == 0
    feitos = await pool.fetch("select acao, situacao from agentesia_alteracoes where tabela = 'agentesia_relatorios_pdf' and id_escritorio = $1::uuid order by criado_em", esc)
    assert [f["acao"] for f in feitos] == ["criou", "alterou", "enviou", "alterou", "enviou", "enviou", "alterou", "alterou", "excluiu"]


@com_banco
async def test_numeros_batem_com_o_painel_do_cliente(painel):
    cliente, pool, _nav = painel
    esc = await _conta(cliente, pool, leads=((INSTA, 9, 2), (FACE, 7, 1), ({}, 4, 1), ({"origem": "anuncio", "fonte": "inlead"}, 0, 0)))
    r = await _abrir(cliente, await _gerar(cliente, pool, esc))
    c = (await cliente.get("/api/relatorios/campanhas", headers={"x-escritorio": esc}, params={"de": r["de"], "ate": r["ate"]}))
    if c.status_code == 404:                                          # a fixture não monta os Relatórios do cliente
        from app.gestao.rotas_relatorios import api
        cliente._transport.app.include_router(api)
        c = (await cliente.get("/api/relatorios/campanhas", headers={"x-escritorio": esc}, params={"de": r["de"], "ate": r["ate"]}))
    k = c.json()["kpis"]
    assert (r["resumo"]["leads"], r["resumo"]["contratos"]) == (k["leads"], k["assinados"]) == (16, 3)
    dados = json.loads(await pool.fetchval("select dados from agentesia_relatorios_pdf where id = $1::uuid", r["id"]))
    assert dados["todos"]["leads"] == 20 and dados["assinados_periodo"] == {"total": 4, "do_periodo": 3, "de_antes": 0, "outras_origens": 1}
    assert dados["resposta_s"] == 20 and dados["total"]["conversaram"] == 16


# ------------------------------------------------------------------ pedido e permissão
@com_banco
async def test_pedido_errado_e_quem_pode(painel):
    cliente, pool, _nav = painel
    esc = await _conta(cliente, pool, leads=((INSTA, 1, 0),))
    hoje = datetime.now(banco.BRASILIA).date()

    async def pedir(**k):
        return (await cliente.post(ROTA, json={"id_escritorio": esc, "de": str(hoje - timedelta(days=6)), "ate": str(hoje)} | k)).status_code
    assert await pedir(ate=str(hoje + timedelta(days=1))) == 400 and await pedir(de=str(hoje), ate=str(hoje - timedelta(days=1))) == 400
    assert await pedir(de=str(hoje - timedelta(days=90))) == 400 and await pedir(tipo="outro") == 400
    assert await pedir(id_escritorio=str(uuid.uuid4())) == 404 and await pedir(id_escritorio="x") == 422 and await pedir(investimento=-1) == 422
    assert (await cliente.get(f"{ROTA}/{uuid.uuid4()}")).status_code == 404
    assert await pool.fetchval("select count(*) from agentesia_relatorios_pdf") == 0

    # quem não é da equipe LawChat não entra em nenhuma rota
    email = f"gestor-{uuid.uuid4().hex[:6]}@escritorio.com"
    novo = (await cliente.post("/api/admin/escritorios", json={"nome": "Outro", "id_conta_helena": str(uuid.uuid4()), "token_helena": f"token-bom-{uuid.uuid4().hex[:8]}",
                                                                "email_gestor": email, "nome_gestor": "Dra. Outra"})).json()
    await cliente.post("/api/sair")
    um = f"{ROTA}/{uuid.uuid4()}"
    pedidos = [("GET", ROTA), ("POST", ROTA), ("POST", f"{ROTA}/semana"), ("PUT", f"{ROTA}/config"), ("GET", um), ("PUT", f"{um}/analise"), ("GET", f"{um}/previa"), ("GET", f"{um}/pdf"),
               ("POST", f"{um}/fechar"), ("POST", f"{um}/reabrir"), ("POST", f"{um}/refazer"), ("POST", f"{um}/imprimir"), ("POST", f"{um}/enviar"), ("DELETE", um)]
    assert len(pedidos) == len(rotas.api.routes)
    for esperado in (401, 403):
        for metodo, caminho in pedidos:
            assert (await cliente.request(metodo, caminho, json={})).status_code == esperado, (metodo, caminho)
        if esperado == 401:
            await _entrar(cliente, email, novo["senha_provisoria"])
            await cliente.post("/api/senha", json={"atual": novo["senha_provisoria"], "nova": "nova-senha-forte"})


@com_banco
async def test_sem_a_migracao_a_tela_avisa(painel):
    cliente, pool, _nav = painel
    await pool.execute("alter table agentesia_relatorios_pdf rename to agentesia_relatorios_pdf_guardada")
    try:
        r = await cliente.get(ROTA)
        assert r.status_code == 503 and "038" in r.json()["detail"]
    finally:
        await pool.execute("alter table agentesia_relatorios_pdf_guardada rename to agentesia_relatorios_pdf")


# ------------------------------------------------------------------ a fila
@com_banco
async def test_fila_sem_lead_com_erro_e_com_o_servidor_reiniciando(painel, monkeypatch):
    cliente, pool, nav = painel
    vazia = await _conta(cliente, pool, leads=())
    de, ate = calculo.ultima_semana_fechada(datetime.now(banco.BRASILIA).date())
    id_vazio = (await cliente.post(ROTA, json={"id_escritorio": vazia, "de": str(de), "ate": str(ate)})).json()["id"]
    assert await fila.trabalhar(pool) == 1
    r = await _abrir(cliente, id_vazio)
    assert (r["situacao"], r["erro"]) == ("erro", "Nenhum lead chegou neste período. Escolha outro período.") and nav.paginas == []
    assert (await _fechar(cliente, id_vazio)).status_code == 409 and (await cliente.get(f"{ROTA}/{id_vazio}/previa")).status_code == 409

    esc = await _conta(cliente, pool)
    # a conta quebra: tenta 3 vezes, com espera, e só então diz que não gerou
    from app.relatorio_pdf.trafego import coleta
    certo = coleta.montar

    async def quebra(*a, **k):
        raise RuntimeError("banco fora")
    monkeypatch.setattr(coleta, "montar", quebra)
    id_rel = (await cliente.post(ROTA, json={"id_escritorio": esc, "de": str(de), "ate": str(ate)})).json()["id"]
    for vez in (1, 2, 3):
        assert await fila.trabalhar(pool) == 1, vez
        assert (await _abrir(cliente, id_rel))["situacao"] == ("gerando" if vez < 3 else "erro")
        await pool.execute("update agentesia_relatorios_pdf set ocupado_ate = null")
    assert "Tente de novo" in (await _abrir(cliente, id_rel))["erro"]
    monkeypatch.setattr(coleta, "montar", certo)
    assert (await cliente.post(f"{ROTA}/{id_rel}/refazer", json={})).status_code == 200

    # o servidor caiu no meio: enquanto a reserva vale ninguém mexe; vencida, o próximo retoma
    await pool.execute("update agentesia_relatorios_pdf set situacao = 'gerando', tentativas = 1, ocupado_ate = now() + interval '3 minutes' where id = $1::uuid", id_rel)
    assert await fila.trabalhar(pool) == 0 and (await cliente.post(f"{ROTA}/{id_rel}/refazer", json={})).status_code == 409
    await pool.execute("update agentesia_relatorios_pdf set ocupado_ate = now() - interval '1 second' where id = $1::uuid", id_rel)
    assert await fila.trabalhar(pool) == 2 and (await _abrir(cliente, id_rel))["pdf_em_dia"] is True
    # caiu três vezes no mesmo: para de insistir e avisa
    await pool.execute("update agentesia_relatorios_pdf set situacao = 'gerando', tentativas = 3, ocupado_ate = now() - interval '1 second' where id = $1::uuid", id_rel)
    assert await fila.trabalhar(pool) == 0 and "reiniciou" in (await _abrir(cliente, id_rel))["erro"]


@com_banco
async def test_impressao_que_falha_que_nao_coube_e_que_envelheceu(painel):
    cliente, pool, nav = painel
    esc = await _conta(cliente, pool)
    nav.erro = navegador.ErroNavegador("O navegador do PDF falhou. Tente de novo.")
    id_rel = await _gerar(cliente, pool, esc)
    r = await _abrir(cliente, id_rel)
    assert (r["pdf_em_dia"], r["pdf_erro"], r["situacao"]) == (False, "O navegador do PDF falhou. Tente de novo.", "aguardando_analise")
    assert (await cliente.get(f"{ROTA}/{id_rel}/pdf")).json()["detail"] == r["pdf_erro"] and await fila.trabalhar(pool) == 0     # espera antes de tentar de novo

    # o texto passou do rodapé: o aviso vai para a tela, não para o título do arquivo
    nav.erro, nav.titulo = None, "Relatório de tráfego pago [não coube: 3, 5]"
    assert (await cliente.post(f"{ROTA}/{id_rel}/imprimir")).status_code == 200 and await fila.trabalhar(pool) == 1
    r = await _abrir(cliente, id_rel)
    assert r["pdf_em_dia"] is True and "página 3, 5" in r["pdf_erro"]
    from pypdf import PdfReader
    assert PdfReader(io.BytesIO((await cliente.get(f"{ROTA}/{id_rel}/pdf")).content)).metadata["/Title"] == "Relatório de tráfego pago"

    # alguém salvou outro texto enquanto imprimia: o PDF velho não vale, a fila imprime o novo
    async def salvar():
        nav.no_meio = None
        assert await banco.gravar_analise(pool, id_rel, 1, r["analise"], "claude") == 2
    nav.titulo, nav.no_meio, quantas = "Relatório de tráfego pago", salvar, len(nav.paginas)
    await cliente.post(f"{ROTA}/{id_rel}/imprimir")
    assert await fila.trabalhar(pool) == 2 and len(nav.paginas) == quantas + 2
    r = await _abrir(cliente, id_rel)
    assert (r["versao"], r["pdf_em_dia"], r["pdf_erro"], r["analise_por"]) == (2, True, None, "claude")

    # a limpeza tira o PDF velho do banco; ao pedir, imprime de novo
    await pool.execute("update agentesia_relatorios_pdf set pdf_em = now() - interval '20 days'")
    await fila.limpar(pool)
    assert (await cliente.get(f"{ROTA}/{id_rel}/pdf")).status_code == 409 and await fila.trabalhar(pool) == 1
    assert (await cliente.get(f"{ROTA}/{id_rel}/pdf")).status_code == 200


# ------------------------------------------------------------------ o sábado
@com_banco
async def test_sabado_comeca_desligado_e_manda_uma_vez_so(painel):
    from app.gestao.repositorio import RepositorioGestao
    cliente, pool, _nav = painel
    repo = RepositorioGestao(pool)
    esc = await _conta(cliente, pool)
    sem_anuncio = await _conta(cliente, pool, "Sem anúncio", leads=(({}, 3, 0),))
    await _conta(cliente, pool, "Sem plano", plano=False)
    await _grupo(pool, esc)
    hoje = datetime.now(banco.BRASILIA).replace(minute=0)
    sabado = (hoje - timedelta(days=(hoje.weekday() - 5) % 7)).replace(hour=10).astimezone(timezone.utc)

    async def quantos():
        return await pool.fetchval("select count(*) from agentesia_relatorios_pdf")
    assert await fila._sabado(repo, sabado, True) is None and await quantos() == 0
    assert (await cliente.put(f"{ROTA}/config", json={"gerar_sabado": True, "enviar_sabado": False, "hora_envio": 6})).status_code == 422
    assert (await cliente.put(f"{ROTA}/config", json={"gerar_sabado": True, "enviar_sabado": False, "hora_envio": 9})).json()["gerar_sabado"] is True
    assert await fila._sabado(repo, sabado - timedelta(days=1), True) is None and await quantos() == 0           # sexta
    assert await fila._sabado(repo, sabado - timedelta(hours=8), True) is None and await quantos() == 0               # 2h da manhã
    for _ in range(2):                                                                                          # duas rodadas, um relatório
        assert await fila._sabado(repo, sabado, True) is None and await quantos() == 1
    assert (await cliente.post(f"{ROTA}/semana", json={})).json() == {"criados": 0}
    [r] = (await cliente.get(ROTA)).json()["relatorios"]
    assert r["id_escritorio"] == esc != sem_anuncio and r["automatico"] is True
    assert await fila.trabalhar(pool) == 2

    zap = WhatsApp()
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zap))
    try:
        await pool.execute("delete from agentesia_zapi")
        await cliente.put("/api/admin/relatorio-diario/zapi", json={"id_instancia": "INSTANCIA123", "token": "TOKEN-" + uuid.uuid4().hex})
        # fechado, mas com o envio desligado: nada sai
        await _fechar(cliente, r['id'])
        assert await fila._sabado(repo, sabado, True) is None and zap.documentos == []
        await cliente.put(f"{ROTA}/config", json={"gerar_sabado": True, "enviar_sabado": True, "hora_envio": 9})
        # ligado, mas ninguém fechou: nada sai
        await cliente.post(f"{ROTA}/{r['id']}/reabrir")
        assert await fila._sabado(repo, sabado, True) is None and zap.documentos == []
        await _fechar(cliente, r['id'])
        assert await fila._sabado(repo, sabado + timedelta(hours=1), False) is None and zap.documentos == []          # na pausa entre dois grupos
        assert await fila._sabado(repo, sabado + timedelta(hours=1), True) == "enviou" and len(zap.documentos) == 1
        assert await fila._sabado(repo, sabado + timedelta(hours=2), True) is None and len(zap.documentos) == 1       # não repete
        with pytest.raises(envio.JaEnviado):
            await envio.enviar(repo, r["id"], automatico=True)
        # um relatório à mão, fechado, de outro período: o sábado não manda
        outro = await _gerar(cliente, pool, esc, de=str(date.fromisoformat(r["de"]) + timedelta(days=1)), ate=r["ate"])
        await _fechar(cliente, outro)
        assert await fila._sabado(repo, sabado + timedelta(hours=2), True) is None and len(zap.documentos) == 1
        # o número fora do ar: erro certo tenta de novo, até três vezes; erro que pode ter chegado não repete
        await pool.execute("delete from agentesia_relatorios_pdf_envios")
        zap.resposta = httpx.Response(400, json={"error": "desconectado"})
        assert [await fila._sabado(repo, sabado, True) for _ in range(4)] == ["falhou"] * 3 + [None]
        await pool.execute("delete from agentesia_relatorios_pdf_envios")
        zap.resposta = httpx.Response(504, text="gateway")
        assert [await fila._sabado(repo, sabado, True) for _ in range(2)] == ["falhou", None]
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None
        await cliente.put(f"{ROTA}/config", json={"gerar_sabado": False, "enviar_sabado": False, "hora_envio": 9})


@com_banco
async def test_ajustes_combinados_voltam_no_relatorio_seguinte(painel):
    cliente, pool, _nav = painel
    esc = await _conta(cliente, pool)
    de, ate = calculo.ultima_semana_fechada(datetime.now(banco.BRASILIA).date())
    velho = await _gerar(cliente, pool, esc, de=str(de), ate=str(ate - timedelta(days=2)))
    assert (await _abrir(cliente, velho))["anterior"] is None
    novo = await _gerar(cliente, pool, esc)
    assert (await _abrir(cliente, novo))["anterior"] is None                                  # só conta o que foi fechado
    await _fechar(cliente, velho)
    combinado = (await _abrir(cliente, novo))["anterior"]
    assert combinado["id"] == velho and len(combinado["ajustes"]) >= 4 and combinado["ajustes"][0]["acao"]


# ------------------------------------------------------------------ a imagem dos anúncios
@com_banco
async def test_imagem_do_anuncio_fica_guardada_e_junta_o_mesmo_video(painel, monkeypatch):
    cliente, pool, nav = painel
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 9000
    pedidos = []

    async def buscar(link, http):
        pedidos.append(link)
        if "sumiu" in link:
            raise criativos.ErroCriativo("o post saiu do ar ou não é público")
        return jpeg, "image/jpeg", criativos.Achado("https://x.cdninstagram.com/a.jpg", "video", 31.0)

    async def digital(imagem):
        return "00000000000000ff"
    monkeypatch.setattr(criativos, "buscar", buscar)
    monkeypatch.setattr(criativos, "impressao", digital)
    sem_texto = {"origem": "anuncio", "fonte": "instagram", "titulo": "Converse conosco"}
    esc = await _conta(cliente, pool, leads=((INSTA, 4, 1), (FACE | {"url": "https://fb.me/sumiu"}, 3, 0),
                                             (sem_texto | {"id_anuncio": "555", "url": "https://www.instagram.com/p/v1/"}, 3, 0), (sem_texto | {"id_anuncio": "666", "url": "https://www.instagram.com/p/v2/"}, 2, 0)))
    r = await _abrir(cliente, await _gerar(cliente, pool, esc))
    assert [(c["nome"], c["leads"]) for c in r["tela"]["criativos"] if "vídeo ou imagem" in c["nome"]] in ([("Anúncio só com vídeo ou imagem", 5)], [])
    dados = json.loads(await pool.fetchval("select dados from agentesia_relatorios_pdf where id = $1::uuid", r["id"]))
    [junto] = [c for c in dados["criativos"] if "555" in c["ids"]]
    assert sorted(junto["ids"]) == ["555", "666"] and junto["leads"] == 5
    assert base64.b64encode(jpeg).decode() in nav.paginas[-1] and "31 s" in nav.paginas[-1]
    linhas = {l["id_anuncio"]: (l["tem"], l["erro"], l["tentativas"]) for l in await pool.fetch("select id_anuncio, imagem is not null as tem, erro, tentativas from agentesia_criativos")}
    assert linhas["111"] == (True, None, 1) and linhas["222"] == (False, "o post saiu do ar ou não é público", 1)
    # o relatório seguinte usa a guardada; só insiste no que falhou
    pedidos.clear()
    await _gerar(cliente, pool, esc)
    assert pedidos == ["https://fb.me/sumiu"]


# ------------------------------------------------------------------ sem banco
async def test_documento_pela_evolution_e_pela_zapi():
    from app.evolution import Evolution
    vistos = []

    def rede(pedido):
        vistos.append((pedido.url.path, json.loads(pedido.content)))
        return httpx.Response(200, json={"key": {"id": "EVO-1"}} if "message/sendMedia" in pedido.url.path else {"messageId": "Z-1"})
    http = httpx.AsyncClient(transport=httpx.MockTransport(rede))
    pdf, nome = um_pdf(1), "Relatório de tráfego pago - Silva & Souza - 19-12 a 25-12.pdf"
    assert (await Evolution("https://evo.exemplo", "Lawchat", "CHAVE-EVO-123", http).enviar_documento(GRUPO, pdf, nome, "Oi"))["messageId"] == "EVO-1"
    assert (await rd.ZApi("INST", "TOKEN", None, http).enviar_documento(GRUPO, pdf, nome, "Oi"))["messageId"] == "Z-1"
    (caminho_evo, evo), (caminho_zapi, zapi) = vistos
    assert caminho_evo == "/message/sendMedia/Lawchat" and caminho_zapi.endswith("/send-document/pdf")
    assert evo["number"] == "120363000000000009@g.us" and evo["mediatype"] == "document" and evo["fileName"] == nome and evo["caption"] == "Oi" and base64.b64decode(evo["media"]) == pdf
    assert zapi["phone"] == GRUPO and zapi["fileName"] == nome[:-4] and zapi["document"].startswith("data:application/pdf;base64,")
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda p: httpx.Response(200, json={"error": "x"})))
    for c in (Evolution("https://evo.exemplo", "Lawchat", "CHAVE-EVO-123", http), rd.ZApi("INST", "TOKEN", None, http)):
        with pytest.raises(rd.ErroZapi):
            await c.enviar_documento(GRUPO, pdf, nome)


def test_so_o_painel_leva_as_rotas_e_a_aba():
    from pathlib import Path
    from app.servidor import criar_app, rotas_montadas
    assert ROTA in rotas_montadas(criar_app("painel")) and ROTA not in rotas_montadas(criar_app("ia"))
    raiz = Path(__file__).resolve().parents[1]
    assert "chromium-headless-shell" in (raiz / "Dockerfile.painel").read_text(encoding="utf-8")


def test_navegador_so_abre_endereco_da_meta():
    assert navegador.da_meta("https://www.instagram.com/p/abc/") and navegador.da_meta("https://facebook.com/x")
    for fora in ("http://www.instagram.com/p/abc/", "https://instagram.com.exemplo.com/p/abc/", "https://exemplo.com/?u=instagram.com", "file:///etc/passwd", "https://169.254.169.254/"):
        assert not navegador.da_meta(fora), fora
    assert not {"AGENTESIA_BANCO_URL", "OPENAI_API_KEY"} & set(navegador._ambiente("/tmp"))


@pytest.mark.skipif(not navegador.disponivel(), reason="sem navegador neste computador")
async def test_pdf_de_verdade():
    from pypdf import PdfReader
    from tests.test_relatorio_trafego import montar, semana
    d = montar(semana())
    pdf, paginas, aviso = fila._conferir_pdf(await asyncio.wait_for(navegador.html_para_pdf(desenho.desenhar(d, regras.analisar(d), {}, False)), 150))
    leitor = PdfReader(io.BytesIO(pdf))
    assert aviso is None and paginas == len(leitor.pages) >= 6
    primeira, ultima = leitor.pages[0].extract_text(), leitor.pages[-1].extract_text()
    assert "Escritório Exemplo" in primeira and "Ajustes necessários" in ultima
    assert all(len(p.extract_text()) > 200 for p in leitor.pages)                      # nenhuma folha em branco
