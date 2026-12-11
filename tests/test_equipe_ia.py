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
    linhas = [_l(equipe_em=T, fase_na_entrada="sdr", fase_card="contratos", card_equipe_contrato=True, contrato_com_ajuda=True)]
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
