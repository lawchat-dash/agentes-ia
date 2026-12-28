"""Painel de comandos de ponta a ponta: o clique da equipe, o motor de verdade respondendo e a Helena falsa recebendo.

Como em produção, quem recebe o clique é o app "painel" (sem motor) e quem responde é o app "ia", que acha o lead na fila
do banco. Sem rede e sem modelo de verdade (ver tests/test_e2e_helena.py); sem node ou sem o PGlite, a bateria é pulada.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.gestao import rotas
from app.modelo import ErroModelo
from tests.test_comandos import Painel, agora
from tests.test_e2e_helena import Cenario, _linha_propria, banco_local, e2e, responde  # noqa: F401 - fixtures


@pytest.fixture
async def painel(e2e: Cenario, monkeypatch):  # noqa: F811
    """A equipe LawChat logada no painel de comandos, no app que não tem o motor da IA."""
    from app.main import app
    monkeypatch.setattr(app.state, "cfg", e2e.atendimento.config, raising=False)
    app.state.atendimento = None
    rotas._FALHAS_LOGIN.clear()
    painel = Painel(e2e.repo, app, e2e.http)
    await painel.equipe()
    return painel


async def chega(e2e: Cenario, aviso: dict[str, Any]) -> None:  # noqa: F811
    """O aviso da Helena chega no app "ia", que tem o motor."""
    from app.main import app
    app.state.atendimento = e2e.atendimento
    try:
        await e2e.chega(aviso)
    finally:
        app.state.atendimento = None


async def o_lead_escreve(e2e: Cenario, texto: str) -> None:  # noqa: F811
    await chega(e2e, e2e.do_lead(texto))


async def a_equipe_escreve(e2e: Cenario, texto: str) -> None:  # noqa: F811
    await chega(e2e, e2e.do_atendente(texto))


async def o_app_da_ia_passa(e2e: Cenario) -> None:  # noqa: F811
    """A varredura do app "ia" (de 30 em 30 s) acha quem está na fila."""
    await e2e.atendimento.retomar_pendentes()
    await e2e.esperar()
    await e2e.rodar_fila()


async def aberto(e2e: Cenario) -> dict[str, str]:  # noqa: F811
    lead = await e2e.lead()
    assert lead is not None
    return {"id": str(lead["id"]), "sessao": e2e.sessao, "telefone": e2e.telefone, "conta": e2e.ids["conta"],
            "escritorio": e2e.ids["escritorio"]}


async def fim(painel: Painel, lead: dict[str, str], resultado: dict[str, Any]) -> dict[str, Any]:
    return (await painel.pedir("andamento", lead, desde=resultado["acompanhar"])).json()


async def test_deu_erro_na_ia_e_o_reexecutar_responde_uma_vez(e2e: Cenario, painel: Painel):  # noqa: F811
    """O pedido do dono: a IA deu erro e o lead ficou sem resposta. Dois cliques, uma resposta."""
    e2e.atendimento.esperas_nova_tentativa_ia = (0.05,)
    e2e.ia.falhar["extrator"] = ErroModelo("provedor_fora_do_ar", "HTTP 503 (falso)")
    await o_lead_escreve(e2e, "oi, caí da moto e queria saber do auxílio")
    lead = await aberto(e2e)
    assert e2e.helena.textos() == []

    quadro = await painel.previa(lead, "reexecutar")
    linhas = {i["rotulo"]: i["valor"] for i in quadro["linhas"]}
    assert quadro["pode"] and linhas["Situação"] == "Sem resposta" and "Última execução da IA" in linhas
    assert [f["texto"] for f in quadro["falas"]] == ["oi, caí da moto e queria saber do auxílio"]

    # A IA ainda está fora: o painel mostra o erro, não um "respondido".
    resposta = await painel.executar(lead, "reexecutar")
    assert resposta.status_code == 200, resposta.text
    assert (await fim(painel, lead, resposta.json()))["fase"] == "fila"
    await o_app_da_ia_passa(e2e)
    ainda = await fim(painel, lead, resposta.json())
    assert (ainda["fase"], ainda["falas"]) == ("erro", []) and e2e.helena.textos() == []

    # Voltou: dois cliques no mesmo pop-up e um terceiro de outra pessoa, tudo ao mesmo tempo.
    e2e.ia.falhar.clear()
    e2e.ia.etapa = lambda _s, _c: responde("Oi, Carla! Sinto muito pelo acidente.", "Ficou com alguma sequela?")
    visto, chave = (await painel.previa(lead, "reexecutar"))["visto"], str(uuid.uuid4())
    juntos = await asyncio.gather(painel.executar(lead, "reexecutar", visto=visto, chave=chave),
                                  painel.executar(lead, "reexecutar", visto=visto, chave=chave),
                                  painel.executar(lead, "reexecutar", visto=visto))
    assert sorted(r.status_code for r in juntos) == [200, 200, 409], [r.text for r in juntos]
    feito = next(r.json() for r in juntos if r.status_code == 200)
    await asyncio.gather(o_app_da_ia_passa(e2e), o_app_da_ia_passa(e2e))
    assert e2e.helena.textos() == ["Oi, Carla! Sinto muito pelo acidente.", "Ficou com alguma sequela?"]
    respondeu = await fim(painel, lead, feito)
    assert (respondeu["fase"], respondeu["fim"]) == ("respondeu", True)
    assert [f["texto"] for f in respondeu["falas"]] == e2e.helena.textos()
    # Agora já respondeu: de novo, só marcando que o lead vai receber outra.
    quadro = await painel.previa(lead, "reexecutar")
    assert quadro["campos"][0]["id"] == "mesmo_assim" and (await painel.executar(lead, "reexecutar")).status_code == 400
    await o_app_da_ia_passa(e2e)
    assert len(e2e.helena.textos()) == 2


async def test_desativar_cala_e_ativar_responde_o_que_esperava(e2e: Cenario, painel: Painel):  # noqa: F811
    e2e.ia.etapa = lambda _s, _c: responde("Oi! Como foi o acidente?")
    await o_lead_escreve(e2e, "oi")
    lead = await aberto(e2e)

    async def mandar(funcao: str, **dados: Any) -> dict[str, Any]:
        antes = (list(e2e.helena.notas()), list(e2e.helena.etiquetas()))
        resposta = await painel.executar(lead, funcao, **dados)
        assert resposta.status_code == 200, resposta.text
        await e2e.rodar_fila()
        # Ligar e desligar pelo painel não deixa nota nem etiqueta no atendimento (dono, 18/12).
        assert (list(e2e.helena.notas()), list(e2e.helena.etiquetas())) == antes
        return resposta.json()

    # Com prazo, a mensagem fica guardada e a IA responde assim que alguém liga.
    await mandar("desativar_ia", prazo="120")
    await o_lead_escreve(e2e, "caí da escada")
    await o_app_da_ia_passa(e2e)
    assert e2e.helena.textos() == ["Oi! Como foi o acidente?"]                          # calada
    e2e.ia.etapa = lambda _s, _c: responde("Isso faz quanto tempo?")
    quadro = await painel.previa(lead, "ativar_ia")
    assert "já responde o que o lead mandou (1 mensagem" in quadro["acontece"][0] and quadro["campos"] == []
    ligou = await mandar("ativar_ia")
    await o_app_da_ia_passa(e2e)
    assert e2e.helena.textos()[1:] == ["Isso faz quanto tempo?"]
    assert (await fim(painel, lead, ligou))["fase"] == "respondeu"

    # Sem prazo, o motor dá a mensagem por tratada: a IA só responde já se a pessoa marcar.
    await mandar("desativar_ia", prazo="0")
    await o_lead_escreve(e2e, "foi em 2021")
    await o_app_da_ia_passa(e2e)
    assert len(e2e.helena.textos()) == 2
    e2e.ia.etapa = lambda _s, _c: responde("E ficou alguma sequela?")
    assert [f["texto"] for f in (await painel.previa(lead, "ativar_ia"))["falas"]] == ["foi em 2021"]
    ligou = await mandar("ativar_ia", responder=True)
    await o_app_da_ia_passa(e2e)
    assert e2e.helena.textos()[2:] == ["E ficou alguma sequela?"]
    assert (await fim(painel, lead, ligou))["fase"] == "respondeu"


async def test_depois_que_a_equipe_falou_ativar_nao_fala_por_cima(e2e: Cenario, painel: Painel):  # noqa: F811
    e2e.ia.etapa = lambda _s, _c: responde("Oi! Como foi o acidente?")
    await o_lead_escreve(e2e, "oi")
    lead = await aberto(e2e)
    await a_equipe_escreve(e2e, "Oi Carla, aqui é a Paula. Vou ver o seu caso.")
    assert (await painel.pedir("abrir", lead)).json()["lead"]["ia"].startswith("Em pausa até")
    quadro = await painel.previa(lead, "ativar_ia")
    assert "O lead não recebe nada agora" in quadro["acontece"][0]
    assert (await painel.executar(lead, "ativar_ia")).json()["acompanhar"] is None
    await o_app_da_ia_passa(e2e)
    assert e2e.helena.textos() == ["Oi! Como foi o acidente?"]
    # A equipe respondeu o que o lead escreveu na pausa: ao ligar, a IA não repete a resposta.
    await a_equipe_escreve(e2e, "Pode deixar comigo.")
    await o_lead_escreve(e2e, "obrigada, e o prazo?")
    await a_equipe_escreve(e2e, "Sai esta semana.")
    assert "a equipe já respondeu" in (await painel.previa(lead, "ativar_ia"))["acontece"][0]
    assert (await painel.executar(lead, "ativar_ia")).json()["acompanhar"] is None
    await o_app_da_ia_passa(e2e)
    assert e2e.helena.textos() == ["Oi! Como foi o acidente?"]
    # Reexecutar também não: a última palavra foi da equipe.
    assert "equipe" in (await painel.previa(lead, "reexecutar"))["impede"]
    # O lead escreve: agora ela responde, sabendo o que a atendente disse.
    e2e.ia.etapa = lambda _s, _c: responde("Claro! Me conta como foi?")
    await o_lead_escreve(e2e, "tá bom, e a IA?")
    assert e2e.helena.textos()[-1] == "Claro! Me conta como foi?"
    assert "atendente: Oi Carla, aqui é a Paula" in e2e.pedidos("etapa")[-1]["conteudo"]


async def test_jogar_para_o_closer_e_ele_que_responde(e2e: Cenario, painel: Painel):  # noqa: F811
    linha_closer = _linha_propria(e2e.prompts["closer"], [p for k, p in e2e.prompts.items() if k != "closer"])
    e2e.ia.etapa = lambda s, _c: responde("Vou te explicar os honorários." if linha_closer in s else "Oi! Como foi o acidente?")
    await o_lead_escreve(e2e, "quanto vocês cobram?")
    lead, notas = await aberto(e2e), list(e2e.helena.notas())
    quadro = await painel.previa(lead, "mudar_etapa", etapa="closer")
    assert quadro["pode"] and "O lead não recebe nada agora" in " ".join(quadro["acontece"])
    resposta = await painel.executar(lead, "mudar_etapa", etapa="closer")
    assert resposta.status_code == 200, resposta.text
    await e2e.rodar_fila()
    assert (await e2e.lead())["etapa"] == "closer" and e2e.helena.textos() == ["Oi! Como foi o acidente?"]
    # O card andou e as etiquetas da etapa trocaram na Helena; nota de correção, não (dono, 08/12).
    assert e2e.helena.cards[next(iter(e2e.helena.cards))] == "col-closer" and e2e.helena.notas() == notas
    # O atalho do resultado: o Closer responde a última mensagem.
    assert resposta.json()["atalho"]["funcao"] == "reexecutar"
    assert (await painel.executar(lead, "reexecutar", mesmo_assim=True)).status_code == 200
    await o_app_da_ia_passa(e2e)
    assert e2e.helena.textos()[-1] == "Vou te explicar os honorários." and linha_closer in e2e.pedidos("etapa")[-1]["sistema"]


async def test_o_lead_escreveu_antes_do_dia_marcado(e2e: Cenario, painel: Painel):  # noqa: F811
    """O que a prévia promete: a IA responde e a cadência normal recomeça no lugar do dia marcado."""
    from app.followup import servico

    e2e.ia.etapa = lambda _s, _c: responde("Oi! Como foi o acidente?")
    await o_lead_escreve(e2e, "oi")
    lead = await aberto(e2e)
    await e2e.pool.execute("""update agentesia_agentes set config = jsonb_set(config, '{followup}', $2::jsonb) where id = $1::uuid""", e2e.ids["agente"],
                           '{"ativo": true, "horario": {"inicio": 0, "fim": 24, "dias": [0,1,2,3,4,5,6]}, "intervalo_minimo_min": 5,'
                           ' "passos": [{"apos_horas": 1, "modo": "ia"}, {"apos_horas": 24, "modo": "ia"}]}')
    marcado = await servico.agendar_pela_equipe(e2e.pool, lead["id"], agora() + timedelta(days=3))
    assert marcado["feito"]
    await o_lead_escreve(e2e, "caí da moto em 2021 e quebrei o pé")
    toques = await painel.followups(lead["id"])
    vivos = [t for t in toques if t["situacao"] == "pendente"]
    assert len(vivos) == 1 and vivos[0]["motivo"] != servico.MOTIVO_DA_EQUIPE and vivos[0]["agendado_para"] < agora() + timedelta(hours=2)
    assert next(t for t in toques if t["motivo"] == servico.MOTIVO_DA_EQUIPE or t["agendado_para"] == marcado["quando"])["situacao"] == "cancelado"
