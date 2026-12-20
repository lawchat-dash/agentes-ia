"""Mensagem Agendada de ponta a ponta (dono, 16/12): o app de verdade (rotas da tela do botão e webhook), o banco de
verdade (migração 029, cofre do token), o motor de verdade e o cliente da Helena de verdade (URLs e corpos), com a Helena
simulada por httpx.MockTransport que grava cada pedido. Só roda com AGENTESIA_TESTE_PG_URL.

Cenários: avulsa no número comum sai; sequência começa (etiqueta, nota, webhook assinado), o 1º passo sai e o lead
responde pelo webhook (corta o resto, tira a etiqueta, anota); corte sem webhook (o motor confere a conversa); número
oficial com janela fechada (só template, sequência de templates com o nome de cada contato); janela aberta (mensagem
comum só até ela fechar); follow-up da IA não entra com mensagem agendada.
"""

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")

AGORA = lambda: datetime.now(timezone.utc)  # noqa: E731


class HelenaSimulada:
    """Responde como a Helena nas rotas que o agendador usa e grava o que recebeu."""

    def __init__(self) -> None:
        self.pedidos: list[tuple[str, str, dict]] = []
        self.sessoes = {
            "s-comum": {"canal": "canal-comum", "janela": "ACTIVE", "contato": "c-maria", "fone": "+55 11 98888-7777", "nome": "Maria Souza"},
            "s-of": {"canal": "canal-of", "janela": "EXPIRED", "contato": "c-joao", "fone": "+55 11 97777-6666", "nome": "João Lima"},
            "s-of-aberta": {"canal": "canal-of", "janela": "ACTIVE", "contato": "c-rosa", "fone": "+55 21 96666-5555", "nome": "Rosa"},
        }
        self.ultima_do_contato: dict[str, datetime] = {"s-of-aberta": AGORA() - timedelta(hours=20)}
        self.n = 0

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        caminho, metodo = pedido.url.path, pedido.method
        corpo = json.loads(pedido.content or b"{}") if pedido.content else {}
        self.pedidos.append((metodo, caminho, corpo))
        assert pedido.headers["authorization"] == "Bearer token-do-cofre"            # o token veio do cofre do escritório
        partes = caminho.strip("/").split("/")
        if caminho.startswith("/chat/v2/session/"):
            s = self.sessoes.get(partes[3])
            if not s:
                return httpx.Response(404)
            return httpx.Response(200, json={"id": partes[3], "status": "IN_PROGRESS", "windowStatus": s["janela"],
                                             "contactId": s["contato"], "channelId": s["canal"],
                                             "contactDetails": {"name": s["nome"], "phonenumber": s["fone"]},
                                             "channelDetails": {"humanId": "5511900000000"}})
        if metodo == "GET" and caminho.endswith("/message") and caminho.startswith("/chat/v1/session/"):
            quando = self.ultima_do_contato.get(partes[3])
            itens = [{"id": "m0", "direction": "TO_HUB", "createdAt": AGORA().isoformat()}]
            if quando:
                itens.append({"id": "m1", "direction": "FROM_HUB", "createdAt": quando.isoformat()})
            return httpx.Response(200, json={"items": itens})
        if metodo == "POST" and caminho.endswith("/message"):
            self.n += 1
            return httpx.Response(200, json={"id": f"msg-{self.n}", "status": "QUEUED"})
        if caminho.endswith("/note") or "/tags" in caminho:
            return httpx.Response(200, json={})
        if caminho == "/core/v1/tag":
            return httpx.Response(200, json=[])
        if caminho == "/chat/v1/template":
            return httpx.Response(200, json={"items": [
                {"id": "t-ret", "name": "retomada", "text": "Oi {{nome}}, podemos continuar?", "status": "APPROVED",
                 "category": "UTILITY", "channelId": "canal-of", "params": [{"name": "nome"}]},
                {"id": "t-novo", "name": "promo", "text": "Novidade!", "status": "PENDING", "category": "MARKETING", "channelId": "canal-of"}]})
        if caminho.startswith("/core/v1/agent/"):
            return httpx.Response(200, json={"id": partes[3], "name": "Ana Atendente"})
        if caminho == "/core/v1/webhook/subscription":
            return httpx.Response(200, json=[] if metodo == "GET" else {"id": "wh-1"})
        if "/chat/v1/message/" in caminho and caminho.endswith("/status"):
            return httpx.Response(200, json={"status": "READ"})
        return httpx.Response(404, json={"caminho": caminho})

    def enviados(self) -> list[dict]:
        return [c for m, p, c in self.pedidos if m == "POST" and p.endswith("/message")]

    def notas(self) -> list[str]:
        return [c.get("text", "") for m, p, c in self.pedidos if p.endswith("/note")]

    def etiquetas(self) -> list[tuple[str, dict]]:
        return [(p, c) for m, p, c in self.pedidos if "/tags" in p]


@pytest.fixture
async def mundo(monkeypatch):
    from app.agendador.banco import RepoAgendador, abrir_pool, fechar_pool
    from app.agendador.servico import Agendador
    from app.canal.helena_conta import HelenaConta
    from app.entrada_agendador import criar_app

    monkeypatch.setenv("AGENTESIA_WEBHOOK_SEGREDO", "segredo-de-teste")
    monkeypatch.setenv("AGENTESIA_AGENDADOR_URL_PUBLICA", "https://agendador.teste")
    pool = await abrir_pool(URL)
    repo = RepoAgendador(pool)
    if not await repo.liberado():
        from pathlib import Path
        await pool.execute((Path(__file__).parents[1] / "db" / "migracoes" / "029_agentesia_agendador.sql").read_text(encoding="utf-8"))
        repo = RepoAgendador(pool)
    conta = str(uuid.uuid4())
    segredo = await pool.fetchval("select vault.create_secret('token-do-cofre', 'teste agendador')")
    esc = await pool.fetchval("""insert into agentesia_escritorios (nome, id_conta_helena, id_segredo_helena)
                                 values ('Ponta a ponta agendador', $1::uuid, $2::uuid) returning id::text""", conta, segredo)
    await pool.execute("""insert into agentesia_canais (id_escritorio, id_canal_helena, numero_normalizado, tipo) values
                          ($1::uuid, 'canal-comum', '5511900000000', 'nao_oficial'), ($1::uuid, 'canal-of', '5511911112222', 'oficial')""", esc)
    helena = HelenaSimulada()
    http = httpx.AsyncClient(transport=httpx.MockTransport(helena))
    ag = Agendador(repo, helena_url="https://helena.teste", helena_por_token=lambda t, u: HelenaConta(t, u, http=http))
    app = criar_app(agendador=ag, motor=False)
    cliente = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://agendador")
    try:
        yield {"pool": pool, "repo": repo, "ag": ag, "helena": helena, "cliente": cliente, "esc": esc, "conta": conta}
    finally:
        await cliente.aclose()
        await http.aclose()
        await pool.execute("delete from agentesia_escritorios where id = $1::uuid", esc)
        await fechar_pool(pool)


async def _vencer(pool, esc):
    """Põe na hora tudo que está na fila (simula o tempo passando)."""
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() - interval '1 minute'
                          where id_escritorio = $1::uuid and situacao = 'pendente'""", esc)


async def _situacoes(pool, esc, telefone):
    return [r["situacao"] for r in await pool.fetch(
        """select situacao from agentesia_agendador_itens where id_escritorio = $1::uuid and telefone = $2
           order by criado_em, passo nulls first""", esc, telefone)]


async def test_numero_comum_avulsa_e_sequencia_cortada_pela_resposta(mundo):
    from app.agendador.envio import Motor
    from app.canal.webhook import segredo_do_escritorio
    from app.followup.servico import tem_mensagem_agendada

    c, h, pool, esc, ids = mundo["cliente"], mundo["helena"], mundo["pool"], mundo["esc"], {"id_da_conta": mundo["conta"], "id_da_sessao": "s-comum", "id_do_usuario": "u1"}
    ctx = (await c.get("/api/contexto", params=ids)).json()
    assert ctx["ok"] and ctx["destino"]["tipo_canal"] == "nao_oficial" and ctx["usuario"] == "Ana Atendente"
    # avulsa
    r = await c.post("/api/agendar", json={**ids, "quando": (AGORA() + timedelta(minutes=30)).isoformat(),
                                           "conteudo": {"tipo": "texto", "texto": "Oi Maria, lembrete da perícia"}})
    assert r.status_code == 200 and r.json()["nota"]
    assert await tem_mensagem_agendada(pool, esc, "5511988887777")                        # follow-up da IA não entra
    await _vencer(pool, esc)
    motor = Motor(mundo["ag"], intervalo_s=1)
    assert (await motor.rodada())["enviadas"] == 1
    assert h.enviados()[-1] == {"text": "Oi Maria, lembrete da perícia", "channelId": "canal-comum"}
    # sequência montada no botão e já começada
    r = await c.post("/api/sequencias", json={**ids, "nome": "Follow documentos", "etiqueta": "📅 Teste", "parar_ao_responder": True,
                                              "iniciar": True, "passos": [
                                                  {"qtd": 0, "unidade": "hora", "tipo": "texto", "texto": "Passo 1"},
                                                  {"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "Passo 2"},
                                                  {"qtd": 3, "unidade": "dia", "tipo": "texto", "texto": "Passo 3"}]})
    assert r.status_code == 200, r.text
    assert len(r.json()["itens"]) == 3 and r.json()["etiqueta"] is True
    assert any("SEQUÊNCIA AGENDADA" in n for n in h.notas())
    assert any(p.endswith("/c-maria/tags") and c_.get("operation") == "InsertIfNotExists" for p, c_ in h.etiquetas())
    assert any(m == "POST" and p == "/core/v1/webhook/subscription" for m, p, _ in h.pedidos)   # parar ao responder ligado
    # só o 1º passo vence
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() - interval '1 minute'
                          where id_escritorio = $1::uuid and passo = 1""", esc)
    assert (await motor.rodada())["enviadas"] == 1 and h.enviados()[-1]["text"] == "Passo 1"
    # o lead responde: webhook da Helena
    webhook = {"eventType": "MESSAGE_RECEIVED", "content": {"id": "in-1", "companyId": mundo["conta"], "sessionId": "s-comum",
               "direction": "FROM_HUB", "type": "TEXT", "text": "Oi! Já separei os documentos",
               # 1 s à frente: o relógio do banco local oscila frações de milissegundo e o teste falhava às vezes
               "timestamp": (AGORA() + timedelta(seconds=1)).isoformat(),
               "details": {"from": "5511988887777", "to": "5511900000000"}}}
    r = await c.post(f"/webhook/{esc}", params={"segredo": segredo_do_escritorio(esc, "agendador")}, json=webhook)
    assert r.json()["feito"] == "resposta" and r.json()["paradas"] == 1
    # 17/12 (dono): PAUSA, não cancela; o resto fica guardado e a etiqueta fica
    assert await _situacoes(pool, esc, "5511988887777") == ["enviada", "enviada", "pausado", "pausado"]
    assert await pool.fetchval("select situacao from agentesia_agendador_execucoes where id_escritorio = $1::uuid", esc) == "pausada"
    assert not any(c_.get("operation") == "DeleteIfExists" for _, c_ in h.etiquetas())   # etiqueta fica
    assert "SEQUÊNCIA PAUSADA" in h.notas()[-1]
    assert not await tem_mensagem_agendada(pool, esc, "5511988887777")                    # nada na fila: IA volta
    ctx = (await c.get("/api/contexto", params=ids)).json()
    pausada = next(x for x in ctx["execucoes"] if x["situacao"] == "pausada")
    assert pausada["faltam"] == 2
    # Continuar: retoma de onde parou, com os mesmos intervalos contados de agora
    antes = {r["passo"]: r["agendada_para"] for r in await pool.fetch(
        "select passo, agendada_para from agentesia_agendador_itens where id_execucao = $1::uuid", pausada["id"])}
    r = await c.post("/api/continuar-sequencia", json={**ids, "id_execucao": pausada["id"]})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["itens"] == 2, r.text
    depois = {r_["passo"]: (r_["agendada_para"], r_["situacao"]) for r_ in await pool.fetch(
        "select passo, agendada_para, situacao from agentesia_agendador_itens where id_execucao = $1::uuid", pausada["id"])}
    assert depois[2][1] == depois[3][1] == "pendente"
    assert abs((depois[3][0] - depois[2][0]) - (antes[3] - antes[2])) < timedelta(seconds=2)   # mesmo intervalo
    assert depois[2][0] > AGORA() and "SEQUÊNCIA REATIVADA" in h.notas()[-1]
    assert await pool.fetchval("select situacao from agentesia_agendador_execucoes where id = $1::uuid", pausada["id"]) == "ativa"
    # a resposta antiga (antes de retomar) não pausa de novo; uma nova, sim
    h.ultima_do_contato["s-comum"] = AGORA() - timedelta(minutes=1)
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() - interval '1 minute'
                          where id_execucao = $1::uuid and passo = 2""", pausada["id"])
    assert (await motor.rodada())["enviadas"] == 1                                         # o passo 2 saiu
    r = await c.post("/api/pausar-sequencia", json={**ids, "id_execucao": pausada["id"]})
    assert r.json() == {"ok": True, "guardadas": 1}
    assert (await c.post("/api/continuar-sequencia", json={**ids, "id_execucao": pausada["id"]})).json()["ok"]
    assert (await c.post("/api/cancelar-sequencia", json={**ids, "id_execucao": pausada["id"]})).json()["ok"]
    # webhook com segredo errado não entra
    assert (await c.post(f"/webhook/{esc}", params={"segredo": "x"}, json=webhook)).status_code == 403


async def test_corte_pelo_motor_quando_o_webhook_se_perde(mundo):
    from app.agendador.envio import Motor

    c, h, pool, esc = mundo["cliente"], mundo["helena"], mundo["pool"], mundo["esc"]
    ids = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-comum"}
    r = await c.post("/api/sequencias", json={**ids, "nome": "Sem webhook", "parar_ao_responder": True, "iniciar": True, "passos": [
        {"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "A"}, {"qtd": 2, "unidade": "dia", "tipo": "texto", "texto": "B"}]})
    assert r.status_code == 200, r.text
    motor = Motor(mundo["ag"], intervalo_s=1)
    # 18/12 (dono): respondeu depois de agendar, mas antes de sair a 1ª mensagem: não pausa, a 1ª sai
    h.ultima_do_contato["s-comum"] = AGORA() + timedelta(seconds=5)
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() - interval '1 minute'
                          where id_escritorio = $1::uuid and passo = 1""", esc)
    assert (await motor.rodada())["enviadas"] == 1
    # respondeu depois da 1ª (o webhook se perdeu): o motor confere a conversa e pausa antes da 2ª
    h.ultima_do_contato["s-comum"] = AGORA() + timedelta(minutes=1)
    await _vencer(pool, esc)
    enviados_antes = len(h.enviados())
    resultado = await motor.rodada()
    assert resultado["paradas"] == 1 and len(h.enviados()) == enviados_antes  # nada saiu
    assert await _situacoes(pool, esc, "5511988887777") == ["enviada", "pausado"]       # pausou: nada se perde


async def test_numero_oficial_janela_fechada_so_template_com_nome_de_cada_contato(mundo):
    from app.agendador.envio import Motor

    c, h, pool, esc = mundo["cliente"], mundo["helena"], mundo["pool"], mundo["esc"]
    ids = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-of"}
    ctx = (await c.get("/api/contexto", params=ids)).json()
    assert ctx["destino"]["tipo_canal"] == "oficial" and ctx["destino"]["janela"] == "EXPIRED"
    assert [m["situacao"] for m in ctx["modelos_oficiais"]] == ["aprovado", "em_analise"]
    # mensagem comum com a janela fechada: recusada
    r = await c.post("/api/agendar", json={**ids, "quando": (AGORA() + timedelta(hours=1)).isoformat(), "conteudo": {"tipo": "texto", "texto": "oi"}})
    assert r.status_code == 400 and "fechada" in r.json()["erro"]
    # sequência de templates com {nome}, presa ao número oficial
    passo = {"tipo": "modelo_oficial", "id_modelo_oficial": "t-ret", "nome_modelo_oficial": "retomada",
             "parametros": {"nome": "{nome}"}, "texto": "Oi {{nome}}, podemos continuar?"}
    r = await c.post("/api/sequencias", json={**ids, "nome": "Retomada oficial", "iniciar": True,
                                              "passos": [{"qtd": 0, "unidade": "hora", **passo}, {"qtd": 2, "unidade": "dia", **passo}]})
    assert r.status_code == 200, r.text
    assert r.json()["itens"][0]["texto"] == "Oi João, podemos continuar?"
    canal = await pool.fetchval("select id_canal_helena from agentesia_agendador_sequencias where id = $1::uuid", r.json()["id"])
    assert canal == "canal-of"
    # texto livre numa sequência do oficial: recusado
    r2 = await c.post("/api/sequencias", json={**ids, "nome": "x", "passos": [{"qtd": 0, "unidade": "hora", "tipo": "texto", "texto": "oi"}]})
    assert r2.status_code == 400
    await _vencer(pool, esc)
    assert (await Motor(mundo["ag"], intervalo_s=1).rodada())["enviadas"] == 2
    assert h.enviados()[-2:] == [{"templateId": "t-ret", "parameters": {"nome": "João"}}] * 2
    # a sequência do número oficial não aparece num número comum
    ctx_comum = (await c.get("/api/contexto", params={**ids, "id_da_sessao": "s-comum"})).json()
    assert "Retomada oficial" not in [s["nome"] for s in ctx_comum["sequencias"]]


async def test_numero_oficial_janela_aberta_mensagem_comum_so_ate_fechar(mundo):
    c = mundo["cliente"]
    ids = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-of-aberta"}
    ctx = (await c.get("/api/contexto", params=ids)).json()
    fecha = datetime.fromisoformat(ctx["destino"]["janela_ate"])
    assert timedelta(hours=3, minutes=50) < fecha - AGORA() < timedelta(hours=4, minutes=10)   # última do contato há 20 h
    ok = await c.post("/api/agendar", json={**ids, "quando": (AGORA() + timedelta(hours=1)).isoformat(),
                                            "conteudo": {"tipo": "texto", "texto": "Às 13h te mando o resumo"}})
    assert ok.status_code == 200, ok.text
    tarde = await c.post("/api/agendar", json={**ids, "quando": (AGORA() + timedelta(hours=6)).isoformat(),
                                               "conteudo": {"tipo": "texto", "texto": "tarde demais"}})
    assert tarde.status_code == 400 and "fecha" in tarde.json()["erro"]
    modelo = await c.post("/api/agendar", json={**ids, "quando": (AGORA() + timedelta(days=2)).isoformat(),
                                                "conteudo": {"tipo": "modelo_oficial", "id_modelo_oficial": "t-ret",
                                                             "parametros": {"nome": "{nome}"}}})
    assert modelo.status_code == 200 and modelo.json()["item"]["parametros"] == {"nome": "Rosa"}


async def test_revisao_18_12_pausa_retomada_e_apagar(mundo):
    """Revisão de 18/12: (1) pausada não deixa pôr o contato de novo na mesma sequência; (2) retomar nunca põe dois
    passos no mesmo minuto nem no passado; (3) sequência com contato pausado não é apagada; (5) pausou enquanto o motor
    reservava: a intenção não é gravada e o passo fica guardado; (6) passo guardado em execução ativa: vira pausada."""
    c, pool, esc, repo = mundo["cliente"], mundo["pool"], mundo["esc"], mundo["repo"]
    ids = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-comum"}
    r = await c.post("/api/sequencias", json={**ids, "nome": "Revisão", "parar_ao_responder": True, "iniciar": True, "passos": [
        {"qtd": 1, "unidade": "hora", "tipo": "texto", "texto": "A"}, {"qtd": 2, "unidade": "hora", "tipo": "texto", "texto": "B"},
        {"qtd": 3, "unidade": "hora", "tipo": "texto", "texto": "C"}]})
    assert r.status_code == 200, r.text
    id_exec, id_seq = r.json()["id_execucao"], await pool.fetchval(
        "select id_sequencia::text from agentesia_agendador_execucoes where id_escritorio = $1::uuid", esc)
    assert (await c.post("/api/pausar-sequencia", json={**ids, "id_execucao": id_exec})).json()["ok"]
    # (1) de novo na mesma sequência, pausada: recusa
    r = await c.post("/api/agendar-sequencia", json={**ids, "id_sequencia": id_seq})
    assert r.status_code >= 400 and "pausada" in r.text
    # (3) não apaga
    with pytest.raises(Exception, match="pausados"):
        await repo.apagar_sequencia(esc, id_seq)
    # (2) passos guardados em horários que a janela junta (sem janela aqui: forço dois iguais e um no passado)
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() - interval '2 days'
                          where id_execucao = $1::uuid and passo = 1""", id_exec)
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() + interval '5 hours'
                          where id_execucao = $1::uuid and passo in (2, 3)""", id_exec)
    assert (await c.post("/api/continuar-sequencia", json={**ids, "id_execucao": id_exec})).json()["ok"]
    horas = [r_["agendada_para"] for r_ in await pool.fetch(
        "select agendada_para from agentesia_agendador_itens where id_execucao = $1::uuid order by passo", id_exec)]
    agora = await pool.fetchval("select now()")
    assert all(h >= agora - timedelta(seconds=5) for h in horas) and horas == sorted(horas) and len(set(horas)) == 3
    # (5) o motor reservou o passo 1, a sequência pausou antes de gravar a intenção: não envia, fica guardado
    await pool.execute("""update agentesia_agendador_itens set situacao = 'enviando', envio_iniciado_em = null
                          where id_execucao = $1::uuid and passo = 1""", id_exec)
    await pool.execute("update agentesia_agendador_execucoes set situacao = 'pausada' where id = $1::uuid", id_exec)
    id_1 = await pool.fetchval("select id::text from agentesia_agendador_itens where id_execucao = $1::uuid and passo = 1", id_exec)
    assert await repo.marcar_iniciado(id_1) is False
    assert await pool.fetchval("select situacao from agentesia_agendador_itens where id = $1::uuid", id_1) == "pausado"
    # (6) execução ativa só com passos guardados (retomada no meio): vira pausada, não conclui nem cancela
    await pool.execute("update agentesia_agendador_execucoes set situacao = 'ativa' where id = $1::uuid", id_exec)
    await pool.execute("update agentesia_agendador_itens set situacao = 'pausado' where id_execucao = $1::uuid", id_exec)
    await mundo["ag"].fechar_execucoes_terminadas()
    assert await pool.fetchval("select situacao from agentesia_agendador_execucoes where id = $1::uuid", id_exec) == "pausada"
    assert set(await _situacoes(pool, esc, "5511988887777")) == {"pausado"}


async def test_revisao_18_12_cancelada_a_mao_nao_diz_concluida(mundo):
    c, pool, esc, h = mundo["cliente"], mundo["pool"], mundo["esc"], mundo["helena"]
    ids = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-comum"}
    r = await c.post("/api/sequencias", json={**ids, "nome": "Só cancelar", "parar_ao_responder": True, "iniciar": True, "passos": [
        {"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "A"}]})
    id_item = r.json()["itens"][0]["id"]
    assert (await c.post("/api/cancelar", json={**ids, "id_item": id_item})).json()["ok"]
    await mundo["ag"].fechar_execucoes_terminadas()
    assert await pool.fetchval("select situacao from agentesia_agendador_execucoes where id_escritorio = $1::uuid", esc) == "cancelada"
    assert "CONCLUÍDA" not in h.notas()[-1]


async def _sequencia(mundo, nome, n=3, **extra):
    """Monta e começa uma sequência de n textos (1, 2, 3... dias) no contato do número comum."""
    ids = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-comum"}
    r = await mundo["cliente"].post("/api/sequencias", json={
        **ids, "nome": nome, "parar_ao_responder": False, "iniciar": True, **extra,
        "passos": [{"qtd": i, "unidade": "dia", "tipo": "texto", "texto": f"P{i}"} for i in range(1, n + 1)]})
    assert r.status_code == 200, r.text
    return ids, r.json()


async def _vencer_passo(pool, id_execucao, passo):
    await pool.execute("""update agentesia_agendador_itens set agendada_para = now() - interval '1 minute'
                          where id_execucao = $1::uuid and passo = $2""", id_execucao, passo)


async def test_cancelada_com_o_passo_ja_reservado_nao_envia(mundo):
    """20/12: "Tirar da sequência" entre a reserva do motor e o envio: a mensagem não sai."""
    pool, repo = mundo["pool"], mundo["repo"]
    ids, r = await _sequencia(mundo, "Cancelar no meio")
    await _vencer_passo(pool, r["id_execucao"], 1)
    item = (await repo.reservar(4, 15))[0]
    assert (await mundo["cliente"].post("/api/cancelar-sequencia", json={**ids, "id_execucao": r["id_execucao"]})).json()["ok"]
    assert await repo.marcar_iniciado(item["id"]) is False
    assert await _situacoes(pool, mundo["esc"], "5511988887777") == ["cancelada"] * 3


async def test_pausar_e_reativar_duas_vezes_nao_empurra_a_proxima(mundo):
    """20/12: a 2ª retomada conta o intervalo da 1ª retomada, não do começo da sequência (somava o tempo já passado)."""
    pool, repo, esc = mundo["pool"], mundo["repo"], mundo["esc"]
    _, r = await _sequencia(mundo, "Duas pausas", n=1)
    id_exec, agora = r["id_execucao"], AGORA()
    await pool.execute("update agentesia_agendador_execucoes set iniciada_em = $2 where id = $1::uuid", id_exec, agora - timedelta(days=6))
    await pool.execute("update agentesia_agendador_itens set agendada_para = $2 where id_execucao = $1::uuid", id_exec, agora + timedelta(days=4))
    quando = []
    for dia in (-1, 0):                          # começou no dia 0 com 10 dias de espera; pausas no dia 5 e no dia 6
        await repo.pausar_execucao(esc, id_exec, "pausada")
        _, itens = await repo.continuar_execucao(esc, id_exec, agora + timedelta(days=dia), lambda q, janela, fuso: q)
        quando.append(itens[0]["agendada_para"] - agora)
    assert [round(q / timedelta(days=1)) for q in quando] == [9, 10]


async def test_salvar_e_comecar_com_erro_nao_deixa_sequencia_repetida(mundo):
    """20/12: variável vazia do modelo recusa o começo; a sequência salva um instante antes sai junto."""
    pool, esc = mundo["pool"], mundo["esc"]
    passo = {"qtd": 1, "unidade": "dia", "tipo": "modelo_oficial", "id_modelo_oficial": "t-ret", "nome_modelo_oficial": "retomada",
             "texto": "Sobre {{beneficio}}"}
    corpo = {"id_da_conta": mundo["conta"], "id_da_sessao": "s-of", "nome": "Benefício", "iniciar": True}
    r = await mundo["cliente"].post("/api/sequencias", json={**corpo, "passos": [{**passo, "parametros": {"beneficio": ""}}]})
    assert r.status_code == 400, r.text
    assert await pool.fetchval("select count(*) from agentesia_agendador_sequencias where id_escritorio = $1::uuid", esc) == 0
    r = await mundo["cliente"].post("/api/sequencias", json={**corpo, "passos": [{**passo, "parametros": {"beneficio": "BPC"}}]})
    assert r.status_code == 200, r.text
    assert await pool.fetchval("select count(*) from agentesia_agendador_sequencias where id_escritorio = $1::uuid", esc) == 1


async def test_etiqueta_fica_enquanto_outra_sequencia_pausada_usa(mundo):
    """20/12: a sequência B termina e a A, pausada, usa a mesma etiqueta: ela fica; sai quando a A acaba."""
    c, h = mundo["cliente"], mundo["helena"]
    tirou = lambda: any(e.get("operation") == "DeleteIfExists" for _, e in h.etiquetas())  # noqa: E731
    ids, a = await _sequencia(mundo, "A", etiqueta="📅 Igual")
    assert (await c.post("/api/pausar-sequencia", json={**ids, "id_execucao": a["id_execucao"]})).json()["ok"]
    _, b = await _sequencia(mundo, "B", etiqueta="📅 Igual")
    assert (await c.post("/api/cancelar-sequencia", json={**ids, "id_execucao": b["id_execucao"]})).json()["ok"]
    assert not tirou()
    assert (await c.post("/api/cancelar-sequencia", json={**ids, "id_execucao": a["id_execucao"]})).json()["ok"]
    assert tirou()


async def test_sequencia_renomeada_nao_entra_duas_vezes_no_mesmo_contato(mundo):
    """20/12: a trava comparava só o nome; renomeada, o contato entrava de novo e recebia tudo em dobro."""
    pool, esc = mundo["pool"], mundo["esc"]
    ids, r = await _sequencia(mundo, "Retomada")
    await pool.execute("update agentesia_agendador_sequencias set nome = 'Retomada 2' where id = $1::uuid", r["id"])
    de_novo = await mundo["cliente"].post("/api/agendar-sequencia", json={**ids, "id_sequencia": r["id"]})
    assert de_novo.status_code == 400 and "já está na sequência" in de_novo.json()["erro"]
    assert len(await _situacoes(pool, esc, "5511988887777")) == 3


async def test_nota_de_conclusao_conta_as_canceladas_a_mao(mundo):
    """20/12: saiu a 1ª e a equipe cancelou as outras: a nota não diz que todas foram enviadas."""
    from app.agendador.envio import Motor

    c, h, pool = mundo["cliente"], mundo["helena"], mundo["pool"]
    ids, r = await _sequencia(mundo, "Parcial")
    await _vencer_passo(pool, r["id_execucao"], 1)
    motor = Motor(mundo["ag"], intervalo_s=1)
    assert (await motor.rodada())["enviadas"] == 1
    for item in r["itens"][1:]:
        assert (await c.post("/api/cancelar", json={**ids, "id_item": item["id"]})).json()["ok"]
    await motor.rodada()
    assert "CONCLUÍDA" in h.notas()[-1] and "2 mensagens canceladas pela equipe" in h.notas()[-1]
    assert "Todas as mensagens" not in h.notas()[-1]


async def test_uma_resposta_conta_so_para_a_ultima_mensagem(mundo):
    """20/12: 3 envios e 1 resposta contavam 3 respostas; a 2ª fala do contato também não marca o envio anterior."""
    pool, repo, esc = mundo["pool"], mundo["repo"], mundo["esc"]
    _, r = await _sequencia(mundo, "Métrica")
    await pool.execute("""update agentesia_agendador_itens set situacao = 'enviada', enviada_em = now() - make_interval(days => 4 - passo)
                          where id_execucao = $1::uuid""", r["id_execucao"])
    assert await repo.marcar_respondeu(esc, "5511988887777", AGORA() + timedelta(seconds=5)) == 1
    assert await repo.marcar_respondeu(esc, "5511988887777", AGORA() + timedelta(seconds=9)) == 0
    metricas = await repo.metricas(esc, AGORA() - timedelta(days=7))
    assert metricas["mensagens"]["responderam"] == 1 and metricas["resposta_por_passo"] == [{"passo": 3, "responderam": 1}]


async def test_mensagem_avulsa_tambem_liga_o_webhook(mundo):
    """20/12: escritório que só agenda avulsa nunca recebia a resposta do lead. Falha ao assinar não derruba o agendamento."""
    h, ids = mundo["helena"], {"id_da_conta": mundo["conta"], "id_da_sessao": "s-comum"}
    corpo = {**ids, "quando": (AGORA() + timedelta(hours=1)).isoformat(), "conteudo": {"tipo": "texto", "texto": "oi"}}

    class Quebrada:
        def __init__(self, helena):
            self._h = helena

        def __getattr__(self, nome):
            return getattr(self._h, nome)

        async def garantir_assinatura(self, *a, **k):
            raise RuntimeError("corpo fora do formato")

    ag, normal = mundo["ag"], mundo["ag"]._helena_por_token
    ag._helena_por_token = lambda t, u: Quebrada(normal(t, u))
    assert (await mundo["cliente"].post("/api/agendar", json=corpo)).status_code == 200
    ag._helena_por_token = normal
    assert (await mundo["cliente"].post("/api/agendar", json=corpo)).status_code == 200
    assert sum(m == "POST" and p == "/core/v1/webhook/subscription" for m, p, _ in h.pedidos) == 1
