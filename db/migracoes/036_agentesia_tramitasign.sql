-- =============================================================================
-- 036_agentesia_tramitasign.sql
-- TramitaSign (Tramitação Inteligente) como segundo assinador, ao lado da ZapSign (dono, 22/12). O escritório usa um ou
-- outro (config.ativo na linha 'tramitasign' de agentesia_integracoes); o contrato guarda em qual foi gerado.
--
-- Só alarga duas listas de valores aceitos (nenhum dado muda). Pode rodar mais de uma vez e com o servidor no ar.
-- Para desfazer: desfazer_036.sql.
-- =============================================================================

alter table public.agentesia_integracoes drop constraint if exists agentesia_integracoes_tipo_check;
alter table public.agentesia_integracoes add constraint agentesia_integracoes_tipo_check
  check (tipo in ('helena', 'crm', 'zapsign', 'tramitasign', 'openai', 'anthropic'));

alter table public.agentesia_contratos drop constraint if exists agentesia_contratos_provedor_check;
alter table public.agentesia_contratos add constraint agentesia_contratos_provedor_check
  check (provedor in ('zapsign', 'tramitasign'));
