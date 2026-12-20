-- Desfaz a 034 (retrato da base do Placar). Nada se perde: o Placar relê tudo ao subir.
begin;
drop table if exists public.agentesia_placar_retrato;
commit;
