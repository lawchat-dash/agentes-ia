"""Plano do motor (noite), grupo 2: Auxílio-Acidente.

Fatos e respostas curtas (sim a uma pergunta com "ou", várias perguntas no mesmo bloco, emoji, auxílio-doença negado),
datas (DIA/MÊS/ANO, ano digitado com erro), aposentadoria só como regra, empregado sem registro, advogado com outra
grafia e advogado de antes, acidente de criança, 10 anos de contribuição no período de graça, quem já recebe o
auxílio-acidente, motivo inventado no encerramento, a regra da família, o outro caminho pela saúde e o regime militar.
Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import auxilio_acidente as aa
from app.cerebro import catalogo, contexto, extrator, resposta_curta, turno
from app.modelo import ModeloFalso

AGORA = datetime(2026, 11, 26, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
PAPEIS = ("sdr", "closer", "contratos", "assinatura", "desqualificado")
FRASES = {"closer": "Maravilha! Nós podemos te ajudar no seu caso.",
          "contratos": "Perfeito! Agora vou pegar os seus dados para o contrato.",
          "desqualificado": "Analisei com atenção o que você nos contou e você não se enquadra nos critérios."}


def produto(slug="auxilio-acidente", portao=False, **opcoes):
    cfg = {p: {"destinos": [d for d in PAPEIS if d != p and d != "assinatura"], "mensagem_troca": FRASES.get(p)}
           for p in PAPEIS}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": portao},
                              "funcoes": {"contrato_zapsign": True}, **opcoes})


def extrai(*fatos):
    return {"fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos], "sinais": [], "intencoes": {}}


def resposta(*textos, transferir=""):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": transferir, "ferramenta": ""}


def entrada(novas, etapa="sdr", prod=None, fatos=None, historico=None):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas),
                         produto=prod or produto(), instrucoes={etapa: "Siga o roteiro do papel."}, agora=AGORA,
                         fatos=dict(fatos or {}), modelo_extrator="gpt-4.1-mini",
                         historico=list(historico or [{"autor": "você", "texto": "Como posso te ajudar?"}]))


def conteudos(modelo):
    return [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"]


def ia(*textos):
    return [{"autor": "você", "texto": t} for t in textos]


def pela_pergunta(historico, novas, *fatos, prod=None, conhecidos=None):
    extracao = extrator.conferir(extrai(*fatos), list(novas) + [m["texto"] for m in historico if m["autor"] == "lead"],
                                 conhecidos or {}, prod or produto())
    return extrator.pela_pergunta(extracao, historico, list(novas), conhecidos or {}, prod or produto())


def gravados(extracao):
    return {f.chave: f.valor for f in extracao.fatos}


# ---------------------------------------------------------------- AA P07 / P28 / P12: resposta curta
def test_sim_a_carteira_ou_por_conta_nao_grava_nada():
    assert "vinculo_na_data" not in gravados(pela_pergunta(
        ia("Você tinha carteira assinada ou trabalhava por conta?"), ["sim"]))


def test_sim_a_opcoes_que_levam_ao_mesmo_valor_grava():
    assert gravados(pela_pergunta(ia("Você pagava como MEI, autônomo ou contribuinte individual?"), ["sim"]))[
        "vinculo_na_data"] == "mei_autonomo_ci"


def test_nao_solto_depois_de_duas_perguntas_nao_grava_advogado_nem_sequela():
    fatos = gravados(pela_pergunta(ia("Tem advogado cuidando do seu caso?", "Ficou alguma sequela?"), ["não"]))
    assert "tem_advogado_no_caso" not in fatos and "sequela" not in fatos
    assert resposta_curta.perguntas_do_bloco(ia("Tudo bem??", "Ficou sequela?")) == 2


def test_emoji_nunca_grava_o_que_desqualifica():
    assert gravados(pela_pergunta(ia("Hoje você tem advogado?"), ["👍"])) == {}
    assert not turno._sim_inequivoco(extrator.normalizar("👍"))


def test_uma_pergunta_so_sobre_advogado_e_nao_grava_nao():
    assert gravados(pela_pergunta(ia("Você já tem advogado cuidando do seu caso?"), ["não"]))[
        "tem_advogado_no_caso"] == "nao"


# ---------------------------------------------------------------- AA P04: datas
@pytest.fixture
def em_2026(monkeypatch):
    monkeypatch.setattr(aa, "_ano_atual", lambda: 2026)


@pytest.mark.parametrize("bruto, ano", [("20026", 2026), ("20007", 2007), ("202o", 2020), ("2.24", 2024),
                                        ("2031", None), ("19998", None), ("2019", 2019), (2018, 2018)])
def test_ano_digitado_com_erro(em_2026, bruto, ano):
    assert aa.validar_valor("acidente_ano", bruto) == ano
    assert aa.validar_valor("demissao_ano", bruto) == ano


def test_ano_com_erro_tem_prova_de_data():
    assert extrator._data_sem_prova("acidente_ano", "foi em 20026") is False
    assert extrator._data_sem_prova("acidente_ano", "foi em 202o") is False
    assert extrator._data_sem_prova("acidente_ano", "foi na pandemia") is False
    assert extrator._mes_sem_prova("acidente_mes", "no natal de 2019") is False


def test_regra_8_le_dia_mes_ano_e_pandemia():
    assert "DIA/MÊS/ANO" in extrator.REGRAS_GERAIS and "na pandemia" in extrator.REGRAS_GERAIS
    assert "DIA/MÊS/ANO" in catalogo.GUIA_DA_QUALIFICACAO["acidente_ano"]
    assert "Foi lá por 2018, mais ou menos?" in catalogo.REGRA_CALCULADORA


def test_acidente_quando_incerto_fora_do_esquema_nao_e_gravado():
    prod = produto()
    assert "acidente_quando_incerto" not in prod.fatos_de_qualificacao
    extracao = extrator.conferir(extrai(("acidente_quando_incerto", "sim", "não lembro quando foi")),
                                 ["não lembro quando foi"], {}, prod)
    assert not extracao.fatos and extracao.rejeitados[0]["motivo"] == "valor_nao_aceito"


# ---------------------------------------------------------------- AA P17: auxílio-doença
PERGUNTA_AUXILIO = ia("Depois do acidente, você recebeu auxílio-doença do INSS?")


@pytest.mark.parametrize("novas, valor", [(["sim", "mas veio negado"], None),
                                          (["sim", "recebi seguro-desemprego também"], "sim"),
                                          (["sim", "foi o DPVAT"], None), (["sim"], "sim")])
def test_sim_ao_auxilio_doenca_desfeito_pelo_que_vem_depois(novas, valor):
    achados = resposta_curta.resolver(PERGUNTA_AUXILIO, novas, {"auxilio_doenca"}, extrator.normalizar)
    assert {a.chave: a.valor for a in achados}.get("auxilio_doenca") == valor


def test_guia_do_auxilio_doenca():
    guia = catalogo.GUIA_DA_QUALIFICACAO["auxilio_doenca"]
    assert "PAGOU" in guia and "DPVAT" in guia and "auxilio_doenca: " + aa.GUIA_DO_AUXILIO_DOENCA in \
        extrator.GUIA_AUXILIO_ACIDENTE


# ---------------------------------------------------------------- AA P12: aposentadoria só como regra
def test_aposentado_nunca_falta_no_auxilio_acidente():
    decisao = aa.decidir_qualificacao({"acidente_descricao": "caí de moto", "acidente_ano": 2020, "sequela": "sim",
                                       "vinculo_na_data": "clt"})
    assert "aposentado" not in decisao.faltam
    assert aa.decidir_qualificacao({"aposentado": "sim"}).motivo == "aposentado"      # a regra continua


def test_guia_do_aposentado_fala_de_hoje():
    assert "HOJE" in catalogo.GUIA_DA_QUALIFICACAO["aposentado"] and "cortada" in catalogo.GUIA_DA_QUALIFICACAO[
        "aposentado"]


def test_portao_do_auxilio_nunca_pede_a_aposentadoria():
    cfg = {"catalogo": {"slug": "auxilio-acidente"}}
    assert "aposentado" not in catalogo.faltam_para_entrar(cfg, "closer", {})
    assert not any("aposentad" in alt for grupos in catalogo.portao_de_fatos(cfg).values()
                   for grupo in grupos for alt in grupo)
    assert "aposentado" not in turno._orientacao_do_portao("closer", catalogo.faltam_para_entrar(cfg, "closer", {}))


# ---------------------------------------------------------------- AA P06: empregado sem registro
def test_empregado_sem_registro_vai_para_a_equipe():
    assert aa.validar_valor("vinculo_na_data", "empregado_sem_registro") == "empregado_sem_registro"
    decisao = aa.decidir_qualificacao({"acidente_descricao": "caí da obra", "acidente_ano": 2022, "sequela": "sim",
                                       "vinculo_na_data": "empregado_sem_registro", "tem_advogado_no_caso": "nao"})
    assert (decisao.resultado, decisao.motivo) == ("analise_manual", "empregado_sem_registro")
    assert "empregado_sem_registro" not in catalogo.MOTIVOS_DE_DESQUALIFICAR["auxilio_acidente"]["vinculo_na_data"]
    assert "empregado_sem_registro" not in contexto.SEM_CARTEIRA_NA_DATA


def test_empregado_sem_registro_nao_entra_na_conta_do_periodo():
    fatos = {"vinculo_na_data": "empregado_sem_registro", "acidente_ano": 2020}
    assert contexto.cobertura_na_data_do_acidente(fatos) is None
    fatos.update(demissao_ano=2021)
    assert contexto.cobertura_na_data_do_acidente(fatos)[0] != "falta_saida_antes"


def test_guia_do_vinculo_fala_do_dia_do_acidente():
    assert "DIA DO ACIDENTE" in catalogo.GUIA_DA_QUALIFICACAO["vinculo_na_data"]
    assert "empregado_sem_registro" in extrator.GUIA_AUXILIO_ACIDENTE


# ---------------------------------------------------------------- AA P09: advogado
PERGUNTA_ADVOGADO = ia("Você já tem advogado cuidando do seu caso?")


@pytest.mark.parametrize("fala, fica", [
    ("teve um escritório que entrou em contato mas não assinei nada", False),
    ("procurei um advogado e ele disse que não dava", False),
    ("procurei um advogado e ele falou que ia entrar com o pedido", True),
    ("o adivogado ainda cuida do meu caso", True),
])
def test_advogado_de_antes_e_de_hoje(fala, fica):
    extracao = pela_pergunta(PERGUNTA_ADVOGADO, [fala], ("tem_advogado_no_caso", "sim", fala))
    assert (gravados(extracao).get("tem_advogado_no_caso") == "sim") is fica
    if not fica:
        assert extracao.rejeitados[-1]["motivo"] == "advogado_de_antes"
    assert gravados(extracao).get("tem_advogado_no_caso") != "nao"          # o regex nunca grava "nao"


def test_adevogado_de_outro_assunto_no_auxilio():
    fala = "tenho adevogado no meu BPC"
    extracao = pela_pergunta(PERGUNTA_ADVOGADO, [fala], ("tem_advogado_no_caso", "sim", fala))
    assert "tem_advogado_no_caso" not in gravados(extracao)
    assert extracao.rejeitados[-1]["motivo"] == "advogado_de_outro_assunto"


def test_grafias_do_advogado_no_assunto_e_na_regra():
    for grafia in ("advogado", "adivogado", "adevogado", "avogado"):
        assert resposta_curta.ASSUNTO["tem_advogado_no_caso"].search(f"o {grafia} cuida")
        assert resposta_curta._regra_da_pergunta(f"tem {grafia} no caso", {"tem_advogado_no_caso"}) is not None


# ---------------------------------------------------------------- AA P15: acidente de criança
def test_filho_com_idade_sem_verbo_de_acidente_nao_marca():
    assert not turno._acidente_de_crianca(["meu filho tinha 10 anos quando comecei a trabalhar"])
    assert not turno._acidente_de_crianca(["meu filho tinha 10 anos quando eu sofri o acidente"])
    assert not turno._acidente_de_crianca(["eu tinha 12 anos de empresa"])


def test_filho_com_idade_e_verbo_de_acidente_marca():
    assert turno._acidente_de_crianca(["meu filho tinha 7 anos quando caiu da bicicleta"])
    assert turno._acidente_de_crianca(["foi com meu filho de 8 anos, o acidente foi de carro"])
    assert turno._acidente_de_crianca(["eu tinha 9 anos quando caí do muro"])


async def test_marca_cai_com_vinculo_de_trabalho():
    historico = ia("Na época do acidente, você trabalhava de carteira assinada?")
    modelo = ModeloFalso({"extrator": extrai(("vinculo_na_data", "clt", "eu era registrado")),
                          "etapa": resposta("Entendi. Ficou alguma limitação desse acidente?")})
    saida = await turno.processar(modelo, entrada(["eu era registrado"], historico=historico,
                                                  fatos={turno.MARCA_ACIDENTE_CRIANCA: True, "acidente_ano": 2011}))
    conteudo = conteudos(modelo)[0]
    assert "O acidente da infância não conta para este benefício; siga com o acidente de 2011." in conteudo
    assert turno.ORIENTACAO_CRIANCA not in conteudo
    assert not saida.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA)
    sem_pergunta = [{"tipo": "texto", "texto": "Entendi, obrigado por contar."}]
    assert turno._sem_pergunta_no_fim(sem_pergunta, "sdr", "", "", saida.fatos_depois)
    assert not turno._sem_pergunta_no_fim(sem_pergunta, "sdr", "", "", {turno.MARCA_ACIDENTE_CRIANCA: True})


# ---------------------------------------------------------------- AA P19: 10 anos de contribuição
def periodo(meses, **outros):
    # Acidente em 07/2024; a saída fica `meses` antes (mês e ano exatos).
    indice = 2024 * 12 + 7 - meses
    ano, mes = divmod(indice - 1, 12)
    return {"acidente_ano": 2024, "acidente_mes": 7, "demissao_ano": ano, "demissao_mes": mes + 1, **outros}


def test_dez_anos_estende_o_prazo_ate_36():
    fatos = periodo(30, seguro_desemprego="sim", dez_anos_contribuicao="sim")
    assert aa.calcular_periodo_graca(fatos).resultado == "dentro"
    assert contexto.cobertura_na_data_do_acidente(fatos)[0] == "dentro"


def test_sem_saber_dos_dez_anos_pergunta():
    fatos = periodo(26, seguro_desemprego="sim")
    decisao = aa.calcular_periodo_graca(fatos)
    assert decisao.resultado == "faltam_dados" and decisao.faltam == ("dez_anos_contribuicao",)
    resultado, texto = contexto.cobertura_na_data_do_acidente(fatos)
    assert resultado == "falta_dez_anos" and aa.PERGUNTA_DEZ_ANOS in texto
    assert "26" not in texto and "meses" not in texto                      # nunca mostra meses ao lead
    assert aa.calcular_periodo_graca({**fatos, "dez_anos_contribuicao": "nao_sabe"}).resultado == "analise_manual"


def test_um_ou_dois_meses_alem_do_prazo_e_perto_do_limite():
    decisao = aa.calcular_periodo_graca(periodo(25, seguro_desemprego="sim", dez_anos_contribuicao="nao"))
    assert (decisao.resultado, decisao.motivo) == ("analise_manual", "perto_do_limite")


def test_muito_alem_do_prazo_continua_fora():
    fatos = periodo(40, seguro_desemprego="sim", dez_anos_contribuicao="sim", contribuiu_por_conta_propria="nao")
    assert aa.calcular_periodo_graca(fatos).resultado == "fora"
    assert contexto.cobertura_na_data_do_acidente(fatos)[0] == "fora"
    assert "dez_anos_contribuicao" in contexto.FATOS_DO_PERIODO and "dez_anos_contribuicao" in aa.FATOS


def test_dez_anos_no_extrator_do_periodo_de_graca():
    cfg = {p: {"destinos": []} for p in ("sdr", "periododegraca", "closer")}
    prod = catalogo.carregar({"catalogo": {"papeis": cfg, "slug": "auxilio-acidente", "portao_de_fatos": False}})
    assert "dez_anos_contribuicao" in prod.fatos_do_periodo
    assert "dez_anos_contribuicao: " + aa.GUIA_DOS_DEZ_ANOS in prod.guia_do_extrator()
    assert prod.validar_valor("dez_anos_contribuicao", "nao_sabe") == "nao_sabe"


# ---------------------------------------------------------------- AA P21: já recebe o auxílio-acidente
def test_peculio_vitalicio_e_ja_recebe_auxilio_acidente():
    fala = "me pagam um pecúlio vitalício até eu aposentar"
    assert gravados(pela_pergunta(ia("Me conta como está hoje."), [fala],
                                  ("ja_recebe_auxilio_acidente", "sim", fala)))["ja_recebe_auxilio_acidente"] == "sim"


def test_b31_encostado_nao_e_ja_recebe():
    fala = "sigo encostada, estou no B31"
    for historico in (ia("Me conta como está hoje."), ia("Você recebe algum valor do INSS hoje?")):
        assert "ja_recebe_auxilio_acidente" not in gravados(pela_pergunta(
            historico, [fala], ("ja_recebe_auxilio_acidente", "sim", fala)))


async def test_closer_confirma_quem_ja_recebe_sem_forcar_a_passagem():
    fala = "eu já recebo meio salário do INSS todo mês por esse acidente"
    modelo = ModeloFalso({"extrator": extrai(("ja_recebe_auxilio_acidente", "sim", fala)),
                          "etapa": resposta("Só pra eu não errar: esse valor é o auxílio-acidente?")})
    saida = await turno.processar(modelo, entrada([fala], etapa="closer"))
    assert "O nome aparece na carta ou no app Meu INSS." in conteudos(modelo)[0]
    assert saida.fatos_depois[turno.MARCA_DESQ_A_CONFIRMAR] == "ja_recebe_auxilio_acidente"
    assert saida.etapa_depois == "closer"


def test_motivo_novo_so_no_auxilio_acidente():
    assert "ja_recebe_auxilio_acidente" not in catalogo.MOTIVOS_DE_DESQUALIFICAR["previdenciario"]
    assert catalogo.MOTIVOS_DE_DESQUALIFICAR["auxilio_acidente"]["ja_recebe_auxilio_acidente"] == ("sim",)
    assert "ja_recebe_auxilio_acidente" in produto().fatos_de_qualificacao


# ---------------------------------------------------------------- AA P38: motivo inventado no encerramento
@pytest.mark.parametrize("texto, lead, familia, barra", [
    ("Como você teve um AVC, não dá para seguir.", ["caí de moto"], "auxilio_acidente", True),
    ("Como você teve um AVC, não dá para seguir.", ["tive um derrame"], "auxilio_acidente", False),
    ("Emprego na época: por conta, como MEI.", ["eu era MEI"], "auxilio_acidente", False),
    ("Como o acidente foi há muitos anos, prescreveu.", ["caí em 1999"], "auxilio_acidente", True),
    ("Como foi uma doença e não um acidente, não dá.", ["tive um tumor"], "auxilio_acidente", False),
    ("Como foi uma doença e não um acidente, não dá.", ["caí da escada"], "auxilio_acidente", True),
    ("Por ser MEI você não tem direito.", ["sou mei"], "auxilio_acidente", True),
    ("O benefício é para acidente e doença do trabalho de quem contribuía.", ["caí da escada"], "auxilio_acidente",
     False),
    ("Como o acidente foi há muitos anos, prescreveu.", ["caí em 1999"], "salario_maternidade", False),
])
def test_motivo_inventado(texto, lead, familia, barra):
    assert bool(turno._motivo_inventado([texto], {}, lead, familia)) is barra


# ---------------------------------------------------------------- AA P11, P14, P32: regra da família
def test_regra_da_familia_do_auxilio():
    sdr = catalogo.regras_do_motor("sdr", {"calculadora": False}, ["closer", "desqualificado"],
                                   familia="auxilio_acidente")
    for trecho in ("próprio evento do pedido", "mais de um acidente", "acidente de qualquer natureza"):
        assert trecho in sdr
        for outra in ("bpc_idoso", "salario_maternidade"):
            assert trecho not in catalogo.regras_do_motor("sdr", {}, ["closer", "desqualificado"], familia=outra)
    assert "trocar de acidente é correção" in extrator.REGRAS_GERAIS


# ---------------------------------------------------------------- BPC-idoso P12: outro caminho pela saúde
EXPLICA = "Como foi um AVC e não um acidente, este benefício não se aplica ao seu caso."


async def test_desqualificado_por_avc_ganha_a_frase_e_o_aviso():
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": resposta(FRASES["desqualificado"], EXPLICA, transferir="desqualificado")})
    saida = await turno.processar(modelo, entrada(["não foi acidente, tive um AVC"]))
    textos = [m["texto"] for m in saida.mensagens if m["tipo"] == "texto"]
    assert saida.etapa_depois == "desqualificado"
    assert textos[-1] == turno.FRASE_OUTRO_CAMINHO and textos.count(turno.FRASE_OUTRO_CAMINHO) == 1
    assert "outro_beneficio" in saida.sinais


async def test_desqualificado_por_aposentado_com_cancer_nao_ganha_a_frase():
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": resposta(FRASES["desqualificado"], "Como você já é aposentado, o auxílio não pode "
                                            "ser pago junto com a aposentadoria.", transferir="desqualificado")})
    saida = await turno.processar(modelo, entrada(["sou aposentado e tive câncer"], fatos={"aposentado": "sim"}))
    assert turno.FRASE_OUTRO_CAMINHO not in [m.get("texto") for m in saida.mensagens]
    assert "outro_beneficio" not in saida.sinais


def test_doenca_de_parente_e_outra_familia_nao_contam():
    def caso(falas, prod, fatos=None):
        saida = turno.Saida()
        saida.fatos_depois = dict(fatos or {})
        return turno._outro_caminho_pela_saude(entrada(falas, prod=prod), prod, saida)
    assert not caso(["minha mãe teve câncer"], produto(), {"vinculo_na_data": "nunca_trabalhou"})
    assert caso(["eu tive câncer"], produto(), {"vinculo_na_data": "nunca_trabalhou"})
    assert not caso(["tive um AVC"], produto("bpc-loas-idoso"))


# ---------------------------------------------------------------- AA P41: regime militar
async def test_exercito_pede_a_pergunta_do_regime_com_militar():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi. No seu contracheque, o desconto era do INSS?")})
    await turno.processar(modelo, entrada(["eu era do exército na época"]))
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_PERGUNTA_DO_REGIME in conteudo and "militar, da prefeitura ou do estado" in conteudo


async def test_bombeiro_civil_e_bpc_nao_pedem_o_regime():
    for fala, prod in (("era bombeiro civil numa empresa", produto()), ("meu pai era PM", produto("bpc-loas-idoso"))):
        modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi. E como foi?")})
        await turno.processar(modelo, entrada([fala], prod=prod))
        assert turno.LINHA_PERGUNTA_DO_REGIME not in conteudos(modelo)[0]


def test_pensao_militar_e_regime_proprio():
    assert extrator.REGIME_PROPRIO.search(extrator.normalizar("descontava pensão militar"))
    assert extrator.PERGUNTA_DO_REGIME.search(extrator.normalizar(turno.LINHA_PERGUNTA_DO_REGIME))


async def test_nao_sei_depois_da_pergunta_do_regime_vai_para_a_equipe():
    historico = ia("No seu contracheque, o desconto da previdência era do INSS ou de um regime próprio (militar, da "
                   "prefeitura ou do estado)?")
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Tudo bem, a equipe confere isso com você.")})
    await turno.processar(modelo, entrada(["não sei"], historico=historico))
    assert turno.LINHA_REGIME_NAO_SABE in conteudos(modelo)[0]
