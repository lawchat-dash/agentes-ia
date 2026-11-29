-- Desfaz a 022: volta o lead único por número e contato. Antes, junte ou apague os leads arquivados
-- (motivo_estado = 'produto_trocado') que repetem número e contato de um lead vivo, senão a regra não volta.
begin;
alter table public.agentesia_leads add constraint agentesia_leads_id_canal_id_contato_key unique (id_canal, id_contato);
drop index if exists public.agentesia_leads_canal_contato_vivo;
commit;
