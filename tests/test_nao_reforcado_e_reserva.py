"""11/12 (lead real da Coelho): "Não não eu nunca..." ao "já tem advogado?" ficava sem leitura, e a pergunta de reserva
repetia um assunto que a IA já tinha perguntado (a IA perguntou o advogado quatro vezes)."""
from app.cerebro import resposta_curta as rc
from app.cerebro.extrator import normalizar
from app.cerebro.turno import _ia_ja_perguntou

PERGUNTA = [{"autor": "ia", "texto": "Você já possui advogado atuando no pedido de Auxílio Acidente?"}]


def _ler(texto):
    return [(r.chave, r.valor) for r in rc.resolver(PERGUNTA, [texto], {"tem_advogado_no_caso"}, normalizar)]


def test_nao_reforcado_sem_pontuacao_e_resposta():
    assert _ler("Não não eu nunca eu nunca interessei mexer com isso") == [("tem_advogado_no_caso", "nao")]
    assert _ler("Não eu nunca tive advogado nunca mexi com isso") == [("tem_advogado_no_caso", "nao")]


def test_nao_nao_entendi_nao_vira_resposta():
    assert _ler("Não não entendi a pergunta") == []


def test_reserva_pula_assunto_ja_perguntado():
    historico = PERGUNTA + [{"autor": "lead", "texto": "Não não eu nunca"}]
    assert _ia_ja_perguntou("tem_advogado_no_caso", historico)
    assert _ia_ja_perguntou("acidente_ano", [{"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"}])
    assert not _ia_ja_perguntou("sequela", historico)
    assert not _ia_ja_perguntou("tem_advogado_no_caso", [{"autor": "lead", "texto": "tenho advogado?"}])
