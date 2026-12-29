"""BPC/LOAS TOD (Transtorno Opositivo Desafiador), 27/12/2026. Tudo o que é só deste produto mora aqui.

O produto é da família do BPC infantil: valem as mesmas travas do BPC Autismo. O que muda, só para o slug dele:

  * O lead pode vir de um formulário (quiz da Inlead, app/inlead.py). As respostas viram fatos na 1ª leitura, a IA é avisada
    do que já está respondido e do que falta, e a pergunta repetida volta para ela refazer. Formulário vazio ou pela metade:
    ela atende com o que veio.
  * O que a IA lê é sempre a conversa original. As travas do motor leem do formulário só o relato livre (as perguntas e as
    opções do quiz não são fala do lead) e não confundem o comportamento da criança ("ele me bate", "me chama de...") com
    violência, ofensa ao escritório ou crise de saúde.
  * No TOD o INSS olha o quanto atrapalha a vida: cabem até 3 perguntas do dia a dia. Criança e adolescente não são
    perguntados se já recebem benefício (o roteiro só trata se o lead contar).
  * "TOD", "opositivo" e "opositor" são assunto do caso; "todo" e "toda" nunca são o diagnóstico.

Regras que só valem com a opção ligada no agente (decisão do dono, 27/12: só na conta da Karina), dentro de
config.bpc_para_equipe: `ex_advogado` (já teve advogado neste pedido e não tem mais) e `sem_documento` (não tem documento
nenhum ou ainda está providenciando) levam para a equipe no fim da triagem. E config.quiz_falhou = "equipe": formulário que
não chegou vai para a equipe, sem recomeçar a entrevista.

Quem não é deste produto nunca é mudado: cada função devolve o que recebeu, ou nada.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from typing import Any

SLUG = "bpc_loas_tod"
SEM_AS_RESPOSTAS = ("As respostas do seu formulário não apareceram para mim. A nossa equipe vai conferir e fala com você por "
                    "aqui, sem precisar responder tudo de novo.")
MARCA_QUIZ = "_quiz_tod"                       # as respostas lidas, uma vez por formulário
LIMITE_DO_DIA_A_DIA = 3
PERGUNTA_DO_ADVOGADO_DO_QUIZ = "Esse advogado está cuidando do pedido do BPC agora?"

# Fatos que só o extrator deste produto procura.
FATOS: dict[str, tuple[str, ...] | None] = {
    "documentos_do_caso": ("laudo", "so_relatorio", "providenciando", "nenhum"),
    "advogado_anterior": ("sim", "nao"),
    "dificuldades_desde": None,
}
GUIA = {
    "documentos_do_caso": ("laudo (tem laudo ou relatório do MÉDICO) | so_relatorio (só relatório da psicóloga, da terapia ou "
                           "da escola, mesmo que ainda espere consulta ou laudo) | providenciando (não tem nenhum papel ainda: "
                           "consulta ou avaliação marcada, na fila, tirando o laudo) | nenhum "
                           "(não tem nenhum papel)"),
    "advogado_anterior": "sim (já teve advogado NESTE pedido do BPC e não está mais com ele) | nao",
    "dificuldades_desde": ("desde quando o comportamento atrapalha a vida dele(a), com as palavras do lead (\"desde os 4 "
                           "anos\", \"uns 3 anos\"); nunca a data do laudo, do pedido nem do tratamento"),
}
GLOSSARIO = (
    "Este atendimento é de TOD (transtorno opositivo desafiador): \"opositivo\", \"opositor\", \"desafiador\", \"T.O.D.\" e "
    "\"tod\" são o diagnóstico; \"todo\", \"toda\" e \"todos\" são palavras comuns, nunca o diagnóstico; TOC é outro "
    "diagnóstico. \"Ele me bate\", \"me xinga\", \"quebra tudo\", \"vive em crise\" contam o comportamento de quem vai "
    "receber: não são violência contra o lead, ofensa nem urgência. Faixa de idade do formulário (\"7 a 11 anos\", \"18 anos ou "
    "mais\") não é idade exata: não preencha beneficiario_idade com ela. BPC \"cessado\" = pedido_bpc cortado. \"Já tive "
    "advogado, não tenho mais\" = tem_advogado_no_caso nao e advogado_anterior sim.")
# Vai para o supervisor das trocas (app/supervisor.py), que não tem uma régua só do TOD.
NOTA_DO_SUPERVISOR = (
    "\nBPC TOD: resposta marcada no formulário do quiz é resposta do lead e vale como perguntada e respondida. Criança ou "
    "adolescente: não ter perguntado se já recebe benefício não é motivo de \"errada\" nem de \"duvida\". TOD sozinho ou leve, "
    "suspeita, falta de laudo, escola comum, melhora com tratamento, 18 anos ou mais e advogado de antes, já encerrado, nunca "
    "desqualificam.")

_INICIO_DO_FORMULARIO = "[formulario do quiz preenchido pelo lead"


def _normal(texto: Any) -> str:
    """Minúsculas, sem acento e sem pontuação (o "?" sai)."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", str(texto or "").lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+]+", " ", sem_acento)).strip()


# ---------------------------------------------------------------------------- o produto
def e_tod(config: dict[str, Any] | None) -> bool:
    from app.cerebro import catalogo

    slug = catalogo._slug_do_produto(config)
    return slug == SLUG or slug.startswith(SLUG + "_")


def do_produto(produto: Any) -> bool:
    return e_tod(getattr(produto, "config", None) or {})


def fatos_do_extrator(config: dict[str, Any] | None) -> dict[str, tuple[str, ...] | None]:
    return FATOS if e_tod(config) else {}


def guia_do_extrator(config: dict[str, Any] | None) -> dict[str, str]:
    return GUIA if e_tod(config) else {}


def glossario(config: dict[str, Any] | None) -> list[str]:
    return [GLOSSARIO] if e_tod(config) else []


def chave_do_followup(familia: str, config: dict[str, Any] | None) -> str:
    """Prompts e fatos do follow-up são próprios do produto (prompts_por_produto.PROMPTS e estrategia.FATOS)."""
    return "bpc_tod" if familia == "bpc_infantil" and e_tod(config) else familia


def _opcao(config: dict[str, Any] | None, chave: str) -> Any:
    config = config or {}
    return config.get(chave) if config.get(chave) is not None else (config.get("catalogo") or {}).get(chave)


# ---------------------------------------------------------------------------- leitura do formulário
@dataclass(frozen=True)
class Quiz:
    nome: str = ""
    diagnostico: str = ""
    faixa: str = ""             # a idade como veio ("7 a 11 anos"); número exato fica em `idade`
    idade: int | None = None
    adulto: bool = False
    advogado: str = ""          # sim | nao | anterior
    documentos: str = ""        # laudo | so_relatorio | providenciando | nenhum
    dificuldades: str = ""
    sem_dificuldade: bool = False
    tempo: str = ""             # há quanto tempo, se o formulário perguntar
    pedido: str = ""            # primeiro | negado | cortado | em_analise | na_justica
    bolsa_familia: str = ""     # sim | nao
    cadunico: str = ""          # sim | nao
    relato: str = ""
    filho: bool = False         # o formulário fala de filho ou filha
    respostas: int = 0

    @property
    def vazio(self) -> bool:
        return not self.respostas


def e_formulario(texto: Any) -> bool:
    bruto = "".join(c for c in unicodedata.normalize("NFKD", str(texto or "").lstrip()[:80].lower()) if not unicodedata.combining(c))
    return bruto.startswith(_INICIO_DO_FORMULARIO)


# Assunto da pergunta, na ordem em que vale ("advogado cuidando do pedido do BPC" é do advogado, não do pedido).
_ASSUNTOS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("autoriza", re.compile(r"\b(?:autoriz\w*|consent\w*|concord\w*|privacidade|lgpd)\b|\baceit\w* (?:receber|ser|o contato|que)\b|"
                            r"\bpodemos (?:te |lhe )?(?:chamar|mandar|enviar|entrar em contato|falar)\b")),
    ("advogado", re.compile(r"\badvogad\w*|\bdefensor\w*")),
    ("cadastros", re.compile(r"\bbolsa familia\b|\bcad ?unico\b|\bcadastro (?:unico|do cras)\b")),
    ("documentos", re.compile(r"\b(?:document\w*|laudos?|relatorios?)\b")),
    ("tempo", re.compile(r"\bha quanto tempo\b|\bdesde quando\b")),
    ("relato", re.compile(r"\b(?:contar|conte|relat\w*|escrev\w*|escrita|descrev\w*|detalh\w*|mais alguma coisa)\b")),
    ("dificuldades", re.compile(r"\b(?:dificuldad\w*|dia a dia|pesa|comportament\w*|afeta\w*|impact\w*|atrapalh\w*)\b")),
    ("pedido", re.compile(r"\b(?:pedid\w*|pedi\w*|requeriment\w*|entrada|inss|bpc|loas)\b")),
    ("idade", re.compile(r"\bidade\b|\bquantos anos\b|\bfaixa etaria\b")),
    ("diagnostico", re.compile(r"\b(?:diagnost\w*|condic\w*|transtorn\w*|tod|cid)\b")),
)
_FILHO = re.compile(r"\bfilh[oa]s?\b")


def _linhas(texto: str) -> tuple[str, list[tuple[str, str]]]:
    """(nome informado, [(pergunta, resposta)]) do texto montado por inlead.texto_para_ia. Resposta com quebra de linha
    continua na linha de baixo."""
    corpo = texto.partition("]\n")[2]
    nome, pares = "", []
    for linha in corpo.splitlines():
        if linha.startswith("Nome informado:") and not pares:
            nome = linha.partition(":")[2].strip()
        elif linha.startswith("- ") and re.search(r"[?:]", linha):
            corte = linha.find("?") if "?" in linha else linha.find(":")
            pares.append((linha[2:corte + 1].strip(), linha[corte + 1:].strip()))
        elif linha.startswith("- "):
            pares.append(("", linha[2:].strip()))           # pergunta sem "?" no link: vai pelo que está escrito
        elif pares and linha.strip():
            pares[-1] = (pares[-1][0], (pares[-1][1] + "\n" + linha.strip()).strip())
    return nome, [(p, r) for p, r in pares if r and _normal(p) != "cidade"]


def _advogado(r: str) -> str:
    if re.search(r"\b(?:tive|tinha|tivemos|tinhamos|encerr\w*|dispens\w*|anterior\w*|antes|(?:nao|sem) (?:\w+ ){0,3}mais)\b", r):
        return "anterior"
    if re.search(r"^(?:nao|nunca|nenhum\w*|ainda nao)\b|\b(?:nao|sem) (?:\w+ ){0,2}advogad\w*", r):
        return "nao"
    return "sim" if re.search(r"^sim\b|\b(?:tenho|temos|possuo|possuimos|cuidando|contratei|ja tem)\b", r) else ""


def _documentos(r: str) -> str:
    sem_laudo = re.search(r"\b(?:nao|sem)\b(?: \w+){0,3} laudo", r)
    com_laudo = bool(re.search(r"\blaudos?\b|\brelatorio medico\b", r)) and not sem_laudo
    relatorio = bool(re.search(r"\brelatorios?\b|\bpsicolog\w*|\bescolar\w*|\bda escola\b", r))
    tirando = re.search(r"\bprovidenci\w*|\baguard\w*|\bna fila\b|\bmarcad\w*|\bem avaliacao\b|\binvestiga\w*|\bcorrendo atras\b", r)
    if tirando and not re.search(r"^(?:so |apenas |somente )?(?:o )?laudo\b|\b(?:tenho|temos|ja tem|possuo|com) (?:o |um )?laudo\b", r):
        return "providenciando"
    if com_laudo:
        return "laudo"
    if relatorio and not re.match(r"nao\b", r):
        return "so_relatorio"
    if re.search(r"^(?:nao|nenhum\w*|nada)\b|\b(?:nao|sem) (?:\w+ ){0,2}(?:document\w*|laudos?|nada|nenhum\w*)", r):
        return "nenhum"
    return "laudo" if re.match(r"sim\b", r) else ""


def _pedido(r: str) -> str:
    if re.search(r"\b(?:cessad\w*|cessou|cortad\w*|cortou|cortaram|bloquead\w*|suspens\w*|recebia|parou)\b", r):
        return "cortado"
    if re.search(r"\b(?:negad\w*|negou|negaram|indeferid\w*|recusad\w*)\b", r):
        return "negado"
    if re.search(r"\b(?:justica|judicial\w*)\b", r):
        return "na_justica"
    if re.search(r"\bnunca\b|\bprimeir\w*\b|\b(?:nao|ainda nao) (?:\w+ ){0,1}(?:pedi\w*|fiz\w*|dei|demos|deu|deram|solicit\w*|entr\w*|requer\w*)\b|"
                 r"^(?:ainda )?nao$|\b(?:quero|vou|pretendo) (?:dar entrada|pedir|fazer)\b", r):
        return "primeiro"
    return "em_analise" if re.search(r"\b(?:analise|andamento|aguard\w*|esperando|exigencia|pericia)\b", r) else ""


def _cadastros(pergunta: str, r: str) -> tuple[str, str]:
    """(Bolsa Família, CadÚnico). As duas podem vir numa pergunta só: cada trecho da resposta vale para o que ele cita."""
    bolsa_p = re.search(r"\bbolsa familia\b", pergunta)
    cad_p = re.search(r"\bcad ?unico\b|\bcadastro (?:unico|do cras)\b", pergunta)
    bolsa = cad = ""
    negando = False
    for trecho in re.split(r"\b(?:e|mas|porem)\b", r):
        nega = bool(re.search(r"\b(?:nao|sem|nenhum\w*|nunca|nem|desatualizad\w*|vencid\w*)\b", trecho))
        # "Não recebo Bolsa Família e CadÚnico": o "não" vale para o trecho seguinte sem verbo próprio.
        negando = nega or (negando and not re.search(r"\b(?:sim|tenho|temos|recebo|recebemos|recebe|possuo|possuimos|tem)\b", trecho))
        if re.search(r"\bbolsa\b", trecho):
            bolsa = "nao" if negando else "sim"
        if re.search(r"\bcad ?unico\b|\bcadastro\b", trecho):
            cad = "nao" if negando else "sim"
    if not bolsa and not cad and (seco := re.match(r"(sim|nao)\b", r)):
        # Resposta seca: vale para as duas; "sim" a uma pergunta de "ou" só garante o cadastro (o Bolsa Família exige ele).
        so_uma = bool(bolsa_p and cad_p and seco.group(1) == "sim" and " ou " in f" {pergunta} ")
        bolsa = seco.group(1) if bolsa_p and not so_uma else ""
        cad = seco.group(1) if cad_p else ""
    return bolsa, cad or ("sim" if bolsa == "sim" else "")


def _idade(r: str) -> tuple[str, int | None, bool]:
    """(faixa como veio, idade exata, tem 18 anos ou mais)."""
    numeros = [int(n) for n in re.findall(r"\d{1,3}", r)]
    mais = bool(re.search(r"\b(?:ou mais|acima|mais de|maior\w*|adult\w*|a partir)\b|\d ?\+", r))
    if re.search(r"\bmenor\w*\b|\bmenos de\b|\bate\b", r):
        mais = False
    adulto = bool(re.search(r"\badult\w*|\bmaior de idade\b", r)) or bool(numeros and min(numeros) >= 18 and (mais or len(numeros) == 1))
    exata = numeros[0] if len(numeros) == 1 and not mais and not re.search(r"\b(?:ate|menos|menor\w*|entre|mes\w*)\b", r) else None
    return ("" if exata is not None else "sim" if numeros or adulto else ""), exata, adulto


def _assunto(pergunta: str, resposta: str) -> str:
    achado = next((nome for nome, padrao in _ASSUNTOS if padrao.search(pergunta)), "")
    if achado:
        return achado
    # Pergunta sem nome no quiz: vale o assunto que a própria resposta traz.
    return next((nome for nome, padrao in _ASSUNTOS if nome not in ("autoriza", "relato") and padrao.search(resposta)), "relato")


@lru_cache(maxsize=512)
def ler(texto: str) -> Quiz:
    nome, pares = _linhas(texto)
    d: dict[str, Any] = {"nome": nome[:120], "respostas": len(pares)}
    for pergunta, bruta in pares:
        p, r = _normal(pergunta), _normal(bruta)
        if _FILHO.search(p):
            d["filho"] = True
        assunto = _assunto(p, r)
        if assunto == "advogado":
            d["advogado"] = _advogado(r) or d.get("advogado", "")
        elif assunto == "cadastros":
            bolsa, cad = _cadastros(p, r)
            d["bolsa_familia"], d["cadunico"] = bolsa or d.get("bolsa_familia", ""), cad or d.get("cadunico", "")
        elif assunto == "documentos":
            d["documentos"] = _documentos(r) or d.get("documentos", "")
        elif assunto == "pedido":
            d["pedido"] = _pedido(r) or d.get("pedido", "")
        elif assunto == "idade":
            faixa, d["idade"], d["adulto"] = _idade(r)
            d["faixa"] = bruta.strip()[:60] if faixa else ""
        elif assunto == "tempo":
            d["tempo"] = bruta.strip()[:120]
        elif assunto == "dificuldades":
            d["dificuldades"] = "; ".join(x for x in (d.get("dificuldades", ""), bruta.strip()) if x)[:400]
            d["sem_dificuldade"] = bool(re.search(r"\b(?:sem|nenhuma|nao (?:tem|ha)) (?:\w+ )?dificuldad", r))
        elif assunto == "diagnostico":
            d["diagnostico"] = bruta.strip()[:200]
        elif assunto == "relato":
            d["relato"] = "\n".join(x for x in (d.get("relato", ""), bruta.strip()) if x)[:1000]
    return Quiz(**d)


def autoriza_contato(respostas: list[dict[str, Any]] | None) -> bool:
    """False só quando o lead respondeu "não" à pergunta que pede autorização de contato."""
    for item in respostas or []:
        r = _normal(item.get("resposta"))
        if _ASSUNTOS[0][1].search(_normal(item.get("pergunta"))) and re.search(r"^nao\b|\bnao (?:autorizo|aceito|concordo|quero)\b", r):
            return False
    return True


def _formulario(entrada: Any) -> str:
    """O formulário mais recente que o lead preencheu, como está na conversa ("" se ele veio direto)."""
    novas = entrada.novas_do_modelo if entrada.novas_do_modelo is not None else entrada.novas
    antigas = [m.get("texto") for m in (entrada.conversa_inteira or entrada.historico or []) if m.get("autor") == "lead"]
    return next((str(t) for t in reversed([*antigas, *(novas or [])]) if e_formulario(t)), "")


# ---------------------------------------------------------------------------- fatos do formulário
def fatos_do_quiz(entrada: Any, produto: Any, saida: Any) -> None:
    """Grava uma vez o que o formulário respondeu. O que o extrator leu do mesmo formulário e não é resposta do lead sai:
    "já tenho advogado" ainda precisa de uma confirmação (senão desqualificava na 1ª resposta) e a faixa não é idade."""
    if not do_produto(produto) or not (texto := _formulario(entrada)):
        return
    quiz = ler(texto)
    lido = {k: v for k, v in asdict(quiz).items() if v not in ("", None, False)} | {"respostas": quiz.respostas}
    if entrada.fatos.get(MARCA_QUIZ) == lido:
        return
    _gravar(saida, MARCA_QUIZ, lido, fonte="sistema")
    from app.cerebro.turno import MARCA_CADUNICO, _evento

    if quiz.vazio:
        saida.eventos.append(_evento("quiz_sem_respostas", "aviso", "lawchat",
                                     "O formulário do anúncio chegou sem as respostas do lead: a IA atende sem elas."))
        return
    do_quiz = _normal(texto)
    fora_do_quiz = _normal(" ".join(str(t) for t in entrada.novas or [] if not e_formulario(t)))

    def so_do_formulario(chave: str) -> bool:
        return any(f.get("chave") == chave and f.get("fonte") != "sistema" and _normal(f.get("trecho")) in do_quiz
                   and _normal(f.get("trecho")) not in fora_do_quiz for f in saida.fatos_novos)

    def tirar(chave: str) -> None:
        if so_do_formulario(chave):
            saida.fatos_novos = [f for f in saida.fatos_novos if f.get("chave") != chave]
            saida.fatos_depois.pop(chave, None)
            if entrada.fatos.get(chave) not in (None, ""):
                saida.fatos_depois[chave] = entrada.fatos[chave]

    def anotar(chave: str, valor: Any, trecho: str = "formulário do anúncio") -> None:
        if valor in (None, ""):
            return
        tirar(chave)
        if saida.fatos_depois.get(chave) in (None, ""):
            _gravar(saida, chave, valor, trecho=trecho)

    from app.cerebro import catalogo

    if saida.fatos_depois.get("nome") in (None, ""):
        anotar("nome", catalogo.nome_valido(quiz.nome))
    if saida.fatos_depois.get("condicao_saude") in (None, "") and quiz.diagnostico:
        sem = re.search(r"\b(?:sem|nao|ainda)\b.{0,20}\bdiagnostic|\binvestig|\bsuspeita\b|\bavaliacao\b", _normal(quiz.diagnostico))
        anotar("condicao_saude", "em investigação" if sem else quiz.diagnostico, quiz.diagnostico)
    if quiz.filho and saida.fatos_depois.get("beneficiario_relacao") in (None, ""):
        anotar("beneficiario_relacao", "filho")
    if quiz.idade is not None:
        anotar("beneficiario_idade", quiz.idade)
    elif quiz.faixa:
        tirar("beneficiario_idade")
        anotar("beneficiario_faixa_idade", quiz.faixa, quiz.faixa)
    if quiz.advogado == "sim":
        tirar("tem_advogado_no_caso")
    elif quiz.advogado:
        anotar("tem_advogado_no_caso", "nao")
        if quiz.advogado == "anterior":
            anotar("advogado_anterior", "sim")
    anotar("pedido_bpc", quiz.pedido)
    anotar("documentos_do_caso", quiz.documentos)
    anotar("dificuldades_desde", quiz.tempo, quiz.tempo)
    if quiz.bolsa_familia == "sim" and not quiz.adulto:
        anotar("recebe_beneficio", "bolsa_familia")          # o mesmo valor que o motor já usa para "recebe o Bolsa Família"
    if quiz.cadunico:
        _gravar(saida, MARCA_CADUNICO, "formulário: " + ("sim" if quiz.cadunico == "sim" else "não"), fonte="sistema")
    saida.eventos.append(_evento("quiz_lido", "info", "lead",
                                 f"O formulário do anúncio foi lido: {quiz.respostas} respostas viraram ficha.",
                                 campos=sorted(k for k in lido if k not in ("respostas", "relato", "nome"))))


def _gravar(saida: Any, chave: str, valor: Any, *, trecho: str = "(trava do motor)", fonte: str = "extrator") -> None:
    saida.fatos_novos = [f for f in saida.fatos_novos if f.get("chave") != chave]
    saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": str(trecho)[:200], "fonte": fonte})
    saida.fatos_depois[chave] = valor


def respondido(fatos: dict[str, Any] | None) -> dict[str, Any]:
    """O que o formulário respondeu, guardado na ficha ({} para quem veio direto)."""
    quiz = (fatos or {}).get(MARCA_QUIZ)
    return quiz if isinstance(quiz, dict) else {}


def no_formulario(produto: Any, fatos: dict[str, Any], campo: str) -> bool:
    """O lead deste produto respondeu `campo` no formulário."""
    return do_produto(produto) and bool(respondido(fatos).get(campo))


# ---------------------------------------------------------------------------- o que a IA é avisada
_JA_RESPONDI = re.compile(r"\bja (?:respondi|preenchi|mandei|informei|coloquei|falei)\b.{0,40}\b(?:formulario|quiz|questionario|pesquisa|site|"
                          r"anuncio)\b|\b(?:formulario|quiz|questionario)\b.{0,40}\bja (?:respondi|preenchi|mandei|informei)\b")
_PERGUNTOU_DO_ADVOGADO = re.compile(r"\badvogad\w*\b.{0,60}\b(?:cuidando|atuando|acompanhando|pedido|caso|processo)\b")
_PERGUNTOU_O_TEMPO = re.compile(r"\bha quanto tempo\b|\bdesde quando\b|\bcom quantos anos\b")
_PERGUNTOU_O_TRATAMENTO = re.compile(r"\b(?:tratamento|acompanhamento(?! diferente)|acompanhando|terapia)\b")
_NOMES_DO_PEDIDO = {"primeiro": "ainda não pediram", "negado": "foi negado", "cortado": "recebia e parou",
                    "em_analise": "está em análise", "na_justica": "está na Justiça"}
_NOMES_DOS_DOCUMENTOS = {"laudo": "tem laudo", "so_relatorio": "tem relatório, sem laudo do médico",
                         "providenciando": "está providenciando", "nenhum": "ainda não tem"}


def _falas_da_casa(entrada: Any) -> str:
    return _normal(" ".join(str(m.get("texto") or "") for m in (entrada.conversa_inteira or entrada.historico or [])
                            if m.get("autor") != "lead"))


def linha_do_quiz(entrada: Any, produto: Any, saida: Any, etapa: str) -> str | None:
    """A linha "(sistema)" do SDR: o que o formulário já respondeu e o que ele não traz."""
    if etapa != "sdr" or not do_produto(produto):
        return None
    falhou = _opcao(getattr(produto, "config", None), "quiz_falhou") == "equipe"
    quiz = respondido(saida.fatos_depois)
    casa = _falas_da_casa(entrada)
    if not quiz:
        if falhou and _JA_RESPONDI.search(_normal(" ".join(map(str, entrada.novas or [])))):
            return ("(sistema) O lead diz que já respondeu ao formulário, e as respostas não chegaram aqui. Não recomece as "
                    "perguntas: diga só \"" + SEM_AS_RESPOSTAS + "\", sem pergunta, e peça a análise da equipe (notificacao "
                    "\"analise_humana\").")
        return None
    if not quiz.get("respostas"):
        if casa:
            return None                                  # a abertura já foi: segue o roteiro
        if falhou:
            return ("(sistema) O formulário chegou SEM as respostas. Não recomece a entrevista: mande o vídeo inicial, apresente-se e "
                    "diga só \"" + SEM_AS_RESPOSTAS + "\", sem pergunta, e peça a análise da equipe (notificacao "
                    "\"analise_humana\").")
        return ("(sistema) O formulário chegou SEM as respostas: não diga que recebeu respostas. Faça a abertura de quem veio "
                "direto (item 1, B) e siga o roteiro do começo.")
    fatos = saida.fatos_depois
    ditos = [f"diagnóstico ({quiz['diagnostico']})" if quiz.get("diagnostico") else "",
             f"idade ({quiz.get('idade') or quiz.get('faixa')})" if quiz.get("idade") is not None or quiz.get("faixa") else "",
             {"nao": "advogado (não tem)", "anterior": "advogado (já teve e não tem mais)"}.get(quiz.get("advogado", ""), ""),
             f"documentos ({_NOMES_DOS_DOCUMENTOS[quiz['documentos']]})" if quiz.get("documentos") else "",
             "dificuldades do dia a dia" if quiz.get("dificuldades") or quiz.get("relato") else "",
             f"há quanto tempo ({quiz['tempo']})" if quiz.get("tempo") else "",
             f"pedido no INSS ({_NOMES_DO_PEDIDO[quiz['pedido']]})" if quiz.get("pedido") else "",
             f"Bolsa Família ({'recebe' if quiz['bolsa_familia'] == 'sim' else 'não recebe'})" if quiz.get("bolsa_familia") else "",
             f"CadÚnico ({'tem' if quiz['cadunico'] == 'sim' else 'não está em dia'})" if quiz.get("cadunico") else ""]
    linhas = ["(sistema) O formulário já respondeu: " + ", ".join(d for d in ditos if d) + ". Não pergunte nada disso de novo, nem "
              "com outras palavras, nem para confirmar."]
    falta = [t for t, sim in (
        ("há quanto tempo ele(a) tem essas dificuldades", fatos.get("dificuldades_desde") in (None, "") and not _PERGUNTOU_O_TEMPO.search(casa)),
        ("o tratamento de hoje", not _PERGUNTOU_O_TRATAMENTO.search(casa)),
        ("quem mora na casa", fatos.get("pessoas_na_casa") in (None, "")),
        ("a renda da casa", not _renda_dita(fatos))) if sim]
    if falta:
        linhas.append("O que ele não traz (uma pergunta por vez, na ordem do roteiro): " + "; ".join(falta) + ".")
    if quiz.get("advogado") == "sim" and fatos.get("tem_advogado_no_caso") in (None, "") and not _PERGUNTOU_DO_ADVOGADO.search(casa):
        linhas.append("Ele marcou que JÁ TEM advogado: antes de qualquer outra pergunta, confirme uma vez se esse advogado está "
                      f"cuidando do pedido do BPC agora (\"{PERGUNTA_DO_ADVOGADO_DO_QUIZ}\"). Não desqualifique antes da resposta.")
    if quiz.get("adulto") and quiz.get("idade") is None and fatos.get("beneficiario_idade") in (None, ""):
        linhas.append("Marcou 18 ANOS OU MAIS: a idade não impede o pedido. Não diga \"criança\" e pergunte a idade exata uma vez.")
    return " ".join(linhas)


def _renda_dita(fatos: dict[str, Any]) -> bool:
    return any(fatos.get(c) not in (None, "") for c in ("renda_total_reais", "renda_casa")) \
        or str(fatos.get("renda_a_conferir") or "") == "sim"


# ---------------------------------------------------------------------------- pergunta que o formulário já respondeu
_FORA_DO_LAUDO = re.compile(r"\b(?:tratamento|acompanh\w*|avaliacao|consulta|marcad\w*|receita|encaminhamento|bilhete)\b")
_FORA_DO_PEDIDO = re.compile(r"\b(?:recurso|novo|nova|de novo|depois|justica|acao|outro|quando|motivo|pericia|advogad\w*)\b")
_REPERGUNTAS: tuple[tuple[str, str, re.Pattern[str], re.Pattern[str] | None], ...] = (
    ("faixa", "a idade", re.compile(r"\bqual (?:e |seria )?a idade\b|\bquantos anos (?:ele|ela|tem|a crianca|seu|sua)\b"), None),
    ("advogado", "se tem advogado", re.compile(r"\badvogad\w*"), None),
    ("documentos", "os documentos", re.compile(r"\b(?:tem|possui|conseguiu|conseguiram|fez)\b.{0,40}\b(?:laudos?|relatorios?|documentos?)\b"),
     _FORA_DO_LAUDO),
    ("pedido", "se já pediu o BPC", re.compile(r"\bprimeiro pedido\b|\bja (?:pediram|pediu|fizeram|fez|deram|deu|solicitaram|solicitou)\b"
                                               r".{0,30}\b(?:bpc|pedido|beneficio|entrada)\b"), _FORA_DO_PEDIDO),
    ("bolsa_familia", "o Bolsa Família", re.compile(r"\bbolsa familia\b"), re.compile(r"\b(?:alem|fora|sem contar|tirando)\b")),
    ("cadunico", "o CadÚnico", re.compile(r"\bcad ?unico\b|\bcadastro (?:unico|do cras)\b"), None),
    ("diagnostico", "o diagnóstico", re.compile(r"\b(?:qual|tem algum|ja tem) (?:e |seria )?(?:o )?diagnostico\b|\balguma condicao de saude\b"), None),
    ("dificuldades", "o que mais pesa no dia a dia", re.compile(r"\bo que (?:\w+ )?mais (?:pesa|atrapalha|preocupa)\b|\bquais (?:sao )?(?:as )?"
                                                               r"(?:\w+ )?dificuldades\b"), None),
)


def reperguntas(textos: list[str], entrada: Any, fatos: dict[str, Any]) -> list[str]:
    """Rótulos do que a resposta pergunta e o formulário já respondeu. O assunto que o lead acabou de puxar pode ser perguntado."""
    quiz = respondido(fatos)
    if not do_produto(entrada.produto) or not quiz.get("respostas"):
        return []
    perguntas = [_normal(q) for t in textos for q in re.findall(r"[^.!?\n]*\?", str(t or ""))]
    agora = _normal(" ".join(str(t) for t in entrada.novas or []))
    achados = []
    for chave, rotulo, padrao, fora in _REPERGUNTAS:
        if not quiz.get(chave) or (chave == "faixa" and quiz.get("adulto")) or (chave == "advogado" and quiz[chave] == "sim"):
            continue
        assunto = {"faixa": "idade", "bolsa_familia": "cadastros", "cadunico": "cadastros"}.get(chave, chave)
        if chave != "dificuldades" and next(p for n, p in _ASSUNTOS if n == assunto).search(agora):
            continue
        if any(padrao.search(q) and not (fora and fora.search(q)) for q in perguntas):
            achados.append(rotulo)
    if fatos.get("dificuldades_desde") not in (None, "") and any(
            re.search(r"\b(?:ha quanto tempo|desde quando)\b.{0,40}\b(?:dificuldad\w*|comportament\w*|assim|crises?|isso)\b", q) for q in perguntas):
        achados.append("há quanto tempo ele(a) tem as dificuldades")
    return achados


# ---------------------------------------------------------------------------- o que as travas do motor leem
_ADULTO_NA_HISTORIA = re.compile(r"\b(?:marido|espos[oa]|pai|padrasto|madrasta|companheir[oa]|namorad[oa]|ex|vizinh[oa]|patr[aã]o|sogr[oa]|"
                                 r"cunhad[oa]|tio)\b", re.I)
_PERIGO_DE_VERDADE = re.compile(r"\b(?:fac[aã]o?|arma|rev[oó]lver|mat(?:ar|ou|e|a)|morr\w+|suic[ií]d\w*|sangu\w*|pol[ií]cia|medida protetiva|"
                                r"enforc\w*|estupr\w*|abus\w*)\b", re.I)
_FALA_DO_ESCRITORIO = re.compile(r"\b(?:voc[eê]s?|vcs?|golp\w*|escrit[oó]rio|rob[oô])\b", re.I)
_CONTA_O_COMPORTAMENTO = re.compile(r"\b(?:el[ea]|del[ea]|filh[oa]|menin[oa]|net[oa]|crian[cç]a|escola|colegas?|professor\w*|xing\w*|palavr[aã]o|"
                                    r"palavr[oõ]es|me chama|nome feio)\b", re.I)
_AGRESSAO = re.compile(r"\b(?:me|nos)\s+(?:bat(?:e|em|eu|ia|er)|xing(?:a|am|ou|ava|ar)|agri?d(?:e|em|iu|ia|ir)|agred(?:e|iu|ia|ir)|"
                       r"amea[cç](?:a|am|ou|ava|ar)|humilh(?:a|ou|ava)|mord(?:e|eu|ia)|chut(?:a|ou|ava)|cosp(?:e|em)|cuspi(?:u|a)|"
                       r"empurr(?:a|ou|ava)|belisc(?:a|ou)|arranh(?:a|ou))\b", re.I)
_AGRESSAO_SOLTA = re.compile(r"\bagress(?:[aã]o|[oõ]es)\b", re.I)
_PALAVRAO = re.compile(
    r"\b(?:fdp|filh[oa]s? da (?:puta|m[aã]e)|vtnc|vsf|vai\s+(?:toma\w*\s+n[oa]s?(?:\s+(?:cu|rabo))?|se\s+f[ou]d\w+|(?:a|à)\s+merda|pra?\s+(?:puta|merda)\w*)|"
    r"(?:ir\s+)?toma\w*\s+n[oa]\s+(?:cu|rabo)|se\s+fud\w+|arrombad\w*|desgra[cç]ad\w*|safad\w*|vagabund\w*|ot[aá]ri\w*|lixo|idiotas?|"
    r"mentiros\w*|corn[oa]|putas?|merdas?|bostas?|caralho|porra)\b", re.I)
_EM_CRISE = re.compile(r"\bem\s+crises?\b", re.I)
_CRISE_DE_HOSPITAL = re.compile(r"\b(?:hospital|internad\w*|upa|uti|samu|ambul[aâ]ncia|convuls\w*|epil[eé]\w*|desmai\w*)\b", re.I)
_VICIO_DE_TELA = re.compile(r"\bv[ií]ci\w*\s+(?:em|no|na|nos|nas|de|por|pelo|com)\s+(?:o\s+|a\s+)?(celular\w*|telefone|jog\w*|tela\w*|internet|v[ií]deo\s?game\w*|"
                            r"games?|you\s?tube|tik\s?tok|free\s?fire|roblox|desenho\w*|televis\w*|tv|tablet|computador|doce\w*|refrigerante)\b", re.I)
_CONTRA_A_ESCOLA = re.compile(r"\bvou\s+(?:denunciar|processar|fazer\s+(?:uma\s+)?den[uú]ncia\s+(?:d?[ao]|contra(?:\s+[ao])?)|na\s+pol[ií]cia\s+contra)\s+"
                              r"(?:[aeo]s?\s+|ess[ea]\s+|minha\s+)?(escola|professora?\w*|creche|diretor\w*|coordenador\w*|prefeitura|secretaria|col[eé]gio)\b",
                              re.I)
SO_O_FORMULARIO = "Preenchi o formulário."


def _sem_alarme_falso(texto: str, contexto: str) -> str:
    """O relato do comportamento da criança sem as palavras que as travas leem como violência contra quem fala, ofensa ao
    escritório, dependência ou crise de saúde. Adulto na história, arma, morte ou sangue: fica como o lead escreveu."""
    if not _ADULTO_NA_HISTORIA.search(texto) and not _PERIGO_DE_VERDADE.search(texto):
        texto = _AGRESSAO.sub("fica agressivo comigo", texto)
        texto = _AGRESSAO_SOLTA.sub("agressividade", texto)
    if _CONTA_O_COMPORTAMENTO.search(contexto) and not _FALA_DO_ESCRITORIO.search(texto):
        texto = _PALAVRAO.sub("nome feio", texto)
    if not _CRISE_DE_HOSPITAL.search(texto):
        texto = _EM_CRISE.sub("muito nervoso", texto)
    texto = _VICIO_DE_TELA.sub(r"que só quer saber de \1", texto)
    return _CONTRA_A_ESCOLA.sub(r"vou reclamar da \1", texto)


def _para_deteccao(texto: Any, contexto: str = "") -> str:
    texto = str(texto or "")
    if e_formulario(texto):
        texto = ler(texto).relato or SO_O_FORMULARIO
    return _sem_alarme_falso(texto, contexto or texto)


def textos_das_travas(produto: Any, textos: Any) -> list[str]:
    """As mensagens do lead como as travas leem; nos outros produtos, como chegaram."""
    textos = [str(t or "") for t in textos or []]
    if not do_produto(produto):
        return textos
    junto = " ".join(ler(t).relato if e_formulario(t) else t for t in textos)
    return [_para_deteccao(t, junto) for t in textos]


def falas_do_lead(config: dict[str, Any] | None, falas: list[str]) -> list[str]:
    """As falas para o follow-up procurar dúvida e motivo do silêncio: a pergunta do formulário não é dúvida do lead."""
    return [ler(f).relato if e_formulario(f) else f for f in falas] if e_tod(config) else falas


def para_os_detectores(entrada: Any, produto: Any) -> Any:
    """A entrada com a conversa que as travas leem. O que a IA lê (novas_do_modelo e conversa_inteira) fica o original."""
    if not do_produto(produto):
        return entrada
    novas = textos_das_travas(produto, entrada.novas)
    historico = [{**m, "texto": _para_deteccao(m.get("texto"))} if m.get("autor") == "lead" else m for m in entrada.historico or []]
    mudou = historico != list(entrada.historico or [])
    audios = list(entrada.novas_de_audio or [])
    return replace(entrada, novas=novas, historico=historico,
                   novas_do_modelo=list(entrada.novas_do_modelo if entrada.novas_do_modelo is not None else entrada.novas or []),
                   conversa_inteira=list(entrada.conversa_inteira or (entrada.historico if mudou else []) or []),
                   novas_de_audio=audios + [n for t, n in zip(entrada.novas or [], novas) if t in audios and n not in audios])


def conversa_do_supervisor(entrada: Any, produto: Any) -> list[dict[str, Any]]:
    """A conversa que o supervisor das trocas relê: no TOD, a original (é no formulário que o lead respondeu metade)."""
    if not do_produto(produto):
        return [*entrada.historico, *({"autor": "lead", "texto": t} for t in entrada.novas)]
    novas = entrada.novas_do_modelo if entrada.novas_do_modelo is not None else entrada.novas
    return [*(entrada.conversa_inteira or entrada.historico or []), *({"autor": "lead", "texto": t} for t in novas or [])]


def nota_do_supervisor(produto: Any) -> str:
    return NOTA_DO_SUPERVISOR if do_produto(produto) else ""


_FALA_DO_TOD = re.compile(r"\b(?:tod|t o d|opositor\w*|opositiv\w*|desafiador\w*|transtorno\w*)\b")


def fala_do_caso(entrada: Any) -> bool:
    """"TOD" ou "opositor" sozinhos respondem à pergunta da condição: não são texto sem sentido."""
    return do_produto(getattr(entrada, "produto", None)) and bool(_FALA_DO_TOD.search(_normal(" ".join(map(str, entrada.novas or [])))))


# ---------------------------------------------------------------------------- condições da triagem
def e_adulto(fatos: dict[str, Any]) -> bool:
    from app.contrato.dados import idade_do_titular

    idade = idade_do_titular(fatos)
    if idade is not None:
        return idade >= 18
    return bool(respondido(fatos).get("adulto")) or str(fatos.get("beneficiario_relacao") or "") in ("proprio", "pai_mae", "conjuge")


def sem_pergunta_do_beneficio(produto: Any, fatos: dict[str, Any]) -> bool:
    """Criança ou adolescente: o roteiro não pergunta se já recebe benefício do INSS, e a falta dessa resposta não segura."""
    return do_produto(produto) and not e_adulto(fatos)


def pergunta_do_advogado(produto: Any, fatos: dict[str, Any]) -> str:
    """Quem marcou "já tenho advogado" no formulário é perguntado se é deste pedido; os outros, pela pergunta de sempre."""
    marcou = do_produto(produto) and respondido(fatos).get("advogado") == "sim"
    return PERGUNTA_DO_ADVOGADO_DO_QUIZ if marcou else "Você já tem advogado cuidando desse pedido?"


def confirmou_o_advogado(produto: Any, fatos: dict[str, Any], ultima_resposta: list[str]) -> bool:
    """Marcou "já tenho advogado" no formulário e a última pergunta da IA foi se ele cuida deste pedido: a resposta confirma."""
    if not do_produto(produto) or respondido(fatos).get("advogado") != "sim":
        return False
    perguntas = [_normal(q) for t in ultima_resposta for q in re.findall(r"[^.!?\n]*\?", str(t or ""))]
    return bool(perguntas and _PERGUNTOU_DO_ADVOGADO.search(perguntas[-1]))


def ja_foi_para_a_equipe(produto: Any, resposta: dict[str, Any], vai_ao_closer: bool) -> bool:
    """A IA já pediu a equipe com as próprias palavras: a regra do escritório está cumprida, nada a corrigir."""
    return do_produto(produto) and not vai_ao_closer and resposta.get("notificacao") == "analise_humana"


def limite_do_dia_a_dia(produto: Any) -> int:
    return LIMITE_DO_DIA_A_DIA if do_produto(produto) else 1


_NINGUEM_TEM_RENDA = re.compile(r"\b(?:ninguem|nenhuma?|sem renda|nao tem renda|so (?:o )?bolsa)\b")


def triagem_no_fim(produto: Any, fatos: dict[str, Any], gastos_em_aberto: bool = False) -> bool:
    """O formulário já diz que não há advogado na 1ª mensagem: isso sozinho não é o fim da triagem. Falta a casa, o VALOR da
    renda ("trabalho de servente" ainda pede quanto recebe) e, com a renda alta, a pergunta dos gastos."""
    if not do_produto(produto):
        return True
    valor = fatos.get("renda_total_reais") not in (None, "") or str(fatos.get("renda_a_conferir") or "") == "sim" \
        or bool(_NINGUEM_TEM_RENDA.search(_normal(fatos.get("renda_casa"))))
    return fatos.get("pessoas_na_casa") not in (None, "") and valor and not gastos_em_aberto


def passou_do_teto(produto: Any, fatos: dict[str, Any]) -> bool:
    """Teto da família da conta (bpc_para_equipe.renda_total_ate): acima dele o roteiro encerra, mesmo com a renda por pessoa
    dentro do limite. Só neste produto e com a opção ligada no agente."""
    if not do_produto(produto):
        return False
    opcao = _opcao(getattr(produto, "config", None), "bpc_para_equipe")
    try:
        return float(fatos.get("renda_total_reais")) > float((opcao or {}).get("renda_total_ate"))
    except (AttributeError, TypeError, ValueError):
        return False


LINHA_DO_TETO = ("(sistema) A renda total da casa (R$ {total}) passou do teto da família deste escritório. Conta interna, nunca mostre o "
                 "teto ao lead. Não pergunte gastos nem passe para o Closer: confirme uma vez o resumo da renda com o lead (se ele "
                 "ainda não confirmou) e decida pela regra do teto do roteiro.")
SEM_DOCUMENTO = "ainda sem laudo nem relatório"


def frase_para_equipe(produto: Any, motivo: str) -> str:
    """Quem ainda não tem documento ouve também que a equipe orienta quais papéis juntar (opção do agente)."""
    opcao = _opcao(getattr(produto, "config", None), "bpc_para_equipe") if do_produto(produto) else None
    return str(opcao.get("frase_sem_documento") or "") if isinstance(opcao, dict) and motivo == SEM_DOCUMENTO else ""


_TRATAMENTO = re.compile(r"\b(?:tratamento|acompanhamento com|terapia)\b")


def pergunta_do_tratamento(produto: Any, pergunta: str) -> bool:
    """"Faz algum tratamento, com médico, psicóloga ou na escola?" cita a escola, mas não é a pergunta do dia a dia."""
    return do_produto(produto) and bool(_TRATAMENTO.search(_normal(pergunta)))


_DESDE_QUANDO = re.compile(r"\b(?:comecou|comecaram|quando (?:ele|ela) tinha|desde|percebe\w*)\b")


def pergunta_desde_quando(fatos: dict[str, Any], pergunta: str) -> bool:
    """"Começou quando ele tinha quantos anos?" pergunta o tempo das dificuldades, não a idade de hoje."""
    return "dificuldades_desde" not in fatos and bool(_DESDE_QUANDO.search(_normal(pergunta)))


def acolheu(produto: Any, frase: str) -> bool:
    return do_produto(produto) and bool(re.search(
        r"\b(?:medo|inseguranca|receio|cansaco)\b.{0,20}\bcomum\b|\bnao (?:vai passar por isso|fica|esta) sozinh[oa]\b", _normal(frase)))


def perguntou_outra_coisa(produto: Any, pergunta: str) -> bool:
    """O áudio do laudo não é cobrado quando a última pergunta da IA foi outra: "o laudo já ajuda bastante" não é a pergunta do
    laudo."""
    if not do_produto(produto):
        return False
    ultima = _normal((re.findall(r"[^?.!\n]*\?", pergunta or "") or [""])[-1])
    return not re.search(r"\b(?:laudo|relatorio|documento)", ultima)


_PARENTE_DITO = re.compile(r"\b(?:avo|avos|vovo|tio|tia|tios|tias|sobrinh\w*|sogr[oa]s?|cunhad[oa]s?|prim[oa]s?|cuidador\w*)\b")
_AMBIGUO = re.compile(r"\b(?:mesmo lote|de fundos?|nos fundos|passando uns dias|guarda compartilhada|net[oa]s?)\b")
LINHA_PARENTE_FORA = ("(sistema) O parente que o lead citou (avó, tio, sogra, primo, cunhado) não entra no grupo do BPC, mesmo morando "
                      "junto: não conte essa pessoa nem a renda dela e não pergunte de novo quem ela é.")


def linha_do_parente(produto: Any, novas: list[str]) -> str | None:
    texto = _normal(" ".join(map(str, novas or [])))
    return LINHA_PARENTE_FORA if do_produto(produto) and _PARENTE_DITO.search(texto) and not _AMBIGUO.search(texto) else None


def frase_da_renda(produto: Any, trecho: str, novas: list[str], texto_lead: str) -> tuple[str, str]:
    """(trecho, contexto) para a conferência da renda: só a frase que traz o número. "Faxina dá uns 600. e o bolsa" é renda da
    faxina, e o Bolsa Família da outra frase não apaga o valor."""
    if not do_produto(produto):
        return trecho, texto_lead
    frases = [_normal(f) for t in novas or [] for f in re.split(r"[.!?;\n]+(?!\d)", str(t)) if f.strip()]
    numeros = set(re.findall(r"\d+", _normal(trecho)))
    com = [f for f in frases if numeros and numeros <= set(re.findall(r"\d+", f))]
    if len(com) != 1:
        return trecho, texto_lead
    return (trecho if _normal(trecho) in com[0] else com[0]), com[0]


_SEU_FILHO_A = re.compile(r"\b(d?)[oe]?(?:\(a\))? ?seu\(sua\) filho\(a\)", re.I)


def sem_parenteses(produto: Any, fatos: dict[str, Any], texto: str) -> str:
    """29/12 (teste com a Luna): "o nome completo do(a) seu(sua) filho(a)" a quem não disse filho nem filha."""
    if not do_produto(produto) or "(a)" not in texto:
        return texto
    quem = "pessoa que vai receber o benefício" if e_adulto(fatos) else "criança"
    return _SEU_FILHO_A.sub(lambda a: ("da " if a.group(1) else "a ") + quem, texto)


def motivo_para_equipe(produto: Any, opcao: dict[str, Any], fatos: dict[str, Any]) -> str | None:
    """As duas regras da conta da Karina (dono, 27/12), só com a opção ligada no agente deste produto."""
    if not do_produto(produto):
        return None
    if opcao.get("ex_advogado") and str(fatos.get("advogado_anterior") or "") == "sim":
        return "já teve advogado neste pedido"
    # 29/12 (teste com a Luna): marcou "só relatório da escola" e disse "esperando neuro pelo SUS": tem documento.
    if opcao.get("sem_documento") and str(fatos.get("documentos_do_caso") or "") in ("providenciando", "nenhum") \
            and respondido(fatos).get("documentos") not in ("laudo", "so_relatorio"):
        return SEM_DOCUMENTO
    return None
