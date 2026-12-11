# Marco de 11/12/2026 — régua das próximas auditorias

Decisão do dono (11/12): o estado de hoje é o ponto de partida. Toda auditoria daqui para a frente compara com estes
números, pela mesma régua, para saber se a IA melhorou ou piorou de verdade, e não por impressão.

## Como a IA passou a funcionar (11/12)

1. **A IA manda, o motor auxilia.** O prompt de cada escritório e a base de conhecimento estão no comando. O motor só
   barra o que o prompt não segura: regras duras do escritório (desqualificação, preço só no Closer, contrato, CPF,
   acidente na infância, contrato com outro advogado).
2. **Aviso do motor que manda perguntar vale uma vez.** Na 1ª vez vai inteiro; na 2ª vira lembrete ("a conversa vale
   mais"); da 3ª em diante não vai. Se a pergunta do aviso já foi feita na conversa, não vai.
3. **Verificador antes do envio** (`app/cerebro/verificador.py`, GPT-6 Luna, ~US$ 0,0002 por resposta com pergunta).
   Lê a conversa e a resposta e barra a pergunta que o lead já respondeu em qualquer forma (áudio, junto de outra
   resposta, outras palavras, recusa, "sim" com mais texto, mensagem cruzada). Só barra com prova tirada de uma fala do
   lead. Barrou: a IA refaz; insistiu: a pergunta sai e entra a próxima que falta. `verificador: false` no agente
   desliga. É o padrão do mercado (Rasa CALM, Parlant, guardrails da OpenAI), no lugar de uma regra por frase.
4. **Lead importado do n8n**: a ficha é montada lendo a conversa antiga na 1ª resposta (uma vez); o registro de
   ferramenta "Calling x with input" e o eco duplicado do webhook não chegam à IA; a mídia que o n8n já mandou conta
   como enviada (depois do `midias --gravar` da virada).

## Números do marco

Base: todas as conversas atendidas pela IA em produção até 11/12 (197 leads com resposta da IA, 904 leads lidos).

| Medida | Antes das correções de 11/12 | Marco (11/12, com verificador) |
|---|---|---|
| Casos reais de pergunta repetida (detector do Placar) | 65 casos em 48 leads | régua fixa: os mesmos 65 |
| Reexecutados com a IA real: o juiz (GPT-6 Luna) diz que perguntou o que o lead já respondeu | 13 de 65 (20%) | **2 de 65 (3%)** |
| Reexecutados: detector do Placar (conta também retomada certa, como depois de "bom dia") | 20 de 65 | 10 de 65 |
| Repetições por dia no Placar | 07/12: 6 · 08/12: 8 · 09/12: 22 · 10/12: 19 · 11/12: 10 | meta: cair dia a dia |

Causas das 65 repetições (antes): lead respondeu por áudio 17 · resposta curta que a ficha não leu 16 · relato longo
com a resposta no meio 13 · "sim/não" com mais texto 7 · pergunta de reserva do motor 6 · mensagens cruzadas 5.

O que ainda não está em 100% no marco: 2 casos que o juiz ainda vê como repetição e 2 a 3 respostas que terminam sem
pergunta depois que a IA tira a repetida (a conversa pode parar). Fase 2 (não feita): ficha montada lendo a conversa
inteira com prova por dado, e a próxima pergunta escolhida pela ficha.

## Como rodar a auditoria (sempre a mesma régua)

Só leitura no banco de produção; nada é enviado a lead nenhum. Os arquivos ficam em `avaliacao/resultados/marco/`
(fora do git: têm conversas reais).

```
.venv/Scripts/python avaliacao/ferramentas/auditoria_repeticao.py casos
.venv/Scripts/python avaliacao/ferramentas/auditoria_repeticao.py replay --rotulo AAAA-MM-DD --teto 0.30
.venv/Scripts/python avaliacao/ferramentas/auditoria_repeticao.py juiz --rotulo AAAA-MM-DD
```

- `casos` (grátis): tira do banco os casos reais de pergunta repetida até hoje. Para comparar com o marco, use os 65
  casos de 11/12 (guarde o `casos_repeticao.json` deste dia); os casos novos mostram o que apareceu depois.
- `replay` (~US$ 0,21 para 65 casos): reexecuta o turno de cada caso com a IA real e o código atual. `--verificador ''`
  mede sem o verificador.
- `juiz` (~US$ 0,01): o GPT-6 Luna diz em quais respostas a IA perguntou o que o lead já respondeu.

Junto, a auditoria do dia: eventos `pergunta_ja_respondida_barrada`, `aviso_de_pergunta_calado`, `verificador_falhou`,
`erro_no_turno` e o defeito `pergunta_repetida` do Placar da IA.
