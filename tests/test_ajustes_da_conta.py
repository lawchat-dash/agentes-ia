"""Ajustes da conta (plano Diamante): trocar mídia, mudar fala e escolher o setor, por cima do roteiro (app/ajustes.py)."""
from app import ajustes
from app.cerebro import catalogo

CLOSER = """## ETAPA 2
**“Quero te mostrar, de forma bem simples, o que muda na sua vida.”**

✅ Renda extra mensal até a aposentadoria.

**“Essas vantagens fariam diferença no seu dia a dia?”**
- Se o lead disser "não lembro o valor", siga.

## ETAPA 4
[[audio:Honorários]]

Perguntar:
**“Conseguiu entender certinho as condições dos honorários?”**"""
FALA = "Quero te mostrar, de forma bem simples, o que muda na sua vida."


def test_sem_ajuste_ou_config_estranha_nada_muda():
    for config in ({}, None, {"ajustes": "x"}, {"ajustes": {"midias": [], "falas": {}}}, {"ajustes": {"falas": [{"de": "a"}]}}):
        assert ajustes.instrucao(config, "closer", CLOSER) == CLOSER
        assert ajustes.midias(config, {"honorarios": "u"}) == {"honorarios": "u"}
    assert ajustes.instrucao({}, "closer", None) is None


def test_midia_fala_e_frase_entram_por_cima_do_roteiro():
    video = "https://x.supabase.co/storage/v1/object/public/m/e/video/a-honorarios.mp4"
    config = {"ajustes": {"midias": {"honorarios": {"url": video, "frase_depois": "Dá para parcelar em até 12 vezes."}},
                          "falas": [{"etapa": "closer", "de": FALA, "para": "Olha só o que muda para você."}]}}
    texto = ajustes.instrucao(config, "closer", CLOSER)
    assert FALA not in texto and "“Olha só o que muda para você.”" in texto
    pronto = catalogo.com_midias_do_roteiro(texto, ajustes.midias(config, {"honorarios": "https://x/audio/velho.ogg"}))
    assert video in pronto and "velho.ogg" not in pronto
    assert pronto.index(video) < pronto.index("Dá para parcelar em até 12 vezes.") < pronto.index("Conseguiu entender")
    assert FALA in ajustes.instrucao(config, "sdr", CLOSER)                 # a troca é só da etapa dela
    assert "parcelar" not in ajustes.instrucao(config, "assinatura", CLOSER)   # lá quem manda a mídia é o motor


async def test_o_atendimento_manda_a_midia_e_a_fala_do_escritorio():
    """Conversa inteira pelo pipeline (em memória): o que chega no modelo e o que sai para o lead."""
    from tests.test_catalogo import PROMPT_SDR
    from tests.test_catalogo import montar as montar_catalogo
    from tests.test_pipeline import webhook

    novo = "https://x.supabase.co/storage/v1/object/public/m/e/video/a-como-funciona.mp4"
    velho = "https://x.supabase.co/storage/v1/object/public/m/e/audio/como-funciona.ogg"
    atendimento, repo, helena, modelo = montar_catalogo(
        {"mensagens": [{"texto": "Olá! Sou a Júlia 😊 Escuta:"}, {"texto": novo}], "transferir_para": "", "ferramenta": ""})
    agente = repo.agentes["canal-1"]
    agente.config["catalogo"]["id_produto_biblioteca"] = "prod-1"
    agente.etapas[0].instrucao = original = PROMPT_SDR + f"\nDiga: “{FALA}”\nEnvie: [[audio:Como funciona]]"
    repo.midias_roteiro = {("esc-1", "prod-1"): {"como funciona": velho}}
    agente.config["ajustes"] = {
        "midias": {"como funciona": {"url": novo, "frase_depois": "Qualquer dúvida, estou aqui."}},
        "falas": [{"etapa": agente.etapas[0].codigo, "de": FALA, "para": "Olha só o que muda para você."}]}
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    sistema = next(p for p in modelo.pedidos if p["papel"] == "etapa")["sistema"]
    assert novo in sistema and velho not in sistema and "Qualquer dúvida, estou aqui." in sistema
    assert "Olha só o que muda para você." in sistema and FALA not in sistema
    assert novo in helena.enviadas
    assert agente.etapas[0].instrucao == original                          # o roteiro guardado não muda


def test_republicar_o_produto_nao_apaga_os_ajustes():
    from app.gestao.produtos import juntar_config
    bloco = {"midias": {}, "falas": [{"etapa": "closer", "de": "a", "para": "b"}]}
    assert juntar_config({"ajustes": bloco, "funcoes": {}}, {"funcoes": {}, "variables": {}})["ajustes"] == bloco
