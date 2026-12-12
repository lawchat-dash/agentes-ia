from datetime import datetime, timezone

from app.gestao import rotas_equipe_ia as r

T = datetime(2026, 12, 10, tzinfo=timezone.utc)


def _l(**k):
    base = {"id": "x", "nome": "Ana", "criado_em": T, "equipe_em": None, "fase_na_entrada": None, "card_equipe": False,
            "link_contrato": False, "pediu_docs": False, "assinado": False, "fase_card": "sdr", "contrato_com_ajuda": False}
    return {**base, **k}


def test_montar_equipe_ia():
    linhas = [_l(), _l(equipe_em=T, fase_na_entrada="sdr", link_contrato=True, contrato_com_ajuda=True),
              _l(equipe_em=T, fase_na_entrada="closer"), _l(assinado=True),
              _l(equipe_em=T, fase_na_entrada="assinado", assinado=True)]
    d = r.montar(linhas, 30)
    assert d["leads_ia"] == 5 and d["equipe_entrou"] == 3 and d["equipe_entrou_pct"] == 60.0
    assert d["contratos_com_ajuda_da_ia"] == 1 and d["contratos_so_ia"] == 2
    assert {e["etapa"] for e in d["equipe_por_etapa"]} == {"SDR (triagem)", "Closer (proposta)", "Assinado"}
    assert d["leads_para_conferir"][0]["sinais"] == ["link de contrato enviado pela equipe"]
    assert d["a_conferir"] == 1 and d["contratos_ia_mais_equipe"] == 0
    linhas[1]["conferido"] = True
    assert r.montar(linhas, 30)["contratos_ia_mais_equipe"] == 1


def test_card_em_contrato_conta_sem_conferencia():
    # (12/12: card em "contratos" sem link da ZapSign não conta mais; em assinatura conta direto)
    linhas = [_l(equipe_em=T, fase_na_entrada="sdr", fase_card="assinatura", card_equipe_contrato=True, contrato_com_ajuda=True)]
    d = r.montar(linhas, 30)
    assert d["contratos_ia_mais_equipe"] == 1 and d["a_conferir"] == 0
    assert d["leads_para_conferir"][0]["pelo_card"] is True
    linhas[0]["conferido"] = False
    assert r.montar(linhas, 30)["contratos_ia_mais_equipe"] == 0


def test_interrupcao_da_ia():
    linhas = [_l(equipe_em=T, fase_na_entrada="sdr", antes_autor="ia", minutos_ate_equipe=4.0),
              _l(equipe_em=T, fase_na_entrada="closer", antes_autor="lead", minutos_ate_equipe=2.0, fase_card="assinado", card_equipe_contrato=True)]
    i = r.montar(linhas, 30)["interrupcao"]
    assert i["interrompeu"]["leads"] == 1 and i["interrompeu"]["ate_5_min"] == 1 and i["interrompeu"]["contratos"] == 0
    assert i["ajudou"]["contratos"] == 1 and i["interrompeu_por_etapa"] == [{"etapa": "SDR (triagem)", "leads": 1}]


# ------------------------------------------------------------------ "não tem direito" (dono, 12/12)
import os as _os  # noqa: E402
import uuid as _uuid  # noqa: E402

import pytest as _pytest  # noqa: E402

_URL = _os.environ.get("AGENTESIA_TESTE_PG_URL")


@_pytest.mark.skipif(not _URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_sem_direito_desqualifica_o_lead_e_nao_conta():
    from app.banco.postgres import RepositorioPostgres
    from app.gestao import rotas_equipe_ia as eq

    repo = await RepositorioPostgres.conectar(_URL, max_conexoes=1)
    pool = repo._pool
    try:
        esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Sem direito') returning id")
        canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                    esc, "5511" + str(_uuid.uuid4().int)[:9])
        agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome) values ($1, $2, 'A') returning id", esc, canal)
        contratos = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem, principal) values ($1, 'contratos', 0, true) returning id", agente)
        desq = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, 'desqualificado', 1) returning id", agente)
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, telefone_normalizado) values ($1, $2) returning id",
                                      esc, "5511" + str(_uuid.uuid4().int)[:9])
        lead = await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa) "
                                   "values ($1, $2, $3, $4, $5) returning id", esc, contato, canal, agente, contratos)
        info = {"id": lead, "id_escritorio": esc}
        assert await eq._desqualificar(pool, info) is True
        assert await pool.fetchval("select id_etapa from agentesia_leads where id = $1", lead) == desq
        assert await pool.fetchval("select origem from agentesia_lead_etapas where id_lead = $1 order by criado_em desc limit 1",
                                   lead) == "equipe_conferencia"
        assert await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'etapa_trocada'", lead) == 1
        assert await eq._desqualificar(pool, info) is False          # já estava: nada de novo
    finally:
        await repo.fechar()


def test_card_em_contrato_sem_link_da_zapsign_nao_entra():
    """12/12 (dono): card na coluna Contrato sem link da ZapSign não entra em "Contratos da equipe"; entra quando muda."""
    from datetime import datetime, timezone
    from app.gestao.rotas_equipe_ia import montar
    agora = datetime.now(timezone.utc)

    def lead(i, fase, link, **extra):
        return {"id": f"l{i}", "nome": f"L{i}", "criado_em": agora, "equipe_em": agora, "fase_na_entrada": "contratos",
                "card_equipe": True, "card_equipe_contrato": True, "link_contrato": link, "pediu_docs": False,
                "assinado": False, "conversa_assinou": False, "fase_card": fase, "conferido": None, "sem_direito": False,
                "contrato_com_ajuda": True, "link_zapsign": link, "antes_autor": "lead", "minutos_ate_equipe": 3, **extra}
    r = montar([lead(1, "contratos", False), lead(2, "contratos", True), lead(3, "assinatura", False),
                lead(4, "assinado", False)], 30)
    ids = {x["id"] for x in r["leads_para_conferir"]}
    assert "l1" not in ids and {"l2", "l3", "l4"} <= ids
    assert r["contratos_ia_mais_equipe"] == 3 and r["a_conferir"] == 0
