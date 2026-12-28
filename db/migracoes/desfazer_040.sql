-- Desfaz a 040 (webhooks). Esvazia as chaves no Vault e apaga os endereços, a fila e o histórico. O código segue
-- funcionando sem as tabelas; reinicie os dois serviços depois, para ele parar de procurar por elas.
begin;
set local lock_timeout = '3s';
do $$
declare r record;
begin
  if to_regclass('public.agentesia_webhooks') is not null then
    for r in select id_segredo from public.agentesia_webhooks where id_segredo is not null loop
      perform vault.update_secret(r.id_segredo, '');
    end loop;
  end if;
end $$;
drop table if exists public.agentesia_webhook_envios;
drop table if exists public.agentesia_webhooks;
drop table if exists public.agentesia_webhooks_acesso;
commit;
