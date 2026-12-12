"""11/12 (eventos de produção, 7 dias): mídia do roteiro avisada antes, nome vazio do extrator e o verificador."""
from __future__ import annotations

from app.cerebro import catalogo, extrator, turno, verificador
from tests.test_noite_motor_4 import BPC, SM, entrada

URL_LAUDO = "https://midia.invalid/roteiro/laudo-tem.ogg"
URL_GRUPO = "https://midia.invalid/roteiro/grupo-familiar.ogg"
ROTEIRO = {"laudo tem": URL_LAUDO, "grupo familiar": URL_GRUPO}
PERMITIDAS = {catalogo.normalizar_url(URL_LAUDO), catalogo.normalizar_url(URL_GRUPO)}
HIST_LAUDO = [{"autor": "você", "texto": "Vocês já têm algum laudo ou relatório médico sobre a condição dele?"}]


def test_aviso_do_laudo_antes_de_escrever():
    e = entrada(["sim tenho"], historico=HIST_LAUDO, midias_roteiro=ROTEIRO)
    linha = turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), False, {})
    assert linha and URL_LAUDO in linha and URL_GRUPO not in linha     # o grupo só na vez dele
    # já enviado, outro produto, outro papel ou outra família: nada
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, PERMITIDAS, False, {})
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), True, {})
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "closer", PERMITIDAS, set(), False, {})
    assert not turno._linha_da_midia_do_roteiro(e, SM, "sdr", PERMITIDAS, set(), False, {})


def test_aviso_do_grupo_so_depois_da_idade_e_do_beneficio():
    hist = [{"autor": "você", "texto": "Ele já recebe algum benefício do INSS?"}]
    e = entrada(["não recebe nada"], historico=hist, midias_roteiro=ROTEIRO)
    assert not turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), False, {"beneficiario_idade": 8})
    linha = turno._linha_da_midia_do_roteiro(e, BPC, "sdr", PERMITIDAS, set(), False,
                                             {"beneficiario_idade": 8, "recebe_beneficio": "nao"})
    assert linha and URL_GRUPO in linha


def test_nome_vazio_sai_calado():
    dados = {"fatos": [{"chave": "nome", "valor": "", "trecho": "Olá, gostaria de saber do BPC"},
                       {"chave": "nome", "valor": "Sou", "trecho": "Sou de baixa renda"}]}
    ex = extrator.conferir(dados, ["Olá, gostaria de saber do BPC", "Sou de baixa renda"], {}, BPC)
    assert not ex.fatos
    assert [r["valor"] for r in ex.rejeitados] == ["Sou"]        # o vazio não vira evento


def test_guia_do_nome_nao_manda_deixar_vazio():
    guia = BPC.guia_do_extrator()
    assert "deixe vazio" not in guia.split("- nome:")[1].split("\n")[0]
    assert "nunca mande nome vazio" in guia


def test_verificador_nao_conta_o_que_o_lead_so_deu_a_entender():
    assert "tenho direito ao BPC?" in verificador.SISTEMA


# ---------------------------------------------------------------- varredura da noite (11/12)
from app.modelo import ModeloFalso  # noqa: E402
from tests.test_noite_motor_4 import codigos, extrai, resposta, textos, tipos  # noqa: E402


def test_aviso_com_proibicao_nunca_e_calado():
    linha = "\n(sistema) " + turno.LINHA_RENDA_SEM_CONTA.split("(sistema) ", 1)[1]
    fatos = {}
    for _ in range(4):
        e = entrada(["280"], fatos=fatos)
        s = turno.Saida()
        linhas = turno._avisos_de_pergunta_uma_vez(e, s, ["\nMENSAGENS NOVAS DO LEAD:", "- 280", linha])
        assert any("não faça conta" in x for x in linhas)
        fatos = {turno.MARCA_AVISOS_DE_PERGUNTA: s.fatos_depois.get(turno.MARCA_AVISOS_DE_PERGUNTA)}


def test_resumo_com_pendente():
    resumo = "DADOS:\nNome completo: Ana\nEstado civil: pendente\nProfissão: pendente\nCPF: pendente"
    hist = [{"autor": "você", "texto": resumo}, {"autor": "você", "texto": "Está tudo certo para eu gerar o contrato?"}]
    assert turno._resumo_com_pendente(entrada(["sim"], historico=hist))
    completo = "DADOS:\nNome completo: Ana\nEstado civil: casada\nProfissão: do lar\nCPF: 529.982.247-25"
    assert not turno._resumo_com_pendente(entrada(["sim"], historico=hist + [{"autor": "você", "texto": completo}]))


def test_frase_tirada_nao_cola_o_texto():
    msgs = [{"tipo": "texto", "texto": "Olá! Sou a Emma, do ESCRITÓRIO\nVou te fazer perguntas. Para quem é o benefício?"}]
    saida = turno._sem_a_pergunta(msgs, "Para quem é o benefício?")
    assert saida[0]["texto"] == "Olá! Sou a Emma, do ESCRITÓRIO Vou te fazer perguntas."


def test_confirmacao_no_meio_do_balao():
    assert turno._CONFIRMACAO_NO_MEIO.search("Vejo que você já recebe aposentadoria hoje, certo? O BPC é para quem...")


async def test_confirmou_e_desqualificou_na_mesma_resposta_nao_desqualifica():
    texto = "Vejo que você já recebe aposentadoria hoje, certo? O BPC é para quem não recebe."
    r = {**resposta(texto), "transferir_para": "desqualificado"}
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [r, r]})
    saida = await turno.processar(modelo, entrada(["Já aposentadoria", "Sai"]))
    assert "desqualificacao_adiada" in tipos(saida)
    assert not (saida.contexto.get("catalogo") or {}).get("transferir_para")
    assert "certo?" in " ".join(textos(saida))


def test_audio_da_explicacao_pelo_motor():
    url = "https://midia.invalid/roteiro/explicando-o-beneficio.ogg"
    e = entrada(["sim"], etapa="closer", midias_roteiro={"explicando o beneficio": url})
    saida = turno.Saida()
    msgs = [{"tipo": "texto", "texto": "Conseguiu entender como o benefício funciona?"}]
    permitidas = {catalogo.normalizar_url(url)}
    novas = turno._com_audio_da_explicacao(e, saida, msgs, permitidas, set())
    assert novas[0] == {"tipo": "midia", "url": url}
    assert turno._com_audio_da_explicacao(e, saida, msgs, permitidas, permitidas) == msgs   # já foi: nada
