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
                               r"\bposso (?:te |lhe )?(?:explicar|mostrar)\b|\bquer (?:saber|entender) (?:como|melhor|mais)\b|"
                               r"\bquer que (?:eu )?(?:continu\w+|sig\w+|fale) (?:por|com|de) ?(?:ess|est)\w+ (?:parte|ponto|assunto)\b")
# 31/12: a mensagem aprovada oferece sem interrogação ("Se quiser, posso te explicar o que costuma ser necessário..."); o lead
# aceitava e a IA oferecia de novo em vez de explicar.
_OFERTA_SEM_PERGUNTA = re.compile(r"\bse (?:voce )?quiser (?:eu )?posso (?:te |lhe )?(?:explicar|mostrar)\b")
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
    ofertas = [f for f in re.split(r"(?<=[.!?])\s+|\n+", bloco[-1]) if _OFERTA_SEM_PERGUNTA.search(_n(f))] if bloco else []
    if not bloco or "?" not in bloco[-1] and not ofertas:
        return None
    # "Eu recebi quando saí" + "quero": o aceite é uma mensagem só, junto de outra resposta (31/12).
    if not _ACEITOU.match(fala_do_lead) and not (triagem and _ACEITOU_COM_MAIS.match(fala_do_lead)) and not (
            any(_ACEITOU.match(_n(t)) for t in novas or []) and not re.search(r"\b(?:nao|depois|amanha|ocupad\w*)\b", fala_do_lead)):
        return None
    fala = " ".join(bloco[-1].split())
    perguntas = ofertas[-1:] if ofertas and not fala.rstrip(" 🙂😊💛").endswith("?") else re.findall(r"[^?.!\n]*\?", fala)
    if not perguntas or not (_OFERTA_SEM_PERGUNTA.search(_n(perguntas[-1])) or _OFERECE_EXPLICAR.search(_n(perguntas[-1])) or _OFERTA_DO_LEMBRETE.search(_n(perguntas[-1]))):
        return None
    # "Quer que eu explique?" sozinho: o assunto está na frase de antes.
    assunto = perguntas[-1] if len(_n(perguntas[-1]).split()) > 6 else fala[-260:]
    if (_CONVITE_DE_OUTRA_ETAPA if triagem else _CONVITE_DO_ROTEIRO).search(_n(assunto)):
        return None
    return (f"(sistema) Você ofereceu explicar (\"{assunto.strip()}\") e o lead aceitou. Explique AGORA, em 1 ou 2 frases, com o "
            "que o roteiro, a BASE e os DADOS DO ESCRITÓRIO dizem disso; não diga que será explicado depois nem troque de "
            "assunto. Só depois faça a próxima pergunta."
            + (" Preço e honorários continuam para a etapa certa." if triagem else ""))


# --- 31/12: o lembrete ofereceu que a equipe falasse com o lead ("Você prefere esse contato?"); ele disse sim e a IA pediu o CPF.
_OFERECEU_A_EQUIPE = re.compile(r"\b(?:equipe|advogad[oa]|alguem do escritorio)\b(?: \w+){0,3}? (?:fal\w+|convers\w+|lig\w+|cham\w+|entr\w+ em contato|explic\w+)\b|"
                                r"\bfalar com (?:a |alguem da )(?:nossa )?equipe\b")
_PERGUNTA_SE_QUER = re.compile(r"\b(?:prefere|quer|gostaria|deseja|pode ser|posso pedir)\b")
LINHA_CHAMAR_A_EQUIPE = (
    "(sistema) Você ofereceu que a equipe fale com o lead e ele aceitou. Cumpra: diga em 1 frase que vai chamar a equipe para falar com ele "
    "por aqui e marque notificacao \"analise_humana\", se houver essa opção. Não peça dado nem volte ao roteiro nesta resposta.")


def linha_equipe_aceita(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str | None:
    bloco = ultimo_bloco_da_ia(historico)
    perguntas = re.findall(r"[^?.!\n]*\?", bloco[-1]) if bloco else []
    if not perguntas or not _ACEITOU.match(_n(" ".join(map(str, novas or [])))) or re.search(r"\bvideo\w*", _n(bloco[-1])):
        return None
    pergunta = _n(perguntas[-1])
    contato = re.search(r"\b(?:ess[ea]|est[ea]) (?:contato|conversa)\b", pergunta) and _OFERECEU_A_EQUIPE.search(_n(bloco[-1]))
    return LINHA_CHAMAR_A_EQUIPE if _PERGUNTA_SE_QUER.search(pergunta) and (contato or _OFERECEU_A_EQUIPE.search(pergunta)) else None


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


def linha_idade_do_bpc(fatos: dict[str, Any] | None, novas: list[str] | None, regra: Any = None) -> str | None:
    """`regra`: a de BPC do escritório (triagem_bpc.Triagem), quando ele tem uma própria."""
    try:
        idade = int((fatos or {}).get("beneficiario_idade") or 0)
    except (TypeError, ValueError):
        return None
    regra = regra if regra and regra.idade_propria else None
    if not 50 <= idade <= (regra.idade_idoso - 1 if regra else 62) \
            or not _ESPERAR_A_IDADE.search(_n(" ".join(map(str, novas or [])))):
        return None
    if regra:
        return regra.linha_da_idade(idade)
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


# ============================================================ auditoria de 24/12 (393 leads lidos): causas novas
# --- Contrato que não existe (Sousa & Costa c91bd5f0, Frederico Martins b42416f7): a equipe disse "irei fazer o seu contrato e
# encaminhar para sua assinatura" e a IA repetiu quatro vezes que já tinha sido enviado; no outro, a geração falhou e ela disse "em
# finalização" a noite inteira.
_EQUIPE_VAI_FAZER = re.compile(
    r"\b(?:vou|irei|vamos|iremos|estou|estamos|to|tamos) (?!precis)(?:\w+ ){0,3}?(?:fazer|fazendo|preparar|preparando|confeccionar|confeccionando|"
    r"elaborar|elaborando|gerar|gerando|montar|montando|enviar|encaminhar|mandar)\b(?: \w+){0,4}? (?:contrato|procuracao|documentacao)\b(?! (?:novamente|de novo|outra vez))")
_IA_DISSE_QUE_EXISTE = re.compile(
    r"\bcontrato (?:ja )?(?:foi|esta|segue) (?:\w+ )?(?:enviad\w*|em finalizacao|sendo finalizad\w*|disponivel|pronto)\b|"
    r"\b(?:reenvi\w+|novo envio) (?:\w+ ){0,2}?contrato\b|\b(?:documento|contrato) segue em finalizacao\b")
_CADE_O_CONTRATO = re.compile(
    r"\bnao (?:chegou|recebi|veio|apareceu)\b.{0,40}\b(?:contrato|e ?mail|link)\b|\b(?:contrato|link)\b.{0,30}\bnao (?:chegou|recebi|veio)\b|"
    r"\b(?:cade|manda|mande|envia|envie|aguardando|esperando) (?:me |o |meu |esse ){0,2}contrato\b")


def equipe_vai_fazer_o_contrato(texto: Any) -> bool:
    """A equipe PROMETEU preparar ou mandar o contrato; ainda não mandou (com link no texto, mandou)."""
    return "http" not in str(texto or "") and bool(_EQUIPE_VAI_FAZER.search(_n(texto)))


def linha_contrato_que_nao_existe(historico: list[dict[str, Any]] | None, novas: list[str] | None, situacao: Any) -> str | None:
    """situacao = a linha "contrato" dos fatos do sistema."""
    if not re.match(r"(?:ainda )?nao (?:foi )?gerado", _n(situacao)):
        return None
    if any(m.get("autor") == "atendente" and re.search(r"(?i)https?://\S*(?:sign|assin|contrat)", str(m.get("texto") or ""))
           for m in historico or []):
        return None                                       # a equipe já mandou o link dela
    promessa = next((str(m.get("texto")) for m in reversed(historico or [])
                     if m.get("autor") == "atendente" and equipe_vai_fazer_o_contrato(m.get("texto"))), "")
    disse = any(m.get("autor") in _IA and _IA_DISSE_QUE_EXISTE.search(_n(m.get("texto"))) for m in (historico or [])[-20:])
    if not (promessa or disse or _CADE_O_CONTRATO.search(_n(" ".join(map(str, novas or []))))):
        return None
    base = ("(sistema) AINDA NÃO EXISTE contrato deste lead no sistema. Nunca diga que ele foi enviado, que está em finalização, que vai "
            "ser reenviado, nem mande procurar no e-mail ou no spam.")
    if promessa:
        return (base + f" A equipe disse que ela mesma prepara: \"{' '.join(promessa.split())[:200]}\". Diga isso ao lead com calma. Se ele "
                "está cobrando ou já esperou, diga que vai avisar a equipe agora e marque notificacao \"analise_humana\", se houver essa "
                "opção. Não peça de novo os dados que ele já mandou.")
    return (base + (" Você disse o contrário antes: corrija em 1 frase, com um pedido de desculpa." if disse else "")
            + " Siga a coleta: peça só o que ainda falta ou mostre o resumo para ele confirmar; o contrato sai depois disso.")


# --- O que a equipe combinou (Sousa & Costa c91bd5f0, b95f42bb): ela fechou em 4 salários e respondeu "Consigo sim" sobre a
# prioridade; a IA voltou com 5 parcelas do card e com "não posso prometer".
_CONDICAO = re.compile(
    r"\b(?:fixamos|fecho (?:em|por)|fechamos (?:em|por)|fazemos por|faco por|consigo (?:fazer|fechar|deixar|baixar)|conseguimos (?:fazer|fechar|deixar|"
    r"baixar)|desconto|abatemos|isent\w+|reduz\w+)\b.{0,60}"
    r"\b(?:\d+|um|uma|dois|duas|tres|quatro|cinco|seis)(?: ?%| por cento| salarios?| parcelas?| vezes| x| reais)")
_SIM_DA_EQUIPE = re.compile(r"^(?:sim |claro |com certeza )?(?:consigo|conseguimos|fazemos|damos)(?: (?:sim|claro|com certeza))*$")


def linha_combinado_da_equipe(historico: list[dict[str, Any]] | None) -> str | None:
    lista, ditos = list(historico or []), []
    for i, m in enumerate(lista):
        if m.get("autor") != "atendente":
            continue
        texto, limpo = " ".join(str(m.get("texto") or "").split()), _n(m.get("texto"))
        if _CONDICAO.search(limpo):
            ditos.append(f"\"{texto[-260:]}\"")
        elif _SIM_DA_EQUIPE.match(limpo) and i and lista[i - 1].get("autor") == "lead":
            pedido = " ".join(str(lista[i - 1].get("texto") or "").split())[:200]
            ditos.append(f"ao pedido \"{pedido}\" ela respondeu \"{texto}\"")
    if not ditos:
        return None
    return ("(sistema) A EQUIPE do escritório já combinou com este lead: " + "; ".join(ditos[-3:]) + ". Isso vale mais que o card de "
            "HONORÁRIOS e que o roteiro: não diga outro preço, não negue e não corrija o que ela disse. Se ele perguntar algo que ela "
            "não respondeu, diga que confirma com a equipe.")


# --- Data respondida só com "sim" (Período de Graça, dc4d3100): "Se sim, quando saiu desse emprego?" / "sim" e a IA seguiu sem a data.
# Só a pergunta que PEDE a data ("Se sim, quando saiu?"); "você estava registrado quando o acidente aconteceu?" pede sim ou não.
_PEDE_DATA = re.compile(r"^(?:e |entao |mais ou menos )?(?:quando (?:foi|voce|ele|ela|saiu|parou|aconteceu|comecou|terminou)|em que (?:mes|ano)|"
                        r"qual (?:foi )?(?:o )?(?:mes|ano)|que (?:mes|ano))\b")
_SO_SIM = re.compile(r"^(?:sim+|s|ss|isso|ja|ok|certo|foi|trabalhei|sim (?:ja|trabalhei|sim|isso))$")


def linha_sim_sem_data(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str | None:
    bloco = ultimo_bloco_da_ia(historico)
    pergunta = next((p.strip() for t in reversed(bloco) for p in reversed(re.findall(r"[^?.!\n]*\?", t)) if p.strip()), "")
    pedida = re.sub(r",? *(?:mais ou menos|aproximadamente|pode ser aproximado) *(?=\?)", "", pergunta)
    if not _PEDE_DATA.search(_n(re.split(r"[,:;]", pedida)[-1])) or not _SO_SIM.match(_n(" ".join(map(str, novas or [])))):
        return None
    return (f"(sistema) Você perguntou uma data (\"{pergunta[:160]}\") e ele só disse que sim. A data continua faltando e decide o caso: "
            "peça só ela agora, com outras palavras, e aceite o ano aproximado. Não siga para outra pergunta nem mude de etapa sem ela.")


# --- Renda dita por semana (BPC, 62dcad36): 3 diárias de R$ 150 por semana entraram na conta como R$ 450 no mês.
_POR_SEMANA = re.compile(r"\b(?:por|na|a cada|toda) semana\b|\bsemana(?:l|is|lmente)\b|\bdiarias?\b|\bpor dia\b|\bquinzena\w*\b")
_TEM_VALOR = re.compile(r"\b\d{2,}\b|\b(?:cem|cento|duzentos|trezentos|quatrocentos|quinhentos)\b")
_PERGUNTOU_RENDA = re.compile(r"\b(?:renda|ganha\w*|recebe\w*|salario|entra|tira|trabalha\w*)\b")


def linha_renda_por_semana(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str | None:
    fala = _n(" ".join(map(str, novas or [])))
    if not _POR_SEMANA.search(fala) or not _TEM_VALOR.search(fala) or re.search(r"\bmes\b|\bmensa\w+", fala) \
            or not _PERGUNTOU_RENDA.search(_n(" ".join(ultimo_bloco_da_ia(historico)))):
        return None
    return ("(sistema) O valor que o lead disse é por semana ou por diária, NÃO por mês. Antes de usar na renda, pergunte quanto isso dá "
            "por mês, somando tudo (um mês tem pouco mais de 4 semanas). Nunca trate o valor da semana como o do mês.")


# --- OAB ou advogado responsável fora do cadastro (Viana a50bb16d): "esse detalhe o escritório explica" e o lead parou.
_PEDE_OAB = re.compile(r"\boab\b|\baob\b|\b(?:registro|inscricao|numero|carteira) (?:na|da|de) ordem\b|\b(?:qual|quem|nome d[oe])\b.{0,20}\badvogad[oa]s? (?:\w+ )?responsave(?:l|is)\b|"
                       r"\b(?:nome|quem e) (?:d[oa] |[oa] )?(?:seu |sua )?advogad[oa]\b")


def linha_oab_sem_cadastro(novas: list[str] | None, dados_do_escritorio: Any) -> str | None:
    fala = _n(" ".join(map(str, novas or [])))
    if len(fala.split()) > 45 or not _PEDE_OAB.search(fala) or re.search(r"\boab\b[^\d\n]{0,20}\d", normalizar(str(dados_do_escritorio or ""))):
        return None
    return ("(sistema) O lead quer o nome ou a OAB do advogado responsável, e a OAB não está nos DADOS DO ESCRITÓRIO. Não invente, não "
            "diga que isso se vê depois e não siga pedindo dados: diga que é um direito dele, que vai pedir para a equipe passar essa "
            "informação por aqui, e marque notificacao \"analise_humana\", se houver essa opção.")


# --- Já recebe o BPC, no Auxílio-Acidente (Kamilla 247fb69f). Dono: BPC com Auxílio-Acidente desqualifica.
_PERGUNTOU_DO_BPC = re.compile(r"\b(?:bpc|loas)\b.{0,60}\b(?:e seu|seu mesmo|voce recebe|recebe (?:hoje|atualmente))\b|"
                               r"\bvoce (?:ja )?recebe\b.{0,30}\b(?:bpc|loas)\b")
_RECEBO_BPC = re.compile(r"\b(?:eu |ja |hoje )*(?:eu recebendo|eu ja ter|eu ja receber|recebo|sou beneficiari[oa] d[oe]|estou recebendo|to recebendo)(?: \w+){0,2} (?:bpc|loas)\b")
# 31/12: "final do ano passado consegui o loas" e "prestação continuada" depois da apresentação passaram batido.
_CONSEGUI_BPC = re.compile(r"\b(?:consegui|ganhei|saiu o meu|aprovaram (?:o )?meu)(?: \w+){0,2} (?:bpc|loas|beneficio de prestacao continuada)\b")
_NAO_RECEBO = re.compile(r"\b(?:nao|nunca|nem|se eu|ainda nao|pra eu|para eu|quando)\b(?: \w+){0,3} $")
_SIM_DO_BPC = re.compile(r"^(?:sim+|s|ss|isso|recebo|e meu|e minha|sim (?:sim|recebo|e meu|eu recebo|isso))$")


def recebe_bpc_proprio(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """O trecho em que o lead diz que ele mesmo recebe o BPC; "" se não disse."""
    for texto in novas or []:
        fala = _n(texto)
        achado = _RECEBO_BPC.search(fala) or _CONSEGUI_BPC.search(fala)
        if achado and "?" not in str(texto) and not _NAO_RECEBO.search(fala[:achado.start()]) \
                and not re.search(r"\bbpc\b.{0,12}\b(?:d[oa] (?:meu|minha)|pel[oa])\b|\bloas\b.{0,12}\b(?:d[oa] (?:meu|minha)|pel[oa])\b", fala):
            return str(texto).strip()[:200]
    perguntas = [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]
    if perguntas and _PERGUNTOU_DO_BPC.search(perguntas[-1]) and not re.search(r"\bou\b", perguntas[-1]) \
            and _SIM_DO_BPC.match(_n(" ".join(map(str, novas or [])))):
        return " ".join(map(str, novas or [])).strip()[:200]
    return ""


# --- Número romano da rua trocado (Viana de2641ff): "João XXIII" virou "João XXI" no contrato.
_ROMANO = re.compile(r"\b(?=[ivxlc]{2,}\b)x{0,3}(?:ix|iv|v?i{0,3})\b", re.IGNORECASE)


def endereco_como_ele_escreveu(endereco: Any, falas: list[Any] | None) -> str:
    """O endereço com o número romano que o lead escreveu, ou "" se não há o que corrigir. Só com UM romano de cada lado."""
    valor = str(endereco or "")
    meu = [r for r in _ROMANO.findall(valor) if r]
    dele = {r.upper() for t in falas or [] for r in _ROMANO.findall(str(t or "")) if r}
    if len(meu) != 1 or len(dele) != 1 or meu[0].upper() in dele:
        return ""
    antes = _n(valor[:re.search(rf"\b{meu[0]}\b", valor).start()]).split()
    certo = dele.pop()
    # A palavra antes do número tem de ser a mesma ("João XXIII" e "João XXI"): romano de outra coisa não entra.
    if not antes or not any(re.search(rf"\b{re.escape(antes[-1])} {certo.lower()}\b", _n(t)) for t in falas or []):
        return ""
    return re.sub(rf"\b{meu[0]}\b", certo, valor, count=1)


LINHA_MOTIVO_DA_COBERTURA = (
    "(sistema) Se encerrar por causa das datas, o motivo a dizer é só este: na data do acidente ele não estava coberto pelo INSS, porque "
    "já fazia tempo que tinha saído do último emprego. Nunca diga que o motivo é ter menos de 10 anos de carteira.")
# 31/12: quem pagava o MEI em dia ouvia que "não estava coberto porque já fazia tempo que saiu do emprego" e respondia "mas eu pago".
LINHA_MOTIVO_POR_CONTA = (
    "(sistema) Se encerrar, o motivo a dizer é só este: na data do acidente ele trabalhava por conta própria, e o auxílio-acidente não é pago a quem "
    "contribui por conta própria, mesmo com o pagamento em dia. NÃO diga que ele não estava coberto pelo INSS nem que o motivo é o tempo desde o último "
    "emprego.")


def linha_do_motivo(fatos: dict[str, Any] | None) -> str:
    return LINHA_MOTIVO_POR_CONTA if str((fatos or {}).get("vinculo_na_data") or "") == "mei_autonomo_ci" else LINHA_MOTIVO_DA_COBERTURA


# ============================================================ auditoria de 23 a 25/12 (822 leads lidos): causas novas
# --- Recusa e despedida que não encerravam (24 e 25/12): "No momento não tenho interesse" + um vídeo religioso e a triagem voltou;
# "Não quero" a "posso te explicar?" e o áudio dos honorários saiu; "vamos pegar outro advogado mais próximo".
_RECUSA_CLARA = re.compile(
    r"\bnao quero mais (?:assunto|conversa|saber|nada)\b|\bnao tenho (?:mais )?interesse\b|\bnao ativ(?:e|em|a) mais\b|"
    r"^(?:desculp\w* |nao )*(?:eu )?nao quero nada\b|\bgolpe\b.{0,20}\bdeixa quiet[oa]\b|^(?:so |por favor |entao )*(?:me|mi) deix[ae](?: em paz)?$|\b(?:vou|vamos) (?:pegar|arrumar|contratar) (?:um |uma )?outr[oa] advogad\w*|"
    r"^(?:entao |ta |ok )*(?:deixa quiet[oa]|esquece|deixa (?:pra|para) la)(?: (?:obrigad[oa]|isso|ta|ok))*$|\bdeixa eu sumir\b|\bfoi (?:bom|um prazer) (?:te|ti) conhecer\b")
_NAO_SECO = re.compile(r"^(?:nao )*(?:eu )?nao quero(?: (?:nao|obrigad[oa]))*$")
_CONVITE_PARA_SEGUIR = re.compile(r"\bposso (?:te |lhe )?(?:explicar|mostrar|comecar|seguir|iniciar)\b|\bpodemos (?:iniciar|comecar|seguir|continuar)\b|"
                                  r"\bquer (?:seguir|continuar|que (?:eu |a gente )?(?:sig|segu|continu))")
# 26/12 (Viana 7a32131d): "Quer que a gente continue com seu caso: sim ou não?" + "Não" e a IA fez outra pergunta.
_QUER_CONTINUAR = re.compile(r"\b(?:quer|deseja|gostaria de|prefere|vamos|podemos)(?: que (?:a gente|eu))? (?:continu\w+|segu\w+|sig[ao]|prossegu\w+)\b")
_NAO_SOZINHO = re.compile(r"^(?:nao|n|nao nao|nao obrigad[oa]|nao quero(?: (?:mais|nao|obrigad[oa]))*)$")
# 25/12 (Sousa 36667d04): "Eu não te conheço" duas vezes, a IA insistiu e a pessoa xingou.
_NAO_TE_CONHECO = re.compile(r"^(?:mas |oi |eu |ja falei |ja disse |que )*nao (?:te|ti|lhe|conheco) (?:conheco|voce|vc|voces|vcs)\b(?: \w+){0,8}$")
_CORTESIA = re.compile(r"^(?:ok|okay|ta|bom|bem|certo|sim|beleza|blz|obrigad[oa]|obg|obgd|valeu|amem|feliz|natal|ano|novo|para|pra|voce|voces|vcs|"
                       r"tambem|igualmente|deus|abencoe|te|bom|boa|dia|tarde|noite|de|nada|com|fica|fique| )*$")


_MIDIA_SEM_ASSUNTO = re.compile(r"^\W*(?:o )?lead enviou uma? (?:video|figurinha|imagem|gif)\b(?!.*\b(?:laudo|documento|exame|atestado|identidade|cnh|cpf|rg|"
                                r"carteira|receita|raio|contrato|comprovante)\b)")


def _so_foi_educado(texto: Any) -> bool:
    return bool(_CORTESIA.match(_n(texto)) or _MIDIA_SEM_ASSUNTO.search(" ".join(normalizar(str(texto or "")).split())))


def recusou_seguir(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """O trecho em que o lead recusou agora, ou recusou antes e desde então só foi educado ou mandou mídia. "" se não."""
    def recusa(texto: Any) -> bool:
        fala = _n(texto)
        return len(fala.split()) <= 25 and bool(_RECUSA_CLARA.search(fala)) and "?" not in str(texto)

    for texto in novas or []:
        # "Deixa quieto / Tenho 61 anos": ele seguiu respondendo.
        if recusa(texto) and not ("deixa quiet" in _n(texto) and any(re.search(r"\d", _n(t)) for t in novas or [])):
            return str(texto).strip()[:160]
    if perguntas := [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]:
        if _CONVITE_PARA_SEGUIR.search(perguntas[-1]) and any(_NAO_SECO.match(_n(t)) for t in novas or []):
            return " ".join(map(str, novas or [])).strip()[:160]
        if _QUER_CONTINUAR.search(perguntas[-1]) and not re.search(r"\bou (?!nao\b)", perguntas[-1]) \
                and (falas := [_n(t) for t in novas or [] if _n(t)]) and all(_NAO_SOZINHO.match(f) for f in falas):
            return " ".join(map(str, novas or [])).strip()[:160]
    if (de_novo := next((t for t in novas or [] if _NAO_TE_CONHECO.match(_n(t))), "")) and any(
            m.get("autor") == "lead" and _NAO_TE_CONHECO.match(_n(m.get("texto"))) for m in historico or []):
        return str(de_novo).strip()[:160]
    if not all(_so_foi_educado(t) for t in novas or []):
        return ""
    for m in reversed(historico or []):
        if m.get("autor") == "atendente":
            return ""
        if m.get("autor") != "lead":
            continue
        if recusa(m.get("texto")):
            return str(m.get("texto")).strip()[:160]
        if not _so_foi_educado(m.get("texto")):
            return ""
    return ""


def linha_recusa(trecho: str) -> str | None:
    return (f"(sistema) O lead disse que não quer seguir (\"{' '.join(trecho.split())}\"). Respeite: despeça-se em 1 frase curta e gentil, "
            "SEM pergunta, sem áudio, sem falar de valor nem de contrato, sem voltar ao roteiro, e deixe transferir_para vazio.") if trecho else None


# --- "Não lembro" repetido (Alves 719faaab): a mesma data foi pedida mais três vezes a quem disse três vezes que não lembrava.
_PEDE_A_SAIDA = re.compile(r"\bultim[ao] (?:vez|emprego)\b.{0,60}\bcarteira\b|\b(?:quando|que mes|que ano|mes e (?:o )?ano|menos de um ano)\b.{0,60}"
                           r"\b(?:saiu|saida|emprego)\b|\bsaiu do emprego\b")
_NAO_LEMBRA = re.compile(r"^(?:(?:eu|ja|disse|falei|que|olha|mas|moca|doutora?) )*nao (?:me )?(?:lembro|sei|recordo|estou lembrad[oa]|to lembrad[oa])\b")
# 26/12: o "não lembro" no meio da frase ou num áudio longo não
# contava, e a mesma data era pedida de novo.
_NAO_LEMBRA_NO_MEIO = re.compile(r"\bnao (?:me )?(?:lembro|recordo)\b|\bnao sei (?:(?:te |lhe )?(?:dizer|informar|falar)|(?:o |a |qual |que |em que )?"
                                 r"(?:mes|ano|data)|quando|certo|ao certo|mesmo)\b|\bvou (?:descobrir|procurar saber)\b")
_DISSE_QUANDO = re.compile(r"\b(?:19|20)\d\d\b|\bano passado\b|\b(?:faz|fazia|ha|tem|tinha) (?:uns |umas )?\w+ (?:mes|meses|anos?|semanas?)\b")


def _nao_lembrou(texto: Any) -> bool:
    fala = _n(texto)
    if _NAO_LEMBRA.search(fala) and len(fala.split()) <= 12:
        return True
    return len(fala.split()) <= 90 and bool(_NAO_LEMBRA_NO_MEIO.search(fala)) and not _DISSE_QUANDO.search(fala)


def nao_lembra_da_saida(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> bool:
    """Duas vezes a data da saída do emprego foi pedida e duas vezes o lead disse que não lembra."""
    return vezes_sem_lembrar_da_saida(historico, novas) >= 2


def vezes_sem_lembrar_da_saida(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> int:
    vezes, pediu = 0, False
    conversa = [*(historico or []), *({"autor": "lead", "texto": t} for t in novas or [])]
    for m in conversa:
        if m.get("autor") != "lead":
            perguntas = [_n(p) for p in re.findall(r"[^?.!\n]*\?", str(m.get("texto") or ""))]
            if perguntas:
                pediu = bool(_PEDE_A_SAIDA.search(_n(m.get("texto"))))
        elif pediu and _nao_lembrou(m.get("texto")):
            vezes, pediu = vezes + 1, False
    return vezes


# --- Papel que o lead não tem: ele disse que não tem o documento e a casa pediu papel mais quatro vezes, três em lembrete.
_PEDE_PAPEL = re.compile(r"\b(?:tem|possui|teria|ha|existe|guard\w+|conseg\w+)\b.{0,60}\b(?:documentos?|papel|papeis|registros?|comprovantes?|declaracao|"
                         r"bloco de produtor|notas? de venda|certidao|laudos?|atestados?|exames?|relatorio)\b")
_NAO_TENHO = re.compile(r"^(?:(?:eu|infelizmente|entao|olha|moca|acho que|ainda|no momento|mais|mas) )*(?:nao(?: (?:eu )?(?:tenho|possuo|tem|guardei|achei|encontrei|"
                        r"consegui)\b.{0,60})?|tenho nao|tem nao|possuo nao|nenhum\w*|nada|perdi\b.{0,40}|joguei\b.{0,40}|n)$")


def pede_papel(texto: Any) -> bool:
    return any(_PEDE_PAPEL.search(_n(p)) for p in re.findall(r"[^?.!\n]*\?", str(texto or "")))


def disse_que_nao_tem_papel(historico: list[dict[str, Any]] | None) -> bool:
    """A casa perguntou de um documento e a resposta foi que não tem; se depois ele mandou ou achou algum, não vale mais."""
    pediu = nao_tem = False
    for m in historico or []:
        texto = str(m.get("texto") or "")
        if m.get("autor") != "lead":
            if "?" in texto:
                pediu = pede_papel(texto)
            continue
        fala = _n(texto)
        if pediu and _NAO_TENHO.match(fala):
            nao_tem = True
        elif "lead enviou" in normalizar(texto) and "figurinha" not in texto or re.search(r"\b(?:tenho|achei|encontrei|vou (?:pegar|procurar|ver)) (?:\w+ ){0,3}"
                                                                                        r"(?:documento|laudo|papel|papeis|exame|atestado|comprovante)", fala):
            nao_tem = False
        pediu = False
    return nao_tem


# --- Emprego contado depois do resumo do contrato (25/12): razão social, posto e escala não são correção, e cada uma
# trazia o resumo inteiro de volta. Cinco resumos e nenhum contrato.
_FALA_DO_EMPREGO = re.compile(r"\b(?:empresa|firma|razao social|escala|turno|posto|trabalho (?:atualmente |hoje |agora )?(?:n[oa]|em|para|pra)|banco|patrao|registrad[oa])\b")
_DADO_DO_CONTRATO = re.compile(r"\b(?:nome|cpf|rg|cep|rua|avenida|numero|bairro|cidade|endereco|complemento|casad[oa]|solteir[oa]|divorciad[oa]|viuv[oa]|"
                               r"estado civil|e ?mail|errad\w*|corrig\w*|mud(?:a|e|ar|ei) (?:o|a|meu|minha)|troc\w*|falta\w*|profissao|nao)\b|\d{5}")


_DIZ_O_QUE_FAZ = re.compile(r"\b(?:sou|como|faco|trabalho (?:de|com))\b((?: \w+){1,3})")


def so_conta_do_emprego(novas: list[str] | None, resumo: str = "") -> bool:
    """Empresa, local ou escala. Profissão diferente da que está no resumo é correção de verdade ("hoje sou manutenção")."""
    falas = [f for f in (_n(t) for t in novas or []) if f]
    if any("lead enviou" in normalizar(str(t)) for t in novas or []) or any(
            not set(a.split()) & (set(_n(resumo).split()) - {"de", "da", "do", "o", "a", "e"}) for f in falas for a in _DIZ_O_QUE_FAZ.findall(f)):
        return False
    return bool(falas) and any(_FALA_DO_EMPREGO.search(f) for f in falas) and not any(
        "?" in str(t) or _DADO_DO_CONTRATO.search(_n(t)) or "@" in str(t) for t in novas or [])


LINHA_SO_O_EMPREGO = ("(sistema) O lead só contou mais sobre o emprego (empresa, local, escala): isso não muda nenhum dado do contrato. NÃO mande o "
                      "resumo de novo e não troque a profissão: agradeça em poucas palavras e pergunte só \"Posso gerar o seu contrato?\".")


# --- Contrato que deu erro e ficou com a equipe (23 e 24/12): a IA seguia dizendo "o documento segue em
# finalização" e "recebeu as orientações para assinar?".
CONTRATO_COM_A_EQUIPE = "NÃO FOI GERADO (erro no sistema): a equipe foi avisada e vai cuidar do contrato."
LINHA_CONTRATO_COM_A_EQUIPE = (
    "(sistema) O contrato deste lead NÃO foi gerado: deu erro no sistema e a equipe já foi avisada. Não diga que está em finalização, pronto ou enviado, "
    "não prometa link nem prazo, não fale de assinatura e não peça os dados de novo. Responda em 1 frase ao que ele escreveu; se ele "
    "perguntar do contrato, diga que a equipe está cuidando disso e fala com ele por aqui. Sem pergunta no fim e com ferramenta vazia.")
_PROMETE_O_CONTRATO = re.compile(
    r"\b(?:contrato|documento|documentacao|link)\b.{0,50}\b(?:finaliz\w+|pront[oa]|enviad[oa]|a caminho|em breve|em instantes|sendo (?:gerad|preparad)[oa]|gerando|preparando)\b|"
    r"\b(?:finaliz\w+|gerando|preparando|envi(?:o|ar|aremos|amos)|mand(?:o|ar|aremos))\b.{0,30}\b(?:contrato|documento|link)\b|\bassin(?:ar|atura|ou|e)\b")


def promete_o_contrato(textos: list[str]) -> bool:
    return any(_PROMETE_O_CONTRATO.search(_n(t)) for t in textos)


# --- Advogado que cuida da aposentadoria (Renata 988466af): contrato assinado "era para o auxílio ou para a aposentadoria?" / "Aposentadoria".
_CONTRATO_DE_QUE = re.compile(r"\b(?:contrato|procuracao|advogad[oa]|processo)\b.{0,120}\baposentadoria\b")
_PARA_APOSENTAR = re.compile(r"^(?:(?:sim|isso|e|era|foi|eu|pra|para|da|de|a|o|minha|ela|ele|me|so) )*(?:aposentadoria|aposentar\w*)(?: (?:sim|mesmo|por idade|so))*$")


# 28/12: quem já tinha advogado cuidando da aposentadoria seguiu para o Closer.
_ADVOGADO_DE_APOSENTAR = re.compile(r"\badvogad\w* (?:de|da|do|pra|para)(?: a| o| minha| meu)? ?(?:aposentadoria|aposentar)\b")
_SEM_ADVOGADO_DE_APOSENTAR = re.compile(r"\b(?:nao|nunca|nem) (?:tenho|tive|tem|to com|estou com|preciso|quero)\b(?: \w+){0,3} advogad|"
                                        r"\b(?:preciso|quero|queria|gostaria|procur\w+|busc\w+)\b(?: \w+){0,4} advogad")


def advogado_da_aposentadoria(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    for t in novas or []:
        fala = _n(t)
        if "?" not in re.sub(r"(?i)\b(?:né|ne|tá|ta|entendeu|sabe)\s*\?", " ", str(t)) and _ADVOGADO_DE_APOSENTAR.search(fala) and not _SEM_ADVOGADO_DE_APOSENTAR.search(fala) \
                and not re.search(rf"\b{_PARENTE}\b", fala):
            return str(t).strip()[:200]
    perguntas = [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]
    if not perguntas or not _CONTRATO_DE_QUE.search(perguntas[-1]):
        return ""
    return next((str(t).strip()[:200] for t in novas or [] if _PARA_APOSENTAR.match(_n(t))), "")


# --- Pedido de outra pessoa que não é acidente (Gasparotto babc06ae): "o INSS recusou, queria ver se encosta minha esposa".
_PARENTE = r"(?:minha|meu) (?:esposa|mulher|marido|esposo|mae|pai|filh[oa]|irma|irmao|sogr[oa])"
_CASO_DE_OUTRO = re.compile(rf"\b{_PARENTE}\b.{{0,400}}\binss (?:recusou|negou|nao (?:quis|aceitou|liberou))\b|\b{_PARENTE}\b.{{0,400}}\bencostar (?:ela|ele)\b|"
                            rf"\bprocessos?\b.{{0,30}}\bd[ao] {_PARENTE}\b")


def caso_de_outra_pessoa(novas: list[str] | None) -> bool:
    """Só no Auxílio-Acidente: fala do benefício negado de um parente, sem acidente nenhum na história."""
    fala = _n(" ".join(map(str, novas or [])))
    sem_negativa = re.sub(r"\bnao (?:e|foi|teve|tem|sofreu) (?:de |um |nenhum )?acidente(?: de trabalho)?\b", " ", fala)
    return bool(_CASO_DE_OUTRO.search(fala)) and not re.search(r"\bacident\w*|\bca(?:iu|ir)\b|\bbat(?:eu|ida)\b|\bquebr\w*|\bfratur\w*|\bmachuc\w*|"
        r"\btune\w*|\bcarpo\b|\btendinite\b|\bbursite\b|\besforco\b|\bhernia\w*|\bcoluna\b", sem_negativa)


# --- "Tenho" aos gastos com o tratamento (Elson 22ec7536): foi dispensado por renda sem ninguém perguntar quanto gasta.
_PERGUNTOU_DOS_GASTOS = re.compile(r"\b(?:tem|tem algum|ha|existe\w*)\b.{0,30}\b(?:gastos?|despesas?|custos?)\b")
_SIM_TENHO = re.compile(r"^(?:(?:sim|ss?|tenho|temos|tem|muito|muitos|bastante|claro|e) ?)+$")


def gasto_sem_valor(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> bool:
    """O lead disse que tem gasto com o tratamento e nem ele falou o valor nem a casa perguntou depois disso."""
    conversa = [*(historico or []), *({"autor": "lead", "texto": t} for t in novas or [])]
    aberto, pediu = False, False
    for m in conversa:
        texto = str(m.get("texto") or "")
        if m.get("autor") != "lead":
            if perguntas := [_n(p) for p in re.findall(r"[^?.!\n]*\?", texto)]:
                if aberto and re.search(r"\bquanto\b.{0,60}\b(?:gast\w*|despesa\w*|custa\w*|por mes)\b|\bvalor\b.{0,30}\bgast\w*", perguntas[-1]):
                    aberto = False
                pediu = bool(_PERGUNTOU_DOS_GASTOS.search(perguntas[-1]))
        elif pediu:
            aberto, pediu = bool(_SIM_TENHO.match(_n(texto))), False
    return aberto


LINHA_GASTO_SEM_VALOR = (
    "(sistema) O lead disse que tem gastos com o tratamento e ainda não falou o valor. Esse valor muda a conta da renda: pergunte só "
    "quanto gastam por mês, mais ou menos, e não encerre pela renda antes da resposta.")


# --- Medo de perder o emprego (Cleyton cab8ca9d): "não vai mexer no meu trabalho não, né?" e a IA, e depois o lembrete, avisaram que a
# empresa podia ficar sabendo. O lead sumiu.
_MEDO_DO_EMPREGO = re.compile(r"\b(?:mex\w+|atrapalh\w+|prejudic\w+|afet\w+|perd\w+|interfer\w+)\b(?: \w+){0,4} (?:meu |o )?(?:trabalho|emprego|servico)\b")
LINHA_MEDO_DO_EMPREGO = (
    "(sistema) O lead perguntou se isso mexe com o trabalho dele. Responda SÓ isso: o pedido é feito ao INSS, não é contra a empresa, e o "
    "auxílio-acidente é recebido junto com o salário. Não levante por conta própria que a empresa pode ficar sabendo; se ele perguntar isso, "
    "diga a verdade. Pergunte se ficou mais tranquilo e só depois volte ao próximo dado.")


def medo_do_emprego(novas: list[str] | None) -> bool:
    return any("?" in str(t) and len(_n(t).split()) <= 40 and _MEDO_DO_EMPREGO.search(_n(t)) and not re.search(r"\b(?:perdi|perdeu|me mandaram)\b", _n(t)) for t in novas or [])


# --- Pendência que é da casa: o lembrete não cobra o lead enquanto a equipe não responde (Viana a50bb16d, Sousa & Costa c91bd5f0).
_SO_COM_IDENTIDADE = re.compile(r"\bsem saber com quem\b")


def pendencia_da_casa(historico: list[dict[str, Any]] | None) -> str:
    """"oab" (pediu a OAB ou o advogado responsável) ou "contrato" (a equipe prometeu e não mandou); "" se não há."""
    falas, respondeu = 0, False
    for m in reversed(historico or []):
        texto = str(m.get("texto") or "")
        if m.get("autor") == "atendente":
            return "contrato" if equipe_vai_fazer_o_contrato(texto) else ""
        if m.get("autor") in _IA:
            if re.search(r"(?i)https?://\S*(?:sign|assin|contrat)", texto):
                return ""
            respondeu = respondeu or bool(re.search(r"\boab\b[^\d\n]{0,20}\d", normalizar(texto)))
        falas += m.get("autor") == "lead"
        # Só as últimas falas dele: quem perguntou da OAB e depois foi para outro assunto segue na cadência (219f84ef).
        if m.get("autor") == "lead" and falas <= 4 and not respondeu and len(_n(texto).split()) <= 45 and (_PEDE_OAB.search(_n(texto)) or _SO_COM_IDENTIDADE.search(_n(texto))):
            return "oab"
    return ""


# ============================================================ auditoria de 24 a 26/12 (851 leads lidos): causas novas
# --- Número por extenso: "Eu tinha dez anos agora tenho 25" (Fabrício d1571eb4) não era lido como acidente na infância.
_NUMEROS = {"um": 1, "dois": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11,
            "doze": 12, "treze": 13, "quatorze": 14, "catorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17}
# "Estava com oito anos, mais ou menos, carteira assinada" é tempo de emprego: só "tinha" e "aos", sem trabalho logo adiante.
_IDADE_POR_EXTENSO = re.compile(r"\b(tinha|aos) (" + "|".join(_NUMEROS) + r") (anos)\b(?!.{0,40}\b(?:empresa|casa|servico|trabalh\w*|carteira|"
                                r"registr\w*|firma|contribu\w*|inss)\b)")


def idade_em_numero(texto_normalizado: str) -> str:
    return _IDADE_POR_EXTENSO.sub(lambda m: f"{m[1]} {_NUMEROS[m[2]]} {m[3]}", texto_normalizado)


# --- Já recebe o auxílio-acidente (Sousa 1e0277b1): "aí mudou pra auxílio acidente" e, à pergunta "você ainda recebe hoje o
# auxílio-acidente?", "Sim, segundo informações é pro resto da vida". Nada foi anotado e a triagem seguiu por 1h30.
_AA = r"auxilio (?:de |do )?acidente"
_VIROU_AA = re.compile(rf"\b(?:mud\w+|vir(?:ou|aram)|pass(?:ou|aram)|troc\w+|transform\w+|convert\w+) (?:para|pra|pro|em|no|a|ao|o|um)(?: o| um)? {_AA}\b")
_PERGUNTOU_SE_RECEBE_AA = re.compile(rf"\bvoce (?:\w+ ){{0,2}}(?:recebe|esta recebendo)\b.{{0,40}}\b{_AA}\b")
_NAO_E_SIM = re.compile(r"\b(?:nao|nunca|auxilio (?:por )?(?:doenca|incapa\w*)|afastad\w*|encostad\w*|recebi|recebia|parou|cortad\w*|pedi|negad\w*|acho)\b")


def recebe_aa_pela_conversa(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """O trecho em que o lead diz que o benefício dele virou auxílio-acidente ou confirma que recebe hoje; "" se não."""
    for texto in novas or []:
        fala = _n(texto)
        if (achado := _VIROU_AA.search(fala)) and "?" not in str(texto) and not re.search(
                r"\b(?:nao|nunca|se|pode|poderia|consigo|quero|queria|tem como)\b(?: \w+){0,3} $", fala[:achado.start()]):
            return str(texto).strip()[:200]
    perguntas = [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]
    if perguntas and _PERGUNTOU_SE_RECEBE_AA.search(perguntas[-1]) and not re.search(r"\b(?:ou|para receber|pra receber)\b", perguntas[-1]):
        for texto in novas or []:
            if re.match(r"(?:sim|recebo)\b", _n(texto)) and not _NAO_E_SIM.search(_n(texto)) and "?" not in str(texto):
                return str(texto).strip()[:200]
    return ""


# --- "Tava com um ali mas tô achando devagar" (Sousa e88a34c9) e "Não tenho mais advogado cuidando" (Viana 664b611c): já teve
# advogado neste caso. O dono (19/12) manda encerrar; o roteiro confirma uma vez antes.
_ESTAVA_COM_UM = re.compile(r"^(?:eu |entao |bom |olha |sim |ja )*(?:es)?tava com (?:um|uma)\b")
_NAO_TENHO_MAIS = re.compile(r"\bnao (?:tenho|to com|estou com) mais (?:o |a |um |uma |nenhum |nenhuma )?advogad\w*")


# --- 31/12: "Provavelmente sim, acredito que sim" à pergunta do contrato com o outro advogado não era anotado.
_PERGUNTA_DO_CONTRATO_DELE = re.compile(r"\bassin\w+ (?:\w+ ){0,2}?contrato ou procuracao\b")
_ACHA_QUE_ASSINOU = re.compile(r"^(?:eu )?(?:provavelmente|acho|acredito|creio|deve|devo)(?: que| ter)?(?: eu)?(?: ja)? (?:sim|assin\w+)\b")


def acha_que_assinou(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    perguntas = [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]
    fala = " ".join(map(str, novas or []))
    if perguntas and _PERGUNTA_DO_CONTRATO_DELE.search(perguntas[-1]) and _ACHA_QUE_ASSINOU.match(_n(fala)) \
            and not re.search(r"\b(?:nao|nunca|voces|vcs)\b", _n(fala)):
        return fala.strip()[:200]
    return ""


def ja_teve_advogado(fala: Any, perguntou: bool) -> bool:
    fala = _n(fala)
    return bool(_NAO_TENHO_MAIS.search(fala) or (perguntou and _ESTAVA_COM_UM.search(fala)))


# --- "Faz 3 meses" à pergunta da saída do emprego antes de um acidente de 20 anos atrás (Sousa 150a94e7): são 3 meses de HOJE,
# e virou "saiu 3 meses antes do acidente"; a conta disse que ele estava coberto.
_FAZ_TANTO = re.compile(r"^(?:ja |eu |sai |tem |ha |faz )*(?:faz|ha|tem) (?:uns |umas |mais ou menos |cerca de )?(\d{1,2}|"
                        + "|".join(_NUMEROS) + r") (mes(?:es)?|anos?|semanas?|dias?)(?: (?:atras|ja|que (?:eu )?sai))?$")


def tempo_ate_hoje(fala: Any, ano_do_acidente: int | None, ano_atual: int) -> bool:
    """A fala conta o tempo até hoje e cai depois do acidente: não é o tempo entre a saída e o acidente."""
    achado = _FAZ_TANTO.match(_n(fala))
    if not achado or not ano_do_acidente:
        return False
    n = _NUMEROS.get(achado[1]) or int(achado[1])
    anos = n if achado[2].startswith("ano") else 1
    return ano_atual - anos > ano_do_acidente


LINHA_TEMPO_ATE_HOJE = ("(sistema) O lead disse há quanto tempo saiu do emprego contando de HOJE (\"{fala}\"), e isso é DEPOIS do acidente de "
                        "{ano}. Não serve para saber se ele estava coberto: não diga que estava protegido. Pergunte uma vez, com o ano do "
                        "acidente na frase, em que ano ele tinha saído do emprego de carteira ANTES do acidente.")


# --- Período de carteira dito inteiro (Fabrício 7bb75495): "trabalhei de 90 a 99 na empresa, aí fiquei sem registro". A saída antes do
# acidente de 2002 é 1999, mas ficou gravada a de 2020 e a pergunta repetiu.
_DE_ANO_A_ANO = re.compile(r"\b(?:trabalh\w+|registrad\w+|fichad\w+|carteira)\b(?: (?!sem\b)\w+){0,4}? d[eo] ((?:19|20)?\d\d) (?:a|ate|ate o ano de) ((?:19|20)?\d\d)\b")


def saida_pelo_periodo(falas: list[Any] | None, ano_do_acidente: int | None) -> tuple[int, str] | None:
    """(ano, trecho) do fim do último emprego de carteira terminado antes do acidente, dito como "de 1990 a 1999"."""
    def ano(v: str) -> int:
        n = int(v)
        return n if n > 99 else (1900 + n if n > 30 else 2000 + n)

    if not ano_do_acidente:
        return None
    melhor: tuple[int, str] | None = None
    for texto in falas or []:
        for trecho in re.split(r"[.;!?\n]+|,(?= *(?:a[ií]|depois|e depois)\b)", str(texto or "")):
            fala = _n(trecho)
            for m in _DE_ANO_A_ANO.finditer(fala):
                de, ate = ano(m[1]), ano(m[2])
                if not de < ate or re.search(r"\b(?:sem (?:registro|carteira)|autonom\w*|bico|mei|conta propria|roca)\b", fala):
                    continue
                if de <= ano_do_acidente <= ate:
                    return None                                  # no acidente ele estava nesse emprego
                if ate < ano_do_acidente and (melhor is None or ate > melhor[0]):
                    melhor = (ate, trecho.strip()[:200])
    return melhor


# --- "Você topa seguir por aqui?" + "Não, é ruim de explicar" (Sousa bd33a7f7): foi lido como aceite e a triagem voltou.
_SEGUIR_POR_AQUI = re.compile(r"\b(?:topa|pode ser|prefere)\b.{0,40}\b(?:por aqui|por mensagem|pelo whatsapp|pelo celular)\b")
LINHA_NAO_POR_AQUI = ("(sistema) O lead NÃO quer seguir por mensagem (\"{fala}\"). Não volte ao roteiro nem repita pergunta: reconheça em 1 frase "
                      "e diga que a equipe vai combinar com ele o melhor jeito de conversar; marque notificacao \"analise_humana\", se houver "
                      "essa opção.")


def nao_quer_por_aqui(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    perguntas = [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]
    fala = _n(" ".join(map(str, novas or [])))
    if perguntas and _SEGUIR_POR_AQUI.search(perguntas[-1]) and re.match(r"nao\b(?! (?:tem problema|vejo problema|ha problema|me importo|sei))", fala) \
            and not re.search(r"\b(?:sim|pode ser|pode|tudo bem|vamos|topo)\b", fala):
        return " ".join(map(str, novas or [])).strip()[:160]
    return ""


# --- 28/12: dúvidas que travavam o fechamento e ouviam "esse detalhe o escritório explica".
_PEDE_A_COPIA = re.compile(r"\b(?:copia|pdf)\b(?: \w+){0,5}? contrato\b|\bcontrato\b(?: \w+){0,5}? (?:em )?(?:pdf|copia)\b|"
                           r"\b(?:sem|so com|preciso d\w+|quero|manda\w*|envia\w*) (?:a |o |uma |um )?(?:copia|pdf)\b")
LINHA_COPIA_DO_CONTRATO = (
    "(sistema) O lead quer a CÓPIA ou o PDF do contrato antes de assinar. Você não consegue mandar o arquivo, a equipe consegue: não "
    "insista no link nem diga que isso fica para depois. Diga em 1 frase que a equipe vai mandar a cópia por aqui e marque notificacao "
    "\"analise_humana\", se houver essa opção.")
_PRESCREVE = re.compile(r"\b(?:prescri(?:cao|to|ta)|prescrev\w+|caduc\w+)\b(?! (?:medic\w*|o remedio|remedio|d[oe] (?:medico|remedio)))")
_RECEITA = re.compile(r"\b(?:medic\w+|remedios?|receit\w+|doutora?|ortopedista)\b")
LINHA_PRESCRICAO = (
    "(sistema) O lead perguntou se o direito prescreve. Responda agora, em 1 ou 2 frases, sem deixar para depois: o tempo desde o "
    "acidente, sozinho, não tira o direito de pedir o auxílio-acidente; o que o tempo limita são os valores atrasados. Não prometa "
    "atrasados nem aprovação. Depois siga a pergunta da etapa.")
_MEDO_DE_PERDER = re.compile(
    r"\b(?:medo|receio|preocup\w+)\b(?: \w+){0,8}? (?:nao receber|perder|cortar\w*|parar de receber|perco)\b|"
    r"\b(?:perder|perco|cortar|cortam|cancelar|cancelam|atrapalha\w*|prejudica\w*)\b(?: \w+){0,4}? (?:auxilio(?: doenca)?|beneficio|afastamento)\b")
LINHA_MEDO_DE_PERDER = (
    "(sistema) O lead tem medo de perder o auxílio-doença. Não diga que não sabe nem repita o medo dele. Explique em 2 frases: os dois "
    "não são pagos juntos pelo mesmo problema, e o auxílio-acidente costuma começar quando o auxílio-doença termina. Não prometa que "
    "nada muda. Se você já explicou e ele continua com medo, diga que a equipe vai conversar com ele sobre isso por aqui e marque "
    "notificacao \"analise_humana\", se houver essa opção.")


def linha_copia_do_contrato(novas: list[str] | None) -> str | None:
    fala = _n(" ".join(map(str, novas or [])))
    if len(fala.split()) > 40 or re.search(r"\b(?:vou|posso|ja|ai) (?:te |lhe )?(?:mand\w+|envi\w+)\b", fala):
        return None                                      # é ele que manda o arquivo
    return LINHA_COPIA_DO_CONTRATO if _PEDE_A_COPIA.search(fala) else None


def linha_prescricao(novas: list[str] | None) -> str | None:
    return LINHA_PRESCRICAO if any(_PRESCREVE.search(_n(t)) and not _RECEITA.search(_n(t)) for t in novas or []) else None


_AUXILIO_EM_JOGO = re.compile(r"\b(?:auxilio|beneficio|afastamento|inss)\b.{0,60}\b(?:cort\w+|cancel\w+|bloque\w+|perdi|pericia)\b|"
                              r"\b(?:cort\w+|cancel\w+|bloque\w+|perdi)\b.{0,60}\b(?:auxilio|beneficio|afastamento)\b")


def linha_medo_de_perder(novas: list[str] | None, fatos: dict[str, Any] | None,
                         historico: list[dict[str, Any]] | None = None) -> str | None:
    if str((fatos or {}).get("auxilio_doenca") or "") != "sim" and not _AUXILIO_EM_JOGO.search(
            _n(" ".join(str(m.get("texto") or "") for m in historico or [] if m.get("autor") == "lead"))):
        return None
    return LINHA_MEDO_DE_PERDER if any(len(_n(t).split()) <= 40 and _MEDO_DE_PERDER.search(_n(t)) for t in novas or []) else None


# --- "Um mês depois de sair do emprego sofri o acidente": é a data da saída, dita de outro jeito (28/12).
_SAIU = r"(?:(?:que )?(?:eu )?(?:ter |ja |me )?(?:sai|sair|saido|deslig\w+|(?:fui |ser )?(?:demitid[oa]|mandad[oa] embora)))"
_DO_EMPREGO = r"(?: \w+){0,3}? (?:empresa|emprego|firma|servico|trabalho)"
_QUANTO = r"(\d{1,2}|" + "|".join(_NUMEROS) + r") (mes(?:es)?|semanas?|dias?)"
_SAIDA_E_ACIDENTE = (
    re.compile(r"\b" + _QUANTO + r" (?:apos|depois(?: de| que)?) " + _SAIU + _DO_EMPREGO + r"\b(?: \w+){0,6}? (?:acident\w+|me acidentei)\b"),
    re.compile(r"\b(?:acident\w+|me acidentei)\b(?: \w+){0,5}? " + _QUANTO + r" (?:apos|depois(?: de| que)?) " + _SAIU + _DO_EMPREGO + r"\b"))


def meses_da_saida_ao_acidente(fala: Any) -> int | None:
    normal = _n(fala)
    achado = next((a for r in _SAIDA_E_ACIDENTE if (a := r.search(normal))), None)
    if not achado:
        return None
    n = int(achado.group(1)) if achado.group(1).isdigit() else int(_NUMEROS[achado.group(1)])
    unidade = achado.group(2)
    return max(1, n if unidade.startswith("mes") else round(n / (4 if unidade.startswith("semana") else 30)))


# --- "Sim, fui afastado" à pergunta do auxílio-doença (28/12).
_SE_RECEBEU_AUXILIO_DOENCA = re.compile(r"\b(?:recebeu|chegou a receber)\b(?: \w+){0,3}? auxilio doenca\b")


def sim_ao_auxilio_doenca(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    perguntas = [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]
    fala = _n(" ".join(map(str, novas or [])))
    if not perguntas or not _SE_RECEBEU_AUXILIO_DOENCA.search(perguntas[-1]) or "?" in " ".join(map(str, novas or [])):
        return ""
    if re.match(r"(?:ss|sim)\b", fala) and re.search(r"\bafastad[oa]\b", fala) and len(fala.split()) <= 20 and not re.search(
            r"\b(?:nao|nunca|mas|so|empresa|patrao|firma|auxilio acidente)\b", fala):
        return " ".join(map(str, novas or [])).strip()[:200]
    return ""


# --- 29/12: mais dúvidas que decidem o fechamento e ouviam "o escritório explica quando cuidar do caso".
_DUVIDAS = (
    (re.compile(r"\b(?:empresa|patrao|firma|eles)\b(?: \w+){0,4}? (?:reconhec\w+|assumir|aceitar|concordar)\b"),
     "O lead perguntou se a empresa precisa reconhecer. Responda: não precisa; o pedido é feito ao INSS, que avalia pelos documentos e pela "
     "perícia, e acidente fora do trabalho também pode valer."),
    (re.compile(r"\baposent\w+\b.{0,60}\b(?:auxilio(?: acidente)?|soma\w*|valor|para|perco|perde|corta)\b|\b(?:auxilio(?: acidente)?|soma\w*)\b.{0,60}\baposent\w+"),
     "O lead perguntou como o auxílio-acidente fica com a aposentadoria. Responda: ele é pago até a aposentadoria e não se soma a ela, mas o "
     "valor recebido entra na conta que o INSS faz para calcular a aposentadoria. Não prometa valor."),
    (re.compile(r"^(?!.*\b(?:entrei|fui|foi|fomos|fizeram)\b).*\b(?:demiti\w*|mandad[oa] embora|(?<!de )acordo|pedir (?:as )?contas?|pedir demissao)\b"),
     "O lead perguntou de demissão ou acordo com a empresa. Diga que sair do emprego não tira o direito ao auxílio-acidente do acidente que "
     "aconteceu enquanto ele trabalhava registrado, e que a decisão sobre demissão ou acordo é melhor ver antes com a equipe, sem você aconselhar. Se ele já perguntou isso "
     "antes ou depende disso para seguir, marque notificacao \"analise_humana\", se houver essa opção."),
)
_DUVIDAS += (
    # 31/12: as que ainda ouviam "o escritório explica quando cuidar do caso".
    (re.compile(r"\b(?:audiencias?|desloc\w+|ir ate ai)\b"),
     "O lead perguntou de audiência ou deslocamento. Diga que com o escritório tudo é feito pelo celular; que a perícia do INSS é presencial, "
     "em geral na agência mais perto dele; e que a equipe avisa antes se precisar ir a algum lugar. Não prometa que será tudo online."),
    (re.compile(r"\b(?:prorrog\w+|prolong\w+|renovar|estender)\b"),
     "O lead perguntou como prorrogar o auxílio-doença. Diga que o pedido de prorrogação é feito pelo Meu INSS ou pelo telefone 135, nos "
     "últimos 15 dias antes de o benefício terminar."),
    (re.compile(r"\b(?:13|decimo terceiro)\b(?! (?:de |do |/)?(?:\d|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez))"),
     "O lead perguntou do 13º. Diga que quem recebe auxílio-doença ou auxílio-acidente do INSS também recebe o 13º (abono anual), proporcional "
     "aos meses do ano em que recebeu. Não calcule valor."),
    (re.compile(r"\b(?:dpvat|seguro obrigatorio|spvat)\b"),
     "O lead perguntou do seguro obrigatório (DPVAT). Diga que é outro pedido, que não passa pelo INSS, que você não consegue consultar por aqui, "
     "e que ter recebido o seguro não impede o auxílio-acidente."),
)
_E_PERGUNTA = re.compile(r"\?|\b(?:sera que|tem que|precisa|posso|pode|como fica|esta certo|e verdade)\b")


def linhas_de_duvida(novas: list[str] | None) -> list[str]:
    saida: list[str] = []
    for bruto in novas or []:
        # Áudio longo: a dúvida está numa frase, e só ela conta.
        limpo = re.sub(r"(?i),?\s*\b(?:né|ne|tá|ta|entendeu|sabe|viu|certo)\s*\?", ". ", sem_conteudo_de_midia(str(bruto or "")))
        for frase in re.findall(r"[^.!?\n]+\??", limpo):
            fala = _n(frase)
            if not fala or len(fala.split()) > 40 or not (_E_PERGUNTA.search(fala) or "?" in frase):
                continue
            for padrao, texto in _DUVIDAS:
                linha = "(sistema) " + texto + " Responda agora, em 1 ou 2 frases, e não diga que o escritório explica depois."
                if padrao.search(fala) and linha not in saida:
                    saida.append(linha)
    return saida[:2]


# --- 31/12: regras do contrato perguntadas antes de assinar e quem quer indicar clientes: a resposta era "o escritório explica quando
# cuidar do seu caso", ninguém era avisado e a IA pedia o CPF.
_TERMOS_DO_CONTRATO = re.compile(
    r"\bvalor (?:bruto|liquido)\b|\bbruto ou (?:o )?liquido\b|\b(?:sem|diretamente|direto)\b.{0,40}\b(?:justica|judicial|pelo inss)\b.{0,60}\b(?:honorari\w*|cobr\w+|mesm\w+)\b|"
    r"\b(?:despesas?|custas|custos?|taxas?)\b.{0,30}\b(?:adiciona\w+|extras?|alem|a mais|do processo)\b|"
    r"\b(?:se eu|caso eu|posso|puder|quiser|e se)\b.{0,25}\bdesist\w+")
LINHA_TERMOS_DO_CONTRATO = (
    "(sistema) O lead perguntou regras do contrato antes de assinar. Responda cada ponto que estiver no card de HONORÁRIOS. O que não estiver, não "
    "invente e não diga que o escritório explica quando cuidar do caso: diga que uma pessoa da equipe vai responder esse ponto por aqui antes de ele "
    "assinar e marque notificacao \"analise_humana\", se houver essa opção. Não peça CPF nem outro dado nesta resposta.")
_RISCO = r"(?:riscos?|perigo\w*|(?:algum|trazer|dar|causar|ter) (?:algum )?problemas?|me prejudic\w+)"
_RISCO_DE_ASSINAR = re.compile(rf"\b{_RISCO}\b.{{0,60}}\bassin(?:ar|o|ando)\b|\bassin(?:ar|o|ando)\b.{{0,60}}\b{_RISCO}\b")
_PROBLEMA_PARA_ASSINAR = re.compile(r"\b(?:carteira|nao (?:consigo|consegui)|codigo|link|aplicativo|deu (?:erro|problema)|problema (?:para|pra|na hora de|em) assinar)\b")
LINHA_RISCO_DE_ASSINAR = (
    "(sistema) O lead perguntou os riscos de assinar. Responda agora, em 2 ou 3 frases: a assinatura autoriza o escritório a fazer o pedido ao INSS "
    "em nome dele; o pedido é contra o INSS, não contra a empresa onde ele trabalha; e diga, pelo card de HONORÁRIOS, quando ele paga e quando não "
    "paga. Não prometa aprovação nem prazo e não mostre o resumo dos dados antes de responder.")
_QUER_PARCERIA = re.compile(
    r"\b(?:ganh\w+|receb\w+|tem|pag\w+|e a|da)\b(?: \w+){0,3}? comissao\b|\b(?:tem|fazem|fazer|faz|aceitam|trabalham com|interesse em) (?:\w+ ){0,2}?parcerias?\b|"
    r"\b(?:quero|gostaria de|posso|consigo) (?:ser parceir\w+|(?:te |lhe )?indicar (?:clientes?|pessoas?|gente))\b")
LINHA_PARCERIA = (
    "(sistema) O lead quer parceria, comissão ou indicar clientes: isso não é o caso dele. Diga em 1 frase que quem trata disso é a equipe e que ela vai "
    "falar com ele por aqui, e marque notificacao \"analise_humana\", se houver essa opção. Não combine valor nem continue a triagem.")
_FICOU_PARA_DEPOIS = re.compile(r"\bescritorio (?:te |lhe )?explica\b|\bess[ea] (?:detalhe|ponto)\b.{0,30}\bexplicad[oa] pelo escritorio\b")
_CACOETE = re.compile(r"(?i),?\s*\b(?:né|ne|tá|ta|entendeu|sabe|viu|certo|ok)\s*\?")
LINHA_SEGUNDA_DUVIDA = (
    "(sistema) Você já deixou uma dúvida deste lead para o escritório explicar depois. Se a resposta da pergunta de agora está no roteiro, nos HONORÁRIOS "
    "ou na BASE, responda. Se não está, não repita que o escritório explica depois: diga que uma pessoa da equipe vai responder por aqui e marque "
    "notificacao \"analise_humana\", se houver essa opção.")


def linhas_da_duvida_que_decide(historico: list[dict[str, Any]] | None, novas: list[str] | None, venda: bool) -> list[str]:
    """`venda`: do Closer em diante, quando o contrato já está em jogo."""
    cru = _CACOETE.sub(". ", sem_conteudo_de_midia("\n".join(map(str, novas or []))))
    fala, saida = _n(cru), []
    # Áudio longo: a dúvida está numa frase, e só ela conta.
    frases = [_n(f) for f in re.split(r"(?<=[.!?])\s+|\n+", cru) if len(_n(f).split()) <= 40]
    if _QUER_PARCERIA.search(fala) and not re.search(r"\bcomissao (?:do|da|no) (?:trabalho|empresa|salario|vendas?)\b", fala):
        return [LINHA_PARCERIA]
    if venda and "?" in cru and any(_TERMOS_DO_CONTRATO.search(f) for f in frases):
        saida.append(LINHA_TERMOS_DO_CONTRATO)
    if venda and any(_RISCO_DE_ASSINAR.search(f) and not _PROBLEMA_PARA_ASSINAR.search(f) for f in frases):
        saida.append(LINHA_RISCO_DE_ASSINAR)
    if not saida and "?" in cru and any(m.get("autor") in _IA and _FICOU_PARA_DEPOIS.search(_n(m.get("texto"))) for m in historico or []):
        saida.append(LINHA_SEGUNDA_DUVIDA)
    return saida


# --- 29/12: o lembrete ofereceu explicar por texto, "sem você precisar ouvir áudio"; o lead aceitou e recebeu o áudio.
_OFERECEU_TEXTO = re.compile(r"\bpor (?:texto|escrito|mensagem)\b|\bsem (?:\w+ ){0,3}?(?:ouvir|audio)\b|\bpalavras simples\b")
LINHA_POR_TEXTO = (
    "(sistema) Você ofereceu explicar por texto e o lead aceitou. Cumpra agora: explique em 2 ou 3 frases curtas, com o que o roteiro, a BASE e os "
    "DADOS DO ESCRITÓRIO dizem do assunto que você ofereceu. NÃO mande áudio nem vídeo nesta resposta.")


def aceitou_por_texto(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> bool:
    bloco, fala = ultimo_bloco_da_ia(historico), _n(" ".join(map(str, novas or [])))
    if not bloco or "?" not in bloco[-1] or not _OFERECEU_TEXTO.search(_n(bloco[-1])):
        return False
    return bool(_ACEITOU.match(fala) or re.match(r"(?:pode(?: ser| sim| mandar| explicar| falar)*|manda(?: ai)?|seria (?:bom|melhor|otimo)|"
                                                  r"quem sabe seria melhor|e melhor|prefiro)$", fala))


# --- 29/12: o lead pediu gente de verdade e a IA respondeu que ele falava com uma pessoa do escritório. É mentira.
_QUER_GENTE = re.compile(r"\b(?:robos?|falando com (?:uma )?maquina|inteligencia artificial|programad[oa]s?|pessoas? (?:fisicas?|de verdade|rea(?:l|is)|humanas?)|"
                         r"ser humano|atendente humano|(?:com|e) (?:uma )?gente(?: de verdade)?)\b")
LINHA_NAO_DIGA_QUE_E_PESSOA = (
    "(sistema) O lead quer saber se fala com gente ou com um robô. NUNCA diga que ele está falando com uma pessoa nem que você não é robô. Diga com "
    "honestidade que é a assistente virtual do escritório e que a equipe acompanha. Se ele quer uma pessoa, diga que vai chamar a equipe e "
    "marque notificacao \"analise_humana\", se houver essa opção.")


def linha_quer_gente(novas: list[str] | None) -> str | None:
    return LINHA_NAO_DIGA_QUE_E_PESSOA if any(len(_n(t).split()) <= 45 and _QUER_GENTE.search(_n(t)) for t in novas or []) else None


# --- 29/12 (27 vezes em 7 dias): "Vi que você deseja tratar sobre outro assunto... me conte mais" saía de novo para quem já tinha
# contado, e para quem recusou, chegou por engano ou já recebe o auxílio-acidente.
_FRASE_OUTRO_ASSUNTO = re.compile(r"\bdeseja tratar sobre outro assunto\b")
_NAO_E_OUTRO_ASSUNTO = (
    (re.compile(r"\bquero nao\b|\bnao quero (?:nada|seguir|continuar|mais|conferir)\b|\bnao tenho interesse\b|^(?:nao )*nao sou eu\b|"
                r"^(?:nao )*nao e (?:eu|comigo)\b|\b(?:foi|por) engano\b"), 25,
     "O lead recusou ou chegou por engano: agradeça e despeça-se em 1 frase, sem pergunta."),
    (re.compile(r"(?<!nao )(?<!nunca )\b(?:recebo|ganhei|ganho|recebi|estou recebendo)\b(?: \w+){0,6}? auxilio (?:de |e )?acidente\b"), 80,
     "O lead disse que recebe ou já ganhou o auxílio-acidente: vale a regra de quem já recebe."),
)


def linha_outro_assunto(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str | None:
    aviso = "(sistema) {} Não use a frase \"Vi que você deseja tratar sobre outro assunto\" nesta resposta."
    for bruto in novas or []:
        tamanho = len(_n(bruto).split())
        for frase in re.split(r"[.!\n]+", str(bruto or "")):
            if "?" in frase or len((fala := _n(frase)).split()) > 40:
                continue
            for padrao, maximo, texto in _NAO_E_OUTRO_ASSUNTO:
                if tamanho <= maximo and padrao.search(fala):
                    return aviso.format(texto)
    if any(m.get("autor") in _IA and _FRASE_OUTRO_ASSUNTO.search(_n(m.get("texto"))) for m in historico or []):
        return aviso.format("Você já disse que ele quer tratar de outro assunto e pediu para contar mais. Não peça de novo o que ele já "
                            "contou: responda ao que ele disse agora e pergunte só o que ainda falta.")
    return None


# --- 29/12: o contrato que ficou combinado sem o CEP.
_RESUMO_SEM_CEP = re.compile(r"(?is)nome completo\s*:.*\bcep\s*:\W*n[ãa]o informado")
_SEGUIMOS_SEM = re.compile(r"\b(?:seguimos|sigo|vamos seguir|podemos seguir) sem (?:o )?cep\b")


def combinou_sem_cep(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """O resumo mostrou "CEP: não informado" e o lead confirmou, ou a IA afirmou que segue sem o CEP."""
    if cep_com_tamanho_errado(historico, novas) or re.search(r"\b\d{5} ?\d{3}\b|\bcep\b", _n(" ".join(map(str, novas or [])))):
        return ""
    bloco = ultimo_bloco_da_ia(historico)
    fala = _n(" ".join(map(str, novas or [])))
    if any(_RESUMO_SEM_CEP.search(t) for t in bloco) and (_ACEITOU.match(fala) or re.match(r"(?:sim|isso|certo|esta certo|tudo certo|correto|ok)\b", fala)) \
            and not re.search(r"\b(?:nao|mas|errad\w*|falta\w*)\b", fala):
        return "(resumo confirmado sem o CEP)"
    if any(_SEGUIMOS_SEM.search(_n(t)) and not re.search(r"\bse (?:voce )?nao (?:souber|encontrar|lembrar|achar|tiver)\b", _n(t)) for t in bloco):
        return "(combinado seguir sem o CEP)"
    return ""


# --- 29/12: procuração dada no aplicativo do INSS, e a foto do contrato com outro advogado: tem advogado no caso.
_PROCURACAO = re.compile(r"\b(?:procuracao (?:foi|e|era) (?:\w+ ){0,3}?(?:aplicativo|app|inss)|autorizei (?:ela|ele|o advogado|a advogada)\b)")
_CONTRATO_DE_ADVOGADO = re.compile(r"\bcontrato\b.{0,60}\b(?:advocatici\w+|honorarios)\b")


def advogado_por_procuracao(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    perguntas = _n(" ".join(ultimo_bloco_da_ia(historico)))
    falou_de_advogado = re.search(r"\badvogad\w*\b|\bprocuracao\b", perguntas)
    for t in novas or []:
        if falou_de_advogado and _PROCURACAO.search(_n(t)) and not re.search(r"\b(?:nao|nunca) (?:autorizei|assinei|dei)\b", _n(t)):
            return str(t).strip()[:200]
        cru = normalizar(str(t or ""))
        if str(t or "").lstrip().startswith("[O lead enviou") and _CONTRATO_DE_ADVOGADO.search(cru) and re.search(r"\bprevidenciari\w+|\bauxilio acidente\b|\binss\b", cru):
            return "(foto do contrato com outro advogado para o pedido do INSS)"
    return ""


# --- Dois acidentes contados e a dispensa olhou só um (Sousa 301689a7): o outro era com carteira assinada.
_ESCOLHEU_UM = re.compile(r"\bqual d[oe]s (?:dois |tres )?acidentes\b|\bvou seguir (?:pelo|com o) acidente\b")
LINHA_FALTA_O_OUTRO = ("O lead contou mais de um acidente e a conversa só olhou um. Antes de encerrar, deixe transferir_para vazio, diga em 1 frase que "
                       "por esse acidente não deu e pergunte se no OUTRO acidente ele trabalhava de carteira assinada.")


def falta_o_outro_acidente(historico: list[dict[str, Any]] | None) -> bool:
    """A IA escolheu um entre os acidentes contados e nunca perguntou do outro."""
    falas = [_n(m.get("texto")) for m in historico or [] if m.get("autor") in _IA]
    onde = [i for i, f in enumerate(falas) if _ESCOLHEU_UM.search(f)]
    return bool(onde) and not any(re.search(r"\b(?:outro|segundo|primeiro) acidente\b", f) for f in falas[onde[-1] + 1:])


# --- A resposta de um pedido antigo voltou (Sousa fe529c0b): o lead deu a data do acidente e a IA recusou a vaquinha de 3 dias antes.
_RECUSA_DA_IA = re.compile(r"\bnao (?:consigo|posso|podemos|conseguimos) (?!(?:pros)?segu|continu|confirm|garant|afirm|avali|diz|dar|aceit|inform|ass?egur|analis|abrir|acess)(\w+(?: \w+){1,12})")


def recusa_de_assunto_antigo(textos: list[str] | None, historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """A frase em que a IA nega de novo algo que já negou, sem o lead ter falado disso agora; "" se não houve."""
    antigas = [set(m[1].split()) for h in historico or [] if h.get("autor") in _IA for m in _RECUSA_DA_IA.finditer(_n(h.get("texto")))]
    agora = set(_n(" ".join(map(str, novas or []))).split())
    for texto in textos or []:
        for frase in re.split(r"(?<=[.!?])\s+", str(texto)):
            for m in _RECUSA_DA_IA.finditer(_n(frase)):
                palavras = {p for p in m[1].split() if len(p) > 4}
                if len(palavras) >= 2 and not palavras & agora and any(len(palavras & a) >= max(2, 0.6 * len(palavras)) for a in antigas):
                    return frase.strip()[:160]
    return ""


# --- "Posso começar a sua ficha?" três vezes a quem já tinha mandado CPF e endereço (Paloma 35e2d21d).
_PEDE_LICENCA_DA_FICHA = re.compile(r"\b(?:posso|podemos|vamos|tudo bem)\b.{0,25}\b(?:comec\w*|inici\w*)\b.{0,15}\bficha\b.{0,15}\?|"
                                    r"\bficha\b.{0,80}\b(?:posso|podemos|tudo bem) (?:\w+ )?(?:comec\w*|inici\w*)\b", re.IGNORECASE)
ORIENTACAO_FICHA_JA_COMECOU = ("O lead já autorizou e já mandou dados da ficha (veja DADOS JÁ INFORMADOS). Não peça licença para começar: peça só o próximo "
                               "dado que falta ou, se não falta nenhum, mostre os dados para ele conferir. Se ainda está no Closer, passe para o contrato (transferir_para \"contratos\").")


def pede_licenca_de_novo(textos: list[str] | None, fatos: dict[str, Any]) -> bool:
    return bool(fatos.get("cpf") and (fatos.get("endereco") or fatos.get("cep"))) and any(
        _PEDE_LICENCA_DA_FICHA.search(" ".join(normalizar(p).split()) + "?") for t in textos or [] for p in re.findall(r"[^?!\n]*\?", str(t)))


# --- O nome da rua virou o nome do lead (Cleyton 96074cda): pedido o CEP, a rua veio sem a palavra "rua" ("Marília Pereira Souza 47").
def nome_veio_do_endereco(nome: Any, antes: Any, historico: list[dict[str, Any]] | None, novas: list[str] | None) -> bool:
    """Nome novo sem nenhuma palavra do nome já dito, na resposta ao pedido do endereço ou colado ao número da casa."""
    novo, velho = _n(nome), _n(antes)
    if not novo or not velho or set(novo.split()) & set(velho.split()):
        return False
    fala = _n(" ".join(map(str, novas or [])))
    if re.search(r"\b(?:meu nome|me chamo|nome (?:completo|e|dele|dela)|sou (?:o|a) )", fala):
        return False
    if re.search(rf"\b{re.escape(novo)} (?:n |numero |no )?\d{{1,5}}\b|\b(?:rua|r|avenida|av|estrada|travessa|alameda|rodovia) (?:\w+ )?{re.escape(novo)}\b", fala):
        return True
    pedido = _n(" ".join(ultimo_bloco_da_ia(historico)))
    return bool(re.search(r"\b(?:cep|endereco|rua|bairro)\b", pedido)) and not re.search(r"\bnome\b", pedido)


# --- 01/01: o lead conta do trabalho do jeito dele ("trabalho pra mim mesmo", "descontava no pagamento", "nunca fui registrado") e a IA
# fazia em seguida a pergunta pronta da carteira e a do carnê, como se ele não tivesse dito nada.
_TRABALHO_DITO = re.compile(
    r"\b(?:(?:trabalh\w+|pag\w+|sou|era|estava|tava|vivo) (?:\w+ ){0,3}?por conta propria|(?:pra|para) mim mesm[oa]|a[ul]tonom[oa]|(?:sou|era|pago|pagava) (?:o )?mei|simples nacional)\b|"
    r"(?:^|\b(?:sou|era|fui|como) (?:um |uma )?)(?:policial|bombeir[oa]|guarda municipal)\b|\b(?:regime proprio|servidora? public[oa]|funcionari[oa] public[oa]|concursad[oa])\b|"
    r"\b(?:na|da|pela|com a|pra|para a) prefeitura\b|"
    r"\bnunca (?:trabalhei (?:de |com )?(?:carteira|registrad[oa]|fichad[oa])|fui (?:registrad[oa]|fichad[oa])|tive (?:registro|carteira))\b|"
    r"\b(?:era|eram|vinha) descontad[oa]s?\b|\bdescontava\w* (?:\w+ ){0,3}?(?:pagamento|folha|salario|holerite|contracheque)\b|"
    r"\b(?:empresa|firma|patrao|patroa|eles?) (?:que )?pag(?:ava|avam|ou|aram|arao) (?:\w+ ){0,2}?(?:inss|nss)\b")
_NEGA_O_TRABALHO = re.compile(r"\bnao (?:\w+ ){0,2}?$")
LINHA_TRABALHO_JA_DITO = (
    "(sistema) Sobre o trabalho dele, o lead já contou: {falas}. Parta disso: não faça a pergunta da carteira assinada nem a de pagar o INSS por conta "
    "própria como se ele não tivesse dito nada. Se falta saber se era assim na data do acidente, pergunte só isso, citando o que ele contou.")


def linha_trabalho_ja_dito(historico: list[dict[str, Any]] | None, novas: list[str] | None, fatos: dict[str, Any] | None) -> str | None:
    if str((fatos or {}).get("vinculo_na_data") or ""):
        return None
    achadas: list[str] = []
    for texto in [*(m.get("texto") for m in historico or [] if m.get("autor") == "lead"), *(novas or [])]:
        for frase in re.split(r"(?<=[.!?])\s+|\n+", sem_conteudo_de_midia(str(texto or ""))):
            fala = _n(frase)
            achado = _TRABALHO_DITO.search(fala)
            if achado and "?" not in frase and not _NEGA_O_TRABALHO.search(fala[:achado.start()]) and frase.strip() not in achadas:
                achadas.append(frase.strip())
    return LINHA_TRABALHO_JA_DITO.format(falas="; ".join(f"\"{a[:120]}\"" for a in achadas[-2:])) if achadas else None
