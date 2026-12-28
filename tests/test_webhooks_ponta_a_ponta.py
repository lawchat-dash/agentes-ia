"""Webhooks do escritório, ponta a ponta (27/12, migração 040): conversa de demonstração -> evento -> fila -> um sistema
de fora DE VERDADE (servidor HTTP local, com hora marcada para cair) -> histórico e tela.

Mesmo banco local, Helena falsa e IA falsa da bateria tests/test_e2e_helena.py (pulada sem node). Nada sai da máquina: o
receptor é 127.0.0.1, liberado só por AGENTESIA_WEBHOOK_LOCAL=1 com banco local (app/webhooks/envio.teste_local_liberado).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from tests.test_e2e_helena import (CPF_FICTICIO, FRASE_CLOSER, Cenario, _cadastrar, banco_local, e2e, extrai,  # noqa: F401
                                   qualificar, responde)


# ============================================================================ o sistema do escritório
class Receptor:
    """Servidor HTTP de verdade no lugar do sistema do escritório. `responder` decide a resposta de cada pedido."""

    def __init__(self) -> None:
        self.recebidos: list[dict[str, Any]] = []
        self.responder = lambda _pedido: (200, '{"ok": true}', {})
        self.demorar_s = 0.0
        self._servidor: asyncio.AbstractServer | None = None
        self.porta = 0

    async def abrir(self) -> None:
        self._servidor = await asyncio.start_server(self._atender, "127.0.0.1", self.porta)
        self.porta = self._servidor.sockets[0].getsockname()[1]

    async def fechar(self) -> None:
        if self._servidor:
            self._servidor.close()
            self._servidor = None

    def url(self, caminho: str = "/clientes") -> str:
        return f"http://127.0.0.1:{self.porta}{caminho}"

    async def _atender(self, leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        try:
            linhas = (await leitor.readuntil(b"\r\n\r\n")).decode().split("\r\n")
            metodo, caminho, _ = linhas[0].split(" ")
            cabecalhos = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in linhas[1:] if ":" in l}
            bruto = await leitor.readexactly(int(cabecalhos.get("content-length", 0)))
            pedido = {"metodo": metodo, "caminho": caminho, "cabecalhos": cabecalhos, "bruto": bruto,
                      "corpo": json.loads(bruto) if bruto else None}
            self.recebidos.append(pedido)
            await asyncio.sleep(self.demorar_s)
            status, texto, mais = self.responder(pedido)
            dados = texto.encode()
            extras = "".join(f"{k}: {v}\r\n" for k, v in mais.items())
            escritor.write(f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {len(dados)}\r\n{extras}\r\n".encode() + dados)
            await escritor.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            escritor.close()

    def eventos(self) -> list[str]:
        return [p["corpo"]["evento"] for p in self.recebidos]

    def do_evento(self, evento: str) -> list[dict[str, Any]]:
        return [p["corpo"] for p in self.recebidos if p["corpo"]["evento"] == evento]


@pytest.fixture
async def receptor(monkeypatch):
    monkeypatch.setenv("AGENTESIA_WEBHOOK_LOCAL", "1")
    monkeypatch.delenv("AGENTESIA_BANCO_URL", raising=False)
    r = Receptor()
    await r.abrir()
    try:
        yield r
    finally:
        await r.fechar()


@pytest.fixture(autouse=True)
async def _limpo(e2e: Cenario):
    """Cada teste começa com a função liberada para todos, sem webhook de outro teste e com a IA falsa que resume a
    conversa de quem se qualifica."""
    e2e.executor._modelo._respostas["resumo_qualificacao"] = {"resumo": RESUMO_DA_IA}
    await e2e.pool.execute("delete from agentesia_webhooks")
    await e2e.pool.execute("update agentesia_webhooks_acesso set alcance = 'todos', escritorios = '{}' where id = 1")


async def _entrar(e2e: Cenario, papel: str = "gestor", id_escritorio: str | None = "o da conversa") -> None:
    from app.gestao import seguranca

    email = f"{papel}-{uuid.uuid4().hex[:8]}@exemplo.test"
    await e2e.pool.execute(
        """insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio, trocar_senha)
           values ($1, 'Pessoa Teste', $2, $3, $4::uuid, false)""", email, seguranca.gerar_hash("senha-de-teste-123"), papel,
        e2e.ids["escritorio"] if id_escritorio == "o da conversa" else id_escritorio)
    resposta = await e2e.http.post("/api/entrar", json={"email": email, "senha": "senha-de-teste-123"})
    assert resposta.status_code == 200, resposta.text


async def _criar(e2e: Cenario, receptor: Receptor, **mais: Any) -> tuple[dict[str, Any], str]:
    """Cadastra pela API, como a tela faz. Devolve (webhook, chave de assinatura)."""
    corpo = {"nome": "Sistema do escritório", "url": receptor.url(), "eventos": ["contrato_assinado", "mudou_departamento"], **mais}
    resposta = await e2e.http.post("/api/integracoes/webhooks", json=corpo)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()["webhook"], resposta.json()["chave_assinatura"]


async def _entregar(e2e: Cenario) -> None:
    """O carteiro passa: tira a folga dos envios novos (o relógio do teste) e manda tudo o que está na hora."""
    from app.webhooks.fila import Carteiro

    await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now() where situacao = 'pendente' and tentativas = 0")
    await Carteiro(e2e.pool).rodar_uma_vez()


async def _envios(e2e: Cenario) -> list[dict[str, Any]]:
    return [dict(l) for l in await e2e.pool.fetch("select * from agentesia_webhook_envios order by criado_em, id")]


def _assinatura_confere(pedido: dict[str, Any], chave: str) -> bool:
    """A conta que o técnico do escritório faz do lado dele (Standard Webhooks)."""
    c = pedido["cabecalhos"]
    conta = hmac.new(base64.b64decode(chave.removeprefix("whsec_")),
                     f"{c['webhook-id']}.{c['webhook-timestamp']}.".encode() + pedido["bruto"], hashlib.sha256).digest()
    return "v1," + base64.b64encode(conta).decode() in c["webhook-signature"].split(" ")


RESUMO_DA_IA = ("👤 *Quem é:* Carla, de Belo Horizonte\n📂 *Benefício:* Auxílio-Acidente, caiu da escada no trabalho\n"
                "⚠️ *Pontos de atenção:* nunca teve advogado")
RESUMO = ("Quem é: Carla, de Belo Horizonte\nBenefício: Auxílio-Acidente, caiu da escada no trabalho\n"
          "Pontos de atenção: nunca teve advogado")
DADOS = "Carla Mendes Ribeiro, CPF " + CPF_FICTICIO + ", Rua das Flores 120, bairro Centro, Belo Horizonte MG, CEP 30110-012"
FATOS = [("nome_completo", "Carla Mendes Ribeiro", "Carla Mendes Ribeiro"), ("cpf", CPF_FICTICIO, CPF_FICTICIO),
         ("endereco", "Rua das Flores", "Rua das Flores"), ("numero_casa", "120", "120"), ("bairro", "Centro", "Centro"),
         ("cidade", "Belo Horizonte", "Belo Horizonte"), ("uf", "MG", "MG"), ("cep", "30110-012", "30110-012")]


async def _ate_o_closer(e2e: Cenario) -> None:
    e2e.ia.etapa = lambda _s, c: responde("Entendi. Pelo que você contou, seu caso tem chance.", FRASE_CLOSER, transferir_para="closer") \
        if "sequela" in c else responde("Oi, Carla! Como foi o acidente?")
    await e2e.chega(e2e.do_lead("oi, sofri um acidente"))
    await qualificar(e2e)
    await e2e.chega(e2e.do_lead("caí da escada no trabalho e fiquei com sequela no tornozelo do acidente de 2024"))
    assert (await e2e.lead())["etapa"] == "closer"


async def _gerar_contrato(e2e: Cenario) -> Any:
    e2e.ia.extrator = lambda _s, c: extrai(FATOS) if "Rua das Flores" in c.split("MENSAGENS NOVAS")[-1] else extrai()
    e2e.ia.etapa = lambda _s, c: responde("Perfeito, Carla! Vou gerar o seu contrato agora.", ferramenta="zapsign") \
        if "Rua das Flores" in c else responde("Pode me mandar seus dados?")
    lead = await e2e.lead()
    troca = await e2e.http.post(f"/api/conversas/{lead['id']}/ia", json={"acao": "trocar_etapa", "etapa": "contratos"})
    assert troca.status_code == 200, troca.text
    await e2e.chega(e2e.do_lead("Confirmo meus dados: " + DADOS))
    if (await e2e.lead())["etapa"] == "contratos":       # honorários ainda não ditos (27/12): o "sim" do lead libera o contrato
        await e2e.chega(e2e.do_lead("Sim, podemos seguir"))
    assert (await e2e.lead())["etapa"] == "assinatura"
    return await e2e.pool.fetchrow("select * from agentesia_contratos where id_lead = $1", lead["id"])


async def _assinar(e2e: Cenario, contrato: Any, vezes: int = 1) -> None:
    e2e.helena.zapsign_assinado = True
    aviso = {"event_type": "doc_signed", "token": contrato["id_documento_externo"],
             "signer_who_signed": {"token": f"signer-{e2e.helena.prefixo}-1"}}
    for _ in range(vezes):
        assert (await e2e.zapsign(aviso)).status_code == 200
    await e2e.rodar_fila()


# ============================================================================ o pedido do dono
async def test_funil_inteiro_cada_evento_uma_vez_com_os_dados_e_o_resumo(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, chave = await _criar(e2e, receptor, todos=True, eventos=[],
                                  blocos=["caso", "departamento", "atendimento", "contrato", "dados_contrato"])
    await _ate_o_closer(e2e)
    contrato = await _gerar_contrato(e2e)
    await _assinar(e2e, contrato, vezes=2)                    # a ZapSign repete o aviso
    await _entregar(e2e)
    # O PDF assinado ainda está sendo guardado: só o "contrato assinado" espera por ele (até 2 minutos).
    assert "contrato_assinado" not in receptor.eventos() and "aguardando_assinatura" in receptor.eventos()
    pdf = "https://arquivos.exemplo.test/contratos/assinado.pdf"
    await e2e.pool.execute("update agentesia_contratos set arquivo_assinado = $2 where id = $1", contrato["id"], pdf)
    await e2e.pool.execute("update agentesia_acoes set situacao = 'feita' where tipo = 'guardar_pdf_assinado' and id_lead = $1", contrato["id_lead"])
    await _entregar(e2e)
    from app.webhooks.fila import conciliar_assinados
    assert await conciliar_assinados(e2e.pool) == 0           # a rede de segurança não repete o que já entrou
    await _entregar(e2e)

    vindos = receptor.eventos()
    assert vindos.count("contrato_assinado") == 1 and vindos.count("lead_novo") == 1
    assert vindos.count("lead_qualificado") == 1 and vindos.count("coleta_dados") == 1 and vindos.count("aguardando_assinatura") == 1
    trocas = [(p["departamento"]["anterior_codigo"], p["departamento"]["codigo"], p["departamento"]["mudou_por"])
              for p in receptor.do_evento("mudou_departamento")]
    assert sorted(trocas) == [("assinatura", "contrato_assinado", "sistema"), ("closer", "contratos", "equipe"),
                              ("contratos", "assinatura", "sistema"), ("sdr", "closer", "ia")]

    [assinado] = receptor.do_evento("contrato_assinado")
    lead = await e2e.lead()
    assert assinado["escritorio"] == {"id": e2e.ids["escritorio"], "nome": "Sousa e Costa Advogados"}
    assert assinado["cliente"] == {"id": str(lead["id_contato"]), "nome": "Carla Mendes Ribeiro", "telefone": e2e.telefone,
                                   "telefone_formatado": assinado["cliente"]["telefone_formatado"]}
    assert assinado["cliente"]["telefone_formatado"].startswith("(31) ")
    assert assinado["caso"]["id"] == str(lead["id"]) and assinado["caso"]["resumo"] == "Resumo: acidente de trabalho com sequela no tornozelo."
    assert assinado["departamento"]["atual"] == "Contrato assinado" and assinado["departamento"]["anterior"] == "Assinatura"
    assert assinado["contrato"]["situacao"] == "assinado" and assinado["contrato"]["assinador"] == "ZapSign"
    assert assinado["contrato"]["assinado_em"].endswith("-03:00") and assinado["contrato"]["link"] == contrato["link"]
    pessoais = assinado["dados_contrato"]
    assert pessoais["cpf"] == CPF_FICTICIO and pessoais["endereco"]["cidade"] == "Belo Horizonte" and pessoais["menor"] is None
    assert pessoais["pdf_assinado"] == pdf
    assert assinado["teste"] is False and assinado["versao"] == 1 and assinado["evento_nome"] == "Contrato assinado"

    # Todo envio vai assinado, com o código do evento no cabeçalho e no corpo, e nenhum código se repete.
    assert all(_assinatura_confere(p, chave) for p in receptor.recebidos)
    assert not _assinatura_confere(receptor.recebidos[0], "whsec_" + base64.b64encode(b"outra").decode())
    assert all(p["cabecalhos"]["webhook-id"] == p["corpo"]["id"] for p in receptor.recebidos)
    assert len({p["corpo"]["id"] for p in receptor.recebidos}) == len(receptor.recebidos)

    # O histórico da tela conta a mesma coisa.
    tela = (await e2e.http.get(f"/api/integracoes/webhooks/{webhook['id']}/envios")).json()
    assert len(tela["envios"]) == len(receptor.recebidos) and {e["situacao"] for e in tela["envios"]} == {"enviado"}
    assert tela["numeros"] == {"enviados": len(receptor.recebidos), "falharam": 0, "na_fila": 0}
    [linha] = [e for e in tela["envios"] if e["evento"] == "contrato_assinado"]
    detalhe = (await e2e.http.get(f"/api/integracoes/webhooks/envios/{linha['id']}")).json()["envio"]
    assert detalhe["corpo"] == assinado and detalhe["resposta"] == '{"ok": true}' and [h["status"] for h in detalhe["historico"]] == [200]


async def test_o_minimo_por_padrao_e_so_os_eventos_escolhidos(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento"])
    await _ate_o_closer(e2e)
    await _entregar(e2e)
    [pedido] = receptor.recebidos
    assert pedido["corpo"]["evento"] == "mudou_departamento"
    assert set(pedido["corpo"]) == {"id", "evento", "evento_nome", "ocorrido_em", "teste", "versao", "escritorio", "cliente", "caso",
                                    "departamento", "atendimento", "contrato"}          # sem dados pessoais nem mensagem
    assert pedido["corpo"]["departamento"] == {"atual": "Closer", "codigo": "closer", "anterior": "SDR", "anterior_codigo": "sdr",
                                               "mudou_por": "ia"}
    assert pedido["corpo"]["caso"]["resumo"] == RESUMO and pedido["corpo"]["contrato"] is None


async def test_conversa_de_teste_chega_marcada_ate_no_nome(e2e: Cenario, receptor: Receptor):
    """Quem escolhe os campos pode não mandar o campo "teste": o nome também avisa."""
    await _entrar(e2e)
    await _criar(e2e, receptor, tipo="http", eventos=["mudou_departamento"], campos=[{"para": "nome", "de": "cliente.nome"}])
    await _ate_o_closer(e2e)
    de_verdade = await e2e.pool.fetchval("select modo from agentesia_agentes where id = $1::uuid", e2e.ids["agente"])
    await e2e.pool.execute("update agentesia_agentes set modo = 'teste' where id = $1::uuid", e2e.ids["agente"])
    try:
        await _entregar(e2e)
    finally:
        await e2e.pool.execute("update agentesia_agentes set modo = $2 where id = $1::uuid", e2e.ids["agente"], de_verdade)
    assert [p["corpo"]["nome"].endswith(" (teste)") for p in receptor.recebidos] == [True]


async def test_espera_o_resumo_ficar_pronto_e_sem_ele_manda_as_respostas(e2e: Cenario, receptor: Receptor):
    """A IA do resumo está fora: o envio espera; passou do limite, vai com o que o cliente já respondeu, sem documento."""
    from app.webhooks import fila

    e2e.executor._modelo._respostas.pop("resumo_qualificacao")
    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento"])
    await _ate_o_closer(e2e)
    await e2e.repo.gravar_fatos(lead=SimpleNamespace(id=str((await e2e.lead())["id"]), id_escritorio=e2e.ids["escritorio"]), id_turno=None,
                                fatos=[{"chave": "cpf", "valor": CPF_FICTICIO, "trecho": CPF_FICTICIO, "fonte": "equipe"}])
    await _entregar(e2e)
    [envio] = await _envios(e2e)
    assert receptor.recebidos == [] and envio["situacao"] == "pendente" and envio["tentativas"] == 0
    await e2e.pool.execute("update agentesia_webhook_envios set criado_em = criado_em - $1::interval", fila.ESPERAR_RESUMO)
    await _entregar(e2e)
    [pedido] = receptor.recebidos
    resumo = pedido["corpo"]["caso"]["resumo"]
    assert "Sequela" in resumo and ": sim" in resumo.lower() and CPF_FICTICIO not in pedido["bruto"].decode()


# ============================================================================ o sistema de fora caiu
async def test_sistema_fora_do_ar_nao_afeta_a_ia_e_o_envio_e_refeito(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, _ = await _criar(e2e, receptor, eventos=["mudou_departamento", "lead_novo"])
    await receptor.fechar()                                   # sistema fora do ar
    await _ate_o_closer(e2e)                                  # a conversa anda normalmente
    assert FRASE_CLOSER in e2e.helena.textos()
    await _entregar(e2e)
    envios = await _envios(e2e)
    assert {e["situacao"] for e in envios} == {"pendente"} and sorted(e["tentativas"] for e in envios) == [0, 1]
    falho = next(e for e in envios if e["tentativas"] == 1)
    assert "fora do ar" in falho["erro"] and falho["status_http"] is None
    assert 45 < (falho["proxima_em"] - datetime.now(timezone.utc)).total_seconds() < 70        # tenta de novo em ~1 min
    um = (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]
    assert um["situacao"] == "falhando" and "fora do ar" in um["ultimo_erro"] and um["numeros"]["na_fila"] == 2

    await receptor.abrir()                                    # voltou, na mesma porta
    await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now()")
    await _entregar(e2e)
    assert sorted(receptor.eventos()) == ["lead_novo", "mudou_departamento"]
    um = (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]
    assert um["situacao"] == "ligado" and um["ultimo_erro"] is None and um["numeros"] == {"enviados": 2, "falharam": 0, "na_fila": 0}
    refeito = next(e for e in await _envios(e2e) if e["id"] == falho["id"])
    historico = json.loads(refeito["historico"]) if isinstance(refeito["historico"], str) else refeito["historico"]
    assert [h["status"] for h in historico] == [None, 200] and refeito["tentativas"] == 2 and webhook["id"]


async def test_corpo_repetido_igual_nas_tentativas_e_refeito_se_o_webhook_foi_editado(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, _ = await _criar(e2e, receptor, eventos=["mudou_departamento"], tipo="http",
                              campos=[{"para": "nome_errado", "de": "cliente.nome"}])
    receptor.responder = lambda p: (200, "", {}) if "nome" in p["corpo"] else (422, '{"erro": "falta o campo nome"}', {})
    await _ate_o_closer(e2e)
    await _entregar(e2e)
    await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now()")
    await _entregar(e2e)
    assert receptor.recebidos[0]["bruto"] == receptor.recebidos[1]["bruto"]
    assert receptor.recebidos[0]["cabecalhos"]["webhook-id"] == receptor.recebidos[1]["cabecalhos"]["webhook-id"]
    [envio] = (await e2e.http.get(f"/api/integracoes/webhooks/{webhook['id']}/envios")).json()["envios"]
    detalhe = (await e2e.http.get(f"/api/integracoes/webhooks/envios/{envio['id']}")).json()["envio"]
    assert detalhe["status"] == 422 and detalhe["resposta"] == '{"erro": "falta o campo nome"}' and detalhe["situacao"] == "pendente"

    # A pessoa corrige o nome do campo e manda de novo pela tela: vai com o nome certo e o mesmo código.
    corrigido = {"nome": webhook["nome"], "url": webhook["url"], "tipo": "http", "eventos": webhook["eventos"],
                 "campos": [{"para": "nome", "de": "cliente.nome"}]}
    assert (await e2e.http.put(f"/api/integracoes/webhooks/{webhook['id']}", json=corrigido)).status_code == 200
    r = (await e2e.http.post(f"/api/integracoes/webhooks/envios/{envio['id']}/reenviar")).json()
    assert r["ok"] is True and r["envio"]["situacao"] == "enviado" and json.loads(r["corpo"]) == {"nome": "Carla Mendes"}
    assert receptor.recebidos[-1]["cabecalhos"]["webhook-id"] == receptor.recebidos[0]["cabecalhos"]["webhook-id"]


async def test_endereco_que_falha_sempre_e_desligado_e_avisado(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, _ = await _criar(e2e, receptor, eventos=["mudou_departamento", "lead_novo"])
    grupo = f"120363{uuid.uuid4().int % 10**12}-group"
    await e2e.pool.execute(
        "insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome) values ($1::uuid, $2, 'Alerta de Contrato | Teste')",
        e2e.ids["escritorio"], grupo)
    receptor.responder = lambda _p: (500, "erro interno", {})
    await _ate_o_closer(e2e)
    from app.webhooks.fila import ESPERAS_S
    for _ in range(len(ESPERAS_S) + 3):
        await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now() where situacao = 'pendente'")
        await _entregar(e2e)
    por_evento: dict[str, int] = {}
    for evento in receptor.eventos():
        por_evento[evento] = por_evento.get(evento, 0) + 1
    assert max(por_evento.values()) == len(ESPERAS_S) + 1 == 9                       # para depois de 9: não tenta para sempre
    assert {e["situacao"] for e in await _envios(e2e)} == {"falhou"}
    um = (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]
    assert um["situacao"] == "desligado" and um["motivo_desligado"] == "falhas" and um["numeros"]["falharam"] == 2
    [recado] = await e2e.pool.fetch("select dados from agentesia_acoes where id_escritorio = $1::uuid and dados->>'evento' = 'webhook_desligado'",
                                    e2e.ids["escritorio"])
    dados = json.loads(recado["dados"]) if isinstance(recado["dados"], str) else recado["dados"]
    assert dados["grupo"] == grupo and "Sistema do escritório" in dados["texto"]
    from app.gestao import rotas_central_notificacoes as sino
    [alerta] = await sino._alertas_webhooks(e2e.pool, e2e.ids["escritorio"])
    assert "desligado" in alerta["detalhe"] and alerta["acao"]["destino"] == "/integracoes"

    # Caído, continua anotando (sem dado do cliente e sem tentar): ao religar, a pessoa reenvia tudo.
    from app.webhooks import registro
    lead, tentados = await e2e.lead(), len(receptor.recebidos)
    assert await registro.registrar(e2e.pool, id_escritorio=e2e.ids["escritorio"], id_lead=lead["id"], origem="com-ele-caido",
                                    eventos=["mudou_departamento"], de="closer", para="contratos") == 1
    await _entregar(e2e)
    caido = (await _envios(e2e))[-1]
    assert caido["situacao"] == "falhou" and caido["corpo"] is None and len(receptor.recebidos) == tentados

    # Corrigido do lado deles: liga de novo e reenvia de uma vez o que falhou e o que aconteceu enquanto isso.
    receptor.recebidos.clear()
    receptor.responder = lambda _p: (201, "", {})
    recusado = await e2e.http.post(f"/api/integracoes/webhooks/{webhook['id']}/reenviar-falhas")
    assert recusado.status_code == 400                                               # desligado: liga primeiro
    ligou = (await e2e.http.post(f"/api/integracoes/webhooks/{webhook['id']}/ligar", json={"ligado": True})).json()
    assert ligou["webhook"]["situacao"] == "ligado" and ligou["webhook"]["motivo_desligado"] is None and ligou["a_reenviar"] == 3
    assert (await e2e.http.post(f"/api/integracoes/webhooks/{webhook['id']}/reenviar-falhas")).json() == {"na_fila": 3}
    await _entregar(e2e)
    assert sorted(receptor.eventos()) == ["lead_novo", "mudou_departamento", "mudou_departamento"]
    assert receptor.do_evento("mudou_departamento")[-1]["departamento"]["codigo"] == "contratos"
    assert {e["situacao"] for e in await _envios(e2e)} == {"enviado"}
    assert await sino._alertas_webhooks(e2e.pool, e2e.ids["escritorio"]) == []
    for busca, quantos in (("carla", 3), ("Zuleica", 0), (e2e.telefone[-8:], 3)):
        lista = await e2e.http.get(f"/api/integracoes/webhooks/{webhook['id']}/envios", params={"busca": busca})
        assert len(lista.json()["envios"]) == quantos, busca


async def test_410_desliga_na_hora_e_429_espera_o_que_o_sistema_pediu(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento"])
    receptor.responder = lambda _p: (429, "", {"Retry-After": "7200"})
    await _ate_o_closer(e2e)
    await _entregar(e2e)
    [envio] = await _envios(e2e)
    assert 7000 < (envio["proxima_em"] - datetime.now(timezone.utc)).total_seconds() < 7300
    receptor.responder = lambda _p: (410, "", {})
    await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now()")
    await _entregar(e2e)
    um = (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]
    assert um["situacao"] == "desligado" and um["motivo_desligado"] == "endereco_desativado"
    assert (await _envios(e2e))[0]["situacao"] == "falhou" and len(receptor.recebidos) == 2


async def test_410_para_na_hora_mesmo_com_varios_na_fila(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, todos=True)
    receptor.responder = lambda _p: (410, "", {})
    await _ate_o_closer(e2e)
    na_fila = len(await _envios(e2e))
    await _entregar(e2e)
    assert na_fila >= 3 and len(receptor.recebidos) == 1                                # os outros nem foram tentados
    assert {e["situacao"] for e in await _envios(e2e)} == {"falhou"}
    tela = (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]
    assert tela["numeros"] == {"enviados": 0, "falharam": na_fila, "na_fila": 0}


async def test_sistema_lento_de_uma_conta_nao_segura_a_da_outra(e2e: Cenario, receptor: Receptor, monkeypatch):
    from app.webhooks import envio as rede
    from app.webhooks.fila import Carteiro

    monkeypatch.setattr(rede, "RESPONDER_S", 1.5)
    outra = await _cadastrar(e2e.pool, e2e.agente)
    lento, rapido = Receptor(), receptor
    await lento.abrir()
    lento.demorar_s = 5
    try:
        for conta, para in ((e2e.ids["escritorio"], lento), (outra["escritorio"], rapido)):
            await e2e.pool.execute(
                """insert into agentesia_webhooks (id_escritorio, nome, url, todos) values ($1::uuid, 'x', $2, true)""", conta, para.url())
        await _ate_o_closer(e2e)
        lead = await e2e.lead()
        outro_contato = await e2e.pool.fetchval(
            "insert into agentesia_contatos (id_escritorio, telefone_normalizado, nome) values ($1::uuid, $2, 'Outro') returning id",
            outra["escritorio"], "5531988" + str(uuid.uuid4().int)[:6])
        outro_lead = await e2e.pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa)
               values ($1::uuid, $2, $3::uuid, $4::uuid, $5::uuid) returning id""",
            outra["escritorio"], outro_contato, outra["canal"], outra["agente"], outra["etapas"]["sdr"])
        from app.webhooks import registro
        for n in range(3):
            assert await registro.registrar(e2e.pool, id_escritorio=outra["escritorio"], id_lead=outro_lead, origem=f"t{n}",
                                            eventos=["mudou_departamento"], de="sdr", para="closer") == 1
        await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now()")
        inicio = asyncio.get_running_loop().time()
        await Carteiro(e2e.pool).rodar_uma_vez()
        assert asyncio.get_running_loop().time() - inicio < 6
        assert len(rapido.recebidos) == 3 and len(lento.recebidos) == 1                # o lento foi tentado uma vez e esperou
        assert {p["corpo"]["escritorio"]["id"] for p in rapido.recebidos} == {outra["escritorio"]}
        assert lento.recebidos[0]["corpo"]["caso"]["id"] == str(lead["id"])
    finally:
        await lento.fechar()


# ============================================================================ uma vez só
async def test_o_mesmo_acontecimento_nunca_sai_duas_vezes(e2e: Cenario, receptor: Receptor):
    from app.webhooks import registro

    await _entrar(e2e)
    await _criar(e2e, receptor, todos=True)
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    dados = {"id_escritorio": e2e.ids["escritorio"], "id_lead": lead["id"]}
    juntos = await asyncio.gather(*(registro.registrar(e2e.pool, origem=f"assinado-{n}", eventos=["contrato_assinado"], **dados) for n in range(6)))
    assert sum(juntos) == 1                                                             # por caminhos diferentes, uma vez
    assert await registro.registrar(e2e.pool, origem="t1", eventos=["pediu_humano"], **dados) == 1
    assert await registro.registrar(e2e.pool, origem="t2", eventos=["pediu_humano"], **dados) == 0      # repetido em 12 h
    assert await registro.registrar(e2e.pool, origem="t1", eventos=["mudou_departamento"], de="sdr", para="closer", **dados) == 1
    assert await registro.registrar(e2e.pool, origem="t1", eventos=["mudou_departamento"], de="sdr", para="closer", **dados) == 0
    assert await registro.registrar(e2e.pool, origem="t2", eventos=["mudou_departamento"], de="closer", para="sdr", **dados) == 1


async def test_contrato_fechado_fora_do_sistema_tambem_sai_uma_vez(e2e: Cenario, receptor: Receptor):
    """A equipe conferiu "assinou" (contrato em papel, outro assinador): entra pela mesma regra do Placar."""
    from app.webhooks.fila import conciliar_assinados

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["contrato_assinado"])
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    assert await conciliar_assinados(e2e.pool) == 0
    r = await e2e.http.post("/api/equipe-ia/conferir", json={"id_lead": str(lead["id"]), "assinou": True})
    assert r.status_code == 200, r.text
    assert await conciliar_assinados(e2e.pool) == 1 and await conciliar_assinados(e2e.pool) == 0
    await _entregar(e2e)
    assert receptor.eventos() == ["contrato_assinado"]
    contrato = receptor.recebidos[0]["corpo"]["contrato"]
    assert contrato["situacao"] == "assinado" and contrato["assinador"] is None and contrato["assinado_em"]
    assert contrato["confirmado_por"] == "equipe"


async def test_card_na_etapa_de_contrato_espera_a_folga_e_diz_que_veio_do_card(e2e: Cenario, receptor: Receptor):
    """A regra do Placar conta o card que a equipe moveu para contrato. Aqui ele espera 10 min (arrasto por engano)."""
    from app.webhooks.fila import conciliar_assinados

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["contrato_assinado", "aguardando_assinatura"])
    await e2e.pool.execute("update agentesia_webhooks set ligado_em = now() - interval '1 hour'")
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    linha = await e2e.pool.fetchval(
        """insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem)
           values ($1::uuid, $2, 'sdr', 'contratos', 'equipe_crm') returning id""", e2e.ids["escritorio"], lead["id"])
    assert await conciliar_assinados(e2e.pool) == 0
    await e2e.pool.execute("update agentesia_lead_etapas set criado_em = now() - interval '11 minutes' where id = $1", linha)
    assert await conciliar_assinados(e2e.pool) == 1 and await conciliar_assinados(e2e.pool) == 0
    await _entregar(e2e)
    [pedido] = receptor.recebidos
    assert pedido["corpo"]["evento"] == "contrato_assinado" and pedido["corpo"]["contrato"]["confirmado_por"] == "card"


async def test_banco_ocupado_na_hora_o_evento_entra_depois(e2e: Cenario, receptor: Receptor, monkeypatch):
    from app.webhooks import registro

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento"])
    original, vezes = registro._gravar, []

    async def ocupado(*a: Any, **k: Any) -> Any:
        vezes.append(1)
        if len(vezes) == 1:
            raise TimeoutError
        return await original(*a, **k)

    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    monkeypatch.setattr(registro, "_gravar", ocupado)
    monkeypatch.setattr(registro, "REPETIR_S", 0)
    assert await registro.registrar(e2e.pool, id_escritorio=e2e.ids["escritorio"], id_lead=lead["id"], origem="t1",
                                    eventos=["mudou_departamento"], de="sdr", para="closer") == 0
    await asyncio.gather(*registro._REPETINDO)
    assert [e["evento"] for e in await _envios(e2e)] == ["mudou_departamento"]


async def test_429_segura_a_fila_sem_gastar_tentativa_dos_outros(e2e: Cenario, receptor: Receptor):
    from app.webhooks import registro

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento"])
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    for n in range(8):
        await registro.registrar(e2e.pool, id_escritorio=e2e.ids["escritorio"], id_lead=lead["id"], origem=f"t{n}",
                                 eventos=["mudou_departamento"], de="sdr", para="closer")
    receptor.responder = lambda _p: (429, "", {"Retry-After": "300"})
    await _entregar(e2e)
    envios = await _envios(e2e)
    assert len(receptor.recebidos) == 1 and sorted(e["tentativas"] for e in envios) == [0] * 7 + [1]
    agora = datetime.now(timezone.utc)
    assert all(e["situacao"] == "pendente" and (e["proxima_em"] - agora).total_seconds() > 200 for e in envios)
    receptor.responder = lambda _p: (200, "ok", {})
    await e2e.pool.execute("update agentesia_webhook_envios set proxima_em = now()")
    await _entregar(e2e)
    assert {e["situacao"] for e in await _envios(e2e)} == {"enviado"} and len(receptor.recebidos) == 9


async def test_webhook_desligado_nao_recebe_e_ligado_so_recebe_o_que_vier_depois(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, _ = await _criar(e2e, receptor, todos=True, ativo=False)
    await e2e.chega(e2e.do_lead("oi"))
    await _entregar(e2e)
    assert receptor.recebidos == [] and await _envios(e2e) == []
    await e2e.http.post(f"/api/integracoes/webhooks/{webhook['id']}/ligar", json={"ligado": True})
    await _ate_o_closer(e2e)
    # Desligar tira da fila o que ainda não saiu.
    await e2e.http.post(f"/api/integracoes/webhooks/{webhook['id']}/ligar", json={"ligado": False})
    await _entregar(e2e)
    assert receptor.recebidos == [] and {e["situacao"] for e in await _envios(e2e)} == {"cancelado"}


async def test_assinado_pela_tramitasign_sai_uma_vez_com_os_dados(e2e: Cenario, receptor: Receptor):
    """O outro assinador: mesmo evento, mesma chave, com o nome certo. O caminho é o de tests/test_tramitasign.py."""
    from app.contrato import servico
    from db.testes.tramitasign_falso import TramitaFalso
    from tests import test_tramitasign as tramita

    falso, mensagens, notas = TramitaFalso(leituras_ate_o_link=1), [], []
    falso.numero = uuid.uuid4().int % 10**9
    conta, lead = await tramita._montar(e2e.pool, tramita.ATIVO)
    await e2e.pool.execute("insert into agentesia_webhooks (id_escritorio, nome, url, eventos) values ($1, 'x', $2, $3)", conta, receptor.url(),
                           ["contrato_assinado", "aguardando_assinatura", "mudou_departamento"])
    executor = tramita._executor(e2e.pool, falso, mensagens, notas)
    await tramita._pedir_contrato(e2e.repo, conta, lead)
    for _ in range(4):
        await tramita._passar_o_tempo(e2e.pool, lead)
        await executor.rodar_uma_vez()
    documento = await e2e.pool.fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", lead)
    falso.assinar(documento)
    aviso = {"event_type": "envelope.signed", "payload": {"envelope": {"id": int(documento)}, "signer": {"id": "s"}}}
    for _ in range(2):                                                                  # a TramitaSign também repete o aviso
        await servico.receber_webhook_tramitasign(e2e.pool, str(conta), aviso)
        await tramita._passar_o_tempo(e2e.pool, lead)
        await executor.rodar_uma_vez()
    await _entregar(e2e)
    vindos = receptor.eventos()
    assert vindos.count("contrato_assinado") == 1 and vindos.count("aguardando_assinatura") == 1 and vindos.count("mudou_departamento") == 2
    [assinado] = receptor.do_evento("contrato_assinado")
    assert assinado["contrato"]["assinador"] == "TramitaSign" and assinado["contrato"]["situacao"] == "assinado"
    assert assinado["departamento"]["codigo"] == "contrato_assinado" and assinado["escritorio"]["nome"] == "Tramita"


# ============================================================================ a IA saiu, desistiu ou a equipe decidiu
async def test_ia_desligada_conta_quem_desligou_e_por_que(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, todos=True)
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    for _ in range(2):                                                                  # clicar de novo não é outro acontecimento
        assert (await e2e.http.post(f"/api/conversas/{lead['id']}/ia", json={"acao": "desativar"})).status_code == 200
    await _entregar(e2e)
    assert sorted(receptor.eventos()) == ["ia_pausada", "lead_novo"]
    [pausada] = receptor.do_evento("ia_pausada")
    assert pausada["caso"]["motivo"] == "A equipe desligou a IA nesta conversa" and pausada["departamento"]["codigo"] == "sdr"


async def test_contato_salvo_como_cliente_avisa_o_sistema(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, todos=True)
    corpo = e2e.do_lead("bom dia")
    corpo["content"]["contact"] = {"name": "cliente CARLA MENDES - AUXILIO ACIDENTE"}
    await e2e.chega(corpo)
    assert e2e.helena.textos() == []
    await _entregar(e2e)
    assert sorted(receptor.eventos()) == ["cliente_antigo", "ia_pausada"]
    assert {p["corpo"]["caso"]["motivo"] for p in receptor.recebidos} == {"O contato já está salvo como cliente do escritório"}


async def test_conversa_de_robo_avisa_que_a_ia_parou(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["ia_pausada"])
    for _ in range(3):
        await e2e.chega(e2e.do_lead("Recebemos o seu contato e em breve um dos nossos consultores vai retornar"))
    assert (await e2e.lead())["motivo_estado"] == "lead_suspeito"
    await _entregar(e2e)
    [pausada] = receptor.recebidos
    assert pausada["corpo"]["caso"]["motivo"].startswith("Parece robô")


async def test_lead_que_parou_de_responder_avisa_uma_vez(e2e: Cenario, receptor: Receptor):
    """O caminho de verdade: a cadência acaba, o disparador desiste e o evento entra na fila."""
    from app.followup import regras, servico

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["followup_desistiu"])
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    await e2e.pool.execute("update agentesia_followups set situacao = 'cancelado' where id_lead = $1 and situacao = 'pendente'", lead["id"])
    config = await e2e.pool.fetchval("select config from agentesia_agentes where id = $1", lead["id_agente"])
    config = json.loads(config) if isinstance(config, str) else config
    linha = await e2e.pool.fetchrow(
        """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
           values ($1, $2, $3, 9, now(), now()) returning *""", lead["id_escritorio"], lead["id"], lead["id_agente"])
    disparador = servico.Disparador(e2e.pool, e2e.executor._modelo, "https://api.helena.run")
    await disparador._desistir(dict(linha), {"config_agente": config, "etapa": "sdr"}, regras.Config())
    assert (await e2e.lead())["motivo_estado"] == "sem_resposta_followup"
    await _entregar(e2e)
    [desistiu] = receptor.recebidos
    assert desistiu["corpo"]["evento"] == "followup_desistiu" and desistiu["corpo"]["departamento"]["codigo"] == "sdr"


async def test_desqualificado_pela_equipe_conta_como_mudanca_de_departamento(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento", "desqualificado"])
    await e2e.chega(e2e.do_lead("oi"))
    lead = await e2e.lead()
    r = await e2e.http.post("/api/equipe-ia/conferir", json={"id_lead": str(lead["id"]), "sem_direito": True})
    assert r.status_code == 200 and r.json()["desqualificado"] is True, r.text
    await _entregar(e2e)
    assert sorted(receptor.eventos()) == ["desqualificado", "mudou_departamento"]
    for pedido in receptor.recebidos:
        assert pedido["corpo"]["departamento"] == {"atual": "Desqualificado", "codigo": "desqualificado", "anterior": "SDR",
                                                   "anterior_codigo": "sdr", "mudou_por": "equipe"}


# ============================================================================ o motor nunca sente
async def test_sem_a_migracao_a_conversa_segue_igual(e2e: Cenario, monkeypatch):
    from app.webhooks import registro
    from app.webhooks.fila import Carteiro

    await e2e.pool.execute("alter table agentesia_webhook_envios rename to agentesia_webhook_envios_x")
    monkeypatch.setattr(registro, "_TABELA", {"existe": False, "conferida": 0.0})
    try:
        await _ate_o_closer(e2e)
        assert FRASE_CLOSER in e2e.helena.textos()
        await _entrar(e2e)
        assert (await e2e.http.get("/api/integracoes/webhooks")).json() == {"liberada": False}
        carteiro = Carteiro(e2e.pool, tick_s=0.01)
        tarefa = asyncio.create_task(carteiro.rodar())
        await asyncio.sleep(0.2)
        assert not tarefa.done()                                                         # espera a migração sem morrer
        carteiro.parar()
        await asyncio.wait_for(tarefa, 5)
    finally:
        await e2e.pool.execute("alter table agentesia_webhook_envios_x rename to agentesia_webhook_envios")


async def test_erro_ao_registrar_nao_chega_na_conversa(e2e: Cenario, monkeypatch):
    from app.webhooks import registro

    async def quebra(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("banco fora")

    monkeypatch.setattr(registro, "_gravar", quebra)
    monkeypatch.setattr(registro, "REPETIR_S", 0)
    await _ate_o_closer(e2e)
    assert FRASE_CLOSER in e2e.helena.textos() and (await e2e.lead())["etapa"] == "closer"

    async def trava(*_a: Any, **_k: Any) -> Any:
        await asyncio.sleep(60)

    monkeypatch.setattr(registro, "_gravar", trava)
    monkeypatch.setattr(registro, "TETO_S", 0.05)
    antes = len(e2e.helena.textos())
    e2e.ia.etapa = lambda _s, _c: responde("Continuo por aqui, Carla.")
    await e2e.chega(e2e.do_lead("e agora?"))
    assert len(e2e.helena.textos()) == antes + 1


async def test_envio_com_problema_nosso_nao_segura_os_outros(e2e: Cenario, receptor: Receptor, monkeypatch):
    from app.webhooks import dados

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento", "lead_novo"])
    await _ate_o_closer(e2e)
    original = dados.montar

    async def montar(pool: Any, envio: dict[str, Any], quais: set[str]) -> Any:
        if envio["evento"] == "lead_novo":
            raise TypeError("dado esquisito")
        return await original(pool, envio, quais)

    monkeypatch.setattr(dados, "montar", montar)
    await _entregar(e2e)
    assert receptor.eventos() == ["mudou_departamento"]
    ruim = next(e for e in await _envios(e2e) if e["evento"] == "lead_novo")
    assert ruim["situacao"] == "pendente" and ruim["tentativas"] == 1 and "nosso lado" in ruim["erro"]
    assert ruim["proxima_em"] > datetime.now(timezone.utc) + timedelta(seconds=40)
    assert (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]["situacao"] == "ligado"


async def test_servidor_caiu_no_meio_o_envio_volta_para_a_fila(e2e: Cenario, receptor: Receptor):
    from app.webhooks.fila import Carteiro

    await _entrar(e2e)
    await _criar(e2e, receptor, eventos=["mudou_departamento"])
    await _ate_o_closer(e2e)
    await e2e.pool.execute("update agentesia_webhook_envios set situacao = 'enviando', travada_ate = now() - interval '1 second'")
    await Carteiro(e2e.pool).arrumar()
    await _entregar(e2e)
    assert receptor.eventos() == ["mudou_departamento"]
    await e2e.pool.execute("update agentesia_webhook_envios set criado_em = now() - interval '31 days'")
    assert await Carteiro(e2e.pool).limpar() == 1 and await _envios(e2e) == []


# ============================================================================ a tela
async def test_testar_chega_com_os_dados_de_mentira_e_mostra_a_resposta(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    rascunho = {"nome": "Meu sistema", "url": receptor.url("/novo?token=abc"), "eventos": ["contrato_assinado"], "tipo": "http",
                "autenticacao": "bearer", "chave_acesso": "Bearer segredo-do-escritorio-123", "metodo": "PUT",
                "cabecalhos": [{"nome": "X-Origem", "valor": "lawchat"}, {"nome": "", "valor": ""}],
                "campos": [{"para": "contato.nome", "de": "cliente.nome"}, {"para": "contato.cpf", "de": "dados_contrato.cpf"},
                           {"para": "origem", "valor": "IA"}, {"para": "ativo", "valor": True}, {"para": "etapa", "valor": 3}]}
    receptor.responder = lambda _p: (201, '{"id": 987}', {})
    r = (await e2e.http.post("/api/integracoes/webhooks/testar", json={"webhook": rascunho, "evento": "contrato_assinado"})).json()
    assert r["ok"] and r["status"] == 201 and r["resposta"] == '{"id": 987}' and r["assinado"] is False
    [pedido] = receptor.recebidos
    assert pedido["metodo"] == "PUT" and pedido["caminho"] == "/novo?token=abc"
    assert pedido["cabecalhos"]["authorization"] == "Bearer segredo-do-escritorio-123" and pedido["cabecalhos"]["x-origem"] == "lawchat"
    assert pedido["corpo"] == {"contato": {"nome": "Maria Souza (teste)", "cpf": "529.982.247-25"}, "origem": "IA", "ativo": True, "etapa": 3}
    assert await _envios(e2e) == []                                                       # rascunho não entra no histórico

    # Salvo: a chave não volta, o teste usa a guardada, vai assinado e entra no histórico (sem mexer nos números).
    webhook, chave = await _criar(e2e, receptor, **rascunho)
    assert "segredo-do-escritorio" not in json.dumps(webhook) and webhook["acesso"]["final"] == "-123" and webhook["final_assinatura"] == chave[-4:]
    assert (await e2e.http.get("/api/integracoes/webhooks")).text.count("segredo-do-escritorio") == 0
    rascunho["chave_acesso"] = ""
    rascunho["cabecalhos"] = [{"nome": "X-Origem", "valor": ""}]
    r = (await e2e.http.post("/api/integracoes/webhooks/testar", json={"webhook": rascunho, "evento": "contrato_assinado", "id": webhook["id"]})).json()
    assert r["ok"] and r["assinado"] and _assinatura_confere(receptor.recebidos[-1], chave)
    assert receptor.recebidos[-1]["cabecalhos"]["authorization"] == "Bearer segredo-do-escritorio-123"
    [envio] = await _envios(e2e)
    assert envio["teste"] and envio["situacao"] == "enviado"
    um = (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"][0]
    assert um["numeros"] == {"enviados": 0, "falharam": 0, "na_fila": 0} and um["ultimo_ok_em"] is None

    # A prévia da tela é o mesmo corpo do teste.
    previa = (await e2e.http.post("/api/integracoes/webhooks/previa",
                                  json={"evento": "contrato_assinado", "tipo": "http", "campos": rascunho["campos"]})).json()["corpo"]
    assert previa == pedido["corpo"]


async def test_chave_guardada_nao_vai_para_outro_servidor(e2e: Cenario, receptor: Receptor):
    """Trocar o endereço para outro servidor não leva junto a chave que o escritório cadastrou para o antigo."""
    await _entrar(e2e)
    base = {"tipo": "http", "autenticacao": "cabecalho", "cabecalho": "X-Api-Key", "chave_acesso": "chave-secreta-0001",
            "cabecalhos": [{"nome": "X-Conta", "valor": "valor-secreto-0002"}]}
    webhook, _ = await _criar(e2e, receptor, **base)
    outro = {**base, "nome": "x", "eventos": ["contrato_assinado"], "chave_acesso": "", "cabecalhos": [{"nome": "X-Conta", "valor": ""}],
             "url": f"http://localhost:{receptor.porta}/x"}
    r = await e2e.http.put(f"/api/integracoes/webhooks/{webhook['id']}", json=outro)
    assert r.status_code == 400 and "outro servidor" in r.json()["detail"]
    r = await e2e.http.post("/api/integracoes/webhooks/testar", json={"webhook": outro, "evento": "contrato_assinado", "id": webhook["id"]})
    assert r.status_code == 400 and receptor.recebidos == []
    outro["chave_acesso"] = "nova-chave-secreta-3"
    r = await e2e.http.put(f"/api/integracoes/webhooks/{webhook['id']}", json=outro)
    assert r.status_code == 400 and "X-Conta" in r.json()["detail"]
    # No mesmo servidor, outro caminho: continua valendo.
    mesmo = {**outro, "chave_acesso": "", "url": receptor.url("/outro"), "cabecalhos": [{"nome": "X-Conta"}]}
    assert (await e2e.http.put(f"/api/integracoes/webhooks/{webhook['id']}", json=mesmo)).status_code == 200


async def test_trocar_a_chave_de_assinatura_a_antiga_vale_um_dia(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, antiga = await _criar(e2e, receptor, eventos=["mudou_departamento"])
    r = (await e2e.http.post(f"/api/integracoes/webhooks/{webhook['id']}/chave")).json()
    nova = r["chave_assinatura"]
    assert nova != antiga and nova.startswith("whsec_") and r["webhook"]["chave_antiga_ate"]
    await _ate_o_closer(e2e)
    await _entregar(e2e)
    assert _assinatura_confere(receptor.recebidos[-1], nova) and _assinatura_confere(receptor.recebidos[-1], antiga)
    await e2e.pool.execute("update agentesia_webhooks set anterior_vale_ate = now() - interval '1 second'")
    [envio] = (await e2e.http.get(f"/api/integracoes/webhooks/{webhook['id']}/envios")).json()["envios"]
    assert (await e2e.http.post(f"/api/integracoes/webhooks/envios/{envio['id']}/reenviar")).json()["ok"]
    assert _assinatura_confere(receptor.recebidos[-1], nova) and not _assinatura_confere(receptor.recebidos[-1], antiga)


async def test_uma_conta_nunca_ve_nem_dispara_o_webhook_de_outra(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, _ = await _criar(e2e, receptor, todos=True)
    await e2e.chega(e2e.do_lead("oi"))
    [envio] = await _envios(e2e)
    outra = await _cadastrar(e2e.pool, e2e.agente)
    await _entrar(e2e, "gestor", outra["escritorio"])
    assert (await e2e.http.get("/api/integracoes/webhooks")).json()["webhooks"] == []
    corpo = {"nome": "x", "url": receptor.url(), "eventos": ["contrato_assinado"]}
    pedidos = [("GET", f"/{webhook['id']}/envios", None), ("PUT", f"/{webhook['id']}", corpo), ("DELETE", f"/{webhook['id']}", None),
               ("POST", f"/{webhook['id']}/ligar", {"ligado": False}), ("POST", f"/{webhook['id']}/chave", None),
               ("POST", f"/{webhook['id']}/reenviar-falhas", None), ("GET", f"/envios/{envio['id']}", None),
               ("POST", f"/envios/{envio['id']}/reenviar", None),
               ("POST", "/testar", {"webhook": corpo, "evento": "contrato_assinado", "id": webhook["id"]})]
    for metodo, caminho, dados in pedidos:
        r = await e2e.http.request(metodo, "/api/integracoes/webhooks" + caminho, json=dados)
        assert r.status_code == 404, (metodo, caminho, r.text)
    assert receptor.recebidos == [] and await e2e.pool.fetchval("select count(*) from agentesia_webhooks") == 1


async def test_escondido_dos_clientes_ate_liberar(e2e: Cenario, receptor: Receptor):
    from app.webhooks import acesso

    await e2e.pool.execute("update agentesia_webhooks_acesso set alcance = 'ninguem' where id = 1")
    await _entrar(e2e)
    corpo = {"nome": "x", "url": receptor.url(), "eventos": ["contrato_assinado"]}
    assert (await e2e.http.get("/api/integracoes/webhooks")).json() == {"liberada": False}
    assert (await e2e.http.post("/api/integracoes/webhooks", json=corpo)).status_code == 404
    assert (await e2e.http.get("/api/integracoes/webhooks/guia")).status_code == 404
    assert (await e2e.http.put("/api/integracoes/webhooks/acesso", json={"alcance": "todos"})).status_code == 403
    assert (await e2e.http.put("/api/integracoes/webhooks/acesso/conta", json={"liberar": True})).status_code == 403

    # Equipe LawChat vê e testa; o cliente continua sem ver.
    conta = {"X-Escritorio": e2e.ids["escritorio"]}
    await _entrar(e2e, "admin_lawchat", None)
    tela = (await e2e.http.get("/api/integracoes/webhooks", headers=conta)).json()
    assert tela["liberada"] and tela["acesso"]["cliente_ve"] is False and tela["acesso"]["pode_mudar_todos"] is False
    assert (await e2e.http.put("/api/integracoes/webhooks/acesso", headers=conta, json={"alcance": "todos"})).status_code == 403
    assert not await acesso.liberada(e2e.pool, e2e.ids["escritorio"])
    r = await e2e.http.put("/api/integracoes/webhooks/acesso/conta", headers=conta, json={"liberar": True})
    assert r.json() == {"cliente_ve": True, "conta_liberada": True}
    assert await acesso.liberada(e2e.pool, e2e.ids["escritorio"])
    await _entrar(e2e)                                                                  # agora o cliente vê, sem a faixa da LawChat
    tela = (await e2e.http.get("/api/integracoes/webhooks")).json()
    assert tela["liberada"] and "acesso" not in tela
    guia = await e2e.http.get("/api/integracoes/webhooks/guia")
    assert guia.status_code == 200 and "Webhooks da LawChat" in guia.text and "webhook-signature" in guia.text
    outra = await _cadastrar(e2e.pool, e2e.agente)
    assert not await acesso.liberada(e2e.pool, outra["escritorio"])

    # Esconde de novo; e liberar nunca diz que liberou sem gravar (linha da tabela apagada: cria de novo).
    await _entrar(e2e, "admin_lawchat", None)
    r = await e2e.http.put("/api/integracoes/webhooks/acesso/conta", headers=conta, json={"liberar": False})
    assert r.json() == {"cliente_ve": False, "conta_liberada": False}
    await e2e.pool.execute("delete from agentesia_webhooks_acesso")
    assert not await acesso.liberada(e2e.pool, e2e.ids["escritorio"])
    for _ in range(2):
        r = await e2e.http.put("/api/integracoes/webhooks/acesso/conta", headers=conta, json={"liberar": True})
        assert r.json() == {"cliente_ve": True, "conta_liberada": True}
    assert (await acesso.ler(e2e.pool)) == {"alcance": "ninguem", "escritorios": [e2e.ids["escritorio"]]}

    await _entrar(e2e, "dono_lawchat", None)
    assert (await e2e.http.put("/api/integracoes/webhooks/acesso", headers=conta, json={"alcance": "todos"})).json()["alcance"] == "todos"
    assert (await acesso.ler(e2e.pool))["escritorios"] == [e2e.ids["escritorio"]]        # mudar para todos não perde a liberada à parte
    assert await acesso.liberada(e2e.pool, outra["escritorio"])


async def test_o_que_a_tela_recusa(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)

    async def recusa(**mais: Any) -> str:
        r = await e2e.http.post("/api/integracoes/webhooks",
                                json={"nome": "x", "url": receptor.url(), "eventos": ["contrato_assinado"], "tipo": "http", **mais})
        assert r.status_code == 400, r.text
        return r.json()["detail"]

    assert "nome" in await recusa(nome="  ")
    assert "https" in await recusa(url="http://sistema.exemplo.com.br/x")
    assert "interno" in await recusa(url="https://intranet/x")
    assert "número de IP" in await recusa(url="https://10.0.0.7/x")
    assert "evento" in await recusa(eventos=["nao_existe"])
    assert "chave de acesso" in await recusa(autenticacao="bearer")
    assert "cabeçalho" in await recusa(autenticacao="cabecalho", chave_acesso="abc")
    assert "usuário" in await recusa(autenticacao="basic", chave_acesso="abc")
    assert "LawChat" in await recusa(cabecalhos=[{"nome": "Webhook-Signature", "valor": "x"}])
    assert "repetido" in await recusa(cabecalhos=[{"nome": "X-A", "valor": "1"}, {"nome": "x-a", "valor": "2"}])
    assert "campo" in await recusa(campos=[])
    assert "repetido" in await recusa(campos=[{"para": "a", "de": "cliente.nome"}, {"para": "a", "de": "caso.id"}])
    for n in range(10):
        await _criar(e2e, receptor, nome=f"w{n}")
    r = await e2e.http.post("/api/integracoes/webhooks", json={"nome": "11", "url": receptor.url(), "eventos": ["contrato_assinado"]})
    assert r.status_code == 400 and "10" in r.json()["detail"]


async def test_excluir_apaga_o_historico_e_as_chaves(e2e: Cenario, receptor: Receptor):
    await _entrar(e2e)
    webhook, _ = await _criar(e2e, receptor, todos=True)
    await e2e.chega(e2e.do_lead("oi"))
    id_segredo = await e2e.pool.fetchval("select id_segredo from agentesia_webhooks")
    assert await e2e.pool.fetchval("select decrypted_secret from vault.decrypted_secrets where id = $1", id_segredo)
    assert (await e2e.http.delete(f"/api/integracoes/webhooks/{webhook['id']}")).json() == {"ok": True}
    assert await _envios(e2e) == [] and await e2e.pool.fetchval("select decrypted_secret from vault.decrypted_secrets where id = $1", id_segredo) == ""
    resumos = [r["resumo"] for r in await e2e.pool.fetch("select resumo from agentesia_alteracoes where tabela = 'agentesia_webhooks' "
                                                       "and id_escritorio = $1::uuid order by criado_em", e2e.ids["escritorio"])]
    assert len(resumos) == 2 and "criado" in resumos[0] and "excluído" in resumos[1] and "/clientes" not in " ".join(resumos)
