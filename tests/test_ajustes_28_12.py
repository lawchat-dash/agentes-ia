"""Dono, 28/12: a pergunta depois dos honorários, o engano escrito de qualquer jeito e a foto de um contrato que não é o nosso.
Falas reais, sem nomes. Sem IA paga."""
from __future__ import annotations

from dataclasses import replace

import pytest

from app.cerebro import turno
from app.modelo import ModeloFalso
from tests.test_auditoria_25_12 import _m
from tests.test_conta_honorarios_26_12 import AUDIO, closer as _closer
from tests.test_qualifica_14_12 import entrada, extrai, resposta, textos, tipos

CONVITE = [_m("você", "Quer seguir para eu te explicar os honorários?")]
DOZE = "Esse valor pode ser parcelado em até 12 vezes sem juros no boleto."
PERGUNTA = "Conseguiu entender certinho as condições dos honorários?"
ROTEIRO = f"## ETAPA 4\n[[audio:Honorários]]\n\nPerguntar:\n**“{PERGUNTA}”**\n\n- Se o lead disser que entendeu, siga."
ROTEIRO_12X = ROTEIRO.replace("Perguntar:", f"No balão seguinte:\n**“{DOZE}”**\n\nPerguntar:")


def _so_a_midia():
    return resposta(AUDIO)


async def _turno(novas, resp, roteiro=ROTEIRO.replace("[[audio:Honorários]]", AUDIO), **k):
    e = _closer(novas, historico=CONVITE, **k)
    e = replace(e, midias_roteiro={"Honorários": AUDIO}, instrucoes={**e.instrucoes, "closer": roteiro})
    return await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": resp}), e)


@pytest.mark.parametrize("roteiro, fim", [(ROTEIRO, [PERGUNTA]), (ROTEIRO_12X, [DOZE, PERGUNTA]), ("Explique o preço.", [PERGUNTA])])
def test_fecho_vem_do_roteiro(roteiro, fim):
    e = _closer(["Sim"], historico=CONVITE)
    e = replace(e, instrucoes={**e.instrucoes, "closer": roteiro})
    saida = turno.Saida(etapa_depois="closer", fatos_depois={})
    so = [{"tipo": "midia", "url": AUDIO}, {"tipo": "texto", "texto": "Um exemplo, só pra ficar fácil de entender: R$ 9.000."}]
    assert [m["texto"] for m in turno._com_a_pergunta_dos_honorarios(e, saida, "closer", so)[2:]] == fim
    completa = so + [{"tipo": "texto", "texto": t} for t in fim]
    assert turno._com_a_pergunta_dos_honorarios(e, saida, "closer", completa) == completa     # nunca repete
    assert turno._com_a_pergunta_dos_honorarios(e, saida, "closer", [{"tipo": "texto", "texto": "Certo."}]) == [{"tipo": "texto", "texto": "Certo."}]


async def test_so_o_audio_ganha_a_pergunta():
    saida = await _turno(["Sim"], _so_a_midia())
    assert textos(saida)[-1] == PERGUNTA and "pergunta_dos_honorarios_incluida" in tipos(saida)


async def test_quem_vai_pensar_nao_ganha_a_pergunta():
    saida = await _turno(["Vou pensar e te chamo depois"], _so_a_midia())
    assert "pergunta_dos_honorarios_incluida" not in tipos(saida)


ENGANOS = ["Foi ingano", "Desculpa foi.erro", "Foi um angano..", "Desculpa acessei sem querer obrigada", "Apertei sem ver Obrigada",
           "Bom dia, foi minha filha pequena que mexendo no telefone desculpa", "Eu perdi errado aqui, me desculpa aí, tá bom?",
           "Foi errado mensagem. Desculpa.", "não sou ocupada, não, meu dedo tocou"]


@pytest.mark.parametrize("fala", ENGANOS)
def test_engano_escrito_do_jeito_dele(fala):
    assert turno._engano_do_jeito_dele(entrada([fala]))
    assert not turno._engano_do_jeito_dele(replace(entrada([fala]), etapa="contratos"))


def test_texto_do_anuncio_antes_do_engano():
    assert turno._engano_do_jeito_dele(entrada(["Olá! Sofri um acidente e gostaria de saber se possuo direito?", "Sem querer"]))


@pytest.mark.parametrize("fala", ["Fui enganado pela empresa", "Se não me engano foi em 2019", "Me enganei, foi em maio", "Foi erro médico",
                                  "Não foi ingano, não foi engano não", "O laudo veio com a data errada", "Bati o dedo sem querer na prensa",
                                  "Entrei sem querer. Mas queria saber da minha aposentadoria", "Não sofri acidente não", "Sim"])
def test_o_que_nao_e_engano(fala):
    assert not turno._engano_do_jeito_dele(entrada([fala]))


async def _engano(fala, marca):
    ext = extrai()
    ext["intencoes"] = {**(ext.get("intencoes") or {}), "engano": marca}
    return await turno.processar(ModeloFalso({"extrator": ext, "etapa": resposta("Em que ano foi o acidente?")}), entrada([fala]))


async def test_com_a_marca_da_ia_encerra_calado():
    saida = await _engano("Foi ingano", True)
    assert saida.estado_lead == "encerrado" and saida.motivo_estado == "engano" and not saida.mensagens
    assert (await _engano("Fui enganado por um advogado", True)).estado_lead != "encerrado"
    assert (await _engano("Apertei sem ver", False)).estado_lead != "encerrado"       # sem a marca da IA, nada muda


@pytest.mark.parametrize("etapa, historico, vale", [
    ("contratos", [_m("você", "Qual é o seu CPF?")], False),
    ("contratos", [_m("automacao", "Toque no link: https://app.zapsign.com.br/verificar/abc")], True),
    ("contratos", [_m("lead", "https://app.zapsign.com.br/verificar/abc")], False),
    ("contratos", [_m("atendente", "Sua documentação está pronta, é só assinar no link")], True),
    ("assinatura", [], True)])
def test_foto_do_contrato_so_depois_do_nosso(etapa, historico, vale):
    assert turno._nosso_contrato_ja_foi(replace(entrada(["foto"], historico=historico), etapa=etapa)) is vale


async def test_contrato_de_trabalho_na_coleta_nao_para_a_ia():
    """Sousa & Costa acbeb18b: o contrato de trabalho dela, na coleta dos dados, virou "foto do contrato" e a IA parou."""
    from tests.test_avisos_14_12 import BPC, extrai as com_sinal

    async def rodar(historico):
        modelo = ModeloFalso({"extrator": com_sinal(sinais_=["foto_contrato"]), "etapa": resposta("Recebi! Qual é o seu CPF?"),
                              "auditor": {"valido": True, "motivo": "mandou", "mensagem": "Recebi a foto do contrato!"}})
        return await turno.processar(modelo, entrada(["[O lead enviou o documento de prestação de serviços]"], etapa="contratos",
                                                     prod=BPC, historico=historico))

    assert (await rodar([_m("você", "Qual é o seu estado civil?")])).estado_lead is None
    com_link = await rodar([_m("automacao", "Toque no link: https://app.zapsign.com.br/verificar/abc")])
    assert com_link.motivo_estado == "sinal:foto_contrato"
