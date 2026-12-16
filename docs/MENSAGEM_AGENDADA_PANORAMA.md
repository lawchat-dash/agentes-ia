# Mensagem Agendada — panorama e desenho da reconstrução (16/12)

Análise do projeto `Mensagem-Agendada-main` (repo `lawchat-dash/Mensagem-Agendada`, ~11 mil linhas, Node puro, sem framework)
e de como trazê-lo para a plataforma nova como app separado no Easypanel, para **todas as contas, com ou sem IA, em
qualquer plano** (não gasta token).

---

## 1. Como funciona hoje

**Entrada.** Um botão na conversa da Helena abre o site com
`?id_da_conta=…&id_do_usuario=…&id_da_sessão=…`. Sem `id_da_conta` aparece a "tela de acesso" (um aviso, **não um login**:
não tem senha nem verificação). A rota `Informaçoes` busca na Helena o nome do usuário, o canal, o telefone do contato e o
`Provider` do canal.

**Dois sistemas na mesma tela, escolhidos pelo `Provider`:**

| | Meta (API oficial) | Z-API (não oficial) |
|---|---|---|
| Abas | Agendar Mensagem, Agendar Template, Agendar Sequência, Templates, Dashboard (só admin) | Agendar Mensagens, Agendar Sequência, Modelo de Mensagem |
| O que envia | só template aprovado (até a "mensagem" é um template) | texto livre + anexo (imagem, vídeo, áudio, documento, gravação ao vivo) |
| Modelos | templates da Meta via Helena, cache de 24 h | modelos próprios (sem aprovação), com anexo |
| Como sai | `POST /chat/v1/send/template` (abre atendimento novo; força a equipe atual) | `POST /chat/v1/session/{id}/message` dentro da sessão; anexo em 3 passos de upload |

**Sequência** = lista de passos `qtd × unidade` (hora/dia/mês=720 h) **contados a partir do gatilho** (não do passo anterior),
empurrados para dentro de uma **janela útil** (dias da semana + De/Até, fuso de São Paulo; padrão seg–sex 08–20). Ao agendar,
todos os passos viram linhas na fila de uma vez.

**Notas.** Todo agendamento (e todo cancelamento) deixa uma **nota interna** na sessão da Helena: data, "em X dias", texto
(áudio aparece só como "um áudio"), e na sequência um bloco por passo.

**Motor de envio** (`api/envio.js` + `worker.js`): a cada 60 s chama o RPC `mensagemagendada_pega_fila`
(`for update skip locked`), envia pela Helena e marca `sent` / `failed` / adia. 19 rotas `/webhook/*` (espelho Meta × Z-API) +
`VerFila` (Dashboard) + `CancelarMensagem`.

**Banco:** dois projetos Supabase. `clientes` (projeto "Lawchat", com o `api_lawchat` = token Helena de cada cliente) e as
tabelas `mensagemagendada_*` (projeto "LawChat - Projetos"): fila, mídia da fila, sequências Meta, sequências Z-API, modelos
Z-API + mídia, cache de templates, usuários, logs.

---

## 2. O que vale levar (é bom e foi aprendido na dor)

1. **Nunca reenviar depois que a Helena aceitou.** Grava "ENVIANDO AGORA" antes de chamar; se o processo morrer (o Easypanel
   mata em 10 s no deploy), o item fica para conferir, não é reenviado. Item preso e visível > mensagem em dobro.
2. **Erro classificado:** timeout = "não sei se chegou" (trava); 429/5xx = adia sem gastar tentativa; 4xx = falha.
3. **Mensagem velha demais não sai** (padrão 24 h de atraso → falha com motivo).
4. **Cancelar é UPDATE condicional** (`status = pendente` no WHERE) — o banco decide a corrida com o motor; nota de
   cancelamento só depois de cancelar de verdade.
5. **Template oficial mantém o contato na equipe dele** (lê a equipe/atendente da conversa mais recente e manda em
   `options`), senão cai na regra de entrada da conta (caía na SDR).
6. **Falha aparece na tela** (chip vermelho, motivo traduzido: "o WhatsApp recusou", "passou do horário"…).
7. **Confirmar a entrega:** a Helena responde `QUEUED`; 200 não é enviado. (A plataforma nova já tem `status_da_mensagem`.)
8. **Janela útil + passos contados do gatilho**, com validação da janela antes de gravar qualquer passo.
9. **Nota interna** na conversa a cada agendamento/cancelamento.

## 3. As gambiarras (o que não levar)

| Problema | Consequência | Na reconstrução |
|---|---|---|
| **Sem autenticação**: quem souber o `id_da_conta` agenda em nome do escritório; admin = um companyId fixo no código | risco real de segurança | login do painel + link assinado no botão da Helena (como o Analista) |
| **Token Helena copiado em cada linha da fila** (`api_lawchat`) | token espalhado; trocar o token quebra o que já está agendado | token só no cofre do escritório (já é assim em `agentesia_escritorios`) |
| **Dois Supabases** + tabela `clientes` separada | conta precisa estar "habilitada" em outro banco | tudo em `agentesia_*` no banco de produção |
| **Dois sistemas duplicados** (Meta × Z-API): tabelas, rotas e telas em espelho | 19 rotas, `app.js` de 3.177 linhas | um sistema só; o **tipo do canal** (já temos `oficial`/`nao_oficial`) decide o que a tela oferece |
| **Sequência = JSON numa coluna**, sem "execução" | não dá para saber "quais leads estão na sequência X", nem cancelar a sequência inteira de um lead, nem medir | tabela de execuções (sequência aplicada a um lead) |
| **Sem etiqueta e sem parar quando o lead responde** | sequência continua mandando para quem já respondeu | etiqueta na execução + parada por resposta |
| **Anexo em base64 dentro do Postgres** (até 15 MB) | estoura `statement_timeout`, incha o banco | arquivo no storage que já usamos; fila guarda só a URL |
| `processing` com 3 significados pelo prefixo do `last_error`; `attempts <= 2` travando o motor | regras frágeis em texto | status próprios: `pendente`, `enviando`, `aguardando`, `conferir`, `enviada`, `entregue`, `lida`, `falhou`, `cancelada` |
| Sequência Meta sem nome; cache local (localStorage) na tela | aparece "Sequência" em outro navegador; visão parcial | tudo do servidor |
| "Mês" = 720 h fixas | 31/01 + 1 mês cai em 02/03 | mês de calendário |
| Métrica só no Dashboard (500 últimos, filtro por UserId cru) | não mede nada | métricas reais (seção 6) |

---

## 4. Desenho proposto

### 4.1 Onde roda

- **App separado no Easypanel** (`agendador`), no **mesmo repositório**, em Python como o resto (`Dockerfile.agendador`,
  igual ao `Dockerfile.analista`): uma API pequena + o **motor** (laço de 60 s). Separado para que travar/deployar a IA não
  pare os envios, e vice-versa.
- Banco: produção (`agentesia_*`), pool pequeno (no máx. 2 conexões; sem `SET` de sessão no pooler).
- Envio: reaproveita `app/canal/helena_conta.py` (`enviar_no_atendimento` com texto ou `fileUrl`, `enviar_modelo_no_atendimento`,
  `status_da_mensagem`, `etiquetar`, `nota`, `modelos_do_canal`, `canais`). `sem_lawchat` já impede "LawChat" ao lead.

### 4.2 Banco (migração 029, com `desfazer_029.sql`) — construído 16/12

Como ficou (detalhe e implantação em [MENSAGEM_AGENDADA.md](MENSAGEM_AGENDADA.md)):

- `agentesia_agendador_modelos` — modelos próprios (número não oficial): texto + mídia (URL do storage).
- `agentesia_agendador_sequencias` — nome, tipo de número, **passos em jsonb** (só URL de mídia, nunca base64; editar
  não muda o que já foi agendado, porque o conteúdo é copiado para a fila), janela útil, **etiqueta**, **parar ao
  responder**, ativa/arquivada.
- `agentesia_agendador_execucoes` — a sequência aplicada a UM contato: situação `ativa`, `concluida`, `cancelada`,
  `respondeu`, `com_falha`.
- `agentesia_agendador_itens` — **a fila**: situação `pendente`, `enviando`, `aguardando`, `conferir`, `enviada`,
  `entregue`, `lida`, `falhou`, `cancelada`; `envio_iniciado_em` gravado antes da Helena; `respondeu_em` para a métrica.
- Reserva por `update ... for update skip locked` direto no código (sem RPC e sem o `attempts <= 2`).

### 4.3 Regras por tipo de canal

- **Oficial** (`tipo = oficial`): a tela lista os **templates aprovados daquele número** (`modelos_do_canal`), com campos para
  as variáveis. Texto livre só é oferecido se, **na hora do envio**, o lead tiver falado nas últimas 24 h; fora disso o passo
  precisa ser template. Mantém o contato na equipe dele (regra 5 da seção 2).
- **Não oficial**: texto, áudio, imagem, documento (e vídeo), modelos próprios, gravação de áudio na tela.
- Agendar entre datas: escolher data/hora avulsa **ou** sequência por passos (a partir de agora ou de uma data inicial).

### 4.4 Sequência com etiqueta e nota

1. Agendou → cria a execução, grava todos os passos na fila, **põe a etiqueta** no contato e deixa a **nota** com todos os
   horários.
2. Cada passo enviado → atualiza a execução (e a métrica).
3. Último passo enviado → execução `concluida`, **tira a etiqueta** (opcional: troca por "Sequência <nome> concluída") e nota.
4. Cancelou (um passo ou a sequência inteira) → cancela o que está pendente, tira a etiqueta, nota de cancelamento.
5. **Lead respondeu** (se "parar ao responder") → cancela o resto, tira a etiqueta, nota "sequência parada: o lead respondeu".

> **Decidido 16/12: parar ao responder entra na 1ª versão.**
>
> Como: o **agendador tem o próprio webhook** na Helena (`garantir_assinatura`, já usado pela IA), assinado em toda conta
> que usa o Mensagem Agendada. Ele só olha "mensagem recebida do contato X no canal Y → tem execução ativa com parar ao
> responder?" e cancela. **O `pipeline.py` da IA não muda**: ele continua descartando canal sem agente
> (`canal_sem_agente`, regra de 14/12), e o agendador não grava lead, mensagem nem turno — só a execução e a fila.
> Mensagem enviada pela equipe ou pela IA não conta como resposta; só a do contato.

### 4.5 Acesso (todas as contas, qualquer plano)

- **Dentro do painel novo**: item de menu "Mensagens agendadas", com o login que já existe (e-mail + senha). Liberado em
  todos os planos, inclusive para escritório sem agente.
- **Pelo botão na conversa da Helena** (o uso de hoje): tela leve aberta com os ids da sessão, validada como no Analista
  (a conta é de um escritório nosso e o contato é desse escritório) + chave/link assinado — acaba o "quem souber o id agenda".
- Pré-requisito: o escritório precisa existir em `agentesia_escritorios` com o token da Helena. Conferir se as contas que
  usam o Mensagem Agendada hoje e não têm IA já estão cadastradas (a sincronização do superadmin cria as contas).

---

## 5. Telas (painel)

1. **Mensagens agendadas (índice)** — a tela principal pedida: tudo que o sistema programou no escritório. Colunas: quando,
   contato, canal, tipo (texto/áudio/imagem/doc/template), origem (avulsa ou sequência X · passo 2/5), quem agendou,
   situação. Filtros: período, situação (com "só problemas" em destaque), canal, usuário, sequência. Ações: cancelar, abrir a
   conversa, ver conteúdo. Cartões no topo: hoje, próximos 7 dias, falhas a conferir.
2. **Sequências** — lista com contadores (ativas agora, concluídas, paradas por resposta); editor de passos (arrastar para
   reordenar, janela útil, etiqueta, parar ao responder); "ver leads nesta sequência".
3. **Modelos** — modelos próprios (não oficial) e, só para leitura, os templates aprovados do número oficial.
4. **Na conversa / ficha do lead** — "2 agendados para este contato" + agendar ali mesmo (o que o botão da Helena faz hoje).

## 6. Métricas (custo zero de token)

Nascem primeiro no Placar (superadmin), depois vão para o cliente:

- agendadas, enviadas, **entregues, lidas**, falhas (por motivo), canceladas — por dia, canal, usuário;
- **taxa de resposta**: lead respondeu até 24 h / 72 h depois de um envio agendado;
- sequências: execuções iniciadas, concluídas, paradas por resposta (= a sequência funcionou), canceladas; em qual passo o
  lead responde mais;
- tempo médio entre o horário marcado e o envio real (saúde do motor).

## 7. Migração do sistema atual

1. Subir o novo com o motor **desligado**.
2. Copiar modelos Z-API, sequências (Meta e Z-API) e a fila **pendente** (mídia base64 → storage), em lote com no máximo
   2 conexões e pausa.
3. Desligar o worker antigo e ligar o novo **no mesmo minuto** — nunca os dois ligados (os dois consumiriam a fila).
4. Trocar o link do botão na Helena para o app novo.

## 8. Decisões em aberto

1. ~~Parar ao responder~~ — **decidido 16/12: entra na 1ª versão**, por webhook próprio do agendador (seção 4.4).
2. Etiqueta ao concluir: só tirar a "ativa" ou trocar por "concluída"?
3. Quem vê o quê: cada usuário vê só o que agendou ou o escritório inteiro vê tudo (hoje o Dashboard é só do admin)?
4. Sem atendimento aberto (só o telefone): permitir agendar? No oficial dá (template abre atendimento); no não oficial
   precisa abrir sessão.
5. Limites por escritório (ex.: quantos envios agendados por dia) para não queimar número não oficial.
