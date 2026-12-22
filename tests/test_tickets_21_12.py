"""Tickets de 21/12 (dono): falta de documento médico nunca desqualifica (a IA diz "tudo bem" e segue) e quem era MEI na data
do acidente não vai ao contrato sem a data da última carteira assinada. Falas reais, com nomes e números trocados."""
from __future__ import annotations

import pytest

from app.cerebro import comando, turno
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import conteudos, entrada, extrai, produto, resposta, textos, tipos


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


BASE = {"nome": "Paulo", "acidente_ano": 2000, "acidente_mes": 12, "auxilio_doenca": "sim", "sequela": "sim",
        "profissao": "estofador"}
PERGUNTA_DOC = _ia("Você possui algum documento médico da época do acidente?")
NEGA = resposta("Analisei com atenção o que você me contou e, neste momento, não vamos conseguir seguir com esse pedido de "
                "Auxílio-Acidente. Sei que não é a resposta que você esperava.", transferir="desqualificado")


async def _roda(novas, respostas, fatos=None, historico=(), etapa="sdr", extraidos=()):
    modelo = ModeloFalso({"extrator": extrai(*extraidos), "etapa": respostas})
    e = entrada(novas, etapa=etapa, fatos=dict(fatos or {}), historico=list(historico))
    e.historico = list(historico)
    return modelo, await turno.processar(modelo, e)


async def test_a_ia_e_orientada_a_dizer_tudo_bem_e_seguir():
    modelo, saida = await _roda(["Não tenho"], [resposta(turno.TEXTO_SEM_DOCUMENTO,
                                                         "Você estava de carteira assinada quando o acidente aconteceu?")],
                                BASE, [PERGUNTA_DOC])
    assert "NUNCA desqualifica" in conteudos(modelo)[0]
    assert saida.etapa_depois in (None, "", "sdr") and turno.TEXTO_SEM_DOCUMENTO in " ".join(textos(saida))


@pytest.mark.parametrize("ano", [2000, 1990, 2023])
async def test_claudio_977d3b94_a_ia_insiste_em_dispensar_e_o_atendimento_segue(ano):
    fatos = {**BASE, "acidente_ano": ano, "documento_medico": "nao", "vinculo_na_data": "clt"}
    historico = [PERGUNTA_DOC, _lead("Não tenho"), _ia("Você já tem advogado atuando hoje no seu pedido?")]
    _, saida = await _roda(["Não"], [NEGA, NEGA, NEGA], fatos, historico, extraidos=[("tem_advogado_no_caso", "nao", "Não")])
    fala = " ".join(textos(saida))
    assert saida.etapa_depois != "desqualificado" and "não vamos conseguir" not in fala
    assert turno.TEXTO_SEM_DOCUMENTO in fala and "?" in fala
    assert "desqualificacao_recusada" in tipos(saida)


async def test_nem_confirmando_a_falta_o_lead_e_dispensado():
    fatos = {**BASE, "documento_medico": "nao", turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}      # ficha antiga
    confirma = _ia("Só pra eu não errar: você não tem nenhum documento médico da época do acidente?")
    nega = resposta("Sem documento médico da época não conseguimos seguir com o pedido.", transferir="desqualificado")
    _, saida = await _roda(["Não, nenhum"], [nega, nega, nega], fatos, [confirma])
    assert saida.etapa_depois != "desqualificado" and "não conseguimos" not in " ".join(textos(saida))


@pytest.mark.parametrize("extra", [{"aposentado": "sim"}, {"tem_advogado_no_caso": "sim"}, {"sequela": "nao"}])
def test_motivo_de_verdade_continua_desqualificando(extra):
    e = entrada(["Sim"], fatos={})
    saida = turno.Saida(fatos_depois={**BASE, "documento_medico": "nao", **extra})
    assert not turno._desqualifica_por_documento(e, produto(), saida, "desqualificado", ["Não vamos seguir."], None)


def test_e_decisao_do_dono_e_segura():
    assert comando.duro("desqualificar_sem_documento")


def test_mei_sem_a_data_da_ultima_carteira_nao_vai_ao_closer():
    """Cláudio 36a529c0: MEI em 2019, "já trabalhei de carteira em várias empresas", e foi ao Closer sem a data."""
    historico = [_ia("Na época do acidente, você trabalhava de carteira assinada?"), _lead("Nao"), _lead("Eu era autônomo"),
                 _ia("Pelo que você descreveu, era MEI. Antes desse acidente, você já tinha trabalhado com carteira assinada?"),
                 _lead("Isso, eu pagava um mês, só que eu não sei se tava em dias"),
                 _ia("Antes do acidente de 2019, você já tinha trabalhado com carteira assinada?"),
                 _lead("Já trabalhei carteira assinada em várias empresas. Só que eu não estou lembrado da época."),
                 _lead("Mas foi antes de 2019. E depois também eu trabalhei em 2020, com carteira assinada também."),
                 _ia("Agora vou confirmar algumas informações importantes sobre seu vínculo com o INSS, tudo bem?")]
    fatos = {"acidente_ano": 2019, "vinculo_na_data": "mei_autonomo_ci", "ja_foi_clt": "sim", "auxilio_doenca": "nao",
             "sequela": "sim", "nome": "Paulo"}
    saida = turno.Saida(fatos_depois=fatos)
    assert turno._falta_no_periodo_de_graca(entrada(["Tudo", "Pode falar"], etapa="periododegraca", historico=historico),
                                            saida) == turno.PERGUNTA_SAIDA_DO_PERIODO


async def test_mei_a_ia_insiste_no_closer_e_a_data_e_perguntada():
    passa = resposta("Maravilha! Nós podemos te ajudar no seu caso.", transferir="closer")
    fatos = {"acidente_ano": 2019, "acidente_mes": 5, "vinculo_na_data": "mei_autonomo_ci", "ja_foi_clt": "sim",
             "auxilio_doenca": "nao", "sequela": "sim", "nome": "Paulo", "tem_advogado_no_caso": "nao", "documento_medico": "sim"}
    _, saida = await _roda(["Sim", "Vamos la"], [passa, passa, passa], fatos,
                           [_ia("Antes do acidente, você já tinha trabalhado com carteira assinada?"), _lead("Em várias empresas"),
                            _ia("Posso seguir com o próximo passo do seu caso?")], etapa="periododegraca")
    assert saida.etapa_depois in (None, "", "periododegraca") and turno.PERGUNTA_SAIDA_DO_PERIODO in " ".join(textos(saida))


def _saida_recente(fala, **fatos):
    e = entrada([fala], etapa="periododegraca", fatos=fatos)
    s = turno.Saida(fatos_depois=dict(fatos))
    turno._saida_recente_pela_fala(e, s)
    return s.fatos_depois.get("demissao_meses_antes_do_acidente")


def test_acabado_de_sair_da_empresa_responde_a_data():
    """Meire 25406f6c: a IA cobrava "em que mês e ano você saiu?"."""
    assert _saida_recente("Não eu tinha acabado de sair dessa empresa") == 1
    assert _saida_recente("tinha acabado de sair do meu último emprego") == 1
    for fala in ("eu tinha acabado de sair do trabalho e bati a moto", "eu saí da empresa em 2010", "não"):
        assert _saida_recente(fala) is None
    assert _saida_recente("tinha acabado de sair da empresa", vinculo_na_data="clt") is None
    assert _saida_recente("tinha acabado de sair da empresa", demissao_ano=2014) is None


@pytest.mark.parametrize("fala, pergunta, etapa, avisa", [
    ("Não", "Depois de conferir os dados, a tela ainda não deixa você finalizar?", "assinatura", True),
    ("ainda não", "O link não abre no seu celular?", "assinatura", True),
    ("Não", "Conseguiu assinar?", "assinatura", False),
    ("Não, agora foi", "A tela ainda não deixa você finalizar?", "assinatura", False),
    ("Não", "A tela ainda não deixa você finalizar?", "closer", False)])
def test_nao_a_pergunta_negativa_nao_e_sucesso(fala, pergunta, etapa, avisa):
    """Cláudio 36a529c0: "Não" e a IA respondeu "Que bom", com o lead travado na foto do rosto."""
    assert bool(turno._linha_nao_da_tela(entrada([fala], etapa=etapa, historico=[_ia(pergunta)]))) is avisa


# ------------------------------------------------------------------ menor de idade pedindo para si mesmo
def _menor(fala, historico=(), **fatos):
    return turno._lead_menor_de_idade(entrada([fala], fatos=fatos, historico=list(historico)), turno.Saida(fatos_depois=dict(fatos)))


def test_quem_e_menor_pedindo_para_si():
    """Frederico 9d982ef9: "Seria para mim, tenho 17 anos"."""
    assert _menor("Seria para mim, tenho 17 anos", beneficiario_relacao="proprio", beneficiario_idade=17)
    assert _menor("eu tenho 16 anos")
    assert _menor("sim", historico=[_lead("tenho 15 anos")])
    assert not _menor("ele tem 12 anos", beneficiario_relacao="filho", beneficiario_idade=12)
    assert not _menor("tenho 17 anos de carteira assinada") and not _menor("tenho 15 anos que sofri o acidente")
    assert not _menor("tenho 47 anos", beneficiario_relacao="proprio", beneficiario_idade=47)
    assert not _menor("eu tinha 17 anos quando me acidentei")


async def test_a_ia_e_orientada_a_chamar_o_responsavel():
    chama = resposta("Que bom que você procurou ajuda! Como você tem 17 anos, sua mãe, seu pai ou um responsável precisa "
                     "acompanhar o pedido. Essa pessoa pode falar com a gente por aqui?")
    modelo, saida = await _roda(["Seria para mim, tenho 17 anos"], [resposta("Antes de continuar, qual é o seu nome?"), chama],
                                {"beneficiario_relacao": "proprio", "beneficiario_idade": 17})
    assert "MENOR DE IDADE" in conteudos(modelo)[0]
    assert "lead_menor_sem_responsavel" in {g["codigo"] for r in saida.reprovacoes for g in r}
    assert "responsável" in " ".join(textos(saida)) and saida.etapa_depois in (None, "", "sdr")
    assert not comando.duro("lead_menor_sem_responsavel")


async def test_depois_de_pedir_nao_repete_o_pedido():
    modelo, saida = await _roda(["Oi, sou a mãe dele"], [resposta("Oi! Que bom que veio. Qual é o nome dele?")],
                                {"beneficiario_relacao": "proprio", "beneficiario_idade": 17},
                                [_ia("Sua mãe, seu pai ou outro responsável pode falar com a gente por aqui?")])
    assert "já pediu a presença" in conteudos(modelo)[0] and "lead_menor_sem_responsavel" not in str(saida.reprovacoes)


# ------------------------------------------------------------------ idade no acidente pelo ano de nascimento
RELATO = ("eu tinha 13 anos de idade, eu acredito que era mais ou menos essa idade, eu sou de 73, cortei a ponta do dedo, "
          "nessa época podia registrar menino, CLT")
DISPENSA = resposta("Neste momento, não vamos conseguir seguir com esse pedido.", "Você ainda não trabalhava quando se feriu.",
                    transferir="desqualificado")


async def test_ano_de_nascimento_manda_na_idade_falada():
    """Sousa & Costa 5d475594: nascido em 73, acidente em 1989: tinha 16, não 13."""
    modelo, saida = await _roda([RELATO], [resposta("Entendi. O acidente deixou alguma limitação no dedo?")],
                                {"acidente_ano": 1989, "vinculo_na_data": "clt", "nome": "Paulo"})
    assert "cerca de 16 anos" in conteudos(modelo)[0] and turno.ORIENTACAO_CRIANCA not in conteudos(modelo)[0]
    assert not saida.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA) and saida.etapa_depois in (None, "", "sdr")
    assert saida.fatos_depois[turno.MARCA_IDADE_NO_ACIDENTE] == 16


async def test_idade_aproximada_pergunta_o_ano_e_nao_dispensa():
    fatos = {"acidente_ano": 1989, "nome": "Paulo"}
    _, saida = await _roda(["acho que eu tinha 13 anos, mais ou menos"], [DISPENSA, DISPENSA, DISPENSA], fatos)
    assert saida.etapa_depois in (None, "", "sdr") and textos(saida) == [turno.PERGUNTA_ANO_DE_NASCIMENTO]
    fatos = {**fatos, **{f["chave"]: f["valor"] for f in saida.fatos_novos}}
    modelo, depois = await _roda(["1973"], [resposta("Obrigado! Você era registrado em carteira?")], fatos,
                                 [_ia(turno.PERGUNTA_ANO_DE_NASCIMENTO)])
    assert "cerca de 16 anos" in conteudos(modelo)[0] and not depois.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA)
    modelo, crianca = await _roda(["1980"], [DISPENSA], fatos, [_ia(turno.PERGUNTA_ANO_DE_NASCIMENTO)])
    assert crianca.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA) and crianca.etapa_depois == "desqualificado"


async def test_dispensado_como_crianca_que_era_clt_volta_a_qualificacao():
    fatos = {"acidente_ano": 1989, "vinculo_na_data": "clt", "nome": "Paulo", turno.MARCA_ACIDENTE_CRIANCA: True,
             turno.MARCA_IDADE_NO_ACIDENTE: 13}
    volta = resposta("Você tem razão, me desculpe pelo engano. O acidente deixou alguma limitação no dedo?", transferir="sdr")
    for relato in (RELATO, "eu tinha 13 anos"):
        modelo, saida = await _roda(["Não, você compreendeu errado, eu era CLT, funcionário, ajudante"], [volta], fatos,
                                    [_lead(relato), _ia("Você ainda não trabalhava quando se feriu.")], etapa="desqualificado")
        assert saida.etapa_depois == "sdr" and not saida.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA), relato
        assert ("cerca de 16 anos" if "73" in relato else turno.PERGUNTA_ANO_DE_NASCIMENTO) in conteudos(modelo)[0]


async def test_crianca_de_verdade_continua_dispensada():
    for fala in ("quando eu tinha 8 anos caí da bicicleta", "eu tinha 12 anos, não trabalhava"):
        _, saida = await _roda([fala], [DISPENSA], {"acidente_ano": 1995, "nome": "Paulo"})
        assert saida.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA) and saida.etapa_depois == "desqualificado", fala


def test_ano_de_nascimento_dito_pelo_lead():
    def ano(fala, historico=()):
        return turno._ano_de_nascimento(entrada([fala], historico=list(historico)))
    assert ano("eu sou de 73") == 1973 and ano("nasci em 15 de março de 1980") == 1980 and ano("nasci em 85") == 1985 and ano("nasci dia 31 de maio de 1980") == 1980
    assert ano("sou de Contagem") is None and ano("trabalhei em 1990") is None and ano("sou de 45 anos") is None


async def test_idade_bem_baixa_mesmo_aproximada_nao_pergunta():
    _, saida = await _roda(["acho que eu tinha 7 anos quando caí"], [DISPENSA], {"acidente_ano": 1995, "nome": "Paulo"})
    assert saida.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA) and saida.etapa_depois == "desqualificado"


# ------------------------------------------------------------------ abertura sem explicar o benefício (Cláudio 8d51d9fd)
PEDIDO = "Olá! Quero saber mais informações sobre o auxilio acidente, por favor"


@pytest.mark.parametrize("fala, geral", [
    (PEDIDO, True), ("Boa noite, queria saber mais sobre essa indenização", True), ("Olá! Tenho interesse e queria mais informações, por favor.", True),
    ("Olá! Posso ter mais informações sobre isso?", True), ("Olá! Vi o anúncio sobre o auxílio-acidente e gostaria de saber mais.", True),
    ("Sofri um acidente e fiquei com sequelas, tenho direito ao Auxílio-Acidente?", True), ("Quais são os requisitos para solicitar o BPC/LOAS?", True),
    ("Olá! Sou de baixa renda, tenho Cadastro Único , tenho direito ao BPC?", True), ("Olá, sofri um acidente e fiquei com sequelas permanentes.", True),
    ("Quais os requisitos do BPC? Tenho 61 anos e não recebo nada", False), ("Sofri um acidente em 2019 e perdi o dedo", False), ("sim", False),
    ("Quero saber se tenho direito", True), ("MGR#1 - Quero falar com um especialista em Auxílio-Acidente", True),
    ("#0.9 Olá, gostaria da ajuda de um advogado para saber mais do auxílio-acidente.", True), ("Olá! Sofri um acidente e queria mais informações", True), ("O que é o auxílio-acidente?", False), ("Quero saber mais, quebrei o pé em 2019", False), ("Olá", True)])
def test_pedido_geral_de_informacao(fala, geral):
    primeira = entrada([fala])
    primeira.historico = []
    assert turno._so_pediu_informacao(primeira) is geral
    assert not turno._so_pediu_informacao(entrada([fala], historico=[_ia("Olá! Em que ano foi o acidente?")]))


async def test_na_abertura_a_ia_nao_explica_o_beneficio():
    explica = resposta("Olá! Me chamo Júlia.", "O auxílio-acidente é um pagamento mensal do INSS para quem ficou com alguma "
                       "limitação. Em que ano aconteceu o acidente?")
    certa = resposta("Olá! Me chamo Júlia.", "Em que ano aconteceu o acidente?")
    modelo, saida = await _roda([PEDIDO], [explica, certa])
    assert "NÃO explique o" in conteudos(modelo)[0] and "pagamento mensal" not in " ".join(textos(saida))
    assert "explicou_na_abertura" in {g["codigo"] for r in saida.reprovacoes for g in r}
    modelo, _ = await _roda(["O que é o auxílio-acidente?"], [explica])
    assert "NÃO explique o" not in conteudos(modelo)[0]


def test_voce_fala_de_onde_e_especialidade():
    for fala in ("Você fala de onde ?", "vcs atendem de onde", "de onde vocês falam?"):
        assert turno._perguntou_onde_fica(entrada([fala]), "sdr"), fala
    assert turno._PERGUNTA_DA_AREA.search(turno.normalizar_texto("Sua especialidade seria qual ?"))


async def test_a_ia_insiste_e_a_abertura_sai_fixa():
    explica = resposta("Olá! Me chamo Júlia, do escritório Teste; o BPC é para quem tem 65 anos ou mais.", "O auxílio-acidente é pago todo "
                       "mês pelo INSS a quem ficou com limitação. Em que ano aconteceu o acidente?")
    _, saida = await _roda([PEDIDO], [explica, explica, explica])
    fala = " ".join(textos(saida))
    assert "todo mês" not in fala and "65 anos" not in fala and "Me chamo Júlia" in fala and "Em que ano aconteceu o acidente?" in fala
    assert "explicacao_tirada_da_abertura" in tipos(saida)
    # Quem contou o caso com as próprias palavras recebe a resposta da IA inteira.
    _, livre = await _roda(["Quebrei o pé em 2019 no serviço, isso dá direito a quê?"], [explica])
    assert "todo mês" in " ".join(textos(livre))


# ------------------------------------------------------------------ leitura do dia 21/12: engano dito de outro jeito
@pytest.mark.parametrize("fala, engano", [
    ("Engano perdao", True), ("Me desculpa eu bati errado", True), ("Foi errado.", True), ("foi sem querer", True),
    ("É que quando eu fui apertar um botão aqui, eu apertou e me você sem querer", True),
    ("nada não, foi bater aqui. Eu bati aqui, moça, na tecla do celular e ficou, digitei aqui, sem querer.", True),
    ("Cliquei errado. Eu não assumi acidente, não. Eu cliquei errado. Não estou correndo atrás de acidente, não, seguro, não.", True),
    ("bati errado o joelho na queda", False), ("Apertei o dedo na prensa sem querer, perdi a ponta", False),
    ("fui enganado pelo advogado", False), ("o INSS foi errado comigo", False), ("cortei sem querer com a serra", False),
    ("O médico errado me atendeu", False), ("foi errado o que a empresa fez comigo", False)])
def test_engano_dito_de_outro_jeito(fala, engano):
    e = entrada([fala])
    e.historico = [_lead("Olá! Quero mais informações"), _ia("Em que ano aconteceu o acidente?")]
    assert turno._engano_no_comeco(e) is engano


def test_lembrete_nao_sai_depois_da_despedida():
    from app.followup import agente
    despedida = _ia("Tudo bem, Heitor. Vou encerrar por aqui; se quiser continuar em outro momento, é só me chamar.")
    assert agente.casa_encerrou([_lead("para"), despedida])
    assert agente.casa_encerrou([_lead("para"), despedida, _ia("Só falta você me contar se ficou alguma limitação. Pode me dizer?")])
    assert not agente.casa_encerrou([_lead("para"), despedida, _lead("Mudei de ideia, quero continuar")])


def test_remedio_caro_nao_e_objecao_de_preco():
    """Fernando e4a56f53: falou do preço dos remédios e recebeu o áudio dos honorários."""
    assert not turno._trouxe_a_objecao("caro", ["Fui no advogado e não deu", "Tô tomando, mas esses remédios também é caro, eles não dão"])
    assert turno._trouxe_a_objecao("caro", ["achei caro o que vocês cobram"])


# ------------------------------------------------------------------ os 7 da leitura de 21/12 (dono: "corrija esse")
def test_pode_prosseguir_confirma_o_resumo():
    for fala in ("pode prosseguir", "pode continuar", "Pode mandar o contrato", "sim pode seguir", "bom dia pode gerar"):
        assert turno._confirma_no_lote([fala]), fala
    for fala in ("pode corrigir o nome", "não pode", "pode ser amanhã", "pode gerar mas o cep tá errado"):
        assert not turno._confirma_no_lote([fala]), fala


ASSINOU = "Só pra eu não errar: você chegou a assinar contrato ou procuração com algum advogado para esse pedido?"
DE_NOVO = "Paulo, você assinou contrato ou procuração com algum advogado para esse pedido de Auxílio-Acidente?"


async def test_pergunta_respondida_com_nao_seco_nao_volta():
    fatos = {**BASE, "vinculo_na_data": "clt", "tem_advogado_no_caso": "nao", "documento_medico": "sim"}
    _, saida = await _roda(["Não"], [resposta(DE_NOVO)] * 3, fatos, [_ia(ASSINOU)])
    assert "assinou contrato" not in " ".join(textos(saida)) and "?" in " ".join(textos(saida))
    assert "pergunta_respondida_tirada" in tipos(saida)


@pytest.mark.parametrize("ultima, fala", [
    ("Conseguiu entender como funciona o benefício?", "Não"), (ASSINOU, "Não entendi"), (ASSINOU, "não, só conversei com um"),
    ("Posso começar a sua ficha?", "Não")])
def test_perguntar_de_novo_quando_cabe(ultima, fala):
    e = entrada([fala], historico=[_ia(ultima)])
    assert turno._repetiu_a_respondida(e, [ultima]) is None


def _bpc_nega(fala, valor="bpc"):
    prod = produto("bpc-loas-autismo")
    s = turno.Saida(fatos_depois={"recebe_beneficio": valor})
    turno._negou_o_beneficio(entrada([fala], prod=prod, historico=[_ia("Só pra eu não errar: hoje já é pago algum benefício do INSS para você?")]), prod, s)
    return s.fatos_depois["recebe_beneficio"]


def test_negar_o_beneficio_corrige_a_ficha():
    assert _bpc_nega("Não tem nenhum benefício, eu estou só pagando o INSS e tá atrasado.") == "nenhum"
    assert _bpc_nega("Sim, recebo o BPC") == "bpc" and _bpc_nega("não recebo nada, só a pensão") == "bpc"


@pytest.mark.parametrize("fala, vale", [
    ("Nunca sofri acidente  , obrigada...", True), ("Não sofri acidente não", True), ("Eu nunca tive acidente", True),
    ("Não sofri acidente de moto, foi queda no serviço", False), ("nunca sofri acidente antes desse", False)])
def test_quem_nunca_teve_acidente(fala, vale):
    e = entrada([fala])
    e.historico = [_lead("Olá! Quero mais informações"), _ia("Em que ano aconteceu o acidente?")]
    assert turno._nunca_teve_acidente(e) is vale


def test_depois_do_nao_por_agora_a_ia_para_de_perguntar():
    h = [_ia("Posso começar a sua ficha?"), _lead("não por agora"), _lead("estou avaliando outros profissionais"),
         _ia("Sem problema! Quando puder, é só me chamar aqui.")]
    assert turno._recusou_ha_pouco(entrada(["ok", "obrigado pela atenção"], historico=h))
    assert turno._recusou_ha_pouco(entrada(["chamo vcs"], historico=h))
    assert not turno._recusou_ha_pouco(entrada(["pensei melhor, vamos fazer"], historico=h))
    assert not turno._recusou_ha_pouco(entrada(["ok"], historico=[_ia("Posso começar?"), _lead("sim")]))
    assert not turno._recusou_ha_pouco(entrada(["ok"], historico=h + [_lead("quanto vocês cobram?"), _ia("São 5 parcelas.")]))


@pytest.mark.parametrize("fala, vale", [
    ("Sobre alienação parental", True), ("quero ver um divórcio", True), ("Meu filho tem autismo e o pai não paga pensão alimentícia", False),
    ("Sofri um acidente e tenho processo trabalhista", False), ("Bom dia", False)])
def test_so_veio_por_outro_assunto(fala, vale):
    e = entrada([fala])
    e.historico = [_lead("Boa tarde")]
    assert turno._so_veio_por_outro_assunto(e) is vale


async def test_medo_no_contrato_e_respondido_antes_do_dado():
    modelo, _ = await _roda(["Ela tá com medo de complicar a empresa"], [resposta("Quem paga é o INSS, não a empresa. Isso te deixa mais tranquila?")],
                            {"nome": "Samara"}, [_ia("Preciso só do nome completo dele.")], etapa="contratos")
    assert "quem paga o benefício é o INSS" in conteudos(modelo)[0]


@pytest.mark.parametrize("ultima, fala, nova", [
    ("Você já possui advogado atuando hoje no pedido de Auxílio-Acidente?", "Sim", "Você assinou contrato ou procuração com esse advogado para o pedido de Auxílio-Acidente?"),
    ("Você tem algum documento médico da época do acidente?", "Sim", "Na época do acidente, você trabalhava de carteira assinada?"),
    ("Você recebeu auxílio-doença na época do acidente?", "Sim", "Por quanto tempo você recebeu o auxílio-doença?")])
def test_pergunta_seguinte_nao_e_repetida(ultima, fala, nova):
    assert turno._repetiu_a_respondida(entrada([fala], historico=[_ia(ultima)]), [nova]) is None


# ------------------------------------------------------------------ ajustes da leitura do dia e supervisor das trocas
def _ajuste(novas, resposta_ia, historico=(), etapa="sdr", **fatos):
    e = entrada(novas, etapa=etapa, fatos=fatos, historico=list(historico))
    e.historico = list(historico)
    return turno._ajustes_da_leitura(e, turno.Saida(fatos_depois=dict(fatos)), etapa, [resposta_ia])


def test_ajustes_da_leitura():
    contou = [_lead("Tive um acidente de trajeto e fiquei afastado por 1 ano e 4 meses")]
    assert "não pergunte de novo" in _ajuste(["Sim"], "Por quanto tempo você recebeu o auxílio-doença?", contou)
    assert _ajuste(["Sim"], "Por quanto tempo você recebeu o auxílio-doença?", [_lead("sofri uma queda")], auxilio_doenca="sim") is None
    assert "melhorando" in _ajuste(["Assistente"], "Que bom que você já está melhorando dessa lesão. Recebeu auxílio-doença?")
    assert _ajuste(["já estou melhor"], "Que bom que você já está melhorando.") is None
    assert "ficha" in _ajuste(["Qual o seu nome"], "Sou a Ana. Você já quer iniciar sua ficha?", [_lead("lá pro dia 8 te dou uma resposta")], "closer")
    assert "outra pessoa" in _ajuste(["Eu já falei com ele, entrará em contato com você."], "Combinado! Ele recebeu auxílio-doença?")
    assert _ajuste(["Sim"], "Você tem advogado?") is None and not comando.duro("ajuste_da_leitura")


def test_pergunta_a_quem_recebe_e_com_voce():
    pergunta = "Ela já recebe algum benefício do INSS hoje, como BPC ou pensão?"
    assert "você" in _ajuste(["Tenho uns mais antigos"], pergunta, beneficiario_relacao="proprio")
    assert _ajuste(["Tenho uns mais antigos"], pergunta, beneficiario_relacao="filho") is None


@pytest.mark.parametrize("fala, gravado, fica", [("Não tenho 62", 61, 62), ("não, tenho 70 anos", None, 70), ("Não tenho 65 ainda", 64, 64)])
def test_nao_tenho_62_e_nao_tenho_62(fala, gravado, fica):
    s = turno.Saida(fatos_depois={"beneficiario_idade": gravado})
    turno._idade_com_nao_na_frente(entrada([fala]), s)
    assert s.fatos_depois["beneficiario_idade"] == fica


def test_ultimo_mes_de_trabalho_responde_a_saida():
    from app.cerebro import extrator, resposta_curta
    h = [_ia("Qual foi a última vez que você trabalhou de carteira assinada antes do acidente?")]
    assert not resposta_curta.fora_do_assunto("demissao_ano", "01/2020 meu último mês de trabalho", h, ["01/2020 meu último mês de trabalho"], extrator.normalizar)


def test_supervisor_ve_a_conta_do_sistema():
    from app import supervisor
    fora = supervisor.conta_do_sistema({"acidente_ano": 2026, "acidente_mes": 7, "vinculo_na_data": "mei_autonomo_ci", "demissao_ano": 2017, "demissao_mes": 9})
    dentro = supervisor.conta_do_sistema({"acidente_ano": 2024, "acidente_mes": 6, "vinculo_na_data": "desempregado", "demissao_ano": 2023, "demissao_mes": 11})
    assert "não coberta pelas datas" in fora and "coberta na data do acidente" in dentro and "não coberta" not in dentro
    assert supervisor.conta_do_sistema({}) == "" and fora in supervisor.conteudo(caso="x", de="sdr", para="closer", roteiro="", mensagens=[], regras=fora)
    d = supervisor.detalhe({"veredito": "certa"}, de="sdr", para="closer", modo_atual="silencioso", chamadas=[])
    assert d["versao"] == supervisor.VERSAO == 2


# ---------------------------------------------------------------- 21/12, tarde: os 3 erros da leitura do dia
CNH = ("[O lead enviou o documento \"CNH_e_pdf.pdf\". Conteúdo:]\nQR-CODE\nDocumento assinado com certificado digital em "
       "conformidade\ncom a Medida Provisória nº 2200-2/2001.")


def _contrato(novas, pergunta, funcao, **fatos):
    e = entrada(novas, etapa="contratos", fatos=fatos)
    e.historico = [_ia(pergunta)]
    s = turno.Saida(fatos_depois=dict(fatos))
    funcao(e, s)
    return s.fatos_depois


@pytest.mark.parametrize("pergunta", ["Qual é o número do seu RG ou você não tem agora?", "Agora me passa o número da sua casa?"])
def test_numero_da_medida_provisoria_da_cnh_nao_e_o_numero_da_casa(pergunta):
    assert "numero_casa" not in _contrato([CNH], pergunta, turno._numero_da_casa_pela_resposta)


def test_numero_do_rg_nao_e_o_da_casa_e_a_resposta_certa_segue_valendo():
    f = turno._numero_da_casa_pela_resposta
    assert "numero_casa" not in _contrato(["4920"], "Qual é o número do seu RG?", f)
    assert _contrato(["190"], "Qual é o número?", f)["numero_casa"] == "190"


@pytest.mark.parametrize("fala, valor", [
    ("Jardim aureny 3 avenida D qd 130 lt 25 palmas Tocantins", "S/N"), ("Rua das gardênia quadra 45 lote 38 setor expansul", "S/N"),
    ("Rua das flores 120 quadra 5 lote 3", None), ("Moro na avenida D", None)])
def test_endereco_por_quadra_e_lote_fica_sem_numero(fala, valor):
    assert _contrato([fala], "Qual é a rua?", turno._numero_junto_da_rua, endereco="Avenida D").get("numero_casa") == valor


@pytest.mark.parametrize("fala, pergunta, dispensa", [
    ("Não sei meu cep", "Me confirma seu endereço: rua, bairro, cidade/UF e CEP?", True), ("Não sei", "Qual é o seu CEP?", True),
    ("Sim", "Posso manter o endereço sem o CEP?", True), ("Não sei", "Qual é a sua rua e o CEP?", False),
    ("Não tenho meu CEP de cabeça só amanha", "Me informe o seu CEP?", False), ("Não sei o cep, vou ver aqui", "Qual o CEP?", False),
    ("Sim", "Qual é o seu CEP?", False)])
def test_quem_nao_sabe_o_cep_segue_sem_ele(fala, pergunta, dispensa):
    assert (_contrato([fala], pergunta, turno._sem_cep_pela_resposta).get("cep") == "não informado") is dispensa


def test_contrato_sai_sem_cep_so_quando_o_lead_nao_sabe():
    from app.contrato import dados
    base = {"nome": "Ana Lima", "cpf": "529.982.247-25", "endereco": "Avenida D", "numero": "S/N", "bairro": "Aureny", "cidade": "Palmas", "estado": "TO"}
    certo, erros = dados.validar_dados({**base, "cep": "não informado"}, "5563999990000", dados.OBRIGATORIOS_PADRAO)
    assert not erros and certo["cep"] == "Não informado"
    for cep in ({}, {"cep": "7702"}):
        assert [e.campo for e in dados.validar_dados({**base, **cep}, "5563999990000", dados.OBRIGATORIOS_PADRAO)[1]] == ["cep"]


@pytest.mark.parametrize("novas, vale", [
    (["Não tenho", "CadAstro", "É isso que preciso"], True), (["Gostaria de saber como faço para receber o bolsa"], True),
    (["Olá! Sou de baixa renda, tenho Cadastro Único , tenho direito ao BPC?", "Preciso de ajuda"], False),
    (["não tenho condição, ele nem vem mais pro CAPS"], False), (["Tenho o cadastro sim"], False), (["Tenho como renda só bolsa família 749.00"], False)])
def test_duvida_do_bolsa_e_do_cadastro(novas, vale):
    assert turno._quer_saber_do_cadastro(entrada(novas)) is vale


def test_nao_pergunta_o_tempo_do_auxilio_que_o_lead_nao_disse_ter_recebido():
    pergunta = "Por quanto tempo você recebeu o auxílio-doença?"
    antes = [_lead("eu fui atropelado e tenho sequelas até hoje na clavícula"), _ia("Essas vantagens fariam diferença?")]
    assert "não disse que recebeu" in _ajuste(["Sim muito"], pergunta, antes)
    assert _ajuste(["Sim"], pergunta, antes, auxilio_doenca="sim") is None
    assert _ajuste(["fiquei encostado"], pergunta, antes) is None


@pytest.mark.parametrize("fala, crianca", [
    ("Tenho a carteira assinada desde os 18 anos, comecei a trabalhar em função de trabalho mesmo assim e já com meu pai quando era "
     "criança, praticamente. Nunca fiquei um ano inteiro sem assinar", False),                                        # cc90e859
    ("a situação minha é bem complicada, quando eu era criança não estudei nada, infelizmente", False),
    ("tive um acidente quando era criança, hoje tenho 31 anos", True), ("Quando era criança", True),
    ("não foi em serviço, foi acidente de bicicleta quando era pequeno", True), ("eu tinha 9 anos de idade", True)])
def test_falar_da_infancia_nao_e_acidente_na_infancia(fala, crianca):
    assert turno._acidente_de_crianca([fala]) is crianca


def test_base_nao_empurra_a_resposta_para_depois_do_contrato():
    """21/12 (dono, Velter da Paloma): a IA disse que a dúvida "fica marca para uma contratação futura?" só seria
    esclarecida depois da formalização, e o lead desistiu. A regra fixa da base proíbe essa frase."""
    from app import conhecimento
    assert "Nunca diga que a resposta só vem depois do contrato" in conhecimento.REGRA_FONTES
    assert "vai confirmar com a equipe" not in conhecimento.REGRA_FONTES.replace("nem dizer que vai confirmar com a equipe", "")
