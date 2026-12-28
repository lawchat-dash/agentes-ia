"""Formatador: deixa o texto com cara de WhatsApp e calcula a pausa antes de cada envio."""

from __future__ import annotations

import re

LIMITE_POR_MENSAGEM = 320


# Chips internos do prompt (nunca chegam ao lead): "@Comercial", "@Agente Closer", "@Transferência: X",
# "→ @Análise da equipe", "acionar tool `x`". Se a IA copiar um deles na resposta, ele sai aqui, antes do envio.
_PAPEIS_CHIP = (r"SDR|Comercial|Closer|Coleta de Dados|Acompanhamento Assinatura|Assinatura|Desqualificado|"
                r"Per[ií]odo de Gra[cç]a|An[aá]lise da equipe|Buscar CEP|ZapSign")
_CHIP_INTERNO = re.compile(
    r"(?:→\s*)?@(?:Transfer[eê]ncia:\s*[\wÀ-ÿ ]+?(?=[.,;!?\n]|$)|(?:Agente\s+)?(?:" + _PAPEIS_CHIP + r")(?![\wÀ-ÿ]))"
    r"|acionar\s+(?:a\s+)?tool\s+`[^`]*`", re.IGNORECASE)


def tirar_chips(texto: str) -> str:
    """Tira os chips internos do prompt de um texto que vai para o lead (e-mail com @ não é chip: fica)."""
    if "@" not in texto and "tool" not in texto.lower():
        return texto
    limpo = _CHIP_INTERNO.sub("", texto)
    limpo = re.sub(r"[ \t]+([,.;!?])", r"\1", limpo)
    # "para o ." que sobrou. A palavra precisa vir depois de espaço: ".com.br" de e-mail e site não é sobra (11/12, o
    # e-mail do Gasparotto saiu "escritorio@advocaciagasparotto..br").
    limpo = re.sub(r"(?:[ \t]+(?:para|pro|pra|com|o|a|ao)\b)+[ \t]*([.!?])", r"\1", limpo)
    return re.sub(r"[ \t]{2,}", " ", limpo).strip()


# Sobras de sistema que o modelo às vezes escreve no texto (cat. 31 da auditoria): chamada de função
# ("functions.zapsign({...})", "to=functions.x"), chaves vazias "{}" / "[]" e JSON solto ({"transferir_para": ""}).
_CHAMADA_DE_FUNCAO = re.compile(r"(?:\bto=)?\b(?:functions|multi_tool_use)\.[A-Za-z_][\w.]*"
                                r"(?:\s*\((?:[^()]|\([^()]*\))*\))?")
_JSON_INLINE = re.compile(r"\{\s*\"[^\"{}\n]*\"\s*:[^{}\n]*\}")
_VAZIOS = re.compile(r"(?<![{\[])(?:\{\s*\}|\[\s*\])(?![}\]])")


def _linha_e_json(linha: str) -> bool:
    import json

    linha = linha.strip()
    if not linha or linha[0] not in "{[" or linha[-1] not in "}]":
        return False
    if linha.startswith("{{") or linha.startswith("[["):        # variável {{X}} e marcador [[audio:x]]: outras travas
        return False
    try:
        json.loads(linha)
        return True
    except ValueError:
        return bool(re.search(r"\"\w+\"\s*:", linha))


def tirar_sobras_de_sistema(texto: str) -> str:
    """Tira do texto ao lead as sobras de sistema: chamada de função, JSON solto e chaves vazias."""
    if not any(c in texto for c in "{[."):
        return texto
    limpo = "\n".join(linha for linha in texto.split("\n") if not _linha_e_json(linha))
    limpo = _CHAMADA_DE_FUNCAO.sub("", limpo)
    limpo = _JSON_INLINE.sub("", limpo)
    limpo = _VAZIOS.sub("", limpo)
    limpo = re.sub(r"[ \t]+([,.;!?])", r"\1", limpo)
    return re.sub(r"[ \t]{2,}", " ", limpo).strip()


def tem_conteudo(texto: str) -> bool:
    """Balão com alguma letra, número ou emoji. Só aspas, pontuação ou chaves ('""', '{}', '...') não vai ao lead."""
    import unicodedata

    return any(c.isalnum() or unicodedata.category(c) == "So" for c in texto or "")


# 17/12 (dono, Sousa & Costa 2f4801c8): o link saiu "https://www. sousaecostaadvogados. com/" e o ". " partiu o balão
# no meio dele. Espaço depois do ponto dentro de um link (www., domínio, .com/.br) volta a ser link inteiro.
_LINK_COM_ESPACO = re.compile(r"((?:https?://|\bwww\.)[^\s]*?)\.\s+(?=(?:www|com|br|org|net|adv|gov|io|me|app|link|"
                              r"[a-z0-9-]+\.(?:com|br|org|net)|[a-z0-9-]+/)\b)", re.I)
_WWW_COM_ESPACO = re.compile(r"(https?://)?\bwww\.\s+(?=[a-z0-9])", re.I)


def link_sem_espacos(texto: str) -> str:
    texto = _WWW_COM_ESPACO.sub(lambda m: (m.group(1) or "") + "www.", texto)
    for _ in range(6):
        novo = _LINK_COM_ESPACO.sub(r"\1.", texto)
        if novo == texto:
            break
        texto = novo
    return texto


def limpar(texto: str, idade_idoso: int = 65) -> str:
    """`idade_idoso`: a do BPC neste escritório (triagem_bpc); só com os 65 da lei o "64 anos ou mais" é erro da IA."""
    # Quebra de linha escrita como texto ("\n", "\\n") que veio copiada do prompt (Desqualificado do Salário-Maternidade
    # v2, 28/11) vira quebra de verdade; barra solta no fim da linha some. O lead nunca recebe "\n".
    # Unicode conferido em todo texto que sai (pedido do dono, 30/11): caractere de controle e surrogate solto saem e o
    # emoji escrito como "\u001F497" volta a ser emoji (app.modelo.saneado).
    from app.modelo import saneado
    texto = saneado(texto)
    texto = re.sub(r"\\+n(?=[\s\\\"“'A-ZÁÉÍÓÚÂÊÔÃÕÇ>*\-•]|$)", "\n", texto)
    texto = re.sub(r"[ \t]*\\+[ \t]*(?=\n|$)", "", texto)
    texto = tirar_sobras_de_sistema(tirar_chips(texto))
    # Teste do dono (30/11): o nome do benefício sai sempre "Salário-Maternidade" (vinha "salário-maternidade" e
    # "salário maternidade" no meio da frase); dentro de link não mexe. "Você sabia disso?" soa hostil: sai.
    texto = re.sub(r"(?<![/\w-])sal[aá]rio[ \t-]+maternidade(?![\w/-])", "Salário-Maternidade", texto, flags=re.I)
    texto = re.sub(r"[ \t]*\b(?:e )?voc[eê] (?:j[aá] )?sabia (?:disso|dessa)\?", "", texto, flags=re.I)
    # Erro de digitação do modelo (12/12, Paloma: "hoje vocêa tem algum advogado"): "vocêa/vocêe/vocêo" volta a "você".
    texto = re.sub(r"\b([Vv])oc[êe](?:a|e|o)\b", r"\1ocê", texto)
    # Migração do Fernando (12/12, conversas do Weaver e teste do agente novo): marcador que vazou para o lead
    # ("[[LINK_ASSINATURA_CONTRATO]]", "[Enviando áudio de honorários]", "[nome do beneficiário] já recebe...") e a idade
    # errada do BPC idoso ("idoso com 64 anos ou mais": é 65).
    texto = re.sub(r"[ \t]*\[\[[A-Z0-9_]+\]\][ \t]*", " ", texto)
    # 14/12 (Fernando, 5c93d3af): "[1/2] Você já recebe algum benefício...?" chegou ao lead (numeração de partes).
    texto = re.sub(r"(?m)^[ \t]*[\[(]\d{1,2}/\d{1,2}[\])][ \t]*", "", texto)
    # Marca de citação da base de conhecimento ("...na época. [1]", Coelho 722e4974, 16/12) não vai ao lead.
    texto = re.sub(r"[ \t]*\[\d{1,2}\](?!\()", "", texto)
    texto = re.sub(r"[ \t]*\[(?:enviando|envio|mandando|anexo|inserir|insira)\b[^\]\n]*\][ \t]*", " ", texto, flags=re.I)
    texto = re.sub(r"\[nome d[oa] (?:benefici[aá]ri[oa]|crian[cç]a|filh[oa]|idos[oa]|pessoa)\]", "quem vai receber", texto,
                   flags=re.I)
    if idade_idoso == 65:
        texto = re.sub(r"\b64 anos ou mais\b", "65 anos ou mais", texto)
        # Auditoria 12/12 (Fernando): "Para pessoas com menos de 64 anos, é preciso ter uma condição de saúde".
        texto = re.sub(r"\b((?:menos|abaixo) d[eo]s?\s+)64 anos\b", r"\g<1>65 anos", texto, flags=re.I)
        # Varredura 12/12 (Fernando, 1ea79564): "a idade ainda não alcançou os 64 anos, e o BPC para idoso é a partir de 65".
        texto = re.sub(r"\b((?:alcan[çc]\w*|complet\w*|atingi\w*|cheg\w* a(?:os)?)\s+(?:os\s+)?)64 anos\b", r"\g<1>65 anos",
                       texto, flags=re.I)
        texto = re.sub(r"\b(a partir d[eo]s? |idade m[ií]nima (?:é |de |e )?(?:de )?)64 anos\b", r"\g<1>65 anos", texto, flags=re.I)
    texto = link_sem_espacos(texto)
    # 20/12 (Fernando 194ba0f9): "CNPJ:" vazio para quem temia golpe. Linha de cadastro sem valor sai (valor na linha de
    # baixo fica). Só CNPJ e OAB: "E-mail:" e "Telefone:" vazios são a lista do que o lead tem de mandar.
    texto = re.sub(r"(?mi)^[^\w\n]*(?:CNPJ|OAB)[ \t]*:[ \t*]*\n"
                   r"(?=[ \t]*[^\s\dh@])", "", texto)
    # 14/12 (Fernando 6063cb6f, b63184ea): "o BPC só paga se o benefício for aprovado"; quem só paga é o lead.
    texto = re.sub(r"\b([oO]) BPC só paga se (?:o benefício )?for aprovado",
                   lambda m: ("Você" if m.group(1) == "O" else "você") + " só paga se o benefício for aprovado", texto)
    texto = re.sub(r"\*\*(.+?)\*\*", r"\1", texto)            # negrito de Markdown
    texto = re.sub(r"^#{1,6}\s*", "", texto, flags=re.MULTILINE)  # títulos
    texto = re.sub(r"^\s*[-•]\s+", "", texto, flags=re.MULTILINE)  # marcadores de lista
    # Travessão colado a pontuação ("[período] —, esse benefício", vaga vazia do modelo do prompt): some antes da troca
    # geral. Sem isso, "—," virava ", ," e o lead recebia "auxílio-doença , , esse benefício".
    texto = re.sub(r"[ \t]*[—–][ \t]*(?=[,.;:!?])", "", texto)
    texto = texto.replace(" — ", ", ").replace("—", ", ").replace(" – ", ", ")
    texto = re.sub(r"[ \t]*,(?:[ \t]*,)+", ",", texto)                # ", ," -> ","
    texto = re.sub(r"[ \t]+([,.;!?])", r"\1", texto)                 # espaço antes da pontuação ([ \t]: não junta linhas)
    texto = re.sub(r"[ \t]+", " ", texto)
    if len(re.findall(r"[✅✔☑]", texto)) >= 2 or re.match(r"\s*[✅✔☑]", texto):
        # Lista de vantagens (pedido do dono, 29/11): a frase de abertura, cada ✅ e a pergunta do fim vão cada um no seu
        # balão ("...é aprovado. ✅ Uma renda ... ✅ Vale mesmo... Faz sentido pra você?" vinha num balão só).
        texto = re.sub(r"\s*([✅✔☑])", r"\n\n\1", texto).strip()
        itens = texto.split("\n\n")
        # Teste do dono (04/12, Auxílio): "✅ ... ✅ ... Essas vantagens fariam diferença no seu dia a dia? ✅ ..." e a
        # pergunta saía no meio da lista. Pergunta dentro de um ✅ que não é o último vai para o fim da lista.
        perguntas_do_meio = []
        for n, item in enumerate(itens[:-1]):
            if re.match(r"[✅✔☑]", item) and (achada := re.search(r"(?<=[.!])\s+([^.!?\n✅✔☑]+\?)\s*$", item)):
                itens[n] = item[:achada.start()].strip()
                perguntas_do_meio.append(achada.group(1).strip())
        if perguntas_do_meio:
            itens[-1] = itens[-1].rstrip() + " " + " ".join(perguntas_do_meio)
        ultimo = itens[-1]
        if (pergunta := re.search(r"(?<=[.!])\s+([^.!?\n]+\?)\s*$", ultimo)) and re.match(r"[✅✔☑]", ultimo):
            itens[-1:] = [ultimo[:pergunta.start()].strip(), pergunta.group(1).strip()]
        texto = "\n\n".join(itens)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


# Linha que é dado ou item, não frase: "CNPJ: ...", "📍 Endereço ...", "1. ...", "✅ ...". Bloco com uma dessas fica junto.
_LINHA_DE_DADO = re.compile(r"^(?:[^\w\s\"“'(¿¡]|\d+[.)]\s|[\wÀ-ÿ ]{1,25}:\s)")
# Fecha a frase com ponto, exclamação ou emoji. Linha que termina em "?" ou ":" puxa o que vem depois (a lista de
# documentos abaixo de "Você possui algum desses documentos?"): fica no mesmo balão.
_FIM_DE_FRASE = re.compile(r"(?:[.!…]|[^\w\s.,;:!?…\"”')\]])\s*$")


def _frases_por_linha(paragrafo: str) -> list[str]:
    """Teste do dono (12/12, Paloma): o roteiro tem duas falas ("...a gente cuida de tudo pra você 💗" e "Pra eu seguir:
    ... advogado?"), o modelo as separou com uma quebra só e as duas iam num balão (o n8n mandava cada linha num balão).
    Linhas que são frases completas (a anterior fecha a frase, a seguinte começa com maiúscula) viram balões; bloco
    de dados ou lista (CNPJ:, 📍, 1., ✅) e linha curta ficam juntos como estavam."""
    linhas = [l.strip() for l in paragrafo.split("\n") if l.strip()]
    if len(linhas) < 2 or any(_LINHA_DE_DADO.match(l) or len(l) < 25 for l in linhas):
        return [paragrafo]
    grupos = [linhas[0]]
    for linha in linhas[1:]:
        if _FIM_DE_FRASE.search(grupos[-1]) and linha[0].isupper():
            grupos.append(linha)
        else:
            grupos[-1] = f"{grupos[-1]}\n{linha}"
    return grupos


# Fim de frase para a quebra de texto longo: ponto, exclamação ou interrogação seguido de espaço, menos depois de
# abreviação (14/12, Paloma ce8324f9: "📍 Endereço Av." num balão e "Nelson Cardoso, 309..." no outro).
_ABREVIACOES = ("Av", "av", "R", "Rod", "Al", "Pç", "Pça", "Trav", "Dr", "Dra", "Sr", "Sra", "Srta", "Prof", "Profa",
                "nº", "Nº", "n", "N", "No", "no", "Ap", "Apto", "apto", "Ed", "Bl", "Cj", "Qd", "Lt", "Km", "km",
                "Ltda", "Cia", "Est", "Jd", "Jr", "St", "Vl", "Pq", "Res", "Cond", "Sto", "Sta", "Rua", "art", "Art")
_FIM_PARA_QUEBRAR = re.compile("".join(rf"(?<!\b{re.escape(a)}\.)" for a in _ABREVIACOES) + r"(?<!\s[A-Z]\.)(?<=[.!?])\s+")


def _pedacos(paragrafo: str) -> list[tuple[str, str]]:
    """Pedaços que podem ir para balões diferentes, com o separador que os liga ao anterior: cada linha de um bloco de
    várias linhas (dado, lista) e, dentro de uma linha, cada frase."""
    pedacos: list[tuple[str, str]] = []
    for linha in (l.strip() for l in paragrafo.split("\n") if l.strip()):
        for n, frase in enumerate(f for f in _FIM_PARA_QUEBRAR.split(linha) if f.strip()):
            pedacos.append((frase, " " if n else "\n"))
    return pedacos


def dividir(texto: str, limite: int = LIMITE_POR_MENSAGEM) -> list[str]:
    """Quebra texto longo em mensagens menores: por parágrafo, por linha que é frase completa e depois por frase (num
    bloco de várias linhas, por linha: o endereço não se parte no meio)."""
    partes: list[str] = []
    paragrafos = [f for p in texto.split("\n\n") if p.strip() for f in _frases_por_linha(p.strip())]
    for paragrafo in (p.strip() for p in paragrafos):
        if not paragrafo:
            continue
        if len(paragrafo) <= limite or _LINK.search(paragrafo):
            # Com link (site, Instagram, mídia): vai inteiro num balão só, nunca partido (17/12, dono).
            partes.append(paragrafo)
            continue
        atual = ""
        for frase, separador in _pedacos(paragrafo):
            if atual and len(atual) + 1 + len(frase) > limite:
                partes.append(atual)
                atual = frase
            else:
                atual = f"{atual}{separador}{frase}" if atual else frase
        if atual:
            partes.append(atual)
    return partes


def tempo_de_digitacao(texto: str) -> float:
    """Pausa antes de enviar, proporcional ao tamanho, entre 1,5 e 8 segundos."""
    return round(min(8.0, max(1.5, len(texto) * 0.04)), 1)


TETO_DE_BALOES = 5
LIMITE_DO_BALAO_JUNTADO = 1000
_LINK = re.compile(r"https?://|www\.", re.IGNORECASE)


def _fixa(parte: dict[str, object], ultima_pergunta: bool) -> bool:
    """Parte que não se junta a outra: mídia, link (fica sozinho para o WhatsApp mostrar a prévia), a frase de entrada
    de outro agente (marcada "fixa") e a pergunta final."""
    if parte.get("tipo") != "texto" or parte.get("fixa"):
        return True
    texto = str(parte.get("texto") or "")
    return bool(_LINK.search(texto)) or ultima_pergunta


def juntar_excedente(partes: list[dict[str, object]], teto: int = TETO_DE_BALOES,
                     limite: int = LIMITE_DO_BALAO_JUNTADO) -> list[dict[str, object]]:
    """Mais de `teto` balões: junta textos vizinhos (com linha em branco) até caber, sem passar de `limite` caracteres
    por balão. Mídia e link ficam sozinhos; a última pergunta fica isolada. Junta primeiro os pares menores, na
    ordem; nunca corta conteúdo (se não houver par que caiba, fica acima do teto)."""
    if teto < 1 or len(partes) <= teto:
        return partes
    saida = [dict(p) for p in partes]
    textos = [i for i, p in enumerate(saida) if p.get("tipo") == "texto"]
    ultima = textos[-1] if textos and str(saida[textos[-1]].get("texto") or "").rstrip().endswith("?") else None
    fixas = {id(p) for i, p in enumerate(saida) if _fixa(p, i == ultima)}
    while len(saida) > teto:
        melhor: tuple[int, int] | None = None                    # (tamanho juntado, posição)
        for i in range(len(saida) - 1):
            a, b = saida[i], saida[i + 1]
            if id(a) in fixas or id(b) in fixas:
                continue
            tamanho = len(str(a["texto"])) + 2 + len(str(b["texto"]))
            if tamanho <= limite and (melhor is None or tamanho < melhor[0]):
                melhor = (tamanho, i)
        if melhor is None:
            break
        i = melhor[1]
        texto = f"{saida[i]['texto']}\n\n{saida[i + 1]['texto']}"
        saida[i:i + 2] = [{**saida[i], "texto": texto, "espera_s": tempo_de_digitacao(texto)}]
    return saida


def redividir(partes: list[dict[str, object]], limite: int) -> list[dict[str, object]]:
    """Tamanho das mensagens escolhido no agente (config["caracteres_por_mensagem"]): junta os textos vizinhos e quebra
    de novo em mensagens de até `limite` caracteres, por parágrafo e frase (sem cortar palavra). Mídia e link ficam
    sozinhos, como sempre. limite <= 0: deixa como está."""
    if limite <= 0:
        return partes
    saida: list[dict[str, object]] = []
    bloco: list[str] = []

    def fechar() -> None:
        if bloco:
            for parte in dividir("\n\n".join(bloco), limite):
                saida.append({"tipo": "texto", "texto": parte, "espera_s": tempo_de_digitacao(parte)})
            bloco.clear()

    for parte in partes:
        texto = str(parte.get("texto") or "")
        if parte.get("tipo") != "texto" or _LINK.search(texto) or parte.get("fixa"):
            fechar()
            saida.append(parte)
        else:
            bloco.append(texto)
    fechar()
    return saida


def _sem_espaco(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


def isolar_frases(partes: list[dict[str, object]], frases: list[str]) -> list[dict[str, object]]:
    """A frase de entrada de outro agente ("Maravilha! Nós podemos te ajudar…") sai SEMPRE sozinha, numa mensagem só
    dela, e não se junta a outra depois. O texto antes e depois dela vira mensagem própria."""
    frases = [f for f in (_sem_espaco(str(x or "")) for x in frases) if len(f) >= 12 and "{{" not in f]
    if not frases:
        return partes
    saida: list[dict[str, object]] = []
    for parte in partes:
        texto = _sem_espaco(str(parte.get("texto") or ""))
        achada = next((f for f in sorted(frases, key=len, reverse=True) if parte.get("tipo") == "texto" and f in texto), None)
        if not achada:
            saida.append(parte)
            continue
        antes, _, depois = texto.partition(achada)
        # A frase cadastrada sem ponto final ("...com carinho") e a IA com ponto: o "." que sobrava virava um balão
        # sozinho ou abria o seguinte (". Qual é o seu nome completo?"). A pontuação colada fica com a frase.
        if (resto := re.match(r"^[.!?…]+", depois.lstrip())) and not achada.endswith((".", "!", "?", "…")):
            achada += resto.group(0)
            depois = depois.lstrip()[resto.end():]
        depois = depois if tem_conteudo(depois) else ""
        for pedaco, fixa in ((antes.strip(), False), (achada, True), (depois.strip(), False)):
            if pedaco:
                saida.append({**parte, "texto": pedaco, "espera_s": tempo_de_digitacao(pedaco), **({"fixa": True} if fixa else {})})
    return saida


def formatar(mensagens: list[dict[str, str]], idade_idoso: int = 65) -> list[dict[str, object]]:
    saida: list[dict[str, object]] = []
    for mensagem in mensagens:
        if mensagem["tipo"] == "midia":
            saida.append({"tipo": "midia", "chave": mensagem.get("chave", ""), "espera_s": 2.0,
                          **({"url": mensagem["url"]} if mensagem.get("url") else {})})
            continue
        for parte in dividir(limpar(mensagem["texto"], idade_idoso)):
            if not tem_conteudo(parte):
                continue                                  # sobra sem nenhuma letra (só aspas, chaves): não vai
            saida.append({"tipo": "texto", "texto": parte, "espera_s": tempo_de_digitacao(parte)})
    return saida
