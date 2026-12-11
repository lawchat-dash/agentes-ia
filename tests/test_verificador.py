"""Verificador antes do envio (11/12): a prova tem de ser fala do lead; a pergunta barrada sai na 2ª vez."""
import asyncio

from app.cerebro import verificador
from app.cerebro.turno import _sem_a_pergunta
from app.modelo import Resultado


class _Falso:
    def __init__(self, dados):
        self.dados = dados

    async def gerar(self, **_):
        return Resultado(dados=self.dados, chamadas=[])


HIST = [{"autor": "você", "texto": "Você já tem advogado cuidando desse pedido?"},
        {"autor": "lead", "texto": "Não não eu nunca mexi com isso"}]


def _rodar(dados, resposta=("Você já tem advogado?",)):
    return asyncio.run(verificador.verificar(_Falso(dados), historico=HIST, novas=["ok"], resposta=list(resposta),
                                             nome_modelo="x"))


def test_prova_do_lead_vale():
    v = _rodar({"repete": True, "pergunta": "Você já tem advogado?", "prova": "Não não eu nunca", "motivo": ""})
    assert v.repete


def test_prova_da_atendente_nao_vale():
    v = _rodar({"repete": True, "pergunta": "Você já tem advogado?", "prova": "Você já tem advogado cuidando",
                "motivo": ""})
    assert not v.repete


def test_sem_pergunta_nem_chama():
    assert not _rodar({"repete": True, "pergunta": "x", "prova": "Não não", "motivo": ""}, ("Entendi.",)).repete


def test_tira_so_a_pergunta():
    msgs = [{"tipo": "texto", "texto": "Entendi, obrigado. Você já tem advogado cuidando desse pedido?"}]
    assert _sem_a_pergunta(msgs, "Você já tem advogado cuidando desse pedido?") == [
        {"tipo": "texto", "texto": "Entendi, obrigado."}]
