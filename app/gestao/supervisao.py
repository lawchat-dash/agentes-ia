"""Supervisão do Atendimento (dono, 27/12): as regras da lista "Fale agora", em linguagem de gente.

"Você tem que falar com esse lead agora", "você tem que fazer isso aqui agora": cada lead que espera uma pessoa sai daqui
com o que fazer, por que e há quanto tempo espera, na ordem em que vale a pena atender. Só regra: quem lê o banco é
app/gestao/rotas_supervisao.py. Nada disto vai para o prompt nem muda a IA.

De onde veio a ordem (produção, 27/12, só contagens): dos leads que a IA passou para a equipe e ninguém respondeu, 2%
assinaram; dos que a equipe respondeu, 24%. Quem estava nos dados do contrato ou na assinatura assinou em 12 de 17; no
resto a etapa quase não muda o resultado, então ali só conta o tempo de espera. Por isso: 1º quem está perto do contrato,
2º quem escreveu nas últimas 24 h, 3º quem espera há mais de um dia. Mais de 7 dias fica num grupo recolhido, à parte.
Antes de todos vem quem deu sinal de risco à vida: a IA indica o CVV, mas daí em diante é com uma pessoa.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta
from typing import Any

from app.gestao.placar_calculo import BRASILIA

HOJE_H = 24                      # "escreveram nas últimas 24 horas"
FILA_DIAS = 7                    # até aqui conta na fila; depois, grupo recolhido
ANTIGOS_DIAS = 30
IA_SEM_RESPONDER_MIN = 15        # com a IA ligada, até aqui é o tempo normal de ela responder
JANELA_H = 24                    # número oficial: 24 h depois da última mensagem do lead, só mensagem modelo
JANELA_FECHANDO_H = 4
CONTRATO_AJUDA_H = 4             # 8 em cada 10 assinaturas saem em até 4 h: depois disso vale uma ajuda
VEZ_DO_LEAD_H = 24               # a equipe falou por último há menos disso: é a vez do lead responder

# A marca de "Já resolvi" no histórico (agentesia_alteracoes). O sino lê a mesma: resolvido na lista sai de "Precisa de você".
RESOLVIDO, REABERTO = "supervisao_resolvido", "supervisao_reaberto"
# "Lembrar depois": sai da lista até a hora escolhida (em `depois`), ou até o lead escrever de novo.
LEMBRAR = "supervisao_lembrar"
AMANHA_H = 9

# O que a IA anota quando alguém fala em tirar a própria vida, em se machucar ou diz que está em perigo.
RISCO, SINAIS_DE_RISCO = "risco_a_vida", ("risco_a_vida", "perigo_agora")

GRUPOS = ("risco", "perto", "hoje", "atrasado", "antigo")
DE_AGORA = ("risco", "perto", "hoje")
_PESO_FASE = {"assinatura": 0, "contratos": 1}
_DO_CONTRATO = ("assinatura", "contratos")
_ADIANTE = {"closer": 1, "contratos": 2, "assinatura": 3}

# motivo da pausa -> (o que fazer, por quê). A ordem é a prioridade quando o lead deu mais de um sinal na mesma mensagem.
# Sem gênero ("ele", "o lead pediu") e sem falha técnica: o cliente lê isto.
_SINAIS: dict[str, tuple[str, str]] = {
    "dificuldade_assinatura": ("Ajude a assinar o contrato", "Não está conseguindo assinar"),
    "contrato_manual": ("Faça o contrato e envie", "Precisa de um contrato feito pela equipe"),
    "foto_contrato": ("Confira a foto do contrato", "Mandou uma foto do contrato"),
    "endereco_sem_falar": ("Peça o endereço com calma", "Não quis passar o endereço"),
    "ofensa_na_assinatura": ("Leia a conversa antes de responder", "Reclamou na hora de assinar"),
    "ligacao_telefonica": ("Ligue para o lead", "Pediu uma ligação"),
    "quer_videochamada": ("Marque a videochamada", "Pediu uma videochamada"),
    "atendimento_presencial": ("Combine a ida ao escritório", "Quer atendimento presencial"),
    "nao_sabe_ler": ("Mande um áudio ou ligue", "Disse que não sabe ler"),
    "deficiencia_auditiva": ("Responda por escrito", "Tem deficiência auditiva"),
    "quer_audio": ("Responda por áudio", "Pediu resposta em áudio"),
    "cliente_antigo": ("Responda sobre o processo", "Já é cliente do escritório"),
    "outro_beneficio": ("Veja se o escritório atende esse caso", "Procura outro benefício"),
    "lead_hostil": ("Leia antes e responda com calma", "Mostrou irritação na conversa"),
    "muitas_objecoes": ("Tire as dúvidas do lead", "Está com muitas dúvidas"),
    "analise_humana": ("Leia a conversa e decida se o caso segue", "Precisa da análise da equipe"),
}
_CONTINUE = "Leia as últimas mensagens e continue"
_MOTIVOS: dict[str, tuple[str, str]] = {
    RISCO: ("Fale com o lead agora", "Pode haver risco à vida"),
    "contrato_falhou": ("Faça o contrato e envie", "O contrato ficou para a equipe fazer"),
    "contrato_correcao_repetida": ("Corrija os dados do contrato", "Os dados do contrato continuam errados"),
    # documento que não vale mais (app/acoes.py, _contrato_encerrado): recusado pelo lead ou cancelado, apagado, fora do prazo
    "contrato_cancelado": ("Pergunte o que houve com o contrato", "O contrato foi recusado ou cancelado"),
    "contrato_excluido": ("Faça outro contrato e envie", "O contrato enviado foi excluído"),
    "contrato_expirado": ("Faça outro contrato e envie", "O contrato venceu sem a assinatura"),
    "pediu_humano": ("Fale com o lead", "Pediu para falar com uma pessoa"),
    "analise_manual:contato_interno": ("Veja quem é este contato", "Parece ser alguém do escritório"),
    "analise_manual:desqualificacao": ("Confirme se o caso tem direito", "Contou algo que pode mudar a resposta"),
    "analise_manual:faltam_fatos": ("Leia a conversa e decida se o caso segue", "Falta uma informação para continuar"),
    "desativada_pela_equipe": ("Responda ao lead", "A IA está desativada nesta conversa"),
    "humano_assumiu": ("Continue a conversa", "A equipe assumiu e o lead respondeu"),
    "lead_suspeito": ("Veja se é uma pessoa de verdade", "As mensagens parecem de robô"),
    "fora_do_tema_repetido": (_CONTINUE, "Insistiu em outro assunto"),
    "ia_sem_responder": ("Responda ao lead", "Escreveu e ainda está sem resposta"),
    "ia_desligada": ("Responda ao lead", "A IA está desligada neste número"),
}
_PADRAO = (_CONTINUE, "A conversa está com a equipe")
_ANALISE = _SINAIS["analise_humana"]
# Assuntos de contrato: o lead está perto de fechar mesmo que a etapa ainda não tenha mudado.
_CONTRATO_ENCERRADO = ("contrato_cancelado", "contrato_excluido", "contrato_expirado")
_MOTIVOS_DO_CONTRATO = {"contrato_falhou", "contrato_correcao_repetida", "dificuldade_assinatura", "contrato_manual", "foto_contrato",
                        *_CONTRATO_ENCERRADO}


def sinais_do(motivo: str | None) -> list[str]:
    """"sinal:atendimento_presencial,ligacao_telefonica" -> os dois, na ordem de prioridade."""
    motivo = motivo or ""
    if not motivo.startswith("sinal:"):
        return []
    vistos = list(dict.fromkeys(s.strip() for s in motivo.removeprefix("sinal:").split(",") if s.strip()))
    ordem = {s: i for i, s in enumerate(_SINAIS)}
    return sorted(vistos, key=lambda s: ordem.get(s, len(ordem)))


def o_que_fazer(motivo: str | None) -> tuple[str, str]:
    """(o que fazer, por quê). Motivo novo que ninguém escreveu aqui cai num texto que sempre vale."""
    motivo = motivo or ""
    sinais = sinais_do(motivo)
    if sinais:
        conhecidos = [_SINAIS[s] for s in sinais if s in _SINAIS]
        if not conhecidos:
            return _PADRAO
        porque = conhecidos[0][1]
        for _fazer, outro in conhecidos[1:2]:
            porque += " e " + outro[0].lower() + outro[1:]
        return conhecidos[0][0], porque
    if motivo in _MOTIVOS:
        return _MOTIVOS[motivo]
    if motivo.startswith("analise_manual"):
        return _ANALISE
    return _PADRAO


# O desenho ao lado do que fazer (a tela escolhe o ícone por este nome); o resto é "responder".
_ICONE = {
    RISCO: "socorro",
    "dificuldade_assinatura": "assinar", "contrato_manual": "contrato", "foto_contrato": "contrato", "contrato_falhou": "contrato",
    "contrato_correcao_repetida": "contrato", **dict.fromkeys(_CONTRATO_ENCERRADO, "contrato"), "ligacao_telefonica": "ligar", "quer_videochamada": "video", "atendimento_presencial": "visita",
    "nao_sabe_ler": "audio", "quer_audio": "audio", "analise_humana": "ler", "outro_beneficio": "ler", "lead_hostil": "ler",
    "ofensa_na_assinatura": "ler", "lead_suspeito": "ler",
}


def icone(motivo: str | None) -> str:
    motivo = motivo or ""
    if motivo.startswith("analise_manual"):
        return "ler"
    return _ICONE.get(next((s for s in sinais_do(motivo) if s in _SINAIS), motivo), "responder")


def vale_ligar(motivo: str | None) -> bool:
    """O telefone aparece no cartão antes de abrir a conversa."""
    return motivo == RISCO or any(s in ("ligacao_telefonica", "nao_sabe_ler") for s in sinais_do(motivo))


# A IA pode retomar daqui? Só quando nada do motivo pede uma pessoa: quem pediu gente, ligação, contrato na mão, quem está
# irritado ou deu sinal de risco fica com a equipe.
_IA_RETOMA = {"", "humano_assumiu", "desativada_pela_equipe", "fora_do_tema_repetido", "trava_persistente", "pedido_repetido",
              "formato_invalido", "trocas_demais", "rajada", "analise_manual:faltam_fatos", "analise_manual:desqualificacao"}
_SINAL_RETOMA = {"muitas_objecoes", "outro_beneficio", "analise_humana"}


def ia_pode_retomar(motivo: str | None, lead_em: datetime | None, agora: datetime) -> bool:
    """O botão "Deixar a IA responder". Mensagem de mais de um dia não: a resposta chegaria fora de hora."""
    if lead_em is None or agora - lead_em >= timedelta(hours=HOJE_H):
        return False
    sinais = sinais_do(motivo)
    return all(s in _SINAL_RETOMA for s in sinais) if sinais else (motivo or "") in _IA_RETOMA


def lembrar_ate(quando: str, agora: datetime) -> datetime | None:
    """"1h", "3h" ou "amanha" (às 9 h de Brasília)."""
    if quando in ("1h", "3h"):
        return agora + timedelta(hours=int(quando[0]))
    if quando == "amanha":
        dia = agora.astimezone(BRASILIA) + timedelta(days=1)
        return dia.replace(hour=AMANHA_H, minute=0, second=0, microsecond=0)
    return None


def fase_de_verdade(da_ia: str, do_card: str | None) -> str:
    """A equipe conduz por conta própria e move o card do CRM; a etapa da IA fica para trás. Vale a mais adiantada."""
    return do_card if do_card and _ADIANTE.get(do_card, 0) > _ADIANTE.get(da_ia, 0) else da_ia


def do_contrato(fase: str, motivo: str | None) -> bool:
    motivo = motivo or ""
    return fase in _DO_CONTRATO or motivo in _MOTIVOS_DO_CONTRATO or any(s in _MOTIVOS_DO_CONTRATO for s in sinais_do(motivo))


def em_risco(sinal_em: datetime | None, equipe_em: datetime | None, agora: datetime) -> bool:
    """Deu sinal de risco à vida: vem antes de todos nos primeiros dias e enquanto ninguém da equipe tiver falado depois."""
    return sinal_em is not None and (equipe_em is None or equipe_em < sinal_em or agora - sinal_em < timedelta(days=FILA_DIAS))


def grupo(fase: str, motivo: str | None, espera_h: float) -> str:
    """Em que bloco da lista o lead entra (ver a explicação da ordem no topo do arquivo)."""
    if motivo == RISCO:
        return "risco"
    if espera_h >= FILA_DIAS * 24:
        return "antigo"
    if do_contrato(fase, motivo):
        return "perto"
    return "hoje" if espera_h < HOJE_H else "atrasado"


def ordem(grupo_do_lead: str, fase: str, espera_h: float, fechando: bool) -> tuple:
    """Chave de ordenação. Quem está com a janela de 24 h acabando vem primeiro. Perto do contrato, a etapa mais adiantada antes.
    Nas últimas 24 h, quem espera há mais tempo; dos mais antigos, o mais recente (o que ainda está quente)."""
    recente = espera_h < HOJE_H
    return (GRUPOS.index(grupo_do_lead), 0 if fechando else 1, 0 if recente else 1,
            _PESO_FASE.get(fase, 2) if grupo_do_lead == "perto" else 0, -espera_h if recente else espera_h)


def janela(tipo_canal: str | None, ultima_do_lead: datetime | None, agora: datetime) -> tuple[str | None, datetime | None]:
    """Número oficial do WhatsApp: ("aberta" | "fechando" | "fechada", até quando dá para responder com texto livre).
    Número não oficial não tem essa regra: (None, None)."""
    if tipo_canal != "oficial":
        return None, None
    if ultima_do_lead is None:
        return "fechada", None
    ate = ultima_do_lead + timedelta(hours=JANELA_H)
    if ate <= agora:
        return "fechada", ate
    return ("fechando" if ate - agora <= timedelta(hours=JANELA_FECHANDO_H) else "aberta"), ate


# ------------------------------------------------------------------ "ok, obrigado" não é pergunta
# Só despedida e agradecimento. "Sim" e "quero" ficam de fora: podem ser a resposta que a equipe estava esperando.
_CONFIRMOU = {
    "ok", "okay", "oks", "ok ok", "okey", "ta", "ta ok", "ta bom", "ta bem", "ta certo", "ta joia", "tudo bem", "tudo certo", "certo", "certinho",
    "beleza", "blz", "joia", "combinado", "fechado", "perfeito", "otimo", "show", "maravilha", "entendi", "valeu", "vlw",
    "obrigado", "obrigada", "muito obrigado", "muito obrigada", "obg", "obgd", "obgda", "brigado", "brigada", "agradeco", "eu que agradeco",
    "amem", "deus abencoe", "de nada", "por nada", "ate logo", "ate mais", "ate amanha", "tchau",
}
# Podem vir junto, mas sozinhos não contam: "bom dia" depois da equipe é o lead chamando de novo.
_JUNTO = re.compile(r"\b(?:oi|ola|bom dia|boa tarde|boa noite|e|entao|viu|ne|doutor|doutora|dr|dra|moca|moco|querida|querido|"
                    r"senhor|senhora|pela atencao|por enquanto)\b")


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c))


def _limpo(texto: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ?]", " ", sem_acento(texto))).strip()


def so_confirmou(texto: str | None) -> bool:
    """A mensagem é só "ok", "obrigada", "tá bom, obrigado", 👍 ou 🙏: não pede resposta de ninguém."""
    bruto = (texto or "").strip()
    if not bruto:
        return False
    limpo = _limpo(bruto)
    if "?" in limpo or any(c.isdigit() for c in limpo):
        return False
    if not limpo:                                 # só emoji: 👍 🙏 ❤️
        return len(bruto) <= 16 and any(ord(c) > 0x2190 for c in bruto)
    if len(limpo) > 60:
        return False
    resto = sem_saudacao = re.sub(r"\s+", " ", _JUNTO.sub(" ", f" {limpo} "))
    for frase in sorted(_CONFIRMOU, key=len, reverse=True):
        resto = re.sub(rf"(?<!\S){re.escape(frase)}(?!\S)", " ", resto)
    return bool(sem_saudacao.strip()) and not resto.strip()


# ------------------------------------------------------------------ a última mensagem, em uma linha
_MIDIA = {"audio": "🎤 Áudio", "imagem": "📷 Foto", "video": "🎬 Vídeo", "documento": "📄 Documento", "figurinha": "Figurinha",
          "localizacao": "📍 Localização", "contato": "👤 Contato"}


def previa(tipo: str | None, texto: str | None, extraido: str | None, tamanho: int = 180) -> str:
    """"🎤 Áudio: eu caí da escada..." ou o próprio texto, numa linha só."""
    corpo = re.sub(r"\s+", " ", (texto or "").strip())
    midia = _MIDIA.get(tipo or "texto")
    if midia and tipo == "audio":
        corpo = corpo or re.sub(r"\s+", " ", (extraido or "").strip())      # transcrição, quando a IA chegou a ouvir
    if midia:
        corpo = f"{midia}: {corpo}" if corpo and not corpo.startswith("http") else midia
    return corpo if len(corpo) <= tamanho else corpo[:tamanho - 1].rstrip() + "…"


# ------------------------------------------------------------------ contratos que ainda não fecharam
def vez_do_lead(equipe_h: float | None) -> bool:
    """A equipe falou por último, há pouco (`equipe_h` = horas; None quando não foi ela): agora é esperar a resposta."""
    return equipe_h is not None and equipe_h < VEZ_DO_LEAD_H


def contrato_parado(horas: float, ia_ligada: bool, equipe_h: float | None = None) -> bool:
    """Já vale a mão da equipe? Nas primeiras 4 h, com a IA ligada, ela mesma cuida."""
    return not vez_do_lead(equipe_h) and (not ia_ligada or horas >= CONTRATO_AJUDA_H)


def ajuda_no_contrato(situacao: str, horas: float, faltam: list[str], ia_ligada: bool = True, equipe_h: float | None = None,
                      cancelado: bool = False) -> str:
    """O que fazer com um contrato que ainda não fechou. `cancelado`: o documento enviado não vale mais (não há o que assinar)."""
    if vez_do_lead(equipe_h):
        return "Espere a resposta"
    if cancelado:
        return "Faça outro contrato e envie"
    if not contrato_parado(horas, ia_ligada):
        return "A IA está acompanhando" if situacao == "falta_assinar" else "A IA está pedindo os dados"
    if situacao == "falta_assinar":
        return "Ofereça ajuda para assinar"
    if not faltam:
        return "Confira os dados e envie o contrato"
    if len(faltam) <= 3:
        return "Peça o que falta: " + _lista(faltam)
    return f"Peça os {len(faltam)} dados que faltam"


def ate_quando(ate: datetime, agora: datetime) -> str:
    """Até quando o lead pediu para esperar: "hoje às 18:30", "amanhã" ou "02/01"."""
    ate = ate.astimezone(BRASILIA)
    dias = (ate.date() - agora.astimezone(BRASILIA).date()).days
    return f"hoje às {ate:%H:%M}" if dias <= 0 else "amanhã" if dias == 1 else f"{ate:%d/%m}"


def _lista(itens: list[str]) -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


# ------------------------------------------------------------------ onde está um lead que não é da lista (busca)
def onde_esta(estado: str, motivo: str | None, fase: str, card: str | None, ultimo: str | None, *, assinou: bool = False,
              concluido: bool = False) -> str:
    """A situação do lead numa frase, para quem procurou pelo nome. `ultimo`: quem falou por último (lead, ia ou humano)."""
    motivo = motivo or ""
    if assinou or "assinado" in (fase, card):
        return "Contrato assinado"
    if "desqualificado" in (fase, card) or motivo.startswith("desqualificado"):
        return "Desqualificado"
    if card == "nao_assinou":
        return "Não assinou o contrato"
    if motivo == "sem_resposta_followup" or (estado == "ativo" and concluido):
        return "Parou de responder"
    if estado == "encerrado":
        return "Conversa encerrada"
    if ultimo == "humano":
        return "A equipe respondeu"
    if estado == "pausado":
        return "Está com a equipe"
    return "A IA respondeu" if ultimo == "ia" else "A IA está atendendo"


# ------------------------------------------------------------------ o que já sabemos do caso
def resumo_do_caso(fatos: dict[str, Any]) -> list[dict[str, str]]:
    """O que o lead já respondeu, com os mesmos nomes e a mesma privacidade da ficha que a IA deixa para a equipe
    (app/cerebro/ficha.py: sem documento, endereço, e-mail nem texto de saúde)."""
    from app.cerebro import ficha
    linhas = []
    for chave, valor in fatos.items():
        if str(chave).startswith("_") or chave in ficha.FORA_DA_FICHA or chave in ("nome", "cpf", "nome_completo") \
                or chave not in ficha.ROTULOS_FATO or valor in (None, "", [], {}) or isinstance(valor, (dict, list)):
            continue
        linhas.append({"rotulo": ficha.ROTULOS_FATO[chave], "valor": ficha._valor(chave, valor)})
    return linhas
