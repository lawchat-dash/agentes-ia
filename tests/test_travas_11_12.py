"""11/12 (eventos de produção, 7 dias): mídia do roteiro avisada antes, nome vazio do extrator e o verificador."""
from __future__ import annotations

from app.cerebro import catalogo, extrator, turno, verificador
from tests.test_noite_motor_4 import BPC, SM, entrada

URL_LAUDO = "https://midia.invalid/roteiro/laudo-tem.ogg"
URL_GRUPO = "https://midia.invalid/roteiro/grupo-familiar.ogg"
ROTEIRO = {"laudo tem": URL_LAUDO, "grupo familiar": URL_GRUPO}
PERMITIDAS = {catalogo.normalizar_url(URL_LAUDO), catalogo.normalizar_url(URL_GRUPO)}
HIST_LAUDO = [{"autor": "você", "texto": "Vocês já têm algum laudo ou relatório médico sobre a condição dele?"}]


def test_aviso_do_laudo_antes_de_escrever():
    e = entrada(["sim tenho"], historico=HIST_LAUDO, midias_roteiro=ROTEIRO)
    linha = turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), False, {})
    assert linha and URL_LAUDO in linha and URL_GRUPO not in linha     # o grupo só na vez dele
    # já enviado, outro produto, outro papel ou outra família: nada
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, PERMITIDAS, False, {})
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), True, {})
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "closer", PERMITIDAS, set(), False, {})
    assert not turno._linha_da_midia_do_roteiro(e, SM, "sdr", PERMITIDAS, set(), False, {})


def test_aviso_do_grupo_so_depois_da_idade_e_do_beneficio():
    hist = [{"autor": "você", "texto": "Ele já recebe algum benefício do INSS?"}]
    e = entrada(["não recebe nada"], historico=hist, midias_roteiro=ROTEIRO)
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), False, {"beneficiario_idade": 8})
    linha = turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), False,
                                             {"beneficiario_idade": 8, "recebe_beneficio": "nao"})
    assert linha and URL_GRUPO in linha


def test_nome_vazio_sai_calado():
    dados = {"fatos": [{"chave": "nome", "valor": "", "trecho": "Olá, gostaria de saber do BPC"},
                       {"chave": "nome", "valor": "Sou", "trecho": "Sou de baixa renda"}]}
    ex = extrator.conferir(dados, ["Olá, gostaria de saber do BPC", "Sou de baixa renda"], {}, BPC)
    assert not ex.fatos
    assert [r["valor"] for r in ex.rejeitados] == ["Sou"]        # o vazio não vira evento


def test_guia_do_nome_nao_manda_deixar_vazio():
    guia = BPC.guia_do_extrator()
    assert "deixe vazio" not in guia.split("- nome:")[1].split("\n")[0]
    assert "nunca mande nome vazio" in guia


def test_verificador_nao_conta_o_que_o_lead_so_deu_a_entender():
    assert "tenho direito ao BPC?" in verificador.SISTEMA
