"""10/12: a OpenAI ficou sem crédito e o erro ("You have no credits remaining") foi lido como limite de uso."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import openai
import pytest

from app.modelo import ErroModelo, ModeloOpenAI


def _cliente_que_falha(mensagem: str, code: str | None):
    resposta = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))

    async def create(**_):
        raise openai.RateLimitError(mensagem, response=resposta, body={"error": {"message": mensagem, "code": code}})
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.mark.parametrize("mensagem, code, motivo", [
    ("Error code: 429 - You have no credits remaining. Add credits to continue using the API", None, "sem_credito"),
    ("You exceeded your current quota", "insufficient_quota", "sem_credito"),
    ("Rate limit reached for requests", "rate_limit_exceeded", "limite_de_uso"),
])
async def test_falta_de_credito_e_reconhecida(mensagem, code, motivo):
    with pytest.raises(ErroModelo) as erro:
        await ModeloOpenAI(_cliente_que_falha(mensagem, code)).gerar(
            papel="extrator", sistema="s", conteudo="c", esquema={"type": "object", "properties": {}}, modelo="gpt-4.1")
    assert erro.value.motivo == motivo
