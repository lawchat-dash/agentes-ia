# Migração Kamilla Lacerda (n8n, cliente 49)

Atualizado em 22/12/2026 com os 3 fluxos dela, o grupo do WhatsApp e a ZapSign. Substitui o levantamento de 12/12.
Dono: ela está tendo muito resultado, **a migração tem de ser perfeita**. Plano Diamante. Agente por último.

- Escritório `bc93775f-2f35-4365-9446-072e0be416f7`; Helena `89fbff05-3a49-4238-9ddf-83a1ad8beade`; painel CRM `d971ce73-e153-43e9-a605-1ae765b6498b` (CRM AUX ACIDENTE).
- Número da IA (33) 99966-7869, **API oficial**: canal `1612e394-eab5-4ef4-96bf-46a63430595a`, Helena `d4ec9332-65c6-46c5-b64e-8c4fe9a65c52`. Operacional (33) 99733-4622.
- Já ligados: Helena, CRM e ZapSign. Equipe da Helena para a IA: já existe "🤖 Comercial IA" `9173f6d9-336b-4dfc-bf9e-c35aa775d95d`.
- Agente: **Regina** `7decaf88-3a53-4f91-a5d9-18874ca1297c`, criada em 22/12, pausada e sem número até a virada. 4.969 leads carregados; 146 assinados (115 do n8n, todos confirmados na ZapSign, e mais 31 achados na ZapSign ou no card).

## Números (22/12, 17h)

- 4.617 leads na tabela Oficial (maio em diante) + 367 na antiga, 16 nas duas. Memória: 90.968 linhas, 4.816 conversas.
- 96 contratos na etapa assinado + 21 com data de assinatura e IA desativada depois (+ 2 na tabela antiga): conferir um a um na ZapSign e no CRM.
- Uns 130 leads novos por semana. 111 leads no follow-up com conversa nos últimos 5 dias.
- 35 modelos aprovados na Meta, com textos próprios dela (a Dra. e a Isabelly criaram): usar no follow-up oficial, por etapa.

## O que ela tem de diferente (não perder)

1. **Pós-assinatura.** Pedido de 25 e 27/11: vídeo dela, DEPOIS o checklist de documentos, sem mandar o cliente para outro número. Quem não recebeu auxílio-doença deve receber outro vídeo.
   - No n8n só metade existe: o texto e o vídeo 1 saem, mas em 13 dos 15 contratos desde 25/11 o checklist chegou ANTES do vídeo; e todos recebem o mesmo vídeo (pelo menos 8 dos 15 disseram que não receberam auxílio-doença).
   - O segundo vídeo **nunca chegou**: a pasta do Drive tem 1.MOV (o que está no ar) e 2.MOV, mas o 2.MOV também pede laudo SABI e carta de concessão; é outra gravação do mesmo. No áudio de 27/11 ela diz que ainda ia mandar.
   - Sistema novo: ajuste no motor (`midia_pos_assinatura_sem_auxilio_doenca` na config da ZapSign; texto 30 s depois do vídeo).
2. **Honorários em dois áudios, nesta ordem:** `honorarios_segundaforma.ogg` (2:05) e `cobrancas.ogg` (1:06). Em 02/12 ela reclamou da ordem trocada. Juntar num áudio só.
3. **Valor: 6 salários de benefício** (mínimo 6 salários mínimos) + 30% dos atrasados + consulta de R$ 100/200/400 no êxito; recurso acrescenta 2 salários e 5%. Áudio e contrato da ZapSign (atualizado em 02/12) dizem isso. **O texto da IA no n8n ainda diz 4 salários em 12x**: a IA já escreveu isso a um lead depois da troca (final 8223).
4. **MEI/autônomo que já contribuiu** vai para análise manual da equipe (IA desliga e avisa), não desqualifica. Nunca contribuiu: desqualifica.
5. **AVC e infarto** desqualificam. Rural só com prova.
6. **Desqualificado** conversa: explica, pede nota de 1 a 5 e, com 5, manda o link do Google. No sistema novo o desqualificado fica calado (regra do dono, 10/12).
7. Contrato: modelo `d1593e72-e19d-477e-9aa4-41a0c1b1d438` com 4 documentos (contrato, procuração, renúncia, declaração de atrasados).
8. Outros pedidos dela no grupo: outra campanha no mesmo número (26/11, tratar à parte; tem CRM de BPC e de Salário-Maternidade) e aviso antes de acabar crédito (30/11).

## Mídias (copiadas em `.migracao_privada/kamilla/midias`)

| Parte | Arquivo |
|---|---|
| Vídeo inicial | video_inicialPTV.mp4 (5 s) |
| Como funciona | audio_como_funciona_aux_acidente.ogg |
| Honorários | honorarios_segundaforma.ogg + cobrancas.ogg, juntos |
| Como assinar | audio_como_funciona_assinatura.ogg + video_como_fazer_assinatura.mp4 (10,5 MB) |
| Depois da assinatura | pos_assinatura.mp4 (19,8 MB: comprimir abaixo de 16 MB) + checklist em texto |

Não usar: Honorarios, Honorarios2 e hon (antigos) e `audio_contrato_assinado.ogg` (manda para o número operacional; ela pediu para parar). Sem áudio de objeção: em texto.

## Ordem

1. Regina criada, pausada e **sem número** (vincular o número com o agente pausado grava nota em cada conversa).
2. Leads, etapas, contratos e conversas (pela Helena, com hora real). No máximo 2 conexões.
3. Métricas contra o painel antigo e a ZapSign, contrato por contrato.
4. Mídias, honorários em 6, regras acima, ZapSign, pós-assinatura, follow-up oficial (modelo com o canal da HELENA).
5. Contrato de teste, criado e apagado.
6. Virada: n8n desligado, o que entrou no meio, número vinculado, ativar, **ligar a função de contrato**, proteger os leads antigos do follow-up, responder quem espera.

## Falta dela / do dono

- Vídeo de quem não recebeu auxílio-doença (e se o checklist desse caso muda: hoje pede laudo SABI e carta de concessão).
- Corrigir já no n8n o texto de 4 para 6 salários (Closer), enquanto ele atende.
- Grupo de alerta: existe no n8n (`120363409474586639-group`); vincular só com ok.

## Virada (22/12, 20h16)

- n8n desligado pelo dono; última fala dele às 20h02. Entraram 2 leads novos e as mensagens do meio: 4.971 leads, iguais ao n8n mês a mês.
- Regina ativa no 7869, contrato e aviso de assinatura ligados, follow-up 1, 5, 22, 72 e 168 h com os modelos aprovados. 3.377 leads antigos protegidos.
- Teste do início ao fim com a configuração real e a IA simulada (sem OpenAI): abertura, passagem de etapas, áudios, contrato, vídeo + link (30 s), assinatura, vídeo + checklist (30 s), cards. Desqualificação e as 5 etapas do follow-up também.
- Contrato gerado de verdade com os dados do sistema (4 documentos sem campo vazio) e apagado. Cláusula 3 = o que a Regina fala.
- 149 assinados no painel: os 146 conferidos e mais três (finais 7791, 2124 e 5377) que as conversas exatas da Helena mostraram assinados e o n8n não marcou.
- 157.439 mensagens exatas da Helena no lugar das do n8n: nenhuma repetida, nenhum lead sem conversa.
- CEP mandado sem a palavra "CEP" e junto do CPF, sem a IA ter pedido, é ignorado de propósito: ela pede de novo.
- O follow-up não conhece feriado: toques podem cair em 25/12.
