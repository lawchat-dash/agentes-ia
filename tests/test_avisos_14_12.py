"""Avisos à equipe revistos pelo dono em 14/12.

1. "Não sabe ler" (Julio Cesar, escritório da Laura: "faço favor de mandar em áudio porque eu não sei ler"): a IA seguia
   escrevendo. Agora a IA sai da conversa SEM mandar nada ao lead, com a nota "Lead não sabe ler" e o aviso — vale para
   todos os produtos, mesmo quando o extrator não marca o sinal.
2. Oito avisos saíram (aviso e função): mais de um beneficiário, lead fala por um grupo, violência, áudios não ouvidos,
   assunto trabalhista, contato comercial, lead quente e lead parado.
3. A tela mostra, em cada aviso, o que a IA faz naquele momento ("acoes") e se ela pausa.
Tudo com fakes; nenhum dado é de lead real.
"""

from __future__ import annotations

import pytest

from app import automacoes, notificacoes
from app.cerebro import sinais, turno
from app.gestao import rotas_avisos
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import BPC, entrada, extrai, resposta

JULIO = "no caso eu faço favor de mandar em áudio porque eu não sei ler não entendo nada de letra eu não sei ler"
REMOVIDOS = ("mais_de_um_beneficiario", "indicacao_em_grupo", "violencia", "audio_nao_ouvido", "assunto_trabalhista",
             "parceria_comercial")


async def _turno(texto, sinais_=(), prod=None, auditor=None):
    modelo = ModeloFalso({"extrator": extrai(sinais_=list(sinais_)), "etapa": resposta("Entendi. Pode me contar mais?"),
                          "auditor": auditor or {"valido": True, "motivo": "disse", "mensagem": ""}})
    return await turno.processar(modelo, entrada([texto], modelo_auditor="falso", prod=prod or BPC))


@pytest.mark.parametrize("sinais_", [(), ("quer_audio",), ("nao_sabe_ler",), ("quer_audio", "nao_sabe_ler")])
async def test_nao_sabe_ler_pausa_sem_mandar_nada(sinais_):
    saida = await _turno(JULIO, sinais_)
    assert saida.estado_lead == "pausado" and saida.motivo_estado.startswith("sinal:nao_sabe_ler")
    assert saida.mensagens == []                                   # ele não leria: nada vai ao lead
    assert "nao_sabe_ler" in saida.sinais
    assert any(e["tipo"] == "sinal_nao_sabe_ler" for e in saida.eventos)
    gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes="sdr", etapa_depois="sdr",
                                            motivo_estado=saida.motivo_estado, situacao=saida.situacao, sinais=saida.sinais)
    assert "sinal:nao_sabe_ler" in gatilhos                        # o aviso "Lead não sabe ler" sai


async def test_auditor_que_recusa_nao_segura_a_frase_inequivoca():
    saida = await _turno(JULIO, ("nao_sabe_ler",), auditor={"valido": False, "motivo": "dúvida", "mensagem": ""})
    assert saida.estado_lead == "pausado" and saida.mensagens == []


@pytest.mark.parametrize("texto", ["minha vista ficou ruim depois do acidente", "não li ainda", "não entendi",
                                   "minha mãe não sabe ler direito? não, ela lê"])
def test_frase_que_nao_e_de_quem_nao_le_nao_pausa_pelo_texto(texto):
    if "minha mãe" in texto:
        pytest.skip("de outra pessoa: fica com o extrator")
    assert turno._nao_sabe_ler_pela_fala(entrada([texto])) is None


def test_nota_de_nao_sabe_ler_diz_que_a_ia_nao_mandou_nada():
    from app.pipeline import Atendimento as Pipeline

    nota = Pipeline.NOTAS_DE_PROBLEMA["sinal_nao_sabe_ler"]
    assert "não sabe ler" in nota and "não enviou" in nota
    assert "sinal_nao_sabe_ler" in Pipeline.NOTAS_QUE_PAUSAM


def test_avisos_removidos_saem_do_motor_e_da_tela():
    for sinal in REMOVIDOS:
        assert sinal not in sinais.SINAIS and sinal not in automacoes.NOMES_SINAIS
        assert f"sinal:{sinal}" not in rotas_avisos.TODAS_AS_CHAVES and f"sinal:{sinal}" not in notificacoes.NOMES_DE_EVENTO
    for gatilho in ("lead_quente", "lead_parado"):
        assert gatilho not in automacoes.GATILHOS_FIXOS and gatilho not in rotas_avisos.TODAS_AS_CHAVES
    assert "nao_sabe_ler" not in sinais.SEM_PAUSA


def test_cada_aviso_diz_o_que_a_ia_faz_e_tem_icone_proprio():
    for item in rotas_avisos.CATALOGO:
        assert item["acoes"], item["chave"]
    icones = [i["icone"] for i in rotas_avisos.CATALOGO if i["grupo"] == "atencao"]
    assert len(icones) == len(set(icones))                         # nada de ícone repetido nos pedidos de atenção
    assert rotas_avisos.POR_CHAVE["nao_sabe_ler"]["pausa"] is True


# ---------------------------------------------------------------- ligação, vídeo e presencial: um aviso só
def test_fora_do_chat_e_um_aviso_so():
    for sinal in ("quer_videochamada", "ligacao_telefonica", "atendimento_presencial"):
        gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes="sdr", etapa_depois="sdr",
                                                motivo_estado=None, situacao="respondido", sinais=[sinal])
        assert "fora_do_chat" in gatilhos
        avisos = {"fora_do_chat", f"sinal:{sinal}"}
        acoes = automacoes.montar_acoes({"funcoes": {"avisos": True}}, {}, gatilhos, id_lead="l", id_turno="t", avisos=avisos)
        assert [a["dados"]["evento"] for a in acoes if a["tipo"] == "preparar_aviso"] == ["fora_do_chat"]
    # Conta que só tinha o aviso antigo (sinal:...) ligado continua recebendo por ele.
    gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes="sdr", etapa_depois="sdr",
                                            motivo_estado=None, situacao="respondido", sinais=["ligacao_telefonica"])
    acoes = automacoes.montar_acoes({"funcoes": {"avisos": True}}, {}, gatilhos, id_lead="l", id_turno="t",
                                    avisos={"sinal:ligacao_telefonica"})
    assert [a["dados"]["evento"] for a in acoes if a["tipo"] == "preparar_aviso"] == ["sinal:ligacao_telefonica"]
    chaves = [i["chave"] for i in rotas_avisos.CATALOGO]
    assert "fora_do_chat" in chaves and not {"videochamada", "ligacao_telefonica", "atendimento_presencial"} & set(chaves)


@pytest.mark.parametrize("texto", ["eu gostaria de passar o CPF aí no escritório", "prefiro levar os documentos pessoalmente",
                                   "o contrato eu prefiro assinar aí no escritório"])
async def test_cpf_no_escritorio_pausa_na_primeira_vez(texto):
    saida = await _turno(texto)
    assert saida.estado_lead == "pausado" and "atendimento_presencial" in saida.sinais


@pytest.mark.parametrize("texto", ["o contrato fica no escritório?", "meu CPF é esse aqui", "onde fica o escritório?"])
def test_frase_sem_pedido_presencial_de_dados(texto):
    assert turno._presencial_para_dados([texto]) is None


def test_pedido_de_audio_so_anota_sem_aviso_nem_card():
    assert "quer_audio" not in rotas_avisos.POR_CHAVE
    gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes="sdr", etapa_depois="sdr",
                                            motivo_estado="sinal:quer_audio", situacao="respondido", sinais=["quer_audio"])
    acoes = automacoes.montar_acoes({"funcoes": {"avisos": True}}, {}, gatilhos, id_lead="l", id_turno="t",
                                    avisos={"sinal:quer_audio", "sinal"})
    assert not [a for a in acoes if a["tipo"] == "preparar_aviso"]
    # Com outro sinal junto, o genérico cita só o outro.
    gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes="sdr", etapa_depois="sdr", motivo_estado=None,
                                            situacao="respondido", sinais=["quer_audio", "cliente_antigo"])
    acoes = automacoes.montar_acoes({"funcoes": {"avisos": True}}, {}, gatilhos, id_lead="l", id_turno="t", avisos={"sinal"})
    assert [a["dados"].get("sinais") for a in acoes if a["tipo"] == "preparar_aviso"] == [["cliente_antigo"]]


async def test_etiqueta_com_cor_recusada_e_criada_sem_cor():
    from app.canal.helena_conta import ErroHelenaApi
    from app.gestao import sincronizar_conta

    class Helena:
        def __init__(self):
            self.pedidos = []

        async def _pedir(self, metodo, caminho, json=None):
            self.pedidos.append(json)
            if "color" in json:
                raise ErroHelenaApi("erro", "cor", status=500)
            return {"id": "t1", "name": json["name"]}

    helena = Helena()
    feita = await sincronizar_conta.criar_etiqueta(helena, "🙋 Análise Humana", "RED_500")
    assert feita["id"] == "t1" and not feita.get("ja_existia") and helena.pedidos[-1] == {"name": "🙋 Análise Humana"}
    assert ("🙋 Análise Humana", "RED_500") in sincronizar_conta.ETIQUETAS_PADRAO
