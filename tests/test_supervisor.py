"""Supervisor das trocas (dono, 20/12, app/supervisor.py): uma IA decide a troca, a outra confere antes de valer."""
from __future__ import annotations

import pytest

from app import supervisor
from app.cerebro import turno
from app.modelo import ModeloFalso
from tests.test_auditoria_7dias_qualificacao import COMPLETO, PASSA, textos
from tests.test_qualifica_14_12 import entrada, extrai, resposta

CERTA = {"veredito": "certa", "prova": "", "explicacao": "Seguiu o roteiro.", "pergunta": ""}
ERRADA = {"veredito": "errada", "prova": "sou aposentado", "explicacao": "O lead disse que é aposentado.",
          "pergunta": "Só pra confirmar: você já é aposentado hoje?"}
FICA = resposta("Certo! Me conta: você já se aposentou?")


async def rodar(julgamento, respostas, *, sup="gpt-6-luna"):
    modelo = ModeloFalso({"extrator": extrai(), "etapa": list(respostas), "supervisor": [julgamento]})
    e = entrada(["Não"], fatos=COMPLETO)
    e.modelo_supervisor = sup
    return await turno.processar(modelo, e)


def evento(saida):
    return next((e for e in saida.eventos if e["tipo"] == supervisor.EVENTO), None)


async def test_concordou_a_troca_vale_e_fica_registrada():
    saida = await rodar(CERTA, [PASSA, PASSA])
    assert saida.etapa_depois == "closer"
    assert any(c.papel == "supervisor" for c in saida.chamadas)          # decidindo: vai na conta junto com o turno
    ev = evento(saida)
    assert ev and ev["detalhe"]["veredito"] == "certa" and ev["detalhe"]["modo"] == "ativo" and ev["detalhe"]["agiu"] == ""


async def test_discordou_e_a_ia_refez():
    saida = await rodar(ERRADA, [PASSA, FICA])
    assert saida.etapa_depois == "sdr" and evento(saida)["detalhe"]["agiu"] == "refez"
    assert "O lead disse que é aposentado." in " ".join(g["orientacao"] for g in saida.reprovacoes[0])


async def test_discordou_e_a_ia_insistiu_a_troca_nao_vale_e_sai_a_pergunta():
    saida = await rodar(ERRADA, [PASSA, PASSA])
    assert saida.etapa_depois == "sdr" and textos(saida) == [ERRADA["pergunta"]]
    assert evento(saida)["detalhe"]["agiu"] == "segurou"


async def test_em_silencio_nao_julga_no_turno():
    saida = await rodar(ERRADA, [PASSA, PASSA], sup=None)
    assert saida.etapa_depois == "closer" and evento(saida) is None


async def test_duvida_nao_segura():
    saida = await rodar({**ERRADA, "veredito": "duvida"}, [PASSA, PASSA])
    assert saida.etapa_depois == "closer" and evento(saida)["detalhe"]["veredito"] == "duvida"


def test_trocas_julgadas():
    assert supervisor.julga("sdr", "closer") and supervisor.julga("closer", "desqualificado")
    assert not supervisor.julga("closer", "contratos") and not supervisor.julga("sdr", "sdr") and not supervisor.julga(None, "closer")


@pytest.mark.parametrize("modo, n, ativo", [("auto", 29, False), ("auto", 30, True), ("silencioso", 99, False),
                                             ("ativo", 0, True), ("desligado", 99, False)])
async def test_liga_sozinho_na_trigesima(monkeypatch, modo, n, ativo):
    monkeypatch.setenv("AGENTESIA_SUPERVISOR", modo)

    class Pool:
        async def fetchval(self, *_a):
            return n
    supervisor._contagem.update(em=float("-inf"))
    assert await supervisor.ativo(Pool()) is ativo
    supervisor._contagem.update(em=float("-inf"))


def test_o_roteiro_do_escritorio_vai_ao_supervisor():
    c = supervisor.conteudo(caso="Auxílio-Acidente", de="sdr", para="closer", roteiro="PERGUNTE SE TEM CNH",
                            mensagens=[{"autor": "lead", "texto": "oi, meu CPF é 529.982.247-25"}, {"autor": "você", "texto": "Olá!"}])
    assert "PERGUNTE SE TEM CNH" in c and "529.982" not in c and "LEAD: oi" in c and "IA: Olá!" in c


# ---------------------------------------------------------------- em silêncio: a ação da fila
class _Pool:
    def __init__(self, roteiro="PERGUNTE O ADVOGADO"):
        self.executados, self.roteiro = [], roteiro

    async def fetch(self, sql, *a):
        if "lead_fatos" in sql:
            return [{"chave": "acidente_ano", "valor": "2024"}, {"chave": "vinculo_na_data", "valor": '"clt"'}]
        return [{"autor": "lead", "texto": "sou aposentado"}, {"autor": "ia", "texto": "Maravilha! Vamos seguir."}]

    async def fetchval(self, sql, *a):
        return self.roteiro if "agente_etapas" in sql else None

    async def execute(self, sql, *a):
        self.executados.append((sql, a))

    async def executemany(self, sql, linhas):
        self.executados.append((sql, list(linhas)))


async def test_em_silencio_a_fila_julga_e_registra_sem_mexer_no_lead():
    import json
    from types import SimpleNamespace

    from app.acoes import DESCRICOES, SEM_HELENA, Executor
    pool, e = _Pool(), Executor.__new__(Executor)
    e._pool = pool

    async def gerar(**k):
        assert k["modelo"] == supervisor.modelo() and "PERGUNTE O ADVOGADO" in k["conteudo"] and "sou aposentado" in k["conteudo"]
        assert "CONTA DO SISTEMA" in k["conteudo"] and "ano do acidente: 2024" in k["conteudo"]
        return SimpleNamespace(dados=ERRADA, chamadas=[SimpleNamespace(
            papel="supervisor", modelo="gpt-6-luna", tokens_entrada=900, tokens_saida=80, custo_usd=0.01, duracao_ms=900,
            sucesso=True, erro=None)])

    async def lead(*a):
        return {"id": "l1", "id_agente": "a1", "etapa": "closer", "config_agente": {}, "produto": "x"}

    async def caso(*a):
        return "Auxílio-Acidente"
    e._modelo, e._lead_completo, e._nome_do_caso = SimpleNamespace(gerar=gerar), lead, caso
    r = await e._supervisionar_troca({"id_escritorio": "e1", "lead": {"id": "l1"}}, {"de": "sdr", "para": "closer", "_id_acao": 7})
    assert r == {"supervisor": "errada"}
    # Dono, 20/12: vai na conta do escritório, como "Supervisor" no relatório de consumo.
    cobrado = [linhas for sql, linhas in pool.executados if "agentesia_chamadas_ia" in sql]
    assert cobrado and cobrado[0][0][0] == "e1" and cobrado[0][0][2] == "supervisor" and cobrado[0][0][6] == 0.01
    from app.cobranca.rotas import NOMES_PAPEL
    assert NOMES_PAPEL["supervisor"] == "Supervisor"
    sql, args = next((s_, a_) for s_, a_ in pool.executados if "agentesia_eventos" in s_)
    assert "agentesia_eventos" in sql and args[2] == supervisor.EVENTO
    d = json.loads(args[5])
    assert d["modo"] == "silencioso" and d["agiu"] == "" and d["de"] == "sdr" and d["custo_usd"] == 0.01
    a = supervisor.acao("l1", "t1", "sdr", "closer")
    assert a["tipo"] in SEM_HELENA and a["tipo"] in DESCRICOES and hasattr(Executor, "_" + a["tipo"])


async def test_em_duvida_a_ia_esclarece_uma_vez():
    # 23/12 (22/12: carteira "não", "não" e "sempre carteira assinada"): resposta confusa do que decide o direito.
    duvida = {**ERRADA, "veredito": "duvida", "pergunta": "No dia do acidente você era registrado?"}
    saida = await rodar(duvida, [PASSA, resposta("Só pra eu não errar: no dia do acidente você era registrado?")])
    assert saida.etapa_depois == "sdr" and evento(saida)["detalhe"]["agiu"] == "refez"
    assert any("registrado?" in t for t in textos(saida))
