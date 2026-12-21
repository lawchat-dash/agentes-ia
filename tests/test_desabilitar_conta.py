"""Desabilitar conta (dono, 21/12): cliente cancelado. Tudo para, e o que ele fechou com a gente continua nas métricas."""
from __future__ import annotations

import json
import re
import uuid

from app.gestao import desabilitar_conta, rotas_conta
from app.gestao import rotas_placar as pl
from app.gestao import rotas_placar_escritorios as ple
from tests.test_execucoes import _semear
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

async def _metricas(pool, esc):
    """Todos os números do Placar do escritório, sem o que muda com o relógio."""
    r = await pl.calcular_placar(pool, "7d", esc)
    return json.loads(json.dumps(r["kpis"], default=str, sort_keys=True)), r["funil"]


async def test_desabilitar_para_tudo_e_mantem_as_metricas(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    app = cliente._transport.app
    app.include_router(rotas_conta.api)
    app.include_router(pl.api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Conta Cancelada", f"Maria {uuid.uuid4().hex[:6]}", f"55319{uuid.uuid4().int % 10**8:08d}")
    esc, h = a["escritorio"], {"x-escritorio": a["escritorio"]}
    await pool.execute("update agentesia_agentes set situacao = 'ativo', modo = 'producao' where id = $1::uuid", a["agente"])
    parado = await pool.fetchval(
        "insert into agentesia_agentes (id_escritorio, nome, produto, config, situacao) values ($1::uuid, 'Já parado', 'catalogo', '{}', 'pausado') returning id", esc)
    await pool.execute(
        """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao)
           values ($1::uuid, $2::uuid, $3::uuid, 0, now(), now() + interval '1 day', 'pendente')""", esc, a["lead"], a["agente"])
    await pool.execute(
        "insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados) values ($1::uuid, $2::uuid, 'nota', $3, '{}')",
        esc, a["lead"], f"teste:{uuid.uuid4()}")
    await pool.execute(
        """insert into agentesia_contratos (id_escritorio, id_lead, provedor, situacao, id_documento_externo, gerado_em, assinado_em, versao, dados, dados_hash)
           values ($1::uuid, $2::uuid, 'zapsign', 'assinado', $3, now() - interval '2 hours', now() - interval '1 hour', 1, '{}'::jsonb, 'h')""",
        esc, a["lead"], f"doc-{uuid.uuid4()}")
    antes = await _metricas(pool, esc)
    assert "1" in json.dumps(antes[0].get("leads") or antes[0])
    fechou = next(e for e in (await ple.calcular(pool))["escritorios"] if e["id"] == esc)
    assert fechou["periodos"]["7d"]["assinados"] == 1

    r = await cliente.post(f"/api/admin/escritorios/{esc}/desabilitar", json={"motivo": "cancelou"})
    assert r.status_code == 200, r.text
    assert (r.json()["agentes"], r.json()["followups"], r.json()["pix_automatico_ativo"]) == (1, 1, False) and r.json()["acoes"] >= 1

    # Parou tudo.
    assert await pool.fetchval("select situacao from agentesia_escritorios where id = $1::uuid", esc) == "encerrado"
    assert await pool.fetchval("select count(*) from agentesia_agentes where id_escritorio = $1::uuid and situacao = 'ativo'", esc) == 0
    assert await pool.fetchval("select count(*) from agentesia_followups where id_escritorio = $1::uuid and situacao = 'pendente'", esc) == 0
    assert await pool.fetchval("select count(*) from agentesia_acoes where id_escritorio = $1::uuid and situacao = 'pendente'", esc) == 0
    assert await desabilitar_conta.conta_encerrada(pool, esc) is True
    assert (await cliente.post(f"/api/admin/escritorios/{esc}/desabilitar", json={})).status_code == 409

    # As métricas são as mesmas, e a conta segue no Placar por escritório, marcada.
    assert await _metricas(pool, esc) == antes
    linha = next(e for e in (await ple.calcular(pool))["escritorios"] if e["id"] == esc)
    assert linha["desabilitada"] is True and linha["periodos"]["7d"]["assinados"] == 1 and linha["periodos"]["7d"]["leads"] == fechou["periodos"]["7d"]["leads"]
    conta = next(c for c in (await cliente.get("/api/admin/escritorios")).json() if c["id"] == esc)
    assert conta["situacao"] == "encerrado" and conta["desabilitada"]["motivo"] == "cancelou" and "agentes" not in conta["desabilitada"]

    # Reabilitar liga só o agente que estava ligado; a fila cancelada não volta.
    r = await cliente.post(f"/api/admin/escritorios/{esc}/reabilitar", json={})
    assert r.status_code == 200 and r.json()["agentes"] == 1
    assert await desabilitar_conta.conta_encerrada(pool, esc) is False
    assert await pool.fetchval("select situacao from agentesia_agentes where id = $1", parado) == "pausado"
    assert await pool.fetchval("select count(*) from agentesia_followups where id_escritorio = $1::uuid and situacao = 'pendente'", esc) == 0
    assert (await cliente.post(f"/api/admin/escritorios/{esc}/reabilitar", json={})).status_code == 409


async def test_cliente_com_a_sessao_aberta_perde_o_acesso(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    cliente._transport.app.include_router(rotas_conta.api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    email = f"gestor-{uuid.uuid4().hex[:6]}@escritorio.com"
    criado = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Conta Sessão", "id_conta_helena": str(uuid.uuid4()), "email_gestor": email, "nome_gestor": "Dra. Silva"})).json()
    senha = criado["senha_provisoria"]
    esc = criado["escritorio"]["id"]
    await _entrar(cliente, email, senha)
    assert (await cliente.get("/api/eu")).status_code == 200
    # Gestor não desabilita a própria conta.
    assert (await cliente.post(f"/api/admin/escritorios/{esc}/desabilitar", json={})).status_code == 403
    feito = await desabilitar_conta.desabilitar(pool, esc, id_usuario=None, nome_usuario="Teste", motivo="")
    assert feito is not None
    cliente._transport.app.state.gestao._usuarios.clear()
    r = await cliente.get("/api/eu")
    assert r.status_code == 401 and "cancelada" in r.json()["detail"]


async def test_webhook_da_conta_encerrada_e_ignorado_sem_gravar():
    class Pool:
        def __init__(self, valor): self.valor, self.vezes = valor, 0

        async def fetchval(self, *_a):
            self.vezes += 1
            if isinstance(self.valor, Exception):
                raise self.valor
            return self.valor
    desabilitar_conta.esquecer()
    p = Pool(True)
    assert await desabilitar_conta.conta_encerrada(p, "ABC") and await desabilitar_conta.conta_encerrada(p, "abc") and p.vezes == 1
    desabilitar_conta.esquecer()
    assert await desabilitar_conta.conta_encerrada(Pool(RuntimeError("banco")), "x") is False       # falha não perde mensagem
    desabilitar_conta.esquecer()


def test_todo_webhook_e_toda_tarefa_conferem_a_conta():
    from pathlib import Path
    app = Path(__file__).resolve().parents[1] / "app"
    main = (app / "main.py").read_text(encoding="utf-8")
    for rota in ('"/webhook/helena/{id_escritorio}"', '"/webhook/helena/{id_escritorio}/ia"', '"/webhook/zapsign/{id_escritorio}"'):
        corpo = main[main.index(f"@app.post({rota})"):]
        assert "conta_encerrada" in corpo[:re.search(r"\n@app\.", corpo[5:]).start()], rota
    assert "conta_encerrada" in (app / "inlead.py").read_text(encoding="utf-8")
    for nome in ("analista/banco.py", "resumo_conversa/banco.py", "aviso_contrato_fechado.py", "gestao/reconciliar_crm.py",
                 "cobranca/asaas.py", "contrato/servico.py", "gestao/relatorio_diario.py", "gestao/acesso_senha.py"):
        assert re.search(r"situacao = 'ativo'", (app / nome).read_text(encoding="utf-8")), nome
