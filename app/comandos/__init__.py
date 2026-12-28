"""Painel de comandos (dono, 27/12): a equipe LawChat mexe no lead aberto na Helena por um painel de bolinhas.

Duas partes:
  - o app "comandos" (app/entrada_comandos.py) é só a tela: repassa o pedido ao sistema principal e não toca no banco;
  - o sistema principal (app/gestao/rotas_comandos.py, no app "painel") confere quem é a cada pedido e executa.

  acesso.py      quem entra (só a equipe LawChat) e o token próprio deste painel
  base.py        o pedido conferido, a função e o que a tela desenha
  lead.py        a foto do lead e por que a IA ficaria calada (as mesmas regras do motor, só leitura)
  reexecutar.py  ia.py  etapa.py  followup.py  consultas.py      as funções, cada uma pelo serviço que o sistema já tem
  registro.py    a lista das bolinhas, na ordem da tela

Para criar uma bolinha nova: uma classe Funcao com id, nome, frase, icone, cor, previa() e executar(), e o nome dela em
registro.FUNCOES. A tela se desenha com o que previa() devolve: não precisa mexer no HTML (icone sem desenho usa o padrão).
"""
