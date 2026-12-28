"""Desativar e ativar a IA do lead, pelo mesmo caminho do botão das Conversas (app/ia_controle.py): sem etiqueta e sem
nota no atendimento (dono, 18/12)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app import ia_controle
from app.banco.tipos import MOTIVO_ARQUIVADO
from app.comandos import lead as do_lead
from app.comandos.base import DE_QUEM, Comando, Funcao, Recusa, aviso, fala, faz, feito, linha, previa, quando
from app.comandos.reexecutar import meta_fechou, por_na_fila, sem_resposta
from app.gestao.rotas_reprocessar import acordar_a_ia

PRAZOS = {"0": "Até alguém ligar de novo", "30": "30 minutos", "120": "2 horas", "1440": "24 horas"}
ARQUIVADO = "Este contato foi arquivado: outro produto assumiu o número e a IA não volta para ele por aqui."


def _estado(lead: dict[str, Any]) -> list[Any]:
    situacao, motivo, tom = do_lead.estado_da_ia({**lead, "ia_desligada_escritorio": False})
    return [linha("IA deste lead", situacao, tom), linha("Motivo", motivo)]


def _parada_sem_prazo(lead: dict[str, Any]) -> bool:
    """Desativar sem prazo não mudaria nada: a mesma conta de ia_controle.mudar_ia."""
    motivo = lead["motivo_estado"]
    return lead["estado"] == "pausado" and not lead["pausado_ate"] and (
        motivo in (ia_controle.MOTIVO, ia_controle.MOTIVO_SUSPEITO) or ia_controle.pausa_da_lawchat(motivo))


def _antes(lead: dict[str, Any]) -> dict[str, Any]:
    return {"estado": lead["estado"], "motivo": lead["motivo_estado"],
            "pausado_ate": lead["pausado_ate"].isoformat() if lead["pausado_ate"] else None}


class Desativar(Funcao):
    id, nome = "desativar_ia", "Desativar a IA"
    frase = "A IA para de responder só este lead."
    icone, cor = "desligar", "#E5484D"
    olha = ("ia",)

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        return ("Está ligada", "normal") if lead["estado"] == "ativo" else ("Já está parada", "apagada")

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead, prazo = c.lead, str(dados.get("prazo") or "0")
        titulo = "Desativar a IA deste lead"
        if lead["estado"] == "encerrado":
            return previa(titulo, linhas=_estado(lead), impede="A conversa está encerrada: a IA já não responde este lead.")
        parada = _parada_sem_prazo(lead)
        impede = ("A IA já está desligada neste lead, sem prazo para voltar. Escolha um prazo se quiser que ela volte sozinha."
                  if parada and prazo == "0" else "")
        return previa(
            titulo, confirmar="Desativar a IA", impede=impede, linhas=_estado(lead),
            campos=[{"id": "prazo", "tipo": "opcoes", "rotulo": "Por quanto tempo", "valor": prazo, "refaz": True,
                     "opcoes": [{"valor": v, "nome": n} for v, n in PRAZOS.items()]}],
            avisos=[aviso(f"O follow-up marcado para {quando(lead['followup_em'])} é cancelado.") if lead["followup_id"] else None,
                    aviso("Tem mensagem do lead esperando: a IA não vai responder, a equipe precisa responder.")
                    if lead["sem_resposta"] and lead["estado"] == "ativo" else None,
                    aviso("Hoje ela só volta quando alguém ligar. Com prazo, volta sozinha a responder este lead.")
                    if parada and prazo != "0" else None],
            acontece=[] if impede else [
                "O lead não recebe nada.",
                "A IA para agora e só volta quando alguém ligar." if prazo == "0"
                else f"A IA para agora e volta sozinha em {PRAZOS.get(prazo, '')}. Se o lead escrever nesse tempo, ela responde na volta."])

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        prazo = str(dados.get("prazo") or "0")
        if prazo not in PRAZOS:
            raise Recusa("Prazo inválido.", 400)
        if c.lead["estado"] == "encerrado":
            raise Recusa("A conversa está encerrada: a IA já não responde este lead.")
        r = await ia_controle.mudar_ia(c.pool, c.id_escritorio, ligar=False, origem="painel", id_lead=c.id_lead, minutos=int(prazo),
                                       id_usuario=c.usuario["id"], de_quem=DE_QUEM, extra={**c.marca, "estado_antes": _antes(c.lead)})
        if not r["alterados"]:
            raise Recusa("A IA já estava desligada neste lead.")
        volta = (await do_lead.carregar(c.pool, c.id_escritorio, c.id_lead) or c.lead)["pausado_ate"]
        return feito("IA desativada neste lead", f"Volta sozinha {quando(volta)}." if volta else "Fica desligada até alguém ligar.",
                     linhas=[linha("Código", r["codigo"])])


@dataclass
class _Volta:
    """O que será do que o lead já mandou quando a IA dele ligar."""

    ids: list[str]                        # o que está guardado na pausa ou, sem nada guardado, o que ninguém respondeu
    na_fila: bool                         # guardado na pausa: mudar_ia já põe a IA para responder
    motivos: list[dict[str, Any]]         # o que ainda segura a IA depois de ligada (lead.por_que_calada)

    @property
    def livre(self) -> bool:
        return all(m["segura"] for m in self.motivos)

    @property
    def oferece(self) -> bool:
        return bool(self.ids) and not self.na_fila and self.livre

    @property
    def barra(self) -> str:
        """Por que ligar aqui não basta. A equipe ter respondido não é isso: a IA fica ligada para a próxima mensagem."""
        return next((m["texto"] for m in self.motivos if not m["segura"] and m["codigo"] != "equipe_respondeu"), "")

    @property
    def atraso(self) -> str:
        return next((m["texto"] for m in self.motivos if m["segura"]), "")


class Ativar(Funcao):
    """O que chegou numa pausa com prazo está na fila e é respondido ao ligar. Com a IA desligada sem prazo, o motor já deu a
    mensagem por tratada: a IA só voltaria a falar quando o lead escrevesse de novo, então o pop-up oferece responder já."""

    id, nome = "ativar_ia", "Ativar a IA"
    frase = "A IA volta a responder este lead."
    icone, cor = "ligar", "#30A46C"
    olha = ("ia", "fala", "casa")

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        if lead["estado"] == "ativo":
            return "Já está ligada", "apagada"
        return "Está parada", "atencao" if lead["estado"] == "pausado" and lead["sem_resposta"] else "normal"

    @staticmethod
    def _pediu_para_parar(lead: dict[str, Any]) -> bool:
        return "parar" in (lead["motivo_estado"] or "")

    async def _volta(self, c: Comando) -> _Volta:
        lead = c.lead
        # A conversa encerrada volta sem responder nada, e a da suspeita de robô descarta o que guardou.
        na_fila = bool(lead["esperando"]) and lead["estado"] == "pausado" and lead["motivo_estado"] != ia_controle.MOTIVO_SUSPEITO
        if na_fila:
            ids = [str(m["id"]) for m in await c.pool.fetch(
                "select id from agentesia_mensagens where id_lead = $1::uuid and autor = 'lead' and id_turno is null "
                "order by enviada_em, registrada_em", c.id_lead)]
        else:
            ids = [] if self._pediu_para_parar(lead) else await sem_resposta(c)
        return _Volta(ids, na_fila, await do_lead.por_que_calada(c, None if na_fila else ids or None, como_ativa=True))

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead, titulo = c.lead, "Ativar a IA deste lead"
        if lead["estado"] == "ativo":
            return previa(titulo, linhas=_estado(lead), impede="A IA já está ligada neste lead.",
                          atalho=("reexecutar", "Reexecutar a última mensagem") if lead["sem_resposta"] else None)
        if lead["motivo_estado"] == MOTIVO_ARQUIVADO:
            return previa(titulo, linhas=_estado(lead), impede=ARQUIVADO)
        volta = await self._volta(c)
        marcou, uma = volta.oferece and dados.get("responder") is True, len(volta.ids) == 1
        esperando = f"{len(volta.ids)} mensage{'m' if uma else 'ns'}"
        if volta.barra:
            acontece = "O lead não recebe nada agora."
        elif not volta.livre:
            acontece = "O lead não recebe nada agora: a equipe já respondeu a última mensagem dele. A IA responde a próxima."
        elif not (marcou or volta.na_fila):
            acontece = "O lead não recebe nada agora. A IA volta a responder quando ele escrever."
        elif meta_fechou(lead):
            acontece = "A IA liga e responde, mas a Meta não entrega: já passaram 24 h da última mensagem do lead (número oficial)."
        elif volta.atraso:
            acontece = f"A IA liga e responde quando o escritório abrir ({esperando} do lead esperando)."
        else:
            acontece = f"A IA liga e já responde o que o lead mandou ({esperando}, a última {faz(lead['fala_em'])})."
        falas = await c.pool.fetch("select * from agentesia_mensagens where id = any($1::uuid[]) order by enviada_em, registrada_em",
                                   volta.ids[-3:]) if volta.livre and volta.ids else []
        return previa(
            titulo, confirmar="Ativar a IA", linhas=_estado(lead), acontece=[acontece], falas=[fala(m, lead["nome"]) for m in falas],
            campos=[{"id": "responder", "tipo": "marcar", "valor": marcou, "refaz": True,
                     "rotulo": f"Já responder {'esta mensagem' if uma else 'estas mensagens'}, que ninguém respondeu"}
                    if volta.oferece else None],
            avisos=[aviso(f"Ligar aqui não basta. {volta.barra}") if volta.barra else None,
                    aviso(volta.atraso) if volta.atraso else None,
                    aviso("O lead pediu para parar de receber mensagens. Confira antes de ligar.", "ruim") if self._pediu_para_parar(lead) else None,
                    aviso("A IA tinha se desligado por suspeita de robô. Confira se é uma pessoa; o que chegou nesse tempo não é "
                          "respondido sozinho.") if lead["motivo_estado"] == ia_controle.MOTIVO_SUSPEITO else None])

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead = c.lead
        if lead["estado"] == "ativo":
            raise Recusa("A IA já está ligada neste lead.")
        if lead["motivo_estado"] == MOTIVO_ARQUIVADO:
            raise Recusa(ARQUIVADO)
        volta, marcou = await self._volta(c), dados.get("responder") is True
        if marcou and not volta.oferece:
            raise Recusa(next((m["texto"] for m in volta.motivos if not m["segura"]), "Não há mensagem do lead para a IA responder agora."))
        responde = (marcou or volta.na_fila) and volta.livre
        desde = await c.pool.fetchval("select clock_timestamp()")
        if lead["estado"] == "encerrado":
            # O mesmo "Devolver para a IA" das Conversas: mudar_ia não mexe em conversa encerrada.
            if not await c.repo.mudar_estado_lead(c.id_escritorio, c.id_lead, "ativo", "devolvido_pela_equipe"):
                raise Recusa("Conversa não encontrada.", 404)
            # "religou_ia" é o que o motor lê para não ficar calado por uma fala recente da equipe (postgres.religada_em).
            await c.registrar("religou_ia", f"IA religada {DE_QUEM} numa conversa encerrada", antes=_antes(lead),
                              depois={"estado": "ativo", "motivo": "devolvido_pela_equipe"})
        else:
            r = await ia_controle.mudar_ia(c.pool, c.id_escritorio, ligar=True, origem="painel", id_lead=c.id_lead,
                                           id_usuario=c.usuario["id"], de_quem=DE_QUEM, extra={**c.marca, "estado_antes": _antes(lead)})
            if not r["alterados"]:
                raise Recusa("A IA já estava ligada neste lead.")
        titulo = "IA ligada neste lead"
        if marcou:
            try:
                await por_na_fila(c)
            except Recusa as recusa:               # alguém respondeu nesse segundo: a IA ficou ligada mesmo assim
                return feito(titulo, f"A mensagem do lead não voltou para ela: {recusa.texto}")
        elif responde:
            acordar_a_ia(c.estado, c.id_lead)
        if responde:
            return feito(titulo, volta.atraso or "Acompanhe a resposta aqui embaixo.", acompanhar=None if volta.atraso else desde)
        if volta.barra:
            return feito(titulo, f"Ligar aqui não basta. {volta.barra}")
        return feito(titulo, "Ela volta a responder quando o lead escrever.",
                     atalho=("reexecutar", "Reexecutar a última mensagem") if lead["sem_resposta"] else None)
