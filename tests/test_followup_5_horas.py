"""Toque de 5 horas com urgência em todos os clientes (dono, 20/12): a abordagem por etapa e o script que grava."""
from __future__ import annotations

import json
import os

import pytest

from app.followup import estrategia, regras
from scripts import followup_de_5_horas as script

AA = {"auxilio_doenca": "nao", "acidente_ano": "2023", "vinculo_na_data": "empregado_registrado"}


def _menu(etapa, horas, usadas=(), fatos=AA):
    return estrategia.menu(etapa, horas, "auxilio_acidente", fatos, list(usadas), contou_do_caso=True)


@pytest.mark.parametrize("etapa", ["closer", "contratos", "assinatura"])
def test_5_horas_leva_urgencia_do_closer_em_diante(etapa):
    assert _menu(etapa, 5)[0] == "urgencia"
    assert estrategia.escolher("ganho", "emocional", _menu(etapa, 5), [], "mesmo_dia") == "urgencia"
    # dúvida no ar vem antes da pressa: 85% dos contratos tiveram a dúvida resolvida, contra 38% dos perdidos
    assert estrategia.escolher("responder_duvida", "duvida_sem_resposta", _menu(etapa, 5), ["responder_duvida"], "mesmo_dia") == "responder_duvida"
    assert _menu(etapa, 24, usadas=["urgencia"])[0] != "urgencia"          # no dia seguinte, outro motivo


def test_na_triagem_5_horas_continua_tirando_o_esforco():
    """No SDR ainda não se sabe se há direito: nada de urgência de contrato."""
    assert _menu("sdr", 5)[0] == "facilitar" and _menu("periododegraca", 5)[0] == "facilitar"


def test_sem_fato_verdadeiro_nao_inventa_pressa():
    recente = {"auxilio_doenca": "sim", "acidente_ano": "2024", "vinculo_na_data": "empregado_registrado"}
    assert "urgencia" not in _menu("closer", 5, fatos=recente)


def test_passos_com_5h_encaixa_ajusta_ou_nao_mexe():
    novo, mapa = script.passos_com_5h([{"apos_horas": h, "modo": "ia"} for h in (1, 24, 72, 168)])
    assert [p["apos_horas"] for p in novo] == [1, 5, 24, 72, 168] and mapa == {0: 0, 1: 2, 2: 3, 3: 4, 4: 5}
    novo, mapa = script.passos_com_5h([{"apos_horas": h, "instrucao": "x"} for h in (1, 6, 24, 72)])
    assert [p["apos_horas"] for p in novo] == [1, 5, 24, 72] and novo[1]["instrucao"] == "x" and all(a == b for a, b in mapa.items())
    assert script.followup_novo({"passos": [{"apos_horas": h} for h in (1, 5, 22, 72)]}) is None
    assert script.followup_novo({"passos": []}) is None


def test_a_etiqueta_de_nunca_respondeu_nao_adianta():
    novo, _ = script.followup_novo({"passos": [{"apos_horas": h} for h in (1, 24, 72)], "limites": {"lead_parado_apos": 3}})
    assert novo["limites"]["lead_parado_apos"] == 4
    novo, _ = script.followup_novo({"passos": [{"apos_horas": h} for h in (1, 6, 24)], "limites": {"lead_parado_apos": 3}})
    assert novo["limites"]["lead_parado_apos"] == 3


def test_cadencia_da_biblioteca():
    assert [i["delay"] for i in script.cadencia_com_5h([{"delay": "1h", "order": 1}, {"delay": "24h", "order": 2}])] == ["1h", "5h", "24h"]
    nova = script.cadencia_com_5h([{"delay": "1h", "order": 1}, {"delay": "6h", "order": 2}, {"delay": "3d", "order": 3}])
    assert [(i["delay"], i["order"]) for i in nova] == [("1h", 1), ("5h", 2), ("3d", 3)]


URL = os.environ.get("AGENTESIA_TESTE_PG_URL")


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_gravar_move_quem_esta_no_meio_e_desfazer_volta(tmp_path):
    import asyncpg

    c = await asyncpg.connect(URL, statement_cache_size=0)
    try:
        esc = await c.fetchval("insert into agentesia_escritorios (nome) values ('Cinco horas') returning id")
        config = {"followup": {"ativo": True, "passos": [{"apos_horas": h, "modo": "ia"} for h in (1, 24, 72, 168)],
                               "limites": dict(regras.LIMITES_PADRAO, lead_parado_apos=3)}, "outra": 1}
        ag = await c.fetchval("insert into agentesia_agentes (id_escritorio, nome, produto, config, situacao) values ($1, 'A', 'catalogo', $2::jsonb, 'ativo') "
                              "returning id", esc, json.dumps(config))

        async def lead(tel, passos):
            ct = await c.fetchval("insert into agentesia_contatos (id_escritorio, telefone_normalizado) values ($1, $2) returning id", esc, tel)
            ca = await c.fetchval("insert into agentesia_canais (id_escritorio, id_canal_helena, numero_normalizado) values ($1, $2, $3) returning id",
                                  esc, f"c-{tel}", f"55{tel}")
            ld = await c.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente) values ($1, $2, $3, $4) returning id", esc, ct, ca, ag)
            for passo, situacao, *motivo in passos:
                await c.execute("insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, motivo) "
                                "values ($1, $2, $3, $4, now(), now() + interval '1 day', $5, $6)", esc, ld, ag, passo, situacao, *(motivo or [None]))
            return ld
        meio = await lead("11900000051", [(0, "enviado"), (1, "enviado"), (2, "pendente")])
        inicio = await lead("11900000052", [(0, "pendente")])
        com_equipe = await lead("11900000053", [(0, "enviado"), (1, "enviado"), (2, "cancelado", "equipe_falou")])
        passos = lambda ld: c.fetch("select passo from agentesia_followups where id_lead = $1 order by passo", ld)  # noqa: E731

        assert (await script.aplicar(c, backup=None, gravar=False))["agentes"] >= 1
        assert [r["passo"] for r in await passos(meio)] == [0, 1, 2]                       # só mostrar não grava
        arquivo = str(tmp_path / "antes.json")
        await script.aplicar(c, backup=arquivo, gravar=True)
        novo = json.loads(await c.fetchval("select config from agentesia_agentes where id = $1", ag))
        assert [p["apos_horas"] for p in novo["followup"]["passos"]] == [1, 5, 24, 72, 168] and novo["outra"] == 1
        assert novo["followup"]["limites"]["lead_parado_apos"] == 4
        assert [r["passo"] for r in await passos(meio)] == [0, 2, 3]                       # segue para 72 h, não volta a 24 h
        assert [r["passo"] for r in await passos(inicio)] == [0]
        assert [r["passo"] for r in await passos(com_equipe)] == [0, 2, 3]                 # a vigia volta no de 72 h, não repete o de 24 h
        with pytest.raises(SystemExit):
            await c.execute("update agentesia_agentes set config = $2::jsonb where id = $1", ag, json.dumps(config))
            await script.aplicar(c, backup=arquivo, gravar=True)                           # não apaga o antes da 1ª rodada
        await c.execute("update agentesia_agentes set config = $2::jsonb where id = $1", ag, json.dumps(novo))
        assert (await script.aplicar(c, backup=None, gravar=False))["agentes"] == 0        # rodar de novo não muda nada
        await script.desfazer(c, arquivo)
        volta = json.loads(await c.fetchval("select config from agentesia_agentes where id = $1", ag))
        assert volta == config and [r["passo"] for r in await passos(meio)] == [0, 1, 2]
        await script.desfazer(c, arquivo)                                                  # duas vezes não anda ninguém para trás
        assert [r["passo"] for r in await passos(meio)] == [0, 1, 2]
        await c.execute("update agentesia_followups set situacao = 'reservado' where id_lead = $1", inicio)
        total = await script.aplicar(c, backup=str(tmp_path / "outro.json"), gravar=True)
        assert total["pulados"] >= 1                                                       # toque saindo agora: fica para depois
        assert json.loads(await c.fetchval("select config from agentesia_agentes where id = $1", ag)) == config
    finally:
        await c.execute("update agentesia_agentes set situacao = 'arquivado' where nome = 'A' and produto = 'catalogo'")
        c.terminate()


@pytest.mark.parametrize("texto, barra", [
    ("Posso confirmar com a equipe a dúvida dos primeiros meses e explicar aqui.", True),
    ("Vou verificar com o advogado e te falo.", True), ("Quer que eu confirme isso?", True),
    ("Posso confirmar seus dados para seguir?", False), ("Você pode conversar com a equipe por videochamada.", False),
    ("Se preferir, converse com a sua família e me diga.", False)])
def test_nao_promete_confirmar_com_quem_nao_e_avisado(texto, barra):
    import re

    from app.followup import agente
    normal = re.sub(r"\s+", " ", re.sub(r"[^\w$%? ]+", " ", agente._normal(texto)))
    assert bool(agente._PROMETE_CONFIRMAR.search(normal)) is barra


def test_maximo_de_toques_nao_perde_o_de_24_horas():
    def limites(horas, **l):
        atual = {"passos": [{"apos_horas": h, "modo": "ia"} for h in horas], "limites": {**regras.LIMITES_PADRAO, **l}}
        return script.followup_novo(atual)[0]["limites"]
    assert limites((1, 24, 72), max_toques_sem_resposta=2, lead_parado_apos=3) == {
        **regras.LIMITES_PADRAO, "max_toques_sem_resposta": 3, "lead_parado_apos": 4}
    assert limites((1, 24, 72), max_toques_sem_resposta=0, lead_parado_apos=0)["max_toques_sem_resposta"] == 0
    assert limites((1, 24, 72), max_toques_sem_resposta=1, lead_parado_apos=1) == {
        **regras.LIMITES_PADRAO, "max_toques_sem_resposta": 1, "lead_parado_apos": 1}          # o de 1 h não saiu do lugar
    assert limites((0.5, 1, 2, 3, 24), lead_parado_apos=3)["lead_parado_apos"] == 3


def test_numero_oficial_pula_o_de_5_horas_quando_custaria_a_janela():
    from datetime import datetime, timedelta, timezone
    config = regras.Config.de({"ativo": True, "passos": [{"apos_horas": h, "modo": "ia"} for h in (1, 5, 22, 72, 168)]})
    sp = timezone(timedelta(hours=-3))

    def pula(parou, quando):
        return regras.pula_o_do_meio(config, 1, quando, parou)
    segunda = datetime(2026, 12, 14, 9, 0, tzinfo=sp)
    assert pula(segunda, segunda + timedelta(hours=5)) is None                              # 14 h, e o de 22 h cabe às 7h45..8h+ do dia seguinte
    assert pula(segunda.replace(hour=15), datetime(2026, 12, 15, 8, 31, tzinfo=sp)) == 2    # o de 5 h às 8h31 tiraria o de 22 h da janela
    sabado = datetime(2026, 12, 12, 19, 0, tzinfo=sp)
    assert pula(sabado, datetime(2026, 12, 14, 12, 37, tzinfo=sp)) == 2                     # janela fechada: não manda duas aprovadas no dia
    assert regras.pula_o_do_meio(config, 2, segunda, segunda) is None and regras.pula_o_do_meio(config, 1, segunda, None) is None


@pytest.mark.parametrize("texto, barra", [
    ("A insistência de antes pode ter deixado você desconfiado.", True), ("Desculpe por ter repetido a pergunta.", True),
    ("Desculpa pelas mensagens!", True),
    ("Pra facilitar, posso começar sua ficha agora.", False), ("Você contou que repete o movimento no trabalho.", False)])
def test_nao_comenta_as_proprias_mensagens(texto, barra):
    import re

    from app.followup import agente
    normal = re.sub(r"\s+", " ", re.sub(r"[^\w$%? ]+", " ", agente._normal(texto)))
    assert bool(agente._FALA_DE_SI_MESMA.search(normal)) is barra
