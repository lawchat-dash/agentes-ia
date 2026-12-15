"""Motor (enxuto, 29/11): as regras gerais do motor cabem em 8 mil caracteres por turno; a regra de situação rara só entra
no conteúdo do turno, como linha "(sistema)", quando o motor detecta a situação; e as travas novas da sessão BPc (mesma
pergunta seguida, última mensagem que não responde à pergunta)."""
from __future__ import annotations

import pytest

from app import midia
from app.cerebro import catalogo, turno
from tests.test_noite_motor_4 import BPC, SM, codigos, conteudos, entrada, produto, resposta, turno_com

AA = produto("auxilio-acidente-v2")
PAPEIS = ("sdr", "periododegraca", "closer", "contratos", "assinatura", "desqualificado")
# O pior caso de cada papel: calculadora (SDR e Período de Graça), contrato com zapsign e CEP, mensagem de entrada,
# passagem para o Desqualificado e mídia no roteiro.
FERRAMENTAS = {"sdr": {"calculadora": True}, "periododegraca": {"calculadora": True},
               "contratos": {"acoes": ["zapsign", "buscar_cep"]}, "assinatura": {"acoes": ["zapsign"]}}
# 10/12: as regras que estavam coladas no fim dos roteiros (≈6 mil caracteres por SDR do Auxílio) vieram para o motor,
# curtas (≈2,2 mil): o turno fica menor, mas a parte do motor cresce. O teto acompanha.
TETO = 10000


@pytest.mark.parametrize("familia", catalogo.FAMILIAS)
@pytest.mark.parametrize("papel", PAPEIS)
def test_regras_do_motor_cabem_no_teto(papel, familia):
    papeis = {papel: {"mensagem_troca": "Oi! Agora vou seguir com você por aqui, tudo bem?"}}
    for ferramentas in ({}, FERRAMENTAS.get(papel, {})):
        regras = catalogo.regras_do_motor(papel, ferramentas, ["closer", "desqualificado"], papeis, com_midia=True,
                                          familia=familia)
        assert len(regras) <= TETO, (papel, familia, len(regras))


def test_situacoes_sao_blocos_editaveis_e_nao_entram_no_texto_fixo():
    chaves = {b["chave"] for b in catalogo.blocos_do_sistema()}
    regras = catalogo.regras_do_motor("sdr", {}, ["closer", "desqualificado"], familia="bpc_infantil")
    for chave, texto in catalogo.REGRAS_DE_SITUACAO.items():
        assert f"situacao_{chave}" in chaves
        assert texto not in regras


def _linhas(novas, prod=BPC, **kwargs):
    return "\n".join(turno._linhas_de_situacao(entrada(novas, prod=prod, **kwargs), prod, "sdr"))


@pytest.mark.parametrize("fala, chave", [
    ("minha mãe faleceu semana passada", "luto"),
    ("tô no hospital agora com ele", "crise_de_saude"),
    ("vocês fazem empréstimo consignado?", "outro_assunto"),
    ("ela recebe pensão", "pensao_e_beneficio_da_casa"),
    ("você é a doutora?", "identidade"),
    ("me mandaram esse pix pra liberar o auxílio", "golpe_e_dinheiro"),
    ("paguei a taxa pra outro advogado e ele sumiu", "contratou_outro"),
    ("já dei entrada no INSS e tá em análise", "pedido_em_andamento_bpc"),     # 14/12: no BPC (produto padrão daqui) entra a versão própria
    ("vocês são um bando de golpistas", "insulto"),
    ("que voz linda a sua", "elogio"),
    ("vou ver com meu marido e te falo", "recusa_e_adiamento"),
    ("o que eu falo na perícia?", "pericia_e_laudo"),
    ("desculpa a minha escrita", "escrita"),
    ("desculpa a demora", "demora"),
    ("só um momento", "espera"),
    ("sim", "respostas_curtas"),
    ("👍", "respostas_curtas"),
    ("é pra minha mãe", "fala_por_outro"),
    ("ela tem laudo sim", "laudo_bpc"),
    ("[O lead enviou uma imagem: laudo]", "documento_recebido"),
])
def test_cada_situacao_entra_pelo_detector(fala, chave):
    texto = catalogo.REGRAS_DE_SITUACAO[chave]
    linhas = _linhas([fala])
    # A identidade tem variáveis do escritório: a linha entra com elas trocadas.
    esperado = catalogo.preencher_variaveis(texto, {"NOME AGENTE": "Júlia", "NOME ESCRITORIO": "Escritório Teste"})[0]
    assert "(sistema) " + esperado in linhas, (fala, chave)


def test_conversa_comum_nao_traz_situacao():
    assert _linhas(["meu filho tem 7 anos e é autista, mora comigo e com o pai"]) == ""
    assert "fala_por_outro" not in _linhas(["ele tem 7 anos"]) and _linhas(["ele tem 7 anos e estuda"]) == ""


def test_identidade_com_as_variaveis_do_escritorio():
    linhas = _linhas(["você é a doutora?"])
    assert "Aqui é Júlia, da equipe do escritório Escritório Teste" in linhas and "{{" not in linhas


def test_situacoes_por_familia_audio_e_encaminhada():
    assert "laudo_bpc" not in _linhas(["ela tem laudo sim"], prod=SM)
    assert catalogo.REGRAS_DE_SITUACAO["laudo_bpc"] not in _linhas(["ela tem laudo sim"], prod=SM)
    aa = _linhas(["meu filho caiu da moto"], prod=AA, fatos={"acidentado_nome": "Carlos"})
    assert catalogo.REGRAS_DE_SITUACAO["fala_por_outro_aa"] in aa
    audio = _linhas(["trabalhei fichada 3 anos"], novas_de_audio=["trabalhei fichada 3 anos"])
    assert catalogo.REGRAS_DE_SITUACAO["audio_do_lead"] in audio
    encaminhada = midia.AUDIO_ENCAMINHADO.format(texto="o advogado disse que dá direito")
    assert catalogo.REGRAS_DE_SITUACAO["fala_encaminhada"] in _linhas([encaminhada])


def test_quem_fala_por_outro_vale_a_conversa_toda():
    historico = [{"autor": "lead", "texto": "é pra minha mãe"}, {"autor": "você", "texto": "Quantos anos ela tem?"}]
    assert catalogo.REGRAS_DE_SITUACAO["fala_por_outro"] in _linhas(["70 anos"], historico=historico)


async def test_situacao_chega_ao_modelo_no_conteudo_e_o_texto_editado_vale():
    modelo, _ = await turno_com(["minha mãe faleceu semana passada"])
    assert "(sistema) " + catalogo.REGRAS_DE_SITUACAO["luto"] in conteudos(modelo)[0]
    prod = produto(catalogo={"papeis": BPC.config["catalogo"]["papeis"], "slug": "bpc-loas-autismo-v2",
                             "portao_de_fatos": False, "regras_sistema": {"situacao_luto": "LUTO DO PRODUTO X."}})
    modelo, _ = await turno_com(["minha mãe faleceu"], prod=prod)
    assert "(sistema) LUTO DO PRODUTO X." in conteudos(modelo)[0]


def test_decisoes_do_dono_no_texto():
    assert "Honorários: números só do Closer em diante, pelo card" in catalogo.REGRAS_CONVERSA
    assert "só paga se o benefício for aprovado" in catalogo.REGRAS_CONVERSA
    assert "Não ofereça ligação, reunião nem chamada de vídeo" in catalogo.REGRAS_CONVERSA
    assert "não diga o valor" in catalogo.REGRA_SALARIO_MATERNIDADE and "178" not in catalogo.REGRA_SALARIO_MATERNIDADE
    todas = " ".join([catalogo.REGRAS_CONVERSA, catalogo.REGRAS_NAO_INVENTAR, *catalogo.REGRAS_DE_SITUACAO.values()])
    assert "videochamada" not in todas.replace("quer_videochamada", "")


# ---------------------------------------------------------------- sessão BPc (v3): a mesma pergunta seguida
P = "Na época você trabalhava de carteira assinada?"


def test_pergunta_igual_seguida():
    historico = [{"autor": "você", "texto": "Certo. " + P}]
    assert turno._pergunta_igual_seguida(entrada(["sim"], historico=historico), ["Entendi. " + P])
    # liberações: o lead pediu para explicar, perguntou outra coisa, mandou relato longo, cumprimento ou só mídia
    assert not turno._pergunta_igual_seguida(entrada(["não entendi"], historico=historico), [P])
    assert not turno._pergunta_igual_seguida(entrada(["quanto custa?"], historico=historico), [P])
    assert not turno._pergunta_igual_seguida(entrada(["bom dia"], historico=historico), [P])
    assert not turno._pergunta_igual_seguida(
        entrada(["nem sabia que existia esse direito, só que não guardei nada da época"], historico=historico), [P])
    assert not turno._pergunta_igual_seguida(entrada(["[O lead enviou uma figurinha.]"], historico=historico), [P])
    # outra pergunta, a conferência do contrato e a pergunta de permissão ficam de fora
    assert not turno._pergunta_igual_seguida(entrada(["sim"], historico=historico), ["E hoje, tem alguma sequela?"])
    conferencia = [{"autor": "você", "texto": "Está tudo correto? Posso gerar o contrato?"}]
    assert not turno._pergunta_igual_seguida(entrada(["sim"], historico=conferencia), ["Está tudo correto? Posso gerar o contrato?"])
    permissao = [{"autor": "você", "texto": "Podemos seguir com o seu caso?"}]
    assert not turno._pergunta_igual_seguida(entrada(["ok"], historico=permissao), ["Podemos seguir com o seu caso?"])


async def test_trava_leve_da_pergunta_igual_seguida():
    historico = [{"autor": "você", "texto": P}]
    _, saida = await turno_com(["ok"], [resposta("Certo. " + P), resposta("Você tinha carteira assinada? Sim ou não?")],
                               historico=historico)
    assert "pergunta_igual_seguida" in codigos(saida) and saida.estado_lead is None
    assert "pergunta_pela_terceira_vez" not in codigos(saida)


# ---------------------------------------------------------------- sessão BPc (v3): última mensagem que não responde
def _sem_resposta(fala, pergunta, fatos_novos=()):
    saida = turno.Saida(situacao="", motivo="", etapa_antes="sdr", etapa_depois="sdr")
    saida.fatos_novos = list(fatos_novos)
    return turno._linha_sem_resposta(entrada([fala], historico=[{"autor": "você", "texto": pergunta}]), saida)


@pytest.mark.parametrize("fala, pergunta, vale", [
    ("ok", "Quem mora com ele na casa?", True),
    ("tá bom", "Ele tem laudo?", True),
    ("😅", "Ele tem laudo?", True),
    ("3", "Ele tem laudo?", True),
    ("sim", "Ele faz terapia ou só acompanha com o médico?", True),
    ("2019", "Quando foi o acidente?", False),
    ("7", "Quantos anos ele tem?", False),
    ("👍", "Posso te explicar como funciona?", False),
    ("ok", "Podemos seguir com o seu caso?", False),
    ("sim", "Ele tem laudo?", False),
    ("sim", "Você tem advogado ou não?", False),
    ("ele mora comigo e com o pai", "Quem mora com ele na casa?", False),
    # Teste real do dono (07/12, Auxílio-Acidente, Closer): "Entendi" à pergunta de entendimento é o sim.
    ("Entendi", "Conseguiu entender certinho as condições dos honorários?", False),
    ("ok", "Conseguiu entender certinho como funciona o benefício?", False),
    ("certo", "Ficou claro pra você?", False),
    ("tá bom", "Essas vantagens fariam diferença no seu dia a dia?", False),
])
def test_linha_da_ultima_mensagem_sem_resposta(fala, pergunta, vale):
    assert (_sem_resposta(fala, pergunta) == turno.LINHA_SEM_RESPOSTA) is vale


def test_numero_que_virou_fato_e_resposta():
    assert _sem_resposta("3", "Ele tem laudo?", [{"chave": "pessoas_na_casa", "valor": 3}]) is None


async def test_linha_sem_resposta_chega_ao_modelo():
    modelo, _ = await turno_com(["ok"], historico=[{"autor": "você", "texto": "Quem mora com ele na casa?"}])
    assert turno.LINHA_SEM_RESPOSTA in conteudos(modelo)[0]


# ---------------------------------------------------------------- teste real do dono (07/12): "Entendi" aos honorários
P_HONORARIOS = "Conseguiu entender certinho as condições dos honorários?"


@pytest.mark.parametrize("fala", ["Entendi", "entendi sim", "Sim, entendi", "ok", "Consegui", "Tudo certo"])
def test_entendi_a_pergunta_de_entendimento_e_o_sim(fala):
    e = entrada([fala], historico=[{"autor": "você", "texto": P_HONORARIOS}])
    assert turno._reconheceu_entendimento(e)
    # Pergunta que não é de entendimento: "ok" não vira sim.
    assert not turno._reconheceu_entendimento(entrada(["ok"], historico=[{"autor": "você", "texto": "Ele tem laudo?"}]))


async def test_entendi_aos_honorarios_nao_repete_a_pergunta_em_sim_ou_nao():
    historico = [{"autor": "você", "texto": "Ótimo! Agora vou te explicar como funcionam os honorários."},
                 {"autor": "você", "texto": P_HONORARIOS}]
    modelo, saida = await turno_com(
        ["Entendi"],
        [resposta("Só para confirmar: você conseguiu entender certinho as condições dos honorários, sim ou não?"),
         resposta("Perfeito! Vamos avançar para a formalização. Podemos iniciar a coleta dos seus dados?")],
        historico=historico)
    pedidos = [p for p in modelo.pedidos if p["papel"] == "etapa"]
    assert turno.LINHA_SEM_RESPOSTA not in pedidos[0]["conteudo"]
    assert "pergunta_igual_seguida" in codigos(saida)
    assert any(turno.ORIENTACAO_JA_RESPONDEU.split("(")[0] in p["conteudo"] for p in pedidos[1:])


def test_crise_de_saude_so_vale_a_de_agora():
    # 11/12 (Gasparotto): "fiquei em coma 11 dias na UTI" num acidente de 2011 virou "Cuida de você primeiro" e o lead
    # ficou parado. A regra diz que hospital/UTI/coma da história do acidente não é crise e o roteiro segue.
    from app.cerebro import catalogo
    regra = catalogo.REGRAS_DE_SITUACAO["crise_de_saude"]
    assert "HISTÓRIA do acidente" in regra and "fiquei em coma" in regra and "siga o roteiro" in regra
    assert "sem pausar nem passar para a equipe" in regra


def test_profissao_respondida_nao_e_fora_do_tema():
    # 11/12 (Gasparotto): "Telemarketing" respondendo "qual era a sua profissão?" contou como fora do tema (3 seguidas = a
    # IA sai do lead). Pedido de verdade fora do tema continua contando.
    from types import SimpleNamespace

    from app.cerebro import produto, turno

    def entrada(nova, pergunta):
        return SimpleNamespace(novas=[nova], fatos={}, historico=[{"autor": "você", "texto": pergunta}])

    for nova, pergunta in (("Telemarketing", "E qual era a sua profissão na época do acidente?"),
                           ("Programador", "Você trabalhava com o quê?")):
        intencoes = {"fora_do_tema": True}
        assert turno._barreiras(entrada(nova, pergunta), SimpleNamespace(), intencoes) is None
        assert intencoes["fora_do_tema"] is False
    assert not turno._responde_pergunta_de_trabalho(entrada("me faz uma receita de bolo", "Como aconteceu o acidente?"))
    assert "Telemarketing" in produto.DESCRICAO_INTENCOES_BASE["fora_do_tema"]


def test_email_e_site_com_ponto_com_nao_perdem_o_com():
    # 11/12 (Gasparotto): "escritorio@advocaciagasparotto.com.br" saiu "..br" (a limpeza de "para o ." comia o "com")
    from app.cerebro import formatador
    texto = "📧 E-mail: escritorio@advocaciagasparotto.com.br | site https://www.advocaciagasparotto.com.br"
    assert formatador.tirar_chips(texto) == texto
    assert formatador.limpar(texto) == texto
    assert formatador.tirar_chips("Enviei para o @Transferência para o .") == "Enviei para o @Transferência."


def test_crise_de_saude_so_casa_com_crise_de_agora():
    # 15/12 (Fabrício, lead real): "até para o hospital eu vou de ambulância", contado ao dizer que está sem renda,
    # virou "Cuida de você primeiro" no meio dos honorários. Hospital solto, história e rotina não acionam a crise.
    from app.cerebro import turno
    padrao = dict(turno._SITUACOES)["crise_de_saude"]
    casa = ["tô no hospital agora com ele", "estou internado", "ele tá na UTI", "to passando mal",
            "estou aqui no pronto socorro", "cirurgia amanhã"]
    nao_casa = ["Até para mim, para o hospital, eu vou de ambulância", "fiquei internado 20 dias",
                "fui pro hospital na época", "to no trabalho", "Eu não tenho nenhuma renda mensal não"]
    assert all(padrao.search(turno.normalizar_texto(t)) for t in casa)
    assert not any(padrao.search(turno.normalizar_texto(t)) for t in nao_casa)
    from app.cerebro import catalogo
    assert "falta de dinheiro ou de renda também não são crise" in catalogo.REGRAS_DE_SITUACAO["crise_de_saude"]
