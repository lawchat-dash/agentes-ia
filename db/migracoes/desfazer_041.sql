-- Desfaz a 041: apaga os celulares inscritos, as escolhas e o registro do que saiu. As notificações param de sair.
begin;
drop table if exists public.agentesia_push_enviados;
drop table if exists public.agentesia_push_preferencias;
drop table if exists public.agentesia_push_inscricoes;
commit;
