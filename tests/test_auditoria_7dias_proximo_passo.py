"""Auditoria de 13 a 19/12 (1.756 leads), tema "próximo passo": "Tem mais alguma coisa sobre o seu caso que você queira me
contar?" (120 vezes) e "Posso seguir com o próximo passo do seu caso?" (63) saíam no lugar do passo que faltava. Falas dos
leads reais, nomes trocados."""
from __future__ import annotations

import pytest

from app.cerebro import turno
from app.modelo import ModeloFalso

CONVITE_AA = "Posso te explicar como funciona o Auxílio-Acidente?"
CONVITE_BPC = "Posso te explicar como funciona o BPC?"
AUDIO_HONORARIOS = "[mídia enviada: https://x/audio/04-honorarios.ogg]"
AUDIO_EXPLICACAO = "[mídia enviada: https://x/audio/03-como-funciona-o-beneficio.ogg]"
COMPLETO = {"acidente_ano": 2023, "auxilio_doenca": "sim", "sequela": "sim", "vinculo_na_data": "clt",
            "documento_medico": "sim", "tem_advogado_no_caso": "nao"}
BPC_COMPLETO = {"beneficiario_idade": 12, "condicao_saude": "autismo", "recebe_beneficio": "nenhum", "pessoas_na_casa": 6,
                "renda_total_reais": 1621, "tem_advogado_no_caso": "nao", "beneficiario_relacao": "filho"}
PERGUNTOU_ADVOGADO = "Você já tem advogado cuidando desse pedido?"


class _Auxilio:
    config = {"catalogo": {"slug": "auxilio-acidente-v2"}}


class _Bpc:
    config = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _reserva(produto, etapa, fatos, novas, historico=(), atuais=(), com_texto=True):
    e = turno.Entrada(escritorio="e", agente="Laura", etapa=etapa, novas=list(novas), fatos=dict(fatos),
                      historico=list(historico))
    return turno._pergunta_de_reserva(e, turno.Saida(fatos_depois=dict(fatos)), False, com_texto, produto, etapa, list(atuais))


# ------------------------------------------------------------------------------------------------ SDR
def test_tudo_respondido_convida():
    """Sousa & Costa 207131f8, Elson e65fd493: tudo respondido, sem motivo de desqualificar."""
    assert _reserva(_Auxilio(), "sdr", COMPLETO, ["Nao"], [_ia(PERGUNTOU_ADVOGADO)]) == CONVITE_AA
    cad = [_ia("Já tem laudo?"), _lead("sim"), _ia("A família tem o CadÚnico atualizado?"), _lead("tem")]
    assert _reserva(_Bpc(), "sdr", BPC_COMPLETO, ["Só quero saber se ele tem direito"], cad) == CONVITE_BPC


def test_bpc_pergunta_o_que_falta_antes_do_convite():
    """Elson 68280ae0 e fb00810e: faltavam o laudo e o CadÚnico."""
    assert _reserva(_Bpc(), "sdr", BPC_COMPLETO, ["sim"]) == turno.PERGUNTA_DO_LAUDO
    assert _reserva(_Bpc(), "sdr", BPC_COMPLETO, ["sim"], [_ia("Já tem laudo?")]) == turno.PERGUNTA_DO_CADUNICO
    idoso = {**BPC_COMPLETO, "beneficiario_idade": 70}
    assert _reserva(_Bpc(), "sdr", idoso, ["sim"]) == turno.PERGUNTA_DO_CADUNICO       # idoso não precisa de laudo
    proprio = {"beneficiario_relacao": "proprio"}
    assert _reserva(_Bpc(), "sdr", proprio, ["74 anos"]).startswith("Você já recebe algum benefício")


@pytest.mark.parametrize("extra", [
    {"aposentado": "sim"}, {"tem_advogado_no_caso": "sim"}, {"aposentadoria_pedida": "sim"},
    {"ja_recebe_auxilio_acidente": "sim"}, {"sequela": "nao"}, {turno.MARCA_DESQ_A_CONFIRMAR: "aposentado"},
    {turno.MARCA_SERVIDOR_SEM_REGIME: True}])
def test_com_motivo_de_desqualificar_nunca_convida(extra):
    for com_texto in (True, False):
        assert _reserva(_Auxilio(), "sdr", {**COMPLETO, **extra}, ["Não"], [_ia(PERGUNTOU_ADVOGADO)],
                        com_texto=com_texto) != CONVITE_AA


@pytest.mark.usefixtures("exige_documento")
def test_acidente_antigo_sem_documento_nao_convida():
    fatos = {**COMPLETO, "acidente_ano": 1998, "documento_medico": None}
    assert _reserva(_Auxilio(), "sdr", fatos, ["Não"]) == turno.PERGUNTA_DOCUMENTO_MEDICO
    perguntou = [_ia(turno.PERGUNTA_DOCUMENTO_MEDICO)]
    assert _reserva(_Auxilio(), "sdr", fatos, ["Talvez posso ir no hospital"], perguntou) == ""


def test_renda_acima_ou_fechamento_futuro_nao_convida():
    cad = [_ia("Já tem laudo?"), _ia("Tem o CadÚnico?")]
    assert _reserva(_Bpc(), "sdr", {**BPC_COMPLETO, "pessoas_na_casa": 1, "renda_total_reais": 2000}, ["ok"], cad) == ""
    assert _reserva(_Bpc(), "sdr", {**BPC_COMPLETO, "beneficiario_idade": 64, "condicao_saude": None}, ["ok"], cad) == ""


@pytest.mark.parametrize("fala, esperado", [
    ("Tinha um mas ele deu por encerrado", turno.PERGUNTA_ASSINOU_COM_ADVOGADO),          # Viana 45f5c908
    ("Advogada sumiu", turno.PERGUNTA_ASSINOU_COM_ADVOGADO),                              # Meire 1ae8603d
    ("Ainda não", CONVITE_AA), ("Não", CONVITE_AA), ("não tenho advogado", CONVITE_AA),   # Cláudio 8d51d9fd
    ("Nao.. Mas tenho outro beneficio tb", CONVITE_AA)])
def test_resposta_do_advogado_que_nao_virou_fato(fala, esperado):
    fatos = {k: v for k, v in COMPLETO.items() if k != "tem_advogado_no_caso"}
    assert _reserva(_Auxilio(), "sdr", fatos, [fala], [_ia(PERGUNTOU_ADVOGADO)]) == esperado


def test_por_conta_propria_nao_e_a_pergunta_do_advogado():
    fatos = {k: v for k, v in COMPLETO.items() if k != "tem_advogado_no_caso"}
    historico = [_ia("Você trabalhava por conta própria?"), _lead("não")]
    assert _reserva(_Auxilio(), "sdr", fatos, ["era registrado"], historico) == PERGUNTOU_ADVOGADO


@pytest.mark.parametrize("fala", [
    "Vou esperar pelo advogado do Estado, tá?", "Ok vou falar com ela", "Porq essa insistente toda", "Não quero mais",
    "Tem não,vou passar esse contato pra ela", "Ainda estou decidindo"])
def test_recusa_ou_vai_pensar_nao_recebe_pergunta(fala):
    """Elson 6d433465, 1736b722 e 91b14a94, Fernando 3c97bf49."""
    for etapa in ("sdr", "closer"):
        assert _reserva(_Auxilio(), etapa, COMPLETO, [fala]) == "", (etapa, fala)
        assert _reserva(_Auxilio(), etapa, COMPLETO, [fala], com_texto=False) == turno.TEXTO_SEM_PRESSA


# ------------------------------------------------------------------------------------------------ Período de Graça
def test_periodo_de_graca_pergunta_a_saida_do_emprego():
    """Cleyton aa0d7a99, Cláudio 18c77ff0, Sousa & Costa 55dc33e0."""
    fatos = {"vinculo_na_data": "empregado_sem_registro", "acidente_ano": 2022, "sequela": "sim"}
    sim_ou_nao = [_ia("Douglas, antes do acidente, você chegou a trabalhar de carteira assinada?")]
    assert _reserva(_Auxilio(), "periododegraca", fatos, ["Em outro serviço sim"], sim_ou_nao) == \
        turno.PERGUNTA_SAIDA_DO_PERIODO
    assert _reserva(_Auxilio(), "sdr", {**fatos, "auxilio_doenca": "nao", "tem_advogado_no_caso": "nao"}, ["Não"]) == \
        turno.PERGUNTA_SAIDA_DO_PERIODO
    # nunca teve carteira: a data não se pergunta
    assert turno.PERGUNTA_SAIDA_DO_PERIODO != _reserva(_Auxilio(), "periododegraca", fatos, ["Não, nunca"], sim_ou_nao)
    # já perguntou e o lead respondeu outra coisa: uma vez mais, com outras palavras, e só
    perguntou = [_ia(turno.PERGUNTA_SAIDA_DO_PERIODO)]
    assert _reserva(_Auxilio(), "periododegraca", fatos, ["MDJ Terceirizada"], perguntou) == turno.PERGUNTA_ANO_DA_SAIDA
    assert _reserva(_Auxilio(), "periododegraca", fatos, ["de Içara"], perguntou + [_ia(turno.PERGUNTA_ANO_DA_SAIDA)]) == ""


def test_periodo_de_graca_coberto_convida_e_fora_nao():
    fatos = {"vinculo_na_data": "desempregado", "sequela": "sim", "acidente_ano": 2022, "acidente_mes": 5, "demissao_ano": 2022,
             "demissao_mes": 2, "seguro_desemprego": "sim", "tem_advogado_no_caso": "nao", "documento_medico": "sim"}
    assert _reserva(_Auxilio(), "periododegraca", fatos, ["sim"]) == CONVITE_AA
    assert _reserva(_Auxilio(), "periododegraca", {**fatos, "demissao_ano": 2005}, ["sim"]) != CONVITE_AA


# ------------------------------------------------------------------------------------------------ Closer
def _closer(novas, historico=(), atuais=(), fatos=COMPLETO, produto=None):
    return _reserva(produto or _Auxilio(), "closer", fatos, novas, historico, atuais)


def test_closer_anda_etapa_por_etapa_sem_repetir():
    audio = {"tipo": "midia", "url": "https://x/audio/03-como-funciona-o-beneficio.ogg"}
    honor = {"tipo": "midia", "url": "https://x/audio/04-honorarios.ogg"}
    assert _closer(["So precisava de um advogado"], [_ia(CONVITE_AA)], [audio]) == turno.PERGUNTA_ENTENDEU_O_BENEFICIO
    explicou = [_ia(CONVITE_AA), _lead("sim"), _ia(AUDIO_EXPLICACAO), _ia("Conseguiu entender como o benefício funciona?")]
    assert _closer(["Sim"], explicou) == turno.PERGUNTA_DOS_HONORARIOS                      # Elson d81f7c19 e 9f621a52
    lista = [{"tipo": "texto", "texto": "✅ Pode ter retroativo de até 5 anos"}]
    assert _closer(["Sim"], explicou, lista) == "Faz sentido pra você?"
    assert _closer(["Pode"], explicou + [_ia(turno.PERGUNTA_DOS_HONORARIOS)], [honor]) == \
        turno.PERGUNTA_ENTENDEU_OS_HONORARIOS
    cobrou = explicou + [_ia(AUDIO_HONORARIOS), _ia(turno.PERGUNTA_ENTENDEU_OS_HONORARIOS)]
    assert _closer(["Sim"], cobrou) == turno.PERGUNTA_DA_COLETA                              # Alves baeba654, Elson ed9bfeee
    pediu = cobrou + [_lead("sim"), _ia(turno.PERGUNTA_DA_COLETA)]
    assert _closer(["tenho dor no joelho"], pediu) == turno.PERGUNTA_DA_FICHA
    assert _closer(["tenho dor no joelho"], pediu + [_ia(turno.PERGUNTA_DA_FICHA)]) == ""


def test_duvida_no_preco_nao_pede_a_coleta():
    """Paloma 4e6bbf18: "como que ficam essas 4 parcelas suas?"."""
    cobrou = [_ia(AUDIO_HONORARIOS), _ia(turno.PERGUNTA_ENTENDEU_OS_HONORARIOS)]
    assert _closer(["como que ficam essas 4 parcelas suas?"], cobrou) == turno.PERGUNTA_FICOU_CLARO


def test_closer_nao_empurra_quem_se_despediu_ou_tem_motivo():
    cobrou = [_ia(AUDIO_HONORARIOS), _ia("Combinado, Liliam.")]
    assert _closer(["Ok muito obrigada"], cobrou) == ""
    assert _closer(["Quando eu chegar agente conversa ok"], cobrou) == ""                   # Coelho 85a7f4c5
    assert _closer(["sim"], cobrou, fatos={**COMPLETO, "aposentado": "sim"}) == ""


def test_os_textos_vazios_nao_saem_mais_no_auxilio_nem_no_bpc():
    vazios = {turno.TEXTO_SEM_O_BARRADO, turno.TEXTO_DE_SEGUIR}
    for produto, fatos in ((_Auxilio(), COMPLETO), (_Bpc(), BPC_COMPLETO)):
        for etapa in ("sdr", "closer"):
            assert _reserva(produto, etapa, fatos, ["Sim"]) not in vazios


# ------------------------------------------------------------------------------------------------ turno inteiro
async def _turno(respostas, novas, historico, fatos, etapa="sdr"):
    from tests.test_coelho_14_12 import entrada, extrai, produto
    return await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": respostas}), entrada(
        novas, etapa=etapa, prod=produto(), fatos=fatos, historico=historico))


def _textos(saida):
    return [m["texto"] for m in saida.mensagens if m.get("tipo") == "texto"]


async def test_resposta_vazia_com_tudo_respondido_vai_para_o_closer():
    """O lead qualificado que nunca era convidado: a IA manda só "Certo.", nas duas tentativas. Se ela disse algo e não quis
    perguntar, sai como está (dono, 20/12)."""
    from tests.test_coelho_14_12 import resposta
    historico = [_lead("Sofri um acidente"), _ia("Como foi?"), _lead("caí da moto"), _ia(PERGUNTOU_ADVOGADO)]
    comenta = resposta("O seu joelho ficou com limitação depois da queda.")
    saida = await _turno([comenta, comenta], ["Não"], historico, COMPLETO)
    assert _textos(saida) == ["O seu joelho ficou com limitação depois da queda."] and saida.etapa_depois != "closer"
    muda = resposta("Certo.")
    saida = await _turno([muda, muda], ["Não"], historico, COMPLETO)
    assert saida.etapa_depois == "closer"
    assert _textos(saida)[-1] == CONVITE_AA and any("Maravilha" in t for t in _textos(saida))


async def test_convite_com_aposentado_nao_passa():
    from tests.test_coelho_14_12 import resposta
    historico = [_lead("Sofri um acidente"), _ia("Como foi?"), _lead("caí da moto"), _ia(PERGUNTOU_ADVOGADO)]
    convite = resposta(CONVITE_AA)
    saida = await _turno([convite, convite], ["Não"], historico, {**COMPLETO, "aposentado": "sim"})
    assert saida.etapa_depois != "closer"


# ------------------------------------------------------------------------------------------------ revisão (20/12)
@pytest.mark.parametrize("fala", [
    "Sim mas na prejudica a aposentadoria não devo sposentar ano que vem ate junho",
    "Bom dia, vou falar com você. O seguinte aconteceu porque eu sou eletricista",
    "Primeiro vou conversar com vocês", "Já vou falar com shr", "Vou seguir com vocês",
    "Ainda não mas estou pensando em procurar alguém, pra mim ajudar", "Eu não quero ficar sem andar",
    "Ano que vem eu vou fazer quatro anos de novo aqui no mesmo emprego", "Foi na virada do ano de 2020", "Tinha um mais eu desisti",
    "Vou ficar com o telefone na mão já, tá?", "Fui na defensoria e mandaram procurar um advogado",
    "É pra mim o benefício, eu tive o AVC em 2024, o ano que vem faz três anos"])
def test_conversa_engajada_nao_e_recusa(fala):
    assert not turno._recusou_ou_vai_pensar(turno.Entrada(escritorio="e", agente="L", etapa="sdr", novas=[fala]))


@pytest.mark.parametrize("fala", [
    "Vou ver com. Minha esposa", "Vou conversar com ele direitinho", "Obrigado nao quero mais👍🏻", "Só em julho do ano que vem",
    "Vamos passar essa virada de ano,e que ta muito puxado pra mim", "Vou continuar com meu advogado", "Vou pensar e retorno",
    "aí eu vou deixar para ver essas coisinhas aí, é para o ano que vem, entendeu?", "Não quero", "Vou passar pra ela", "Desisti"])
def test_recusas_reais_continuam_recusa(fala):
    assert turno._recusou_ou_vai_pensar(turno.Entrada(escritorio="e", agente="L", etapa="sdr", novas=[fala]))


@pytest.mark.parametrize("fala", ["Não, ele não tem ainda", "Não, ela não tem", "Não assinei contrato com ninguém", "Nao tem nao"])
def test_nao_claro_do_advogado_nao_pede_confirmacao(fala):
    fatos = {k: v for k, v in COMPLETO.items() if k != "tem_advogado_no_caso"}
    assert _reserva(_Auxilio(), "sdr", fatos, [fala], [_ia(PERGUNTOU_ADVOGADO)]) == CONVITE_AA


def test_confirmacao_do_advogado_vai_uma_vez_so():
    fatos = {k: v for k, v in COMPLETO.items() if k != "tem_advogado_no_caso"}
    historico = [_ia(PERGUNTOU_ADVOGADO), _lead("Advogada sumiu"), _ia(turno.PERGUNTA_ASSINOU_COM_ADVOGADO)]
    assert _reserva(_Auxilio(), "sdr", fatos, ["ela sumiu"], historico) == ""
    assert _reserva(_Auxilio(), "sdr", fatos, ["Não"], historico) == CONVITE_AA


def test_nao_lembro_da_carteira_nao_e_nunca_teve():
    fatos = {"vinculo_na_data": "empregado_sem_registro", "acidente_ano": 2022, "sequela": "sim"}
    perguntou = [_ia("Antes do acidente, você chegou a trabalhar de carteira assinada?")]
    assert _reserva(_Auxilio(), "periododegraca", fatos, ["Não lembro direito"], perguntou) == turno.PERGUNTA_SAIDA_DO_PERIODO


def test_closer_audio_que_nao_chegou_ou_obrigado_nao_avanca():
    """Elson 9492cdc5 ("Não chegou o áudio") e 8b3b1eae."""
    explicou = [_ia(CONVITE_AA), _lead("sim"), _ia(AUDIO_EXPLICACAO)]
    for fala in ("Não chegou o áudio", "Não tá tudo bem obrigada pela atenção doutor"):
        assert _closer([fala], explicou) == ""


@pytest.mark.parametrize("slug", ["pedido-em-analise-v2", "bpc-suspenso-v2"])
def test_closer_de_quem_ja_tem_pedido_nao_explica_o_beneficio(slug):
    class P:
        config = {"catalogo": {"slug": slug}}
    if turno._familia(P()) in ("pedido_em_analise", "reativacao_bpc"):
        assert _closer(["Pode"], [_ia("Posso te explicar rapidinho como a gente trabalha?")], fatos={}, produto=P()) == \
            turno.PERGUNTA_DOS_HONORARIOS
    else:
        pytest.fail(turno._familia(P()))


def test_produto_vazio_e_campos_vazios_nao_quebram():
    class V:
        config = None
    for produto in (None, V(), _Auxilio(), _Bpc()):
        for etapa in ("sdr", "closer", "periododegraca", ""):
            for com_texto in (True, False):
                assert isinstance(_reserva(produto, etapa, {}, [], com_texto=com_texto), str)
                assert isinstance(_reserva(produto, etapa, {"acidente_ano": "", "beneficiario_idade": "x"}, [""], [{}],
                                           [{"tipo": "texto"}], com_texto=com_texto), str)


def test_resposta_toda_recortada_no_closer_nao_vira_silencio():
    e = turno.Entrada(escritorio="e", agente="L", etapa="closer", novas=["Sim"], historico=[
        _ia(AUDIO_HONORARIOS), _ia(turno.PERGUNTA_DA_COLETA), _lead("sim"), _ia(turno.PERGUNTA_DA_FICHA)])
    original = [{"tipo": "texto", "texto": "Podemos iniciar a coleta dos seus dados?"}]

    def rodar(novas):
        e.novas = novas
        return turno._sem_anuncio_orfao(e, turno.Saida(fatos_depois=dict(COMPLETO)), original, [], "", "closer", "", False,
                                        _Auxilio(), False)
    assert rodar(["Sim"]) == original
    assert rodar(["Ok muito obrigada"]) == []


def test_risco_a_vida_nao_recebe_convite():
    e = turno.Entrada(escritorio="e", agente="L", etapa="sdr", novas=["quero morrer, não aguento mais"])
    s = turno.Saida(fatos_depois=dict(COMPLETO))
    convite = [{"tipo": "texto", "texto": CONVITE_AA}]
    assert not turno._convidou_e_esta_pronto(e, s, _Auxilio(), convite, "sdr")
    cvv = [{"tipo": "texto", "texto": turno.TEXTO_CVV}]
    assert turno._sem_anuncio_orfao(e, s, convite + cvv + convite, cvv, "", "sdr", "", False, _Auxilio(), False) == cvv


async def test_convite_com_pedido_de_analise_fica_na_etapa():
    from tests.test_coelho_14_12 import resposta
    convite = resposta(CONVITE_AA)
    convite = {**convite, "notificacao": "analise_humana"} if isinstance(convite, dict) else convite
    saida = await _turno([convite, convite], ["Não"], [_ia(PERGUNTOU_ADVOGADO)], COMPLETO)
    assert saida.etapa_depois != "closer"
