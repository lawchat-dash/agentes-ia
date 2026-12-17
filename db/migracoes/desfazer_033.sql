-- Desfaz a 033 (grupo de alerta por conta). O grupo no WhatsApp continua existindo; só o vínculo some.
begin;
drop table if exists public.agentesia_grupo_alerta;
commit;
