"""Exportar a conversa em PDF: app externo que o botão do atendimento na Helena abre (dono, 27/12/2026).

Vale para toda conta do plano Ouro em diante e para todo atendimento dela, com ou sem IA. A conversa vem da Helena (é a
única que tem tudo o que a pessoa viu); o nosso banco só diz qual fala é da IA e completa a transcrição do áudio. Nada é
gravado: o PDF fica na memória do app por alguns minutos, até ser baixado.

  acesso.py    quem pode abrir: conta (link assinado), plano e o atendimento lido com o token daquela conta
  helena.py    leitura completa da conversa, página por página, respeitando o limite de uso
  banco.py     conta, plano, token e o que o banco completa (só leitura)
  conversa.py  mensagens -> falas (quem falou, quando, o quê)
  texto.py     formatação do WhatsApp, links, emojis e palavra comprida
  imagens.py   miniaturas das fotos
  pdf.py       falas -> PDF (Typst, molde.typ), num processo à parte
  servico.py   estado da tela, geração em segundo plano e a guarda do PDF pronto
  links.py     o link do botão de cada conta (python -m app.exportar_conversa.links)
"""
