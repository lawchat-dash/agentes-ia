-- =============================================================================
-- 040_agentesia_webhooks.sql
-- Webhooks (dono, 27/12): o que acontece na conversa chega na hora no sistema do próprio escritório. Ele cadastra o
-- endereço dele em Integrações › Webhooks, escolhe os eventos (contrato assinado, mudança de departamento e todos os
-- avisos) e o que vai junto. Exemplo dele: contrato assinado cadastra o cliente no sistema interno do escritório.
--
--   agentesia_webhooks          um endereço por linha: eventos, dados que vão, método, chave de acesso e situação
--   agentesia_webhook_envios    a fila e o histórico: um evento para um endereço (o corpo enviado, cada tentativa e a
--                               resposta). Apagado sozinho depois de 30 dias
--   agentesia_webhooks_acesso   quem vê a função no painel (uma linha só). Nasce em 'ninguem': só a equipe LawChat vê
--
-- As chaves (assinatura, acesso, valores dos cabeçalhos) ficam no Vault, num segredo só por webhook; aqui só o final.
-- A fila é própria (não usa agentesia_acoes): sistema de fora lento ou fora do ar nunca segura a fila da IA.
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Sem ela a tela avisa que a função não foi liberada e
-- nada é registrado. RLS ligado, sem políticas: só o servidor (service_role) lê e grava.
-- Para desfazer: desfazer_040.sql.
-- =============================================================================

begin;
-- As chaves estrangeiras pedem uma trava rápida em leads e escritórios. Se não der na hora, falha sem segurar o
-- atendimento: é só rodar de novo.
set local lock_timeout = '3s';

create table if not exists public.agentesia_webhooks (
  id                  uuid primary key default gen_random_uuid(),
  id_escritorio       uuid not null references public.agentesia_escritorios(id) on delete cascade,
  nome                text not null check (length(btrim(nome)) between 1 and 80),
  tipo                text not null default 'webhook' check (tipo in ('webhook', 'http')),   -- http = Requisição HTTP
  url                 text not null check (length(url) between 9 and 2000),
  metodo              text not null default 'POST' check (metodo in ('POST', 'PUT', 'PATCH')),
  todos               boolean not null default false,        -- "Todas as notificações", inclusive as que surgirem depois
  eventos             text[] not null default '{}',
  blocos              text[] not null default '{caso,departamento,atendimento,contrato}',
  campos              jsonb,                                 -- null = pacote completo; senão [{para, de | valor}]
  autenticacao        text not null default 'nenhuma' check (autenticacao in ('nenhuma', 'bearer', 'basic', 'cabecalho')),
  acesso              jsonb not null default '{}'::jsonb,    -- só o que pode aparecer: {usuario, cabecalho, final}
  cabecalhos          jsonb not null default '[]'::jsonb,    -- [{nome, final}]; os valores ficam no Vault
  id_segredo          uuid,                                  -- Vault: {assinatura, assinatura_anterior, acesso, cabecalhos}
  final_assinatura    text,
  anterior_vale_ate   timestamptz,                           -- chave trocada: a antiga ainda assina junto até aqui
  ativo               boolean not null default true,
  ligado_em           timestamptz not null default now(),    -- só entra o que acontecer depois de ligado
  falhando_desde      timestamptz,
  falhas_seguidas     int not null default 0,
  ultimo_erro         text,
  ultimo_envio_em     timestamptz,
  ultimo_ok_em        timestamptz,
  desligado_em        timestamptz,
  motivo_desligado    text check (motivo_desligado in ('pessoa', 'falhas', 'endereco_desativado')),
  id_usuario          uuid references public.agentesia_usuarios(id) on delete set null,
  criado_em           timestamptz not null default now(),
  atualizado_em       timestamptz not null default now()     -- só a edição muda (ligar, desligar e enviar não)
);
create index if not exists agentesia_webhooks_escritorio on public.agentesia_webhooks (id_escritorio, criado_em);
alter table public.agentesia_webhooks enable row level security;

create table if not exists public.agentesia_webhook_envios (
  id              uuid primary key default gen_random_uuid(),
  id_webhook      uuid not null references public.agentesia_webhooks(id) on delete cascade,
  id_escritorio   uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_lead         uuid references public.agentesia_leads(id) on delete cascade,      -- null só no teste da tela
  evento          text not null,
  chave           text not null,                             -- o mesmo acontecimento entra uma vez só por webhook
  id_evento       text not null,                             -- vai no pacote: igual em toda tentativa e em todo webhook
  dados           jsonb not null default '{}'::jsonb,        -- o que só se sabe na hora: de, para, motivo, quem mudou
  corpo           text,                                      -- montado na 1ª tentativa e repetido igual nas outras...
  montado_em      timestamptz,                               -- ...a não ser que o webhook tenha sido editado depois disto
  situacao        text not null default 'pendente'
                  check (situacao in ('pendente', 'enviando', 'enviado', 'falhou', 'cancelado')),
  tentativas      int not null default 0,
  proxima_em      timestamptz not null default now(),
  travada_ate     timestamptz,
  primeira_em     timestamptz,
  status_http     int,
  resposta        text,
  erro            text,
  duracao_ms      int,
  historico       jsonb not null default '[]'::jsonb,        -- cada tentativa: {em, status, ms, erro, manual}
  teste           boolean not null default false,
  ocorrido_em     timestamptz not null default now(),
  criado_em       timestamptz not null default now(),
  enviado_em      timestamptz,
  unique (id_webhook, chave)
);
create index if not exists agentesia_webhook_envios_fila
  on public.agentesia_webhook_envios (id_webhook, proxima_em) where situacao = 'pendente';
create index if not exists agentesia_webhook_envios_presos
  on public.agentesia_webhook_envios (travada_ate) where situacao = 'enviando';
create index if not exists agentesia_webhook_envios_historico
  on public.agentesia_webhook_envios (id_webhook, criado_em desc);
create index if not exists agentesia_webhook_envios_lead
  on public.agentesia_webhook_envios (id_lead, evento) where id_lead is not null;
create index if not exists agentesia_webhook_envios_escritorio
  on public.agentesia_webhook_envios (id_escritorio);
create index if not exists agentesia_webhook_envios_limpeza
  on public.agentesia_webhook_envios (criado_em);
alter table public.agentesia_webhook_envios enable row level security;

create table if not exists public.agentesia_webhooks_acesso (
  id             int primary key default 1 check (id = 1),
  alcance        text not null default 'ninguem' check (alcance in ('ninguem', 'ouro', 'todos')),
  escritorios    uuid[] not null default '{}',               -- liberados um a um, qualquer que seja o alcance
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  atualizado_em  timestamptz not null default now()
);
insert into public.agentesia_webhooks_acesso (id) values (1) on conflict (id) do nothing;
alter table public.agentesia_webhooks_acesso enable row level security;

commit;
