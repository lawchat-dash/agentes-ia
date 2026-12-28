# Painel de comandos (só a equipe LawChat)

O painel que abre por um botão dentro da conversa, na Helena, e manda comandos sobre **o lead que está na tela**. Cada
função é uma bolinha; apertou, abre um pop-up que mostra o que vai acontecer antes de confirmar.

| Bolinha | O que faz de verdade | O lead recebe |
|---|---|---|
| Reexecutar | A última mensagem do lead volta para a fila e a IA responde (o "Responder agora" das Conversas). Resposta que não chegou ao lead conta como não dita; pedindo outra, a IA não repete o que já explicou. | A resposta da IA |
| Ativar a IA | Liga a IA deste lead. O que ele escreveu numa pausa com prazo é respondido na hora; com a IA desligada sem prazo, o pop-up oferece **Já responder** a mensagem parada. | A resposta, se havia mensagem esperando |
| Desativar a IA | Desliga a IA deste lead, para sempre ou por 30 min, 2 h ou 24 h. Cancela o follow-up. | Nada |
| Mudar a etapa | Troca o agente do lead, move o card e as etiquetas da etapa na Helena. | Nada (o pop-up oferece reexecutar em seguida) |
| Agendar follow-up | **A IA escreve** no dia e hora marcados, ou **mensagem pronta** (vai pelo Mensagem Agendada). | A mensagem, no dia |
| Cancelar follow-up | Tira da fila o que estiver marcado. | Nada |
| Por que não respondeu? | Diz por que a IA ficou calada, com as regras do próprio motor. | Nada |
| Histórico | Tudo que já foi feito neste lead: quem, quando, antes e depois. | Nada |

Ligar, desligar e mudar etapa por aqui **não deixam nota** no atendimento. Todo comando fica no histórico do lead e no Log.

## Quem entra

Só usuário da equipe LawChat (`dono_lawchat` ou `admin_lawchat`), com o e-mail e a senha que já usa no painel. O login do
cliente é recusado, e a senha LawChat da conta também não serve aqui. A conta sai do botão (company ID): ela diz **qual**
escritório está aberto, nunca **quem** é a pessoa. Quem é conferido no servidor em todo pedido, então desativar o usuário ou
trocar a senha derruba o acesso na hora. O acesso dura 12 h, ou 7 dias com "Manter conectado" marcado.

## 1. Subir no Easypanel

Os apps **painel** e **ia** precisam estar na versão nova (Deploy nos dois) antes deste.

1. No **DNS** do lawchat.com.br (Cloudflare): registro **A**, nome `comandos`, o mesmo IP do `painel`, com a nuvem
   **cinza** (só DNS), igual aos outros. Sem isso o endereço não abre.
2. No mesmo projeto do Easypanel: **+ Service > App**, nome `comandos`.
3. **Source**: o mesmo repositório e branch dos outros.
4. **Build**: **Dockerfile**, caminho `Dockerfile.comandos`. Sem mounts.
5. **Environment**: nada. O app não tem banco, chave nem segredo.
6. **Domains**: `comandos.lawchat.com.br` (ou outro), HTTPS ligado, **porta 8000**.
7. **Deploy** e abra `https://comandos.lawchat.com.br/saude`. O certo é
   `{"ok": true, "app": "comandos", "sistema": "ok"}`. Se `sistema` disser que o painel está na versão sem os comandos,
   falta o Deploy do app painel.

Se o endereço do painel não for `https://painel.lawchat.com.br`, preencha `AGENTESIA_URL_PAINEL` com o certo.

## 2. O botão na Helena

No mesmo lugar onde você criou os botões do Analista e do Resumo. O link é o mesmo em todas as contas:

- **Nome**: `Comandos`
- **Onde aparece**: Cabeçalho do Atendimento
- **Ao clicar**: Abrir popup
- **Quem vê**: marque só **Super Administrador** (é a equipe LawChat)
- **Link**:

```
https://comandos.lawchat.com.br/?id_da_conta=[Id da conta]&id_do_atendimento=[Id do atendimento]
```

Cada `[ ]` é o parâmetro verde, clicado na tela "Editar ação personalizada".

**Teste de 1 minuto:** abra uma conversa, clique no botão, entre e aperte **Por que não respondeu?**. Ela só consulta: não
manda nada ao lead.

Se o cliente achar o endereço, ele só vê a tela de entrada, e o login dele não passa.

## 3. Quando algo não funciona

| O que aparece | O que é |
|---|---|
| "O sistema da LawChat não está respondendo" | O app painel está fora do ar ou reiniciando. |
| "O app painel ainda está na versão sem os comandos" | Falta o Deploy do app painel. |
| "Na fila da IA" por mais de 2 min | O app ia está fora do ar: é ele que responde. |
| "Nenhuma conversa aberta" | O link do botão está sem as variáveis, ou foi aberto fora de uma conversa. |
| "Esta conversa não tem lead da IA" | O lead nunca passou pela IA (número sem agente, por exemplo). |

## 4. Acrescentar uma função

Tudo em `app/comandos/`. A tela não muda: ela desenha o que o servidor manda.

1. Crie uma classe `Funcao` (`base.py`) com `id`, `nome`, `frase`, `icone`, `cor` e `olha` (o que não pode ter mudado
   entre a prévia e o clique: `ia`, `etapa`, `fala`, `casa`, `followup`).
2. `previa(c, dados)` devolve o pop-up e **não grava nada**: o que vai acontecer, os campos e, se não der, o porquê.
3. `executar(c, dados)` confere de novo, chama **o serviço que já existe** para aquilo, registra (`c.registrar`) e devolve
   `feito(...)`. Quando não dá, `raise Recusa("por quê")`.
4. Ponha a classe na lista de `registro.py`. O acesso, a trava do clique repetido, o histórico e o Log já vêm prontos.

Ícone novo: acrescente o desenho em `ICONES`, no `tela.html`. Os testes conferem que todo ícone e todo tipo de campo usado
existe na tela.

Testes: `tests/test_comandos.py` (acesso e comandos), `tests/test_comandos_followup.py` (o painel e o disparador dizem o
mesmo), `tests/test_comandos_e2e.py` (a IA respondendo de ponta a ponta), `tests/test_responder_de_novo.py` (o que a IA lê
quando responde de novo) e `tests/test_entrada_comandos.py` (o app externo).
Os que usam banco precisam de `AGENTESIA_TESTE_PG_URL`.
