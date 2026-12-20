"""Vozes prontas do roteiro de gravação (migração 020): a LawChat sobe os áudios de uma voz e o escritório usa sem gravar."""
import base64
import os
import uuid
from pathlib import Path

import pytest

URL_PG = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL_PG, reason="sem AGENTESIA_TESTE_PG_URL")

if URL_PG:
    from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com Postgres local)

OGG = b"OggS" + b"\x00" * 60


def _b64(dados: bytes) -> str:
    return base64.b64encode(dados).decode()


def _arquivo_local(url: str) -> Path:
    """Onde o modo local guardou o arquivo da URL ({AGENTESIA_URL_PUBLICA}/midia/<caminho>)."""
    return Path(os.environ["AGENTESIA_PASTA_MIDIA"]) / url.split("/midia/", 1)[1]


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


async def _escritorio(cliente, nome: str) -> dict:
    return (await cliente.post("/api/admin/escritorios", json={
        "nome": nome, "id_conta_helena": str(uuid.uuid4()), "token_helena": "token-bom-" + uuid.uuid4().hex[:8]})).json()["escritorio"]


@precisa_pg
async def test_voz_pronta_do_admin_ao_escritorio(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_roteiro_gravacao import api as api_roteiro
    from app.gestao.rotas_vozes_prontas import TEXTO_ACEITE
    from app.gestao.rotas_vozes_prontas import api as api_vozes
    cliente._transport.app.include_router(api_roteiro)
    cliente._transport.app.include_router(api_vozes)
    await _entrar(cliente, email_admin, "senha-admin-123")
    pool = banco._pool
    produto = await _produto(pool, "Auxílio Vozes")
    partes = (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/puxar")).json()["partes"]
    por_marcador = {p["marcador"]: p for p in partes}

    # Admin: cria a voz e sobe os áudios (o de boas-vindas é um áudio OGG na parte de vídeo).
    voz = (await cliente.post("/api/admin/vozes-prontas", json={
        "nome": "Clara — acolhedora", "tom": "acolhedora", "genero": "feminina", "descricao": "Voz calma"})).json()
    assert voz["origem"] == "ia" and voz["ativo"] is True
    enviados = {}
    for marcador in ("Video Inicial", "Como funciona", "objecao_caro"):
        r = await cliente.post(f"/api/admin/vozes-prontas/{voz['id']}/partes/{por_marcador[marcador]['id']}",
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg", "nome": "a.ogg"})
        assert r.status_code == 200, r.text
        enviados[marcador] = r.json()
        assert enviados[marcador]["tipo"] == "audio" and "/vozes-prontas/" in enviados[marcador]["url"]
        assert _arquivo_local(enviados[marcador]["url"]).exists()
    # Subir de novo troca o arquivo e apaga o antigo (ninguém usa ainda).
    antigo = enviados["objecao_caro"]["url"]
    enviados["objecao_caro"] = (await cliente.post(
        f"/api/admin/vozes-prontas/{voz['id']}/partes/{por_marcador['objecao_caro']['id']}",
        json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).json()
    assert enviados["objecao_caro"]["url"] != antigo and not _arquivo_local(antigo).exists()

    admin = (await cliente.get(f"/api/admin/biblioteca/produtos/{produto}/vozes-prontas")).json()
    assert len(admin["partes"]) == 4
    da_voz = next(v for v in admin["vozes"] if v["id"] == voz["id"])
    assert set(da_voz["audios"]) == {por_marcador[m]["id"] for m in enviados}
    assert da_voz["audios"][por_marcador["Video Inicial"]["id"]]["tipo"] == "audio"

    # Escritório: vê a voz com a amostra do "Como funciona".
    a = await _escritorio(cliente, "Vozes A")
    b = await _escritorio(cliente, "Vozes B")
    ha, hb = {"x-escritorio": a["id"]}, {"x-escritorio": b["id"]}
    lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=ha)).json()
    assert lista["texto_aceite"] == TEXTO_ACEITE
    assert (lista["escolhida"], lista["liberado"], lista["motivo"]) == (None, True, None)
    clara = next(v for v in lista["vozes"] if v["id"] == voz["id"])
    assert (clara["partes_cobertas"], clara["total_partes"], clara["em_uso"]) == (3, 4, False)
    assert clara["amostra"]["titulo"] == por_marcador["Como funciona"]["titulo"]
    assert clara["amostra"]["url"] == enviados["Como funciona"]["url"]

    # Sem o aceite, não usa.
    sem = await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=ha, json={"aceite": False})
    assert sem.status_code == 400 and "aceite" in sem.json()["detail"]

    usou = await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=ha, json={"aceite": True})
    assert usou.status_code == 200, usou.text
    assert usou.json() == {"usadas": 3, "mantidas": 0, "puladas": 0, "total": 3, "em_texto": [],
                           "sem_audio": [{"id_parte": por_marcador["Honorários"]["id"], "titulo": por_marcador["Honorários"]["titulo"],
                                          "secao": "principais"}]}
    assert await pool.fetchval("select texto from agentesia_voz_pronta_aceites where id_escritorio = $1::uuid", a["id"]) == TEXTO_ACEITE
    detalhe = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=ha)).json()
    gravadas = {p["marcador"]: p["gravacao"] for p in detalhe["partes"]}
    assert gravadas["Honorários"] is None                      # esta voz ainda não tem áudio de honorários
    for marcador in enviados:
        g = gravadas[marcador]
        assert (g["origem"], g["id_voz"], g["voz_nome"]) == ("pronta", voz["id"], "Clara — acolhedora")
        assert g["url"] == enviados[marcador]["url"]
        midia = await pool.fetchrow("select pasta, tags, caminho_storage, nome from agentesia_biblioteca_midia where id = $1::uuid",
                                    g["id_midia"])
        assert midia["pasta"] == "Roteiros prontos/Clara — acolhedora" and midia["caminho_storage"] is None
        assert "voz_pronta" in str(midia["tags"]) and midia["nome"].split(" - ", 1)[0].isdigit()
    assert detalhe["obrigatorias_gravadas"] == 2                # vídeo inicial (por áudio) + como funciona; falta honorários

    # A voz pronta não gasta a cota do escritório.
    biblioteca = (await cliente.get("/api/midia", headers=ha)).json()
    assert biblioteca["usado_bytes"] == 0
    # ...nem aparece na Biblioteca: ouvir e trocar a voz é pelo popup "Áudios do agente" do benefício (29/11).
    assert not any("voz_pronta" in str(i.get("tags")) for i in biblioteca["itens"])
    depois_de_usar = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=ha)).json()
    assert depois_de_usar["vozes"][0]["em_uso"] is True
    assert depois_de_usar["escolhida"] == {"modo": "pronta", "id_voz": voz["id"], "partes_em_texto": []}

    # Grava a própria voz por cima do "Como funciona": vira gravação própria; o arquivo compartilhado continua lá.
    como = por_marcador["Como funciona"]
    propria = await cliente.post(f"/api/roteiro-gravacao/partes/{como['id']}", headers=ha,
                                 json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})
    assert propria.status_code == 200, propria.text
    gp = propria.json()["gravacao"]
    assert (gp["origem"], gp["id_voz"], gp["voz_nome"]) == ("propria", None, None)
    assert _arquivo_local(enviados["Como funciona"]["url"]).exists()
    assert not await pool.fetchval("select 1 from agentesia_biblioteca_midia where id = $1::uuid", gravadas["Como funciona"]["id_midia"])

    # Usar a voz de novo sem substituir_minhas mantém a própria.
    de_novo = (await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=ha,
                                  json={"aceite": True})).json()
    assert {k: de_novo[k] for k in ("usadas", "mantidas", "puladas", "total")} == {"usadas": 2, "mantidas": 1, "puladas": 0, "total": 3}
    # O aceite fica uma vez só por escritório + produto + voz.
    assert await pool.fetchval("select count(*) from agentesia_voz_pronta_aceites where id_escritorio = $1::uuid", a["id"]) == 1
    depois = {p["marcador"]: p["gravacao"] for p in (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=ha)).json()["partes"]}
    assert depois["Como funciona"]["origem"] == "propria" and depois["Como funciona"]["id_midia"] == gp["id_midia"]
    assert depois["objecao_caro"]["id_midia"] == gravadas["objecao_caro"]["id_midia"]   # a mesma voz não duplica
    assert await pool.fetchval("select count(*) from agentesia_biblioteca_midia where id_escritorio = $1::uuid "
                               "and tags ? 'voz_pronta'", a["id"]) == 2

    # Admin: o texto que a voz fala e o aviso dos honorários; a voz ganha o áudio de honorários (valor padrão).
    hon = por_marcador["Honorários"]
    mudou = await cliente.patch(f"/api/admin/roteiro-partes/{hon['id']}/texto-pronto",
                                json={"texto_pronto": "  Hoje você não paga nada.  ", "aviso_pronto": "Fala: 30% dos atrasados"})
    assert mudou.status_code == 200 and mudou.json()["texto_pronto"] == "Hoje você não paga nada."
    assert (await cliente.post(f"/api/admin/vozes-prontas/{voz['id']}/partes/{hon['id']}",
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).status_code == 200
    admin = (await cliente.get(f"/api/admin/biblioteca/produtos/{produto}/vozes-prontas")).json()
    assert next(p for p in admin["partes"] if p["id"] == hon["id"])["aviso_pronto"] == "Fala: 30% dos atrasados"
    clara_b = next(v for v in (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=hb)).json()["vozes"]
                   if v["id"] == voz["id"])
    assert clara_b["avisos"] == [{"id_parte": hon["id"], "titulo": hon["titulo"], "aviso": "Fala: 30% dos atrasados", "campos": {}}]
    assert clara_b["campos"] == {}                              # a parte ainda não diz quais campos o áudio fala

    # Outra conta usa a mesma voz, sem o áudio de honorários (fica em texto); apagar a gravação pronta numa conta não
    # apaga o arquivo da outra.
    assert (await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=hb,
                               json={"aceite": True, "pular_partes": [hon["id"], str(uuid.uuid4())]})).json() == {
        "usadas": 3, "mantidas": 0, "puladas": 1, "total": 4, "sem_audio": [], "em_texto": [hon["id"]]}
    roteiro_b = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=hb)).json()
    hon_b = next(p for p in roteiro_b["partes"] if p["marcador"] == "Honorários")
    assert hon_b["gravacao"] is None and hon_b["em_texto"] is True
    assert roteiro_b["escolhida"] == {"modo": "pronta", "id_voz": voz["id"], "partes_em_texto": [hon["id"]]}
    assert roteiro_b["concluido"] is True and roteiro_b["em_texto"] == 1     # honorários em texto não fica faltando
    # Primeiros passos: usar a voz pronta cumpre o passo do roteiro, mesmo com os honorários em texto.
    passos = (await cliente.get("/api/inicio/primeiros-passos", headers=hb)).json()["passos"]
    assert next(x for x in passos if x["codigo"] == "roteiro")["situacao"] == "feito"
    caro = por_marcador["objecao_caro"]
    apagou = (await cliente.delete(f"/api/roteiro-gravacao/partes/{caro['id']}", headers=ha)).json()
    assert apagou["ok"] is True and apagou["arquivo_ficou"] is False
    url_caro = enviados["objecao_caro"]["url"]
    assert _arquivo_local(url_caro).exists()
    em_b = {p["marcador"]: p["gravacao"] for p in (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=hb)).json()["partes"]}
    assert em_b["objecao_caro"]["url"] == url_caro

    # Admin: a lista conta os escritórios; voz em uso não se apaga (desativa).
    vozes = (await cliente.get("/api/admin/vozes-prontas")).json()
    assert next(v for v in vozes if v["id"] == voz["id"])["escritorios"] == 2
    bloqueado = await cliente.delete(f"/api/admin/vozes-prontas/{voz['id']}")
    assert bloqueado.status_code == 409 and "Desative em vez de apagar" in bloqueado.json()["detail"]
    assert (await cliente.patch(f"/api/admin/vozes-prontas/{voz['id']}", json={"ativo": False, "tom": ""})).json()["tom"] is None
    assert all(v["id"] != voz["id"] for v in (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=ha)).json()["vozes"])
    assert (await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=ha,
                               json={"aceite": True})).status_code == 404


@precisa_pg
async def test_voz_sem_uso_apaga_com_os_arquivos(ambiente):
    cliente, _simulada, email_admin, banco = ambiente
    from app.gestao.rotas_vozes_prontas import api as api_vozes
    from app.gestao.rotas_roteiro_gravacao import api as api_roteiro
    cliente._transport.app.include_router(api_roteiro)
    cliente._transport.app.include_router(api_vozes)
    await _entrar(cliente, email_admin, "senha-admin-123")
    produto = await _produto(banco._pool, "Apagar Voz")
    parte = (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/puxar")).json()["partes"][0]
    voz = (await cliente.post("/api/admin/vozes-prontas", json={"nome": "Rafael", "genero": "masculina", "origem": "equipe"})).json()
    up = (await cliente.post(f"/api/admin/vozes-prontas/{voz['id']}/partes/{parte['id']}",
                             json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).json()
    assert _arquivo_local(up["url"]).exists()
    assert (await cliente.delete(f"/api/admin/vozes-prontas/{voz['id']}/partes/{parte['id']}")).json() == {"ok": True}
    assert not _arquivo_local(up["url"]).exists()
    up2 = (await cliente.post(f"/api/admin/vozes-prontas/{voz['id']}/partes/{parte['id']}",
                              json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).json()
    assert (await cliente.delete(f"/api/admin/vozes-prontas/{voz['id']}")).json() == {"ok": True}
    assert not _arquivo_local(up2["url"]).exists()
    assert not await banco._pool.fetchval("select 1 from agentesia_voz_pronta_audios where id_voz = $1::uuid", voz["id"])
    assert (await cliente.post("/api/admin/vozes-prontas", json={"nome": "X", "genero": "outra"})).status_code == 422


async def _voz_completa(cliente, banco, email_admin: str, nome_produto: str, nome_voz: str):
    """Produto com as 4 partes do prompt e uma voz com áudio em todas. Devolve (produto, partes por marcador, voz)."""
    from app.gestao.rotas_roteiro_gravacao import api as api_roteiro
    from app.gestao.rotas_vozes_prontas import api as api_vozes
    cliente._transport.app.include_router(api_roteiro)
    cliente._transport.app.include_router(api_vozes)
    await _entrar(cliente, email_admin, "senha-admin-123")
    produto = await _produto(banco._pool, nome_produto)
    partes = (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/puxar")).json()["partes"]
    por_marcador = {p["marcador"]: p for p in partes}
    voz = (await cliente.post("/api/admin/vozes-prontas", json={"nome": nome_voz, "genero": "feminina"})).json()
    for p in partes:
        r = await cliente.post(f"/api/admin/vozes-prontas/{voz['id']}/partes/{p['id']}",
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})
        assert r.status_code == 200, r.text
    return produto, por_marcador, voz


@precisa_pg
async def test_escolha_da_voz_pular_e_voltar(ambiente):
    """A escolha (021): /usar grava modo 'pronta' e as partes em texto (a gravação pronta delas sai, a própria nunca);
    usar de novo sem pular devolve o áudio; o aceite não repete; "vou gravar" tira a voz de uso."""
    import asyncio
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto, por_marcador, voz = await _voz_completa(cliente, banco, email_admin, "Escolha Voz", "Júlia")
    hon, como = por_marcador["Honorários"], por_marcador["Como funciona"]
    esc = await _escritorio(cliente, "Escolha Adv")
    h = {"x-escritorio": esc["id"]}
    usar = f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar"

    # Dois cliques seguidos não duplicam a mídia na biblioteca.
    r1, r2 = await asyncio.gather(cliente.post(usar, headers=h, json={"aceite": True}),
                                  cliente.post(usar, headers=h, json={"aceite": True}))
    assert r1.status_code == r2.status_code == 200, (r1.text, r2.text)
    assert r1.json()["sem_audio"] == [] and r1.json()["em_texto"] == []

    def contar():
        return pool.fetchval("select count(*) from agentesia_biblioteca_midia where id_escritorio = $1::uuid "
                             "and tags ? 'voz_pronta'", esc["id"])
    assert await contar() == 4
    lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()
    assert lista["escolhida"] == {"modo": "pronta", "id_voz": voz["id"], "partes_em_texto": []}
    assert next(v for v in lista["vozes"] if v["id"] == voz["id"])["em_uso"] is True

    # Grava a própria voz no "Como funciona" e usa de novo pulando honorários e o "Como funciona".
    assert (await cliente.post(f"/api/roteiro-gravacao/partes/{como['id']}", headers=h,
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).status_code == 200
    midia_hon = await pool.fetchval("select id_midia from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid and chave = $2",
                                    esc["id"], f"parte:{hon['id']}")
    pulou = (await cliente.post(usar, headers=h, json={"aceite": True, "pular_partes": [hon["id"], como["id"]]})).json()
    assert set(pulou["em_texto"]) == {hon["id"], como["id"]} and pulou["puladas"] == 2
    assert not await pool.fetchval("select 1 from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid and chave = $2",
                                   esc["id"], f"parte:{hon['id']}")
    assert not await pool.fetchval("select 1 from agentesia_biblioteca_midia where id = $1::uuid", midia_hon)
    guardado = await pool.fetchrow("select modo, id_voz, partes_em_texto from agentesia_voz_do_produto "
                                   "where id_escritorio = $1::uuid and id_produto_biblioteca = $2::uuid", esc["id"], produto)
    assert guardado["modo"] == "pronta" and str(guardado["id_voz"]) == voz["id"]
    assert {str(x) for x in guardado["partes_em_texto"]} == {hon["id"], como["id"]}
    detalhe = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
    partes = {p["marcador"]: p for p in detalhe["partes"]}
    assert partes["Honorários"]["em_texto"] is True and partes["Honorários"]["gravacao"] is None
    # A própria nunca sai (fica guardada), mas nos áudios prontos não vai: a parte pulada vai em texto (29/11).
    assert partes["Como funciona"]["gravacao"]["origem"] == "propria" and partes["Como funciona"]["em_texto"] is True
    assert (detalhe["gravadas"], detalhe["em_texto"], detalhe["concluido"]) == (4, 2, True)

    # Usar de novo sem pular: honorários volta com o áudio da voz; o aceite continua um só.
    voltou = (await cliente.post(usar, headers=h, json={"aceite": True})).json()
    assert voltou["em_texto"] == [] and voltou["mantidas"] == 1
    partes = {p["marcador"]: p for p in (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()["partes"]}
    assert partes["Honorários"]["gravacao"]["origem"] == "pronta" and partes["Honorários"]["em_texto"] is False
    assert await pool.fetchval("select count(*) from agentesia_voz_pronta_aceites where id_escritorio = $1::uuid "
                               "and id_produto_biblioteca = $2::uuid", esc["id"], produto) == 1

    # "Vou gravar": modo 'gravar', nenhuma voz em uso. Voz pronta só pelo /usar (com o aceite).
    gravar = await cliente.put(f"/api/roteiro-gravacao/{produto}/escolha", headers=h, json={"modo": "gravar"})
    assert gravar.status_code == 200
    assert gravar.json() == {"escolhida": {"modo": "gravar", "id_voz": None, "partes_em_texto": []}}
    lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()
    assert lista["escolhida"]["modo"] == "gravar" and all(v["em_uso"] is False for v in lista["vozes"])
    assert (await cliente.put(f"/api/roteiro-gravacao/{produto}/escolha", headers=h, json={"modo": "pronta"})).status_code == 400
    assert (await cliente.put(f"/api/roteiro-gravacao/{produto}/escolha", headers=h, json={"modo": "outro"})).status_code == 422

    # Lista de roteiros: slug e situação da ativação.
    meus = next(p for p in (await cliente.get("/api/roteiro-gravacao", headers=h)).json()["produtos"] if p["id"] == produto)
    slug = await pool.fetchval("select slug from agentesia_biblioteca_produtos where id = $1::uuid", produto)
    assert meus["slug"] == slug and meus["status_ativacao"] is None


@precisa_pg
async def test_tudo_funciona_sem_a_tabela_021(ambiente):
    """Em produção a 021 ainda não existe: o GET devolve escolhida None (em_uso pela inferência de antes), o /usar
    funciona sem gravar escolha e o PUT devolve {"escolhida": None}."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto, por_marcador, voz = await _voz_completa(cliente, banco, email_admin, "Sem 021", "Rafa")
    hon = por_marcador["Honorários"]
    esc = await _escritorio(cliente, "Sem 021 Adv")
    h = {"x-escritorio": esc["id"]}
    await pool.execute("drop table agentesia_voz_do_produto")
    try:
        lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()
        assert lista["escolhida"] is None and lista["liberado"] is True
        usou = await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=h,
                                  json={"aceite": True, "pular_partes": [hon["id"]]})
        assert usou.status_code == 200, usou.text
        assert usou.json()["usadas"] == 3 and usou.json()["em_texto"] == [hon["id"]]
        lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()
        assert lista["escolhida"] is None and next(v for v in lista["vozes"] if v["id"] == voz["id"])["em_uso"] is True
        escolha = await cliente.put(f"/api/roteiro-gravacao/{produto}/escolha", headers=h, json={"modo": "gravar"})
        assert escolha.status_code == 200 and escolha.json() == {"escolhida": None}
        detalhe = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
        assert detalhe["escolhida"] is None and all(p["em_texto"] is False for p in detalhe["partes"])
        assert detalhe["gravadas"] == 3
        assert (await cliente.get("/api/roteiro-gravacao", headers=h)).status_code == 200
        passos = (await cliente.get("/api/inicio/primeiros-passos", headers=h)).json()["passos"]
        assert next(x for x in passos if x["codigo"] == "roteiro")["situacao"] == "feito"     # pela gravação pronta
    finally:
        await pool.execute((Path(__file__).resolve().parent.parent / "db" / "migracoes" /
                            "021_agentesia_voz_do_produto.sql").read_text(encoding="utf-8"))


@precisa_pg
async def test_trocar_de_voz_e_pular_parte_geral(ambiente):
    """Pular uma parte geral não apaga a gravação dela (vale para os outros produtos com a mesma chave): neste produto
    ela fica em texto pela escolha. Trocar para uma voz que não cobre todas as partes tira a gravação pronta da voz
    anterior dessas partes (a conversa não mistura duas vozes); a gravação geral fica."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto, por_marcador, julia = await _voz_completa(cliente, banco, email_admin, "Troca Voz", "Júlia T")
    video, hon = por_marcador["Video Inicial"], por_marcador["Honorários"]
    await pool.execute("update agentesia_roteiro_partes set chave_geral = 'boas_vindas_troca' where id = $1::uuid", video["id"])
    pedro = (await cliente.post("/api/admin/vozes-prontas", json={"nome": "Pedro T", "genero": "masculina"})).json()
    for marcador in ("Como funciona", "objecao_caro"):
        assert (await cliente.post(f"/api/admin/vozes-prontas/{pedro['id']}/partes/{por_marcador[marcador]['id']}",
                                   json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).status_code == 200
    esc = await _escritorio(cliente, "Troca Adv")
    h = {"x-escritorio": esc["id"]}

    def gravacao(chave):
        return pool.fetchrow("select origem, id_voz from agentesia_roteiro_gravacoes where id_escritorio = $1::uuid "
                             "and chave = $2", esc["id"], chave)

    usar = f"/api/roteiro-gravacao/{produto}/vozes/{julia['id']}/usar"
    assert (await cliente.post(usar, headers=h, json={"aceite": True})).json()["usadas"] == 4
    pulou = (await cliente.post(usar, headers=h, json={"aceite": True, "pular_partes": [video["id"]]})).json()
    assert pulou["em_texto"] == [video["id"]] and pulou["puladas"] == 1
    assert (await gravacao("geral:boas_vindas_troca"))["origem"] == "pronta"         # a geral fica
    partes = {p["marcador"]: p for p in (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()["partes"]}
    assert partes["Video Inicial"]["em_texto"] is True

    # Troca para o Pedro, que só cobre "Como funciona" e a objeção.
    trocou = (await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{pedro['id']}/usar", headers=h,
                                 json={"aceite": True})).json()
    assert {s["id_parte"] for s in trocou["sem_audio"]} == {video["id"], hon["id"]} and trocou["em_texto"] == []
    assert await gravacao(f"parte:{hon['id']}") is None                              # a Júlia sai dos honorários
    assert str((await gravacao(f"parte:{por_marcador['Como funciona']['id']}"))["id_voz"]) == pedro["id"]
    assert str((await gravacao("geral:boas_vindas_troca"))["id_voz"]) == julia["id"]  # a geral fica
    lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()
    assert {v["id"] for v in lista["vozes"] if v["em_uso"]} == {pedro["id"]}
    detalhe = (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).json()
    partes = {p["marcador"]: p for p in detalhe["partes"]}
    assert partes["Honorários"]["gravacao"] is None and partes["Honorários"]["em_texto"] is False
    assert detalhe["concluido"] is False


@precisa_pg
async def test_parte_geral_usa_o_audio_da_voz_de_outro_produto(ambiente):
    """Parte geral (chave_geral) gravada pela voz só em um produto: o outro produto com a mesma chave também a vê como
    coberta (GET /vozes e /usar), do mesmo jeito que o motor manda o áudio (midias_do_roteiro)."""
    from app.gestao import midias_do_roteiro
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto_a, partes_a, voz = await _voz_completa(cliente, banco, email_admin, "Geral A", "Voz Geral")
    produto_b = await _produto(pool, "Geral B")
    partes_b = {p["marcador"]: p for p in
                (await cliente.post(f"/api/admin/biblioteca/produtos/{produto_b}/roteiro/puxar")).json()["partes"]}
    for partes in (partes_a, partes_b):
        await pool.execute("update agentesia_roteiro_partes set chave_geral = 'video_geral_teste' where id = $1::uuid",
                           partes["Video Inicial"]["id"])
    url_a = await pool.fetchval("select url from agentesia_voz_pronta_audios where id_voz = $1::uuid and id_parte = $2::uuid",
                                voz["id"], partes_a["Video Inicial"]["id"])
    esc = await _escritorio(cliente, "Geral Adv")
    h = {"x-escritorio": esc["id"]}

    lista = (await cliente.get(f"/api/roteiro-gravacao/{produto_b}/vozes", headers=h)).json()
    dela = next(v for v in lista["vozes"] if v["id"] == voz["id"])
    assert dela["partes_cobertas"] == 1
    assert [(a["id_parte"], a["url"]) for a in dela["audios"]] == [(partes_b["Video Inicial"]["id"], url_a)]

    usou = (await cliente.post(f"/api/roteiro-gravacao/{produto_b}/vozes/{voz['id']}/usar", headers=h,
                               json={"aceite": True})).json()
    assert usou["usadas"] == 1
    assert partes_b["Video Inicial"]["id"] not in {s["id_parte"] for s in usou["sem_audio"]}
    mapa = await midias_do_roteiro.mapa_de_midias(pool, esc["id"], produto_b)
    assert mapa["video inicial"]["url"] == url_a
    detalhe = (await cliente.get(f"/api/roteiro-gravacao/{produto_b}", headers=h)).json()
    assert {p["marcador"]: p for p in detalhe["partes"]}["Video Inicial"]["gravacao"] is not None


@precisa_pg
async def test_campos_prontos_da_voz(ambiente):
    """Campos {{ }} que o áudio da voz pronta fala (021, campos_prontos da parte): o admin grava (validado) pelo PATCH/POST
    da parte e pelo texto-pronto; o GET /vozes devolve a união por voz (sem as partes em texto) e os de cada aviso."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto, por_marcador, voz = await _voz_completa(cliente, banco, email_admin, "Campos Voz", "Clara C")
    hon, como = por_marcador["Honorários"], por_marcador["Como funciona"]
    honorarios = {"HONORARIOS QTD SALARIOS": "4", "HONORARIOS PERCENTUAL ESCRITORIO": "30",
                  "HONORARIOS PERCENTUAL CLIENTE": "70", "HONORARIOS VEZES SEM JUROS": "4"}

    # PATCH da parte: "{{ NOME }}" vira "NOME", valor vazio sai, o resto da parte não muda.
    r = await cliente.patch(f"/api/admin/roteiro/partes/{hon['id']}", json={"campos_prontos": {
        "{{ HONORARIOS QTD SALARIOS }}": " 4 ", "HONORARIOS PERCENTUAL ESCRITORIO": "30",
        "HONORARIOS PERCENTUAL CLIENTE": "70", "HONORARIOS VEZES SEM JUROS": "4", "SOBRA": "  "}})
    assert r.status_code == 200, r.text
    assert r.json()["campos_prontos"] == honorarios and r.json()["titulo"] == hon["titulo"]
    roteiro = (await cliente.get(f"/api/admin/biblioteca/produtos/{produto}/roteiro")).json()
    assert {p["id"]: p["campos_prontos"] for p in roteiro["partes"]}[hon["id"]] == honorarios
    assert {p["id"]: p["campos_prontos"] for p in roteiro["partes"]}[como["id"]] == {}
    admin = (await cliente.get(f"/api/admin/biblioteca/produtos/{produto}/vozes-prontas")).json()
    assert next(p for p in admin["partes"] if p["id"] == hon["id"])["campos_prontos"] == honorarios

    # Validação: objeto de texto para texto, nome até 80, valor até 200, no máximo 20.
    for ruim in (["x"], "texto", {"A": 30}, {"A": None}, {"N" * 81: "1"}, {"A": "v" * 201}, {"   ": "1"},
                 {"{{A}} e {{B}}": "1"}, {f"C{i}": "1" for i in range(21)}):
        r = await cliente.patch(f"/api/admin/roteiro/partes/{hon['id']}", json={"campos_prontos": ruim})
        assert r.status_code == 400, (ruim, r.text)
    assert (await cliente.patch(f"/api/admin/roteiro/partes/{hon['id']}", json={})).status_code == 400
    assert await pool.fetchval("select campos_prontos->>'HONORARIOS PERCENTUAL ESCRITORIO' from agentesia_roteiro_partes "
                               "where id = $1::uuid", hon["id"]) == "30"      # nada mudou com os pedidos recusados

    # POST da parte com campos; texto-pronto também grava.
    nova = await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/partes", json={
        "titulo": "Parte nova", "campos_prontos": {"PRAZO": "30 dias"}, "ativo": False})
    assert nova.status_code == 200, nova.text
    assert nova.json()["campos_prontos"] == {"PRAZO": "30 dias"}
    assert (await cliente.post(f"/api/admin/biblioteca/produtos/{produto}/roteiro/partes", json={
        "titulo": "Ruim", "campos_prontos": {"A": 1}})).status_code == 400
    tp = await cliente.patch(f"/api/admin/roteiro-partes/{como['id']}/texto-pronto",
                             json={"campos_prontos": {"NOME DO BENEFICIO": "auxílio"}})
    assert tp.status_code == 200, tp.text
    assert tp.json()["campos_prontos"] == {"NOME DO BENEFICIO": "auxílio"} and tp.json()["texto_pronto"] is None
    tp = await cliente.patch(f"/api/admin/roteiro-partes/{hon['id']}/texto-pronto",
                             json={"aviso_pronto": "Fala: 4 parcelas do benefício + 30% dos atrasados"})
    assert tp.json()["campos_prontos"] == honorarios                       # sem campos_prontos no pedido: ficam

    # Escritório: a voz devolve a união dos campos e cada aviso/áudio os seus.
    esc = await _escritorio(cliente, "Campos Adv")
    h = {"x-escritorio": esc["id"]}
    lista = (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()
    dela = next(v for v in lista["vozes"] if v["id"] == voz["id"])
    assert dela["campos"] == {**honorarios, "NOME DO BENEFICIO": "auxílio"}
    assert dela["avisos"] == [{"id_parte": hon["id"], "titulo": hon["titulo"],
                               "aviso": "Fala: 4 parcelas do benefício + 30% dos atrasados", "campos": honorarios}]
    assert {a["id_parte"]: a["campos"] for a in dela["audios"]}[hon["id"]] == honorarios

    # Honorários em texto: os campos deles não vêm (a pessoa preenche os dela); o aviso continua com os da parte.
    usar = f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar"
    assert (await cliente.post(usar, headers=h, json={"aceite": True, "pular_partes": [hon["id"]]})).status_code == 200

    async def da_voz():
        return next(v for v in (await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)).json()["vozes"]
                    if v["id"] == voz["id"])
    dela = await da_voz()
    assert dela["campos"] == {"NOME DO BENEFICIO": "auxílio"}
    assert dela["avisos"][0]["campos"] == honorarios
    assert (await cliente.post(usar, headers=h, json={"aceite": True})).status_code == 200
    assert (await da_voz())["campos"]["HONORARIOS PERCENTUAL ESCRITORIO"] == "30"

    # Parte desativada não entra; {} tira todos os campos da parte.
    assert (await cliente.patch(f"/api/admin/roteiro/partes/{como['id']}", json={"ativo": False})).status_code == 200
    assert (await da_voz())["campos"] == honorarios
    limpo = await cliente.patch(f"/api/admin/roteiro-partes/{hon['id']}/texto-pronto", json={"campos_prontos": {}})
    assert limpo.status_code == 200 and limpo.json()["campos_prontos"] == {}
    assert (await da_voz())["campos"] == {}


@precisa_pg
async def test_campos_prontos_sem_a_coluna(ambiente):
    """Sem a coluna campos_prontos (a 021 ainda não aplicada): o roteiro e o GET /vozes funcionam sem campos; gravar
    campos dá 503 claro, e mudar o resto da parte continua funcionando."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto, por_marcador, voz = await _voz_completa(cliente, banco, email_admin, "Sem Coluna", "Rafa C")
    hon = por_marcador["Honorários"]
    esc = await _escritorio(cliente, "Sem Coluna Adv")
    h = {"x-escritorio": esc["id"]}
    await pool.execute("alter table agentesia_roteiro_partes drop column campos_prontos")
    try:
        roteiro = (await cliente.get(f"/api/admin/biblioteca/produtos/{produto}/roteiro")).json()
        assert all(p["campos_prontos"] == {} for p in roteiro["partes"])
        lista = await cliente.get(f"/api/roteiro-gravacao/{produto}/vozes", headers=h)
        assert lista.status_code == 200, lista.text
        dela = next(v for v in lista.json()["vozes"] if v["id"] == voz["id"])
        assert dela["campos"] == {} and all(a["campos"] == {} for a in dela["audios"])
        r = await cliente.patch(f"/api/admin/roteiro/partes/{hon['id']}", json={"campos_prontos": {"A": "1"}})
        assert r.status_code == 503 and "021" in r.json()["detail"]
        r = await cliente.patch(f"/api/admin/roteiro/partes/{hon['id']}", json={"titulo": "Honorários novos"})
        assert r.status_code == 200 and r.json()["titulo"] == "Honorários novos" and r.json()["campos_prontos"] == {}
        assert (await cliente.patch(f"/api/admin/roteiro-partes/{hon['id']}/texto-pronto",
                                    json={"aviso_pronto": "Fala: 30%"})).status_code == 200
        assert (await cliente.patch(f"/api/admin/roteiro-partes/{hon['id']}/texto-pronto",
                                    json={"campos_prontos": {"A": "1"}})).status_code == 503
        # O Admin salva o texto com os campos vazios (sem nada para tirar): passa mesmo sem a coluna.
        assert (await cliente.patch(f"/api/admin/roteiro-partes/{hon['id']}/texto-pronto",
                                    json={"texto_pronto": "Texto novo", "campos_prontos": {}})).status_code == 200
        assert (await cliente.patch(f"/api/admin/roteiro/partes/{hon['id']}", json={"campos_prontos": {}})).status_code == 200
        assert (await cliente.get(f"/api/roteiro-gravacao/{produto}", headers=h)).status_code == 200
    finally:
        await pool.execute((Path(__file__).resolve().parent.parent / "db" / "migracoes" /
                            "021_agentesia_voz_do_produto.sql").read_text(encoding="utf-8"))


@precisa_pg
async def test_excluir_parte_geral_nao_tira_o_audio_dos_outros_produtos(ambiente):
    """O áudio da voz fica guardado numa parte só, mas vale para todos os produtos com a mesma chave geral: excluir essa
    parte passa o áudio para a parte de outro produto, em vez de apagar junto. O que ninguém mais usa sai com o arquivo."""
    from app.gestao import midias_do_roteiro
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    produto_a, partes_a, voz = await _voz_completa(cliente, banco, email_admin, "Excluir A", "Voz Excluir")
    produto_b = await _produto(pool, "Excluir B")
    partes_b = {p["marcador"]: p for p in
                (await cliente.post(f"/api/admin/biblioteca/produtos/{produto_b}/roteiro/puxar")).json()["partes"]}
    for partes in (partes_a, partes_b):
        await pool.execute("update agentesia_roteiro_partes set chave_geral = 'video_excluir_teste' where id = $1::uuid",
                           partes["Video Inicial"]["id"])
    urls = {str(l["id_parte"]): l["url"] for l in await pool.fetch(
        "select id_parte, url from agentesia_voz_pronta_audios where id_voz = $1::uuid", voz["id"])}
    esc = await _escritorio(cliente, "Excluir Adv")
    h = {"x-escritorio": esc["id"]}
    assert (await cliente.post(f"/api/roteiro-gravacao/{produto_b}/vozes/{voz['id']}/usar", headers=h,
                               json={"aceite": True})).status_code == 200

    video, como = partes_a["Video Inicial"]["id"], partes_a["Como funciona"]["id"]
    assert (await cliente.delete(f"/api/admin/roteiro/partes/{video}")).json() == {"ok": True}
    mapa = await midias_do_roteiro.mapa_de_midias(pool, esc["id"], produto_b)
    assert mapa["video inicial"]["url"] == urls[video]
    assert _arquivo_local(urls[video]).exists()

    # Parte só deste produto: o áudio da voz sai e o arquivo não fica sobrando.
    assert (await cliente.delete(f"/api/admin/roteiro/partes/{como}")).json() == {"ok": True}
    assert not _arquivo_local(urls[como]).exists()
    assert (await cliente.delete(f"/api/admin/roteiro/partes/{como}")).status_code == 404


@precisa_pg
async def test_gravacoes_recebidas_nao_conta_a_voz_pronta(ambiente):
    """"Gravações recebidas" no Admin: só o que o escritório gravou, não os áudios da voz pronta que ele escolheu."""
    cliente, _simulada, email_admin, banco = ambiente
    produto, partes, voz = await _voz_completa(cliente, banco, email_admin, "Contagem", "Voz Contagem")
    esc = await _escritorio(cliente, "Contagem Adv")
    h = {"x-escritorio": esc["id"]}
    assert (await cliente.post(f"/api/roteiro-gravacao/{produto}/vozes/{voz['id']}/usar", headers=h,
                               json={"aceite": True})).json()["usadas"] == 4

    async def recebidas() -> int:
        return (await cliente.get(f"/api/admin/biblioteca/produtos/{produto}/roteiro")).json()["gravacoes"]
    assert await recebidas() == 0
    assert (await cliente.post(f"/api/roteiro-gravacao/partes/{partes['Como funciona']['id']}", headers=h,
                               json={"conteudo_base64": _b64(OGG), "mime": "audio/ogg"})).status_code == 200
    assert await recebidas() == 1
