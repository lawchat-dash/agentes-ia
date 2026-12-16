"""Mensagem Agendada (dono, 16/12): fila de mensagens e sequências para TODO escritório, com ou sem IA, em qualquer
plano. Não gasta token. Ver docs/MENSAGEM_AGENDADA_PANORAMA.md.

  regras.py    contas puras: janela útil, horário de cada passo, validação, textos das notas
  banco.py     tudo que lê e grava no Postgres (tabelas da migração 029)
  servico.py   agendar, cancelar, parar quando o lead responde, fechar execução (etiqueta + nota)
  envio.py     o motor: reserva a fila, envia pela Helena, marca o desfecho (nunca reenvia o que talvez saiu)
  tela.html    a tela que o botão da conversa na Helena abre (app/entrada_agendador.py)
"""
