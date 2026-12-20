"""Placar da IA: as contas (dono, 20/12: "preciso ter clareza da minha operação"). Tudo sai da base em memória
(placar_base), em milissegundos, para qualquer período, visão e filtro. Nada aqui lê o banco.

O que cada número quer dizer:
  Leads novos        leads que ENTRARAM no período.
  Contratos          assinados no período, no dia da assinatura, de qualquer lead (o que entrou terça e assinou sexta
                     conta na sexta). `assinados_antes` = quantos são de lead que entrou antes do período.
  Desqualificados    tirados do perfil no período.
  Conversão          contratos ÷ leads.
  Saíram do SDR      dos leads, quantos passaram da qualificação e seguem avançando (sem os desqualificados).
  Gerados            contratos com link de assinatura no período; `taxa_assinatura` = desses, quantos já assinaram.
  Funil              cada lead em UMA etapa (onde está agora): as etapas somam o total de leads.
  Só a 1ª mensagem   leads novos que a IA respondeu e que não escreveram mais nada depois disso.
  Sem erro da IA     das conversas LIDAS na auditoria, quantas não tiveram erro grave ou médio confirmado.

Com base em (visão):
  tudo         tudo o que aconteceu no período: leads que chegaram e contratos e saídas de qualquer lead
  criados      só os leads que entraram no período, e o que aconteceu com ELES até agora
  atualizados  só os leads que mudaram de etapa, assinaram ou saíram no período, tenham entrado quando for
  conversou    só os leads com quem a IA conversou no período (o lead escreveu e a IA falou), tenham entrado quando for

Comparação com antes: períodos de até 7 dias comparam com os MESMOS dias da semana anterior, até a mesma hora (sábado
com sábado; o "hoje" das 10h com a semana passada até as 10h). Os maiores, com o período anterior do mesmo tamanho.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone
from typing import Any

BRASILIA = timezone(timedelta(hours=-3))
PERIODOS = {"hoje": "Hoje", "ontem": "Ontem", "3d": "3 dias", "7d": "7 dias", "30d": "30 dias", "total": "Total"}
VISOES = {"tudo": "Tudo do período", "criados": "Criados", "atualizados": "Atualizados", "conversou": "IA conversou"}
SEMANAS = 8
DIAS_SERIE = 14
MAX_DIAS_PERIODO = 400
_DIA = re.compile(r"(\d{4}-\d{2}-\d{2})(?:\.\.(\d{4}-\d{2}-\d{2}))?")

# Etapas do funil: cada lead está em uma só.
ETAPAS = [("sdr", "SDR"), ("closer", "Closer"), ("analise", "Análise da equipe"), ("contratos", "Contrato"),
          ("assinatura", "Assinatura"), ("assinado", "Assinado"), ("nao_assinou", "Não assinou"), ("desqualificado", "Desqualificado")]
SO_COM_ALGUEM = ("analise", "nao_assinou")          # etapas que só aparecem no funil quando têm lead


def pct(parte: float, todo: float) -> float | None:
    return round(100 * parte / todo, 1) if todo else None


# ------------------------------------------------------------------ períodos
def datas_do_periodo(periodo: str) -> tuple[date, date] | None:
    """Dia escolhido ("2026-12-18") ou intervalo ("2026-12-15..2026-12-18"); None se não for um dos dois."""
    m = _DIA.fullmatch(periodo or "")
    if not m:
        return None
    try:
        de, ate = date.fromisoformat(m[1]), date.fromisoformat(m[2] or m[1])
    except ValueError:
        return None
    return (de, ate) if de <= ate and (ate - de).days < MAX_DIAS_PERIODO and de.year >= 2024 else None


def periodo_valido(periodo: str) -> bool:
    return periodo in PERIODOS or datas_do_periodo(periodo) is not None


def nome_do_periodo(periodo: str) -> str:
    d = datas_do_periodo(periodo)
    if not d:
        return PERIODOS[periodo]
    de, ate = (x.strftime("%d/%m") for x in d)
    return de if de == ate else f"{de} a {ate}"


def limites(periodo: str, agora: datetime) -> tuple[datetime, datetime]:
    hoje = agora.astimezone(BRASILIA).replace(hour=0, minute=0, second=0, microsecond=0)
    d = datas_do_periodo(periodo)
    if d:
        de, ate = (datetime(x.year, x.month, x.day, tzinfo=BRASILIA) for x in d)
        return de, ate + timedelta(days=1)
    if periodo == "hoje":
        return hoje, hoje + timedelta(days=1)
    if periodo == "ontem":
        return hoje - timedelta(days=1), hoje
    if periodo == "total":
        return datetime(2024, 1, 1, tzinfo=BRASILIA), hoje + timedelta(days=1)
    return hoje - timedelta(days=int(periodo[:-1]) - 1), hoje + timedelta(days=1)


def comparar_com(periodo: str, agora: datetime) -> tuple[datetime, datetime, timedelta, str] | None:
    """(início, fim, quanto voltou, nome) do período de comparação; None no Total."""
    if periodo == "total":
        return None
    ini, fim = limites(periodo, agora)
    dias = round((fim - ini).total_seconds() / 86400)
    volta = timedelta(days=7 if dias <= 7 else dias)
    nome = ("7 dias anteriores" if dias == 7 else "mesmo dia da semana passada" if dias == 1
            else "mesmos dias da semana passada" if dias < 7 else f"{dias} dias anteriores")
    return ini - volta, min(fim, agora) - volta, volta, nome


def segunda(em: datetime) -> datetime:
    d = em.astimezone(BRASILIA).replace(hour=0, minute=0, second=0, microsecond=0)
    return d - timedelta(days=d.weekday())


def variacao(atual: float | None, anterior: float | None) -> float | None:
    if atual is None or not anterior:
        return None
    return round((atual - anterior) / anterior * 100)


# ------------------------------------------------------------------ leitura de um lead
def dentro(em: datetime | None, de: datetime, ate: datetime) -> bool:
    return em is not None and de <= em < ate


def falou(horarios: list[datetime], de: datetime, ate: datetime) -> bool:
    """Alguma fala entre `de` e `ate` (a lista vem em ordem)."""
    i = bisect_left(horarios, de)
    return i < len(horarios) and horarios[i] < ate


def respostas(a: dict[str, Any], ate: datetime | None = None) -> int:
    """Quantas vezes o lead voltou a escrever depois da 1ª fala da IA (até `ate`, quando vem)."""
    return len(a["resp_em"]) if ate is None else bisect_left(a["resp_em"], ate)


def atendido_pela_ia(r: Any, a: dict[str, Any] | None) -> bool:
    """Lead que a IA respondeu desde o começo. O importado do fluxo antigo fica fora: a conversa dele foi com o outro robô e
    pareceria que ele "só mandou a 1ª mensagem"."""
    return bool(a) and bool(a["ia_em"]) and not r["sistema_de"]


def etapa_agora(r: Any) -> str:
    """Onde o lead está: assinado ou desqualificado; senão a etapa mais adiante a que chegou."""
    if r["assinado_em"] is not None:
        return "assinado"
    if r["desq"]:
        return "desqualificado"
    if r["nao_assinou"]:
        return "nao_assinou"
    n = r["nivel"]
    if n >= 4:
        return "assinatura"
    if n == 3:
        return "contratos"
    if r["fase_atual"] == "analise":
        return "analise"
    return "closer" if n == 2 or r["analise"] else "sdr"


def passa(r: Any, produto: str | None, origem: str | None, sistema: str | None, atendimento: str | None) -> bool:
    """O lead passa nos filtros do Placar (mesmas regras de rotas_placar._filtro_produto, feitas em memória)."""
    if produto and r["produto"] != produto:
        return False
    if origem == "anuncio" and not r["anuncio"]:
        return False
    if origem == "sem_anuncio" and r["anuncio"]:
        return False
    if sistema and sistema != "todos":
        if sistema == "nativo" and r["sistema_de"]:
            return False
        if sistema != "nativo" and r["sistema_de"] != sistema:
            return False
    if atendimento == "ia_equipe" and not (r["equipe_entrou"] and not r["contrato_ia"]):
        return False
    if atendimento == "so_ia" and not (not r["equipe_entrou"] or r["contrato_ia"]):
        return False
    return True


# ------------------------------------------------------------------ índice da base (refeito a cada leitura)
class Indice:
    """A base arrumada para os filtros: leads do mais recente para o mais antigo (pelo último movimento), no geral e por
    escritório. Um período só percorre os leads que mexeram dentro dele, não os 45 mil."""

    def __init__(self, base: Any) -> None:
        self.versao = base.versao
        pares = []
        for r in list(base.leads.values()):
            a = base.analise.get(r["id"])
            datas = [x for x in (r["criado_em"], r["assinado_em"], r["em_n2"], r["em_n3"], r["em_n4"], r["desq_em"]) if x]
            if a:
                datas += a["ia_em"][-1:] + a["lead_em"][-1:]
            pares.append((-max(datas).timestamp(), r))
        pares.sort(key=lambda p: p[0])
        self.todos = ([p[0] for p in pares], [p[1] for p in pares])
        self.por_esc: dict[str, tuple[list[float], list[Any]]] = {}
        for chave, r in pares:
            k, linhas = self.por_esc.setdefault(r["esc"], ([], []))
            k.append(chave)
            linhas.append(r)
        self.custo_por_dia: dict[str, list[tuple[str, str, float, int]]] = {}
        for (esc, lead, dia), (usd, tok) in list(base.custo.items()):
            self.custo_por_dia.setdefault(dia, []).append((esc, lead, usd, tok))
        self.series: dict[Any, Any] = {}             # séries que não mudam com o período, por filtro

    def desde(self, inicio: datetime, escritorio: str | None) -> list[Any]:
        chaves, linhas = self.por_esc.get(escritorio, ([], [])) if escritorio else self.todos
        return linhas[: bisect_left(chaves, -inicio.timestamp() + 0.001)]


def indice(base: Any) -> Indice:
    atual = getattr(base, "_indice", None)
    if atual is None or atual.versao != base.versao:
        atual = Indice(base)
        base._indice = atual
    return atual


# ------------------------------------------------------------------ contagem
CONTAS = ("leads", "novos", "assinados", "assinados_antes", "desq", "gerados", "gerados_assinados", "avancaram",
          "parados_sdr", "foram_closer", "foram_contrato", "atendidos", "so_primeira", "ate_tres", "conversas",
          "atendidos_24h", "so_primeira_24h")


def zerado() -> dict[str, int]:
    return dict.fromkeys(CONTAS, 0)


def contar_lead(r: Any, a: dict[str, Any] | None, de: datetime, ate: datetime, visao: str,
                corte: datetime | None = None, agora: datetime | None = None) -> dict[str, int] | None:
    """O que este lead soma no período. None = não entra. `corte`: só vale o que aconteceu antes dele (é como o período
    anterior estava no mesmo ponto; sem isso, o grupo mais velho sempre ganha por ter tido mais tempo). `agora`: separa quem a
    IA respondeu há mais de 24 h (quem acabou de chegar ainda pode voltar e não vira alerta)."""
    def ate_corte(em: datetime | None) -> datetime | None:
        return em if em is not None and (corte is None or em < corte) else None
    n2, n3, n4 = ate_corte(r["em_n2"]), ate_corte(r["em_n3"]), ate_corte(r["em_n4"])
    assinou, saiu = ate_corte(r["assinado_em"]), ate_corte(r["desq_em"])
    novo = de <= r["criado_em"] < ate
    conversou = bool(a) and falou(a["ia_em"], de, ate)
    no_periodo = [dentro(x, de, ate) for x in (assinou, saiu, n4, n3, n2)]
    if visao == "criados":
        base = novo
    elif visao == "atualizados":
        base = any(no_periodo)
    elif visao == "conversou":
        base = conversou and falou(a["lead_em"], de, ate)
    else:
        base = novo
        if not (novo or conversou or any(no_periodo)):
            return None
    if visao != "tudo" and not base:
        return None
    # em "criados" vale o que aconteceu com o lead até agora; nas outras, o que aconteceu dentro do período
    c_assinou, c_saiu, c_gerou, c_contrato, c_closer = (
        [x is not None for x in (assinou, saiu, n4, n3, n2)] if visao == "criados" else no_periodo)
    c = {"leads": base, "novos": novo, "assinados": c_assinou, "assinados_antes": c_assinou and not novo, "desq": c_saiu,
         "gerados": c_gerou, "gerados_assinados": c_gerou and assinou is not None,
         "foram_closer": c_closer, "foram_contrato": c_contrato,
         "avancaram": base and n2 is not None and saiu is None and not r["nao_assinou"], "conversas": conversou,
         "parados_sdr": base and n2 is None and saiu is None and assinou is None}
    if novo and atendido_pela_ia(r, a) and (corte is None or a["ia_em"][0] < corte):
        n = respostas(a, corte)
        c.update(atendidos=True, so_primeira=n == 0, ate_tres=0 < n <= 2)
        if agora is not None and a["ia_em"][0] <= agora - timedelta(hours=24):
            c.update(atendidos_24h=True, so_primeira_24h=n == 0)
    return c


def somar(destino: dict[str, int], c: dict[str, int]) -> None:
    for k, v in c.items():
        if v:
            destino[k] += 1


# ------------------------------------------------------------------ auditoria (erros confirmados lendo as conversas)
def auditadas_no_periodo(base: Any, de: datetime, ate: datetime, aceitos: Any) -> dict[str, dict[str, Any]]:
    """Conversas lidas na auditoria em que a IA falou dentro do período E do trecho lido: {lead: registro}."""
    saida = {}
    for lead, registros in base.auditadas.items():
        a = base.analise.get(lead)
        if not a or not aceitos(lead):
            continue
        for reg in registros:
            if falou(a["ia_em"], max(de, reg["de"]), min(ate, reg["ate"])):
                saida[lead] = reg
    return saida


MOTIVOS_DE_PARADA = {
    "lead_sumiu_na_abertura": "Sumiu na abertura", "lead_sumiu_no_meio": "Sumiu no meio da qualificação",
    "lead_sumiu_na_proposta_ou_contrato": "Sumiu na proposta ou no contrato", "erro_da_ia": "Erro da IA",
    "equipe_assumiu": "A equipe assumiu", "desqualificado_certo": "Desqualificado certo",
    "desqualificado_errado": "Desqualificado errado", "aguardando_dia_combinado": "Pediu para falar outro dia",
    "ainda_em_andamento": "Ainda em conversa", "contrato_assinado": "Assinou", "nao_era_lead": "Não era lead",
}


def resumo_dos_erros(base: Any, de: datetime, ate: datetime, aceitos: Any) -> dict[str, Any]:
    lidas = auditadas_no_periodo(base, de, ate, aceitos)
    erros = [e for e in base.erros if de <= e["em"] < ate and aceitos(e["lead"])]
    causas: dict[str, dict[str, Any]] = {}
    for e in erros:
        c = causas.setdefault(e["causa"] or "Outro", {"causa": e["causa"] or "Outro", "erros": 0, "graves": 0, "perdeu": 0,
                                                       "abertos": 0, "leads": set()})
        c["erros"] += 1
        c["graves"] += e["gravidade"] == "grave"
        c["perdeu"] += e["perdeu_lead"]
        c["abertos"] += not e["resolvido"]
        c["leads"].add(e["lead"])
    # erro leve (quase ninguém notaria) aparece na lista, mas não derruba o "% sem erro" (régua do dono, 20/12)
    com_erro = {e["lead"] for e in erros if e["gravidade"] != "leve"}
    motivos: dict[str, int] = {}
    for reg in lidas.values():
        if reg["motivo"]:
            motivos[reg["motivo"]] = motivos.get(reg["motivo"], 0) + 1
    lidas_total = len(set(lidas) | {e["lead"] for e in erros})
    return {"lidas": lidas_total, "com_erro": len(com_erro), "erros": len(erros),
            "graves": sum(e["gravidade"] == "grave" for e in erros), "perdeu": len({e["lead"] for e in erros if e["perdeu_lead"]}),
            "sem_erro_pct": pct(lidas_total - len(com_erro), lidas_total),
            "causas": sorted(({**c, "leads": len(c["leads"])} for c in causas.values()), key=lambda c: -c["erros"]),
            "por_que_parou": [{"motivo": m, "nome": MOTIVOS_DE_PARADA.get(m, m), "n": n, "pct": pct(n, sum(motivos.values()))}
                              for m, n in sorted(motivos.items(), key=lambda x: -x[1])]}


# ------------------------------------------------------------------ com quem falar (alertas por escritório)
def alertas(escritorios: list[dict[str, Any]], antes: dict[str, dict[str, int]], contra: str | None) -> list[dict[str, Any]]:
    """Escritórios que pedem uma conversa, do mais urgente ao menos. Só entra com volume para a % querer dizer algo."""
    saida = []
    for e in escritorios:
        def avisar(tipo: str, peso: float, texto: str, abrir: str) -> None:
            saida.append({"id": e["id"], "nome": e["nome"], "tipo": tipo, "peso": round(peso, 1), "texto": texto, "abrir": abrir})
        esperando = e["gerados"] - e["gerados_assinados"]
        if e["gerados"] >= 3 and esperando >= 2 and (e["taxa_assinatura"] or 0) < 50:
            avisar("assinatura", 60 + 5 * esperando,
                   f"{e['gerados']} contratos gerados e {e['gerados_assinados']} "
                   f"{'assinado' if e['gerados_assinados'] == 1 else 'assinados'}: {esperando} sem assinatura.", "assinaturas")
        if e["atendidos_24h"] >= 10 and (p := pct(e["so_primeira_24h"], e["atendidos_24h"]) or 0) >= 45:
            avisar("primeira", 30 + p / 2 + e["so_primeira_24h"] / 5,
                   f"{e['so_primeira_24h']} de {e['atendidos_24h']} leads ({p:.0f}%) mandaram só a 1ª mensagem e não voltaram em 24 h.", "primeira")
        velho = (antes.get(e["id"]) or {}).get("novos", 0)
        if contra and velho >= 10 and e["novos"] <= velho * 0.5:
            avisar("queda", 40 + velho / 5, f"Leads novos caíram de {velho} para {e['novos']} ({contra}).", "escritorio")
        if e["novos"] >= 15 and not e["assinados"] and (s := pct(e["parados_sdr"], e["leads"]) or 0) >= 80:
            avisar("sdr", 25 + s / 5, f"{s:.0f}% dos leads seguem no SDR e nenhum contrato no período.", "escritorio")
    return sorted(saida, key=lambda a: -a["peso"])


# ------------------------------------------------------------------ séries que não dependem do período
def serie_de_dias(base: Any, linhas: list[Any], agora: datetime) -> list[dict[str, Any]]:
    """Os últimos 14 dias pela entrada do lead, todos medidos com a mesma régua: o que aconteceu nas PRIMEIRAS 24 H de
    cada lead. Assim um dia velho não parece melhor só por ter tido mais tempo. O dia que ainda não fechou as 24 h de
    todos os leads vem marcado (parcial)."""
    hoje = limites("hoje", agora)[0]
    ini = hoje - timedelta(days=DIAS_SERIE - 1)
    dias = [{"dia": (ini + timedelta(days=i)).date().isoformat(), "leads": 0, "assinados": 0, "gerados": 0, "avancou_24h": 0,
             "so_primeira": 0, "atendidos": 0} for i in range(DIAS_SERIE)]

    def pos(em: datetime | None) -> int | None:
        if em is None or em < ini:
            return None
        i = (em.astimezone(BRASILIA).date() - ini.date()).days
        return i if i < DIAS_SERIE else None
    for r in linhas:
        if (i := pos(r["criado_em"])) is not None:
            d, a = dias[i], base.analise.get(r["id"])
            d["leads"] += 1
            d["avancou_24h"] += r["em_n2"] is not None and r["em_n2"] < r["criado_em"] + timedelta(hours=24)
            if atendido_pela_ia(r, a):
                d["atendidos"] += 1
                d["so_primeira"] += respostas(a, r["criado_em"] + timedelta(hours=24)) == 0
        if (i := pos(r["assinado_em"])) is not None:
            dias[i]["assinados"] += 1
        if (i := pos(r["em_n4"])) is not None:
            dias[i]["gerados"] += 1
    for i, d in enumerate(dias):
        em = ini + timedelta(days=i)
        d.update(rotulo=em.strftime("%d/%m"), semana=("seg", "ter", "qua", "qui", "sex", "sáb", "dom")[em.weekday()],
                 avancou_24h_pct=pct(d["avancou_24h"], d["leads"]), so_primeira_pct=pct(d["so_primeira"], d["atendidos"]),
                 parcial=em + timedelta(days=2) > agora, fim_de_semana=em.weekday() >= 5)
    return dias
