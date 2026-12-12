"""Dono, 11/12 ("a IA manda, o motor auxilia"): aviso do motor que manda perguntar vai uma vez, depois vira lembrete
(a conversa vale mais) e depois sai. Regra dura do escritório fica sempre."""
from app.cerebro import turno
from app.cerebro.turno import Entrada, Saida, MARCA_AVISOS_DE_PERGUNTA, _avisos_de_pergunta_uma_vez


def _rodar(fatos):
    entrada = Entrada(escritorio="E", agente="A", etapa="sdr", novas=["oi"], fatos=fatos)
    saida = Saida()
    linhas = ["CONVERSA ATÉ AQUI:", "você: (sistema) pergunte algo", "\nMENSAGENS NOVAS DO LEAD:", "- oi",
              "\n(sistema) " + turno.LINHA_PERGUNTA_DO_REGIME,
              "\n(sistema) O lead já disse que não tem: e-mail. Não pergunte de novo nem peça para confirmar.",
              "\n(sistema) " + turno.ORIENTACAO_CRIANCA]
    return _avisos_de_pergunta_uma_vez(entrada, saida, linhas), saida


def test_primeira_vez_inteiro_segunda_lembrete_terceira_sai():
    l1, s1 = _rodar({})
    assert any(turno.LINHA_PERGUNTA_DO_REGIME in x for x in l1)
    l2, s2 = _rodar({MARCA_AVISOS_DE_PERGUNTA: s1.fatos_depois[MARCA_AVISOS_DE_PERGUNTA]})
    regime = [x for x in l2 if "contracheque" in x]
    assert len(regime) == 1 and "Lembrete do sistema" in regime[0]
    l3, _ = _rodar({MARCA_AVISOS_DE_PERGUNTA: s2.fatos_depois[MARCA_AVISOS_DE_PERGUNTA]})
    # 11/12: a linha do regime traz regra ("Não desqualifique"): da 3ª vez segue como lembrete, nunca sai
    regime = [x for x in l3 if "contracheque" in x]
    assert len(regime) == 1 and "Lembrete do sistema" in regime[0] and "Não desqualifique" in regime[0]
    # anti-repetição e regra dura ficam sempre; o histórico não é mexido
    for linhas in (l1, l2, l3):
        assert any("Não pergunte de novo" in x for x in linhas)
        assert any(turno.ORIENTACAO_CRIANCA in x for x in linhas)
        assert "você: (sistema) pergunte algo" in linhas


def test_aviso_so_de_pergunta_sai_na_terceira():
    def rodar(fatos):
        entrada = Entrada(escritorio="E", agente="A", etapa="sdr", novas=["oi"], fatos=fatos)
        saida = Saida()
        linhas = ["\nMENSAGENS NOVAS DO LEAD:", "- oi", "\n(sistema) Pergunte agora quantas pessoas moram na casa."]
        return _avisos_de_pergunta_uma_vez(entrada, saida, linhas), saida
    _, s1 = rodar({})
    _, s2 = rodar({MARCA_AVISOS_DE_PERGUNTA: s1.fatos_depois[MARCA_AVISOS_DE_PERGUNTA]})
    l3, _ = rodar({MARCA_AVISOS_DE_PERGUNTA: s2.fatos_depois[MARCA_AVISOS_DE_PERGUNTA]})
    assert not any("moram na casa" in x for x in l3)
