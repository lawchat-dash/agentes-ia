"""14/12 (Coelho, Paloma, Elson, Fernando): Closer e follow-up fora de ordem. Dados inventados; nenhum lead real."""
from __future__ import annotations

from app.cerebro import turno
from app.followup import agente as agente_fu, regras
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import entrada, extrai, produto, resposta

AA = produto("auxilio-acidente-v2")
URL_HON = "https://midia.invalid/roteiro/abc123-honorarios.ogg"
URL_EXPL = "https://midia.invalid/roteiro/abc123-como-funciona-auxilio.ogg"
ROTEIRO = {"honorarios": URL_HON, "como funciona auxilio": URL_EXPL}
VANTAGENS = ("✅ Renda extra mensal até a aposentadoria.\n\n✅ Você continua trabalhando normalmente.\n\n"
             "✅ Pode ter retroativo de até 5 anos se recebeu auxílio-doença.")


# ---------------------------------------------------------------- follow-up: pergunta pendente (7ced4519, 0a50c42b)
def test_retomada_retoma_o_nome_pendente_e_nao_finge_resposta():
    historico = [{"autor": "lead", "texto": "Olá, gostaria de saber do auxílio-acidente."},
                 {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"},
                 {"autor": "lead", "texto": "Foi em 2015"},
                 {"autor": "ia", "texto": "Perfeito. Antes de continuar, me diz seu nome?"}]
    ponto = agente_fu.ponto_da_retomada(historico, "sdr")
    assert "me diz seu nome?" in ponto and "honorários" not in ponto
    assert agente_fu.retomada_insegura(["Tá certo. E qual era a sua profissão na época do acidente?"], historico) \
        == "reagiu como se o lead tivesse respondido"
    assert agente_fu.retomada_insegura(["Oi! Pra eu seguir com a sua análise, como posso te chamar?"], historico) is None


def test_retomada_da_data_pendente_nao_troca_de_pergunta():
    historico = [{"autor": "lead", "texto": "Quero falar com um especialista em Auxílio-Acidente"},
                 {"autor": "ia", "texto": "[mídia enviada: https://midia.invalid/video/recepcao.mp4]"},
                 {"autor": "ia", "texto": "Olá! Me chamo Camila."},
                 {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente? Se não lembrar certinho, pode ser aproximado."}]
    assert agente_fu.pergunta_pendente(historico) == "Em que mês e ano aconteceu o acidente?"
    sistema = agente_fu.sistema_do_agente_do_lead(
        {"nome_agente": "Camila", "escritorio": "Escritório Teste", "etapa": "sdr", "produto": "catalogo",
         "instrucao_etapa": "Pergunte a data do acidente.", "config_agente": {}, "config_escritorio": {}},
        regras.Config.de({}), 0, 2, "", historico)
    assert 'PERGUNTA PENDENTE (a última que você fez e a pessoa não respondeu): "Em que mês e ano aconteceu' in sistema
    conteudo = agente_fu.conteudo_do_decisor(historico, regras.Config.de({}), 0, 2, "domingo, 14/12/2026", "sdr")
    assert conteudo.rstrip().endswith("no começo).")


# ---------------------------------------------------------------- follow-up no Closer (6e792022, c9e8db83, 4aafea34)
def test_closer_sem_honorarios_nao_pede_a_ficha():
    historico = [{"autor": "lead", "texto": "sim"},
                 {"autor": "ia", "texto": "Quero te mostrar o que muda na sua vida quando esse benefício é aprovado."},
                 {"autor": "ia", "texto": VANTAGENS},
                 {"autor": "ia", "texto": "Essas vantagens fariam diferença no seu dia a dia?"}]
    ponto = agente_fu.ponto_da_retomada(historico, "closer")
    assert "Essas vantagens fariam diferença no seu dia a dia?" in ponto and "NÃO foram apresentados" in ponto
    ficha = ["Oi, Ana! Só paga se o benefício for aprovado, nada antes. Posso começar a sua ficha?"]
    assert agente_fu.retomada_insegura(ficha, historico, etapa="closer") == "pediu a ficha antes dos honorários"
    # depois do áudio de honorários, a pergunta de avanço é a certa
    depois = historico + [{"autor": "lead", "texto": "sim"},
                          {"autor": "ia", "texto": f"[mídia enviada: {URL_HON}]"},
                          {"autor": "ia", "texto": "Conseguiu entender certinho as condições dos honorários?"}]
    assert agente_fu.honorarios_apresentados(depois)
    assert "NÃO foram apresentados" not in agente_fu.ponto_da_retomada(depois, "closer")
    assert agente_fu.retomada_insegura(ficha, depois, etapa="closer") is None


def test_closer_recem_aberto_comeca_pela_explicacao():
    historico = [{"autor": "lead", "texto": "os documentos são da época"},
                 {"autor": "ia", "texto": "Maravilha! Nós podemos te ajudar no seu caso."}]
    ponto = agente_fu.ponto_da_retomada(historico, "closer")
    assert "PERGUNTA PENDENTE" not in ponto and "ofereça explicar como o benefício funciona" in ponto
    assert not agente_fu.honorarios_apresentados(
        [{"autor": "ia", "texto": "Você só paga os honorários se o benefício for aprovado."}])   # sem número não conta


def test_angulo_do_closer_so_pede_a_ficha_depois_dos_honorarios():
    for passo in range(4):
        assert "honorários" in regras.instrucao_padrao(passo, "closer")


# ---------------------------------------------------------------- Closer: "Ok" ao combinado (a52ac726)
HIST_COMBINADO = [{"autor": "você", "texto": f"[mídia enviada: {URL_HON}]"},
                  {"autor": "lead", "texto": "assim que conseguir a documentação do hospital entro em contato"},
                  {"autor": "você", "texto": "Dá para seguir: depois do contrato, a gente ajuda a buscar os documentos."},
                  {"autor": "você", "texto": "Quando você conseguir esses documentos do hospital, é só me chamar aqui "
                                            "que a gente continua."}]


def test_ok_ao_combinado_nao_e_aceite():
    assert turno._linha_ok_ao_combinado(entrada(["Ok"], "closer", AA, historico=HIST_COMBINADO)) == turno.LINHA_OK_AO_COMBINADO
    assert turno._linha_ok_ao_combinado(entrada(["Ok, obrigado!"], "closer", AA, historico=HIST_COMBINADO))
    assert not turno._linha_ok_ao_combinado(entrada(["Ok, mas quanto vocês cobram?"], "closer", AA,
                                                    historico=HIST_COMBINADO))
    com_pergunta = HIST_COMBINADO[:-1] + [{"autor": "você", "texto": "Posso começar a sua ficha?"}]
    assert not turno._linha_ok_ao_combinado(entrada(["Ok"], "closer", AA, historico=com_pergunta))
    resumo = [{"autor": "você", "texto": "Nome: Ana Teste. Se algo estiver errado, é só me avisar."}]
    assert not turno._linha_ok_ao_combinado(entrada(["ok"], "closer", AA, historico=resumo))     # ali o "ok" confirma


def test_honorarios_ja_apresentados_nao_voltam():
    e = entrada(["Ok"], "closer", AA, historico=HIST_COMBINADO, midias_roteiro=ROTEIRO)
    assert turno._linha_honorarios_ja_apresentados(e) == turno.LINHA_HONORARIOS_JA_APRESENTADOS
    assert not turno._linha_honorarios_ja_apresentados(
        entrada(["quanto vocês cobram mesmo?"], "closer", AA, historico=HIST_COMBINADO, midias_roteiro=ROTEIRO))
    assert not turno._linha_honorarios_ja_apresentados(
        entrada(["Ok"], "closer", AA, historico=HIST_COMBINADO[1:], midias_roteiro=ROTEIRO))


async def test_turno_do_ok_ao_combinado_leva_as_duas_linhas():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Combinado! Fico no aguardo por aqui 😊")})
    await turno.processar(modelo, entrada(["Ok"], "closer", AA, historico=HIST_COMBINADO, midias_roteiro=ROTEIRO))
    conteudo = next(p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa")
    assert turno.LINHA_OK_AO_COMBINADO in conteudo and turno.LINHA_HONORARIOS_JA_APRESENTADOS in conteudo


# ---------------------------------------------------------------- vantagens sem auxílio-doença (c9e8db83)
def test_vantagem_do_retroativo_sai_sem_auxilio_doenca():
    msgs = [{"tipo": "texto", "texto": VANTAGENS},
            {"tipo": "texto", "texto": "Essas vantagens fariam diferença no seu dia a dia?"}]
    s = turno.Saida()
    s.fatos_depois = {"auxilio_doenca": "nao"}
    fica = turno._sem_retroativo_de_auxilio_doenca(s, msgs)
    assert "retroativo" not in fica[0]["texto"] and "Renda extra" in fica[0]["texto"] and fica[1] == msgs[1]
    assert "retroativo_sem_auxilio_doenca_tirado" in [ev["tipo"] for ev in s.eventos]
    s2 = turno.Saida()
    s2.fatos_depois = {"auxilio_doenca": "sim"}
    assert turno._sem_retroativo_de_auxilio_doenca(s2, msgs) == msgs


async def test_turno_do_closer_tira_o_retroativo_de_quem_nao_recebeu():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta(
        "Quero te mostrar o que muda na sua vida.", VANTAGENS, "Essas vantagens fariam diferença no seu dia a dia?")})
    hist = [{"autor": "você", "texto": "Conseguiu entender certinho como funciona o benefício?"}]
    saida = await turno.processar(modelo, entrada(["sim"], "closer", AA, fatos={"auxilio_doenca": "nao"}, historico=hist))
    textos = " ".join(str(m.get("texto") or "") for m in saida.mensagens)
    assert "Renda extra" in textos and "retroativo" not in textos
