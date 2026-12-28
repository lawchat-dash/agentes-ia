"""O lead pediu para esperar, ou a IA já deixou a conversa à vontade: aí o motor não cobra pergunta, dado nem mídia.

27/12 (Sousa & Costa bb0b8fc7): "Só deixa eu receber o retorno do jurídico, por favor." A IA respondeu certo três vezes
("quando tiver o retorno, seguimos por aqui") e a trava da pergunta no fim mandou refazer as três; na quarta a própria IA pediu
o CPF. Em 10 dias foram 138 despedidas certas refeitas ("Até amanhã!" virou "Você recebeu auxílio-doença na época?").

Aqui só há leitura de texto. Quem decide a resposta é a IA (dono, 20/12: a IA manda, o motor auxilia)."""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from app.cerebro.extrator import normalizar

_PERGUNTA = re.compile(r"[^?.!\n]*\?")
_MARCA = re.compile(r"\[O lead enviou[^\]]*\]")
_DOCUMENTO = re.compile(r"(?i)\[O lead enviou (?:uma imagem|uma foto|o documento|um documento|um arquivo)\b")
# "né?", "tá bom?", "entendeu?" no meio da fala não são pergunta.
_MULETA = re.compile(r"(?i)\b(?:né|ne|tá|ta|tá bom|ta bom|tá certo|viu|entendeu|entende|ok|certo|sabe|beleza|blz|tudo bem|pode ser|combinado)\s*\?")
_FIGURINHA = re.compile(r"(?i)^\s*\[o lead enviou uma figurinha\b[^\]]*\]\s*$")

_VOLTA = (r"(?:quiser\w*|puder\w*|decidi\w*|estiver\w*|voltar\w*|chegar\w*|conseguir\w*|tiver\w*|receber\w*|conversar\w*|terminar\w*|"
          r"confirma\w*|falar\w*|sair\w*|achar\w*|encontrar\w*|mostrar\w*|precisar\w*|mandar\w*|enviar\w*|acalmar\w*|melhorar\w*|"
          r"resolver\w*|entrar em contato|der\b|for (?:melhor|possivel))")
_DIA_DA_SEMANA = r"(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)"
_NESSE_DIA = (r"(?:n[ao] (?:" + _DIA_DA_SEMANA + r"|dia|semana|parte)|amanha|depois|mais tarde|hoje (?:a|de|depois)|quando|assim que|"
              r"outro (?:dia|momento)|em (?:outro|janeiro))")
_RETOMAMOS = (r"(?:retomamos|retomo|continuamos|continuo|seguimos|falamos|conversamos|voltamos|te chamo|volto a te chamar|combinado para)")
# "Peça para ela me mandar um oi" (quem fala não é o dono do caso) e o contrato que a casa está gerando.
_CHAMA_O_DONO = r"\bpe(?:ca|dir|de) (?:para|pra|pro|que)\b(?: \w+){1,5}? (?:mand\w+|cham\w+|fal\w+|escrev\w+|entr\w+)\b"
_EM_FINALIZACAO = (r"\bestamos (?:finalizando|concluindo|gerando|preparando) (?:o )?(?:(?:seu|teu) )?(?:contrato|documento)\b|"
                   r"\b(?:contrato|documento) (?:\w+ ){0,2}(?:em finalizacao|finalizado pela (?:nossa )?equipe)\b")
# O que a IA (ou a equipe) escreve quando deixa a conversa à vontade. Sobre o texto normalizado (sem acento nem pontuação).
_A_VONTADE = re.compile(
    r"\bquando (?:\w+ ){0,4}?" + _VOLTA + r"|\bassim que (?:\w+ ){0,3}?" + _VOLTA
    + r"|\bse (?:voce )?(?:quiser(?:em)?|precisar(?:em)?|mudar de ideia|decidir(?:em)?|surgir(?:em)?)\b|"
    r"\b(?:fico|ficamos|estou|estarei|estamos|sigo) (?:no aguardo|por aqui|a disposicao|a sua disposicao|aguardando)\b|"
    r"\b" + _RETOMAMOS + r"\b(?: \w+){0,5}? " + _NESSE_DIA + r"\b|\b" + _NESSE_DIA + r"(?: feira)?(?: \w+){0,2} " + _RETOMAMOS + r"\b|"
    r"\bate (?:amanha|" + _DIA_DA_SEMANA + r"|logo|mais|breve|o dia|dia|o ano que vem)\b|\bsem pressa\b|\bcom (?:calma|tranquilidade)\b|"
    r"\bfi(?:que|ca) a vontade\b|"
    r"\b(?:boa noite|bom descanso|bom domingo|bom trabalho|boa viagem|boas festas|feliz natal|tchau|se cuida|cuide se|fique bem|um abraco)\b|"
    r"\b(?:bom|otimo) (?:fim|final) de (?:semana|ano)\b|\brespeito (?:a )?(?:sua|seu|que)\b|\bnao vou insistir\b|\bvou encerrar\b|"
    r"\b(?:por|de) nada\b|\bpode (?:me )?(?:chamar|responder|mandar|enviar)\b|\bvou (?:te )?ouvir\b|"
    + _CHAMA_O_DONO + r"|" + _EM_FINALIZACAO + r"|\bequipe (?:ja )?(?:esta com|vai (?:verificar|analisar|avaliar|olhar|ver|retornar|te chamar))\b|\bregistrad[oa]s? (?:os \w+ assuntos )?para a equipe\b")
# A bola está com outra pessoa ou com a casa: não há o que perguntar ao lead, mesmo que ele esteja conversando.
_COM_OUTRA_PESSOA = re.compile(_CHAMA_O_DONO + "|" + _EM_FINALIZACAO)
# "Sem problema 😊" inteiro, para quem pediu desculpa pelo engano ou se despediu.
_FECHO_CURTO = re.compile(r"^(?:sem problemas?|tudo bem|imagina|combinado|certo|beleza|por nada|de nada|entendi|claro|tchau|amem|igualmente|"
                          r"obrigad[oa]|pra voce tambem| )+(?:\w+ ?)?$")

# Só confirma, agradece ou deseja algo bom ("Claro.", "Sim. Obrigado pela atenção.", "Obgdo 🙌", joinha, figurinha).
_SO_ACK = re.compile(
    r"^(?:ok\w{0,2}|okay|okey|ta|to|tah|bom|bem|certo|certinho|tabom|blz|beleza|combinado|entendi|entendido|muit[oa]|obrigad[oa]s?|obg|obgd[oa]?|"
    r"brigad[oa]|agradecid[oa]|agradeco|gratidao|valeu|vlw|joia|show|top|tudo|pode|ser|deixar|fechado|fechou|entao|sim|claro|isso|exato|amem|"
    r"deus|jesus|(?:te |lhe )?abencoe|tmj|ate|amanha|segunda|terca|quarta|quinta|sexta|feira|logo|mais|la|depois|boa|noite|tarde|dia|perfeito|"
    r"otim[oa]|excelente|legal|tranquilo|de|do|da|nada|por|pela|sua|toda|familia|atencao|antemao|voce|vc|vcs|voces|tambem|tbm|e|eh|que|viu|"
    r"imagina|igualmente|pra|para|p|senhora?|doutora?|dra?|mesmo|fico|no|aguardo|aguardando|descanso|bjs?|beijos?|abraco|tenha|uma?|com|desejo|"
    r"feliz|natal|ano|novo|prospero|boas|festas|tchau|thau|nossa|maravilha|s| )+$")
# Conta como está a espera: "já enviei lá", "tô numa reunião", "vou ler com calma e aviso".
_CONTA_A_ESPERA = re.compile(
    r"\b(?:ja )?(?:enviei|mandei|encaminhei|passei|pedi|perguntei|liguei) (?:la|(?:pra|para|pro) (?:ele|ela|eles|o|a|meu|minha))\b|"
    r"\b(?:estou|to|tou) (?:so |aqui )?(?:aguardando|esperando|no aguardo|(?:numa|em|na) reuniao|ocupad\w*|dirigindo|trabalhando|viajando)\b|"
    r"\bainda nao (?:me )?(?:cheg\w+|respond\w+|retorn\w+|deu|falou|consegui)\b|\bt[ei] (?:chamo|aviso|falo|retorno|respondo)\b|"
    r"\baviso (?:si|sim|quando|voces?|vcs?)\b|\bvou (?:ver|ler|olhar|aguardar|esperar|tentar)\b")
_SO_SAUDACAO = re.compile(r"^(?:oi+|ola|opa|bom dia|boa tarde|boa noite|tudo bem|como vai|td bem|e ai| )+$")

# O lead parou por agora: adia, está ocupado, se despede, recusa ou passa para outra pessoa. Só decide junto com a IA, que já
# respondeu sem cobrar: sozinho isto não vira pausa.
_PAROU = re.compile(
    r"\b(?:depois|(?:mais|mas) tarde|amanha|outr[ao] (?:hora|dia|momento)|agora nao|(?:e|eh)? ?nao (?:e|eh) o dia|calma|deixa|vamos deixar|deixamos|"
    + _DIA_DA_SEMANA + r"|semana que vem|(?:mes|ano) que vem|(?:uns|alguns|uhs) dias|recesso|virada|"
    r"volto|voltamos|voltar a (?:falar|conversar)|retorno|retornarei|(?:te|lhe) (?:chamo|aviso|mando|falo|respondo|procuro|ligo)|"
    r"chamo (?:vc|vcs|voce|voces|novamente)|(?:entro|entrarei|entrar|entrara) em contato|falo com|aguard\w*|aguasd\w*|esper\w*|pera ?(?:ai|e|ae)?|"
    r"vou (?:\w+ ){0,3}?(?:ver|olhar|procurar|pegar|buscar|pensar|falar|conversar|perguntar|mostrar|passar|pesquisar|analisar|verificar|"
    r"confirmar|consultar|drumir|dormir|dirigir|descansar|resolver|mandar|enviar|agradecer)|"
    r"tenho que (?:\w+ ){0,3}?(?:ver|olhar|procurar|voltar|confirmar|perguntar)|vo (?:olha|ver|pega)\w*|"
    r"ocupad\w*|garrad\w*|corrid\w*|reuniao|dirigindo|no (?:meu )?trabalho|trabalhando|em servico|sem (?:luz|internet|bateria)|descarreg\w*|"
    r"ainda nao (?:chegou|voltou)|nao (?:vai dar|da agora|posso agora|(?:vou )?(?:mais )?pode[r]? responder|posso responder)|"
    r"quando (?:\w+ ){0,3}?(?:chegar|tiver|ter|puder|sair|voltar|volta|conseguir)|assim (?:que|q)|"
    r"tchau|thau|xau|boa noite|bom descanso|boas festas|feliz natal|ate (?:mais|logo|amanha|breve|o ano)|fi(?:ca|que) com deus|"
    r"a gente (?:vai se falando|se fala|ve isso)|(?:preciso|vou) (?:dar uma saida|sair)|"
    r"nao (?:e mais )?precis\w*|nao quero|nao gosto|nao tenho interesse|nao interessa|sem interesse|nao posso dar|nao vou|desist\w*|"
    r"engano|sem querer|errad[oa]|nao lig\w+|muito obrigad[oa]|obrigad[oa] pela atencao|(?:essas|estas) informacoes|so (?:ele|ela))\b")

# "Só depois do acidente", "depois que saí de lá" contam o passado: não adiam nada.
_DEPOIS_NO_RELATO = re.compile(
    r"\bdepois (?:que\b(?! (?:eu |ela |ele )?(?:chegar|sair|puder|voltar|tiver|conseguir|terminar|falar|conversar|passar))|"
    r"(?:do|da|dos|das|de|desse|dessa|deste|desta|disso|disto)\b(?! (?:almoco|trabalho|servico|expediente|jantar|virada|recesso|natal|ano|"
    r"festas|feriado\w*|carnaval|meio dia|amanha|falar|conversar|ver|ler|pensar)))")
# Pede um dado para agora ("me informe o seu CPF"); com "quando puder" na frase, não é cobrança.
_PEDE_DADO = re.compile(
    r"\b(?:informe|informa|envie|envia|mande|manda|passe|passa|digite|confirme|confirma|diga|diz|preciso|falta)\b.{0,40}\b(?:cpf|rg|cep|nome|"
    r"endereco|rua|bairro|numero|e ?mail|estado civil|nacionalidade|profissao|documentos?|foto|data|mes|ano)\b")
_SEM_PRESSA = re.compile(r"\b(?:quando|assim que|depois|amanha|mais tarde|sem pressa|com calma|" + _DIA_DA_SEMANA + r")\b")

# Voltou ao assunto: dado, documento, aceite de seguir ou o retorno que ele esperava.
_VOLTOU = re.compile(
    r"\b(?:(?:ja )?(?:voltei|cheguei|consegui|conversei|falei com|recebi|resolvi|decidi|achei|peguei)|ja posso|agora (?:sim|posso|da)|pronto|"
    r"(?:estou|to|tou) (?:em casa|livre|de volta|disponivel)|deu certo|"
    r"(?:juridico|advogad[oa]|contador\w*|marido|esposa|mulher|filh[oa]|ele|ela|eles) (?:ja )?(?:respond\w+|liber\w+|autoriz\w+|aprov\w+|concord\w+|"
    r"deixou|retornou|falou|disse|topou|aceitou|chegou)|"
    r"pode (?:seguir|continuar|mandar|fazer|comecar|enviar|prosseguir|ser agora)|podemos|vamos|bora|quero|queria|gostaria|meu cpf|cpf|e ?mail|"
    r"assinei|assinado|nao quero|desist\w*|nao tenho interesse|ajuda|duvida|problema|erro|link|como|quanto|qual|quais|onde|porque|por que|"
    r"me lig\w+|ligar|ligacao|chamada|video)\b")
_DADO = re.compile(r"\d{2,}|\b(?:janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)\b")
_ACEITA = re.compile(r"^(?:(?:ok|ta bom|ta|certo|entendi|perfeito|beleza|blz|bom dia|boa tarde|boa noite|oi) )*(?:sim|pode\w*|quero|claro|aceito|vamos|"
                     r"bora|com certeza|ok|ta bom|tudo bem|beleza|blz|certo|perfeito|podemos|isso)\b")
# A pergunta da casa que convida a seguir ("Posso começar a sua ficha?", "Tudo bem começarmos?"): "ok" a ela é aceite.
_CONVITE_A_SEGUIR = re.compile(
    r"\b(?:posso|podemos|vamos|quer|topa|tudo bem|pode ser|bora)\b.{0,50}\b(?:comec\w+|inici\w+|segui\w*|continu\w+|explic\w+|mostr\w+|ficha|"
    r"formaliz\w+|honorarios|contrato|resumo)\b")
_SO_AGENDA = re.compile(
    r"\bme cham\w+|\bretom\w+|\bte cham\w+|\bcombinado\b|\bmais alguma\b|\balgo mais\b|\bde onde a gente\b|\b" + _DIA_DA_SEMANA + r"\b|\bamanha\b|"
    r"\btudo bem(?: assim)?$|\b(?:esta|ta) bem assim\b|\bpode ser(?: assim)?$|\bmanter assim\b|\btudo certo$|\bencerr\w+\b|\bdeixa\w* por aqui\b|"
    r"\bpor enquanto\b|\b(?:qual|que|em qual|em que) (?:periodo|horario|hora|dia)\b.{0,40}\b(?:fica|melhor|prefere|retom\w+|continu\w+)\b|"
    r"\bdepois\b|\bquando (?:voce |a senhora |o senhor )?(?:puder|decidir|chegar|tiver|quiser)\b|\bpara outro (?:dia|momento)\b")

# Espera pela resposta de OUTRA pessoa. "Estou esperando o advogado" pode ser advogado já no caso (desqualifica) e "esperando a
# perícia" é a situação do pedido: só conta quem diz que VAI esperar, ou pede para esperar, e nunca o INSS, a Justiça ou o médico.
_QUEM = (r"(?:marido|esposa|esposo|mulher|companheir[oa]|namorad[oa]|filh[oa]s?|pai|mae|irma[o]?|irmaos|genro|nora|net[oa]|sobrinh[oa]|"
         r"cunhad[oa]|familia|sogr[oa]|ti[oa]|prim[oa]|amig[oa]|ele|ela|eles)")
_QUEM_DA_EMPRESA = r"(?:juridico|contador\w*|contabilidade|rh|empresa|patrao|patroa|chefe|sindicato|gerente)"
_VOU_ESPERAR = (r"(?:vou|deixa(?: so)? eu|deixe eu|preciso|tenho que|tenho q|prefiro|quero|queria|melhor|posso|so)(?: \w+){0,3}? "
                r"(?:esperar|aguardar|receber|ter|pegar)")
_RETORNO = r"(?:retorno|resposta|aval|parecer|opiniao|posicao|orientacao|autorizacao|liberacao|confirmacao|ok)"
_ESPERA_O_RETORNO = re.compile(r"\b" + _VOU_ESPERAR + r"\b(?: \w+){0,4}? " + _RETORNO + r"\b(?: \w+){0,3}? (?:" + _QUEM + r"|" + _QUEM_DA_EMPRESA + r")\b")
_ESPERA_A_PESSOA = re.compile(r"\b(?:vou|deixa(?: so)? eu|preciso|tenho que|tenho q|prefiro|melhor)(?: \w+){0,2}? (?:esperar|aguardar) (?:(?:o|a|os|as|meu|"
                              r"minha|meus|minhas|pelo|pela|por) ){0,2}(?:" + _QUEM + r"|" + _QUEM_DA_EMPRESA + r")\b")
_ESPERA_DO_CASO = re.compile(r"\b(?:inss|pericia\w*|perit[oa]|juiz\w*|justica|processo|audiencia|medic[oa]|laudo|exame\w*|resultado|cirurgia|consulta|"
                             r"beneficio|governo|caixa)\b")


def _textos(falas: Any) -> list[str]:
    return [str(t) for t in falas or [] if str(t or "").strip()]


def so_confirmou(texto: Any) -> bool:
    """A mensagem inteira só confirma, agradece ou se despede; figurinha e emoji também."""
    bruto = str(texto or "").strip()
    if not bruto or _FIGURINHA.match(bruto):
        return bool(bruto)
    if "?" in bruto or len(bruto) > 90 or bruto.startswith("["):
        return False
    normal = normalizar(bruto)
    return bool(_SO_ACK.match(normal)) if normal else True


def so_saudacao(texto: Any) -> bool:
    normal = normalizar(str(texto or ""))
    return bool(normal) and bool(_SO_SAUDACAO.match(normal))


def _bloco_da_casa(historico: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """O que a casa disse depois da última fala do lead."""
    bloco: list[dict[str, Any]] = []
    for m in reversed(historico or []):
        if m.get("autor") == "lead":
            break
        bloco.insert(0, m)
    return bloco


def pergunta_do_roteiro(texto: Any) -> bool:
    """Tem pergunta que não é só de agenda ("tudo bem?", "te chamo na segunda?")."""
    return any(not _SO_AGENDA.search(q := normalizar(p)) or bool(_CONVITE_A_SEGUIR.search(q) and not re.search(
        r"\b(?:depois|amanha|quando|retom\w+|outro|" + _DIA_DA_SEMANA + r")\b", q)) for p in _PERGUNTA.findall(str(texto or "")))


def a_vontade(texto: Any) -> bool:
    return bool(_A_VONTADE.search(normalizar(str(texto or ""))))


def casa_esperando(historico: list[dict[str, Any]] | None) -> bool:
    """A última resposta da casa deixou a conversa à vontade, sem pergunta do roteiro."""
    texto = " ".join(str(m.get("texto") or "") for m in _bloco_da_casa(historico))
    return a_vontade(texto) and not pergunta_do_roteiro(texto)


def voltou_com_saudacao(historico: list[dict[str, Any]] | None, novas: Any, agora: Any) -> bool:
    """"Bom dia" horas depois do combinado é o lead de volta, não um "ok". Sem a hora das mensagens, não dá para saber."""
    falas = _textos(novas)
    quando = next((m.get("quando") for m in reversed(historico or []) if m.get("quando")), None)
    if not falas or agora is None or quando is None or not all(so_saudacao(f) for f in falas):
        return False
    try:
        return agora - quando >= timedelta(hours=2)
    except TypeError:                                    # uma com fuso e a outra sem
        return False


def _sem_midia(falas: list[str]) -> str:
    """As falas sem a descrição de imagem ou documento, que é texto do sistema."""
    return " ".join(_MARCA.sub(" ", f) for f in falas if not _DOCUMENTO.search(f))


def lead_parou(novas: Any) -> bool:
    """O lead adiou, se despediu, recusou ou está ocupado. Do áudio longo conta só o fim, onde fica o "depois eu te chamo"."""
    palavras = _DEPOIS_NO_RELATO.sub(" ", normalizar(_sem_midia(_textos(novas)))).split()
    return bool(_PAROU.search(" ".join(palavras[-40:])))


def lead_engajado(historico: list[dict[str, Any]] | None, novas: Any) -> bool:
    """O lead está na conversa: perguntou, mandou dado ou documento, ou disse sim ao convite para seguir."""
    falas = _textos(novas)
    if lead_parou(falas):
        return False
    juntas = _MULETA.sub(" ", _sem_midia(falas))
    if "?" in juntas or any(_DOCUMENTO.search(f) for f in falas) or _DADO.search(normalizar(juntas)):
        return True
    convite = any(_CONVITE_A_SEGUIR.search(normalizar(p)) and not re.search(r"\b(?:depois|retom\w+|quando)\b", normalizar(p))
                  for m in _bloco_da_casa(historico) for p in _PERGUNTA.findall(str(m.get("texto") or "")))
    return convite and any(_ACEITA.match(normalizar(f)) for f in falas)


def ia_deixou_a_vontade(mensagens: list[dict[str, Any]] | None, com_midia: bool = False) -> bool:
    """A resposta da IA é uma despedida ou um "fico no aguardo", sem pergunta nenhuma."""
    lista = list(mensagens or [])
    textos = [str(m.get("texto") or "") for m in lista if m.get("tipo") == "texto"]
    if not textos or (len(textos) != len(lista) and not com_midia) or any("?" in t for t in textos):
        return False
    return a_vontade(" ".join(textos))


def nao_cobra(historico: list[dict[str, Any]] | None, novas: Any, mensagens: list[dict[str, Any]] | None) -> bool:
    """A resposta da IA já é a certa sem pergunta: ela deixou o lead à vontade e ele não está no meio do assunto, ou o próximo
    passo é de outra pessoa (o parente que vai chamar, a equipe que está gerando o contrato)."""
    parou = lead_parou(novas)
    textos = [str(m.get("texto") or "") for m in mensagens or [] if m.get("tipo") == "texto"]
    if textos and not any("?" in t for t in textos) and (
            _COM_OUTRA_PESSOA.search(normalizar(" ".join(textos))) or parou and _FECHO_CURTO.match(normalizar(" ".join(textos)))
            or casa_esperando(historico) and all(map(so_confirmou, _textos(novas)))):
        return True
    return ia_deixou_a_vontade(mensagens, com_midia=parou) and not lead_engajado(historico, novas)


def cobra(mensagens: list[dict[str, Any]] | None) -> bool:
    """A resposta cobra quem pediu para esperar: pergunta do roteiro, pedido de dado para agora, áudio ou vídeo."""
    for m in mensagens or []:
        if m.get("tipo") != "texto" or pergunta_do_roteiro(m.get("texto")):
            return True
        frases = [normalizar(f) for f in re.split(r"[.!?\n]+", str(m.get("texto") or ""))]
        if any(_PEDE_DADO.search(f) and not _SEM_PRESSA.search(f) for f in frases):
            return True
    return False


def espera_de_alguem(fala: Any, com_a_empresa: bool = True) -> bool:
    """"Só deixa eu receber o retorno do jurídico", "vou esperar meu marido chegar". com_a_empresa=False (na triagem): só a
    família, porque ali "o jurídico" costuma ser de outro caso."""
    normal = normalizar(str(fala or ""))
    if not normal or len(normal) > 200 or "?" in str(fala or ""):
        return False
    achado = _ESPERA_O_RETORNO.search(normal) or _ESPERA_A_PESSOA.search(normal)
    if not achado or _ESPERA_DO_CASO.search(achado.group(0)):
        return False
    return com_a_empresa or not re.search(r"\b" + _QUEM_DA_EMPRESA + r"\b", achado.group(0))


def pediu_para_esperar(fala: Any) -> bool:
    """A fala do lead pede tempo: outro dia, mais tarde, a resposta de alguém, "quando eu puder"."""
    from app.followup import agente as agente_fu

    texto = str(fala or "")
    return espera_de_alguem(texto) or agente_fu.pediu_outro_dia([texto]) is not None or bool(agente_fu.espera_na_fala(texto))


def traz_assunto(fala: Any) -> bool:
    """A fala nova volta ao assunto: pergunta, dado, documento, aceite ou o retorno que ele esperava."""
    texto = str(fala or "")
    normal = normalizar(texto)
    return "?" in texto or len(texto) > 90 or bool(_MARCA.search(texto) and not _FIGURINHA.match(texto)) \
        or bool(_DADO.search(normal) or _VOLTOU.search(normal))


def _conta_a_espera(fala: str) -> bool:
    return not traz_assunto(fala) and (bool(_CONTA_A_ESPERA.search(normalizar(fala))) or pediu_para_esperar(fala))


def ainda_esperando(historico: list[dict[str, Any]] | None, novas: Any, agora: Any = None) -> bool:
    """O lead pediu para esperar, a casa aceitou e ele ainda não voltou ao assunto: a fala nova só confirma ("Claro.") ou conta
    como está a espera ("Sim. Já enviei lá.")."""
    falas = _textos(novas)
    if not falas or not casa_esperando(historico) or voltou_com_saudacao(historico, falas, agora) \
            or not all(so_confirmou(f) or _conta_a_espera(f) for f in falas):
        return False
    for m in [m for m in reversed(historico or []) if m.get("autor") == "lead"][:6]:
        fala = str(m.get("texto") or "")
        if pediu_para_esperar(fala):
            return True
        if traz_assunto(fala) and not so_confirmou(fala):
            return False
    return False
