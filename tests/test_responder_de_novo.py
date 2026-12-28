"""A conversa que a IA lê quando a mensagem já tratada do lead volta para ela (app/responder_de_novo.py). Sem banco; o caminho
inteiro está em tests/test_comandos_e2e.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import responder_de_novo
from app.banco.tipos import Mensagem
from app.pipeline import Atendimento

T = datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc)
VIDEO = "[mídia enviada: https://cdn.teste/apresentacao.mp4]"


def fala(autor: str, texto: str | None, segundo: int, *, situacao: str = "enviada", extraido: str | None = None) -> Mensagem:
    return Mensagem(id=f"{autor}-{segundo}", autor=autor, tipo="texto", texto=texto, texto_extraido=extraido,
                    enviada_em=T + timedelta(seconds=segundo), situacao_envio=situacao)


class Banco:
    def __init__(self, pediu: bool) -> None:
        self.pediu, self.consultas = pediu, 0

    async def equipe_pediu_outra_resposta(self, _id_lead: str, ids: list[str]) -> bool:
        self.consultas += 1
        assert ids == [m.id for m in SIM]
        return self.pediu


ANTES = fala("ia", "Ficou com alguma sequela?", 0)
SIM = [fala("lead", "sim", 10)]


async def ler(pediu: bool, pendentes: list[Mensagem], *historico: Mensagem) -> tuple[list[str], bool, int]:
    """(o que a IA lê, o motor acha que o lead escreveu antes da pergunta?, idas ao banco)."""
    banco = Banco(pediu)
    lida, outra = await responder_de_novo.conversa(banco, "lead", pendentes, list(historico))
    return [m.para_a_ia() for m in lida], not outra and Atendimento._novas_antes_da_pergunta(pendentes, lida), banco.consultas


async def test_a_resposta_que_nao_chegou_sai_da_conversa():
    """Avisada na hora (com a marca no texto) ou depois, pela Helena (só a situação muda): para o lead, ela não existiu."""
    na_hora = fala("ia", "Em que ano foi?", 20, situacao="falhou", extraido="[NÃO ENTREGUE ao lead] Em que ano foi?")
    depois = fala("ia", "Em que ano foi?", 20, situacao="falhou")
    for falhou in (na_hora, depois):
        assert await ler(False, SIM, ANTES, falhou) == (["Ficou com alguma sequela?"], False, 0)
    # Metade chegou: a que chegou fica.
    assert (await ler(False, SIM, ANTES, fala("ia", "Entendi.", 18), na_hora))[0] == ["Ficou com alguma sequela?", "Entendi."]


async def test_outra_resposta_pedida_pela_equipe_tira_so_as_perguntas():
    """O "sim" respondeu a pergunta anterior. O que o lead já recebeu continua: nem explicação nem vídeo saem de novo."""
    historico = (ANTES, fala("ia", "Sinto muito. O benefício é de R$ 1.518,00 por mês!\nEm que ano foi?", 20),
                 fala("ia", None, 22, extraido=VIDEO), fala("ia", "Qual era a sua profissão?", 24),
                 fala("humano", "Oi, aqui é a Paula. Tudo bem?", 26), fala("automacao", "Podemos ajudar?", 28))
    lida, cruzou, _ = await ler(True, SIM, *historico)
    assert lida == ["Ficou com alguma sequela?", "Sinto muito. O benefício é de R$ 1.518,00 por mês!", VIDEO,
                    "Oi, aqui é a Paula. Tudo bem?"]
    assert not cruzou


async def test_sem_a_ordem_da_equipe_a_mensagem_cruzada_segue_como_antes():
    """09/12: o lead escreveu enquanto a IA respondia. A fala dele não é resposta da pergunta que acabou de sair."""
    historico = (ANTES, fala("ia", "Em que ano foi?", 20))
    assert await ler(False, SIM, *historico) == (["Ficou com alguma sequela?", "Em que ano foi?"], True, 1)
    assert await responder_de_novo.conversa(object(), "lead", SIM, list(historico)) == (list(historico), False)   # laboratório

    class ForaDoAr:
        async def equipe_pediu_outra_resposta(self, *_a) -> bool:
            raise ConnectionError("banco fora")
    assert await responder_de_novo.conversa(ForaDoAr(), "lead", SIM, list(historico)) == (list(historico), False)   # não derruba


async def test_o_lead_escreveu_depois_nada_muda():
    """Mensagem nova depois da resposta: o fluxo normal, com a marca do que não chegou."""
    marcada = fala("ia", "Em que ano foi?", 20, situacao="falhou", extraido="[NÃO ENTREGUE ao lead] Em que ano foi?")
    for pediu in (True, False):
        assert await ler(pediu, [fala("lead", "alô?", 30)], ANTES, marcada) == (
            ["Ficou com alguma sequela?", "[NÃO ENTREGUE ao lead] Em que ano foi?"], False, 0)
    assert (await ler(True, [], ANTES))[0] == ["Ficou com alguma sequela?"]


@pytest.mark.parametrize("texto, fica", [
    ("Oi! Em que ano aconteceu?", "Oi!"), ("Tudo bem?", ""), ("Você recebeu? Entendi. E depois?", "Entendi."),
    ("São R$ 1.518,00 por mês. Faz sentido?", "São R$ 1.518,00 por mês."), ("Primeira linha.\n\nSegunda? Terceira.", "Primeira linha.\nTerceira."),
    ("Entendi. Os honorários são 30%, só no final, tudo bem?", "Entendi. Os honorários são 30%, só no final, tudo bem?"),
    ("Me conta:\n1. Em que ano foi?\n2. Ficou sequela?", "Me conta:"),
    ("Sem pergunta nenhuma aqui", "Sem pergunta nenhuma aqui")])
def test_sem_perguntas(texto: str, fica: str):
    assert responder_de_novo.sem_perguntas(texto) == fica


async def test_link_com_interrogacao_nao_e_pergunta():
    for link in ("Seu contrato: https://assinar.teste/doc?id=1", "Veja o vídeo: https://video.teste/abc Conseguiu assistir?"):
        assert await ler(True, SIM, ANTES, fala("ia", link, 20)) == (["Ficou com alguma sequela?", link], False, 1)
