"""Resumo da fila no grupo do escritório (dono, 28/12): quem espera a equipe, no WhatsApp, sem ninguém precisar abrir a aba.

Todo dia, na hora escolhida, o grupo de alerta da conta recebe até 10 leads que precisam de atenção e em que ninguém da equipe
entrou em ação: nome, motivo e link da conversa (texto e "todo dia" pedidos pelo dono em 02/01). Nasce DESLIGADO em todas as contas: liga em Superadmin > Configurações > Resumo da fila, conta por conta. Dia sem
ninguém esperando não manda nada.

Sem tabela nova: a escolha fica em agentesia_escritorios.config->'resumo_fila' ({"ligado", "hora"}) e o envio é uma ação
'notificar' da fila de sempre (app/acoes.py), com a chave do dia: dois servidores no ar ou um reinício não repetem.

GET /api/admin/resumo-fila                    contas com o grupo de alerta, e o que está ligado
GET /api/admin/resumo-fila/{id}/previa        o texto que sairia agora (não manda nada)
PUT /api/admin/resumo-fila/{id}               liga, desliga e muda a hora
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.cerebro.sinais import link_da_conversa
from app.gestao import supervisao as regra
from app.gestao.placar_calculo import BRASILIA
from app.gestao.rotas import ADMIN, Contexto, _repo

log = logging.getLogger("agentesia.resumo_fila")
api = APIRouter(prefix="/api/admin/resumo-fila")

NOMES = 10                       # quantos leads vão com nome e link; o resto vira número
HORA_PADRAO = 9
ATRASO_MAX_H = 2                 # servidor parado na hora marcada: ainda manda até aqui
ESPACO_S = (60, 150)             # entre um grupo e outro, como no relatório diário (não arriscar o número)
EVENTO = "resumo_da_fila"


# ------------------------------------------------------------------ o texto
def _espera(desde: str | None, momento: datetime) -> str:
    if not desde:
        return "agora"
    minutos = max(0, int((momento - datetime.fromisoformat(desde)).total_seconds() // 60))
    if minutos < 60:
        return f"{max(1, minutos)} min"
    return f"{minutos // 60} h" if minutos < 24 * 60 else f"{minutos // 1440} {'dia' if minutos < 2880 else 'dias'}"


def _nome(item: dict[str, Any]) -> str:
    nome = str(item.get("nome") or "").replace("*", "").strip()
    if nome and nome != "Sem nome":
        return nome[:40]
    return f"Lead com final {str(item.get('telefone') or '')[-4:] or '?'}"


def ninguem_agiu(item: dict[str, Any], momento: datetime) -> bool:
    """Espera a equipe e ninguém entrou em ação: nenhuma pessoa assumiu a conversa nem falou com o lead nas últimas 24 h."""
    equipe_em = item.get("_equipe_em")
    return (item["grupo"] in (*regra.DE_AGORA, "atrasado") and not item.get("alguem_pegou")
            and not (equipe_em and momento - equipe_em < timedelta(hours=regra.HOJE_H)))


def montar(fila: list[dict[str, Any]], config: dict[str, Any] | None, momento: datetime) -> str | None:
    """O texto do grupo, ou None quando ninguém espera. `fila` já vem na ordem da tela."""
    lista = [i for i in fila if ninguem_agiu(i, momento)]
    if not lista:
        return None
    linhas = ["🚨 *Leads que precisam de atenção e ninguém da equipe entrou em ação*"]
    for n, i in enumerate(lista[:NOMES], 1):
        linhas += ["", f"{n}. *{_nome(i)}* ({i['porque']}, espera há {_espera(i['espera_desde'], momento)})"]
        if link := link_da_conversa(config, i.get("_sessao")):
            linhas.append(link)
    resto = len(lista) - NOMES
    if resto > 0:
        linhas += ["", f"E mais {resto} na aba *Atendimento* do painel."]
    return "\n".join(linhas)


async def preparar(app: Any, id_escritorio: str) -> str | None:
    """`app`: o aplicativo no ar. O envio das 9 h roda sem ninguém com a tela aberta, então confere na hora, na plataforma,
    quem já está com uma pessoa; sem isso o grupo cobraria lead que alguém acabou de assumir."""
    from app.gestao import rotas_supervisao as sup

    pool = app.state.gestao.pool
    lido = await sup._ler(pool, id_escritorio)
    esperando = [i for i in lido["fila"] if ninguem_agiu(i, lido["momento"])]
    if esperando:
        sessoes = [i["_sessao"] for i in esperando[:NOMES * 2] if i["_sessao"]]
        try:
            await asyncio.wait_for(sup._conferir(SimpleNamespace(app=app), id_escritorio, sessoes), 40)
        except asyncio.TimeoutError:
            log.warning("resumo da fila: a plataforma demorou, vale só o banco (%s)", id_escritorio)
    fila = await sup._com_a_plataforma(pool, id_escritorio, lido["fila"], None)
    config = await pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", id_escritorio)
    return montar(fila, json.loads(config) if isinstance(config, str) else config, lido["momento"])


# ------------------------------------------------------------------ o envio
def _escolha(config: Any) -> dict[str, Any]:
    try:
        c = json.loads(config) if isinstance(config, str) else config
    except ValueError:
        c = None
    c = c if isinstance(c, dict) else {}
    hora = c.get("hora")
    return {"ligado": c.get("ligado") is True, "hora": hora if isinstance(hora, int) and 0 <= hora <= 23 else HORA_PADRAO}


async def enviar_devidos(app: Any, agora: datetime | None = None) -> int:
    """Põe na fila de envio o resumo de cada conta ligada cuja hora chegou. Devolve quantos."""
    from app.gestao.rotas_ao_vivo import _liberado

    pool = app.state.gestao.pool
    agora = agora or datetime.now(timezone.utc)
    local = agora.astimezone(BRASILIA)
    contas = await pool.fetch(
        """select e.id, e.nome, e.config->'resumo_fila' as escolha, g.id_grupo from agentesia_escritorios e
             join agentesia_grupo_alerta g on g.id_escritorio = e.id and g.ativo and g.id_grupo is not null
            where e.situacao = 'ativo' and e.config->'resumo_fila'->>'ligado' = 'true'
              and not exists (select 1 from agentesia_acoes a where a.chave_unica = e.id::text || $1)""", _chave_do_dia(local))
    enviados, espera = 0, 0.0
    for c in contas:
        hora = _escolha(c["escolha"])["hora"]
        if not hora <= local.hour <= hora + ATRASO_MAX_H or not await _liberado(pool, str(c["id"])):
            continue
        try:
            texto = await preparar(app, str(c["id"]))
        except Exception:  # noqa: BLE001 - uma conta não trava as outras; tenta de novo no próximo minuto
            log.exception("resumo da fila do escritório %s falhou", c["id"])
            continue
        # Ninguém esperando: fica registrado como feito, para não olhar de novo a cada minuto até o fim da hora.
        feito = await pool.fetchval(
            """insert into agentesia_acoes (id_escritorio, tipo, chave_unica, dados, situacao, proxima_em)
               values ($1, 'notificar', $1::uuid::text || $2, $3::jsonb, $4, $5) on conflict (chave_unica) do nothing returning id""",
            c["id"], _chave_do_dia(local),
            json.dumps({"via": "grupo", "grupo": c["id_grupo"], "para": c["id_grupo"], "rotulo": "Grupo de alerta",
                        "texto": texto or "", "evento": EVENTO}, ensure_ascii=False),
            "pendente" if texto else "cancelada", agora + timedelta(seconds=espera))
        if feito and texto:
            enviados += 1
            espera += random.uniform(*ESPACO_S)
    return enviados


def _chave_do_dia(local: datetime) -> str:
    return f":{EVENTO}:{local.date().isoformat()}"


async def rodar(app: Any, intervalo_s: float = 60.0) -> None:
    while True:
        try:
            await enviar_devidos(app)
        except Exception:  # noqa: BLE001 - tenta no próximo minuto
            log.exception("resumo da fila: a rodada falhou")
        await asyncio.sleep(intervalo_s)


# ------------------------------------------------------------------ rotas (só a equipe LawChat)
async def _conta(pool: Any, id_escritorio: str) -> Any:
    from app.gestao.rotas_supervisao import _UUID

    linha = _UUID.fullmatch(id_escritorio or "") and await pool.fetchrow(
        """select e.id, e.nome, e.config->'resumo_fila' as escolha, g.nome as grupo from agentesia_escritorios e
             left join agentesia_grupo_alerta g on g.id_escritorio = e.id and g.ativo and g.id_grupo is not null
            where e.id = $1::uuid""", id_escritorio)
    if not linha:
        raise HTTPException(404, "Escritório não encontrado.")
    return linha


@api.get("")
async def ver(pedido: Request, _: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    from app.gestao.rotas_ao_vivo import _liberado

    pool = _repo(pedido).pool
    linhas = await pool.fetch(
        """select e.id, e.nome, e.config->'resumo_fila' as escolha, g.nome as grupo,
                  (select row_to_json(x) from (select a.situacao, a.criado_em from agentesia_acoes a
                     where a.id_escritorio = e.id and a.tipo = 'notificar' and a.dados->>'evento' = $1
                     order by a.criado_em desc limit 1) x) as ultimo
             from agentesia_escritorios e
             left join agentesia_grupo_alerta g on g.id_escritorio = e.id and g.ativo and g.id_grupo is not null
            where e.situacao = 'ativo' and exists (select 1 from agentesia_agentes ag where ag.id_escritorio = e.id and ag.situacao = 'ativo')
            order by e.nome""", EVENTO)
    return [{"id": str(r["id"]), "nome": r["nome"], "grupo": r["grupo"], **_escolha(r["escolha"]),
             "ultimo": json.loads(r["ultimo"]) if isinstance(r["ultimo"], str) else r["ultimo"]}
            for r in linhas if await _liberado(pool, str(r["id"]))]


@api.get("/{id_escritorio}/previa")
async def previa(id_escritorio: str, pedido: Request, _: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    conta = await _conta(_repo(pedido).pool, id_escritorio)
    return {"texto": await preparar(pedido.app, str(conta["id"]))}


class Escolha(BaseModel):
    ligado: bool
    hora: int = Field(default=HORA_PADRAO, ge=0, le=23)


@api.put("/{id_escritorio}")
async def salvar(id_escritorio: str, dados: Escolha, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    repo = _repo(pedido)
    conta = await _conta(repo.pool, id_escritorio)
    if dados.ligado and not conta["grupo"]:
        raise HTTPException(400, "Esta conta ainda não tem o grupo de alerta ligado.")
    await repo.pool.execute(
        """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || jsonb_build_object('resumo_fila', $2::jsonb)
           where id = $1::uuid""", id_escritorio, json.dumps(dados.model_dump()))
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_escritorios",
                                   id_registro=id_escritorio, acao="alterou",
                                   resumo=f"Resumo da fila no grupo {'ligado' if dados.ligado else 'desligado'} às {dados.hora}h")
    return dados.model_dump()
