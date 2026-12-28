"""Painel de comandos da equipe LawChat (app/comandos, app/gestao/rotas_comandos.py): só a equipe entra, uma conta não alcança
o lead de outra, o clique repetido não faz duas vezes e cada comando fica no histórico.

Os testes com banco só rodam com AGENTESIA_TESTE_PG_URL (ver tests/test_postgres.py). A resposta da IA de ponta a ponta está
em tests/test_comandos_e2e.py e o follow-up em tests/test_comandos_followup.py.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.comandos import acesso, registro
from app.comandos import lead as do_lead
from app.gestao import rotas, rotas_comandos, seguranca

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
SENHA = "senha-de-teste-123"
ETAPAS = (("sdr", "conversa"), ("closer", "conversa"), ("contratos", "conversa"), ("assinatura", "conversa"),
          ("desqualificado", "conversa"), ("contrato_assinado", "terminal"))
FOLLOWUP = {"ativo": True, "horario": {"inicio": 0, "fim": 24, "dias": [0, 1, 2, 3, 4, 5, 6]}, "intervalo_minimo_min": 5,
            "passos": [{"apos_horas": 1, "modo": "ia"}, {"apos_horas": 24, "modo": "ia"}]}


@functools.lru_cache
def _hash(senha: str) -> str:
    return seguranca.gerar_hash(senha)


def agora() -> datetime:
    return datetime.now(timezone.utc)


class Painel:
    """O sistema principal com as rotas do painel e as dos comandos, e o que a tela manda."""

    def __init__(self, repo: Any, app: FastAPI, http: httpx.AsyncClient) -> None:
        self.repo, self.pool, self.app, self.http = repo, repo._pool, app, http
        self.token = ""

    # ------------------------------------------------------------------ dados
    async def conta(self, nome: str = "Escritório de Teste", *, tipo: str = "nao_oficial", followup: dict | None = None,
                    config: dict | None = None) -> dict[str, Any]:
        conta = str(uuid.uuid4())
        esc = await self.pool.fetchval(
            "insert into agentesia_escritorios (nome, id_conta_helena) values ($1, $2::uuid) returning id::text", nome, conta)
        canal = await self.pool.fetchval(
            """insert into agentesia_canais (id_escritorio, numero_normalizado, id_canal_helena, tipo)
               values ($1::uuid, $2, $3, $4) returning id::text""", esc, "5511" + str(uuid.uuid4().int)[:9], "ch-" + uuid.uuid4().hex[:8], tipo)
        agente = await self.pool.fetchval(
            """insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, config, situacao, modo)
               values ($1::uuid, $2::uuid, 'Júlia', 'catalogo', $3::jsonb, 'ativo', 'producao') returning id::text""",
            esc, canal, json.dumps({"followup": {**FOLLOWUP, **(followup or {})}, **(config or {})}))
        for ordem, (codigo, tipo_etapa) in enumerate(ETAPAS):
            await self.pool.execute(
                """insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo, principal, instrucao)
                   values ($1::uuid, $2, $3, $4, $5, 'Fale com carinho.')""", agente, codigo, ordem, tipo_etapa, ordem == 0)
        return {"id": esc, "conta": conta, "canal": canal, "agente": agente}

    async def lead(self, conta: dict[str, Any], *, etapa: str | None = "sdr", nome: str = "Maria Souza", **campos: Any) -> dict[str, str]:
        telefone, sessao = "55119" + str(uuid.uuid4().int)[:8], "sessao-" + uuid.uuid4().hex[:10]
        contato = await self.pool.fetchval(
            "insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1::uuid, $2, $3) returning id",
            conta["id"], nome, telefone)
        lead = await self.pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_sessao_helena, id_etapa)
               values ($1::uuid, $2, $3::uuid, $4::uuid, $5, (select id from agentesia_agente_etapas where id_agente = $4::uuid and codigo = $6))
               returning id::text""", conta["id"], contato, conta["canal"], conta["agente"], sessao, etapa)
        await self.mudar(lead, **campos)
        return {"id": lead, "sessao": sessao, "telefone": telefone, "conta": conta["conta"], "escritorio": conta["id"]}

    async def mudar(self, id_lead: str, **campos: Any) -> None:
        for campo, valor in campos.items():
            await self.pool.execute(f"update agentesia_leads set {campo} = $2 where id = $1::uuid", id_lead, valor)

    async def mensagem(self, lead: dict[str, str], autor: str, texto: str, ha_min: float = 0, *, tratada: bool = False,
                       situacao: str = "enviada") -> str:
        """tratada: a mensagem já entrou num turno da IA (saiu da fila)."""
        quando = agora() - timedelta(minutes=ha_min)
        turno = await self.pool.fetchval(
            """insert into agentesia_turnos (id_escritorio, id_lead, modo, contexto, situacao, iniciado_em, concluido_em)
               values ($1::uuid, $2::uuid, 'producao', '{}'::jsonb, 'respondido', $3, $3) returning id""",
            lead["escritorio"], lead["id"], quando) if tratada else None
        id_mensagem = await self.pool.fetchval(
            """insert into agentesia_mensagens (id_escritorio, id_lead, id_turno, autor, texto, enviada_em, situacao_envio)
               values ($1::uuid, $2::uuid, $3, $4, $5, $6, $7) returning id::text""", lead["escritorio"], lead["id"], turno, autor, texto,
            quando, "recebida" if autor == "lead" else situacao)
        if autor in ("lead", "ia"):
            await self.mudar(lead["id"], **{"ultima_mensagem_lead_em" if autor == "lead" else "ultima_resposta_ia_em": quando})
        return id_mensagem

    async def pessoa(self, papel: str, conta: dict[str, Any] | None = None, **campos: Any) -> dict[str, str]:
        email = f"{papel}-{uuid.uuid4().hex[:8]}@exemplo.test"
        id_usuario = await self.pool.fetchval(
            """insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio, trocar_senha)
               values ($1, $2, $3, $4, $5::uuid, $6) returning id::text""", email, papel.replace("_", " ").title(), _hash(SENHA), papel,
            conta["id"] if conta else None, campos.get("trocar_senha", False))
        return {"id": id_usuario, "email": email}

    async def do_lead(self, id_lead: str) -> dict[str, Any]:
        return dict(await self.pool.fetchrow(
            """select l.*, e.codigo as etapa from agentesia_leads l left join agentesia_agente_etapas e on e.id = l.id_etapa
                where l.id = $1::uuid""", id_lead))

    async def historico(self, id_lead: str) -> list[dict[str, Any]]:
        linhas = [dict(r) for r in await self.pool.fetch(
            "select * from agentesia_alteracoes where id_registro = $1::uuid order by criado_em", id_lead)]
        for linha in linhas:
            for campo in ("antes", "depois"):
                linha[campo] = json.loads(linha[campo]) if isinstance(linha[campo], str) else linha[campo]
        return linhas

    async def followups(self, id_lead: str) -> list[dict[str, Any]]:
        return [dict(r) for r in await self.pool.fetch(
            "select * from agentesia_followups where id_lead = $1::uuid order by criado_em", id_lead)]

    # ------------------------------------------------------------------ a tela
    async def entrar(self, email: str, senha: str = SENHA, **mais: Any) -> httpx.Response:
        return await self.http.post("/api/comandos/entrar", json={"email": email, "senha": senha, **mais})

    async def equipe(self) -> dict[str, str]:
        """Alguém da equipe LawChat logado no painel de comandos."""
        pessoa = await self.pessoa("admin_lawchat")
        resposta = await self.entrar(pessoa["email"])
        assert resposta.status_code == 200, resposta.text
        self.token = resposta.json()["token"]
        return pessoa

    async def pedir(self, rota: str, lead: dict[str, str] | None = None, *, token: str | None = None, **corpo: Any) -> httpx.Response:
        if lead:
            corpo = {"conversa": {"conta": lead["conta"], "sessao": lead["sessao"]}, "id_lead": lead["id"], **corpo}
        cabecalhos = {"authorization": f"Bearer {self.token if token is None else token}"}
        return await self.http.post(f"/api/comandos/{rota}", json=corpo, headers=cabecalhos)

    async def previa(self, lead: dict[str, str], funcao: str, **dados: Any) -> dict[str, Any]:
        resposta = await self.pedir("previa", lead, funcao=funcao, dados=dados)
        assert resposta.status_code == 200, resposta.text
        return resposta.json()

    async def executar(self, lead: dict[str, str], funcao: str, *, chave: str | None = None, visto: dict | None = None,
                       **dados: Any) -> httpx.Response:
        if visto is None:
            visto = (await self.previa(lead, funcao, **dados))["visto"]
        return await self.pedir("executar", lead, funcao=funcao, dados=dados, visto=visto, chave=chave or str(uuid.uuid4()))


@pytest.fixture
async def painel(monkeypatch):
    from app.banco.postgres import RepositorioPostgres
    from app.config import Configuracao
    from app.gestao.repositorio import RepositorioGestao

    # Uma conexão só (o banco de teste não aceita duas): num computador ocupado, os prazos de produção estouram na fila.
    monkeypatch.setenv("AGENTESIA_BANCO_ESPERA_S", "60")
    monkeypatch.setenv("AGENTESIA_BANCO_COMANDO_S", "60")
    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    app = FastAPI()
    app.include_router(rotas.api)
    app.include_router(rotas_comandos.api)
    app.state.gestao = RepositorioGestao(repo._pool)
    app.state.assinador = seguranca.Assinador("segredo-de-teste")
    app.state.atendimento = None
    app.state.cfg = Configuracao(banco_url=URL, helena_url="https://api.helena.falsa", modelo_padrao="falso", modelo_falso=True,
                                 espera_minima_s=0, espera_maxima_s=0, espera_padrao_s=0, segundos_por_letra=0, max_reprocessos=2)
    rotas._FALHAS_LOGIN.clear()
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://painel")
    try:
        yield Painel(repo, app, http)
    finally:
        rotas._FALHAS_LOGIN.clear()
        await http.aclose()
        await repo.fechar()


# ============================================================================ sem banco
def test_as_rotas_ficam_so_no_painel_e_a_leitura_nao_apaga_os_caches():
    from app.gestao import cache_curto
    from app.servidor import criar_app, rotas_montadas
    todas = {r.path for r in rotas_comandos.api.routes}
    assert todas <= rotas_montadas(criar_app("painel"))
    assert not todas & rotas_montadas(criar_app("ia"))
    # Só o executar muda dado: as outras não podem zerar o cache do painel de quem está trabalhando.
    assert todas - cache_curto._NAO_ALTERAM == {"/api/comandos/executar", "/api/comandos/situacao"}


def test_toda_funcao_tem_o_que_a_bolinha_precisa():
    assert [f.id for f in registro.FUNCOES][:6] == ["reexecutar", "ativar_ia", "desativar_ia", "mudar_etapa", "agendar_followup",
                                                    "cancelar_followup"]
    assert len(registro.POR_ID) == len(registro.FUNCOES)
    for f in registro.FUNCOES:
        assert f.nome and f.frase and f.icone and f.cor.startswith("#")
        assert f.consulta or f.olha, "comando sem olha executa sem saber se o lead mudou"


def test_so_pulsa_a_bolinha_que_resolve():
    def tons(**campos: Any) -> dict[str, str]:
        lead = {"estado": "ativo", "fala_em": agora(), "sem_resposta": True, "respondendo": False, "etapa": None, "esperando": 1,
                "followup_id": None, "followup_em": None, **campos}
        return {f.id: f.legenda(lead)[1] for f in registro.FUNCOES}
    assert (tons()["reexecutar"], tons()["ativar_ia"]) == ("atencao", "apagada")
    parado = tons(estado="pausado")
    assert (parado["reexecutar"], parado["ativar_ia"], parado["desativar_ia"]) == ("normal", "atencao", "apagada")
    # Contrato assinado (ou outro encerramento) com mensagem do lead: é da equipe, nada a religar.
    assert "atencao" not in {tom for f, tom in tons(estado="encerrado").items() if f != "mudar_etapa"}
    assert tons(fala_em=None, sem_resposta=False)["reexecutar"] == "apagada"


# ============================================================================ acesso
@pg
async def test_cliente_nao_abre_nem_chama_os_comandos(painel: Painel):
    conta = await painel.conta()
    lead = await painel.lead(conta)
    await painel.mensagem(lead, "lead", "oi, e aí?", 3)
    antes = await painel.do_lead(lead["id"])
    corpos = {"abrir": {}, "previa": {"funcao": "desativar_ia"}, "andamento": {"desde": agora().isoformat()},
              "executar": {"funcao": "desativar_ia", "chave": str(uuid.uuid4()), "visto": {}}}

    async def ninguem_passa(token: str, status: int) -> None:
        for rota, corpo in corpos.items():
            resposta = await painel.pedir(rota, lead, token=token, **corpo)
            assert resposta.status_code == status, (rota, resposta.text)
            assert "Maria" not in resposta.text and lead["telefone"] not in resposta.text
        # Nem fica sabendo se a conta existe.
        assert (await painel.pedir("abrir", {**lead, "conta": str(uuid.uuid4())}, token=token)).status_code == status

    await ninguem_passa("", 401)
    await ninguem_passa("inventado.123.abc", 401)
    for papel in ("gestor", "atendente"):
        pessoa = await painel.pessoa(papel, conta)
        # A senha dele é boa, mas aqui não entra.
        recusado = await painel.entrar(pessoa["email"])
        assert recusado.status_code == 403 and recusado.json()["detail"] == acesso.SO_LAWCHAT and "token" not in recusado.json()
        # Logado no painel dele (cookie no navegador) e com o token da própria sessão: também não.
        assert (await painel.http.post("/api/entrar", json={"email": pessoa["email"], "senha": SENHA})).status_code == 200
        await ninguem_passa("", 401)
        await ninguem_passa(painel.app.state.assinador.criar(pessoa["id"]), 401)
        await ninguem_passa(painel.app.state.assinador.criar(pessoa["id"], suporte=True), 401)
        # Nem com um token assinado para este painel (a pessoa era da equipe e deixou de ser).
        do_cliente = acesso._assinador(painel.app.state.assinador).criar(f"{pessoa['id']}.{acesso._marca(_hash(SENHA))}")
        await ninguem_passa(do_cliente, 403)
        painel.http.cookies.clear()
    assert await painel.do_lead(lead["id"]) == antes and not await painel.historico(lead["id"])


@pg
async def test_a_senha_lawchat_da_conta_nao_abre_este_painel(painel: Painel, monkeypatch):
    """No painel ela abre o usuário do cliente para manutenção (21/12). Aqui é preciso ser a própria pessoa da equipe."""
    from app.gestao import acesso_senha
    conta = await painel.conta()
    gestor = await painel.pessoa("gestor", conta)

    async def e_a_da_conta(_repo, _escritorio, senha):
        return senha == "senha-lawchat-da-conta"
    monkeypatch.setattr(acesso_senha, "conferir_lawchat", e_a_da_conta)
    assert (await painel.http.post("/api/entrar", json={"email": gestor["email"], "senha": "senha-lawchat-da-conta"})).status_code == 200
    assert (await painel.entrar(gestor["email"], "senha-lawchat-da-conta")).status_code == 401


@pg
async def test_o_acesso_da_equipe_cai_na_hora_e_o_token_nao_abre_o_painel(painel: Painel):
    lead = await painel.lead(await painel.conta())
    pessoa = await painel.equipe()

    async def abre() -> int:
        return (await painel.pedir("abrir", lead)).status_code
    assert await abre() == 200
    # 12 h, ou 7 dias em "Manter conectado".
    guardado = (await painel.entrar(pessoa["email"], guardar=True)).json()["token"]
    horas = [(acesso._assinador(painel.app.state.assinador).ler(t).expira_em - time.time()) / 3600 for t in (painel.token, guardado)]
    assert 11.9 < horas[0] <= 12 and 167 < horas[1] <= 168
    # O token daqui não vale nas rotas do painel.
    for cabecalhos in ({"authorization": f"Bearer {painel.token}"}, {"cookie": f"{rotas.COOKIE}={painel.token}"}):
        assert (await painel.http.get("/api/eu", headers=cabecalhos)).status_code == 401
    # Trocou a senha, foi desativada, deixou de ser da equipe: o token guardado no navegador para na hora.
    await painel.pool.execute("update agentesia_usuarios set senha_hash = $2 where id = $1::uuid", pessoa["id"], _hash("outra-senha-123"))
    assert await abre() == 401
    await painel.pool.execute("update agentesia_usuarios set senha_hash = $2 where id = $1::uuid", pessoa["id"], _hash(SENHA))
    assert await abre() == 200
    await painel.pool.execute("update agentesia_usuarios set ativo = false where id = $1::uuid", pessoa["id"])
    assert await abre() == 401 and (await painel.entrar(pessoa["email"])).status_code == 401
    # Vencido, e letra que nem token pode ter.
    assert (await painel.http.post("/api/comandos/abrir", json={"conversa": {}}, headers={"authorization": "Bearer a.é".encode()})).status_code == 401
    vencido = acesso._assinador(painel.app.state.assinador).criar(f"{pessoa['id']}.{acesso._marca(_hash(SENHA))}", -10)
    assert (await painel.pedir("abrir", lead, token=vencido)).status_code == 401


@pg
async def test_senha_provisoria_e_tentativas_erradas(painel: Painel):
    provisoria = await painel.pessoa("dono_lawchat", trocar_senha=True)
    resposta = await painel.entrar(provisoria["email"])
    assert resposta.status_code == 403 and "provisória" in resposta.json()["detail"]
    pessoa = await painel.pessoa("dono_lawchat")
    assert (await painel.entrar(pessoa["email"].upper())).status_code == 200
    for _ in range(10):
        assert (await painel.entrar(pessoa["email"], "errada")).status_code == 401
    assert (await painel.entrar(pessoa["email"])).status_code == 429                      # a certa também espera
    # É o mesmo limite do painel: errar aqui não dá mais tentativas lá.
    assert (await painel.http.post("/api/entrar", json={"email": pessoa["email"], "senha": SENHA})).status_code == 429


@pg
async def test_uma_conta_nao_alcanca_lead_de_outra(painel: Painel):
    conta_a, conta_b = await painel.conta("Conta A"), await painel.conta("Conta B")
    a, b = await painel.lead(conta_a, nome="Ana da A"), await painel.lead(conta_b, nome="Beto da B")
    await painel.equipe()
    # Conta A na tela com o id do lead da B.
    trocado = {**a, "id": b["id"]}
    for rota, corpo in (("previa", {"funcao": "desativar_ia"}),
                        ("executar", {"funcao": "desativar_ia", "chave": str(uuid.uuid4()), "visto": {}})):
        assert (await painel.pedir(rota, trocado, **corpo)).status_code == 409
    assert (await painel.pedir("andamento", trocado, desde=agora().isoformat())).status_code == 404
    # O atendimento da B aberto com a conta A: não acha, e não diz de quem é.
    resposta = await painel.pedir("abrir", {**b, "conta": a["conta"]})
    assert resposta.status_code == 404 and "Beto" not in resposta.text
    assert (await painel.do_lead(b["id"]))["estado"] == "ativo"
    # A foto do lead, sozinha, também só sai dentro da conta dele (a segunda tranca).
    assert (await do_lead.carregar(painel.pool, conta_b["id"], b["id"]))["nome"] == "Beto da B"
    assert await do_lead.carregar(painel.pool, conta_a["id"], b["id"]) is None
    # Sem conta, conta que não é número de conta, conta desconhecida, variável do link que a Helena não preencheu.
    for conta, status in (("", 400), ("-" * 36, 400), ("{{companyId}}", 400), (str(uuid.uuid4()), 404)):
        assert (await painel.pedir("abrir", {**a, "conta": conta})).status_code == status
    assert (await painel.pedir("abrir", {**a, "sessao": "{{sessionId}}"})).status_code == 400


@pg
async def test_abrir_mostra_o_lead_as_etapas_e_as_bolinhas(painel: Painel):
    conta = await painel.conta("Souza Advocacia")
    lead = await painel.lead(conta, etapa="closer")
    await painel.mensagem(lead, "lead", "Quanto vocês cobram?", 12)
    await painel.equipe()
    corpo = (await painel.pedir("abrir", lead)).json()
    assert corpo["escritorio"] == "Souza Advocacia" and corpo["usuario"] == "Admin Lawchat"
    assert {**corpo["lead"], "ultima": None} == {
        "id": lead["id"], "nome": "Maria Souza", "telefone": f"({lead['telefone'][2:4]}) *****-{lead['telefone'][-4:]}", "agente": "Júlia",
        "ia": "Ligada", "ia_motivo": "", "ia_tom": "bom", "esperando": True, "fala": "Quanto vocês cobram?", "ultima": None}
    assert lead["telefone"] not in json.dumps(corpo)
    assert [e["codigo"] for e in corpo["etapas"]] == [c for c, _ in ETAPAS]
    assert [e["nome"] for e in corpo["etapas"] if e["atual"]] == ["Closer"]
    legendas = {f["id"]: (f["legenda"], f["tom"]) for f in corpo["funcoes"]}
    assert legendas["reexecutar"] == ("Sem resposta", "atencao") and legendas["mudar_etapa"] == ("Está em Closer", "normal")
    assert legendas["ativar_ia"] == ("Já está ligada", "apagada") and legendas["agendar_followup"] == ("Nada marcado", "normal")
    # O mesmo lead pelo contato ou pelo telefone, quando o botão manda outra variável.
    por_telefone = {"conversa": {"conta": lead["conta"], "sessao": "{{sessionId}}", "telefone": lead["telefone"]}}
    assert (await painel.pedir("abrir", **por_telefone)).json()["lead"]["id"] == lead["id"]


# ============================================================================ ver não muda nada
@pg
async def test_ver_a_previa_nao_muda_nada_em_situacao_nenhuma(painel: Painel):
    conta = await painel.conta()
    await painel.equipe()
    ligada, pausada = await painel.lead(conta), await painel.lead(conta, estado="pausado", motivo_estado="desativada_pela_equipe")
    encerrada = await painel.lead(conta, estado="encerrado", motivo_estado="pediu_para_parar", etapa="desqualificado")
    prazo = await painel.lead(conta, estado="pausado", motivo_estado="humano_assumiu", pausado_ate=agora() + timedelta(minutes=20))
    sem_etapa, muda = await painel.lead(conta, etapa=None), await painel.lead(conta)
    for lead in (ligada, pausada, encerrada, prazo, sem_etapa):
        await painel.mensagem(lead, "ia", "Oi! Como foi o acidente?", 90)
        await painel.mensagem(lead, "lead", "caí da moto", 40)

    async def retrato() -> list[Any]:
        ids = [x["id"] for x in (ligada, pausada, encerrada, prazo, sem_etapa, muda)]
        return [await painel.pool.fetch(sql, ids) for sql in (
            "select * from agentesia_leads where id = any($1::uuid[]) order by id",
            "select * from agentesia_mensagens where id_lead = any($1::uuid[]) order by id",
            "select * from agentesia_followups where id_lead = any($1::uuid[]) order by id",
            "select * from agentesia_acoes where id_lead = any($1::uuid[]) order by id",
            "select * from agentesia_eventos where id_lead = any($1::uuid[]) order by id",
            "select * from agentesia_alteracoes where id_registro = any($1::uuid[]) order by id",
            "select * from agentesia_turnos where id_lead = any($1::uuid[]) order by id")]
    antes = await retrato()
    for lead in (ligada, pausada, encerrada, prazo, sem_etapa, muda):
        assert (await painel.pedir("abrir", lead)).status_code == 200
        for funcao in registro.FUNCOES:
            for dados in ({}, {"modo": "pronta", "etapa": "closer", "prazo": "30", "qual": "ia", "mesmo_assim": True, "quando": "lixo"}):
                quadro = await painel.previa(lead, funcao.id, **dados)
                assert quadro["titulo"] and (quadro["pode"] or quadro["impede"] or quadro["campos"] or funcao.consulta), (funcao.id, quadro)
                assert not (quadro["pode"] and quadro["impede"])
    assert await retrato() == antes


# ============================================================================ ligar e desligar
@pg
async def test_desativar_e_ativar_a_ia(painel: Painel):
    lead = await painel.lead(await painel.conta())
    await painel.mensagem(lead, "ia", "Oi!", 60, tratada=True)
    pessoa = await painel.equipe()
    await painel.pool.execute(
        """insert into agentesia_followups (id_escritorio, id_lead, passo, base, agendado_para)
           values ($1::uuid, $2::uuid, 0, now(), now() + interval '1 hour')""", lead["escritorio"], lead["id"])
    quadro = await painel.previa(lead, "desativar_ia")
    assert quadro["pode"] and any("follow-up" in a["texto"] for a in quadro["avisos"])
    r = await painel.executar(lead, "desativar_ia", prazo="0")
    assert r.status_code == 200, r.text
    atual = await painel.do_lead(lead["id"])
    assert (atual["estado"], atual["motivo_estado"], atual["pausado_ate"]) == ("pausado", "desativada_pela_equipe", None)
    assert [f["situacao"] for f in await painel.followups(lead["id"])] == ["cancelado"]
    # Já desligada: diz e não faz; com prazo, troca.
    assert (await painel.previa(lead, "desativar_ia"))["impede"]
    r = await painel.executar(lead, "desativar_ia", prazo="120")
    assert r.status_code == 200 and "Volta sozinha" in r.json()["texto"]
    assert (await painel.executar(lead, "desativar_ia", visto=(await painel.previa(lead, "desativar_ia"))["visto"], prazo="7")).status_code == 400

    # Ativar com o lead esperando: ele entra na fila de resposta na hora.
    await painel.mensagem(lead, "lead", "alguém aí?", 1)
    quadro = await painel.previa(lead, "ativar_ia")
    assert quadro["pode"] and "já responde" in quadro["acontece"][0] and quadro["campos"] == []
    assert [f["texto"] for f in quadro["falas"]] == ["alguém aí?"]
    r = await painel.executar(lead, "ativar_ia")
    assert r.status_code == 200 and r.json()["acompanhar"]
    atual = await painel.do_lead(lead["id"])
    assert (atual["estado"], atual["motivo_estado"]) == ("ativo", None) and atual["responder_apos"]
    assert (await painel.previa(lead, "ativar_ia"))["impede"] == "A IA já está ligada neste lead."

    # Quem, quando, qual lead, antes e depois. Sem nota e sem etiqueta no atendimento (dono, 18/12).
    historico = await painel.historico(lead["id"])
    assert [h["acao"] for h in historico] == ["desligou_ia", "desligou_ia", "religou_ia"]
    assert {str(h["id_usuario"]) for h in historico} == {pessoa["id"]}
    assert historico[0]["depois"]["estado_antes"]["estado"] == "ativo" and historico[0]["depois"]["comando"] == "desativar_ia"
    assert "pela equipe LawChat" in historico[0]["resumo"]
    assert not await painel.pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1::uuid", lead["id"])


@pg
async def test_desativar_quem_ja_esta_parado_por_outro_motivo(painel: Painel):
    """A IA sai da conversa sozinha (o lead pediu uma pessoa, robô...): desativar sem prazo não mudaria nada, e a tela diz."""
    conta = await painel.conta()
    await painel.equipe()
    for motivo in ("pediu_humano", "sinal:analise_humana", "lead_suspeito", "desativada_pela_equipe"):
        lead = await painel.lead(conta, estado="pausado", motivo_estado=motivo)
        quadro = await painel.previa(lead, "desativar_ia")
        assert not quadro["pode"] and "já está desligada" in quadro["impede"], motivo
        assert (await painel.executar(lead, "desativar_ia")).status_code == 409 and not await painel.historico(lead["id"])
        # Com prazo ela passa a voltar sozinha: isso muda, e a prévia avisa.
        quadro = await painel.previa(lead, "desativar_ia", prazo="30")
        assert quadro["pode"] and any("volta sozinha a responder" in a["texto"] for a in quadro["avisos"])
        assert (await painel.executar(lead, "desativar_ia", prazo="30")).status_code == 200
        assert (await painel.do_lead(lead["id"]))["pausado_ate"]
    # A pausa da fala da equipe e o engano ainda voltam sozinhos: desligar de vez muda.
    for campos in ({"motivo_estado": "humano_assumiu", "pausado_ate": agora() + timedelta(hours=2)}, {"motivo_estado": "engano"}):
        lead = await painel.lead(conta, estado="pausado", **campos)
        assert (await painel.previa(lead, "desativar_ia"))["pode"] and (await painel.executar(lead, "desativar_ia")).status_code == 200
        atual = await painel.do_lead(lead["id"])
        assert (atual["motivo_estado"], atual["pausado_ate"]) == ("desativada_pela_equipe", None)


@pg
async def test_ativar_ja_respondendo_o_que_chegou_com_a_ia_desligada(painel: Painel):
    """Desligada sem prazo, o motor dá a mensagem por tratada: ligar não basta para o lead ter resposta."""
    conta = await painel.conta()
    await painel.equipe()

    async def desligado(ha_min: float = 90, motivo: str = "desativada_pela_equipe", estado: str = "pausado", etapa: str = "sdr") -> dict[str, str]:
        lead = await painel.lead(conta, etapa=etapa, estado=estado, motivo_estado=motivo)
        await painel.mensagem(lead, "ia", "Como foi o acidente?", ha_min + 30, tratada=True)
        await painel.mensagem(lead, "lead", "caí da escada", ha_min, tratada=True)
        return lead

    lead = await desligado()
    quadro = await painel.previa(lead, "ativar_ia")
    assert (quadro["campos"][0]["id"], quadro["campos"][0]["valor"]) == ("responder", False)
    assert [f["texto"] for f in quadro["falas"]] == ["caí da escada"] and "não recebe nada agora" in quadro["acontece"][0]
    assert "já responde o que o lead mandou (1 mensagem" in (await painel.previa(lead, "ativar_ia", responder=True))["acontece"][0]
    # Sem marcar: liga e fica quieta. Marcando: a mensagem volta para a fila na mesma hora.
    quieta = await painel.executar(lead, "ativar_ia")
    assert quieta.json()["acompanhar"] is None and quieta.json()["atalho"]["funcao"] == "reexecutar"
    assert (await painel.do_lead(lead["id"]))["responder_apos"] is None
    outro = await desligado()
    respondendo = await painel.executar(outro, "ativar_ia", responder=True)
    assert respondendo.status_code == 200 and respondendo.json()["acompanhar"], respondendo.text
    atual = await painel.do_lead(outro["id"])
    assert atual["estado"] == "ativo" and atual["responder_apos"]
    assert await painel.pool.fetchval("select id_turno is null from agentesia_mensagens where id_lead = $1::uuid and autor = 'lead'", outro["id"])
    assert [h["acao"] for h in await painel.historico(outro["id"])] == ["religou_ia", "reprocessar"]

    # Encerrada também volta respondendo, e para o motor conta como religada pela equipe.
    encerrada = await desligado(estado="encerrado", motivo="encerrado_pela_equipe")
    assert (await painel.executar(encerrada, "ativar_ia", responder=True)).json()["acompanhar"]
    assert await painel.repo.religada_em(encerrada["id"])

    # Não oferece (nem aceita) quando a IA não responderia ou não deveria.
    respondida = await desligado()
    await painel.mensagem(respondida, "humano", "Oi, aqui é a Paula.", 10)
    for nao in (respondida, await desligado(ha_min=60 * 72), await desligado(motivo="pediu_para_parar"), await desligado(etapa="contrato_assinado")):
        assert (await painel.previa(nao, "ativar_ia"))["campos"] == []
        assert (await painel.executar(nao, "ativar_ia", responder=True)).status_code == 409
        assert (await painel.do_lead(nao["id"]))["estado"] == "pausado"
    conta = await painel.conta("Número oficial", tipo="oficial")
    assert (await painel.previa(await desligado(ha_min=60 * 25), "ativar_ia"))["campos"] == []
    assert (await painel.previa(await desligado(ha_min=60 * 20), "ativar_ia"))["campos"]
    # Guardada numa pausa com prazo e já velha para a Meta: avisa que a resposta não chega.
    guardada = await painel.lead(conta, estado="pausado", motivo_estado="desativada_pela_equipe", pausado_ate=agora() + timedelta(hours=1))
    await painel.mensagem(guardada, "lead", "e aí?", 60 * 25)
    assert "a Meta não entrega" in (await painel.previa(guardada, "ativar_ia"))["acontece"][0]
    assert (await painel.previa(await painel.lead(conta, estado="pausado"), "ativar_ia"))["pode"]            # nunca escreveu


@pg
async def test_ativar_diz_a_verdade_quando_a_ia_nao_vai_responder_agora(painel: Painel, monkeypatch):
    from app import horario

    conta = await painel.conta()
    await painel.equipe()

    async def em_pausa(**campos: Any) -> dict[str, str]:
        lead = await painel.lead(conta, estado="pausado", motivo_estado="humano_assumiu", pausado_ate=agora() + timedelta(hours=2), **campos)
        await painel.mensagem(lead, "lead", "e o meu caso?", 20)
        return lead

    # O caso mais comum: a equipe já respondeu o que o lead escreveu na pausa. Ligar basta; a IA só espera a próxima.
    respondida = await em_pausa()
    await painel.mensagem(respondida, "humano", "Já estou vendo, tá?", 10)
    quadro = await painel.previa(respondida, "ativar_ia")
    assert "a equipe já respondeu" in quadro["acontece"][0] and (quadro["avisos"], quadro["falas"], quadro["campos"]) == ([], [], [])
    r = (await painel.executar(respondida, "ativar_ia")).json()
    assert (r["titulo"], r["acompanhar"], r["atalho"]) == ("IA ligada neste lead", None, None) and "quando o lead escrever" in r["texto"]

    # Outra coisa ainda segura a IA: a prévia e o resultado dizem qual.
    terminal = await em_pausa(etapa="contrato_assinado")
    quadro = await painel.previa(terminal, "ativar_ia")
    assert quadro["pode"] and quadro["acontece"] == ["O lead não recebe nada agora."] and "Ligar aqui não basta" in quadro["avisos"][0]["texto"]
    r = (await painel.executar(terminal, "ativar_ia")).json()
    assert r["acompanhar"] is None and r["atalho"] is None and "Ligar aqui não basta" in r["texto"]

    # Escritório fechado: responde quando abrir, e a tela não fica esperando a resposta.
    fechado = await em_pausa()
    monkeypatch.setattr(horario, "decidir", lambda _config, quando=None: ("fora_do_horario", agora() + timedelta(hours=10)))
    quadro = await painel.previa(fechado, "ativar_ia")
    assert "quando o escritório abrir (1 mensagem" in quadro["acontece"][0] and [f["texto"] for f in quadro["falas"]] == ["e o meu caso?"]
    r = (await painel.executar(fechado, "ativar_ia")).json()
    assert r["acompanhar"] is None and "Fora do horário do escritório" in r["texto"]
    assert (await painel.do_lead(fechado["id"]))["responder_apos"]                     # quem segura até abrir é o motor


@pg
async def test_ativar_conversa_encerrada_e_arquivada(painel: Painel):
    conta = await painel.conta()
    await painel.equipe()
    parou = await painel.lead(conta, estado="encerrado", motivo_estado="pediu_para_parar")
    await painel.mensagem(parou, "lead", "pare de me mandar mensagem", 5)
    quadro = await painel.previa(parou, "ativar_ia")
    assert quadro["pode"] and any(a["tom"] == "ruim" and "parar" in a["texto"] for a in quadro["avisos"])
    assert "quando ele escrever" in quadro["acontece"][0]                       # voltar não responde nada sozinho
    assert (await painel.executar(parou, "ativar_ia")).status_code == 200
    atual = await painel.do_lead(parou["id"])
    assert (atual["estado"], atual["motivo_estado"], atual["responder_apos"]) == ("ativo", "devolvido_pela_equipe", None)
    assert (await painel.historico(parou["id"]))[0]["antes"]["estado"] == "encerrado"
    # O motor precisa saber que foi religada: senão uma fala recente da equipe deixa a IA calada na próxima mensagem do lead.
    assert await painel.repo.religada_em(parou["id"])
    # Outro produto assumiu o número: este cadastro não volta.
    arquivado = await painel.lead(conta, estado="encerrado", motivo_estado="produto_trocado")
    quadro = await painel.previa(arquivado, "ativar_ia")
    assert not quadro["pode"] and "arquivado" in quadro["impede"]
    assert (await painel.executar(arquivado, "ativar_ia")).status_code == 409
    assert (await painel.do_lead(arquivado["id"]))["estado"] == "encerrado"


# ============================================================================ etapa
@pg
async def test_mudar_etapa_mostra_o_que_muda_junto_e_nao_deixa_nota(painel: Painel):
    automacoes = {"etapa:closer": {"coluna_crm": "col-closer", "adicionar_etiquetas": ["🛒 Comercial"], "remover_etiquetas": ["📞 SDR"],
                                   "nota": "🔄 Lead passou para o agente Closer.", "nota_sempre": True}}
    conta = await painel.conta(config={"automacoes": automacoes, "funcoes": {"crm": True, "avisos": True}})
    await painel.pool.execute(
        """insert into agentesia_integracoes (id_escritorio, tipo, situacao, config) values ($1::uuid, 'crm', 'ok', '{"id_painel": "p1"}')""",
        conta["id"])
    await painel.pool.execute(
        """insert into agentesia_crm_espelho (id_escritorio, id_card_helena, id_painel_helena, id_etapa_helena, etapa_titulo, fase)
           values ($1::uuid, $2, 'p1', 'col-closer', 'Comercial 🛒', 'negociacao')""", conta["id"], "card-" + uuid.uuid4().hex[:6])
    lead = await painel.lead(conta)
    await painel.mensagem(lead, "lead", "pode ser", 3)
    pessoa = await painel.equipe()
    quadro = await painel.previa(lead, "mudar_etapa")
    assert not quadro["pode"] and [o["valor"] for o in quadro["campos"][0]["opcoes"]] == [c for c, _ in ETAPAS]
    quadro = await painel.previa(lead, "mudar_etapa", etapa="closer")
    texto = " ".join(quadro["acontece"])
    assert quadro["confirmar"] == "Passar para Closer" and "O lead não recebe nada agora" in texto
    assert "coluna Comercial 🛒" in texto and "entra 🛒 Comercial" in texto and "sai 📞 SDR" in texto and "nota" not in texto.lower()

    r = await painel.executar(lead, "mudar_etapa", etapa="closer")
    assert r.status_code == 200 and r.json()["atalho"]["funcao"] == "reexecutar", r.text
    assert (await painel.do_lead(lead["id"]))["etapa"] == "closer"
    acoes = [a["tipo"] for a in await painel.pool.fetch("select tipo from agentesia_acoes where id_lead = $1::uuid order by criado_em", lead["id"])]
    assert sorted(acoes) == ["etiquetar", "mover_card"]                              # corrigir lead não deixa nota (dono, 08/12)
    linha = (await painel.historico(lead["id"]))[-1]
    assert (linha["acao"], linha["antes"], linha["depois"]["etapa"], str(linha["id_usuario"])) == (
        "trocar_etapa", {"etapa": "sdr"}, "closer", pessoa["id"])
    # Etapa que o agente não tem, e a mesma de novo.
    visto = (await painel.previa(lead, "mudar_etapa"))["visto"]
    assert (await painel.executar(lead, "mudar_etapa", visto=visto, etapa="periododegraca")).status_code == 400
    assert (await painel.executar(lead, "mudar_etapa", visto=visto, etapa="closer")).status_code == 409


@pg
async def test_a_troca_de_etapa_pelo_painel_do_cliente_continua_com_nota(painel: Painel):
    """com_nota=False é só daqui: a troca pela tela Conversas e pelo card da Helena segue como era."""
    automacoes = {"etapa:closer": {"nota": "🔄 Lead passou para o agente Closer.", "nota_sempre": True}}
    conta = await painel.conta(config={"automacoes": automacoes, "funcoes": {}})
    lead = await painel.lead(conta)
    gestor = await painel.pessoa("gestor", conta)
    assert (await painel.http.post("/api/entrar", json={"email": gestor["email"], "senha": SENHA})).status_code == 200
    r = await painel.http.post(f"/api/conversas/{lead['id']}/ia", json={"acao": "trocar_etapa", "etapa": "closer"})
    assert r.status_code == 200, r.text
    assert await painel.pool.fetchval("select count(*) from agentesia_acoes where id_lead = $1::uuid and tipo = 'nota'", lead["id"]) == 1


@pg
async def test_etapa_terminal_e_assinatura_sem_contrato_avisam(painel: Painel):
    lead = await painel.lead(await painel.conta())
    await painel.equipe()
    quadro = await painel.previa(lead, "mudar_etapa", etapa="contrato_assinado")
    assert "não atende mais" in quadro["acontece"][0] and "Conta como contrato assinado no Placar" in quadro["avisos"][0]["texto"]
    assert "A conversa não é encerrada" in (await painel.previa(lead, "mudar_etapa", etapa="desqualificado"))["acontece"][0]
    quadro = await painel.previa(lead, "mudar_etapa", etapa="assinatura")
    assert any("contrato" in a["texto"] for a in quadro["avisos"])


@pg
async def test_tirar_do_desqualificado_avisa_o_motivo_que_ficou_na_ficha(painel: Painel):
    """Mudar a etapa não apaga o que o lead disse: sem saber, a equipe devolve o lead e a IA desqualifica de novo."""
    conta = await painel.conta(config={"catalogo": {"slug": "auxilio-acidente-v2"}})
    lead = await painel.lead(conta, etapa="desqualificado")
    await painel.equipe()

    async def avisos(etapa: str) -> list[str]:
        return [a["texto"] for a in (await painel.previa(lead, "mudar_etapa", etapa=etapa))["avisos"]]

    # Direto para o Closer sem nenhuma resposta da triagem: ele pode perguntar antes de falar de honorários.
    assert await avisos("sdr") == [] and "não tem nada da triagem" in (await avisos("closer"))[0]
    await painel.pool.execute(
        """insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, fonte, substituido_em)
           values ($1::uuid, $2::uuid, 'aposentado', '"sim"', 'extrator', now()),
                  ($1::uuid, $2::uuid, 'tem_advogado_no_caso', '"sim"', 'extrator', null)""", conta["id"], lead["id"])
    assert await avisos("sdr") == ["A ficha deste lead diz que já tem advogado cuidando deste caso. Se ele não corrigir isso na "
                                   "conversa, a IA pode desqualificar de novo."]
    assert not any("desqualificar" in a for a in await avisos("contrato_assinado"))               # lá a IA não atende
    assert not any("triagem" in a for a in await avisos("closer"))                                # ele já respondeu parte dela


# ============================================================================ reexecutar
@pg
async def test_reexecutar_o_que_ficou_sem_resposta(painel: Painel):
    """O caso do pedido: deu erro na IA, a mensagem saiu da fila e o lead ficou sem resposta."""
    lead = await painel.lead(await painel.conta())
    await painel.mensagem(lead, "ia", "Como foi o acidente?", 30, tratada=True)
    mensagem = await painel.mensagem(lead, "lead", "caí da moto em 2021", 20, tratada=True)
    turno = await painel.pool.fetchval("select id_turno from agentesia_mensagens where id = $1::uuid", mensagem)
    await painel.pool.execute("update agentesia_turnos set situacao = 'erro', motivo = 'erro_interno:KeyError' where id = $1", turno)
    pessoa = await painel.equipe()
    quadro = await painel.previa(lead, "reexecutar")
    assert quadro["pode"] and not quadro["campos"] and [f["texto"] for f in quadro["falas"]] == ["caí da moto em 2021"]
    linhas = {i["rotulo"]: i for i in quadro["linhas"]}
    assert linhas["Situação"]["valor"] == "Sem resposta" and linhas["Última execução da IA"]["tom"] == "ruim"
    r = await painel.executar(lead, "reexecutar")
    assert r.status_code == 200 and r.json()["acompanhar"], r.text
    assert (await painel.do_lead(lead["id"]))["responder_apos"]
    assert await painel.pool.fetchval("select id_turno from agentesia_mensagens where id = $1::uuid", mensagem) is None
    linha = (await painel.historico(lead["id"]))[-1]
    assert (linha["acao"], linha["depois"]["mensagens"], str(linha["id_usuario"])) == ("reprocessar", 1, pessoa["id"])
    # Já na fila: não reexecuta de novo.
    assert "já está na fila" in (await painel.previa(lead, "reexecutar"))["impede"]
    andamento = (await painel.pedir("andamento", lead, desde=r.json()["acompanhar"])).json()
    assert (andamento["fase"], andamento["fim"]) == ("fila", False)


@pg
async def test_reexecutar_o_que_ja_foi_respondido_so_marcando(painel: Painel):
    lead = await painel.lead(await painel.conta())
    velha = await painel.mensagem(lead, "lead", "oi", 60, tratada=True)
    await painel.mensagem(lead, "ia", "Oi! Como foi?", 50, tratada=True)
    ultima = await painel.mensagem(lead, "lead", "bati o carro", 40, tratada=True)
    await painel.mensagem(lead, "ia", "Entendi. Ficou com sequela?", 39, tratada=True)
    await painel.equipe()
    quadro = await painel.previa(lead, "reexecutar")
    assert [f["texto"] for f in quadro["falas"]] == ["bati o carro", "Entendi. Ficou com sequela?"]
    assert quadro["campos"][0]["id"] == "mesmo_assim" and "outra resposta" in " ".join(quadro["acontece"])
    r = await painel.executar(lead, "reexecutar")
    assert r.status_code == 400 and not await painel.historico(lead["id"])
    assert (await painel.executar(lead, "reexecutar", mesmo_assim=True)).status_code == 200
    livres = {str(r["id"]) for r in await painel.pool.fetch(
        "select id from agentesia_mensagens where id_lead = $1::uuid and id_turno is null", lead["id"])}
    assert livres == {ultima} and velha not in livres                                    # só a última leva volta


@pg
async def test_reexecutar_nao_fala_por_cima_nem_contra_as_regras(painel: Painel):
    conta = await painel.conta()
    await painel.equipe()

    async def impede(lead: dict[str, str]) -> str:
        quadro = await painel.previa(lead, "reexecutar")
        r = await painel.executar(lead, "reexecutar", mesmo_assim=True)
        assert not quadro["pode"] and r.status_code == 409 and r.json()["erro"] == quadro["impede"], (quadro, r.text)
        assert (await painel.do_lead(lead["id"]))["responder_apos"] is None
        return quadro["impede"]

    async def situacao(lead: dict[str, str]) -> str | None:
        return next((i["valor"] for i in (await painel.previa(lead, "reexecutar"))["linhas"] if i["rotulo"] == "Situação"), None)
    # A equipe respondeu depois do lead.
    lead = await painel.lead(conta)
    await painel.mensagem(lead, "lead", "e aí?", 10)
    await painel.mensagem(lead, "humano", "Oi Maria, aqui é a Paula.", 5)
    assert "equipe" in await impede(lead) and await situacao(lead) == "A equipe já respondeu"
    # IA desligada, com o botão para ligar.
    lead = await painel.lead(conta, estado="pausado", motivo_estado="desativada_pela_equipe")
    await painel.mensagem(lead, "lead", "e aí?", 10)
    assert "desligada" in await impede(lead) and (await painel.previa(lead, "reexecutar"))["atalho"]["funcao"] == "ativar_ia"
    # Respondendo agora.
    lead = await painel.lead(conta)
    await painel.mensagem(lead, "lead", "e aí?", 1)
    await painel.mudar(lead["id"], processando_ate=agora() + timedelta(minutes=2))
    assert "respondendo" in await impede(lead)
    # Etapa em que a IA não atende e lead que nunca escreveu.
    lead = await painel.lead(conta, etapa="contrato_assinado")
    await painel.mensagem(lead, "lead", "e aí?", 10)
    assert "etapa" in await impede(lead)
    lead = await painel.lead(conta)
    assert "ainda não mandou mensagem" in await impede(lead) and await situacao(lead) is None
    # Número oficial depois de 24 h: a Meta não entrega.
    oficial = await painel.lead(await painel.conta(tipo="oficial"))
    await painel.mensagem(oficial, "lead", "e aí?", 25 * 60)
    assert "24 h" in await impede(oficial)
    # Mensagem de dias atrás no número comum: dá, mas só marcando que sabe.
    antiga = await painel.lead(conta)
    await painel.mensagem(antiga, "lead", "e aí?", 5 * 24 * 60)
    assert "5 dias" in (await painel.previa(antiga, "reexecutar"))["campos"][0]["rotulo"]
    assert (await painel.executar(antiga, "reexecutar")).status_code == 400
    assert (await painel.executar(antiga, "reexecutar", mesmo_assim=True)).status_code == 200


@pg
async def test_fora_do_horario_do_escritorio_avisa_quando_a_resposta_sai(painel: Painel, monkeypatch):
    from app import horario
    conta = await painel.conta()
    lead = await painel.lead(conta)
    await painel.mensagem(lead, "lead", "e aí?", 10)
    await painel.equipe()
    abre = agora() + timedelta(hours=9)
    monkeypatch.setattr(horario, "decidir", lambda _config, quando=None: ("fora_do_horario", abre))
    quadro = await painel.previa(lead, "reexecutar")
    assert quadro["pode"] and any("Fora do horário" in a["texto"] for a in quadro["avisos"])
    r = (await painel.executar(lead, "reexecutar")).json()
    assert r["acompanhar"] is None and "Fora do horário" in r["texto"]


# ============================================================================ clique repetido, corrida e erro
@pg
async def test_clicar_duas_vezes_faz_uma_vez_so(painel: Painel):
    lead = await painel.lead(await painel.conta())
    await painel.mensagem(lead, "lead", "oi?", 5, tratada=True)
    await painel.equipe()
    visto, chave = (await painel.previa(lead, "reexecutar"))["visto"], str(uuid.uuid4())
    respostas = await asyncio.gather(*(painel.executar(lead, "reexecutar", visto=visto, chave=chave) for _ in range(4)))
    assert [r.status_code for r in respostas] == [200] * 4 and len({r.text for r in respostas}) == 1
    assert len(await painel.historico(lead["id"])) == 1
    # O servidor reiniciou entre os cliques: a chave está no histórico.
    rotas_comandos._feitos.clear()
    r = await painel.executar(lead, "reexecutar", visto=visto, chave=chave)
    assert r.status_code == 200 and "já foi feito" in r.json()["titulo"] and len(await painel.historico(lead["id"])) == 1
    # Outro pop-up aberto antes (outra chave, mesma foto do lead): a IA já respondeu enquanto isso.
    await painel.mensagem(lead, "ia", "Oi, Maria!", 0)
    r = await painel.executar(lead, "reexecutar", visto=visto)
    assert r.status_code == 409 and r.json()["mudou"] and "saiu uma mensagem nova" in r.json()["erro"]


@pg
async def test_o_que_mudou_no_meio_segura_o_comando(painel: Painel):
    lead = await painel.lead(await painel.conta())
    await painel.mensagem(lead, "lead", "oi", 5)
    await painel.equipe()
    visto = (await painel.previa(lead, "mudar_etapa", etapa="closer"))["visto"]
    assert (await painel.executar(lead, "mudar_etapa", etapa="contratos")).status_code == 200      # outra pessoa mexeu
    r = await painel.executar(lead, "mudar_etapa", visto=visto, etapa="closer")
    assert r.status_code == 409 and "a etapa mudou" in r.json()["erro"] and (await painel.do_lead(lead["id"]))["etapa"] == "contratos"
    # O lead escreveu enquanto a pessoa lia o pop-up: a resposta seria para outra conversa.
    visto = (await painel.previa(lead, "reexecutar"))["visto"]
    await painel.mensagem(lead, "lead", "esquece, já resolvi", 0)
    r = await painel.executar(lead, "reexecutar", visto=visto)
    assert r.status_code == 409 and "o lead mandou outra mensagem" in r.json()["erro"]
    assert (await painel.do_lead(lead["id"]))["responder_apos"] is None


@pg
async def test_erro_de_verdade_aparece_e_fica_registrado(painel: Painel, monkeypatch):
    from app import troca_etapa
    lead = await painel.lead(await painel.conta())
    await painel.equipe()

    async def quebra(*_a: Any, **_k: Any) -> bool:
        raise RuntimeError("banco caiu no meio")
    chave = str(uuid.uuid4())
    with monkeypatch.context() as quebrado:
        quebrado.setattr(troca_etapa, "trocar_pela_equipe", quebra)
        r = await painel.executar(lead, "mudar_etapa", chave=chave, etapa="closer")
    assert r.status_code == 500 and "banco caiu no meio" in r.json()["erro"]
    linha = (await painel.historico(lead["id"]))[-1]
    assert (linha["situacao"], linha["erro"]) == ("erro", "RuntimeError: banco caiu no meio")
    assert "banco caiu no meio" in (await painel.previa(lead, "historico"))["itens"][0]["detalhe"]
    # Tentar de novo no mesmo pop-up (a mesma chave) faz de verdade: o que falhou não conta como feito.
    assert (await painel.executar(lead, "mudar_etapa", chave=chave, etapa="closer")).json()["titulo"] == "O lead está em Closer"
    assert (await painel.do_lead(lead["id"]))["etapa"] == "closer"


@pg
async def test_consultas_dizem_a_verdade_e_nao_executam(painel: Painel):
    conta = await painel.conta()
    await painel.equipe()

    async def resposta(lead: dict[str, str]) -> tuple[str, str]:
        quadro = await painel.previa(lead, "diagnostico")
        assert not quadro["pode"]
        return quadro["texto"], (quadro["atalho"] or {}).get("funcao", "")
    lead = await painel.lead(conta)
    assert (await resposta(lead))[0].startswith("O lead ainda não escreveu")
    await painel.mensagem(lead, "lead", "oi?", 30, tratada=True)
    assert (await resposta(lead))[1] == "reexecutar"
    await painel.executar(lead, "desativar_ia", prazo="0")
    texto, atalho = await resposta(lead)
    assert "desligada" in texto and atalho == "ativar_ia"
    await painel.mensagem(lead, "humano", "Oi, aqui é a Paula", 0)
    assert "a equipe falou por último" in (await resposta(lead))[0]
    quadro = await painel.previa(lead, "historico")
    assert quadro["itens"][0]["detalhe"].startswith("Admin Lawchat, hoje") and "por este painel" in quadro["itens"][0]["detalhe"]
    assert (await painel.executar(lead, "historico")).status_code == 400
    assert (await painel.pedir("previa", lead, funcao="apagar_tudo")).status_code == 404
