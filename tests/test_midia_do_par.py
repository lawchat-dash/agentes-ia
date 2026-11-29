"""Mídia do par "Mensagem 1: link sozinho; Mensagem 2: texto" que a IA esqueceu (teste do dono, 29/11: gestante
desempregada recebeu "Vamos prosseguir com o seu pedido?" sem o áudio da mudança na lei)."""
from app.cerebro import turno
from app.cerebro.turno import Saida

VIDEO = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/mudanca-na-lei-gestante.ogg"
GUIA = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/guia.ogg"
SISTEMA = f"""## Abertura
### A.3 — FLUXO CONTRIBUIÇÃO
(Este vídeo é SÓ do fluxo da gestante. Nunca envie no pós-parto.)

**Mensagem 1** — enviar exatamente o link, sozinho:

{VIDEO}

**Mensagem 2** — enviar:

> Vamos prosseguir com o seu pedido de Salário-Maternidade?

Após a resposta, seguir.

---

## Guia
**Mensagem 1** — enviar exatamente o link, sozinho:

{GUIA}

**Mensagem 2** — enviar:

> Podemos prosseguir com o seu pedido de Salário-Maternidade, ficou com alguma dúvida?
"""


def _saida(situacao="gestante"):
    saida = Saida.__new__(Saida)
    saida.fatos_depois = {"situacao": situacao} if situacao else {}
    saida.eventos = []
    return saida


def test_pares_do_roteiro():
    pares = turno.pares_de_midia(SISTEMA)
    assert pares["vamos prosseguir com o seu pedido de salario maternidade"].url == VIDEO
    assert pares["vamos prosseguir com o seu pedido de salario maternidade"].so_gestante
    assert not pares["podemos prosseguir com o seu pedido de salario maternidade ficou com alguma duvida"].so_gestante


def test_ia_esqueceu_o_audio_o_sistema_manda_antes_do_texto():
    saida = _saida()
    msgs = [{"tipo": "texto", "texto": "Vamos prosseguir com o seu pedido de Salário-Maternidade?"}]
    final = turno._com_midia_do_par(saida, msgs, SISTEMA, set(), "sdr")
    assert [m["tipo"] for m in final] == ["midia", "texto"] and final[0]["url"] == VIDEO
    assert saida.eventos[0]["tipo"] == "midia_do_roteiro_esquecida"


def test_nao_manda_de_novo_nem_fora_do_fluxo_nem_com_outra_midia():
    msgs = [{"tipo": "texto", "texto": "Vamos prosseguir com o seu pedido de Salário-Maternidade?"}]
    from app.cerebro import catalogo
    assert turno._com_midia_do_par(_saida(), msgs, SISTEMA, {catalogo.normalizar_url(VIDEO)}, "sdr") == msgs
    assert turno._com_midia_do_par(_saida("pos_parto"), msgs, SISTEMA, set(), "sdr") == msgs   # só da gestante
    assert turno._com_midia_do_par(_saida(None), msgs, SISTEMA, set(), "sdr") == msgs          # na dúvida, não vai
    com_midia = [{"tipo": "midia", "url": GUIA}] + msgs
    assert turno._com_midia_do_par(_saida(), com_midia, SISTEMA, set(), "sdr") == com_midia
    outro = [{"tipo": "texto", "texto": "Qual a data de nascimento do seu bebê?"}]
    assert turno._com_midia_do_par(_saida(), outro, SISTEMA, set(), "sdr") == outro


def test_par_sem_restricao_vale_para_qualquer_lead():
    msgs = [{"tipo": "texto", "texto": "Podemos prosseguir com o seu pedido de Salário-Maternidade, ficou com alguma dúvida?"}]
    final = turno._com_midia_do_par(_saida(None), msgs, SISTEMA, set(), "sdr")
    assert final[0]["url"] == GUIA


def test_lista_de_vantagens_cada_item_no_seu_balao():
    from app.cerebro.formatador import formatar, limpar
    baloes = lambda t: [p["texto"] for p in formatar([{"tipo": "texto", "texto": t}])]
    # Cada ✅ no seu balão, e a pergunta do fim também (pedido do dono, 29/11).
    assert baloes("Quero te mostrar o que muda. ✅ Uma renda paga pelo INSS. ✅ Vale mesmo sem carteira.") == [
        "Quero te mostrar o que muda.", "✅ Uma renda paga pelo INSS.", "✅ Vale mesmo sem carteira."]
    assert baloes("✅ Você já deixa tudo encaminhado. Essas vantagens fariam diferença pra você?") == [
        "✅ Você já deixa tudo encaminhado.", "Essas vantagens fariam diferença pra você?"]
    assert limpar("Tudo certo ✅") == "Tudo certo ✅"
