-- Desfaz a 024 (relatório diário no grupo do cliente). Apaga a configuração da Z-API, os vínculos e o histórico.
begin;
drop table if exists public.agentesia_relatorio_envios;
drop table if exists public.agentesia_relatorio_grupos;
drop table if exists public.agentesia_zapi;
commit;
