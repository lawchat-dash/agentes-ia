"""Webhooks: o que acontece na conversa chega no sistema do próprio escritório (dono, 27/12; migração 040).

  eventos.py    a lista de eventos e quais gatilhos do motor viram cada um
  registro.py   a porta do motor: põe o acontecimento na fila (nunca levanta erro, nunca atrasa a conversa)
  dados.py      o pacote: que dados vão, exemplos e a montagem de verdade
  envio.py      o envio seguro: endereço conferido, assinatura e resposta em português
  fila.py       o carteiro: envia, tenta de novo, desliga o que morreu e apaga o histórico velho
  acesso.py     quem vê a função no painel
  guia.py       a página que o escritório entrega ao técnico dele

A tela fica em Integrações › Webhooks (app/gestao/rotas_webhooks.py e painel/src/telas/IntegracaoWebhooks.tsx).
"""
