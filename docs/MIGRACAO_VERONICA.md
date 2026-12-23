# Migração Veronica Meira Almeida (n8n, cliente 16)

Levantado em 23/12/2026 (fluxos, banco do n8n, memória, mídias ouvidas no computador). Plano Diamante. Mesmo padrão da Kamilla; agente por último. Dados carregados em 23/12 (ver "Feito").

- Escritório `0fe7942d-8dfb-4631-88c0-ad9afcba8c8b`; Helena `7428e7b8-d27c-450f-9f96-ac6bf94dc889`; painel CRM `3d31740a-c647-45b6-bcea-70b844495e58`.
- Número da IA (71) 99608-0051, **Z-API (não oficial)**, canal Helena `ada34b86-ce7e-45f2-9820-a09374342aab`: follow-up em texto livre, sem modelo da Meta. Operacional (74) 99989-5996.
- Ligados em 23/12, 9h25: Helena e CRM. **Falta a ZapSign** (modelo `96e68ea5-0a6b-4029-bbfd-1812d733ba75`).
- Agente: Laura, "Meira Almeida Advocacia". O nome do arquivo diz 15, mas as tabelas são **16** (15 é outro cliente).

## O que importar

| Origem | O que é | Quanto | Vai? |
|---|---|---|---|
| "16 - Veronica Dashboard" | leads, etapa e datas | 2.276 linhas, 2.272 números (4 repetidos) | sim |
| Dashboard: contrato_assinado_at | contratos assinados | 173 (167 na etapa + 6 fora) | sim, os 6 conferidos na ZapSign |
| Dashboard: resumo_do_contrato, nome do contrato | ficha | 168 e 271 | sim |
| `veronicameira` (projeto da memória) | conversa da IA | 73.018 linhas, 2.275 conversas | só para completar; a conversa vem da Helena, com hora exata |
| "16 - Veronica Followup" | passos do follow-up | 2.033 (1.000 aptos) | só como histórico: ninguém antigo recebe follow-up novo |
| Notificações (289) e cliente_logs_erros (1.196) | avisos e erros do n8n | | não |
| Bucket "16 - Veronica" | 11 mídias | copiadas em `.migracao_privada/veronica/midias` | sim |

Etapas: 1.163 triagem, 268 Closer, 106 contrato, 71 assinatura, 167 assinado, 375 desqualificado, 17 período de graça, 109 IA desativada.
Seis têm data de assinatura e estão fora da etapa "assinado" (4 gravadas em lote em 16/03, uma em 29/04 e uma em 04/05; finais 4395, 4340, 9439, 1278, 8386, 3564): conferir na ZapSign antes de contar.
Um lead com número de fora do Brasil (44…) e um com 12 dígitos: levar como estão.

## O que ela tem de diferente

1. **Depois da assinatura são três peças, nesta ordem:** vídeo `3depoisdefecharcontrato` (43 s) → texto "Acabamos de confirmar a assinatura do seu contrato 🎉…" → áudio `contratoassinado.ogg` (57 s, manda para o número operacional). O sistema hoje manda uma mídia e o texto: ajuste feito no motor em 23/12 (`midia_depois_da_confirmacao` na config da ZapSign), com teste.
2. **Objeções com mídia própria:** golpe (áudio), presencial (áudio), "quem são vocês" (vídeo 79 s, 15,3 MB), "por que vocês" (vídeo 39 s).
   Golpe e presencial entram nas partes "Medo de golpe" e "Distância", que já existem. Os dois vídeos entraram pelo link nas objeções dela, sem mexer no motor.
3. **Honorários:** 4 salários do benefício, nunca abaixo do mínimo, em até 12x no boleto, no final; atrasados 70% cliente e 30% escritório. Áudio e texto iguais; falta comparar com o contrato da ZapSign.
4. **MEI:** não desqualifica direto na triagem; olha a carteira na data do acidente e o período de graça. O supervisor do n8n desqualifica MEI e autônomo sempre: o próprio fluxo dela se contradiz.
5. **Envio do contrato:** áudio, texto, link, vídeo de como assinar. O áudio oferece imprimir e assinar à mão: quem pede PDF vai para a equipe.
6. Conflitos entre áudio e regra: o áudio de "presencial" oferece videochamada, e a IA não oferece.
7. Desqualificado no n8n conversa e pede nota com link do Google; no sistema novo fica calado (regra do dono).
8. Etiquetas dela por motivo (CLT, tem advogado, servidor, aposentado, auxílio-doença, documento médico, período de graça, seguro-desemprego).
9. Grupo de alerta que já existe: `120363425176385785-group` (vincular só com ok do dono).

## Ordem

1. ZapSign ligada e honorários conferidos no modelo.
2. Laura criada pausada e sem número.
3. Carga dos leads, etapas, datas, contratos e conversas (no máximo 2 conexões); números comparados mês a mês com o n8n.
4. Mídias, objeções, regras, pós-assinatura (ajuste no motor com teste).
5. Teste de ponta a ponta sem GPT e contrato de teste criado e apagado.
6. Virada: dono desliga no n8n atendimento, contrato **e follow-up**; carga do que entrou depois; antigos protegidos do follow-up; quem estava sem resposta entra com o turno vazio.
7. Conferência na manhã seguinte.

## Feito em 23/12

- Laura `3e09b0d9-cf6a-4204-ae31-97d566eb0dba`, pausada e sem número; produto `6d6be793-9049-4e82-8aef-d8a0072cbb5a`; honorários de 4 salários, 7 mídias do roteiro, 20 objeções.
- 2.270 leads, iguais ao n8n mês a mês (fora 2 números de teste da LawChat). Nenhum follow-up criado.
- Conversas exatas da Helena. **Atenção:** até novembro o n8n mandava pela Z-API, e a Helena marca a fala da IA como GATEWAY, igual ao celular da equipe. A separação foi feita pelo texto guardado na memória do n8n (53.323 falas) e pela proximidade das mídias.
- 174 assinados no sistema. Pela conversa há mais 8 (finais 0815, 5443, 7947, 8300, 0560, 3564, 9368, 4018); os 5 primeiros também têm card em "Contrato Assinado". Sem a confirmação na conversa: 1278, 4395, 4340, 7161, 7749, 4028. O 9439 tem data no n8n e nenhuma confirmação. Decidir pela ZapSign.

## Falta

ZapSign ligada (modelo, 15 campos, texto e três peças do pós-assinatura, contrato de teste), follow-up, teste do início ao fim, virada.
