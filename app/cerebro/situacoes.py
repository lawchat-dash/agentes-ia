"""Situações da auditoria de 23/12 (229 leads, 13 com erro): dúvida que ficou sem resposta, explicação oferecida e não dada,
CEP com dígito a mais, insistência em papel rural e lead que chegou na venda sem triagem.

Só lê a conversa e devolve a linha "(sistema)" do turno: a IA decide o que falar."""
from __future__ import annotations

import re
from typing import Any

from app.cerebro.extrator import normalizar, sem_conteudo_de_midia

_IA = ("você", "ia")


def _n(texto: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9%]+", normalizar(sem_conteudo_de_midia(str(texto or "")))))


def ultimo_bloco_da_ia(historico: list[dict[str, Any]] | None) -> list[str]:
    """Balões da IA depois da última fala do lead; vazio se quem falou por último foi a equipe."""
    bloco: list[str] = []
    for m in reversed(historico or []):
        if m.get("autor") not in _IA:
            if m.get("autor") != "lead":
                return []
            break
        bloco.insert(0, str(m.get("texto") or ""))
    return bloco


# --- Explicação oferecida e aceita (Renata edf710b4, Elson e875c1d1 e bc1b0b75): "Quer que eu explique?" / "Sim" / outro assunto.
_OFERECE_EXPLICAR = re.compile(r"\b(?:quer|gostaria|prefere) que (?:eu )?(?:te |lhe )?(?:expli\w+|mostre|conte)\b|"
                               r"\bposso (?:te |lhe )?(?:explicar|mostrar)\b|\bquer (?:saber|entender) (?:como|melhor|mais)\b")
# O convite do roteiro ("como funciona o benefício", honorários) já tem o próprio passo: áudio ou explicação da etapa.
_CONVITE_DO_ROTEIRO = re.compile(r"\bfunciona\w*\b|\bhonorari\w*|\bcobranca\b|\bpagamento\b|\bcondicoes\b|\bbeneficio\b.{0,12}$|"
                                 r"\bmuda na (?:sua )?vida\b|\bresumo\b|\bformaliza\w*|\bproximo passo\b|\bpasso a passo\b|"
                                 r"\bcontrato\b|\bcomec\w+$")
_ACEITOU = re.compile(r"^(?:ola |oi |bom dia |boa tarde |boa noite )?(?:sim+|s|ss|quero|queria|pode|claro|por favor|gostaria|"
                      r"com certeza|ok|uhum|aham)(?: (?:sim|quero|pode|claro|por favor|explicar|explica|gostaria|obrigad[oa]|"
                      r"me|ser|doutora?|senhora?|moca|ok))*$")


# 24/12 (Setti da2a5f45, Frederico Matos 353a91c8): na triagem o convite do roteiro ainda não existe; "quer que eu explique como
# funciona?" vem do lembrete, e a resposta costuma ser mais que um "sim" ("Explica melhor como é isso", "Sim, de que forma?").
_CONVITE_DE_OUTRA_ETAPA = re.compile(r"\bhonorari\w*|\bcobranca\b|\bpagamento\b|\bresumo\b|\bformaliza\w*|\bcontrato\b")
_OFERTA_DO_LEMBRETE = re.compile(r"\b(?:quer|gostaria de|posso te dar|prefere) (?:receber |ouvir |ver )?(?:essa|a|uma) explicacao\b")
_ACEITOU_COM_MAIS = re.compile(r"^(?:ola |oi |bom dia |boa tarde |boa noite )?(?:(?:me )?expli(?:ca|que|car)\b.*|"
                               r"(?:sim|quero|pode|claro)\b(?!.*\b(?:nao|mas|depois|amanha)\b)(?: \w+){0,10})$")


def linha_explicacao_aceita(historico: list[dict[str, Any]] | None, novas: list[str] | None, triagem: bool = False) -> str | None:
    bloco, fala_do_lead = ultimo_bloco_da_ia(historico), _n(" ".join(map(str, novas or [])))
    if not bloco or "?" not in bloco[-1]:
        return None
    if not _ACEITOU.match(fala_do_lead) and not (triagem and _ACEITOU_COM_MAIS.match(fala_do_lead)):
        return None
    fala = " ".join(bloco[-1].split())
    perguntas = re.findall(r"[^?.!\n]*\?", fala)
    if not perguntas or not (_OFERECE_EXPLICAR.search(_n(perguntas[-1])) or _OFERTA_DO_LEMBRETE.search(_n(perguntas[-1]))):
        return None
    # "Quer que eu explique?" sozinho: o assunto está na frase de antes.
    assunto = perguntas[-1] if len(_n(perguntas[-1]).split()) > 6 else fala[-260:]
    if (_CONVITE_DE_OUTRA_ETAPA if triagem else _CONVITE_DO_ROTEIRO).search(_n(assunto)):
        return None
    return (f"(sistema) Você ofereceu explicar (\"{assunto.strip()}\") e o lead aceitou. Explique AGORA, em 1 ou 2 frases, com o "
            "que o roteiro, a BASE e os DADOS DO ESCRITÓRIO dizem disso; não diga que será explicado depois nem troque de "
            "assunto. Só depois faça a próxima pergunta."
            + (" Preço e honorários continuam para a etapa certa." if triagem else ""))


# --- Dúvida dos honorários com mais de um ponto (Sousa & Costa d19d9be5: "o retroativo é todo de vocês? ou 30%?").
_ATRASADOS = re.compile(r"\b(?:retroativ\w*|atrasad\w*)\b")
_PARTE_DE_QUEM = re.compile(r"\b(?:tod[oa]|tudo|fica\w*|(?:de|pra|para|com) voces|escritorio|\d+ ?%|por cento|porcento|quanto|metade|parte)\b")
_COMO_PAGA = re.compile(r"\b(?:de uma vez|tudo junto|sem receber|nao (?:recebo|vou receber) nada|desconta\w*|parcela\w*|divid\w*)\b")
_PERGUNTA = re.compile(r"\?|\b(?:e isso|quer dizer|entao (?:eu|voces)|como (?:vai ser|funciona|fica)|sera que|no caso|quanto|qual)\b")


_FALA_DOS_HONORARIOS = re.compile(r"\bhonorari\w*|\bparcela\w*|\bcobr\w+|\b30 ?%|\bpor cento\b|\bsalarios? minimos?\b")


def linha_honorarios_ponto_a_ponto(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str | None:
    # Só quando a conversa está nos honorários: "atrasado" e "parcela" no meio de um relato do INSS não são esta dúvida.
    if not _FALA_DOS_HONORARIOS.search(_n(" ".join(ultimo_bloco_da_ia(historico)))):
        return None
    cru = normalizar(sem_conteudo_de_midia(" ".join(map(str, novas or [])))) + (" ?" if "?" in " ".join(map(str, novas or [])) else "")
    fala = _n(" ".join(map(str, novas or [])))
    dos_atrasados = _ATRASADOS.search(fala) and _PARTE_DE_QUEM.search(fala)
    if not _PERGUNTA.search(cru) or not (dos_atrasados or _COMO_PAGA.search(fala)) or len(fala.split()) < 4:
        return None
    return ("(sistema) O lead tem uma dúvida sobre como os honorários são pagos. Responda CADA ponto que ele perguntou, pelo card de "
            "HONORÁRIOS: a parte sobre o benefício mensal, a parte dos atrasados (quanto fica com ele e quanto com o escritório) e "
            "como se paga. Se ele entendeu errado, corrija com os números do card. Só o que não estiver no card fica para o "
            "escritório explicar. Termine vendo se ficou claro, sem pedir a ficha nesta resposta.")


# --- Quanto vou receber (Sousa & Costa a29efdc2): "se for 100 ou 200 não compensa" e a IA só disse que não podia estimar.
_QUANTO_RECEBO = re.compile(
    r"\bquanto (?:que )?(?:eu |ele |ela |a gente )?(?:vou|vai|irei|ira|iria|posso|poderia|pode|devo)(?: \w+){0,2} (?:receber|ganhar|tirar)\b|"
    r"\bquanto (?:eu |ele |ela )?(?:receberia|receberei|ganharia|recebo|recebe) (?:por mes|mensal\w*|de beneficio|nesse|desse)\b|"
    r"\b(?:valor|media)\b.{0,40}\b(?:receber\w*|mensal|por mes)\b|\bquanto (?:e|seria|sera|da) (?:o |mais ou menos o )?(?:valor d[oe] (?:beneficio|auxilio)|"
    r"(?:beneficio|auxilio))\b|\bqual (?:e |o |seria o |e o )*valor d[oe] (?:beneficio|auxilio)\b")
_DO_ESCRITORIO = re.compile(r"\b(?:cobr\w+|honorari\w*|pagar (?:a|pra|para) voces|voces (?:recebem|ganham))\b")
LINHA_QUANTO_RECEBO = (
    "(sistema) O lead quer saber quanto o Auxílio-Acidente paga por mês, e isso decide se ele segue. Não dê número nem estimativa, "
    "mas explique a regra em 1 ou 2 frases: o valor é metade (50%) da média dos salários em que ele contribuiu, pago todo mês, junto "
    "com o salário se ele trabalhar, até a aposentadoria; por isso depende dos salários dele, e o escritório faz o cálculo exato. Não "
    "responda só que não dá para estimar.")


def linha_quanto_recebo(novas: list[str] | None) -> str | None:
    fala = _n(" ".join(map(str, novas or [])))
    return LINHA_QUANTO_RECEBO if _QUANTO_RECEBO.search(fala) and not _DO_ESCRITORIO.search(fala) else None


# --- BPC por idade (Fernando 978dcdd5, 60 anos): perguntou se teria de esperar e não ouviu que o BPC por idade é aos 65.
_ESPERAR_A_IDADE = re.compile(r"\b(?:esper\w+|aguard\w+|falta\w*)\b.{0,60}\b(?:anos?|idade)\b|\b(?:com|qual|que|quantos) (?:a )?(?:idade|anos)\b.{0,40}\b(?:"
                              r"direito|pedir|aposent\w*|receb\w*|entrar)\b|\b(?:so|quando|ate|fizer|completar|precis\w+|tem que)\b.{0,25}"
                              r"\b(?:65|sessenta e cinco)\b")


def linha_idade_do_bpc(fatos: dict[str, Any] | None, novas: list[str] | None) -> str | None:
    try:
        idade = int((fatos or {}).get("beneficiario_idade") or 0)
    except (TypeError, ValueError):
        return None
    if not 50 <= idade <= 62 or not _ESPERAR_A_IDADE.search(_n(" ".join(map(str, novas or [])))):
        return None
    return (f"(sistema) Quem vai receber tem {idade} anos e o lead falou de esperar a idade. Diga com clareza, em 1 frase: o BPC por "
            "idade é a partir dos 65 anos; antes disso, só para quem tem deficiência ou doença de longo prazo que limita. Da "
            "aposentadoria por contribuição, o escritório avalia o histórico. Não peça laudo de uma condição que ele não contou: se "
            "ainda não sabe, pergunte se ele tem alguma doença ou limitação.")


# --- CEP com número a mais ou a menos (Kamilla 1da86e6e): nove números, três vezes, sem ninguém dizer que tinha 9 dígitos.
_PEDE_CEP = re.compile(r"\bcep\b")


def cep_com_tamanho_errado(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """Os dígitos que o lead mandou como CEP quando não são 8 (6, 7 ou 9). "" quando não é o caso."""
    if not _PEDE_CEP.search(_n(" ".join(ultimo_bloco_da_ia(historico)))):
        return ""
    achado = ""
    for texto in novas or []:
        junto = re.sub(r"[\s.,\-]", "", sem_conteudo_de_midia(str(texto or "")))
        for digitos in re.findall(r"(?<!\d)\d{6,}(?!\d)", junto):
            if len(digitos) == 8 or len(digitos) == 11:
                return ""                                  # veio um CEP certo, ou é CPF/telefone
            if len(digitos) in (6, 7, 9) and not re.search(r"(?i)\b(?:rg|identidade)\b", str(texto)):
                achado = achado or digitos
    return achado


def cep_errado_antes(historico: list[dict[str, Any]] | None) -> bool:
    """Ele já tinha mandado um CEP de tamanho errado antes desta mensagem."""
    lista = list(historico or [])
    return any(m.get("autor") == "lead" and cep_com_tamanho_errado(lista[:i], [m.get("texto") or ""]) for i, m in enumerate(lista))


def linha_do_cep(digitos: str, de_novo: bool) -> str:
    if de_novo:
        return (f"(sistema) O lead mandou de novo um CEP que não tem 8 números ({digitos}): ele só tem esse. NÃO peça o CEP outra vez. "
                "Diga que dá para seguir sem ele e peça, numa mensagem só, a rua, o número, o bairro e a cidade.")
    return (f"(sistema) O CEP que o lead mandou ({digitos}) tem {len(digitos)} números, e CEP tem 8. Diga isso a ele, com o número que "
            "chegou, e peça para conferir; ofereça seguir com a rua, o número, o bairro e a cidade se ele não souber.")


# --- Papel do trabalho rural (Meire f1ab230e, Renata 38286696): pedido 4 e 5 vezes, até depois de "perdi a documentação toda".
_PEDE_PAPEL_RURAL = re.compile(r"\bbloco de produtor\b|\bpronaf\b|\bnota de venda\b|\bitr\b|\bccir\b|\bcaf dap\b|"
                               r"\b(?:documento|papel|registro)\w*\b.{0,70}\b(?:rural|roca|terra|fazenda|lavoura|trabalhava la)\b")
_PERDEU_O_PAPEL = re.compile(r"\b(?:perdi|perdeu|perderam|sumi\w*|nunca achei|nao ach\w+|nao sei onde|queim\w+|ficou tud[oa]|jogaram fora)\b")


def linha_papel_rural(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str | None:
    pedidos, bloco_ja_contou, blocos_depois = 0, False, 0
    for m in historico or []:
        if m.get("autor") == "lead" and bloco_ja_contou:
            blocos_depois = 0
        elif m.get("autor") == "lead":
            blocos_depois += 1
        if m.get("autor") in _IA:
            texto = str(m.get("texto") or "")
            if not bloco_ja_contou and "?" in texto and _PEDE_PAPEL_RURAL.search(_n(texto)):
                pedidos, bloco_ja_contou = pedidos + 1, True
        else:
            bloco_ja_contou = False
    falas = [m.get("texto") for m in historico or [] if m.get("autor") == "lead"] + list(novas or [])
    perdeu = any(_PERDEU_O_PAPEL.search(_n(t)) and re.search(r"\b(?:document\w*|papel\w*|papelada|pasta)\b", _n(t)) for t in falas)
    if pedidos < (1 if perdeu else 2) or blocos_depois > 8:     # o assunto já ficou para trás
        return None
    return ("(sistema) Você já perguntou do documento do trabalho rural" + (" e o lead contou que os papéis se perderam" if perdeu else "")
            + ". NÃO pergunte de novo, nem com outros exemplos. Se ele ainda não respondeu com clareza, diga que tudo bem, que depois do "
            "contrato vocês correm atrás dos papéis, e siga para a próxima pergunta do roteiro (ou para a próxima etapa, se era a última).")


# --- Venda sem triagem (Cleyton 819fe096, 9b142419): lead antigo que já estava no Closer, respondeu ao lembrete e ouviu honorários
# e pedido de ficha sem ninguém perguntar do acidente.
MARCA_SEM_TRIAGEM = "_closer_sem_triagem"
_FATOS_DA_TRIAGEM = ("acidente_ano", "sequela", "vinculo_na_data", "tem_advogado_no_caso", "auxilio_doenca", "ja_foi_clt", "profissao")
_PERGUNTA_DA_TRIAGEM = re.compile(r"\b(?:acidente|sequela|limitacao|carteira assinada|registrad[oa]|advogad[oa]|auxilio doenca|profissao)\b")


def chegou_sem_triagem(conversa: list[dict[str, Any]] | None, fatos: dict[str, Any] | None) -> bool:
    """Nenhum fato da qualificação e, na conversa inteira, ninguém perguntou nada dela (a mensagem aprovada não pergunta)."""
    if any((fatos or {}).get(c) not in (None, "") for c in _FATOS_DA_TRIAGEM):
        return False
    for m in conversa or []:
        texto = str(m.get("texto") or "")
        if m.get("autor") == "lead" or texto.startswith("[mensagem aprovada]"):
            continue
        if m.get("autor") not in _IA:
            return False                                  # a equipe já falou com ele: pode ter feito a triagem
        if any(_PERGUNTA_DA_TRIAGEM.search(_n(p)) and not re.search(r"\b(?:entend\w+|funciona|explicar|duvidas?)\b", _n(p))
               for p in re.findall(r"[^?.!\n]*\?", texto)):
            return False
    return True


def linha_sem_triagem(fatos: dict[str, Any] | None) -> str | None:
    fatos = fatos or {}
    vazio = lambda c: fatos.get(c) in (None, "")  # noqa: E731
    falta = [rotulo for rotulo, aberto in (
        ("quando foi o acidente", vazio("acidente_ano")),
        ("se ficou alguma sequela ou limitação", vazio("sequela")),
        ("se trabalhava de carteira assinada na época", vazio("vinculo_na_data") and fatos.get("auxilio_doenca") != "sim"),
        ("se já tem advogado neste pedido", vazio("tem_advogado_no_caso"))) if aberto]
    if not falta:
        return None
    return ("(sistema) Este lead chegou nesta etapa SEM a triagem: ninguém perguntou do caso dele. Responda ao que ele disse e, antes de "
            "falar de honorários, contrato ou ficha, pergunte o que falta, uma coisa por vez: " + "; ".join(falta)
            + ". Se algo do roteiro desqualificar, siga o roteiro.")
