"""⚖️ mandado por um número de teste do agente zera a memória e volta ao SDR (pedido do dono, 30/11), como o botão
"Zerar e voltar ao SDR" do painel. Número fora da lista do filtro: segue como mensagem normal."""
from types import SimpleNamespace

import pytest

from app.pipeline import Atendimento


@pytest.mark.parametrize("texto,zera", [("⚖️", True), ("⚖", True), (" ⚖️ ", True), ("⚖️⚖️", True),
                                        ("⚖️ oi", False), ("oi", False), ("", False), (None, False)])
def test_so_o_emoji_pede_para_zerar(texto, zera):
    assert Atendimento._e_pedido_de_zerar(texto) is zera


async def test_numero_de_teste_zera_e_cliente_nao(monkeypatch):
    chamadas = []

    async def zerar(pool, id_escritorio, id_agente, numero, helena_url=None):
        chamadas.append((id_escritorio, id_agente, numero))
        return {"leads_apagados": 1, "plataforma": {}}

    monkeypatch.setattr("app.gestao.rotas_filtro.zerar_numero_de_teste", zerar)
    at = Atendimento.__new__(Atendimento)
    at.repo = SimpleNamespace(_pool=object())
    at.config = SimpleNamespace(helena_url="http://helena.invalid")
    at._prazos, at._esperas = {"L1": 1.0}, {}
    agente = SimpleNamespace(id="A1", numeros_teste=["5531994498635"])
    lead = SimpleNamespace(id="L1", telefone="5531994498635")
    resultado = await at._zerar_teste(SimpleNamespace(id="E1"), agente, lead)
    assert resultado["feito"] == "zerado" and chamadas == [("E1", "A1", "5531994498635")] and "L1" not in at._prazos
