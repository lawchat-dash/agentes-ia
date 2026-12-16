# Mensagem Agendada — como funciona e como colocar no ar (16/12)

Reconstrução do repo antigo `lawchat-dash/Mensagem-Agendada` (Node puro, n8n portado) dentro da plataforma.
Análise e decisões: [MENSAGEM_AGENDADA_PANORAMA.md](MENSAGEM_AGENDADA_PANORAMA.md).
Vale para **todo escritório, com ou sem IA, em qualquer plano** (não gasta token).

## Peças

| Peça | Onde | O que faz |
|---|---|---|
| Banco | `db/migracoes/029_agentesia_agendador.sql` (desfazer: `desfazer_029.sql`) | modelos próprios, sequências, execuções (sequência aplicada a um contato) e a fila |
| Regras | `app/agendador/regras.py` | janela útil, horário de cada passo (conta do início; mês de calendário), validação, textos das notas, motivos legíveis |
| Banco (código) | `app/agendador/banco.py` | reserva atômica (`for update skip locked`), cancelar condicional, presos, métricas |
| Serviço | `app/agendador/servico.py` | agendar, sequência (etiqueta + nota + webhook), cancelar, parar quando o lead responde, subir arquivo (áudio → Ogg, vídeo → MP4) |
| Motor | `app/agendador/envio.py` | a cada 60 s envia o que venceu; nunca reenvia o que talvez saiu |
| App Easypanel | `app/entrada_agendador.py` + `Dockerfile.agendador` | tela do botão da conversa, webhook próprio, motor |
| Tela do botão | `app/agendador/tela.html` | mesmo visual do Resumo de conversas: cartões por tipo (texto, áudio, imagem, vídeo, documento, modelo) que abrem a janela de composição com prévia; sequências; agendados |
| Painel | `app/gestao/rotas_agendador.py` + `painel/src/telas/MensagensAgendadas.tsx` | **Ferramentas › Mensagens agendadas** (`/ferramentas/mensagens-agendadas`): a ferramenta completa — sequências (lista com uma cor por sequência + detalhe com números por mensagem e contatos), modelos, fila e resultados. **Relatórios › Mensagens agendadas** (`/relatorios/mensagens-agendadas`): só fila de envio e resultados, com atalho para a ferramenta |
| Follow-up da IA | `app/followup/servico.py` (`tem_mensagem_agendada`) | contato com mensagem na fila ou sequência rodando: o toque do follow-up da IA é cancelado (`mensagem_agendada`), como em `equipe_falou` |
| Cliente Helena | `app/canal/helena_conta.py` | novos: `sessao_completa`, `enviar_por_numero`; `garantir_assinatura` aceita outro nome/eventos |
| Testes | `tests/test_agendador.py` (18, um com banco) | `AGENTESIA_TESTE_PG_URL=... pytest tests/test_agendador.py` |
| Demonstração | `app/agendador/demo.py` | a tela do botão sem banco nem Helena: `uvicorn app.agendador.demo:app --port 8033` |

## Como o envio funciona

1. **Agendar** grava na fila (`agentesia_agendador_itens`) e deixa nota no atendimento. Sequência grava todos os
   passos numa transação, cria a execução, põe a etiqueta no contato e confere o webhook do agendador na conta.
2. **Motor** (`AGENTESIA_AGENDADOR_MOTOR=1`), a cada `AGENTESIA_AGENDADOR_INTERVALO_S` (60 s):
   - recupera presos: `enviando` com lock vencido **sem** marca de início volta para a fila; **com** marca vai para
     `conferir` (o servidor caiu no meio: ninguém sabe se saiu);
   - reserva 4 por vez (`for update skip locked`) e envia; grava `envio_iniciado_em` **antes** de chamar a Helena
     (não gravou = não envia);
   - número comum: `POST chat/v1/session/{id}/message` (texto ou `fileUrl`; arquivo + legenda = duas mensagens);
     sem atendimento: `POST chat/v1/message/send` com `forceStartSession`;
   - número oficial: modelo aprovado sempre sai; texto/mídia só com a janela de 24 h aberta (`windowStatus`);
   - desfecho: `enviada` · timeout no POST → `conferir` · 429/5xx/sem conexão → `aguardando` (até 4 tentativas) ·
     4xx → `falhou` · mais de 24 h de atraso → `falhou` ("atrasou demais");
   - fecha execuções terminadas (concluída ou com falha): tira a etiqueta e anota;
   - a cada 5 rodadas consulta a entrega do que saiu sem confirmação (`entregue`/`lida`).
3. **Webhook próprio** (`POST /webhook/{id_escritorio}?segredo=…`, assinatura "LawChat Mensagem Agendada" na Helena,
   eventos `MESSAGE_RECEIVED` e `MESSAGE_UPDATED`):
   - mensagem **do contato** → marca "respondeu" nos envios dos últimos 7 dias e **para** as sequências com
     "parar ao responder" (cancela o resto, tira a etiqueta, nota "o contato respondeu");
   - mensagem da equipe, da IA, resposta automática ou "mensagem não chegou" não contam;
   - status de entrega → `entregue` / `lida` / `falhou`.
   - O pipeline da IA **não muda**: canal sem agente continua ignorado lá (regra de 14/12).

## Colocar no ar

1. **Migração**: aplicar `db/migracoes/029_agentesia_agendador.sql` no projeto de produção (só acrescenta; pode rodar
   com tudo no ar).
2. **Storage**: as mídias vão para o mesmo bucket da biblioteca (pasta `agendador/{escritório}/`). O app agendador
   precisa das mesmas variáveis de mídia do painel (`AGENTESIA_MIDIA_ARMAZENAMENTO=supabase`,
   `AGENTESIA_SUPABASE_URL`, `AGENTESIA_SUPABASE_SERVICE_KEY`, `AGENTESIA_MIDIA_BUCKET`).
3. **Easypanel → novo App "agendador"**: mesmo repositório, build por `Dockerfile.agendador`, porta 8000, domínio
   com HTTPS. Variáveis:

   ```
   AGENTESIA_BANCO_URL=<o mesmo do painel>
   AGENTESIA_AGENDADOR_URL_PUBLICA=https://<domínio do app agendador>
   AGENTESIA_WEBHOOK_SEGREDO=<o mesmo do app ia>
   AGENTESIA_AGENDADOR_MOTOR=1
   AGENTESIA_AGENDADOR_CONEXOES=2
   + as variáveis de mídia do passo 2
   ```

   Opcionais: `AGENTESIA_AGENDADOR_INTERVALO_S` (60), `_CONCORRENCIA` (4), `_LOCK_MIN` (15), `_IDADE_MAX_H` (24),
   `_MAX_TENTATIVAS` (4), `_LIMITE_RODADA` (200), `AGENTESIA_AGENDADOR_CHAVE` (exige `?chave=` na tela).
   **Uma instância só** com o motor ligado (a reserva é atômica, mas não há motivo para duas).
4. **App painel**: acrescentar `AGENTESIA_AGENDADOR_URL_PUBLICA` (o painel liga o webhook ao iniciar sequência e
   mostra o aviso se faltar) e as variáveis de mídia (já existem).
5. **Botão na Helena**: trocar o link do botão do sistema antigo para
   `https://<domínio do agendador>/?id_da_conta={{companyId}}&id_da_sessao={{sessionId}}&id_do_usuario={{userId}}`
   (aceita também `id_da_sessão` e `id_do_atendimento`, como o link antigo).
6. **Migração do sistema antigo** (pendente, ver abaixo) e só então desligar o worker antigo
   (`WORKER_ATIVO=false` no app antigo) **no mesmo minuto** em que o motor novo liga. Nunca os dois ligados.

## Lead com e sem IA

- **Sem IA** (número sem agente, conta sem IA): o agendador não precisa de lead nem de agente; usa o atendimento e o
  telefone. O pipeline da IA continua ignorando esse número.
- **Com IA**: o que o agendador manda chega no pipeline como mensagem de API e é gravado como `automacao` (a IA vê na
  conversa). Enquanto o contato tiver mensagem agendada por sair ou sequência rodando, o follow-up da IA não manda
  nada (o toque é cancelado com o motivo `mensagem_agendada`). Se o lead responder, a IA responde normalmente e a
  sequência com "parar ao responder" para.

## Número oficial, sequência por número e Biblioteca (16/12, à tarde)

- **Janela de 24 h**: no número oficial, com a janela aberta, dá para agendar mensagem comum (texto, áudio, imagem, vídeo,
  documento) até a hora em que ela fecha (última mensagem do contato + 24 h, lida na Helena). Fora dela, só modelo
  aprovado. A tela do botão mostra os modelos do número (situação e categoria) e bloqueia no calendário o que passa do
  fechamento; o servidor confere de novo (`Agendador._conferir_oficial`) e o motor confere na hora do envio.
- **Sequência do número oficial**: só modelos aprovados (`regras.passos_limpos`). Pode ser montada direto no botão
  ("Montar sequência") e já começar no contato.
- **Sequência presa ao número** (`agentesia_agendador_sequencias.id_canal_helena`): os modelos são de cada número
  oficial; a sequência só aparece e só roda no número dela. No comum, pode ficar livre (qualquer número comum).
- **Biblioteca de Mídia**: todo arquivo enviado pelo agendador entra na Biblioteca do escritório (pasta "Mensagens
  agendadas", conta nos 200 MB) e pode ser escolhido de novo (botão "Biblioteca"). A Biblioteca não deixa apagar
  arquivo usado em sequência, modelo ou mensagem na fila.
- **Calendário próprio** no botão e no painel, no lugar do seletor de data do sistema.

## Pendente

- **Copiar do sistema antigo**: fila pendente (`mensagemagendada_message_queue` + `_midia` base64 → storage),
  sequências (`mensagemagendada_sequencias` e `_zapi_sequencias`) e modelos Z-API, em lote com no máximo 2 conexões.
  O formato de destino está pronto (`origem = 'migracao'` na fila); falta o script, que precisa ler o Supabase antigo.
- **Conta sem cadastro**: o agendador só abre para conta que existe em `agentesia_escritorios` com o token da Helena.
  Conferir se todas as contas que usam o sistema antigo estão cadastradas.
- **Métricas no Placar (superadmin)**: hoje os números aparecem só na tela do escritório (aba Resultados).
- Decisões em aberto da seção 8 do panorama (etiqueta ao concluir, quem vê o quê, limite diário).
