"""20/12 (dono): "imagina ele mudando a regra e não mudando no final das contas para ninguém". O que o escritório edita tem
de chegar ao lead, e salvar uma tela não pode apagar o que foi preenchido em outra."""
import pytest

from app.contrato import dados as cdados
from app.gestao.produtos import juntar_config

LINK = "https://exemplo.test/abc"


def test_salvar_o_agente_nao_apaga_os_dados_do_escritorio():
    antigo = {"variables": {"HORARIO ATENDIMENTO": "9h às 18h", "OUTRAS AREAS": "cível", "NOME ESCRITORIO": "Antigo"}}
    assert juntar_config(antigo, {"variables": {}})["variables"] == antigo["variables"]
    junto = juntar_config(antigo, {"variables": {"NOME ESCRITORIO": "Novo", "OUTRAS AREAS": "  "}})["variables"]
    assert junto == {"HORARIO ATENDIMENTO": "9h às 18h", "OUTRAS AREAS": "cível", "NOME ESCRITORIO": "Novo"}
    assert juntar_config({}, {"variables": {"A": "1"}})["variables"] == {"A": "1"}


@pytest.mark.parametrize("modelo, esperado", [
    ("Aqui está: {link} Qualquer dúvida me chame.", f"Aqui está: {LINK} Qualquer dúvida me chame."),
    ("Seu contrato ficou pronto!", f"Seu contrato ficou pronto!\n{LINK}"),              # sem {link}: o lead recebe o link assim mesmo
    ("Oi {nome}, segue {link}", f"Segue o link de contrato:\n{LINK}"),                  # campo que não existe: o padrão
    ("Segue { {link}", f"Segue o link de contrato:\n{LINK}"),                           # chave solta parava a geração
    ("", f"Segue o link de contrato:\n{LINK}")])
def test_mensagem_do_contrato_sempre_leva_o_link(modelo, esperado):
    assert cdados.texto({"mensagens": {"link": modelo}}, "link", link=LINK) == esperado


def test_todos_os_textos_padrao_passam_na_conferencia():
    for chave, modelo in cdados.TEXTOS.items():
        assert cdados.problema_da_mensagem(chave, modelo) is None, chave
        assert cdados.mensagem_do_escritorio({"mensagens": {chave: modelo}}, chave) is None


@pytest.mark.parametrize("chave, modelo, parte", [
    ("link", "Seu contrato ficou pronto!", "falta o {link}"), ("link", "Oi {nome}: {link}", "{nome}"),
    ("link", "Segue { {link}", "sobrando"), ("pos_assinatura", "Obrigado, {nome}!", "{nome}")])
def test_quem_escreve_errado_fica_sabendo_ao_salvar(chave, modelo, parte):
    assert parte in cdados.problema_da_mensagem(chave, modelo)


def test_mensagem_propria_vale_mesmo_com_audio_e_video_de_como_assinar():
    assert cdados.mensagem_do_escritorio({"mensagens": {"link": "Meu texto {link}"}}, "link") == "Meu texto {link}"
    assert cdados.mensagem_do_escritorio({}, "link") is None
