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


def _rodar_novas(dados, novas, resposta=("Entendi.",)):
    return asyncio.run(verificador.verificar(_Falso(dados), historico=HIST, novas=list(novas), resposta=list(resposta),
                                             nome_modelo="x"))


def test_duvida_ignorada_vale_so_se_esta_nas_novas():
    base = {"repete": False, "pergunta": "", "prova": "", "motivo": ""}
    v = _rodar_novas({**base, "duvida_ignorada": "como é que é para dar entrada"},
                     ["e como é que é para dar entrada no pedido"])
    assert v.duvida_ignorada and not v.repete
    v = _rodar_novas({**base, "duvida_ignorada": "pergunta inventada"}, ["como é que é para dar entrada"])
    assert not v.duvida_ignorada


def test_resposta_sem_pergunta_nao_marca_repeticao():
    v = _rodar_novas({"repete": True, "pergunta": "x", "prova": "Não não", "motivo": "", "duvida_ignorada": ""},
                     ["tenho direito ou não?"])
    assert not v.repete
