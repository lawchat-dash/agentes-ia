# Tutoriais dos primeiros passos (base para vídeos e motions)

Este texto acompanha a linha **Painel Inicial › Primeiros passos**, a lista que se marca sozinha quando o escritório entra
pela primeira vez. A ordem é a mesma da tela. O texto de cada passo na tela vem de `app/gestao/primeiros_passos.py`
(`GUIA`): se mudar lá, mude aqui também.

A linha completa:

| # | Passo | Tempo médio | Depende de |
|---|-------|-------------|------------|
| 1 | Conta liberada para a IA | feito pela equipe LawChat | contrato assinado |
| 2 | Conectando o WhatsApp | 2 min | — |
| 3 | Criando o CRM | 5 min | — |
| 4 | Áudios do agente (roteiro gravado ou voz pronta) | 5 min | só nos planos com áudio |
| 5 | Dados do escritório | 2 min | — |
| 6 | Primeiro agente ativo | 10 min | passos 2 a 5 (recomendado) |
| 7 | Follow-up ligado | 2 min | passo 6 |

Nos planos sem áudio, o passo dos áudios não aparece e a linha tem 6 passos.

**Como a tela se comporta**

- O passo a fazer agora fica em verde e leva o selo **AGORA**.
- O passo aberto mostra três blocos: para que serve, **Como fazer** (numerado) e **Ao concluir**.
- Clicar no título de outro passo abre esse passo.
- Um traço liga os números e fica verde até onde já está pronto.
- Passos com dependência mostram o aviso **"Antes, conclua o passo N"**.
- O follow-up fica travado com o selo **"Depois do passo N"** até existir um agente ligado.
- Quando tudo fica pronto, aparece a tela **"Tudo pronto!"** com confete.

**Vocabulário da tela.** A plataforma de atendimento aparece sempre como **LawChat** ou **Central de Atendimento**.
O menu do topo tem **Painel Inicial**, **Atendimento**, **CRM**, **Relatórios**, **Apps** e **Ajustes**.

---

## 1. Conectando o WhatsApp

**Para que serve.** O agente conversa com os leads pelo número de WhatsApp do escritório. Sem número conectado, não há
por onde a IA receber nem responder mensagens.

**Passo a passo**

1. No **Painel Inicial**, no cartão **Primeiros passos**, clique em **Conectar o número**.
   O mesmo caminho pelo menu: **Ajustes › Conta › Canais de atendimento**.
2. A tela **Canais de atendimento** abre dentro do painel. Adicione o canal de WhatsApp. Vai aparecer um QR code.
3. No celular do escritório, abra o WhatsApp e vá em **Aparelhos conectados › Conectar um aparelho**. Aponte a câmera
   para o QR code.
4. Espere o número aparecer como conectado. Volte ao **Painel Inicial**: o passo se marca sozinho com "N número(s)
   conectado(s)".

**O que o cliente vê ao terminar.** O passo 2 fica com um check verde e o selo **Pronto**. O passo seguinte (Criar o CRM)
ganha o selo **AGORA**.

**Erros comuns e como resolver**

| O que aparece | Por que | O que fazer |
|---|---|---|
| "Não deu para abrir Canais de atendimento: o seu e-mail ainda não é usuário do atendimento desta conta" | O e-mail que entrou no painel não está cadastrado como usuário da Central de Atendimento | Quem administra a conta cadastra o e-mail em **Ajustes › Usuários**, ou fale com a equipe LawChat |
| O QR code expira antes de ler | O QR code muda a cada poucos segundos | Peça um novo QR code e leia na hora |
| Na ativação: "Nenhum número de WhatsApp encontrado" | O número ainda não foi conectado, ou caiu | Clique em **Conectar um número** (abre Canais numa aba nova), conecte e volte para clicar em **Tentar de novo** |
| O número aparece como "desconectado no WhatsApp" em Integrações | O celular saiu do WhatsApp Web ou ficou sem internet | Leia o QR code de novo em Canais de atendimento |

**Dica.** Prefira um número novo ou usado só pela IA. Num número com muitas conversas antigas em andamento, a IA pode se
confundir com o histórico.

**Cenas para o motion**

1. Abertura com o Painel Inicial. Zoom no cartão "Primeiros passos" e no passo 2 com o selo AGORA pulsando.
2. Cursor clica em "Conectar o número". Transição para Canais de atendimento.
3. Tela dividida: à esquerda o QR code, à direita um celular com WhatsApp › Aparelhos conectados.
4. O celular "lê" o QR code (feixe de luz) e o número aparece como conectado.
5. Volta ao Painel Inicial: o passo 2 vira check verde (animação de mola) e o traço da linha fica verde até o passo 3.
6. Fecha com a frase "Pronto: a IA já tem por onde falar com os seus leads."

---

## 2. Criando o CRM

**Para que serve.** O CRM é o quadro onde cada lead vira um cartão. A IA move o cartão sozinha de coluna em coluna, do
primeiro contato ao contrato assinado. Assim o escritório vê em que fase está cada lead, sem anotar nada.

**As 6 colunas sugeridas** (pode usar outros nomes; o que importa é marcar qual é qual):

| # | Coluna sugerida | Quando o lead vai para lá |
|---|-----------------|---------------------------|
| 1 | 📞 SDR | Quando o lead chega (primeiro contato). É a única obrigatória |
| 2 | 🛒 Comercial | Quando o lead é qualificado (tem direito e está pronto para fechar) |
| 3 | 📄 Contrato em Elaboração | Quando a IA está juntando os dados e gerando o contrato |
| 4 | ✍️ Aguardando Assinatura | Quando o link de assinatura é enviado |
| 5 | ✅ Contrato Assinado | Quando a assinatura é confirmada |
| 6 | ❌ Desqualificado | Quando o lead não tem direito ou desistiu |

**Passo a passo**

1. No **Painel Inicial**, no passo **Criar o CRM**, clique em **Criar o CRM**. Abre o pop-up "Criar o CRM" com as 6
   colunas e o quadro **"Como fazer, em 4 passos"**.
2. Clique em **Abrir o CRM**. O CRM abre na mesma tela; também dá para chegar pelo menu do topo, em **CRM**.
3. Crie um painel novo (por exemplo, "Atendimento IA") e adicione as 6 colunas, nesta ordem.
4. Volte ao **Painel Inicial**, abra o passo de novo e clique em **Já criei o CRM**.
5. Abre "Ligar as etapas da IA ao seu CRM":
   - Em **Painel**, confira se é o painel que você criou. O painel com mais colunas parecidas já vem escolhido.
   - Para cada momento do atendimento, confira a **Coluna no seu CRM**. Já vem sugerido pelo nome.
   - Selo verde "Combina com a etapa": está certo.
   - Selo laranja "O nome é diferente da etapa": confira.
   - Não tem alguma coluna? Escolha **🚫 Não uso esta etapa**. A SDR não pode ficar sem coluna.
6. Clique em **Salvar etapas**.

**O que o cliente vê ao terminar.** O aviso "Etapas do CRM salvas. A IA já move os leads por elas." O passo 3 fica
**Pronto**, com o resumo "painel X com as 6 etapas marcadas" e o link **Alterar** para trocar depois.

**Erros comuns e como resolver**

| O que aparece | O que fazer |
|---|---|
| "Ainda não achamos nenhum painel no seu CRM" | O painel ainda não foi criado, ou foi criado em outra conta. Crie o painel em **Abrir o CRM** e clique em **Já criei o CRM** de novo |
| Botão **Salvar etapas** apagado | Falta marcar alguma etapa (o aviso diz quantas). Escolha a coluna ou "Não uso esta etapa" |
| "Cada etapa precisa de uma coluna diferente" | Duas etapas apontam para a mesma coluna. Troque uma delas |
| Criou a coluna depois de abrir o pop-up | Clique em **Ler de novo** ao lado do painel |

**Cenas para o motion**

1. Um quadro em branco. As 6 colunas surgem da esquerda para a direita, cada uma com o seu emoji.
2. Um cartão "Lead novo" cai na coluna SDR e desliza sozinho até "Contrato Assinado", com um ✓ no fim.
3. Corte para o pop-up "Ligar as etapas da IA ao seu CRM": os selects se preenchem sozinhos (sugestão pelo nome) e os
   selos ficam verdes um a um.
4. Clique em "Salvar etapas". Toast de sucesso. O passo 3 vira check.
5. Frase final: "A IA organiza o seu CRM sozinha."

---

## 3. Áudios do agente (roteiro gravado ou voz pronta)

Este passo só aparece nos planos com áudio (Ouro para cima) e nos produtos que usam áudio.

**Para que serve.** Áudios em cada parte da conversa (boas-vindas, explicação do benefício, honorários, contrato) deixam o
atendimento mais humano e passam confiança ao lead.

**A regra mais importante: é um ou outro.**

- **Voz pronta (IA):** todos os áudios já vêm gravados por uma voz pronta. É só ouvir e escolher a voz. Não precisa gravar
  nada.
- **Voz própria:** a equipe do escritório grava cada parte do roteiro com a própria voz.
- Não dá para misturar. Ou todos os áudios são da voz pronta, ou todos da sua voz.

**Passo a passo (voz pronta)**

1. No **Painel Inicial**, no passo **Áudios do agente**, clique em **Escolher os áudios**.
   Outros caminhos: o menu **Apps › Roteiros de gravação**, ou o passo 1 (Identidade) da ativação, no cartão
   **Áudios do agente**.
2. Escolha o produto (benefício). Abre o pop-up **"Áudios do agente · {produto}"**.
3. Na aba **Áudios prontos (IA)**, ouça as vozes e clique em **Usar a voz {Nome}**.
4. Marque o aceite e confirme. O cartão do benefício passa a mostrar o selo **Voz {nome}**.

**Passo a passo (voz própria)**

1. Mesmo caminho até o pop-up. Abra a aba **Gravar com a minha voz** e clique em **Usar a minha voz**. Os áudios da IA
   saem todos.
2. Em **Materiais principais**, grave cada parte:
   - **Gravar**: grava pelo microfone.
   - **Parar** e depois **Enviar**: termina e salva.
   - **Enviar arquivo**: sobe um áudio pronto.
   - **Gravar de novo**: refaz uma parte.
3. A parte **Quebra de objeção** é opcional.
4. Quando todos os materiais principais estiverem gravados, o passo se marca sozinho.

**O que o cliente vê ao terminar.** O passo fica **Pronto** com "roteiro de {produto} gravado". Se só houver esse produto
com áudio, o passo **Primeiro agente ativo** passa a levar direto à ativação dele (**Ativar o agente** ou
**Continuar a ativação**).

**Erros comuns e como resolver**

| Situação | O que fazer |
|---|---|
| O microfone não grava | Permita o microfone no navegador (ícone de cadeado ao lado do endereço) e clique em **Gravar** de novo |
| Gravou só parte do roteiro | O passo só fica pronto com todos os **materiais principais**. Objeções não contam |
| Quer trocar de voz pronta para voz própria (ou o contrário) | Abra o pop-up de novo e troque. A troca vale para todos os áudios do produto |
| Na ativação: "Áudio de objeções não encontrado" | Escolha **Gravar agora** ou **Sim, usar em texto** (a objeção segue escrita) |

**Cenas para o motion**

1. Duas portas lado a lado: "Voz pronta" (ícone de onda sonora com brilho) e "Minha voz" (ícone de microfone).
2. Porta 1: um player toca três vozes em sequência e o cursor clica em "Usar a voz…". Todos os cartões de áudio acendem
   juntos.
3. Porta 2: o microfone grava uma parte, a onda sonora anima e um check aparece na parte gravada.
4. Um cartão "misturar?" aparece riscado: "Um ou outro, nunca os dois."
5. Fecha no Painel Inicial com o passo marcado.

---

## 4. Dados do escritório

**Para que serve.** Nome, endereço, CNPJ, site e redes do escritório entram em todos os agentes. O lead confia mais quando
o agente sabe responder "onde fica o escritório?" ou "qual é o CNPJ?". Você preenche uma vez só, e todo agente novo já
nasce com esses dados.

**Passo a passo**

1. No **Painel Inicial**, no passo **Dados do escritório**, clique em **Preencher dados**.
   Pelo menu: **Ajustes › Dados do escritório**.
2. Abre o pop-up **"Dados do escritório"**. Preencha pelo menos o **nome do escritório**. Os outros campos ajudam o
   agente a tirar dúvidas: endereço, CNPJ, site, Instagram e outros.
3. Clique em **Salvar dados**. Para preencher mais tarde, clique em **Depois**.

**O que o cliente vê ao terminar.** O passo fica **Pronto** com "{nome}: valem para todos os agentes", e ganha o link
**Editar**. Na ativação, o **Preenchimento rápido** do passo Conteúdo já vem com esses dados.

**Erros comuns e como resolver**

| O que aparece | O que fazer |
|---|---|
| Botão **Salvar dados** apagado | O nome do escritório está vazio. Preencha o nome |
| CNPJ recusado | O CNPJ tem dígito errado, ou é o do exemplo. Confira os números |
| Mudou um dado e o agente ainda fala o antigo | Os dados entram no agente na ativação. Para um agente já ativo, abra **Editar**, confira o Preenchimento rápido e clique em **Confirmar e salvar** |

**Cenas para o motion**

1. Um cartão de visita do escritório se monta campo a campo: nome, endereço, CNPJ, site.
2. O cartão se duplica e voa para dentro de três ícones de agente ("vale para todos").
3. Um balão de WhatsApp: o lead pergunta "Vocês têm CNPJ?" e o agente responde com o número certo.
4. Volta ao passo marcado como Pronto.

---

## 5. Primeiro agente ativo

**Para que serve.** O agente é quem responde os leads por você, a qualquer hora. Ele faz a triagem, explica o serviço,
responde às objeções, junta os dados, gera o contrato e acompanha a assinatura.

**Antes de começar.** O passo mostra **"Antes, conclua os passos…"** enquanto faltar WhatsApp, CRM, dados ou áudios. Dá
para começar mesmo assim, mas o agente só atende bem com eles prontos.

**Passo a passo**

1. No **Painel Inicial**, no passo **Ativar o agente**, clique em **Abrir a Biblioteca**. Pelo menu: **Apps › Biblioteca**.
2. Na **Biblioteca de Produtos**, escolha o produto (ex.: BPC/LOAS, Auxílio-Acidente) e clique em **Ver e ativar**.
3. Na tela do produto, veja **Como o atendimento funciona** (as etapas, da triagem à assinatura) e clique em
   **Ativar produto**.
4. A ativação tem 6 passos, mostrados no topo:

   1. **Identidade**:
      - Escolha o **Nome do agente**. É só uma etiqueta interna; o lead não vê.
      - Os números de WhatsApp aparecem sozinhos em **Canal: WhatsApp**. Escolha um número **disponível**.
      - Se conectou um número agora, clique em **Buscar de novo**.
      - Nos produtos com áudio, confira o cartão **Áudios do agente**.
   2. **Comportamento**: já vem no recomendado.
      - **Tempo de espera antes de responder** (10 s).
      - **Tamanho das mensagens**.
      - **Pausa por intervenção humana**: quanto tempo a IA espera quando alguém da equipe responde.
      - **Jeito de responder** (0.5).
      - Só mude se quiser.
   3. **Conteúdo**:
      - Confira o **Preenchimento rápido** (dados que mudam de escritório para escritório; os dados do escritório já
        entram aqui).
      - Instruções de cada etapa, FAQ, objeções e honorários já vêm prontos e são opcionais.
   4. **Integrações**:
      - Na ZapSign, clique em **Conectar** (ou **Configurar**), cole a **Chave de acesso da ZapSign** e escolha o modelo
        de contrato.
      - Siga as abas **Sincronizar modelos**, **Conferir campos do contrato** e **Verificar assinatura**, até
        **Concluir e salvar**.
      - Sem a ZapSign o agente atende, mas não gera o contrato. Dá para conectar depois.
   5. **Follow-up**: já vem ligado com a cadência padrão. Clique em **Ir para o resumo**.
   6. **Revisão**:
      - Confira o **Checklist de ativação**. **Corrigir** leva ao passo com pendência.
      - Clique em **Ativar produto**.
5. Aparece "Construindo seu agente" e depois a janela **"Ativando o seu agente"**. A ativação liga sozinha o recebimento
   das mensagens.

**O que o cliente vê ao terminar.**

- "🎉 Seu agente está pronto!"
- A tela **Meus agentes** mostra o cartão do agente ligado.
- No Painel Inicial, o passo vira **Pronto** ("{nome} ligado").
- O passo do follow-up é destravado.

**Erros comuns e como resolver**

| O que aparece | O que fazer |
|---|---|
| "Nenhum número de WhatsApp encontrado" | Clique em **Conectar um número**, conecte em Canais de atendimento e clique em **Tentar de novo** |
| Número com selo "Em uso por outro agente" | Cada número atende um agente só. Escolha outro número ou pause o outro agente em **Meus agentes** |
| Botão final mostra "N pendências" | Volte ao **Checklist de ativação** e clique em **Corrigir** em cada item obrigatório |
| "Não foi possível ativar" | As edições ficam salvas. Clique em **Voltar e ajustar**, ou **Ver em Meus agentes** e tente de novo |
| Cartão em Meus agentes: "A ativação travou" | Clique em **Tentar de novo**, ou abra o agente e salve outra vez |
| A IA não responde depois de ativar | Confira em **Ajustes › Integrações** se o **Recebimento das mensagens** está ligado. Se não estiver, clique em **Ligar o recebimento** |

**Cenas para o motion**

1. A Biblioteca em grade. O cursor passa pelos cartões e escolhe "Auxílio-Acidente".
2. A tela do produto mostra as etapas do atendimento em sequência vertical, cada uma acendendo
   (Triagem → Comercial → Contrato → Assinatura).
3. A barra de 6 passos no topo avança passo a passo, com cortes rápidos em cada tela (nome, número aparecendo sozinho,
   ZapSign conectando).
4. O Checklist fica todo verde. Clique em "Ativar produto".
5. A janela "Ativando o seu agente" preenche linha a linha. Confete.
6. Final: um celular recebe "Oi, quero saber do auxílio" e o agente responde em segundos.
7. Frase: "Seu agente está no ar, 24 horas por dia."

---

## 6. Follow-up ligado

**Para que serve.** Muitos leads param de responder no meio da conversa. O follow-up manda uma nova mensagem na hora
certa para retomar a conversa. Assim o escritório recupera leads que iam se perder, sem ninguém da equipe precisar
lembrar.

**Passo a passo**

1. No **Painel Inicial**, no passo **Ligar o follow-up**, clique em **Ligar follow-up**. O botão abre o follow-up do
   agente que está desligado.
   Pelo cartão do agente em **Meus agentes**: atalho **Follow-up › Montar cadência e ver agendados**.
2. Ligue o interruptor **Ligar o follow-up**.
3. Na aba **Cadência**, a **Cadência padrão** já vem pronta. Dá para escolher um dos **Modelos prontos**:
   - Padrão LawChat
   - Mais rápida
   - Mais leve
   - Insistente
4. Também na aba **Cadência**, dá para adicionar tentativas e ajustar o **Horário permitido** e as
   **Regras para não insistir demais**.
5. Na aba **Mensagens**, confira como a IA retoma a conversa. **Gerar exemplo** mostra uma prévia. Dá também para clicar
   em **Ver como o lead recebe**.
6. Clique em **Salvar follow-up**.

**O que o cliente vê ao terminar.** O passo fica **Pronto** ("ligado em todos os agentes ativos"). Quando todos os passos
estão prontos, aparece **"Tudo pronto!"** e o Painel Inicial passa a mostrar os números do dia.

**Erros comuns e como resolver**

| O que aparece | O que fazer |
|---|---|
| Passo com o selo "Depois do passo N" | Ainda não há agente ligado. Conclua o **Primeiro agente ativo** antes |
| "Número do WhatsApp oficial: escolha o modelo aprovado…" | No número oficial (Meta), escolha o **Modelo aprovado do número oficial**, no fim da aba Cadência, antes de ligar |
| O follow-up não mandou mensagem | Ele não manda quando a IA está desligada, quando alguém da equipe assumiu, para lead desqualificado ou com contrato assinado, e fora do horário permitido |

**Cenas para o motion**

1. Uma conversa de WhatsApp em que o lead para de responder. O relógio avança (1 h… 24 h).
2. A IA manda uma mensagem gentil de retomada e o lead volta: "Desculpa, estava no trabalho!".
3. Linha do tempo da cadência, com os pontos acendendo (1 h, 24 h, 72 h, 7 dias).
4. O interruptor "Ligar o follow-up" vira verde. Clique em "Salvar follow-up".
5. Volta ao Painel Inicial: o último passo marca, o anel chega a 100% e aparece o confete do "Tudo pronto!".
