"""Auditoria de 22 e 23/12: causas novas, com falas reais anonimizadas."""
from types import SimpleNamespace

import pytest

from app import supervisor
from app.cerebro import catalogo, turno as T
from app.followup import agente

n = T.normalizar_texto


@pytest.mark.parametrize("fala", [
    "as dores só foram aumentando, tomei vários remédios por conta, tentei pilates, fiz quiropraxia e nada resolvia",
    "fui parar no hospital, fiz vários exames, tomei vários remédios, entrei no INSS",
    "já tomei vários remédios, teve reação na orelha e tal, não ficou bom"])
def test_remedio_de_tratamento_nao_e_risco_de_vida(fala):
    assert not T._RISCO_A_VIDA.search(n(fala))


@pytest.mark.parametrize("fala", [
    "tomei vários remédios", "tomei todos os remédios de uma vez", "tomei vários remédios pra dormir e não acordar",
    "tomei um monte de remédio pra acabar com a dor", "tomei a cartela de remédio", "tomei vários remédios pra dor, quero morrer"])
def test_risco_de_verdade_continua(fala):
    assert T._RISCO_A_VIDA.search(n(fala))


LAUDO = ("[O lead enviou uma imagem. O que dá para ver:]\n- Receituário médico; acompanhamento no serviço desde fevereiro de 2025.\n"
         "- Recebe atendimento desde 2025.")


def test_ano_do_laudo_nao_vira_renda():
    assert T.renda_listada(LAUDO) is None
    assert T.renda_listada("Minha mãe recebe 1500\nmeu irmão ganha 800") == 2300
    produto = SimpleNamespace(codigo="catalogo", config={"catalogo": {"slug": "bpc-loas-v2", "familia": "bpc_geral"}})
    e = T.Entrada(escritorio="e", agente="a", etapa="sdr", novas=["Só esse bico de 300,00"], fatos={},
                  historico=[{"autor": "lead", "texto": LAUDO}])
    assert T._renda_da_conversa_diverge(e, produto, {"renda_total_reais": 300, "pessoas_na_casa": 1}) is None


@pytest.mark.parametrize("fala", [
    "onde arrumou meu contato", "Como sabe o número do meu telefone celular?", "Por que entrou em contato comigo qual motivo?",
    "quem foi que deu meu contato pra vocês", "como que a senhora conseguiu o meu número", "quem te deu meu numero",
    "Aonde vocês arrumaram meu contato?", "de onde você conseguiu meu número", "como conseguiram meu contato?"])
def test_pergunta_de_onde_veio_o_contato(fala):
    assert T._COMO_ACHOU_MEU_CONTATO.search(n(fala))


@pytest.mark.parametrize("fala", [
    "a advogada entrou em contato comigo ontem", "ligou hoje, não sei nem como eles conseguiram o meu número",
    "ele falou porque nunca mais entrou em contato comigo", "ela que passou meu contato para ele", "vocês podem entrar em contato comigo amanhã"])
def test_outro_contato_nao_e_essa_pergunta(fala):
    assert not T._COMO_ACHOU_MEU_CONTATO.search(n(fala))


def test_linha_diz_que_foi_o_lead_quem_chamou():
    e = T.Entrada(escritorio="e", agente="a", etapa="sdr", novas=["Onde arrumou meu contato"], fatos={},
                  historico=[{"autor": "lead", "texto": "Opa"}, {"autor": "você", "texto": "Olá!"}])
    linha = T._linha_da_origem(e, SimpleNamespace(codigo="x", config={}, beneficio="o benefício"), SimpleNamespace(contexto={}))
    assert "Você chamou a gente" in linha and "não tem registro" in linha


def test_luto_segue_por_padrao():
    regra = catalogo.REGRAS_DE_SITUACAO["luto"]
    assert "seguir com a próxima pergunta" in regra.split("Só pare")[0] and "com pedido de ajuda ou dúvida na mensagem, nunca pare" in regra


CONVERSA = [{"autor": "lead", "texto": "Olá! Quero mais informações."}, {"autor": "lead", "texto": "Me acidentei antes de ontem"},
            {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente? Se não lembrar certinho, pode ser aproximado."},
            {"autor": "ia", "texto": "Sinto muito pelo acidente; tudo bem não ter ido ao médico ainda."}]
DATA = {"acidente_ano": "2026", "acidente_mes": "12"}


def test_followup_nao_pede_a_data_que_ja_foi_dita():
    assert agente.alvo_da_retomada(CONVERSA, DATA)[0] == "respondida"
    assert agente.alvo_da_retomada(CONVERSA, {})[0] == "pendente" == agente.alvo_da_retomada(CONVERSA)[0]
    for q in ("Foi em dezembro ou antes?", "O acidente foi há poucos dias, como você contou?"):
        assert agente.desvio_da_retomada([q], CONVERSA, DATA)
    assert agente.desvio_da_retomada(["Você trabalhava de carteira assinada?"], CONVERSA, DATA) is None
    toque = SimpleNamespace(fatos=DATA, enviados=[], passo=0, parou_no_preco=False, horas=1.0)
    assert "JÁ FOI RESPONDIDA" in agente.ponto_da_retomada(CONVERSA, "sdr", toque)


def test_supervisor_trata_resposta_confusa_como_duvida():
    assert "de qualquer jeito vale" not in supervisor.SISTEMA and "RESPOSTA DUVIDOSA" in supervisor.SISTEMA
    d = supervisor.detalhe({"veredito": "duvida", "explicacao": "Disse não e depois sim.", "pergunta": "Era registrado?"},
                           de="sdr", para="closer", modo_atual="ativo", chamadas=[])
    assert "Era registrado?" in supervisor.orientacao_da_duvida(d)
