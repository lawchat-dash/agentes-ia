"""Confiabilidade da fila de ações (auditoria de 20/12): reinício e falha do banco no meio da rodada, ordem das ações,
mensagem que não pode sair duas vezes.

Só roda com AGENTESIA_TESTE_PG_URL (node db/testes/servidor_local.mjs PORTA)."""

import json
import uuid

import httpx
import pytest

from app.acoes import Executor
from app.banco.postgres import RepositorioPostgres
from app.canal.helena_conta import HelenaConta
from tests.test_robustez_pg import URL, _base, _limpar_fila

pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


@pytest.fixture
async def fila():
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    await _limpar_fila(pool)
    b = await _base(pool)

    async def por(tipo, dados, criado="0 seconds", **campos):
        return await pool.fetchval(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, criado_em, situacao, travada_ate)
               values ($1, $2, $3, $4, $5::jsonb, now() + $6::text::interval, $7, now() + $8::text::interval) returning id""",
            b["esc"], b["lead"], tipo, uuid.uuid4().hex, json.dumps(dados), criado, campos.get("situacao", "pendente"),
            campos.get("travada"))

    async def ver(id_acao):
        return await pool.fetchrow("select * from agentesia_acoes where id = $1", id_acao)
    try:
        yield pool, b, por, ver
    finally:
        await _limpar_fila(pool)
        await repo.fechar()


def _executor(pool, responder):
    pedidos = []

    def rede(pedido):
        pedidos.append((pedido.method, pedido.url.path, json.loads(pedido.content) if pedido.content else None))
        return responder(pedido)
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(rede))
    return Executor(pool, "https://api.helena.run", helena_por_token=lambda t, u: HelenaConta(t, u, cliente)), pedidos


def _ok(_pedido):
    return httpx.Response(200, json={"id": "m-" + uuid.uuid4().hex[:8]})


async def test_banco_falhou_numa_acao_e_as_outras_reservadas_seguem(fila, monkeypatch):
    pool, _b, por, ver = fila
    executor, _ = _executor(pool, _ok)
    ids = [await por("nota", {"texto": f"n{i}"}, f"{i - 9} seconds") for i in range(3)]
    original = executor._executar

    async def executar(acao):
        if acao["id"] == ids[0]:
            raise TimeoutError("banco ocupado ao gravar o resultado")
        await original(acao)
    monkeypatch.setattr(executor, "_executar", executar)
    assert await executor.rodar_uma_vez() == 3
    assert [(await ver(i))["situacao"] for i in ids] == ["executando", "feita", "feita"]


async def test_desligar_no_meio_da_rodada_devolve_o_que_nao_comecou(fila, monkeypatch):
    pool, _b, por, ver = fila
    executor, _ = _executor(pool, _ok)
    ids = [await por("nota", {"texto": f"n{i}"}, f"{i - 9} seconds") for i in range(3)]
    original = executor._executar

    async def executar(acao):
        await original(acao)
        executor.parar()                                 # o deploy chegou durante a 1ª ação
    monkeypatch.setattr(executor, "_executar", executar)
    await executor.rodar_uma_vez()
    assert (await ver(ids[0]))["situacao"] == "feita"
    for i in ids[1:]:
        linha = await ver(i)
        assert (linha["situacao"], linha["tentativas"]) == ("pendente", 0)     # o servidor novo pega na hora


async def test_acoes_rodam_na_ordem_em_que_foram_pedidas(fila, monkeypatch):
    pool, _b, por, _ver = fila
    executor, _ = _executor(pool, _ok)
    feitas = []

    async def executar(acao):
        feitas.append(acao["id"])
    monkeypatch.setattr(executor, "_executar", executar)
    esperado = []
    for i in range(8):                                   # gravadas de trás para frente: a ordem física é a inversa
        esperado.insert(0, await por("nota", {"texto": str(i)}, f"{-i - 1} minutes"))
    await executor.rodar_uma_vez()
    assert feitas == esperado


# ------------------------------------------------------------------ a mesma mensagem não sai duas vezes
async def test_502_no_envio_ao_lead_nao_e_repetido(fila):
    """502/504 vêm do proxy: a Helena pode ter aceitado. O envio do turno já não repetia; o da fila repetia 5 vezes."""
    pool, b, por, ver = fila
    executor, pedidos = _executor(pool, lambda p: httpx.Response(502))
    acao = await por("enviar_mensagem", {"texto": "link do contrato"})
    await executor.rodar_uma_vez()
    linha = await ver(acao)
    assert linha["situacao"] == "falhou" and "talvez_enviado" in linha["erro"]
    assert await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'nota'", b["lead"]) == 1
    assert len(pedidos) == 1


async def test_500_no_envio_continua_sendo_repetido(fila):
    pool, _b, por, ver = fila
    executor, _ = _executor(pool, lambda p: httpx.Response(500))
    acao = await por("enviar_mensagem", {"texto": "oi"})
    await executor.rodar_uma_vez()
    linha = await ver(acao)
    assert linha["situacao"] == "pendente" and "envio_iniciado" not in json.loads(linha["dados"])


async def test_servidor_caiu_no_meio_do_envio_nao_manda_de_novo(fila, monkeypatch):
    pool, b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)
    acao = await por("enviar_mensagem", {"texto": "Seu contrato está pronto"})
    original = pool.execute

    async def execute(sql, *args, **kw):                 # a mensagem saiu e o banco caiu antes do 'feita'
        if "situacao = 'feita'" in sql:
            raise TimeoutError("banco fora")
        return await original(sql, *args, **kw)
    monkeypatch.setattr(executor, "_pool", type("P", (), {"execute": staticmethod(execute), "fetch": pool.fetch,
                                                         "fetchval": pool.fetchval, "fetchrow": pool.fetchrow})())
    await executor.rodar_uma_vez()
    monkeypatch.setattr(executor, "_pool", pool)
    assert (await ver(acao))["situacao"] == "executando" and len(pedidos) == 1
    await pool.execute("update agentesia_acoes set travada_ate = now() - interval '1 second' where id = $1", acao)
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "falhou"
    assert len([p for p in pedidos if p[1].endswith("/message")]) == 1         # uma mensagem só
    assert await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1 and chave_unica like '%talvez_enviado'",
                               b["lead"]) == 1                                  # e a equipe confere


async def test_acao_presa_que_nao_comecou_o_envio_sai_normal(fila):
    pool, _b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)
    acao = await por("enviar_mensagem", {"texto": "oi"}, situacao="executando", travada="-1 seconds")
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "feita" and len(pedidos) == 1


async def test_falha_ao_gravar_a_parte_reenviada_nao_manda_a_parte_de_novo(fila, monkeypatch):
    pool, _b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)

    async def quebra(*a, **k):
        raise TimeoutError("banco ocupado")
    monkeypatch.setattr(executor, "_gravar_parte_da_ia", quebra)
    acao = await por("enviar_mensagem", {"texto": "Olá", "id_turno_ia": str(uuid.uuid4())})
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "feita" and len(pedidos) == 1


@pytest.mark.parametrize("falha, situacao", [(httpx.ReadTimeout, "falhou"), (httpx.ConnectTimeout, "pendente")])
async def test_aviso_no_grupo_pela_zapi_sem_resposta_para_na_terceira(fila, monkeypatch, falha, situacao):
    """Aviso interno perdido é pior que em dobro: o incerto é repetido, mas no máximo até a 3ª vez."""
    from app import grupo_alerta
    from app.gestao.relatorio_diario import ZApi
    pool, b, por, ver = fila
    executor, _ = _executor(pool, _ok)

    def rede(pedido):
        raise falha("demorou", request=pedido)

    async def cliente(_pool, _http=None):
        return ZApi("inst", "tok", http=httpx.AsyncClient(transport=httpx.MockTransport(rede)))
    monkeypatch.setattr(grupo_alerta, "cliente", cliente)
    acao = await por("notificar", {"via": "grupo", "grupo": "g1", "texto": "aviso", "evento": "contrato_assinado"})
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "pendente"
    for _ in range(2):
        await pool.execute("update agentesia_acoes set proxima_em = now() where id = $1", acao)
        await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == situacao
    assert await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'nota'", b["lead"]) == 0


async def test_turno_cortado_sem_nada_enviado_nao_manda_as_partes_antigas(fila):
    """As mensagens do lead voltaram para a fila e o turno novo responde: mandar as partes velhas era resposta em dobro."""
    pool, b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)
    turno = await pool.fetchval(
        """insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
           values ($1, $2, 'producao', 'erro', 'turno_interrompido', now()) returning id""", b["esc"], b["lead"])
    acao = await por("retomar_envio", {"id_turno": str(turno), "partes": [{"texto": "Olá"}, {"texto": "Qual o seu nome?"}]})
    await executor.rodar_uma_vez()
    await executor.rodar_uma_vez()
    assert json.loads((await ver(acao))["resultado"])["acao"] == "nada"
    assert not [p for p in pedidos if p[1].endswith("/message")]


async def test_erro_de_programa_numa_acao_nao_vira_tipo_desconhecido(fila, monkeypatch):
    pool, _b, por, ver = fila
    executor, _ = _executor(pool, _ok)

    async def nota(_contexto, _dados):
        return None.texto                                # AttributeError de dentro da ação
    monkeypatch.setattr(executor, "_nota", nota)
    acao = await por("nota", {"texto": "x"})
    estranha = await por("tipo_que_nao_existe", {})
    await executor.rodar_uma_vez()
    linha = await ver(acao)
    assert linha["situacao"] == "pendente" and "AttributeError" in linha["erro"]          # registra e tenta de novo
    linha = await ver(estranha)
    assert linha["situacao"] == "falhou" and "tipo de ação desconhecido" in linha["erro"]


async def test_conclusao_que_falha_nao_repete_a_nota(fila):
    from datetime import datetime, timezone
    pool, _b, por, ver = fila

    def responder(pedido):
        if pedido.url.path.endswith("/complete"):
            return httpx.Response(500)
        return httpx.Response(200, json={"id": "x", "status": "OPEN"})
    executor, pedidos = _executor(pool, responder)
    acao = await por("concluir_atendimento", {"motivo": "sem_interacao", "nota": "🔒 Lead concluído", "desde":
                                              datetime.now(timezone.utc).isoformat()})
    for _ in range(3):
        await pool.execute("update agentesia_acoes set proxima_em = now() where id = $1", acao)
        await executor.rodar_uma_vez()
    assert (await ver(acao))["tentativas"] == 3
    assert sum(p[1].endswith("/note") for p in pedidos) == 1


async def test_laco_so_procura_acao_presa_uma_vez_por_minuto(fila, monkeypatch):
    """A busca das presas não tem índice (lia a tabela inteira de 5 em 5 s); as pendentes seguem de 5 em 5 s."""
    pool, _b, por, ver = fila
    executor, _ = _executor(pool, _ok)
    voltas, original = [], executor.rodar_uma_vez

    async def uma_vez(*a, **k):
        voltas.append(k.get("travadas"))
        if len(voltas) == 3:
            executor.parar()
        return await original(*a, **k)
    monkeypatch.setattr(executor, "rodar_uma_vez", uma_vez)
    presa = await por("nota", {"texto": "x"}, situacao="executando", travada="-1 seconds")
    await executor.rodar(intervalo_s=0.01)
    assert voltas == [True, False, False] and (await ver(presa))["situacao"] == "feita"
    presa = await por("nota", {"texto": "y"}, situacao="executando", travada="-1 seconds")
    nova = await por("nota", {"texto": "z"})
    executor._parar.clear()
    await original(travadas=False)
    assert (await ver(presa))["situacao"] == "executando" and (await ver(nova))["situacao"] == "feita"


def _pool_que_cai(pool, executor, monkeypatch, quando):
    """Pool que passa a falhar (inclusive para gravar o resultado) a partir da consulta em que quando(sql) é verdade."""
    fora = []

    def passar(metodo):
        async def chamar(sql, *a, **k):
            if fora or quando(sql):
                fora.append(1)
                raise TimeoutError("banco fora")
            return await metodo(sql, *a, **k)
        return staticmethod(chamar)
    monkeypatch.setattr(executor, "_pool", type("P", (), {m: passar(getattr(pool, m))
                                                         for m in ("execute", "fetch", "fetchval", "fetchrow")})())
    return fora


async def test_queda_antes_do_envio_nao_conta_como_mensagem_que_pode_ter_saido(fila, monkeypatch):
    """A marca só vale se o envio começou: caiu ao ler o token, nada saiu, a mensagem (link do contrato) tem de ir."""
    pool, b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)
    acao = await por("enviar_mensagem", {"texto": "link do contrato"})
    fora = _pool_que_cai(pool, executor, monkeypatch, lambda sql: "decrypted_secrets" in sql)
    await executor.rodar_uma_vez()
    monkeypatch.setattr(executor, "_pool", pool)
    assert fora and (await ver(acao))["situacao"] == "executando" and pedidos == []
    await pool.execute("update agentesia_acoes set travada_ate = now() - interval '1 second' where id = $1", acao)
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "feita" and len(pedidos) == 1
    assert not await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'nota'", b["lead"])


async def test_aviso_a_equipe_com_502_e_repetido(fila):
    """Antes o 502 encerrava o aviso na 1ª vez, sem nota: o escritório não sabia do contrato assinado."""
    pool, b, por, ver = fila
    respostas = [httpx.Response(502), httpx.Response(200, json={"id": "m1"})]
    executor, pedidos = _executor(pool, lambda p: respostas.pop(0))
    acao = await por("notificar", {"de": "5511900000000", "para": "5511911111111", "texto": "contrato assinado", "rotulo": "Sócio"})
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "pendente"
    await pool.execute("update agentesia_acoes set proxima_em = now() where id = $1", acao)
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "feita" and len(pedidos) == 2


async def test_aviso_a_equipe_preso_por_queda_sai_de_novo(fila, monkeypatch):
    pool, _b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)
    acao = await por("notificar", {"de": "5511900000000", "para": "5511911111111", "texto": "contrato assinado", "rotulo": "Sócio"})
    _pool_que_cai(pool, executor, monkeypatch, lambda sql: "situacao = 'feita'" in sql)
    await executor.rodar_uma_vez()
    monkeypatch.setattr(executor, "_pool", pool)
    await pool.execute("update agentesia_acoes set travada_ate = now() - interval '1 second' where id = $1", acao)
    await executor.rodar_uma_vez()
    assert (await ver(acao))["situacao"] == "feita" and len(pedidos) == 2


async def test_zapi_bloqueada_segura_o_aviso_ate_voltar(fila, monkeypatch):
    """22/12: a Z-API bloqueou o número da LawChat e 26 avisos (3 contratos assinados) foram descartados em 2h30."""
    from app.canal.helena_conta import ErroHelenaApi
    pool, _b, por, ver = fila
    executor, _ = _executor(pool, _ok)
    fora = {"sim": True}

    async def enviar(self, destino, texto):
        if fora["sim"]:
            raise ErroHelenaApi("indisponivel", 'Z-API: HTTP 403: {"error":"You are blocked, contact support."}')
        return {"messageId": "z1"}
    monkeypatch.setattr(Executor, "_enviar_pela_zapi", enviar)
    await pool.execute("delete from agentesia_eventos where tipo = 'zapi_fora'")
    dados = {"via": "grupo", "grupo": "1-group", "para": "1-group", "texto": "Contrato assinado"}
    novo, velho = await por("notificar", dados, criado="-5 hours"), await por("notificar", dados, criado="-49 hours")
    await pool.execute("update agentesia_acoes set tentativas = 5")
    for _ in range(3):
        await pool.execute("update agentesia_acoes set proxima_em = now() where situacao = 'pendente'")
        await executor.rodar_uma_vez()
    assert (await ver(novo))["situacao"] == "pendente" and (await ver(velho))["situacao"] == "falhou"
    assert await pool.fetchval("select count(*) from agentesia_eventos where tipo = 'zapi_fora' and gravidade = 'critico'") == 1
    fora["sim"] = False
    await pool.execute("update agentesia_acoes set proxima_em = now() where situacao = 'pendente'")
    await executor.rodar_uma_vez()
    assert (await ver(novo))["situacao"] == "feita"


async def test_link_do_contrato_espera_o_video_que_saiu_agora(fila):
    """Sousa & Costa, 26/12: vídeo e link vencidos juntos na fila saíam com 1 s de diferença."""
    pool, _b, por, ver = fila
    executor, pedidos = _executor(pool, _ok)
    video = await por("enviar_mensagem", {"url_arquivo": "https://x/video.mp4"}, "-60 seconds")
    link = await por("enviar_mensagem", {"texto": "assista o vídeo acima", "depois_de": (await ver(video))["chave_unica"]}, "-59 seconds")
    await executor.rodar_uma_vez()
    assert (await ver(video))["situacao"] == "feita" and (await ver(link))["situacao"] == "pendente"
    assert 25 < await pool.fetchval("select extract(epoch from proxima_em - now())::float8 from agentesia_acoes where id = $1", link) <= 35
    saidas = len(pedidos)
    from app import acoes
    await pool.execute("update agentesia_acoes set proxima_em = now() where id = $1", link)
    folga, acoes.FOLGA_DO_VIDEO_S = acoes.FOLGA_DO_VIDEO_S, 0
    try:
        await executor.rodar_uma_vez()
    finally:
        acoes.FOLGA_DO_VIDEO_S = folga
    assert (await ver(link))["situacao"] == "feita" and len(pedidos) > saidas
