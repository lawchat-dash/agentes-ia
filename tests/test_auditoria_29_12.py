"""Causas da auditoria de 28/12 à noite e 29/12 (488 leads lidos). Frases inventadas; sem IA paga."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.cerebro import resposta_curta, situacoes as s, turno
from app.cerebro.extrator import normalizar
from app.followup import agente
from tests.test_auditoria_25_12 import _m
from tests.test_auditoria_28_12_noite import _entrada, _saida


@pytest.mark.parametrize("pergunta,fora", [
    ("Qual foi a última vez que você trabalhou de carteira assinada antes do acidente? Me diz o mês e o ano, pode ser aproximado.", False),
    ("Lembra se a saída do emprego de carteira foi mesmo em março de 2012?", False),
    ("Em que mês e ano aconteceu o acidente?", True),
])
def test_data_solta_responde_a_ultima_carteira(pergunta, fora):
    for chave in ("demissao_ano", "demissao_mes"):
        assert resposta_curta.fora_do_assunto(chave, "março de 2012", [_m("você", pergunta)], ["março de 2012"], normalizar) is fora


def test_velocidade_nao_e_idade():
    assert not turno._acidente_de_crianca(["bati no carro, eu com 6 anos por hora"])
    assert turno._idade_do_lead_no_acidente(["eu tava com 6 anos por hora"]) is None
    assert turno._idade_do_lead_no_acidente(["eu tinha 6 anos"]) == 6


@pytest.mark.parametrize("fala,tipo", [
    ("fiquei mal da cabeça por causa deles, eles são uns filhos da puta", None),
    ("o patrão é um arrombado", None),
    ("vai tomar no cu", "ofensa"),
    ("seus filhos da puta", "ofensa"),
    ("filha da puta", "ofensa"),
])
def test_xingar_terceiro_nao_e_hostil(fala, tipo):
    assert turno.lead_hostil([fala]) == tipo


RESUMO = "Nome completo: Fulano de Tal\nCPF: 000\nCEP: não informado\nEstá tudo certo para eu gerar o seu contrato?"


@pytest.mark.parametrize("fala_da_ia,lead,vale", [
    (RESUMO, "Sim", True),
    (RESUMO, "Não, o bairro está errado", False),
    (RESUMO, "Sim, o cep é 99999-000", False),
    ("Tudo bem, seguimos sem o CEP. Qual e-mail você usa?", "nome@exemplo.com", True),
    ("Qual é o CEP? Se não souber, seguimos sem o CEP.", "pera aí", False),
])
def test_contrato_combinado_sem_cep(fala_da_ia, lead, vale):
    entrada, saida = _entrada([lead], [_m("você", fala_da_ia)], etapa="contratos"), _saida()
    turno._sem_cep_pela_resposta(entrada, saida)
    assert (saida.fatos_depois.get("cep") == "não informado") is vale


def test_aceitou_a_explicacao_por_texto():
    oferta = [_m("você", "Escrevo aqui numa mensagem curta, sem você precisar ouvir áudio. Posso mandar por texto?")]
    assert s.aceitou_por_texto(oferta, ["Pode mandar"])
    assert not s.aceitou_por_texto(oferta, ["Não quero"])
    assert not s.aceitou_por_texto([_m("você", "Posso te explicar os honorários?")], ["Pode mandar"])


@pytest.mark.parametrize("fala,trecho", [
    ("mas a empresa tem que reconhecer que é do trabalho?", "não precisa"),
    ("quando eu me aposentar esse auxílio soma na aposentadoria?", "não se soma"),
    ("posso pedir um acordo com a firma?", "demissão ou acordo"),
])
def test_duvida_que_decide_tem_resposta(fala, trecho):
    assert any(trecho in linha for linha in s.linhas_de_duvida([fala]))


@pytest.mark.parametrize("fala", ["fui mandado embora em março de 2020", "não sou aposentado", "a empresa fechou", "bom dia", "eu entrei em acordo com a firma, né?", "é de acordo com a tabela?"])
def test_relato_nao_e_duvida(fala):
    assert not s.linhas_de_duvida([fala])


def test_quem_quer_gente_ouve_a_verdade():
    for fala in ("quero falar com uma pessoa de verdade", "isso aí é um robô?", "queria falar com pessoas físicas, não com áudio programado"):
        assert "NUNCA diga" in s.linha_quer_gente([fala])
    for fala in ("a máquina esmagou meu dedo", "sou operador de máquina"):
        assert not s.linha_quer_gente([fala])


def test_procuracao_no_aplicativo_e_foto_do_contrato():
    pergunta = [_m("você", "Você assinou contrato ou procuração com essa advogada?")]
    assert s.advogado_por_procuracao(pergunta, ["a procuração foi no próprio aplicativo do INSS"])
    assert s.advogado_por_procuracao(pergunta, ["eu autorizei ela a entrar com o pedido"])
    assert not s.advogado_por_procuracao(pergunta, ["não autorizei ela"])
    assert s.advogado_por_procuracao([], ["[O lead enviou uma imagem. O que dá para ver:] contrato de prestação de serviços advocatícios, ação previdenciária"])
    assert not s.advogado_por_procuracao([], ["[O lead enviou uma imagem. O que dá para ver:] contrato de honorários advocatícios, reclamação trabalhista"])


def test_loas_dito_de_outro_jeito():
    assert s.recebe_bpc_proprio([], ["vi que por eu já ter o loas não ganho nada"])
    assert s.recebe_bpc_proprio([], ["mesmo eu recebendo o loas"])
    assert not s.recebe_bpc_proprio([], ["minha mãe recebe o loas"])


def test_depois_do_ano_novo_numa_fala_longa():
    fala = ("Oi, bom dia. Estou muito nervosa por causa da falta de luz e isso me prejudicou bastante nestes dias. "
            "Então peço que entrem em contato comigo depois do Ano Novo. Estou tomando remédio e não consigo pensar agora.")
    assert agente.quando_pediu([fala], datetime(2026, 12, 28, 11)).date().isoformat() == "2027-01-05"
    assert agente.pediu_outro_dia(["O acidente aconteceu depois do ano novo de 2019. Trabalhava na obra."]) is None


def test_procuracao_vence_o_nao_ja_anotado():
    entrada = _entrada(["a procuração foi no próprio aplicativo do INSS"], [_m("você", "Você assinou procuração com essa advogada?")])
    saida = _saida(tem_advogado_no_caso="nao")
    turno._advogado_pela_fala(entrada, saida)
    assert saida.fatos_depois["tem_advogado_no_caso"] == "sim"
