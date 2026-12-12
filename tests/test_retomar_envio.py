"""Parte de resposta reenviada depois de um reinício (retomar_envio -> enviar_mensagem com id_turno_ia).

12/12 (Coelho): o servidor reiniciou no meio da resposta; a apresentação e a pergunta saíram 2 min depois, mas o eco da
Helena gravou as duas como 'automacao' e o lead parecia sem resposta da IA (métrica e conferência erradas)."""

from __future__ import annotations

import json
import uuid

import pytest

from app.acoes import Executor
from tests.test_isolamento import URL, _conectar, _escritorio

pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


async def test_parte_reenviada_fica_como_fala_da_ia_no_turno():
    repo = await _conectar()
    pool = repo._pool
    try:
        esc, lead, _, _ = await _escritorio(pool, "Retomar envio")
        turno = str(await pool.fetchval(
            """insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, motivo, iniciado_em, concluido_em)
               values ($1::uuid, $2::uuid, 'producao', 'erro', 'turno_interrompido', now(), now()) returning id""", esc, lead))
        ids = iter(["msg-retomada-1", "msg-retomada-2"])

        class HelenaFalsa:
            def __init__(self, token, url):
                pass

            async def enviar_no_atendimento(self, *a, **k):
                return next(ids)

            def __getattr__(self, nome):
                async def qualquer(*a, **k):
                    return None
                return qualquer

        executor = Executor(pool, "https://api.helena.run", helena_por_token=HelenaFalsa)
        falhas = []

        async def falhou(acao, erro, definitiva, responsavel):
            falhas.append(erro)
        executor._falhou = falhou

        # O eco da 2ª parte chega ANTES de a ação gravar (como no caso real): fica 'automacao' até a parte ser gravada.
        await pool.execute(
            """insert into agentesia_mensagens (id_escritorio, id_lead, id_externo, autor, tipo, texto, enviada_em, situacao_envio)
               values ($1::uuid, $2::uuid, 'msg-retomada-2', 'automacao', 'texto', 'Em que ano foi o acidente?', now(), 'recebida')""",
            esc, lead)
        for texto in ("Olá! Me chamo Laura.", "Em que ano foi o acidente?"):
            await executor._executar({"id": uuid.uuid4(), "id_escritorio": uuid.UUID(esc), "id_lead": uuid.UUID(lead),
                                      "id_turno": None, "tipo": "enviar_mensagem", "tentativas": 1,
                                      "dados": json.dumps({"texto": texto, "id_turno_ia": turno})})
        assert falhas == []
        linhas = await pool.fetch(
            "select autor, id_turno::text t, id_externo, situacao_envio from agentesia_mensagens where id_lead = $1::uuid "
            "order by id_externo", lead)
        assert [(r["autor"], r["t"], r["id_externo"]) for r in linhas] == [
            ("ia", turno, "msg-retomada-1"), ("ia", turno, "msg-retomada-2")]          # sem 'automacao', sem duplicar
        assert await pool.fetchval("select ultima_resposta_ia_em is not null from agentesia_leads where id = $1::uuid", lead)

        # Mensagem comum (sem id_turno_ia: nota de correção, aviso) continua sem virar fala da IA aqui.
        ids = iter(["msg-comum"])
        await executor._executar({"id": uuid.uuid4(), "id_escritorio": uuid.UUID(esc), "id_lead": uuid.UUID(lead),
                                  "id_turno": None, "tipo": "enviar_mensagem", "tentativas": 1,
                                  "dados": json.dumps({"texto": "aviso"})})
        assert not await pool.fetchval("select exists(select 1 from agentesia_mensagens where id_externo = 'msg-comum')")
    finally:
        await repo.fechar()
