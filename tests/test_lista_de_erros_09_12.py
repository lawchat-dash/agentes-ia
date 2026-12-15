"""Lista de erros do dono (09/12): fatos descartados que diziam o dado de outro jeito, advogado antes do Closer nos 3 BPC
e notas sem "tire a etiqueta para religar". Dados inventados."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.cerebro import catalogo, turno

AGORA = datetime(2026, 12, 9, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
BPC = catalogo.carregar({"catalogo": {"slug": "bpc-loas-autismo-v2", "portao_de_fatos": False,
                                      "papeis": {"sdr": {"destinos": ["closer", "desqualificado"]}}}})


class _ProdutoBpc:
    config = {"catalogo": {"slug": "bpc-loas-v2"}}


def _entrada():
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=["x"], produto=BPC, agora=AGORA)


def test_nao_moro_com_ninguem_vira_uma_pessoa():
    saida = turno.Saida()
    turno._fatos_pelos_descartados(_entrada(), _ProdutoBpc(), [
        {"chave": "pessoas_na_casa", "valor": 0, "motivo": "valor_nao_aceito", "trecho": "eu não moro com ninguém"}], saida)
    assert saida.fatos_depois["pessoas_na_casa"] == 1


def test_nasci_em_vira_idade():
    saida = turno.Saida()
    turno._fatos_pelos_descartados(_entrada(), _ProdutoBpc(), [
        {"chave": "beneficiario_idade", "valor": 1994, "motivo": "valor_nao_aceito", "trecho": "eu nasci em 1994"}], saida)
    assert saida.fatos_depois["beneficiario_idade"] == 32


def test_nasci_na_beira_dos_18_nao_chuta():
    saida = turno.Saida()
    turno._fatos_pelos_descartados(_entrada(), _ProdutoBpc(), [
        {"chave": "beneficiario_idade", "valor": 2008, "motivo": "valor_nao_aceito", "trecho": "ele nasceu, nasci em 2008"}],
        saida)
    assert "beneficiario_idade" not in saida.fatos_depois


def test_ano_solto_nao_vira_idade():
    saida = turno.Saida()
    turno._fatos_pelos_descartados(_entrada(), _ProdutoBpc(), [
        {"chave": "beneficiario_idade", "valor": 2003, "motivo": "valor_nao_aceito", "trecho": "Em 2003"}], saida)
    assert "beneficiario_idade" not in saida.fatos_depois


def test_advogado_antes_do_closer_nos_bpc():
    fatos = {"recebe_beneficio": "nenhum", "renda_total_reais": 0}
    assert turno._falta_antes_do_closer_bpc(_ProdutoBpc(), fatos) == ["se já tem advogado cuidando deste caso"]
    fatos["tem_advogado_no_caso"] = "nao"
    assert turno._falta_antes_do_closer_bpc(_ProdutoBpc(), fatos) == []


def test_notas_sem_tire_a_etiqueta():
    """Pedido do dono (09/12): nenhuma nota ensina a religar tirando a etiqueta."""
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent / "app"
    for arquivo in ("pipeline.py", "ia_controle.py", "canal/suspeito.py"):
        texto = (raiz / arquivo).read_text(encoding="utf-8")
        linhas = [l for l in texto.splitlines() if "tire a etiqueta" in l and not l.strip().startswith("#")]
        assert not linhas, (arquivo, linhas)


def test_advogado_respondido_na_conversa_libera_o_closer():
    """Elson (14/12): o "Não" ao advogado não foi anotado; a pergunta feita e respondida na conversa vale (sem ela, a
    trava pedia a pergunta, o verificador barrava a repetição e a resposta saía sem passo)."""
    fatos = {"recebe_beneficio": "nenhum", "renda_total_reais": 0}
    entrada = turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=["Pode"], produto=BPC,
                            agora=AGORA, historico=[
                                {"autor": "você", "texto": "Você tem algum advogado cuidando desse pedido do BPC agora?"},
                                {"autor": "lead", "texto": "Não"},
                                {"autor": "você", "texto": "Posso seguir com o próximo passo do seu caso?"}])
    assert turno._falta_antes_do_closer_bpc(_ProdutoBpc(), fatos, entrada) == []
    # Pergunta feita e ainda sem resposta (nem na mensagem nova) segue faltando.
    sem_resposta = turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=[], produto=BPC,
                                 agora=AGORA, historico=[
                                     {"autor": "você", "texto": "Você já tem advogado cuidando desse caso?"}])
    assert turno._falta_antes_do_closer_bpc(_ProdutoBpc(), fatos, sem_resposta) == ["se já tem advogado cuidando deste caso"]
    # Advogado citado sem ser a pergunta do roteiro não conta.
    outra = turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=["ok"], produto=BPC,
                          agora=AGORA, historico=[{"autor": "você", "texto": "Nossos advogados são especialistas. Como posso ajudar?"}])
    assert turno._falta_antes_do_closer_bpc(_ProdutoBpc(), fatos, outra) == ["se já tem advogado cuidando deste caso"]
