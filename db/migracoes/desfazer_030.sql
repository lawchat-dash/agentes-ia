-- Desfaz a 030 (pausar/continuar sequência). Pausadas viram canceladas (o que faltava enviar é cancelado).
begin;
update public.agentesia_agendador_itens set situacao = 'cancelada', cancelada_em = now(), motivo = 'pausa desfeita'
 where situacao = 'pausado';
update public.agentesia_agendador_execucoes set situacao = case when respondeu_em is not null then 'respondeu' else 'cancelada' end,
       terminada_em = coalesce(terminada_em, now())
 where situacao = 'pausada';
drop index if exists public.agentesia_agendador_execucoes_pausadas;
alter table public.agentesia_agendador_itens drop constraint if exists agentesia_agendador_itens_situacao_check;
alter table public.agentesia_agendador_itens add constraint agentesia_agendador_itens_situacao_check
  check (situacao in ('pendente', 'enviando', 'aguardando', 'conferir', 'enviada', 'entregue', 'lida', 'falhou', 'cancelada'));
alter table public.agentesia_agendador_execucoes drop constraint if exists agentesia_agendador_execucoes_situacao_check;
alter table public.agentesia_agendador_execucoes add constraint agentesia_agendador_execucoes_situacao_check
  check (situacao in ('ativa', 'concluida', 'cancelada', 'respondeu', 'com_falha'));
alter table public.agentesia_agendador_execucoes drop column if exists pausada_em;
alter table public.agentesia_agendador_execucoes drop column if exists respondeu_em;
alter table public.agentesia_agendador_execucoes drop column if exists retomada_em;
commit;
