-- Desfaz a 031 (agente com vários números). Os números extras deixam de ter agente (a IA para de responder neles).
begin;
drop trigger if exists agentesia_agentes_canal_unico on public.agentesia_agentes;
drop trigger if exists agentesia_agente_canais_unico on public.agentesia_agente_canais;
drop function if exists public.agentesia_agente_canais_unico();
drop view if exists public.agentesia_v_agente_canais;
drop table if exists public.agentesia_agente_canais;
commit;
