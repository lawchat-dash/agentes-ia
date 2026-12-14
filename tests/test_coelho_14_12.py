"""Pedidos da Coelho (14/12, pelo dono): sem nenhum documento médico da época do acidente desqualifica (só com a opção
do agente ligada); "já recebe auxílio-acidente" dito no SDR é confirmado e desqualificado ainda no SDR; o Desqualificado
não devolve ao SDR quem não corrigiu nada do motivo (o follow-up do SDR voltava a cobrar o lead desqualificado)."""
from __future__ import annotations

from types import SimpleNamespace

from app.cerebro import catalogo, turno
from app.modelo import ModeloFalso
from tests.test_familias_catalogo import FRASES, conteudos, entrada, extrai, produto, resposta

AA = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})
AA_COELHO = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}, "desqualifica_sem_documento_medico": True})
DESTINOS = ["closer", "desqualificado"]


def _sdr(fato, valor, trecho, prod):
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=[trecho], historico=[], fatos={})
    s = turno.Saida(fatos_depois={fato: valor}, fatos_novos=[{"chave": fato, "valor": valor, "trecho": trecho}])
    return turno._desqualificacao_no_closer(e, prod, s, "sdr", DESTINOS)


def test_sem_documento_medico_so_desqualifica_com_a_opcao():
    assert not catalogo.motivo_vale(AA.config, "documento_medico", "nao", {})
    assert catalogo.motivo_vale(AA_COELHO.config, "documento_medico", "nao", {})
    assert not catalogo.motivo_vale(AA_COELHO.config, "documento_medico", "nao_sabe", {})
    assert _sdr("documento_medico", "nao", "Não", AA) is None
    linha = _sdr("documento_medico", "nao", "O documento eu não tenho", AA_COELHO)
    assert linha and "nenhum documento médico da época" in linha and "Só pra eu não errar" in linha
    assert "documento_medico" in catalogo.FATOS_DA_FAMILIA["auxilio_acidente"]


def test_ja_recebe_auxilio_acidente_no_sdr_confirma():
    linha = _sdr("ja_recebe_auxilio_acidente", "sim", "eu já recebo um auxílio de acidente", AA)
    assert linha and "auxílio-acidente" in linha


async def test_desqualificado_nao_volta_ao_sdr_sem_corrigir_o_motivo():
    prod = produto()
    fatos = {"vinculo_na_data": "empregado_sem_registro", "ja_foi_clt": "nao", "auxilio_doenca": "sim"}
    historico = [{"autor": "você", "texto": FRASES["desqualificado"] + " Alguma dessas informações mudou?"}]
    modelo = ModeloFalso({"extrator": extrai(("auxilio_doenca", "nao", "Não ele não recebeu auxílio doença")),
                          "etapa": resposta("Entendi. Vamos seguir com a sua qualificação.", transferir="sdr")})
    saida = await turno.processar(modelo, entrada(["Não ele não recebeu auxílio doença"], etapa="desqualificado",
                                                  prod=prod, fatos=fatos, historico=historico))
    assert saida.etapa_depois in ("desqualificado", None, "")
    assert any(e["tipo"] == "volta_ao_sdr_recusada" for e in saida.eventos)
    # Corrigiu o vínculo: a volta vale.
    modelo = ModeloFalso({"extrator": extrai(("vinculo_na_data", "clt", "na verdade eu era registrado")),
                          "etapa": resposta("Entendi, então você era registrado.", transferir="sdr")})
    saida = await turno.processar(modelo, entrada(["na verdade eu era registrado"], etapa="desqualificado",
                                                  prod=prod, fatos=fatos, historico=historico))
    assert not any(e["tipo"] == "volta_ao_sdr_recusada" for e in saida.eventos)
    assert saida.etapa_depois == "sdr"
