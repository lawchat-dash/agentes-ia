"""Os dois agentes do follow-up (sem banco): quem DECIDE a estratégia e quem ESCREVE.

1. Agente de follow-up (papel "followup_decisor"): lê a conversa com o prompt de follow-up do agente (config.prompt) e o
   da etapa (config.por_etapa, vindo do produto da biblioteca), diz por que a pessoa parou e escolhe UMA das funções:
     enviar_followup   retomar agora, com UMA abordagem do menu do toque (estrategia.menu: cada ponto de contato tem as
                       suas, e a que o lead já recebeu não volta) e, em "orientacao", o que citar da conversa;
     adiar_followup    o lead pediu para ser chamado depois ("to no trabalho", "amanhã", "semana que vem"): em "horas";
     nao_enviar        não faz sentido cobrar resposta agora (a pessoa disse que vai mandar algo, a conversa já foi
                       encerrada, ela está esperando a equipe). O ciclo para; volta na próxima resposta da IA.
   É o antigo "Lead pediu para esperar?" do GERAL - Follow Up Unificado, agora junto da decisão de enviar.
2. Agente do lead (papel "followup"): o agente da etapa atual, com a voz dele (o roteiro da etapa, as regras do
   escritório), escreve a mensagem na abordagem escolhida, em duas versões. problema_da_mensagem confere cada uma (repetida,
   genérica, promessa, fato inventado, pergunta pulada); se nenhuma passa, ele reescreve uma vez com o motivo.

Sem IA (saldo/limite estourado) nenhum dos dois roda: sai a mensagem pronta da abordagem (estrategia.reserva).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from app.cerebro import burnout, situacoes
from app.followup import estrategia, regras

ADIAR_MIN_H = 1
ADIAR_MAX_H = 720                     # 30 dias, como no n8n
MAX_MENSAGENS = 2      # 09/12 (Placar do BPC): 3 balões por retomada somavam 6+ seguidos sem o lead responder
VOZ_MAX = 9000                        # caracteres do roteiro da etapa que entram no sistema do agente do lead
MAX_PALAVRAS = 75                     # acima disso o WhatsApp corta com "ler mais" e ninguém lê

FUNCOES = ("enviar_followup", "adiar_followup", "nao_enviar")

ESQUEMA_DECISAO = {
    "type": "object", "additionalProperties": False,
    # A evidência vem antes da decisão: o modelo lê a fala do lead, dá o motivo e só então escolhe.
    "properties": {
        "citacao": {"type": "string"},
        "silencio": {"type": "string", "enum": list(estrategia.SILENCIOS)},
        "funcao": {"type": "string", "enum": list(FUNCOES)},
        "horas": {"type": ["number", "null"]},
        "motivo": {"type": "string"},
        "abordagem": {"type": "string", "enum": list(estrategia.ABORDAGENS)},
        "orientacao": {"type": "string"},
    },
    "required": ["citacao", "silencio", "funcao", "horas", "motivo", "abordagem", "orientacao"],
}

ESQUEMA_MENSAGENS = {"type": "object", "additionalProperties": False,
                     "properties": {"mensagem": {"type": "string"}, "outra_versao": {"type": "string"}},
                     "required": ["mensagem", "outra_versao"]}


def versoes(dados: Any) -> list[list[str]]:
    """As versões que o agente do lead escreveu, na ordem, cada uma como lista de balões ("mensagens" é o formato antigo)."""
    saida = []
    for chave in ("mensagem", "mensagens", "outra_versao"):
        valor = dados.get(chave) if isinstance(dados, dict) else None
        lista = [valor] if isinstance(valor, str) else valor if isinstance(valor, list) else []
        if lista:
            saida.append([str(v) for v in lista])
    return saida

GUIA_DAS_FUNCOES = """# FUNÇÕES DE FOLLOW-UP (escolha uma em "funcao")
- enviar_followup: a pessoa parou de responder e vale retomar agora. Preencha nesta ordem:
  "citacao": a fala da PESSOA (copiada, curta) que mais ajuda a trazê-la de volta: a dor, a dúvida, o trabalho, a família.
  Se ela só mandou a mensagem do anúncio ou só cumprimentou, deixe vazio. Nunca invente nem resuma.
  "silencio": por que ela parou, pela lista MOTIVOS DO SILÊNCIO. Sem sinal na conversa, "sem_sinal" ou "so_clicou".
  "abordagem": UMA do MENU DO TOQUE, que vem no fim. A 1ª é a recomendada; troque só se o motivo do silêncio pedir outra.
  "orientacao": em 1 a 3 frases, o que a mensagem deve dizer para ESTA pessoa: o ponto em que parou, o que citar, o que
  ela já respondeu (não repetir). Não escreva a mensagem: quem escreve é o agente da conversa.
- adiar_followup: na ÚLTIMA fala da pessoa ela pediu para ser chamada depois ou disse que não pode agora ("estou no
  trabalho", "dirigindo", "amanhã", "semana que vem", "estou viajando", "mais tarde"). Em "horas", quanto esperar
  (número inteiro, de 1 a 720). Referências: "peraí"/"dirigindo" 1; "ocupado"/"no médico" 2; "mais tarde"/"depois" 3;
  "no trabalho" 4; "amanhã" 24 (ou até as 9h de amanhã se disse "amanhã cedo"); "depois de amanhã" 48; dia da
  semana: os dias até lá × 24; "viajando" 72; "semana que vem" 168; "de férias" 168; "mês que vem" 720.
  Horário dito ("às 13", "depois das 18", "segunda de manhã"): o sistema agenda esse horário, dentro do horário do
  escritório; em "horas", o tempo até lá.
- nao_enviar: só quando insistir queimaria a pessoa ou não faz sentido: ela pediu para parar ou recusou ("deixa quieto",
  "não, obrigado", "não quero mais"; "não" ou "tem não" depois de "ficou clara?" ou "tem dúvida?" NÃO é recusa), já resolveu de outro jeito, está esperando um retorno da equipe (a conversa mostra
  o aviso de outro benefício ou de análise da equipe), ou a conversa foi encerrada porque o caso não cabe. Diga o porquê
  em "motivo". Um bom vendedor não desiste: "vou pensar", "vou ver com a família", "te chamo depois", "vou procurar o
  documento" e conversa que acabou em "ok, boa noite" NÃO são nao_enviar. São adiar_followup se ela acabou de falar, ou
  enviar_followup com outro ângulo se o tempo que ela pediu já passou (veja há quanto tempo ela está calada).
Lead que nunca respondeu não é desqualificado: no "motivo", "inativo", nunca "desqualificado".
Na dúvida entre enviar e não enviar, envie. "ok", "sim", "não" soltos não são pedido para esperar.
"motivo": uma frase curta para a equipe (sem dados pessoais). "horas": só no adiar_followup; nas outras, null.

# MOTIVOS DO SILÊNCIO (para "silencio")
""" + estrategia.guia_dos_silencios()

REGRAS_DA_MENSAGEM = """# ESTA MENSAGEM É UMA RETOMADA (follow-up)
A pessoa parou de responder. Escreva UMA mensagem de WhatsApp que faça ELA querer responder agora, com a sua voz de
sempre. Você é uma boa vendedora: entende a pessoa, mostra o que está em jogo para ela e facilita o próximo passo.
COMO ESCREVER
1. Uma ideia só: a da ABORDAGEM DESTE TOQUE. A mensagem inteira serve a ela.
2. Comece pelo assunto da pessoa. As primeiras palavras aparecem na tela do celular e decidem se ela abre.
3. Se ela contou algo do caso, use UMA coisa que ela contou, com as palavras dela e no mesmo sentido em que ela disse. Só
   cite o que a pessoa escreveu de fato na CONVERSA ATÉ AQUI; nunca "você comentou" sobre algo que ela não disse. Se ela
   só mandou a mensagem do anúncio, fale do assunto do anúncio.
4. Explique em vez de oferecer explicação: diga a coisa em uma frase simples, aqui mesmo.
5. Mensagem bonita: 2 a 4 blocos de uma ou duas frases curtas, com uma linha em branco entre eles; de 20 a 50 palavras no
   total. O ganho ou o passo fácil em *negrito*. Um emoji simples (🙂 ✅ 📌 ⏳ 📲) na maioria das mensagens; nenhum quando o
   assunto é dor, doença, deficiência ou perda.
6. Palavras de todo dia, como quem fala com um vizinho: "contrato" e não "formalização" ou "representação"; "entrar com o
   pedido" e não "dar andamento" nem "encaminhamento"; "explicar" e não "esclarecer"; "ver o seu caso" e não "análise". Fale
   pelo lado positivo.
   Frase falada, do jeito que sai da boca: "Dá pra pedir mesmo trabalhando", e não "a situação pode ser avaliada"; "você
   só paga se for aprovado", e não "os honorários são cobrados conforme as condições".
7. A última linha é UMA pergunta curta e sozinha, e a conversa termina nela (sem "responda sim ou não" depois). A resposta
   tem de servir: ou traz um dado do caso, ou é o sim para uma coisa que vocês fazem em seguida.
LIMITES
- Afirme sobre o benefício só o que está em FATOS PERMITIDOS. A única ressalva é "se for aprovado", uma vez. Não diga que
  ela tem direito, não dê valor em reais, porcentagem nem prazo fora deles.
- Não diga o que ela sente nem por que parou. Nada de "entendo que", "sei que", "imagino", "é natural ter receio", se ela
  não disse isso. Não use fome, luto, incêndio, internação, crise nem remédio para falar de dinheiro. Cite a dificuldade,
  nunca o nome da doença, e nunca na primeira frase.
- Não aja como se ela tivesse respondido, não pule para outra pergunta do roteiro e não repita uma mensagem já enviada,
  nem a abertura nem a pergunta dela.
- Nada de culpa, cobrança ("você sumiu", "não tive retorno"), ameaça ou mentira. Não ofereça parar de mandar mensagens,
  não se despeça e não diga que vai chamar de novo depois.
- Na pergunta final, os dois caminhos são sempre de seguir ("agora ou à noite?"). Nunca ofereça não seguir.
- No auxílio-acidente, não pergunte de aposentadoria.
- Não avance de etapa, não transfira, não peça documento, não mande link, áudio ou vídeo nem dados do escritório
  (endereço, CNPJ, telefone, OAB). Não diga que é mensagem automática e não se apresente como advogado.
- Só ofereça o que você faz por aqui: explicar aqui na conversa e seguir a conversa. Não ofereça gravar áudio, ligar, mandar
  resumo nem falar com a equipe (a videochamada, só quando ela é a ABORDAGEM DESTE TOQUE). Quem pode mandar áudio é ela.
- Escreva no tratamento que a conversa já usa, sem "(a)" ("seguro(a)"): prefira palavras que servem para todos.
Devolva em "mensagem" a melhor versão (os blocos separados por linha em branco) e em "outra_versao" uma segunda, com outra
abertura e outra pergunta final."""


@dataclass
class Decisao:
    funcao: str = "enviar_followup"
    horas: float | None = None
    motivo: str = ""
    orientacao: str = ""
    decidiu: bool = False            # False = o agente de follow-up não respondeu (segue enviando, como antes)
    abordagem: str = ""              # código de estrategia.ABORDAGENS ("" = a 1ª do menu)
    silencio: str = ""               # código de estrategia.SILENCIOS
    citacao: str = ""                # a fala do lead que a mensagem deve usar (conferida em citacao_do_lead)

    @property
    def enviar(self) -> bool:
        return self.funcao == "enviar_followup"


def ler_decisao(dados: Any) -> Decisao:
    """Saída do agente de follow-up -> Decisao. Qualquer coisa estranha vira "enviar" (o comportamento de antes)."""
    if not isinstance(dados, dict):
        return Decisao()
    funcao = str(dados.get("funcao") or "").strip()
    if funcao not in FUNCOES:
        return Decisao()
    motivo = re.sub(r"\s+", " ", str(dados.get("motivo") or "")).strip()[:300]
    orientacao = str(dados.get("orientacao") or "").strip()[:1200]
    horas: float | None = None
    if funcao == "adiar_followup":
        try:
            horas = float(dados.get("horas"))
        except (TypeError, ValueError):
            horas = 24.0                 # pediu para esperar sem dizer quanto: 1 dia (o padrão do n8n)
        horas = max(ADIAR_MIN_H, min(ADIAR_MAX_H, round(horas)))
    abordagem, silencio = str(dados.get("abordagem") or ""), str(dados.get("silencio") or "")
    return Decisao(funcao, horas, motivo, orientacao, decidiu=True,
                   abordagem=abordagem if abordagem in estrategia.ABORDAGENS else "",
                   silencio=silencio if silencio in estrategia.SILENCIOS else "",
                   citacao=re.sub(r"\s+", " ", str(dados.get("citacao") or "")).strip()[:300])


# ------------------------------------------------------------------ horário dito pelo lead e luto (sem IA)
# AA P01 / BPC Idoso P04 (conversas reais, 01/2026): "me chama depois das 18" virava "mais tarde" (3 h) e a retomada saía
# às 13 h; "minha mãe faleceu" recebia o lembrete do dia seguinte. Regex sobre o texto sem acento e minúsculo.
_DIAS_DA_SEMANA = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
_HORA_DITA = re.compile(r"\b(?:as|a partir das|depois das|apos as|la pelas|pelas|umas)\s+(\d{1,2})(?:\s*(?:h|:)\s*(\d{2})?"
                        r"|\s*horas?)?\b|\b(\d{1,2})\s*(?:h|:)(\d{2})?\b")
_PERIODO = (("parte da manha", 11), ("da manha", 11), ("de manha", 9), ("pela manha", 9), ("cedo", 9), ("a tarde", 14), ("de tarde", 14), ("pela tarde", 14),
            ("a noite", 19), ("de noite", 19))
_DA_TARDE = re.compile(r"\b(?:da tarde|da noite|a tarde|a noite|de tarde|de noite)\b")
_LUTO = re.compile(r"\b(?:faleceu|faleceram|falecid[oa]|veio a obito|morreu|perdi (?:o |a )?(?:meu|minha) "
                   r"(?:mae|pai|filh[oa]|marido|esposa|espos[oa]|irmao|irma|avo|vo|neto|neta)|esta no velorio|"
                   r"enterro (?:d[oa]|hoje))\b")
_PENSAO_POR_MORTE = re.compile(r"\bpensao (?:por|de) morte\b")
DIAS_PAUSA_LUTO = 7


def _normal(texto: str | None) -> str:
    import unicodedata
    return " ".join("".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower())
                            if unicodedata.category(c) not in ("Mn", "Cf")).split())


def _limpo(texto: str | None) -> str:
    """Sem acento, sem caixa e sem pontuação: "Vamos parar, por aqui." = "vamos parar por aqui"."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]+", " ", _normal(texto))).strip()


def luto_na_fala(texto: str | None) -> bool:
    """Morte de alguém próximo na fala do lead. A pergunta sobre pensão por morte não conta (é assunto do pedido)."""
    t = _normal(texto)
    return bool(_LUTO.search(t)) and not _PENSAO_POR_MORTE.search(t)


# Conferência de 16/12: o decisor mandou retomada 1 h depois de "amanhã de manhã eu continuo" (Paloma ffe1e44f), de
# "vou analisar e te chamo qualquer coisa" (Paloma 4e6bbf18) e de "deixa, moça, não tenta mais" (DR PREV 4ded8165). Na
# última fala do lead, recusa e pedido de espera claros decidem sem perguntar ao agente de follow-up.
_RECUSA = re.compile(
    r"\bnao (?:tenta|tente|insiste|insista|precisa (?:mais )?(?:insistir|tentar|mandar))\b"
    r"|\bnao adianta (?:ficar )?insist|\bdeixa quieto\b|(?<!nao )\bpode parar\b(?! de (?:trabalh|receb|pag))"
    r"|\bnao quero mais\b(?! (?:eu quero|passar|sofrer|sentir|viver|perder|depender|ficar (?:sem|assim)))"
    r"|\bnao vou (?:mais )?querer\b"          # 18/12 (Sousa & Costa da2ca07a)
    r"|\bnao tenho (?:mais )?interesse\b|\bencerr(?:amos|a) por aqui\b")
# 20/12 (dono: "nunca desiste do lead"): "vou pensar e te chamo" não é recusa, é adiamento. Antes parava a cadência para
# sempre; agora a retomada volta 2 dias depois, com outro ângulo. Cobrar 1 h depois é que era o erro (16/12).
_VAI_PENSAR = re.compile(
    r"\bvou (?:analisar|pensar|ver|conversar|falar|decidir|olhar)\b[^.!?]{0,50}\b(?:(?:te|lhe) (?:chamo|falo|aviso|procuro|retorno)|"
    r"retorno|(?:entro|entrarei) em contato)\b|\bvou (?:pensar|refletir|analisar)\b(?! nisso agora)|\bpreciso pensar\b|"
    r"\bpreciso (?:de )?(?:pesquisar|procurar|olhar)\b[^.!?]{0,60}\b(?:mando|envio|mensagem)\b|"
    r"\b(?:qualquer coisa|depois|ai|quando (?:eu )?(?:decidir|puder|resolver)) (?:eu )?(?:te |lhe |o senhor |a senhora )?"
    r"(?:chamo|falo|aviso|procuro|retorno)\b|\bretorno o contato\b|\b(?:assim que|quando) (?:eu )?(?:conseguir|tiver|pegar|achar)\b"
    r"[^.!?]{0,60}\b(?:mando|envio|falo|chamo|aviso|contato|retorno)\b")
HORAS_DE_QUEM_VAI_PENSAR = 48.0
# Só em fala curta: num áudio longo, "ele não quer" costuma ser parte do caso.
_RECUSA_CURTA = re.compile(
    # 19/12 (Alves c6d78808, Sousa & Costa 308527f7 e 5ec321cc, Viana 7999d991, Elson 741cce43, Renata c78eece0)
    r"\bnao e mais preciso\b|\bnao precisa mais\b|\bnao (?:muito )?obrigad[oa]\b|\bvamos par(?:ar?|a) por a[qg]u[ie]\b|"
    r"\bnao preciso mais (?:d[oa]s? )?(?:seus?|sua|servico|ajuda|advogad\w*)\b|\bnao vou (?:mais )?pros?[cs]eguir\b|"
    r"\bdeixa (?:isso|essa) (?:pra|para) la\b|\bvou (?:procurar|arrumar) um advogado\b"
    r"|\bnao vou (?:te |lhe )?(?:dar|passar|mandar|informar) (?:os |o )?(?:meus?|minhas?) (?:dados|documentos?|cpf|nome)\b"
    r"|\bele nao quer\b|\bela nao quer\b|\bvou deixar (?:no momento|quieto|pra la)\b|\bdeixa pra la\b"
    r"|\bnao me incomod\w*\b|\bja arrumei (?:um )?advogad\w*"
    # 20/12: 16 de 21 recusas reais passavam sem ser notadas.
    r"|\bja fechei com (?:outr[oa]|um)\b|\bja arrumei (?:um|outro)\b|\bme orientou a nao\b|\bbusco trabajo\b"
    r"|\b(?:nao|n) (?:seria|e|era) (?:(?:o )?meu caso|(?:para|pra) mim)\b")
# Cansaço ou preço não é recusa de vez: volta em 3 dias, por outro caminho.
_DESANIMOU = re.compile(
    r"\b(?:vamos (?:parar|encerrar) por aqui|vamos deixar assim|melhor deixar(?! (?:pra|para) (?:amanha|depois|segunda))|vou me orientar|"
    r"e muita pergunta|por agora nao|(?:esse )?valor nao da|nao da (?:pra|para) mim)\b")
HORAS_DE_QUEM_DESANIMOU = 72.0
# Só "amanhã" decide sem o agente (o caso que escapou); "no trabalho", "mais tarde" seguem com o agente, que já adia.
# 18/12 (Viana 5d2a145e, Elson ed9bfeee): "Estou ocupado" e "vou demorar" recebiam a cobrança 1 h depois.
_ESPERA = ((re.compile(r"\b(?:estou|to|tou)(?: aqui)? (?:no hospital|internad\w*)"), 24.0),       # 20/12 (Alves 9bbcc464, Coelho f7a67a41)
           (re.compile(r"\b(?:estou|to|tou) (?:viajando|viajano|de viagem)\b"), 72.0),
           # "Estou esperando a perícia" (3e55c64f) é a situação do caso, não pedido de tempo: só conta quem diz que vai esperar.
           (re.compile(r"\b(?:vou|preciso|prefiro|quero|melhor) (?:\w+ )?(?:esperar|aguardar) (?:\w+ ){0,2}pericia\b|"
                       r"\bdepois da (?:minha )?pericia (?:eu |te |lhe |a gente )*(?:volto|procuro|chamo|falo|fala|falamos|retorno|mando|vejo)\b"), 168.0),
           (re.compile(r"\b(?:estou|to|tou|ando) (?:muito |bem |meio )?ocupad\w*|\bvou demorar\b|\b(?:estou|to|tou) dirigindo\b"), 4.0),
           # 20/12: os pedidos de tempo mais comuns passavam e a cobrança saía 1 h depois.
           (re.compile(r"\b(?:quando|assim que|esperar|ate) (?:eu )?(?:peg\w+|sair|chegar|tiver)? ?(?:o )?(?:laudo|exame|resultado)\b"), 168.0),
           (re.compile(r"\bpreciso de um tempinho\b|\bna semana (?:eu )?vou ter tempo\b"), 72.0),
           # 21/12 (consultoria dos 7 dias): "só quando eu tiver um tempinho" e "de manhã eu vou continuar" recebiam a cobrança 1 h depois.
           (re.compile(r"\b(?:quando|assim que|na hora que) (?:eu )?tiver (?:um |com )?(?:tempinho|tempo)\b|\bpreciso ter um tempinho\b"), 24.0),
           # 31/12: "na hora que eu tiver mais tranquilo eu te chamo" recebia a cobrança na manhã seguinte.
           (re.compile(r"\b(?:quando|assim que|na hora que|a hora que) (?:eu )?(?:tiver|estiver|ficar) (?:\w+ )?(?:tranquil[oa]|sossegad[oa]|livre|"
                       r"de folga|com calma)\b"), 48.0),
           (re.compile(r"\bde manha (?:eu )?(?:vou |te |a gente )?(?:continu\w+|falo|chamo|respondo|termino|retorno|mando)\b"), 12.0),
           (re.compile(r"\b(?:assim que|quando|qdo) (?:eu )?(?:chegar|cheg\w+|estiver|sair)\b|\bchegando em casa\b|\bmeu intervalo\b|"
                       r"\b(?:na )?hora do almoco\b|\bfazendo um bico\b|\bexecutando tarefa\w*\b"), 5.0),
           (re.compile(r"\b(?:ja ja|daqui a pouco|so um (?:minut|instant|moment)\w*|pera ?i|um minutinho|ja te (?:mando|falo|respondo))\b"), 2.0),
           (re.compile(r"\b(?:so |te (?:falo|chamo|mando|respondo) )mais tarde\b|\bmais tarde (?:eu )?(?:te |lhe )?\w+o\b|^mais tarde$"), 4.0))
# 20/12 (Meire dddb41aa e ef8cabd3, Coelho 7e746b8e, Cleyton 219f84ef): prometeu mandar, falar com a família ou voltar sem
# dizer o dia: a retomada é no dia seguinte, não 1 h depois. "Vou pensar" segue nos 2 dias (_VAI_PENSAR vem antes).
_PROMETEU_VOLTAR = re.compile(
    r"\b(?:assim que|quando|na hora que|depois|vou (?:ver|falar|conversar|perguntar|dar uma olhada|pegar|buscar|procurar))\b.{0,90}"
    r"\b(?:(?:te|lhe) (?:mando|envio|retorno|aviso|respondo|passo|dou)|eu (?:ja )?(?:mando|envio|retorno|respondo|aviso)|"
    r"e (?:te )?(?:mando|envio|mostro))\b|\b(?:vou|preciso) (?:falar|conversar) com (?:o |a )?(?:meu|minha)\b|\bentro em contato\b|"
    r"\boutra hora (?:eu|a gente)\b|\bvou esperar um tempo\b|"
    r"\bvou (?:so )?(?:mostrar|falar|conversar) (?:pro|pra|para|ao|a|com) (?:o |a )?(?:meu|minha)\b")      # 21/12: "vou mostrar pro meu marido"
_PEDE_AMANHA = re.compile(
    r"\b(?:pode(?:mos)?|podia|poderia|posso|vamos|deixa\w*|so|ate|quer\w*|prefiro|melhor)\b.{0,40}\bamanha\b|"
    r"\bamanha\b.{0,50}\b(?:falo|fala\w*|falamos|converso|conversa\w*|chamo|mando|envio|passo|assino|assinar|termin\w+|continu\w+|respond\w+|"
    r"retorn\w+|volto|voltamos|posso|pode|pego|pegar|ligo|ligar|entr\w+ em contato|confirmo|vejo|fac[oa]|fazer isso|irei|ir|vou)\b|"
    r"\b(?:falo|falamos|converso|chamo|mando|envio|passo|assino|continu\w+|respond\w+|retorno|volto|confirmo|pego|pegar|pedir|passar|ligar|vou)\b"
    r".{0,45}\bamanha\b|^(?:\w{1,5} |pode ser )?amanha\b.{0,25}$")
_NARRA_AMANHA = re.compile(r"\b(?:trabalhava|acorda|voltar ao trabalho|retornar ao trabalho|volto a trabalhar)\b")


# 19/12 (Sousa & Costa 6d9055fb, 7d5323ac; Elson 1736b722; Gasparotto 6dba8c61; Paloma eba454ba): "segunda-feira voltamos
# a conversar" recebia a cobrança 1 h depois ou no sábado ("não me incômoda no meu final de semana"). Dono, 19/12: quem
# pede para falar depois é follow-up futuro, na data que ele disse.
_NAO_E_DIA = (r"(?! (?:vez|via|passad|opcao|pessoa|cirurgia|pericia|parte|inspecao|visita|parcela|dose|tentativa|filh|"
              r"operacao|consulta|etapa|feira passad))")
_DIA_PEDIDO = (r"(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)(?: ?feira)?\b" + _NAO_E_DIA + r"|semana que vem|(?:proxima|outra) semana|mes que vem|"
               r"(?:uns|alguns|mais uns) dias|(?:essa |a |na )?virada (?:de|do) ano|(?:fim|final) do ano|ano que vem|"
               r"depois de amanha|amanha")        # 21/12: "vamos deixar para amanhã" também é dia pedido
_ACAO_DEPOIS = (r"(?:falo|falar|falamos|fala|falaremos|converso|conversa|conversar|conversamos|volto|voltamos|voltar|chamo|chamar|"
                r"respondo|responder|retomo|retomar|retorno|retornar|ligar|liga|ligo|marcar|marcamos|deixar|deixa|vejo|"
                r"assino|assinar|aguardar|aguasdar|esperar|espero|passar|entro em contato|te mando|mandar)")
_PEDE_OUTRO_DIA = re.compile(rf"\b{_ACAO_DEPOIS}\b.{{0,45}}\b(?:{_DIA_PEDIDO})|\b(?:{_DIA_PEDIDO}).{{0,45}}\b{_ACAO_DEPOIS}\b")
# 26/12: "na segunda é melhor" recebeu os honorários um minuto depois.
_DIA_E_MELHOR = re.compile(rf"\b(?:{_DIA_PEDIDO})(?: (?:e|eh|fica|seria|acho que e|pra mim e))? melhor\b|\bmelhor (?:na |no |pra |para |so |ser |la )+(?:{_DIA_PEDIDO})")
# "Depois da virada do ano": volta em janeiro.
_DEPOIS_DA_VIRADA = re.compile(r"\b(?:a?pois|depois|passa\w*|so)(?: \w+){0,2}? (?:virada|ano novo|reveillon|festas|(?:dias )?(?:de )?(?:fim|final) de ano)\b")
_SO_O_DIA = re.compile(rf"^(?:(?:pode ser|so|na|ate|talvez|agora so) )*(?:{_DIA_PEDIDO})"
                       r"(?: (?:de|a|pela|na) (?:manha|tarde|noite))?(?: (?:ok|ta|tudo bem|blz|pode ser|obrigad[oa]))*$")
_NAO_E_PEDIDO = re.compile(r"\b(?:fui|falei|conversei|liguei|foi|era|estava|aconteceu|cai|trabalh\w*|toda|todo|desde|"
                           r"pericia|audiencia|ultima|passada|passado|sofri|acidente|quebrei|machuquei|atestado|licenca|embora)\b")
# 21/12 (consultoria dos 7 dias): "amanhã" entrou nos dias pedidos. "Não vou deixar pra amanhã", "ainda hoje" e o
# compromisso de amanhã (cirurgia, consulta, exame) não são pedido de adiar: a IA responde como antes.
_AMANHA_NAO_E_PEDIDO = re.compile(r"\bnao (?:vou|quero|vamos|posso|da (?:pra|para)) (?:\w+ ){0,2}(?:deixar|esperar|aguardar)\b|"
                                  r"\bhoje mesmo\b|\bainda hoje\b|\b(?:cirurgia|operar|operacao|consulta|exame|medico|internar|"
                                  r"internacao|faz|fazem|completa)\b")


# 25/12: "Vamos Deicha pra 2027" teve a pausa recusada e recebeu o áudio dos honorários.
_DEIXA_PARA_O_ANO = re.compile(r"\bdei(?:x|ch)[ae]\w* (?:\w+ ){0,3}?(?:pra|para) (?:o ano de )?20[2-9]\d\b")


def pediu_outro_dia(falas: list[str] | str | None) -> str | None:
    """A fala em que o lead pede para continuar num dia que ele diz ("segunda a gente conversa", "segunda feira")."""
    lista = [falas] if isinstance(falas, str) else list(falas or [])
    junta = " ".join(str(f or "") for f in lista)
    # Da mais nova para a mais antiga; juntas, só valem se forem o dia e nada mais ("Segunda feira" + "Tudo bem"). 20/12: "faço
    # 56 mês que vem" + "amanhã eu te ligo" virava 30 dias sem chamar.
    for fala in reversed(lista):
        if regras.periodo_de_sossego(fala):              # "não me incomoda no meu final de semana" (6d9055fb)
            return str(fala)
        t = _limpo(fala)
        if len(t) <= 200 and _DEIXA_PARA_O_ANO.search(t):
            return str(fala)
        # 29/12: num áudio longo o pedido ("entrem em contato depois do Ano Novo") está numa frase só, e o lembrete saiu no dia seguinte.
        for frase in [t, *map(_limpo, re.split(r"[.!?\n]+", str(fala or "")))]:
            if frase and len(frase) <= 120 and _DEPOIS_DA_VIRADA.search(frase) and not re.search(r"\binformac|\besperava\b", frase) \
                    and not _NAO_E_PEDIDO.search(frase):
                return str(fala)
        if t and len(t) <= 200 and not _NAO_E_PEDIDO.search(t) and (achado := _PEDE_OUTRO_DIA.search(t) or _DIA_E_MELHOR.search(t)):
            if "amanha" in achado.group(0) and _AMANHA_NAO_E_PEDIDO.search(t):
                continue
            return str(fala)
    return junta if _limpo(junta) and _SO_O_DIA.match(_limpo(junta)) else None


def quando_pediu(falas: list[str] | str | None, agora: Any) -> Any | None:
    """O momento da retomada que o lead pediu: o dia da semana (9 h, ou o período dito), 7 dias para "semana que vem",
    3 para "uns dias", 5 de janeiro para a virada do ano, 30 para "mês que vem"."""
    from datetime import timedelta

    fala = pediu_outro_dia(falas)
    if not fala:
        return None
    if livre := regras.sossego_ate(fala, agora):
        # "Hoje não me chama, me liga na quarta": o dia útil que ele disse vale mais que o dia livre seguinte.
        dito = next((n for nome, n in _DIAS_DA_SEMANA.items() if n < 5
                     and re.search(rf"\b{nome}\b(?: ?feira)?{_NAO_E_DIA}", _normal(fala))), None)
        return livre if dito is None else (agora + timedelta(days=(dito - agora.weekday()) % 7 or 7)).replace(
            hour=9, minute=0, second=0, microsecond=0)
    t = _normal(fala)
    if _DEIXA_PARA_O_ANO.search(t) or _FIM_DO_ANO.search(t) or _DEPOIS_DA_VIRADA.search(t) \
            or re.search(r"\bvirada (?:de|do) ano\b", t):
        return agora.replace(year=agora.year + (1 if agora.month >= 2 else 0), month=1, day=5, hour=9, minute=0, second=0,
                             microsecond=0)
    hora = next((h for p, h in _PERIODO if re.search(rf"\b{p}\b", t)), 9)
    dia = next((n for nome, n in _DIAS_DA_SEMANA.items() if re.search(rf"\b{nome}\b(?: ?feira)?{_NAO_E_DIA}", t)), None)
    if dia is not None:
        dias = (dia - agora.weekday()) % 7 or 7
    elif re.search(r"\bamanha\b", t):
        if "depois de amanha" in t:
            return (agora + timedelta(days=2)).replace(hour=hora, minute=0, second=0, microsecond=0)
        return None         # "amanhã" segue com a conta que já existia: 24 h da fala, ou a hora dita ("amanhã às 11:40")
    else:
        return agora + timedelta(days=30 if "mes que vem" in t else 7 if "semana" in t else 3)
    return (agora + timedelta(days=dias)).replace(hour=hora, minute=0, second=0, microsecond=0)


_NAO_OBRIGADO = re.compile(r"^nao (?:muito )?obrigad[oa]$")


def pergunta_antes_da_fala(historico: list[dict[str, Any]]) -> str:
    """O que a casa disse logo antes da última fala do lead."""
    ultima = max((i for i, m in enumerate(historico or []) if m.get("autor") == "lead"), default=0)
    return next((str(m.get("texto") or "") for m in reversed((historico or [])[:ultima]) if m.get("autor") != "lead"), "")


def recusa_na_fala(texto: str | None, pergunta_da_casa: str = "") -> bool:
    """O lead disse que não quer seguir: retomada não sai (a cadência volta se ele falar). "Não, obrigado" a "posso ajudar
    em mais alguma coisa?" ou "quer que eu explique de novo?" não é recusa."""
    fala = _limpo(texto)
    if regras.periodo_de_sossego(texto):
        return False
    if _NAO_OBRIGADO.match(fala) and re.search(r"mais alguma|algo mais|alguma duvida|de novo|novamente", _limpo(pergunta_da_casa)):
        return False
    return recusa_dita(fala)


def recusa_dita(fala: str) -> bool:
    return bool(_RECUSA.search(fala) or (len(fala) <= 160 and _RECUSA_CURTA.search(fala)))


_AINDA_QUER = re.compile(r"\bainda (?:quer|tem interesse|precisa)\b|"
                         r"\bquer (?:que eu |que a gente )?(?:sig|segu|continu|retom|vej|dar andamento)")


def disse_nao_a_ajuda(historico: list[dict[str, Any]]) -> bool:
    """19/12 (Renata 07ab3b14): "Você ainda quer ajuda com o caso?" / "Nao" e a IA seguiu a triagem."""
    ultima = max((i for i, m in enumerate(historico or []) if m.get("autor") == "lead"), default=-1)
    if ultima < 1 or not re.match(r"^\W*(?:nao|n)\b(?: (?:obrigad[oa]|quero|preciso|mais))*\W*$",
                                  _normal(historico[ultima].get("texto"))):
        return False
    casa = next((str(m.get("texto") or "") for m in reversed(historico[:ultima]) if m.get("autor") != "lead"), "")
    return "?" in casa and bool(_AINDA_QUER.search(_normal(casa)))


def espera_na_fala(texto: str | None) -> float | None:
    """Horas para esperar quando o lead disse que continua amanhã, que está ocupado ou que vai pensar (o horário dito, se
    houver, vale mais)."""
    t = _limpo(texto)
    if len(t) <= 400 and _PEDE_AMANHA.search(t) and not _NARRA_AMANHA.search(t):
        return 24.0
    # Fala longa: o pedido costuma estar numa frase só.
    for frase in ([t] if len(t) <= 200 else [f for f in map(_limpo, re.split(r"[.!?\n]+", str(texto or ""))) if f][-3:]):
        if horas := next((h for padrao, h in _ESPERA if padrao.search(frase)), None):
            return horas
        if _DESANIMOU.search(frase):
            return HORAS_DE_QUEM_DESANIMOU
        if _VAI_PENSAR.search(frase):
            return HORAS_DE_QUEM_VAI_PENSAR
        if _PROMETEU_VOLTAR.search(frase):
            return 24.0
    return None


# 17/12 (juiz da manhã): retomadas diárias para quem já tinha dito quando volta ou que não segue online. DR PREV
# eeb57b90: "cirurgia marcada pra dia 21 de dezembro... deixa eu me recuperar"; Meire 79d35c1a: "a licença termina dia
# 19 de janeiro, quero começar no final da licença"; DR PREV e277bc0a: "não vou mais ficar com vc porque é online, eu
# gosto pessoalmente"; Paloma 6e958e08: "Eu quero falar pessoalmente / sem ver vocês sem condição". A fala ficava 2 ou 3
# toques para trás e só a última fala era lida. Agora as 2 últimas falas do lead decidem, em qualquer toque.
_MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
          "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
_DATA_DITA = re.compile(r"\b(?:dia )?(\d{1,2})(?:[oº°])?(?:\s*(?:de\s+)?(" + "|".join(_MESES) + r")\b|/(\d{1,2})\b)")
_CONTEXTO_DE_ESPERA = re.compile(r"\b(?:licenca|cirurgia|operac\w*|operar|recuper\w*|termin\w*|acab\w*|depois|quando|"
                                 r"so (?:em|no|na|a partir)|a partir|voltar|volto|deixa\w* (?:pra|para)|retorn\w*)\b")
_FIM_DO_ANO = re.compile(r"\b(?:fim|final) d[oe] ano\b|\bano que vem\b|\bdepois das festas\b|\bem janeiro\b|"
                         # 24/12 (Sousa & Costa fd148427): "Estou de férias só janeiro" e a mensagem aprovada saiu dia 24.
                         r"\bso (?:agora |mesmo |la )?(?:pra |para )?(?:o mes de )?janeiro\b")
_SEM_DATA_30_DIAS = re.compile(r"\b(?:fim|final|termin\w*|acab\w*) (?:da|a|minha) licenca\b|\bdepois da (?:cirurgia|operacao)\b|"
                               r"\bquando (?:eu )?(?:me )?recuper\w*\b|\bdeixa eu (?:me )?recuperar\b")
# "Ano que vem eu já me aposento" é pressa; "no fim do ano eu já não estava mais lá" conta o emprego.
_NAO_E_ESPERA = re.compile(r"\b(?:aposent\w*|estava|terminou|terminei|era|foi|fui|sai|saiu|demit\w*)\b")
_PRESENCIAL_OU_DESISTIU = re.compile(
    r"\b(?:quero|prefiro|gostaria|gosto)\b[^.!?]{0,25}\bpessoalmente\b|\bso (?:presencial|pessoalmente)\b|"
    r"\bnao (?:gosto|quero)\b[^.!?]{0,20}\bonline\b|\bporque e online\b|\bsem ver voces\b|"
    r"\bnao vou mais (?:ficar|continuar|seguir)\b|\bprefiro (?:o )?presencial\b|\b(?:so|quero) (?:por )?ligacao\b|"
    r"\bnao (?:vou )?assin\w+ nada (?:por|pelo) (?:telefone|celular|internet)\b|\bqueria aquela coisa mais presencial\b|"
    # 20/12 (Paloma 2d07e787, Coelho f0fd0dd9): "não faço nada assim, tenho que ir no seu escritório", "só passo meus dados
    # pessoalmente". Em 1ª pessoa e sem ser pergunta.
    r"\bnao (?:vou )?(?:faco|fazer) nada (?:(?:por|pelo) (?:telefone|celular|zap|whats\w*|internet|mensagem)|assim)\b|"
    r"\btenho que ir (?:ai )?(?:no|ao) (?:seu )?escritorio\b(?!\W*\?)|\bso (?:passo|dou|mando|assino)\b[^.!?]{0,25}\bpessoalment\w*")


# 17/12 (tarde): Fabrício b3b7b568 ("Me bloqueia, eu não quero nada") e b7c1f62e (pediu para bloquear) receberam
# retomada; 90fa3c83 ("mandei mensagem sem querer") ouviu "trato seu caso como prioridade"; Elson c7d8f895 (câncer, "não
# foi acidente") e Fabrício 4d6454e3 ("não sofri acidente") seguiram recebendo a venda do Auxílio-Acidente. Valem em
# qualquer fala do lead, não só na última.
_NAO_QUER_CONTATO = re.compile(
    r"\bme bloque\w*|\bbloque(?:ar|ia|ie|iem|a) (?:esse|este|o|meu)? ?(?:numero|contato)\b|\bnao quero nada\b|"
    r"\bpar[ae]m? de (?:me )?(?:mandar|enviar|chamar)\b|\bnao (?:me )?(?:mand|envi)(?:a|e|em) mais\b|"
    r"\b(?:mandei|enviei|foi) (?:a |uma |essa )?(?:mensagem )?sem querer\b|\bnumero errado\b|\bfoi engano\b|"
    r"\bmandei por engano\b|\bmandei mensagem (?:para|pra) voces? errado\b|\bvai (?:se f\w+|tomar no)\b|\bvtnc\b|\bfilh[oa] da put\w+")
_SEM_ACIDENTE = re.compile(r"(?:\bnao (?:tenho|tem|tive|sofri|teve|foi|houve|aconteceu|sofreu) (?:(?:nenhum|nen um|nem um|um|de) )?acidente|"
                           r"\bnunca (?:tive|sofri) (?:nenhum )?acidente|\bnao e (?:caso de |de |sobre )?acidente)\b"
                           r"(?! (?:de|no|do) (?:trabalho|servico|transito|carro|moto))")
# 20/12: "não foi acidente de trabalho" e a lesão de esforço no serviço cortavam lead bom (um já nos dados do contrato).
_LESAO_DO_TRABALHO = re.compile(r"\besforco|\brepetitiv|\bbursite|\btendinite|\bler\b|\btunel\b|\btrabalho pesado|"
                                r"\bpor causa do (?:trabalho|servico)|\bcarreg\w+ peso|\bpeso\b|"
                                r"\bno (?:servico|trabalho)\b|\bfoi (?:trabalhando|no servico)\b|\btrabalhando q\w*|\btrabalh\w* em pe\b|"
                                r"\bsofri um acidente\b")


def _como_no_atendimento(historico: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """O histórico do banco com os nomes que o atendimento usa (a equipe é "atendente")."""
    nomes = {"ia": "você", "automacao": "automacao", "humano": "atendente"}
    return [{"autor": nomes.get(str(m.get("autor")), m.get("autor")), "texto": m.get("texto")} for m in historico or []]


def recusou_seguir(historico: list[dict[str, Any]] | None) -> str:
    """25/12: a mesma leitura de recusa do atendimento, na última vez em que o lead falou."""
    conversa = _como_no_atendimento(historico)
    fim = max((i for i, m in enumerate(conversa) if m["autor"] == "lead"), default=-1) + 1
    comeco = fim
    while comeco and conversa[comeco - 1]["autor"] == "lead":
        comeco -= 1
    return situacoes.recusou_seguir(conversa[:comeco], [str(m["texto"] or "") for m in conversa[comeco:fim]]) if fim else ""


def pendencia_da_casa(historico: list[dict[str, Any]] | None) -> str:
    return situacoes.pendencia_da_casa(_como_no_atendimento(historico))


def nao_quer_contato(historico: list[dict[str, Any]]) -> bool:
    """O lead pediu para bloquear/parar de mandar ou disse que escreveu sem querer, em qualquer fala."""
    return any(_NAO_QUER_CONTATO.search(_normal(m.get("texto"))) for m in historico or [] if m.get("autor") == "lead")


def disse_que_nao_teve_acidente(historico: list[dict[str, Any]]) -> bool:
    falas = [_normal(m.get("texto")) for m in historico or [] if m.get("autor") == "lead"]
    return any(_SEM_ACIDENTE.search(f) for f in falas) and not any(_LESAO_DO_TRABALHO.search(f) for f in falas)


def nao_sabe_ler(historico: list[dict[str, Any]], de_outra_pessoa: bool = False) -> bool:
    """O próprio lead disse que não sabe ler (até na conversa do n8n): lembrete escrito não serve (DR PREV 2597c24d)."""
    from app.cerebro import turno

    if de_outra_pessoa:
        # Conta com mais de um modelo de contrato: "ela é analfabeta" é de quem vai receber (contrato a rogo), não de quem escreve.
        eu = re.compile(r"\b(?:eu|sou|sei|leio|consigo)\b")
        historico = [m for m in historico or [] if eu.search(_normal(m.get("texto")))]
    # "Não sei escrever direito" (7e706c98, b6a3af9e) escreve mal, mas lê: só a leitura conta.
    return any((trecho := turno._nao_le_de_quem_fala(_normal(m.get("texto")))) and re.search(r"\bler\b|\ble\b|\bleio\b|a[nm]al?fab|letra|entendo|assinar", trecho)
               for m in historico or [] if m.get("autor") == "lead" and not str(m.get("texto") or "").startswith(("[O lead enviou", "Usuário enviou")))


def casa_encerrou(historico: list[dict[str, Any]]) -> bool:
    """A casa se despediu encerrando, e o lead não escreveu depois (Renata ebe0a802). 21/12: o lembrete que saiu por cima da
    despedida não a desfaz (a IA encerrou às 18:14, lembrou às 19:15 e de novo às 08:45, e o lead xingou)."""
    for m in reversed(historico or []):
        if m.get("autor") == "lead":
            return False
        fala = str(m.get("texto") or "")
        if "?" not in fala and re.search(r"\b(?:vou encerrar|encerro|encerramos)\b.{0,30}\bpor aqui\b", _normal(fala)):
            return True
    return False


def falas_finais_do_lead(historico: list[dict[str, Any]]) -> str:
    """As 2 últimas falas do lead, juntas (o pedido de espera costuma vir em duas mensagens seguidas)."""
    falas = [str(m.get("texto") or "") for m in historico or [] if m.get("autor") == "lead"]
    return " ".join(falas[-4:])


def presencial_ou_desistiu(texto: str | None) -> bool:
    """O lead disse que só quer atendimento presencial ou que não vai mais seguir pelo online."""
    t = _normal(texto)
    # Quem pede o endereço para ir está interessado: a retomada responde, não para.
    return bool(_PRESENCIAL_OU_DESISTIU.search(t)) and not re.search(r"\bendereco\b|\bonde (?:fica|e|voces)\b", t)


_PASSOU = re.compile(r"\b(?:aposent\w*|estava|fiquei|passei|aconteceu|acidente foi|foi (?:agora|em|no)|terminou|terminei|acabou|era|fui|sai|"
                     r"saiu|demit\w*|datad\w|data de nascimento|atestado|fac[oa] \d\d|fasso|faz(?:er|endo) \d\d|comeca a estudar)\b")
_PEDE_ESPERA = re.compile(r"\b(?:so (?:em|no|na|a partir|depois|ano|(?:pra |para )?(?:o mes de )?janeiro)|a partir d\w|depois (?:d\w )?(?:dia|cirurgia|operacao|festas|ano novo)|"
                          r"deixa\w*|quero|vou|vamos|quando|termina|hora que|retorn\w+|volt\w+|recuper\w*)\b")


def espera_com_data(texto: str | None, agora: Any) -> Any | None:
    """Até quando o lead pediu para esperar: a data dita com contexto de espera (licença, cirurgia, "depois do dia"),
    mais 14 dias se falou em se recuperar; "fim do ano"/"ano que vem" = 5 de janeiro; licença ou cirurgia sem data =
    30 dias. None se não pediu ou se a data já passou."""
    from datetime import timedelta

    t = _normal(texto)
    alvo = None
    # 20/12: 57 falas (nascimento, data do acidente, laudo, "faço 60 em janeiro") viravam "esperar até" e calavam o lead por
    # meses; pedido de verdade eram umas 10.
    if t.startswith(("[", "usuario enviou")) or len(t) > 700 or _PASSOU.search(t) or not _PEDE_ESPERA.search(t):
        return None
    if _CONTEXTO_DE_ESPERA.search(t) and (achado := _DATA_DITA.search(t)):
        dia = int(achado.group(1))
        mes = _MESES.get(achado.group(2) or "") or int(achado.group(3) or 0)
        if 1 <= dia <= 31 and 1 <= mes <= 12:
            try:
                alvo = agora.replace(month=mes, day=dia, hour=9, minute=0, second=0, microsecond=0)
            except ValueError:
                alvo = None
            if alvo is not None and alvo < agora - timedelta(days=60):
                alvo = alvo.replace(year=alvo.year + 1)
            if alvo is not None and re.search(r"\brecuper", t):
                alvo += timedelta(days=14)
    if alvo is None and _FIM_DO_ANO.search(t) and not _NAO_E_ESPERA.search(t):
        alvo = agora.replace(year=agora.year + (1 if agora.month >= 2 else 0), month=1, day=5, hour=9, minute=0,
                             second=0, microsecond=0)
    if alvo is None and _SEM_DATA_30_DIAS.search(t):
        alvo = agora + timedelta(days=30)
    return alvo if alvo is not None and alvo > agora else None


def horas_do_luto(lead: dict[str, Any]) -> float:
    """{{DIAS PAUSA LUTO}} dos Dados do escritório × 24 h (padrão 7 dias = 168 h), dentro de ADIAR_MAX_H."""
    try:
        dias = float(str(valores(lead).get("DIAS PAUSA LUTO") or DIAS_PAUSA_LUTO).replace(",", "."))
    except ValueError:
        dias = DIAS_PAUSA_LUTO
    return float(max(ADIAR_MIN_H, min(ADIAR_MAX_H, round(dias * 24))))


def horario_dito(texto: str | None, agora: Any) -> Any | None:
    """O momento que o lead pediu ("às 13", "depois das 18", "amanhã às 9", "segunda de manhã"), no fuso de `agora`, ou
    None se ele não disse hora (nem dia com período). Hora que já passou hoje vai para amanhã."""
    from datetime import timedelta

    t = _normal(texto)
    amanha = bool(re.search(r"\bamanha\b", t))
    dia = None if amanha else next((n for nome, n in _DIAS_DA_SEMANA.items() if re.search(rf"\b{nome}\b(?: ?feira)?{_NAO_E_DIA}", t)), None)
    hora = minuto = None
    if achado := _HORA_DITA.search(t):
        hora = int(achado.group(1) or achado.group(3))
        minuto = int(achado.group(2) or achado.group(4) or 0)
        if hora > 23 or minuto > 59:
            hora = None
        elif hora <= 11 and _DA_TARDE.search(t):
            hora += 12                          # "às 3 da tarde"
        elif 1 <= hora <= 7 and dia is None and not amanha and not re.search(r"\b(?:manha|madrugada|cedo)\b", t) \
                and (agora.hour, agora.minute) >= (hora, minuto) and (agora.hour, agora.minute) < (hora + 12, minuto):
            hora += 12                          # 20/12 (9d6c945f, 345509dc): "às 5 horas", dito às 14:59, é hoje às 17 h
    if hora is None:
        periodo = next((h for p, h in _PERIODO if re.search(rf"\b{p}\b", t)), None)
        if periodo is None or (dia is None and not amanha):
            return None
        hora, minuto = periodo, 0
    alvo = agora.replace(hour=hora, minute=minuto, second=0, microsecond=0)
    if dia is not None:
        alvo += timedelta(days=(dia - agora.weekday()) % 7 or 7)
    elif amanha:
        alvo += timedelta(days=1)
    elif alvo <= agora:
        alvo += timedelta(days=1)
    return alvo


# 20/12 (Sousa & Costa 504a435a "posso mandar às 18:00", Meire 6581295e "meio-dia eu respondo", Elson 8b3b1eae "até às 16
# horas eu te mando" e 43f4a13c "chego à noite, vou ler e assinar", Coelho b7cc904b "amanhã a partir das 11:40"): o
# lembrete saía 1 h depois, porque a hora só era lida quando o agente do follow-up resolvia adiar.
_PROMETE_ACAO = re.compile(r"\b(?:mando|mandar|envio|enviar|respondo|responder|falo|falar|falamos|converso|conversar|assino|assinar|"
                           r"volto|te chamo|chama|chamar|me liga|ligar|ligo|retorno|abro|vou (?:ler|ver|abrir|olhar)|dou uma (?:olhada|lida))\b")
_HORA_DO_PASSADO = re.compile(r"\b(?:fui|foi|falei|mandei|acidente|aconteceu|cai|sofri|pericia|audiencia|passad[oa]|ontem|trabalho das)\b")


# Número que não é hora marcada: "as 3 fotos", "as 2 folhas", "12 horas por dia"; e o turno de quem "trabalha de noite".
_NAO_E_HORA = re.compile(r"\b(?:as|umas|uns|os|pelas) \d{1,2} (?!horas?\b|nos\b|mais\b|depois\b|vcs\b|voces\b|antes\b)[a-z]{2,}s\b|"
                         r"\b\d{1,2} ?(?:h|horas?) (?:por|ao|de|seguidas|atras) ?(?:dia|noite|servico|trabalho|plantao)?\b(?! (?:manha|tarde))|"
                         r"\btrabalh\w* (?:\w+ )?(?:a|de|da|na) (?:noite|tarde|manha|madrugada)\b")


def hora_combinada(fala: str | None, momento: Any) -> Any | None:
    """A hora em que o lead disse que responde, contada da hora da fala; None se não combinou hora."""
    from datetime import timedelta

    t = _normal(re.sub(r"[^\w: ]+", " ", str(fala or "")))
    if not t or len(t) > 220 or _HORA_DO_PASSADO.search(t) or not (_PROMETE_ACAO.search(t) or re.search(r"\bamanha\b", t)):
        return None
    if em := re.search(r"\bdaqui (?:a |umas? |uns )*(\d{1,2}|uma|duas) horas?\b", t):
        return momento + timedelta(hours={"uma": 1, "duas": 2}.get(em.group(1)) or int(em.group(1)))
    t = _NAO_E_HORA.sub(" ", t)
    t = re.sub(r"\bmeio dia\b", "as 12:00", t)
    t = re.sub(r"(?<!as )(?<![:\d])\b(\d{1,2}) horas\b", r"as \1:00", t)
    if alvo := horario_dito(t, momento):
        return alvo
    if re.search(r"\b(?:a|de|hoje a) noite\b", t) and momento.hour < 19:
        return momento.replace(hour=19, minute=0, second=0, microsecond=0)
    return None


# Revisão de 20/12: quem pede a espera é o INSS ("o INSS mandou aguardar 30 dias"), o atestado vai "até dia 14" (c0b542e4), o
# salário cai "só dia 5", os juros vão "até dia 28" (45927b60): nada disso é o lead pedindo tempo. Quem tem pressa também não.
_ESPERA_DE_OUTRO = re.compile(r"\b(?:inss|pericia|perit[oa]|medic[oa]|justica|juiz|juros|atestado|parcela|boleto)\b|"
                              r"\b(?:pediu|pediram|mandou|mandaram|disse|disseram|falou|falaram|deu|deram)\b")
_EU_ESPERO = re.compile(r"\b(?:vou|prefiro|preciso|quero|posso|melhor) (?:\w+ )?(?:esperar|aguardar)\b|"
                        r"\bme (?:chama|chame|liga|ligue|procura)\b|\b(?:te|lhe) (?:chamo|mando|falo|respondo|procuro|aviso)\b")
_TEM_PRESSA = re.compile(r"\b(?:resolver|receber) (?:isso |logo|rapido|o quanto antes)|\bquanto antes\b|\burgen\w+|\btenho pressa\b")


_EM_N_DIAS = re.compile(r"\b(?:espera\w*|aguarda\w*|aguardo|daqui)\b(?: (?:a|uns|mais|por))* (\d{1,2}|dez|quinze|vinte|trinta) dias\b")


def dias_pedidos(fala: str | None) -> int | None:
    """"Vou esperar mais uns 15 dias" (Gasparotto a28695f0): quantos dias o lead pediu."""
    t = _normal(fala)
    achado = _EM_N_DIAS.search(t)
    if not achado or _NAO_E_PEDIDO.search(t) or _TEM_PRESSA.search(t) or (
            _ESPERA_DE_OUTRO.search(t[max(0, achado.start() - 60):achado.end() + 30]) and not _EU_ESPERO.search(t)):
        return None
    return min(30, {"dez": 10, "quinze": 15, "vinte": 20, "trinta": 30}.get(achado.group(1)) or int(achado.group(1)))


_SO_NO_DIA = re.compile(r"\b(so|ate|depois d[oe]|a partir d[oe])(?: o| no)? dia (\d{1,2})\b(?! (?:de|do) |/)")


def _proximo_dia_do_mes(momento: Any, dia: int) -> Any:
    """O próximo dia N do calendário, 9 h (o último do mês quando ele não tem esse dia). Dito no próprio dia: amanhã."""
    from calendar import monthrange
    from datetime import timedelta

    ano, mes = momento.year, momento.month
    if dia < momento.day:
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    alvo = momento.replace(year=ano, month=mes, day=min(dia, monthrange(ano, mes)[1]), hour=9, minute=0, second=0, microsecond=0)
    return alvo if alvo.date() > momento.date() else alvo + timedelta(days=1)


def prazo_combinado(fala: str | None, momento: Any) -> Any | None:
    """A hora, os dias ("uns 15 dias") ou o dia do mês ("só dia 30") que o lead combinou, contados da hora da fala."""
    from datetime import timedelta

    if alvo := hora_combinada(fala, momento):
        return alvo
    t = _normal(fala)
    if dias := dias_pedidos(fala):
        return momento + timedelta(days=dias)
    if len(t) <= 220 and (achado := _SO_NO_DIA.search(t)) and 1 <= (dia := int(achado.group(2))) <= 31 \
            and not _HORA_DO_PASSADO.search(t) and not re.search(r"\b(?:trabalh\w*|foi|fiquei|estava)\b", t) \
            and not _TEM_PRESSA.search(t) and not _ESPERA_DE_OUTRO.search(t[max(0, achado.start() - 60):achado.end() + 30]):
        promete = bool(_PROMETE_ACAO.search(t) or _EU_ESPERO.search(t))
        # "Só dia 30" basta; "até dia 14" precisa da promessa; "recebo só dia 5" também.
        if promete or (achado.group(1) == "so" and not re.search(r"\b(?:recebo|recebe|pago|cai|vence)\b", t)):
            return _proximo_dia_do_mes(momento, dia)
    return None


_CORTESIA = re.compile(
    r"^(?:(?:ok|okay|blz|beleza|(?:muito )?obrigad[oa]s?|brigad[oa]|obg|valeu|vlw|ta|bom|tabom|tudo|bem|certo|certinho|combinado|amem|"
    r"fi(?:ca|que) com deus|deus (?:te |lhe |o |a )?(?:abencoe|acompanhe)|bom descanso|igualmente|(?:pra |para )?(?:voce|vc|vcs) tambem|"
    r"(?:pra|para) (?:o senhor|a senhora|voce|voces)|(?:eu )?agradeco|gratidao|(?:pel[ao]|por) (?:sua |tua |a )?(?:atencao|informacao|ajuda)|por tudo|"
    r"de td|de tudo|entendi|tranquilo|perfeito|otimo|tmj|show|top|joia|boa|noite|tarde|dia|tenha|uma|um|por enquanto|ate (?:mais|logo)|viu|"
    r"doutora?|dr|dra|moca|amig[oa]|meu|de nada)(?: |$))*$")
_SO_MIDIA = re.compile(r"^\W*(?:\[[^\]]*\]\W*)+$")


def fala_que_vale(historico: list[dict[str, Any]], padrao: Any = None) -> tuple[str, Any]:
    """A última fala do lead que diz alguma coisa (pula "ok", "obrigado", "boa noite" e link) e a hora dela. 20/12: "Não é
    mais preciso" + "Ok" apagava a recusa."""
    falas = [m for m in historico or [] if m.get("autor") == "lead"]
    for m in reversed(falas):
        texto = str(m.get("texto") or "")
        if not _CORTESIA.match(_limpo(texto)) and not _SO_MIDIA.match(texto.strip()):
            return texto, m.get("quando") or padrao
    return (str(falas[-1].get("texto") or ""), falas[-1].get("quando") or padrao) if falas else ("", padrao)


_CASA_VAI_ESPERAR = re.compile(
    r"\bfico no aguardo\b|\bfico aguardando\b|\bsem pressa\b|\bcom calma\b|\bfalamos depois\b|\bate amanha\b|\bme chamar? aqui\b|"
    r"\bquando (?:voce |a senhora |o senhor )?(?:puder|chegar|estiver|quiser|conseguir|terminar|concluir|assinar|ler)\b|\bassim que (?:voce )?(?:puder|conseguir|terminar|concluir)\b")


def casa_aceitou_esperar(historico: list[dict[str, Any]]) -> bool:
    """A casa aceitou esperar ("quando puder, me chama") depois da última fala do lead, sem pergunta de verdade: cobrar 1 h
    depois quebra a promessa (um lead respondeu "Porq essa insistente toda"). Não vale se o lead trouxe um dado."""
    depois: list[str] = []
    for m in reversed(historico or []):
        if m.get("autor") == "lead":
            if re.search(r"\b(?:19|20)\d\d\b", str(m.get("texto") or "")):
                return False
            break
        if m.get("autor") in _AUTORES_DA_CASA:
            depois.append(_normal(m.get("texto")))
    perguntou = any("?" in t and not re.search(r"mais alguma|algo mais|combinado\?", t) for t in depois)
    return not perguntou and any(_CASA_VAI_ESPERAR.search(t) for t in depois[:3])


_RETOMOU = re.compile(r"\b(?:vamos la|bora|(?:quero|podemos|pode|vamos) (?:seguir|continuar|comecar|prosseguir)|pode mandar)\b|"
                      r"\d{3}\D?\d{3}\D?\d{3}|@\w")


# O que não mostra que ele voltou ao roteiro: conversa miúda, ou resposta a uma pergunta da casa sobre quando falar.
_FALA_MIUDA = re.compile(r"^(?:(?:vamos|vou) ver|acho que (?:nao|sim|te falei)|o ?q(?:ue)?\b|quem|como|depois|nao sei|sei la|n$|nao$|sim$|s$)")
_PERGUNTA_DE_AGENDA = re.compile(r"\bme cham\w+|\bretom\w+|\bte cham\w+|\bcombinado\b|\bmais alguma\b|\balgo mais\b|\bde onde a gente\b|"
                                 r"\b(?:segunda|terca|quarta|quinta|sexta|sabado|domingo|amanha)\b|\btudo bem\b")
# O dia é do contato com a gente ("só vou te responder segunda"), não do médico ("falou pra voltar mês que vem").
_DIA_DE_CONVERSA = re.compile(r"\b(?:te|lhe|me|a gente|podemos|vamos)\b|\b(?:fal(?:o|a|ar|amos)|convers\w+|respond\w+|retom\w+|"
                              r"cham\w+|continu\w+)\b")


def _respondeu_ao_roteiro(historico: list[dict[str, Any]], i: int) -> bool:
    """A fala i do lead respondeu, com conteúdo, a uma pergunta da casa sobre o caso."""
    fala = _limpo(historico[i].get("texto"))
    if not fala or _CORTESIA.match(fala) or _FALA_MIUDA.match(fala) or i == 0 or historico[i - 1].get("autor") == "lead":
        return False
    for m in reversed(historico[:i]):
        if m.get("autor") == "lead":
            return False
        perguntas = [q for q in re.findall(r"[^.!?\n]*\?", str(m.get("texto") or "")) if not _PERGUNTA_DE_AGENDA.search(_normal(q))]
        if perguntas:
            return True
    return False


def _dia_ja_combinado(historico: list[dict[str, Any]], dita_em: Any, agora: Any) -> Any | None:
    """20/12 (Elson 1736b722): "Só vou te responder segunda feira" e a conversa miúda depois ("vamos ver", "blz") apagava o
    dia: a cobrança saía no sábado. O último dia pedido nos 7 dias anteriores vale, se ele não quis seguir depois."""
    from datetime import timedelta

    for i, m in reversed(list(enumerate(historico or []))):
        if m.get("autor") != "lead":
            continue
        fala, hora = str(m.get("texto") or ""), (m.get("quando") or dita_em).astimezone(dita_em.tzinfo)
        if dita_em - hora > timedelta(days=7):
            return None
        normal = _normal(fala)
        de_outro = _ESPERA_DE_OUTRO.search(normal) and not _EU_ESPERO.search(normal)
        if not de_outro and (alvo := (quando_pediu([fala], hora) if _SO_O_DIA.match(_limpo(fala)) or _DIA_DE_CONVERSA.search(
                normal) else None) or espera_com_data(fala, hora)):
            return alvo if alvo > agora else None
        if _RETOMOU.search(normal) or _respondeu_ao_roteiro(historico, i):
            return None
    return None


# 31/12: "posso te enviar quinta-feira", "domingo pego esse papel": na triagem é resposta (a conversa segue), mas a cobrança
# espera o dia.
_FAZ_NO_DIA = re.compile(r"\b(?:(?:posso|vou|consigo) (?:te |lhe )?(?:enviar|mandar|passar|pegar)|te (?:envio|mando|passo)|enviarei|mandarei|pegarei|pego ess[ea])\b")


def dia_de_enviar(fala: str | None, agora: Any) -> Any | None:
    t = _limpo(fala)
    dia = next((n for n in _DIAS_DA_SEMANA if re.search(rf"\b{n}\b(?: ?feira)?{_NAO_E_DIA}", t)), None)
    if not dia or len(t) > 160 or not _FAZ_NO_DIA.search(t) or _NAO_E_PEDIDO.search(t):
        return None
    return quando_pediu([f"falamos {dia}"], agora)


def esperar_ate(historico: list[dict[str, Any]], dita_em: Any, agora: Any) -> tuple[Any, str] | None:
    """Até quando o lead pediu para esperar e o motivo, contando da hora em que ELE falou. None = não pediu, ou o prazo já
    passou (aí a retomada sai agora). 20/12: contava da hora do toque, e "amanhã" virava depois de amanhã."""
    from datetime import timedelta

    uteis = [m for m in historico or [] if m.get("autor") == "lead" and not _CORTESIA.match(_limpo(m.get("texto")))
             and not _SO_MIDIA.match(str(m.get("texto") or "").strip())][-2:]
    # Cada fala com a hora dela, da mais nova para a mais antiga. Só conta a anterior se foi dita no mesmo momento: quem volta
    # no dia combinado não é adiado outra vez.
    falas = [(str(m.get("texto") or ""), (m.get("quando") or dita_em).astimezone(dita_em.tzinfo)) for m in reversed(uteis)]
    falas = [f for f in falas if (falas[0][1] - f[1]) < timedelta(minutes=30)]
    alvo, motivo = None, ""
    if falas:
        alvo, motivo = quando_pediu([f for f, _ in reversed(falas)], falas[0][1]), "lead pediu para falar em outro dia"
    # A data dita vale mais que a espera genérica: "Agora só em janeiro" + "Qualquer coisa eu entro em contato" (eeb57b90).
    for fala, hora in falas:
        if alvo is None:
            alvo, motivo = espera_com_data(fala, hora), "lead pediu para esperar até uma data"
    for fala, hora in falas:
        if alvo is None:
            alvo, motivo = prazo_combinado(fala, hora) or dia_de_enviar(fala, hora), "lead combinou a hora"
        if alvo is None and (horas := espera_na_fala(fala)):
            alvo, motivo = horario_dito(fala, hora), "lead disse a hora"
            if alvo is None:
                alvo, motivo = hora + timedelta(hours=horas), "lead pediu para esperar"
                if horas == 24.0:                        # "amanhã" dito à noite é amanhã de dia, não depois de amanhã
                    alvo, motivo = alvo.replace(hour=min(max(hora.hour, 9), 17)), "lead pediu amanhã"
    if alvo is None and casa_aceitou_esperar(historico):
        manha = (dita_em + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        alvo, motivo = manha, "a IA combinou de esperar"
        if dia := _dia_ja_combinado(historico, dita_em, agora):
            alvo, motivo = dia, "lead pediu para falar em outro dia"
    return (alvo, motivo) if alvo is not None and alvo > agora + timedelta(minutes=30) else None


def adiar_para(decisao: "Decisao", ultima_fala: str | None, agora: Any, dita_em: Any = None) -> Any:
    """Quando sai a retomada adiada: o horário que o lead disse, se disse, ou agora + decisao.horas; sempre dentro de
    ADIAR_MIN_H e ADIAR_MAX_H (o horário do escritório é ajustado depois, em regras.ajustar_ao_horario)."""
    from datetime import timedelta

    minimo, maximo = agora + timedelta(hours=ADIAR_MIN_H), agora + timedelta(hours=ADIAR_MAX_H)
    alvo = horario_dito(ultima_fala, dita_em or agora) if decisao.motivo != MOTIVO_LUTO else None
    if alvo is None or alvo < agora:
        alvo = agora + timedelta(hours=decisao.horas or 24)
    return max(minimo, min(maximo, alvo))


MOTIVO_LUTO = "luto"


# ------------------------------------------------------------------ variáveis e voz da etapa
def valores(lead: dict[str, Any]) -> dict[str, str]:
    from app.cerebro import catalogo
    config = lead.get("config_agente") or {}
    return catalogo.valores_das_variaveis(lead.get("nome_agente"), lead.get("escritorio"),
                                          config.get("honorarios") or (lead.get("config_escritorio") or {}).get("honorarios"),
                                          config)


def preencher(texto: str | None, vals: dict[str, str]) -> str:
    """{{ Nome do Escritório }} e companhia trocados; linha com variável sem valor sai (o modelo nunca vê "{{").
    Marcador de mídia [[audio:Nome]] sai sempre, sem virar a URL da mídia de hoje (áudios dinâmicos, migração 021): o
    follow-up nunca manda link, áudio nem vídeo (REGRAS_DA_MENSAGEM) e uma resposta com link é descartada."""
    from app.cerebro import catalogo, salario_minimo
    texto = salario_minimo.atualizar(texto or "")
    return catalogo.preencher_variaveis(catalogo.sem_marcadores_de_midia(texto), vals)[0].strip()


_LINHA_DE_FERRAMENTA = re.compile(r"(@\s*(agente|transfer|an[aá]lise|zapsign|buscar\s*cep)|acionar\s+(a\s+)?tool)", re.I)


def voz_da_etapa(lead: dict[str, Any]) -> str:
    """O roteiro do agente da etapa atual (catálogo: o prompt do papel; produto próprio: a instrução da etapa ou a
    padrão), sem as linhas de transferência e de ferramenta: na retomada o agente só conversa."""
    from app.cerebro import agente as agente_base, produto as produtos
    texto = lead.get("instrucao_etapa") or ""
    if not texto.strip() and lead.get("produto") != "catalogo":
        try:
            texto = agente_base.instrucao_padrao(lead.get("etapa") or "", produtos.carregar(lead.get("produto"), lead.get("config_agente")))
        except Exception:
            texto = ""
    linhas = [l for l in preencher(texto, valores(lead)).split("\n") if not _LINHA_DE_FERRAMENTA.search(l)]
    return "\n".join(linhas).strip()[:VOZ_MAX]


def _regras_do_escritorio(lead: dict[str, Any]) -> str:
    regras_txt = ((lead.get("config_agente") or {}).get("catalogo") or {}).get("regras")
    return preencher(regras_txt, valores(lead))[:3000] if regras_txt else ""


def _prompts_do_followup(lead: dict[str, Any], config: regras.Config) -> tuple[str, str]:
    vals = valores(lead)
    return preencher(config.prompt, vals), preencher(config.por_etapa.get(lead.get("etapa") or ""), vals)


def instrucao_do_passo(config: regras.Config, passo: int, total: int, etapa: str | None = None) -> str:
    """"Tentativa N de T", a instrução que o escritório escreveu para o passo (se escreveu) e o cuidado da última."""
    partes = [f"Tentativa {passo + 1} de {total}."]
    if passo < len(config.passos) and config.passos[passo].instrucao:
        partes.append(config.passos[passo].instrucao)
    if passo == total - 1:
        # 10/12 (dono): a última tentativa não desiste nem se despede ("fico à disposição quando puder"); é a retomada
        # mais forte, com o motivo concreto de responder agora.
        partes.append("Esta é a última tentativa: não se despeça, não diga que fica à disposição nem que vai parar de "
                      "chamar. Use o motivo mais forte e concreto para responder agora.")
    return " ".join(partes)


@dataclass
class Toque:
    """O plano de um toque: o ponto de contato (pelo tempo), o que já foi enviado neste silêncio e as abordagens que
    ainda servem para este lead (estrategia.menu)."""
    passo: int
    total: int
    horas: float = 1.0
    etapa: str | None = None
    familia: str = "previdenciario"
    fatos: dict[str, Any] = field(default_factory=dict)
    enviados: list[str] = field(default_factory=list)      # textos dos toques deste silêncio, do mais antigo ao mais novo
    usadas: list[str] = field(default_factory=list)        # abordagens deles (evento followup_estrategia)
    opcoes: list[str] = field(default_factory=list)
    cabem: list[str] = field(default_factory=list)         # fora do menu, mas servem se o motivo do silêncio pedir
    resposta: str = ""                                     # o que dizer à dúvida que ficou sem resposta
    duvida: bool = False                                   # a última coisa que o lead disse foi uma pergunta sem resposta
    pedida: str = ""                                       # abordagem que o escritório escolheu para este toque, na tela
    nome: str = ""
    parou_no_preco: bool = False                           # ouviu os honorários e calou, ou a última trava dela foi o custo
    atual: str = ""                                        # a abordagem escolhida para esta mensagem (para as travas)
    ultima_da_janela: bool = False                         # último toque livre antes das 24 h do número oficial
    calado_ha: str = ""                                    # "há 22 horas (sexta, 19h40)"
    laudo_decide: bool = False                             # escritório que exige o laudo com CID desta pessoa (triagem_bpc)


_SO_A_FRASE_DO_ANUNCIO = re.compile(r"\bsofri um acidente e (?:fiquei|gostaria|queria)\b|\brequisitos para solicitar\b|"
                                    r"\bacabei de preencher o formulario\b|\b(?:quero saber|gostaria|queria|tenho interesse|mais informac\w*|falar com|tenho direito|"
                                    r"vi o anuncio|possuo direito)\b")


_NAO_DEU_PARA_OUVIR = re.compile(r"nao foi possivel (?:transcrever|ouvir|abrir)|audio (?:nao|que nao) (?:abriu|transcrito)|visualizacao unica")


def audio_perdido(historico: list[dict[str, Any]]) -> bool:
    """A última fala do lead é um áudio (ou mídia) que não deu para ouvir, e a casa ainda não avisou."""
    for m in reversed(historico or []):
        texto = _normal(m.get("texto"))
        if m.get("autor") == "lead":
            return bool(_NAO_DEU_PARA_OUVIR.search(texto))
        if "audio" in texto:
            return False
    return False


_NAO_E_RELATO = re.compile(r"aguardando mensagem|visualizacao unica|resposta automatica|^\W*(?:onde (?:fica|voces)|de onde|voces sao|posso te|quem e voce)|"
                           r"\bvaga\b")


def contou_do_caso(historico: list[dict[str, Any]]) -> bool:
    """O lead contou alguma coisa dele (além da mensagem do anúncio e de "ok", "bom dia")? Só assim a mensagem pode partir
    do que ele viveu."""
    falas = [_normal(m.get("texto")) for m in historico or [] if m.get("autor") == "lead"]
    for i, fala in enumerate(falas):
        if fala.startswith("[formulario do quiz"):
            return True
        if len(fala) < 140 and ((i == 0 or fala == falas[0]) and _SO_A_FRASE_DO_ANUNCIO.search(fala) or _NAO_E_RELATO.search(fala)):
            continue
        if len(fala.split()) >= 3 and not _fala_sem_resposta(fala) and not fala.startswith("[") \
                and not _NAO_DEU_PARA_OUVIR.search(fala):
            return True
    return False


# O motivo do silêncio só muda o plano se uma fala do lead mostrar. 20/12 (revisão): a IA marcava "desconfiança" em quem mandava
# CPF e foto do RG sem reclamar, e a mensagem plantava o receio.
_PROVA_DO_MOTIVO = {
    "desconfianca": re.compile(r"\bgolpe\b|\be verdade\b|\bverdade mesmo\b|\bde onde\b|\bquem (?:e|sao) voce|\bconfi\w+|\bcnpj\b|\boab\b|\bregistro de voces\b|"
                               r"\bmedo\b|\breceio\b|\bnao (?:vou )?(?:passo|passar|dou|dar|mando|mandar) (?:os )?(?:meus?|dados|documentos?|cpf)|\bpessoalmente\b|"
                               r"\bseguranca\b|\bdesconfi\w+"),
    "preco": re.compile(r"\bcaro\b|\bvalor\b|\bcobr\w+|\bpag(?:ar|o|a)\b|\bdinheiro\b|\bporcent\w+|\bparcel\w+|\bhonorari\w+|\bsalarios\b|\bquanto (?:e|custa|fica)\b"),
    "nao_entendeu": re.compile(r"\bnao entend\w+|\bcomo assim\b|\bnao sei o que\b|\bexplica\w*\b|\bconfus\w+|\bo que (?:e|seria) (?:isso|esse)"),
    "acha_que_nao_serve": re.compile(r"\bacho que nao\b|\bnao tenho direito\b|\bja (?:foi|fui) negad\w+|\bnunca (?:paguei|contribui|trabalhei)|\bnao (?:adianta|consigo)\b|"
                                     r"\bfaz (?:muito|tempo)|\bleve\b|\bnao tenho laudo"),
    "emocional": re.compile(r"\bdor(?:es)?\b|\bdoi\b|\bchor\w+|\bdificil\b|\bdepress\w+|\bansiedade\b|\bdoente\b|\bsofr\w+|\btriste\b|\bnao aguento\b|\bcrise\b|"
                            r"\bremedio|\bcirurgia\b|\binternad\w+"),
    "familia": re.compile(r"\b(?:marido|esposa|espos[oa]|filh[oa]|mae|pai|irma|irmao|familia|mulher|net[oa]|sobrinh[oa]|amig[oa])\b"),
    "sem_tempo": re.compile(r"\bocupad\w+|\btrabalh(?:o|ando|ar)\b|\bservico\b|\btempo\b|\bdepois\b|\bamanha\b|\btarde\b|\bcorreria\b|\bagora nao\b"),
    "dificuldade_tecnica": re.compile(r"\bnao (?:consig\w+|consegui|abr\w+|carreg\w+|foi)\b|\btrav\w+|\berro\b|\bcelular\b|\blink\b|\bcodigo\b|\bnao sei (?:mexer|assinar|escrever|ler)"),
    "duvida_sem_resposta": re.compile(r"\?|\b(?:quanto|a?onde|como|quando|qual|quais|tenho direito|gostaria de saber|queria saber)\b"),
}


def motivo_provado(silencio: str, historico: list[dict[str, Any]]) -> str:
    """O motivo, se uma das 4 últimas falas do lead o mostra; senão "sem_sinal"."""
    padrao = _PROVA_DO_MOTIVO.get(silencio)
    falas = [str(m.get("texto") or "") for m in historico or [] if m.get("autor") == "lead"][-4:]
    if padrao is None:
        return silencio
    return silencio if any(padrao.search(_normal(f)) for f in falas) else "sem_sinal"


def duvida_aberta(historico: list[dict[str, Any]]) -> bool:
    """A última fala que vale do lead é uma pergunta, e a casa não respondeu nada além de outra pergunta."""
    fala, _ = fala_que_vale(historico)
    if "?" not in fala and not re.search(r"\b(?:tenho direito|gostaria de saber|queria saber|quanto (?:custa|cobra|fica)|onde fica)\b", _normal(fala)):
        return False
    if sum(m.get("autor") == "lead" for m in historico or []) < 2:
        return False                                      # a mensagem do anúncio também pergunta
    depois = _da_casa_depois_do_lead(historico)
    return bool(depois) and all("?" in t or len(t) < 60 for t in depois)


def citacao_do_lead(citacao: str, historico: list[dict[str, Any]], enviados: list[str] | None = None) -> str:
    """A fala que o agente de follow-up disse ser do lead, se é mesmo dele (metade das palavras está numa fala dele) e se
    nenhuma retomada deste silêncio já a usou (citar o mesmo "bico" em 4 toques seguidos soa a robô)."""
    palavras = [p for p in re.findall(r"\w+", _normal(citacao)) if len(p) >= 4]
    if not palavras:
        return ""
    ja_usadas = _normal(" ".join(enviados or []))
    if sum(p in ja_usadas for p in palavras) * 2 >= len(palavras):
        return ""
    for m in historico or []:
        if m.get("autor") == "lead" and sum(p in _normal(m.get("texto")) for p in palavras) * 2 >= len(palavras):
            return citacao
    return ""


def tempo_calado(ultima_fala: Any, agora: Any) -> str:
    """"há 22 horas (sexta, 19h40)": sem isso a IA não sabe que o "amanhã" do lead já passou. `agora` no fuso do escritório."""
    if ultima_fala is None or agora is None:
        return ""
    horas = max(0, round((agora - ultima_fala).total_seconds() / 3600))
    local = ultima_fala.astimezone(agora.tzinfo)
    dia = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")[local.weekday()]
    quanto = f"{horas} hora{'s' if horas != 1 else ''}" if horas < 48 else f"{round(horas / 24)} dias"
    return f"há {quanto} ({dia}, {local:%d/%m às %Hh%M})"


def planejar(lead: dict[str, Any], config: regras.Config, passo: int, total: int, historico: list[dict[str, Any]], *,
             enviados: list[str] | None = None, usadas: list[str] | None = None, recentes: list[str] | None = None,
             agora: Any = None) -> Toque:
    """O plano do toque para este lead (sem IA)."""
    from app.cerebro import bpc_tod, catalogo

    horas = config.passos[passo].apos_horas if passo < len(config.passos) else 1.0
    depois = config.passos[passo + 1].apos_horas if passo + 1 < len(config.passos) else None
    familia = catalogo.familia_do_produto(lead.get("config_agente") or {})
    if familia == "previdenciario" and "acidente" in str(lead.get("produto") or "").lower():
        familia = "auxilio_acidente"                  # produto próprio, sem slug do catálogo
    familia = bpc_tod.chave_do_followup(familia, lead.get("config_agente"))
    if _fala_de_outro_beneficio(familia, historico):
        familia = "previdenciario"                    # sem fato pronto: não vende o BPC a quem perguntou do auxílio-acidente
    fatos = dict(lead.get("fatos_ditos") or {})
    falas = bpc_tod.falas_do_lead(lead.get("config_agente"),
                                  [str(m.get("texto") or "") for m in historico or [] if m.get("autor") == "lead"])
    junto = _normal(" ".join(falas))
    if _SEM_TRABALHAR.search(junto):
        fatos[estrategia.SEM_TRABALHAR] = "sim"
    if burnout.e_burnout(lead.get("config_agente")) and burnout.caminho_do_adoecimento([_normal(f) for f in falas]):
        fatos[estrategia.ADOECEU] = "sim"
    if not fatos.get("beneficiario_idade") and (idade := re.search(r"\b(?:tenho|tem|estou com|fiz) (\d\d)(?: anos)?\b", junto)):
        fatos["beneficiario_idade"] = idade.group(1)
    etapa, contou = lead.get("etapa"), contou_do_caso(historico)
    regra = catalogo.triagem_bpc(lead.get("config_agente") or {})
    laudo_decide = regra is not None and regra.laudo_decide(fatos)
    toque = Toque(passo=passo, total=total, horas=horas, etapa=lead.get("etapa"), familia=familia, fatos=fatos,
                  enviados=list(enviados or []), usadas=list(usadas or []),
                  ultima_da_janela=lead.get("tipo_canal") == "oficial" and 12 < horas < regras.JANELA_OFICIAL_H
                  and (depois is None or depois >= regras.JANELA_OFICIAL_H),
                  calado_ha=tempo_calado(lead.get("ultima_mensagem_lead_em"), agora),
                  resposta=estrategia.resposta_da_duvida(_normal(" ".join(falas[-3:])), etapa, familia, laudo_decide),
                  laudo_decide=laudo_decide,
                  duvida=duvida_aberta(historico),
                  nome=str(lead.get("nome") or "").split(" ")[0])
    if toque.duvida and honorarios_apresentados(_casa_depois(historico)) and _PROVA_DO_MOTIVO["preco"].search(_normal(fala_que_vale(historico)[0])):
        toque.duvida, toque.resposta = False, ""          # perguntou quanto custa e a casa já explicou os honorários
    toque.opcoes = estrategia.menu(etapa, horas, familia, fatos, toque.usadas, contou_do_caso=contou)
    if recentes:                                          # de outro silêncio, nos últimos 7 dias: vai para o fim da fila
        toque.opcoes.sort(key=lambda a: a in recentes)
    em_venda = etapa in ("closer", "contratos", "assinatura")
    if estrategia.momento(horas) == "primeiro":
        toque.opcoes = [a for a in toque.opcoes if a != "videochamada"] or toque.opcoes
    momento_atual = estrategia.momento(horas)
    if em_venda and _FALOU_DE_VIDEOCHAMADA.search(_normal(" ".join(str(m.get("texto") or "") for m in historico or []))):
        toque.opcoes = [a for a in toque.opcoes if a != "videochamada"] or ["confianca"]      # já oferecida ou já respondida
    elif em_venda and momento_atual != "primeiro" and trava_do_lead(historico, etapa) == "medo" and "videochamada" not in toque.usadas:
        toque.opcoes = ["videochamada", *[a for a in toque.opcoes if a != "videochamada"]][:4]
    # Dono, 20/12: quem parou nos honorários ouvia "não tira nada do bolso" só no 7º dia. O preço é respondido primeiro.
    toque.parou_no_preco = parou_nos_honorarios(historico, etapa)
    if toque.parou_no_preco and "custo_zero" not in toque.usadas and toque.opcoes[0] != "videochamada":
        toque.opcoes = ["custo_zero", *[a for a in toque.opcoes if a != "custo_zero"]][:4]
    # A que o escritório marcou para um toque seguinte fica guardada para ele (senão sairia antes e a escolha se perderia).
    guardadas = {p.abordagem for p in config.passos[passo + 1:] if p.abordagem}
    toque.opcoes = [a for a in toque.opcoes if a not in guardadas] or toque.opcoes
    toque.pedida = config.passos[passo].abordagem if passo < len(config.passos) else ""
    if toque.pedida and toque.pedida not in toque.usadas and estrategia.serve(toque.pedida, etapa, familia, fatos, contou_do_caso=contou):
        toque.opcoes = [toque.pedida, *[a for a in toque.opcoes if a != toque.pedida]][:4]
    elif toque.duvida and "responder_duvida" not in toque.usadas:
        toque.opcoes = ["responder_duvida", *[a for a in toque.opcoes if a != "responder_duvida"]][:4]
    if not (toque.duvida or toque.resposta):              # sem dúvida de verdade, "vi que ficou uma pergunta sua" é invenção
        toque.opcoes = [a for a in toque.opcoes if a != "responder_duvida"] or toque.opcoes
    toque.cabem = [a for a in estrategia.ABORDAGENS if a not in toque.usadas and a not in toque.opcoes
                   and estrategia.serve(a, etapa, familia, fatos, contou_do_caso=contou)
                   and (a != "responder_duvida" or toque.duvida or toque.resposta)
                   and (a != "videochamada" or momento_atual != "primeiro")      # 1 h depois é cedo para isso
                   and (a != "videochamada" or not _FALOU_DE_VIDEOCHAMADA.search(_normal(" ".join(
                       str(m.get("texto") or "") for m in historico or []))))]
    return toque


_FALOU_DE_VIDEOCHAMADA = re.compile(r"\bvideo ?chamada\b|\b(?:chamada|ligacao) (?:de|por) video\b")
_ASSUNTO_HONORARIOS = re.compile(r"\bhonorari\w*|\bso paga se\b|\bformas? de pagamento\b")


def _casa_depois(historico: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """As mensagens da casa depois da última fala do lead."""
    ultima = max((i for i, m in enumerate(historico or []) if m.get("autor") == "lead"), default=-1)
    return list(historico or [])[ultima + 1:]


def parou_nos_honorarios(historico: list[dict[str, Any]], etapa: str | None) -> bool:
    """No Closer: depois da última fala do lead, a casa explicou ou perguntou dos honorários e ele calou; ou a última trava
    dele foi o custo."""
    if etapa != "closer":
        return False
    if trava_do_lead(historico, etapa) == "preco":
        return True
    depois = _da_casa_depois_do_lead(historico)
    return honorarios_apresentados(historico) and any(
        _MIDIA_DE_HONORARIOS.search(str(t)) or _ASSUNTO_HONORARIOS.search(_normal(t)) for t in depois)


_SEM_TRABALHAR = re.compile(r"\bnao (?:estou|to|tou|consigo|posso|aguento) (?:mais )?(?:trabalh\w*)\b|\bdesempregad\w*\b|"
                            r"\bsem trabalhar\b|\bparei de trabalhar\b|\bafastad[oa] (?:do|pelo)\b")
_BENEFICIO_CITADO = {"auxilio_acidente": re.compile(r"\bauxilio[ -]?acidente\b"),
                     "bpc": re.compile(r"\b(?:bpc|bbc|loas)\b"),
                     "salario_maternidade": re.compile(r"\b(?:salario|auxilio|licenca)[ -]?maternidade\b")}


def _fala_de_outro_beneficio(familia: str, historico: list[dict[str, Any]]) -> bool:
    """O lead só citou um benefício que não é o deste produto."""
    falas = " ".join(_normal(m.get("texto")) for m in historico or [] if m.get("autor") == "lead")
    citados = {nome for nome, padrao in _BENEFICIO_CITADO.items() if padrao.search(falas)}
    do_produto = "bpc" if "bpc" in familia else familia
    return bool(citados) and do_produto in _BENEFICIO_CITADO and do_produto not in citados


def abordagem_do_toque(decisao: Decisao, toque: Toque, historico: list[dict[str, Any]]) -> str:
    """A abordagem final (_abordagem_final). Se virou preço ou videochamada e não era a ideia de quem decidiu, a orientação
    dele fala de outra coisa e sai: a mensagem de preço vinha sem o preço."""
    final = _abordagem_final(decisao, toque, historico)
    if final in ("custo_zero", "videochamada") and final != decisao.abordagem:
        decisao.orientacao = ""
    return final


def _abordagem_final(decisao: Decisao, toque: Toque, historico: list[dict[str, Any]]) -> str:
    """A abordagem final: dúvida aberta e escolha do escritório primeiro; depois o plano do ponto de contato, que só cede ao
    motivo que uma fala do lead prova."""
    decisao.silencio = motivo_provado(decisao.silencio, historico)
    if toque.opcoes and toque.opcoes[0] in (toque.pedida, "responder_duvida", "videochamada"):
        return toque.opcoes[0]
    if decisao.silencio == "desconfianca" and estrategia.momento(toque.horas) != "primeiro" \
            and "videochamada" in [*toque.opcoes, *toque.cabem]:
        return "videochamada"                             # receio dito por ela, do Closer em diante: a equipe aparece
    if toque.parou_no_preco and toque.opcoes[:1] == ["custo_zero"]:
        return "custo_zero"
    return estrategia.escolher(decisao.abordagem, decisao.silencio, toque.opcoes, toque.cabem, momento_do_toque=estrategia.momento(toque.horas))


def _ja_enviados(toque: Toque | None) -> str:
    if not toque or not toque.enviados:
        return ""
    nomes = [estrategia.ABORDAGENS[a].nome for a in toque.usadas if a in estrategia.ABORDAGENS]
    return ("# RETOMADAS JÁ ENVIADAS NESTE SILÊNCIO (sem resposta)\n"
            + "\n".join(f"{i}. {re.sub(r'\s+', ' ', t).strip()}" for i, t in enumerate(toque.enviados, 1))
            + (f"\nAbordagens já usadas: {', '.join(nomes)}." if nomes else "")
            + "\nA de agora tem de ser diferente: outra ideia, outra abertura e outro jeito de perguntar no fim. Não cite de "
              "novo a fala dela que essas já citaram.")


# ------------------------------------------------------------------ sistemas
def sistema_do_decisor(lead: dict[str, Any], config: regras.Config) -> str:
    """Só o que é fixo por agente e etapa: o mesmo prefixo para todo lead da etapa (cache do provedor). A hora e a
    tentativa mudam a cada chamada e vão no fim do conteúdo (`conteudo_do_decisor`)."""
    geral, da_etapa = _prompts_do_followup(lead, config)
    etapa = lead.get("etapa") or "conversa"
    return "\n\n".join(filter(None, [
        f"Você é o agente de follow-up do escritório {lead.get('escritorio') or ''}. A pessoa parou de responder na etapa "
        f"\"{etapa}\". Você pensa como um vendedor consultivo experiente: entende por que ESTA pessoa parou e escolhe o "
        f"ângulo que a traz de volta, diferente dos que ela já recebeu. Quem escreve a mensagem é o agente da conversa "
        f"({lead.get('nome_agente') or 'a atendente'}).",
        "# PROMPT DE FOLLOW-UP\n" + geral if geral else "",
        "# FOLLOW-UP DESTA ETAPA\n" + da_etapa if da_etapa else "",
        GUIA_DAS_FUNCOES,
    ]))


def conteudo_do_decisor(historico: list[dict[str, Any]], config: regras.Config, passo: int, total: int,
                        agora_txt: str, etapa: str | None = None, toque: Toque | None = None) -> str:
    """A conversa (mais antiga primeiro) e, por último, a hora, a tentativa e o menu do toque: o que muda entre chamadas
    fica no fim."""
    ponto = ponto_da_retomada(historico, etapa, toque)
    plano = ""
    if toque and toque.opcoes:
        plano = (f"# MENU DO TOQUE ({estrategia.OBJETIVO_DO_MOMENTO[estrategia.momento(toque.horas)]})\n"
                 + estrategia.guia_do_menu(toque.opcoes))
        if fora := [a for a in toque.cabem if a in estrategia.RESOLVEM_MOTIVO]:
            plano += "\nTambém pode, só se uma fala dela mostrar que é este o motivo:\n" + estrategia.guia_do_menu(fora)
    return "\n\n".join(filter(None, [
        "Conversa até aqui (mais antiga primeiro):\n" + (conversa_em_texto(historico) or "(vazia)"),
        _ja_enviados(toque), plano,
        f"Agora: {agora_txt}. {instrucao_do_passo(config, passo, total, etapa)}"
        + (f"\nA última fala dela foi {toque.calado_ha}." if toque and toque.calado_ha else "") + (f"\n{ponto}" if ponto else "")]))


def sistema_do_agente_do_lead(lead: dict[str, Any], config: regras.Config, passo: int, total: int,
                              orientacao: str = "", historico: list[dict[str, Any]] | None = None,
                              toque: Toque | None = None, decisao: Decisao | None = None) -> str:
    """O agente da etapa atual escreve a retomada com a voz dele. Primeiro o que é fixo por agente e etapa (cache do
    provedor); no fim, o que é deste lead e deste toque: a abordagem, os fatos permitidos e o que já foi enviado."""
    geral, da_etapa = _prompts_do_followup(lead, config)
    voz = voz_da_etapa(lead)
    regras_esc = _regras_do_escritorio(lead)
    toque = toque or planejar(lead, config, passo, total, historico or [])
    abordagem = (decisao.abordagem if decisao else "") or (toque.opcoes[0] if toque.opcoes else "pergunta_com_motivo")
    citacao = citacao_do_lead(decisao.citacao, historico or [], toque.enviados) if decisao else ""
    return "\n\n".join(filter(None, [
        f"Você é {lead.get('nome_agente') or 'a atendente'}, do escritório {lead.get('escritorio') or ''}, a mesma "
        f"pessoa que está conduzindo esta conversa pelo WhatsApp.",
        "# SEU ROTEIRO NESTA ETAPA (é assim que você conversa; agora você só vai retomar)\n" + voz if voz else "",
        "# REGRAS GERAIS DO ESCRITÓRIO\n" + regras_esc if regras_esc else "",
        REGRAS_DA_MENSAGEM,
        "# COMO RETOMAR\n" + geral if geral else "",
        "# NESTA ETAPA\n" + da_etapa if da_etapa else "",
        # 07/12: "Oi, Lawchat!" (o nome do contato no WhatsApp). Só o nome que a pessoa disse na conversa.
        (f"Chame a pessoa só pelo primeiro nome: {str(lead.get('nome')).split()[0]}."
         if str(lead.get("nome") or "").split() else
         "Você não sabe o nome da pessoa: não use nome nenhum (nunca o nome do contato no WhatsApp)."),
        _ja_enviados(toque),
        instrucao_do_passo(config, passo, total, lead.get("etapa")),
        estrategia.bloco_da_abordagem(abordagem, familia=toque.familia, fatos=toque.fatos, etapa=toque.etapa,
                                      apos_horas=toque.horas, ultima_da_janela=toque.ultima_da_janela),
        f"RESPOSTA QUE VOCÊ PODE DAR À DÚVIDA DELA (com as suas palavras): {toque.resposta}."
        if toque.resposta and abordagem == "responder_duvida" else "",
        f"A última fala dela foi {toque.calado_ha}." if toque.calado_ha else "",
        f"O que ELA disse e vale usar: \"{citacao}\"" if citacao else "",
        "Orientação para esta retomada: " + orientacao if orientacao else "",
        ponto_da_retomada(historico or [], lead.get("etapa"), toque),
    ]))


# ------------------------------------------------------------------ ponto em que a conversa parou (sem IA)
# 14/12 (Coelho e Paloma, leads 7ced4519, 8480adbb, 0a50c42b): a IA pediu o nome (ou a data do acidente), o lead não
# respondeu e a retomada veio "Tá certo. E qual era a sua profissão...?" (a próxima do roteiro, como se o nome tivesse
# vindo) ou com a pergunta do exemplo do prompt da etapa (a limitação). E no Closer (6e792022, c9e8db83, 03770999,
# 4aafea34; Fernando e2812fb0) todo toque pedia "Posso começar a sua ficha?" antes de o lead ver as vantagens e os
# honorários; o "sim" do lead a isso abria o Closer do começo. O motor diz aos dois agentes qual pergunta ficou pendente
# e se os honorários já foram apresentados; quem escreve continua sendo o agente da etapa.
_AUTORES_DA_CASA = ("ia", "você", "automacao")
_MIDIA_DE_HONORARIOS = re.compile(r"\[m[ií]dia enviada:[^\]]*honorari", re.I)
_EXPLICACAO_ENVIADA = re.compile(r"\[[^\]]*(?:como[-_ ]funciona|explicando)[^\]]*\]|\bcertinho como funciona\b", re.I)


def honorarios_apresentados(historico: list[dict[str, Any]]) -> bool:
    """O áudio, o vídeo ou o texto que diz quanto o escritório cobra já está na conversa. "Só paga se for aprovado" sozinho não
    conta, nem "parcelas de mais de 5 anos podem ficar de fora" (27/12, Sousa & Costa a3c6e205)."""
    from app.cerebro import conta_honorarios

    return conta_honorarios.ja_apresentados([str(m.get("texto") or "") for m in historico or [] if m.get("autor") != "lead"])


# 17/12 (noite, Renata c8e9d28b): "Bom dia", "Blz" e "Kk" depois da pergunta da data não a respondem; o toque tratou
# como respondida e veio "Só falta você me contar se o acidente deixou alguma limitação".
_FALA_SEM_RESPOSTA = re.compile(r"^(?:k{2,}|(?:ha|he|rs)+|blz|beleza|ok|okay|oi+|ola|e ai|bom dia|boa tarde|boa noite|"
                                r"tudo bem|td bem|obrigad[oa]|obg|valeu|vlw|amem|\W*)$")


def _fala_sem_resposta(texto: str) -> bool:
    from app.cerebro.turno import normalizar_texto
    limpo = re.sub(r"[^\w ]+", " ", normalizar_texto(texto or "")).strip()
    limpo = re.sub(r"\s+", " ", limpo)
    return not limpo or bool(_FALA_SEM_RESPOSTA.match(limpo))


def _da_casa_depois_do_lead(historico: list[dict[str, Any]]) -> list[str]:
    depois: list[str] = []
    primeira = next((_normal(m.get("texto")) for m in historico if m.get("autor") == "lead"), "")
    for indice, m in reversed(list(enumerate(historico))):
        if m.get("autor") == "lead" and len(primeira) >= 15 and _normal(m.get("texto")) == primeira and any(
                x.get("autor") in _AUTORES_DA_CASA for x in historico[:indice]):
            continue     # 19/12 (Renata db84793c, 8802ae01): o texto do anúncio mandado de novo não responde a data
        if m.get("autor") == "lead" and _fala_sem_resposta(str(m.get("texto") or "")):
            continue                              # "Kk", "Blz", "Bom dia": não responde a pergunta pendente
        if m.get("autor") == "lead":
            break
        if m.get("autor") in _AUTORES_DA_CASA:
            depois.insert(0, str(m.get("texto") or ""))
    return depois


def pergunta_pendente(historico: list[dict[str, Any]]) -> str:
    """A última pergunta que a casa (IA ou toque anterior) fez depois da última fala do lead; "" se não há."""
    for texto in reversed(_da_casa_depois_do_lead(historico)):
        frases = [f.strip() for f in re.findall(r"[^.!?\n]+\?", texto) if f.strip()]
        frases = [f for f in frases if not _PERGUNTA_QUE_NAO_VOLTA.search(_normal(f)) and not aposentadoria_a_toa([f], historico)]
        if frases:
            return frases[-1][:300]
        if pedidos := [f.strip() for f in re.split(r"(?<=[.!])\s+|\n+", texto) if _PEDE_UM_DADO.search(_normal(f))]:
            return pedidos[-1][:300]                       # "Me informe seu nome completo.": pedido sem "?"
    return ""


_PEDE_UM_DADO = re.compile(r"\b(?:informe|informa|envie|envia|mande|manda|passe|passa|digite|diga|conte|confirme)\b[^.]{0,60}\b(?:nome|cpf|"
                           r"rg|cnh|cep|endereco|numero|cidade|e ?mail|estado civil|profissao|data|mes|ano)\b")
_DISSE_SIM = re.compile(r"^\W*(?:sim|pode|claro|quero|vamos|bora|com certeza|isso|s)\b")


def convite_ja_aceito(historico: list[dict[str, Any]]) -> bool:
    """O lead já disse sim ao convite ("posso começar?") e a casa perguntou a mesma coisa de novo em vez de seguir."""
    from app.cerebro import turno

    for i in range(len(historico or []) - 1, 0, -1):
        if historico[i].get("autor") != "lead":
            continue
        antes = next((str(m.get("texto") or "") for m in reversed(historico[:i]) if m.get("autor") in _AUTORES_DA_CASA), "")
        perguntas = re.findall(r"[^.!?\n]+\?", antes)
        if not perguntas or not _CONVITE.search(_normal(perguntas[-1])) or not _DISSE_SIM.match(_normal(historico[i].get("texto"))):
            return False
        depois = [q for m in historico[i + 1:] if m.get("autor") in _AUTORES_DA_CASA
                  for q in re.findall(r"[^.!?\n]+\?", str(m.get("texto") or ""))]
        return any(turno._mesmo_assunto_da_pergunta(q, perguntas[-1]) for q in depois)
    return False


# 20/12 (Elson 61a8ba67, Renata f95c2fcc): "O que quis dizer com Opa?" não é pergunta do caso: nunca é retomada.
_PERGUNTA_QUE_NAO_VOLTA = re.compile(r"\bquis dizer\b|\btem mais alguma coisa sobre o seu caso\b")


def aposentadoria_a_toa(textos: list[str], historico: list[dict[str, Any]]) -> bool:
    """Pergunta de aposentadoria no Auxílio-Acidente sem o lead ter tocado no assunto (Coelho af0f20fb, 1d0e1651, 4c840633;
    Gasparotto dee8c40d; Cleyton 20875120): não é pergunta do roteiro. No BPC a renda da casa pode ser aposentadoria."""
    # "Recebe algum benefício, como auxílio-doença, aposentadoria ou outro?" é outra pergunta, e vale.
    if not any("aposent" in _normal(q) and not re.search(r"\bauxilio|\bpensao\b|\boutro\b|\bqual\b", _normal(q)) for t in textos for q in re.findall(r"[^.!?\n]+\?", t or "")):
        return False
    lead = _normal(" ".join(str(m.get("texto") or "") for m in historico or [] if m.get("autor") == "lead"))
    casa = _normal(" ".join(str(m.get("texto") or "") for m in historico or [] if m.get("autor") != "lead"))
    return "aposent" not in lead and "acidente" in casa and not re.search(r"\bbpc\b|\bloas\b", casa + " " + lead)


# 20/12 (DR PREV 946933a5, Elson 6d433465 e 26fa782f, Paloma 6e958e08, Meire 7693b8fa e 98af85a1, Coelho 6d21e859, Alves
# ff1e51c9): o lembrete pedia nome e CPF, ou repetia "só paga se for aprovado", a quem disse que tem medo ou achou caro.
_TRAVA_DE_MEDO = re.compile(r"\bmedo\b(?! d[eao] (?:errar|desligar|cirurgia|operar|piorar|cair|perder|atrapalh\w*|altura|nao \w+r)\b)|\bgolp\w*|\bconfianca\b|\bnao confi\w*|\bhonest\w*|\bmentir\w*|\bveracidade\b|\bpresidio\b|\bdesconfi\w*|"
                   r"\breceio\b|\bcnpj\b|\boab\b")
_TRAVA_DE_PRECO = re.compile(r"\bcaro\b|\b(?:muito|bem|meio|ta|e) cara\b|\bpuxado o valor\b|\bvalor\b.{0,20}\bpuxado\b|\bparcel\w*|\bexplora\w*|\bbarato\b|\bcompensa\b|\bcusto beneficio\b|"
                    r"\bexemplo de calculo\b|\bfico com nada\b|\banos pagando\b|\b\d+ salarios?\b.{0,40}(?:%|\bpor cento\b|\?)")


def trava_do_lead(historico: list[dict[str, Any]], etapa: str | None) -> str | None:
    """"medo" ou "preco" quando foi isso que o lead disse por último; só no Closer, nos Contratos e na assinatura."""
    if etapa not in ("closer", "contratos", "assinatura"):
        return None
    # Só o último bloco de falas dele: quem achou caro, ouviu a resposta e disse "sim" ou mandou o nome já passou da trava
    # (75e1cb84) e o lembrete volta a pedir o dado. "Ok" não conta como aceite.
    bloco: list[str] = []
    for m in reversed(historico or []):
        texto = str(m.get("texto") or "")
        if m.get("autor") == "lead" and not _fala_sem_resposta(texto):
            bloco.append(texto)
        elif m.get("autor") != "lead" and bloco:
            break
    # Áudio longo conta o caso ("tenho medo de abaixar a cabeça"): só fala curta é trava.
    falas = _normal(" | ".join(f for f in bloco if len(f) <= 200))
    return "medo" if _TRAVA_DE_MEDO.search(falas) else "preco" if _TRAVA_DE_PRECO.search(falas) else None


def _calado_desde_as_perguntas(historico: list[dict[str, Any]]) -> bool:
    """O lead não disse nada depois de pelo menos 2 perguntas da casa (todas depois da última fala dele)."""
    return sum(1 for t in _da_casa_depois_do_lead(historico) if "?" in t) >= 2


# 19/12 (dono; 11 leads de 18 e 19/12: Renata 9411d8de, Viana e2539be1, Baruffi c386138c, Elson b94cd92e): sem a data do
# acidente (ou sem saber para quem é o benefício), o lembrete já perguntava a profissão, a carteira ou a idade, porque o
# lead tinha mandado um contato, "Passando dificuldade" ou "Vocês são de Porto Alegre?" no meio. Sem essas duas respostas
# não há caso: o lembrete volta nelas ou só chama o lead, nunca segue o roteiro.
_ESSENCIAIS = ("para_quem", "data:acidente")
_FALOU_DO_TEMPO = re.compile(r"\b(?:nao (?:me )?(?:lembro|sei|recordo)|vou (?:ver|olhar|procurar|confirmar)|passad[oa]|faz|anos?|"
                             r"mes(?:es)?|semanas?|ontem|hoje)\b|\d")


def _essencial_sem_resposta(historico: list[dict[str, Any]]) -> tuple[str, int] | None:
    """(a pergunta, quantas vezes) que a casa fez sobre para quem é ou a data do acidente e o lead nunca respondeu."""
    from app.cerebro import insistencia

    primeira = next((_normal(m.get("texto")) for m in historico or [] if m.get("autor") == "lead"), "")
    for assunto in _ESSENCIAIS:
        pergunta, vezes = "", 0
        for m in historico or []:
            texto = str(m.get("texto") or "")
            if m.get("autor") in _AUTORES_DA_CASA:
                frases = [f.strip() for f in re.findall(r"[^.!?\n]+\?", texto) if assunto in insistencia.assuntos(f.strip())]
                if frases:
                    pergunta, vezes = pergunta or frases[-1][:300], vezes + 1
            elif vezes and m.get("autor") == "lead" and _normal(texto) != primeira and (
                    insistencia._respondeu(texto, assunto) or (assunto == "data:acidente" and _FALOU_DO_TEMPO.search(_normal(texto)))):
                break
            elif m.get("autor") == "lead" and insistencia._respondeu(texto, assunto) and assunto == "data:acidente" \
                    and re.search(r"\b(?:19|20)\d\d\b", texto):
                break
        else:
            if vezes and not _conversa_ja_seguiu(historico, assunto):
                return pergunta, vezes
    return None


def _conversa_ja_seguiu(historico: list[dict[str, Any]], assunto: str) -> bool:
    """Depois da pergunta essencial, a casa perguntou outro dado e o lead respondeu: a conversa andou sem ela."""
    from app.cerebro import insistencia

    perguntou = outra = False
    for m in historico:
        texto = str(m.get("texto") or "")
        if m.get("autor") == "lead":
            if outra and not _fala_sem_resposta(texto):
                return True
        elif m.get("autor") in _AUTORES_DA_CASA and "?" in texto:
            essencial = assunto in insistencia.assuntos(texto)
            perguntou, outra = perguntou or essencial, perguntou and not essencial
    return False


def alvo_da_retomada(historico: list[dict[str, Any]], fatos: dict[str, Any] | None = None) -> tuple[str, str]:
    """De onde retomar: ("pendente", a pergunta) | ("leve", "") quando ela já foi feita 2 vezes e o lead não respondeu |
    ("proxima", a pergunta esgotada) quando ele falou do assunto sem fechar a resposta | ("respondida", a pergunta) quando a
    resposta já está nos fatos | ("", "") sem pergunta parada."""
    # 23/12 (Sousa & Costa 5782e449): "me acidentei antes de ontem" (dezembro de 2026 anotado) e três follow-ups pedindo a data.
    if fatos and (feita := next((p for p in (pergunta_pendente(historico), (_essencial_sem_resposta(historico) or ("",))[0])
                                 if p and pergunta_o_que_ja_sabe([p], fatos)), "")):
        return "respondida", feita
    return _alvo_sem_fatos(historico)


def _alvo_sem_fatos(historico: list[dict[str, Any]]) -> tuple[str, str]:
    from app.cerebro import insistencia

    if essencial := _essencial_sem_resposta(historico):
        return ("pendente", essencial[0]) if essencial[1] < insistencia.MAXIMO else ("leve", "")
    if esgotada := insistencia.pergunta_esgotada(historico):
        return ("leve", "") if _calado_desde_as_perguntas(historico) else ("proxima", esgotada[0])
    pendente = pergunta_pendente(historico)
    return ("pendente", pendente) if pendente else ("", "")


_PERGUNTA_DE_PROFISSAO = re.compile(r"\bprofissao\b|\bem que (?:voce )?trabalhava\b|\btrabalhava (?:com|de) que\b")


def _dados_pedidos(pergunta: str) -> set[str]:
    """Que dados do roteiro a pergunta pede (data, para quem, nome, carteira, sequela, profissão, idade...)."""
    from app.cerebro import insistencia, turno

    normal = _normal(pergunta)
    dados = {a.split(":")[-1] for a in insistencia.assuntos(pergunta)} - {"?"}          # "Você lembra dessa data?": qualquer data
    dados |= {chave for chave, _, padrao in turno._PERGUNTA_DO_DADO if padrao.search(normal) and not chave.startswith("acidente_")}
    return dados | ({"profissao"} if _PERGUNTA_DE_PROFISSAO.search(normal) else set())


_CONVITE = re.compile(r"\b(?:posso|podemos|vamos|quer(?:ia)? que|quer (?:seguir|continuar|ver|saber)|topa|prefere|bora|"
                      r"conseguiu (?:entender|ouvir|ver|assinar|pensar)|entendeu|ficou (?:claro|alguma|com)|"
                      r"tem (?:mais )?alguma (?:duvida|coisa))\b")
# Pergunta aberta para o lead contar do jeito dele: o roteiro do SDR manda trocar a da data por ela quando a data fica sem
# resposta. Não é pular para outro dado.
_CONTE_DO_SEU_JEITO = re.compile(r"\b(?:o que|como) (?:foi que )?(?:aconteceu|foi)\b|\bo que (?:ficou|mudou|te atrapalha|mais)\b|"
                                 r"\bcomo (?:esta|tem sido|ficou|e) (?:o|a|seu|sua|no) (?:dia|rotina|trabalho)\b")


_CONFIRMA_A_DATA = re.compile(r"\b(?:foi|aconteceu|acidente|acidentou)\b.*\b(?:mes|ano|anos|dias|semanas?|antes|janeiro|fevereiro|marco|abril|maio|"
                              r"junho|julho|agosto|setembro|outubro|novembro|dezembro)\b")


def desvio_da_retomada(textos: list[str], historico: list[dict[str, Any]], fatos: dict[str, Any] | None = None) -> str | None:
    """A retomada pula a pergunta que ficou parada ou repete uma que a casa já fez 2 vezes. Devolve o porquê."""
    from app.cerebro import turno

    if _combinado_de_voltar(historico) or _equipe_ja_propos(historico):
        return None
    perguntas = [q.strip() for t in textos for q in re.findall(r"[^.!?\n]+\?", t or "")]
    feitas = [q.strip() for m in historico or [] if m.get("autor") in _AUTORES_DA_CASA
              for q in re.findall(r"[^.!?\n]+\?", str(m.get("texto") or ""))]
    for q in perguntas:
        # "Posso começar a sua ficha?" e "conseguiu entender?" são convite, não dado: voltam em outro toque.
        if len(_normal(q)) >= 15 and not _CONVITE.search(_normal(q)) and sum(turno._mesmo_assunto_da_pergunta(q, f) for f in feitas) >= 2:
            return "a mesma pergunta pela 3ª vez"
    modo, alvo = alvo_da_retomada(historico, fatos)
    if modo == "respondida" and "acidente" in _dados_pedidos(alvo) and any(
            _CONFIRMA_A_DATA.search(_normal(q)) and not _CONTE_DO_SEU_JEITO.search(_normal(q)) for q in perguntas):
        return "pergunta de novo a data que a pessoa já disse"
    if modo not in ("pendente", "leve"):
        return None
    do_alvo = _dados_pedidos(alvo) if alvo else set()
    if modo == "pendente" and not do_alvo:
        return None
    for q in perguntas:
        if _CONTE_DO_SEU_JEITO.search(_normal(q)):
            continue
        novos = _dados_pedidos(q)
        if novos and not novos & do_alvo and not (alvo and turno._mesmo_assunto_da_pergunta(q, alvo)):
            return "pulou a pergunta que ficou sem resposta"
    return None


_SE_APRESENTOU = re.compile(r"\b(?:sou (?:a|o)|me chamo)\b")


def reserva_da_retomada(historico: list[dict[str, Any]], primeiro: str, fatos: dict[str, Any] | None = None,
                        etapa: str | None = None) -> str | None:
    """Mensagem do sistema para o 1º toque quando a da IA não serviu: a pergunta parada, com as palavras de antes. None:
    vai a mensagem pronta da abordagem (estrategia.reserva)."""
    ola = f"Oi, {primeiro}!" if primeiro else "Oi!"
    if trava_do_lead(historico, etapa):
        return None                                   # medo ou preço: a abordagem responde isso, não a pergunta do CPF
    modo, alvo = alvo_da_retomada(historico, fatos)
    if modo == "pendente" and _dados_pedidos(alvo) and len(alvo) <= 160 and not _SE_APRESENTOU.search(_normal(alvo)) \
            and not pergunta_o_que_ja_sabe([alvo], fatos) and not desvio_da_retomada([alvo], historico):
        return (f"{ola} Só faltou uma coisinha para eu olhar o seu caso 🙂\n\n*{alvo[:1].upper()}{alvo[1:]}*\n\n"
                "Pode ser aproximado, e se preferir manda um áudio.")
    return None


# Dono, 20/12: "não adianta ficar pedindo qual mês aconteceu o acidente: ela já não respondeu a primeira interação, então
# tenho que mudar a abordagem". Do 2º toque em diante a pergunta parada deixa de ser o assunto da mensagem.
_CONVITE_LIVRE = ("No fim, convide com uma pergunta leve que se responde com sim: seguir agora, explicar como funciona ou "
                  "ver o caso dela. Também vale pedir para ela contar, do jeito dela e até por áudio, o que aconteceu.")


def ponto_da_retomada(historico: list[dict[str, Any]], etapa: str | None, toque: Toque | None = None) -> str:
    """Linha do sistema com o ponto exato da retomada: a pergunta pendente e, no Closer, se os honorários já foram
    apresentados (antes deles não se pede a ficha). No 1º toque a mensagem retoma a pergunta; nos seguintes ela é só o
    contexto, e quem manda é a abordagem."""
    from app.cerebro import insistencia

    combinado = _combinado_de_voltar(historico)
    if (etapa or "sdr") in ("sdr", "periododegraca", "closer") and _equipe_ja_propos(historico):
        # Na coleta do contrato a pergunta pendente é o próximo dado: aí vale a regra normal.
        return ("(sistema) " + combinado + "A equipe do escritório já explicou os honorários ou já propôs a formalização nesta conversa: "
                "retome a proposta dela, com leveza (se a pessoa conseguiu pensar e se quer seguir). NÃO volte às perguntas "
                "do começo do roteiro (data do acidente, profissão, carteira) e não aja como se ela tivesse respondido.")
    if combinado:
        return ("(sistema) " + combinado + "Depois, continue o roteiro pelo ponto em que a conversa parou, com UMA pergunta "
                "que a pessoa ainda não respondeu.")
    modo, pendente = alvo_da_retomada(historico, toque.fatos if toque else None)
    linhas = []
    esgotada = insistencia.pergunta_esgotada(historico) if modo == "proxima" else None
    ja_retomou = bool(toque and (toque.enviados or toque.passo > 0))
    if audio_perdido(historico):
        linhas.append("A última mensagem dela foi um áudio que não deu para ouvir: diga isso primeiro, em uma frase, e peça de "
                      "novo ou uma palavra só.")
    if convite_ja_aceito(historico):
        linhas.append("A pessoa JÁ DISSE SIM a este convite: não peça o sim de novo. Siga direto para a primeira coisa do "
                      "próximo passo.")
        modo = pendente = ""
    trava = trava_do_lead(historico, etapa)
    if trava:
        linhas.append("A última trava que a pessoa disse foi " + ("medo ou falta de confiança" if trava == "medo" else "o custo")
                      + ": responda a ela com calma, em 1 frase, sem repetir o argumento que ela já ouviu. Neste toque não "
                        "peça ficha, nome, CPF, endereço nem assinatura.")
        modo = pendente = ""
    if modo == "pendente" and ja_retomou:
        linhas.append(f"PERGUNTA PARADA: \"{pendente}\". Ela já foi feita e a pessoa não respondeu: o assunto desta mensagem é a "
                      "ABORDAGEM, não ela. No fim, ou convide a seguir com uma pergunta que se responde com sim, ou peça "
                      "essa mesma informação de um jeito bem mais fácil (sim ou não, ou duas opções). Não pule para "
                      "outra pergunta do roteiro e não aja como se a pessoa tivesse respondido (nada de \"Tá certo\", "
                      "\"Perfeito\", \"Agora\" ou \"Só falta\" no começo).")
    elif modo == "respondida":
        linhas.append(f"A pergunta \"{pendente}\" JÁ FOI RESPONDIDA pela pessoa: não a faça de novo, nem para confirmar. "
                      "Retome pela PRÓXIMA pergunta do roteiro que ela ainda não respondeu.")
        pendente = ""
    elif modo == "leve":
        # 17/12 (manhã, ~10 leads: Elson a3c163c0, Paloma 2cb1b62b, Viana 00d89078...): o lead nunca respondeu a data do
        # acidente e o toque veio "Tudo bem, sem problema se não lembrar a data... estava de carteira assinada?" ou "Só
        # falta você me contar a limitação", como se o resto tivesse sido respondido. Calado não é "não lembro".
        linhas.append("A pessoa não respondeu NADA às suas últimas perguntas. Não repita a pergunta e NÃO passe para a "
                      "próxima do roteiro; não aja como se ela tivesse respondido ou dito que não lembra (nada de "
                      "\"Tudo bem\", \"Sem problema\", \"Tá certo\", \"Só falta\"). O assunto da mensagem é a ABORDAGEM "
                      "deste toque. " + _CONVITE_LIVRE)
        pendente = ""
    elif esgotada:
        # 14/12 (Alves 3766461c, Karina c599f789, Elson f2c713d5): o mês do acidente e o nome cobrados pela 3ª, 4ª vez.
        # A mesma pergunta vai no máximo 2 vezes na conversa: depois, segue o roteiro com o que já tem.
        linhas.append(f"A pergunta \"{esgotada[0]}\" já foi feita {esgotada[1]} vezes e a pessoa não respondeu: NÃO a "
                      "faça de novo, nem com outras palavras. Aceite o que já tem (sem o mês, vale só o ano; sem o nome, "
                      "siga sem ele) e retome pela PRÓXIMA pergunta do roteiro. "
                      # 17/12 (dono, Sousa & Costa): "Tudo bem, já anotei que foi em 2025. Me confirma rapidinho..."
                      # depois do silêncio soou sem contexto, como se o lead tivesse acabado de responder.
                      # 17/12 (noite, Renata c8e9d28b): o exemplo concreto daqui ("a lesão no joelho que você
                      # comentou") foi copiado para quem só disse "Bom dia" e "Kk". Sem exemplo: só cita o que o lead
                      # disse de verdade.
                      "A pessoa está calada: comece com uma retomada leve (um \"Oi!\") e, só se ELA contou algo do "
                      "caso, cite isso com as palavras dela; nunca cite lesão, acidente ou fato que ela não disse. Não "
                      "diga que anotou ou registrou nada e não use \"Tudo bem\", \"Sem problema\", \"Tá certo\", "
                      "\"Só falta\" ou \"Me confirma rapidinho\".")
        pendente = ""
    elif pendente:
        linhas.append(f"PERGUNTA PENDENTE (a última que você fez e a pessoa não respondeu): \"{pendente}\". Retome "
                      "ESTA pergunta, com outras palavras. Não pule para a próxima pergunta do roteiro e não aja como se "
                      "a pessoa tivesse respondido (nada de \"Tá certo\", \"Tudo bem\", \"Perfeito\", \"Ótimo\", \"Agora\" ou \"Só falta\" no começo).")
    elif _da_casa_depois_do_lead(historico):
        linhas.append("A pessoa não respondeu nada depois da sua última mensagem: não aja como se ela tivesse respondido "
                      "(nada de \"Tá certo\", \"Perfeito\", \"Ótimo\", \"Agora\" ou \"Só falta\" no começo).")
    if toque and toque.parou_no_preco and estrategia.momento(toque.horas) == "primeiro" and not trava:
        linhas.append("A pessoa ouviu como o escritório cobra e calou: fale só disso, começando por ela não tirar nada do bolso "
                      "agora. Não explique o benefício de novo e não cite a lesão. No fim, pergunte se ficou alguma dúvida "
                      "nessa parte.")
    if etapa == "closer":
        linhas.append("O caso dela já foi visto: não ofereça verificar, avaliar nem analisar de novo. O próximo passo é começar a "
                      "ficha." if honorarios_apresentados(historico) else "")
    if etapa == "closer":
        linhas.insert(0, "Ainda NÃO existe contrato para esta pessoa: não fale em contrato, cláusula, assinatura nem em conferir "
                      "ou receber documento por escrito.")
    elif etapa == "contratos":
        linhas.append("O contrato ainda NÃO está pronto: ela está passando os dados para ele. Não diga para ler, conferir ou "
                      "assinar o contrato.")
    if etapa == "closer" and not honorarios_apresentados(historico):
        linhas.append("Os honorários ainda NÃO foram apresentados a esta pessoa: não peça para começar a ficha e não fale "
                      "de ficha, dados, contrato ou formalização. "
                      + ("Retome a pergunta pendente." if pendente else
                         "O benefício já foi explicado: não explique de novo. Ofereça explicar como funcionam os honorários."
                         if any(_EXPLICACAO_ENVIADA.search(str(m.get("texto") or "")) for m in historico or []
                                if m.get("autor") != "lead") else
                         "Retome pelo primeiro passo do seu roteiro: ofereça explicar como o benefício funciona."))
    linhas = [linha for linha in linhas if linha]
    return "(sistema) " + " ".join(linhas) if linhas else ""


# O que a IA diz quando combina de voltar (turno.LINHA_OUTRO_DIA).
_VOU_CHAMAR = re.compile(r"\b(?:te cham\w+|volto a (?:te )?(?:chamar|falar)|retomo com voce|retomamos|falamos|voltamos a)\b")


def _combinado_de_voltar(historico: list[dict[str, Any]]) -> str:
    """Dono, 19/12: no dia combinado, a retomada lembra o combinado. Só quando nada foi mandado depois dele (a resposta
    curta a um "ok" não conta)."""
    casa = next((str(m.get("texto") or "") for m in reversed(historico or []) if m.get("autor") != "lead"
                 and not re.fullmatch(r"\W*(?:combinado|de nada|por nada|ate (?:la|mais|logo))?\W*", _normal(m.get("texto")))), "")
    if not any(m.get("autor") == "lead" for m in historico or []) or "?" in casa or len(casa) > 200 \
            or not _VOU_CHAMAR.search(_normal(casa)):
        return ""
    return ("A pessoa pediu para conversar em outro dia e você ficou de chamar: é agora. Comece lembrando o combinado, com "
            "leveza (\"Oi, João! Como combinamos, voltei para a gente continuar.\"), sem cobrar e sem dizer que ela sumiu. ")


_PROPOSTA_DA_EQUIPE = re.compile(r"\b(?:formaliz\w*|honorarios?|assinar o contrato|assinatura d[oa])\b")


def _equipe_ja_propos(historico: list[dict[str, Any]]) -> bool:
    """19/12 (Sousa & Costa 9687e620): a equipe já falava da formalização e os toques seguintes da IA perguntaram o mês do
    acidente e a profissão."""
    return any(m.get("autor") in ("humano", "atendente", "equipe") and _PROPOSTA_DA_EQUIPE.search(_normal(m.get("texto")))
               for m in (historico or [])[-20:])


def conversa_em_texto(historico: list[dict[str, Any]]) -> str:
    """Mais antiga primeiro. 'você' é a IA; 'equipe' é alguém do escritório (nome entre asteriscos é da equipe)."""
    rotulo = {"lead": "lead", "ia": "você"}

    def hora(m: dict[str, Any]) -> str:
        return f"[{m['quando'].astimezone(regras.fuso()):%d/%m %Hh%M}] " if m.get("quando") else ""
    return "\n".join(f"{hora(m)}{rotulo.get(m['autor'], 'equipe')}: {re.sub(r'\s*\n\s*', ' ', str(m['texto']).strip())}"
                     for m in historico if str(m.get("texto") or "").strip())


# ------------------------------------------------------------------ saída do agente do lead
_PROIBIDO = re.compile(r"https?://|www\.|R\$\s*\d|\{\{|\[[^\]]{0,40}\]", re.I)      # "[nome]" também é marcador solto


def limpar_mensagens(brutas: Any) -> list[str]:
    """No máximo MAX_MENSAGENS (2) mensagens, negrito do Markdown vira o do WhatsApp, sem aspas soltas. Lista vazia = usar a reserva
    (inclusive se alguma tem link, valor em R$ ou marcador do sistema)."""
    textos: list[str] = []
    for t in brutas if isinstance(brutas, list) else []:
        texto = re.sub(r"\*\*(.+?)\*\*", r"*\1*", str(t or "")).replace("\\n", "\n").strip().strip('"').strip()
        texto = re.sub(r"[ \t]{2,}", " ", texto)
        if texto:
            textos.append(texto)
    if len(textos) > MAX_MENSAGENS:
        textos = [*textos[:MAX_MENSAGENS - 1], "\n\n".join(textos[MAX_MENSAGENS - 1:])]
    if any(_PROIBIDO.search(t) for t in textos):
        return []
    from app.cerebro.sem_robo import limpar_lista
    return limpar_lista(textos)                       # 09/12: sem "Só pra confirmar" nem "Posso ajudar em algo mais?"


# ------------------------------------------------------------------ a cara da mensagem (dono, 20/12)
_FRASE_INTEIRA = re.compile(r"[^.!?…\n]+[.!?…]*[\"”)*]*(?:\s*[\U0001F300-\U0001FAFF\u2600-\u27BF\u23E9-\u23FA\uFE0F]+)*")
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u23E9-\u23FA]")


def arrumar(textos: list[str]) -> list[str]:
    """Uma mensagem só, com os blocos separados por linha em branco e a pergunta final sozinha no último."""
    junto = "\n\n".join(t.strip() for t in textos if t and t.strip())
    if not junto:
        return []
    junto = re.sub(r"[ \t]*\n[ \t]*", "\n", junto)
    if "\n\n" not in junto and "\n" in junto:
        junto = junto if re.search(r"\n[✅•\-–0-9]", junto) else junto.replace("\n", "\n\n")
    blocos: list[str] = []
    for bloco in re.split(r"\n{2,}", junto):
        if "\n" in bloco:                                # lista com ✅: fica junta
            blocos.append(bloco.strip())
            continue
        frases: list[str] = []
        for f in (f.strip() for f in _FRASE_INTEIRA.findall(bloco) if f.strip()):
            if frases and re.search(r"\b(?:Dr|Dra|Sr|Sra|Srta|art|n|av|etc)\.$", frases[-1], re.I):
                frases[-1] += " " + f                      # "Dr. Fernando" é uma frase só
            else:
                frases.append(f)
        if "".join(frases).replace(" ", "") != bloco.replace(" ", ""):
            blocos.append(bloco.strip())                   # separou errado (abreviação, número): não mexe
            continue
        atual = ""
        for f in frases:
            # "Oi, Ana!" fica com a frase seguinte; duas frases curtas cabem no mesmo bloco; a pergunta vai sozinha.
            if atual and (f.endswith("?") and len(atual.split()) > 4 or len((atual + " " + f).split()) > 26):
                blocos.append(atual)
                atual = f
            else:
                atual = f"{atual} {f}".strip()
        if atual:
            blocos.append(atual)
    # "Posso seguir? Pode responder só sim ou não." termina na pergunta.
    if len(blocos) > 1 and "?" not in blocos[-1] and "?" in blocos[-2] and _PEDE_RESPOSTA.match(_limpo(blocos[-1])):
        blocos.pop()
    elif (corte := blocos[-1].rfind("?")) >= 0 and _PEDE_RESPOSTA.match(_limpo(blocos[-1][corte + 1:]) or "-"):
        blocos[-1] = blocos[-1][:corte + 1]
    return ["\n\n".join(blocos)]


_PEDE_RESPOSTA = re.compile(r"^(?:e so |pode |basta |me )?(?:respond\w+|diz\w*|dizer|fal\w+|escrev\w+|mand\w+)\b.{0,60}$|^(?:sim ou nao|so sim|sim nao)$")
_EMOJI_DA_ABORDAGEM = {"pergunta_com_motivo": "🙂", "facilitar": "🙂", "urgencia": "⏳", "ganho": "✅", "falta_pouco": "✅", "ajuda_tecnica": "📲",
                       "passo_a_passo": "📲", "decisao": "🙂", "mito": "📌"}
_ASSUNTO_SERIO = re.compile(r"\b(?:dor|doi|doenca|doente|morreu|faleceu|perda|perdeu|sofr\w+|cirurgia|hospital|medo|deficien\w+|crise|remedio\w*|sequela)\b")


def com_emoji(textos: list[str], abordagem: str, enviados: list[str]) -> list[str]:
    """Dono, 20/12: "bonitas, às vezes com alguns emojis". Um emoji no fim do 1º bloco quando a IA não pôs nenhum, o assunto
    não é de dor e o toque anterior saiu sem."""
    emoji = _EMOJI_DA_ABORDAGEM.get(abordagem)
    if not emoji or not textos or _EMOJI.search(textos[0]) or _ASSUNTO_SERIO.search(_normal(textos[0])) or _DOENCA.search(_normal(textos[0])) \
            or (enviados and _EMOJI.search(enviados[-1])):
        return textos
    blocos = textos[0].split("\n\n")
    if len(blocos) < 2 or "?" in blocos[0]:
        return textos
    blocos[-2] = f"{blocos[-2]} {emoji}"
    return ["\n\n".join(blocos), *textos[1:]]


# Aberturas e frases que a auditoria de 20/12 achou em quase todo toque ("Para eu continuar a análise do seu caso" = 2% a 17%
# de resposta; "Sigo aqui para continuar o seu atendimento" = 12%; "Você ainda quer ajuda com o seu caso?" = 7,6%).
_GENERICA = re.compile(
    r"\b(?:continuar|seguir|prosseguir|dar continuidade|conseguir) (?:com |n?a |o |em )*(?:sua |nossa )?(?:analis\w*|analisar)\b|"
    r"\bsigo aqui\b|\b(?:so )?passando (?:aqui |so )?(?:para|pra)\b|\bainda (?:quer|deseja) (?:ajuda|seguir|continuar|prosseguir)\b|\bainda tem interesse\b|"
    r"\b(?:deixar|fique|ficar) (?:a )?(?:sua |seu )?(?:analise|atendimento|caso) (?:parad[oa]|parar)\b|"
    r"\bnao (?:tive|recebi|tivemos) (?:o )?(?:seu )?retorno\b|\bvoce (?:sumiu|nao respondeu|nao me respondeu)\b|"
    r"\bso preciso (?:saber|que voce|confirmar|desta|dessa)\b|\bconseguiu ver (?:a )?minha (?:ultima )?mensagem\b")
# "ver se você tem direito" pode; "você tem direito", não.
_PROMESSA = re.compile(r"(?<!se )(?<!se a )\bvoce (?:ja )?tem (?:sim )?(?:o )?direito\b(?!\s*(?:a (?:saber|perguntar)|\?))|"
                       r"\bvoce vai (?:receber|ganhar|conseguir)\b|\b(?:ultima|unica) chance\b|\bso (?:ate )?hoje\b|"
                       r"\bcausa ganha\b|\bcom certeza (?:voce|tem|vai)\b|\bvai ser aprovad\w*\b|\bperdendo dinheiro\b|"
                       r"\bvai perder\b|\bvagas?\b")
_JUNTO_COM_O_SALARIO = re.compile(r"\bjunto com (?:o |seu |o seu )?salario\b|\bsem parar de trabalhar\b|\bcontinuar trabalhando\b")
_OFERECE_O_QUE_NAO_FAZ = re.compile(
    r"\b(?:posso|vou|consigo|quer que eu|prefere que eu) (?:te |lhe )?(?:gravar?|grave|mandar?|mande|enviar?|envie|reenviar?|preparar?|prepare|"
    r"deixar|ligar|ligue|explicar?|explique)\b(?:(?! me mandar)[^.?!]){0,60}\b(?:audio|video|resumo|ligacao|arquivo|pdf|telefone)\b|"
    r"\b(?:posso|quer que eu) (?:te )?lig(?:ar|ue)\b|\b(?:preparo|gravo|mando|envio|explico) (?:um |uma |o |por |em )?(?:audio|video|resumo)\b|"
    r"\b(?:por|numa|uma) (?:ligacao|telefone)\b|\b(?:chamada de video|videochamada)\b|"
    r"\b(?:ajuda|explicacao|receber|seguir)\b[^.?!]{0,30}\b(?:por|texto ou) audio\b|\b(?:texto|escrito|mensagem) ou (?:por )?audio\b|"
    r"\baudio ou (?:por )?(?:texto|escrito)\b|\b(?:alguem d|falar com |conversar (?:\w+ )?com )a equipe\b|\bque (?:alguem|a equipe) (?:te |lhe )?"
    r"(?:ligue|chame|explique|converse|fale)\b|\bque falem com voce\b|"
    r"\b(?:com|em|um|esse|este) audio (?:curt\w+|rapid\w+|explic\w+)|\breceber (?:esse|este|um|o) audio\b|\bpor audio\?|\bficha por audio\b|"
    r"\b(?:por|conversa por|em) video\b|\b(?:conversar?|conversa|falar|atend\w+) (?:\w+ ){0,3}(?:pessoalmente|presencial\w*)\b|\balguem do escritorio\b|"
    r"\b(?:pessoa da|alguem da|a) equipe (?:pode|vai) (?:te |lhe )?(?:ligar|chamar|explicar)\b|\breceber (?:essa|uma|a) ligacao\b|\breceber o pdf\b|"
    r"\b(?:vou|posso) (?:preparar|gerar) o (?:seu )?contrato\b|\bo audio (?:\w+ ){0,4}fica aqui\b|\bja (?:te )?enviei o audio\b|\bprioriz\w+")
# Dono, 20/12: "pode conferir com calma no contrato" para quem ainda estava nos honorários. Antes da coleta não há contrato;
# na coleta, ele ainda está sendo preparado.
_SEM_CONTRATO = re.compile(r"\bcontrat(?:o|os|ual|uais)\b|\bclausulas?\b|\bantes de assinar\b|\bassinatura\b")
_CONTRATO_QUE_NAO_EXISTE = {
    "sdr": _SEM_CONTRATO, "periododegraca": _SEM_CONTRATO, "closer": _SEM_CONTRATO,
    "contratos": re.compile(r"\b(?:ler|leia|le|reler|ver|olhar|conferir|confira|abrir|assinar|receber) (?:\w+ ){0,3}(?:o |no |do )(?:seu )?contrato\b|"
                            r"\b(?:esta|fica|ficam|como|escrito) (?:\w+ ){0,2}no contrato\b|\bcontrato (?:ja )?(?:esta|ficou) pronto\b|\bclausulas?\b|"
                            r"\blink do contrato\b"),
    "assinatura": re.compile(r"(?!x)x")}
# 20/12: "posso confirmar com a equipe e explicar aqui" (toque de 5 h, amostra): a IA não tem com quem confirmar.
_PROMETE_CONFIRMAR = re.compile(r"\b(?:confirm|verific|consult|pergunt|cheg|ve)\w* (?:isso |essa duvida |esse ponto )?(?:com|junto a) (?:a |o |os |as )?"
                                r"(?:nossa |nosso |minha )?(?:equipe|advogad\w+|escritorio|setor|responsavel|doutor\w*|dr|dra)\b|"
                                r"\bquer que eu confirme isso\b")
# Amostra de 20/12: "a insistência de antes pode ter deixado você desconfiado", "desculpe por ter repetido".
_FALA_DE_SI_MESMA = re.compile(r"\b(?:minha |nossa |a )?insistencia\b|\b(?:desculp\w+|perdao) (?:\w+ ){0,4}(?:repet\w+|insist\w+|mensage\w+|isso)\b|"
                               r"\b(?:ter repetido|repeti (?:a|as|essa|o) )")
_EXPOE_A_PESSOA = re.compile(r"\binternad\w+|\binternac(?:ao|oes)\b|\bcaps\b")
_DIZ_QUE_COMBINOU = re.compile(r"\bcomo (?:a gente |nos |tinhamos )?combin(?:amos|ou|ado)\b|\bvoltei como\b")
_FALA_DO_PAGAMENTO = re.compile(r"\bso (?:e |sao )?pag\w+|\bbolso\b|\bhonorari\w*|\bpagamento\b|\bcobr\w+")
_MARCA_A_CHAMADA = re.compile(r"\bvideo ?chamada (?:breve|rapida|curta)\b|"
                              r"\b(?:hoje|amanha|agora|segunda|terca|quarta|quinta|sexta|sabado|\d+ ?(?:h|horas?|min\w*))\b|"
                              r"\bcom (?:o|a) (?:dr|dra|doutora?|advogad[oa])\b|\bum advogado\b")
_DADOS_DO_ESCRITORIO = re.compile(r"\bcnpj\b|\boab\b|\bendereco do escritorio\b|\b(?:nosso|o) escritorio fica\b|\btelefone do escritorio\b|"
                                  r"\bregistro (?:profissional|d[oa] (?:dr|advogad))|\binformacoes (?:oficiais )?do escritorio\b")
_DOENCA_SIGILOSA = re.compile(r"\b(?:hiv|aids|soropositiv\w+|cancer|dependencia quimica|esquizofrenia)\b")
_DURANTE_A_RECUPERACAO = re.compile(r"\benquanto (?:voce |ele |ela )?(?:se )?(?:\w+ ){0,3}recuper\w+|\bdurante (?:o tratamento|a recuperacao)\b")
_SE_DIZ_ADVOGADO = re.compile(r"\b(?:aqui e|sou|eu,?) (?:o |a )?(?:dr|dra|doutora?|advogad[oa])\b")
_BPC_COM_TRABALHO = re.compile(r"\b(?:complement\w+|soma\w*|alem d\w) (?:a |o |do |com )*(?:sua renda|seu salario|que voce (?:ja )?ganha|diarias?|bicos?)\b|"
                               r"\brenda (?:mensal )?(?:a mais|extra)\b|\brotina de trabalho\b")
# Coisas leves: pedem reescrita, mas não derrubam a mensagem na 2ª tentativa (melhor que a pronta).
_DE_CARTORIO = re.compile(r"\bformaliza\w*|\brepresentacao\b|\bindeferi\w+|\bpor si so\b|\bdar (?:andamento|continuidade|sequencia)\b|\bpossibilidade de\b|"
                          r"\bsem prome\w+|\bnao garante\b|\bsem compromisso\b|\bdespesas do dia a dia\b|\bpode fazer (?:a )?diferenca\b|"
                          r"\bpor escrito\b|\binternad\w+|\binternac\w+|\bdesembols\w+|\bcom precisao\b|\bencaminh\w+|\bproximas etapas\b|\bem regra\b|\bdireito reconhecido\b|\bdireito for reconhecido\b|\besclarec\w+|\bpermanec\w+|\bna ocasiao\b|\bvoltado a\b|\bcompartilh\w+|"
                          r"\b(?:ajudar )?n[ao]s? (?:contas|despesas) d[ae] casa\b|\bconta de luz\b|\bajuda a (?:entender|contextualizar)\b|\bse aplicar ao seu caso\b")
_PRESUME = re.compile(r"^(?:oi |ola )?(?:\w+ )?(?:entendo|sei que|imagino|e (?:natural|normal|certo)|compreendo)\b|\bsua preocupacao e\b|"
                      r"\be compreensivel\b|\bantes de se sentir segur\w+|\bessa preocupacao com\b|\bo que (?:mais )?pesa mais\b")
_DOENCA = re.compile(r"\b(?:autis\w+|tdah|tag|tod|depress\w+|ansiedade|bipolar\w*|esquizo\w+|hiv|cancer|avc|prostata|caps|panico|epileps\w+|diabet\w+)\b")
_DESPEDIDA = re.compile(
    r"\b(?:ultima mensagem|nao vou (?:mais )?(?:te )?(?:mandar|chamar|incomodar)|vou parar de|encerrar (?:o )?seu|te chamo (?:amanha|depois|mais tarde)|"
    r"volto a te chamar|(?:(?:ou|prefere) )?nao (?:quer )?(?:seguir|continuar)|mudou de ideia|pode responder nao|"
    r"(?:ou|prefere|quer|podemos|vou|vamos|melhor) (?:parar|desistir|encerrar)\b(?! de (?:trabalh|receb|sentir))|(?:parar|encerrar) por aqui|"
    r"ou (?:deixar|deixamos|deixo|esperar|retomar)\b.{0,25}\b(?:depois|outro momento|mais tarde|de lado))\b")
_PROGRESSO_FALSO = re.compile(r"\b(?:so|apenas) falta\b|\bfaltou so\b|\bestou (?:revisando|analisando)\b|\bja tenho (?:seu|o seu)\b")
_HONORARIO_ERRADO = re.compile(r"\bhonorari\w*\b.{0,40}\b(?:mensa\w+|por mes|todo mes|porcentagem|cabe\w* no (?:seu )?bolso)\b")
_DE_GRACA = re.compile(r"\bgratis\b|\bgratuit\w+\b|\bnao custa nada\b|\bsem custo\b")
_CHAMOU_PELO_NOME = re.compile(r"^\s*(?:Oi|Olá),?\s+([A-ZÀ-Ý][a-zà-ÿ]+)\s*[!,.]")


def _outro_nome(texto: str, nome: str, fatos: dict[str, Any] | None = None) -> str | None:
    """O nome com que a mensagem chama a pessoa, se não é o do lead (a esposa chamada pelo nome do marido acidentado)."""
    achado = _CHAMOU_PELO_NOME.match(texto)
    dito = achado.group(1) if achado else ""
    if not dito and (inicio := re.match(r"^\s*([A-ZÀ-Ý][a-zà-ÿ]+),", texto)):
        # "Gislaine, ..." no começo: só vale conferir se é um nome anotado na conversa (não "Hoje," nem "Enquanto,").
        nomes = {_normal(v).split(" ")[0] for c, v in (fatos or {}).items() if v and ("nome" in c or "filiacao" in c)}
        dito = inicio.group(1) if _normal(inicio.group(1)) in nomes else ""
    return dito if dito and _normal(dito) != _normal(nome) and dito not in ("Dona", "Seu", "Tudo") else None


def _palavras_sem_abertura(texto: str) -> list[str]:
    normal = re.sub(r"[^\w ]+", " ", _normal(texto))
    return re.sub(r"^\s*(?:oi|ola|bom dia|boa tarde|boa noite)\b(?: \w+)?", "", normal).split()


def parecida_com(texto: str, enviados: list[str]) -> bool:
    """A mensagem repete um toque anterior: 8 palavras seguidas iguais, a mesma abertura (5 palavras) ou o texto quase
    igual."""
    nova = _palavras_sem_abertura(texto)
    for antigo in enviados:
        velha = _palavras_sem_abertura(antigo)
        if not nova or not velha:
            continue
        trechos = {tuple(velha[i:i + 8]) for i in range(len(velha) - 7)}
        if any(tuple(nova[i:i + 8]) in trechos for i in range(len(nova) - 7)) or (len(velha) >= 5 and nova[:5] == velha[:5]):
            return True
        if difflib.SequenceMatcher(None, " ".join(nova), " ".join(velha)).ratio() > 0.62:
            return True
    return False


def _copiou_o_exemplo(texto: str) -> bool:
    """Abertura ou texto de um exemplo de tom (a frase do fato pode coincidir: ela vem da mesma lei)."""
    nova = _palavras_sem_abertura(texto)
    for par in estrategia.EXEMPLOS.values():
        for exemplo in par.values():
            velha = _palavras_sem_abertura(exemplo)
            if nova[:5] == velha[:5] or difflib.SequenceMatcher(None, " ".join(nova), " ".join(velha)).ratio() > 0.75:
                return True
    return False


def forma_errada(texto: str) -> str | None:
    """O que está errado na cara da mensagem (None = nada). A pergunta única no fim é o que faz a pessoa responder."""
    palavras = len(re.findall(r"\w+", texto))
    if palavras > MAX_PALAVRAS:
        return f"está longa demais ({palavras} palavras): no máximo 55"
    if texto.count("?") > 1:
        return "tem mais de uma pergunta: deixe só uma, no fim"
    if "?" not in texto:
        return "não termina com uma pergunta"
    if len(_EMOJI.findall(texto)) > 4:
        return "tem emoji demais: no máximo dois"
    if re.search(r"(?<!filh)[oae]\((?:a|as|o)\)", texto, re.I):
        return "usa \"(a)\": escreva de um jeito que sirva para todos"
    return None


def tipo_do_fecho(texto: str) -> str:
    """O jeito da pergunta final: "explicar", "sim ou não", "seguir" ou "" (pergunta do caso)."""
    pergunta = _limpo((re.findall(r"[^.!?\n]+\?", texto) or [""])[-1])
    if re.search(r"\bsim ou nao\b", _limpo(texto)):
        return "sim ou não"
    if re.search(r"\bexpli(?:car|que|co)\b|\bmostr(?:ar|e)\b|\besclare[cç]\w+|\btirar (?:alguma |outra )?duvida|\bsaber (?:mais|como)\b|\bentender como\b", pergunta):
        return "quer que eu explique"
    if re.search(r"\b(?:seguir|seguimos|continuar|continuamos|sigo)\b", pergunta):
        return "quer seguir"
    return ""


def dado_insistido(texto: str, enviados: list[str]) -> str | None:
    """A pergunta final pede um dado que duas retomadas deste silêncio já pediram."""
    perguntas = re.findall(r"[^.!?\n]+\?", texto)
    pedidos = set().union(*(_dados_pedidos(q) for q in perguntas)) if perguntas else set()
    for dado in sorted(pedidos):
        if sum(any(dado in _dados_pedidos(q) for q in re.findall(r"[^.!?\n]+\?", e)) for e in enviados) >= 2:
            return dado
    return None


def retoque(textos: list[str], toque: Toque) -> str | None:
    """Defeito leve, que pede reescrita mas não derruba a mensagem: fecho repetido, palavra de cartório, emoção presumida,
    doença na primeira linha."""
    junto = "\n".join(textos)
    normal = _limpo(junto)
    if (fecho := tipo_do_fecho(junto)) and fecho in {tipo_do_fecho(e) for e in toque.enviados}:
        return f"termina com \"{fecho}\", como outra retomada: feche com uma pergunta diferente, ligada à abordagem"
    if achado := _DE_CARTORIO.search(normal):
        return f"fala de cartório ou frase pronta (\"{achado.group(0)}\"): diga com palavras de todo dia"
    if achado := _PRESUME.search(normal):
        return f"presume o que ela sente (\"{achado.group(0)}\"): comece pelo assunto"
    if _DOENCA.search(_limpo(re.split(r"\n", junto)[0])):
        return "põe o nome da doença na primeira linha, que aparece na tela bloqueada: comece de outro jeito"
    return None


# 21/12 (consultoria dos 7 dias, 12 lembretes): "É importante para a análise que você tenha o laudo médico. Conseguiu
# agendar a consulta?", "Você não tem nenhum comprovante do INSS para a gente começar a analisar?". Documento nunca trava
# o caso (dono, 20/12). Quando foi o lead que prometeu o documento ("vou pegar meus exames amanhã"), perguntar por ele é certo.
_PAPEL = r"(?:laudos?|relatorio medico|atestados?|exames?|documento medico|comprovantes?|pericia|consulta|cad ?unico)"
_COBRA_DOCUMENTO = re.compile(
    r"\be importante\b.{0,60}\b(?:tenha|ter|tiver|conseguir|consiga|pegar|pegue|levar)\b.{0,30}\b" + _PAPEL + r"\b|"
    r"\b(?:so falta|falta so|(?:para|pra) nao travar)\b.{0,60}\b" + _PAPEL + r"\b|"
    r"\b" + _PAPEL + r"\b.{0,40}\b(?:(?:para|pra) nao travar|so falta)\b|"
    r"\bconseguiu (?:agendar|marcar)\b.{0,30}\b(?:consulta|pericia|medico|cras|cad ?unico)\b|"
    r"\bnao tem (?:nenhum|nenhuma|algum|alguma)\b.{0,30}\b" + _PAPEL + r"\b.{0,60}\b(?:comecar|analis\w*|seguir)\b|"
    r"\bnovidades? (?:sobre|d[oa]|com) (?:o |a |os |as )?" + _PAPEL + r"\b")
_PROMETEU_O_PAPEL = re.compile(r"\b(?:vou|irei|ia|preciso|tenho que|fiquei de|falta)\b.{0,40}\b(?:laudos?|exames?|atestados?|"
                               r"relatorio|consulta|pericia|comprovantes?|cad ?unico|medico)\b")


def cobra_documento(normal: str, historico: list[dict[str, Any]]) -> bool:
    """O lembrete cobra laudo, documento, perícia ou CadÚnico como condição, sem o lead ter prometido trazer."""
    if not _COBRA_DOCUMENTO.search(normal):
        return False
    falas = [_limpo(m.get("texto")) for m in historico or [] if m.get("autor") == "lead"][-3:]
    return not any(_PROMETEU_O_PAPEL.search(f) for f in falas)


# 25/12 (Cleyton cab8ca9d): "Não posso afirmar que a empresa não ficará sabendo" no lembrete, e o lead desistiu.
_ASSUSTA_COM_A_EMPRESA = re.compile(r"\b(?:empresa|patrao|chefe)\b.{0,40}\b(?:sabendo|saber|descobr\w*|avisad\w*|comunicad\w*)\b")


def problema_da_mensagem(textos: list[str], historico: list[dict[str, Any]], sistema: str, toque: Toque) -> str | None:
    """Por que esta versão não pode sair, em palavras que servem para pedir a reescrita. None = pode."""
    junto = "\n".join(textos)
    normal = re.sub(r"[^\w$%? ]+", " ", _normal(junto))
    normal = re.sub(r"\s+", " ", normal)
    if achado := _PROMESSA.search(normal):
        return f"promete ou ameaça (\"{achado.group(0)}\"): use \"se for aprovado\" ou tire"
    if toque.familia != "auxilio_acidente" and (achado := _JUNTO_COM_O_SALARIO.search(normal)):
        return f"diz \"{achado.group(0)}\", que só vale no auxílio-acidente: tire"
    if achado := _DESPEDIDA.search(normal):
        return f"se despede ou fala de mandar mensagem (\"{achado.group(0)}\"): tire"
    laudo_decide = getattr(toque, "laudo_decide", False)       # escritório em que o laudo com CID decide: pode falar dele
    if not laudo_decide and cobra_documento(normal, historico):
        return ("cobra laudo, documento, perícia ou cadastro como se isso travasse o caso: diga que dá para seguir sem "
                "isso agora e faça a pergunta que ficou parada")
    if not laudo_decide and situacoes.disse_que_nao_tem_papel(historico) and any(situacoes.pede_papel(t) for t in textos):
        return "pede documento a quem já disse que não tem: diga que dá para seguir sem ele e convide a continuar"
    inicio = (toque.etapa or "sdr") in ("sdr", "periododegraca")
    com_ponto = re.sub(r"[^\w$%?.! ]+", " ", _normal(junto))
    if (inicio or toque.etapa == "closer") and (achado := _PROGRESSO_FALSO.search(normal)):
        return f"finge progresso (\"{achado.group(0)}\"): tire"
    if _ASSUSTA_COM_A_EMPRESA.search(normal):
        return "levanta o medo de a empresa ficar sabendo: não toque nesse assunto, fale do próximo passo"
    if _HONORARIO_ERRADO.search(normal):
        return "explica honorário de um jeito errado: diga só que é pago se o benefício for aprovado"
    if inicio and (achado := _DE_GRACA.search(normal)):
        return f"fala de preço antes da hora (\"{achado.group(0)}\"): tire"
    if outro := _outro_nome(junto, toque.nome, toque.fatos):
        return f"chama a pessoa de {outro}: " + (f"o nome dela é {toque.nome}" if toque.nome else "não use nome")
    if achado := _CONTRATO_QUE_NAO_EXISTE.get(toque.etapa or "sdr", _SEM_CONTRATO).search(normal):
        return f"fala de um contrato que ainda não existe (\"{achado.group(0)}\"): tire"
    if _EXPOE_A_PESSOA.search(normal):
        return "cita internação ou CAPS, que expõe a pessoa: fale do caso de outro jeito"
    if _DIZ_QUE_COMBINOU.search(normal) and not _combinado_de_voltar(historico):
        return "diz que vocês combinaram de voltar, e ela não pediu isso: tire"
    if toque.atual == "custo_zero" and not _FALA_DO_PAGAMENTO.search(normal):
        return "não fala do pagamento, que é a ideia deste toque: não sai nada do bolso agora e só paga se for aprovado"
    tem_video = _FALOU_DE_VIDEOCHAMADA.search(normal)
    if toque.atual == "videochamada":
        if not tem_video:
            return "não oferece a videochamada com a equipe, que é a ideia deste toque"
        if achado := _MARCA_A_CHAMADA.search(normal):
            return f"promete dia, hora ou quem atende (\"{achado.group(0)}\"): a equipe combina depois"
    if achado := _FALA_DE_SI_MESMA.search(normal):
        return f"comenta as próprias mensagens (\"{achado.group(0)}\"): fale só do caso da pessoa"
    if achado := _PROMETE_CONFIRMAR.search(normal):
        return f"promete confirmar com alguém (\"{achado.group(0)}\"), e ninguém é avisado: responda o que sabe ou tire"
    if toque.atual != "videochamada" and (achado := _OFERECE_O_QUE_NAO_FAZ.search(com_ponto)):
        return f"oferece o que você não faz (\"{achado.group(0)[:60]}\"): explique aqui na conversa"
    if achado := _DADOS_DO_ESCRITORIO.search(normal):
        return f"manda ou oferece dado do escritório (\"{achado.group(0)}\"): tire"
    if _SE_DIZ_ADVOGADO.search(normal):
        return "se apresenta como advogado: não se apresente"
    if "bpc" in toque.familia and _BPC_COM_TRABALHO.search(normal):
        return "diz que o BPC soma com o que a pessoa ganha, e a renda entra na conta: tire"
    if achado := _DOENCA_SIGILOSA.search(normal):
        return f"põe uma doença sigilosa na tela do celular (\"{achado.group(0)}\"): diga \"seu tratamento\""
    if toque.familia == "auxilio_acidente" and _DURANTE_A_RECUPERACAO.search(normal):
        return "diz que o auxílio-acidente é para o tempo de recuperação: ele é pela sequela que fica"
    if dado := dado_insistido(junto, toque.enviados):
        return f"pede de novo o mesmo dado ({dado}) que já foi pedido duas vezes: mude o pedido final"
    if achado := _GENERICA.search(normal):
        return f"usa frase genérica (\"{achado.group(0)}\"): comece pelo assunto da pessoa e pela abordagem do toque"
    if parecida_com(junto, toque.enviados + [str(m.get("texto") or "") for m in historico[-12:]
                                             if m.get("autor") in _AUTORES_DA_CASA]):
        return "está parecida com uma mensagem já enviada: mude a ideia, a abertura e a pergunta"
    if _copiou_o_exemplo(junto):
        return "copia o exemplo de tom: escreva com as suas palavras, sobre esta pessoa"
    if motivo := forma_errada(junto):
        return motivo
    if motivo := retomada_insegura(textos, historico, sistema, toque.etapa):
        return motivo
    if sabido := pergunta_o_que_ja_sabe(textos, toque.fatos):
        return f"pergunta o que a pessoa já informou ({sabido})"
    return desvio_da_retomada(textos, historico, toque.fatos)


# "Você comentou que ..." e o que vem logo depois (AA P01 / Autismo P26: a retomada citava o que o lead nunca disse).
_VOCE_DISSE = re.compile(r"voc[eê] (?:j[aá] )?(?:me )?(?:comentou|falou|contou|disse)\s+(?:que\s+|sobre\s+|d[oa]s?\s+)?"
                         r"((?:\S+\s*){1,8})", re.I)
_EU_DISSE = re.compile(r"(?:j[aá] (?:te |lhe )?(?:expliquei|falei|contei|mostrei|mandei|disse)|como (?:eu )?(?:te |lhe )?"
                       r"(?:expliquei|falei|disse|mostrei))\s+(?:que\s+|sobre\s+|d[oa]s?\s+|antes\s*,?\s*)?((?:\S+\s*){1,8})",
                       re.I)
_PALAVRAS_VAZIAS = {"que", "sobre", "seu", "sua", "seus", "suas", "uma", "para", "pra", "com", "ainda", "esta", "estava",
                    "tinha", "tem", "voce", "isso", "esse", "essa", "mais", "muito", "quando", "como", "aqui"}


_COMO_SE_RESPONDEU = re.compile(r"^\W*(?:(?:oi|ola)\b[\s,]*(?:\w+\s*)?[!.,]+\s*)?(?:tudo bem(?!\W*\?|,? (?:com|por)\b|,? \w+\?)|sem problemas?|boa(?=!)|agora me|ta certo|perfeito|otimo|entendi|entendido|certo|combinado|beleza|"
                                r"que bom|maravilha|show|anotado|obrigad[oa]|excelente)\b")
_CONTINUA_TRABALHANDO = re.compile(r"\bcontinu\w* (?:\w+ ){0,2}(?:trabalh\w*|com suas atividades)\b")
_NAO_TRABALHA_HOJE = re.compile(r"\bnao (?:to |tou |estou |consigo |consegui |posso |vou |aguento )+(?:mais )?trabalh\w*|\b(?:estou|to|tou) "
                                r"(?:parad|afastad|encostad|desempregad)\w*")
_PEDE_A_FICHA = re.compile(r"\bficha\b|\bformaliz\w*|\bseus dados\b|\bnome completo\b")


# 18/12 (Elson 6fad33c5): "Ainda não" ao advogado em 14/12 e o follow-up perguntou do advogado em 4 dias seguidos. O que
# já está anotado não volta no toque. Advogado "sim" fica de fora (a confirmação ainda pode estar pendente).
_ASSUNTO_DO_FATO = (
    ("tem_advogado_no_caso", re.compile(r"\badvogad\w*"), "se já tem advogado no caso", ("nao",)),
    ("vinculo_na_data", re.compile(r"\bcarteira assinada\b|\bregistrad[oa]\b"), "o vínculo na data do acidente", None),
    ("auxilio_doenca", re.compile(r"\b(?:recebeu|teve|ficou) (?:\w+ ){0,2}auxilio[ -]doenca\b"), "se recebeu auxílio-doença",
     ("sim", "nao")))


def fatos_ja_ditos(fatos: dict[str, Any] | None) -> list[tuple[Any, str]]:
    return [(padrao, rotulo) for chave, padrao, rotulo, valores in _ASSUNTO_DO_FATO
            if (valor := (fatos or {}).get(chave)) not in (None, "") and (valores is None or str(valor) in valores)]


# "Qual foi a última vez que trabalhou de carteira antes do acidente?" (Período de Graça) não é a pergunta do vínculo;
# "tem documento que comprove a limitação?" não é a da sequela; "a idade do seu filho mais novo?" não é a do beneficiário.
_PERGUNTA_DO_EMPREGO_ANTERIOR = re.compile(r"\bultim[ao] (?:vez|emprego)\b|\bantes d(?:o acidente|e \d)|\b(?:10|dez) anos\b|"
                                           r"\bdocument\w*|\blaudo\w*|\bdetalhe\w*|\bfilh[oa] mais\b|\boutr[oa]\b|\b(?:quando|mes|ano)\b.{0,40}\b(?:saiu|saida)\b")


# 20/12 (Elson 6fad33c5): "preciso saber se você já contratou algum advogado para cuidar disso. Me conta rapidinho?" passava,
# porque só a frase com "?" era lida. "Me conta se você quer..." fica de fora: é convite, não dado.
_PEDE_O_DADO_SEM_INTERROGACAO = re.compile(
    r"\b(?:(?:preciso|precisava|falta|faltou|quero|queria)(?: (?:so|apenas))? (?:saber|confirmar|entender)(?: (?:so|apenas))?|"
    r"me (?:diz|diga|fala|informa|confirma))[ :]+((?:se|qual|quando|quantos|quantas)\b[^,;]*)")

# "Só preciso saber se você quer um advogado nosso cuidando do seu pedido" também é convite.
_CONVITE_E_NAO_DADO = re.compile(
    r"^se (?:(?:voce|vc|o senhor|a senhora|ainda) )*(?:quer|queria|gostaria|prefere|topa|aceita|deseja)\b|"
    r"\bnoss[oa]s? (?:advogad|equipe|escritorio)|\badvogad[oa]s? noss[oa]")


def _pedidos_do_toque(textos: list[str]) -> list[str]:
    """As perguntas do toque, com ou sem "?" (o pedido afirmativo vira pergunta: só o trecho depois do verbo)."""
    pedidos = []
    for frase in (f for t in textos for f in re.findall(r"[^.!?\n]+\??", t or "")):
        if frase.endswith("?"):
            pedidos.append(frase)
        elif (achado := _PEDE_O_DADO_SEM_INTERROGACAO.search(_normal(frase))) \
                and not _CONVITE_E_NAO_DADO.search(achado.group(1)):
            pedidos.append(achado.group(1).strip() + "?")
    return [p for p in pedidos if not _PERGUNTA_DO_EMPREGO_ANTERIOR.search(_normal(p))]


_SO_O_MES_DO_ACIDENTE = re.compile(r"^(?!.*\b(?:saiu|saida|emprego|carteira|nasc\w*|benefici\w*|cirurgia)\b).*(?:\bmes\b.{0,40}\b(?:acidente|aconteceu|foi|ocorreu)\b|"
                                   r"\b(?:acidente|aconteceu|foi)\b.{0,40}\b(?:mes|comeco,? (?:no )?meio|inicio,? (?:no )?meio)\b)")


def pergunta_o_que_ja_sabe(textos: list[str], fatos: dict[str, Any] | None) -> str | None:
    """A retomada pergunta um dado que o lead já deu (e está anotado). Devolve qual. 19/12: todos os dados que a conversa
    já confere (nome, data, sequela, idade, grupo, gravidez...), não só três."""
    from app.cerebro import turno

    if sabidos := turno._pergunta_de_dado_informado(
            _pedidos_do_toque(textos),
            {c: v for c, v in (fatos or {}).items() if (c, str(v)) != ("tem_advogado_no_caso", "sim")}):
        return sabidos[0]
    perguntas = [_normal(q) for q in _pedidos_do_toque(textos)]
    # 26/12: o lead disse o ano, a IA perguntou o mês uma vez e dois lembretes insistiram nele. O ano basta; o mês só
    # conta para quem não estava registrado (Período de Graça).
    if (fatos or {}).get("acidente_ano") not in (None, "", "nao_sabe") and str((fatos or {}).get("vinculo_na_data") or "") in ("", "clt") \
            and any(_SO_O_MES_DO_ACIDENTE.search(q) for q in perguntas):
        return "o ano do acidente, que já basta: não peça o mês"
    return next((rotulo for padrao, rotulo in fatos_ja_ditos(fatos) if any(padrao.search(q) for q in perguntas)), None)


_FALA_DE_CONTRATO = re.compile(r"\bcontrato\b|\bsua vaga\b|\bassinatura\b")


def modelo_fala_de_contrato(modelo: dict[str, Any]) -> bool:
    return bool(_FALA_DE_CONTRATO.search(_normal(modelo.get("texto"))))


def retomada_insegura(textos: list[str], historico: list[dict[str, Any]], sistema: str = "",
                      etapa: str | None = None) -> str | None:
    """Por que a retomada escrita pela IA não pode sair (None = pode): termo proibido (regras.TERMOS_PROIBIDOS), "você
    comentou" sem fala do lead que corresponda, ou valor/prazo sem fonte (o mesmo guarda de fonte do turno)."""
    from app import conhecimento

    junto = "\n".join(textos)
    if termo := regras.termo_proibido(junto):
        return f"termo proibido: {termo}"
    if textos and _COMO_SE_RESPONDEU.search(_normal(textos[0])):
        # O toque só sai quando a pessoa não respondeu: "Tá certo." / "Ótimo!" no começo finge uma resposta (14/12).
        return "reagiu como se o lead tivesse respondido"
    if etapa == "closer" and _PEDE_A_FICHA.search(_normal(junto)) and not honorarios_apresentados(historico):
        return "pediu a ficha antes dos honorários"
    if aposentadoria_a_toa(textos, historico):
        return "pergunta de aposentadoria, que não é do roteiro: tire"
    if _PERGUNTA_QUE_NAO_VOLTA.search(_normal(junto)):
        return "pergunta o que não é do caso: volte ao assunto da pessoa"
    if trava_do_lead(historico, etapa) and re.search(r"\bficha\b|\bcpf\b|\bnome completo\b", _normal(junto)):
        return "pede dado a quem está com medo ou achou caro: responda a isso, sem pedir dado"
    if _CONTINUA_TRABALHANDO.search(_normal(junto)) and any(
            _NAO_TRABALHA_HOJE.search(_normal(m.get("texto"))) for m in historico if m.get("autor") == "lead"):
        return "diz que a pessoa continua trabalhando, e ela contou que não trabalha: tire"     # 20/12 (Meire 16e3cbbb)
    from app.cerebro import insistencia
    if insistencia.insistente(textos, historico):
        return "a mesma pergunta pela 3ª vez"
    falas = [str(m.get("texto") or "") for m in historico if m.get("autor") == "lead"]
    do_lead = _normal(" ".join(falas))
    for achado in _VOCE_DISSE.finditer(junto):
        palavras = [p for p in _normal(achado.group(1)).replace(",", " ").replace(".", " ").split()
                    if len(p) >= 4 and p not in _PALAVRAS_VAZIAS]
        if not palavras or not any(re.search(rf"\b{re.escape(p[:6])}", do_lead) for p in palavras):
            return "citou fala que o lead não disse"
    # Auditoria de 10/12: "Já te expliquei que o auxílio-acidente é um benefício mensal..." sem a IA ter explicado (só
    # tinha perguntado "Posso te explicar?"). O que a IA diz que já explicou precisa estar nas falas dela.
    da_ia = _normal(" ".join(str(m.get("texto") or "") for m in historico if m.get("autor") != "lead"))
    for achado in _EU_DISSE.finditer(junto):
        palavras = [p for p in _normal(achado.group(1)).replace(",", " ").replace(".", " ").split()
                    if len(p) >= 4 and p not in _PALAVRAS_VAZIAS]
        if not palavras or sum(bool(re.search(rf"\b{re.escape(p[:6])}", da_ia)) for p in palavras) < max(1, -(-3 * len(palavras) // 4)):
            return "disse que já explicou algo que não explicou"
    if inventado := conhecimento.fato_sem_fonte(textos, [sistema], falas):
        return f"valor ou prazo sem fonte: {inventado}"
    return None
