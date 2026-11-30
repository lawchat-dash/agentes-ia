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
    assert turno._segurar_transferencia(entrada, saida, "closer", outra, papeis, "sdr") == ""


def test_pausa_da_lawchat_religa_pela_etiqueta():
    for motivo in ("pediu_humano", "sinal:outro_beneficio", "analise_manual:faltam_fatos", "trava_persistente"):
        assert ia_controle.pausa_da_lawchat(motivo)
    for motivo in ("humano_assumiu", None, "", "sinalizado"):
        assert not ia_controle.pausa_da_lawchat(motivo)
