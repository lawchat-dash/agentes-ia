"""Carga em bloco da migração n8n -> sistema novo (11/12, depois da queda do banco).

Uma conexão por vez, poucos comandos grandes:
  1. `subir`   : cria agentesia_mig_carga (tabela de passagem) e sobe o arquivo .jsonl em lotes de LOTE leads.
  2. `aplicar` : para cada lote, UM script SQL (uma transação) cria contatos, leads, histórico de etapas, cards,
                 o turno fechado e as mensagens. Entre um lote e outro confere a saúde do sistema; se ficar lento, para.
  3. `limpar`  : apaga a tabela de passagem.
Executor: API do Supabase (SUPABASE_ACCESS_TOKEN, produção) ou asyncpg (CARGA_PG_URL, banco local de teste).
Seguro rodar de novo: lead já importado é pulado; mensagem tem on conflict pelo id_externo.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
import time
import urllib.request

LOTE = 100
PROJETO = "berkrzciqjrrlhdvtyin"
SAUDE = "https://agentesia.lawchat.com.br/saude"
LIMITE_CONEXOES = 0.75  # para se o banco passar de 75% das conexões abertas (paradas no pool contam aqui)
LIMITE_ATIVAS = 0.2     # ou de 20% trabalhando de verdade (14/12, André: 55/90 abertas, só 2 ativas: o pool
                        # do PostgREST segura conexões paradas e a regra antiga de 50% travava a carga à toa)
LIMITE_ESPERANDO = 3    # ou se houver consultas presas esperando trava


class Executor:
    def __init__(self) -> None:
        self.url = os.environ.get("CARGA_PG_URL")
        self.con = None

    async def abrir(self):
        if self.url:
            import asyncpg
            self.con = await asyncpg.connect(self.url, statement_cache_size=0)
        return self

    async def rodar(self, sql: str) -> list[dict]:
        if self.con:
            if sql.strip().lower().startswith("select") and ";" not in sql.strip().rstrip(";"):
                return [dict(r) for r in await self.con.fetch(sql)]
            await self.con.execute(sql)
            return []
        return await asyncio.to_thread(self._api, sql)

    def _api(self, sql: str) -> list[dict]:
        corpo = json.dumps({"query": sql, "read_only": False}).encode()
        for tentativa in range(3):
            pedido = urllib.request.Request(
                f"https://api.supabase.com/v1/projects/{PROJETO}/database/query", data=corpo, method="POST",
                headers={"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"],
                         "Content-Type": "application/json", "User-Agent": "carga-bloco"})
            try:
                with urllib.request.urlopen(pedido, timeout=600) as r:
                    return json.load(r)
            except urllib.error.HTTPError as erro:
                texto = erro.read().decode()[:800]
                if erro.code >= 500 and tentativa < 2:
                    time.sleep(10)
                    continue
                raise SystemExit(f"Erro do banco ({erro.code}): {texto}")
        return []


def saude() -> tuple[bool, str]:
    if os.environ.get("CARGA_PG_URL"):
        return True, "local"
    inicio = time.monotonic()
    try:
        with urllib.request.urlopen(SAUDE, timeout=6) as r:
            gasto = time.monotonic() - inicio
            return r.status == 200 and gasto <= 2.0, f"HTTP {r.status} em {gasto:.1f} s"
    except Exception as erro:  # noqa: BLE001
        return False, f"falhou ({erro})"


def lit(texto: str | None) -> str:
    return "null" if texto is None else "'" + str(texto).replace("'", "''") + "'"


TABELA = """create table if not exists agentesia_mig_carga (
  lote int not null, tel text not null, dados jsonb not null, aplicado_em timestamptz,
  primary key (lote, tel))"""


def sql_do_lote(lote: int, e: str, canal: str, agente: str, etapas: dict[str, str], painel: str | None = None,
                completar: bool = False) -> str:
    """Um script, uma transação. As tabelas temporárias somem no commit."""
    mapa = lit(json.dumps(etapas))
    E = f"'{e}'::uuid"
    return f"""
begin;
create temp table mig on commit drop as
  select c.tel, c.dados, null::uuid as id_contato, null::uuid as id_lead, false as novo, false as pular
    from agentesia_mig_carga c where c.lote = {lote} and c.aplicado_em is null;

-- 1. contato (por telefone ou pela chave DDD + 8 dígitos)
insert into agentesia_contatos (id_escritorio, telefone_normalizado, nome)
select {E}, m.tel, nullif(m.dados->>'nome', '') from mig m
 where not exists (select 1 from agentesia_contatos x where x.id_escritorio = {E}
                    and (x.telefone_normalizado = m.tel or (m.dados->>'chave' is not null and x.telefone_chave = m.dados->>'chave')));
update mig m set id_contato = (select x.id from agentesia_contatos x where x.id_escritorio = {E}
                    and (x.telefone_normalizado = m.tel or (m.dados->>'chave' is not null and x.telefone_chave = m.dados->>'chave'))
                    order by (x.telefone_normalizado = m.tel) desc limit 1);
-- dois telefones do mesmo contato no lote (com e sem o nono dígito): fica só o primeiro
update mig m set pular = true where m.ctid not in (select min(ctid) from mig group by id_contato);

-- 2. lead que já existe no número da IA: já importado -> pula; a IA nova já falou -> pula; senão adota
update mig m set id_lead = l.id,
       pular = m.pular or ({'false' if completar else 'true'} and (coalesce(l.origem->>'importado_de', '') <> ''
                or exists (select 1 from agentesia_mensagens x where x.id_lead = l.id and x.autor = 'ia')))
  from agentesia_leads l
 where l.id_canal = '{canal}'::uuid and l.id_contato = m.id_contato and l.motivo_estado is distinct from 'produto_trocado';
update agentesia_leads l set origem = coalesce(l.origem, '{{}}'::jsonb) || (m.dados->'origem'),
       id_etapa = coalesce(({mapa}::jsonb ->> (m.dados->>'codigo'))::uuid, l.id_etapa),
       estado = m.dados->>'estado', motivo_estado = m.dados->>'motivo'
  from mig m where m.id_lead = l.id and not m.pular and {'false' if completar else 'true'};
-- (completar, 17/12: o lead que já está no banco só ganha as mensagens que faltam; etapa e estado ficam como estão)

-- 3. lead novo
with novos as (
  insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, estado, motivo_estado,
                               id_sessao_helena, origem, ultima_mensagem_lead_em, ultima_resposta_ia_em, criado_em)
  select {E}, m.id_contato, '{canal}'::uuid, '{agente}'::uuid, ({mapa}::jsonb ->> (m.dados->>'codigo'))::uuid,
         m.dados->>'estado', m.dados->>'motivo', m.dados->>'id_sessao', m.dados->'origem',
         (m.dados->>'ultima_lead')::timestamptz, (m.dados->>'ultima_ia')::timestamptz,
         coalesce((m.dados->>'criado_em')::timestamptz, now())
    from mig m where m.id_lead is null and not m.pular
  returning id, id_contato)
update mig m set id_lead = n.id, novo = true from novos n where n.id_contato = m.id_contato and not m.pular;

-- 4. histórico de etapas (só do lead novo)
insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem, criado_em)
select {E}, m.id_lead, null, x->>0, 'importacao_n8n', (x->>1)::timestamptz
  from mig m cross join lateral jsonb_array_elements(m.dados->'etapas') x where m.novo;

-- 5. card do CRM
insert into agentesia_crm_cards (id_escritorio, id_lead, id_card_helena, id_painel_helena, situacao, sincronizado_em)
select {E}, m.id_lead, m.dados->>'card', {lit(painel) if painel else 'null'}, 'ok', now()
  from mig m where not m.pular and m.dados->>'card' is not null and {'true' if painel else 'false'}
on conflict do nothing;
-- 5b. o card já espelhado pela varredura do CRM (Dashboard, Placar) passa a apontar para o lead. A varredura só regrava
--     card que mudou: sem isto o espelho feito antes da carga ficava sem lead (Karina, 12/12: 350 de 363 cards).
update agentesia_crm_espelho x set id_lead = m.id_lead
  from mig m where x.id_escritorio = {E} and x.id_card_helena = m.dados->>'card' and x.id_lead is null and not m.pular;

-- 6. turno fechado que segura as mensagens importadas (sem ele o motor responderia a elas)
create temp table mig_turno on commit drop as
  select m.id_lead, coalesce(nullif(l.origem->'importacao'->>'id_turno', '')::uuid, gen_random_uuid()) as id_turno,
         (l.origem->'importacao'->>'id_turno') is null as criar, m.dados->>'codigo' as codigo,
         coalesce((m.dados->>'fim')::timestamptz, now()) as fim
    from mig m join agentesia_leads l on l.id = m.id_lead
   where not m.pular and jsonb_array_length(m.dados->'msgs') > 0;
insert into agentesia_turnos (id, id_escritorio, id_lead, modo, etapa_antes, etapa_depois, contexto, resposta,
                              situacao, motivo, iniciado_em, concluido_em)
select t.id_turno, {E}, t.id_lead, 'producao', t.codigo, t.codigo, '{{}}'::jsonb, '{{}}'::jsonb, 'descartado',
       'importado_n8n', t.fim, t.fim from mig_turno t where t.criar;
update agentesia_leads l set origem = coalesce(l.origem, '{{}}'::jsonb) || jsonb_build_object('importacao',
         coalesce(l.origem->'importacao', '{{}}'::jsonb) || jsonb_build_object('id_turno', t.id_turno::text, 'ficha_pendente', true))
  from mig_turno t where t.id_lead = l.id and t.criar;

-- 7. mensagens
insert into agentesia_mensagens (id_escritorio, id_lead, id_externo, autor, tipo, texto, texto_extraido, url_midia,
                                 enviada_em, situacao_envio, id_turno)
select {E}, m.id_lead, x->>0, x->>1, x->>2, x->>3, x->>4, x->>5, (x->>6)::timestamptz,
       case when x->>1 = 'lead' then 'recebida' else 'enviada' end,
       case when x->>1 = 'lead' then t.id_turno end
  from mig m join mig_turno t on t.id_lead = m.id_lead
  cross join lateral jsonb_array_elements(m.dados->'msgs') x
on conflict (id_escritorio, id_externo) where id_externo is not null do nothing;

update agentesia_mig_carga c set aplicado_em = now() from mig m where c.lote = {lote} and c.tel = m.tel;
commit;
"""


async def contexto(ex: Executor, e: str, numero: str, id_agente: str | None = None) -> tuple[str, str, dict[str, str]]:
    canal = await ex.rodar(f"select id::text as id from agentesia_canais where id_escritorio = '{e}'::uuid "
                           f"and numero_normalizado = '{numero}'")
    if not canal:
        raise SystemExit("Canal da IA não encontrado.")
    if id_agente:   # 17/12: agente de vários números com este número ainda fora dele (o n8n segue atendendo o número)
        ag = await ex.rodar(f"select id::text as id from agentesia_agentes where id = '{id_agente}'::uuid "
                            f"and id_escritorio = '{e}'::uuid")
    else:
        ag = await ex.rodar("select a.id::text as id from agentesia_v_agente_canais v join agentesia_agentes a on a.id = v.id_agente "
                            f"where v.id_canal = '{canal[0]['id']}'::uuid and a.situacao <> 'arquivado'")   # 031: número extra
    if not ag:
        raise SystemExit("Agente não encontrado.")
    et = await ex.rodar(f"select codigo, id::text as id from agentesia_agente_etapas where id_agente = '{ag[0]['id']}'::uuid")
    return canal[0]["id"], ag[0]["id"], {r["codigo"]: r["id"] for r in et}


async def painel_do_crm(ex: "Executor", e: str) -> str | None:
    """Painel do CRM ligado no escritório (integração crm): o card importado fica nele."""
    r = await ex.rodar(f"select config->>'id_painel' as p from agentesia_integracoes where id_escritorio = '{e}'::uuid "
                       "and tipo = 'crm'")
    return (r[0]["p"] if r else None) or None


async def banco_folgado(ex: "Executor") -> tuple[bool, str]:
    """Olha o próprio Postgres: conexões em uso contra o máximo e consultas presas em trava."""
    if os.environ.get("CARGA_PG_URL"):
        return True, "local"
    r = (await ex.rodar(
        "select (select count(*) from pg_stat_activity)::int as usadas, "
        "(select count(*) from pg_stat_activity where state is not null and state <> 'idle')::int as ativas, "
        "current_setting('max_connections')::int as maximo, "
        "(select count(*) from pg_stat_activity where wait_event_type = 'Lock')::int as esperando"))[0]
    fatia = r["usadas"] / r["maximo"]
    texto = f"{r['usadas']}/{r['maximo']} conexões ({r['ativas']} ativas), {r['esperando']} esperando trava"
    return (fatia <= LIMITE_CONEXOES and r["ativas"] / r["maximo"] <= LIMITE_ATIVAS
            and r["esperando"] <= LIMITE_ESPERANDO), texto


async def vigia(ex: "Executor", antes_de: str) -> str:
    ok, como = saude()
    if not ok:
        raise SystemExit(f"Parei antes de {antes_de}: sistema lento ({como}). Rode de novo depois.")
    ok, banco = await banco_folgado(ex)
    if not ok:
        raise SystemExit(f"Parei antes de {antes_de}: banco perto do limite ({banco}). Rode de novo depois.")
    return f"{como}; {banco}"


async def principal() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("acao", choices=["subir", "aplicar", "contar", "limpar"])
    ap.add_argument("--completar", action="store_true",
                    help="aplicar: lead já no banco ganha só as mensagens que faltam (etapa e estado ficam)")
    ap.add_argument("--pausa", type=float, default=2.0, help="segundos entre um lote e outro")
    ap.add_argument("--agente", default=None, help="id do agente (número ainda fora do agente de vários números)")
    ap.add_argument("--arquivo")
    ap.add_argument("--escritorio", default="af041f5c-ea00-48a5-9bf4-048217d35da5")
    ap.add_argument("--numero", default="5518991687227")
    ap.add_argument("--ate-lote", type=int, default=10 ** 6)
    a = ap.parse_args()
    ex = await Executor().abrir()
    if a.acao == "subir":
        linhas = [json.loads(x) for x in open(a.arquivo, encoding="utf-8") if x.strip()]
        await vigia(ex, "subir")
        await ex.rodar(TABELA)
        for i in range(0, len(linhas), LOTE):
            lote = i // LOTE + 1
            await vigia(ex, f"subir o lote {lote}")
            tag = "c" + secrets.token_hex(6)
            corpo = json.dumps(linhas[i:i + LOTE], ensure_ascii=False)
            await ex.rodar(f"insert into agentesia_mig_carga (lote, tel, dados) "
                           f"select {lote}, x->>'tel', x from jsonb_array_elements(${tag}${corpo}${tag}$::jsonb) x "
                           f"on conflict (lote, tel) do nothing")
            print(f"  subiu lote {lote} ({min(i + LOTE, len(linhas))}/{len(linhas)})", flush=True)
    elif a.acao == "aplicar":
        canal, agente, etapas = await contexto(ex, a.escritorio, a.numero, a.agente)
        painel = await painel_do_crm(ex, a.escritorio)
        lotes = [r["lote"] for r in await ex.rodar(
            "select distinct lote from agentesia_mig_carga where aplicado_em is null order by lote")]
        for lote in lotes:
            if lote > a.ate_lote:
                break
            como = await vigia(ex, f"o lote {lote}")
            inicio = time.monotonic()
            await ex.rodar(sql_do_lote(lote, a.escritorio, canal, agente, etapas, painel, completar=a.completar))
            print(f"  lote {lote} aplicado em {time.monotonic() - inicio:.1f} s ({como})", flush=True)
            time.sleep(a.pausa)
    elif a.acao == "contar":
        print(await ex.rodar("select count(*) as linhas, count(aplicado_em) as aplicadas from agentesia_mig_carga"))
    elif a.acao == "limpar":
        await ex.rodar("drop table if exists agentesia_mig_carga")
        print("tabela de passagem apagada")


asyncio.run(principal())
