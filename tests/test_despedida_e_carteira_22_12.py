"""22/12 (dono): a IA não fica em laço de despedida, e carteira assinada dita dos dois jeitos é perguntada antes do Closer."""
import pytest

from app.cerebro import comando, turno as T


def _e(novas, historico=(), fatos=None, etapa="sdr"):
    return T.Entrada(escritorio="e", agente="a", etapa=etapa, novas=list(novas), fatos=dict(fatos or {}),
                     historico=[{"autor": a, "texto": t} for a, t in historico])


DESPEDIDA = [("lead", "Ok, obrigado"), ("você", "Por nada! Fico à disposição por aqui 💛")]


@pytest.mark.parametrize("fala", ["Amém", "Ok obrigada", "🙏", "👍", "Deus abençoe você e sua família", "Boa noite"])
def test_segunda_despedida_nao_tem_resposta(fala):
    e, s = _e([fala], DESPEDIDA), T.Saida()
    assert T._silencio_da_despedida(e, s)
    assert s.situacao == "silencio" and s.mensagens == [] and s.contexto["despedida_ja_dada"]
    assert comando.duro("despedida_ja_dada")


@pytest.mark.parametrize("novas,historico,etapa", [
    (["Ok, e quanto tempo demora?"], DESPEDIDA, "sdr"),                                   # pergunta do lead
    (["Ok, vou mandar o laudo"], DESPEDIDA, "sdr"),                                       # assunto novo
    (["Sim"], DESPEDIDA, "sdr"),
    (["Ok"], [("lead", "Ok"), ("você", "Boa noite! Você tem laudo?")], "sdr"),            # a IA perguntou
    (["Ok"], [("lead", "Ok"), ("você", "Quando puder, me envie o RG")], "sdr"),           # a IA pediu
    (["Obrigado"], [("lead", "Caí da escada"), ("você", "Fico à disposição")], "sdr"),    # 1ª despedida: responde
    (["Ok"], [("lead", "Ok"), ("você", "O benefício é pago todo mês.")], "sdr"),          # a IA não se despediu
    (["Ok"], [*DESPEDIDA, ("equipe", "Boa noite")], "sdr"),                               # a equipe está na conversa
    (["Ok"], DESPEDIDA, "contratos"),
    ([], DESPEDIDA, "sdr"),
])
def test_o_que_segue_com_resposta(novas, historico, etapa):
    assert not T._despedida_ja_dada(_e(novas, historico, etapa=etapa))


# ---- carteira assinada dita dos dois jeitos
PERGUNTA = ("você", "Na época do acidente você estava registrado com carteira assinada (CLT)?")
ADVOGADO = [("você", "Você já possui advogado atuando hoje no pedido?")]


def _contradiz(novas, historico, vinculo="clt"):
    e = _e(novas, historico, {"vinculo_na_data": vinculo})
    return T._carteira_em_contradicao(e, T.Saida(fatos_depois=dict(e.fatos)))


def test_disse_que_nao_e_depois_que_sim():
    h = [PERGUNTA, ("lead", "Nao"), ("lead", "Trabalhava pra empresa, mais sempre carteira assinada"), *ADVOGADO]
    assert _contradiz(["Nao"], h)
    assert not _contradiz(["Nao"], h, "empregado_sem_registro")
    assert not _contradiz(["Sim"], [*h, ("lead", "Nao"), ("você", T.PERGUNTA_REGISTRO_NO_DIA)])      # uma vez só


def test_quem_nao_se_contradisse_ou_esclareceu():
    assert not _contradiz(["Nao"], [PERGUNTA, ("lead", "Sim"), *ADVOGADO])
    assert not _contradiz(["Nao"], [PERGUNTA, ("lead", "Não"), PERGUNTA, ("lead", "Sim, estava"), *ADVOGADO])
    assert not _contradiz(["Nao"], [PERGUNTA, ("lead", "Não"), ("lead", "Quer dizer, no dia do acidente eu estava registrado"), *ADVOGADO])
    assert not _contradiz(["Nao"], [PERGUNTA, ("lead", "Não sei dizer"), ("lead", "era registrado"), *ADVOGADO])
    assert not _contradiz(["Nao"], [("você", "Hoje você trabalha de carteira assinada?"), ("lead", "Não"), PERGUNTA, ("lead", "Sim"), *ADVOGADO])


@pytest.mark.parametrize("fala,sem_vinculo", [("Não", True), ("Sim", False), ("Não lembro", False)])
def test_resposta_a_pergunta_do_dia_decide_o_caminho(fala, sem_vinculo):
    e = _e([fala], [("você", T.PERGUNTA_REGISTRO_NO_DIA)], {"vinculo_na_data": "clt"})
    assert T._sem_vinculo_na_data_pelo_lead(e, T.Saida(fatos_depois=dict(e.fatos))) is sem_vinculo


async def test_silencio_da_despedida_nao_envia_e_remarca_o_followup():
    from tests.test_pipeline import montar, webhook
    from tests.test_turno import extrai, fala

    atendimento, repo, helena = montar({"extrator": extrai(), "etapa": fala("Por nada! Fico à disposição por aqui 💛")})
    marcados = []

    async def agendar(id_lead, saida):
        marcados.append(saida.contexto.get("pausa_temporaria"))

    atendimento._agendar_followup = agendar
    await atendimento.receber(webhook("ok, obrigado"))
    await atendimento.aguardar_esperas()
    enviadas, antes = len(helena.enviadas), len(marcados)
    assert enviadas and antes == 1
    await atendimento.receber(webhook("amém"))
    await atendimento.aguardar_esperas()
    ultimo = list(repo.turnos.values())[-1]
    assert (ultimo["situacao"], ultimo["motivo"]) == ("silencio", "despedida_ja_dada")
    assert len(helena.enviadas) == enviadas and marcados[1:] == [{"horas": 20}]
    assert next(iter(repo.leads.values())).estado == "ativo"
