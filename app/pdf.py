"""HTML para PDF em qualquer parte do sistema: um motor só (o Chromium do Dockerfile.painel). Só roda no app do painel.

  pdf = await html_para_pdf(html)      ErroNavegador traz a mensagem pronta para a tela
"""

from app.relatorio_pdf.navegador import ErroNavegador, disponivel, html_para_pdf

__all__ = ["ErroNavegador", "disponivel", "html_para_pdf"]
