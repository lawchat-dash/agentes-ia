"""Juiz Claude de 18/12 (336 conversas): "dei entrada" do auxílio-doença virando aposentadoria pedida e a confirmação do
motivo de desqualificar trocada por outra pergunta."""
from __future__ import annotations

from app.cerebro import extrator, resposta_curta, turno


def test_dei_entrada_no_auxilio_doenca_nao_e_aposentadoria_pedida():
    # Sousa & Costa d8bc1afb: respondendo ao auxílio-doença, "Dei entrada" gravou aposentadoria_pedida e desqualificou.
    assert "aposentadoria_pedida" in extrator._SEMPRE_NO_ASSUNTO
    hist = [{"autor": "você", "texto": "Você recebeu auxílio-doença na época do acidente?"}]
    novas = ["Não  dei entrada", "Está em análise", "Dei entrada"]
    assert resposta_curta.fora_do_assunto("aposentadoria_pedida", "Dei entrada", hist, novas, extrator.normalizar)
    hist2 = [{"autor": "você", "texto": "Depois do acidente, você já se aposentou?"}]
    assert not resposta_curta.fora_do_assunto("aposentadoria_pedida", "Dei entrada", hist2, ["Dei entrada"],
                                              extrator.normalizar)


def test_confirmacao_do_motivo_nao_vira_outra_pergunta():
    # Coelho 045c91de: "Tenho não" ao documento médico e a IA perguntou da carteira.
    carteira = [{"tipo": "texto", "texto": "Na época do acidente, você trabalhava de carteira assinada?"}]
    assert turno._pergunta_ignora_a_confirmacao(carteira, "documento_medico")
    certo = [{"tipo": "texto", "texto": "Só pra eu não errar: você não tem nenhum laudo ou exame da época?"}]
    assert not turno._pergunta_ignora_a_confirmacao(certo, "documento_medico")
    sem_pergunta = [{"tipo": "texto", "texto": "Entendi."}]
    assert not turno._pergunta_ignora_a_confirmacao(sem_pergunta, "documento_medico")


# ---------------------------------------------------------------- erros médios de 18/12
def _ent(historico, novas, fatos=None):
    return turno.Entrada(escritorio={}, agente={}, etapa="sdr", fatos=fatos or {}, historico=historico, novas=novas)


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def test_robo_que_repete_tres_vezes_desliga_a_ia():
    from app.canal import suspeito

    def conversa(*textos):
        return [{"autor": "lead", "tipo": "texto", "texto": t} for t in textos]
    nubank = "No momento, não é possível realizar seu atendimento por este canal. Para mais informações, acesse o App do Nubank."
    assert suspeito.avaliar(conversa("Olá, Mayara.", nubank, nubank)) is None
    v = suspeito.avaliar(conversa("Olá, Mayara.", nubank, nubank, nubank))
    assert v and v.motivo == "repetidas" and v.contagens["iguais"] == 3
    assert suspeito.parece_robo(nubank)
    for gente in ("João Bosco Ribeiro", "fulano.silva21@gmail.com", "vou ver aqui",
                  "Olá! Tenho interesse e queria mais informações, por favor.",
                  "Quero falar com um especialista em Auxílio Acidente.",
                  "0.8) Olá, gostaria da ajuda de um advogado para saber mais do auxílio-acidente.",
                  "*Atenção:* O tipo da mensagem enviada pelo contato não é suportado."):
        assert suspeito.avaliar(conversa(gente, gente, gente)) is None, gente
    copia = "Vamos confirmar juntos os seus dados para ver se está tudo certinho"
    assert suspeito.avaliar([{"autor": "ia", "tipo": "texto", "texto": copia}] + conversa(copia, copia, copia)) is None


def test_doenca_sem_causa_confirmada_nao_vai_ao_closer():
    causa = _ia("Esse problema começou ou piorou por causa do seu trabalho, como esforço, peso ou repetição?")
    h = [_lead("Olá! Sofri um acidente e queria mais informações"), _lead("Não, a cirurgia não foi acidente de trabalho, não."),
         causa, _lead("Não, não sei. Eu sei que depois que eu passei a dirigir que teve essa dor"),
         _ia("Você já tem advogado cuidando desse pedido?")]
    assert turno._causa_nao_confirmada(_ent(h, ["Não"]))
    assert not turno._causa_nao_confirmada(_ent([causa, _lead("Sim, sou professora")], ["Não"]))
    assert not turno._causa_nao_confirmada(_ent([causa, _lead("Não, caí da escada em casa")], ["Não"]))
    assert not turno._causa_nao_confirmada(_ent([_lead("Não foi acidente de trabalho, foi de moto"), causa,
                                                _lead("Não, foi acidente de moto")], ["Não"]))
    assert not turno._ja_perguntou_a_causa(_ent(h, ["Não"]))
    assert turno._ja_perguntou_a_causa(_ent([_ia(turno.PERGUNTA_DA_CAUSA)], ["Não"]))
    assert turno._PERGUNTOU_A_CAUSA.search(turno.normalizar_texto(turno.PERGUNTA_DA_CAUSA))


def test_audio_que_nao_abriu_refaz_a_pergunta_pendente():
    renda = "quanto você costuma receber por mês com o seu trabalho?"
    e = _ent([_lead("Isso"), _ia("Preciso saber: " + renda), _ia("Oi! Sigo aqui para continuar o seu atendimento.")],
             ["Não foi possível transcrever este áudio"])
    pendente = turno._pendente_do_audio_nao_ouvido(e)
    assert renda in pendente
    assert turno._pula_a_pendente([{"tipo": "texto", "texto": "Você já tem advogado cuidando desse pedido do BPC?"}], pendente)
    assert turno._pula_a_pendente([{"tipo": "midia", "url": "x.ogg"}], pendente)
    assert not turno._pula_a_pendente([{"tipo": "texto", "texto": "Quanto você recebe por mês no trabalho?"}], pendente)
    assert turno._pendente_do_audio_nao_ouvido(_ent(e.historico, ["uns 800 reais"])) == ""


def test_espera_e_agradecimento_nao_recebem_cobranca():
    assert turno._sai_e_volta_depois(["No momento não", "Estou ocupado agira"])
    assert turno.horas_da_pausa(["Estou ocupado agora"]) == 4
    h = [_lead("Ou amanhã eu entro em contato com você"), _ia("Tudo bem. Pode me chamar amanhã e seguimos de onde paramos.")]
    assert turno._so_agradeceu_a_espera(_ent(h, ["Ok obrigado"]))
    assert not turno._so_agradeceu_a_espera(_ent(h, ["Ok, pode mandar"]))
    assert not turno._so_agradeceu_a_espera(_ent([_ia("Posso te explicar como funciona?")], ["Ok obrigado"]))


def test_dado_ja_dito_nao_e_perguntado_de_novo():
    assert turno._servidor_e_pergunta_carteira(_ent([_lead("Sou funcionária pública")], ["Sim"]),
                                               ["Na época do acidente, você trabalhava de carteira assinada?"])
    assert turno._PERGUNTOU_DESSE_ADVOGADO.search("voce assinou contrato ou procuracao com esse advogado para o pedido?")
    assert not turno._PERGUNTOU_DESSE_ADVOGADO.search("voce ja tem advogado cuidando desse pedido?")
    assert turno._JA_SABE_COMO_FUNCIONA.search("ja sei como funciona")
    for fala, vale in (("Tavo registrado na carteira", True), ("não tava registrado", False), ("Tava registrado antes", False)):
        saida = turno.Saida()
        saida.fatos_depois = {}
        turno._clt_pelo_sim(_ent([], [fala]), saida)
        assert (saida.fatos_depois.get("vinculo_na_data") == "clt") is vale, fala


def test_follow_up_nao_pergunta_o_que_ja_sabe_nem_insiste():
    from app.followup import agente

    pergunta = ["Vinícius, você já tem advogado cuidando desse pedido?"]
    assert agente.pergunta_o_que_ja_sabe(pergunta, {"tem_advogado_no_caso": "nao"})
    assert not agente.pergunta_o_que_ja_sabe(pergunta, {"tem_advogado_no_caso": "sim"})
    assert not agente.pergunta_o_que_ja_sabe(pergunta, {})
    assert agente.recusa_na_fala("Não, amigo, eu não vou querer não. Obrigado.")
    assert agente.espera_na_fala("Estou ocupado agira") == 4.0
    assert agente.modelo_fala_de_contrato({"texto": "Como não tivemos retorno sobre o contrato, vou liberar a sua vaga"})
    assert not agente.modelo_fala_de_contrato({"texto": "Ainda está com dúvidas sobre o Auxílio Acidente?"})
