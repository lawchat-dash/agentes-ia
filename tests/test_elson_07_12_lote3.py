"""Conversas reais do ELSON (07/12), 3º lote: renda junta e o que falta (decisão do dono: deduzir e confirmar), troca de
quem vai receber, abertura sem apresentação, "criança" dito a adulto e aviso de outro benefício (BPC Idoso).
Dados inventados no lugar dos reais; nenhum dado de lead real."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.cerebro import catalogo, turno

AGORA = datetime(2026, 12, 7, 18, 0, tzinfo=timezone(timedelta(hours=-3)))


def _produto(slug="bpc-loas-autismo-v2"):
    papeis = ("sdr", "closer", "contratos", "assinatura", "desqualificado")
    cfg = {p: {"destinos": [d for d in papeis if d != p and d != "assinatura"]} for p in papeis}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": False},
                              "funcoes": {"contrato_zapsign": True}})


BPC = _produto()


def _entrada(novas, historico=None, fatos=None, prod=None):
    return turno.Entrada(escritorio="Escritório Teste", agente="Emma", etapa="sdr", novas=list(novas), produto=prod or BPC,
                         instrucoes={"sdr": "Siga o roteiro."}, agora=AGORA, fatos=dict(fatos or {}),
                         modelo_extrator="gpt-4.1-mini", historico=list(historico or []))


def _junta(novas, historico=None, fatos=None, fatos_depois=None):
    dados = _entrada(novas, historico, fatos)
    saida = turno.Saida()
    saida.fatos_depois.update({**(fatos or {}), **(fatos_depois or {})})
    turno._renda_junta(dados, BPC, saida)
    return saida


PERGUNTA_RENDA = {"autor": "você", "texto": "Agora, me conta qual é a renda mensal de cada um que trabalha ou recebe "
                                            "dinheiro na casa, por favor."}


# ----------------------------------------------------------------------------------------- valores com centavos


def test_valores_em_reais_com_centavos_ditos_de_todo_jeito():
    assert turno.valores_em_reais("salário meu e da minha neta e de2984 00") == [2984.0]
    assert turno.valores_em_reais("A minha é 2456 32") == [2456.32]
    assert turno.valores_em_reais("R$ 2.456,32") == [2456.32]
    assert turno.valores_em_reais("tenho 69 anos e moram 3") == []          # idade e pessoas ficam de fora


# ------------------------------------------------------------------------------- o caso real, passo a passo


def test_total_dito_com_quem_recebe_vale_e_nao_vira_renda_do_grupo_com_neta():
    saida = _junta(["Da minha neta é um salário mínimo, do meu filho ele não trabalha e a minha pensão; salário meu e "
                    "da minha neta é de2984 00"], [PERGUNTA_RENDA])
    assert saida.fatos_depois[turno.MARCA_RENDA_JUNTA] == 2984.0
    assert "renda_total_reais" not in saida.fatos_depois          # neta não é do grupo: a soma do grupo fica para depois
    linha = turno._linha_da_renda_que_falta(BPC, saida.fatos_depois)
    assert "esse total vale" in linha and "separadamente" in linha


def test_total_repetido_e_correcao_trocam_o_total():
    fatos = {turno.MARCA_RENDA_JUNTA: 2984.0}
    pergunta = {"autor": "você", "texto": "Para entender melhor, qual é a sua renda mensal e a da sua neta, separadamente?"}
    saida = _junta(["Desculpa digitei errado é de 3984 00"], [pergunta], fatos)
    assert saida.fatos_depois[turno.MARCA_RENDA_JUNTA] == 3984.0


def test_parte_de_uma_pessoa_vira_deducao_e_confirmacao():
    """A regra do dono: total − parte = o que falta, e a IA só confirma."""
    fatos = {turno.MARCA_RENDA_JUNTA: 3984.0}
    pergunta = {"autor": "você", "texto": "Maria, para eu entender direitinho, qual é a sua renda mensal e a da sua neta, "
                                          "separadamente?"}
    saida = _junta(["A minha é 2456 32"], [pergunta], fatos)
    assert saida.fatos_depois[turno.MARCA_PARTE_DA_RENDA] == 2456.32
    linha = turno._linha_da_renda_que_falta(BPC, saida.fatos_depois)
    assert "1.527,68" in linha and "Não pergunte esse valor" in linha


def test_pedir_o_valor_que_o_sistema_deduziu_e_barrado():
    fatos = {turno.MARCA_RENDA_JUNTA: 3984.0, turno.MARCA_PARTE_DA_RENDA: 2456.32}
    assert turno._pede_renda_que_ja_tem(fatos, ["E a sua neta, quanto ela recebe por mês?"])
    assert turno._pede_renda_que_ja_tem(fatos, ["Qual é a renda de cada um, separadamente?"])
    assert not turno._pede_renda_que_ja_tem(fatos, ["Então a sua neta recebe uns R$ 1.527,68 por mês, certo?"])
    assert not turno._pede_renda_que_ja_tem({}, ["E a sua neta, quanto ela recebe por mês?"])


def test_total_seguro_vira_renda_total_do_sistema():
    saida = _junta(["Somando tudo, nossa renda é 2.400,00"], [PERGUNTA_RENDA], fatos_depois={"pessoas_na_casa": 3})
    assert saida.fatos_depois["renda_total_reais"] == 2400
    assert turno._faixa_da_renda_bpc(BPC, saida.fatos_depois) == "qualifica"


def test_valor_solto_sem_total_nao_muda_nada():
    saida = _junta(["1200"], [PERGUNTA_RENDA])
    assert turno.MARCA_RENDA_JUNTA not in saida.fatos_depois and turno.MARCA_PARTE_DA_RENDA not in saida.fatos_depois


def test_moramos_juntos_nao_e_total_de_renda():
    saida = _junta(["moramos juntos, ele ganha 1500"], [PERGUNTA_RENDA])
    assert turno.MARCA_RENDA_JUNTA not in saida.fatos_depois


def test_renda_junta_so_no_bpc():
    dados = _entrada(["nossa renda é 3000"], [PERGUNTA_RENDA], prod=_produto("auxilio-acidente-v2"))
    saida = turno.Saida()
    turno._renda_junta(dados, _produto("auxilio-acidente-v2"), saida)
    assert turno.MARCA_RENDA_JUNTA not in saida.fatos_depois


# --------------------------------------------------------------------------- troca de quem vai receber


def test_lead_que_conta_a_propria_idade_vira_o_beneficiario():
    dados = _entrada(["Eu tenho 69 anos e sou auditiva, tenho uma doença rara, estou em cadeira de rodas"])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "filho", "beneficiario_idade": 69})
    turno._beneficiario_proprio_pela_fala(dados, BPC, saida)
    assert saida.fatos_depois["beneficiario_relacao"] == "proprio"


def test_idade_de_quem_fala_sem_virar_beneficiario_nao_troca():
    dados = _entrada(["Eu tenho 35 anos, sou a mãe dele"])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "filho", "beneficiario_idade": 6})
    turno._beneficiario_proprio_pela_fala(dados, BPC, saida)
    assert saida.fatos_depois["beneficiario_relacao"] == "filho"


# ------------------------------------------------------------------------------------------- abertura


ROTEIRO = "Sem histórico, envie o vídeo e depois o texto: Olá! Sou a Emma, do Escritório Teste 😊"


def test_primeira_resposta_sem_o_nome_da_atendente_e_barrada():
    dados = _entrada(["Estou precisando muito de ajuda, bebo há muitos anos"])
    assert turno._apresentacao_faltando(dados, ["Sinto muito que você esteja passando por isso. O benefício seria para "
                                                "você ou para outra pessoa?"], False, "sdr", ROTEIRO)
    assert not turno._apresentacao_faltando(dados, ["Olá! Sou a Emma, do Escritório Teste. Sinto muito por isso."], False,
                                            "sdr", ROTEIRO)


def test_apresentacao_so_no_sdr_e_so_se_o_roteiro_tem():
    dados = _entrada(["oi"])
    assert not turno._apresentacao_faltando(dados, ["Qual o seu CPF?"], False, "contratos", ROTEIRO)
    assert not turno._apresentacao_faltando(dados, ["Qual a idade dele?"], False, "sdr", "Siga o roteiro.")


def test_apresentacao_nao_cobra_depois_da_primeira_nem_com_outro_produto():
    dados = _entrada(["oi"], historico=[{"autor": "você", "texto": "Olá! Sou a Emma."}, {"autor": "lead", "texto": "oi"}])
    assert not turno._apresentacao_faltando(dados, ["E qual a idade dele?"], False)
    assert not turno._apresentacao_faltando(_entrada(["quero aposentadoria"]), ["A equipe vai te chamar."], True)


# ------------------------------------------------------------------------------------- "criança" a adulto


def test_crianca_dito_a_adulto_e_barrado():
    assert turno._crianca_dito_a_adulto(BPC, {"beneficiario_idade": 48}, ["Qual o nome da criança?"])
    assert not turno._crianca_dito_a_adulto(BPC, {"beneficiario_idade": 6}, ["Qual o nome da criança?"])
    assert not turno._crianca_dito_a_adulto(BPC, {}, ["Qual o nome da criança?"])


# ---------------------------------------------------------------------------- outro benefício: BPC Idoso


def test_caso_de_idoso_no_bpc_autismo_avisa_outro_beneficio_uma_vez():
    dados = _entrada(["Eu tenho 69 anos e sou auditiva"])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_idade": 69})
    turno._outro_beneficio_do_idoso(dados, BPC, saida, "sdr")
    assert "outro_beneficio" in saida.sinais
    assert any(e.get("tipo") == "sinal_outro_beneficio" for e in saida.eventos)
    de_novo = turno.Saida()
    de_novo.fatos_depois.update({"beneficiario_idade": 69})
    turno._outro_beneficio_do_idoso(_entrada(["oi"], fatos={turno.MARCA_AVISO_OUTRO_BENEFICIO: True}), BPC, de_novo, "sdr")
    assert "outro_beneficio" not in de_novo.sinais


def test_crianca_ou_produto_idoso_nao_avisam_outro_beneficio():
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_idade": 9})
    turno._outro_beneficio_do_idoso(_entrada(["9 anos"]), BPC, saida, "sdr")
    assert "outro_beneficio" not in saida.sinais
    idoso = _produto("bpc-loas-idoso-v2")
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_idade": 70})
    turno._outro_beneficio_do_idoso(_entrada(["70 anos"], prod=idoso), idoso, saida, "sdr")
    assert "outro_beneficio" not in saida.sinais


# ------------------------------------------------------------------- dia a dia perguntado 3 vezes (teste do dono)

_HIST_MIGUEL = [
    {"autor": "você", "texto": "Lucas, o Miguel tem alguma condição de saúde, como autismo, TDAH, TOD, atraso no "
                               "desenvolvimento ou alguma outra que dificulte o dia a dia dele?"},
    {"autor": "lead", "texto": "TDAH"},
    {"autor": "você", "texto": "Me conta um pouco do Miguel: quando veio o diagnóstico e como o TDAH afeta o dia a dia "
                               "dele, na rotina, na escola, no sono?"},
    {"autor": "lead", "texto": "Esse ano, é isso atrapalha muito o desenvolvimento dele"},
    {"autor": "você", "texto": "Lucas, entendo como deve ser difícil. Pra eu entender melhor a rotina: ele tem "
                               "dificuldade na escola, fica agressivo, não para quieto ou não obedece regras?"},
]


def test_terceira_pergunta_do_dia_a_dia_e_barrada():
    dados = _entrada(["Muita dificuldade, não assimila as instruções, etc"], historico=_HIST_MIGUEL)
    assert turno._dia_a_dia_perguntado_demais(
        dados, BPC, ["Entendo como é difícil acompanhar o Miguel assim. Ele tem muita dificuldade na escola por causa "
                     "do TDAH?"])
    assert not turno._dia_a_dia_perguntado_demais(
        dados, BPC, ["Vocês já têm algum laudo ou relatório que fale da condição dele?"])


def test_resposta_vaga_ja_basta_e_a_segunda_pergunta_e_barrada():
    """Decisão do dono (07/12): o que o lead falar do dia a dia basta; a IA não insiste."""
    dados = _entrada(["Esse ano, é isso atrapalha muito o desenvolvimento dele"], historico=_HIST_MIGUEL[:3])
    assert turno._dia_a_dia_perguntado_demais(
        dados, BPC, ["Pra eu entender melhor a rotina: ele tem dificuldade na escola, fica agressivo ou não obedece?"])


def test_primeira_pergunta_do_dia_a_dia_pode():
    dados = _entrada(["TDAH"], historico=_HIST_MIGUEL[:1])
    assert not turno._dia_a_dia_perguntado_demais(
        dados, BPC, ["Me conta um pouco do Miguel: como o TDAH afeta o dia a dia dele, na rotina, na escola?"])


# ----------------------------------------------------- renda: quem não é do grupo e renda perguntada demais (lote 4)


def test_renda_da_cuidadora_fora_do_grupo_e_barrada():
    fatos = {"moradores_fora_do_grupo": "uma cuidadora e minha neta"}
    assert turno._renda_de_quem_nao_e_do_grupo(BPC, fatos, ["E a cuidadora recebe algum dinheiro por mês?"])
    assert turno._renda_de_quem_nao_e_do_grupo(BPC, fatos, ["E a sua neta, quanto ela ganha?"])
    assert not turno._renda_de_quem_nao_e_do_grupo(BPC, fatos, ["E o seu filho, quanto recebe?"])
    assert not turno._renda_de_quem_nao_e_do_grupo(BPC, {}, ["E a cuidadora recebe algum dinheiro por mês?"])


_HIST_RENDA = [
    {"autor": "você", "texto": "Agora, me conta qual é a renda mensal de cada um na casa, por favor?"},
    {"autor": "lead", "texto": "salário meu e da minha neta é de 2984 00"},
    {"autor": "você", "texto": "Agora, me conta qual é a sua renda mensal e a da sua neta?"},
    {"autor": "lead", "texto": "2984 00 esta é nossa renda mensal"},
    {"autor": "você", "texto": "Para entender melhor, qual é a sua renda mensal e a da sua neta, separadamente?"},
]


def test_quarta_pergunta_de_renda_e_barrada():
    dados = _entrada(["A minha é 2456 32"], historico=_HIST_RENDA)
    assert turno._renda_perguntada_demais(dados, BPC, ["E a sua neta, quanto ela recebe por mês?"])
    assert not turno._renda_perguntada_demais(dados, BPC, ["Você já tem advogado cuidando desse pedido?"])


def test_segunda_pergunta_de_renda_ainda_pode():
    dados = _entrada(["Somente eu."], historico=_HIST_RENDA[:1])
    assert not turno._renda_perguntada_demais(dados, BPC, ["E quanto você recebe por mês, mais ou menos?"])


# ------------------------------------------- lote 5: "sou da paraiba" não é renda; grupo familiar antes da hora


def test_local_nao_vira_renda():
    assert BPC.validar_valor("renda_casa", "sou da paraiba") is None
    assert BPC.validar_valor("renda_casa", "mas sou da Paraíba") is None
    assert BPC.validar_valor("renda_casa", "1200") == "1200"
    assert BPC.validar_valor("renda_casa", "Somente eu") == "Somente eu"
    assert BPC.validar_valor("renda_casa", "um salário mínimo") == "um salário mínimo"
    assert BPC.validar_valor("renda_casa", "ninguém trabalha") == "ninguém trabalha"


_HIST_ANSIEDADE = [
    {"autor": "você", "texto": "Olá! Sou a Emma, do Escritório Teste. O benefício seria para o seu filho(a), para você ou "
                               "para outra pessoa da família?"},
    {"autor": "lead", "texto": "para mim tenho ansiedade e tomo três medicamentos"},
    {"autor": "você", "texto": "Pessoas com ansiedade podem ter direito ao BPC. Como a ansiedade impacta sua rotina hoje?"},
]


def test_grupo_familiar_antes_da_idade_e_do_beneficio_e_barrado():
    dados = _entrada(["em tudo tomo remédio de ansiedade e depressão"], historico=_HIST_ANSIEDADE)
    fatos = {"beneficiario_relacao": "proprio", "condicao_saude": "ansiedade e depressão"}
    aviso = turno._grupo_antes_da_hora(dados, BPC, fatos, ["Quantas pessoas moram na mesma casa que você, contando com você?"])
    assert aviso and "idade" in aviso and "benefício" in aviso


def test_grupo_familiar_com_idade_e_beneficio_respondidos_pode():
    dados = _entrada(["Não"], historico=_HIST_ANSIEDADE)
    fatos = {"beneficiario_idade": 40, "recebe_beneficio": "nenhum"}
    assert not turno._grupo_antes_da_hora(dados, BPC, fatos, ["Quantas pessoas moram na mesma casa que você?"])
    assert not turno._grupo_antes_da_hora(dados, BPC, {}, ["Você já tem algum laudo?"])
