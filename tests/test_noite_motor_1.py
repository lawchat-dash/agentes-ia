"""Plano do motor (noite), grupo 1: entrada do lead limpa antes do extrator.

Anúncio da Meta e código de campanha, avisos do WhatsApp (aguardando, não suportada, código de confirmação, resposta
automática, corrente), anúncio de outro produto do escritório, lotes sem conteúdo, citação da fala da IA e letras
estilizadas. Tudo com fakes (ModeloFalso, banco em memória); nenhum dado é de lead real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.canal import filtro, helena
from app.cerebro import catalogo, entrada_do_lead, extrator, turno
from app.cerebro.entrada_do_lead import MARCA_AUTOMATICA, MARCA_NAO_CHEGOU, MARCA_NAO_CHEGOU_DE_NOVO
from app.modelo import ModeloFalso

AGORA = datetime(2026, 11, 26, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
SM_ANUNCIO = "#51 Olá! Estou grávida e gostaria de saber mais sobre o salário maternidade!"
AA_ANUNCIO = "Olá! Sofri um acidente e quero saber se tenho direito ao Auxílio-Acidente."
VIDEO = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/abertura.mp4"
SO_GESTANTE = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/v/lei-gestante.ogg"
PAPEIS = ("sdr", "closer", "contratos", "desqualificado")


def produto(slug="salario-maternidade-v2", boas_vindas=None):
    cfg = {p: {"destinos": [d for d in PAPEIS if d != p]} for p in PAPEIS}
    if boas_vindas:
        cfg["sdr"]["boas_vindas"] = boas_vindas
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": False}})


def extrai(*fatos, sinais=()):
    return {"fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos], "sinais": list(sinais),
            "intencoes": {}}


def resposta(*textos, notificacao=""):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": "", "ferramenta": "",
            "notificacao": notificacao}


def entrada(novas, prod=None, historico=(), fatos=None, instrucao="Siga o roteiro do papel.", **extra):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr", novas=list(novas),
                         produto=prod or produto(), instrucoes={"sdr": instrucao}, agora=AGORA,
                         fatos=dict(fatos or {}), modelo_extrator="gpt-4.1-mini", historico=list(historico), **extra)


def conteudo_da_etapa(modelo):
    return [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"][0]


def novas_do_extrator(modelo):
    pedidos = [p["conteudo"] for p in modelo.pedidos if p["papel"] == "extrator"]
    return pedidos[0].split("MENSAGENS NOVAS DO LEAD:", 1)[1].strip().splitlines() if pedidos else []


CONVERSA = [{"autor": "lead", "texto": "oi"}, {"autor": "você", "texto": "Oi! Sou a Júlia, assessora do escritório."},
            {"autor": "você", "texto": "Você está grávida ou o bebê já nasceu?"}]


# ---------------------------------------------------------------- item 1: anúncio e código de campanha
async def test_anuncio_da_maternidade_sozinho_nao_vira_fato_e_vira_hipotese():
    modelo = ModeloFalso({"extrator": extrai(("situacao", "gestante", "Estou grávida")),
                          "etapa": resposta("Oi! Você está grávida ou o bebê já nasceu?")})
    saida = await turno.processar(modelo, entrada([SM_ANUNCIO]))
    assert "situacao" not in saida.fatos_depois
    assert not novas_do_extrator(modelo)                       # nada do lead: o extrator de IA nem é chamado
    conteudo = conteudo_da_etapa(modelo)
    assert "(sistema) A 1ª mensagem é o texto pronto do anúncio" in conteudo
    assert "- " + SM_ANUNCIO in conteudo                       # o modelo da etapa vê a mensagem original
    assert turno._pergunta_de_dado_informado(["Você está grávida?"], saida.fatos_depois) == []
    sistema = f"Abertura:\nSó da gestante:\n{SO_GESTANTE}\n\n> Vamos seguir com o seu pedido de salário-maternidade?\n"
    msgs = [{"tipo": "texto", "texto": "Vamos seguir com o seu pedido de salário-maternidade?"}]
    assert turno._com_midia_do_par(saida, msgs, sistema, set(), "sdr") == msgs


async def test_anuncio_e_a_resposta_da_lead_no_mesmo_lote_vale_o_que_ela_escreveu():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Que alegria! Qual é o seu nome?")})
    saida = await turno.processar(modelo, entrada([SM_ANUNCIO, "não, já tive bebê, tem 6 meses"]))
    assert saida.fatos_depois.get("situacao") == "pos_parto"
    assert novas_do_extrator(modelo) == ["[lead] não, já tive bebê, tem 6 meses"]


async def test_anuncio_e_o_pos_parto_na_mesma_mensagem():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Que alegria! Qual é o seu nome?")})
    saida = await turno.processar(modelo, entrada([SM_ANUNCIO + " Já tive o bebê, vai fazer 2 meses"]))
    assert saida.fatos_depois.get("situacao") == "pos_parto"


async def test_sem_anuncio_a_ordem_da_situacao_continua_gestante_antes_do_pos_parto():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Que bom! Qual é o seu nome?")})
    saida = await turno.processar(modelo, entrada(["to grávida de novo, meu filho nasceu em 2024"]))
    assert saida.fatos_depois.get("situacao") == "gestante"


async def test_codigo_de_campanha_vai_para_evento_e_nenhum_fato_sai_do_anuncio():
    modelo = ModeloFalso({"extrator": extrai(("condicao_saude", "autismo", "autistas"), sinais=["outro_beneficio"]),
                          "etapa": resposta("Oi! É para você ou para alguém da família?")})
    saida = await turno.processar(modelo, entrada(["70G11 - Olá! Quero falar com um especialista em BPC para autistas."],
                                                  prod=produto("bpc-loas-autismo")))
    assert not [f for f in saida.fatos_novos if f.get("fonte", "extrator") != "sistema"]
    assert "outro_beneficio" not in saida.sinais and saida.estado_lead is None
    evento = next(e for e in saida.eventos if e["tipo"] == "codigo_anuncio")
    assert evento["detalhe"]["codigo_anuncio"] == "70G11"
    assert "70G11" not in str(saida.fatos_depois)


def test_prefixo_sem_digito_fica():
    limpeza = entrada_do_lead.limpar(["BPC - quero o loas pro meu filho"], config={"catalogo": {"slug": "bpc-loas-geral"}},
                                     historico=[])
    assert limpeza.novas == ["BPC - quero o loas pro meu filho"] and not limpeza.codigo and not limpeza.anuncio


async def test_prefixo_sem_digito_deixa_gravar_o_parentesco():
    modelo = ModeloFalso({"extrator": extrai(("beneficiario_relacao", "filho", "meu filho")),
                          "etapa": resposta("Entendi! Quantos anos ele tem?")})
    saida = await turno.processar(modelo, entrada(["BPC - quero o loas pro meu filho"], prod=produto("bpc-loas-geral")))
    assert saida.fatos_depois.get("beneficiario_relacao") == "filho"


async def test_anuncio_repetido_no_lote_conta_uma_vez():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Que alegria! Qual é o seu nome?")})
    mensagem = SM_ANUNCIO + " já tive o bebê"
    await turno.processar(modelo, entrada([mensagem, mensagem]))
    assert novas_do_extrator(modelo) == ["[lead] já tive o bebê"]
    assert conteudo_da_etapa(modelo).count("texto pronto do anúncio") == 1


async def test_anuncio_de_novo_no_meio_da_conversa_refaz_a_pergunta_sem_video():
    historico = [{"autor": "lead", "texto": SM_ANUNCIO}, {"autor": "você", "texto": f"[mídia enviada: {VIDEO}]"},
                 {"autor": "você", "texto": "Você está grávida ou o bebê já nasceu?"}, {"autor": "lead", "texto": "oi"},
                 {"autor": "você", "texto": "Me conta: você está grávida ou o bebê já nasceu?"}]
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta(VIDEO, "Oi de novo! Você está grávida ou o bebê já nasceu?")})
    saida = await turno.processar(modelo, entrada([SM_ANUNCIO], historico=historico,
                                                  instrucao=f"Abertura: mande o vídeo\n{VIDEO}\nDepois pergunte."))
    assert entrada_do_lead.LINHA_ANUNCIO_DE_NOVO in conteudo_da_etapa(modelo)
    assert not any(m["tipo"] == "midia" for m in saida.mensagens)
    assert "situacao" not in saida.fatos_depois


async def test_anuncio_do_auxilio_acidente_nao_preenche_a_descricao():
    modelo = ModeloFalso({"extrator": extrai(("acidente_descricao", "Sofri um acidente", "Sofri um acidente")),
                          "etapa": resposta("Oi! Me conta: o que aconteceu?")})
    saida = await turno.processar(modelo, entrada([AA_ANUNCIO], prod=produto("auxilio-acidente")))
    assert "acidente_descricao" not in saida.fatos_depois


async def test_primeira_mensagem_so_com_link_pede_confirmacao_e_nao_grava_fato():
    modelo = ModeloFalso({"extrator": extrai(("situacao", "gestante", "gravida")),
                          "etapa": resposta("Oi! Você está grávida ou o bebê já nasceu?")})
    saida = await turno.processar(modelo, entrada(["https://fb.me/abc123"]))
    assert "(sistema) A 1ª mensagem é o texto pronto do anúncio" in conteudo_da_etapa(modelo)
    assert not [f for f in saida.fatos_novos if f.get("fonte", "extrator") != "sistema"]


def test_textos_novos_do_extrator_e_do_sinal():
    assert "não grave condição, parentesco" in extrator.REGRAS_GERAIS
    assert "não preencha situacao por ela" in catalogo.GUIA_DA_MATERNIDADE["situacao"]
    assert "não preencha acidente_descricao por ela" in catalogo.GUIA_DA_QUALIFICACAO["acidente_descricao"]
    assert "acidente_descricao por ela" in extrator.GUIA_AUXILIO_ACIDENTE
    from app.cerebro.sinais import DESCRICAO_DOS_SINAIS
    assert "frase pronta do anúncio" in DESCRICAO_DOS_SINAIS["outro_beneficio"]


def test_mensagens_do_anuncio_do_config_do_produto():
    config = {"catalogo": {"slug": "bpc-loas-geral", "mensagens_do_anuncio": [r"^ola! vi o video do bpc", "(invalida"]}}
    limpeza = entrada_do_lead.limpar(["Olá! Vi o vídeo do BPC"], config=config, historico=[])
    assert limpeza.anuncio and not limpeza.novas


# ---------------------------------------------------------------- item 2: avisos do WhatsApp e ruído
def _lead(texto, **conteudo):
    corpo = {"eventType": "MESSAGE_RECEIVED", "content": {"id": "w1", "companyId": "c", "type": "TEXT", "text": texto,
                                                          "direction": "FROM_HUB", "origin": "GATEWAY",
                                                          "details": {"from": "+5511988887777", "to": "+5511999990000"},
                                                          **conteudo}}
    return helena.ler_webhook(corpo)


async def test_aguardando_mensagem_nao_gera_turno_nem_follow_up():
    from tests.test_pipeline import SIMPLES, montar, webhook
    evento = _lead("Aguardando mensagem. Essa ação pode levar algum tempo.")
    assert filtro.antes_do_banco(evento) == "ruido:aguardando"
    atendimento, repo, enviadas = montar(SIMPLES)
    resultado = await atendimento.receber(webhook("Aguardando mensagem. Essa ação pode levar algum tempo."))
    await atendimento.aguardar_esperas()
    assert resultado == {"feito": "ignorado", "motivo": "ruido:aguardando"}
    assert not repo.turnos and not getattr(repo, "followups", []) and not enviadas.enviadas


def test_mensagem_nao_suportada_vira_um_marcador_e_o_reenvio_nao_e_pedido_de_novo():
    evento = _lead("Message type unknown (131051)")
    assert evento.ruido == "nao_chegou" and evento.texto_extraido == MARCA_NAO_CHEGOU
    limpeza = entrada_do_lead.limpar([MARCA_NAO_CHEGOU, MARCA_NAO_CHEGOU], config={}, historico=CONVERSA)
    assert limpeza.para_o_modelo == [MARCA_NAO_CHEGOU] and limpeza.novas == [] and not limpeza.so_ruido
    pediu = CONVERSA + [{"autor": "lead", "texto": MARCA_NAO_CHEGOU},
                        {"autor": "você", "texto": "Não consegui ver aqui. Pode mandar de novo por texto ou áudio?"}]
    assert entrada_do_lead.limpar([MARCA_NAO_CHEGOU], config={}, historico=pediu).para_o_modelo == [
        MARCA_NAO_CHEGOU_DE_NOVO]
    e = entrada(["oi"], historico=pediu)
    e.novas = limpeza.novas
    assert turno._lead_repetiu(e) is None


async def test_mensagem_nao_suportada_ganha_resposta():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Não chegou aqui. Pode mandar por texto?")})
    saida = await turno.processar(modelo, entrada([MARCA_NAO_CHEGOU], historico=CONVERSA))
    assert saida.situacao == "respondido" and MARCA_NAO_CHEGOU in conteudo_da_etapa(modelo)


def test_pergunta_do_lead_sobre_horario_e_mensagem_normal():
    assert helena.ruido_do_lead("Qual o horário de atendimento de vocês?") is None
    assert helena.ruido_do_lead("não entendi sua mensagem") is None
    assert _lead("Qual o horário de atendimento de vocês?").texto_extraido is None


async def test_resposta_automatica_do_lead_nao_responde_e_adia_o_follow_up():
    from tests.test_pipeline import SIMPLES, montar, webhook
    texto = "Agradecemos o seu contato. Retornaremos assim que possível."
    assert helena.ruido_do_lead(texto) == "resposta_automatica"
    atendimento, repo, enviadas = montar(SIMPLES)
    await atendimento.receber(webhook("oi, boa tarde"))
    await atendimento.aguardar_esperas()
    repo.followups = []
    resultado = await atendimento.receber(webhook(texto))
    await atendimento.aguardar_esperas()
    assert resultado["motivo"] == "resposta_automatica" and len(enviadas.enviadas) == 1
    assert [f[0] for f in repo.followups] == ["adiar"] and repo.followups[0][2] == 24
    lead = next(iter(repo.leads.values()))
    assert repo.mensagens[lead.id][-1].texto == texto              # gravada para a equipe ver


async def test_resposta_automatica_no_lote_sozinha_cala_a_ia_e_junto_de_fala_sai_do_extrator():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi! E o bebê, já nasceu?")})
    automatica = f"{MARCA_AUTOMATICA}\nAgradecemos o seu contato."
    saida = await turno.processar(modelo, entrada([automatica], historico=CONVERSA))
    assert saida.situacao == "silencio" and not saida.mensagens and not modelo.pedidos
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi! E o bebê, já nasceu?")})
    await turno.processar(modelo, entrada([automatica, "to gravida de 5 meses"], historico=CONVERSA))
    assert novas_do_extrator(modelo) == ["[lead] to gravida de 5 meses"]


async def test_mensagens_iguais_no_lote_contam_uma_vez():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Oi! Você está grávida ou o bebê já nasceu?")})
    await turno.processar(modelo, entrada(["oi", "oi"], historico=CONVERSA))
    assert novas_do_extrator(modelo) == ["[lead] oi"]


async def test_codigo_de_confirmacao_nao_e_gravado():
    from tests.test_pipeline import SIMPLES, montar, webhook
    assert filtro.antes_do_banco(_lead("Seu código de confirmação é 123456")) == "ruido:codigo_confirmacao"
    assert filtro.antes_do_banco(_lead("123-456 é seu código de confirmação do WhatsApp")) == "ruido:codigo_confirmacao"
    atendimento, repo, _ = montar(SIMPLES)
    await atendimento.receber(webhook("Seu código de confirmação é 123456"))
    await atendimento.aguardar_esperas()
    assert not repo.mensagens and not repo.fatos and "123456" not in str(getattr(repo, "eventos", ""))


async def test_resposta_automatica_na_primeira_mensagem_recebe_as_boas_vindas():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Oi! Sou a Júlia. Você está grávida?")})
    saida = await turno.processar(modelo, entrada([f"{MARCA_AUTOMATICA}\nAgradecemos o seu contato."],
                                                  prod=produto(boas_vindas="Oi! Seja bem-vinda.")))
    assert saida.situacao == "respondido" and "Mensagem de boas-vindas" in conteudo_da_etapa(modelo)


async def test_corrente_encaminhada_responde_uma_vez_a_cada_tres_lotes():
    evento = _lead("Entra no grupo chat.whatsapp.com/abc e ganhe R$ 50", isForwarded=True)
    assert evento.ruido == "corrente"
    assert _lead("Entra no grupo chat.whatsapp.com/abc").ruido is None             # sem a marca de encaminhada: normal
    fatos: dict = {}
    respondeu = []
    for _ in range(4):
        modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Entendi! E o bebê, já nasceu?")})
        saida = await turno.processar(modelo, entrada([evento.texto_extraido], historico=CONVERSA, fatos=fatos))
        respondeu.append(saida.situacao == "respondido")
        fatos = {**fatos, **{k: v for k, v in saida.fatos_depois.items() if k.startswith("_")}}
    assert respondeu == [True, False, False, True]


# ---------------------------------------------------------------- item 3: anúncio de outro produto do escritório
OUTROS = [{"nome": "Auxílio-Acidente", "familia": "auxilio_acidente",
           "padroes": [p.pattern for p in catalogo.mensagens_do_anuncio({}, "auxilio_acidente", geral=False)]}]


async def test_anuncio_de_outro_produto_avisa_a_equipe_sem_boas_vindas_nem_video():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta(VIDEO, "Oi! Vou avisar a equipe, tá bom?")})
    prod = produto(boas_vindas=f"Oi! Seja bem-vinda.\n{VIDEO}")
    saida = await turno.processar(modelo, entrada([AA_ANUNCIO], prod=prod, anuncios_de_outros=OUTROS,
                                                  instrucao=f"Abertura: mande o vídeo\n{VIDEO}"))
    conteudo = conteudo_da_etapa(modelo)
    assert "outro_beneficio" in saida.sinais and "sinal_outro_beneficio" in [e["tipo"] for e in saida.eventos]
    assert "Mensagem de boas-vindas" not in conteudo
    assert "(sistema) A mensagem parece ser do anúncio de Auxílio-Acidente" in conteudo
    assert not any(m["tipo"] == "midia" for m in saida.mensagens)
    assert saida.etapa_depois == "sdr" and saida.estado_lead == "pausado"


async def test_tema_de_outro_produto_sem_lista_so_ganha_a_linha():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Oi! Me conta o que você precisa?")})
    saida = await turno.processar(modelo, entrada(["40D11 - Olá! Quero falar com um especialista em Salário Maternidade."],
                                                  prod=produto("bpc-loas-geral")))
    assert "(sistema) O lead veio pelo anúncio de Salário Maternidade" in conteudo_da_etapa(modelo)
    assert "outro_beneficio" not in saida.sinais and saida.estado_lead is None


async def test_tema_do_mesmo_produto_nao_ganha_a_linha():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Oi! É para você ou para alguém da família?")})
    await turno.processar(modelo, entrada(["Olá! Quero falar com um especialista em BPC para TDAH."],
                                          prod=produto("bpc-loas-geral")))
    conteudo = conteudo_da_etapa(modelo)
    assert "veio pelo anúncio de" not in conteudo and "parece ser do anúncio de" not in conteudo


async def test_pipeline_monta_os_anuncios_dos_outros_produtos_na_primeira_resposta():
    from app.banco.tipos import Agente, Canal
    from tests.test_pipeline import montar
    atendimento, repo, _ = montar({})
    meu = next(iter(repo.agentes.values()))
    meu.produto, meu.config = "catalogo", {"catalogo": {"slug": "salario-maternidade-v2"}}
    repo.canais["canal-2"] = Canal(id="canal-2", id_escritorio="esc-1", numero_normalizado="5511999990001",
                                   id_canal_helena="ch-2")
    repo.agentes["canal-2"] = Agente(id="ag-2", id_escritorio="esc-1", id_canal="canal-2", nome="Bia", produto="catalogo",
                                     situacao="ativo", modo="ativo", config={"catalogo": {"slug": "auxilio-acidente",
                                                                                          "nome": "Auxílio-Acidente"}})
    escritorio = repo.escritorios["esc-1"]
    anuncios = await atendimento._anuncios_de_outros(escritorio, meu, [])
    assert [a["nome"] for a in anuncios] == ["Auxílio-Acidente"] and anuncios[0]["padroes"]


# ---------------------------------------------------------------- item 4: lotes seguidos sem conteúdo
async def _lotes(textos, historico=CONVERSA, etapa=None):
    fatos: dict = {}
    saidas, conteudos = [], []
    for texto in textos:
        modelo = ModeloFalso({"extrator": extrai(), "etapa": etapa or resposta("Me conta: você está grávida?")})
        saida = await turno.processar(modelo, entrada([texto], historico=historico, fatos=fatos))
        saidas.append(saida)
        conteudos.append(conteudo_da_etapa(modelo))
        fatos = {**fatos, **{k: v for k, v in saida.fatos_depois.items() if k.startswith("_")}}
    return saidas, conteudos


async def test_segundo_lote_sem_conteudo_retoma_a_pergunta_pendente():
    _saidas, conteudos = await _lotes(["😊", "k"])
    assert "mandou de novo uma mensagem sem conteúdo" not in conteudos[0]
    assert "mandou de novo uma mensagem sem conteúdo" in conteudos[1]
    assert "se você está grávida ou se o bebê já nasceu" in conteudos[1]


async def test_conteudo_no_meio_zera_o_contador():
    _saidas, conteudos = await _lotes(["😊", "oi tudo bem", "👍"])
    assert not any("sem conteúdo" in c for c in conteudos)


async def test_terceiro_lote_de_texto_desconexo_chama_a_equipe():
    saidas, _ = await _lotes(["lalala lelele", "trololo lululu", "lalala lilili"])
    assert saidas[1].estado_lead is None
    assert saidas[2].estado_lead == "pausado" and saidas[2].motivo_estado == "sinal:analise_humana"


async def test_primeira_mensagem_sem_conteudo_recebe_as_boas_vindas_sem_a_linha():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Oi! Sou a Júlia. Você está grávida?")})
    await turno.processar(modelo, entrada(["?"], prod=produto(boas_vindas="Oi! Seja bem-vinda.")))
    conteudo = conteudo_da_etapa(modelo)
    assert "Mensagem de boas-vindas" in conteudo and "sem conteúdo" not in conteudo


# ---------------------------------------------------------------- item 5: citação da fala da IA
PERGUNTA_LONGA = "Você já recebeu o salário-maternidade por esse mesmo filho alguma vez antes?"


async def test_lead_cola_a_pergunta_da_ia_e_responde_so_vai_a_resposta():
    historico = CONVERSA + [{"autor": "lead", "texto": "já nasceu"}, {"autor": "você", "texto": PERGUNTA_LONGA}]
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Certo! Qual é o seu nome?")})
    await turno.processar(modelo, entrada([PERGUNTA_LONGA + " sim"], historico=historico,
                                          fatos={"situacao": "pos_parto"}))
    assert novas_do_extrator(modelo) == ["[lead] sim"]
    e = entrada(["sim"], historico=historico)
    assert turno._lead_repetiu(e) is None


def test_mensagem_sem_citacao_fica_igual():
    texto = "meu filho nasceu em março e eu trabalhava de carteira assinada"
    assert entrada_do_lead.tirar_citacao(texto, CONVERSA, "Júlia") == texto


def test_assinatura_do_escritorio_sai_e_fica_a_resposta():
    historico = [{"autor": "atendente", "texto": "*Ana:* Você tem advogado?"}]
    assert entrada_do_lead.tirar_citacao("*Ana:* Você tem advogado?\nnão", historico, "Júlia") == "não"
    assert entrada_do_lead.tirar_citacao("*Ana:* Você tem advogado? não", historico, "Júlia") == "não"
    assert entrada_do_lead.limpar(["*Ana:* Você tem advogado? não"], config={}, historico=historico).novas == ["não"]
    assert entrada_do_lead.tirar_citacao("*Ana:* Você tem advogado? não", [], "Ana") == "não"


# ---------------------------------------------------------------- item 6: letras estilizadas
def test_letras_estilizadas_viram_texto_comum():
    assert extrator.normalizar("𝐌𝐞𝐮 𝐟𝐢𝐥𝐡𝐨 𝐭𝐞𝐦 𝟓 𝐚𝐧𝐨𝐬") == "meu filho tem 5 anos"
    assert extrator.normalizar("Não, já tive") == "nao ja tive"
    assert turno.normalizar_texto("𝐌𝐞𝐮 𝐟𝐢𝐥𝐡𝐨") == "meu filho"


def test_cartao_do_anuncio_do_whatsapp_business_nao_e_fala_do_lead():
    """12/12 (Fernando, BPC Idoso): "anúncio | FACEBOOK" + link + texto do anúncio + pergunta pronta. O texto do
    anúncio sai (vira linha do sistema); a pergunta do último parágrafo fica como fala do lead."""
    cfg = {"catalogo": {"slug": "bpc-loas-idoso-v2"}}
    lote = ["anúncio | FACEBOOK\nhttps://fb.me/2aANOh2T5B\nO Benefício de Prestação Continuada (BPC/LOAS) garante um "
            "salário mínimo mensal ao idoso com baixa renda, mesmo sem contribuições ao INSS.\n\n"
            "Quais são os requisitos para solicitar o BPC/LOAS?"]
    limpeza = entrada_do_lead.limpar(lote, config=cfg, historico=[])
    assert limpeza.novas == ["Quais são os requisitos para solicitar o BPC/LOAS?"]
    assert limpeza.anuncio.startswith("O Benefício de Prestação Continuada")
    assert limpeza.linhas and "texto pronto do anúncio" in limpeza.linhas[0]
    so_cartao = entrada_do_lead.limpar(["anúncio | INSTAGRAM\nhttps://fb.me/x\nTexto do anúncio"], config=cfg,
                                       historico=[])
    assert so_cartao.novas == [] and so_cartao.anuncio == "Texto do anúncio"
    assert entrada_do_lead.tirar_cartao_do_anuncio("vi o anúncio no facebook") == ("", "vi o anúncio no facebook")
