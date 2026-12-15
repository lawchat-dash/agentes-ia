-- Desfaz a 026 (integração Inlead). Apaga os links e os leads recebidos pela Inlead (os leads e conversas ficam).
begin;
drop table if exists public.agentesia_inlead_recebidos;
drop table if exists public.agentesia_inlead_links;
commit;
