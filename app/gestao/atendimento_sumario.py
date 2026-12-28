"""Relatório de atendimento: o sumário executivo, o quadro do CRM e a situação das conversas lidas.

As faixas e as contas são as da auditoria antiga da LawChat, que o dono mandou seguir (28/12):
  Receita projetada    contratos assinados no período x ticket do produto (o do escritório ou, sem ele, o do catálogo).
  Notas (0 a 10)       leads que conversaram leads que conversaram / leads que chegaram
                       resposta da equipe    mensagens à equipe respondidas em até 1 hora de expediente
                       atendimento da IA     conversas lidas sem ponto de atenção da IA
                       qualidade dos leads   taxa de qualificação (30% vale 7,0)
  Termômetro           conversão em contratos, conversão dos qualificados e taxa de qualificação, cada uma na sua faixa.
Nota sem base suficiente não aparece: é melhor faltar um pilar do que inventar um número.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from app.gestao import atendimento_calculo as calculo
from app.gestao.atendimento_dados import Conversa, DadosDaConta, nome_para_ver
from app.gestao.atendimento_pontos import ETAPA, MOTIVOS

COLUNAS = ("sdr", "closer", "analise", "contratos", "assinatura", "assinado", "nao_assinou", "desqualificado")
SEMPRE = ("sdr", "closer", "contratos", "assinatura", "assinado", "desqualificado")          # as outras só quando têm gente
CARTOES = 4
MOTIVOS_NA_LISTA = 3
APROVEITAMENTO = (0.4, 0.6)
CRITICO, SAUDAVEL = 4, 7
MIN_ESPERAS, MIN_LIDAS, MIN_LEADS = 5, 10, 5
FAIXAS = ("Ótimo", "Bom", "Pode melhorar", "Ruim")
_LIMITES = {"conversao": (8, 5, 2), "dos_qualificados": (40, 20, 10), "qualificacao": (30, 20, 10)}
_NO_CONTRATO = ("contratos", "assinatura")


# ------------------------------------------------------------------ o que precisa das conversas (roda ao fechar)
def quadro(d: DadosDaConta, ini: datetime, fim: datetime) -> list[dict[str, Any]]:
    """Os leads que chegaram no período, na etapa em que cada um está agora, com os últimos nomes de cada coluna."""
    por_etapa: dict[str, list[Conversa]] = {}
    for c in d.conversas:
        if ini <= c.linha["criado_em"] < fim:
            por_etapa.setdefault(c.etapa, []).append(c)
    saida = []
    for etapa in (*COLUNAS, *sorted(set(por_etapa) - set(COLUNAS))):
        gente = sorted(por_etapa.get(etapa, []), key=lambda c: c.linha["criado_em"], reverse=True)
        if gente or etapa in SEMPRE:
            saida.append({"etapa": etapa, "nome": ETAPA.get(etapa, etapa), "n": len(gente), "cartoes": [
                {"nome": nome_para_ver(c.nome), "chegou": calculo.quando(c.linha["criado_em"])} for c in gente[:CARTOES]]})
    return saida


def receita(d: DadosDaConta, ini: datetime, fim: datetime) -> dict[str, Any] | None:
    """Contratos do período x ticket de cada produto. Sem ticket cadastrado não há receita a mostrar."""
    tickets = d.config.get("tickets") or {}
    assinados = Counter(c.produto for c in d.conversas if c.assinou and ini <= c.assinou < fim)
    abertos = Counter(c.produto for c in d.conversas if c.etapa in _NO_CONTRATO and not c.assinou and ini <= c.linha["criado_em"] < fim)
    com_ticket = sum(n for p, n in assinados.items() if tickets.get(p))
    a_assinar = sum(n for p, n in abertos.items() if tickets.get(p))
    if not com_ticket and not a_assinar:
        return None
    return {"contratos": assinados.total(), "com_ticket": com_ticket, "valor": round(sum(n * tickets.get(p, 0) for p, n in assinados.items())),
            "abertos": a_assinar, "valor_aberto": round(sum(n * tickets.get(p, 0) for p, n in abertos.items())),
            "tickets": sorted({round(tickets[p]) for p in {**assinados, **abertos} if tickets.get(p)})}


def situacao(leituras: dict[str, Any], por_id: dict[str, Conversa]) -> list[dict[str, Any]]:
    """Onde está cada conversa lida: fechamento, andamento, sem avanço ou perda."""
    linhas: dict[tuple[str, str], list[str]] = {}
    for lead, l in leituras.items():
        if (c := por_id.get(lead)) is not None:
            linhas.setdefault(_onde_esta(c, l), []).append(lead)
    na_proposta = sorted((k for k in linhas if k[0].startswith("Na proposta: ")), key=lambda k: -len(linhas[k]))
    for k in na_proposta[MOTIVOS_NA_LISTA:] if len(na_proposta) > MOTIVOS_NA_LISTA + 1 else []:          # a lista inteira está no quadro dos motivos
        linhas.setdefault(("Na proposta: outros motivos", "andamento"), []).extend(linhas.pop(k))
    ordem = ("fechamento", "andamento", "parado", "perda")
    return [{"nome": nome, "tipo": tipo, "leads": leads} for (nome, tipo), leads in sorted(linhas.items(), key=lambda x: (ordem.index(x[0][1]), x[0][0].startswith("Na proposta"), "outros motivos" in x[0][0], -len(x[1])))]


def _onde_esta(c: Conversa, lida: dict[str, Any]) -> tuple[str, str]:
    if c.assinou:
        return "Contrato assinado", "fechamento"
    if c.etapa in _NO_CONTRATO:
        return "No contrato, falta assinar", "andamento"
    if c.etapa == "desqualificado":
        return "Fora dos requisitos do benefício", "perda"
    if c.etapa == "nao_assinou":
        return "Decidiu não assinar", "perda"
    if c.etapa == "analise":
        return "Em análise da equipe", "andamento"
    if c.etapa == "closer":
        return (f"Na proposta: {MOTIVOS[m][:1].lower()}{MOTIVOS[m][1:]}" if (m := lida.get("motivo")) in MOTIVOS else "Na proposta, conversando"), "andamento"
    return "Respondeu e parou na qualificação", "parado"


# ------------------------------------------------------------------ o que sai dos números (roda ao desenhar, com as edições)
def faixa(metrica: str, v: float) -> str:
    return next((nome for nome, corte in zip(FAIXAS, _LIMITES[metrica]) if v >= corte), FAIXAS[-1])


def termometro(n: dict[str, Any]) -> dict[str, Any] | None:
    if n["leads"] < MIN_LEADS:
        return None
    metricas = [("conversao", "Conversão em contratos", n["contratos"], n["leads"], "leads")]
    if n["qualificados"]:
        metricas.append(("dos_qualificados", "Conversão dos qualificados", n["contratos"], n["qualificados"], "qualificados"))
    metricas.append(("qualificacao", "Taxa de qualificação", n["qualificados"], n["leads"], "leads"))
    itens = [{"nome": nome, "valor": min(100.0, a / b * 100), "de": a, "base": b, "quem": quem, "faixa": faixa(k, a / b * 100)} for k, nome, a, b, quem in metricas]
    conta = Counter(i["faixa"] for i in itens)
    return {"itens": itens, "geral": max(conta, key=lambda f: (conta[f], FAIXAS.index(f)))}          # no empate vale a pior


def pilares(dados: dict[str, Any]) -> list[dict[str, Any]]:
    n, e = dados["numeros"], dados["numeros"]["equipe"]
    lidas = set(dados.get("leituras") or {})
    saida = []
    if e["esperas"] >= MIN_ESPERAS and e["ate_1h_pct"] is not None:
        saida.append(("Resposta da equipe", e["ate_1h_pct"] / 10, f"{e['ate_1h']} de {e['esperas']} mensagens respondidas em até 1 hora."))
    conversaram = next((x["n"] for x in n["funil"] if x["nome"] == "Conversaram"), None)
    if n["leads"] >= MIN_LEADS and conversaram is not None:
        saida.append(("Leads que conversaram", conversaram / n["leads"] * 10, f"{conversaram} de {n['leads']} leads passaram da primeira mensagem."))
    if len(lidas) >= MIN_LIDAS:
        limpas = len(lidas - {p["lead"] for p in dados["pontos"] if p["lado"] == "ia"})          # conta também o detalhe pequeno, que não vira caso no PDF
        saida.append(("Atendimento da IA", limpas / len(lidas) * 10, f"{limpas} de {len(lidas)} conversas lidas sem ponto de atenção."))
    if n["leads"] >= MIN_LEADS:
        saida.append(("Qualidade dos leads", n["qualificados"] / n["leads"] * 100 / 4.3, f"{n['qualificados']} de {n['leads']} leads se qualificaram."))
    return [{"nome": nome, "nota": round(min(10.0, nota), 1), "base": base} for nome, nota, base in saida]
