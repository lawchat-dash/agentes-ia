"""27/12: um escritório pediu a regra dele para o BPC (idoso a partir dos 64, renda até R$ 500 por pessoa, laudo com CID para
quem tem menos de 64). Vale só onde config.ajustes.triagem_bpc existe; para os outros nada muda."""
from __future__ import annotations

import pytest

from app import conferencia_desq, supervisor
from app.cerebro import catalogo, formatador, resposta_curta, situacoes, triagem_bpc, turno
from app.cerebro.extrator import normalizar
from app.cerebro.turno import normalizar_texto
from app.followup import agente as fu, estrategia
from tests.test_noite_motor_4 import codigos, conteudos, entrada, extrai, produto, resposta, textos, tipos
from app.modelo import ModeloFalso

REGRA = {"idade_idoso": 64, "renda_por_pessoa": 500, "laudo_com_cid": True}
SLUGS = ("bpc-loas-idoso-v2", "bpc-loas-geral-v2", "bpc-loas-autismo-v2")
CASA = produto("bpc-loas-idoso-v2", ajustes={"triagem_bpc": REGRA})
OUTROS = produto("bpc-loas-idoso-v2")
IDOSO = {"beneficiario_idade": 70, "recebe_beneficio": "nenhum", "pessoas_na_casa": 2, "renda_total_reais": 900, "tem_advogado_no_caso": "nao"}
DOENTE = {**IDOSO, "beneficiario_idade": 40, "condicao_saude": "esquizofrenia"}
SAIDA_RENDA = "Com a renda que vocês têm hoje, não conseguimos seguir com esse pedido agora."


def ia(texto):
    return {"autor": "você", "texto": texto}


def lead(texto):
    return {"autor": "lead", "texto": texto}


def com_destino(destino, *t, notificacao=""):
    return {**resposta(*t, notificacao=notificacao), "transferir_para": destino}


async def rodar(novas, respostas, fatos, prod=CASA, extracao=None, historico=None, etapa="sdr"):
    modelo = ModeloFalso({"extrator": extracao or extrai(), "etapa": list(respostas)})
    return await turno.processar(modelo, entrada(novas, etapa=etapa, prod=prod, fatos=fatos, historico=historico)), modelo


# ------------------------------------------------------------------------------------------------ a chave
def test_le_a_regra_e_ignora_o_que_nao_faz_sentido():
    r = triagem_bpc.da_config({"ajustes": {"triagem_bpc": REGRA}})
    assert (r.idade_idoso, r.renda_por_pessoa, r.laudo_com_cid, r.idade_propria) == (64, 500.0, True, True)
    for ruim in (None, {}, {"ajustes": None}, {"ajustes": {"triagem_bpc": []}}, {"ajustes": {"triagem_bpc": {}}},
                 {"ajustes": {"triagem_bpc": {"idade_idoso": "64", "renda_por_pessoa": -1, "laudo_com_cid": "sim"}}},
                 {"ajustes": {"triagem_bpc": {"idade_idoso": 30, "renda_por_pessoa": True}}}):
        assert triagem_bpc.da_config(ruim) is None


def test_so_vale_nos_bpc_novos():
    for slug in SLUGS:
        assert catalogo.triagem_bpc(produto(slug, ajustes={"triagem_bpc": REGRA}).config)
        assert catalogo.triagem_bpc(produto(slug).config) is None
    for slug in ("bpc-suspenso", "reativacao-bpc", "auxilio-acidente-v2", "salario-maternidade-v2"):
        p = produto(slug, ajustes={"triagem_bpc": REGRA})
        assert catalogo.triagem_bpc(p.config) is None and triagem_bpc.FATO not in p.fatos_de_qualificacao


def test_o_extrator_so_procura_o_laudo_neste_escritorio():
    assert triagem_bpc.FATO in CASA.fatos_de_qualificacao and triagem_bpc.FATO in CASA.guia_do_extrator()
    assert triagem_bpc.FATO not in OUTROS.fatos_de_qualificacao and triagem_bpc.FATO not in OUTROS.guia_do_extrator()
    assert CASA.validar_valor(triagem_bpc.FATO, "Não") == "nao" and CASA.validar_valor(triagem_bpc.FATO, "talvez") is None
    assert OUTROS.validar_valor(triagem_bpc.FATO, "nao") is None


# ------------------------------------------------------------------------------------------------ quem se qualifica
@pytest.mark.parametrize("idade, decide", [(10, True), (63, True), (64, False), (70, False), (None, False)])
def test_sem_laudo_so_desqualifica_quem_nao_tem_64(idade, decide):
    fatos = {**DOENTE, "beneficiario_idade": idade, triagem_bpc.FATO: "nao"}
    assert bool(catalogo.motivo_de_desqualificar(CASA.config, fatos)) is decide
    assert catalogo.motivo_de_desqualificar(OUTROS.config, fatos) is None
    assert catalogo.motivo_de_desqualificar(CASA.config, {**fatos, triagem_bpc.FATO: "nao_sabe"}) is None


@pytest.mark.parametrize("renda, pessoas, casa, outros", [
    (0, 2, "qualifica", "qualifica"), (1000, 2, "qualifica", "qualifica"), (1002, 2, "acima", "qualifica"),
    (1600, 2, "acima", "qualifica"), (1900, 2, "acima", "gastos"), (3000, 2, "acima", "acima")])
def test_limite_de_500_por_pessoa(renda, pessoas, casa, outros):
    fatos = {"renda_total_reais": renda, "pessoas_na_casa": pessoas}
    assert turno._faixa_da_renda_bpc(CASA, fatos) == casa and turno._faixa_da_renda_bpc(OUTROS, fatos) == outros


def test_linha_da_renda_do_escritorio():
    acima = turno._linha_da_renda_bpc(CASA, {"renda_total_reais": 1600, "pessoas_na_casa": 2})
    assert "R$ 800.00" in acima and "ACIMA" in acima and "não pergunte gastos" in acima and "desqualifique pela renda" in acima
    dentro = turno._linha_da_renda_bpc(CASA, {"renda_total_reais": 900, "pessoas_na_casa": 2})
    assert "dentro do limite" in dentro and "laudo com CID" in dentro
    conferir = {"renda_total_reais": 1600, "pessoas_na_casa": 2, "renda_a_conferir": "sim"}
    assert turno._linha_da_renda_bpc(CASA, conferir) == turno.LINHA_RENDA_A_CONFERIR          # a equipe confere, como em todos


@pytest.mark.parametrize("idade, casa, outros", [(62, False, False), (63, False, True), (64, True, True), (65, False, False)])
def test_quem_ainda_nao_fez_65(idade, casa, outros):
    fatos = {**IDOSO, "beneficiario_idade": idade}
    assert turno._fechamento_futuro_bpc(CASA, fatos) is casa and turno._fechamento_futuro_bpc(OUTROS, fatos) is outros


def test_64_com_renda_acima_ou_ja_recebendo_nao_segue():
    for extra in ({"renda_total_reais": 1600}, {"recebe_beneficio": "aposentadoria"}, {"tem_advogado_no_caso": "sim"}):
        assert not turno._fechamento_futuro_bpc(CASA, {**IDOSO, "beneficiario_idade": 64, **extra})


def test_regra_so_com_a_renda_deixa_a_idade_como_em_todos():
    so_renda = produto("bpc-loas-idoso-v2", ajustes={"triagem_bpc": {"renda_por_pessoa": 500}})
    assert turno._fechamento_futuro_bpc(so_renda, {**IDOSO, "beneficiario_idade": 63})
    assert turno._orientacao_fechamento_futuro(None, turno._triagem(so_renda)) == turno.ORIENTACAO_FECHAMENTO_FUTURO
    assert turno._faixa_da_renda_bpc(so_renda, {"renda_total_reais": 1600, "pessoas_na_casa": 2}) == "acima"
    assert triagem_bpc.FATO not in so_renda.fatos_de_qualificacao


# ------------------------------------------------------------------------------------------------ perguntas
def test_laudo_perguntado_so_a_quem_precisa_dele():
    e = entrada(["tem sim"], prod=CASA, fatos=DOENTE)
    assert triagem_bpc.FALTA_O_LAUDO in turno._falta_antes_do_closer_bpc(CASA, DOENTE, e)
    assert triagem_bpc.FALTA_O_LAUDO not in turno._falta_antes_do_closer_bpc(CASA, {**DOENTE, triagem_bpc.FATO: "sim"}, e)
    for idade in (64, 70):
        assert not turno._falta_antes_do_closer_bpc(CASA, {**IDOSO, "beneficiario_idade": idade}, e)
    assert not turno._falta_antes_do_closer_bpc(OUTROS, DOENTE, e)
    ja = entrada(["não sei dizer"], prod=CASA, fatos=DOENTE, historico=[ia(triagem_bpc.PERGUNTA_DO_LAUDO)])
    assert not turno._falta_antes_do_closer_bpc(CASA, DOENTE, ja)             # respondeu: a equipe confere, sem laço


def test_pergunta_que_falta_e_a_do_escritorio():
    e = entrada(["oi"], prod=CASA, fatos=DOENTE)
    assert turno._laudo_ou_cadunico_faltando(e, DOENTE, CASA) == triagem_bpc.PERGUNTA_DO_LAUDO
    assert turno._laudo_ou_cadunico_faltando(e, DOENTE, OUTROS) == turno.PERGUNTA_DO_LAUDO
    com_64 = {**DOENTE, "beneficiario_idade": 64}
    assert turno._laudo_ou_cadunico_faltando(e, com_64, CASA) == turno.PERGUNTA_DO_CADUNICO
    assert turno._laudo_ou_cadunico_faltando(e, com_64, OUTROS) == turno.PERGUNTA_DO_LAUDO


@pytest.mark.parametrize("pergunta, fala, esperado", [
    (triagem_bpc.PERGUNTA_DO_LAUDO, "Não", "nao"), (triagem_bpc.PERGUNTA_DO_LAUDO, "Sim", "sim"),
    ("Ele já tem laudo médico com o CID?", "Sim", "sim"), ("Quanto tempo faz que saiu o laudo?", "Sim", None),
    ("Quer mandar uma foto do laudo que você tem?", "Não", None)])
def test_resposta_curta_ao_laudo(pergunta, fala, esperado):
    achados = resposta_curta.resolver([ia(pergunta)], [fala], {triagem_bpc.FATO, "recebe_beneficio"}, normalizar)
    assert next((a.valor for a in achados if a.chave == triagem_bpc.FATO), None) == esperado
    assert not [a for a in resposta_curta.resolver([ia(pergunta)], [fala], {"recebe_beneficio"}, normalizar) if a.chave == triagem_bpc.FATO]


@pytest.mark.parametrize("fala, dispensa", [("não", True), ("ainda não", True), ("não tem", True), ("tenho sim", False), ("sim, tenho", False)])
def test_confirmacao_do_laudo_e_pergunta_negativa(fala, dispensa):
    pergunta = "Só pra confirmar: " + triagem_bpc.PERGUNTA_DO_MOTIVO
    e = entrada([fala], prod=CASA, fatos=DOENTE, historico=[ia(pergunta)])
    saida = turno.Saida(fatos_depois={**DOENTE, **({triagem_bpc.FATO: "nao"} if dispensa else {})})
    assert (turno._desqualificacao_sem_motivo(e, CASA, saida, "desqualificado") is None) is dispensa


def test_ainda_nao_so_confirma_pergunta_negativa_de_verdade():
    assert turno._confirmou_a_trava("ainda nao", normalizar_texto("Só pra confirmar: você ainda não tem o laudo?"), True)
    assert not turno._confirmou_a_trava("ainda nao", normalizar_texto("Só pra confirmar: você ainda não tem o laudo?"))   # os outros
    assert not turno._confirmou_a_trava("ainda nao", normalizar_texto("Você já tem advogado cuidando do pedido ou ainda não?"))


# ------------------------------------------------------------------------------------------------ textos
def test_64_anos_ou_mais_nao_vira_65_neste_escritorio():
    frase = "Aqui a gente faz o contrato de quem tem 64 anos ou mais."
    assert "64 anos ou mais" in formatador.limpar(frase, 64) and "65 anos ou mais" in formatador.limpar(frase)


def test_quem_quer_esperar_a_idade():
    regra = turno._triagem(CASA)
    casa = situacoes.linha_idade_do_bpc({"beneficiario_idade": 63}, ["vou esperar completar 65"], regra)
    assert "começa aos 64" in casa and "laudo médico com o CID" in casa
    assert situacoes.linha_idade_do_bpc({"beneficiario_idade": 64}, ["vou esperar completar 65"], regra) is None
    assert "a partir dos 65" in situacoes.linha_idade_do_bpc({"beneficiario_idade": 60}, ["vou esperar completar 65"])


def test_quem_confere_recebe_a_regra_e_a_conta():
    fatos = {**DOENTE, triagem_bpc.FATO: "nao", "renda_total_reais": 1200}
    regras = supervisor.regras_da_troca(CASA.config, fatos)
    assert "REGRA DESTE ESCRITÓRIO" in regras and "R$ 500" in regras and "renda por pessoa: R$ 600.00" in regras
    assert "REGRA DESTE ESCRITÓRIO" not in supervisor.regras_da_troca(OUTROS.config, fatos)
    assert supervisor.regras_da_troca(OUTROS.config, fatos) == supervisor.conta_do_sistema(fatos)
    falas = [{"autor": "lead", "texto": "oi"}]
    assert regras in conferencia_desq.conteudo("BPC", falas, regras)
    assert conferencia_desq.conteudo("BPC", falas).startswith("BENEFÍCIO DO AGENTE: BPC\n\nCONVERSA")


def test_lembrete_pode_falar_do_laudo_so_de_quem_depende_dele():
    toque = fu.Toque(passo=0, total=5, familia="bpc_idoso", laudo_decide=True)
    fala, conversa = ["Conseguiu pegar o laudo com o médico?"], [ia("Vocês já têm o laudo médico?"), lead("não tenho")]
    assert "documento" not in str(fu.problema_da_mensagem(fala, conversa, "", toque) or "")
    assert "seguir sem ele" in str(fu.problema_da_mensagem(fala, conversa, "", fu.Toque(passo=0, total=5, familia="bpc_idoso")))
    assert "laudo médico com o CID" in estrategia.resposta_da_duvida("precisa de laudo", "sdr", "bpc_idoso", True)
    assert "papel nenhum" in estrategia.resposta_da_duvida("precisa de laudo", "sdr", "bpc_idoso")


# ------------------------------------------------------------------------------------------------ na conversa
async def test_64_anos_nao_e_dispensado_nem_vai_para_a_equipe():
    fatos = {"beneficiario_relacao": "irma"}
    dispensa = com_destino("desqualificado", "Para o BPC do idoso, é preciso ter 65 anos ou mais. Por isso, agora não conseguimos seguir.")
    segue = resposta("Com 64 anos já dá para começar: o contrato fica pronto agora e o pedido entra quando ela completar 65.",
                     "Ela já recebe algum benefício do INSS hoje?")
    saida, modelo = await rodar(["ela tem 64 anos"], [dispensa, segue, segue], fatos, extracao=extrai(("beneficiario_idade", 64, "64 anos")),
                                historico=[ia("Quantos anos ela tem?")])
    assert "fechamento_futuro_desqualificado" in codigos(saida) and saida.etapa_depois == "sdr"
    assert "completar 65" in " ".join(textos(saida)) and "analise_humana" not in str(saida.sinais) + str(tipos(saida))
    assert "já dá para começar" in conteudos(modelo)[0]


async def test_64_anos_com_ia_teimosa_segue_sem_equipe():
    dispensa = com_destino("desqualificado", "Para o BPC do idoso, é preciso ter 65 anos ou mais. Agora não conseguimos seguir.")
    saida, _ = await rodar(["ela tem 64 anos"], [dispensa] * 4, {"beneficiario_relacao": "irma"},
                           extracao=extrai(("beneficiario_idade", 64, "64 anos")), historico=[ia("Quantos anos ela tem?")])
    assert saida.etapa_depois == "sdr"
    assert "analise_humana" not in str(saida.sinais) and "fechamento_futuro" in tipos(saida), (textos(saida), tipos(saida))
    fala = " ".join(textos(saida))
    assert "Com 64 anos já dá para começar" in fala and "é preciso ter 65" not in fala and textos(saida)[-1].endswith("?")


async def test_sem_laudo_dito_com_a_palavra_dispensa_na_hora():
    fim = com_destino("desqualificado", "Pra esse pedido, o primeiro passo é o laudo médico com o CID. Assim que tiver, me chama aqui.")
    saida, _ = await rodar(["não tenho laudo ainda"], [fim, fim], DOENTE, extracao=extrai((triagem_bpc.FATO, "nao", "não tenho laudo ainda")),
                           historico=[ia(triagem_bpc.PERGUNTA_DO_LAUDO)])
    assert saida.etapa_depois == "desqualificado", (textos(saida), codigos(saida))


async def test_nao_seco_confirma_uma_vez_e_depois_dispensa():
    fim = com_destino("desqualificado", "Pra esse pedido, o primeiro passo é o laudo médico com o CID. Assim que tiver, me chama aqui.")
    pergunta = resposta("Só pra confirmar: vocês ainda não têm nenhum laudo ou relatório médico, nem antigo?")
    saida, _ = await rodar(["Não"], [fim, pergunta, pergunta], DOENTE, historico=[ia(triagem_bpc.PERGUNTA_DO_LAUDO)])
    assert saida.etapa_depois == "sdr" and "laudo" in " ".join(textos(saida)), (textos(saida), codigos(saida))
    fatos = {**DOENTE, triagem_bpc.FATO: "nao"}
    saida, _ = await rodar(["ainda não"], [fim, fim], fatos, historico=[
        ia(triagem_bpc.PERGUNTA_DO_LAUDO), lead("Não"), ia("Só pra confirmar: vocês ainda não têm nenhum laudo ou relatório médico, nem antigo?")])
    assert saida.etapa_depois == "desqualificado", (textos(saida), codigos(saida))


async def test_closer_sem_saber_do_laudo_pergunta_antes():
    passa = com_destino("closer", FRASE_CLOSER := "Maravilha! Nós podemos te ajudar no seu caso.")
    saida, _ = await rodar(["não tenho advogado"], [passa] * 4, DOENTE, historico=[ia("Você já tem advogado cuidando desse pedido?")])
    assert saida.etapa_depois == "sdr" and triagem_bpc.PERGUNTA_DO_LAUDO in textos(saida) and FRASE_CLOSER not in textos(saida)
    com_laudo = {**DOENTE, triagem_bpc.FATO: "sim"}
    saida, _ = await rodar(["não tenho advogado"], [passa] * 4, com_laudo, historico=[ia("Você já tem advogado cuidando desse pedido?")])
    assert saida.etapa_depois == "closer", (textos(saida), codigos(saida))


async def test_renda_acima_confirma_uma_vez_e_dispensa_sem_dizer_o_limite():
    acima = {**IDOSO, "renda_total_reais": 1600}
    fim = com_destino("desqualificado", SAIDA_RENDA)
    pergunta = resposta("Só pra confirmar: na casa entram uns R$ 1.600 por mês, é isso?")
    saida, _ = await rodar(["meu marido ganha 1600"], [fim, pergunta, pergunta], acima, historico=[ia("Quem trabalha na casa?")])
    assert saida.etapa_depois == "sdr", (textos(saida), codigos(saida))
    saida, _ = await rodar(["sim, é isso"], [fim, fim, fim], acima, historico=[ia("Só pra confirmar: na casa entram uns R$ 1.600 por mês, é isso?")])
    assert saida.etapa_depois == "desqualificado" and "limite" not in " ".join(textos(saida)), (textos(saida), codigos(saida))


async def test_ia_teimosa_no_limite_sai_com_a_frase_do_escritorio():
    acima = {**IDOSO, "renda_total_reais": 1600}
    for texto in ("A renda da família passa do limite do BPC, então não dá para seguir agora.",
                  "Pelas regras atuais, o caso não se enquadra para o BPC. Se a situação mudar, é só me chamar."):
        saida, _ = await rodar(["sim, é isso"], [com_destino("desqualificado", texto)] * 4, acima,
                               historico=[ia("Só pra confirmar: na casa entram uns R$ 1.600 por mês, é isso?")])
        assert saida.etapa_depois == "desqualificado" and textos(saida)[-1] == triagem_bpc.FALA_DA_RENDA, (textos(saida), tipos(saida))


async def test_dispensa_por_outro_motivo_nao_culpa_a_renda():
    fatos = {"beneficiario_relacao": "proprio", "beneficiario_idade": 50, "condicao_saude": "nenhuma"}
    fim = com_destino("desqualificado", "Pelas regras atuais, o caso não se enquadra para o BPC. Se a situação mudar, é só me chamar.")
    saida, modelo = await rodar(["não, só preciso de ajuda mesmo"], [fim] * 4, fatos, historico=[
        ia("Você tem alguma condição de saúde ou deficiência?"), lead("não"), ia("Tem alguma dificuldade no dia a dia, como dor que volta?")])
    assert triagem_bpc.SEM_FALAR_DO_LIMITE not in " ".join(conteudos(modelo)) and triagem_bpc.FALA_DA_RENDA not in textos(saida)


async def test_64_anos_no_closer_continua_no_closer():
    dispensa = com_destino("desqualificado", "O BPC é a partir dos 65 anos, então agora não dá.")
    saida, _ = await rodar(["ela tem 64 anos na verdade"], [dispensa] * 4, {**IDOSO, "beneficiario_idade": 64}, etapa="closer",
                           extracao=extrai(("beneficiario_idade", 64, "64 anos")), historico=[ia("Conseguiu entender como funciona o benefício?")])
    fala = " ".join(textos(saida))
    assert saida.etapa_depois == "closer" and "já dá para começar" in fala and "analise_humana" not in str(saida.sinais)


async def test_renda_dentro_nao_e_dispensada_pela_renda():
    fim = com_destino("desqualificado", SAIDA_RENDA)
    segue = resposta("Entendi. Você já tem advogado cuidando desse pedido?")
    fatos = {k: v for k, v in IDOSO.items() if k != "tem_advogado_no_caso"}
    saida, _ = await rodar(["só o Bolsa Família e um bico"], [fim, segue, segue], fatos, historico=[ia("Quem trabalha na casa?")])
    assert "renda_nao_desqualifica" in codigos(saida) and saida.etapa_depois == "sdr"


async def test_nao_pergunta_gastos_neste_escritorio():
    gastos = resposta("Vocês têm algum gasto fixo com remédio ou tratamento que o SUS não cobre?")
    segue = resposta("Só pra confirmar: na casa entram uns R$ 1.600 por mês, é isso?")
    saida, _ = await rodar(["1600"], [gastos, segue, segue], {**IDOSO, "renda_total_reais": 1600}, historico=[ia("Quanto entra por mês?")])
    assert "gastos_com_renda_que_qualifica" in codigos(saida) and "gasto" not in " ".join(textos(saida))


async def test_sem_a_chave_64_anos_continua_com_a_equipe():
    dispensa = com_destino("desqualificado", "Para o BPC do idoso, é preciso ter 65 anos ou mais. Agora não conseguimos seguir.")
    saida, modelo = await rodar(["ela tem 64 anos"], [dispensa] * 4, {"beneficiario_relacao": "irma"}, prod=OUTROS,
                                extracao=extrai(("beneficiario_idade", 64, "64 anos")), historico=[ia("Quantos anos ela tem?")])
    assert saida.etapa_depois == "sdr" and "neste escritório já dá para começar" not in conteudos(modelo)[0]
    assert "equipe" in " ".join(textos(saida)).lower() or "fechamento_futuro" in tipos(saida)


# ------------------------------------------------------------------------------------------------ revisão de 28/12
@pytest.mark.parametrize("condicao, sem", [("nenhuma", True), ("não tem doença", True), ("nada de problema de saúde", True), ("saudável", True),
                                           ("tem problema de saúde", False), ("não tem uma perna", False), ("autismo", False), ("", False)])
def test_sem_doenca_so_quando_o_lead_negou(condicao, sem):
    assert triagem_bpc.sem_doenca({"condicao_saude": condicao}) is sem
    motivo = catalogo.motivo_de_desqualificar(CASA.config, {**IDOSO, "beneficiario_idade": 50, "condicao_saude": condicao})
    assert (motivo == ("condicao_saude", condicao)) is sem
    assert catalogo.motivo_de_desqualificar(CASA.config, {**IDOSO, "condicao_saude": condicao}) is None
    assert catalogo.motivo_de_desqualificar(OUTROS.config, {**IDOSO, "beneficiario_idade": 50, "condicao_saude": condicao}) is None


def test_renda_acima_e_motivo_so_neste_escritorio():
    fatos = {**IDOSO, "renda_total_reais": 1400}
    assert catalogo.motivo_de_desqualificar(CASA.config, fatos) == ("renda_total_reais", 1400)
    for outro in ({"renda_a_conferir": "sim"}, {"recebe_beneficio": "auxilio_doenca"}, {"renda_total_reais": 1000}):
        assert catalogo.motivo_de_desqualificar(CASA.config, {**fatos, **outro}) is None
    assert catalogo.motivo_de_desqualificar(OUTROS.config, fatos) is None


@pytest.mark.parametrize("fala, esperado", [("Tenho sim", "sim"), ("Sim", None), ("Não", "nao")])
def test_resposta_a_pergunta_negativa_do_laudo(fala, esperado):
    achados = resposta_curta.resolver([ia("Vocês ainda não têm nenhum laudo ou relatório?")], [fala], {triagem_bpc.FATO}, normalizar)
    assert next((a.valor for a in achados if a.chave == triagem_bpc.FATO), None) == esperado


def test_nao_a_pergunta_da_doenca_nao_vira_nao_recebe_beneficio():
    pergunta = [ia("O benefício seria por causa de alguma doença ou deficiência?")]
    casa = resposta_curta.resolver(pergunta, ["Não"], {"recebe_beneficio", "condicao_saude", triagem_bpc.FATO}, normalizar)
    assert [(a.chave, a.valor) for a in casa] == [("condicao_saude", "nenhuma")]


def test_pergunta_a_idade_antes_do_closer():
    fatos = {k: v for k, v in IDOSO.items() if k != "beneficiario_idade"}
    assert turno._falta_antes_do_closer_bpc(CASA, fatos)[0] == triagem_bpc.FALTA_A_IDADE
    assert triagem_bpc.FALTA_A_IDADE not in turno._falta_antes_do_closer_bpc(OUTROS, fatos)


def test_so_doenca_comum_sem_laudo_e_dispensa_e_nao_equipe():
    fatos = {**DOENTE, "condicao_saude": "pressão alta"}
    assert turno._bpc_para_equipe(CASA, fatos) and not turno._bpc_para_equipe(CASA, {**fatos, triagem_bpc.FATO: "nao"})


@pytest.mark.parametrize("fala, volta", [("Saiu o laudo", True), ("Completei 64 anos", True), ("Meu marido perdeu o emprego", True),
                                         ("Vou pegar o laudo", False), ("Quando completar eu chamo", False), ("Obrigado", False)])
def test_dispensado_volta_com_o_que_faltava(fala, volta):
    assert triagem_bpc.voltou_com_novidade([fala]) is volta


async def test_limite_nao_sai_nem_quando_o_lead_pergunta():
    saida, _ = await rodar(["Qual o limite de renda?"], [com_destino("", "O limite é R$ 500 por pessoa.", "Quem trabalha na casa?")] * 4, IDOSO)
    assert "500" not in " ".join(textos(saida)) and "limite" not in " ".join(textos(saida)).lower()


@pytest.mark.parametrize("mudanca", [{"beneficiario_idade": 40, triagem_bpc.FATO: "nao"}, {"renda_total_reais": 1400}])
async def test_contrato_nao_sai_fora_da_regra(mudanca):
    fatos = {**IDOSO, "condicao_saude": "esquizofrenia", "aceite_honorarios": "sim", **mudanca}
    r = {**com_destino("", "Estou gerando o seu contrato."), "ferramenta": "zapsign"}
    saida, _ = await rodar(["Sim, tudo certo"], [r] * 4, fatos, etapa="contratos", historico=[ia("Os dados estão certos?")])
    assert saida.motivo != "dados_confirmados"
