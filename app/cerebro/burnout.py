"""Auxílio-Acidente Burnout (dono, 22/12/2026): variação do Auxílio-Acidente para quem adoeceu pelo trabalho.

O produto é da família auxilio_acidente e usa o motor dela inteiro: contas, travas, contrato, assinatura. As perguntas prontas
do motor falam em "acidente", e quem conta um esgotamento não sofreu acidente. Aqui fica só a tradução: o motor lê e escreve
"acidente"; o lead lê "quando isso começou". O lead de acidente comum que chega por este produto não é traduzido."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

# Falas já normalizadas (sem acento, minúsculas, sem pontuação).
ADOECIMENTO = re.compile(
    r"\b(?:b[aou]+r?n ?a?o?u?l?t\w*|bunaol?t\w*|bornol|borno|bornauot|bounart|bernaut|borbout|bernalde|bornaldo|pornaut|z ?73|f ?(?:32|33|41|43)|colapsei|deu (?:um )?apagao|sindrome do esgotamento|esgotament\w*|esgotad[oa]s?|estafa\w*|depress\w*|ansiedade|ansios[oa]|panico|"
    r"estress\w*|stress|chorava (?:o dia todo|todo dia|escondid[oa])|nevoa mental|transtorno\w*|crises? (?:de (?:choro|nervos\w*|ansiedade|panico)|nervosas?)|surt(?:o|ei)|"
    r"psicolog\w*|psiquiatr\w*|saude mental|mentalmente|assedio|assediad[oa]|humilha\w*)\b")
_ACIDENTE = re.compile(
    r"\b(?:cai (?:d[aeo]|n[ao]|com)|caiu (?:d[aeo]|n[ao]|em cima)|queda|bati (?:de|a|o|com|na|no)|batida|atropel\w*|cortei|"
    r"fratur\w*|hernia\w*|coluna|tendinite|bursite|(?:tenho|tive|com|de) ler\b|dort|tunel do carpo|perda auditiva|quebrei|quebrou|torci|machuquei|esmag\w*|amput\w*|de moto|de carro|"
    r"(?:sofri|tive|foi) (?:um )?acidente|acidentei|acidente de (?:moto|carro|transito|bicicleta|trajeto|percurso))\b")
_NAO_CONTA = re.compile(r"\bauxilio ?acidente\b|\b(?:nao|nunca) (?:sofri|tive|foi|houve|teve) (?:\w+ )?acidentes?\b")

# O que liga o adoecimento ao trabalho, além de "por causa do trabalho" (que o motor já lê). "Pressão alta" não entra.
_DO_TRABALHO = re.compile(
    r"\b(?:metas?|cobranca\w*|cobrad[oa]|cobravam|assedios?|assediad[oa]|sobrecarga|sobrecarregad[oa]|humilha\w*|retaliac\w*|remanej\w*|concausa|plant(?:ao|oes)|"
    r"horas? extras?|(?:meu|minha|[oa]|d[oa]|pel[oa]) (?:chefe|chefia|patrao|patroa)|(?:meu|minha) (?:gerente|supervisora?|gestora?)|(?:muita|tanta) pressao|pressao (?:demais|no|do|psicologica|por|da empresa|"
    r"d[oa] (?:chefe|gerente|gestora?))|ambiente (?:toxico|de trabalho)|excesso de trabalho|"
    r"(?:nao tinha|sem) (?:folga|ferias|hora de almoco|horario de almoco)|(?:passei|passava) mal (?:\w+ ){0,3}(?:no|do) (?:trabalho|servico|emprego)|"
    r"(?:estress\w*|esgotamento|doenca|adoecimento) laboral|questao do trabalho|me adoec\w+ (?:la )?n[ao] (?:trabalho|servico|empresa|banco)|"
    r"(?:gerente|chefe|supervisora?|gestora?) (?:era |muito |bem )*(?:ruim|abusiv[oa]|toxic[oa]|grosseir[oa])|"
    r"trabalh\w+ (?:demais|muito|sem (?:folga|parar|descanso))|pelo (?:meu )?(?:trabalho|servico|emprego)|"
    r"(?:estress\w*|esgota\w*|problemas?|abusos?|pressionad[oa]|perseguid[oa]|perseguicao) (?:\w+ )?(?:no|do|com o) (?:meu )?(?:trabalho|servico|emprego))\b")
# "Não aguento mais o trabalho" liga; "não foi do trabalho", "nada a ver com o serviço" não; "não foi só o trabalho" é em parte.
_SEM_TRABALHO = re.compile(r"\b(?:nao|nem) (?:foi|veio|vem|e|era|tem|teve|acho|acredito|creio)(?! so\b| somente\b| apenas\b)(?: \w+){0,5} "
                           r"(?:trabalho|servico|emprego|empresa)\b|\bnada (?:a|com)(?: \w+){0,4} (?:trabalho|servico|emprego|empresa)\b|"
                           r"\b(?:trabalho|servico|emprego|empresa) (?:nao|nem)(?: \w+){0,2} (?:influenci\w+|contribui\w*|ajudou|pior\w+|causou|"
                           r"teve|tem|foi)\b")
# "Foi tudo junto", "piorou bastante": o trabalho não precisa ser a única causa.
_EM_PARTE = re.compile(r"\b(?:tudo junto|um pouco de cada|as duas coisas|os dois|em parte|pior(?:ou|ava|avam|aram)|contribuiu|ajudou|influenciou|tambem)\b")

# (o que o motor escreve, o que o lead de burnout lê). Vale nos dois sentidos: a ida é na resposta; a volta, no histórico que as
# travas do motor leem, para a pergunta já feita continuar contando como feita.
_FRASES: tuple[tuple[str, str], ...] = (
    ("O acidente deixou alguma sequela ou limitação, mesmo que leve, como dor, perda de força ou de movimento?",
     "Ficou alguma dificuldade ou limitação, mesmo que leve, como se concentrar, dormir ou aguentar cobrança?"),
    ("O acidente deixou alguma sequela ou limitação, mesmo que leve?",
     "Hoje ficou alguma dificuldade ou limitação por causa disso, mesmo que leve?"),
    ("Só pra eu não errar: depois do acidente ficou alguma dor, perda de força ou dificuldade, mesmo que leve?",
     "Só pra eu não errar: hoje ficou alguma dificuldade, como se concentrar, dormir ou aguentar cobrança, mesmo que leve?"),
    ("Você tem algum documento médico da época do acidente, como atestado, exame, raio-x ou ficha do hospital ou posto?",
     "Você tem algum documento médico disso, como atestado, receita, laudo do psiquiatra ou relatório do psicólogo?"),
    ("Só pra eu entender certinho: teve algum acidente ou queda, ou algum médico disse que esse problema veio do seu trabalho?",
     "Só pra eu entender certinho: o seu trabalho causou isso ou fez piorar, com cobrança, jornada ou assédio, por exemplo?"),
    ("O Auxílio-Acidente é um valor pago todo mês pelo INSS a quem ficou com sequela de um acidente, mesmo que continue trabalhando.",
     "O Auxílio-Acidente é um valor pago todo mês pelo INSS a quem ficou com alguma dificuldade depois de adoecer pelo trabalho, mesmo "
     "que continue trabalhando."),
    ("pelas datas o seu acidente ficou dentro desse tempo", "pelas datas o seu caso ficou dentro desse tempo"),
    ("auxílio-doença por esse acidente", "auxílio-doença por esse esgotamento"),
    ("Em que mês e ano aconteceu o acidente?", "Em que mês e ano isso começou?"),
    ("E em que mês e ano foi esse acidente mais recente?", "E em que mês e ano começou essa vez mais recente?"),
    ("E o acidente, você lembra mais ou menos em que mês de", "E sobre quando isso começou, você lembra mais ou menos em que mês de"),
    ("na época do acidente", "na época em que isso começou"),
    ("no dia do acidente", "no dia em que isso começou"),
    ("na data do acidente", "na data em que isso começou"),
    ("antes do acidente", "antes de isso começar"),
    ("depois do acidente", "depois que isso começou"),
    ("quando o acidente aconteceu", "quando isso começou"),
    ("como aconteceu o acidente", "como isso começou"),
)
# As perguntas do roteiro do SDR com outras palavras: só na volta.
_SO_NA_VOLTA: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bquando (?:ess[ae]|este|esta|o|a) (?:esgotamento|burnout|depress[ãa]o|ansiedade|crise)s? come[çc]ou(?: a atrapalhar o seu trabalho)?", re.I),
     "quando aconteceu o acidente"),
    (re.compile(r"\bquando isso come[çc]ou", re.I), "quando aconteceu o acidente"),
    (re.compile(r"\bness[ae] [ée]poca\b", re.I), "na época do acidente"),
)


# Conversas reais do n8n (29/12): num produto de adoecimento mental estas frases são risco, não força de expressão.
_RISCO = re.compile(
    r"\b(?:quase (?:fiz|fazia|fez) (?:uma )?(?:besteira|bobagem|merda|loucura)|"
    r"(?:pensei|penso|pensava|pensando|vontade) (?:em |de |ate em )?(?:fazer (?:uma )?(?:besteira|bobagem|loucura)|acabar com tudo|desistir da vida|sumir|desaparecer)|"
    r"so nao tiro (?:a )?minha vida|(?:em morrer|na morte) (?:eu )?(?:ja )?(?:pensei|penso)|(?:pensamentos?|vontade) (?:de |em )(?:me cortar|me machucar|morte|morrer)|"
    r"(?:jogar|joguei|jogava|jogo) (?:o |a |meu |minha )?(?:carro|onibus|moto|caminhao) (?:da|de uma|na) (?:ponte|ribanceira|barranco)|"
    r"(?:queria|quis|quero) (?:sumir|desaparecer|deixar de existir|dormir e nao acordar)|(?:nao vejo|perdi o|sem) (?:mais )?sentido (?:n?a |de |em )?(?:vida|viver))\b")
_NEGA_O_RISCO = re.compile(r"\bnunca (?:pensei|quis|tive vontade)\b|\bnao (?:penso|pensei|quero|tenho vontade)\b")

# Processo contra a empresa (assédio, rescisão) anda junto com o burnout e tem outro advogado: não é o deste pedido.
_CONTRA_A_EMPRESA = re.compile(
    r"\btrabalhist\w*|\brescis\w*|\bverbas\b|\b(?:contra|processo (?:d[aeo]|com|na)|acao (?:d[aeo]|contra)|processei|processando) (?:\w+ )?"
    r"(?:empresa|banco|patrao|empregador|firma|loja|hospital|escola)\b|\b(?:empresa|banco|patrao|firma) (?:ja )?(?:esta|ta|foi) na justica\b|"
    r"\bjustica do trabalho\b|\bcausa (?:contra|do assedio)\b")
_DESTE_PEDIDO = re.compile(r"\bauxilio\b|\binss\b|\bbeneficio\b|\bpericia\b|\bos dois\b|\btudo\b|\btambem (?:cuida|esta|ta)\b")


def risco_a_vida(falas_normais: list[str]) -> bool:
    return any(_RISCO.search(f) and not _NEGA_O_RISCO.search(f) for f in falas_normais)


def advogado_so_da_empresa(fala_normal: str) -> bool:
    """O advogado que o lead citou é o do processo contra a empresa, e ele não disse que cuida também do auxílio."""
    return bool(_CONTRA_A_EMPRESA.search(fala_normal)) and not _DESTE_PEDIDO.search(fala_normal)


_DESCONTA_INSS = re.compile(r"\b(?:descont\w*|contribu\w*|pag\w*|recolh\w*)(?: \w+){0,4} (?:inss|regime geral)\b|\b(?:e|era|sou|vai|ia) (?:d?[oe]|pel[oa]|pr?o|para o) inss\b")
_NAO_DESCONTA = re.compile(r"\bnao (?:\w+ ){0,2}(?:descont\w*|contribu\w*|pag\w*|recolh\w*|e|era)\b|\bregime proprio\b|\bprevidencia (?:propria|municipal|estadual)\b")
_FOI_O_TRABALHO = re.compile(r"\b(?:foi|e|era|veio|vem) (?:por causa )?(?:d?[oa]|pel[oa]) (?:meu |minha )?(?:trabalho|servico|emprego|empresa|banco|chefe)\b")


def desconta_para_o_inss(fala_normal: str) -> bool:
    return bool(_DESCONTA_INSS.search(fala_normal)) and not _NAO_DESCONTA.search(fala_normal)


def foi_o_trabalho(oracao_normal: str) -> bool:
    return bool(_FOI_O_TRABALHO.search(oracao_normal)) and not _SEM_TRABALHO.search(oracao_normal) and "?" not in oracao_normal


def e_burnout(config: dict[str, Any] | None) -> bool:
    """O produto do catálogo é o Auxílio-Acidente Burnout (pelo slug)."""
    from app.cerebro import catalogo

    slug = catalogo._slug_do_produto(config)
    return slug.startswith("auxilio_acidente") and "burnout" in slug


def do_produto(produto: Any) -> bool:
    return e_burnout(getattr(produto, "config", {}) or {})


def caminho_do_adoecimento(falas_normais: list[str]) -> bool:
    """Falso só quando o lead contou um acidente do corpo e nada de adoecimento mental. Sem relato, as perguntas são as neutras."""
    junto = _NAO_CONTA.sub(" ", " | ".join(falas_normais))
    return bool(ADOECIMENTO.search(junto)) or not _ACIDENTE.search(junto)


def ligou_ao_trabalho(oracoes: list[str]) -> bool:
    """O lead contou o adoecimento e o que acontecia no trabalho (metas, assédio, jornada), sem negar a ligação."""
    if any(_SEM_TRABALHO.search(o) for o in oracoes):
        return False
    return any(_DO_TRABALHO.search(o) for o in oracoes)


def causa_em_parte(oracoes: list[str]) -> bool:
    """Na resposta a "veio do trabalho?": "foi tudo junto", "o trabalho piorou" valem como sim."""
    return ligou_ao_trabalho(oracoes) or (not any(_SEM_TRABALHO.search(o) for o in oracoes)
                                          and any(_EM_PARTE.search(o) and not o.startswith("nao") for o in oracoes))


def _padrao(frase: str) -> re.Pattern[str]:
    inicio = r"\b" if frase[0].isalnum() else ""
    return re.compile(inicio + re.escape(frase).replace(r"\ ", r"\s+"), re.I)


def _com_a_caixa(modelo: str, texto: str) -> str:
    return texto[0].upper() + texto[1:] if modelo[:1].isupper() else texto[0].lower() + texto[1:]


_IDA = tuple((_padrao(a), b) for a, b in _FRASES)
_VOLTA = tuple((_padrao(b), a) for a, b in _FRASES) + _SO_NA_VOLTA


def _trocar(texto: str, pares: tuple[tuple[re.Pattern[str], str], ...]) -> str:
    for padrao, novo in pares:
        texto = padrao.sub(lambda m, n=novo: _com_a_caixa(m.group(0), n), texto)
    return texto


def para_o_lead(texto: str) -> str:
    return _trocar(texto, _IDA)


def para_o_motor(texto: str) -> str:
    return _trocar(texto, _VOLTA)


def entrada_para_o_motor(entrada: Any) -> Any:
    """O histórico das travas com as perguntas nas palavras do motor. A IA continua lendo a conversa como ela foi."""
    historico = list(entrada.historico or [])
    return replace(entrada, conversa_inteira=list(entrada.conversa_inteira or historico),
                   historico=[m if m.get("autor") == "lead" else {**m, "texto": para_o_motor(str(m.get("texto") or ""))}
                              for m in historico])


def saida_para_o_lead(saida: Any) -> None:
    saida.mensagens = [{**m, "texto": para_o_lead(str(m["texto"]))} if m.get("tipo") == "texto" and m.get("texto") else m
                       for m in saida.mensagens or []]


REGRA = """Burnout e adoecimento pelo trabalho (vale sobre as regras do Auxílio-Acidente acima)
- Burnout, esgotamento, depressão ou ansiedade que o trabalho causou ou fez piorar conta como acidente de trabalho. Onde o
  sistema disser "acidente" ou "data do acidente", entenda "quando o esgotamento começou" (início, afastamento ou
  diagnóstico). Ao lead, nunca escreva "acidente" para falar do que aconteceu com ele.
- São obrigatórios a ligação com o trabalho e alguma dificuldade que ficou. O trabalho não precisa ser a única causa. Sem
  nenhuma ligação com o trabalho, confirmado: não segue no auxílio-acidente.
- Não ter laudo, psiquiatra, CAT ou afastamento, estar afastado ou em tratamento, ter pedido demissão ou processar a empresa:
  nada disso desqualifica nem segura.
- Precisar de remédio ou de terapia já é dificuldade que ficou. "Voltei a trabalhar" ou "estou melhor" não é "não ficou nada":
  pergunte uma vez.
- Não dê diagnóstico nem opine sobre remédio, tratamento, demissão ou volta ao trabalho.
- Quem conta queda, batida ou lesão do corpo segue o Auxílio-Acidente comum, com as perguntas de acidente."""

GUIA_DO_EXTRATOR = (
    "Neste produto o caso costuma ser burnout, esgotamento, depressão ou ansiedade pelo trabalho, e vale como o acidente: "
    "acidente_ano e acidente_mes = quando o esgotamento começou; só sem essa data, a do afastamento ou a do diagnóstico; "
    "acidente_descricao = o que acontecia no trabalho e o adoeceu; sequela = sim quando ficou dificuldade (concentração, memória, "
    "sono, crises, não aguentar pressão, trocou de função, remédio contínuo), nao só quando o lead diz que não ficou nada; "
    "\"voltei a trabalhar\", \"estou melhor\" e \"o remédio segura\" não são nao; vinculo_na_data = o trabalho de quando começou, "
    "não o de hoje; PJ = mei_autonomo_ci; auxilio_doenca = o INSS pagou afastamento por esse esgotamento; documento_medico = "
    "atestado, receita, laudo do psiquiatra ou relatório do psicólogo.")
