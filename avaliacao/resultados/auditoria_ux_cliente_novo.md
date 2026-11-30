# Auditoria de experiência: cliente novo ativando o primeiro agente (30/11/2026)

**Como foi feita.** Percorri o painel como um escritório recém-criado, "Silva Advocacia". A conta tinha a Central de
Atendimento conectada, nenhum agente, nenhum dado preenchido e nenhum CRM. Usei a demonstração local: banco PGlite,
`db.testes.semear_demo`, painel-demo na porta 8012 e a Helena falsa. Entrei com o usuário gestor do escritório, não com o
admin.

O caminho percorrido foi: entrada → Painel Inicial (Primeiros passos) → Canais de atendimento → pop-up do CRM → Dados do
escritório → Biblioteca → detalhe do produto → ativação (6 passos). Integrações, ZapSign, Roteiros/vozes, Follow-up,
Atendimento e Entrar foram lidos no código.

**Teste dos 6 pontos principais no navegador.** Abri cada um depois da correção e conferi:

- Primeiros passos
- aviso do webhook
- pop-up do CRM
- Biblioteca
- busca automática dos números
- botão "Conectar um número"

O resumo dos testes e de quais telas não foram abertas está no fim deste arquivo.

Legenda: ✅ corrigido · ⏳ pendente (precisa de decisão do dono ou de mudança maior).

## 1. Painel Inicial e Primeiros passos

| # | Problema encontrado | O que foi corrigido | Situação |
|---|---|---|---|
| 1 | Cliente recém-chegado via, no topo, o aviso **"Falta ligar o recebimento de mensagens… use 'Conectar webhook'"**. Era jargão, e a ação nem é dele: a ativação do agente já liga o recebimento sozinha (`app/gestao/ativacao.py`, passo "webhook") | O aviso só aparece quando já existe agente ligado. Os textos trocaram "webhook" por "recebimento das mensagens" e os botões viraram "Ligar o recebimento" / "Religar o recebimento" (`telas/Inicio.tsx`) | ✅ |
| 2 | Os Primeiros passos não deixavam claro que é uma linha em ordem. Só o passo atual tinha "O que fazer", em uma frase, e nenhum passo dizia o que o escritório ganha | O servidor passou a mandar, por passo: `porque`, `como` (passo a passo com os nomes reais dos botões), `ganho`, `minutos`, `numero` e `falta_antes` (`app/gestao/primeiros_passos.py`, `GUIA`). Na tela: (a) um traço liga os números e fica verde até onde está pronto; (b) o passo atual tem o selo AGORA; (c) clicar no título abre qualquer passo; (d) o passo aberto mostra **Como fazer** numerado e **Ao concluir**; (e) o texto do topo diz que é "uma linha só, em ordem" e o que se ganha no fim (`OnboardingInicial.tsx`, `PrimeirosPassos.tsx`, `inicioNovo.css`) | ✅ |
| 3 | Dava para clicar em "Abrir follow-up" antes de existir agente. O botão levava a "Meus agentes" vazio | O follow-up fica travado com o selo "Depois do passo N" até haver agente ligado | ✅ |
| 4 | "Ativar o agente" podia ser feito antes do WhatsApp, do CRM e dos dados, sem nenhum aviso | Agora aparece "Antes, conclua os passos 2, 3 e 4. Dá para começar, mas o agente só atende bem com eles prontos." | ✅ |
| 5 | Botões com nomes diferentes do servidor ("Escolher produto" × "Abrir a Biblioteca", "Abrir follow-up" × "Ligar follow-up") | A tela usa o rótulo do servidor, o mesmo citado no "Como fazer" | ✅ |
| 6 | O texto dos passos estava duplicado em dois componentes (`OnboardingInicial` e `PrimeirosPassos`) e já tinha divergido | Os dois leem o guia do servidor. O texto local ficou só como reserva | ✅ |

## 2. Passo do CRM (pop-up do Início)

| # | Problema | Correção | Situação |
|---|---|---|---|
| 7 | O pop-up "Criar o CRM" não explicava como criar o painel | Novo quadro "Como fazer, em 4 passos": Abrir o CRM → criar o painel com as 6 colunas → Já criei o CRM → Salvar etapas | ✅ |
| 8 | "SDR" sem explicação | Explicado como "a coluna do primeiro contato, onde todo lead novo entra". Cada coluna também diz o que a IA faz nela | ✅ |
| 9 | "Nenhum painel encontrado no CRM" sem dizer o que fazer | O texto agora explica o que fazer (voltar, criar e clicar em "Já criei o CRM" de novo) | ✅ |

## 3. WhatsApp e Integrações

| # | Problema | Correção | Situação |
|---|---|---|---|
| 10 | A tela Canais de atendimento falhava com "super administrador do parceiro não entra pelo atendimento…" | Para cliente, a mensagem ficou simples e diz quem resolve. A versão técnica ficou só para a equipe LawChat (`app/gestao/rotas.py`) | ✅ |
| 11 | "Integrações" não estava no menu lateral, só no Dock e no botão redondo | Entrou em **Ajustes › Integrações** (`componentes/Estrutura.tsx`) | ✅ |
| 12 | Integrações: jargão ("Token da conta", "webhook", "cria a assinatura", "Atualizar da LawChat"), o ID interno do canal na tabela e "AGENTESIA_URL_PUBLICA" visível ao cliente | Textos trocados por "Chave de acesso", "Recebimento das mensagens" e "Buscar números de novo". O ID e o nome da variável saíram da tela | ✅ |
| 13 | Integrações › CRM mandava para "a aba Funções e automações", com outro nome e outro caminho | Aponta para Painel Inicial › Primeiros passos › Criar o CRM | ✅ |
| 14 | Um erro do servidor aparecia cru em vários lugares (`integracao.erro`, `e.message`; em Meus agentes, com código do banco, como PGRST116) | — | ⏳ trocar por mensagem fixa, com o detalhe escondido em "Detalhes para o suporte" (como já existe na ativação). São muitas telas: precisa de uma passada própria |

## 4. Biblioteca e detalhe do produto

| # | Problema | Correção | Situação |
|---|---|---|---|
| 15 | "Pipeline com 5 agentes", "SDR, Closer…", "ajuste o prompt de cada agente" e o nome do modelo de IA (gpt-4.1-mini) no cartão | Textos em português simples ("Atendimento completo em cada produto", "5 etapas de atendimento"). O modelo aparece só para a equipe LawChat | ✅ |
| 16 | Promessas que valem só no Diamante: "Personalizável", "Você pode personalizar todos os prompts depois", "Edição completa após ativar", "Você poderá editar fluxos, mensagens e regras" | Trocadas pelo que vale para todos ("Com os dados do seu escritório", "Ativação guiada…"). A dica rápida manda deixar WhatsApp, CRM e dados prontos antes de ativar | ✅ |
| 17 | "Setup em ~60s" (inglês, e o tempo não é real), "Handoff automático", "Modelo recomendado pré-configurado" | "Ativação guiada, passo a passo", "cerca de 10 minutos", "Passagem automática entre as etapas" | ✅ |
| 18 | Etapas SDR/Closer sem explicação | Cada etapa ganhou uma descrição: "Triagem: …", "Comercial: …", "Contrato: …" e assim por diante | ✅ |
| 19 | As etiquetas do catálogo aparecem cruas, sem acento ("previdenciario", "auxilio-acidente") | — | ⏳ ajustar no cadastro do catálogo (admin), não na tela |

## 5. Ativação do agente (`ProductConfigurator.tsx`)

| # | Problema | Correção | Situação |
|---|---|---|---|
| 20 | **Passo escondido:** a lista de números só aparecia depois de achar e clicar em "Sincronizar" | A lista é buscada sozinha ao abrir uma ativação nova. O botão virou "Buscar de novo" | ✅ |
| 21 | "Nenhum número encontrado… confira na LawChat" sem dizer onde | Novo botão **Conectar um número**, que abre Canais de atendimento numa aba nova, com o passo a passo no texto | ✅ |
| 22 | "Delay de resposta", "Temperatura", "enviado ao backend", "fugir do script" | "Tempo de espera antes de responder", "Jeito de responder: mais fiel ao roteiro ou mais solto", "Voltar ao recomendado" | ✅ |
| 23 | Passo Conteúdo: "prompt de cada agente", "Edição rápida de Prompt", "campos {{ }}", "Agentes do funil", "Edição rápida de mídias / [[midia:…]]", "Honorários: Transcrição do áudio" | "Preenchimento rápido", "Etapas do atendimento", "Áudios do atendimento", "Instruções desta etapa", "Como você cobra". O texto do topo diz o que é opcional | ✅ |
| 24 | Selo "Fixas · super admin" nas frases de transferência, visível ao cliente | Para o cliente: "Fixas · definidas pela LawChat" | ✅ |
| 25 | "Custom Tool — endpoints, headers, query params e body" | "Integração sob medida — ligar o agente a outros sistemas" | ✅ |
| 26 | Toasts que mandavam clicar em "Salvar alterações", botão que não existe | Agora apontam para "Revisão › Confirmar e salvar" | ✅ |
| 27 | "Meus Produtos" × "Meus agentes" × "Agentes Inteligentes" (três nomes para a mesma tela) | Ativação e erros falam "Meus agentes". O menu ainda diz "Agentes Inteligentes" | ✅ parcial |
| 28 | Revisão dizia "follow-up já vem ligado em 1 h, 24 h, 72 h e 7 dias" mesmo se o cliente tinha mudado | Texto neutro: "no tempo escolhido no passo Follow-up". Também foram corrigidos o limite de tentativas e o horário configurável | ✅ |
| 29 | "Finalizando o provisionamento", "Aguardando confirmação do servidor", janela de terminal "lawchat — ativação" | "Finalizando", "Quase pronto: confirmando a ativação", "Ativando o seu agente" | ✅ título |
| 30 | A janela de terminal mostra um comando (`$ lawchat agente ativar --produto …`) para um leigo | — | ⏳ trocar por uma lista simples de checks (mudança visual; fazer junto com o redesenho) |
| 31 | Sugestão de nome "LawChat" e placeholder "Distrato Imobiliário" confundiam nome de pessoa com rótulo | "LawChat" saiu das sugestões. Placeholder novo: "Ex.: Sofia, ou Auxílio-Acidente – número 2" | ✅ |

## 6. ZapSign

| # | Problema | Correção | Situação |
|---|---|---|---|
| 32 | O pop-up dizia "**Obrigatório** para ativar o agente". O checklist e o passo 4 dizem que é opcional | Texto novo: "**Recomendado.** Dá para ativar sem ela, mas…" | ✅ |
| 33 | "Chave API" × "Token de API" × "Token da API da ZapSign" (três nomes), e caminhos diferentes na ZapSign | Um nome só: "Chave de acesso da ZapSign". O caminho é o mesmo nas telas que foram ajustadas | ✅ |
| 34 | "Produção / Teste (sandbox)", "variáveis do modelo", "Aviso de assinatura (webhook)", "Configurar Agentes", "Desligar neste produto" | "Conta real / Conta de teste", "Campos do contrato", "Aviso de contrato assinado" (criado sozinho), "Conferir campos do contrato", "Não usar contrato neste agente" | ✅ |
| 35 | "Depois, ligue 'Gerar contrato na ZapSign' no agente", sem dizer onde | Caminho completo: Apps › Agentes Inteligentes › Editar › passo 4 › Conectar | ✅ |
| 36 | "Ver tutorial" leva para a documentação de programador da ZapSign | — | ⏳ precisa de um artigo de ajuda da LawChat para apontar |

## 7. Follow-up, Meus agentes, Atendimento e Entrar

| # | Problema | Correção | Situação |
|---|---|---|---|
| 37 | Follow-up: referência a uma seção que não existe ("Desistir e número oficial"), "Montar cadência" (o botão real é outro), "Padrão do servidor" | Nomes certos e "Padrão recomendado" | ✅ |
| 38 | Meus agentes: "Algo deu errado no webhook", "Webhook reenviado", "Pipeline personalizado" | "A ativação travou…", "Pedido enviado de novo", "Agente sob medida" | ✅ |
| 39 | Ajuda rápida: "Prompt… fica no cartão" (o cliente não vê) e o caminho antigo | Aponta para os Primeiros passos e para Apps › Biblioteca › Ativar produto | ✅ |
| 40 | Atendimento: "Não deu para abrir a LawChat" (o cliente já está na LawChat) | "Não deu para abrir o atendimento" | ✅ |
| 41 | Entrar: "Esta conta da LawChat ainda não tem a IA da LawChat liberada", "Carregando seu workspace" e um placeholder com celular que parece real | Mensagens simples, "Carregando o seu escritório" e "(11) 90000-0000" | ✅ |

## 8. Regras do produto em risco (pendentes, precisam de decisão do dono)

| # | Problema | Situação |
|---|---|---|
| 42 | **Personalização sem trava do plano Diamante.** O passo Conteúdo da ativação deixa qualquer plano editar as instruções de cada etapa. A aba Mensagens do follow-up também é editável sem trava. A decisão de 28/11 diz que a personalização é só do Diamante. Os textos de venda já não prometem mais personalização; falta travar a edição | ⏳ decidir: travar por plano (o plano está em `agentesia_planos`) ou deixar o editor só para leitura fora do Diamante |
| 43 | **Mistura de vozes ainda possível em três lugares:** (a) `AudioSlotsPanel.tsx` deixa trocar um ponto por qualquer arquivo ou mídia da biblioteca; (b) em `AudiosDoBeneficio.tsx`, gravar na aba "Gravar com a minha voz" sem clicar antes em "Usar a minha voz" guarda a gravação com o modo ainda em "pronta"; (c) `VozesProntas.tsx` tem a opção "Trocar também as minhas gravações", que hoje parece inalcançável, mas o código está pronto para aparecer. Também tem a tela Ferramentas › Roteiros de áudio ("Copiar para o prompt"), um caminho paralelo | ⏳ bloquear a gravação até "Usar a minha voz", tirar a troca avulsa do cliente e remover a opção de mistura. Mexe nas telas de áudio de outra sessão: não alterei aqui |
| 44 | Nomes de etapa em inglês (SDR, Closer) continuam nos rótulos de `ROLE_META`. Agora têm explicação na Biblioteca e no CRM | ⏳ decidir se o nome passa a ser "Triagem (SDR)" / "Comercial (Closer)" em todo o painel |
| 45 | A tela Canais de atendimento é da Central de Atendimento (dentro do painel). Os nomes exatos dos botões de lá (adicionar canal, QR code) não puderam ser conferidos na demonstração | ⏳ conferir na conta real antes de gravar o vídeo do passo WhatsApp |

## Testes

- `npm run build` do painel (tsc + vite): ok.
- `tests/test_dados_escritorio_crm_vigia.py`: 5 passaram, rodando contra um PGlite local. O teste ganhou a checagem do guia
  de cada passo (`porque`, `como`, `ganho`, número na linha, follow-up depende do agente, agente depende dos dados).
- No navegador (painel-demo, usuário gestor), abri depois da correção:
  - Primeiros passos: linha, Como fazer, Ao concluir, travas "Antes, conclua" e "Depois do passo 5"
  - aviso do webhook: sumiu para a conta sem agente
  - pop-up do CRM: com o passo a passo
  - Biblioteca
  - busca automática dos números na ativação
  - botão "Conectar um número"
- As outras correções de texto passaram pela compilação, mas não abri cada tela no navegador: Comportamento, Conteúdo,
  Integrações, ZapSign, Follow-up, Meus agentes, Atendimento e Entrar.

Os tutoriais de cada passo, para vídeos e motions, estão em `docs/tutoriais_primeiros_passos.md`.
