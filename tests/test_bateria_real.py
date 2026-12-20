"""Motor (bateria real com o gpt-4.1-mini, 30/11: Geral, Idoso, Autismo e Maternidade).

1. Trava leve esgotada não manda o texto barrado: a parte barrada sai (ou vai a outra tentativa, ou o texto de reserva).
2. Contrato com titular menor exige os dados do(a) menor e do responsável; titular com 18+ anos não usa os campos _menor.
3. Desqualificar sem motivo (ou prometendo análise) não vale na insistência; o Desqualificado que promete análise não sai.
4. A mídia do roteiro que a 1ª tentativa trazia não se perde no refazer; trava leve da mídia do roteiro faltando no BPC.
5. Gestante nunca vai ao Período de Graça; "sim" a pergunta negativa ("você nunca trabalhou de carteira?") não grava CLT.
6. A data de nascimento manda na idade; pediu_humano sem pedido no texto; link solto não é golpe.
7. "Recebido" sem arquivo, vocativo "Doutora", balão quebrado no recorte e "tá?"/"tudo bem?" que cortavam a resposta.
Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""
from __future__ import annotations

import pytest

from app.cerebro import catalogo, resposta_curta, turno
from app.cerebro.extrator import normalizar
from app.contrato import dados as cdados
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import AGORA, BPC, FRASES, SM, codigos, entrada, extrai, produto, resposta, textos, tipos
from tests.test_piloto_real import RENDA_2, RENDA_3

IDOSO = produto("bpc-loas-idoso-v2")
URL_LAUDO = "https://midia.invalid/roteiro/laudo-tem.ogg"
CPF_A, CPF_B = "529.982.247-25", "111.444.777-35"


def com_destino(destino, *textos_):
    return {**resposta(*textos_), "transferir_para": destino}


async def rodar(novas, respostas, prod=None, **kwargs):
    extracao = kwargs.pop("extracao", None) or extrai()
    modelo = ModeloFalso({"extrator": extracao, "etapa": respostas})
    return await turno.processar(modelo, entrada(novas, prod=prod, **kwargs))


# ---------------------------------------------------------------- 1. trava leve esgotada
async def test_pergunta_repetida_e_conselho_uma_vez():
    """Dono, 20/12: "a IA manda no final". A trava avisa uma vez; a pergunta parecida que a IA mantém sai como está."""
    hist = [{"autor": "você", "texto": RENDA_2}]
    saida = await rodar(["Não sei certinho depende muito do serviço"], [resposta(RENDA_3), resposta(RENDA_3)],
                        historico=hist)
    assert "pergunta_igual_seguida" in codigos(saida)
    enviado = " ".join(textos(saida))
    assert "quanto você acha que recebe" in enviado and "trava_esgotada_recortada" not in tipos(saida)


async def test_correcao_que_resolve_nao_recorta():
    hist = [{"autor": "você", "texto": RENDA_2}]
    saida = await rodar(["Não sei certinho depende muito do serviço"],
                        [resposta(RENDA_3), resposta("Tudo bem. Quem mais mora com você?")], historico=hist)
    assert "Quem mais mora com você?" in " ".join(textos(saida))
    assert "trava_esgotada_recortada" not in tipos(saida)


async def test_sem_texto_que_sobre_vai_o_texto_de_reserva():
    hist = [{"autor": "você", "texto": "E mais ou menos quanto você tira por mês com esse trabalho rural?"}]
    pergunta = hist[0]["texto"]                       # 20/12: só a resposta inteira idêntica é trocada (laço)
    saida = await rodar(["Não sei certinho depende muito"], [resposta(pergunta), resposta(pergunta)], historico=hist)
    # 09/12 (pedido do dono, "a IA parece lerda"): no SDR vai a próxima pergunta que falta na ficha.
    assert textos(saida) == [turno._proxima_pergunta_do_sdr(BPC, "sdr", saida.fatos_depois) or turno.TEXTO_SEM_O_BARRADO]


async def test_recebi_sem_arquivo_e_conselho():
    saida = await rodar(["Sim tenho os laudos médicos"],
                        [resposta("Recebi, Luciana.", "Quem mora com a Maria na mesma casa?")] * 2)
    assert "recebeu_sem_arquivo" in codigos(saida)
    assert any("Quem mora" in t for t in textos(saida))              # 20/12: sai como a IA decidiu, sem corte


def test_duas_perguntas_fica_a_primeira():
    msgs = [{"tipo": "texto", "texto": "Maria, qual é o telefone para contato? Pode ser seu ou de alguém da casa."},
            {"tipo": "texto", "texto": "E tem e-mail para contato? Se não tiver, pode pular."}]
    saida = turno.Saida(etapa_antes="contratos", etapa_depois="contratos")
    ficam, tiradas = turno._recortar(entrada(["oi"], etapa="contratos"), saida, msgs, {"duas_perguntas"}, "", True, {})
    junto = " ".join(m["texto"] for m in ficam)
    assert "telefone" in junto and "e-mail" not in junto and tiradas == ["E tem e-mail para contato?"]


async def test_dado_de_modelo_esgotado_sai_do_texto():
    texto = "Nosso escritório é registrado, CNPJ 12.345.678/0001-90. Você trabalha de carteira assinada hoje?"
    saida = await rodar(["isso é golpe?"], [resposta(texto)] * 2)
    assert "dado_do_escritorio_de_modelo" in codigos(saida)
    assert not any("12.345.678" in t for t in textos(saida)) and any("carteira" in t for t in textos(saida))


# ---------------------------------------------------------------- 2. contrato: titular menor e maior de idade
def _completo(**extra):
    base = {"nome": "Rosângela Pereira da Silva", "cpf": CPF_A, "endereco": "Rua das Paineiras", "numero": "688",
            "bairro": "Jardim Planalto", "cidade": "Campinas", "estado": "SP", "cep": "13015-904"}
    return {**base, **extra}


def test_titular_menor_exige_os_dados_do_menor_e_o_vinculo():
    _, erros = cdados.validar_dados(_completo(), "5519999999999", fatos={"beneficiario_idade": 9})
    assert {e.campo for e in erros} == {"nomecompletomenor", "cpfdomenor", "vinculo"}
    _, erros = cdados.validar_dados(_completo(nomecompletomenor="Paulo Pereira", cpfdomenor=CPF_B), "5519999999999",
                                    fatos={"beneficiario_idade": 9, "beneficiario_relacao": "filho"})
    assert erros == []
    # a criança no lugar de quem assina: pede o nome do responsável
    _, erros = cdados.validar_dados(_completo(nome="Paulo Pereira", nomecompletomenor="Paulo Pereira", cpfdomenor=CPF_B),
                                    "5519999999999", fatos={"beneficiario_idade": 9, "beneficiario_relacao": "filho"})
    assert [e.campo for e in erros] == ["nome"] and "responsável" in erros[0].pedir


def test_representante_sem_cpf_pede_o_cpf_de_quem_assina():
    _, erros = cdados.validar_dados(_completo(cpf="", nomecompletomenor="Maria Eduarda Costa", cpfdomenor=CPF_B),
                                    "5519999999999", fatos={"beneficiario_idade": 9, "beneficiario_relacao": "filha"})
    assert [e.campo for e in erros] == ["cpf"] and "responsável" in erros[0].pedir


def test_sem_fatos_ou_adulto_fica_como_antes():
    assert cdados.validar_dados(_completo(), "5519999999999")[1] == []
    assert cdados.validar_dados(_completo(), "5519999999999", fatos={"beneficiario_idade": 19})[1] == []


def test_beneficiaria_de_19_anos_e_a_titular():
    fatos = {"nome_completo": "Adriana Costa Ribeiro", "cpf": CPF_A, "nome_menor": "Lívia Costa Ribeiro",
             "cpf_menor": CPF_B, "beneficiario_idade": 19}
    dados = cdados.dados_dos_fatos(fatos)
    assert dados["nome"] == "Lívia Costa Ribeiro" and dados["cpf"] == CPF_B
    assert "nomecompletomenor" not in dados and "cpfdomenor" not in dados
    # menor: fica como sempre
    assert cdados.dados_dos_fatos({**fatos, "beneficiario_idade": 9})["nomecompletomenor"] == "Lívia Costa Ribeiro"


# ---------------------------------------------------------------- 3. desqualificação sem motivo / promessa de análise
async def test_desqualificar_sem_motivo_na_insistencia_nao_desqualifica():
    texto = "Entendi. Com essa renda, a equipe vai analisar o BPC."
    saida = await rodar(["os remédios custam 200 reais"], [com_destino("desqualificado", texto)] * 2)
    assert {"desqualificacao_sem_motivo"} & codigos(saida)
    assert saida.etapa_depois != "desqualificado" and "desqualificacao_recusada" in tipos(saida)


async def test_outro_beneficio_como_desqualificacao_vira_analise():
    texto = "Vou passar o seu pedido de auxílio-acidente para a equipe do escritório, que fala com você por aqui."
    saida = await rodar(["Sim"], [com_destino("desqualificado", texto)] * 2)
    assert "desqualificacao_sem_motivo" in codigos(saida)
    assert saida.etapa_depois != "desqualificado" and "desqualificacao_recusada" in tipos(saida)


def test_quando_o_bebe_nasceu_nao_e_a_situacao():
    assert not turno._pergunta_de_dado_informado(["Quando o bebê nasceu?"], {"situacao": "pos_parto"})
    assert turno._pergunta_de_dado_informado(["O bebê já nasceu?"], {"situacao": "pos_parto"})


async def test_desqualificar_com_explicacao_segue():
    texto = ("Entendi. Como ela já recebe o BPC hoje, não dá para pedir outro BPC para a mesma pessoa, por isso não "
             "vamos conseguir seguir com esse pedido.")
    hist = [{"autor": "você", "texto": "Só pra eu confirmar: ela já recebe o BPC todo mês hoje?"}]
    saida = await rodar(["sim"], [com_destino("desqualificado", texto)] * 2, historico=hist,
                        fatos={"recebe_beneficio": "bpc"})
    assert "promessa_de_analise" not in codigos(saida) and "desqualificacao_recusada" not in tipos(saida)


async def test_desqualificado_que_promete_analise_nao_encerra():
    """20/12 (dono: a IA manda): a promessa é conselho (o texto sai como a IA escreveu), mas a conversa não se encerra."""
    texto = "Entendi, vocês gastam 200 reais por consulta. Vou fazer uma análise para ver se pode ser reavaliado."
    saida = await rodar(["200 reais cada consulta"], [resposta(texto)] * 2, etapa="desqualificado")
    assert "promessa_de_analise" in codigos(saida)
    assert saida.estado_lead != "encerrado" and textos(saida)


def test_promessa_de_analise_pelas_palavras():
    for frase in ("vou fazer uma análise para ver", "o caso pode ser reavaliado", "vou calcular para ver"):
        assert turno._PROMETE_ANALISE.search(normalizar(frase)), frase
    for frase in ("a equipe do INSS analisa o pedido", "o benefício é calculado pela renda"):
        assert not turno._PROMETE_ANALISE.search(normalizar(frase)), frase


# ---------------------------------------------------------------- 4. mídia do roteiro
async def test_refazer_aconselha_manter_a_midia_do_roteiro_da_1a_tentativa():
    """20/12: o motor não põe mais o áudio de volta; a IA é lembrada dele ao refazer e decide."""
    primeira = resposta("Recebi aqui!", URL_LAUDO, "Ela já recebe algum benefício do INSS hoje?")
    refeita = resposta("Que bom que vocês têm o laudo.", "Ela já recebe algum benefício do INSS hoje?")
    saida = await rodar(["tenho sim os laudos"], [primeira, refeita],
                        instrucao=f"Tem laudo ou relatório: {URL_LAUDO}")
    assert "recebeu_sem_arquivo" in codigos(saida)
    assert f"Mantenha a mídia {URL_LAUDO}" in saida.contexto["etapa"]["conteudo"]
    assert not any(m.get("tipo") == "midia" for m in saida.mensagens)


async def test_refazer_sem_midia_na_1a_nao_inventa_midia():
    primeira = resposta("Recebi aqui!", "Ela já recebe algum benefício do INSS hoje?")
    refeita = resposta("Que bom.", "Ela já recebe algum benefício do INSS hoje?")
    saida = await rodar(["tenho sim os laudos"], [primeira, refeita], instrucao=f"Tem laudo: {URL_LAUDO}")
    assert not any(m.get("tipo") == "midia" for m in saida.mensagens)


def test_midia_do_roteiro_faltando_no_bpc():
    hist = [{"autor": "você", "texto": "Vocês já têm algum laudo ou relatório médico sobre a condição dele?"}]
    e = entrada(["sim tenho"], historico=hist, midias_roteiro={"laudo tem": URL_LAUDO})
    permitidas = {catalogo.normalizar_url(URL_LAUDO)}
    msgs = [{"tipo": "texto", "texto": "Ótimo. Ele já recebe algum benefício?"}]
    assert turno._midia_do_roteiro_faltando(e, BPC, msgs, permitidas, set(), False, False)
    # já enviado, na resposta, fora do roteiro do papel ou outro produto: não dispara
    assert not turno._midia_do_roteiro_faltando(e, BPC, msgs, permitidas, permitidas, False, False)
    assert not turno._midia_do_roteiro_faltando(e, BPC, msgs + [{"tipo": "midia", "url": URL_LAUDO}], permitidas, set(),
                                                False, False)
    assert not turno._midia_do_roteiro_faltando(e, BPC, msgs, set(), set(), False, False)
    assert not turno._midia_do_roteiro_faltando(e, BPC, msgs, permitidas, set(), False, True)
    assert not turno._midia_do_roteiro_faltando(e, SM, msgs, permitidas, set(), False, False)


# ---------------------------------------------------------------- 5. Maternidade
def _sm_com_periodo():
    papeis = ("sdr", "periododegraca", "closer", "contratos", "assinatura", "desqualificado")
    cfg = {p: {"destinos": [d for d in papeis if d != p and d != "assinatura"], "mensagem_troca": FRASES.get(p)}
           for p in papeis}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": "salario-maternidade-v2", "portao_de_fatos": False},
                              "funcoes": {"contrato_zapsign": True}})


async def test_gestante_nao_vai_ao_periodo_de_graca():
    sm = _sm_com_periodo()
    saida = await rodar(["nunca contribui"], [com_destino("periododegraca", "Entendi. Vou ver as datas com você.")] * 2,
                        prod=sm, fatos={"situacao": "gestante"})
    assert "gestante_desqualificada" in codigos(saida) and saida.etapa_depois == "sdr"
    # já com o bebê: a passagem segue
    saida = await rodar(["nunca contribui"], [com_destino("periododegraca", "Entendi. Vou ver as datas com você.")],
                        prod=sm, fatos={"situacao": "ja_nasceu"})
    assert "gestante_desqualificada" not in codigos(saida)


async def test_gestante_desqualificada_nao_recebe_a_negativa():
    saida = await rodar(["nunca contribui"], [com_destino(
        "desqualificado", "Entendi. Como você nunca contribuiu, infelizmente não havia qualidade de segurada.")] * 2,
                        prod=SM, fatos={"situacao": "gestante"})
    assert not any("infelizmente" in t for t in textos(saida)) and saida.etapa_depois != "desqualificado"


@pytest.mark.parametrize("pergunta, fala, grava", [
    ("Só pra confirmar: você nunca trabalhou de carteira assinada, nem foi MEI, certo?", "Isso", None),
    ("Você trabalhou de carteira assinada antes?", "Isso, nunca trabalhei de carteira assinada", None),
    ("Você trabalhava de carteira assinada na época?", "Sim", "clt"),
])
def test_sim_a_pergunta_negativa_nao_grava_a_categoria(pergunta, fala, grava):
    achados = resposta_curta.resolver([{"autor": "você", "texto": pergunta}], [fala], {"vinculo_na_data"}, normalizar)
    assert [a.valor for a in achados if a.chave == "vinculo_na_data"] == ([grava] if grava else [])


# ---------------------------------------------------------------- 6. Idoso
def test_data_de_nascimento_manda_na_idade():
    hist = [{"autor": "você", "texto": "Você tem a data de nascimento completa, com mês e ano?"}]
    e = entrada(["25/04/1970"], historico=hist, prod=IDOSO, fatos={"beneficiario_idade": 63,
                                                                    "beneficiario_relacao": "proprio"})
    saida = turno.Saida(etapa_antes="sdr", etapa_depois="sdr", fatos_depois=dict(e.fatos))
    turno._idade_pela_data(e, IDOSO, saida, [], AGORA.replace(tzinfo=None))
    assert saida.fatos_depois["beneficiario_idade"] == 56
    # no turno seguinte o texto diz 63 de novo: a data guardada manda
    fatos = {**saida.fatos_depois, "beneficiario_idade": 63}
    e2 = entrada(["Tenho 63 anos"], prod=IDOSO, fatos=fatos)
    saida2 = turno.Saida(etapa_antes="sdr", etapa_depois="sdr", fatos_depois=dict(fatos))
    turno._idade_pela_data(e2, IDOSO, saida2, [], AGORA.replace(tzinfo=None))
    assert saida2.fatos_depois["beneficiario_idade"] == 56


def test_data_solta_sem_pergunta_da_data_nao_vale():
    e = entrada(["25/04/1970"], prod=IDOSO, fatos={"beneficiario_idade": 63})
    saida = turno.Saida(etapa_antes="sdr", etapa_depois="sdr", fatos_depois=dict(e.fatos))
    turno._idade_pela_data(e, IDOSO, saida, [], AGORA.replace(tzinfo=None))
    assert saida.fatos_depois["beneficiario_idade"] == 63


@pytest.mark.parametrize("fala, pede", [
    ("São muitos casos, alguns idosos tiveram laudos recusados, outros nem conseguiram marcar a perícia", False),
    ("Pode passar minha mensagem para um advogado especialista em direito Previdenciário?", True),
    ("quero falar com um atendente", True),
    ("Pode me ligar?", True),
    ("Quero falar com um especialista em Auxílio-Acidente", False),
])
def test_pedido_de_pessoa_precisa_de_pedido_no_texto(fala, pede):
    assert turno.pedido_de_pessoa_claro([fala]) is pede


def test_link_solto_nao_e_golpe():
    assert turno._so_link_solto(normalizar("[LINK]"))
    assert turno._so_link_solto(normalizar("https://exemplo.com/abc"))
    assert not turno._so_link_solto(normalizar("recebi esse link do auxílio, é de vocês?"))
    assert not turno._so_link_solto(normalizar("me pediram um pix nesse link"))


# ---------------------------------------------------------------- 7. leves
@pytest.mark.parametrize("texto, barra", [
    ("Recebido, obrigada! Para seguir agora, não precisa mandar mais nada.", True),
    ("Ok, recebido! Ela já recebe algum benefício?", True),
    ("Recebido o seu CPF, obrigada.", False),
    ("O valor recebido por ele conta na renda?", False),
])
def test_recebido_sem_arquivo(texto, barra):
    assert turno._recebeu_sem_arquivo(entrada(["tenho os laudos"]), [texto]) is barra


def test_doutora_vocativo_nao_e_pergunta_de_identidade():
    identidade = dict(turno._SITUACOES)["identidade"]
    assert not identidade.search(normalizar("Doutora boa tarde"))
    assert identidade.search(normalizar("é a doutora?"))
    assert identidade.search(normalizar("você é advogada mesmo?"))
    hist = [{"autor": "você", "texto": "Olá! Me chamo Júlia, sou do atendimento do escritório."}]
    assert turno._apresentou_de_novo(entrada(["Doutora boa tarde"], historico=hist),
                                     ["Aqui é a Júlia, sua assessora do escritório."])


def test_recorte_de_frase_repetida_nao_deixa_balao_quebrado():
    hist = [{"autor": "você", "texto": "Sei que não é a resposta que você esperava."}]
    e = entrada(["ok"], historico=hist, fatos={"nome": "Adriana"})
    saida = turno.Saida(etapa_antes="sdr", etapa_depois="sdr", fatos_depois={"nome": "Adriana"})
    msgs = [{"tipo": "texto", "texto": "Adriana, sei que não é a resposta que você esperava."},
            {"tipo": "texto", "texto": "Alguma dessas informações mudou?"}]
    ficam = turno._sem_frase_repetida(e, saida, msgs)
    assert [m["texto"] for m in ficam] == ["Alguma dessas informações mudou?"]

def test_recorte_de_frase_repetida_nao_deixa_pedaco_de_frase():
    # Paloma ffe1e44f (16/12): "Combinado, Phelipp. Sobre o. Em que dia você consegue continuar por aqui?"
    hist = [{"autor": "você", "texto": "Sobre débito automático, vou confirmar essa possibilidade. Posso começar sua ficha?"}]
    e = entrada(["amanhã continuo"], historico=hist)
    saida = turno.Saida(etapa_antes="closer", etapa_depois="closer")
    msgs = [{"tipo": "texto", "texto": "Combinado, Phelipp. Sobre o débito automático, vou confirmar essa possibilidade. "
                                       "Em que dia você consegue continuar por aqui?"}]
    ficam = turno._sem_frase_repetida(e, saida, msgs)
    assert [m["texto"] for m in ficam] == ["Combinado, Phelipp. Em que dia você consegue continuar por aqui?"]


@pytest.mark.parametrize("primeiro, corta", [
    ("Vamos confirmar juntos todos os dados para garantir que está tudo certinho, tudo bem?", False),
    ("Tudo bem, Maria. A naturalidade a gente deixa pendente por enquanto, tá?", False),
    ("Posso te explicar rapidinho como funciona o BPC?", True),
])
def test_tag_de_permissao_nao_corta_a_resposta(primeiro, corta):
    msgs = [{"tipo": "texto", "texto": primeiro}, {"tipo": "texto", "texto": "*Titular do contrato*\nNome: Maria"}]
    saida = turno.Saida(etapa_antes="contratos", etapa_depois="contratos")
    assert len(turno._para_na_pergunta_de_permissao(saida, msgs, "contratos")) == (1 if corta else 2)
