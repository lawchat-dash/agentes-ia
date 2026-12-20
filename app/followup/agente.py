"""Os dois agentes do follow-up (sem banco): quem DECIDE e quem ESCREVE.

1. Agente de follow-up (papel "followup_decisor"): lê a conversa com o prompt de follow-up do agente (config.prompt) e o
   da etapa (config.por_etapa, vindo do produto da biblioteca) e escolhe UMA das funções de follow-up:
     enviar_followup   retomar agora; diz em "orientacao" por onde retomar (o ponto em que a conversa parou);
     adiar_followup    o lead pediu para ser chamado depois ("to no trabalho", "amanhã", "semana que vem"): em "horas";
     nao_enviar        não faz sentido cobrar resposta agora (a pessoa disse que vai mandar algo, a conversa já foi
                       encerrada, ela está esperando a equipe). O ciclo para; volta na próxima resposta da IA.
   É o antigo "Lead pediu para esperar?" do GERAL - Follow Up Unificado, agora junto da decisão de enviar.
2. Agente do lead (papel "followup"): o agente da etapa atual, com a voz dele (o roteiro da etapa, as regras do
   escritório), escreve a mensagem seguindo a orientação e as regras da retomada. Quem manda é ele.

Sem IA (saldo/limite estourado) nenhum dos dois roda: sai o texto de reserva (servico.TEXTO_RESERVA).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.followup import regras

ADIAR_MIN_H = 1
ADIAR_MAX_H = 720                     # 30 dias, como no n8n
MAX_MENSAGENS = 2      # 09/12 (Placar do BPC): 3 balões por retomada somavam 6+ seguidos sem o lead responder
VOZ_MAX = 9000                        # caracteres do roteiro da etapa que entram no sistema do agente do lead

FUNCOES = ("enviar_followup", "adiar_followup", "nao_enviar")

ESQUEMA_DECISAO = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "funcao": {"type": "string", "enum": list(FUNCOES)},
        "horas": {"type": ["number", "null"]},
        "motivo": {"type": "string"},
        "orientacao": {"type": "string"},
    },
    "required": ["funcao", "horas", "motivo", "orientacao"],
}

ESQUEMA_MENSAGENS = {"type": "object", "additionalProperties": False,
                     "properties": {"mensagens": {"type": "array", "items": {"type": "string"}}}, "required": ["mensagens"]}

GUIA_DAS_FUNCOES = """# FUNÇÕES DE FOLLOW-UP (escolha uma em "funcao")
- enviar_followup: a pessoa parou de responder e vale retomar agora. Em "orientacao", diga em 1 a 3 frases por onde
  retomar: o ponto exato em que a conversa parou, o que já foi respondido (não repetir) e o tom desta tentativa. Não
  escreva a mensagem: quem escreve é o agente da conversa.
- adiar_followup: na ÚLTIMA fala da pessoa ela pediu para ser chamada depois ou disse que não pode agora ("estou no
  trabalho", "dirigindo", "amanhã", "semana que vem", "estou viajando", "mais tarde"). Em "horas", quanto esperar
  (número inteiro, de 1 a 720). Referências: "peraí"/"dirigindo" 1; "ocupado"/"no médico" 2; "mais tarde"/"depois" 3;
  "no trabalho" 4; "amanhã" 24 (ou até as 9h de amanhã se disse "amanhã cedo"); "depois de amanhã" 48; dia da
  semana: os dias até lá × 24; "viajando" 72; "semana que vem" 168; "de férias" 168; "mês que vem" 720.
  Horário dito ("às 13", "depois das 18", "segunda de manhã"): o sistema agenda esse horário, dentro do horário do
  escritório; em "horas", o tempo até lá.
- nao_enviar: cobrar resposta agora seria inconveniente ou não faz sentido: a pessoa disse que vai mandar algo ou
  procurar o escritório quando puder, a conversa já foi encerrada com despedida, ela está esperando um retorno da
  equipe (a conversa mostra o aviso de outro benefício ou de análise da equipe), ou recusou seguir ("deixa quieto",
  "não, obrigado", "não quero mais"). Diga o porquê em "motivo".
Lead que nunca respondeu não é desqualificado: no "motivo", "inativo", nunca "desqualificado".
Na dúvida entre enviar e não enviar, envie. "ok", "sim", "não" soltos não são pedido para esperar.
"motivo": uma frase curta para a equipe (sem dados pessoais). "horas": só no adiar_followup; nas outras, null."""

REGRAS_DA_MENSAGEM = """# ESTA MENSAGEM É UMA RETOMADA (follow-up)
A pessoa parou de responder. Você vai mandar uma mensagem curta para retomar a conversa, com a sua voz de sempre.
- Retome pelo ponto em que a conversa parou (veja a orientação abaixo). Não repita a sua última mensagem nem pergunta
  já respondida.
- Só cite o que a pessoa escreveu de fato na CONVERSA ATÉ AQUI; nunca "você comentou" sobre algo que ela não disse.
  Se ela só mandou a mensagem do anúncio, retome pela primeira pergunta do roteiro. Retome a ÚLTIMA pergunta que ficou
  sem resposta, com o nome do beneficiário se souber.
- Não use valor do benefício, retroativo, quantia de outro cliente, "agenda cheia", "garantir", "vitalício" nem prazo.
  Não repita o gancho de uma retomada anterior; nunca mande "??" ou "." sozinhos.
- Uma pergunta simples no fim, fácil de responder. Nada de culpa ou cobrança ("você sumiu").
- Dê um motivo concreto e gentil para responder agora, ligado ao caso (pedido do dono, 10/12). Ex.: "Oi! Preciso só
  confirmar em que mês e ano aproximados foi a cirurgia do seu afastamento para eu não deixar sua análise parar aqui no
  sistema. Você lembra mais ou menos quando foi?" ou "Oi! Estava revisando o seu caso por aqui e só ficou faltando
  confirmar o mês e o ano aproximados da cirurgia. Você se lembra mais ou menos da data?".
- Nunca ofereça parar de mandar mensagens ("se preferir que eu não mande mais...").
- Não explique por texto como o benefício funciona (quem explica é o áudio do roteiro, na próxima resposta): se a
  explicação ainda não foi feita, retome perguntando se pode explicar ("Posso te explicar rapidinho como funciona o
  Auxílio-Acidente?"). (Viana 97ead8fd, 16/12)
- Honorários: no máximo "só paga se o benefício for aprovado". Nunca resuma valor, porcentagem, parcela ou forma de
  pagar, nem diga que "cabe no bolso"; "mensal" é o benefício, nunca o honorário.
- Não avance de etapa, não transfira, não peça documento, não mande link, áudio ou vídeo. Não prometa resultado,
  prazo ou valor. Não diga que é mensagem automática nem que vai chamar de novo depois.
- Devolva 1 ou 2 mensagens curtas em "mensagens" (texto puro de WhatsApp); de preferência 1."""


@dataclass
class Decisao:
    funcao: str = "enviar_followup"
    horas: float | None = None
    motivo: str = ""
    orientacao: str = ""
    decidiu: bool = False            # False = o agente de follow-up não respondeu (segue enviando, como antes)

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
    return Decisao(funcao, horas, motivo, orientacao, decidiu=True)


# ------------------------------------------------------------------ horário dito pelo lead e luto (sem IA)
# AA P01 / BPC Idoso P04 (conversas reais, 01/2026): "me chama depois das 18" virava "mais tarde" (3 h) e a retomada saía
# às 13 h; "minha mãe faleceu" recebia o lembrete do dia seguinte. Regex sobre o texto sem acento e minúsculo.
_DIAS_DA_SEMANA = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
_HORA_DITA = re.compile(r"\b(?:as|a partir das|depois das|apos as|la pelas|pelas|umas)\s+(\d{1,2})(?:\s*(?:h|:)\s*(\d{2})?"
                        r"|\s*horas?)?\b|\b(\d{1,2})\s*(?:h|:)(\d{2})?\b")
_PERIODO = (("de manha", 9), ("pela manha", 9), ("cedo", 9), ("a tarde", 14), ("de tarde", 14), ("pela tarde", 14),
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
                            if unicodedata.category(c) != "Mn").split())


def luto_na_fala(texto: str | None) -> bool:
    """Morte de alguém próximo na fala do lead. A pergunta sobre pensão por morte não conta (é assunto do pedido)."""
    t = _normal(texto)
    return bool(_LUTO.search(t)) and not _PENSAO_POR_MORTE.search(t)


# Conferência de 16/12: o decisor mandou retomada 1 h depois de "amanhã de manhã eu continuo" (Paloma ffe1e44f), de
# "vou analisar e te chamo qualquer coisa" (Paloma 4e6bbf18) e de "deixa, moça, não tenta mais" (DR PREV 4ded8165). Na
# última fala do lead, recusa e pedido de espera claros decidem sem perguntar ao agente de follow-up.
_RECUSA = re.compile(
    r"\bnao (?:tenta|tente|insiste|insista|precisa (?:mais )?(?:insistir|tentar|mandar))\b"
    r"|\bnao adianta (?:ficar )?insist|\bdeixa quieto\b|\bpode parar\b|\bnao quero mais\b"
    r"|\bnao vou (?:mais )?querer\b"          # 18/12 (Sousa & Costa da2ca07a)
    r"|\bnao tenho (?:mais )?interesse\b|\bencerr(?:amos|a) por aqui\b"
    r"|\bvou (?:analisar|pensar|ver)\b[^.!?]{0,40}\b(?:te|lhe) (?:chamo|falo|aviso|procuro)\b"
    r"|\bqualquer coisa (?:eu )?(?:te|lhe) (?:chamo|falo|aviso|procuro)\b")
# Só em fala curta: num áudio longo, "ele não quer" costuma ser parte do caso.
_RECUSA_CURTA = re.compile(
    # 19/12 (Alves c6d78808, Sousa & Costa 308527f7 e 5ec321cc, Viana 7999d991, Elson 741cce43, Renata c78eece0)
    r"\bnao e mais preciso\b|\bnao precisa mais\b|\bnao obrigad[oa]\b|\bvou (?:procurar|arrumar) um advogado\b"
    r"|\bnao vou (?:te |lhe )?(?:dar|passar|mandar|informar) (?:os |o )?(?:meus?|minhas?) (?:dados|documentos?|cpf|nome)\b"
    r"|\bele nao quer\b|\bela nao quer\b|\bvou deixar (?:no momento|quieto|pra la)\b|\bdeixa pra la\b"
    r"|\b(?:depois|ai) eu (?:te |lhe |o senhor |a senhora )?procuro\b|\bretorno o contato\b"
    r"|\bnao me incomod\w*\b|\bja arrumei (?:um )?advogad\w*")
# Só "amanhã" decide sem o agente (o caso que escapou); "no trabalho", "mais tarde" seguem com o agente, que já adia.
# 18/12 (Viana 5d2a145e, Elson ed9bfeee): "Estou ocupado" e "vou demorar" recebiam a cobrança 1 h depois.
_ESPERA = ((re.compile(r"\bamanha\b"), 24.0),
           (re.compile(r"\b(?:estou|to|tou|ando) (?:muito |bem |meio )?ocupad\w*|\bvou demorar\b"), 4.0))


# 19/12 (Sousa & Costa 6d9055fb, 7d5323ac; Elson 1736b722; Gasparotto 6dba8c61; Paloma eba454ba): "segunda-feira voltamos
# a conversar" recebia a cobrança 1 h depois ou no sábado ("não me incômoda no meu final de semana"). Dono, 19/12: quem
# pede para falar depois é follow-up futuro, na data que ele disse.
_DIA_PEDIDO = (r"(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)(?: ?feira)?\b(?! (?:vez|via|passad|opcao|pessoa|"
               r"cirurgia|pericia|parte))|semana que vem|(?:proxima|outra) semana|mes que vem|"
               r"(?:uns|alguns|mais uns) dias|(?:essa |a |na )?virada (?:de|do) ano|(?:fim|final) do ano|ano que vem")
_ACAO_DEPOIS = (r"(?:falo|falar|falamos|fala|falaremos|converso|conversa|conversar|conversamos|volto|voltamos|voltar|chamo|chamar|"
                r"respondo|responder|retomo|retomar|retorno|retornar|ligar|liga|ligo|marcar|marcamos|deixar|deixa|vejo|"
                r"assino|assinar|aguardar|aguasdar|esperar|espero|passar|entro em contato|te mando|mandar)")
_PEDE_OUTRO_DIA = re.compile(rf"\b{_ACAO_DEPOIS}\b.{{0,45}}\b(?:{_DIA_PEDIDO})|\b(?:{_DIA_PEDIDO}).{{0,45}}\b{_ACAO_DEPOIS}\b")
_SO_O_DIA = re.compile(rf"^(?:(?:pode ser|so|na|ate|talvez|agora so) )*(?:{_DIA_PEDIDO})"
                       r"(?: (?:de|a|pela|na) (?:manha|tarde|noite))?(?: (?:ok|ta|tudo bem|blz|pode ser|obrigad[oa]))*$")
_NAO_E_PEDIDO = re.compile(r"\b(?:fui|falei|conversei|liguei|foi|era|estava|aconteceu|cai|trabalh\w*|toda|todo|desde|"
                           r"pericia|audiencia|ultima|passada|passado|sofri|acidente|quebrei|machuquei|atestado|licenca|embora)\b")


def pediu_outro_dia(falas: list[str] | str | None) -> str | None:
    """A fala em que o lead pede para continuar num dia que ele diz ("segunda a gente conversa", "segunda feira")."""
    lista = [falas] if isinstance(falas, str) else list(falas or [])
    junta = " ".join(str(f or "") for f in lista)
    for fala in dict.fromkeys(lista + [junta]):
        t = re.sub(r"[^\w ]+", " ", _normal(fala))
        t = re.sub(r"\s+", " ", t).strip()
        if t and len(t) <= 160 and not _NAO_E_PEDIDO.search(t) and (
                _PEDE_OUTRO_DIA.search(t) or (fala == junta and _SO_O_DIA.match(t))):
            return str(fala)
    return None


def quando_pediu(falas: list[str] | str | None, agora: Any) -> Any | None:
    """O momento da retomada que o lead pediu: o dia da semana (9 h, ou o período dito), 7 dias para "semana que vem",
    3 para "uns dias", 5 de janeiro para a virada do ano, 30 para "mês que vem"."""
    from datetime import timedelta

    fala = pediu_outro_dia(falas)
    if not fala:
        return None
    t = _normal(" ".join(falas) if isinstance(falas, list) else fala)
    if _FIM_DO_ANO.search(t) or re.search(r"\bvirada (?:de|do) ano\b", t):
        return agora.replace(year=agora.year + (1 if agora.month >= 2 else 0), month=1, day=5, hour=9, minute=0, second=0,
                             microsecond=0)
    hora = next((h for p, h in _PERIODO if re.search(rf"\b{p}\b", t)), 9)
    dia = next((n for nome, n in _DIAS_DA_SEMANA.items() if re.search(rf"\b{nome}\b", t)), None)
    if dia is not None:
        dias = (dia - agora.weekday()) % 7 or 7
    else:
        return agora + timedelta(days=30 if "mes que vem" in t else 7 if "semana" in t else 3)
    return (agora + timedelta(days=dias)).replace(hour=hora, minute=0, second=0, microsecond=0)


def recusa_na_fala(texto: str | None) -> bool:
    """O lead disse que não quer seguir ou que ele mesmo chama depois: retomada não sai (a cadência volta se ele falar)."""
    fala = _normal(texto)
    return bool(_RECUSA.search(fala) or (len(fala) <= 160 and _RECUSA_CURTA.search(fala)))


_AINDA_QUER = re.compile(r"\bainda (?:quer|tem interesse|precisa)\b")


def disse_nao_a_ajuda(historico: list[dict[str, Any]]) -> bool:
    """19/12 (Renata 07ab3b14): "Você ainda quer ajuda com o caso?" / "Nao" e a IA seguiu a triagem."""
    ultima = max((i for i, m in enumerate(historico or []) if m.get("autor") == "lead"), default=-1)
    if ultima < 1 or not re.match(r"^\W*(?:nao|n)\b(?: (?:obrigad[oa]|quero|preciso|mais))*\W*$",
                                  _normal(historico[ultima].get("texto"))):
        return False
    casa = next((str(m.get("texto") or "") for m in reversed(historico[:ultima]) if m.get("autor") != "lead"), "")
    return "?" in casa and bool(_AINDA_QUER.search(_normal(casa)))


def espera_na_fala(texto: str | None) -> float | None:
    """Horas para esperar quando o lead disse que continua amanhã (o horário dito, se houver, vale mais)."""
    t = _normal(texto)
    return next((horas for padrao, horas in _ESPERA if padrao.search(t)), None)


# 17/12 (juiz da manhã): retomadas diárias para quem já tinha dito quando volta ou que não segue online. DR PREV
# eeb57b90: "cirurgia marcada pra dia 21 de dezembro... deixa eu me recuperar"; Meire 79d35c1a: "a licença termina dia
# 19 de janeiro, quero começar no final da licença"; DR PREV e277bc0a: "não vou mais ficar com vc porque é online, eu
# gosto pessoalmente"; Paloma 6e958e08: "Eu quero falar pessoalmente / sem ver vocês sem condição". A fala ficava 2 ou 3
# toques para trás e só a última fala era lida. Agora as 2 últimas falas do lead decidem, em qualquer toque.
_MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
          "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
_DATA_DITA = re.compile(r"\b(?:dia )?(\d{1,2})(?:\s*(?:de\s+)?(" + "|".join(_MESES) + r")\b|/(\d{1,2})\b)")
_CONTEXTO_DE_ESPERA = re.compile(r"\b(?:licenca|cirurgia|operac\w*|operar|recuper\w*|termin\w*|acab\w*|depois|quando|"
                                 r"so (?:em|no|na|a partir)|a partir|voltar|retorn\w*)\b")
_FIM_DO_ANO = re.compile(r"\b(?:fim|final) do ano\b|\bano que vem\b|\bdepois das festas\b|\bem janeiro\b")
_SEM_DATA_30_DIAS = re.compile(r"\b(?:fim|final|termin\w*|acab\w*) (?:da|a|minha) licenca\b|\bdepois da (?:cirurgia|operacao)\b|"
                               r"\bquando (?:eu )?(?:me )?recuper\w*\b|\bdeixa eu (?:me )?recuperar\b")
_PRESENCIAL_OU_DESISTIU = re.compile(
    r"\b(?:quero|prefiro|gostaria|gosto)\b[^.!?]{0,25}\bpessoalmente\b|\bso (?:presencial|pessoalmente)\b|"
    r"\bnao (?:gosto|quero)\b[^.!?]{0,20}\bonline\b|\bporque e online\b|\bsem ver voces\b|"
    r"\bnao vou mais (?:ficar|continuar|seguir)\b")


# 17/12 (tarde): Fabrício b3b7b568 ("Me bloqueia, eu não quero nada") e b7c1f62e (pediu para bloquear) receberam
# retomada; 90fa3c83 ("mandei mensagem sem querer") ouviu "trato seu caso como prioridade"; Elson c7d8f895 (câncer, "não
# foi acidente") e Fabrício 4d6454e3 ("não sofri acidente") seguiram recebendo a venda do Auxílio-Acidente. Valem em
# qualquer fala do lead, não só na última.
_NAO_QUER_CONTATO = re.compile(
    r"\bme bloque\w*|\bbloque(?:ar|ia|ie|iem|a) (?:esse|este|o|meu)? ?(?:numero|contato)\b|\bnao quero nada\b|"
    r"\bpar[ae]m? de (?:me )?(?:mandar|enviar|chamar)\b|\bnao (?:me )?(?:mand|envi)(?:a|e|em) mais\b|"
    r"\b(?:mandei|enviei|foi) (?:a |uma |essa )?(?:mensagem )?sem querer\b|\bnumero errado\b|\bfoi engano\b|"
    r"\bmandei por engano\b")
_SEM_ACIDENTE = re.compile(r"\bnao (?:tive|sofri|teve|foi|houve|aconteceu|sofreu) (?:nenhum |um |de )?acidente\b|"
                           r"\bnunca (?:tive|sofri) (?:nenhum )?acidente\b|\bnao e (?:caso de |de )?acidente\b")


def nao_quer_contato(historico: list[dict[str, Any]]) -> bool:
    """O lead pediu para bloquear/parar de mandar ou disse que escreveu sem querer, em qualquer fala."""
    return any(_NAO_QUER_CONTATO.search(_normal(m.get("texto"))) for m in historico or [] if m.get("autor") == "lead")


def disse_que_nao_teve_acidente(historico: list[dict[str, Any]]) -> bool:
    return any(_SEM_ACIDENTE.search(_normal(m.get("texto"))) for m in historico or [] if m.get("autor") == "lead")


def falas_finais_do_lead(historico: list[dict[str, Any]]) -> str:
    """As 2 últimas falas do lead, juntas (o pedido de espera costuma vir em duas mensagens seguidas)."""
    falas = [str(m.get("texto") or "") for m in historico or [] if m.get("autor") == "lead"]
    return " ".join(falas[-2:])


def presencial_ou_desistiu(texto: str | None) -> bool:
    """O lead disse que só quer atendimento presencial ou que não vai mais seguir pelo online."""
    return bool(_PRESENCIAL_OU_DESISTIU.search(_normal(texto)))


def espera_com_data(texto: str | None, agora: Any) -> Any | None:
    """Até quando o lead pediu para esperar: a data dita com contexto de espera (licença, cirurgia, "depois do dia"),
    mais 14 dias se falou em se recuperar; "fim do ano"/"ano que vem" = 5 de janeiro; licença ou cirurgia sem data =
    30 dias. None se não pediu ou se a data já passou."""
    from datetime import timedelta

    t = _normal(texto)
    alvo = None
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
    if alvo is None and _FIM_DO_ANO.search(t):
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
    dia = next((n for nome, n in _DIAS_DA_SEMANA.items() if re.search(rf"\b{nome}\b", t)), None)
    amanha = bool(re.search(r"\bamanha\b", t))
    hora = minuto = None
    if achado := _HORA_DITA.search(t):
        hora = int(achado.group(1) or achado.group(3))
        minuto = int(achado.group(2) or achado.group(4) or 0)
        if hora > 23 or minuto > 59:
            hora = None
        elif hora <= 11 and _DA_TARDE.search(t):
            hora += 12                          # "às 3 da tarde"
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


def adiar_para(decisao: "Decisao", ultima_fala: str | None, agora: Any) -> Any:
    """Quando sai a retomada adiada: o horário que o lead disse, se disse, ou agora + decisao.horas; sempre dentro de
    ADIAR_MIN_H e ADIAR_MAX_H (o horário do escritório é ajustado depois, em regras.ajustar_ao_horario)."""
    from datetime import timedelta

    minimo, maximo = agora + timedelta(hours=ADIAR_MIN_H), agora + timedelta(hours=ADIAR_MAX_H)
    alvo = horario_dito(ultima_fala, agora) if decisao.motivo != MOTIVO_LUTO else None
    if alvo is None:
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
    from app.cerebro import catalogo
    return catalogo.preencher_variaveis(catalogo.sem_marcadores_de_midia(texto or ""), vals)[0].strip()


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
    instrucao = config.passos[passo].instrucao if passo < len(config.passos) else ""
    instrucao = instrucao or regras.instrucao_padrao(passo, etapa)
    if passo == total - 1:
        # 10/12 (dono): a última tentativa não desiste nem se despede ("fico à disposição quando puder"); é a retomada
        # mais forte, com o motivo concreto de responder agora.
        instrucao += (" Esta é a última tentativa: não se despeça, não diga que fica à disposição nem que vai parar de "
                      "chamar. Retome a pergunta pendente com o motivo mais forte e concreto para responder agora.")
    return f"Tentativa {passo + 1} de {total}. {instrucao}"


# ------------------------------------------------------------------ sistemas
def sistema_do_decisor(lead: dict[str, Any], config: regras.Config) -> str:
    """Só o que é fixo por agente e etapa: o mesmo prefixo para todo lead da etapa (cache do provedor). A hora e a
    tentativa mudam a cada chamada e vão no fim do conteúdo (`conteudo_do_decisor`)."""
    geral, da_etapa = _prompts_do_followup(lead, config)
    etapa = lead.get("etapa") or "conversa"
    return "\n\n".join(filter(None, [
        f"Você é o agente de follow-up do escritório {lead.get('escritorio') or ''}. A pessoa parou de responder na etapa "
        f"\"{etapa}\". Você decide o que fazer agora; quem escreve a mensagem é o agente da conversa "
        f"({lead.get('nome_agente') or 'a atendente'}).",
        "# PROMPT DE FOLLOW-UP\n" + geral if geral else "",
        "# FOLLOW-UP DESTA ETAPA\n" + da_etapa if da_etapa else "",
        GUIA_DAS_FUNCOES,
    ]))


def conteudo_do_decisor(historico: list[dict[str, Any]], config: regras.Config, passo: int, total: int,
                        agora_txt: str, etapa: str | None = None) -> str:
    """A conversa (mais antiga primeiro) e, por último, a hora e a tentativa: o que muda entre chamadas fica no fim."""
    ponto = ponto_da_retomada(historico, etapa)
    return ("Conversa até aqui (mais antiga primeiro):\n" + (conversa_em_texto(historico) or "(vazia)")
            + f"\n\nAgora: {agora_txt}. {instrucao_do_passo(config, passo, total, etapa)}"
            + (f"\n{ponto}" if ponto else ""))


def sistema_do_agente_do_lead(lead: dict[str, Any], config: regras.Config, passo: int, total: int,
                              orientacao: str = "", historico: list[dict[str, Any]] | None = None) -> str:
    """O agente da etapa atual escreve a retomada com a voz dele. As regras do follow-up (OAB/Meta) vêm depois."""
    geral, da_etapa = _prompts_do_followup(lead, config)
    voz = voz_da_etapa(lead)
    regras_esc = _regras_do_escritorio(lead)
    return "\n\n".join(filter(None, [
        f"Você é {lead.get('nome_agente') or 'a atendente'}, do escritório {lead.get('escritorio') or ''}, a mesma "
        f"pessoa que está conduzindo esta conversa pelo WhatsApp.",
        # 07/12: "Oi, Lawchat!" (o nome do contato no WhatsApp). Só o nome que a pessoa disse na conversa.
        (f"Chame a pessoa só pelo primeiro nome: {str(lead.get('nome')).split()[0]}."
         if str(lead.get("nome") or "").split() else
         "Você não sabe o nome da pessoa: não use nome nenhum (nunca o nome do contato no WhatsApp)."),
        "# SEU ROTEIRO NESTA ETAPA (é assim que você conversa; agora você só vai retomar)\n" + voz if voz else "",
        "# REGRAS GERAIS DO ESCRITÓRIO\n" + regras_esc if regras_esc else "",
        REGRAS_DA_MENSAGEM,
        "# COMO RETOMAR (do agente de follow-up)\n" + geral if geral else "",
        "# NESTA ETAPA\n" + da_etapa if da_etapa else "",
        instrucao_do_passo(config, passo, total, lead.get("etapa")),
        "Orientação para esta retomada: " + orientacao if orientacao else "",
        ponto_da_retomada(historico or [], lead.get("etapa")),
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
_FALA_DE_HONORARIOS = re.compile(r"\bhonorari\w*|\bcobra(?:mos|m)?\b|\batrasad\w*|\bparcela\w*|\bescritorio recebe\b")
_NUMERO_DE_HONORARIOS = re.compile(r"\d|%|\bpor cento\b|\bsalarios?\b")


def honorarios_apresentados(historico: list[dict[str, Any]]) -> bool:
    """O áudio de honorários do roteiro (o nome do arquivo na marca "[mídia enviada: ...]") ou um texto da casa que fala
    de honorários com número ou percentual já está na conversa. "Só paga se for aprovado" sozinho não conta."""
    for m in historico:
        if m.get("autor") not in _AUTORES_DA_CASA:
            continue
        texto = str(m.get("texto") or "")
        if _MIDIA_DE_HONORARIOS.search(texto):
            return True
        normal = _normal(texto)
        if _FALA_DE_HONORARIOS.search(normal) and _NUMERO_DE_HONORARIOS.search(normal):
            return True
    return False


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
        if frases:
            return frases[-1][:300]
    return ""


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


def alvo_da_retomada(historico: list[dict[str, Any]]) -> tuple[str, str]:
    """De onde retomar: ("pendente", a pergunta) | ("leve", "") quando ela já foi feita 2 vezes e o lead não respondeu |
    ("proxima", a pergunta esgotada) quando ele falou do assunto sem fechar a resposta | ("", "") sem pergunta parada."""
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


_CONVITE = re.compile(r"\b(?:posso|podemos|vamos|quer que|conseguiu (?:entender|ouvir|ver|assinar|pensar)|entendeu|ficou (?:claro|alguma|com)|"
                      r"tem (?:mais )?alguma (?:duvida|coisa))\b")


def desvio_da_retomada(textos: list[str], historico: list[dict[str, Any]]) -> str | None:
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
    modo, alvo = alvo_da_retomada(historico)
    if modo not in ("pendente", "leve"):
        return None
    do_alvo = _dados_pedidos(alvo) if alvo else set()
    if modo == "pendente" and not do_alvo:
        return None
    for q in perguntas:
        novos = _dados_pedidos(q)
        if novos and not novos & do_alvo and not (alvo and turno._mesmo_assunto_da_pergunta(q, alvo)):
            return "pulou a pergunta que ficou sem resposta"
    return None


_SE_APRESENTOU = re.compile(r"\b(?:sou (?:a|o)|me chamo)\b")
AINDA_QUER_AJUDA = "Você ainda quer ajuda com o seu caso?"


def reserva_da_retomada(historico: list[dict[str, Any]], primeiro: str, fatos: dict[str, Any] | None = None) -> str | None:
    """Texto do sistema quando a retomada da IA pulou ou repetiu pergunta: a pergunta parada, com as palavras de antes, ou
    "ainda quer ajuda?" (uma vez). None: vai a reserva comum."""
    ola = f"Oi, {primeiro}!" if primeiro else "Oi!"
    modo, alvo = alvo_da_retomada(historico)
    if modo == "pendente" and _dados_pedidos(alvo) and len(alvo) <= 160 and not _SE_APRESENTOU.search(_normal(alvo)) and not pergunta_o_que_ja_sabe([alvo], fatos) \
            and not desvio_da_retomada([alvo], historico):
        return f"{ola} Para eu seguir com o seu caso, só preciso desta resposta: {alvo[:1].lower()}{alvo[1:]}"
    if any(_normal("ainda quer ajuda") in _normal(m.get("texto")) for m in historico or [] if m.get("autor") != "lead"):
        return None
    return f"{ola} {AINDA_QUER_AJUDA}"


def ponto_da_retomada(historico: list[dict[str, Any]], etapa: str | None) -> str:
    """Linha do sistema com o ponto exato da retomada: a pergunta pendente e, no Closer, se os honorários já foram
    apresentados (antes deles não se pede a ficha)."""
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
    modo, pendente = alvo_da_retomada(historico)
    linhas = []
    esgotada = insistencia.pergunta_esgotada(historico) if modo == "proxima" else None
    if modo == "leve":
        # 17/12 (manhã, ~10 leads: Elson a3c163c0, Paloma 2cb1b62b, Viana 00d89078...): o lead nunca respondeu a data do
        # acidente e o toque veio "Tudo bem, sem problema se não lembrar a data... estava de carteira assinada?" ou "Só
        # falta você me contar a limitação", como se o resto tivesse sido respondido. Calado não é "não lembro".
        linhas.append("A pessoa não respondeu NADA às suas últimas perguntas. Não repita a pergunta e NÃO passe para a "
                      "próxima do roteiro; não aja como se ela tivesse respondido ou dito que não lembra (nada de "
                      "\"Tudo bem\", \"Sem problema\", \"Tá certo\", \"Só falta\"). Mande uma retomada curta e leve, "
                      "sem pergunta do roteiro: pergunte se ela ainda quer ajuda com o caso. Se você já perguntou isso "
                      "antes, não repita: dê um motivo concreto para ela responder.")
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
    if etapa == "closer" and not honorarios_apresentados(historico):
        linhas.append("Os honorários ainda NÃO foram apresentados a esta pessoa: não peça para começar a ficha e não fale "
                      "de ficha, dados, contrato ou formalização. "
                      + ("Retome a pergunta pendente." if pendente else
                         "Retome pelo primeiro passo do seu roteiro: ofereça explicar como o benefício funciona."))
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
    return "\n".join(f"{rotulo.get(m['autor'], 'equipe')}: {re.sub(r'\s*\n\s*', ' ', str(m['texto']).strip())}"
                     for m in historico if str(m.get("texto") or "").strip())


# ------------------------------------------------------------------ saída do agente do lead
_PROIBIDO = re.compile(r"https?://|www\.|R\$\s*\d|\{\{|\[\[", re.I)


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


# "Você comentou que ..." e o que vem logo depois (AA P01 / Autismo P26: a retomada citava o que o lead nunca disse).
_VOCE_DISSE = re.compile(r"voc[eê] (?:j[aá] )?(?:me )?(?:comentou|falou|contou|disse)\s+(?:que\s+|sobre\s+|d[oa]s?\s+)?"
                         r"((?:\S+\s*){1,8})", re.I)
_EU_DISSE = re.compile(r"(?:j[aá] (?:te |lhe )?(?:expliquei|falei|contei|mostrei|mandei|disse)|como (?:eu )?(?:te |lhe )?"
                       r"(?:expliquei|falei|disse|mostrei))\s+(?:que\s+|sobre\s+|d[oa]s?\s+|antes\s*,?\s*)?((?:\S+\s*){1,8})",
                       re.I)
_PALAVRAS_VAZIAS = {"que", "sobre", "seu", "sua", "seus", "suas", "uma", "para", "pra", "com", "ainda", "esta", "estava",
                    "tinha", "tem", "voce", "isso", "esse", "essa", "mais", "muito", "quando", "como", "aqui"}


_COMO_SE_RESPONDEU = re.compile(r"^\W*(?:ta certo|perfeito|otimo|entendi|entendido|certo|combinado|beleza|"
                                r"que bom|maravilha|show|anotado|obrigad[oa]|excelente)\b")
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


def pergunta_o_que_ja_sabe(textos: list[str], fatos: dict[str, Any] | None) -> str | None:
    """A retomada pergunta um dado que o lead já deu (e está anotado). Devolve qual. 19/12: todos os dados que a conversa
    já confere (nome, data, sequela, idade, grupo, gravidez...), não só três."""
    from app.cerebro import turno

    if sabidos := turno._pergunta_de_dado_informado(
            [q for t in textos for q in re.findall(r"[^.!?\n]+\?", t or "") if not _PERGUNTA_DO_EMPREGO_ANTERIOR.search(_normal(q))],
            {c: v for c, v in (fatos or {}).items() if (c, str(v)) != ("tem_advogado_no_caso", "sim")}):
        return sabidos[0]
    perguntas = [n for t in textos for q in re.findall(r"[^.!?\n]+\?", t or "")
                 if not _PERGUNTA_DO_EMPREGO_ANTERIOR.search(n := _normal(q))]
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
