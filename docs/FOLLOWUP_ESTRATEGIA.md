# Estratégia do follow-up (dono, 20/12/2026)

Cada ponto de contato tem uma abordagem diferente, ligada ao que aquele lead falou. Nasceu da leitura, um a um, dos 2.681
follow-ups de 13 a 19/12: 30% repetiam a pergunta, 26% não davam motivo para responder, 23% ignoravam o que o lead contou.
Resposta por toque: 29,4%, 15,1%, 9,5% e 5,0%.

## 1. O caminho de um toque (`app/followup/servico.py`, `_processar`)

1. Filtros sem IA: pediu para parar, recusou, não teve acidente, já tem advogado, só presencial, luto. Prazo que o lead deu
   conta da hora em que ELE falou (`agente.esperar_ate`); vencido, a retomada sai. "Vou pensar" espera 48 h, cansaço ou preço 72 h.
2. Plano (`agente.planejar`): o ponto de contato pelo TEMPO do toque, o que já foi enviado neste silêncio e o menu de abordagens.
3. Agente de follow-up (`followup_decisor`): por que a pessoa parou, a fala que vale citar e a abordagem.
4. Agente da conversa (`followup`): escreve duas versões. `agente.problema_da_mensagem` confere; se nenhuma passa, reescreve
   uma vez sabendo o porquê; se ainda não passa, sai a mensagem pronta da abordagem (`estrategia.reserva`).
5. A abordagem fica em `agentesia_eventos` (`followup_estrategia`) e na nota do atendimento. É a memória e a base da medição.

IA fora do ar: o toque espera 20 min e tenta de novo (até 3 vezes), em vez de sair texto de robô.

## 2. A abordagem de cada ponto de contato (`estrategia.PLANO`)

| Tempo | SDR | Closer | Contratos | Assinatura |
|---|---|---|---|---|
| até 2 h 30 | a pergunta, com o porquê | a pergunta, com o porquê | falta pouco | ajuda para assinar |
| até 12 h (5 h) | tirar o esforço | urgência verdadeira | urgência | urgência |
| 12 a 36 h | urgência verdadeira | sem tirar nada do bolso | falta pouco | ajuda para assinar |
| até 5 dias | ganho | ganho | ganho | ganho |
| até 11 dias | confiança | confiança | decisão | decisão |
| depois | decisão | decisão | decisão | decisão |

É a 1ª opção; as seguintes entram quando ela já foi usada, não tem argumento verdadeiro ou o motivo do silêncio pede outra
(quem achou caro recebe a resposta do preço, quem perguntou recebe a resposta da pergunta). Vale para qualquer cadência.

## 3. O que pode ser afirmado (`estrategia.FATOS`)

Conferido na lei em 20/12/2026. Cada fato tem a condição para o lead. Sem R$ e sem promessa.

| Fato | Fonte | Quando |
|---|---|---|
| Auxílio-acidente é mensal, até a aposentadoria, junto com o salário | Lei 8.213, art. 86 | "junto com o salário" só neste produto e só para quem trabalha |
| Conta do pedido | STJ, Informativo 700 | quem não recebeu auxílio-doença |
| Só os últimos 5 anos | Lei 8.213, art. 103, p.u. | recebeu auxílio-doença e o acidente tem 6 anos ou mais |
| Atrasados desde o fim do auxílio-doença | Tema 862 do STJ | recebeu auxílio-doença |
| BPC: um salário mínimo, sem contribuição | Lei 8.742, art. 20 | sempre |
| BPC conta do dia do pedido | Súmula 22 da TNU | quem ainda não pediu (idoso: 65 anos) |
| Salário-maternidade: 120 dias, até 5 anos do parto | Lei 8.213, arts. 71 e 73; INSS | sempre |

Conferir em janeiro de 2027: nenhum fato cita valor, mas a regra do salário mínimo e o Tema 1.502 do STF (maternidade) mudam.

## 4. Número da API oficial

Todo agente oficial tem um toque de 22 h (`padrao.para_numero_oficial`), o último que a IA escreve antes de a janela de 24 h
fechar. Quem parou à noite recebe o 1º toque às 8 h e o de 22 h no último horário permitido do mesmo dia
(`regras.toque_antes_de_fechar`), pulando o do meio. Depois das 24 h, só mensagem aprovada pela Meta.

## 5. Prompts

`app/followup/prompts_por_produto.py` é a fonte. `scripts/aplicar_prompts_followup.py` grava na biblioteca e nos agentes
(sem `--aplicar` só mostra; `--backup` guarda o antes; `--desfazer` volta).

## 6. Medir

```sql
select detalhe->>'momento' momento, detalhe->>'abordagem' abordagem, count(*) enviados
from agentesia_eventos where tipo = 'followup_estrategia' group by 1, 2 order by 1, 3 desc;
```
Para comparar abordagens com segurança são precisos cerca de 700 envios de cada (10% contra 15% de resposta).


## Ajustes do dono (20/12, tarde)

- **Contrato que não existe:** no SDR, Período de Graça e Closer a mensagem não fala em contrato, cláusula nem assinatura; em Contratos,
  não manda ler nem conferir o contrato (ele ainda está sendo preparado). Trava em `agente._CONTRATO_QUE_NAO_EXISTE`.
- **Parou nos honorários** (`agente.parou_nos_honorarios`): o 1º toque abre com "não tira nada do bolso, só paga se for aprovado".
- **Videochamada com a equipe** (abordagem `videochamada`): só do Closer em diante, nunca no 1º toque, uma vez por conversa. Padrão no toque
  de 7 dias; antes disso, quando a pessoa mostrou receio. O "sim" (`turno._aceitou_videochamada`) pausa a IA e manda o aviso "Quer falar fora do chat".
- **Linguagem:** sem "em regra", "encaminhar", "por escrito", "esclarecer"; não cita internação nem CAPS.
- A abordagem marcada na tela para um toque seguinte fica guardada para ele.
- **Toque de 5 horas em todos os clientes:** 44 de 58 contratos da IA nova fecharam no mesmo dia. Do Closer em diante ele leva a urgência
  verdadeira (só com fato permitido para aquele lead); quem deixou dúvida, preço ou desconfiança no ar recebe a resposta antes. Na triagem
  continua tirando o esforço. Gravado por `scripts/followup_de_5_horas.py` (quem está no meio da cadência anda junto; `--desfazer` volta).
