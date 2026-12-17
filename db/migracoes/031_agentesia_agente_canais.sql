-- =============================================================================
-- 031_agentesia_agente_canais.sql
-- Um agente para vários números (dono, 17/12, Sousa & Costa: 5 números oficiais, um agente só).
--
--   agentesia_agente_canais: números EXTRAS do agente. agentesia_agentes.id_canal continua o número principal.
--   Cada número tem no máximo um agente: o id_canal é a chave e o gatilho recusa o número que já é o principal de
--   outro agente (e o principal novo que já é extra de outro).
--   agentesia_v_agente_canais: principal + extras, numa visão só (quem procura "o agente deste número" usa ela).
--
-- O lead continua no número dele (agentesia_leads.id_canal): a resposta e o follow-up saem pelo número em que o
-- lead escreveu. Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Para desfazer: desfazer_031.sql.
-- =============================================================================
begin;

create table if not exists public.agentesia_agente_canais (
  id_canal      uuid primary key references public.agentesia_canais(id) on delete cascade,
  id_agente     uuid not null references public.agentesia_agentes(id) on delete cascade,
  id_escritorio uuid not null references public.agentesia_escritorios(id) on delete cascade,
  criado_em     timestamptz not null default now()
);
create index if not exists agentesia_agente_canais_agente on public.agentesia_agente_canais (id_agente);
alter table public.agentesia_agente_canais enable row level security;

create or replace view public.agentesia_v_agente_canais as
  select a.id as id_agente, a.id_canal, true as principal from public.agentesia_agentes a where a.id_canal is not null
  union all
  select x.id_agente, x.id_canal, false as principal from public.agentesia_agente_canais x;

create or replace function public.agentesia_agente_canais_unico() returns trigger language plpgsql as $$
begin
  if tg_table_name = 'agentesia_agente_canais' then
    if exists (select 1 from public.agentesia_agentes a where a.id_canal = new.id_canal and a.id <> new.id_agente) then
      raise exception 'numero_em_uso: este número já é o número principal de outro agente';
    end if;
    if exists (select 1 from public.agentesia_agentes a where a.id_canal = new.id_canal and a.id = new.id_agente) then
      raise exception 'numero_em_uso: este número já é o principal deste agente';
    end if;
  elsif new.id_canal is not null and (tg_op = 'INSERT' or new.id_canal is distinct from old.id_canal) then
    -- O principal novo era extra deste agente: deixa de ser extra. De outro agente: recusa.
    if exists (select 1 from public.agentesia_agente_canais x where x.id_canal = new.id_canal and x.id_agente <> new.id) then
      raise exception 'numero_em_uso: este número já atende outro agente';
    end if;
    delete from public.agentesia_agente_canais x where x.id_canal = new.id_canal and x.id_agente = new.id;
  end if;
  return new;
end $$;

drop trigger if exists agentesia_agente_canais_unico on public.agentesia_agente_canais;
create trigger agentesia_agente_canais_unico before insert or update on public.agentesia_agente_canais
  for each row execute function public.agentesia_agente_canais_unico();
drop trigger if exists agentesia_agentes_canal_unico on public.agentesia_agentes;
create trigger agentesia_agentes_canal_unico before insert or update of id_canal on public.agentesia_agentes
  for each row execute function public.agentesia_agente_canais_unico();

commit;
