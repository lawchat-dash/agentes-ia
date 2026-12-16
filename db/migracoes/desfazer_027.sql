-- Desfaz a 027 (nota 👍/👎 das respostas do analista). As perguntas guardadas ficam.
begin;
alter table public.agentesia_analista_perguntas drop column if exists avaliado_em, drop column if exists avaliacao;
commit;
