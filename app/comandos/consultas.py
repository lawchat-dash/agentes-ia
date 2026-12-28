"""Bolinhas que só mostram: por que a IA não respondeu e quem já mexeu neste lead."""

from __future__ import annotations

import asyncio
from typing import Any

from app.comandos import lead as do_lead
from app.comandos.base import Comando, Funcao, agora, aviso, faz, linha, previa, quando
from app.comandos.reexecutar import FILA_NORMAL, execucao
from app.gestao.rotas_execucoes import mascarar_texto

FALOU = {"ia": "a IA", "humano": "a equipe", "automacao": "uma mensagem automática"}


class Diagnostico(Funcao):
    id, nome = "diagnostico", "Por que não respondeu?"
    frase = "Mostra o que está segurando a IA neste lead."
    icone, cor = "lupa", "#0EA5B7"
    consulta = True

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        if lead["respondendo"]:
            return "Respondendo agora", "normal"
        if lead["sem_resposta"]:
            return "Tem mensagem parada", "normal" if lead["estado"] == "encerrado" else "atencao"
        return "Tudo respondido" if lead["fala_em"] else "Lead não escreveu", "normal"

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead = c.lead
        motivos, turno, eventos, contrato = await asyncio.gather(
            do_lead.por_que_calada(c), do_lead.ultimo_turno(c.pool, c.id_lead),
            c.pool.fetch(
                """select descricao, gravidade, criado_em from agentesia_eventos
                    where id_lead = $1::uuid and gravidade <> 'info' and resolvido_em is null and descricao is not null
                      and criado_em > now() - interval '7 days' order by criado_em desc limit 6""", c.id_lead),
            c.pool.fetchrow("select situacao, assinado_em, criado_em from agentesia_contratos where id_lead = $1::uuid "
                            "order by versao desc limit 1", c.id_lead))
        texto, atalho = self._resposta(lead, motivos, turno)
        situacao, motivo, tom = do_lead.estado_da_ia(lead)
        return previa(
            "Por que a IA não respondeu?", texto=texto, atalho=atalho,
            linhas=[linha("IA deste lead", situacao + (f" ({motivo})" if motivo else ""), tom),
                    linha("Etapa", do_lead.nome_da_etapa(lead)),
                    linha("Última do lead", f"{quando(lead['fala_em'])} ({faz(lead['fala_em'])})" if lead["fala_em"] else "Nunca escreveu"),
                    linha("Última resposta", f"{quando(lead['casa_em'])}, {FALOU.get(lead['casa_autor'], '')}" if lead["casa_em"] else "Nenhuma"),
                    linha("Última execução da IA", execucao(turno), "ruim" if turno and turno["erro_grupo"] else ""),
                    linha("Próximo follow-up", quando(lead["followup_em"])),
                    linha("Contrato", f"{contrato['situacao'].capitalize()}, {quando(contrato['assinado_em'] or contrato['criado_em'])}"
                          if contrato else "")],
            avisos=[aviso(m["texto"], "atencao" if m["segura"] else "ruim") for m in motivos if m["texto"] != texto],
            itens=[{"titulo": mascarar_texto(e["descricao"])[:240], "detalhe": quando(e["criado_em"]),
                    "tom": "atencao" if e["gravidade"] == "aviso" else "ruim"} for e in eventos])

    @staticmethod
    def _resposta(lead: dict[str, Any], motivos: list[dict[str, Any]],
                  turno: dict[str, Any] | None) -> tuple[str, tuple[str, str] | None]:
        """A resposta em uma frase e o botão que resolve."""
        reexecutar = ("reexecutar", "Reexecutar")
        if not lead["fala_em"]:
            return "O lead ainda não escreveu por aqui: não há o que responder.", None
        if lead["respondendo"]:
            return "A IA está respondendo agora.", None
        if not lead["sem_resposta"]:
            return f"Está respondido: {FALOU.get(lead['casa_autor'], 'a casa')} falou por último, {quando(lead['casa_em'])}.", None
        if motivos:
            codigo = motivos[0]["codigo"]
            return motivos[0]["texto"], (
                ("ativar_ia", "Ativar a IA") if codigo == "lead_pausado" else
                ("mudar_etapa", "Mudar etapa") if codigo in ("etapa_terminal", "agente_sem_etapa") else None)
        if lead["esperando"] and lead["responder_apos"]:
            if lead["responder_apos"] > agora() - FILA_NORMAL:
                return f"Está na fila da IA: a resposta sai {quando(lead['responder_apos'])}.", None
            return f"Está na fila desde {quando(lead['responder_apos'])} e ninguém pegou: o app da IA pode estar parado.", reexecutar
        if turno and turno["em"] >= lead["fala_em"]:
            return (f"Deu erro na última execução: {execucao(turno)}." if turno["erro_grupo"]
                    else f"A IA leu e não respondeu: {execucao(turno)}."), reexecutar
        return "Ficou sem resposta e fora da fila. Reexecutar põe a IA para responder.", reexecutar


class Historico(Funcao):
    id, nome = "historico", "Histórico"
    frase = "O que a equipe já fez neste lead."
    icone, cor = "lista", "#D6409F"
    consulta = True

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        linhas = await c.pool.fetch(
            """select h.resumo, h.criado_em, h.situacao, h.erro, u.nome, h.depois ->> 'comando' as comando
                 from agentesia_alteracoes h left join agentesia_usuarios u on u.id = h.id_usuario
                where h.tabela = 'agentesia_leads' and h.id_registro = $1::uuid
                order by h.criado_em desc limit 40""", c.id_lead)
        return previa("Histórico do lead", texto="" if linhas else "A equipe ainda não mexeu neste lead.", itens=[
            {"titulo": ("Falhou: " if h["situacao"] == "erro" else "") + h["resumo"],
             "detalhe": ", ".join(p for p in (h["nome"] or "Sistema", quando(h["criado_em"]),
                                              "por este painel" if h["comando"] else "") if p) + (f". {h['erro']}" if h["erro"] else ""),
             "tom": "ruim" if h["situacao"] == "erro" else ""} for h in linhas])
