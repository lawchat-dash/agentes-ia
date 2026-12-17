-- =============================================================================
-- 032_agentesia_inlead_oficial.sql
-- Inlead com número oficial e agente com vários números (dono, 17/12, Sousa & Costa).
--
--   agentesia_inlead_links.id_canal: o número do agente por onde o lead do link é atendido (o agente pode ter vários,
--     migração 031). Vazio = o número principal do agente.
--   agentesia_inlead_links.modelo: no número oficial (API da Meta) a conversa só começa com mensagem aprovada:
--     {"id", "nome", "texto", "parametros": [...]}, escolhida no painel entre as aprovadas do número.
--   agentesia_inlead_recebidos.texto_ia: as respostas do quiz no formato que a IA lê. No número oficial ficam
--     guardadas até o lead responder à mensagem aprovada (só então entram na memória, antes da resposta dele).
--   Situações novas: modelo_enviado (mensagem aprovada enviada, esperando o lead) e sem_modelo.
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Para desfazer: desfazer_032.sql.
-- =============================================================================
begin;

alter table public.agentesia_inlead_links
  add column if not exists id_canal uuid references public.agentesia_canais(id) on delete set null,
  add column if not exists modelo   jsonb;

alter table public.agentesia_inlead_recebidos add column if not exists texto_ia text;
create index if not exists agentesia_inlead_recebidos_lead on public.agentesia_inlead_recebidos (id_lead);

alter table public.agentesia_inlead_recebidos drop constraint if exists agentesia_inlead_recebidos_situacao_check;
alter table public.agentesia_inlead_recebidos add constraint agentesia_inlead_recebidos_situacao_check
  check (situacao in ('recebido', 'iniciado', 'ja_era_lead', 'sem_telefone', 'sem_agente', 'sem_numero',
                      'numero_oficial', 'agente_pausado', 'fora_do_teste', 'ignorado', 'erro',
                      'modelo_enviado', 'sem_modelo'));

commit;
