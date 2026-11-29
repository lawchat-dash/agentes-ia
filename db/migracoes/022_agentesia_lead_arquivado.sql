-- =============================================================================
-- 022_agentesia_lead_arquivado.sql
-- Troca de produto no número: os leads que falaram com o agente antigo ficam ARQUIVADOS (estado 'encerrado',
-- motivo_estado 'produto_trocado'), com a conversa guardada, e a IA não responde mais esses contatos. O lead deixa de
-- ser único por número e contato: fica único só entre os que não estão arquivados (um vivo + quantos arquivados
-- houver), para o "zerar memória" e trocas seguidas não esbarrarem no arquivado.
--
-- ORDEM: rodar SÓ DEPOIS do deploy do app "ia" com o motor novo (ele grava o lead com
-- "on conflict (id_canal, id_contato) where motivo_estado is distinct from 'produto_trocado'", que funciona com a
-- regra antiga e com a nova). O motor antigo, sem essa condição, deixa de achar a regra depois desta migração.
-- Enquanto ela não roda, a troca de produto segue no modo antigo seguro (o lead passa para o agente novo com a
-- memória zerada).
-- Pode rodar mais de uma vez. Para desfazer: desfazer_022.sql.
-- =============================================================================

begin;

create unique index if not exists agentesia_leads_canal_contato_vivo
  on public.agentesia_leads (id_canal, id_contato)
  where motivo_estado is distinct from 'produto_trocado';

alter table public.agentesia_leads drop constraint if exists agentesia_leads_id_canal_id_contato_key;

commit;
