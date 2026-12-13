"""Plano do motor (noite 2), grupo 1: prioridades (a), (b) e (c) da 2ª onda de conversas reais e as sobras da decisão 4.

Despedida e "fala depois" sem cobrança de pergunta, pergunta-tag fora da conta de perguntas juntas, "disse que enviou"
com negação, gravidez negada por inteiro, advogada de antes que não responde, risco à vida dito com outras palavras,
espera depois do áudio, fala transcrita marcada para o modelo e o card de honorários como fonte (só do Closer em
diante desde a atualização do dono de 29/11: preço só no Closer).
Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

import time

import pytest

from app.cerebro import base_conhecimento, catalogo, extrator, turno
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import (BPC, SM, codigos, conteudos, entrada, extrai, resposta, textos, tipos,
                                      turno_com)

FIM = [{"tipo": "texto", "texto": "Boa noite! Fico por aqui 😊"}]


# ---------------------------------------------------------------- (a) despedida e "fala depois" (C21, SM A12/A07)
@pytest.mark.parametrize("novas", [
    ["Obrigada, boa noite"], ["fica com Deus"], ["assim que eu terminar a consulta eu dou o retorno"],
    ["ela tá no médico, responde quando chegar"], ["quando minha filha chega ela fala com você"],
    ["Segunda conversamos"], ["depois eu mando"], ["amanhã"], ["ok, até amanhã dona Maria"],
    ["muito obrigada, Deus te abençoe"],
])
def test_despedida_e_fala_depois_nao_cobram_pergunta(novas):
    assert not turno._sem_pergunta_no_fim(FIM, "sdr", "", "", {}, novas)


@pytest.mark.parametrize("novas", [
    ["Boa noite, tenho uma dúvida sobre o laudo"], ["boa noite"], ["agora não tenho advogado"], ["não trabalho agora"],
    ["Obrigada"], ["obrigada, boa noite, tenho uma dúvida"], ["tchau?"],
])
def test_a_trava_da_pergunta_no_fim_continua(novas):
    assert turno._sem_pergunta_no_fim(FIM, "sdr", "", "", {}, novas)


def test_despedida_so_vale_na_ultima_mensagem_do_lote():
    assert turno._se_despediu(["meu filho tem 7 anos", "obrigada, boa noite"])
    assert not turno._se_despediu(["fica com Deus", "e o laudo, precisa?"])
    assert not turno._se_despediu(["fica com Deus", "ele tem laudo sim"])


def test_regra_da_conversa_traz_a_excecao_da_despedida():
    assert "o lead que se despediu" in catalogo.REGRAS_CONVERSA
    assert "retome a pergunta pendente quando ele voltar" in catalogo.REGRAS_CONVERSA


# ---------------------------------------------------------------- pendente 1: pergunta-tag (simulação de BPC)
def test_pergunta_tag_de_instrucao_nao_conta():
    assert turno._perguntas_juntas(["Não precisa mandar nada agora, tá? Me diz só a sua idade?"], "", False) == 1
    assert turno._perguntas_juntas(["Fica tranquila, viu? Qual a idade dele?"], "", False) == 1
    assert turno._perguntas_juntas(["Pode mandar quando puder, combinado? E ele mora com você?"], "", False) == 1
    assert turno._perguntas_juntas(["Tá? E quantos anos ele tem?"], "", False) == 1


def test_pergunta_de_fato_com_tag_continua_contando():
    # "Você tem laudo, né?" é eco de confirmação (_e_eco, que não muda) e sai da conta antes da tag; com "tá" ou "viu",
    # que não são eco, a pergunta de fato com a tag continua contando.
    assert turno._perguntas_juntas(["Você tem laudo, né? E quantos anos ele tem?"], "", False) == 1
    assert turno._perguntas_juntas(["Você tem laudo, tá? E quantos anos ele tem?"], "", False) == 2
    assert turno._perguntas_juntas(["Ele já recebe algum benefício, viu? E qual a idade dele?"], "", False) == 2
    # Sem vírgula a tag é a própria pergunta.
    assert turno._perguntas_juntas(["Como você tá? E qual a idade dele?"], "", False) == 2


# ---------------------------------------------------------------- pendente 2: "disse que enviou" com negação
def test_disse_que_enviou_ignora_a_negacao():
    assert not turno._disse_que_enviou("Por aqui eu ainda não te mandei nenhum documento, só o resumo.")
    assert not turno._disse_que_enviou("Eu nem mandei o contrato ainda, ele sai depois da confirmação.")
    assert turno._disse_que_enviou("Já te mandei o áudio explicando.")
    assert turno._disse_que_enviou("Não, eu já te enviei o link")
    assert turno._disse_que_enviou("Eu nem mandei o contrato ainda, mas já te mandei o áudio explicando.")
    # O que já valia antes continua.
    assert turno._disse_que_enviou("Enviei o contrato para o seu e-mail")
    assert not turno._disse_que_enviou("Você recebeu o áudio?")


async def test_guarda_disse_que_enviou_no_turno():
    _, saida = await turno_com(["e agora?"], "Por aqui eu ainda não te mandei nenhum documento, só o resumo. Posso seguir?")
    assert "disse_que_enviou" not in codigos(saida)
    _, saida = await turno_com(["e agora?"], "Já te mandei o áudio explicando. Conseguiu ouvir?")
    assert "disse_que_enviou" in codigos(saida)



async def test_guarda_disse_que_enviou_aceita_o_link_mandado_no_texto():
    # 13/12 (Coelho): o link de avaliação do Google foi no texto; a trava fazia a IA mandá-lo de novo como vídeo.
    _, saida = await turno_com(["5"], "Segue o link para avaliação ⬇️\nhttps://g.co/kgs/6EHhtGs")
    assert "disse_que_enviou" not in codigos(saida)


# ---------------------------------------------------------------- Maternidade A01: gravidez negada por inteiro
def _situacao(texto, fatos_ia=()):
    ex = extrator.Extracao(fatos=[extrator.FatoExtraido(c, v, t) for c, v, t in fatos_ia])
    extrator.pela_pergunta(ex, [], [texto], {}, SM.para_o_papel("sdr"))
    return next((f.valor for f in ex.fatos if f.chave == "situacao"), ""), ex.rejeitados


@pytest.mark.parametrize("texto, esperado", [
    ("Não, moça, eu não tô grávida, não.", ""), ("não estou grávida, meu filho nasceu em março", "pos_parto"),
    ("Não, tô grávida de 5 meses", "gestante"), ("não acredito que tô grávida!", "gestante"),
    ("é minha filha que tá grávida", "gestante"), ("não sei se tô grávida", ""),
    ("não sei se tô grávida de 3 ou 4 meses", "gestante"), ("to grávida de novo, meu filho nasceu em 2024", "gestante"),
])
def test_gravidez_negada(texto, esperado):
    assert _situacao(texto)[0] == esperado


def test_extrator_de_ia_com_gestante_negada_e_rejeitado():
    valor, rejeitados = _situacao("eu não estou grávida", [("situacao", "gestante", "estou grávida")])
    assert valor == "" and any(r["motivo"] == "nega_gravidez" for r in rejeitados)


# ---------------------------------------------------------------- Maternidade A03: advogada de antes que não responde
def _advogado(texto):
    ex = extrator.Extracao(fatos=[extrator.FatoExtraido("tem_advogado_no_caso", "sim", texto)])
    extrator.pela_pergunta(ex, [], [texto], {}, SM.para_o_papel("sdr"))
    return next((f.valor for f in ex.fatos if f.chave == "tem_advogado_no_caso"), ""), ex.rejeitados


@pytest.mark.parametrize("texto", ["tinha uma advogada mas ela não me responde mais", "a doutora sumiu, perdi o contato",
                                   "tinha falado com uma advogada ano passado"])
def test_advogado_de_antes_que_nao_responde_nao_e_sim(texto):
    valor, rejeitados = _advogado(texto)
    assert valor == "" and any(r["motivo"] == "advogado_de_antes" for r in rejeitados)


@pytest.mark.parametrize("texto", ["minha advogada ainda está cuidando, só demora pra responder",
                                   "tenho advogado mas ele não me responde mais"])
def test_advogado_de_hoje_continua_sim(texto):
    assert _advogado(texto)[0] == "sim"


# ---------------------------------------------------------------- Acidente A01, C22/C24: risco à vida
@pytest.mark.parametrize("novas", [["o certo é passar a corda no pescoço e não forçar mesmo"],
                                   ["melhor eu morrer de uma vez"], ["às vezes penso em me enforcar"]])
def test_risco_a_vida_novas_formas(novas):
    assert turno._risco_a_vida(novas)


@pytest.mark.parametrize("novas", [["estou com a corda no pescoço de tanta dívida"], ["tive que me jogar da moto"],
                                   ["vou me jogar de cabeça nisso"], ["a corda do varal arrebentou"],
                                   ["quase morri no acidente"], ["levei um tiro na perna"], ["vou morrer desse jeito"],
                                   ["ele me enforcou quando bebeu"]])
def test_risco_a_vida_sem_falso_positivo(novas):
    assert not turno._risco_a_vida(novas)


async def test_corda_no_pescoco_manda_o_cvv_e_avisa():
    _, saida = await turno_com(["o certo é passar a corda no pescoço e não forçar mesmo"], "Sinto muito. Quer seguir?")
    assert any(turno.TEXTO_CVV in t for t in textos(saida)) and "risco_a_vida" in tipos(saida)


async def test_cvv_indicado_pelo_modelo_grava_o_evento():
    _, saida = await turno_com(["eles não me amam, quero desaparecer"],
                               "Sinto muito que você esteja se sentindo assim. Se puder, ligue 188, o CVV: é de graça, "
                               "24 horas.")
    evento = next(e for e in saida.eventos if e["tipo"] == "risco_a_vida")
    assert evento["gravidade"] == "critico"
    _, saida = await turno_com(["meu endereço?"], "Nosso escritório fica na Rua das Flores, 188. Posso seguir?")
    assert "risco_a_vida" not in tipos(saida)


def test_regra_do_risco_a_vida_com_o_cvv():
    assert "ligue 188, de graça, 24 horas" in catalogo.REGRAS_CONVERSA


# ---------------------------------------------------------------- Acidente A02: espera depois do áudio
class _Config:
    espera_padrao_s, espera_minima_s, espera_maxima_s, segundos_por_letra, espera_audio_s = 40.0, 15.0, 90.0, 0.5, 60.0


class _Esc:
    config = {"numeros_teste": ["5511900000001"], "espera_teste_s": 2}


class _Lead:
    id = "lead-1"
    telefone = "5511999990000"


class _Agente:
    numeros_teste: list[str] = []
    config = {"espera_s": 25}


def _pipeline():
    from app.pipeline import Atendimento as Pipeline

    falso = object.__new__(Pipeline)
    falso.config, falso._ultimo_audio, falso._prazos = _Config(), {}, {}
    return falso


def _audio(fala=""):
    from app.canal.helena import Evento

    return Evento("lead", tipo="audio", texto="", texto_extraido=fala or None)


def test_espera_do_audio():
    p = _pipeline()
    assert p._tempo_de_espera(_Esc(), None, _Lead(), _audio("x" * 80)) == 60.0
    assert p._tempo_de_espera(_Esc(), None, _Lead(), _audio("x" * 2000)) == 90.0
    assert p._tempo_de_espera(_Esc(), None, _Lead(), _audio()) == 60.0          # sem transcrição ainda
    p._ultimo_audio[_Lead.id] = time.monotonic() - 50                         # 2º áudio 50 s depois do 1º
    assert p._tempo_de_espera(_Esc(), None, _Lead(), _audio("x" * 80)) == 90.0
    p._ultimo_audio[_Lead.id] = time.monotonic() - 400                        # fora da rajada
    assert p._tempo_de_espera(_Esc(), None, _Lead(), _audio("x" * 80)) == 60.0


def test_espera_fixa_teste_e_texto_nao_mudam():
    from app.canal.helena import Evento

    p = _pipeline()
    # 10/12: o tempo fixo do agente é o mínimo; no áudio vale o maior entre ele e a regra do áudio. No texto, o fixo.
    regra_do_audio = p._tempo_de_espera(_Esc(), None, _Lead(), _audio("x" * 80))
    assert p._tempo_de_espera(_Esc(), _Agente(), _Lead(), _audio("x" * 80)) == max(25.0, regra_do_audio)
    assert p._tempo_de_espera(_Esc(), _Agente(), _Lead(), Evento("lead", tipo="texto", texto="laudo")) == 25.0

    class Teste(_Lead):
        telefone = "5511900000001"

    assert p._tempo_de_espera(_Esc(), None, Teste(), _audio("x" * 80)) == 2.0
    assert p._tempo_de_espera(_Esc(), None, _Lead(), Evento("lead", tipo="texto", texto="laudo")) == 15.0


def test_transcricao_em_segundo_plano_so_alonga_a_espera():
    p = _pipeline()
    p._prazos[_Lead.id] = 100.0 + 60.0
    p._alongar_espera_do_audio(_Lead.id, 100.0, p._tempo_de_espera(_Esc(), None, _Lead(), _audio(),
                                                                   transcricao="x" * 2000, em_rajada=False))
    assert p._prazos[_Lead.id] == 190.0
    p._alongar_espera_do_audio(_Lead.id, 100.0, 30.0)                         # menor: não encurta
    assert p._prazos[_Lead.id] == 190.0
    p._alongar_espera_do_audio("outro", 100.0, 90.0)                          # sem prazo pendente: nada
    assert "outro" not in p._prazos


def test_avaliacao_sem_espera_do_audio():
    from app.avaliacao import montagem

    assert "espera_audio_s=0" in open(montagem.__file__, encoding="utf-8").read()


# ---------------------------------------------------------------- fala transcrita lida pelo sentido
async def test_fala_de_audio_vai_marcada_so_para_os_modelos():
    modelo, saida = await turno_com(["trabalhei fechada 3 anos"], novas_de_audio=["trabalhei fechada 3 anos"])
    assert "- [áudio] trabalhei fechada 3 anos" in conteudos(modelo)[0].splitlines()
    assert "[lead] [áudio] trabalhei fechada 3 anos" in conteudos(modelo, "extrator")[0].splitlines()
    assert not any("[áudio" in t for t in textos(saida))


async def test_audio_curto_e_texto_digitado():
    modelo, _ = await turno_com(["Obrigado."], novas_de_audio=["Obrigado."])
    assert "- [áudio curto, a transcrição pode estar errada] Obrigado." in conteudos(modelo)[0].splitlines()
    modelo, _ = await turno_com(["trabalhei fichada 3 anos"])
    assert "- trabalhei fichada 3 anos" in conteudos(modelo)[0].splitlines()
    assert "[áudio" not in conteudos(modelo)[0].split("MENSAGENS NOVAS DO LEAD:")[1]


def test_marca_de_audio():
    assert extrator.com_marca_de_audio("Muito obrigada, tchau", ["Muito obrigada, tchau"]).startswith(
        extrator.MARCA_AUDIO_CURTO)
    assert extrator.com_marca_de_audio("obrigado pela ajuda moça", ["obrigado pela ajuda moça"]).startswith("[áudio] ")
    assert extrator.com_marca_de_audio("Não.", []) == "Não."
    # Enxuto (29/11): a regra da transcrição virou situação; entra no conteúdo quando há áudio do lead
    # (tests/test_regras_enxutas.py confere a linha no turno).
    assert "Mensagens [áudio]" in extrator.REGRAS_GERAIS
    assert "Mensagem marcada [áudio]" in catalogo.REGRAS_DE_SITUACAO["audio_do_lead"]


def test_numero_do_lead_em_audio_nao_vira_fonte_do_escritorio():
    e = entrada(["passa a 40%?"], etapa="closer", conhecimento={"base": True}, honorarios="30% dos atrasados.",
                novas_do_modelo=["passa a 40%?"], novas_de_audio=["passa a 40%?"])
    conteudo = "MENSAGENS NOVAS DO LEAD:\n- [áudio] passa a 40%?"
    assert base_conhecimento.guarda_de_fonte(e, ["Sim, os honorários ficam em 40%."], "Roteiro.", conteudo,
                                             etapa="closer")
    e = entrada(["recebi 1.500"], conhecimento={"base": True}, novas_do_modelo=["recebi 1.500"],
                novas_de_audio=["recebi 1.500"])
    assert not base_conhecimento.guarda_de_fonte(e, ["Você recebeu R$ 1.500."], "Roteiro.",
                                                 "MENSAGENS NOVAS DO LEAD:\n- [áudio] recebi 1.500", etapa="sdr")


async def test_nao_por_audio_continua_resolvido_pela_resposta_curta():
    historico = [{"autor": "você", "texto": "Você já tem advogado cuidando desse pedido?"}]
    _, digitado = await turno_com(["Não."], historico=historico)
    _, falado = await turno_com(["Não."], historico=historico, novas_de_audio=["Não."])
    assert digitado.fatos_depois == falado.fatos_depois and falado.fatos_novos


# ---------------------------------------------------------------- honorários: card só do Closer em diante
# Atualização do dono (29/11, depois da decisão 4): preço só no Closer. O 3ff6309 tinha posto o card como fonte em todas
# as etapas; voltou a valer só do Closer em diante (no SDR e no Período de Graça o número do card é número sem fonte).
@pytest.mark.parametrize("etapa, fonte", [("sdr", False), ("periododegraca", False), ("closer", True)])
def test_card_de_honorarios_e_fonte_so_do_closer_em_diante(etapa, fonte):
    e = entrada(["quanto custa?"], etapa=etapa, conhecimento={"base": True}, honorarios="30% dos atrasados.")
    orientacao = base_conhecimento.guarda_de_fonte(e, ["São 30% dos atrasados."], "Roteiro.", "", etapa=etapa)
    assert (orientacao is None) == fonte


def test_numero_fora_do_card_continua_barrado_no_sdr():
    e = entrada(["quanto custa?"], conhecimento={"base": True}, honorarios="30% dos atrasados.")
    orientacao = base_conhecimento.guarda_de_fonte(e, ["São 40% dos atrasados."], "Roteiro.", "", etapa="sdr")
    assert orientacao and "40%" in orientacao
    assert base_conhecimento.PAPEIS_SEM_HONORARIOS == ("sdr", "periododegraca")
    assert "pelo card, em qualquer etapa" not in catalogo.REGRAS_CONVERSA
    assert "Honorários: números só do Closer em diante, pelo card" in catalogo.REGRAS_CONVERSA


def test_primeira_mensagem_de_texto_espera_curta():
    """Pedido do dono (10/12): a 1ª mensagem de texto de quem nunca escreveu sai na espera curta (10 s), nunca maior
    que a do agente; áudio e as mensagens seguintes seguem a espera normal."""
    from app.canal.helena import Evento

    p = _pipeline()

    class _Ag50:
        numeros_teste: list[str] = []
        config = {"espera_s": 50}

    texto = Evento("lead", tipo="texto", texto="Olá, quero saber mais")
    assert p._tempo_de_espera(_Esc(), _Ag50(), _Lead(), texto, primeira=True) == 10.0
    assert p._tempo_de_espera(_Esc(), _Ag50(), _Lead(), texto) == 50.0                    # 2ª em diante: a normal
    assert p._tempo_de_espera(_Esc(), _Ag50(), _Lead(), _audio("x" * 80), primeira=True) == 60.0   # áudio não encurta

    class _Ag5:
        numeros_teste: list[str] = []
        config = {"espera_s": 5}
    assert p._tempo_de_espera(_Esc(), _Ag5(), _Lead(), texto, primeira=True) == 5.0      # nunca maior que a escolhida

    class _AgCurta:
        numeros_teste: list[str] = []
        config = {"espera_s": 50, "espera_primeira_s": 15}
    assert p._tempo_de_espera(_Esc(), _AgCurta(), _Lead(), texto, primeira=True) == 15.0
