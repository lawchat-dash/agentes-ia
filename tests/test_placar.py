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
    k = {"assinados": 2, "sem_erro_pct": 80.0, "conversao": 5.0, "custo_por_lead_brl": 0.5}
    antes = {"assinados": 1, "sem_erro_pct": 60.0, "conversao": 6.0, "custo_por_lead_brl": 0.8}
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
    assert k["leads"] == 1 and k["conversas"] == 1 and k["com_defeito"] == 1
    assert k["lidas"] == 0 and k["sem_erro_pct"] is None           # ninguém auditou: não inventa nota (20/12)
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
    assert [f["fase"] for f in r["funil"]] == ["sdr", "closer", "contratos", "assinatura", "assinado", "desqualificado"]
    assert sum(f["agora"] for f in r["funil"]) == k["leads"]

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
    k = {"assinados": 0, "sem_erro_pct": None, "conversao": None, "custo_por_lead_brl": None}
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


# ------------------------------------------------------------------ 18/12 (dono: Placar carregando sem fim, contratos e funil)
def _linha(criado, *, nivel=1, assinado=None, desq=False, fase="sdr", analise=False, n2=None, n3=None, n4=None):
    return {"id": uuid.uuid4().hex, "esc": "e", "produto": "P", "anuncio": False, "sistema_de": "", "equipe_entrou": False,
            "contrato_ia": False, "criado_em": criado, "nivel": nivel, "assinado_em": assinado, "desq": desq,
            "desq_em": criado if desq else None, "nao_assinou": False, "fase_atual": fase, "analise": analise, "em_n2": n2, "em_n3": n3, "em_n4": n4,
            "nome": "Lead", "equipe_em": None, "fase_entrada": None}


def _base(linhas, analise=None, erros=(), auditadas=None, escritorios=("e",)):
    from app.gestao.placar_base import BasePlacar
    b = BasePlacar()
    b.leads = {r["id"]: r for r in linhas}
    b.analise = {i: {"ia_em": [], "lead_em": [], "resp_em": [], "abertura": "", "equipe_ult": None, "ocorrencias": [], "erros": [], **a}
                 for i, a in (analise or {}).items()}
    b.erros, b.auditadas = list(erros), auditadas or {}
    b.escritorios = [{"id": e, "nome": f"Esc {e}", "tem_agente": True} for e in escritorios]
    b.agentes = [{"esc": e, "nome": "P", "agente": "Ana", "modo": "producao", "visual": None} for e in escritorios]
    b.pronto, b.versao = True, 1
    return b


AGORA = datetime(2026, 12, 18, 15, 0, tzinfo=pl._BRASILIA)            # sexta


def _cenario():
    """7 dias: 4 leads novos (um em cada ponto) e 2 antigos: um com link mandado agora, outro que assinou agora."""
    h = lambda n: AGORA - timedelta(hours=n)  # noqa: E731
    velho = AGORA - timedelta(days=30)
    return [_linha(h(30), nivel=5, assinado=h(2), fase="assinado", n2=h(20), n3=h(10), n4=h(5)),
            _linha(h(50), nivel=4, fase="assinatura", n2=h(20), n3=h(10), n4=h(5)),
            _linha(h(50), nivel=2, fase="closer", n2=h(20)), _linha(h(70), nivel=1, desq=True),
            _linha(velho, nivel=4, fase="assinatura", n2=velho, n3=velho, n4=h(3)),
            _linha(velho, nivel=5, assinado=h(1), fase="assinado", n2=velho, n3=velho, n4=velho)]


def test_funil_soma_o_total_de_leads_em_todas_as_visoes():
    """20/12 (dono: "se eu somar tudo aqui dá 36 mil leads, não 4.700"): cada lead está em uma etapa só."""
    b = _base(_cenario())
    for visao, total in (("tudo", 4), ("criados", 4), ("atualizados", 6), ("conversou", 0)):
        r = pl.calcular_da_base(b, "7d", None, AGORA, visao=visao)
        assert r["kpis"]["leads"] == total == sum(e["agora"] for e in r["funil"]), visao
    assert {e["fase"]: e["agora"] for e in pl.calcular_da_base(b, "7d", None, AGORA)["funil"]} == {
        "sdr": 0, "closer": 1, "contratos": 0, "assinatura": 1, "assinado": 1, "desqualificado": 1}


def test_contrato_conta_no_dia_e_criados_so_os_que_entraram():
    """O lead de terça que assina na sexta conta na sexta ("tudo"); em "criados" só conta contrato de quem entrou no período."""
    b = _base(_cenario())
    k = pl.calcular_da_base(b, "7d", None, AGORA)["kpis"]
    assert (k["assinados"], k["assinados_antes"], k["conversao"]) == (2, 1, 50.0)
    assert (k["gerados"], k["gerados_assinados"], k["desqualificados"]) == (3, 1, 1)
    assert (k["avancaram"], k["eficiencia"]) == (3, 75.0)                      # saíram do SDR e não foram desqualificados
    k = pl.calcular_da_base(b, "7d", None, AGORA, visao="criados")["kpis"]
    assert (k["assinados"], k["gerados"], k["conversao"]) == (1, 2, 25.0)
    hoje = pl.calcular_da_base(b, "hoje", None, AGORA)["kpis"]
    assert (hoje["leads"], hoje["assinados"], hoje["assinados_antes"], hoje["conversao"]) == (0, 2, 2, None)
    assert [c["id"] for c in pl.contratos_da_base(b, "7d", None, None, None, "todos", None, AGORA, "criados")] == [
        r["id"] for r in b.leads.values() if r["assinado_em"] and r["criado_em"] > AGORA - timedelta(days=7)]


def test_periodo_de_um_dia_ou_intervalo_e_comparacao_com_os_mesmos_dias():
    from app.gestao import placar_calculo as calc
    ini, fim = calc.limites("2026-12-18", AGORA)
    assert (ini.isoformat(), (fim - ini).days) == ("2026-12-18T00:00:00-03:00", 1)
    ini, fim = calc.limites("2026-12-15..2026-12-18", AGORA)
    assert (ini.day, fim.day) == (15, 19) and calc.nome_do_periodo("2026-12-15..2026-12-18") == "15/12 a 18/12"
    for ruim in ("2026-13-01", "2026-12-18..2026-12-15", "18/12/2026", "2026-12-18;", "8d", "", "2020-01-01..2026-01-01"):
        assert not calc.periodo_valido(ruim), ruim
    # sexta às 15h: 3 dias compara com quarta a sexta da semana passada, até as 15h (não com domingo a terça inteiros)
    ini, fim, _volta, nome = calc.comparar_com("3d", AGORA)
    assert ini.weekday() == 2 and fim == AGORA - timedelta(days=7) and nome == "mesmos dias da semana passada"
    assert calc.comparar_com("total", AGORA) is None
    assert calc.comparar_com("30d", AGORA)[3] == "30 dias anteriores"


def test_comparacao_ve_o_grupo_antigo_como_ele_estava():
    """Quem entrou há 8 dias e só assinou ontem não pode contar como assinado na semana passada, em "criados"."""
    b = _base([_linha(AGORA - timedelta(days=8), nivel=5, assinado=AGORA - timedelta(days=1), fase="assinado")])
    r = pl.calcular_da_base(b, "7d", None, AGORA, visao="criados")
    assert r["anterior"]["leads"] == 1 and r["anterior"]["assinados"] == 0


def test_so_a_primeira_mensagem_por_escritorio_e_filtros():
    """20/12 (dono: "571 de 1.457 mandaram só a primeira mensagem, e de qual escritório?")."""
    from app.gestao import placar_base as pb
    h = lambda n: AGORA - timedelta(hours=n)  # noqa: E731
    m = lambda autor, n, texto="x": {"autor": autor, "texto": texto, "enviada_em": h(n)}  # noqa: E731
    # dois balões seguidos são uma resposta só; a mensagem antes da IA não é resposta
    r = pb.resumo_da_conversa([m("lead", 9, " Oi,\n quero saber "), m("ia", 8), m("lead", 7), m("lead", 6.9), m("ia", 6), m("lead", 5)])
    assert (r["resp_em"], r["abertura"], len(r["ia_em"])) == ([h(7), h(5)], "Oi, quero saber", 2)
    assert pb.resumo_da_conversa([m("lead", 9), m("lead", 8), m("ia", 7), m("ia", 5)])["resp_em"] == []
    linhas = [{**_linha(h(40)), "esc": e, "nome": "Lia"} for e in ("a", "a", "a", "b")] + [{**_linha(h(3)), "esc": "b", "nome": "Rui"}]
    resp = [0, 2, 5, 0, 0]
    b = _base(linhas, {l["id"]: {"ia_em": [l["criado_em"] + timedelta(minutes=1)], "lead_em": [l["criado_em"]], "abertura": "Olá",
                                "resp_em": [l["criado_em"] + timedelta(hours=1 + i / 10) for i in range(n)]}
                       for l, n in zip(linhas, resp)}, escritorios=("a", "b"))
    j = pl.primeira_mensagem(b, "7d", None, agora=AGORA)
    assert (j["leads"], j["so_primeira"], j["ate_tres"], j["seguiram"], j["no_prazo"], j["so_primeira_pct"]) == (5, 3, 1, 1, 1, 60.0)
    assert [(e["id"], e["so_primeira"], e["so_primeira_pct"]) for e in j["escritorios"]] == [("b", 2, 100.0), ("a", 1, 33.3)]
    assert j["chegadas"] == [{"texto": "Olá", "leads": 5, "so_primeira": 3, "pct": 60.0}] and j["lista_total"] == 4
    assert pl.primeira_mensagem(b, "7d", "a", agora=AGORA)["leads"] == 3
    assert pl.primeira_mensagem(b, "2026-12-18", None, agora=AGORA)["leads"] == 1
    k = pl.calcular_da_base(b, "7d", None, AGORA)["kpis"]
    assert (k["so_primeira"], k["atendidos"]) == (3, 5)                        # o cartão e a janela dizem o mesmo
    k = pl.calcular_da_base(b, "7d", None, AGORA, visao="atualizados")["kpis"]
    assert k["atendidos"] == pl.primeira_mensagem(b, "7d", None, agora=AGORA, visao="atualizados")["leads"] == 0
    # importado do fluxo antigo conversou com o outro robô: não é "só a 1ª mensagem"
    linhas[3]["sistema_de"] = "n8n"
    b.versao += 1
    assert pl.primeira_mensagem(b, "7d", "b", agora=AGORA)["leads"] == 1
    assert pl.calcular_da_base(b, "7d", "b", AGORA)["kpis"]["so_primeira"] == 1


def test_grupo_antigo_respondeu_so_o_que_ja_tinha_respondido():
    """O grupo da semana passada teve 7 dias a mais para responder: na comparação vale só o que ele tinha até a mesma hora."""
    velho = AGORA - timedelta(days=7, hours=1)
    l = _linha(velho)
    b = _base([l], {l["id"]: {"ia_em": [velho], "lead_em": [velho, velho + timedelta(hours=4)], "resp_em": [velho + timedelta(hours=4)]}})
    assert pl.calcular_da_base(b, "hoje", None, AGORA)["anterior"]["so_primeira"] == 1


def test_alerta_so_com_quem_ja_teve_24h_e_nao_assinou_sai_da_espera():
    novos = [{**_linha(AGORA - timedelta(minutes=30)), "nome": "x"} for _ in range(12)]
    b = _base(novos, {l["id"]: {"ia_em": [l["criado_em"]]} for l in novos})
    assert pl.calcular_da_base(b, "hoje", None, AGORA)["alertas"] == []
    velhos = [{**_linha(AGORA - timedelta(hours=40)), "nome": "x"} for _ in range(12)]
    b = _base(velhos, {l["id"]: {"ia_em": [l["criado_em"]]} for l in velhos})
    assert pl.calcular_da_base(b, "3d", None, AGORA)["alertas"][0]["tipo"] == "primeira"
    l = {**_linha(AGORA - timedelta(hours=40), nivel=4, n2=AGORA - timedelta(hours=9), n4=AGORA - timedelta(hours=8)), "nao_assinou": True}
    b = _base([l])
    r = pl.calcular_da_base(b, "7d", None, AGORA)
    assert r["kpis"]["avancaram"] == 0 and {e["fase"]: e["agora"] for e in r["funil"]}["nao_assinou"] == 1
    assert (pl.assinaturas(b, "7d", None, agora=AGORA)["esperando"], pl.assinaturas(b, "7d", None, agora=AGORA)["desistiram"]) == (0, 1)


def test_gerados_contra_assinados_e_alerta_do_escritorio():
    """20/12 (dono: "muito escritório gerando contrato e sem assinatura, deixa eu falar com esse cliente")."""
    h = lambda n: AGORA - timedelta(hours=n)  # noqa: E731
    linhas = [{**_linha(h(80), nivel=4, fase="assinatura", n2=h(79), n3=h(78), n4=h(77)), "nome": f"L{i}"} for i in range(4)]
    linhas.append({**_linha(h(80), nivel=5, assinado=h(2), fase="assinado", n2=h(79), n3=h(78), n4=h(77)), "nome": "Ok"})
    b = _base(linhas)
    j = pl.assinaturas(b, "7d", None, agora=AGORA)
    assert (j["gerados"], j["assinados"], j["esperando"], j["taxa"]) == (5, 1, 4, 20.0) and j["escritorios"][0]["mais_antigo"] == 3
    [a] = pl.calcular_da_base(b, "7d", None, AGORA)["alertas"]
    assert a["tipo"] == "assinatura" and a["texto"] == "5 contratos gerados e 1 assinado: 4 sem assinatura." and a["abrir"] == "assinaturas"
    b.agentes = []                                                             # agente parado: não é assunto para o escritório
    assert pl.calcular_da_base(b, "7d", None, AGORA)["alertas"] == []


def test_sem_erro_vem_da_auditoria_e_o_leve_nao_derruba():
    from app.gestao import placar_base as pb
    linhas = [{**_linha(AGORA - timedelta(hours=30)), "nome": "Ana"} for _ in range(4)]
    b = _base(linhas, {l["id"]: {"ia_em": [AGORA - timedelta(hours=29)]} for l in linhas})
    def evento(i, tipo, lead, **d):
        return {"id": str(i), "tipo": tipo, "lead": lead["id"], "esc": "e", "resolvido": False, "detalhe": d}
    quando = (AGORA - timedelta(hours=29)).strftime("%Y-%m-%d %H:%M")
    lidas = [evento(i, pb.TIPO_CONVERSA_AUDITADA, l, de="2026-12-13", ate="2026-12-17", por_que_parou="lead_sumiu_no_meio") for i, l in enumerate(linhas[:3])]
    erros = [evento(10, pb.TIPO_ERRO_AUDITADO, linhas[0], quando=quando, causa="Nome trocado", gravidade="grave", por_que="x"),
             evento(11, pb.TIPO_ERRO_AUDITADO, linhas[1], quando=quando, causa="Nome trocado", gravidade="leve", por_que="x")]
    b.erros, b.auditadas = pb._auditoria(lidas + erros)
    r = pl.calcular_da_base(b, "7d", None, AGORA)
    assert (r["kpis"]["lidas"], r["kpis"]["com_erro"], r["kpis"]["sem_erro_pct"]) == (3, 1, 66.7)
    assert r["erros"]["causas"][0] == {"causa": "Nome trocado", "erros": 2, "graves": 1, "perdeu": 0, "abertos": 2, "leads": 2}
    assert r["erros"]["por_que_parou"][0]["n"] == 3
    j = pl.erros_da_ia(b, "7d", None, agora=AGORA)
    assert j["lista_total"] == 2 and j["lista"][0]["nome"] == "Ana"
    assert pl.calcular_da_base(b, "hoje", None, AGORA)["kpis"]["sem_erro_pct"] is None    # hoje ninguém auditou


def test_retrato_da_base_volta_igual():
    """20/12: a base guardada reabre igual (o Placar não fica em "Preparando" a cada versão nova)."""
    from app.gestao import placar_base as pb
    r = {**dict.fromkeys(pb.CAMPOS), **_linha(AGORA, nivel=2, n2=AGORA), "nome": "Zé", "prim_toque": AGORA}
    b = _base([pb.Linha(r)], {r["id"]: {"ia_em": [AGORA], "lead_em": [AGORA], "resp_em": [AGORA], "ocorrencias": [("fala_de_robo", AGORA, "oi")]}})
    b.custo, b.atualizado_em = {("e", r["id"], "2026-12-18"): (0.1, 20)}, AGORA
    n = pb.desempacotar(pb.empacotar(b))
    assert {c: n.leads[r["id"]][c] for c in pb.CAMPOS} == {c: r[c] for c in pb.CAMPOS}
    assert n.analise[r["id"]] == b.analise[r["id"]] and n.custo == b.custo and n.atualizado_em == AGORA


def test_registrar_auditoria_confere_o_arquivo():
    import scripts.registrar_auditoria as ra
    lead = str(uuid.uuid4())
    ok = {"de": "2026-12-13", "ate": "2026-12-19", "lidas": [{"id": lead, "por_que_parou": "erro_da_ia", "nota": "n"}],
          "erros": [{"id": lead, "quando": "2026-12-18 21:56", "causa": "Nome trocado", "gravidade": "grave", "por_que": "p"}]}
    assert ra.conferir(ok) == [] and [x[1] for x in ra.linhas(ok)] == ["erro_auditado", "conversa_auditada"]
    assert ra.conferir({**ok, "erros": [{"id": lead, "quando": "ontem", "causa": "c", "gravidade": "grave", "por_que": "p"}]})
    assert ra.conferir({**ok, "erros": [{**ok["erros"][0], "gravidade": "alta"}]}) and ra.conferir({"de": "x"})
    assert ra.conferir({**ok, "lidas": []}) == ["erro 0: o lead não está em 'lidas'"]


def test_link_da_equipe_acha_o_assinante():
    from app.contrato.links_da_equipe import links
    t = "3b6905b8-e173-4048-ac6f-52532b25dd57"
    assert links([f"Assine: https://app.zapsign.com.br/verificar/{t}?x=1", f"https://app.zapsign.com.br/verificar/{t.upper()}", None]) == [t]
    assert links(["https://app.zapsign.com.br/verificar/doc/" + t]) == []


@pg
async def test_ja_assinei_so_conta_com_o_card_em_assinatura(ambiente):  # noqa: F811
    """18/12 (dono: "dados reais de fato"): o lead dizer "já assinei" com o card ainda no Closer não é contrato; com o
    card em Assinatura (link mandado) conta. E o card que já estava assinado antes da migração conta na data dele."""
    from tests.test_relatorios import _card
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Já Assinei", f"Rui Assina {uuid.uuid4().hex[:6]}", "5531977770041")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em, situacao_envio)
                          values ($1::uuid, $2::uuid, 'lead', 'texto', 'Já assinei', now() - interval '5 minutes', 'enviada')""",
                       a["escritorio"], a["lead"])
    card = f"c-{uuid.uuid4().hex[:8]}"
    await _card(pool, a["escritorio"], card, "closer", id_lead=a["lead"])
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"]))["kpis"]["assinados"] == 0
    await pool.execute("update agentesia_crm_espelho set fase = 'assinatura', etapa_titulo = 'assinatura' "
                       "where id_card_helena = $1", card)
    r = await pl.calcular_placar(pool, "hoje", a["escritorio"])
    assert r["kpis"]["assinados"] == 1
    # card que já estava em "assinado" desde março: a leitura da migração grava o histórico hoje, mas conta em março
    await pool.execute("update agentesia_crm_espelho set fase = 'assinado', etapa_titulo = 'assinado', "
                       "atualizado_em_helena = now() - interval '270 days' where id_card_helena = $1", card)
    await pool.execute("delete from agentesia_mensagens where id_lead = $1::uuid and texto = 'Já assinei'", a["lead"])
    await pool.execute("""insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_para, origem, criado_em)
                          values ($1::uuid, $2::uuid, 'contrato_assinado', 'importacao_n8n', now())""",
                       a["escritorio"], a["lead"])
    assert (await pl.calcular_placar(pool, "hoje", a["escritorio"]))["kpis"]["assinados"] == 0
    assert (await pl.calcular_placar(pool, "total", a["escritorio"]))["kpis"]["assinados"] == 1


@pg
async def test_base_em_memoria_atualiza_so_o_que_mexeu_e_rota_espera_a_1a_leitura(ambiente, monkeypatch):  # noqa: F811
    """18/12: o Placar sai de uma base em memória lida em lotes; a cada ciclo só os leads que mexeram são relidos."""
    from app.gestao import placar_base as pb
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(pl.api)
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Base", f"Ana Base {uuid.uuid4().hex[:6]}", "5531977770042")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    b = await pb.BasePlacar().carregar(pool)
    assert a["lead"] in b.leads and b.pronto
    assert pl.calcular_da_base(b, "hoje", a["escritorio"])["kpis"]["assinados"] == 0
    await pool.execute(
        """insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao, assinado_em)
           values ($1::uuid, $2::uuid, 1, '{}'::jsonb, 'h', 'assinado', now())""", a["escritorio"], a["lead"])
    assert await b.atualizar(pool) >= 1
    r = pl.calcular_da_base(b, "hoje", a["escritorio"])
    assert r["kpis"]["assinados"] == 1
    [c] = pl.contratos_da_base(b, "hoje", a["escritorio"], None, None, "todos", None)
    assert c["id"] == a["lead"] and c["motivo"] == "contrato_ia"
    # lead que vira de teste (número da LawChat) sai da base na próxima leitura
    await pool.execute("update agentesia_contatos set telefone_normalizado = '553140035627' "
                       "where id = (select id_contato from agentesia_leads where id = $1::uuid)", a["lead"])
    await pool.execute("update agentesia_leads set atualizado_em = now() where id = $1::uuid", a["lead"])
    await b.atualizar(pool)
    assert a["lead"] not in b.leads
    # a rota responde "preparando" enquanto a base do processo não terminou a 1ª leitura
    monkeypatch.setattr(pb, "_BASE", pb.BasePlacar())
    monkeypatch.setattr(pb, "iniciar", lambda _pool: None)       # sem o laço de fundo no teste
    resp = (await cliente.get("/api/admin/placar?periodo=7d")).json()
    assert resp == {"preparando": True, "progresso": "começando"}


@pg
async def test_performance_dos_escritorios_pela_base_bate_com_a_consulta(ambiente):  # noqa: F811
    """18/12: com a base do Placar pronta, a Performance dos escritórios sai dela (sem rodar a regra nos 45 mil leads)
    e dá os mesmos números da consulta."""
    from app.gestao import placar_base as pb
    from app.gestao import rotas_placar_escritorios as pe
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Escritório Base", f"Lia Base {uuid.uuid4().hex[:6]}", "5531977770043")
    await pool.execute("update agentesia_agentes set modo = 'producao', situacao = 'ativo' where id = $1::uuid", a["agente"])
    await pool.execute(
        """insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao, assinado_em)
           values ($1::uuid, $2::uuid, 1, '{}'::jsonb, 'h', 'assinado', now())""", a["escritorio"], a["lead"])
    pela_consulta = await pe.calcular(pool)
    pela_base = await pe.calcular(pool, base=await pb.BasePlacar().carregar(pool))
    c = next(x for x in pela_consulta["escritorios"] if x["id"] == a["escritorio"])
    b = next(x for x in pela_base["escritorios"] if x["id"] == a["escritorio"])
    assert c["periodos"] == b["periodos"] and b["periodos"]["7d"]["assinados"] == 1
    assert [x["id"] for x in pela_consulta["escritorios"]] == [x["id"] for x in pela_base["escritorios"]]


@pg
async def test_contrato_pelo_card_que_foi_para_desqualificado_deixa_de_contar(ambiente):  # noqa: F811
    """18/12 (dono: "Deixa de contar"): card assinado que depois foi para Desqualificado sai da conta; conferido
    "assinou" ou contrato assinado na ZapSign pelo sistema continuam contando."""
    from tests.test_relatorios import _card
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Desqualificou", f"Edu Desq {uuid.uuid4().hex[:6]}", "5531977770044")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    await pool.execute("""insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_para, origem, criado_em)
                          values ($1::uuid, $2::uuid, 'contrato_assinado', 'equipe_crm', now() - interval '3 hours')""",
                       a["escritorio"], a["lead"])
    card = f"c-{uuid.uuid4().hex[:8]}"
    await _card(pool, a["escritorio"], card, "assinado", id_lead=a["lead"])

    async def assinados():
        return (await pl.calcular_placar(pool, "7d", a["escritorio"]))["kpis"]["assinados"]
    assert await assinados() == 1
    await pool.execute("update agentesia_crm_espelho set fase = 'desqualificado' where id_card_helena = $1", card)
    assert await assinados() == 0
    await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                          values ($1::uuid, $2::uuid, 'contrato_conferido', 'info', 'lawchat', 'x', '{"assinou": true}'::jsonb)""",
                       a["escritorio"], a["lead"])
    assert await assinados() == 1
    await pool.execute("delete from agentesia_eventos where id_lead = $1::uuid and tipo = 'contrato_conferido'", a["lead"])
    await pool.execute(
        """insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao, assinado_em)
           values ($1::uuid, $2::uuid, 1, '{}'::jsonb, 'h', 'assinado', now())""", a["escritorio"], a["lead"])
    assert await assinados() == 1


@pg
async def test_conferencia_com_data_reabre_e_auditoria_entra_no_placar(ambiente):  # noqa: F811
    """20/12: conferido "assinou" conta no dia em que a conversa mostra a assinatura; "não assinou" vale até o lead assinar
    depois; a ZapSign confirma ou desfaz o que a auditoria marcou; e a auditoria gravada aparece no Placar sem duplicar."""
    import scripts.registrar_auditoria as ra
    from app.canal.zapsign import Assinante, ErroZapSign
    from app.contrato import links_da_equipe as le
    from tests.test_relatorios import _card
    cliente, _simulada, email_admin, banco = ambiente
    pool = banco._pool
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Conferência", f"Nina Confere {uuid.uuid4().hex[:6]}", "5531977770055")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    ontem = datetime.now(timezone.utc) - timedelta(days=1)

    async def conferiu(detalhe, horas):
        await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, criado_em)
                              values ($1::uuid, $2::uuid, 'contrato_conferido', 'info', 'lawchat', 'x', $3::jsonb, now() - $4::interval)""",
                           a["escritorio"], a["lead"], detalhe, timedelta(hours=horas))
        le._visto_em.clear()

    async def assinados(periodo):
        return (await pl.calcular_placar(pool, periodo, a["escritorio"]))["kpis"]["assinados"]
    await conferiu('{"assinou": true, "assinado_em": "%s"}' % ontem.isoformat(), 0.5)
    assert (await assinados("hoje"), await assinados("ontem")) == (0, 1)
    # "não assinou" tira; o lead assina depois (card em Assinatura e "já assinei"): volta sozinho
    await conferiu('{"assinou": false}', 0.4)
    assert await assinados("7d") == 0
    await _card(pool, a["escritorio"], f"c-{uuid.uuid4().hex[:8]}", "assinatura", id_lead=a["lead"])
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1::uuid, $2::uuid, 'lead', 'texto', 'Já assinei', now())""", a["escritorio"], a["lead"])
    assert await assinados("7d") == 1

    # a auditoria marcou "assinou" lendo a conversa; a ZapSign diz que ninguém assinou: desfaz. Depois assina: conta com a data dela
    await pool.execute("delete from agentesia_mensagens where id_lead = $1::uuid and texto = 'Já assinei'", a["lead"])
    await conferiu('{"assinou": true, "por": "auditoria"}', 0)
    token = str(uuid.uuid4())
    quem = {"status": "new"}

    class ZapSignFalsa:
        def __init__(self, *_a):
            pass

        async def assinante(self, t):
            if t != token:                               # lead de outro teste no mesmo banco
                raise ErroZapSign("nao_encontrado", "x")
            if quem["status"] == "erro":
                raise ErroZapSign("fora_do_ar", "x")
            return Assinante(token=t, nome="Nina", status=quem["status"], telefone=None, link=None,
                             assinou_em=ontem if quem["status"] == "signed" else None)
    segredo = await pool.fetchval("select vault.create_secret('chave-zapsign', $1)", f"zs-{uuid.uuid4().hex[:8]}")
    await pool.execute("""insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, config)
                          values ($1::uuid, 'zapsign', $2, '{}'::jsonb)""", a["escritorio"], segredo)
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1::uuid, $2::uuid, 'humano', 'texto', $3, now() - interval '1 hour')""",
                       a["escritorio"], a["lead"], f"Assine aqui: https://app.zapsign.com.br/verificar/{token}")
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 1 and await assinados("7d") == 0
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 0       # sem novidade: não grava de novo
    quem["status"] = "signed"
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 1 and await assinados("ontem") == 1
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 0       # já conferido: não pergunta de novo
    # a marca de uma pessoa manda: "não assinou" hoje não é desfeito por uma assinatura de ontem, nem "não tem direito"
    await conferiu('{"assinou": false, "por": "%s"}' % uuid.uuid4(), 0)
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 0 and await assinados("7d") == 0
    # confirmar na tela um contrato já datado não muda o dia dele (nem dispara aviso de contrato novo)
    await conferiu('{"assinou": true, "por": "zapsign", "assinado_em": "%s"}' % ontem.isoformat(), 0)
    from app.gestao import rotas_equipe_ia
    cliente._transport.app.include_router(rotas_equipe_ia.api)
    r = await cliente.post("/api/equipe-ia/conferir", json={"id_lead": a["lead"], "assinou": True}, headers={"Origin": "http://teste"})
    if r.status_code == 200:
        assert (await assinados("hoje"), await assinados("ontem")) == (0, 1)
    else:
        raise AssertionError(r.text)
    await conferiu('{"assinou": false, "sem_direito": true, "por": "x"}', 0)
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 0
    # ZapSign fora do ar não desfaz o que a auditoria marcou
    await conferiu('{"assinou": true, "por": "auditoria", "assinado_em": "%s"}' % ontem.isoformat(), 0)
    quem["status"] = "erro"
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 0 and await assinados("ontem") == 1

    # 21/12 (Emerson, Gasparotto): "já assinei" e a ZapSign só mostra o link aberto: não conta; grava uma vez só
    await conferiu('{"assinou": false, "por": "zapsign"}', 0)
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1::uuid, $2::uuid, 'lead', 'texto', 'Oi já assinei', now())""", a["escritorio"], a["lead"])
    assert await assinados("hoje") == 1
    quem["status"] = "link-opened"
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 1 and await assinados("hoje") == 0
    assert await le.conferir(pool, zapsign_por_token=ZapSignFalsa) == 0

    # 27/12: link do TramitaSign mandado pela equipe também é conferido sozinho, uma leitura por escritório
    await conferiu('{"assinou": false, "por": "zapsign"}', 0)
    await pool.execute("delete from agentesia_mensagens where id_lead = $1::uuid and autor in ('lead', 'humano') and texto ~* 'assin'", a["lead"])
    segredo = await pool.fetchval("select vault.create_secret('chave-tramita', $1)", f"ts-{uuid.uuid4().hex[:8]}")
    await pool.execute("""insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, config)
                          values ($1::uuid, 'tramitasign', $2, '{"ativo": true}'::jsonb)""", a["escritorio"], segredo)
    await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                          values ($1::uuid, $2::uuid, 'humano', 'texto', $3, now() - interval '1 hour')""",
                       a["escritorio"], a["lead"], f"Segue o contrato: https://tramitacaointeligente.com.br/assinar/{token}")
    lidas = []

    class TramitaFalsa:
        def __init__(self, *_a):
            pass

        async def assinantes_dos_links(self, codigos):
            lidas.append(codigos)
            st = quem["status"]
            return {token: Assinante(token="s", nome="Nina", status=st, telefone=None, link=None, assinou_em=ontem if st == "signed" else None)} if token in codigos else {}

        async def fechar(self):
            pass
    rodada = {"zapsign_por_token": ZapSignFalsa, "tramita_por_token": TramitaFalsa}
    assert await le.conferir(pool, **rodada) == 0 and await assinados("ontem") == 0          # só abriu o link
    quem["status"] = "signed"
    assert await le.conferir(pool, **rodada) == 1 and await assinados("ontem") == 1
    assert await le.conferir(pool, **rodada) == 0 and lidas[-1] == {token}
    assert await pool.fetchval("""select descricao from agentesia_eventos where id_lead = $1::uuid and tipo = 'contrato_conferido'
                                  order by criado_em desc limit 1""", a["lead"]) == "Contrato da equipe conferido no TramitaSign: assinou."
    await conferiu('{"assinou": true, "por": "zapsign", "assinado_em": "%s"}' % ontem.isoformat(), 0)

    hoje = datetime.now(pl._BRASILIA)
    quando = (await pool.fetchval("select max(enviada_em) from agentesia_mensagens where id_lead = $1::uuid and autor = 'ia'",
                                  a["lead"])).astimezone(pl._BRASILIA)
    dados = {"de": (hoje - timedelta(days=3)).date().isoformat(), "ate": hoje.date().isoformat(),
             "lidas": [{"id": a["lead"], "por_que_parou": "erro_da_ia", "nota": "n"}],
             "erros": [{"id": a["lead"], "quando": quando.strftime("%Y-%m-%d %H:%M"), "causa": "Nome trocado", "gravidade": "media", "por_que": "p"}]}
    async with pool.acquire() as c:
        assert await ra.gravar(c, ra.linhas(dados)) == 2 and await ra.gravar(c, ra.linhas(dados)) == 0
    r = await pl.calcular_placar(pool, "7d", a["escritorio"])
    assert (r["kpis"]["lidas"], r["kpis"]["com_erro"], r["kpis"]["sem_erro_pct"]) == (1, 1, 0.0)


@pg
async def test_janelas_filtros_e_retrato_pela_rota(ambiente, monkeypatch):  # noqa: F811
    from app.gestao import placar_base as pb
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(pl.api)
    pool = banco._pool
    assert (await cliente.get("/api/admin/placar/janela/erros")).status_code in (401, 403)
    await _entrar(cliente, email_admin, "senha-admin-123")
    a = await _semear(cliente, pool, "Placar Janelas", f"Eva Janela {uuid.uuid4().hex[:6]}", "5531977770056")
    await pool.execute("update agentesia_agentes set modo = 'producao' where id = $1::uuid", a["agente"])
    b = await pb.BasePlacar().carregar(pool)
    # o retrato guardado reabre a base sem ler tudo de novo
    await pool.execute((RAIZ / "db" / "migracoes" / "034_agentesia_placar_retrato.sql").read_text(encoding="utf-8"))
    await pb.guardar_retrato(pool, b)
    nova = pb.BasePlacar()
    assert await pb.abrir_retrato(pool, nova) and nova.pronto and a["lead"] in nova.leads
    monkeypatch.setattr(pb, "_BASE", nova)
    monkeypatch.setattr(pb, "iniciar", lambda _pool: None)
    pl._CACHE.clear()
    pl._precalculado_em[0] = float("-inf")
    await pl.precalcular(nova)
    assert ("7d", None, None, None, "todos", None, "criados") in pl._CACHE
    for url in ("/api/admin/placar?periodo=2026-12-18", "/api/admin/placar?periodo=7d&visao=conversou",
                f"/api/admin/placar?periodo=7d&escritorio={a['escritorio']}",
                "/api/admin/placar/contratos?periodo=2026-12-01..2026-12-18&visao=criados", "/api/admin/placar/janela/primeira-mensagem?periodo=3d",
                "/api/admin/placar/janela/assinaturas?periodo=30d", "/api/admin/placar/janela/erros?periodo=ontem"):
        r = await cliente.get(url)
        assert r.status_code == 200 and "preparando" not in r.json(), (url, r.text[:200])
    for url in ("/api/admin/placar?periodo=2026-02-31", "/api/admin/placar?periodo=7d&visao=xx", "/api/admin/placar/janela/erros?escritorio=x"):
        assert (await cliente.get(url)).status_code == 400, url
    assert (await cliente.get("/api/admin/placar/janela/outra")).status_code == 404


async def test_atualizar_nao_apaga_o_custo_da_manha():
    """20/12: o início em UTC apagava o dia inteiro de 3 dias atrás e relia só das 21h em diante."""
    from app.gestao import placar_base as pb
    agora = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)

    class Pool:
        async def fetchval(self, *_a):
            return agora

        async def fetch(self, *_a):
            return []
    b = _base([])
    b.atualizado_em = agora
    b.custo = {("e", "l", f"2026-12-{d}"): (1.0, 1) for d in (16, 17, 18, 19)}

    async def nada(_pool):
        return None
    b._ler_fixos = nada
    await b.atualizar(Pool())
    assert sorted(k[2][-2:] for k in b.custo) == ["16", "17"] and pb._BRT


def test_em_qual_pergunta_o_lead_parou():
    """20/12 (dono: "não dá clareza na etapa em que eles estão parando"): o assunto da pergunta que ficou sem resposta."""
    from app.gestao import placar_base as pb
    t0 = AGORA - timedelta(hours=40)
    m = lambda autor, h, texto: {"autor": autor, "texto": texto, "enviada_em": t0 + timedelta(hours=h)}  # noqa: E731
    p = pb.pergunta_parada
    assert p([m("lead", 0, "oi"), m("ia", .01, "Sou a Ana."), m("ia", .02, "Em que mês e ano foi o acidente?"),
              m("ia", 6, "Você já tem advogado?")]) == "data"                      # o follow-up horas depois não conta
    assert p([m("lead", 0, "oi"), m("ia", 0, "Você tinha carteira assinada na época?")]) == "trabalho"
    assert p([m("lead", 0, "oi"), m("ia", 0, "Posso iniciar a coleta dos seus dados?")]) == "dados"
    assert p([m("lead", 0, "oi"), m("ia", 0, "Certo.")]) == "sem_pergunta"
    assert p([m("ia", 0, "Qual seu nome?"), m("lead", 1, "Ana")]) is None
