"""Conferência dos contratos de 16 a 22/12: 5 saíram com dado diferente do resumo confirmado e 4 não deviam ter fechado.
Exemplos anonimizados (nomes, ruas e CEP trocados)."""
import asyncio
from types import SimpleNamespace

import pytest

from app.cerebro import turno
from app.contrato import resumo_confirmado as rc

CPF = "132.714.516-21"


def entrada(novas, resumo="", fatos=None, etapa="contratos", **k):
    historico = [{"autor": "lead", "texto": "ok"}] + ([{"autor": "você", "texto": resumo}] if resumo else [])
    return turno.Entrada(escritorio="e", agente="a", etapa=etapa, novas=novas, historico=historico, fatos=fatos or {}, **k)


def saida(fatos, novos=(), intencoes=None):
    s = turno.Saida()
    s.fatos_depois.update(fatos)
    for chave, valor in novos:
        s.fatos_novos.append({"chave": chave, "valor": valor, "trecho": valor, "fonte": "extrator"})
        s.fatos_depois[chave] = valor
    s.intencoes = intencoes or {}
    return s


def resumo(nome="Joana Lima Prado", endereco="Rua das Flores, bairro Centro, Cidade Nova/AM", resto=""):
    return (f"Vamos confirmar juntos os seus dados:\nNome completo: {nome}\nCPF: {CPF}\nEstado civil: Solteira\n"
            f"Endereço: {endereco}\nCEP: 69000-100\nNúmero: 325\n{resto}Está tudo certo para eu gerar o seu contrato?")


BASE = {"nome_completo": "Joana Lima Prado", "cpf": CPF, "estado_civil": "Solteira", "endereco": "Rua do Cep", "bairro": "Centro",
        "cidade": "Cidade Nova", "uf": "AM", "cep": "69000-100", "numero_casa": "325"}


def test_rua_do_resumo_confirmado_vai_para_o_contrato():
    s = saida(BASE)
    assert turno._lead_confirmou_dados(entrada(["Sim"], resumo()), s)
    assert s.fatos_depois["endereco"] == "Rua das Flores"


def test_rua_na_secao_endereco_sem_rotulo():
    bloco = (f"DADOS DA TITULAR\nNome: Joana Lima Prado\nNacionalidade: brasileira\nCPF: {CPF}\nEstado civil: solteira\n"
             "ENDEREÇO\nRua das Flores, 325, C3, Morro Alto, Cidade Nova/AM, CEP 69000-100")
    s = saida({**BASE, "bairro": "Morro Alto"})
    assert turno._lead_confirmou_dados(entrada(["Sim"], bloco), s)
    assert s.fatos_depois["endereco"] == "Rua das Flores" and s.fatos_depois["bairro"] == "Morro Alto"


def test_ponto_de_referencia_nao_fica_no_lugar_da_rua():
    s = saida({**BASE, "endereco": "Rua do mercado do Zé"})
    turno._lead_confirmou_dados(entrada(["Sim"], resumo(resto="Complemento: Casa; referência: Rua do mercado do Zé\n")), s)
    assert s.fatos_depois["endereco"] == "Rua das Flores"


def test_rua_mais_completa_nao_encolhe_e_bairro_adivinhado_nao_troca():
    assert "endereco" not in rc.mudancas({"endereco": "Quadra Norte 10"}, {"endereco": "Quadra Norte 10 Alameda 5"})
    s = saida({**BASE, "endereco": "Rua das Flores", "bairro": "Vila Boa"})
    turno._lead_confirmou_dados(entrada(["Sim"], resumo(endereco="Rua das Flores, Residencial Sol, Cidade Nova/AM")), s)
    assert s.fatos_depois["bairro"] == "Vila Boa"


def test_o_que_nao_e_cidade_nao_entra():
    trocas = rc.mudancas({"cidade": "Bloco 2", "uf": "AB"}, {"cidade": "Cidade Nova", "uf": "AM"})
    assert not trocas


def test_cidade_sem_a_preposicao_e_quadra_que_estava_na_rua():
    assert not rc.mudancas({"cidade": "em Cidade Nova"}, {"cidade": "Cidade Nova"})
    s = saida({**BASE, "endereco": "Quadra 12lt 14"})
    turno._lead_confirmou_dados(entrada(["Sim"], resumo()), s)
    assert s.fatos_depois["endereco"] == "Rua das Flores" and s.fatos_depois["complemento"] == "Quadra 12, Lote 14"


def test_grafia_da_rua_do_cep_fica():
    s = saida({**BASE, "endereco": "Rua Pio XII"})
    e = entrada(["Sim"], resumo(endereco="Rua Pio XI, bairro Centro, Cidade Nova/AM"),
                fatos={turno.MARCA_ENDERECO_DO_CEP: {"endereco": "Rua Pio XII"}})
    turno._lead_confirmou_dados(e, s)
    assert s.fatos_depois["endereco"] == "Rua Pio XII"


def test_sem_o_sim_nada_muda():
    s = saida(BASE)
    turno._lead_confirmou_dados(entrada(["Não, a rua está errada"], resumo(), ), s)
    assert s.fatos_depois["endereco"] == "Rua do Cep"


def test_sim_comprido_usa_o_resumo_menos_o_que_o_lead_trouxe_agora():
    fala = "Ah tá agora você colocou certo, bairro Vila Boa viu, pode resolver você tranquilo aí que depois nós vê o resto"
    s = saida({**BASE, "nome_completo": "Marcela Lima Prado"}, novos=[("bairro", "Vila Boa")], intencoes={"confirmou_dados": True})
    assert turno._lead_confirmou_dados(entrada([fala], resumo(nome="Marcelo Lima Prado")), s)
    assert s.fatos_depois["nome_completo"] == "Marcelo Lima Prado" and s.fatos_depois["bairro"] == "Vila Boa"


@pytest.mark.parametrize("nome,esperado", [("Marcelo Lima Prado", "Marcelo Lima Prado"), ("Marcos Lima Prado", "Marcela Lima Prado"),
                                           ("Marcelo", "Marcela Lima Prado")])
def test_nome_corrigido_corrige_o_nome_do_contrato(nome, esperado):
    s = saida({"nome_completo": "Marcela Lima Prado"}, novos=[("nome", nome)])
    turno._nome_completo_acompanha_o_nome(s)
    assert s.fatos_depois["nome_completo"] == esperado


def test_quadra_e_lote_vao_no_complemento():
    s = saida({**BASE, "endereco": "Rua das Flores"})
    bloco = resumo(endereco="Rua das Flores, bairro Centro, Cidade Nova/AM, quadra 10, lote 20",
                   resto="Complemento: Perto da praça\n")
    turno._lead_confirmou_dados(entrada(["Sim"], bloco), s)
    assert s.fatos_depois["complemento"] == "Quadra 10, Lote 20, Perto da praça"


@pytest.mark.parametrize("fala,cidade", [("Rua das Flores quadra 10 aparecida de Goiânia Goiás", "Aparecida de Goiânia"),
                                         ("Rua das Flores, Goiânia", "Goiânia")])
def test_cidade_do_cep_escrita_por_inteiro(fala, cidade):
    async def busca(_):
        return [{"chave": "_busca_cep", "valor": {"cep": "74900-100", "encontrado": True, "cidade": "Aparecida de Goiânia", "uf": "GO"}}]
    s = saida({"cidade": "Goiânia", "cep": "74900-100"}, novos=[("cep", "74900-100")])
    asyncio.run(turno._enriquecer(entrada([fala], enriquecer=busca), s))
    assert s.fatos_depois["cidade"] == cidade


PERGUNTA = "Você já tem advogado cuidando desse pedido?"


@pytest.mark.parametrize("fala,valor", [
    ("Tinha um mas ele deu por encerrado", "sim"), ("Já perdi contato, mudei de cidade", "sim"), ("Já tive", "sim"),
    ("Tinha, mas ele sumiu", "sim"), ("Tive um que não resolveu nada", "sim"),
    ("Não tenho", None), ("Ainda não", None), ("Nunca tive advogado", None), ("Tinha, mas foi do divórcio", None),
    ("Já tive para outra coisa", None), ("Tinha um trabalhista", None), ("Tive um acidente de moto", None),
    ("Tinha uma dúvida sobre o valor", None), ("É do meu laudo que eu tinha, mas ele sumiu", None)])
def test_ja_teve_advogado(fala, valor):
    s = saida({})
    turno._advogado_pela_fala(entrada([fala], PERGUNTA, etapa="sdr"), s)
    assert s.fatos_depois.get("tem_advogado_no_caso") == valor


def test_tinha_um_fora_da_pergunta_do_advogado_nao_grava():
    s = saida({})
    turno._advogado_pela_fala(entrada(["Tinha um mas ele deu por encerrado"], "Como foi o acidente?", etapa="sdr"), s)
    assert not s.fatos_depois.get("tem_advogado_no_caso")


def test_cada_um_recebe_um_salario():
    e = entrada([], etapa="sdr")
    e.historico = [{"autor": "lead", "texto": "Só eu e minha mãe e meu padrasto"}]
    assert turno._renda_de_cada_um(e, "eles são aposentados, né? E cada um recebe um salário mínimo só.") == 3242
    assert turno._renda_de_cada_um(e, "cada um recebe 800 reais") == 1600
    assert turno._renda_de_cada_um(e, "cada um recebe 600 de bolsa família") is None
    assert turno._renda_de_cada_um(entrada([], etapa="sdr"), "cada um recebe um salário mínimo") is None


def produto(slug):
    return SimpleNamespace(config={"catalogo": {"slug": slug}}, nome=slug)


def test_dependencia_quimica_pelo_cid():
    fatos = {"beneficiario_idade": 42, "beneficiario_relacao": "proprio", "condicao_saude": "F19 e F10"}
    assert turno._adulto_so_hiv_ou_dependencia(produto("bpc-loas-autismo-v2"), fatos)
    assert not turno._adulto_so_hiv_ou_dependencia(produto("bpc-loas-autismo-v2"), {**fatos, "condicao_saude": "F19 e esquizofrenia"})
    assert not turno._adulto_so_hiv_ou_dependencia(produto("bpc-loas-autismo-v2"), {**fatos, "condicao_saude": "F84"})


@pytest.mark.parametrize("idade,condicao,equipe", [
    (61, "pressão alta colesterol", True), (55, "diabetes e hipertensão", True), (61, "Faço tratamento de pressão alta", True),
    (65, "pressão alta", False), (63, "pressão alta", False), (10, "diabetes", False), (None, "pressão alta", False),
    (61, "artrose e diabetes", False), (61, "diabetes, fiquei cego", False), (61, "", False)])
def test_doenca_leve_antes_dos_65_vai_para_a_equipe(idade, condicao, equipe):
    fatos = {"beneficiario_idade": idade, "condicao_saude": condicao}
    assert bool(turno._bpc_para_equipe(produto("bpc-loas-idoso-v2"), fatos)) is equipe
    assert not turno._bpc_para_equipe(produto("auxilio-acidente-v2"), fatos)
