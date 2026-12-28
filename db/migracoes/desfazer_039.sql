-- Desfaz a 039: apaga os relatórios de atendimento guardados (os arquivos já baixados não mudam).
begin;
drop table if exists public.agentesia_relatorios_atendimento;
commit;
