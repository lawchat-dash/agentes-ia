"""Avisos no formato do n8n (dono, 18/12): proposta aceita / alerta de contrato / contrato assinado com resumo, link do
chat da Helena (advmidia quando a conta não tem domínio), origem e anúncio; e contrato fechado FORA da ZapSign do
sistema (card, equipe, conversa) também avisa, com o resumo feito pela IA."""

import json
import os
import uuid

import httpx
import pytest

from app import aviso_contrato_fechado, notificacoes
from app.cerebro import sinais
from app.gestao import rotas_avisos as ra
from app.gestao import relatorio_diario as rd
from tests.test_grupo_alerta import GRUPO, ZapiFalsa

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")


def test_link_do_chat_padrao_advmidia():
    assert sinais.link_da_conversa({}, "e8d8eff1-82af-4305-a439-660982f762cc") == \
        "https://advmidia.wts.chat/redirect?type=SESSION&id=e8d8eff1-82af-4305-a439-660982f762cc"
    assert sinais.link_da_conversa({"dominio_helena": "outro"}, "e8d8eff1-82af-4305-a439-660982f762cc").startswith("https://outro.wts.chat/")


def test_origem_e_anuncio():
    origem = {"url": "https://www.instagram.com/p/DeGU4iGMjpU/", "fonte": "INSTAGRAM", "origem": "anuncio"}
    assert notificacoes.origem_do_lead(origem) == ("INSTAGRAM", "https://www.instagram.com/p/DeGU4iGMjpU/")
    assert notificacoes.origem_do_lead(json.dumps(origem))[0] == "INSTAGRAM"
    assert notificacoes.origem_do_lead({"origem": "organico"}) == ("ORGÂNICO", None)
    assert notificacoes.origem_do_lead(None) == (None, None)


def _render(modelo, **extra):
    valores = notificacoes.valores_do_aviso(evento="etapa:assinatura", nome="Eder Romney Gomes Alvim", telefone="5531987676879",
                                            produto="Auxílio-Acidente", etapa="Assinatura", origem="INSTAGRAM",
                                            anuncio=extra.pop("anuncio", "https://www.instagram.com/p/DeGU4iGMjpU/"),
                                            link_conversa="https://advmidia.wts.chat/redirect?type=SESSION&id=x")
    valores.update(extra)
    return notificacoes.renderizar_modelo(modelo, valores)


def test_tres_modelos_no_formato_do_n8n():
    coleta = _render(ra.MODELO_COLETA)
    assert coleta.startswith("👍🏽 *PROPOSTA ACEITA - INÍCIO COLETA DE DADOS*") and "📄 *Status:* Coleta de Dados" in coleta
    assert "🔗 *Link do Chat:* https://advmidia.wts.chat/" in coleta and "(31) 98767-6879" in coleta
    alerta = _render(ra.MODELO_ASSINATURA)
    assert alerta.startswith("🚨 *ALERTA DE CONTRATO* 🚨") and "🔗 *Origem:* INSTAGRAM" in alerta
    assert "🔗 *Anúncio:* https://www.instagram.com/p/DeGU4iGMjpU/" in alerta and "Aguardando assinatura" in alerta
    sem_anuncio = _render(ra.MODELO_ASSINATURA, anuncio=None)
    assert "Anúncio:" not in sem_anuncio and "Origem:" in sem_anuncio          # linha sem dado some
    resumo = "📄 Resumo do caso:\nAcidente: Moto\n\n📊 Qualidade do contrato:\nAlta — ok\n\n💰 Potencial retorno:\nElevado"
    assinado = _render(ra.MODELO_ASSINADO, resumo=resumo)
    assert assinado.startswith("📄 *Contrato Assinado!*") and "📂 *Caso:* Auxílio-Acidente" in assinado
    assert "📊 Qualidade do contrato:\nAlta — ok" in assinado and assinado.endswith("🚀 *Vamos pra cima!* 💙")
    for item in ra.CATALOGO:                                               # catálogo usa os novos
        if item["chave"] == "contrato_assinado":
            assert item["modelo"] == ra.MODELO_ASSINADO
        if item["chave"] == "aguardando_assinatura":
            assert item["modelo"] == ra.MODELO_ASSINATURA


def test_resumo_sempre_nas_tres_partes():
    from app.contrato import resumo as cresumo
    texto = cresumo.montar_resumo({"resumo_caso": "Acidente: Moto | Ano: 2017", "qualidade": "📊 Qualidade do contrato: Alta — ok",
                                   "potencial": "Alto potencial"})
    assert texto == ("📄 Resumo do caso:\nAcidente: Moto | Ano: 2017\n\n📊 Qualidade do contrato:\nAlta — ok\n\n"
                     "💰 Potencial retorno:\nAlto potencial")
    assert cresumo.montar_resumo({"resumo": "texto livre"}) == "texto livre"          # roteiro próprio antigo


class HelenaLeitura:
    """Leitura da conversa na Helena (lead migrado do n8n: a conversa com a IA não está no banco)."""

    def __init__(self):
        self.leituras = 0

    async def sessoes_do_contato(self, *, token, id_contato):
        return [{"id": "e8d8eff1-82af-4305-a439-660982f762cc", "channelId": "c1", "createdAt": "2026-12-17T10:00:00Z"}]

    async def mensagens_da_sessao(self, *, token, id_sessao):
        self.leituras += 1
        return [{"id": "m1", "direction": "FROM_HUB", "text": "Caí de moto em 2017, fiquei 5 meses no auxílio-doença",
                 "createdAt": "2026-12-17T10:01:00Z", "type": "TEXT"},
                {"id": "m2", "direction": "TO_HUB", "origin": "API", "text": "Entendi! E ficou com alguma limitação?",
                 "createdAt": "2026-12-17T10:02:00Z", "type": "TEXT"}]


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_contrato_fechado_fora_do_sistema_avisa_no_grupo():
    from app.acoes import Executor
    from app.banco.postgres import RepositorioPostgres
    from app.canal.helena_conta import HelenaConta

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    zapi = ZapiFalsa()
    rd.HTTP_DE_TESTE = httpx.AsyncClient(transport=httpx.MockTransport(zapi))
    try:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        segredo_zapi = await pool.fetchval("select vault.create_secret('TOKEN-Z', 'teste-zapi')")
        await pool.execute("""insert into agentesia_zapi (id, id_instancia, id_segredo_token, situacao) values (1, 'INST', $1, 'ok')
                              on conflict (id) do update set id_instancia = 'INST', id_segredo_token = excluded.id_segredo_token""", segredo_zapi)
        segredo = await pool.fetchval("select vault.create_secret('token-fechado', 'teste')")
        esc = await pool.fetchval("insert into agentesia_escritorios (nome, config) values ('Fechado', '{}'::jsonb) returning id")
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao) values ($1, 'helena', $2, 'ok')",
                           esc, segredo)
        canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                    esc, "5511" + str(uuid.uuid4().int)[:9])
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado, id_contato_helena) "
                                      "values ($1, 'Carlos', '5531966665555', 'contato-h1') returning id", esc)
        lead = await pool.fetchval("""insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_sessao_helena, origem)
                                      values ($1, $2, $3, 'e8d8eff1-82af-4305-a439-660982f762cc', $4::jsonb) returning id""",
                                   esc, contato, canal, json.dumps({"fonte": "INSTAGRAM", "origem": "anuncio"}))
        agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome, situacao, config) "
                                     "values ($1, $2, 'Ana', 'ativo', '{}'::jsonb) returning id", esc, canal)
        await pool.execute("update agentesia_leads set id_agente = $2 where id = $1", lead, agente)
        await pool.execute("insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao) values ($1, $2, 'producao', 'respondido')",
                           esc, lead)                                    # lead de verdade (conta no Placar)
        # a equipe fechou fora da ZapSign do sistema: o lead passou para assinado (sem contrato no sistema)
        await pool.execute("""insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem)
                              values ($1, $2, 'closer', 'contrato_assinado', 'equipe_crm')""", esc, lead)
        assert await aviso_contrato_fechado.varrer(pool) == 0                    # aviso desligado na conta: nada
        await pool.execute("""insert into agentesia_notificacoes (id_escritorio, tipo_evento, nome, modelo_mensagem, destinatarios, habilitada)
                              values ($1, 'contrato_assinado', 'Contrato assinado', $2, '[]'::jsonb, true)""", esc, ra.MODELO_ASSINADO)
        await pool.execute("insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome) values ($1, $2, 'Alerta de Contrato | Fechado')",
                           esc, GRUPO)
        assert await aviso_contrato_fechado.varrer(pool) == 1
        assert await aviso_contrato_fechado.varrer(pool) == 0                    # um por lead

        from app.modelo import ModeloFalso
        modelo = ModeloFalso({"contrato_resumo": {"resumo_caso": "Acidente: Moto, queda | Ano: 2017 | Auxílio-doença: Sim, 5 meses",
                                                  "qualidade": "Alta — auxílio-doença comprovado", "potencial": "Elevado potencial de êxito"}})
        executor = Executor(pool, "https://api.helena.run", modelo=modelo, helena_por_token=lambda token, url: HelenaConta(
            token, url, httpx.AsyncClient(transport=httpx.MockTransport(lambda p: httpx.Response(200, json={})))))
        executor._leitor_helena = leitura = HelenaLeitura()
        for _ in range(3):
            await executor.rodar_uma_vez()
        [envio] = zapi.de("send-text")
        assert envio["phone"] == GRUPO and envio["message"].startswith("📄 *Contrato Assinado!*") and "Carlos" in envio["message"]
        assert "https://advmidia.wts.chat/redirect?type=SESSION&id=e8d8eff1-82af-4305-a439-660982f762cc" in envio["message"]
        assert leitura.leituras >= 1                                              # sem conversa da IA no banco: leu a Helena
        assert "Caí de moto em 2017" in modelo.pedidos[0]["conteudo"]
        assert "📄 Resumo do caso:\nAcidente: Moto, queda" in envio["message"]
        assert "📊 Qualidade do contrato:\nAlta" in envio["message"] and "💰 Potencial retorno:\nElevado" in envio["message"]
        assert await aviso_contrato_fechado.varrer(pool) == 0                    # já avisado: não repete
    finally:
        await rd.HTTP_DE_TESTE.aclose()
        rd.HTTP_DE_TESTE = None
        await repo.fechar()


def test_lead_qualificado_no_mesmo_estilo():
    item = ra.POR_CHAVE["lead_qualificado"]
    texto = _render(item["modelo"])
    assert texto.startswith("🟢 *LEAD QUALIFICADO* 🟢\n\n*Eder Romney Gomes Alvim* passou na triagem da IA")
    assert "📂 *Caso:* Auxílio-Acidente" in texto and "🔗 *Origem:* INSTAGRAM" in texto and "(31) 98767-6879" in texto
    assert "Anúncio:" not in _render(item["modelo"], anuncio=None)


def test_notificacoes_padrao_sao_as_19_que_o_dono_escolheu():
    assert len(ra.PADRAO) == len(set(ra.PADRAO)) == 19 and all(c in ra.POR_CHAVE for c in ra.PADRAO)
    fora = {c for c in ra.POR_CHAVE if c not in ra.PADRAO}
    assert {"lead_novo", "desqualificado", "lead_hostil", "trava", "ia_falhou"} <= fora          # só volume ou sistema
