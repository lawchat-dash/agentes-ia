# Nosso fluxo na API oficial do WhatsApp (ideia, 12/12/2026)

Rascunho de desenho: como o atendimento e, principalmente, o follow-up funcionariam num número da API oficial (Cloud
API da Meta, conectada pela Helena). Nada daqui está no código ainda, fora o que a seção 1 diz que já existe.

## 1. O que já temos hoje para número oficial

- `tipo_canal = "oficial"` no lead. O disparador de follow-up (`app/followup/servico.py`, ~linha 343) sabe que depois
  de 24 h sem mensagem do lead só sai **modelo aprovado**.
- **Um único** modelo por agente (`config.followup.modelo_oficial = {id_modelo, nome}`), usado em todo toque com a
  janela fechada. Sem ele o toque falha (`janela_fechada_sem_modelo`) e a equipe é avisada.
- A frase "se preferir que eu não mande mais mensagens..." não entra no modelo (texto fixo da Meta).

Ou seja: hoje o oficial "funciona", mas o follow-up depois de 24 h é sempre o mesmo texto, sem etapa, sem IA, sem
áudio, e cobrado como marketing.

### 1.1 Como o n8n (GERAL - Follow-up) já faz no oficial

O fluxo antigo resolve o oficial melhor que o nosso código em um ponto: **o modelo é escolhido por etapa e por tempo,
pelo nome, direto na Helena**.

| O que o n8n faz | Nosso código hoje |
|---|---|
| Cadência de 7 tempos: 1 h, 5 h, 24 h, 72 h, 7, 15 e 30 dias (contando da **última mensagem do lead**) | 4 toques contando da última resposta da IA |
| Canal oficial (todo canal que não é `zapi_whatsapp`): do toque de 24 h em diante é **sempre modelo** | Modelo só quando a janela fechou |
| Texto livre só até 23 h; se chegou em 23 h sem ter feito o de 5 h, pula direto para o modelo de 24 h | Mesmo corte, mas sem pular etapa |
| Busca na Helena (`GET /chat/v1/template`, `ApprovedOnly=true`, `ChannelId` do canal) pelo nome **`[etapa]_%_<tempo>_lawchat`**: `[sdr]_..._24horas_lawchat`, `[closer]_..._3dias_lawchat`, `[contrato]_..._7dias_lawchat`... Período de graça usa os do SDR | Um `id_modelo` fixo escolhido na aba |
| Vários aprovados com o mesmo padrão → **sorteia um** (rodízio natural, protege a nota do modelo) | Sempre o mesmo |
| Sem modelo com o nome → falha "template não cadastrado" e erro de cadastro para a equipe | `janela_fechada_sem_modelo` |
| Envia com `POST /chat/v1/session/{id}/message` `{templateId}` e grava o texto do modelo na memória da IA | Grava "[modelo aprovado: nome]" |
| Antes de enviar, pergunta à IA se o lead pediu para esperar e adia (1 h a 30 dias) | Já temos (`adiar_followup` no agente de follow-up) |

Consequência prática: **os escritórios migrados do n8n já têm modelos aprovados na Helena com esse padrão de nome.**
Se o nosso motor procurar pelo mesmo padrão, eles passam a funcionar no oficial sem cadastrar nada de novo.

## 2. Como a API oficial está hoje (dez/2026)

| Regra | Como é | Peso para nós |
|---|---|---|
| Cobrança | Por mensagem **entregue** (desde 01/07/2025). Mensagem do lead é grátis | Cada balão da IA conta |
| Janela de atendimento (24 h) | Abre a cada mensagem do lead e renova a cada nova mensagem. Dentro dela: texto livre, áudio, imagem | É onde a IA trabalha |
| Fora da janela | Só **modelo (template) aprovado**: marketing, utilidade ou autenticação | Follow-up de 72 h e 7 dias |
| Mensagens de serviço (resposta livre na janela) | **Desde 01/10/2026 são cobradas**: 1.000 grátis por número por mês, depois preço de utilidade | Novo custo do atendimento da IA |
| Utilidade dentro da janela | Também passou a ser cobrada em 01/10/2026 | — |
| Anúncio "Clique para o WhatsApp" | Se responder em 24 h, abre a **janela grátis (FEP)**: tudo grátis por 72 h (a página da Meta já fala em até 7 dias). Texto livre continua precisando da janela de 24 h aberta | A maioria dos nossos leads vem de anúncio |
| Preço Brasil (em reais desde 07/2026) | Marketing ≈ **R$ 0,32**; utilidade / autenticação / serviço ≈ **R$ 0,035** (tabela de 01/10/2026 citada por terceiros; conferir na Meta/Helena) | Marketing é ~9x mais caro |
| Classificação do modelo | A Meta decide a categoria. Modelo de "utilidade" com cara de venda vira marketing sozinho (desde 04/2025) | "Você parou de responder" = marketing |
| Limite por pessoa | A Meta segura modelos de marketing para quem já recebeu muitos (erro 131049), sem número público | Toque de marketing pode não chegar |
| Limite do portfólio | Pessoas diferentes contatadas fora da janela em 24 h: 250 → 2.000 → 10.000 → 100.000 → ilimitado, compartilhado entre os números do portfólio | Número novo começa travado |
| Qualidade | Bloqueio e denúncia derrubam a nota do modelo; modelo ruim é pausado | Toque insistente mata o modelo |
| Política de IA (15/01/2026) | Proibido assistente de IA "de uso geral". IA que atende os clientes da própria empresa é permitida | Nossa IA fica no assunto; ok |
| Brasil, 11/03/2026 | Cobrança por mensagem livre enviada por "provedores de IA" (assistente geral) | Conferir com a Helena que não nos enquadra |
| Usuário sem telefone | Desde 2026 a Meta manda um id por empresa (BSUID) e usernames; o telefone pode não vir | Nosso lead é chave por telefone |

## 3. O que muda no atendimento (fora o follow-up)

1. **Balões custam.** Hoje a IA quebra a resposta em vários balões. Passadas as 1.000 grátis do mês, cada um custa
   ~R$ 0,035. Uma conversa de 30 balões ≈ R$ 1,05 por lead. Barato perto do contrato, mas vale juntar balões curtos
   no número oficial (ex.: no máximo 3 por resposta) e mostrar o custo no Placar.
2. **Janela grátis do anúncio (FEP).** Lead de anúncio respondido em até 24 h: tudo grátis por 72 h. A IA já responde
   em segundos, então quase todo lead de anúncio cai aqui. Precisamos **guardar no lead** se veio de anúncio e quando
   a FEP fecha (a Helena/webhook traz a origem `referral`).
3. **Avisos à equipe por WhatsApp** saindo do número oficial precisam de modelo (utilidade) para quem não falou com o
   número nas últimas 24 h. Melhor mandar os avisos por outro número (não oficial) ou por modelo de utilidade próprio.
4. **Áudio do roteiro (`[[audio:]]`)** funciona dentro da janela. Modelo não aceita áudio no cabeçalho (só texto,
   imagem, vídeo, documento): fora da janela, áudio só depois que o lead responder.
5. **Lead sem telefone (BSUID):** o lead tem de aceitar o id da Meta como chave alternativa. Não é urgente, mas o
   banco precisa prever.
6. **"Digitando" e lido:** a Cloud API tem indicador de digitação junto da confirmação de leitura; o atraso humano que
   já usamos continua igual.

## 4. Follow-up na API oficial (o principal)

### 4.1 A ideia: gastar a janela inteira antes de precisar de modelo

A cadência de hoje (1 h, 24 h, 72 h, 7 dias) tem um toque **exatamente** na borda das 24 h: às vezes sai livre, às
vezes cai no modelo. No oficial a cadência passa a ser pensada em duas fases:

| Fase | Quando | Como sai | Custo |
|---|---|---|---|
| **A. Dentro da janela** | Toques até **23 h** depois da última mensagem do lead (ex.: 1 h e 20 h) | IA escreve livre, no tom do agente, com etapa e áudio, igual hoje | Serviço (~R$ 0,035) ou grátis (FEP / dentro das 1.000) |
| **B. Fora da janela** | 72 h e 7 dias | **Modelo aprovado** com variáveis e botões | Marketing (~R$ 0,32) ou utilidade (~R$ 0,035) conforme a etapa; grátis se a FEP ainda estiver aberta |

Cadência padrão proposta para o número oficial: **1 h → 20 h → 72 h → 7 dias**. Os dois primeiros com a IA livre; os
dois últimos com modelo.

Bônus da regra da OAB que já temos: **quem nunca respondeu recebe no máximo 2 toques** → no oficial os dois cabem na
janela (1 h e 20 h) e **nunca** gastam modelo de marketing. Só lead que já conversou chega na fase B.

Atenção: a janela conta da **última mensagem do lead**, não da última da IA (hoje a cadência conta da última
resposta da IA). Para o oficial, o disparador calcula "fecha em" = última mensagem do lead + 24 h e encaixa os toques
da fase A antes disso (com margem de 1 h).

### 4.2 Modelos por etapa (em vez de um só)

Trocar o `modelo_oficial` único pela **busca por nome do n8n** (seção 1.1): na hora do toque, pedir à Helena os
modelos aprovados do canal com o nome `[etapa]_%_<tempo>_lawchat` e sortear um. O `modelo_oficial` fixo de hoje vira
o reserva (quando não houver nenhum com o nome). Assim os migrados funcionam sem cadastro novo e os novos seguem a
mesma regra de nome. Conteúdo sugerido para cada um:

| Etapa | Toque 72 h | Toque 7 dias | Categoria esperada |
|---|---|---|---|
| SDR / Período de graça | "Oi {{1}}, conseguiu ver a análise do seu {{2}}?" + botões **Quero continuar** / **Não tenho interesse** | Retomada leve + mesmos botões | Marketing |
| Closer | Retomada da proposta | Último toque | Marketing |
| Contrato / Assinatura | "{{1}}, seu contrato do {{2}} está aguardando assinatura" + botão **Assinar** / **Tenho dúvida** | Lembrete final | **Utilidade** (ligado a um acordo já feito; ~9x mais barato) |

- Variáveis: `{{1}}` nome, `{{2}}` benefício (já temos os dois no lead).
- **Botões de resposta rápida** são o coração: clicar reabre a janela de 24 h e a IA volta a conversar livre. "Não
  tenho interesse" entra como **pedido para parar** (`lead_pediu_para_parar`), igual à frase hoje.
- O botão de parar também protege a nota do modelo (o lead clica em vez de bloquear/denunciar).
- Cadastro: o produto da biblioteca traz os textos sugeridos; o escritório só manda aprovar pela Helena (ou nós, pela
  API da Helena, se ela permitir criar modelo). O painel mostra o status de cada um: aprovado, em análise, rejeitado,
  **pausado por qualidade**.
- Se o modelo da etapa estiver pausado ou rejeitado: usa o modelo genérico do agente (o de hoje); sem nenhum, falha
  como hoje com aviso.

### 4.3 Regras novas no disparador

1. **Janela grátis do anúncio:** se a FEP está aberta, os toques fora da janela de 24 h saem de modelo **sem custo**;
   vale até trazer um toque de 48 h para dentro da FEP.
2. **Limite por pessoa (131049):** se a Meta recusar o modelo de marketing, não tentar de novo no mesmo dia; marcar
   `limite_meta` e seguir para o "lead parado" (tarefa da equipe).
3. **Limite do portfólio:** número novo (250 pessoas/24 h fora da janela) → fila com prioridade (Contrato/Assinatura
   antes de SDR) e o resto espera o dia seguinte.
4. **Custo no Placar:** cada toque grava a categoria cobrada (serviço, utilidade, marketing, grátis-FEP) para
   mostrarmos custo de follow-up por escritório (primeiro no Placar da IA, regra de métricas).
5. **Hora da pessoa (como no n8n).** Se o lead disse quando quer ser chamado ("amanhã à tarde", "depois do
   trabalho", "semana que vem"), o toque é adiado para essa hora (já temos: `adiar_followup`, 1 h a 30 dias). No
   oficial: se essa hora cai **dentro** da janela de 24 h, a IA escreve livre; se cai **fora**, sai o modelo da etapa
   (no n8n, o retorno pedido depois de 23 h pula direto para o modelo de 24 h). A cadência não reinicia: volta de onde
   parou. Ideia a mais: sem pedido de espera, mandar os modelos de 72 h e 7 dias no horário do dia em que o lead
   costuma responder (a hora da última mensagem dele), dentro do horário do escritório.
6. Tudo o que já existe continua: horário, intervalo mínimo, lead pausado, equipe falou, desqualificado, contrato
   assinado, pedido para parar, máximo de 4 toques, lead parado vira tarefa.

### 4.4 Custo estimado por lead (oficial, sem FEP)

| Caso | Toques | Custo do follow-up |
|---|---|---|
| Nunca respondeu | 2 livres na janela | ~R$ 0,07 (ou R$ 0 dentro das 1.000) |
| Conversou e sumiu no SDR/Closer | 2 livres + 2 marketing | ~R$ 0,71 |
| Sumiu na assinatura do contrato | 2 livres + 2 utilidade | ~R$ 0,14 |

Lead de anúncio respondido rápido (FEP): os dois primeiros toques fora da janela tendem a sair grátis.

## 5. O que precisaria ser feito (ordem sugerida)

1. Confirmar com a Helena: tipos de modelo e botões aceitos, se manda a origem do anúncio (`referral`) e o status da
   mensagem com a categoria cobrada, se dá para criar modelo pela API, e que não somos tratados como "provedor de IA".
2. Lead: guardar `ultima_msg_lead_em`, origem anúncio e `fep_ate`.
3. Follow-up: cadência do oficial (fase A até 23 h, fase B com modelo), **busca do modelo pelo nome
   `[etapa]_%_<tempo>_lawchat` com sorteio (igual ao n8n)** e o fixo como reserva, botão "não tenho interesse" =
   parar, tratar 131049 e limite do portfólio. Primeiro passo, pequeno e já útil: só a busca por nome.
4. Painel: aba Follow-up mostra as duas fases e o status de cada modelo; textos sugeridos vindos do produto.
5. Placar: custo por categoria; juntar balões no oficial.
6. Avisos à equipe fora do número oficial.
7. Testar num escritório com número oficial antes de liberar.

## 5.1 Regra central: o canal decide o modo (dono, 12/12)

O sistema reconhece sozinho pelo canal do agente (`agentesia_canais.tipo = 'oficial'`, que vem do tipo da Helena
`CLOUDAPI_WHATSAPP`). Ninguém escolhe "modo oficial" na mão.

| | Canal não oficial (Z-API) | Canal oficial (Cloud API) |
|---|---|---|
| Cadência padrão | A do produto (hoje 1 h, 24 h, 72 h, 7 dias) | **A do oficial**: 1 h e 20 h com a IA livre; 72 h e 7 dias com modelo |
| Toque fora da janela de 24 h | IA livre | **Só modelo aprovado** da etapa e do tempo |
| O que o escritório precisa ter | Nada | **Os modelos já criados e aprovados na Helena**, um conjunto por etapa (SDR, Closer, Contrato, Assinatura) e por tempo (3dias, 7dias...), com o nome `[etapa]_<texto>_<tempo>_lawchat` |

**Na ativação do produto num número oficial** (passo Follow-up):

1. O sistema consulta a Helena e mostra a lista de modelos que o follow-up vai usar, com ✅ aprovado, ⏳ em análise,
   ❌ rejeitado/pausado ou **faltando**.
2. Para os que faltam, mostra o texto sugerido do produto (com `{{1}}` nome e `{{2}}` benefício e os botões) e um
   botão "criar na Helena" (se a API da Helena permitir criar modelo; senão, "copiar texto" e o passo a passo).
3. Pode ativar mesmo com modelo faltando: os toques livres (1 h e 20 h) já funcionam; os de modelo ficam
   **pendentes** e o aviso "falta modelo aprovado" aparece no Início e na aba Follow-up até resolver.
4. Trocar o canal do agente (de Z-API para oficial ou o contrário) troca a cadência junto e refaz a conferência.

O mesmo vale na migração: escritório oficial do n8n já tem os modelos com esse nome, então a conferência sai toda ✅.

## 5.2 Plano completo: tela, dados e envio

### Como o cliente é separado

Pelo **canal do lead** (`agentesia_canais.tipo`, já lido no disparador como `lead["tipo_canal"]`). Um escritório com
um número Z-API e um oficial tem dois agentes (um por canal): cada um segue o seu modo. Nada novo no cadastro do
escritório; nenhum plano ou flag a ligar.

### A tela (Agente › Follow-up, só aparece com canal oficial)

A aba Follow-up ganha um bloco **"Número oficial"** no lugar do seletor único de hoje:

1. **Cadência travada em duas fases.** Os passos até 23 h ficam "IA escreve" (editáveis como hoje); os passos depois
   de 23 h ficam "Modelo aprovado" com um cadeado e a explicação curta ("Depois de 24 h sem o lead escrever, o
   WhatsApp só aceita modelo aprovado pela Meta"). O cliente pode mudar os tempos, não o modo.
2. **Instrução de como criar os modelos** (recolhível): o que é um modelo, a regra do nome
   `[etapa]_<texto>_<tempo>_lawchat`, os textos sugeridos do produto para copiar (com `{{1}}` nome e `{{2}}`
   benefício) e o botão **Abrir modelos na Helena** (login integrado que já existe, destino `/settings/chat/templates`).
3. **Grade etapa × tempo.** Linhas = etapas com follow-up (SDR, Closer, Contrato, Assinatura); colunas = os passos de
   modelo (ex.: 3 dias, 7 dias). Cada célula mostra quantos modelos estão marcados e abre a lista.
4. **Lista de modelos da célula** (vem do GET na Helena, **só do número deste agente**): nome, texto, situação
   (aprovado, em análise, rejeitado/pausado) e uma caixa de marcar. O cliente marca os que **podem** ser usados
   naquela etapa e tempo. Os que seguem o padrão de nome já chegam marcados. Só aprovado pode ser marcado; em
   análise aparece cinza com "aguardando a Meta".
5. **Botão Atualizar da Helena** (refaz o GET) e a data da última leitura.
6. **Selo de prontidão** no topo do bloco: "Pronto" (toda célula com pelo menos 1 aprovado), "Faltam 3 de 8" ou
   "Nenhum modelo". O mesmo selo aparece no passo Follow-up da ativação, no Início e no Admin › Follow-up.

### Onde fica guardado (sem tabela nova)

Em `agentesia_agentes.config.followup`, ao lado do que já existe:

```json
"oficial": {
  "modelos": {
    "sdr":    { "72": [{"id": "…", "nome": "[sdr]_retomada_3dias_lawchat"}], "168": [ … ] },
    "closer": { "72": [ … ], "168": [ … ] }
  },
  "lido_em": "2026-12-12T15:00:00-03:00"
}
```

A chave de dentro é o tempo do passo em horas. O `modelo_oficial` único de hoje fica como **reserva geral** (vale
para qualquer célula vazia), para não quebrar quem já escolheu.

### Rotas

| Rota | O que faz |
|---|---|
| `GET /api/agentes/{id}/followup/modelos-oficiais` | Lê da Helena os modelos **do canal do agente** (`ChannelId` = `id_canal_helena`), aprovados e em análise, e devolve cada um com a sugestão de etapa e tempo tirada do nome. Hoje a rota `/integracoes/helena/modelos-aprovados` traz os da conta inteira, sem filtrar o número: um modelo aprovado em outro número aparece como opção e falha no envio |
| `PUT /api/agentes/{id}/followup` | O mesmo de hoje, aceitando o bloco `oficial`. Valida: só id que veio do GET; avisa (não bloqueia) célula vazia |

### Na hora do envio

1. Passo depois de 23 h (ou janela fechada) num lead de canal oficial → pega a lista marcada de (etapa, tempo).
2. Confere na Helena (com cache de 10 min) quais ainda estão aprovados; sorteia um entre eles.
3. Lista vazia → tenta os do padrão de nome → tenta a reserva geral → senão o toque fica `falta_modelo`, a equipe é
   avisada e o selo vira vermelho.
4. Grava no `agentesia_followups` o modelo usado e o id da mensagem; o status da Meta (enviado, entregue, lido,
   falhou + código) chega pelo webhook e é gravado na mesma linha.

### Precisa de tudo? Ordem em fases

| Fase | Entra | Por quê |
|---|---|---|
| **1 (mínimo para migrar os 6 oficiais do n8n)** | GET por canal; grade com marcação e auto-marcação pelo nome; bloco `oficial` no config; envio por etapa e tempo com sorteio; cadência travada em duas fases; selo de prontidão | Com isso o oficial funciona igual ao n8n, com o cliente vendo e escolhendo |
| **2** | Colunas de status e erro da Meta em `agentesia_followups`; "saúde do modelo" na grade (taxa de falha dos últimos 30 dias por modelo); tratar 131049 | O n8n perde ~40% dos modelos sem saber por quê |
| **3** | Criar modelo pela API da Helena a partir do texto sugerido; botões de resposta rápida; janela grátis do anúncio; custo por categoria no Placar | Conforto e custo; depende do que a Helena expõe |

## 6. O que as tabelas mostram (12/12, só estrutura e contagens)

### Banco do n8n (projeto LAWChat)

- `canais_atendimento`: **10 canais oficiais ativos (`cloudapi_whatsapp`) em 6 contas**, contra 10 Z-API em 6 contas
  (mais 3 Instagram e 3 Messenger). O oficial já é metade dos números de WhatsApp do n8n.
- `followups`: uma linha por lead com uma coluna por tempo (`followup_1_hora` ... `followup_720_horas`), adiamento
  (`followup_adiado`, `adiado_em`, `proximo_followup_at`) e trava de envio (`envio_status`, `envio_etapa`).
- `followup_events`, últimos 30 dias:

| Tempo | Texto livre enviado (Z-API, ou oficial dentro da janela) | Modelo enviado (oficial) | Modelo com falha |
|---|---|---|---|
| 1 h | 1.508 | — | 19 |
| 5 h | 965 | — | 23 |
| 24 h | 214 | 326 | **277** |
| 72 h | 247 | 266 | **197** |
| 7 dias | 369 | 183 | **137** |
| 15 dias | 461 | 166 | 1 |
| 30 dias | 558 | 120 | — |

  **Quase metade dos modelos de 24 h, 72 h e 7 dias falha** (611 de 1.556), e a falha chega **sem texto de erro**: o
  status `FAILED` vem depois, da Meta, e o motivo (limite de marketing por pessoa, número sem WhatsApp, modelo
  pausado) se perde. "Template não cadastrado" foram só 4. Isso confirma as regras da seção 4.3: precisamos guardar o
  código de erro da Meta e tratar o limite de marketing (131049) em vez de só marcar como falha.
  (Os 15 e 30 dias quase não falham: provável que a Meta já tenha barrado antes quem ia falhar.)

### Banco do sistema novo (Lawchat - Projetos, `agentesia_*`)

- `agentesia_canais.tipo` já separa `oficial` / `nao_oficial`. Hoje **só há canais `nao_oficial`** (21 Z-API em 11
  escritórios): o oficial chega quando os 6 escritórios oficiais do n8n migrarem.
- `agentesia_leads` já tem `ultima_mensagem_lead_em` (é com ela que se calcula quando a janela fecha) e `origem`
  (preenchida em todos os leads; é de onde sai "veio de anúncio").
- `agentesia_followups` tem `passo`, `agendado_para`, `situacao`, `motivo`, `mensagens`, `tentativas`. Não guarda se
  saiu livre ou modelo, qual modelo, nem a categoria cobrada.

### O que mudaria nas tabelas (proposta, nada aplicado)

| Tabela | Mudança | Para quê |
|---|---|---|
| `agentesia_followups` | `tipo_envio` (`livre` / `modelo`), `modelo_nome`, `id_mensagem_externa` | Saber o que saiu e casar com o status da Meta |
| `agentesia_followups` | `status_meta` (`sent` / `delivered` / `read` / `failed`) e `erro_meta` (código + texto) | Não perder o motivo da falha (o buraco do n8n) |
| `agentesia_followups` | `categoria_cobrada` (`servico` / `utilidade` / `marketing` / `gratis_fep`) | Custo no Placar |
| `agentesia_leads` | `janela_gratis_ate` (FEP do anúncio) | Mandar modelo sem custo enquanto vale |
| `agentesia_canais` | `limite_meta` (250 / 2.000 / ...) e `qualidade` | Fila do limite do portfólio |
| Nenhuma tabela nova para os modelos | A lista vem da Helena na hora, pelo nome `[etapa]_%_<tempo>_lawchat` (como o n8n) | Sem cadastro duplicado |

Na migração de um escritório oficial do n8n, o que está em `followups` (tempos já feitos, adiado até) vira o passo
e o `agendado_para` em `agentesia_followups`, para o lead continuar de onde parou.

## Fontes

- Meta, preços da plataforma: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing
- Linha do tempo 2025-2026: https://blog.getmanifest.ai/whatsapp-business-api-updates-2026/
- Mudança de 01/10/2026: https://www.ycloud.com/blog/whatsapp-api-message-pricing-update-effective-october-1-2026
- Política de IA: https://respond.io/blog/whatsapp-general-purpose-chatbots-ban
- Preços em reais (terceiros): https://chatmaxima.com/pt-br/whatsapp-api-pricing/brazil/ ,
  https://www.socialhub.pro/blog/custo-api-oficial-whatsapp-pme-quanto-paga-simulacao/
