"""Três ajustes da revisão de 18/12 (dono):

- ficha do caso: "Falta descobrir" preenchido com a lista da etapa (a do Ao vivo) mesmo com o portão de fatos desligado;
- aba Follow-up do Ao vivo no cache curto (um cálculo para pedidos seguidos);
- Placar › Quem não respondeu: nunca respondeu, parou de responder, seguiu e ainda no prazo.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.gestao import cache_curto, placar_base, rotas_ao_vivo, rotas_sem_resposta
from app.pipeline import Atendimento
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")
AUXILIO = {"catalogo": {"slug": "auxilio-acidente-v2", "portao_de_fatos": False}}


def _ficha(etapa: str, fatos: dict, motivo: str, obrigatorios=None) -> str:
    saida = SimpleNamespace(etapa_depois=etapa, etapa_antes=etapa, faltam=[], fatos_depois=fatos, motivo_estado=motivo,
                            eventos=[], ficha=None)
    entrada = SimpleNamespace(produto=SimpleNamespace(config=AUXILIO, nome="Auxílio-Acidente"), historico=[],
                              fatos_sistema={"nome": "Carla", "telefone": "5531999990000"}, obrigatorios_contrato=obrigatorios)
    Atendimento._por_ficha(Atendimento.__new__(Atendimento), SimpleNamespace(produto="catalogo"), entrada, saida)
    return saida.ficha


def test_ficha_diz_o_que_falta_com_o_portao_desligado():
    ficha = _ficha("sdr", {"sequela": "sim", "acidente_ano": 2021}, "sinal:analise_humana")
    assert "❓ Falta descobrir: como foi o acidente, vínculo de trabalho na época, se já tem advogado" in ficha


def test_ficha_do_contrato_pede_so_os_campos_que_faltam_e_nao_mostra_dado():
    ficha = _ficha("contratos", {"nome_completo": "Carla Souza Lima", "cpf": "529.982.247-25", "cep": "01001-000",
                                 "endereco": "Praça da Sé", "numero_casa": "10", "bairro": "Sé", "cidade": "São Paulo"}, "pediu_humano")
    assert "❓ Falta descobrir: estado" in ficha and "Praça da Sé" not in ficha and "529.982" not in ficha


@pytest.mark.parametrize("motivo", ["sinal:cliente_antigo", "sinal:outro_beneficio", "analise_manual:contato_interno",
                                    "sinal:atendimento_presencial,cliente_antigo"])
def test_ficha_de_quem_ja_e_cliente_ou_de_outro_beneficio_nao_lista_o_que_falta(motivo):
    assert "Falta descobrir" not in _ficha("sdr", {}, motivo)


def test_resumo_conta_so_quem_passou_das_24h():
    def linha(esc, etapa, grupo, n, **k):
        return {"id_escritorio": esc, "escritorio": f"Esc {esc}", "etapa": etapa, "grupo": grupo, "n": n, "concluidos": 0,
                "etiquetados": 0, "com_toque": 0, "voltaram": 0, **k}
    r = rotas_sem_resposta.resumir([
        linha("a", "sdr", "nunca", 3, concluidos=2, etiquetados=1, com_toque=3), linha("a", "closer", "parou", 1, com_toque=1, voltaram=1),
        linha("a", "sdr", "seguiu", 4, concluidos=1), linha("a", "sdr", "no_prazo", 50), linha("b", "sdr", "seguiu", 2)])
    assert (r["leads"], r["no_prazo"], r["nao_responderam"], r["pct"]) == (10, 50, 4, 40.0)
    assert (r["nunca_pct"], r["parou_pct"], r["concluidos"], r["etiquetados"]) == (30.0, 10.0, 2, 1)
    assert (r["com_toque"], r["voltaram"], r["voltaram_pct"]) == (4, 1, 25.0)
    assert [(f["fase"], f["n"], f["pct"]) for f in r["por_fase"]] == [("sdr", 3, 75.0), ("closer", 1, 25.0)]
    assert [(e["id"], e["pct"]) for e in r["escritorios"]] == [("a", 50.0), ("b", 0.0)]
    assert rotas_sem_resposta.resumir([])["pct"] is None
    # 1 de 1 (100%) não passa na frente de quem tem base para comparar
    r = rotas_sem_resposta.resumir([linha("p", "sdr", "nunca", 1), linha("g", "sdr", "nunca", 4), linha("g", "sdr", "seguiu", 8)])
    assert [e["id"] for e in r["escritorios"]] == ["g", "p"]


async def _escritorio(pool):
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"Sem resposta {uuid.uuid4().hex[:6]}")
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9])
    agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome) values ($1, $2, 'Ana') returning id", esc, canal)
    etapas = {c: await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, $2, $3) returning id", agente, c, i)
              for i, c in enumerate(("sdr", "closer", "desqualificado"))}

    async def lead(falas, etapa="sdr", origem="{}"):
        """falas: [(autor, horas atrás)] em ordem."""
        agora = datetime.now(timezone.utc)
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, 'Maria', $2) returning id",
                                      esc, "55119" + str(uuid.uuid4().int)[:8])
        id_lead = await pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, criado_em, origem)
               values ($1, $2, $3, $4, $5, $6, $7::jsonb) returning id""",
            esc, contato, canal, agente, etapas[etapa], agora - timedelta(hours=falas[0][1]), origem)
        for autor, horas in falas:
            await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) values ($1, $2, $3, 'texto', 'oi', $4)",
                               esc, id_lead, autor, agora - timedelta(hours=horas))
        await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao) values ($1, $2, 'producao', 'respondido')", esc, id_lead)
        return id_lead
    return esc, agente, lead


@pg
async def test_rota_separa_os_grupos_e_e_so_da_lawchat(ambiente, monkeypatch):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_sem_resposta.api)
    pool = banco._pool
    esc, agente, lead = await _escritorio(pool)
    url, filtros = "/api/admin/sem-resposta", {"periodo": "7d", "escritorio": str(esc)}
    assert (await cliente.get(url, params=filtros)).status_code == 401

    nunca = await lead([("lead", 50), ("ia", 49.9), ("automacao", 40)])
    await lead([("lead", 50), ("ia", 49.9), ("lead", 49), ("ia", 48)], "closer")                 # parou de responder
    await lead([("lead", 50), ("ia", 49.9), ("lead", 49), ("ia", 48)], "desqualificado")         # encerrado: seguiu
    await lead([("lead", 50), ("ia", 49.9), ("lead", 49), ("ia", 48.5), ("humano", 48)])         # equipe falou por último
    await lead([("lead", 50), ("ia", 49.9), ("lead", 3), ("ia", 2)])                             # conversa de hoje
    await lead([("lead", 5), ("ia", 4.9)])                                                       # ainda no prazo
    await lead([("lead", 50), ("ia", 49.9)], origem='{"importado_de": "n8n"}')                   # importado: fora
    await pool.execute("insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, enviado_em) "
                       "values ($1, $2, $3, 0, now() - interval '49 hours', now() - interval '40 hours', 'enviado', now() - interval '40 hours')", esc, nunca, agente)
    await pool.execute("insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe) "
                       "values ($1, $2, 'lead_concluido', 'info', 'lawchat', 'x', '{\"motivo\": \"sem_interacao\"}')", esc, nunca)
    await _entrar(cliente, email_admin, "senha-admin-123")
    monkeypatch.setattr(placar_base, "_BASE", await placar_base.BasePlacar().carregar(pool))     # 20/12: sai da base do Placar
    r = await cliente.get(url, params=filtros)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["leads"], d["no_prazo"], d["nunca"], d["parou"], d["pct"]) == (5, 1, 1, 1, 40.0)
    assert (d["concluidos"], d["com_toque"], d["voltaram"]) == (1, 1, 0)
    assert {f["fase"]: f["n"] for f in d["por_fase"]} == {"sdr": 1, "closer": 1}
    assert (await cliente.get(url, params={**filtros, "periodo": "xx"})).status_code == 400


@pg
async def test_aba_followup_usa_o_cache_por_escritorio(ambiente, monkeypatch):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(rotas_ao_vivo.api)
    esc, _agente, _lead = await _escritorio(banco._pool)
    outro, _a, _l = await _escritorio(banco._pool)
    await _entrar(cliente, email_admin, "senha-admin-123")
    monkeypatch.setattr(cache_curto, "LIGADO", True)
    rotas_ao_vivo._CACHE_LISTA.limpar()
    feitos, original = [], rotas_ao_vivo._followup

    async def contar(pool, escritorio):
        feitos.append(escritorio)
        return await original(pool, escritorio)
    monkeypatch.setattr(rotas_ao_vivo, "_followup", contar)
    for e in (esc, esc, outro, esc):
        assert (await cliente.get("/api/ao-vivo/followup", headers={"x-escritorio": str(e)})).status_code == 200
    assert feitos == [str(esc), str(outro)]
    # a lista do Ao vivo tem a própria chave: não devolve a do Follow-up
    assert "horas" in (await cliente.get("/api/ao-vivo", headers={"x-escritorio": str(esc)})).json()
    rotas_ao_vivo._CACHE_LISTA.limpar()
