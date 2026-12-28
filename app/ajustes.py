"""Ajustes da conta (conta Diamante): o que a LawChat muda no atendimento de um escritório sem mexer no
roteiro (sem tela, decisão do dono em 26/12: ele pede e a LawChat grava).

Fica em agentesia_agentes.config.ajustes e entra POR CIMA do roteiro na hora da resposta. O prompt da etapa e o rascunho
do produto não mudam: republicar o produto não apaga o ajuste, e tirar o ajuste volta ao original.

    {"midias": {"<marcador normalizado>": {"id_midia", "url", "tipo", "nome", "frase_depois"}},
     "falas":  [{"etapa": "closer", "de": "<fala do roteiro>", "para": "<fala do escritório>"}]}

`triagem_bpc` (27/12): a regra de qualificação do BPC do escritório (idade do idoso, renda por pessoa e laudo com CID); quem lê e
explica é app/cerebro/triagem_bpc.py. Ela muda as contas do motor; o roteiro do agente tem de dizer a mesma coisa.

O setor depois da assinatura já existia: config.contrato.id_equipe_assinado (app/acoes.py).
Fala cujo texto original não está mais no roteiro não faz nada (conferir depois de republicar o produto).
"""

from __future__ import annotations

from typing import Any

from app.cerebro.catalogo import _MARCADOR_COM_NOME, normalizar_marcador


def do_agente(config: Any) -> dict[str, Any]:
    """O bloco de ajustes, sempre com as duas partes no formato certo (config estranha = sem ajuste)."""
    bloco = config.get("ajustes") if isinstance(config, dict) else None
    bloco = bloco if isinstance(bloco, dict) else {}
    midias = bloco.get("midias") if isinstance(bloco.get("midias"), dict) else {}
    falas = bloco.get("falas") if isinstance(bloco.get("falas"), list) else []
    return {"midias": {k: v for k, v in midias.items() if isinstance(v, dict)},
            "falas": [f for f in falas if isinstance(f, dict) and f.get("de") and f.get("para")]}


def midias(config: Any, mapa: dict[str, Any] | None) -> dict[str, Any]:
    """O mapa marcador -> mídia do roteiro, com as trocas do escritório por cima."""
    trocas = {nome: m["url"] for nome, m in do_agente(config)["midias"].items() if m.get("url")}
    return {**(mapa or {}), **trocas}


def instrucao(config: Any, etapa: str | None, texto: str | None) -> str | None:
    """O roteiro da etapa com as falas do escritório e a frase que vai depois de cada mídia."""
    if not texto:
        return texto
    bloco = do_agente(config)
    for fala in bloco["falas"]:
        if fala.get("etapa") == etapa:
            texto = texto.replace(str(fala["de"]), str(fala["para"]))
    frases = {nome: str(m["frase_depois"]).strip() for nome, m in bloco["midias"].items()
              if str(m.get("frase_depois") or "").strip()}
    # Na Assinatura quem manda as mídias é o motor, junto do link do contrato: não há balão seguinte da IA.
    if not frases or etapa == "assinatura":
        return texto
    linhas = []
    for linha in texto.split("\n"):
        linhas.append(linha)
        for achado in _MARCADOR_COM_NOME.finditer(linha):
            if frase := frases.get(normalizar_marcador(achado.group(1).partition("|")[0])):
                linhas += ["", "Logo depois dessa mídia, em outro balão, diga exatamente:", f"**“{frase}”**"]
    return "\n".join(linhas)
