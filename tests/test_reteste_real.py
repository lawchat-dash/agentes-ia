"""Motor (reteste real com o gpt-4.1-mini, 30/11: Geral, Idoso, Autismo e Maternidade).

1. Contrato com titular menor no BPC geral: a criança nos campos do(a) menor, quem assina em nome/CPF (B0607); "Sim
   doutora pode gerar" confirma o resumo.
2. Titular com 18+ coletado por outra pessoa: os dados do titular adulto (naturalidade, estado civil, profissão,
   filiação) são exigidos, cada um pode ficar pendente (B0749).
3. "Sim/isso" a pergunta negativa grava o "não" do campo (B2184 r26); "Sim" a pergunta de valor não grava o vínculo.
4. Desqualificar por renda sem a conta (B2184 r29); a 2ª tentativa não troca de motivo sem fato.
5. Closer sem honorários não passa para Contratos (B2020); mídias do Closer e do A.3 da Maternidade (C0450 R4).
6. Turno de outro benefício não cobra o vídeo inicial (B0384 R1).
7. Recorte que deixa a resposta sem pergunta retoma a conversa (B0384 R18).
8. Nome de quem recebe não é o nome do lead (B0679 r2); fato repetido não é descartado; buscar_cep só com CEP.
9. Objeção de golpe da busca vetorial só com desconfiança dita (C0458 R5).
Tudo com fakes (ModeloFalso); nenhum dado é de lead real (os nomes e CPFs são de teste).
"""
from __future__ import annotations

import pytest

from app import conhecimento as base
from app.cerebro import catalogo, extrator, resposta_curta, turno
from app.cerebro.extrator import Extracao, FatoExtraido, normalizar
from app.conhecimento_indice import Busca
from app.contrato import dados as cdados
from tests.test_bateria_real import IDOSO, com_destino, rodar
from tests.test_noite_motor_4 import BPC, SM, codigos, entrada, extrai, produto, resposta, textos, tipos

GERAL = produto("bpc-loas-geral-v2")
CPF_FILHO, CPF_MAE = "652.340.563-09", "573.126.852-50"
URL_VIDEO = "https://midia.invalid/roteiro/video-inicial.mp4"
URL_EXPLICA = "https://midia.invalid/roteiro/explicando-beneficio.ogg"
URL_HONORARIOS = "https://midia.invalid/roteiro/honorarios-bpc.ogg"
URL_LEI = "https://midia.invalid/roteiro/mudanca-na-lei.mp4"
ENDERECO = {"endereco": "Rua das Paineiras", "numero_casa": "263", "bairro": "Jardim Planalto", "cidade": "Campinas",
            "uf": "SP", "cep": "13015-904"}
RESUMO = ("*Titular do contrato*\nNome: Sebastião Ribeiro Lima\nCPF: 652.340.563-09\nData de nascimento: 11/02/2015\n"
          "Endereço: Rua das Paineiras, nº 263, bairro Jardim Planalto, Campinas/SP, CEP 13015-904\n"
          "*Representante legal*\nNome: Cláudia Regina Nunes\nVínculo: Mãe\nCPF: 573.126.852-50\nEstado civil: Casada\n"
          "Profissão: Diarista")


def _realocar(balões, fatos, *extraidos, prod=GERAL, etapa="contratos"):
    hist = [{"autor": "você", "texto": b} for b in balões]
    e = entrada(["x"], etapa=etapa, prod=prod, fatos=fatos, historico=hist)
    extracao = Extracao(fatos=[FatoExtraido(c, v, v) for c, v in extraidos])
    saida = turno.Saida(etapa_antes=etapa, etapa_depois=etapa, fatos_depois=dict(fatos))
    turno._dados_da_crianca_pela_pergunta(e, prod, extracao, saida)
    return {f.chave: f.valor for f in extracao.fatos}


# ---------------------------------------------------------------- 1. contrato do menor no BPC geral (B0607)
def test_contrato_do_menor_no_bpc_geral_titular_sebastiao_e_representante_claudia():
    fatos = {"beneficiario_relacao": "filho"}
    fatos.update(_realocar(["Excelente! Agora vou te pedir os dados para o contrato, que fica no nome de quem vai receber "
                            "o benefício. Qual é o nome completo dessa pessoa, do jeito que está no documento?"],
                           fatos, ("nome_completo", "Sebastião Ribeiro Lima")))
    assert fatos.get("nome_menor") == "Sebastião Ribeiro Lima" and "nome_completo" not in fatos
    fatos.update(_realocar(["Certo, Sebastião. Agora me passa o CPF dele, por favor."], fatos, ("cpf", CPF_FILHO)))
    assert fatos.get("cpf_menor") == CPF_FILHO and "cpf" not in fatos
    fatos.update({"beneficiario_idade": 11, **ENDERECO})
    fatos.update(_realocar(["Sebastião, agora preciso dos dados de quem vai assinar como responsável pelo Sebastião, "
                            "que é menor de idade.", "Me passa o nome completo dessa pessoa, por favor."],
                           fatos, ("nome_completo", "Cláudia Regina Nunes")))
    fatos.update(_realocar(["Cláudia, qual o CPF do Sebastião, por favor?"], fatos, ("cpf", CPF_FILHO)))
    fatos.update(_realocar(["Agora, me passa o CPF completo do responsável que vai assinar o contrato, por favor."],
                           fatos, ("cpf", CPF_MAE)))
    dados, erros = cdados.validar_dados(cdados.dados_dos_fatos(fatos), "5519913274751", fatos=fatos)
    assert erros == []
    assert (dados["nome"], dados["cpf"]) == ("Cláudia Regina Nunes", CPF_MAE)
    assert (dados["nomecompletomenor"], dados["cpfdomenor"]) == ("Sebastião Ribeiro Lima", CPF_FILHO)
    # o resumo real + "Sim doutora pode gerar" confirma
    hist = [{"autor": "você", "texto": "Cláudia, vamos confirmar juntos todos os dados?"}, {"autor": "você", "texto": RESUMO},
            {"autor": "você", "texto": "Está tudo correto? Posso gerar o contrato?"}]
    e = entrada(["Sim doutora pode gerar"], etapa="contratos", prod=GERAL, fatos=fatos, historico=hist)
    saida = turno.Saida(etapa_antes="contratos", etapa_depois="contratos", fatos_depois=dict(fatos))
    assert turno._lead_confirmou_dados(e, saida)


def test_adulto_no_bpc_geral_nao_vai_para_os_campos_do_menor():
    fatos = {"beneficiario_relacao": "proprio"}
    assert _realocar(["O contrato fica no nome de quem vai receber o benefício. Qual é o seu nome completo?"], fatos,
                     ("nome_completo", "Cláudia Regina Nunes")) == {"nome_completo": "Cláudia Regina Nunes"}
    assert _realocar(["Qual é o nome completo de quem vai receber o benefício?"], {"beneficiario_idade": 40},
                     ("nome_completo", "Cláudia Regina Nunes")) == {"nome_completo": "Cláudia Regina Nunes"}


def test_nome_da_crianca_gravado_antes_nao_se_perde():
    fatos = {"beneficiario_idade": 11, "beneficiario_relacao": "filho", "nome_completo": "Sebastião Ribeiro Lima"}
    novos = _realocar(["Agora me passa o nome completo do responsável que vai assinar, por favor?"], fatos,
                      ("nome_completo", "Cláudia Regina Nunes"))
    assert novos == {"nome_completo": "Cláudia Regina Nunes", "nome_menor": "Sebastião Ribeiro Lima"}
    # a mesma pessoa corrigindo o nome: nada muda de lugar
    assert "nome_menor" not in _realocar(["Agora me passa o nome completo do responsável que vai assinar?"], fatos,
                                         ("nome_completo", "Sebastião Ribeiro Lima"))


@pytest.mark.parametrize("fala, sim", [("Sim doutora pode gerar", True), ("pode gerar sim doutor", True),
                                       ("doutora", False), ("não doutora, falta o RG", False)])
def test_sim_com_vocativo_confirma(fala, sim):
    normal = normalizar(fala)
    assert (turno._e_um_sim(normal) and not turno._NAO_CONFIRMA.search(normal)) is sim


# ---------------------------------------------------------------- 2. titular adulto (B0749)
def test_titular_adulto_coletado_pela_mae_exige_os_dados_do_titular():
    brutos = {"nome": "Maria Eduarda Costa", "cpf": CPF_FILHO, "endereco": "Rua A", "numero": "1", "bairro": "Centro",
              "cidade": "Campinas", "estado": "SP", "cep": "13015-904"}
    fatos = {"beneficiario_idade": 19, "beneficiario_relacao": "filho"}
    _, erros = cdados.validar_dados(brutos, "5519999999999", fatos=fatos)
    assert {e.campo for e in erros} == set(cdados.CAMPOS_DO_TITULAR_ADULTO)
    # "não sei" vira pendente e não trava
    _, erros = cdados.validar_dados(brutos, "5519999999999",
                                    fatos={**fatos, "_campos_sem_resposta": ["naturalidade", "filiacao"]})
    assert {e.campo for e in erros} == {"nacionalidade", "estado_civil", "profissao"}
    completo = {**brutos, "nacionalidade": "brasileira", "naturalidade": "Campinas/SP", "estado_civil": "solteira",
                "profissao": "estudante", "filiacao": "Adriana Costa e José Costa"}
    assert cdados.validar_dados(completo, "5519999999999", fatos=fatos)[1] == []
    # o próprio adulto conversando: como antes
    assert cdados.validar_dados(brutos, "5519999999999", fatos={"beneficiario_idade": 19,
                                                                  "beneficiario_relacao": "proprio"})[1] == []


def test_titular_adulto_no_modelo_infantil_nao_pede_o_menor():
    brutos = {"nome": "Maria Eduarda Costa", "cpf": CPF_FILHO, "endereco": "Rua A", "numero": "1", "bairro": "Centro",
              "cidade": "Campinas", "estado": "SP", "cep": "13015-904", "nacionalidade": "brasileira",
              "naturalidade": "Campinas", "estado_civil": "solteira", "profissao": "estudante", "filiacao": "Adriana"}
    obrigatorios = cdados.OBRIGATORIOS_PADRAO + ("nomecompletomenor", "cpfdomenor")
    _, erros = cdados.validar_dados(brutos, "5519999999999", obrigatorios, fatos={"beneficiario_idade": 19})
    assert erros == []


def test_nao_sei_a_naturalidade_fica_pendente():
    hist = [{"autor": "você", "texto": "E qual é a naturalidade dela, a cidade onde ela nasceu?"}]
    assert turno._campo_sem_resposta_agora(entrada(["não sei informar agora"], historico=hist)) == "naturalidade"
    hist = [{"autor": "você", "texto": "Qual é a data de nascimento dela?"}]
    assert turno._campo_sem_resposta_agora(entrada(["não sei"], historico=hist)) == "data_nascimento"


# ---------------------------------------------------------------- 3. polaridade (B2184 r26 e r29, B2020)
@pytest.mark.parametrize("pergunta, fala, chave, valor", [
    ("Você não tem advogado cuidando desse pedido do BPC para o seu filho, correto?", "Isso", "tem_advogado_no_caso", "nao"),
    ("Você não tem advogado cuidando desse pedido, correto?", "Sim", "tem_advogado_no_caso", "nao"),
    ("Você não tem advogado cuidando desse pedido, correto?", "Não", "tem_advogado_no_caso", "nao"),
    ("Você já tem advogado cuidando desse pedido do BPC?", "Sim", "tem_advogado_no_caso", "sim"),
    ("Você já tem advogado cuidando desse pedido do BPC?", "Não", "tem_advogado_no_caso", "nao"),
    ("Hoje não cai nenhum benefício do INSS para ele, certo?", "Isso", "recebe_beneficio", "nenhum"),
    ("Ele recebe algum benefício do INSS ou não?", "Sim", "recebe_beneficio", None),
    ("Você recebe R$ 1.810 por mês no seu trabalho registrado, certo?", "Sim", "vinculo_na_data", None),
    ("Você trabalhava de carteira assinada na época?", "Sim", "vinculo_na_data", "clt"),
    ("Conseguiu entender certinho como funciona a perícia?", "Sim, entendi. Obrigada", "auxilio_doenca", None),
])
def test_sim_a_pergunta_negativa_grava_o_nao_do_campo(pergunta, fala, chave, valor):
    aceitas = {"tem_advogado_no_caso", "recebe_beneficio", "vinculo_na_data", "auxilio_doenca"}
    achados = resposta_curta.resolver([{"autor": "você", "texto": pergunta}], [fala], aceitas, normalizar)
    assert [a.valor for a in achados if a.chave == chave] == ([valor] if valor else [])


# ---------------------------------------------------------------- 4. desqualificação por renda (B2184 r29)
RENDA_ACIMA = "Com base nisso, a renda da sua casa está acima do limite para o BPC, então não vamos conseguir seguir."


async def test_renda_por_pessoa_dentro_do_limite_nao_desqualifica():
    fatos = {"renda_total_reais": 1810, "pessoas_na_casa": 3, "tem_advogado_no_caso": "nao"}
    saida = await rodar(["Sim"], [com_destino("desqualificado", RENDA_ACIMA)] * 2, prod=GERAL, fatos=fatos)
    assert "renda_nao_desqualifica" in codigos(saida)
    assert saida.etapa_depois != "desqualificado" and "desqualificacao_recusada" in tipos(saida)
    assert not any("acima do limite" in t for t in textos(saida))
    orientacao = next(r["orientacao"] for t in saida.reprovacoes for r in t if r["codigo"] == "renda_nao_desqualifica")
    assert "603,33" in orientacao


async def test_renda_sem_a_conta_nao_desqualifica_e_renda_alta_segue():
    saida = await rodar(["Sim"], [com_destino("desqualificado", RENDA_ACIMA)] * 2, prod=GERAL)
    assert "renda_nao_desqualifica" in codigos(saida)
    fatos = {"renda_total_reais": 6000, "pessoas_na_casa": 2, "gastos_condicao_reais": 100}
    saida = await rodar(["Sim"], [com_destino("desqualificado", RENDA_ACIMA)] * 2, prod=GERAL, fatos=fatos)
    assert "renda_nao_desqualifica" not in codigos(saida)


async def test_segunda_tentativa_nao_troca_de_motivo_sem_fato():
    primeira = com_destino("desqualificado", "Você mencionou que tem advogado cuidando desse pedido, então não vamos "
                                             "conseguir seguir.")
    segunda = com_destino("desqualificado", "Como você já recebe o BPC, não vamos conseguir seguir com esse pedido.")
    saida = await rodar(["Sim"], [primeira, segunda], prod=GERAL)
    assert "motivo_trocado" in codigos(saida) and saida.etapa_depois != "desqualificado"
    # com o fato que sustenta o novo motivo, a troca vale
    assert turno._motivo_trocado(GERAL, turno.Saida(fatos_depois={"recebe_beneficio": "bpc"}), [
        turno._Tentativa(primeira, [{"tipo": "texto", "texto": primeira["mensagens"][0]["texto"]}], "desqualificado",
                         [], [], {})], "desqualificado", [segunda["mensagens"][0]["texto"]]) is None


# ---------------------------------------------------------------- 5. Closer e A.3
def _closer(novas, historico=None, midias=None):
    return dict(etapa="closer", prod=BPC, historico=historico, midias_roteiro=midias or {"honorarios bpc": URL_HONORARIOS},
                instrucao=f"ETAPA 1: {URL_EXPLICA}\nETAPA 3 (honorários): {URL_HONORARIOS}")


async def test_closer_nao_passa_para_contratos_sem_os_honorarios():
    passa = com_destino("contratos", "Perfeito! Vamos avançar para a formalização.")
    saida = await rodar(["Sim, faz sentido. Quero seguir com vocês"], [passa, passa], **_closer([]))
    assert "honorarios_antes_de_contratos" in codigos(saida) and saida.etapa_depois == "closer"
    assert any(m.get("tipo") == "midia" and m.get("url") == URL_HONORARIOS for m in saida.mensagens)
    assert "contratos_sem_honorarios" in tipos(saida)


async def test_closer_com_os_honorarios_no_historico_passa():
    hist = [{"autor": "você", "texto": URL_HONORARIOS},
            {"autor": "você", "texto": "Conseguiu entender certinho as condições dos honorários?"}]
    passa = com_destino("contratos", "Perfeito! Vamos avançar para a formalização.")
    saida = await rodar(["Entendi, quero seguir"], [passa, passa], **_closer([], historico=hist))
    assert "honorarios_antes_de_contratos" not in codigos(saida)


def test_midias_do_closer():
    permitidas = {catalogo.normalizar_url(URL_EXPLICA), catalogo.normalizar_url(URL_HONORARIOS)}
    midias = {"explicando o beneficio": URL_EXPLICA, "honorarios bpc": URL_HONORARIOS}
    msgs = [{"tipo": "texto", "texto": "O BPC é um benefício de um salário mínimo. Fez sentido?"}]
    hist = [{"autor": "você", "texto": "Maravilha! Posso te explicar rapidinho como funciona o BPC?"}]
    e = entrada(["sim, e quanto custa?"], etapa="closer", historico=hist, midias_roteiro=midias)
    assert "explica o benefício" in turno._midia_do_roteiro_faltando(e, BPC, msgs, permitidas, set(), False, False,
                                                                     etapa="closer")
    # explicação já enviada e a pergunta foi dos honorários
    hist = [{"autor": "você", "texto": "Posso te explicar como funcionam os honorários do escritório?"}]
    e = entrada(["pode"], etapa="closer", historico=hist, midias_roteiro=midias)
    explica = {catalogo.normalizar_url(URL_EXPLICA)}
    assert "honorários" in turno._midia_do_roteiro_faltando(e, BPC, msgs, permitidas, explica, False, False,
                                                            etapa="closer")
    # tudo enviado: nada falta
    assert not turno._midia_do_roteiro_faltando(e, BPC, msgs, permitidas, permitidas, False, False, etapa="closer")


def test_midia_do_a3_da_maternidade():
    permitidas = {catalogo.normalizar_url(URL_LEI)}
    msgs = [{"tipo": "texto", "texto": "Com uma única guia paga antes do parto, dá para pedir o salário-maternidade."},
            {"tipo": "texto", "texto": "Hoje você tem algum advogado cuidando desse salário-maternidade?"}]
    e = entrada(["Estou desempregada nunca trabalhei de carteira assinada"], prod=SM, midias_roteiro={"mudanca na lei": URL_LEI})
    assert turno._midia_do_roteiro_faltando(e, SM, msgs, permitidas, set(), False, False, fatos={"situacao": "gestante"})
    assert not turno._midia_do_roteiro_faltando(e, SM, msgs, permitidas, set(), False, False, fatos={"situacao": "perda"})
    assert not turno._midia_do_roteiro_faltando(e, SM, msgs, permitidas, permitidas, False, False,
                                                fatos={"situacao": "gestante"})


# ---------------------------------------------------------------- 6. outro benefício (B0384 R1)
async def test_abertura_de_outro_beneficio_nao_cobra_o_video_inicial():
    kwargs = dict(prod=IDOSO, historico=[{"autor": "lead", "texto": "oi"}], midias_roteiro={"video inicial": URL_VIDEO},
                  instrucao=f"Abertura: {URL_VIDEO}")
    certa = resposta("O escritório também cuida de auxílio-acidente.", "Quando você sofreu o acidente?")
    saida = await rodar(["Olá, vim pelo anúncio. Gostaria de saber mais do auxílio acidente."], [certa, certa], **kwargs)
    assert "midia_do_roteiro_faltando" not in codigos(saida)
    saida = await rodar(["Oi, quero saber do BPC do idoso"], [resposta("Oi! O benefício seria para você?")] * 2, **kwargs)
    assert "midia_do_roteiro_faltando" in codigos(saida)


# ---------------------------------------------------------------- 7. recorte sem pergunta (B0384 R18)
async def test_recorte_que_tira_a_pergunta_retoma_a_conversa():
    hist = [{"autor": "você", "texto": "Você já tem advogado cuidando desse pedido do BPC?"}, {"autor": "lead", "texto": "Não"},
            {"autor": "você", "texto": "Quem mais mora com você além de você mesmo?"}]
    barrada = resposta("Entendi que você mora sozinho.", "Você já tem advogado cuidando desse pedido do BPC?")
    saida = await rodar(["Ninguém, moro sozinho"], [barrada, barrada], prod=IDOSO, historico=hist,
                        fatos={"tem_advogado_no_caso": "nao"})
    assert "pergunta_de_dado_informado" in codigos(saida)
    enviado = textos(saida)
    assert not any("advogado" in t for t in enviado) and "?" in enviado[-1]
    assert not any(t.startswith("Entendi") for t in enviado)      # 09/12: o eco "Entendi que..." sozinho sai


def test_pergunta_de_reserva_no_contrato_pede_o_proximo_dado():
    e = entrada(["ok"], etapa="contratos")
    saida = turno.Saida(etapa_antes="contratos", etapa_depois="contratos",
                        fatos_depois={"nome_completo": "Cláudia Regina Nunes", **ENDERECO})
    assert "CPF" in turno._pergunta_de_reserva(e, saida, True, True)
    assert turno._pergunta_de_reserva(e, saida, False, False) == turno.TEXTO_SEM_O_BARRADO


# ---------------------------------------------------------------- 8. nome de quem recebe (B0679)
async def test_nome_dele_vai_para_o_beneficiario_e_nao_e_vocativo():
    hist = [{"autor": "você", "texto": "Entendi, o benefício seria para o seu filho. E qual o nome dele?"}]
    saida = await rodar(["Sebastião Ribeiro Lima"], [resposta("Sinto muito, Sebastião. O pedido foi negado?")] * 2,
                        prod=GERAL, historico=hist, extracao=extrai(("nome", "Sebastião Ribeiro Lima",
                                                                     "Sebastião Ribeiro Lima")))
    assert saida.fatos_depois.get("beneficiario_nome") == "Sebastião Ribeiro Lima" and not saida.fatos_depois.get("nome")
    assert not any("Sebastião" in t for t in textos(saida))
    # a pergunta pelo nome de quem conversa: segue sendo o nome do lead
    hist = [{"autor": "você", "texto": "E qual é o seu nome?"}]
    saida = await rodar(["Luciana"], [resposta("Prazer, Luciana! O benefício é para quem?")] * 2, prod=GERAL,
                        historico=hist, extracao=extrai(("nome", "Luciana", "Luciana")))
    assert saida.fatos_depois.get("nome") == "Luciana" and "beneficiario_nome" not in saida.fatos_depois


def test_vocativo_com_o_nome_do_filho_vira_o_nome_do_lead():
    fatos = {"beneficiario_nome": "Sebastião Ribeiro Lima", "nome": "Luciana"}
    msgs = [{"tipo": "texto", "texto": "Sinto muito pela negativa, Sebastião. Isso não quer dizer que não dá."},
            {"tipo": "texto", "texto": "Sebastião, agora me passa o CPF do Sebastião, por favor."}]
    ficam = [m["texto"] for m in turno._sem_vocativo_de_quem_recebe(msgs, fatos)]
    assert ficam == ["Sinto muito pela negativa, Luciana. Isso não quer dizer que não dá.",
                     "Luciana, agora me passa o CPF do Sebastião, por favor."]
    sem_nome = [m["texto"] for m in turno._sem_vocativo_de_quem_recebe(msgs, {"beneficiario_nome": "Sebastião Lima"})]
    assert sem_nome == ["Sinto muito pela negativa. Isso não quer dizer que não dá.",
                        "Agora me passa o CPF do Sebastião, por favor."]
    assert turno._primeiro_nome({"nome_completo": "Sebastião Ribeiro Lima", "nome_menor": "Sebastião Ribeiro Lima"}) == ""


def test_fato_repetido_com_trecho_antigo_nao_e_descartado():
    prod = BPC.para_o_papel("contratos", "")
    dados = {"fatos": [{"chave": "tem_advogado_no_caso", "valor": "nao", "trecho": "Não doutora"}]}
    extracao = extrator.conferir(dados, ["13/07/2020"], {"tem_advogado_no_caso": "nao"}, prod)
    assert extracao.rejeitados == [] and extracao.fatos == []
    # valor novo sem o trecho: continua descartado
    extracao = extrator.conferir(dados, ["13/07/2020"], {"tem_advogado_no_caso": "sim"}, prod)
    assert [r["motivo"] for r in extracao.rejeitados] == ["trecho_nao_encontrado"]


@pytest.mark.parametrize("fala, busca", [("13/07/2020", False), ("13015-904", True)])
async def test_buscar_cep_so_com_cep_na_mensagem(fala, busca):
    hist = [{"autor": "você", "texto": "Qual é a data de nascimento do Sebastião?"}]
    pedido = {**resposta("Agora me passa o CEP da casa, por favor?"), "ferramenta": "buscar_cep"}
    saida = await rodar([fala], [pedido, pedido], etapa="contratos", historico=hist)
    assert (saida.contexto["catalogo"]["ferramenta"] == "buscar_cep") is busca
    assert ("buscar_cep_sem_cep" in tipos(saida)) is not busca


# ---------------------------------------------------------------- 9. objeção de golpe só com desconfiança (C0458 R5)
def _busca():
    return Busca(consultou=True, modo="vetor", trechos=[
        base.Trecho(documento="objecoes", texto="Mostre os dados do escritório.", fonte="objecao",
                    titulo="Tenho medo de golpe: já me mostraram CNPJ"),
        base.Trecho(documento="faq", texto="Trabalho sem registro também conta.", fonte="faq",
                    titulo="Trabalho informal conta?")])


@pytest.mark.parametrize("fala, ficam", [("trabalho numa loja virtual sem CNPJ", 1), ("isso é golpe?", 2)])
def test_objecao_de_golpe_so_com_desconfianca(fala, ficam):
    busca = _busca()
    saida = turno.Saida(etapa_antes="sdr", etapa_depois="sdr")
    turno._sem_objecao_de_golpe(busca, entrada([fala], prod=SM), saida)
    assert len(busca.trechos) == ficam
    assert ("objecao_de_golpe_fora" in tipos(saida)) is (ficam == 1)
