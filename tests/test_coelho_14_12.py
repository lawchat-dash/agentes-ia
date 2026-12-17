"""Pedidos da Coelho (14/12, pelo dono): sem nenhum documento médico da época do acidente desqualifica (só com a opção
do agente ligada); "já recebe auxílio-acidente" dito no SDR é confirmado e desqualificado ainda no SDR; o Desqualificado
não devolve ao SDR quem não corrigiu nada do motivo (o follow-up do SDR voltava a cobrar o lead desqualificado)."""
from __future__ import annotations

from types import SimpleNamespace

from app.cerebro import catalogo, turno
from app.modelo import ModeloFalso
from tests.test_familias_catalogo import FRASES, conteudos, entrada, extrai, produto, resposta

AA = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})
AA_COELHO = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}, "desqualifica_sem_documento_medico": True})
DESTINOS = ["closer", "desqualificado"]


def _sdr(fato, valor, trecho, prod):
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=[trecho], historico=[], fatos={})
    s = turno.Saida(fatos_depois={fato: valor}, fatos_novos=[{"chave": fato, "valor": valor, "trecho": trecho}])
    return turno._desqualificacao_no_closer(e, prod, s, "sdr", DESTINOS)


def test_sem_documento_medico_so_desqualifica_com_a_opcao():
    assert not catalogo.motivo_vale(AA.config, "documento_medico", "nao", {})
    assert catalogo.motivo_vale(AA_COELHO.config, "documento_medico", "nao", {})
    assert not catalogo.motivo_vale(AA_COELHO.config, "documento_medico", "nao_sabe", {})
    assert _sdr("documento_medico", "nao", "Não", AA) is None
    linha = _sdr("documento_medico", "nao", "O documento eu não tenho", AA_COELHO)
    assert linha and "nenhum documento médico da época" in linha and "Só pra eu não errar" in linha
    assert "documento_medico" in catalogo.FATOS_DA_FAMILIA["auxilio_acidente"]


def test_ja_recebe_auxilio_acidente_desqualifica_direto():
    """Dono, 14/12 (geral): quem diz que já recebe o auxílio-acidente desqualifica, nem revisão nem recálculo."""
    linha = _sdr("ja_recebe_auxilio_acidente", "sim", "eu já recebo um auxílio de acidente", AA)
    assert linha and 'transferir_para = "desqualificado"' in linha and "recálculo" in linha
    # Chamado por outro nome (pecúlio): confirma uma vez antes.
    linha = _sdr("ja_recebe_auxilio_acidente", "sim", "recebo um pecúlio todo mês", AA)
    assert linha and "Só pra eu não errar" in linha
    assert "nem para revisão ou recálculo" in catalogo.REGRA_AUXILIO_ACIDENTE


async def test_desqualificado_nao_volta_ao_sdr_sem_corrigir_o_motivo():
    prod = produto()
    fatos = {"vinculo_na_data": "empregado_sem_registro", "ja_foi_clt": "nao", "auxilio_doenca": "sim"}
    historico = [{"autor": "você", "texto": FRASES["desqualificado"] + " Alguma dessas informações mudou?"}]
    modelo = ModeloFalso({"extrator": extrai(("auxilio_doenca", "nao", "Não ele não recebeu auxílio doença")),
                          "etapa": resposta("Entendi. Vamos seguir com a sua qualificação.", transferir="sdr")})
    saida = await turno.processar(modelo, entrada(["Não ele não recebeu auxílio doença"], etapa="desqualificado",
                                                  prod=prod, fatos=fatos, historico=historico))
    assert saida.etapa_depois in ("desqualificado", None, "")
    assert any(e["tipo"] == "volta_ao_sdr_recusada" for e in saida.eventos)
    # Corrigiu o vínculo: a volta vale.
    modelo = ModeloFalso({"extrator": extrai(("vinculo_na_data", "clt", "na verdade eu era registrado")),
                          "etapa": resposta("Entendi, então você era registrado.", transferir="sdr")})
    saida = await turno.processar(modelo, entrada(["na verdade eu era registrado"], etapa="desqualificado",
                                                  prod=prod, fatos=fatos, historico=historico))
    assert not any(e["tipo"] == "volta_ao_sdr_recusada" for e in saida.eventos)
    assert saida.etapa_depois == "sdr"


def test_link_de_avaliacao_do_google_nao_vira_midia_do_roteiro():
    """330b1434: "Segue o link para avaliação" + g.co/kgs/... virou vídeo do roteiro (midia_quebrada)."""
    sistema = """## Avaliação
**Mensagem 1** — enviar exatamente o link, sozinho:

https://g.co/kgs/AbCdEf1

**Mensagem 2** — enviar:

> Gostaria muito de saber a sua opinião sobre a qualidade do atendimento.
"""
    saida = turno.Saida()
    msgs = [{"tipo": "texto", "texto": "Gostaria muito de saber a sua opinião sobre a qualidade do atendimento."}]
    assert turno._com_midia_do_par(saida, msgs, sistema, set(), "desqualificado") == msgs


def test_morte_de_outra_pessoa_no_acidente_nao_encerra():
    assert "falece" in "ficou no hospital 20 dias até falece" and any(
        chave == "luto" and padrao.search(turno.normalizar_texto("ficou no hospital 20 dias até falece"))
        for chave, padrao in turno._SITUACOES)
    assert "sem encerrar" in catalogo.REGRAS_DE_SITUACAO["luto"]
    assert "não é pago a ninguém" in catalogo.REGRA_ASSINATURA


def test_nome_na_epoca_do_acidente_vira_a_pergunta_do_nome():
    """7e3b782e: "E qual era o seu nome na época do acidente?"."""
    saida = turno.Saida()
    final = turno._sem_nome_da_epoca(saida, [{"tipo": "texto", "texto": "E qual era o seu nome na época do acidente?"}])
    assert final[0]["texto"] == "Antes de continuar, me diz seu nome?"
    assert any(e["tipo"] == "nome_da_epoca_corrigido" for e in saida.eventos)
    ok = [{"tipo": "texto", "texto": "E qual era a sua profissão na época do acidente?"}]
    assert turno._sem_nome_da_epoca(turno.Saida(), ok) == ok


def test_recorte_que_tira_tudo_sem_reserva_manda_a_resposta_original(monkeypatch):
    """14/12 (5 leads): o recorte tirou a única pergunta, a reserva já tinha sido usada e a resposta saiu vazia."""
    original = [{"tipo": "texto", "texto": "Você já tem advogado cuidando desse pedido do BPC?"}]
    tentativa = turno._Tentativa(resposta={}, mensagens=original, destino="", erros=[],
                                 guardas=[turno._Guarda("pergunta_de_dado_informado", "x")], contexto={})
    monkeypatch.setattr(turno, "_recortar", lambda *a, **k: ([], ["Você já tem advogado cuidando desse pedido do BPC?"]))
    monkeypatch.setattr(turno, "_pergunta_de_reserva", lambda *a, **k: "")
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=["oi"], historico=[], fatos={})
    saida = turno.Saida()
    final = turno._sem_o_barrado(e, saida, tentativa, [tentativa], "", False, AA, "sdr")
    assert final == original
    assert any(ev.get("origem") == "original" or "original" in str(ev) for ev in saida.eventos)


def _doc(novas, pergunta="Você tem algum documento médico desse acidente, como exame, laudo ou prontuário?", fatos=None):
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=novas, fatos={},
                      historico=[{"autor": "lead", "texto": "Rompi ligamento"}, {"autor": "você", "texto": pergunta}])
    s = turno.Saida(fatos_depois=dict(fatos or {}), fatos_novos=[])
    turno._documento_medico_pela_resposta(e, s)
    return s.fatos_depois.get("documento_medico")


def test_acidente_antigo_sem_documento_desqualifica_em_todo_auxilio():
    """Dono, 17/12 (Coelho, lead real): acidente de quase 30 anos, "Não tenho mais" o documento, e o contrato saiu."""
    assert _doc(["Foi há quase 30 anos", "Não tenho mais N"]) == "nao"
    assert _doc(["Não"]) == "nao"
    assert _doc(["não tenho o laudo"]) == "nao"
    assert _doc(["Não sei, vou procurar"]) is None
    assert _doc(["Tenho sim, o raio-x"]) is None
    assert _doc(["Não"], pergunta="Você estava de carteira assinada?") is None
    assert _doc(["Não"], fatos={"documento_medico": "sim"}) == "sim"
    # Sem a opção do agente: só o acidente antigo (20 anos ou mais) desqualifica.
    assert catalogo.motivo_vale(AA.config, "documento_medico", "nao", {"acidente_ano": 1996})
    assert not catalogo.motivo_vale(AA.config, "documento_medico", "nao", {"acidente_ano": 2020})
    assert not catalogo.motivo_vale(AA.config, "documento_medico", "nao_sabe", {"acidente_ano": 1996})
    assert _sdr_antigo() is not None


def _sdr_antigo():
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=["Não tenho mais"], historico=[], fatos={})
    s = turno.Saida(fatos_depois={"documento_medico": "nao", "acidente_ano": 1996},
                    fatos_novos=[{"chave": "documento_medico", "valor": "nao", "trecho": "Não tenho mais"}])
    return turno._desqualificacao_no_closer(e, AA, s, "sdr", DESTINOS)
