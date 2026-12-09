"""Áudios de objeção (pedido do dono, 09/12: "garantir que a IA sempre envia os áudios certos de objeção, para todos os
produtos"). Conversa real de 08/12: "isso não é golpe, né?" e o lead ficou sem o áudio de golpe — os produtos v2 guardam o
marcador [[audio:Objeção - ...]] e o motor só procurava o link pronto. Dados inventados.
"""

from __future__ import annotations

import pytest

from app.cerebro import catalogo, turno

BASE = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/esc/audio/"
_MIDIAS = {
    "objecao - medo de golpe": BASE + "aa-08-tenho-medo-de-golpe.ogg",
    "objecao - esta caro": BASE + "bb-10-esta-caro.ogg",
    "objecao - preciso pensar": BASE + "cc-12-preciso-pensar.ogg",
    "objecao - vou desistir": BASE + "dd-11-vou-desistir.ogg",
    "objecao - demora": BASE + "ee-13-demora.ogg",
    "objecao - distancia": BASE + "ff-09-distancia.ogg",
    "objecao - ja tentei e negaram": BASE + "gg-15-negaram.ogg",
    "objecao - nao tenho tempo": BASE + "hh-16-nao-tenho-tempo.ogg",
    "objecao - estou inseguro": BASE + "ii-14-inseguro.ogg",
    "objecao - me enviar um audio": BASE + "jj-me-enviar-um-audio.ogg",
}
MIDIAS = {catalogo.normalizar_marcador(k): v for k, v in _MIDIAS.items()}
OBJECOES = [
    {"objecao": "OBJ 1 — Medo de golpe / já foi enganado", "resposta": "[[audio:Objeção - Medo de golpe]]\nSomos um escritório sério."},
    {"objecao": "OBJ 2 — Distância / atendimento online / quero presencial", "resposta": "[[audio:Objeção - Distância]]\nAtendemos todo o Brasil."},
    {"objecao": "OBJ 3 — Está caro / não consigo pagar", "resposta": "[[audio:Objeção - Está caro]]\nVocê só paga se ganhar."},
    {"objecao": "OBJ 4 — Vou desistir", "resposta": "[[audio:Objeção - Vou desistir]]\nAntes de desistir, me conta."},
    {"objecao": "OBJ 5 — Preciso pensar", "resposta": "[[audio:Objeção - Preciso pensar]]\nClaro, pode pensar."},
    {"objecao": "OBJ 6 — Demora / não quero perder tempo", "resposta": "[[audio:Objeção - Demora]]\nA gente agiliza."},
    {"objecao": "OBJ 7 — Estou inseguro", "resposta": "[[audio:Objeção - Estou inseguro]]\nÉ normal."},
    {"objecao": "OBJ 9 — Outro advogado faz mais barato", "resposta": "Nosso trabalho é completo."},
    {"objecao": "OBJ 10 — Pede áudio / quer ouvir a voz", "resposta": "[[audio:Objeção - Me enviar um áudio]]"},
    {"objecao": "OBJ 11 — Já tentei e o INSS negou", "resposta": "[[audio:Objeção - Já tentei e negaram]]\nMuita gente consegue."},
    {"objecao": "OBJ 12 — Não tenho tempo agora", "resposta": "[[audio:Objeção - Não tenho tempo]]\nÉ rapidinho."},
    {"objecao": "OBJ — Acha que é robô / pede áudio para ver se é de verdade", "resposta": "[[audio:Objeção - Você é robô]]\nSou da equipe."},
]


class _Produto:
    config = {"conhecimento": {"objecoes": OBJECOES}}


def _entrada(fala, midias=MIDIAS, modo=""):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="closer", novas=[fala],
                         midias_roteiro=dict(midias), modo_audio=modo)


@pytest.mark.parametrize("fala, arquivo", [
    ("isso não é golpe não né?", "aa-08-tenho-medo-de-golpe.ogg"),
    ("achei muito caro", "bb-10-esta-caro.ogg"),
    ("não consigo pagar isso", "bb-10-esta-caro.ogg"),
    ("vou pensar e te falo", "cc-12-preciso-pensar.ogg"),
    ("vou conversar com meu marido", "cc-12-preciso-pensar.ogg"),
    ("acho que vou desistir", "dd-11-vou-desistir.ogg"),
    ("isso demora muito né", "ee-13-demora.ogg"),
    ("queria ir pessoalmente no escritório", "ff-09-distancia.ogg"),
    ("já tentei e me negaram", "gg-15-negaram.ogg"),
    ("agora não tenho tempo", "hh-16-nao-tenho-tempo.ogg"),
    ("to inseguro com isso", "ii-14-inseguro.ogg"),
    ("me manda um áudio", "jj-me-enviar-um-audio.ogg"),
])
def test_objecao_do_lead_traz_o_audio_certo(fala, arquivo):
    achada = turno._objecao_do_lead(_entrada(fala), _Produto(), "closer", turno._lead_desconfia([fala]))
    assert achada and achada[0] and achada[0].endswith(arquivo)
    assert "[[" not in achada[1]


@pytest.mark.parametrize("fala", ["quanto tempo demora pra sair?", "ok pode seguir", "minha filha tem 8 anos",
                                  "trabalho de pedreiro"])
def test_sem_objecao_nada_muda(fala):
    assert turno._objecao_do_lead(_entrada(fala), _Produto(), "closer", turno._lead_desconfia([fala])) is None


def test_objecao_sem_audio_gravado_vai_so_texto():
    """"Você é robô" sem gravação: a resposta vai sem link (a IA responde em texto)."""
    achada = turno._objecao_do_lead(_entrada("você é um robô?"), _Produto(), "closer", False)
    assert achada and achada[0] is None and "Sou da equipe" in achada[1]


def test_outro_advogado_sem_audio():
    achada = turno._objecao_do_lead(_entrada("outro advogado faz mais barato"), _Produto(), "closer", False)
    assert achada and achada[0] is None


def test_o_audio_vai_quando_a_ia_esquece():
    achada = turno._objecao_do_lead(_entrada("achei muito caro"), _Produto(), "closer", False)
    msgs = [{"tipo": "texto", "texto": "Entendo. Você só paga se ganhar."}]
    final = turno._com_audio_da_objecao(turno.Saida(), msgs, achada, set(), "closer")
    assert final[0]["tipo"] == "midia" and final[0]["url"].endswith("bb-10-esta-caro.ogg")
    # já foi na conversa: não repete
    assert turno._com_audio_da_objecao(turno.Saida(), msgs, achada, {catalogo.normalizar_url(achada[0])},
                                       "closer") == msgs
    # lead que não pode ouvir agora: não insere
    assert turno._com_audio_da_objecao(turno.Saida(), msgs, achada, set(), "closer", "texto") == msgs


def test_audio_de_pedido_pelo_marcador():
    assert turno._tem_audio_de_pedido_hoje(_entrada("me manda um áudio"), _Produto())
    sem = {k: v for k, v in MIDIAS.items() if not v.endswith("jj-me-enviar-um-audio.ogg")}
    assert not turno._tem_audio_de_pedido_hoje(_entrada("me manda um áudio", sem), _Produto())


def test_desqualificado_nao_recebe_objecao():
    assert turno._objecao_do_lead(_entrada("achei muito caro"), _Produto(), "desqualificado", False) is None
