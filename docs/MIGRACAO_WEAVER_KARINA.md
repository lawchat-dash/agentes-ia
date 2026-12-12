# Migração Weaver → sistema novo — Karina Guimarães (BPC Autismo)

12/12/2026. Levantamento só de leitura no projeto **AGENT WEAVER** (`iufswlfeceviybrbpbaq`). Segue o roteiro testado no
Gasparotto ([MIGRACAO_CLIENTES_ANTIGOS_OURO.md](MIGRACAO_CLIENTES_ANTIGOS_OURO.md), parte A); aqui só o que muda.

## 1. O cliente

| | Weaver | Sistema novo |
|---|---|---|
| Conta | `clientes.id_ulid = 7232ea53…` (= conta Helena), `sistemaia_contas.id = 350edc53…`, plano 3 | escritório `92826bb2…` **já existe** (sincronizado em 26/11), **vazio**: sem token, canal, agente, ZapSign, leads |
| Agente | **Elisa** (agentes.id 10), número **5531972084380**, conexão 10 | — |
| Produto | "BPC/LOAS Autismo, TDAH e TOD · Mídia" 1.0.0 | **BPC Autismo v2 (2.5.0)**, o mesmo da Emma (Elson) em produção |
| Leads | **475** (desde 23/09/2026) | — |
| Mensagens | **20.113** em `mensagens`, todas com hora: lead 8.478 · IA 4.977 · equipe 6.658 | — |
| Equipe | atende muito (Raquel, `*Raquel:*`, 1.926 áudios) | — |

## 2. Por que é mais fácil que o n8n

- **Conversa completa e limpa**: `mensagens` tem tudo, com hora e quem falou: `origem = gateway` (lead), `ai_agent`
  (IA), `plataforma` (equipe pela Helena). 99,6% ligadas ao lead (`id_conversa → conversas_agentes.id_lead`).
  Não precisa da `memoria` (LangChain, 18 mil linhas) nem adivinhar quem foi a equipe.
- **Mesma estrutura de etapas** (sdr, closer, contratos, assinatura, desqualificado, contratoassinado, iadesativada) e
  `lead.ia_ligada` dizendo se a equipe desligou a IA.
- **Helena igual à nossa**: as 7 etiquetas padrão já existem com os mesmos nomes; um painel de CRM (`ea1234b6…`) com as
  6 colunas já tipadas (SDR, COMERCIAL, CONTRATO, AGUARDANDO_ASSINATURA, CONTRATO_ASSINADO, DESQUALIFICADO).
- **Volume pequeno**: 475 leads cabem num lote de carga em bloco (alguns segundos).

## 3. De → para

| Weaver | Sistema novo |
|---|---|
| `lead.etapa_atual` sdr/closer/contratos/assinatura/desqualificado | mesma etapa do agente v2 |
| `contratoassinado` | contrato_assinado (encerrado) |
| `iadesativada` ou `ia_ligada = false` com conversa da equipe | pausado `desativada_pela_equipe` (IA + equipe) |
| `mensagens` gateway / ai_agent / plataforma | autor lead / ia / humano, `id_externo = weaver:<id>`, preso a turno fechado |
| mídia (`arquivo_url`, AUDIO/VIDEO/IMAGE) | `url_midia` + texto do marcador; transcrição quando o Weaver já tem ("[O atendente enviou um vídeo. O que é falado nele: …]") |
| card | **ler a coluna na Helena** (o `card.id_etapa` do Weaver ficou no SDR para 374 de 394: não acompanha o painel) |
| contrato | Helena (coluna Contrato Assinado) + ZapSign dela (`sistemaia_integracoes` provedor zapsign, ativo, com webhook) |
| `followups` (380) | não importa; na virada, agendar o 1º toque de quem estava na cadência (como no Gasparotto) |

**Decisões por lead** como no Gasparotto (etapa × coluna do card × ZapSign), em `.migracao_privada/` (fora do git).

## 4. Produto: v2 com os ajustes dela

Base = **BPC Autismo v2**. Trazer do prompt dela (comparação de 12/12):

- **Dados do escritório**: "Karina Guimarães Advocacia Previdenciária", CNPJ 62.938.474/0001-36, Av. Cula Mangabeira
  210, salas 901/903, Centro, Montes Claros/MG, CEP 39.401-696, e-mail escritorioadv1996@outlook.com, telefone
  (38) 99740-1040, site, avaliação Google `https://g.page/r/Ceqxf4yjaajgEBM/review`. Endereço: "atendimento online"
  primeiro, endereço só se insistir (igual ao v2).
- **Honorários**: 3 salários mínimos em até 6x + 30% dos atrasados; se o BPC não sair, não paga nada (conferir com o
  áudio `honorarios.ogg`).
- **Mídias** (bucket `agent-media/350edc53…/`): vídeo inicial, como funciona o BPC, honorários, assinatura (áudio e
  vídeo) e 9 objeções → casar com as partes do roteiro v2. O v2 tem áudios que ela não tem (grupo familiar, 3 de
  laudo): ficam em texto ou na voz pronta.
- **Regras**: as do v2 valem (as dela são versões antigas da mesma regra). Diferença real a confirmar com ela: o
  **teto de R$ 4.000 de renda total** (no v2 não existe; acima de R$ 1.000 por pessoa sem gasto comprovado desqualifica).
- Fora do prompt dela, errado ou proibido no v2: salário mínimo fixo R$ 1.621, oferecer videochamada, "imprimir o
  contrato", "já analisei o caso", "chances de aprovação".

## 5. Código a ajustar antes (vale para todo cliente Weaver)

As correções do Gasparotto olham o prefixo `n8n:` do `id_externo`. Para o Weaver:
1. Placar (defeitos) e "assinou na conversa": excluir também `weaver:` (generalizar para "mensagem importada").
2. Script de exportação Weaver → arquivo da carga em bloco (`carga_bloco_n8n.py` serve; só muda a leitura). Marca
   `origem.importado_de = 'weaver'` (o filtro "IA Weaver" do Placar já existe).
3. Simulação de memória com 3 leads reais antes de ligar.

## 6. Ordem

1. Onboarding da conta `92826bb2` (token Helena, canal 5531972084380, webhook, CRM no painel `ea1234b6`, ZapSign).
2. Produto v2 em **modo teste**, agente **Elisa**, dados e honorários dela, mídias casadas, 1 contrato de teste.
3. Ajustes de código (seção 5) com testes.
4. Exportar + carga em bloco (1 conexão, vigia) + conferência (contratos contra a Helena).
5. Virada: desligar a Elisa no Weaver (`agentes.ativo`/`ia_ligada`) → limpar duplicadas → ligar a Elisa nova → follow-up
   de quem estava na cadência → vigiar 2 h.

## 6b. Desligar a Karina no Weaver pelo banco (dono, 12/12)

Os fluxos do Weaver são **um só para todos os clientes** (webhook `wts-inbound-weaver`, follow-up de 1 em 1 min,
repescagem do CRM de 15 em 15 min). Não existe chave "desligar este cliente". O que vale (lido nos JSON e no banco):

| Chave | O que para | O que NÃO para |
|---|---|---|
| `agentes.status = 'pausado'` (é o que o botão "pausar" do front faz) | a Elisa responder | **nota "🤖 O agente de IA deste canal está pausado" no chat a cada mensagem do lead** (nó R1) e alerta; o follow-up (o envio confere só `agentes.ativo`) |
| `agentes.ativo = false` | follow-up no envio (E2) | o resto |
| `lead.ia_ligada = false` | a Elisa e o follow-up daquele lead, **sem nota** | lead novo nasce com `ia_ligada = true` |
| `followup_cadences.is_active = false` | cadência nova | o que já está na `followup_queue` |
| **Webhook do Weaver na Helena dela removido** | tudo (principal, "mensagem enviada", lead novo, notas) | ZapSign de contrato antigo (webhook próprio) |

**Por isso a ordem é:** banco do Weaver (eu, só as linhas dela) → webhook na Helena (dono) → ligar a Elisa nova.

SQL da virada no Weaver (`iufswlfeceviybrbpbaq`), tudo preso ao cliente `7232ea53…` / agente 10, numa transação:
```sql
begin;
-- 1. IA desligada nos leads dela, sem religar sozinha (sem nota: o motivo 'ia_desligada' só registra)
update lead set ia_ligada = false, reativar_em = null where id_cliente = '7232ea53-01f7-4e08-b5cc-20642c4de0e1';
-- 2. Follow-up: cancela a fila (118 pendentes em 12/12) e desliga a cadência do agente
update followup_queue set status = 'cancelled', updated_at = now() where id_agente = 10 and status in ('pending', 'processing');
update followup_cadences set is_active = false, updated_at = now() where id_agente = 10;
update followups set completed_at = now(), completion_reason = 'migrado_sistema_novo'
 where id_cliente = '7232ea53-01f7-4e08-b5cc-20642c4de0e1' and completed_at is null;
-- 3. Religar: nada na fila de reativação dela
update reativacao_fila set status = 'cancelado' where status = 'pendente'
   and id_lead::text in (select ulid::text from lead where id_cliente = '7232ea53-01f7-4e08-b5cc-20642c4de0e1');
-- 4. Repescagem do CRM não devolve card dela para a etapa antiga
update lead_etapa_historico set crm_atualizado = true where crm_atualizado = false
   and id_lead::text in (select ulid::text from lead where id_cliente = '7232ea53-01f7-4e08-b5cc-20642c4de0e1');
-- 5. Agente: ativo = false (corta o envio de follow-up) e pausado (corta a resposta)
update agentes set ativo = false, status = 'pausado', updated_at = now() where id = 10;
commit;
```
(Antes de rodar: conferir os valores dos enums `message_queue_status_enum` e do `status` da `reativacao_fila`, e
**exportar a carga antes do passo 1**: o `ia_ligada` de cada lead é o que diz "IA + equipe" na importação; depois do
passo 1 ficam todos `false`. Guardar a lista dos ligados para o "voltar atrás".)

Depois, o **dono remove na Helena dela a assinatura de webhook do Weaver** (a nossa, criada no onboarding, fica). Até
ele remover, o lead que escrever gera a nota "agente pausado" no chat; por isso o passo do banco e o da Helena vão juntos.

Não fazer: `clientes.status_cliente = 'inativo'` (não para o principal) nem apagar a `conexoes` 10 (vira alerta "canal
não cadastrado" a cada mensagem).

**Voltar atrás:** `agentes` ativo/ativo, `followup_cadences.is_active = true`, `lead.ia_ligada = true` só nos que
estavam ligados (guardar a lista antes) e recriar o webhook na Helena.

## 6c. A Elisa hoje × o v2 (análise de 12/12)

**Conversas reais (249 leads que a Elisa atendeu):** 55 qualificados (22%), 27 ouviram honorários, 12 contratos
enviados, **6 assinados (2,4%), todos depois que a equipe assumiu**. A equipe entrou em 75% dos leads e marcou reunião
com a Dra. Karina em 42%: é assim que o escritório fecha. Metade dos que somem some nas duas primeiras perguntas
("para quem é o benefício", "seu nome e o do seu filho").

| Defeito da Elisa | Quanto | v2 |
|---|---|---|
| Desqualificação errada (renda dentro do limite, "ela é normal", advogado antigo tratado como atual) | ≥ 10 de 26 (um virou contrato pela equipe) | melhor (faixas claras, confirmação antes de desqualificar) |
| Qualificou renda total > R$ 4.000 (contrato gerado e cancelado) | 3 | só com a regra dos R$ 4.000 escrita no prompt dela |
| Pergunta repetida / já respondida | ~60 leads (24%) | melhor (motor + "nunca refaça") |
| "Entendi" e a mesma frase de empatia em 65 leads | — | melhor |
| R$ 1.621 fixo, videochamada, "imprima e assine", "conseguimos ajudar sim" | 36 / 2 / 3 / 53 | melhor (proíbe) |
| Pergunta do lead ignorada (respondeu com o roteiro) | ~13% | melhor |
| "Atendimento todo online" para quem quer ir ao escritório | 27 | **não resolve**: escrever a regra dela (endereço de Montes Claros + equipe agenda com a Dra. Karina) |
| Resposta a robô/aviso do WhatsApp | 22 + 1 loop de 1.184 mensagens | o motor já trata resposta automática; conferir "Aguardando mensagem" |

**Simulação (14 leads reais passados no v2, em memória):** o v2 acolhe melhor, não promete, responde dúvida de renda e
laudo na hora. Mas mostrou **um defeito que vale para todos os clientes**: em vários turnos o v2 responde **sem a
próxima pergunta** ("Certo.", "Que bom que a Helena dorme bem.", "Vou te fazer uma pergunta… " sem a pergunta) e a
conversa trava — o mesmo do Flávio no Gasparotto (1 em 3). Suspeita: a trava de pergunta já respondida tira a pergunta
e nada entra no lugar. **Corrigir antes de ligar a Karina.** Outros achados: objeção de valor disparada sem o lead
falar de preço; sinal "cliente antigo" para quem disse "nunca procurei"; "pode falar que a casa foi cedida" (a IA não
deve orientar o que declarar ao INSS); assuntos de aposentadoria sem levar ao "outro benefício".
(Na simulação o endereço e a palavra "ADVOCACIA" vieram do agente usado como base; na conta dela entram os dados dela.)

**Ajustes da versão da Karina (além do teto de R$ 4.000):** quem quer ir ao escritório → endereço + equipe agenda;
abertura sem pedir dois nomes de uma vez; reconhecer as campanhas "NEGADO"/"EM ANÁLISE" na 1ª resposta.

## 7. Decisões (dono, 12/12)

- **Teto de R$ 4.000 de renda total da família: mantém** ("muito importante para ela"). Entra como ajuste no prompt do
  agente dela (SDR): renda por pessoa acima de R$ 810,50 e renda total até R$ 4.000 segue a regra de gastos/análise do
  v2; renda total acima de R$ 4.000 desqualifica. O resto das regras é o v2.
- **Áudios: voz própria** com os que ela gravou; as partes sem gravação (grupo familiar, laudo) ficam **em texto**.
- OAB, horário de atendimento e YouTube: campos opcionais em Ajustes; ficam em branco (a IA só usa se preenchidos).
