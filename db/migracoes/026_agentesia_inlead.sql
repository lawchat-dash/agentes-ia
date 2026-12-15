-- =============================================================================
-- 026_agentesia_inlead.sql
-- Integração com a Inlead (quizzes de captação), pedido do dono 15/12. Ver app/inlead.py.
--
--   agentesia_inlead_links       cada webhook que o escritório cria em Integrações › Inlead, ligado a um agente
--   agentesia_inlead_recebidos   cada lead que chegou por um link (o code da Inlead não repete no mesmo link)
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Sem ela a tela da Inlead mostra o aviso de que
-- a integração ainda não foi liberada e o resto do sistema segue igual.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_026.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_inlead_links (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_agente      uuid references public.agentesia_agentes(id) on delete set null,
  nome           text not null default 'Quiz Inlead',
  ativo          boolean not null default true,
  campo_final    text not null default 'lead_completo',   -- campo do último botão do quiz ('' = todo POST vale)
  perguntas      jsonb not null default '{}'::jsonb,       -- {"campo": "texto da pergunta"}
  criado_em      timestamptz not null default now(),
  atualizado_em  timestamptz not null default now()
);
create index if not exists agentesia_inlead_links_escritorio on public.agentesia_inlead_links (id_escritorio);
alter table public.agentesia_inlead_links enable row level security;

create table if not exists public.agentesia_inlead_recebidos (
  id               uuid primary key default gen_random_uuid(),
  id_link          uuid not null references public.agentesia_inlead_links(id) on delete cascade,
  id_escritorio    uuid not null references public.agentesia_escritorios(id) on delete cascade,
  code             text not null,                          -- code da Inlead (único por lead)
  nome             text,
  telefone         text,
  respostas        jsonb not null default '[]'::jsonb,     -- [{"campo", "pergunta", "resposta"}]
  payload          jsonb not null default '{}'::jsonb,     -- o POST como veio
  situacao         text not null default 'recebido'
                   check (situacao in ('recebido', 'iniciado', 'ja_era_lead', 'sem_telefone', 'sem_agente',
                                       'sem_numero', 'numero_oficial', 'agente_pausado', 'fora_do_teste',
                                       'ignorado', 'erro')),
  detalhe          text,
  id_lead          uuid references public.agentesia_leads(id) on delete set null,
  nota             text,                                   -- nota interna com as respostas (vai ao abrir o atendimento)
  nota_enviada_em  timestamptz,
  recebido_em      timestamptz not null default now(),
  unique (id_link, code)
);
create index if not exists agentesia_inlead_recebidos_escritorio
  on public.agentesia_inlead_recebidos (id_escritorio, recebido_em desc);
create index if not exists agentesia_inlead_recebidos_lead
  on public.agentesia_inlead_recebidos (id_lead) where id_lead is not null;
alter table public.agentesia_inlead_recebidos enable row level security;

commit;
