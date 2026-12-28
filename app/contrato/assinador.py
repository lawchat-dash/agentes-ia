"""Qual assinador o escritório usa: ZapSign ou TramitaSign. Um de cada vez, nunca os dois (dono, 22/12).

A escolha fica na linha 'tramitasign' de agentesia_integracoes (config.ativo). Sem essa linha, ou com ativo falso, vale a
ZapSign: nada muda para quem não usa o TramitaSign, mesmo sem a migração 036 aplicada.

Mensagens ao lead, lembretes, limite de versões, mídia pós-assinatura e resumo são do CONTRATO, não do assinador: moram na
linha 'zapsign' e valem para os dois. Do TramitaSign saem os modelos, o responsável e a chave.
"""

from __future__ import annotations

import json
import re
from typing import Any

NOMES = {"zapsign": "ZapSign", "tramitasign": "TramitaSign"}
_SO_DA_ZAPSIGN = ("modelos", "ambiente", "webhook_id", "webhook_em", "webhook_final", "modelos_na_conta", "testemunhas")
SQL_CONFIGS = "select tipo, config from agentesia_integracoes where id_escritorio = $1::uuid and tipo in ('zapsign', 'tramitasign')"


def _json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
        except ValueError:
            valor = {}
    return dict(valor or {}) if isinstance(valor, dict) else {}


def do_escritorio(configs: dict[str, Any]) -> str:
    """configs: {tipo: config}. O assinador que gera os contratos novos."""
    return "tramitasign" if _json(configs.get("tramitasign")).get("ativo") is True else "zapsign"


def unir(configs: dict[str, Any], provedor: str | None = None) -> dict[str, Any]:
    """A config do contrato como o motor lê (modelos do assinador em uso + mensagens, lembretes... do escritório)."""
    provedor = provedor or do_escritorio(configs)
    zapsign = _json(configs.get("zapsign"))
    if provedor != "tramitasign":
        return zapsign
    comum = {k: v for k, v in zapsign.items() if k not in _SO_DA_ZAPSIGN}
    return {**comum, **_json(configs.get("tramitasign")), "provedor": "tramitasign"}


async def config(pool: Any, id_escritorio: str) -> dict[str, Any]:
    return unir({r["tipo"]: r["config"] for r in await pool.fetch(SQL_CONFIGS, id_escritorio)})


def nome(config_ou_provedor: Any) -> str:
    provedor = config_ou_provedor if isinstance(config_ou_provedor, str) else (config_ou_provedor or {}).get("provedor")
    return NOMES.get(str(provedor or "zapsign"), "ZapSign")


def falar(texto: str, config_ou_provedor: Any) -> str:
    """Notas, avisos e linhas para a IA foram escritos com "ZapSign": no TramitaSign saem com o nome certo."""
    if nome(config_ou_provedor) != "TramitaSign":
        return texto
    texto = re.sub(r"\b([dn]?)a ZapSign", r"\1o TramitaSign", texto)
    texto = re.sub(r"\bNA ZAPSIGN", "NO TRAMITASIGN", texto).replace("ZAPSIGN", "TRAMITASIGN")      # título do aviso
    return re.sub(r"\bA ZapSign", "O TramitaSign", texto).replace("ZapSign", "TramitaSign")
