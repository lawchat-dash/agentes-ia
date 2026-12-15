# Migração dos clientes antigos (n8n) para o plano Ouro — piloto: Advocacia Gasparotto

**Comece pela parte A** (o que aprendemos fazendo, 11/12): é o roteiro para o próximo cliente. **Cliente do Weaver:** use a
PARTE W de [MIGRACAO_WEAVER_KARINA.md](MIGRACAO_WEAVER_KARINA.md) (testada na Karina, 12/12). A parte B (seções 0 a 8)
é o planejamento de 10/12, guardado como histórico e para os detalhes de origem dos dados.

---

# PARTE A — Roteiro testado (piloto feito em 11/12/2026)

## A1. Resultado do piloto

| | Gasparotto |
|---|---|
| Leads importados | 6.954 (6.956 do n8n − 2 números da LawChat) + 8 que só existiam no CRM |
| Mensagens | ~130 mil (72 mil da IA do n8n, 55 mil do lead, 3,4 mil da equipe) |
| Contratos | **201** = CRM (191 no painel + datas do n8n/ZapSign): 103 só IA, 98 IA + equipe |
| Etapas | SDR 3.387 · desqualificado 2.645 · closer 445 · contratos 164 · assinatura 39 · período de graça 74 |
| IA desativada | 1.540 leads pausados com a equipe (inclui 28 ativos que tinham a etiqueta 🤖 IA DESATIVADA) |
| Tempo | um dia de preparo + virada à noite; carga em bloco dos 1.621 mais antigos em ~1 min |
| Primeiras horas | 30+ respostas da Nayara sem falha; contrato de teste gerado, assinado e reconhecido |

## A2. Roteiro (na ordem que funcionou)

**Antes (de dia, sem risco):**
1. **Conta**: onboarding normal pelo Chrome (Ajustes, preenchimento rápido a partir do prompt antigo), plano do
   cliente, token da Helena (o nosso interno), assinatura do webhook, equipe 🤖 Comercial IA, painel do CRM com
   `etapas_por_tipo`.
2. **ZapSign**: token, modelo (casar as variáveis), aviso de assinatura cadastrado. Conferir o plano (A4, item 6).
3. **Produto e agente**: Auxílio v2 da biblioteca, mesmo nome do agente antigo, **modo teste** só com o número da
   LawChat. O agente liga por último, depois de prompt, contrato, follow-up e mídias.
4. **Mídias**: baixar o bucket do cliente, **transcrever cada áudio** (honorários, objeções) e casar com a parte do
   roteiro; comprimir vídeo > 16 MB (o de 19 MB virou 3 MB em 720p). Conferir o texto de honorários contra o áudio.
5. **Decisões por lead** (`.migracao_privada/decisoes_*.json`, nunca no git): etapa do agente antigo × coluna do card ×
   `contrato_assinado_at` × ZapSign (`signed_at`) × `updatedAt` do card. Marca `ia_mais_humano` e a etapa em que a
   equipe entrou. Leads só do CRM entram como `extras`.
6. **Carga**: primeiro os ~400 mais recentes (quem está conversando), o resto à noite, **sempre por carga em bloco**
   (A3). Zerar o histórico do número de teste.
7. **Conferir**: totais contra o CRM do cliente (contratos!), memória em ordem, simulação com 3 leads reais
   (`scripts/simular_memoria_importada.py`: a IA continua de onde parou?), Placar e tela inicial do cliente.

**Virada (à noite):**
8. Cliente/dono **desliga os fluxos do n8n daquele cliente** (principal, follow-up, mensagem enviada; contrato se for o caso).
9. Conferir que não entra mais mensagem `automacao` no número (o n8n parou mesmo).
10. Apagar as cópias que o webhook gravou durante o dia e que também vieram da memória (mensagem da
    equipe fica; `scripts/duplicadas_n8n.sql`). No Gasparotto: 13 mensagens de 1 lead.
11. **Ligar o agente** (tirar o modo teste). Não precisa mexer em equipe da Helena (A4, item 9).
12. **Follow-up de quem estava na cadência do n8n**: cruzar a tabela `Followup` do n8n com os leads ativos cuja última
    fala foi da IA nos últimos 5 dias e agendar o 1º toque (`followup.servico._agendar`, base = última fala da IA).
    No Gasparotto: 8 leads; 5 responderam com o fio da conversa.
13. **Vigiar 2 h**: turnos e erros, fila de ações, follow-ups, conversas reais lidas uma a uma, contrato de teste ponta a ponta.

## A3. Carga sem derrubar o banco (regra fixa)

- **Nunca** mais de 2 conexões. Em 11/12, 10 trabalhadores em paralelo esgotaram o pool do Supabase e o sistema de
  todos os clientes caiu.
- Caminho bom: `scripts/exportar_carga_n8n.py <pasta>` (lê a origem pela API e pula quem já está no sistema e os números
  da LawChat) → `scripts/carga_bloco_n8n.py subir|aplicar|contar|limpar` (tabela de passagem, 1 transação por lote de
  100, 1 conexão, 2 s entre lotes).
- Antes de cada lote o script olha a página `/saude` (para se > 2 s) **e o próprio Postgres** (para se > 50% das
  conexões ou houver consulta presa em trava).
- `migrar_n8n.py importar` (lead a lead) ficou para ensaio e delta pequeno.

## A4. O que deu errado e a correção (para não repetir)

| # | O que aconteceu | Correção (já no código, vale para todos) |
|---|---|---|
| 1 | Importação paralela derrubou o banco | carga em bloco + teto de 2 conexões + vigia (A3) |
| 2 | Parecia que a IA "alucinava" no teste | era o **n8n respondendo junto** no mesmo número. Testar a IA nova só pelo Laboratório ou depois da virada |
| 3 | Mensagem da IA do n8n gravada como JSON (`{"mensagem": …}`) | o importador desembrulha |
| 4 | Número de teste entrou com a conversa velha do n8n | exportador pula os números da LawChat |
| 5 | Placar julgava as falas do n8n como defeito da IA nova (339 em 7 dias) | mensagens `n8n:` fora dos defeitos |
| 6 | Contratos 245 em vez de 201 | a leitura "assinei" na conversa ignora a conversa importada e não confunde "nunca assinei carteira", "assinei a rescisão", "me assinei" (machuquei) nem descrição de imagem |
| 7 | "Interação dos leads" com 0% de resposta | o quadro conta só os leads da IA nova |
| 8 | "Cards totais" 8.540 maior que os leads | não é erro: soma todos os painéis da Helena do cliente. Filtrar pelo painel comercial |
| 9 | Mover todo mundo para a 🤖 Comercial IA tirou conversa da equipe (Contrato Assinado, Operacional…) | **não mover em massa**. Desfeito (62 devolvidas). Agora o lead antigo só vai para a equipe da IA quando a IA responde a ele pela 1ª vez (com etiqueta e coluna da etapa) |
| 10 | Busca de contato na Helena voltava vazia | a Helena acha pelo número **sem o 55** |
| 11 | Contrato não gerou: "ZapSign sem crédito" | plano de assinatura (Equipe Plus) mostra 0 crédito e cria normalmente; crédito zerado só trava plano de API |
| 12 | "Coma na UTI" de um acidente de 2011 pausou o lead ("Cuida de você primeiro") | crise de saúde só vale a de agora |
| 13 | "Telemarketing" (profissão) contou como fora do tema | resposta curta à pergunta do trabalho não conta |
| 14 | E-mail saiu `…gasparotto..br` | a limpeza de "para o ." não come mais o "com" de `.com.br` |
| 15 | Quem estava na cadência do n8n ficou sem follow-up | passo 12 do roteiro |
| 16 | Lead reativado à mão não era respondido | além de `estado='ativo'` e soltar o turno das mensagens, pôr `responder_apos = now()` |
| 17 | 6 leads da Karina não vieram (Weaver, 12/12) | o exportador pulava telefone importado em **qualquer** escritório; as mães tinham falado também com o Gasparotto. Agora o pulo é só no mesmo escritório (`--escritorio` obrigatório) |
| 18 | Cards fora do Dashboard/Placar (Karina: 350 de 363) | o espelho do CRM foi feito antes da carga e a varredura só regrava card que muda: ficou sem `id_lead`. A carga agora liga o espelho ao lead (passo 5b) |
| 19 | Contrato fechado pela equipe fora da ZapSign (papel) | card em "Contrato Assinado" conta (7 na Karina). Alinhar o lead (etapa `contrato_assinado`, encerrado, histórico `equipe_crm` com a data do card) senão a IA requalifica um cliente |
| 20 | Follow-ups cancelados com motivo `modo_teste` | ligar o filtro de número (modo teste) cancela os follow-ups pendentes. Na ativação de migração, nunca passar por modo teste depois de agendar follow-up |
| 21 | Tela da ZapSign marcava "fora do padrão" e o Concluir tirava variáveis | a regra de reconhecer a variável mora no servidor (`campo_da_variavel`); o painel usa a resposta (`sugestoes`) |
| 22 | André (14/12): carga parada 40 min com 55/90 conexões, mas só 2 ativas | a vigia conta conexões ativas (até 20%) e abertas até 75%: o pool do PostgREST segura conexões paradas |
| 23 | Follow-up de quem estava na cadência: 13 de 37 cancelados como `toque_atrasado_demais` | agendar no passo da cadência que ainda não venceu (base = última fala da IA; o 1º passo de 1 h não serve para quem a IA falou há dias) |
| 24 | O guia criou o agente no gpt-4.1-mini (14/12 todos foram para o GPT-6 Luna) | conferir `config.modelos.etapa` e `agente_etapas.modelo` depois do guia: Luna em todas, 6.2 Sol no Período de Graça |
| 25 | 15 leads tinham recebido o link do contrato no n8n e estavam em SDR/Contratos | quem tem "PRONTA PARA ASSINATURA" na conversa vai para Assinatura, com o documento pendente da ZapSign ligado |
| 26 | Painel contava 158 contratos e o CRM 151 | assinou na ZapSign e a equipe moveu o card para Desqualificado (5 no André): o Placar conta a assinatura; decidir com o dono |
| 27 | Lead com contrato assinado no n8n entrou sem conversa | é a regra (10/12): `SEM_CONVERSA = contratoassinado` traz só o cadastro; não confundir com memória faltando |
| 28 | "Tenho medo de golpe, já fui enganado" na 1ª mensagem encerrava o lead como engano | só encerra por engano com frase explícita do lead (`engano_explicito`, 15/12; vale para todos) |

## A5. Checklist do próximo cliente

- [ ] Ler o prompt e o fluxo antigos; transcrever os áudios; conferir honorários.
- [ ] Conferir o plano da ZapSign do cliente (`/info-plan`) e gerar 1 contrato de teste **antes** da virada.
- [ ] Decisões por lead com contrato conferido contra o CRM (número final igual ao do painel do cliente).
- [ ] Carga em bloco com vigia; nada de paralelo.
- [ ] Simulação de memória com 3 leads reais e leitura de 3 conversas reais depois da virada.
- [ ] Placar e tela do cliente conferidos cartão a cartão (contratos, interação, em jogo).
- [ ] Follow-up de quem estava na cadência do n8n.
- [ ] Equipe da Helena: não mexer em massa.
- [ ] Depois: rodar `vigia_erros.py`, ler as primeiras 20 conversas reais e revogar os tokens que passaram pela conversa.

## A6. Pendências do Gasparotto

- **"Em jogo" (R$ 4,1 mi)** soma 148 leads parados há mais de 90 dias; decidir janela de 30 ou 90 dias (vale para todos).
- Revogar as chaves que passaram pela conversa (Supabase, ZapSign, Helena, senha do banco).
- Equipes antigas da Helena: ficam (a equipe usa); só leads novos e quem a IA voltar a atender vão para a 🤖 Comercial IA.

---

# PARTE B — Planejamento de 10/12 (histórico)

10/12/2026. Leitura só com `select` (nenhum `SET`, nada gravado em banco nenhum). Números abaixo são do dia.

## 0. Resumo de como fica (versão atual, depois das decisões de 10/12)

**Princípio:** com a regra nova "a IA manda, o motor auxilia", a **conversa importada é a fonte principal**. A ficha
virou consulta. Por isso a migração é sobretudo copiar conversa e estado; a ficha se preenche sozinha na volta do lead.

| Passo | O que entra | Custo de IA |
|---|---|---|
| 1. Cadastro | os 6.946 leads: contato, etapa, estado (desqualificado/contrato assinado/pediu para sair → encerrado; IA desativada → pausado; resto → ativo), sessão Helena, card do CRM | zero |
| 2. Conversa | a memória n8n inteira em `agentesia_mensagens`, limpa (sem ferramentas, mídia como marcador, equipe separada da IA pelo `*Nome - …:*`), com hora quando houver | zero |
| 3. Ficha | **vazia**. Na primeira mensagem de volta, o extrator lê a conversa antiga toda e preenche; acima de 40 mensagens o resumo automático cobre o começo | centavos por lead que voltar |
| 4. Follow-up | continua a sequência de onde o n8n parou | — |
| 5. Helena | 🤖 Comercial IA como equipe padrão; atendimentos abertos de quem a IA atendeu vão para ela; painel `CRM Comercial` reaproveitado; etiqueta da etapa | — |
| 6. Contratos pendentes | assinatura do ZapSign casada pelo id antigo do Dashboard | — |
| 7. Virada | numa noite: desliga n8n → importa o que faltou → troca o webhook → liga a IA (Nayara, mídias dele) | — |

**O que a regra nova da ficha mudou na migração:** (a) sai o "ler tudo com IA antes da virada" — não precisa; (b) a
limpeza do texto importado ficou mais importante, porque a IA trata a conversa como verdade; (c) separar o que foi a
equipe do que foi a IA na memória antiga é obrigatório (senão a IA "lembra" de ter dito o que a atendente disse).

**Sem migrar a conversa de "IA desativada" e "contrato assinado" (pedido do dono, 10/12):**

| | Tudo | Sem esses dois | Cai |
|---|---|---|---|
| Leads (Dashboard) | 6.946 | 4.273 | −2.675 |
| Follow-up | 6.456 | 4.023 | −2.433 |
| `historico_mensagens` | 31.230 | 12.324 | −60% |
| Memória n8n (mensagens) | 129.587 | 59.764 | −54% |
| Memória n8n (conversas) | 6.854 | 4.216 | −2.638 |

Cuidado: esses 2.675 **entram só como cadastro** (contato + lead pausado/encerrado, sem mensagens). Sem o cadastro,
quando um deles escrever a IA nova acha que é lead novo e começa a qualificar um cliente que a equipe atende ou que já
assinou. O cadastro não custa nada.

**Achado de 10/12 sobre o MEI:** o motor (`cerebro/auxilio_acidente.py`, no GitHub) já trata carteira + MEI na data
como CLT e manda o MEI/autônomo para o **período de graça** — igual ao Gasparotto. Quem diz "desqualifica" é só o
**prompt** do v2 (decisão de 10/12). Como a IA manda, hoje vale o prompt. A correção é decidir a regra e deixar os dois iguais.
**Decidido pelo dono (10/12, noite): período de graça.** MEI/autônomo/carnê na data que já teve carteira antes →
período de graça; nunca teve carteira → desqualifica; carteira + MEI na data → CLT. Pedido enviado à sessão "Prompt -
Geral", que mantém os prompts do v2 (biblioteca + 4 cópias nos agentes). O motor já está assim.

---

## 1. Onde estão os dados do Gasparotto hoje

O Gasparotto é da geração "fluxo por escritório" (`clientes.id = 17`, `implementacao_geral = false`), então tem fluxo
próprio no n8n e os dados ficam espalhados em **três lugares + a Helena**:

| Onde | Tabela | O que tem | Volume |
|---|---|---|---|
| Supabase **LAWChat** (`qgkllziifgiydrcpdgyl`) | `clientes` (linha 17) | Configuração: conta Helena `7b5a7da2…`, ids das etapas do CRM (`crm_sdr`, `crm_comercial`…), número da IA `5518991687227`, tabela de memória `alexgasparotto` | 1 linha |
| idem | `17 - Alex Gasparoto (Advocacia Gasparotto) Dashboard` | **O lead**: telefone, nome, etapa (`agente`), datas de cada etapa, `id_chat` (sessão Helena), `id_cardcrm`, `resumo_do_contrato`, `valor_do_contrato`, `reativar_em`, `Lead antigo` | 6.946 leads (nov/2025 → hoje) |
| idem | `17 - … Followup` | Follow-up: `last_message`, flags 1h/24h/72h, `tentativas_contato`, `apto`, `followup_adiado` | 6.449 |
| idem | `historico_mensagens` (`client_id = 2b09a318…`) | Pares lead/IA **com data e hora** e etapa | 31.175 pares, só desde 24/03/2026 |
| Supabase **contatoadvmidia** (`bwiyxxysirnsqvubnklv`) | `alexgasparotto` | **Memória do n8n** (Postgres Chat Memory): `session_id` = telefone, `message` = JSON LangChain | 129.492 mensagens em 6.852 conversas |
| Helena | API de mensagens da sessão | Conversa inteira, **inclusive o atendente humano**, com hora | — |

Sistema novo (`Lawchat - Projetos`): o escritório **Advocacia Gasparotto já existe** (`af041f5c…`, criado 26/11, mesma
conta Helena), mas está **vazio**: 0 números, 0 produtos, 0 leads.

### Achados que mudam o plano
1. **`user_resumo` está vazio nos 6.946 leads.** Não existe resumo pronto para trazer; precisa ser gerado.
2. **A memória do n8n não tem data.** Só ordem (`id`). A data vem do `historico_mensagens` (que só começa em março) ou da Helena.
3. **A memória não tem o que o humano falou.** Para leads em que a equipe assumiu, a conversa real está só na Helena.
4. A memória tem as **chamadas de ferramenta** do agente antigo (`desqualificado` 1.253, `qualificado` 749,
   `periododegraca` 440, `contrato` 160, `BUSCARCEP` 90…). Elas dizem o que já foi decidido sobre o lead — servem como fatos.
5. A primeira mensagem do lead traz o **código TRACK invisível** (caracteres de largura zero). Dá para recuperar a origem do anúncio.
6. Conversas: mediana de **9 mensagens**, 90% até 44, máximo 1.522. Ou seja, a maioria cabe inteira na janela de 40 do motor.

## 2. Quem precisa vir, e com quanto detalhe

Lead × última mensagem (pelo `historico_mensagens`):

| Etapa antiga | ≤ 7 dias | 8–30 dias | 31–90 dias | > 90 dias | sem histórico |
|---|---|---|---|---|---|
| sdr | 6 | 17 | 1.066 | 1.576 | 585 |
| closer | 2 | 6 | 16 | 31 | 51 |
| periododegraca | 1 | 1 | 8 | 40 | 39 |
| contrato | 0 | 2 | 6 | 5 | 14 |
| etapadeassinatura | 0 | 0 | 3 | 2 | 2 |
| contratoassinado | 0 | 10 | 18 | 22 | 40 |
| desqualificado | 0 | 4 | 60 | 366 | 360 |
| **iadesativada** | 47 | 330 | 744 | 1.062 | 402 |

Leitura: com a IA de fato conversando nos últimos 30 dias são **~35 leads**. Os ~380 recentes em `iadesativada` estão com a equipe.
O resto é histórico frio.

Proposta em três camadas:

| Camada | Quem | O que vem |
|---|---|---|
| **A — cadastro** | **todos** os 6.946 | contato + lead com etapa e estado certos, sessão Helena, card do CRM. **Sem isso, quando um lead antigo escrever, a IA nova trata como lead novo** e pergunta o nome de novo, ou volta a falar com quem a equipe desligou. |
| **B — conversa e memória** | ativos ≤ 90 dias fora de `iadesativada`/`desqualificado`/`contratoassinado` (~1.130) + quem tiver `reativar_em` ou follow-up pendente | as últimas 40 mensagens, ficha de fatos, resumo do que ficou de fora |
| **C — contrato** | `contratoassinado`, `etapadeassinatura`, `contrato` (~200) | registro em `agentesia_contratos` (resumo, valor, datas) |

## 3. De → para

### Etapa/estado
| Antigo (`agente`) | Novo `agentesia_agente_etapas.codigo` | `agentesia_leads.estado` / `motivo_estado` |
|---|---|---|
| sdr | sdr | ativo |
| periododegraca | periododegraca | ativo (ou `pausado_ate = reativar_em` se houver) |
| closer | closer | ativo |
| contrato | contratos | ativo |
| etapadeassinatura | assinatura | ativo |
| contratoassinado | contrato_assinado | encerrado / `contrato_assinado` |
| desqualificado | desqualificado | ativo (a etapa nova conversa) — **ou** encerrado `desqualificado:fim`: decidir |
| iadesativada | etapa em que estava (`agente_anterior`) | pausado / `desativada_pela_equipe` |
| bloquearmensagem | sdr | encerrado / `pediu_para_parar` (no n8n é quem mandou "SAIR"/"Não tenho interesse") |

### Campos
| Antigo | Novo |
|---|---|
| `user_number` | `agentesia_contatos.telefone_normalizado` (o novo já trata o 9º dígito; 4 números têm 12 dígitos) |
| `user_name` | `agentesia_contatos.nome` + fato `nome` |
| `id_chat` | `agentesia_leads.id_sessao_helena` |
| `id_cardcrm` | `agentesia_crm_cards.id_card_helena` — **para mover o mesmo card, não criar outro** |
| `sdr_at`, `closer_at`, `contrato_at`… | `agentesia_lead_etapas` (uma linha por mudança, `origem = 'importacao_n8n'`) |
| `created_at` | `agentesia_leads.criado_em` |
| `reativar_em` | `agentesia_leads.pausado_ate` |
| `resumo_do_contrato`, `valor_do_contrato`, `data_contrato_assinado`, `user_nome_contrato` | `agentesia_contratos` (`provedor = 'zapsign'`, `situacao = 'assinado'`, `resumo`, `dados`) |
| TRACK da 1ª mensagem / `id_campanha_link` | `agentesia_leads.origem` |
| Followup `last_message` | `ultima_mensagem_lead_em` |
| Followup `followup_1_hora/24/72`, `tentativas_contato`, `apto` | `agentesia_followups`: agenda o **próximo passo** que faltava, a partir de `last_message_followup` |

## 4. A memória (a parte trabalhosa)

> **Modelo escolhido pelo dono (10/12): ficha preenchida na volta do lead.**
> - Na virada: **todos** os leads entram com cadastro, etapa, estado e **a memória inteira** do n8n em `agentesia_mensagens`
>   (importadas, nunca reenviadas). Ficha (`agentesia_lead_fatos`) e resumo **vazios**. Custo de IA na virada: zero.
> - Quando o lead volta a escrever: o lead tem a marca `origem.ficha_pendente = true`. No primeiro turno, o extrator lê
>   **a conversa antiga inteira** (não só as mensagens novas), preenche a ficha (com a trava de "trecho que prova") e
>   apaga a marca. O turno segue normal: últimas 40 mensagens + ficha; acima de 40, o resumo automático que já existe.
> - Mudança no código: só essa "primeira leitura" no `cerebro/turno.py` / `cerebro/extrator.py`.
> - Cuidado: a IA precisa perceber o tempo parado (datas das mensagens importadas) e retomar com naturalidade.
> - Os itens 4.2/4.3 abaixo (rodar extrator e resumo em lote) ficam **descartados**.
>
> **Regra nova da ficha (commit 5445314, 10/12: "a IA manda, o motor auxilia")** — reforça este modelo:
> - A ficha virou consulta: quando não bate com a conversa, **vale a conversa**; dados que o motor descartou vão para a IA
>   como "possíveis, confira na conversa". Logo a **memória importada é a fonte principal** e a ficha vazia na virada
>   não faz a IA repetir pergunta.
> - A "primeira leitura" continua necessária, mas por outro motivo: as travas do motor (desqualificação, dados do
>   contrato, período de graça) ainda leem a ficha.
> - Cresce a exigência de **limpeza do texto importado**: a IA vai tratar a conversa como verdade. Tirar links de mídia
>   (virar marcador), mensagens de ferramenta, caracteres invisíveis, e marcar o que a IA antiga prometeu fora do padrão
>   do Ouro (ex.: videochamada, preço fora do Closer) para revisão.

O motor novo monta o contexto com: as **40 últimas mensagens** (`agentesia_mensagens`), o **resumo** do que ficou antes
(`agentesia_lead_resumo`) e a **ficha de fatos** (`agentesia_lead_fatos`). As três precisam ser preenchidas.

**4.1 Mensagens** (camada B)
- Ler a memória `alexgasparotto` por `session_id`, em ordem de `id`.
- Limpar: tirar as mensagens `tool`; tirar caracteres invisíveis (guardando o TRACK); trocar URL de mídia do storage
  por marcador (`[vídeo enviado: videoinicial]`); `human` → `autor = 'lead'`, `ai` → `autor = 'ia'`.
- Hora: casar com `historico_mensagens` pelo texto; o que não casar recebe hora estimada entre as vizinhas.
- Marcar como importada (`id_externo = 'n8n:<id>'`, `situacao_envio = 'importada'`) — **nunca pode cair na fila de envio**.
- Leads em que a equipe já falou (ou `iadesativada` que voltará para a IA): **puxar da Helena**, que tem também o humano.

**4.2 Fatos — "alimentar com mais informação"**
- Rodar o **mesmo extrator do motor** sobre a conversa antiga inteira → `agentesia_lead_fatos` com `fonte = 'importacao'`.
  Assim a IA não pergunta de novo ano do acidente, sequela, profissão, nome…
- Converter as ferramentas antigas em fatos de sistema: `desqualificado` (com o motivo do argumento), `qualificado`,
  `periododegraca`, `BUSCARCEP` (CEP já consultado), `criardocumento`.

**4.3 Resumo**
- Para conversas acima de 40 mensagens (~10%), gerar `agentesia_lead_resumo` com o `memoria.resumir` do motor.

**Custo estimado** (gpt-4.1-mini): ~1.300 leads × ~15 mil tokens ≈ 20 M tokens ≈ **US$ 10–15**. Se fizer todos os 6.946,
ainda fica abaixo de US$ 50. Não é o gargalo.

## 5. Decisões

**Respondidas pelo dono (10/12):**
- Lead da IA antiga que volta a escrever **continua com a IA nova de onde parou** (a regra de 29/11 fica só para troca de produto dentro do sistema novo).
- Desqualificado pela IA antiga que volta a escrever **fica calado** (entra encerrado; a mensagem fica gravada para a equipe).
- Lead com a IA desativada entra **pausado**; a equipe religa pelo link.
- A linha do escritório que a sincronização da Helena criou no sistema novo não obriga a migrar nada.

- Follow-up pela metade: **continua a sequência** (próximo lembrete que faltava, contando do último do n8n).
- Honorários: **os de hoje no n8n**. Lidos da mensagem que a IA antiga manda (repetida igual em 15 conversas):
  nada para pedir, só paga se ganhar; **30% dos atrasados**; depois **3 benefícios em 12x sem juros, nunca menos que
  3 salários mínimos** (na prática 30% do mensal por 12 meses; benefício abaixo de 1 SM conta pelo SM). Confirmar com o dono.
- Virada: **tudo numa noite**, com volta pelo webhook.
- Escopo: **só o Gasparotto agora** (piloto); os outros depois.

**Ainda abertas (texto original, já respondidas acima no que couber):**

1. **Regra de 29/11** ("a IA nova nunca fala com quem começou no produto antigo"; o motor deixa esses leads arquivados e
   calados). Na migração queremos o contrário: continuar. Proposta: lead com `origem.importado_de = 'n8n'` segue
   normalmente; a regra continua valendo só para troca de produto dentro do sistema novo.
2. **Desqualificado antigo que volta a escrever**: a etapa `desqualificado` nova conversa com ele, ou entra encerrado e calado?
3. **Corte do histórico**: conversa/memória só para ≤ 90 dias (proposta) ou para todos?
4. **Plano/honorários do Gasparotto no Ouro**: produto Auxílio v2 padrão (Ouro é fixo) — confirmar os honorários dele.
5. Confirmar que a decisão de 22/11 ("não migra dados") está superada para clientes antigos.

## 5b. Migração dentro da Helena: equipe, CRM e etiquetas (pedido do dono, 10/12)

Os leads saem da estrutura de equipe do n8n e passam para a do sistema novo. O sistema novo já tem as peças
(`app/canal/helena_conta.py`: `transferir`, `criar_card`, `mover_card`, `etiquetar`; nomes padrão em
`app/gestao/sincronizar_conta.py`).

| O quê | Hoje (n8n, linha 17 de `clientes`) | Sistema novo | Como mover |
|---|---|---|---|
| **Equipe** (departamento) | `sdr`, `comercial` (ids de departamento) | **🤖 Comercial IA** (`EQUIPE_IA`) | `PUT chat/v1/session/{id}/transfer` para cada **atendimento aberto**. Atendimento fechado não se transfere: o próximo que o lead abrir cai na equipe **padrão** → na virada, a 🤖 Comercial IA vira a padrão da conta (`criar_equipe_ia`, `isDefault=true`). |
| **CRM** | painel antigo (colunas `crm_sdr`, `crm_comercial`, `contrato_em_elaboracao`, `aguardando_assinatura`, `contrato_assinado`, `desqualificado`) | **🤖 CRM COMERCIAL IA** (6 colunas por tipo) | (a) reaproveitar o painel antigo ligando as colunas pelo `mapear_etapas` — zero card movido; ou (b) criar card no painel novo na coluna da etapa e arquivar o antigo. A confirmar se a Helena move card entre painéis. |
| **Etiquetas** | as do n8n | padrão: ✅ Contrato Assinado, ✍️ Etapa de Assinatura, 📄 Contrato em Elaboração, 🛒 Comercial, 📞 SDR, ❌ Desqualificado, 🤖 IA Desativada | por lead: tirar as antigas, pôr a da etapa (`POST core/v1/contact/{id}/tags`). Se os nomes já forem os mesmos (mesmo fluxo de admin do Weaver), nada a fazer. |

### Conta Helena do Gasparotto por dentro (lida em 10/12, só leitura)

- **3 números** (todos Z-API): `18991687227` (o da IA), `18991409601`, `18991518791`.
- **Equipes**: uma por etapa, no molde do n8n — 📞 SDR (**padrão**), 🛒 Comercial, 📄 Contrato em Elaboração,
  ✍️ Aguardando Assinatura, ✅ Contrato Assinado, Follow-up, ❌ Desqualificado, ⚙️ Operacional. **Não existe 🤖 Comercial IA.**
- **Atendimentos abertos (1.705)**: SDR 623 · Comercial 113 · Contrato em Elaboração 31 · Follow-up 20 ·
  ✅ Contrato Assinado 214 · ⚙️ Operacional 704 · Aguardando Assinatura 0 · Desqualificado 0.
- **Painel do funil**: `CRM Comercial` (2fa7d91b…) com 📞 SDR, FSQ-1, Arquivo Morto, 🛒 Comercial (qualificando),
  📄 Contrato em Elaboração, ✍️ Aguardando Assinatura, ✅ Contrato Assinado, ⏱️ Follow Up, ❌ Desqualificado, Outro Benefício.
  O `mapear_etapas` liga as 6 colunas do sistema novo pelos nomes. Os outros painéis (Atendimentos Kaique, Cadência
  Follow-up, Benefício em Análise, DER, Operacional 8791, Minhas tarefas) são da equipe e ficam como estão.
- **Etiquetas**: já existem `🤖 IA DESATIVADA`, `Desqualificado` e `Contrato assinado` (o sistema novo acha pelo nome
  sem emoji/acento e reaproveita). Faltam `📞 SDR`, `🛒 Comercial`, `📄 Contrato em Elaboração`, `✍️ Etapa de Assinatura`
  (criadas na ativação). As demais (meses, origem, ⛔ motivos, SUPERVISOR, ⏳ período de graça...) são informação da
  equipe/n8n: **não tirar**.

**Decisões do dono (10/12):** "tab" = **etiqueta**; **todos** vão para a 🤖 Comercial IA; **reaproveitar o painel antigo** (`CRM Comercial`).
**Refinado pelo dono:** vão para a 🤖 Comercial IA **somente os atendimentos de quem a IA atendeu de fato** — o contato
tem que estar no Dashboard/memória do n8n do Gasparotto, em qualquer equipe. Quem a IA nunca atendeu (clientes do
Operacional que vieram por outro caminho, conversas dos outros dois números) fica onde está.
O script cruza: atendimento aberto → contato → telefone → lead do Dashboard. O `--simular` mostra quantos de cada equipe.

**Equipes antigas por etapa: apagar** depois de esvaziar (📞 SDR, 🛒 Comercial, 📄 Contrato em Elaboração,
✍️ Aguardando Assinatura, ✅ Contrato Assinado, Follow-up, ❌ Desqualificado). Cuidados:
- antes, a 🤖 Comercial IA vira a equipe **padrão** (a 📞 SDR é a padrão hoje);
- só apaga equipe **com zero atendimentos abertos** (quem não foi para a IA precisa ir para outra equipe antes);
- ⚙️ Operacional **não** entra (não é do funil);
- apagar não tem volta: fica para **depois das 48 h de vigia** e com confirmação na hora.

Regras do processo:
- Roda **na noite da virada**, depois da importação e antes de trocar o webhook.
- Guarda por lead o "antes" (equipe, card, etiquetas) em `agentesia_leads.origem.helena_antes` → permite voltar.
- Idempotente e com ritmo baixo (limite da API da Helena); relatório no fim: movidos, já certos, falhas.
- Primeiro em `--simular` (só lista o que faria).
- Pendente: ver a conta do Gasparotto por dentro (nomes reais de equipes, painel, colunas e etiquetas) com o token
  da Helena dele, para confirmar a tabela acima.

## 5c. O que o fluxo n8n do Gasparotto mostrou (lido em 10/12, colado pelo dono)

Três fluxos: principal (webhook `recebermensagemalexgasparotto`), contrato/assinatura (ZapSign) e troca de etapa
(qualificado, período de graça, contrato, desqualificado, desligar IA, cliente antigo, não sabe ler, outro benefício).
O JSON tem chaves em texto (Z-API, dois tokens da Helena) e dados pessoais no pinData: **não foi salvo em arquivo**.

**Muda a importação**
1. **A memória mistura IA e equipe.** Com a IA desligada, o n8n grava como `ai` o que a equipe manda pelo número
   `18991518791` (ex.: "*Nataly - Atendimento:* ..."). E o fluxo do contrato grava o texto do link como `ai`.
   Na importação: mensagem `ai` que começa com `*Nome - ...:*` vira `autor = 'humano'`; o resto vira `ia`.
2. **A IA antiga lia 100 mensagens** (`contextWindowLength 100`); a nova lê 40 + resumo. Conversas longas dependem do resumo.
3. **`contratoassinado` já era calado** no n8n (o fluxo nem chama a IA) → entra encerrado, igual ao plano.
4. **`bloquearmensagem` = pediu para sair** ("SAIR", "Não tenho interesse") → encerrado `pediu_para_parar`.

**Muda a virada**
5. **Contratos pendentes no ZapSign.** O contrato é criado com `external_id` = id da linha do Dashboard, e a assinatura
   chega no webhook `contratoassinadoalexgasparotto` do n8n. Quem está em `contrato`/`etapadeassinatura` na virada
   (~40) vai assinar depois. Opções: (a) apontar o webhook do ZapSign do Gasparotto para o sistema novo e guardar o id
   antigo em `origem.id_dashboard_n8n` para casar; ou (b) deixar só esse webhook do n8n vivo até esses assinarem.
6. **Alertas no grupo do escritório** (`120363404921901308-group`, via Z-API): contrato em assinatura, contrato
   assinado, dificuldade na assinatura, foto do contrato, não sabe ler, outro benefício, cliente antigo. O sistema novo
   precisa desse grupo configurado como destino dos avisos.
7. **Desligar IA pela etiqueta:** no n8n, pôr `🤖 IA DESATIVADA` no contato desliga a IA. A equipe está acostumada;
   o sistema novo precisa respeitar a mesma etiqueta (conferir se já respeita).
8. **Chave da OpenAI:** o fluxo usa a chave própria do Gasparotto (nó "Tem token?"). No Ouro, quem paga o consumo? A decidir.

**Muda o produto (Ouro)**
9. **A atendente se chama "Nayara"** em todas as etapas. Para o lead não estranhar, a IA nova precisa continuar como Nayara.
10. **Mídias próprias do escritório** (voz própria): vídeo inicial, "como funciona", honorários, 11 áudios de objeção,
    vídeo de como assinar, áudio de contrato assinado. Ouro é fixo — usar as dele ou as do catálogo? A decidir.
11. **Honorários confirmados** pela transcrição do áudio do Closer: 3 benefícios (mínimo 3 SM) em 12x no boleto sem
    juros + 30% dos atrasados; só paga se ganhar.
12. **Coisas do escritório que o Ouro não tem:** desqualificado pede nota de 1 a 5 e manda link de avaliação no Google;
    supervisor GPT-4.1 que anota o card e põe etiquetas (👔 ERA CLT, 📄 POSSUI DOCUMENTOS MÉDICOS...); vídeo inicial
    só em horário comercial. Ficam de fora (Ouro fixo), salvo decisão contrária.
13. **Regras do SDR dele** (conferir se o Auxílio v2 já cobre): MEI não desqualifica se teve CLT antes (vai para
    período de graça); AVC/infarto desqualifica; BPC desqualifica; aposentado só após confirmar; advogado só no
    Auxílio-Acidente desqualifica.

**Achados de segurança/defeito (não bloqueiam a migração)**
- Outro token da Helena (`pn_KqUX…`, de outra conta) fixo num nó de mover card.
- Etiquetas de "não sabe ler" e "outro benefício" apontam para ids que não existem mais na conta → esses nós falham calados.
- Quem pede para sair tem **todas** as etiquetas apagadas (`tagsUpdateContact = []`).

**Ainda falta:** o fluxo que **envia** os follow-ups (tempos reais de 1h/24h/72h e textos) e o "☎️ Alerta Notificação Geral".

## 5d. Prompt do Gasparotto × Auxílio-Acidente v2 da biblioteca (comparado em 10/12)

**Decisões do dono (10/12):** a IA continua como **Nayara** — é o **nome do agente** na ativação (preenche o
`{{NOME AGENTE}}` de todas as etapas), nada muda no prompt; ficam as **mídias dele** (as que já usa hoje: vídeo
inicial, como funciona, honorários, 11 objeções, como assinar, contrato assinado, imagem de outros benefícios).

O v2 cobre quase tudo e é mais detalhado (sequela, advogado com contrato, rural/pescador, doença do trabalho,
auxílio-doença ativo, cliente do escritório). O que o prompt dele tem e o v2 não tem:

**A. Conflito — precisa de decisão**
1. **MEI na data do acidente.** Gasparotto: MEI/autônomo que já teve carteira antes vai para o **período de graça**.
   v2 (decisão do dono, 10/12): MEI/autônomo/carnê na data → **desqualifica**. Para o Ouro vale o v2, mas é uma mudança de
   comportamento que o escritório vai notar.
2. **Pedido de ligação/reunião no Closer.** Gasparotto: "vou solicitar à equipe responsável pelas ligações que entre em
   contato" (promete contato). v2: avisa a equipe sem prometer. Fica o v2.

**B. Micro-regras gerais que valem trazer para a biblioteca (servem para todos)**
3. **CLT + MEI ao mesmo tempo na data do acidente não desqualifica** (vale a carteira). O v2 diz "MEI na data → desqualifica"
   sem essa exceção: risco de desqualificar errado quem tinha os dois.
4. **Lead pergunta se pode mandar áudio:** confirmar que pode; nunca dizer que é só por mensagem. (SDR)
5. **Idade não é aposentadoria** ("tenho mais de 65 anos"): não desqualificar por isso. (SDR/Closer)
6. **Nunca dizer que o contrato vai por e-mail.** (Contratos/Assinatura)
7. **Foto de documento (RG/CNH/comprovante) na coleta:** usar os dados da imagem e não pedir reenvio; só pedir por texto se ilegível. (Contratos)
8. **CEP geral (cidade pequena, sem rua):** perguntar rua, bairro e número; com CEP de rua, não perguntar cidade/estado de novo. (Contratos)
9. **Desqualificado: perguntar se outra pessoa da família sofreu acidente** (indicação) — a confirmar se o dono quer como regra geral.

**C. Conteúdo do escritório (vai nas abas dele, não na biblioteca)**
- Honorários (card): 3 benefícios em 12x no boleto sem juros, nunca menos que 3 SM; 30% dos atrasados (70% do cliente);
  tenta todas as instâncias; se perder, não paga nada.
- FAQ: "precisa imprimir todas as folhas? → sim, imprimir, assinar e mandar foto" (fluxo de foto do contrato que avisa o
  grupo); "a empresa não precisa ficar sabendo"; "a equipe ajuda com a documentação médica".
- Dados do escritório, link de avaliação do Google, canal do YouTube e site.
- Objeções: os 11 textos + áudios dele (o v2 já usa OBJEÇÕES do escritório com áudio primeiro).

**D. Já coberto no sistema novo (nada a fazer)**
- Sinais de aviso: videochamada, leadquerreceberaudio, naosabeler, clienteantigo, outrobeneficio, dificuldadenaassinatura,
  muitasobjeções já existem (`app/cerebro/sinais.py`). `gerarcontrato` não é preciso: o contrato é gerado pelo motor.
- Etiqueta `🤖 IA Desativada` liga/desliga a IA (`app/ia_controle.py`), igual ao n8n.
- Período de graça decidido pela conta do sistema, não pelo que o lead acha (igual à "trava de indução" dele).

## 6. Ferramenta

Um script só, igual para todos os antigos (01 a 60 seguem o mesmo molde: `Dashboard`, `Followup`, memória em
`clientes.postgres_conversa`):

```
.venv/Scripts/python -m scripts.migrar_escritorio_antigo --cliente 17 --escritorio af041f5c-… --camadas A,B,C --simular
```

- Lê só com `select` (memória [[pooler-sem-set-de-sessao]]: nada de `SET` de sessão).
- **Nunca escreve** nas tabelas antigas.
- Idempotente: chave = canal + contato; mensagens por `id_externo`; rodar de novo só traz o que faltou (o "delta").
- `--simular` gera um relatório (quantos leads por etapa, quantas mensagens, fatos de 10 leads de amostra) sem gravar.
- `desfazer`: apaga tudo que tiver `origem.importado_de = 'n8n'` daquele escritório.

## 6b. Ativação da conta e do agente (o mesmo onboarding de cliente novo, com 3 cuidados de migração)

Usa os passos que o sistema já tem (`app/gestao/onboarding.py` e a ativação guiada de 5 passos). O que muda para um
cliente que **já está rodando no n8n** é a hora de cada passo: o que mexe no atendimento de hoje fica para a noite da virada.

**Antes da virada (não muda nada para o lead):**
| Passo | O quê | Cuidado de migração |
|---|---|---|
| Plano | escritório no **Ouro** (cobrança/carteira) | definir quem paga a OpenAI (hoje é a chave dele) |
| token | token "IA LawChat" novo, criado pelo token de parceiro e guardado no cofre | **não** revogar o token antigo (`pn_RQUH…`) ainda: o n8n usa. Revogar depois da virada |
| etiquetas | cria as que faltam (📞 SDR, 🛒 Comercial, 📄 Contrato em Elaboração, ✍️ Etapa de Assinatura); reaproveita 🤖 IA DESATIVADA, Desqualificado, Contrato assinado | criar etiqueta não afeta o n8n |
| painel | escolher o `CRM Comercial` e ligar as 6 colunas | só leitura/ligação; nenhum card muda |
| canais / sincronização / usuários | lê os 3 números, dados da empresa, logins da equipe | — |
| zapsign | token da ZapSign dele + modelo `4670f35c…` | o webhook de assinatura do ZapSign só troca na virada |
| Agente — Identidade | nome **Nayara**, número `18991687227` | — |
| Agente — Áudios | **voz própria**: subir as mídias dele (vídeo inicial, como funciona, honorários, 11 objeções, como assinar, contrato assinado) | casar cada uma com o marcador `[[audio:…]]` do v2 |
| Agente — Conteúdo | card de honorários, FAQ, objeções, dados do escritório, link do Google | — |
| Agente — Contrato | modelo ZapSign ligado ao agente | — |
| Avisos | grupo do escritório (`120363404921901308-group`) como destino dos alertas | — |
| Ensaio | importação de teste + 10 leads reais no Laboratório | agente **ainda desligado** |

**webhook (cuidado nº 1):** assim que a assinatura de webhook da Helena apontar para o sistema novo, ele passa a receber
as mensagens junto com o n8n. Dá para criar antes **só com a IA do escritório desligada** (recebe e guarda, não responde)
— isso até ajuda, porque o sistema novo já vai guardando as mensagens novas. *A conferir: escritório com IA desligada
grava a mensagem sem responder.* Se não gravar, o webhook fica para a noite da virada.

**Na noite da virada (cuidados nº 2 e 3):**
1. Desligar no n8n o fluxo principal e o de follow-up do Gasparotto.
2. Rodar a importação do que faltou (delta).
3. Passo **equipe**: criar a 🤖 Comercial IA como **equipe padrão** (muda para onde vão as conversas novas) e mover os
   atendimentos abertos de quem a IA atendeu.
4. Trocar o webhook do ZapSign para o sistema novo (contratos pendentes).
5. **Ligar** o agente (último passo da ativação).
6. Depois das 48 h: revogar o token antigo da Helena, a chave Z-API e o outro token (`pn_KqUX…`); apagar as equipes antigas do funil.

## 6c. "Modo migração": o sistema faz tudo, o dono só aprova cada fase (pedido do dono, 10/12)

Quase tudo dá para puxar sozinho do que já existe:

| Item | De onde vem | Sozinho? |
|---|---|---|
| Conta Helena, número da IA, número operacional | `clientes` linha 17 (LAWChat) + Helena | sim |
| Token da Helena | criado novo pelo token de parceiro (passo `token` do onboarding) | sim |
| Modelo do contrato ZapSign | `clientes.template_contrato` = `4670f35c…` | sim |
| **Token da ZapSign** | **não está no banco**: credencial do n8n "Alex Gasparoto - Zapsing" (id `2Bj7Toe5hlDuD4LV`), cifrada | **sim, pelo servidor** (pedido do dono, 10/12): pela chave SSH `lawchat_vps`, `n8n export:credentials --id=2Bj7Toe5hlDuD4LV --decrypted` dentro do container, com a saída indo direto para o cofre do escritório no sistema novo — o valor nunca aparece na tela, no chat nem em arquivo. A API do n8n não devolve o valor de credencial, por isso tem que ser pelo servidor. **Tentado em 10/12:** a chave `lawchat_vps` só entra em `177.7.60.91`, que roda o sistema novo (Easypanel), sem n8n; o outro servidor conhecido (`72.244.130.82`) recusou a chave. Falta o acesso ao servidor do n8n |
| Chave OpenAI do escritório | `clientes.open_ai_api_key` | sim, se o Ouro usar a chave dele |
| Grupo de avisos | `clientes.id_grupo_lawchat` / fluxo (`120363404921901308-group`) | sim |
| Painel e colunas | Helena (`CRM Comercial`) | sim |
| Nome do agente, mídias, honorários, FAQ, objeções, dados do escritório | prompt e storage do fluxo n8n | sim (mídias: copiar do storage do LAWChat para o do sistema novo) |
| Leads, memória, follow-up, contratos | tabelas do n8n | sim (script de importação) |

Fases, cada uma com **conferir** (só mostra) e **aplicar** (faz), na ordem da seção 6b:
1. Conta (token, etiquetas, painel, números, usuários, ZapSign) → 2. Agente (Nayara, mídias, conteúdo, contrato, desligado)
→ 3. Importação de ensaio + teste → 4. Virada (n8n off, delta, equipe padrão, webhook ZapSign, ligar) → 5. Limpeza (tokens, equipes).

Como fazer (a decidir): (a) uma tela "Migrar cliente antigo" no superadmin, reaproveitando as rotas
`/admin/escritorios/{id}/onboarding/conferir|avancar` e a ativação do agente; ou (b) um script que eu rodo fase por fase
e mostro o resultado antes de seguir. A (a) serve para os outros clientes antigos depois; a (b) é mais rápida para o piloto.
**Recomendação:** começar pela (b) no Gasparotto, escrita já em funções separadas por fase; depois do piloto, a tela (a)
só chama essas mesmas funções. Assim as surpresas do piloto se resolvem antes de virar tela, sem refazer trabalho.

## 6d. Marcar o que foi importado e filtrar no dashboard (pedido do dono, 10/12)

A importação traz milhares de leads antigos; os números do dashboard (funil, placar, follow-up, consumo) não podem
misturar isso com o atendimento da IA nova.
- **Marca:** todo lead importado leva `agentesia_leads.origem.importado_de` = `'n8n'` (fluxos por escritório, como o
  Gasparotto) ou `'weaver'` (fluxos 99), mais `importado_em` e o id antigo. Mensagens, etapas, follow-ups e contratos
  ficam ligados ao lead, então herdam a marca pelo lead (as mensagens importadas também têm `id_externo = 'n8n:…'`).
- **Filtro:** chip pequeno no topo dos dashboards — **Todos · IA N8N · IA Weaver** (e o atendimento nativo da IA nova).
  Padrão: só a IA nova, para os números de hoje não mudarem.
- **Atenção:** lead importado que volta a conversar continua marcado como importado; o filtro separa pela origem do lead,
  não pela data da mensagem.

## 6e. Cronograma (estimativa de 10/12)

**Volume do Gasparotto:** 6.946 leads (cadastro), ~60 mil mensagens de memória (sem IA desativada e contrato
assinado), ~4 mil follow-ups, ~40 contratos pendentes, ~800 atendimentos abertos na Helena para mover.

**Construção (dias de trabalho):**
| Fase | O quê | Estimativa |
|---|---|---|
| 1. Conta | onboarding (token, etiquetas, painel, números, usuários, ZapSign) — já existe, é conferir e aplicar | 0,5 dia |
| 2. Agente | Nayara, mídias dele (copiar e casar com os marcadores), honorários, FAQ, objeções, avisos | 1 dia |
| 3a. Script de importação | cadastro, memória limpa (separar equipe × IA, datas pelo histórico), follow-up, contratos, marca de origem, `--simular` e desfazer | 2 dias |
| 3b. Motor | "primeira leitura" da conversa antiga + testes | 1 dia |
| 3c. Dashboard | marca de origem + filtro Todos · IA N8N · IA Weaver | 0,5–1 dia |
| 3d. ZapSign | casar a assinatura pendente pelo id antigo | 0,5 dia |
| 3e. Helena | mover atendimentos para a 🤖 Comercial IA + etiquetas, com "antes" guardado | 0,5 dia |
| 4. Ensaio | importação de teste + 10 leads reais no Laboratório + ajustes | 1 dia |
| **Total** | | **7 a 8 dias de trabalho** |

**Execução (tempo de máquina):**
| Etapa | Volume | Tempo |
|---|---|---|
| Ler as tabelas antigas | ~7 mil leads, ~130 mil linhas de memória | ~5 min |
| Gravar no sistema novo | ~7 mil leads + ~60 mil mensagens, em lotes | ~5–10 min |
| Helena (mover atendimentos, etiquetas) | ~800 atendimentos, até ~4 mil etiquetas, em ritmo baixo | ~20–40 min |
| Copiar as mídias | ~20 arquivos | ~2 min |
| Ficha (primeira leitura) | só quando o lead volta | segundos por lead, ao longo dos dias |

**Noite da virada:** ~1 a 1,5 h no total; o lead fica sem resposta só entre desligar o n8n e ligar a IA (~30–45 min).
De madrugada isso é pouco: nos últimos 7 dias foram ~54 leads ativos na semana, então de 0 a 2 mensagens nessa janela,
que o sistema novo responde ao ligar (se o webhook já estiver recebendo com a IA desligada).

**Calendário:** ~1,5 a 2 semanas — 7–8 dias de construção, a noite da virada e 48 h de vigia. Os próximos clientes antigos
saem bem mais rápido (~1 dia cada), porque o script e a tela já vão existir.

## 6f. Versão de 3 horas (pedido do dono, 10/12: "não tem como demorar mais de 3 horas")

Cabe em ~3 h cortando o que não é essencial para o lead continuar a conversa. O resto vem depois, sem afetar o lead.

| Hora | O quê | Quem |
|---|---|---|
| 0:00–0:15 | Fase 1 — conta: conferir e aplicar o onboarding (token novo, etiquetas, painel `CRM Comercial`, números, usuários). ZapSign: o token que o dono colar | eu (dono aprova) |
| 0:15–0:45 | Fase 2 — agente: Auxílio v2, nome Nayara, número `18991687227`, mídias dele copiadas e ligadas aos marcadores, honorários, FAQ, objeções, dados do escritório, grupo de avisos. **Desligado** | eu |
| 0:45–1:45 | Script de importação: cadastro dos 6.946 (etapa + estado + sessão + card + **marca de origem**), memória limpa (equipe × IA separadas) dos 4.273 que a IA atende, `--simular` → aprovar → gravar | eu (dono aprova o simular) |
| 1:45–2:10 | Ensaio no Laboratório com 5 leads reais (sdr, período de graça, closer, contrato, um que sumiu há semanas) | eu + dono olha |
| 2:10–3:00 | Virada: n8n off → delta → 🤖 Comercial IA padrão + mover atendimentos → ligar a Nayara → olhar os primeiros que escreverem | eu + dono (n8n) |

**Fica para depois (não muda nada para o lead):**
- **Filtro do dashboard** (Todos · IA N8N · IA Weaver): os dados já entram **marcados**; a tela do filtro vem depois. Até lá, os
  números do dashboard do Gasparotto misturam os importados. *Dá para fazer em paralelo numa outra sessão.*
- **Primeira leitura da ficha:** com "a IA manda", a conversa importada já basta para a Nayara continuar; a ficha se
  preenche aos poucos nos próximos turnos.
- **Follow-up pela metade:** quem estava no meio dos lembretes do n8n só volta a receber quando conversar de novo.
- **Contratos pendentes no ZapSign:** deixar **só o fluxo de contrato assinado do n8n ligado** por uns dias (opção b da 5c).
- **Datas exatas na memória:** hora estimada pela ordem; casar com `historico_mensagens` depois.
- Tela de migração para os próximos clientes; apagar equipes antigas; revogar tokens.

**O que precisa do dono durante as 3 h:** o token da ZapSign no painel; aprovar o `--simular`; **desligar no n8n** o
fluxo principal e o de follow-up do Gasparotto na hora da virada (não tenho acesso ao n8n — alternativa: eu removo a
assinatura de webhook da Helena que aponta para o n8n, mas o follow-up do n8n continuaria mandando).

## 6g. O script pronto: `scripts/migrar_n8n.py` (escrito em 10/12, testado só no simular)

Subcomandos (sem `--gravar` só mostram): `importar`, `midias [--transcrever]`, `helena`, `desfazer`.
Detalhes no cabeçalho do arquivo; testes em `tests/test_migrar_n8n.py` (9 passam).

**Simulação real de 10/12 (só leitura):** 6.945 leads; 4.218 com conversa; **64.080 mensagens** (lead 25.362, IA 38.711,
automação 7; texto 58.848, vídeo 4.526, áudio 364, imagem 342). As 15 mídias do prompt baixaram e casaram com as partes do
roteiro do Auxílio v2. **Atenção:** `videoassinarcontrato.mp4` tem 19 MB (> 16 MB do WhatsApp): o script pula; comprimir antes.

**Cuidados que o script já cobre:**
- mensagens do lead entram presas a um turno fechado (`descartado`, motivo `importado_n8n`) → o motor não responde a elas;
- `id_externo = n8n:<tabela>:<id>` → rodar de novo não duplica (é o "delta" da virada);
- lead que nasceu no sistema novo não é tocado; desfazer apaga só o que tem `origem.importado_de = 'n8n'`;
- a origem é lida em transação só de leitura (nenhum `SET`).

**Como rodar de verdade (ordem):**
```
# variáveis: AGENTESIA_BANCO_URL (destino), N8N_ORIGEM_PG_URL (LAWChat), N8N_MEMORIA_PG_URL (memória)
python -m scripts.migrar_n8n midias   --cliente 17 --escritorio af041f5c-ea00-48a5-9bf4-048217d35da5 --gravar --transcrever
python -m scripts.migrar_n8n importar --cliente 17 --escritorio af041f5c-… --amostra 10 --gravar   # ensaio
python -m scripts.migrar_n8n importar --cliente 17 --escritorio af041f5c-… --gravar                # tudo
python -m scripts.migrar_n8n importar --cliente 17 --escritorio af041f5c-… --gravar                # delta, na virada
python -m scripts.migrar_n8n helena   --cliente 17 --escritorio af041f5c-… --gravar                # na virada
```
Pré-requisitos: onboarding da conta feito (token, número, equipe 🤖 Comercial IA) e o agente Auxílio v2 "Nayara" criado
(desligado) — o script para com mensagem clara se faltar.

**Ordem na madrugada (sugestão do dono + cuidado):** importar tudo → ligar o **recebimento** (webhook) com a IA ainda
desligada → desligar o n8n → rodar o delta → **ligar a IA**. Se a IA ligar antes de o n8n desligar, os dois respondem o mesmo
lead nesse intervalo.

## 6h. Revisão de falhas (10/12, noite) — o que podia passar e como ficou

**Corrigido no script:**
| # | Falha | Efeito se passasse | Correção |
|---|---|---|---|
| 1 | No "delta", lead que mudou de "IA desativada" para ativo recebia a conversa **sem turno** | a IA responderia a mensagens antigas como se fossem novas | toda mensagem importada do lead entra presa a um turno fechado, sempre |
| 2 | Delta não acompanhava a etapa: lead que andou no n8n depois da importação ficava na etapa velha | Nayara continuaria do ponto errado | `--atualizar`: segue etapa e estado do n8n (também para quem assinar pelo fluxo de contrato do n8n depois) |
| 3 | Lead que escreve com o recebimento ligado (IA desligada) nasce no sistema novo e a importação **pulava** ele | perderia toda a conversa antiga | lead sem nenhuma resposta da IA nova é **adotado**: ganha a marca, a etapa e a conversa antiga |
| 4 | Helena: usava o `id_chat` do Dashboard (1ª conversa, quase sempre encerrada) | não moveria os atendimentos abertos de verdade | procura o atendimento aberto pelo contato (telefone) |
| 5 | Helena: movia também quem a equipe atende (IA desativada) | tiraria conversa da mão da atendente | pausados ficam onde estão (`--incluir-pausados` para mover) |
| 6 | **41 leads ativos no Dashboard têm a etiqueta 🤖 IA DESATIVADA na Helena** (medido) | ao mexer em qualquer etiqueta, o sistema desligaria a IA deles; ou a IA falaria com quem a equipe desligou | a etiqueta vale: o passo `helena` pausa esses 41 |
| 7 | Mídia antiga aparecia para a IA só como "[vídeo enviado: …]" | formato diferente do resto do sistema | `texto_extraido` no padrão do sistema ("[Você enviou um vídeo ao lead: …]") |
| 8 | Vídeo de assinatura com 19 MB | o WhatsApp não entrega | o script pula e avisa; comprimir antes |

**Conferido no código e está ok:** follow-up só nasce depois de uma resposta da IA nova (importar não dispara lembrete em
massa); lead pausado/encerrado fica calado; a IA não depende da equipe do atendimento para responder.

**Decidido pelo dono (10/12, noite):** quem fica calado **fica calado** (sem aviso); as 3 partes sem gravação ficam **em
texto** (o passo `midias` põe o produto em voz própria com essas 3 em texto); a variável `" Estado"` **é aceita** (o sistema
agora guarda o nome da variável exatamente como está no modelo — `app/contrato/dados.py`, `modelos.py`, `canal/zapsign.py`
e a tela `useZapsign.ts`); o filtro fica **no Placar da IA** (seletor Todos · IA nova · IA N8N · IA Weaver, já feito —
`rotas_placar.py` aceita `origem=`); o saldo vai para a carteira do escritório (o dono muda).

**Precisa de decisão / ação fora do script (itens 2, 3, 4, 5 e 6 acima já resolvidos):**
1. **Equipe padrão da conta:** a Helena não tem equipe padrão por número — a 🤖 Comercial IA como padrão vale para os
   **3 números**, inclusive o operacional (`18991518791`). Como a IA responde em qualquer equipe, a recomendação é **não**
   trocar a padrão (deixar 📞 SDR) e só mover os atendimentos de quem a IA atende. Apagar as equipes antigas também fica em espera.
2. **Quem vê quem fica calado:** desqualificado (790), contrato assinado (90) e IA desativada (~2.600) que escreverem de novo
   não recebem resposta da IA nem aviso. Hoje o n8n também não respondia, mas a conversa caía na equipe de humanos. Precisa
   de alguém olhando a fila (ou um aviso "lead encerrado voltou a escrever").
3. **Voz própria no produto:** as gravações dele só valem com o produto no modo "voz própria". Três partes do roteiro v2
   não têm gravação dele (Objeção - Me enviar um áudio, Objeção - Você é robô, Como Fazer a Assinatura): marcar essas
   partes "em texto" ou gravar.
4. **Contrato na ZapSign:** o modelo dele (`4670f35c…`) usa variáveis com nomes próprios, uma delas com espaço na frente
   (`" Estado"`). Conferir o casamento dos campos no passo Contrato antes de gerar o primeiro contrato.
5. **Dashboards:** turnos importados (`descartado`, motivo `importado_n8n`), mensagens e etapas antigas entram nos gráficos até
   o filtro existir. Todas as telas que contam turnos/mensagens precisam excluir `origem.importado_de` (não só a de leads).
6. **Saldo/consumo:** no Ouro a IA gasta da carteira do escritório; sem saldo ela para. Conferir antes de ligar.
7. **Voltar para o n8n:** o que o lead conversou com a Nayara nesse meio-tempo não volta para a memória do n8n.
8. **Chaves expostas** na conversa (Supabase, Helena, Z-API): revogar depois da virada.

## 7. Virada (passo a passo)

1. **Preparar o novo**: ligar o número `5518991687227` (canal), ativar o produto Auxílio v2, apontar o CRM para os
   **mesmos painel e etapas** da Helena (`clientes.crm_*` da linha 17), mídias e follow-ups.
2. **Ensaio**: rodar `--simular`; depois importar de verdade com a IA do escritório desligada e testar no Laboratório
   10 leads reais (sdr, closer, contrato, período de graça): a IA tem que continuar do ponto, sem repetir pergunta
   (checklist de [[problemas-recorrentes-agentes]]).
3. **Noite da virada**: desligar o fluxo e o follow-up do Gasparotto no n8n → rodar o delta → trocar o webhook da Helena
   para o sistema novo → ligar a IA.
4. **48 h de vigia**: `vigia_erros.py` + placar; olhar os primeiros 20 leads que voltarem a escrever.
5. **Voltar atrás**: re-apontar o webhook para o n8n. Como nada antigo foi alterado, o n8n continua de onde parou.

## 8. O que ainda falta olhar

- O **fluxo n8n próprio do Gasparotto** não está nas pastas locais (só os fluxos GERAL e WEAVER). Exportar para confirmar:
  tempos do follow-up, o que leva a `iadesativada`, o que cada ferramenta grava. O de→para acima foi inferido das colunas e dos dados.
- Os demais clientes antigos: rodar o `--simular` de cada um antes de prometer data.
