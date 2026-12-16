"""Resumo de demonstração: a tela com um lead inventado, modelo e Helena de mentira (sem banco, sem custo).

Rodar:  .venv/Scripts/python -m uvicorn app.resumo_conversa.demo:app --port 8032
Abrir:  http://localhost:8032/?id_da_conta=00000000-0000-0000-0000-000000000001&id_do_contato=demo&id_do_atendimento=demo&nome_usuario=Carla
        (id_do_contato=sem-ia mostra o aviso de lead sem IA; id_do_contato=sem-plano, o cartão do plano)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from app.analista.servico import Contexto
from app.entrada_resumo import criar_app
from app.modelo import ModeloFalso
from app.resumo_conversa.servico import PAPEL

_MENSAGENS = [("lead", "Boa tarde, vi o anúncio do auxílio-acidente", 50), ("ia", "Olá! Pode me contar o que aconteceu?", 49.9),
              ("lead", "Caí da moto indo pro trabalho em março de 2023, quebrei o tornozelo", 49.8),
              ("ia", "Sinto muito. Na época você trabalhava de carteira assinada?", 49.7), ("lead", "Sim, de motoboy", 3),
              ("ia", "Os honorários são 30% dos atrasados, só se ganhar.", 2.9), ("lead", "Achei caro, vou pensar", 0.3)]


class _LeitorDemo:
    def __init__(self) -> None:
        self.resumos: list[dict] = []
        self.lista: list[dict] = [{"id": "p1", "titulo": "Dados do lead", "texto": "Pegue todos os dados passados pelo lead.", "autor": None}]

    async def ler(self, **_):
        agora = datetime.now(timezone.utc)
        return Contexto(id_escritorio="demo", id_lead="demo", id_contato="demo",
                        situacao=[{"agente": "Júlia", "produto": "auxilio_acidente", "etapa": "closer", "estado": "ativo"}],
                        mensagens=[{"autor": a, "tipo": "texto", "texto": t, "texto_extraido": None,
                                    "enviada_em": agora - timedelta(hours=h)} for a, t, h in _MENSAGENS])

    async def bloqueado(self, _id):
        return False

    async def saldo(self, _id):
        return 87.4

    async def preco(self, _id):
        return 5.5, 2.0

    async def gravar_chamadas(self, **_):
        return None

    async def plano_ok(self, *, id_conta=None, **_):
        return self._contato != "sem-plano"

    async def planos_que_liberam(self, **_):
        return {"atual": {"nome": "Prata", "selo": "🥈"}, "liberam": [{"nome": "Ouro", "selo": "🥇"}, {"nome": "Diamante", "selo": "💎"}]}

    _contato = "demo"

    async def tem_ia(self, *, id_contato, **_):
        return id_contato != "sem-ia"

    async def escritorio(self, *, id_contato, **_):
        return "demo"

    async def token_helena(self, _id):
        return "demo"

    async def gravar_resumo(self, **dados):
        self.resumos.insert(0, {**dados, "id": str(len(self.resumos) + 1), "criado_em": datetime.now(timezone.utc)})
        return self.resumos[0]["id"]

    async def historico(self, *, limite, id_atendimento=None, **_):
        return [r for r in self.resumos if id_atendimento is None or r.get("id_atendimento") == id_atendimento][:limite]

    async def pedidos(self, **_):
        return list(self.lista)

    async def salvar_pedido(self, *, id_pedido, titulo, texto, autor, **_):
        self.lista = [p for p in self.lista if p["id"] != id_pedido]
        novo = id_pedido or f"p{len(self.lista) + 2}"
        self.lista.append({"id": novo, "titulo": titulo, "texto": texto, "autor": autor})
        return novo

    async def apagar_pedido(self, *, id_pedido, **_):
        antes = len(self.lista)
        self.lista = [p for p in self.lista if p["id"] != id_pedido]
        return len(self.lista) < antes


class _HelenaDemo:
    async def nota(self, **_):
        return None


async def _responder(_sistema: str, conteudo: str) -> dict:
    await asyncio.sleep(1.2)
    return {"resumo": "Situação: auxílio-acidente, etapa Closer; o lead segue respondendo.\n\n"
                      "O que o lead contou:\n- Caiu de moto indo para o trabalho em março de 2023 e quebrou o tornozelo.\n"
                      '- Trabalhava de carteira assinada como motoboy ("Sim, de motoboy").\n\n'
                      'Dúvidas e objeções:\n- Achou caro os honorários: "Achei caro, vou pensar".\n\n'
                      "Onde parou: depois da explicação dos honorários; o lead falou por último."}


leitor = _LeitorDemo()
class _ModeloDemo(ModeloFalso):
    """Como o real: devolve o gasto da chamada (9 mil tokens de entrada, 600 de saída no preço do gpt-6-luna)."""

    async def gerar(self, **pedido):
        from app.modelo import Chamada, Resultado, calcular_custo
        r = await super().gerar(**pedido)
        return Resultado(r.dados, [Chamada(papel=PAPEL, modelo="gpt-6-luna", tokens_entrada=9000, tokens_saida=600,
                                           custo_usd=calcular_custo("gpt-6-luna", 9000, 600, 0), duracao_ms=1200)])


app = criar_app(leitor, _ModeloDemo({PAPEL: _responder}), _HelenaDemo())


@app.middleware("http")
async def _contato_da_demo(pedido, seguir):
    leitor._contato = pedido.query_params.get("id_do_contato") or leitor._contato
    return await seguir(pedido)
