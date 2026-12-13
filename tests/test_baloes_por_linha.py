"""Balões por linha (dono, 12/12, Paloma): duas falas do roteiro separadas por uma quebra só iam num balão."""
from app.cerebro.formatador import formatar


def _textos(texto: str) -> list[str]:
    return [p["texto"] for p in formatar([{"tipo": "texto", "texto": texto}])]


def test_duas_falas_numa_quebra_viram_dois_baloes_e_vocea_volta_a_voce():
    saida = _textos("Com uma única guia paga antes do parto, dá para pedir o Salário-Maternidade, e a gente cuida de "
                    "tudo pra você 💗\nPra eu seguir com o seu pedido: hoje vocêa tem algum advogado cuidando desse "
                    "Salário-Maternidade?")
    assert len(saida) == 2
    assert saida[0].endswith("💗")
    assert saida[1] == "Pra eu seguir com o seu pedido: hoje você tem algum advogado cuidando desse Salário-Maternidade?"


def test_dados_do_escritorio_ficam_num_balao_so():
    texto = ("Aqui estão os dados do escritório:\nCNPJ: 00.000.000/0001-00\n📍 Endereço Av. Central, 10, Centro\n"
             "📧 E-mail: contato@exemplo.com")
    assert len(_textos(texto)) == 1


def test_frase_quebrada_no_meio_continua_junta():
    texto = "Entendi, você trabalhou de carteira assinada até o ano passado e\ndepois ficou sem registro, certo?"
    assert len(_textos(texto)) == 1


def test_vocês_nao_muda():
    assert _textos("Vocês já têm o laudo do neuropediatra em mãos hoje?") == ["Vocês já têm o laudo do neuropediatra em mãos hoje?"]


def test_marcador_vazado_e_idade_do_bpc_idoso():
    assert _textos("Antes de mais nada, [nome do beneficiário] já recebe algum benefício?") == [
        "Antes de mais nada, quem vai receber já recebe algum benefício?"]
    assert _textos("[Enviando áudio de honorários]") == []
    assert _textos("Assine aqui: [[LINK_ASSINATURA_CONTRATO]]") == ["Assine aqui:"]
    assert _textos("É para idoso com 64 anos ou mais.") == ["É para idoso com 65 anos ou mais."]
    assert _textos("O BPC é pago a partir de 64 anos.") == ["O BPC é pago a partir de 65 anos."]
    assert _textos("Você tem 64 anos, então em julho completa 65.") == ["Você tem 64 anos, então em julho completa 65."]


def test_alcancou_64_anos_vira_65():
    from app.cerebro.formatador import limpar

    assert "65 anos" in limpar("A sua idade ainda não alcançou os 64 anos, e o BPC é a partir de 65.")
    assert "64 anos" in limpar("Você me disse que tem 64 anos.")
    assert "menos de 65 anos" in limpar("Para pessoas com menos de 64 anos, é preciso ter uma condição de saúde.")
