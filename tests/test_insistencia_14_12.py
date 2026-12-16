"""14/12 (leads reais da tarde, dados anonimizados): pergunta insistente, ecos e balões repetidos, situação de dependência
sem álcool nem droga e contato interno do escritório tratado como lead."""
from __future__ import annotations

import asyncio

from app.cerebro import insistencia, turno
from app.followup import agente as agente_fu
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import BPC, entrada, produto

AA = produto("auxilio-acidente-v2")


def _h(*falas):
    return [{"autor": a, "texto": t} for a, t in falas]


# ---------------------------------------------------------------- 1. pergunta insistente (turno e follow-up)
# Alves 3766461c: ano respondido, depois o mês perguntado no turno, em 2 retomadas e de novo depois de "vou ver a data".
MES = _h(("ia", "Em qual ano aconteceu o acidente?"),
         ("lead", "Boa tarde 2016"),
         ("ia", "Perfeito. Em que mês de 2016 aconteceu o acidente? Pode ser aproximado."),
         ("ia", "Oi! Pode me dizer mais ou menos em que mês de 2016 foi o acidente? Pode ser só uma ideia."))
# Elson f2c713d5 / Karina c599f789: o nome pedido no turno e de novo (o áudio do lead não era o nome).
NOME = _h(("ia", "O benefício seria para o seu filho(a), para você ou para outra pessoa da família?"),
          ("lead", "Meu filho"),
          ("ia", "Antes de continuar, qual é o seu nome?"),
          ("lead", "Oi"),
          ("ia", "Qual é o seu nome, por favor?"))


def test_mesma_pergunta_com_outras_palavras_conta_desde_a_ultima_resposta():
    vezes, _ = insistencia.contagem(MES)
    assert vezes == {"data:acidente": 2}               # o ano foi respondido ("2016"): só o mês conta
    assert insistencia.insistente(["Oi! Só pra facilitar, foi no começo, meio ou fim de 2016?"], MES)
    assert insistencia.insistente(["Antes de continuar, qual é o seu nome?"], MES) is None
    assert insistencia.insistente(["Oi! Preciso só do seu nome para continuar. Você pode me dizer?"], NOME)
    # A 2ª vez ainda pode (o máximo é 2).
    assert insistencia.insistente(["Pode me dizer em que mês foi o acidente?"], MES[:3]) is None


def test_assunto_da_data_e_o_da_propria_pergunta():
    # Coelho 62fab915: "O auxílio-doença depende..." antes não faz da pergunta a data do afastamento.
    assert insistencia.assuntos("O auxílio-doença depende de perícia. Em que mês e ano aconteceu o acidente?") \
        == {"data:acidente"}
    assert insistencia.assuntos("Qual foi a última vez que você trabalhou de carteira assinada antes do acidente? "
                                "Me diz o mês e o ano.") == {"data:emprego"}
    assert insistencia.assuntos("Você recebeu auxílio-doença na época do acidente?") == set()
    assert insistencia.assuntos("Qual o nome completo da criança?") == set()


def test_turno_barra_a_terceira_vez_mesmo_com_retomada_no_meio():
    historico = _h(("você", "Em que mês e ano aconteceu o acidente? Se não lembrar certinho, pode ser aproximado."),
                   ("você", "Oi! Só falta eu confirmar em que mês e ano aproximados foi o acidente. Você lembra mais ou "
                            "menos quando foi?"))
    dados = entrada(["teve uma época que eu passei mal e eu não recebi, acho que tinha direito"], prod=AA, historico=historico)
    assert turno._pergunta_pela_terceira_vez(
        dados, ["Entendi. Agora, me conta em que mês e ano aconteceu o acidente ou o problema?"])
    # Com o ano respondido agora, a pergunta pode voltar (a contagem recomeça).
    respondeu = entrada(["foi em 2019"], prod=AA, historico=historico)
    assert turno._pergunta_pela_terceira_vez(respondeu, ["E em que mês de 2019 foi o acidente?"]) is None


def test_followup_nao_cobra_pela_terceira_vez():
    depois = MES + _h(("ia", "Oi! Só pra facilitar, foi no começo, meio ou fim de 2016?"),
                      ("lead", "Bom dia vou ver a data falo com vc"),
                      ("ia", "Claro, cuide disso com calma. Quando puder, é só me chamar aqui."))
    ponto = agente_fu.ponto_da_retomada(depois, "sdr")
    assert "NÃO a faça de novo" in ponto and "PERGUNTA PENDENTE" not in ponto
    assert agente_fu.retomada_insegura(["Oi! Consegue me dizer se foi no começo, meio ou fim de 2016?"], depois) \
        == "a mesma pergunta pela 3ª vez"
    assert agente_fu.retomada_insegura(["Oi! E na época do acidente você trabalhava de carteira assinada?"],
                                       depois) is None


def test_followup_ainda_retoma_a_segunda_vez_do_nome():
    uma_vez = _h(("lead", "Meu filho"), ("ia", "Antes de continuar, qual é o seu nome?"))
    assert "PERGUNTA PENDENTE" in agente_fu.ponto_da_retomada(uma_vez, "sdr")
    assert agente_fu.retomada_insegura(["Oi! Só falta eu saber seu nome para continuar. Qual é o seu nome?"],
                                       uma_vez) is None
    assert agente_fu.retomada_insegura(["Oi! Posso saber seu nome para continuar ajudando?"], NOME) \
        == "a mesma pergunta pela 3ª vez"


# ---------------------------------------------------------------- 2. ecos e balões repetidos
def test_balao_que_so_repete_o_lead_sai():
    copia = entrada(["Por enquanto só isso"], historico=_h(("você", "Tem mais alguma coisa que queira me contar?")))
    assert turno._balao_so_eco(copia, "Por enquanto só isso")
    mora = entrada(["Sim"], historico=_h(("lead", "Mais eu moro só"), ("você", "Posso seguir?")))
    assert turno._balao_so_eco(mora, "Você mora sozinha.")
    # Não é eco: pergunta, acolhimento, item de lista e frase que o lead não disse.
    assert not turno._balao_so_eco(mora, "Você mora sozinha?")
    assert not turno._balao_so_eco(mora, "Sinto muito, deve ser difícil morar sozinha.")
    assert not turno._balao_so_eco(mora, "✅ Você continua trabalhando normalmente.")
    assert not turno._balao_so_eco(mora, "Você só paga se o benefício for aprovado.")
    saida = turno.Saida()
    ficam = turno._sem_balao_de_eco(copia, saida, [{"tipo": "texto", "texto": "Por enquanto só isso"},
                                                   {"tipo": "texto", "texto": "Você tem o CadÚnico atualizado?"}])
    assert [m["texto"] for m in ficam] == ["Você tem o CadÚnico atualizado?"]
    # Sozinho na resposta, o eco fica para a trava (refaz com a pergunta), nunca resposta vazia.
    assert turno._sem_balao_de_eco(mora, turno.Saida(), [{"tipo": "texto", "texto": "Você mora sozinha."}])


def test_afirmacao_igual_a_da_ultima_resposta_e_balao_repetido():
    eco = "Você não tinha carteira assinada antes do acidente em 2007."
    pergunta = "Depois dessa saída, você recebeu seguro-desemprego?"
    dados = entrada(["[áudio] não lembro direito"], prod=AA, historico=_h(("você", eco), ("você", pergunta)))
    assert turno._baloes_ja_enviados(dados, [eco, pergunta], {}) == [eco]
    ficam = turno._sem_baloes_ja_enviados(dados, turno.Saida(), [{"tipo": "texto", "texto": eco},
                                                                 {"tipo": "texto", "texto": pergunta}], {}, "sdr")
    assert [m["texto"] for m in ficam] == [pergunta]


def test_confirmacao_sem_objeto_nao_fica_sozinha():
    msgs = [{"tipo": "texto", "texto": "Entendo. Você mora sozinha com o seu neto, certo?"},
            {"tipo": "texto", "texto": "Pode me confirmar isso?"}]
    ficam = turno._sem_eco_de_confirmacao(turno.Saida(), msgs, "", False)
    assert [m["texto"] for m in ficam] == ["Entendo. Você mora sozinha com o seu neto, certo?"]
    assert turno._so_confirmacao_sem_objeto(["Pode me confirmar isso?"])
    assert not turno._so_confirmacao_sem_objeto(["Você mora sozinha. Pode me confirmar isso?"])
    assert not turno._so_confirmacao_sem_objeto(["Pode me confirmar seu CPF?"])


# ---------------------------------------------------------------- 3. dependência e contato interno
def _situacoes(novas, historico=None):
    return "\n".join(turno._linhas_de_situacao(entrada(novas, prod=BPC, historico=historico), BPC, "sdr"))


def test_caps_ad_so_com_fala_de_alcool_ou_droga():
    historico = _h(("você", "O benefício seria para você ou para alguém da família?"),
                   ("lead", "Tenho esquizofrenia bipolaridade síndrome do pânico"), ("lead", "Tenho vírus do HIV"))
    assert "CAPS AD" not in _situacoes(["Preciso de ajuda"], historico)
    assert "CAPS AD" in _situacoes(["bebo todo dia e preciso de ajuda"], historico)
    comecou = historico + _h(("lead", "uso drogas faz anos"))
    assert "CAPS AD" in _situacoes(["preciso é de ajuda"], comecou)


def test_contato_interno_pausa_sem_resposta_e_avisa_a_equipe():
    modelo = ModeloFalso([])                           # nenhuma chamada de IA pode acontecer
    tarefa = entrada(["opa"], prod=AA, historico=_h(
        ("lead", "FULANO DE TAL SOUZA - pedir ao autor\nPRAZO FINAL: 11/12/2026\n- comprovante de residência"),
        ("atendente", "(Documentos no drive). Mora sozinha.")))
    saida = asyncio.run(turno.processar(modelo, tarefa))
    assert saida.estado_lead == "pausado" and saida.motivo_estado == "analise_manual:contato_interno"
    assert saida.mensagens == [] and not modelo.pedidos
    assert any(e["tipo"] == "contato_interno" and e["gravidade"] == "aviso" for e in saida.eventos)
    assert saida.fatos_depois.get(turno.MARCA_CONTATO_INTERNO) is True

    equipe = entrada(["oi Manu", "tudo bem?"], prod=AA, historico=[], nomes_da_equipe=["Meire C.", "Manoela S."])
    assert turno._contato_interno(equipe) == "chamou manu"
    assert turno.chamados_pelo_nome(["tá joia, Manu!"]) == ["manu"]
    # O nome da própria atendente da IA, um nome que não é da equipe e um cumprimento comum não contam.
    assert not turno._contato_interno(entrada(["oi Júlia"], prod=AA, nomes_da_equipe=["Júlia R."]))
    assert not turno._contato_interno(entrada(["oi Maria"], prod=AA, nomes_da_equipe=["Manoela S."]))
    assert not turno._contato_interno(entrada(["oi boa tarde"], prod=AA, nomes_da_equipe=["Manoela S."]))
    # Religada pela equipe (marca gravada), a conversa antiga não pausa de novo; só mensagem nova de tarefa.
    religada = entrada(["opa, tudo certo?"], prod=AA, fatos={turno.MARCA_CONTATO_INTERNO: True},
                       historico=tarefa.historico)
    assert not turno._contato_interno(religada)


def test_lead_chamando_o_dono_do_escritorio_nao_e_contato_interno():
    e = entrada(["Oi Elson, o escritório de vocês é de BH?"], prod=AA, nomes_da_equipe=["Elson A."])
    e.escritorio = "ELSON ALMEIDA"
    assert not turno._contato_interno(e)


def test_auxilio_doenca_no_passado_nao_vira_ainda_recebe():
    e = entrada(["depois eu entrei no INSS e acabei recebendo por um bom tempo auxílio de doença"], prod=AA)
    assert not turno._ainda_recebe_auxilio_doenca(e, AA, turno.Saida())
    e = entrada(["ainda estou recebendo o auxílio-doença"], prod=AA)
    assert turno._ainda_recebe_auxilio_doenca(e, AA, turno.Saida())


def test_bom_dia_nao_vira_pausa_temporaria():
    # Viana CCIA-2965 (16/12): "Bom dia!!!" depois de "tá corrido, assim que acalmar chamo" (14/12)
    assert not turno._PEDIDO_DE_TEMPO.search(turno.normalizar_texto("Bom dia!!!"))
    assert turno._PEDIDO_DE_TEMPO.search(turno.normalizar_texto("tá corrido, assim que acalmar eu chamo"))
    assert turno._PEDIDO_DE_TEMPO.search(turno.normalizar_texto("não me mande mensagem por agora"))


def test_passagem_para_o_closer_sem_pergunta_ganha_a_licenca():
    # Viana 97ead8fd (16/12): "Sou a Michelle..." + "Maravilha! Nós podemos te ajudar no seu caso." e a conversa parou
    saida = turno.Saida()
    msgs = [{"tipo": "texto", "texto": "Sou a Michelle, do Viana Advogados."},
            {"tipo": "texto", "texto": "Maravilha! Nós podemos te ajudar no seu caso.", "fixa": True}]
    novas = turno._passagem_com_pergunta(saida, msgs, AA, "sdr")
    assert novas[-1]["texto"] == "Posso te explicar como funciona o Auxílio-Acidente?"
    com_pergunta = msgs[:1] + [{"tipo": "texto", "texto": "Posso te explicar como funciona o Auxílio-Acidente?"}]
    assert turno._passagem_com_pergunta(saida, com_pergunta, AA, "sdr") == com_pergunta
