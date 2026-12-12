-- Uso (psql): \set escritorio '<id do escritório>' e rode; troque o select por delete ... where id in (...) depois de conferir.
-- Mensagens que o webhook gravou ANTES da virada e que também vieram da memória do n8n (mesmo lead, mesmo texto):
-- a resposta do n8n (automacao) = a fala da IA importada; a mensagem do lead = a do lead importada.
-- Mensagem da equipe (humano) mandada direto pela Helena NÃO está na memória do n8n: fica.
with imp as (
  select l.id from agentesia_leads l
   where l.id_escritorio = :'escritorio' and l.origem->>'importado_de' = 'n8n')
select m.id, m.id_lead, m.autor, left(m.texto, 60) as texto
  from agentesia_mensagens m join imp on imp.id = m.id_lead
 where (m.id_externo is null or m.id_externo not like 'n8n:%')
   and m.autor in ('lead', 'automacao')
   and coalesce(btrim(m.texto), '') <> ''
   and exists (select 1 from agentesia_mensagens x
                where x.id_lead = m.id_lead and x.id_externo like 'n8n:%'
                  and x.autor = case m.autor when 'automacao' then 'ia' else 'lead' end
                  and btrim(x.texto) = btrim(m.texto))
