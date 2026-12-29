"""29/12: "Vi que você deseja tratar sobre outro assunto... me conte mais" saiu 27 vezes em 7 dias, repetida para quem já tinha
contado e para quem recusou, chegou por engano ou já recebe o auxílio-acidente. Só orienta; a IA decide a fala."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.cerebro import turno
from app.cerebro.situacoes import linha_outro_assunto

PERGUNTA = {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"}
FRASE = {"autor": "ia", "texto": "Vi que você deseja tratar sobre outro assunto que não é o Auxílio acidente, se possível me conte mais."}


@pytest.mark.parametrize("fala", ["Quero não, obrigado", "não quero conferir nada", "Não é comigo não", "foi engano"])
def test_recusa_ou_engano_despede(fala):
    assert "despeça-se" in linha_outro_assunto([PERGUNTA], [fala])


def test_quem_ja_recebe_segue_a_regra_dele():
    assert "quem já recebe" in linha_outro_assunto([PERGUNTA], ["Eu ganhei o benefício do INSS do auxílio-acidente"])


def test_nao_repete_a_frase():
    assert "Não peça de novo" in linha_outro_assunto([PERGUNTA, {"autor": "lead", "texto": "é do BPC"}, FRASE], ["já fiz três perícias"])


@pytest.mark.parametrize("fala", ["foi em 2019, caí da moto", "quero ver minha aposentadoria", "nunca recebi o auxílio-acidente",
                                  "recebo o auxílio-acidente se eu voltar a trabalhar?", "não quero perder o prazo"])
def test_conversa_normal_nao_muda(fala):
    assert linha_outro_assunto([PERGUNTA], [fala]) is None


# ------------------------------------------------------------------ sem registro para patrão é da equipe, nunca dispensa
def _aa(**config):
    return SimpleNamespace(slug="auxilio-acidente-v2", familia="auxilio_acidente",
                           config={"catalogo": {"slug": "auxilio-acidente-v2"}, **config})


@pytest.mark.parametrize("fatos,destino,etapa,segura", [
    ({"vinculo_na_data": "empregado_sem_registro"}, "desqualificado", "periododegraca", True),
    ({"vinculo_na_data": "empregado_sem_registro", "demissao_ano": 1990, "acidente_ano": 2010}, "desqualificado", "sdr", True),
    ({"vinculo_na_data": "mei_autonomo_ci"}, "desqualificado", "periododegraca", False),
    ({"vinculo_na_data": "desempregado"}, "desqualificado", "periododegraca", False),
    ({"vinculo_na_data": "empregado_sem_registro"}, "closer", "periododegraca", False),
    ({"vinculo_na_data": "empregado_sem_registro"}, None, "periododegraca", False),
    ({"vinculo_na_data": "empregado_sem_registro", "aposentado": "sim"}, "desqualificado", "sdr", False),
    ({"vinculo_na_data": "empregado_sem_registro", "ja_recebe_auxilio_acidente": "sim"}, "desqualificado", "sdr", False),
])
def test_sem_registro_nao_e_dispensado(fatos, destino, etapa, segura):
    fatos = {"acidente_ano": 2015, "sequela": "sim", **fatos}
    produto = _aa()
    entrada = SimpleNamespace(novas=["foi isso"], historico=[], fatos=fatos, etapa=etapa, agora=datetime(2026, 12, 29),
                              novas_de_audio=[], novas_antes_da_pergunta=[])
    saida = SimpleNamespace(fatos_novos=[], fatos_depois=dict(fatos), contexto={}, eventos=[], intencoes={}, sinais=[])
    assert turno._dispensou_sem_registro(entrada, produto, saida, etapa, destino) is segura


def test_sem_registro_e_conselho_e_vai_para_a_equipe():
    from app.cerebro import comando
    assert not comando.duro("dispensou_sem_registro")
    assert "analise_humana" in turno.ORIENTACAO_PERIODO_NAO_COBRE["sem_registro"]
