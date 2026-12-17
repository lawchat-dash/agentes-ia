-- Desfaz a 032 (Inlead com número oficial e número escolhido no link).
begin;
update public.agentesia_inlead_recebidos set situacao = 'erro' where situacao in ('modelo_enviado', 'sem_modelo');
alter table public.agentesia_inlead_recebidos drop constraint if exists agentesia_inlead_recebidos_situacao_check;
alter table public.agentesia_inlead_recebidos add constraint agentesia_inlead_recebidos_situacao_check
  check (situacao in ('recebido', 'iniciado', 'ja_era_lead', 'sem_telefone', 'sem_agente', 'sem_numero',
                      'numero_oficial', 'agente_pausado', 'fora_do_teste', 'ignorado', 'erro'));
drop index if exists public.agentesia_inlead_recebidos_lead;
alter table public.agentesia_inlead_recebidos drop column if exists texto_ia;
alter table public.agentesia_inlead_links drop column if exists modelo, drop column if exists id_canal;
commit;
