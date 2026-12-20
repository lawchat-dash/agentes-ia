"""Relatório do teste real do dono (30/11, Salário-Maternidade): travas que barravam a pergunta certa (e a lead recebia
"Tem mais alguma coisa sobre o seu caso?"), nome com letra repetida, grafia do benefício, balão dobrado, "Você sabia
disso?", frase de passagem depois da pergunta de licença e a etiqueta "🤖 IA Desativada" quando a IA sai da conversa."""
from types import SimpleNamespace

from app import ia_controle
from app.cerebro import formatador, turno


def test_pergunta_do_b2_e_do_b3_nao_e_a_situacao_ja_informada():
    fatos = {"situacao": "pos_parto"}
    assert turno._pergunta_de_dado_informado(["Me diga Andreia, o que você fazia na época em que o bebê nasceu?"], fatos) == []
    assert turno._pergunta_de_dado_informado(
        ["Na data em que o bebê nasceu, você estava trabalhando de carteira assinada?"], fatos) == []
    assert turno._pergunta_de_dado_informado(["Você está grávida?"], fatos)


def test_lead_respondeu_so_uma_das_duas_perguntas_a_outra_pode_voltar():
    historico = [{"autor": "você", "texto": "Você é empregada doméstica, babá ou cuidadora registrada em casa de família?\n"
                                            "Você já possui advogado atuando no Salário-Maternidade?"},
                 {"autor": "lead", "texto": "eu empregada mesmo de faxina"}]
    entrada = SimpleNamespace(historico=historico, novas=["eu empregada mesmo de faxina"], fatos={}, etapa="sdr")
    assert turno._pergunta_igual_seguida(entrada, ["Você já possui advogado atuando no Salário-Maternidade?"]) is None
    so_uma = [{"autor": "você", "texto": "Você já possui advogado atuando no Salário-Maternidade?"},
              {"autor": "lead", "texto": "ok"}]
    entrada = SimpleNamespace(historico=so_uma, novas=["ok"], fatos={}, etapa="sdr")
    assert turno._pergunta_igual_seguida(entrada, ["Você já possui advogado atuando no Salário-Maternidade?"])


def test_nome_com_letra_repetida_e_minusculo():
    saida = turno._nome_sem_letra_repetida([{"tipo": "texto", "texto": "Obrigada por compartilhar, raysssssaaa lemos."}],
                                           {"nome": "raysssssaaa lemos"})
    assert saida[0]["texto"] == "Obrigada por compartilhar, Raysa Lemos."
    assert turno.nome_arrumado("rayssssssaaa LEMOS da silva") == "Raysa Lemos da Silva"
    intacto = [{"tipo": "texto", "texto": "Isso mesmo, a carteira assinada conta. Veja www.site.com.br"}]
    assert turno._nome_sem_letra_repetida(intacto, {"nome": "Ana"}) == intacto


def test_balao_quase_igual_na_mesma_resposta_sai():
    saida = turno._sem_balao_dobrado([
        {"tipo": "texto", "texto": "Entendi que ela estava desempregada quando o bebê nasceu."},
        {"tipo": "texto", "texto": "Então, ela estava desempregada quando o bebê nasceu!"},
        {"tipo": "texto", "texto": "Ela já chegou a pedir esse benefício no INSS?"}])
    assert [m["texto"] for m in saida] == ["Entendi que ela estava desempregada quando o bebê nasceu.",
                                          "Ela já chegou a pedir esse benefício no INSS?"]


def test_grafia_do_beneficio_e_sem_voce_sabia_disso():
    texto = formatador.limpar("Dá para pedir o salário-maternidade. Esse benefício é pago para a mãe. Você sabia disso? "
                              "https://gov.br/salario-maternidade")
    assert "Salário-Maternidade" in texto and "sabia" not in texto and "gov.br/salario-maternidade" in texto


def test_frase_de_passagem_vem_antes_da_pergunta_de_licenca():
    papeis = {"closer": {"mensagem_troca": "Maravilha! Nós podemos ajudar no seu caso."}}
    saida = SimpleNamespace(eventos=[])
    mensagens = [{"tipo": "texto", "texto": "Perfeito!"},
                 {"tipo": "texto", "texto": "Posso te explicar como funciona o Salário-Maternidade?"}]
    feitas = turno._com_frase_de_troca(saida, mensagens, "closer", papeis, "sdr")
    assert [m["texto"] for m in feitas][-2:] == ["Maravilha! Nós podemos ajudar no seu caso.",
                                                "Posso te explicar como funciona o Salário-Maternidade?"]


def test_pergunta_de_licenca_nao_segura_a_passagem():
    papeis = {"closer": {"mensagem_troca": "Maravilha! Nós podemos ajudar no seu caso."}}
    entrada = SimpleNamespace(fatos={})
    saida = SimpleNamespace(eventos=[], fatos_novos=[], fatos_depois={})
    mensagens = [{"tipo": "texto", "texto": "Posso te explicar como funciona o Salário-Maternidade?"}]
    assert turno._segurar_transferencia(entrada, saida, "closer", mensagens, papeis, "sdr") == "closer"
    outra = [{"tipo": "texto", "texto": "Você trabalhava de carteira assinada quando o bebê nasceu?"}]
    assert turno._pergunta_aberta_sem_a_frase(outra, "closer", papeis)            # 20/12: conselho; a IA decide
    assert not turno._pergunta_aberta_sem_a_frase(mensagens, "closer", papeis)
    assert turno._segurar_transferencia(entrada, saida, "contratos", outra, {"contratos": papeis["closer"]}, "sdr") == ""


def test_pausa_da_lawchat_religa_pela_etiqueta():
    for motivo in ("pediu_humano", "sinal:outro_beneficio", "analise_manual:faltam_fatos", "trava_persistente"):
        assert ia_controle.pausa_da_lawchat(motivo)
    for motivo in ("humano_assumiu", None, "", "sinalizado"):
        assert not ia_controle.pausa_da_lawchat(motivo)


# ---- teste do dono no BPC (30/11, tarde)

def test_letra_acentuada_escapada_com_seis_digitos_volta():
    import json
    from app.modelo import saneado
    dados = json.loads(r'{"t": "perguntas r\u0000E1pidas, o benef\u0000EDcio, voc\u0000EA, a\u0000E7\u0000E3o \u001F497"}')
    assert saneado(dados) == {"t": "perguntas rápidas, o benefício, você, ação 💗"}


def test_cadunico_respondido_nao_volta():
    historico = [{"autor": "você", "texto": "Você já sabe se a família tem o CadÚnico atualizado, que é o cadastro do CRAS?"},
                 {"autor": "lead", "texto": "nao temos"}]
    entrada = SimpleNamespace(historico=historico, novas=["somos 3"])
    assert turno._cadunico_respondido(entrada) == "nao temos"
    assert turno._pergunta_de_dado_informado(["Você poderia me confirmar se o CadÚnico da família está atualizado?"],
                                             {turno.MARCA_CADUNICO: "nao temos"})
    assert turno._cadunico_respondido(SimpleNamespace(historico=[], novas=["oi"])) == ""


def test_entendi_que_repete_sai_e_entendo_fica():
    def textos(*t):
        return [{"tipo": "texto", "texto": x} for x in t]
    assert [m["texto"] for m in turno._sem_entendi_que_repete(
        textos("Entendi, vocês não têm o CadÚnico atualizado.", "A família tem alguma renda por mês?"), {})] == \
        ["A família tem alguma renda por mês?"]
    assert turno._sem_entendi_que_repete(textos("Entendi, Daniela. Agora, quanto entra por mês?"), {})[0]["texto"] == \
        "Agora, quanto entra por mês?"
    acolhe = textos("Entendo, deve ser um desafio cuidar dele.", "Como ele está na escola?")
    assert turno._sem_entendi_que_repete(acolhe, {}) == acolhe
    assert turno._sem_entendi_que_repete(textos("Entendi, Ana."), {}) == textos("Entendi, Ana.")


def test_o_proprio_beneficiario_nao_e_outro_beneficiario():
    produto = SimpleNamespace(beneficio="bpc", familia="bpc", config={}, slug="bpc-loas-autismo-v2")
    saida = SimpleNamespace(fatos_depois={"outros_beneficiarios": "daniel, autista", "beneficiario_nome": "Daniel"},
                            sinais=[], eventos=[], fatos_novos=[])
    entrada = SimpleNamespace(fatos={})
    if turno._familia(produto).startswith("bpc"):
        assert turno._mais_de_um_beneficiario(entrada, produto, saida, "sdr") is None and not saida.eventos


def test_nome_do_beneficio_nao_e_outra_pessoa():
    # Teste do dono (07/12): "Olá quero falar de bpc loas" virou outros_beneficiarios = "bpc loas" e a equipe foi avisada.
    produto = SimpleNamespace(beneficio="bpc", familia="bpc", config={}, slug="bpc-loas-geral-v2")
    for valor in ("bpc loas", "BPC Loas", "o benefício", "autismo", "BPC/LOAS do idoso"):
        saida = SimpleNamespace(fatos_depois={"outros_beneficiarios": valor}, sinais=[], eventos=[], fatos_novos=[])
        if turno._familia(produto).startswith("bpc"):
            assert turno._mais_de_um_beneficiario(SimpleNamespace(fatos={}), produto, saida, "sdr") is None, valor
            assert not saida.eventos, valor
    # Pessoa de verdade (nome ou parente) continua avisando.
    for valor in ("meu irmão", "a mãe dela", "Pedro"):
        saida = SimpleNamespace(fatos_depois={"outros_beneficiarios": valor}, sinais=[], eventos=[], fatos_novos=[],
                                controle={})
        assert turno._parece_pessoa(turno.normalizar_texto(valor)), valor


def test_obrigada_a_cada_resposta_sai():
    def textos(*t):
        return [{"tipo": "texto", "texto": x} for x in t]
    assert turno._sem_entendi_que_repete(
        textos("Obrigada, Ana. E quanto vocês gastam por mês com o tratamento do Daniel?"), {})[0]["texto"] == \
        "E quanto vocês gastam por mês com o tratamento do Daniel?"
    assert [m["texto"] for m in turno._sem_entendi_que_repete(
        textos("Obrigada por compartilhar, Ana.", "Quanto ele recebe por mês?"), {})] == ["Quanto ele recebe por mês?"]


# ---- teste do dono no Auxílio-Acidente (01/12)

def test_profissao_nao_vira_nome():
    from app.cerebro import catalogo
    assert catalogo.nome_valido("carpinteiro") is None and catalogo.nome_valido("Digitador") is None
    assert catalogo.nome_valido("Rogério Silva") == "Rogério Silva" and catalogo.nome_valido("Ribeiro") == "Ribeiro"


def test_e_sozinho_vale_como_sim():
    from app.cerebro import resposta_curta
    from app.cerebro.extrator import normalizar
    for texto in ("é", "eh", "é sim", "é isso"):
        assert resposta_curta.sim_nao(normalizar(texto), texto)[0] == "sim"
    assert resposta_curta.sim_nao(normalizar("e o valor?"), "e o valor?") is None


def test_confirmar_clt_ja_dita_e_eco_mas_motivo_de_desqualificar_confirma():
    assert turno._pergunta_de_dado_informado(
        ["Perfeito, Rogério. Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu, certo?"],
        {"vinculo_na_data": "clt"})
    assert turno._pergunta_de_dado_informado(["Só pra confirmar: você tem advogado nesse caso, certo?"],
                                             {"tem_advogado_no_caso": "sim"}) == []


# ---- teste do dono no Auxílio-Acidente de um escritório (04/12)

def test_faz_a_faz_sentido_e_resposta_e_nao_vazio():
    historico = [{"autor": "você", "texto": "Faz sentido para você?"}]
    assert turno._ecoa_a_pergunta(SimpleNamespace(historico=historico), ["faz"])
    historico = [{"autor": "você", "texto": "Essas vantagens fariam diferença no seu dia a dia?"}]
    assert turno._ecoa_a_pergunta(SimpleNamespace(historico=historico), ["fariam"])
    assert not turno._ecoa_a_pergunta(SimpleNamespace(historico=historico), ["kkk"])
    assert "💗" not in turno.LINHA_SEM_CONTEUDO


def test_pergunta_no_meio_da_lista_de_vantagens_vai_para_o_fim():
    texto = formatador.limpar("Quero te mostrar o que muda.\n✅ Renda extra mensal.\n✅ Retroativo de até 5 anos.\n"
                              "Essas vantagens fariam diferença no seu dia a dia?\n✅ Você continua trabalhando.")
    baloes = texto.split("\n\n")
    assert baloes[-1] == "Essas vantagens fariam diferença no seu dia a dia?"
    assert all("?" not in b for b in baloes[:-1])


def test_aposentadoria_dita_de_passagem_vira_fato():
    from app.cerebro import extrator
    def vale(t):
        n = extrator.normalizar(t)
        return bool(extrator._APOSENTADO_NA_FALA.search(n)) and not extrator._NAO_E_APOSENTADO_HOJE.search(n)
    assert vale("Entendi sim, posso ir te pagando com o dinheiro da minha aposentadoria?")
    assert vale("consegui eu me aposentei recentemente")
    assert not vale("vou me aposentar ano que vem") and not vale("dei entrada na minha aposentadoria")
    assert not vale("minha aposentadoria foi cortada")


def test_abertura_de_robo_sai_antes_da_pergunta():
    def primeiro(t):
        return turno._sem_entendi_que_repete([{"tipo": "texto", "texto": t}], {}, ["Qual o seu nome?"])[0]["texto"]
    assert primeiro("Anotado! Agora me passa o seu CPF?") == "Agora me passa o seu CPF?"
    assert primeiro("Anotei seu nome. Qual é o seu CPF?") == "Qual é o seu CPF?"
    assert primeiro("Certo, Ana. Qual o número da casa?") == "Qual o número da casa?"
    assert primeiro("Entendi, depende do serviço. Quanto você tira por mês?").startswith("Entendi, depende")
    assert primeiro("Perfeito! Estamos gerando o seu contrato.") == "Perfeito! Estamos gerando o seu contrato."


def test_cep_sem_emoji_e_em_frase():
    from app.cerebro import catalogo
    regra = catalogo.FORMATO_FERRAMENTAS["buscar_cep"]
    assert "📍" not in regra and "Achei aqui:" in regra


def test_o_beneficiario_sem_nome_anotado_nao_vira_outra_pessoa():
    # Teste do dono (07/12): "Lucas e ele se chama Miguel" (o sobrinho de 16 anos, TDAH) virou
    # outros_beneficiarios = "Miguel, 16, TDAH" sem beneficiario_nome, e a equipe foi avisada de duas pessoas.
    produto = SimpleNamespace(beneficio="bpc", familia="bpc", config={}, slug="bpc-loas-autismo-v2")
    fatos = {"outros_beneficiarios": "Miguel, 16, TDAH", "beneficiario_relacao": "outro", "beneficiario_idade": 16,
             "condicao_saude": "TDAH"}
    saida = SimpleNamespace(fatos_depois=dict(fatos), sinais=[], eventos=[], fatos_novos=[])
    if turno._familia(produto).startswith("bpc"):
        assert turno._mais_de_um_beneficiario(SimpleNamespace(fatos={}), produto, saida, "sdr") is None
        assert not saida.eventos and saida.fatos_depois["beneficiario_nome"] == "Miguel"
        assert any(f["chave"] == "beneficiario_nome" for f in saida.fatos_novos)


def test_ficha_em_portugues_e_nao_em_codigo():
    from app.cerebro.ficha import montar_ficha
    ficha = montar_ficha({"nome": "Lucas", "beneficio": "bpc loas autismo v2"},
                         {"beneficiario_relacao": "outro", "crianca_mora_com": "quem_fala", "beneficiario_idade": 16,
                          "renda_casa": "1200", "guarda_com_quem_fala": "sim"}, "SDR", "sinal:analise_humana", None, None)
    assert "Benefício: BPC/LOAS Autismo" in ficha and "v2" not in ficha
    assert "Para quem é o benefício: outra pessoa da família" in ficha
    assert "Com quem a criança mora: com o lead (quem está falando)" in ficha
    assert "16 anos" in ficha and "R$ 1200" in ficha and "quem_fala" not in ficha
    assert "pede análise humana do caso" in ficha
    assert "Quem fala tem a guarda da criança: sim" in ficha


def test_dificuldade_descrita_ja_e_a_limitacao_e_nao_se_pergunta_de_novo():
    # Teste do dono (07/12, BPC do sobrinho com TDAH): a IA perguntou 3 vezes como o TDAH atrapalha; a limitação só virou
    # fato no "Sim" e o lead se estressou.
    def rodada(pergunta, resposta, fatos=None):
        entrada = SimpleNamespace(historico=[{"autor": "lead", "texto": "oi"}, {"autor": "você", "texto": pergunta}],
                                  novas=[resposta])
        saida = SimpleNamespace(fatos_depois=dict(fatos or {}), fatos_novos=[])
        turno._limitacao_pela_resposta(entrada, saida)
        return saida.fatos_depois.get("sequela")

    pergunta = ("Me conta um pouco do Miguel: quando veio o diagnóstico e como o TDAH afeta o dia a dia dele, na rotina, "
                "na escola, no sono?")
    assert rodada(pergunta, "Esse ano, é isso atrapalha muito o desenvolvimento dele") == "sim"
    assert rodada("Ele tem dificuldade na escola, fica agressivo, não para quieto?",
                  "Muita dificuldade, não assimila as instruções, etc") == "sim"
    assert rodada("Ele tem dificuldade na escola?", "não consegue ficar parado na sala") == "sim"
    # Resposta que nega não vira limitação; pergunta de outro assunto não grava nada.
    assert rodada("Como o TDAH afeta o dia a dia dele?", "não") is None
    assert rodada("Como o TDAH afeta o dia a dia dele?", "não atrapalha não") is None
    assert rodada("Quantas pessoas moram com ele?", "muito difícil dizer") is None
    # Já anotada: a pergunta da dificuldade com outras palavras é barrada como repetida.
    repetidas = turno._pergunta_de_dado_informado(["Entendo. Ele tem muita dificuldade na escola por causa do TDAH?"],
                                                  {"sequela": "sim"})
    assert repetidas
    assert not turno._pergunta_de_dado_informado(["Ele tem muita dificuldade na escola por causa do TDAH?"], {})
