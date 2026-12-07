# Plano: o guia de ativação vira a ativação de verdade

Ideia do dono (07/12): o guia em tela cheia (desenho em `design-novo/jornada/guia-ativacao.html`) passa a ser **o** caminho de ativação do cliente. Ele salva tudo no banco, ativa o agente de verdade e tira do painel o que ficar duplicado. É um plano para frente: nada disto está no ar ainda.

A boa notícia: **quase todo o "motor" por trás do guia já existe.** O trabalho é sobretudo montar a tela nova em cima das rotas que já temos, guardar em que passo o cliente parou e cobrir 4 buracos.

---

## 1. Como o guia funciona por baixo (regra geral)

- **Cada etapa salva na hora**, usando as rotas que o painel já usa. Não existe "salvar no final".
- **O progresso fica guardado no escritório**: uma chave `guia` dentro de `agentesia_escritorios.onboarding` (que já é jsonb), com `{etapa, parte, concluido, quando}`. Assim o guia volta de onde parou, em qualquer computador.
- **O agente nasce desligado** (rascunho na etapa 06) e **só liga na etapa 11**.
- **O menu do topo fica travado** enquanto o guia não termina, e cada área abre quando a etapa dela é feita.

---

## 2. Etapa por etapa: o que já existe e o que falta

| Etapa | O que o guia chama (já existe) | Falta |
|---|---|---|
| **01 Boas-vindas** | Vídeos: `GET /inicio/tutoriais-video` (tabela `agentesia_tutoriais_video`, o admin troca o vídeo sem mexer em código) | Gravar "viu o vídeo" no progresso do guia |
| **02 Como funciona** | Só tela | — |
| **03 WhatsApp** | Sincronizar os números: `POST /integracoes/helena/canais`; listar: `GET /canais/disponiveis`. O cliente conecta em `/minha-conta/canais` | — (já basta para o botão Sincronizar) |
| **04.1 CRM** | Ver os painéis: `GET /integracoes/helena/paineis`; ligar as 6 etapas: `PUT /integracoes/crm/etapas`; detecção automática das 6 colunas: `onboarding.etapas_do_painel_padrao` | — (o cliente cria o painel à mão, como no desenho) |
| **04.2 Etiquetas** | A função que cria as 7 etiquetas já existe (`garantir_etiquetas_padrao`) | **Rota para o próprio cliente** (hoje só o admin cria) |
| **04.3 Equipe** | A função já existe (`criar_equipe_ia`) | **Rota para o cliente.** Decidir o nome: hoje é "🤖 Comercial IA"; o desenho diz "X Equipe IA" |
| **05 Dados do escritório** | `GET/PUT /escritorio/dados` (grava em `config.dados_escritorio` e já repassa aos agentes) | — |
| **06 Produto** | Lista: `GET /biblioteca/produtos`; criar o agente desligado: `POST /produtos-ativados/rascunho` (já tem a trava do plano) | — |
| **07 Áudios** | Vozes: `GET /roteiro-gravacao/{produto}/vozes`; voz pronta: `POST …/vozes/{id}/usar`; voz própria: `PUT …/escolha` | — |
| **08 Contrato** | Token: `PUT /integracoes/zapsign`; modelos: `GET /integracoes/zapsign/modelos`; modelo do agente: `PUT /integracoes/zapsign/produtos/{id}` | A **conferência** chave por chave e os 6 defeitos (ver `plano-conferencia-contrato.md`) |
| **09 Nome e honorários** | Vão na ativação (`nome`, `honorarios_texto`) | — |
| **10 Testar pelo celular** | O **modo teste já existe**: o agente só responde os números de teste (`agentesia_agentes.modo='teste'`, `numeros_teste`) | **Ativar já em modo teste.** Hoje a ativação pela Biblioteca cria o agente direto em "produção". Guardar o número do dono como número de teste |
| **11 Ligar** | Conferir tudo: `GET /agentes/{id}/ativacao/checagem`; ligar: `POST /agentes/{id}/ativacao` com `modo:"producao"` (já confere canal, webhook, CRM e equipe) | Marcar o guia como concluído e destravar o menu todo |

---

## 2b. Decisão do dono (07/12): o passo "Conteúdo" usa a tela de verdade

Ordem da ativação (decisão do dono, 07/12): **1 Identidade → 2 Áudios (voz pronta ou gravar) → 3 Conteúdo → 4 Contrato → 5 Testar → 6 Ligar**. Os áudios vêm antes porque a tela de conteúdo já mostra os áudios e o roteiro escolhidos.

No passo **3 de 6 · Conteúdo** da ativação, **não** se faz uma tela nova simplificada. Entra a tela que já existe, **"Configure o conteúdo"** (a do assistente de ativação da Biblioteca), **com toda a inteligência dela**:

- **Preenchimento rápido**: os campos `{{ }}` do escritório (nome do agente, honorários), que entram em todas as etapas de uma vez;
- **Áudios do atendimento** e **Roteiro de gravação** (com o contador do que já está no lugar);
- **Etapas do atendimento** (SDR, Período de Graça, Closer, Contratos, Assinatura, Desqualificado…) com o editor de instruções: formatação, `@` para inserir áudio ou passar o lead para outra etapa, `{{ }}` para os campos, Biblioteca de ferramentas, contador de caracteres;
- **Frases para transferência** (entrada e saída de cada agente);
- **Extras**: FAQ, Objeções, Dados do Escritório, Honorários, Conhecimento;
- Navegação **Anterior / Próximo** entre os agentes e o salvamento automático.

O guia só **envolve** essa tela: põe o cabeçalho "Passo 3 de 6 · Conteúdo", a barra de progresso e a cor do produto, e o **Continuar** do guia leva para o passo 4 (Contrato). O desenho `C-3-conteudo` do mockup é só ilustrativo; quem vale é a tela real.

Consequência para a seção 4: o `ProductConfigurator.tsx` **não sai** do painel. A parte de conteúdo dele passa a ser reaproveitada dentro do guia (vira um componente usado pelos dois lugares).

**Entrada da ativação (decisão do dono, 07/12):** o "Ativar primeiro agente" do Painel inicial leva para a **Biblioteca real** (`/biblioteca`) e a **página real do produto** (`/biblioteca/{slug}`, ex.: `/biblioteca/auxilio-acidente-v2`); não há telas novas para isso. Só o botão **Ativar produto** da página do produto passa a abrir a ativação guiada (passos 1 a 6).

---

## 3. Os 4 buracos que precisam ser feitos

1. **Guardar o progresso do guia** (chave `guia` no escritório) e uma rota `GET/PUT /guia` para ler e gravar.
2. **Etiquetas e equipe pelo cliente**: duas rotas novas que só chamam as funções que o admin já usa.
3. **Ativar em modo teste**: a ativação do guia cria o agente em `modo='teste'` com o número do dono; a etapa 11 troca para produção.
4. **Menu travado por escritório**: o menu (`painel/src/componentes/Estrutura.tsx`) passa a ler o progresso do guia e mostra só as áreas já liberadas. Quem já tem agente ativo (clientes de hoje) **nunca** vê o menu travado.

---

## 4. O que sai do painel (duplicado)

Quando o guia estiver no ar, estas telas viram repetição:

- **"Primeiros passos" do Início** (`PrimeirosPassos.tsx` e `OnboardingInicial.tsx`, com os modais `CrmPasso`, `DadosEscritorio`, `EscolhaAudios`, `VideoDoPasso`). Os mesmos passos estão no guia.
- **O assistente de ativação da Biblioteca** (`/ativar/:slug`: `Ativar.tsx` e `ProductConfigurator.tsx`, com 3.453 linhas). Para o **primeiro** agente, o guia substitui o caminho, mas **a tela "Configure o conteúdo" continua e é reaproveitada dentro do guia** (ver 2b). Para o **segundo agente em diante**, sugestão: um guia curto só com as etapas 06 a 11, já que WhatsApp, CRM e dados do escritório já estão feitos.

**Fica:** o onboarding do admin (`AdminEscritorios`), porque ele faz token, webhook e conta, que o cliente não vê. A coluna "Progresso" do admin passa a ler o progresso do guia.

---

## 5. Ordem de trabalho sugerida

1. **Base**: progresso do guia (buraco 1) e a ativação em modo teste (buraco 3). Testes automáticos.
2. **Contrato**: consertar os 6 defeitos e a conferência (plano do contrato). Sem isso, a etapa 08 não consegue conferir de verdade.
3. **Tela do guia no painel**, etapa por etapa, ligada às rotas: 01–05, depois 06–11. Cada etapa testada num escritório de teste antes da próxima.
4. **Menu travado** (buraco 4), só para escritório novo.
5. **Liberar para um cliente novo de verdade**, acompanhando. Depois, **tirar as telas duplicadas** (seção 4).

---

## 6. Decisões que ficam com o dono

- O nome da equipe: "🤖 Comercial IA" (como é hoje) ou "X Equipe IA" (como no desenho)?
- Do segundo agente em diante: guia curto (etapas 06 a 11) ou o assistente atual da Biblioteca?
- Os clientes que já estão rodando: mostrar o guia para quem não terminou, ou só para escritório novo?
