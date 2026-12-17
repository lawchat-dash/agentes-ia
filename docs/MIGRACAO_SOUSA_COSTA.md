# Migração Sousa & Costa (plano, 15/12)

Status: **em andamento (17/12).** Decisões do dono em 15/12 e 17/12.

## Fonte
- Supabase próprio "Sousa & Costa" (`mqkgzkzlysvwjjuwvxul`): `leads_dashboard` (todos os números; filtrar por `right(origin_number, 4)`), `followups`, `historico_agente_leads`.
- Memória: projeto `bwiyxxysirnsqvubnklv`, tabelas `sousaecosta8892/0506/6225/2025/1309`, `session_id` = número completo do lead.
- As tabelas `helena_*` (3,4 GB) são o monitor multi-cliente da ADV Mídia: **não migrar**.

## Números (todos API oficial Meta, confirmar o 1309)
| Número | Leads | Ativos | Memória dos ativos |
|---|---|---|---|
| 8892 | 5.165 | 2.066 | 23,9 mil linhas |
| 6225 | 4.190 | 1.721 | 21,8 mil |
| 2025 | 3.001 | 614 | 7,0 mil |
| 0506 | 4.294 | 218 | 3,9 mil |
| 1309 | 434 | 180 | 3,2 mil |
| 7400 | — | — | **não migra** (parado desde 08/2026) |

## Escopo
- Entra com memória: só leads ativos (fora `iadesativada` e `desqualificado`), de preferência com movimento nos últimos 60–90 dias (~1,5 mil, ~20 mil linhas).
- Entra só como registro (sem memória): IA desativada (~11,4 mil), desqualificados (780), ativos parados há mais de 90 dias, e os 121 assinados (com dados do contrato).
- Fora do escopo: resumo com nota de qualidade, AdvBox, transferência de departamento, envio do contrato em PDF.
- O webhook AdvBox do n8n (`contratoassinadosousaecosta`) continua no n8n (atende também os contratos feitos pela equipe).

## Um agente para vários números (feito, 17/12)
Migração 031: `agentesia_agente_canais` (números extras do agente; `id_canal` segue o principal) e a visão
`agentesia_v_agente_canais` (principal + extras). Um número, um agente (gatilho). O motor acha o agente pelo número
extra; o lead fica no número em que escreveu (resposta e follow-up saem por ele). Painel: passo "Número" do agente,
"Outros números deste agente". Follow-up oficial: a aba lista as mensagens aprovadas de todos os números (com o número);
no envio, só as aprovadas no número do lead.

## Conta e agente (17/12)
- Conta "Sousa & Costa Advogados Oficial" (aab4c8a8): Helena, CRM, etiquetas e 11 números sincronizados.
- Equipe da IA: **"Setor: Comercial"** (8d38cf64-ee41-4277-a212-a42b431ec8d6, padrão da conta), não a "🤖 Comercial IA".
- ZapSign com 3 assinantes: sem trabalho extra; o motor já acha o lead entre os assinantes (`assinatura.identificar_lead`).
- Do n8n (fluxos de 17/12 em `.migracao_privada/sousa/fluxos`): persona **Ana**; honorários **5 salários** (nunca menos que
  5 SM) **+ 30% dos atrasados**, **12x sem juros no boleto**, nada antecipado. Escritório: R. Rebelo Horta, 104, São José,
  Belo Horizonte/MG, CEP 31.275-190; CNPJ 44.326.345/0001-05; Eduardo Costa Oliveira (OAB/MG 150.650) e Pierre Luiz de
  Sousa (OAB/MG 201.389); Instagram sousaecostaadvogados; site sousaecostaadvogados.com. Atendimento 100% online;
  presencial só para quem é de BH e insiste.
- Mídias (storage público do Supabase deles, buckets `midia` e `Audios Gerais`): PTV.mp4 (vídeo inicial), Como Funciona o
  Auxilio Acidente.ogg, honorarios-5salarios.ogg, Realizar assinatura no PDF.ogg, Como assinar o Contrato Novo.mp4,
  audio_contrato_assinado.ogg, objecao_audio.ogg, enderecosemfalar.ogg, enderecocomquebradeobjecao.ogg,
  PedidoDocumento.mp4, Diversos-outros-beneficioss.jpeg.

## Carga
`scripts/exportar_carga_n8n.py --cliente 9001..9005` (1309, 0506, 2025, 6225, 8892; Supabase deles, separado pelo final
do `origin_number`) e `scripts/carga_bloco_n8n.py --numero <número>`. Conversa só dos ativos com movimento em 90 dias;
"encerramento" do n8n = desqualificado. Simulação do 1309 (17/12): 336 leads (467 linhas com telefone repetido), 197 com
conversa, 3.741 mensagens.

## Ordem
1. Construir e testar o agente multi-número.
2. Onboarding (Helena, CRM, ZapSign com 3 assinantes: cliente, Eduardo, Pierre — tratar só a assinatura do cliente).
3. Produto Auxílio-Acidente v2 com honorários de 5 salários + 30% do retroativo, 12x boleto; mensagem pós-assinatura com o número de clientes (31) 99065-4265 (canal sem IA).
4. Mensagens aprovadas da Meta por etapa em cada número.
5. Piloto no 1309 ou 0506 → depois 2025 → 6225 → 8892, uma virada por número (webhook + `followups` daquele número sem apto).

## Banco
Carga ~30–55 MB (até 2 conexões, pausas, vigia). Dia a dia: ~+16% de mensagens; turnos ~+80 MB/mês. Ativar limpeza dos turnos antigos antes.
