"""20/12: o vídeo de abertura saía de novo depois de um reinício do servidor. Na dúvida se saiu, não repete. E o que o
WhatsApp confirmou que não entregou vai mais uma vez, uma só.

Só roda com AGENTESIA_TESTE_PG_URL (node db/testes/servidor_local.mjs PORTA)."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.banco.tipos import Agente, Escritorio
from app.canal.helena import ErroHelena
from app.cerebro import turno as cerebro
from app.pipeline import Atendimento
from tests.test_confiabilidade_fila import _executor, _ok, fila  # noqa: F401
from tests.test_robustez_pg import URL

pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
VIDEO = "https://midia.invalid/abertura.mp4"
PARTES = [{"tipo": "midia", "url": VIDEO}, {"tipo": "texto", "texto": "Olá! Me chamo Laura."}, {"tipo": "texto", "texto": "Qual o seu nome?"}]


async def _envia(pool, b, helena, partes=PARTES):
    """O envio do turno de verdade (pipeline._enviar) com uma Helena falsa. Devolve (repositório, id do turno)."""
    from app.banco.postgres import RepositorioPostgres

    repo = RepositorioPostgres(pool)
    lead = await repo.lead(str(b["lead"]))
    await repo.gravar_mensagem(lead=lead, autor="lead", tipo="texto", texto="Oi", texto_extraido=None, url_midia=None,
                               enviada_em=_agora(), id_externo=None)
    id_turno = await repo.abrir_turno(lead=lead, modo="producao", etapa_antes=None)
    await pool.execute("update agentesia_mensagens set id_turno = $2::uuid where id_lead = $1", b["lead"], id_turno)
    atendimento = Atendimento(repo, None, None, helena, digitar=False)
    escritorio = Escritorio(id=str(b["esc"]), nome="x")
    agente = Agente(id="a", id_escritorio=str(b["esc"]), id_canal=str(b["canal"]), nome="Laura", produto="x", modo="producao", situacao="ativo", config={})
    try:
        await atendimento._enviar(escritorio, agente, lead, id_turno, cerebro.Saida(mensagens=[dict(p) for p in partes]), "producao",
                                  lidos=(None, "token"))
    except asyncio.CancelledError:
        pass                                             # o servidor caiu aqui
    return repo, id_turno


def _agora():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


class Helena:
    """Anota o que saiu; `no_video` decide o que acontece quando o vídeo sai."""

    def __init__(self, no_video=None):
        self.saiu, self.no_video = [], no_video

    async def enviar(self, *, token, id_sessao, id_canal, texto=None, url_arquivo=None):
        self.saiu.append(texto or url_arquivo)
        if url_arquivo and self.no_video:
            await self.no_video()
        return f"m-{id(self)}-{len(self.saiu)}"


async def _reinicia(pool, b, repo, id_turno, executor):
    await pool.execute("update agentesia_turnos set iniciado_em = now() - interval '2 minutes' where id = $1::uuid", id_turno)
    await pool.execute("update agentesia_leads set processando_ate = null where id = $1", b["lead"])
    fechado = next(i for i in await repo.fechar_turnos_interrompidos() if i["id_turno"] == id_turno)
    for _ in range(3):
        await pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and situacao = 'pendente'", b["lead"])
        await executor.rodar_uma_vez()
    return fechado


def _mandadas(pedidos):
    return [p[2].get("text") or p[2].get("fileUrl") for p in pedidos if p[1].endswith("/message")]


async def test_servidor_que_caiu_ao_mandar_o_video_nao_manda_de_novo(fila):  # noqa: F811
    pool, b, _por, _ver = fila
    executor, pedidos = _executor(pool, _ok)

    async def cai():
        raise asyncio.CancelledError
    repo, id_turno = await _envia(pool, b, Helena(cai))
    fechado = await _reinicia(pool, b, repo, id_turno, executor)
    assert (fechado["enviadas"], fechado["devolvidas"]) == (1, 0)           # o lead não volta para a fila: sem 2º vídeo
    assert _mandadas(pedidos) == ["Olá! Me chamo Laura.", "Qual o seu nome?"]      # só o que faltava


async def test_envio_normal_do_video_fica_com_uma_linha_so(fila):  # noqa: F811
    pool, b, _por, _ver = fila
    await _envia(pool, b, Helena())
    linhas = await pool.fetch("select url_midia, situacao_envio, id_externo from agentesia_mensagens where id_lead = $1 and autor = 'ia' "
                              "and url_midia is not null", b["lead"])
    assert [(r["url_midia"], r["situacao_envio"], bool(r["id_externo"])) for r in linhas] == [(VIDEO, "enviada", True)]


async def test_eco_do_video_que_chega_antes_da_resposta_da_helena(fila):  # noqa: F811
    """O eco põe o id na linha do vídeo durante o envio sem confirmação: uma linha só, enviada, sem aviso."""
    from app.banco.postgres import RepositorioPostgres
    pool, b, _por, _ver = fila

    async def eco_e_silencio():
        assert await RepositorioPostgres(pool).ligar_eco_a_ia(str(b["esc"]), str(b["lead"]), id_externo=f"eco-{b['lead']}", texto=None,
                                                              url_midia=VIDEO)
        raise ErroHelena("sem_confirmacao (ReadTimeout)")
    await _envia(pool, b, Helena(eco_e_silencio))
    linhas = await pool.fetch("select situacao_envio, id_externo from agentesia_mensagens where id_lead = $1 and autor = 'ia' "
                              "and url_midia is not null", b["lead"])
    assert [tuple(r) for r in linhas] == [("enviada", f"eco-{b['lead']}")]


async def test_video_recusado_fica_como_nao_entregue(fila):  # noqa: F811
    pool, b, _por, _ver = fila

    async def recusa():
        raise ErroHelena("HTTP 400")
    await _envia(pool, b, Helena(recusa))
    linhas = await pool.fetch("select situacao_envio, texto_extraido from agentesia_mensagens where id_lead = $1 and autor = 'ia' "
                              "and url_midia is not null", b["lead"])
    assert len(linhas) == 1 and linhas[0]["situacao_envio"] == "falhou" and "NÃO ENTREGUE" in linhas[0]["texto_extraido"]


async def test_parte_pulada_antes_do_reinicio_nao_repete_a_que_ja_saiu(fila):  # noqa: F811
    """O vídeo de apresentação só sai das 8h às 20h: fora disso é pulado, e a contagem do que saiu ficava uma parte atrás."""
    from app.banco.postgres import RepositorioPostgres
    pool, b, por, _ver = fila
    executor, pedidos = _executor(pool, _ok)
    repo = RepositorioPostgres(pool)
    id_turno = await pool.fetchval(
        """insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, concluido_em)
           values ($1, $2, 'producao', 'erro', 'turno_interrompido', now()) returning id""", b["esc"], b["lead"])
    await repo.gravar_mensagem(lead=await repo.lead(str(b["lead"])), autor="ia", tipo="texto", texto=PARTES[1]["texto"], texto_extraido=None,
                               url_midia=None, enviada_em=_agora(), id_externo=None, id_turno=str(id_turno), situacao_envio="enviada")
    await por("retomar_envio", {"id_turno": str(id_turno), "partes": [
        {"url": "https://midia.invalid/ptv.mp4"}, {"texto": PARTES[1]["texto"]}, {"texto": PARTES[2]["texto"]}]})
    for _ in range(2):
        await executor.rodar_uma_vez()
    assert _mandadas(pedidos) == [PARTES[2]["texto"]]


# ------------------------------------------------------------------ falha confirmada: mais uma vez, e só uma
async def _video_que_nao_chega(pool, b, status_do_segundo, *, envio_do_segundo=200):
    """O 1º vídeo saiu e a Helena diz FAILED; `status_do_segundo` é a entrega do reenviado. Devolve os vídeos reenviados."""
    await _envia(pool, b, Helena())
    primeiro = await pool.fetchval("select id_externo from agentesia_mensagens where id_lead = $1 and url_midia = $2", b["lead"], VIDEO)

    def rede(pedido):
        caminho = pedido.url.path
        if caminho.endswith("/status"):
            falhou = f"/{primeiro}/" in caminho or ("/segundo-" in caminho and status_do_segundo == "FAILED")
            return httpx.Response(200, json={"status": "FAILED", "failureReason": "mídia"} if falhou else {"status": "DELIVERED"})
        if caminho.endswith("/message"):
            return httpx.Response(envio_do_segundo, json={"id": f"segundo-{b['lead']}"})
        return httpx.Response(200, json={})
    executor, pedidos = _executor(pool, rede)
    for _ in range(6):
        await pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and situacao = 'pendente'", b["lead"])
        await executor.rodar_uma_vez()
    return _mandadas(pedidos)


async def _avisos(pool, b):
    return (await pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'envio_falhou'", b["lead"]),
            await pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1 and tipo = 'nota' "
                                "and chave_unica like '%:problema:envio_falhou:%'", b["lead"]))


async def test_video_nao_entregue_vai_mais_uma_vez_e_chega(fila):  # noqa: F811
    pool, b, _por, _ver = fila
    assert await _video_que_nao_chega(pool, b, "DELIVERED") == [VIDEO]
    assert await _avisos(pool, b) == (0, 0)                                 # chegou: nada para a equipe fazer
    assert await pool.fetchval("select count(*) from agentesia_mensagens where id_lead = $1 and url_midia = $2 and situacao_envio = 'enviada'",
                               b["lead"], VIDEO) == 1


@pytest.mark.parametrize("envio", [200, 500])
async def test_video_que_falha_de_novo_para_e_avisa(fila, envio):  # noqa: F811
    pool, b, _por, _ver = fila
    assert len(await _video_que_nao_chega(pool, b, "FAILED", envio_do_segundo=envio)) == 1       # nunca uma 3ª vez
    assert await _avisos(pool, b) == (1, 1)


async def test_video_nao_entregue_com_a_equipe_na_conversa_so_avisa(fila):  # noqa: F811
    pool, b, _por, _ver = fila
    await pool.execute("update agentesia_leads set estado = 'pausado' where id = $1", b["lead"])
    repo_linha = {"url_midia": VIDEO, "id_turno": None, "id_lead": b["lead"]}
    from app.banco.postgres import RepositorioPostgres
    repo = RepositorioPostgres(pool)
    repo_linha["id_turno"] = await repo.abrir_turno(lead=await repo.lead(str(b["lead"])), modo="producao", etapa_antes=None)
    assert not await repo.repetir_midia(str(b["esc"]), repo_linha)


async def test_aviso_de_falha_pelo_webhook_tambem_manda_mais_uma_vez(fila):  # noqa: F811
    from types import SimpleNamespace
    pool, b, _por, _ver = fila
    repo, _ = await _envia(pool, b, Helena())
    id_externo = await pool.fetchval("select id_externo from agentesia_mensagens where id_lead = $1 and url_midia = $2", b["lead"], VIDEO)
    evento = SimpleNamespace(id_externo=id_externo, motivo=None, bruto={"content": {"status": "FAILED", "companyId": ""}})
    feito = await Atendimento(repo, None, None, None)._status_de_envio(evento, str(b["esc"]))
    assert feito["motivo"] == "midia_reenviada" and await _avisos(pool, b) == (0, 0)
    dados = await pool.fetchval("select dados from agentesia_acoes where id_lead = $1 and tipo = 'enviar_mensagem'", b["lead"])
    assert (json.loads(dados) if isinstance(dados, str) else dados)["url_arquivo"] == VIDEO


async def test_queda_ao_abrir_o_atendimento_do_quiz_recomeca_o_turno(fila, monkeypatch):  # noqa: F811
    """Lead da Inlead: a 1ª parte (o vídeo) é quem abre o atendimento. O servidor caiu nesse envio: a mensagem do lead
    volta para a fila e a IA responde de novo, em vez de a conversa ficar muda com o vídeo marcado como talvez enviado."""
    from app.banco.postgres import RepositorioPostgres

    pool, b, _por, _ver = fila
    await pool.execute("update agentesia_leads set id_sessao_helena = null where id = $1", b["lead"])
    repo = RepositorioPostgres(pool)
    lead = await repo.lead(str(b["lead"]))
    await repo.gravar_mensagem(lead=lead, autor="lead", tipo="texto", texto="Oi", texto_extraido=None, url_midia=None,
                               enviada_em=_agora(), id_externo=None)
    id_turno = await repo.abrir_turno(lead=lead, modo="producao", etapa_antes=None)
    await pool.execute("update agentesia_mensagens set id_turno = $2::uuid where id_lead = $1", b["lead"], id_turno)
    atendimento = Atendimento(repo, None, None, Helena(), digitar=False)
    tentou = []

    async def abre(_lead):
        return True

    async def cai(*_a, **_k):
        tentou.append(1)
        raise asyncio.CancelledError
    monkeypatch.setattr(atendimento, "_abre_atendimento", abre)
    monkeypatch.setattr(atendimento, "_abrir_atendimento", cai)
    agente = Agente(id="a", id_escritorio=str(b["esc"]), id_canal=str(b["canal"]), nome="Laura", produto="x", modo="producao", situacao="ativo", config={})
    with pytest.raises(asyncio.CancelledError):
        await atendimento._enviar(Escritorio(id=str(b["esc"]), nome="x"), agente, lead, id_turno,
                                  cerebro.Saida(mensagens=[dict(p) for p in PARTES]), "producao",
                                  lidos=(await repo.canal(str(b["canal"])), "token"))
    assert tentou == [1]
    await pool.execute("update agentesia_turnos set iniciado_em = now() - interval '2 minutes' where id = $1::uuid", id_turno)
    await pool.execute("update agentesia_leads set processando_ate = null where id = $1", b["lead"])
    fechado = next(i for i in await repo.fechar_turnos_interrompidos() if i["id_turno"] == id_turno)
    assert (fechado["enviadas"], fechado["devolvidas"]) == (0, 1)
