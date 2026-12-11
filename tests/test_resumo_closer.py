"""Resumo da conversa para quem assume o lead qualificado (dono, 11/12): quando nasce, a nota no atendimento com
"📝 Resumo da conversa" no topo, o custo no consumo (papel resumo_qualificacao) e uma vez por lead."""
import pytest

from app.contrato import resumo_closer
from app.modelo import ModeloFalso
from tests.test_contrato_assinado import _limpar, _preparar, _repo
from tests.test_zapsign_agente import ZapSignFalsa, _drenar, _executor, precisa_pg

RESUMO = "👤 *Quem é:* Maria, 41, BH\n📂 *Benefício:* Auxílio-acidente\n✅ *Por que está qualificado:* caiu de moto em 2017"


def test_entrou_qualificado():
    assert resumo_closer.entrou_qualificado("sdr", "closer")
    assert resumo_closer.entrou_qualificado("periodo_graca", "coleta_dados")      # pulou direto para o contrato
    assert resumo_closer.entrou_qualificado("sdr", "analise_manual")
    assert not resumo_closer.entrou_qualificado("closer", "closer")
    assert not resumo_closer.entrou_qualificado("closer", "contratos")            # já tinha passado pelo Closer
    assert not resumo_closer.entrou_qualificado("sdr", "desqualificado")
    assert not resumo_closer.entrou_qualificado("contratos", "assinatura")
    assert not resumo_closer.entrou_qualificado("sdr", None)


def test_ligado_e_nota():
    assert resumo_closer.ligado({}) and resumo_closer.ligado(None)
    assert not resumo_closer.ligado({"resumo_qualificacao": {"ligado": False}})
    nota = resumo_closer.nota(RESUMO, "Auxílio-Acidente")
    assert nota.startswith("📝 Resumo da conversa\n\n📂 Caso: Auxílio-Acidente") and nota.endswith("caiu de moto em 2017")


@precisa_pg
async def test_resumo_da_conversa_vira_nota_e_conta_no_consumo():
    repo = await _repo()
    pool = repo._pool
    try:
        esc, lead, _ = await _preparar(pool, aviso=False)
        await pool.execute("update agentesia_leads set id_sessao_helena = coalesce(id_sessao_helena, 'sessao-1') where id = $1", lead)
        modelo = ModeloFalso({resumo_closer.PAPEL_IA: {"resumo": RESUMO}})
        notas, mensagens = [], []
        executor = _executor(pool, ZapSignFalsa(), mensagens, notas, modelo=modelo)
        acao = [{"tipo": resumo_closer.CHAVE, "chave_unica": f"{lead}:{resumo_closer.CHAVE}", "dados": {}}]
        await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=str(lead), id_turno=None, acoes=acao)
        await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=str(lead), id_turno=None, acoes=acao)   # repetido: nada
        await _drenar(executor, 10)
        resumos = [n for n in notas if n.startswith(resumo_closer.TITULO)]
        assert len(resumos) == 1 and RESUMO in resumos[0]
        assert len(modelo.pedidos) == 1 and "caí de moto em 2017" in modelo.pedidos[0]["conteudo"]
        assert await pool.fetchval(
            "select count(*) from agentesia_chamadas_ia where id_escritorio = $1 and papel = $2", esc, resumo_closer.PAPEL_IA) == 1
        assert mensagens == []                                       # nada vai para o lead
    finally:
        await _limpar(pool, repo)
