"""Relatório de atendimento: os pontos. O catálogo dos tipos e o que dá para achar só pelos horários e etapas, sem IA.

Três lados, os que o dono pediu:
  equipe       onde uma pessoa do escritório podia ter feito contato;
  supervisao   onde faltou alguém acompanhar a IA;
  ia           onde a IA pode melhorar.
Cada ponto aponta o lead, a hora e as mensagens que o provam. Cada lead sem contato aparece UMA vez, no caso mais sério: a mesma
falta de resposta não vira três pontos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.gestao import atendimento_calculo as calculo
from app.gestao.atendimento_calculo import DEMORA_MIN, PARADO, minutos_uteis, prazo, quando
from app.gestao.atendimento_dados import CHAMADOS, Conversa, DadosDaConta, Mensagem

LADOS = {"equipe": "Onde a equipe pode ganhar mais contratos", "supervisao": "Onde faltou acompanhar a IA",
         "ia": "Onde a IA pode melhorar"}


@dataclass(frozen=True)
class Tipo:
    lado: str
    titulo: str
    explica: str               # por que importa, em uma ou duas frases
    fazer: str                 # o que fazer a partir de agora
    causa: str = ""            # o nome da mesma causa nos erros registrados pelas auditorias (Placar)


TIPOS: dict[str, Tipo] = {
    "contrato_sem_contato": Tipo("equipe", "Contrato enviado e nenhum contato da equipe",
        "Quem recebeu o contrato já aceitou a proposta: é o lead mais perto de fechar.",
        "Chamar em até 24 horas quem recebeu o contrato e não assinou, por ligação ou áudio."),
    "proposta_sem_contato": Tipo("equipe", "Parou na proposta e a equipe não entrou",
        "São leads qualificados que ouviram a proposta e pararam de responder. Na conversa não aparece contato de uma pessoa do escritório.",
        "Abrir a etapa Proposta uma vez por dia e chamar quem parou há mais de 24 horas."),
    "equipe_sem_resposta": Tipo("equipe", "O lead respondeu à equipe e ficou esperando",
        "A equipe já estava na conversa, o lead escreveu de novo e a mensagem dele ficou por último.",
        "Antes de fechar o dia, conferir as conversas em que a última mensagem é do lead."),
    "sem_continuidade": Tipo("equipe", "Contato começado e não terminado",
        "A equipe chamou, o lead mostrou interesse e a conversa não seguiu.",
        "Anotar quem ficou com cada lead e o dia de voltar a falar com ele."),
    "hora_de_ligar": Tipo("equipe", "Hora boa para uma ligação",
        "O lead mostrou interesse ou insegurança em um ponto que uma conversa de voz resolve melhor.",
        "Ligar ou mandar áudio quando o lead falar em golpe, valor ou família."),
    "duvida_da_equipe": Tipo("equipe", "A equipe respondeu, mas a dúvida ficou",
        "O lead perguntou uma coisa e recebeu outra.",
        "Responder primeiro a pergunta do lead e só depois pedir documento ou dado."),
    "tom_da_mensagem": Tipo("equipe", "Mensagem que pode afastar o lead",
        "O texto soa como cobrança ou é igual para todo mundo.",
        "Trocar a cobrança por uma pergunta simples sobre o caso do lead."),
    "aviso_automatico": Tipo("equipe", "Mensagem automática na hora errada",
        "Uma mensagem pronta cobrou o que o lead já tinha explicado ou enviado.",
        "Rever as mensagens automáticas e tirar do envio quem já está falando com a equipe."),
    "outro_beneficio": Tipo("equipe", "Pediu outro benefício e ficou sem caminho",
        "O caso do anúncio não servia, mas o lead trouxe outro assunto que o escritório pode atender.",
        "Combinar quem cuida de cada assunto fora do anúncio e chamar esses leads no mesmo dia."),
    "equipe_demorou": Tipo("equipe", "Resposta da equipe levou mais de 2 horas",
        "Só conta o horário de expediente. Enquanto espera, o lead pode procurar outro escritório.",
        "Combinar quem responde em cada parte do dia."),
    "cliente_sem_resposta": Tipo("equipe", "Quem já é cliente escreveu e não teve resposta",
        "São pessoas que já assinaram e continuam escrevendo no mesmo número.",
        "Responder ou passar o contato do setor certo. Cliente bem atendido indica outros."),

    "chamado_sem_resposta": Tipo("supervisao", "A IA chamou a equipe e ninguém assumiu",
        "Quando o caso pede uma pessoa, a IA avisa a equipe. Se ninguém assume, o lead fica esperando.",
        "Olhar os chamados da IA no começo e no fim do expediente e assumir todos."),
    "ia_desligada": Tipo("supervisao", "IA desligada e lead sem ninguém",
        "A IA foi desligada nessas conversas. O lead escreveu depois e não teve resposta.",
        "Ao desligar a IA, seguir com o lead até o fim. Se não for continuar, ligar a IA de novo."),
    "ia_travou": Tipo("supervisao", "A conversa com a IA travou e ninguém entrou",
        "O lead repetiu, reclamou ou não foi entendido, e nenhuma pessoa entrou na conversa.",
        "Acompanhar as conversas ao vivo e entrar quando o lead repetir a mesma coisa."),
    "chamado_demorou": Tipo("supervisao", "A IA chamou a equipe e a resposta demorou",
        "O lead precisava de uma pessoa e esperou mais de 2 horas de expediente.",
        "Responder ao chamado da IA em até 1 hora, nem que seja para marcar um horário."),

    "ignorou_duvida": Tipo("ia", "Dúvida do lead sem resposta clara",
        "O lead perguntou e a IA seguiu com o roteiro.",
        "Fazer a IA responder a dúvida antes da próxima pergunta.", "Ignorou o que o lead perguntou"),
    "repetiu_pergunta": Tipo("ia", "Perguntou o que o lead já tinha dito",
        "O lead precisou contar a mesma coisa duas vezes.",
        "Fazer a IA usar o que o lead já contou e só confirmar quando houver dúvida.", "Perguntou o que o lead já tinha dito"),
    "entendeu_errado": Tipo("ia", "Entendeu errado o que o lead disse",
        "A resposta não combinou com o que o lead contou.",
        "Fazer a IA conferir com o lead quando a mensagem ou o áudio não estiver claro.", "Inventou ou entendeu errado"),
    "qualificacao": Tipo("ia", "Avaliação do caso que precisa de ajuste",
        "A IA seguiu com quem não se qualificava ou dispensou quem podia se qualificar.",
        "Rever a regra usada nesses casos e chamar de novo os leads que podiam seguir.", "Qualificação errada"),
    "insistiu": Tipo("ia", "Insistiu com quem pediu um tempo",
        "O lead pediu para falar depois, recusou ou se despediu, e a IA continuou chamando.",
        "Fazer a IA respeitar o dia e a hora que o lead combinou.", "Insistiu com quem pediu tempo, recusou ou se despediu"),
    "travou_contrato": Tipo("ia", "Travou nos dados ou na assinatura",
        "O lead queria seguir e esbarrou em um passo do contrato.",
        "Deixar esse passo mais simples e chamar a equipe na primeira dificuldade.", "Travou no contrato ou na assinatura"),
    "fala_solta": Tipo("ia", "Resposta solta ou mecânica",
        "A resposta não continuou a conversa ou soou automática.",
        "Terminar cada resposta com o próximo passo do caso.", "Resposta solta ou fala de robô"),
    "lembrete": Tipo("ia", "Lembrete que não combinou com a conversa",
        "A mensagem para retomar o contato não tinha ligação com o que o lead disse por último.",
        "Escrever o lembrete a partir da última fala do lead.", "Follow-up pulou a pergunta pendente"),
    "abertura": Tipo("ia", "Começo de conversa com falha",
        "A apresentação saiu repetida ou sem o nome.",
        "Ajustar a primeira mensagem.", "Abertura sem nome ou repetida"),
    "nome_trocado": Tipo("ia", "Nome do lead trocado",
        "Chamar a pessoa pelo nome errado quebra a confiança.",
        "Conferir de onde a IA tira o nome do lead.", "Nome trocado"),
    "agente_errado": Tipo("ia", "Lead no atendimento errado",
        "O lead procurou um assunto e caiu no atendimento de outro.",
        "Levar cada assunto direto para o atendimento certo.", "Lead caiu no agente errado"),
}
DO_LADO = {lado: [t for t, x in TIPOS.items() if x.lado == lado] for lado in LADOS}
POR_CAUSA = {x.causa: t for t, x in TIPOS.items() if x.causa}
# Dizem a mesma coisa que os horários já provaram (faltou uma pessoa): entram como detalhe do ponto medido. Os outros são outro assunto.
FALTOU_PESSOA = {"contrato_sem_contato", "proposta_sem_contato", "equipe_sem_resposta", "sem_continuidade", "hora_de_ligar", "equipe_demorou",
                 "cliente_sem_resposta", "chamado_sem_resposta", "ia_desligada", "ia_travou", "chamado_demorou"}

BONS = {"acolheu": "Acolhimento", "tirou_duvida": "Dúvida bem respondida", "conduziu": "Do primeiro contato ao contrato",
        "retomou": "Lead que voltou", "equipe_destravou": "A equipe entrou na hora certa"}

# Por que um lead qualificado ainda não fechou (só com a leitura das conversas).
MOTIVOS = {
    "tempo": "Pediu um tempo ou estava ocupado", "documentos": "Parou por causa de documento ou laudo",
    "honorarios": "Ficou em dúvida com os honorários", "quanto_recebe": "Queria saber quanto vai receber",
    "desconfianca": "Teve medo de golpe ou quis conferir o escritório", "presencial": "Queria falar por telefone ou pessoalmente",
    "terceiro": "Quis ouvir a família ou outro advogado", "assinatura": "Teve dificuldade para abrir ou assinar o contrato",
    "equipe": "Estava esperando a equipe", "ia": "A conversa com a IA travou", "sumiu": "Parou de responder sem dizer o motivo",
    "outro": "Outro motivo",
}
ETAPA = {"sdr": "Qualificação", "closer": "Proposta", "analise": "Análise da equipe", "contratos": "Contrato", "assinatura": "Assinatura",
         "assinado": "Assinado", "nao_assinou": "Não assinou", "desqualificado": "Não qualificado"}

# Sugestão de mensagem quando a conversa não foi lida. Sem o nome: o do contato às vezes é apelido ou nome de outra pessoa.
MENSAGEM = {
    "contrato_sem_contato": "Oi, tudo bem? Aqui é da equipe do escritório. Vi que o contrato chegou para você e ainda falta assinar. Ficou alguma "
                            "dúvida? Se preferir, posso te ligar.",
    "proposta_sem_contato": "Oi, tudo bem? Aqui é da equipe do escritório. Estava olhando o seu caso e quero saber se ficou alguma dúvida sobre a "
                            "proposta. Posso te explicar por áudio?",
    "chamado_sem_resposta": "Oi, tudo bem? Aqui é da equipe do escritório. Vi a sua mensagem e vou seguir com você por aqui. Qual é o melhor horário "
                            "para a gente se falar?",
    "equipe_sem_resposta": "Oi, tudo bem? Desculpe a demora. Vi a sua última mensagem e quero te ajudar. Podemos continuar de onde paramos?",
    "ia_desligada": "Oi, tudo bem? Desculpe a demora. Aqui é da equipe do escritório. Vi a sua mensagem e quero te ajudar. Podemos conversar agora?",
}
# Avisos em que a IA segue na conversa: só contam se o lead não assinou e ninguém da equipe falou com ele.
_AVISO_SEM_PAUSA = {"sinal_dificuldade_assinatura", "sinal_atendimento_presencial", "sinal_quer_videochamada", "sinal_ligacao_telefonica"}
JA_CLIENTE = re.compile(r"^(?:ia\s+)?cliente\b", re.I)           # o escritório anota no contato quem já fechou


def ponto(tipo: str, c: Conversa, em: datetime, msgs: list[Mensagem | None], o_que: str, *, peso: str = "medio", uteis: int = 0,
          aberto: bool = False, origem: str = "medido", **extra: Any) -> dict[str, Any]:
    """`curto` é o que sobra do texto quando a leitura já conta o caso: o título do grupo e a hora ao lado do nome dizem o resto."""
    return {"tipo": tipo, "lado": TIPOS[tipo].lado, "lead": c.id, "em": em.isoformat(), "mensagens": [m.id for m in msgs if m],
            "o_que_houve": o_que, "peso": peso, "uteis": uteis, "aberto": aberto, "origem": origem, **extra}


def _chamados(c: Conversa, ini: datetime, fim: datetime, agora: datetime) -> list[tuple[int, dict[str, Any]]]:
    saida = []
    for i, x in enumerate(c.chamados):
        # A IA continuou ajudando e chamou de novo depois: a espera começa no chamado seguinte.
        if any(m.autor == "ia" and x["em"] + timedelta(minutes=10) < m.em < y["em"] for y in c.chamados[i + 1:] for m in c.msgs):
            continue
        if not ini <= x["em"] < fim or (c.assinou and c.assinou <= x["em"]):
            continue
        if not x["pausa"] and (x["tipo"] not in _AVISO_SEM_PAUSA or c.assinou):
            continue
        resposta = calculo.depois_de(c, x["em"], "equipe")
        voltou = calculo.depois_de(c, x["em"] + timedelta(minutes=10), "ia")
        uteis = minutos_uteis(x["em"], resposta.em if resposta else agora)
        if uteis < DEMORA_MIN or (resposta is None and voltou and c.assinou):
            continue
        pedido = next((m for m in reversed(c.msgs) if m.autor == "lead" and m.em <= x["em"] + timedelta(minutes=1)), None)
        motivo = CHAMADOS[x["tipo"]]
        if resposta is None:
            saida.append((90, ponto("chamado_sem_resposta", c, x["em"], [pedido], f"A IA avisou a equipe em {quando(x['em'])}: {motivo}. Até "
                                    f"{quando(agora)} não aparece contato da equipe na conversa.", peso="alto", uteis=uteis, aberto=True, motivo=x["tipo"],
                                    curto=f"A IA avisou a equipe: {motivo}.")))
        elif x["pausa"]:
            saida.append((40, ponto("chamado_demorou", c, x["em"], [pedido, resposta], f"A IA avisou a equipe em {quando(x['em'])}: {motivo}. A "
                                    f"resposta veio em {quando(resposta.em)}, {prazo(uteis)} depois.", uteis=uteis, motivo=x["tipo"],
                                    curto=f"A IA avisou a equipe: {motivo}. A resposta veio {prazo(uteis)} depois.")))
    return saida


def _parados(c: Conversa, ini: datetime, fim: datetime, agora: datetime) -> list[tuple[int, dict[str, Any]]]:
    """Contrato enviado ou proposta feita, lead parado há um dia e ninguém da equipe na conversa."""
    saida, k, n2, lead = [], c.contrato, c.linha["em_n2"], calculo.ultima(c, "lead")
    if c.assinou or JA_CLIENTE.match(c.nome):
        return []
    if k and ini <= k["gerado_em"] < fim and not k["assinado_em"] and agora - k["gerado_em"] >= PARADO \
            and (uteis := minutos_uteis(k["gerado_em"], agora)) >= DEMORA_MIN and not calculo.depois_de(c, k["gerado_em"], "equipe"):
        fala = calculo.depois_de(c, k["gerado_em"], "lead")
        saida.append((85, ponto("contrato_sem_contato", c, k["gerado_em"], [fala or lead], f"O contrato foi enviado em {quando(k['gerado_em'])} e "
                                "não foi assinado. Na conversa não aparece contato da equipe depois disso.", peso="alto", uteis=uteis, aberto=True, curto="")))
    elif c.etapa in ("closer", "contratos", "analise") and n2 and ini <= n2 < fim and lead and agora - lead.em >= PARADO \
            and (uteis := minutos_uteis(lead.em, agora)) >= DEMORA_MIN and not any(m.autor == "equipe" for m in c.msgs):
        saida.append((60, ponto("proposta_sem_contato", c, lead.em, [lead], f"O lead está qualificado, ouviu a proposta e parou de responder em "
                                f"{quando(lead.em)}. A equipe não entrou na conversa.", uteis=uteis, aberto=True, curto="")))
    return saida


def _esperas(c: Conversa, ini: datetime, fim: datetime, agora: datetime) -> list[tuple[int, dict[str, Any]]]:
    saida, da_equipe = [], [e for e in calculo.esperas(c, ini, fim, agora) if e.vez == "equipe" and e.uteis >= DEMORA_MIN]
    for e in da_equipe:
        if e.respondeu is not None:
            continue
        if JA_CLIENTE.match(c.nome) or (c.assinou and c.assinou <= e.em):
            tipo, peso = "cliente_sem_resposta", 50
        elif c.motivo == "desativada_pela_equipe" and not any(m.autor == "equipe" for m in c.msgs):
            tipo, peso = "ia_desligada", 80
        else:
            tipo, peso = "equipe_sem_resposta", 80
        saida.append((peso, ponto(tipo, c, e.em, e.msgs[:3], f"Escreveu em {quando(e.em)} e segue sem resposta há {prazo(e.uteis)}.",
                                  peso="medio" if tipo == "cliente_sem_resposta" else "alto", uteis=e.uteis, aberto=True,
                                  curto=f"Espera há {prazo(e.uteis)}.")))
    lentas = [e for e in da_equipe if e.respondeu and e.respondeu.autor == "equipe" and not (c.assinou and c.assinou <= e.em)]
    if lentas:
        e = max(lentas, key=lambda x: x.uteis)
        saida.append((30, ponto("equipe_demorou", c, e.em, [e.msgs[0], e.respondeu], f"Escreveu em {quando(e.em)} e a equipe respondeu em "
                                f"{quando(e.respondeu.em)}, {prazo(e.uteis)} depois.", uteis=e.uteis, curto=f"A resposta veio {prazo(e.uteis)} depois.")))
    return saida


def medidos(d: DadosDaConta, ini: datetime, fim: datetime, agora: datetime) -> list[dict[str, Any]]:
    """Os pontos que os horários e as etapas provam sozinhos."""
    saida: list[dict[str, Any]] = []
    for c in d.conversas:
        if calculo.fora_da_conta(c) or c.etapa == "desqualificado":
            continue
        achados = _chamados(c, ini, fim, agora) + _parados(c, ini, fim, agora) + _esperas(c, ini, fim, agora)
        if achados:
            saida.append(max(achados, key=lambda x: (x[0], x[1]["uteis"]))[1])
    return saida


# ------------------------------------------------------------------ erros que as auditorias já confirmaram
_GRAVIDADE = {"grave": "alto", "media": "medio", "leve": "baixo"}
# O registro da auditoria é escrito para quem mexe na IA. Com esses termos, o texto não serve para o cliente.
_INTERNO = re.compile(r"\b(motor|trava|prompt|follow-?up|extrator|gatilho|marcador|etapa|fase|sistema|closer|sdr|card|zapsign|base de conhecimento)\b", re.I)


def registrados(d: DadosDaConta, ini: datetime, fim: datetime) -> list[dict[str, Any]]:
    """Erros confirmados que estão no Placar (scripts/registrar_auditoria.py), com a mensagem da conversa quando dá para achar."""
    por_id, saida = {c.id: c for c in d.conversas}, []
    for e in d.base.erros:
        c, tipo = por_id.get(e["lead"]), POR_CAUSA.get(e["causa"])
        if e["esc"] != d.id or not ini <= e["em"] < fim or c is None or tipo is None or calculo.fora_da_conta(c):
            continue
        msgs = [m for m in (achar(c, e["lead_disse"], "lead"), achar(c, e["ia_disse"], "ia", "lembrete")) if m]
        texto = str(e["por_que"] or "").strip()
        saida.append(ponto(tipo, c, e["em"], msgs, "" if _INTERNO.search(texto) else texto, peso=_GRAVIDADE.get(e["gravidade"], "medio"),
                           origem="registrado", corrigido=bool(e["resolvido"]), registro=e["id"]))
    return saida


def achar(c: Conversa, trecho: str, *autores: str) -> Mensagem | None:
    """A mensagem que contém o trecho citado (o registro às vezes encurta com reticências)."""
    partes = [p for p in (calculo.simples(x) for x in re.split(r"\[\.\.\.\]|\.\.\.|…| / ", trecho or "")) if len(p) >= 3]
    if not partes:
        return None
    maior = max(partes, key=len)
    return next((m for m in c.msgs if m.autor in autores and maior in calculo.simples(m.texto)), None)
