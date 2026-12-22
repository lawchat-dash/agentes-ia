-- Desfaz a 037 (volta a Z-API e apaga a configuração da Evolution; a chave no Vault fica órfã e pode ser apagada à mão).
begin;
alter table public.agentesia_zapi drop constraint if exists agentesia_zapi_provedor_ck;
alter table public.agentesia_zapi
  drop column if exists provedor, drop column if exists evolution_url, drop column if exists evolution_instancia,
  drop column if exists id_segredo_evolution, drop column if exists final_evolution, drop column if exists evolution_situacao,
  drop column if exists evolution_erro, drop column if exists evolution_testado_em;
commit;
