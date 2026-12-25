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
_PEDE_OAB = re.compile(r"\boab\b|\baob\b|\b(?:qual|quem|nome d[oe])\b.{0,20}\badvogad[oa]s? (?:\w+ )?responsave(?:l|is)\b|"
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
_RECEBO_BPC = re.compile(r"\b(?:eu |ja |hoje )*(?:recebo|sou beneficiari[oa] d[oe]|estou recebendo|to recebendo)(?: \w+){0,2} (?:bpc|loas)\b")
_NAO_RECEBO = re.compile(r"\b(?:nao|nunca|nem|se eu|ainda nao|pra eu|para eu|quando)\b(?: \w+){0,3} $")
_SIM_DO_BPC = re.compile(r"^(?:sim+|s|ss|isso|recebo|e meu|e minha|sim (?:sim|recebo|e meu|eu recebo|isso))$")


def recebe_bpc_proprio(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
    """O trecho em que o lead diz que ele mesmo recebe o BPC; "" se não disse."""
    for texto in novas or []:
        fala = _n(texto)
        achado = _RECEBO_BPC.search(fala)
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


# ============================================================ auditoria de 23 a 25/12 (822 leads lidos): causas novas
# --- Recusa e despedida que não encerravam (24 e 25/12): "No momento não tenho interesse" + um vídeo religioso e a triagem voltou;
# "Não quero" a "posso te explicar?" e o áudio dos honorários saiu; "vamos pegar outro advogado mais próximo".
_RECUSA_CLARA = re.compile(
    r"\bnao quero mais (?:assunto|conversa|saber|nada)\b|\bnao tenho (?:mais )?interesse\b|\bnao ativ(?:e|em|a) mais\b|"
    r"^(?:so |por favor |entao )*(?:me|mi) deix[ae](?: em paz)?$|\b(?:vou|vamos) (?:pegar|arrumar|contratar) (?:um |uma )?outr[oa] advogad\w*|"
    r"^(?:entao |ta |ok )*(?:esquece|deixa (?:pra|para) la)(?: (?:obrigad[oa]|isso|ta|ok))*$|\bdeixa eu sumir\b|\bfoi (?:bom|um prazer) (?:te|ti) conhecer\b")
_NAO_SECO = re.compile(r"^(?:nao )*(?:eu )?nao quero(?: (?:nao|obrigad[oa]))*$")
_CONVITE_PARA_SEGUIR = re.compile(r"\bposso (?:te |lhe )?(?:explicar|mostrar|comecar|seguir|iniciar)\b|\bpodemos (?:iniciar|comecar|seguir|continuar)\b|"
                                  r"\bquer (?:seguir|continuar|que (?:eu |a gente )?(?:sig|segu|continu))")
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
        if recusa(texto):
            return str(texto).strip()[:160]
    if perguntas := [_n(p) for t in ultimo_bloco_da_ia(historico) for p in re.findall(r"[^?.!\n]*\?", t)]:
        if _CONVITE_PARA_SEGUIR.search(perguntas[-1]) and any(_NAO_SECO.match(_n(t)) for t in novas or []):
            return " ".join(map(str, novas or [])).strip()[:160]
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


def nao_lembra_da_saida(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> bool:
    """Duas vezes a data da saída do emprego foi pedida e duas vezes o lead disse que não lembra."""
    vezes, pediu = 0, False
    conversa = [*(historico or []), *({"autor": "lead", "texto": t} for t in novas or [])]
    for m in conversa:
        if m.get("autor") != "lead":
            perguntas = [_n(p) for p in re.findall(r"[^?.!\n]*\?", str(m.get("texto") or ""))]
            if perguntas:
                pediu = bool(_PEDE_A_SAIDA.search(_n(m.get("texto"))))
        elif pediu and _NAO_LEMBRA.search(_n(m.get("texto"))) and len(_n(m.get("texto")).split()) <= 12:
            vezes, pediu = vezes + 1, False
    return vezes >= 2


# --- Advogado que cuida da aposentadoria (Renata 988466af): contrato assinado "era para o auxílio ou para a aposentadoria?" / "Aposentadoria".
_CONTRATO_DE_QUE = re.compile(r"\b(?:contrato|procuracao|advogad[oa]|processo)\b.{0,120}\baposentadoria\b")
_PARA_APOSENTAR = re.compile(r"^(?:(?:sim|isso|e|era|foi|eu|pra|para|da|de|a|o|minha|ela|ele|me|so) )*(?:aposentadoria|aposentar\w*)(?: (?:sim|mesmo|por idade|so))*$")


def advogado_da_aposentadoria(historico: list[dict[str, Any]] | None, novas: list[str] | None) -> str:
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
