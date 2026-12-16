# Resumo de conversas (16/12)

Pop-up que a equipe abre pelo botão do CRM da Helena dentro do atendimento de um lead da IA. Veio do app antigo
`resumo-conversa` (Vite/React + Supabase `resumodeconversa_*` + webhook n8n `historicomensagemlawchat`) e agora roda
no nosso código, do mesmo jeito que o Law IA · Analista. Deploy: `docs/DEPLOY_EASYPANEL.md`, seção 4.2.

## O que faz
- **Resumo por período**: última 1 hora, últimas 24 horas, últimos 7 dias, período total.
- **Modelos LawChat** (fixos no código, iguais para todas as contas): Ficha cadastral, Documentos, Pontos em aberto.
- **Modelos do escritório**: a equipe cria, edita e apaga os seus na aba Modelos (até 30 por escritório). O texto do
  modelo fica no banco; a tela manda só o id.
- **Personalizado**: a equipe escreve o pedido na hora e pode salvar como modelo do escritório.
- **Custo**: cada cartão mostra a estimativa para aquele lead (tamanho da conversa em tokens, preço do modelo, cotação e
  markup da conta). A confirmação mostra a estimativa, a leitura e o saldo depois; o resultado mostra o custo real, que
  também vai na assinatura da nota ("— Pedido por: Carla · Custo: R$ 0,02") e no histórico.
- **Saída**: o resumo aparece no pop-up e entra como **nota no atendimento**, com título e assinatura. Fica guardado
  no **histórico daquele atendimento** (sem atendimento aberto, mostra todos do lead).
- **Visual**: a linguagem do painel (botões com brilho, seletor segmentado, cartões, modal, avisos), topo de vidro
  flutuante, tela centralizada e uma animação própria por cartão. A anotação livre saiu (dono, 16/12).

## Decisões do dono (16/12)
- Recurso **nativo da conta**, liberado a partir do plano **Ouro** (Ouro e Diamante), com a mesma régua do analista
  (`agentesia_planos.ordem >= ordem('master')`). Não tem painel de administração e não precisa de acesso do superadmin.
- Só funciona em **lead atendido pela IA**.
- O gasto sai do **saldo da conta** e aparece no consumo como **"Resumo de conversas"** (papel `resumo_atendimento`;
  `resumo_conversa` já era a memória interna da IA). Sem saldo, avisa e não chama a IA.

## O que ficou de fora do app antigo (de propósito)
Chave OpenAI por conta, teste de 7 dias, opt-in "IA LawChat", créditos diários, tokens contados no navegador, acesso
anônimo do Supabase, login próprio, `sistemaia_contas`, sincronização de notas de outro Postgres e o painel de admin.

## Onde está
- `app/resumo_conversa/servico.py`: as regras (períodos, modelos, bloqueios, nota, custo estimado e real).
- `app/resumo_conversa/banco.py`: `LeitorResumo`, que herda a leitura do analista (conta + contato do mesmo escritório,
  canal do atendimento, mensagens com áudio e imagem, ficha e fatos), com pool próprio de 2 conexões.
- `app/resumo_conversa/tela.html`: o pop-up. `app/resumo_conversa/demo.py`: a demonstração sem banco (porta 8032).
- `app/entrada_resumo.py` + `Dockerfile.resumo`: o app "resumo" do EasyPanel.
- `db/migracoes/028_agentesia_resumos.sql`: `agentesia_resumos` (histórico, com custo) e `agentesia_resumo_prompts`
  (modelos do escritório).
- `tests/test_resumo_conversa.py`.

## Pendente
- Rodar a 028 no Supabase, criar o app "resumo" no EasyPanel e trocar a URL do botão na Helena (seção 4.2).
- Confirmar que o botão da Helena manda o nome do atendente (`nome_usuario`). Sem ele, a nota sai sem assinatura.
- O histórico antigo das tabelas `resumodeconversa_*` ficou no Supabase e não foi migrado.
