"""Equipe × IA (pedido do dono, 10/12): o que a equipe faz com os leads que a IA começou a atender.

Só métrica (nada disso entra no prompt nem muda a IA). Para cada lead que a IA atendeu no período:
- a equipe entrou na conversa? (1ª fala da equipe depois da 1ª da IA; a boas-vindas automática do WhatsApp não conta)
- em que etapa da IA o lead estava quando a equipe entrou;
- a equipe moveu o card no CRM (agentesia_lead_etapas.origem = 'equipe_crm', vindo do PANEL_CARD_STEP_CHANGE);
- sinais de contrato feito pela equipe: link de contrato/ZapSign mandado pela equipe, pedido de documentos (RG, CPF,
  comprovante), card em contrato/assinatura/assinado ou contrato assinado no sistema.
"Contrato com ajuda da IA" = a IA conversou antes e depois a equipe entrou e houve sinal de contrato. Muita fala da
equipe é áudio (sem texto): a lista dos leads com sinal serve para conferir à mão.

GET /api/relatorios/equipe-ia?dias=30          o escritório da sessão (Relatórios do cliente)
GET /api/admin/equipe-ia?dias=30&escritorio=   todos ou um escritório (Placar da IA)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.gestao.cache_curto import CacheQuente
from app.gestao.leads_de_teste import lead_de_teste
from app.gestao.rotas import ADMIN, GESTAO, Contexto, _repo
from app.gestao.rotas_placar import produto_sql
from app.gestao.rotas_relatorios import _fase, conversa_assinou_sql

api = APIRouter(prefix="/api")

_BOAS_VINDAS = r"^\s*Olá! 😊 É um prazer"
_LINK_CONTRATO = r"zapsign|tramitacaointeligente|app\.zap|assinatura eletr|link (do|para) (o )?contrato|assinar o contrato|contrato (para|pra) (voc|assin)"
_PEDE_DOCS = (r"(foto|envi|mand|precis)\w* .{0,60}(\mrg\M|\mcpf\M|\mcnh\M|comprovante de resid|documento pessoal|"
              r"documentos pessoais|identidade)")
ETAPAS_DE_CONTRATO = ("contratos", "assinatura", "assinado")
# Nome da coluna padrão do CRM (o mesmo das colunas criadas no onboarding), quando o espelho não tem o título.
COLUNA_PADRAO = {"contratos": "📄 Contrato em Elaboração", "assinatura": "✍️ Aguardando Assinatura", "assinado": "✅ Contrato Assinado"}
# Horário comercial (10/12, dono): segunda a sexta, das 8h às 18h (Brasília). Sábado e domingo são fora do horário.
FORA_DO_HORARIO_SQL = ("(extract(isodow from {c} at time zone 'America/Sao_Paulo') in (6, 7) "
                       "or extract(hour from {c} at time zone 'America/Sao_Paulo') < 8 "
                       "or extract(hour from {c} at time zone 'America/Sao_Paulo') >= 18)")
NOMES_ETAPA = {"sdr": "SDR (triagem)", "periodo_graca": "Período de graça", "closer": "Closer (proposta)",
               "contratos": "Contrato", "assinatura": "Assinatura", "assinado": "Assinado",
               "desqualificado": "Desqualificado", "analise": "Análise", None: "Sem etapa"}


def _sql(onde: str) -> str:
    return f"""
with base as materialized (
  select l.id, l.id_escritorio, l.criado_em, ct.nome, coalesce(et.codigo, 'sdr') as etapa_atual,
         coalesce(l.origem->>'importado_de', '') <> '' as importado,
         (select es.nome from agentesia_escritorios es where es.id = l.id_escritorio) as escritorio_nome,
         {produto_sql('l')} as produto,
         (select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'ia') as prim_ia
    from agentesia_leads l
    join agentesia_contatos ct on ct.id = l.id_contato
    left join agentesia_agente_etapas et on et.id = l.id_etapa
   where {onde} and not {lead_de_teste('l')}
), b as (
  select base.*,
         (select min(m.enviada_em) from agentesia_mensagens m where m.id_lead = base.id and m.autor = 'humano'
            and m.enviada_em > base.prim_ia and coalesce(m.texto, '') !~ '{_BOAS_VINDAS}') as equipe_em
    from base
), c as (
  select b.*,
         {_fase("coalesce((select h.etapa_para from agentesia_lead_etapas h where h.id_lead = b.id and h.criado_em <= b.equipe_em order by h.criado_em desc limit 1), 'sdr')")} as fase_na_entrada,
         (exists (select 1 from agentesia_lead_etapas h where h.id_lead = b.id and h.origem = 'equipe_crm')
          or exists (select 1 from agentesia_eventos ev where ev.id_lead = b.id and ev.tipo = 'card_movido_pela_equipe'))
           as card_equipe,
         -- 11/12 (dono): "contrato pelo card" só quando a EQUIPE moveu o card para contrato/assinatura/assinado (card que
         -- o sistema moveu não conta por aqui; o contrato da IA já entra como "só IA").
         exists (select 1 from agentesia_lead_etapas h where h.id_lead = b.id and h.origem = 'equipe_crm'
                   and {_fase('h.etapa_para')} = 'assinado')
         -- 20/12 (dono: "os dados estão todos errados"): card em Contrato ou Aguardando Assinatura contava como contrato
         -- fechado aqui e não no Placar (30 dias: 55 aqui). Agora só o card em contrato assinado conta; o resto fica a conferir.
         -- 11/12: o card não troca mais a etapa; o movimento da equipe fica no evento card_movido_pela_equipe
         or exists (select 1 from agentesia_eventos ev where ev.id_lead = b.id and ev.tipo = 'card_movido_pela_equipe'
                   and {_fase("ev.detalhe->>'etapa_da_coluna'")} = 'assinado')
         -- 12/12 (dono, migração da Alves): lead trazido do fluxo antigo (n8n, Weaver) com o card já numa etapa de contrato
         -- ou que veio como contrato assinado (ZapSign, conferido na importação): quem moveu foi a equipe, lá. Conta
         -- direto, como o card movido aqui; sem isso ficava "a conferir" mesmo com o card em assinado.
         or (b.importado and (exists (select 1 from agentesia_crm_espelho x where x.id_lead = b.id and not x.arquivado
                                         and x.fase = 'assinado')
                              or exists (select 1 from agentesia_lead_etapas h where h.id_lead = b.id
                                            and h.etapa_para = 'contrato_assinado'))) as card_equipe_contrato,
         exists (select 1 from agentesia_mensagens m where m.id_lead = b.id and m.autor = 'humano' and m.enviada_em >= b.equipe_em
                   and m.texto ~* '{_LINK_CONTRATO}') as link_contrato,
         exists (select 1 from agentesia_mensagens m where m.id_lead = b.id and m.autor = 'humano' and m.enviada_em >= b.equipe_em
                   and m.texto ~* '{_PEDE_DOCS}') as pediu_docs,
         -- link da ZapSign mandado ao lead (pela equipe ou pela IA, aqui ou no fluxo antigo)
         exists (select 1 from agentesia_mensagens m where m.id_lead = b.id and m.autor in ('humano', 'ia')
                   and m.texto ~* '(zapsign|tramitacaointeligente)[.]com[.]br') as link_zapsign,
         exists (select 1 from agentesia_contratos k where k.id_lead = b.id and k.situacao = 'assinado') as assinado,
         {conversa_assinou_sql('b.id')} is not null as conversa_disse,
         (select x.fase from agentesia_crm_espelho x where x.id_lead = b.id and not x.arquivado
           order by x.atualizado_em_helena desc nulls last limit 1) as fase_card,
         (select x.etapa_titulo from agentesia_crm_espelho x where x.id_lead = b.id and not x.arquivado
           order by x.atualizado_em_helena desc nulls last limit 1) as coluna_card,
         -- Interrupção da IA (11/12): quem falou por último antes da equipe entrar (a IA esperando o lead = a equipe
         -- interrompeu; o lead = a equipe foi responder) e quantos minutos depois dessa fala.
         (select m.autor from agentesia_mensagens m where m.id_lead = b.id and m.enviada_em < b.equipe_em
             and m.autor in ('ia', 'lead') order by m.enviada_em desc limit 1) as antes_autor,
         extract(epoch from b.equipe_em - (select max(m.enviada_em) from agentesia_mensagens m where m.id_lead = b.id
             and m.enviada_em < b.equipe_em and m.autor in ('ia', 'lead'))) / 60.0 as minutos_ate_equipe,
         -- conferência manual no Placar ("assinou" / "não assinou"): a última marcação vale
         -- (20/12: "não assinou" deixa de valer se depois dela o card foi para assinado ou a conversa mostrou a assinatura)
         (select case when (ev.detalhe->>'assinou')::boolean is false and not coalesce((ev.detalhe->>'sem_direito')::boolean, false)
                       and (exists (select 1 from agentesia_lead_etapas h where h.id_lead = b.id and h.criado_em > ev.criado_em
                                      and {_fase('h.etapa_para')} = 'assinado')
                            or exists (select 1 from agentesia_eventos e2 where e2.id_lead = b.id and e2.criado_em > ev.criado_em
                                      and e2.tipo = 'card_movido_pela_equipe' and {_fase("e2.detalhe->>'etapa_da_coluna'")} = 'assinado')
                            or ({conversa_assinou_sql('b.id', 'ev.criado_em')} is not null
                                and (select x.fase from agentesia_crm_espelho x where x.id_lead = b.id and not x.arquivado
                                      order by x.atualizado_em_helena desc nulls last limit 1) in ('assinatura', 'assinado')))
                      then null else (ev.detalhe->>'assinou')::boolean end
            from agentesia_eventos ev where ev.id_lead = b.id
             and ev.tipo = 'contrato_conferido' order by ev.criado_em desc limit 1) as conferido,
         -- "não tem direito" (dono, 12/12): contrato descartado; conta como não assinou, com o motivo à parte
         (select coalesce((ev.detalhe->>'sem_direito')::boolean, false) from agentesia_eventos ev where ev.id_lead = b.id
             and ev.tipo = 'contrato_conferido' order by ev.criado_em desc limit 1) as sem_direito
    from b where b.prim_ia is not null
)
select c.*,
       -- 20/12: a mesma régua do Placar: "já assinei" conta sozinho só com o card em Assinatura ou Assinado; senão, a conferir
       (conversa_disse and (coalesce(fase_card, '') in ('assinatura', 'assinado') or {_fase('etapa_atual')} in ('assinatura', 'assinado'))) as conversa_assinou,
       (equipe_em is not null and coalesce(fase_na_entrada, '') <> 'assinado' and (link_contrato or pediu_docs or assinado or conversa_disse
             or coalesce(fase_card, '') in ('contratos', 'assinatura', 'assinado'))) as contrato_com_ajuda
  from c"""


def _interrupcao(equipe: list[dict[str, Any]], fechou: list[dict[str, Any]]) -> dict[str, Any]:
    """Quando a equipe entra: com a IA esperando a resposta do lead (interrompeu) ou para responder o lead (ajudou);
    tempo até entrar (mediana, em minutos); em que etapa interrompe; e quanto cada caso vira contrato."""
    ids_fechou = {id(r) for r in fechou}

    def bloco(grupo: list[dict[str, Any]]) -> dict[str, Any]:
        minutos = sorted(float(r["minutos_ate_equipe"]) for r in grupo if r.get("minutos_ate_equipe") is not None)
        contratos = sum(1 for r in grupo if id(r) in ids_fechou)
        return {"leads": len(grupo), "pct": round(100.0 * len(grupo) / len(equipe), 1) if equipe else None,
                "minutos_mediana": round(minutos[len(minutos) // 2]) if minutos else None,
                "ate_5_min": sum(1 for m in minutos if m <= 5),
                "contratos": contratos, "conversao": round(100.0 * contratos / len(grupo), 1) if grupo else None}
    interrompeu = [r for r in equipe if r.get("antes_autor") == "ia"]
    ajudou = [r for r in equipe if r.get("antes_autor") == "lead"]
    por_etapa: dict[str, int] = {}
    for r in interrompeu:
        nome = NOMES_ETAPA.get(r["fase_na_entrada"], r["fase_na_entrada"] or "SDR (triagem)")
        por_etapa[nome] = por_etapa.get(nome, 0) + 1
    return {"interrompeu": bloco(interrompeu), "ajudou": bloco(ajudou),
            "interrompeu_por_etapa": sorted(({"etapa": k, "leads": v} for k, v in por_etapa.items()), key=lambda x: -x["leads"])}


def montar(linhas: list[dict[str, Any]], dias: int) -> dict[str, Any]:
    total = len(linhas)
    equipe = [r for r in linhas if r["equipe_em"]]
    por_etapa: dict[str, int] = {}
    for r in equipe:
        nome = NOMES_ETAPA.get(r["fase_na_entrada"], r["fase_na_entrada"] or "SDR (triagem)")
        por_etapa[nome] = por_etapa.get(nome, 0) + 1
    ajuda = [r for r in linhas if r["contrato_com_ajuda"] and not r["assinado"]]   # (filtrado abaixo)
    # Contrato IA + equipe: a IA conversou antes, a equipe entrou, e o contrato saiu (marcado "assinou" na conferência
    # ou assinado no sistema). "Não assinou" na conferência tira o lead da conta.
    # 10/12 (dono): card na etapa de contrato (contrato, assinatura, assinado) conta como fechado direto, sem
    # conferência, para qualquer cliente. O que não tem card nem contrato no sistema fica para conferir.
    # 11/12 (dono): também conta sozinho quando a conversa mostra a assinatura (lead "assinei", equipe "recebi a
    # assinatura"). A pessoa só confere; "Não assinou" tira.
    def so_card_em_contrato(r: dict[str, Any]) -> bool:
        # 12/12 (dono): card na coluna "Contrato" sem link da ZapSign ainda é coleta de dados: não entra em "Contratos da
        # equipe" (nem conta, nem fica a conferir). Entra quando muda: link enviado, card em assinatura/assinado, ou
        # assinatura na conversa ou no sistema.
        return (r.get("fase_card") == "contratos" and not r.get("link_zapsign") and not r["assinado"]
                and not r.get("conversa_assinou") and r.get("conferido") is None)

    def saiu_do_contrato(r: dict[str, Any]) -> bool:
        # 18/12 (dono): o card foi para Desqualificado (ou Não assinou) sem contrato assinado no sistema nem conferido:
        # deixa de contar (a mesma regra de _lead_sql) e não volta para a lista de conferir.
        return (r.get("fase_card") in ("desqualificado", "nao_assinou") and not r["assinado"]
                and r.get("conferido") is None)

    def no_contrato(r: dict[str, Any]) -> bool:
        if so_card_em_contrato(r) or saiu_do_contrato(r):
            return False
        return bool(r.get("card_equipe_contrato")) or bool(r.get("conversa_assinou")) or r["assinado"]

    # 11/12 (dono): contrato gerado pela IA e assinado é da IA ("só IA"); aqui ficam só os fechados pela equipe (card na
    # etapa de contrato ou conferido "assinou") sem contrato da IA, para o mesmo lead não contar nos dois.
    ajuda = [r for r in ajuda if not so_card_em_contrato(r) and not saiu_do_contrato(r)]
    fechou = [r for r in equipe if not r["assinado"] and (r.get("conferido") is True
              or (r.get("conferido") is None and r["fase_na_entrada"] != "assinado" and no_contrato(r)))]
    conversao: dict[str, list[int]] = {}
    for r in equipe:
        nome = NOMES_ETAPA.get(r["fase_na_entrada"], r["fase_na_entrada"] or "SDR (triagem)")
        par = conversao.setdefault(nome, [0, 0])
        par[0] += 1
        par[1] += r in fechou

    def pct(a: int, b: int) -> float | None:
        return round(100.0 * a / b, 1) if b else None

    lista = []
    # Os que faltam conferir primeiro, depois os mais recentes.
    for r in sorted(ajuda, key=lambda x: (x.get("conferido") is not None or no_contrato(x), -x["equipe_em"].timestamp()))[:80]:
        sinais = [s for s, ok in (("link de contrato enviado pela equipe", r["link_contrato"]),
                                  ("equipe pediu documentos", r["pediu_docs"]),
                                  ("contrato assinado no sistema", r["assinado"]),
                                  ("a conversa mostra a assinatura", r.get("conversa_disse") or r.get("conversa_assinou")),
                                  # 12/12 (dono): o nome da coluna como está no CRM, com o emoji ("✅ Contrato Assinado"),
                                  # em vez de "card em assinado"/"card em assinatura", que confundiam
                                  (f"Card em {r.get('coluna_card') or COLUNA_PADRAO.get(r['fase_card'], r['fase_card'])}",
                                   (r["fase_card"] or "") in ("contratos", "assinatura", "assinado")),
                                  ("card movido pela equipe", r["card_equipe"])) if ok]
        lista.append({"id": str(r["id"]), "nome": r["nome"], "criado_em": r["criado_em"].isoformat(),
                      "escritorio": r.get("escritorio_nome"), "produto": r.get("produto"),
                      "equipe_em": r["equipe_em"].isoformat(),
                      "etapa_na_entrada": NOMES_ETAPA.get(r["fase_na_entrada"], r["fase_na_entrada"]), "sinais": sinais,
                      "conferido": True if r.get("conferido") is None and no_contrato(r) else r.get("conferido"),
                      "sem_direito": bool(r.get("sem_direito")) and r.get("conferido") is False,
                      "pelo_card": r.get("conferido") is None and no_contrato(r),
                      # por que contou sozinho (mostrado no selo): card movido pela equipe, a conversa ou o sistema
                      "contou_por": None if r.get("conferido") is not None or not no_contrato(r) else
                                    "card" if r.get("card_equipe_contrato") else "conversa" if r.get("conversa_assinou") else "sistema"})
    opcoes = sorted({(str(r.get("id_escritorio") or ""), r.get("escritorio_nome") or "") for r in linhas if r.get("id_escritorio")},
                    key=lambda x: x[1])
    return {
        "dias": dias, "leads_ia": total,
        "opcoes_escritorios": [{"id": i, "nome": nm} for i, nm in opcoes],
        "opcoes_produtos": sorted({r.get("produto") for r in linhas if r.get("produto")}),
        "equipe_entrou": len(equipe), "equipe_entrou_pct": pct(len(equipe), total),
        "equipe_por_etapa": sorted(({"etapa": k, "leads": v} for k, v in por_etapa.items()), key=lambda x: -x["leads"]),
        "card_movido_pela_equipe": sum(1 for r in linhas if r["card_equipe"]),
        "link_contrato_equipe": sum(1 for r in equipe if r["link_contrato"]),
        "pediu_documentos": sum(1 for r in equipe if r["pediu_docs"]),
        "contratos_com_ajuda_da_ia": len(ajuda),
        "contratos_com_ajuda_pct": pct(len(ajuda), len(equipe)),
        # A IA fechou sozinha: assinado sem a equipe, ou a equipe só entrou depois de assinado.
        "contratos_ia_mais_equipe": len(fechou),
        "interrupcao": _interrupcao(equipe, fechou),
        "a_conferir": sum(1 for r in ajuda if r.get("conferido") is None and not no_contrato(r)),
        "conversao_por_etapa": sorted(({"etapa": k, "leads": v[0], "contratos": v[1], "pct": pct(v[1], v[0])}
                                       for k, v in conversao.items()), key=lambda x: -x["leads"]),
        # 11/12 (dono): contrato gerado pela IA no sistema e assinado conta como da IA, mesmo com a equipe na conversa.
        "contratos_so_ia": sum(1 for r in linhas if r["assinado"]),
        "leads_para_conferir": lista,
    }


# 20/12 (dono: o filtro demorava 6 a 12 s): no Placar, a leitura de todos os escritórios é feita uma vez, em fatias de 15
# dias (cada consulta curta), guardada e renovada a cada 10 min; escritório, produto e 7/30/90 dias só recortam.
_LINHAS = CacheQuente(600.0, laco_max=1)
DIAS_GUARDADOS = 90
FATIA_DIAS = 15


async def _linhas_de_todos(pool: Any, desde: datetime, escritorio: str | None, fresco: bool = False) -> tuple[list[dict[str, Any]], str]:
    """(linhas do filtro, quando foram lidas do banco)."""
    async def ler() -> dict[str, Any]:
        lido = datetime.now(timezone.utc).isoformat()
        fim = datetime.now(timezone.utc) + timedelta(days=1)
        piso = min(desde, fim - timedelta(days=DIAS_GUARDADOS + 1))
        linhas: list[dict[str, Any]] = []
        while fim > piso:
            ini = max(piso, fim - timedelta(days=FATIA_DIAS))
            linhas += [dict(r) for r in await pool.fetch(_sql("l.criado_em >= $1 and l.criado_em < $2"), ini, fim)]
            fim = ini
        return {"em": lido, "linhas": linhas}
    recente = desde > datetime.now(timezone.utc) - timedelta(days=DIAS_GUARDADOS + 1)
    guardado = await (_LINHAS.obter((id(pool),), ler, fresco=fresco) if recente else ler())
    return [r for r in guardado["linhas"] if r["criado_em"] >= desde and (not escritorio or str(r["id_escritorio"]) == escritorio)], guardado["em"]


async def _reler_linha(pool: Any, id_lead: Any) -> None:
    """Conferiu um lead: troca só a linha dele na leitura guardada (reler os 90 dias levava ~10 s por clique)."""
    novas = [dict(r) for r in await pool.fetch(_sql("l.id = $1::uuid"), str(id_lead))]
    _LINHAS.trocar((id(pool),), lambda g: {**g, "linhas": novas + [r for r in g["linhas"] if str(r["id"]) != str(id_lead)]})


async def _calcular(pool: Any, dias: int, escritorio: str | None, produto: str | None = None,
                    geral: bool = False, fresco: bool = False) -> dict[str, Any]:
    dias = max(1, min(int(dias or 30), 180))
    desde = datetime.now(timezone.utc) - timedelta(days=dias)
    lido = datetime.now(timezone.utc).isoformat()
    if escritorio and not geral:
        linhas = [dict(r) for r in await pool.fetch(_sql("l.criado_em >= $1 and l.id_escritorio = $2::uuid"), desde, escritorio)]
    else:
        linhas, lido = await _linhas_de_todos(pool, desde, escritorio, fresco)
    opcoes_produtos = sorted({r.get("produto") for r in linhas if r.get("produto")})
    opcoes_escritorios = sorted({(str(r["id_escritorio"]), r.get("escritorio_nome") or "") for r in linhas}, key=lambda x: x[1])
    if produto:
        linhas = [r for r in linhas if r.get("produto") == produto]
    resultado = montar(linhas, dias)
    # As opções dos filtros vêm de todos os leads do período (não somem ao escolher um produto).
    resultado["opcoes_produtos"] = opcoes_produtos
    resultado["opcoes_escritorios"] = [{"id": i, "nome": nm} for i, nm in opcoes_escritorios]
    # Contratos assinados no período (pela data da assinatura) e quantos fora do horário comercial.
    quando = "coalesce(k.lead_assinou_em, k.assinado_em, k.concluido_em)"
    args_k: list[Any] = [desde]
    onde_k = f"{quando} >= $1"
    if escritorio:
        args_k.append(escritorio)
        onde_k += " and k.id_escritorio = $2::uuid"
    k = await pool.fetchrow(
        f"""select count(*)::int as total, count(*) filter (where {FORA_DO_HORARIO_SQL.format(c=quando)})::int as fora
              from agentesia_contratos k join agentesia_leads l on l.id = k.id_lead
             where k.situacao = 'assinado' and {onde_k} and not {lead_de_teste('l')}""", *args_k)
    total, fora = int(k["total"] or 0), int(k["fora"] or 0)
    resultado["calculado_em"] = lido
    resultado["contratos_assinados"] = total
    resultado["contratos_fora_do_horario"] = fora
    resultado["contratos_fora_do_horario_pct"] = round(100.0 * fora / total, 1) if total else None
    return resultado


# 11/12 (dono): abre na hora e se renova sozinho a cada 10 min; a conferência limpa (o número muda na hora).
_CACHE = CacheQuente(600.0)


async def _calcular_guardado(pool: Any, dias: int, escritorio: str | None, produto: str | None = None,
                             fresco: bool = False, geral: bool = False) -> dict[str, Any]:
    async def calcular() -> dict[str, Any]:
        return await _calcular(pool, dias, escritorio, produto, geral, fresco)
    if geral:                                     # as linhas já ficam guardadas em _LINHAS: um cache só
        return await calcular()
    return await _CACHE.obter((id(pool), dias, escritorio, produto), calcular, fresco=fresco)


async def aquecer(pool: Any) -> None:
    """12/12: a visão de abertura do Placar (30 dias, todos os escritórios) já calculada ao subir o painel."""
    await _calcular_guardado(pool, 30, None, geral=True)


@api.get("/relatorios/equipe-ia")
async def equipe_ia(pedido: Request, dias: int = 30, fresco: bool = False, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    return await _calcular_guardado(_repo(pedido).pool, dias, ctx.escritorio(), fresco=fresco)


async def _lead_do_contexto(pool: Any, ctx: Contexto, id_lead: str) -> dict[str, Any]:
    import re
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", id_lead or ""):
        raise HTTPException(404, "Lead não encontrado.")
    lead = await pool.fetchrow("select id, id_escritorio from agentesia_leads where id = $1::uuid", id_lead)
    if not lead or (not ctx.admin and str(lead["id_escritorio"]) != ctx.escritorio()):
        raise HTTPException(404, "Lead não encontrado.")
    return dict(lead)


@api.get("/equipe-ia/conversa/{id_lead}")
async def conversa(id_lead: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """A conversa do lead (as 150 últimas mensagens), para conferir no Placar se o contrato da equipe foi assinado."""
    pool = _repo(pedido).pool
    lead = await _lead_do_contexto(pool, ctx, id_lead)
    linhas = [dict(r) for r in await pool.fetch(
        """select id, id_externo, autor, tipo, coalesce(nullif(texto_extraido, ''), texto) as texto, url_midia, enviada_em
             from (select * from agentesia_mensagens where id_lead = $1::uuid order by enviada_em desc limit 150) m
            order by enviada_em""", id_lead)]
    await _completar_midias(pedido, pool, str(lead["id_escritorio"]), linhas)
    return {"mensagens": [{"autor": r["autor"], "tipo": r["tipo"], "texto": r["texto"], "url_midia": r["url_midia"],
                           "enviada_em": r["enviada_em"].isoformat() if r["enviada_em"] else None} for r in linhas]}


async def _completar_midias(pedido: Request, pool: Any, id_escritorio: str, linhas: list[dict[str, Any]]) -> None:
    """Áudio, vídeo, imagem ou documento da equipe sem link (veio do celular, o webhook chega sem o arquivo): busca o
    link na Helena e guarda na mensagem, para tocar na janela da conferência. No máximo 30 por abertura."""
    import asyncio
    faltam = [r for r in linhas if r["tipo"] in ("audio", "video", "imagem", "documento") and not r["url_midia"]
              and r["id_externo"]][-30:]
    if not faltam:
        return
    from app.banco.postgres import token_helena
    from app.canal.helena_conta import HelenaConta
    token = await token_helena(pool, id_escritorio)
    if not token:
        return
    conta = HelenaConta(token, pedido.app.state.cfg.helena_url)
    sem = asyncio.Semaphore(5)

    async def um(r: dict[str, Any]) -> None:
        async with sem:
            try:
                link = await conta.arquivo_da_mensagem(str(r["id_externo"]))
            except Exception:                         # noqa: BLE001 - sem o link, a mensagem só não toca
                return
            if link:
                r["url_midia"] = link
                await pool.execute("update agentesia_mensagens set url_midia = $2 where id = $1 and url_midia is null",
                                   r["id"], link)
    await asyncio.gather(*(um(r) for r in faltam))


class Conferencia(BaseModel):
    id_lead: str
    assinou: bool | None = None          # None = desfaz a marcação
    sem_direito: bool = False            # "não tem direito" (dono, 12/12): contrato descartado = não assinou, com motivo
    motivo: str | None = None            # por que não tem direito (opcional): vai para os casos de estudo
    assinado_em: datetime | None = None  # 20/12: o dia em que a conversa mostra a assinatura (sem ela, conta hoje)


@api.post("/equipe-ia/conferir")
async def conferir(dados: Conferencia, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Marca o lead como contrato assinado (ou não) depois de olhar a conversa. Fica em agentesia_eventos (resolvido:
    não aparece em Erros) e entra na conta "IA + equipe"."""
    pool = _repo(pedido).pool
    lead = await _lead_do_contexto(pool, ctx, dados.id_lead)
    if dados.sem_direito:
        dados.assinou = False
    if dados.assinou and dados.assinado_em is None:
        # Confirmou um contrato que a ZapSign ou a auditoria já tinha datado: a data continua. Sem isso ele mudaria para hoje
        # e o grupo do cliente receberia "contrato assinado" de uma assinatura antiga (20/12).
        dados.assinado_em = await pool.fetchval(
            """select case when (u.detalhe->>'assinou')::boolean then (u.detalhe->>'assinado_em')::timestamptz end
                 from (select detalhe from agentesia_eventos where id_lead = $1 and tipo = 'contrato_conferido'
                        order by criado_em desc limit 1) u""", lead["id"])
    descricao = ("Contrato descartado: o lead não tem direito." if dados.sem_direito else
                 {True: "Contrato da equipe conferido: assinou.", False: "Contrato da equipe conferido: não assinou.",
                  None: "Conferência do contrato desfeita."}[dados.assinou])
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, resolvido_em)
           values ($1, $2, 'contrato_conferido', 'info', 'cliente', $3, $4::jsonb, now())""",
        lead["id_escritorio"], lead["id"], descricao,
        json.dumps({"assinou": dados.assinou, "sem_direito": dados.sem_direito, "por": ctx.id_usuario,
                    **({"assinado_em": dados.assinado_em.isoformat()} if dados.assinou and dados.assinado_em else {}),
                    **({"motivo": dados.motivo.strip()[:500]} if dados.sem_direito and (dados.motivo or "").strip() else {})},
                   ensure_ascii=False))
    movido = await _mover_card_para_assinado(pool, lead) if dados.assinou else False
    desqualificado = await _desqualificar(pool, lead) if dados.sem_direito else False
    await _reler_linha(pool, lead["id"])
    _limpar_paineis()
    from app.gestao import placar_base
    await placar_base.reler(pool, str(lead["id"]))       # o Placar já mostra o número novo
    return {"ok": True, "card_movido": movido, "desqualificado": desqualificado}


async def _desqualificar(pool: Any, lead: dict[str, Any]) -> bool:
    """12/12 (dono): "não tem direito" = contrato ruim; o lead vai para a etapa Desqualificado e o card para a coluna de
    desqualificado do CRM. Como no "assinou": só move (sem nota, sem etiqueta, sem aviso, sem a IA falar com o lead).
    Falha não derruba a marcação."""
    from app.contrato import servico as contrato_servico
    try:
        de = await pool.fetchval(
            """select et.codigo from agentesia_leads l left join agentesia_agente_etapas et on et.id = l.id_etapa
                where l.id = $1""", lead["id"])
        mudou = await contrato_servico.mover_lead_para_etapa(pool, str(lead["id"]), "desqualificado",
                                                              origem="equipe_conferencia")
        if mudou:
            await pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                   values ($1, $2, 'etapa_trocada', 'info', 'cliente', $3, $4::jsonb)""",
                lead["id_escritorio"], lead["id"], f"Etapa do lead: {de or '-'} → desqualificado (não tem direito, Placar).",
                json.dumps({"de": de, "para": "desqualificado", "origem": "equipe_conferencia"}))
            from app.webhooks import registro as webhooks
            await webhooks.dos_gatilhos(pool, lead["id_escritorio"], {"id": lead["id"], "etapa": de}, ["etapa:desqualificado"],
                                        f"equipe_conferencia-{uuid.uuid4().hex[:8]}", por="equipe")
        await _mover_card(pool, lead, "etapa:desqualificado", "conferido_sem_direito")
        return mudou
    except Exception:
        import logging
        logging.getLogger("agentesia.equipe_ia").exception("falha ao desqualificar pela conferência (lead %s)", lead["id"])
        return False


def _limpar_paineis() -> None:
    """A conferência muda os números da Equipe × IA e do Placar: os dois recalculam no próximo pedido."""
    _CACHE.limpar()
    from app.gestao import rotas_placar
    rotas_placar._CACHE.clear()


async def _mover_card_para_assinado(pool: Any, lead: dict[str, Any]) -> bool:
    """11/12 (dono): marcado "assinou", o card do lead vai para a coluna de contrato assinado do CRM (a mesma da automação),
    para os números e o CRM ficarem completos. Só move: sem nota, sem etiqueta, sem aviso. Falha não derruba a marcação."""
    return await _mover_card(pool, lead, "etapa:contrato_assinado", "conferido_assinou")


async def _mover_card(pool: Any, lead: dict[str, Any], gatilho_regra: str, gatilho: str) -> bool:
    """Põe na fila só o 'mover_card' para a coluna que a automação do `gatilho_regra` usa."""
    from app import automacoes
    try:
        linha = await pool.fetchrow(
            """select a.config as config_agente,
                      (select i.config from agentesia_integracoes i where i.id_escritorio = l.id_escritorio and i.tipo = 'crm') as config_crm
                 from agentesia_leads l join agentesia_agentes a on a.id = l.id_agente where l.id = $1""", lead["id"])
        if not linha:
            return False
        def _j(v: Any) -> dict[str, Any]:
            return (json.loads(v) if isinstance(v, str) else dict(v or {})) if v else {}
        config_crm = _j(linha["config_crm"])
        regras = automacoes.config_efetiva(_j(linha["config_agente"]), config_crm).get("automacoes") or {}
        coluna = (regras.get(gatilho_regra) or {}).get("coluna_crm")
        id_painel = config_crm.get("id_painel")
        if not coluna or not id_painel:
            return False
        await pool.execute(
            """insert into agentesia_acoes (id_escritorio, id_lead, id_turno, tipo, chave_unica, dados, proxima_em)
               values ($1::uuid, $2::uuid, null, 'mover_card', $3, $4::jsonb, now())
               on conflict (chave_unica) do nothing""",
            lead["id_escritorio"], lead["id"], f"{lead['id']}:{gatilho}:card",
            json.dumps({"id_painel": id_painel, "id_etapa_helena": coluna, "gatilho": gatilho}))
        return True
    except Exception:
        import logging
        logging.getLogger("agentesia.equipe_ia").exception("falha ao pedir o card em contrato assinado (lead %s)", lead["id"])
        return False


@api.get("/admin/equipe-ia")
async def equipe_ia_admin(pedido: Request, dias: int = 30, escritorio: str | None = None, produto: str | None = None,
                          fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    import re
    if escritorio and not re.fullmatch(r"[0-9a-fA-F-]{36}", escritorio):
        raise HTTPException(400, "Escritório inválido.")
    return await _calcular_guardado(_repo(pedido).pool, dias, escritorio or None, (produto or "").strip()[:200] or None,
                                    fresco=fresco, geral=True)


# ---------------------------------------------------------------------------------------------- casos de estudo
# 12/12 (dono): lead marcado "não tem direito" (a IA levou até o contrato um caso que o escritório descartou) vai para
# uma lista à parte no Placar, para estudar depois e melhorar a IA. Vale a última conferência do lead (se depois
# alguém desfez ou marcou outra coisa, sai da lista). "Estudado" é um evento 'caso_estudado' (o último vale).
@api.get("/admin/equipe-ia/estudo")
async def casos_de_estudo(pedido: Request, escritorio: str | None = None, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    import re
    if escritorio and not re.fullmatch(r"[0-9a-fA-F-]{36}", escritorio):
        raise HTTPException(400, "Escritório inválido.")
    linhas = await _repo(pedido).pool.fetch(
        """with ultima as (
             select distinct on (ev.id_lead) ev.id_lead, ev.criado_em, ev.detalhe
               from agentesia_eventos ev where ev.tipo = 'contrato_conferido'
              order by ev.id_lead, ev.criado_em desc)
           select l.id, c.nome, e.nome as escritorio, a.nome as agente, u.criado_em as marcado_em,
                  u.detalhe->>'motivo' as motivo, us.nome as quem, c.telefone_normalizado as telefone,
                  (select coalesce((x.detalhe->>'estudado')::boolean, true) from agentesia_eventos x
                    where x.id_lead = l.id and x.tipo = 'caso_estudado' order by x.criado_em desc limit 1) as estudado
             from ultima u
             join agentesia_leads l on l.id = u.id_lead
             join agentesia_contatos c on c.id = l.id_contato
             join agentesia_escritorios e on e.id = l.id_escritorio
             left join agentesia_agentes a on a.id = l.id_agente
             left join agentesia_usuarios us on us.id::text = u.detalhe->>'por'
            where coalesce((u.detalhe->>'sem_direito')::boolean, false)
              and ($1::uuid is null or l.id_escritorio = $1::uuid)
            order by u.criado_em desc limit 300""", escritorio or None)
    casos = [{"id": str(r["id"]), "nome": r["nome"], "escritorio": r["escritorio"], "agente": r["agente"],
              "telefone": r["telefone"], "marcado_em": r["marcado_em"].isoformat(), "motivo": r["motivo"],
              "quem": r["quem"], "estudado": bool(r["estudado"])} for r in linhas]
    return {"casos": casos, "a_estudar": sum(1 for c in casos if not c["estudado"])}


class Estudado(BaseModel):
    estudado: bool = True
    nota: str | None = None


@api.post("/admin/equipe-ia/estudo/{id_lead}")
async def marcar_estudado(id_lead: str, dados: Estudado, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    lead = await _lead_do_contexto(pool, ctx, id_lead)
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, resolvido_em)
           values ($1, $2, 'caso_estudado', 'info', 'lawchat', $3, $4::jsonb, now())""",
        lead["id_escritorio"], lead["id"], "Caso de estudo: estudado." if dados.estudado else "Caso de estudo: reaberto.",
        json.dumps({"estudado": dados.estudado, "por": ctx.id_usuario,
                    **({"nota": dados.nota.strip()[:1000]} if (dados.nota or "").strip() else {})}, ensure_ascii=False))
    return {"ok": True}
