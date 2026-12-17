"""Conferência dos leads de 13/12 (noite): aposentado no SDR do Auxílio-Acidente, bloco de vendas depois da
desqualificação, abertura das vantagens repetida e retroativo para quem ainda recebe auxílio-doença."""
from types import SimpleNamespace

from app.cerebro import turno

AA = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})
BPC = SimpleNamespace(config={"catalogo": {"slug": "bpc_loas_geral"}})
DESTINOS = ["closer", "desqualificado"]


def _entrada(etapa="sdr", novas=("ok",), historico=(), fatos=None):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, novas=list(novas), historico=list(historico),
                         fatos=dict(fatos or {}))


def test_aposentado_dito_no_sdr_do_aa_confirma_e_depois_desqualifica():
    """Coelho 5816c49f: "eu já aposentei em 2015" no SDR ficou gravado e o lead seguiu ativo."""
    saida = turno.Saida(fatos_depois={"aposentado": "sim"},
                        fatos_novos=[{"chave": "aposentado", "valor": "sim", "trecho": "eu já aposentei em 2015"}])
    linha = turno._desqualificacao_no_closer(_entrada(), AA, saida, "sdr", DESTINOS)
    assert linha and "Só pra eu não errar" in linha and "aposentado" in linha
    assert saida.fatos_depois[turno.MARCA_DESQ_A_CONFIRMAR] == "aposentado"
    # Turno seguinte, o lead confirmou: a IA desqualifica.
    seguinte = turno.Saida(fatos_depois={"aposentado": "sim"})
    linha2 = turno._desqualificacao_no_closer(_entrada(fatos={turno.MARCA_DESQ_A_CONFIRMAR: "aposentado"}), AA,
                                              seguinte, "sdr", DESTINOS)
    assert linha2 and 'transferir_para = "desqualificado"' in linha2


def test_no_sdr_so_a_aposentadoria_e_so_no_aa():
    advogado = turno.Saida(fatos_depois={"tem_advogado_no_caso": "sim"},
                           fatos_novos=[{"chave": "tem_advogado_no_caso", "valor": "sim", "trecho": "tenho"}])
    # 17/12 (dono): o advogado no caso também é confirmado no SDR do Auxílio-Acidente.
    assert turno._desqualificacao_no_closer(_entrada(), AA, advogado, "sdr", DESTINOS) is not None
    # Motivo antigo nos fatos (sem fato novo): no SDR não há a conferência do "motivo que veio do SDR".
    assert turno._desqualificacao_no_closer(_entrada(), AA, turno.Saida(fatos_depois={"aposentado": "sim"}),
                                            "sdr", DESTINOS) is None
    bpc = turno.Saida(fatos_depois={"recebe_beneficio": "aposentadoria"},
                      fatos_novos=[{"chave": "recebe_beneficio", "valor": "aposentadoria", "trecho": "aposentado"}])
    assert turno._desqualificacao_no_closer(_entrada(), BPC, bpc, "sdr", DESTINOS) is None


def test_desqualificacao_nao_leva_o_bloco_de_vendas():
    """Coelho e17f7065: entrada do encerramento e logo depois "Quero te mostrar..." com as vantagens ✅."""
    papeis = {"desqualificado": {"mensagem_troca": "Analisei com atenção o que você me contou e, neste momento, não "
                                                   "vamos conseguir seguir com esse pedido de Auxílio-Acidente."}}
    mensagens = [{"tipo": "texto", "texto": "Você já é aposentado.\n\nQuero te mostrar, de forma bem simples, o que muda "
                                            "na sua vida quando esse benefício é aprovado."},
                 {"tipo": "texto", "texto": "✅ Renda extra mensal até a aposentadoria.\n\n✅ Você continua trabalhando."},
                 {"tipo": "texto", "texto": "✅ Pode ter retroativo de até 5 anos se recebeu auxílio-doença."},
                 {"tipo": "texto", "texto": "Essas vantagens fariam diferença no seu dia a dia?"}]
    saida = turno.Saida()
    final = turno._com_frase_de_troca(saida, mensagens, "desqualificado", papeis, "closer")
    textos = " ".join(m["texto"] for m in final if m.get("tipo") == "texto")
    assert "Analisei com atenção" in textos and "Você já é aposentado." in textos
    assert "✅" not in textos and "Quero te mostrar" not in textos and "vantagens" not in textos


def test_abertura_das_vantagens_nao_repete_junto_da_lista():
    """Coelho 6d3b2a25: a abertura saiu sozinha num turno e de novo, junto da lista ✅, no seguinte."""
    abertura = "Quero te mostrar, de forma bem simples, o que muda na sua vida quando esse benefício é aprovado."
    entrada = _entrada("closer", historico=[{"autor": "você", "texto": abertura}])
    saida = turno.Saida()
    final = turno._sem_frase_repetida(entrada, saida, [
        {"tipo": "texto", "texto": abertura + "\n✅ Renda extra mensal até a aposentadoria.\n✅ Você continua trabalhando."},
        {"tipo": "texto", "texto": "Essas vantagens fariam diferença no seu dia a dia?"}])
    assert final[0]["texto"].startswith("✅ Renda extra") and "Quero te mostrar" not in final[0]["texto"]
    assert final[1]["texto"].startswith("Essas vantagens")
    # Resumo de dados ("Nome: ...") continua intacto.
    resumo = "Confira seus dados:\nNome: Ana Souza\nCPF: 000.000.000-00"
    assert turno._sem_frase_repetida(_entrada("contratos", historico=[{"autor": "você", "texto": resumo}]),
                                     turno.Saida(), [{"tipo": "texto", "texto": resumo},
                                                     {"tipo": "texto", "texto": "Está tudo certo?"}])[0]["texto"] == resumo


def test_quem_ainda_recebe_auxilio_doenca_nao_ouve_retroativo():
    """Coelho 6d3b2a25: "Recebo auxílio por incapacidade sem tempo pra terminar" e o Closer prometeu retroativo."""
    entrada = _entrada("closer", novas=["Sim"], historico=[
        {"autor": "lead", "texto": "Recebo auxílio por incapacidade sem tempo pra terminar"}])
    saida = turno.Saida(fatos_depois={"auxilio_doenca": "sim"})
    assert turno._ainda_recebe_auxilio_doenca(entrada, AA, saida)
    assert saida.fatos_depois[turno.MARCA_AINDA_RECEBE_AD] == "sim"
    final = turno._sem_retroativo(saida, [
        {"tipo": "texto", "texto": "✅ Renda extra mensal até a aposentadoria.\n✅ Você continua trabalhando normalmente."},
        {"tipo": "texto", "texto": "✅ Pode ter retroativo de até 5 anos se recebeu auxílio-doença."},
        {"tipo": "texto", "texto": "Essas vantagens fariam diferença no seu dia a dia?"}])
    textos = [m["texto"] for m in final]
    assert len(textos) == 2 and not any("retroativo" in t for t in textos)
    assert any(e["tipo"] == "retroativo_tirado" for e in saida.eventos)


def test_ainda_recebe_so_com_fala_de_quem_recebe_hoje():
    for fala in ("Sim,eu recebo todo mês o auxílio por incapacidade", "ainda estou encostado pelo INSS",
                 "to recebendo o b31 ainda", "hoje ainda recebo do INSS"):
        assert turno._ainda_recebe_auxilio_doenca(_entrada(novas=[fala]), AA, turno.Saida()), fala
    for fala in ("recebi auxílio-doença por 2 anos", "não recebo mais o auxílio-doença", "ainda recebo o auxílio acidente",
                 "fiquei encostado 6 meses", "já cortaram o auxílio por incapacidade que eu recebia"):
        assert not turno._ainda_recebe_auxilio_doenca(_entrada(novas=[fala]), AA, turno.Saida()), fala
    assert not turno._ainda_recebe_auxilio_doenca(_entrada(novas=["recebo auxílio-doença"]), BPC, turno.Saida())
