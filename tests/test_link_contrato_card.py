from types import SimpleNamespace

import pytest

from app.pipeline import Atendimento


class _Repo:
    def __init__(self, fase=None):
        self.fase, self.acoes = fase, []

    async def config_crm(self, _id):
        return {"id_painel": "p1"}

    async def fase_do_card(self, _id):
        return self.fase

    async def enfileirar_acoes(self, **k):
        self.acoes += k["acoes"]


def _cenario(fase_card=None, etapa="sdr"):
    at = Atendimento.__new__(Atendimento)
    at.repo = _Repo(fase_card)
    eventos = []

    async def evento(*a, **k):
        eventos.append(a[3])
    at._evento = evento
    agente = SimpleNamespace(etapas=[SimpleNamespace(id="e1", codigo=etapa)],
                             config={"funcoes": {"crm": True},
                                     "automacoes": {"etapa:assinatura": {"coluna_crm": "col-assinatura"}}})
    lead = SimpleNamespace(id="l1", id_etapa="e1", id_sessao_helena="s1")
    return at, agente, lead, SimpleNamespace(id="esc"), eventos


def test_link_da_zapsign_na_fala_da_equipe():
    assert Atendimento._LINK_DE_CONTRATO.search("Segue o link: https://app.zapsign.com.br/verificar/abc-123")
    assert not Atendimento._LINK_DE_CONTRATO.search("vou mandar o contrato amanhã")


@pytest.mark.asyncio
async def test_card_vai_para_aguardando_assinatura_com_nota():
    at, agente, lead, esc, eventos = _cenario()
    await at._card_aguardando_assinatura(esc, agente, lead)
    tipos = [a["tipo"] for a in at.repo.acoes]
    assert tipos == ["mover_card", "nota"] and at.repo.acoes[0]["dados"]["id_etapa_helena"] == "col-assinatura"
    assert "Aguardando" in at.repo.acoes[1]["dados"]["texto"] and eventos == ["card_aguardando_assinatura"]


@pytest.mark.asyncio
async def test_card_ja_em_assinatura_ou_assinado_nao_volta():
    for fase in ("assinatura", "assinado"):
        at, agente, lead, esc, _ = _cenario(fase_card=fase)
        await at._card_aguardando_assinatura(esc, agente, lead)
        assert at.repo.acoes == []
    at, agente, lead, esc, _ = _cenario(etapa="contrato_assinado")
    await at._card_aguardando_assinatura(esc, agente, lead)
    assert at.repo.acoes == []
