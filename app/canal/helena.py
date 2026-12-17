"""Canal Helena (wts.chat): lê o webhook e envia mensagens.

É o único arquivo que conhece o formato da Helena. O resto do sistema recebe um
`Evento` já classificado.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

TIPOS = {
    "TEXT": "texto", "AUDIO": "audio", "PTT": "audio", "VOICE": "audio", "IMAGE": "imagem",
    "VIDEO": "video", "DOCUMENT": "documento", "FILE": "documento", "STICKER": "figurinha",
    "LOCATION": "localizacao", "CONTACT": "contato", "CONTACTS": "contato",
}
IGNORADOS = {"TRANSITION", "NOTE"}

log = logging.getLogger("agentesia.helena")


@dataclass
class Evento:
    """O que aconteceu, já sem o formato da Helena."""

    classe: str                      # lead | humano | api | rastreio | status | ignorar
    id_externo: str | None = None    # id da mensagem na Helena
    id_conta: str | None = None      # companyId
    id_sessao: str | None = None
    numero_canal: str | None = None  # número do escritório, só dígitos
    numero_lead: str | None = None   # número do lead, só dígitos
    tipo: str = "texto"
    texto: str | None = None
    texto_extraido: str | None = None
    url_midia: str | None = None
    enviada_em: datetime | None = None
    motivo: str = ""                 # por que foi ignorado
    nome_contato: str | None = None  # nome do WhatsApp/Helena, quando o webhook traz
    origem: dict[str, Any] | None = None  # anúncio/UTM (app/origem.py)
    bruto: dict[str, Any] | None = None
    ruido: str | None = None         # nao_chegou | resposta_automatica | corrente (ruido_do_lead)


def so_digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def normalizar_telefone(valor: Any) -> str | None:
    """Telefone brasileiro só com dígitos, com 55 e com o nono dígito do celular."""
    digitos = so_digitos(valor).lstrip("0")
    if not digitos:
        return None
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if digitos.startswith("55") and len(digitos) == 12 and digitos[4] in "6789":
        digitos = digitos[:4] + "9" + digitos[4:]      # celular sem o nono dígito
    return digitos


def numero_do_lead(valor: Any) -> str | None:
    """Número do lead, ou None quando o WhatsApp não informou um telefone de verdade.

    '@lid' é o id de privacidade do WhatsApp (não é telefone): sem isso, '123456789012345@lid' virava um lead com
    telefone 123456789012345 (card, contrato e avisos com o número errado, e lead duplicado quando o número aparecesse).
    Não exige 55: lead estrangeiro vale. Só descarta o que não cabe em telefone: sem 55 e com mais de 13 dígitos."""
    bruto = str(valor or "").strip().lower()
    if not bruto or "@lid" in bruto:
        return None
    numero = normalizar_telefone(bruto)
    if not numero or (not numero.startswith("55") and len(numero) > 13) or len(numero) > 15:
        return None
    return numero


def telefone_do_contato(conteudo: dict[str, Any]) -> str | None:
    """Telefone do contato da conversa em campos que não são o from/to (que podem vir como '@lid'): contact.phonenumber
    (o mesmo que o filtro já lê) e contactDetails. Reserva para o WhatsApp que esconde o número no from."""
    for fonte in (conteudo.get("contact"), conteudo.get("contactDetails"), (conteudo.get("details") or {}).get("contactDetails")):
        if not isinstance(fonte, dict):
            continue
        for campo in ("phonenumber", "phoneNumber", "phone"):
            if numero := numero_do_lead(fonte.get(campo)):
                return numero
    return None


def id_contato_do_webhook(conteudo: dict[str, Any]) -> str | None:
    """Id do contato na Helena, quando o webhook traz (contactId ou contact.id)."""
    contato = conteudo.get("contact") if isinstance(conteudo.get("contact"), dict) else {}
    valor = conteudo.get("contactId") or contato.get("id") or (conteudo.get("details") or {}).get("contactId")
    return str(valor) if valor else None


def digitos_do_lid(conteudo: dict[str, Any]) -> str | None:
    """Os dígitos do '@lid' do from/to (dados antigos gravaram o lead com eles como telefone)."""
    detalhes = conteudo.get("details") or {}
    for valor in (detalhes.get("from"), detalhes.get("to")):
        if "@lid" in str(valor or "").lower() and (digitos := so_digitos(str(valor).split("@")[0])):
            return digitos
    return None


_AVISOS_DE_FORMATO: set[str] = set()


def _quando(valor: Any) -> datetime:
    """Hora da mensagem. Sem fuso não dá para saber se é UTC ou hora local: usa a hora de chegada (e avisa uma vez
    no log, com o valor bruto, para confirmar o formato da Helena). Supor UTC deixaria a IA muda se fosse hora local."""
    agora = datetime.now(timezone.utc)
    try:
        momento = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return agora
    if momento.tzinfo:
        return momento
    if "sem_fuso" not in _AVISOS_DE_FORMATO:
        _AVISOS_DE_FORMATO.add("sem_fuso")
        log.warning("timestamp da Helena sem fuso (%r): usando a hora de chegada", valor)
    return agora


def _transcricao(detalhes: dict[str, Any], com_nota: bool = False) -> str:
    """Fala do áudio ou vídeo transcrita pela Helena. Só ruído ou silêncio (".", "Obrigado por assistir") ou o
    transcritor em laço ("Não é? Não é?...", BPC Autismo A22) conta como sem transcrição; a repetição em laço no meio da
    fala sai sem aviso. `com_nota`: o áudio do lead leva a nota do fim não transcrito (app/midia/extrair.fala_do_audio)."""
    from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO, fala_do_audio

    fala, erro = fala_do_audio(((detalhes.get("transcription") or {}).get("text") or "").strip())
    if erro:
        return ""
    return fala if com_nota else fala.replace("\n" + NOTA_FIM_NAO_TRANSCRITO, "")


def _contato_do_cartao(conteudo: dict[str, Any]) -> tuple[str, str] | None:
    """(nome, telefone) do cartão de contato que o lead mandou, quando o webhook traz o vCard (Maternidade A07: a lead
    passou o contato da titular). O campo não está documentado no evento da Helena: lê os nomes mais prováveis (vcard,
    vCard, contacts) em details e no conteúdo, nunca o "contact" da conversa (o próprio lead); sem nada legível, None (fica o marcador de sempre)."""
    detalhes = conteudo.get("details") or {}
    candidatos: list[Any] = []
    for fonte in (detalhes, conteudo):
        if isinstance(fonte, dict):
            for chave in ("vcard", "vCard", "VCARD", "contacts", "contactCard", "contactMessage"):
                if fonte.get(chave):
                    candidatos.append(fonte[chave])
    for candidato in candidatos:
        itens = candidato if isinstance(candidato, list) else [candidato]
        for item in itens:
            nome, telefone = "", ""
            if isinstance(item, dict):
                cartao = item.get("vcard") or item.get("vCard") or ""
                nome = str(item.get("displayName") or item.get("name") or item.get("fullName") or "").strip()
                telefone = str(item.get("phone") or item.get("phoneNumber") or item.get("number") or "").strip()
                if cartao and (not nome or not telefone):
                    nome_v, tel_v = _ler_vcard(str(cartao))
                    nome, telefone = nome or nome_v, telefone or tel_v
            elif isinstance(item, str):
                nome, telefone = _ler_vcard(item)
            if telefone and len(so_digitos(telefone)) >= 8:
                return nome[:80], telefone[:30]
    return None


def _ler_vcard(cartao: str) -> tuple[str, str]:
    nome = re.search(r"^FN[^:\n]*:(.+)$", cartao, re.M)
    telefone = re.search(r"^(?:item\d+\.)?TEL[^:\n]*:(.+)$", cartao, re.M)
    return (nome.group(1).strip() if nome else ""), (telefone.group(1).strip() if telefone else "")


def _texto_para_a_ia(tipo: str, conteudo: dict[str, Any]) -> str | None:
    """Transforma mídia em texto que a IA entende. Texto simples devolve None."""
    detalhes = conteudo.get("details") or {}
    legenda = str(conteudo.get("text") or "").strip()
    transcricao = _transcricao(detalhes)
    if tipo == "texto":
        # BPC Autismo A01: texto longo encaminhado de outra pessoa (só com a marca real do webhook; a corrente encaminhada
        # continua como ruído, ver ruido_do_lead, que vem depois e vale mais).
        if _encaminhada(conteudo) and len(legenda) >= TEXTO_ENCAMINHADO_LONGO:
            from app.midia import TEXTO_ENCAMINHADO
            return TEXTO_ENCAMINHADO.format(texto=legenda)
        return None
    if tipo == "audio":
        from app.midia import AUDIO_ENCAMINHADO, AUDIO_NAO_OUVIDO      # os mesmos marcadores de app/midia (C02)
        fala = _transcricao(detalhes, com_nota=True)
        if not fala:
            return AUDIO_NAO_OUVIDO
        if _encaminhada(conteudo):
            from app.midia import _sem_nota
            sem_nota, nota = _sem_nota(fala)
            return AUDIO_ENCAMINHADO.format(texto=sem_nota) + nota
        return fala
    if tipo == "video":
        from app.midia import VIDEO_SEM_FALA                  # os mesmos marcadores de app/midia (BPC P01)
        base = f"[O lead enviou um vídeo. O que ele fala: {transcricao}]" if transcricao else VIDEO_SEM_FALA
        return base + (f"\n{legenda}" if legenda else "")
    if tipo == "imagem":
        from app.midia import IMAGEM_SEM_VER
        return IMAGEM_SEM_VER + (f"\nLegenda: {legenda}" if legenda else "")
    if tipo == "figurinha":
        return "[O lead enviou uma figurinha. Trate como reação, não como informação do caso.]"
    if tipo == "documento":
        nome = (detalhes.get("file") or {}).get("name") or ""
        return f"[O lead enviou um documento{f' ({nome})' if nome else ''}. Você não consegue abrir arquivos.]" + \
            (f"\n{legenda}" if legenda else "")
    if tipo == "localizacao":
        return "[O lead enviou uma localização.]"
    if tipo == "contato":
        if cartao := _contato_do_cartao(conteudo):
            return f"[O lead enviou um contato: {cartao[0] or 'sem nome'}, {cartao[1]}]"
        return "[O lead enviou um contato.]"
    return legenda or "[O lead enviou uma mensagem que não pode ser lida.]"


# Texto encaminhado curto ("oi", "bom dia") não é fala de outra pessoa que importe: só o longo ganha o marcador.
TEXTO_ENCAMINHADO_LONGO = 100


# Ruído do WhatsApp que chega como mensagem do lead (análise de ~3.200 conversas reais, 01/2026). Tudo regex
# determinística, antes do turno. "Aguardando mensagem" e o código de confirmação nem são gravados (filtro.antes_do_banco):
# a IA espera a próxima mensagem, e o código nunca vai para fato, resumo ou log.
AGUARDANDO = re.compile(r"aguardando mensagem\.?\s*essa a[cç][aã]o pode levar", re.IGNORECASE)
CODIGO_DE_CONFIRMACAO = re.compile(r"[eé] seu c[oó]digo de confirma[cç][aã]o|\bseu c[oó]digo de confirma[cç][aã]o\b|"
                                   r"leia o qr ?code", re.IGNORECASE)
NAO_SUPORTADA = re.compile(r"o tipo da mensagem enviada pelo contato n[aã]o [eé] suportado|message type unknown|131051|"
                           r"n[aã]o suportada pela api", re.IGNORECASE)
# Resposta automática do WhatsApp Business do próprio lead: só regex forte, numa mensagem sem "?" e sem fato do caso.
RESPOSTA_AUTOMATICA = re.compile(
    r"agrade[cç]o (a |sua |a sua )?mensagem.{0,60}(n[aã]o estou dispon|retorno|responderei)|mensagem autom[aá]tica|"
    r"retornaremos assim que poss[ií]vel|responderemos assim que poss[ií]vel|n[aã]o estamos dispon[ií]veis|"
    r"nosso hor[aá]rio de atendimento [eé]", re.IGNORECASE)
_FATO_DO_CASO = re.compile(r"gr[aá]vida|gestante|beb[eê]|filh[oa]|acidente|inss|benef[ií]cio|\bbpc\b|\bloas\b|laudo|"
                           r"advogad|aposentad|aux[ií]lio|maternidade|defici[eê]ncia|autis", re.IGNORECASE)
# "Não entendi a sua mensagem" está em suspeito.parece_robo (menu de robô), mas sozinho é fala de gente: não cala a IA.
# Revisão da noite: o lead que COMENTA a mensagem automática ("achei que era mensagem automática", "isso é resposta
# automática kkk") é gente, e a IA não pode ficar muda com ele.
_FALA_DE_GENTE = re.compile(r"n[aã]o\s+(?:entendi|compreendi)|"
                            r"\b(?:achei|pensei|parece|parecia|seria|era|isso|voc[eê]s?|vcs?|rob[oô])\b.{0,25}"
                            r"(?:mensagem|resposta)\s+autom[aá]tica", re.IGNORECASE)
# Lista numerada sozinha ("1- RG\n2- CPF\n3- comprovante") casa com o menu de robô de suspeito.py, mas é o lead
# listando o que tem: sem outra marca de robô, não é resposta automática.
_LISTA_NUMERADA = re.compile(r"(?:^|\n)\s*\*?\d{1,2}\s*[-–.)️⃣]\s*\S.*")


def _robo_sem_ser_so_lista(texto: str) -> bool:
    from app.canal import suspeito

    if not suspeito.parece_robo(texto):
        return False
    return suspeito.parece_robo(_LISTA_NUMERADA.sub("\n", texto)) if _LISTA_NUMERADA.search(texto) else True
# Corrente ou propaganda encaminhada: só com a marca de encaminhada no webhook E o ruído conhecido.
CORRENTE = re.compile(r"chat\.whatsapp\.com|br\.gov\.bcb\.pix|tiktok lite|lotof[aá]cil|ganhe r\$|consulte agora",
                      re.IGNORECASE)


def _encaminhada(conteudo: dict[str, Any]) -> bool:
    """O webhook marca a mensagem como encaminhada? (isForwarded, forwarded, forwardingScore...; só se o payload tiver)."""
    for fonte in (conteudo, conteudo.get("details") or {}):
        if not isinstance(fonte, dict):
            continue
        for chave, valor in fonte.items():
            if "forward" in str(chave).lower() and valor not in (None, False, 0, "", "0", "false"):
                return True
    return False


def ruido_do_lead(texto: str | None, conteudo: dict[str, Any] | None = None) -> str | None:
    """nao_chegou | resposta_automatica | corrente, ou None (mensagem normal do lead)."""
    texto = str(texto or "").strip()
    if not texto:
        return None
    if NAO_SUPORTADA.search(texto):
        return "nao_chegou"
    if "?" not in texto and not _FATO_DO_CASO.search(texto) and (
            RESPOSTA_AUTOMATICA.search(texto) or _robo_sem_ser_so_lista(texto)) and not _FALA_DE_GENTE.search(texto):
        return "resposta_automatica"
    if conteudo and _encaminhada(conteudo) and CORRENTE.search(texto):
        return "corrente"
    return None


PREFIXO_DO_ATENDENTE = re.compile(r"^\*[^:*\n]+:\*\s*")     # a Helena assina a fala: "*Paula:* Olá"


def _sem_assinatura(texto: str | None) -> str | None:
    """Tira o "*Nome do atendente:*" do começo do que o atendente escreveu."""
    if not texto:
        return texto
    return PREFIXO_DO_ATENDENTE.sub("", texto, count=1).strip() or None


def _texto_do_atendente(tipo: str, conteudo: dict[str, Any], legenda: str | None) -> str | None:
    """Mídia que o atendente mandou vira um marcador para a IA saber o que a equipe falou. Texto simples devolve None."""
    detalhes = conteudo.get("details") or {}
    transcricao = _transcricao(detalhes)
    extra = f"\n{legenda}" if legenda else ""
    if tipo == "texto":
        return None
    if tipo == "audio":
        return transcricao or "[O atendente enviou um áudio ao lead.]"
    if tipo == "video":
        return "[O atendente enviou um vídeo ao lead.]" + extra
    if tipo == "imagem":
        return "[O atendente enviou uma imagem ao lead.]" + extra
    if tipo == "documento":
        nome = (detalhes.get("file") or {}).get("name") or ""
        return f"[O atendente enviou um documento{f' ({nome})' if nome else ''} ao lead.]" + extra
    if tipo == "figurinha":
        return "[O atendente enviou uma figurinha ao lead.]"
    if tipo == "localizacao":
        return "[O atendente enviou uma localização ao lead.]"
    if tipo == "contato":
        return "[O atendente enviou um contato ao lead.]"
    return legenda or "[O atendente enviou uma mensagem que não pode ser lida.]"


def ler_webhook(corpo: dict[str, Any]) -> Evento:
    """Classifica o webhook da Helena.

    Lead falou:       MESSAGE_RECEIVED, direção FROM_HUB.
    Atendente falou:  direção TO_HUB, origem DEFAULT ou GATEWAY.
    Enviado por API:  direção TO_HUB, origem API (a própria IA ou outra integração;
                      quem separa as duas é o id da mensagem, no pipeline).
    """
    evento_tipo = str(corpo.get("eventType") or "").upper()
    conteudo = corpo.get("content") or {}
    tipo_bruto = str(conteudo.get("type") or "TEXT").upper()
    detalhes = conteudo.get("details") or {}

    if evento_tipo == "TRACK" or tipo_bruto == "TRACK":
        # Anúncio: o lead é quem clicou (from), o canal é o número do escritório (to).
        from app.origem import ler_origem
        return Evento("rastreio", id_externo="track:" + str(conteudo.get("id") or conteudo.get("sessionId") or ""), id_conta=conteudo.get("companyId"),
                      id_sessao=conteudo.get("sessionId"), numero_lead=numero_do_lead(detalhes.get("from")) or telefone_do_contato(conteudo),
                      numero_canal=normalizar_telefone(detalhes.get("to")), origem=ler_origem(conteudo),
                      nome_contato=_nome_do_contato(conteudo, detalhes), bruto=corpo)
    if tipo_bruto in IGNORADOS:
        return Evento("ignorar", motivo=f"tipo {tipo_bruto}", bruto=corpo)
    if not evento_tipo.startswith("MESSAGE"):
        return Evento("ignorar", motivo=f"evento {evento_tipo or 'vazio'}", bruto=corpo)
    if evento_tipo not in ("MESSAGE_RECEIVED", "MESSAGE_SENT"):
        return Evento("status", id_externo=conteudo.get("id"), motivo=evento_tipo, bruto=corpo)

    direcao = str(conteudo.get("direction") or "").upper()
    origem = str(conteudo.get("origin") or "").upper()
    tipo = TIPOS.get(tipo_bruto, "texto")
    do_lead = direcao == "FROM_HUB"
    # Mensagem do lead: from = lead, to = canal. Mensagem enviada: o contrário.
    numero_lead = detalhes.get("from") if do_lead else detalhes.get("to")
    numero_canal = detalhes.get("to") if do_lead else detalhes.get("from")

    if do_lead:
        classe = "lead"
    elif origem in ("DEFAULT", "GATEWAY"):
        classe = "humano"
    elif origem == "API":
        classe = "api"
    else:
        return Evento("ignorar", motivo=f"origem {origem or 'vazia'}", bruto=corpo)

    texto = str(conteudo.get("text")).strip() if conteudo.get("text") else None
    if classe == "humano":
        texto = _sem_assinatura(texto)
        texto_extraido = _texto_do_atendente(tipo, conteudo, texto)
    else:
        texto_extraido = _texto_para_a_ia(tipo, conteudo) if do_lead else None
    if do_lead and tipo_bruto not in TIPOS:
        # Tipo novo ou não mapeado (nota de vídeo redonda, enquete, botão...): fica 'texto' no banco (o CHECK da
        # coluna não aceita outro), mas a IA recebe o que houve em vez de '(mensagem vazia)'.
        log.info("tipo de mensagem desconhecido da Helena: %s", tipo_bruto)
        texto_extraido = texto or (f"[O lead enviou uma mensagem do tipo {tipo_bruto.lower()} que não pode ser lida. "
                                   "Se parecer importante, peça para ele explicar por texto.]")
    ruido = ruido_do_lead(texto, conteudo) if do_lead and tipo == "texto" else None
    if ruido:
        # O motor (app/cerebro/entrada_do_lead.py) reconhece o marcador: nada disso vira fato nem resposta do lead.
        from app.cerebro.entrada_do_lead import MARCA_AUTOMATICA, MARCA_CORRENTE, MARCA_NAO_CHEGOU
        texto_extraido = {"nao_chegou": MARCA_NAO_CHEGOU, "resposta_automatica": f"{MARCA_AUTOMATICA}\n{texto}",
                          "corrente": f"{MARCA_CORRENTE}\n{str(texto)[:300]}"}[ruido]
    return Evento(
        classe=classe,
        id_externo=conteudo.get("id"),
        id_conta=conteudo.get("companyId"),
        id_sessao=conteudo.get("sessionId"),
        numero_canal=normalizar_telefone(numero_canal),
        numero_lead=numero_do_lead(numero_lead) or telefone_do_contato(conteudo),
        tipo=tipo,
        texto=texto,
        texto_extraido=texto_extraido,
        url_midia=(detalhes.get("file") or {}).get("publicUrl"),
        enviada_em=_quando(conteudo.get("timestamp") or conteudo.get("createdAt")),
        nome_contato=_nome_do_contato(conteudo, detalhes) if do_lead else None,
        origem=_origem(conteudo) if do_lead else None,
        bruto=corpo,
        ruido=ruido,
    )


def _origem(conteudo: dict[str, Any]) -> dict[str, Any] | None:
    from app.origem import ler_origem
    return ler_origem(conteudo)


def _nome_do_contato(conteudo: dict[str, Any], detalhes: dict[str, Any]) -> str | None:
    """O campo do nome não é documentado no evento da Helena: tenta os nomes mais prováveis."""
    contato = conteudo.get("contact") if isinstance(conteudo.get("contact"), dict) else {}
    for valor in (contato.get("name"), contato.get("nameWhatsapp"), conteudo.get("contactName"), detalhes.get("contactName"),
                  detalhes.get("senderName"), detalhes.get("pushName"), detalhes.get("name")):
        texto = str(valor or "").strip()
        if texto and not texto.replace("+", "").replace(" ", "").isdigit():
            return texto[:120]
    return None


class ErroHelena(Exception):
    pass


# Pedido que com certeza não chegou à Helena: repetir é seguro.
_NAO_CHEGOU = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _autorizacao(token: str) -> str:
    return token if token.lower().startswith("bearer ") else f"Bearer {token}"


_ENCERRADO = ("COMPLETED", "CLOSED", "FINISHED", "CANCELED", "CANCELLED")


def _sessao_mais_nova(dados: Any, id_canal: str | None) -> str | None:
    """Da lista de atendimentos do contato (GET chat/v1/session), o mais novo ABERTO do canal. Encerrado nunca vale:
    no 1º lead da Inlead do Gasparotto (15/12) o contato tinha um atendimento antigo, concluído por 60 dias sem
    conversa; ele foi o escolhido e a nota e duas partes da resposta foram para lá (chegaram ao WhatsApp, mas não
    apareciam no atendimento novo)."""
    itens = dados.get("items") if isinstance(dados, dict) else dados
    itens = [s for s in itens or [] if isinstance(s, dict) and s.get("id")]
    if id_canal:
        itens = [s for s in itens if str(s.get("channelId") or "") in ("", str(id_canal))]
    abertos = [s for s in itens if str(s.get("status") or "").upper() not in _ENCERRADO]
    abertos.sort(key=lambda s: str(s.get("createdAt") or s.get("startAt") or ""), reverse=True)
    return str(abertos[0]["id"]) if abertos else None


def _sessao_da_mensagem(dados: Any) -> str | None:
    """O atendimento de uma mensagem (GET chat/v1/message/{id}): o jeito certo de saber onde o envio caiu."""
    if not isinstance(dados, dict):
        return None
    sessao = dados.get("session") if isinstance(dados.get("session"), dict) else {}
    valor = dados.get("sessionId") or sessao.get("id")
    return str(valor) if valor else None


class ClienteHelena:
    """Envio de mensagens pela Helena, com até três tentativas por mensagem.

    Só repete o que com certeza não foi aceito (conexão recusada, 429 e os 5xx da própria API: 500, 503...), com pausa
    entre as tentativas (no 429, o Retry-After da Helena, limitado). Timeout de leitura depois de enviado e 502/504 (do
    proxy: o backend pode ter gravado) NÃO repetem: a Helena pode já ter aceitado, e repetir mandaria a mesma frase duas
    ou três vezes ao lead (vira 'sem_confirmacao': o turno trata como talvez enviada e pede conferência)."""

    TALVEZ_ACEITO = (502, 504)

    def __init__(self, url_base: str, http: httpx.AsyncClient | None = None, pausa_s: float = 2.5,
                 pausa_429_s: float = 5.0, pausa_maxima_s: float = 10.0) -> None:
        self._url = url_base.rstrip("/")
        self._http = http or httpx.AsyncClient(timeout=30)
        self._pausa_s = pausa_s
        self._pausa_429_s = pausa_429_s
        self._pausa_maxima_s = pausa_maxima_s
        self._pausa = None                       # testes trocam por um falso; None = asyncio.sleep

    async def fechar(self) -> None:
        await self._http.aclose()

    def _espera_do_429(self, resposta: httpx.Response) -> float:
        try:
            pedida = float(resposta.headers.get("Retry-After", ""))
        except ValueError:
            pedida = self._pausa_429_s
        # Nunca menos que a pausa padrão do 429 (a Helena conta 200 chamadas a cada 5 s), nunca mais que o teto.
        return max(0.0, min(max(pedida, self._pausa_429_s), self._pausa_maxima_s))

    async def _ler(self, token: str, caminho: str, params: dict[str, Any]) -> dict[str, Any]:
        resposta = await self._http.get(f"{self._url}/{caminho}", params=params,
                                        headers={"Authorization": _autorizacao(token), "Accept": "application/json"})
        if resposta.status_code >= 300:
            raise ErroHelena(f"HTTP {resposta.status_code}")
        dados = resposta.json()
        return dados if isinstance(dados, dict) else {}

    async def sessoes_do_contato(self, *, token: str, id_contato: str, maximo: int = 50) -> list[dict[str, Any]]:
        """Atendimentos do contato (id, channelId, datas). Só leitura: o resumo usa para o lead antigo, sem conversa no
        banco (migrado do n8n)."""
        dados = await self._ler(token, "chat/v1/session", {"ContactId": id_contato, "PageSize": maximo})
        return [s for s in dados.get("items") or [] if isinstance(s, dict) and s.get("id")]

    async def mensagens_da_sessao(self, *, token: str, id_sessao: str, maximo_paginas: int = 20) -> list[dict[str, Any]]:
        """Mensagens do atendimento, página por página (100 por página, até `maximo_paginas`). Só leitura."""
        itens: list[dict[str, Any]] = []
        for pagina in range(1, maximo_paginas + 1):
            dados = await self._ler(token, f"chat/v1/session/{id_sessao}/message", {"PageSize": 100, "PageNumber": pagina})
            novos = [m for m in dados.get("items") or [] if isinstance(m, dict)]
            itens += novos
            if not novos or not dados.get("hasMorePages"):
                break
        return itens

    async def nota(self, *, token: str, id_sessao: str, texto: str) -> None:
        """Nota interna no atendimento (só a equipe vê). Uma tentativa: quem chama decide o que fazer se falhar."""
        resposta = await self._http.post(
            f"{self._url}/chat/v1/session/{id_sessao}/note", json={"text": texto[:4000]},
            headers={"Authorization": _autorizacao(token), "Accept": "application/json"})
        if resposta.status_code >= 300:
            raise ErroHelena(f"HTTP {resposta.status_code}")

    async def abrir_atendimento(
        self, *, token: str, de: str, para: str, id_canal: str | None = None,
        texto: str | None = None, url_arquivo: str | None = None, tentativas_sessao: int = 6,
        pausa_sessao_s: float = 1.5, id_modelo: str | None = None, parametros: dict[str, str] | None = None,
    ) -> tuple[str | None, str | None]:
        """1ª mensagem para quem ainda não tem atendimento (lead da Inlead): envia pelo número `de` para `para` abrindo
        o atendimento (forceStartSession, visível, sem robô) e devolve (id da mensagem, id do atendimento).

        A resposta do envio nem sempre traz o atendimento: aí ele é procurado pelo contato (como o BUSCA SESSION ID do
        n8n), algumas vezes, porque a Helena cria o atendimento logo depois de aceitar o envio. Uma tentativa de envio
        só (repetir mandaria a mesma frase duas vezes)."""
        from app.canal.sem_marca import sem_lawchat

        cab = {"Authorization": _autorizacao(token), "Accept": "application/json"}
        corpo_msg: dict[str, Any]
        if id_modelo:                    # número oficial: a conversa nova só começa com mensagem aprovada (17/12)
            corpo_msg = {"templateId": id_modelo,
                         **({"parameters": {k: sem_lawchat(v) for k, v in parametros.items()}} if parametros else {})}
        else:
            corpo_msg = {"text": sem_lawchat(texto)} if texto is not None else {"fileUrl": url_arquivo}
        try:
            resposta = await self._http.post(f"{self._url}/chat/v1/message/send", headers=cab, json={
                "from": de, "to": para, "body": corpo_msg,
                "options": {"forceStartSession": True, "hiddenSession": False, "enableBot": False}})
        except httpx.HTTPError as erro:
            raise ErroHelena(f"sem_confirmacao ({type(erro).__name__})") from erro
        if resposta.status_code >= 300:
            raise ErroHelena(f"HTTP {resposta.status_code}")
        try:
            dados = resposta.json()
        except ValueError:
            dados = {}
        dados = dados if isinstance(dados, dict) else {}
        id_mensagem = dados.get("id") or dados.get("messageId")
        sessao = dados.get("session") if isinstance(dados.get("session"), dict) else {}
        contato = dados.get("contact") if isinstance(dados.get("contact"), dict) else {}
        id_sessao = dados.get("sessionId") or sessao.get("id")
        id_contato = dados.get("contactId") or contato.get("id")
        for tentativa in range(tentativas_sessao):
            if id_sessao:
                break
            if tentativa:
                await (self._pausa or asyncio.sleep)(pausa_sessao_s)
            try:
                if id_mensagem:                      # 1º: o atendimento da própria mensagem enviada
                    r = await self._http.get(f"{self._url}/chat/v1/message/{id_mensagem}", headers=cab)
                    id_sessao = _sessao_da_mensagem(r.json()) if r.status_code < 300 else None
                    if id_sessao:
                        break
                if not id_contato:
                    r = await self._http.get(f"{self._url}/core/v1/contact/phonenumber/{para}", headers=cab)
                    id_contato = (r.json() or {}).get("id") if r.status_code < 300 else None
                if id_contato:
                    r = await self._http.get(f"{self._url}/chat/v1/session", headers=cab, params={
                        "ContactId": id_contato, "PageSize": 20})
                    id_sessao = _sessao_mais_nova(r.json() if r.status_code < 300 else {}, id_canal)
            except (httpx.HTTPError, ValueError, AttributeError):
                continue
        return (str(id_mensagem) if id_mensagem else None), (str(id_sessao) if id_sessao else None)

    async def enviar(
        self, *, token: str, id_sessao: str, id_canal: str | None,
        texto: str | None = None, url_arquivo: str | None = None,
    ) -> str | None:
        """Envia texto ou arquivo no atendimento. Devolve o id da mensagem criada."""
        from app.canal.sem_marca import sem_lawchat

        texto = sem_lawchat(texto)              # "LawChat" nunca vai ao lead (regra do dono, 07/12)
        corpo: dict[str, Any] = {"text": texto} if texto is not None else {"fileUrl": url_arquivo}
        if id_canal:
            corpo["channelId"] = id_canal
        ultimo_erro = ""
        tentativas = 3
        for tentativa in range(tentativas):
            espera = self._pausa_s
            try:
                resposta = await self._http.post(
                    f"{self._url}/chat/v1/session/{id_sessao}/message",
                    json=corpo, headers={"Authorization": _autorizacao(token), "Accept": "application/json"},
                )
            except _NAO_CHEGOU as erro:
                ultimo_erro = type(erro).__name__
            except httpx.HTTPError as erro:
                # ReadTimeout, WriteTimeout, conexão caída no meio: a Helena pode ter recebido. Não repete.
                raise ErroHelena(f"sem_confirmacao ({type(erro).__name__})") from erro
            else:
                if resposta.status_code < 300:
                    try:
                        dados = resposta.json()
                    except ValueError:
                        return None
                    # Corpo inesperado (lista, texto): o envio foi aceito, só não há id para guardar.
                    return dados.get("id") if isinstance(dados, dict) else None
                ultimo_erro = f"HTTP {resposta.status_code}"
                if resposta.status_code in self.TALVEZ_ACEITO:
                    # 502/504 vêm do proxy na frente da Helena: o backend pode já ter gravado e enfileirado a mensagem.
                    raise ErroHelena(f"sem_confirmacao (HTTP {resposta.status_code})")
                if resposta.status_code < 500 and resposta.status_code != 429:
                    break                      # erro do pedido: repetir não resolve
                if resposta.status_code == 429:
                    espera = self._espera_do_429(resposta)
            if tentativa < tentativas - 1 and espera > 0:
                await (self._pausa or asyncio.sleep)(espera)
        raise ErroHelena(ultimo_erro)
