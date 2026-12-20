"""20/12: o CEP é de outra cidade que a escrita pelo lead. A IA fica sabendo e pergunta qual vale."""
from __future__ import annotations

import pytest

from app.cerebro import turno
from app.ferramentas import cep as ferramenta_cep
from app.pipeline import Atendimento, cidades_diferentes
from tests.test_motor_revisao_rodada2 import ModeloFalso, conteudos, entrada, extrai, resposta

PERGUNTA = "Esse CEP é de Contagem, mas você me disse Itabira. Qual é a cidade certa?"


async def _turno(monkeypatch, cidade_do_lead, tipo="rua"):
    async def consultar(cep, **_):
        rua = {"logradouro": "Rua X", "bairro": "Centro"} if tipo == "rua" else {}
        return ferramenta_cep.Endereco(cep="32010000", valido=tipo == "rua", mensagem="ok", tipo=tipo, origem="teste",
                                       cidade="Contagem", uf="MG", **rua)
    monkeypatch.setattr(ferramenta_cep, "consultar", consultar)
    modelo = ModeloFalso({"extrator": extrai([("cep", "32010-000", "32010-000")]), "etapa": resposta(PERGUNTA)})
    saida = await turno.processar(modelo, entrada(["32010-000"], etapa="contratos", fatos={"cidade": cidade_do_lead, "uf": "MG"},
                                                  historico=[{"autor": "você", "texto": "Qual é o seu CEP?"}],
                                                  enriquecer=Atendimento._enriquecer_por_cep))
    return saida, conteudos(modelo)[0]


@pytest.mark.parametrize("tipo", ["rua", "geral"])
async def test_cidade_diferente_a_ia_sabe_e_pergunta(monkeypatch, tipo):
    saida, conteudo = await _turno(monkeypatch, "Itabira", tipo)
    assert "o lead escreveu a cidade Itabira, mas este CEP é de Contagem/MG" in conteudo
    assert saida.fatos_depois["cidade"] == "Itabira"                              # ninguém troca sem o lead dizer
    assert [m["texto"] for m in saida.mensagens] == [PERGUNTA]                    # nenhuma trava barra a pergunta


async def test_mesma_cidade_nao_pergunta(monkeypatch):
    _, conteudo = await _turno(monkeypatch, "contagem - MG")
    assert "BUSCA DE CEP" in conteudo and "o lead escreveu a cidade" not in conteudo


@pytest.mark.parametrize("lead, cep, diferente", [
    ("BH", "Belo Horizonte", False), ("Rio", "Rio de Janeiro", False), ("São Paulo/SP", "Sao Paulo", False), ("", "Contagem", False),
    ("rj", "Rio de Janeiro", False), ("Itabira", "Contagem", True), ("São José do Rio Preto", "São José dos Campos", True),
    # erro de digitação, abreviação e apelido não viram pergunta; cidade vizinha de nome parecido continua virando
    ("Contajem", "Contagem", False), ("Garulhos", "Guarulhos", False), ("Belo Orizonte", "Belo Horizonte", False),
    ("S. Paulo", "São Paulo", False), ("B. Horizonte", "Belo Horizonte", False), ("Floripa", "Florianópolis", False),
    ("Parati", "Paraty", False), ("Santo André", "Santo Ângelo", True), ("Montes Claros", "Montes Altos", True),
    ("Campinas", "Campos dos Goytacazes", True), ("Santos", "São Vicente", True)])
def test_comparacao_das_cidades(lead, cep, diferente):
    assert cidades_diferentes(lead, cep) is diferente


def test_regiao_do_df_nao_e_outra_cidade():
    assert cidades_diferentes("Ceilândia", "Brasília", "DF") is False
