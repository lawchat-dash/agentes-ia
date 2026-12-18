"""Juiz Claude de 18/12 (336 conversas): "dei entrada" do auxílio-doença virando aposentadoria pedida e a confirmação do
motivo de desqualificar trocada por outra pergunta."""
from __future__ import annotations

from app.cerebro import extrator, resposta_curta, turno


def test_dei_entrada_no_auxilio_doenca_nao_e_aposentadoria_pedida():
    # Sousa & Costa d8bc1afb: respondendo ao auxílio-doença, "Dei entrada" gravou aposentadoria_pedida e desqualificou.
    assert "aposentadoria_pedida" in extrator._SEMPRE_NO_ASSUNTO
    hist = [{"autor": "você", "texto": "Você recebeu auxílio-doença na época do acidente?"}]
    novas = ["Não  dei entrada", "Está em análise", "Dei entrada"]
    assert resposta_curta.fora_do_assunto("aposentadoria_pedida", "Dei entrada", hist, novas, extrator.normalizar)
    hist2 = [{"autor": "você", "texto": "Depois do acidente, você já se aposentou?"}]
    assert not resposta_curta.fora_do_assunto("aposentadoria_pedida", "Dei entrada", hist2, ["Dei entrada"],
                                              extrator.normalizar)


def test_confirmacao_do_motivo_nao_vira_outra_pergunta():
    # Coelho 045c91de: "Tenho não" ao documento médico e a IA perguntou da carteira.
    carteira = [{"tipo": "texto", "texto": "Na época do acidente, você trabalhava de carteira assinada?"}]
    assert turno._pergunta_ignora_a_confirmacao(carteira, "documento_medico")
    certo = [{"tipo": "texto", "texto": "Só pra eu não errar: você não tem nenhum laudo ou exame da época?"}]
    assert not turno._pergunta_ignora_a_confirmacao(certo, "documento_medico")
    sem_pergunta = [{"tipo": "texto", "texto": "Entendi."}]
    assert not turno._pergunta_ignora_a_confirmacao(sem_pergunta, "documento_medico")
