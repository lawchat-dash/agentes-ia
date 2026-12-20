-- =============================================================================
-- 034_agentesia_placar_retrato.sql
-- Retrato da base do Placar da IA (dono, 20/12: "o dash demora demais"). A base do Placar vive na memória do painel e
-- se perdia a cada versão nova no ar: a tela ficava 3 a 4 minutos em "Preparando". O painel guarda aqui uma cópia
-- compactada de tempos em tempos e, ao subir, abre com ela na hora e relê só o que mexeu desde então.
--
-- Só acrescenta (uma tabela, uma linha). Pode rodar mais de uma vez e com o servidor no ar; sem ela o Placar funciona
-- como antes (lê tudo ao subir).
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_034.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_placar_retrato (
  chave          text primary key,
  versao         int not null,
  dados          bytea not null,                      -- JSON compactado (zlib)
  atualizado_em  timestamptz not null default now()
);
alter table public.agentesia_placar_retrato enable row level security;

commit;
