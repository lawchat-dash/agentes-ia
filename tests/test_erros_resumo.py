"""Resumo da tela de Erros (dono, 11/12): por tipo com tendência, por dia separado por impacto, incidentes (hora com
5+ erros de verdade) e "resolver todos deste tipo". Só a equipe LawChat; registro ('info') não entra.

Só roda com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py).
"""

import os
import uuid

import pytest

from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")


@pg
async def test_resumo_e_resolver_por_tipo(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    marca = uuid.uuid4().hex[:6]
    esc = str(await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"Resumo {marca}"))
    ev = """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, criado_em)
            values ($1::uuid, $2, $3, 'lawchat', 'x', now() - $4::text::interval)"""
    for _ in range(6):                                   # incidente: 6 erros críticos na mesma hora
        await pool.execute(ev, esc, "erro_no_turno", "critico", "1 minute")
    await pool.execute(ev, esc, "fato_sem_prova", "aviso", "2 minutes")
    await pool.execute(ev, esc, "trava_duas_perguntas", "aviso", "2 minutes")
    await pool.execute(ev, esc, "trava_duas_perguntas", "aviso", "8 days")      # semana anterior (tendência)
    await pool.execute(ev, esc, "sinal_analise_humana", "aviso", "3 minutes")
    await pool.execute(ev, esc, "etapa_trocada", "info", "3 minutes")             # registro: não entra

    await _entrar(cliente, email_admin, "senha-admin-123")
    h = {"x-escritorio": esc}
    r = await cliente.get("/api/eventos/resumo", params={"dias": 7}, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    tipos = {t["tipo"]: t for t in d["tipos"]}
    assert "etapa_trocada" not in tipos
    assert tipos["erro_no_turno"]["impacto"] == "acao" and tipos["erro_no_turno"]["n"] == 6
    assert tipos["erro_no_turno"]["gravidade"] == "critico"
    assert tipos["fato_sem_prova"]["impacto"] == "motor" and tipos["trava_duas_perguntas"]["impacto"] == "motor"
    assert tipos["trava_duas_perguntas"]["n"] == 1 and tipos["trava_duas_perguntas"]["n_anterior"] == 1
    assert tipos["sinal_analise_humana"]["impacto"] == "equipe"
    assert len(d["por_dia"]) == 7 and sum(x["acao"] for x in d["por_dia"]) == 6
    assert len(d["incidentes"]) == 1 and d["incidentes"][0]["n"] == 6 and d["incidentes"][0]["abertos"] == 6

    r = await cliente.post("/api/eventos/resolver-tipo", json={"tipo": "erro_no_turno"}, headers=h)
    assert r.status_code == 200 and r.json()["resolvidos"] == 6
    d = (await cliente.get("/api/eventos/resumo", headers=h)).json()
    assert next(t for t in d["tipos"] if t["tipo"] == "erro_no_turno")["abertos"] == 0
    assert next(t for t in d["tipos"] if t["tipo"] == "fato_sem_prova")["abertos"] == 1     # outro tipo não mexe
    assert (await cliente.post("/api/eventos/resolver-tipo", json={"tipo": "x; drop"}, headers=h)).status_code == 400
