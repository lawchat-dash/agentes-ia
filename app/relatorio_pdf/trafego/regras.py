"""Relatório de tráfego: os textos por regra, sem IA. É o que o relatório traz assim que os números ficam prontos; depois o
Claude lê os criativos e as conversas e troca estes textos por uma análise de verdade (mesmo formato, ver conferencia.py).

Regras da casa, tiradas da pesquisa de 27/12 (.claude/skills/relatorio-trafego/conhecimento):
  - todo texto sai de um número do próprio cliente, e a comparação é com os outros anúncios dele;
  - sem o gasto não existe caro, barato nem "aumente a verba": o ajuste manda olhar o Gerenciador antes;
  - o motivo de perda mais comum diz qual condição faltou no anúncio;
  - o que está mais perto do contrato vem primeiro, e no máximo 3 ajustes mexem em anúncio;
  - plataforma, hora e estado são pista, nunca causa;
  - no que converte não se mexe: o relatório não pede troca de frase, valor ou título de anúncio que traz contrato (dono, 28/12);
  - texto de anúncio NOVO só informa (Provimento 205/2021 da OAB) e não afirma nada sobre quem lê (regra do Meta).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from app.relatorio_pdf.trafego import ideias
from app.relatorio_pdf.trafego.motivos import simples
from app.relatorio_pdf.trafego.calculo import (CERTEZA, COBERTURA_BOA, CONVERSAO_NENHUMA, DIAS_PARA_CONDENAR, MIN_COMPARACAO, MIN_CONDENAR, MIN_VOLUME, VOLUME_ALTO, cartoes, na_triagem,
                                               chance_maior, curto, num, pc, pct, plural)

GESTOR, EQUIPE, ESCRITORIO = "Gestor de tráfego", "Equipe do escritório", "Escritório"
MAX_POR_PESSOA, MAX_AJUSTES = 5, 6


def _achar(itens: list[dict[str, Any]], valor: str, campo: str = "codigo") -> dict[str, Any]:
    return next((i for i in itens if i[campo] == valor), {"n": 0, "pct": 0, "contratos": 0})


def _n(d: dict[str, Any], codigo: str) -> int:
    return _achar(d["motivos"], codigo)["n"]


def beneficio(d: dict[str, Any], c: dict[str, Any] | None = None) -> str:
    """aa | bpc | maternidade | aposentadoria: o que o anúncio oferece; na dúvida, o atendimento que mais recebeu leads."""
    if c and c.get("beneficio"):
        return c["beneficio"]
    nome = (d["produtos"][0]["nome"] if d["produtos"] else "").lower()
    return "bpc" if "bpc" in nome else "maternidade" if "matern" in nome else "aposentadoria" if "aposentad" in nome else "aa"


_CONDICAO = {"aa": "acidente, limitação que ficou e carteira assinada na época", "bpc": "laudo e renda baixa por pessoa da casa",
             "maternidade": "ligação com o INSS na data do parto", "aposentadoria": "tempo de contribuição e idade"}
# cada condição e como saber se o anúncio já fala dela
_CONDICOES = {"aa": (("acidente", r"acident"), ("a limitação que ficou", r"sequel|limita"), ("carteira assinada na época", r"carteira|registrad|\bclt\b")),
              "bpc": (("laudo", r"laudo"), ("renda baixa por pessoa da casa", r"renda")),
              "maternidade": (("ligação com o INSS na data do parto", r"\binss\b|carteira|contribu"),),
              "aposentadoria": (("tempo de contribuição", r"contribu"), ("idade", r"idade|anos"))}
_MENSAGEM = {"aa": "Vi o vídeo do acidente. Quero saber se serve para mim.", "bpc": "Vi o vídeo do BPC. Quero saber se serve para mim.",
             "maternidade": "Vi o vídeo do salário-maternidade. Quero saber se serve para mim.", "aposentadoria": "Vi o vídeo da aposentadoria. Quero saber se serve para mim."}
# motivo de perda que o anúncio ajuda a evitar -> o que escrever nele
_FILTRO = {
    "ja_recebe_aa": "dizer que é para quem nunca pediu ou teve o pedido negado",
    "ja_recebe": "dizer que é para quem ainda não se aposentou e mostrar alguém trabalhando",
    "sem_acidente": "dizer “acidente” na primeira frase e mostrar a cena; doença fica para outro anúncio",
    "sem_sequela": "começar pela limitação do dia a dia, e não só pelo acidente",
    "sem_inss": "escrever “com carteira assinada na época” na arte e na primeira frase",
    "renda": "dizer “renda baixa por pessoa da casa” junto com o laudo",
    "outro_beneficio": "dizer o nome do benefício e falar de um só por anúncio",
    "tem_advogado": "dizer que é para quem ainda vai fazer o pedido",
}
_FILTRO_BPC = {"ja_recebe": "dizer que é para quem ainda não recebe nenhum benefício"}


def _miudo(nome: str) -> str:
    """O nome do motivo no meio da frase: só a primeira letra desce ("Sem cobertura do INSS" -> "sem cobertura do INSS")."""
    return nome if nome[1:2].isupper() else nome[:1].lower() + nome[1:]


def _dizer(c: dict[str, Any], tipo: str) -> str:
    """O que o anúncio novo precisa dizer: só a condição que o atual não diz."""
    texto = simples(f"{c['nome']} {c['texto']}")
    faltam = [nome for nome, padrao in _CONDICOES[tipo] if not re.search(padrao, texto)]
    if not faltam:
        return "abrir com uma cena do dia a dia de quem tem o caso, e não com a lista de condições"
    return f"dizer na primeira frase o que falta neste ({' e '.join(faltam) if len(faltam) < 3 else ', '.join(faltam[:-1]) + ' e ' + faltam[-1]})"


def _prazo(d: dict[str, Any], dia_da_semana: int) -> str:
    """O próximo dia útil pedido, com a data: "Terça, 29/12". O relatório sai no sábado."""
    base = max(date.fromisoformat(d["gerado_em"][:10]), date.fromisoformat(d["ate"]) + timedelta(days=1))
    quando = base + timedelta(days=(dia_da_semana - base.weekday()) % 7 or 7)
    if f"{quando:%d/%m}" in ("25/12", "01/01"):
        quando -= timedelta(days=1)
    return f"{('Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo')[quando.weekday()]}, {quando:%d/%m}"


def _filtro(codigo: str, tipo: str) -> str | None:
    return (_FILTRO_BPC.get(codigo) if tipo == "bpc" else None) or _FILTRO.get(codigo)


def _motivo_de_fora(x: dict[str, Any]) -> dict[str, Any] | None:
    """O motivo que mais fez gente não se qualificar e que o anúncio ajuda a evitar, quando é claro: 3 pessoas ou mais e pelo
    menos 1 de cada 3 das que saíram."""
    fora = [m for m in x["motivos"] if m["codigo"] in _FILTRO]
    maior = max(fora, key=lambda m: m["n"], default=None)
    return maior if maior and maior["n"] >= 3 and maior["n"] >= x["grupos"]["fora"] / 3 else None


def _conserto(d: dict[str, Any], c: dict[str, Any]) -> tuple[str, str]:
    """(o que o número mostra, o que escrever no anúncio novo) para o criativo que não está convertendo."""
    n, tipo, so_abriu, motivo = c["leads"], beneficio(d, c), pct(_n(c, "so_abriu"), c["leads"]) or 0, _motivo_de_fora(c)
    condicao = _dizer(c, tipo)
    if so_abriu >= 45:
        return (f"{pc(so_abriu)} mandaram só a primeira mensagem. Chama a atenção de muita gente, mas de pouca gente com o caso: "
                f"{plural(c['qualificados'], 'qualificado', 'qualificados')} em {n}."), condicao
    if motivo:
        return (f"O motivo que mais tirou gente: {_miudo(motivo['nome'])} ({motivo['n']} de {c['grupos']['fora']} não qualificados). "
                "O anúncio não avisa essa condição."), _filtro(motivo["codigo"], tipo) or condicao
    o = c["outros"]
    return (f"{pc(c['conversa_pct'])} continuaram a conversa" + (f", contra {pc(o['conversa_pct'])} nos outros" if o else "")
            + f". {plural(c['qualificados'], 'lead era qualificado', 'leads eram qualificados')}."), condicao


# ------------------------------------------------------------------ criativo por criativo
def _nos_feriados(d: dict[str, Any], c: dict[str, Any]) -> int:
    return sum(n for dia, n in c["por_dia"].items() if f"{dia[8:10]}/{dia[5:7]}" in d["feriados"])


def _qualifica_pouco(c: dict[str, Any]) -> bool:
    """Traz muita gente e menos da metade dos qualificados que os outros trazem."""
    return bool(c["outros"]) and c["leads"] >= MIN_CONDENAR and (c["qualificacao_pct"] or 0) < 0.5 * (c["outros"]["qualificacao_pct"] or 0)


def _acumulado(c: dict[str, Any]) -> str:
    a = c["acumulado"]
    return f" Em 4 semanas, {plural(a['contratos'], 'contrato', 'contratos')} em {a['leads']} leads." if a else ""


def _criativo(d: dict[str, Any], c: dict[str, Any]) -> dict[str, str]:
    n, q, o, contratos = c["leads"], c["qualificados"], c["outros"], plural(c["contratos"], "contrato", "contratos")
    quali = (f"O único lead {'é' if q else 'não era'} qualificado" if n == 1 else f"{q} dos {n} leads {'é qualificado' if q == 1 else 'são qualificados'}" if q else f"Nenhum dos {n} leads era qualificado") + (
        f" ({pc(c['qualificacao_pct'])}); nos outros anúncios, {pc(o['qualificacao_pct'])}" if o and n >= MIN_CONDENAR else "")
    if c["situacao"] == "resultado":
        por_que = f"{contratos[0].upper()}{contratos[1:]} em {n} leads" + (f", contra {o['contratos']} em {o['leads']} nos outros anúncios. " if o else ". ") + f"{quali}."
        if c.get("outro_beneficio"):
            por_que += " Atenção: quase todos os outros falam de outro benefício."
        if c["chances"]["conversaram"] >= CERTEZA and o:
            por_que += f" {pc(c['conversa_pct'])} continuaram a conversa, contra {pc(o['conversa_pct'])}."
        fazer = ("Ver no Gerenciador que parte da verba ele recebe e subir aos poucos, com 7 dias entre um aumento e outro. Gravar 2 versões com outra pessoa e outra cena."
                 if c["confirmado"] else "Manter no ar sem editar e gravar 2 versões com outra pessoa e outra cena.")
    elif c["situacao"] == "sem_retorno":
        por_que, filtro = _conserto(d, c)
        fazer = f"Criar um anúncio novo e {filtro}." + (f" O mesmo texto roda em {c['anuncios']} anúncios: deixar um só." if c["anuncios"] >= 3 else "")
    elif c["dias_no_ar"] < DIAS_PARA_CONDENAR and n >= MIN_CONDENAR and c["situacao"] != "promissor":
        dia = c["desde"]
        por_que = f"Primeiro lead em {dia[8:10]}/{dia[5:7]}, e {'o começo está fraco' if _qualifica_pouco(c) else 'ainda é cedo para julgar'}. {quali}." + (" Boa parte chegou no feriado." if _nos_feriados(d, c) >= 0.4 * n else "")
        fazer = (f"Analisar no Gerenciador o público e quanto ele já gastou. Se completar {DIAS_PARA_CONDENAR} dias com tão pouco lead qualificado, pausar." if _qualifica_pouco(c) else
                 f"Não editar nem desligar ainda. Decidir quando ele completar {DIAS_PARA_CONDENAR} dias no ar.")
    elif c["situacao"] == "trouxe":
        pouco = (c["acumulado"] or c)["leads"] < MIN_CONDENAR
        por_que = (f"{quali}. Com {plural(n, 'lead', 'leads')}, ainda é pouco para saber se ele é bom." if pouco else
                   f"{quali}. " + ("É o único criativo com bastante gente no período." if not o else "Por enquanto está parecido com os outros." if c["chances"]["pontos"] < 0.85 else "Está indo melhor que os outros."))
        fazer = ("Manter no ar e colocar outros criativos ao lado: sozinho, não há com o que comparar." if len(d["criativos"]) == 1 or not o and n >= MIN_CONDENAR else
                 f"Deixar rodando até {MIN_CONDENAR} leads. Verificar no Gerenciador se ele está recebendo verba ou se outro anúncio fica com tudo." if pouco else
                 "Manter como está, sem mexer no título nem no vídeo. Verificar quanto gasta por dia e subir a verba aos poucos." if c["chances"]["pontos"] >= 0.85 and c["contratos"] >= 3 else
                 "Manter no ar sem editar e comparar de novo na próxima semana.")
    elif c["situacao"] == "promissor":
        por_que = f"Ainda sem contrato no período, mas traz gente com o caso: {quali}."
        fazer = "Manter mais uma semana e dar prioridade no retorno a quem já ouviu a proposta."
    else:
        por_que = f"{quali}."
        falta = MIN_CONDENAR - (c["acumulado"] or c)["leads"]
        por_dia = c["leads"] / max(1, min(c["dias_no_ar"], d["dias"]))
        fazer = (f"Nesse ritmo ele não chega a {MIN_CONDENAR} leads em um mês. {'Juntar a verba em menos anúncios' if len(d['criativos']) > 1 else 'Ver no Gerenciador por que ele aparece tão pouco'}." if falta > 1 and por_dia * 28 < falta
                 else f"Deixar rodando sem editar. Com mais {falta} leads já dá para comparar com os outros." if falta > 1
                 else "Ficou perto dos outros anúncios. Manter e olhar de novo na próxima semana.")
    if c["situacao"] != "sem_retorno":
        por_que += _acumulado(c)
    return {"leitura": "", "por_que": por_que, "fazer": fazer}


# ------------------------------------------------------------------ por que o lead não virou contrato
def _parte(k: int, n: int) -> str:
    """Com pouca gente, porcentagem engana: "3 dos 8 leads"."""
    return pc(pct(k, n)) if n >= MIN_VOLUME else f"{k} dos {n} leads"


def _maior_de_fora(t: dict[str, Any]) -> dict[str, Any] | None:
    return max((m for m in t["motivos"] if m["grupo"] == "fora"), key=lambda m: m["n"], default=None)


def _leads(d: dict[str, Any]) -> dict[str, Any]:
    t = d["total"]
    n, g = t["leads"], t["grupos"]
    achados = []
    enviados, proposta = _n(t, "contrato_enviado"), _n(t, "na_proposta")
    if bool(enviados) != bool(proposta):
        quem = f"{plural(enviados, 'lead recebeu', 'leads receberam')} o contrato e ainda não {'assinou' if enviados == 1 else 'assinaram'}" if enviados else f"{plural(proposta, 'lead ouviu', 'leads ouviram')} a proposta e ainda não {'decidiu' if proposta == 1 else 'decidiram'}"
        achados.append(f"{quem}. {'É o primeiro' if enviados + proposta == 1 else 'São os primeiros'} para retomar.")
    elif enviados:
        partes = [x for x in (f"{plural(proposta, 'ouviu', 'ouviram')} a proposta" if proposta else "", f"{plural(enviados, 'recebeu', 'receberam')} o contrato e ainda não {'assinou' if enviados == 1 else 'assinaram'}" if enviados else "") if x]
        achados.append(f"{plural(enviados + proposta, 'lead está', 'leads estão')} a um passo: {' e '.join(partes)}. {'É o primeiro' if enviados + proposta == 1 else 'São os primeiros'} para retomar.")
    if (so := _n(t, "so_abriu")) >= 0.3 * n and so > 1:
        achados.append(f"{_parte(so, n)} mandaram só a mensagem que já vem escrita no anúncio e não voltaram. Quanto mais claro o anúncio diz para quem é, menor esse número.")
    if (eq := _n(t, "com_a_equipe")) >= 3:
        achados.append(f"{eq} leads passaram para a equipe do escritório e ainda não têm resultado.")
    if (m := _motivo_de_fora(t)):
        achados.append(f"{plural(g['fora'], 'lead não se qualificou', 'leads não se qualificaram')}. O motivo mais comum: {_miudo(m['nome'])} ({m['n']}).")
    elif g["fora"] >= 3 and (m := _maior_de_fora(t)):
        achados.append(f"{g['fora']} leads não se qualificaram. O mais comum: {_miudo(m['nome'])} ({m['n']})."
                       + (" Vale deixar claro no anúncio que o botão abre uma conversa com o escritório." if m["codigo"] == "engano" and m["n"] >= g["fora"] / 3 else
                          " Os outros motivos são variados." if m["n"] < g["fora"] / 3 else ""))
    if (parou := _n(t, "parou")) >= 0.15 * n and parou > 1:
        achados.append(f"{_parte(parou, n)} pararam no meio das perguntas. O retorno no dia seguinte recupera parte deles.")
    de10 = round(10 * g["sumiu"] / n)
    texto = (f"{g['sumiu']} dos {n} leads pararam no caminho antes de ouvir a proposta." if n < MIN_VOLUME and g["sumiu"] > 1
             else f"De cada 10 leads, {de10} pararam no caminho antes de ouvir a proposta." if de10 >= 2 and n >= MIN_VOLUME
             else f"{plural(g['andamento'], 'lead ainda está em andamento e pode', 'leads ainda estão em andamento e podem')} virar contrato." if g["andamento"]
             else "O que aconteceu com cada lead de anúncio do período.")
    return {"texto": texto, "achados": achados[:4] or [f"{plural(t['conversaram'], 'lead conversou', 'leads conversaram')} com o atendimento."]}


# ------------------------------------------------------------------ quem chega e quem assina
def _publico(d: dict[str, Any]) -> dict[str, Any]:
    achados = []
    por = {p["codigo"]: p for p in d["perfil"]}
    if (v := por.get("vinculo")) and v["assinaram"] >= 3:
        clt = _achar(v["itens"], "Carteira assinada", "nome")
        if clt["contratos"] >= 0.7 * v["assinaram"]:
            achados.append(f"Dos {v['assinaram']} contratos em que o lead contou o vínculo, {clt['contratos']} tinham carteira assinada na época. Vale escrever isso no anúncio.")
    if a := por.get("acidente"):
        velho = _achar(a["itens"], "Há mais de 10 anos", "nome")
        if velho["n"] >= 0.3 * a["respostas"]:
            achados.append(f"{velho['n']} de {a['respostas']} contam de acidente com mais de 10 anos" + (f", e {velho['contratos']} deles assinaram" if velho["contratos"] > 1 else "") + ". O anúncio pode dizer que caso antigo também é analisado.")
    if (doc := por.get("documento")) and (sem := _achar(doc["itens"], "Não", "nome"))["contratos"] >= 2:
        achados.append(f"{sem['contratos']} contratos são de quem não tinha documento médico da época. A falta de papel não encerra o caso.")
    if (au := por.get("auxilio_doenca")) and au["assinaram"] >= 4:
        nao = _achar(au["itens"], "Não", "nome")
        if nao["contratos"] >= 0.5 * au["assinaram"]:
            achados.append(f"{nao['contratos']} de {au['assinaram']} contratos são de quem nunca recebeu auxílio-doença. Não ter recebido não impediu o contrato.")
    if ar := por.get("area"):
        maior = ar["itens"][0]
        if maior["n"] >= 5:
            achados.append(f"{maior['nome']} é a área com mais leads ({maior['n']} de {ar['respostas']}). Dá para gravar um vídeo só para ela.")
    if q := por.get("para_quem"):
        maior = q["itens"][0]
        achados.append(f"{maior['n']} de {q['respostas']} procuram {_miudo(maior['nome'])}. O anúncio pode partir dessa situação, sempre em terceira pessoa.")
    if not achados and d["perfil"]:
        p = max(d["perfil"], key=lambda x: x["respostas"])
        i = max(p["itens"], key=lambda x: x["n"])
        achados.append(f"{p['titulo']}: a resposta mais comum foi “{i['nome'].lower()}” ({i['n']} de {p['respostas']}).")
    texto = "O que os leads contaram na conversa e quantos deles assinaram. É a base para escolher o assunto do próximo anúncio." if d["perfil"] else ""
    return {"texto": texto, "achados": achados[:4]}


# ------------------------------------------------------------------ pontos fortes
def _par_de_plataformas(d: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str] | None:
    """(melhor, pior, etapa) quando Facebook e Instagram têm volume e o acaso explica pouco a diferença. Continua sendo pista:
    os anúncios de cada um não são os mesmos."""
    p = [x for x in d["plataformas"] if x["leads"] >= 40 and x["codigo"] in ("facebook", "instagram")]
    if len(p) < 2:
        return None
    # o mesmo criativo nas duas: sem isso, a diferença pode ser só do anúncio que roda em cada uma
    junto = {x["codigo"]: [0, 0] for x in p}
    for c in d["criativos"]:
        lados = [c["por_plataforma"].get(cod) or {"leads": 0, "qualificados": 0} for cod in junto]
        if min(x["leads"] for x in lados) >= 5:
            for soma, x in zip(junto.values(), lados):
                soma[0] += x["qualificados"]
                soma[1] += x["leads"]
    for etapa in ("contratos", "qualificados", "conversaram"):
        pior, melhor = sorted(p, key=lambda x: x[etapa] / x["leads"])
        (q1, n1), (q2, n2) = junto[melhor["codigo"]], junto[pior["codigo"]]
        if min(n1, n2) < 15 or q1 / n1 < 1.3 * q2 / n2:
            continue
        if melhor[etapa] >= 5 and chance_maior(melhor[etapa], melhor["leads"], pior[etapa], pior["leads"]) >= 0.98:
            return melhor, pior, etapa
    return None


_ETAPA = {"contratos": ("assinou mais", "assinaram"), "qualificados": ("traz mais lead qualificado", "são qualificados"), "conversaram": ("conversa mais", "seguiram a conversa")}


def _as_duas(m: dict[str, Any], p: dict[str, Any], etapa: str) -> str:
    verbo = _ETAPA[etapa][1]
    return f"No {m['nome']}, {m[etapa]} de {m['leads']} leads {verbo} ({pc(pct(m[etapa], m['leads']))}); no {p['nome']}, {p[etapa]} de {p['leads']} ({pc(pct(p[etapa], p['leads']))})."


def pontos_fortes(d: dict[str, Any]) -> list[dict[str, str]]:
    t, saida, lista = d["total"], [], d["criativos"]
    bons = [c for c in lista if c["situacao"] == "resultado"]
    com_contrato = [c for c in lista if c["contratos"]]
    if bons:
        b, o = bons[0], bons[0]["outros"]
        saida.append({"titulo": f"{'Criativo campeão' if b['confirmado'] else 'Criativo que se destacou'}: {curto(b['nome'], 48)}",
                      "texto": f"{plural(b['contratos'], 'contrato', 'contratos')} e {plural(b['qualificados'], 'lead qualificado', 'leads qualificados')} em {b['leads']}."
                               + (f" Nos outros anúncios, {pc(o['qualificacao_pct'])} dos leads são qualificados." if o else "")})
    assuntos = sorted((g["contratos"] for g in d["ganchos"] if g["contratos"]), reverse=True)
    if len(com_contrato) >= 3 and len(assuntos) >= 2 and assuntos[0] <= 0.6 * t["contratos"]:
        saida.append({"titulo": "O contrato não depende de um anúncio só", "texto": f"{len(com_contrato)} criativos trouxeram contrato, de {len(assuntos)} assuntos diferentes."})
    if (ant := d["anterior"]) and ant["leads"] >= MIN_COMPARACAO and t["contratos"] >= ant["contratos"] + 3 and chance_maior(t["contratos"], t["leads"], ant["contratos"], ant["leads"]) >= CERTEZA:
        saida.append({"titulo": "Mais contratos que no período anterior", "texto": f"{t['contratos']} contratos em {t['leads']} leads, contra {ant['contratos']} em {ant['leads']} na mesma altura do período anterior."})
    h = d["horas_ate_assinar"]
    if h is not None and t["contratos"] >= 3 and h <= 48:
        saida.append({"titulo": "Do anúncio ao contrato em pouco tempo",
                      "texto": f"Metade dos contratos foi assinada em até {num(h, ' h') if h < 10 else f'{h:.0f} h'} depois da primeira mensagem do lead."})
    r = d.get("resposta_s")
    if r is not None and r <= 180:
        saida.append({"titulo": "Quem chega é atendido na hora", "texto": f"Metade dos leads recebeu a primeira resposta em até {f'{r} segundos' if r < 90 else f'{round(r / 60)} minutos'}. Quem vem de anúncio desiste rápido quando espera."})
    if par := _par_de_plataformas(d):
        m, p, etapa = par
        saida.append({"titulo": f"Quem vem do {m['nome']} {_ETAPA[etapa][0]}", "texto": f"{_as_duas(m, p, etapa)} A diferença aparece também nos criativos que rodam nas duas."})
    if (t["conversa_pct"] or 0) >= 60 and t["leads"] >= MIN_VOLUME and _n(t, "so_abriu") < 0.3 * t["leads"]:
        saida.append({"titulo": "O lead conversa", "texto": f"{pc(t['conversa_pct'])} de quem chegou pelos anúncios seguiu a conversa depois da primeira resposta."})
    if (t["qualificacao_pct"] or 0) >= 25 and t["leads"] >= 20:
        saida.append({"titulo": "Boa parte é qualificada", "texto": f"{t['qualificados']} dos {t['leads']} leads passaram pelas perguntas do caso e são qualificados para o benefício."})
    por_dia = [x["leads"] for x in d["serie"]]
    if 5 <= d["dias"] <= 14 and (t["conversao"] or 0) >= 2 and not d["queda"] and min(por_dia) >= 5 and max(por_dia) <= 4 * min(por_dia):
        saida.append({"titulo": "Os anúncios trazem gente todos os dias", "texto": f"Nenhum dia parado: de {min(por_dia)} a {max(por_dia)} leads por dia no período."})
    if (d["cobertura_pct"] or 0) >= 90 and t["leads"] >= MIN_VOLUME and len(saida) < 3:
        saida.append({"titulo": "Dá para saber de onde o lead veio", "texto": f"{pc(d['cobertura_pct'])} dos leads do período chegaram com o anúncio identificado. É o que permite comparar um criativo com o outro."})
    if not saida and t["contratos"]:
        saida.append({"titulo": "Os anúncios já trazem contrato", "texto": f"{plural(t['contratos'], 'contrato assinado', 'contratos assinados')} por quem chegou pelos anúncios do período."})
    return saida[:5]


# ------------------------------------------------------------------ próximos criativos para gravar
_CHAMADO_AREA = {"Motoristas e entregadores": "Motorista ou motoboy", "Construção civil": "Pedreiro, servente ou pintor", "Indústria e produção": "Quem trabalha em fábrica",
                 "Elétrica e mecânica": "Eletricista ou mecânico", "Limpeza e serviços gerais": "Quem trabalha com limpeza", "Comércio e atendimento": "Quem trabalha no comércio",
                 "Cozinha e alimentação": "Quem trabalha em cozinha", "Segurança e portaria": "Vigilante ou porteiro", "Trabalho rural": "Quem trabalha na roça",
                 "Saúde e cuidado": "Quem trabalha na saúde", "Costura e confecção": "Costureira", "Ajudante geral": "Ajudante ou carregador"}


def _novos(d: dict[str, Any]) -> list[dict[str, Any]]:
    """3 ideias do banco, nesta ordem: irmã do que avançou, a que filtra o motivo que mais tirou gente, a que fala com quem
    mais aparece nas conversas; se faltar, assuntos que ainda não rodaram."""
    t, tipo = d["total"], beneficio(d)
    por = {p["codigo"]: p for p in d["perfil"]}
    escolhidas: list[tuple[dict[str, Any], str]] = []

    def juntar(ideia: dict[str, Any] | None, por_que: str) -> None:
        if ideia and ideia["assunto"] not in {i["assunto"] for i, _ in escolhidas}:
            escolhidas.append((ideia, por_que))
    avancou = next((c for c in d["criativos"] if c["situacao"] in ("resultado", "trouxe", "promissor") and c["leads"] >= MIN_VOLUME), None)
    if avancou:
        banco = ideias.do_beneficio(beneficio(d, avancou))
        irma = next((i for i in banco.values() if avancou["gancho"] in i["irma"]), None)
        juntar(irma, f"Outra abertura para a ideia que mais avançou: {plural(avancou['contratos'], 'contrato', 'contratos')} e {plural(avancou['qualificados'], 'lead qualificado', 'leads qualificados')} em {avancou['leads']}.")
    banco = ideias.do_beneficio(tipo)
    usados = {g["nome"] for g in d["ganchos"]}
    cheios = {g for g in usados if sum(c["gancho"] == g for c in d["criativos"]) >= 2}       # assunto que já tem criativo de sobra
    if m := _motivo_de_fora(t):
        # entre as que filtram esse motivo, a do assunto que o cliente já anuncia e a mais específica
        juntar(next((i for i in sorted(banco.values(), key=lambda i: (not usados & set(i["irma"]), len(i["filtra"]))) if m["codigo"] in i["filtra"]), None),
               f"Avisa já no anúncio a condição que mais tirou gente: {_miudo(m['nome'])} ({m['n']} leads).")
    if tipo == "aa":
        if (ac := por.get("acidente")) and (velho := _achar(ac["itens"], "Há mais de 10 anos", "nome"))["n"] >= 0.3 * ac["respostas"]:
            juntar(ideias.IDEIAS["antigo"], f"{velho['n']} de {ac['respostas']} leads contaram de acidente com mais de 10 anos" + (f", e {velho['contratos']} assinaram." if velho["contratos"] > 1 else "."))
        if (ar := por.get("area")) and ar["itens"][0]["n"] >= 5:
            a = ar["itens"][0]
            juntar(ideias.profissao(a["nome"], _CHAMADO_AREA.get(a["nome"], a["nome"])), f"{a['n']} de {ar['respostas']} leads que contaram a profissão são dessa área.")
        if (doc := por.get("documento")) and (sem := _achar(doc["itens"], "Não", "nome"))["contratos"] >= 2:
            juntar(ideias.IDEIAS["papeis"], f"{sem['contratos']} contratos são de quem não tinha documento médico da época.")
    if _n(t, "so_abriu") >= 0.4 * t["leads"] and t["leads"] >= 20 and len(escolhidas) < 3:
        juntar(ideias.IDEIAS["depois_da_mensagem"], f"{_n(t, 'so_abriu')} leads mandaram só a primeira mensagem. Mostrar o passo seguinte pode ajudar a pessoa a responder.")
    enchimento = False
    for i in sorted(banco.values(), key=lambda i: (i["beneficio"] == "todos", bool(usados & set(i["irma"])))):
        if len(escolhidas) >= 3 or enchimento and escolhidas:                                # um assunto por testar basta
            break
        if cheios & set(i["irma"]):
            continue
        enchimento = True
        juntar(i, "Assunto por testar: ainda não apareceu nos anúncios do período." if not usados & set(i["irma"]) else "Uma abertura nova para um assunto que já trouxe leads.")
    if not escolhidas:
        juntar(next(iter(banco.values())), "Uma abertura nova para um assunto que já trouxe leads.")
    return [{"assunto": i["assunto"], "formato": i["formato"], "gancho": i["gancho"], "roteiro": i["roteiro"], "mensagem": i["mensagem"], "por_que": p}
            for i, p in escolhidas[:3]]


# ------------------------------------------------------------------ ajustes necessários
def _versoes(c: dict[str, Any]) -> str:
    """Quando uma versão do anúncio bom vale: metade a mais que os outros anúncios."""
    base = (c["outros"] or {}).get("qualificacao_pct") or 0.5 * (c["qualificacao_pct"] or 0)
    bom = min(30, max(4, round(0.6 * base)))
    return f"A cada 40 leads da versão nova, pelo menos {bom} qualificados. Menos que isso, fica só o original."


def _meta_de_40(c: dict[str, Any] | None, atual: dict[str, Any] | None) -> int:
    """Quantos dos primeiros 40 leads precisam ser qualificados: o nível dos outros anúncios, e pelo menos o dobro do atual."""
    base = (c or {}).get("qualificacao_pct") or 0
    return min(30, max(4, round(0.4 * base), round(0.8 * ((atual or {}).get("qualificacao_pct") or 0))))


def _nao_converte(t: dict[str, Any]) -> bool:
    return t["leads"] >= VOLUME_ALTO and (t["conversao"] or 0) < CONVERSAO_NENHUMA


def _feriado(d: dict[str, Any]) -> str:
    """Os dias parados caíram num feriado? Pode ser isso, e o ajuste continua valendo."""
    return " Pode ser o feriado; conferir mesmo assim." if {x["dia"] for x in d["serie"][-3:]} & set(d["feriados"]) else ""


def _parou_de_rodar(d: dict[str, Any]) -> dict[str, Any] | None:
    """O melhor criativo que trazia gente e não trouxe nenhum lead nos 3 últimos dias."""
    corte = (date.fromisoformat(d["ate"]) - timedelta(days=2)).isoformat()
    bons = [c for c in d["criativos"] if c["leads"] >= 8 and c["qualificados"] >= 3 and max(c["por_dia"]) < corte]
    return max(bons, key=lambda c: (c["contratos"], c["qualificados"]), default=None) if d["dias"] >= 7 else None


def _quiz_fecha_mais(d: dict[str, Any]) -> dict[str, Any] | None:
    """O quiz da Inlead quando fecha pelo menos o dobro do anúncio direto, sem parecer sorte."""
    q, t = (d.get("inlead") or {}).get("total"), d["total"]
    if not q or q["leads"] < MIN_VOLUME or q["contratos"] < 3 or t["leads"] < MIN_CONDENAR or (q["conversao"] or 0) < 2 * (t["conversao"] or 0):
        return None
    return q if chance_maior(q["contratos"], q["leads"], t["contratos"], t["leads"]) >= CERTEZA else None


def ajustes(d: dict[str, Any]) -> list[dict[str, str]]:
    """De 4 a 6, tráfego primeiro: analisar tal criativo, verificar tal coisa no Gerenciador. No máximo 5 por pessoa. Cada um tem o número do cliente que o
    motivou, quem faz, até quando e como saber se deu certo."""
    t, lista = d["total"], d["criativos"]
    n, tipo = t["leads"], beneficio(d)
    s: list[dict[str, str]] = []
    terca, quarta, sexta = (_prazo(d, x) for x in (1, 2, 4))

    def por(acao: str, porque: str, como: str, quem: str, prazo: str, medir: str) -> bool:
        if sum(x["quem"] == quem for x in s) >= MAX_POR_PESSOA:
            return False
        s.append({"acao": acao, "porque": porque, "como": como, "quem": quem, "prazo": prazo, "medir": medir})
        return True
    # os leads pararam ou caíram: vem antes de tudo
    serie, parou, sem = d["serie"], _parou_de_rodar(d), d["todos"]["sem_anuncio"]
    sem_origem = (d["cobertura_pct"] or 0) < COBERTURA_BOA and sem >= 5
    conferir = "Olhar nesta ordem no Gerenciador: pagamento, limite de gasto, aviso na conta, situação de cada anúncio e o número do WhatsApp ligado à Página."
    if len(serie) >= 5 and d["dias"] <= 14 and not serie[-1]["leads"] and not serie[-2]["leads"] and sum(x["leads"] for x in serie[:-2]) >= 3 * (len(serie) - 2):
        por("Conferir hoje se os anúncios estão no ar", f"Nenhum lead de anúncio em {serie[-2]['dia']} e {serie[-1]['dia']}. Antes disso foram {sum(x['leads'] for x in serie[:-2])}.{_feriado(d)}",
            conferir, GESTOR, "Hoje", "Leads de volta em 1 a 3 dias")
    elif q := d["queda"]:
        por("Ver por que os leads caíram", f"Eram {q['antes']} por dia e passaram a {q['depois']} desde {q['desde']}.{_feriado(d)}",
            f"Conferir se “{curto(parou['nome'], 50)}” ainda está ativo: não traz lead desde {_ultimo(parou)}. Depois, a verba do dia, o pagamento e avisos na conta." if parou else conferir,
            GESTOR, "Hoje", f"De volta a pelo menos {round(0.7 * q['antes'])} leads por dia no próximo relatório")
    elif parou:
        por(f"Conferir se “{curto(parou['nome'], 40)}” ainda está no ar", f"Trouxe {parou['leads']} leads, {plural(parou['qualificados'], 'qualificado', 'qualificados')}, e nenhum lead depois de {_ultimo(parou)}.{_feriado(d)}",
            "Se foi desligado, religar sem editar. Se está ativo, ver se outro anúncio ficou com a verba dele.", GESTOR, "Hoje", "Leads dele de volta no próximo relatório")
    if sem_origem:
        por("Descobrir de onde vêm os leads sem anúncio", f"{sem} dos {sem + n} leads chegaram sem o anúncio identificado. Só {n} {'entra' if n == 1 else 'entram'} nesta análise.",
            "Podem ser indicação, ou anúncio que não abre o WhatsApp pelo próprio botão. Conferir se todos usam o botão, no número ligado ao sistema, e não link na bio ou número escrito.",
            GESTOR, terca, "8 de cada 10 leads com o anúncio identificado")
    elif d["dias"] >= 5 and n < d["dias"] and not s and ((d.get("inlead") or {}).get("total") or {"leads": 0})["leads"] <= n:
        por("Ver por que chegam tão poucos leads", f"{plural(n, 'lead de anúncio', 'leads de anúncio')} em {d['dias']} dias: menos de 1 por dia. Com esse volume não dá para saber qual anúncio é melhor.",
            "Olhar no Gerenciador se os anúncios estão ativos, quanto cada um pode gastar por dia e se algum tem aviso. Se a verba está dividida entre vários, juntar em 1 conjunto.",
            GESTOR, terca, "Pelo menos 2 leads por dia no próximo relatório")
    enviados, proposta = _n(t, "contrato_enviado"), _n(t, "na_proposta")
    if perto := enviados + proposta:
        partes = [x for x in (f"{plural(enviados, 'lead recebeu', 'leads receberam')} o contrato e ainda não {'assinou' if enviados == 1 else 'assinaram'}" if enviados else "",
                              f"{plural(proposta, 'ouviu', 'ouviram') if enviados else plural(proposta, 'lead ouviu', 'leads ouviram')} a proposta e ainda não {'decidiu' if proposta == 1 else 'decidiram'}" if proposta else "") if x]
        por("Retomar quem está mais perto de assinar", "; ".join(partes) + ".",
            "Um contato da equipe por ligação ou áudio, começando por quem já tem o contrato: tirar dúvida sobre honorários e mostrar como se assina pelo celular.",
            EQUIPE, terca, "Se ele assina até o próximo relatório" if perto == 1 else f"Quantos desses {perto} leads assinam até o próximo relatório")
    fecham = sorted((c for c in lista if c["contratos"] >= 3 and c["dias_no_ar"] >= DIAS_PARA_CONDENAR and c["outros"] and c["chances"]["pontos"] >= 0.85), key=lambda c: (-c["contratos"], c["leads"]))[:3]
    if fecham:
        por("Colocar mais verba nos anúncios que fecham", " ".join(f"“{curto(c['nome'], 34)}”: {c['contratos']} contratos em {c['leads']} leads." for c in fecham),
            "Verificar no Gerenciador quanto cada um gasta por dia. Subir cerca de 20% por vez e esperar uns 3 dias entre um aumento e outro. Não mexer no vídeo nem no título.",
            GESTOR, terca, "Mais contratos vindos deles no próximo relatório")
    fraco = max((c for c in lista if c["situacao"] != "sem_retorno" and c["leads"] >= 0.1 * n and _qualifica_pouco(c)), key=lambda c: c["leads"], default=None)
    if fraco:
        por(f"Analisar o criativo “{curto(fraco['nome'], 40)}”",
            f"Trouxe {fraco['leads']} leads e só {plural(fraco['qualificados'], 'qualificado', 'qualificados')}. Nos outros anúncios, {pc(fraco['outros']['qualificacao_pct'])} dos leads são qualificados.",
            (f"{na_triagem(fraco)} pararam na triagem. " if na_triagem(fraco) > fraco["leads"] / 2 else "") + "Verificar no Gerenciador quanto ele já gastou, a idade e a região de quem clica" + (f" e quais das {fraco['anuncios']} cópias dele gastam mais" if fraco["anuncios"] > 1 else "")
            + ". Se ele tirou verba dos que fecham, baixar a dele.", GESTOR, terca, f"Mais qualificados até completar {DIAS_PARA_CONDENAR} dias. Se não, pausar" if fraco["dias_no_ar"] < DIAS_PARA_CONDENAR else "Mais qualificados no próximo relatório. Se não, pausar")
    if quiz := _quiz_fecha_mais(d):
        por("Testar mais verba no Inlead", f"O quiz fechou {quiz['contratos']} contratos em {quiz['leads']} leads ({pc(quiz['conversao'])}). O anúncio direto no WhatsApp fechou {t['contratos']} em {n} ({pc(t['conversao'])}).",
            "Comparar no Gerenciador o custo por lead dos dois. Mesmo custando até o dobro, o lead do Inlead ainda compensa. Subir a verba dele cerca de 20% por vez.",
            GESTOR, terca, "Contratos do Inlead no próximo relatório")
    if par := _par_de_plataformas(d):
        m, p_, etapa = par
        por(f"Comparar o custo no {m['nome']} e no {p_['nome']}", _as_duas(m, p_, etapa),
            f"Verificar no Gerenciador, em Detalhamento, quanto custa o lead em cada um. Se o {m['nome']} compensar, testar um conjunto só dele com os anúncios que mais fecham.",
            GESTOR, quarta, f"Custo por contrato no {m['nome']} e no {p_['nome']}")
    parados = sorted((c for c in lista if c["situacao"] == "sem_retorno"), key=lambda c: -c["leads"])
    motivo, so = _motivo_de_fora(t), _n(t, "so_abriu")
    criativo_novo = False                            # um pedido de gravação por relatório já ocupa a semana
    if parados:
        p = parados[0]
        copias = f" O mesmo texto roda em {p['anuncios']} anúncios." if p["anuncios"] > 1 else ""
        botao = n >= MIN_CONDENAR and so >= 0.45 * n
        criativo_novo = por(f"Criar outro anúncio no lugar de “{curto(p['nome'], 40)}”",
            f"Trouxe {p['leads']} leads ({'quase todos' if n > p['leads'] >= 0.98 * n else 'todos' if p['leads'] == n else pc(pct(p['leads'], n)) + ' do total'}): {p['conversaram']} conversaram, {plural(p['qualificados'], 'era qualificado', 'eram qualificados')} e {plural(p['contratos'], 'assinou', 'assinaram') if p['contratos'] else 'nenhum assinou'}.{copias}",
            f"Outra ideia, sem editar o antigo: {_conserto(d, p)[1]}." + (f" Na mensagem do botão, usar “{_MENSAGEM[tipo].rstrip('.')}”." if botao else "")
            + (" Do antigo, deixar 1 cópia no ar." if p["anuncios"] > 1 else " Desligar o antigo quando o novo qualificar mais."),
            GESTOR, sexta, f"A cada 40 leads do anúncio novo, pelo menos {_meta_de_40(p['outros'], p)} qualificados")
    bons = [c for c in lista if c["situacao"] == "resultado"]
    if bons:
        b = bons[0]
        criativo_novo = por(f"Gravar 2 versões de “{curto(b['nome'], 46)}”",
            f"{plural(b['contratos'], 'contrato', 'contratos')} e {plural(b['qualificados'], 'lead qualificado', 'leads qualificados')} em {b['leads']}." + (f" Nos outros anúncios, {pc(b['outros']['qualificacao_pct'])} são qualificados." if b["outros"] else ""),
            "Manter a mesma ideia, a mesma promessa e o mesmo título. Trocar só a cena e a primeira frase. O original continua no ar, sem editar.",
            GESTOR, sexta, _versoes(b)) or criativo_novo
    if (com_equipe := _n(t, "com_a_equipe")) >= 4:
        por("Responder os leads que estão com a equipe", f"{com_equipe} leads foram passados para a equipe e ainda não assinaram nem foram encerrados.",
            "Separar um horário por dia para responder esses casos, do mais recente para o mais antigo.", EQUIPE, f"Todo dia, até {sexta.lower()}", f"Menos de {max(2, com_equipe // 2)} esperando no próximo relatório")
    if motivo and (f := _filtro(motivo["codigo"], tipo)) and not (parados and _motivo_de_fora(parados[0])):
        por("Avisar no anúncio a condição que mais tira gente", f"{motivo['n']} dos {t['grupos']['fora']} leads não qualificados saíram pelo mesmo motivo: {_miudo(motivo['nome'])}.",
            f"Nos próximos criativos, {f}.", GESTOR, sexta, "Menos leads não qualificados por esse motivo")
    com_volume = [c for c in lista if c["leads"] >= MIN_VOLUME]
    if n >= 20 and so >= 0.35 * n and not parados:
        por("Deixar mais claro no anúncio para quem é", f"{so} dos {n} leads mandaram só a mensagem que já vem escrita e não voltaram.",
            f"Dizer na primeira frase as condições ({_CONDICAO[tipo]}) e trocar a mensagem do botão por uma do assunto, como “{_MENSAGEM[tipo].rstrip('.')}”.",
            GESTOR, sexta, f"Mais que {pc(t['conversa_pct'])} dos leads seguindo a conversa")
    if len(lista) >= 6 and len(com_volume) < 3 and n >= MIN_COMPARACAO:
        fica = sorted(lista, key=lambda c: (-c["contratos"], -c["qualificados"], -c["leads"]))[0]
        por("Concentrar a verba em menos ideias", f"{len(lista)} criativos dividiram {n} leads: quase nenhum juntou gente para comparar.",
            f"Manter as 3 ideias com mais leads qualificados, a começar por “{curto(fica['nome'], 50)}”, e pausar as outras.", GESTOR, sexta,
            f"{min(3, max(1, n // MIN_VOLUME))} {'criativo' if n < 2 * MIN_VOLUME else 'criativos'} com {MIN_VOLUME} leads ou mais")
    elif d["n_anuncios"] >= 10 and n / d["n_anuncios"] < 5:
        por("Juntar os anúncios que quase não aparecem", f"{d['n_anuncios']} anúncios trouxeram {n} leads: cada um recebe pouca gente e o sistema aprende devagar.",
            "Deixar de 3 a 5 criativos diferentes por conjunto e 1 cópia de cada vídeo.", GESTOR, sexta, "Mais leads por anúncio no próximo relatório")
    elif len(lista) <= 2 and n >= MIN_COMPARACAO and not criativo_novo:
        criativo_novo = por("Colocar uma ideia nova ao lado", f"{'Só 1 criativo trouxe' if len(lista) == 1 else 'Só 2 criativos trouxeram'} os {n} leads: falta com o que comparar.",
            f"Somar {'2 ideias diferentes' if len(lista) == 1 else '1 ideia diferente'} (outra pessoa, cena e assunto) no mesmo conjunto e deixar 7 dias sem mexer.", GESTOR, sexta,
            "3 ideias no ar no próximo relatório")
    dependente = max(lista, key=lambda c: c["contratos"], default=None)
    if dependente and len(lista) > 1 and t["contratos"] >= 4 and dependente["contratos"] > 0.5 * t["contratos"] and not criativo_novo:
        por("Preparar um substituto para o anúncio principal", f"{dependente['contratos']} dos {t['contratos']} contratos vieram de “{curto(dependente['nome'], 40)}”.",
            "Manter esse anúncio no ar sem editar e colocar 1 ou 2 ideias diferentes no mesmo conjunto.", GESTOR, sexta, "Outro criativo trazendo contrato em até 4 semanas")
    noite, dia = d["faixas"][3], d["faixas"][1:3]
    base, k_dia = sum(f["leads"] for f in dia), sum(f["contratos"] for f in dia)
    if noite["leads"] >= 20 and base >= 20 and k_dia >= 3 and chance_maior(k_dia, base, noite["contratos"], noite["leads"]) >= CERTEZA:
        por("Retomar cedo os leads da noite", f"Depois das 18h chegaram {noite['leads']} leads e {plural(noite['contratos'], 'assinou', 'assinaram') if noite['contratos'] else 'nenhum assinou'}. De manhã e à tarde foram {base} leads e {k_dia} contratos.",
            "Começar a manhã pelos leads da noite anterior.", EQUIPE, f"Todo dia, até {sexta.lower()}", "Quantos leads da noite assinam no próximo relatório")
    # se faltar para fechar 4: o que serve a qualquer cliente, do mais útil ao menos
    sumiu = _n(t, "parou") or t["grupos"]["sumiu"]
    reservas = [
        ("Fazer um último contato com quem parou", f"{plural(sumiu, 'lead parou', 'leads pararam')} no meio da conversa, antes de ouvir a proposta.",
         "Uma mensagem curta da equipe, citando o assunto que a pessoa contou e com uma pergunta só. Sem resposta, encerrar." + (" Começar pelos 30 mais recentes." if sumiu > 40 else ""), EQUIPE, quarta, "Quantos voltam a responder") if sumiu else None,
        None if d.get("investimento") else ("Mandar o gasto de cada anúncio", f"Sabemos de onde {'veio o lead' if n == 1 else f'vieram os {n} leads'}, mas não quanto cada um custou.",
         "No Gerenciador, aba Anúncios, marcar identificação do anúncio e valor usado e exportar a semana. Ou dar um acesso de leitura à conta, uma vez só.", GESTOR, sexta, "Custo por contrato de cada criativo no próximo relatório"),
        ("Gravar um vídeo que explica o atendimento", f"{plural(t['conversaram'], 'lead conversou', 'leads conversaram')} com o escritório no período.",
         "Mostrar em 30 segundos quem atende, quais perguntas faz e o que acontece depois. Serve de anúncio e de resposta para quem desconfia.", ESCRITORIO, sexta, "Menos leads que param antes de ouvir a proposta"),
        ("Perguntar ao cliente novo o que chamou a atenção", f"{plural(t['contratos'], 'contrato veio', 'contratos vieram')} dos anúncios no período." if t["contratos"] else
         f"O escritório assinou {plural(d['assinados_periodo']['total'], 'contrato', 'contratos')} no período e nenhum é destes leads de anúncio.",
         "Anotar a resposta. Quando 3 clientes ou mais disserem o mesmo, vira assunto do próximo vídeo, sem nome nem detalhe do caso.", EQUIPE, "A cada contrato assinado", "Uma resposta anotada por contrato")
        if t["contratos"] or d["assinados_periodo"]["total"] else None,
        ("Testar um assunto novo", f"Os leads vieram de {plural(len(d['ganchos']), 'assunto', 'assuntos')} de anúncio.",
         "Um criativo com outra pessoa e outro assunto, medido pelos mesmos números deste relatório.", GESTOR, sexta, "Leads qualificados do assunto novo contra os outros"),
        ("Dar um nome claro a cada anúncio", f"{'Foi 1 anúncio' if d['n_anuncios'] == 1 else 'Foram ' + str(d['n_anuncios']) + ' anúncios'} com lead no período.",
         "Usar assunto, pessoa, formato e data no nome facilita comparar uma semana com a outra.", ESCRITORIO, sexta, "Todos os anúncios novos com nome padrão"),
    ]
    for r in reservas:
        if r and len(s) < 4:
            por(*r)
    s.sort(key=lambda x: x["quem"] != GESTOR)        # é um relatório de tráfego: o que o gestor faz vem primeiro (dono, 28/12)
    if _nao_converte(t):                             # a conta inteira não fecha: o anúncio vem antes de retomar meia dúzia de leads
        s.sort(key=lambda x: not x["acao"].startswith(("Conferir", "Ver por que", "Descobrir", "Criar outro")))
    return s[:MAX_AJUSTES]


def _ultimo(c: dict[str, Any]) -> str:
    dia = max(c["por_dia"])
    return f"{dia[8:10]}/{dia[5:7]}"


def _proximo(aj: dict[str, str]) -> str:
    """O 1º ajuste numa frase para a capa: a ação e quantas frases do porquê couberem."""
    texto = f"{aj['acao']}."
    for frase in re.split(r"(?<=\.) (?=[“A-ZÀ-Ú0-9])", aj["porque"]):
        if len(texto) + len(frase) + 1 > 205:
            break
        texto += " " + frase
    return texto


def analisar(d: dict[str, Any]) -> dict[str, Any]:
    """O mesmo formato que o Claude escreve (ver conferencia.py)."""
    t, lista = d["total"], d["criativos"]
    bons = [c for c in lista if c["situacao"] == "resultado"]
    ruins = sorted((c for c in lista if c["situacao"] == "sem_retorno"), key=lambda c: -c["leads"])
    com_contrato = sorted((c for c in lista if c["situacao"] == "trouxe" and c["leads"] >= MIN_VOLUME), key=lambda c: -c["contratos"])
    aj = ajustes(d)
    if bons:
        b = bons[0]
        funcionou = f"“{curto(b['nome'], 60)}”: {plural(b['contratos'], 'contrato', 'contratos')} e {plural(b['qualificados'], 'lead qualificado', 'leads qualificados')} em {b['leads']}."
    elif com_contrato and not _nao_converte(t):
        b = com_contrato[0]
        funcionou = (f"“{curto(b['nome'], 60)}” trouxe {plural(b['contratos'], 'contrato', 'contratos')} e {plural(b['qualificados'], 'lead qualificado', 'leads qualificados')} "
                     f"em {b['leads']}. Já dá para apostar mais nele.")
    else:
        achou = plural(t["contratos"], "contrato", "contratos") if t["contratos"] else f"{plural(t['qualificados'], 'lead qualificado', 'leads qualificados')} e nenhum contrato" if t["qualificados"] else "nenhum lead qualificado"
        funcionou = f"Ainda nada firme: {achou} em {plural(t['leads'], 'lead', 'leads')}."
    maior = next((m for m in t["motivos"] if m["grupo"] == "sumiu"), None) or next((m for m in t["motivos"] if m["grupo"] == "fora"), None)
    conversaram, quali = t["conversaram"], t["qualificados"]
    if q := d["queda"]:
        travou = f"Os leads caíram de {q['antes']} para {q['depois']} por dia desde {q['desde']}.{_feriado(d)}"
    elif _nao_converte(t) and maior:
        travou = f"A conta inteira: {t['leads']} leads e {plural(t['contratos'], 'contrato', 'contratos')}. {maior['nome']}: {pc(maior['pct'])} dos leads."
    elif ruins:
        r = ruins[0]
        travou = f"“{curto(r['nome'], 60)}” trouxe {pc(pct(r['leads'], t['leads']))} dos leads e {'só ' + plural(r['contratos'], 'contrato', 'contratos') if r['contratos'] else 'nenhum contrato'}."
    else:
        # a passagem em que mais gente ficou para trás
        passos = [(conversaram / t["leads"], f"{t['leads'] - conversaram} dos {t['leads']} leads mandaram só a primeira mensagem.")]
        if conversaram >= 5:
            fora = _maior_de_fora(t)
            passos.append((quali / conversaram, f"De {conversaram} leads que conversaram, {quali or 'nenhum'} {'era qualificado' if quali < 2 else 'eram qualificados'}."
                           + (f" O motivo mais comum: {_miudo(fora['nome'])} ({fora['n']})." if fora and fora["n"] >= 3 else "")))
        if quali >= 5:
            passos.append((t["contratos"] / quali, f"De {quali} leads qualificados, {plural(t['contratos'], 'assinou', 'assinaram') if t['contratos'] else 'nenhum assinou ainda'}."))
        travou = min(passos)[1] if t["leads"] >= MIN_VOLUME else "Poucos leads para apontar onde trava."
    de, ate = (f"{x[8:10]}/{x[5:7]}" for x in (d["de"], d["ate"]))
    mensagem = (f"Olá! Segue o relatório dos anúncios, de {de} a {ate}.\n"
                f"{'Foi' if t['contratos'] == 1 else 'Foram'} {plural(t['contratos'], 'contrato', 'contratos') if t['contratos'] else 'nenhum contrato ainda, em'}"
                f"{' de' if t['contratos'] else ''} {plural(t['leads'], 'lead', 'leads')} de anúncio.\n"
                f"O primeiro ajuste: {aj[0]['acao'][0].lower()}{aj[0]['acao'][1:]}.\n"
                "No PDF, a primeira página e os ajustes do fim já bastam para decidir a semana.")
    if not t["contratos"]:
        mensagem = mensagem.replace("Foram nenhum contrato ainda, em", "Ainda sem contrato assinado, com")
    return {"versao": 2, "por": "regras", "mensagem": mensagem,
            "resumo": {"funcionou": funcionou, "travou": travou, "proximo": _proximo(aj[0])},
            "criativos": {c["chave"]: _criativo(d, c) for grupo in cartoes(lista) for c in grupo},
            "leads": _leads(d), "publico": _publico(d), "pontos_fortes": pontos_fortes(d), "novos_criativos": _novos(d), "ajustes": aj}
