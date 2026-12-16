-- =============================================================================
-- 028_agentesia_resumos.sql
-- Resumo de conversas (dono, 16/12): a equipe abre o pop-up pelo botão do CRM da Helena e pede o resumo do lead
-- (última 1 h, 24 h, 7 dias, período total, um modelo pronto, um modelo do escritório ou um pedido próprio). O resumo vai
-- como nota no atendimento e fica guardado aqui. Recurso nativo do plano Ouro em diante (sem painel de administração).
-- O custo continua em agentesia_chamadas_ia (papel 'resumo_atendimento', "Resumo de conversas" no consumo).
--
--   agentesia_resumos          um resumo por linha (o histórico do pop-up, por atendimento)
--   agentesia_resumo_prompts   modelos criados pela equipe no pop-up (por escritório)
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Sem ela o app "resumo" responde, só não guarda o
-- histórico nem os modelos do escritório.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_028.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_resumos (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_contato     uuid not null references public.agentesia_contatos(id) on delete cascade,
  id_lead        uuid references public.agentesia_leads(id) on delete set null,
  id_atendimento text,                                   -- sessão da Helena aberta quando pediram
  tipo           text not null,                          -- 1h | 24h | 7d | total | personalizado | modelo | meu_modelo
  titulo         text not null,                          -- "Últimas 24 horas", "Ficha cadastral", o nome do modelo...
  pedido         text,                                   -- o pedido próprio (personalizado) ou o código do modelo
  texto          text not null,
  autor          text,                                   -- nome de quem pediu (vem do botão do CRM)
  nota_enviada   boolean not null default false,         -- entrou como nota no atendimento da Helena?
  modelo         text,
  tokens         int  not null default 0,
  custo_usd      numeric(12,6) not null default 0,
  custo_brl      numeric(12,6),                          -- o que saiu do saldo (cotação × markup), mostrado na tela e na nota
  duracao_ms     int,
  criado_em      timestamptz not null default now()
);
alter table public.agentesia_resumos add column if not exists custo_brl numeric(12,6);
create index if not exists agentesia_resumos_atendimento
  on public.agentesia_resumos (id_contato, id_atendimento, criado_em desc);
create index if not exists agentesia_resumos_contato
  on public.agentesia_resumos (id_contato, criado_em desc);
create index if not exists agentesia_resumos_escritorio
  on public.agentesia_resumos (id_escritorio, criado_em desc);
alter table public.agentesia_resumos enable row level security;

create table if not exists public.agentesia_resumo_prompts (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  titulo         text not null,
  texto          text not null,
  autor          text,
  ativo          boolean not null default true,
  criado_em      timestamptz not null default now(),
  atualizado_em  timestamptz not null default now()
);
create index if not exists agentesia_resumo_prompts_escritorio
  on public.agentesia_resumo_prompts (id_escritorio) where ativo;
alter table public.agentesia_resumo_prompts enable row level security;

commit;
