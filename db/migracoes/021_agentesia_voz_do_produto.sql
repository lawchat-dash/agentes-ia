-- =============================================================================
-- 021_agentesia_voz_do_produto.sql
-- Áudios dinâmicos do roteiro: o prompt do agente guarda o marcador [[audio:Nome]] e o motor troca, na hora de
-- responder, pela mídia de hoje do escritório (gravação própria > áudio atual da voz pronta escolhida > nada).
-- Esta tabela guarda, por escritório e produto, como ele quer os áudios:
--   modo 'pronta' + id_voz: usa a voz pronta (partes novas que a LawChat subir nessa voz entram sozinhas);
--   modo 'gravar': grava com a própria voz (sem reserva da voz pronta);
--   partes_em_texto: partes que o escritório preferiu em texto (ex.: honorários com valor diferente do padrão).
-- E, em agentesia_roteiro_partes, campos_prontos: os campos {{ }} do prompt que o áudio da voz pronta desta parte já
-- fala, com o valor (ex.: {"HONORARIOS PERCENTUAL ESCRITORIO": "30"}). Na ativação com a voz pronta, o painel preenche
-- esses campos sozinho, para o texto do prompt não ficar diferente do áudio.
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar. Depende da 020.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_021.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_voz_do_produto (
  id_escritorio          uuid not null references public.agentesia_escritorios(id) on delete cascade,
  id_produto_biblioteca  uuid not null references public.agentesia_biblioteca_produtos(id) on delete cascade,
  modo                   text not null check (modo in ('pronta', 'gravar')),
  id_voz                 uuid references public.agentesia_vozes_prontas(id) on delete set null,
  partes_em_texto        uuid[] not null default '{}',
  id_usuario             uuid references public.agentesia_usuarios(id) on delete set null,
  atualizado_em          timestamptz not null default now(),
  primary key (id_escritorio, id_produto_biblioteca)
);
alter table public.agentesia_voz_do_produto enable row level security;

alter table public.agentesia_roteiro_partes add column if not exists campos_prontos jsonb not null default '{}'::jsonb;
comment on column public.agentesia_roteiro_partes.campos_prontos is
  'Campos {{ }} que o áudio da voz pronta desta parte já fala, com o valor (nome do campo sem chaves -> valor).';

commit;
