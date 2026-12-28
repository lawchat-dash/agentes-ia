"""Relatório de atendimento: o desenho do PDF. visao() deixa cada texto e cada conta prontos; o molde Typst só desenha.

O molde é app/recursos/relatorios/atendimento.typ, as fontes estão em app/recursos/fontes. Não usa navegador nem programa do
sistema: a biblioteca `typst` faz o PDF em menos de um segundo. O que as pessoas escreveram entra como dado, nunca como marcação.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.gestao import atendimento_calculo as calculo
from app.gestao import atendimento_relatorio as relatorio
from app.gestao import atendimento_sumario as sumario
from app.gestao.atendimento_pontos import BONS

RECURSOS = Path(__file__).resolve().parent.parent / "recursos"
NOME = "Relatório de atendimento"
MAX_CASOS = 16                   # conversas com ponto de atenção que aparecem com a janela do chat
CASOS_POR_TIPO = 3
TAMBEM = 8                       # nomes de outras conversas com o mesmo ponto, em cada cartão
EXEMPLOS_BONS = 3
MOTIVOS_MOSTRADOS = 6
_AUTOR = {"lead": "Lead", "ia": "IA", "lembrete": "Lembrete da IA", "equipe": "Equipe", "automatica": "Aviso automático"}
_TIPO = {"audio": "áudio", "video": "vídeo", "imagem": "imagem", "documento": "documento"}
_COMPRIDA = re.compile(r"[^\s\u200b]{26,}")
_FORA_DO_COMUM = re.compile("[^\x20-\u024f\u200d\u2010-\u2026\ufe0f]")
_UNIDO = ((re.compile(r"(?<=\d) (?=(?:h|min|s|horas?|dias?|mil|reais|parcelas?|sal[aá]rios?)\b)|(?<=\bàs) (?=\d)|(?<=R\$) (?=\d)"), "\u00a0"),
          (re.compile(r"(?<=[^\W\d_])-(?=[^\W\d_])"), "\u2011"))              # "1 hora", "às 9h43" e "auxílio-acidente" não partem no fim da linha
_INVISIVEL = re.compile("[\x00-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\ufffc\ue000-\uf8ff]")


@lru_cache(maxsize=1)
def _alcance() -> frozenset[int]:
    """Os caracteres que as fontes do relatório têm (tabela cmap). O que falta sairia como um quadradinho vazio."""
    tem: set[int] = set()
    for nome in ("Inter_400Regular.ttf", "NotoColorEmoji.ttf"):
        b = (RECURSOS / "fontes" / nome).read_bytes()
        n = lambda i, t=2: int.from_bytes(b[i:i + t], "big")                          # noqa: E731
        cmap = next(n(i + 8, 4) for i in range(12, 12 + 16 * n(4), 16) if b[i:i + 4] == b"cmap")
        for j in range(n(cmap + 2)):
            t = cmap + n(cmap + 8 + 8 * j, 4)
            if n(t) == 12:
                for g in range(t + 16, t + 16 + 12 * n(t + 12, 4), 12):
                    tem.update(range(n(g, 4), n(g + 4, 4) + 1))
            elif n(t) == 4:
                x = n(t + 6)                                                          # dois bytes por faixa
                for i in range(0, x, 2):
                    tem.update(range(n(t + 16 + x + i), n(t + 14 + i) + 1))
    return frozenset(tem - {0xFFFF})


def _que_cabe(m: re.Match[str]) -> str:
    """Letra desenhada vira letra comum; o que nenhuma fonte tem sai."""
    ch = m.group(0)
    if ord(ch) in _alcance():
        return ch
    comum = unicodedata.normalize("NFKC", ch)
    if comum != ch and all(ord(x) in _alcance() for x in comum):
        return comum
    miuda = re.fullmatch(r"LATIN LETTER SMALL CAPITAL ([A-Z])", unicodedata.name(ch, ""))
    return miuda.group(1) if miuda else ""


def _t(texto: Any, maximo: int = 0) -> str:
    """Uma linha limpa. Número fica junto da unidade, e palavra comprida (link, código) ganha pontos invisíveis onde o PDF pode mudar de linha."""
    limpo = " ".join(_INVISIVEL.sub(" ", str(texto or "").replace("\u200d", "\u2060")).split()).replace("\u2060", "\u200d")
    limpo = " ".join(_FORA_DO_COMUM.sub(_que_cabe, limpo).split())
    if maximo:
        limpo = calculo.recorte(limpo, maximo)
    if "://" not in limpo:
        for onde, com in _UNIDO:
            limpo = onde.sub(com, limpo)
    return _COMPRIDA.sub(lambda m: "\u200b".join(m.group(0)[i:i + 12] for i in range(0, len(m.group(0)), 12)), limpo)


def _n(v: float | int | None) -> str:
    """1.234 e 4,3"""
    if v is None:
        return "0"
    return f"{v:,}".replace(",", ".") if isinstance(v, int) else calculo.virgula(v)


def _s(n: int, um: str, varios: str) -> str:
    return f"{_n(n)} {um if n == 1 else varios}"


def _data(texto: str) -> datetime:
    return datetime.fromisoformat(texto)


# ------------------------------------------------------------------ partes
def _semana(dados: dict[str, Any]) -> bool:
    return len(dados["numeros"]["dias"]) == 7


def _periodo(dados: dict[str, Any]) -> str:
    de, ate = date.fromisoformat(dados["de"]), date.fromisoformat(dados["ate"])
    if de == ate:
        return f"{de:%d/%m/%Y}"
    return f"{de:%d/%m} a {ate:%d/%m/%Y}" if de.year == ate.year else f"{de:%d/%m/%Y} a {ate:%d/%m/%Y}"


def _reais(v: float) -> str:
    """R$ 60 mil, R$ 1,2 milhão"""
    if v >= 999_500:
        return f"R$ {calculo.virgula(round(v / 1_000_000, 1)).removesuffix(',0')} {'milhão' if v < 1_950_000 else 'milhões'}"
    return f"R$ {_n(round(v / 1000))} mil" if v >= 1000 else f"R$ {_n(round(v))}"


def _pct(v: float) -> str:
    return f"{calculo.virgula(round(float(v), 1))}%"


MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")


def _capa(dados: dict[str, Any]) -> dict[str, Any]:
    n, noite = dados["numeros"], "na semana" if _semana(dados) else "no período"
    de, ate = date.fromisoformat(dados["de"]), date.fromisoformat(dados["ate"])
    r, lidas = dados.get("receita"), dados["leitura"]["lidas"]
    ultimo = {"valor": _reais(r["valor"]), "nome": "em receita projetada"} if r and r["valor"] else {"valor": _n(n["qualificados"]), "nome": "leads qualificados"}
    return {"kpis": [{"valor": _n(n["leads"]), "nome": f"{'lead chegou' if n['leads'] == 1 else 'leads chegaram'} {noite}"},
                     {"valor": _n(n["contratos"]), "nome": f"{'contrato assinado' if n['contratos'] == 1 else 'contratos assinados'} {noite}"}, ultimo],
            "mes": MESES[de.month - 1] + (f" a {MESES[ate.month - 1]}" if (de.year, de.month) != (ate.year, ate.month) else "") + f" · {ate.year}",
            "ficha": [{"nome": "Cliente", "valor": _t(dados["conta"]["nome"])},
                      {"nome": "Análise", "valor": _s(n["leads"], "lead", "leads") + (f" · {_s(lidas, 'conversa lida', 'conversas lidas')}" if lidas else "")},
                      {"nome": "Período", "valor": _periodo(dados)}, {"nome": "Emitido por", "valor": "Equipe LawChat"}]}


_TOM_DA_FAIXA = {"Ótimo": "verde", "Bom": "verde", "Pode melhorar": "amarelo", "Ruim": "vermelho"}


def _sumario(dados: dict[str, Any]) -> dict[str, Any]:
    r, noite = dados.get("receita"), "da semana" if _semana(dados) else "do período"
    dinheiro = None
    if r and (r["valor"] or r["valor_aberto"]):
        ticket = f"ticket de {_reais(r['tickets'][0])}" if len(r["tickets"]) == 1 else "ticket de cada produto"
        cifra, unidade = (_reais(r["valor"]).removeprefix("R$ ").split(" ") + [""])[:2]
        a, b = (round(r["valor"] * x) for x in sumario.APROVEITAMENTO)
        lados = []
        if r["valor_aberto"]:
            lados.append({"valor": f"+ {_reais(r['valor_aberto'])}", "texto": f"{_s(r['abertos'], 'lead na etapa de contrato, falta', 'leads na etapa de contrato, falta')} assinar"})
        if r["valor"]:
            lados.append({"valor": f"{_reais(a).removesuffix(' mil') if r['valor'] >= 2500 and _reais(b).endswith(' mil') else _reais(a)} a {_reais(b).removeprefix('R$ ')}", "texto": "aproveitamento real estimado (40% a 60% dos contratos fechados)"})
        dinheiro = {"cifra": cifra, "unidade": unidade, "contratos": _s(r["com_ticket"], "contrato assinado", "contratos assinados"), "vezes": f" × {ticket}", "selo": f"Resultado {noite}",
                    "lados": lados}
    notas = sumario.pilares(dados)
    linhas = []
    for p in notas:
        v = p["nota"]
        nivel, tom, alvo, nome = (("Crítico", "vermelho", sumario.CRITICO, "Atenção") if v < sumario.CRITICO else ("Atenção", "amarelo", sumario.SAUDAVEL, "Saudável") if v < sumario.SAUDAVEL
                                  else ("Saudável", "verde", 0, ""))
        falta = round(alvo - v, 1)
        linhas.append({"nome": p["nome"], "nota": f"{v:.1f}".replace(".", ","), "n": v, "nivel": nivel, "tom": tom, "base": _t(p["base"]),
                       "falta": f"{'Falta' if falta <= 1 else 'Faltam'} {calculo.virgula(falta)} para {nome}" if alvo else ""})
    t = sumario.termometro(dados["numeros"])
    termo = {"geral": t["geral"], "tom": _TOM_DA_FAIXA[t["geral"]], "posicao": sumario.FAIXAS.index(t["geral"]),
             "itens": [{"valor": _pct(i["valor"]), "nome": i["nome"], "base": f"{_n(i['de'])} de {_n(i['base'])} {i['quem']}", "faixa": i["faixa"], "tom": _TOM_DA_FAIXA[i["faixa"]]} for i in t["itens"]]} if t else None
    return {"receita": dinheiro, "geral": f"{sum(p['nota'] for p in notas) / len(notas):.1f}".replace(".", ",") if notas else "", "pilares": linhas, "termometro": termo}


_COR_DA_COLUNA = {"sdr": "sdr", "closer": "closer", "contratos": "contratos", "assinatura": "assinatura", "assinado": "assinado", "desqualificado": "perda", "nao_assinou": "perda"}


def _quadro(dados: dict[str, Any]) -> dict[str, Any] | None:
    colunas = dados.get("quadro") or []
    if not (total := sum(c["n"] for c in colunas)):
        return None
    return {"total": _s(total, "lead", "leads"), "em": calculo.quando(_data(dados["lido_em"])), "colunas": [
        {"nome": c["nome"], "n": _n(c["n"]), "q": c["n"], "pct": _pct(c["n"] / total * 100), "inteiro": f"{round(c['n'] / total * 100)}%" if c["n"] / total >= 0.08 else "",
         "cor": _COR_DA_COLUNA.get(c["etapa"], "outra"), "cartoes": [{"nome": _t(x["nome"], 34), "chegou": _t(x["chegou"])} for x in c["cartoes"]]} for c in colunas]}


def _situacao(dados: dict[str, Any], numero: dict[str, int]) -> dict[str, Any] | None:
    linhas = dados.get("situacao") or []
    total = sum(len(x["leads"]) for x in linhas)
    if total < 5:
        return None
    maior = max(len(x["leads"]) for x in linhas)
    saida = []
    for x in linhas:
        quais = sorted(numero[i] for i in x["leads"] if i in numero)
        saida.append({"nome": _t(x["nome"]), "tipo": x["tipo"], "n": _n(len(x["leads"])), "pct": _pct(len(x["leads"]) / total * 100), "largura": len(x["leads"]) / maior,
                      "atend": f"{'Atendimento' if len(quais) == 1 else 'Atendimentos'} {', '.join(f'{q:02d}' for q in quais)}" if quais else ""})
    return {"sub": f"{_s(total, 'conversa lida', 'conversas lidas')}, as de maior movimento, também de leads que chegaram antes. Percentuais sobre as lidas.", "linhas": saida}


def _barras(n: dict[str, Any]) -> dict[str, Any]:
    """Um dia por coluna; período comprido vira uma coluna por semana, para o rótulo caber."""
    dias = [{"cima": x["semana"], "baixo": x["rotulo"], "leads": x["leads"], "contratos": x["contratos"]} for x in n["dias"]]
    por = "dia"
    if len(dias) > 16:
        por, juntos = "semana", []
        for i in range(0, len(dias), 7):
            bloco = dias[i:i + 7]
            juntos.append({"cima": bloco[0]["baixo"], "baixo": f"a {bloco[-1]['baixo']}", "leads": sum(x["leads"] for x in bloco), "contratos": sum(x["contratos"] for x in bloco)})
        dias = juntos
    teto = max([x["leads"] for x in dias] + [1])
    return {"por": por, "colunas": [{**x, "altura": x["leads"] / teto, "leads": _n(x["leads"]), "contratos": _n(x["contratos"])} for x in dias]}


def _numeros(dados: dict[str, Any]) -> dict[str, Any]:
    n, e, f, l = dados["numeros"], dados["numeros"]["equipe"], dados["numeros"]["fora_do_horario"], dados["numeros"]["lembretes"]
    lido = _data(dados["lido_em"])
    novos = sum(x["leads"] for x in n["dias"] if (lido.astimezone(calculo.BRASILIA).date() - date.fromisoformat(x["dia"])).days < 2)
    qual, assina = n["qualificados_pct"] or 0, n["conversao"] or 0
    de_cem = lambda v: "menos de 1" if v < 0.95 else f"cerca de {round(v)}"                                                                     # noqa: E731
    sub = (f"De cada 100 leads que chegam, {de_cem(qual)} {'se qualifica' if qual < 1.5 else 'se qualificam'} e {de_cem(assina)} {'assina' if assina < 1.5 else 'assinam'}."
           if n["leads"] >= 50 and n["contratos"] else f"{_s(n['leads'], 'lead chegou', 'leads chegaram')} e {_s(n['contratos'], 'contrato foi assinado', 'contratos foram assinados')}.")
    if novos:
        sub += f" {_s(novos, 'lead chegou', 'leads chegaram')} há menos de 48 horas e ainda {'pode' if novos == 1 else 'podem'} fechar."
    funil, anterior = [], None
    for x in n["funil"]:
        avanco = x["n"] / anterior * 100 if anterior else None
        funil.append({"nome": "Com contrato" if x["nome"] == "Receberam contrato" else x["nome"], "n": _n(x["n"]), "pct": f"{_pct(x['pct'])} da base", "largura": x["pct"] / 100, "avanco": "" if avanco is None else f"{round(avanco)}%",
                      "tom": "verde" if (avanco or 0) >= 50 else "amarelo" if (avanco or 0) >= 25 else "vermelho"})
        anterior = x["n"]
    depois = n["funil"][-1]["n"] - (n["contratos"] - n["contratos_de_antes"])           # o funil segue o lead até hoje; a capa conta o que foi assinado no período
    funil_sub = f"Leads que chegaram {'na semana' if _semana(dados) else 'no período'} e até onde cada um foi até {calculo.quando(lido)}."
    if depois > 0:
        funil_sub += f" {_s(depois, 'assinou', 'assinaram')} depois de {date.fromisoformat(dados['ate']):%d/%m}."
    cartoes = []
    if f["leads"]:
        cartoes.append({"valor": _n(f["leads"]), "nome": "leads fora do horário comercial",
                        "texto": f"{calculo.inteiro(f['pct'])}% dos que chegaram." + (f" {_s(f['contratos'], 'contrato veio', 'contratos vieram')} deles." if f["contratos"] else "")})
    if l["leads"]:
        cartoes.append({"valor": _n(l["voltaram"]), "nome": "leads que voltaram com o lembrete",
                        "texto": f"De {_n(l['leads'])} que tinham parado." + (f" {_s(l['assinaram'], 'já assinou', 'já assinaram')}." if l["assinaram"] else "")})
    if e["esperas"] >= 5 and e["mediana_min"] is not None:
        cartoes.append({"valor": f"{calculo.inteiro(e['ate_1h_pct'])}%", "nome": "respondidas pela equipe em até 1 hora",
                        "texto": f"Das {_n(e['esperas'])} mensagens à equipe no horário comercial."})
    antes = None
    if a := n["antes"]:
        ap = "na semana anterior" if _semana(dados) else "no período anterior"
        itens = [("Leads", n["leads"], a["leads"], _n), ("Contratos", n["contratos"], a["assinados"], _n),
                 ("Conversão", n["conversao"], a["conversao"], lambda v: f"{calculo.virgula(float(v or 0))}%")]
        antes = {"titulo": f"Comparado com o que foi {ap}", "itens": [{"nome": nome, "agora": como(x), "antes": f"antes: {como(y)}",
                 "seta": "sobe" if (x or 0) > (y or 0) else "desce" if (x or 0) < (y or 0) else "igual"} for nome, x, y, como in itens]}
    return {"sub": sub, "funil": funil, "funil_sub": _t(funil_sub),
            "dias": _barras(n), "cartoes": [{k: _t(v) for k, v in x.items()} for x in cartoes], "antes": antes}


_ARQUIVOS = {"áudio sem transcrição": "Mandou um áudio", "vídeo": "Mandou um vídeo", "imagem": "Mandou uma imagem", "documento": "Mandou um documento",
             "figurinha": "Mandou uma figurinha", "ficha com os dados do contrato": "Ficha com os dados do contrato"}
_SO_ARQUIVO = re.compile(r"^\[(" + "|".join(_ARQUIVOS) + r")\]$")
_LIDO_PELA_IA = {"imagem": "Mandou uma imagem", "documento": "Mandou um documento", "video": "Mandou um vídeo", "figurinha": "Mandou uma figurinha"}
_DELICADO = re.compile(r"(?i)\b(?:drogas?|crack|coca[ií]na|alco[oó]l\w*|fui pres[oa]|pris[aã]o|presídio|cadeia|suic[ií]d\w*|me matar|estupr\w*|abus(?:o|ada|ado) sexual\w*|hiv|aids)\b")
_SO_ESCONDIDO = re.compile(r"(?i)^(?:\W|e-?mail|senha|cpf|rg|código|n[uú]mero|\[[^\]]{2,24}\])*$")          # "[senha]", "E-mail [e-mail]"
_AVISO_DO_WHATSAPP = re.compile(r"^\W*Atenção:.*(?:não suportada|message type)", re.I)


def _arquivo(f: dict[str, Any]) -> str | None:
    """O que o cliente vê no lugar do arquivo. O texto de uma foto é a descrição que a IA leu, com nome e documento: nunca vai para o PDF."""
    m = _SO_ARQUIVO.match(f["texto"])
    return _ARQUIVOS[m.group(1)] if m else _LIDO_PELA_IA.get(f["tipo"]) if f["autor"] == "lead" else None


def _com_palavras(f: dict[str, Any]) -> bool:
    if _arquivo(f) or f["autor"] == "lead" and _DELICADO.search(f["texto"]):          # assunto íntimo fica na conversa, não no PDF
        return False
    return not _SO_ESCONDIDO.match(f["texto"]) and not _AVISO_DO_WHATSAPP.match(f["texto"])


def _baloes(falas: list[dict[str, Any]], maximo: int = 260, prova: str | None = None) -> list[dict[str, Any]]:
    """Até quatro falas, as que mais provam, na ordem em que aconteceram. `prova` é a mensagem que mostra o ponto: ela sai marcada."""
    uteis = [f for f in falas if _com_palavras(f) or _arquivo(f)]
    uteis = sorted(uteis, key=lambda f: f.get("id") != prova)[:4] if prova else uteis[:4]
    saida, dia = [], None
    for f in sorted(uteis, key=lambda f: f["em"]):
        arquivo, em = _arquivo(f), _data(f["em"]).astimezone(calculo.BRASILIA)
        tipo = "" if arquivo and f["tipo"] in _LIDO_PELA_IA else _TIPO.get(f["tipo"], "")
        saida.append({"autor": f["autor"], "quem": "" if f["autor"] == "lead" else _AUTOR[f["autor"]], "hora": f"{em:%H:%M}", "dia": f"{em.day} de {MESES[em.month - 1]}" if em.date() != dia else "",
                      "audio": tipo == "áudio", "tipo": tipo, "arquivo": bool(arquivo), "texto": arquivo or _t(f["texto"], maximo), "prova": bool(prova) and f.get("id") == prova})
        dia = em.date()
    return saida


def _prova(p: dict[str, Any]) -> str | None:
    """A mensagem que mostra o ponto: a do trecho que a leitura copiou; sem ela, a última de quem o ponto fala."""
    falas = [f for f in p["falas"] if _com_palavras(f) or _arquivo(f)]
    if p.get("prova") in {f["id"] for f in falas}:
        return p["prova"]
    quem = ("ia", "lembrete") if p.get("lado") == "ia" else ("equipe", "ia", "lembrete") if p.get("lado") is None else ("lead",)
    return next((f["id"] for f in sorted(falas, key=lambda f: f["em"], reverse=True) if f["autor"] in quem), falas[0]["id"] if falas else None)


def _linha(p: dict[str, Any], dados: dict[str, Any], maximo: int = 320) -> dict[str, Any]:
    lead = dados["leads"].get(p["lead"]) or {}
    texto = p["o_que_houve"]
    if p["origem"] == "medido" and p.get("detalhe"):
        texto = f"{p.get('curto', texto)} {p['detalhe']}"
    return {"nome": _t(relatorio.nome_do_lead(lead)), "quando": p["quando"], "link": lead.get("link") or "", "texto": _t(texto, maximo),
            "corrigido": bool(p.get("corrigido"))}


_PESO = {"alto": 3, "medio": 1, "baixo": 0}


def _que_mostra(p: dict[str, Any]) -> tuple[Any, ...]:
    """O caso que mostra melhor o ponto: o mais sério, com texto e com as duas pontas da conversa."""
    falas = [f for f in [*p["falas"], *p.get("antes", [])] if _com_palavras(f)]
    return (_PESO[p["peso"]], len({f["autor"] == "lead" for f in falas}), -sum(f["tipo"] == "audio" for f in p["falas"][:3]), len(falas[:3]), p["origem"] == "leitura", p["em"])


def _escolher(dados: dict[str, Any]) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any]]], list[dict[str, Any]]]:
    """(bons exemplos, casos com ponto de atenção, grupos que ficaram sem caso). Um caso por tipo de ponto; sobrando lugar, os que mais pesam ganham outro."""
    devendo = {p["lead"] for p in dados["pontos"] if p["aberto"] and p["incluir"]}             # não é vitrine quem ainda espera resposta
    bons, tipos = [], set()
    marcados = [b for b in dados["bons"] if b["incluir"] and b["lead"] not in devendo and any(_com_palavras(f) for f in b["falas"])]
    for b in sorted(marcados, key=lambda b: (not dados["leads"].get(b["lead"], {}).get("assinou"), -len({f["autor"] == "lead" for f in b["falas"]}), -min(len(b["falas"]), 3))):
        if b["tipo"] not in tipos and len(bons) < EXEMPLOS_BONS:                               # um de cada jeito
            tipos.add(b["tipo"])
            bons.append(b)
    usados = {b["lead"] for b in bons}
    forca = lambda g: (sum(_PESO[p["peso"]] for p in g["pontos"]), g["leads"])                 # noqa: E731
    filas = [(g, sorted((p for p in g["pontos"] if any(_com_palavras(f) for f in p["falas"])), key=_que_mostra, reverse=True))
             for g in sorted(relatorio.grupos(dados), key=forca, reverse=True)]
    casos: list[tuple[dict[str, Any], dict[str, Any]]] = []                                    # primeiro um de cada tipo, depois os repetidos
    vez: dict[str, int] = {}
    for volta in range(CASOS_POR_TIPO):
        for g, fila in filas:
            livre = next((p for p in fila if p["lead"] not in usados), None)
            if livre is not None and len(casos) < MAX_CASOS and (volta == 0 or g["leads"] >= 4 * volta):
                usados.add(livre["lead"])
                casos.append((g, livre))
                vez[livre["id"]] = volta
    mostrados = {g["tipo"] for g, _p in casos}
    casos.sort(key=lambda x: (vez[x[1]["id"]], -_PESO[x[1]["peso"]], [g["tipo"] for g, _f in filas].index(x[0]["tipo"])))
    return bons, casos, [g for g, _f in filas if g["tipo"] not in mostrados]


_LADO = {"equipe": "Equipe", "supervisao": "Equipe e IA", "ia": "IA"}


def _atendimentos(dados: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """(os cartões, os outros pontos do período, {lead: número do atendimento})."""
    bons, casos, sobraram = _escolher(dados)
    numero = {x["lead"]: i for i, x in enumerate([*bons, *(p for _g, p in casos)], 1)}
    retorno = {r["lead"] for r in dados["retornos"] if r["incluir"]}
    ate = _data(dados["lido_em"]).astimezone(calculo.BRASILIA)

    def cartao(x: dict[str, Any]) -> dict[str, Any]:
        lead = dados["leads"].get(x["lead"]) or {}
        nome = _t(relatorio.nome_do_lead(lead), 40)
        return _linha(x, dados) | {"n": f"{numero[x['lead']]:02d}", "nome": nome, "inicial": next((c.upper() for c in nome if c.isalpha()), "L"), "etapa": lead.get("etapa_nome") or "",
                                   "baloes": _baloes([*x["falas"], *x.get("antes", [])], prova=_prova(x)), "retorno": x["lead"] in retorno}
    saida = [cartao(b | {"origem": "leitura"}) | {"bom": True, "selo": "Boa condução", "tom": "verde", "titulo": BONS[b["tipo"]], "lado": "", "fazer": "", "tambem": [], "mais": "", "espera": ""} for b in bons]
    contados: set[str] = set()
    for g, p in casos:
        mostrados = {q["lead"] for h, q in casos if h["tipo"] == g["tipo"]}
        outros = [] if g["tipo"] in contados else list({q["lead"]: q for q in g["pontos"] if q["lead"] not in mostrados}.values())
        contados.add(g["tipo"])
        saida.append(cartao(p) | {
            "bom": False, "selo": "Prioridade" if p["peso"] == "alto" else "Atenção", "tom": "vermelho" if p["peso"] == "alto" else "amarelo", "titulo": _t(g["titulo"]), "lado": _LADO[g["lado"]],
            "fazer": _t(p.get("o_que_fazer") or g["fazer"], 200), "tambem": [_nome(q, dados) for q in outros[:TAMBEM]], "mais": f"e mais {_n(len(outros) - TAMBEM)}" if len(outros) > TAMBEM else "",
            "espera": f"Sem contato da equipe até {ate:%d/%m}" if p["aberto"] and p["lado"] != "ia" else ""})
    outros_pontos = [{"titulo": _t(g["titulo"]), "quantos": _s(g["leads"], "conversa", "conversas"), "fazer": _t(g["fazer"]),
                      "nomes": [_nome(q, dados) for q in list({q["lead"]: q for q in g["pontos"]}.values())[:TAMBEM]], "mais": f"e mais {_n(g['leads'] - TAMBEM)}" if g["leads"] > TAMBEM else ""} for g in sobraram]
    return saida, outros_pontos, numero


def _nome(p: dict[str, Any], dados: dict[str, Any]) -> dict[str, str]:
    lead = dados["leads"].get(p["lead"]) or {}
    return {"nome": _t(relatorio.nome_do_lead(lead), 30), "link": lead.get("link") or ""}


def _chamar(dados: dict[str, Any], numero: dict[str, int]) -> dict[str, Any] | None:
    escolhidos = [r for r in dados["retornos"] if r["incluir"]]
    if not escolhidos:
        return None
    saida, vistas, no_contrato, etapas = [], set(), 0, {"Proposta": 0, "Qualificação": 0}
    for r in escolhidos:
        lead = dados["leads"].get(r["lead"]) or {}
        mensagem, etapa = _t(r["mensagem"], 340), lead.get("etapa_nome") or ""
        no_contrato += etapa in ("Contrato", "Assinatura")
        etapas[etapa] = etapas.get(etapa, 0) + 1
        atend = f"Atendimento {numero[r['lead']]:02d}" if r["lead"] in numero else ""
        saida.append({"nome": _t(relatorio.nome_do_lead(lead), 34), "etapa": " · ".join(x for x in (atend, f"Etapa {etapa}" if etapa else "") if x), "alta": r["prioridade"] == "alta",
                      "ultima": "" if r["ultima"] in r["motivo"] else _t(f"Última mensagem {r['ultima']}"), "link": lead.get("link") or "",
                      "motivo": _t(r["motivo"], 200), "mensagem": "" if mensagem in vistas else mensagem})
        vistas.add(mensagem)                                                         # sem a leitura, a sugestão é a mesma para o grupo: uma vez basta
    kpis = [{"valor": _n(sum(x["alta"] for x in saida)), "nome": "Prioridade alta"}, {"valor": _n(no_contrato), "nome": "No contrato, falta assinar"},
            {"valor": _n(etapas["Proposta"]), "nome": "Na proposta"}, {"valor": _n(etapas["Qualificação"]), "nome": "Na qualificação"}]
    tickets = (dados.get("receita") or {}).get("tickets") or []
    valor = {"valor": _reais(no_contrato * tickets[0]), "nome": f"a uma assinatura ({_s(no_contrato, 'contrato', 'contratos')})"} if no_contrato and len(tickets) == 1 else None
    return {"sub": _chamar_sub(dados), "kpis": kpis, "valor": valor, "itens": saida}


def _chamar_sub(dados: dict[str, Any]) -> str:
    na_lista, todos = sum(r["incluir"] for r in dados["retornos"]), len(dados["retornos"])
    base = "Quem ainda não assinou e parou por algo que uma pessoa do escritório resolve. A mensagem é uma sugestão."
    return base + (f" São os {_n(na_lista)} mais urgentes, de {_n(todos)} que vale chamar." if todos > na_lista > 1 else "")


def _como_lemos(dados: dict[str, Any]) -> list[dict[str, str]]:
    n, l = dados["numeros"], dados["leitura"]
    linhas = [("Receita projetada", "Contratos assinados no período multiplicados pelo ticket médio do produto. Documentação e perícia podem mudar o resultado."),
              ("Notas", "Intervenção humana: respostas da equipe em até 1 hora. Taxa de resposta: leads que conversaram. IA: conversas lidas sem ponto de atenção. "
                        "Qualidade dos leads: 30% de qualificados vale 7,0."),
              ("Leads", "Quem chegou pela primeira vez no período, por anúncio, indicação ou qualquer outro caminho."),
              ("Qualificados", "Quem respondeu às perguntas do caso e seguiu para a proposta."),
              ("Contratos", f"{_s(n['contratos'], 'contrato assinado', 'contratos assinados')} no período"
               + (f", {_s(n['contratos_de_antes'], 'deles', 'deles')} de quem chegou antes." if n["contratos_de_antes"] else ".")),
              ("Resultado", "Trabalho da equipe do escritório com a IA, sem separar um do outro."),
              ("Tempo da equipe", "Conta só o expediente: segunda a sexta, das 8h às 18h, sem feriado nacional."),
              ("Contato da equipe", "O que está escrito na conversa. Ligação, chamada de vídeo e visita não aparecem aqui."),
              ("Posição", f"Situação de cada lead em {calculo.quando(_data(dados['lido_em']))}.")]
    if l["situacao"] in ("lida", "parcial"):
        conferidos = "Cada ponto passou por duas leituras e aponta a conversa e a hora."
        quantas = f"{_s(l['lidas'], 'conversa lida', 'conversas lidas')}, as de maior movimento. Nas muito longas, os trechos principais."
        if l["situacao"] == "parcial":
            quantas = f"{_n(l['lidas'])} de {_s(l['escolhidas'], 'conversa', 'conversas')} de maior movimento foram lidas."
        linhas.insert(0, ("Conversas lidas", f"{quantas} {conferidos}"))
    else:
        linhas.insert(0, ("De onde vêm", "Os pontos saem dos horários e das etapas de cada conversa, com a hora que prova cada um."))
    if dados["festivas"]:
        linhas.append(("Datas do período", ", ".join(f"{x['dia']} {x['nome']}" for x in dados["festivas"]) + "."))
    return [{"nome": a, "texto": _t(b)} for a, b in linhas]


def visao(dados: dict[str, Any]) -> dict[str, Any]:
    """Tudo o que o molde precisa, já escrito e com as edições da revisão. Seção sem conteúdo sai como None e não vira página vazia."""
    dados = relatorio.com_edicoes(dados, dados.get("edicoes"))
    atendimentos, outros, numero = _atendimentos(dados)
    m = dados["motivos"]
    if len(m["lista"]) > MOTIVOS_MOSTRADOS:
        cabem = sorted((x for x in m["lista"] if x["nome"] != "Outro motivo"), key=lambda x: -x["n"])[:MOTIVOS_MOSTRADOS - 1]
        m = m | {"lista": [*cabem, {"nome": "Outros motivos", "n": sum(x["n"] for x in m["lista"]) - sum(x["n"] for x in cabem)}]}
    maior = max([x["n"] for x in m["lista"]] + [1])
    motivos = {"sub": f"O motivo que aparece na conversa de {_s(m['lidos'], 'lead qualificado que ainda não assinou', 'leads qualificados que ainda não assinaram')}, entre os que lemos.",
               "lista": [{"nome": x["nome"], "n": _n(x["n"]), "largura": x["n"] / maior} for x in m["lista"]]} if sum(x["n"] for x in m["lista"]) >= 5 else None
    t = dados["textos"]
    plano = [{"titulo": _t(x["titulo"]), "texto": _t(x["texto"]), "quem": quem, "ia": quem == "LawChat"} for k, quem in (("plano_equipe", "Equipe"), ("plano_lawchat", "LawChat")) for x in t[k]]
    conclusao = [{"nome": a, "texto": _t(t["resumo"][k])} for a, k in (("O que funcionou", "funcionou"), ("O que travou", "travou"), ("Próximo passo", "proximo"))]
    return {"nome": NOME, "titulo_pdf": f"{NOME}: {dados['conta']['nome']}, {_periodo(dados)}", "conta": _t(dados["conta"]["nome"]), "periodo": _periodo(dados),
            "capa": _capa(dados), "sumario": _sumario(dados), "numeros": _numeros(dados), "quadro": _quadro(dados), "situacao": _situacao(dados, numero), "motivos": motivos,
            "conclusao": conclusao, "bons": [{"titulo": _t(x["titulo"]), "texto": _t(x["texto"])} for x in t["bons"]], "plano": plano, "chamar": _chamar(dados, numero),
            "atendimentos": atendimentos, "outros": outros, "como": _como_lemos(dados)}


# ------------------------------------------------------------------ desenho
@lru_cache(maxsize=1)
def _fontes() -> Any:
    import typst
    return typst.Fonts(include_system_fonts=False, include_embedded_fonts=False, font_paths=[str(RECURSOS / "fontes")])


def desenhar(dados: dict[str, Any], formato: str = "pdf") -> Any:
    """O PDF (bytes). `formato="png"` devolve uma imagem por página, para conferir."""
    import typst
    pasta = RECURSOS / "relatorios"
    dados_json = json.dumps(visao(dados), ensure_ascii=False)
    extra = {"pdf_tags": True} if formato == "pdf" else {"ppi": 110.0}
    return typst.compile((pasta / "atendimento.typ").read_bytes(), root=str(pasta), sys_inputs={"dados": dados_json}, font_paths=_fontes(), format=formato, **extra)
