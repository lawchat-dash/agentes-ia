"""Auditoria do dia 20/12 (275 leads): engano escrito de qualquer jeito (etiqueta e silêncio), preço segurado no Closer, cliente que assinou pelo link da equipe e régua da conferência dos desqualificados."""
from __future__ import annotations

import asyncio

import pytest

from app import conferencia_desq
from app.cerebro import turno
from app.pipeline import Atendimento as Pipeline


def _lead(t):
    return {"autor": "lead", "texto": t}


def _ia(t):
    return {"autor": "você", "texto": t}


def _ent(novas, historico=None, etapa="sdr", fatos=None):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, fatos=fatos or {}, historico=historico or [], novas=novas)


# ---- engano ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fala", ["Desculpa foi eradu", "Enviei sem qrer", "Amiga desculpa acertei errado",
                                  "eu acionei aqui sem querer me desculpa mesmo", "apertei sem querer"])
def test_engano_escrito_de_qualquer_jeito(fala):
    assert turno.engano_explicito([fala])
    assert turno._engano_no_comeco(_ent([fala], [_lead("Olá! Vi o anúncio")]))


@pytest.mark.parametrize("fala", ["o valor foi errado", "desculpa a demora", "sem querer incomodar, tenho uma dúvida",
                                  "foi errado o que o INSS fez"])
def test_nao_e_engano(fala):
    assert not turno.engano_explicito([fala])


def test_engano_no_meio_da_conversa_nao_encerra():
    historico = [_lead(t) for t in ("Oi", "2019", "Caí da escada no trabalho", "Sim, de carteira")]
    assert not turno._engano_no_comeco(_ent(["mandei a foto errada"], historico))
    assert not turno._engano_no_comeco(_ent(["apertei sem querer"], etapa="closer"))
    # com assunto junto, a conversa segue
    assert not turno._engano_no_comeco(_ent(["apertei sem querer, mas sofri um acidente e queria saber"]))


# ---- engano: etiqueta e silêncio (dono, 20/12) ---------------------------------------------------------------------

def test_engano_sai_sem_mensagem():
    saida = turno._sair_pela_intencao(_ent(["apertei errado"]), turno.Saida(), "engano", "encerrado")
    assert saida.mensagens == [] and saida.estado_lead == "encerrado" and saida.motivo_estado == "engano"
    parar = turno._sair_pela_intencao(_ent(["para de mandar"]), turno.Saida(), "pediu_para_parar", "encerrado")
    assert parar.mensagens                                   # quem pede para parar ainda recebe a despedida


def test_etiqueta_de_engano_na_conta():
    from app import automacoes
    from app.gestao.sincronizar_conta import ETIQUETAS_PADRAO
    assert automacoes.ETIQUETA_ENGANO in [n for n, _ in ETIQUETAS_PADRAO]


# ---- preço no Closer -------------------------------------------------------------------------------------------------

def test_preco_segurado_quando_o_lead_pergunta():
    pergunta = "Olha, se for aprovado, eu vou receber quanto? E pago quanto pela luta do procedimento do benefício?"
    adiou = ["Você não paga nada para começar e só paga se ele for aprovado; assim que eu terminar essas perguntinhas, "
             "te explico os valores certinho.", "Faz sentido para você?"]
    assert turno._segurou_o_preco(_ent([pergunta], etapa="closer"), adiou)
    assert turno._segurou_o_preco(_ent(["Ai como faz pra você da início"], etapa="closer"),
                                  ["✅ Você continua trabalhando normalmente.", "Essas vantagens fariam diferença no seu dia a dia?"])


def test_preco_dito_ou_sem_pergunta_de_preco():
    assert not turno._segurou_o_preco(_ent(["Quanto vocês cobram?"], etapa="closer"),
                                      ["Os honorários são 30% do retroativo. Posso começar a sua ficha?"])
    assert not turno._segurou_o_preco(_ent(["Sim"], etapa="closer"), ["✅ Atendimento online.", "Faz sentido para você?"])
    assert not turno._segurou_o_preco(_ent(["Quanto tempo demora?"], etapa="closer"), ["✅ Atendimento online."])


# ---- cliente que assinou pelo link da equipe ----------------------------------------------------------------------

class _Repo:
    def __init__(self, assinou=None, erro=False):
        self._assinou, self._erro = assinou, erro

    async def assinou_pela_equipe(self, id_lead):
        if self._erro:
            raise RuntimeError("banco fora")
        return self._assinou


def _pipeline(repo):
    p = Pipeline.__new__(Pipeline)
    p.repo = repo
    return p


def test_assinou_pela_equipe():
    assert asyncio.run(_pipeline(_Repo(True))._assinou_pela_equipe("x")) is True
    assert asyncio.run(_pipeline(_Repo(False))._assinou_pela_equipe("x")) is False
    assert asyncio.run(_pipeline(_Repo(erro=True))._assinou_pela_equipe("x")) is False      # nunca segura o atendimento
    assert asyncio.run(_pipeline(object())._assinou_pela_equipe("x")) is False              # repositório sem a consulta


# ---- conferência dos desqualificados -------------------------------------------------------------------------------

def test_regua_da_conferencia():
    assert "já dei entrada na aposentadoria" in conferencia_desq.SISTEMA
    assert "BPC/LOAS no próprio nome" in conferencia_desq.SISTEMA


# ---- a IA lê a conversa inteira (dono, 20/12) --------------------------------------------------------------------

def test_conversa_inteira_vai_para_a_ia_e_o_resumo_so_quando_nao_coube():
    from dataclasses import replace

    from app.memoria import ComecoDaConversa
    toda = [_lead(f"fala {n}") for n in range(120)]
    e = replace(_ent(["oi"], toda[-40:]), conversa_inteira=toda, comeco_conversa=ComecoDaConversa(resumo="- Caso: queda"))
    assert turno._conversa_toda(e) == toda
    assert turno._com_comeco_da_conversa("SIS", e) == "SIS"
    assert "- Caso: queda" in turno._com_comeco_da_conversa("SIS", replace(e, conversa_cortada=True))
    assert turno._conversa_toda(_ent(["oi"], toda[-3:])) == toda[-3:]


def test_senha_e_dado_bancario_antigos_nao_chegam_a_ia():
    from dataclasses import replace
    antigas = [_ia("Qual a senha do gov.br?"), _lead("a senha é Jose@1234"), _lead("agência 1234 conta 56789-0")]
    e = replace(_ent(["oi"], [_lead("tudo bem")] * 3), conversa_inteira=antigas + [_lead("tudo bem")] * 3)
    saida = turno._conversa_inteira_mascarada(e, e.historico)
    texto = " ".join(m["texto"] for m in saida.conversa_inteira)
    assert "Jose@1234" not in texto and "56789-0" not in texto
    assert len(saida.conversa_inteira) == len(e.conversa_inteira)


# ---- causas fixas tiradas das 40 falhas que se repetiam em toda tentativa ------------------------------------------

RURAL = ["Você tem algum documento daquela época, como bloco de produtor, nota de venda da produção ou PRONAF?"]


@pytest.mark.parametrize("fala,avisa", [("Trabalhava sim só que na época fazia 2 meses que tava parado", True), ("Sim", True),
                                        ("Não, era na roça por conta", False), ("Sim, mas não de carteira", False)])
def test_prova_rural_de_quem_tinha_carteira(fala, avisa):
    e = _ent([fala], [_ia("Qual era a sua profissão?"), _lead("Colheita de café"),
                      _ia("Na época do acidente, você trabalhava de carteira assinada?")])
    assert turno._pede_prova_rural_de_quem_tinha_carteira(e, RURAL) is avisa


def test_nao_repete_a_propria_fala_quando_o_lead_so_confirma():
    dita = "Não precisa enviar outro exame agora; o advogado avalia os exames na análise do seu caso."
    historico = [_lead("Precisa de outro exame?"), _ia(dita)]
    assert turno._repetiu_a_fala_de_antes(_ent(["OK"], historico), [dita + " Ficou alguma dúvida?"])
    assert turno._repetiu_a_fala_de_antes(_ent(["🆗"], historico), [dita])
    assert not turno._repetiu_a_fala_de_antes(_ent(["OK"], historico), ["Combinado! Seguimos por aqui 😊"])
    assert not turno._repetiu_a_fala_de_antes(_ent(["não entendi, repete?"], historico), [dita])


def test_leitura_da_foto_traz_o_cep_e_nao_o_cpf():
    from app.midia.openai_visao import PROMPT_IMAGEM
    assert "CEP" in PROMPT_IMAGEM and "Admissão não é saída" in PROMPT_IMAGEM
    assert "Não copie CPF, RG, número de CNH nem dados bancários" in PROMPT_IMAGEM


# ---- lead hostil pausa a IA (dono, 20/12) ---------------------------------------------------------------------------

@pytest.mark.parametrize("fala,tipo", [("Vai toma no cu", "ofensa"), ("\U0001F595\U0001F3FE\U0001F595\U0001F3FE", "gesto"),
                                       ("Que merda a gente tenta deletar e não dá,vou fazer denuncia", "ameaca"),
                                       ("vocês são uns golpistas", "ofensa"), ("vou processar vocês", "ameaca")])
def test_lead_hostil(fala, tipo):
    assert turno.lead_hostil([fala]) == tipo


@pytest.mark.parametrize("fala", ["trabalhava como coletor em caminhão de lixo", "fui roubado por um ladrão e caí",
                                  "tenho medo de ser golpe", "meu patrão era um safado, não assinou a carteira",
                                  "vou denunciar a empresa que me demitiu?", "isso é golpe?", "que merda de acidente"])
def test_relato_do_caso_e_duvida_nao_sao_hostilidade(fala):
    assert turno.lead_hostil([fala]) is None


def test_regua_do_bpc_no_auxilio():
    assert "dono, 20/12: desqualifica" in conferencia_desq.SISTEMA
