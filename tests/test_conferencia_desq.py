"""Conferência do lead desqualificado (dono, 19/12, Altanair 289c334c)."""
from __future__ import annotations

import json
from types import SimpleNamespace

from app import conferencia_desq as c


def test_conversa_sai_sem_numeros_pessoais_nem_midia():
    texto = c.conversa([{"autor": "lead", "texto": "meu cpf 123.456.789-00 e o zap (31) 98888-7777, ana@x.com"},
                        {"autor": "ia", "texto": "[mídia enviada: https://x/a.ogg]"}, {"autor": "lead", "texto": "recebi em 2019 R$ 1.500"}])
    assert "123" not in texto and "98888" not in texto and "@" not in texto and "mídia" not in texto
    assert "2019 R$ 1.500" in texto and texto.startswith("LEAD:")


def test_regra_do_escritorio_so_quando_ligada():
    assert c.regras_do_escritorio({"desqualifica_sem_documento_medico": True})
    assert not c.regras_do_escritorio({}) and not c.regras_do_escritorio(None)


def test_desliga_pelo_ambiente(monkeypatch):
    assert c.ligada()
    monkeypatch.setenv("AGENTESIA_CONFERIR_DESQUALIFICADOS", "0")
    assert not c.ligada()


class _Pool:
    def __init__(self):
        self.executados = []

    async def fetch(self, *a):
        return [{"autor": "lead", "texto": "recebi auxílio doença e voltei a trabalhar"}]

    async def fetchval(self, sql, *a):
        return "Escritório X"

    async def execute(self, sql, *a):
        self.executados.append((sql, a))


async def _rodar(veredito, etapa="desqualificado"):
    from app.acoes import Executor

    pool, e = _Pool(), Executor.__new__(Executor)
    e._pool = pool

    async def gerar(**k):
        assert k["modelo"] == c.modelo() and "recebi auxílio doença" in k["conteudo"]
        return SimpleNamespace(dados={"veredito": veredito, "motivo_usado": "já recebe", "prova": "voltei a trabalhar",
                                      "explicacao": "Era auxílio-doença."}, chamadas=[SimpleNamespace(custo_usd=0.004)])

    async def lead(*a):
        return {"id": "l1", "etapa": etapa, "nome": "Ana", "telefone_normalizado": "5531988887777", "config_agente": {}, "produto": "x"}

    async def caso(*a):
        return "Auxílio-Acidente"
    e._modelo, e._lead_completo, e._nome_do_caso = SimpleNamespace(gerar=gerar), lead, caso
    r = await e._conferir_desqualificacao({"id_escritorio": "e1", "lead": {"id": "l1"}}, {"_id_acao": 7})
    return r, pool.executados


async def test_errada_avisa_o_dono_e_nao_fala_com_o_lead():
    r, feitos = await _rodar("errada")
    assert r == {"conferencia": "errada"}
    assert c.EVENTO_ERRADA in feitos[0][1]
    avisos = [a for s, a in feitos if "agentesia_acoes" in s]
    assert avisos and all(a[2] == "alertar_dono" for a in avisos)
    texto = json.loads(avisos[0][4])["texto"]
    assert "parece ter direito" in texto and "Ana" in texto and "Escritório X" in texto


async def test_certa_so_registra_e_lead_que_ja_voltou_nao_confere():
    r, feitos = await _rodar("certa")
    assert r == {"conferencia": "certa"} and len(feitos) == 1 and c.EVENTO_CERTA in feitos[0][1]
    r, feitos = await _rodar("errada", etapa="closer")
    assert r == {"conferencia": "ja_saiu_do_desqualificado"} and not feitos


def test_acao_entra_na_fila_tres_minutos_depois():
    from app.acoes import DESCRICOES, SEM_HELENA, Executor
    a = c.acao("l1", "t1")
    assert a["tipo"] in SEM_HELENA and a["tipo"] in DESCRICOES and a["atraso_s"] == 180
    assert hasattr(Executor, "_" + a["tipo"])
