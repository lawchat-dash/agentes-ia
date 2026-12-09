"""Prova de trabalho rural só para quem disse que trabalhava na roça/pesca (lead real de 09/12, Auxílio, Coelho)."""
from __future__ import annotations

from app.cerebro import turno

PEDIDO = ("Agora a última coisa que preciso saber é sobre prova do trabalho rural. Você tem algum documento dessa época? "
          "Pode ser: • Bloco de produtor • Nota de venda da produção • PRONAF")


def _entrada(novas, historico=()):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas), historico=list(historico))


def test_bico_em_obra_nao_recebe_pedido_de_prova_rural():
    historico = [
        {"autor": "lead", "texto": "acho que foi em 2004, eu tava trabalhando mas não era carteira assinada"},
        {"autor": "lead", "texto": "Eu estava trabalhando em obra, reforma de uma escola"},
        {"autor": "ia", "texto": "Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu?"},
        {"autor": "lead", "texto": "Não, tava trabalhando avulso!!"},
    ]
    e = _entrada(["Não, era só um vizinho que me chamou pra fazer \"bico\" com ele!!"], historico)
    assert turno._pede_prova_rural_sem_rural(e, ["Entendi.", PEDIDO])


def test_quem_nega_rural_nao_conta_como_rural():
    e = _entrada(["Não era rural, era numa reforma de escola"])
    assert turno._pede_prova_rural_sem_rural(e, [PEDIDO])


def test_trabalhador_da_roca_pode_receber_o_pedido():
    assert not turno._pede_prova_rural_sem_rural(_entrada(["eu trabalhava na roça com meu pai"]), [PEDIDO])
    historico = [{"autor": "ia", "texto": "Você é segurado especial (trabalhador rural, agricultor, pescador artesanal)?"}]
    assert not turno._pede_prova_rural_sem_rural(_entrada(["Sim"], historico), [PEDIDO])


def test_outras_perguntas_nao_disparam():
    assert not turno._pede_prova_rural_sem_rural(_entrada(["obra"]), ["Qual era a sua profissão na época?"])


def test_recorte_tira_so_o_pedido_rural():
    assert "prova_rural_sem_rural" in turno.TRAVAS_COM_RECORTE
