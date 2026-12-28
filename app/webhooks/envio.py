"""Envio de um webhook para o sistema do escritório: endereço conferido, assinatura e resposta em português.

O endereço é escolhido por quem usa o painel, então ele é tratado como suspeito:
  - só https, com nome (nunca IP), sem usuário e senha dentro do endereço;
  - o nome é resolvido AQUI, na hora de conectar, e a conexão vai para o IP conferido: endereço interno, local, da nuvem
    (169.254...) ou reservado é recusado mesmo quando o nome é público e aponta para dentro (inclusive se o DNS mudar
    entre o cadastro e o envio);
  - redirecionamento nunca é seguido: responder 3xx é falha, com a explicação;
  - tempo curto (TETO_S no total) e só o começo da resposta é lido.

Usa o httpcore direto, e não o httpx, por dois motivos: ele aceita a nossa conexão conferida (network_backend) e não
escreve o endereço completo no log (o endereço costuma ter uma chave dentro). Log aqui: só o nome do servidor.

A assinatura segue o Standard Webhooks (https://www.standardwebhooks.com): cabeçalhos webhook-id, webhook-timestamp e
webhook-signature, HMAC-SHA256 de "id.timestamp.corpo". Existe biblioteca pronta em quase toda linguagem.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import ipaddress
import os
import re
import secrets
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpcore

CONECTAR_S = 5.0
RESPONDER_S = 10.0
TETO_S = 15.0                    # do começo ao fim, com DNS e tudo: sistema lento não prende o carteiro
LER_BYTES = 4096                 # da resposta do outro sistema só interessa o começo...
LER_S = 3.0                      # ...e por pouco tempo: quem diz se recebeu é o status, que já chegou
GUARDAR_LETRAS = 600
MAX_URL = 2000
AGENTE = "LawChat-Webhook/1.0"

# Nomes que só existem dentro de uma rede.
_FINAIS_INTERNOS = ("localhost", ".localhost", ".local", ".internal", ".intranet", ".lan", ".home", ".corp", ".private",
                    ".localdomain", ".home.arpa", ".cluster.local")
# Redes que o Python considera públicas e não levam a sistema nenhum de verdade (repetidor de 6to4, fora de uso).
_REDES_RECUSADAS = (ipaddress.ip_network("192.88.99.0/24"),)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")                # IPv6 com um IPv4 dentro: vale a regra do IPv4
# Cabeçalhos que são nossos (ou da própria conexão): não dá para trocar pela tela.
CABECALHOS_NOSSOS = frozenset({
    "host", "content-length", "content-type", "transfer-encoding", "connection", "keep-alive", "upgrade", "te", "trailer",
    "expect", "accept-encoding", "user-agent", "webhook-id", "webhook-timestamp", "webhook-signature",
    "proxy-authorization", "proxy-connection"})
_NOME_DE_CABECALHO = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,80}")


class EnderecoInvalido(ValueError):
    """O endereço não pode ser usado; o texto é a explicação para a pessoa."""


class EnderecoInterno(Exception):
    """O nome aponta para dentro de uma rede (ou para a própria máquina)."""


@dataclass(frozen=True)
class Resultado:
    codigo: str              # ok | http | desativado | redireciona | tempo | dns | conexao | certificado | interno | erro
    status: int | None = None
    ms: int = 0
    resposta: str = ""                    # começo do que o outro sistema respondeu
    erro: str | None = None               # o que aconteceu, em português; None = recebido
    esperar_s: int | None = None          # o outro sistema pediu para esperar (Retry-After)

    @property
    def ok(self) -> bool:
        return self.codigo == "ok"

    @property
    def sem_resposta(self) -> bool:
        """O sistema nem respondeu: insistir agora com os próximos da fila só perderia tempo."""
        return self.codigo in ("tempo", "dns", "conexao", "certificado", "interno")

    @property
    def pede_calma(self) -> bool:
        """429 ou 503: o sistema está de pé, mas pediu para parar um pouco. Os próximos da fila esperam sem gastar tentativa."""
        return self.status in (429, 503)


# ---------------------------------------------------------------------------- endereço
def teste_local_liberado() -> bool:
    """Receptor de teste na própria máquina (http://127.0.0.1): só com AGENTESIA_WEBHOOK_LOCAL=1 E banco também local.
    Em produção o banco é remoto, então a variável sozinha nunca abre a porta."""
    if os.environ.get("AGENTESIA_WEBHOOK_LOCAL") != "1":
        return False
    banco = os.environ.get("AGENTESIA_BANCO_URL", "").strip()
    return (urlsplit(banco).hostname if banco else None) in (None, "localhost", "127.0.0.1", "::1")


def _nossos_enderecos() -> set[str]:
    nossos = (urlsplit(os.environ.get(nome, "").strip()).hostname for nome in ("AGENTESIA_URL_PUBLICA", "AGENTESIA_URL_PAINEL"))
    return {h.lower() for h in nossos if h}


def ip_publico(ip: str) -> bool:
    """Só o que está na internet aberta. Privado, da própria máquina, da nuvem (169.254...), de operadora (100.64...),
    reservado, multicast e os IPv6 que carregam um IPv4 dentro ficam de fora."""
    try:
        e = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(e, ipaddress.IPv6Address):
        if e.ipv4_mapped is not None:
            return ip_publico(str(e.ipv4_mapped))
        if e.sixtofour is not None or e.teredo is not None:
            return False
        if e in _NAT64:
            return ip_publico(str(ipaddress.IPv4Address(int(e) & 0xFFFFFFFF)))
    elif any(e in rede for rede in _REDES_RECUSADAS):
        return False
    return e.is_global and not (e.is_private or e.is_reserved or e.is_multicast or e.is_loopback or e.is_link_local
                                or e.is_unspecified or getattr(e, "is_site_local", False))


def _e_ip(host: str) -> bool:
    """IP em qualquer grafia (127.0.0.1, [::1], 2130706433, 0x7f.1): o último pedaço de um nome nunca é número."""
    if ":" in host:
        return True
    ultimo = host.rstrip(".").rsplit(".", 1)[-1]
    return ultimo.isdigit() or ultimo.lower().startswith("0x")


def validar_url(bruto: Any) -> str:
    """O endereço pronto para usar, ou EnderecoInvalido com o que a pessoa precisa corrigir."""
    url = str(bruto or "").strip()
    if not url:
        raise EnderecoInvalido("Cole o endereço do seu sistema.")
    if len(url) > MAX_URL:
        raise EnderecoInvalido("O endereço é comprido demais.")
    if re.search(r"[\s\x00-\x1f\x7f\\<>\"]", url):
        raise EnderecoInvalido("O endereço tem espaço ou um caractere que não pode. Copie de novo, inteiro.")
    if "{{" in url or "}}" in url:
        raise EnderecoInvalido("O endereço ainda tem um campo entre chaves para preencher. Troque pelo valor de verdade.")
    if "://" not in url:
        url = "https://" + url
    try:
        partes = urlsplit(url)
        porta = partes.port
        host = (partes.hostname or "").rstrip(".").lower()
    except ValueError:
        raise EnderecoInvalido("Esse endereço não é válido. Copie de novo, inteiro.") from None
    if not host:
        raise EnderecoInvalido("Esse endereço não é válido. Copie de novo, inteiro.")
    if partes.username is not None or partes.password is not None:
        raise EnderecoInvalido("Tire o usuário e a senha de dentro do endereço e coloque em Chave de acesso.")
    if teste_local_liberado() and host in ("127.0.0.1", "localhost") and partes.scheme in ("http", "https"):
        return urlunsplit((partes.scheme, partes.netloc, partes.path or "/", partes.query, ""))
    if partes.scheme == "http":
        raise EnderecoInvalido("O endereço precisa começar com https://. Com http os dados do cliente iriam abertos pela internet.")
    if partes.scheme != "https":
        raise EnderecoInvalido("O endereço precisa começar com https://.")
    if _e_ip(host):
        raise EnderecoInvalido("Use o endereço com nome (ex.: sistema.seuescritorio.com.br), não o número de IP.")
    if "." not in host or any(host == f.lstrip(".") or host.endswith(f) for f in _FINAIS_INTERNOS):
        raise EnderecoInvalido("Esse é um endereço interno, que só funciona dentro da sua rede. Precisa ser um endereço da internet.")
    if porta is not None and porta != 443 and porta < 1024:
        raise EnderecoInvalido("A porta desse endereço não é aceita. O comum é não ter porta nenhuma no endereço.")
    if host in _nossos_enderecos():
        raise EnderecoInvalido("Esse é o endereço da própria LawChat. Cole o endereço do seu sistema.")
    try:
        ascii_ = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise EnderecoInvalido("Esse endereço não é válido. Copie de novo, inteiro.") from None
    if not re.fullmatch(r"(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z][a-z0-9-]*[a-z0-9]", ascii_):
        raise EnderecoInvalido("Esse endereço não é válido. Copie de novo, inteiro.")
    caminho = _so_ascii(partes.path or "/")
    return urlunsplit(("https", ascii_ + (f":{porta}" if porta not in (None, 443) else ""), caminho, _so_ascii(partes.query), ""))


def _so_ascii(texto: str) -> str:
    """Acento no caminho ou na busca vira %XX; o que já está em %XX fica igual."""
    return "".join(c if c.isascii() else "".join(f"%{b:02X}" for b in c.encode("utf-8")) for c in texto)


def aviso_do_endereco(url: str) -> str | None:
    """Endereço válido que costuma dar errado: vira um aviso na tela, não impede."""
    if "/webhook-test/" in url:
        return ("Este é o endereço de teste do n8n: ele só recebe com a tela do n8n aberta e escutando. "
                "Para valer, use o de produção (o mesmo endereço com /webhook/ no lugar de /webhook-test/).")
    return None


def host_de(url: str) -> str:
    """Só o nome do servidor: é o que pode aparecer em log, em aviso e no histórico de alterações."""
    try:
        return urlsplit(url).hostname or "?"
    except ValueError:
        return "?"


# ---------------------------------------------------------------------------- cabeçalhos
def conferir_cabecalho(nome: str, valor: str) -> str | None:
    """None = pode; senão, a explicação."""
    if not _NOME_DE_CABECALHO.fullmatch(nome or ""):
        return f"O nome do cabeçalho “{nome}” não é válido: use letras, números e hífen, sem espaço nem acento."
    if nome.lower() in CABECALHOS_NOSSOS or nome.lower().startswith("proxy-"):
        return f"O cabeçalho {nome} é preenchido pela LawChat e não pode ser trocado."
    if not valor or not valor.isascii() or re.search(r"[\x00-\x1f\x7f]", valor):
        return f"O valor do cabeçalho {nome} não pode ficar vazio nem ter acento ou quebra de linha."
    return None


# ---------------------------------------------------------------------------- assinatura
def nova_chave() -> str:
    return "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()


def assinar(chave: str, id_evento: str, momento: int, corpo: bytes) -> str:
    segredo = base64.b64decode(chave.removeprefix("whsec_"))
    conta = hmac.new(segredo, f"{id_evento}.{momento}.".encode() + corpo, hashlib.sha256).digest()
    return "v1," + base64.b64encode(conta).decode()


def cabecalhos_de_assinatura(chaves: list[str], id_evento: str, corpo: bytes, momento: int | None = None) -> dict[str, str]:
    """Uma assinatura por chave (na troca de chave vão a nova e a antiga, separadas por espaço)."""
    momento = int(time.time()) if momento is None else momento
    saida = {"webhook-id": id_evento, "webhook-timestamp": str(momento)}
    if assinaturas := [assinar(c, id_evento, momento, corpo) for c in chaves if c]:
        saida["webhook-signature"] = " ".join(assinaturas)
    return saida


def montar_cabecalhos(webhook: dict[str, Any], segredos: dict[str, Any], id_evento: str, corpo: bytes) -> dict[str, str]:
    """Os cabeçalhos deste webhook: os que a pessoa pôs, a chave de acesso e a nossa assinatura.
    segredos (do Vault): {assinatura, assinatura_anterior, acesso, cabecalhos: {nome: valor}}."""
    valores = segredos.get("cabecalhos") or {}
    saida = {c["nome"]: valores[c["nome"]] for c in webhook.get("cabecalhos") or [] if valores.get(c["nome"])}
    acesso, publico = segredos.get("acesso") or "", webhook.get("acesso") or {}
    if acesso:
        if webhook["autenticacao"] == "bearer":
            saida["Authorization"] = f"Bearer {acesso}"
        elif webhook["autenticacao"] == "basic":
            saida["Authorization"] = "Basic " + base64.b64encode(f"{publico.get('usuario') or ''}:{acesso}".encode()).decode()
        elif webhook["autenticacao"] == "cabecalho" and publico.get("cabecalho"):
            saida[publico["cabecalho"]] = acesso
    ate = webhook.get("anterior_vale_ate")
    vale_a_antiga = isinstance(ate, datetime) and ate > datetime.now(timezone.utc)
    chaves = [segredos.get("assinatura") or "", (segredos.get("assinatura_anterior") or "") if vale_a_antiga else ""]
    return {**saida, **cabecalhos_de_assinatura(chaves, id_evento, corpo)}


# ---------------------------------------------------------------------------- conexão conferida
class _SoInternet(httpcore.AsyncNetworkBackend):
    """Resolve o nome, confere TODOS os IPs e conecta no que foi conferido (o certificado continua sendo o do nome)."""

    def __init__(self) -> None:
        self._direto = httpcore.AnyIOBackend()

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None,
                          socket_options: Any = None) -> httpcore.AsyncNetworkStream:
        local = teste_local_liberado() and host in ("127.0.0.1", "localhost")
        ips = await _resolver(host, port)
        if not local and not all(ip_publico(ip) for ip in ips):
            raise EnderecoInterno(host)
        falha: Exception | None = None
        for ip in ips[:4]:
            try:
                return await self._direto.connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                                      socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as erro:
                falha = erro
        raise falha or httpcore.ConnectError("sem endereço")

    async def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options: Any = None) -> Any:
        raise EnderecoInterno(path)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


async def _resolver(host: str, port: int) -> list[str]:
    achados = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    return list(dict.fromkeys(a[4][0] for a in achados))


@lru_cache(maxsize=1)
def _certificados() -> ssl.SSLContext:
    return httpcore.default_ssl_context()


# ---------------------------------------------------------------------------- envio
async def enviar(url: str, *, metodo: str, corpo: bytes, cabecalhos: dict[str, str]) -> Resultado:
    """Manda e conta o que aconteceu. Nunca levanta erro (só o cancelamento do próprio servidor passa)."""
    inicio = time.monotonic()
    ms = lambda: int((time.monotonic() - inicio) * 1000)     # noqa: E731
    try:
        url = validar_url(url)                               # a regra pode ter mudado depois do cadastro
    except EnderecoInvalido as erro:
        return Resultado("interno", erro=str(erro))
    pedido = {**cabecalhos, "Content-Type": "application/json", "User-Agent": AGENTE, "Accept": "*/*", "Connection": "close"}
    prazos = {"connect": CONECTAR_S, "write": RESPONDER_S, "read": RESPONDER_S, "pool": CONECTAR_S}
    try:
        async with asyncio.timeout(TETO_S):
            certificados = await asyncio.to_thread(_certificados)      # ler a lista do disco (1ª vez) não segura a IA
            async with httpcore.AsyncConnectionPool(ssl_context=certificados, max_connections=1, http2=False, retries=0,
                                                    network_backend=_SoInternet()) as conexao:
                async with conexao.stream(metodo, url, headers=[(k.encode("ascii"), v.encode("ascii")) for k, v in pedido.items()],
                                          content=corpo, extensions={"timeout": prazos}) as resposta:
                    status = resposta.status
                    recebidos = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in resposta.headers}
                    texto = await _comeco(resposta, recebidos.get("content-type", ""))
        return _da_resposta(status, recebidos, texto, ms(), metodo)
    except EnderecoInterno:
        return Resultado("interno", ms=ms(), erro="Esse endereço aponta para dentro de uma rede interna e não pode ser usado.")
    except (TimeoutError, httpcore.TimeoutException):
        return Resultado("tempo", ms=ms(), erro=f"O sistema demorou mais de {int(RESPONDER_S)} segundos para responder.")
    except socket.gaierror:
        return Resultado("dns", ms=ms(), erro="Não achamos esse endereço na internet. Confira se foi copiado inteiro.")
    except httpcore.ConnectError as erro:
        if _e_certificado(erro):
            return Resultado("certificado", ms=ms(), erro="O certificado de segurança (https) desse endereço está vencido ou com problema.")
        return Resultado("conexao", ms=ms(), erro="O sistema não aceitou a conexão: parece estar fora do ar.")
    except (httpcore.NetworkError, httpcore.ProtocolError, OSError):
        return Resultado("conexao", ms=ms(), erro="O sistema cortou a conexão antes de responder.")
    except Exception as erro:  # noqa: BLE001 - qualquer surpresa vira falha do envio, nunca do atendimento
        return Resultado("erro", ms=ms(), erro=f"Não deu para enviar ({type(erro).__name__}).")


async def _comeco(resposta: httpcore.Response, tipo: str) -> str:
    """Os primeiros bytes da resposta, sem HTML nem caracteres de controle."""
    pedacos, total = [], 0
    try:
        async with asyncio.timeout(LER_S):
            async for pedaco in resposta.aiter_stream():
                pedacos.append(pedaco)
                total += len(pedaco)
                if total >= LER_BYTES:
                    break
    except (TimeoutError, httpcore.NetworkError, httpcore.ProtocolError, httpcore.TimeoutException):
        pass                                                 # o status já chegou: é ele que diz se recebeu
    texto = b"".join(pedacos)[:LER_BYTES].decode("utf-8", "replace")
    if "html" in tipo.lower() or re.match(r"\s*<(?:!doctype|html)", texto, re.I):
        texto = re.sub(r"(?is)<(script|style)\b.*?(?:</\1>|$)", " ", texto)
        texto = re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]*>?", " ", texto)))
    texto = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", texto).strip()
    return texto[:GUARDAR_LETRAS] + ("…" if len(texto) > GUARDAR_LETRAS else "")


def _da_resposta(status: int, cabecalhos: dict[str, str], texto: str, ms: int, metodo: str) -> Resultado:
    # 409 = "já tenho este registro" (o 1º envio chegou e a resposta se perdeu): recebido, insistir não muda nada.
    if 200 <= status < 300 or status == 409:
        return Resultado("ok", status, ms, texto)
    if 300 <= status < 400:
        return Resultado("redireciona", status, ms, texto,
                         erro="Esse endereço manda para outro lugar (redirecionamento). Cole o endereço final.")
    return Resultado("desativado" if status == 410 else "http", status, ms, texto, erro=_explicar(status, metodo),
                     esperar_s=_retry_after(cabecalhos.get("retry-after")) if status in (429, 503) else None)


def _explicar(status: int, metodo: str) -> str:
    if status in (400, 422):
        return "O sistema recebeu, mas recusou os dados. A resposta dele costuma dizer o que falta."
    if status == 401:
        return "O sistema pediu uma chave de acesso, ou a que está cadastrada não vale."
    if status == 403:
        return "O sistema recusou o acesso. Confira a chave ou peça para liberarem o envio."
    if status == 404:
        return "O sistema respondeu que esse endereço não existe. Confira se foi copiado inteiro."
    if status == 405:
        return f"O sistema não aceita o método {metodo} nesse endereço. Troque o método em Requisição HTTP."
    if status == 408:
        return "O sistema demorou demais e desistiu."
    if status == 410:
        return "O sistema avisou que esse endereço foi desativado. Crie um novo lá e cole aqui."
    if status == 413:
        return "O sistema achou o pacote grande demais. Mande menos informações."
    if status == 415:
        return "O sistema não aceita o formato JSON nesse endereço."
    if status == 429:
        return "O sistema pediu para esperar: recebeu envios demais em pouco tempo."
    if status >= 500:
        return "O sistema deu erro do lado dele."
    return "O sistema recusou o envio."


def _e_certificado(erro: BaseException) -> bool:
    causa: BaseException | None = erro
    while causa is not None:
        if isinstance(causa, ssl.SSLError):
            return True
        causa = causa.__cause__ or causa.__context__
    return False


def _retry_after(valor: str | None, agora: datetime | None = None) -> int | None:
    """Retry-After em segundos ou em data. Limitado a um dia."""
    valor = (valor or "").strip()
    if not valor:
        return None
    if valor.isdigit():
        return min(int(valor), 86400)
    try:
        quando = parsedate_to_datetime(valor)
        quando = quando if quando.tzinfo else quando.replace(tzinfo=timezone.utc)
        return max(0, min(int((quando - (agora or datetime.now(timezone.utc))).total_seconds()), 86400))
    except (TypeError, ValueError, OverflowError):
        return None
