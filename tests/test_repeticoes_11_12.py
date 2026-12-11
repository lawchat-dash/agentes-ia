"""11/12, leads reais: mensagem cruzada, sim com mais texto e pedido sem "?" (a IA repetia a pergunta); lead que desistiu
passava para o Closer com "Maravilha! conseguimos ajudar"."""
from app.cerebro.turno import Entrada, _LEAD_DESISTIU, _pergunta_igual_seguida, normalizar_texto


def _entrada(novas, ultima, cruzadas=False):
    return Entrada(escritorio="E", agente="A", etapa="closer", novas=novas, fatos={},
                   historico=[{"autor": "você", "texto": ultima}], novas_antes_da_pergunta=cruzadas)


def test_cruzada_longa_nao_repete_a_pergunta():
    e = _entrada(["Ele e a esposa dois doentes mentais ela tinha cortaran"],
                 "São 2 pessoas na casa. E dessas pessoas, quem trabalha ou recebe algum dinheiro por mês?", cruzadas=True)
    assert _pergunta_igual_seguida(e, ["E dessas duas pessoas na casa, quem trabalha ou recebe algum dinheiro por mês?"])


def test_sim_com_mais_texto_e_resposta():
    e = _entrada(["Sim,vou por o celular pra carregar mas pode enviar mensagem que eu vejo"],
                 "Perfeito! Vamos avançar. Podemos iniciar a coleta dos seus dados?")
    assert _pergunta_igual_seguida(e, ["Perfeito, Eilane! Podemos iniciar a coleta dos seus dados?"])


def test_pedido_sem_interrogacao_conta():
    e = _entrada(["Sim"], "Agora, preciso que você confirme se podemos iniciar a coleta dos seus dados para o contrato.")
    assert _pergunta_igual_seguida(e, ["Perfeito! Podemos iniciar a coleta dos seus dados?"])


def test_relato_longo_sem_cruzar_segue_livre():
    e = _entrada(["Ele e a esposa dois doentes mentais ela tinha cortaran"],
                 "E dessas pessoas, quem trabalha ou recebe algum dinheiro por mês?")
    assert _pergunta_igual_seguida(e, ["E dessas duas pessoas, quem trabalha ou recebe algum dinheiro por mês?"]) is None


def test_desistencia():
    assert _LEAD_DESISTIU.search(normalizar_texto("deixa quieto"))
    assert _LEAD_DESISTIU.search(normalizar_texto("não quero mais"))
    assert not _LEAD_DESISTIU.search(normalizar_texto("pode seguir sim"))
