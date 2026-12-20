"""Roteiro de gravação por produto (migração 019): partes no admin, gravação do escritório, parte geral e plano."""
import base64
import os
import shutil
import subprocess
import tempfile
import uuid

import pytest

from app.gestao.rotas_roteiro_gravacao import marcadores_do_texto, normalizar

URL_PG = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL_PG, reason="sem AGENTESIA_TESTE_PG_URL")
precisa_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sem ffmpeg")

if URL_PG:
    from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com Postgres local)

OGG = b"OggS" + b"\x00" * 60


def test_marcadores_e_normalizacao():
    texto = "Envie [[audio:Honorários]] e depois \\[\\[video:Video Inicial\\]\\]. De novo [[áudio: honorarios ]] [[midia:objecao_caro]]"
    assert marcadores_do_texto(texto) == [("audio", "Honorários"), ("video", "Video Inicial"), ("audio", "objecao_caro")]
    assert normalizar(" Honorários_ ") == "honorarios"


def _b64(dados: bytes) -> str:
    return base64.b64encode(dados).decode()


def _video_webm() -> bytes:
    with tempfile.TemporaryDirectory() as pasta:
        destino = os.path.join(pasta, "v.webm")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-c:v", "libvpx", "-c:a", "libopus", destino],
                       check=True)
        with open(destino, "rb") as arquivo:
            return arquivo.read()


async def _produto(pool, nome: str) -> str:
    produto = str(await pool.fetchval(
        """insert into agentesia_biblioteca_produtos (slug, nome, status, modo_midia, faq)
           values ($1, $2, 'publicado', 'audio', $3::jsonb) returning id""",
        f"teste-{uuid.uuid4().hex[:8]}", nome, '[{"pergunta": "Quanto custa?", "resposta": "[[audio:Honorários]]"}]'))
    await pool.execute(
        """insert into agentesia_biblioteca_agentes (id_produto_biblioteca, papel, nome_exibicao, texto_prompt)
           values ($1::uuid, 'sdr', 'SDR', $2)""",
        produto, "Comece com [[video:Video Inicial]].\nDepois [[audio:Como funciona]] e se achar caro [[audio:objecao_caro]].")
    return produto


@precisa_pg
async def test_roteiro_do_admin_a_gravacao(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_roteiro_gravacao import api
    cliente._transport.app.include_router(api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Roteiro Adv", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": escritorio["id"]}
    a = await _produto(pool, "Auxílio Teste")
    b = await _produto(pool, "BPC Teste")

    # Admin: marcadores achados nos textos do produto e dos agentes; "puxar" cria uma parte para cada.
    r = (await cliente.get(f"/api/admin/biblioteca/produtos/{a}/roteiro")).json()
    assert [(m["tipo"], m["nome"]) for m in r["marcadores"]] == [
        ("audio", "Honorários"), ("video", "Video Inicial"), ("audio", "Como funciona"), ("audio", "objecao_caro")]
    puxado = (await cliente.post(f"/api/admin/biblioteca/produtos/{a}/roteiro/puxar")).json()
    assert puxado["criadas"] == 4 and all(m["tem_parte"] for m in puxado["marcadores"])
    secoes = {p["marcador"]: (p["tipo"], p["secao"]) for p in puxado["partes"]}
    assert secoes["Video Inicial"] == ("video", "videos") and secoes["objecao_caro"] == ("audio", "objecoes")
    assert (await cliente.post(f"/api/admin/biblioteca/produtos/{a}/roteiro/puxar")).json()["criadas"] == 0

    # O vídeo inicial é parte geral (mesma chave nos dois produtos); o texto fica editável.
    video_a = next(p for p in puxado["partes"] if p["marcador"] == "Video Inicial")
    mudada = (await cliente.patch(f"/api/admin/roteiro/partes/{video_a['id']}",
                                  json={"chave_geral": "Vídeo inicial", "texto": "Olá, eu sou..."})).json()
    assert mudada["chave_geral"] == "video_inicial"
    await cliente.post(f"/api/admin/biblioteca/produtos/{b}/roteiro/puxar")
    partes_b = (await cliente.get(f"/api/admin/biblioteca/produtos/{b}/roteiro")).json()["partes"]
    video_b = next(p for p in partes_b if p["marcador"] == "Video Inicial")
    await cliente.patch(f"/api/admin/roteiro/partes/{video_b['id']}", json={"chave_geral": "video_inicial"})
    assert (await cliente.put(f"/api/admin/biblioteca/produtos/{a}/roteiro/orientacoes", json={"texto": "Grave num lugar calmo."})).status_code == 200

    # Escritório: lista com progresso.
    meus = (await cliente.get("/api/roteiro-gravacao", headers=h)).json()
    assert meus["liberado"] is True
    item_a = next(p for p in meus["produtos"] if p["id"] == a)
    assert (item_a["total"], item_a["gravadas"], item_a["videos"], item_a["audios"]) == (4, 0, 1, 3)
    detalhe = (await cliente.get(f"/api/roteiro-gravacao/{a}", headers=h)).json()
    assert detalhe["produto"]["roteiro_orientacoes"] == "Grave num lugar calmo."

    # Grava o áudio dos honorários: entra na biblioteca na pasta do produto, com o nome da parte.
    honorarios = next(p for p in detalhe["partes"] if p["marcador"] == "Honorários")
    g = await cliente.post(f"/api/roteiro-gravacao/partes/{honorarios['id']}", headers=h,
                           json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg", "duracao_s": 12, "qualidade": "boa"})
    assert g.status_code == 200, g.text
    grav = g.json()["gravacao"]
    assert grav["url"].endswith(".ogg") and grav["qualidade"] == "boa"
    midia = await pool.fetchrow("select nome, pasta from agentesia_biblioteca_midia where id = $1::uuid", grav["id_midia"])
    assert midia["pasta"] == "Roteiros gravados/Auxílio Teste" and midia["nome"].endswith("Honorários")

    # Regravar substitui (uma gravação por parte) e apaga o arquivo antigo. As medidas do navegador fora da faixa
    # (MP3/M4A decodificado passa de 1,0 no pico) são ajustadas, nunca barram o envio ("Algum campo está inválido: pico").
    r2 = await cliente.post(f"/api/roteiro-gravacao/partes/{honorarios['id']}", headers=h,
                            json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg", "pico": 1.0234, "silencio_pct": 100.4,
                                  "duracao_s": -0.1})
    assert r2.status_code == 200, r2.text
    g2 = r2.json()["gravacao"]
    medidas = await pool.fetchrow("select pico, silencio_pct, duracao_s from agentesia_roteiro_gravacoes where id_midia = $1::uuid",
                                  g2["id_midia"])
    assert float(medidas["pico"]) == 1 and float(medidas["silencio_pct"]) == 100 and float(medidas["duracao_s"]) == 0
    assert g2["id_midia"] != grav["id_midia"]
    assert not await pool.fetchval("select 1 from agentesia_biblioteca_midia where id = $1::uuid", grav["id_midia"])
    assert await pool.fetchval("select count(*) from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid", escritorio["id"]) == 1

    # Áudio numa parte de vídeo é recusado; com "trocar por áudio" entra.
    assert (await cliente.post(f"/api/roteiro-gravacao/partes/{video_a['id']}", headers=h,
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).status_code == 400
    troca = await cliente.post(f"/api/roteiro-gravacao/partes/{video_a['id']}", headers=h,
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg", "como_audio": True})
    assert troca.status_code == 200, troca.text

    # Parte geral: gravada no produto A, já aparece como feita (reaproveitada) no produto B.
    no_b = (await cliente.get(f"/api/roteiro-gravacao/{b}", headers=h)).json()
    vb = next(p for p in no_b["partes"] if p["marcador"] == "Video Inicial")
    assert vb["gravacao"] and vb["gravacao"]["reaproveitada"] is True
    assert no_b["gravadas"] == 1

    # Apagar a gravação.
    assert (await cliente.delete(f"/api/roteiro-gravacao/partes/{honorarios['id']}", headers=h)).json()["ok"] is True
    assert (await cliente.get(f"/api/roteiro-gravacao/{a}", headers=h)).json()["gravadas"] == 1

    # Plano sem mídia: não grava.
    plano = await pool.fetchval("insert into agentesia_planos (codigo, nome, midia) values ($1, 'Básico', false) returning id",
                                f"p{uuid.uuid4().hex[:6]}")
    await pool.execute("""insert into agentesia_carteiras (id_escritorio, id_plano) values ($1::uuid, $2)
                          on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", escritorio["id"], plano)
    # A equipe LawChat sempre pode; o gestor do escritório não.
    gestor = f"gestor-{uuid.uuid4().hex[:6]}@teste.com"
    from app.gestao import seguranca
    await pool.execute("insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio) values ($1, 'G', $2, 'gestor', $3::uuid)",
                       gestor, seguranca.gerar_hash("senha-gestor-123"), escritorio["id"])
    await cliente.post("/api/sair")
    await _entrar(cliente, gestor, "senha-gestor-123")
    bloqueado = (await cliente.get("/api/roteiro-gravacao")).json()
    assert bloqueado["liberado"] is False and "Básico" in bloqueado["motivo"]
    assert (await cliente.post(f"/api/roteiro-gravacao/partes/{honorarios['id']}",
                               json={"conteudo_base64": _b64(OGG)})).status_code == 403


@precisa_ffmpeg
async def test_video_do_navegador_vira_mp4():
    from app.gestao.rotas_roteiro_gravacao import preparar_arquivo
    mp4, extensao = await preparar_arquivo(_video_webm(), "video", "video/webm", "gravacao.webm")
    assert extensao == "mp4" and mp4[4:8] == b"ftyp"
    ogg, ext_audio = await preparar_arquivo(_video_webm(), "audio", "video/webm", "x.webm")
    assert ext_audio == "ogg" and ogg[:4] == b"OggS"


@precisa_pg
async def test_marcador_escapado_chave_geral_e_pasta(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_roteiro_gravacao import api
    cliente._transport.app.include_router(api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    escritorio = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Roteiro Chave", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": escritorio["id"]}
    a = await _produto(pool, "INSS / BPC Teste")
    # Marcador escapado (como o editor de markdown grava) no prompt do agente: "puxar" também acha.
    await pool.execute("update agentesia_biblioteca_agentes set texto_prompt = texto_prompt || $2 where id_produto_biblioteca = $1::uuid",
                       a, "\nSe perguntar do prazo: \\[\\[audio:Prazo do INSS\\]\\].")
    r = (await cliente.get(f"/api/admin/biblioteca/produtos/{a}/roteiro")).json()
    assert ("audio", "Prazo do INSS") in [(m["tipo"], m["nome"]) for m in r["marcadores"]]
    puxado = (await cliente.post(f"/api/admin/biblioteca/produtos/{a}/roteiro/puxar")).json()
    assert puxado["criadas"] == 5 and any(p["marcador"] == "Prazo do INSS" for p in puxado["partes"])

    # Gravação entra na pasta do produto sem subpasta falsa pelo "/" do nome.
    honorarios = next(p for p in puxado["partes"] if p["marcador"] == "Honorários")
    g = await cliente.post(f"/api/roteiro-gravacao/partes/{honorarios['id']}", headers=h,
                           json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})
    assert g.status_code == 200, g.text
    id_midia = g.json()["gravacao"]["id_midia"]
    assert await pool.fetchval("select pasta from agentesia_biblioteca_midia where id = $1::uuid", id_midia) == \
        "Roteiros gravados/INSS - BPC Teste"

    def gravada(detalhe):
        return next(p for p in detalhe["partes"] if p["id"] == honorarios["id"])["gravacao"]

    # Virar parte geral, trocar a chave e tirar a chave: a gravação continua aparecendo.
    for chave in ("Honorários gerais", "honorarios_outra", ""):
        assert (await cliente.patch(f"/api/admin/roteiro/partes/{honorarios['id']}", json={"chave_geral": chave})).status_code == 200
        visto = gravada((await cliente.get(f"/api/roteiro-gravacao/{a}", headers=h)).json())
        assert visto and visto["id_midia"] == id_midia, chave
    assert await pool.fetchval("select chave from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid",
                               escritorio["id"]) == f"parte:{honorarios['id']}"


def _mp4(codec_video: str) -> bytes:
    with tempfile.TemporaryDirectory() as pasta:
        destino = os.path.join(pasta, "v.mp4")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-c:v", codec_video, "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-tag:v", "hvc1" if codec_video == "libx265" else "avc1", destino], check=True)
        with open(destino, "rb") as arquivo:
            return arquivo.read()


def _tem_encoder(nome: str) -> bool:
    if not shutil.which("ffmpeg"):
        return False
    saida = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    return nome in saida


@pytest.mark.skipif(not shutil.which("ffprobe") or not _tem_encoder("libx265"), reason="sem ffprobe ou libx265")
async def test_mp4_hevc_vira_h264_e_h264_passa_direto():
    from app.gestao.rotas_roteiro_gravacao import preparar_arquivo
    from app.midia.conversao import codecs
    hevc = _mp4("libx265")
    assert await codecs(hevc, ".mp4") == ("hevc", "aac")
    convertido, extensao = await preparar_arquivo(hevc, "video", "video/mp4", "iphone.mp4")
    assert extensao == "mp4" and await codecs(convertido, ".mp4") == ("h264", "aac")
    h264 = _mp4("libx264")
    passou, _ = await preparar_arquivo(h264, "video", "video/mp4", "ok.mp4")
    assert passou == h264


def test_marcador_escapado_dentro_do_json():
    """O JSON da linha dobra as barras: os marcadores são procurados nos textos já decodificados."""
    import json

    from app.gestao.rotas_roteiro_gravacao import _textos_do_json
    linha = json.loads(json.dumps({"texto_prompt": "Envie \\[\\[audio:Prazo\\]\\]", "faq": [{"resposta": "[[video:Oi]]"}], "n": 3}))
    pedacos: list[str] = []
    _textos_do_json(linha, pedacos)
    assert marcadores_do_texto("\n".join(pedacos)) == [("audio", "Prazo"), ("video", "Oi")]


@precisa_ffmpeg
async def test_ogg_vorbis_vira_opus_e_opus_passa_direto():
    """Mensagem de voz do WhatsApp só em Ogg/Opus: Ogg/Vorbis anexado é convertido; Ogg/Opus passa como veio."""
    from app.gestao.rotas_roteiro_gravacao import preparar_arquivo
    from app.midia.conversao import codecs

    def gerar(codec: str) -> bytes:
        with tempfile.TemporaryDirectory() as pasta:
            destino = os.path.join(pasta, "a.ogg")
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=300",
                            "-t", "2", "-c:a", codec, destino], check=True)
            with open(destino, "rb") as arquivo:
                return arquivo.read()

    vorbis = gerar("libvorbis")
    saida, extensao = await preparar_arquivo(vorbis, "audio", "audio/ogg", "caro.ogg")
    assert extensao == "ogg" and (await codecs(saida, ".ogg"))[1] == "opus"
    opus = gerar("libopus")
    mesma, _ = await preparar_arquivo(opus, "audio", "audio/ogg", "x.ogg")
    assert mesma == opus


@precisa_pg
async def test_contrato_assinado_vira_midia_pos_assinatura_sem_passar_por_cima(ambiente):
    """A parte geral "contrato_assinado" liga a mídia pós-assinatura da ZapSign quando ela está vazia (ou era a gravação
    antiga), nunca troca a que o escritório escolheu, e sai junto quando a gravação é apagada."""
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_roteiro_gravacao import api
    cliente._transport.app.include_router(api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    produto = await _produto(pool, "Pós-assinatura")
    parte = (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/partes", json={
        "titulo": "Contrato assinado", "tipo": "audio", "chave_geral": "contrato_assinado"})).json()
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Pos Adv", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": esc["id"]}
    await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, config, situacao) values ($1::uuid, 'zapsign', '{}'::jsonb, 'ok')", esc["id"])
    url_da_config = lambda: pool.fetchval("select config->'midia_pos_assinatura'->>'url' from agentesia_integracoes "  # noqa: E731
                                          "where id_escritorio = $1::uuid and tipo = 'zapsign'", esc["id"])

    um = (await cliente.post(f"/api/roteiro-gravacao/partes/{parte['id']}", headers=h, json={"conteudo_base64": _b64(OGG)})).json()
    assert um["pos_assinatura"] is True and await url_da_config() == um["gravacao"]["url"]
    assert (await cliente.get("/api/roteiro-gravacao/geral/contrato_assinado", headers=h)).json()["gravacao"]["url"] == um["gravacao"]["url"]
    dois = (await cliente.post(f"/api/roteiro-gravacao/partes/{parte['id']}", headers=h, json={"conteudo_base64": _b64(OGG)})).json()
    assert await url_da_config() == dois["gravacao"]["url"]                    # regravar troca o link antigo pelo novo
    await cliente.delete(f"/api/roteiro-gravacao/partes/{parte['id']}", headers=h)
    assert await url_da_config() is None                                       # apagou: a ZapSign não manda link morto

    await pool.execute("update agentesia_integracoes set config = '{\"midia_pos_assinatura\": {\"url\": \"https://x.com/meu.mp4\"}}'::jsonb "
                       "where id_escritorio = $1::uuid and tipo = 'zapsign'", esc["id"])
    tres = (await cliente.post(f"/api/roteiro-gravacao/partes/{parte['id']}", headers=h, json={"conteudo_base64": _b64(OGG)})).json()
    assert tres["pos_assinatura"] is False and await url_da_config() == "https://x.com/meu.mp4"


@precisa_pg
async def test_roteiro_conclui_so_com_os_obrigatorios(ambiente):
    """Vídeos e áudios principais concluem o roteiro; a quebra de objeção é opcional (fica em aberto para depois)."""
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_roteiro_gravacao import api
    cliente._transport.app.include_router(api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    produto = await _produto(banco._pool, "Obrigatórios")
    partes = (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/puxar")).json()["partes"]
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Obrig Adv", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": esc["id"]}
    inicio = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
    assert (inicio["obrigatorias"], inicio["objecoes"], inicio["concluido"]) == (3, 1, False)
    for p in partes:
        if p["secao"] != "objecoes":
            await cliente.post(f"/api/roteiro-gravacao/partes/{p['id']}", headers=h,
                               json={"conteudo_base64": _b64(OGG), "como_audio": p["tipo"] == "video"})
    depois = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
    assert depois["concluido"] is True and depois["obrigatorias_gravadas"] == 3 and depois["objecoes_gravadas"] == 0
    lista = (await cliente.get("/api/roteiro-gravacao", headers=h)).json()["produtos"]
    assert next(x for x in lista if x["id"] == produto)["concluido"] is True


@precisa_pg
async def test_parte_em_texto_e_situacao_da_ativacao(ambiente):
    """Parte deixada em texto (021, agentesia_voz_do_produto.partes_em_texto) só vale nos áudios prontos: no modo
    'gravar' o que não foi gravado já vai em texto e continua faltando (29/11: sem mistura). A lista de roteiros traz o
    slug e a situação da ativação do produto (nada, rascunho ou ativo). O guia de primeiros passos conta a parte em
    texto nos dois modos."""
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_roteiro_gravacao import api
    cliente._transport.app.include_router(api)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    produto = await _produto(pool, "Em Texto")
    partes = {p["marcador"]: p for p in (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/puxar")).json()["partes"]}
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Texto Adv", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": esc["id"]}
    for marcador in ("Video Inicial", "Como funciona"):
        p = partes[marcador]
        assert (await cliente.post(f"/api/roteiro-gravacao/partes/{p['id']}", headers=h,
                                   json={"conteudo_base64": _b64(OGG), "como_audio": p["tipo"] == "video"})).status_code == 200
    antes = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
    assert (antes["concluido"], antes["faltam_audios"], antes["em_texto"], antes["escolhida"]) == (False, 2, 0, None)

    hon = partes["Honorários"]
    await pool.execute("""insert into agentesia_voz_do_produto (id_escritorio, id_produto_biblioteca, modo, partes_em_texto)
                          values ($1::uuid, $2::uuid, 'gravar', array[$3::uuid])""", esc["id"], produto, hon["id"])
    depois = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
    assert next(p for p in depois["partes"] if p["id"] == hon["id"])["em_texto"] is False
    assert (depois["concluido"], depois["gravadas"], depois["em_texto"], depois["faltam_audios"]) == (False, 2, 0, 2)
    assert depois["escolhida"] == {"modo": "gravar", "id_voz": None, "partes_em_texto": [hon["id"]]}

    def item():
        return cliente.get("/api/roteiro-gravacao", headers=h)
    linha = next(p for p in (await item()).json()["produtos"] if p["id"] == produto)
    slug = await pool.fetchval("select slug from agentesia_biblioteca_produtos where id = $1::uuid", produto)
    assert (linha["slug"], linha["status_ativacao"], linha["concluido"], linha["em_texto"]) == (slug, None, False, 0)
    # O guia de primeiros passos conta a parte "em texto" nos dois modos (12/12, migração da Karina e do Fernando:
    # voz própria com as partes sem gravação em texto chega a 7/7): 2 gravadas + Honorários em texto fecham o passo.
    passos = (await cliente.get("/api/inicio/primeiros-passos", headers=h)).json()["passos"]
    assert next(x for x in passos if x["codigo"] == "roteiro")["situacao"] == "feito"

    await pool.execute("insert into agentesia_produtos_ativados (id_escritorio, id_produto_biblioteca, nome, status) "
                       "values ($1::uuid, $2::uuid, 'Em Texto', 'rascunho')", esc["id"], produto)
    assert next(p for p in (await item()).json()["produtos"] if p["id"] == produto)["status_ativacao"] == "rascunho"
    await pool.execute("insert into agentesia_produtos_ativados (id_escritorio, id_produto_biblioteca, nome, status) "
                       "values ($1::uuid, $2::uuid, 'Em Texto', 'pausado')", esc["id"], produto)
    assert next(p for p in (await item()).json()["produtos"] if p["id"] == produto)["status_ativacao"] == "ativo"
    await pool.execute("update agentesia_produtos_ativados set excluido_em = now() where id_escritorio = $1::uuid", esc["id"])
    assert next(p for p in (await item()).json()["produtos"] if p["id"] == produto)["status_ativacao"] is None


@precisa_pg
async def test_parte_coberta_so_pela_voz_escolhida_nao_falta(ambiente):
    """Parte sem gravação que o motor manda com a voz pronta escolhida (021, modo 'pronta'), inclusive a parte geral com
    o áudio da voz em outro produto, conta como resolvida no resumo e vem com "pela_voz"; voz inativa não vale."""
    from app.gestao import midias_do_roteiro
    from app.gestao.rotas_roteiro_gravacao import api
    from app.gestao.rotas_vozes_prontas import api as api_vozes
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(api)
    cliente._transport.app.include_router(api_vozes)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    produto_a, produto_b = await _produto(pool, "Pela Voz A"), await _produto(pool, "Pela Voz B")
    partes_a = {p["marcador"]: p for p in (await cliente.post(f"/api/admin/biblioteca/produtos/{produto_a}/roteiro/puxar")).json()["partes"]}
    partes_b = {p["marcador"]: p for p in (await cliente.post(f"/api/admin/biblioteca/produtos/{produto_b}/roteiro/puxar")).json()["partes"]}
    chave = f"geral_pela_voz_{uuid.uuid4().hex[:6]}"
    for partes in (partes_a, partes_b):
        await pool.execute("update agentesia_roteiro_partes set chave_geral = $2 where id = $1::uuid",
                           partes["Video Inicial"]["id"], chave)
    voz = (await cliente.post("/api/admin/vozes-prontas", json={"nome": "Voz Resumo", "genero": "feminina"})).json()
    # A voz tem "Como funciona" e a objeção no A; o vídeo geral só no B (vale para o A pela chave_geral).
    for parte in (partes_a["Como funciona"], partes_a["objecao_caro"], partes_b["Video Inicial"]):
        assert (await cliente.post(f"/api/admin/vozes-prontas/{voz['id']}/partes/{parte['id']}",
                                   json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).status_code == 200
    esc = (await cliente.post("/api/admin/escritorios", json={
        "nome": "Pela Voz Adv", "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]
    h = {"x-escritorio": esc["id"]}
    antes = (await cliente.get(f"/api/roteiro-gravacao/{produto_a}", headers=h)).json()
    assert (antes["concluido"], antes["gravadas"], antes["pela_voz"]) == (False, 0, 0)

    # A voz escolhida sem passar pelo /usar (nenhuma gravação), honorários em texto: é o que o motor manda.
    hon = partes_a["Honorários"]
    await pool.execute("""insert into agentesia_voz_do_produto (id_escritorio, id_produto_biblioteca, modo, id_voz, partes_em_texto)
                          values ($1::uuid, $2::uuid, 'pronta', $3::uuid, array[$4::uuid])""",
                       esc["id"], produto_a, voz["id"], hon["id"])
    mapa = await midias_do_roteiro.mapa_de_midias(pool, esc["id"], produto_a)
    assert {m["origem"] for m in mapa.values()} == {"voz"} and set(mapa) == {"video inicial", "como funciona", "objecao caro"}
    depois = (await cliente.get(f"/api/roteiro-gravacao/{produto_a}", headers=h)).json()
    partes = {p["marcador"]: p for p in depois["partes"]}
    assert all(partes[m]["pela_voz"] is True and partes[m]["gravacao"] is None
               for m in ("Video Inicial", "Como funciona", "objecao_caro"))
    assert partes["Honorários"]["pela_voz"] is False and partes["Honorários"]["em_texto"] is True
    assert (depois["concluido"], depois["gravadas"], depois["pela_voz"], depois["em_texto"]) == (True, 4, 3, 1)
    assert (depois["obrigatorias_gravadas"], depois["objecoes_gravadas"], depois["faltam_audios"], depois["faltam_videos"]) == (3, 1, 0, 0)
    linha = next(p for p in (await cliente.get("/api/roteiro-gravacao", headers=h)).json()["produtos"] if p["id"] == produto_a)
    assert (linha["concluido"], linha["gravadas"], linha["pela_voz"]) == (True, 4, 3)
    # A lista diz como o produto manda os áudios (o atalho mostra "Voz ..."), e cada parte diz o que o motor manda.
    assert linha["escolha_audios"] == {"modo": "pronta", "id_voz": voz["id"], "voz_nome": "Voz Resumo"}
    assert {partes[m]["vai_por"] for m in ("Video Inicial", "Como funciona", "objecao_caro")} == {"voz"}
    assert partes["Honorários"]["vai_por"] is None
    video = partes["Video Inicial"]["audio_pela_voz"]
    assert video["url"] == mapa["video inicial"]["url"] and video["voz_nome"] == "Voz Resumo"

    # A gravação geral ficou com OUTRA voz (o "usar" do produto B): o motor manda a voz escolhida para o A, e a tela
    # do A mostra a mesma (pela_voz com o áudio dela), sem contar a parte duas vezes.
    outra = (await cliente.post("/api/admin/vozes-prontas", json={"nome": "Voz Outra", "genero": "feminina"})).json()
    id_midia = await pool.fetchval(
        """insert into agentesia_biblioteca_midia (id_escritorio, nome, tipo, url, mime_type)
           values ($1::uuid, 'geral da outra voz', 'audio', 'https://exemplo.test/outra.ogg', 'audio/ogg') returning id""",
        esc["id"])
    await pool.execute("""insert into agentesia_roteiro_gravacoes (id_escritorio, chave, id_parte, id_midia, qualidade, origem, id_voz)
                          values ($1::uuid, $2, $3::uuid, $4::uuid, 'boa', 'pronta', $5::uuid)""",
                       esc["id"], f"geral:{chave}", partes_b["Video Inicial"]["id"], id_midia, outra["id"])
    com_outra = (await cliente.get(f"/api/roteiro-gravacao/{produto_a}", headers=h)).json()
    vi = next(p for p in com_outra["partes"] if p["marcador"] == "Video Inicial")
    assert vi["gravacao"]["id_voz"] == outra["id"] and vi["pela_voz"] is True
    assert vi["audio_pela_voz"]["url"] == mapa["video inicial"]["url"] and vi["audio_pela_voz"]["voz_nome"] == "Voz Resumo"
    assert (com_outra["gravadas"], com_outra["pela_voz"]) == (4, 3)

    # Voz inativa: o motor não manda, o resumo também não conta.
    await pool.execute("update agentesia_vozes_prontas set ativo = false where id = $1::uuid", voz["id"])
    inativa = (await cliente.get(f"/api/roteiro-gravacao/{produto_a}", headers=h)).json()
    # (gravadas: só Honorários em texto; a gravação geral da outra voz não vai: não se mistura voz)
    assert (inativa["concluido"], inativa["pela_voz"], inativa["gravadas"]) == (False, 0, 1)


@precisa_ffmpeg
async def test_mp3_e_m4a_viram_mensagem_de_voz():
    """A tela promete que .mp3 e .m4a são convertidos: viram Ogg/Opus (chegam como mensagem de voz, não como anexo)."""
    from app.gestao.rotas_roteiro_gravacao import preparar_arquivo
    from app.midia.conversao import codecs
    for extensao, codec, mime in (("mp3", "libmp3lame", "audio/mpeg"), ("m4a", "aac", "audio/mp4")):
        with tempfile.TemporaryDirectory() as pasta:
            destino = os.path.join(pasta, f"a.{extensao}")
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440",
                            "-t", "2", "-c:a", codec, destino], check=True)
            with open(destino, "rb") as arquivo:
                bruto = arquivo.read()
        saida, formato = await preparar_arquivo(bruto, "audio", mime, f"honorarios.{extensao}")
        assert formato == "ogg" and saida[:4] == b"OggS", extensao
        if shutil.which("ffprobe"):
            assert await codecs(saida, ".ogg") == (None, "opus")


async def test_mp3_que_nao_converte_continua_aceito(monkeypatch):
    """Sem ffmpeg, ou se a conversão falhar, o envio segue como veio: nunca se perde a gravação por causa da conversão."""
    from app.gestao import rotas_roteiro_gravacao as rotas
    mp3 = b"ID3" + b"\x00" * 60

    async def falha(*_):
        raise rotas.ErroConversao("não deu")
    monkeypatch.setattr(rotas, "para_ogg", falha)
    for tem in (True, False):
        monkeypatch.setattr(rotas, "tem_ffmpeg", lambda tem=tem: tem)
        assert await rotas.preparar_arquivo(mp3, "audio", "audio/mpeg", "a.mp3") == (mp3, "mp3")
