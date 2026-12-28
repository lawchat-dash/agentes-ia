"""Os eventos que podem disparar um webhook, com o nome que a pessoa lê na tela.

A lista nasce do catálogo dos Avisos no WhatsApp (app/gestao/rotas_avisos.CATALOGO): todo aviso que o sistema já manda
é um evento, com a mesma chave, e um aviso novo vira evento sozinho. A eles somam-se os EXTRAS: a mudança de departamento
(pedido do dono) e os momentos que hoje só aparecem no sino do painel ou nas notas.

Aqui não há banco: `dos_gatilhos` só traduz os gatilhos que o motor já calcula (app/automacoes.py) para eventos.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Iterable

MUDOU = "mudou_departamento"
ASSINADO = "contrato_assinado"
PAUSADA = "ia_pausada"

# Os que quase todo escritório vai querer: aparecem primeiro na tela.
PRINCIPAIS = (ASSINADO, MUDOU, "lead_qualificado", "lead_novo")

EXTRAS: tuple[dict[str, Any], ...] = (
    {"chave": MUDOU, "grupo": "funil", "icone": "arrow-left-right", "nome": "Mudou de departamento",
     "descricao": "A conversa passou de um departamento da IA para outro, com o de antes e o de agora (ex.: SDR para Closer).",
     "gatilhos": ()},
    {"chave": "followup_desistiu", "grupo": "funil", "icone": "message-circle-off", "nome": "Lead parou de responder",
     "descricao": "O último follow-up saiu sem resposta e a IA encerrou as tentativas.", "gatilhos": ("followup_desistiu",)},
    {"chave": "pediu_para_parar", "grupo": "lead", "icone": "bell-off", "nome": "Pediu para não receber mais mensagens",
     "descricao": "O lead pediu para parar e a IA saiu da conversa.", "gatilhos": ("pediu_para_parar",)},
    {"chave": "contrato_recusado", "grupo": "contrato", "icone": "file-minus", "nome": "Contrato recusado ou cancelado",
     "descricao": "O contrato foi recusado, cancelado ou venceu antes da assinatura.", "gatilhos": ("contrato_recusado",)},
    {"chave": PAUSADA, "grupo": "sistema", "icone": "circle-pause", "nome": "A IA parou na conversa",
     "descricao": "A IA saiu e a conversa espera a equipe: pedido do lead, análise, trava ou IA desligada no painel.",
     "gatilhos": ()},
)

# Nome neutro: o do aviso cita a ZapSign, e o escritório pode usar outro assinador.
_NOMES = {"contrato_falhou": "Contrato não foi gerado"}
_DESCRICOES = {
    "aguardando_assinatura": "O contrato foi gerado e o link de assinatura foi para o cliente. Sai de novo se um contrato "
                             "novo for gerado.",
    "contrato_falhou": "Os dados foram coletados, mas o contrato não saiu. Vai junto o motivo.",
    ASSINADO: "O cliente assinou. Sai uma vez só por atendimento, com o resumo do caso, tenha sido pela ZapSign, pela "
              "TramitaSign, conferido pela equipe ou pelo card na etapa de contrato.",
}

# No lugar dos gatilhos do aviso: cada versão do contrato tem um link novo, mesmo com o lead já na Assinatura; e o card
# que a equipe arrasta para Assinatura, sem contrato gerado, não tem link para mandar.
_GATILHOS_PROPRIOS = {"aguardando_assinatura": ("contrato_gerado",)}

# Um aviso repetido dentro desta janela não sai de novo para o mesmo lead (a regra dos Avisos no WhatsApp). Fora dela
# ficam os que são sempre fatos novos: cada mudança de departamento e cada contrato.
JANELA_H = 12
SEM_JANELA = frozenset({MUDOU, ASSINADO, "aguardando_assinatura", "contrato_recusado", "contrato_falhou"})


@lru_cache(maxsize=1)
def catalogo() -> tuple[dict[str, Any], ...]:
    """Todos os eventos, na ordem dos grupos da tela de avisos: {chave, grupo, icone, nome, descricao, gatilhos}."""
    from app.gestao.rotas_avisos import CATALOGO, GRUPOS     # importado aqui: este módulo também é usado pelo motor

    itens = [{"chave": a["chave"], "grupo": a["grupo"], "icone": a["icone"], "nome": _NOMES.get(a["chave"], a["nome"]),
              "descricao": _DESCRICOES.get(a["chave"], a["descricao"]),
              "gatilhos": _GATILHOS_PROPRIOS.get(a["chave"]) or tuple(a["chaves"])} for a in CATALOGO]
    itens += [dict(e) for e in EXTRAS if e["chave"] not in {i["chave"] for i in itens}]
    ordem = {codigo: n for n, (codigo, _) in enumerate(GRUPOS)}
    return tuple(sorted(itens, key=lambda i: ordem.get(i["grupo"], 99)))


@lru_cache(maxsize=1)
def por_chave() -> dict[str, dict[str, Any]]:
    return {e["chave"]: e for e in catalogo()}


def nome(chave: str) -> str:
    return por_chave().get(chave, {}).get("nome") or chave


def grupos_para_tela() -> list[dict[str, Any]]:
    from app.gestao.rotas_avisos import GRUPOS

    return [{"chave": codigo, "titulo": titulo,
             "eventos": [{k: e[k] for k in ("chave", "icone", "nome", "descricao")} for e in catalogo() if e["grupo"] == codigo]}
            for codigo, titulo in GRUPOS]


def conhecidos(chaves: Iterable[Any]) -> list[str]:
    """Só as chaves que existem, na ordem do catálogo (o que a tela manda nunca é gravado sem conferir)."""
    pedidas = {str(c) for c in chaves or ()}
    return [e["chave"] for e in catalogo() if e["chave"] in pedidas]


def dos_gatilhos(gatilhos: Iterable[str]) -> list[str]:
    """Os eventos que estes gatilhos do motor disparam, sem repetir e na ordem do catálogo."""
    vistos = set(gatilhos)
    return [e["chave"] for e in catalogo() if vistos.intersection(e["gatilhos"])]
