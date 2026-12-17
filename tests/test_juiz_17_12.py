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


def _apos(*falas, fatos=None):
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=[], novas=list(falas))
    s = turno.Saida(fatos_depois=dict(fatos or {}), fatos_novos=[])
    turno._aposentadoria_pedida_pela_fala(e, s)
    return s.fatos_depois.get("aposentadoria_pedida")


def test_deu_entrada_na_aposentadoria_desqualifica_o_auxilio_acidente():
    """Dono, 17/12 (Sousa & Costa, Fernando 681e4c0d): "já dei entrada na aposentadoria, fiz uma perícia, estou só
    esperando sair" e a IA seguiu o Auxílio-Acidente; depois "fui com um advogado do sindicato" e seguiu de novo."""
    from app.cerebro import catalogo
    assert _apos("Eu já dei entrada na aposentadoria, fiz uma perícia, estou só esperando sair da minha aposentadoria.") == "sim"
    assert _apos("Cancelaram o meu benefício para passar para a aposentadoria") == "sim"
    assert _apos("minha aposentadoria está em análise") == "sim"
    assert _apos("quero me aposentar um dia") is None
    assert _apos("a aposentadoria foi negada, dei entrada e negaram") is None
    assert _apos("dei entrada na aposentadoria da minha mãe") is None
    assert _apos("dei entrada na aposentadoria", fatos={"aposentadoria_pedida": "nao"}) == "nao"
    assert catalogo.motivo_vale(AA.config, "aposentadoria_pedida", "sim", {})
    destinos = ["sdr", "closer", "desqualificado"]
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=[], novas=["dei entrada na aposentadoria"])
    s = turno.Saida(fatos_depois={"aposentadoria_pedida": "sim"},
                    fatos_novos=[{"chave": "aposentadoria_pedida", "valor": "sim", "trecho": "dei entrada na aposentadoria"}])
    orientacao = turno._desqualificacao_no_closer(e, AA, s, "sdr", destinos)
    assert orientacao and "desqualificado" in orientacao and "sem confirmar" in orientacao
    # Advogado dito no SDR do Auxílio-Acidente: confirma uma vez e desqualifica.
    s = turno.Saida(fatos_depois={"tem_advogado_no_caso": "sim"},
                    fatos_novos=[{"chave": "tem_advogado_no_caso", "valor": "sim",
                                  "trecho": "Eu fui com um advogado, advogado do sindicato"}])
    orientacao = turno._desqualificacao_no_closer(e, AA, s, "sdr", destinos)
    assert orientacao and "advogado" in orientacao


def test_ir_ao_escritorio_com_dia_e_onde_fica_leva_o_audio_da_distancia():
    """Dono, 17/12 (Sousa & Costa 2f4801c8): "onde fica o escritório?" levou CNPJ, OAB e site colados, sem o áudio da
    distância; "Ok posso ir segunda feira no escritório" não virou pedido presencial nem alerta para a equipe."""
    frase = turno._quer_ir_ao_escritorio(["Ok posso ir segunda feira no escritório"])
    assert frase and turno._DIA_DA_VISITA.search(frase)
    assert turno._quer_ir_ao_escritorio(["posso ir no escritório"])
    assert not turno._quer_ir_ao_escritorio(["não preciso ir no escritório"])
    assert not turno._quer_ir_ao_escritorio(["onde fica o escritório?"])
    distancia = next(r for c, r, _t in turno._OBJECOES_DO_LEAD if c == "distancia")
    assert distancia.search("aqui deixa eu falar eu queria saber onde fica o escritorio seu ai")
    assert turno._PERGUNTA_DE_LUGAR.search("queria saber onde fica o escritorio")
    assert "CNPJ" in turno.ORIENTACAO_ENDERECO


def test_follow_up_que_pula_a_pergunta_nao_diz_que_anotou():
    historico = [{"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"},
                 {"autor": "lead", "texto": "2025"},
                 {"autor": "ia", "texto": "Você lembra mais ou menos em que mês de 2025 aconteceu?"},
                 {"autor": "lead", "texto": "Jogando bola rompi o lca"},
                 {"autor": "ia", "texto": "Poxa, sinto muito pela lesão no joelho. Em que mês de 2025 aconteceu?"}]
    linha = agente.ponto_da_retomada(historico, "sdr")
    assert "PRÓXIMA pergunta" in linha and "anotou" in linha and "que você comentou" not in linha


def test_link_com_espaco_volta_inteiro_e_mensagem_com_link_nao_se_parte():
    """Dono, 17/12 (Sousa & Costa 2f4801c8): "https://www. sousaecostaadvogados." num balão e "com/ Instagram..." no outro."""
    from app.cerebro import formatador
    t = formatador.limpar("Site: https://www. sousaecostaadvogados. com/ Instagram: https://www. instagram. "
                          "com/sousaecostaadvogados O atendimento é pelo WhatsApp.")
    assert "https://www.sousaecostaadvogados.com/" in t and "https://www.instagram.com/sousaecostaadvogados" in t
    assert formatador.link_sem_espacos("Fiz isso. com calma.") == "Fiz isso. com calma."
    longo = ("Frase comprida sobre o escritório e o atendimento. " * 12) + "Instagram: https://www.instagram.com/x"
    assert len(formatador.dividir(longo)) == 1


def test_noite_17_12_documento_atual_e_closer_sem_documento():
    """Juiz da noite (17/12): "da época não, tenho atual" virou documento = sim (Viana 9523c02f, acidente de 2004);
    a IA foi ao Closer com a CORRIJA do documento (Viana 5d2a145e, 2006); o follow-up copiou o exemplo "lesão".
    """
    historico = [{"autor": "você", "texto": "Você possui algum documento médico da época do acidente?"}]
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=historico,
                      novas=["Poxa , da época não.", "Tenho atual", "Uma ressonância"])
    s = turno.Saida(fatos_depois={"documento_medico": "sim", "acidente_ano": 2004},
                    fatos_novos=[{"chave": "documento_medico", "valor": "sim", "trecho": "Tenho atual"}])
    turno._documento_medico_pela_resposta(e, s)
    assert s.fatos_depois["documento_medico"] == "nao"
    assert [f["valor"] for f in s.fatos_novos if f["chave"] == "documento_medico"] == ["nao"]
    s2 = turno.Saida(fatos_depois={}, fatos_novos=[])
    turno._documento_medico_pela_resposta(turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={},
                                                        historico=historico, novas=["Tenho sim, o raio-x"]), s2)
    assert "documento_medico" not in s2.fatos_depois
    assert "?" in turno.PERGUNTA_DOCUMENTO_MEDICO
    historico = [{"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"},
                 {"autor": "lead", "texto": "Kk"}]
    assert "Só falta" in agente.ponto_da_retomada(historico, "sdr")


def _deriva(funcao, falas, historico=None, fatos=None):
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=historico or [], novas=list(falas))
    s = turno.Saida(fatos_depois=dict(fatos or {}), fatos_novos=[])
    funcao(e, s)
    return s.fatos_depois


def test_seis_graves_da_noite_17_12():
    """Coelho 09205053 (advogado na Justiça), Coelho 883d2e0d (invalidez feita pelo advogado), Meire 1ae8603d (advogada
    sumiu), Coelho e63db815 (foto do corte como documento), Cleyton 38364377 (CLT com "Sim pela empresa")."""
    from app.cerebro import extrator, resposta_curta
    f = _deriva(turno._advogado_pela_fala, ["Porque eu tive um acidente em 2022 e botei com o devogado já faz quase "
                                            "dois anos. E nada de sair esse recurso."])
    assert f.get("tem_advogado_no_caso") == "sim"
    assert _deriva(turno._advogado_pela_fala, ["Advogada sumiu"]).get("tem_advogado_no_caso") == "sim"
    assert _deriva(turno._advogado_pela_fala, ["Acidente foi feito invalidez ele advgdo fez"]).get(
        "tem_advogado_no_caso") == "sim"
    assert _deriva(turno._advogado_pela_fala, ["Não tenho advogado"]).get("tem_advogado_no_caso") is None
    assert _deriva(turno._invalidez_pela_fala, ["2002 acidente 2007 invalidez"]).get("aposentado") == "sim"
    assert _deriva(turno._invalidez_pela_fala, ["Acidente foi feito invalidez ele advgdo fez"]).get("aposentado") == "sim"
    assert _deriva(turno._invalidez_pela_fala, ["estou batalhando pra receber o aux acidente e também me aposentar por "
                                                "invalidez"]).get("aposentado") is None
    hist = [{"autor": "você", "texto": "Na época do acidente, você trabalhava de carteira assinada?"}]
    assert _deriva(turno._clt_pelo_sim, ["Sim pela empresa f t segurança mais eu trabalhava na parte da sede"],
                   historico=hist).get("vinculo_na_data") == "clt"
    assert _deriva(turno._clt_pelo_sim, ["Sim, mas não era registrado"], historico=hist).get("vinculo_na_data") is None
    foto = ("[O lead enviou uma imagem. O que dá para ver:] A imagem é uma foto de lesão na pele, mostrando um corte. "
            "Não é um documento, laudo ou qualquer material escrito.")
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=[{"autor": "lead", "texto": foto}],
                      novas=["Não"])
    assert turno._diz_que_recebeu_documento(e, ["A perda de força na mão é uma limitação. Recebi aqui os documentos médicos."])
    laudo = turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos={}, historico=[],
                          novas=["[O lead enviou o documento laudo.pdf] Laudo médico de 2023"])
    assert not turno._diz_que_recebeu_documento(laudo, ["Recebi aqui os documentos médicos."])
    # Assunto: "Comecei 05.06.80" à pergunta dos 10 anos não é a demissão; "Sim" à carteira não é o documento.
    hist2 = [{"autor": "você", "texto": "Somando todos os empregos, você trabalhou de carteira assinada por mais de 10 anos?"}]
    assert resposta_curta.fora_do_assunto("demissao_ano", "Comecei 05.06.80 na consul", hist2,
                                          ["Comecei 05.06.80 na consul"], extrator.normalizar)
    hist3 = [{"autor": "você", "texto": "Você estava registrada com carteira assinada quando aconteceu o acidente?"}]
    assert resposta_curta.fora_do_assunto("documento_medico", "Sim", hist3, ["Sim"], extrator.normalizar)
    assert extrator._SERVIDOR_CONCURSADO.search("eu sou funcionario da prefeitura, concursado, certo")


def test_renda_por_semana_segura_o_closer_do_bpc():
    assert turno._RENDA_SEM_MES.search("seiscentos e cinquenta por semana + bolsa familia 690 por mes")
    assert not turno._RENDA_SEM_MES.search("1200 por mes")
    assert "por mês" in turno.PERGUNTA_RENDA_DO_MES
