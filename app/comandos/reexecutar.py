"""Reexecutar: a última mensagem do lead volta para a IA (o mesmo serviço do "Responder agora" das Conversas).

A IA responde sozinha o que ficou sem resposta. Se ela já respondeu, só com a pessoa marcando que o lead vai receber
outra mensagem. Com a equipe conduzindo, a IA desligada ou a janela da Meta fechada, não sai: o motor ficaria calado (ou a
Meta recusaria) e a mensagem seria gasta à toa.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any

from app.comandos import lead as do_lead
from app.comandos.base import DE_QUEM, Comando, Funcao, Recusa, agora, aviso, fala, faz, feito, linha, previa, quando
from app.gestao.rotas_execucoes import mascarar_texto
from app.gestao.rotas_reprocessar import NaoResponde, _janela_h, acordar_a_ia, mensagens_para_responder, responder_agora

DIAS_ATRAS_H = 60 * 24.0              # a equipe pode puxar uma mensagem antiga, marcando que sabe; mais que isso, não
JANELA_DA_META = timedelta(hours=24)
FILA_NORMAL = timedelta(minutes=2)    # a varredura do app "ia" pega em até 30 s: passou disto, ele pode estar parado
RESPONDEU = {"ia": "A IA já respondeu", "humano": "A equipe já respondeu", "automacao": "Saiu uma mensagem automática"}


class Reexecutar(Funcao):
    id, nome = "reexecutar", "Reexecutar"
    frase = "A IA responde a última mensagem do lead."
    icone, cor = "repetir", "#F2B705"
    olha = ("ia", "etapa", "fala", "casa")

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        if not lead["fala_em"]:
            return "Lead não escreveu", "apagada"
        if lead["respondendo"]:
            return "Respondendo agora", "normal"
        if lead["sem_resposta"]:                       # com a IA parada, quem chama a atenção é a bolinha de ativar
            return "Sem resposta", "atencao" if lead["estado"] == "ativo" else "normal"
        return "Já respondida", "normal"

    async def _leva(self, c: Comando) -> tuple[list[str], bool, bool]:
        """(mensagens que voltam, a IA já respondeu?, é antiga?)."""
        ids, de_novo = await mensagens_para_responder(c.pool, c.id_lead, janela_h=DIAS_ATRAS_H), False
        if not ids:
            ids, de_novo = await mensagens_para_responder(c.pool, c.id_lead, de_novo=True, janela_h=DIAS_ATRAS_H), True
        antiga = bool(c.lead["fala_em"]) and agora() - c.lead["fala_em"] > timedelta(hours=_janela_h())
        return [str(i) for i in ids], de_novo, antiga

    async def _nao_da(self, c: Comando, ids: list[str]) -> tuple[str, tuple[str, str] | None, list[dict[str, Any]]]:
        """(por que não dá, atalho, o que só atrasa)."""
        lead = c.lead
        agendar = ("agendar_followup", "Agendar follow-up")
        if not lead["fala_em"]:
            return "O lead ainda não mandou mensagem por aqui: não há o que a IA responder.", agendar, []
        if lead["respondendo"]:
            return "A IA está respondendo esta conversa agora. Espere um minuto e confira.", None, []
        if not ids:
            return f"A última mensagem do lead é de {quando(lead['fala_em'])}: antiga demais para a IA responder.", agendar, []
        if lead["estado"] != "ativo":
            return "A IA deste lead está desligada. Ao ativar, ela já pode responder.", ("ativar_ia", "Ativar a IA"), []
        marcada = lead["responder_apos"]
        if lead["esperando"] and marcada and marcada > agora() - FILA_NORMAL:
            sai = f"sai {quando(marcada)}" if marcada > agora() + FILA_NORMAL else "sai em instantes"
            return f"Esta mensagem já está na fila da IA: a resposta {sai}.", None, []
        if meta_fechou(lead):
            return ("Número oficial: já passaram 24 h da última mensagem do lead e a Meta não entrega mensagem comum.",
                    agendar, [])
        motivos = await do_lead.por_que_calada(c, ids)
        barra = next((m for m in motivos if not m["segura"]), None)
        if barra:
            atalho = ("mudar_etapa", "Mudar etapa") if barra["codigo"] in ("etapa_terminal", "agente_sem_etapa") else None
            return barra["texto"], atalho, []
        return "", None, motivos

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead = c.lead
        ids, de_novo, antiga = await self._leva(c)
        mostrar = [*ids[-3:], *([lead["casa_id"]] if de_novo and lead["casa_id"] else [])]
        (impede, atalho, atrasa), mensagens, turno = await asyncio.gather(
            self._nao_da(c, ids),
            c.pool.fetch("select * from agentesia_mensagens where id = any($1::uuid[]) order by enviada_em, registrada_em", mostrar),
            do_lead.ultimo_turno(c.pool, c.id_lead))
        avisos, campos = [aviso(m["texto"]) for m in atrasa], []
        if lead["esperando"] and lead["responder_apos"] and not impede:
            avisos.append(aviso(f"A mensagem está na fila desde {quando(lead['responder_apos'])} e ninguém pegou: o app da IA "
                                "pode estar parado."))
        if turno and turno["situacao"] == "silencio" and lead["sem_resposta"] and not impede:
            avisos.append(aviso("Na última vez a IA leu e escolheu não responder. Ela pode ficar calada de novo."))
        if lead["followup_motivo"] == "agendado_pela_equipe" and not impede:
            avisos.append(aviso(f"O follow-up marcado para {quando(lead['followup_em'])} sai da fila: depois da resposta, a "
                                "cadência recomeça do primeiro toque."))
        if not impede and (de_novo or antiga):
            campos.append({"id": "mesmo_assim", "tipo": "marcar", "valor": bool(dados.get("mesmo_assim")), "obrigatorio": True,
                           "rotulo": "Sei que o lead vai receber outra mensagem" if de_novo
                           else f"Sei que a mensagem do lead é de {faz(lead['fala_em']).removeprefix('há ')} atrás"})
        etapa = do_lead.nome_da_etapa(lead)
        return previa(
            "Reexecutar a última interação", confirmar="Reexecutar agora", impede=impede, atalho=atalho,
            falas=[fala(m, lead["nome"]) for m in mensagens],
            linhas=[linha("Última mensagem do lead", f"{quando(lead['fala_em'])} ({faz(lead['fala_em'])})" if lead["fala_em"] else ""),
                    linha("Situação", "Sem resposta" if lead["sem_resposta"] else RESPONDEU.get(lead["casa_autor"], ""),
                          "atencao" if lead["sem_resposta"] else "") if lead["fala_em"] else None,
                    linha("Última execução da IA", execucao(turno), "ruim" if turno and turno["erro_grupo"] else "")],
            campos=campos, avisos=avisos,
            acontece=[] if impede else [
                f"A mensagem volta para a fila e a IA responde como {etapa}, em até 1 minuto." if not atrasa
                else f"A mensagem volta para a fila da IA, na etapa {etapa}.",
                "O lead recebe outra resposta, além da que já recebeu. Ela pode repetir a pergunta que já fez." if de_novo else "O lead recebe a resposta no WhatsApp.",
                "Uma execução só: clicar de novo não manda duas mensagens."])

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        ids, de_novo, antiga = await self._leva(c)
        impede, _, atrasa = await self._nao_da(c, ids)
        if impede:
            raise Recusa(impede)
        if (de_novo or antiga) and dados.get("mesmo_assim") is not True:
            raise Recusa("Marque a caixa para confirmar antes de reexecutar.", 400)
        desde = await c.pool.fetchval("select clock_timestamp()")
        await por_na_fila(c, de_novo=de_novo, janela_h=DIAS_ATRAS_H)
        return feito("Voltou para a IA", atrasa[0]["texto"] if atrasa else "Acompanhe a resposta aqui embaixo.",
                     acompanhar=None if atrasa else desde)


def meta_fechou(lead: dict[str, Any]) -> bool:
    """Número oficial com mais de 24 h da última mensagem do lead: a Meta não entrega mensagem comum."""
    return lead["tipo_canal"] == "oficial" and bool(lead["fala_em"]) and agora() - lead["fala_em"] >= JANELA_DA_META


async def sem_resposta(c: Comando) -> list[str]:
    """O que o lead mandou e ninguém respondeu, se ainda dá para a IA responder (na janela do "Responder agora")."""
    if not c.lead["sem_resposta"] or meta_fechou(c.lead):
        return []
    return [str(i) for i in await mensagens_para_responder(c.pool, c.id_lead)]


async def por_na_fila(c: Comando, *, de_novo: bool = False, janela_h: float | None = None) -> None:
    """A última leva do lead volta para a IA, com registro no histórico."""
    turno = await do_lead.ultimo_turno(c.pool, c.id_lead)
    try:
        quantas = await responder_agora(c.pool, c.id_escritorio, c.id_lead, de_novo=de_novo, janela_h=janela_h, quem=DE_QUEM)
    except NaoResponde as nao:
        raise Recusa(nao.texto) from nao
    await c.registrar("reprocessar", ("Outra resposta" if de_novo else "Resposta") + f" da IA pedida {DE_QUEM}",
                      antes={"ultima_execucao": execucao(turno), "ja_respondida": de_novo},
                      depois={"mensagens": quantas, "de_novo": de_novo})
    acordar_a_ia(c.estado, c.id_lead)


def execucao(turno: dict[str, Any] | None) -> str:
    if not turno:
        return ""
    erro = (turno["erro"] or {}).get("mensagem") if turno["erro_grupo"] else None
    return f"{turno['causa']}, {quando(turno['em'])}" + (f". {mascarar_texto(str(erro))[:200]}" if erro else "")


async def andamento(pool: Any, id_lead: str, desde: datetime) -> dict[str, Any]:
    """O que houve desde o comando: na fila, respondendo, respondeu (com o texto), calada ou erro."""
    lead = await pool.fetchrow(
        """select estado, responder_apos, coalesce(processando_ate > now(), false) as respondendo,
                  exists(select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead'
                         and m.id_turno is null) as esperando
             from agentesia_leads l where id = $1::uuid""", id_lead)
    turno = await do_lead.ultimo_turno(pool, id_lead, desde)
    if turno and turno["situacao"] in ("respondido", "erro", "silencio") and not lead["respondendo"]:
        saiu = await pool.fetch("select * from agentesia_mensagens where id_lead = $1::uuid and id_turno = $2::uuid and autor = 'ia' "
                                "order by enviada_em, registrada_em", id_lead, str(uuid.UUID(turno["id"])))
        fase = "erro" if turno["erro_grupo"] else "respondeu" if turno["situacao"] == "respondido" else "calada"
        titulo = {"erro": "Deu erro", "respondeu": "A IA respondeu", "calada": "A IA leu e não respondeu"}[fase]
        texto = "" if fase == "respondeu" else do_lead.CALADA.get(turno["motivo"] or "") or execucao(turno)
        return {"fase": fase, "fim": not turno["nova_tentativa"], "titulo": titulo, "texto": texto, "falas": [fala(m) for m in saiu]}
    if lead["respondendo"] or turno:
        return {"fase": "respondendo", "fim": False, "titulo": "A IA está respondendo", "texto": "", "falas": []}
    if not lead["esperando"]:
        return {"fase": "calada", "fim": True, "titulo": "A mensagem saiu da fila", "falas": [],
                "texto": "Outra coisa tratou esta mensagem. Confira a conversa."}
    if lead["responder_apos"] and lead["responder_apos"] > agora() + FILA_NORMAL:
        return {"fase": "marcada", "fim": True, "titulo": f"A resposta sai {quando(lead['responder_apos'])}", "texto": "", "falas": []}
    return {"fase": "fila", "fim": False, "titulo": "Na fila da IA", "falas": [],
            "texto": "O app da IA ainda não pegou. Confira se ele está no ar." if agora() - desde > FILA_NORMAL else ""}
