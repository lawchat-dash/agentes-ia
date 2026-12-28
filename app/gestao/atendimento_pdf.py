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
from app.gestao.atendimento_pontos import BONS, LADOS

RECURSOS = Path(__file__).resolve().parent.parent / "recursos"
NOME = "Relatório de atendimento"
ABERTOS = {"equipe": 4, "supervisao": 2, "ia": 3}      # quantos grupos de cada lado mostram a conversa; os outros saem num cartão só
LINHAS_COM_TEXTO = 3             # por grupo aberto, além do exemplo com a conversa
LINHAS_CURTAS = 30
EXEMPLOS_BONS = 2
_AUTOR = {"lead": "Lead", "ia": "IA", "lembrete": "IA, lembrete", "equipe": "Equipe", "automatica": "Aviso automático"}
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


def _capa(dados: dict[str, Any]) -> dict[str, Any]:
    n, noite = dados["numeros"], "na semana" if _semana(dados) else "no período"
    kpis = [{"nome": "Leads", "valor": _n(n["leads"]), "pe": f"chegaram {noite}"},
            {"nome": "Qualificados", "valor": _n(n["qualificados"]), "pe": f"{calculo.inteiro(n['qualificados_pct'])}% dos leads"},
            {"nome": "Contratos", "valor": _n(n["contratos"]), "pe": f"assinados {noite}"}]
    r = dados["textos"]["resumo"]
    mesa = []
    if chamar := sum(x["incluir"] for x in dados["retornos"]):
        mesa.append({"valor": _n(chamar), "texto": "lead para chamar agora" if chamar == 1 else "leads para chamar agora"})
    frases = {"contrato_sem_contato": ("contrato enviado sem contato da equipe", "contratos enviados sem contato da equipe"),
              "proposta_sem_contato": ("proposta parada sem contato da equipe", "propostas paradas sem contato da equipe"),
              "chamado_sem_resposta": ("chamado da IA sem ninguém assumir", "chamados da IA sem ninguém assumir"),
              "equipe_sem_resposta": ("lead esperando resposta da equipe", "leads esperando resposta da equipe"),
              "ia_desligada": ("lead sem resposta com a IA desligada", "leads sem resposta com a IA desligada")}
    abertos = [(g["leads"], g["tipo"]) for g in relatorio.grupos(dados) if g["tipo"] in frases]
    mesa += [{"valor": _n(q), "texto": frases[t][q != 1]} for q, t in sorted(abertos, key=lambda x: (-x[0], x[1]))]
    return {"conta": _t(dados["conta"]["nome"]), "periodo": ("Semana de " if _semana(dados) else "Período de " if dados["de"] != dados["ate"] else "") + _periodo(dados),
            "kpis": kpis, "mesa": mesa[:3], "resumo": [{"nome": a, "texto": _t(r[k])} for a, k in (("O que funcionou", "funcionou"), ("O que travou", "travou"), ("Próximo passo", "proximo"))]}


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
    razao = round(n["leads"] / n["contratos"]) if n["contratos"] else 0
    titulo = f"Um contrato a cada {razao} leads" if n["contratos"] and 1 < razao <= 100 else "A semana em números" if _semana(dados) else "O período em números"
    lido = _data(dados["lido_em"])
    novos = sum(x["leads"] for x in n["dias"] if (lido.astimezone(calculo.BRASILIA).date() - date.fromisoformat(x["dia"])).days < 2)
    sub = "Do primeiro contato à assinatura, com a equipe e a IA juntas."
    if novos:
        sub += f" {_s(novos, 'lead chegou', 'leads chegaram')} há menos de 48 horas e ainda {'pode' if novos == 1 else 'podem'} fechar."
    maior = max([x["n"] for x in n["funil"]] + [1])
    funil = [{"nome": x["nome"], "n": _n(x["n"]), "pct": f"{calculo.inteiro(x['pct'])}%", "largura": x["n"] / maior, "fim": x is n["funil"][-1]} for x in n["funil"]]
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
    return {"titulo": titulo, "sub": sub, "funil": funil, "funil_sub": _t(funil_sub),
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


def _baloes(falas: list[dict[str, Any]], maximo: int = 320) -> list[dict[str, Any]]:
    """Até três falas, as que mais provam, na ordem em que aconteceram."""
    uteis = [f for f in falas if _com_palavras(f) or _arquivo(f)][:3]
    saida = []
    for f in sorted(uteis, key=lambda f: f["em"]):
        arquivo = _arquivo(f)
        tipo = "" if arquivo and f["tipo"] in _LIDO_PELA_IA else _TIPO.get(f["tipo"], "")
        saida.append({"autor": f["autor"], "quem": f"{_AUTOR[f['autor']]} · {f['quando']}" + (f" · {tipo}" if tipo else ""), "arquivo": bool(arquivo),
                      "texto": arquivo or _t(f["texto"], maximo)})
    return saida


def _linha(p: dict[str, Any], dados: dict[str, Any], maximo: int = 320) -> dict[str, Any]:
    lead = dados["leads"].get(p["lead"]) or {}
    texto = p["o_que_houve"]
    if p["origem"] == "medido" and p.get("detalhe"):
        texto = f"{p.get('curto', texto)} {p['detalhe']}"
    return {"nome": _t(relatorio.nome_do_lead(lead)), "quando": p["quando"], "link": lead.get("link") or "", "texto": _t(texto, maximo),
            "corrigido": bool(p.get("corrigido"))}


def _exemplo(pontos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """O caso que mostra melhor o grupo: o mais sério, com texto e com as duas pontas da conversa."""
    com_texto = [p for p in pontos if any(_com_palavras(f) for f in p["falas"])]
    return max(com_texto, key=lambda p: ({"alto": 2, "medio": 1, "baixo": 0}[p["peso"]], len({f["autor"] == "lead" for f in p["falas"] if _com_palavras(f)}),
                                         -sum(f["tipo"] == "audio" for f in p["falas"][:3]), sum(_com_palavras(f) for f in p["falas"][:3]), p["origem"] == "leitura", p["em"]), default=None)


def _abertos(lista: list[dict[str, Any]], lado: str) -> set[str]:
    """Os grupos que pesam mais mostram a conversa; os outros cabem num cartão. Relatório com poucos grupos mostra todos."""
    forca = lambda g: (sum({"alto": 3, "medio": 1, "baixo": 0}[p["peso"]] for p in g["pontos"]), g["leads"])          # noqa: E731
    return {g["tipo"] for g in sorted((g for g in lista if _exemplo(g["pontos"])), key=forca, reverse=True)[:ABERTOS[lado]]}


def _grupo(g: dict[str, Any], dados: dict[str, Any], aberto: bool) -> dict[str, Any]:
    exemplo = _exemplo(g["pontos"])
    primeiro = exemplo or g["pontos"][0]
    resto = [p for p in g["pontos"] if p is not primeiro]
    com_texto = [p for p in resto if p["origem"] != "medido" or p.get("detalhe")]          # sem a leitura, só a hora muda de um para o outro
    cheias = com_texto[:LINHAS_COM_TEXTO] if aberto else []
    curtas = [p for p in resto if p not in cheias]
    caso = _linha(primeiro, dados) | {"baloes": _baloes(primeiro["falas"]) if aberto and exemplo else [], "fazer": _t(primeiro.get("o_que_fazer") or "", 200)}
    return {"titulo": _t(g["titulo"]), "quantos": _s(g["leads"], "conversa", "conversas"), "explica": _t(g["explica"]), "fazer": _t(g["fazer"]), "aberto": aberto,
            "exemplo": caso, "linhas": [_linha(p, dados) for p in cheias], "curtas": [_linha(p, dados) for p in curtas[:LINHAS_CURTAS]],
            "mais": f"e mais {_n(len(curtas) - LINHAS_CURTAS)}" if len(curtas) > LINHAS_CURTAS else ""}


def _lado(lado: str, dados: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    lista = relatorio.grupos(dados, lado)
    abertos = _abertos(lista, lado)
    return {"grupos": [_grupo(g, dados, True) for g in lista if g["tipo"] in abertos], "outros": [_grupo(g, dados, False) for g in lista if g["tipo"] not in abertos]}


def _bons(dados: dict[str, Any]) -> dict[str, Any]:
    escolhidos, tipos = [], set()
    devendo = {p["lead"] for p in dados["pontos"] if p["aberto"] and p["incluir"]}             # não é vitrine quem ainda espera resposta
    marcados = [b for b in dados["bons"] if b["incluir"] and b["lead"] not in devendo and any(_com_palavras(f) for f in b["falas"])]
    for b in sorted(marcados, key=lambda b: (not dados["leads"].get(b["lead"], {}).get("assinou"), -len({f["autor"] == "lead" for f in b["falas"]}), -min(len(b["falas"]), 3))):
        if b["tipo"] not in tipos and len(escolhidos) < EXEMPLOS_BONS:              # um de cada jeito
            tipos.add(b["tipo"])
            escolhidos.append(b)
    casos = []
    for b in escolhidos:
        lead = dados["leads"].get(b["lead"]) or {}
        casos.append({"tipo": BONS[b["tipo"]], "nome": _t(relatorio.nome_do_lead(lead)), "quando": b["quando"], "link": lead.get("link") or "",
                      "texto": _t(b["o_que_houve"], 320), "baloes": _baloes(b["falas"]), "assinou": bool(lead.get("assinou"))})
    return {"itens": [{"titulo": _t(x["titulo"]), "texto": _t(x["texto"])} for x in dados["textos"]["bons"]], "casos": casos,
            "casos_titulo": "Exemplos da semana" if _semana(dados) else "Exemplos do período"}


def _chamar(dados: dict[str, Any]) -> list[dict[str, Any]]:
    escolhidos = [r for r in dados["retornos"] if r["incluir"]]
    mistura = len({r["prioridade"] for r in escolhidos}) > 1                         # se todos são prioridade, o selo não diz nada
    saida, vistas = [], set()
    for r in escolhidos:
        lead = dados["leads"].get(r["lead"]) or {}
        mensagem = _t(r["mensagem"], 340)
        saida.append({"nome": _t(relatorio.nome_do_lead(lead)), "etapa": lead.get("etapa_nome") or "", "alta": mistura and r["prioridade"] == "alta",
                      "ultima": "" if r["ultima"] in r["motivo"] else _t(f"Última mensagem {r['ultima']}"), "link": lead.get("link") or "",
                      "motivo": _t(r["motivo"], 200), "mensagem": "" if mensagem in vistas else mensagem})
        vistas.add(mensagem)                                                         # sem a leitura, a sugestão é a mesma para o grupo: uma vez basta
    return saida


def _chamar_sub(dados: dict[str, Any]) -> str:
    na_lista, todos = sum(r["incluir"] for r in dados["retornos"]), len(dados["retornos"])
    base = "Quem ainda não assinou e parou por algo que uma pessoa do escritório resolve. A mensagem é uma sugestão."
    return base + (f" São os {_n(na_lista)} mais urgentes, de {_n(todos)} que vale chamar." if todos > na_lista > 1 else "")


def _como_lemos(dados: dict[str, Any]) -> list[dict[str, str]]:
    n, l = dados["numeros"], dados["leitura"]
    linhas = [("Leads", "Quem chegou pela primeira vez no período, por anúncio, indicação ou qualquer outro caminho."),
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
    lida = dados["leitura"]["situacao"] in ("lida", "parcial")
    nada = {"equipe": "Nenhum lead ficou sem contato da equipe.", "supervisao": "Os chamados da IA foram respondidos no prazo.",
            "ia": "As conversas lidas não trouxeram ajuste para a IA." if lida else ""}
    sub = {"equipe": "Conversas em que uma pessoa do escritório podia ter entrado ou voltado.",
           "supervisao": "A IA faz o primeiro atendimento e chama a equipe quando o caso pede uma pessoa.",
           "ia": "Ajustes que a LawChat vai fazer, com a conversa que mostrou cada um."}
    lados = []
    for lado, titulo in LADOS.items():
        do_lado = _lado(lado, dados)
        tem, havia = bool(do_lado["grupos"] or do_lado["outros"]), any(p["lado"] == lado for p in dados["pontos"])
        if tem or (nada[lado] and not havia):                            # desmarcado na revisão não é o mesmo que não ter
            lados.append({"titulo": titulo, "sub": sub[lado], **do_lado, "nada": "" if tem else nada[lado]})
    m = dados["motivos"]
    maior = max([x["n"] for x in m["lista"]] + [1])
    motivos = {"sub": f"O motivo que aparece na conversa de {_s(m['lidos'], 'lead qualificado que ainda não assinou', 'leads qualificados que ainda não assinaram')}, entre os que lemos.",
               "lista": [{"nome": x["nome"], "n": _n(x["n"]), "largura": x["n"] / maior} for x in m["lista"]]} if sum(x["n"] for x in m["lista"]) >= 5 else None
    t = dados["textos"]
    plano = [{"titulo": titulo, "ia": k == "plano_lawchat", "itens": [{"n": i, "titulo": _t(x["titulo"]), "texto": _t(x["texto"])} for i, x in enumerate(t[k], 1)]}
             for titulo, k in (("Para a equipe do escritório", "plano_equipe"), ("O que a LawChat vai ajustar na IA", "plano_lawchat")) if t[k]]
    return {"nome": NOME, "titulo_pdf": f"{NOME}: {dados['conta']['nome']}, {_periodo(dados)}", "conta": _t(dados["conta"]["nome"]), "periodo": _periodo(dados),
            "capa": _capa(dados), "numeros": _numeros(dados), "bons": _bons(dados), "chamar": _chamar(dados), "chamar_sub": _chamar_sub(dados), "lados": lados, "motivos": motivos,
            "plano": plano, "plano_titulo": "Plano da próxima semana" if _semana(dados) else "Próximos passos", "como": _como_lemos(dados)}


# ------------------------------------------------------------------ desenho
@lru_cache(maxsize=1)
def _fontes() -> Any:
    import typst
    return typst.Fonts(include_system_fonts=False, include_embedded_fonts=False, font_paths=[str(RECURSOS / "fontes")])


def desenhar(dados: dict[str, Any], formato: str = "pdf") -> Any:
    """O PDF (bytes). `formato="png"` devolve uma imagem por página, para conferir."""
    import typst
    pasta = RECURSOS / "relatorios"
    arquivos = {"main.typ": (pasta / "atendimento.typ").read_bytes(), "icone.svg": (pasta / "lawchat-icone.svg").read_bytes(),
                "dados.json": json.dumps(visao(dados), ensure_ascii=False).encode()}
    extra = {"pdf_tags": True} if formato == "pdf" else {"ppi": 110.0}
    return typst.compile(arquivos, font_paths=_fontes(), format=formato, **extra)
