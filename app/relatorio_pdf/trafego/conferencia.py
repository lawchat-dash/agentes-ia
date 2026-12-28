"""Relatório de tráfego: confere a análise antes de ela entrar no relatório, venha do Claude ou da edição na tela.

O que barra (lista `problemas`, um por linha, com o lugar exato):
  formato       campo faltando, texto vazio ou maior do que cabe na página; menos de 4 ajustes; criativo que não existe.
  número        todo número de resultado (%, leads, contratos, "1 em cada N", R$) precisa existir nos dados do cliente; "9 contratos
                em 84 leads" precisa ser de uma linha só, e "63% conversaram" precisa ser a porcentagem dessa etapa. Só estes a
                equipe pode confirmar na tela (lista `numeros`): às vezes ela sabe algo que os dados não têm.
  dado do Meta  custo, alcance, clique, frequência, desgaste, leilão: não temos enquanto a conta não estiver conectada.
  pessoa        telefone, CPF, e-mail.
  anúncio       frase sugerida que a OAB ou o Meta não aceitam (oab.py): promessa, valor, afirmar a condição de quem lê.
Um "aviso" não barra: aparece para quem revisa.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.relatorio_pdf.trafego import oab
from app.relatorio_pdf.trafego.calculo import COBERTURA_BOA, DIAS_PARA_CONDENAR, MIN_CONDENAR, MIN_VOLUME, cartoes, na_triagem, pct, pontos_de_atencao
from app.relatorio_pdf.trafego.motivos import simples

MIN_AJUSTES, MAX_AJUSTES = 4, 6
# campo -> máximo de letras (o que cabe na página sem encolher a letra)
LIMITES = {
    "resumo": {"funcionou": 210, "travou": 210, "proximo": 210},
    "criativo": {"leitura": 240, "por_que": 280, "fazer": 220},
    "leads": {"texto": 280, "achado": 240},
    "publico": {"texto": 240, "achado": 220},
    "ponto": {"titulo": 80, "texto": 240},
    "novo": {"assunto": 60, "formato": 70, "gancho": 130, "mensagem": 130, "passo": 200, "por_que": 200},
    "ajuste": {"acao": 90, "porque": 230, "como": 280, "quem": 40, "prazo": 40, "medir": 130},
    "retro": {"ajuste": 100, "texto": 200},
    "mensagem": 700,
}
SITUACOES_RETRO = {"feito": "Feito", "em_parte": "Em parte", "nao_feito": "Não feito", "sem_dado": "Sem como medir"}

_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"
_META = re.compile(r"\b(ctr|cpm|cpl|cpa|cpc|roas|roi|custo por (lead|contrato|clique|mil)|alcance de|impress(ao|oes)|frequencia de|taxa de clique|cliques? (no|do) anuncio"
                   r"|visualizac(ao|oes)|curtidas?|seguidores|thruplay|hook rate|hold rate|taxa de retencao)\b")
# Só o Gerenciador do Meta mostra; escrever isso sem a conta conectada é adivinhar.
_ADIVINHA = re.compile(r"\bfadiga|saturad[oa]|saturacao|leilao|algoritmo|aprendizado limitado|parou de entregar|entrega caiu|alcance caiu"
                       r"|(mais|muito) (barat|car)[oa]s?\b|desperdic|\blucro|deu prejuizo|retorno sobre o investimento|concorrencia aumentou")
_PESSOA = re.compile(r"\(?\b\d{2}\)?[\s.-]?9?\d{4}[\s.-]?\d{4}\b|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b|[\w.]+@[\w.]+\.\w+")


def _folhas(d: Any, saida: set[float]) -> None:
    """Todo número guardado nos dados."""
    if isinstance(d, dict):
        for k, v in d.items():
            if k not in ("ids", "links", "links_por_id", "texto", "nome", "chave", "versao", "gerado_em", "chances", "por_dia"):
                _folhas(v, saida)
    elif isinstance(d, (list, tuple)):
        for v in d:
            _folhas(v, saida)
    elif isinstance(d, (int, float)) and not isinstance(d, bool):
        saida.add(round(float(d), 1))


@dataclass
class Numeros:
    """O que o texto pode citar. `pares`: "9 contratos em 84 leads" só passa se os dois números forem do mesmo recorte."""
    tudo: set[float] = field(default_factory=set)
    pct: set[float] = field(default_factory=set)
    pares: set[tuple[int, int]] = field(default_factory=set)
    contratos: set[float] = field(default_factory=set)
    # etapa -> as porcentagens dela em alguma linha: "63% conversaram" não pode ser a de quem tinha o perfil
    etapas: dict[str, set[float]] = field(default_factory=lambda: {"conversaram": set(), "qualificados": set(), "contratos": set()})
    pares_da_etapa: dict[str, set[tuple[int, int]]] = field(default_factory=lambda: {"conversaram": set(), "qualificados": set(), "contratos": set()})

    def par(self, a: float | None, b: float | None, todo: bool = False) -> None:
        """`a` de `b`. Porcentagem só de grupo com MIN_VOLUME ou mais: com 3 leads, 33% não quer dizer nada."""
        if a is not None and b and 0 <= a <= b:
            self.pares.add((int(a), int(b)))
            self.tudo |= {float(a), float(b)}
            if b >= MIN_VOLUME or todo:
                self.pct |= _jeitos(pct(a, b)) | _jeitos(pct(b - a, b))


def _jeitos(v: float | None) -> set[float]:
    """A porcentagem com uma casa e arredondada."""
    return set() if v is None else {v, float(round(v)), float(int(v))}


def _linha(s: Numeros, x: dict[str, Any] | None, total: dict[str, Any]) -> None:
    """Um recorte (criativo, assunto, dia, estado...) e as contas que cabem nele."""
    if not x or not x.get("leads"):
        return
    todo = x is total
    n, v, q, k = (x.get(c) for c in ("leads", "conversaram", "qualificados", "contratos"))
    for etapa, campo in (("conversaram", "conversa_pct"), ("qualificados", "qualificacao_pct"), ("contratos", "conversao")):
        if n >= MIN_VOLUME or todo:
            s.etapas[etapa] |= _jeitos(x.get(campo))
            s.pct |= _jeitos(x.get(campo))
    if k is not None:
        s.pares_da_etapa["contratos"] |= {(k, n), (k, total["contratos"])}
    if v is None or q is None:                       # "os outros anúncios" só trazem leads, contratos e as porcentagens
        s.par(k, n)
        s.contratos.add(float(k or 0))
        return
    for a, b in ((v, n), (q, n), (k, n), (q, v), (k, v), (k, q), (n - v, n), (n - q, n), (n - k, n), (q - k, q), (x.get("desqualificados"), n), (x.get("gerados"), n),
                 (k, x.get("gerados")), (n, total["leads"]), (v, total["conversaram"]), (q, total["qualificados"]), (k, total["contratos"])):
        s.par(a, b, todo)
    s.contratos |= {float(k), float(x.get("contratos_hoje") or k), float(total["contratos"] - k)}
    # as somas não vêm com a porcentagem pronta, e "18% dos que tinham o perfil assinaram" é de uma etapa para a outra
    for etapa, parte, de in (("conversaram", v, n), ("qualificados", q, n), ("contratos", k, n), ("contratos", k, q), ("contratos", k, v), ("qualificados", q, v)):
        s.pares_da_etapa[etapa].add((parte, de))
        if de >= MIN_VOLUME or todo:
            s.etapas[etapa] |= _jeitos(pct(parte, de))
    if k:
        s.tudo |= {float(round(n / k)), float(round(q / k)) if q else 0.0}
    falta = MIN_CONDENAR - ((x.get("acumulado") or {}).get("leads") or n)
    s.tudo |= {float(n - v), float(n - k), float(q - k), float(MIN_CONDENAR - n), float(falta)}
    if total.get("conversao") and x.get("conversao"):
        vezes = x["conversao"] / total["conversao"]
        s.tudo |= {round(vezes, 1), float(round(vezes))}
    grupos, nos_motivos = x.get("grupos") or {}, x.get("motivos") or []
    for g in grupos.values():
        s.par(g, n, todo)
        s.tudo.add(float(round(10 * g / n)))
    for i, m in enumerate(nos_motivos):
        s.par(m["n"], n, todo)
        s.par(m["n"], grupos.get(m["grupo"]))
        s.tudo.add(float(round(10 * m["n"] / n)))
        for outro in nos_motivos[i + 1:]:
            s.par(m["n"] + outro["n"], n, todo)


def permitidos(d: dict[str, Any], criativo: dict[str, Any] | None = None) -> Numeros:
    """Os números que o texto pode citar. Com `criativo`, só os dele e os gerais (não os de outro criativo)."""
    t, s = d["total"], Numeros()
    # um criativo não tem horário nem estado: o texto dele só cita os números dele, os do assunto dele e os do total
    _folhas({k: d.get(k) for k in ("total", "dias", "n_anuncios", "resposta_s")} if criativo else {k: v for k, v in d.items() if k != "criativos"}, s.tudo)
    _folhas(criativo or d["criativos"], s.tudo)
    s.tudo |= {float(round(v)) for v in s.tudo} | {float(MIN_VOLUME), float(MIN_CONDENAR)}
    recortes = [t]
    if criativo:
        recortes += [g for g in d["ganchos"] if g["nome"] == criativo["gancho"]]
    else:
        recortes += [d.get("anterior"), *((d.get("costume") or {}).get("blocos") or [])]
        for campo in ("ganchos", "plataformas", "faixas", "estados", "produtos", "serie"):
            recortes += d[campo]
        s.pct |= _jeitos(d.get("cobertura_pct"))
    do_texto = [criativo] if criativo else d["criativos"]
    for c in do_texto:
        recortes += [c, c.get("outros"), c.get("acumulado")]
    if not criativo:
        # somas de criativos com a mesma situação ou assunto: "os 8 que deram resultado somam 197 leads e 16 contratos"
        for campo in ("situacao", "gancho"):
            for valor in {c[campo] for c in d["criativos"]}:
                grupo = [c for c in d["criativos"] if c[campo] == valor]
                recortes.append({k: sum(c[k] for c in grupo) for k in ("leads", "conversaram", "qualificados", "contratos")})
                s.tudo.add(float(sum(c["anuncios"] for c in grupo)))
                s.par(len(grupo), len(d["criativos"]))
        for n in (len(d["criativos"]), d.get("n_anuncios") or len(d["criativos"])):
            s.par(sum(bool(c["contratos"]) for c in d["criativos"]), n)
            s.par(sum(c["leads"] >= MIN_VOLUME for c in d["criativos"]), n)
        # noite contra manhã e tarde; os dois últimos dias contra os outros
        recortes.append({k: sum(f[k] for f in d["faixas"][1:3]) for k in ("leads", "conversaram", "qualificados", "contratos")})
        if len(d["serie"]) > 3:
            recortes += [{k: sum(x[k] for x in parte) for k in ("leads", "conversaram", "qualificados", "contratos")} for parte in (d["serie"][:-2], d["serie"][-2:])]
    for x in recortes:
        _linha(s, x, t)
    if criativo:
        return s
    for p in d["perfil"]:
        for i in p["itens"]:
            s.par(i["n"], p["respostas"])
            s.par(i["contratos"], i["n"])
            s.pares_da_etapa["contratos"] |= {(i["contratos"], i["n"]), (i["contratos"], p["assinaram"]), (i["contratos"], t["contratos"])}
            s.par(i["contratos"], p["assinaram"])
            s.par(i["contratos"], t["contratos"])
            s.contratos.add(float(i["contratos"]))
            s.etapas["contratos"] |= _jeitos(pct(i["contratos"], i["n"]))
        s.par(p["respostas"], t["leads"])
        s.par(p["assinaram"], p["respostas"])
    s.par(na_triagem(t), t["leads"], True)
    for c in pontos_de_atencao(d):
        s.par(c["parados"], c["leads"], True)
    if quiz := d.get("inlead"):
        for x in (quiz["total"], *quiz["anuncios"], *quiz["posicoes"]):
            _linha(s, x, quiz["total"])
    ass, todos = d["assinados_periodo"], d["todos"]
    for v in ass.values():
        s.par(v, ass["total"])
        s.pares_da_etapa["contratos"].add((v, ass["total"]))
        s.contratos.add(float(v))
    for v in (todos["quiz"], todos["sem_anuncio"], t["leads"]):
        s.par(v, todos["leads"])
    s.par(d.get("recentes"), t["leads"])
    if costume := d.get("costume"):
        s.contratos |= {float(v) for v in costume["normal"]} | {float(costume["contratos"]), float(round(costume["contratos"]))}
    if inv := d.get("investimento"):
        s.tudo |= {round(float(inv), 2), float(round(inv))}
        for q in ("leads", "qualificados", "contratos"):
            if t[q]:
                s.tudo |= {round(inv / t[q], 2), float(round(inv / t[q]))}
    if d.get("resposta_s"):
        s.tudo.add(float(round(d["resposta_s"] / 60)))
    return s


# Número seguido destas palavras fala de tempo ou de tarefa, não de resultado: "3 segundos", "2 variações", "até terça".
_TAREFA = re.compile(r"(h|horas?|min|minutos?|s|seg|segundos?|dias?|semanas?|mes(es)?|anos?|x|vezes|ou \d|a \d|e \d+ ?h|variac|vers(ao|oes)|vide|criativos? nov|criativos? por|aberturas?"
                     r"|opc|perguntas?|frases?|exemplos?|passos?|testes?|conjuntos?|salarios?|linhas?|primeir|por (dia|semana)|horario|pessoas? (da|do) equipe|palavras?|cenas?)")


_ETAPA = [("conversaram", r"(ja )?(conversaram|continuaram|continuou|responderam|voltaram a (escrever|falar))"),
          ("qualificados", r"(ja )?(com|tem|tinham|tinha|tiveram) (o )?perfil|((e|sao|era|eram|foi|foram|forem) )?qualificad|se qualificaram|passaram da qualificacao"),
          ("contratos", r"(ja )?(assinaram|assinou|viraram contrato|virou contrato|fecharam|de conversao)")]


def _limpar(texto: str) -> str:
    """Sem datas, "de cada 10", nome de anúncio entre aspas e número de lei: nada disso é resultado."""
    t = re.sub(r"\b\d{1,2}/\d{1,2}(/\d{2,4})?\b", " ", texto)
    t = re.sub(r"\b(de|em|para) cada (10|100)\b", " ", t, flags=re.I)            # "de cada 10 leads, 6 pararam": confere o 6
    t = re.sub(r"“[^”]*”|\"[^\"]*\"", " ", t)                                   # nome do anúncio pode ter número
    return re.sub(r"\b(provimento|artigo|art\.?|lei)\s*(n[ºo.]*\s*)?[\d./-]+", " ", t, flags=re.I)


def _valor(escrito: str) -> float:
    return float(escrito.replace(".", "").replace(",", "."))


def numeros_errados(texto: str, s: Numeros) -> list[str]:
    """O que o texto afirma e os dados não mostram, um motivo por número. Datas, prazos e quantidades de tarefa ("2 variações",
    "3 segundos") não são resultado e ficam de fora."""
    t, erros = _limpar(texto), []
    for m in re.finditer(rf"(R\$\s*)?({_NUM})(\s*%)?", t):
        resto, v = simples(t[m.end():m.end() + 40]).lstrip(), _valor(m.group(2))
        escrito = m.group(0).strip()
        if m.group(3):
            etapa = next((nome for nome, padrao in _ETAPA if re.match(padrao, resto)), None)
            if v not in (s.etapas[etapa] if etapa else s.pct):
                erros.append(f"{escrito} não é a porcentagem de {'nenhum recorte' if not etapa else {'conversaram': 'quem conversou', 'qualificados': 'quem é qualificado', 'contratos': 'quem assinou'}[etapa]} nos dados")
            continue
        if not m.group(1) and _TAREFA.match(resto):
            continue
        if round(v, 1) not in s.tudo and round(v, 2) not in s.tudo:
            erros.append(f"o número {escrito} não está nos dados")
        elif re.match(r"(novos? )?contratos?\b", resto) and not m.group(1) and v not in s.contratos:
            erros.append(f"{escrito} contratos: nenhum recorte tem esse número de contratos")
    # "9 contratos em 84 leads", "12 dos 40 leads têm o perfil": os dois números precisam ser do mesmo recorte, e da etapa dita
    for m in re.finditer(rf"({_NUM})(?!\s*%)\s+((?:[a-zà-ú]+\s+){{0,2}}?)(?:em|de|dos|das|entre os|entre)\s+(?:os\s+|as\s+)?({_NUM})(?!\s*%)", t):
        a, b = _valor(m.group(1)), _valor(m.group(3))
        antes, depois = simples(t[max(0, m.start() - 4):m.start()]), simples(t[m.end():m.end() + 44]).lstrip()
        if antes.endswith("r$") or _TAREFA.match(depois) or _TAREFA.match(simples(t[m.end(1):m.end(1) + 34]).lstrip()) or "," in m.group(1) + m.group(3):
            continue
        # quem é contado: "9 contratos em 84", "12 dos 40 leads têm o perfil"; em "5 dos 27 com perfil assinaram", o que vale é o verbo
        quem = simples(m.group(2)) if re.match(r"contrato|com perfil|qualificad", simples(m.group(2))) else re.sub(
            r"^(leads? ?|pessoas ?)?(com perfil ?|qualificados? ?|que (conversaram|continuaram|tinham o perfil|eram qualificados) ?)?", "", depois)
        etapa = "contratos" if quem.startswith("contrato") else next((nome for nome, padrao in _ETAPA if re.match(padrao, quem)), None)
        if (int(a), int(b)) not in (s.pares_da_etapa[etapa] if etapa else s.pares) and not any(f"{x} " in e for x in (m.group(1), m.group(3)) for e in erros):
            erros.append(f"“{t[m.start():m.end()].strip()}” não bate com nenhum recorte dos dados")
    return erros


def conferir(d: dict[str, Any], a: Any) -> dict[str, list[str]]:
    """{'problemas': [...], 'avisos': [...], 'numeros': [...]}: só entra no relatório com `problemas` vazio."""
    erros: list[str] = []
    avisos: list[str] = []
    numeros: list[str] = []
    if not isinstance(a, dict):
        return {"problemas": ["a análise não é um objeto JSON"], "avisos": [], "numeros": []}
    gerais = permitidos(d)
    por_chave = {c["chave"]: c for c in d["criativos"]}
    atuais = " | ".join(simples(f"{c['nome']} {c['texto']}") for c in d["criativos"])

    def texto(valor: Any, onde: str, maximo: int, nums: Numeros | None = gerais, obrigatorio: bool = True, anuncio: bool = False) -> None:
        if valor is not None and not isinstance(valor, str):
            erros.append(f"{onde}: tem de ser um texto só")
            return
        if not valor or not valor.strip():
            if obrigatorio:
                erros.append(f"{onde}: está vazio")
            return
        if len(valor) > maximo:
            erros.append(f"{onde}: {len(valor)} letras, cabem {maximo}")
        limpo = simples(valor)
        if m := _PESSOA.search(valor):
            erros.append(f"{onde}: tem dado de pessoa ({m.group(0)[:6]}…)")
        if (m := _META.search(limpo)) and not (d.get("investimento") and m.group(0).startswith("custo por")):
            if re.search(r"\d", limpo[m.start():m.end() + 25]):
                erros.append(f"{onde}: cita “{m.group(0)}” com número, e a conta do Meta não está conectada")
            elif nums is not None:
                avisos.append(f"{onde}: cita “{m.group(0)}”, que não está neste relatório")
        if (m := _ADIVINHA.search(limpo)) and not d.get("investimento"):
            erros.append(f"{onde}: “{m.group(0)}” só dá para dizer com a conta do Meta conectada")
        # texto de anúncio vai inteiro no filtro; no "o que fazer", só a frase sugerida (entre aspas, e que não seja de um anúncio atual)
        citadas = [x for x in re.findall(r"“([^”]+)”", valor) if simples(x.rstrip("…. ")) not in atuais] if onde.endswith((".fazer", ".como")) else []
        if onde.endswith((".gancho", ".mensagem")) and anuncio and re.search(r"R\$|\bmil reais\b", valor):
            erros.append(f"{onde}: valor em dinheiro não abre anúncio de advogado (a OAB trata como captação)")
        achados = [x for t in ([valor] if anuncio else citadas) for x in oab.validar(t)] + oab.validar(valor, "tudo")
        if ".roteiro[" in onde:
            achados = [x for x in achados + oab.validar(valor, "imagem") if x[0] == oab.BARRA]
        for nivel, codigo, trecho in achados:
            (erros if nivel == oab.BARRA else avisos).append(f"{onde}: “{trecho}” em anúncio de advogado: {oab.motivo(codigo)}")
        if nums is not None:
            de_numero = [f"{onde}: {x}" for x in numeros_errados(valor, nums)]
            numeros.extend(de_numero)
            erros.extend(de_numero)
        if "—" in valor:
            avisos.append(f"{onde}: tem travessão; prefira ponto ou dois-pontos")

    def lista(valor: Any, onde: str, minimo: int, maximo: int) -> list[Any]:
        if not isinstance(valor, list):
            erros.append(f"{onde}: falta a lista")
            return []
        if not minimo <= len(valor) <= maximo:
            erros.append(f"{onde}: são {len(valor)}, precisa de {minimo} a {maximo}")
        return valor[:maximo]

    def campos(item: Any, onde: str, limites: dict[str, int], *, nums: Numeros | None = gerais, livres: tuple[str, ...] = (),
               anuncio: tuple[str, ...] = (), opcionais: tuple[str, ...] = ()) -> None:
        if not isinstance(item, dict):
            erros.append(f"{onde}: não é um objeto")
            return
        for campo, maximo in limites.items():
            texto(item.get(campo), f"{onde}.{campo}", maximo, None if campo in livres else nums, campo not in opcionais, campo in anuncio)

    campos(a.get("resumo"), "resumo", LIMITES["resumo"])
    texto(a.get("mensagem"), "mensagem", LIMITES["mensagem"], obrigatorio=False)

    cr = a.get("criativos")
    if not isinstance(cr, dict):
        erros.append("criativos: falta o objeto")
        cr = {}
    for chave, item in cr.items():
        if chave not in por_chave:
            erros.append(f"criativos.{chave}: esse criativo não existe nos dados")
            continue
        campos(item, f"criativos.{chave}", LIMITES["criativo"], nums=permitidos(d, por_chave[chave]), opcionais=("leitura",))
    for c in (c for grupo in cartoes(d["criativos"]) for c in grupo):
        if c["chave"] not in cr:
            erros.append(f"criativos.{c['chave']}: falta analisar “{c['nome'][:50]}” ({c['leads']} leads)")

    for bloco in ("leads", "publico"):
        item = a.get(bloco)
        if not isinstance(item, dict):
            erros.append(f"{bloco}: falta o objeto")
            continue
        sem_dado = bloco == "publico" and not d["perfil"]
        texto(item.get("texto"), f"{bloco}.texto", LIMITES[bloco]["texto"], obrigatorio=not sem_dado)
        for i, x in enumerate(lista(item.get("achados"), f"{bloco}.achados", 0 if sem_dado or d["total"]["leads"] < 20 else 1, 4)):
            texto(x, f"{bloco}.achados[{i}]", LIMITES[bloco]["achado"])

    for i, x in enumerate(lista(a.get("pontos_fortes"), "pontos_fortes", 0, 5)):
        campos(x, f"pontos_fortes[{i}]", LIMITES["ponto"])

    for i, x in enumerate(lista(a.get("novos_criativos"), "novos_criativos", 1, 3)):
        onde, lim = f"novos_criativos[{i}]", LIMITES["novo"]
        campos(x, onde, {k: lim[k] for k in ("assunto", "formato", "gancho", "mensagem", "por_que")}, livres=("formato", "gancho", "assunto", "mensagem"),
               anuncio=("gancho", "mensagem"), opcionais=("mensagem",))
        for j, passo in enumerate(lista(x.get("roteiro") if isinstance(x, dict) else None, f"{onde}.roteiro", 3, 5)):
            texto(passo, f"{onde}.roteiro[{j}]", lim["passo"], None, anuncio=True)

    vistos: set[str] = set()
    for i, x in enumerate(lista(a.get("ajustes"), "ajustes", MIN_AJUSTES, MAX_AJUSTES)):
        campos(x, f"ajustes[{i}]", LIMITES["ajuste"], livres=("como", "prazo", "quem", "medir"))
        if isinstance(x, dict) and isinstance(x.get("acao"), str):
            if (igual := simples(x["acao"])) in vistos:
                erros.append(f"ajustes[{i}]: repete outro ajuste")
            vistos.add(igual)
            if isinstance(x.get("porque"), str) and not re.search(r"\d", x["porque"]):
                avisos.append(f"ajustes[{i}].porque: não traz nenhum número do cliente")
    donos = [simples(x.get("quem")) for x in a.get("ajustes") or [] if isinstance(x, dict)]
    for dono in {x for x in donos if donos.count(x) > 5}:
        avisos.append(f"ajustes: {donos.count(dono)} são para a mesma pessoa ({dono}); com mais de 5, poucos são feitos")

    acoes = [x for x in a.get("ajustes") or [] if isinstance(x, dict)]
    escrito = simples(" ".join(str(x.get(k) or "") for x in acoes for k in ("acao", "porque", "como")) + " " + " ".join(str(v) for v in (a.get("resumo") or {}).values() if isinstance(a.get("resumo"), dict)))
    if (q := d.get("queda")) and not re.search(r"cair|caiu|queda|menos leads", escrito):
        avisos.append(f"os leads caíram de {q['antes']} para {q['depois']} por dia desde {q['desde']}, e nem o resumo nem os ajustes falam disso")
    if (d.get("cobertura_pct") or 0) < COBERTURA_BOA and d["todos"]["sem_anuncio"] >= 5 and not re.search(r"identificad|sem anuncio|de onde ve", escrito):
        avisos.append(f"{d['todos']['sem_anuncio']} leads chegaram sem anúncio identificado, e nenhum ajuste cuida disso")
    for c in d["criativos"]:
        irmaos = [x for x in d["criativos"] if simples(x["nome"])[:30] == simples(c["nome"])[:30]]
        if max(x.get("dias_no_ar", 99) for x in irmaos) < DIAS_PARA_CONDENAR and any(simples(c["nome"])[:30] in simples(x.get("acao") or "") and re.search(r"trocar|deslig|paus|no lugar", simples(x.get("acao") or "")) for x in acoes):
            avisos.append(f"“{c['nome'][:50]}” está há {c['dias_no_ar']} dias no ar: cedo para trocar ou desligar")

    if a.get("retrospectiva"):
        for i, x in enumerate(lista(a["retrospectiva"], "retrospectiva", 0, 5)):
            campos(x, f"retrospectiva[{i}]", LIMITES["retro"])
            if isinstance(x, dict) and x.get("situacao") not in SITUACOES_RETRO:
                erros.append(f"retrospectiva[{i}].situacao: use {', '.join(SITUACOES_RETRO)}")
    # número que a equipe confirmou na tela ("eu sei de onde veio") não volta a barrar; o resto não se confirma
    confirmados = set(a.get("confirmado") or []) & set(numeros)
    return {"problemas": [x for x in dict.fromkeys(erros) if x not in confirmados], "avisos": list(dict.fromkeys(avisos)), "numeros": list(dict.fromkeys(numeros))}
