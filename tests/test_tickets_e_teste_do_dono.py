"""Teste do dono (28/11) e tickets dos escritórios: uma pergunta por vez, sequela contada, advogado de antes e
desconfiança com os dados do escritório."""
from app.cerebro import extrator, turno


def _saida():
    return turno.Saida() if hasattr(turno, "Saida") else None


def test_eco_de_confirmacao_sai_quando_ha_outra_pergunta():
    saida = _saida()
    msgs = [{"tipo": "texto", "texto": "Entendi, João. Você recebeu auxílio-doença por 8 meses, certo?"},
            {"tipo": "texto", "texto": "O acidente gerou alguma sequela ou limitação, mesmo que leve?"}]
    novas = turno._sem_eco_de_confirmacao(saida, msgs, "", False)
    assert [m["texto"] for m in novas] == ["Entendi, João.", msgs[1]["texto"]]


def test_eco_unico_fica_e_confirmacao_de_desqualificar_fica():
    saida = _saida()
    so = [{"tipo": "texto", "texto": "Foi em maio de 2023, certo?"}]
    assert turno._sem_eco_de_confirmacao(saida, so, "", False) == so
    aposentado = [{"tipo": "texto", "texto": "Só pra eu não errar: você é aposentado, certo?"},
                  {"tipo": "texto", "texto": "E qual o seu nome?"}]
    assert turno._sem_eco_de_confirmacao(saida, aposentado, "", False) == aposentado
    assert turno._perguntas_juntas([m["texto"] for m in aposentado], "", False) == 2


def test_duas_perguntas_contam_menos_roteiro_e_contrato():
    assert turno._perguntas_juntas(["Faz sentido pra você? Podemos seguir com sua ficha?"], "", False) == 2
    roteiro = "Envie exatamente: Ficou claro pra você como funciona?"
    assert turno._perguntas_juntas(["Ficou claro pra você como funciona?", "Podemos seguir?"], roteiro, False) == 1
    assert turno._perguntas_juntas(["CPF: 123.456.789-09. Está tudo correto? Posso gerar o contrato?"], "", True) == 0


def test_desconfianca_e_dados_do_escritorio():
    assert turno._lead_desconfia(["eu to achando que isso e golpe nao sei nao"])
    assert not turno._lead_desconfia(["foi engano, desculpa"])
    conhecimento = {"dados_escritorio": "Escritório X\nOAB/SP 123.456\nCNPJ 12.345.678/0001-90"}
    assert turno._faltam_dados_do_escritorio(["Pode confiar, aqui não tem golpe."], conhecimento)
    assert not turno._faltam_dados_do_escritorio(["Somos o Escritório X, OAB/SP 123.456."], conhecimento)
    assert not turno._faltam_dados_do_escritorio(["Pode confiar."], {})


def test_pergunta_de_sequela_ja_informada_e_barrada():
    achados = turno._pergunta_de_dado_informado(["O acidente gerou alguma sequela ou limitação, mesmo que leve?"],
                                                {"sequela": "sim"})
    assert achados == ["a sequela"]


def test_sequela_contada_e_advogado_de_antes():
    n = extrator.normalizar
    assert extrator._SEQUELA_CONTADA.search(n("to ai até hoje com muita dificuldade de andar"))
    assert not extrator._SEQUELA_CONTADA.search(n("caí de moto em 2020"))
    antes = n("a advogada tinha mexido pra mim, mas foi negada, eu falei que ela pode deixar quieta")
    assert extrator._ADVOGADO_DE_ANTES.search(antes) and not extrator._ADVOGADO_HOJE.search(antes)
    assert not extrator._ADVOGADO_DE_ANTES.search(n("tenho advogado sim"))


def test_disse_que_enviou_sem_enviar():
    n = turno.normalizar_texto
    assert turno._DISSE_QUE_ENVIOU.search(n("Enviei o contrato para o seu e-mail"))
    assert turno._DISSE_QUE_ENVIOU.search(n("Já te enviei o áudio explicando, conseguiu ouvir?"))
    assert not turno._DISSE_QUE_ENVIOU.search(n("Você recebeu o áudio?"))


def test_lead_sem_email_e_desconfianca_e_verdade_tudo():
    from app.cerebro.turno import Entrada
    hist = [{"autor": "você", "texto": "E qual o seu e-mail, João? Se não tiver, sem problema, seguimos sem."}]
    assert turno._sem_email_agora(Entrada("e", "a", "contratos", ["não"], historico=hist))
    assert turno._sem_email_agora(Entrada("e", "a", "contratos", ["ja falei não tenho"], historico=hist))
    assert not turno._sem_email_agora(Entrada("e", "a", "contratos", ["joao@x.com"], historico=hist))
    assert turno._lead_desconfia(["consegui sim entender,mais e verdade tudo isso que falou?"])


def test_nome_completo_minusculo_vira_maiusculo():
    from tests.test_laco_clt import _produto
    prod = _produto()
    assert prod.validar_valor("nome_completo", "joao vitor da silva teste") == "Joao Vitor da Silva Teste"
    assert prod.validar_valor("nome_completo", "João McDonald") == "João McDonald"


def test_advogado_de_outro_assunto_nao_conta():
    from tests.test_laco_clt import _produto
    n = extrator.normalizar
    aux = _produto()
    assert extrator._advogado_de_outro_assunto(n("Sim, tenho advogado, mas é do meu BPC"), aux)
    assert extrator._advogado_de_outro_assunto(n("tenho advogada no processo trabalhista"), aux)
    assert not extrator._advogado_de_outro_assunto(n("tenho advogado sim"), aux)
    assert not extrator._advogado_de_outro_assunto(n("tenho advogado cuidando do auxílio acidente"), aux)


def test_advogado_do_bpc_conta_no_produto_bpc():
    from app.cerebro import catalogo
    bpc = catalogo.ProdutoCatalogo(papeis=["sdr", "closer", "contratos", "assinatura", "desqualificado"],
                                   config={"catalogo": {"slug": "bpc-loas-geral-v2"}}).para_o_papel("sdr")
    n = extrator.normalizar
    assert not extrator._advogado_de_outro_assunto(n("tenho advogado no meu BPC"), bpc)
    assert extrator._advogado_de_outro_assunto(n("tenho advogado na aposentadoria do meu marido"), bpc)


def test_acidente_de_crianca():
    assert turno._acidente_de_crianca(["meu filho teve o acidente quando tinha 7 anos"])
    assert turno._acidente_de_crianca(["minha filha de 11 anos quebrou o braço"])
    assert turno._acidente_de_crianca(["quando eu era criança caí da laje"])
    assert not turno._acidente_de_crianca(["eu tinha 25 anos quando bati de moto"])
    assert not turno._acidente_de_crianca(["faz 7 anos que aconteceu"])
    assert not turno._acidente_de_crianca(["eu tinha 15 anos e trabalhava de aprendiz"])


def test_frase_repetida_sai_e_desqualificado_encerra():
    from app.cerebro.turno import Entrada
    hist = [{"autor": "você", "texto": "Analisei com atenção o que você me contou. Sei que não é a resposta que você esperava."},
            {"autor": "lead", "texto": "não"}]
    saida = turno.Saida()
    msgs = [{"tipo": "texto", "texto": "Entendo, sei que não é a resposta que você esperava."},
            {"tipo": "texto", "texto": "Antes de encerrar, pode me avaliar com uma nota de 1 a 5 sobre o atendimento?"}]
    novas = turno._sem_frase_repetida(Entrada("e", "a", "desqualificado", ["não"], historico=hist), saida, msgs)
    assert [m["texto"] for m in novas] == ["Entendo.", msgs[1]["texto"]]
    assert turno._resposta_pede_algo(msgs)
    assert not turno._resposta_pede_algo([{"tipo": "texto", "texto": "Obrigada pela nota! Fico à disposição."}])


def test_barra_n_escrita_vira_quebra_de_linha():
    from app.cerebro import formatador
    bs = chr(92)
    saida = formatador.limpar("Me confirma se é isso mesmo?" + bs * 2 + "n" + bs * 2 + "nResumo do que entendi:")
    assert bs not in saida and "Resumo do que entendi:" in saida
    assert formatador.limpar("estrelas!" + bs) == "estrelas!"


def test_desqualificado_entrada_primeiro_e_explicacao_depois():
    papeis = {"desqualificado": {"mensagem_troca": "Analisei com atenção o que você me contou e não vamos conseguir seguir."}}
    msgs = [{"tipo": "texto", "texto": "Como seu filho tinha 8 anos e não trabalhava, ele não estava coberto pelo INSS."}]
    novas = turno._com_frase_de_troca(turno.Saida(), msgs, "desqualificado", papeis, "sdr")
    assert novas[0]["texto"].startswith("Analisei com atenção") and novas[-1]["texto"].startswith("Como seu filho")


def test_campos_opcionais_sem_resposta_e_endereco_do_escritorio():
    from app.cerebro.turno import Entrada
    def ent(pergunta, resposta):
        return Entrada("e", "a", "contratos", [resposta], historico=[{"autor": "você", "texto": pergunta}])
    assert turno._campo_sem_resposta_agora(ent("Carlos, qual é a sua data de nascimento completa, por favor?",
                                               "Não sei te informar minha data de nascimento completa agora.")) == "data_nascimento"
    assert turno._campo_sem_resposta_agora(ent("E o seu RG?", "Não estou com o RG em mãos agora.")) == "rg"
    assert turno._campo_sem_resposta_agora(ent("Qual o seu e-mail?", "Não tenho e-mail.")) == "email"
    assert turno._campo_sem_resposta_agora(ent("Qual o seu RG?", "12.345.678")) is None
    fatos = {"endereco": "Avenida Paulista"}
    assert turno._endereco_do_lead_como_escritorio(
        ["Nosso escritório fica na Avenida Paulista, nº 184, apto 12, Bela Vista."], fatos, {"dados_escritorio": "Rua X, 10"})
    assert not turno._endereco_do_lead_como_escritorio(
        ["Endereço: Avenida Paulista, nº 184"], fatos, {"dados_escritorio": "Rua X, 10"})


def test_servidor_so_desqualifica_com_regime_proprio():
    from app.cerebro.extrator import Extracao, FatoExtraido, normalizar
    aceitas = {"vinculo_na_data"}
    ext = Extracao(fatos=[FatoExtraido("vinculo_na_data", "servidor_estatutario", "contrato na prefeitura")])
    extrator._servidor_pelo_regime(ext, [{"autor": "você", "texto": "Como era o seu trabalho?"}],
                                   ["eu tinha contrato na prefeitura"], aceitas, normalizar)
    assert not ext.fatos and ext.rejeitados[0]["motivo"] == "servidor_sem_regime"
    pergunta = [{"autor": "você", "texto": "No seu contracheque, o desconto da previdência era do INSS ou de um "
                                          "instituto próprio da prefeitura ou do estado?"}]
    ext = Extracao(fatos=[])
    extrator._servidor_pelo_regime(ext, pergunta, ["era INSS sim"], aceitas, normalizar)
    assert [(f.chave, f.valor) for f in ext.fatos] == [("vinculo_na_data", "clt")]
    ext = Extracao(fatos=[])
    extrator._servidor_pelo_regime(ext, pergunta, ["era do instituto da prefeitura"], aceitas, normalizar)
    assert [(f.chave, f.valor) for f in ext.fatos] == [("vinculo_na_data", "servidor_estatutario")]
    ext = Extracao(fatos=[])
    extrator._servidor_pelo_regime(ext, pergunta, ["não sei"], aceitas, normalizar)
    assert not ext.fatos and ext.rejeitados[0]["motivo"] == "regime_nao_sabe"
