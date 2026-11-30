-- =============================================================================
-- 023_agentesia_tutoriais_video.sql
-- Vídeo tutorial de cada passo dos Primeiros passos (Painel inicial do cliente). Vale para TODAS as contas:
-- a equipe LawChat (super admin) cola o link no próprio cartão do passo e todo escritório passa a ver o vídeo.
--   codigo   o passo (conta, whatsapp, crm, roteiro, dados, produto, followup)
--   url      link do vídeo (YouTube, Vimeo, Loom, Google Drive ou arquivo .mp4)
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_023.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_tutoriais_video (
  codigo         text primary key,
  url            text not null,
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  atualizado_em  timestamptz not null default now()
);
alter table public.agentesia_tutoriais_video enable row level security;

commit;
