from app.gestao import rotas_interacao as ri


def test_montar_interacao():
    atual = {"leads": 100, "r1": 73, "r2": 63, "r3": 55, "r4": 50, "fu_leads": 40, "fu_voltaram": 22}
    antes = {"leads": 50, "r1": 30, "r2": 25, "r3": 20, "r4": 18}
    d = ri.montar(atual, antes)
    assert [e["pct"] for e in d["etapas"]] == [73.0, 63.0, 55.0, 50.0]
    assert d["etapas"][0]["pct_anterior"] == 60.0
    assert d["parou_na_abertura"] == 27 and d["parou_na_abertura_pct"] == 27.0
    assert d["followup"] == {"leads": 40, "voltaram": 22, "pct": 55.0}


def test_montar_sem_leads():
    d = ri.montar({})
    assert d["leads"] == 0 and d["etapas"][0]["pct"] is None and d["followup"]["pct"] is None


def test_lead_importado_de_fluxo_antigo_fica_fora():
    # 11/12 (Gasparotto): os 47 leads trazidos do n8n davam 0% de resposta e 100% parados na abertura
    assert "importado_de" in ri._sql("")
