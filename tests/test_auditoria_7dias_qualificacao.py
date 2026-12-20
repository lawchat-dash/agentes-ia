"""Leitura de 1.756 leads (13 a 19/12/2026), tema qualificação (falas reais, anonimizadas):
- Auxílio-Acidente: sequela, documento médico, carteira e advogado são perguntados uma vez antes do Closer;
- pergunta feita e respondida de qualquer jeito, ou contada pelo lead, não volta, e nenhuma prende o lead;
- BPC: sem a renda nunca perguntada, a passagem não sai mesmo com a IA insistindo;
- Período de Graça: sem a conta das datas não desqualifica; documento é confirmado antes de encerrar;
- "pra me receber o auxílio acidente" não é "já recebe"; "Fraturei a perna" não é sequela."""
from __future__ import annotations

import pytest

from app.cerebro import catalogo, turno
from app.cerebro.extrator import conferir
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import entrada, extrai, produto, resposta

PERGUNTAS = turno.PERGUNTAS_ANTES_DO_CLOSER_AA
PASSA = resposta("Maravilha! Nós podemos te ajudar no seu caso.", "Posso te explicar como funciona o Auxílio-Acidente?",
                 transferir="closer")
COMPLETO = {"acidente_ano": 2024, "sequela": "sim", "documento_medico": "sim", "vinculo_na_data": "clt",
            "tem_advogado_no_caso": "nao"}


def ia(t):
    return {"autor": "você", "texto": t}


def lead(t):
    return {"autor": "lead", "texto": t}


def faltam(historico, novas=("Sim",), etapa="sdr", fatos=None):
    e = entrada(novas, etapa=etapa, historico=historico)
    return turno._falta_antes_do_closer_aa(e, turno.Saida(fatos_depois=dict(fatos or {})), etapa)


async def passa(novas, etapa="sdr", fatos=None, historico=None, respostas=(PASSA, PASSA), prod=None, extraidos=()):
    modelo = ModeloFalso({"extrator": extrai(*extraidos), "etapa": list(respostas)})
    return await turno.processar(modelo, entrada(novas, etapa=etapa, fatos=fatos, historico=historico, prod=prod))


def textos(saida):
    return [m.get("texto", "") for m in saida.mensagens]


# ------------------------------------------------------------------ o que falta
@pytest.mark.parametrize("chave", list(PERGUNTAS))
async def test_sem_a_pergunta_obrigatoria_a_ia_e_avisada_e_so_a_do_advogado_segura(chave):
    """Dono, 20/12: "a IA manda no final". Sequela, carteira e documento recente são conselho; a do advogado é dura."""
    fatos = {k: v for k, v in COMPLETO.items() if k != chave}
    saida = await passa(["Entendi"], fatos=fatos, historico=[ia("Você se chama João?"), lead("João")])
    assert PERGUNTAS[chave] in " ".join(g["orientacao"] for g in saida.reprovacoes[0])
    if chave != "tem_advogado_no_caso":
        assert saida.etapa_depois == "closer"
        return
    assert saida.etapa_depois == "sdr" and textos(saida)[-1] == PERGUNTAS[chave]
    assert "Maravilha" not in " ".join(textos(saida)) and sum("?" in t for t in textos(saida)) == 1


async def test_com_tudo_respondido_vai_ao_closer():
    assert (await passa(["Não"], fatos=COMPLETO)).etapa_depois == "closer"


async def test_periodo_de_graca_pergunta_o_advogado():
    """78811c13, 624976e1, 4594bcc7: do Período de Graça direto ao Closer."""
    fatos = {"acidente_ano": 2026, "acidente_mes": 6, "sequela": "sim", "documento_medico": "sim", "auxilio_doenca": "sim",
             "vinculo_na_data": "desempregado", "demissao_meses_antes_do_acidente": 6, "seguro_desemprego": "nao"}
    saida = await passa(["Sim"], etapa="periododegraca", fatos=fatos)
    assert saida.etapa_depois == "periododegraca" and textos(saida)[-1] == PERGUNTAS["tem_advogado_no_caso"]
    # Respondida (de qualquer jeito), segue: não prende.
    depois = await passa(["só queria ver se tenho direito"], etapa="periododegraca",
                         fatos={**fatos, **{f["chave"]: f["valor"] for f in saida.fatos_novos}},
                         historico=[ia(PERGUNTAS["tem_advogado_no_caso"])])
    assert depois.etapa_depois == "closer"


def test_trilha_rural_pula_a_carteira_e_nao_o_advogado():
    """edf710b4, 63a9d6c1: o documento rural levava direto ao Closer; a pergunta da prova rural não é a do médico."""
    historico = [ia("O acidente deixou alguma sequela?"), lead("sim"),
                 ia("Você tem algum documento dessa época? Pode ser: bloco de produtor, PRONAF."), lead("Tenho CAF")]
    assert faltam(historico, fatos={"vinculo_na_data": "rural"}) == ["documento_medico", "tem_advogado_no_caso"]


# ------------------------------------------------------------------ não repete e não prende
@pytest.mark.parametrize("chave,pergunta,fala", [
    ("sequela", "O acidente gerou alguma sequela ou limitação, mesmo que leve?", "foi em casa"),
    ("documento_medico", "Você possui algum documento médico da época do acidente?", "acho que joguei fora"),
    ("vinculo_na_data", "Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu?", "num lembro"),
    ("tem_advogado_no_caso", "Você já possui advogado atuando no Auxílio-Acidente?", "?")])
def test_pergunta_feita_e_respondida_nao_volta(chave, pergunta, fala):
    assert chave not in faltam([ia(pergunta), lead(fala)])
    assert chave not in faltam([ia(pergunta)], novas=[fala])
    assert chave in faltam([ia("Em que mês e ano aconteceu o acidente?"), lead("2020")], novas=["ok"])


@pytest.mark.parametrize("chave,fala", [
    ("sequela", "Meu braço funciona só 70%, tenho três parafusos"), ("sequela", "até hoje o joelho dói"),
    ("documento_medico", "tenho os laudos todos aqui"), ("vinculo_na_data", "eu era registrado na padaria"),
    ("vinculo_na_data", "trabalhava por conta própria"), ("tem_advogado_no_caso", "não tenho advogado nenhum"),
    ("sequela", "Tenho sequelas no pescoço e ombro"), ("documento_medico", "O hospital não tem registros médicos"),
    ("documento_medico", "tem os documentos do hospital"), ("vinculo_na_data", "Na carteira estava como serviços gerais"),
    ("vinculo_na_data", "eu trabalhava na prefeitura como motorista"),
    ("tem_advogado_no_caso", "Já tem advogado?\nNão")])
def test_o_que_o_lead_ja_contou_nao_e_perguntado(chave, fala):
    assert chave not in faltam([ia("Me conta o que aconteceu"), lead(fala)])


@pytest.mark.parametrize("chave,fala", [
    ("sequela", "Ou quem ficou com seqüela."),                       # texto do anúncio (c9e8db83)
    ("tem_advogado_no_caso", "meu advogado não me responde"), ("vinculo_na_data", "eu trabalhava em outro estado"),
    ("tem_advogado_no_caso", "onde fica o escritório?")])
def test_fala_que_nao_responde_continua_faltando(chave, fala):
    assert chave in faltam([ia("Me conta o que aconteceu"), lead(fala)])


def test_texto_da_ia_sem_pergunta_ou_de_outro_assunto_nao_conta():
    assert "vinculo_na_data" in faltam([ia("Tem atestado ou registro no hospital?"), lead("sim")])
    assert "sequela" in faltam([ia("O auxílio-acidente é para quem ficou com sequela."), lead("ok")])


async def test_nenhuma_pergunta_segura_a_passagem_mais_de_duas_vezes():
    """A IA segura, mas pergunta outra coisa (ou o verificador tira a pergunta): depois de duas vezes, segue."""
    fatos = {k: v for k, v in COMPLETO.items() if k != "tem_advogado_no_caso"}
    outra = resposta("Certo. Posso seguir com o seu caso?")
    for vez in (1, 2):
        saida = await passa(["ok"], fatos=fatos, respostas=(PASSA, outra))
        assert saida.etapa_depois == "sdr"
        fatos = {**fatos, **{f["chave"]: f["valor"] for f in saida.fatos_novos}}
        assert fatos[turno.MARCA_SEGUROU_O_CLOSER] == {"tem_advogado_no_caso": vez}
    assert (await passa(["ok"], fatos=fatos)).etapa_depois == "closer"


async def test_sem_documento_nao_exclui_acidente_recente():
    fatos = {k: v for k, v in COMPLETO.items() if k != "documento_medico"}
    saida = await passa(["não tenho"], fatos=fatos, historico=[ia("Você possui algum documento médico da época do acidente?")])
    assert saida.etapa_depois == "closer"


# ------------------------------------------------------------------ BPC
def bpc():
    return produto("bpc-loas")


BPC_FATOS = {"beneficiario_idade": 66, "beneficiario_relacao": "proprio", "pessoas_na_casa": 2, "tem_advogado_no_caso": "nao",
             "recebe_beneficio": "nenhum"}


def test_bpc_renda_nunca_perguntada_segura():
    """1fa52db2: "só eu trabalho" e foi ao Closer sem a renda; 8b3b1eae: mora sozinha, a renda não foi perguntada."""
    e = entrada(["Não"], prod=bpc(), historico=[ia("Você já tem advogado cuidando desse pedido?")])
    pergunta = turno._renda_nunca_perguntada_bpc(bpc(), BPC_FATOS, e)
    assert pergunta and "recebe algum dinheiro" in pergunta
    assert turno._renda_nunca_perguntada_bpc(bpc(), {**BPC_FATOS, "renda_casa": "não sei"}, e) is None
    assert turno._renda_nunca_perguntada_bpc(bpc(), {**BPC_FATOS, "renda_a_conferir": "sim"}, e) is None
    # Perguntada e sem valor (b25aa6e2, áudios ruins): segue "a confirmar", sem laço.
    ja = entrada(["tá"], prod=bpc(), historico=[ia("Quanto entra de renda por mês na casa?"), lead("é um bom")])
    assert turno._renda_nunca_perguntada_bpc(bpc(), BPC_FATOS, ja) is None


async def test_bpc_a_ia_insiste_e_a_renda_e_perguntada():
    frase = resposta("Maravilha! Nesse caso, conseguimos ajudar sim!", "Posso te explicar como funciona o BPC?",
                     transferir="closer")
    saida = await passa(["Não"], fatos=BPC_FATOS, prod=bpc(), respostas=(frase, frase),
                        historico=[ia("Você já tem advogado cuidando desse pedido?")])
    assert saida.etapa_depois == "sdr" and "recebe algum dinheiro" in textos(saida)[-1]


# ------------------------------------------------------------------ desqualificado errado
NEGA = resposta("Pelas datas, você não estava coberta pelo INSS quando o acidente aconteceu, e essa proteção é necessária.",
                transferir="desqualificado")


def periodo(fatos, novas=("Sim",), historico=None):
    e = entrada(novas, etapa="periododegraca", historico=historico)
    return turno._periodo_sem_conta(e, produto(), turno.Saida(fatos_depois=dict(fatos)), None)


def test_periodo_de_graca_sem_conta_nao_desqualifica():
    # 38364377: de carteira assinada na data, "não estava coberta" ("Como não?").
    assert "passe para o Closer" in periodo({"vinculo_na_data": "clt", "acidente_ano": 2013})
    # 1c9a9980: "Já tem um bom tempo que eu assinei minha carteira" e ninguém perguntou quando.
    assert turno.PERGUNTA_SAIDA_DO_PERIODO in periodo({"vinculo_na_data": "mei_autonomo_ci", "ja_foi_clt": "sim",
                                                       "acidente_ano": 2024})


@pytest.mark.parametrize("fatos", [
    {"ja_foi_clt": "nao", "acidente_ano": 2023}, {"_sem_carteira_antes": True, "acidente_ano": 2026},
    {"vinculo_na_data": "desempregado", "demissao_ano": 2015, "demissao_mes": 1, "acidente_ano": 2024, "acidente_mes": 5},
    {"aposentado": "sim", "acidente_ano": 2024}, {"demissao_ha_muitos_anos": "sim", "acidente_ano": 2025}])
def test_desqualificacao_certa_no_periodo_de_graca_continua(fatos):
    assert periodo(fatos) is None


def test_ja_perguntou_a_saida_e_o_lead_nao_soube_nao_segura():
    h = [ia(turno.PERGUNTA_SAIDA_DO_PERIODO), lead("não sei")]
    assert periodo({"ja_foi_clt": "sim", "acidente_ano": 2024}, historico=h) is None


async def test_ia_insiste_em_desqualificar_sem_conta_e_a_pergunta_sai(monkeypatch):
    original = catalogo.ProdutoCatalogo.ferramentas_do_papel
    monkeypatch.setattr(catalogo.ProdutoCatalogo, "ferramentas_do_papel",
                        lambda self, papel: {**original(self, papel), "calculadora": papel == "periododegraca"})
    saida = await passa(["Sim"], etapa="periododegraca", respostas=(NEGA, NEGA),
                        fatos={"vinculo_na_data": "mei_autonomo_ci", "ja_foi_clt": "sim", "acidente_ano": 2024})
    assert saida.etapa_depois == "periododegraca" and textos(saida) == [turno.PERGUNTA_SAIDA_DO_PERIODO]
    saida = await passa(["Sim"], etapa="periododegraca", respostas=(NEGA, NEGA),
                        fatos={"vinculo_na_data": "clt", "acidente_ano": 2013})
    assert saida.etapa_depois == "periododegraca" and textos(saida) == [turno.PERGUNTA_REGISTRO_NO_DIA]


async def test_documento_e_confirmado_uma_vez_antes_de_encerrar():
    """415a24d8: "Não recebi nada comigo não!!!" desqualificou por falta de documento, sem confirmar."""
    nega = resposta("Como você informou que não tem documento médico da época do acidente, não vamos conseguir seguir.",
                    transferir="desqualificado")
    fatos = {"acidente_ano": 2000, "sequela": "sim"}
    saida = await passa(["Não recebi nada comigo não"], fatos=fatos, respostas=(nega, nega),
                        extraidos=[("documento_medico", "nao", "Não recebi nada comigo não")])
    assert saida.etapa_depois == "sdr" and "nenhum documento médico" in textos(saida)[-1]
    confirmado = await passa(["não tenho nenhum"], fatos={**fatos, "documento_medico": "nao"}, respostas=(nega, nega),
                             historico=[ia(textos(saida)[-1])])
    assert confirmado.etapa_depois == "desqualificado"


async def test_advogado_dito_direto_continua_desqualificando():
    """9070021c, fb52e4f2: "Você já possui advogado...?" -> "Possuo sim" (regra do dono: desqualifica direto)."""
    nega = resposta("Como já existe um advogado cuidando desse pedido, não podemos assumir o mesmo caso.",
                    transferir="desqualificado")
    saida = await passa(["Possuo sim"], fatos={"acidente_ano": 2025, "sequela": "sim"}, respostas=(nega, nega),
                        historico=[ia("Você já possui advogado atuando hoje no pedido de Auxílio-Acidente?")],
                        extraidos=[("tem_advogado_no_caso", "sim", "Possuo sim")])
    assert saida.etapa_depois == "desqualificado"


# ------------------------------------------------------------------ fatos lidos errado
@pytest.mark.parametrize("fala,vale", [
    ("entrar com processo pra me receber o auxílio acidente", False), ("quero receber o auxílio acidente", False),
    ("Eu recebo auxílio acidente queria saber se vocês aumenta", True), ("recebo pecúlio todo mês", True),
    ("eu já recebi o auxílio acidente", True)])
def test_querer_receber_nao_e_ja_receber(fala, vale):
    """f56d4188: "pra me receber o auxílio acidente" virou "já recebe" e desqualificou."""
    prod = produto()
    r = conferir({"fatos": [{"chave": "ja_recebe_auxilio_acidente", "valor": "sim", "trecho": fala}], "sinais": [],
                  "intencoes": {}}, [fala], {}, prod)
    assert any(f.chave == "ja_recebe_auxilio_acidente" and f.valor == "sim" for f in r.fatos) is vale


@pytest.mark.parametrize("trecho,fica", [
    ("Fraturei a perna", False), ("Fraturei a clavícula", False), ("eu quebrei o braço", False),
    ("quebrei o osso acetábulo e a perna ficou curta", True), ("Quebrei o pé e até hoje dói", True),
    ("fiquei com sequelas na mão", True), ("Sim", True),
    ("quebrou meus dois cotovelos e o braço direito eu não dobro", True), ("machuquei a mão e tenho um dedo que não mexe", True),
    ("torci a coluna, tirou duas hernas de disco", True)])
def test_contar_a_fratura_nao_e_contar_a_sequela(trecho, fica):
    """43f4a13c, 5d2a145e."""
    saida = turno.Saida(fatos_depois={"sequela": "sim"})
    saida.fatos_novos = [{"chave": "sequela", "valor": "sim", "trecho": trecho}]
    turno._sequela_so_da_fratura(entrada(["Me acidentei"]), saida)
    assert ("sequela" in saida.fatos_depois) is fica


# ------------------------------------------------------------------ revisão de 20/12 (falas reais de outros leads)
@pytest.mark.parametrize("novas,historico", [
    (["Eu torci meu joelho", "até hoje dói para andar"], None),
    (["quebrei o braço"], [ia("O acidente deixou alguma sequela ou limitação?")])])
def test_sequela_contada_no_resto_da_fala_ou_na_resposta_fica(novas, historico):
    saida = turno.Saida(fatos_depois={"sequela": "sim"})
    saida.fatos_novos = [{"chave": "sequela", "valor": "sim", "trecho": novas[0]}]
    turno._sequela_so_da_fratura(entrada(novas, historico=historico), saida)
    assert saida.fatos_depois.get("sequela") == "sim"


def test_bpc_mora_sozinha_nao_ouve_dessas_pessoas_e_nao_repete():
    e = entrada(["Não"], prod=bpc(), historico=[ia("Você já tem advogado cuidando desse pedido?")])
    pergunta = turno._renda_nunca_perguntada_bpc(bpc(), {**BPC_FATOS, "pessoas_na_casa": 1}, e)
    assert "renda" in pergunta and "pessoas" not in pergunta
    ja = entrada(["ok"], prod=bpc(), historico=[ia(pergunta), lead("hum")])
    assert turno._renda_nunca_perguntada_bpc(bpc(), {**BPC_FATOS, "pessoas_na_casa": 1}, ja) is None


@pytest.mark.parametrize("texto,vale", [
    ("Como você não tem documentação médica do acidente, não vamos conseguir prosseguir.", True),      # 1a05ccba
    ("Como já existe contrato com outro advogado, ele já tem seus documentos.", False),
    ("O laudo do hospital mostra que foi AVC, que não conta como acidente.", False),
    ("Sem documento do trabalho na roça não conseguimos seguir.", False)])
def test_so_o_documento_medico_e_confirmado(texto, vale):
    e = entrada(["ok"])
    assert turno._documento_a_confirmar(e, produto(), turno.Saida(fatos_depois={}), [{"tipo": "texto", "texto": texto}]) is vale


@pytest.mark.parametrize("fala", ["Sim", "Não", "não tenho nenhum", "isso", "Tenho o atestado"])
async def test_resposta_a_confirmacao_do_documento(fala):
    """A pergunta é negativa ("você não tem nenhum..."): "sim" não pode virar "tem documento" e ninguém ouve duas vezes."""
    nega = resposta("Sem documento médico da época não vamos conseguir seguir.", transferir="desqualificado")
    pergunta = "Só pra eu não errar: " + turno.PERGUNTA_DO_MOTIVO["documento_medico"]
    saida = await passa([fala], fatos={"acidente_ano": 2000, "sequela": "sim", "documento_medico": "nao",
                                       turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}, respostas=(nega, nega),
                        historico=[ia(pergunta)])
    assert pergunta not in textos(saida)
    assert saida.fatos_depois.get("documento_medico") != "sim" or fala == "Tenho o atestado"


async def test_campos_vazios_nao_quebram():
    e = entrada(["", "ok"], historico=[{"autor": "você", "texto": None}, {"autor": "lead", "texto": None}])
    s = turno.Saida(fatos_depois={})
    assert turno._falta_antes_do_closer_aa(e, s, "sdr")
    turno._sequela_so_da_fratura(e, s)
    turno._periodo_sem_conta(e, produto(), s, None)
    turno._renda_nunca_perguntada_bpc(bpc(), {"pessoas_na_casa": "não sei"}, e)
