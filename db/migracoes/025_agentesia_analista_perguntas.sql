-- =============================================================================
-- 025_agentesia_analista_perguntas.sql
-- Histórico do analista da conversa (Law IA, pedido do dono 14/12): cada pergunta que a equipe faz sobre um lead pelo
-- botão do CRM fica guardada com a resposta, e a tela mostra o que já foi perguntado quando o chat é aberto de novo
-- (em qualquer computador). O custo continua em agentesia_chamadas_ia (papel 'analista_conversa'); aqui ficam só o
-- texto e um resumo do gasto daquela pergunta.
--
--   agentesia_analista_perguntas   uma linha por pergunta respondida pela IA
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Sem ela o analista responde normalmente, só não
-- guarda nem mostra o histórico.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_025.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_analista_perguntas (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_contato     uuid not null references public.agentesia_contatos(id) on delete cascade,
  id_lead        uuid references public.agentesia_leads(id) on delete set null,
  id_atendimento text,                                   -- sessão da Helena aberta quando perguntaram
  pergunta       text not null,
  resposta       text not null,
  modelo         text,
  tokens         int  not null default 0,                -- entrada + saída das chamadas desta pergunta
  custo_usd      numeric(12,6) not null default 0,
  duracao_ms     int,
  criado_em      timestamptz not null default now()
);
create index if not exists agentesia_analista_perguntas_contato
  on public.agentesia_analista_perguntas (id_contato, criado_em desc);
create index if not exists agentesia_analista_perguntas_escritorio
  on public.agentesia_analista_perguntas (id_escritorio, criado_em desc);
alter table public.agentesia_analista_perguntas enable row level security;

commit;
