"""Causas novas da auditoria de 22 a 24/12 (393 leads lidos em 24/12). Conversas anonimizadas; sem IA paga."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx

from app.canal import tramitasign
from app.cerebro import catalogo, extrator, situacoes as s, turno
from app.followup import agente, regras

BR = timezone(timedelta(hours=-3))
PROMESSA = "Já recebi as suas informações e ainda hoje irei fazer o seu contrato e encaminhar para sua assinatura, tá bom."
NAO_GERADO = "ainda não foi gerado."
AA = {"catalogo": {"slug": "auxilio-acidente-v2"}}


def _m(autor: str, texto: str) -> dict:
    return {"autor": autor, "texto": texto}


def test_promessa_da_equipe_nao_e_contrato_enviado():
    promete = SimpleNamespace(historico=[_m("atendente", PROMESSA)])
    mandou = SimpleNamespace(historico=[_m("atendente", "Segue o link para assinar: https://app.zapsign.com.br/x")])
    assert not turno._contrato_enviado_pela_equipe(promete, "closer")
    assert turno._contrato_enviado_pela_equipe(mandou, "closer")


def test_contrato_que_nao_existe():
    linha = s.linha_contrato_que_nao_existe([_m("atendente", PROMESSA)], ["No aguardo"], NAO_GERADO)
    assert "AINDA NÃO EXISTE" in linha and "irei fazer o seu contrato" in linha and "analise_humana" in linha
    disse = s.linha_contrato_que_nao_existe([_m("você", "O contrato já foi enviado para assinatura.")], ["ok"], NAO_GERADO)
    assert "corrija" in disse
    assert s.linha_contrato_que_nao_existe([], ["Não chegou e-mail nenhum"], NAO_GERADO)
    # Já existe no sistema, ou a equipe já mandou o link dela: nada muda.
    assert s.linha_contrato_que_nao_existe([_m("atendente", PROMESSA)], ["No aguardo"], "já foi gerado (versão 1)") is None
    assert s.linha_contrato_que_nao_existe([_m("atendente", PROMESSA), _m("atendente", "https://app.zapsign.com.br/v/1")],
                                           ["ok"], NAO_GERADO) is None
    assert s.linha_contrato_que_nao_existe([_m("você", "Qual é o seu CEP?")], ["24000000"], NAO_GERADO) is None


def test_email_recusado_nao_vira_erro_de_modelo():
    erro = tramitasign._erro(httpx.Response(422, json={"errors": ["Email: não é válido"]}))
    assert erro.motivo == "email_recusado" and not erro.do_escritorio
    outro = tramitasign._erro(httpx.Response(422, json={"errors": ["Email: não é válido", "Modelo: não encontrado"]}))
    assert outro.motivo == "modelo"


def test_o_que_a_equipe_combinou_vale():
    linha = s.linha_combinado_da_equipe([
        _m("atendente", "Verifiquei com o financeiro e se você fechar conosco hoje, fixamos em 4 salários."),
        _m("lead", "Você consegue colocar prioridade no meu processo?"), _m("atendente", "Consigo sim")])
    assert "4 salários" in linha and "prioridade" in linha and "vale mais que o card" in linha
    assert s.linha_combinado_da_equipe([_m("atendente", "Cobramos 5 benefícios e 30% dos atrasados.")]) is None
    assert s.linha_combinado_da_equipe([_m("você", "fixamos em 4 salários")]) is None


def test_sim_no_lugar_da_data():
    pergunta = "Antes do acidente, você já trabalhou de carteira assinada? Se sim, quando saiu desse emprego?"
    assert "peça só ela" in s.linha_sim_sem_data([_m("você", pergunta)], ["sim"])
    assert s.linha_sim_sem_data([_m("você", pergunta)], ["sim, em 2022"]) is None
    assert s.linha_sim_sem_data([_m("você", "Fábio, você estava registrado quando o acidente aconteceu?")], ["Sim"]) is None
    assert s.linha_sim_sem_data([_m("você", "Quando aconteceu o acidente, você estava de carteira assinada?")], ["Sim"]) is None
    assert s.linha_sim_sem_data([_m("você", "Fábio, em que mês e ano foi o acidente, mais ou menos?")], ["ok"])


def test_renda_da_semana():
    antes = [_m("você", "Quanto você ganha com as diárias?")]
    assert "NÃO por mês" in s.linha_renda_por_semana(antes, ["Faço 3 diárias de 150 por semana"])
    assert s.linha_renda_por_semana(antes, ["dá uns 1800 por mês, trabalho por dia"]) is None


def test_oab_fora_do_cadastro():
    assert "analise_humana" in s.linha_oab_sem_cadastro(["Qual advogado responsável"], "Endereço: Rua X, 10")
    assert s.linha_oab_sem_cadastro(["Qual a OAB?"], "Dra. Fulana, OAB/MG 100.200") is None
    assert s.linha_oab_sem_cadastro(["Quero saber do benefício"], "") is None


def test_recebe_o_bpc_desqualifica_no_auxilio():
    pergunta = [_m("você", "Esse BPC/LOAS por idade é seu e você recebe atualmente?")]
    assert s.recebe_bpc_proprio(pergunta, ["Sim"]) and not s.recebe_bpc_proprio(pergunta, ["não"])
    assert s.recebe_bpc_proprio([], ["Eu já recebo o BPC"])
    for fala in ("Não recebo BPC", "recebo o loas do meu filho", "minha mãe recebe loas", "se eu receber o bpc"):
        assert not s.recebe_bpc_proprio([], [fala]), fala
    assert catalogo.motivo_de_desqualificar(AA, {"recebe_bpc": "sim"}) == ("recebe_bpc", "sim")
    assert catalogo.motivo_de_desqualificar({"catalogo": {"slug": "bpc-idoso-v2"}}, {"recebe_bpc": "sim"}) is None


def test_renda_acima_mesmo_com_os_gastos(monkeypatch):
    produto = SimpleNamespace(config={"catalogo": {"slug": "bpc-adulto-v2"}})
    monkeypatch.setattr(turno, "_gastos_ja_resolvidos", lambda *a: True)
    monkeypatch.setattr(turno, "_gastos_ditos", lambda *a: 300)
    assert turno._renda_acima_mesmo_com_gastos(None, produto, {"renda_total_reais": 3000, "pessoas_na_casa": 1})
    assert not turno._renda_acima_mesmo_com_gastos(None, produto, {"renda_total_reais": 1200, "pessoas_na_casa": 1})


def test_cliente_que_escreveu_no_outro_numero():
    busca = turno._CLIENTE_ANTIGO_PELA_FALA.search
    assert busca(turno.normalizar_texto("Mandei msg no outro número dia 1 e até agora não tive resposta Sobre a perícia"))
    assert not busca(turno.normalizar_texto("Vou te mandar do outro número"))


def test_advogado_que_ja_entrou():
    fala = extrator.normalizar("foi negado, aí já entrou com advogado, sabe? Só que eles não me respondeu ainda")
    assert extrator._ADVOGADO_HOJE.search(fala)
    assert not extrator._ADVOGADO_HOJE.search(extrator.normalizar("já entrei com um advogado de outro estado mas não deu certo"))


def test_nao_ligue_mais():
    assert regras.pediu_para_parar("Por favor, não ligue mais pra mim, eu tenho meu advogado já")
    assert not regras.pediu_para_parar("não ligue mais, me manda mensagem")
    assert not regras.pediu_para_parar("Faz tempo que ela não me liga mais")


def test_so_em_janeiro_segura_ate_janeiro():
    dita = datetime(2026, 12, 21, 9, 15, tzinfo=BR)
    fala = "Estou de férias só janeiro obrigado"
    espera = agente.esperar_ate([{"autor": "lead", "texto": fala, "quando": dita}], dita, datetime(2026, 12, 24, 11, tzinfo=BR))
    assert espera and (espera[0].year, espera[0].month, espera[0].day) == (2027, 1, 5)
    assert turno.horas_da_pausa([fala], dita) > 300


def test_romano_da_rua():
    assert s.endereco_como_ele_escreveu("Avenida João XXI, 10", ["Avenida João XXIII 10"]) == "Avenida João XXIII, 10"
    assert s.endereco_como_ele_escreveu("Avenida João XXIII", ["Avenida João XXIII"]) == ""
    assert s.endereco_como_ele_escreveu("Rua Pio X", ["bloco II da rua Pio X"]) == ""
