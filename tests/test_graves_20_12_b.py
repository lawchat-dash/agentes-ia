"""Auditoria de 20/12, erros graves, frente B: carteira "antes" lida como "na data", doença sem acidente escondida pelo nome
do benefício, quem ainda recebe auxílio-doença, outro benefício pedido e recusa sem motivo. Falas reais dos leads."""
from __future__ import annotations

import pytest

from app import conferencia_desq
from app.cerebro import catalogo, resposta_curta, turno
from app.cerebro.extrator import normalizar
from tests.test_noite_motor_4 import conteudos, entrada, extrai, produto, resposta, textos, turno_com

AA = produto("auxilio-acidente-v2")
PERIODO = catalogo.carregar({"catalogo": {"slug": "auxilio-acidente-v2", "portao_de_fatos": False, "papeis": {
    "sdr": {"destinos": ["periododegraca", "closer", "desqualificado"]}, "periododegraca": {"destinos": ["closer", "desqualificado"]},
    "closer": {}, "contratos": {}, "desqualificado": {}}}})
ANUNCIO = "Olá! Vi o anúncio sobre o auxílio-acidente e gostaria de saber mais."
CHAVES = {"vinculo_na_data", "ja_foi_clt", "contribuiu_por_conta_propria", "sequela", "auxilio_doenca"}


def ia(t):
    return {"autor": "você", "texto": t}


def lead(t):
    return {"autor": "lead", "texto": t}


def ent(novas, historico=(), **extra):
    return entrada(novas, prod=AA, historico=list(historico) or [ia("Olá!")], **extra)


def passa(texto, destino):
    return {**resposta(texto), "transferir_para": destino}


def curta(pergunta, fala):
    return [(r.chave, r.valor) for r in resposta_curta.resolver([ia(pergunta)], [fala], CHAVES, normalizar)]


def eventos(saida):
    return {e["tipo"] for e in saida.eventos}


# ---------------------------------------------------------------- 2a069e09: carteira ANTES não é carteira NA DATA
@pytest.mark.parametrize("pergunta", [
    "Antes desse acidente, você já tinha trabalhado com carteira assinada?",
    "Antes do acidente, você chegou a trabalhar de carteira assinada?",
    "Você já trabalhou de carteira assinada antes do acidente?"])
@pytest.mark.parametrize("fala, valor", [("Sim", "sim"), ("Não", "nao"), ("não lembro", "nao_sabe")])
def test_carteira_antes_do_acidente(pergunta, fala, valor):
    assert curta(pergunta, fala) == [("ja_foi_clt", valor)]


@pytest.mark.parametrize("pergunta", [
    "Você tinha carteira assinada na data do acidente ou já havia trabalhado registrado antes?",
    "Qual foi a última vez que você trabalhou de carteira assinada antes do acidente?"])
def test_pergunta_mista_ou_de_data_nao_grava_nada(pergunta):
    assert curta(pergunta, "Sim") == [] and curta(pergunta, "Não") == []


@pytest.mark.parametrize("pergunta", [
    "Na época do acidente, você trabalhava de carteira assinada?",
    "Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu?",
    "Na época do acidente, você trabalhava registrado ou havia trabalhado registrado nos 12 meses anteriores?"])
def test_carteira_na_data_continua_clt(pergunta):
    assert curta(pergunta, "Sim") == [("vinculo_na_data", "clt")]


def _clt(historico, novas):
    saida = turno.Saida(fatos_novos=[{"chave": "vinculo_na_data", "valor": "clt", "trecho": novas[0], "fonte": "extrator"}],
                        fatos_depois={"vinculo_na_data": "clt"})
    turno._vinculo_sem_confirmacao(ent(novas, historico), saida)
    return saida.fatos_depois.get("vinculo_na_data")


def test_sim_solto_nao_desfaz_o_nao_era_registrado():
    negou = [lead("Cai do caminhão\nNão era registrado"), ia("Você pagava o INSS por conta própria?")]
    assert _clt(negou, ["Sim"]) is None
    assert _clt([ia("Antes do acidente, você chegou a trabalhar de carteira assinada?")], ["Sim"]) is None
    # O contrário: com palavras, ou "sim" à pergunta da data, o vínculo vale.
    assert _clt(negou, ["Eu era registrado sim"]) == "clt"
    assert _clt([*negou[:1], ia("Na época do acidente, você trabalhava de carteira assinada?")], ["Sim"]) == "clt"
    assert _clt([ia("Você estava registrado quando o acidente aconteceu?")], ["Sim"]) == "clt"
    saida = turno.Saida(fatos_depois={})
    turno._clt_pelo_sim(ent(["Sim, na empresa de ônibus"], [ia("Antes do acidente, você chegou a trabalhar de carteira assinada?")]), saida)
    assert "vinculo_na_data" not in saida.fatos_depois


async def test_periodo_de_graca_nao_acaba_com_o_registro_negado():
    async def linhas(fala):
        modelo, _ = await turno_com(["Tudo"], prod=PERIODO, etapa="periododegraca", fatos={"vinculo_na_data": "clt", "nome": "Marcio"},
                                    historico=[lead(fala), ia("Vou confirmar seu vínculo com o INSS, tudo bem?")])
        return conteudos(modelo)[0]
    assert turno.LINHA_CLT_NO_PERIODO not in await linhas("Não era registrado")
    assert turno.LINHA_CLT_NO_PERIODO in await linhas("Estou desempregado hoje")


async def test_sim_de_carteira_antes_leva_a_conta_das_datas():
    _, saida = await turno_com(["Sim"], passa("Maravilha! Nós podemos te ajudar no seu caso.", "closer"), prod=PERIODO, etapa="periododegraca",
                               fatos={"acidente_ano": 1996, "sequela": "sim", "auxilio_doenca": "nao", "tem_advogado_no_caso": "nao",
                                      "documento_medico": "sim"},
                               historico=[lead("Não era registrado"),
                                          ia("Antes desse acidente, você já tinha trabalhado com carteira assinada?")])
    assert saida.fatos_depois.get("ja_foi_clt") == "sim" and "vinculo_na_data" not in saida.fatos_depois
    assert saida.etapa_depois == "periododegraca" and "última vez" in " ".join(textos(saida))


# ---------------------------------------------------------------- 435c1409 e c7d8f895: doença sem acidente
@pytest.mark.parametrize("fala", [
    "Sou Venezuela, 56 anos, sofro de hipertensão e um problema cardíaco",
    "Ela descobriu um câncer, fez cirurgia e ficou com sequelas. Não é acidente, não tem acidente",
    "é auxílio-doença, não é auxílio-acidente, ela teve um AVC"])
def test_nome_do_beneficio_nao_e_relato_de_acidente(fala):
    assert turno._doenca_sem_acidente(ent([fala], [lead(ANUNCIO), ia("Em que mês e ano aconteceu o acidente?")]))


@pytest.mark.parametrize("fala", [
    "tenho placa no joelho e problema de rim", "lesionei o ombro no trabalho, tenho marcapasso", "prensei o dedo na máquina, tenho problema de rim",
    "levei um tiro na perna e tive um infarto depois", "não foi acidente de trabalho, foi na rua, e tenho problema no coração",
    "hérnia de disco por carregar peso no serviço", "sofri um acidente e tenho problema cardíaco"])
def test_lesao_dita_de_outro_jeito_segue(fala):
    assert not turno._doenca_sem_acidente(ent([fala], [lead(ANUNCIO), ia("Como aconteceu?")]))


async def test_doenca_sem_acidente_pergunta_a_causa_uma_vez_e_nao_vai_ao_closer():
    historico = [lead(ANUNCIO), lead("Minha esposa descobriu um câncer de mama e ficou com sequela no braço"),
                 ia("Você já tem advogado cuidando desse pedido?")]
    fatos = {"acidente_ano": 2018, "vinculo_na_data": "clt", "sequela": "sim", "documento_medico": "sim"}
    sim = passa("Maravilha! Nós podemos te ajudar no seu caso.", "closer")
    _, saida = await turno_com(["nao"], sim, prod=AA, historico=historico, fatos=fatos)
    assert saida.etapa_depois == "sdr" and turno.PERGUNTA_DA_CAUSA in textos(saida)
    assert "Maravilha" not in " ".join(textos(saida))
    # Respondeu que veio do trabalho ou de uma queda: não prende.
    depois = [*historico, lead("nao"), ia(turno.PERGUNTA_DA_CAUSA)]
    assert not turno._doenca_sem_acidente(ent(["Sim, veio do trabalho"], depois))
    assert turno._doenca_sem_acidente(ent(["Não"], depois)) and turno._doenca_sem_acidente(ent(["Foi um câncer"], depois))
    _, saida = await turno_com(["Sim, teve uma queda"], sim, prod=AA, historico=depois,
                               fatos={**fatos, "tem_advogado_no_caso": "nao"})
    assert saida.etapa_depois == "closer"


# ---------------------------------------------------------------- 46590b15 e c7d8f895: quem ainda recebe
def _ainda(novas, historico=(), fatos=None):
    saida = turno.Saida(fatos_depois=dict(fatos or {}))
    return turno._ainda_recebe_auxilio_doenca(ent(novas, historico, fatos=fatos), AA, saida)


@pytest.mark.parametrize("fala", [
    "No momento estou afastado pelo INNS", "E eu estou afastado como auxílio doença, há 13 anos", "to afastada pelo INSS desde março"])
def test_afastado_pelo_inss_ainda_recebe(fala):
    assert _ainda([fala])


@pytest.mark.parametrize("fala", [
    "estou afastado, o INSS negou o benefício", "to afastado mas sem benefício", "ainda tava afastado pelo INSS quando me demitiram",
    "estou afastado pelo INSS mas cortaram meu pagamento", "Não estou afastado pelo INSS", "estou afastado do serviço",
    "eu já vi gente assim com menos problema que tá recebendo esse auxílio doença vitalício"])
def test_afastado_que_nao_recebe_e_beneficio_dos_outros(fala):
    assert not _ainda([fala])


def test_disse_que_nao_recebeu_vale_mais_que_a_fala_antiga():
    antiga = [lead("hoje eu recebo auxílio-doença"), ia("Ela recebeu auxílio-doença na época?")]
    assert not _ainda(["e como funciona?"], antiga, {"auxilio_doenca": "nao"})
    assert _ainda(["ainda estou encostado"], antiga, {"auxilio_doenca": "nao"})
    # A marca que veio depois do "não" não se perde no turno seguinte.
    assert _ainda(["ok"], antiga, {"auxilio_doenca": "nao", turno.MARCA_AINDA_RECEBE_AD: "sim"})
    assert _ainda(["conheço gente que conseguiu, mas eu ainda estou recebendo auxílio-doença"])


def test_relato_longo_com_nao_entendo_nao_e_nao_entendi_a_explicacao():
    pergunta = [ia("Conseguiu entender certinho como funciona o benefício?")]
    relato = ("E eu estou afastado como auxílio doença há 13 anos. No início eles me colocaram como um acidente de trabalho, aí "
              "mudaram para auxílio doença, não sei como. Como eu não entendo sobre esses direitos que eu tenho, eu estou afastado")
    assert not turno._nao_entendeu(ent([relato], pergunta))
    for fala in ("Não", "Eu não entendi", "não entendo disso", relato + ". Não entendi direito o áudio"):
        assert turno._nao_entendeu(ent([fala], pergunta)), fala
    assert "já estava coberto" in turno.ORIENTACAO_AINDA_RECEBE_AUXILIO_DOENCA


# ---------------------------------------------------------------- 4896f1b6: pediu o auxílio-doença e a equipe assume
async def test_ia_sabe_que_a_equipe_assume_o_outro_beneficio():
    prod = produto("auxilio-acidente-v2")
    historico = [ia("Você recebeu auxílio-doença quando esses sintomas começaram?")]
    fala = "Eu estou recebendo o auxílio doença até fevereiro. Daí eu quero arrumar um advogado pra fazer o pedido do auxílio doença"
    modelo, saida = await turno_com([fala], "Entendi o seu pedido de auxílio-doença.", prod=prod, historico=historico)
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_OUTRO_BENEFICIO_PEDIDO in conteudo and turno.ORIENTACAO_AINDA_RECEBE_AUXILIO_DOENCA not in conteudo
    assert catalogo.REGRAS_DE_SITUACAO["outro_assunto"] not in conteudo
    assert saida.fatos_depois.get(turno.MARCA_AINDA_RECEBE_AD) and saida.estado_lead == "pausado"
    # Só contar que recebe: segue o caso, com a orientação de sempre.
    modelo, saida = await turno_com(["hoje eu recebo auxílio-doença"], prod=prod, historico=historico)
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_OUTRO_BENEFICIO_PEDIDO not in conteudo and turno.ORIENTACAO_AINDA_RECEBE_AUXILIO_DOENCA in conteudo
    assert not saida.estado_lead


# ---------------------------------------------------------------- 6defc740: recusa inventada a quem adoeceu pelo trabalho
RECUSA = ("Analisei com atenção o que você nos contou e, neste momento, você não se enquadra nos critérios. Você contou que já teve "
          "várias negativas do INSS.")


@pytest.mark.parametrize("fala", [
    "passei a ter dor na coluna, meu problema foi devido ao trabalho pesado, pedi a CAT, fico recorrendo ao INSS com várias negativas",
    "Mas meu problema é devido o trabalho de 30 ano na mesma empresa"])
async def test_recusa_sem_motivo_a_quem_adoeceu_pelo_trabalho_nao_sai(fala):
    historico = [lead(ANUNCIO), ia("Me conta como aconteceu o acidente.")]
    _, saida = await turno_com([fala], passa(RECUSA, "desqualificado"), prod=AA, historico=historico)
    dito = " ".join(textos(saida))
    assert saida.etapa_depois == "sdr" and "enquadra" not in dito and "negativas" not in dito and "?" in dito
    assert "desqualificacao_recusada" in eventos(saida)
    # Uma vez por conversa: depois vale a decisão da IA.
    _, saida = await turno_com([fala], passa(RECUSA, "desqualificado"), prod=AA, historico=historico, fatos=dict(saida.fatos_depois))
    assert saida.etapa_depois == "desqualificado"


@pytest.mark.parametrize("fala, fatos", [
    ("trabalho na roça sem documento nenhum", {}), ("não foi devido ao trabalho, foi da idade", {}),
    ("foi acidente de trabalho", {"sequela": "nao"}), ("foi acidente de trabalho mas não quero mais, desisti", {})])
async def test_recusa_com_motivo_do_roteiro_continua(fala, fatos):
    historico = [ia("Me conta como aconteceu o acidente.")]
    _, saida = await turno_com([fala], passa(RECUSA, "desqualificado"), prod=AA, historico=historico, fatos=fatos)
    assert saida.etapa_depois == "desqualificado"


def test_pedido_negado_nao_encerra_no_texto_nem_na_conferencia():
    assert "Pedido negado ou cortado pelo INSS, mesmo várias vezes, não desqualifica" in catalogo.REGRA_AUXILIO_ACIDENTE
    regua = str(vars(conferencia_desq)).split("RÉGUA: AUXÍLIO-ACIDENTE")[1].split("RÉGUA: BPC")[0]
    assert "pedido negado ou benefício cortado" in regua.split("NÃO desqualifica")[1]


# ---------------------------------------------------------------- ea8a98af e af0234f6: texto das regras
def test_regras_do_parente_que_dirigia_e_da_explicacao_pelo_vinculo():
    regra = " ".join(catalogo.REGRA_AUXILIO_ACIDENTE.split())
    assert "O lead se feriu: o caso é dele, mesmo com parente dirigindo" in regra
    assert "se recebeu auxílio-doença, nunca diga que não estava protegido" in regra
    assert "já teve carteira antes → Período de Graça" in regra                       # a regra do dono de 10/12 fica
    guia = catalogo.GUIA_DA_QUALIFICACAO["acidentado_nome"]
    assert "parente que só dirigia" in guia and "meu filho Carlos caiu" in guia


# ---------------------------------------------------------------- 289c334c: dúvida não confirma o auxílio-acidente
@pytest.mark.parametrize("fala, fica", [
    ("Não tenho muito lembrança mais fui o auxílio apois a cirurgia", False), ("não sei se é esse auxílio", False),
    ("Sim, recebo o auxílio-acidente", True), ("recebo sim todo mês o auxílio", True)])
def test_duvida_tira_o_sim_do_extrator(fala, fica):
    pergunta = "Só pra eu não errar: o valor que você recebe do INSS é o auxílio-acidente?"
    saida = turno.Saida(fatos_novos=[{"chave": "ja_recebe_auxilio_acidente", "valor": "sim", "trecho": fala, "fonte": "extrator"}],
                        fatos_depois={"ja_recebe_auxilio_acidente": "sim"})
    turno._ja_recebe_era_auxilio_doenca(ent([fala], [lead(ANUNCIO), ia(pergunta)]), saida)
    assert ("ja_recebe_auxilio_acidente" in saida.fatos_depois) is fica


async def test_duvida_sem_a_marca_nao_desqualifica():
    fala = "Não tenho muito lembrança mais fui o auxílio apois a cirurgia"
    _, saida = await turno_com(
        [fala], passa("Como você já recebe o auxílio-acidente, não vamos conseguir seguir com esse pedido.", "desqualificado"), prod=AA,
        etapa="closer", fatos={"auxilio_doenca": "sim", "vinculo_na_data": "clt", "acidente_ano": 2025, "sequela": "sim"},
        historico=[lead("Eu recebo o auxílio incapacitado"), ia("Só pra eu não errar: o valor que você recebe do INSS é o auxílio-acidente?")],
        extracao=extrai(("ja_recebe_auxilio_acidente", "sim", fala)))
    assert saida.etapa_depois == "closer" and saida.fatos_depois.get("ja_recebe_auxilio_acidente") != "sim"
