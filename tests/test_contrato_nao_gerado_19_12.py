"""19/12 (Sousa & Costa): o escritório excluiu na ZapSign o modelo de contrato que a IA usava. 4 leads ficaram sem contrato,
o sistema culpou a chave de acesso e o aviso não dizia o motivo ("não tô entendendo que notificação é essa")."""

import json
import os
import uuid

import pytest

from app import notificacoes, vigia
from app.canal.zapsign import ErroZapSign, _motivo
from app.contrato import dados as cdados
from app.gestao import rotas_avisos as ra

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
EXCLUIDO = '{"detail":"Não é possível criar documentos a partir de templates excluídos."}'


def test_modelo_excluido_nao_e_problema_de_chave():
    assert _motivo(403, EXCLUIDO) == "modelo_excluido" and ErroZapSign("modelo_excluido").do_escritorio
    assert _motivo(403, '{"detail":"forbidden"}') == "chave" and _motivo(400, "template inválido") == "modelo"
    assert "excluído na ZapSign" in cdados.NOTAS_CAUSA["modelo_excluido"]


def test_aviso_diz_que_o_erro_e_da_zapsign_o_motivo_e_o_que_fazer():
    valores = notificacoes.valores_do_aviso(evento="contrato_falhou", nome="Weslin", telefone="5531982218553", produto="Auxílio-Acidente",
                                            etapa="Contratos", motivo="O modelo de contrato que a IA usa foi excluído na ZapSign.")
    item = ra.POR_CHAVE["contrato_falhou"]
    texto = notificacoes.renderizar_modelo(item["modelo"], valores)
    assert texto.startswith("⚠️ *ERRO NA ZAPSIGN: CONTRATO NÃO GERADO* ⚠️") and "*Weslin*" in texto
    assert "❗ *Motivo:* O modelo de contrato que a IA usa foi excluído na ZapSign." in texto and "✅ *O que fazer:*" in texto
    valores["motivo"] = ""
    assert "Motivo:" not in notificacoes.renderizar_modelo(item["modelo"], valores)


class ZapSignFalsa:
    def __init__(self, token, url):
        pass

    async def variaveis_do_modelo(self, id_modelo):
        if id_modelo.startswith("excluido"):
            raise ErroZapSign("nao_encontrado", "No Template matches", 404)
        if id_modelo.startswith("fora"):
            raise ErroZapSign("fora_do_ar", "x", 503)
        return ["NOME"]


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_vigia_avisa_do_modelo_excluido_uma_vez_e_o_motivo_vai_no_aviso():
    from app.acoes import Executor
    from app.banco import postgres
    from tests.test_capacidade_e_lacunas import _cenario

    repo = await postgres.RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        c = await _cenario(pool)
        marca = uuid.uuid4().hex[:6]
        segredo = await pool.fetchval("select vault.create_secret($1, 'teste')", "zap-" + marca)
        await pool.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao, config) values ($1, 'zapsign', $2, 'ok', $3::jsonb)",
                           c.esc, segredo, json.dumps({"modelos": [{"id_modelo": i + marca, "nome": i} for i in ("excluido-", "bom-", "fora-")]}))
        for _ in range(2):
            vigia._modelos_conferidos_em[0] = float("-inf")
            assert await vigia.modelos_de_contrato(pool, horas=3, zapsign_por_token=ZapSignFalsa) >= 1
        eventos = await pool.fetch("select * from agentesia_eventos where id_escritorio = $1 and tipo = 'modelo_de_contrato_excluido'", c.esc)
        assert len(eventos) == 1 and eventos[0]["responsavel"] == "cadastro" and '"excluido-"' in eventos[0]["descricao"]
        assert await vigia.modelos_de_contrato(pool, horas=3, zapsign_por_token=ZapSignFalsa) == 0      # só de 3 em 3 h

        await pool.execute("""insert into agentesia_notificacoes (id_escritorio, tipo_evento, nome, modelo_mensagem, destinatarios, habilitada)
                              values ($1, 'contrato_falhou', 'x', 'x', '[]'::jsonb, true)""", c.esc)
        executor = Executor(pool, "https://api.helena.run")
        contexto = {"id_escritorio": str(c.esc), "lead": {"id": str(c.lead)}}
        await executor._contrato_falhou(contexto, await executor._lead_completo(str(c.lead)), f"{c.lead}:contrato:abc", "modelo_excluido")
        dados = json.loads(await pool.fetchval("select dados::text from agentesia_acoes where id_lead = $1 and tipo = 'preparar_aviso'", c.lead))
        assert dados["evento"] == "contrato_falhou" and dados["motivo"].startswith("O modelo de contrato que a IA usa foi excluído")

        # 26/12: a IA fica sabendo que o contrato deu erro e está com a equipe; quando a equipe fala, some.
        from app.cerebro.situacoes import CONTRATO_COM_A_EQUIPE

        await pool.execute("""insert into agentesia_contratos (id_escritorio, id_lead, versao, situacao, causa_erro, dados_hash, dados)
                              values ($1, $2, 1, 'erro', 'modelo_excluido', 'h', '{}'::jsonb)""", c.esc, c.lead)
        assert (await repo.fatos_do_sistema(str(c.lead)))["contrato"] == CONTRATO_COM_A_EQUIPE
        await pool.execute("update agentesia_contratos set causa_erro = 'email_recusado' where id_lead = $1", c.lead)
        assert (await repo.fatos_do_sistema(str(c.lead)))["contrato"] != CONTRATO_COM_A_EQUIPE
    finally:
        await repo.fechar()
