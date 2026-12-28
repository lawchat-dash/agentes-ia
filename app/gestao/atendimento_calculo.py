"""Relatório de atendimento: as contas. Nada aqui lê o banco nem chama IA; tudo sai do que atendimento_dados leu.

O que cada número quer dizer (vale para a tela e para o PDF):
  Leads, contratos, qualificados   os mesmos do Placar da IA no período (placar_calculo).
  Espera                           o lead escreveu e ficou aguardando. Termina quando a IA ou a equipe responde. "Ok", "obrigado"
                                   e figurinha de despedida não abrem espera.
  De quem era a vez                da equipe quando ela foi a última a falar ou quando a IA chamou a equipe e saiu; senão, da IA.
  Tempo útil                       segunda a sexta, das 8h às 18h, sem feriado nacional (24 e 31/12, só até meio-dia). Lead que
                                   escreveu no sábado à noite não conta como demora da equipe.
"Sem contato da equipe" quer dizer que não aparece na conversa: ligação e encontro no escritório não ficam registrados aqui.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from statistics import median
from typing import Any, Iterable

from app.gestao import placar_calculo as calc
from app.gestao.atendimento_dados import FORA_DA_CONTA, Conversa, DadosDaConta, Mensagem

BRASILIA = calc.BRASILIA
ABRE, FECHA, MEIO_DIA = 8, 18, 12
DEMORA_MIN = 120                 # tempo útil a partir do qual a resposta conta como demora
RAPIDA_MIN = 60
PARADO = timedelta(hours=24)     # contrato ou proposta sem movimento há um dia
SEMANA = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


# ------------------------------------------------------------------ calendário
@lru_cache(maxsize=16)
def feriados(ano: int) -> frozenset[date]:
    """Feriados nacionais (com carnaval, sexta-feira santa e Corpus Christi, em que escritório não abre)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mes, dia = divmod(h + m - 7 * n + 114, 31)
    pascoa = date(ano, mes, dia + 1)
    fixos = {date(ano, *x) for x in ((1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))}
    return frozenset(fixos | {pascoa + timedelta(days=x) for x in (-48, -47, -2, 60)})


_NOME_DA_DATA = {(12, 24): "véspera de Natal", (12, 25): "Natal", (12, 31): "véspera de Ano Novo", (1, 1): "Ano Novo", (4, 21): "Tiradentes",
                 (5, 1): "Dia do Trabalho", (9, 7): "Independência", (10, 12): "Nossa Senhora Aparecida", (11, 2): "Finados",
                 (11, 15): "Proclamação da República", (11, 20): "Consciência Negra"}


def datas_festivas(de: date, ate: date) -> list[dict[str, str]]:
    """Feriados e vésperas do período, com o nome: explicam uma semana mais devagar."""
    saida = []
    for i in range((ate - de).days + 1):
        dia = de + timedelta(days=i)
        nome = _NOME_DA_DATA.get((dia.month, dia.day))
        if nome is None and dia in feriados(dia.year):
            nome = {0: "Carnaval", 1: "Carnaval", 3: "Corpus Christi", 4: "Sexta-feira Santa"}.get(dia.weekday(), "feriado")
        if nome:
            saida.append({"dia": f"{dia:%d/%m}", "nome": nome})
    return saida


def expediente(dia: date) -> tuple[int, int] | None:
    if dia.weekday() >= 5 or dia in feriados(dia.year):
        return None
    return (ABRE, MEIO_DIA) if (dia.month, dia.day) in ((12, 24), (12, 31)) else (ABRE, FECHA)


def no_expediente(em: datetime) -> bool:
    em = em.astimezone(BRASILIA)
    horas = expediente(em.date())
    return horas is not None and horas[0] <= em.hour < horas[1]


def minutos_uteis(de: datetime, ate: datetime) -> int:
    de, ate = de.astimezone(BRASILIA), ate.astimezone(BRASILIA)
    total, dia = 0.0, de.date()
    while dia <= ate.date():
        if horas := expediente(dia):
            ini = max(de, datetime.combine(dia, time(horas[0]), BRASILIA))
            fim = min(ate, datetime.combine(dia, time(horas[1]) if horas[1] < 24 else time.max, BRASILIA))
            total += max(0.0, (fim - ini).total_seconds())
        dia += timedelta(days=1)
    return round(total / 60)


def duracao(minutos: float | None) -> str:
    """45 min, 3 h, 1 h 20, 2 dias úteis (10 h de expediente por dia)."""
    if minutos is None:
        return ""
    m = round(minutos)
    if m < 60:
        return f"{m} min"
    if m < 10 * 60:
        h, r = divmod(m, 60)
        return f"{h} h {r:02d}" if r and h < 4 else f"{round(m / 60)} h"
    dias = m / 600
    return "1 dia útil" if dias < 1.5 else f"{round(dias)} dias úteis"


def prazo(minutos: float) -> str:
    """O tempo útil dito inteiro: "3 h de expediente", "2 dias úteis"."""
    d = duracao(minutos)
    return d if "útil" in d or "úteis" in d else f"{d} de expediente"


def horas(v: float) -> str:
    """2,7 h vira "2 h 40"; de meia em meia hora ou mais, arredonda para dez minutos."""
    h, m = divmod(round(v * 6) * 10, 60)
    return f"{h} h {m}" if h and m and h < 10 else f"{m} min" if not h else f"{h} h"


def quando(em: datetime) -> str:
    em = em.astimezone(BRASILIA)
    return f"{em:%d/%m} às {em.hour}h{em:%M}" if em.minute else f"{em:%d/%m} às {em.hour}h"


# ------------------------------------------------------------------ texto
def simples(texto: str) -> str:
    sem = unicodedata.normalize("NFKD", (texto or "").lower())
    return re.sub(r"[^a-z0-9?]+", " ", "".join(c for c in sem if not unicodedata.combining(c))).strip()


_PALAVRA_DE_FIM = (r"(?:ok\w*|ta|bom|boa|bem|certo|certinho|combinado|blz|beleza|muito|muita|obrigad\w*|obg|brigad\w+|amem|gratidao|valeu|vlw|de|"
                   r"nada|igualmente|noite|tarde|dia|deus|abencoe|te|lhe|a|o|voce|vc|vcs|voces|senhora?|doutora?|dra?|por|e|entendi|perfeito|"
                   r"show|joia|tambem|tbm|tchau|ate|mais|logo|amanha|abraco|um|uma|otim[oa]|feliz|natal|fico|no|aguardo|aguardando|boas|festas|"
                   r"ano|novo|vou|aguardar|tudo|sim|que|pra|para|sua|familia|seu|viu|entao)")
_SO_FIM = re.compile(rf"^{_PALAVRA_DE_FIM}(?: {_PALAVRA_DE_FIM}){{0,14}}$")
# Aviso do próprio WhatsApp (reação que a API não entrega) e link solto não são pergunta de ninguém.
_NAO_E_FALA = re.compile(r"^\s*(?:\*Atenção:\*.*|https?://\S+)\s*$", re.S)


# "Não preciso mais, obrigada" encerra; "não quero perder o prazo" não: depois da recusa só vem palavra de despedida.
_RECUSA = re.compile(rf"\bnao (?:preciso|quero|vou querer|tenho (?:mais )?interesse)(?: (?:mais|nao|nisso|disso|nesse|{_PALAVRA_DE_FIM[3:-1]})){{0,8}}$")


def pede_resposta(msgs: Iterable[Mensagem]) -> bool:
    """O que o lead escreveu espera resposta? Só despedida, agradecimento, "ok", recusa clara ou figurinha não espera."""
    msgs = list(msgs)
    if msgs and _RECUSA.search(simples(msgs[-1].texto)) and "?" not in msgs[-1].texto:
        return False
    for m in msgs:
        if m.tipo == "figurinha" or _NAO_E_FALA.match(m.texto):
            continue
        t = simples(m.texto)
        if m.tipo != "texto" and not t:
            return True                                  # áudio ou foto sem leitura: não dá para saber, então conta
        if t and ("?" in t or not _SO_FIM.match(t)):
            return True
    return False


def recorte(texto: str, maximo: int = 180) -> str:
    """Trecho curto para citar, cortado em palavra."""
    t = " ".join((texto or "").split())
    if len(t) <= maximo:
        return t
    return t[:maximo].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


# ------------------------------------------------------------------ esperas
@dataclass
class Espera:
    conversa: Conversa
    msgs: list[Mensagem]             # o que o lead escreveu enquanto esperava
    vez: str                         # equipe ou ia
    respondeu: Mensagem | None
    uteis: int                       # tempo útil até a resposta (ou até agora)

    @property
    def em(self) -> datetime:
        return self.msgs[0].em


def esperas(c: Conversa, de: datetime, ate: datetime, agora: datetime) -> list[Espera]:
    """Cada vez que o lead ficou aguardando dentro do período. A resposta pode ter vindo depois dele.

    A espera começa na primeira mensagem do período que pede resposta: o "ok" de sexta não envelhece a pergunta de terça, e quem já
    esperava da semana anterior e escreveu de novo conta a partir da mensagem nova."""
    saida: list[Espera] = []
    grupo: list[Mensagem] = []
    ultimo: Mensagem | None = None                       # última fala da IA ou da equipe
    chamados = [x["em"] for x in c.chamados if x["pausa"]]

    def fechar(resposta: Mensagem | None) -> None:
        if not grupo or not pede_resposta(grupo):
            return
        inicio = next((i for i, m in enumerate(grupo) if m.em >= de and pede_resposta([m])), None)
        if inicio is None or grupo[inicio].em >= ate:
            return
        fim = resposta.em if resposta else agora
        chamou = any((ultimo.em if ultimo else de) <= x <= fim for x in chamados)
        da_equipe = (ultimo is not None and ultimo.autor == "equipe") or chamou or (resposta is not None and resposta.autor == "equipe") \
            or (resposta is None and c.motivo in ("desativada_pela_equipe", "humano_assumiu"))
        saida.append(Espera(c, grupo[inicio:], "equipe" if da_equipe else "ia", resposta, minutos_uteis(grupo[inicio].em, fim)))

    for m in c.msgs:
        if m.autor == "lead":
            grupo.append(m)
        elif m.autor in ("ia", "equipe") and not m.falhou:
            fechar(m)
            grupo, ultimo = [], m
    fechar(None)
    return saida


def fora_da_conta(c: Conversa) -> bool:
    return bool(c.marcas & FORA_DA_CONTA)


def depois_de(c: Conversa, em: datetime, autor: str) -> Mensagem | None:
    return next((m for m in c.msgs if m.autor == autor and m.em > em), None)


def ultima(c: Conversa, *autores: str) -> Mensagem | None:
    return next((m for m in reversed(c.msgs) if m.autor in autores), None)


# ------------------------------------------------------------------ números
def _dia(em: datetime) -> date:
    return em.astimezone(BRASILIA).date()


def compara(base: Any, id_escritorio: str, inicio_antes: datetime) -> bool:
    """Só compara com o período anterior se a conta já atendia aqui antes dele: na semana da migração daria "dobrou"."""
    primeiros = [a["ia_em"][0] for i, a in base.analise.items()
                 if a["ia_em"] and (r := base.leads.get(i)) is not None and r["esc"] == id_escritorio and not r["sistema_de"]]
    return len(primeiros) >= 20 and min(primeiros) <= inicio_antes


def numeros(d: DadosDaConta, de: date, ate: date, agora: datetime) -> dict[str, Any]:
    from app.gestao.rotas_placar import calcular_da_base
    periodo = f"{de.isoformat()}..{ate.isoformat()}"
    ini, fim = calc.limites(periodo, agora)
    placar = calcular_da_base(d.base, periodo, d.id, agora)
    k = placar["kpis"]
    contra = calc.comparar_com(periodo, agora)
    antes = placar["anterior"] if contra and compara(d.base, d.id, contra[0]) else None
    da_conta = [r for r in d.base.leads.values() if r["esc"] == d.id]
    novos = [r for r in da_conta if ini <= r["criado_em"] < fim]
    assinados = [r for r in da_conta if calc.dentro(r["assinado_em"], ini, fim)]
    por_id = {c.id: c for c in d.conversas}

    dias = []
    for i in range((ate - de).days + 1):
        dia = de + timedelta(days=i)
        dias.append({"dia": dia.isoformat(), "rotulo": f"{dia:%d/%m}", "semana": SEMANA[dia.weekday()],
                     "leads": sum(_dia(r["criado_em"]) == dia for r in novos), "contratos": sum(_dia(r["assinado_em"]) == dia for r in assinados)})

    fora = [r for r in novos if not no_expediente(r["criado_em"])]
    primeira, respondidos = [], set()
    for r in novos:
        c = por_id.get(r["id"])
        lead = next((m for m in c.msgs if m.autor == "lead"), None) if c else None
        ia = next((m for m in c.msgs if m.autor == "ia" and lead and m.em >= lead.em), None) if c else None
        if lead and ia:
            primeira.append((ia.em - lead.em).total_seconds())
            respondidos.add(r["id"])
    ate_assinar = [(r["assinado_em"] - r["criado_em"]).total_seconds() / 3600 for r in assinados if r["assinado_em"] > r["criado_em"]]

    todas = [e for c in d.conversas if not fora_da_conta(c) for e in esperas(c, ini, fim, agora)]
    da_equipe = [e for e in todas if e.vez == "equipe" and not (e.respondeu and e.respondeu.autor == "ia")]
    # O tempo da equipe só olha quem escreveu com o escritório aberto: mensagem da noite respondida cedo daria "0 minuto".
    no_horario = [e for e in da_equipe if no_expediente(e.em)]
    respondidas = [e for e in no_horario if e.respondeu]
    abertas = [e for e in da_equipe if e.respondeu is None and e.conversa.etapa != "desqualificado"]
    com_equipe = [c for c in d.conversas if any(m.autor == "equipe" and ini <= m.em < fim for m in c.msgs)]
    ajudou = [r for r in assinados if (c := por_id.get(r["id"])) and any(m.autor == "equipe" and m.em < r["assinado_em"] for m in c.msgs)]

    lembrados = {c.id: min(x for x in c.lembretes if ini <= x < fim) for c in d.conversas if any(ini <= x < fim for x in c.lembretes)}
    voltaram = [i for i, em in lembrados.items() if any(m.autor == "lead" and m.em > em for m in por_id[i].msgs)]
    return {
        "leads": k["novos"], "contratos": k["assinados"], "contratos_de_antes": k["assinados_antes"], "conversao": k["conversao"],
        "qualificados": k["avancaram"], "qualificados_pct": k["eficiencia"], "desqualificados": k["desqualificados"],
        "gerados": k["gerados"], "gerados_assinados": k["gerados_assinados"], "conversas": k["conversas"],
        "so_primeira": k["so_primeira"], "so_primeira_pct": k["so_primeira_pct"], "atendidos": k["atendidos"],
        "dias": dias, "funil": _funil(d, ini, fim),
        "antes": {x: antes[x] for x in ("leads", "assinados", "conversao", "eficiencia")} if antes else None,
        "comparado_com": contra[3] if antes and contra else None,
        "fora_do_horario": {"leads": len(fora), "pct": calc.pct(len(fora), len(novos)), "atendidos": sum(r["id"] in respondidos for r in fora),
                            "contratos": sum(not no_expediente(r["criado_em"]) for r in assinados)},
        "primeira_resposta_s": round(median(primeira)) if primeira else None,
        "horas_ate_assinar": round(median(ate_assinar), 1) if ate_assinar else None,
        "lembretes": {"enviados": sum(sum(ini <= x < fim for x in c.lembretes) for c in d.conversas), "leads": len(lembrados),
                      "voltaram": len(voltaram), "assinaram": sum(por_id[i].linha["assinado_em"] is not None
                                                                  and por_id[i].linha["assinado_em"] > lembrados[i] for i in voltaram)},
        "equipe": {"conversas": len(com_equipe), "mensagens": sum(m.autor == "equipe" and ini <= m.em < fim for c in com_equipe for m in c.msgs),
                   "esperas": len(no_horario), "respondidas": len(respondidas),
                   "mediana_min": round(median([e.uteis for e in respondidas])) if respondidas else None,
                   "ate_1h": sum(e.uteis <= RAPIDA_MIN for e in respondidas), "ate_1h_pct": calc.pct(sum(e.uteis <= RAPIDA_MIN for e in respondidas), len(no_horario)),
                   "sem_resposta": len({e.conversa.id for e in abertas}), "contratos_com_equipe": len(ajudou)},
        "auditadas": k["lidas"], "sem_erro_pct": k["sem_erro_pct"],
    }


def _funil(d: DadosDaConta, ini: datetime, fim: datetime) -> list[dict[str, Any]]:
    """Os leads que chegaram no período e até onde cada um foi até agora."""
    novos = [r for r in d.base.leads.values() if r["esc"] == d.id and ini <= r["criado_em"] < fim]
    analise = d.base.analise
    conversaram = [r for r in novos if (a := analise.get(r["id"])) and a["resp_em"] or r["em_n2"] or r["assinado_em"]]
    perfil = lambda r: r["em_n2"] is not None and r["desq_em"] is None and not r["nao_assinou"]                    # noqa: E731 — a régua do Placar
    passos = [("Chegaram", len(novos)), ("Conversaram", len(conversaram)),
              ("Com perfil", sum(perfil(r) or r["assinado_em"] is not None for r in novos)),
              ("Receberam contrato", sum(perfil(r) and r["em_n4"] is not None or r["assinado_em"] is not None for r in novos)),
              ("Assinaram", sum(r["assinado_em"] is not None for r in novos))]
    return [{"nome": n, "n": v, "pct": calc.pct(v, len(novos))} for n, v in passos]


# ------------------------------------------------------------------ o que funcionou (medido)
def bons_medidos(n: dict[str, Any]) -> list[dict[str, Any]]:
    """Só entra o que o número sustenta. Quantos contratos tiveram a mão da equipe é conta interna: o cliente vê "equipe + IA"."""
    saida, do = [], "da semana" if len(n["dias"]) == 7 else "do período"
    s, f, l, e = n["primeira_resposta_s"], n["fora_do_horario"], n["lembretes"], n["equipe"]
    if s is not None and s <= 120:
        tempo = f"{s} segundos" if s < 90 else "2 minutos"
        saida.append({"titulo": f"Primeira resposta em {tempo}", "texto": f"Metade dos leads que chegaram foi respondida em até {tempo}, "
                      "a qualquer hora do dia."})
    if f["atendidos"] >= 5 and (f["pct"] or 0) >= 20:
        saida.append({"titulo": f"{f['atendidos']} leads atendidos fora do horário comercial",
                      "texto": f"{inteiro(f['pct'])}% dos leads chegaram com o escritório fechado. " + (f"{f['contratos']} dos contratos {do} vieram de quem chamou à noite, no fim "
                               "de semana ou em feriado." if f["contratos"] > 1 else "Ninguém ficou esperando o escritório abrir." if f["atendidos"] == f["leads"] else "")})
    if l["voltaram"] >= 3:
        saida.append({"titulo": f"{l['voltaram']} leads voltaram depois de um lembrete",
                      "texto": f"A IA chamou de novo {l['leads']} leads que tinham parado." + (
                          f" {l['assinaram']} já {'assinou' if l['assinaram'] == 1 else 'assinaram'} contrato." if l["assinaram"] else "")})
    if n["horas_ate_assinar"] is not None and n["contratos"] >= 3 and n["horas_ate_assinar"] <= 48:
        h = n["horas_ate_assinar"]
        saida.append({"titulo": "Do primeiro oi à assinatura em pouco tempo",
                      "texto": f"Metade dos contratos foi assinada em até {horas(h)} depois da primeira mensagem."})
    if e["esperas"] >= 10 and (e["ate_1h_pct"] or 0) >= 60:
        saida.append({"titulo": f"Equipe rápida: {inteiro(e['ate_1h_pct'])}% respondidas em até 1 hora",
                      "texto": f"É a parte das mensagens do horário comercial que esperavam a equipe. Metade das respostas saiu em até {duracao(e['mediana_min'])}."})
    return saida


def virgula(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def inteiro(v: float | None) -> str:
    return "0" if v is None else f"{v:.0f}"
