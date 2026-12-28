"""Os tipos de relatório em PDF. Cada um diz como busca os números, escreve os textos por regra, confere e desenha; o resto
(fila, tela, envio) é igual para todos."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any, Awaitable, Callable

Avisar = Callable[[str, int, int], Awaitable[None]]


@dataclass(frozen=True)
class Tipo:
    codigo: str
    nome: str
    montar: Callable[[Any, dict[str, Any], Avisar], Awaitable[dict[str, Any]]]       # (pool, linha do relatório, avisar) -> dados
    vazio: Callable[[dict[str, Any]], str | None]                                    # motivo de não haver relatório
    analisar: Callable[[dict[str, Any]], dict[str, Any]]                             # textos por regra
    conferir: Callable[[dict[str, Any], Any], dict[str, list[str]]]                  # {"problemas", "avisos"}
    desenhar: Callable[[Any, str, dict[str, Any], dict[str, Any], bool], Awaitable[str]]     # (pool, conta, dados, análise, animar) -> HTML
    resumo: Callable[[dict[str, Any]], dict[str, Any]]                               # números do cartão da lista
    tela: Callable[[dict[str, Any]], dict[str, Any]]                                 # o que a revisão precisa além da análise


# ------------------------------------------------------------------ tráfego pago
async def _trafego_montar(pool: Any, r: dict[str, Any], avisar: Avisar) -> dict[str, Any]:
    from app.relatorio_pdf.trafego import coleta
    d = await coleta.montar(pool, str(r["id_escritorio"]), r["de"], r["ate"], avisar, com_imagens=True)
    if r.get("investimento"):
        d["investimento"] = float(r["investimento"])
    return d


def _trafego_vazio(d: dict[str, Any]) -> str | None:
    if d["total"]["leads"]:
        return None
    todos = d["todos"]["leads"]
    return ("Nenhum lead com anúncio identificado neste período." if todos else "Nenhum lead chegou neste período.") + " Escolha outro período."


def _trafego_analisar(d: dict[str, Any]) -> dict[str, Any]:
    from app.relatorio_pdf.trafego import regras
    return regras.analisar(d)


def _trafego_conferir(d: dict[str, Any], a: Any) -> dict[str, list[str]]:
    from app.relatorio_pdf.trafego import conferencia
    return conferencia.conferir(d, a)


async def _trafego_desenhar(pool: Any, id_escritorio: str, d: dict[str, Any], a: dict[str, Any], animar: bool) -> str:
    from app.relatorio_pdf.trafego import criativos, desenho
    return desenho.desenhar(d, a, await criativos.imagens(pool, id_escritorio, [i for c in d["criativos"] for i in c["ids"]]), animar)


def _trafego_resumo(d: dict[str, Any]) -> dict[str, Any]:
    t = d["total"]
    return {"leads": t["leads"], "qualificados": t["qualificados"], "contratos": t["contratos"], "conversao": t["conversao"], "criativos": len(d["criativos"])}


def _trafego_tela(d: dict[str, Any]) -> dict[str, Any]:
    from app.relatorio_pdf.trafego import conferencia
    from app.relatorio_pdf.trafego.calculo import SITUACOES, cartoes
    return {"limites": conferencia.LIMITES, "situacoes_retro": conferencia.SITUACOES_RETRO, "min_ajustes": conferencia.MIN_AJUSTES, "max_ajustes": conferencia.MAX_AJUSTES,
            "criativos": [{"chave": c["chave"], "nome": c["nome"], "leads": c["leads"], "conversaram": c["conversaram"], "qualificados": c["qualificados"], "contratos": c["contratos"],
                           "situacao": SITUACOES[c["situacao"]], "link": (c["links"] or [None])[0]} for grupo in cartoes(d["criativos"]) for c in grupo]}


TIPOS: dict[str, Tipo] = {
    "trafego": Tipo("trafego", "Relatório de tráfego pago", _trafego_montar, _trafego_vazio, _trafego_analisar, _trafego_conferir,
                    _trafego_desenhar, _trafego_resumo, _trafego_tela),
}


def nome_do_arquivo(tipo: str, escritorio: str, de: date, ate: date) -> str:
    """"Relatório de tráfego pago - Sousa & Costa - 19-12 a 25-12.pdf": o nome que o cliente vê no WhatsApp."""
    limpo = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", escritorio)).strip()[:60]
    return f"{TIPOS[tipo].nome} - {limpo} - {de:%d-%m} a {ate:%d-%m}.pdf"


def nome_ascii(nome: str) -> str:
    """O mesmo nome sem acento, para o cabeçalho HTTP."""
    return re.sub(r"[^\w. ()&-]", "", "".join(c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c)))
