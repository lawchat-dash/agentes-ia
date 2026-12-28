-- Desfaz a 038: apaga os relatórios em PDF, o histórico de envios e as imagens dos anúncios guardadas.
begin;
drop table if exists public.agentesia_relatorios_pdf_envios;
drop table if exists public.agentesia_relatorios_pdf_config;
drop table if exists public.agentesia_relatorios_pdf;
drop table if exists public.agentesia_criativos;
commit;
