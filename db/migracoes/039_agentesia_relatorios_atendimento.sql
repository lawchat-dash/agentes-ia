-- =============================================================================
-- 039_agentesia_relatorios_atendimento.sql
-- Relatório de atendimento por conta (dono, 27/12): Superadmin > Configurações > Relatório de atendimento. A equipe LawChat
-- escolhe a conta e os dias, gera, revisa e baixa o PDF para mandar ao cliente.
--
-- Uma linha por relatório: o andamento da geração, os dados que o formaram, o que foi mudado na revisão e o PDF.
-- Nada daqui é enviado sozinho a ninguém.
--
-- Só acrescenta (uma tabela). Pode rodar mais de uma vez e com o servidor no ar; sem ela a tela avisa e o resto segue igual.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_039.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_relatorios_atendimento (
  id             bigint generated always as identity primary key,
  id_escritorio  uuid not null references public.agentesia_escritorios(id) on delete cascade,
  tipo           text not null default 'atendimento' check (tipo in ('atendimento')),
  de             date not null,
  ate            date not null,
  situacao       text not null default 'na_fila'
                 check (situacao in ('na_fila', 'gerando', 'para_revisar', 'pronto', 'erro')),
  opcoes         jsonb not null default '{}'::jsonb,  -- {com_leitura}
  andamento      jsonb not null default '{}'::jsonb,  -- {etapa, feito, total}
  batida         timestamptz,                         -- última vez que a geração deu sinal de vida
  tentativas     int not null default 0,
  vez            int not null default 0,              -- sobe a cada vez que um servidor assume a geração
  parcial        jsonb,                               -- a leitura em andamento, sem tocar no relatório que já estava pronto
  dados          jsonb,                               -- o relatório inteiro, para revisar e desenhar de novo
  edicoes        jsonb not null default '{}'::jsonb,  -- o que a equipe mudou na revisão
  resumo         jsonb not null default '{}'::jsonb,  -- números da lista, sem abrir o dados
  custo          jsonb,                               -- uso interno, nunca vai para o PDF
  pdf            bytea,                               -- vazio depois de editar: desenha de novo ao abrir
  paginas        int,
  erro           text,
  criado_por     uuid references public.agentesia_usuarios(id) on delete set null,
  criado_em      timestamptz not null default now(),
  atualizado_em  timestamptz not null default now(),
  concluido_em   timestamptz,
  constraint agentesia_relatorios_atendimento_periodo check (ate >= de),
  constraint agentesia_relatorios_atendimento_unico unique (id_escritorio, tipo, de, ate)
);
create index if not exists agentesia_relatorios_atendimento_fila on public.agentesia_relatorios_atendimento (criado_em)
  where situacao in ('na_fila', 'gerando');
alter table public.agentesia_relatorios_atendimento enable row level security;

commit;
