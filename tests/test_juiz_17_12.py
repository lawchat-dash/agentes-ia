"""Juiz Claude de 17/12 (manhã, 212 conversas): follow-up que pula a pergunta do lead calado, nome tirado de frase,
dado dito como anotado sem estar, e-mail sem @, doença sem acidente no SDR e "vou considerar o número"."""
from __future__ import annotations

from types import SimpleNamespace

from app.cerebro import extrator, turno
from app.followup import agente

AA = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})


def test_follow_up_do_lead_calado_nao_pula_a_pergunta():
    historico = [{"autor": "lead", "texto": "Olá! Quero saber sobre o auxílio-acidente por sequela no punho."},
                 {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente que deixou a sequela no punho?"},
                 {"autor": "ia", "texto": "Oi! Pode me informar mais ou menos quando foi o acidente? Pode ser só o ano."}]
    linha = agente.ponto_da_retomada(historico, "sdr")
    assert "NÃO passe para a próxima" in linha and "ainda quer ajuda" in linha
    # O lead falou (sem responder) depois das perguntas: segue a regra antiga (a próxima do roteiro).
    historico.append({"autor": "lead", "texto": "vou ver a data e te falo"})
    historico.append({"autor": "ia", "texto": "Você lembra mais ou menos quando foi o acidente?"})
    assert "PRÓXIMA pergunta do roteiro" in agente.ponto_da_retomada(historico, "sdr")


def test_nome_tirado_de_frase_de_morador_ou_da_rua():
    assert extrator._nome_tirado_de_frase("morador de PORTO NACIONAL", "sou morador de porto nacional")
    assert extrator._nome_tirado_de_frase("Joel souza dos reis", "joel souza dos reis o cep nao lenbrop")
    assert not extrator._nome_tirado_de_frase("Marlene de Fátima Souza", "marlene de fatima souza")


def test_email_sem_arroba_de_provedor_conhecido_e_consertado():
    assert extrator._email_sem_arroba_consertado("fulanodetal2016gmail.com") == "fulanodetal2016@gmail.com"
    assert extrator._email_sem_arroba_consertado("joao.silvahotmail.com.br") == "joao.silva@hotmail.com.br"
    assert extrator._email_sem_arroba_consertado("não tenho") is None
    assert extrator._email_sem_arroba_consertado("gmail.com") is None


def test_diz_que_ja_tem_o_cpf_sem_o_cpf_anotado():
    s = turno.Saida(fatos_depois={"nome": "Marcelo Antunes Ribeiro", "endereco": "Rua A"}, fatos_novos=[])
    fala = "Não precisa mandar seus dados de novo: seu nome, CPF e endereço já estão aqui."
    assert turno._diz_que_ja_tem_dado(s, [fala]) == "o CPF"
    s.fatos_depois["cpf"] = "123.456.789-09"
    assert turno._diz_que_ja_tem_dado(s, [fala]) is None


def test_nome_de_tres_palavras_vale_como_nome_completo():
    s = turno.Saida(fatos_depois={"nome": "Marcelo Antunes Ribeiro"}, fatos_novos=[])
    turno._nome_completo_pelo_nome(s)
    assert s.fatos_depois["nome_completo"] == "Marcelo Antunes Ribeiro"
    s = turno.Saida(fatos_depois={"nome": "Gelson"}, fatos_novos=[])
    turno._nome_completo_pelo_nome(s)
    assert "nome_completo" not in s.fatos_depois


def test_doenca_do_coracao_sem_acidente_nao_segue_a_triagem():
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=[],
                      novas=["Sou Venezuela, 56 anos, sofro de hipertensão e um problema cardíaco, pode ser que me aposente"])
    assert turno._doenca_sem_acidente(e)
    assert turno._segue_triagem_do_acidente(["Me conta, na época do acidente você estava com carteira assinada?"])
    assert not turno._segue_triagem_do_acidente(["Você chegou a ter algum acidente, como queda ou batida?"])


def test_vou_considerar_o_numero_que_nao_veio():
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=[], novas=["Esse número o sr já nos informou"])
    assert turno._presume_o_que_o_lead_nao_disse(e, ["Vou considerar o número que você já informou."])
    assert not turno._presume_o_que_o_lead_nao_disse(e, ["Vou entender melhor o seu caso."])


def test_follow_up_respeita_a_data_e_o_presencial_que_o_lead_pediu():
    from datetime import datetime, timedelta, timezone

    agora = datetime(2026, 12, 10, 12, 0, tzinfo=timezone(timedelta(hours=-3)))
    cirurgia = agente.falas_finais_do_lead([
        {"autor": "lead", "texto": "Então vou fazer uma cirurgia, está marcada pra dia 21 dezembro."},
        {"autor": "ia", "texto": "Entendo."},
        {"autor": "lead", "texto": "deixa eu fazer minha cirurgia, deixa eu me recuperar"}])
    assert agente.espera_com_data(cirurgia, agora) == datetime(2027, 1, 4, 9, 0, tzinfo=agora.tzinfo)
    licenca = "a minha licença termina dia 19 de janeiro Quero começar no final da licença"
    assert agente.espera_com_data(licenca, agora).date().isoformat() == "2027-01-19"
    assert agente.espera_com_data("fico bom só no fim do ano", agora).date().isoformat() == "2027-01-05"
    assert agente.espera_com_data("meu filho nasceu dia 21 de dezembro", agora) is None
    assert agente.espera_com_data("Sim", agora) is None
    assert agente.presencial_ou_desistiu("Eu não vou mais fica com vc porque é online eu gosto pessoalmente")
    assert agente.presencial_ou_desistiu("Eu quero falar pessoalmente Sem ver vocês sem condição")
    assert not agente.presencial_ou_desistiu("Vocês atendem online? Moro longe")


def test_ja_recebi_do_seguro_desemprego_nao_vira_auxilio_acidente():
    """17/12 (Claudio 18c77ff0): "Mas já recebi" (seguro-desemprego) desqualificou como "já recebe o auxílio-acidente"."""
    fatos = [{"chave": "ja_recebe_auxilio_acidente", "valor": "sim", "trecho": "Mas já recebi"}]
    ext = extrator.conferir({"fatos": fatos}, ["Não lembro se tinha sido nesse", "Mas já recebi"], {})
    assert not ext.fatos and ext.rejeitados[0]["motivo"] == "beneficio_nao_citado"
    fatos = [{"chave": "ja_recebe_auxilio_acidente", "valor": "sim", "trecho": "eu já recebo um auxílio de acidente"}]
    ext = extrator.conferir({"fatos": fatos}, ["eu já recebo um auxílio de acidente"], {})
    assert [f.chave for f in ext.fatos] == ["ja_recebe_auxilio_acidente"]


def test_follow_up_para_com_bloqueio_sem_querer_e_sem_acidente():
    assert agente.nao_quer_contato([{"autor": "lead", "texto": "Me bloqueia, eu não quero nada"}])
    assert agente.nao_quer_contato([{"autor": "lead", "texto": "Desculpa, mandei mensagem sem querer"}])
    assert not agente.nao_quer_contato([{"autor": "lead", "texto": "Quero sim, me manda o áudio"}])
    assert agente.disse_que_nao_teve_acidente([{"autor": "lead", "texto": "É câncer, não foi acidente"}])
    assert agente.disse_que_nao_teve_acidente([{"autor": "lead", "texto": "Eu não sofri acidente"}])
    assert not agente.disse_que_nao_teve_acidente([{"autor": "lead", "texto": "Sofri um acidente de moto"}])


def test_acidente_antigo_pergunta_documento_antes_do_closer():
    s = turno.Saida(fatos_depois={"acidente_ano": 2003}, fatos_novos=[])
    assert turno.catalogo_sem_documento_desqualifica(AA, s)
    s = turno.Saida(fatos_depois={"acidente_ano": 2020}, fatos_novos=[])
    assert not turno.catalogo_sem_documento_desqualifica(AA, s)
