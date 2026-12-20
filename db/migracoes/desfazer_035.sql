-- Desfaz a 035: tira os índices (nenhum dado é perdido).
drop index if exists public.agentesia_followups_lead;
drop index if exists public.agentesia_acoes_presas;
drop index if exists public.agentesia_acoes_lead;
drop index if exists public.agentesia_chamadas_ia_data;
drop index if exists public.agentesia_eventos_data;
drop index if exists public.agentesia_mensagens_turno;
