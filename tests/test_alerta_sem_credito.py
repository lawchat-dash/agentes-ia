"""10/12: alerta grande no WhatsApp quando acaba o crédito da OpenAI."""
from __future__ import annotations

from datetime import datetime, timezone

from app import central_avisos


def test_alerta_de_credito_e_grande_e_diz_o_que_fazer():
    evento = {"tipo": "ia_falhando", "gravidade": "critico", "responsavel": "lawchat", "escritorio": "Coelho",
              "criado_em": datetime(2026, 12, 10, 12, 24, tzinfo=timezone.utc),
              "descricao": "A IA não está respondendo: 3 falha(s) em 3 lead(s) nos últimos 15 min; a conta do provedor de "
                           "IA está sem crédito ou com a chave recusada: recarregue ou troque a chave."}
    texto = central_avisos.texto_do_aviso(evento)
    assert "A IA PAROU" in texto and "ACABOU O CRÉDITO DA OPENAI" in texto and "Billing" in texto


def test_outros_avisos_seguem_iguais():
    evento = {"tipo": "erro_no_turno", "gravidade": "critico", "responsavel": "lawchat", "escritorio": "Coelho",
              "criado_em": datetime(2026, 12, 10, 12, 24, tzinfo=timezone.utc), "descricao": "Erro inesperado"}
    assert central_avisos.texto_do_aviso(evento).startswith("🚨 *LawChat IA · CRÍTICO*")
