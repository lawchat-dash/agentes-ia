-- =============================================================================
-- 037 · Evolution API no lugar da Z-API (dono, 22/12)
--
-- O número da LawChat (relatório diário, grupos de alerta, avisos ao dono) pode sair pela Evolution API, num servidor
-- nosso. A escolha fica em agentesia_zapi.provedor; a chave (apikey) vai para o Vault, como o token da Z-API.
-- Só acrescenta colunas. Pode rodar mais de uma vez e com o servidor no ar. Para desfazer: desfazer_037.sql.
-- =============================================================================
begin;

alter table public.agentesia_zapi
  add column if not exists provedor              text not null default 'zapi',
  add column if not exists evolution_url         text,
  add column if not exists evolution_instancia   text,
  add column if not exists id_segredo_evolution  uuid,
  add column if not exists final_evolution       text,
  add column if not exists evolution_situacao    text not null default 'pendente',
  add column if not exists evolution_erro        text,
  add column if not exists evolution_testado_em  timestamptz;

do $$ begin
  alter table public.agentesia_zapi add constraint agentesia_zapi_provedor_ck check (provedor in ('zapi', 'evolution'));
exception when duplicate_object then null; end $$;

commit;
