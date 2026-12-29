"""Produto Auxílio-Acidente Burnout (dono, 22/12/2026): variação do Auxílio-Acidente para quem adoeceu pelo trabalho. O motor é
o da família; muda a língua das perguntas prontas e o que conta como ligação com o trabalho. O acidente comum segue igual."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.cerebro import burnout, catalogo, entrada_do_lead, resposta_curta, turno
from app.cerebro.extrator import normalizar
from app.followup import estrategia
from app.modelo import ModeloFalso
from tests.test_followup_estrategia import AA, plano
from tests.test_qualifica_14_12 import entrada, extrai, produto, resposta, textos, tipos

CFG = {"catalogo": {"slug": "auxilio-acidente-burnout-v2"}}
BURNOUT = SimpleNamespace(config=CFG)
COMUM = SimpleNamespace(config={"catalogo": {"slug": "auxilio-acidente-v2"}})
CAUSA = "Esse esgotamento veio do seu trabalho, ou o trabalho fez piorar?"


def _ia(t):
    return {"autor": "ia", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _entrada(novas, historico=(), produto=BURNOUT, **fatos):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas), historico=list(historico),
                         fatos=fatos, produto=produto)


def test_e_da_familia_do_auxilio_acidente():
    assert catalogo.familia_do_produto(CFG) == "auxilio_acidente"
    assert burnout.e_burnout(CFG) and not burnout.e_burnout(COMUM.config) and not burnout.e_burnout(None)
    assert catalogo.motivos_de_desqualificar(CFG) == catalogo.motivos_de_desqualificar(COMUM.config)


@pytest.mark.parametrize("fala, adoeceu", [
    ("tive burnout no banco", True), ("to com burn out", True), ("esgotamento por causa das metas", True),
    ("depressão e ansiedade", True), ("oi, quero saber mais", True), ("março de 2023", True),
    ("não sofri acidente", True), ("fui assaltado no ônibus e fiquei com pânico", True),
    ("sofri um acidente de moto", False), ("hérnia de disco, carregava muito peso na obra", False),
    ("tendinite de tanto digitar", False), ("burnout e hérnia de disco", True), ("caí da escada na obra", False), ("cortei o dedo na máquina", False),
    ("bati de carro e depois tive depressão", True)])
def test_caminho_do_lead(fala, adoeceu):
    assert turno._caminho_do_burnout(_entrada([fala])) is adoeceu


def test_no_auxilio_comum_nada_muda():
    e = _entrada(["tive burnout"], [_ia("Quando isso começou?")], produto=COMUM)
    assert not turno._caminho_do_burnout(e)
    assert not turno._burnout_ligado_ao_trabalho(_entrada(["muita cobrança e metas"], produto=COMUM))


# ------------------------------------------------------------------------------------------ a língua das perguntas prontas
@pytest.mark.parametrize("texto", [
    turno.PERGUNTA_DOCUMENTO_MEDICO, turno.PERGUNTA_SAIDA_DO_PERIODO, turno.PERGUNTA_MES_DO_ACIDENTE.format(ano=2022),
    turno.PERGUNTA_DO_TRABALHO_NA_EPOCA, turno.PERGUNTA_SE_TEVE_CARTEIRA, turno.PERGUNTA_DA_DATA_CERTA,
    turno.PERGUNTA_DATA_DO_RECENTE, turno.PERGUNTA_REGISTRO_NO_DIA, turno.PERGUNTA_DA_CAUSA, turno.PERGUNTA_ANO_DO_ACIDENTE,
    *(t for _, t in turno._PROXIMAS_DO_SDR["auxilio_acidente"])])
def test_pergunta_do_motor_sai_sem_acidente_e_volta_igual(texto):
    ida = burnout.para_o_lead(texto)
    assert "acidente" not in ida.lower(), ida
    assert burnout.para_o_motor(ida) == texto


def test_nome_do_beneficio_nao_muda():
    for t in ("Posso te explicar como funciona o Auxílio-Acidente?", "Maravilha! Nós podemos te ajudar no seu caso."):
        assert burnout.para_o_lead(t) == t


def test_historico_vai_traduzido_e_a_ia_le_o_original():
    e = _entrada(["2022"], [_ia("Em que mês e ano isso começou?"), _lead("quando isso começou eu chorava")])
    m = burnout.entrada_para_o_motor(e)
    assert m.historico[0]["texto"] == "Em que mês e ano aconteceu o acidente?"
    assert m.historico[1]["texto"] == "quando isso começou eu chorava"          # a fala do lead nunca muda
    assert m.conversa_inteira[0]["texto"] == "Em que mês e ano isso começou?"
    assert e.historico[0]["texto"] == "Em que mês e ano isso começou?"


def test_a_pergunta_da_abertura_conta_como_data_ja_perguntada():
    abertura = "Quando esse esgotamento começou a atrapalhar o seu trabalho? Pode ser o mês e o ano aproximados."
    m = burnout.entrada_para_o_motor(_entrada(["oi"], [_ia(abertura)]))
    assert turno._ASSUNTO_DA_RESERVA["acidente_ano"].search(turno.normalizar_texto(m.historico[0]["texto"]))


@pytest.mark.parametrize("pergunta, fala, fato, valor", [
    ("E hoje, ficou alguma dificuldade ou limitação, mesmo que leve? Por exemplo: se concentrar, dormir, aguentar cobrança ou só "
     "de pensar no trabalho já passar mal.", "sim", "sequela", "sim"),
    ("Quando isso começou, você trabalhava de carteira assinada?", "sim", "vinculo_na_data", "clt"),
    ("Você chegou a ficar afastado recebendo auxílio-doença do INSS por causa disso?", "não", "auxilio_doenca", "nao")])
def test_resposta_curta_as_perguntas_do_roteiro(pergunta, fala, fato, valor):
    m = burnout.entrada_para_o_motor(_entrada([fala], [_ia(pergunta)]))
    achados = resposta_curta.resolver(m.historico, m.novas, catalogo.FATOS_DA_FAMILIA["auxilio_acidente"], normalizar)
    assert [(r.chave, r.valor) for r in achados] == [(fato, valor)]


# --------------------------------------------------------------------------------------------------- ligação com o trabalho
@pytest.mark.parametrize("fala", [
    "não, foi tudo junto", "o trabalho piorou bastante", "Sim", "era muita cobrança e meta", "meu chefe me humilhava",
    "não foi só o trabalho, mas ele piorou", "plantão atrás de plantão"])
def test_confirma_a_causa(fala):
    e = _entrada([fala], [_lead("tive burnout"), _ia(CAUSA)])
    assert turno._confirmou_a_causa(e) and not turno._causa_nao_confirmada(e), fala


@pytest.mark.parametrize("fala", ["não", "não, foi por causa do luto", "não foi do trabalho", "não teve nada a ver com o serviço",
                                  "não, o trabalho não influenciou"])
def test_sem_ligacao_com_o_trabalho_segura(fala):
    e = _entrada([fala], [_lead("tenho depressão"), _ia(CAUSA)])
    assert not turno._confirmou_a_causa(e) and turno._causa_nao_confirmada(e), fala


def test_ligacao_contada_antes_vale():
    e = _entrada(["não sei"], [_lead("tive burnout, era muita meta no banco"), _ia(CAUSA)])
    assert not turno._causa_nao_confirmada(e)


@pytest.mark.parametrize("fala, liga", [
    ("tenho pressão alta", False), ("muita pressão no trabalho", True), ("sofri assédio", True), ("trabalhava demais", True),
    ("não veio do trabalho", False), ("não aguentava mais a cobrança", True), ("me separei", False),
    ("depressão depois que meu pai morreu, não consigo ir na empresa", False), ("estresse no trabalho", True)])
def test_o_que_liga_ao_trabalho(fala, liga):
    assert burnout.ligou_ao_trabalho([turno.normalizar_texto(fala)]) is liga


def test_doenca_do_coracao_continua_fora_e_burnout_nao():
    assert not turno._doenca_sem_acidente(_entrada(["tive burnout e depois um infarto"]))
    assert turno._doenca_sem_acidente(_entrada(["tive um infarto"])) == turno._doenca_sem_acidente(
        _entrada(["tive um infarto"], produto=COMUM))


# ------------------------------------------------------------------------------------------------------ prompt e extrator
def test_regra_so_entra_no_produto_burnout():
    com = catalogo.regras_do_motor("sdr", {}, [], familia="auxilio_acidente", e_burnout=True)
    sem = catalogo.regras_do_motor("sdr", {}, [], familia="auxilio_acidente")
    assert burnout.REGRA in com and burnout.REGRA not in sem
    assert "Maravilha" not in burnout.REGRA


def test_anuncio_de_burnout_e_texto_pronto():
    padroes = catalogo.mensagens_do_anuncio(CFG, "auxilio_acidente")
    fala = turno.normalizar_texto("Olá! Tenho burnout e quero saber se tenho direito ao auxílio-acidente")
    assert any(p.search(fala) or p.search("ola! tenho burnout e quero saber se tenho direito ao auxilio-acidente") for p in padroes)
    assert not any(p.search("ola! tenho burnout e quero saber se tenho direito, trabalhei no banco ate 2022") for p in padroes)
    assert dict(entrada_do_lead._TEMAS)["auxilio_acidente"].search("especialista em burnout")


# ------------------------------------------------------------------------------------------------------- turno do início ao fim
SLUG = "auxilio-acidente-burnout-v2"
PASSA = resposta("Maravilha! Nós podemos te ajudar no seu caso.", "Posso te explicar como funciona o Auxílio-Acidente?", transferir="closer")
COMPLETO = {"acidente_ano": 2024, "sequela": "sim", "documento_medico": "nao", "vinculo_na_data": "clt", "tem_advogado_no_caso": "nao"}
SEM_SEQUELA = {c: v for c, v in COMPLETO.items() if c != "sequela"}
CONVERSA = [_lead("tive burnout no banco, muita meta"), _ia("Quando esse esgotamento começou a atrapalhar o seu trabalho?"), _lead("2024"),
            _ia("Você já tem advogado cuidando desse pedido?")]


async def _roda(novas, etapa="sdr", fatos=None, historico=None, respostas=(PASSA, PASSA), slug=SLUG, extraidos=()):
    modelo = ModeloFalso({"extrator": extrai(*extraidos), "etapa": list(respostas)})
    saida = await turno.processar(modelo, entrada(novas, etapa=etapa, fatos=fatos, historico=historico, prod=produto(slug)))
    return saida, modelo


async def test_burnout_sem_laudo_qualifica():
    saida, _ = await _roda(["não"], fatos=COMPLETO, historico=CONVERSA)
    assert saida.etapa_depois == "closer", tipos(saida)


async def test_falta_a_dificuldade_a_pergunta_sai_na_lingua_do_burnout():
    pergunta = resposta(turno.PERGUNTAS_ANTES_DO_CLOSER_AA["sequela"])      # o motor segura a passagem e a IA copia a pergunta dele
    saida, modelo = await _roda(["não"], fatos=SEM_SEQUELA, historico=CONVERSA, respostas=(PASSA, pergunta))
    assert len([p for p in modelo.pedidos if p["papel"] == "etapa"]) == 2
    junto = " ".join(textos(saida))
    assert saida.etapa_depois in (None, "", "sdr")
    assert "se concentrar" in junto and "acidente deixou" not in junto


async def test_acidente_comum_no_produto_burnout_fala_de_acidente():
    conversa = [_lead("sofri um acidente de moto"), _ia("Em que ano?"), _lead("2024"), _ia("Você já tem advogado cuidando desse pedido?")]
    pergunta = resposta(turno.PERGUNTAS_ANTES_DO_CLOSER_AA["sequela"])
    saida, _ = await _roda(["não"], fatos=SEM_SEQUELA, historico=conversa, respostas=(PASSA, pergunta))
    assert "O acidente deixou alguma sequela" in " ".join(textos(saida))
    saida, _ = await _roda(["não"], fatos=COMPLETO, historico=conversa)
    assert saida.etapa_depois == "closer", tipos(saida)


async def test_nao_sofri_acidente_nao_e_engano():
    pergunta = resposta("Quando isso começou?")
    saida, _ = await _roda(["não sofri acidente, foi esgotamento"], historico=[_lead("oi"), _ia("Quando esse esgotamento começou?")],
                           respostas=(pergunta, pergunta))
    assert saida.situacao == "respondido" and saida.estado_lead != "encerrado", tipos(saida)


async def test_sem_ligacao_com_o_trabalho_nao_passa():
    saida, _ = await _roda(["não, foi depois que perdi minha mãe"], fatos=COMPLETO,
                           historico=[_lead("tenho depressão"), _ia(CAUSA)])
    assert saida.etapa_depois != "closer", tipos(saida)


async def test_trabalho_so_piorou_passa():
    saida, _ = await _roda(["um pouco de cada, o trabalho piorou"], fatos=COMPLETO,
                           historico=[*CONVERSA, _lead("não"), _lead("tenho depressão"), _ia(CAUSA)])
    assert saida.etapa_depois == "closer", tipos(saida)


async def test_a_regra_e_a_conversa_original_chegam_a_ia():
    r = resposta("E em que você trabalhava nessa época?")
    _, modelo = await _roda(["2024"], historico=[_lead("tive burnout"), _ia("Quando isso começou?")], respostas=(r, r))
    pedido = next(p for p in modelo.pedidos if p["papel"] == "etapa")
    assert "Burnout e adoecimento pelo trabalho" in pedido["sistema"]
    assert "Quando isso começou?" in pedido["conteudo"]
    assert "esgotamento começou" in next(p for p in modelo.pedidos if p["papel"] == "extrator")["sistema"]


# ----------------------------------------------------------------------------------------------------------------- follow-up
def test_followup_nao_fala_de_acidente_ao_lead_de_burnout():
    lead = {**AA, "config_agente": CFG, "fatos_ditos": {"auxilio_doenca": "sim", "acidente_ano": "2024"}}
    fatos = plano(lead, (1, 24), [_lead("tive burnout no trabalho"), _ia("Ficou alguma dificuldade?")]).fatos
    assert fatos[estrategia.ADOECEU] == "sim"
    for grupo in ("ganho", "urgencia", "mito"):
        for texto, condicao in estrategia.FATOS["auxilio_acidente"].get(grupo, []):
            if condicao is None or condicao(fatos):
                assert "por causa do acidente" not in texto and "acidente não precisa" not in texto, texto
    comum = plano(lead, (1, 24), [_lead("caí de moto"), _ia("Ficou alguma sequela?")]).fatos
    assert estrategia.ADOECEU not in comum


# ------------------------------------------------------------------ conversas reais do cliente no n8n (29/12, anonimizadas)
@pytest.mark.parametrize("fala", ["tive bornout", "bournalt", "é bunaolt", "barnalte", "burntou", "bournaut", "burnaut", "só estress do trabalho",
                                  "chorava o dia todo escondida", "névoa mental"])
def test_grafias_reais_de_burnout(fala):
    assert burnout.ADOECIMENTO.search(turno.normalizar_texto(fala))


@pytest.mark.parametrize("fala", [
    "pressão demais, tínhamos uma gerente muito ruim", "ficou me remanejando e tirando minha autoridade", "agravado por estresse laboral",
    "questão do trabalho", "passei mal 3 vezes no trabalho", "não tinha folga, férias nem hora de almoço", "assédios constantes",
    "o perito da justiça do trabalho deu concausa", "retaliações constantes", "ambiente tóxico, muita pressão, cobranças"])
def test_causas_reais_ligam_ao_trabalho(fala):
    assert burnout.ligou_ao_trabalho(turno._oracoes(fala))


@pytest.mark.parametrize("fala, risco", [
    ("eu quase fiz besteira, foi um caos", True), ("eu queria sumir", True), ("já pensei em acabar com tudo", True),
    ("não vejo mais sentido na vida", True), ("tentei suicídio ano passado", True), ("nunca pensei em fazer besteira", False),
    ("fiz besteira de pedir demissão", False), ("quero sair do banco", False), ("não aguento mais o trabalho", False)])
def test_risco_a_vida_no_burnout(fala, risco):
    assert turno._risco_do_lead(_entrada([fala])) is risco
    if risco and "suic" not in fala:
        assert not turno._risco_do_lead(_entrada([fala], produto=COMUM))      # nos outros produtos nada muda


async def test_quase_fiz_besteira_para_a_venda_e_manda_o_cvv():
    r = resposta("Sinto muito que você tenha passado por isso.", "E hoje, ficou alguma dificuldade?")
    saida, _ = await _roda(["eu quase fiz besteira, foi um caos"], historico=CONVERSA[:3], respostas=(r, r))
    junto = " ".join(textos(saida))
    assert "188" in junto and "?" not in junto and "risco_a_vida" in tipos(saida)


ADV = _ia("Você já tem advogado cuidando desse pedido de auxílio-acidente?")


@pytest.mark.parametrize("fala, passa", [
    ("a empresa já está na justiça, está com outro advogado", True), ("tenho advogado trabalhista contra o banco", True),
    ("sim, mas é do processo contra a empresa", True), ("tenho advogado, ele cuida do trabalhista e do auxílio também", False),
    ("sim, tenho advogado do auxílio-acidente", False)])
async def test_advogado_contra_a_empresa_nao_e_o_deste_pedido(fala, passa):
    fatos = {c: v for c, v in COMPLETO.items() if c != "tem_advogado_no_caso"}
    destino = PASSA if passa else resposta("Obrigada por me contar.", transferir="desqualificado")
    saida, _ = await _roda([fala], fatos=fatos, historico=[*CONVERSA[:3], ADV], respostas=(destino, destino),
                           extraidos=[("tem_advogado_no_caso", "sim", fala)])
    assert (saida.etapa_depois == "closer") is passa, (saida.etapa_depois, tipos(saida), saida.fatos_depois)


# Período de graça: datas reais em que a IA antiga errou (saída, começo, seguro) e a decisão certa.
@pytest.mark.parametrize("fatos, resultado, falta", [
    ({"acidente_ano": 2020, "acidente_mes": 10, "demissao_ano": 2019, "demissao_mes": 5, "seguro_desemprego": "sim"}, "dentro", ()),
    ({"acidente_ano": 2015, "acidente_mes": 10, "demissao_ano": 2014, "demissao_mes": 12, "seguro_desemprego": "nao"}, "dentro", ()),
    ({"acidente_ano": 2019, "acidente_mes": 7, "demissao_meses_antes_do_acidente": 3}, "dentro", ()),       # "uns três meses" basta
    ({"acidente_ano": 2026, "acidente_mes": 4, "demissao_ano": 2023, "demissao_mes": 3, "seguro_desemprego": "sim"}, "faltam_dados",
     ("dez_anos_contribuicao",)),
    ({"acidente_ano": 2021, "acidente_mes": 5, "demissao_ano": 2020, "demissao_mes": 3, "seguro_desemprego": "nao",
      "dez_anos_contribuicao": "nao"}, "analise_manual", ()),                                              # borda: a equipe confere
    ({"acidente_ano": 2026, "acidente_mes": 11, "demissao_ano": 2025, "demissao_mes": 3, "seguro_desemprego": "sim"}, "dentro", ())])
def test_periodo_de_graca_com_datas_reais(fatos, resultado, falta):
    from app.cerebro.auxilio_acidente import calcular_periodo_graca
    d = calcular_periodo_graca(fatos)
    assert (d.resultado, d.faltam) == (resultado, falta)


async def test_comecou_de_carteira_e_saiu_anos_depois_qualifica():
    """Começou em 2019 no banco, saiu em 2022: a IA antiga fez a conta com 2022 e desqualificou."""
    fatos = {**COMPLETO, "acidente_ano": 2019, "acidente_mes": 8, "demissao_ano": 2022}
    saida, _ = await _roda(["não"], fatos=fatos, historico=CONVERSA)
    assert saida.etapa_depois == "closer", tipos(saida)


async def test_saida_depois_do_comeco_nao_da_cobertura():
    """Não tinha carteira quando começou e a saída que contou é de depois: falta a saída de antes."""
    fatos = {**COMPLETO, "acidente_ano": 2012, "vinculo_na_data": "desempregado", "demissao_ano": 2013, "demissao_mes": 7,
             "seguro_desemprego": "nao"}
    pergunta = resposta("E antes de isso começar, você chegou a trabalhar de carteira assinada?")
    saida, _ = await _roda(["não recebi seguro"], etapa="periododegraca", fatos=fatos, respostas=(PASSA, pergunta),
                           historico=[*CONVERSA[:3], _ia("Depois dessa saída, você recebeu seguro-desemprego?")])
    assert saida.etapa_depois != "closer", (saida.etapa_depois, tipos(saida))


async def test_quem_ja_recebe_o_auxilio_acidente_nao_vai_ao_closer():
    saida, _ = await _roda(["já recebo o auxílio-acidente, só paga meio salário"], fatos=COMPLETO, historico=CONVERSA,
                           extraidos=[("ja_recebe_auxilio_acidente", "sim", "já recebo o auxílio-acidente")])
    assert saida.etapa_depois != "closer", (saida.etapa_depois, tipos(saida))


# ------------------------------------------------------------------------------- o caminho inteiro, etapa por etapa
async def test_autonomo_no_comeco_passa_pelo_periodo_de_graca_na_lingua_dele():
    """Saiu do banco em 05/2019 com seguro, adoeceu em 10/2020 já por conta própria: coberto, segue para o Closer."""
    fatos = {**COMPLETO, "acidente_ano": 2020, "acidente_mes": 10, "vinculo_na_data": "mei_autonomo_ci", "demissao_ano": 2019, "demissao_mes": 5}
    dito = resposta("Pelas datas que você me passou, quando o acidente aconteceu você ainda estava protegido pelo INSS.",
                    "Posso te explicar como funciona o Auxílio-Acidente?", transferir="closer")
    saida, modelo = await _roda(["sim, recebi"], etapa="periododegraca", fatos=fatos, respostas=(dito, dito),
                                historico=[*CONVERSA[:3], _ia("Depois dessa saída, você recebeu seguro-desemprego?")],
                                extraidos=[("seguro_desemprego", "sim", "sim, recebi")])
    junto = " ".join(textos(saida))
    assert saida.etapa_depois == "closer", tipos(saida)
    assert "quando isso começou" in junto and "o acidente aconteceu" not in junto
    assert "coberta na data do acidente" in " ".join(p["sistema"] + p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa")


async def test_do_closer_aos_dados_do_contrato():
    fatos = {**COMPLETO, "acidente_descricao": "metas no banco"}
    segue = resposta("Perfeito! Vamos avançar para a formalização da nossa representação.", "Me diz o seu nome completo?", transferir="contratos")
    honor = [*CONVERSA, _lead("não"), _ia("Posso te explicar como funciona o Auxílio-Acidente?"), _lead("sim"),
             _ia("Os honorários são 4 parcelas do benefício e 30% dos atrasados, só se for aprovado. Ficou claro pra você?"), _lead("sim, ficou claro"),
             _ia("Vamos avançar para a formalização da nossa representação. Podemos iniciar a coleta dos seus dados?")]
    saida, _ = await _roda(["sim, pode"], etapa="closer", fatos=fatos, historico=honor, respostas=(segue, segue))
    assert saida.etapa_depois == "contratos", (saida.etapa_depois, tipos(saida))


@pytest.mark.parametrize("fala", ["Bornol", "Bornô", "bernaut", "borbout", "bornaldo", "pornaut", "laudo com F43.2", "cid Z73", "um dia eu colapsei"])
def test_mais_grafias_e_codigos(fala):
    assert burnout.ADOECIMENTO.search(turno.normalizar_texto(fala))


@pytest.mark.parametrize("fala", ["bonito", "bernardo", "barreto", "bruna", "borracha", "bernadete", "sala f 4"])
def test_grafia_nao_pega_palavra_comum(fala):
    assert not burnout.ADOECIMENTO.search(turno.normalizar_texto(fala))


@pytest.mark.parametrize("fala", ["só não tiro minha vida porque tenho filho", "em morrer pensei", "pensamentos de me cortar",
                                  "quase joguei o ônibus da ponte"])
def test_mais_sinais_de_risco(fala):
    assert turno._risco_do_lead(_entrada([fala]))


@pytest.mark.parametrize("fala", ["Quero verificar meu direito ao Auxílio Acidente", "Sou BANCÁRIO, e recebi o diagnóstico de burnout, tenho direito?"])
def test_textos_prontos_do_anuncio(fala):
    limpeza = entrada_do_lead.limpar_anuncio([fala], CFG, [])
    novas = getattr(limpeza, "novas", limpeza if isinstance(limpeza, list) else limpeza[0])
    assert "bancario" not in turno.normalizar_texto(" ".join(novas)) and "verificar" not in turno.normalizar_texto(" ".join(novas)), limpeza


@pytest.mark.parametrize("fala, encerra", [
    ("sou concursada do banco do brasil", False), ("trabalho na prefeitura, contrato temporário", False), ("sou funcionária pública", False),
    ("sou estatutária, mas esse município ainda paga INSS", False), ("sou estatutária do estado, regime próprio", True)])
async def test_servico_publico_so_encerra_com_regime_proprio(fala, encerra):
    """O erro que mais recusou gente com direito no n8n (19 de 50 lidos)."""
    fatos = {c: v for c, v in COMPLETO.items() if c not in ("vinculo_na_data", "tem_advogado_no_caso")}
    sai = resposta("Entendi, obrigada por me contar.", transferir="desqualificado")
    saida, modelo = await _roda([fala], fatos=fatos, respostas=(sai, sai), extraidos=[("vinculo_na_data", "servidor_estatutario", fala)],
                                historico=[*CONVERSA[:3], _ia("Quando isso começou, você trabalhava de carteira assinada?")])
    assert (saida.etapa_depois == "desqualificado") is encerra, tipos(saida)
    if not encerra:
        assert "contracheque" in " ".join(p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa")


@pytest.mark.parametrize("fala, ficha, extraidos, volta", [
    ("eu não tenho advogado não, é do processo contra a empresa", {"tem_advogado_no_caso": "sim"}, [], True),
    ("meu advogado é só do trabalhista", {"tem_advogado_no_caso": "sim"}, [], True),
    ("ficou sim, não consigo me concentrar", {"sequela": "nao"}, [("sequela", "sim", "não consigo me concentrar")], True),
    ("eu desconto para o INSS", {"vinculo_na_data": "servidor_estatutario"}, [], True),
    ("não desconto para o INSS, é da prefeitura", {"vinculo_na_data": "servidor_estatutario"}, [], False),
    ("não foi luto não, foi o trabalho que me deixou assim", {}, [], True),
    ("ok, obrigada", {"sequela": "nao"}, [], False)])
async def test_correcao_da_recusa_volta_a_triagem(fala, ficha, extraidos, volta):
    r = resposta("Obrigada por me explicar.", transferir="sdr")
    recusa = _ia("Pelas informações que você nos passou, parece que não se enquadra nos requisitos do benefício. Alguma dessas informações mudou?")
    saida, _ = await _roda([fala], etapa="desqualificado", fatos={**COMPLETO, **ficha}, historico=[*CONVERSA[:3], recusa],
                           respostas=(r, r), extraidos=extraidos)
    assert (saida.etapa_depois == "sdr") is volta, (saida.etapa_depois, tipos(saida))


async def test_volta_a_triagem_ja_com_a_pergunta_do_advogado():
    """A volta do Desqualificado traz a pergunta que falta: a trava do advogado não a corta, mas corta quem afirma."""
    recusa = _ia("Pelas informações que você nos passou, parece que não se enquadra nos requisitos do benefício. Alguma dessas informações mudou?")
    fatos = {**{c: v for c, v in COMPLETO.items() if c != "tem_advogado_no_caso"}, "sequela": "nao"}
    pergunta = "Você já possui advogado atuando no Auxílio-Acidente?"
    r = resposta("Obrigada por me explicar.", pergunta, transferir="sdr")
    saida, _ = await _roda(["ficou sim, não consigo me concentrar"], etapa="desqualificado", fatos=fatos, historico=[*CONVERSA[:3], recusa],
                           respostas=(r, r), extraidos=[("sequela", "sim", "não consigo me concentrar")])
    assert saida.etapa_depois == "sdr" and pergunta in textos(saida), tipos(saida)
    afirma = resposta("Vi que o seu caso já está sendo acompanhado por outro advogado.", transferir="")
    saida, _ = await _roda(["ok"], etapa="desqualificado", fatos=fatos, historico=[*CONVERSA[:3], recusa], respostas=(afirma, afirma))
    assert "outro advogado" not in " ".join(textos(saida)), tipos(saida)
