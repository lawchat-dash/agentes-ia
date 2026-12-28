-- =============================================================================
-- 041_agentesia_push_celular.sql
-- Notificações do painel no celular (dono, 27/12): quem colocou o app na tela inicial recebe os avisos do sininho.
--
--   agentesia_push_inscricoes    um celular de uma pessoa (endereço dado pela Apple/Google/Mozilla e as chaves dele)
--   agentesia_push_preferencias  o que a pessoa quer receber e, para a equipe LawChat, de quais contas
--   agentesia_push_enviados      o que já saiu para cada pessoa (dois servidores no ar não mandam a mesma duas vezes)
--
-- Nenhum dado de lead fica aqui. Só acrescenta tabelas. Pode rodar mais de uma vez e com o servidor no ar.
-- RLS ligado, sem políticas: só o servidor lê e grava. Para desfazer: desfazer_041.sql.
-- =============================================================================
begin;

create table if not exists public.agentesia_push_inscricoes (
  id           uuid primary key default gen_random_uuid(),
  id_usuario   uuid not null references public.agentesia_usuarios(id) on delete cascade,
  endereco     text not null unique,
  chave        text not null,                          -- p256dh (pública, do aparelho)
  segredo      text not null,                          -- auth (do aparelho)
  aparelho     text,                                   -- "iPhone", "Android"
  falhas       int  not null default 0,
  enviado_em   timestamptz,
  criado_em    timestamptz not null default now()
);
create index if not exists agentesia_push_inscricoes_usuario on public.agentesia_push_inscricoes (id_usuario);
alter table public.agentesia_push_inscricoes enable row level security;

create table if not exists public.agentesia_push_preferencias (
  id_usuario     uuid primary key references public.agentesia_usuarios(id) on delete cascade,
  grupos         text[] not null,
  contas         uuid[],                               -- só equipe LawChat; vazio (null) = todas
  atualizado_em  timestamptz not null default now()
);
alter table public.agentesia_push_preferencias enable row level security;

create table if not exists public.agentesia_push_enviados (
  id_usuario  uuid not null references public.agentesia_usuarios(id) on delete cascade,
  chave       text not null,                           -- a mesma do sininho ("e:<id>", "s:<id>")
  criado_em   timestamptz not null default now(),
  primary key (id_usuario, chave)
);
create index if not exists agentesia_push_enviados_data on public.agentesia_push_enviados (criado_em);
alter table public.agentesia_push_enviados enable row level security;

commit;
