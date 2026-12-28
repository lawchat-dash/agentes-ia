"""Demonstração: o app inteiro com conversas inventadas e a Helena de mentira (sem banco, sem internet, sem custo).

Rodar:  .venv/Scripts/python -m uvicorn app.exportar_conversa.demo:app --port 8034
Abrir:  http://localhost:8034/demo            (as situações: com IA, sem IA, grupo, longa, plano Prata, link sem permissão)

Só para ver a tela e gerar os PDFs de exemplo: o Dockerfile sobe app.entrada_exportar, nunca este arquivo.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi.responses import HTMLResponse

from app.canal.helena_conta import ErroHelenaApi
from app.entrada_exportar import criar_app
from app.exportar_conversa import acesso, exemplo
from app.exportar_conversa.servico import Exportador

PRATA = "00000000-0000-4000-8000-000000000002"
SEGREDO = "segredo-so-da-demonstracao"
CONVERSAS = {c["sessao"]["id"]: c for c in (exemplo.com_ia(), exemplo.sem_ia(), exemplo.em_grupo(), exemplo.longa())}


class BancoDemo:
    """Duas contas inventadas: uma no Ouro e uma no Prata."""

    async def escritorio(self, id_conta: str) -> dict[str, Any] | None:
        contas = {exemplo.CONTA: ("🥇", "Ouro", True), PRATA: ("🥈", "Prata", False)}
        if id_conta not in contas:
            return None
        selo, plano, liberado = contas[id_conta]
        return {"id": "escritorio-demo", "nome": exemplo.ESCRITORIO, "logo": exemplo.ARQUIVOS + "logo.png", "ativo": True,
                "plano": plano, "selo_do_plano": selo, "liberado": liberado}

    async def planos_que_liberam(self, escritorio: dict[str, Any]) -> dict[str, Any]:
        return {"atual": {"nome": escritorio["plano"], "selo": escritorio["selo_do_plano"]},
                "liberam": [{"nome": "Ouro", "selo": "🥇"}, {"nome": "Diamante", "selo": "💎"}]}

    async def token(self, _id_escritorio: str) -> str:
        return "token-de-mentira"

    async def completar(self, _id_escritorio: str, ids: list[str]) -> dict[str, dict[str, Any]]:
        tudo = {i: d for c in CONVERSAS.values() for i, d in c["banco"].items()}
        return {i: tudo[i] for i in ids if i in tudo}

    async def registrar(self, **_dados: Any) -> None:
        return None


class HelenaDemo:
    """Os mesmos pedidos da Helena, respondidos com as conversas de exemplo.py (com uma espera, para ver o andamento)."""

    def __init__(self, espera_s: float = 0.25) -> None:
        self.espera_s = espera_s

    async def atendimento(self, id_sessao: str) -> dict[str, Any]:
        if id_sessao not in CONVERSAS:
            raise ErroHelenaApi("nao_encontrado", "atendimento", 404)
        return CONVERSAS[id_sessao]["sessao"]

    async def atendimentos_do_contato(self, id_contato: str) -> list[dict[str, Any]]:
        return [c["sessao"] for c in CONVERSAS.values() if c["sessao"]["contactId"] == id_contato]

    async def numeros_dos_canais(self) -> dict[str, str]:
        return {exemplo.CANAL: exemplo.NUMERO}

    async def amostra(self, id_sessao: str) -> tuple[list[dict[str, Any]], bool]:
        itens = CONVERSAS[id_sessao]["itens"]
        return itens[:100], len(itens) <= 100

    async def mensagens(self, id_sessao: str, avisar: Any = None) -> tuple[list[dict[str, Any]], int]:
        itens = CONVERSAS[id_sessao]["itens"]
        for lidas in range(100, len(itens) + 100, 100):
            await asyncio.sleep(self.espera_s / (1 + len(itens) / 300))
            if avisar:
                avisar(min(lidas, len(itens)))
        return list(itens), 0

    async def equipe(self) -> list[dict[str, Any]]:
        return exemplo.ATENDENTES


def criar_demo(espera_s: float = 0.25):
    acesso.segredo = lambda: SEGREDO                            # a demonstração não lê configuração nenhuma do ambiente
    porteiro = acesso.Porteiro(BancoDemo(), criar_leitura=lambda _token: HelenaDemo(espera_s))
    app = criar_app(Exportador(porteiro, http=exemplo.http_de_mentira(), conferir_endereco=exemplo.sempre_publico))

    def link(conta: str, atendimento: str, assinatura: str | None = None) -> str:
        return (f"/?id_da_conta={conta}&id_do_atendimento={atendimento}&id_do_usuario=us-paula"
                f"&assinatura={assinatura or acesso.assinar(conta, SEGREDO)}")

    @app.get("/demo")
    async def situacoes() -> HTMLResponse:
        casos = [("Conversa com IA", link(exemplo.CONTA, "demo-com-ia")), ("Conversa sem IA", link(exemplo.CONTA, "demo-sem-ia")),
                 ("Grupo", link(exemplo.CONTA, "demo-grupo")), ("Conversa longa (3.000 mensagens)", link(exemplo.CONTA, "demo-longa")),
                 ("Conta no plano Prata", link(PRATA, "demo-com-ia")),
                 ("Link sem permissão", link(exemplo.CONTA, "demo-com-ia", "0" * 32)),
                 ("Atendimento de outra conta", link(exemplo.CONTA, "outra-conta")),
                 ("Aberto fora do atendimento", link(exemplo.CONTA, "{sessionId}"))]
        return HTMLResponse("<!doctype html><meta charset=utf-8><title>Demonstração</title><body style='font:16px/2 sans-serif;"
                            "margin:40px'><h1 style='font-size:20px'>Exportar conversa: demonstração</h1>"
                            + "".join(f"<a href='{u}'>{t}</a><br>" for t, u in casos))

    return app


app = criar_demo()
