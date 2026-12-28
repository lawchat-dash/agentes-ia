"""Contrato do BPC com 2 ou 3 modelos (dono, 27/12): a regra em cima da base de casos (avaliacao/contratos_bpc) e a conversa de cada
linha da tabela aprovada. Modelo falso: nenhum GPT, nenhum contrato."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cerebro import turno
from app.contrato import escolha
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import conteudos, entrada, extrai, produto, resposta, textos, tipos

CASOS = json.loads((Path(__file__).parents[1] / "avaliacao/contratos_bpc/casos.json").read_text(encoding="utf-8"))["casos"]
SLUG = {"autismo": "bpc-loas-autismo", "geral": "bpc-loas-geral", "idoso": "bpc-loas-idoso", "suspenso": "bpc-suspenso"}
CPFS = {"cpf_titular": "529.982.247-25", "cpf_crianca": "111.444.777-35", "cpf_responsavel": "168.995.350-09",
        "cpf_rogo": "987.654.321-00"}
OBRIGATORIOS = {"crianca": ["nome", "cpf", "nomedomenor", "cpfdomenor"], "adulto": ["nome", "cpf"], "a_rogo": ["nome", "cpf"]}
MODELOS = {c: {"id_modelo": f"m-{c}", "nome": f"Modelo {c}", "mapeamento": {}, "obrigatorios": o} for c, o in OBRIGATORIOS.items()}
TITULAR = {"nome_completo": "Josefa Maria da Silva", "cpf": CPFS["cpf_titular"]}
DA_MAE_IDOSA = {"beneficiario_relacao": "pai_mae", "beneficiario_idade": 70, "beneficiario_nome": "Josefa", "nome": "Ana",
                "_quem_recebe": "mae"}


def fatos_do_caso(caso):
    fatos = {"beneficiario_relacao": caso["relacao"], "beneficiario_idade": caso["idade"]}
    if caso["assina"] in ("sim", "nao_sabe"):
        fatos["titular_assina"] = caso["assina"]
    elif caso["assina"] == "nao_seco":
        fatos["titular_assina"] = "nao"
    elif caso["assina"] == "nao_decide":
        fatos["titular_decide"] = "nao"
    if caso["id"] == "A10":
        fatos["beneficiario_maior"] = "sim"          # "já é de maior", sem o número
    return {k: v for k, v in fatos.items() if v not in (None, "")}


# Quem não lê é quem está escrevendo: a IA sai da conversa por outra regra (14/12), antes da escolha do contrato.
O_LEAD_NAO_LE = ("B07", "B27")


def em_contratos(novas, fatos=None, historico=(), modelos=MODELOS, etapa="contratos", slug="bpc-loas-geral", **extra):
    e = entrada(novas, etapa=etapa, prod=produto(slug), fatos=fatos,
                historico=[{"autor": a, "texto": t} for a, t in historico] or None)
    e.modelos_contrato, e.obrigatorios_contrato = modelos, tuple(OBRIGATORIOS["adulto"])
    e.fatos_sistema = {"telefone": "5511999990000", **extra.pop("fatos_sistema", {})}
    for k, v in extra.items():
        setattr(e, k, v)
    return e


async def rodar(e, *fatos, diz="Certo!", ferramenta=""):
    modelo = ModeloFalso({"extrator": extrai(*fatos), "etapa": {**resposta(diz), "ferramenta": ferramenta}})
    return await turno.processar(modelo, e), modelo


def linha(modelo):
    return next((x for x in conteudos(modelo)[0].splitlines() if "QUAL CONTRATO" in x), "")


# ---------------------------------------------------------------------------------- a base inteira
@pytest.mark.parametrize("caso", [c for c in CASOS if c["id"] not in O_LEAD_NAO_LE], ids=lambda c: c["id"])
def test_regra_na_base_de_casos(caso):
    achado, esperado = escolha.escolher(fatos_do_caso(caso)), caso["esperado"]
    if esperado.startswith("perguntar_"):
        falta = {"perguntar_idade": ("idade",), "perguntar_assina": ("assina",), "perguntar_motivo": ("decide", "assina")}[esperado]
        assert achado.falta in falta and not achado.caso
    else:
        assert achado.caso == esperado


@pytest.mark.parametrize("caso", CASOS, ids=[c["id"] for c in CASOS])
async def test_motor_na_base_de_casos(caso):
    """O motor, com o que a conversa deixou na ficha, manda à IA o contrato ou a pergunta certa (ou chama a equipe)."""
    conversa = [(m["quem"], m["texto"].format(**CPFS)) for m in caso["conversa"]]
    fim = len(conversa)
    while fim and conversa[fim - 1][0] == "lead":
        fim -= 1
    novas = [t for _, t in conversa[fim:]] or ["ok"]
    historico = [("você" if q == "ia" else "lead", t) for q, t in conversa[:fim]]
    fatos = fatos_do_caso(caso)
    if caso["esperado"] == "perguntar_motivo":
        fatos.pop("titular_assina", None)            # o "não" à pergunta do celular é o próprio motor que lê
    saida, modelo = await rodar(em_contratos(novas, fatos, historico, slug=SLUG[caso["produto"]]))
    if caso["esperado"] == "equipe":
        esperado = "sinal:nao_sabe_ler" if caso["id"] in O_LEAD_NAO_LE else "sinal:contrato_manual"
        assert saida.motivo == esperado, (caso["porque"], tipos(saida))
        return
    if saida.estado_lead == "pausado":
        assert saida.motivo != "sinal:contrato_manual" and saida.motivo != "sinal:nao_sabe_ler", (caso["porque"], saida.motivo)
        return
    dito = linha(modelo)
    marca = {"crianca": "contrato de criança", "adulto": "contrato de adulto", "a_rogo": "outra pessoa de confiança assina",
             "perguntar_idade": "falta a idade", "perguntar_assina": "consegue ler e assinar?", "perguntar_motivo": "?"}
    assert marca[caso["esperado"]] in dito, (caso["porque"], dito)


# ---------------------------------------------------------------------------------- cada linha da tabela, na conversa
async def test_sem_a_idade_pergunta_so_a_idade_e_nao_gera():
    saida, modelo = await rodar(em_contratos(["Pode fazer"], {"beneficiario_relacao": "filho", "beneficiario_nome": "Caio", **TITULAR}))
    assert "falta a idade" in linha(modelo) and "Caio" in linha(modelo)
    assert saida.motivo != "dados_confirmados"


async def test_idade_dita_escolhe_adulto_e_os_dados_sao_dele():
    e = em_contratos(["22"], {"beneficiario_relacao": "filho", "beneficiario_nome": "Caio", "nome": "Patricia"},
                     [("você", "Quantos anos o Caio tem?")])
    saida, modelo = await rodar(e, ("beneficiario_idade", "22", "22"))
    assert saida.fatos_depois["beneficiario_idade"] == 22
    assert "O contrato é de Caio" in linha(modelo) and "nunca de quem conversa" in linha(modelo)


async def test_nome_e_cpf_da_filha_nao_entram_no_contrato_da_mae():
    e = em_contratos(["Ana Paula Souza"], DA_MAE_IDOSA, [("você", "E qual é o seu nome completo?")])
    saida, _ = await rodar(e, ("nome_completo", "Ana Paula Souza", "Ana Paula Souza"))
    assert not saida.fatos_depois.get("nome_completo")
    e = em_contratos([CPFS["cpf_rogo"]], {**DA_MAE_IDOSA, **TITULAR}, [("você", "Me passa o seu CPF, Ana?")])
    saida, _ = await rodar(e, ("cpf", CPFS["cpf_rogo"], CPFS["cpf_rogo"]))
    assert saida.fatos_depois["cpf"] == CPFS["cpf_titular"]


async def test_nao_sabe_ler_vira_a_rogo_e_a_ia_continua():
    e = em_contratos(["Não, ela é analfabeta, nunca estudou"], {**DA_MAE_IDOSA, **TITULAR},
                     [("você", "A Josefa consegue ler e assinar?")])
    saida, modelo = await rodar(e, ("titular_assina", "nao_sabe", "ela é analfabeta"))
    assert saida.estado_lead != "pausado" and saida.fatos_depois["titular_assina"] == "nao_sabe"
    assert "outra pessoa de confiança assina" in linha(modelo)


async def test_nao_seco_pergunta_se_decide_por_si():
    e = em_contratos(["não"], {**DA_MAE_IDOSA, **TITULAR}, [("você", "A Josefa consegue ler e assinar?")])
    saida, modelo = await rodar(e)
    assert saida.fatos_depois["titular_assina"] == "nao"
    assert "decide" in linha(modelo)


async def test_quem_assina_por_ela():
    a_rogo = {**DA_MAE_IDOSA, **TITULAR, "titular_assina": "nao_sabe"}
    e = em_contratos(["Ana Paula Souza"], a_rogo, [("você", "Qual o nome completo de quem vai assinar pela Josefa?")])
    saida, _ = await rodar(e, ("nome_completo", "Ana Paula Souza", "Ana Paula Souza"))
    assert saida.fatos_depois["rogo_nome"] == "Ana Paula Souza"
    assert saida.fatos_depois["nome_completo"] == TITULAR["nome_completo"]
    e = em_contratos([CPFS["cpf_rogo"]], {**a_rogo, "rogo_nome": "Ana Paula Souza"},
                     [("você", "E o CPF de quem vai assinar pela Josefa?")])
    saida, _ = await rodar(e, ("cpf", CPFS["cpf_rogo"], CPFS["cpf_rogo"]))
    assert saida.fatos_depois["rogo_cpf"] == CPFS["cpf_rogo"] and saida.fatos_depois["cpf"] == CPFS["cpf_titular"]


async def test_nao_decide_vai_para_a_equipe_uma_vez():
    fatos = {**DA_MAE_IDOSA, "titular_assina": "nao"}
    historico = [("você", "E ela mesma decide as coisas dela?")]
    saida, modelo = await rodar(em_contratos(["Não, sou eu que resolvo tudo por ela"], fatos, historico),
                                ("titular_decide", "nao", "sou eu que resolvo tudo por ela"))
    assert saida.estado_lead == "pausado" and saida.motivo == "sinal:contrato_manual" and textos(saida)
    assert saida.contexto["motivo_do_contrato"] and not conteudos(modelo)
    saida, modelo = await rodar(em_contratos(["e demora?"], {**saida.fatos_depois}))
    assert saida.estado_lead != "pausado" and "já foi avisada" in linha(modelo)


async def test_duas_perguntas_sem_clareza_vao_para_a_equipe():
    historico = [("você", "Quantos anos a sua mãe tem?"), ("lead", "ela é bem velhinha"), ("você", "Entendi! Qual a idade dela?")]
    saida, _ = await rodar(em_contratos(["bastante já"], {"beneficiario_relacao": "pai_mae"}, historico))
    assert saida.motivo == "sinal:contrato_manual"


async def test_lead_corrige_a_idade_na_assinatura_volta_para_contratos():
    e = em_contratos(["na verdade ele já fez 19 anos"], {"beneficiario_relacao": "filho", "beneficiario_idade": 17, "nome": "Rosa"},
                     [("você", "O link chegou aí?")], etapa="assinatura", contrato_atual={"caso": "crianca", "situacao": "gerado"})
    saida, modelo = await rodar(e, ("beneficiario_idade", "19", "ele já fez 19 anos"))
    assert saida.contexto["caso_do_contrato_mudou"]["de"] == "crianca" and saida.etapa_antes == "assinatura"
    assert saida.etapa_depois == "contratos" and "refazer o contrato" in linha(modelo)


async def test_idade_de_outro_filho_nao_troca_o_contrato():
    e = em_contratos(["tenho outro filho de 22 anos também"], {"beneficiario_relacao": "filho", "beneficiario_idade": 9})
    saida, _ = await rodar(e, ("beneficiario_idade", "22", "outro filho de 22 anos"))
    assert saida.fatos_depois["beneficiario_idade"] == 9


async def test_foto_do_rg_da_mae_nao_muda_a_idade():
    foto = "[O lead enviou uma imagem. O que dá para ver:]\nRG de Rosa Lima, nascimento 10/03/1980, 46 anos."
    e = em_contratos([foto], {"beneficiario_relacao": "filho", "beneficiario_idade": 9})
    saida, _ = await rodar(e, ("beneficiario_idade", "46", "46 anos"))
    assert saida.fatos_depois["beneficiario_idade"] == 9


async def test_o_proprio_lead_que_nao_le_continua_indo_para_a_equipe():
    e = em_contratos(["eu não sei ler"], {"beneficiario_relacao": "proprio", "beneficiario_idade": 66})
    saida, _ = await rodar(e)
    assert saida.estado_lead == "pausado" and saida.motivo == "sinal:nao_sabe_ler"


RESUMO = ("Confira os dados:\n*Titular do contrato*\nNome completo: Josefa Maria da Silva\nCPF: 529.982.247-25\n"
          "*Quem assina pela Josefa*\nNome: Ana Paula Souza\nCPF: 987.654.321-00\nParentesco: filha\n"
          "Está tudo certo para eu gerar o seu contrato?")


async def test_resumo_a_rogo_confirmado_gera():
    e = em_contratos(["sim, tudo certo"], {**DA_MAE_IDOSA, "titular_assina": "nao_sabe"}, [("você", RESUMO)])
    saida, _ = await rodar(e, diz="Perfeito, estou gerando o seu contrato.", ferramenta="zapsign")
    f = saida.fatos_depois
    assert (f["nome_completo"], f["cpf"]) == ("Josefa Maria da Silva", CPFS["cpf_titular"])
    assert (f["rogo_nome"], f["rogo_cpf"], f["rogo_parentesco"]) == ("Ana Paula Souza", CPFS["cpf_rogo"], "filha")
    assert saida.motivo == "dados_confirmados"


async def test_resumo_com_representante_nao_poe_a_filha_no_contrato_de_adulto():
    resumo = RESUMO.replace("Quem assina pela Josefa", "Representante legal")
    e = em_contratos(["sim, tudo certo"], {**DA_MAE_IDOSA, "titular_assina": "sim"}, [("você", resumo)])
    saida, _ = await rodar(e)
    assert saida.fatos_depois["nome_completo"] == "Josefa Maria da Silva" and saida.fatos_depois["cpf"] == CPFS["cpf_titular"]


async def test_com_um_modelo_so_nada_muda():
    for fatos in ({"beneficiario_relacao": "filho"}, {**DA_MAE_IDOSA, "titular_decide": "nao"}):
        saida, modelo = await rodar(em_contratos(["Ok"], fatos, modelos=None))
        assert "QUAL CONTRATO" not in conteudos(modelo)[0] and "titular_assina" not in str(modelo.pedidos[0])
        assert saida.motivo != "sinal:contrato_manual"


def test_a_faixa_do_formulario_serve_quando_ninguem_disse_a_idade():
    from app.contrato import donos

    def menor(**fatos):
        return donos.menor_de_idade(fatos)
    assert menor(beneficiario_faixa_idade="7 a 11 anos") is True
    assert menor(beneficiario_faixa_idade="18 anos ou mais") is False
    assert menor(beneficiario_faixa_idade="15 a 20 anos") is None
    assert menor(beneficiario_faixa_idade="7 a 11 anos", beneficiario_idade=19) is False      # a idade dita vale mais


async def test_correcao_gravada_antes_da_assinatura_tambem_troca_o_contrato():
    """O 19 chegou enquanto o contrato de criança era gerado: no turno seguinte nada é novo, e mesmo assim o link está errado."""
    e = em_contratos(["como eu assino?"], {"beneficiario_relacao": "filho", "beneficiario_idade": 19, "nome": "Rosa"},
                     [("você", "Segue o link")], etapa="assinatura", contrato_atual={"caso": "crianca", "situacao": "gerado", "com_caso": True})
    saida, _ = await rodar(e)
    assert saida.contexto["caso_do_contrato_mudou"]["de"] == "crianca"


async def test_contrato_antigo_na_mao_do_lead_nao_vai_para_a_equipe_por_fala_velha():
    e = em_contratos(["como eu assino?"], {**DA_MAE_IDOSA, "titular_decide": "nao"}, [("você", "Segue o link")],
                     etapa="assinatura", contrato_atual={"caso": "adulto", "situacao": "gerado", "com_caso": False})
    saida, _ = await rodar(e)
    assert saida.estado_lead != "pausado" and "caso_do_contrato_mudou" not in saida.contexto


async def test_modelos_novos_no_meio_da_conversa_nao_misturam_os_dados():
    antes = {"nome": "Ana", "nome_completo": "Ana Paula Souza", "cpf": CPFS["cpf_rogo"], "rg": "123456", "estado_civil": "solteira",
             "beneficiario_relacao": "pai_mae", "beneficiario_idade": 70}
    saida, _ = await rodar(em_contratos(["ok"], antes, [("você", "Me passa o e-mail?")]))
    assert not any(saida.fatos_depois.get(c) for c in ("nome_completo", "cpf", "rg", "estado_civil"))


def test_sem_saber_para_quem_e_nao_ha_contrato():
    from app.contrato import escolha
    assert escolha.escolher({"beneficiario_idade": 70, "titular_assina": "sim"}).falta == escolha.FALTA_QUEM


def test_no_resumo_da_crianca_quem_assina_e_o_responsavel():
    from app.contrato.resumo_confirmado import dados_do_resumo
    lido = dados_do_resumo("*Quem assina pelo João*\nNome completo: Rosa Lima\nCPF: 529.982.247-25", "crianca")
    assert lido.get("cpf") == "529.982.247-25" and "rogo_cpf" not in lido
