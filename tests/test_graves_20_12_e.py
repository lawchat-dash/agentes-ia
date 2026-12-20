"""Graves de 20/12, frente E: dúvida que volta sem resposta, BPC junto com auxílio-acidente, tela da assinatura, valor do
contrato diferente do cadastro e link prometido que não era mandado. Falas reais mínimas, sem dado pessoal."""
from __future__ import annotations

import pytest

from app.cerebro import auditor, catalogo, extrator, sinais, turno
from tests.test_noite_motor_4 import BPC, conteudos, entrada, extrai, produto, resposta, sistemas, textos, tipos, turno_com

AA = produto("auxilio-acidente-v2")


def h(*falas):
    """Histórico: "l:" é fala do lead; o resto é da IA."""
    return [{"autor": "lead", "texto": f[2:]} if f.startswith("l:") else {"autor": "você", "texto": f} for f in falas]


# ------------------------------------------------------------------ 4d5e789b: "não entendi ainda" fora da pergunta certa
COBRANCA = "A forma exata de pagamento o escritório explica certinho. Ficou claro pra você?"
COLETA = "Podemos iniciar a coleta dos dados?"
NAO_ENTENDI = "Então, eu não entendi ainda direito. É 30% do salário mínimo durante quatro meses, é isso?"


def test_nao_entendi_claro_vale_com_qualquer_pergunta():
    assert turno._nao_entendeu(entrada([NAO_ENTENDI], etapa="closer", historico=h(COLETA)))
    assert turno._nao_entendeu(entrada(["não compreendi isso aí"], etapa="closer", historico=h(COLETA)))


@pytest.mark.parametrize("fala", [
    "Não", "mais ou menos", "não ficou", "agora entendi", "antes eu não entendi, mas agora já entendi",
    "o INSS negou e eu não entendi nada", "não entendi por que cortaram", "não entendo de computador", "como eu não entendo sobre esses direitos",
    "não entendo nada dessas coisas de internet",
])
def test_outras_falas_nao_viram_nao_entendi(fala):
    assert not turno._nao_entendeu(entrada([fala], etapa="closer", historico=h(COLETA)))


async def test_duvida_que_volta_sem_resposta_vai_para_a_equipe():
    fala_da_ia = "Uma pessoa da equipe vai te explicar esse ponto dos honorários por aqui."
    modelo, saida = await turno_com([NAO_ENTENDI], resposta(fala_da_ia, notificacao="analise_humana"), etapa="closer",
                                    historico=h(COBRANCA, "l:Certo", COLETA))
    assert turno.LINHA_DUVIDA_QUE_VOLTOU in conteudos(modelo)[0] and turno.LINHA_NAO_ENTENDEU not in conteudos(modelo)[0]
    assert saida.estado_lead == "pausado" and saida.sinais == ["analise_humana"]
    assert fala_da_ia in " ".join(textos(saida))


async def test_primeiro_nao_entendi_a_ia_explica_sem_chamar_a_equipe():
    modelo, _ = await turno_com([NAO_ENTENDI], etapa="closer", historico=h("São 4 benefícios ao final.", COLETA))
    assert turno.LINHA_NAO_ENTENDEU_CLARO in conteudos(modelo)[0]
    assert turno.LINHA_DUVIDA_QUE_VOLTOU not in conteudos(modelo)[0]


def test_e_isso_que_estou_perguntando_e_a_mesma_duvida():
    fala = "Não, é isso que eu estou te perguntando, eu vou ficar três meses sem receber?"
    assert turno._duvida_que_voltou(entrada([fala], etapa="closer", historico=h(COBRANCA, "Posso começar a sua ficha?")))
    assert not turno._duvida_que_voltou(entrada(["Certo, pode sim"], etapa="closer", historico=h(COBRANCA)))


# --------------------------------------------------------------- 2f6f464a: BPC e auxílio-acidente não se recebem juntos
def _situacoes(novas, prod, **kw):
    return "\n".join(turno._linhas_de_situacao(entrada(novas, prod=prod, **kw), prod, "sdr"))


JUNTOS = catalogo.REGRAS_DE_SITUACAO.get("bpc_com_auxilio_acidente") or "(falta)"


def test_bpc_junto_com_auxilio_acidente_leva_o_fato():
    assert JUNTOS in _situacoes(["vou entrar com o Loas antes, entrar com os dois vai dar conflito, né?"], AA)
    # A fala seguinte chegou mal transcrita: o BPC está numa das últimas falas do lead.
    assert JUNTOS in _situacoes(["se eu entrar com os dois ao mesmo tempo não dá conflito no INSS?"], AA,
                                historico=h("l:vou entrar com o Loas", "Entendo."))
    assert JUNTOS in _situacoes(["posso pedir o auxílio-acidente também?"], BPC)
    assert "não" in JUNTOS and "juntos" in JUNTOS and "Só se" in JUNTOS


@pytest.mark.parametrize("fala,prod", [
    ("quebrei o tornozelo no trabalho", AA), ("posso receber junto com o salário?", AA), ("ele recebe o BPC?", BPC),
    ("sofri um acidente de moto", BPC),
])
def test_conversa_comum_nao_fala_dos_dois_beneficios(fala, prod):
    assert JUNTOS not in _situacoes([fala], prod)


# ------------------------------------------------------- 53d63fca e 75e1cb84: tela da assinatura e valor do contrato
async def test_campo_que_nao_preenche_chega_com_a_regra_certa():
    modelo, saida = await turno_com(["não deixa eu preencher esse campo"], etapa="assinatura",
                                    extracao=extrai(sinais_=["dificuldade_assinatura"]))
    sistema, conteudo = sistemas(modelo)[0], conteudos(modelo)[0]
    assert "você não vê a tela" in sistema and "pode ficar em branco" in sistema
    assert "Não diga que vai passar para a equipe" not in conteudo and "analise_humana" in conteudo
    assert "sinal_dificuldade_assinatura" in tipos(saida) and not saida.estado_lead       # 1ª queixa: a IA segue


def test_campo_que_nao_preenche_e_dificuldade_para_quem_le_o_sinal():
    assert "preencher" in sinais.DESCRICAO_DOS_SINAIS["dificuldade_assinatura"]
    assert "preencher" in auditor.PARTES["dificuldade_assinatura"][2]
    linha = next(x for x in extrator.GUIA_AUXILIO_ACIDENTE.splitlines() if x.startswith("- dificuldade_assinatura"))
    assert "preencher" in linha


def test_valor_do_contrato_diferente_dos_honorarios_vai_para_a_equipe():
    assert "valor do contrato diferente dos HONORÁRIOS" in catalogo.REGRA_ASSINATURA
    assert "Coelho" not in catalogo.REGRA_ASSINATURA                                      # nota interna fora do prompt


def test_regra_da_tela_e_do_valor_so_na_assinatura():
    """Na coleta, "e-mail não é obrigatório" está certo; no Closer, o valor errado se corrige pelo card."""
    for papel in ("closer", "contratos"):
        regras = catalogo.regras_do_motor(papel, {}, ["closer"], familia="auxilio_acidente")
        assert "pode ficar em branco" not in regras and "valor do contrato diferente" not in regras


# ------------------------------------------------------------------------- dac3e249: link prometido tem que ser mandado
PROMESSA = "Claro. Vou pedir para reenviar o link de assinatura por aqui; me avisa quando ele aparecer para você?"


async def test_prometeu_o_link_o_sistema_manda():
    _, saida = await turno_com(["Você enviou ?", "Não recebi"], PROMESSA, etapa="assinatura")
    assert saida.intencoes.get("pediu_link") and saida.fatos_depois.get(turno.MARCA_LINK_REENVIADO)
    assert "link_prometido" in tipos(saida)


@pytest.mark.parametrize("fala_da_ia", [
    "Quando o link chegar, é só tocar nele.", "O link já foi enviado por aqui.", "Se precisar, vou reenviar o link.",
    "Não vou mandar o link de novo agora.", "Vou te mandar o link da avaliação no Google.",
    "O link de assinatura já apareceu para você?",
])
def test_citar_o_link_nao_e_prometer(fala_da_ia):
    assert not turno._prometeu_o_link([fala_da_ia])


async def test_promessa_fora_da_assinatura_ou_ja_assinado_nao_reenvia():
    _, saida = await turno_com(["ok"], PROMESSA, etapa="closer")
    assert not saida.intencoes.get("pediu_link")
    _, saida = await turno_com(["Já assinei"], PROMESSA, etapa="assinatura")
    assert not saida.intencoes.get("pediu_link")


@pytest.mark.parametrize("fala", ["Ainda não", "Ainda não apareceu", "não recebi nada no email nem no WhatsApp"])
async def test_link_reenviado_e_nao_chegou_avisa_a_equipe(fala):
    modelo, saida = await turno_com([fala], "Pedi para a equipe te ajudar com o link por aqui.", etapa="assinatura",
                                    fatos={turno.MARCA_LINK_REENVIADO: True},
                                    historico=h(PROMESSA, "l:Ok", "O link de assinatura já apareceu para você?"))
    assert "sinal_dificuldade_assinatura" in tipos(saida) and "dificuldade_assinatura" in saida.sinais
    assert turno.ORIENTACAO_LINK_NAO_CHEGOU in conteudos(modelo)[0] and not saida.estado_lead


@pytest.mark.parametrize("fala", ["não recebi o código", "ainda não recebi nenhum pagamento do INSS", "Sim, chegou",
                                  "minha filha não chegou ainda"])
def test_nao_recebi_outra_coisa_nao_e_o_link(fala):
    assert not turno._link_nao_chegou(entrada([fala], etapa="assinatura", fatos={turno.MARCA_LINK_REENVIADO: True},
                                              historico=h("Me avisa por aqui quando terminar.")))


def test_nao_chegou_na_primeira_vez_so_reenvia():
    assert not turno._link_nao_chegou(entrada(["Não recebi"], etapa="assinatura"))
    for guia in (extrator.GUIA_AUXILIO_ACIDENTE, AA.guia_do_extrator()):
        linha = guia.split("- pediu_link")[1].split("\n- ")[0]
        assert "não recebi" in linha and "código" in linha


# ---------------------------------------------------------------------------------- achados da revisão desta frente
ACEITES = ["Não entendo muito essas coisas, mas pode fazer sim",
           "Pode sim. A empresa me mandou embora e eu não entendi nada na época",
           "sim pode, eu não entendo mexer direito no celular", "não entendi muito bem, mas confio em vocês"]


SEGUE = {**resposta("Perfeito! Vamos começar a sua ficha."), "transferir_para": "contratos"}


@pytest.mark.parametrize("fala", ACEITES)
async def test_leigo_que_aceita_segue_para_o_contrato(fala):
    modelo, saida = await turno_com([fala], SEGUE,
                                    etapa="closer", historico=h("Esse detalhe o escritório explica.", COLETA))
    assert saida.etapa_depois == "contratos" and "trava_nao_entendeu" not in tipos(saida)
    assert "(sistema) O lead não entendeu" not in conteudos(modelo)[0]


async def test_quem_nao_entendeu_de_verdade_continua_segurado():
    _, saida = await turno_com(["Não entendi"], SEGUE,
                               etapa="closer", historico=h(COLETA))
    assert "trava_contrato_sem_entender" in tipos(saida) and saida.etapa_depois == "closer"     # para o contrato é falta de aceite


@pytest.mark.parametrize("fala", [
    "não entendi nada do que o médico falou", "me deram alta e eu não entendi nada na época",
    "fui no inss e não entendi o que a moça falou mas já tenho os papéis", "eu não entendo porque cortaram meu benefício",
])
def test_historia_do_lead_nao_e_duvida_da_ia(fala):
    assert not turno._diz_que_nao_entendeu(entrada([fala], etapa="closer", historico=h(COLETA)))


@pytest.mark.parametrize("fala", [
    "não entendi, pode explicar de novo", "não entendo direito, é por mês", "não entendi como vou pagar",
    "Pode sim, mas não entendi. Pago 4 salários?", "não entendi, pode mandar em áudio",
    "quero fazer uma pergunta, não entendi", "não entendi como pode",
])
def test_duvida_de_verdade_conta(fala):
    assert turno._diz_que_nao_entendeu(entrada([fala], etapa="closer", historico=h(COLETA)))


@pytest.mark.parametrize("deixou", ["O escritório vai explicar isso direitinho.", "A equipe vai te explicar esse ponto."])
def test_vai_explicar_tambem_e_deixar_para_depois(deixou):
    assert turno._duvida_que_voltou(entrada(["não entendi"], etapa="closer", historico=h(deixou)))


def test_duvida_antiga_nao_e_a_mesma():
    antigo = h("Esse detalhe o escritório explica.", "l:ok", "Qual a sua cidade?", "l:aqui", "Qual o número do RG?")
    assert not turno._duvida_que_voltou(entrada(["não entendi"], etapa="closer", historico=antigo))
    assert "Se for outra coisa, só explique" in turno.LINHA_DUVIDA_QUE_VOLTOU


def _sem_link(fala, pergunta="Me avisa por aqui quando terminar."):
    return turno._link_nao_chegou(entrada([fala], etapa="assinatura", fatos={turno.MARCA_LINK_REENVIADO: True},
                                          historico=h(pergunta)))


@pytest.mark.parametrize("pergunta,fala", [
    ("O link já chegou por aqui. Conseguiu assinar?", "Ainda não"),
    ("Você conseguiu abrir o link que chegou aqui no WhatsApp?", "ainda não"),
    ("O link já apareceu aqui na conversa. Ficou alguma dúvida para assinar?", "não"),
    ("Você recebeu o código de confirmação?", "não recebi"),
    ("O link está aqui em cima. O código chegou no seu celular?", "não recebi ainda"),
])
def test_nao_a_outra_pergunta_nao_e_link_que_nao_chegou(pergunta, fala):
    assert not _sem_link(fala, pergunta)


@pytest.mark.parametrize("fala", [
    "Já assinei, mas não recebi a cópia do contrato", "assinei sim só não recebi nada no e-mail",
    "Agora chegou, antes não recebi o link", "Chegou sim o link, é que não apareceu na hora no whats",
    "ainda não recebi o contrato assinado de volta",
])
def test_ja_assinou_ou_ja_chegou_nao_e_link_que_nao_chegou(fala):
    assert not _sem_link(fala)


@pytest.mark.parametrize("pergunta,fala", [
    ("Reenviei o link. Já chegou?", "Ainda não"), ("Você recebeu o código?", "não recebi nem o link"),
    ("Conseguiu assinar?", "o link não chegou"), ("Conseguiu assinar?", "não recebi nada"),
    ("Conseguiu assinar?", "já recebi o e-mail, mas o link não chegou"),
])
def test_link_que_nao_chegou_continua_valendo(pergunta, fala):
    assert _sem_link(fala, pergunta)


@pytest.mark.parametrize("fala_da_ia", [
    "Não se preocupe, vou reenviar o link por aqui agora.", "Como o link não chegou, vou te mandar o link de novo.",
    "O sistema vai reenviar o link agora.", "Já pedi para reenviar o link.", "O link será reenviado agora.",
    "Já te reenvio o link.", "Se ainda não chegou, vou reenviar o link.", "Vou reenviar o link, se não aparecer me avisa.",
])
def test_outras_formas_de_prometer_o_link(fala_da_ia):
    assert turno._prometeu_o_link([fala_da_ia])


@pytest.mark.parametrize("fala_da_ia", [
    "Se quiser, te reenvio o link.", "Posso reenviar o link se você precisar.", "Vou reenviar o link se você precisar.",
    "Se não estiver mais com o link, me avise que peço o reenvio do link.", "O link não será reenviado agora.",
    "Se o link não chegar, vou reenviar o link.", "O link da avaliação será enviado depois.",
])
def test_condicao_ou_negacao_nao_promete(fala_da_ia):
    assert not turno._prometeu_o_link([fala_da_ia])
