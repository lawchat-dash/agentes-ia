"""Plano do motor (noite), grupo 5: mídia, áudio, follow-up e regras gerais em texto.

Marcadores de imagem e vídeo sem pedir reenvio, lead suspeito só de mídia, espera da rajada de fotos, trava de quem
"analisou" o documento, áudio que o lead não pode ouvir (texto alternativo), follow-up sem promessa nem "você comentou",
horário dito e luto, origem da conversa, dado bancário omitido, fato que só aparece na imagem, nome dito só no áudio e as
regras gerais em texto. Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.canal import suspeito
from app.cerebro import auxilio_acidente as aa, catalogo, extrator, produto as produtos, turno
from app.contrato import dados as cdados
from app.followup import agente as agente_fu, regras
from app.midia import _Quem
from app.modelo import ModeloFalso

VARIAVEL = catalogo._VARIAVEL
AGORA = datetime(2026, 11, 29, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
PAPEIS = ("sdr", "closer", "contratos", "assinatura", "desqualificado")
FRASES = {"closer": "Maravilha! Nós podemos te ajudar no seu caso.",
          "contratos": "Perfeito! Agora vou pegar os seus dados para o contrato.",
          "desqualificado": "Analisei com atenção o que você nos contou e você não se enquadra nos critérios."}
AUDIO = "https://cdn.exemplo.com/midia/11111111-2222-3333-4444-555555555555/audio/grupo.ogg"
IMAGEM_LIDA = "[O lead enviou uma imagem. O que dá para ver:]\nCarta do INSS: aposentadoria por invalidez concedida."


def produto(slug="bpc-loas-autismo-v2", **config):
    cfg = {p: {"destinos": [d for d in PAPEIS if d != p and d != "assinatura"], "mensagem_troca": FRASES.get(p)}
           for p in PAPEIS}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": False},
                              "funcoes": {"contrato_zapsign": True}, **config})


BPC = produto()
SM = produto("salario-maternidade-v2")
AUX = produto("auxilio-acidente-v2")


def extrai(*fatos, sinais_=(), intencoes=None):
    return {"fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos], "sinais": list(sinais_),
            "intencoes": dict(intencoes or {})}


def resposta(*textos, notificacao=""):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": "", "ferramenta": "",
            "notificacao": notificacao}


def entrada(novas, etapa="sdr", prod=None, fatos=None, historico=None, instrucao="Siga o roteiro do papel.", **extra):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas),
                         produto=prod or BPC, instrucoes={etapa: instrucao}, agora=AGORA,
                         fatos=dict(fatos or {}), modelo_extrator="gpt-4.1-mini",
                         historico=list(historico or [{"autor": "você", "texto": "Como posso te ajudar?"}]), **extra)


def conteudos(modelo, papel="etapa"):
    return [p["conteudo"] for p in modelo.pedidos if p["papel"] == papel]


def sistemas(modelo):
    return [p["sistema"] for p in modelo.pedidos if p["papel"] == "etapa"]


def codigos(saida):
    return {r["codigo"] for tentativa in saida.reprovacoes for r in tentativa}


def textos(saida):
    return [m.get("texto") or "" for m in saida.mensagens]


def tipos(saida):
    return [e["tipo"] for e in saida.eventos]


async def turno_com(novas, resposta_da_ia="Entendi. Pode me contar mais?", **kwargs):
    extracao = kwargs.pop("extracao", None) or extrai()
    modelo = ModeloFalso({"extrator": extracao, "etapa": resposta(resposta_da_ia) if isinstance(resposta_da_ia, str)
                          else resposta_da_ia})
    saida = await turno.processar(modelo, entrada(novas, **kwargs))
    return modelo, saida


# ============================================================================ 1. marcadores, suspeito, espera, trava
def test_marcadores_de_imagem_e_video_sem_pedir_reenvio():
    lead = _Quem("o lead")
    assert "foto nítida" not in lead.imagem_sem_ver(None)
    assert "Não peça reenvio nem outro documento" in lead.imagem_sem_ver(None)
    assert "Não peça reenvio" in lead.video_sem_fala(None) and "contar por texto" not in lead.video_sem_fala(None)
    from app.canal.helena import _texto_para_a_ia
    assert "foto nítida" not in _texto_para_a_ia("imagem", {"details": {}})
    assert "Não peça reenvio" in _texto_para_a_ia("video", {"details": {}})


def _msg(autor, texto, tipo="texto"):
    return {"autor": autor, "texto": texto, "tipo": tipo}


def test_so_midia_olha_o_que_o_lead_escreveu_na_conversa_toda():
    conversa = [_msg("lead", "Meu filho tem autismo nível 2 e eu queria saber do benefício dele"),
                _msg("ia", "Que bom que você chamou! Quantos anos ele tem?")]
    conversa += [_msg("lead", "", "imagem") for _ in range(15)]
    assert suspeito.avaliar(conversa) is None
    # Sem o texto do caso, as mesmas 15 imagens soltas ainda disparam.
    assert suspeito.avaliar([_msg("lead", "", "imagem") for _ in range(15)]).motivo == "so_midia"


def test_so_midia_nao_dispara_com_fato_do_bpc_gravado():
    imagens = [_msg("lead", "", "imagem") for _ in range(5)]
    assert suspeito.avaliar(imagens).motivo == "so_midia"
    assert suspeito.avaliar(imagens, fatos={"condicao_saude": "autismo"}) is None


def test_espera_maior_quando_a_ultima_mensagem_e_midia():
    from app.canal.helena import Evento
    from app.pipeline import Atendimento as Pipeline

    class Config:
        espera_padrao_s, espera_minima_s, espera_maxima_s, segundos_por_letra = 40.0, 15.0, 90.0, 0.5

    class Esc:
        config = {}

    class Lead:
        telefone = "5511999990000"

    falso = object.__new__(Pipeline)
    falso.config = Config()
    foto = falso._tempo_de_espera(Esc(), None, Lead(), Evento("lead", tipo="imagem", texto="laudo"))
    texto = falso._tempo_de_espera(Esc(), None, Lead(), Evento("lead", tipo="texto", texto="laudo"))
    assert foto == 60.0 and texto == 15.0          # a foto com legenda curta não abre outro turno 20 s depois


async def test_ia_que_avalia_o_documento_depois_da_imagem_recebe_correcao():
    _, saida = await turno_com([IMAGEM_LIDA], resposta_da_ia="Analisei o laudo e está completo! Quantos anos ele tem?")
    assert "avaliou_documento" in codigos(saida)


async def test_a_mesma_resposta_depois_de_texto_nao_recebe_a_trava():
    _, saida = await turno_com(["meu filho tem laudo"], resposta_da_ia="Analisei o laudo e está completo! Quantos anos ele tem?")
    assert "avaliou_documento" not in codigos(saida)


# ============================================================================ 2. regras de mídia em texto
def test_regras_de_documento_recebido():
    assert "Recebi aqui!" in catalogo.REGRAS_NAO_INVENTAR and 'nunca "analisei"' in catalogo.REGRAS_NAO_INVENTAR
    assert "obrigada" not in catalogo.REGRAS_NAO_INVENTAR.lower()
    assert "pelo que o lead DISSE, nunca pela imagem" in catalogo.REGRA_BPC
    assert "laudo nenhum impede" not in catalogo.REGRA_BPC


async def test_sistema_do_sdr_da_maternidade_traz_o_ultrassom():
    modelo, _ = await turno_com(["oi"], prod=SM, resposta_da_ia="Oi! Você está grávida ou o bebê já nasceu?")
    assert "Ultrassom" in sistemas(modelo)[0]


# ============================================================================ 3. follow-up
def _config_com(**extra):
    return {"ativo": True, "passos": [{"apos_horas": 1, "modo": "texto", "texto": "Oi {nome}!"}], **extra}


def test_texto_fixo_com_promessa_e_recusado_ao_salvar():
    with pytest.raises(regras.ErroConfig) as erro:
        regras.validar({"ativo": True, "passos": [{"apos_horas": 1, "modo": "texto",
                                                   "texto": "Oi! Não perca a chance de garantir seu retroativo."}]})
    assert "garanti" in str(erro.value)
    with pytest.raises(regras.ErroConfig):
        regras.validar(_config_com(prompt="Diga que a agenda cheia acaba hoje."))
    with pytest.raises(regras.ErroConfig):
        regras.validar(_config_com(por_etapa={"closer": "Lembre que são 30% só no fim."}))
    assert regras.validar(_config_com())["passos"][0]["texto"] == "Oi {nome}!"


def test_retomada_que_cita_fala_que_o_lead_nao_disse_vai_para_a_reserva():
    historico = [{"autor": "lead", "texto": "Quero falar com um especialista em BPC"},
                 {"autor": "ia", "texto": "Oi! Quantos anos tem a pessoa que vai receber?"}]
    assert agente_fu.retomada_insegura(["Oi! Você comentou que seu filho tem autismo. Podemos seguir?"], historico)
    historico.append({"autor": "lead", "texto": "meu filho tem autismo"})
    assert agente_fu.retomada_insegura(["Oi! Você comentou que seu filho tem autismo. Podemos seguir?"], historico) is None
    assert agente_fu.retomada_insegura(["Não perca o retroativo! Vamos seguir?"], historico)


def test_guia_do_follow_up_nao_envia_para_recusa():
    assert '"deixa quieto"' in agente_fu.GUIA_DAS_FUNCOES and '"não quero mais"' in agente_fu.GUIA_DAS_FUNCOES
    assert "inativo" in agente_fu.GUIA_DAS_FUNCOES
    assert "nunca \"você comentou\"" in agente_fu.REGRAS_DA_MENSAGEM
    decisao = agente_fu.ler_decisao({"funcao": "nao_enviar", "horas": None, "motivo": "recusou: deixa quieto",
                                     "orientacao": ""})
    assert decisao.funcao == "nao_enviar"


def test_horario_dito_agenda_esse_horario_no_expediente():
    agora = datetime(2026, 11, 30, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
    decisao = agente_fu.Decisao("adiar_followup", 3, "pediu depois", decidiu=True)
    quando = agente_fu.adiar_para(decisao, "me chama depois das 18", agora)
    assert (quando.hour, quando.minute, quando.date()) == (18, 0, agora.date())
    config = regras.Config.de({"ativo": True, "horario": {"inicio": 8, "fim": 20, "dias": [0, 1, 2, 3, 4, 5]}})
    assert regras.ajustar_ao_horario(quando, config).hour == 18
    # Sem horário dito, valem as horas do agente.
    assert agente_fu.adiar_para(decisao, "to no trabalho", agora) == agora + timedelta(hours=3)


def test_luto_na_ultima_fala_adia_168_horas():
    assert agente_fu.luto_na_fala("minha mãe faleceu ontem")
    assert not agente_fu.luto_na_fala("tenho direito a pensão por morte?")
    assert agente_fu.horas_do_luto({"config_agente": {}}) == 168
    assert agente_fu.horas_do_luto({"config_agente": {"variables": {"DIAS PAUSA LUTO": "3"}}}) == 72
    agora = datetime(2026, 11, 30, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
    luto = agente_fu.Decisao("adiar_followup", 168, agente_fu.MOTIVO_LUTO, decidiu=True)
    assert agente_fu.adiar_para(luto, "minha mãe faleceu às 13h", agora) == agora + timedelta(hours=168)


async def test_sem_linha_de_agendamento_a_resposta_nao_marca_hora():
    _, saida = await turno_com(["agora não posso"], resposta_da_ia=[
        resposta("Combinado! Te chamo amanhã às 9h. Pode ser?"), resposta("Combinado! Fico no aguardo por aqui.")])
    assert "hora_de_retomada" in codigos(saida)
    assert textos(saida) == ["Combinado! Fico no aguardo por aqui."]


# ============================================================================ 4. áudio que não dá para ouvir
MIDIAS = {"grupo familiar": {"url": AUDIO, "texto_alternativo": "Conta todo mundo que mora com ele, como pai, mãe e "
                                                                "irmãos solteiros."}}
ROTEIRO = "Mande o áudio [[audio:Grupo Familiar]] e pergunte quantas pessoas moram na casa."


async def test_nao_pode_ouvir_agora_troca_o_audio_pelo_texto():
    modelo, saida = await turno_com(["to no trabalho, não posso ouvir agora"], instrucao=ROTEIRO, midias_roteiro=MIDIAS,
                                    resposta_da_ia=resposta(AUDIO, "Quantas pessoas moram com ele?"))
    assert saida.fatos_depois.get(turno.MARCA_AUDIO_INDISPONIVEL) is True
    assert AUDIO not in sistemas(modelo)[0] and "Conta todo mundo que mora com ele" in sistemas(modelo)[0]
    assert not any(m["tipo"] == "midia" for m in saida.mensagens)
    assert "Conta todo mundo que mora com ele, como pai, mãe e irmãos solteiros." in textos(saida)


async def test_pode_mandar_audio_tira_a_marca():
    modelo, saida = await turno_com(["pode mandar áudio agora"], instrucao=ROTEIRO, midias_roteiro=MIDIAS,
                                    fatos={turno.MARCA_AUDIO_INDISPONIVEL: True},
                                    resposta_da_ia=resposta(AUDIO, "Quantas pessoas moram com ele?"))
    assert saida.fatos_depois.get(turno.MARCA_AUDIO_INDISPONIVEL) is False
    assert AUDIO in sistemas(modelo)[0] and any(m["tipo"] == "midia" for m in saida.mensagens)


async def test_filho_surdo_nao_e_deficiencia_auditiva_do_lead():
    _, saida = await turno_com(["meu filho é surdo"], extracao=extrai(sinais_=["deficiencia_auditiva"]))
    assert "deficiencia_auditiva" not in saida.sinais and not saida.fatos_depois.get(turno.MARCA_SO_TEXTO)
    assert "sinal_recusado" in tipos(saida)
    _, propria = await turno_com(["sou surda, não escuto áudio"], extracao=extrai(sinais_=["deficiencia_auditiva"]))
    assert propria.fatos_depois.get(turno.MARCA_SO_TEXTO) is True


async def test_audio_que_nao_abriu_nao_e_reenviado():
    historico = [{"autor": "você", "texto": f"[mídia enviada: {AUDIO}]"},
                 {"autor": "você", "texto": "Quantas pessoas moram com ele?"}]
    resposta_ia = resposta(AUDIO, "Conta todo mundo que mora com ele. Quantas pessoas são?")
    modelo, saida = await turno_com(["não abriu o áudio"], instrucao=ROTEIRO, midias_roteiro=MIDIAS, historico=historico,
                                    resposta_da_ia=[resposta_ia, resposta_ia])
    assert "midia_repetida" in codigos(saida) and not any(m["tipo"] == "midia" for m in saida.mensagens)
    assert any("Quantas pessoas são?" in t for t in textos(saida))
    assert saida.fatos_depois.get(turno.MARCA_AUDIO_COM_TEXTO) is True
    assert turno.LINHA_AUDIO_NAO_ABRIU in conteudos(modelo)[0]


def test_texto_alternativo_no_marcador_e_modo_junto():
    texto = catalogo.com_midias_do_roteiro("[[audio:Grupo|Quem mora com ele?]]", {"grupo": AUDIO}, "junto")
    assert texto.startswith(AUDIO) and "Quem mora com ele?" in texto
    assert catalogo.com_midias_do_roteiro("[[audio:Grupo]]", {"grupo": AUDIO}, "texto") == ""
    assert catalogo.com_midias_do_roteiro("[[audio:Grupo]]", {"grupo": AUDIO}) == AUDIO


# ============================================================================ 5. outro assunto jurídico
def test_fora_do_tema_nao_conta_outro_assunto_juridico():
    descricao = produtos.DESCRICAO_INTENCOES_BASE["fora_do_tema"]
    nao_contam = descricao.split("NÃO contam")[1]
    assert "outro assunto jurídico" in nao_contam and "FAZER empréstimo" in descricao.split("NÃO contam")[0]
    # Enxuto (29/11): outro assunto jurídico virou situação (linha (sistema) quando o lead fala de outro assunto).
    assert "também olha isso" not in catalogo.REGRAS_CONVERSA + catalogo.REGRAS_DE_SITUACAO["outro_assunto"]
    assert "quando é o ÚNICO motivo do contato" in catalogo.REGRAS_DE_SITUACAO["outro_assunto"]


async def test_pensao_do_pai_nao_vira_pensao_por_morte():
    _, saida = await turno_com(["recebo pensão do pai dele"],
                               extracao=extrai(("recebe_beneficio", "pensao_morte", "recebo pensão do pai dele")))
    assert saida.fatos_depois.get("recebe_beneficio") != "pensao_morte"
    assert any(r.get("motivo") == "pensao_sem_morte" for r in saida.fatos_rejeitados)
    _, viuva = await turno_com(["recebo pensão por morte do meu marido"],
                               extracao=extrai(("recebe_beneficio", "pensao_morte", "recebo pensão por morte")))
    assert viuva.fatos_depois.get("recebe_beneficio") == "pensao_morte"


def test_areas_do_escritorio_vazia_some_do_sistema():
    def sistema(variaveis):
        return catalogo.montar_sistema(prompt="Roteiro.", nome_agente="Júlia", escritorio="Escritório Teste",
                                       conhecimento_texto="", regras=None, destinos=[], acoes=[], fatos_sistema={},
                                       papel="sdr", variaveis=variaveis)
    vazio = sistema({"NOME AGENTE": "Júlia", "NOME ESCRITORIO": "Escritório Teste"})
    # "campos {{ }}" do FORMATO é texto fixo (o que a IA nunca escreve); variável nenhuma pode sobrar.
    assert not VARIAVEL.search(vazio) and "Áreas que o escritório atende" not in vazio
    # Enxuto (29/11): a correção de identidade ("Aqui é ...") virou situação; a troca das variáveis nela está em
    # tests/test_regras_enxutas.py.
    cheio = sistema({"NOME AGENTE": "Júlia", "NOME ESCRITORIO": "Escritório Teste", "AREAS DO ESCRITORIO": "trabalhista"})
    assert "Áreas que o escritório atende além deste benefício (só diga que atende uma área se ela estiver aqui): " \
           "trabalhista" in cheio


# ============================================================================ 6. quem é você, origem da conversa
async def test_origem_pelo_lead_com_o_anuncio():
    historico = [{"autor": "lead", "texto": "Quero falar com um especialista em BPC"},
                 {"autor": "você", "texto": "Oi! Quantos anos ele tem?"}]
    modelo, _ = await turno_com(["quem te passou meu número?"], historico=historico,
                                resposta_da_ia="Aqui é a Júlia. Você chamou a gente aqui no WhatsApp. Quantos anos ele tem?")
    conteudo = conteudos(modelo)[0]
    assert "A conversa começou pelo lead" in conteudo and "texto do anúncio" in conteudo


async def test_origem_pelo_escritorio():
    historico = [{"autor": "você", "texto": "Oi! Aqui é a Júlia, do escritório. Podemos falar do benefício?"}]
    modelo, _ = await turno_com(["como conseguiram meu contato?"], historico=historico,
                                resposta_da_ia="Aqui é a Júlia, do escritório. Podemos seguir?")
    assert "retorno de um contato" in conteudos(modelo)[0]


def test_regras_de_identidade():
    # Enxuto (29/11): situação identidade (linha (sistema) quando o lead chama de doutor(a), pede o advogado etc.).
    identidade = catalogo.REGRAS_DE_SITUACAO["identidade"]
    assert "Aqui é {{NOME AGENTE}}" in identidade and "Sou a {{NOME AGENTE}}" not in identidade + catalogo.REGRAS_CONVERSA


# ============================================================================ 7. quem fala por outra pessoa
def test_acidentado_nome_e_texto_e_guias():
    assert aa.validar_valor("acidentado_nome", "Carlos") == "Carlos"
    assert AUX.validar_valor("acidentado_nome", "Carlos") == "Carlos"
    assert "nome é sempre de quem escreve" in extrator.REGRAS_GERAIS
    assert "nome é sempre de quem escreve" in AUX.guia_do_extrator()
    # Enxuto (29/11): situação fala_por_outro.
    assert "na verdade sou eu" in catalogo.REGRAS_DE_SITUACAO["fala_por_outro"].lower()
    assert "mandar um oi neste mesmo número" in catalogo.REGRAS_DE_SITUACAO["fala_por_outro"]


# ============================================================================ 8. golpe, dado bancário
async def test_dado_bancario_omitido_antes_de_tudo():
    modelo, saida = await turno_com(["minha agência 1234 conta 56789-0 pra cair o auxílio"])
    assert turno.MASCARA_BANCARIA in conteudos(modelo, "extrator")[0]
    assert "56789" not in conteudos(modelo)[0] and "56789" not in str(saida.eventos)
    assert "dado_bancario_no_chat" in tipos(saida)


def test_cpf_nao_e_mascarado():
    assert turno.mascarar_dado_bancario("meu cpf é 123.456.789-09") == "meu cpf é 123.456.789-09"
    chave = "minha chave 1b4e28ba-2fa1-11d2-883f-0016d3cca427"
    assert turno.mascarar_dado_bancario(chave) == "minha chave " + turno.MASCARA_BANCARIA
    assert "alguém usando o nome do escritório" not in catalogo.REGRAS_CONVERSA


# ============================================================================ 9. laudo, horário e OAB do escritório
def test_variaveis_opcionais_do_escritorio():
    assert "{{APOIO PARA LAUDO}}" in catalogo.REGRAS_NAO_INVENTAR
    sistema = catalogo.montar_sistema(prompt="Roteiro.", nome_agente="Júlia", escritorio="Escritório Teste",
                                      conhecimento_texto="", regras=None, destinos=[], acoes=[], fatos_sistema={},
                                      papel="sdr")
    assert not VARIAVEL.search(sistema) and "Apoio para laudo do escritório" not in sistema
    # Enxuto (29/11): o texto padrão sem apoio para laudo está na situação pericia_e_laudo (entra quando se fala de laudo).
    assert "Quem faz o laudo é o médico que acompanha a pessoa" in catalogo.REGRAS_DE_SITUACAO["pericia_e_laudo"]
    assert catalogo.variaveis_sem_valor(["{{APOIO PARA LAUDO}} {{HORARIO DE ATENDIMENTO}} {{LINK CONSULTA OAB}} "
                                         "{{AREAS DO ESCRITORIO}}"], {}) == []
    com = catalogo.montar_sistema(prompt="Roteiro.", nome_agente="Júlia", escritorio="Escritório Teste",
                                  conhecimento_texto="", regras=None, destinos=[], acoes=[], fatos_sistema={}, papel="sdr",
                                  variaveis={"NOME AGENTE": "Júlia", "APOIO PARA LAUDO": "Clínica parceira X"})
    assert "Apoio para laudo do escritório (use exatamente assim): Clínica parceira X" in com


async def test_variaveis_opcionais_sem_evento_de_cadastro():
    _, saida = await turno_com(["oi"], instrucao="Roteiro. {{APOIO PARA LAUDO}} Qual o nome dele?")
    assert "variaveis_sem_valor" not in tipos(saida)


# ============================================================================ 10. regras gerais da conversa
def test_regras_gerais_da_conversa():
    regras_ = catalogo.REGRAS_CONVERSA
    assert "Pergunta de sim ou não fala de UMA coisa só" in regras_
    # Enxuto (29/11): escrita, luto e crise de saúde viraram situação (linha (sistema) só quando detectadas).
    assert "responda em português bem simples" in catalogo.REGRAS_DE_SITUACAO["escrita"]
    luto = catalogo.REGRAS_DE_SITUACAO["luto"].split("alguém próximo morreu")[1]
    crise = catalogo.REGRAS_DE_SITUACAO["crise_de_saude"].split("crise de saúde agora")[1]
    assert "é só me chamar aqui" in luto and "é só me chamar aqui" in crise
    assert "ligação" not in luto + crise and "vídeo" not in luto + crise
    assert "Estrangeiro que mora no Brasil pode pedir o BPC" in catalogo.REGRA_BPC


def test_resposta_de_luto_e_convite():
    mensagens = [{"tipo": "texto", "texto": "Sinto muito pela sua perda. Fica à vontade: quando quiser seguir, é só me "
                                            "chamar aqui."}]
    assert not turno._sem_pergunta_no_fim(mensagens, "sdr", "", "", {}, ["minha mãe faleceu"])


# ============================================================================ 11. direito, perícia e promessa
def test_regras_de_direito_e_pericia():
    assert "Pra te responder com segurança" in catalogo.REGRAS_CONVERSA
    assert "orientação médica nem de perícia" in catalogo.REGRAS_NAO_INVENTAR


def test_boas_chances_continua_so_no_closer():
    from app.cerebro import travas
    assert any("boas chances" in p for p in travas.PERMITIDAS_NO_CLOSER)


# ============================================================================ 12. fato só da imagem, nome do áudio
async def test_fato_que_desqualifica_so_da_imagem_e_rejeitado():
    modelo, saida = await turno_com([IMAGEM_LIDA], prod=AUX,
                                    extracao=extrai(("aposentado", "sim", "aposentadoria por invalidez")),
                                    resposta_da_ia="Recebi aqui! Pela foto, você recebe aposentadoria hoje, é isso?")
    assert saida.fatos_depois.get("aposentado") != "sim"
    assert any(r.get("motivo") == "so_da_imagem" for r in saida.fatos_rejeitados)
    assert "Pela imagem parece que a pessoa é aposentada" in conteudos(modelo)[0]


async def test_o_mesmo_fato_dito_em_texto_e_aceito():
    _, saida = await turno_com(["sou aposentado por invalidez"], prod=AUX,
                               historico=[{"autor": "você", "texto": "Você é aposentado?"}],
                               extracao=extrai(("aposentado", "sim", "sou aposentado por invalidez")),
                               resposta_da_ia="Entendi. Você recebe a aposentadoria hoje?")
    assert saida.fatos_depois.get("aposentado") == "sim"


async def test_nome_dito_so_no_audio_nao_vai_para_o_cumprimento():
    fala = "meu nome é Carla e eu caí da moto"
    _, saida = await turno_com([fala], novas_de_audio=[fala], extracao=extrai(("nome", "Carla", "Carla")))
    assert saida.fatos_depois.get("nome") == "Carla"
    assert turno._primeiro_nome(saida.fatos_depois) == ""
    _, escrito = await turno_com(["Carla"], fatos=dict(saida.fatos_depois))
    assert turno._primeiro_nome(escrito.fatos_depois) == "Carla"


async def test_audio_nao_ouvido_de_quem_nao_sabe_ler():
    marcador = "[O lead enviou um áudio que não foi possível ouvir. Peça com gentileza para ele escrever ou mandar de novo.]"
    historico = [{"autor": "lead", "texto": "não sei ler, manda áudio"}, {"autor": "você", "texto": "Claro! Pode me contar?"}]
    modelo, _ = await turno_com([marcador], historico=historico, resposta_da_ia="Pode mandar o áudio de novo?")
    assert turno.LINHA_AUDIO_DE_NOVO in conteudos(modelo)[0]


# ============================================================================ 13. coleta do contrato
def test_rg_igual_ao_cpf_nao_acusa_erro():
    brutos = {"nome": "Ana Souza Lima", "cpf": "529.982.247-25", "rg": "52998224725", "endereco": "Rua A", "numero": "10",
              "bairro": "Centro", "cidade": "Campinas", "estado": "SP", "cep": "13010-000", "estado_civil": "solteira",
              "profissao": "do lar"}
    _, erros = cdados.validar_dados(brutos, obrigatorios=cdados.OBRIGATORIOS_PADRAO + ("rg",))
    assert not [e for e in erros if e.campo == "rg"]
    assert "RG novo (Carteira de Identidade Nacional)" in catalogo.REGRA_COLETA


def test_so_um_momento_depois_da_desconfianca_nao_retoma_a_pergunta():
    dados = entrada(["isso é golpe?", "só um momento"],
                    historico=[{"autor": "você", "texto": "Quantos anos ele tem?"}])
    saida = turno.Saida()
    mensagens = [{"tipo": "texto", "texto": "Claro, fico no aguardo 😊"}]
    assert turno._com_a_pergunta_retomada(dados, saida, mensagens, "sdr", "", []) == mensagens


def test_numero_do_rg_nao_vira_cep():
    dados = entrada(["12345678"], etapa="contratos",
                    historico=[{"autor": "você", "texto": "Agora me passa o número do seu RG?"}])
    saida = turno.Saida()
    turno._cep_pelo_texto(dados, saida)
    assert not any(f.get("chave") == "cep" for f in saida.fatos_novos)


def test_claro_fico_no_aguardo_passa_como_convite():
    assert not turno._sem_pergunta_no_fim([{"tipo": "texto", "texto": "Claro, fico no aguardo 😊"}], "contratos", "", "",
                                          {}, ["só um momento"])


def _saida_com_telefone(valor):
    saida = turno.Saida()
    saida.fatos_novos.append({"chave": "telefone_contrato", "valor": valor, "trecho": valor, "fonte": "extrator"})
    saida.fatos_depois["telefone_contrato"] = valor
    return saida


def test_cpf_que_nao_conferiu_nao_vira_telefone_do_contrato():
    """07/12: a IA pediu o CPF, o lead mandou 11 dígitos que não conferiam e o número foi para o contrato como telefone."""
    dados = entrada(["15625848955"], etapa="contratos",
                    historico=[{"autor": "você", "texto": "Ótimo, Ana. Agora, por favor, me informe seu CPF para continuarmos."}])
    saida = _saida_com_telefone("15625848955")
    turno._telefone_sem_pedido(dados, saida)
    assert not saida.fatos_novos and "telefone_contrato" not in saida.fatos_depois


def test_telefone_pedido_ou_dito_continua():
    pedido = entrada(["31988887777"], etapa="contratos",
                     historico=[{"autor": "você", "texto": "Qual o seu telefone com DDD?"}])
    saida = _saida_com_telefone("31988887777")
    turno._telefone_sem_pedido(pedido, saida)
    assert saida.fatos_depois["telefone_contrato"] == "31988887777"
    dito = entrada(["meu whats é 31988887777"], etapa="contratos",
                   historico=[{"autor": "você", "texto": "Qual o seu e-mail?"}])
    saida = _saida_com_telefone("31988887777")
    turno._telefone_sem_pedido(dito, saida)
    assert saida.fatos_depois["telefone_contrato"] == "31988887777"


def test_fala_do_cpf_que_nao_conferiu_nao_culpa_o_sistema():
    assert "chegam trocados" not in turno.LINHA_CPF_NAO_CONFERIU


def test_renda_que_o_lead_disse_ser_so_dele_nao_e_perguntada_de_novo():
    """07/12 (BPC Autismo): "Somente eu, 1621" e a IA perguntou duas vezes se a renda era só dela."""
    dados = entrada(["somente eu"], historico=[
        {"autor": "você", "texto": "E dessas pessoas, quem trabalha ou recebe algum dinheiro por mês, mais ou menos?"},
        {"autor": "lead", "texto": "Somente eu, 1621"},
        {"autor": "você", "texto": "E esse valor de R$ 1.621 é só seu ou tem mais alguém com renda na casa?"}])
    saida = turno.Saida()
    saida.fatos_depois["renda_casa"] = "1621"
    assert turno._pergunta_de_quem_e_a_renda(["E essa renda de R$ 1.621 é só sua, certo?"], dados, saida)
    assert turno._pergunta_de_quem_e_a_renda(["E tem mais alguém com renda na casa?"], dados, saida)
    assert not turno._pergunta_de_quem_e_a_renda(["Você já tem advogado cuidando desse pedido?"], dados, saida)


def test_renda_sem_dizer_de_quem_ainda_pode_perguntar():
    dados = entrada(["1621"], historico=[{"autor": "você", "texto": "Quanto entra de renda na casa por mês?"}])
    saida = turno.Saida()
    saida.fatos_depois["renda_casa"] = "1621"
    assert not turno._pergunta_de_quem_e_a_renda(["Esse valor é só seu ou tem mais alguém com renda?"], dados, saida)


def test_numero_da_casa_respondido_so_com_o_numero_e_gravado():
    """07/12: "Qual o número da casa?" + "12" duas vezes, e a IA perguntou de novo."""
    pergunta = [{"autor": "você", "texto": "Achei aqui: Rua Petrínia Alves, no bairro Goiânia, em Belo Horizonte/MG. "
                                           "Qual o número da casa? Se tiver complemento (apto, bloco, fundos), me manda junto."}]
    for resposta, valor in (("12", "12"), ("nº 45B", "45B"), ("s/n", "S/N")):
        saida = turno.Saida()
        turno._numero_da_casa_pela_resposta(entrada([resposta], etapa="contratos", historico=pergunta), saida)
        assert saida.fatos_depois.get("numero_casa") == valor, resposta


def test_numero_solto_sem_a_pergunta_do_numero_nao_vira_numero_da_casa():
    saida = turno.Saida()
    turno._numero_da_casa_pela_resposta(entrada(["12"], etapa="sdr", historico=[
        {"autor": "você", "texto": "Quantos anos ele tem?"}]), saida)
    assert "numero_casa" not in saida.fatos_depois


class _ProdutoBpc:
    config = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


def _renda(novas, historico, fatos):
    dados = entrada(novas, historico=historico)
    saida = turno.Saida()
    saida.fatos_depois.update(fatos)
    turno._renda_total_pela_fala(dados, _ProdutoBpc(), saida)
    return saida.fatos_depois.get("renda_total_reais")


def test_renda_so_do_lead_vira_renda_total_e_a_faixa_qualifica():
    """07/12 (lead real): 3 pessoas, "Somente eu" e depois "1200". O extrator anotou só renda_casa e a IA disse "um
    pouco acima do limite" para R$ 400 por pessoa."""
    historico = [{"autor": "você", "texto": "Quem trabalha ou recebe algum dinheiro na casa?"},
                 {"autor": "lead", "texto": "Somente eu"},
                 {"autor": "você", "texto": "E quanto você recebe por mês, mais ou menos?"}]
    fatos = {"pessoas_na_casa": 3, "renda_casa": "1200"}
    assert _renda(["1200"], historico, fatos) == 1200
    fatos["renda_total_reais"] = 1200
    assert turno._faixa_da_renda_bpc(_ProdutoBpc(), fatos) == "qualifica"


def test_renda_com_formatos_e_um_salario():
    historico = [{"autor": "lead", "texto": "só eu trabalho"}]
    assert _renda(["x"], historico, {"pessoas_na_casa": 2, "renda_casa": "R$ 1.500,00"}) == 1500
    assert _renda(["x"], historico, {"pessoas_na_casa": 2, "renda_casa": "um salário mínimo"}) == 1621


def test_renda_sem_dizer_que_e_so_dele_ou_com_tio_fica_para_o_extrator():
    historico = [{"autor": "lead", "texto": "meu marido trabalha"}]
    assert _renda(["1200"], historico, {"pessoas_na_casa": 3, "renda_casa": "1200"}) is None
    tio = [{"autor": "lead", "texto": "somente eu"}]
    assert _renda(["1621"], tio, {"pessoas_na_casa": 2, "renda_casa": "1621", "beneficiario_relacao": "outro"}) is None
    bolsa = [{"autor": "lead", "texto": "somente eu, e o bolsa família"}]
    assert _renda(["600"], bolsa, {"pessoas_na_casa": 2, "renda_casa": "600"}) is None


def test_fala_de_limite_e_barrada():
    assert turno._FALA_DE_LIMITE.search(turno.normalizar_texto("A conta fica um pouco acima do limite para o BPC."))
    assert turno._FALA_DE_LIMITE.search(turno.normalizar_texto("Passa do limite de renda, infelizmente."))
    assert not turno._FALA_DE_LIMITE.search(turno.normalizar_texto("Quantas pessoas moram na casa?"))


def test_palavra_com_letra_faltando_e_achada():
    """07/12: "O benefcio seria para o seu filho(a), para voc ou para outra pessoa da famlia?"."""
    achadas = {p.group(0) for p in turno._PALAVRA_SEM_ACENTO.finditer(
        "O benefcio seria para o seu filho(a), para voc ou para outra pessoa da famlia?")}
    assert achadas == {"benefcio", "voc", "famlia"}
    certo = ("O benefício seria para o seu filho(a), para você ou para outra pessoa da família? Também preciso do "
             "número, da criança, da perícia e da análise. Pois no momento, alguma vez, sim senhor.")
    assert not turno._PALAVRA_SEM_ACENTO.search(certo)


def test_pergunta_de_gastos_e_achada():
    assert turno._PERGUNTA_DE_GASTOS.search(turno.normalizar_texto("Vocês têm gastos fixos com terapias?"))
    assert not turno._PERGUNTA_DE_GASTOS.search(turno.normalizar_texto("Você já tem advogado?"))


def test_crianca_que_mora_com_o_tio_vai_para_analise():
    """07/12: "Meu sobrinho" + "Eles moram com você ou com a mãe/pai?" + "comigo" virou contrato com o tio assinando."""
    dados = entrada(["comigo"], historico=[{"autor": "você", "texto": "Eles moram com você ou com a mãe/pai?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "outro", "beneficiario_idade": 13,
                               "moradores_fora_do_grupo": "comigo"})
    saida.fatos_novos.append({"chave": "moradores_fora_do_grupo", "valor": "comigo", "trecho": "comigo"})
    turno._crianca_mora_com_pela_resposta(dados, saida)
    assert saida.fatos_depois["crianca_mora_com"] == "quem_fala"
    assert "moradores_fora_do_grupo" not in saida.fatos_depois
    assert turno._crianca_longe_dos_pais(saida.fatos_depois)


def test_crianca_que_mora_com_a_mae_segue():
    dados = entrada(["com a mãe dele"], historico=[{"autor": "você", "texto": "Ele mora com você ou com a mãe/o pai?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "outro", "beneficiario_idade": 8})
    turno._crianca_mora_com_pela_resposta(dados, saida)
    assert saida.fatos_depois["crianca_mora_com"] == "mae_pai"
    assert not turno._crianca_longe_dos_pais(saida.fatos_depois)


def test_frase_proibida_do_bpc():
    for fala in ("O alcoolismo sozinho não garante o benefício.", "Por si só, isso não dá direito.",
                 "TDAH não é deficiência para o INSS.", "Ele não se enquadra no BPC."):
        assert turno._FRASE_PROIBIDA_BPC.search(turno.normalizar_texto(fala)), fala
    assert not turno._FRASE_PROIBIDA_BPC.search(turno.normalizar_texto("Quem decide é o INSS, e a gente cuida de tudo."))


def test_pedido_de_ajuda_por_dependencia_e_detectado():
    padrao = dict(turno._SITUACOES)["dependencia_e_pedido_de_ajuda"]
    assert padrao.search(turno.normalizar_texto("bebo há muitos anos, uso drogas, não consigo parar"))
    assert padrao.search(turno.normalizar_texto("não estou muito interessado no benefício, preciso é de ajuda"))
    assert not padrao.search(turno.normalizar_texto("preciso de ajuda com o benefício do meu filho"))
    assert "dependencia_e_pedido_de_ajuda" in turno.catalogo.REGRAS_DE_SITUACAO if hasattr(turno, "catalogo") else True


def test_adulto_so_com_hiv_ou_dependencia_no_bpc_autismo_e_desqualificado():
    """Decisão do dono (07/12, Maria Elena): filho de 48 anos com HIV e alcoolismo → desqualifica."""
    assert turno._adulto_so_hiv_ou_dependencia(_ProdutoBpc(), {"beneficiario_idade": 48,
                                                              "condicao_saude": "HIV e dependência química"})
    assert turno._adulto_so_hiv_ou_dependencia(_ProdutoBpc(), {"beneficiario_idade": 30, "condicao_saude": "alcoolismo"})


def test_crianca_com_hiv_ou_adulto_com_autismo_segue():
    assert not turno._adulto_so_hiv_ou_dependencia(_ProdutoBpc(), {"beneficiario_idade": 12, "condicao_saude": "HIV"})
    assert not turno._adulto_so_hiv_ou_dependencia(_ProdutoBpc(), {"beneficiario_idade": 20,
                                                                  "condicao_saude": "autismo e uso de drogas"})


def test_letras_soltas_depois_de_pergunta_pedem_explicacao():
    """07/12 (lead real): "H" e "AHV" (a mãe tentando escrever HIV) depois da pergunta de saúde."""
    for msg in ("H", "AHV"):
        dados = entrada([msg], historico=[{"autor": "você", "texto": "Ele tem alguma outra condição de saúde?"}])
        r = turno._sem_conteudo(dados, _ProdutoBpc(), turno.Saida(), primeira=False)
        assert "não entendi" in r.get("linha", "").lower(), msg
    risada = entrada(["kkk"], historico=[{"autor": "você", "texto": "Ele tem alguma outra condição de saúde?"}])
    assert "linha" not in turno._sem_conteudo(risada, _ProdutoBpc(), turno.Saida(), primeira=False)


def test_explicacao_repetida_da_ultima_resposta_e_barrada():
    """07/12: a explicação do BPC saiu igual às 17:35 e às 17:39 (com a pergunta diferente)."""
    explicacao = ("O BPC é um benefício assistencial de 1 salário mínimo por mês para pessoas com deficiência ou condição "
                  "de saúde de longo prazo que limite o dia a dia, como autismo, TDAH, TOD, entre outras.")
    dados = entrada(["Meu filho é portador do A H V"], historico=[
        {"autor": "você", "texto": explicacao},
        {"autor": "você", "texto": "Ele não recebe nenhum benefício do INSS hoje, certo?"}])
    assert turno._baloes_ja_enviados(dados, [explicacao, "E na família, tem alguém com 65 anos?"], {}) == [explicacao]


def test_tio_com_a_guarda_segue_normal():
    """Decisão do dono (07/12, lead real): o tio tem a guarda do sobrinho de 16 anos. Quem tem a guarda é o responsável:
    segue a triagem e passa para o Closer, sem ir para a equipe."""
    dados = entrada(["Eu"], historico=[{"autor": "você", "texto": "Perfeito, Lucas. E quem tem a guarda do Miguel hoje?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "outro", "beneficiario_idade": 16, "crianca_mora_com": "quem_fala"})
    assert turno._crianca_longe_dos_pais(saida.fatos_depois)
    turno._guarda_pela_resposta(dados, saida)
    assert saida.fatos_depois["guarda_com_quem_fala"] == "sim"
    assert not turno._crianca_longe_dos_pais(saida.fatos_depois)


def test_guarda_da_mae_nao_libera():
    dados = entrada(["a mãe dele"], historico=[{"autor": "você", "texto": "E quem tem a guarda do Miguel hoje?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "outro", "beneficiario_idade": 16, "crianca_mora_com": "quem_fala"})
    turno._guarda_pela_resposta(dados, saida)
    assert saida.fatos_depois["guarda_com_quem_fala"] == "nao"
    assert turno._crianca_longe_dos_pais(saida.fatos_depois)


def test_numero_com_palavra_vale_para_pessoas_na_casa():
    """Varredura de 07/12 (lead 6d65aaf2): a correção "e 8 pessoas" foi recusada e ficou 6."""
    from app.cerebro import catalogo
    assert catalogo._validar_pela_regra("int:1-30", "8 pessoas") == 8
    assert catalogo._validar_pela_regra("int:1-30", "e 8") == 8
    assert catalogo._validar_pela_regra("int:1-30", "8.0") == 8
    assert catalogo._validar_pela_regra("int:1-30", "6 ou 8") is None
    assert catalogo._validar_pela_regra("int:1-30", "muitas") is None


def test_equipe_que_ja_falou_tira_a_apresentacao():
    """Varredura de 07/12 (lead 0b4c1e7b): a equipe atendia havia 1 h e a 1ª resposta da IA saiu com o vídeo de recepção."""
    dados = entrada(["oi"], historico=[{"autor": "atendente", "texto": "Boa tarde, aqui é a Ana do escritório."}])
    assert turno._apresentacao_faltando(dados, ["Me conta, para quem seria o benefício?"], False, "sdr",
                                        "Olá! Sou a Júlia do escritório") is None


def test_ninguem_a_quem_mora_na_casa_nao_e_renda_zero():
    """08/12 (lead real, Wesley): "Ninguém" a "quem mais mora com você?" virou renda zero e o caso foi para o Closer sem
    a renda nem o benefício perguntados."""
    dados = entrada(["Ninguem"], historico=[{"autor": "você", "texto": "Wesley, quem mais mora com você na casa?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"beneficiario_relacao": "proprio", "beneficiario_idade": 42, "pessoas_na_casa": 1})
    turno._renda_total_pela_fala(dados, _ProdutoBpc(), saida)
    assert saida.fatos_depois.get("renda_total_reais") in (None, "")


def test_ninguem_a_pergunta_de_renda_segue_zero():
    dados = entrada(["ninguém trabalha"], historico=[
        {"autor": "você", "texto": "E na sua casa, quem trabalha ou recebe algum dinheiro por mês?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"pessoas_na_casa": 3, "renda_casa": "nenhuma"})
    turno._renda_total_pela_fala(dados, _ProdutoBpc(), saida)
    assert saida.fatos_depois.get("renda_total_reais") == 0


def test_so_bolsa_familia_a_pergunta_de_renda_e_renda_zero():
    """08/12 (lead real, Karina): "Só Bolsa família" e a IA perguntou gastos duas vezes."""
    dados = entrada(["Só Bolsa família"], historico=[
        {"autor": "você", "texto": "E na sua casa, quem trabalha ou recebe algum dinheiro por mês?"},
        {"autor": "lead", "texto": "Eu RECEBO Bolsa família"},
        {"autor": "você", "texto": "O Bolsa Família não conta como renda para o BPC. E quem trabalha ou recebe dinheiro?"}])
    saida = turno.Saida()
    saida.fatos_depois.update({"pessoas_na_casa": 2})
    turno._renda_total_pela_fala(dados, _ProdutoBpc(), saida)
    assert saida.fatos_depois.get("renda_total_reais") == 0
    assert turno._faixa_da_renda_bpc(_ProdutoBpc(), saida.fatos_depois) == "qualifica"


def test_bpc_nao_passa_ao_closer_sem_beneficio_e_renda():
    """08/12 (lead real, Wesley): foi para o Closer sem a renda nem o benefício do INSS perguntados. Vale nos 3 BPC."""
    from app.cerebro import catalogo
    for slug in ("bpc-loas-autismo-v2", "bpc-loas-geral-v2", "bpc-loas-idoso-v2"):
        class P:
            config = {"catalogo": {"slug": slug}}
        faltam = turno._falta_antes_do_closer_bpc(P(), {"beneficiario_idade": 42, "pessoas_na_casa": 1,
                                                        "tem_advogado_no_caso": "nao"})
        assert len(faltam) == 2, slug
        assert not turno._falta_antes_do_closer_bpc(P(), {"recebe_beneficio": "nenhum", "renda_total_reais": 0, "tem_advogado_no_caso": "nao"})
        assert not turno._falta_antes_do_closer_bpc(P(), {"recebe_beneficio": "nenhum", "renda_casa": "não sei", "tem_advogado_no_caso": "nao"})


def test_quatro_pedidos_numa_frase_contam_como_quatro_perguntas():
    """08/12 (lead real, Adriana): quatro pedidos numa frase, sem "?"."""
    texto = ("Entendi, obrigada por compartilhar, Adriana. Para avaliarmos o seu caso, precisamos saber: qual a sua "
             "idade, quantas pessoas moram na sua casa, se você recebe Bolsa Família e se já tem laudo ou prontuário do "
             "CAPS que comprove o tratamento.")
    assert turno._perguntas_juntas([texto], "", False) >= 3
    assert turno._perguntas_juntas(["E na sua casa, quem trabalha ou recebe algum dinheiro por mês, e mais ou menos "
                                    "quanto cada um recebe?"], "", False) == 1
