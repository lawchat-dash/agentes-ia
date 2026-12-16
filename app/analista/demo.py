"""Analista de demonstração: a tela com um lead inventado e um modelo de mentira (sem banco, sem custo).

Rodar:  .venv/Scripts/python -m uvicorn app.analista.demo:app --port 8031
Abrir:  http://localhost:8031/?id_da_conta=00000000-0000-0000-0000-000000000001&id_do_contato=demo&id_do_atendimento=demo
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from app.analista.servico import PAPEL, Contexto
from app.entrada_analista import criar_app
from app.modelo import ModeloFalso

_T0 = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
_MENSAGENS = [("lead", "Boa tarde, vi o anúncio do auxílio-acidente"), ("ia", "Olá! Pode me contar o que aconteceu?"),
              ("lead", "Caí da moto indo pro trabalho em março de 2023, quebrei o tornozelo"),
              ("ia", "Sinto muito. Na época você trabalhava de carteira assinada?"), ("lead", "Sim, de motoboy"),
              ("ia", "Os honorários são 30% dos atrasados, só se ganhar."), ("lead", "Achei caro, vou pensar")]


class _LeitorDemo:
    def __init__(self) -> None:
        self.perguntas: list[dict] = []          # histórico em memória (some ao reiniciar)

    async def ler(self, **_):
        return Contexto(id_escritorio="demo", id_lead="demo", id_contato="demo",
                        situacao=[{"agente": "Júlia", "produto": "auxilio_acidente", "etapa": "closer", "estado": "ativo"}],
                        mensagens=[{"autor": a, "tipo": "texto", "texto": t, "texto_extraido": None,
                                    "enviada_em": _T0 + timedelta(minutes=i)} for i, (a, t) in enumerate(_MENSAGENS)])

    async def bloqueado(self, _id):
        return False

    async def gravar_chamadas(self, **_):
        return None

    async def gravar_pergunta(self, *, pergunta, resposta, chamadas, **_):
        self.perguntas.append({"id": f"p{len(self.perguntas) + 1}", "avaliacao": None, "pergunta": pergunta,
                               "resposta": resposta, "criado_em": datetime.now(timezone.utc),
                               "duracao_ms": sum(c.duracao_ms or 0 for c in chamadas) or 800})
        return self.perguntas[-1]["id"]

    async def avaliar(self, *, id_pergunta, nota, **_):
        for p in self.perguntas:
            if p["id"] == id_pergunta:
                p["avaliacao"] = nota
                return True
        return False

    async def plano_liberado(self, *, id_conta=None, **_):
        return id_conta != "00000000-0000-0000-0000-000000000002"     # essa conta finge ser Prata (tela "sem plano")

    async def planos(self, **_):
        return {"atual": {"nome": "Prata Plus", "selo": "🥈"},
                "liberam": [{"nome": "Ouro", "selo": "🥇"}, {"nome": "Diamante", "selo": "💎"}]}

    async def tem_ia(self, *, id_contato, **_):
        return id_contato != "sem-ia"            # abra com id_do_contato=sem-ia para ver o aviso

    async def historico(self, *, limite, **_):
        return self.perguntas[-limite:]


async def _responder(_sistema: str, conteudo: str) -> dict:
    await asyncio.sleep(0.8)
    pergunta = conteudo.rsplit("PERGUNTA:\n", 1)[-1].lower()
    if "objeç" in pergunta or "contornar" in pergunta:
        return {"resposta": 'A objeção principal é o valor dos honorários: "Achei caro, vou pensar".\n\n'
                            "Sugestões de resposta:\n- Entendo! Só cobramos se o benefício sair, então você não paga "
                            "nada agora.\n- Quer que eu te mostre quanto fica no seu caso, para decidir com calma?"}
    return {"resposta": "O lead caiu da moto indo para o trabalho em março de 2023 e quebrou o tornozelo.\n\n"
                        '- Trabalho: motoboy, de carteira assinada ("Sim, de motoboy").\n'
                        '- Parou no Closer, depois dos honorários: "Achei caro, vou pensar".'}


app = criar_app(_LeitorDemo(), ModeloFalso({PAPEL: _responder}))
