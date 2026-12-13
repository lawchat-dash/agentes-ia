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
vezes cai no modelo. No oficial a cadência passa a ser pensada em duas fases (**feito em 13/12**: ativar ou "Ligar
com o padrão" num número oficial troca o toque de 24 h por 20 h, `padrao.para_numero_oficial`):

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

*(Substituído pela seção 5.2, versão 2: sem regra de nome; o cliente escolhe por etapa.)* Trocar o `modelo_oficial` único pela **busca por nome do n8n** (seção 1.1): na hora do toque, pedir à Helena os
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
| O que o escritório precisa ter | Nada | **Mensagens já aprovadas na Helena para este número**, escolhidas por etapa na aba Follow-up (pelo menos 2 por etapa para revezar). Sem regra de nome |

**Na ativação do produto num número oficial** (passo Follow-up): o mesmo cartão por etapa da aba Follow-up (seção
5.2), para o cliente já escolher as mensagens de cada etapa. Pode ativar sem escolher: os toques em que a IA escreve
(1 h e 20 h) já funcionam; os de mensagem aprovada ficam pendentes e o aviso aparece no Início e na aba até resolver.
Trocar o canal do agente (Z-API ↔ oficial) troca a cadência junto.

Na migração de um escritório oficial do n8n, as mensagens que hoje seguem o nome `[etapa]_..._lawchat` podem ser
**pré-marcadas** na etapa certa, uma vez só, para ninguém começar do zero. Depois disso vale só a escolha do cliente.

## 5.2 Plano completo (versão 2, 12/12, revisado pelo dono)

Mudanças em relação à versão 1: **sem regra de nome de modelo** (o cliente escolhe os modelos por etapa numa lista,
vendo o texto da mensagem, sem nome técnico da Helena), e o envio passa a **revezar os modelos** com regras contra
queda de qualidade e bloqueio do número.

### O que a Meta faz com modelos e números (documentação da Meta lida em 12/12)

| Regra | Como é | O que fazemos com isso |
|---|---|---|
| Qualidade **por modelo** | Verde / amarelo / vermelho / pendente, medida por denúncias e bloqueios de várias pessoas e **leitura baixa**, nos últimos 7 dias, pesando mais o recente | Revezar espalha o volume: nenhum modelo concentra as reações ruins |
| Pausa do modelo | No vermelho: 1ª vez pausado **3 h**, 2ª vez **6 h**, 3ª vez **desativado** de vez. Volta sozinho depois da pausa. Envio para modelo pausado é recusado (erro 132015), sem custo | Tirar da roleta na hora; avisar o cliente no 1º amarelo, antes de perder o modelo |
| Freio de modelo novo (pacing) | Modelo novo, despausado ou sem verde: a Meta segura as mensagens depois de um volume não informado e avalia as primeiras reações; ruim = pausa | Modelo novo entra na roleta com peso baixo até ficar verde |
| Número | Qualidade do número = bloqueios, denúncias, silenciados e arquivados dos últimos 7 dias. "Se o escritório manda sempre modelos que caem para baixa qualidade, o número pode ser atingido" | Disjuntor por número (abaixo) |
| Limite do portfólio | 250 → 2.000 → 10.000 → 100.000 → ilimitado pessoas por 24 h fora da janela, **somado entre todos os números do portfólio**. Sobe um degrau se usar metade do limite em 7 dias com boa qualidade | Número reserva no mesmo portfólio não dá "contingência": divide o mesmo limite e a mesma fama |
| Limite por pessoa (marketing) | A Meta segura modelos de marketing para quem **lê pouco** marketing e tem muita mensagem na caixa (sem número fixo). Erro 131049: esperar **24 h** antes de tentar de novo a mesma pessoa. Não afeta os outros leads | Nunca reenviar no mesmo dia; esse lead vai para "lead parado" (tarefa da equipe) |
| Modelo igual | Modelo com corpo e rodapé iguais a outro é rejeitado na criação | Textos sugeridos já vêm diferentes entre si |
| Boas práticas da Meta | Só para quem pediu contato, mensagem pessoal e útil, evitar muitas por dia, nada de mensagem genérica | Variáveis de nome e benefício; no máximo 1 modelo por lead por dia |

Rodízio não é regra da Meta: é conclusão nossa, porque qualidade, pausa e freio são medidos **por modelo**.

### A tela (Agente › Follow-up, só com canal oficial)

1. **Linha do tempo da cadência** no topo: 1 h e 20 h "a IA escreve"; 3 dias e 7 dias "mensagem aprovada pela Meta".
   O cliente muda os tempos, não o modo.
2. **Um cartão por etapa** (SDR, Closer, Contrato, Assinatura). Dentro, as mensagens escolhidas para aquela etapa,
   mostradas como **balão de WhatsApp** com o texto já com exemplo ("Oi Maria, conseguiu ver a análise do seu
   BPC?"), uma bolinha de saúde (verde, amarela, vermelha, pausada) e o tipo em português (Marketing / Aviso).
   Botão **Escolher mensagens**.
3. **Janela de escolha:** todas as mensagens aprovadas **deste número**, como balões, com caixa de marcar. Filtro
   "não usadas em nenhuma etapa". Em análise aparece cinza ("aguardando a Meta"); rejeitada não aparece. Nada de nome
   técnico. Uma mesma mensagem pode estar em mais de uma etapa.
4. **Aviso de rodízio** no cartão: com 1 mensagem, "Escolha pelo menos 2 para revezar e proteger o número"; com 3 ou
   mais, "Rodízio ativo".
5. **Como criar mensagens** (recolhível): passo a passo, textos sugeridos por etapa para copiar (já diferentes entre
   si, com `{{1}}` nome e `{{2}}` benefício) e o botão **Abrir na Helena**.
6. **Saúde do número** (faixa no fim): qualidade do número, limite de pessoas por dia, mensagens pausadas, e quando o
   disjuntor está ligado, o motivo e quando volta.
7. O mesmo selo de prontidão ("2 etapas sem mensagem") no passo da ativação, no Início e no Admin › Follow-up.

### Como o envio escolhe a mensagem (rodízio)

Para cada toque de modelo, entre as mensagens marcadas na etapa do lead:

1. **Tira** as que não estão aprovadas, as pausadas ou desativadas e as vermelhas.
2. **Tira** as que **este lead já recebeu** (nunca a mesma mensagem duas vezes para a mesma pessoa).
3. Entre as que sobram, pega **a menos usada no número nas últimas 24 h** (espalha o volume); empate → sorteio.
   Verde pesa mais que amarela; modelo novo (sem nota) pesa pouco até ganhar nota.
4. Sobrou nenhuma → usa uma marcada de outra etapa que o lead não recebeu → senão o toque fica `sem_mensagem`, a
   equipe é avisada e o cartão da etapa fica vermelho.

### Proteções do número (cadência segura)

| Proteção | Regra |
|---|---|
| Máximo de modelos por lead | 2 por ciclo (3 dias e 7 dias), e nunca 2 no mesmo dia. Quem nunca respondeu já recebe só os 2 toques livres (regra da OAB) e **nunca** recebe modelo |
| Erro 131049 | Não tenta de novo; o lead vira "lead parado" para a equipe |
| Espalhar no dia | Modelos saem distribuídos no horário do escritório (com folga entre envios), na hora em que o lead costuma responder, nunca todos às 8 h |
| Disjuntor do número | Se um modelo do número foi pausado, ou se mais de 30% dos modelos falharam nas últimas 24 h, os toques de modelo **marketing** do número param por 24 h (os de contrato/assinatura seguem) e o escritório recebe aviso |
| Teto do limite | Nunca passar de 80% do limite de pessoas por dia do portfólio; o resto espera o dia seguinte, Contrato/Assinatura primeiro |
| Botão de sair | Toda mensagem sugerida tem "Não quero mais receber": quem clica para de receber (melhor que bloquear, que derruba a nota) |

### Onde fica guardado

- Escolha do cliente: `agentesia_agentes.config.followup.oficial = {"por_etapa": {"sdr": ["id1","id2"], ...}}`.
  O `modelo_oficial` único de hoje vira reserva geral.
- **Tabela nova pequena `agentesia_modelos_oficiais`** (uma linha por mensagem aprovada por número): id na Helena,
  número, texto, tipo, situação, qualidade, pausada até, enviados e falhas em 24 h e 30 dias, lida em. É o que
  alimenta a roleta, a bolinha de saúde e o disjuntor. Atualizada pelo GET da Helena (a cada 10 min e no botão
  Atualizar) e pelo status de cada envio.
- `agentesia_followups`: `id_modelo`, `id_mensagem_externa`, `status_meta`, `erro_meta` (para "nunca repetir para o
  mesmo lead" e para a taxa de falha).
- `agentesia_canais`: `disjuntor_ate` e o motivo.

### Rotas

| Rota | O que faz |
|---|---|
| `GET /api/agentes/{id}/followup/mensagens-oficiais` | Mensagens do **número do agente** (filtra pelo `id_canal_helena`; a rota atual traz as da conta inteira e deixa escolher modelo de outro número), com texto de exemplo, tipo, situação e saúde |
| `PUT /api/agentes/{id}/followup` | Aceita `oficial.por_etapa`; só ids que vieram do GET; avisa etapa vazia ou com 1 só |
| `GET /api/agentes/{id}/followup/saude-numero` | Qualidade, limite, pausadas, disjuntor |

### Fases

| Fase | Entra |
|---|---|
| **1 (feita em 12/12)** | GET por número; cartões por etapa com escolha em balões; `config.followup.oficial`; rodízio passos 1, 2 e 4 (sem repetir para o lead, sorteio); cadência travada; 131049 sem reenvio; selo de prontidão |
| **2** | `agentesia_modelos_oficiais` com saúde; "menos usada" e peso por qualidade; disjuntor; espalhar no dia; status e erro da Meta por envio |
| **3** | Criar mensagem pela Helena a partir do texto sugerido; botões; janela grátis do anúncio; custo no Placar |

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
| `agentesia_modelos_oficiais` (nova, pequena) | Mensagens aprovadas por número com situação e saúde (seção 5.2) | Rodízio, bolinha de saúde e disjuntor |

Na migração de um escritório oficial do n8n, o que está em `followups` (tempos já feitos, adiado até) vira o passo
e o `agendado_para` em `agentesia_followups`, para o lead continuar de onde parou.

## Fontes

- Meta, preços da plataforma: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing
- Linha do tempo 2025-2026: https://blog.getmanifest.ai/whatsapp-business-api-updates-2026/
- Mudança de 01/10/2026: https://www.ycloud.com/blog/whatsapp-api-message-pricing-update-effective-october-1-2026
- Política de IA: https://respond.io/blog/whatsapp-general-purpose-chatbots-ban
- Preços em reais (terceiros): https://chatmaxima.com/pt-br/whatsapp-api-pricing/brazil/ ,
  https://www.socialhub.pro/blog/custo-api-oficial-whatsapp-pme-quanto-paga-simulacao/
