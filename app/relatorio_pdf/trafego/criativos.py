"""Relatório de tráfego: a imagem (e o formato) de cada criativo, a partir do link que chega com o lead.

Usa a incorporação oficial do post, a mesma página que qualquer site abre para mostrar um post do Instagram ou do Facebook:
não precisa de login nem da conta do cliente. O que é achado fica guardado em agentesia_criativos por anúncio, porque o post
pode sair do ar depois. Post apagado ou privado não tem imagem: o relatório mostra o cartão sem ela.
"""

from __future__ import annotations

import asyncio
import base64
import html
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, quote, urlsplit

import httpx

from app.relatorio_pdf import navegador

log = logging.getLogger("agentesia.relatorio_pdf")

MAX_POR_RELATORIO = 14              # os que mais trouxeram lead; o resto a coleta de hora em hora busca
MAX_TENTATIVAS = 4
PRAZO_TOTAL_S = 210                 # por relatório: os outros da fila esperam este
MAX_IMAGEM = 8 * 1024 * 1024
LARGURA = 640
_CDN = (".fbcdn.net", ".cdninstagram.com")
_INSTAGRAM = re.compile(r"^https://(?:www\.)?instagram\.com/(?:[^/?#]+/)?(?:p|reel|tv)/([\w-]+)")


class ErroCriativo(Exception):
    """Motivo curto de não haver imagem."""


@dataclass
class Achado:
    imagem: str                     # endereço da imagem no servidor da Meta (vence em horas)
    formato: str                    # video | imagem | carrossel
    duracao_s: float | None = None
    video: str | None = None        # endereço do vídeo: só a análise no computador usa, para ver a abertura


def _solto(texto: str) -> str:
    """Endereço que vem dentro de JSON dentro de HTML: as barras e os caracteres escapados voltam ao normal."""
    return html.unescape(re.sub(r"\\+", "", re.sub(r"\\+u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), texto)))


def ler_instagram(pagina: str) -> Achado | None:
    figura = re.search(r"<img[^>]*EmbeddedMediaImage[^>]*>", pagina)
    endereco = re.search(r'\bsrc="(https:[^"]+)"', figura.group(0)) if figura else None
    if not endereco:
        return None
    tipo = re.search(r'data-media-type="(\w+)"', pagina)
    video = re.search(r'video_url\\*":\\*"(https:.+?)\\*"', pagina)
    dura = re.search(r'video_duration\\*":\s*([\d.]+)', pagina)
    return Achado(html.unescape(endereco.group(1)), {"GraphVideo": "video", "GraphSidecar": "carrossel"}.get(tipo.group(1) if tipo else "", "imagem"),
                  round(float(dura.group(1)), 1) if dura else None, _solto(video.group(1)) if video else None)


def ler_facebook(pagina: str) -> list[Achado]:
    """As imagens da página, na ordem (a foto do perfil vem junto: quem baixa fica com a maior)."""
    video = re.search(r'"(?:hd|sd)_src"\s*:\s*"(https:.+?)"', pagina)
    dura = re.search(r'playbackdurationtimestamp="([\d.]+)"', pagina)
    formato = "video" if "<video" in pagina else "imagem"
    enderecos = [html.unescape(x) for x in re.findall(r'<img[^>]+\bsrc="(https:[^"]+)"', pagina)]
    return [Achado(x, formato, round(float(dura.group(1)), 1) if dura else None, _solto(video.group(1)) if video else None)
            for x in dict.fromkeys(enderecos) if _do_cdn(x)][:4]


def _do_cdn(url: str) -> bool:
    partes = urlsplit(url)
    return partes.scheme == "https" and any((partes.hostname or "").endswith(d) for d in _CDN)


async def _post(http: httpx.AsyncClient, link: str) -> str:
    """fb.me vira o endereço do post. O aviso de login leva o endereço dentro dele."""
    for _ in range(4):
        if not navegador.da_meta(link) and (urlsplit(link).hostname or "") != "fb.me":
            raise ErroCriativo("link fora da Meta")
        if (urlsplit(link).hostname or "") != "fb.me":
            break
        r = await http.get(link, follow_redirects=False)
        if not (destino := r.headers.get("location")):
            raise ErroCriativo("o link do anúncio não abre mais")
        link = destino
    if "/login" in urlsplit(link).path and (proximo := parse_qs(urlsplit(link).query).get("next")):
        link = proximo[0]
    if not navegador.da_meta(link):
        raise ErroCriativo("link fora da Meta")
    return link


async def baixar(http: httpx.AsyncClient, url: str, limite: int = MAX_IMAGEM) -> tuple[bytes, str]:
    if not _do_cdn(url):
        raise ErroCriativo("imagem fora do servidor da Meta")
    async with http.stream("GET", url) as r:
        if r.status_code != 200:
            raise ErroCriativo(f"a imagem respondeu {r.status_code}")
        dados = bytearray()
        async for parte in r.aiter_bytes():
            dados += parte
            if len(dados) > limite:
                raise ErroCriativo("arquivo grande demais")
        return bytes(dados), r.headers.get("content-type", "").split(";")[0].strip()


async def reduzir(imagem: bytes, mime: str) -> tuple[bytes, str]:
    """JPEG com até 640 px de largura (o PDF vai por WhatsApp). Sem ffmpeg, segue a original."""
    from app.midia.conversao import ErroConversao, _rodar, tem_ffmpeg
    if not tem_ffmpeg():
        return imagem, mime
    try:
        return await _rodar(imagem, ".img", ".jpg", ["-frames:v", "1", "-vf", f"scale='min({LARGURA},iw)':-2", "-q:v", "4"]), "image/jpeg"
    except ErroConversao:
        return imagem, mime


async def buscar(link: str, http: httpx.AsyncClient) -> tuple[bytes, str, Achado]:
    """A imagem de um link. ErroCriativo quando o post não existe mais, é privado ou não abriu."""
    post = await _post(http, link)
    if m := _INSTAGRAM.match(post):
        achado = ler_instagram(await navegador.ler_pagina(f"https://www.instagram.com/p/{m.group(1)}/embed/"))
        opcoes = [achado] if achado else []
    else:
        opcoes = ler_facebook(await navegador.ler_pagina(f"https://www.facebook.com/plugins/post.php?href={quote(post, safe='')}&width=500"))
    melhor: tuple[bytes, str, Achado] | None = None
    for a in opcoes:
        try:
            dados, mime = await baixar(http, a.imagem)
        except (ErroCriativo, httpx.HTTPError):
            continue
        if mime.startswith("image/") and len(dados) >= 6_000 and (melhor is None or len(dados) > len(melhor[0])):
            melhor = (dados, mime, a)
    if melhor is None:
        raise ErroCriativo("o post saiu do ar ou não é público")
    imagem, mime = await reduzir(melhor[0], melhor[1])
    return imagem, mime, melhor[2]


def cliente_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"accept-language": "pt-BR,pt;q=0.9"})


# ------------------------------------------------------------------ o que fica guardado
async def guardados(con: Any, id_escritorio: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Por anúncio: formato, duração, leitura e se tem imagem (sem os bytes)."""
    linhas = await con.fetch("""select id_anuncio, formato, duracao_s, leitura, imagem is not null as tem_imagem, tentativas, erro, tentado_em
                                  from agentesia_criativos where id_escritorio = $1::uuid and id_anuncio = any($2::text[])""", id_escritorio, ids)
    saida = {}
    for r in linhas:
        d = dict(r)
        d["leitura"] = json.loads(d["leitura"]) if isinstance(d["leitura"], str) else d["leitura"]
        d["duracao_s"] = float(d["duracao_s"]) if d["duracao_s"] is not None else None
        saida[d.pop("id_anuncio")] = d
    return saida


def proporcao(jpeg: bytes) -> float | None:
    """Altura ÷ largura de um JPEG (vídeo em pé: 1,78; quadrado: 1). None se não der para ler."""
    i = 2
    while jpeg[:2] == b"\xff\xd8" and i + 9 < len(jpeg) and jpeg[i] == 0xFF:
        marca, tamanho = jpeg[i + 1], int.from_bytes(jpeg[i + 2:i + 4], "big")
        if 0xC0 <= marca <= 0xCF and marca not in (0xC4, 0xC8, 0xCC):
            alto, largo = int.from_bytes(jpeg[i + 5:i + 7], "big"), int.from_bytes(jpeg[i + 7:i + 9], "big")
            return round(alto / largo, 3) if largo else None
        i += 2 + tamanho
    return None


async def impressao(imagem: bytes) -> str | None:
    """Impressão digital da imagem (64 bits: cada ponto mais claro ou mais escuro que o vizinho). O mesmo vídeo em dois
    anúncios dá a mesma impressão, mesmo com o arquivo comprimido de outro jeito."""
    from app.midia.conversao import ErroConversao, _rodar, tem_ffmpeg
    if not tem_ffmpeg():
        return None
    try:
        p = await _rodar(imagem, ".img", ".raw", ["-frames:v", "1", "-vf", "scale=9:8:flags=area,format=gray", "-f", "rawvideo"])
    except ErroConversao:
        return None
    return f"{sum((p[y * 9 + x] > p[y * 9 + x + 1]) << (y * 8 + x) for y in range(8) for x in range(8)):016x}" if len(p) == 72 else None


def _parecidas(por_anuncio: dict[str, str], maximo: int = 5) -> dict[str, str]:
    """Junta as impressões que diferem em poucos pontos (de 64): fica a primeira de cada família."""
    familias: list[str] = []
    saida = {}
    for i, h in sorted(por_anuncio.items()):
        igual = next((f for f in familias if (int(f, 16) ^ int(h, 16)).bit_count() <= maximo), None)
        if igual is None:
            familias.append(h)
        saida[i] = igual or h
    return saida


async def impressoes(con: Any, id_escritorio: str, ids: list[str]) -> dict[str, str]:
    linhas = await con.fetch("""select id_anuncio, impressao from agentesia_criativos
                                 where id_escritorio = $1::uuid and id_anuncio = any($2::text[]) and impressao is not null""", id_escritorio, ids)
    return _parecidas({r["id_anuncio"]: r["impressao"] for r in linhas})


def para_desenho(imagem: bytes, mime: str | None, formato: str | None, duracao_s: float | None) -> dict[str, Any]:
    return {"uri": f"data:{mime or 'image/jpeg'};base64,{base64.b64encode(imagem).decode()}", "proporcao": proporcao(imagem),
            "formato": formato, "duracao_s": float(duracao_s) if duracao_s else None}


async def imagens(con: Any, id_escritorio: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    """id do anúncio -> o que o desenho usa: imagem embutida, proporção, formato e duração."""
    linhas = await con.fetch("""select id_anuncio, mime, imagem, formato, duracao_s from agentesia_criativos
                                 where id_escritorio = $1::uuid and id_anuncio = any($2::text[]) and imagem is not null""", id_escritorio, ids)
    return {r["id_anuncio"]: para_desenho(r["imagem"], r["mime"], r["formato"], r["duracao_s"]) for r in linhas}


async def guardar(con: Any, id_escritorio: str, id_anuncio: str, link: str, *, imagem: bytes | None = None, mime: str | None = None,
                  formato: str | None = None, duracao_s: float | None = None, erro: str | None = None, conta: bool = True) -> None:
    """Uma imagem já guardada nunca é apagada por uma tentativa que falhou. `conta`: falso na falha passageira, que não gasta tentativa."""
    digital = await impressao(imagem) if imagem else None
    await con.execute("""insert into agentesia_criativos (id_escritorio, id_anuncio, link, imagem, mime, formato, duracao_s, erro, tentativas, tentado_em, impressao)
                         values ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $10, now(), $9)
                         on conflict (id_escritorio, id_anuncio) do update set
                           link = excluded.link, imagem = coalesce(excluded.imagem, agentesia_criativos.imagem),
                           impressao = coalesce(excluded.impressao, agentesia_criativos.impressao),
                           mime = coalesce(excluded.mime, agentesia_criativos.mime), formato = coalesce(excluded.formato, agentesia_criativos.formato),
                           duracao_s = coalesce(excluded.duracao_s, agentesia_criativos.duracao_s), erro = excluded.erro,
                           tentativas = agentesia_criativos.tentativas + excluded.tentativas, tentado_em = now()""",
                      id_escritorio, id_anuncio, link, imagem, mime, formato, duracao_s, erro, digital, int(conta))


async def coletar(con: Any, id_escritorio: str, id_anuncio: str, links: list[str], http: httpx.AsyncClient) -> bool:
    """Tenta os links do anúncio até um dar imagem e guarda o resultado (o erro também)."""
    erro, passageiro = "anúncio sem link", False
    for link in links[:3]:
        try:
            imagem, mime, a = await buscar(link, http)
        except ErroCriativo as e:
            erro = str(e)
        except navegador.ErroNavegador as e:         # sem memória, tempo esgotado: o anúncio não tem culpa
            erro, passageiro = str(e), True
        except (httpx.HTTPError, ValueError) as e:
            erro, passageiro = f"não abriu ({type(e).__name__})", isinstance(e, httpx.TransportError)
        else:
            await guardar(con, id_escritorio, id_anuncio, link, imagem=imagem, mime=mime, formato=a.formato, duracao_s=a.duracao_s)
            return True
    await guardar(con, id_escritorio, id_anuncio, links[0] if links else "", erro=erro[:200], conta=not passageiro)
    return False


async def completar(con: Any, id_escritorio: str, criativos: list[dict[str, Any]], avisar: Callable[[str, int, int], Awaitable[None]] | None = None,
                    maximo: int = MAX_POR_RELATORIO, insistir: bool = False) -> int:
    """Busca a imagem dos criativos que ainda não têm nenhuma, dos que mais trouxeram lead para os que menos trouxeram."""
    if not navegador.disponivel():
        return 0
    ordem = sorted(criativos, key=lambda c: (-c["contratos"], -c["leads"]))[:maximo]
    tem = await guardados(con, id_escritorio, [i for c in ordem for i in c["ids"]])
    faltam = [c for c in ordem if not any((tem.get(i) or {}).get("tem_imagem") for i in c["ids"])]
    novas, fim = 0, time.monotonic() + PRAZO_TOTAL_S
    async with cliente_http() as http:
        for n, c in enumerate(faltam):
            if time.monotonic() > fim:                   # o resto a coleta de hora em hora busca; o relatório não espera
                break
            if avisar:
                await avisar("Buscando a imagem dos criativos", n + 1, len(faltam))
            for i in c["ids"][:3]:                       # o mesmo criativo roda em vários anúncios: basta um
                if i.startswith("texto:") or time.monotonic() > fim:
                    continue
                if not insistir and (tem.get(i) or {}).get("tentativas", 0) >= MAX_TENTATIVAS:
                    continue
                if await coletar(con, id_escritorio, i, c["links_por_id"].get(i) or c["links"], http):
                    novas += 1
                    break
                await asyncio.sleep(0.5)
    return novas
