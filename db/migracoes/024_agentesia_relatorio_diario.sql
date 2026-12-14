-- =============================================================================
-- 024_agentesia_relatorio_diario.sql
-- Relatório diário no grupo de WhatsApp do cliente (Superadmin > Relatório diário, pedido do dono 13/12).
-- A equipe LawChat liga uma instância da Z-API, sincroniza os grupos, vincula um grupo a cada escritório e o
-- servidor manda todo dia, na hora escolhida, o resumo com as pequenas conquistas (contratos da equipe + IA,
-- honorários projetados, leads, conversas atendidas).
--
--   agentesia_zapi               a instância da Z-API (uma só; o token e o client-token ficam no Vault)
--   agentesia_relatorio_grupos   o grupo de cada escritório, a hora, o tratamento e o modelo da mensagem
--   agentesia_relatorio_envios   um envio por escritório e dia (o único garante que não sai duas vezes)
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_024.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_zapi (
  id                   int primary key default 1 check (id = 1),
  id_instancia         text,
  id_segredo_token     uuid,
  final_token          text,
  id_segredo_client    uuid,
  situacao             text not null default 'pendente' check (situacao in ('pendente', 'ok', 'erro')),
  erro                 text,
  testado_em           timestamptz,
  grupos               jsonb not null default '[]'::jsonb,
  grupos_em            timestamptz,
  modelo_padrao        text,
  pular_sem_movimento  boolean not null default true,
  atualizado_em        timestamptz not null default now()
);
alter table public.agentesia_zapi enable row level security;

create table if not exists public.agentesia_relatorio_grupos (
  id_escritorio  uuid primary key references public.agentesia_escritorios(id) on delete cascade,
  id_grupo       text,
  nome_grupo     text,
  ativo          boolean not null default false,
  hora           int not null default 8 check (hora between 0 and 23),
  tratamento     text,
  modelo         text,
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  atualizado_em  timestamptz not null default now()
);
alter table public.agentesia_relatorio_grupos enable row level security;

create table if not exists public.agentesia_relatorio_envios (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  dia            date not null,
  automatico     boolean not null default true,
  id_grupo       text,
  texto          text,
  numeros        jsonb,
  situacao       text not null default 'enviando' check (situacao in ('enviando', 'enviado', 'erro', 'pulado')),
  erro           text,
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  criado_em      timestamptz not null default now()
);
-- O automático sai uma vez por escritório e dia; o teste manual pode repetir.
create unique index if not exists agentesia_relatorio_envios_um_por_dia
  on public.agentesia_relatorio_envios (id_escritorio, dia) where automatico;
create index if not exists agentesia_relatorio_envios_recentes on public.agentesia_relatorio_envios (criado_em desc);
alter table public.agentesia_relatorio_envios enable row level security;

commit;
