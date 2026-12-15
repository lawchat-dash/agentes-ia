"""15/12 (dono): GPT-6 Luna é o padrão de todo agente novo; o Período de Graça fica no GPT-6.2 Sol."""
from app.gestao import produtos, rotas


def test_luna_e_o_padrao_dos_agentes_novos():
    assert rotas.MODELO_PADRAO == "gpt-6-luna"
    assert [m["id"] for m in rotas.MODELOS if m.get("padrao")] == ["gpt-6-luna"]
    assert rotas.NovoAgente(nome="Ana", id_canal="x").modelo == "gpt-6-luna"
    assert produtos.Ativar.model_fields["modelo"].default == "gpt-6-luna"


def test_periodo_de_graca_no_sol_quando_o_agente_esta_no_luna():
    assert produtos.modelo_da_etapa("periododegraca", "gpt-6-luna") == "gpt-6.2-sol"
    assert produtos.modelo_da_etapa("sdr", "gpt-6-luna") == "gpt-6-luna"
    assert produtos.modelo_da_etapa("periododegraca", "gpt-4.1-mini") == "gpt-4.1-mini"
