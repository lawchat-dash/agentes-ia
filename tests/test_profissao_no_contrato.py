"""Profissão no contrato (16/12, migração do Hugo): 126 de 145 contratos em 14 dias saíram com "Não informado".

O SDR do Auxílio-Acidente pergunta a profissão, mas o extrator só procurava os campos do contrato no Contratos, e o
roteiro do Contratos não pede a profissão. Agora: o extrator grava a profissão fora do Contratos (só no Auxílio, só o
trabalho dito pelo lead) e a linha DADOS DO CONTRATO QUE FALTAM manda pedir quando falta, ou pôr no resumo quando já tem.
Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

import pytest

from app.cerebro import turno
from app.contrato import dados as cdados
from app.modelo import ModeloFalso
from tests.test_familias_catalogo import conteudos, entrada, enum, extrai, produto, resposta


def test_sdr_do_auxilio_procura_a_profissao_e_o_bpc_nao():
    sdr = produto().para_o_papel("sdr")
    assert "profissao" in enum(sdr)
    assert not {"cpf", "cep", "nome_completo", "bairro"} & enum(sdr)
    assert "- profissao:" in sdr.guia_do_extrator()
    bpc = produto("bpc-loas-autismo").para_o_papel("sdr")
    assert "profissao" not in enum(bpc)                         # no BPC, "70 anos" e a doença iam para a profissão


@pytest.mark.parametrize("valor, fica", [
    ("ajudante de pedreiro", "ajudante de pedreiro"), ("Motorista", "Motorista"), ("do lar", "do lar"),
    ("70 anos", None), ("carteira assinada", None), ("era MEI", None), ("aposentado", None),
    ("trabalho numa empresa de limpeza fazendo um pouco de tudo, carregando caixa, varrendo e lavando o chão", None),
])
def test_profissao_fora_do_contrato_so_o_trabalho(valor, fica):
    assert produto().para_o_papel("sdr").validar_valor("profissao", valor) == fica


def test_no_contratos_a_profissao_segue_livre():
    # Dentro do Contratos vale como sempre (o lead responde à pergunta do contrato).
    assert produto().para_o_papel("contratos").validar_valor("profissao", "auxiliar de produção 2") == "auxiliar de produção 2"


async def test_sdr_grava_a_profissao_que_o_lead_contou():
    modelo = ModeloFalso({"extrator": extrai(("profissao", "ajudante de pedreiro", "ajudante de pedreiro")),
                          "etapa": resposta("Como aconteceu o acidente?")})
    saida = await turno.processar(modelo, entrada(["ajudante de pedreiro"], etapa="sdr",
                                                  historico=[{"autor": "você", "texto": "E qual era a sua profissão na época do acidente?"}]))
    assert saida.fatos_depois.get("profissao") == "ajudante de pedreiro"
    assert saida.fatos_depois.get("nome") != "ajudante de pedreiro"   # profissão nunca vira nome


async def test_contratos_pede_a_profissao_quando_falta():
    modelo = ModeloFalso({"extrator": extrai(("nome_completo", "Ana Souza", "Ana Souza")),
                          "etapa": resposta("Qual é o seu CPF?")})
    await turno.processar(modelo, entrada(["Ana Souza"], etapa="contratos"))
    assert "Profissão ainda não informada: pergunte a profissão" in conteudos(modelo)[0]


async def test_contratos_nao_pergunta_de_novo_quando_ja_tem():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Qual é o seu CPF?")})
    await turno.processar(modelo, entrada(["oi"], etapa="contratos", fatos={"profissao": "ajudante de pedreiro"}))
    conteudo = conteudos(modelo)[0]
    assert "Profissão já informada (ajudante de pedreiro): não pergunte de novo" in conteudo
    assert "Profissão ainda não informada" not in conteudo


async def test_profissao_do_sdr_chega_ao_contrato():
    dados = cdados.dados_dos_fatos({"profissao": "ajudante de pedreiro", "nome_completo": "Ana Souza"})
    assert dados.get("profissao") == "ajudante de pedreiro"
