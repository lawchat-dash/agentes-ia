"""Superadmin > Placar da IA (app/gestao/rotas_placar.py): defeitos achados nas conversas, KPIs, semanas e bloqueio.

Os testes com banco só rodam com AGENTESIA_TESTE_PG_URL. Nenhuma IA é chamada.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.gestao import rotas_placar as pl
from tests.test_execucoes import _semear
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
RAIZ = Path(__file__).resolve().parent.parent
pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")


def _m(autor, texto, situacao="enviada"):
    return {"autor": autor, "texto": texto, "situacao_envio": situacao}


# ------------------------------------------------------------------ sem banco
def test_conversa_limpa_nao_tem_defeito():
    conversa = [_m("lead", "oi"), _m("ia", "Oi! Qual é o seu nome completo?"), _m("lead", "Ana Souza"),
                _m("ia", "Prazer, Ana. Você trabalha de carteira assinada hoje?"), _m("lead", "sim")]
    assert pl.defeitos_da_conversa(conversa) == {}


def test_acha_pergunta_repetida_so_depois_do_lead_responder():
    repetida = [_m("ia", "Você trabalha de carteira assinada hoje?"), _m("lead", "sim"),
                _m("ia", "Me conta: você trabalha de carteira assinada hoje?")]
    assert "pergunta_repetida" in pl.defeitos_da_conversa(repetida)
    # a mesma pergunta em dois balões seguidos, sem o lead responder no meio, não é repetição
    seguida = [_m("ia", "Você trabalha de carteira assinada hoje?"), _m("ia", "Você trabalha de carteira assinada hoje?")]
    assert "pergunta_repetida" not in pl.defeitos_da_conversa(seguida)
    # pergunta curta ("certo?") não conta
    assert pl.defeitos_da_conversa([_m("ia", "Tudo certo?"), _m("lead", "sim"), _m("ia", "Tudo certo?")]) == {}


def test_acha_fala_de_robo_acento_baloes_e_envio():
    achados = pl.defeitos_da_conversa(
        [_m("lead", "meu nome é Ana"), _m("ia", "**Ana**, qual a sua idade?"), _m("ia", "São rE1pidas as etapas")]
        + [_m("ia", f"parte {i}") for i in range(5)] + [_m("ia", "", "falhou")])
    assert {"fala_de_robo", "acento_quebrado", "baloes_demais", "envio_falhou"} <= set(achados)
    # 09/12 (dono): abrir com "Certo"/"Entendi" não é erro; fecho de telemarketing e Markdown são
    assert pl.defeitos_da_conversa([_m("ia", "Certo, Ana. Qual a sua cidade?")]) == {}
    assert pl.defeitos_da_conversa([_m("ia", "Fico à disposição! Posso ajudar em algo mais?")]).keys() == {"fala_de_robo"}
    # confirmação e "Fico à disposição" na despedida não são erro (dono, 09/12)
    assert pl.defeitos_da_conversa([_m("ia", "Só pra confirmar, você conseguiu assinar o contrato?")]) == {}
    assert pl.defeitos_da_conversa([_m("ia", "Fico à disposição para quando puder assinar.")]) == {}
    assert pl.defeitos_da_conversa([_m("ia", "**Resumo**: tudo certo")]).keys() == {"fala_de_robo"}
    assert pl.defeitos_da_conversa([_m("ia", "Certamente vamos te ajudar.")]) == {}
    # a mensagem do humano quebra a sequência de balões
    assert "baloes_demais" not in pl.defeitos_da_conversa(
        [_m("ia", "a")] * 3 + [_m("humano", "oi")] + [_m("ia", "b")] * 3)


def test_vitorias_so_com_o_que_melhorou():
    k = {"assinados": 2, "sem_defeito_pct": 80.0, "conversao": 5.0, "custo_por_lead_brl": 0.5}
    antes = {"assinados": 1, "sem_defeito_pct": 60.0, "conversao": 6.0, "custo_por_lead_brl": 0.8}
    textos = [v["texto"] for v in pl.vitorias(k, antes, [], [{"nome": "Fala de robô", "conversas": 1, "antes": 4}])]
    assert any("2 contratos" in t for t in textos)
    assert any("60%" in t and "80%" in t for t in textos)
    assert not any("Conversão" in t for t in textos)                # a conversão caiu: não vira vitória
    assert any("R$ 0,80" in t for t in textos)
    assert any("Fala de robô: 4 → 1" in t for t in textos)


def test_rota_registrada_e_item_no_menu_superadmin():
    main = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.gestao.rotas_placar import api as api_placar" in main
    estrutura = (RAIZ / "painel" / "src" / "componentes" / "Estrutura.tsx").read_text(encoding="utf-8")
    superadmin = estrutura[estrutura.index('titulo: "Superadmin"'):]
    assert '{ para: "/admin/placar"' in superadmin[:1500]
    assert 'path="/admin/placar"' in (RAIZ / "painel" / "src" / "main.tsx").read_text(encoding="utf-8")
    assert "Helena" not in (RAIZ / "painel" / "src" / "telas" / "AdminPlacar.tsx").read_text(encoding="utf-8")


# ------------------------------------------------------------------ com banco
@pg
async def test_placar_conta_conversas_defeitos_custo_e_bloqueia(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(pl.api)
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar A", f"Maria Placar {uuid.uuid4().hex[:6]}", "5531977770001")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    agora = datetime.now(timezone.utc)
    for seg, autor, texto in ((60, "ia", "**Atenção**: você trabalha de carteira assinada hoje?"),
                              (70, "lead", "sim"), (80, "ia", "Você trabalha de carteira assinada hoje?")):
        await pool.execute(
            """insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em, situacao_envio)
               values ($1::uuid, $2::uuid, $3, 'texto', $4, $5, 'enviada')""",
            a["escritorio"], a["lead"], autor, texto, agora - timedelta(minutes=29) + timedelta(seconds=seg))

    r = await pl.calcular_placar(pool, "7d", a["escritorio"])
    k = r["kpis"]
    assert k["leads"] == 1 and k["conversas"] == 1 and k["com_defeito"] == 1 and k["sem_defeito_pct"] == 0.0
    assert k["custo_usd"] == pytest.approx(0.011) and k["custo_por_lead_brl"] > 0
    por = {d["codigo"]: d for d in r["defeitos"]}
    assert por["pergunta_repetida"]["conversas"] == 1 and por["fala_de_robo"]["conversas"] == 1
    assert por["erro_no_turno"]["conversas"] == 1                   # o turno 3 do lead deu erro
    assert por["fala_de_robo"]["exemplos"][0]["escritorio"] == "Placar A"
    # 11/12: o horário da mensagem do defeito vai junto (o popup abre a conversa nela, destacada)
    assert por["fala_de_robo"]["exemplos"][0]["enviada_em"] and por["erro_no_turno"]["exemplos"][0]["enviada_em"]
    assert any(t["tipo"] == "pergunta_ja_respondida" for t in r["travas"])
    assert len(r["semanas"]) == 8 and r["semanas"][-1]["atual"] and r["semanas"][-1]["conversas"] == 1
    assert [e["nome"] for e in r["escritorios"]] == ["Placar A"]
    assert [f["fase"] for f in r["funil"]] == ["sdr", "closer", "contratos", "assinatura", "assinado"]

    assert any(o["nome"] == "Placar A" for o in r["opcoes_escritorios"])

    # 11/12 (migração do Gasparotto): a conversa trazida do n8n (id_externo "n8n:...") não é desta IA e não vira defeito
    await pool.execute("update agentesia_mensagens set id_externo = 'n8n:' || id::text "
                       "where id_lead = $1::uuid and texto ilike '%carteira assinada%'", a["lead"])
    importada = {d["codigo"]: d for d in (await pl.calcular_placar(pool, "7d", a["escritorio"]))["defeitos"]}
    assert importada["pergunta_repetida"]["conversas"] == 0 and importada["fala_de_robo"]["conversas"] == 0
    # 12/12 (Karina): a trazida do Weaver ("weaver:...") também fica fora
    await pool.execute("update agentesia_mensagens set id_externo = 'weaver:' || id::text "
                       "where id_lead = $1::uuid and id_externo like 'n8n:%'", a["lead"])
    do_weaver = {d["codigo"]: d for d in (await pl.calcular_placar(pool, "7d", a["escritorio"]))["defeitos"]}
    assert do_weaver["pergunta_repetida"]["conversas"] == 0 and do_weaver["fala_de_robo"]["conversas"] == 0
    await pool.execute("update agentesia_mensagens set id_externo = null where id_lead = $1::uuid "
                       "and id_externo ~ '^(n8n|weaver):'", a["lead"])

    # o número de suporte da LawChat não conta, mesmo com a IA respondendo
    await pool.execute("update agentesia_contatos set telefone_normalizado = '553140035627' "
                       "where id = (select id_contato from agentesia_leads where id = $1::uuid)", a["lead"])
    fora = await pl.calcular_placar(pool, "hoje", a["escritorio"])
    assert fora["kpis"]["leads"] == 0 and fora["kpis"]["conversas"] == 0 and fora["kpis"]["custo_usd"] == 0
    await pool.execute("update agentesia_contatos set telefone_normalizado = '5531977770001' "
                       "where id = (select id_contato from agentesia_leads where id = $1::uuid)", a["lead"])

    # lead que a IA só atendeu com o filtro de número ligado (turnos em modo teste) não conta
    await pool.execute("update agentesia_turnos set modo = 'teste' where id_lead = $1::uuid", a["lead"])
    vazio = await pl.calcular_placar(pool, "hoje", a["escritorio"])
    assert vazio["kpis"]["leads"] == 0 and vazio["kpis"]["conversas"] == 0 and vazio["kpis"]["custo_usd"] == 0
    # quando o filtro sai e a IA responde em produção, passa a contar
    await pool.execute("update agentesia_turnos set modo = 'producao' where id = $1::uuid", a["t1"])
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"]))["kpis"]["leads"] == 1

    # por produto: o agente sem catálogo cai no código do produto; o filtro prende a tela inteira ao produto
    await pool.execute("update agentesia_agentes set produto = 'auxilio_acidente', situacao = 'ativo' where id = $1::uuid", a["agente"])
    pr = await pl.calcular_placar(pool, "hoje", a["escritorio"])
    nome_prod = await pool.fetchval(f"select {pl.produto_sql('l')} from agentesia_leads l where l.id = $1::uuid", a["lead"])
    assert nome_prod and nome_prod != "Sem produto"
    linha = next(x for x in pr["produtos"] if x["nome"] == nome_prod)
    assert linha["leads"] == 1 and linha["conversas"] == 1 and linha["agentes_no_ar"] == 1 and linha["escritorios"] == 1
    assert nome_prod in pr["opcoes_produtos"]
    [esc_p] = linha["lista_escritorios"]                             # abre no cartão: escritório, agente ligado e números
    assert esc_p["nome"] == "Placar A" and esc_p["leads"] == 1 and esc_p["agentes"][0]["no_ar"] is True
    so = await pl.calcular_placar(pool, "hoje", a["escritorio"], produto=nome_prod)
    assert so["kpis"]["leads"] == 1 and so["kpis"]["conversas"] == 1 and so["kpis"]["custo_usd"] > 0
    outro = await pl.calcular_placar(pool, "hoje", a["escritorio"], produto="BPC O'Teste")
    assert outro["kpis"]["leads"] == 0 and outro["kpis"]["conversas"] == 0 and outro["kpis"]["custo_usd"] == 0

    # por sistema de onde o lead veio (10/12): lead nativo some no filtro "n8n" e volta quando vira importado do n8n
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"], sistema="nativo"))["kpis"]["leads"] == 1
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"], sistema="n8n"))["kpis"]["leads"] == 0
    await pool.execute("""update agentesia_leads set origem = origem || '{"importado_de": "n8n"}'::jsonb where id = $1::uuid""", a["lead"])
    so_n8n = await pl.calcular_placar(pool, "hoje", a["escritorio"], sistema="n8n")
    assert so_n8n["kpis"]["leads"] == 1 and so_n8n["sistema"] == "n8n" and "weaver" in so_n8n["opcoes_sistema"]
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"], sistema="nativo"))["kpis"]["leads"] == 0
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"], sistema="todos"))["kpis"]["leads"] == 1
    # a marca da migração (importado_de e importacao) não faz o lead virar "de anúncio"
    await pool.execute("""update agentesia_leads set origem = origem || '{"importacao": {"cliente_n8n": 17}}'::jsonb
                          where id = $1::uuid""", a["lead"])
    if hasattr(pl, "ORIGENS") and "sem_anuncio" in pl.ORIGENS:
        assert (await pl.calcular_placar(pool, "hoje", a["escritorio"], origem="anuncio", sistema="n8n"))["kpis"]["leads"] == 0
        assert (await pl.calcular_placar(pool, "hoje", a["escritorio"], origem="sem_anuncio", sistema="n8n"))["kpis"]["leads"] == 1
    await pool.execute("update agentesia_leads set origem = origem - 'importacao' where id = $1::uuid", a["lead"])
    await pool.execute("update agentesia_leads set origem = origem - 'importado_de' where id = $1::uuid", a["lead"])

    assert (await cliente.get("/api/admin/placar?periodo=30d")).status_code == 200
    assert (await cliente.get("/api/admin/placar?periodo=xx")).status_code == 400
    assert (await cliente.get("/api/admin/placar?periodo=7d&sistema=n8n")).status_code == 200
    assert (await cliente.get("/api/admin/placar?periodo=7d&sistema=xx")).status_code == 400
    await cliente.post("/api/sair")
    assert (await cliente.get("/api/admin/placar")).status_code in (401, 403)


@pg
async def test_numeros_da_lawchat_nao_contam(ambiente):  # noqa: F811
    """Suporte (31) 4003-5627 e os testes da equipe (31) 9258-3701 e (31) 98693-6492, com ou sem o nono dígito."""
    _cliente, _simulada, _email, banco = ambiente
    from app.gestao.leads_de_teste import NUMEROS_LAWCHAT, _chave
    lista = ", ".join(f"'{n}'" for n in NUMEROS_LAWCHAT)
    for tel, fora in (("553140035627", True), ("5531992583701", True), ("553192583701", True),
                      ("5531986936492", True), ("553186936492", True), ("31986936492", True),
                      ("5531977770002", False), ("5521986936492", False)):
        achou = await banco._pool.fetchval(f"select {_chave('$1::text')} in ({lista})", tel)
        assert achou is fora, tel


def test_resolvido_nao_vira_vitoria_falsa():
    """Pedido do dono (09/12): marcar defeitos como resolvidos tira da contagem em aberto, mas a vitória compara o que
    aconteceu de fato ("todas"), não o que sobrou em aberto."""
    k = {"assinados": 0, "sem_defeito_pct": None, "conversao": None, "custo_por_lead_brl": None}
    defeitos = [{"nome": "Pergunta repetida", "conversas": 0, "resolvidos": 5, "todas": 5, "antes": 5}]
    textos = [v["texto"] for v in pl.vitorias(k, dict(k), [], defeitos)]
    assert not any("Pergunta repetida" in t for t in textos)


def test_rota_de_resolver_registrada():
    rotas = {(r.path, tuple(sorted(r.methods))) for r in pl.api.routes}
    assert ("/api/admin/placar/defeitos/resolver", ("POST",)) in rotas
    assert pl.TIPO_RESOLVIDO == "defeito_resolvido"


def test_repetir_depois_de_oi_ou_de_pergunta_do_lead_nao_e_defeito():
    from app.gestao.rotas_placar import defeitos_da_conversa
    p = "Em que mês e ano aconteceu o acidente? Pode ser aproximado."
    msgs = [{"autor": "ia", "texto": p}, {"autor": "lead", "texto": "Oi"}, {"autor": "ia", "texto": p},
            {"autor": "lead", "texto": "Onde fica o escritório de vocês?"}, {"autor": "ia", "texto": p}]
    assert "pergunta_repetida" not in defeitos_da_conversa(msgs)
    msgs += [{"autor": "lead", "texto": "foi em 2018"}, {"autor": "ia", "texto": p}]
    assert "pergunta_repetida" in defeitos_da_conversa(msgs)


def test_retomadas_horas_depois_nao_viram_rajada():
    from datetime import datetime, timedelta, timezone
    from app.gestao.rotas_placar import defeitos_da_conversa
    t0 = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    msgs = [{"autor": "ia", "texto": f"m{i}", "enviada_em": t0 + timedelta(minutes=i)} for i in range(3)]
    msgs += [{"autor": "ia", "texto": f"f{i}", "enviada_em": t0 + timedelta(hours=2, minutes=i)} for i in range(3)]
    assert "baloes_demais" not in defeitos_da_conversa(msgs)
    rajada = [{"autor": "ia", "texto": f"r{i}", "enviada_em": t0 + timedelta(minutes=i)} for i in range(6)]
    assert "baloes_demais" in defeitos_da_conversa(rajada)


def test_performance_dos_escritorios_registrada_e_com_botao_no_placar():
    """12/12 (dono): Placar da IA › Performance dos escritórios (rota, tela e o botão no Placar)."""
    main = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.gestao.rotas_placar_escritorios import api as api_placar_esc" in main
    assert 'path="/admin/placar/escritorios"' in (RAIZ / "painel" / "src" / "main.tsx").read_text(encoding="utf-8")
    assert 'to="/admin/placar/escritorios"' in (RAIZ / "painel" / "src" / "telas" / "AdminPlacar.tsx").read_text(encoding="utf-8")
    assert "Helena" not in (RAIZ / "painel" / "src" / "telas" / "AdminPlacarEscritorios.tsx").read_text(encoding="utf-8")


@pg
async def test_performance_dos_escritorios_conta_por_periodo_e_nivel(ambiente):  # noqa: F811
    from app.gestao import rotas_placar_escritorios as pe
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Escritório Perf", f"Maria Perf {uuid.uuid4().hex[:6]}", "5531977770031")

    r = await pe.calcular(pool)
    e = next(x for x in r["escritorios"] if x["id"] == a["escritorio"])
    assert set(e["periodos"]) == {"hoje", "ontem", "3d", "7d", "30d", "total"}
    p = e["periodos"]["7d"]
    assert p["leads"] == 1 and sum(p["etapas"].values()) == 1 and p["etapas"]["sdr"] == 1
    assert p["assinados"] == 0 and p["parados_sdr_pct"] == 100.0 and p["diagnostico"]
    assert e["nivel"] == 0                                  # agente em teste, nada no ar: em implantação
    assert [x["codigo"] for x in r["etapas"]] == ["sdr", "closer", "confeccao", "assinatura", "assinado", "desq"]

    await pool.execute("update agentesia_agentes set modo = 'producao', situacao = 'ativo' where id = $1::uuid", a["agente"])
    e = next(x for x in (await pe.calcular(pool))["escritorios"] if x["id"] == a["escritorio"])
    assert e["nivel"] == 3 and e["nivel_motivo"] == "Nenhum contrato em 30 dias"


def test_foto_do_escritorio_vem_do_whatsapp_do_numero_com_agente():
    from app.gestao.rotas_placar_escritorios import _foto_do_canal
    canais = [{"id": "a", "ativo": True, "foto": "https://pps.whatsapp.net/a.jpg"},
              {"id": "b", "ativo": True, "foto": "https://pps.whatsapp.net/b.jpg"},
              {"id": "c", "ativo": False, "foto": "https://pps.whatsapp.net/c.jpg"},
              {"id": "d", "ativo": True, "foto": "http://inseguro/d.jpg"}]
    assert _foto_do_canal(canais, {"b"}) == "https://pps.whatsapp.net/b.jpg"
    assert _foto_do_canal(canais, set()) == "https://pps.whatsapp.net/a.jpg"
    assert _foto_do_canal(canais[2:], {"c"}) is None
    assert _foto_do_canal([], set()) is None
    # a LawChat manda uma imagem padrão quando o número não tem foto: conta como sem foto (a tela mostra as iniciais)
    assert _foto_do_canal([{"id": "a", "ativo": True, "foto": "https://cdn.flw.chat/static/whatsapp-mini.png"}], {"a"}) is None


@pg
async def test_contrato_conta_no_dia_da_assinatura(ambiente):  # noqa: F811
    """14/12 (dono): "o contrato assinado no dia conta no dia". Lead que entrou há 10 dias e assinou hoje conta em
    "hoje" (cartão e lista); não conta nos 10 dias atrás, quando só entrou."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Assinatura", f"Joana Assina {uuid.uuid4().hex[:6]}", "5531977770031")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    antes = datetime.now(timezone.utc) - timedelta(days=10)
    await pool.execute("update agentesia_leads set criado_em = $2 where id = $1::uuid", a["lead"], antes)
    await pool.execute("update agentesia_turnos set iniciado_em = $2 where id_lead = $1::uuid", a["lead"], antes)
    await pool.execute(
        """insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao, assinado_em)
           values ($1::uuid, $2::uuid, 1, '{}'::jsonb, 'h', 'assinado', now())""", a["escritorio"], a["lead"])
    hoje = await pl.calcular_placar(pool, "hoje", a["escritorio"])
    assert hoje["kpis"]["leads"] == 0 and hoje["kpis"]["assinados"] == 1
    assert next(e for e in hoje["escritorios"] if e["id"] == a["escritorio"])["assinados"] == 1
    lista = await pl.listar_contratos(pool, "hoje", a["escritorio"], pl._filtro_produto(None))
    assert [c["id"] for c in lista] == [a["lead"]]
    # Nos 30 dias o lead entra (pela entrada) e o contrato também (pela assinatura): conta uma vez só.
    trinta = await pl.calcular_placar(pool, "30d", a["escritorio"])
    assert trinta["kpis"]["leads"] == 1 and trinta["kpis"]["assinados"] == 1


@pg
async def test_card_de_lead_migrado_parado_nao_conta_no_dia_da_migracao(ambiente):  # noqa: F811
    """16/12 (dono: Hugo com 5 contratos "hoje" que eram de março a junho): a leitura dos cards logo após a migração
    gravou "contrato assinado" em leads que não conversam há meses. Sem conversa depois da importação, o movimento
    conta na data da última mensagem; com conversa nova depois dela, conta no dia em que aconteceu."""
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Migrado", f"Lia Migrada {uuid.uuid4().hex[:6]}", "5531977770032")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    meses = datetime.now(timezone.utc) - timedelta(days=120)
    importado = datetime.now(timezone.utc) - timedelta(hours=1)
    await pool.execute("update agentesia_leads set criado_em = $2, origem = coalesce(origem, '{}'::jsonb) || "
                       "jsonb_build_object('importacao', jsonb_build_object('em', $3::text)) where id = $1::uuid",
                       a["lead"], meses, importado.isoformat())
    await pool.execute("update agentesia_turnos set iniciado_em = $2 where id_lead = $1::uuid", a["lead"], meses)
    await pool.execute("update agentesia_mensagens set enviada_em = $2, registrada_em = $2 where id_lead = $1::uuid",
                       a["lead"], meses)
    await pool.execute("""insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_para, origem, criado_em)
                          values ($1::uuid, $2::uuid, 'contrato_assinado', 'equipe_crm', now())""",
                       a["escritorio"], a["lead"])
    hoje = await pl.calcular_placar(pool, "hoje", a["escritorio"])
    assert hoje["kpis"]["assinados"] == 0
    assert await pl.listar_contratos(pool, "hoje", a["escritorio"], pl._filtro_produto(None)) == []
    # o lead voltou a conversar depois da migração: o movimento do card é de hoje
    await pool.execute("update agentesia_mensagens set enviada_em = now() where id = (select id from "
                       "agentesia_mensagens where id_lead = $1::uuid order by registrada_em desc limit 1)", a["lead"])
    lista = await pl.listar_contratos(pool, "hoje", a["escritorio"], pl._filtro_produto(None))
    assert [c["id"] for c in lista] == [a["lead"]]


def test_pergunta_repetida_nao_confunde_dados_diferentes():
    """15/12 (Elson): pedir o nome e depois o CPF no mesmo molde de frase não é pergunta repetida."""
    from app.gestao.rotas_placar import _mesma_pergunta, _pergunta
    nome = _pergunta("Agora me passa o seu nome completo (de quem vai assinar como responsável), por favor?")
    cpf = _pergunta("Agora me passa o seu CPF (de quem vai assinar como responsável), por favor?")
    assert not _mesma_pergunta(nome, cpf)
    assert _mesma_pergunta(_pergunta("Em que mês e ano aconteceu o acidente?"),
                           _pergunta("Me conta: em que mês e ano aconteceu o acidente?"))
