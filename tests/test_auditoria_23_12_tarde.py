"""Auditoria de 23/12 à tarde: causas novas, com falas reais anonimizadas."""
from types import SimpleNamespace

import pytest

from app.cerebro import situacoes as S, turno as T


def ia(*t):
    return [{"autor": "você", "texto": x} for x in t]


def lead(*t):
    return [{"autor": "lead", "texto": x} for x in t]


@pytest.mark.parametrize("fala", ["está", "esta", "tá", "está tudo"])
def test_esta_vale_como_sim(fala):
    assert T._e_um_sim(T.normalizar_texto(fala))


@pytest.mark.parametrize("fala", ["está errado", "tá faltando", "esta rua não", "ajam"])
def test_esta_com_ressalva_nao_e_sim(fala):
    assert not T._e_um_sim(T.normalizar_texto(fala))


def test_anos_de_inss_nao_sao_idade():
    assert T._e_adulto_pela_conversa(["Tenho 13 anos", "Desconto inss"])
    assert T._e_adulto_pela_conversa(["Tenho 13 anos", "Bom dia", "oi", "E 61 anos"])
    assert not T._e_adulto_pela_conversa(["Seria para mim, tenho 17 anos"])
    e = T.Entrada(escritorio="e", agente="a", etapa="sdr", novas=["E 61 anos"], fatos={}, historico=lead("Tenho 13 anos"))
    assert not T._lead_menor_de_idade(e, SimpleNamespace(fatos_depois={}))


def test_explicacao_oferecida_e_aceita():
    h = ia("Posso explicar por aqui como será o acompanhamento do seu caso. Quer que eu explique?")
    assert "acompanhamento" in S.linha_explicacao_aceita(h, ["Sim"])
    assert S.linha_explicacao_aceita(h, ["Não"]) is None
    for convite in ("Posso te explicar como funciona o benefício?", "Posso te mostrar o resumo dos dados para você conferir?",
                    "Posso te explicar de forma simples como funcionam os honorários?"):
        assert S.linha_explicacao_aceita(ia(convite), ["Sim"]) is None


def test_explicacao_oferecida_pelo_lembrete_na_triagem():
    h = ia("Não há pagamento antecipado.\n\nQuer que eu explique de forma simples como funciona e como vemos os valores?")
    assert S.linha_explicacao_aceita(h, ["Explica melhor como é isso aí, esses valores"], triagem=True)
    assert S.linha_explicacao_aceita(h, ["Sim"], triagem=True) and S.linha_explicacao_aceita(h, ["Sim"]) is None
    h2 = ia("Posso explicar primeiro como o escritório pode ajudar no caso dela. É só me dizer sim.\n\nQuer receber essa explicação?")
    assert "ajudar no caso dela" in S.linha_explicacao_aceita(h2, ["Sim essa explicação", "De que forma"], triagem=True)
    assert S.linha_explicacao_aceita(h2, ["Sim, mas depois"], triagem=True) is None
    assert S.linha_explicacao_aceita(h2, ["Não quero"], triagem=True) is None


def test_duvida_dos_honorarios_so_quando_o_assunto_e_esse():
    fala = ["O retroativo é todo de vocês? Ou 30%?"]
    assert S.linha_honorarios_ponto_a_ponto(ia("Conseguiu entender certinho as condições dos honorários?"), fala)
    assert S.linha_honorarios_ponto_a_ponto(ia("Em que ano foi o acidente?"), fala) is None


def test_quanto_vou_receber():
    assert "50%" in S.linha_quanto_recebo(["Preciso saber em média quanto será esse valor que receberei mensal"])
    assert S.linha_quanto_recebo(["Quanto vocês cobram?"]) is None


def test_idade_do_bpc():
    assert "65" in S.linha_idade_do_bpc({"beneficiario_idade": "60"}, ["Tenho que esperar mais quantos anos?"])
    assert S.linha_idade_do_bpc({"beneficiario_idade": "64"}, ["Tenho que esperar mais quantos anos?"]) is None


def test_cep_com_nove_numeros():
    pede = ia("Qual é o seu CEP?")
    assert S.cep_com_tamanho_errado(pede, ["123456789"]) == "123456789"
    assert S.cep_com_tamanho_errado(pede, ["12345-678"]) == ""
    assert S.cep_com_tamanho_errado(ia("Qual é o seu RG?"), ["123456789"]) == ""
    assert not S.cep_errado_antes(pede)
    assert S.cep_errado_antes(pede + lead("123456789") + pede)
    assert "9 números" in S.linha_do_cep("123456789", False) and "NÃO peça" in S.linha_do_cep("123456789", True)


def test_papel_rural_nao_se_pede_de_novo():
    pede = ia("Você tem algum documento que comprove o trabalho rural, como bloco de produtor?")
    assert S.linha_papel_rural(pede, ["Não entendi"]) is None
    assert S.linha_papel_rural(pede, ["Perdi a documentação toda"])
    assert S.linha_papel_rural(pede + lead("Trabalhava com meu pai") + pede, ["Era na fazenda"])


def test_closer_sem_triagem():
    velho = lead("Olá! Sofri um acidente") + ia("[mensagem aprovada] Oi, tudo bem? Quer saber do acidente?")
    assert S.chegou_sem_triagem(velho, {})
    assert not S.chegou_sem_triagem(velho, {"sequela": "sim"})
    assert not S.chegou_sem_triagem(velho + ia("Em que ano foi o acidente?"), {})
    assert not S.chegou_sem_triagem(velho + [{"autor": "atendente", "texto": "Oi"}], {})
    assert "uma coisa por vez" in S.linha_sem_triagem({})
    assert S.linha_sem_triagem({"acidente_ano": "2020", "sequela": "sim", "vinculo_na_data": "clt", "tem_advogado_no_caso": "nao"}) is None
