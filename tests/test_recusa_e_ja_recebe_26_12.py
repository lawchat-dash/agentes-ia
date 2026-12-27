"""Sousa 72052a3c (26/12): recusou e recebeu o vídeo de honorários; "recebo meio salário" não foi confirmado. Sem IA paga."""
from __future__ import annotations

from dataclasses import replace

import pytest

from app.cerebro import turno
from tests.test_auditoria_25_12 import _codigos, _m
from tests.test_auditoria_26_12 import _entrada, _saida
from tests.test_qualifica_14_12 import entrada, extrai, resposta, textos

VIDEO = "https://exemplo.supabase.co/midia/04-honorarios-video.mp4"
CONVITE = "Posso te explicar de forma simples como funcionam os honorários?"
TCHAU = "Tudo bem, respeito sua decisão. Se um dia precisar, é só me chamar aqui."


async def _closer(respostas, novas, pergunta=CONVITE):
    from app.modelo import ModeloFalso

    e = entrada(novas, etapa="closer", historico=[_m("lead", "Sim"), _m("você", pergunta)])
    e = replace(e, midias_roteiro={"honorarios": VIDEO}, instrucoes={"closer": f"Siga o roteiro.\nHonorários: {VIDEO}"})
    return await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": respostas}), e)


async def test_recusa_a_despedida_da_ia_sai_sem_o_video():
    com_video = resposta(VIDEO, "Conseguiu entender certinho as condições dos honorários?")
    saida = await _closer([resposta(TCHAU), com_video], ["Obrigado não tenho interesse"])
    assert textos(saida) == [TCHAU] and all(m["tipo"] == "texto" for m in saida.mensagens)
    assert not _codigos(saida) & {"midia_do_roteiro_faltando", "sem_pergunta_no_fim"}


async def test_quem_aceita_continua_recebendo_a_cobranca_do_video():
    saida = await _closer([resposta("Certo."), resposta("Certo.")], ["Sim"])
    assert "midia_do_roteiro_faltando" in _codigos(saida)


def test_boa_noite_depois_do_obrigado_e_despedida():
    assert turno._se_despediu(["Muito obrigado pela atenção e a Judá uma boa noite"])
    assert not turno._se_despediu(["Obrigado pela atenção, trabalho de noite e de dia"])
    msg = [{"tipo": "texto", "texto": "Boa noite e fique bem!"}]
    assert turno._despedida_da_ia_vale(_entrada(["Obrigado, boa noite"]), _saida(), msg, "")
    for novas, mensagens, destino in ((["Sim", "Obrigado, boa noite"], msg, ""), (["Obrigado, boa noite"], msg, "contratos"),
                                      (["Obrigado, boa noite"], [{"tipo": "texto", "texto": "Posso seguir?"}], ""),
                                      (["Tenho carteira"], msg, "")):
        assert not turno._despedida_da_ia_vale(_entrada(novas), _saida(), mensagens, destino)


@pytest.mark.parametrize("pergunta, fala, vale", [
    ("Você já possui advogado atuando hoje no pedido de Auxílio-Acidente?", "Não porque eu recebo meio salário", True),
    ("Conseguiu entender certinho como funciona o benefício?", "Mais eu já recebo", True),
    ("Conseguiu entender certinho como funciona o benefício?", "Não recebo meio salário", False),
    ("Conseguiu entender certinho como funciona o benefício?", "Já recebo meu salário da empresa", False),
    ("Você recebeu auxílio-doença na época?", "Já recebo", False),
    ("Você já possui advogado?", "Não, porque recebo o auxílio doença desde 2015", False)])
def test_ja_recebe_e_anotado_para_confirmar(pergunta, fala, vale):
    saida = _saida()
    turno._ja_recebe_aa_pela_fala(_entrada([fala], [_m("você", pergunta)]), saida)
    turno._ja_recebe_era_auxilio_doenca(_entrada([fala], [_m("você", pergunta)]), saida)
    assert (saida.fatos_depois.get("ja_recebe_auxilio_acidente") == "sim") is vale


async def test_turno_ja_recebe_pede_a_confirmacao():
    from app.modelo import ModeloFalso

    for etapa, pergunta, fala in (("sdr", "Você já possui advogado atuando hoje no pedido de Auxílio-Acidente?", "Não porque eu recebo meio salário"),
                                  ("closer", "Conseguiu entender certinho como funciona o benefício?", "Mais eu já recebo")):
        modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Veja o que muda.", CONVITE)})
        saida = await turno.processar(modelo, entrada([fala], etapa=etapa, historico=[_m("você", pergunta)]))
        assert saida.contexto.get("desqualificacao_no_closer") == "confirmar", etapa
        assert "motivo_sem_confirmar" in _codigos(saida), etapa
