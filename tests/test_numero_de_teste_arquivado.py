"""Número de teste não fica preso no lead arquivado da troca de produto (13/12).

O dono ativou a Lorena (Pedido em Análise) em modo teste num número que já tinha tido outros agentes, mandou "Olá" do
número de teste e a IA ficou calada: o número de teste já tinha conversado com os agentes antigos e por isso estava
arquivado ('encerrado' / 'produto_trocado'), e a IA não responde arquivado. Número de teste recomeça do zero num lead
novo, com o agente de agora. Cliente de verdade continua arquivado (decisão do dono, 29/11), e o reparo de etapa não
mexe mais no lead arquivado (antes passava o arquivado para o agente novo a cada mensagem)."""

from app.banco.tipos import MOTIVO_ARQUIVADO
from tests.test_pipeline import CANAL, LEAD, SIMPLES, montar, webhook


async def _conversa_e_arquiva(atendimento, repo, helena):
    """O contato conversa com o agente e depois fica arquivado, como na troca de produto (agente e etapa antigos)."""
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    velho = next(iter(repo.leads.values()))
    velho.estado, velho.motivo_estado, velho.id_agente, velho.id_etapa = "encerrado", MOTIVO_ARQUIVADO, "ag-velho", "e-velha"
    helena.enviadas.clear()
    return velho


async def test_numero_de_teste_arquivado_recomeca_do_zero_com_o_agente_de_agora():
    atendimento, repo, helena = montar(SIMPLES)                     # agente em teste; LEAD é o número de teste
    velho = await _conversa_e_arquiva(atendimento, repo, helena)

    await atendimento.receber(webhook("Olá"))
    await atendimento.aguardar_esperas()

    assert helena.enviadas == ["Oi! Me conta o que aconteceu?"]     # a IA respondeu
    assert len(repo.leads) == 2
    novo = next(l for l in repo.leads.values() if l.id != velho.id)
    assert (novo.estado, novo.id_agente, novo.id_etapa) == ("ativo", "ag-1", "e-sdr")
    assert [m.texto for m in repo.mensagens[novo.id] if m.autor == "lead"] == ["Olá"]   # do zero: sem a conversa antiga
    # O arquivado continua guardado, como estava.
    assert (velho.estado, velho.motivo_estado, velho.id_agente, velho.id_etapa) == (
        "encerrado", MOTIVO_ARQUIVADO, "ag-velho", "e-velha")
    assert [m.texto for m in repo.mensagens[velho.id] if m.autor == "lead"] == ["oi"]

    # A mensagem seguinte cai no lead novo (não abre um terceiro).
    await atendimento.receber(webhook("sofri um acidente"))
    await atendimento.aguardar_esperas()
    assert len(repo.leads) == 2 and len(helena.enviadas) == 2


async def test_cliente_de_verdade_arquivado_continua_arquivado_e_sem_reparo_de_etapa():
    atendimento, repo, helena = montar(SIMPLES, modo="producao", numeros_teste=())
    velho = await _conversa_e_arquiva(atendimento, repo, helena)

    await atendimento.receber(webhook("voltei"))
    await atendimento.aguardar_esperas()

    assert helena.enviadas == [] and len(repo.leads) == 1           # a IA não responde quem começou no produto antigo
    assert repo.mensagens[velho.id][-1].texto == "voltei"           # a mensagem fica gravada para a equipe ver
    assert (velho.estado, velho.motivo_estado, velho.id_agente, velho.id_etapa) == (
        "encerrado", MOTIVO_ARQUIVADO, "ag-velho", "e-velha")       # o reparo de etapa não passa o arquivado para o agente novo


async def test_fala_da_equipe_para_o_numero_de_teste_arquivado_nao_abre_lead_novo():
    atendimento, repo, helena = montar(SIMPLES)
    velho = await _conversa_e_arquiva(atendimento, repo, helena)

    aviso = webhook("⚠️ aviso do sistema", de=CANAL, para=LEAD, direcao="TO_HUB", origem="DEFAULT", evento="MESSAGE_SENT")
    await atendimento.receber(aviso)
    await atendimento.aguardar_esperas()

    assert len(repo.leads) == 1 and velho.motivo_estado == MOTIVO_ARQUIVADO   # só a mensagem do próprio número abre o novo
