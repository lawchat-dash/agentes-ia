-- =============================================================================
-- 027_agentesia_analista_avaliacao.sql
-- Law IA · Analista de conversa (dono, 16/12): a equipe marca cada resposta como útil (👍) ou não útil (👎) na tela.
-- Serve para ver quais respostas a equipe aprovou e ajustar o prompt do analista.
--
--   agentesia_analista_perguntas ganha avaliacao (1 útil, -1 não útil, vazio sem nota) e avaliado_em.
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Depende da 025. Sem ela o analista responde igual,
-- só não guarda a nota. Para desfazer: desfazer_027.sql.
-- =============================================================================

begin;

alter table public.agentesia_analista_perguntas
  add column if not exists avaliacao   smallint check (avaliacao in (-1, 1)),
  add column if not exists avaliado_em timestamptz;

commit;
