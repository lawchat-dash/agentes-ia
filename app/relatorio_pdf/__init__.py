"""Relatórios em PDF para o cliente (Superadmin > Configurações > Relatórios em PDF, dono 27/12).

O caminho de um relatório:
  1. a equipe escolhe a conta, o tipo e o período e pede para gerar (ou o sábado gera sozinho, se estiver ligado);
  2. a fila calcula os números, busca a imagem dos criativos, escreve os textos por regra e imprime o PDF;
  3. ele fica "aguardando o Claude": na conta interna do Claude, a skill relatorio-trafego lê os criativos e as conversas e
     grava a análise (scripts/relatorio_trafego.py). Nenhum passo usa a chave paga da OpenAI;
  4. a equipe revisa, edita o que quiser e fecha. Só o fechado pode ir para o grupo do cliente, e só por alguém da equipe
     (ou no sábado, se o envio estiver ligado).

  tipos.py      o que cada relatório sabe fazer (tráfego pago; auditoria do atendimento entra na mesma lista)
  banco.py      as tabelas da migração 038
  fila.py       quem calcula, imprime, coleta imagem e cuida do sábado (só roda no app do painel, que tem o navegador)
  rotas.py      /api/admin/relatorios-pdf
  envio.py      o PDF no grupo do cliente, pelo número da LawChat
  navegador.py  o Chromium que imprime; visual.py, o desenho comum
"""
