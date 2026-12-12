"""Teste do dono na Karina e na Paloma (12/12): coleta com cara de robô."""
from app.cerebro import turno


def _entrada(novas, historico=()):
    return turno.Entrada(escritorio="Escritório Teste", agente="Elisa", etapa="contratos", novas=list(novas),
                         historico=list(historico))


def _t(texto):
    return {"tipo": "texto", "texto": texto}


def test_eco_do_dado_sai_e_a_pergunta_fica():
    casos = [
        ("Joao Vitor duarte teste", "Ótimo, já tenho o nome completo do seu filho: Joao Vitor Duarte Teste."),
        ("ele brasileiro de minas gerais", "O Joao Vitor é brasileiro de Minas Gerais."),
        ("João pedro duarte teste, marcela duarte teste", "Obrigado por informar os nomes da mãe e do pai do João Vitor."),
    ]
    for fala, eco in casos:
        saida = turno.Saida()
        msgs = turno._coleta_sem_eco(_entrada([fala]), saida, [_t(eco), _t("Agora, qual é o CPF dele?")])
        assert [m["texto"] for m in msgs] == ["Agora, qual é o CPF dele?"], eco


def test_explicacao_e_resumo_ficam():
    saida = turno.Saida()
    msgs = [_t("O contrato é assinado pelo celular, sem sair de casa."), _t("Qual é o seu e-mail?")]
    assert turno._coleta_sem_eco(_entrada(["casa"]), saida, msgs) == msgs
    resumo = [_t("Confere o resumo dos dados:\nNome: Joao Vitor\nCPF: 000"), _t("Está tudo certo?")]
    assert turno._coleta_sem_eco(_entrada(["Joao Vitor"]), saida, resumo) == resumo


def test_email_diz_que_nao_e_obrigatorio():
    saida = turno.Saida()
    msgs = turno._email_opcional(saida, [_t("Agora, por favor, me informe seu e-mail para contato.")])
    assert msgs[0]["texto"] == "Agora, por favor, me informe seu e-mail para contato. " + turno.TEXTO_EMAIL_OPCIONAL
    ja = [_t("Qual o seu e-mail? Se não tiver, seguimos sem.")]
    assert turno._email_opcional(saida, ja) == ja
    saida.fatos_depois["email"] = "a@b.com"
    assert turno._email_opcional(saida, [_t("Qual o seu e-mail?")]) == [_t("Qual o seu e-mail?")]


def test_filho_a_vira_filho_quando_o_lead_disse_meu_filho():
    saida = turno.Saida()
    msgs = turno._sem_genero_neutro(_entrada(["sim"], [{"autor": "lead", "texto": "e um bpc para meu filho"}]), saida,
                                    [_t("Pra começar, me passa o nome completo do(a) seu(sua) filho(a)? Como está a rotina dele(a)?")])
    assert msgs[0]["texto"] == "Pra começar, me passa o nome completo do seu filho? Como está a rotina dele?"
    msgs = turno._sem_genero_neutro(_entrada(["minha filha"]), turno.Saida(), [_t("O(a) seu(sua) filho(a) estuda?")])
    assert msgs[0]["texto"] == "A sua filha estuda?"


def test_chega_e_bloquear_param_e_dopei_e_risco():
    assert turno._pediu_para_parar_numa_palavra(["por favor chega"])
    assert turno._pediu_para_parar_numa_palavra(["chegaaaa"])
    assert turno._pediu_para_parar_numa_palavra(["bom melhor e eu bloquear pois já não aguento"])
    assert turno._pediu_para_parar_numa_palavra(["quero mais fala da minha vida com ia não"])
    assert not turno._pediu_para_parar_numa_palavra(["chegou o laudo hoje"])
    assert not turno._pediu_para_parar_numa_palavra(["chega de sofrer, quero o benefício dele"])
    assert turno._risco_a_vida(["ontem pedi o meu outro filho olhar ele pra mim veio mim dopei", "se não eu ia fazer merda"])
    assert not turno._risco_a_vida(["ele fez besteira na escola"])


def test_cadastro_nao_e_nome():
    from app.cerebro.catalogo import nome_valido
    assert not nome_valido("Cadastro Único")
    assert nome_valido("Carlos")


def test_vou_olhar_na_carteira_e_pausa_e_anuncio_de_novo_nao_e_resposta():
    assert turno._vai_procurar(["Vou olhar na minha carteira de trabalho aqui"])
    assert turno.horas_da_pausa(["Vou olhar na minha carteira de trabalho aqui"]) == 4
    assert not turno._vai_procurar(["vou ver se consigo o benefício pro meu pai que tem 70 anos e mora comigo em casa"])
    hist = [{"autor": "você", "texto": "Qual foi a última vez que trabalhou de carteira assinada?"}]
    e = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="periododegraca",
                      novas=["Olá! Gostaria de mais informações sobre o auxílio acidente."], historico=hist)
    assert turno._so_texto_de_anuncio(e)
    e2 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr",
                       novas=["Olá! Gostaria de mais informações sobre o auxílio acidente."], historico=[])
    assert not turno._so_texto_de_anuncio(e2)
    e3 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=["Foi em março de 2019"], historico=hist)
    assert not turno._so_texto_de_anuncio(e3)


def test_comeco_com_audio_que_nao_abriu_vira_abertura():
    from app.midia import AUDIO_NAO_OUVIDO
    e = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=[AUDIO_NAO_OUVIDO], historico=[])
    assert turno._comeco_sem_leitura(e)
    e2 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=[AUDIO_NAO_OUVIDO],
                       historico=[{"autor": "você", "texto": "Em que ano foi o acidente?"}])
    assert not turno._comeco_sem_leitura(e2)
    e3 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=["Olá"], historico=[])
    assert not turno._comeco_sem_leitura(e3)
