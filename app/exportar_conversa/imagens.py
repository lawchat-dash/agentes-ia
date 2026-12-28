"""Miniaturas das fotos, figurinhas e quadros de vídeo da conversa, e a logo do escritório.

Cada foto é baixada, reduzida e regravada: o PDF fica leve o bastante para ir pelo WhatsApp (até 16 MB) e a foto sai sem
os dados escondidos do celular (lugar e aparelho). Nada vai para disco nem para serviço de fora. Foto que não deu para
baixar, abrir ou que passou do limite fica com a indicação no lugar, e a tela diz quantas foram.
"""

from __future__ import annotations

import asyncio
import io
import ipaddress
import logging
import socket
import time
from typing import Any, Callable, Iterable
from urllib.parse import urljoin, urlsplit

import httpx

from app.exportar_conversa.conversa import Arquivo, Fala
from app.midia import url_permitida

log = logging.getLogger("agentesia.exportar")

LIMITE_ARQUIVO = 15 * 1024 * 1024
LIMITE_PIXELS = 80_000_000                       # JPEG: foto de celular tem até 50 milhões, e ele já abre menor
LIMITE_INTEIRA = 10_000_000                      # os outros formatos abrem inteiros na memória (4 bytes por ponto)
MAX_FOTOS = 300
TOTAL_BYTES = 13 * 1024 * 1024                   # sobra para o texto dentro dos 16 MB do WhatsApp
PRAZO_S = 90.0
AO_MESMO_TEMPO = 4                               # do download à miniatura, no app inteiro: cada uma ocupa memória
PERFIS = ((40, 1100, 78), (110, 850, 74), (MAX_FOTOS, 640, 68))      # até quantas fotos, maior lado, qualidade
APERTADO = (520, 60)                             # quando o total passa do limite
FIGURINHA = 240
LOGO = 480


class Vagas:
    """Quantas fotos ficam na memória ao mesmo tempo. Uma só para o app inteiro (Exportador)."""

    def __init__(self) -> None:
        self.foto, self.reduzir = asyncio.Semaphore(AO_MESMO_TEMPO), asyncio.Semaphore(2)


class SemImagem(Exception):
    """Não deu para pôr a foto; o motivo vai para o log, sem o endereço."""


async def _publico(host: str) -> bool:
    """O endereço é da internet? Fora: rede interna do servidor (o link da logo é digitado no painel)."""
    try:
        achados = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        return bool(achados) and all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in achados)
    except (OSError, ValueError):
        return False


async def baixar(url: str, http: httpx.AsyncClient, *, conferir: Callable[[str], Any] = _publico) -> bytes:
    """Os bytes do arquivo. Só https e só endereço público, também depois de cada redirecionamento."""
    for _ in range(4):
        if not url_permitida(url) or not await conferir(urlsplit(url).hostname or ""):
            raise SemImagem("endereco")
        try:
            async with http.stream("GET", url, follow_redirects=False, timeout=20) as resposta:
                if resposta.status_code in (301, 302, 303, 307, 308) and resposta.headers.get("location"):
                    url = urljoin(url, resposta.headers["location"])
                    continue
                if resposta.status_code != 200:
                    raise SemImagem(f"http_{resposta.status_code}")
                partes, total = [], 0
                async for pedaco in resposta.aiter_bytes():
                    total += len(pedaco)
                    if total > LIMITE_ARQUIVO:
                        raise SemImagem("grande")
                    partes.append(pedaco)
                return b"".join(partes)
        except httpx.HTTPError as erro:
            raise SemImagem(type(erro).__name__) from erro
    raise SemImagem("redirecionou_demais")


def reduzir(dados: bytes, lado: int, qualidade: int, *, transparente: bool = False) -> tuple[bytes, str, int, int]:
    """(imagem pronta, extensão, largura, altura). Foto vira JPEG; com transparência (figurinha e logo), PNG."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(dados)) as aberta:
            largura, altura = aberta.size
            if largura < 2 or altura < 2 or largura * altura > (LIMITE_PIXELS if aberta.format == "JPEG" else LIMITE_INTEIRA):
                raise SemImagem("tamanho")
            if getattr(aberta, "is_animated", False):
                aberta.seek(0)
            if max(largura, altura) > 2.2 * min(largura, altura):
                lado = int(lado * 1.7)                       # print comprido: continua dando para ler
            if aberta.format == "JPEG":
                aberta.draft("RGB", (lado, lado))            # já abre menor: foto grande não enche a memória
            imagem = ImageOps.exif_transpose(aberta)         # a foto deitada do celular fica em pé
            imagem.thumbnail((lado, lado), Image.Resampling.LANCZOS)
            tem_fundo = imagem.mode in ("RGBA", "LA", "PA") or "transparency" in imagem.info
            saida = io.BytesIO()
            if transparente and tem_fundo:
                imagem = imagem.convert("RGBA")
                imagem.info.clear()
                imagem.save(saida, "PNG", optimize=True)
                return saida.getvalue(), "png", *imagem.size
            if tem_fundo:
                imagem = imagem.convert("RGBA")
                fundo = Image.new("RGB", imagem.size, "white")
                fundo.paste(imagem, mask=imagem.getchannel("A"))
                imagem = fundo
            imagem = imagem.convert("RGB")
            imagem.info.clear()
            imagem.save(saida, "JPEG", quality=qualidade, optimize=True)
            return saida.getvalue(), "jpg", *imagem.size
    except SemImagem:
        raise
    except Exception as erro:  # noqa: BLE001 - arquivo quebrado, HEIC, formato que o Pillow não abre
        raise SemImagem(type(erro).__name__) from erro


def _perfil(quantas: int) -> tuple[int, int]:
    return next(((lado, q) for ate, lado, q in PERFIS if quantas <= ate), PERFIS[-1][1:])


async def preparar(falas: Iterable[Fala], http: httpx.AsyncClient, *, avisar: Callable[[int, int], None] | None = None,
                   conferir: Callable[[str], Any] = _publico, vagas: Vagas | None = None) -> tuple[dict[str, bytes], int]:
    """(imagens pelo nome dentro do PDF, quantas ficaram de fora). Preenche imagem, largura e altura de cada arquivo."""
    todos = [a for f in falas for a in f.arquivos if a.endereco]
    escolhidos = todos[:MAX_FOTOS]
    if not todos:
        return {}, 0
    lado, qualidade = _perfil(len(escolhidos))
    prontas: dict[str, bytes] = {}
    vagas = vagas or Vagas()
    feitas, motivos = 0, {}
    ate = time.monotonic() + PRAZO_S

    async def uma(n: int, arquivo: Arquivo) -> None:
        nonlocal feitas
        figurinha = arquivo.tipo == "figurinha"
        try:
            async with vagas.foto:                  # só baixa a próxima quando uma acabou: nada fica na fila com 15 MB
                if time.monotonic() > ate:
                    raise SemImagem("prazo")
                dados = await asyncio.wait_for(baixar(arquivo.endereco, http, conferir=conferir), 45)
                async with vagas.reduzir:
                    pronta, extensao, largura, altura = await asyncio.to_thread(
                        reduzir, dados, FIGURINHA if figurinha else lado, qualidade, transparente=figurinha)
                del dados
            nome = f"img/{n}.{extensao}"
            prontas[nome] = pronta
            arquivo.imagem, arquivo.largura, arquivo.altura = nome, largura, altura
        except (SemImagem, asyncio.TimeoutError) as erro:
            motivo = str(erro) or "prazo"
            motivos[motivo] = motivos.get(motivo, 0) + 1
        finally:
            feitas += 1
            if avisar:
                avisar(feitas, len(escolhidos))

    await asyncio.gather(*(uma(n, a) for n, a in enumerate(escolhidos, 1)))
    if sum(map(len, prontas.values())) > TOTAL_BYTES:
        await _apertar(escolhidos, prontas)
    if motivos:
        log.info("exportar: fotos que não entraram: %s", motivos)            # só o motivo, nunca o endereço
    return prontas, sum(1 for a in todos if not a.imagem and a.tipo in ("imagem", "figurinha"))


async def _apertar(arquivos: list[Arquivo], prontas: dict[str, bytes]) -> None:
    """O total passou do limite: reduz de novo as fotos e, se ainda assim não couber, tira as do fim."""
    lado, qualidade = APERTADO
    total = 0
    for arquivo in arquivos:
        if not arquivo.imagem:
            continue
        if arquivo.imagem.endswith(".jpg"):
            try:
                menor, _, arquivo.largura, arquivo.altura = await asyncio.to_thread(
                    reduzir, prontas[arquivo.imagem], lado, qualidade)
                prontas[arquivo.imagem] = menor
            except SemImagem:
                pass
        total += len(prontas[arquivo.imagem])
        if total > TOTAL_BYTES:
            total -= len(prontas.pop(arquivo.imagem))
            arquivo.imagem = ""


def _some_no_branco(png: bytes) -> bool:
    """Logo branca de fundo transparente, feita para fundo escuro: no papel não aparece."""
    from PIL import Image, ImageStat

    with Image.open(io.BytesIO(png)) as aberta:
        imagem = aberta.convert("RGBA")
    cheio = imagem.getchannel("A").point(lambda a: 255 if a > 100 else 0)
    medida = ImageStat.Stat(imagem.convert("L"), mask=cheio)
    return not medida.count[0] or medida.mean[0] > 217


async def logo(url: str, http: httpx.AsyncClient, *, conferir: Callable[[str], Any] = _publico) -> tuple[str, bytes, int, int] | None:
    """A logo do escritório para o cabeçalho, ou None (sem logo o PDF sai com o nome)."""
    if not url:
        return None
    try:
        dados = await asyncio.wait_for(baixar(url, http, conferir=conferir), 15)
        pronta, extensao, largura, altura = await asyncio.to_thread(reduzir, dados, LOGO, 88, transparente=True)
        if extensao == "png" and await asyncio.to_thread(_some_no_branco, pronta):
            raise SemImagem("clara demais para o papel")
        return f"img/logo.{extensao}", pronta, largura, altura
    except (SemImagem, asyncio.TimeoutError) as erro:
        log.info("exportar: a logo do escritório não entrou (%s)", erro or "prazo")
        return None
