-- =============================================================================
-- 035_agentesia_indices_fila.sql
-- Índices das consultas de segundo plano que mais pesavam no banco (medição de 11 a 20/12):
--   1. A varredura da etiqueta "Nunca Respondeu" (app/followup/servico.py) procura, para cada toque enviado, se há um
--      toque seguinte do mesmo lead. Sem índice por lead, cada procura lia a tabela inteira de follow-ups.
--   2. A fila de ações (app/acoes.py) pega as pendentes e as que ficaram presas em "executando"; só as pendentes tinham
--      índice, e por isso a fila lia a tabela inteira a cada poucos segundos.
--
-- Só acrescenta índices (nenhum dado muda). Pode rodar mais de uma vez e com o servidor no ar.
-- Para desfazer: desfazer_035.sql.
-- =============================================================================

create index if not exists agentesia_followups_lead
  on public.agentesia_followups (id_lead, base, passo);

create index if not exists agentesia_acoes_presas
  on public.agentesia_acoes (travada_ate) where situacao = 'executando';

-- 3. Ações de um lead (aviso de contrato já mandado? etiqueta já posta?): também lia a tabela inteira.
create index if not exists agentesia_acoes_lead
  on public.agentesia_acoes (id_lead) where id_lead is not null;

-- 4. Filtros só por data em todas as contas (Status, Consumo e margem, central de avisos a cada 60 s).
create index if not exists agentesia_chamadas_ia_data
  on public.agentesia_chamadas_ia (criado_em);
create index if not exists agentesia_eventos_data
  on public.agentesia_eventos (criado_em);

-- 5. Tabela de passagem das cargas de migração (criada à mão, vazia): ficou sem RLS, aberta para a chave pública.
alter table if exists public.agentesia_mig_carga enable row level security;

-- 6. Mensagens de um turno (retomada do turno cortado por deploy e devolução da mensagem à fila): lia as 600 mil mensagens.
--    Em produção foi criado com "concurrently", para não travar a gravação das conversas.
create index if not exists agentesia_mensagens_turno
  on public.agentesia_mensagens (id_turno) where id_turno is not null;
