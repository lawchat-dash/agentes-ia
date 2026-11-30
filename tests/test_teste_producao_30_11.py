"""Teste do dono em produção (30/11, Salário-Maternidade v2 enxuto): emoji escrito como "\\u001F497" (turno recusado
pelo Postgres), frase de passagem barrada por uma afirmação parecida e "Oi, Claudia!" no meio da conversa."""
import json
from types import SimpleNamespace

from app.banco.postgres import _jsonb
from app.cerebro import formatador, turno
from app.modelo import saneado


def test_emoji_escapado_errado_vira_emoji_e_controle_sai():
    dados = json.loads('{"m": "a gente cuida de tudo pra você \\u001F497", "x": ["ok\\u0000"]}')
    assert saneado(dados) == {"m": "a gente cuida de tudo pra você 💗", "x": ["ok"]}
    assert saneado("linha 1\nlinha 2\tfim") == "linha 1\nlinha 2\tfim"
    assert saneado("sem emoji \x1f\x02") == "sem emoji "
    assert formatador.limpar("pra você \x1f497") == "pra você 💗"
    assert "\\u0000" not in _jsonb({"t": "a\x00b \ud83d"}) and json.loads(_jsonb({"t": "a\x00b"})) == {"t": "ab"}


def _entrada(historico, novas=("nao tenho",)):
    return SimpleNamespace(historico=historico, novas=list(novas))


def test_pergunta_de_passagem_nao_repete_afirmacao_parecida():
    hist = [{"autor": "você", "texto": "Oi! Vou te explicar como funciona o Salário-Maternidade."},
            {"autor": "lead", "texto": "eu sou claudia"}]
    assert turno._baloes_ja_enviados(_entrada(hist), ["Posso te explicar como funciona o Salário-Maternidade?"], {}) == []
    hist2 = hist + [{"autor": "você", "texto": "Posso te explicar como funciona o Salário-Maternidade?"},
                    {"autor": "lead", "texto": "ok"}, {"autor": "você", "texto": "Qual é o seu nome completo, por favor?"}]
    assert turno._baloes_ja_enviados(_entrada(hist2), ["Posso te explicar como funciona o Salário-Maternidade?"], {})


def test_sem_oi_no_meio_da_conversa_e_sem_vocativo_seguido():
    hist = [{"autor": "você", "texto": "Me conta, qual é o seu nome?"}, {"autor": "lead", "texto": "eu sou claudia"}]
    saida = turno._sem_oi_no_meio(_entrada(hist), [{"tipo": "texto", "texto": "Oi, Claudia! Me conta, você trabalha?"}])
    assert saida[0]["texto"] == "Me conta, você trabalha?"
    hist2 = [{"autor": "você", "texto": "Claudia, com uma única guia paga antes do parto, dá para pedir."},
             {"autor": "lead", "texto": "nao tenho"}]
    saida = turno._sem_oi_no_meio(_entrada(hist2), [{"tipo": "texto", "texto": "Claudia, você já tem advogado neste pedido?"}],
                                  {"nome": "Claudia Guimaraes"})
    assert saida[0]["texto"] == "Você já tem advogado neste pedido?"
    # "Entendi," não é vocativo
    hist3 = [{"autor": "você", "texto": "Entendi, depende do serviço. Quanto você tira por mês?"}]
    saida = turno._sem_oi_no_meio(_entrada(hist3), [{"tipo": "texto", "texto": "Entendi, e quem mais mora com você?"}],
                                  {"nome": "Claudia"})
    assert saida[0]["texto"] == "Entendi, e quem mais mora com você?"
    # 1ª mensagem da conversa: o "Oi" fica
    saida = turno._sem_oi_no_meio(_entrada([]), [{"tipo": "texto", "texto": "Oi! Sou a Júlia."}])
    assert saida[0]["texto"] == "Oi! Sou a Júlia."
