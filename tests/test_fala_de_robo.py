"""Aberturas de robô que o placar conta (Coelho, 09/12): saem antes do envio."""
from __future__ import annotations

import pytest

from app.cerebro import turno


def _limpo(*textos):
    return [m["texto"] for m in turno._sem_entendi_na_abertura([{"tipo": "texto", "texto": t} for t in textos])]


@pytest.mark.parametrize("antes, depois", [
    ("Certo, junho deste ano. Antes de continuar, me diz seu nome?", "Antes de continuar, me diz seu nome?"),
    ("Certo, obrigado por compartilhar tudo até aqui. Agora preciso saber: você era registrado?",
     "Agora preciso saber: você era registrado?"),
    ("Entendi a situação difícil que você está passando. Agora me fala, em que mês?", "Agora me fala, em que mês?"),
    ("Certo, 2018. E em que mês foi o acidente?", "E em que mês foi o acidente?"),
    ("Entendi que seu problema é no joelho. Só pra eu não errar: foi causada?", "Só pra eu não errar: foi causada?"),
    ("Tá certo. E qual seu nome?", "Tá certo. E qual seu nome?"),
])
def test_abertura_sai(antes, depois):
    assert _limpo(antes) == [depois]


def test_balao_so_de_eco_sai_quando_ha_outro_texto():
    assert _limpo("Certo, você recebeu auxílio-doença na época do acidente.", "E por quanto tempo?") == \
        ["E por quanto tempo?"]
    assert _limpo("Certo, você era promotor na época.")[0].startswith("Você era promotor")


def test_abertura_com_nome():
    assert _limpo("Certo, Damião, já entendi que você tem uma sequela. E hoje?") == ["E hoje?"]
    assert _limpo("Entendi, Antonio. Seguimos sem o RG, então.") == ["Seguimos sem o RG, então."]
    assert _limpo("Certo, Maria.") == ["Certo, Maria."]


def test_entendi_com_nome_que_abre_eco():
    assert _limpo("Entendi, Heitor tem autismo. Me conta um pouco dele?") == ["Me conta um pouco dele?"]


def test_abertura_do_resumo_na_segunda_vez():
    abertura = "Vamos confirmar juntos todos os seus dados para garantir que está tudo certinho, tudo bem?"
    entrada = turno.Entrada(escritorio="e", agente="Emma", etapa="contratos", novas=["sou casada no civil"],
                            historico=[{"autor": "você", "texto": abertura}, {"autor": "lead", "texto": "Sim"}])
    final = turno._abertura_do_resumo_sem_repetir(entrada, [{"tipo": "texto", "texto": abertura},
                                                            {"tipo": "texto", "texto": "DADOS DO CONTRATO: ..."}])
    assert final[0]["texto"] == turno.ABERTURA_DO_RESUMO_ATUALIZADO
    nova = turno.Entrada(escritorio="e", agente="Emma", etapa="contratos", novas=["ok"], historico=[])
    assert turno._abertura_do_resumo_sem_repetir(nova, [{"tipo": "texto", "texto": abertura}])[0]["texto"] == abertura
