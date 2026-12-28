"""Etapa "Análise Manual" do CRM: o card acompanha o lead que a IA passou para a equipe (dono, 27/12).

Antes o lead em análise só ganhava a etiqueta "🙋 Análise Humana". Agora o card também vai para a coluna "Análise
Manual" do painel da conta e sai de lá sozinho. A coluna fica em etapas_por_tipo["ANALISE_MANUAL"] da integração crm: é
o 7º tipo, opcional. Conta sem ela: a vigia procura a coluna pelo nome e liga; se o painel não tem, segue só com a
etiqueta e a LawChat é avisada (contas_sem_etapa).

Quem está em análise: lead pausado por um motivo de ia_controle.PAUSAS_DA_LAWCHAT (a mesma condição da etiqueta).

ENTRA  uma vez por pausa. A marca da pausa é a ação da etiqueta (chave '<lead>:ia:pausa:<turno>:etiqueta') e a chave da
       entrada sai dela: a equipe que tirar o card da coluna não é desfeita.
SAI    quando o lead deixa de estar pausado (IA religada, encerrado). Volta para a coluna de onde veio; se a etapa do
       lead mudou nesse meio tempo, vai para a coluna da etapa nova. Contrato assinado, desqualificado e link de
       assinatura movem o card por conta própria, como sempre: aqui a saída vê que ele já não está na coluna e não mexe.
NUNCA  tira card de Contrato Assinado, Desqualificado ou Não assinou; nunca cria card; nunca mexe depois da equipe.

As duas são ações 'mover_card' comuns (o aviso da Helena sobre o nosso próprio movimento já é reconhecido por elas), com
gatilhos próprios. A decisão final é tomada na hora de executar (conferir), porque a fila pode esperar.

Relatórios: a coluna não sobe nem desce o lead no funil. O espelho do card guarda a fase da coluna de onde ele veio
(reconciliar_crm e troca_etapa) e o movimento não conta em "tempo poupado".
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from app import automacoes, ia_controle

log = logging.getLogger("agentesia.analise_manual")

TIPO = "ANALISE_MANUAL"
TITULO = "Análise Manual"
FASE = "analise_manual"                      # só de passagem: no espelho fica a fase da coluna anterior
ENTRA, SAI = "analise_manual", "analise_manual_saida"
GATILHOS = (ENTRA, SAI)
FASES_FINAIS = ("assinado", "desqualificado", "nao_assinou")
TIPOS_FINAIS = ("CONTRATO_ASSINADO", "DESQUALIFICADO")
# Regra nova não mexe no passado: quem já estava em análise antes só entra com o ok do dono (mover_antigos).
DESDE = datetime(2026, 12, 28, 3, 45, tzinfo=timezone.utc)

# Motivo de pausa da LawChat, em SQL (a mesma lista de ia_controle.pausa_da_lawchat).
_MOTIVOS = "(" + " or ".join(
    f"starts_with(l.motivo_estado, '{m}')" if m.endswith(":") else f"l.motivo_estado = '{m}'"
    for m in ia_controle.PAUSAS_DA_LAWCHAT) + ")"
EM_ANALISE = f"(l.estado = 'pausado' and l.motivo_estado is not null and {_MOTIVOS})"
_PAUSA = "a.tipo = 'etiquetar' and a.chave_unica like '%:ia:pausa:%:etiqueta'"


def ligado() -> bool:
    return os.environ.get("AGENTESIA_ANALISE_MANUAL_CRM", "1").strip() != "0"


def _json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, dict):
        return valor
    try:
        lido = json.loads(valor or "{}") if isinstance(valor, str) else {}
    except ValueError:
        return {}
    return lido if isinstance(lido, dict) else {}


def coluna(crm: dict[str, Any] | None) -> str | None:
    """Id da coluna "Análise Manual" da conta, ou None."""
    por_tipo = (crm or {}).get("etapas_por_tipo")
    return (str(por_tipo.get(TIPO) or "") or None) if isinstance(por_tipo, dict) and (crm or {}).get("id_painel") else None


def _move_cards(config_agente: Any, crm: dict[str, Any]) -> bool:
    return bool((automacoes.config_efetiva(_json(config_agente), crm).get("funcoes") or {}).get("crm"))


# ---------------------------------------------------------------------------------------------- pôr na fila
_CANDIDATOS = f"""select l.id, l.id_escritorio, ag.config as config_agente, i.config as crm
                    from agentesia_leads l
                    join agentesia_agentes ag on ag.id = l.id_agente and ag.situacao = 'ativo'
                    join agentesia_escritorios es on es.id = l.id_escritorio and es.situacao = 'ativo'
                    join agentesia_integracoes i on i.id_escritorio = l.id_escritorio and i.tipo = 'crm'
                    join agentesia_crm_cards cc on cc.id_lead = l.id and cc.id_painel_helena = i.config->>'id_painel'
                   where {EM_ANALISE} and coalesce(i.config->'etapas_por_tipo'->>'{TIPO}', '') <> ''"""


async def _enfileirar(conexao: Any, lead: Any, gatilho: str, chave: str, extra: dict[str, Any] | None = None) -> bool:
    crm = _json(lead["crm"])
    dados = {"id_painel": crm.get("id_painel"), "id_etapa_helena": coluna(crm), "gatilho": gatilho, **(extra or {})}
    return bool(await conexao.fetchval(
        """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
           values ($1, $2, 'mover_card', $3, $4::jsonb) on conflict (chave_unica) do nothing returning id""",
        lead["id_escritorio"], lead["id"], chave, json.dumps(dados, ensure_ascii=False)))


async def por(conexao: Any, id_lead: str | None = None) -> int:
    """Leads em análise cuja pausa ainda não levou o card para a coluna. id_lead: só ele (o turno que acabou de pausar)."""
    if not ligado():
        return 0
    linhas = await conexao.fetch(
        f"""select c.*, p.id as id_pausa from ({_CANDIDATOS} and ($1::uuid is null or l.id = $1::uuid)) c
              cross join lateral (select a.id, a.criado_em from agentesia_acoes a
                                   where a.id_lead = c.id and {_PAUSA} order by a.criado_em desc limit 1) p
             where p.criado_em >= $2
               and not exists (select 1 from agentesia_acoes x
                                where x.chave_unica = c.id::text || ':analise_manual:entra:' || p.id::text)
             limit 200""", id_lead, DESDE)
    postos = 0
    for lead in linhas:
        if _move_cards(lead["config_agente"], _json(lead["crm"])):
            postos += await _enfileirar(conexao, lead, ENTRA, f"{lead['id']}:analise_manual:entra:{lead['id_pausa']}")
    return postos


async def tirar(conexao: Any, id_lead: str | None = None) -> int:
    """Leads que entraram na coluna por nós e já não estão pausados: a saída (uma por entrada)."""
    linhas = await conexao.fetch(
        f"""select l.id, l.id_escritorio, i.config as crm, u.id as id_entrada
              from (select distinct on (a.id_lead) a.id_lead, a.id, a.dados->>'gatilho' as gatilho
                      from agentesia_acoes a
                     where a.tipo = 'mover_card' and a.dados->>'gatilho' in ('{ENTRA}', '{SAI}')
                       and ($1::uuid is null or a.id_lead = $1::uuid)
                     order by a.id_lead, a.criado_em desc) u
              join agentesia_leads l on l.id = u.id_lead
              join agentesia_integracoes i on i.id_escritorio = l.id_escritorio and i.tipo = 'crm'
             where u.gatilho = '{ENTRA}' and l.estado <> 'pausado'
               and coalesce(i.config->'etapas_por_tipo'->>'{TIPO}', '') <> ''""", id_lead)
    tirados = 0
    for lead in linhas:
        tirados += await _enfileirar(conexao, lead, SAI, f"{lead['id']}:analise_manual:sai:{lead['id_entrada']}",
                                     {"entrada": str(lead["id_entrada"])})
    return tirados


async def tirar_ao_religar(conexao: Any, id_lead: Any) -> None:
    """Dentro da transação que religa a IA: falha aqui nunca impede a IA de voltar (a conferência de 5 min repete)."""
    try:
        async with conexao.transaction():
            await tirar(conexao, str(id_lead))
    except Exception:
        log.exception("falha ao tirar o card de Análise Manual do lead %s", id_lead)


async def conciliar(pool: Any) -> int:
    """A cada 5 min: põe quem ficou de fora e tira quem já saiu da análise. As chaves impedem repetição entre servidores."""
    return await por(pool) + await tirar(pool)


async def mover_antigos(pool: Any, id_escritorio: str, limite: int = 20) -> dict[str, int]:
    """Quem já estava em análise antes da etapa existir: em lotes pequenos, só quando o dono manda."""
    limite = max(1, min(int(limite), 50))
    linhas = await pool.fetch(
        f"""select c.* from ({_CANDIDATOS} and l.id_escritorio = $1::uuid) c
             where not exists (select 1 from agentesia_acoes x where x.id_lead = c.id and x.tipo = 'mover_card'
                                  and x.dados->>'gatilho' = '{ENTRA}')
             order by c.id""", id_escritorio)
    validos = [r for r in linhas if _move_cards(r["config_agente"], _json(r["crm"]))]
    movidos = 0
    for lead in validos[:limite]:
        movidos += await _enfileirar(pool, lead, ENTRA, f"{lead['id']}:analise_manual:entra:antigo")
    return {"na_fila": movidos, "faltam": max(0, len(validos) - movidos)}


# ---------------------------------------------------------------------------------------------- na hora de executar
async def conferir(pool: Any, id_escritorio: str, id_lead: Any, dados: dict[str, Any]) -> dict[str, Any]:
    """{"ignorar": motivo} ou {"id_etapa_helena": coluna, "de": coluna de onde sai, "etapa": etapa do lead}."""
    linha = await pool.fetchrow(
        f"""select {EM_ANALISE} as em_analise, l.estado, et.codigo as etapa, ag.config as config_agente, i.config as crm,
                   cc.id_etapa_helena, cc.id_painel_helena,
                   (select x.fase from agentesia_crm_espelho x where x.id_escritorio = l.id_escritorio
                       and x.id_card_helena = cc.id_card_helena) as fase,
                   (select a.criado_em from agentesia_acoes a where a.id = $3::uuid) as pedida_em
              from agentesia_leads l
              left join agentesia_agente_etapas et on et.id = l.id_etapa
              left join agentesia_agentes ag on ag.id = l.id_agente
              left join agentesia_integracoes i on i.id_escritorio = l.id_escritorio and i.tipo = 'crm'
              left join agentesia_crm_cards cc on cc.id_lead = l.id
             where l.id = $2::uuid and l.id_escritorio = $1::uuid""",
        id_escritorio, str(id_lead), str(dados["_id_acao"]) if dados.get("_id_acao") else None)
    crm = _json(linha["crm"]) if linha else {}
    destino, atual = coluna(crm), linha["id_etapa_helena"] if linha else None
    if not linha or not destino:
        return {"ignorar": "a conta não tem mais a etapa Análise Manual"}
    if not atual or linha["id_painel_helena"] != crm.get("id_painel"):
        return {"ignorar": "o lead não tem card no painel da IA"}

    async def equipe_moveu(desde: Any, para: str | None = None) -> bool:
        return bool(await pool.fetchval(
            """select exists(select 1 from agentesia_eventos where id_lead = $1::uuid and tipo = 'card_movido_pela_equipe'
                              and criado_em > $2 and ($3::text is null or detalhe->>'coluna' = $3))""",
            str(id_lead), desde, para))

    if dados.get("gatilho") == ENTRA:
        if not linha["em_analise"]:
            return {"ignorar": "o lead já saiu da análise manual"}
        if atual == destino:
            return {"ignorar": "o card já está em Análise Manual"}
        finais = {str((crm.get("etapas_por_tipo") or {}).get(t) or "") for t in TIPOS_FINAIS}
        if atual in finais or linha["fase"] in FASES_FINAIS:
            return {"ignorar": "o card já está numa etapa final (assinado, desqualificado ou não assinou)"}
        if linha["pedida_em"] and await equipe_moveu(linha["pedida_em"]):
            return {"ignorar": "a equipe moveu o card depois da pausa"}
        return {"id_etapa_helena": destino, "de": atual, "etapa": linha["etapa"]}

    if linha["estado"] == "pausado":
        return {"ignorar": "o lead voltou a ficar com a equipe"}
    if atual != destino:
        return {"ignorar": "o card já não está em Análise Manual"}
    entrada = await pool.fetchrow("select situacao, resultado, criado_em from agentesia_acoes where id = $1::uuid",
                                  dados.get("entrada"))
    antes = _json(entrada["resultado"]) if entrada else {}
    if not antes.get("de") or await equipe_moveu(entrada["criado_em"], destino):
        return {"ignorar": "foi a equipe que pôs o card em Análise Manual"}
    volta = antes["de"]
    if linha["etapa"] and linha["etapa"] != antes.get("etapa"):
        regras = automacoes.config_efetiva(_json(linha["config_agente"]), crm).get("automacoes") or {}
        volta = (regras.get(f"etapa:{linha['etapa']}") or {}).get("coluna_crm") or volta
    return {"id_etapa_helena": str(volta), "de": atual, "etapa": linha["etapa"]}


# ---------------------------------------------------------------------------------------------- observar
async def situacao(pool: Any, id_escritorio: str | None = None) -> list[dict[str, Any]]:
    """Por conta: quantos em análise, quantos na coluna, quem está fora dela e por quê, quem está nela sem dever e há
    quanto tempo esperam uma fala da equipe. Só números e ids: nenhum nome nem telefone."""
    linhas = await pool.fetch(
        f"""select es.id::text as id_escritorio, es.nome as escritorio, l.id::text as id_lead, {EM_ANALISE} as em_analise,
                   nullif(i.config->'etapas_por_tipo'->>'{TIPO}', '') as coluna, cc.id_etapa_helena as atual,
                   x.fase, p.criado_em as pausado_em, en.id is not null as entrou, en.situacao as situacao_entrada,
                   exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'humano'
                             and m.enviada_em > p.criado_em) as equipe_falou,
                   exists (select 1 from agentesia_eventos ev where ev.id_lead = l.id and ev.tipo = 'card_movido_pela_equipe'
                             and ev.criado_em > coalesce(en.criado_em, p.criado_em)) as equipe_moveu
              from agentesia_leads l
              join agentesia_escritorios es on es.id = l.id_escritorio and es.situacao = 'ativo'
              join agentesia_agentes ag on ag.id = l.id_agente and ag.situacao = 'ativo'
              left join agentesia_integracoes i on i.id_escritorio = l.id_escritorio and i.tipo = 'crm'
              left join agentesia_crm_cards cc on cc.id_lead = l.id
              left join agentesia_crm_espelho x on x.id_escritorio = l.id_escritorio and x.id_card_helena = cc.id_card_helena
              left join lateral (select a.criado_em from agentesia_acoes a where a.id_lead = l.id and {_PAUSA}
                                  order by a.criado_em desc limit 1) p on true
              left join lateral (select a.id, a.criado_em, a.situacao from agentesia_acoes a where a.id_lead = l.id
                                  and a.tipo = 'mover_card' and a.dados->>'gatilho' = '{ENTRA}'
                                  order by a.criado_em desc limit 1) en on true
             where ($1::uuid is null or l.id_escritorio = $1::uuid)
               and ({EM_ANALISE} or (l.estado <> 'pausado'
                                     and cc.id_etapa_helena = nullif(i.config->'etapas_por_tipo'->>'{TIPO}', '')))
             order by es.nome""", id_escritorio)
    agora = datetime.now(timezone.utc)
    contas: dict[str, dict[str, Any]] = {}
    for r in linhas:
        c = contas.setdefault(r["id_escritorio"], {
            "id_escritorio": r["id_escritorio"], "escritorio": r["escritorio"], "tem_etapa": bool(r["coluna"]),
            "em_analise": 0, "na_etapa": 0, "fora_da_etapa": {}, "na_etapa_sem_estar_em_analise": 0,
            "sem_fala_da_equipe": 0, "sem_fala_ha_mais_de_24h": 0, "maior_espera_h": 0})
        if not r["em_analise"]:
            c["na_etapa_sem_estar_em_analise"] += 1
            continue
        c["em_analise"] += 1
        if r["coluna"] and r["atual"] == r["coluna"]:
            c["na_etapa"] += 1
        else:
            motivo = ("conta_sem_etapa" if not r["coluna"] else "sem_card" if not r["atual"]
                      else "etapa_final" if r["fase"] in FASES_FINAIS
                      else "equipe_moveu" if r["equipe_moveu"]
                      else "antigo_sem_mover" if not r["entrou"] and (not r["pausado_em"] or r["pausado_em"] < DESDE)
                      else "na_fila" if not r["entrou"] or r["situacao_entrada"] in ("pendente", "executando")
                      else "movimento_falhou" if r["situacao_entrada"] == "falhou" else "saiu_da_etapa")
            c["fora_da_etapa"][motivo] = c["fora_da_etapa"].get(motivo, 0) + 1
        if r["pausado_em"] and not r["equipe_falou"]:
            horas = int((agora - r["pausado_em"]).total_seconds() // 3600)
            c["sem_fala_da_equipe"] += 1
            c["sem_fala_ha_mais_de_24h"] += horas >= 24
            c["maior_espera_h"] = max(c["maior_espera_h"], horas)
    return list(contas.values())


async def _avisar(pool: Any, id_escritorio: str, tipo: str, descricao: str, dias: float, detalhe: dict[str, Any]) -> int:
    """Aviso para a LawChat, no máximo 1 por conta a cada `dias`."""
    return int(bool(await pool.fetchval(
        """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
           select $1::uuid, $2, 'aviso', 'lawchat', $3, $4::jsonb
            where not exists (select 1 from agentesia_eventos where id_escritorio = $1::uuid and tipo = $2
                                and criado_em > now() - make_interval(hours => $5)) returning id""",
        id_escritorio, tipo, descricao, json.dumps(detalhe, ensure_ascii=False), int(dias * 24))))


async def ligar_etapa(pool: Any, id_escritorio: str, helena: Any) -> str | None:
    """Acha no painel da conta a coluna com o nome "Análise Manual" e guarda o id dela (integração crm e dados_helena). Só
    acrescenta: as outras etapas ligadas ficam como estão. Devolve o id, ou None se o painel não tem a coluna."""
    from app.gestao import sincronizar_conta
    crm = _json(await pool.fetchval(
        "select config from agentesia_integracoes where id_escritorio = $1::uuid and tipo = 'crm'", id_escritorio))
    painel = next((p for p in await helena.paineis() if str(p.get("id")) == str(crm.get("id_painel"))), None)
    if not painel:
        return None
    por_tipo = _json(crm.get("etapas_por_tipo"))
    id_coluna = sincronizar_conta.mapear_etapas(painel).get(TIPO)
    if not id_coluna or id_coluna in [v for t, v in por_tipo.items() if t != TIPO]:
        return None
    # Um comando só, na config que estiver lá: outra gravação ao mesmo tempo não é desfeita.
    gravou = await pool.fetchval(
        """update agentesia_integracoes set config = jsonb_set(config, '{etapas_por_tipo}',
                    coalesce(config->'etapas_por_tipo', '{}'::jsonb) || jsonb_build_object($3::text, $4::text))
            where id_escritorio = $1::uuid and tipo = 'crm' and config->>'id_painel' = $2 returning true""",
        id_escritorio, str(crm["id_painel"]), TIPO, str(id_coluna))
    if not gravou:
        return None
    await sincronizar_conta.salvar_dados_helena(pool, id_escritorio, ids={"etapas_por_tipo": {**por_tipo, TIPO: str(id_coluna)}})
    return str(id_coluna)


async def contas_sem_etapa(pool: Any, helena_por_token: Any = None) -> int:
    """Conta com a IA em produção movendo card e sem a etapa ligada: procura a coluna no painel e liga sozinha. Não achou:
    a conta segue só com a etiqueta, e a LawChat fica sabendo (1 aviso por semana)."""
    from app.banco.postgres import token_helena
    from app.canal.helena_conta import HelenaConta
    if not ligado():
        return 0
    contas = await pool.fetch(
        f"""select es.id::text as id, i.config as crm, array_agg(ag.config) as configs
              from agentesia_escritorios es
              join agentesia_agentes ag on ag.id_escritorio = es.id and ag.situacao = 'ativo' and ag.modo = 'producao'
              join agentesia_integracoes i on i.id_escritorio = es.id and i.tipo = 'crm'
             where es.situacao = 'ativo' and not es.ia_desligada and coalesce(i.config->>'id_painel', '') <> ''
               and coalesce(i.config->'etapas_por_tipo'->>'{TIPO}', '') = ''
             group by es.id, i.config""")
    avisos = 0
    for c in contas:
        if any(_move_cards(cfg, _json(c["crm"])) for cfg in c["configs"]):
            try:
                if token := await token_helena(pool, c["id"]):
                    url = os.environ.get("AGENTESIA_HELENA_URL", "https://api.helena.run")
                    if await ligar_etapa(pool, c["id"], (helena_por_token or HelenaConta)(token, url)):
                        continue
            except Exception as erro:                        # sem resposta da plataforma não dá para dizer que falta
                log.warning("Análise Manual: não leu o painel da conta %s (%s)", c["id"], type(erro).__name__)
                continue
            avisos += await _avisar(
                pool, c["id"], "crm_sem_analise_manual",
                f"O CRM desta conta não tem a etapa \"{TITULO}\" ligada: o lead em análise só ganha a etiqueta. "
                "Crie a etapa no painel e confira o onboarding da conta.", 7, {})
    return avisos


async def leads_esperando(pool: Any) -> int:
    """Uma vez por dia, por conta: leads em análise há mais de 24 h sem nenhuma fala da equipe."""
    avisos = 0
    for c in await situacao(pool):
        if n := c["sem_fala_ha_mais_de_24h"]:
            avisos += await _avisar(
                pool, c["id_escritorio"], "analise_manual_esperando",
                f"{n} lead(s) em análise manual há mais de 24 h sem resposta da equipe (o mais antigo há "
                f"{c['maior_espera_h']} h).", 1, {k: v for k, v in c.items() if k != "escritorio"})
    return avisos
