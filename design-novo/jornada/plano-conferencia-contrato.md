# Plano: conferência do contrato na ZapSign

Objetivo: quando o cliente clicar em **Conectar e conferir** (etapa 08 do guia, e também na tela de Integrações), o sistema confere **tudo** o que pode dar errado no contrato **antes** de um lead real chegar nessa hora. Hoje muito erro só aparece quando o lead já mandou todos os dados e o contrato não sai.

---

## 1. Como o contrato funciona hoje (em palavras simples)

1. **O cliente cola o token** da ZapSign. O sistema testa o token na hora e recusa token que já é de outro escritório.
2. **O cliente escolhe o modelo.** O sistema pede à ZapSign a lista de chaves que ela achou no Word (ex.: `{{NOME}}`, `{{CPF}}`).
3. **Cada chave é ligada a um dado do lead.** Se o nome da chave for igual ao nosso padrão (`NOME`, `CPF`, `Endereço`, `Número`, `Bairro`, `Cidade`, `Estado`, `CEP`, `RG`, `Estado Civil`, `Profissão`, `Complemento`, `Telefone`, `Email`, `DATA` e as do menor), liga sozinho. Se for outro nome, o cliente escolhe o dado na tela.
4. **Na conversa**, a IA pede os dados e confere: CPF válido, CEP com 8 números, UF certa, e-mail, telefone etc.
5. **Com os dados completos**, o sistema cria o documento na ZapSign a partir do modelo, já com o lead como signatário (nome, telefone, e-mail), e manda o link de assinatura.
6. **Quando o lead assina**, a ZapSign avisa (webhook), o lead vai para "Contrato Assinado", a equipe recebe o resumo e o PDF.

Os modelos prontos para baixar ficam em `design-novo/jornada/modelos/` e já usam exatamente as chaves do padrão, então ligam sozinhos.

---

## 2. Problemas que já existem no código (consertar primeiro)

Estes são defeitos nossos, conferidos no código:

| # | Problema | Onde | Efeito para o cliente |
|---|---|---|---|
| A | Chave sem dado ligado faz o **salvar dar erro** na tela de Integrações (o servidor recusa campo vazio) | `app/contrato/modelos.py:36` | O cliente não consegue salvar e não sabe por quê |
| B | Na tela de contrato do produto, chave com nome diferente do padrão é **jogada fora sem aviso** ao salvar | `painel/src/hooks/useZapsign.ts:259-265` | No contrato a chave sai em branco |
| C | Três tabelas diferentes decidem a ligação automática (tela geral, tela do produto, hook). A do produto não tem os campos do menor | `IntegracaoZapSign.tsx:53`, `ZapsignDialog.tsx:381`, `useZapsign.ts:61` | O mesmo modelo liga de um jeito numa tela e de outro na outra |
| D | Modelo apagado na ZapSign (erro 404) não é tratado como "problema do escritório": o lead recebe "imprevisto" e o sistema tenta de novo à toa | `app/canal/zapsign.py:114` | A equipe não é avisada; o lead fica esperando |
| E | O "formato" da chave (ex.: tudo minúsculo) é apagado quando a tela salva | `app/contrato/modelos.py:33` | Ajuste feito à mão se perde |
| F | O "obrigatório" de cada modelo nunca é gravado pela tela: vale sempre o padrão | `app/contrato/modelos.py:42` | Modelo que precisa de RG não obriga a IA a pedir RG |

**Regra única proposta:** uma só tabela de ligação no servidor (`MAPEAMENTO_PADRAO`), comparando sem diferença de maiúscula e acento, e as duas telas só mostram o que o servidor devolve.

---

## 3. A conferência: o que checar ao clicar em "Conectar e conferir"

Cada item vira uma linha na tela com ✅ (certo), ⚠️ (funciona, mas veja) ou ❌ (trava o Continuar).

| # | O que conferimos | Como | Resultado |
|---|---|---|---|
| 1 | **Token funciona** | Já existe: testa na ZapSign. Se falhar em produção, testar também no sandbox para dizer "esse token é de teste" | ❌ se recusado |
| 2 | **Token não é de outro escritório** | Já existe | ❌ |
| 3 | **Plano e créditos da ZapSign** | Já existe na hora de gerar; trazer para a conferência | ⚠️ se sem créditos |
| 4 | **Modelo existe e está ativo** | Ler o modelo na ZapSign; 404 = apagado | ❌ |
| 5 | **Todas as chaves do modelo têm um dado ligado** | Comparar as chaves que a ZapSign achou com o nosso mapeamento | ❌ se sobrar chave sem dado |
| 6 | **As 8 obrigatórias estão no modelo** (`NOME`, `CPF`, `Endereço`, `Número`, `Bairro`, `Cidade`, `Estado`, `CEP`) | Mesma comparação | ⚠️ "o contrato vai sair sem CPF", por exemplo |
| 7 | **Chave parecida com a nossa, mas escrita diferente** (`{{Nome}}`, `{{CPF }}`, `{{Endereco}}`) | Comparar sem maiúscula, acento e espaço e sugerir a ligação | ✅ liga sozinho e mostra |
| 8 | **Chave que a ZapSign não achou** (quebrada no Word, uma chave só `{NOME}`) | A ZapSign não lista essa chave. Avisar quando faltar obrigatória e pedir para conferir a prévia | ⚠️ |
| 9 | **Mapeamento salvo com chave que o modelo não tem mais** (o cliente trocou o Word) | Reler o modelo e comparar | ⚠️ e limpar |
| 10 | **Produto de menor com modelo de adulto, ou o contrário** | Produto BPC infantil ou Salário-Maternidade precisa das chaves do menor | ❌ para produto de menor sem as chaves do menor |
| 11 | **Cada agente sabe qual modelo usar** | Agente com modelo próprio ou um modelo marcado como padrão | ❌ se tiver vários modelos e nenhum padrão |
| 12 | **Aviso de assinatura (webhook) ligado** | Conferir se o webhook está cadastrado na ZapSign (confirmar se a API lista) | ⚠️ "você não vai saber quando o lead assinar" |
| 13 | **Data** | Mostrar como `{{DATA}}` vai sair (`07-12-2026 14:32`) | ✅ só mostra |

### Prévia do contrato preenchido (opcional, depois)
Gerar um contrato com dados fictícios e mostrar o PDF ao cliente pega até chave quebrada no Word (item 8). Custo: gasta 1 documento da ZapSign do cliente (o modelo é da conta de produção). Por isso, só se o cliente clicar em "Ver prévia", nunca sozinho.

---

## 4. O que precisa confirmar na documentação da ZapSign

- Se o detalhe do modelo traz `active` (ativo/desativado), `required` de cada chave, signatários fixos e documentos complementares.
- Se dá para listar os webhooks da conta pela API.
- Se o `create-doc` ignora chave enviada que o modelo não tem (parece que sim).

---

## 5. Ordem de trabalho sugerida

1. **Consertar A a F** (seção 2), com testes. São bugs que já podem estar atrapalhando clientes hoje.
2. **Rota única de conferência** no servidor: `GET /integracoes/zapsign/conferir?id_agente=` devolve a lista de itens da seção 3 com ✅/⚠️/❌ e o texto para o cliente.
3. **Ligar a conferência nas telas**: etapa 08 do guia, Integrações › ZapSign e o contrato do produto. O Continuar só libera sem ❌.
4. **Conferir de novo sozinho**: uma vez por dia e antes de gerar cada contrato (itens 1, 4 e 5). Se quebrar, avisar o escritório antes de um lead cair no erro.
5. **Prévia com dados fictícios** (botão opcional).
