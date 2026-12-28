"""Mudar a etapa do lead (SDR, Closer, Contratos...), pelo mesmo caminho da troca feita pela equipe no painel ou no card da
Helena (app/troca_etapa.py). Só as etapas que o agente deste lead tem. Sem nota no atendimento."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from app import automacoes, troca_etapa
from app.comandos import lead as do_lead
from app.comandos.base import DE_QUEM, Comando, Funcao, Recusa, aviso, feito, linha, previa, quando
from app.followup import regras
from app.followup import servico as fu
from app.gestao.rotas_relatorios import _CODIGOS_FASE


async def etapas_do_agente(pool: Any, lead: dict[str, Any]) -> list[dict[str, Any]]:
    """As etapas do agente deste lead, na ordem dele: {codigo, nome, atende (a IA responde nela?), atual}."""
    if not lead["id_agente"]:
        return []
    linhas = await pool.fetch(
        "select codigo, tipo from agentesia_agente_etapas where id_agente = $1::uuid order by ordem, codigo", lead["id_agente"])
    return [{"codigo": e["codigo"], "nome": do_lead.nome_da_etapa(lead, e["codigo"]),
             "atende": do_lead.ia_atende(lead, e["codigo"], e["tipo"]), "atual": e["codigo"] == lead["etapa"]} for e in linhas]


class MudarEtapa(Funcao):
    id, nome = "mudar_etapa", "Mudar etapa"
    frase = "Passa o lead para outro agente (ex.: Closer)."
    icone, cor = "etapas", "#3E8BFF"
    olha = ("etapa",)

    def legenda(self, lead: dict[str, Any]) -> tuple[str, str]:
        return f"Está em {do_lead.nome_da_etapa(lead)}" if lead["etapa"] else "Sem etapa", "normal" if lead["etapa"] else "atencao"

    async def previa(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead, titulo = c.lead, "Mudar a etapa do lead"
        etapas = await etapas_do_agente(c.pool, lead)
        if not etapas:
            return previa(titulo, impede="Este número não tem agente com etapas: não há para onde mudar.")
        campo = {"id": "etapa", "tipo": "opcoes", "rotulo": "Passar para", "refaz": True, "obrigatorio": True,
                 "opcoes": [{"valor": e["codigo"], "nome": e["nome"], "atual": e["atual"]} for e in etapas]}
        destino = next((e for e in etapas if e["codigo"] == dados.get("etapa") and not e["atual"]), None)
        linhas = [linha("Etapa atual", do_lead.nome_da_etapa(lead))]
        if destino is None:
            return previa(titulo, linhas=linhas, campos=[{**campo, "valor": ""}])
        acontece, avisos = await self._efeitos(c, destino)
        return previa(titulo, confirmar=f"Passar para {destino['nome']}", campos=[{**campo, "valor": destino["codigo"]}],
                      linhas=linhas, acontece=acontece, avisos=avisos)

    async def _efeitos(self, c: Comando, destino: dict[str, Any]) -> tuple[list[str], list[Any]]:
        """O que a troca faz de verdade: as automações ligadas à etapa (as mesmas que vão para a fila), o follow-up e a IA."""
        lead, codigo = c.lead, destino["codigo"]
        if codigo == "desqualificado" and destino["atende"]:
            acontece = [f"A conversa não é encerrada: se o lead escrever, quem responde é o {destino['nome']}. Ele não recebe nada agora."]
        elif destino["atende"]:
            acontece = [f"Da próxima resposta em diante quem fala é o {destino['nome']}. O lead não recebe nada agora."]
        else:
            acontece = [f"O lead passa para {destino['nome']} e a IA não atende mais esta conversa."]
        crm, ligados, avisos = await asyncio.gather(
            c.pool.fetchval("select config from agentesia_integracoes where id_escritorio = $1::uuid and tipo = 'crm'", c.id_escritorio),
            c.pool.fetch("select tipo_evento from agentesia_notificacoes where id_escritorio = $1::uuid and habilitada", c.id_escritorio),
            self._o_que_a_ficha_diz(c, destino))
        acoes = automacoes.montar_acoes(lead["config_agente"], json.loads(crm) if isinstance(crm, str) else crm or {}, [f"etapa:{codigo}"],
                                        id_lead=c.id_lead, id_turno="previa", avisos={r["tipo_evento"] for r in ligados})
        for acao in acoes:
            dados = acao["dados"]
            if acao["tipo"] == "mover_card":
                coluna = await c.pool.fetchval(
                    """select etapa_titulo from agentesia_crm_espelho where id_escritorio = $1::uuid and id_etapa_helena = $2
                         and etapa_titulo is not null limit 1""", c.id_escritorio, str(dados["id_etapa_helena"]))
                acontece.append(f"O card na Helena vai para a coluna {coluna}." if coluna
                                else "O card na Helena vai para a coluna desta etapa.")
            elif acao["tipo"] == "etiquetar":
                poe, tira = ", ".join(dados["adicionar"]), ", ".join(dados["remover"])
                acontece.append("Etiquetas: " + "; ".join(p for p in (f"entra {poe}" if poe else "", f"sai {tira}" if tira else "") if p) + ".")
            elif acao["tipo"] == "preparar_aviso":
                acontece.append("O aviso desta etapa sai no grupo de WhatsApp do escritório.")
            elif acao["tipo"] == "transferir":
                acontece.append("O atendimento é transferido para a equipe do escritório, como a automação da etapa manda.")
        if re.sub("[^a-z]", "", codigo.lower()) in _CODIGOS_FASE["assinado"]:
            avisos.append(aviso("Conta como contrato assinado no Placar. Use só se o lead assinou mesmo."))
        if lead["followup_id"]:
            conversa = fu._etapas_de_conversa(await fu._contexto_do_lead(c.pool, c.id_lead) or {})
            fica = regras.Config.de(lead["config_agente"].get("followup")).vale_para(codigo, conversa)
            acontece.append(f"O follow-up marcado para {quando(lead['followup_em'])} "
                            + ("continua, agora com os textos da etapa nova." if fica else "não sai: esta etapa não tem follow-up."))
        if codigo == "assinatura" and not await c.pool.fetchval(
                "select 1 from agentesia_contratos where id_lead = $1::uuid and situacao in ('gerado', 'assinado') limit 1", c.id_lead):
            avisos.append(aviso("Não há contrato gerado pela IA para este lead: em Assinatura ela cobra a assinatura de um link que "
                                "precisa já estar na conversa."))
        if lead["estado"] != "ativo" and destino["atende"]:
            avisos.append(aviso("A IA deste lead está desligada: a etapa muda, mas ela só responde depois de ativada."))
        return acontece, avisos

    @staticmethod
    async def _o_que_a_ficha_diz(c: Comando, destino: dict[str, Any]) -> list[Any]:
        """Mudar a etapa não muda a ficha do lead, e o agente novo lê a ficha: o que ali desqualifica ("que já tem
        advogado...") e o Closer sem triagem nenhuma (cerebro/situacoes.linha_sem_triagem)."""
        from app.banco.postgres import RepositorioPostgres
        from app.cerebro import catalogo, situacoes
        from app.cerebro.turno import ROTULO_DO_MOTIVO

        config = c.lead["config_agente"]
        if not config.get("catalogo") or not destino["atende"] or destino["codigo"] == "desqualificado":
            return []
        fatos, avisos = await RepositorioPostgres(c.pool).fatos_vigentes(c.id_lead), []
        if achado := catalogo.motivo_de_desqualificar(config, fatos):
            motivo = ROTULO_DO_MOTIVO.get(achado[0]) or f'"{achado[0]}: {achado[1]}"'.replace("_", " ")
            avisos.append(aviso(f"A ficha deste lead diz {motivo}. Se ele não corrigir isso na conversa, a IA pode "
                                + ("desqualificar de novo." if c.lead["etapa"] == "desqualificado" else "desqualificar.")))
        if destino["codigo"] == "closer" and catalogo.familia_do_produto(config) == "auxilio_acidente" \
                and not any(fatos.get(f) not in (None, "") for f in situacoes._FATOS_DA_TRIAGEM):
            avisos.append(aviso(f"A ficha não tem nada da triagem: o {destino['nome']} pode perguntar do acidente antes dos "
                                "honorários."))
        return avisos

    async def executar(self, c: Comando, dados: dict[str, Any]) -> dict[str, Any]:
        lead = c.lead
        etapas = await etapas_do_agente(c.pool, lead)
        destino = next((e for e in etapas if e["codigo"] == dados.get("etapa")), None)
        if destino is None:
            raise Recusa("Escolha uma das etapas do agente deste lead.", 400)
        if destino["atual"] or not await troca_etapa.trocar_pela_equipe(
                c.pool, id_escritorio=c.id_escritorio, id_lead=c.id_lead, de=lead["etapa"], codigo=destino["codigo"],
                config_agente=lead["config_agente"], origem="equipe", quem=DE_QUEM, id_usuario=c.usuario["id"], com_nota=False):
            raise Recusa(f"O lead já está em {destino['nome']}.")
        await c.registrar("trocar_etapa", f"Etapa do lead: {do_lead.nome_da_etapa(lead)} → {destino['nome']}, {DE_QUEM}",
                          antes={"etapa": lead["etapa"]}, depois={"etapa": destino["codigo"]})
        responde = destino["atende"] and lead["estado"] == "ativo" and lead["fala_em"]
        return feito(f"O lead está em {destino['nome']}", "Nada foi enviado ao lead.",
                     linhas=[linha("Antes", do_lead.nome_da_etapa(lead)), linha("Agora", destino["nome"], "bom")],
                     atalho=("reexecutar", f"Pedir a resposta do {destino['nome']} agora") if responde else None)
