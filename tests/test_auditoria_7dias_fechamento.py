"""Fechamento da auditoria de 13 a 19/12: os defeitos que os revisores provaram na branch antes de subir (20/12). Falas
reais encurtadas ou as dos revisores, sem dados pessoais."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import turno
from app.followup import agente
from app.modelo import ModeloFalso
from tests.test_auditoria_7dias_conjunto import AUXILIO, BPC, FATOS, FATOS_BPC, INSTRUCOES, _ia, _lead
from tests.test_catalogo_weaver import entrada, extrai, resposta

BRT = timezone(timedelta(hours=-3))
CONVITE = "Nós podemos te ajudar no seu caso. Posso te explicar como funciona o Auxílio-Acidente?"


def _sem(*chaves, base=FATOS):
    return {k: v for k, v in base.items() if k not in chaves}


async def _turno(novas, ia, *, etapa="sdr", prod=AUXILIO, fatos=None, historico=(), transferir="", midias=None, extraidos=()):
    novas = [novas] if isinstance(novas, str) else novas
    modelo = ModeloFalso({"extrator": extrai(extraidos), "etapa": [resposta(ia, transferir=transferir)] * 2, "auditor": {"resultado": "nao"}})
    e = entrada(novas, etapa=etapa, prod=prod, fatos=dict(fatos or {}), historico=list(historico))
    e.instrucoes = {etapa: INSTRUCOES[etapa]}
    if midias:
        e.midias_roteiro = midias
        e.instrucoes[etapa] += " " + " ".join(midias.values())
    saida = await turno.processar(modelo, e)
    return saida, [m.get("texto") or m.get("url") for m in saida.mensagens]


# ------------------------------------------------------------------ 1. documento: só a negativa limpa encerra
CONFIRMA = "Só pra eu não errar: " + turno.PERGUNTA_DO_MOTIVO["documento_medico"]
SEM_DOC = {**_sem("tem_advogado_no_caso"), "acidente_ano": 2001, "documento_medico": "nao",
           turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}


@pytest.mark.parametrize("fala", [
    "Não tenho, mas minha mãe deve ter guardado", "não tenho comigo", "Não, só no postinho que fui atendido",
    "Não, mas o INSS tem a perícia", "Não, eles não me deram", "Não tenho foto aqui agora", "Não, o advogado ficou com tudo",
    "Não, perdi tudo na enchente, mas fiquei 10 dias no INSS", "Não, só a CAT"])
async def test_lead_que_diz_onde_esta_o_documento_nao_e_encerrado(fala):
    ia = "Boa! Consegue pedir uma cópia desse documento?"
    saida, textos = await _turno(fala, ia, fatos=SEM_DOC, historico=[_ia("Em que ano foi?"), _lead("2001"), _ia(CONFIRMA)],
                                 extraidos=[("documento_medico", "nao", fala)])
    assert saida.etapa_depois == "sdr" and "confirmou" not in " ".join(textos), textos
    assert not turno._sem_documento_ja_confirmado(entrada(["ok"], historico=[_ia(CONFIRMA), _lead(fala), _ia("Certo.")]))


@pytest.mark.parametrize("fala", ["Não", "Nenhum", "Não, nem um documento", "Não tenho nada", "Tenho não", "Não fui no médico",
                                  "Não tenho mais nenhum documento da época"])
@pytest.mark.usefixtures("exige_documento")
async def test_negativa_limpa_continua_encerrando(fala):
    saida, _ = await _turno(fala, "Entendi. Você trabalhava de carteira assinada?", fatos=SEM_DOC,
                            historico=[_ia("Em que ano foi?"), _lead("2001"), _ia(CONFIRMA)],
                            extraidos=[("documento_medico", "nao", fala)])
    assert saida.etapa_depois == "desqualificado"
    assert turno._sem_documento_ja_confirmado(entrada(["ok"], historico=[_ia(CONFIRMA), _lead(fala), _ia("Certo.")]))


def test_duas_mensagens_uma_com_documento_nao_e_negativa_limpa():
    assert not turno._negativa_limpa_do_documento(["nao", "tenho exame"])


# ------------------------------------------------------------------ 2. "depois" no relato não é adiar
@pytest.mark.parametrize("novas", [
    ["Nao", "So fiquei afastada por 15 dias", "Depois voltei a trabalhar"], ["Sim", "Depois eu fui desligar da empresa"],
    ["Foi depois do almoço"], ["só pago depois?"], ["Eu recebi 13 anos", "Depois cortou", "Na pericia"],
    ["Entendi só pago depois q for aprovado né isso"]])
def test_depois_no_relato_nao_adia(novas):
    assert not turno._nao_cabe_pergunta(entrada(novas, prod=AUXILIO), turno.Saida(fatos_depois={})), novas


@pytest.mark.parametrize("fala", ["Depois eu mando", "te chamo depois", "Só depois", "depois a gente conversa", "depois eu vejo isso",
                                  "Depois das 15:00 horas voltamos a falar", "vou ver depois", "mando amanhã", "Depois você me chama"])
def test_depois_com_promessa_adia(fala):
    assert turno._nao_cabe_pergunta(entrada([fala], prod=AUXILIO), turno.Saida(fatos_depois={})), fala


async def test_relato_com_depois_recebe_a_pergunta_do_roteiro():
    saida, textos = await _turno(["Nao", "So fiquei afastada por 15 dias", "Depois voltei a trabalhar"], "Entendi. Maravilha! " + CONVITE,
                                 fatos=_sem("tem_advogado_no_caso"), transferir="closer",
                                 historico=[_ia("Você recebeu auxílio-doença na época do acidente?")])
    assert "advogado" in textos[-1] and turno.DESPEDIDA_DA_ESPERA not in textos, textos


# ------------------------------------------------------------------ 3. a passagem segurada guarda o acolhimento
@pytest.mark.parametrize("fala, ia, fica", [
    ("Meu filho morreu nesse acidente, estava comigo na moto",
     "Sinto muito pela perda do seu filho, que dor enorme. Posso te explicar como funciona o Auxílio-Acidente?", "perda do seu filho"),
    ("Sim. Vocês atendem em Recife?",
     "Atendemos sim, em todo o Brasil, tudo online por aqui. Posso te explicar como funciona o Auxílio-Acidente?", "Atendemos sim")])
async def test_passagem_segurada_mantem_a_resposta(fala, ia, fica):
    saida, textos = await _turno(fala, ia, fatos=_sem("tem_advogado_no_caso"), transferir="closer",
                                 historico=[_ia("O acidente deixou alguma sequela?")])
    junto = " ".join(textos)
    assert saida.etapa_depois == "sdr" and fica in junto and "advogado" in junto and "explicar" not in junto, textos


# ------------------------------------------------------------------ 4. o benefício vem antes do preço
@pytest.mark.parametrize("ia", ["Perfeito! " + CONVITE.split(". ")[1], CONVITE.split(". ")[1]])     # idêntica: é laço
async def test_convite_aceito_explica_o_beneficio_antes_dos_honorarios(ia):
    saida, textos = await _turno("Sim", ia, etapa="closer", fatos=FATOS, historico=[_ia(CONVITE)])
    assert "honorários" not in " ".join(textos) and turno.TEXTO_EXPLICA_O_BENEFICIO["auxilio_acidente"].split(".")[0] in " ".join(textos), textos


def test_so_quem_ouviu_o_beneficio_ou_perguntou_o_preco_vai_aos_honorarios():
    def passo(novas, historico, prod=AUXILIO):
        e = entrada(novas, etapa="closer", prod=prod, historico=historico)
        return turno._proximo_passo_do_closer(e, turno.Saida(fatos_depois=dict(FATOS)), prod, [])
    assert passo(["Sim"], [_ia(CONVITE)]) == turno.TEXTO_EXPLICA_O_BENEFICIO["auxilio_acidente"]
    assert "salário mínimo" in passo(["Sim"], [_ia("Posso te explicar como funciona o BPC?")], BPC)
    for h in ([_ia(CONVITE), _lead("Sim"), _ia(turno.TEXTO_EXPLICA_O_BENEFICIO["auxilio_acidente"])],
              [_ia(CONVITE), _ia("[mídia enviada: https://x/audio/como-funciona.ogg]")]):
        assert passo(["Sim"], h) == turno.PERGUNTA_DOS_HONORARIOS
    assert passo(["quanto custa"], [_ia(CONVITE)]) == turno.PERGUNTA_DOS_HONORARIOS


async def test_com_audio_no_roteiro_o_audio_explica():
    url = "https://midia.invalid/audio/como-funciona.ogg"
    saida, textos = await _turno("Sim", "Perfeito! " + CONVITE.split(". ")[1], etapa="closer", fatos=FATOS,
                                 historico=[_ia(CONVITE)], midias={"Como funciona": url})
    assert textos[0] == url and textos[-1] == turno.PERGUNTA_ENTENDEU_O_BENEFICIO, textos


# ------------------------------------------------------------------ 5. cidade
@pytest.mark.parametrize("fala", [
    "Fica em quanto?", "E fica em média quanto?", "é de carteira assinada?", "é no cartão?", "É no boleto?", "é em parcelas?",
    "é da coluna?", "Fica em quantos por cento?", "Tirei lá, é de imagem, né?", "E na mesma perna, no caso, né?",
    "E na época lá, o que que acontece?", "É DE GRAÇA?"])
def test_pergunta_de_preco_ou_do_caso_nao_e_de_cidade(fala):
    assert not turno._perguntou_da_cidade(entrada([fala], prod=AUXILIO), "closer"), fala


def test_cidade_com_maiuscula_ou_com_a_casa_falando_de_lugar():
    assert turno._perguntou_da_cidade(entrada(["é de Goiânia?"], prod=AUXILIO), "sdr")
    assert not turno._perguntou_da_cidade(entrada(["é de varginha?"], prod=AUXILIO), "sdr")
    assert turno._perguntou_da_cidade(entrada(["é de varginha?"], prod=AUXILIO, historico=[_ia("Nosso escritório atende online.")]), "sdr")
    assert not turno._perguntou_da_cidade(entrada(["fica em quanto?"], prod=AUXILIO, historico=[_ia("Nosso escritório atende online.")]), "sdr")


# ------------------------------------------------------------------ 6. bairro
PEDE_BAIRRO = "Agora me passa o seu bairro, por favor?"


@pytest.mark.parametrize("fala", [
    "Desculpa a demora", "Cheguei agora do serviço", "Preciso confirmar com minha mulher", "Minha filha responde", "Fechado",
    "Combinado", "Perfeito", "Quanto tempo demora", "Quem é", "Minha esposa vai mandar", "Meu marido sabe", "Fica perto da igreja",
    "o mesmo de cima"])
async def test_fala_qualquer_nao_vira_o_bairro_do_contrato(fala):
    saida, _ = await _turno(fala, "Imagina, sem problema!", etapa="contratos", historico=[_ia(PEDE_BAIRRO)],
                            fatos={**FATOS, "cpf": "529.982.247-25", "estado_civil": "casado", "endereco": "Rua das Flores", "numero_casa": "10"})
    assert not saida.fatos_depois.get("bairro"), fala


@pytest.mark.parametrize("fala, bairro", [("Jd primeiro de maio", "Jd primeiro de maio"), ("Linha 40 da Graciema", "Linha 40 da Graciema"),
                                          ("Nossa Senhora das Graças", "Nossa Senhora das Graças"), ("mato grande", "mato grande"),
                                          ("bairro Santa Rita de Cássia 2", "Santa Rita de Cássia 2"), ("Aí é roça", "Zona rural")])
def test_bairro_de_verdade_e_gravado(fala, bairro):
    e = entrada([fala], etapa="contratos", prod=AUXILIO, historico=[_ia(PEDE_BAIRRO)])
    saida = turno.Saida(fatos_depois={})
    turno._dados_do_contrato_no_lugar(e, saida)
    assert saida.fatos_depois.get("bairro") == bairro


# ------------------------------------------------------------------ 7. sequela
def _sequela(fala):
    saida = turno.Saida(fatos_depois={})
    turno._sequela_pela_fala(entrada(["Sim"], prod=AUXILIO, historico=[_lead(fala)]), saida)
    return saida.fatos_depois.get("sequela")


@pytest.mark.parametrize("fala", [
    "Quem guarda essas coisas é minha esposa, porque eu não mexo com essas coisas não",                              # e18e16ab
    "nao posso trabalhar que tenho que estudar pra receber o benefício",                                             # 6738ec56
    "tô trabalhando, não posso mexer no celular agora", "Não consigo mexer direito no celular", "não consigo pegar o laudo",
    "não consigo corrigir aqui", "não consigo ver o andamento do processo", "não consigo subir a foto",
    "Não consigo fazer nada pelo site do INSS", "não posso fazer nada se o INSS negou", "não posso pegar o documento agora",
    "hoje não posso trabalhar porque chove", "Não consigo trabalhar", "manda os papel e não mexe", "não consigo levantar os documentos"])
def test_dificuldade_que_nao_e_do_corpo_nao_e_sequela(fala):
    assert _sequela(fala) is None, fala


@pytest.mark.parametrize("fala", [
    "não estou aguentando subir a escada", "não posso pegar peso", "sinto muita dor e manco", "amputei o pé", "não consigo andar direito",
    "não consigo mais esticar o braço", "meu dedo não fecha mais", "não consigo mexer o ombro", "não consigo trabalhar como antes",
    "não consigo ficar muito tempo em pé", "até hoje o joelho dói", "não consigo fazer força", "não mexo mais o dedo"])
def test_limitacao_do_corpo_continua_valendo(fala):
    assert _sequela(fala) == "sim", fala


@pytest.mark.parametrize("fala", ["tô trabalhando, não posso mexer no celular agora", "Não consigo mexer direito no celular",
                                  "eu não mexo com essas coisas não", "não consigo pegar o laudo agora"])
async def test_celular_no_trabalho_nao_apaga_a_pergunta_da_sequela(fala):
    saida, textos = await _turno(fala, CONVITE, fatos=_sem("sequela"), transferir="closer",
                                 historico=[_ia("Em que ano foi o acidente?"), _lead("2023, quebrei a perna"), _ia("Entendi.")])
    # 20/12 (dono: a IA manda): a da sequela é conselho; a IA recebe uma vez e a decisão é dela.
    assert not saida.fatos_depois.get("sequela") and saida.etapa_depois == "closer"
    assert turno.PERGUNTAS_ANTES_DO_CLOSER_AA["sequela"] in " ".join(g["orientacao"] for g in saida.reprovacoes[0])


# ------------------------------------------------------------------ 8. a casa se despediu: sem pergunta
@pytest.mark.parametrize("prod, fatos", [(AUXILIO, {"acidente_ano": 2023}), (BPC, _sem("pessoas_na_casa", base=FATOS_BPC))])
@pytest.mark.parametrize("fala, ia", [
    ("Nada não viu deixe pra isso... qualquer coisa eu lhe procuro", "Tudo bem, Heron. Se precisar, pode me chamar por aqui."),   # 52c68985
    ("Não quero ser atendido por zap mas sim por telefone", "Claro! Vou pedir para a nossa equipe te ligar."),                   # 5461f972
    ("Não viu, deixa, qualquer coisa eu te procuro", "Tudo bem, Heron.")])
async def test_despedida_da_casa_nao_ganha_pergunta(prod, fatos, fala, ia):
    _, textos = await _turno(fala, ia, prod=prod, fatos=fatos, historico=[_ia("Você recebeu auxílio-doença na época?")])
    assert not any("?" in t for t in textos), textos


async def test_boa_noite_de_cumprimento_ainda_pede_a_pergunta():
    """20/12 (dono: a IA manda): o conselho vai; a resposta da IA sai sem pergunta colada."""
    saida, textos = await _turno("Foi em 2023", "Boa noite, Joel! Sinto muito pelo acidente.", fatos={"acidente_ano": 2023},
                             historico=[_ia("Em que ano foi?")])
    assert "sem_pergunta_no_fim" in {g["codigo"] for g in saida.reprovacoes[0]}
    assert "?" not in " ".join(textos), textos


# ------------------------------------------------------------------ 9. risco à vida
@pytest.mark.parametrize("fala", ["já tive vontade de entrar na frente do trem várias vezes",                                      # 916014e7
                                  "já entrei na frente do carro várias vezes querendo morrer", "pensei em me jogar na frente de um caminhão"])
async def test_ideacao_com_outras_palavras_recebe_o_cvv_e_nenhuma_pergunta(fala):
    for prod in (AUXILIO, BPC):
        saida, textos = await _turno(fala, "Sinto muito que você esteja passando por isso.", prod=prod, historico=[_ia("Como isso afeta o dia a dia?")])
        assert "188" in " ".join(textos) and not any("?" in t for t in textos), textos
        assert "risco_a_vida" in [e["tipo"] for e in saida.eventos]


def test_frente_do_carro_no_relato_nao_e_risco():
    for fala in ("a moto entrou na frente do carro", "ele entrou na frente do trem", "estava querendo morrer de rir"):
        assert not turno._risco_a_vida([fala]), fala


# ------------------------------------------------------------------ 10. prazos do follow-up
SEG = datetime(2026, 12, 21, 10, 0, tzinfo=BRT)


def _ate(falas, quando=SEG):
    falas = [falas] if isinstance(falas, str) else falas
    h = [_ia("Posso seguir?"), *({"autor": "lead", "texto": f, "quando": quando} for f in falas), _ia("Entendi. Em que ano foi o acidente?")]
    achado = agente.esperar_ate(h, quando, quando + timedelta(hours=1))
    return achado[0] if achado else None


@pytest.mark.parametrize("fala", [
    "o INSS pediu pra esperar 30 dias, quero resolver logo", "o INSS mandou aguardar mais 30 dias e nada", "recebo só dia 5",
    "trabalho de noite, manda que respondo", "Então estou d atestado até dia 14",                                                 # c0b542e4
    "se vim com juros até dia 28, vai dar uns 600 e pouco",                                                                      # 45927b60
    "Estou esperando a perícia médica", "estou aguardando a perícia"])                                                            # 3e55c64f
def test_prazo_do_inss_do_atestado_ou_do_pagamento_nao_adia(fala):
    assert _ate(fala) is None, fala


@pytest.mark.parametrize("fala, dia, hora", [
    ("vou esperar mais uns 10 dias", 31, 10), ("me chama depois do dia 28", 28, 9), ("só dia 30 eu pego os papéis", 30, 9),
    ("vou aguardar a perícia", 28, 10), ("depois da perícia eu te procuro", 28, 10)])
def test_prazo_do_proprio_lead_continua_valendo(fala, dia, hora):
    alvo = _ate(fala)
    assert alvo and (alvo.day, alvo.hour) == (dia, hora), (fala, alvo)


def test_data_dita_vale_mais_que_a_espera_generica():
    sexta = datetime(2026, 12, 18, 15, 0, tzinfo=BRT)
    alvo = _ate(["Agora só em janeiro", "Qualquer coisa eu entro em contato"], sexta)
    assert (alvo.year, alvo.month, alvo.day) == (2027, 1, 5)


@pytest.mark.parametrize("fala, quando, esperado", [
    ("Às 5 horas você pode me ligar. Tá bom?", (18, 14, 59), (18, 17)),                                                          # 9d6c945f
    ("só posso atender a partir de umas 6 horas, me liga", (15, 15, 48), (15, 18)),                                              # 345509dc
    ("te mando as 3 fotos à noite", (18, 15, 0), (18, 19)), ("trabalho 12 horas por dia, te respondo à noite", (20, 14, 0), (20, 19)),
    ("te respondo às 5 da manhã", (18, 15, 0), (19, 5)), ("amanhã às 7 horas eu te ligo", (18, 15, 0), (19, 7)),
    ("te mando às 9 horas", (18, 15, 0), (19, 9))])
def test_hora_dita(fala, quando, esperado):
    alvo = agente.hora_combinada(fala, datetime(2026, 12, *quando, tzinfo=BRT))
    assert alvo and (alvo.day, alvo.hour) == esperado, (fala, alvo)


def test_numero_que_nao_e_hora():
    assert agente.hora_combinada("vou mandar as 2 folhas do laudo", datetime(2026, 12, 18, 15, 0, tzinfo=BRT)) is None


@pytest.mark.parametrize("dito, dia, esperado", [
    ((2026, 12, 18), 5, (2027, 1, 5)), ((2026, 12, 20), 10, (2027, 1, 10)), ((2026, 12, 1), 31, (2026, 12, 31)),
    ((2027, 1, 31), 28, (2027, 2, 28)), ((2027, 1, 31), 30, (2027, 2, 28)), ((2026, 12, 18), 18, (2026, 12, 19))])
def test_dia_do_mes_e_de_calendario(dito, dia, esperado):
    alvo = agente.prazo_combinado(f"só dia {dia} eu mando", datetime(*dito, 11, 0, tzinfo=BRT))
    assert (alvo.year, alvo.month, alvo.day, alvo.hour) == (*esperado, 9)


# ------------------------------------------------------------------ 11. parente citado não é o acidentado
def test_parente_que_sofreu_junto_nao_e_o_acidentado():
    for fala in ("Caí da moto em 2022. Minha mãe sofreu muito comigo", "Meu pai caiu doente e eu cuido dele"):
        assert not turno._fala_do_acidente_de_um_parente(entrada([fala], prod=AUXILIO)), fala
    for fala in ("Minha mãe sofreu um acidente", "meu filho caiu da moto", "meu marido se acidentou"):
        assert turno._fala_do_acidente_de_um_parente(entrada([fala], prod=AUXILIO)), fala
