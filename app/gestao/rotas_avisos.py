"""Tela "Avisos no WhatsApp" (painel/src/telas/Avisos.tsx): a configuração da CONTA (número que envia e quem recebe) e
a lista fechada dos avisos que o sistema dispara de verdade, cada um com liga/desliga e o modelo da mensagem.

Onde fica guardado (o envio em app/acoes.py lê daqui, sem mudança no formato):
  - número de envio: agentesia_escritorios.config["avisos_numero_envio"] = id do canal (app/notificacoes.CONFIG_NUMERO_ENVIO);
  - quem recebe: agentesia_escritorios.config["avisos_destinatarios"] = [{"rotulo", "numero"}] e a MESMA lista copiada em
    agentesia_notificacoes.destinatarios de todos os avisos da conta (o envio continua lendo a lista de cada aviso);
  - cada aviso: uma linha em agentesia_notificacoes (tipo_evento = gatilho), com habilitada, nome e modelo_mensagem.
Aviso guardado com um tipo que não está no catálogo abaixo aparece como "antigo" (para apagar).
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import notificacoes
from app.gestao.rotas import ADMIN, GESTAO, Contexto, _repo

api = APIRouter(prefix="/api")

CONFIG_DESTINATARIOS = "avisos_destinatarios"
MAX_DESTINATARIOS = 30

_CAB = "👤 *Cliente:* {{nome}}\n📞 *WhatsApp:* {{telefone}}\n🛒 *Produto:* {{produto}}"
# Os três avisos do contrato no formato do n8n (dono, 18/12: "tem que vir nesse formato").
MODELO_COLETA = "👍🏽 *PROPOSTA ACEITA - INÍCIO COLETA DE DADOS*\n\nO cliente *{{nome}}* está na fase de desenvolver o contrato.\n\nFique atento(a)! Essa é a última etapa antes da formalização oficial.\n\n📄 *Status:* Coleta de Dados\n📞 *Contato:* {{telefone}}\n🔗 *Link do Chat:* {{link_conversa}}\n🕒 Acompanhamento necessário nas próximas horas"
MODELO_ASSINATURA = "🚨 *ALERTA DE CONTRATO* 🚨\n\nO contrato com o cliente *{{nome}}* está em fase de assinatura.\n\nFique atento(a)! Essa é a última etapa antes da formalização oficial.\n\n🔗 *Origem:* {{origem}}\n🔗 *Anúncio:* {{anuncio}}\n\n📄 *Status:* Aguardando assinatura\n📞 *Contato:* {{telefone}}\n🔗 *Link do Chat:* {{link_conversa}}\n🕒 Acompanhamento necessário nas próximas horas"
MODELO_ASSINADO = "📄 *Contrato Assinado!*\n\n👤 *Cliente:* {{nome}}\n📞 *Telefone de contato:* {{telefone}}\n🔗 *Link do Chat:* {{link_conversa}}\n\n📂 *Caso:* {{caso}}\n\n{{resumo}}\n\n🚀 *Vamos pra cima!* 💙"
# 19/12 (dono): "não tô entendendo que notificação é essa". O aviso diz o que houve, por quê e o que fazer.
MODELO_FALHOU = ("⚠️ *ERRO NA ZAPSIGN: CONTRATO NÃO GERADO* ⚠️\n\nA IA já coletou os dados de *{{nome}}*, mas a ZapSign não gerou o contrato.\n\n"
                 "❗ *Motivo:* {{motivo}}\n✅ *O que fazer:* gerar o contrato à mão e enviar o link ao cliente. "
                 "Ele já foi avisado de que a equipe vai mandar.\n\n📂 *Caso:* {{caso}}\n📞 *Contato:* {{telefone}}\n"
                 "🔗 *Link do Chat:* {{link_conversa}}")
# 19/12 (dono): "melhore o texto, tá feio". Mesmo estilo dos avisos de contrato.
MODELO_QUALIFICADO = ("🟢 *LEAD QUALIFICADO* 🟢\n\n*{{nome}}* passou na triagem da IA e está recebendo a proposta agora.\n\n"
                      "Vale acompanhar de perto: é nesta etapa que o cliente decide fechar.\n\n"
                      "📂 *Caso:* {{caso}}\n🔗 *Origem:* {{origem}}\n🔗 *Anúncio:* {{anuncio}}\n\n"
                      "📄 *Status:* Proposta em andamento\n📞 *Contato:* {{telefone}}\n🔗 *Link do Chat:* {{link_conversa}}")
_RODAPE = "\n💬 *Conversa:* {{link_conversa}}\n🕒 {{data_hora}}"


def _modelo(titulo: str, meio: str = "🎯 *Etapa:* {{etapa}}", extra: str = "") -> str:
    return f"> `{titulo}`\n\n{_CAB}\n{meio}{extra}\n{_RODAPE}"


_MSG = "\n\n🗨️ *O que o lead disse:*\n{{mensagem_lead}}"

# Catálogo dos avisos REAIS. Cada aviso nasce de um movimento fixo da IA (troca de agente, pausa, contrato...): "acoes"
# diz à tela o que o sistema faz naquele momento, além do WhatsApp à equipe. "chaves": os tipo_evento que valem para o
# aviso (o primeiro é o padrão). "so_se_existir": só aparece se algum agente da conta tiver o gatilho.
# Dono (14/12): saíram mais de um beneficiário, lead fala por um grupo, violência, áudios não ouvidos, assunto
# trabalhista, contato comercial, lead quente e lead parado (aviso e função).
_PAUSA = "A IA sai da conversa e o contato ganha a etiqueta 🙋 Análise Humana"
_SEGUE = "A IA continua a conversa"
_NOTA = "Nota no atendimento explicando o motivo"
CATALOGO: list[dict[str, Any]] = [
    # ---------------------------------------------------------------- etapas do funil
    {"chave": "lead_novo", "emoji": "🆕", "etapas": "Chegada do lead (SDR)", "grupo": "funil", "icone": "user-plus", "nome": "Novo lead recebido",
     "descricao": "Um lead novo chegou e a IA respondeu a primeira mensagem.", "chaves": ["lead_novo"],
     "acoes": ["A IA (agente SDR) responde o lead", "Card na coluna SDR do CRM e etiqueta 📞 SDR", "Nota \"Lead novo\" no atendimento"],
     "modelo": _modelo("🔵 NOVO LEAD", "📍 *Origem:* {{origem}}")},
    {"chave": "lead_qualificado", "emoji": "🎯", "etapas": "SDR → Closer", "grupo": "funil", "icone": "badge-check", "nome": "Lead qualificado",
     "descricao": "O lead passou na qualificação e foi para o Closer (proposta e honorários).", "chaves": ["etapa:closer"],
     "acoes": ["Troca do agente SDR para o Closer", "Card na coluna Comercial e etiqueta 🛒 Comercial",
               "Resumo da conversa no atendimento"],
     "modelo": MODELO_QUALIFICADO},
    {"chave": "aceitou_honorarios", "emoji": "🤝", "etapas": "Closer", "grupo": "funil", "icone": "handshake", "nome": "Lead aceitou os honorários",
     "descricao": "O lead disse que aceita os honorários.", "chaves": ["intencao:aceitou_honorarios"], "so_se_existir": True,
     "acoes": [_SEGUE + " para a coleta de dados"], "modelo": _modelo("🤝 ACEITOU OS HONORÁRIOS")},
    {"chave": "coleta_dados", "emoji": "📝", "etapas": "Closer → Contratos", "grupo": "funil", "icone": "clipboard-list", "nome": "Lead iniciou a coleta de dados",
     "descricao": "O lead começou a passar os dados do contrato.", "chaves": ["etapa:contratos", "etapa:coleta_dados"],
     "acoes": ["Troca para o agente de Contratos", "Card na coluna Contrato e etiqueta 📄 Contrato em Elaboração"],
     "modelo": MODELO_COLETA},
    {"chave": "aguardando_assinatura", "emoji": "✍️", "etapas": "Contratos → Assinatura", "grupo": "funil", "icone": "file-signature", "nome": "Aguardando assinatura",
     "descricao": "O contrato foi gerado e o link de assinatura foi enviado ao lead.", "chaves": ["etapa:assinatura"],
     "acoes": ["Contrato gerado na ZapSign e link enviado ao lead", "Card em Aguardando Assinatura e etiqueta ✍️ Etapa de Assinatura"],
     "modelo": MODELO_ASSINATURA},
    {"chave": "contrato_assinado", "emoji": "🎉", "etapas": "Assinatura", "grupo": "funil", "icone": "file-check", "nome": "Contrato assinado",
     "descricao": "O lead assinou o contrato. Leva o resumo do caso.", "chaves": ["contrato_assinado"],
     "acoes": ["Card em Contrato Assinado e etiqueta ✅ Contrato Assinado", "Nota com o resumo do caso no atendimento"],
     "modelo": MODELO_ASSINADO},
    {"chave": "desqualificado", "emoji": "🚫", "etapas": "Qualquer etapa → Desqualificado", "grupo": "funil", "icone": "user-x", "nome": "Lead desqualificado",
     "descricao": "A IA concluiu que o lead não tem o perfil do benefício.", "chaves": ["etapa:desqualificado"],
     "acoes": ["A IA explica ao lead e encerra", "Card em Desqualificado e etiqueta ❌ Desqualificado", "Nota com o motivo"],
     "modelo": _modelo("⚪ LEAD DESQUALIFICADO")},
    # ---------------------------------------------------------------- pedidos de atenção
    {"chave": "pediu_humano", "emoji": "🙋", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "hand", "nome": "Pediu para falar com uma pessoa",
     "descricao": "O lead pediu atendimento humano.", "chaves": ["pediu_humano"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("🙋 PEDIU UMA PESSOA", extra=_MSG)},
    {"chave": "analise_humana", "emoji": "⚖️", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "sistema", "icone": "scale", "nome": "Análise humana do caso",
     "descricao": "Pelo roteiro, o caso precisa da análise de alguém do escritório.", "chaves": ["sinal:analise_humana"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("⚖️ ANÁLISE HUMANA", extra=_MSG)},
    {"chave": "analise_manual", "emoji": "🔎", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "sistema", "icone": "file-search", "nome": "Caso para a equipe analisar",
     "descricao": "A IA ficou em dúvida sobre o direito ou o motivo de desqualificação e passou o caso para a equipe.",
     "chaves": ["etapa:analise_manual"], "acoes": ["Troca para a etapa Análise manual", _PAUSA, _NOTA], "pausa": True,
     "modelo": _modelo("🔎 CASO PARA ANÁLISE", extra=_MSG)},
    {"chave": "nao_sabe_ler", "emoji": "📵", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "book-x", "nome": "Lead não sabe ler",
     "descricao": "O lead disse que não sabe ler ou lê com dificuldade.", "chaves": ["sinal:nao_sabe_ler"],
     "acoes": ["A IA não manda nada ao lead (ele não leria)", _PAUSA, "Nota \"📵 Lead não sabe ler\": a equipe segue por áudio"],
     "pausa": True, "modelo": _modelo("📵 NÃO SABE LER", extra=_MSG)},
    {"chave": "fora_do_chat", "emoji": "📞", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "phone-call", "nome": "Quer falar fora do chat",
     "descricao": "O lead pediu ligação, videochamada, reunião ou atendimento no escritório (inclusive para passar o CPF ou "
                  "os documentos pessoalmente).",
     "chaves": ["fora_do_chat", "sinal:quer_videochamada", "sinal:ligacao_telefonica", "sinal:atendimento_presencial"],
     "acoes": ["Ligação, vídeo ou reunião: " + _PAUSA[0].lower() + _PAUSA[1:],
               "Ir ao escritório: na 1ª vez a IA mostra que por aqui é mais rápido; se insistir, sai da conversa",
               "Passar CPF ou documentos pessoalmente: a IA sai na hora, sem insistir", _NOTA],
     "modelo": _modelo("📞 QUER FALAR FORA DO CHAT", extra=_MSG)},
    {"chave": "cliente_antigo", "emoji": "🗂️", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "contact", "nome": "É cliente do escritório",
     "descricao": "O lead disse que já é cliente do escritório.", "chaves": ["sinal:cliente_antigo"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("🗂️ CLIENTE DO ESCRITÓRIO", extra=_MSG)},
    {"chave": "ofensa_na_assinatura", "emoji": "😡", "etapas": "Assinatura", "grupo": "lead", "icone": "messages-square", "nome": "Ofensa ou ameaça na assinatura",
     "descricao": "Com o contrato para assinar, o lead ofendeu, ameaçou ou acusou de golpe.",
     "chaves": ["sinal:ofensa_na_assinatura"],
     "acoes": ["A IA não responde e os lembretes param", _PAUSA, _NOTA], "pausa": True,
     "modelo": _modelo("🛑 OFENSA OU AMEAÇA NA ASSINATURA", extra=_MSG)},
    {"chave": "lead_hostil", "emoji": "🤬", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "messages-square", "nome": "Lead xingou ou ameaçou",
     "descricao": "O lead xingou a atendente ou ameaçou denunciar ou processar o escritório.",
     "chaves": ["sinal:lead_hostil"],
     "acoes": ["A IA não responde", _PAUSA, _NOTA], "pausa": True,
     "modelo": _modelo("🛑 LEAD XINGOU OU AMEAÇOU", extra=_MSG)},
    {"chave": "outro_beneficio", "emoji": "🔀", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "shuffle", "nome": "Quer outro benefício",
     "descricao": "O lead pediu um benefício diferente do que está em conversa.", "chaves": ["sinal:outro_beneficio"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("🔀 OUTRO BENEFÍCIO", extra=_MSG)},
    {"chave": "muitas_objecoes", "emoji": "🧱", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "message-warning", "nome": "Muitas objeções",
     "descricao": "O lead resistiu várias vezes e a conversa travou.", "chaves": ["sinal:muitas_objecoes"],
     "acoes": [_SEGUE + " com calma, sem pressionar", "Nota no atendimento"], "modelo": _modelo("🧱 MUITAS OBJEÇÕES", extra=_MSG)},
    {"chave": "deficiencia_auditiva", "emoji": "🦻", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "lead", "icone": "ear-off", "nome": "Lead com deficiência auditiva",
     "descricao": "O lead contou que tem deficiência auditiva.", "chaves": ["sinal:deficiencia_auditiva"],
     "acoes": [_SEGUE + " só por texto (nunca manda áudio)", "Nota no atendimento"],
     "modelo": _modelo("🦻 DEFICIÊNCIA AUDITIVA", extra=_MSG)},
    {"chave": "foto_contrato", "emoji": "🖼️", "etapas": "Contratos e Assinatura", "grupo": "contrato", "icone": "image", "nome": "Mandou foto do contrato",
     "descricao": "Na fase do contrato, o lead mandou foto ou arquivo do contrato.", "chaves": ["sinal:foto_contrato"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("🖼️ FOTO DO CONTRATO", extra=_MSG)},
    {"chave": "endereco_sem_falar", "emoji": "📍", "etapas": "Contratos e Assinatura", "grupo": "contrato", "icone": "map-pin-off", "nome": "Não quer passar o endereço",
     "descricao": "Na fase do contrato, o lead recusou ou desviou do endereço.", "chaves": ["sinal:endereco_sem_falar"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("📍 ENDEREÇO SEM FALAR", extra=_MSG)},
    {"chave": "contrato_manual", "emoji": "🖨️", "etapas": "Contratos e Assinatura", "grupo": "contrato", "icone": "printer", "nome": "Precisa de contrato manual",
     "descricao": "Contrato físico, assinatura por representante ou sem como assinar digital.", "chaves": ["sinal:contrato_manual"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("🖨️ CONTRATO MANUAL", extra=_MSG)},
    # ---------------------------------------------------------------- problemas
    {"chave": "dificuldade_assinatura", "emoji": "🖊️", "etapas": "Contratos e Assinatura", "grupo": "contrato", "icone": "pen-off", "nome": "Dificuldade na assinatura",
     "descricao": "Na fase do contrato, o lead não consegue assinar ou abriu o link e não concluiu.", "chaves": ["sinal:dificuldade_assinatura"],
     "acoes": ["A IA manda o link de novo e segue ajudando", "Nota no atendimento"],
     "modelo": _modelo("⚠️ DIFICULDADE NA ASSINATURA", "✍️ *Link de assinatura:* {{link_assinatura}}", _MSG)},
    {"chave": "contrato_falhou", "emoji": "⚠️", "etapas": "Contratos e Assinatura", "grupo": "contrato", "icone": "file-x", "nome": "Erro na ZapSign: contrato não gerado",
     "descricao": "A ZapSign não gerou o contrato (modelo excluído, plano ou chave). O aviso diz o motivo: gere à mão.", "chaves": ["contrato_falhou"],
     "acoes": ["A IA avisa o lead que a equipe envia o contrato", "Nota com a causa no atendimento"],
     "modelo": MODELO_FALHOU},
    {"chave": "trava", "emoji": "🛑", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "sistema", "icone": "shield-alert", "nome": "A IA saiu da conversa pelas travas",
     "descricao": "A IA foi barrada pelas travas de segurança (ou repetiria um pedido).", "chaves": ["trava"],
     "acoes": [_PAUSA, _NOTA], "pausa": True, "modelo": _modelo("🛑 IA SAIU DA CONVERSA", extra=_MSG)},
    {"chave": "ia_falhou", "emoji": "🔴", "etapas": "Todas as etapas da IA (SDR, Período de Graça, Closer, Contratos, Assinatura)", "grupo": "sistema", "icone": "bot-off", "nome": "A IA não conseguiu responder",
     "descricao": "Erro na resposta da IA (provedor fora do ar, sem crédito…): alguém precisa responder.", "chaves": ["ia_falhou"],
     "acoes": ["O lead fica sem resposta da IA", "Nota no atendimento"], "modelo": _modelo("🔴 IA NÃO RESPONDEU", extra=_MSG)},
]
# Dono (14/12): a tela separa pela ORIGEM do aviso (o funil, o lead, o contrato, o sistema/IA), cada grupo com emoji.
GRUPOS = [("funil", "Funil do lead"), ("lead", "Pedidos do lead"), ("contrato", "Contrato e assinatura"),
          ("sistema", "Sistema e IA")]
SOBRE_OS_GRUPOS = {
    "funil": ("🧭", "O lead mudou de etapa: a IA troca de agente e move o card e a etiqueta."),
    "lead": ("🙋", "O próprio lead pediu ou contou algo que a equipe precisa saber."),
    "contrato": ("📄", "Algo na coleta de dados, no contrato ou na assinatura."),
    "sistema": ("🤖", "A IA ou o sistema passaram a conversa para a equipe."),
}
POR_CHAVE = {item["chave"]: item for item in CATALOGO}
TODAS_AS_CHAVES = {c for item in CATALOGO for c in item["chaves"]}
# O conjunto padrão (dono, 21/12): o que todo cliente recebe no grupo de alerta. De fora ficam os que só fazem volume
# (lead novo, desqualificado) e os de sistema (travas, IA sem resposta, lead hostil). Botão "Ativar notificações padrão".
PADRAO = ("lead_qualificado", "coleta_dados", "aguardando_assinatura", "contrato_assinado",
          "pediu_humano", "nao_sabe_ler", "fora_do_chat", "cliente_antigo", "ofensa_na_assinatura", "outro_beneficio",
          "muitas_objecoes", "deficiencia_auditiva",
          "foto_contrato", "endereco_sem_falar", "contrato_manual", "dificuldade_assinatura", "contrato_falhou",
          "analise_humana", "analise_manual")

MARCADORES = [
    ("nome", "Nome do cliente"), ("telefone", "WhatsApp do cliente"), ("produto", "Produto"), ("etapa", "Etapa do funil"),
    ("data_hora", "Data e hora"), ("valor", "Honorários"), ("link_assinatura", "Link de assinatura"), ("resumo", "Resumo"),
    ("origem", "Origem"), ("anuncio", "Link do anúncio"), ("caso", "Caso (benefício)"), ("link_conversa", "Link da conversa"),
    ("mensagem_lead", "O que o lead disse"), ("motivo", "Motivo (contrato não gerado)"),
]
EXEMPLO = {"nome": "Maria Souza", "telefone": "(11) 98888-7777", "produto": "Auxílio-Acidente", "etapa": "Closer",
           "data_hora": "26/11/2026, 14:32", "valor": "30% no final", "link_assinatura": "https://app.zapsign.com.br/verificar/exemplo",
           "resumo": "📄 Resumo do caso:\nAcidente: Moto, queda no trabalho | Ano: 2023 | Auxílio-doença: Sim, 3 meses | Limitação: joelho\n\n📊 Qualidade do contrato:\nAlta — sequela e auxílio-doença comprovado.\n\n💰 Potencial retorno:\nElevado potencial de êxito, com renda mensal até a aposentadoria.", "origem": "INSTAGRAM",
           "link_conversa": "https://advmidia.wts.chat/redirect?type=SESSION&id=exemplo", "mensagem_lead": "Dá para ser por videochamada?",
           "anuncio": "https://www.instagram.com/p/exemplo/", "caso": "Auxílio-Acidente",
           "motivo": "O modelo de contrato que a IA usa foi excluído na ZapSign. Escolha o modelo novo em Integrações › ZapSign."}


def _config(escritorio: dict[str, Any] | None) -> dict[str, Any]:
    bruto = (escritorio or {}).get("config")
    return bruto if isinstance(bruto, dict) else json.loads(bruto or "{}")


def _canal_para_tela(c: dict[str, Any]) -> dict[str, Any]:
    pode = notificacoes.canal_envia_aviso(c.get("tipo"), c.get("tipo_helena"))
    return {"id": str(c["id"]), "numero": c.get("numero_normalizado"), "nome": c.get("nome_exibicao"),
            "tipo": c.get("tipo"), "tipo_helena": c.get("tipo_helena"), "ativo": bool(c.get("ativo")),
            "agente": c.get("nome_agente"), "oficial": not pode, "pode_enviar": pode and bool(c.get("numero_normalizado"))}


def _numero_de_envio(canais: list[dict[str, Any]], config: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """(canal que envia, escolhido_pela_conta). Sem escolha: o primeiro canal ativo que pode enviar (o mesmo que o envio usa)."""
    escolhido = str(config.get(notificacoes.CONFIG_NUMERO_ENVIO) or "").strip()
    if escolhido:
        numero = notificacoes.normalizar_numero(escolhido)
        canal = next((c for c in canais if escolhido == c["id"] or (numero and c["numero"] == numero)), None)
        if canal:
            return canal, True
    return next((c for c in canais if c["pode_enviar"] and c["ativo"]), None), False


def _destinatarios(config: dict[str, Any], avisos: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Quem recebe (da conta). Conta que ainda não tem a lista: junta os números que estavam em cada aviso."""
    if isinstance(config.get(CONFIG_DESTINATARIOS), list):
        itens = config[CONFIG_DESTINATARIOS]
    else:
        itens = [d for a in avisos for d in (a.get("destinatarios") or [])]
    return [{"rotulo": d.rotulo, "numero": d.numero} for d in notificacoes.filtrar_destinatarios(itens, None)]


async def _eventos_da_conta(repo: Any, id_escritorio: str) -> set[str]:
    from app.gestao.rotas import _eventos_do_escritorio
    return set(_eventos_do_escritorio(await repo.agentes(id_escritorio)))


def _chaves_para_gravar(item: dict[str, Any], eventos: set[str]) -> list[str]:
    presentes = [c for c in item["chaves"] if c in eventos]
    return presentes or item["chaves"][:1]


@api.get("/avisos")
async def ver_avisos(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    esc = ctx.escritorio()
    import asyncio
    from app.gestao.rotas import _eventos_do_escritorio
    escritorio, canais_brutos, avisos, agentes = await asyncio.gather(
        repo.escritorio(esc), repo.canais(esc), repo.notificacoes(esc), repo.agentes(esc))
    config = _config(escritorio)
    canais = [_canal_para_tela(c) for c in canais_brutos if c.get("numero_normalizado")]
    envio, escolhido = _numero_de_envio(canais, config)
    eventos = set(_eventos_do_escritorio(agentes))
    por_tipo = {a["tipo_evento"]: a for a in avisos}
    grupos = []
    for codigo, titulo in GRUPOS:
        itens = []
        for item in CATALOGO:
            if item["grupo"] != codigo or (item.get("so_se_existir") and not any(c in eventos for c in item["chaves"])):
                continue
            salvos = [por_tipo[c] for c in item["chaves"] if c in por_tipo]
            salvo = next((s for s in salvos if s["habilitada"]), salvos[0] if salvos else None)
            itens.append({"chave": item["chave"], "nome": item["nome"], "descricao": item["descricao"], "icone": item["icone"],
                          "ligado": bool(salvo and salvo["habilitada"]), "configurado": bool(salvo), "padrao": item["chave"] in PADRAO,
                          "acoes": item.get("acoes", []), "pausa": bool(item.get("pausa")), "emoji": item.get("emoji", ""), "etapas": item.get("etapas", ""),
                          "nome_interno": (salvo or {}).get("nome") or item["nome"],
                          "modelo": (salvo or {}).get("modelo_mensagem") or item["modelo"], "modelo_padrao": item["modelo"]})
        emoji, sobre = SOBRE_OS_GRUPOS[codigo]
        grupos.append({"chave": codigo, "titulo": titulo, "emoji": emoji, "sobre": sobre, "itens": itens})
    funcao = [a for a in agentes if ((a.get("config") if isinstance(a.get("config"), dict) else json.loads(a.get("config") or "{}"))
                                     .get("funcoes") or {}).get("avisos")]
    from app import grupo_alerta
    from app.gestao import sincronizar_conta
    conta = (await sincronizar_conta.ler_dados_helena(repo.pool, esc)).get("conta") or {}
    return {
        "grupo": grupo_alerta.para_tela(await grupo_alerta.do_escritorio(repo.pool, esc)),
        "grupo_nome_sugerido": grupo_alerta.nome_do_grupo(conta.get("nome") or (escritorio or {}).get("nome")),
        "titular_sugerido": notificacoes.formatar_telefone(conta.get("telefone")) if grupo_alerta.numero_valido(conta.get("telefone")) else None,
        "numero_envio": envio, "numero_escolhido": escolhido, "canais": canais,
        "destinatarios": _destinatarios(config, avisos), "grupos": grupos,
        "antigos": [{"tipo_evento": a["tipo_evento"], "nome": a["nome"], "habilitada": a["habilitada"]}
                    for a in avisos if a["tipo_evento"] not in TODAS_AS_CHAVES],
        "marcadores": [{"chave": k, "rotulo": r} for k, r in MARCADORES], "exemplo": EXEMPLO,
        "agentes": {"total": len(agentes), "com_avisos": [a["nome"] for a in funcao],
                    "sem_avisos": [a["nome"] for a in agentes if a not in funcao]},
    }


class Destinatario(BaseModel):
    rotulo: str = Field(default="", max_length=80)
    numero: str = Field(max_length=40)


class Conta(BaseModel):
    numero_envio: str | None = None                 # id do canal; "" = automático
    destinatarios: list[Destinatario] | None = None


async def _gravar_config(repo: Any, id_escritorio: str, mudancas: dict[str, Any]) -> None:
    await repo.pool.execute(
        "update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || $2::jsonb where id = $1::uuid",
        id_escritorio, json.dumps(mudancas, ensure_ascii=False))


@api.put("/avisos/conta")
async def salvar_conta(dados: Conta, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Número que envia e quem recebe: valem para todos os avisos da conta."""
    repo = _repo(pedido)
    esc = ctx.escritorio()
    canais = [_canal_para_tela(c) for c in await repo.canais(esc) if c.get("numero_normalizado")]
    config = _config(await repo.escritorio(esc))
    mudancas: dict[str, Any] = {}
    if dados.numero_envio is not None:
        if dados.numero_envio:
            canal = next((c for c in canais if c["id"] == dados.numero_envio), None)
            if not canal:
                raise HTTPException(404, "Número não encontrado nesta conta.")
            if not canal["pode_enviar"]:
                raise HTTPException(400, "Número oficial: o WhatsApp só permite mensagens aprovadas. Escolha um número não oficial.")
        mudancas[notificacoes.CONFIG_NUMERO_ENVIO] = dados.numero_envio or None
    envio, _ = _numero_de_envio(canais, {**config, **mudancas})
    if dados.destinatarios is not None:
        for d in dados.destinatarios:
            if not d.numero.strip():
                continue
            numero = notificacoes.normalizar_numero(d.numero) or ""
            if len(numero) < 12 or len(numero) > 15:
                raise HTTPException(400, f"Número inválido: {d.numero}. Use DDD (e DDI, se não for do Brasil).")
            if envio and numero == envio["numero"]:
                raise HTTPException(400, "O número que envia os avisos não pode estar entre quem recebe.")
        lista = notificacoes.filtrar_destinatarios([d.model_dump() for d in dados.destinatarios], (envio or {}).get("numero"))
        if len(lista) > MAX_DESTINATARIOS:
            raise HTTPException(400, f"No máximo {MAX_DESTINATARIOS} pessoas.")
        mudancas[CONFIG_DESTINATARIOS] = [{"rotulo": d.rotulo, "numero": d.numero} for d in lista]
    if not mudancas:
        return {"ok": True}
    await _gravar_config(repo, esc, mudancas)
    if CONFIG_DESTINATARIOS in mudancas:
        # O envio lê a lista de cada aviso: todos os avisos da conta passam a ter a mesma lista.
        await repo.pool.execute("update agentesia_notificacoes set destinatarios = $2::jsonb where id_escritorio = $1::uuid",
                                esc, json.dumps(mudancas[CONFIG_DESTINATARIOS], ensure_ascii=False))
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=esc, tabela="agentesia_escritorios", id_registro=esc,
                                   acao="alterou", resumo="Avisos no WhatsApp: " + ", ".join(
                                       (["número de envio"] if notificacoes.CONFIG_NUMERO_ENVIO in mudancas else [])
                                       + (["quem recebe"] if CONFIG_DESTINATARIOS in mudancas else [])),
                                   antes={k: config.get(k) for k in mudancas}, depois=mudancas)
    return {"ok": True}


async def _gravar_aviso(repo: Any, ctx: Contexto, item: dict[str, Any], eventos: set[str], destinatarios: list[dict[str, str]],
                        *, ligado: bool | None = None, modelo: str | None = None, nome: str | None = None) -> None:
    for tipo in _chaves_para_gravar(item, eventos) if ligado is not False else item["chaves"]:
        antes = await repo.notificacao(ctx.escritorio(), tipo)
        if not antes and ligado is False:
            continue                                         # desligar o que nunca existiu: nada a gravar
        salvo = await repo.salvar_notificacao(
            ctx.escritorio(), tipo, nome=(nome or (antes or {}).get("nome") or item["nome"]).strip()[:120],
            habilitada=ligado if ligado is not None else bool((antes or {}).get("habilitada", False)),
            modelo_mensagem=(modelo or (antes or {}).get("modelo_mensagem") or item["modelo"]).strip()[:2000],
            destinatarios=destinatarios)
        mudou = not antes or antes["habilitada"] != salvo["habilitada"] or antes["modelo_mensagem"] != salvo["modelo_mensagem"] \
            or antes["nome"] != salvo["nome"]
        if mudou:
            await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_notificacoes",
                                           id_registro=salvo["id"], acao="alterou" if antes else "criou",
                                           resumo=f"Aviso \"{salvo['nome']}\" " + ("ligado" if salvo["habilitada"] else "desligado"),
                                           antes=antes, depois=salvo)


class Ligados(BaseModel):
    ligados: list[str] = Field(default_factory=list)       # chaves do catálogo que ficam ligadas; as outras desligam


@api.put("/avisos/ligados")
async def salvar_ligados(dados: Ligados, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """"Gerenciar avisos": marca quais ficam ligados (o resto desliga). Usa quem recebe e o número da conta."""
    repo = _repo(pedido)
    desconhecidos = [c for c in dados.ligados if c not in POR_CHAVE]
    if desconhecidos:
        raise HTTPException(400, f"Aviso desconhecido: {desconhecidos[0]}.")
    eventos = await _eventos_da_conta(repo, ctx.escritorio())
    config = _config(await repo.escritorio(ctx.escritorio()))
    destinatarios = _destinatarios(config, await repo.notificacoes(ctx.escritorio()))
    for item in CATALOGO:
        await _gravar_aviso(repo, ctx, item, eventos, destinatarios, ligado=item["chave"] in dados.ligados)
    # Avisos fora do catálogo (o genérico "qualquer sinal", tipos que não existem mais): desligam junto, para não
    # duplicar com os da lista. Continuam aparecendo em "antigos" para apagar.
    await repo.pool.execute(
        "update agentesia_notificacoes set habilitada = false where id_escritorio = $1::uuid and habilitada and not (tipo_evento = any($2::text[]))",
        ctx.escritorio(), sorted(TODAS_AS_CHAVES))
    return {"ok": True, "ligados": len(set(dados.ligados))}


class AvisoItem(BaseModel):
    ligado: bool | None = None
    modelo: str | None = Field(default=None, min_length=3, max_length=2000)
    nome: str | None = Field(default=None, min_length=2, max_length=120)


@api.put("/avisos/item/{chave}")
async def salvar_item(chave: str, dados: AvisoItem, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Liga/desliga um aviso ou troca o texto (e o nome interno) dele."""
    item = POR_CHAVE.get(chave)
    if not item:
        raise HTTPException(404, "Aviso desconhecido.")
    repo = _repo(pedido)
    eventos = await _eventos_da_conta(repo, ctx.escritorio())
    config = _config(await repo.escritorio(ctx.escritorio()))
    destinatarios = _destinatarios(config, await repo.notificacoes(ctx.escritorio()))
    await _gravar_aviso(repo, ctx, item, eventos, destinatarios, ligado=dados.ligado, modelo=dados.modelo, nome=dados.nome)
    return {"ok": True}


@api.post("/avisos/item/{chave}/teste")
async def testar_item(chave: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Manda o aviso (texto salvo, dados de exemplo) para quem recebe, pelo número de envio da conta."""
    item = POR_CHAVE.get(chave)
    if not item:
        raise HTTPException(404, "Aviso desconhecido.")
    repo = _repo(pedido)
    esc = ctx.escritorio()
    escritorio, canais_brutos, avisos = await repo.escritorio(esc), await repo.canais(esc), await repo.notificacoes(esc)
    from app import grupo_alerta
    id_grupo = await grupo_alerta.grupo_ativo(repo.pool, esc)
    if id_grupo:                                   # grupo de alerta: o teste vai no grupo, pelo número da LawChat
        salvo = next((a for a in avisos if a["tipo_evento"] in item["chaves"]), None)
        texto = "🧪 *TESTE*\n" + notificacoes.renderizar_modelo((salvo or {}).get("modelo_mensagem") or item["modelo"], EXEMPLO)
        await repo.enfileirar_acao(id_escritorio=esc, tipo="notificar", chave_unica=f"teste-aviso:{chave}:grupo:{int(time.time())}",
                                   dados={"via": "grupo", "grupo": id_grupo, "para": id_grupo, "rotulo": "Grupo de alerta",
                                          "texto": texto, "evento": item["chaves"][0]})
        return {"texto": texto, "enfileirados": 1, "grupo": True}
    config = _config(escritorio)
    canais = [_canal_para_tela(c) for c in canais_brutos if c.get("numero_normalizado")]
    envio, _ = _numero_de_envio(canais, config)
    if not envio or not envio["pode_enviar"]:
        raise HTTPException(409, "Escolha um número de envio não oficial antes de testar.")
    destinatarios = [d for d in notificacoes.filtrar_destinatarios(_destinatarios(config, avisos), envio["numero"])]
    if not destinatarios:
        raise HTTPException(409, "Cadastre quem recebe os avisos antes de testar.")
    salvo = next((a for a in avisos if a["tipo_evento"] in item["chaves"]), None)
    texto = "🧪 *TESTE*\n" + notificacoes.renderizar_modelo((salvo or {}).get("modelo_mensagem") or item["modelo"], EXEMPLO)
    marca = int(time.time())
    for d in destinatarios:
        await repo.enfileirar_acao(id_escritorio=esc, tipo="notificar", chave_unica=f"teste-aviso:{chave}:{d.numero}:{marca}",
                                   dados={"de": envio["numero"], "para": d.numero, "rotulo": d.rotulo, "texto": texto,
                                          "tipo_canal": envio["tipo"], "evento": item["chaves"][0]})
    return {"texto": texto, "enfileirados": len(destinatarios)}


# ------------------------------------------------------------------ grupo de alerta (033, dono 17/12)
class NovoGrupo(BaseModel):
    titular: str = Field(max_length=40)
    extras: list[str] = Field(default_factory=list, max_length=20)


async def _nome_escritorio(repo: Any, esc: str) -> str | None:
    from app.gestao import sincronizar_conta
    conta = (await sincronizar_conta.ler_dados_helena(repo.pool, esc)).get("conta") or {}
    return conta.get("nome") or ((await repo.escritorio(esc)) or {}).get("nome")


def _numeros(lista: list[str]) -> list[str]:
    from app import grupo_alerta
    saida = []
    for bruto in lista:
        if not str(bruto or "").strip():
            continue
        numero = grupo_alerta.numero_valido(bruto)
        if not numero:
            raise HTTPException(400, f"Número inválido: {bruto}. Use DDD (e DDI, se não for do Brasil).")
        saida.append(numero)
    return list(dict.fromkeys(saida))


@api.post("/avisos/grupo")
async def criar_grupo(dados: NovoGrupo, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Cria o grupo de alerta da conta pelo número da LawChat (um por conta), com o titular e quem mais for dito."""
    from app import grupo_alerta
    from app.gestao.relatorio_diario import ErroZapi
    repo = _repo(pedido)
    esc = ctx.escritorio()
    if await grupo_alerta.do_escritorio(repo.pool, esc):
        raise HTTPException(409, "Esta conta já tem o grupo de alerta. Use o link de convite para chamar mais gente.")
    titular = _numeros([dados.titular])
    if not titular:
        raise HTTPException(400, "Informe o WhatsApp do titular.")
    extras = [n for n in _numeros(dados.extras) if n != titular[0]]
    nome = await _nome_escritorio(repo, esc)
    try:
        criado = await grupo_alerta.criar(repo.pool, esc, nome_escritorio=nome, titular=titular[0], extras=extras,
                                          id_usuario=ctx.id_usuario)
    except grupo_alerta.SemZapi as erro:
        raise HTTPException(503, f"O número da LawChat não está conectado ({erro}). Fale com o suporte.") from erro
    except ErroZapi as erro:
        raise HTTPException(502, f"O WhatsApp não criou o grupo: {erro}") from erro
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=esc, tabela="agentesia_grupo_alerta", id_registro=esc,
                                   acao="criou", resumo=f"Grupo de alerta criado ({grupo_alerta.nome_do_grupo(nome)})",
                                   antes=None, depois={"id_grupo": criado["id_grupo"], "participantes": 1 + len(extras)})
    return {"ok": True, **criado, "grupo": grupo_alerta.para_tela(await grupo_alerta.do_escritorio(repo.pool, esc))}


class Membros(BaseModel):
    numeros: list[str] = Field(min_length=1, max_length=20)


@api.post("/avisos/grupo/membros")
async def adicionar_membros(dados: Membros, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Adiciona pessoas ao grupo; quem não puder ser adicionado direto recebe o convite no privado."""
    from app import grupo_alerta
    from app.gestao.relatorio_diario import ErroZapi
    repo = _repo(pedido)
    numeros = _numeros(dados.numeros)
    if not numeros:
        raise HTTPException(400, "Informe ao menos um número.")
    try:
        ok = await grupo_alerta.adicionar(repo.pool, ctx.escritorio(), numeros)
    except LookupError as erro:
        raise HTTPException(404, "Crie o grupo de alerta primeiro.") from erro
    except grupo_alerta.SemZapi as erro:
        raise HTTPException(503, f"O número da LawChat não está conectado ({erro}).") from erro
    except ErroZapi as erro:
        raise HTTPException(502, f"O WhatsApp não adicionou: {erro}") from erro
    return {"ok": ok, "adicionados": len(numeros)}


@api.post("/avisos/grupo/novo-link")
async def gerar_novo_link(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Gera outro link de convite (o anterior para de funcionar) e atualiza a descrição do grupo."""
    from app import grupo_alerta
    from app.gestao.relatorio_diario import ErroZapi
    repo = _repo(pedido)
    esc = ctx.escritorio()
    try:
        link = await grupo_alerta.novo_link(repo.pool, esc, await _nome_escritorio(repo, esc))
    except LookupError as erro:
        raise HTTPException(404, "Crie o grupo de alerta primeiro.") from erro
    except grupo_alerta.SemZapi as erro:
        raise HTTPException(503, f"O número da LawChat não está conectado ({erro}).") from erro
    except ErroZapi as erro:
        raise HTTPException(502, f"O WhatsApp não gerou o link: {erro}") from erro
    return {"link": link}


# ------------------------------------------------------------------ grupo que já existe (só equipe LawChat, dono 17/12)
@api.get("/admin/grupo-alerta/grupos")
async def grupos_existentes(pedido: Request, ctx: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    """Grupos em que o número da LawChat já está (para vincular um a uma conta). Só a equipe LawChat vê: a lista
    tem os grupos de todos os escritórios."""
    from app import grupo_alerta
    from app.gestao.relatorio_diario import ErroZapi
    try:
        return await grupo_alerta.grupos_da_lawchat(_repo(pedido).pool)
    except grupo_alerta.ListandoGrupos as erro:
        raise HTTPException(425, "O WhatsApp ainda está listando os grupos. Tente de novo em um minuto.") from erro
    except grupo_alerta.SemZapi as erro:
        raise HTTPException(503, f"O número da LawChat não está conectado ({erro}).") from erro
    except ErroZapi as erro:
        raise HTTPException(502, f"O WhatsApp não listou os grupos: {erro}") from erro


class Vinculo(BaseModel):
    id_grupo: str = Field(min_length=5, max_length=60)
    titular: str | None = Field(default=None, max_length=40)


@api.post("/admin/grupo-alerta/{id_escritorio}/vincular")
async def vincular_grupo(id_escritorio: str, dados: Vinculo, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Usa um grupo existente como o grupo de alerta da conta: troca nome, foto e descrição e põe a LawChat como admin."""
    from app import grupo_alerta
    from app.gestao.relatorio_diario import ErroZapi
    repo = _repo(pedido)
    if not await repo.escritorio(id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    if not dados.id_grupo.endswith("-group"):
        raise HTTPException(400, "Isso não é um grupo do WhatsApp.")
    outro = await repo.pool.fetchval("select id_escritorio::text from agentesia_grupo_alerta where id_grupo = $1 and id_escritorio <> $2::uuid",
                                     dados.id_grupo, id_escritorio)
    if outro:
        raise HTTPException(409, "Esse grupo já é o grupo de alerta de outra conta.")
    titular = _numeros([dados.titular])[0] if dados.titular and dados.titular.strip() else None
    antes = await grupo_alerta.do_escritorio(repo.pool, id_escritorio)
    try:
        feito = await grupo_alerta.vincular(repo.pool, id_escritorio, dados.id_grupo, nome_escritorio=await _nome_escritorio(repo, id_escritorio),
                                            titular=titular, id_usuario=ctx.id_usuario)
    except grupo_alerta.SemZapi as erro:
        raise HTTPException(503, f"O número da LawChat não está conectado ({erro}).") from erro
    except ErroZapi as erro:
        raise HTTPException(502, f"A Z-API recusou: {erro}") from erro
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_grupo_alerta",
                                   id_registro=id_escritorio, acao="alterou" if antes else "criou",
                                   resumo=f"Grupo de alerta vinculado a um grupo existente ({feito['nome']})",
                                   antes={"id_grupo": (antes or {}).get("id_grupo")}, depois={"id_grupo": dados.id_grupo, **feito["passos"]})
    return {"ok": True, **feito, "grupo": grupo_alerta.para_tela(await grupo_alerta.do_escritorio(repo.pool, id_escritorio))}
