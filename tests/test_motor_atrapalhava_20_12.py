"""20/12, noite: a IA estava certa e o motor a corrigiu para errado (50 conversas do dia lidas uma a uma)."""
import asyncio
from types import SimpleNamespace

import pytest

from app.cerebro import resposta_curta, turno, verificador
from app.cerebro.extrator import normalizar
from app.modelo import Resultado


class _Falso:
    def __init__(self, **dados):
        self.dados = {"pergunta": "", "prova": "", "motivo": "", "repete": False, "duvida_ignorada": "", **dados}

    async def gerar(self, **_):
        return Resultado(dados=self.dados, chamadas=[])


def _ver(historico, novas, resposta, **dados):
    return asyncio.run(verificador.verificar(_Falso(**dados), historico=historico, novas=novas, resposta=[resposta],
                                             nome_modelo="x"))


@pytest.mark.parametrize("frase", ["queria mais informações, por favor.", "Posso ter mais informações sobre isso?",
                                   "gostaria de saber se possuo direito?", "tenho direito ao Auxílio-Acidente?",
                                   "gostaria de saber mais", "Tenho interesse e queria mais informações, por favor.",
                                   "Sofri um acidente e fiquei com sequelas, tenho direito ao Auxílio-Acidente?",
                                   "quero saber sobre o AUXÍLIO ACIDENTE"])
def test_frase_do_anuncio_nao_e_duvida(frase):
    assert not _ver([], [frase], "Em que mês aconteceu?", duvida_ignorada=frase).duvida_ignorada


def test_duvida_de_verdade_continua_valendo():
    for frase in ("Quais são os requisitos para solicitar o BPC/LOAS?", "Como funciona?", "Ai como faz pra você da início"):
        assert _ver([], [frase], "Qual a sua idade?", duvida_ignorada=frase).duvida_ignorada
    meio = [{"autor": "você", "texto": "Qual a sua idade?"}, {"autor": "lead", "texto": "40"}]
    assert _ver(meio, ["tenho direito?"], "Você tem laudo?", duvida_ignorada="tenho direito?").duvida_ignorada


def test_sim_de_outra_pergunta_nao_e_prova():
    h = [{"autor": "você", "texto": "Conseguimos ajudar sim! Posso te explicar rapidinho como funciona o BPC?"}]
    p = "Conseguiu entender como o benefício funciona?"
    assert not _ver(h, ["Sim"], p, pergunta=p, prova="Sim", repete=True).repete
    h = [{"autor": "você", "texto": "Você já tem advogado cuidando do pedido?"}]
    p = "Você já tem algum advogado cuidando desse pedido?"
    assert _ver(h, ["Não"], p, pergunta=p, prova="Não", repete=True).repete


def _desq(novas, pergunta):
    e = SimpleNamespace(historico=[{"autor": "lead", "texto": "recebo o bpc"}, {"autor": "você", "texto": pergunta}],
                        novas=novas)
    s = SimpleNamespace(fatos_depois={}, fatos_novos=[])
    return turno._desqualificacao_sem_motivo(e, SimpleNamespace(config={}), s, "desqualificado")


def test_sim_em_mensagem_propria_confirma():
    p = "Só pra eu não errar: o BPC que você recebe atualmente está no seu nome?"
    assert _desq(["Sim", "Auxílio acidente", "Ok obrigado"], p) is None
    assert _desq(["Sim", "Não"], p)
    assert _desq(["Sim, moramos em casa própria"], p)


def test_tempo_trabalhado_nao_e_saida():
    def f(chave, trecho):
        return resposta_curta.tempo_de_trabalho_como_saida(chave, trecho, normalizar)
    k = "demissao_meses_antes_do_acidente"
    assert f(k, "Aí eu trabalhei na fazenda três meses com carteira assinada")
    assert f(k, "depois do acidente, trabalhei mais nove meses de carteira assinada")
    assert f("demissao_ano", "Eu pagava o MEI em 2019 pra 2020")
    for trecho in ("uns 8 meses antes", "tinha saído fazia 1 ano", "trabalhei lá e saí 3 meses antes", "5 meses"):
        assert not f(k, trecho)
    assert not f("demissao_ano", "trabalhei de carteira até 2020")


def test_outra_pessoa_enganada_nao_e_desconfianca():
    assert not turno._lead_desconfia(["E ele não recebeu quase nada. Acredito que ele foi enganado."])
    assert turno._lead_desconfia(["já fui enganado, isso é golpe?"])


def test_bloco_igual_ao_da_ultima_resposta_nao_sai_de_novo():
    bloco = ["Antes de falar em valor ou contrato, quero te mostrar por que vale a pena fazer tudo com a gente.",
             "✅ Cálculo exato feito por especialista.", "✅ Você só paga se o benefício for aprovado."]
    e = SimpleNamespace(historico=[{"autor": "você", "texto": t} for t in [*bloco, "Faz sentido para você?"]],
                        novas=["[O lead enviou uma imagem. O que dá para ver:] rescisão"])
    s = SimpleNamespace(eventos=[], fatos_depois={})
    msgs = [{"tipo": "texto", "texto": t} for t in ["Recebi aqui!", *bloco, "Faz sentido para você?"]]
    fica = [m["texto"] for m in turno._sem_baloes_ja_enviados(e, s, msgs, {}, "closer")]
    assert fica[0] == "Recebi aqui!" and not any(b in fica for b in bloco)


def test_nao_e_sim_juntos_nao_viram_fato():
    from app.cerebro import extrator, produto

    h = [{"autor": "você", "texto": "Você já tem advogado cuidando do pedido de Auxílio-Acidente?"}]
    p = produto.carregar("auxilio_acidente", {})

    def fatos(novas):
        e = extrator.pela_pergunta(extrator.Extracao(), h, novas, {}, p)
        return [f.chave for f in e.fatos]
    assert "tem_advogado_no_caso" in fatos(["Não"])
    assert not fatos(["Não", "Sim"])
