"""15/12 (dono): GPT-6 Luna é o padrão de todo agente novo; 21/12: o Período de Graça também (nada mais no Sol)."""
from app.gestao import produtos, rotas


def test_luna_e_o_padrao_dos_agentes_novos():
    assert rotas.MODELO_PADRAO == "gpt-6-luna"
    assert [m["id"] for m in rotas.MODELOS if m.get("padrao")] == ["gpt-6-luna"]
    assert rotas.NovoAgente(nome="Ana", id_canal="x").modelo == "gpt-6-luna"
    assert produtos.Ativar.model_fields["modelo"].default == "gpt-6-luna"


def test_periodo_de_graca_no_sol_quando_o_agente_esta_no_luna():
    assert produtos.modelo_da_etapa("periododegraca", "gpt-6-luna") == "gpt-6-luna"
    assert produtos.modelo_da_etapa("periododegraca", "gpt-6.2-sol") == "gpt-6-luna"
    assert produtos.modelo_da_etapa("sdr", "gpt-6-luna") == "gpt-6-luna"
    assert produtos.modelo_da_etapa("periododegraca", "gpt-4.1-mini") == "gpt-4.1-mini"


def test_nada_no_codigo_escolhe_o_sol_sozinho():
    """21/12 (dono): "tudo que utilizar o Sol muda para o Luna". O nome só pode ficar na tabela de preços e na conversão."""
    from pathlib import Path

    from app import conferencia_desq, supervisor
    assert conferencia_desq.modelo() == supervisor.modelo() == "gpt-6-luna"
    raiz = Path(__file__).resolve().parents[1] / "app"
    com_sol = {str(a.relative_to(raiz)).replace("\\", "/") for a in raiz.rglob("*.py") if "gpt-6.2-sol" in a.read_text(encoding="utf-8")}
    assert com_sol == {"modelo.py", "gestao/produtos.py"}
