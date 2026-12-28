"""A foto do lead que o painel de comandos mostra e por que a IA ficaria calada. Só leitura."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from typing import Any

from app.comandos.base import Comando, agora, quando
from app.gestao import rastro
from app.gestao.rotas_controle_ia import MOTIVOS as MOTIVOS_DA_TELA
from app.gestao.rotas_execucoes import _CLASSIFICACAO, _COLUNAS_RESULTADO, _RESULTADO, IGNORADOS, _resultado
from app.gestao.rotas_reprocessar import CASA_FALOU

FOLGA_DA_VOLTA = timedelta(minutes=5)          # quanto a IA leva, no máximo, para voltar depois que a pausa vence

MOTIVOS = {
    **MOTIVOS_DA_TELA,
    "contrato_assinado": "Contrato assinado", "desqualificado:fim": "Lead desqualificado",
    "engano": "O lead disse que foi engano", "sem_resposta_followup": "Não respondeu a nenhum follow-up",
    "rajada": "Muitas mensagens seguidas: a IA esperou", "trava_persistente": "A IA foi barrada duas vezes e chamou a equipe",
    "trocas_demais": "Trocou de etapa vezes demais", "numero_sem_whatsapp": "O número não tem WhatsApp",
    "fora_do_tema_repetido": "Conversa fora do tema", "sinal:analise_humana": "Passou para a análise da equipe",
}

_FOTO = f"""
    select l.id::text, l.id_agente::text, l.id_canal::text, l.estado, l.motivo_estado, l.pausado_ate, l.id_sessao_helena, l.responder_apos,
           coalesce(l.processando_ate > now(), false) as respondendo,
           ct.nome, ct.telefone_normalizado as telefone, et.codigo as etapa, et.tipo as tipo_etapa, ag.nome as agente, ag.produto,
           ag.config as config_agente,
           ca.tipo as tipo_canal, (es.ia_desligada or es.situacao <> 'ativo') as ia_desligada_escritorio,
           fala.id::text as fala_id, fala.enviada_em as fala_em, fala.tipo as fala_tipo, fala.texto as fala_texto,
           fala.texto_extraido as fala_extraido, casa.id::text as casa_id, casa.enviada_em as casa_em,
           casa.autor as casa_autor,
           (select count(*) from agentesia_mensagens m
             where m.id_lead = l.id and m.autor = 'lead' and m.id_turno is null) as esperando,
           fu.id::text as followup_id, fu.agendado_para as followup_em, fu.motivo as followup_motivo,
           fu.passo as followup_passo, fu.situacao as followup_situacao
      from agentesia_leads l
      join agentesia_contatos ct on ct.id = l.id_contato
      join agentesia_canais ca on ca.id = l.id_canal
      join agentesia_escritorios es on es.id = l.id_escritorio
      left join agentesia_agentes ag on ag.id = l.id_agente
      left join agentesia_agente_etapas et on et.id = l.id_etapa
      left join lateral (select m.id, m.enviada_em, m.tipo, m.texto, m.texto_extraido from agentesia_mensagens m
                          where m.id_lead = l.id and m.autor = 'lead' order by m.enviada_em desc, m.registrada_em desc limit 1) fala on true
      left join lateral (select s.id, s.enviada_em, s.autor from agentesia_mensagens s where s.id_lead = l.id and {CASA_FALOU}
                         order by s.enviada_em desc, s.registrada_em desc limit 1) casa on true
      left join lateral (select f.* from agentesia_followups f
                          where f.id_lead = l.id and f.situacao in ('pendente', 'reservado') limit 1) fu on true
     where l.id = $1::uuid and l.id_escritorio = $2::uuid"""


async def carregar(pool: Any, id_escritorio: str, id_lead: str) -> dict[str, Any] | None:
    linha = await pool.fetchrow(_FOTO, id_lead, id_escritorio)
    if linha is None:
        return None
    lead = dict(linha)
    config = lead["config_agente"]
    lead["config_agente"] = json.loads(config) if isinstance(config, str) else config or {}
    lead["nomes_etapas"] = rastro.nomes_das_etapas(lead["config_agente"])
    lead["sem_resposta"] = bool(lead["fala_em"] and (not lead["casa_em"] or lead["casa_em"] < lead["fala_em"]))
    return lead


def visto(lead: dict[str, Any]) -> dict[str, str]:
    """O que a tela viu. Volta no clique: se mudou no meio, o comando não roda no escuro."""
    return {"ia": f"{lead['estado']}|{lead['motivo_estado']}|{lead['pausado_ate']}", "etapa": str(lead["etapa"]),
            "fala": str(lead["fala_id"]), "casa": str(lead["casa_id"]),
            "followup": f"{lead['followup_id']}|{lead['followup_em']}|{lead['followup_situacao']}"}


MUDOU = {"ia": "a IA foi ligada ou desligada", "etapa": "a etapa mudou", "fala": "o lead mandou outra mensagem",
         "casa": "saiu uma mensagem nova para o lead", "followup": "o follow-up mudou"}


def ia_atende(lead: dict[str, Any], codigo: str | None, tipo: str | None) -> bool:
    """A IA responde quem está nesta etapa? No catálogo, só na que é papel do agente (a régua do motor); nos outros
    produtos, em todas menos o fim do funil."""
    from app.cerebro import produto as produtos

    if lead["produto"] == "catalogo":
        return codigo in produtos.carregar("catalogo", lead["config_agente"]).papeis
    return tipo != "terminal"


def nome_da_etapa(lead: dict[str, Any], codigo: str | None = None) -> str:
    codigo = codigo or lead["etapa"]
    if not codigo:
        return "Sem etapa"
    return str(lead["nomes_etapas"].get(codigo) or codigo.replace("_", " ").capitalize()).split("—")[0].strip()


def motivo_legivel(motivo: str | None) -> str:
    if not motivo:
        return ""
    if motivo in MOTIVOS:
        return MOTIVOS[motivo]
    if motivo.startswith("analise_manual"):
        return "Passou para a análise da equipe"
    return motivo.split(":")[-1].replace("_", " ").capitalize()


def estado_da_ia(lead: dict[str, Any]) -> tuple[str, str, str]:
    """(situação, motivo, tom) para o visor."""
    motivo, volta = motivo_legivel(lead["motivo_estado"]), lead["pausado_ate"]
    if lead["estado"] == "encerrado":
        return "Encerrada", motivo, "ruim"
    if lead["estado"] == "pausado":
        if volta and volta > agora():
            return f"Em pausa até {quando(volta)}", motivo, "atencao"
        if volta:
            return "Em pausa", "; ".join(p for p in (motivo, f"o prazo venceu {quando(volta)}, volta quando o lead escrever") if p), "atencao"
        return "Desligada", motivo, "ruim"
    if lead["ia_desligada_escritorio"]:
        return "Desligada", "O escritório inteiro está com a IA desligada", "ruim"
    return "Ligada", "", "bom"


def ligada_em(lead: dict[str, Any], momento: datetime) -> bool:
    """A IA deste lead estará ligada em `momento`? A pausa com prazo acaba sozinha (varredura de minuto em minuto do app "ia");
    a que venceu há horas e não voltou só volta quando o lead escrever (ia_controle.HORAS_VOLTA_SOZINHA)."""
    if lead["estado"] == "ativo":
        return True
    volta = lead["pausado_ate"]
    return bool(lead["estado"] == "pausado" and volta and agora() - FOLGA_DA_VOLTA < volta < momento - FOLGA_DA_VOLTA)


# Um texto por motivo do motor (app/pipeline), já com o que a pessoa pode fazer.
CALADA = {
    "escritorio_inativo": "A conta deste escritório está desativada.",
    "ia_desligada_no_escritorio": "A IA está desligada no escritório inteiro. Isso se liga no painel, não por lead.",
    "canal_sem_agente": "Este número não tem agente: quem atende é a equipe.",
    "agente_pausado": "O agente deste número está pausado no painel.",
    "agente_sem_etapa": "O lead está sem etapa neste agente. Escolha uma em Mudar etapa.",
    "modo_teste": "O agente está em modo teste e este número não está na lista de teste.",
    "etapa_terminal": "O lead está numa etapa em que a IA não atende mais. Mude a etapa antes.",
    "sem_prompt": "A etapa do lead está sem instrução cadastrada no agente.",
    "equipe_respondeu": "A equipe já respondeu depois da última mensagem do lead: a IA não fala por cima.",
    "equipe_atendendo": "A equipe está conduzindo esta conversa: a IA fica calada para não falar por cima.",
    "horario_da_equipe": "Agora é horário da equipe: neste escritório a IA só atende fora dele.",
    "janela_fechada": "Número oficial: quando o escritório abrir já terão passado 24 h da última mensagem do lead.",
    "contrato_assinado": "O contrato já está assinado: quem fala com o cliente é a equipe.",
    "limite_de_consumo": "O limite de consumo do mês deste escritório acabou.",
    "sem_saldo": "O escritório está sem crédito de IA.",
}


async def por_que_calada(c: Comando, ids: list[str] | None = None, *, como_ativa: bool = False) -> list[dict[str, Any]]:
    """Por que a IA não responderia agora: as regras do próprio motor (app/pipeline._um_turno_decidir), na ordem dele, sem
    gravar nada. ids: as mensagens que voltariam para a fila (sem isso, as que já esperam). como_ativa: e se a IA do lead
    estivesse ligada? Cada item: {codigo, texto, segura}; segura=True só atrasa (a resposta sai em `ate`)."""
    from app import consumo, horario
    from app.banco.postgres import RepositorioPostgres
    from app.memoria import CONVERSA_INTEIRA
    from app.pipeline import Atendimento

    repo = RepositorioPostgres(c.pool)
    motor = Atendimento(repo, None, c.estado.cfg, digitar=False)          # só para consultar as regras: nenhum turno roda aqui
    lead, escritorio, agente, pendentes, historico = await asyncio.gather(
        repo.lead(c.id_lead), repo.escritorio(c.id_escritorio), repo.agente_do_canal(c.lead["id_canal"]),
        repo.mensagens_pendentes(c.id_lead), repo.historico(c.id_lead, CONVERSA_INTEIRA))
    com_limite = bool(consumo.config_do_limite(escritorio.config)["mensal_usd"])
    religada, assinou, sem_saldo, gasto = await asyncio.gather(
        motor._religada_em(c.id_lead), motor._assinou_pela_equipe(c.id_lead), repo.bloqueado_por_saldo(c.id_escritorio),
        repo.gasto_desde(c.id_escritorio, consumo.inicio_do_mes()) if com_limite else asyncio.sleep(0, 0.0))
    if como_ativa:
        lead.estado, lead.motivo_estado, lead.pausado_ate = "ativo", None, None
        religada = agora()
    if ids is not None:
        todas = sorted([*historico, *pendentes], key=lambda m: m.enviada_em)
        pendentes = [m for m in todas if str(m.id) in ids]
        historico = [m for m in todas if str(m.id) not in ids]
    etapa = agente.etapa_por_id(lead.id_etapa) if agente else None
    modo = agente.modo if agente else "teste"

    achados: list[dict[str, Any]] = []

    def anotar(codigo: str, texto: str = "", ate: datetime | None = None) -> None:
        achados.append({"codigo": codigo, "texto": texto or CALADA.get(codigo) or IGNORADOS.get(codigo) or codigo,
                        "segura": ate is not None, "ate": ate})

    nao_atende = motor._por_que_nao_atende(escritorio, agente, lead, etapa, modo)
    if not nao_atende and not ia_atende(c.lead, c.lead["etapa"], c.lead["tipo_etapa"]):
        nao_atende = "etapa_terminal"          # produto fora do catálogo: o motor não segura sozinho o fim do funil
    if nao_atende and nao_atende.startswith("lead_"):
        situacao, motivo, _ = estado_da_ia({**c.lead, "ia_desligada_escritorio": False})
        anotar(nao_atende, f"A IA deste lead está {situacao[0].lower()}{situacao[1:]}" + (f" ({motivo})." if motivo else "."),
               lead.pausado_ate)
    elif nao_atende:
        anotar(nao_atende)
    fora, abre_em = horario.decidir(escritorio.config) if modo == "producao" else (None, None)
    if fora == "fora_do_horario" and abre_em and await motor._janela_fecha_antes(lead, pendentes, abre_em):
        fora = "janela_fechada"
    if fora == "fora_do_horario":
        anotar(fora, f"Fora do horário do escritório: a resposta sai {quando(abre_em)}, quando ele abrir.", abre_em)
    elif fora:
        anotar(fora)
    if lead.estado == "ativo" and pendentes and fora in (None, "fora_do_horario"):
        conversa = sorted([*historico, *pendentes], key=lambda m: m.enviada_em or agora())
        if await motor._equipe_falou_por_ultimo(lead.id, pendentes, historico):
            anotar("equipe_respondeu")
        elif not fora and motor._equipe_atendendo(conversa, motor._horas_equipe_atendendo(agente), religada):
            anotar("equipe_atendendo")
    if nao_atende != "etapa_terminal" and assinou:
        anotar("contrato_assinado")
    if sem_saldo:
        anotar("sem_saldo")
    elif com_limite and consumo.avaliar(gasto, escritorio.config).bloqueado:
        anotar("limite_de_consumo")
    return achados


async def ultimo_turno(pool: Any, id_lead: str, desde: datetime | None = None) -> dict[str, Any] | None:
    """A última vez que a IA rodou neste lead e o resultado em português (o mesmo da tela Execuções)."""
    linha = await pool.fetchrow(
        f"""select t.id::text, t.situacao, t.motivo, t.iniciado_em, t.concluido_em, {_RESULTADO} as resultado, {_COLUNAS_RESULTADO}
              from agentesia_turnos t {_CLASSIFICACAO}
             where t.id_lead = $1::uuid and t.modo <> 'laboratorio' and ($2::timestamptz is null or t.iniciado_em >= $2)
             order by t.iniciado_em desc limit 1""", id_lead, desde)
    if linha is None:
        return None
    return {**_resultado(linha), "id": linha["id"], "situacao": linha["situacao"], "motivo": linha["motivo"],
            "em": linha["concluido_em"] or linha["iniciado_em"]}
