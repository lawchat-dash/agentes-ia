"""As mensagens da Helena viram falas prontas para o PDF: quem falou, quando e o quê.

A Helena é a fonte única, com ou sem IA: só ela tem tudo o que a pessoa viu (o lead, a equipe, a IA, os disparos). O
nosso banco só completa, pelo id da mensagem: qual fala é da IA (e o nome do agente) e a transcrição que a Helena não
tem. Conversa sem IA não tem nada no banco e sai completa do mesmo jeito.

Nunca vai para o PDF: nota interna, troca de equipe, rastreio de anúncio, o que a IA anotou para ela mesma
(texto_extraido tem instruções do motor). Nada some calado: o que não dá para mostrar vira uma indicação ("Áudio sem
transcrição", "Mensagem apagada"), e o arquivo leva o link da plataforma para ouvir ou abrir (dono, 28/12).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from urllib.parse import SplitResult, parse_qs, quote, urlsplit

from app.exportar_conversa.texto import limpar, nome as nome_limpo, simples

INTERNAS = {"NOTE", "TRANSITION", "TRACK"}               # só a equipe vê: nunca vão para a pessoa
TIPOS = {"TEXT": "texto", "LIST": "texto", "BUTTONS": "texto", "AUDIO": "audio", "PTT": "audio", "VOICE": "audio",
         "IMAGE": "imagem", "VIDEO": "video", "DOCUMENT": "documento", "FILE": "documento", "STICKER": "figurinha",
         "LOCATION": "localizacao", "CONTACT": "contato", "CONTACTS": "contato"}
AUTOMATICAS = {"BOT", "CAMPAIGN", "OFFICE_HOURS", "PAYMENT", "API"}
REACOES = {"SMILE": "😊", "SAD": "😢", "WOW": "😮", "LOVE": "❤️"}
MENSAGEM_AUTOMATICA = "Mensagem automática"
EQUIPE = "Equipe"


@dataclass
class Arquivo:
    """Um arquivo da conversa. `quadro` só serve para baixar a miniatura; `url` também vira o link de abrir (`link`)."""

    tipo: str                                   # imagem | figurinha | audio | video | documento
    nome: str = ""
    extensao: str = ""
    tamanho: int = 0
    url: str = ""
    quadro: str = ""                            # miniatura pronta (vídeo e documento)
    imagem: str = ""                            # o nome da miniatura dentro do PDF, depois de baixada
    largura: int = 0
    altura: int = 0

    @property
    def endereco(self) -> str:
        return self.url if self.tipo in ("imagem", "figurinha") else self.quadro

    @property
    def vence(self) -> datetime | None:
        """Até quando o link funciona: a plataforma assina cada um e escreve o prazo nele (hoje, 1 ano)."""
        prazo = parse_qs(_partes(self.url).query).get("Expires", [""])[0]
        try:
            return datetime.fromtimestamp(int(prazo), timezone.utc) if prazo.isdecimal() else None
        except (OverflowError, OSError, ValueError):
            return None

    @property
    def link(self) -> str:
        """O endereço para ouvir ou abrir o arquivo; vazio quando não é um endereço da internet ou já venceu."""
        partes = _partes(self.url)
        if self.tipo == "figurinha" or partes.scheme != "https" or "." not in partes.netloc or "@" in partes.netloc or len(self.url) > 2000:
            return ""
        vence = self.vence
        if vence and vence <= datetime.now(timezone.utc):
            return ""
        return quote(self.url, safe="%/:?#[]@!$&'()*+,;=~")         # nome de arquivo com acento ou espaço


def _partes(url: str) -> SplitResult:
    try:
        return urlsplit(url)
    except ValueError:
        return urlsplit("")


@dataclass
class Fala:
    id: str
    em: datetime
    papel: str                                  # contato | equipe | ia | automatica
    quem: str
    tipo: str                                   # texto | audio | imagem | video | documento | ... | apagada | outro
    texto: str = ""
    rodape: str = ""
    arquivos: list[Arquivo] = field(default_factory=list)
    transcricao: str = ""
    final_nao_transcrito: bool = False
    local: dict[str, str] | None = None
    contatos: list[dict[str, str]] = field(default_factory=list)
    cita: tuple[str, str] | None = None         # (quem falou, começo do que foi citado)
    reacoes: list[str] = field(default_factory=list)
    situacao: str = ""                          # nao_entregue | aguardando (a pessoa ainda não recebeu)


# --------------------------------------------------------------------------------------------------------- partes
def _dict(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def _hora(valor: Any) -> datetime | None:
    try:
        momento = datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if momento.year < 2000:                     # data zerada ("0001-01-01T00:00:00") é "não tem"
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)      # a API responde em UTC


def interna(item: Mapping[str, Any]) -> bool:
    """Só a equipe vê (nota, troca de equipe, rastreio)? Então não vai para o PDF nem entra na conta."""
    return str(item.get("type") or "TEXT").upper() in INTERNAS


def hora_da_mensagem(item: Mapping[str, Any]) -> datetime | None:
    """A hora que a pessoa vê no WhatsApp (timestamp); sem ela, a de registro."""
    return _hora(item.get("timestamp")) or _hora(item.get("createdAt"))


def chave_do_nome(nome: Any) -> str:
    sem = unicodedata.normalize("NFKD", limpar(nome).casefold())
    return " ".join("".join(c for c in sem if c.isalnum() or c.isspace()).split())


class Equipe:
    """Quem é da equipe da conta (GET core/v1/agent), pelo id e pelo nome da assinatura."""

    def __init__(self, atendentes: Iterable[Mapping[str, Any]] = ()) -> None:
        self.por_id: dict[str, str] = {}
        self._por_nome: dict[str, set[str]] = {}
        for a in atendentes or ():
            nome = nome_limpo(a.get("name") or a.get("shortName"), 60)
            if not nome:
                continue
            for ident in (a.get("id"), a.get("userId")):
                if ident:
                    self.por_id[str(ident).lower()] = nome
            for assinado in (a.get("name"), a.get("shortName")):
                if chave := chave_do_nome(assinado):
                    self._por_nome.setdefault(chave, set()).add(nome)

    def nome(self, *idents: Any) -> str:
        return next((self.por_id[str(i).lower()] for i in idents if i and str(i).lower() in self.por_id), "")

    def assinado(self, assinatura: str) -> str:
        """O nome do atendente que assina assim ("Paula" para Paula Souza), ou "" se não é ninguém da equipe."""
        chave = chave_do_nome(assinatura)
        if len(chave) < 2:
            return ""
        nomes = self._por_nome.get(chave) or set().union(
            *(n for c, n in self._por_nome.items() if c.startswith(chave + " ")))
        return next(iter(nomes)) if len(nomes) == 1 else (nome_limpo(assinatura, 60) if nomes else "")


# A Helena assina a fala da equipe no próprio texto: "*Paula:* Olá", "*Paula:*\nOlá" ou "*Paula*:\nOlá".
_ASSINATURA = re.compile(r"^\s*\*([^*:\n]{2,60})(?::\*|\*:)[ \t]*\n?")


def separar_assinatura(texto: str, equipe: Equipe) -> tuple[str, str]:
    """(nome de quem assinou, texto sem a assinatura). Só tira quando o nome é de alguém da equipe: "*Atenção:* traga o
    laudo" é conteúdo e fica."""
    if (achado := _ASSINATURA.match(texto)) and (nome := equipe.assinado(achado.group(1))):
        return nome, texto[achado.end():].strip()
    return "", texto


def telefone_legivel(valor: Any) -> str:
    """+55 (31) 99999-8888; número de fora do Brasil, só com o +. Sem número de verdade, vazio."""
    bruto = str(valor or "")
    if "@lid" in bruto.lower():                 # id de privacidade do WhatsApp: não é telefone
        return ""
    digitos = re.sub(r"\D", "", bruto.split("@")[0])
    if len(digitos) in (10, 11) and not bruto.strip().startswith("+"):
        digitos = "55" + digitos
    if len(digitos) < 8 or len(digitos) > 15:
        return ""
    if digitos.startswith("55") and len(digitos) in (12, 13):
        meio = len(digitos) - 4
        return f"+55 ({digitos[2:4]}) {digitos[4:meio]}-{digitos[meio:]}"
    return "+" + digitos


class Participantes:
    """Quem fala num grupo. A Helena só manda um código (senderId), sem dizer o nome: quando ele é um telefone, vai o
    telefone; senão, "Participante 1", "Participante 2"... Sem código nenhum, fica o nome do grupo."""

    def __init__(self, grupo: str) -> None:
        self.grupo, self._nomes = grupo, {}

    def nome(self, codigo: Any) -> str:
        chave = str(codigo or "").strip()
        if not chave:
            return self.grupo
        if chave not in self._nomes:
            fone = telefone_legivel(chave) if re.fullmatch(r"\+?[\d ()-]{8,20}(?:@[\w.]+)?", chave) else ""
            self._nomes[chave] = fone or f"Participante {1 + sum(n.startswith('Participante') for n in self._nomes.values())}"
        return self._nomes[chave]


# ------------------------------------------------------------------------------------------------------- arquivos
def _tipo_do_arquivo(arquivo: Mapping[str, Any], da_mensagem: str) -> str:
    mime = str(arquivo.get("mimeType") or "").lower()
    if da_mensagem == "figurinha":
        return "figurinha"
    for prefixo, tipo in (("image/", "imagem"), ("audio/", "audio"), ("video/", "video")):
        if mime.startswith(prefixo):
            return tipo
    return da_mensagem if da_mensagem in ("imagem", "audio", "video") else "documento"


def _arquivos(detalhes: Mapping[str, Any], da_mensagem: str) -> list[Arquivo]:
    brutos = [detalhes.get("file"), *(detalhes.get("files") if isinstance(detalhes.get("files"), list) else []),
              _dict(detalhes.get("fileAsLink")).get("file")]
    saida, vistos = [], set()
    for bruto in brutos:
        bruto = _dict(bruto)
        chave = str(bruto.get("id") or bruto.get("publicUrl") or bruto.get("name") or "")
        if not chave or chave in vistos:
            continue
        vistos.add(chave)
        nome = simples(bruto.get("name"), 120)
        extensao = str(bruto.get("extension") or (nome.rsplit(".", 1)[-1] if "." in nome else "")).strip(". ").lower()
        try:
            tamanho = max(0, int(float(bruto.get("size") or 0)))
        except (TypeError, ValueError, OverflowError):
            tamanho = 0
        saida.append(Arquivo(
            tipo=_tipo_do_arquivo(bruto, da_mensagem), nome=nome, extensao=extensao[:8] if extensao.isalnum() else "",
            tamanho=tamanho, url=str(bruto.get("publicUrl") or bruto.get("publicUrlDownload") or ""),
            quadro=str(_dict(bruto.get("thumbnail")).get("publicUrl") or "")))
    return saida


# ---------------------------------------------------------------------------------------------------- transcrição
_FALA_NO_MARCADOR = re.compile(
    r"^\[O (?:lead|atendente) enviou [^\]]*?(?:O que se ouve|O que ele fala no v[ií]deo|O que ele fala|O que ele disse): "
    r"(.*?)\](?:\s*\nLegenda do .*)?\s*$", re.S)


def _fala_limpa(texto: Any) -> tuple[str, bool]:
    """(a fala, o fim ficou de fora?). Ruído, silêncio e transcritor em laço contam como sem transcrição."""
    from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO, fala_do_audio

    fala, erro = fala_do_audio(str(texto or "").strip())
    if erro:
        return "", False
    cortado = NOTA_FIM_NAO_TRANSCRITO in fala
    return limpar(fala.replace(NOTA_FIM_NAO_TRANSCRITO, "")), cortado


def fala_do_banco(texto_extraido: Any) -> tuple[str, bool]:
    """A fala do áudio ou do vídeo guardada pelo motor, sem os marcadores. O que é instrução para a IA não sai."""
    from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO

    bruto = str(texto_extraido or "")
    cortado = NOTA_FIM_NAO_TRANSCRITO in bruto
    bruto = bruto.replace(NOTA_FIM_NAO_TRANSCRITO, "").strip()
    if achado := _FALA_NO_MARCADOR.match(bruto):
        bruto = achado.group(1)
    elif bruto.startswith("["):
        return "", False
    fala, laco = _fala_limpa(bruto)
    return fala, bool(fala) and (cortado or laco)


# ------------------------------------------------------------------------------------------------- local e contato
def _local(detalhes: Mapping[str, Any]) -> dict[str, str] | None:
    bruto = _dict(detalhes.get("location"))
    if not bruto:
        return None
    try:
        lat, lon = float(bruto.get("latitude")), float(bruto.get("longitude"))  # type: ignore[arg-type]
        valido = -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon)
    except (TypeError, ValueError):
        valido = False
    return {"nome": simples(bruto.get("name"), 120), "endereco": simples(bruto.get("address"), 240),
            "mapa": f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}" if valido else ""}


def _contatos(detalhes: Mapping[str, Any], texto: str) -> list[dict[str, str]]:
    brutos = detalhes.get("contacts") if isinstance(detalhes.get("contacts"), list) else [detalhes.get("contact")]
    saida = []
    for bruto in brutos:
        bruto = _dict(bruto)
        nome = simples(bruto.get("name"), 120)
        fone = simples(bruto.get("phoneNumberFormatted"), 40) or telefone_legivel(bruto.get("phoneNumber"))
        if nome or fone:
            saida.append({"nome": nome, "telefone": fone, "email": simples(bruto.get("email"), 120)})
    if not saida and "BEGIN:VCARD" in texto.upper():
        for cartao in re.split(r"(?i)BEGIN:VCARD", texto)[1:]:
            nome = re.search(r"(?im)^FN[^:\n]*:(.+)$", cartao)
            fones = [f for f in (telefone_legivel(n) for n in re.findall(r"(?im)^(?:item\d+\.)?TEL[^:\n]*:(.+)$", cartao)) if f]
            if nome or fones:
                saida.append({"nome": simples(nome.group(1), 120) if nome else "", "telefone": ", ".join(dict.fromkeys(fones)),
                              "email": ""})
    return saida


# ---------------------------------------------------------------------------------------------------------- montar
def _quem(item: Mapping[str, Any], texto: str, *, contato: str | Participantes, equipe: Equipe,
          no_banco: Mapping[str, Any]) -> tuple[str, str, str]:
    """(papel, nome, texto sem a assinatura da equipe)."""
    if str(item.get("direction") or "").upper() == "FROM_HUB":
        return "contato", contato if isinstance(contato, str) else contato.nome(item.get("senderId")), texto
    origem, autor = str(item.get("origin") or "").upper(), no_banco.get("autor")
    if autor == "ia":
        return "ia", nome_limpo(no_banco.get("agente"), 60) or "Assistente virtual", texto
    if autor != "humano" and (origem in AUTOMATICAS or autor in ("automacao", "sistema")):
        return "automatica", MENSAGEM_AUTOMATICA, texto
    assinou, sem_assinatura = separar_assinatura(texto, equipe)
    return "equipe", equipe.nome(item.get("userId"), item.get("senderId")) or assinou or EQUIPE, sem_assinatura


def montar(itens: Iterable[Mapping[str, Any]], *, nome_contato: str = "Contato", equipe: Equipe | None = None,
           do_banco: Mapping[str, Mapping[str, Any]] | None = None, grupo: bool = False,
           inicio: datetime | None = None, fim: datetime | None = None) -> list[Fala]:
    """As falas em ordem, uma vez cada. `inicio` e `fim` (com fuso; `fim` fica de fora) recortam o período."""
    equipe, do_banco, nome_contato = equipe or Equipe(), do_banco or {}, nome_limpo(nome_contato) or "Contato"
    contato = Participantes(nome_contato) if grupo else nome_contato
    vistos: set[str] = set()
    ordenadas: list[tuple[datetime, datetime, int, Mapping[str, Any]]] = []
    ultima = datetime(2000, 1, 1, tzinfo=timezone.utc)
    for n, item in enumerate(itens):
        if not isinstance(item, Mapping) or interna(item):
            continue
        ident = str(item.get("id") or f"sem-id-{n}")
        if ident in vistos:
            continue
        vistos.add(ident)
        em = hora_da_mensagem(item) or ultima              # sem hora nenhuma: logo depois da anterior
        ultima = em
        ordenadas.append((em, _hora(item.get("createdAt")) or em, n, item))
    ordenadas.sort(key=lambda x: x[:3])                    # empate no segundo: a ordem de registro e a da Helena

    falas: list[Fala] = []
    citaveis: dict[str, tuple[str, str]] = {}
    for em, _, n, item in ordenadas:
        ident = str(item.get("id") or f"sem-id-{n}")
        fala = _fala(ident, em, item, contato, equipe, do_banco.get(ident) or {})
        if citada := citaveis.get(str(item.get("refId") or "")):
            fala.cita = citada
        citaveis[ident] = (fala.quem, _amostra(fala))
        if (inicio is None or em >= inicio) and (fim is None or em < fim):
            falas.append(fala)
    return falas


NOMES = {"audio": "Áudio", "imagem": "Foto", "video": "Vídeo", "documento": "Documento", "figurinha": "Figurinha",
         "localizacao": "Localização", "contato": "Contato", "apagada": "Mensagem apagada", "outro": "Mensagem"}


def _amostra(fala: Fala) -> str:
    """O começo da fala, para a citação."""
    texto = simples(fala.texto or fala.transcricao, 140)
    nome = NOMES.get(fala.tipo, "")
    if fala.tipo == "documento" and fala.arquivos and fala.arquivos[0].nome and not texto:
        texto = fala.arquivos[0].nome
    return f"{nome}: {texto}" if nome and texto and fala.tipo != "apagada" else texto or nome


def _fala(ident: str, em: datetime, item: Mapping[str, Any], contato: str | Participantes, equipe: Equipe,
          no_banco: Mapping[str, Any]) -> Fala:
    detalhes = _dict(item.get("details"))
    bruto = str(item.get("type") or "TEXT").upper()
    tipo = TIPOS.get(bruto, "outro")
    papel, quem, texto = _quem(item, limpar(item.get("text")), contato=contato, equipe=equipe, no_banco=no_banco)
    status = str(item.get("status") or "").upper()
    fala = Fala(id=ident, em=em, papel=papel, quem=quem, tipo=tipo)
    if status == "DELETED":
        fala.tipo = "apagada"                              # o que foi apagado não volta no PDF
        return fala
    if papel != "contato":
        fala.situacao = {"FAILED": "nao_entregue", "WAIT_REPLY": "aguardando"}.get(status, "")
    fala.arquivos = _arquivos(detalhes, tipo)
    if fala.arquivos and tipo in ("texto", "outro", "documento"):
        fala.tipo = fala.arquivos[0].tipo                  # foto mandada "como documento" aparece como foto
    fala.rodape = limpar(detalhes.get("footerText"))[:300]
    fala.reacoes = [r for r in (REACOES.get(str(detalhes.get("reactionToContact") or "").upper(), ""),
                                limpar(detalhes.get("reactionFromContact"))[:16]) if r]
    if fala.tipo in ("audio", "video"):
        fala.transcricao, fala.final_nao_transcrito = _fala_limpa(_dict(detalhes.get("transcription")).get("text"))
        if not fala.transcricao:
            fala.transcricao, fala.final_nao_transcrito = fala_do_banco(no_banco.get("texto_extraido"))
        if chave_do_nome(texto) and chave_do_nome(texto) == chave_do_nome(fala.transcricao):
            texto = ""                                     # a transcrição repetida na legenda
    if fala.tipo == "localizacao":
        fala.local = _local(detalhes)
    if fala.tipo == "contato":
        fala.contatos = _contatos(detalhes, texto)
        if "BEGIN:VCARD" in texto.upper():
            texto = ""
    if texto and any(texto == a.nome for a in fala.arquivos):
        texto = ""                                         # o nome do arquivo repetido na legenda
    fala.texto = texto
    if fala.tipo == "texto" and not texto and not fala.arquivos:
        fala.tipo = "outro"
    return fala


def contar(falas: Iterable[Fala]) -> dict[str, int]:
    """Quantas de cada, para o cabeçalho e os avisos."""
    total: dict[str, int] = {"mensagens": 0, "audios_sem_texto": 0, "nao_entregues": 0}
    for f in falas:
        total["mensagens"] += 1
        total[f.papel] = total.get(f.papel, 0) + 1
        total["tipo_" + f.tipo] = total.get("tipo_" + f.tipo, 0) + 1
        total["audios_sem_texto"] += f.tipo == "audio" and not f.transcricao
        total["nao_entregues"] += f.situacao == "nao_entregue"
    return total
