-- =============================================================================
-- 038_agentesia_relatorios_pdf.sql
-- Relatórios em PDF para o cliente (Superadmin > Configurações > Relatórios em PDF, dono 27/12): tráfego pago e, na mesma
-- tabela, auditoria do atendimento. A equipe escolhe a conta e o período; o servidor calcula, desenha e imprime; o Claude
-- (conta interna) escreve a análise; a equipe revisa, fecha e só então o PDF pode ir para o grupo do cliente.
--
--   agentesia_relatorios_pdf          um relatório: números, análise, PDF e em que ponto está
--   agentesia_relatorios_pdf_envios   cada envio ao grupo do cliente (o automático sai uma vez por relatório)
--   agentesia_relatorios_pdf_config   gerar e enviar sozinho no sábado (uma linha; os dois começam desligados)
--   agentesia_criativos               a imagem de cada anúncio, guardada porque o post pode sair do ar
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. RLS ligado, sem políticas: só o servidor lê e grava.
-- Para desfazer: desfazer_038.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_relatorios_pdf (
  id             uuid primary key default gen_random_uuid(),
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  tipo           text not null check (tipo in ('trafego', 'atendimento')),
  de             date not null,
  ate            date not null,
  investimento   numeric(12,2),
  -- na_fila > gerando > aguardando_analise (textos por regra) > para_revisar (análise do Claude) > pronto (fechado pela equipe)
  situacao       text not null default 'na_fila' check (situacao in ('na_fila', 'gerando', 'aguardando_analise', 'para_revisar', 'pronto', 'erro')),
  etapa          text,
  feito          int,
  total          int,
  erro           text,
  tentativas     int not null default 0,
  ocupado_ate    timestamptz,                    -- quem está trabalhando nele; vencido, outro servidor retoma
  dados          jsonb,
  resumo         jsonb,                          -- os números do cartão da lista, para não abrir os dados inteiros
  analise        jsonb,
  analise_por    text check (analise_por in ('regras', 'claude', 'equipe')),
  analisado_em   timestamptz,
  versao         int not null default 0,         -- sobe a cada mudança de números ou de texto
  pdf            bytea,                          -- apagado depois de alguns dias: dá para imprimir de novo
  pdf_versao     int,                            -- a versão que está impressa; diferente de versao, o PDF está velho
  pdf_em         timestamptz,                    -- quando foi impresso: a limpeza conta daqui
  pdf_erro       text,                           -- por que não imprimiu, ou a página em que o texto não coube
  paginas        int,
  automatico     boolean not null default false,
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  criado_em      timestamptz not null default now(),
  atualizado_em  timestamptz not null default now(),
  fechado_em     timestamptz,
  check (ate >= de)
);
create index if not exists agentesia_relatorios_pdf_recentes on public.agentesia_relatorios_pdf (criado_em desc);
create index if not exists agentesia_relatorios_pdf_do_escritorio on public.agentesia_relatorios_pdf (id_escritorio, tipo, ate desc);
create index if not exists agentesia_relatorios_pdf_fila on public.agentesia_relatorios_pdf (criado_em)
  where situacao in ('na_fila', 'gerando') or pdf_versao is distinct from versao;
-- O da semana gerado sozinho sai uma vez por conta, tipo e período, mesmo com dois servidores no ar.
create unique index if not exists agentesia_relatorios_pdf_um_automatico
  on public.agentesia_relatorios_pdf (id_escritorio, tipo, de, ate) where automatico;
alter table public.agentesia_relatorios_pdf enable row level security;

create table if not exists public.agentesia_relatorios_pdf_envios (
  id             uuid primary key default gen_random_uuid(),
  id_relatorio   uuid not null references public.agentesia_relatorios_pdf(id) on delete cascade,
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  automatico     boolean not null default false,
  id_grupo       text not null,
  nome_grupo     text,
  mensagem       text,
  situacao       text not null default 'enviando' check (situacao in ('enviando', 'enviado', 'erro')),
  erro           text,
  incerto        boolean not null default false, -- deu erro, mas pode ter chegado: não manda de novo sozinho
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  criado_em      timestamptz not null default now()
);
create unique index if not exists agentesia_relatorios_pdf_envios_um_automatico
  on public.agentesia_relatorios_pdf_envios (id_relatorio) where automatico and (situacao <> 'erro' or incerto);
create index if not exists agentesia_relatorios_pdf_envios_do_relatorio on public.agentesia_relatorios_pdf_envios (id_relatorio, criado_em desc);
alter table public.agentesia_relatorios_pdf_envios enable row level security;

create table if not exists public.agentesia_relatorios_pdf_config (
  id             int primary key default 1 check (id = 1),
  gerar_sabado   boolean not null default false,
  enviar_sabado  boolean not null default false,
  hora_envio     int not null default 9 check (hora_envio between 7 and 20),
  atualizado_em  timestamptz not null default now(),
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null
);
insert into public.agentesia_relatorios_pdf_config (id) values (1) on conflict (id) do nothing;
alter table public.agentesia_relatorios_pdf_config enable row level security;

create table if not exists public.agentesia_criativos (
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_anuncio     text not null,
  link           text,
  imagem         bytea,
  mime           text,
  impressao      text,                           -- impressão digital da imagem: junta os anúncios que usam o mesmo vídeo
  formato        text check (formato in ('video', 'imagem', 'carrossel')),
  duracao_s      numeric(7,1),
  leitura        jsonb,                          -- o que o Claude viu no criativo (reaproveitado nos próximos relatórios)
  lido_em        timestamptz,
  erro           text,
  tentativas     int not null default 0,
  tentado_em     timestamptz,
  criado_em      timestamptz not null default now(),
  primary key (id_escritorio, id_anuncio)
);
alter table public.agentesia_criativos enable row level security;

commit;
