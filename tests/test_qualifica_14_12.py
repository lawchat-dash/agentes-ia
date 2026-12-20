"""Leads de 14/12 que qualificaram sem direito ou passaram batido (conversas reais, anonimizadas):
- outro escritório/advogado com pedido: a IA confirma uma vez se ainda atua; sem a resposta não vai ao Closer/Contratos e
  nunca oferece "nova entrada" por cima;
- acidente aos 8 anos ("quando tinha 8 anos", "era criança tinha 7 anos") marca criança;
- servidora pública sem a resposta do contracheque não vai ao Closer;
- "Seu marido recebe aposentadoria?" + "Sim" não é a aposentadoria de quem fala; desqualificar sem motivo e sem explicar
  não passa;
- período de graça: "nunca tive carteira" não recebe a pergunta do seguro-desemprego; CLT na data do acidente sai do
  período de graça (a saída de anos depois é do mesmo emprego)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.cerebro import catalogo, resposta_curta, turno
from app.cerebro.extrator import Extracao, normalizar, pela_pergunta
from app.modelo import ModeloFalso

AGORA = datetime(2026, 12, 14, 15, 0, tzinfo=timezone(timedelta(hours=-3)))
PAPEIS = ("sdr", "periododegraca", "closer", "contratos", "assinatura", "desqualificado")
TROCAS = {"periododegraca": "Agora vou confirmar algumas informações importantes sobre seu vínculo com o INSS, tudo bem?",
          "closer": "Maravilha! Nós podemos te ajudar no seu caso.",
          "contratos": "Perfeito! Vamos avançar para a formalização da nossa representação.",
          "desqualificado": "Analisei com atenção o que você nos contou e você não se enquadra nos critérios."}
SEM_INTENCAO = {"pediu_humano": False, "pediu_para_parar": False, "engano": False, "diz_que_assinou": False,
                "pediu_link": False}


def produto(slug="auxilio-acidente"):
    cfg = {p: {"destinos": [d for d in PAPEIS if d != p], "mensagem_troca": TROCAS.get(p),
               "transferir_na_primeira_resposta": True} for p in PAPEIS}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": False},
                              "funcoes": {"contrato_zapsign": True}})


def extrai(*fatos):
    return {"fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos], "sinais": [],
            "intencoes": dict(SEM_INTENCAO)}


def resposta(*textos, transferir=""):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": transferir, "ferramenta": ""}


def entrada(novas, etapa="sdr", prod=None, fatos=None, historico=None):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas),
                         produto=prod or produto(), instrucoes={etapa: "Siga o roteiro do papel."}, agora=AGORA,
                         fatos=dict(fatos or {}), modelo_extrator="gpt-4.1-mini",
                         historico=list(historico or [{"autor": "você", "texto": "Como posso te ajudar?"}]))


def tipos(saida):
    return [e["tipo"] for e in saida.eventos]


def textos(saida):
    return [str(m.get("texto") or "") for m in saida.mensagens if m.get("tipo") == "texto"]


def conteudos(modelo):
    return [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"]


QUALIFICADO = {"sequela": "sim", "vinculo_na_data": "clt", "auxilio_doenca": "sim"}
OUTRO_ESCRITORIO = ("Da outra vez eu tive um pessoal, uma escritória de outra cidade que solicitou, e eu pedi, só que até "
                    "hoje não me deram resposta. Se vocês derem uma nova entrada, não vai atrapalhar o que eu pedi lá?")


# ---------------------------------------------------------------------------- 1. outro escritório ou advogado
def test_fala_de_outro_escritorio_com_pedido():
    assert turno._falou_de_outro_escritorio([OUTRO_ESCRITORIO])
    assert turno._falou_de_outro_escritorio(["tem um pessoal aqui vendo pra mim, o pessoal lá dos advogados pediu os "
                                             "exames pra entrar com o pedido"])
    assert not turno._falou_de_outro_escritorio(["Não tenho nenhum advogado nem escritório cuidando disso"])
    assert not turno._falou_de_outro_escritorio(["Vi o anúncio do escritório de vocês e quero dar entrada"])
    assert not turno._falou_de_outro_escritorio(["Moro perto de um escritório de contabilidade"])


async def test_closer_nao_oferece_nova_entrada_nem_vai_ao_contrato_sem_confirmar():
    """a3538cb3: "não tem problema a gente fazer uma nova entrada pelo nosso escritório" e o lead foi ao contrato."""
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [
        resposta("Sobre o pedido com o outro escritório, não tem problema a gente fazer uma nova entrada pelo nosso "
                 "escritório.", TROCAS["contratos"], transferir="contratos"),
        resposta("Não tem problema a gente fazer uma nova entrada pelo nosso escritório.", TROCAS["contratos"],
                 transferir="contratos")]})
    saida = await turno.processar(modelo, entrada([OUTRO_ESCRITORIO], etapa="closer", fatos=QUALIFICADO))
    assert saida.etapa_depois in (None, "", "closer")
    assert saida.fatos_depois.get(turno.MARCA_OUTRO_ESCRITORIO) is True
    assert "passagem_barrada_outro_escritorio" in tipos(saida)
    final = " ".join(textos(saida))
    assert "nova entrada" not in final.lower()
    assert turno.PERGUNTA_OUTRO_ESCRITORIO in final
    assert "outro escritório, advogado ou pessoal" in conteudos(modelo)[0]


async def test_resposta_do_lead_tira_a_marca_e_libera_a_passagem():
    fatos = {**QUALIFICADO, turno.MARCA_OUTRO_ESCRITORIO: True}
    historico = [{"autor": "você", "texto": turno.PERGUNTA_OUTRO_ESCRITORIO}]
    modelo = ModeloFalso({"extrator": extrai(("tem_advogado_no_caso", "nao", "Não, eles não cuidam mais disso faz tempo")),
                          "etapa": resposta(TROCAS["contratos"], transferir="contratos")})
    saida = await turno.processar(modelo, entrada(["Não, eles não cuidam mais disso faz tempo"], etapa="closer", fatos=fatos,
                                                  historico=historico))
    assert saida.fatos_depois.get(turno.MARCA_OUTRO_ESCRITORIO) is False
    assert saida.etapa_depois == "contratos"


FIGURINHA_BLZ = ("[O lead enviou uma imagem. O que dá para ver:]\nA imagem é um desenho ou sticker de um polegar para cima com a "
                 "palavra \"Blz\" escrita. Não se trata de documento, laudo ou carta do INSS. Não há conclusão importante "
                 "para um pedido previdenciário, mas não contém informações úteis para um escritório de advocacia.")
PERGUNTA_DO_ADVOGADO = "Só pra confirmar: algum advogado ainda está cuidando do pedido do Gustavo? Responde sim ou não."


def _pendente(historico, novas, marcada=True):
    fatos = {turno.MARCA_OUTRO_ESCRITORIO: marcada, "tem_advogado_no_caso": "nao"}
    e = turno.Entrada(escritorio={}, agente={}, etapa="closer", novas=novas, historico=historico, fatos=dict(fatos))
    return turno._outro_escritorio_pendente(e, turno.Saida(fatos_depois=dict(fatos)))


def test_figurinha_nao_vira_outro_escritorio():
    """19/12 (Luciene b25aa6e2): a descrição da figurinha falava em "escritório" e "pedido"."""
    assert turno._OUTRO_ESCRITORIO.search(normalizar(FIGURINHA_BLZ))
    assert not _pendente([], [FIGURINHA_BLZ], marcada=False)
    # Marca que já nasceu da figurinha cai sozinha.
    assert not _pendente([{"autor": "lead", "texto": FIGURINHA_BLZ}, {"autor": "você", "texto": PERGUNTA_DO_ADVOGADO}],
                         ["beleza"])


def test_ainda_nao_quer_dizer_sem_advogado():
    """19/12 (dono): "ainda" + "não" = não tem advogado, pode seguir. Vale em todos os produtos."""
    antes = [{"autor": "lead", "texto": OUTRO_ESCRITORIO}, {"autor": "você", "texto": PERGUNTA_DO_ADVOGADO}]
    for novas in (["ainda", "não"], ["ainda não"], ["não"], ["Não, eles largaram"]):
        assert not _pendente(antes, novas), novas
    for novas in (["beleza"], ["sim"], ["ainda"], ["Não, ainda está cuidando"]):
        assert _pendente(antes, novas), novas
    # Já tinha respondido e a IA perguntou de novo: não fica presa.
    de_novo = [*antes, {"autor": "lead", "texto": "ainda"}, {"autor": "lead", "texto": "não"},
               {"autor": "você", "texto": turno.PERGUNTA_OUTRO_ESCRITORIO}]
    assert not _pendente(de_novo, ["já falei"])
    # "Não" a outra pergunta não libera; "não" dito antes de falar do outro escritório também não.
    assert _pendente([antes[0], {"autor": "você", "texto": "Ficou alguma dúvida sobre os honorários?"}], ["não"])
    assert _pendente([{"autor": "você", "texto": "Já tem advogado cuidando do caso?"}, {"autor": "lead", "texto": "não"},
                      antes[0]], ["e agora?"])
    # Sem fato anterior, "ainda" + "não" vira o fato.
    lidos = resposta_curta.resolver([antes[1]], ["ainda", "não"], {"tem_advogado_no_caso"}, normalizar)
    assert [(f.chave, f.valor) for f in lidos] == [("tem_advogado_no_caso", "nao")]


def test_advogado_de_outro_acidente_tambem_e_resposta():
    """6b9848ab: o pessoal dos advogados cuida de OUTRO acidente (moto deste ano): o "sim" descartado tira a marca."""
    e = turno.Entrada(escritorio={}, agente={}, etapa="closer", novas=["esse advogado é do acidente de moto"],
                      historico=[], fatos={turno.MARCA_OUTRO_ESCRITORIO: True})
    s = turno.Saida(fatos_depois={turno.MARCA_OUTRO_ESCRITORIO: True}, fatos_rejeitados=[
        {"chave": "tem_advogado_no_caso", "valor": "sim", "motivo": "advogado_de_outro_assunto"}])
    assert not turno._outro_escritorio_pendente(e, s)
    assert s.fatos_depois[turno.MARCA_OUTRO_ESCRITORIO] is False


# ---------------------------------------------------------------------------- 2. qualificou sem direito
async def test_acidente_aos_8_anos_marca_crianca():
    """923ba16d: "Sofri um acidente quando tinha 8 anos" gravou a idade, mas não a marca, e foi até a coleta de dados."""
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Em que mês e ano aconteceu o acidente?")})
    saida = await turno.processar(modelo, entrada(["Sofri um acidente quando tinha 8 anos"]))
    assert saida.fatos_depois.get(turno.MARCA_IDADE_NO_ACIDENTE) == 8
    assert saida.fatos_depois.get(turno.MARCA_ACIDENTE_CRIANCA) is True
    assert turno.ORIENTACAO_CRIANCA[:60] in conteudos(modelo)[0]


def test_era_crianca_com_o_ano_corrigido_continua_crianca():
    assert turno._acidente_de_crianca(["Era criança tinha 7 anos"])
    assert turno._acidente_de_crianca(["Não era criança não trabalhava"])
    fatos = {"acidente_ano": 1993, turno.MARCA_IDADE_NO_ACIDENTE: 8, turno.MARCA_ACIDENTE_CRIANCA: True}
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=["Era criança tinha 7 anos"], historico=[],
                      fatos=dict(fatos))
    s = turno.Saida(fatos_depois={**fatos, "acidente_ano": 1992},
                    fatos_novos=[{"chave": "acidente_ano", "valor": 1992, "trecho": "Era criança tinha 7 anos"}])
    assert not turno._crianca_nao_vale(e, s)


async def test_servidora_sem_regime_a_ia_e_avisada():
    """c7d8f895: "funcionária pública, não tem carteira"; o marido não soube do contracheque e a IA foi ao Closer."""
    pergunta = "Ela estava registrada com carteira assinada (CLT) na época do acidente?"
    modelo = ModeloFalso({"extrator": extrai(("vinculo_na_data", "servidor_estatutario",
                                              "ela é funcionaria publica não tem carteira")),
                          "etapa": resposta("No contracheque dela, o desconto da previdência era do INSS ou de um "
                                            "regime próprio?")})
    saida = await turno.processar(modelo, entrada(["ela é funcionaria publica não tem carteira"],
                                                  historico=[{"autor": "você", "texto": pergunta}],
                                                  fatos={"sequela": "sim"}))
    assert saida.fatos_depois.get(turno.MARCA_SERVIDOR_SEM_REGIME) is True
    fatos = {"sequela": "sim", "tem_advogado_no_caso": "nao", turno.MARCA_SERVIDOR_SEM_REGIME: True}
    modelo = ModeloFalso({"extrator": extrai(("tem_advogado_no_caso", "nao", "nao")),
                          "etapa": [resposta(TROCAS["closer"], "Posso te explicar como funciona?", transferir="closer"),
                                    resposta(TROCAS["closer"], "Posso te explicar como funciona?", transferir="closer")]})
    saida = await turno.processar(modelo, entrada(["nao"], fatos=fatos, historico=[
        {"autor": "você", "texto": "Você já tem advogado cuidando desse pedido?"}]))
    assert "servidor_sem_regime" in {g["codigo"] for g in saida.reprovacoes[0]}      # conselho (dono, 20/12)
    assert "regime próprio" in conteudos(modelo)[0]


def test_aposentadoria_do_marido_nao_e_da_lead():
    """949b179d (BPC): "Seu marido recebe aposentadoria normalmente todo mês?" + "Sim" virou aposentado = sim."""
    aceitas = {"aposentado", "recebe_beneficio", "tem_advogado_no_caso"}
    historico = [{"autor": "você", "texto": "Seu marido recebe aposentadoria normalmente todo mês?"}]
    assert resposta_curta.resolver(historico, ["Sim"], aceitas, normalizar) == []
    historico = [{"autor": "você", "texto": "Você já é aposentada por alguma aposentadoria?"}]
    assert [(r.chave, r.valor) for r in resposta_curta.resolver(historico, ["Sim"], aceitas, normalizar)] == [
        ("aposentado", "sim")]


async def test_desqualificar_sem_motivo_e_sem_explicar_nao_passa():
    """949b179d: a trava desqualificacao_sem_motivo avisou duas vezes e a lead saiu com "Está tudo certo por enquanto."."""
    prod = produto("bpc-loas-idoso")
    fatos = {"beneficiario_relacao": "proprio", "beneficiario_idade": 59, "pessoas_na_casa": 2,
             "tem_advogado_no_caso": "nao"}
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [
        resposta("Está tudo certo por enquanto.", transferir="desqualificado"),
        resposta("Está tudo certo por enquanto.", transferir="desqualificado")]})
    saida = await turno.processar(modelo, entrada(["Não senhor tudo OK"], prod=prod, fatos=fatos, historico=[
        {"autor": "você", "texto": "Tem mais alguma coisa sobre o seu caso que você queira me contar?"}]))
    assert saida.etapa_depois in (None, "", "sdr")
    assert "desqualificacao_recusada" in tipos(saida)


# ---------------------------------------------------------------------------- 3. período de graça
async def test_nunca_teve_carteira_a_ia_e_avisada_da_pergunta_do_seguro():
    """320cd4a0: "Não, nunca tive carteira assinada" e "Depois dessa saída, você recebeu seguro-desemprego?"."""
    fatos = {"sequela": "sim", "vinculo_na_data": "empregado_sem_registro", "tem_advogado_no_caso": "nao"}
    pergunta = "Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu?"
    seguro = "Depois dessa saída, você recebeu seguro-desemprego?"
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [resposta("Você nunca teve carteira assinada.", seguro),
                                                          resposta("Você nunca teve carteira assinada.", seguro)]})
    saida = await turno.processar(modelo, entrada(["Não, nunca tive carteira assinada"], etapa="periododegraca",
                                                  fatos=fatos, historico=[{"autor": "você", "texto": pergunta}]))
    assert saida.fatos_depois.get(turno.MARCA_SEM_CARTEIRA_ANTES) is True
    assert "seguro_sem_carteira" in {g["codigo"] for g in saida.reprovacoes[0]}      # conselho (dono, 20/12)
    assert "Não pergunte de saída do emprego nem de seguro-desemprego" in conteudos(modelo)[0]


def test_nao_tinha_carteira_a_pergunta_da_ultima_carteira_marca_e_clt_depois_tira():
    """30817254: "Quando eu operei, eu não tinha carteira assinada não" à pergunta da última carteira antes do acidente."""
    historico = [{"autor": "você", "texto": "Qual foi a última vez que você trabalhou de carteira assinada antes do "
                                            "acidente?"}]
    e = turno.Entrada(escritorio={}, agente={}, etapa="periododegraca", historico=historico, fatos={},
                      novas=["Quando eu operei a primeira vez, eu não tinha carteira assinada não."])
    s = turno.Saida(fatos_depois={})
    assert turno._sem_carteira_antes(e, s) and s.fatos_depois[turno.MARCA_SEM_CARTEIRA_ANTES] is True
    s2 = turno.Saida(fatos_depois={turno.MARCA_SEM_CARTEIRA_ANTES: True, "ja_foi_clt": "sim"})
    assert not turno._sem_carteira_antes(e, s2) and s2.fatos_depois[turno.MARCA_SEM_CARTEIRA_ANTES] is False


async def test_clt_na_data_sai_do_periodo_de_graca():
    """dac3e249: CLT na data do acidente (2000) e saída do mesmo emprego em 2024; a trava da saída depois do acidente
    segurou a passagem ao Closer por 40 minutos."""
    fatos = {"sequela": "sim", "tem_advogado_no_caso": "nao", "vinculo_na_data": "clt", "acidente_ano": 2000,
             "demissao_ano": 2024, "demissao_mes": 1, "seguro_desemprego": "sim",
             "documento_medico": "sim"}        # 17/12: acidente antigo só passa com a resposta do documento
    assert not turno._saida_depois_do_acidente(fatos)
    assert turno._saida_depois_do_acidente({**fatos, "vinculo_na_data": "desempregado"})
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta(TROCAS["closer"], "Posso te explicar como funciona?",
                                                                  transferir="closer")})
    saida = await turno.processar(modelo, entrada(["Sim, estava registrada no dia do acidente"], etapa="periododegraca",
                                                  fatos=fatos, historico=[{"autor": "você", "texto": "Você estava "
                                                  "registrada de carteira assinada no dia do acidente?"}]))
    assert saida.etapa_depois == "closer"
    assert "o período de graça acabou" in conteudos(modelo)[0]

