-- Desfaz a 029 (Mensagem Agendada). Apaga a fila, as sequências, as execuções e os modelos próprios.
-- Os arquivos de mídia no storage (pasta agendador/) ficam: apague pelo painel do Supabase se quiser.
begin;
drop table if exists public.agentesia_agendador_itens;
drop table if exists public.agentesia_agendador_execucoes;
drop table if exists public.agentesia_agendador_sequencias;
drop table if exists public.agentesia_agendador_modelos;
commit;
