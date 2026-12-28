"""Relatório de tráfego pago (dono, 27/12): as contas, sem banco e sem tela. Entra a lista de leads, sai um dict que vai
inteiro para o banco (JSON) e para o desenho. Nenhum nome, telefone ou trecho de conversa entra aqui.

Só usa o que chega com o lead: ID do anúncio, título, texto, link e plataforma. Sem a conta do Meta conectada não existe
gasto, custo por lead, alcance, impressão nem clique: nada disso é calculado ou estimado aqui.

O que cada número quer dizer:
  Leads de anúncio   leads que ENTRARAM no período com anúncio identificado (origem = anuncio). O quiz da Inlead fica à parte.
  Conversaram        desses, quem voltou a escrever depois da 1ª resposta (da IA ou da equipe).
  Qualificados       desses, quem passou da qualificação e não saiu do perfil.
  Contratos          desses, quem já assinou (até a hora em que o relatório é gerado). Assinatura = regra única do Placar.
  Conversão          contratos ÷ leads de anúncio do período.
  Assinados no período  assinados nos dias do relatório, de lead que entrou quando for (é o número do Placar).
  Criativo           anúncios com o mesmo título e o mesmo texto contam juntos; `anuncios` diz quantos são. Se a conta usa o
                     mesmo texto em tudo, ou o anúncio não tem texto, quem separa é a imagem (`impressoes`).
  Acumulado          o mesmo criativo nas últimas 4 semanas. É ele que decide a situação: uma semana sozinha engana.

A situação do criativo (ver `situacao`) compara com os OUTROS anúncios do mesmo cliente e só elogia ou condena quando a
diferença não parece sorte. Cada contrato vale 1 ponto e cada lead com perfil que ainda não assinou, meio: só o contrato demora
semanas para juntar volume, e só o perfil não vê quem fecha. A régua foi escolhida em relatórios simulados (27/12): com 13
anúncios iguais, a primeira versão premiava alguém por sorte em 100 de cada 100 relatórios, e esta em cerca de 10; o anúncio
que rende o dobro é reconhecido em 99 e o ruim é pego em 88, com 4 semanas somadas. tests/test_relatorio_trafego.py repete a
conta em tamanho menor.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any

from app.relatorio_pdf.trafego import motivos
from app.relatorio_pdf.trafego.motivos import simples

BRASILIA = timezone(timedelta(hours=-3))
VERSAO = 8
MIN_VOLUME = 15                     # menos que isso, o criativo só é observado: a % não quer dizer nada
MIN_CONDENAR = 30                   # leads para dizer que um criativo não está convertendo
MIN_COMPARACAO = 20                 # leads nos outros anúncios para existir uma média com que comparar
PONTO_DO_PERFIL = 0.5               # quanto vale um lead com perfil que ainda não assinou (o contrato vale 1)
CERTEZA = 0.96                      # chance mínima para dizer que um criativo é melhor (ou pior) que os outros
CERTEZA_COM_VOLUME = 0.99           # acima de VOLUME_GRANDE leads a média dos outros já não segura o exagero
VOLUME_GRANDE = 60
DIAS_PARA_CONDENAR = 7              # anúncio com menos dias que isto não é condenado: o Meta ainda está aprendendo
MIN_CONVERSAO_BOA = 2.0             # em %: 1 contrato em 195 leads não é "resultado", mesmo acima dos outros
CONVERSAO_NENHUMA = 1.5             # em %: com VOLUME_ALTO leads e menos que isto, não converte, mesmo se os outros vão pior
VOLUME_ALTO = 100
COBERTURA_PARA_COMPARAR = 0.7       # só compara com o período anterior se ele também tinha o anúncio identificado
FORCA_DA_MEDIA = 40                 # a média dos outros vale como 40 leads ao medir um criativo pequeno
DIAS_ACUMULADO = 28
BLOCOS_ANTES = 4                    # períodos anteriores que formam o costume do cliente (só no relatório de até 7 dias)
MAX_DIAS = 62
COBERTURA_BOA = 70                  # em %: abaixo disso o relatório avisa que só enxerga parte dos leads
DATAS_FORA_DO_NORMAL = ("24/12", "25/12", "31/12", "01/01")
CARTOES, CARTOES_PARADOS = 6, 3     # quantos criativos aparecem em cartão no relatório, além do destaque
DIAS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
FAIXAS = (("Madrugada", 0, 6), ("Manhã", 6, 12), ("Tarde", 12, 18), ("Noite", 18, 24))

# Frase do título que não diz do que é o anúncio: é a chamada do botão ou o nome do escritório. O nome vem da outra frase do
# título ou, sem ela, da 1ª frase do texto.
_GENERICO = re.compile(r"^(converse|fale com|chame|clic|clique|saiba mais|envi|whatsapp|(procure|busque) um)|advocacia|\badvogad[oa]s?( associad[oa]s)?\W*$", re.I)
_GANCHOS = [
    ("Acidente em casa", r"acidente em casa|machucou em casa"),
    ("Acidente no futebol", r"futebol|jogando bola|pelada"),
    ("Perda de dedo ou mão", r"\bdedos?\b|parte da mao"),
    ("Pino ou placa", r"\bpinos?\b|\bplacas?\b|parafuso"),
    ("Acidente de moto", r"\bmoto(queiro|ciclista|boy)?s?\b"),
    ("Autismo e TDAH (BPC)", r"autis|\btea\b|tdah"),
    ("Tratamento no CAPS (BPC)", r"\bcaps\b"),
    ("BPC idoso", r"idos[oa]|65 anos"),
    ("Salário-maternidade", r"maternidade|gestante|gravida"),
    ("Sem documento ou B.O.", r"\bb\.? ?o\b|boletim de ocorrencia|perdeu os documentos"),
    ("Região do escritório", r"\b(moradore?s?|trabalhadore?s?|quem mora)\b.{0,40}\be regiao\b"),
    ("Profissão específica", r"costureira|pedreiro|motorista"),
    ("Já recebeu auxílio-doença", r"recebeu auxilio-doenca|recebeu auxilio doenca|beneficio pouco conhecido"),
    ("Dinheiro a receber do INSS", r"90 mil|te dever|deve dinheiro|te devendo|pode te pagar"),
    ("BPC/LOAS em geral", r"\bbpc\b|\bloas\b"),
    ("Sequela de acidente em geral", r"sequela|auxilio-acidente|limitacao|acidente"),
]


def pct(parte: float, todo: float) -> float | None:
    return round(100 * parte / todo, 1) if todo else None


def _limpo(texto: str | None) -> str:
    """Texto do anúncio sem marcação e sem emoji (no servidor não há fonte de emoji: sairia um quadrado no PDF)."""
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2460-\u24FF\u25A0-\u27BF\u2900-\u2BFF\uFE0F\u200D\u20E3]", " ", texto or "")
    t = re.sub(r"\s+", " ", re.sub(r"[*_#]+", "", t)).strip()
    return re.sub(r'^[^\w"“(]+|[^\w"”)?!.%]+$', "", t)


def nome_do_anuncio(titulo: str | None, conteudo: str | None) -> str:
    titulo, texto = _limpo(titulo), _limpo(conteudo)
    dizem = [f for f in _frases(titulo) if not _GENERICO.search(f)]
    if dizem and len(titulo) <= 90:
        return " ".join(dizem)
    # título comprido é o próprio texto do anúncio (há conta que escreve tudo nele)
    frase = next(iter(_frases(texto) or dizem), "").strip(" .")
    if not frase:
        return "Anúncio só com vídeo ou imagem"
    return frase if len(frase) <= 78 else frase[:75].rsplit(" ", 1)[0] + "…"


def _frases(texto: str) -> list[str]:
    return [f for f in re.split(r"(?<=[?!.])\s+", texto) if f.strip(" .")]


def texto_do_anuncio(titulo: str | None, conteudo: str | None) -> str:
    """O texto inteiro: o do anúncio ou, quando ele não vem, o título comprido que faz as vezes dele."""
    return _limpo(conteudo) or (_limpo(titulo) if len(titulo or "") > 90 else "")


def gancho(titulo: str | None, conteudo: str | None) -> str:
    """O assunto do anúncio pelas palavras dele (sem IA). O título manda; o texto só decide quando o título não diz."""
    for texto in (simples(titulo), simples(conteudo)):
        for nome, padrao in _GANCHOS[:-1]:
            if re.search(padrao, texto):
                return nome
    return _GANCHOS[-1][0] if re.search(_GANCHOS[-1][1], simples(f"{titulo} {conteudo}")) else "Outros assuntos"


def limites(de: date, ate: date) -> tuple[datetime, datetime]:
    """[início do 1º dia, fim do último dia), no horário de Brasília."""
    return (datetime(de.year, de.month, de.day, tzinfo=BRASILIA),
            datetime(ate.year, ate.month, ate.day, tzinfo=BRASILIA) + timedelta(days=1))


def ultima_semana_fechada(hoje: date) -> tuple[date, date]:
    """Sábado a sexta: a última sexta que já terminou e o sábado antes dela. O relatório sai no sábado."""
    fim = hoje - timedelta(days=((hoje.weekday() - 4) % 7) or 7)
    return fim - timedelta(days=6), fim


def eh_anuncio(l: dict[str, Any]) -> bool:
    return (l.get("origem") or {}).get("origem") == "anuncio"


def eh_quiz(l: dict[str, Any]) -> bool:
    return (l.get("origem") or {}).get("fonte") == "inlead"


def contar(leads: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(leads)
    c = {"leads": n, "conversaram": sum(l["resp"] > 0 for l in leads),
         "qualificados": sum((l["nivel"] >= 2 or bool(l["analise"])) and not l["desq"] for l in leads),
         "desqualificados": sum(bool(l["desq"]) for l in leads),
         "gerados": sum(l["em_n4"] is not None for l in leads),
         "contratos": sum(l["assinado_em"] is not None for l in leads)}
    return c | {"conversa_pct": pct(c["conversaram"], n), "qualificacao_pct": pct(c["qualificados"], n),
                "conversao": pct(c["contratos"], n)}


def _posicao(l: dict[str, Any]) -> str | None:
    """"Facebook_Mobile_Reels" -> "Facebook Reels", venha no utm_term ou no utm_medium."""
    for v in (l.get("termo"), l.get("meio")):
        if v and re.match(r"(facebook|instagram)_", v.strip(), re.I):
            return v.strip().replace("_Mobile", "").replace("_", " ")
    return None


def _nome_utm(l: dict[str, Any]) -> tuple[str, bool]:
    """(nome do anúncio, se veio só o número). Sem nome de anúncio, vale o da campanha; só com número, o fim dele."""
    for v in (l.get("anuncio"), l.get("campanha")):
        if v and v.strip() and not re.fullmatch(r"[\d\s]+", v):
            return re.sub(r"\s+", " ", v).strip(), False
    numero = (l.get("anuncio") or l.get("campanha") or "").strip()
    return (f"Anúncio de número final {numero[-7:]}", True) if numero else ("Sem identificação", False)


def inlead(leads: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Os leads do quiz da Inlead: total, por anúncio e por posição. None = ninguém respondeu no período (a página não sai)."""
    if not leads:
        return None

    def grupos(chave: Any) -> list[dict[str, Any]]:
        juntos: dict[str, list[dict[str, Any]]] = {}
        for l in leads:
            if nome := chave(l):
                juntos.setdefault(nome, []).append(l)
        return sorted(({"nome": k, **contar(v)} for k, v in juntos.items()), key=lambda g: (-g["leads"], -g["contratos"], g["nome"]))
    return {"total": contar(leads), "anuncios": grupos(lambda l: _nome_utm(l)[0]), "posicoes": grupos(_posicao), "so_numero": sum(_nome_utm(l)[1] for l in leads)}


def chance_maior(k1: int, n1: int, k2: int, n2: int, forca: float = 0) -> float:
    """Chance (0 a 1) de a taxa verdadeira do 1º grupo ser maior que a do 2º, com as duas incertas (soma das Betas).
    `forca`: o 1º parte da média do 2º, com esse peso em leads, para 1 contrato em 8 leads não parecer melhor que 9 em 100.
    Sem ela, os dois começam do zero (Instagram contra Facebook, noite contra dia)."""
    if not n1 or not n2:
        return 0.5
    media = min(max(k2 / n2, 0.002), 0.998)
    passos = 1200
    xs = [(i + 0.5) / passos for i in range(passos)]

    def densidade(a: float, b: float) -> list[float]:
        log_b = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
        return [math.exp((a - 1) * math.log(x) + (b - 1) * math.log1p(-x) - log_b) / passos for x in xs]
    f1 = densidade((media * forca or 0.5) + k1, ((1 - media) * forca or 0.5) + n1 - k1)
    f2 = densidade(k2 + 0.5, n2 - k2 + 0.5)
    acumulada = total = 0.0
    for p1, p2 in zip(f1, f2):
        total += p1 * (acumulada + p2 / 2)
        acumulada += p2
    return round(min(1.0, total / (sum(f1) * acumulada)), 3)


def faixa_normal(media: float) -> tuple[int, int]:
    """Quantos contratos cabem numa semana comum de quem tem essa média (80 de cada 100 semanas). Contagem pequena oscila:
    com média 8, de 5 a 12 é normal."""
    p, soma, k, menor = math.exp(-media), 0.0, 0, None
    while True:
        soma += p
        if menor is None and soma >= 0.10:
            menor = k
        if soma >= 0.90:
            return menor or 0, k
        k += 1
        p *= media / k


def taxa_ajustada(k: int, n: int, media: float) -> float:
    """Só para ordenar: 1 contrato em 10 leads não passa na frente de 4 em 35. Nunca aparece no relatório."""
    return (k + FORCA_DA_MEDIA * media) / (n + FORCA_DA_MEDIA)


def chance_pontos(c: dict[str, Any], outros: dict[str, Any]) -> float:
    """Chance de o criativo render mais pontos por lead que os outros (contrato 1, perfil sem contrato 0,5). O criativo parte
    da média dos outros com o peso de FORCA_DA_MEDIA leads."""
    def partes(x: dict[str, Any]) -> tuple[float, float]:
        return x["contratos"] / x["leads"], max(0, x["qualificados"] - x["contratos"]) / x["leads"]
    (k1, q1), (k2, q2), w = partes(c), partes(outros), PONTO_DO_PERFIL
    n, media = c["leads"], k2 + w * q2
    variancia = max(k2 * (1 - media) ** 2 + q2 * (w - media) ** 2 + (1 - k2 - q2) * media ** 2, 1e-4)
    puxada = (n * (k1 + w * q1) + FORCA_DA_MEDIA * media) / (n + FORCA_DA_MEDIA)
    z = (puxada - media) / math.sqrt(variancia * (1 / (n + FORCA_DA_MEDIA) + 1 / outros["leads"]))
    return round(0.5 * (1 + math.erf(z / math.sqrt(2))), 3)


def chances(c: dict[str, Any], outros: dict[str, Any]) -> dict[str, float]:
    """Chance de o criativo ser melhor que os outros anúncios do cliente em cada etapa e em pontos."""
    n = outros["leads"]
    if n < MIN_COMPARACAO:
        return dict.fromkeys(("conversaram", "qualificados", "contratos", "pontos"), 0.5)
    return {campo: chance_maior(c[campo], c["leads"], outros[campo], n, FORCA_DA_MEDIA) for campo in ("conversaram", "qualificados", "contratos")
            } | {"pontos": chance_pontos(c, outros)}


def corte(n: int) -> float:
    return CERTEZA if n <= VOLUME_GRANDE else CERTEZA_COM_VOLUME


SITUACOES = {"resultado": "Deu resultado", "trouxe": "Trouxe contrato", "promissor": "Bom sinal", "observar": "Cedo para dizer",
             "sem_retorno": "Não está convertendo"}


def situacao(c: dict[str, Any], outros: dict[str, Any], dias_no_ar: int = DIAS_PARA_CONDENAR) -> str:
    """A situação do criativo contra a soma dos OUTROS anúncios do mesmo cliente:
      resultado     tem contrato e rende mais (contratos e leads com perfil) do que os outros, sem parecer sorte
      trouxe        já tem contrato, mas ainda não dá para dizer que é melhor que os outros (é um fato, não um elogio)
      promissor     sem contrato, com mais gente com perfil do que os outros
      sem_retorno   7 dias no ar, volume, quase nenhum contrato e menos gente conversando ou com perfil do que nos outros
      observar      pouco volume, ou parecido com os outros"""
    n, k, p, certeza = c["leads"], c["contratos"], chances(c, outros), corte(c["leads"])
    taxa, media = 100 * k / n, 100 * outros["contratos"] / outros["leads"] if outros["leads"] else 0.0
    if k and n >= MIN_COMPARACAO and taxa >= max(MIN_CONVERSAO_BOA, media / 2) and (
            p["pontos"] >= certeza or (k >= 3 and p["contratos"] >= 1 - (1 - certeza) / 4)):
        return "resultado"
    novo = dias_no_ar < DIAS_PARA_CONDENAR
    # a conta inteira não converte: comparar um anúncio com o outro esconderia o problema
    if not novo and n >= VOLUME_ALTO and taxa < CONVERSAO_NENHUMA and (media < CONVERSAO_NENHUMA or p["contratos"] <= 1 - CERTEZA_COM_VOLUME):
        return "sem_retorno"
    if not novo and n >= MIN_CONDENAR and taxa <= media / 2 and min(p["qualificados"], p["conversaram"]) <= round(1 - certeza, 3):
        return "sem_retorno"
    if k:
        return "trouxe"
    return "promissor" if n >= MIN_VOLUME and p["qualificados"] >= 0.80 else "observar"


def _agrupar(leads: list[dict[str, Any]], chave: Any) -> dict[Any, list[dict[str, Any]]]:
    g: dict[Any, list[dict[str, Any]]] = {}
    for l in leads:
        g.setdefault(chave(l), []).append(l)
    return g


def agrupar_por_criativo(leads: list[dict[str, Any]], impressoes: dict[str, str] | None = None) -> list[list[dict[str, Any]]]:
    """Os leads de cada criativo (mesmo título e mesmo texto). Cada lead volta com a origem acertada. `impressoes`: id do
    anúncio -> impressão digital da imagem; para o Meta, o mesmo vídeo em 3 anúncios é um criativo só."""
    # O mesmo anúncio às vezes chega sem texto (varia com o aparelho do lead): vale o texto que mais aparece nele.
    textos: dict[Any, Counter[tuple[str, str]]] = {}
    for l in leads:
        o = l["origem"]
        if o.get("conteudo") and o.get("id_anuncio"):
            textos.setdefault(o["id_anuncio"], Counter())[(o.get("titulo") or "", o["conteudo"])] += 1
    certo = {k: v.most_common(1)[0][0] for k, v in textos.items()}
    leads = [l | {"origem": l["origem"] | {"titulo": t[0], "conteudo": t[1]}} if (t := certo.get(l["origem"].get("id_anuncio"))) else l
             for l in leads]

    def texto(l: dict[str, Any]) -> str:
        return re.sub(r"[^a-z0-9]", "", simples(l["origem"].get("titulo")) + simples(l["origem"].get("conteudo"))[:90])

    def com_imagem(l: dict[str, Any]) -> tuple[str, str]:
        quem = id_do_anuncio(l)
        return texto(l), (impressoes or {}).get(quem) or quem
    grupos = _agrupar(leads, lambda l: texto(l) if l["origem"].get("conteudo") else com_imagem(l))
    if len(grupos) < 3:                              # conta que usa o mesmo texto em tudo: compara imagem por imagem
        grupos = _agrupar(leads, com_imagem)
    return list(grupos.values())


def id_do_anuncio(l: dict[str, Any]) -> str:
    """Sem id nem link, vale o próprio texto: senão anúncios diferentes virariam o mesmo no acumulado de 4 semanas."""
    o = l["origem"]
    return str(o.get("id_anuncio") or o.get("url") or f"texto:{simples(o.get('titulo'))}|{simples(o.get('conteudo'))[:90]}")


def _dia(l: dict[str, Any]) -> date:
    return l["criado_em"].astimezone(BRASILIA).date()


def _familia(assunto: str) -> str | None:
    """De que benefício o anúncio fala, pelo assunto; None quando ele não diz."""
    return "bpc" if "BPC" in assunto else "maternidade" if "maternidade" in assunto else None if assunto in ("Outros assuntos", "Região do escritório") else "aa"


def _tirar(c: dict[str, Any], menos: dict[str, Any]) -> dict[str, Any]:
    return {k: c[k] - menos[k] for k in ("leads", "conversaram", "qualificados", "contratos")}


def criativos(leads: list[dict[str, Any]], media: dict[str, Any], acumulado: list[dict[str, Any]] | None = None,
              impressoes: dict[str, str] | None = None, ate: date | None = None) -> list[dict[str, Any]]:
    """`acumulado`: leads de anúncio das últimas 4 semanas (inclui os do período). `ate`: último dia do relatório."""
    acumulado = acumulado or leads
    ate = ate or max(_dia(l) for l in leads)
    comeco = min(map(_dia, acumulado))
    de_4_semanas = contar(acumulado)
    saida = []
    for lista in agrupar_por_criativo(leads, impressoes):
        o = lista[0]["origem"]
        ids = Counter(id_do_anuncio(l) for l in lista)
        links: dict[str, Counter[str]] = {}
        for l in lista:
            if l["origem"].get("url"):
                links.setdefault(id_do_anuncio(l), Counter())[l["origem"]["url"]] += 1
        urls = Counter(l["origem"]["url"] for l in lista if l["origem"].get("url"))
        c, principal = contar(lista), ids.most_common(1)[0][0]
        ac = contar([l for l in acumulado if id_do_anuncio(l) in ids])
        outros = _tirar(de_4_semanas, ac)
        desde = min(_dia(l) for l in acumulado if id_do_anuncio(l) in ids)
        no_ar = (ate - desde).days + 1
        sit, p = situacao(ac, outros, no_ar), chances(ac, outros)
        familia = _familia(gancho(o.get("titulo"), o.get("conteudo")))
        if sit == "trouxe" and not c["contratos"]:            # o contrato é de outra semana: aparece na linha do acumulado
            sit = "promissor" if ac["leads"] >= MIN_VOLUME and p["qualificados"] >= 0.80 else "observar"
        resto = _tirar(media, c)
        por_dia = Counter(l["criado_em"].astimezone(BRASILIA).date().isoformat() for l in lista)
        semanas_com_contrato = len({(l["assinado_em"].astimezone(BRASILIA).date().toordinal()) // 7 for l in acumulado
                                    if l["assinado_em"] and id_do_anuncio(l) in ids})
        saida.append({
            "chave": hashlib.sha256(f"{simples(o.get('titulo'))}|{simples(o.get('conteudo'))}|{principal}".encode()).hexdigest()[:10],
            "nome": nome_do_anuncio(o.get("titulo"), o.get("conteudo")), "texto": texto_do_anuncio(o.get("titulo"), o.get("conteudo")),
            "gancho": gancho(o.get("titulo"), o.get("conteudo")),
            "ids": [i for i, _ in ids.most_common()],             # o anúncio que mais trouxe lead vem primeiro
            # o link do Instagram primeiro: é o que melhor mostra o criativo
            "links": sorted(urls, key=lambda u: ("instagram.com" not in u, -urls[u]))[:6],
            "links_por_id": {i: sorted(c2, key=lambda u: ("instagram.com" not in u, -c2[u]))[:3] for i, c2 in links.items()},
            "plataformas": dict(Counter(l["plataforma"] for l in lista).most_common()),
            "por_plataforma": {k: {x: v for x, v in contar(ls).items() if x in ("leads", "qualificados")} for k, ls in _agrupar(lista, lambda l: l["plataforma"]).items()},
            "desde": desde.isoformat(), "dias_no_ar": no_ar,
            "estreou": desde > comeco + timedelta(days=2),        # a conta já recebia leads de outros anúncios antes dele
            "beneficio": familia,
            "por_dia": dict(sorted(por_dia.items())),             # mostra o dia em que ele puxou mais gente (e se parou de rodar)
            "produtos": dict(Counter(l.get("produto") or "Sem produto" for l in lista).most_common()),
            **c, **motivos.contagem(lista), "situacao": sit, "chances": p,
            # a comparação que o relatório escreve: os outros anúncios, no mesmo período
            "outros": {"leads": resto["leads"], "contratos": resto["contratos"], "conversa_pct": pct(resto["conversaram"], resto["leads"]),
                       "qualificacao_pct": pct(resto["qualificados"], resto["leads"]), "conversao": pct(resto["contratos"], resto["leads"])}
            if resto["leads"] >= MIN_COMPARACAO else None,
            # confirmado: repetiu em semanas diferentes e quase não cabe no acaso
            "confirmado": sit == "resultado" and ac["leads"] >= MIN_CONDENAR and ac["contratos"] >= 3 and semanas_com_contrato >= 2
            and ac["conversao"] >= (pct(outros["contratos"], outros["leads"]) or 0) and max(p["pontos"], p["contratos"]) >= CERTEZA_COM_VOLUME,
            # só aparece quando conta mais do que o período já conta
            "acumulado": ac if ac["leads"] - c["leads"] >= max(5, 0.25 * c["leads"]) or ac["contratos"] > c["contratos"] else None,
            "_ordem": taxa_ajustada(c["contratos"], c["leads"], (media["conversao"] or 0) / 100)})
    for c in saida:                                            # quase tudo o que há para comparar é de outro benefício?
        iguais = sum(x["leads"] for x in saida if x is not c and x["beneficio"] == c["beneficio"])
        c["outro_beneficio"] = bool(c["outros"] and c["beneficio"] and iguais < MIN_COMPARACAO and iguais < c["outros"]["leads"] / 2)
    posto = list(SITUACOES)
    saida.sort(key=lambda c: (posto.index(c["situacao"]), -c["_ordem"], -c["qualificados"], -c["leads"], c["chave"]))
    vistos: Counter[str] = Counter()
    for c in sorted(saida, key=lambda c: (-c["leads"], c["chave"])):      # o que trouxe mais gente fica com o nome limpo
        del c["_ordem"]
        c["anuncios"] = len(c["ids"])
        vistos[c["nome"]] += 1
        if (vez := vistos[c["nome"]]) > 1:
            c["nome"] += f" (versão {vez})"
    return saida


def cartoes(lista: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Os criativos que o relatório mostra com imagem e texto, na ordem: (os que avançaram, os que não convertem, os que
    trouxeram muita gente e ainda não dá para julgar). É para estes que a análise escreve."""
    avancaram = [c for c in lista if c["situacao"] in ("resultado", "trouxe", "promissor")]
    parados = sorted((c for c in lista if c["situacao"] == "sem_retorno"), key=lambda c: -c["leads"])[:CARTOES_PARADOS]
    # 3 cartões por página: com um que não converte, 4 + 1 fecham duas páginas; com 2 ou 3, a segunda é só deles
    cabem = CARTOES if not parados else 4 if len(parados) == 1 else 3
    resto = sorted((c for c in lista if c not in avancaram[:1 + cabem] and c not in parados), key=lambda c: (-c["leads"], c["chave"]))
    if avancaram or parados:                         # o que trouxe muita gente aparece, mesmo sem dar para julgar ainda
        poucos = [c for c in resto if c["leads"] >= MIN_CONDENAR and c["leads"] >= 0.1 * sum(x["leads"] for x in lista)][:2]
        return avancaram[:1 + max(2, cabem - len(poucos))], parados, poucos
    return [], [], resto[:3]


def _novidade(lista: list[dict[str, Any]], de: date) -> dict[str, Any] | None:
    """Os anúncios que estrearam no período contra os que já rodavam, quando os dois lados têm volume."""
    novos = [c for c in lista if c["estreou"] and date.fromisoformat(c["desde"]) >= de]

    def soma(cs: list[dict[str, Any]]) -> dict[str, Any]:
        n, q = sum(c["leads"] for c in cs), sum(c["qualificados"] for c in cs)
        return {"criativos": len(cs), "leads": n, "qualificados": q, "contratos": sum(c["contratos"] for c in cs), "qualificacao_pct": pct(q, n)}
    a, b = soma(novos), soma([c for c in lista if c not in novos])
    if min(a["leads"], b["leads"]) < MIN_CONDENAR or a["leads"] < 0.2 * b["leads"]:
        return None
    return {"desde": min(c["desde"] for c in novos), "novos": a, "antigos": b}


def _queda(serie: list[dict[str, Any]], dias: int) -> dict[str, Any] | None:
    """Os 3 últimos dias trouxeram menos da metade do que vinha por dia."""
    if not 7 <= dias <= 14:
        return None
    antes, depois = [x["leads"] for x in serie[:-3]], [x["leads"] for x in serie[-3:]]
    media, agora = sum(antes) / len(antes), sum(depois) / 3
    return {"antes": round(media), "depois": round(agora), "desde": serie[-3]["dia"]} if media >= 5 and agora < media / 2 else None


def _costume(leads: list[dict[str, Any]], ini: datetime, dias: int, agora: datetime) -> dict[str, Any] | None:
    """Os períodos anteriores do mesmo tamanho, cada um com os contratos que tinha na mesma idade deste. None enquanto não
    há pelo menos 3 completos (conta nova, conta migrada ou sem anúncio identificado)."""
    idade = agora - (ini + timedelta(days=dias))
    blocos = []
    for j in range(1, BLOCOS_ANTES + 1):
        a, b = ini - timedelta(days=dias * j), ini - timedelta(days=dias * (j - 1))
        do_bloco = [l for l in leads if a <= l["criado_em"] < b]
        diretos = {l["criado_em"].astimezone(BRASILIA).date() for l in do_bloco if not (l.get("origem") or {}).get("importado_de")}
        ads = [l for l in do_bloco if eh_anuncio(l)]
        if len(diretos) < dias or len(ads) < COBERTURA_PARA_COMPARAR * sum(not eh_quiz(l) for l in do_bloco):
            break
        c = contar(ads)
        c["contratos"] = sum(l["assinado_em"] is not None and l["assinado_em"] < b + idade for l in ads)
        blocos.append({"de": a.date().isoformat(), "ate": (b - timedelta(days=1)).date().isoformat(), **c, "conversao": pct(c["contratos"], c["leads"])})
    if len(blocos) < 3:
        return None
    media = sum(b["contratos"] for b in blocos) / len(blocos)
    menor, maior = faixa_normal(media)
    return {"blocos": blocos[::-1], "contratos": round(media, 1), "leads": round(sum(b["leads"] for b in blocos) / len(blocos)),
            "normal": [menor, maior]}


def _serie(ads: list[dict[str, Any]], de: datetime, ate: datetime) -> list[dict[str, Any]]:
    """Dia a dia até 14 dias; acima disso, em blocos de 7 dias."""
    total = (ate - de).days
    passo = 1 if total <= 14 else 7
    saida = []
    for i in range(0, total, passo):
        a, b = de + timedelta(days=i), min(ate, de + timedelta(days=i + passo))
        fim = b - timedelta(days=1)
        saida.append({"rotulo": DIAS[a.weekday()] if passo == 1 else f"{a:%d/%m}", "dia": f"{a:%d/%m}" if passo == 1 else f"a {fim:%d/%m}",
                      **contar([l for l in ads if a <= l["criado_em"] < b])})
    return saida


def montar(leads: list[dict[str, Any]], de: date, ate: date, agora: datetime, escritorio: str = "",
           impressoes: dict[str, str] | None = None) -> dict[str, Any]:
    """`leads`: do escritório, com criado_em, assinado_em, em_n4, nivel, analise, desq, resp, resposta_s, origem, plataforma,
    uf, motivo_estado, motivo_texto, fatos, produto e ultima_em. `de` e `ate`: primeiro e último dia, os dois inclusos."""
    ini, fim = limites(de, ate)
    dias = (fim - ini).days

    def no(em: datetime | None, a: datetime, b: datetime) -> bool:
        return em is not None and a <= em < b
    do_periodo = [l for l in leads if no(l["criado_em"], ini, fim)]
    ads = [l for l in do_periodo if eh_anuncio(l)]
    corte = agora - timedelta(hours=48)
    for l in ads:
        l["motivo"] = motivos.motivo(l, recente=(l.get("ultima_em") or l["criado_em"]) > corte)
    antes = [l for l in leads if no(l["criado_em"], ini - timedelta(days=dias), ini)]
    ate_4_semanas = [l for l in leads if eh_anuncio(l) and no(l["criado_em"], min(ini, fim - timedelta(days=DIAS_ACUMULADO)), fim)]
    assinados = [l for l in leads if no(l["assinado_em"], ini, fim)]
    total = contar(ads)
    lista = criativos(ads, total, ate_4_semanas, impressoes, ate) if ads else []
    serie = _serie(ads, ini, fim)
    # O período anterior só serve de comparação se o escritório já recebia leads direto aqui em todos os dias dele (conta
    # que migrou no meio da semana parece ter "dobrado" sem ter mudado nada).
    dias_antes = {l["criado_em"].astimezone(BRASILIA).date() for l in antes if not (l.get("origem") or {}).get("importado_de")}
    antes_completo = len(dias_antes) >= dias
    cobertura_antes = sum(map(eh_anuncio, antes)) / len(antes) if antes_completo and antes else 0

    # Contrato leva dias: o período anterior entra com os que tinha na mesma idade deste, e com os de hoje à parte.
    antes_ads = [l for l in antes if eh_anuncio(l)]
    anterior = contar(antes_ads) if cobertura_antes >= COBERTURA_PARA_COMPARAR else None
    if anterior:
        na_idade = sum(l["assinado_em"] is not None and l["assinado_em"] < ini + (agora - fim) for l in antes_ads)
        anterior |= {"contratos_hoje": anterior["contratos"], "contratos": na_idade, "conversao": pct(na_idade, len(antes_ads))}

    def hora(l: dict[str, Any]) -> int:
        return l["criado_em"].astimezone(BRASILIA).hour
    faixas = [{"nome": n, "horas": f"{a}h às {b}h", **contar([l for l in ads if a <= hora(l) < b])} for n, a, b in FAIXAS]
    ganchos = [{"nome": k, **contar(v), "grupos": motivos.contagem(v)["grupos"]}
               for k, v in _agrupar(ads, lambda l: gancho(l["origem"].get("titulo"), l["origem"].get("conteudo"))).items()]
    ganchos.sort(key=lambda g: (-g["leads"], g["nome"]))
    plataformas = [{"nome": {"facebook": "Facebook", "instagram": "Instagram"}.get(k, "Outra"), "codigo": k, **contar(v)}
                   for k, v in _agrupar(ads, lambda l: l["plataforma"]).items()]
    plataformas.sort(key=lambda p: -p["leads"])
    estados = [{"uf": k.upper(), **contar(v)} for k, v in _agrupar(ads, lambda l: l.get("uf")).items() if k]
    estados.sort(key=lambda e: (-e["leads"], e["uf"]))
    produtos = [{"nome": k, **contar(v)} for k, v in _agrupar(ads, lambda l: l.get("produto") or "Sem produto").items()]
    produtos.sort(key=lambda p: -p["leads"])
    horas = [(l["assinado_em"] - l["criado_em"]).total_seconds() / 3600 for l in ads if l["assinado_em"] and l["assinado_em"] >= l["criado_em"]]
    esperas = [l["resposta_s"] for l in ads if (l.get("resposta_s") or -1) >= 0]
    sem_quiz = [l for l in do_periodo if not eh_quiz(l)]
    return {
        "versao": VERSAO, "tipo": "trafego", "escritorio": escritorio, "de": de.isoformat(), "ate": ate.isoformat(), "dias": dias,
        "gerado_em": agora.astimezone(BRASILIA).isoformat(timespec="minutes"),
        "total": total | motivos.contagem(ads) if ads else total | {"motivos": [], "grupos": {g: 0 for g in motivos.GRUPOS}},
        "criativos": lista, "ganchos": ganchos, "plataformas": plataformas, "serie": serie, "faixas": faixas,
        "estados": estados, "produtos": produtos, "perfil": motivos.perfil(ads),
        "n_anuncios": sum(max(1, len(c["ids"])) for c in lista),
        "horas_ate_assinar": round(median(horas), 1) if horas else None,
        "resposta_s": round(median(esperas)) if len(esperas) >= MIN_VOLUME else None,     # espera do lead pela 1ª resposta
        "todos": {"leads": len(do_periodo), "antes": len(antes) if antes_completo else None, "quiz": sum(map(eh_quiz, do_periodo)),
                  "sem_anuncio": sum(not eh_anuncio(l) for l in sem_quiz)},
        "cobertura_pct": pct(len(ads), len(sem_quiz)),       # quanto dos leads do período tem o anúncio identificado
        # de onde vieram os contratos assinados nos dias do relatório (é o total que o painel mostra)
        "assinados_periodo": {"total": len(assinados), "do_periodo": sum(eh_anuncio(l) and l["criado_em"] >= ini for l in assinados),
                              "de_antes": sum(eh_anuncio(l) and l["criado_em"] < ini for l in assinados),
                              "outras_origens": sum(not eh_anuncio(l) for l in assinados)},
        "novidade": _novidade(lista, de), "queda": _queda(serie, dias),
        "feriados": [x["dia"] for x in serie if x["dia"] in DATAS_FORA_DO_NORMAL] if dias <= 14 else [],
        "anterior": anterior,
        "costume": _costume(leads, ini, dias, agora) if dias <= 7 else None,
        # quem chegou nas últimas 48 h antes de o relatório ser gerado ainda está conversando: a conversão ainda sobe
        "recentes": sum(l["criado_em"] > corte for l in ads),
    }


def na_triagem(x: dict[str, Any]) -> int:
    """Quem parou na triagem (o SDR): mandou só a primeira mensagem ou sumiu no meio das perguntas."""
    return sum(m["n"] for m in x.get("motivos") or [] if m["codigo"] in ("so_abriu", "parou"))


def pontos_de_atencao(d: dict[str, Any]) -> list[dict[str, Any]]:
    """Os criativos que perdem gente demais na triagem (dono, 28/12): volume, mais da metade parada ali, acima dos outros
    anúncios e com menos qualificados que eles. Do que mais perde ao que menos perde."""
    t, total, saida = d["total"], na_triagem(d["total"]), []
    for c in d["criativos"]:
        n, k, fora = c["leads"], na_triagem(c), t["leads"] - c["leads"]
        if n < MIN_VOLUME or c["situacao"] == "resultado":
            continue
        if fora < MIN_VOLUME:                         # anúncio sozinho, sem com quem comparar: só quando é claro
            if n >= MIN_CONDENAR and k > 0.6 * n and (c["qualificacao_pct"] or 0) < 5:
                saida.append({"chave": c["chave"], "nome": c["nome"], "leads": n, "parados": k, "pct": pct(k, n), "pct_outros": None, "qualificados": c["qualificados"]})
            continue
        q_fora = pct(t["qualificados"] - c["qualificados"], fora) or 0
        if k > n / 2 and chance_maior(k, n, total - k, fora) >= 0.8 and (c["qualificacao_pct"] or 0) < q_fora:
            saida.append({"chave": c["chave"], "nome": c["nome"], "leads": n, "parados": k, "pct": pct(k, n), "pct_outros": pct(total - k, fora), "qualificados": c["qualificados"]})
    return sorted(saida, key=lambda c: (-c["parados"], c["nome"]))


def fatos(d: dict[str, Any]) -> list[str]:
    """O que aconteceu no período e muda o jeito de ler os números. Vai na capa, em qualquer análise."""
    saida = []
    if (d["cobertura_pct"] or 0) < COBERTURA_BOA and d["todos"]["sem_anuncio"] >= 5:
        n, todos = d["total"]["leads"], d["total"]["leads"] + d["todos"]["sem_anuncio"]
        saida.append(f"Só {n} dos {todos} leads {'veio' if n == 1 else 'vieram'} com o anúncio identificado: este relatório fala {'dele' if n == 1 else 'deles'}.")
    if quiz := (d.get("inlead") or {}).get("total"):
        saida.append(f"Fora estes, o Inlead trouxe {plural(quiz['leads'], 'lead', 'leads')}" + (f" e {plural(quiz['contratos'], 'contrato', 'contratos')}" if quiz["contratos"] else "") + ": ver a página dele.")
    if v := d.get("novidade"):
        a, b, dia = v["novos"], v["antigos"], v["desde"]
        saida.append(f"{a['leads']} leads vieram de {plural(a['criativos'], 'criativo que estreou', 'criativos que estrearam')} a partir de {dia[8:10]}/{dia[5:7]}: "
                     f"{pc(a['qualificacao_pct'])} qualificados, contra {pc(b['qualificacao_pct'])} nos que já rodavam.")
    if q := d.get("queda"):
        saida.append(f"Os leads caíram de {q['antes']} para {q['depois']} por dia desde {q['desde']}.")
    if f := d.get("feriados"):
        saida.append(f"O período pegou {'o Natal' if '25/12' in f or '24/12' in f else 'a virada do ano'}: parte dos números sai do normal.")
    return saida


# ------------------------------------------------------------------ como os números viram texto
def num(v: float | None, sufixo: str = "%") -> str:
    if v is None:
        return "—"
    return (f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}").replace(".", ",") + sufixo


def pc(v: float | None) -> str:
    """Porcentagem para ler: sem casa decimal a partir de 10%."""
    return num(v if v is None or v < 10 else round(v))


def plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def curto(nome: str, n: int = 52) -> str:
    """Corta no fim de uma palavra. O "(versão 2)" nunca é cortado: é o que separa um anúncio do outro."""
    if len(nome) <= n:
        return nome
    versao = m.group(0) if (m := re.search(r" \(versão \d+\)$", nome)) else ""
    return nome[:n - len(versao)].rsplit(" ", 1)[0].rstrip(" ,.;:…") + "…" + versao


def reais(v: float) -> str:
    inteiro = f"{v:,.2f}" if v < 1000 and not float(v).is_integer() else f"{v:,.0f}"
    return "R$ " + inteiro.replace(",", "#").replace(".", ",").replace("#", ".")
