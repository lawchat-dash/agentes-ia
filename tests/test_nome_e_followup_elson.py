"""Teste real de 07/12 (escritório Elson): nomes que não são de quem fala e follow-up com o nome do contato.
Dados inventados; nenhum dado de lead real."""

from __future__ import annotations

import asyncio

from app.cerebro import catalogo
from app.followup import servico


def test_nome_curto_ou_pronome_nao_e_nome():
    for valor in ("Tu", "tu", "Eu", "Ele", "você", "vc", "H", "Jo"):
        assert catalogo.nome_valido(valor) is None, valor


def test_dois_nomes_ligados_por_e_sao_duas_pessoas():
    for valor in ("Heitor e Aquiles", "Ana e Pedro", "Maria & João"):
        assert catalogo.nome_valido(valor) is None, valor


def test_nomes_de_verdade_continuam_valendo():
    for valor in ("Maria Elena de Oliveira", "João Vitor", "Ana", "Bia", "Aquiles de Lima Nunes", "Luiz"):
        assert catalogo.nome_valido(valor) == valor, valor


def test_glossario_do_bpc_traz_hiv_e_dependencia_quimica():
    assert "A H V" in catalogo.GLOSSARIO_BPC and "HIV" in catalogo.GLOSSARIO_BPC
    assert "dependência química" in catalogo.GLOSSARIO_BPC


class _Conexao:
    """Banco falso: o contato no WhatsApp se chama "Lawchat"; os fatos têm o nome dito pelo lead."""

    def __init__(self, fatos):
        self.fatos = fatos

    async def fetchrow(self, sql, *args):
        return {"id": "l1", "nome": "Lawchat", "config_agente": "{}", "config_escritorio": "{}"}

    async def fetch(self, sql, *args):
        return [{"valor": v} for v in self.fatos]


def _contexto(fatos):
    return asyncio.run(servico._contexto_do_lead(_Conexao(fatos), "00000000-0000-0000-0000-000000000001"))


def test_followup_usa_o_nome_que_o_lead_disse():
    lead = _contexto(["Aquiles"])
    assert lead["nome"] == "Aquiles" and lead["nome_contato"] == "Lawchat"


def test_followup_pula_nome_invalido_e_usa_o_completo():
    lead = _contexto(["Heitor e Aquiles", "Aquiles de Lima Nunes"])
    assert lead["nome"] == "Aquiles de Lima Nunes"


def test_followup_sem_nome_dito_sai_sem_nome():
    """O "Oi, Lawchat!" real: o nome dito era inválido ("Heitor e Aquiles") e caía no nome do contato."""
    lead = _contexto(["Heitor e Aquiles"])
    assert lead["nome"] is None and lead["nome_contato"] == "Lawchat"
    primeiro = (lead["nome"] or "").split(" ")[0]
    assert servico.TEXTO_RESERVA.format(virgula=", " if primeiro else "", nome=primeiro).startswith("Oi! Sigo aqui")
