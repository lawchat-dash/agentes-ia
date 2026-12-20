"""Choques entre as frentes dos erros graves de 20/12: duas ordens opostas no mesmo prompt, ou uma rede do motor passando por
cima da outra. Regra do dono (20/12): a IA manda no final; aqui o motor só orienta, avisa a equipe ou segura o que já é DURO."""
from __future__ import annotations

import types

import pytest

from app import pipeline
from app.cerebro import catalogo, turno
from tests import test_graves_20_12_c as vinculo
from tests.test_graves_20_12_c import (ANTIGO, BASE, CLT_NOVO, COMO_NAO, CONFERE_2012, DESCULPA, DISSE_2018, FORA_2012, NEGA, NEGA_DOC,
                                       PASSA, ia, lead, orienta, roda, travas)
from tests.test_graves_20_12_e import AA, BPC, conteudos, entrada, extrai, produto, resposta, textos, turno_com
from tests.test_qualifica_14_12 import TROCAS

calculadora = vinculo.calculadora                     # a calculadora do período de graça ligada nos papéis da qualificação
QUER_AD = "Eu quero o auxílio-doença"
EQUIPE = "equipe"
CLOSER = {**resposta("Maravilha! Nós podemos te ajudar no seu caso."), "transferir_para": "closer"}


def junto(saida):
    return " ".join(textos(saida))


def codigos(saida):
    return {g["codigo"] for r in saida.reprovacoes for g in r}


# ------------------------------------------------------------------ equipe assume: um aviso só, sem a passagem cancelada
async def test_1_documento_confirmado_e_analise_humana_so_avisa_a_equipe():
    fatos = {**BASE, "acidente_ano": 1998, "vinculo_na_data": "clt", "documento_medico": "nao",
             turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}
    prod = produto("auxilio-acidente-v2")
    prod.config = {**prod.config, "desqualifica_sem_documento_medico": True}
    analise = {**resposta("Vou pedir para a equipe olhar o seu caso."), "notificacao": "analise_humana"}
    pergunta = "Só pra eu não errar: " + turno.PERGUNTA_DO_MOTIVO["documento_medico"]
    _, saida = await turno_com(["Não, nenhum documento"], analise, prod=prod, etapa="sdr", fatos=fatos, historico=[ia(pergunta)])
    assert saida.motivo_estado == "sinal:analise_humana" and "não se enquadra" not in junto(saida)
    assert junto(saida).count(EQUIPE) == 1


async def test_1_acidente_na_infancia_com_analise_humana_nao_explica_a_negativa():
    analise = {**resposta("A equipe vai olhar o seu caso."), "notificacao": "analise_humana"}
    _, saida = await turno_com(["e aí?"], analise, prod=AA, etapa="sdr", fatos={**BASE, turno.MARCA_ACIDENTE_CRIANCA: True})
    assert textos(saida) == ["A equipe vai olhar o seu caso."] and saida.etapa_depois == "sdr"


@pytest.mark.parametrize("etapa, passa", [
    ("sdr", {**resposta("Certo."), "transferir_para": "closer"}), ("sdr", resposta("Vamos seguir.")),
    ("closer", {**resposta("Certo."), "transferir_para": "contratos"})])
async def test_2_pedido_de_outro_beneficio_avisa_da_equipe_e_nao_anuncia_passagem(etapa, passa):
    _, saida = await turno_com([QUER_AD], passa, prod=AA, etapa=etapa, fatos={**BASE, "acidente_ano": 2023, "vinculo_na_data": "clt"})
    assert saida.motivo_estado == "sinal:outro_beneficio" and EQUIPE in junto(saida) and saida.etapa_depois == etapa
    assert "Maravilha" not in junto(saida) and "dados para o contrato" not in junto(saida)


async def test_4_e_24_resposta_que_passa_para_a_equipe_nao_e_cobrada_por_pergunta():
    certa = resposta("Entendi, você quer o auxílio-doença. A equipe segue com você por aqui.")
    for etapa in ("sdr", "closer"):
        modelo, saida = await turno_com([QUER_AD], certa, prod=AA, etapa=etapa, fatos=dict(BASE))
        assert "sem_pergunta_no_fim" not in codigos(saida) and len(conteudos(modelo)) == 1


async def test_4_promessa_de_que_a_equipe_explica_avisa_a_equipe():
    historico = [ia("A forma exata de pagamento o escritório explica certinho. Ficou claro pra você?"), lead("Certo"),
                 ia("Podemos iniciar a coleta dos dados?")]
    duvida = ["Eu não entendi ainda direito. É 30% durante quatro meses?"]
    prometeu = "Uma pessoa da equipe vai te explicar esse ponto por aqui."
    _, saida = await turno_com(duvida, resposta(prometeu), etapa="closer", historico=historico)
    assert saida.motivo_estado == "sinal:analise_humana" and prometeu in junto(saida)
    # Resposta que pede algo, ou só cita a equipe, é conversa comum: nada muda.
    for boa in ("A equipe precisa saber disso para te responder direitinho. Você já tem algum advogado cuidando desse pedido?",
                "Você recebe um salário por mês. Qualquer dúvida no caminho a equipe tira. Podemos seguir?",
                "A nossa equipe vai te explicar cada passo do processo, fica tranquila.",
                "São 30% só do atrasado. É para a equipe poder responder certinho ao seu caso."):
        _, saida = await turno_com(duvida, resposta(boa), etapa="closer", historico=historico)
        assert saida.estado_lead is None and "Vou passar" not in junto(saida), boa


# ------------------------------------------------------------------ "não entendi" antes da pergunta que falta
async def test_3_nao_entendi_vem_antes_da_pergunta_que_falta():
    fatos = {"sequela": "sim", "vinculo_na_data": "clt", "documento_medico": "sim"}          # faltam o ano e o advogado
    _, saida = await turno_com(["Não entendi"], CLOSER, prod=AA, etapa="sdr", fatos=fatos,
                               historico=[ia("O benefício é pago todo mês. Conseguiu entender como funciona?")])
    primeira = {g["codigo"] for g in saida.reprovacoes[0]}
    assert "nao_entendeu" in primeira and not primeira & turno._PERGUNTAS_ANTES_DO_CLOSER      # uma ordem só
    assert saida.etapa_depois == "sdr" and textos(saida) == [turno.TEXTO_NAO_ENTENDEU]


# ------------------------------------------------------------------ assinatura
async def test_5_link_que_nao_chegou_e_desistencia_recebem_ajuda_uma_vez():
    fatos = {turno.MARCA_LINK_REENVIADO: True}
    novas = ["Não recebi link nenhum", "Cancela então"]
    parar = {"pediu_para_parar": True}
    ajuda = resposta("Pedi para a equipe te ajudar com o link por aqui.")
    _, saida = await turno_com(novas, ajuda, etapa="assinatura", fatos=fatos, extracao=extrai(intencoes=parar))
    assert saida.estado_lead != "encerrado" and "dificuldade_assinatura" in saida.sinais
    _, saida = await turno_com(novas, ajuda, etapa="assinatura", fatos={**fatos, turno.MARCA_AJUDA_NA_ASSINATURA: True},
                               extracao=extrai(intencoes=parar))
    assert saida.estado_lead == "encerrado"


async def test_6_lead_encerrado_nao_recebe_o_link():
    fila = []

    async def enfileirar_acoes(**kw):
        fila.extend(a["tipo"] for a in kw["acoes"])

    motor = types.SimpleNamespace(repo=types.SimpleNamespace(enfileirar_acoes=enfileirar_acoes))
    ns = types.SimpleNamespace
    for estado, esperado in (("encerrado", []), (None, ["reenviar_link"])):
        fila.clear()
        saida = turno.Saida(etapa_depois="assinatura", estado_lead=estado, motivo="", contexto={},
                            intencoes={"pediu_link": True, "pediu_para_parar": bool(estado)})
        agente = ns(id=2, produto="catalogo", config={"funcoes": {"contrato_zapsign": True}})
        await pipeline.Atendimento._acoes_do_contrato(motor, ns(id=1), agente, ns(id=3, id_sessao_helena=""), "4", saida, "normal")
        assert fila == esperado


async def test_8_link_do_contrato_nao_e_link_de_golpe():
    for fala in ("Não recebi o link", "Não recebi link nenhum, deixa pra lá"):
        modelo, _ = await turno_com([fala], resposta("Vou reenviar o link."), etapa="assinatura",
                                    extracao=extrai(intencoes={"pediu_link": True}))
        assert "nem manda link" not in conteudos(modelo)[0], fala
    modelo, _ = await turno_com(["Recebi um link para sacar dinheiro do auxílio por pix"], resposta("Cuidado."), etapa="assinatura",
                                extracao=extrai(intencoes={"pediu_link": True}))
    assert "nem manda link" in conteudos(modelo)[0]


# ------------------------------------------------------------------ dois benefícios e outro dia
async def test_7_e_23_conflito_dos_beneficios_e_respondido_e_pedido_vai_para_a_equipe():
    conflito = "Quero pedir o BPC também, junto com o auxílio-acidente, dá conflito?"
    ia_responde = resposta("São pedidos diferentes e não se recebem juntos. Posso começar a sua ficha?")
    modelo, saida = await turno_com([conflito], ia_responde, prod=AA, etapa="closer", fatos=dict(BASE))
    assert "não se recebem juntos" in conteudos(modelo)[0] and turno.LINHA_OUTRO_BENEFICIO_PEDIDO not in conteudos(modelo)[0]
    assert saida.estado_lead is None and "Posso começar" in junto(saida)
    modelo, saida = await turno_com(["Quero dar entrada no BPC"], ia_responde, prod=AA, etapa="closer", fatos=dict(BASE))
    assert turno.LINHA_OUTRO_BENEFICIO_PEDIDO in conteudos(modelo)[0] and "não se recebem juntos" not in conteudos(modelo)[0]
    assert saida.motivo_estado == "sinal:outro_beneficio"


async def test_9_outro_beneficio_para_outro_dia_fala_da_equipe():
    certa = "Entendi, você quer o auxílio-doença. A equipe fala com você na segunda-feira."
    modelo, saida = await turno_com(["Quero o auxílio-doença, segunda a gente conversa"], resposta(certa), prod=AA, etapa="sdr",
                                    fatos=dict(BASE))
    assert turno.LINHA_OUTRO_DIA_COM_A_EQUIPE in conteudos(modelo)[0] and turno.LINHA_OUTRO_DIA not in conteudos(modelo)[0]
    assert "A equipe fala com você na segunda-feira." in junto(saida) and "Te chamo" not in junto(saida)


async def test_25_nao_entendi_com_pedido_de_outro_beneficio_leva_uma_ordem_so():
    modelo, _ = await turno_com(["Não entendi. Eu quero o auxílio-doença"], resposta("A equipe segue com você."), prod=AA,
                                etapa="closer", fatos=dict(BASE), historico=[ia("Conseguiu entender como funciona?")])
    assert turno.LINHA_OUTRO_BENEFICIO_PEDIDO in conteudos(modelo)[0] and turno.LINHA_NAO_ENTENDEU not in conteudos(modelo)[0]


# ------------------------------------------------------------------ vínculo na data: vale a última palavra do lead
REGISTRO = [lead("eu não era registrado"), ia(turno.PERGUNTA_REGISTRO_NO_DIA)]


async def test_10_desempregado_hoje_nao_desfaz_a_carteira_na_data():
    fatos = {**BASE, "acidente_ano": 2013, "acidente_mes": 3, "vinculo_na_data": "clt", "demissao_ano": 1980}
    saida, _ = await roda(["certo"], NEGA, fatos=fatos, historico=[
        lead("estava registrado na época. Hoje estou desempregado, faço bico"), ia("Entendi.")])
    assert saida.etapa_depois == "periododegraca" and textos(saida) == [turno.PERGUNTA_REGISTRO_NO_DIA]


@pytest.mark.parametrize("fala", ["trabalhava sem registro", "não tinha carteira"])
def test_10_negacao_dita_de_outro_jeito_continua_valendo(fala):
    assert turno._negou_registro_por_ultimo(entrada([fala]))


def test_11_sim_a_pergunta_da_casa_desfaz_a_negacao():
    assert not turno._negou_registro_por_ultimo(entrada(["Sim"], historico=REGISTRO))
    assert turno._negou_registro_por_ultimo(entrada(["Não"], historico=REGISTRO))


@pytest.mark.parametrize("fala, nega", [(COMO_NAO, False), ("Não, eu era registrado sim", False), ("agora lembrei, eu era registrado", False),
                                        ("eu tinha carteira assinada, não fui demitido", False), ("Não era registrado", True)])
def test_12_correcao_do_lead_vale_mesmo_com_um_nao_na_frase(fala, nega):
    assert turno._negou_registro_por_ultimo(entrada([fala], historico=[lead("eu não estava registrado"), ia("Certo.")])) is nega


async def test_13_carteira_na_data_vale_mais_que_nunca_ter_tido_antes():
    fatos = {**BASE, "acidente_ano": 2013, "acidente_mes": 3, "vinculo_na_data": "clt", "ja_foi_clt": "nao"}
    saida, _ = await roda(["certo"], NEGA, fatos=fatos)
    assert textos(saida) == [turno.PERGUNTA_REGISTRO_NO_DIA] and saida.etapa_depois == "periododegraca"
    ficha = {k: v for k, v in fatos.items() if k != "vinculo_na_data"}
    saida, _ = await roda([COMO_NAO], DESCULPA, etapa="desqualificado", fatos=ficha, historico=[ia(TROCAS["desqualificado"])],
                          extraidos=CLT_NOVO)
    assert "transferir_para sdr" in orienta(saida, "motivo_corrigido") and saida.estado_lead != "encerrado"


# ------------------------------------------------------------------ dois acidentes: a ficha guarda a data do antigo
SEGUE = {**ANTIGO, "documento_medico": "sim", "acidente_mes": 5, "vinculo_na_data": "desempregado", "demissao_ano": 1990,
         "demissao_mes": 2, "auxilio_doenca": "nao", catalogo.MARCA_OUTRO_ACIDENTE: "segue"}


async def test_14_data_do_acidente_recente_e_perguntada_e_a_do_antigo_nao_exclui():
    boa = "Em que mês e ano foi esse acidente mais recente?"
    saida, _ = await roda(["Sim, e ainda dói"], resposta(boa), fatos=SEGUE)
    assert textos(saida) == [boa] and not travas(saida) & {"periodo_fora_sem_desqualificar", "pergunta_de_dado_informado"}
    for decisao in (PASSA, NEGA, resposta("Vamos seguir.")):           # ano do caso: já é DURO antes do Closer e na conta
        saida, _ = await roda(["Sim, e ainda dói"], decisao, fatos=SEGUE)
        assert saida.etapa_depois == "periododegraca" and textos(saida)[-1] == turno.PERGUNTA_DATA_DO_RECENTE
    # Uma vez só; depois decide a IA.
    saida, _ = await roda(["não lembro"], PASSA, fatos={**SEGUE, "vinculo_na_data": "clt"},
                          historico=[ia(turno.PERGUNTA_DATA_DO_RECENTE)])
    assert "closer_sem_ano_do_acidente" not in travas(saida)


async def test_14_conta_do_acidente_antigo_nao_encerra_com_o_recente_em_aberto():
    fatos = {**SEGUE, catalogo.MARCA_OUTRO_ACIDENTE: "aberto"}
    saida, _ = await roda(["e aí?"], NEGA, fatos=fatos, historico=[lead("ano passado eu quebrei o dedo"), ia("Entendi.")])
    assert textos(saida) == [turno.PERGUNTA_OUTRO_ACIDENTE] and saida.etapa_depois == "periododegraca"


def test_15_sim_a_pergunta_do_acidente_recente_vale_como_registro():
    e = entrada(["Sim"], historico=[lead("em 1998 eu não era registrado"), ia(turno.PERGUNTA_OUTRO_ACIDENTE)])
    assert not turno._negou_registro_por_ultimo(e)


async def test_20_pergunta_que_a_despedida_tirou_continua_em_aberto():
    saida, _ = await roda(["Ano passado eu quebrei o dedo do pé. Mas vou pensar, obrigada"], NEGA_DOC, etapa="closer", fatos=ANTIGO)
    assert turno.PERGUNTA_OUTRO_ACIDENTE not in junto(saida) and saida.etapa_depois == "closer"
    assert saida.fatos_depois[catalogo.MARCA_OUTRO_ACIDENTE] == "aberto"


# ------------------------------------------------------------------ conta das datas
@pytest.mark.parametrize("fala", ["Não", "Não sei"])
async def test_16_conta_fechada_com_resposta_vazia_vai_para_a_equipe(fala):
    fatos = {**DISSE_2018, "vinculo_na_data": "desempregado"}
    historico = [ia(turno._confirmacao_da_saida(fatos)), lead("Sim"), ia(turno.PERGUNTA_DA_CONTRIBUICAO)]
    saida, _ = await roda([fala], resposta("Vamos lá."), fatos=fatos, historico=historico)
    assert "não coberta pelas datas" in orienta(saida, "periodo_fora_sem_desqualificar")
    assert saida.motivo_estado == "sinal:analise_humana" and EQUIPE in junto(saida)


@pytest.mark.parametrize("decisao", [NEGA, resposta("Vamos lá."), resposta("Tudo bem.")])
async def test_17_data_que_o_lead_nao_confirmou_nao_exclui(decisao):
    for novas, historico in ((["Não, não lembro"], [ia(CONFERE_2012)]),
                             (["Não lembro"], [ia(CONFERE_2012), lead("Não"), ia(turno.PERGUNTA_DA_DATA_CERTA)])):
        saida, _ = await roda(novas, decisao, fatos=FORA_2012, historico=historico)
        assert saida.motivo_estado == "sinal:analise_humana" and EQUIPE in junto(saida), novas


def test_18_quem_recebeu_auxilio_doenca_ouve_o_motivo_pelo_vinculo():
    assert "Se ele recebeu auxílio-doença, explique pelo vínculo" in turno.ORIENTACAO_PERIODO_FORA


@pytest.mark.parametrize("fala", ["Só quero saber se eu tenho direito", "eu tenho direito ou não?"])
def test_19_com_a_conta_fora_nao_diz_que_pode_dar_direito(fala):
    e = entrada([fala], prod=AA, etapa="periododegraca", fatos=DISSE_2018)
    assert turno._linha_do_tem_direito(e, turno.Saida(fatos_depois=dict(DISSE_2018)), AA, "periododegraca") is None


@pytest.mark.parametrize("fala, extraidos", [("Sim, na construtora Silva", ()), ("Sim", [("vinculo_na_data", "clt", "Sim")]),
                                             ("Isso mesmo", [("vinculo_na_data", "clt", "Isso mesmo")])])
async def test_22_sim_a_data_da_ultima_carteira_nao_vira_carteira_no_acidente(fala, extraidos):
    fatos = {k: v for k, v in FORA_2012.items() if k != "vinculo_na_data"}
    saida, modelo = await roda([fala], PASSA, fatos=fatos, historico=[ia(CONFERE_2012)], extraidos=extraidos)
    assert saida.fatos_depois.get("vinculo_na_data") != "clt" and turno.LINHA_CLT_NO_PERIODO not in conteudos(modelo)[0]
    assert "periodo_nao_cobre" in travas(saida)


# ------------------------------------------------------------------ revisão do conjunto contra o main: conversa comum não muda
COMPLETA = {**BASE, "acidente_ano": 2021, "acidente_mes": 3, "acidente_descricao": "queda de moto", "vinculo_na_data": "clt",
            "auxilio_doenca": "sim"}
CONVITE = "Posso te explicar como funciona o Auxílio-Acidente?"


@pytest.mark.parametrize("fala", ["Só um minutinho", "Espera aí", "Já volto", "Tá bom", "\U0001F44D", "Quero sim"])
async def test_resposta_vazia_com_pergunta_pendente_nao_pausa(fala):
    for etapa, fatos, pergunta in (("sdr", COMPLETA, CONVITE), ("periododegraca", DISSE_2018, turno.PERGUNTA_DA_CONTRIBUICAO),
                                   ("periododegraca", {**DISSE_2018, "vinculo_na_data": "desempregado"},
                                    turno._confirmacao_da_saida(DISSE_2018))):
        saida, _ = await roda([fala], resposta("Claro!"), etapa=etapa, fatos=fatos, historico=[ia(pergunta)])
        assert saida.estado_lead is None and "Claro!" in junto(saida), (etapa, pergunta)


async def test_resposta_vazia_com_a_data_por_conferir_nao_pausa():
    fatos = {k: v for k, v in DISSE_2018.items() if k != "tem_advogado_no_caso"}
    saida, _ = await roda(["sim"], resposta("Claro!"), fatos=fatos, historico=[ia("Você já tem algum advogado cuidando desse pedido?")])
    assert saida.estado_lead is None


@pytest.mark.parametrize("relato", [
    "O boi me derrubou e perfurou o rim", "Fui baleado no trabalho e perdi um rim", "levei uma chifrada, perdi o rim",
    "Virou o trator em cima de mim. Sou cardíaco também", "Explodiu a bateria no meu rosto, e descobri um tumor",
    "fui soterrado numa obra e fiquei com problema no coração", "o galho me acertou a cabeça, deu derrame",
    "passei a mão na serra e arrancou o dedo, e tenho cisto", "espirrou produto no olho. Também tenho cisto",
    "machuquei a coluna na obra. Minha mãe tem câncer", "perdi a visão de um olho. Meu pai faz hemodiálise"])
def test_acidente_contado_sem_o_verbo_de_sempre_nao_e_doenca(relato):
    assert not turno._doenca_sem_acidente(entrada(["Não tenho"], historico=[lead(relato)], prod=AA))


def test_doenca_com_acidente_na_ficha_segue_e_a_duvida_e_pergunta():
    historico = [lead("tenho problema no coração")]
    assert turno._doenca_sem_acidente(entrada(["Não"], historico=historico, prod=AA))
    for fatos in ({"acidente_descricao": "queda de moto"}, {"acidente_ano": 2021, "sequela": "sim"}):
        assert not turno._doenca_sem_acidente(entrada(["Não"], historico=historico, prod=AA, fatos=fatos))
    assert turno.PERGUNTA_DA_CAUSA in turno.ORIENTACAO_DOENCA_SEM_ACIDENTE
    assert "nem desqualifique ainda" in turno.ORIENTACAO_DOENCA_SEM_ACIDENTE


@pytest.mark.parametrize("pergunta", [
    "Nesse último emprego, você era registrado quando aconteceu?",
    "Você estava trabalhando registrado no seu último emprego quando sofreu o acidente?",
    "E nessa empresa onde foi o acidente, você chegou a ter carteira assinada?",
    "No dia do acidente você estava registrado no seu último emprego?"])
async def test_sim_a_pergunta_sobre_o_acidente_grava_o_vinculo(pergunta):
    for fala in ("Sim", "sim tava de carteira", "Sim, nunca trabalhei sem registro", "Sim registrado, não tinha carteira de motorista"):
        saida, _ = await roda([fala], resposta("Você recebeu auxílio-doença?"), etapa="sdr", fatos={"acidente_ano": 2021},
                              historico=[ia(pergunta)], extraidos=[("vinculo_na_data", "clt", fala)])
        assert saida.fatos_depois.get("vinculo_na_data") == "clt", fala
    ambigua = "Você estava empregado de carteira assinada ou já tinha saído antes do acidente?"
    saida, _ = await roda(["Sim"], resposta("Entendi. Qual das duas?"), etapa="sdr", fatos={"acidente_ano": 2021},
                          historico=[ia(ambigua)], extraidos=[("vinculo_na_data", "clt", "Sim")])
    assert "vinculo_na_data" not in saida.fatos_depois


async def test_regra_de_identidade_nao_some_do_prompt():
    assert not turno._MANDA_PERGUNTAR.search(turno.normalizar_texto(catalogo.REGRAS_DE_SITUACAO["identidade"]))
    fatos, historico = {}, [ia("Você recebeu auxílio-doença?")]
    for fala in ("você é robô?", "quem tá falando?", "Aqui é do INSS?", "é doutora mesmo?"):
        modelo, saida = await turno_com([fala], "Sou a Júlia, do escritório. Você recebeu auxílio-doença?", prod=AA, fatos=fatos,
                                        historico=historico)
        assert "Quem é você / doutor(a)" in conteudos(modelo)[0], fala
        fatos, historico = saida.fatos_depois, [*historico, lead(fala), ia(textos(saida)[-1])]


async def test_nao_entendi_com_a_explicacao_oferecida_nao_e_reprovado():
    oferece = {**resposta("Maravilha! Nós podemos te ajudar no seu caso.", CONVITE), "transferir_para": "closer"}
    _, saida = await turno_com(["Não tenho. Não entendi direito como funciona"], oferece, prod=AA, etapa="sdr", fatos=COMPLETA,
                               historico=[ia("Você já tem algum advogado cuidando desse pedido?")])
    assert "nao_entendeu" not in codigos(saida) and saida.etapa_depois == "closer"
