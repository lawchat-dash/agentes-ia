"""Erros graves de 15 a 19/12, frente A: quando a IA sai, pausa ou volta. Falas reais no mínimo, sem dados pessoais; cada
caso tem também a fala parecida que não pode ser pega."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import catalogo, extrator, produto as produtos, sinais, turno
from app.followup import agente, regras
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import conteudos, entrada, extrai, produto, resposta, textos, tipos, turno_com
from tests.test_notas_ponte import _lead as _lead_do_repo, _manda
from tests.test_pipeline import montar, webhook
from tests.test_turno import extrai as extrai_turno, fala as fala_turno

AA = produto("auxilio-acidente-v2")
IDOSO = produto("bpc-loas-idoso-v2")
BRT = timezone(timedelta(hours=-3))
SEXTA = datetime(2026, 12, 18, 14, 0, tzinfo=BRT)
SABADO = datetime(2026, 12, 19, 9, 32, tzinfo=BRT)
ENGANO = turno.MENSAGENS_FIXAS["engano"]
SOSSEGO = "Por favor não me incômoda no meu final de semana"


def _l(t, quando=None):
    return {"autor": "lead", "texto": t, **({"quando": quando} if quando else {})}


def _ia(t, quando=None):
    return {"autor": "ia", "texto": t, **({"quando": quando} if quando else {})}


def _casa(*ts):
    return [{"autor": "você", "texto": t} for t in ts]


# ------------------------------------------------------------------ 1dd4dcea: disse que foi engano e trouxe uma dúvida
DUVIDA = "Eu estava vendo quantos anos faltam pra mim se aposentar"


async def test_engano_com_duvida_no_mesmo_lote_nao_encerra():
    modelo, saida = await turno_com(["Desculpe foi um engano", DUVIDA], prod=AA, extracao=extrai(intencoes={"engano": True}))
    assert saida.estado_lead != "encerrado" and "voltou_do_engano" in tipos(saida)
    assert turno.ORIENTACAO_VOLTOU_DO_ENGANO in conteudos(modelo)[0]


@pytest.mark.parametrize("depois", [(), ("Desculpa",), ("era pra minha irmã", "boa noite"), ("👍",), ("não quero nada",)])
async def test_engano_sem_assunto_segue_encerrando(depois):
    _, saida = await turno_com(["foi um engano", *depois], prod=AA, extracao=extrai(intencoes={"engano": True}))
    assert (saida.estado_lead, textos(saida)) == ("encerrado", [ENGANO])


async def test_engano_em_outra_mensagem_volta_uma_vez_so():
    atendimento, repo, helena = montar({"extrator": extrai_turno(engano=True), "etapa": fala_turno("Oi! Me conta mais?")})
    await _manda(atendimento, "Desculpe foi um engano")
    assert _lead_do_repo(repo).estado == "encerrado" and len(helena.enviadas) == 1
    await _manda(atendimento, "De nada")
    assert _lead_do_repo(repo).estado == "encerrado" and len(helena.enviadas) == 1
    await _manda(atendimento, DUVIDA)
    assert _lead_do_repo(repo).estado == "ativo" and len(helena.enviadas) == 2
    await _manda(atendimento, "foi engano mesmo", "e quanto tempo falta?")
    assert _lead_do_repo(repo).estado == "encerrado" and len(helena.enviadas) == 3      # a 2ª vez não volta


async def test_quem_pediu_para_parar_nao_volta_sozinho():
    atendimento, repo, helena = montar({"extrator": extrai_turno(pediu_para_parar=True), "etapa": fala_turno("Oi?")})
    await _manda(atendimento, "não quero mais mensagem", DUVIDA)
    assert _lead_do_repo(repo).estado == "encerrado" and len(helena.enviadas) == 1


# ------------------------------------------------------------------ bfa6871b: mandou o contato do marido acidentado
@pytest.mark.parametrize("cartao", ["[O lead enviou um contato.]", "[O lead enviou um contato: Fulano, 5500000000000]"])
async def test_cartao_de_contato_orienta_a_ia(cartao):
    modelo, saida = await turno_com(["Pode chamar meu esposo foi com ele", cartao], prod=AA)
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_CONTATO in conteudo and "contato_da_titular" in tipos(saida)
    assert "mandar um oi neste WhatsApp" in conteudo and "me passa o número dele" not in conteudo


async def test_sem_cartao_nao_vem_a_linha_do_contato():
    modelo, _ = await turno_com(["vou entrar em contato com ele"], prod=AA)
    assert turno.LINHA_CONTATO not in conteudos(modelo)[0]


@pytest.mark.parametrize("fala, por_outro", [
    ("Pode chamar meu esposo foi com ele", True), ("não foi comigo, foi meu marido", True),
    ("quem sofreu o acidente foi meu marido", True), ("aconteceu com meu marido", True), ("é pro meu esposo", True),
    ("Moro com meu esposo", False), ("vou falar com meu marido", False), ("sofri um acidente com meu marido", False),
    ("quem me ajudou foi meu marido", False)])
def test_quem_fala_pelo_acidentado(fala, por_outro):
    assert bool(turno._FALA_POR_OUTRO.search(turno.normalizar_texto(fala))) is por_outro


# ------------------------------------------------------------------ f87f2d0b: sem óculos, só responde por áudio
async def _pede_audio(fala):
    prod = produto("auxilio-acidente-v2", conhecimento={"objecoes": []})
    modelo = ModeloFalso({"extrator": extrai(sinais_=["quer_audio"]), "etapa": resposta("Claro! Em que ano foi o acidente?")})
    return await turno.processar(modelo, entrada([fala], prod=prod, conhecimento={"_tem_audio_de_pedido": True}))


@pytest.mark.parametrize("fala", ["eu estou sem óculos, manda áudio", "Se você não mandar mensagem de áudio eu não vou aqui não",
                                  "só respondo por áudio"])
async def test_so_por_audio_passa_para_a_equipe(fala):
    saida = await _pede_audio(fala)
    assert saida.estado_lead == "pausado" and saida.sinais[0] == "nao_sabe_ler" and saida.mensagens == []


@pytest.mark.parametrize("fala", ["manda um áudio pra eu ouvir sua voz", "prefiro áudio"])
async def test_quem_so_prefere_audio_segue_com_a_ia(fala):
    assert (await _pede_audio(fala)).estado_lead is None


# ------------------------------------------------------------------ 1736b722 (15:12): o dia combinado não se perde
def _combinado(*depois):
    h = [_ia("Posso seguir de onde a gente parou?", SEXTA), _l("Só vou te responder segunda feira", SEXTA),
         _ia("Combinado. Na segunda, você me chama por aqui?", SEXTA)]
    for i, t in enumerate(depois):
        h.append(_l(t, SEXTA + timedelta(minutes=5 + i)))
    return h + [_ia("Quando estiver pronto, é só me chamar por aqui.", SEXTA + timedelta(minutes=12))]


def _ate(historico, dita_em):
    espera = agente.esperar_ate(historico, dita_em, dita_em + timedelta(hours=1))
    return espera[0] if espera else None


def test_conversa_miuda_nao_apaga_a_segunda_feira():
    ate = _ate(_combinado("Vamos ver", "O q acontece", "Acho que te falei tudo"), SEXTA + timedelta(minutes=8))
    assert (ate.day, ate.hour) == (21, 9)


def test_quem_voltou_a_querer_seguir_ou_nao_pediu_dia_fica_como_antes():
    ate = _ate(_combinado("Vamos ver", "Vamos lá, quero seguir", "Vou procurar aqui"), SEXTA + timedelta(minutes=8))
    assert ate is None or ate.day == 19
    sem_dia = [_l("acho que te falei tudo", SEXTA), _ia("Quando estiver pronto, é só me chamar por aqui.", SEXTA)]
    assert _ate(sem_dia, SEXTA).day == 19


# ------------------------------------------------------------------ 1736b722 (16:31): joinha ao combinado
FICO = _casa("Não vou insistir. Quando quiser, é só me chamar por aqui.")


@pytest.mark.parametrize("joinha", ["👍🏿", "👍", "👌🏽"])
async def test_joinha_ao_combinado_nao_puxa_pergunta(joinha):
    assert turno._linha_ok_ao_combinado(entrada([joinha], "closer", AA, historico=FICO))
    modelo, saida = await turno_com([joinha], "Combinado, Fernando.", etapa="closer", prod=AA, historico=FICO)
    assert turno.LINHA_OK_AO_COMBINADO in conteudos(modelo)[0]
    assert not any("?" in t for t in textos(saida)) and "trava_sem_pergunta_no_fim" not in tipos(saida)


@pytest.mark.parametrize("fala, historico", [("???", FICO), ("🖕🏿", FICO), ("👍 quanto custa?", FICO),
                                             ("👍", _casa("Posso começar a sua ficha?"))])
def test_joinha_a_pergunta_e_outros_simbolos_nao_sao_ciencia(fala, historico):
    assert not turno._linha_ok_ao_combinado(entrada([fala], "closer", AA, historico=historico))


# ------------------------------------------------------------------ 6e958e08: só aceita presencial
async def test_presencial_trata_so_disso_na_resposta():
    ia = "Entendo. O escritório fica na Rua Teste, 10. Você topa seguir por aqui?"
    modelo, saida = await turno_com(["Eu quero falar pessoalmente", "Sem ver vocês sem condição"], ia, etapa="closer", prod=AA,
                                    extracao=extrai(sinais_=["atendimento_presencial"]))
    conteudo = conteudos(modelo)[0]
    assert "não mande áudio nem explicação da próxima etapa" in conteudo and "somos reais e siga a etapa" not in conteudo
    assert textos(saida)[-1].endswith("Você topa seguir por aqui?") and saida.estado_lead is None


async def test_quem_so_pergunta_o_endereco_segue_a_etapa():
    modelo, _ = await turno_com(["onde fica o escritório?"], prod=AA)
    assert "não mande áudio nem explicação da próxima etapa" not in conteudos(modelo)[0]


# ------------------------------------------------------------------ 38415007: a irmã falecida recebia BPC
def _situacoes(*falas, prod=IDOSO):
    return "\n".join(turno._linhas_de_situacao(entrada(falas, prod=prod), prod, "sdr"))


def test_parente_falecido_que_recebia_nao_e_o_caso():
    linhas = _situacoes("Faz quatro meses que ela faleceu, aí, no outro dia já tinham cancelado o benefício")
    assert "Parente falecido que recebia benefício é só histórico" in linhas and "próprio beneficiário" not in linhas
    assert catalogo.REGRAS_DE_SITUACAO["recusa_e_adiamento"] not in linhas
    assert "BPC de parente, vivo ou falecido, cortado ou cancelado: não preencha" in str(catalogo.GUIA_DA_QUALIFICACAO["pedido_bpc"])


@pytest.mark.parametrize("fala", ["prefiro outro dia", "falamos outro dia"])
def test_outro_dia_continua_adiamento(fala):
    assert catalogo.REGRAS_DE_SITUACAO["recusa_e_adiamento"] in _situacoes(fala)


def test_morte_de_quem_receberia_continua_indo_para_a_equipe():
    assert "a pessoa para quem este pedido seria feito, marque notificacao analise_humana" in _situacoes("meu filho faleceu")


# ------------------------------------------------------------------ 6d9055fb: sossego no fim de semana
@pytest.mark.parametrize("fala, agora, dia", [
    (SOSSEGO, SEXTA, 21), (SOSSEGO, SABADO, 21), (SOSSEGO, SABADO + timedelta(days=1), 21),
    ("não me chama hoje", SEXTA, 19), ("hoje não me liga, me chama na quarta", SABADO, 23),
    ("não me manda mensagem no domingo por favor", SEXTA, 21)])
def test_sossego_por_um_periodo_tem_dia_de_volta(fala, agora, dia):
    assert not regras.pediu_para_parar(fala) and not agente.recusa_na_fala(fala)
    ate = agente.esperar_ate([_ia("Tudo bem?"), _l(fala)], agora, agora)[0]
    assert (ate.day, ate.hour) == (dia, 9)


@pytest.mark.parametrize("fala", ["não me incomode mais, nem no fim de semana", "não quero mais mensagem no fim de semana",
                                  "não me incomode", "nunca mais me chame, nem hoje"])
def test_pedido_de_vez_continua_parando(fala):
    assert regras.periodo_de_sossego(fala) is None and agente.quando_pediu([fala], SABADO) is None
    assert regras.pediu_para_parar(fala) or "nunca" in fala


@pytest.mark.parametrize("fala", ["não consegui mandar hoje", "eles não me mandaram o papel hoje", "não trabalho no fim de semana",
                                  "o patrão não me manda embora hoje"])
def test_relato_com_o_dia_nao_e_sossego(fala):
    assert regras.periodo_de_sossego(fala) is None


async def test_sossego_no_turno_combina_a_segunda_e_nao_encerra():
    modelo = ModeloFalso({"extrator": extrai(intencoes={"pediu_para_parar": True}),
                          "etapa": resposta("Combinado! Te chamo na segunda-feira.")})
    e = entrada([SOSSEGO], "closer", AA)
    e.agora = SABADO
    saida = await turno.processar(modelo, e)
    assert saida.estado_lead is None and textos(saida) == ["Combinado! Te chamo na segunda-feira."]
    assert "você volta a chamar na segunda-feira" in conteudos(modelo)[0]
    assert saida.contexto["pausa_temporaria"]["horas"] == 47


async def test_sossego_com_pedido_de_vez_no_lote_encerra():
    _, saida = await turno_com([SOSSEGO, "não quero mais"], prod=AA, extracao=extrai(intencoes={"pediu_para_parar": True}))
    assert saida.estado_lead == "encerrado"


def test_descricoes_do_extrator():
    d = produtos.DESCRICAO_INTENCOES_BASE
    assert "final de semana" in d["pediu_para_parar"] and "dificuldade_assinatura" in d["pediu_para_parar"]
    assert "fim de semana" in d["pausa_temporaria"] and "sossego só por um período" in extrator.GUIA_AUXILIO_ACIDENTE


# ------------------------------------------------------------------ 1ee76d20: acidente de criança, com sequela
async def _crianca(fatos=None, historico=None, etapa="sdr", novas=("sofri o acidente quando eu era bebê",)):
    passagem = {**resposta("Como você ainda não trabalhava na época, não consigo seguir com o Auxílio-Acidente."),
                "transferir_para": "desqualificado" if etapa == "sdr" else ""}
    modelo = ModeloFalso({"extrator": extrai(), "etapa": passagem})
    saida = await turno.processar(modelo, entrada(list(novas), etapa, AA, fatos=fatos, historico=historico))
    return modelo, saida


async def test_crianca_com_sequela_avisa_a_equipe():
    _, saida = await _crianca({"sequela": "sim"})
    assert saida.etapa_depois == "desqualificado" and "outro_beneficio" in saida.sinais
    assert textos(saida)[-1] == turno.FRASE_OUTRO_CAMINHO_NEUTRA and "outro_caminho_pela_saude" in tipos(saida)


async def test_crianca_sem_sequela_nao_avisa():
    _, saida = await _crianca({"sequela": "nao"})
    assert "outro_beneficio" not in saida.sinais and turno.FRASE_OUTRO_CAMINHO_NEUTRA not in textos(saida)


async def test_depois_do_aviso_a_pergunta_de_outro_beneficio_nao_avisa_de_novo():
    fatos = {"sequela": "sim", turno.MARCA_ACIDENTE_CRIANCA: True, turno.MARCA_OUTRO_CAMINHO: True}
    modelo = ModeloFalso({"extrator": extrai(sinais_=["outro_beneficio"]),
                          "etapa": resposta("Entendo. Deixei registrado o seu caso para a equipe ver.")})
    saida = await turno.processar(modelo, entrada(["queria saber se tenho direito a algum benefício"], "desqualificado", AA,
                                                  fatos=fatos))
    assert "sinal_outro_beneficio" not in tipos(saida) and turno.LINHA_OUTRO_BENEFICIO_AVISADO in conteudos(modelo)[0]
    assert textos(saida) == ["Entendo. Deixei registrado o seu caso para a equipe ver."]


# ------------------------------------------------------------------ 5e2b2e30: a IA sai e o lead não fica sabendo
async def _analise(*ia, novas=("14.02.2025", "Falecimento", "Dela")):
    _, saida = await turno_com(list(novas), resposta(*ia, notificacao="analise_humana"), prod=AA,
                               historico=_casa("Em que mês e ano sua mãe faleceu?"))
    assert saida.motivo_estado == "sinal:analise_humana"
    return textos(saida)


async def test_analise_humana_diz_que_a_equipe_continua():
    passagem = "Vou passar para uma pessoa da equipe continuar com você por aqui, tá bom?"
    assert await _analise("Sinto muito pela sua perda. Fica à vontade: quando quiser seguir, é só me chamar aqui.") == [
        "Sinto muito pela sua perda.", passagem]
    assert await _analise("Entendi, Gilmar.") == ["Entendi, Gilmar.", passagem]


async def test_analise_humana_que_ja_fala_da_equipe_fica_igual():
    frase = "Sinto muito. A equipe continua o atendimento com você por aqui."
    assert await _analise(frase) == [frase]


async def test_analise_humana_na_crise_nao_muda():
    e = entrada(["quero me matar"], prod=AA)
    saida = turno.Saida()
    saida.mensagens = [{"tipo": "texto", "texto": "Fica à vontade, quando quiser seguir é só me chamar."}]
    assert turno._com_a_passagem_para_a_equipe(e, saida) == saida.mensagens


def test_morte_perguntada_pela_ia_e_resposta():
    assert "A morte que você mesmo perguntou (data do falecimento) é resposta" in catalogo.REGRAS_DE_SITUACAO["luto"]


# ------------------------------------------------------------------ c51f6233: outro benefício já no Desqualificado
async def test_outro_beneficio_no_desqualificado_chama_a_equipe():
    _, saida = await turno_com(["Não estou focado em auxilio acidente e sim pedir a conversão para B92"], etapa="desqualificado",
                               prod=AA, fatos={"aposentado": "sim"}, extracao=extrai(sinais_=["outro_beneficio"]))
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "sinal:outro_beneficio")
    assert any("equipe" in t for t in textos(saida))
    assert "conversão de outro benefício que já recebe" in sinais.DESCRICAO_DOS_SINAIS["outro_beneficio"]


async def test_os_outros_sinais_continuam_fora_do_desqualificado():
    assert AA.sinais_do_papel("desqualificado") == ("outro_beneficio",)
    _, saida = await turno_com(["obrigado"], "Eu que agradeço.", etapa="desqualificado", prod=AA,
                               fatos={"aposentado": "sim"}, extracao=extrai(sinais_=["muitas_objecoes"]))
    assert saida.motivo_estado == "desqualificado:fim" and saida.sinais == []


# ------------------------------------------------------------------ 6850392e: desistiu porque não conseguiu assinar
LINK = _casa("Toque no link abaixo e siga o passo a passo. Conseguiu abrir o link certinho?")
DESISTE = ["É muito difícil. Não consigo fazer pode deixar", "Cancela o pedido"]


async def _assinatura(novas, sinais_=("dificuldade_assinatura",), fatos=None):
    ext = extrai(sinais_=sinais_, intencoes={"pediu_para_parar": True})
    return await turno_com(novas, "Calma, eu te ajudo. Você conseguiu abrir o link?", etapa="assinatura", prod=AA, extracao=ext,
                           historico=LINK, fatos=fatos)


async def test_desistencia_por_dificuldade_recebe_ajuda_uma_vez():
    modelo, saida = await _assinatura(DESISTE)
    assert saida.estado_lead is None and "sinal_dificuldade_assinatura" in tipos(saida)
    assert saida.fatos_depois[turno.MARCA_AJUDA_NA_ASSINATURA] is True and not saida.intencoes["pediu_para_parar"]
    assert "ofereça ajuda uma vez" in conteudos(modelo)[0]
    _, segunda = await _assinatura(DESISTE, fatos={turno.MARCA_AJUDA_NA_ASSINATURA: True})
    assert segunda.estado_lead == "encerrado"


@pytest.mark.parametrize("novas, sinais_", [
    (["não consigo, para de me mandar mensagem"], ("dificuldade_assinatura",)), (["Cancela o pedido"], ())])
async def test_parar_de_verdade_na_assinatura_encerra(novas, sinais_):
    _, saida = await _assinatura(novas, sinais_)
    assert (saida.estado_lead, saida.motivo_estado) == ("encerrado", "pediu_para_parar")


async def test_dificuldade_recusada_pelo_auditor_encerra(monkeypatch):
    async def nenhum(*_a, **_k):
        return [], ""
    monkeypatch.setattr(turno, "_auditar_sinais", nenhum)
    _, saida = await _assinatura(DESISTE)
    assert (saida.estado_lead, saida.motivo_estado) == ("encerrado", "pediu_para_parar")


# ------------------------------------------------------------------ o áudio de quem disse engano precisa ser lido
async def test_audio_depois_do_engano_e_lido(monkeypatch):
    atendimento, repo, _ = montar({"extrator": extrai_turno(engano=True), "etapa": fala_turno("Oi?")})
    await _manda(atendimento, "foi engano")
    lidos = []
    monkeypatch.setattr(atendimento, "_precisa_ler_midia", lambda *_a, **_k: True)
    monkeypatch.setattr(atendimento, "_ler_em_segundo_plano", lambda *a, **_k: lidos.append(a))
    await atendimento.receber(webhook(None, tipo="AUDIO"))
    assert len(lidos) == 1
    _lead_do_repo(repo).motivo_estado = "pediu_para_parar"
    await atendimento.receber(webhook(None, tipo="AUDIO"))
    assert len(lidos) == 1
