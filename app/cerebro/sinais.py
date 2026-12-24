"""Sinais de alerta para a equipe no produto do catálogo (antiga tool "Sistema Notificação" do n8n).

O mecanismo é o mesmo do Auxílio-Acidente: o extrator marca o sinal pelas palavras do lead, o auditor confere,
o turno tira a IA da conversa e o gatilho "sinal:x" vira aviso à equipe (automações e "Avisos à equipe").
A exceção é "analise_humana": depende das regras do roteiro do papel, que só o agente lê; por isso é o agente
quem marca, no campo "notificacao" da saída.

Correspondência com os valores do n8n: videochamada = quer_videochamada, leadquerreceberaudio = quer_audio,
naosabeler = nao_sabe_ler, clienteantigo = cliente_antigo, outrobeneficio = outro_beneficio,
dificuldadenaassinatura = dificuldade_assinatura, muitasobjeções = muitas_objecoes, analisehumana = analise_humana,
fotodocontrato = foto_contrato, enderecosemfalar = endereco_sem_falar, contratomanual = contrato_manual.
Os três últimos só valem nos papéis do contrato (os que têm a ação zapsign: contratos e assinatura), ver `do_papel`.
Sem par no n8n (auditoria dos tickets, cat. 18): atendimento_presencial (quer ir ao escritório), ligacao_telefonica
(pede uma ligação), parceria_comercial (proposta comercial: não é lead de benefício) e deficiencia_auditiva (não ouve
áudio). Este último avisa a equipe sem tirar a IA: a conversa segue só por texto (SEM_PAUSA).
desqualificado e periododegraca não são aviso de sinal: são troca de etapa (gatilho etapa:<papel>).

A dificuldade na assinatura também nasce no fluxo do contrato (app/acoes.py, _dificuldade_na_assinatura): o lead diz
que assinou e a ZapSign mostra que ele abriu o link e não concluiu.
"""

from __future__ import annotations

import re
from typing import Any

# Marcados pelo extrator (gatilho literal nas palavras do lead).
DO_EXTRATOR = ("quer_videochamada", "quer_audio", "nao_sabe_ler", "cliente_antigo", "outro_beneficio",
               "dificuldade_assinatura", "muitas_objecoes", "foto_contrato", "endereco_sem_falar", "contrato_manual",
               "atendimento_presencial", "ligacao_telefonica", "deficiencia_auditiva")
# Só fazem sentido onde há contrato em andamento (papéis com a ação zapsign): fora dali o turno descarta.
SO_NO_CONTRATO = ("foto_contrato", "endereco_sem_falar", "contrato_manual", "dificuldade_assinatura")
# Avisam a equipe sem tirar a IA da conversa: ela segue, com a orientação abaixo (e sem áudio, no caso da surdez).
# BPC Idoso P17 (conversas reais): quem fala por um grupo (projeto social, igreja, CRAS) era tratado como parceria ou
# tinha as rendas de várias pessoas somadas; a equipe é avisada e a IA começa por uma pessoa. AA P32: violência contada
# pelo lead avisa a equipe sem pausar (o motor marca, turno._VIOLENCIA).
# C02 e Acidente A04: 2 áudios seguidos que não deu para ouvir avisam a equipe (alguém ouve no chat) sem tirar a IA.
# Não sabe ler: desde 14/12 (dono) a IA sai da conversa sem mandar nada ao lead (turno.py); antes seguia por texto.
# Dono (14/12): "mais de um beneficiário", "lead fala por um grupo", "lead contou uma violência", "áudios que não deu
# para ouvir", "assunto trabalhista" e "contato comercial" saíram (sem aviso nem sinal). Ficam só as proteções da conversa: o contrato só de quem está em foco e o acolhimento com o 190/180.
# 14/12 (matriz dos avisos): dificuldade na assinatura pausava a IA e valia até no SDR; agora só no contrato e a IA
# segue ajudando (como o aviso diz e como o caminho da ZapSign em app/acoes.py já fazia).
SEM_PAUSA = ("deficiencia_auditiva", "muitas_objecoes", "atendimento_presencial", "dificuldade_assinatura")
ORIENTACAO_SEM_PAUSA = {
    "deficiencia_auditiva": ("O lead tem deficiência auditiva: converse só por texto, com frases claras; nunca mande "
                             "áudio nem peça para ele ouvir algo."),
    # Objeção insistente: a equipe é avisada e acompanha, mas a IA não sai da conversa (o lead segue sendo atendido).
    # Quer ir ao escritório: o atendimento inicial é pelo WhatsApp; a equipe fica sabendo e a IA segue.
    "atendimento_presencial": ("O lead quer atendimento presencial: acolha e mostre a vantagem de seguir por aqui (é mais "
                               "rápido, sem fila nem deslocamento, e a gente conduz tudo por mensagem, do começo ao fim), "
                               "mande o que houver nos DADOS DO ESCRITÓRIO (endereço, OAB) para ele ver que somos reais e "
                               # 20/12 (Paloma 6e958e08): "sem ver vocês, sem condição" e na mesma resposta os honorários.
                               "termine perguntando se ele topa seguir por aqui. Nesta resposta trate só disso: não mande "
                               "áudio nem explicação da próxima etapa e não peça dado. Não prometa visita nem chamar a "
                               "equipe."),
    # Pediu áudio e o produto tem o áudio gravado da objeção "Pede áudio": a IA manda esse áudio e segue (sem pausar).
    "quer_audio": ("O lead pediu áudio: mande, sem texto antes, o link de áudio da objeção sobre pedido de áudio (se ainda "
                   "não estiver no histórico) e, na mesma resposta, siga a etapa. Nesta conversa, sempre que a etapa tiver "
                   "um áudio para o momento, prefira mandá-lo. Não prometa que a equipe vai mandar áudio."),
    # 20/12 (lead 53d63fca): "não diga que vai passar para a equipe" desfazia o limite da REGRA_ASSINATURA; foram 4
    # queixas do mesmo campo que não preenchia e 4 respostas iguais.
    "dificuldade_assinatura": ("O lead não está conseguindo assinar: explique o passo a passo em frases curtas (abrir o "
                               "link, conferir os dados, assinar com o dedo na tela e tocar em finalizar) e, se ele "
                               "pedir, mande o link de novo. Se ele desistiu por achar difícil, acolha e ofereça ajuda uma "
                               "vez, passo a passo por aqui ou com alguém da família; se ele repetir que não quer, respeite. "
                               "Se ele já tentou com a sua orientação e continua travado, marque notificacao analise_humana."),
    "muitas_objecoes": ("O lead está resistente: responda a dúvida com calma, em 1 ou 2 frases, sem pressionar, e siga o "
                        "roteiro da etapa, sem prometer retorno da equipe."),
}
_URL = re.compile(r"https?://\S+", re.I)


def tem_audio_de_pedido(conhecimento: dict[str, Any] | None) -> bool:
    """O produto tem o áudio gravado da objeção "pede áudio / quer ouvir a voz" (marcador já trocado pelo link na
    ativação)? Então "manda um áudio" não precisa pausar: a IA responde com a voz do escritório. O pipeline já manda a
    resposta pronta em "_tem_audio_de_pedido" (com a base ligada, as objeções nem sempre vêm no conhecimento do turno)."""
    if "_tem_audio_de_pedido" in (conhecimento or {}):
        return bool(conhecimento["_tem_audio_de_pedido"])
    for o in (conhecimento or {}).get("objecoes") or []:
        titulo = f"{o.get('objecao') or ''} {o.get('titulo') or ''}".lower()
        if re.search(r"[áa]udio|\bvoz\b", titulo) and _URL.search(o.get("resposta") or ""):
            return True
    return False


# Marcados pelo agente do papel (dependem do roteiro).
DO_AGENTE = ("analise_humana",)
# Marcados pelo próprio motor (turno), nunca pelo extrator nem pelo agente: só avisam a equipe (SEM_PAUSA). BPC P18/P22:
# mais de uma pessoa que pode receber na mesma conversa (fato outros_beneficiarios).
# Assunto trabalhista (rescisão, FGTS, demissão): a base da Maternidade manda responder "Deixei registrado esse assunto
# para o escritório ver"; o motor avisa a equipe sem pausar (uma vez por conversa), e a frase passa a ser verdade.
# Ofensa, ameaça ou acusação de golpe na assinatura (14/12, turno.ofensa_na_assinatura): pausa a IA e avisa a equipe.
# Lead hostil (dono, 20/12, turno.lead_hostil): xingamento ou ameaça em qualquer etapa pausa a IA e avisa a equipe.
DO_MOTOR: tuple[str, ...] = ("ofensa_na_assinatura", "lead_hostil")
SINAIS = DO_EXTRATOR + DO_AGENTE + DO_MOTOR
# Havendo mais de um, a videochamada vem primeiro (prioridade máxima no n8n); o resto segue a ordem em que veio.
PRIORIDADE = ("quer_videochamada",)


def ordenar(sinais: list[str]) -> list[str]:
    """Videochamada na frente (é dela a mensagem ao lead); os outros na ordem em que apareceram, sem repetir."""
    unicos = list(dict.fromkeys(sinais))
    return [s for s in PRIORIDADE if s in unicos] + [s for s in unicos if s not in PRIORIDADE]


# 20/12 (Paloma c51f6233, "pedir a conversão para B92"): o Desqualificado não tem a ferramenta de notificação e o pedido de
# outro benefício sumia sem a equipe saber. É o único sinal que vale lá.
NO_DESQUALIFICADO = ("outro_beneficio",)


def do_papel(sinais: tuple[str, ...], ferramentas: dict[str, Any]) -> tuple[str, ...]:
    """Sinais que um papel do catálogo pode disparar: nenhum sem a ferramenta de notificação; os do contrato só no papel
    com a ação zapsign (contratos, assinatura)."""
    if not ferramentas.get("notificacao"):
        return ()
    contrato = "zapsign" in (ferramentas.get("acoes") or [])
    return tuple(s for s in sinais if (contrato or s not in SO_NO_CONTRATO) and s not in DO_MOTOR)


# Descrição de cada sinal para o extrator, com os 'NÃO é' do prompt do n8n. Editável por produto no painel do super
# admin (config.catalogo.regras_sistema["notificacao_<sinal>"]); "{conversa}" vira o benefício em conversa.
DESCRICAO_DOS_SINAIS = {
    "quer_videochamada": "pede chamada de vídeo ou reunião online (vídeo, Zoom, Meet, \"te ver por chamada\", \"marcar uma reunião por vídeo\"). NÃO é: \"deixa eu ver\", "
                         "\"ver com a esposa\", \"quero conversar\", pedido de áudio, querer ver a atendente ou alguém "
                         "da equipe por interesse pessoal (elogio, cantada).",
    "quer_audio": "pede áudio ou voz (\"manda um áudio\", \"prefiro voz\", \"explica em áudio\"). NÃO é: \"ouvi falar\", "
                  "\"quero ouvir como funciona\", só ter mandado áudios, \"posso mandar áudio?\", \"pode ser por áudio?\" (é ELE "
                  "querendo falar por áudio: responda que pode mandar, sem mandar áudio); recado para outra pessoa ou áudio mandado "
                  "por engano (\"fala pra ela mandar um áudio pra mim\", \"desculpa, mandei errado\").",
    # Maternidade A18 e Acidente A08 (conversas reais): vista ruim, letra miúda e quem lê para o lead também contam.
    "nao_sabe_ler": "diz que não sabe ler, lê com dificuldade ou não enxerga bem para ler (\"minha vista é ruim\", "
                    "\"letra miúda\", \"tenho catarata e não consigo ler\", \"pouco sei ler\", \"demoro muito pra ler\", "
                    "\"quem lê pra mim é meu filho\", \"só ouço no viva voz\", \"mal sei ler\", \"leio muito mal\", \"só sei "
                    "assinar meu nome\", \"não conheço as letras\", \"não entendo o que tá escrito\", \"minha neta que lê "
                    "pra mim\", \"estou sem óculos e não consigo ler\", \"se não mandar áudio eu não respondo\"; \"nunca fui à escola\" ou \"não tive estudo\" só junto de pedir áudio ou dizer que não lê). NÃO é: \"não li ainda\", \"não entendi\", \"não consigo ler agora\" (está ocupado, "
                    "dirigindo), arquivo que não abriu; OUTRA pessoa que não sabe ler (\"meu filho ainda não sabe ler\", "
                    "\"minha mãe é analfabeta\", \"o laudo diz que ele não lê\"): isso é fato do caso, não marque.",
    # BPC P09 (conversas reais): troca de número, boleto de honorários e "vocês ficaram de ver" eram de cliente antigo
    # e passavam; "fiz a perícia ontem" de um lead novo (pedido feito por ele no INSS) era marcado como cliente antigo.
    "cliente_antigo": "afirma vínculo com ESTE escritório (\"já sou cliente de vocês\", \"vocês já cuidam do meu processo\", "
                      "\"já fui aí no escritório\", \"te entreguei os papéis\", \"vocês já deram entrada?\", \"alguma novidade do "
                      "meu processo?\", \"esse WhatsApp é da doutora X, eu converso por aqui\"; troca de número: \"mudei de "
                      "número\", \"esse é meu número novo\", \"estava falando no outro número\", \"mandei mensagem no outro número sobre a perícia e ninguém respondeu\", \"só pra salvar meu "
                      "número\"; boleto ou comprovante de honorários; \"recebi o documento que vocês mandaram\"; \"vocês "
                      "ficaram de ver pra mim\"). Perícia, resultado ou \"quando cai\" só contam ligados a ESTE escritório "
                      "(\"vocês\", \"meu processo com vocês\"). NÃO é: pedido feito pelo próprio lead no INSS sem o "
                      "escritório; \"já falei com outro escritório\"; \"tenho advogado\", \"meu advogado disse\", processo em "
                      "OUTRO lugar.",
    # BPC P08/P27 (conversas reais): "aposentar meu filho", "auxílio do autista" é o próprio BPC com outro nome.
    "outro_beneficio": "pede um benefício diferente do que está em conversa{conversa}. NÃO é: menção genérica a INSS "
                       "ou benefício, nem contar que recebe ou recebeu outro, nem a frase pronta do anúncio (\"Quero "
                       "falar com um especialista em X\", com ou sem código), sozinha; vale o que o lead contar depois; "
                       "nem chamar o BPC de aposentadoria, auxílio, pensão, loas ou BSP ao falar de criança ou PcD que "
                       "nunca trabalhou (\"aposentar meu filho\", \"auxílio do autista\"). Também conta: pedir a revisão ou a "
                       "conversão de outro benefício que já recebe (\"converter o B32 em B92\") e, já recusado neste, "
                       "perguntar se tem direito a outro.",
    "dificuldade_assinatura": "problema no ato de assinar (\"link não abre\", \"não consigo assinar\", \"deu erro na "
                              "assinatura\", a tela não deixa preencher um campo), inclusive quem desiste porque achou "
                              "difícil (\"é muito difícil, cancela\"). NÃO é: dúvida geral sobre o contrato.",
    "muitas_objecoes": "resistência repetida 3 ou mais vezes que trava o avanço (inclui a mesma pergunta repetida 3 ou "
                       "mais vezes depois de respondida). NÃO é: uma objeção ou dúvida isolada; reclamar que a atendente "
                       "repetiu a pergunta (\"já te falei\", \"já respondi\", \"como eu disse\") NÃO é objeção.",
    "foto_contrato": "(só na fase do contrato): manda foto, print ou arquivo do contrato (ou de uma página dele), ou diz "
                     "que acabou de mandar. NÃO é: selfie, documento pessoal (RG, CNH), laudo, comprovante, só falar do contrato.",
    "endereco_sem_falar": "(só na fase do contrato): recusa passar o endereço, desvia sem informar ou questiona o motivo "
                          "sem fornecer. NÃO é: já informou (mesmo incompleto), pediu tempo para procurar, ainda não foi pedido.",
    # BPC Autismo P20 (conversas reais): "sou a mãe dele, eu que assino" pausava o lead como contrato manual.
    "contrato_manual": "(só na fase do contrato): pede contrato físico; quem assina NÃO é pai, mãe ou tutor com guarda "
                       "(avó ou tia sem guarda, procurador); beneficiário adulto com curador ou que não consegue assinar; "
                       "quem assina tem menos de 18 anos; não consegue assinatura digital de jeito nenhum. NÃO é: mãe ou "
                       "pai assinando pelo filho menor; CPF da criança ainda não emitido (fica pendente); dificuldade "
                       "pontual com o link (isso é dificuldade_assinatura).",
    "atendimento_presencial": "quer ir pessoalmente ao escritório, ser atendido presencialmente ou marcar uma reunião lá "
                              "(\"posso ir aí?\", \"prefiro ir pessoalmente\", \"quero marcar uma reunião no escritório\", "
                              "\"quero conversar com o advogado pessoalmente\"); inclui preferir passar o CPF, os documentos ou "
                              "assinar o contrato pessoalmente (\"prefiro passar o CPF aí no escritório\", \"levo os documentos "
                              "aí\"). NÃO é: só perguntar onde fica o escritório ou o endereço dele.",
    "ligacao_telefonica": "pede uma ligação de telefone (\"me liga\", \"pode me ligar?\", \"prefiro por telefone\", \"vou "
                          "ligar\", \"posso ligar nesse número?\", \"liguei e ninguém atendeu\"). "
                          "NÃO é: chamada de vídeo (isso é quer_videochamada), pedido de áudio, passar o número para o contrato.",
    "deficiencia_auditiva": "diz que é surdo, tem deficiência auditiva ou não consegue ouvir áudio (\"sou surda\", "
                            "\"sou sudra\", \"sou surda muda\", \"falo libras\", \"não escuto áudio\", \"tenho problema de "
                            "audição\"). NÃO é: estar sem fone, em lugar barulhento, não poder ouvir agora; o filho ou o "
                            "beneficiário ser surdo ou usar aparelho (\"ela não escuta\"), que é a condição de saúde dele.",
}


def guia_do_extrator(beneficio: str | None = None, descricoes: dict[str, str] | None = None) -> str:
    """Regras de cada sinal para o extrator, com os 'NÃO é' do prompt do n8n. Na dúvida, não marque.

    `descricoes` troca a descrição de um sinal (texto editado no painel); o que não vier vale o padrão."""
    conversa = f" ({beneficio})" if beneficio else ""
    descricoes = descricoes or {}
    linhas = ["Sinais (marque só com gatilho literal e explícito nas palavras do lead; na dúvida, não marque):"]
    for sinal, padrao in DESCRICAO_DOS_SINAIS.items():
        texto = " ".join(str(descricoes.get(sinal) or "").split()) or padrao
        separador = " " if texto.startswith("(") else ": "
        linhas.append(f"- {sinal}{separador}{texto.replace('{conversa}', conversa)}")
    linhas.append("Não marcam nada: endereço ou \"onde fica o escritório\", preço, prazo, \"como funciona\", "
                  "saudações e confirmações (\"ok\", \"blz\", \"sim\").")
    return "\n".join(linhas)


# Ajustes do auditor para o catálogo (mesmo formato de auditor.PARTES).
PARTES_DO_AUDITOR: dict[str, tuple[str, str, str, str, str, str]] = {
    "muitas_objecoes": (
        "LEAD COM MUITAS OBJEÇÕES", "uma pessoa contorna a resistência",
        "resistência repetida 3 ou mais vezes que trava o avanço (medo de golpe, desconfiança, honorários, 'vou pensar', "
        "família, documentos); OU a mesma pergunta repetida 3 ou mais vezes depois de respondida",
        "uma objeção ou dúvida isolada; perguntas normais de interesse; já aceitou seguir; reclamar que a atendente "
        "repetiu a pergunta ('já te falei', 'já respondi', 'como eu disse') NÃO é objeção",
        'Sem discutir nem pressionar; medo de golpe: segurança sem exagero. Tom: "Entendo suas dúvidas! Vou pedir para um '
        'especialista da nossa equipe falar com você e esclarecer tudo direitinho, pode ser?"',
        "Responda à dúvida e siga."),
}


def partes_do_auditor(beneficio: str | None = None) -> dict[str, tuple[str, str, str, str, str, str]]:
    """Ajustes do auditor para o catálogo, com o benefício do produto no outro_beneficio (o texto do Auxílio-Acidente
    traz um exemplo fixo de auxílio-acidente). Sem benefício conhecido, só vale o que o histórico deixar claro."""
    if beneficio:
        valido = (f"benefício em conversa: {beneficio}. O lead pede um benefício DIFERENTE desse (outro nome de benefício "
                  "do INSS, não o mesmo com outro nome); diz que quer outro; pede a revisão ou conversão de outro benefício que "
                  "já recebe; já recusado neste, pergunta se tem direito a outro")
    else:
        valido = ("o benefício em conversa não veio do sistema: só vale quando o histórico deixa claro qual benefício era "
                  "tratado e o lead pede um DIFERENTE dele; diz que quer outro. Sem isso claro, é inválido")
    return {**PARTES_DO_AUDITOR, "outro_beneficio": (
        "LEAD REQUER CONVERSA DE OUTRO BENEFÍCIO", "chama o especialista desse benefício", valido,
        "é o mesmo benefício em conversa, ou o mesmo com outro nome (\"aposentar meu filho\", \"auxílio do autista\" "
        "num caso de BPC); dúvida sobre o próprio benefício em conversa (prazo, valor, documentos); dúvida genérica; só "
        "comentou que recebe ou recebeu outro",
        'Pode citar o benefício; não diga se tem direito. Tom: "Entendi! Vou solicitar para a nossa equipe responsável '
        'por esse benefício para entender melhor o seu caso, combinado?"',
        "Retome o benefício que estava em conversa.")}


# ---------------------------------------------------------------------------- link da conversa no aviso
_HOST = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
_SESSAO = re.compile(r"^[A-Za-z0-9-]{1,80}$")


def dominio_do_escritorio(config_escritorio: dict[str, Any] | None) -> str | None:
    """Endereço da Helena do escritório (config 'dominio_helena'): 'advmidia', 'advmidia.wts.chat' ou a URL inteira."""
    # Sem domínio cadastrado: o da LawChat (dono, 18/12: "coloque o link original, advmidia"; no n8n era fixo).
    import os
    bruto = str((config_escritorio or {}).get("dominio_helena")
                or os.environ.get("AGENTESIA_HELENA_DOMINIO_PADRAO", "advmidia")).strip().lower()
    bruto = re.sub(r"^https?://", "", bruto).split("/", 1)[0].strip(".")
    if not bruto:
        return None
    host = bruto if "." in bruto else f"{bruto}.wts.chat"
    return host if _HOST.match(host) else None


def link_da_conversa(config_escritorio: dict[str, Any] | None, id_sessao: str | None) -> str | None:
    """Link que abre a conversa do lead na Helena do próprio escritório (no n8n era fixo em advmidia.wts.chat).

    Sem domínio cadastrado ou sem sessão, devolve None e o marcador {{link_conversa}} some do aviso."""
    host = dominio_do_escritorio(config_escritorio)
    sessao = str(id_sessao or "").strip()
    if not host or not _SESSAO.match(sessao):
        return None
    return f"https://{host}/redirect?type=SESSION&id={sessao}"
