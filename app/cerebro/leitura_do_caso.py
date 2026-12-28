"""O segundo leitor da fala do lead, para escolher o contrato do BPC (dono, 27/12). Puro: só texto, sem IA.

Quem interpreta a conversa é o extrator de IA (app/cerebro/guia_do_caso.py). Aqui ficam só as respostas curtas que decidem o contrato, e
a regra é uma: lê quando conhece TODAS as palavras da frase ("19 anos", "consegue sim", "é analfabeta", "a curadora dela sou eu").
Uma palavra a mais ("51 eu", "82 quilos", "sim, mas é só o nome dela") e não lê nada: fica para a IA. A versão que tentava entender
de tudo errava 34 de 240 falas inéditas, e contrato errado custa o cliente; perguntar de novo custa uma mensagem.

A base que prova cada regra: avaliacao/contratos_bpc/ (tests/test_leitura_do_caso.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from app.contrato import dados as cdados
from app.contrato import donos
from app.contrato.donos import FATO_ASSINA, FATO_DECIDE, FATO_MAIOR, NAO, NAO_SABE, OUTRO, PROPRIO, SIM

# De que é a pergunta que o lead está respondendo.
IDADE, QUEM, ASSINA, DECIDE, ROGO = "idade", "quem", "assina", "decide", "rogo"
NASCIMENTO = "nascimento"      # a data de nascimento de quem vai receber: a idade sai dela
CELULAR = "celular"            # "consegue assinar sozinho pelo celular?": o "não" pode ser só do celular
DIFICULDADE = "dificuldade"    # "tem dificuldade para ler ou assinar?": o "não" quer dizer que lê e assina
MOTIVO = "motivo"              # "é porque não sabe ler ou porque não entende o que assina?"
CURADOR = "curador"            # o "não" daqui nunca fala de ler nem de assinar


def _re(padrao: str) -> re.Pattern[str]:
    return re.compile(padrao)


def normal(texto: Any) -> str:
    from app.cerebro.extrator import normalizar

    return normalizar(str(texto or ""))


# ------------------------------------------------------------------------------------------------ a pergunta da casa
_VAI_ASSINAR_POR = _re(r"\bassinar? (?:\w+ ){0,3}?(?:por|pel[oa]|no lugar d\w+)\b(?! (?:favor|aqui|celular|telefone|whats\w*|link|aparelho))|"
                       r"\bquem (?:e que |que )?(?:vai|pode|ira) assinar\b(?! como)")
_NO_CELULAR = _re(r"\b(?:celular|telefone|whats\w*|on ?line|link|aparelho|sozinh[oa]s?|digitalmente|pela internet)\b")
_PEDE_DIFICULDADE = _re(r"\b(?:dificuldades?|problemas?|impedimento)(?: \w+){0,2}? (?:para|pra|p|de|em|na|com a) (?:\w+ )?"
                        r"(?:ler|assinar|escrever|leitura|assinatura)\b")
_PEDE_LEITURA = _re(
    r"\b(?:consegue|conseguir|conseguiria|sabe|saberia|costuma|aprendeu a|aprender a)\b(?: \w+){0,5}? (?:ler|escrever)\b"
    r"(?! (?:a|o|as|os|esse|essa|isso|tudo|aqui|acima|com calma)\b)|"
    r"\ble e (?:tambem )?(?:assina|escreve)\b|\bler e (?:assinar|escrever)\b|\bassina\w* e le\w?\b|"
    r"\b(?:ele|ela) (?:mesm[oa] )?assina\b|\balfabetizad[oa]\b|\banalfabet[oa]\b|\bassina o (?:proprio )?nome\b|"
    r"\bassina (?:os|seus) (?:documentos|papeis)\b")
_PEDE_ASSINATURA = _re(r"\b(?:consegue|conseguiria|sabe|costuma)\b(?: \w+){0,4}? assinar\b"
                       r"(?! (?:agora|hoje|amanha|ja|por|pel[oa]|no lugar|a procuracao|aqui)\b(?! (?:celular|telefone|whats)))")
_PEDE_DECIDE = _re(r"\b(?:decide|decidir|resolve|responde por|entende|compreende)\b|\btoma as (?:proprias )?decis\w+|\bpor conta propria\b")
_PEDE_MOTIVO = _re(r"\bpor ?que\b.{0,60}\b(?:ler|assina\w*|entende|celular)\b|\bo que (?:dificulta|impede)\b|\bqual (?:e )?o motivo\b")
_PEDE_CURADOR = _re(r"\bcurador\w*|\bcuratela\b|\binterditad\w+")
_PEDE_IDADE = _re(r"\b(?:quantos|qtos|quanto) (?:anos|aninhos|meses)\b|\bidade\b(?! mental)|\bja (?:fez|completou|tem) (?:os )?(?:18|dezoito)\b")
_PEDE_NASCIMENTO = _re(r"\bdata (?:de |do )?nasc\w*|\bnasceu\b|\bdia (?:e )?(?:mes )?(?:e )?ano (?:de |do )?nasc\w*")
_PEDE_QUEM = _re(r"\b(?:pra|para|e) (?:voce|vc|si|o senhor|a senhora)\b.{0,25}\bou\b|\b(?:pra|para) quem (?:e|seria|vai ser)\b|"
                 r"\bquem (?:e que )?vai receber$")
_PEDE_NUMERO = _re(r"\bquant[oa]s?\b|\bvalor\b|\brenda\b|\bcpf\b|\bcep\b|\bnumero\b|\btelefone\b|\bque ano\b|\bdesde quando\b")
_CORTESIA = _re(r"^(?:oi |ola |bom dia |boa tarde |boa noite )*(?:\w+ )?(?:tudo (?:bem|bom|certo)|como (?:voce |vc )?(?:vai|esta)|certo|ta bom|"
                r"ok|combinado|pode ser)(?: (?:com voce|\w+))?$")
_PEDIDO = _re(r"^(?:\w+ )?(?:me |pode me |poderia me |preciso |agora (?:me|so)|so (?:mais|me)|confirma )")
_SIM_OU_NAO = {ASSINA, CELULAR, DECIDE, DIFICULDADE, CURADOR}
_IDADE_SIM_OU_NAO = _re(r"\b(?:maior|menor) de (?:idade|18|dezoito)\b|\bja (?:fez|completou|tem) (?:os )?(?:18|dezoito)\b")
# Alternativa ("lê e assina ou tem dificuldade?"), "quem decide?" e pergunta ao contrário ("não lê, é isso?") não têm sim nem não.
_SEM_SECA = _re(r"\bou\b(?! (?:escrever|escreve|assinar|assina|ler|le)\b)|\bnao\b|^(?:e )?(?:quem|como|quando|o que)\b")


@dataclass(frozen=True)
class Pergunta:
    """O que a casa perguntou por último. `assuntos`: os do caso, na ordem. `seca`: um "sim" ou "não" solto só pode responder a
    este assunto. `numero`: um número solto só pode ser a idade."""

    assuntos: tuple[str, ...] = ()
    seca: str = ""
    numero: bool = False

    @property
    def ultima(self) -> str:
        return self.assuntos[-1] if self.assuntos else ""


def _assuntos(frase: str) -> list[str]:
    """Os assuntos do caso numa frase já normalizada. Uma frase pode ter dois: "qual a idade dela, e ela sabe ler?"."""
    achados: list[str] = []
    if _PEDE_IDADE.search(frase):
        achados.append(IDADE)
    elif _PEDE_NASCIMENTO.search(frase):
        achados.append(NASCIMENTO)
    if _VAI_ASSINAR_POR.search(frase):
        return achados + [ROGO]
    if _PEDE_DIFICULDADE.search(frase):
        achados.append(DIFICULDADE)
    elif _PEDE_MOTIVO.search(frase):
        achados.append(MOTIVO)
    elif _PEDE_LEITURA.search(frase):
        achados.append(CELULAR if _NO_CELULAR.search(frase) else ASSINA)
    elif (m := _PEDE_ASSINATURA.search(frase)) and not re.search(r"\b(?:voce|vc)(?: \w+)?$", frase[:m.start()].strip()):
        achados.append(CELULAR if _NO_CELULAR.search(frase) else ASSINA)       # "você consegue assinar agora?" é do link
    if _PEDE_CURADOR.search(frase):
        achados.append(CURADOR)
    if _PEDE_DECIDE.search(frase) and MOTIVO not in achados and not re.search(
            r"\b(?:voce|vc) (?:que |quem )?(?:decide|resolve|entende|compreende)\b", frase):
        achados.append(DECIDE)
    if not achados and _PEDE_QUEM.search(frase):
        achados.append(QUEM)
    return achados


def _frases(texto: Any) -> list[str]:
    """As frases que pedem alguma coisa, normalizadas. Frase sem "?" também pede ("Me conta quantos anos ela tem.")."""
    saida = []
    for frase in re.split(r"(?<=[?!.])\s+|\n+", str(texto or "")):
        limpa = normal(frase)
        if limpa and ("?" in frase or _PEDIDO.search(limpa)):
            saida.append(limpa)
    return saida


def frases_sobre(textos: Iterable[Any], assunto: str) -> list[str]:
    """As frases (normalizadas) em que a casa perguntou este assunto."""
    return [frase for t in textos for frase in _frases(t) if assunto in _assuntos(frase)]


def perguntas(texto: Any) -> list[str]:
    """Os assuntos do caso perguntados num texto da casa (IA ou sistema), na ordem. Vazio = o texto não pergunta nada disso."""
    return [assunto for frase in _frases(texto) for assunto in _assuntos(frase)]


def perguntado(textos: Iterable[Any]) -> Pergunta:
    """O que a casa perguntou no último bloco dela (as mensagens depois da última do lead)."""
    frases = [f for t in textos for f in _frases(t) if not _CORTESIA.match(f)]
    por_frase = [_assuntos(f) for f in frases]
    assuntos = tuple(a for lista in por_frase for a in lista)
    # Junto da de sim ou não só pode estar a da idade, que se responde com número ("72", "não").
    de_sim_ou_nao = [a for a in assuntos if a in _SIM_OU_NAO]
    so_essas = all(lista and set(lista) <= _SIM_OU_NAO | {IDADE} for lista in por_frase)
    seca = de_sim_ou_nao[0] if len(de_sim_ou_nao) == 1 and so_essas and not any(
        _SEM_SECA.search(f) or _IDADE_SIM_OU_NAO.search(f) for f in frases) else ""
    pede_idade = [f for f, a in zip(frases, por_frase) if IDADE in a]
    outros = [f for f in frases if f not in pede_idade]
    numero = len(pede_idade) == 1 and len(re.findall(r"\bquant[oa]s?\b", pede_idade[0])) < 2 and not any(
        _PEDE_NUMERO.search(f) for f in outros)
    return Pergunta(assuntos, seca, numero)


# ------------------------------------------------------------------------------------------------ de quem é a frase
_POR_RELACAO = {
    "filho": "filho filha menino menina bebe nenem crianca garoto garota rapaz moca moco",
    "pai_mae": "mae mamae mainha pai papai painho",
    "conjuge": "marido esposo esposa mulher companheiro companheira",
}
_DO_PARENTE = {"avó": "avo vo vovo", "avô": "avo vo vovo"}
_GENTE = frozenset("""filho filha filhos filhas menino menina bebe nenem crianca garoto garota mae mamae mainha pai papai painho marido esposo
esposa mulher companheiro companheira namorado namorada avo vo vovo bisavo irma irmao irmaos tia tio sobrinha sobrinho neta neto sogra
sogro cunhada cunhado prima primo padrasto madrasta enteada enteado genro nora vizinha vizinho amiga amigo afilhada afilhado madrinha
padrinho advogada advogado medica medico doutora doutor psicologa cuidadora cuidador patrao patroa pastor gemeo gemeos""".split())
_EU = frozenset("eu mim comigo sou tenho estou leio assino nos gente".split())
_ARTIGOS = frozenset("o a os as um uma meu minha seu sua dona do da pro pra".split())
_NEUTRAS = frozenset("""oi ola opa bom boa dia tarde noite moca moco dra dr doutora doutor senhora senhor querida querido
e eh ele ela el ne viu ta tah ok entao mesmo mesma msm msmo tambem tb tbm ja sim gracas deus amem infelizmente
coitado coitada tadinho tadinha""".split())
_RISADA = _re(r"^(?:k{2,}|(?:rs)+|(?:ha){2,}|(?:he){2,}|h+a+h+a*)$")
_VIRA = _re(r"\b(?:ops|opa nao|pera|perai|errei|errad[oa]|engan\w+|na verdade|corrig\w+|quis dizer|quer dizer|digo|alias|mas|mais|so que|porem)\b")


def _do_titular(fatos: dict[str, Any]) -> frozenset[str]:
    """As palavras que só podem ser de quem vai receber: o nome e o parentesco. "Outro" (avó, tio, vizinha) só com o parentesco dito."""
    relacao = str(fatos.get("beneficiario_relacao") or "").strip().lower()
    palavras = set(_POR_RELACAO.get(relacao, "").split()) | set(normal(fatos.get("beneficiario_nome")).split())
    parente = str(fatos.get(donos.FATO_PARENTE) or "").split()
    if parente and relacao == "outro":
        palavras |= set(_DO_PARENTE.get(parente[-1], normal(parente[-1])).split())
    return frozenset(palavras)


def _de_outra_pessoa(fala: str, titular: frozenset[str]) -> bool:
    """A mensagem fala também de outra pessoa ("meu sogro que era analfabeto"): o "ele" pode ser dela."""
    return bool((set(fala.split()) & _GENTE) - titular - _NEUTRAS)


def _so_conhecidas(palavras: Iterable[str], livres: frozenset[str]) -> bool:
    return all(p in livres or _RISADA.match(p) for p in palavras)


def _diz(pedaco: str, nucleo: re.Pattern[str], livres: frozenset[str]) -> bool:
    """O pedaço diz o núcleo e mais nada que mude o sentido."""
    achado = nucleo.search(pedaco)
    return bool(achado) and _so_conhecidas((pedaco[:achado.start()] + " " + pedaco[achado.end():]).split(), livres)


# ------------------------------------------------------------------------------------------------ lê, assina e decide por si?
_VERBO = r"(?:ler|le|escrever|escreve|assinar|asinar|assina|asina)"
_NAO_P = r"(?:nao|n|num)"
_E_ANALFABETA = _re(rf"\b(?:(?:e|eh) )?anal?fabet[oa]\b(?! digital| funcional)|"
                    rf"\b{_NAO_P} (?:sabe|sab|aprendeu(?: a)?) (?:ler|escrever)(?: (?:nem|e|ou) (?:ler|escrever|assinar|asinar))*\b|"
                    rf"\b(?:ler|escrever) (?:el[ea] )?{_NAO_P} (?:le|sabe|aprendeu|escreve)\b|"
                    rf"\b{_NAO_P} le (?:nem|e {_NAO_P}|e nem) (?:escreve|assina|asina)\b")
_SO_O_NOME = _re(r"\bso (?:assina|asina|faz|escreve|desenha|sabe assinar|sabe escrever|sabe fazer) (?:so )?o (?:proprio )?nome\b|"
                 r"\b(?:assina|asina|faz|escreve) so o (?:proprio )?nome\b")
_COM_O_DEDO = _re(r"\b(?:so )?(?:assina |asina )?(?:so )?(?:com|poe|bota|usa|coloca|e) (?:so )?(?:o |a |no )?(?:dedo|dedao|polegar|digital)\b")
_LE_E_ASSINA = _re(r"\b(?:le|(?:sabe|consegue) (?:sim )?ler) e (?:tambem )?(?:escreve|escrever|assina|asina|assinar|asinar)\b")
_TEM_CURADOR = _re(r"\b(?:tem|possui) (?:um |uma )?curador[a]?\b|\bcurador[a]? (?:del[ea] )?(?:sou eu|e eu)\b|"
                   r"\b(?:eu )?sou (?:eu )?(?:a |o )?curador[a]?(?: del[ea])?\b|\btenho a curatela(?: del[ea])?\b|"
                   r"\binterditad[oa](?: (?:judicialmente|(?:pela|na) justica|pelo juiz))?\b")
_NAO_DECIDE = _re(r"\bquem (?:decide|resolve|responde)(?: tudo)?(?: por el[ea])? (?:sou eu|e eu)\b|"
                  r"\b(?:sou )?eu (?:que|q|quem) (?:decido|resolvo|respondo)(?: tudo)?(?: por el[ea])?\b|"
                  r"\bnao decide nada(?: sozinh[oa])?\b|\bnao responde por (?:si|el[ea])(?: mesm[oa])?\b")
_DECIDE_SOZINHA = _re(r"\blucid[oa]\b|\b(?:decide|resolve) (?:tudo |as coisas (?:del[ea] )?)?sozinh[oa]\b|"
                      r"\bel[ea] mesm[oa] (?:que |q |quem )?(?:decide|resolve)(?: tudo| as coisas(?: del[ea])?)?\b")
_CAUDA = frozenset("de tudo nada completa completo total nao muito bem direitinho certinho normal normalmente perfeitamente super hoje".split())

_SECO_SIM = frozenset("sim s ss aham uhum claro isso certeza".split())
_SECO_SIM_VERBO = frozenset("consegue concegue conssegue sabe normal normalmente perfeitamente tranquilo".split())
_SECO_NAO = frozenset("nao n num nunca negativo nenhum nenhuma".split())
_SECAS = (_NEUTRAS - {"ja"}) | _SECO_SIM | _SECO_SIM_VERBO | _SECO_NAO | frozenset(
    "le ler assina asina assinar asinar bem muito direitinho certinho tudo com ainda a".split())
# Outra pergunta do lead junto da resposta ("não" ... "tem problema?") não muda a resposta, se não falar do mesmo assunto.
_DO_ASSUNTO = _re(r"\b(?:ler?|leio|letra\w*|assin\w*|asin\w*|escrev\w*|nome|dedo|digital|curador\w*|decid\w*|resolv\w*|entend\w*|mas|so)\b")


def _sem_o_que_nao_e_resposta(brutas: list[Any], limpas: list[str]) -> list[str]:
    """Tira a mensagem que é só a idade e a pergunta do lead de outro assunto: o que sobra é a resposta do sim ou não."""
    return [l for b, l in zip(brutas, limpas) if not re.fullmatch(r"\d+", l)
            and not (str(b).strip().endswith("?") and not _DO_ASSUNTO.search(l))]


def _seca(falas: list[str], assunto: str) -> str:
    """'sim' ou 'nao' quando o turno inteiro é só isso ("consegue sim", "n", "não consegue"); '' na dúvida."""
    palavras = " ".join(falas).split()
    livres = _SECAS | (frozenset("decide resolve entende sozinho sozinha".split()) if assunto == DECIDE else frozenset()) | (
        frozenset(["tem"]) if assunto in (CURADOR, DIFICULDADE) else frozenset())
    if not palavras or not _so_conhecidas(palavras, livres):
        return ""
    vistas = set(palavras)
    nao, sim = bool(vistas & _SECO_NAO), bool(vistas & _SECO_SIM)
    if nao and sim:
        return ""
    if nao:
        return NAO
    verbos = _SECO_SIM_VERBO | ({"decide", "resolve", "entende"} if assunto == DECIDE else set()) | (
        {"tem"} if assunto in (CURADOR, DIFICULDADE) else set())
    return SIM if sim or vistas & verbos else ""


def _da_resposta_seca(resposta: str, assunto: str) -> dict[str, str]:
    if assunto == ASSINA:
        return {FATO_ASSINA: resposta}
    if assunto == CELULAR:                             # o "não" pode ser do aparelho: a próxima pergunta é a de ler e assinar
        return {FATO_ASSINA: SIM} if resposta == SIM else {}
    if assunto == DIFICULDADE:
        return {FATO_ASSINA: SIM} if resposta == NAO else {}
    if assunto == DECIDE:
        return {FATO_DECIDE: resposta}
    return {FATO_DECIDE: NAO} if assunto == CURADOR and resposta == SIM else {}


def _ditos(falas: Iterable[Any], fatos: dict[str, Any], na_assinatura: bool) -> dict[str, tuple[str, str]]:
    """O que o lead diz com todas as letras de quem vai receber ("ela é analfabeta", "só assina o nome", "sou curadora dele")."""
    titular = _do_titular(fatos)
    livres = _NEUTRAS | _ARTIGOS | titular | _CAUDA | {"dele", "dela"}
    achados: dict[str, tuple[str, str]] = {}
    for bruta in falas:
        fala, trecho = normal(bruta), " ".join(str(bruta or "").split())[:200]
        if _de_outra_pessoa(fala, titular) or donos.quem_fala(fatos) == PROPRIO:
            continue
        for pedaco in (normal(p) for p in re.split(r"[.;!?\n,:()]+|\b(?:e tamb[eé]m|mas|s[oó] que)\b", str(bruta or ""))):
            palavras = set(pedaco.split())
            if not palavras or (not palavras & (titular | {"ele", "ela", "dele", "dela"}) and set(fala.split()) & _EU):
                continue                               # frase sem dono numa mensagem em que a pessoa também fala dela mesma
            if any(_diz(pedaco, n, livres) for n in (_TEM_CURADOR, _NAO_DECIDE)) and not re.search(r"\b(?:nao|n|sem) (?:tem|possui|e|ta)\b", pedaco):
                achados[FATO_DECIDE] = (NAO, trecho)
            elif _diz(pedaco, _DECIDE_SOZINHA, livres) and not re.search(r"\b(?:nao|n|nem)\b", pedaco):
                achados[FATO_DECIDE] = (SIM, trecho)
            elif _diz(pedaco, _E_ANALFABETA, livres) and not re.search(r"\b(?:nao|n) (?:e|eh) anal", pedaco):
                achados[FATO_ASSINA] = (NAO_SABE, trecho)
            elif not na_assinatura and any(_diz(pedaco, n, livres) for n in (_SO_O_NOME, _COM_O_DEDO)) and not re.search(r"\b(?:nao|n)\b", pedaco):
                achados[FATO_ASSINA] = (NAO_SABE, trecho)      # com o link aberto, "com o dedo" é o desenho na tela
            elif _diz(pedaco, _LE_E_ASSINA, livres) and not re.search(r"\b(?:nao|n|nem|mal)\b", pedaco):
                achados[FATO_ASSINA] = (SIM, trecho)
    return achados


# ------------------------------------------------------------------------------------------------ idade
_UNIDADES = {n: i for i, n in enumerate("zero um dois tres quatro cinco seis sete oito nove dez onze doze treze quatorze quinze "
                                        "dezesseis dezessete dezoito dezenove".split())} | {"uma": 1, "duas": 2, "catorze": 14}
_DEZENAS = {n: (i + 2) * 10 for i, n in enumerate("vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split())}
_POR_EXTENSO = re.compile(rf"\b(?:({'|'.join(_DEZENAS)})(?: e ({'|'.join(u for u, v in _UNIDADES.items() if 0 < v < 10)}))?|"
                          rf"({'|'.join(sorted(_UNIDADES, key=len, reverse=True))}))\b(?= (?:anos?|aninhos?|mes(?:es)?)\b|$)")
_ANOS = r"(?:anos?|aninhos?|anus)"
_IDADE_LIVRE = _NEUTRAS | _ARTIGOS | frozenset("tem com fez completou so agora hoje hj idade de dele dela anos ano aninhos anus feitos completos".split())
_IDADE_MINHA = frozenset("eu tenho estou to fiz completei minha".split())
_CONSERTO = _re(r"^(?:(?:eu|ops|opa|desculpa|perdao|na verdade|e que|que) )*(?:(?:digitei|falei|escrevi|coloquei|mandei) (?:a idade )?errad[oa]"
                r"|errei(?: a idade)?|me enganei|corrigindo|na verdade|desculpa|digo|alias)\b ?")
_QUANDO_FAZ = frozenset(("em no na dia mes semana ano que q vem proximo proxima agora amanha daqui a pouco esse este ja so vai fazer "
                         "faz completa completar inteira ainda janeiro fevereiro marco abril maio junho julho agosto setembro outubro "
                         "novembro dezembro").split())
_VAI_FAZER = _re(rf"\b(?:vai (?:fazer|completar|inteirar|interar)|vou (?:fazer|completar)|faz|faco|fara|completa|completo|inteira) "
                 rf"(\d{{1,3}})(?: {_ANOS})?(?= (?:so |agora |ja )*(?:em|no|na|dia|mes|semana|ano|proxim\w+|amanha|daqui|esse|este)\b)")
_MAIOR = _re(r"\b(?:e |eh |ja e )?(?:d[ei] maior|maior de (?:idade|18|dezoito)|adult[oa])\b")
_MENOR = _re(r"\b(?:e |eh |ainda e )?(?:d[ei] menor|menor de (?:idade|18|dezoito))\b")


def _com_algarismos(texto: str) -> str:
    def troca(m: re.Match[str]) -> str:
        return str(_DEZENAS[m.group(1)] + _UNIDADES.get(m.group(2) or "zero", 0)) if m.group(1) else str(_UNIDADES[m.group(3)])

    return _POR_EXTENSO.sub(troca, texto)


def _idade_da_fala(fala: str, fatos: dict[str, Any], titular: frozenset[str]) -> tuple[int | None, bool]:
    """(idade, consertou) de uma mensagem que é só a idade: "19", "ela tem 19 anos", "digitei errado ele tem 19", "vai fazer 18 em
    abril" (17 hoje), "8 meses" (0)."""
    limpa = _com_algarismos(fala)
    sem_conserto = _CONSERTO.sub("", limpa)
    consertou = sem_conserto != limpa
    proprio = donos.quem_fala(fatos) == PROPRIO
    livres = _IDADE_LIVRE | titular | (_IDADE_MINHA if proprio else frozenset())
    if vai := _VAI_FAZER.search(sem_conserto):
        minha = bool(re.match(r"vou|faco|completo", vai.group(0)))
        resto = re.sub(r"\bdia \d{1,2}\b", " ", sem_conserto[:vai.start()] + " " + sem_conserto[vai.end():]).split()
        if minha == proprio and _so_conhecidas(resto, livres | _QUANDO_FAZ) and int(vai.group(1)) > 0:
            return int(vai.group(1)) - 1, consertou
        return None, consertou
    if re.fullmatch(rf"(?:\D+ )?(\d{{1,2}}) {_ANOS} e \d{{1,2}} mes(?:es)?(?: \D+)?", sem_conserto):
        sem_conserto = re.sub(r" e \d{1,2} mes(?:es)?", "", sem_conserto)
    numeros = re.findall(r"\d+", sem_conserto)
    if len(numeros) != 1 or int(numeros[0]) > 120:
        return None, consertou
    if re.search(r"\d+ (?:mes|meses)\b", sem_conserto):
        resto = re.sub(r"\d+ (?:mes|meses)\b", " ", sem_conserto).split()
        return (0 if _so_conhecidas(resto, livres) else None), consertou
    resto = [p for p in sem_conserto.split() if not p.isdigit()]
    return (int(numeros[0]) if _so_conhecidas(resto, livres) else None), consertou


def _idade(falas: list[str], pergunta: Pergunta, fatos: dict[str, Any]) -> int | None:
    titular = _do_titular(fatos)
    idades, consertou = set(), False
    for fala in falas:
        # "abri aqui e tá como se ele fosse criança, eu digitei errado ele tem 19": o conserto vale mesmo no fim de outra conversa.
        if (m := re.search(r"\b(?:eu )?(?:digitei|falei|escrevi|coloquei) (?:a idade )?errad[oa]\b.*$", fala)) and not re.search(
                r"\d", _com_algarismos(fala[:m.start()])):
            fala = m.group(0)
        if not re.search(r"\d", _com_algarismos(fala)):
            if _VIRA.search(fala) or set(fala.split()) & {"eu", "mim"} or _de_outra_pessoa(fala, titular):
                return None                            # "14" ... "ops, esse é o irmão"; "34" ... "mas é pro meu menino"
            continue
        idade, conserto = _idade_da_fala(fala, fatos, titular)
        if idade is None:
            return None
        com_dono = bool(re.search(rf"\b(?:tem|tenho|fez|fiz|faz|faco)\b.*\b\d+ {_ANOS}\b", _com_algarismos(fala))) and (
            donos.quem_fala(fatos) == PROPRIO or bool(set(fala.split()) & (titular | {"ele", "ela"})))
        if not (pergunta.numero or conserto or com_dono):
            return None                                # número solto sem ninguém ter perguntado a idade
        idades.add(idade)
        consertou = consertou or conserto
    return idades.pop() if len(idades) == 1 else None


def _maior(falas: list[str], pergunta: Pergunta, fatos: dict[str, Any]) -> str:
    """'sim' (maior de idade) ou 'nao', dito sem a idade: "já é de maior", "é menor de idade"."""
    titular = _do_titular(fatos)
    livres = _NEUTRAS | _ARTIGOS | titular | frozenset(["ainda", "so"])
    ditos = set()
    for fala in falas:
        if _de_outra_pessoa(fala, titular) or re.search(r"\d", _com_algarismos(re.sub(r"\bmaior de 18|menor de 18", "", fala))):
            return ""
        if _VIRA.search(fala):
            return ""
        if _diz(fala, _MENOR, livres) or (pergunta.numero and re.fullmatch(r"(?:e |ainda e |ele e |ela e )*menor", fala)):
            ditos.add(NAO)
        elif _diz(fala, _MAIOR, livres) or (pergunta.numero and re.fullmatch(r"(?:e |ja e |ele e |ela e |ja )*maior", fala)):
            ditos.add(SIM)
    return ditos.pop() if len(ditos) == 1 else ""


# ------------------------------------------------------------------------------------------------ a leitura do turno
def ler(pergunta: Pergunta, falas: Iterable[Any], fatos: dict[str, Any], na_assinatura: bool = False) -> dict[str, tuple[Any, str]]:
    """{fato: (valor, trecho)} do que o lead disse agora com todas as letras. Vazio quando há qualquer dúvida."""
    brutas = [f for f in falas if normal(f)]
    limpas = [normal(f) for f in brutas]
    if not limpas:
        return {}
    trecho = " ".join(" ".join(str(b).split()) for b in brutas)[:200]
    lidos: dict[str, tuple[Any, str]] = {}
    if (idade := _idade(limpas, pergunta, fatos)) is not None:
        com_numero = next((b for b, l in zip(brutas, limpas) if re.search(r"\d", _com_algarismos(l))), trecho)
        lidos["beneficiario_idade"] = (idade, " ".join(str(com_numero).split())[:200])
    elif maior := _maior(limpas, pergunta, fatos):
        lidos[FATO_MAIOR] = (maior, trecho)
    agora = {**fatos, **{c: v for c, (v, _) in lidos.items()}}
    if donos.faixa(agora) == donos.CRIANCA:
        return lidos                                   # de criança ninguém precisa saber se lê, assina ou decide
    ditos = _ditos(brutas, agora, na_assinatura)
    if not ditos and pergunta.seca and not na_assinatura and donos.quem_fala(agora) != PROPRIO:
        if resposta := _seca(_sem_o_que_nao_e_resposta(brutas, limpas), pergunta.seca):
            ditos = {c: (v, trecho) for c, v in _da_resposta_seca(resposta, pergunta.seca).items()}
    return {**lidos, **ditos}


# ------------------------------------------------------------------------------------------------ o número que a IA leu é a idade?
_NAO_E_IDADE = _re(rf"\bdesde (?:os |de |que (?:tinha|fez) |uns |a idade de )?\d+|\b(?:idade mental|cabeca|mente)(?: \w+){{0,6}} \d+|"
                   rf"\bla[ul]do(?: \w+){{0,3}} \d+|\b(?:faz|ha|tem|por|uns|mais de) \d+ {_ANOS} (?:que|de|atras|sem|com)\b|"
                   rf"\bfaz(?: \w+)? \d+ {_ANOS}\b|\bha(?: \w+)? \d+ {_ANOS}\b|\bcasad\w+(?: \w+){{0,3}} \d+|"
                   rf"\b\d+ {_ANOS} (?:de (?:casad|servi|contribu|carteira|roca|trabalh|tratament|convi)\w*|atras|juntos|que)\b|"
                   rf"\b\d+ ?(?:x|vezes|sessoes|dias?(?! \d)|semanas?|reais|horas?|mil|kg|kilos?|quilos?|graus?)\b|\bquando (?:tinha|fez) \d+|"
                   rf"\b(?:no|do|ao) \d+ ano\b|\b(?:derrame|avc|acidente|crise|infarto)(?: \w+){{0,3}} com \d+|"
                   rf"\bcom \d+ {_ANOS} (?:ele|ela) (?:teve|sofreu|ficou)\b|\bnao tenho \d+|\bantes de (?:fazer|completar) \d+")
_DE_QUEM_ESCREVE = _re(rf"\b(?:eu )?(?:tenho|to com|estou com|fiz|completei|sou de) \d+\b|\beu (?:ja )?(?:tenho|tava|tinha)? ?\d+|\b\d+(?: {_ANOS})? eu\b")


def idade_certa(texto: Any, valor: int, fatos: dict[str, Any]) -> int | None:
    """Confere a idade que a IA leu com o que está escrito: o mesmo número; um a menos ("vai fazer 18 em abril" = 17 hoje); ou None
    quando o número é de outra coisa ("recebia desde os 9 anos", "eu tenho 41" de quem escreve por outra pessoa). Número que nem
    aparece na fala veio de uma conta: vale."""
    limpo, numero = _com_algarismos(normal(texto)), str(valor)
    if numero not in re.findall(r"\d+", limpo):
        return valor
    resto = _NAO_E_IDADE.sub(" ", limpo)
    if donos.quem_fala(fatos) == OUTRO:
        resto = _DE_QUEM_ESCREVE.sub(" ", resto)
    if numero not in re.findall(r"\d+", resto):
        return None
    if re.search(rf"\b{numero} me[sz]es\b", resto) and not re.search(rf"\b{numero} {_ANOS}\b", resto):
        return 0                                       # "8 mezes": bebê
    vai = [m for m in _VAI_FAZER.finditer(resto) if m.group(1) == numero]
    return valor - 1 if vai and valor > 0 and len(re.findall(rf"\b{numero}\b", resto)) == len(vai) else valor


_MESES = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()
_DATA = _re(r"(?<!\d)(\d{1,2})\s*[/.\-\s]\s*(\d{1,2})\s*[/.\-\s]\s*(\d{4}|\d{2})(?!\d)")
_DATA_ESCRITA = _re(rf"\b(\d{{1,2}}) (?:de |do )?({'|'.join(_MESES)}) (?:de |do )?(\d{{4}}|\d{{2}})\b")


def idade_pela_data(texto: Any, hoje: date) -> int | None:
    """"12/03/2006", "12 de março de 2006" -> a idade em `hoje`. Ano com dois dígitos: até o ano de hoje é 20xx."""
    limpo = cdados._sem_acento(texto)
    achado = _DATA.search(limpo) or _DATA_ESCRITA.search(limpo)
    if not achado:
        return None
    dia, mes, ano = achado.groups()
    ano_n = int(ano) + (0 if len(ano) == 4 else 2000 if int(ano) <= hoje.year % 100 else 1900)
    try:
        nasceu = date(ano_n, _MESES.index(mes) + 1 if mes in _MESES else int(mes), int(dia))
    except ValueError:
        return None
    anos = hoje.year - nasceu.year - ((hoje.month, hoje.day) < (nasceu.month, nasceu.day))
    return anos if 0 <= anos <= 120 else None


# ------------------------------------------------------------------------------------------------ quem é quem
def eu_assino(pergunta: Pergunta, falas: Iterable[Any]) -> bool:
    """"Quem vai assinar por ela é você?" -> "sim", "eu mesma", "sou eu, a filha"."""
    if pergunta.ultima != ROGO:
        return False
    for fala in falas:
        inicio = normal(re.split(r"[.;!?\n,:()]+", str(fala or "").strip() + " ", maxsplit=1)[0])
        if re.match(r"^(?:nao|n)\b", inicio):
            return False
        if re.match(r"^(?:(?:sim|isso|claro|aham|uhum|pode ser|vai ser|serei|sou|e) )*(?:eu|sou eu)\b(?! (?:acho|vou ver|nao))", inicio) \
                or _seca([inicio], ROGO) == SIM or re.search(r"\b(?:eu (?:mesm[oa]|msm[oa]?|assino|que assino|q assino)|sou eu)\b", inicio):
            return True
    return False


def concorda(falas: Iterable[Any]) -> bool:
    """"Isso", "sim, é", "certo": o lead só confirmou o que a casa perguntou."""
    palavras = " ".join(normal(f) for f in falas).split()
    return bool(palavras) and set(palavras) <= _SECO_SIM | _NEUTRAS | {"e", "eh", "mesmo", "certo", "correto", "exato"} \
        and bool(set(palavras) & (_SECO_SIM | {"e", "eh", "certo", "correto", "exato"}))


def pra_mim(falas: Iterable[Any]) -> bool:
    """Resposta a "é pra você ou pra outra pessoa?"."""
    return any(re.match(r"^(?:(?:e|eh|seria|sim|isso|oi+|ola) )*(?:(?:pra|para) mim\b|(?:pra|para) eu mesm|sou eu\b|eu mesm[oa]\b|eu msm|"
                        r"(?:e )?meu mesmo\b|mim mesm|(?:pra|para) mim msm)", normal(f)) for f in falas)


_PARENTES = {"mae": "mãe", "mamae": "mãe", "mainha": "mãe", "pai": "pai", "papai": "pai", "painho": "pai", "filho": "filho",
             "filha": "filha", "menino": "filho", "menina": "filha", "marido": "marido", "esposo": "marido", "esposa": "esposa",
             "mulher": "esposa", "companheiro": "companheiro", "companheira": "companheira", "avo": "avó", "vo": "avó", "vovo": "avó",
             "irma": "irmã", "irmao": "irmão", "tia": "tia", "tio": "tio", "sobrinha": "sobrinha", "sobrinho": "sobrinho",
             "neta": "neta", "neto": "neto", "sogra": "sogra", "sogro": "sogro", "nora": "nora", "genro": "genro",
             "cunhada": "cunhada", "cunhado": "cunhado", "madrasta": "madrasta", "padrasto": "padrasto", "enteada": "enteada",
             "enteado": "enteado", "prima": "prima", "primo": "primo"}
_MEU_PARENTE = _re(rf"\b(?P<antes>(?:pra|para|pro|pela|pelo|da|do) (?:o |a )?)?(?P<meu>minha|meu)(?: propri[oa]| querid[oa])? (?P<quem>{'|'.join(_PARENTES)})\b")


def quem_recebe(falas: Iterable[Any], fatos: dict[str, Any]) -> str:
    """"a sua mãe", "o seu avô": como o lead chama quem vai receber, quando não há dúvida de quem é."""
    relacao = str(fatos.get("beneficiario_relacao") or "").strip().lower()
    if relacao not in (*_POR_RELACAO, "outro"):
        return ""
    proximos = set(" ".join(_POR_RELACAO.values()).split())
    combina = set(_POR_RELACAO[relacao].split()) if relacao != "outro" else set(_PARENTES) - proximos
    soltos: list[str] = []
    for fala in falas:
        for m in _MEU_PARENTE.finditer(normal(fala)):
            if m.group("quem") not in combina:
                continue
            dela = m.group("meu") == "minha"
            nome = _PARENTES[m.group("quem")]
            nome = "avô" if nome == "avó" and not dela else nome
            chamado = f"{'a sua' if dela else 'o seu'} {nome}"
            if chamado not in donos.COMO_CHAMA:
                continue
            if m.group("antes"):                       # "é pra minha mãe", "o BPC do meu pai"
                return chamado
            soltos.append(chamado)
    return soltos[0] if len(set(soltos)) == 1 else ""


# ------------------------------------------------------------------------------------------------ de quem é o CPF
_CPF = re.compile(r"(?<!\d)\d{3}[.\s]?\d{3}[.\s]?\d{3}[-.\s]?\d{2}(?!\d)")
RECEBE, ESCREVE = "recebe", "escreve"
_PARENTE = "|".join(sorted(_GENTE, key=len, reverse=True))


def dono_do_pedido(pedido: Any, fatos: dict[str, Any]) -> str:
    """De quem é o dado pedido na última mensagem da casa, no contrato de adulto: de quem recebe, de quem escreve ou de quem
    assina a rogo."""
    recebe = normal(donos.nome_de_quem_recebe(fatos))
    escreve = normal(donos.nome_proprio(fatos.get("nome")))
    rogo = normal(donos.nome_proprio(fatos.get("rogo_nome")))
    trecho = normal(re.split(r"(?<=[.!?])\s+", str(pedido or "").strip())[-1])
    trecho = re.sub(rf"^{re.escape(escreve)} | {re.escape(escreve)}$", " ", trecho).strip() if escreve else trecho
    if re.search(r"\bassina(?:r|ndo)?\b", trecho) or (rogo and rogo != recebe and re.search(rf"\b{re.escape(rogo)}\b", trecho)):
        return ROGO
    if re.search(r"\bd(?:ele|ela|o titular|a titular)\b|\bquem vai receber\b|\bbeneficiari[oa]\b", trecho) or (
            recebe and re.search(rf"\b{re.escape(recebe)}\b", trecho)) or re.search(rf"\b(?:do|da) (?:seu|sua) (?:{_PARENTE})\b", trecho):
        return RECEBE
    return ESCREVE if re.search(r"\b(?:seu|sua)\b", trecho) else ""


def _em_volta_dos_numeros(texto: str) -> list[tuple[str, str, str]]:
    """[(número, o que vem antes e é dele, o que vem depois e é dele)]: "o dela é 111 e o meu 222", "111 é o meu, 222 é o dela"."""
    achados, saida, inicio = list(_CPF.finditer(texto)), [], 0
    for i, m in enumerate(achados):
        antes = texto[inicio:m.start()]
        if i + 1 == len(achados):
            depois = re.split(r"[,.;\n]", texto[m.end():m.end() + 40])[0]
        else:
            meio = texto[m.end():achados[i + 1].start()]
            corte = re.search(r"[,.;\n]|\be\b", meio)
            depois = meio[:corte.start()] if corte else "" if normal(antes) else meio
            inicio = m.end() + len(depois)
        saida.append((m.group(0), normal(antes), normal(depois)))
    return saida


def donos_dos_cpfs(falas: Iterable[Any], pedido: Any, fatos: dict[str, Any]) -> list[tuple[str, str]]:
    """[(CPF formatado, de quem)] dos CPFs válidos escritos agora, no contrato de adulto. O que o lead escreve junto do número diz
    de quem ele é; sem isso, vale o que a casa pediu. Vazio no "de quem" = não dá para saber."""
    recebe = normal(donos.nome_de_quem_recebe(fatos))
    escreve = normal(donos.nome_proprio(fatos.get("nome")))
    e_o = r"(?:(?:e|eh|esse|este|isso) )*(?:o )?(?:cpf )?"
    saida = []
    for fala in falas:
        for numero, antes, depois in _em_volta_dos_numeros(str(fala or "")):
            cpf = cdados.formatar_cpf(numero)
            if not cpf:
                continue
            if re.search(rf"\b(?:meu|minha|eu)\b(?! (?:{_PARENTE})\b)", antes) or re.fullmatch(rf"{e_o}meu(?: mesmo)?", depois) \
                    or (escreve and escreve != recebe and re.search(rf"\b{re.escape(escreve)}\b", antes)):
                dono = ESCREVE
            elif re.search(rf"\bd(?:ele|ela)\b|\b(?:do|da) (?:meu |minha )?(?:{_PARENTE})\b", antes) \
                    or re.fullmatch(rf"{e_o}(?:dele|dela|(?:do|da) (?:meu |minha )?(?:{_PARENTE}))", depois) \
                    or (recebe and re.search(rf"\b{re.escape(recebe)}\b", antes)):
                dono = RECEBE
            else:
                dono = dono_do_pedido(pedido, fatos)
            saida.append((cpf, dono))
    return saida
