"""Agendar e cancelar o follow-up do lead.

Dois jeitos de agendar, os dois pelo serviço que já existe:
  - a IA escreve na hora marcada (app/followup/servico.agendar_pela_equipe): o disparador de sempre envia;
  - mensagem pronta (app/agendador, o "Mensagem Agendada"): sai exatamente o texto escrito aqui.
O disparador só confere as regras na hora do envio. Aqui elas são conferidas antes (por_que_nao_sai), para a equipe não
marcar um follow-up que nunca vai sair.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.banco.postgres import token_helena
from app.comandos import lead as do_lead
from app.comandos.base import DE_QUEM, Comando, Funcao, Recusa, agora, aviso, faz, feito, linha, previa, quando
from app.followup import agente as agente_fu
from app.followup import regras
from app.followup import servico as fu
from app.gestao import rotas_agendador
from app.gestao.rotas_followup import motivo_legivel
from app.notificacoes import fuso

JANELA_DA_META = timedelta(hours=regras.JANELA_OFICIAL_H)
MAX_DIAS = 180
NA_FILA = ["pendente", "aguardando"]

NAO_SAI = {
    "followup_desligado": "O follow-up da IA está desligado neste agente.",
    "ia_desligada_no_escritorio": "A IA está desligada no escritório inteiro.",
    "agente_pausado": "O agente deste número está pausado no painel.",
    "modo_teste": "O agente está em modo teste e este número não está na lista de teste.",
    "lead_desqualificado": "O lead está em Desqualificado: a IA não chama de novo. Mude a etapa antes, se for o caso.",
    "etapa_sem_followup": "A etapa em que o lead está não tem follow-up da IA.",
    "lead_pediu_para_parar": "O lead pediu para não receber mais mensagens.",
    "contrato_assinado": "O contrato já está assinado: a IA não manda follow-up.",
    "contrato_com_a_equipe": "O contrato deste lead deu erro e está com a equipe: a IA não cobra.",
    "lead_sem_atendimento": "O lead não tem atendimento aberto na Helena.",
    "whatsapp_nao_entrega": "As últimas mensagens não foram entregues neste WhatsApp: o follow-up também não chegaria.",
    "mensagem_agendada": "Há mensagem pronta na fila para este contato: enquanto ela não sair, a IA não manda follow-up.",
    "sem_saldo": "O escritório está sem crédito de IA.",
    "limite_sem_resposta": "O lead nunca respondeu e já recebeu o máximo de follow-ups permitido.",
    "escritorio_sem_conexao_whatsapp": "O escritório está sem a conexão do WhatsApp (o token da Helena, em Integrações).",
    "lead_nao_sabe_ler": "O lead disse que não sabe ler e o follow-up da IA é escrito. Vale ligar ou mandar áudio.",
    "conversa_encerrada": "O atendimento já se despediu deste lead e ele não escreveu depois.",
    "lead_sem_acidente": "O lead disse que não teve acidente.",
    "caso_para_conferir": "O lead já tem advogado, já é aposentado ou já recebe o benefício. Confira o caso antes.",
    "contrato_sem_link": "O lead está em Assinatura, mas não há link de contrato na conversa.",
    "lead_quer_presencial": "O lead disse que quer atendimento presencial ou que não segue pelo online.",
    "lead_recusou_seguir": "O lead disse que não quer seguir.",
    "pendencia_da_casa": "O lead espera uma resposta da equipe (a OAB do advogado ou o contrato prometido).",
    "janela_fechada_sem_modelo": "Número oficial: nesse dia já terão passado 24 h da última mensagem do lead e esta etapa não "
                                 "tem mensagem aprovada da Meta escolhida no agente.",
}


async def por_que_nao_sai(pool: Any, lead: dict[str, Any], config: regras.Config, momento: datetime) -> str | None:
    """Por que o disparador não mandaria o toque marcado para `momento` (None = manda): as regras de
    servico.Disparador._processar, na ordem dele e pelas mesmas funções. O teste de paridade (tests/test_comandos_followup)
    segura os dois juntos."""
    disparador = _so_regras(pool)
    toque = {"id_lead": lead["id"], "base": agora(), "passo": 0, "motivo": fu.MOTIVO_DA_EQUIPE}
    motivo, passo, token, historico = await asyncio.gather(
        fu.motivo_para_nao_mandar(pool, toque, lead, config), fu.passo_da_equipe(pool, lead, config, momento),
        token_helena(pool, lead["id_escritorio"]), disparador._historico(lead["id"]))
    if motivo:
        return motivo
    if passo is None:
        return "limite_sem_resposta"
    if not token:
        return "escritorio_sem_conexao_whatsapp"
    if modelo_aprovado(lead, config, passo, momento) and not disparador._tem_escolhidas(lead, config):
        return "janela_fechada_sem_modelo"
    if agente_fu.nao_quer_contato(historico):
        return "lead_pediu_para_parar"
    if agente_fu.nao_sabe_ler(historico):
        return "lead_nao_sabe_ler"
    if agente_fu.casa_encerrou(historico):
        return "conversa_encerrada"
    if lead["etapa"] in fu.ETAPAS_DE_VENDA and fu._e_auxilio_acidente(lead) and agente_fu.disse_que_nao_teve_acidente(historico):
        return "lead_sem_acidente"
    if fu._caso_que_nao_cabe(lead):
        return "caso_para_conferir"
    tem_link = await disparador._tem_link_do_contrato(lead["id"], historico)
    if lead["etapa"] == "assinatura" and not tem_link:
        return "contrato_sem_link"
    if agente_fu.presencial_ou_desistiu(agente_fu.falas_finais_do_lead(historico)):
        return "lead_quer_presencial"
    if await _recusou(disparador, lead, historico):
        return "lead_recusou_seguir"
    falta = agente_fu.pendencia_da_casa(historico)
    return "pendencia_da_casa" if falta and not (falta == "contrato" and tem_link) else None


def _so_regras(pool: Any) -> fu.Disparador:
    """O disparador só para consultar as regras dele: sem modelo e sem WhatsApp, nada sai daqui."""
    return fu.Disparador(pool, None, "")  # type: ignore[arg-type]


async def _recusou(disparador: fu.Disparador, lead: dict[str, Any], historico: list[dict[str, Any]]) -> bool:
    fala, _ = agente_fu.fala_que_vale(historico, lead.get("ultima_mensagem_lead_em"))
    return bool(agente_fu.recusa_na_fala(fala, agente_fu.pergunta_antes_da_fala(historico)) or agente_fu.disse_nao_a_ajuda(historico)
                or agente_fu.recusou_seguir(historico) or await disparador._recusou_no_atendimento(lead["id"]))


async def cuidados(pool: Any, lead: dict[str, Any]) -> list[str]:
    """A mensagem pronta sai mesmo contra as regras da IA: quem decide é a equipe, mas vendo isto antes."""
    disparador = _so_regras(pool)
    historico, ultima = await asyncio.gather(disparador._historico(lead["id"]), fu.ultima_do_lead(pool, lead["id"]))
    if regras.pediu_para_parar(ultima) or agente_fu.nao_quer_contato(historico):
        return [NAO_SAI["lead_pediu_para_parar"]]
    return [NAO_SAI["lead_recusou_seguir"]] if await _recusou(disparador, lead, historico) else []


def modelo_aprovado(lead: dict[str, Any], config: regras.Config, passo: int, momento: datetime) -> bool:
    """O toque sai como mensagem aprovada da Meta? (janela de 24 h fechada no número oficial ou passo de modelo)"""
    fala = lead["ultima_mensagem_lead_em"]
    fechada = lead["tipo_canal"] == "oficial" and (not fala or momento - fala >= JANELA_DA_META)
    return fechada or config.passos[passo].modo == "modelo"


async def hora_do_envio(pool: Any, lead: dict[str, Any], config: regras.Config, pedido: datetime) -> tuple[datetime, str]:
    """(quando sai de verdade, por que mudou): o disparador respeita o expediente do follow-up, o intervalo mínimo depois da
    última mensagem e a folga depois do lembrete de assinatura."""
    momento, motivo = pedido, ""
    ultima, lembrete = await asyncio.gather(
        pool.fetchval("select max(enviada_em) from agentesia_mensagens where id_lead = $1 and autor in ('ia', 'automacao', 'humano')",
                      lead["id"]),
        fu.ultimo_lembrete_de_assinatura(pool, lead["id"]))
    if ultima and momento < ultima + timedelta(minutes=config.intervalo_minimo_min):
        momento = ultima + timedelta(minutes=config.intervalo_minimo_min)
        motivo = f"Este agente espera pelo menos {config.intervalo_minimo_min} min depois da última mensagem."
    if lembrete and momento < lembrete + timedelta(hours=fu.HORAS_DEPOIS_DO_LEMBRETE_DE_ASSINATURA):
        momento = lembrete + timedelta(hours=fu.HORAS_DEPOIS_DO_LEMBRETE_DE_ASSINATURA)
        motivo = "O lembrete automático de assinatura acabou de sair."
    dentro = regras.ajustar_ao_horario(momento, config, str(lead["id"])).astimezone(timezone.utc)
    if dentro != momento:
        motivo = f"O follow-up deste agente só sai {_expediente(config)}."
    return dentro, motivo


def _expediente(config: regras.Config) -> str:
    nomes = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
    dias = sorted(set(config.dias))
    if len(dias) == 7:
        texto = "todos os dias"
    elif len(dias) > 2 and dias == list(range(dias[0], dias[-1] + 1)):
        texto = f"de {nomes[dias[0]]} a {nomes[dias[-1]]}"
    else:
        texto = ", ".join(nomes[d] for d in dias if 0 <= d < 7)
    return f"{texto}, das {config.inicio} h às {config.fim} h"


async def mensagens_na_fila(pool: Any, id_escritorio: str, telefone: str | None) -> list[dict[str, Any]]:
    """O que o Mensagem Agendada ainda vai mandar a este contato, na ordem."""
    if not telefone:
        return []
    try:
        return [dict(r) for r in await pool.fetch(
            """select i.id::text, i.agendada_para, i.texto, i.tipo, i.nome_modelo_oficial, e.nome_sequencia
                 from agentesia_agendador_itens i left join agentesia_agendador_execucoes e on e.id = i.id_execucao
                where i.id_escritorio = $1::uuid and i.telefone = $2 and i.situacao = any($3::text[])
                order by i.agendada_para limit 20""", id_escritorio, telefone, NA_FILA)]
    except asyncpg.UndefinedTableError:                    # banco sem a migração 029
        return []


def _da_fila(item: dict[str, Any]) -> str:
    texto = " ".join((item["texto"] or item["nome_modelo_oficial"] or item["tipo"] or "").split())
    return (f"{quando(item['agendada_para'])}: " + (f"(sequência {item['nome_sequencia']}) " if item["nome_sequencia"] else "")
            + (texto if len(texto) <= 80 else texto[:79].rstrip() + "…"))


def _ler_quando(valor: Any) -> datetime:
    """'2026-12-28T09:00' no horário de Brasília."""
    try:
        momento = datetime.fromisoformat(str(valor or ""))
    except ValueError:
        raise Recusa("Escolha o dia e a hora.", 400) from None
    momento = (momento if momento.tzinfo else momento.replace(tzinfo=fuso())).astimezone(timezone.utc)
    if momento < agora() - timedelta(minutes=1):
        raise Recusa("Este horário já passou. Escolha um no futuro.", 400)
    if momento > agora() + timedelta(days=MAX_DIAS):
        raise Recusa(f"Escolha um dia nos próximos {MAX_DIAS} dias.", 400)
    return momento


def _escolhas() -> list[dict[str, str]]:
    """Atalhos de dia e hora: em 2 h, amanhã cedo, amanhã à tarde e a próxima segunda."""
    local = agora().astimezone(fuso())
    duas = local + timedelta(hours=2, minutes=(-local.minute) % 5)
    amanha = (local + timedelta(days=1)).replace(hour=9, minute=0)
    segunda = (local + timedelta(days=(7 - local.weekday()) or 7)).replace(hour=9, minute=0)
    nomes = [("Em 2 horas", duas), ("Amanhã, 9 h", amanha), ("Amanhã, 14 h", amanha.replace(hour=14))]
    if segunda.date() != amanha.date():
        nomes.append(("Segunda, 9 h", segunda))
    return [{"nome": nome, "valor": f"{m:%Y-%m-%dT%H:%M}"} for nome, m in nomes]


class Agendar(Funcao):
    id, nome = "agendar_followup", "Agendar follow-up"
    frase = "Marca o dia e a hora de chamar o lead."
    icone, cor = "relogio", "#8B5CF6"
    olha = ("fala", "followup", "ia", "etapa")

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        proximos = [m for m in (lead["followup_em"], *(i["agendada_para"] for i in lead.get("agendadas") or [])) if m]
        return (f"Sai {quando(min(proximos))}", "normal") if proximos else ("Nada marcado", "normal")

    def _campos(self, dados: dict[str, Any], modo: str) -> list[dict[str, Any]]:
        escolhas = _escolhas()
        campos: list[dict[str, Any]] = [
            {"id": "modo", "tipo": "opcoes", "rotulo": "O que sai", "valor": modo, "refaz": True,
             "opcoes": [{"valor": "ia", "nome": "A IA escreve"}, {"valor": "pronta", "nome": "Mensagem pronta"}]},
            {"id": "quando", "tipo": "datahora", "rotulo": "Dia e hora (Brasília)", "refaz": True, "obrigatorio": True,
             "valor": str(dados.get("quando") or escolhas[1]["valor"]), "escolhas": escolhas}]
        if modo == "pronta":
            campos.append({"id": "texto", "tipo": "texto", "rotulo": "Mensagem", "valor": str(dados.get("texto") or ""),
                           "obrigatorio": True, "maximo": rotas_agendador.regras.MAX_TEXTO,
                           "dica": "O lead recebe exatamente este texto."})
        return campos

    async def _pela_ia(self, c: Comando, pedido: datetime) -> tuple[str, datetime, str, dict[str, Any], regras.Config]:
        """(por que não dá, quando sai, por que mudou, lead do follow-up, config)."""
        lead = await fu._contexto_do_lead(c.pool, c.id_lead)
        assert lead is not None                                 # c.lead existe: veio do mesmo banco agora há pouco
        config = regras.Config.de(lead["config_agente"].get("followup"))
        momento, mudou = await hora_do_envio(c.pool, lead, config, pedido)
        impede = ""
        if c.lead["respondendo"] or c.lead["esperando"] and c.lead["responder_apos"] and c.lead["estado"] == "ativo":
            impede = "O lead acabou de escrever e a IA ainda vai responder. Agende depois da resposta: ela refaz a agenda."
        elif not do_lead.ligada_em(c.lead, momento):
            impede = "A IA deste lead estará desligada nessa hora: o follow-up da IA não sairia. Ative a IA ou use a mensagem pronta."
        elif motivo := await por_que_nao_sai(c.pool, {**lead, "estado": "ativo"}, config, momento):
            impede = NAO_SAI.get(motivo) or f"O follow-up da IA não sairia: {motivo_legivel(motivo)}."
        return impede, momento, mudou, lead, config

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        modo = "pronta" if dados.get("modo") == "pronta" else "ia"
        campos, titulo = self._campos(dados, modo), "Agendar follow-up"
        fila = await mensagens_na_fila(c.pool, c.id_escritorio, c.lead["telefone"])
        marcado = c.lead["followup_em"]
        linhas = [linha("Última mensagem do lead", f"{quando(c.lead['fala_em'])} ({faz(c.lead['fala_em'])})" if c.lead["fala_em"] else "Nunca escreveu"),
                  linha("Follow-up da IA já marcado", f"{quando(marcado)}" + (f" ({m})" if (m := motivo_legivel(c.lead["followup_motivo"])) else "")
                        if marcado else ""),
                  *(linha("Mensagem pronta na fila", _da_fila(i)) for i in fila[:3])]
        try:
            pedido = _ler_quando(next(x["valor"] for x in campos if x["id"] == "quando"))
        except Recusa as recusa:
            return previa(titulo, linhas=linhas, campos=campos, impede=recusa.texto)
        if modo == "pronta":
            return await self._previa_pronta(c, titulo, linhas, campos, pedido, bool(marcado))

        impede, momento, mudou, lead, config = await self._pela_ia(c, pedido)
        if impede:
            desligada = c.lead["estado"] != "ativo" and "desligada" in impede
            return previa(titulo, linhas=linhas, campos=campos, impede=impede,
                          atalho=("ativar_ia", "Ativar a IA") if desligada else None)
        passo, historico = await asyncio.gather(fu.passo_da_equipe(c.pool, lead, config, momento),
                                                _so_regras(c.pool)._historico(lead["id"]))
        passo = passo or 0
        if modelo_aprovado(lead, config, passo, momento):
            como = "Sai uma das mensagens aprovadas da Meta escolhidas para esta etapa."
        elif config.passos[passo].modo == "texto":
            como = "Sai o texto fixo que o agente tem para este toque."
        else:
            como = f"Na hora, a IA relê a conversa e escreve a mensagem, na etapa {do_lead.nome_da_etapa(c.lead)}."
        luto = agente_fu.luto_na_fala(agente_fu.fala_que_vale(historico)[0])
        return previa(
            titulo, confirmar=f"Marcar para {quando(momento)}", campos=campos, linhas=[linha("Sai", quando(momento), "bom"), *linhas],
            avisos=[aviso(f"{mudou} Fica para {quando(momento)}.") if mudou else None,
                    aviso("Na última mensagem o lead falou da morte de alguém próximo. Confira o dia.") if luto else None],
            acontece=[como, f"Troca o que estava marcado para {quando(marcado)}." if marcado else "",
                      "Se o lead escrever antes, a IA responde e a cadência normal recomeça no lugar deste agendamento.",
                      "Se a equipe escrever antes, este dia cai. Com a IA ligada e o lead quieto, ela chama 24 h depois da última fala da equipe."])

    async def _previa_pronta(self, c: Comando, titulo: str, linhas: list[Any], campos: list[Any], pedido: datetime,
                             tem_da_ia: bool) -> dict[str, Any]:
        impede = self._sem_mensagem_pronta(c, pedido)
        config = regras.Config.de(c.lead["config_agente"].get("followup"))
        fora = regras.ajustar_ao_horario(pedido, config) != pedido
        return previa(
            titulo, confirmar=f"Agendar para {quando(pedido)}", impede=impede, campos=campos,
            linhas=[linha("Sai", quando(pedido), "bom") if not impede else None, *linhas],
            avisos=[*(aviso(texto, "ruim") for texto in await cuidados(c.pool, {"id": c.id_lead})),
                    aviso(f"Fora do horário do follow-up deste agente ({_expediente(config)}). A mensagem pronta sai assim mesmo.")
                    if fora else None],
            acontece=[] if impede else [
                "Sai exatamente este texto, na hora marcada, mesmo que o lead escreva antes.",
                "Enquanto a mensagem estiver na fila, a IA não manda follow-up a este lead"
                + (" (o que está marcado não sai se vencer antes)." if tem_da_ia else "."),
                "Fica no atendimento a nota padrão do Mensagem Agendada."])

    @staticmethod
    def _sem_mensagem_pronta(c: Comando, momento: datetime) -> str:
        if not (c.sessao or c.lead["id_sessao_helena"]):
            return "O lead não tem atendimento aberto na Helena: não há por onde mandar."
        if c.lead["tipo_canal"] == "oficial":
            fecha = c.lead["fala_em"] + JANELA_DA_META if c.lead["fala_em"] else None
            if not fecha or fecha <= agora():
                return "Número oficial: já passaram 24 h da última mensagem do lead e a Meta não entrega mensagem comum."
            if momento > fecha:
                return f"Número oficial: a Meta só entrega mensagem comum até {quando(fecha)} (24 h da última mensagem do lead)."
        return ""

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        pedido = _ler_quando(dados.get("quando"))
        if dados.get("modo") == "pronta":
            return await self._agendar_pronta(c, pedido, str(dados.get("texto") or "").strip())
        impede, momento, _, _, _ = await self._pela_ia(c, pedido)
        if impede:
            raise Recusa(impede)
        r = await fu.agendar_pela_equipe(c.pool, c.id_lead, momento)
        if not r["feito"]:
            raise Recusa({"saindo_agora": "O follow-up que já estava marcado está saindo agora. Espere um minuto e confira.",
                          "limite_sem_resposta": NAO_SAI["limite_sem_resposta"]}.get(r["motivo"], "Conversa não encontrada."))
        antes = r["antes"]["agendado_para"] if r["antes"] else None
        await c.registrar("agendar_followup", f"Follow-up da IA marcado para {quando(r['quando'])}, {DE_QUEM}",
                          antes={"followup": antes.isoformat() if antes else None},
                          depois={"followup": r["quando"].isoformat(), "modo": "ia"})
        return feito("Follow-up marcado", linhas=[linha("Sai", quando(r["quando"]), "bom"), linha("Quem escreve", "A IA, na hora"),
                                                  linha("Antes estava para", quando(antes))])

    async def _agendar_pronta(self, c: Comando, momento: datetime, texto: str) -> dict[str, Any]:
        if not texto:
            raise Recusa("Escreva a mensagem.", 400)
        if impede := self._sem_mensagem_pronta(c, momento):
            raise Recusa(impede)
        iguais = [i for i in await mensagens_na_fila(c.pool, c.id_escritorio, c.lead["telefone"])
                  if (i["texto"] or "").strip() == texto and abs(i["agendada_para"] - momento) < timedelta(minutes=2)]
        if iguais:
            raise Recusa("Esta mesma mensagem já está na fila para este horário.")
        try:
            ag = await rotas_agendador._liberado(c.pedido)
            escritorio, destino = await ag.destino_da_conversa(c.escritorio["conta"], c.sessao or c.lead["id_sessao_helena"])
            if str(destino["telefone"])[-8:] != str(c.lead["telefone"])[-8:]:
                raise Recusa("O atendimento aberto é de outro contato. Atualize o painel.")
            r = await ag.agendar(escritorio, destino, {"tipo": "texto", "texto": texto}, momento, quem="Equipe LawChat")
        except (Recusa, AssertionError):
            raise
        except Exception as erro:  # noqa: BLE001 - _erro devolve o texto dos erros conhecidos e relança o resto
            raise Recusa(str(getattr(erro, "detail", None) or rotas_agendador._erro(erro).detail)) from erro
        await c.registrar("agendar_mensagem", f"Mensagem pronta agendada para {quando(momento)}, {DE_QUEM}", antes={"na_fila": None},
                          depois={"modo": "pronta", "quando": momento.isoformat(), "id_item": r["item"]["id"]})
        return feito("Mensagem agendada", linhas=[linha("Sai", quando(momento), "bom"), linha("Texto", texto[:200])])


class Cancelar(Funcao):
    id, nome = "cancelar_followup", "Cancelar follow-up"
    frase = "Tira da fila o que está marcado."
    icone, cor = "relogio_fora", "#F97316"
    olha = ("followup",)

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        marcados = len(lead.get("agendadas") or []) + bool(lead["followup_id"])
        return (f"{marcados} na fila", "normal") if marcados else ("Nada marcado", "apagada")

    async def _fila(self, c: Comando) -> list[dict[str, str]]:
        fila = [{"valor": f"msg:{i['id']}", "nome": f"Mensagem pronta, {_da_fila(i)}"}
                for i in await mensagens_na_fila(c.pool, c.id_escritorio, c.lead["telefone"])]
        if c.lead["followup_id"]:
            fila.insert(0, {"valor": "ia", "nome": f"Follow-up da IA, {quando(c.lead['followup_em'])}"})
        return fila

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        titulo, fila = "Cancelar follow-up", await self._fila(c)
        if not fila:
            return previa(titulo, impede="Não há follow-up nem mensagem marcada para este lead.",
                          atalho=("agendar_followup", "Agendar follow-up"))
        qual = next((f["valor"] for f in fila if f["valor"] == dados.get("qual")), fila[0]["valor"] if len(fila) == 1 else "")
        campo = {"id": "qual", "tipo": "opcoes", "rotulo": "O que cancelar", "valor": qual, "opcoes": fila, "refaz": True,
                 "obrigatorio": True}
        return previa(titulo, confirmar="Cancelar este", campos=[campo], acontece=[] if not qual else [
            "O lead não recebe esta mensagem.",
            "A IA não chama mais este lead até responder a ele de novo ou alguém marcar outro dia." if qual == "ia"
            else "Fica no atendimento a nota de cancelamento do Mensagem Agendada."])

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        qual = str(dados.get("qual") or "")
        escolhido = next((f for f in await self._fila(c) if f["valor"] == qual), None)
        if escolhido is None:
            raise Recusa("Isto não está mais na fila. Atualize e confira.")
        if qual == "ia":
            if not await fu.cancelar(c.pool, c.id_lead, "cancelado_pela_equipe"):
                raise Recusa("Este follow-up já saiu ou já tinha sido cancelado.")
            await c.registrar("cancelar_followup", f"Follow-up da IA de {quando(c.lead['followup_em'])} cancelado, {DE_QUEM}",
                              antes={"followup": c.lead["followup_em"].isoformat()}, depois={"followup": None})
            return feito("Follow-up cancelado", "A IA não chama mais este lead até responder a ele de novo ou alguém marcar outro dia.")
        try:
            r = await (await rotas_agendador._liberado(c.pedido)).cancelar(c.id_escritorio, qual.removeprefix("msg:"), quem="Equipe LawChat")
        except Exception as erro:  # noqa: BLE001 - idem
            raise Recusa(str(getattr(erro, "detail", None) or rotas_agendador._erro(erro).detail)) from erro
        if not r["ok"]:
            raise Recusa(r["erro"])
        await c.registrar("cancelar_mensagem", f"{escolhido['nome'][:120]}: cancelada, {DE_QUEM}", antes={"na_fila": escolhido["nome"]},
                          depois={"na_fila": None, "id_item": qual.removeprefix("msg:")})
        return feito("Mensagem cancelada", "O lead não recebe esta mensagem.")
