-- =============================================================================
-- 029_agentesia_agendador.sql
-- Mensagem Agendada dentro da plataforma (dono, 16/12). Ver app/agendador/ e docs/MENSAGEM_AGENDADA_PANORAMA.md.
-- Substitui as tabelas mensagemagendada_* do projeto antigo (outro Supabase, token da Helena em cada linha).
--
--   agentesia_agendador_modelos     modelos de mensagem próprios (número não oficial): texto + mídia (URL no storage)
--   agentesia_agendador_sequencias  sequências: passos (jsonb), janela útil, etiqueta, parar quando o lead responde
--   agentesia_agendador_execucoes   uma sequência aplicada a UM contato (quem está em qual sequência, e como terminou)
--   agentesia_agendador_itens       a fila: cada mensagem a enviar, avulsa ou passo de uma execução
--
-- Vale para todo escritório, com ou sem IA, em qualquer plano (não gasta token).
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Sem ela o app agendador sobe e avisa que falta
-- a migração; o resto do sistema segue igual.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_029.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_agendador_modelos (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  nome           text not null,
  texto          text,
  midia_tipo     text check (midia_tipo in ('audio', 'imagem', 'video', 'documento')),
  midia_url      text,
  midia_nome     text,
  criado_por     text,                                   -- nome de quem criou (painel ou atendente da Helena)
  criado_em      timestamptz not null default now(),
  atualizado_em  timestamptz not null default now(),
  check (coalesce(nullif(texto, ''), midia_url) is not null)
);
create index if not exists agentesia_agendador_modelos_escritorio on public.agentesia_agendador_modelos (id_escritorio, nome);
alter table public.agentesia_agendador_modelos enable row level security;

create table if not exists public.agentesia_agendador_sequencias (
  id                  uuid primary key default gen_random_uuid(),
  id_escritorio       uuid not null references public.agentesia_escritorios(id) on delete cascade,
  nome                text not null,
  descricao           text,
  tipo_canal          text not null default 'nao_oficial' check (tipo_canal in ('oficial', 'nao_oficial')),
  -- [{"qtd": 2, "unidade": "dia", "tipo": "texto|audio|imagem|video|documento|modelo_oficial", "texto", "midia_url",
  --   "midia_nome", "id_modelo_oficial", "nome_modelo_oficial", "parametros": {}}]  (só URL de mídia, nunca base64)
  passos              jsonb not null default '[]'::jsonb check (jsonb_typeof(passos) = 'array'),
  -- {"dias": [0..6, 0 = segunda], "inicio": "08:00", "fim": "20:00"}; {} = qualquer hora
  janela              jsonb not null default '{}'::jsonb,
  etiqueta            text,                              -- posta no contato enquanto a sequência roda
  parar_ao_responder  boolean not null default true,
  ativa               boolean not null default true,     -- false = arquivada (some da lista de agendar)
  criado_por          text,
  criado_em           timestamptz not null default now(),
  atualizado_em       timestamptz not null default now()
);
-- O número (canal) da sequência: os modelos aprovados são de cada número oficial, então a sequência fica presa a ele.
-- null = qualquer número comum do escritório (sequências antigas ou de texto).
alter table public.agentesia_agendador_sequencias add column if not exists id_canal_helena text;
create index if not exists agentesia_agendador_sequencias_escritorio on public.agentesia_agendador_sequencias (id_escritorio, ativa);
alter table public.agentesia_agendador_sequencias enable row level security;

create table if not exists public.agentesia_agendador_execucoes (
  id                  uuid primary key default gen_random_uuid(),
  id_escritorio       uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_sequencia        uuid references public.agentesia_agendador_sequencias(id) on delete set null,
  nome_sequencia      text not null,
  id_canal_helena     text not null,
  id_sessao_helena    text,
  id_contato_helena   text,
  telefone            text not null,                     -- só dígitos, com 55
  nome_contato        text,
  etiqueta            text,
  etiqueta_posta      boolean not null default false,
  parar_ao_responder  boolean not null default true,
  situacao            text not null default 'ativa'
                      check (situacao in ('ativa', 'concluida', 'cancelada', 'respondeu', 'com_falha')),
  motivo              text,
  criado_por          text,
  iniciada_em         timestamptz not null default now(),
  terminada_em        timestamptz
);
create index if not exists agentesia_agendador_execucoes_ativas
  on public.agentesia_agendador_execucoes (id_escritorio, telefone) where situacao = 'ativa';
create index if not exists agentesia_agendador_execucoes_escritorio
  on public.agentesia_agendador_execucoes (id_escritorio, iniciada_em desc);
create index if not exists agentesia_agendador_execucoes_sequencia
  on public.agentesia_agendador_execucoes (id_sequencia, situacao);
alter table public.agentesia_agendador_execucoes enable row level security;

create table if not exists public.agentesia_agendador_itens (
  id                   uuid primary key default gen_random_uuid(),
  id_escritorio        uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_execucao          uuid references public.agentesia_agendador_execucoes(id) on delete cascade,
  passo                smallint,                         -- 1..n na sequência; null = avulsa
  total_passos         smallint,
  id_canal_helena      text not null,
  tipo_canal           text not null check (tipo_canal in ('oficial', 'nao_oficial')),
  numero_canal         text,
  id_sessao_helena     text,                             -- sem sessão: envia pelo número (abre atendimento)
  id_contato_helena    text,
  telefone             text not null,
  nome_contato         text,
  tipo                 text not null check (tipo in ('texto', 'audio', 'imagem', 'video', 'documento', 'modelo_oficial')),
  texto                text,                             -- texto, legenda, ou o texto do modelo oficial já preenchido (só para mostrar)
  midia_url            text,
  midia_nome           text,
  id_modelo_oficial    text,
  nome_modelo_oficial  text,
  parametros           jsonb not null default '{}'::jsonb,
  agendada_para        timestamptz not null,
  -- pendente → enviando → enviada → entregue → lida; aguardando = nova tentativa (instabilidade); conferir = talvez
  -- tenha saído (nunca reenviar sozinho); falhou; cancelada
  situacao             text not null default 'pendente'
                       check (situacao in ('pendente', 'enviando', 'aguardando', 'conferir', 'enviada', 'entregue',
                                           'lida', 'falhou', 'cancelada')),
  tentativas           smallint not null default 0,
  proxima_tentativa_em timestamptz,
  reservado_ate        timestamptz,                      -- lock do motor (vencido em 'enviando' = o processo caiu)
  envio_iniciado_em    timestamptz,                      -- gravado ANTES de chamar a Helena (sem ele, nada sai)
  motivo               text,
  id_mensagem_helena   text,
  enviada_em           timestamptz,
  entregue_em          timestamptz,
  lida_em              timestamptz,
  respondeu_em         timestamptz,                      -- o contato respondeu depois do envio (métrica)
  cancelada_em         timestamptz,
  cancelada_por        text,
  origem               text not null default 'painel' check (origem in ('painel', 'conversa', 'migracao')),
  criado_por           text,
  criado_em            timestamptz not null default now(),
  atualizado_em        timestamptz not null default now(),
  check (tipo <> 'modelo_oficial' or id_modelo_oficial is not null),
  check (tipo not in ('audio', 'imagem', 'video', 'documento') or midia_url is not null),
  check (tipo <> 'texto' or coalesce(texto, '') <> '')
);
-- o que o motor procura a cada minuto
create index if not exists agentesia_agendador_itens_fila
  on public.agentesia_agendador_itens (agendada_para) where situacao in ('pendente', 'aguardando');
create index if not exists agentesia_agendador_itens_enviando
  on public.agentesia_agendador_itens (reservado_ate) where situacao = 'enviando';
create index if not exists agentesia_agendador_itens_escritorio
  on public.agentesia_agendador_itens (id_escritorio, agendada_para desc);
create index if not exists agentesia_agendador_itens_contato
  on public.agentesia_agendador_itens (id_escritorio, telefone, agendada_para desc);
create index if not exists agentesia_agendador_itens_execucao
  on public.agentesia_agendador_itens (id_execucao) where id_execucao is not null;
create index if not exists agentesia_agendador_itens_mensagem
  on public.agentesia_agendador_itens (id_mensagem_helena) where id_mensagem_helena is not null;
alter table public.agentesia_agendador_itens enable row level security;

commit;
