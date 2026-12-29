"""28/12 (Sousa & Costa): a pessoa assinou pelo link com o atendimento já concluído. A transferência espera ele reabrir, e o
lembrete de assinatura não vai para a fila da Helena depois de 24 h no número oficial (chegava depois de assinar)."""

import json

import httpx
import pytest

from app import acoes
from app.canal.helena_conta import ErroHelenaApi, HelenaConta
from app.contrato import servico
from tests.test_contrato_assinado import _limpar, _preparar, _repo
from tests.test_zapsign_agente import FATOS, ZapSignFalsa, _drenar, _executor, _montar, _pedir_contrato, precisa_pg

ENCERRADA = {"error": True, "key": "", "text": "Não é possível transferir uma sessão encerrada", "isUnsolvableError": False}


def test_reconhece_so_o_atendimento_concluido():
    assert acoes.atendimento_concluido(ErroHelenaApi("erro_helena", "HTTP 500: " + json.dumps(ENCERRADA, ensure_ascii=False), 500))
    assert not acoes.atendimento_concluido(ErroHelenaApi("erro_helena", "HTTP 500: equipe não encontrada", 500))


def _com_transferencia(executor, helena):
    """Troca só a transferência da Helena de mentira: concluída responde o erro dela."""
    original = executor._helena_por_token

    def cria(token, url):
        conta = original(token, url)
        antiga = conta._http._transport.handler

        def responde(pedido):
            if pedido.url.path.endswith("/transfer"):
                helena["pedidos"].append((pedido.url.path.split("/")[-2], json.loads(pedido.content)["newDepartmentId"]))
                if helena["erro"]:
                    return httpx.Response(500, json=helena["erro"])
                return httpx.Response(200, json={})
            return antiga(pedido)
        return HelenaConta(token, url, httpx.AsyncClient(transport=httpx.MockTransport(responde)))
    executor._helena_por_token = cria


@precisa_pg
async def test_transferencia_espera_o_atendimento_reabrir():
    repo = await _repo()
    pool = repo._pool
    try:
        esc, lead, _ = await _preparar(pool, config_agente={"contrato": {"id_equipe_assinado": "pre-processual"}})
        zapsign, mensagens, notas = ZapSignFalsa(), [], []
        executor, helena = _executor(pool, zapsign, mensagens, notas), {"erro": ENCERRADA, "pedidos": []}
        _com_transferencia(executor, helena)
        await _pedir_contrato(repo, esc, lead, FATOS)
        await _drenar(executor)
        token = await pool.fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", lead)
        zapsign.assinar(1)
        await servico.receber_webhook(pool, str(esc), {"event_type": "doc_signed", "token": token})
        await _drenar(executor, 20)
        ver = "select situacao, tentativas, proxima_em > now() as espera from agentesia_acoes where id_lead = $1 and tipo = 'transferir'"
        ja = "update agentesia_acoes set proxima_em = now() where id_lead = $1 and tipo = 'transferir'"
        for _ in range(8):                               # mais vezes do que a fila tentava antes de desistir
            await pool.execute(ja, lead)
            await _drenar(executor, 2)
        assert dict(await pool.fetchrow(ver, lead)) == {"situacao": "pendente", "tentativas": 0, "espera": True}
        assert len(helena["pedidos"]) >= 9
        # Ela voltou a falar num atendimento novo: transfere esse, uma vez só.
        helena["erro"] = None
        await pool.execute("update agentesia_leads set id_sessao_helena = 'sessao-nova' where id = $1", lead)
        await pool.execute(ja, lead)
        await _drenar(executor, 3)
        assert (await pool.fetchrow(ver, lead))["situacao"] == "feita"
        assert helena["pedidos"][-1] == ("sessao-nova", "pre-processual")
        assert not await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'acao_falhou_transferir'", lead)
    finally:
        await _limpar(pool, repo)


@precisa_pg
@pytest.mark.parametrize("dados, erro, dias, situacao", [
    ({"esperar_reabrir": True}, ENCERRADA, 31, "falhou"),                       # não espera para sempre
    ({}, ENCERRADA, 0, "pendente"),                                             # as outras transferências seguem como eram
    ({"esperar_reabrir": True}, {"text": "equipe não encontrada"}, 0, "pendente")])
async def test_outros_erros_da_transferencia_seguem_contando_tentativa(dados, erro, dias, situacao):
    repo = await _repo()
    pool = repo._pool
    try:
        esc, lead, _ = await _montar(pool)
        executor, helena = _executor(pool, ZapSignFalsa(), [], []), {"erro": erro, "pedidos": []}
        _com_transferencia(executor, helena)
        await repo.enfileirar_acoes(id_escritorio=str(esc), id_lead=str(lead), id_turno=None, acoes=[
            {"tipo": "transferir", "chave_unica": f"{lead}:t", "dados": {"id_equipe": "e1", **dados}}])
        await pool.execute("update agentesia_acoes set criado_em = now() - make_interval(days => $2) where id_lead = $1", lead, dias)
        await executor.rodar_uma_vez()
        acao = await pool.fetchrow("select situacao, tentativas from agentesia_acoes where id_lead = $1 and tipo = 'transferir'", lead)
        assert (acao["situacao"], acao["tentativas"]) == (situacao, 1)
    finally:
        await _limpar(pool, repo)


@precisa_pg
@pytest.mark.parametrize("tipo, horas, sai", [("oficial", 25, False), ("oficial", 2, True), ("nao_oficial", 25, True)])
async def test_lembrete_no_oficial_so_dentro_das_24_horas(tipo, horas, sai, monkeypatch):
    monkeypatch.setattr(acoes, "minutos_ate_o_horario", lambda agora: 0)
    repo = await _repo()
    pool = repo._pool
    try:
        esc, lead, _ = await _montar(pool)
        zapsign, mensagens, notas = ZapSignFalsa(), [], []
        executor = _executor(pool, zapsign, mensagens, notas)
        await _pedir_contrato(repo, esc, lead, FATOS)
        await _drenar(executor)
        await pool.execute("update agentesia_canais set tipo = $2 where id_escritorio = $1", esc, tipo)
        await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = now() - make_interval(hours => $2) where id = $1", lead, horas)
        await pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and tipo = 'lembrar_assinatura'", lead)
        antes = len(mensagens)
        await _drenar(executor)
        assert (len(mensagens) > antes) is sai
        assert await pool.fetchval("select resultado->>'lembrete' from agentesia_acoes where id_lead = $1 and tipo = 'lembrar_assinatura'",
                                   lead) == ("enviado" if sai else "janela_fechada")
        assert any("O lembrete com o link não saiu" in n for n in notas) is not sai
    finally:
        await _limpar(pool, repo)
