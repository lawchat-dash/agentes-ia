-- =============================================================================
-- 033_agentesia_grupo_alerta.sql
-- Grupo de alerta por conta (dono, 17/12). Em vez de mandar o aviso para cada número de "Quem recebe", o número da
-- LawChat (a instância da Z-API, agentesia_zapi) cria UM grupo por conta: "Alerta de Contrato | <escritório>", com a
-- foto da LawChat, a descrição explicando o grupo e o link de convite. A LawChat é a dona; o titular entra como
-- participante e convida a equipe pelo link. Todos os avisos da conta saem nesse grupo, sempre pelo número da
-- LawChat (vale para canal oficial e não oficial).
--
-- Só acrescenta. Pode rodar mais de uma vez e com o servidor no ar.
-- RLS ligado, sem políticas: só o servidor (service_role) lê e grava, como nas outras tabelas agentesia_*.
-- Para desfazer: desfazer_033.sql.
-- =============================================================================

begin;

create table if not exists public.agentesia_grupo_alerta (
  id_escritorio  uuid primary key references public.agentesia_escritorios(id) on delete cascade,
  id_grupo       text not null,                       -- "120363...-group" (Z-API)
  nome           text not null,
  link_convite   text,
  titular        text,                                -- WhatsApp do titular (só dígitos, com 55)
  foto_ok        boolean not null default false,
  descricao_ok   boolean not null default false,
  ativo          boolean not null default true,
  id_usuario     uuid references public.agentesia_usuarios(id) on delete set null,
  criado_em      timestamptz not null default now(),
  atualizado_em  timestamptz not null default now()
);
alter table public.agentesia_grupo_alerta enable row level security;

commit;
