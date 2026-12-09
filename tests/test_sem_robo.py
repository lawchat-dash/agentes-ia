"""Fala de robô sai antes do envio (pedido do dono, 09/12)."""
from __future__ import annotations

import pytest

from app.cerebro.sem_robo import limpar_lista, limpar_texto


@pytest.mark.parametrize("antes, depois", [
    # 09/12 (dono): a confirmação fica
    ("Só pra eu não errar: você recebe aposentadoria hoje?", "Só pra eu não errar: você recebe aposentadoria hoje?"),
    ("Oi! Só pra confirmar, sua filha mora com você?", "Oi! Só pra confirmar, sua filha mora com você?"),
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
