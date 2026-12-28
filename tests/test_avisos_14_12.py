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


# ---------------------------------------------------------------- quem não sabe ler: o lead x outra pessoa (14/12)
LEAD_NAO_LE = [
    JULIO, "não sei ler", "eu não sei ler direito", "mal sei ler", "sei ler muito pouco", "pouco sei ler moça",
    "sou analfabeto", "sou analfabeta", "sou meio analfabeto tô ouvindo", "não sei ler nem escrever", "eu não leio",
    "não consigo ler o que vc escreve", "não entendo nada de letra", "não conheço as letras", "não estudei, não sei ler",
    "só sei assinar meu nome", "só sei escrever meu nome", "quem lê pra mim é minha filha",
    "minha neta que lê as mensagens pra mim", "manda áudio que eu não leio", "eu não sei escrever",
    "escrita eu não entendo, manda áudio", "não entendo o que tá escrito", "tenho dificuldade pra ler", "leio muito mal",
]
OUTRA_PESSOA_OU_OUTRA_COISA = [
    "meu filho não sabe ler", "meu filho de 6 anos ainda não sabe ler nem escrever", "ele não sabe ler",
    "minha mãe é analfabeta", "meu pai não sabe ler, ele que é o caso", "ela não lê nada",
    "a criança não consegue ler na escola", "meu filho é autista e não aprendeu a ler", "não li ainda", "não entendi",
    "não li a mensagem", "ainda não li o contrato", "não consegui ler o pdf, não abriu", "o laudo diz que ele não sabe ler",
    "minha esposa que é analfabeta", "não sei se ele sabe ler", "estou dirigindo não consigo ler agora",
    "não leio inglês", "sei ler sim",
]


@pytest.mark.parametrize("texto", LEAD_NAO_LE)
def test_lead_que_diz_que_nao_le_pausa_pela_fala(texto):
    assert turno._nao_sabe_ler_pela_fala(entrada([texto])) is not None


@pytest.mark.parametrize("texto", OUTRA_PESSOA_OU_OUTRA_COISA)
def test_outra_pessoa_ou_outra_coisa_nao_pausa_pela_fala(texto):
    assert turno._nao_sabe_ler_pela_fala(entrada([texto])) is None


@pytest.mark.parametrize("texto", ["meu filho de 6 anos ainda não sabe ler nem escrever", "minha mãe é analfabeta"])
async def test_extrator_que_marca_outra_pessoa_nao_pausa(texto):
    saida = await _turno(texto, ("nao_sabe_ler",))
    assert saida.estado_lead != "pausado" and "nao_sabe_ler" not in saida.sinais and saida.mensagens
    assert any(e["tipo"] == "nao_sabe_ler_de_outra_pessoa" for e in saida.eventos)


async def test_pedido_de_audio_por_causa_do_filho_nao_vira_nao_sabe_ler():
    saida = await _turno("manda áudio, meu filho não sabe ler e vai ouvir junto", ("quer_audio",))
    assert "nao_sabe_ler" not in saida.sinais


# ---------------------------------------------------------------- matriz: cada aviso em cada etapa (14/12)
_TODOS_OS_AVISOS = ({"fora_do_chat", "pediu_humano", "etapa:analise_manual", "sinal"}
                    | {f"sinal:{x}" for x in automacoes.NOMES_SINAIS})
MATRIZ = {  # sinal do extrator, fala, intenções, notificação do agente -> (pausa por etapa, aviso esperado)
    "analise_humana": (None, "tenho uma dúvida", {}, "analise_humana", "PPPP", "sinal:analise_humana"),
    "nao_sabe_ler": ("nao_sabe_ler", "manda áudio porque eu não sei ler", {}, "", "PPPP", "sinal:nao_sabe_ler"),
    "videochamada": ("quer_videochamada", "dá pra fazer chamada de vídeo?", {}, "", "PPPP", "fora_do_chat"),
    "ligacao": ("ligacao_telefonica", "pode me ligar?", {}, "", "PPPP", "fora_do_chat"),
    "presencial": ("atendimento_presencial", "prefiro ir pessoalmente no escritório", {}, "", "SSSS", "fora_do_chat"),
    "presencial_cpf": (None, "eu gostaria de passar o CPF aí no escritório", {}, "", "PPPP", "fora_do_chat"),
    "cliente_antigo": ("cliente_antigo", "já sou cliente de vocês", {}, "", "PPPP", "sinal:cliente_antigo"),
    "outro_beneficio": ("outro_beneficio", "na verdade quero aposentadoria por idade", {}, "", "PPPP", "sinal:outro_beneficio"),
    "muitas_objecoes": ("muitas_objecoes", "não confio, vou pensar", {}, "", "SSSS", "sinal:muitas_objecoes"),
    "deficiencia_auditiva": ("deficiencia_auditiva", "sou surda, não escuto áudio", {}, "", "SSSS",
                             "sinal:deficiencia_auditiva"),
    "foto_contrato": ("foto_contrato", "mandei a foto do contrato", {}, "", "SSSP", "sinal:foto_contrato"),
    "endereco": ("endereco_sem_falar", "não vou passar meu endereço", {}, "", "SSPP", "sinal:endereco_sem_falar"),
    "contrato_manual": ("contrato_manual", "quero assinar no papel", {}, "", "SSPP", "sinal:contrato_manual"),
    "dificuldade_assinatura": ("dificuldade_assinatura", "não consigo assinar, o link não abre", {}, "", "SSSS",
                               "sinal:dificuldade_assinatura"),
}
ETAPAS = ("sdr", "closer", "contratos", "assinatura")


@pytest.mark.parametrize("nome", list(MATRIZ))
async def test_matriz_de_avisos_por_etapa(nome):
    sinal, fala, intencoes, notificacao, pausas, evento = MATRIZ[nome]
    for etapa, pausa in zip(ETAPAS, pausas):
        modelo = ModeloFalso({"extrator": extrai(sinais_=[sinal] if sinal else [], intencoes=intencoes),
                              "auditor": {"valido": True, "motivo": "disse", "mensagem": "Combinado!"},
                              "etapa": resposta("Entendi. Pode me contar mais?", notificacao=notificacao)})
        saida = await turno.processar(modelo, entrada([fala], etapa=etapa, modelo_auditor="falso", prod=BPC))
        assert (saida.estado_lead == "pausado") is (pausa == "P"), (nome, etapa)
        gatilhos = automacoes.gatilhos_do_turno(
            primeira_resposta=False, etapa_antes=etapa, etapa_depois=saida.etapa_depois or etapa,
            motivo_estado=saida.motivo_estado, situacao=saida.situacao, sinais=saida.sinais, intencoes=saida.intencoes)
        eventos = [a["dados"]["evento"] for a in automacoes.montar_acoes(
            {"funcoes": {"avisos": True}}, {}, gatilhos, id_lead="l", id_turno="t", avisos=_TODOS_OS_AVISOS)
            if a["tipo"] == "preparar_aviso"]
        so_no_contrato = nome in ("foto_contrato", "endereco", "contrato_manual", "dificuldade_assinatura")
        antes_do_nosso = nome == "foto_contrato" and etapa == "contratos"      # 28/12: o contrato do escritório ainda não foi
        esperado = [] if antes_do_nosso or (so_no_contrato and etapa in ("sdr", "closer")) else [evento]
        assert eventos == esperado, (nome, etapa, eventos)


@pytest.mark.parametrize("etapa", ETAPAS)
async def test_pediu_pessoa_pela_segunda_vez_pausa_e_avisa_em_toda_etapa(etapa):
    modelo = ModeloFalso({"extrator": extrai(intencoes={"pediu_humano": True}), "etapa": resposta("Certo.")})
    saida = await turno.processar(modelo, entrada(["quero falar com uma pessoa"], etapa=etapa,
                                                  fatos={turno.MARCA_PEDIU_PESSOA: True}))
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "pediu_humano")


def test_cada_aviso_tem_emoji_proprio_e_grupo_por_origem():
    emojis = [i["emoji"] for i in rotas_avisos.CATALOGO]
    assert all(emojis) and len(emojis) == len(set(emojis))
    assert [g for g, _ in rotas_avisos.GRUPOS] == ["funil", "lead", "contrato", "sistema"]
    assert {i["grupo"] for i in rotas_avisos.CATALOGO} == {"funil", "lead", "contrato", "sistema"}
    assert set(rotas_avisos.SOBRE_OS_GRUPOS) == {"funil", "lead", "contrato", "sistema"}


# ---------------------------------------------------------------- videochamada oferecida no follow-up (dono, 20/12)
OFERTA = [{"autor": "lead", "texto": "vou pensar"},
          {"autor": "ia", "texto": "Dá para fazer uma *videochamada* com a nossa equipe.\n\nQuer que eu peça para marcarem com você?"}]


@pytest.mark.parametrize("etapa", ["closer", "contratos", "assinatura"])
@pytest.mark.parametrize("fala,com_dia", [("Sim", False), ("quero sim", False), ("pode ser", False), ("amanhã às 10", True)])
async def test_sim_para_a_videochamada_do_followup_avisa_a_equipe(etapa, fala, com_dia):
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Me passa o CPF?"),
                          "auditor": {"valido": False, "motivo": "confirmação solta", "mensagem": ""}})
    saida = await turno.processar(modelo, entrada([fala], etapa=etapa, modelo_auditor="falso", prod=BPC, historico=OFERTA))
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "sinal:quer_videochamada")
    texto = " ".join(str(m) for m in saida.mensagens)
    assert "videochamada" in texto and ("Qual dia" in texto) is (not com_dia)
    gatilhos = automacoes.gatilhos_do_turno(primeira_resposta=False, etapa_antes=etapa, etapa_depois=etapa,
                                            motivo_estado=saida.motivo_estado, situacao=saida.situacao, sinais=saida.sinais)
    assert "fora_do_chat" in gatilhos


@pytest.mark.parametrize("fala", ["não precisa", "prefiro por aqui mesmo", "depois eu vejo", "quanto custa?", "agora não", "sim, mas por mensagem"])
def test_quem_nao_aceitou_a_videochamada_segue_na_conversa(fala):
    assert turno._aceitou_videochamada(entrada([fala], historico=OFERTA)) is None


def test_sim_para_outra_pergunta_nao_e_videochamada():
    outra = [*OFERTA, {"autor": "lead", "texto": "não"}, {"autor": "ia", "texto": "Tudo bem. Posso seguir por aqui?"}]
    assert turno._aceitou_videochamada(entrada(["sim"], historico=outra)) is None
