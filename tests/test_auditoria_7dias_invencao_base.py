"""Auditoria de 7 dias (13 a 19/12/2026), tema invenção, promessa e pergunta sem resposta. Falas reais dos leads."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.cerebro import catalogo, turno
from app.conhecimento import Trecho
from app.conhecimento_indice import Busca
from app.followup import agente as followup
from tests.test_noite_motor_4 import BPC, codigos, conteudos, entrada, produto, resposta, textos, turno_com

AA = produto("auxilio-acidente-v2")
GARANTIA = ("O auxílio-acidente começa quando o auxílio-doença acabar. Assinando agora, a equipe deixa tudo pronto e dá "
            "entrada na hora certa, sem você perder nenhum mês.")


def n(texto):
    return turno.normalizar_texto(texto)


# ---------------------------------------------------------------- garantia de não perder mês (19 leads)
def test_nenhuma_instrucao_manda_garantir_o_mes():
    for texto in (catalogo.REGRA_AUXILIO_ACIDENTE, turno.ORIENTACAO_AINDA_RECEBE_AUXILIO_DOENCA,
                  turno.ORIENTACAO_SO_DEPOIS_QUE_ACABAR):
        assert "Assinando agora" not in texto and "sem você perder nenhum mês" not in texto
        assert "começa quando o auxílio-doença acabar" not in texto
        assert "desde já" in texto or "segue agora" in texto          # quem ainda recebe continua seguindo (dono, 09/12)


async def test_garantia_copiada_pela_ia_sai_e_o_resto_fica():
    historico = [{"autor": "você", "texto": "Em que mês e ano aconteceu o acidente?"}]
    _modelo, saida = await turno_com(["o acidente foi esse mês e eu tô encostado, quebrei duas costelas"],
                                     GARANTIA + " Como aconteceu o acidente?", prod=AA, historico=historico)
    dito = " ".join(textos(saida))
    assert "nenhum mês" not in dito and "Como aconteceu o acidente?" in dito
    assert "garantia_de_mes_tirada" in [e["tipo"] for e in saida.eventos]


@pytest.mark.parametrize("texto", [
    "Você recebeu o auxílio-doença sem perder o emprego?",
    "Dá para pedir sem precisar ir ao INSS nenhum mês.",
    "Os honorários são de 4 parcelas.",
])
def test_frase_comum_nao_muda(texto):
    mensagens = [{"tipo": "texto", "texto": texto}]
    assert turno._sem_garantia_de_mes(turno.Saida(), mensagens) == mensagens


def test_quem_desmente_que_recebe_perde_a_marca():
    """Viana 9523c02f: marcado como "ainda recebe" e depois "Eu não recebo auxílio doença agora"."""
    saida = turno.Saida(fatos_depois={turno.MARCA_AINDA_RECEBE_AD: "sim"})
    historico = [{"autor": "lead", "texto": "hoje eu recebo auxílio-doença"}]
    assert not turno._ainda_recebe_auxilio_doenca(
        entrada(["Eu não recebo auxílio doença agora"], prod=AA, historico=historico), AA, saida)
    assert saida.fatos_depois[turno.MARCA_AINDA_RECEBE_AD] is False
    # a fala antiga do histórico não volta a marcar; uma fala nova, sim
    assert not turno._ainda_recebe_auxilio_doenca(entrada(["sim"], prod=AA, historico=historico), AA, saida)
    assert turno._ainda_recebe_auxilio_doenca(entrada(["ainda estou encostado pelo INSS"], prod=AA), AA, saida)


@pytest.mark.parametrize("fala", ["não recebo auxílio-acidente, só o auxílio-doença", "não estou mais trabalhando",
                                  "não recebo nenhum centavo a mais"])
def test_outra_negativa_nao_tira_a_marca(fala):
    saida = turno.Saida(fatos_depois={turno.MARCA_AINDA_RECEBE_AD: "sim"})
    assert turno._ainda_recebe_auxilio_doenca(entrada([fala], prod=AA), AA, saida)


# ---------------------------------------------------------------- acidente de 20 anos ou mais sem documento
def _busca():
    return Busca(consultou=True, modo="vetor", trechos=[
        Trecho("FAQ", "Pergunta: x\nResposta: Dá para seguir: depois do contrato, a gente ajuda a buscar.", "faq",
               "Faz muito tempo e não tenho os documentos médicos da época"),
        Trecho("FAQ", "Pergunta: y\nResposta: Conta, sim.", "faq", "Foi fora do trabalho / em casa / no trajeto, conta?")])


def test_caso_antigo_nao_le_que_da_para_seguir_sem_documento():
    """Viana 9523c02f (cirurgia de 2004): a base do próprio escritório dizia "dá para seguir"."""
    busca = _busca()
    turno._sem_faq_de_documento_antigo(busca, AA, SimpleNamespace(fatos_depois={"acidente_ano": 2004}))
    assert [t.titulo for t in busca.trechos] == ["Foi fora do trabalho / em casa / no trajeto, conta?"]


@pytest.mark.parametrize("fatos", [{"acidente_ano": 2018}, {}, {"acidente_ano": 2004, "documento_medico": "sim"}])
def test_caso_recente_ou_com_documento_continua_com_a_resposta(fatos):
    """Guilherme 022eeca2 (dez anos, perdeu os papéis) assinou: a resposta da base continua valendo."""
    busca = _busca()
    turno._sem_faq_de_documento_antigo(busca, AA, SimpleNamespace(fatos_depois=fatos))
    assert len(busca.trechos) == 2


# ---------------------------------------------------------------- "sou advogada"
async def test_ia_nunca_diz_que_e_advogada():
    """Paloma ee938637."""
    errada = resposta("Sim, sou advogada previdenciária. Posso ajudar no auxílio-acidente.", "Como aconteceu o acidente?")
    modelo, saida = await turno_com(["Doutoura uma pergunta a senhora é advogada previdênciaria"], errada, prod=AA)
    assert "diz_que_e_advogado" in codigos(saida)
    assert "sou advogada" not in " ".join(textos(saida)) and "Como aconteceu o acidente?" in " ".join(textos(saida))
    assert "não finja ser essa pessoa" in conteudos(modelo)[0]                  # a regra de identidade entrou no turno


@pytest.mark.parametrize("texto", ["Não sou advogada, sou da equipe do escritório.", "Sou a Júlia, da equipe do escritório.",
                                   "Você quer falar com a advogada?", "Os advogados acompanham os casos."])
def test_fala_honesta_de_identidade_passa(texto):
    assert not turno._SE_DIZ_ADVOGADO.search(n(texto))


# ---------------------------------------------------------------- onde fica o escritório
@pytest.mark.parametrize("fala", ["Seu escritório fica onde", "Aonde é que fica essa burocracia aí?",
                                  "Boa tarde tudo bem vc de onde meu amor", "Esse seu escritório aí se encontra onde mesmo?"])
def test_pergunta_de_lugar_dita_de_outro_jeito(fala):
    assert turno._PERGUNTA_DE_LUGAR.search(n(fala))


@pytest.mark.parametrize("fala", ["Machuquei o braço, ele fica inchado quando trabalho", "Eu fiquei afastado na época",
                                  "Trabalhei em uma firma onde eu era pedreiro"])
def test_relato_nao_vira_pergunta_de_lugar(fala):
    assert not turno._PERGUNTA_DE_LUGAR.search(n(fala))


# ---------------------------------------------------------------- risco à vida dito de outro jeito (BPC, Elson)
def test_vontade_de_matar_sem_dizer_quem_leva_o_cvv():
    assert turno._risco_a_vida(["Meu pai e.morto.a.minha.mae.tanbem", "Tenho vontade de matar", "Tô dormindo na rua"])
    assert not turno._risco_a_vida(["que vontade de matar a saudade dele"])
    assert not turno._risco_a_vida(["dá vontade de matar ele de raiva"])


def test_mae_com_medo_de_que_o_filho_se_mate():
    assert turno._risco_de_terceiro(["Eu tenho medo que ele se mate"])
    assert turno._risco_de_terceiro(["Muitas vezes toma muito remédio pra se matar"])
    assert not turno._risco_de_terceiro(["tenho medo que ele perca o benefício"])
    assert not turno._risco_de_terceiro(["ele toma remédio pra dormir"])


async def test_vontade_de_matar_no_turno():
    _modelo, saida = await turno_com(["Tenho vontade de matar", "Tô dormindo na rua"], "Sinto muito. Qual é o seu nome?",
                                     prod=BPC)
    assert "188" in " ".join(textos(saida))


# ---------------------------------------------------------------- a resposta que está na base sai na hora
def test_regras_mandam_usar_a_base_antes_de_adiar():
    assert "Está lá: responda agora, sem" in catalogo.REGRAS_NAO_INVENTAR
    assert "responda agora" in catalogo.USO_DA_BASE and "diga que vai confirmar" not in catalogo.USO_DA_BASE
    assert "BASE DE CONHECIMENTO" in turno.ORIENTACAO_DUVIDA_IGNORADA
    assert "Nunca negue" in catalogo.REGRAS_CONVERSA                            # Meire bcbef62c e 9f012a8c


def test_dpvat_so_contado_nao_vira_assunto():
    """6738ec56 (amputação), e47984fd, 36a529c0: a IA respondia sobre o DPVAT em vez de acolher o acidente."""
    texto = catalogo.REGRAS_DE_SITUACAO["outro_assunto"]
    assert "só citado na história do acidente" in texto and "se ele perguntar" in texto


def test_retomada_nao_resume_honorarios():
    assert "Nunca resuma valor, porcentagem, parcela" in followup.REGRAS_DA_MENSAGEM
