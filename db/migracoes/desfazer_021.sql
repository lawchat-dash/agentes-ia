-- Desfaz a 021: tira a escolha de voz por produto. O motor volta a usar só as gravações do escritório
-- (as partes novas de uma voz pronta deixam de entrar sozinhas e as partes "em texto" voltam a valer pela gravação).
-- Tira também os campos_prontos das partes do roteiro (o painel volta a pedir os honorários na Edição rápida).
begin;
drop table if exists public.agentesia_voz_do_produto;
alter table public.agentesia_roteiro_partes drop column if exists campos_prontos;
commit;
