-- Desfaz a 025 (histórico do analista da conversa). Apaga as perguntas guardadas; o custo fica em agentesia_chamadas_ia.
begin;
drop table if exists public.agentesia_analista_perguntas;
commit;
