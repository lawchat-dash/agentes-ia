"""Erros graves da auditoria de 20/12, frente do vínculo e do período de graça (falas reais, anonimizadas):
- conta fechada em "não coberta": a IA não pergunta mais datas e o lead não ouve "Vamos lá." (da2ca07a, a1506d21);
- nunca teve carteira, ou saiu anos antes do acidente: não vai ao Closer (2dead6cb, 45f5c908);
- BPC que era pago e travou não é pedido novo (b25aa6e2);
- acidente antigo sem documento não encerra com outro acidente recente em aberto (d07c05fe);
- carteira assinada na data não é "não coberta", e quem corrige isso volta à qualificação (38364377);
- ida ao Período de Graça cancelada não deixa o anúncio dela na resposta (ad78a00e)."""
from __future__ import annotations

import pytest

from app.cerebro import catalogo, resposta_curta, turno
from app.cerebro.extrator import normalizar
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import TROCAS, conteudos, entrada, extrai, produto, resposta, textos, tipos

PASSA = resposta(TROCAS["closer"], "Posso te explicar como funciona o Auxílio-Acidente?", transferir="closer")
BASE = {"sequela": "sim", "documento_medico": "sim", "tem_advogado_no_caso": "nao"}
FORA = {**BASE, "vinculo_na_data": "mei_autonomo_ci", "demissao_ano": 2021, "demissao_mes": 5, "acidente_ano": 2025,
        "acidente_mes": 11}


@pytest.fixture(autouse=True)
def calculadora(monkeypatch):
    original = catalogo.ProdutoCatalogo.ferramentas_do_papel
    monkeypatch.setattr(catalogo.ProdutoCatalogo, "ferramentas_do_papel", lambda self, papel: {
        **original(self, papel), "calculadora": papel in ("sdr", "periododegraca")})


def ia(t):
    return {"autor": "você", "texto": t}


def lead(t):
    return {"autor": "lead", "texto": t}


async def roda(novas, *respostas, etapa="periododegraca", fatos=None, historico=None, extraidos=(), prod=None):
    respostas = respostas if len(respostas) > 1 else respostas * 2
    modelo = ModeloFalso({"extrator": extrai(*extraidos), "etapa": list(respostas)})
    saida = await turno.processar(modelo, entrada(novas, etapa=etapa, fatos=fatos, historico=historico, prod=prod))
    return saida, modelo


def travas(saida):
    return {g["codigo"] for r in saida.reprovacoes for g in r}


def orienta(saida, codigo):
    """A orientação que a IA recebeu depois da 1ª resposta. Dono, 20/12: é conselho, e a 2ª resposta dela sai como está."""
    return " ".join(g["orientacao"] for g in saida.reprovacoes[0] if g["codigo"] == codigo)


# ------------------------------------------------------------------ da2ca07a: conta fechada, sem mais datas
@pytest.mark.parametrize("pergunta", [
    "Entendi. Para conferir o período entre seu último emprego e o acidente, em que mês e ano você começou a pagar o MEI?",
    "Certo. Em que dia e mês de 2025 aconteceu o acidente?",
    "Qual foi o dia de novembro de 2025 em que aconteceu o acidente?",
    "Depois desse emprego, você recebeu seguro-desemprego?"])
async def test_conta_fechada_nao_pergunta_mais_datas(pergunta):
    nega = resposta("Pelas datas, você não estava coberto pelo INSS quando o acidente aconteceu.", transferir="desqualificado")
    saida, modelo = await roda(["tava em dia"], resposta(pergunta), nega, fatos=FORA)
    assert "periodo_fora_sem_desqualificar" in travas(saida)
    assert "não coberta pelas datas" in conteudos(modelo)[1] and saida.etapa_depois == "desqualificado"


@pytest.mark.parametrize("texto,fatos", [
    ("O Auxílio-Acidente é um valor pago todo mês a quem ficou com sequela. Ficou claro?", {}),
    ("Claro, fico no aguardo.", {}),
    ("Além do emprego, você contribuiu para o INSS por conta própria nessa época?", {}),
    ("Na época, você estava trabalhando quando o acidente aconteceu?", {}),
    # A conta não fechou, ou outra coisa cobre o lead: a pergunta de data é legítima.
    ("Em que mês de 2025 aconteceu o acidente?", {"demissao_ano": 2024, "acidente_mes": None}),
    ("Em que mês e ano você saiu desse emprego?", {"demissao_ano": None, "demissao_mes": None, "demissao_ha_muitos_anos": "sim"}),
    ("Em que mês e ano você saiu desse emprego?", {"vinculo_na_data": "clt"}),
    ("Em que mês e ano você saiu desse emprego?", {"vinculo_na_data": "desempregado", "auxilio_doenca": "sim"}),
    ("Em que mês e ano você saiu desse emprego?", {"demissao_meses_antes_do_acidente": 5})])
async def test_resposta_boa_no_periodo_de_graca_nao_e_barrada(texto, fatos):
    fatos = {k: v for k, v in {**FORA, **fatos}.items() if v is not None}
    saida, _ = await roda(["o que é auxílio-acidente?"], resposta(texto), fatos=fatos)
    assert "periodo_fora_sem_desqualificar" not in travas(saida)


# ------------------------------------------------------------------ a1506d21: "Vamos lá." sem pergunta
DISSE_2018 = {**BASE, "vinculo_na_data": "mei_autonomo_ci", "demissao_ano": 2018, "acidente_ano": 2022, "acidente_mes": 4}
CONFERE_2018 = "Só pra eu não errar: sua última carteira assinada antes do acidente terminou em 2018, é isso?"


async def test_conta_fechada_sem_pergunta_confere_a_data_e_encerra():
    saida, _ = await roda(["Sim"], resposta("Vamos seguir, Sergio."), fatos={**DISSE_2018, "nome": "Sergio"}, historico=[
        ia(turno.TEXTO_SEM_O_BARRADO), lead("Nao"), ia("Posso seguir com o próximo passo do seu caso?")])
    assert CONFERE_2018 in orienta(saida, "periodo_fora_sem_desqualificar") and saida.etapa_depois == "periododegraca"
    assert textos(saida)[-1] == CONFERE_2018                          # resposta vazia: o motor completa
    depois, _ = await roda(["Sim"], resposta("Vamos lá."), fatos=DISSE_2018, historico=[ia(CONFERE_2018)])
    assert "não coberta pelas datas" in orienta(depois, "periodo_fora_sem_desqualificar")
    assert depois.motivo_estado == "sinal:analise_humana" and "equipe" in " ".join(textos(depois))   # vazia de novo: equipe


async def test_confirmacao_nao_passa_por_cima_da_decisao_da_ia_nem_da_duvida():
    for novas, resp in ((["Não, foi em 2021 que saí"], "Vamos lá."), (["Sim, mas pago o INSS?"], "Vamos lá."),
                        (["Sim"], "E você pagou o carnê nessa época?")):
        saida, _ = await roda(novas, resposta(resp), fatos=DISSE_2018, historico=[ia(CONFERE_2018)])
        assert saida.etapa_depois != "desqualificado", novas


async def test_sem_saber_da_contribuicao_nao_confere_nem_encerra():
    fatos = {**DISSE_2018, "vinculo_na_data": "desempregado"}
    saida, _ = await roda(["Sim"], resposta("Vamos seguir."), fatos=fatos)
    assert "periodo_fora_sem_desqualificar" not in travas(saida) and CONFERE_2018 not in textos(saida)


def test_mes_do_registro_nao_e_o_mes_do_acidente():
    fatos = {"acidente_mes": 4, "acidente_ano": 2022}
    for pergunta in ("Em que mês foi o seu último registro em carteira?", "Em que mês de 2018 terminou o registro?"):
        assert not turno._pergunta_de_dado_informado([pergunta], fatos, ["Ok"])
    assert turno._pergunta_de_dado_informado(["Em que mês aconteceu o acidente?"], fatos, ["Ok"])


# ------------------------------------------------------------------ 2dead6cb: nunca teve carteira
SEM_CARTEIRA = {**BASE, "vinculo_na_data": "mei_autonomo_ci", "acidente_ano": 2025, "acidente_mes": 4, "auxilio_doenca": "nao"}


def marca(novas, pergunta, fatos=None):
    e = entrada(novas, etapa="periododegraca", historico=[ia(pergunta)])
    return turno._sem_carteira_antes(e, turno.Saida(fatos_depois=dict(fatos or {})))


@pytest.mark.parametrize("fala,pergunta", [
    ("Nunca trabalhou de carteira assinada", turno.PERGUNTA_SAIDA_DO_PERIODO),
    ("ele nunca foi registrado", "Me conta como era o trabalho dele"),
    ("Não", "E antes do acidente, ele já trabalhou de carteira assinada?"),
    ("nunca", turno.PERGUNTA_SAIDA_DO_PERIODO)])
def test_nunca_teve_carteira_dito_por_outra_pessoa(fala, pergunta):
    assert marca([fala], pergunta)


@pytest.mark.parametrize("fala,pergunta", [
    ("Não", "Somando todos os empregos, você já trabalhou de carteira assinada por mais de 10 anos?"),
    ("Não", "Você já trabalhou de carteira assinada e recebeu seguro-desemprego?"),
    ("Não", turno.PERGUNTA_SAIDA_DO_PERIODO), ("Não tenho certeza", "Você já trabalhou de carteira assinada?"),
    ("Não, foi em 2010", "Você já trabalhou de carteira assinada?"), ("Nao faço ideia", "Você já trabalhou de carteira assinada?"),
    ("Não", "Você já tem advogado cuidando desse pedido?"), ("nunca recebi nada do INSS", "Você recebeu auxílio-doença?")])
def test_outro_nao_nao_vira_nunca_teve_carteira(fala, pergunta):
    assert not marca([fala], pergunta)


async def test_nunca_teve_carteira_nao_vai_ao_closer():
    historico = [ia(turno.PERGUNTA_SAIDA_DO_PERIODO)]
    saida, _ = await roda(["Nunca trabalhou de carteira assinada"], PASSA, NEGA, fatos=SEM_CARTEIRA, historico=historico)
    assert "nunca teve carteira assinada" in orienta(saida, "periodo_nao_cobre") and saida.etapa_depois == "desqualificado"
    insiste, _ = await roda(["Nunca trabalhou de carteira assinada"], PASSA, fatos=SEM_CARTEIRA, historico=historico)
    assert insiste.etapa_depois == "closer"                           # a palavra final é da IA


async def test_sem_registro_com_patrao_vai_para_a_equipe_e_nao_para_o_desqualificado():
    fatos = {**SEM_CARTEIRA, "vinculo_na_data": "empregado_sem_registro"}
    saida, _ = await roda(["Nunca trabalhei de carteira assinada"], PASSA, fatos=fatos)
    assert "analise_humana" in orienta(saida, "periodo_nao_cobre") and "nem desqualifique" in orienta(saida, "periodo_nao_cobre")


@pytest.mark.parametrize("extra", [{"vinculo_na_data": "rural", "documentos_rurais": "sim"},
                                   {"vinculo_na_data": "desempregado", "auxilio_doenca": "sim"},
                                   {"vinculo_na_data": "desempregado", "demissao_meses_antes_do_acidente": 5}])
async def test_quem_esta_coberto_continua_indo_ao_closer(extra):
    saida, _ = await roda(["Sim"], PASSA, fatos={**SEM_CARTEIRA, **extra})
    assert saida.etapa_depois == "closer"


# ------------------------------------------------------------------ 45f5c908: a data da saída veio na foto da carteira
FOTO = ("[O lead enviou uma imagem. O que dá para ver:]\nContrato de trabalho na carteira. Data de admissão: 24 de setembro de "
        "2011. Data de saída: 27 de março de 2012.")
MEI_2026 = {**BASE, "vinculo_na_data": "mei_autonomo_ci", "ja_foi_clt": "sim", "acidente_ano": 2026, "acidente_mes": 8,
            "seguro_desemprego": "nao_sabe"}
CONFERE_2012 = "Só pra eu não errar: sua última carteira assinada antes do acidente terminou em março de 2012, é isso?"


async def test_saida_lida_na_foto_e_confirmada_e_so_entao_encerra():
    perguntou = [ia("Quando foi a última vez que você trabalhou de carteira assinada antes do acidente?")]
    saida, _ = await roda([FOTO], PASSA, fatos=MEI_2026, historico=perguntou, extraidos=[
        ("demissao_ano", 2012, "27 de março de 2012"), ("demissao_mes", 3, "27 de março de 2012")])
    assert saida.etapa_depois == "periododegraca" and textos(saida)[-1] == CONFERE_2012
    assert saida.fatos_depois.get("demissao_ano") in (None, "")                 # a foto sozinha não vira fato
    fatos = {**MEI_2026, turno.MARCA_SAIDA_DA_IMAGEM: saida.fatos_depois[turno.MARCA_SAIDA_DA_IMAGEM]}
    depois, _ = await roda(["Sim"], PASSA, NEGA, fatos=fatos, historico=[ia(CONFERE_2012)])
    assert depois.fatos_depois["demissao_ano"] == 2012 and depois.etapa_depois == "desqualificado"
    assert "não coberta pelas datas" in orienta(depois, "periodo_nao_cobre")


async def test_lead_corrige_a_data_da_foto_e_segue():
    fatos = {**MEI_2026, turno.MARCA_SAIDA_DA_IMAGEM: {"demissao_ano": 2012, "demissao_mes": 3}}
    saida, _ = await roda(["Não, saí do último em abril de 2026"], PASSA, fatos=fatos, historico=[ia(CONFERE_2012)], extraidos=[
        ("demissao_ano", 2026, "abril de 2026"), ("demissao_mes", 4, "abril de 2026")])
    assert saida.etapa_depois == "closer"


async def test_data_dita_pelo_lead_tambem_e_conferida_uma_vez():
    saida, _ = await roda(["Pode"], PASSA, fatos=FORA)
    assert "terminou em maio de 2021, é isso?" in orienta(saida, "periodo_nao_cobre")
    assert "periodo_fora_sem_desqualificar" not in travas(saida)      # uma ordem só: conferir, não desqualificar já
    confere = turno._confirmacao_da_saida(FORA)
    duvida, _ = await roda(["não lembro direito"], PASSA, fatos=FORA, historico=[ia(confere)])
    assert "analise_humana" in orienta(duvida, "periodo_nao_cobre")   # sem certeza: equipe


def test_pergunta_do_seguro_nao_e_a_pergunta_da_data():
    def falta(pergunta):
        e = entrada(["Nem me lembro"], etapa="periododegraca", historico=[ia(pergunta)])
        return turno._falta_no_periodo_de_graca(e, turno.Saida(fatos_depois=dict(MEI_2026)))

    assert falta("Depois que você saiu do último emprego de carteira assinada, recebeu seguro-desemprego?") \
        == turno.PERGUNTA_SAIDA_DO_PERIODO
    assert falta("Quando foi a última vez que você trabalhou de carteira assinada antes do acidente?") is None


# ------------------------------------------------------------------ b25aa6e2: o BPC era pago e travou
def _nao(pergunta):
    lidos = resposta_curta.resolver([ia(pergunta)], ["ainda", "não"], {"recebe_beneficio"}, normalizar)
    return [(f.chave, f.valor) for f in lidos]


def test_nao_a_duas_situacoes_do_bpc_nao_grava_nenhum():
    assert not _nao("O BPC do Gustavo chegou a ser pago e depois parou, ou o pedido ainda está aguardando?")
    assert not _nao("O Gustavo já recebia o BPC e parou de receber, ou o pedido ainda está aguardando?")
    for boa in ("Hoje ele recebe algum benefício, como aposentadoria ou pensão?", "O Gustavo já chegou a receber o BPC alguma vez?",
                "Ele já recebeu algum benefício que foi cortado ou suspenso?"):
        assert _nao(boa) == [("recebe_beneficio", "nenhum")], boa


@pytest.mark.parametrize("fatos,vale", [({"pedido_bpc": "cortado"}, True), ({"recebe_beneficio": "beneficio_parado"}, True),
                                        ({"pedido_bpc": "negado"}, False),
                                        ({"pedido_bpc": "em_analise", "recebe_beneficio": "beneficio_parado"}, False)])
def test_bpc_parado_fala_em_voltar_a_receber(fatos, vale):
    linha = turno._linha_do_pedido_bpc(produto("bpc-loas"), turno.Saida(fatos_depois=fatos), "sdr")
    assert linha and ("voltar a receber" in linha) is vale
    assert turno._linha_do_pedido_bpc(produto("bpc-loas"), turno.Saida(fatos_depois={"recebe_beneficio": "nenhum"}), "sdr") is None


def test_guias_do_extrator_citam_o_beneficio_travado():
    for chave in ("recebe_beneficio", "pedido_bpc"):
        assert "travou" in catalogo.GUIA_DA_QUALIFICACAO[chave] and "já recebia = vazio" in catalogo.GUIA_DA_QUALIFICACAO[chave]


# ------------------------------------------------------------------ d07c05fe: dois acidentes, um antigo e um recente
ANTIGO = {"acidente_ano": 1998, "sequela": "sim", "documento_medico": "nao", "vinculo_na_data": "clt", "tem_advogado_no_caso": "nao"}
DEDO = "E outra coisa, o ano passado eu quebrei o dedo do pé."
NEGA_DOC = resposta("Sem documento médico daquela época, não vamos conseguir seguir com esse pedido.", transferir="desqualificado")


async def test_acidente_recente_em_aberto_segura_a_desqualificacao_uma_vez():
    saida, modelo = await roda([DEDO], NEGA_DOC, etapa="closer", fatos=ANTIGO)
    assert turno.PERGUNTA_OUTRO_ACIDENTE in orienta(saida, "outro_acidente_em_aberto")
    assert saida.etapa_depois == "closer" and textos(saida) == [turno.PERGUNTA_OUTRO_ACIDENTE]
    assert "outro acidente, mais recente" in conteudos(modelo)[0]
    fatos = {**ANTIGO, catalogo.MARCA_OUTRO_ACIDENTE: "perguntado"}
    historico = [lead(DEDO), ia(turno.PERGUNTA_OUTRO_ACIDENTE)]
    nao, _ = await roda(["Não"], NEGA_DOC, etapa="closer", fatos=fatos, historico=historico)
    assert nao.fatos_depois[catalogo.MARCA_OUTRO_ACIDENTE] == "fechado"
    sim, _ = await roda(["Sim, registrado, e ainda dói"], resposta("Entendi. Em que mês foi?"), etapa="closer", fatos=fatos,
                        historico=historico)
    assert sim.fatos_depois[catalogo.MARCA_OUTRO_ACIDENTE] == "segue" and sim.etapa_depois == "closer"
    assert catalogo.motivo_de_desqualificar(produto().config, sim.fatos_depois) is None


@pytest.mark.parametrize("fala,vale", [
    (DEDO, True), ("Esse ano eu caí da escada no serviço", True), ("Faz uns 3 meses que sofri outro acidente", True),
    ("Caí em 1998 e ano passado piorou", False), ("Em 1998 eu caí. O ano passado fiz exame", False),
    ("Meu filho quebrou o braço o ano passado", False), ("ano passado eu quase caí", False),
    ("me machuquei faz 28 anos e esse ano piorou", False), ("o ano passado meu advogado sumiu", False)])
def test_o_que_conta_como_outro_acidente(fala, vale):
    assert bool(turno._conta_outro_acidente([fala], 2006)) is vale


def test_acidente_antigo_sem_documento_so_desqualifica_com_a_opcao_do_escritorio():
    for estado in ("aberto", "fechado", None):                        # dono, 20/12: nem em acidente de 20+ anos
        assert not catalogo.sem_documento_desqualifica({}, {**ANTIGO, catalogo.MARCA_OUTRO_ACIDENTE: estado})
    assert catalogo.sem_documento_desqualifica({"desqualifica_sem_documento_medico": True},
                                               {**ANTIGO, catalogo.MARCA_OUTRO_ACIDENTE: "aberto"})


# ------------------------------------------------------------------ 38364377: carteira assinada na data
NEGA = resposta("Pelas datas, você não estava coberta pelo INSS quando o acidente aconteceu.", transferir="desqualificado")


@pytest.mark.parametrize("extra", [{"vinculo_na_data": "clt", "demissao_ano": 1980},
                                   {"auxilio_doenca": "sim", "demissao_ano": 1980}])
async def test_data_velha_nao_vence_a_carteira_nem_o_auxilio_doenca(extra):
    fatos = {**BASE, "acidente_ano": 2013, "acidente_mes": 3, **extra}
    saida, _ = await roda(["Sim"], NEGA, fatos=fatos)
    assert saida.etapa_depois == "periododegraca" and textos(saida) == [turno.PERGUNTA_REGISTRO_NO_DIA]


async def test_registro_confirmado_e_a_ia_insiste_vai_para_a_equipe():
    fatos = {**BASE, "acidente_ano": 2013, "vinculo_na_data": "clt"}
    saida, _ = await roda(["Sim"], NEGA, fatos=fatos, historico=[ia(turno.PERGUNTA_REGISTRO_NO_DIA)])
    assert saida.motivo_estado == "sinal:analise_humana" and "coberta" not in " ".join(textos(saida))


def test_mei_com_auxilio_doenca_continua_na_conta_das_datas():
    e = entrada(["Sim"], etapa="periododegraca")
    assert turno._periodo_sem_conta(e, produto(), turno.Saida(fatos_depois={**FORA, "auxilio_doenca": "sim"}), None) is None


COMO_NAO = "Como não? Eu estava trabalhando de carteira assinada"
CLT_NOVO = [("vinculo_na_data", "clt", "Eu estava trabalhando de carteira assinada")]
DESCULPA = resposta("Entendo. Desculpe pela confusão: pelo que você contou, estava trabalhando de carteira assinada.")


async def test_desqualificado_que_corrige_o_vinculo_e_orientado_a_voltar():
    fatos = {**BASE, "acidente_ano": 2013, "acidente_mes": 3, "auxilio_doenca": "sim"}
    historico = [ia("Posso te explicar como funciona o Auxílio-Acidente?"), lead("Sim"), ia(TROCAS["desqualificado"])]
    volta = resposta("Você tem razão. Posso te explicar como funciona o Auxílio-Acidente?", transferir="sdr")
    for ficha, proxima in ((fatos, "Posso te explicar como funciona o Auxílio-Acidente?"),
                           ({k: v for k, v in fatos.items() if k != "tem_advogado_no_caso"}, "advogado")):
        saida, _ = await roda([COMO_NAO], DESCULPA, volta, etapa="desqualificado", fatos=ficha, historico=historico,
                              extraidos=CLT_NOVO)
        assert "transferir_para sdr" in orienta(saida, "motivo_corrigido") and proxima in orienta(saida, "motivo_corrigido")
        assert saida.etapa_depois == "sdr"
    fica, _ = await roda([COMO_NAO], DESCULPA, etapa="desqualificado", fatos=fatos, historico=historico, extraidos=CLT_NOVO)
    assert fica.etapa_depois == "desqualificado" and fica.estado_lead != "encerrado"    # a IA decidiu; não cala o lead


async def test_desqualificado_com_outro_motivo_na_ficha_nao_volta():
    for motivo in ({"aposentado": "sim"}, {turno.MARCA_VOLTOU_AO_SDR: True}):
        fatos = {**BASE, "acidente_ano": 2013, **motivo}
        saida, _ = await roda([COMO_NAO], DESCULPA, etapa="desqualificado", fatos=fatos,
                              historico=[ia(TROCAS["desqualificado"])], extraidos=CLT_NOVO)
        assert saida.etapa_depois == "desqualificado" and "motivo_corrigido" not in travas(saida), motivo


async def test_volta_recusada_sem_motivo_na_ficha_vai_para_a_equipe():
    volta = resposta("Entendi. Vamos seguir com a sua qualificação.", transferir="sdr")
    fatos = {**BASE, "acidente_ano": 2013, "vinculo_na_data": "clt"}
    historico = [ia(TROCAS["desqualificado"])]
    saida, _ = await roda(["Deixa pra lá obrigada"], volta, etapa="desqualificado", fatos=fatos, historico=historico)
    assert saida.motivo_estado == "sinal:analise_humana"
    com_motivo, _ = await roda(["ok"], volta, etapa="desqualificado", fatos={**fatos, "aposentado": "sim"}, historico=historico)
    assert com_motivo.motivo_estado != "sinal:analise_humana"


# ------------------------------------------------------------------ ad78a00e: anúncio do período de graça que não existe
ANUNCIA = resposta(TROCAS["periododegraca"], transferir="periododegraca")
CLT = {**BASE, "vinculo_na_data": "clt", "acidente_ano": 2025, "acidente_mes": 4, "auxilio_doenca": "nao", "nome": "Ester"}
CONVITE = [ia(TROCAS["closer"]), ia("Posso te explicar como funciona o Auxílio Acidente?"), lead("Pode sim"),
           ia(TROCAS["periododegraca"])]


async def test_ida_ao_periodo_de_graca_com_clt_e_orientada_uma_vez():
    """Dono, 20/12: é conselho. A IA recebe a próxima pergunta; se insistir, a passagem é dela."""
    saida, _ = await roda(["Sim, tudo bem"], ANUNCIA, PASSA, etapa="sdr", fatos=CLT, historico=CONVITE)
    assert "Não passe para ele" in orienta(saida, "periodo_de_graca_com_clt") and saida.etapa_depois == "closer"
    assert TROCAS["periododegraca"] not in " ".join(textos(saida))
    sem_advogado = {k: v for k, v in CLT.items() if k != "tem_advogado_no_caso"}
    saida, _ = await roda(["Sim, tudo bem"], ANUNCIA, etapa="sdr", fatos=sem_advogado, historico=CONVITE)
    assert "advogado cuidando" in orienta(saida, "periodo_de_graca_com_clt") and saida.etapa_depois == "periododegraca"
    saida, _ = await roda(["ainda dói muito"], ANUNCIA, etapa="sdr", fatos=CLT, historico=[ia("Ficou com alguma limitação?")])
    assert "Posso te explicar como funciona o Auxílio-Acidente?" in orienta(saida, "periodo_de_graca_com_clt")


async def test_ida_ao_periodo_de_graca_de_quem_precisa_continua_com_a_frase():
    fatos = {**CLT, "vinculo_na_data": "desempregado"}
    saida, _ = await roda(["Não"], ANUNCIA, etapa="sdr", fatos=fatos, historico=[ia("Estava de carteira assinada na época?")])
    assert saida.etapa_depois == "periododegraca" and TROCAS["periododegraca"] in " ".join(textos(saida))


# ------------------------------------------------------------------ 2ª volta: o que o revisor provou (só exclui o confirmado)
COBERTO = {**BASE, "vinculo_na_data": "desempregado", "demissao_ano": 2025, "demissao_mes": 1, "acidente_ano": 2025,
           "acidente_mes": 4, "auxilio_doenca": "nao", "contribuiu_por_conta_propria": "nao"}
FORA_2012 = {**MEI_2026, "demissao_ano": 2012, "demissao_mes": 3}


@pytest.mark.parametrize("fala,pergunta", [
    ("Saí em janeiro de 2025, depois nunca trabalhei de carteira assinada", turno.PERGUNTA_SAIDA_DO_PERIODO),
    ("minha esposa nunca trabalhou de carteira assinada, eu que sustento", turno.PERGUNTA_SAIDA_DO_PERIODO),
    ("Não", "Depois dessa saída, você chegou a trabalhar de carteira assinada em outro lugar?"),
    ("Não", "E depois disso, você já trabalhou de carteira assinada em outro emprego?")])
async def test_coberto_pelas_datas_vai_ao_closer_mesmo_com_um_nunca(fala, pergunta):
    for marcas in ({}, {turno.MARCA_SEM_CARTEIRA_ANTES: True, turno.MARCA_NUNCA_TEVE_CARTEIRA: True}):
        saida, _ = await roda([fala], PASSA, fatos={**COBERTO, **marcas}, historico=[ia(pergunta)])
        assert saida.etapa_depois == "closer", fala
        assert not saida.fatos_depois.get(turno.MARCA_SEM_CARTEIRA_ANTES)
    assert not marca([fala], pergunta)                          # nem quando o extrator não gravou a data


def test_depois_da_saida_nao_grava_vinculo_nem_ja_foi_clt():
    for resp in ("Não", "Sim"):
        for pergunta in ("E depois disso, você já trabalhou de carteira assinada em outro emprego?",
                         "Depois dessa saída, você chegou a trabalhar de carteira assinada em outro lugar?"):
            assert not resposta_curta.resolver([ia(pergunta)], [resp], {"ja_foi_clt", "vinculo_na_data"}, normalizar)
    lidos = resposta_curta.resolver([ia(turno.PERGUNTA_SE_TEVE_CARTEIRA)], ["Não"], {"ja_foi_clt", "vinculo_na_data"}, normalizar)
    assert [(f.chave, f.valor) for f in lidos] == [("ja_foi_clt", "nao")]


@pytest.mark.parametrize("fala", ["não tenho a carteira aqui comigo agora", "Não tenho a carteira de trabalho mais, perdi",
                                  "não lembro, não tenho minha carteira aqui"])
async def test_carteira_documento_nao_e_falta_de_vinculo(fala):
    assert not marca([fala], turno.PERGUNTA_SAIDA_DO_PERIODO)
    saida, _ = await roda([fala], PASSA, fatos=SEM_CARTEIRA, historico=[ia(turno.PERGUNTA_SAIDA_DO_PERIODO)])
    assert saida.etapa_depois != "desqualificado"


async def test_nao_tinha_carteira_e_conferido_uma_vez_antes_de_encerrar():
    historico = [ia(turno.PERGUNTA_SAIDA_DO_PERIODO)]
    saida, _ = await roda(["não tinha registro nenhum"], PASSA, fatos=SEM_CARTEIRA, historico=historico)
    assert turno.PERGUNTA_SE_TEVE_CARTEIRA in orienta(saida, "periodo_nao_cobre")
    fatos = {**SEM_CARTEIRA, turno.MARCA_SEM_CARTEIRA_ANTES: True}
    historico = historico + [lead("não tinha registro nenhum"), ia(turno.PERGUNTA_SE_TEVE_CARTEIRA)]
    nao, _ = await roda(["Não"], PASSA, fatos=fatos, historico=historico)
    assert "nunca teve carteira assinada" in orienta(nao, "periodo_nao_cobre")
    sim, _ = await roda(["Sim"], PASSA, fatos=fatos, historico=historico)
    assert sim.etapa_depois != "desqualificado" and not sim.fatos_depois.get(turno.MARCA_SEM_CARTEIRA_ANTES)
    duvida, _ = await roda(["não lembro"], PASSA, fatos=fatos, historico=historico)
    assert "analise_humana" in orienta(duvida, "periodo_nao_cobre")


@pytest.mark.parametrize("fala,pergunta", [
    ("Nunca trabalhei registrado", turno.PERGUNTA_SAIDA_DO_PERIODO),
    ("não tinha registro nenhum", "Você já trabalhou de carteira assinada?"),
    ("Nunca, só fiz bico", turno.PERGUNTA_SAIDA_DO_PERIODO), ("Não, nunca trabalhei", turno.PERGUNTA_SAIDA_DO_PERIODO),
    ("ele nunca teve registro", turno.PERGUNTA_SAIDA_DO_PERIODO),
    ("meu filho nunca trabalhou de carteira", "E o seu filho, já trabalhou de carteira assinada?")])
async def test_outras_formas_de_nunca_teve_carteira(fala, pergunta):
    assert marca([fala], pergunta)
    saida, _ = await roda([fala], PASSA, fatos=SEM_CARTEIRA, historico=[ia(pergunta)])
    assert "nunca teve carteira assinada" in orienta(saida, "periodo_nao_cobre")


@pytest.mark.parametrize("fala", ["nunca trabalhei sem carteira", "Nunca mais trabalhei registrado", "nunca parei de trabalhar",
                                  "nunca, só na firma em 2010", "nunca tive registro de ocorrência"])
def test_nunca_que_nao_e_falta_de_carteira(fala):
    assert not marca([fala], turno.PERGUNTA_SAIDA_DO_PERIODO)


@pytest.mark.parametrize("fala", [
    "Foi bem depois disso", "foi depois", "Foi outra, essa aí é antiga", "isso foi a primeira, teve outra depois",
    "certo, depois trabalhei em outra firma registrado", "ok vou conferir", "Não", "Não, teve outra depois", "isso foi em agosto"])
async def test_data_negada_pergunta_a_certa_e_nao_encerra(fala):
    for etapa_da_ia in (PASSA, NEGA, resposta("Vamos lá.")):
        saida, _ = await roda([fala], etapa_da_ia, fatos=FORA_2012, historico=[ia(CONFERE_2012)])
        assert saida.etapa_depois == "periododegraca" and textos(saida)[-1] == turno.PERGUNTA_DA_DATA_CERTA, fala


async def test_data_negada_deixa_passar_a_pergunta_da_ia_e_so_uma_vez():
    pergunta = "Em que mês e ano você saiu então do último emprego de carteira?"
    saida, _ = await roda(["Não"], resposta(pergunta), fatos=FORA_2012, historico=[ia(CONFERE_2012)])
    assert "periodo_fora_sem_desqualificar" not in travas(saida) and pergunta in textos(saida)
    historico = [ia(CONFERE_2012), lead("Não"), ia(pergunta)]
    sem_data, _ = await roda(["faz tempo"], PASSA, fatos=FORA_2012, historico=historico)
    assert "analise_humana" in orienta(sem_data, "periodo_nao_cobre")
    nova, _ = await roda(["abril de 2026"], PASSA, fatos=FORA_2012, historico=historico, extraidos=[
        ("demissao_ano", 2026, "abril de 2026"), ("demissao_mes", 4, "abril de 2026")])
    assert nova.etapa_depois == "closer"


@pytest.mark.parametrize("fala", ["Sim", "É", "tá certo", "confirmo", "verdade", "com certeza", "Isso mesmo", "foi", "foi sim",
                                  "Sim, foi em março de 2012"])
async def test_sim_a_data_e_orientado_a_encerrar_sem_passar_pela_equipe(fala):
    saida, _ = await roda([fala], PASSA, NEGA, fatos=FORA_2012, historico=[ia(CONFERE_2012)])
    assert "não coberta pelas datas" in orienta(saida, "periodo_nao_cobre") and saida.etapa_depois == "desqualificado", fala


async def test_contribuicao_e_perguntada_antes_de_encerrar():
    fatos = {**BASE, "vinculo_na_data": "desempregado", "demissao_ano": 2018, "demissao_mes": 3, "acidente_ano": 2022,
             "acidente_mes": 5, "seguro_desemprego": "nao", "auxilio_doenca": "nao"}
    confere = turno._confirmacao_da_saida(fatos)
    vinculo = [ia("Na época, você era registrado ou trabalhava por conta própria?"), lead("estava parado"), ia(confere)]
    saida, _ = await roda(["Sim"], PASSA, fatos=fatos, historico=vinculo)
    assert turno.PERGUNTA_DA_CONTRIBUICAO in orienta(saida, "periodo_nao_cobre")
    vazia, _ = await roda(["Sim"], resposta("Vamos lá."), fatos=fatos, historico=vinculo)
    assert textos(vazia)[-1] == turno.PERGUNTA_DA_CONTRIBUICAO        # resposta vazia: o motor completa
    pagou, _ = await roda(["Sim, aí paguei o INSS por fora"], PASSA, fatos=fatos, historico=vinculo)
    assert "analise_humana" in orienta(pagou, "periodo_nao_cobre")
    nao, _ = await roda(["Não"], PASSA, fatos=fatos, historico=vinculo + [lead("Sim"), ia(turno.PERGUNTA_DA_CONTRIBUICAO)])
    assert "não coberta pelas datas" in orienta(nao, "periodo_nao_cobre")


@pytest.mark.parametrize("fala", ["trabalhava numa oficina mecânica para o dono de lá, nunca fui registrado",
                                  "Nunca trabalhei de carteira assinada, era ajudante de pedreiro numa construtora"])
async def test_sem_saber_o_vinculo_pergunta_em_vez_de_encerrar(fala):
    fatos = {k: v for k, v in SEM_CARTEIRA.items() if k != "vinculo_na_data"}
    saida, _ = await roda([fala], PASSA, fatos=fatos, historico=[ia(turno.PERGUNTA_SAIDA_DO_PERIODO)])
    assert turno.PERGUNTA_DO_TRABALHO_NA_EPOCA in orienta(saida, "periodo_nao_cobre")
    fatos = {**fatos, turno.MARCA_SEM_CARTEIRA_ANTES: True, turno.MARCA_NUNCA_TEVE_CARTEIRA: True}
    depois, _ = await roda(["para uma empresa"], PASSA, fatos=fatos, historico=[ia(turno.PERGUNTA_DO_TRABALHO_NA_EPOCA)])
    assert "analise_humana" in orienta(depois, "periodo_nao_cobre")


def test_saida_da_foto_posterior_ao_acidente_nao_e_confirmada():
    foto = {"demissao_ano": 2020, "demissao_mes": 2}
    e = entrada(["Ok"], etapa="periododegraca")
    for ano, vem in ((2015, turno.PERGUNTA_SAIDA_DO_PERIODO), (2023, turno._confirmacao_da_saida(foto))):
        s = turno.Saida(fatos_depois={**BASE, "vinculo_na_data": "desempregado", "acidente_ano": ano, turno.MARCA_SAIDA_DA_IMAGEM: foto})
        assert turno._falta_no_periodo_de_graca(e, s) == vem


@pytest.mark.parametrize("fala,vale", [
    ("em 2025 eu quebrei o braço também", True), ("há 2 anos eu quebrei o pé de novo", True),
    ("ano passado eu cai da moto", True), ("esse mês cai meu pagamento", False), ("esse mês cai no dia 5", False),
    ("esse mês cai na conta", False), ("ano passado não caí", False), ("há 28 anos eu quebrei o pé", False),
    ("em 1998 eu quebrei o braço", False)])
def test_acidente_recente_com_ano_escrito_e_o_cai_do_dinheiro(fala, vale):
    assert bool(turno._conta_outro_acidente([fala], 2006)) is vale
