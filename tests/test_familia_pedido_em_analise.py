"""Família pedido_em_analise (produto Pedido em Análise, 12/12/2026): o lead já pediu QUALQUER benefício e o pedido está
parado no INSS. Nada do "previdenciário" (aposentado, sequela, vínculo) desqualifica aqui; só o advogado neste pedido."""
from app.cerebro import catalogo, turno


def _cfg(slug="pedido-em-analise-v2"):
    return {"catalogo": {"slug": slug}}


def test_tem_familia_propria():
    assert catalogo.familia_do_produto(_cfg()) == "pedido_em_analise"
    assert catalogo.familia_do_produto(_cfg("pedido-em-analise")) == "pedido_em_analise"
    assert not catalogo.e_bpc("pedido_em_analise")


def test_so_advogado_no_pedido_desqualifica():
    cfg = _cfg()
    assert set(catalogo.motivos_de_desqualificar(cfg)) == {"tem_advogado_no_caso"}
    assert catalogo.motivo_vale(cfg, "tem_advogado_no_caso", "sim", {})
    assert not catalogo.motivo_vale(cfg, "aposentado", "sim", {})
    assert not catalogo.motivo_vale(cfg, "sequela", "nao", {})
    assert not catalogo.motivo_vale(cfg, "recebe_beneficio", "aposentadoria", {})
    assert catalogo.FATOS_DA_FAMILIA["pedido_em_analise"] == ("tem_advogado_no_caso",)


def test_nenhum_beneficio_e_outro_beneficio():
    for fala in ("quero a aposentadoria", "queria saber do auxilio doenca", "quero o bpc", "preciso da pensao por morte"):
        assert not turno._pede_outro_beneficio([fala], "pedido_em_analise")


def test_regra_vocabulario_e_etiqueta():
    regra = catalogo.REGRAS_DA_FAMILIA["pedido_em_analise"]
    assert "dentro do prazo também segue" in regra and "não a aprovar" in regra
    assert "em análise" in catalogo.vocabulario_transcricao("pedido_em_analise")
    from app.automacoes import etiqueta_do_agente
    assert etiqueta_do_agente("Ana", _cfg()) == "⏳ Ana · Pedido em Análise"


def test_guia_do_assinante():
    assert "quem pediu o benefício" in catalogo.GUIA_DO_ASSINANTE["pedido_em_analise"]


def test_nao_deu_entrada_vai_para_a_equipe():
    regra = catalogo.REGRAS_DA_FAMILIA["pedido_em_analise"]
    assert "ainda não deu entrada" in regra
    assert "analise_humana" in regra
