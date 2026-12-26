"""Causas novas da auditoria de 24 a 26/12 (851 leads lidos). Conversas anonimizadas; sem IA paga."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import acoes, versao
from app.cerebro import catalogo, resposta_curta, situacoes as s, turno
from app.cerebro.extrator import normalizar
from tests.test_auditoria_25_12 import _codigos, _m, _turno

SAIDA = "Em que mês e ano você saiu do último emprego de carteira assinada antes do acidente?"


def _entrada(novas, historico=(), etapa="sdr", **fatos):
    return SimpleNamespace(novas=novas, historico=list(historico), fatos=fatos, etapa=etapa, agora=datetime(2026, 12, 26), novas_de_audio=[])


def _saida(novos=(), **depois):
    return SimpleNamespace(fatos_novos=[{"chave": k, "valor": v, "trecho": str(v), "fonte": "extrator"} for k, v in novos],
                           fatos_depois={**depois, **dict(novos)}, contexto={}, eventos=[], intencoes={}, sinais=[])


# ------------------------------------------------------------------ quem não tem direito
def test_idade_por_extenso_e_acidente_na_infancia():
    assert turno._idade_do_lead_no_acidente(["Eu tinha dez anos agora tenho 25"]) == 10
    assert turno._acidente_de_crianca(["Eu tinha dez anos agora tenho 25"])
    assert not turno._acidente_de_crianca(["eu tava com sete anos da empresa"])
    assert not turno._acidente_de_crianca(["ele estava com oito anos, mais ou menos, carteira assinada"])
    assert turno._idade_do_lead_no_acidente(["eu tinha dez anos de carteira"]) is None


@pytest.mark.parametrize("pergunta,fala", [
    ("Você recebeu auxílio-doença na época do acidente?", "Sim até meados de 2019 aí mudou pra auxílio acidente"),
    ("Você ainda recebe hoje o auxílio-acidente que começou depois do auxílio-doença?", "Sim segundo informações é pro resto da vida"),
])
def test_ja_recebe_o_auxilio_acidente(pergunta, fala):
    entrada, saida = _entrada([fala], [_m("você", pergunta)]), _saida()
    turno._ja_recebe_aa_pela_fala(entrada, saida)
    turno._ja_recebe_era_auxilio_doenca(entrada, saida)
    assert saida.fatos_depois["ja_recebe_auxilio_acidente"] == "sim"


def test_auxilio_doenca_nao_vira_auxilio_acidente():
    for pergunta, fala in (("Você ainda recebe hoje o auxílio-acidente?", "Sim, recebi o auxílio-doença por 3 meses"),
                           ("Você ainda recebe hoje o auxílio-acidente?", "Não"),
                           ("Você recebeu auxílio-doença?", "Sim, dá pra virar auxílio acidente?")):
        saida = _saida()
        turno._ja_recebe_aa_pela_fala(_entrada([fala], [_m("você", pergunta)]), saida)
        assert "ja_recebe_auxilio_acidente" not in saida.fatos_depois, fala


def test_ja_teve_advogado_no_caso():
    pergunta = [_m("você", "Você já possui advogado atuando no pedido de Auxílio-Acidente?")]
    saida = _saida([("tem_advogado_no_caso", "nao")])
    turno._advogado_pela_fala(_entrada(["Não tenho mais advogado cuidando"], [], tem_advogado_no_caso="sim"), saida)
    assert saida.fatos_depois["tem_advogado_no_caso"] == "sim"
    saida = _saida()
    turno._advogado_pela_fala(_entrada(["Tava com um ali mais to achando meio devagar"], pergunta), saida)
    assert saida.fatos_depois["tem_advogado_no_caso"] == "sim"
    saida = _saida([("tem_advogado_no_caso", "nao")])
    turno._advogado_pela_fala(_entrada(["Não tenho advogado"], pergunta), saida)
    assert saida.fatos_depois["tem_advogado_no_caso"] == "nao"


def test_carteira_de_outro_emprego_nao_e_o_da_data():
    fora, dentro = "Esse trabalho em São Paulo era de carteira assinada?", "Na época do acidente, esse emprego na obra era de carteira assinada?"
    assert resposta_curta.carteira_de_outro_tempo(normalizar(fora)) and not resposta_curta.carteira_de_outro_tempo(normalizar(dentro))


def test_faz_tres_meses_e_ate_hoje():
    saida = _saida([("demissao_meses_antes_do_acidente", 3)], acidente_ano=2006)
    turno._tempo_ate_hoje(_entrada(["Faz 3 meses"], [_m("você", SAIDA)]), saida)
    assert "demissao_meses_antes_do_acidente" not in saida.fatos_depois and "2006" in saida.contexto["tempo_ate_hoje"]
    saida = _saida([("demissao_meses_antes_do_acidente", 3)], acidente_ano=2006)
    turno._tempo_ate_hoje(_entrada(["Uns 3 meses antes"], [_m("você", SAIDA)]), saida)
    assert saida.fatos_depois["demissao_meses_antes_do_acidente"] == 3


# ------------------------------------------------------------------ recusa e engano
def test_nao_a_quer_continuar_e_recusa():
    convite = [_m("você", "Quem decide é você. Quer que a gente continue com seu caso: sim ou não?")]
    assert s.recusou_seguir(convite, ["Não"]) and not s.recusou_seguir(convite, ["Não entendi"])
    assert not s.recusou_seguir([_m("você", "Recebeu seguro-desemprego?")], ["Não"])


def test_nao_te_conheco_so_na_segunda_vez():
    antes = [_m("você", "O que aconteceu no acidente?")]
    assert not s.recusou_seguir(antes, ["Eu não te conheço."])
    assert s.recusou_seguir([*antes, _m("lead", "Eu não te conheço."), _m("você", "Somos o escritório.")], ["Eu não te conheço."])


def test_deixa_quieto_e_golpe():
    assert s.recusou_seguir([], ["Isso tá parecendo golpe deixa quieto tá pedindo nome idade cpf"])
    assert not s.recusou_seguir([], ["Deixa quieto", "Tenho 61 anos"])


@pytest.mark.parametrize("fala", ["Não fui eu que mandei a mensagem você entrou aqui sem pedir licença",
                                  "Desculpa, eu não quero nada aperto e errado, tá?"])
def test_engano_dito_de_outro_jeito(fala):
    assert turno.engano_explicito([fala]) and turno._ENGANO_FORTE.search(turno.normalizar_texto(fala))
    assert not turno.engano_explicito(["Não fui eu que causei o acidente"])


def test_a_leitura_da_recusa_vale_sem_frase_decorada():
    assert "recusou" in catalogo.INTENCOES

    def le(*novas, **intencoes):
        saida = _saida()
        saida.intencoes = {"recusou": True, **intencoes}
        return turno._recusa_pela_leitura(_entrada(list(novas)), saida)
    assert le("Prefiro não mexer com isso agora na minha vida")
    assert not le("Não") and not le("Como funciona isso?") and not le("Depois eu te chamo", pausa_temporaria=True)
    assert not le("Não tenho laudo nenhum")


def test_nao_topa_por_aqui():
    topa = [_m("você", "Por aqui é mais ágil. Você topa seguir por aqui?")]
    assert s.nao_quer_por_aqui(topa, ["Não  é ruim de explicar a minha situação"])
    assert not s.nao_quer_por_aqui(topa, ["Não tem problema"]) and not s.nao_quer_por_aqui(topa, ["Sim"])


def test_registro_na_ordem_e_a_oab():
    assert s.linha_oab_sem_cadastro(["Pode me informar seu registro na ordem?"], "Endereço: Rua A, 10")


# ------------------------------------------------------------------ entendeu errado ou repetiu
def test_nome_da_rua_nao_vira_o_nome():
    fala, cep = "Marília Pereira Souza 4721 casa 2 Centro", [_m("você", "Para incluir seu endereço no contrato, qual é o seu CEP?")]
    entrada = _entrada([fala], cep, etapa="contratos", nome="João Santos da Rosa", nome_completo="João Santos da Rosa")
    saida = _saida([("nome", "Marília Pereira Souza"), ("nome_completo", "Marília Pereira Souza")])
    turno._nome_que_e_a_rua(entrada, saida)
    assert saida.fatos_depois["nome"] == saida.fatos_depois["nome_completo"] == "João Santos da Rosa"


def test_nome_corrigido_pelo_lead_continua_valendo():
    pede = [_m("você", "Qual é o seu nome completo?")]
    assert not s.nome_veio_do_endereco("Ana Maria Lima", "Nena", pede, ["Ana Maria Lima"])
    assert not s.nome_veio_do_endereco("Ana Lima", "Nena", [_m("você", "Qual o CEP?")], ["Meu nome é Ana Lima"])


def test_sim_a_data_confirmada_grava():
    pergunta = "Só pra confirmar: você saiu do emprego de carteira assinada antes do acidente, em agosto de 2024? Responda sim ou não."
    saida = _saida()
    turno._data_confirmada_pela_pergunta(_entrada(["Eu trabalhava de porteiro e aconteceu isso", "Sim"], [_m("você", pergunta)]), saida)
    assert saida.fatos_depois == {"demissao_mes": 8, "demissao_ano": 2024}


def test_periodo_de_carteira_diz_a_saida():
    fala = "Então, é o que eu falei, antes do acidente, trabalhei de 90 a 99 na empresa. Aí saí, fiquei sem registro de 99 até 2006."
    saida = _saida(acidente_ano=2002, demissao_ano=2020, vinculo_na_data="empregado_sem_registro")
    turno._saida_pelo_periodo(_entrada([fala]), saida)
    assert saida.fatos_depois["demissao_ano"] == 1999
    assert s.saida_pelo_periodo(["trabalhei de 2000 a 2010 na firma"], 2005) is None
    assert s.saida_pelo_periodo(["trabalhei de 2000 a 2004 sem registro"], 2005) is None


def test_ate_depois_do_combinado_nao_puxa_o_roteiro():
    combinado = [_m("lead", "amanhã podemos falar mais"), _m("você", "Combinado! Te chamo amanhã, sábado.")]
    assert turno._linha_ok_ao_combinado(_entrada(["Até"], combinado))
    assert not turno._linha_ok_ao_combinado(_entrada(["Quanto custa?"], combinado))


def test_enganada_no_relato_nao_e_golpe():
    assert not turno._lead_desconfia(["Eu fiquei enganada lá na roça, mais de 10 dias"])
    assert turno._lead_desconfia(["Já fui enganada por advogado"])


def test_assunto_antigo_nao_volta():
    vaquinha = [_m("você", "Não consigo contribuir ou compartilhar a vaquinha por aqui."), _m("lead", "Fora do trabalho"), _m("você", "Quando foi?")]
    assert s.recusa_de_assunto_antigo(["Não consigo contribuir com a vaquinha por aqui."], vaquinha, ["22 10 2025"])
    assert not s.recusa_de_assunto_antigo(["Não consigo contribuir com a vaquinha por aqui."], vaquinha, ["E a vaquinha?"])


def test_nao_pede_licenca_com_os_dados_na_mao():
    assert s.pede_licenca_de_novo(["Perfeito! Posso começar a sua ficha?"], {"cpf": "1", "cep": "2"})
    assert not s.pede_licenca_de_novo(["Perfeito! Posso começar a sua ficha?"], {"nome": "Ana"})


def test_dois_acidentes_falta_um():
    escolheu = [_m("você", "Vou seguir pelo acidente do tornozelo."), _m("lead", "ok"), _m("você", "Quando saiu do emprego?")]
    assert s.falta_o_outro_acidente(escolheu)
    assert not s.falta_o_outro_acidente([*escolheu, _m("você", "E no outro acidente, você era registrado?")])


# ------------------------------------------------------------------ turno inteiro
async def test_turno_recusa_no_lembrete_da_assinatura():
    from tests.test_qualifica_14_12 import resposta

    saida = await _turno([resposta("Tudo bem. Ficou alguma dúvida sobre o contrato?"), resposta("Tudo bem, respeito sua decisão. Fico à disposição.")],
                         ["Não"], [_m("você", "Quer que a gente continue com seu caso: sim ou não?")], etapa="closer")
    assert "recusou_e_insistiu" in _codigos(saida)


# ------------------------------------------------------------------ horário do lembrete e versão no ar
@pytest.mark.parametrize("hora_utc,espera", [((26, 6, 22), 283), ((26, 14, 0), 0), ((26, 1, 3), 602), ((25, 22, 59), 0)])
def test_lembrete_do_contrato_so_das_8_as_20(hora_utc, espera):
    d, h, m = hora_utc
    assert acoes.minutos_ate_o_horario(datetime(2026, 12, d, h, m, tzinfo=timezone.utc)) == espera


def test_versao_e_estavel():
    assert versao.do_codigo() == versao.do_codigo() and len(versao.do_codigo()) == 10
