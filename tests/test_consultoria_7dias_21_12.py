"""Consultoria dos 7 dias (dono, 21/12): proteções do motor tiradas dos erros auditados de 14 a 20/12. Cada teste usa as
falas reais que devem acionar e as que não podem acionar (falso positivo). Trava nova é conselho: nada entra na lista DURO."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.cerebro import catalogo, comando, extrator, resposta_curta, turno
from app.followup import agente

N = turno.normalizar_texto
AGORA = datetime(2026, 12, 21, 15, 0)          # segunda-feira


def _lead(t):
    return {"autor": "lead", "texto": t}


def _ia(t):
    return {"autor": "você", "texto": t}


def _ent(novas, historico=None, etapa="sdr", fatos=None):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, fatos=fatos or {}, historico=historico or [], novas=novas)


def _saida(fatos=None):
    return SimpleNamespace(fatos_depois=fatos or {})


CODIGOS_NOVOS = ("termo_interno", "afirmou_sem_o_lead_dizer", "acidente_negado", "nao_ganhar_sem_resposta")


def test_conselho_novo_nao_e_duro():
    assert not any(comando.duro(c) for c in CODIGOS_NOVOS)


# ---- A. detectores alargados ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("fala", ["Ok vamos deixar para amanhã porque não estou em casa", "Pode ser amanhã?"])
def test_amanha_e_dia_pedido(fala):
    assert agente.pediu_outro_dia([fala])
    assert agente.quando_pediu([fala], AGORA) is None       # a hora da retomada segue a conta que já existia
    assert 12 <= turno.horas_da_pausa([fala], AGORA) <= 24


@pytest.mark.parametrize("fala", ["Amanhã faz 2 anos do acidente", "Não vou deixar pra amanhã, quero resolver hoje",
                                  "amanhã vou passar por cirurgia", "Segunda feira passada fui no médico"])
def test_amanha_que_nao_e_pedido(fala):
    assert agente.pediu_outro_dia([fala]) is None


def test_segunda_respondendo_a_data_do_acidente_nao_adia():
    e = _ent(["Segunda"], [_ia("Quando foi o acidente?")])
    assert not turno._pediu_outro_dia(e.novas, e.historico)


def test_amanha_como_resposta_nao_adia():
    assert not turno._pediu_outro_dia(["Amanhã"], [_ia("Quando é a sua perícia?")])
    assert turno._pediu_outro_dia(["Amanhã"], [_ia("Quando podemos continuar?")])
    assert turno._pediu_outro_dia(["Ok vamos deixar para amanhã porque não estou em casa"],
                                  [_ia("Você trabalhava de carteira assinada?")])


@pytest.mark.parametrize("fala,horas", [("Eu so vou mostrar pro meu marido e ver oque acha", 24.0),
                                        ("de manhã eu vou continuar, dar continuação.", 12.0),
                                        ("Só quando eu tiver um tempinho aí, tá certo?", 24.0),
                                        ("Vou pensar melhor sobre o assunto e retorno o contato", 48.0)])
def test_pedido_de_tempo_no_lembrete(fala, horas):
    assert agente.espera_na_fala(fala) == horas


@pytest.mark.parametrize("fala", ["O acidente foi dia 21/12 de manhã, eu estava saindo para trabalhar",
                                  "Meu marido também sofreu acidente, pode ver o caso dele?", "Fiz a perícia dia 10 e negaram"])
def test_relato_nao_e_pedido_de_tempo(fala):
    assert agente.espera_na_fala(fala) is None


def test_vou_pensar_aceita_a_pausa_do_extrator():
    assert turno._PEDIDO_DE_TEMPO.search(N("Vou pensar melhor sobre o assunto e retorno o contato"))
    assert not turno._PEDIDO_DE_TEMPO.search(N("Bom dia!!!"))


@pytest.mark.parametrize("fala", ["Blz mas eu queria marca um horário pra nós conversar sertinho",
                                  "Vamos marcar eu vou lá e agente conversa certinho", "vou semana que vem no escritório",
                                  "Pasa o endereço daí amanhã vou aí no escritório"])
def test_pede_presencial(fala):
    assert turno._PEDE_PRESENCIAL.search(N(fala))


@pytest.mark.parametrize("fala", ["estou no Poupatempo agora", "o acidente foi indo pro escritório onde eu trabalhava",
                                  "Onde fica o escritório de vocês?", "fui no escritório de outro advogado e não resolveu",
                                  "vou lá no INSS amanhã"])
def test_citar_lugar_nao_e_pedir_presencial(fala):
    assert not turno._PEDE_PRESENCIAL.search(N(fala))


@pytest.mark.parametrize("fala", ["Som", "Sm", "Sum"])
def test_sim_digitado_errado_vale_sim(fala):
    historico = [_ia("Você recebeu auxílio-doença na época do acidente?")]
    assert turno._sim_digitado_errado(_ent([fala], historico), N(fala).split())
    lidos = resposta_curta.resolver(historico, [fala], {"auxilio_doenca"}, N)
    assert [(r.chave, r.valor) for r in lidos] == [("auxilio_doenca", "sim")]


def test_sim_digitado_errado_so_depois_de_pergunta_de_sim_ou_nao():
    aberta = [_ia("Qual era a sua profissão na época?")]
    assert not turno._sim_digitado_errado(_ent(["Sum"], aberta), ["sum"])
    assert not turno._sim_digitado_errado(_ent(["kkk"], [_ia("Você recebeu auxílio-doença?")]), ["kkk"])
    assert not turno._sim_digitado_errado(_ent(["hm"], [_ia("Você recebeu auxílio-doença?")]), ["hm"])
    assert resposta_curta.sim_nao(N("Som alto me incomoda desde o acidente"), "Som alto me incomoda desde o acidente") is None
    assert resposta_curta.sim_nao("som", "Som") is None          # fora do resolver, "Som" sozinho não é lido como sim


@pytest.mark.parametrize("fala", ["qual meu custo pela prestação de serviço de vcs", "e os valores?"])
def test_pergunta_de_preco_dita_de_outro_jeito(fala):
    adiou = ["Assim que eu terminar essas perguntinhas, te explico certinho."]
    assert turno._segurou_o_preco(_ent([fala], etapa="closer"), adiou)
    assert turno._segurou_o_preco(_ent([fala], etapa="contratos"), adiou, com_marca=False)


def test_preco_nao_dispara_fora_do_assunto():
    adiou = ["Assim que eu terminar essas perguntinhas, te explico certinho."]
    assert not turno._segurou_o_preco(_ent(["O valor do benefício é quanto?"], etapa="closer"), adiou)
    assert not turno._segurou_o_preco(_ent(["quais os valores atrasados que eu recebo?"], etapa="closer"), adiou)
    # Na etapa de contratos o ✅ do resumo dos dados não é bloco de vantagens.
    assert not turno._segurou_o_preco(_ent(["Quanto custa?"], etapa="contratos"), ["✅ Nome: Maria"], com_marca=False)


def test_e_se_eu_nao_ganhar_pede_resposta():
    e = _ent(["E se eu não ganhar ?"], etapa="closer")
    assert turno._nao_ganhar_sem_resposta(e, ["Conseguiu entender certinho as condições dos honorários?"])
    assert not turno._nao_ganhar_sem_resposta(e, ["Se o benefício não for aprovado, você não paga nada."])
    assert not turno._nao_ganhar_sem_resposta(_ent(["se eu perder o emprego ainda recebo?"], etapa="closer"), ["Recebe sim."])
    assert not turno._nao_ganhar_sem_resposta(_ent(["Entendi"], etapa="closer"), ["Posso começar a sua ficha?"])


def test_aposentado_digitado_errado():
    assert extrator._APOSENTADO_NA_FALA.search(N("Eu ja so aposentado"))
    for fala in ("Consigo aposentadoria ou não?", "meu pai é aposentado e mora comigo", "ele é só aposentado"):
        assert not extrator._APOSENTADO_NA_FALA.search(N(fala))


@pytest.mark.parametrize("fala", ["manda áudio mesmo, porque eu não estou conseguindo enxergar essas letras",
                                  "faço favor de mandar em áudio porque eu não sei ler",
                                  "eu sou amalfabeto, praticamente não sei lhe informar", "sou anafabeto"])
def test_nao_sabe_ler(fala):
    assert turno._nao_le_de_quem_fala(N(fala))
    assert turno._NAO_SABE_LER.search(N(fala))
    assert agente.nao_sabe_ler([_lead(fala)])


@pytest.mark.parametrize("fala", ["meu pai era analfabeto", "meu filho não sabe ler", "não sei escrever direito",
                                  "não enxergo do olho esquerdo desde o acidente"])
def test_nao_ler_de_outra_pessoa_ou_sequela(fala):
    assert not agente.nao_sabe_ler([_lead(fala)])


def test_profissao_nao_vira_nome():
    assert "zeladora" in catalogo._NAO_E_NOME
    assert "rosa" not in catalogo._NAO_E_NOME and "vitoria" not in catalogo._NAO_E_NOME


def test_servidor_contratado_da_prefeitura():
    assert turno._SERVIDOR_NA_FALA.search(N("trabalho de contrato pla prefeitura municipal a 23 anos"))
    assert not turno._SERVIDOR_NA_FALA.search(N("o acidente foi em frente à prefeitura"))


def test_soldado_respondendo_a_profissao():
    pergunta = [_ia("Qual era a sua profissão na época?")]
    assert turno._posto_militar_na_profissao(_ent(["Soldado"], pergunta))
    assert not turno._posto_militar_na_profissao(_ent(["o soldado que me socorreu"], pergunta))
    assert not turno._posto_militar_na_profissao(_ent(["Soldado"], [_ia("Quem te socorreu?")]))
    assert not turno._MILITAR.search(turno._MILITAR_QUE_SOCORREU.sub(" ", N("tenho a ocorrência dos bombeiros")))


@pytest.mark.parametrize("fala", ["hoje estou sem trabalhar pq nao aguento", "das lesões nas vértebras me gerou 4 hernias de disco",
                                  "não aguento trabalhar"])
def test_sequela_dita_de_outro_jeito(fala):
    assert turno._LIMITACAO_DE_HOJE.search(N(fala))


@pytest.mark.parametrize("fala", ["Hoje não sinto mais nada, fiquei bom", "Na hora doeu muito, quebrei o braço",
                                  "não posso trabalhar que tenho que estudar"])
def test_sem_sequela_nao_dispara(fala):
    assert not turno._LIMITACAO_DE_HOJE.search(N(fala))


def test_descontado_em_folha_responde_a_carteira():
    pergunta = [_ia("Na época do acidente, você trabalhava de carteira assinada?")]

    def vinculo(fala, historico=pergunta):
        saida = SimpleNamespace(fatos_depois={}, fatos_novos=[])
        turno._clt_pelo_sim(_ent([fala], historico), saida)
        return saida.fatos_depois.get("vinculo_na_data")

    assert vinculo("Já vinha descontado em folha") == "clt"
    assert vinculo("Era MEI, mas antes tive carteira") is None
    assert vinculo("Não, não trabalho com carteira assinada") is None
    assert vinculo("não vinha descontado em folha") is None
    assert vinculo("Já vinha descontado em folha", [_ia("Você tem alguma dívida?")]) is None


# ---- B. conselhos novos ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("resposta", ["o card não especifica se os primeiros pagamentos são direcionados ao escritório",
                                      "ainda preciso completar a triagem para saber se o caso se enquadra",
                                      "Resumo (BLOCO B): seus dados estão certos?",
                                      # 02/01: frases sem a palavra do 1º grupo derrubavam o turno ("no such group") e o lead ficava sem resposta
                                      "O contrato não especifica o número de parcelas.",
                                      "Isso não está especificado aqui.",
                                      "Já considerei essa informação.",
                                      "Qual pergunta eu faço agora?"])
def test_termo_interno_dito_ao_lead(resposta):
    assert turno._termo_interno_dito(_ent(["e como fica o pagamento?"]), [resposta])


def test_termo_do_proprio_lead_nao_e_interno():
    assert not turno._termo_interno_dito(_ent(["o sistema do INSS ficou fora do ar"]), ["Entendi, o sistema do INSS ficou fora do ar."])
    assert not turno._termo_interno_dito(_ent(["fiquei horas na triagem do hospital"]), ["Sinto muito pela espera na triagem do hospital."])
    assert not turno._termo_interno_dito(_ent(["paguei no cartão de crédito"]), ["Entendi, você pagou no cartão de crédito."])
    assert not turno._termo_interno_dito(_ent(["Sim"]), ["Em que mês e ano aconteceu o acidente?"])


def test_afirmou_ano_que_o_lead_nao_disse():
    e = _ent(["sofri um acidente e quebrei a perna"])
    assert turno._afirmou_sem_o_lead_dizer(e, _saida(), ["Em que mês de 2026 aconteceu?"])
    dito = _ent(["foi em 2019"])
    assert not turno._afirmou_sem_o_lead_dizer(dito, _saida(), ["O acidente foi em 2019, certo?"])
    assert not turno._afirmou_sem_o_lead_dizer(e, _saida({"acidente_ano": 2022}), ["O acidente foi em 2022, certo?"])
    assert not turno._afirmou_sem_o_lead_dizer(_ent(["foi ano passado"]), _saida(), ["O acidente foi em 2025, certo?"])
    assert not turno._afirmou_sem_o_lead_dizer(e, _saida(), ["Em que mês e ano aconteceu o acidente?"])


def test_afirmou_auxilio_doenca_que_o_lead_nao_disse():
    e = _ent(["quebrei a perna"])
    assert turno._afirmou_sem_o_lead_dizer(e, _saida(), ["Vi que você recebeu auxílio-doença na época do acidente."])
    assert not turno._afirmou_sem_o_lead_dizer(e, _saida(), ["Você recebeu auxílio-doença na época do acidente?"])
    assert not turno._afirmou_sem_o_lead_dizer(e, _saida({"auxilio_doenca": "sim"}),
                                               ["Como você recebeu auxílio-doença, vamos seguir."])
    assert not turno._afirmou_sem_o_lead_dizer(_ent(["fiquei encostado um ano e meio"]), _saida(),
                                               ["Como você recebeu auxílio-doença, vamos seguir."])


def test_afirmou_palavra_do_relato_que_o_lead_nao_usou():
    assert turno._afirmou_sem_o_lead_dizer(_ent(["machuquei o joelho no serviço"]), _saida(), ["Sinto muito pela queda."])
    assert not turno._afirmou_sem_o_lead_dizer(_ent(["caí da escada no serviço"]), _saida(), ["Sinto muito pela queda."])
    assert not turno._afirmou_sem_o_lead_dizer(_ent(["machuquei o joelho"]), _saida(), ["O que aconteceu no seu acidente?"])
    assert not turno._afirmou_sem_o_lead_dizer(_ent(["bati a moto num poste"]), _saida(), ["Sinto muito pelo acidente de moto."])


@pytest.mark.parametrize("fala", ["Não sofri acidente não", "Não, não fui eu não, do acidente não."])
def test_acidente_negado_e_a_ia_segue_a_triagem(fala):
    assert turno._nega_o_acidente_e_segue(_ent([fala]), ["Entendi. Em que mês e ano aconteceu o acidente?"])
    assert not turno._nega_o_acidente_e_segue(_ent([fala]), ["Entendi. Você procurava ajuda com outro assunto?"])


@pytest.mark.parametrize("fala", ["não foi acidente de trabalho, foi de moto no fim de semana",
                                  "não sofri acidente no serviço, eu caí em casa e quebrei o pé"])
def test_acidente_fora_do_trabalho_nao_e_negar(fala):
    assert not turno._nega_o_acidente_e_segue(_ent([fala]), ["Entendi. Em que mês e ano aconteceu o acidente?"])


@pytest.mark.parametrize("toque", ["É importante para a análise do benefício que você tenha o laudo médico. Conseguiu agendar a consulta para isso?",
                                   "Você não tem nenhum comprovante de pagamento do INSS para a gente começar a analisar seu caso?"])
def test_lembrete_que_cobra_documento(toque):
    assert agente.cobra_documento(agente._limpo(toque), [_lead("Oi")])


def test_lembrete_que_nao_cobra_documento():
    assert not agente.cobra_documento(agente._limpo("Mesmo sem laudo dá para seguir. Quantas pessoas moram com você?"), [_lead("Oi")])
    prometeu = [_lead("vou pegar meus exames amanhã")]
    assert not agente.cobra_documento(agente._limpo("Conseguiu pegar os exames que você ia buscar ontem?"), prometeu)
    assert not agente.cobra_documento(agente._limpo("Conseguiu marcar a consulta que você comentou?"), [_lead("vou marcar a consulta essa semana")])
