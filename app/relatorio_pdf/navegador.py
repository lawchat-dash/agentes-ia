"""O navegador sem tela que imprime os relatórios em PDF e busca a imagem dos criativos.

É o Chromium do próprio Debian (pacote chromium-headless-shell, no Dockerfile.painel), chamado pela linha de comando: o
relatório é a mesma página HTML na prévia e no PDF, sem biblioteca Python a mais. Uma chamada por vez, com prazo, e com o
ambiente limpo (o processo não recebe as chaves do servidor). Sem o navegador, `disponivel()` é falso e quem chama cai no
plano B (imprimir pela prévia).

  html_para_pdf(html)   o PDF da página, sem rede nenhuma: fonte e imagens vão embutidas no HTML.
  ler_pagina(url)       o HTML depois do JavaScript, só de endereços da Meta (incorporação oficial do post).
"""

from __future__ import annotations

import asyncio
import glob
import logging
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("agentesia.relatorio_pdf")

PRAZO_PDF_S = 120
PRAZO_PAGINA_S = 90
MEMORIA_LIVRE_MIN = 500 * 1024 * 1024       # abaixo disso não abre o navegador: o atendimento vem antes do relatório
_META = ("instagram.com", "facebook.com", "facebook.net", "fbcdn.net", "cdninstagram.com", "fb.com")
_UM_POR_VEZ = asyncio.Semaphore(1)


class ErroNavegador(Exception):
    """Mensagem pronta para a tela."""


def caminho() -> str | None:
    """AGENTESIA_CHROMIUM, o do Debian ou, no computador de quem desenvolve, o do Playwright ou o Chrome instalado."""
    if fixo := os.environ.get("AGENTESIA_CHROMIUM", "").strip():
        return fixo if Path(fixo).exists() else None
    for nome in ("chromium-headless-shell", "chrome-headless-shell", "chromium", "google-chrome"):
        if achado := shutil.which(nome):
            return achado
    if os.name == "nt":
        locais = sorted(glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright", "chromium_headless_shell-*", "*", "chrome-headless-shell.exe")))
        locais += [p for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
                   if (p := os.path.join(os.environ.get(base, ""), "Google", "Chrome", "Application", "chrome.exe")) and Path(p).exists()][:1] if not locais else []
        return locais[-1] if locais else None
    return None


def disponivel() -> bool:
    return caminho() is not None


def _memoria_livre() -> int | None:
    from app.gestao.rotas_status import _memoria_sistema
    m = _memoria_sistema()
    return m[2] - m[1] if m else None


def _ambiente(casa: str) -> dict[str, str]:
    manter = ("PATH", "LANG", "TZ", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "WINDIR", "PROGRAMFILES", "COMSPEC")
    return {k: v for k, v in os.environ.items() if k.upper() in manter} | {"HOME": casa}


async def _rodar(argumentos: list[str], casa: str, prazo: float, folga_memoria: bool = True) -> bytes:
    exe = caminho()
    if not exe:
        raise ErroNavegador("O navegador que gera o PDF não está instalado neste servidor.")
    livre = _memoria_livre() if folga_memoria else None
    if livre is not None and livre < MEMORIA_LIVRE_MIN and os.name != "nt":
        raise ErroNavegador("O servidor está com pouca memória livre agora. Tente de novo em alguns minutos.")
    comuns = ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "--mute-audio", "--lang=pt-BR",
              "--hide-scrollbars", "--disable-extensions", "--disable-background-networking"]
    if "headless-shell" not in Path(exe).name:
        comuns.insert(0, "--headless=new")
    processo = await asyncio.create_subprocess_exec(exe, *comuns, *argumentos, cwd=casa, env=_ambiente(casa), stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        saida, erro = await asyncio.wait_for(processo.communicate(), prazo)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        processo.kill()
        await processo.wait()
        raise
    if processo.returncode:
        log.warning("navegador saiu com %s: %s", processo.returncode, erro.decode("utf-8", "replace")[-400:])
        raise ErroNavegador("O navegador do PDF falhou. Tente de novo.")
    return saida


async def html_para_pdf(html: str) -> bytes:
    """A página inteira em PDF (o tamanho vem do @page). Sem acesso à rede."""
    async with _UM_POR_VEZ:
        with tempfile.TemporaryDirectory(prefix="relatorio-", ignore_cleanup_errors=True) as pasta:
            entrada, destino = Path(pasta) / "relatorio.html", Path(pasta) / "relatorio.pdf"
            entrada.write_text(html, encoding="utf-8")
            try:
                await _rodar(["--host-resolver-rules=MAP * ~NOTFOUND", "--no-pdf-header-footer", "--virtual-time-budget=4000",
                              f"--print-to-pdf={destino}", entrada.as_uri()], pasta, PRAZO_PDF_S)
            except asyncio.TimeoutError as erro:
                raise ErroNavegador("O PDF demorou demais para ficar pronto. Tente de novo.") from erro
            if not destino.exists() or destino.stat().st_size < 1000:
                raise ErroNavegador("O navegador não gerou o PDF. Tente de novo.")
            return destino.read_bytes()


async def html_pronto(html: str) -> str:
    """O HTML depois do ajuste de página (script do visual): serve para conferir se algum texto passou do rodapé."""
    async with _UM_POR_VEZ:
        with tempfile.TemporaryDirectory(prefix="relatorio-", ignore_cleanup_errors=True) as pasta:
            entrada = Path(pasta) / "relatorio.html"
            entrada.write_text(html, encoding="utf-8")
            try:
                saida = await _rodar(["--host-resolver-rules=MAP * ~NOTFOUND", "--virtual-time-budget=4000", "--window-size=900,1200", "--dump-dom", entrada.as_uri()],
                                     pasta, PRAZO_PDF_S)
            except asyncio.TimeoutError as erro:
                raise ErroNavegador("A conferência da página demorou demais.") from erro
            return saida.decode("utf-8", "replace")


def da_meta(url: str) -> bool:
    try:
        partes = urlsplit(url)
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    return partes.scheme == "https" and any(host == d or host.endswith("." + d) for d in _META)


async def ler_pagina(url: str) -> str:
    """HTML da página depois do JavaScript. Só abre endereço da Meta, e o navegador só alcança os servidores dela."""
    if not da_meta(url):
        raise ErroNavegador("Endereço fora da Meta.")
    regras = "MAP * ~NOTFOUND , " + " , ".join(f"EXCLUDE *.{d} , EXCLUDE {d}" for d in _META)
    async with _UM_POR_VEZ:
        with tempfile.TemporaryDirectory(prefix="criativo-", ignore_cleanup_errors=True) as pasta:
            try:
                saida = await _rodar([f"--host-resolver-rules={regras}", "--window-size=500,1000", "--virtual-time-budget=12000", "--dump-dom", url], pasta, PRAZO_PAGINA_S)
            except asyncio.TimeoutError as erro:
                raise ErroNavegador("A página do anúncio não abriu a tempo.") from erro
            return saida.decode("utf-8", "replace")
