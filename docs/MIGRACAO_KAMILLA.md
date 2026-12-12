# Migração n8n → sistema novo — Kamilla Lacerda (Auxílio-Acidente)

12/12/2026. Levantamento só de leitura. É o **mesmo tipo do Gasparotto** (n8n, fluxo próprio): segue o roteiro testado
na parte A de [MIGRACAO_CLIENTES_ANTIGOS_OURO.md](MIGRACAO_CLIENTES_ANTIGOS_OURO.md). Aqui só o que é dela.

## 1. O que ela tem

| | n8n (LAWChat `qgkllziifgiydrcpdgyl`, cliente **49**) | Sistema novo |
|---|---|---|
| Conta | Helena `89fbff05…`, painel CRM `d971ce73…` | escritório `bc93775f…` **já existe, vazio** (sem token, canal, agente, leads) |
| Número da IA | **5533999667869** (operacional: 5533997334622, sem IA) | — |
| Leads | **4.411** em "Dashboard Oficial" (08/05 → hoje) + **367** no "Dashboard" antigo (26/02 → 08/05) | — |
| Etapas (Oficial) | sdr 2.590 · IA desativada 695 · desqualificado 618 · closer 152 · período de graça 145 · **contrato assinado 89** · contrato 79 · assinatura 43 | — |
| Memória | `kamillalacerdaadvocacia` (projeto `bwiyxxysirnsqvubnklv`): **87.916 mensagens, 4.610 conversas** | — |
| Follow-up | "Followup Oficial": 4.139, **103 com conversa nos últimos 5 dias** | — |
| Mídias | 2 buckets: `49 - KAMILLA RIBEIRO LACERDA` (10) e `kamilaribeirolacerda` (7) | — |
| ZapSign | **sem conta nem modelo no n8n** (contrato pela equipe?) | — |

Produto: **Auxílio-Acidente** (tem período de graça) → **Auxílio-Acidente v2**, como a Nayara do Gasparotto.

## 2. O que muda em relação ao Gasparotto

1. **Duas tabelas de leads** (a antiga até 08/05 e a "Oficial"): juntar, telefone decide (a Oficial vale mais).
2. **Mídias**: 17 arquivos com versões repetidas (4 de honorários: `Honorarios`, `Honorarios2`, `honorarios_segundaforma`,
   `hon`, mais `cobrancas`); **não há áudios de objeção**. Dois vídeos grandes: `pos_assinatura.mp4` 19,8 MB (acima do
   limite do WhatsApp, comprimir) e `video_como_fazer_assinatura.mp4` 10,5 MB. Qual de cada vale: pelo **prompt dela**.
3. **Contrato**: sem ZapSign no n8n. Contratos assinados (89 + 2) vêm do Dashboard, do card do CRM e da data; precisa
   saber se ela usa ZapSign para a IA nova gerar contrato.
4. Scripts: `migrar_n8n.py` / `exportar_carga_n8n.py` já são por cliente; falta a configuração do cliente 49 (tabelas,
   memória, número, painel, mídias) e ler as duas tabelas de Dashboard.

## 3. Ordem (o roteiro do Gasparotto)

**De dia, sem risco** (agente em modo teste, só o número da LawChat):
1. Onboarding da conta `bc93775f`: token Helena, canal 5533999667869, webhook, CRM no painel `d971ce73`, equipe 🤖
   Comercial IA, ZapSign (se houver), Ajustes com os dados do escritório tirados do prompt.
2. Auxílio-Acidente v2, agente com o nome do agente antigo dela, honorários conferidos no áudio, mídias casadas
   (transcrever os áudios), vídeos comprimidos, partes sem gravação em texto.
3. Decisões por lead: etapa × coluna do card × data de contrato (× ZapSign se houver); `ia_mais_humano` e a etapa em que
   a equipe entrou. Leads só do CRM como extras.
4. Carga em bloco (1 conexão, vigia de saúde e de conexões): primeiro os ~400 mais recentes, o resto depois.
5. Conferir: contratos contra o CRM dela, memória em ordem, `simular_memoria_importada.py` com 3 leads, Placar e tela
   inicial. Gerar 1 contrato de teste.

**Virada (à noite):**
6. Desligar os fluxos do n8n **só dela** (principal, follow-up, mensagem enviada).
7. Conferir que não entra mais `automacao` no número; limpar duplicadas (`duplicadas_n8n.sql`).
8. Ligar o agente; agendar o 1º follow-up de quem estava na cadência do n8n (103 recentes, só os ativos cuja última fala
   foi da IA); vigiar 2 h lendo as conversas reais.
9. Equipes da Helena: **não mover em massa** (só lead novo e quem a IA voltar a atender vão para a 🤖 Comercial IA).

## 4. Preciso de você

- **O prompt dela no n8n** (o fluxo próprio do cliente 49 não está nas pastas): nome do agente, honorários, regras e
  qual mídia vai em cada passo. Exportar o fluxo ou colar o prompt, como no Gasparotto.
- **ZapSign**: ela usa? Se sim, token e modelo do contrato.
- Quando fazer a virada.
