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
    # 14/12: a quebra de linha do original fica (antes virava espaço; o importante é não colar as palavras).
    assert saida[0]["texto"] == "Olá! Sou a Emma, do ESCRITÓRIO\nVou te fazer perguntas."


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


def test_desqualificado_desmentido():
    assert turno._LEAD_DESMENTE.search("nao recebo")
    assert turno._LEAD_DESMENTE.search("na verdade eu trabalho sem carteira")
    assert not turno._LEAD_DESMENTE.search("obrigado pela atencao")


def test_saudacao_automatica_nao_e_a_equipe():
    hist = [{"autor": "atendente", "texto": "É um prazer conversar com você! Pode me mandar um áudio explicando sua situação!"}]
    assert not turno._equipe_falou_por_ultimo(entrada(["Posso ter mais informações?"], historico=hist))
    hist2 = hist + [{"autor": "atendente", "texto": "Oi, o laudo ficou pronto?"}]
    assert turno._equipe_falou_por_ultimo(entrada(["sim"], historico=hist2))


def test_cliente_antigo_pela_fala_novas_formas():
    for fala in ("minha pericia vcs marcaram eu fui", "ja contei tudinho pra vcs", "eu arrumei mais um cliente pra voces aqui",
                 "vcs ficaram de marcar de novo"):
        assert turno._CLIENTE_ANTIGO_PELA_FALA.search(fala), fala


def test_preco_no_sdr_sem_pergunta_sai():
    msgs = [{"tipo": "texto", "texto": "Você só paga se o benefício for aprovado, nada antes. Já já te explico os valores "
                                        "certinho. Você tem o laudo?"}]
    s = turno.Saida()
    fica = turno._sem_preco_sem_pergunta(entrada(["Quais são os papéis que vc precisa"]), s, msgs)
    assert fica[0]["texto"] == "Você tem o laudo?"
    assert turno._sem_preco_sem_pergunta(entrada(["quanto vocês cobram?"]), turno.Saida(), msgs) == msgs


def test_recebi_com_audio_que_nao_fala_de_envio():
    e = entrada(["Não, eu não consegui pegar o laudo"], novas_de_audio=[0])
    assert turno._recebeu_sem_arquivo(e, ["Recebi aqui! Você já tem o laudo?"])
    e2 = entrada(["já te mandei, tá aí"], novas_de_audio=[0])
    assert not turno._recebeu_sem_arquivo(e2, ["Recebi aqui!"])


# ---------------------------------------------------------------- varredura de 12/12
def test_profissao_nao_vira_nome():
    assert catalogo.nome_valido("Promotor de vendas") is None
    assert catalogo.nome_valido("Maria de Souza") == "Maria de Souza"


def test_caro_dos_remedios_no_sdr_nao_e_objecao():
    pat = turno._OBJECAO_PRECISA_DO_ASSUNTO
    assert not pat["caro"].search("o remedio dele e muito caro")
    assert pat["caro"].search("voces cobram caro")
    assert not pat["demora"].search("pelo sus demora muito")
    assert pat["demora"].search("o inss demora muito")


def test_midia_do_mesmo_assunto_nao_volta_da_1a_tentativa():
    achados = turno._ASSUNTOS_DE_MIDIA.findall("https://x/audio/abc-07-laudo-ainda-nao-tem.ogg")
    assert achados == ["laudo"]
    assert set(turno._ASSUNTOS_DE_MIDIA.findall("https://x/audio/abc-05-laudo-ja-tem-o-laudo.ogg")) == {"laudo"}
