"""Plano do motor (noite), grupo 3: BPC e Salário-Maternidade.

Renda e grupo familiar, de quem é o benefício, benefício parado, atrasados do BPC, dois beneficiários, contrato manual,
idade pela data de nascimento, prazo de 5 anos, idade da mãe, parto próximo, advogado que o lead quer trocar e o
glossário do extrator. Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import auditor, catalogo, contexto, extrator, sinais, turno
from app.modelo import ModeloFalso

AGORA = datetime(2026, 11, 29, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
PAPEIS = ("sdr", "closer", "contratos", "assinatura", "desqualificado")
FRASES = {"closer": "Maravilha! Nós podemos te ajudar no seu caso.",
          "contratos": "Perfeito! Agora vou pegar os seus dados para o contrato.",
          "desqualificado": "Analisei com atenção o que você nos contou e você não se enquadra nos critérios."}


def produto(slug="bpc-loas-autismo-v2"):
    cfg = {p: {"destinos": [d for d in PAPEIS if d != p and d != "assinatura"], "mensagem_troca": FRASES.get(p)}
           for p in PAPEIS}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": False},
                              "funcoes": {"contrato_zapsign": True}})


BPC = produto()
IDOSO = produto("bpc-loas-idoso-v2")
SM = produto("salario-maternidade-v2")
AUXILIO = produto("auxilio-acidente-v2")


def extrai(*fatos, sinais_=()):
    return {"fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos], "sinais": list(sinais_),
            "intencoes": {}}


def resposta(*textos, transferir="", notificacao=""):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": transferir, "ferramenta": "",
            "notificacao": notificacao}


def entrada(novas, etapa="sdr", prod=None, fatos=None, historico=None, **extra):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas),
                         produto=prod or BPC, instrucoes={etapa: "Siga o roteiro do papel."}, agora=AGORA,
                         fatos=dict(fatos or {}), modelo_extrator="gpt-4.1-mini",
                         historico=list(historico or [{"autor": "você", "texto": "Como posso te ajudar?"}]), **extra)


def ia(*textos):
    return [{"autor": "você", "texto": t} for t in textos]


def conteudos(modelo):
    return [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"]


def codigos(saida):
    return {r["codigo"] for tentativa in saida.reprovacoes for r in tentativa}


def pela_pergunta(historico, novas, *fatos, prod=None, conhecidos=None, sinais_=()):
    prod = prod or BPC
    textos = list(novas) + [m["texto"] for m in historico if m["autor"] == "lead"]
    extracao = extrator.conferir(extrai(*fatos, sinais_=sinais_), textos, conhecidos or {}, prod)
    return extrator.pela_pergunta(extracao, historico, list(novas), conhecidos or {}, prod)


def gravados(extracao):
    return {f.chave: f.valor for f in extracao.fatos}


# ---------------------------------------------------------------- BPC P06 / Idoso P01 / Autismo P05: grupo e renda
def test_renda_que_qualifica_continua_qualificando():
    linha = turno._linha_da_renda_bpc(BPC, {"renda_total_reais": 1621, "pessoas_na_casa": 4})
    assert "QUALIFICA" in linha and turno.FRASE_MORADOR_A_ESCLARECER in linha


async def test_renda_a_conferir_nao_diz_acima_nem_gastos_e_a_trava_nao_age():
    fatos = {"renda_total_reais": 2500, "pessoas_na_casa": 2, "renda_a_conferir": "sim"}
    linha = turno._linha_da_renda_bpc(BPC, fatos)
    assert "acima" not in linha and "gastos" not in linha and "a equipe confere" in linha
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": resposta("Vou pedir para a equipe conferir a renda. Pode ser?",
                                            notificacao="analise_humana")})
    saida = await turno.processar(modelo, entrada(["meu marido é aposentado"], fatos=fatos))
    assert "renda_bpc_qualifica" not in codigos(saida)
    assert turno.LINHA_RENDA_A_CONFERIR in conteudos(modelo)[0]


def test_sem_pessoas_na_casa_nao_ha_faixa():
    assert turno._linha_da_renda_bpc(BPC, {"renda_total_reais": 1621}) is None


async def test_morador_fora_do_grupo_pede_confirmacao():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi. Quem mais mora com vocês?")})
    await turno.processar(modelo, entrada(["moro com minha mãe e meu sobrinho"]))
    assert turno.LINHA_MORADORES_FORA_DO_GRUPO in conteudos(modelo)[0]
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi. Quem mais mora com vocês?")})
    await turno.processar(modelo, entrada(["moro com meu marido e meus dois filhos"]))
    assert turno.LINHA_MORADORES_FORA_DO_GRUPO not in conteudos(modelo)[0]


def test_guias_do_grupo_familiar_e_da_renda():
    guia = catalogo.GUIA_DA_QUALIFICACAO
    assert "GRUPO FAMILIAR" in guia["pessoas_na_casa"] and "cuidador" in guia["pessoas_na_casa"]
    assert "BRUTO" in guia["renda_total_reais"] and "Auxílio Gás" in guia["renda_total_reais"]
    assert "§14" in guia["renda_total_reais"]                    # a regra que já estava fica como está
    assert {"renda_a_conferir", "moradores_fora_do_grupo"} <= set(BPC.fatos_de_qualificacao)


# ---------------------------------------------------------------- BPC P08 / P27 / P33: de quem é o benefício
def test_aposentar_o_filho_pelo_loas_nao_e_beneficio_nem_outro_beneficio():
    fala = "como faço pra aposentar meu filho pelo LOAS?"
    extracao = pela_pergunta(ia("Como posso te ajudar?"), [fala], ("recebe_beneficio", "aposentadoria", fala),
                             sinais_=["outro_beneficio"])
    assert "recebe_beneficio" not in gravados(extracao)
    assert "outro_beneficio" not in extracao.sinais


def test_quem_ja_e_aposentado_fica_com_a_aposentadoria():
    fala = "quero me aposentar, mas já sou aposentado por invalidez"
    extracao = pela_pergunta(ia("Como posso te ajudar?"), [fala], ("recebe_beneficio", "aposentadoria", fala))
    assert gravados(extracao)["recebe_beneficio"] == "aposentadoria"


async def test_beneficio_em_primeira_pessoa_fica_a_confirmar():
    fala = "eu já recebo o BPC"
    modelo = ModeloFalso({"extrator": extrai(("recebe_beneficio", "bpc", fala)),
                          "etapa": resposta("Esse benefício é no nome do Pedro ou de outra pessoa da casa? É BPC, "
                                            "aposentadoria, pensão ou o Bolsa Família?")})
    saida = await turno.processar(modelo, entrada([fala], etapa="closer", fatos={"beneficiario_relacao": "filho"}))
    conteudo = conteudos(modelo)[0]
    assert saida.fatos_depois["recebe_beneficio"] == "bpc"                 # gravado, não descartado
    assert saida.fatos_depois[turno.MARCA_BENEFICIO_A_CONFIRMAR] is True
    assert turno.LINHA_BENEFICIO_DE_QUEM in conteudo
    assert "o que desqualifica o caso pelo roteiro" not in conteudo        # nada de confirmar para desqualificar
    assert catalogo.motivo_de_desqualificar(BPC.config, saida.fatos_depois) is None
    assert turno.MARCA_BENEFICIO_A_CONFIRMAR == catalogo.MARCA_BENEFICIO_A_CONFIRMAR


async def test_a_resposta_tira_a_marca_e_o_motivo_volta():
    historico = [{"autor": "lead", "texto": "eu já recebo o BPC"}] + ia(
        "Esse benefício é no nome do Pedro ou de outra pessoa da casa? É BPC, aposentadoria, pensão ou o Bolsa Família?")
    fatos = {"beneficiario_relacao": "filho", "recebe_beneficio": "bpc", turno.MARCA_BENEFICIO_A_CONFIRMAR: True}
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Só pra eu não errar: ele já recebe o BPC hoje?")})
    saida = await turno.processar(modelo, entrada(["é no nome dele"], etapa="closer", fatos=fatos, historico=historico))
    assert not saida.fatos_depois[turno.MARCA_BENEFICIO_A_CONFIRMAR]
    assert catalogo.motivo_de_desqualificar(BPC.config, saida.fatos_depois) == ("recebe_beneficio", "bpc")
    assert "Você pediu para o lead confirmar" in conteudos(modelo)[0]
    assert turno.LINHA_BENEFICIO_DE_QUEM not in conteudos(modelo)[0]


async def test_bpc_do_irmao_e_nenhum():
    fala = "o irmão dele recebe BPC"
    assert "BPC de irmão ou da mãe = nenhum" in catalogo.GUIA_DA_QUALIFICACAO["recebe_beneficio"]
    modelo = ModeloFalso({"extrator": extrai(("recebe_beneficio", "nenhum", fala)),
                          "etapa": resposta("Entendi. Quantas pessoas moram com vocês?")})
    saida = await turno.processar(modelo, entrada([fala], fatos={"beneficiario_relacao": "filho"}))
    assert saida.fatos_depois["recebe_beneficio"] == "nenhum"
    assert not saida.fatos_depois.get(turno.MARCA_BENEFICIO_A_CONFIRMAR)


def test_textos_do_bpc_com_outro_nome():
    assert "aposentar meu filho" in sinais.DESCRICAO_DOS_SINAIS["outro_beneficio"]
    assert "o BPC não é aposentadoria" in catalogo.REGRA_BPC
    assert "\"Quero me aposentar\"" in catalogo.GUIA_DA_QUALIFICACAO["recebe_beneficio"]


# ---------------------------------------------------------------- BPC P04: benefício parado e atrasados
def test_beneficio_cessado_e_parado_e_nao_desqualifica():
    fala = "meu benefício foi cessado"
    fatos = gravados(pela_pergunta(ia("Hoje ele recebe algum benefício?"), [fala],
                                   ("recebe_beneficio", "beneficio_parado", fala)))
    assert fatos["recebe_beneficio"] == "beneficio_parado"
    assert catalogo.motivo_de_desqualificar(BPC.config, fatos) is None
    assert "beneficio_parado" not in turno._JA_DESQUALIFICA_NO_BPC["recebe_beneficio"]


async def test_bpc_com_atrasados_nao_desqualifica_nem_no_closer():
    assert catalogo.motivo_de_desqualificar(BPC.config, {"recebe_beneficio": "bpc",
                                                         "bpc_ativo_assunto": "atrasados"}) is None
    fala = "ele já recebe o BPC, quero ver os atrasados"
    modelo = ModeloFalso({"extrator": extrai(("recebe_beneficio", "bpc", fala), ("bpc_ativo_assunto", "atrasados", fala)),
                          "etapa": resposta("Entendi! Desde quando ele recebe?")})
    await turno.processar(modelo, entrada([fala], etapa="closer", fatos={"beneficiario_relacao": "filho"}))
    assert "o que desqualifica o caso pelo roteiro" not in conteudos(modelo)[0]


def test_bpc_sozinho_continua_desqualificando():
    assert catalogo.motivo_de_desqualificar(BPC.config, {"recebe_beneficio": "bpc"}) == ("recebe_beneficio", "bpc")
    # A anulação dos atrasados vale só para o BPC: aposentadoria segue desqualificando.
    assert catalogo.motivo_de_desqualificar(BPC.config, {"recebe_beneficio": "aposentadoria",
                                                         "bpc_ativo_assunto": "atrasados"}) is not None


async def test_beneficio_parado_com_renda_que_qualifica_ganha_a_trava():
    fatos = {"renda_total_reais": 1000, "pessoas_na_casa": 4, "recebe_beneficio": "beneficio_parado"}
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": resposta("Vou pedir para a equipe olhar. Pode ser?", notificacao="analise_humana")})
    saida = await turno.processar(modelo, entrada(["tá bom"], fatos=fatos))
    assert "renda_bpc_qualifica" in codigos(saida)


# ---------------------------------------------------------------- BPC P13 / Autismo P09: valor de programa social
@pytest.mark.parametrize("historico, fala, valor, trecho, grava", [
    (ia("Quanto entra de renda na casa por mês?"), "recebo bolsa família, somente... recebo 600", 600, "recebo 600", False),
    (ia("Quanto entra de renda na casa por mês?"), "uns 103 por cabeça no CAD único", 103, "uns 103 por cabeça", False),
    (ia("Quanto entra por mês?"), "300 e pouco", 300, "300 e pouco", True),
    (ia("Quanto vem do Bolsa Família?"), "600", 600, "600", False),
    (ia("Quanto entra de renda na casa por mês?"), "pago o carnê do INSS de 150", 150, "pago o carnê do INSS de 150", False),
])
def test_valor_de_programa_social_nao_vira_renda(historico, fala, valor, trecho, grava):
    fatos = gravados(pela_pergunta(historico, [fala], ("renda_total_reais", valor, trecho)))
    assert ("renda_total_reais" in fatos) is grava


def test_gastos_ja_ditos_nao_sao_perguntados_de_novo():
    linha = turno._linha_da_renda_bpc(BPC, {"renda_total_reais": 3800, "pessoas_na_casa": 4,
                                            "gastos_condicao_reais": 400})
    assert "não pergunte de novo" in linha and "R$ 400" in linha
    assert "\"300 e pouco\" = 300" in catalogo.GUIA_DA_QUALIFICACAO["renda_total_reais"]


# ---------------------------------------------------------------- BPC P18 / P22 / Idoso P02: dois beneficiários
async def test_dois_beneficiarios_avisa_a_equipe_uma_vez_sem_pausar():
    fala = "o irmão dele também tem TDAH, 9 anos"
    modelo = ModeloFalso({"extrator": extrai(("outros_beneficiarios", "irmão, 9 anos, TDAH", fala)),
                          "etapa": resposta("Dá para ver o caso de cada um. Vamos começar pelo caso de quem?")})
    saida = await turno.processar(modelo, entrada([fala]))
    assert saida.estado_lead is None and "mais_de_um_beneficiario" in saida.sinais
    avisos = [e for e in saida.eventos if e["tipo"] == "sinal_mais_de_um_beneficiario"]
    assert len(avisos) == 1 and avisos[0]["detalhe"]["pausa"] is False
    # No turno seguinte, com a marca, o aviso não sai de novo.
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Certo! Quantos anos ele tem?")})
    saida = await turno.processar(modelo, entrada(["tá bom"], fatos=saida.fatos_depois))
    assert not any(e["tipo"] == "sinal_mais_de_um_beneficiario" for e in saida.eventos)
    assert "mais_de_um_beneficiario" in sinais.SEM_PAUSA and "mais_de_um_beneficiario" not in sinais.DO_EXTRATOR
    # A nota do aviso sem pausa não diz que a IA saiu da conversa (ela segue).
    from app.pipeline import Atendimento
    assert "saiu" not in Atendimento.NOTAS_DE_PROBLEMA["sinal_sem_pausa"]


async def test_contratos_gera_so_de_quem_esta_em_foco():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Qual é o seu nome completo?")})
    await turno.processar(modelo, entrada(["ok"], etapa="contratos", fatos={"outros_beneficiarios": "irmão, 9 anos"}))
    assert turno.LINHA_CONTRATO_DE_UM in conteudos(modelo)[0]
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Qual é o seu nome completo?")})
    saida = await turno.processar(modelo, entrada(["ok"], etapa="contratos"))
    assert turno.LINHA_CONTRATO_DE_UM not in conteudos(modelo)[0]
    assert not any(e["tipo"] == "sinal_mais_de_um_beneficiario" for e in saida.eventos)


def test_regra_do_bpc_com_duas_pessoas():
    assert "Vamos começar pelo caso de quem?" in catalogo.REGRA_BPC
    assert "não em beneficiario_idade" in catalogo.GUIA_DA_QUALIFICACAO["outros_beneficiarios"]


# ---------------------------------------------------------------- BPC Autismo P20: contrato manual
def test_contrato_manual_nao_e_a_mae_assinando():
    assert "NÃO é: mãe ou pai assinando pelo filho menor" in sinais.DESCRICAO_DOS_SINAIS["contrato_manual"]
    valido, invalido = auditor.PARTES["contrato_manual"][2:4]
    assert "responsável por menor" not in valido and "falta CPF" not in valido
    assert "mãe ou pai assinando pelo filho menor" in invalido
    assert "responsável por menor" not in extrator.GUIA_AUXILIO_ACIDENTE


async def test_mae_que_assina_nao_pausa_como_contrato_manual():
    modelo = ModeloFalso({"extrator": extrai(sinais_=["contrato_manual"]),
                          "auditor": {"valido": False, "motivo": "é a mãe assinando pelo filho", "mensagem": "x"},
                          "etapa": resposta("Perfeito! Qual é o seu CPF?")})
    saida = await turno.processar(modelo, entrada(["sou a mãe dele, eu que assino"], etapa="contratos",
                                                  modelo_auditor="gpt-6-luna"))
    assert saida.estado_lead is None and saida.sinais == []
    sistema_auditor = next(p["sistema"] for p in modelo.pedidos if p["papel"] == "auditor")
    assert "mãe ou pai assinando pelo filho menor" in sistema_auditor


# ---------------------------------------------------------------- SM P19: prazo de 5 anos e idade da mãe
def test_prazo_vencido_sem_a_linha_do_sistema():
    texto = ["Infelizmente o prazo já expirou para esse pedido."]
    assert turno._prazo_vencido_sem_o_sistema(SM, texto, {})
    assert not turno._prazo_vencido_sem_o_sistema(
        SM, texto, {contexto.CHAVE_PRAZO_5_ANOS: "passou de 5 anos do evento (fora do prazo)"})
    assert not turno._prazo_vencido_sem_o_sistema(SM, ["O prazo ainda não passou, fique tranquila."], {})
    assert not turno._prazo_vencido_sem_o_sistema(BPC, texto, {})


async def test_trava_do_prazo_no_turno_e_leve():
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": [resposta("Infelizmente o prazo já expirou. Posso te ajudar em algo mais?"),
                                    resposta("Entendi! Quando o bebê nasceu?")]})
    saida = await turno.processar(modelo, entrada(["ela tem 17 anos"], prod=SM, fatos={"situacao": "pos_parto"}))
    assert "prazo_sem_o_sistema" in codigos(saida)
    assert saida.estado_lead is None and saida.mensagens[-1]["texto"].endswith("Quando o bebê nasceu?")


def test_idade_da_mae_nao_preenche_menor_de_16():
    fala = "ela tem 17 anos"
    fatos = gravados(pela_pergunta(ia("Quantos anos ela tem?"), [fala], ("idade_mae_anos", 17, fala), prod=SM))
    assert fatos == {"idade_mae_anos": 17}
    assert "menor_16_no_parto" in catalogo.GUIA_DA_MATERNIDADE["idade_mae_anos"]
    assert "idade da MÃE" in catalogo.REGRA_SALARIO_MATERNIDADE


# ---------------------------------------------------------------- SM P09: gestante perto do parto
@pytest.mark.parametrize("fala, fatos_extra, linha", [
    ("estou com 36 semanas", {"semanas_gestacao": (36, "estou com 36 semanas")}, True),
    ("tô grávida de 8 meses", {}, True),
    ("to grávida de novo, meu filho tem 8 meses", {}, False),
    ("to grávida de novo, meu filho está com 8 meses", {}, False),
])
async def test_gestante_perto_do_parto(fala, fatos_extra, linha):
    fatos = [(c, v, t) for c, (v, t) in fatos_extra.items()]
    modelo = ModeloFalso({"extrator": extrai(*fatos), "etapa": resposta("Entendi! Você trabalha de carteira assinada?")})
    saida = await turno.processar(modelo, entrada([fala], prod=SM, fatos={"situacao": "gestante"}))
    assert (turno.LINHA_PARTO_PROXIMO in conteudos(modelo)[0]) is linha
    assert any(e["tipo"] == "parto_proximo" for e in saida.eventos) is linha
    assert saida.estado_lead is None                           # o evento é só informativo
    if fatos_extra:
        assert saida.fatos_depois["semanas_gestacao"] == 36


async def test_pos_parto_internada_nao_e_parto_proximo():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Sinto muito! Quando o bebê nasceu?")})
    saida = await turno.processar(modelo, entrada(["estou internada"], prod=SM, fatos={"situacao": "pos_parto"}))
    assert turno.LINHA_PARTO_PROXIMO not in conteudos(modelo)[0]
    assert not any(e["tipo"] == "parto_proximo" for e in saida.eventos)


# ---------------------------------------------------------------- BPC P16: quer trocar de advogado
async def test_quer_trocar_de_advogado_nao_desqualifica():
    fatos = {"tem_advogado_no_caso": "sim", "quer_trocar_advogado": "sim"}
    assert catalogo.motivo_de_desqualificar(BPC.config, fatos) is None
    fala = "tenho advogado mas tá enrolado, posso passar pra vocês?"
    modelo = ModeloFalso({"extrator": extrai(("tem_advogado_no_caso", "sim", fala), ("quer_trocar_advogado", "sim", fala)),
                          "etapa": resposta("Entendi! A equipe vai olhar o seu caso. Posso seguir?")})
    await turno.processar(modelo, entrada([fala], etapa="closer"))
    assert "o que desqualifica o caso pelo roteiro" not in conteudos(modelo)[0]


def test_advogado_sozinho_continua_desqualificando():
    assert catalogo.motivo_de_desqualificar(BPC.config, {"tem_advogado_no_caso": "sim"}) == ("tem_advogado_no_caso", "sim")
    assert "já saiu ou encerrou = nao" in catalogo.GUIA_DA_QUALIFICACAO["tem_advogado_no_caso"]


# ---------------------------------------------------------------- BPC Idoso P11: idade pela data de nascimento
def idade_pela_data(fala, fatos=None, acoes=(), prod=IDOSO):
    saida = turno.Saida()
    saida.fatos_depois = {"beneficiario_relacao": "pai_mae", **(fatos or {})}
    turno._idade_pela_data(entrada([fala], prod=prod, fatos=saida.fatos_depois), prod, saida, list(acoes), AGORA)
    return saida


@pytest.mark.parametrize("fala, idade", [
    ("ela é de 11/02/1956", 70),
    ("o laudo é de 2019", None),
    ("minha mãe nasceu em 15/03/1962", 64),
    ("ela é de 1956", None),
    ("ela nasceu dia 3 de maio de 1960", 66),
    ("eu nasci em 01/01/1960 e ela é de 1950", None),
])
def test_idade_pela_data_de_nascimento(fala, idade):
    assert idade_pela_data(fala).fatos_depois.get("beneficiario_idade") == idade


def test_a_data_corrige_a_idade_ja_gravada_e_nao_vale_no_contrato():
    # Bateria real (B0378, 30/11): a data de nascimento manda sobre a idade dita no texto.
    assert idade_pela_data("ela é de 11/02/1956", {"beneficiario_idade": 68}).fatos_depois["beneficiario_idade"] == 70
    assert "beneficiario_idade" not in idade_pela_data("ela é de 11/02/1956", acoes=["zapsign"]).fatos_depois
    assert "beneficiario_idade" not in idade_pela_data("ela é de 11/02/1956", prod=SM).fatos_depois
    # Quem fala pela mãe e conta a própria data não vira a idade da mãe.
    assert "beneficiario_idade" not in idade_pela_data("minha data de nascimento é 01/01/1990").fatos_depois


def test_meses_para_os_65_vem_calculados():
    fala = "minha mãe nasceu em 15/03/1962"
    saida = idade_pela_data(fala)
    meses = turno._meses_para_65(entrada([fala], prod=IDOSO), saida, AGORA)
    assert meses == 4
    orientacao = turno._orientacao_fechamento_futuro(meses)
    assert orientacao.startswith(turno.ORIENTACAO_FECHAMENTO_FUTURO) and "Faltam só 4 meses!" in orientacao
    assert turno._orientacao_fechamento_futuro(None) == turno.ORIENTACAO_FECHAMENTO_FUTURO
    assert turno._fechamento_futuro_bpc(IDOSO, saida.fatos_depois)


# ---------------------------------------------------------------- BPC P19 / Autismo P40: glossário do extrator
def test_glossario_so_no_bpc():
    guia = BPC.guia_do_extrator()
    assert "imperativo" in guia and "altista" in guia and "TMB" not in guia
    assert "altista" not in AUXILIO.guia_do_extrator() and "altista" not in SM.guia_do_extrator()
    assert "sem corrigir a lead" in catalogo.REGRA_BPC
