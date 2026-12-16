-- Desfaz a 028 (resumo de conversas). Apaga o histórico de resumos e os pedidos salvos (o custo em
-- agentesia_chamadas_ia fica).
begin;
drop table if exists public.agentesia_resumo_prompts;
drop table if exists public.agentesia_resumos;
commit;
