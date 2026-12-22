-- Desfaz a 036. Só roda se nenhum escritório usa o TramitaSign (as listas antigas recusariam as linhas dele).
alter table public.agentesia_integracoes drop constraint if exists agentesia_integracoes_tipo_check;
alter table public.agentesia_integracoes add constraint agentesia_integracoes_tipo_check
  check (tipo in ('helena', 'crm', 'zapsign', 'openai', 'anthropic'));
alter table public.agentesia_contratos drop constraint if exists agentesia_contratos_provedor_check;
alter table public.agentesia_contratos add constraint agentesia_contratos_provedor_check
  check (provedor in ('zapsign'));
