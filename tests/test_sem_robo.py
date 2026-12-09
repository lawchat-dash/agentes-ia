"""Fala de robô sai antes do envio (pedido do dono, 09/12)."""
from __future__ import annotations

import pytest

from app.cerebro.sem_robo import limpar_lista, limpar_texto


@pytest.mark.parametrize("antes, depois", [
    ("Só pra eu não errar: você recebe aposentadoria hoje?", "Você recebe aposentadoria hoje?"),
    ("Oi! Só pra confirmar, sua filha mora com você?", "Sua filha mora com você?"),
    ("Oi, Cleiton! Só pra confirmar rapidinho: o acidente deixou alguma limitação?", "O acidente deixou alguma limitação?"),
    ("Perfeito, Damião. Só pra confirmar certinho: em que mês e ano foi o acidente?", "Em que mês e ano foi o acidente?"),
    ("Sei que está pesado. Só pra confirmar, esses gastos são mensais?", "Sei que está pesado. Esses gastos são mensais?"),
    ("Agora, só pra confirmar, em que mês e ano foi?", "Em que mês e ano foi?"),
    ("Recebi o laudo. Fico à disposição para qualquer dúvida!", "Recebi o laudo."),
    ("**Resumo**: tudo certo", "*Resumo*: tudo certo"),
    ("Qual a sua idade?", "Qual a sua idade?"),
])
def test_limpa(antes, depois):
    assert limpar_texto(antes) == depois


def test_fecho_sozinho_sai_se_houver_outro_balao():
    assert limpar_lista(["Combinado, amanhã a gente continua.", "Posso ajudar em algo mais?"]) == \
        ["Combinado, amanhã a gente continua."]
    assert limpar_lista(["Fico à disposição para quando puder assinar."]) == ["Fico à disposição para quando puder assinar."]
