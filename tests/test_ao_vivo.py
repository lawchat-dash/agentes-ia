"""Ao vivo com a IA (dono, 17/12): barra de progresso por lead e o que falta na etapa.

O cálculo (app/gestao/progresso_ia.py) roda sempre; as rotas só com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py).
"""

import json
import os
import uuid

import pytest

from app.gestao import progresso_ia
from app.gestao.rotas_ao_vivo import api as api_ao_vivo
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture)

pg = pytest.mark.skipif(not os.environ.get("AGENTESIA_TESTE_PG_URL"), reason="sem AGENTESIA_TESTE_PG_URL")
BPC = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


def test_qualificacao_bpc_conta_o_que_falta():
    p = progresso_ia.progresso(codigo_etapa="sdr", produto="catalogo", config_agente=BPC,
                               fatos={"beneficiario_relacao": "filho", "beneficiario_idade": 7, "condicao_saude": "autismo",
                                      "recebe_beneficio": "nenhum", "renda_total_reais": 1500})
    assert p["fase"] == "sdr" and p["total"] == 7 and p["feitos"] == 5 and p["pct"] == 71
    assert p["faltam"] == ["quantas pessoas moram na casa", "se já tem advogado"]


def test_auxilio_acidente_aceita_ano_incerto_e_periodo_de_graca_e_qualificacao():
    fatos = {"acidente_quando_incerto": "sim", "acidente_descricao": "caí da moto", "vinculo_na_data": "clt",
             "sequela": "sim", "tem_advogado_no_caso": "nao"}
    p = progresso_ia.progresso(codigo_etapa="periodo_graca", produto="auxilio_acidente", config_agente={}, fatos=fatos)
    assert p["fase"] == "sdr" and p["pct"] == 100 and p["faltam"] == []


def test_closer_so_conta_aceite_sim():
    assert progresso_ia.progresso(codigo_etapa="closer", produto="catalogo", config_agente=BPC,
                                  fatos={"aceite_honorarios": "nao_sabe"})["pct"] == 0
    assert progresso_ia.progresso(codigo_etapa="Comercial", produto="catalogo", config_agente=BPC,
                                  fatos={"aceite_honorarios": "sim"})["pct"] == 100


def test_contrato_usa_os_obrigatorios_do_modelo():
    fatos = {"nome_completo": "Joel da Silva", "cpf": "529.982.247-25", "cep": "01001-000", "endereco": "Praça da Sé",
             "numero_casa": "10", "bairro": "Sé", "cidade": "São Paulo", "uf": "SP"}
    p = progresso_ia.progresso(codigo_etapa="contratos", produto="catalogo", config_agente=BPC, fatos=fatos)
    assert p["pct"] == 100 and p["total"] == 8
    zap = {"modelos": [{"id_modelo": "m1", "padrao": True, "obrigatorios": [*progresso_ia.cdados.OBRIGATORIOS_PADRAO, "email"]}]}
    obrig = progresso_ia.obrigatorios_do_modelo(zap, "outro-agente")
    p = progresso_ia.progresso(codigo_etapa="coleta_dados", produto="catalogo", config_agente=BPC, fatos=fatos,
                               obrigatorios_contrato=obrig)
    assert p["fase"] == "contratos" and p["faltam"] == ["e-mail"] and p["pct"] == 89


def test_assinatura_fica_na_metade():
    p = progresso_ia.progresso(codigo_etapa="acompanhamento_assinatura", produto=None, config_agente=None, fatos={})
    assert p["fase"] == "assinatura" and p["pct"] == 50 and p["faltam"] == ["assinatura do contrato"]


@pg
async def test_rota_lista_leads_ativos_com_progresso(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(api_ao_vivo)
    pool = banco._pool
    marca = uuid.uuid4().hex[:6]
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"Ao vivo {marca}")
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9])
    agente = await pool.fetchval(
        "insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config) values ($1, $2, 'Laura', 'catalogo', $3::jsonb) returning id",
        esc, canal, json.dumps(BPC))
    closer = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, 'closer', 2) returning id", agente)

    async def novo_lead(nome: str, etapa=None, estado="ativo"):
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, $2, $3) returning id",
                                      esc, nome, "5511" + str(uuid.uuid4().int)[:9])
        lead = await pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, estado,
                                            ultima_mensagem_lead_em) values ($1, $2, $3, $4, $5, $6, now()) returning id""",
            esc, contato, canal, agente, etapa, estado)
        await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao) values ($1, $2, 'producao', 'respondido')",
                           esc, lead)
        await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) "
                           "values ($1, $2, 'lead', 'texto', 'meu filho tem autismo', now())", esc, lead)
        return str(lead)

    joel = await novo_lead(f"Joel {marca}")
    maria = await novo_lead(f"Maria {marca}", closer, "pausado")
    await novo_lead(f"Encerrado {marca}", None, "encerrado")
    await pool.execute("insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, fonte) values ($1, $2::uuid, 'condicao_saude', '\"autismo\"', 'extrator')",
                       esc, joel)
    await _entrar(cliente, email_admin, "senha-admin-123")

    r = await cliente.get("/api/ao-vivo", headers={"x-escritorio": str(esc)})
    assert r.status_code == 200, r.text
    por_id = {x["id"]: x for x in r.json()["leads"]}
    assert set(por_id) == {joel, maria}
    assert por_id[joel]["fase"] == "sdr" and por_id[joel]["feitos"] == 1 and por_id[joel]["ultimo_autor"] == "lead"
    assert por_id[maria]["fase"] == "closer" and por_id[maria]["com_a_equipe"] is True
    assert por_id[maria]["analise_humana"] is False
    await pool.execute("update agentesia_leads set motivo_estado = 'sinal:nao_sabe_ler' where id = $1::uuid", maria)
    r = (await cliente.get("/api/ao-vivo", headers={"x-escritorio": str(esc)})).json()
    assert r["contagem"]["analise_humana"] == 1 and {x["id"]: x["motivo_analise"] for x in r["leads"]} == {
        joel: None, maria: "Lead não sabe ler"}

    d = (await cliente.get(f"/api/ao-vivo/{joel}", headers={"x-escritorio": str(esc)})).json()
    assert d["mensagens"][0]["texto"] == "meu filho tem autismo"
    assert {"rotulo": "condição de saúde", "feito": True} in d["itens"]


def test_situacao_da_ia():
    from app.gestao.rotas_ao_vivo import situacao_ia
    assert situacao_ia("ativo", None) == ("ativa", None)
    assert situacao_ia("pausado", "desativada_pela_equipe")[0] == "desativada"
    assert situacao_ia("pausado", "lead_suspeito")[0] == "desativada"
    assert situacao_ia("pausado", "pediu_humano") == ("com_a_equipe", "Lead pediu para falar com a equipe")
    assert situacao_ia("pausado", "sinal:ligacao_telefonica")[0] == "com_a_equipe"


@pg
async def test_rota_do_escritorio_so_do_ouro_para_cima(ambiente):  # noqa: F811
    cliente, _simulada, email_admin, banco = ambiente
    cliente._transport.app.include_router(api_ao_vivo)
    pool = banco._pool
    marca = uuid.uuid4().hex[:6]
    esc = await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"Plano {marca}")
    outro = await pool.fetchval("insert into agentesia_escritorios (nome) values ($1) returning id", f"Outro {marca}")
    canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                esc, "5511" + str(uuid.uuid4().int)[:9])
    agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome) values ($1, $2, 'Laura') returning id", esc, canal)
    contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, $2, $3) returning id",
                                  esc, f"Rosa {marca}", "5511" + str(uuid.uuid4().int)[:9])
    lead = str(await pool.fetchval(
        """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, estado, motivo_estado, ultima_mensagem_lead_em)
           values ($1, $2, $3, $4, 'pausado', 'desativada_pela_equipe', now()) returning id""", esc, contato, canal, agente))
    await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao) values ($1, $2::uuid, 'producao', 'respondido')", esc, lead)
    await _entrar(cliente, email_admin, "senha-admin-123")
    h = {"x-escritorio": str(esc)}

    async def plano(codigo):
        await pool.execute("""insert into agentesia_carteiras (id_escritorio, id_plano)
                              values ($1::uuid, (select id from agentesia_planos where codigo = $2))
                              on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", esc, codigo)

    await plano("pro_plus")
    d = (await cliente.get("/api/ao-vivo", headers=h)).json()
    assert d["liberado"] is False and d["leads"] == [] and "plano Ouro" in d["aviso"]
    assert (await cliente.get(f"/api/ao-vivo/{lead}", headers=h)).status_code == 403

    await plano("master")
    d = (await cliente.get("/api/ao-vivo", headers=h)).json()
    assert d["liberado"] is True and [x["id"] for x in d["leads"]] == [lead]
    assert d["leads"][0]["situacao_ia"] == "desativada" and d["contagem"]["desativada"] == 1
    assert (await cliente.get(f"/api/ao-vivo/{lead}", headers=h)).json()["situacao_ia"] == "desativada"
    # Lead de outro escritório não abre pela sessão deste.
    assert (await cliente.get(f"/api/ao-vivo/{lead}", headers={"x-escritorio": str(outro)})).status_code in (403, 404)


def test_analise_humana_e_so_quando_a_ia_pediu_a_equipe():
    """Dono, 21/12: filtro Análise humana no painel Ao vivo."""
    from app.gestao.rotas_ao_vivo import _motivo_da_analise, analise_humana
    for motivo in ("sinal:analise_humana", "sinal:nao_sabe_ler", "sinal:lead_hostil", "analise_manual:x", "pediu_humano",
                   "contrato_correcao_repetida"):
        assert analise_humana("pausado", motivo), motivo
    assert analise_humana("pausado", None, "analise")
    for motivo in ("humano_assumiu", "desativada_pela_equipe", "lead_suspeito", None):
        assert not analise_humana("pausado", motivo, "sdr"), motivo
    assert not analise_humana("ativo", "sinal:analise_humana")
    assert _motivo_da_analise("sinal:nao_sabe_ler") == "Lead não sabe ler"
    assert _motivo_da_analise("analise_manual:x") == "A IA pediu análise da equipe"
