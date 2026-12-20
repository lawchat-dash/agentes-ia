"""Auditoria de 18 e 19/12 (645 leads): dia pedido pelo lead, recusa, "sim" do contrato sem o resumo no mesmo bloco, mês da
saída do emprego barrado como mês do acidente, resposta vazia, abertura sem nome, CLT negada e exame de hoje."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.cerebro import turno
from app.followup import agente

SEXTA = datetime(2026, 12, 18, 22, 13, tzinfo=timezone(timedelta(hours=-3)))


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _ent(historico, novas, fatos=None):
    return turno.Entrada(escritorio={}, agente={}, etapa="contratos", fatos=fatos or {}, historico=historico, novas=novas)


@pytest.mark.parametrize("falas", [
    ["Na segunda-feira voltamos a conversar"], ["Só vou te responder segunda feira"], ["Segunda feira", "Tudo bem"],
    ["Beleza, aí segunda-feira eu vou conversar com o senhor direito. Hoje é de noitão"],
    ["Vou ler o contrato direitinho e segunda feira assino, pode ser?"], ["Posso te ligar segunda feira?"],
    ["Podemos falar segunda-feira, aí marcar um horário"]])
def test_segunda_feira_e_segunda_feira(falas):
    quando = agente.quando_pediu(falas, SEXTA)
    assert quando is not None and (quando.day, quando.hour) == (21, 9), falas
    assert turno._pediu_outro_dia(falas)
    assert turno.horas_da_pausa(falas, SEXTA) == 59


@pytest.mark.parametrize("fala", [
    "Caí na segunda-feira", "Foi numa sexta", "É a segunda vez que falo isso", "Trabalho de segunda a sexta",
    "Falei com ele na segunda", "Minha perícia é na quinta", "Sim", "Quero falar com um especialista", "Em 2023"])
def test_dia_que_nao_e_pedido_de_espera(fala):
    assert agente.quando_pediu([fala], SEXTA) is None
    assert not turno._pediu_outro_dia([fala])


def test_outros_prazos_e_visita_ao_escritorio():
    assert (agente.quando_pediu(["Vou aguardar uns dias"], SEXTA)).day == 21
    assert agente.quando_pediu(["Semana que vem a gente conversa"], SEXTA).day == 25
    assert agente.quando_pediu(["Vamos deixar passar essa virada de ano"], SEXTA).month == 1
    assert not turno._pediu_outro_dia(["Segunda eu passo no escritório para conversar"])


@pytest.mark.parametrize("fala", [
    "Nao e mais preciso", "Não obrigado", "Vou procurar um advogado aqui na minha cidade", "Vou deixar no momento",
    "E eu não vou te dar meus dados", "Ele não quer,está desconfiado", "Ja arrumei advogado."])
def test_recusas_de_19_12(fala):
    assert agente.recusa_na_fala(fala), fala


@pytest.mark.parametrize("fala", [
    "Vou pensar melhor sobre o assunto e retorno o contato", "Vou pensar e retorno", "Vou analisar e te chamo qualquer coisa",
    "eu vou ver direitinho depois aí eu procuro o senhor aí tranquilo", "Vou conversar com meu marido e te falo",
    "Assim que eu conseguir os documentos te mando"])
def test_quem_vai_pensar_volta_em_2_dias(fala):
    """Dono, 20/12: adiar não é recusar. A retomada espera 48 h e volta com outro ângulo (antes parava para sempre)."""
    assert not agente.recusa_na_fala(fala) and agente.espera_na_fala(fala) == 48.0, fala


def test_relato_longo_e_data_do_acidente_nao_sao_pedido_nem_recusa():
    longo = ("O problema dele é por idade mesmo, ele vai fazer sessenta e cinco anos, já não trabalha mais e tem outros problemas, "
             "só que é aquele tipo de gente que não procura nada, ele não quer ir ao médico de jeito nenhum.")
    assert not agente.recusa_na_fala(longo)
    assert agente.quando_pediu(["No domingo", "Quebrei o pé"], SEXTA) is None
    assert not turno._pediu_outro_dia(["Segunda"], [_ia("Em que mês e ano aconteceu o acidente?")])


def test_nao_a_ainda_quer_ajuda():
    assert agente.disse_nao_a_ajuda([_ia("Oi! Você ainda quer ajuda com o caso?"), _lead("Nao")])
    assert not agente.disse_nao_a_ajuda([_ia("Você já tem advogado?"), _lead("Não")])


RESUMO = ("Nome completo: Fulano de Tal\nCPF: 529.982.247-25\nEstado civil: solteiro\nCEP: 14079-320\nNúmero: 1834\n"
          "Profissão: ajudante geral\nEstá tudo certo para eu gerar o seu contrato?")


def test_sim_vale_com_o_resumo_um_bloco_antes():
    h = [_ia(RESUMO), _lead("[O lead enviou uma imagem. O que dá para ver:] Uma mão em sinal de joinha."),
         _ia("Está tudo certo para eu gerar o seu contrato?")]
    assert turno._lead_confirmou_dados(_ent(h, ["com certeza"]), turno.Saida(fatos_depois={}))
    h2 = h + [_lead("com certeza"), _ia("Posso gerar o seu contrato com esses dados?")]
    assert turno._lead_confirmou_dados(_ent(h2, ["pode"]), turno.Saida(fatos_depois={}))
    corrigiu = [_ia(RESUMO), _lead("O número é 1835"), _ia("Está tudo certo para eu gerar o seu contrato?")]
    assert turno._resumo_sem_correcao_depois(corrigiu) == ""
    faltam = [_ia(RESUMO), _lead("ok"), _ia("Para gerar o seu contrato, ainda faltam alguns dados. Vou te pedir um de cada vez, tudo bem?")]
    assert not turno._lead_confirmou_dados(_ent(faltam, ["Sim"]), turno.Saida(fatos_depois={}))
    sem = [_ia("Está tudo certo para eu gerar o seu contrato?")]
    assert not turno._lead_confirmou_dados(_ent(sem, ["pode"]), turno.Saida(fatos_depois={}))


def test_mes_da_saida_do_emprego_nao_e_o_do_acidente():
    fatos = {"acidente_mes": 4, "acidente_ano": 2022}
    assert not turno._pergunta_de_dado_informado(
        ["Em que mês e ano você saiu do seu último emprego de carteira assinada antes do acidente?"], fatos)
    assert turno._pergunta_de_dado_informado(["Em que mês e ano aconteceu o acidente?"], fatos)


def test_resposta_vazia():
    fatos = {"nome": "Sergio"}
    for vazia in ("Vamos seguir, Sergio.", "Vamos lá.", "😊", "Pode ser uma estimativa."):
        assert turno._resposta_vazia([{"tipo": "texto", "texto": vazia}], fatos), vazia
    for cheia in ("Combinado! Fico no aguardo por aqui.", "Vamos lá. Qual é o seu nome?", "Sinto muito pela fratura."):
        assert not turno._resposta_vazia([{"tipo": "texto", "texto": cheia}], fatos), cheia


def test_abertura_tem_nome():
    sistema = 'Abertura: "Olá! Me chamo *Renata*, do escritório *Renata Malhado e Advogados Associados*."'
    generica = {"tipo": "texto", "texto": "Olá! Sou da equipe de Auxílio-Acidente. Em que mês e ano aconteceu o acidente?"}
    assert turno._abertura_com_nome([generica], sistema)[0]["texto"] == (
        "Olá! Me chamo *Renata*, do escritório *Renata Malhado e Advogados Associados*. Em que mês e ano aconteceu o acidente?")
    dupla = [{"tipo": "texto", "texto": "Olá! Sou da equipe de Auxílio-Acidente."}, {"tipo": "texto", "texto": "Olá! Me chamo *Renata*."}]
    assert [m["texto"] for m in turno._abertura_com_nome(dupla, sistema)] == ["Olá! Me chamo *Renata*."]
    assert turno._abertura_com_nome([generica], "sem apresentação") == [generica]


def test_clt_negada_exame_de_hoje_e_nome_que_e_mes():
    e = _ent([_lead("Não era registrado")], ["Sim"])
    assert turno._afirma_clt_negada(e, ["Como você estava de carteira assinada quando o acidente aconteceu, o vínculo estava ativo."])
    assert not turno._afirma_clt_negada(e, ["Antes do acidente, você já trabalhava de carteira assinada?"])
    assert not turno._afirma_clt_negada(_ent([_lead("Sim")], ["Sim"]), ["Como você estava de carteira assinada, seguimos."])
    s = turno.Saida(fatos_novos=[{"chave": "documento_medico", "valor": "sim", "trecho": "Hoje só tenho ultrassom do ombro"}],
                    fatos_depois={"documento_medico": "sim"})
    turno._documento_so_de_hoje(s)
    assert "documento_medico" not in s.fatos_depois and not s.fatos_novos
    for pergunta, fica in (("Em que mês e ano aconteceu o acidente?", False), ("Me diz seu nome?", True)):
        s = turno.Saida(fatos_novos=[{"chave": "nome", "valor": "Marco", "trecho": "Marco"}], fatos_depois={"nome": "Marco"})
        turno._nome_que_e_mes(_ent([_ia(pergunta)], ["2017", "Marco"]), s)
        assert ("nome" in s.fatos_depois) is fica


def test_texto_do_anuncio_de_novo_nao_responde_a_data():
    anuncio = "Olá! Sofri um acidente e gostaria de saber se possuo direito?"
    h = [_lead(anuncio), _ia("Em que mês e ano aconteceu o acidente?"), _lead(anuncio), _ia("O que aconteceu no seu acidente?")]
    assert len(agente._da_casa_depois_do_lead(h)) == 2


@pytest.mark.parametrize("fala, falta", [
    ("Vó olha e mando pra vc", True), ("Julho", True), ("Jogando futebol", True), ("Tenho 45 anos", True),
    ("Outubro de 2024", False), ("Tá com três anos", False), ("Faz uns 15 anos", False), ("30 anos atrás", False),
    ("Foi ano passado", False), ("Há 2 meses", False),
    ("ja faz uns 19, 20 anos isso", False), ("uns 5 ou 6 anos", False), ("de 10 a 12 anos atrás", False)])
def test_ano_do_acidente_antes_do_closer(fala, falta):
    """Dono, 19/12: pelo menos o ano; o mês não importa; não exclui ninguém e pergunta uma vez só."""
    h = [_ia("Em que mês e ano aconteceu o acidente?"), _lead(fala), _ia("Você já tem advogado?")]
    assert turno._falta_o_ano_do_acidente(_ent(h, ["Não"]), turno.Saida(fatos_depois={})) is falta, fala
    assert not turno._falta_o_ano_do_acidente(_ent(h, ["Não"]), turno.Saida(fatos_depois={"acidente_ano": 2020}))
    perguntado = h + [_lead("Não"), _ia(turno.PERGUNTA_ANO_DO_ACIDENTE)]
    assert not turno._falta_o_ano_do_acidente(_ent(perguntado, ["não lembro"]), turno.Saida(fatos_depois={}))


# ---------------------------------------------------------------------------- Período de Graça: o mês (dono, 19/12)
def _falta_pg(historico, novas, **fatos):
    return turno._falta_no_periodo_de_graca(_ent(historico, novas), turno.Saida(fatos_depois={"vinculo_na_data": "desempregado", **fatos}))


def test_periodo_de_graca_pergunta_as_datas_uma_vez():
    avisou = [_ia("Agora vou confirmar algumas informações importantes sobre seu vínculo com o INSS, tudo bem?")]
    # Vandre e Reinaldo: foi ao Closer sem perguntar nada. A pergunta do SDR ("estava registrado quando...?") não conta.
    sdr = [_ia("Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu?"), _lead("não")]
    assert _falta_pg(sdr + avisou, ["tudo bem"], acidente_ano=2024) == turno.PERGUNTA_SAIDA_DO_PERIODO
    perguntou = avisou + [_lead("sim"), _ia(turno.PERGUNTA_SAIDA_DO_PERIODO)]
    assert _falta_pg(perguntou, ["não lembro"], acidente_ano=2024) is None                       # uma vez só
    # Só o ano da saída: pede o mês, depois o mês do acidente, depois o seguro.
    so_ano = _falta_pg(perguntou, ["em 2023"], acidente_ano=2024, demissao_ano=2023)
    assert so_ano == turno.PERGUNTA_MES_DA_SAIDA.format(ano=2023)
    com_mes = perguntou + [_lead("em 2023"), _ia(so_ano)]
    acidente = _falta_pg(com_mes, ["março"], acidente_ano=2024, demissao_ano=2023, demissao_mes=3)
    assert acidente == turno.PERGUNTA_MES_DO_ACIDENTE.format(ano=2024)
    depois = com_mes + [_lead("março"), _ia(acidente)]
    assert _falta_pg(depois, ["não sei"], acidente_ano=2024, demissao_ano=2023, demissao_mes=3) \
        == turno.PERGUNTA_SEGURO_DO_PERIODO
    assert _falta_pg(depois, ["não"], acidente_ano=2024, demissao_ano=2023, demissao_mes=3, acidente_mes=5,
                     seguro_desemprego="nao") is None


def test_periodo_de_graca_nao_pergunta_a_toa():
    avisou = [_ia("Agora vou confirmar algumas informações, tudo bem?")]
    assert _falta_pg(avisou, ["sim"], vinculo_na_data="clt") is None
    assert _falta_pg(avisou, ["sim"], auxilio_doenca="sim") is None                               # o INSS já pagou
    assert _falta_pg(avisou, ["sim"], acidente_ano=2020, demissao_ano=2008, seguro_desemprego="nao") is None
    # Marisete: já tinha dito o tempo.
    assert _falta_pg([_lead("fazia 6 meses sem carteira assinada")] + avisou, ["sim"], acidente_ano=2026,
                     seguro_desemprego="sim") is None
    # "2021 só lembro do ano": não insiste no mês do acidente.
    assert _falta_pg([_lead("2021 só lembro do ano")] + avisou, ["sim"], acidente_ano=2021, demissao_ano=2019,
                     demissao_mes=3, seguro_desemprego="nao") is None


# ---------------------------------------------------------------------------- abertura (dono, 19/12)
APRESENTA = "Olá! Sou a Emma, do ELSON ALMEIDA ADVOCACIA 😊 Vou te fazer algumas perguntas rápidas para entender o caso do BPC."
PARA_QUEM = "O benefício seria para você, seu filho(a) ou outra pessoa da família?"
QUEM_DECIDE = "Quem decide é o INSS; preciso entender seu caso para te responder com segurança."
VIDEO = {"tipo": "midia", "url": "https://x/01-video-de-recepcao.mp4"}


@pytest.mark.parametrize("baloes, esperado", [
    ([f"{QUEM_DECIDE} {APRESENTA}", PARA_QUEM], [APRESENTA, QUEM_DECIDE, PARA_QUEM]),
    ([f"{QUEM_DECIDE} {APRESENTA} {PARA_QUEM}"], [APRESENTA, QUEM_DECIDE, PARA_QUEM]),
    ([QUEM_DECIDE, f"{APRESENTA} {PARA_QUEM}"], [APRESENTA, QUEM_DECIDE, PARA_QUEM]),
    (["Recebi aqui!", f"{APRESENTA} {PARA_QUEM}"], [APRESENTA, PARA_QUEM]),
    ([APRESENTA, PARA_QUEM], [APRESENTA, PARA_QUEM]),
    ([f"Que mensagem linda! 😊 {APRESENTA} {PARA_QUEM}"], [APRESENTA, "Que mensagem linda! 😊", PARA_QUEM]),
    (["Olá! Sou da equipe do Auxílio. Me chamo Juliana, do escritório X.", PARA_QUEM],
     ["Olá! Sou da equipe do Auxílio. Me chamo Juliana, do escritório X.", PARA_QUEM]),
    ([QUEM_DECIDE, "Olá, sou o Dr. Fernando, da DR PREV; seria para você?"],
     ["Olá, sou o Dr. Fernando, da DR PREV.", QUEM_DECIDE, "Seria para você?"]),
])
def test_abertura_video_apresentacao_resposta_e_pergunta(baloes, esperado):
    saida = turno._apresentacao_primeiro(_ent([], ["tenho direito ao BPC?"]),
                                         [VIDEO] + [{"tipo": "texto", "texto": b} for b in baloes])
    assert saida[0] == VIDEO
    assert [m["texto"] for m in saida[1:]] == esperado


# ---------------------------------------------------------------------------- lembrete não pula nem repete (dono, 19/12)
DATA = "Em que mês e ano aconteceu o acidente?"
PROFISSAO = "Oi! Me conta qual era a sua profissão na época do acidente?"
ANUNCIO = "Olá! Sofri um acidente e gostaria de saber se possuo direito?"


def _casa(t):
    return {"autor": "ia", "texto": t}


@pytest.mark.parametrize("fala", ["[O lead enviou um contato.]", "Voces são de Porto Alegre ?", "Passando dificuldade financeira",
                                  ANUNCIO])
def test_lembrete_nao_pula_a_data_do_acidente(fala):
    h = [_lead(ANUNCIO), _casa(DATA), _lead(fala), _casa(DATA)]
    assert agente.alvo_da_retomada(h) == ("leve", "")
    assert "NÃO passe para a próxima" in agente.ponto_da_retomada(h, "sdr")
    assert agente.desvio_da_retomada([PROFISSAO], h) == "pulou a pergunta que ficou sem resposta"
    # 20/12: "Você ainda quer ajuda com o seu caso?" trazia 8% de resposta; agora sai a mensagem pronta da abordagem.
    assert agente.reserva_da_retomada(h, "Ana") is None


def test_lembrete_refaz_a_pergunta_parada():
    h = [_lead(ANUNCIO), _casa(DATA)]
    assert agente.desvio_da_retomada([PROFISSAO], h)
    assert "*Em que mês e ano aconteceu o acidente?*" in agente.reserva_da_retomada(h, "")
    for bom in ("Oi! Preciso saber em que mês e ano foi o acidente. Você lembra dessa data?", "Oi! Você ainda quer ajuda?"):
        assert agente.desvio_da_retomada([bom], h) is None, bom
    # O lead respondeu a data: o lembrete fala da pergunta seguinte.
    seguiu = h + [_lead("foi em 2019"), _casa("Qual era a sua profissão na época do acidente?")]
    assert agente.desvio_da_retomada([PROFISSAO], seguiu) is None
    # Não lembra da data e a conversa andou: não volta nela.
    andou = h + [_lead("não lembro"), _casa("Qual era a sua profissão?"), _lead("pedreiro"), _casa("Teve sequela?")]
    assert agente.alvo_da_retomada(andou) == ("pendente", "Teve sequela?")


def test_lembrete_nao_faz_a_mesma_pergunta_pela_terceira_vez():
    q = "Além do HIV, você tem alguma outra condição de saúde, como depressão ou ansiedade?"
    h = [_lead("Tenho HIV e passo pelo psiquiatra"), _casa(q), _casa("Oi! " + q)]
    assert agente.desvio_da_retomada(["Oi! " + q], h) == "a mesma pergunta pela 3ª vez"
    ficha = "Posso começar a preencher a sua ficha para dar andamento no seu caso?"
    assert agente.desvio_da_retomada([ficha], [_lead("sim"), _casa(ficha), _casa(ficha)]) is None      # convite volta


def test_lembrete_confere_tudo_que_o_lead_ja_disse():
    sabe = agente.pergunta_o_que_ja_sabe
    assert sabe(["Oi! O acidente deixou alguma sequela ou limitação?"], {"sequela": "sim"})
    assert sabe(["Oi! Qual é o seu nome?"], {"nome": "Ana"})
    assert not sabe(["Você tem algum documento médico que comprove a limitação?"], {"sequela": "sim"})
    assert not sabe(["Qual foi a última vez que você trabalhou de carteira assinada?"], {"vinculo_na_data": "desempregado"})


def test_anuncio_mandado_de_novo_refaz_a_pergunta():
    h = [_lead(ANUNCIO), _ia(DATA), _ia("Oi! " + DATA)]
    assert turno._anuncio_de_novo(_ent(h, [ANUNCIO])) == DATA
    assert turno._pergunta_pela_terceira_vez(_ent(h, [ANUNCIO]), [DATA]) is None
    assert turno._anuncio_de_novo(_ent(h, ["foi em 2019"])) == ""
    assert turno._anuncio_de_novo(_ent(h + [_lead("2019")], [ANUNCIO])) == ""


def test_mes_passado_ja_diz_o_ano():
    e = _ent([_ia(DATA)], ["Em novembro", "Mês passado"])
    e.agora = SEXTA
    s = turno.Saida(fatos_depois={"acidente_mes": 11})
    turno._ano_dito_por_extenso(e, s)
    assert s.fatos_depois["acidente_ano"] == 2026


# ---------------------------------------------------------------------------- auxílio-doença não é auxílio-acidente (dono, 19/12)
PERGUNTA_AA = "Só pra eu não errar: o valor que você recebe do INSS é o auxílio-acidente?"
AUX = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}}, nome="Auxílio-Acidente")


def _confirma(fala, **fatos):
    fatos = {"ja_recebe_auxilio_acidente": "sim", turno.MARCA_DESQ_A_CONFIRMAR: "ja_recebe_auxilio_acidente", **fatos}
    e = turno.Entrada(escritorio={}, agente={}, etapa="closer", fatos=dict(fatos), novas=[fala],
                      historico=[_lead("Eu recebo o auxílio incapacitado"), _ia(PERGUNTA_AA)])
    s = turno.Saida(fatos_depois=dict(fatos))
    turno._ja_recebe_era_auxilio_doenca(e, s)
    return turno._desqualificacao_no_closer(e, AUX, s, "closer", ["desqualificado"]), s


@pytest.mark.parametrize("fala", ["Não tenho muito lembrança mais fui o auxílio apois a cirurgia", "Não sei", "Acho que não",
                                  "recebi só quando fiquei afastado", "foi o auxílio doença"])
def test_duvida_ou_auxilio_doenca_nao_desqualifica(fala):
    linha, s = _confirma(fala, auxilio_doenca="sim")
    assert s.fatos_depois["ja_recebe_auxilio_acidente"] == "nao"
    assert s.contexto.get("desqualificacao_no_closer") != "confirmou"
    assert linha is None or linha == turno.ORIENTACAO_NAO_CONFIRMOU_AA


@pytest.mark.parametrize("fala", ["Sim", "Isso mesmo", "É o auxílio acidente sim", "recebo meio salário"])
def test_sim_claro_ou_o_nome_do_beneficio_continua_desqualificando(fala):
    linha, s = _confirma(fala, auxilio_doenca="sim")
    assert s.contexto.get("desqualificacao_no_closer") == "confirmou", (fala, linha)
    assert s.fatos_depois["ja_recebe_auxilio_acidente"] == "sim"


def test_desqualificado_por_engano_que_explica_corrige_o_motivo():
    """Altanair 289c334c, já no Desqualificado: "Recebi aqueles dois mês" / "que fiquei afastado. Depois voltei a trabalhar"."""
    fatos = {"ja_recebe_auxilio_acidente": "sim", "auxilio_doenca": "sim"}
    historico = [_lead("Olá! Sofri um acidente, tenho direito ao Auxílio-Acidente?"), _lead("Eu recebo o auxílio incapacitado")]
    e = turno.Entrada(escritorio={}, agente={}, etapa="desqualificado", fatos=dict(fatos), historico=historico,
                      novas=["Recebi aqueles dois mês", "Qui fiquei afastado. \nDepois voltei a trabalhar."])
    s = turno.Saida(fatos_depois=dict(fatos))
    turno._ja_recebe_era_auxilio_doenca(e, s)
    assert s.fatos_depois["ja_recebe_auxilio_acidente"] == "nao"
    assert turno._corrigiu_o_motivo(e, AUX, s)
    # Quem deu o nome do benefício segue desqualificado (régua do dono, 19/12).
    e.historico = [_lead("eu recebi o auxílio acidente")]
    s2 = turno.Saida(fatos_depois=dict(fatos))
    turno._ja_recebe_era_auxilio_doenca(e, s2)
    assert s2.fatos_depois["ja_recebe_auxilio_acidente"] == "sim"


def test_auxilio_por_incapacidade_e_auxilio_doenca():
    from app.cerebro import extrator
    from app.cerebro.extrator import normalizar
    for fala in ("Eu recebo o auxílio incapacitado", "recebo auxílio por incapacidade temporária"):
        assert extrator._SO_AUXILIO_DOENCA.search(normalizar(fala)) and not extrator._E_AUXILIO_ACIDENTE.search(normalizar(fala))


def test_so_pra_eu_nao_errar_nao_faz_o_nao_virar_confirmacao():
    n = turno.normalizar_texto
    for pergunta in (PERGUNTA_AA, "Só pra eu não errar: você já é aposentado?", "Pra eu não me confundir, você já tem advogado?"):
        for fala in ("não", "não sei", "não tenho muita lembrança", "acho que não"):
            assert not turno._confirmou_a_trava(n(fala), n(pergunta)), (pergunta, fala)
        assert turno._confirmou_a_trava(n("sim"), n(pergunta))
    # A pergunta que é mesmo negativa continua valendo com o "não".
    assert turno._confirmou_a_trava("nao", n("Só pra eu não errar: você não tem nenhum documento médico da época?"))


def test_a_ia_nao_diz_que_ja_recebe_sem_o_lead_dizer():
    fala = ["Como você já recebe o auxílio-acidente por esse acidente, não conseguimos iniciar um novo pedido."]
    assert turno._ja_recebe_aa_negado(turno.Saida(fatos_depois={"ja_recebe_auxilio_acidente": "nao"}), "desqualificado", "closer", fala)
    assert turno._ja_recebe_aa_negado(turno.Saida(fatos_depois={}), "", "desqualificado", fala)
    assert not turno._ja_recebe_aa_negado(turno.Saida(fatos_depois={"ja_recebe_auxilio_acidente": "sim"}), "desqualificado", "closer", fala)


async def test_altanair_fica_no_closer_mesmo_com_a_ia_insistindo_em_desqualificar():
    """A conversa real: a IA falsa insiste em desqualificar nas duas tentativas e o motor não deixa."""
    from tests.test_coelho_14_12 import FRASES, entrada, extrai, produto, resposta
    from app.modelo import ModeloFalso

    ruim = resposta(FRASES["desqualificado"] + " Como você já recebe o auxílio-acidente por esse acidente, não conseguimos "
                    "iniciar um novo pedido desse mesmo benefício.", transferir="desqualificado")
    fatos = {"vinculo_na_data": "clt", "auxilio_doenca": "sim", "sequela": "sim", "documento_medico": "sim", "acidente_ano": 2025,
             "tem_advogado_no_caso": "nao", "ja_recebe_auxilio_acidente": "sim",
             turno.MARCA_DESQ_A_CONFIRMAR: "ja_recebe_auxilio_acidente"}
    historico = [_lead("Recebi fiquei dois mês afastado"), _lead("Eu recebo o auxílio incapacitado"), _ia(PERGUNTA_AA)]
    saida = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": [ruim, ruim]}), entrada(
        ["Não tenho muito lembrança mais fui o auxílio apois a cirurgia"], etapa="closer", prod=produto(), fatos=fatos,
        historico=historico))
    assert saida.etapa_depois in (None, "", "closer")
    assert saida.fatos_depois["ja_recebe_auxilio_acidente"] == "nao"
    dito = " ".join(m.get("texto") or "" for m in saida.mensagens)
    assert "já recebe o auxílio-acidente" not in dito and "não vamos conseguir" not in dito


def test_consulta_antiga_que_nao_seguiu_nao_e_advogado_no_caso():
    """Cláudio 598ccec6: desqualificado por "contrato com outro advogado" que ele nunca teve."""
    from app.cerebro import extrator
    n = extrator.normalizar
    for fala in ("Fiz uma consulta com um advogado alguns anos atrás, mas não segui em frente.",
                 "falei com um advogado mas não fechei nada", "só fiz uma consulta com advogado"):
        assert extrator._ADVOGADO_DE_ANTES.search(n(fala)) and not extrator._ADVOGADO_HOJE.search(n(fala)), fala
    for fala in ("tenho um advogado cuidando", "já assinei com advogado", "meu advogado entrou com o pedido"):
        assert not extrator._ADVOGADO_DE_ANTES.search(n(fala)), fala
    e = _ent([_ia("Você já tem advogado cuidando desse pedido?")], ["Fiz uma consulta com um advogado alguns anos atrás, mas não segui em frente."])
    dito = ["Como já existe um contrato com outro advogado para esse pedido, não consigo assumir o caso."]
    assert not turno._lead_falou_de_advogado(e)
    assert turno._advogado_negado(turno.Saida(fatos_depois={}), "desqualificado", "sdr", dito, e)
