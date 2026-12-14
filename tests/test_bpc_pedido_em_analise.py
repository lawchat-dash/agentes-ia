"""14/12 (dono): no BPC, quem já pediu o benefício e está em análise no INSS (pela família, CRAS ou por conta própria)
também fecha. A regra do BPC diz isso, a situação "pedido em andamento" tem versão própria do BPC (sem a pergunta "está
com a gente?" somada à do roteiro) e "andamento do meu pedido" não pausa mais o lead do BPC como cliente antigo."""
from __future__ import annotations

from app.cerebro import catalogo, turno
from tests.test_noite_motor_4 import BPC, entrada, produto

AA = produto("auxilio-acidente-v2")


def _linhas(novas, prod=BPC):
    return "\n".join(turno._linhas_de_situacao(entrada(novas, prod=prod), prod, "sdr"))


def test_regra_do_bpc_fecha_pedido_em_analise():
    regras = catalogo.regras_do_motor("sdr", {}, ["closer", "desqualificado"], familia="bpc_infantil")
    assert "em análise no INSS" in regras and "até o contrato" in regras and "Nunca mande esperar o resultado" in regras
    assert "em análise no INSS" not in catalogo.regras_do_motor("sdr", {}, ["closer"], familia="auxilio_acidente")


def test_situacao_do_pedido_no_bpc_nao_pergunta_se_esta_com_a_gente():
    linhas = _linhas(["meu filho é autista, já dei entrada no BPC pelo CRAS e está em análise"])
    assert "BPC já pedido" in linhas and "siga o roteiro até o contrato" in linhas
    assert "Esse pedido está com a gente" not in linhas
    # Fora do BPC fica a pergunta geral.
    assert "Esse pedido está com a gente" in _linhas(["já dei entrada e está em análise"], prod=AA)


def test_andamento_do_pedido_nao_vira_cliente_antigo_no_bpc():
    assert turno._cliente_antigo_pela_fala(entrada(["queria saber o andamento do meu pedido do BPC"], prod=BPC)) == ""
    # No BPC o vínculo explícito com o escritório continua valendo.
    assert turno._cliente_antigo_pela_fala(entrada(["já sou cliente de vocês"], prod=BPC))
    # Fora do BPC: andamento sem dizer onde ainda é cliente antigo; pedido no INSS, não.
    assert turno._cliente_antigo_pela_fala(entrada(["como está o andamento do meu pedido?"], prod=AA))
    assert turno._cliente_antigo_pela_fala(entrada(["como está o andamento do meu pedido no INSS?"], prod=AA)) == ""
