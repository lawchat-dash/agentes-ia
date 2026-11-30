"""Áudios dinâmicos do roteiro (migração 021, app/gestao/midias_do_roteiro.py): o prompt guarda [[audio:Nome]] e o
motor troca, a cada resposta, pela mídia de hoje do escritório (gravação própria > áudio atual da voz pronta > nada).

(a) a troca no texto; (b) o mapa no Postgres (só com AGENTESIA_TESTE_PG_URL: node db/testes/servidor_local.mjs <porta>);
(c) o turno pelo pipeline com o repositório de memória; follow-up e Testar IA.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import asyncpg
import pytest

from app.cerebro import catalogo

URL_PG = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL_PG, reason="sem AGENTESIA_TESTE_PG_URL")

ESC = "0f8fad5b-d9cb-469f-a165-70867728950e"
COMO = f"https://ia.exemplo.com/midia/{ESC}/audio/1700-como-funciona.ogg"
HONOR = f"https://ia.exemplo.com/midia/{ESC}/audio/1701-honorarios.ogg"
VIDEO = "https://abcd.supabase.co/storage/v1/object/public/midia/vozes-prontas/v1/inicio.mp4"


# ---------------------------------------------------------------------------- (a) a troca no texto
def test_troca_marcador_pela_url_com_escape_prefixo_acento_e_caixa():
    mapa = {"como funciona": COMO, "honorarios": {"url": HONOR}, "video inicial": VIDEO}
    texto = ("Comece com [[video:Video Inicial]].\n"
             "Explique: \\[\\[audio:Como funciona\\]\\] e pergunte.\n"
             "Se perguntar o valor: [[ ÁUDIO : HONORÁRIOS ]]\n"
             "Ou [[midia:honorarios]] e [[imagem:Como  Funciona]] e [[vídeo:como-funciona]] e [[media:Honorários ]]")
    trocado = catalogo.com_midias_do_roteiro(texto, mapa)
    assert "[[" not in trocado and "\\[" not in trocado
    assert trocado.splitlines()[0] == f"Comece com {VIDEO}."
    assert trocado.splitlines()[1] == f"Explique: {COMO} e pergunte."
    assert trocado.splitlines()[2] == f"Se perguntar o valor: {HONOR}"
    assert trocado.splitlines()[3] == f"Ou {HONOR} e {COMO} e {COMO} e {HONOR}"


def test_nome_que_nao_casa_fica_e_sai_depois_e_url_fixa_ao_lado_continua():
    fixa = "https://x.co/m/fixa.ogg"
    texto = f"[[audio:Como funciona]] {fixa}\n[[audio:Objeção caro]] Pergunte."
    trocado = catalogo.com_midias_do_roteiro(texto, {"como funciona": COMO})
    assert trocado == f"{COMO} {fixa}\n[[audio:Objeção caro]] Pergunte."
    assert catalogo.sem_marcadores_de_midia(trocado) == f"{COMO} {fixa}\n Pergunte."
    assert catalogo.com_midias_do_roteiro(texto, {}) == texto                  # sem mapa: nada muda
    assert catalogo.com_midias_do_roteiro(None, {"x": COMO}) == ""


def test_normalizar_marcador_igual_ao_do_painel():
    assert catalogo.normalizar_marcador(" Honorários ") == "honorarios"
    assert catalogo.normalizar_marcador("Objeção: é caro!") == "objecao e caro"
    assert catalogo.normalizar_marcador("Vídeo_Inicial") == "video inicial"


def test_papeis_com_midias_troca_entrada_e_boas_vindas_e_tira_o_que_sobra():
    papeis = {"sdr": {"boas_vindas": "Oi! [[audio:Como funciona]]", "destinos": ["closer"]},
              "closer": {"mensagem_troca": "Vou te explicar [[audio:Sem gravação]]"}, "contratos": {}}
    saida = catalogo.papeis_com_midias(papeis, {"como funciona": COMO})
    assert saida["sdr"]["boas_vindas"] == f"Oi! {COMO}" and saida["sdr"]["destinos"] == ["closer"]
    assert saida["closer"]["mensagem_troca"] == "Vou te explicar"
    assert papeis["sdr"]["boas_vindas"] == "Oi! [[audio:Como funciona]]"       # o original não muda


def test_sistema_do_turno_com_a_url_permitida():
    sistema = catalogo.montar_sistema(
        prompt=catalogo.com_midias_do_roteiro("Explique.\n[[audio:Como funciona]]\n[[audio:Falta]] Pergunte.",
                                              {"como funciona": COMO}),
        nome_agente="Júlia", escritorio="Escritório", conhecimento_texto="", regras=None, destinos=[], acoes=[],
        fatos_sistema=None, papel="closer")
    assert COMO in sistema and "[[audio" not in sistema and "Áudios e mídias do roteiro" in sistema
    permitidas = catalogo.midias_permitidas(sistema)
    assert catalogo.midias_fora_do_roteiro([{"tipo": "midia", "url": COMO}], permitidas) == []


# ---------------------------------------------------------------------------- (c) turno pelo pipeline (memória)
def _fala(*textos):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": "", "ferramenta": ""}


async def test_turno_troca_o_marcador_e_envia_a_midia_de_hoje():
    from tests.test_catalogo import PROMPT_SDR
    from tests.test_catalogo import montar as montar_catalogo
    from tests.test_pipeline import webhook

    atendimento, repo, helena, modelo = montar_catalogo(_fala("Olá! Sou a Júlia 😊 Escuta:", COMO))
    agente = repo.agentes["canal-1"]
    agente.config["catalogo"]["id_produto_biblioteca"] = "prod-1"
    agente.etapas[0].instrucao = PROMPT_SDR + "\nPara explicar, envie o áudio: [[audio:Como funciona]]\n" \
                                              "Se achar caro: [[audio:Objeção caro]]"
    repo.midias_roteiro = {("esc-1", "prod-1"): {"como funciona": COMO}}
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    pedidos = [p for p in modelo.pedidos if p["papel"] == "etapa"]
    assert COMO in pedidos[0]["sistema"] and "[[audio" not in pedidos[0]["sistema"]   # a sem mídia saiu
    assert len(pedidos) == 1                                                     # a URL trocada é permitida: sem CORRIJA
    assert helena.enviadas == ["Olá! Sou a Júlia 😊 Escuta:", COMO]
    assert not any(e["tipo"] == "midia_desconhecida" for e in repo.eventos)


async def test_turno_sem_mapa_tira_o_marcador_e_a_midia_vira_fora_do_roteiro():
    from tests.test_catalogo import PROMPT_SDR
    from tests.test_catalogo import montar as montar_catalogo
    from tests.test_pipeline import webhook

    atendimento, repo, helena, modelo = montar_catalogo(_fala("Escuta:", COMO))
    repo.agentes["canal-1"].config["catalogo"]["id_produto_biblioteca"] = "prod-1"
    repo.agentes["canal-1"].etapas[0].instrucao = PROMPT_SDR + "\nEnvie o áudio: [[audio:Como funciona]]"
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    pedidos = [p for p in modelo.pedidos if p["papel"] == "etapa"]
    assert "[[audio" not in pedidos[0]["sistema"] and COMO not in pedidos[0]["sistema"]
    assert COMO not in helena.enviadas                                            # o link não estava no roteiro


async def test_erro_ao_ler_as_midias_nao_derruba_o_turno():
    from tests.test_catalogo import montar as montar_catalogo
    from tests.test_pipeline import webhook

    atendimento, repo, helena, _modelo = montar_catalogo(_fala("Olá! Sou a Júlia 😊 Tudo bem?"))
    repo.agentes["canal-1"].config["catalogo"]["id_produto_biblioteca"] = "prod-1"

    async def quebrado(id_escritorio, id_produto):
        raise RuntimeError("banco fora")

    repo.midias_do_roteiro = quebrado
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    assert helena.enviadas == ["Olá! Sou a Júlia 😊 Tudo bem?"]


async def test_laboratorio_troca_o_marcador_pela_midia_de_hoje():
    """O Laboratório conversa em memória com o escritório 'lab-escritorio': o mapa de hoje chega pela rota e vale
    como no motor de verdade (antes os marcadores sempre saíam e a IA nunca mandava os áudios no teste)."""
    from app.config import Configuracao
    from app.gestao.laboratorio import Laboratorios
    from app.modelo import ModeloFalso
    from tests.test_catalogo import PROMPT_SDR, SEM_INTENCAO

    cfg = Configuracao(banco_url=None, helena_url="http://helena.invalid", modelo_padrao="falso", modelo_falso=True,
                       espera_minima_s=0, espera_maxima_s=0, espera_padrao_s=0, segundos_por_letra=0, max_reprocessos=2)
    modelo = ModeloFalso({"extrator": {"fatos": [], "sinais": [], "intencoes": SEM_INTENCAO},
                          "etapa": _fala("Escuta:", COMO)})
    laboratorios = Laboratorios(modelo, cfg)
    agente = {"id": "ag-lab", "nome": "Júlia", "produto": "catalogo",
              "config": {"catalogo": {"id_produto_biblioteca": "prod-1",
                                      "papeis": {"sdr": {"nome": "SDR", "destinos": ["desqualificado"]}, "desqualificado": {}}}},
              "etapas": [{"id": "e-sdr", "codigo": "sdr", "principal": True,
                          "instrucao": PROMPT_SDR + "\nPara explicar, envie o áudio: [[audio:Como funciona]]"},
                         {"id": "e-desq", "codigo": "desqualificado", "principal": False, "instrucao": "Encerre."}]}
    escritorio = {"nome": "Escritório Teste", "config": {}}

    r = await laboratorios.mensagem(escritorio=escritorio, agente=agente, id_conversa=None, texto="oi",
                                    midias={"como funciona": COMO})
    sistema = [p for p in modelo.pedidos if p["papel"] == "etapa"][0]["sistema"]
    assert COMO in sistema and "[[audio" not in sistema
    assert COMO in str(r["turno"]["mensagens"])                                   # a mídia sai na resposta

    # Sem o mapa (ou com o mapa de hoje vazio) o marcador sai e o link vira mídia fora do roteiro.
    modelo.pedidos.clear()
    r2 = await laboratorios.mensagem(escritorio=escritorio, agente=agente, id_conversa=None, texto="oi")
    sistema = [p for p in modelo.pedidos if p["papel"] == "etapa"][0]["sistema"]
    assert COMO not in sistema and "[[audio" not in sistema
    assert COMO not in str((r2["turno"] or {}).get("mensagens"))


def test_follow_up_tira_os_marcadores_e_nunca_poe_link():
    """O follow-up nunca manda link, áudio nem vídeo (e descarta a resposta com link): o marcador só sai."""
    from app.followup import agente as agente_fu

    lead = {"instrucao_etapa": "Explique [[audio:Como funciona]].\nSe caro: [[audio:Objeção caro]] e pergunte.",
            "produto": "catalogo", "etapa": "sdr", "config_agente": {"catalogo": {"regras": "Use [[audio:Como funciona]]"}},
            "nome_agente": "Júlia", "escritorio": "Escritório", "midias_roteiro": {"como funciona": COMO}}
    assert agente_fu.voz_da_etapa(lead) == "Explique .\nSe caro:  e pergunte."
    assert agente_fu._regras_do_escritorio(lead) == "Use"


def test_testar_ia_nao_lista_marcador_coberto_pelo_mapa():
    from app.gestao import teste_ia
    from tests.test_teste_ia import AGENTE

    assert teste_ia.marcadores_sem_gravacao(AGENTE) == ["[[audio:Como funciona]] (etapa sdr)"]
    assert teste_ia.marcadores_sem_gravacao(AGENTE, {"como funciona": COMO}) == []
    assert COMO in teste_ia.links_de_midia(AGENTE, {"como funciona": COMO})


# ---------------------------------------------------------------------------- (b) o mapa no Postgres
async def _cenario(pool, nome_produto: str = "Auxílio Dinâmico", chave_geral_honorarios: str | None = None):
    """Escritório, produto com 3 partes ativas (Como funciona, Honorários, Objeção caro) e 1 inativa, voz pronta ativa."""
    esc = str(await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id",
                                  "Esc " + uuid.uuid4().hex[:6]))
    produto = await _produto(pool, nome_produto)
    partes = {}
    for ordem, (titulo, marcador, chave) in enumerate([("Como funciona", "Como funciona", None),
                                                        ("Honorários", "Honorários", chave_geral_honorarios),
                                                        ("Objeção caro", "objecao_caro", None),
                                                        ("Antiga", "Antiga", None)]):
        partes[marcador] = await _parte(pool, produto, titulo, marcador, chave, ordem, ativo=marcador != "Antiga")
    voz = str(await pool.fetchval("insert into agentesia_vozes_prontas (nome) values ('Júlia') returning id"))
    return esc, produto, partes, voz


async def _produto(pool, nome: str) -> str:
    return str(await pool.fetchval(
        """insert into agentesia_biblioteca_produtos (slug, nome, status, modo_midia)
           values ($1, $2, 'publicado', 'audio') returning id""", f"teste-{uuid.uuid4().hex[:8]}", nome))


async def _parte(pool, produto, titulo, marcador, chave_geral=None, ordem=0, ativo=True) -> str:
    return str(await pool.fetchval(
        """insert into agentesia_roteiro_partes (id_produto_biblioteca, titulo, marcador, chave_geral, ordem, ativo)
           values ($1::uuid, $2, $3, $4, $5, $6) returning id""", produto, titulo, marcador, chave_geral, ordem, ativo))


async def _midia(pool, esc, url) -> str:
    return str(await pool.fetchval(
        """insert into agentesia_biblioteca_midia (id_escritorio, nome, tipo, url, mime_type)
           values ($1::uuid, 'gravação', 'audio', $2, 'audio/ogg') returning id""", esc, url))


async def _gravar(pool, esc, chave, id_parte, url, origem="propria", id_voz=None) -> None:
    await pool.execute(
        """insert into agentesia_roteiro_gravacoes (id_escritorio, chave, id_parte, id_midia, origem, id_voz)
           values ($1::uuid, $2, $3::uuid, $4::uuid, $5, $6::uuid)
           on conflict (id_escritorio, chave) do update set id_midia = excluded.id_midia, origem = excluded.origem,
                                                           id_voz = excluded.id_voz""",
        esc, chave, id_parte, await _midia(pool, esc, url), origem, id_voz)


async def _audio_da_voz(pool, voz, id_parte, url) -> None:
    await pool.execute(
        """insert into agentesia_voz_pronta_audios (id_voz, id_parte, tipo, url) values ($1::uuid, $2::uuid, 'audio', $3)
           on conflict (id_voz, id_parte) do update set url = excluded.url""", voz, id_parte, url)


async def _escolher(pool, esc, produto, modo, voz=None, em_texto=()) -> None:
    await pool.execute(
        """insert into agentesia_voz_do_produto (id_escritorio, id_produto_biblioteca, modo, id_voz, partes_em_texto)
           values ($1::uuid, $2::uuid, $3, $4::uuid, $5::uuid[])
           on conflict (id_escritorio, id_produto_biblioteca) do update
              set modo = excluded.modo, id_voz = excluded.id_voz, partes_em_texto = excluded.partes_em_texto""",
        esc, produto, modo, voz, list(em_texto))


@pytest.fixture
async def pool():
    from app.banco.postgres import RepositorioPostgres

    repo = await RepositorioPostgres.conectar(URL_PG, max_conexoes=1)
    try:
        yield repo._pool
    finally:
        await repo.fechar()


@precisa_pg
async def test_propria_vale_mais_que_pronta_e_pronta_usa_a_url_atual_da_voz(pool):
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, produto, partes, voz = await _cenario(pool)
    base = f"https://ia.exemplo.com/midia/{esc}/audio"
    await _audio_da_voz(pool, voz, partes["Como funciona"], "https://lawchat.co/vozes-prontas/julia/como-v1.ogg")
    await _audio_da_voz(pool, voz, partes["Honorários"], "https://lawchat.co/vozes-prontas/julia/honor-v1.ogg")
    # Como funciona: gravação 'pronta' (a voz copiada para a biblioteca); Honorários: pronta e depois gravação própria.
    await _gravar(pool, esc, f"parte:{partes['Como funciona']}", partes["Como funciona"],
                  "https://lawchat.co/vozes-prontas/julia/como-v1.ogg", "pronta", voz)
    await _gravar(pool, esc, f"parte:{partes['Honorários']}", partes["Honorários"], f"{base}/minha-voz.ogg")
    await _gravar(pool, esc, f"parte:{partes['Antiga']}", partes["Antiga"], f"{base}/antiga.ogg")     # parte inativa

    mapa = await mapa_de_midias(pool, esc, produto)
    assert set(mapa) == {"como funciona", "honorarios"}
    assert mapa["honorarios"] == {"url": f"{base}/minha-voz.ogg", "tipo": "audio", "origem": "propria",
                                  "id_parte": partes["Honorários"], "url_biblioteca": f"{base}/minha-voz.ogg"}
    assert mapa["como funciona"]["url"].endswith("como-v1.ogg") and mapa["como funciona"]["origem"] == "pronta"

    # A LawChat corrige o áudio da voz: o mapa muda sozinho (sem regravar nada no escritório).
    await pool.execute("update agentesia_voz_pronta_audios set url = $3 where id_voz = $1::uuid and id_parte = $2::uuid",
                       voz, partes["Como funciona"], "https://lawchat.co/vozes-prontas/julia/como-v2.ogg")
    assert (await mapa_de_midias(pool, esc, produto))["como funciona"]["url"].endswith("como-v2.ogg")

    # Voz desativada: a gravação 'pronta' cai no arquivo da biblioteca.
    await pool.execute("update agentesia_vozes_prontas set ativo = false where id = $1::uuid", voz)
    assert (await mapa_de_midias(pool, esc, produto))["como funciona"]["url"].endswith("como-v1.ogg")


@precisa_pg
async def test_voz_escolhida_cobre_parte_nova_e_parte_em_texto_nao_entra(pool):
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, produto, partes, voz = await _cenario(pool)
    await _audio_da_voz(pool, voz, partes["Como funciona"], "https://lawchat.co/vp/como.ogg")
    await _audio_da_voz(pool, voz, partes["Honorários"], "https://lawchat.co/vp/honor.ogg")
    await _gravar(pool, esc, f"parte:{partes['Honorários']}", partes["Honorários"], "https://lawchat.co/vp/honor.ogg",
                  "pronta", voz)
    assert set(await mapa_de_midias(pool, esc, produto)) == {"honorarios"}        # sem escolha: só a gravação

    await _escolher(pool, esc, produto, "pronta", voz)
    mapa = await mapa_de_midias(pool, esc, produto)
    assert mapa["como funciona"] == {"url": "https://lawchat.co/vp/como.ogg", "tipo": "audio", "origem": "voz",
                                     "id_parte": partes["Como funciona"], "url_biblioteca": None}
    assert "objecao caro" not in mapa                                             # a voz não tem esse áudio
    # A LawChat sobe o áudio que faltava: entra sozinho.
    await _audio_da_voz(pool, voz, partes["objecao_caro"], "https://lawchat.co/vp/caro.ogg")
    assert (await mapa_de_midias(pool, esc, produto))["objecao caro"]["origem"] == "voz"

    # Honorários com valor diferente: o escritório deixou em texto. Nem a gravação 'pronta' nem a voz valem.
    await _escolher(pool, esc, produto, "pronta", voz, [partes["Honorários"]])
    assert set(await mapa_de_midias(pool, esc, produto)) == {"como funciona", "objecao caro"}
    # A gravação própria não entra nos áudios prontos (não se mistura a voz da IA com a do escritório, 29/11).
    await _gravar(pool, esc, f"parte:{partes['Honorários']}", partes["Honorários"], "https://x.co/minha.ogg")
    assert "honorarios" not in await mapa_de_midias(pool, esc, produto)

    # Modo gravar: a voz não cobre mais nada; só as gravações.
    await _escolher(pool, esc, produto, "gravar")
    assert set(await mapa_de_midias(pool, esc, produto)) == {"honorarios"}
    # Voz inativa escolhida não vale (e a gravação própria também não: tudo em texto até escolher de novo).
    await _escolher(pool, esc, produto, "pronta", voz)
    await pool.execute("update agentesia_vozes_prontas set ativo = false where id = $1::uuid", voz)
    assert set(await mapa_de_midias(pool, esc, produto)) == set()


@precisa_pg
async def test_sem_mistura_de_voz_gravar_so_a_propria_e_pronta_so_a_voz(pool):
    """Decisão do dono (29/11): ou 100% os áudios da IA ou 100% a voz do escritório. No modo 'gravar' a gravação que veio
    da voz pronta não vai (a parte segue em texto até gravar); nos áudios prontos a gravação própria não vai."""
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, produto, partes, voz = await _cenario(pool)
    await _audio_da_voz(pool, voz, partes["Como funciona"], "https://lawchat.co/vp/como.ogg")
    await _audio_da_voz(pool, voz, partes["Honorários"], "https://lawchat.co/vp/honor.ogg")
    await _gravar(pool, esc, f"parte:{partes['Como funciona']}", partes["Como funciona"], "https://lawchat.co/vp/como.ogg",
                  "pronta", voz)
    await _gravar(pool, esc, f"parte:{partes['Honorários']}", partes["Honorários"], "https://x.co/minha-honor.ogg")

    await _escolher(pool, esc, produto, "gravar")
    mapa = await mapa_de_midias(pool, esc, produto)
    assert set(mapa) == {"honorarios"} and mapa["honorarios"]["origem"] == "propria"

    await _escolher(pool, esc, produto, "pronta", voz)
    mapa = await mapa_de_midias(pool, esc, produto)
    assert {n: m["url"] for n, m in mapa.items()} == {"como funciona": "https://lawchat.co/vp/como.ogg",
                                                      "honorarios": "https://lawchat.co/vp/honor.ogg"}
    assert {m["origem"] for m in mapa.values()} == {"voz"}


@precisa_pg
async def test_pos_assinatura_nao_mistura_voz(pool):
    """A ZapSign guarda um link só. Link que veio do próprio roteiro segue a mídia de hoje da parte "contrato_assinado"
    (mesmo nenhuma); link escolhido pelo escritório na ZapSign fica."""
    from app.acoes import Executor

    esc, produto, partes, voz = await _cenario(pool)
    assinado = await _parte(pool, produto, "Parabéns", None, "contrato_assinado")
    await _audio_da_voz(pool, voz, assinado, "https://lawchat.co/vp/parabens.ogg")
    executor = Executor.__new__(Executor)
    executor._pool = pool
    lead = {"config_agente": {"catalogo": {"id_produto_biblioteca": produto}}}

    # Áudios prontos, mas a ZapSign ficou com a gravação própria (o escritório testou gravar): vai a voz.
    await _escolher(pool, esc, produto, "pronta", voz)
    await _gravar(pool, esc, "geral:contrato_assinado", assinado, "https://x.co/meu-parabens.ogg")
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "https://x.co/meu-parabens.ogg")         == "https://lawchat.co/vp/parabens.ogg"
    # Minha voz, sem gravar o parabéns, e a ZapSign com o link da voz pronta: nada da IA vai.
    await pool.execute("delete from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid", esc)
    await _escolher(pool, esc, produto, "gravar")
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "https://lawchat.co/vp/parabens.ogg") is None
    # Mídia escolhida pelo escritório na ZapSign (fora do roteiro): fica.
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "https://outro.co/video.mp4") == "https://outro.co/video.mp4"


@precisa_pg
async def test_parte_geral_vale_para_dois_produtos(pool):
    from app.gestao.midias_do_roteiro import mapa_de_midias, midia_da_parte_geral

    esc, produto, partes, voz = await _cenario(pool, chave_geral_honorarios="honorarios_padrao")
    outro = await _produto(pool, "BPC Dinâmico")
    honor_outro = await _parte(pool, outro, "Honorários", "honorarios", "honorarios_padrao")
    assinado = await _parte(pool, outro, "Parabéns", None, "contrato_assinado")
    await _gravar(pool, esc, "geral:honorarios_padrao", partes["Honorários"], "https://x.co/honor-geral.ogg")
    assert (await mapa_de_midias(pool, esc, produto))["honorarios"]["url"] == "https://x.co/honor-geral.ogg"
    no_outro = (await mapa_de_midias(pool, esc, outro))["honorarios"]
    assert no_outro["url"] == "https://x.co/honor-geral.ogg" and no_outro["id_parte"] == honor_outro

    # A voz escolhida no outro produto, com o áudio subido só na parte do primeiro: a parte geral aproveita.
    await pool.execute("delete from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid", esc)
    await _audio_da_voz(pool, voz, partes["Honorários"], "https://lawchat.co/vp/honor.ogg")
    await _escolher(pool, esc, outro, "pronta", voz)
    assert (await mapa_de_midias(pool, esc, outro))["honorarios"]["url"] == "https://lawchat.co/vp/honor.ogg"
    # ...mas não de uma parte que a LawChat desativou (o áudio dela pode estar velho).
    await pool.execute("update agentesia_roteiro_partes set ativo = false where id = $1::uuid", partes["Honorários"])
    assert "honorarios" not in await mapa_de_midias(pool, esc, outro)
    await pool.execute("update agentesia_roteiro_partes set ativo = true where id = $1::uuid", partes["Honorários"])

    # Parte sem marcador (contrato_assinado): fora do mapa, mas a ZapSign acha pela chave geral.
    assert await midia_da_parte_geral(pool, esc, outro, "contrato_assinado") is None
    await _gravar(pool, esc, "geral:contrato_assinado", assinado, "https://x.co/parabens.ogg")
    assert await midia_da_parte_geral(pool, esc, outro, "contrato_assinado") is None   # áudios prontos: a própria não vai
    await _escolher(pool, esc, outro, "gravar")
    assert (await midia_da_parte_geral(pool, esc, outro, "contrato_assinado"))["url"] == "https://x.co/parabens.ogg"
    assert all(m["id_parte"] != assinado for m in (await mapa_de_midias(pool, esc, outro)).values())


@precisa_pg
async def test_produto_com_audios_prontos_usa_a_voz_na_parte_geral_gravada_para_outro_produto(pool):
    """Teste do dono (29/11): o escritório gravou o vídeo de recepção (parte geral) no Auxílio e ativou a maternidade com
    "áudios prontos". A maternidade abria com o vídeo dele; agora vale o áudio de recepção da voz escolhida. No
    produto que grava com a própria voz, a gravação geral continua valendo. Nos áudios prontos nem a gravação própria
    DESTE produto entra (não se mistura voz, decisão do dono de 29/11)."""
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, produto, partes, voz = await _cenario(pool, chave_geral_honorarios="video_recepcao")
    outro = await _produto(pool, "Auxílio")
    recepcao_outro = await _parte(pool, outro, "Vídeo de recepção", "Video Inicial", "video_recepcao")
    await _gravar(pool, esc, "geral:video_recepcao", recepcao_outro, "https://x.co/meu-video.mp4")
    await _gravar(pool, esc, f"parte:{partes['Como funciona']}", partes["Como funciona"], "https://x.co/minha-explicacao.ogg")
    await _audio_da_voz(pool, voz, partes["Honorários"], "https://lawchat.co/vp/recepcao.ogg")
    await _audio_da_voz(pool, voz, partes["Como funciona"], "https://lawchat.co/vp/como.ogg")

    await _escolher(pool, esc, produto, "pronta", voz)
    mapa = await mapa_de_midias(pool, esc, produto)
    assert mapa["honorarios"]["url"] == "https://lawchat.co/vp/recepcao.ogg" and mapa["honorarios"]["origem"] == "voz"
    assert mapa["como funciona"]["url"] == "https://lawchat.co/vp/como.ogg"          # a própria não entra
    assert (await mapa_de_midias(pool, esc, outro))["video inicial"]["url"] == "https://x.co/meu-video.mp4"
    await _escolher(pool, esc, produto, "gravar")
    assert (await mapa_de_midias(pool, esc, produto))["honorarios"]["url"] == "https://x.co/meu-video.mp4"


@precisa_pg
async def test_parte_geral_pronta_segue_a_voz_escolhida_de_cada_produto(pool):
    """Voz A no produto X e voz B no produto Y: a gravação geral (uma só) ficou com a voz B do último "usar". O X manda
    a parte geral na voz A (a conversa não mistura duas vozes), o Y na B; o pós-assinatura segue a mesma regra."""
    from app.acoes import Executor
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, x, partes, voz_a = await _cenario(pool, chave_geral_honorarios="honorarios_padrao")
    voz_b = str(await pool.fetchval("insert into agentesia_vozes_prontas (nome) values ('Bia') returning id"))
    y = await _produto(pool, "BPC Dinâmico")
    honor_y = await _parte(pool, y, "Honorários", "honorarios", "honorarios_padrao")
    assinado_x = await _parte(pool, x, "Parabéns", None, "contrato_assinado")
    assinado_y = await _parte(pool, y, "Parabéns", None, "contrato_assinado")
    await _audio_da_voz(pool, voz_a, partes["Honorários"], "https://lawchat.co/vp/a/honor.ogg")
    await _audio_da_voz(pool, voz_b, honor_y, "https://lawchat.co/vp/b/honor.ogg")
    await _audio_da_voz(pool, voz_a, assinado_x, "https://lawchat.co/vp/a/parabens.ogg")
    await _audio_da_voz(pool, voz_b, assinado_y, "https://lawchat.co/vp/b/parabens.ogg")
    await _escolher(pool, esc, x, "pronta", voz_a)
    await _escolher(pool, esc, y, "pronta", voz_b)
    await _gravar(pool, esc, "geral:honorarios_padrao", honor_y, "https://lawchat.co/vp/b/honor.ogg", "pronta", voz_b)
    await _gravar(pool, esc, "geral:contrato_assinado", assinado_y, "https://lawchat.co/vp/b/parabens.ogg",
                  "pronta", voz_b)

    no_x = (await mapa_de_midias(pool, esc, x))["honorarios"]
    assert no_x["url"] == "https://lawchat.co/vp/a/honor.ogg" and no_x["origem"] == "voz"
    no_y = (await mapa_de_midias(pool, esc, y))["honorarios"]
    assert no_y["url"] == "https://lawchat.co/vp/b/honor.ogg" and no_y["origem"] == "voz"

    # A ZapSign guardou o link da voz B (o último "usar"): no X vai o parabéns da voz A, no Y o da B.
    executor = Executor.__new__(Executor)
    executor._pool = pool
    lead_x = {"config_agente": {"catalogo": {"id_produto_biblioteca": x}}}
    lead_y = {"config_agente": {"catalogo": {"id_produto_biblioteca": y}}}
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead_x, "https://lawchat.co/vp/b/parabens.ogg") \
        == "https://lawchat.co/vp/a/parabens.ogg"
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead_y, "https://lawchat.co/vp/b/parabens.ogg") \
        == "https://lawchat.co/vp/b/parabens.ogg"


@precisa_pg
async def test_parte_geral_pronta_sem_audio_da_voz_nova_vai_em_texto(pool):
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, produto, partes, voz_a = await _cenario(pool, chave_geral_honorarios="honorarios_padrao")
    voz_b = str(await pool.fetchval("insert into agentesia_vozes_prontas (nome) values ('Bia') returning id"))
    await _audio_da_voz(pool, voz_a, partes["Honorários"], "https://lawchat.co/vp/a/honor.ogg")
    await _audio_da_voz(pool, voz_b, partes["Como funciona"], "https://lawchat.co/vp/b/como.ogg")
    await _gravar(pool, esc, "geral:honorarios_padrao", partes["Honorários"], "https://lawchat.co/vp/a/honor.ogg",
                  "pronta", voz_a)
    # Trocou para a voz B, que não tem áudio para a parte geral: vai em texto (nunca a voz A junto com a B).
    await _escolher(pool, esc, produto, "pronta", voz_b)
    mapa = await mapa_de_midias(pool, esc, produto)
    assert "honorarios" not in mapa
    assert mapa["como funciona"]["url"] == "https://lawchat.co/vp/b/como.ogg"

    # Parte geral em texto neste produto: nem a gravação nem a voz escolhida valem.
    await _audio_da_voz(pool, voz_b, partes["Honorários"], "https://lawchat.co/vp/b/honor.ogg")
    assert (await mapa_de_midias(pool, esc, produto))["honorarios"]["url"] == "https://lawchat.co/vp/b/honor.ogg"
    await _escolher(pool, esc, produto, "pronta", voz_b, [partes["Honorários"]])
    assert "honorarios" not in await mapa_de_midias(pool, esc, produto)


@precisa_pg
async def test_sem_a_tabela_021_o_mapa_segue_com_as_gravacoes(pool):
    from app.gestao.midias_do_roteiro import mapa_de_midias

    esc, produto, partes, voz = await _cenario(pool)
    await _audio_da_voz(pool, voz, partes["Como funciona"], "https://lawchat.co/vp/como-atual.ogg")
    await _gravar(pool, esc, f"parte:{partes['Como funciona']}", partes["Como funciona"], "https://lawchat.co/vp/como.ogg",
                  "pronta", voz)
    await _gravar(pool, esc, f"parte:{partes['Honorários']}", partes["Honorários"], "https://x.co/minha.ogg")
    await _audio_da_voz(pool, voz, partes["objecao_caro"], "https://lawchat.co/vp/caro.ogg")
    await _escolher(pool, esc, produto, "pronta", voz)
    # Áudios prontos: só a voz (a gravação própria de Honorários não entra).
    assert set(await mapa_de_midias(pool, esc, produto)) == {"como funciona", "objecao caro"}
    migracao = Path(__file__).resolve().parents[1] / "db" / "migracoes" / "021_agentesia_voz_do_produto.sql"
    await pool.execute("drop table agentesia_voz_do_produto")
    try:
        mapa = await mapa_de_midias(pool, esc, produto)
        assert set(mapa) == {"como funciona", "honorarios"}                       # sem escolha: a voz não cobre a nova
        assert mapa["como funciona"]["url"] == "https://lawchat.co/vp/como-atual.ogg"   # pronta segue na URL atual
    finally:
        await pool.execute(migracao.read_text(encoding="utf-8"))


@precisa_pg
async def test_repositorio_postgres_devolve_o_mapa_de_urls(pool):
    from app.banco.postgres import RepositorioPostgres

    esc, produto, partes, _voz = await _cenario(pool)
    await _gravar(pool, esc, f"parte:{partes['Como funciona']}", partes["Como funciona"], COMO)
    repo = RepositorioPostgres(pool)
    assert await repo.midias_do_roteiro(esc, produto) == {"como funciona": COMO}
    assert await repo.midias_do_roteiro(esc, "nao-e-uuid") == {}
    assert await repo.midias_do_roteiro(esc, None) == {}


async def test_cache_curto_guarda_por_escritorio_e_produto(monkeypatch):
    from app.gestao import cache_curto, midias_do_roteiro

    monkeypatch.setattr(cache_curto, "LIGADO", True)
    chamadas = []

    async def mapa(pool, esc, prod):
        chamadas.append((esc, prod))
        return {"como funciona": {"url": COMO}}

    monkeypatch.setattr(midias_do_roteiro, "mapa_de_midias", mapa)
    try:
        assert await midias_do_roteiro.midias_do_roteiro(None, "e1", "p1") == {"como funciona": COMO}
        assert await midias_do_roteiro.midias_do_roteiro(None, "e1", "p1") == {"como funciona": COMO}
        await midias_do_roteiro.midias_do_roteiro(None, "e1", "p2")
        assert chamadas == [("e1", "p1"), ("e1", "p2")]
    finally:
        cache_curto.limpar_todos()


@precisa_pg
async def test_pos_assinatura_usa_a_parte_contrato_assinado_quando_a_zapsign_nao_tem_midia(pool):
    from app.acoes import Executor

    esc, produto, _partes, _voz = await _cenario(pool)
    assinado = await _parte(pool, produto, "Parabéns", None, "contrato_assinado")
    executor = Executor.__new__(Executor)
    executor._pool = pool
    lead = {"config_agente": json.dumps({"catalogo": {"id_produto_biblioteca": produto}})}
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead) is None
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "https://x.co/escolhida.mp4") \
        == "https://x.co/escolhida.mp4"
    await _gravar(pool, esc, "geral:contrato_assinado", assinado, "https://x.co/parabens.ogg")
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead) == "https://x.co/parabens.ogg"
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "") == "https://x.co/parabens.ogg"
    assert await executor._midia_pos_assinatura_do_roteiro(esc, {"config_agente": {}}) is None
    # Outra mídia escolhida na ZapSign vale mais que a do roteiro.
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "https://x.co/escolhida.mp4") \
        == "https://x.co/escolhida.mp4"

    # Voz pronta: a ZapSign guardou o link do áudio no dia em que o escritório usou a voz; a LawChat corrige o áudio e
    # vai o novo (o link da ZapSign era o do próprio roteiro).
    voz = str(await pool.fetchval("insert into agentesia_vozes_prontas (nome) values ('Júlia') returning id"))
    await _audio_da_voz(pool, voz, assinado, "https://lawchat.co/vp/parabens-v1.ogg")
    await _gravar(pool, esc, "geral:contrato_assinado", assinado, "https://lawchat.co/vp/parabens-v1.ogg", "pronta", voz)
    await _audio_da_voz(pool, voz, assinado, "https://lawchat.co/vp/parabens-v2.ogg")
    assert await executor._midia_pos_assinatura_do_roteiro(esc, lead, "https://lawchat.co/vp/parabens-v1.ogg") \
        == "https://lawchat.co/vp/parabens-v2.ogg"


def test_texto_pos_assinatura_tira_o_marcador_da_frase_de_entrada():
    from app.acoes import Executor

    executor = Executor.__new__(Executor)
    lead = {"nome": "Maria Souza", "config_agente": {"catalogo": {"papeis": {"contrato_assinado": {
        "mensagem_troca": "Parabéns, {{nome}}! Seu contrato foi assinado. \\[\\[audio:Parabéns\\]\\]"}}}}}
    assert executor._texto_pos_assinatura({}, lead) == "Parabéns, Maria! Seu contrato foi assinado."


async def test_lembra_a_versao_do_banco_sem_a_021(monkeypatch):
    """Produção antes da 021: a leitura sem cache não paga a ida com erro toda vez (volta a tentar depois de REVER_S)."""
    from app.gestao import cache_curto, midias_do_roteiro

    monkeypatch.setattr(cache_curto, "LIGADO", True)
    monkeypatch.setattr(midias_do_roteiro, "_VERSAO", {"indice": 0, "desde": 0.0})
    tentativas = []

    class Banco:
        async def fetch(self, sql, *args):
            tentativas.append(sql)
            if "agentesia_voz_do_produto" in sql:
                raise asyncpg.UndefinedTableError("relation agentesia_voz_do_produto does not exist")
            return []

    esc, prod = str(uuid.uuid4()), str(uuid.uuid4())
    assert await midias_do_roteiro.mapa_de_midias(Banco(), esc, prod) == {}
    assert len(tentativas) == 2
    await midias_do_roteiro.mapa_de_midias(Banco(), esc, prod)
    assert len(tentativas) == 3                                   # foi direto à versão sem a 021
    midias_do_roteiro._VERSAO["desde"] -= midias_do_roteiro.REVER_S + 1
    await midias_do_roteiro.mapa_de_midias(Banco(), esc, prod)
    assert len(tentativas) == 5                                   # tentou a mais nova de novo
    await midias_do_roteiro.mapa_de_midias(Banco(), esc, prod)
    assert len(tentativas) == 6
