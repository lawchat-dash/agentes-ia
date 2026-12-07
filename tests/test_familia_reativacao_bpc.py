"""Família reativacao_bpc (produto BPC Suspenso, 01/12/2026): quem recebia o BPC e foi cortado é o caso do produto e
nunca cai nas regras do BPC novo ("recebe BPC" desqualifica, travas de renda). Só advogado no caso e BPC que voltou
inteiro desqualificam."""
from app.cerebro import catalogo


def _cfg(slug):
    return {"catalogo": {"slug": slug}}


def test_bpc_suspenso_tem_familia_propria_e_nao_e_bpc_novo():
    assert catalogo.familia_do_produto(_cfg("bpc-suspenso-v2")) == "reativacao_bpc"
    assert not catalogo.e_bpc("reativacao_bpc")
    assert catalogo.familia_do_produto(_cfg("bpc-loas-geral-v2")) == "bpc_geral"


def test_so_advogado_e_bpc_que_voltou_inteiro_desqualificam():
    cfg = _cfg("bpc-suspenso-v2")
    assert set(catalogo.motivos_de_desqualificar(cfg)) == {"tem_advogado_no_caso", "situacao_bpc"}
    assert catalogo.motivo_vale(cfg, "situacao_bpc", "voltou_integral", {})
    assert not catalogo.motivo_vale(cfg, "situacao_bpc", "cortado", {})
    assert not catalogo.motivo_vale(cfg, "situacao_bpc", "voltou_parcial", {})
    assert not catalogo.motivo_vale(cfg, "recebe_beneficio", "bpc", {})
    assert not catalogo.motivo_vale(cfg, "tem_advogado_no_caso", "sim", {"quer_trocar_advogado": "sim"})
    # o BPC novo continua desqualificando quem recebe o BPC hoje
    assert catalogo.motivo_vale(_cfg("bpc-loas-geral-v2"), "recebe_beneficio", "bpc", {})


def test_fatos_da_reativacao_entram_no_extrator_sem_recebe_beneficio():
    fatos = catalogo.FATOS_DA_FAMILIA["reativacao_bpc"]
    assert {"situacao_bpc", "motivo_corte", "corte_quando", "tem_advogado_no_caso", "pessoas_na_casa"} <= set(fatos)
    assert "recebe_beneficio" not in fatos
    assert catalogo._validar_pela_regra(catalogo.FATOS_REATIVACAO["situacao_bpc"], "Cortado") == "cortado"
    assert catalogo._validar_pela_regra(catalogo.FATOS_REATIVACAO["situacao_bpc"], "talvez") is None


def test_regra_e_vocabulario_da_familia():
    assert "reativacao_bpc" in catalogo.REGRAS_DA_FAMILIA
    assert "recebia o BPC" in catalogo.REGRAS_DA_FAMILIA["reativacao_bpc"]
    assert "pente fino" in catalogo.vocabulario_transcricao("reativacao_bpc")


def test_travas_de_renda_do_turno_valem_na_reativacao():
    """100 cenários (06/12): a Rota B do BPC Suspenso (pedido novo) ficava sem a conta de renda por pessoa do motor."""
    from types import SimpleNamespace
    from app.cerebro import turno

    assert turno._e_bpc("reativacao_bpc") and turno._e_bpc("bpc_geral") and not turno._e_bpc("auxilio_acidente")
    produto = SimpleNamespace(config=_cfg("bpc-suspenso-v2"))
    assert turno._renda_por_pessoa_bpc(produto, {"renda_total_reais": 1518, "pessoas_na_casa": 3, "situacao_bpc": "nunca_recebeu"}) == 506.0


def test_renda_da_reativacao_so_na_rota_b():
    """Rodada 2 (06/12): na Rota A (cortado) não há conta de renda; na Rota B (nunca recebeu ou negado), há."""
    from types import SimpleNamespace
    from app.cerebro import turno

    produto = SimpleNamespace(config=_cfg("bpc-suspenso-v2"))
    renda = {"renda_total_reais": 1518, "pessoas_na_casa": 3}
    assert turno._renda_por_pessoa_bpc(produto, {**renda, "situacao_bpc": "cortado"}) is None
    assert turno._renda_por_pessoa_bpc(produto, renda) is None
    assert turno._renda_por_pessoa_bpc(produto, {**renda, "situacao_bpc": "negado"}) == 506.0
    assert "meses parados já foram pagos" in catalogo.GUIA_DA_REATIVACAO["situacao_bpc"]
