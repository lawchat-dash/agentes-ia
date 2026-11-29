"""Correções do motor achadas nas 15 conversas de Salário-Maternidade com a IA real (29/11)."""
from app.cerebro import turno
from app.cerebro.catalogo import nome_valido
from app.cerebro.extrator import _SITUACAO_CONTADA, normalizar
from app.cerebro.turno import Saida

PERDA = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/acolhimento-perda.ogg"
RECEPCAO = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/recepcao.ogg"
HONORARIOS = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/honorarios.ogg"
SISTEMA = f"""### Abertura
**Mensagem 1** — enviar exatamente o link:

{RECEPCAO}

**Mensagem 2**:

> Oi! Sou a Bia, assessora do escritório.

- **Perdeu o bebê** (aborto espontâneo ou natimorto) → áudio de acolhimento: {PERDA}

---

## ETAPA 4 — Honorários

Enviar somente o link abaixo, sem texto adicional:

{HONORARIOS}

Perguntar:

"Conseguiu entender certinho as condições dos honorários?"
"""


def _saida(**fatos):
    saida = Saida.__new__(Saida)
    saida.fatos_depois = dict(fatos)
    saida.eventos = []
    return saida


def test_confirmacao_da_trava_com_sim_explicado_e_nao_a_pergunta_negativa():
    c = lambda r, p: turno._confirmou_a_trava(normalizar(r), normalizar(p))
    assert c("sim, recebi meu salário normal todo mês",
             "Só pra confirmar: nos meses da licença, o seu salário caiu na conta normalmente, todo mês?")
    assert c("não, só a loja", "Só pra confirmar: você não é MEI, autônoma nem trabalha na roça, certo?")
    assert not c("Sim, moramos em casa própria", "Só pra confirmar: você recebe aposentadoria hoje?")
    assert not c("pode", "Só pra confirmar: você é aposentado?")
    assert not c("não", "Só pra confirmar: você é aposentado?")
    assert not c("sim, mas não recebi", "Só pra confirmar: o salário caiu na conta?")


def test_situacao_contada_na_primeira_mensagem():
    def situacao(texto):
        return next((v for v, p in _SITUACAO_CONTADA if p.search(normalizar(texto))), None)
    assert situacao("meu filho nasceu em 2019 ainda dá pra pedir?") == "pos_parto"
    assert situacao("to gravida, trabalho de carteira assinada") == "gestante"
    assert situacao("to gravida de novo, meu filho nasceu em 2024") == "gestante"
    assert situacao("adotei uma criança em abril de 2025") == "adocao"
    assert situacao("oi, eu perdi meu bebê em setembro") == "perda"
    assert situacao("oi vi o anuncio do salario maternidade") is None


def test_rotulo_do_sistema_e_palavra_da_gravidez_nao_sao_nome():
    assert nome_valido("gravida") is None and nome_valido("Lead") is None and nome_valido("gestante") is None
    assert nome_valido("Fernanda") == "Fernanda"


def test_audio_da_perda_nao_vai_para_quem_adotou():
    msgs = [{"tipo": "midia", "url": PERDA}, {"tipo": "texto", "texto": "Oi! Antes de continuar, qual é o seu nome?"}]
    saida = _saida(situacao="adocao")
    assert turno._sem_midia_de_outra_situacao(saida, msgs, SISTEMA, "sdr") == msgs[1:]
    assert saida.eventos[0]["tipo"] == "midia_de_outra_situacao"
    assert turno._sem_midia_de_outra_situacao(_saida(situacao="perda"), msgs, SISTEMA, "sdr") == msgs
    assert turno._sem_midia_de_outra_situacao(_saida(), msgs, SISTEMA, "sdr") == msgs      # sem situação: não mexe


def test_par_com_pergunta_entre_aspas_devolve_o_audio_dos_honorarios():
    pares = turno.pares_de_midia(SISTEMA)
    assert pares["conseguiu entender certinho as condicoes dos honorarios"].url == HONORARIOS
    msgs = [{"tipo": "texto", "texto": "Conseguiu entender certinho as condições dos honorários?"}]
    final = turno._com_midia_do_par(_saida(), msgs, SISTEMA, set(), "closer")
    assert final[0]["url"] == HONORARIOS


def test_repetir_o_fato_confirma_e_a_confirmacao_nao_vira_laco():
    c = lambda r, p: turno._confirmou_a_trava(normalizar(r), normalizar(p))
    assert c("maio de 2019", "Só para confirmar: foi em maio de 2019 mesmo?")
    assert c("como eu falei, eu era concursada, servidora efetiva",
             "Só para confirmar: você era servidora pública concursada, efetiva, na prefeitura, certo?")
    assert not c("eu era contratada na prefeitura", "Só pra confirmar: você era concursada na prefeitura, certo?")
    historico = [{"autor": "lead", "texto": "não, só o mercado"},
                 {"autor": "você", "texto": "Só pra confirmar: você tinha outra renda?"},
                 {"autor": "lead", "texto": "não, só o mercado"},
                 {"autor": "você", "texto": "Entendi."}, {"autor": "você", "texto": "Só para confirmar: nenhuma outra renda, certo?"}]
    assert turno._confirmacoes_seguidas(historico) == 2
    assert turno._confirmacoes_seguidas(historico[:2]) == 1
    assert turno._confirmacoes_seguidas([{"autor": "você", "texto": "Qual é o seu nome?"}]) == 0


def test_apresentacao_vai_sozinha_e_o_resto_num_balao_so():
    from app.cerebro import formatador
    textos = lambda t: [p["texto"] for p in formatador.formatar(turno._apresentacao_separada([{"tipo": "texto", "texto": t}]))]
    assert textos("Oi! Sou a Bia, assessora da Sousa & Costa Advogados.\nPara iniciarmos seu atendimento, preciso fazer "
                  "algumas perguntinhas.\nVocê está grávida?") == [
        "Oi! Sou a Bia, assessora da Sousa & Costa Advogados.",
        "Para iniciarmos seu atendimento, preciso fazer algumas perguntinhas. Você está grávida?"]
    assert textos("Oi! Sou a Dra. Ana, do escritório Silva. Como posso te chamar?") == [
        "Oi! Sou a Dra. Ana, do escritório Silva.", "Como posso te chamar?"]
    lista = "Oi! Vi que você trabalha na roça. Você possui algum desses documentos?\nCertidão do INCRA • Bloco de produtor"
    assert textos(lista) == [lista]
    assert textos("Certo, Fernanda. Qual é o seu nome?") == ["Certo, Fernanda. Qual é o seu nome?"]


def test_emocao_do_lead_pede_acolhimento_na_primeira_frase():
    novas = ["Sim consegui sim amiga , aí to feliz vou conseguir montar e comprar as roupinhas dele vai me ajudar muito"]
    assert turno._emocao_ignorada(novas, ["Quero te mostrar, de forma bem simples, o que muda na sua vida."]) is not None
    assert turno._emocao_ignorada(novas, ["Que alegria, Marcela! Isso faz toda a diferença.", "Quero te mostrar…"]) is None
    assert turno._emocao_ignorada(novas, ["Fico muito feliz por você 💗"]) is None
    assert turno._emocao_ignorada(["sim entendi"], ["Quero te mostrar…"]) is None


GOLPE = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/tenho-medo-de-golpe.ogg"
CONFIG_OBJ = {"conhecimento": {"objecoes": [
    {"objecao": "OBJ 3 — Está caro", "resposta": "Você só paga se for aprovado."},
    {"objecao": "OBJ 1 — Medo de golpe / já foi enganada", "resposta": GOLPE + "\n\nEntendo o seu receio, temos que ficar atentas."}]}}


def test_objecao_de_golpe_traz_o_audio_e_a_pergunta_volta_no_fim():
    from app.cerebro.turno import Entrada
    objecao = turno._objecao_de_confianca(CONFIG_OBJ)
    assert objecao and objecao[0] == GOLPE and "receio" in objecao[1]
    msgs = [{"tipo": "texto", "texto": "Entendo, parece bom demais."}, {"tipo": "texto", "texto": "Sousa & Costa Advogados"}]
    final = turno._com_audio_da_objecao(_saida(), msgs, objecao, set(), "closer")
    assert final[0]["url"] == GOLPE and final[1:] == msgs
    from app.cerebro import catalogo
    assert turno._com_audio_da_objecao(_saida(), msgs, objecao, {catalogo.normalizar_url(GOLPE)}, "closer") == msgs
    entrada = Entrada.__new__(Entrada)
    entrada.novas = ["É verdade isso tá parecendo golpe ganhar assim quase 7 mil"]
    entrada.historico = [{"autor": "você", "texto": "✅ Você só paga se o benefício for aprovado. Faz sentido pra você?"}]
    com_pergunta = turno._com_a_pergunta_retomada(entrada, _saida(), msgs, "closer", "", [])
    assert com_pergunta[-1]["texto"] == "Faz sentido pra você?"
    assert turno._com_a_pergunta_retomada(entrada, _saida(), msgs, "contratos", "", ["zapsign"]) == msgs
    assert turno._com_a_pergunta_retomada(entrada, _saida(), msgs, "closer", "contratos", []) == msgs


def test_risco_a_vida_e_detectado_e_o_texto_do_cvv_tem_o_188():
    assert turno._risco_a_vida(["às vezes eu penso em tirar minha própria vida"])
    assert turno._risco_a_vida(["eu queria morrer, não aguento mais"])
    assert not turno._risco_a_vida(["morri de rir com o áudio"])
    assert not turno._risco_a_vida(["meu pai morreu ano passado"])
    assert "188" in turno.TEXTO_CVV and "cvv.org.br" in turno.TEXTO_CVV


def test_ia_nao_oferece_chamada_e_o_pedido_de_video_vira_aviso():
    # Decisão do dono (29/11): prova social sem oferecer chamada; o lead que PEDE vídeo dispara quer_videochamada.
    from app.cerebro import sinais
    assert "nunca ofereça ligação ou chamada de vídeo" in turno.LINHA_DESCONFIANCA
    assert "quer_videochamada" in sinais.DESCRICAO_DOS_SINAIS and "chamar por vídeo" not in sinais.ORIENTACAO_SEM_PAUSA["muitas_objecoes"]


def test_replay_das_conversas_reais_detectores_alargados():
    # risco à vida que escapava
    assert turno._risco_a_vida(["Eu quero sumir da vida dos meus familiares"])
    assert turno._risco_a_vida(["Mora comigo, nunca quis tratamento, tem desejo de morte"])
    assert not turno._risco_a_vida(["eu recebo pensão por morte do meu irmão"])
    # desconfiança que escapava
    for t in ("É verdade?", "Isso é verdade não é um truque não", "Só uma pergunta de onde vocês são", "Posso confiar",
              "Vou fazer uma checagem na OAB"):
        assert turno._lead_desconfia([t]), t
    assert not turno._lead_desconfia(["Sim, é verdade, ele nasceu em março"])
    # emoção que escapava, sem pegar sintoma da criança
    for t in ("Fico com medo", "estou apavorada pela minha idade", "estou com muito medo do inss cortar"):
        assert turno._EMOCAO_DO_LEAD.search(turno.normalizar_texto(t)), t
    assert not turno._EMOCAO_DO_LEAD.search(turno.normalizar_texto("Ela tem medo de barulho e dificuldade de fala"))
    # senha mandada no chat
    assert turno._lead_mandou_senha(["Senha 157429"]) and turno._lead_mandou_senha(["essa é a senha do meu INSS"])
    assert not turno._lead_mandou_senha(["não tenho a senha do gov"])


def test_toda_resposta_termina_com_pergunta_ou_pedido():
    f = turno._sem_pergunta_no_fim
    texto = lambda t: [{"tipo": "texto", "texto": t}]
    assert f(texto("Que bom! Isso faz toda a diferença."), "closer", "", "", {})
    assert not f(texto("Que bom! Faz sentido pra você?"), "closer", "", "", {})
    assert not f(texto("Agora me informe o seu RG."), "contratos", "", "", {})            # pedido também puxa
    assert not f(texto("Perfeito! Estamos gerando o seu contrato."), "contratos", "", "zapsign", {})
    assert not f(texto("Que bom! Assim que confirmar, te aviso."), "assinatura", "", "", {})
    assert not f(texto("Fico à disposição. Um abraço!"), "desqualificado", "", "", {})
    assert not f(texto("Maravilha! Nós podemos ajudar no seu caso."), "sdr", "closer", "", {})   # passagem
    assert not f(texto("Sem problema! Quando tiver, é só me chamar."), "contratos", "", "", {}, ["mando amanhã"])


def test_resposta_que_termina_numa_midia_nao_precisa_de_pergunta():
    msgs = [{"tipo": "texto", "texto": "Olá! Sou a Júlia. Escuta:"}, {"tipo": "midia", "url": "https://x/a.ogg"}]
    assert not turno._sem_pergunta_no_fim(msgs, "sdr", "", "", {})
