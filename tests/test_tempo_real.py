"""Superadmin › Tempo real (dono, 19/12): quem a IA atende agora, a fase de cada um e a saída depois de 3 minutos."""

import json
import os
import uuid

import pytest

from app.gestao import rotas_ao_vivo
from app.gestao import rotas_tempo_real as tr
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")


def _linha(**k):
    return {"situacao": None, "turno_ha_s": None, "fim_ha_s": None, "partes": 0, "total_partes": None, "em_espera": False,
            "falta_s": None, "estado": "ativo", **k}


@pytest.mark.parametrize("linha,esperado", [
    (_linha(em_espera=True, falta_s=12.6), ("esperando", 12)),
    (_linha(em_espera=True, falta_s=-4), ("esperando", 0)),                                       # prazo venceu: na fila
    (_linha(situacao="processando", turno_ha_s=7.2, em_espera=True, falta_s=3), ("pensando", 7)),  # o turno manda
    (_linha(situacao="processando", turno_ha_s=9, total_partes=3), ("enviando", 9)),               # pronta, digitando a 1ª
    (_linha(situacao="processando", turno_ha_s=9, partes=1), ("enviando", 9)),
    (_linha(situacao="respondido", fim_ha_s=20), ("respondeu", 160)),
    (_linha(situacao="respondido", fim_ha_s=20, em_espera=True, falta_s=5), ("esperando", 5)),     # o lead voltou a falar
    (_linha(situacao="respondido", fim_ha_s=20, estado="pausado"), ("equipe", 160)),
    (_linha(situacao="erro", fim_ha_s=50), ("erro", 130)),
])
def test_fase(linha, esperado):
    assert tr.fase(linha) == esperado


def _msg(autor, tipo, texto=None, extraido=None, url=None):
    from datetime import datetime, timezone
    m = tr.montar_mensagem({"id": 1, "autor": autor, "tipo": tipo, "texto": texto, "texto_extraido": extraido, "url_midia": url,
                            "situacao_envio": "enviada", "enviada_em": datetime.now(timezone.utc)})
    return m["tipo"], m["texto"], m["url"], m["entendido"]


def test_mensagem_mostra_o_arquivo_e_nao_o_marcador_interno():
    video = "https://s.co/video/recepcao.mp4"
    assert _msg("ia", "video", extraido=f"[mídia enviada: {video}]", url=video) == ("video", None, video, None)
    assert _msg("lead", "audio", extraido="Caí da moto em 2021", url="https://c/a.mp3") == ("audio", None, "https://c/a.mp3", "Caí da moto em 2021")
    assert _msg("lead", "audio", extraido="Então, eu não sei o que eu faço. " * 30, url="https://c/a.mp3")[3].count("não sei") == 2
    assert _msg("lead", "audio", extraido="[O lead enviou um áudio encaminhado de outra pessoa. O que se ouve: já tem advogado]")[3] == "já tem advogado"
    assert _msg("lead", "imagem", extraido="[O lead enviou uma imagem. O que dá para ver:]\nLaudo médico de 2021", url="https://c/f.jpg")[3] == "Laudo médico de 2021"
    assert _msg("lead", "imagem", texto="meu laudo", extraido="[O lead enviou uma imagem que não foi possível ver. Não peça reenvio.]\nLegenda: meu laudo",
                url="https://c/f.jpg") == ("imagem", "meu laudo", "https://c/f.jpg", None)
    assert _msg("humano", "audio", extraido="[O atendente enviou um áudio ao lead.]") == ("audio", "O atendente enviou um áudio ao lead.", None, None)
    assert _msg("lead", "contato", extraido="[O lead enviou um contato: Ana, 31999]")[1] == "O lead enviou um contato: Ana, 31999"
    assert _msg("ia", "texto", texto="Oi!", url="javascript:alert(1)") == ("texto", "Oi!", None, None)


@pg
async def test_mapa_mostra_so_quem_a_ia_atende_agora(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(tr.api)
    pool = banco._pool
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Tempo Real') returning id")
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                esc, "5531" + str(uuid.uuid4().int)[:9])
    agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, situacao) "
                                 "values ($1, $2, 'Júlia', 'catalogo', 'ativo') returning id", esc, canal)

    async def lead(nome, *, turno=None, inicio=0, fim=None, espera=None, modo="producao"):
        ct = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, $2, $3) returning id",
                                 esc, nome, "5531" + str(uuid.uuid4().int)[:9])
        l = await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, responder_apos) "
                                "values ($1, $2, $3, $4, now() + make_interval(secs => $5)) returning id", esc, ct, canal, agente, espera)
        t = None
        if turno:
            t = await pool.fetchval("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, iniciado_em, concluido_em) values "
                                    "($1, $2, $3, $4, now() - make_interval(secs => $5), now() - make_interval(secs => $6)) returning id",
                                    esc, l, modo, turno, inicio, fim)
        return str(l), t

    esperando, _ = await lead("Esperando", espera=20)
    pensando, _ = await lead("Pensando", turno="processando", inicio=5)
    enviando, t = await lead("Enviando", turno="processando", inicio=15)
    respondeu, _ = await lead("Respondeu", turno="respondido", inicio=190, fim=150)
    await lead("Saiu", turno="respondido", inicio=230, fim=181)
    await lead("Silêncio", turno="silencio", inicio=8, fim=5)
    await lead("Laboratório", turno="processando", inicio=5, modo="laboratorio")
    await lead("Turno preso", turno="processando", inicio=9 * 60)
    await lead("Espera longa", espera=3600)
    await pool.execute("insert into agentesia_acoes (id_escritorio, id_lead, id_turno, tipo, chave_unica, dados, proxima_em) "
                       "values ($1, $2, $3, 'nota', $4, $5::jsonb, now() + interval '1 day')", esc, uuid.UUID(enviando), t,
                       f"{t}:retomar", json.dumps({"partes": [{"texto": "Oi!"}, {"texto": "Como foi o acidente?"}, {"url": "https://x/a.ogg"}]}))
    await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, id_turno, autor, tipo, texto, enviada_em) "
                       "values ($1, $2, $3, 'ia', 'texto', 'Oi!', now())", esc, uuid.UUID(enviando), t)

    assert (await cliente.get("/api/admin/tempo-real")).status_code == 401
    await _entrar(cliente, email_admin, "senha-admin-123")
    d = (await cliente.get("/api/admin/tempo-real")).json()
    meus = {x["id"]: x["fase"] for x in d["leads"] if x["id_escritorio"] == str(esc)}
    assert meus == {esperando: "esperando", pensando: "pensando", enviando: "enviando", respondeu: "respondeu"}
    assert "produto_visual" in next(a for a in d["agentes"] if a["id"] == str(agente))

    # a conta vê só o mapa dela, sem falha técnica; outra conta não vê nada daqui
    cliente._transport.app.include_router(rotas_ao_vivo.api)
    com_erro, _ = await lead("Com erro", turno="erro", inicio=20, fim=10)
    outra = await pool.fetchval("insert into agentesia_escritorios (nome) values ('Outra conta') returning id")
    da_conta = (await cliente.get("/api/ao-vivo/tempo-real", headers={"x-escritorio": str(esc)})).json()
    assert da_conta["liberado"] and {x["id"] for x in da_conta["leads"]} == {esperando, pensando, enviando, respondeu}
    assert [a["id"] for a in da_conta["agentes"]] == [str(agente)]
    assert com_erro in {x["id"] for x in (await cliente.get("/api/admin/tempo-real")).json()["leads"]}
    vazia = (await cliente.get("/api/ao-vivo/tempo-real", headers={"x-escritorio": str(outra)})).json()
    assert vazia["leads"] == [] and vazia["agentes"] == []

    c = (await cliente.get(f"/api/admin/tempo-real/{enviando}")).json()
    assert (c["vivo"]["partes"], c["vivo"]["total_partes"]) == (1, 3)
    assert [(p["tipo"], p["texto"] or p["url"]) for p in c["a_enviar"]] == [("texto", "Como foi o acidente?"), ("audio", "https://x/a.ogg")]
    assert [m["texto"] for m in c["mensagens"]] == ["Oi!"]
    assert (await cliente.get("/api/admin/tempo-real/nao-e-id")).status_code == 404
