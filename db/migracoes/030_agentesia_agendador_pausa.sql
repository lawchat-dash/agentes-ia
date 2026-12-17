-- =============================================================================
-- 030_agentesia_agendador_pausa.sql
-- Mensagem Agendada: sequência PAUSA em vez de cancelar (dono, 17/12). O contato respondeu (ou a equipe pausou):
-- o que falta fica guardado ('pausado') e a equipe pode CONTINUAR de onde parou, com os mesmos intervalos.
--
--   execução: nova situação 'pausada', pausada_em, respondeu_em (respondeu = conta na métrica de resposta)
--   item:     nova situação 'pausado' (não sai, não conta na fila; volta a 'pendente' ao continuar)
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Para desfazer: desfazer_030.sql.
-- =============================================================================
begin;

alter table public.agentesia_agendador_execucoes add column if not exists pausada_em timestamptz;
alter table public.agentesia_agendador_execucoes add column if not exists respondeu_em timestamptz;
-- retomada: daqui em diante é que uma fala do contato pausa de novo (a resposta que pausou já ficou para trás)
alter table public.agentesia_agendador_execucoes add column if not exists retomada_em timestamptz;

alter table public.agentesia_agendador_execucoes drop constraint if exists agentesia_agendador_execucoes_situacao_check;
alter table public.agentesia_agendador_execucoes add constraint agentesia_agendador_execucoes_situacao_check
  check (situacao in ('ativa', 'pausada', 'concluida', 'cancelada', 'respondeu', 'com_falha'));

alter table public.agentesia_agendador_itens drop constraint if exists agentesia_agendador_itens_situacao_check;
alter table public.agentesia_agendador_itens add constraint agentesia_agendador_itens_situacao_check
  check (situacao in ('pendente', 'enviando', 'aguardando', 'conferir', 'enviada', 'entregue',
                      'lida', 'falhou', 'cancelada', 'pausado'));

create index if not exists agentesia_agendador_execucoes_pausadas
  on public.agentesia_agendador_execucoes (id_escritorio, telefone) where situacao = 'pausada';

commit;
