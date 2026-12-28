"""A fila do contrato com 2 ou 3 modelos (criança, adulto, a rogo), nas duas ferramentas de assinatura. As APIs são de mentira:
nenhum contrato real sai daqui."""
import json
import os
import uuid

import httpx
import pytest

from app.acoes import Executor
from app.canal.helena_conta import HelenaConta
from app.canal.tramitasign import TramitaSign
from app.canal.zapsign import ZapSign
from app.contrato import dados as cdados
from app.contrato import escolha, servico
from db.testes.tramitasign_falso import TramitaFalso
from tests.test_contrato import FATOS

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")

TITULAR, CRIANCA, ROGO = "529.982.247-25", "111.444.777-35", "987.654.321-00"
BASE = {k: v for k, v in FATOS.items()}
DO_CASO = {
    "crianca": {**BASE, "beneficiario_relacao": "filho", "beneficiario_idade": 9, "nome_menor": "Caio Souza Lima", "cpf_menor": CRIANCA},
    "adulto": {**BASE, "beneficiario_relacao": "proprio", "beneficiario_idade": 40},
    "a_rogo": {**BASE, "beneficiario_relacao": "pai_mae", "beneficiario_idade": 70, "titular_assina": "nao_sabe",
               "rogo_nome": "Ana Paula Souza", "rogo_cpf": ROGO, "rogo_parentesco": "filha"},
}
MODELO = {"zapsign": {"crianca": "m-crianca", "adulto": "m-adulto", "a_rogo": "m-rogo"},
          "tramitasign": {"crianca": "304", "adulto": "302", "a_rogo": "303"}}
TESTEMUNHAS = {"zapsign": [{"nome": "Bia Costa", "email": "bia@exemplo.com"}, {"nome": "Leo Dias", "email": "leo@exemplo.com"}],
               "tramitasign": [{"id_usuario": "user_1", "nome": "Dra. Ana Souza"}, {"id_usuario": "user_2", "nome": "Bruno Lima"}]}


class ZapFalsa:
    def __init__(self):
        self.docs, self.recusa_testemunha, self.fora, self.p = {}, False, False, uuid.uuid4().hex[:6]

    def __call__(self, pedido):
        partes = pedido.url.path.strip("/").split("/")
        corpo = json.loads(pedido.content) if pedido.content else {}
        if pedido.url.path == "/api/v1/models/create-doc/":
            token = f"doc{self.p}-{len(self.docs) + 1}"
            self.docs[token] = {"token": token, "status": "pending", "modelo": corpo["template_id"], "data": corpo["data"], "signers": [
                {"token": f"s-{token}", "name": corpo["signer_name"], "status": "new", "sign_url": f"https://z/{token}"}]}
            return httpx.Response(200, json=self.docs[token])
        if partes[-1] == "add-signer":
            if self.fora:
                return httpx.Response(503, json={})
            if self.recusa_testemunha:
                return httpx.Response(400, json={"message": "e-mail inválido"})
            doc = self.docs[partes[3]]
            doc["signers"].append({"token": corpo["email"], "name": corpo["name"], "email": corpo["email"], "status": "new"})
            return httpx.Response(200, json=doc["signers"][-1])
        if partes[-1] == "refuse":
            self.docs[corpo["doc_token"]]["status"] = "refused"
            return httpx.Response(200, json={})
        if partes[2] == "docs" and partes[3] in self.docs:
            return httpx.Response(200, json=self.docs[partes[3]])
        return httpx.Response(200, json={})


class Conta:
    """Um escritório de BPC com os modelos pedidos, um lead e a fila."""

    async def abrir(self, provedor, casos=("crianca", "adulto", "a_rogo"), testemunhas=True):
        from app.banco.postgres import RepositorioPostgres
        self.provedor, self.repo = provedor, await RepositorioPostgres.conectar(URL, max_conexoes=1)
        self.pool = p = self.repo._pool
        await p.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        self.esc = await p.fetchval("insert into agentesia_escritorios (nome) values ('BPC') returning id")
        canal = await p.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado, id_canal_helena) values ($1, $2, $3) returning id",
                                 self.esc, "5511" + str(uuid.uuid4().int)[:9], "ch-" + uuid.uuid4().hex[:6])
        self.agente = await p.fetchval(
            "insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config) values ($1, $2, 'Júlia', 'catalogo', $3::jsonb) returning id",
            self.esc, canal, json.dumps({"funcoes": {"contrato_zapsign": True}, "catalogo": {"slug": "bpc-loas-geral"}}))
        etapa = {}
        for n, codigo in enumerate(("contratos", "assinatura", "contrato_assinado")):
            etapa[codigo] = await p.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo, principal) values ($1, $2, $3, $4, $5) returning id",
                                             self.agente, codigo, n, "terminal" if n == 2 else "conversa", n == 0)
        ids = MODELO[provedor]
        campos = [] if provedor == "tramitasign" else [{"variavel": "NOME", "campo": "nome"}]
        item = {"id_modelo": ids[casos[0]], "nome": casos[0], "id_agente": str(self.agente), "mapeamento": campos,
                "casos": {c: {"id_modelo": ids[c], "nome": f"Modelo {c}", "mapeamento": campos, "obrigatorios": ["nome", "cpf"]} for c in casos}}
        config = {"modelos": [item], **({"testemunhas": TESTEMUNHAS[provedor]} if testemunhas else {}),
                  **({"ativo": True, "id_usuario": "user_1"} if provedor == "tramitasign" else {})}
        for tipo, conf in (("helena", {}), (provedor, config)):
            s = await p.fetchval("select vault.create_secret($1, 'teste')", "chave-" + uuid.uuid4().hex)
            await p.execute("insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao, config) values ($1, $2, $3, 'ok', $4::jsonb)",
                            self.esc, tipo, s, json.dumps(conf))
        contato = await p.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, 'Ana', '5511988887777') returning id", self.esc)
        self.lead = await p.fetchval(
            "insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena) values ($1, $2, $3, $4, $5, 's') returning id",
            self.esc, contato, canal, self.agente, etapa["contratos"])
        self.zap, self.tramita, self.mensagens, self.notas = ZapFalsa(), TramitaFalso(leituras_ate_o_link=1), [], []

        self.tramita.numero = uuid.uuid4().int % 10**9              # ids únicos: o banco de teste é reaproveitado

        def helena(pedido):
            corpo = json.loads(pedido.content) if pedido.content else {}
            if pedido.url.path.endswith("/message"):
                self.mensagens.append(corpo.get("text") or "")
            if pedido.url.path.endswith("/note"):
                self.notas.append(corpo.get("text") or "")
            return httpx.Response(200, json={"id": "m"})

        def http(f):
            return httpx.AsyncClient(transport=httpx.MockTransport(f))
        self.executor = Executor(p, "https://api.helena.run", helena_por_token=lambda t, u: HelenaConta(t, u, http(helena)),
                                 zapsign_por_token=lambda t, u: ZapSign(t, u, http(self.zap)),
                                 tramitasign_por_token=lambda t, usuario: TramitaSign(t, http=http(self.tramita), id_usuario=usuario))
        return self

    async def pedir(self, fatos):
        await self.pool.execute("delete from agentesia_lead_fatos where id_lead = $1", self.lead)
        for k, v in fatos.items():
            await self.pool.execute("insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, fonte) values ($1, $2, $3, $4::jsonb, 'extrator')",
                                    self.esc, self.lead, k, json.dumps(v))
        casos = escolha.modelos_por_caso(await self.repo.config_zapsign(str(self.esc)), str(self.agente))
        dados, erros = escolha.conferir(fatos, "5511988887777", None, casos)
        assert not erros, erros
        h = cdados.hash_dados(dados)
        await self.acao("gerar_contrato", {"dados": dados, "hash": h})

    async def acao(self, tipo, dados):
        await self.repo.enfileirar_acoes(id_escritorio=str(self.esc), id_lead=str(self.lead), id_turno=None, acoes=[
            {"tipo": tipo, "chave_unica": f"{self.lead}:{uuid.uuid4()}", "dados": dados}])
        for _ in range(4):
            await self.executor.rodar_uma_vez()

    async def contratos(self):
        return [dict(x) for x in await self.pool.fetch("select * from agentesia_contratos where id_lead = $1 order by versao", self.lead)]

    async def resultado(self):
        return await self.pool.fetchval("select resultado->>'situacao' from agentesia_acoes where id_lead = $1 and tipo = 'gerar_contrato' order by criado_em desc limit 1", self.lead)


@pytest.fixture
async def conta():
    c = Conta()
    yield c
    await c.repo.fechar()


@pytest.mark.parametrize("provedor", ["zapsign", "tramitasign"])
@pytest.mark.parametrize("caso", ["crianca", "adulto", "a_rogo"])
async def test_cada_caso_sai_com_o_seu_modelo(conta, provedor, caso):
    await conta.abrir(provedor)
    await conta.pedir(DO_CASO[caso])
    [feito] = await conta.contratos()
    assert (feito["situacao"], feito["id_modelo"]) == ("gerado", MODELO[provedor][caso])
    assert json.loads(feito["dados"])["caso"] == caso
    assert any(feito["link"] in m for m in conta.mensagens)
    nota = "\n".join(conta.notas)
    assert f"Modelo usado: {escolha.NOMES[caso]}" in nota and "Por quê:" in nota
    if provedor == "zapsign":
        nomes = [s["name"] for s in conta.zap.docs[feito["id_documento_externo"]]["signers"]]
    else:
        envelope = conta.tramita.envelopes[int(feito["id_documento_externo"])]
        nomes = [s["full_name"] for s in envelope["signers"]]
        # O cliente do contrato continua sendo o titular, mesmo quando outra pessoa assina.
        titular = conta.tramita.clientes[next(iter(conta.tramita.documentos.values()))["customer_id"]]
        assert titular["cpf_cnpj"] == cdados._digitos(feito_cpf(feito))
    if caso == "a_rogo":
        assert nomes == ["Ana Paula Souza", *(t["nome"] for t in TESTEMUNHAS[provedor])] and "testemunha" in nota
    else:
        assert len(nomes) == 1


def feito_cpf(contrato):
    return json.loads(contrato["dados"])["cpf"]


@pytest.mark.parametrize("provedor", ["zapsign", "tramitasign"])
async def test_sem_o_modelo_do_caso_segura_e_avisa(conta, provedor):
    await conta.abrir(provedor, casos=("crianca", "adulto"))
    await conta.pedir(DO_CASO["a_rogo"])
    assert await conta.resultado() == "sem_modelo_do_caso" and not await conta.contratos()
    assert any("A rogo" in n and "Escolha o modelo" in n for n in conta.notas)


@pytest.mark.parametrize("provedor", ["zapsign", "tramitasign"])
async def test_a_rogo_sem_testemunhas_nao_sai(conta, provedor):
    await conta.abrir(provedor, testemunhas=False)
    await conta.pedir(DO_CASO["a_rogo"])
    assert not await conta.contratos() and any("duas testemunhas" in n for n in conta.notas)


async def test_testemunha_recusada_nao_manda_o_link(conta):
    await conta.abrir("zapsign")
    conta.zap.recusa_testemunha = True
    await conta.pedir(DO_CASO["a_rogo"])
    [feito] = await conta.contratos()
    assert feito["situacao"] == "substituido" and not any("https://z/" in m for m in conta.mensagens)
    assert any("não aceitou" in n for n in conta.notas)


@pytest.mark.parametrize("provedor", ["zapsign", "tramitasign"])
async def test_idade_corrigida_cancela_o_errado_e_sai_o_certo(conta, provedor):
    await conta.abrir(provedor)
    await conta.pedir(DO_CASO["crianca"])
    await conta.acao("largar_contrato", {"caso": "", "motivo": "tem 19 anos"})
    [errado] = await conta.contratos()
    assert errado["situacao"] == "substituido" and any("foi cancelado" in n and "19 anos" in n for n in conta.notas)
    if provedor == "zapsign":
        assert conta.zap.docs[errado["id_documento_externo"]]["status"] == "refused"
    else:
        assert conta.tramita.envelopes[int(errado["id_documento_externo"])]["status"] == "cancelado"
    await conta.pedir({**DO_CASO["adulto"], "beneficiario_idade": 19})
    assert (await conta.contratos())[-1]["id_modelo"] == MODELO[provedor]["adulto"]


async def test_ja_assinou_o_de_crianca_e_corrigiu_para_adulto(conta):
    await conta.abrir("zapsign")
    await conta.pedir(DO_CASO["crianca"])
    await conta.pool.execute("update agentesia_contratos set situacao = 'assinado' where id_lead = $1", conta.lead)
    await conta.pedir(DO_CASO["adulto"])
    assert await conta.resultado() == "assinado_de_outro_caso" and len(await conta.contratos()) == 1
    assert any("já assinou um contrato" in n for n in conta.notas)


async def test_contrato_antigo_sem_caso_vale_pelos_campos(conta):
    await conta.abrir("zapsign")
    await conta.pedir(DO_CASO["adulto"])
    await conta.pool.execute("update agentesia_contratos set dados = dados - 'caso' where id_lead = $1", conta.lead)
    assert await servico.substituir_de_outro_caso(conta.pool, id_lead=str(conta.lead), caso="adulto") == []
    atual = await conta.repo.contrato_do_lead(str(conta.lead))
    assert atual["caso"] == "adulto" and not atual["com_caso"]


async def test_corrigiu_enquanto_o_tramitasign_preparava_o_link(conta):
    await conta.abrir("tramitasign")
    conta.tramita.leituras_ate_o_link = 99
    await conta.pedir(DO_CASO["a_rogo"])
    [errado] = list(conta.tramita.envelopes)
    conta.tramita.leituras_ate_o_link = 1
    # Quem ia assinar a rogo na verdade lê e assina: a mesma ação volta da espera e não pode aproveitar aquele envelope.
    await conta.pool.execute("update agentesia_lead_fatos set valor = '\"sim\"'::jsonb where id_lead = $1 and chave = 'titular_assina'", conta.lead)
    for volta in range(4):
        if volta == 2:                                          # antes disso o envelope está em preparação e não aceita cancelar
            conta.tramita.envelopes[errado]["status"] = "aguardando_assinaturas"
        await conta.pool.execute("update agentesia_acoes set proxima_em = now() - interval '1 second' where id_lead = $1 and situacao = 'pendente'", conta.lead)
        await conta.executor.rodar_uma_vez()
    assert conta.tramita.envelopes[errado]["status"] == "cancelado"
    [feito] = [c for c in await conta.contratos() if c["situacao"] == "gerado"]
    assert feito["id_modelo"] == MODELO["tramitasign"]["adulto"] and int(feito["id_documento_externo"]) != errado


async def test_segundo_pedido_termina_o_que_o_primeiro_deixou(conta):
    """A ZapSign caiu ao pôr as testemunhas e o lead confirmou de novo: o link só sai com as duas no contrato."""
    await conta.abrir("zapsign")
    conta.zap.fora = True
    await conta.pedir(DO_CASO["a_rogo"])
    assert not any("https://z/" in m for m in conta.mensagens)
    conta.zap.fora = False
    await conta.pedir(DO_CASO["a_rogo"])
    [doc] = conta.zap.docs.values()
    assert len(doc["signers"]) == 3 and sum("https://z/" in m for m in conta.mensagens) == 1


async def test_corrigiu_a_idade_enquanto_gerava(conta):
    await conta.abrir("zapsign")

    await conta.pool.execute("delete from agentesia_lead_fatos where id_lead = $1", conta.lead)
    mudou = conta.executor._caso_mudou_na_geracao

    async def no_meio(*a):
        await conta.pool.execute("update agentesia_lead_fatos set valor = '19'::jsonb where id_lead = $1 and chave = 'beneficiario_idade'", conta.lead)
        await conta.pool.execute("update agentesia_lead_fatos set valor = '\"proprio\"'::jsonb where id_lead = $1 and chave = 'beneficiario_relacao'", conta.lead)
        return await mudou(*a)
    conta.executor._caso_mudou_na_geracao = no_meio
    await conta.pedir(DO_CASO["crianca"])
    [errado] = await conta.contratos()
    assert errado["situacao"] == "substituido" and not any("https://z/" in m for m in conta.mensagens)
    assert await conta.repo.contrato_largado(str(conta.lead), errado["dados_hash"])
