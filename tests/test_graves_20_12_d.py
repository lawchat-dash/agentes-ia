"""20/12: erros graves da auditoria (frente D). A conversa parava ou a resposta passava por cima do que o lead disse:
explicação dispensada, "tenho direito?", pedido de endereço, ficha aceita, texto igual de novo e renda sem decisão.
Só a fala mínima dos leads reais; nomes e endereços inventados."""
from __future__ import annotations

import pytest

from app.cerebro import catalogo, extrator, resposta_curta, turno, verificador
from app.followup import agente as followup
from app.modelo import ModeloFalso
from tests.test_auditoria_7dias_conjunto import AUXILIO, BPC, FATOS, FATOS_BPC, INSTRUCOES
from tests.test_catalogo_weaver import entrada, extrai, resposta

CONVITE = "Posso te explicar como funciona o Auxílio-Acidente?"
URL_EXPLICA = "https://midia.invalid/roteiro/abc-como-funciona-auxilio.ogg"
URL_HONORARIOS = "https://midia.invalid/roteiro/abc-honorarios.ogg"
MIDIAS = {"como funciona auxilio": URL_EXPLICA, "honorarios": URL_HONORARIOS}
ROTEIRO = "ETAPA 1. Explique: [[audio:como funciona auxilio]]\nETAPA 2. Honorários: [[audio:honorarios]]\nacionar tool `contratos`."
FICOU_CLARO = "Conseguiu entender como o benefício funciona?"


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _e(falas, historico=(), etapa="sdr", prod=AUXILIO, fatos=None, **extra):
    e = entrada(list(falas), etapa=etapa, prod=prod, fatos=dict(fatos or {}), historico=list(historico))
    for chave, valor in extra.items():
        setattr(e, chave, valor)
    return e


async def _turno(falas, ia, instrucao=None, notificacao="", **kw):
    e = _e(falas, **kw)
    e.instrucoes = {e.etapa: instrucao or INSTRUCOES[e.etapa]}
    r = {**resposta(ia), "notificacao": notificacao} if isinstance(ia, str) else ia
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [r] * 2, "auditor": {"resultado": "nao"}})
    saida = await turno.processar(modelo, e)
    textos = [str(m.get("texto") or "") for m in saida.mensagens if m.get("tipo") == "texto"]
    midias = [str(m.get("url") or "") for m in saida.mensagens if m.get("tipo") == "midia"]
    pedidos = [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"]
    return saida, textos, midias, pedidos


def _tipos(saida):
    return {e["tipo"] for e in saida.eventos}


# ------------------------------------------------------------------------- 737f994e: o lead dispensou a explicação
@pytest.mark.parametrize("fala", ["Isso já tenho conhecimento obrigado", "Já sei", "Já conheço", "Não precisa explicar",
                                  "Já estou ciente"])
async def test_dispensou_a_explicacao_e_o_audio_nao_sai(fala):
    saida, textos, midias, pedidos = await _turno(
        [fala, "So precisava de um advogado"], "Certo, vamos direto ao ponto. Posso te explicar os honorários?", ROTEIRO,
        historico=[_ia(CONVITE)], etapa="closer", fatos=FATOS, midias_roteiro=MIDIAS)
    assert not midias and "honorários" in textos[-1]
    assert turno.LINHA_JA_SABE_COMO_FUNCIONA in pedidos[0]


async def test_sim_ao_convite_continua_com_o_audio():
    _, _, midias, pedidos = await _turno(["Sim"], "Vamos lá. Posso te explicar os honorários?", ROTEIRO,
                                         historico=[_ia(CONVITE)], etapa="closer", fatos=FATOS, midias_roteiro=MIDIAS)
    assert midias == [URL_EXPLICA] and turno.LINHA_JA_SABE_COMO_FUNCIONA not in pedidos[0]


def test_dispensa_so_vale_para_a_explicacao_do_beneficio():
    assert turno._dispensou_a_explicacao(_e(["Ok"], [_ia(CONVITE), _lead("já sei"), _ia("Faz sentido?")]))
    assert turno._dispensou_a_explicacao(_e(["Pode sim"], [_ia(CONVITE), _lead("já sei"), _ia(turno.PERGUNTA_DOS_HONORARIOS)]))
    assert not turno._dispensou_a_explicacao(_e(["Já sei"], [_ia("Sabe o ano do acidente?")]))
    assert not turno._dispensou_a_explicacao(_e(["Já sei"], [_ia("Posso te explicar como funciona a cobrança dos honorários?")]))
    assert not turno._dispensou_a_explicacao(_e(["Já sei mais ou menos"], [_ia(CONVITE)]))
    assert not turno._dispensou_a_explicacao(_e(["Mas como funciona?"], [_ia(CONVITE), _lead("já sei"), _ia("Certo.")]))
    assert turno._proximo_passo_do_closer(_e(["Isso já tenho conhecimento"], [_ia(CONVITE)], "closer"), turno.Saida(
        fatos_depois=dict(FATOS)), AUXILIO, []) == turno.PERGUNTA_DOS_HONORARIOS


# ------------------------------------------------------------------------- e65fd493, ff0d46bb: "tem direito?"
TUDO_RESPONDIDO = [_ia("Já tem laudo?"), _lead("sim"), _ia("A família tem o CadÚnico atualizado?"), _lead("tem")]


async def test_tem_direito_com_tudo_respondido_diz_que_da_para_ajudar():
    _, _, _, pedidos = await _turno(["Só quero saber se ele tem direito"], "Conseguimos ajudar nesse caso. "
                                    "Posso te explicar como funciona o BPC?", prod=BPC, fatos=FATOS_BPC, historico=TUDO_RESPONDIDO)
    assert turno.ORIENTACAO_TEM_DIREITO_PRONTO in pedidos[0]


@pytest.mark.parametrize("fala", ["Aí me falaram que eu não tinha direito, não.", "Tenho direito?", "Tem chance?",
                                  "Eu queria saber se tem alguma situação aí que ganha."])
async def test_tem_direito_com_dado_faltando_responde_antes_da_pergunta(fala):
    _, _, _, pedidos = await _turno([fala], "Entendi. Qual é o seu nome?", fatos={"acidente_ano": 2025})
    assert turno.ORIENTACAO_TEM_DIREITO_FALTANDO in pedidos[0]


@pytest.mark.parametrize("fala, fatos", [
    ("No cras falou que eu tinha direito", {}), ("Ele não tem direito de mexer comigo", {}),
    ("Quero saber se ele tem direito", {"tem_advogado_no_caso": "sim"}), ("Tenho direito?", {"sequela": "nao"})])
def test_relato_ou_motivo_de_desqualificar_nao_leva_a_linha(fala, fatos):
    fatos = {**FATOS, **fatos}
    assert turno._linha_do_tem_direito(_e([fala], fatos=fatos), turno.Saida(fatos_depois=fatos), AUXILIO, "sdr") is None


def test_verificador_confere_a_duvida_do_direito():
    assert verificador._PERGUNTA_DO_LEAD.search("so quero saber se ele tem direito")
    assert not verificador._PERGUNTA_DO_LEAD.search("ele ficou com dor no lado direito")


# ------------------------------------------------------------------------- fee2bea9: o endereço pedido
PEDE_ENDERECO = "Gostaria de ir no escritório de vocês para conversar pessoalmente manda o endereço"
CADASTRO = {"dados_escritorio": "Escritório: Silva\nEndereço: Rua das Flores, 100, Centro, Cidade/UF, 12345-678\nSite: x.com"}
SEM_ENDERECO = "Em que mês e ano aconteceu o acidente?"


async def test_endereco_pedido_entra_antes_da_pergunta():
    saida, textos, _, _ = await _turno([PEDE_ENDERECO], SEM_ENDERECO, conhecimento=dict(CADASTRO))
    posicao = next(i for i, t in enumerate(textos) if "Rua das Flores, 100" in t)
    assert "?" not in textos[posicao] and "?" in textos[-1] and posicao < len(textos) - 1
    assert "endereco_pelo_motor" in _tipos(saida)


async def test_endereco_nao_sai_dobrado_nem_sem_pedido():
    saida, textos, _, _ = await _turno([PEDE_ENDERECO], "Ficamos na R. das Flores, nº 100, no Centro. " + SEM_ENDERECO,
                                       conhecimento=dict(CADASTRO))
    assert sum("Flores" in t for t in textos) == 1 and "endereco_pelo_motor" not in _tipos(saida)
    saida, textos, _, _ = await _turno(["Bati a moto no centro da cidade"], SEM_ENDERECO, conhecimento=dict(CADASTRO))
    assert not any("Flores" in t for t in textos)


async def test_sem_endereco_no_cadastro_so_avisa():
    saida, textos, _, _ = await _turno([PEDE_ENDERECO], SEM_ENDERECO, conhecimento={"dados_escritorio": "E-mail: a@b.com"})
    assert "endereco_sem_cadastro" in _tipos(saida) and not any("ndereço" in t for t in textos)


def test_endereco_so_pela_linha_com_rotulo():
    def le(t):
        return turno._endereco_do_cadastro(_e(["oi"], conhecimento={"dados_escritorio": t}))

    assert le("📍 *Endereço*: Av. Brasil, 10, Centro") == "Av. Brasil, 10, Centro"
    assert le("Endereço completo:\nAv. Brasil, 10, Centro") == "Av. Brasil, 10, Centro"
    assert le("Atendemos na Av. Brasil, 10") == le("Endereço de e-mail: a@b.com.br") == le("Endereço:\nSite: x.com.br") == ""


# ------------------------------------------------------------------------- 3c97bf49: aceitou deixar a ficha pronta
def test_prompt_diz_o_que_fazer_quando_o_lead_aceita_a_ficha():
    regra = " ".join(catalogo.REGRA_FECHAMENTO.split())
    assert "Aceitou a ficha" in regra and "não pergunte dia nem período" in regra
    assert regra.index("Aceitou a ficha") < regra.index("Mantido: combine o dia")      # o adiamento mantido segue valendo


# ------------------------------------------------------------------------- 6fad33c5: follow-up do dado já dito
SEM_ADVOGADO = {"tem_advogado_no_caso": "nao"}


def test_followup_nao_pede_dado_ja_dito_em_frase_sem_interrogacao():
    assert followup.pergunta_o_que_ja_sabe(["Para eu poder ajudar melhor, preciso saber se você já contratou algum advogado "
                                            "para cuidar disso ou se ainda está sem. Me conta rapidinho?"], SEM_ADVOGADO)


@pytest.mark.parametrize("texto", [
    "Já sei que você não tem advogado cuidando disso. Posso começar a sua ficha?",
    "Me conta se você quer que eu explique como o nosso advogado trabalha.",
    "Só preciso saber se você já tem o laudo. Me conta rapidinho?",
    "Preciso saber se podemos seguir, já que você ainda não tem advogado."])
def test_followup_que_so_cita_o_dado_passa(texto):
    assert followup.pergunta_o_que_ja_sabe([texto], SEM_ADVOGADO) is None


# ------------------------------------------------------------------------- 6fad33c5: renda acima e nada mais a perguntar
PERGUNTA_GASTOS = ("Você tem algum gasto fixo com o tratamento da ansiedade, como remédios, terapias ou transporte para "
                   "consultas?")
RENDA_ACIMA = {"beneficiario_idade": 38, "condicao_saude": "ansiedade", "recebe_beneficio": "nenhum", "pessoas_na_casa": 1,
               "renda_total_reais": 2000, "tem_advogado_no_caso": "nao", "beneficiario_relacao": "proprio", "nome": "Vini"}
HIST_RENDA = [_ia(PERGUNTA_GASTOS), _lead("Não"), _ia("Já tem laudo?"), _lead("sim"), _ia("Você já fez o CadÚnico?")]
SOLTA = "Entendi que você ainda não tem advogado cuidando do pedido."
ANALISE = INSTRUCOES["sdr"] + " Na dúvida, notificação analise_humana: a equipe analisa."


def _gasto(pergunta, *falas):
    achados = resposta_curta.resolver([_ia(pergunta)], list(falas), {"gastos_condicao_reais", "recebe_beneficio"},
                                      extrator.normalizar)
    return [a.valor for a in achados if a.chave == "gastos_condicao_reais"]


def test_nao_aos_gastos_grava_zero():
    assert _gasto(PERGUNTA_GASTOS, "Não") == ["0"]
    assert BPC.validar_valor("gastos_condicao_reais", "0") == 0


@pytest.mark.parametrize("pergunta, falas", [
    (PERGUNTA_GASTOS, ["Não, só uns 200 de remédio"]), (PERGUNTA_GASTOS, ["Não", "Só o remédio"]), (PERGUNTA_GASTOS, ["Sim"]),
    ("Ele gasta muito tempo para se vestir por causa da condição?", ["Não"]),
    ("Tem alguma outra despesa com o tratamento?", ["Não"]),
    ("Tem gastos com remédio ou tem mais alguém com deficiência na casa?", ["Não"])])
def test_nao_que_nao_e_zero_de_gasto(pergunta, falas):
    assert _gasto(pergunta, *falas) == []


def test_linha_da_renda_diz_quando_a_conta_fechou():
    fechada = turno._linha_da_renda_bpc(BPC, {**RENDA_ACIMA, "gastos_condicao_reais": 0})
    assert "a conta está fechada" in fechada and "regra de renda do roteiro" in fechada
    for fatos in (RENDA_ACIMA, {**RENDA_ACIMA, "gastos_condicao_reais": 1500}, {**RENDA_ACIMA, "renda_total_reais": 900}):
        assert "fechada" not in turno._linha_da_renda_bpc(BPC, fatos)
    assert turno._linha_da_renda_bpc(BPC, {**RENDA_ACIMA, "gastos_condicao_reais": 0, "renda_a_conferir": "sim"}) \
        == turno.LINHA_RENDA_A_CONFERIR


async def test_renda_acima_com_tudo_respondido_manda_decidir_e_nao_sai_frase_solta():
    saida, textos, _, pedidos = await _turno(["Sim"], SOLTA, ANALISE, prod=BPC, fatos=RENDA_ACIMA, historico=HIST_RENDA)
    assert turno.ORIENTACAO_CONTA_DA_RENDA_FECHADA in pedidos[1] and "Termine com UMA pergunta" not in pedidos[1]
    assert saida.contexto["catalogo"]["notificacao"] == "analise_humana" and any("equipe" in t for t in textos)


@pytest.mark.parametrize("fatos, historico", [
    ({"renda_a_conferir": "sim"}, HIST_RENDA), ({"tem_advogado_no_caso": None}, HIST_RENDA), ({}, HIST_RENDA[2:]),
    ({"renda_total_reais": 600}, HIST_RENDA)])
def test_conta_aberta_segue_pedindo_a_pergunta(fatos, historico):
    fatos = {**RENDA_ACIMA, **fatos}
    assert not turno._conta_da_renda_fechada(_e(["Sim"], historico, prod=BPC, fatos=fatos), turno.Saida(fatos_depois=fatos),
                                             BPC, "sdr")


# ------------------------------------------------------------------------- 292965f6: só "Entendi, <nome>."
GENERICA = [_ia(turno.TEXTO_SEM_O_BARRADO), _lead("Não")]
FALA_DA_RENDA = "quando eu consigo trabalhar 1.500, 1.600, 1.700 por aí."


@pytest.mark.parametrize("notificacao, conferir, evento", [
    ("", "nao", "renda_sem_decisao"), ("", "sim", "sem_proximo_passo"), ("analise_humana", "nao", None)])
async def test_sem_proximo_passo_a_equipe_olha_e_o_lead_fica_sabendo(notificacao, conferir, evento):
    saida, textos, _, _ = await _turno([FALA_DA_RENDA], "Entendi, Vini.", ANALISE, notificacao, prod=BPC,
                                       fatos={**RENDA_ACIMA, "renda_a_conferir": conferir},
                                       historico=GENERICA + HIST_RENDA + [_lead("sim"), _ia("Quanto recebe por mês?")])
    assert any("equipe" in t for t in textos) and not any("?" in t for t in textos), textos
    assert evento is None or evento in _tipos(saida)
    assert saida.contexto["catalogo"]["notificacao"] == "analise_humana"


async def test_resposta_vazia_com_pergunta_faltando_segue_o_roteiro():
    saida, textos, _, _ = await _turno(["Sim"], "Entendi, Vini.", ANALISE, prod=BPC, historico=GENERICA + HIST_RENDA,
                                       fatos={**RENDA_ACIMA, "renda_total_reais": None})
    assert "?" in textos[-1] and not saida.contexto["catalogo"]["notificacao"]


# ------------------------------------------------------------------------- 20933774: a mesma explicação sete vezes
EXPLICACAO = ("Claro! O BPC é um benefício que garante um salário mínimo por mês para pessoas que não têm condições de "
              "trabalhar por causa da saúde e que têm baixa renda.")


async def test_explicacao_igual_da_lugar_ao_proximo_passo():
    historico = [_ia(EXPLICACAO), _ia(FICOU_CLARO), _lead("Ok"), _ia("Faz sentido pra você?")]
    saida, textos, _, _ = await _turno(["Sim"], EXPLICACAO, prod=BPC, etapa="closer", fatos=FATOS_BPC, historico=historico)
    assert textos == [turno.PERGUNTA_DOS_HONORARIOS] and "resposta_repetida_trocada" in _tipos(saida)


async def test_explicacao_repetida_a_pedido_do_lead_fica():
    historico = [_ia(EXPLICACAO), _lead("Ok"), _ia("Faz sentido pra você?")]
    _, textos, _, _ = await _turno(["É um salário por mês mesmo?"], EXPLICACAO, prod=BPC, etapa="closer", fatos=FATOS_BPC,
                                   historico=historico)
    assert any("salário mínimo por mês" in t for t in textos)


# ------------------------------------------------------------------------- ef42024f: devolveu a pergunta
@pytest.mark.parametrize("falas", [["Como que funciona o benefício", "Eu sou mãe solteira"], ["como funciona"],
                                   ["Como é que funciona isso?"], ["o que é o bpc?"]])
async def test_devolver_a_pergunta_e_nao_ter_entendido(falas):
    _, _, _, pedidos = await _turno(falas, "É um dinheiro que entra todo mês. Qual parte ficou confusa?", prod=BPC,
                                    etapa="closer", fatos=FATOS_BPC, historico=[_ia(EXPLICACAO), _ia(FICOU_CLARO)])
    assert turno.LINHA_NAO_ENTENDEU in pedidos[0]


@pytest.mark.parametrize("fala", ["como funciona o pagamento de vocês?", "qual o valor?", "qual é o prazo?", "Sim",
                                  "como faço pra dar entrada?", "Entendi, mas como funciona o bpc?"])
def test_outra_pergunta_nao_e_falta_de_entendimento(fala):
    assert not turno._nao_entendeu(_e([fala], [_ia(FICOU_CLARO)], "closer", BPC))


def test_como_funciona_fora_da_pergunta_de_entendimento():
    assert not turno._nao_entendeu(_e(["como funciona"], [_ia("Qual é o seu nome?")], "closer", BPC))
