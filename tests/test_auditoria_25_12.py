"""Causas novas da auditoria de 23 a 25/12 (822 leads lidos). Conversas anonimizadas; sem IA paga."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.cerebro import situacoes as s, turno
from app.followup import agente, regras

CONVITE = "Posso te explicar como funciona o Auxílio-Acidente?"
SAIDA = "Qual foi a última vez que você trabalhou de carteira assinada antes do acidente? Me diz o mês e o ano, pode ser aproximado."


def _m(autor: str, texto: str) -> dict:
    return {"autor": autor, "texto": texto}


def _saida(**fatos) -> SimpleNamespace:
    return SimpleNamespace(fatos_novos=[], fatos_depois=dict(fatos), contexto={}, eventos=[])


@pytest.mark.parametrize("fala", ["Só mi deixa", "Não quero mais assunto", "No momento não tenho interesse ok", "Esquece",
                                  "Obgd vamos pegar outro advogado mais próximo", "Amém foi bom ti conhecer", "Deixa pra lá"])
def test_recusa_encerra_a_cobranca(fala):
    assert s.recusou_seguir([_m("você", CONVITE)], [fala])


def test_recusa_vale_ate_o_lead_voltar_com_assunto():
    antes = [_m("você", CONVITE), _m("lead", "No momento não tenho interesse ok, feliz Natal"), _m("você", "Feliz Natal!")]
    assert s.recusou_seguir(antes, ["[O lead enviou um vídeo.]"]) and s.recusou_seguir(antes, ["Amém"])
    assert not s.recusou_seguir(antes, ["Quanto vocês cobram?"])
    assert not s.recusou_seguir([*antes, _m("lead", "Quanto vocês cobram?"), _m("você", "5 parcelas.")], ["Ok"])


def test_nao_quero_so_vale_para_o_convite():
    assert s.recusou_seguir([_m("você", CONVITE)], ["Não quero"])
    assert not s.recusou_seguir([_m("você", "Você quer receber por e-mail ou por aqui?")], ["Não quero"])
    assert not s.recusou_seguir([_m("você", CONVITE)], ["Esquece, eu não consigo mais pegar peso"])


def test_esquece_com_a_sequela_nao_e_desistir():
    assert not turno._LEAD_DESISTIU.search(turno.normalizar_texto("Esquece, eu não consigo mais pegar peso"))
    assert turno._LEAD_DESISTIU.search(turno.normalizar_texto("Esquece"))


def test_ja_falou_com_a_equipe_e_cliente_antigo():
    for fala in ("Já falei com sua equipe", "Já falei com uma pessoa daí já passei todas as informações"):
        assert turno._cliente_antigo_inequivoco(SimpleNamespace(novas=[fala])), fala
    assert not turno._cliente_antigo_inequivoco(SimpleNamespace(novas=["Já falei com uma pessoa do INSS"]))


def _troca(cep_novo: bool = False, **do_lead):
    marca = {"endereco": "Rua das Flores", "cidade": "Contagem"}
    entrada = SimpleNamespace(fatos={"cep": "32000-000", turno.MARCA_ENDERECO_DO_CEP: marca})
    saida = _saida(cep="32000-000", **do_lead)
    saida.fatos_novos = [{"chave": k, "valor": v, "fonte": "extrator"} for k, v in do_lead.items()]
    if cep_novo:
        saida.fatos_novos.append({"chave": "cep", "valor": "32600-000", "fonte": "extrator"})
    turno._cep_do_endereco_antigo(entrada, saida)
    return saida


def test_cep_do_endereco_antigo_sai():
    saida = _troca(endereco="Rua Nova", cidade="Betim")
    assert saida.fatos_depois["cep"] == "" and "32000-000" in saida.contexto["cep_do_endereco_antigo"]
    assert _troca(endereco="Rua Nova").fatos_depois["cep"] == ""


def test_cep_fica_quando_o_endereco_e_o_mesmo():
    assert _troca(cidade="contagem").fatos_depois["cep"] == "32000-000"
    assert _troca(endereco="R. das Flores, 210").fatos_depois["cep"] == "32000-000"
    assert _troca(cep_novo=True, cidade="Betim").fatos_depois["cep"] == "32000-000"      # o CEP novo segue o caminho de sempre


def test_nao_lembro_duas_vezes_para_de_perguntar():
    uma = [_m("você", SAIDA)]
    assert not s.nao_lembra_da_saida(uma, ["Não lembro"])
    duas = [*uma, _m("lead", "Não lembro"), _m("você", "Basta saber se saiu do emprego com carteira menos de um ano antes. Foi menos de um ano: sim, não ou não lembro?")]
    assert s.nao_lembra_da_saida(duas, ["Não lembro"])
    outra = [*uma, _m("lead", "Não lembro"), _m("você", "Por quanto tempo recebeu o auxílio-doença?")]
    assert not s.nao_lembra_da_saida(outra, ["Não lembro"])


def test_advogado_da_aposentadoria():
    pergunta = [_m("você", "Só pra confirmar: esse contrato era para o pedido de Auxílio-Acidente ou para a aposentadoria?")]
    saida = _saida()
    turno._aposentadoria_pedida_pela_fala(SimpleNamespace(historico=pergunta, novas=["Aposentadoria"]), saida)
    assert saida.fatos_depois["aposentadoria_pedida"] == "sim"
    assert not s.advogado_da_aposentadoria(pergunta, ["Auxílio acidente"])
    assert not s.advogado_da_aposentadoria([_m("você", "Você recebe pensão ou aposentadoria?")], ["Aposentadoria"])


def test_todo_motivo_que_encerra_tem_frase():
    papeis = {"desqualificado": {"mensagem_troca": "Não vamos conseguir seguir."}}
    for chave in turno._CONFIRMA_NO_SDR_DO_AA:
        assert turno._explicou_o_motivo([turno.PORQUE_NAO_SEGUE[chave]], papeis)


def test_caso_de_outra_pessoa():
    assert s.caso_de_outra_pessoa(["A minha esposa está com problema de psiquiatria, sem poder trabalhar, porque o INSS recusou"])
    assert s.caso_de_outra_pessoa(["Queria que visse os dois processos, o da minha esposa e o meu", "Não é acidente de trabalho"])
    assert not s.caso_de_outra_pessoa(["Meu marido sofreu um acidente e o INSS negou"])
    assert not s.caso_de_outra_pessoa(["Minha esposa disse que o acidente dá direito"])
    assert not s.caso_de_outra_pessoa(["Minha mãe tem túnel do carpo e o INSS negou"])


def test_gasto_sem_valor():
    pergunta = _m("você", "Vocês têm gastos fixos por mês com o seu tratamento, como remédios?")
    aberto = [pergunta.copy() | {"texto": "Tem gastos fixos por mês com o tratamento?"}]
    assert s.gasto_sem_valor(aberto, ["Tenho"]) and s.gasto_sem_valor([pergunta], ["Tenho"])
    assert s.gasto_sem_valor([*aberto, _m("lead", "Tenho"), _m("você", "Sua esposa ganha R$ 2.500?")], ["Sim"])
    assert not s.gasto_sem_valor([*aberto, _m("lead", "Tenho"), _m("você", "Quanto gastam por mês?")], ["300 reais"])
    assert not s.gasto_sem_valor(aberto, ["Não"]) and not s.gasto_sem_valor(aberto, ["Uns 400 reais"])


def test_medo_do_emprego():
    assert s.medo_do_emprego(["Isso não vai mexer no meu trabalho não, né?"])
    assert not s.medo_do_emprego(["Atrapalha no meu trabalho"])
    toque = SimpleNamespace(familia="auxilio_acidente", etapa="contratos")
    assert "empresa" in agente.problema_da_mensagem(["Não posso afirmar que a empresa não ficará sabendo."], [], "", toque)


def test_oculos_nao_e_nao_saber_ler():
    assert turno._so_falou_da_vista(SimpleNamespace(novas=["Eu nunca usei óculos, agora tô tendo que usar"]))
    assert not turno._so_falou_da_vista(SimpleNamespace(novas=["Tô sem óculos, não consigo ler"]))


def test_deixa_para_2027_e_pausa():
    fala = "Vamos Deicha pra 2027"
    assert agente.pediu_outro_dia(fala) == fala
    assert agente.quando_pediu(fala, datetime(2026, 12, 25, 10)) == datetime(2027, 1, 5, 9)
    assert not agente.pediu_outro_dia("Sofri o acidente em 2023")


def test_lembrete_nao_sai_na_recusa_nem_na_pendencia_da_casa():
    assert agente.recusou_seguir([_m("ia", CONVITE), _m("lead", "Não quero"), _m("ia", "Sem problema!")])
    assert agente.pendencia_da_casa([_m("lead", "Qual a OAB do advogado?"), _m("ia", "Não tenho essa informação.")]) == "oab"
    assert not agente.pendencia_da_casa([_m("lead", "Qual a OAB do advogado?"), _m("ia", "OAB/MG 100.000")])
    assert not agente.pendencia_da_casa([_m("lead", "Qual a OAB do advogado?"), _m("humano", "É o doutor Paulo")])
    assert agente.pendencia_da_casa([_m("humano", "Ainda hoje irei fazer o seu contrato"), _m("lead", "No aguardo")]) == "contrato"
    assert regras.pediu_para_parar("Só mi deixa") and regras.pediu_para_parar("Não ative mais em nome de Jesus")


def test_ajam_confirma_o_resumo():
    assert turno._e_um_sim("ajam")
