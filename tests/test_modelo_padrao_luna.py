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
    assert produtos.modelo_da_etapa("periododegraca", "gpt-4.1-mini") == "gpt-6-luna"


def test_nada_no_codigo_escolhe_o_sol_sozinho():
    """21/12 (dono): "tudo que utilizar o Sol muda para o Luna". O nome só pode ficar na tabela de preços e na conversão."""
    from pathlib import Path

    from app import conferencia_desq, supervisor
    assert conferencia_desq.modelo() == supervisor.modelo() == "gpt-6-luna"
    raiz = Path(__file__).resolve().parents[1] / "app"
    com_sol = {str(a.relative_to(raiz)).replace("\\", "/") for a in raiz.rglob("*.py") if "gpt-6.2-sol" in a.read_text(encoding="utf-8")}
    assert com_sol == {"modelo.py"}


def test_nenhum_ponto_do_codigo_escolhe_outro_modelo():
    """21/12 (dono): "todas as funções de IA vão usar o Luna". Ficam só o que ele não faz: transcrição de áudio e embedding."""
    import re
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1] / "app"
    pode = {"modelo.py", "gestao/rotas.py", "avaliacao/executar.py", "gestao/ativacao.py"}      # preços; aceitos ao salvar; nome do provedor
    fora = []
    for a in raiz.rglob("*.py"):
        nome = str(a.relative_to(raiz)).replace("\\", "/")
        for n, linha in enumerate(a.read_text(encoding="utf-8").splitlines(), 1):
            codigo = linha.split("#")[0]
            if nome not in pode and re.search(r"[\"'](?:gpt-4(?!o-mini-transcribe)[\w.\-]*\d[\w.\-]*|gpt-4o(?!-mini-transcribe)[\w\-]*|gpt-6\.[\w.\-]+|claude-\w[\w\-]*)[\"']", codigo):
                fora.append(f"{nome}:{n}: {linha.strip()[:100]}")
    assert not fora, fora


async def test_a_porta_unica_troca_qualquer_modelo_pelo_luna():
    from app.modelo import MAX_TOKENS_OPENAI, ModeloPorNome, modelo_em_uso
    pedidos = []

    class Provedor:
        async def gerar(self, **k):
            pedidos.append(k)
    porta = ModeloPorNome()
    porta._provedores["openai"] = Provedor()
    for nome in ("gpt-4.1-mini", "gpt-4.1", "gpt-6.2-sol", "claude-opus-5-5", "gpt-6-luna"):
        await porta.gerar(papel="x", sistema="s", conteudo="c", esquema={}, modelo=nome, max_tokens=900)
    assert {p["modelo"] for p in pedidos} == {"gpt-6-luna"}
    assert [p["max_tokens"] for p in pedidos] == [MAX_TOKENS_OPENAI] * 4 + [900]      # teto do modelo antigo não corta o Luna
    assert modelo_em_uso(None) == modelo_em_uso("") == "gpt-6-luna"


async def test_imagem_e_pdf_no_luna_com_espaco_para_pensar(monkeypatch):
    from types import SimpleNamespace

    from app import modelo as m
    from app.midia.openai_visao import VisaoOpenAI
    pedidos = []

    async def create(**k):
        pedidos.append(k)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content="Laudo médico."))])
    monkeypatch.setattr(m, "cliente_openai", lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    v = VisaoOpenAI()
    await v.descrever_imagem("data:image/png;base64,AA", "image/png", None)
    await v.ler_pdf(b"%PDF")
    assert all(p["model"] == "gpt-6-luna" and p["reasoning_effort"] == "low" and p["max_completion_tokens"] >= 2000 for p in pedidos)
    assert v.modelo_audio == "gpt-4o-mini-transcribe"            # o Luna não transcreve
