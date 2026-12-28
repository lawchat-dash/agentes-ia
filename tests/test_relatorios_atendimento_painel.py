"""Superadmin > Configurações > Relatório de atendimento (039): pedir, gerar, revisar, baixar, e a leitura feita no Claude Code.

Do pedido ao arquivo, com a conta inventada de db/testes/semear_relatorio.py. A IA é falsa: nenhum teste gasta. As contas e a
validação da leitura, sem banco, estão em test_relatorio_atendimento.py. Só roda com AGENTESIA_TESTE_PG_URL.
"""

import asyncio
import io
import json
import os
import re
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.gestao import atendimento_leitura as leitura
from app.gestao import atendimento_relatorio as relatorio
from app.gestao import placar_base, relatorios_atendimento as casca, seguranca
from app.gestao.rotas_relatorios_atendimento import api, nome_do_arquivo
from db.testes import semear_relatorio as semente
from tests.test_gestao import _entrar, ambiente  # noqa: F401  (fixture do painel com a Helena simulada)

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
BASE = "/api/relatorios-atendimento"


def test_rota_registrada_e_secao_na_tela():
    from app import main
    assert f"{BASE}/{{id_relatorio}}/pdf" in main.app.openapi()["paths"]
    assert 'codigo: "atendimento"' in (RAIZ / "painel" / "src" / "telas" / "AdminConfiguracoes.tsx").read_text(encoding="utf-8")
    assert "/admin/configuracoes/atendimento/:id" in (RAIZ / "painel" / "src" / "main.tsx").read_text(encoding="utf-8")


def test_nome_do_arquivo_serve_no_windows():
    r = {"conta_nome": 'Silva & Souza: "Advogados" / RJ', "de": "2026-12-19", "ate": "2026-12-25"}
    nome = nome_do_arquivo(r, "Relatório de atendimento")
    assert nome == "Relatório de atendimento - Silva & Souza   Advogados     RJ - 19-12 a 25-12-2026.pdf" or not re.search(r'[\\/:*?"<>|]', nome)
    assert nome.endswith("19-12 a 25-12-2026.pdf") and nome_do_arquivo(r | {"de": "2026-12-25"}, "X").endswith(" - 25-12-2026.pdf")


# ------------------------------------------------------------------ com o banco
@pytest.fixture
async def painel(ambiente, monkeypatch):  # noqa: F811
    """O painel com a tela dos relatórios, uma conta semeada e a equipe LawChat dentro."""
    cliente, _simulada, email, banco = ambiente
    monkeypatch.setattr(placar_base, "base", lambda: placar_base.BasePlacar())          # a base de outro teste não conta aqui
    cliente._transport.app.include_router(api)
    pool = banco._pool
    await pool.execute("delete from agentesia_relatorios_atendimento")
    escritorio = str(await pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena, config) values ($1, $2, $3::jsonb) returning id",
                                         f"Modelo Advocacia {uuid.uuid4().hex[:4]}", str(uuid.uuid4()), json.dumps({"dominio_helena": "exemplo"})))
    dia = semente.dia_base((await pool.fetchval("select now()")).astimezone(semente.BRT).date())
    ids = await semente.semear(pool, escritorio, dia)
    await _entrar(cliente, email, "senha-admin-123")
    periodo = {"de": dia.isoformat(), "ate": (dia + timedelta(days=2)).isoformat()}
    try:
        yield SimpleNamespace(cliente=cliente, pool=pool, conta=escritorio, leads=ids, dia=dia, periodo=periodo,
                              pedido={"conta": escritorio, "tipo": "atendimento", **periodo})
    finally:
        if casca._trabalho is not None and not casca._trabalho.done():
            await asyncio.wait({casca._trabalho}, timeout=20)                    # cancelar no meio de uma consulta prende a conexão única do banco local
            casca._trabalho.cancel()
            await asyncio.gather(casca._trabalho, return_exceptions=True)
        casca._trabalho = None


async def _terminar():
    await asyncio.wait_for(casca._trabalho, 120)


async def _pedir(p, **mudou):
    r = await p.cliente.post(BASE, json=p.pedido | mudou)
    assert r.status_code == 200, r.text
    return r.json()


async def _abrir(p, id_):
    r = await p.cliente.get(f"{BASE}/{id_}")
    assert r.status_code == 200, r.text
    return r.json()


def _texto(pdf: bytes) -> str:
    from pypdf import PdfReader
    return " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())


@pg
async def test_do_pedido_ao_pdf_com_revisao(painel):
    p = painel
    tela = (await p.cliente.get(BASE)).json()
    assert tela["liberado"] and p.conta in {c["id"] for c in tela["contas"]} and tela["leitura"]["ligada"] is False

    criado = await _pedir(p)
    id_ = criado["relatorio"]["id"]
    assert criado["novo"] and criado["relatorio"]["situacao"] in ("na_fila", "gerando")
    assert (await p.cliente.get(f"{BASE}/{id_}/pdf")).status_code in (200, 409)
    await _terminar()

    [r] = (await p.cliente.get(BASE)).json()["relatorios"]
    assert r["situacao"] == "para_revisar" and r["resumo"]["leads"] == 13 and r["resumo"]["contratos"] == 1 and r["paginas"] >= 4 and r["erro"] is None
    assert r["resumo"]["leitura"]["situacao"] == "sem_leitura" and r["custo"] is None and r["criado_por"] == "Equipe"

    # cada situação da conta inventada virou o ponto certo, com a conversa e a hora
    revisao = (await _abrir(p, id_))["revisao"]
    achados = {(g["tipo"], x["nome"]) for g in revisao["grupos"] for x in g["pontos"]}
    assert achados == {("contrato_sem_contato", "Bruno Modelo"), ("proposta_sem_contato", "Carla Modelo"), ("chamado_sem_resposta", "Davi Modelo"),
                       ("equipe_sem_resposta", "Elisa Modelo"), ("ia_desligada", "Fábio Modelo"), ("chamado_demorou", "Gabi Modelo"),
                       ("equipe_demorou", "Hugo Modelo"), ("cliente_sem_resposta", "Luan Modelo"), ("repetiu_pergunta", "Marta Modelo")}
    for x in (x for g in revisao["grupos"] for x in g["pontos"]):
        assert x["quando"] and x["falas"] and x["mensagens"] and x["link"].startswith("https://exemplo"), x
    assert {x["nome"] for x in revisao["retornos"]} == {"Bruno Modelo", "Carla Modelo", "Davi Modelo", "Elisa Modelo", "Fábio Modelo"}

    resposta = await p.cliente.get(f"{BASE}/{id_}/pdf")
    assert resposta.status_code == 200 and resposta.content[:5] == b"%PDF-" and resposta.headers["content-disposition"].startswith("inline;")
    assert (await p.cliente.get(f"{BASE}/{id_}/pdf?baixar=1")).headers["content-disposition"].startswith("attachment;")
    fora_do_quadro = lambda pdf: _texto(pdf).split("Os últimos leads de cada etapa")[1]              # noqa: E731  o quadro do CRM mostra todo mundo
    antes = fora_do_quadro(resposta.content)
    assert "Bruno Modelo" in antes and "Carla Modelo" in antes and "Kátia" not in antes and "Olga" not in antes

    # desmarcou a Carla e trocou o próximo passo: o PDF é desenhado de novo sem ela
    da_carla = next(x["id"] for g in revisao["grupos"] for x in g["pontos"] if x["nome"] == "Carla Modelo")
    edicoes = {"pontos": {da_carla: {"incluir": False}}, "retornos": {p.leads["Carla Modelo"]: {"incluir": False}},
               "textos": {"resumo": {"proximo": "Ligar para o Bruno ainda hoje."}, "grupos": {"contrato_sem_contato": {"fazer": "Ligar no mesmo dia do contrato."}}}}
    editado = await p.cliente.put(f"{BASE}/{id_}/edicoes", json=edicoes)
    assert editado.status_code == 200, editado.text
    editado = editado.json()
    assert editado["relatorio"]["editado"] and editado["relatorio"]["resumo"]["retornos"] == 4 and editado["edicoes"]["pontos"] == {da_carla: {"incluir": False}}
    assert await p.pool.fetchval("select pdf is null from agentesia_relatorios_atendimento where id = $1", id_)
    depois = fora_do_quadro((await p.cliente.get(f"{BASE}/{id_}/pdf")).content)
    assert "Carla Modelo" not in depois and "Ligar para o Bruno ainda hoje." in depois and "Ligar no mesmo dia do contrato." in depois
    assert await p.pool.fetchval("select pdf is not null from agentesia_relatorios_atendimento where id = $1", id_)      # guardou para a próxima

    # outra aba salvou no meio: avisa em vez de apagar; com a versão certa, grava. Texto apagado volta ao original
    velho = await p.cliente.put(f"{BASE}/{id_}/edicoes", json=edicoes | {"antes": {}})
    assert velho.status_code == 409 and "outra aba" in velho.text
    apagou = edicoes | {"textos": edicoes["textos"] | {"resumo": {"proximo": "Ligar para o Bruno ainda hoje.", "travou": ""}}}
    certo = await p.cliente.put(f"{BASE}/{id_}/edicoes", json=apagou | {"antes": edicoes})
    assert certo.status_code == 200 and certo.json()["edicoes"]["textos"]["resumo"] == {"proximo": "Ligar para o Bruno ainda hoje."}
    assert (await p.cliente.put(f"{BASE}/{id_}/edicoes", json=edicoes | {"antes": apagou})).status_code == 200     # a tela manda como escreveu

    # aprovou; editar depois volta para revisar
    assert (await p.cliente.post(f"{BASE}/{id_}/aprovar", json={"aprovado": True})).json()["relatorio"]["situacao"] == "pronto"
    assert (await p.cliente.put(f"{BASE}/{id_}/edicoes", json=edicoes)).json()["relatorio"]["situacao"] == "para_revisar"

    # o mesmo pedido abre o que já existe; gerar de novo não perde a revisão
    de_novo = await _pedir(p)
    assert de_novo["novo"] is False and de_novo["relatorio"]["id"] == id_ and de_novo["relatorio"]["situacao"] == "para_revisar"
    assert (await p.cliente.post(f"{BASE}/{id_}/gerar", json={})).status_code == 200
    assert (await p.cliente.post(f"{BASE}/{id_}/gerar", json={})).status_code == 409                       # já está na fila
    assert (await p.cliente.put(f"{BASE}/{id_}/edicoes", json=edicoes)).status_code == 409
    await _terminar()
    assert "Carla Modelo" not in fora_do_quadro((await p.cliente.get(f"{BASE}/{id_}/pdf")).content)

    assert (await p.cliente.delete(f"{BASE}/{id_}")).json() == {"ok": True}
    assert (await p.cliente.get(f"{BASE}/{id_}")).status_code == 404 and (await p.cliente.get(BASE)).json()["relatorios"] == []


@pg
async def test_so_a_equipe_lawchat_entra_e_pedido_errado_nao_passa(painel):
    p = painel
    for errado, onde in (({"ate": p.periodo["de"], "de": p.periodo["ate"]}, "vem antes"), ({"ate": "2099-01-01"}, "passar de hoje"),
                         ({"de": "2026-01-01"}, "até 31 dias"), ({"de": "2020-01-01"}, "a partir de 2024"), ({"tipo": "outro"}, "desconhecido")):
        if errado.get("tipo") in casca.TIPOS:
            continue
        r = await p.cliente.post(BASE, json=p.pedido | errado)
        assert r.status_code == 422 and onde in r.text, (errado, r.text)
    assert (await p.cliente.post(BASE, json=p.pedido | {"conta": str(uuid.uuid4())})).status_code == 404
    assert (await p.cliente.get(f"{BASE}/999999999")).status_code == 404 and (await p.cliente.get(f"{BASE}/{10 ** 30}")).status_code == 404

    await p.cliente.post("/api/sair")
    p.cliente.cookies.clear()
    assert (await p.cliente.get(BASE)).status_code == 401
    email = f"cliente-{uuid.uuid4().hex[:6]}@exemplo.com"
    await p.pool.execute("""insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio) values ($1, 'Cliente', $2, 'gestor', $3::uuid)""",
                         email, seguranca.gerar_hash("senha-cliente-123"), p.conta)
    await _entrar(p.cliente, email, "senha-cliente-123")
    for metodo, caminho in (("GET", ""), ("POST", ""), ("GET", "/1"), ("GET", "/1/pdf"), ("PUT", "/1/edicoes"), ("DELETE", "/1"), ("POST", "/1/gerar"),
                            ("POST", "/1/aprovar"), ("POST", "/1/cancelar"), ("GET", f"/1/conversa/{uuid.uuid4()}")):
        r = await p.cliente.request(metodo, BASE + caminho, json=p.pedido if (metodo, caminho) == ("POST", "") else {} if metodo in ("POST", "PUT") else None)
        assert r.status_code == 403, (metodo, caminho, r.status_code)


@pg
async def test_conversa_que_prova_o_ponto(painel):
    p = painel
    id_ = (await _pedir(p))["relatorio"]["id"]
    await _terminar()
    revisao = (await _abrir(p, id_))["revisao"]
    ponto = next(x for g in revisao["grupos"] for x in g["pontos"] if x["nome"] == "Bruno Modelo")
    c = (await p.cliente.get(f"{BASE}/{id_}/conversa/{ponto['lead']}")).json()
    assert c["nome"] == "Bruno Modelo" and set(ponto["mensagens"]) <= {m["id"] for m in c["mensagens"]} and not c["cortada"]
    assert [m["autor"] for m in c["mensagens"]][:2] == ["lead", "ia"] and [x["texto"] for x in c["marcos"]] == ["Contrato enviado"]
    carla = (await p.cliente.get(f"{BASE}/{id_}/conversa/{p.leads['Carla Modelo']}")).json()
    assert [m["lembrete"] for m in carla["mensagens"]].count(True) == 1
    outra = str(await p.pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena) values ('Outra', $1) returning id", str(uuid.uuid4())))
    alheio = (await semente.semear(p.pool, outra, p.dia, semente.CASOS[:1]))["Ana Modelo"]
    assert (await p.cliente.get(f"{BASE}/{id_}/conversa/{alheio}")).status_code == 404                    # lead de outra conta não abre por aqui


@pg
async def test_sem_a_migracao_a_tela_avisa(painel):
    p = painel
    await p.pool.execute("alter table agentesia_relatorios_atendimento rename to agentesia_relatorios_atendimento_fora")
    try:
        tela = (await p.cliente.get(BASE)).json()
        assert tela["liberado"] is False and "039" in tela["aviso"] and tela["relatorios"] == [] and tela["contas"]
        assert (await p.cliente.post(BASE, json=p.pedido)).status_code == 503 and (await p.cliente.get(f"{BASE}/1")).status_code == 503
    finally:
        await p.pool.execute("alter table agentesia_relatorios_atendimento_fora rename to agentesia_relatorios_atendimento")


@pg
async def test_cancelar_no_meio_para_e_nao_grava(painel, monkeypatch):
    p = painel
    entrou, parou = asyncio.Event(), asyncio.Event()

    async def demorado(_pool, _conta, _de, _ate, avisar):
        await avisar("Lendo as conversas", 1, 9)
        entrou.set()
        try:
            await asyncio.sleep(60)
        finally:
            parou.set()

    feito = SimpleNamespace(vezes=0)

    async def rapido(_pool, _conta, _de, _ate, _avisar):
        feito.vezes += 1
        return {"ok": feito.vezes}

    def tipo(montar):
        return lambda: casca.Tipo("Teste", "Teste", montar, lambda dados: _um_pdf(), lambda dados, edicoes: {"ok": dados["ok"]})

    monkeypatch.setattr(casca, "BATER_A_CADA_S", 0.05)
    monkeypatch.setitem(casca.TIPOS, "atendimento", tipo(demorado))
    id_ = (await _pedir(p))["relatorio"]["id"]
    await asyncio.wait_for(entrou.wait(), 20)
    [r] = (await p.cliente.get(BASE)).json()["relatorios"]
    assert r["situacao"] == "gerando" and r["andamento"] == {"etapa": "Lendo as conversas", "feito": 1, "total": 9}
    assert (await p.cliente.post(f"{BASE}/{id_}/cancelar", json={})).json() == {"ok": True, "apagado": True}
    await asyncio.wait_for(parou.wait(), 20)                                        # o trabalho de verdade parou, não só a linha
    await _terminar()
    assert (await p.cliente.get(BASE)).json()["relatorios"] == []

    # com um relatório pronto antes, cancelar a nova geração devolve o que havia
    monkeypatch.setitem(casca.TIPOS, "atendimento", tipo(rapido))
    id_ = (await _pedir(p))["relatorio"]["id"]
    await _terminar()
    entrou.clear()
    monkeypatch.setitem(casca.TIPOS, "atendimento", tipo(demorado))
    await p.cliente.post(f"{BASE}/{id_}/gerar", json={})
    await asyncio.wait_for(entrou.wait(), 20)
    assert (await p.cliente.post(f"{BASE}/{id_}/cancelar", json={})).json()["apagado"] is False
    await _terminar()
    [r] = (await p.cliente.get(BASE)).json()["relatorios"]
    assert r["situacao"] == "para_revisar" and r["resumo"] == {"ok": 1} and (await p.cliente.get(f"{BASE}/{id_}/pdf")).status_code == 200


def _um_pdf() -> bytes:
    from pypdf import PdfWriter
    w, saida = PdfWriter(), io.BytesIO()
    w.add_blank_page(100, 100)
    w.write(saida)
    return saida.getvalue()


@pg
async def test_geracao_interrompida_e_retomada_quando_abrem_a_tela(painel, monkeypatch):
    p = painel
    vezes = []

    async def montar(_pool, conta, de, ate, _avisar, anterior=None, guardar=None, com_leitura=True):
        vezes.append((anterior, com_leitura))
        if len(vezes) == 3:
            raise RuntimeError("defeito de programa")
        return {"ok": True}

    monkeypatch.setitem(casca.TIPOS, "atendimento",
                        lambda: casca.Tipo("Teste", "Teste", montar, lambda dados: _um_pdf(), lambda dados, edicoes: {}, com_leitura=True))
    # o servidor reiniciou no meio: a linha ficou "gerando", com o que já tinha sido lido
    id_ = await p.pool.fetchval("""insert into agentesia_relatorios_atendimento (id_escritorio, tipo, de, ate, situacao, batida, tentativas, parcial, opcoes)
                                   values ($1::uuid, 'atendimento', $2, $3, 'gerando', now() - interval '10 minutes', 1, '{"lido": 7}', '{"com_leitura": false}') returning id""",
                                p.conta, p.dia, p.dia)
    [r] = (await p.cliente.get(BASE)).json()["relatorios"]
    assert r["parado"] is True
    await _terminar()
    assert vezes == [({"lido": 7}, False)] and (await _abrir(p, id_))["relatorio"]["situacao"] == "para_revisar"

    # morreu vezes demais: vira erro em vez de ficar tentando para sempre
    await p.pool.execute("update agentesia_relatorios_atendimento set situacao = 'gerando', tentativas = 3, batida = now() - interval '10 minutes' where id = $1", id_)
    await p.cliente.get(BASE)
    await _terminar()
    r = (await _abrir(p, id_))["relatorio"]
    assert r["situacao"] == "para_revisar" and "parou no meio" in r["erro"] and len(vezes) == 1          # a versão pronta continua lá

    # defeito dentro do relatório vira aviso em português e a fila segue
    await p.cliente.post(f"{BASE}/{id_}/gerar", json={"com_leitura": True})
    await _terminar()
    assert vezes[1][1] is True and (await _abrir(p, id_))["relatorio"]["situacao"] == "para_revisar"
    await p.cliente.post(f"{BASE}/{id_}/gerar", json={})
    await _terminar()
    r = (await _abrir(p, id_))["relatorio"]
    assert r["situacao"] == "para_revisar" and "Tente de novo" in r["erro"] and "RuntimeError" in r["erro"] and "defeito de programa" not in r["erro"]


@pg
async def test_leitura_parcial_nao_mexe_na_versao_pronta_e_quem_perdeu_a_vez_nao_grava(painel, monkeypatch):
    p = painel
    vistos, entrou, solta = [], asyncio.Event(), asyncio.Event()

    async def montar(_pool, _conta, _de, _ate, _avisar, anterior=None, guardar=None, com_leitura=True):
        vistos.append(anterior)
        if len(vistos) > 1:
            await guardar({"leituras": {"a": 1}})
            entrou.set()
            await solta.wait()
        return {"versao": len(vistos)}

    monkeypatch.setitem(casca.TIPOS, "atendimento",
                        lambda: casca.Tipo("Teste", "Teste", montar, lambda dados: _um_pdf(), lambda dados, edicoes: dados, com_leitura=True))
    id_ = (await _pedir(p))["relatorio"]["id"]
    await _terminar()
    await p.cliente.post(f"{BASE}/{id_}/gerar", json={})
    await asyncio.wait_for(entrou.wait(), 20)
    await p.cliente.post(f"{BASE}/{id_}/cancelar", json={})
    solta.set()
    await _terminar()
    linha = await casca.buscar(p.pool, id_)
    assert linha["situacao"] == "para_revisar" and linha["dados"] == {"versao": 1} and linha["parcial"] == {"leituras": {"a": 1}}
    assert (await p.cliente.get(f"{BASE}/{id_}/pdf")).status_code == 200
    # a próxima continua do que foi lido; outro servidor assume no meio e este não grava por cima
    entrou.clear()
    solta.clear()
    await p.cliente.post(f"{BASE}/{id_}/gerar", json={})
    await asyncio.wait_for(entrou.wait(), 20)
    assert vistos[-1] == {"leituras": {"a": 1}}
    await p.pool.execute("update agentesia_relatorios_atendimento set vez = vez + 1 where id = $1", id_)
    solta.set()
    await _terminar()
    assert (await casca.buscar(p.pool, id_))["dados"] == {"versao": 1}


# ------------------------------------------------------------------ com a leitura
def _resposta_da_leitura(texto: str) -> dict:
    """O que o Claude devolveria: um ponto provado na conversa da Marta e uma proposta que já tinha dia marcado na da Carla."""
    conversas = []
    for bloco in re.split(r"(?m)^(?=### C\d{3})", texto)[1:]:
        cod, nome = re.match(r"### (C\d+) \| ([^|]+) \|", bloco).groups()
        c = {"id": cod, "resumo": f"{nome.strip()} contou o caso e quer seguir.", "motivo": "sumiu", "medidos": [], "pontos": [], "bons": [], "assinou": False,
             "retorno": {"prioridade": "nenhuma", "motivo": "", "mensagem": ""}}
        if nome.startswith("Marta"):
            m = re.search(r"(M\d+) \S+ IA: [^\n]*Em que ano foi o acidente\?", bloco).group(1)
            c["pontos"].append({"tipo": "repetiu_pergunta", "peso": "medio", "o_que_houve": "A Marta disse o ano na primeira mensagem e a IA perguntou de novo.",
                                "o_que_fazer": "Usar o ano que ela já contou.", "mensagens": [m], "trecho": "Em que ano foi o acidente?"})
        if nome.startswith("Carla"):
            c["medidos"].append({"id": "F1", "procede": False, "por_que": "Ela combinou de falar com a equipe em outro número."})
        if nome.startswith("Ana"):
            c["bons"].append({"tipo": "conduziu", "o_que_houve": "A Ana contou o caso e assinou no mesmo dia.", "mensagens": ["M01"]})
        conversas.append(c)
    return {"conversas": conversas}


def _resposta_da_conferencia(texto: str) -> dict:
    return {"pontos": [{"id": k, "fica": True, "peso": "medio", "por_que": "A conversa mostra.", "o_que_houve": "", "o_que_fazer": ""}
                       for k in re.findall(r"PONTO (C\d+-P\d+)", texto)]}


SINTESE = {"resumo": {"funcionou": "A semana teve 1 contrato assinado, com a equipe e a IA juntas.", "travou": "Leads qualificados pararam sem uma pessoa entrar.",
                      "proximo": "Ligar hoje para quem recebeu o contrato."}, "grupos": [], "bons": [], "plano_equipe": [], "plano_lawchat": []}


class LeitorFalso:
    modelo = "claude-de-teste"
    lidos: list[str] = []

    def __init__(self) -> None:
        self.custo = {"modelo": self.modelo, "chamadas": 0, "usd": 0.0}

    async def _gastar(self) -> None:
        self.custo["chamadas"] += 1
        self.custo["usd"] = round(self.custo["usd"] + 0.25, 4)

    async def ler(self, texto: str) -> dict:
        await self._gastar()
        LeitorFalso.lidos.append(texto)
        return _resposta_da_leitura(texto)

    async def conferir(self, texto: str) -> dict:
        await self._gastar()
        return _resposta_da_conferencia(texto)

    async def escrever(self, _texto: str) -> dict:
        await self._gastar()
        return SINTESE


@pg
async def test_com_leitor_no_servidor_le_confere_e_nao_le_duas_vezes(painel, monkeypatch):
    p = painel
    monkeypatch.setattr(leitura, "leitor_do_servidor", LeitorFalso)
    LeitorFalso.lidos = []
    id_ = (await _pedir(p))["relatorio"]["id"]
    await _terminar()
    d = await _abrir(p, id_)
    r = d["relatorio"]
    assert d["leitura"]["ligada"] and r["resumo"]["leitura"]["situacao"] == "lida" and r["custo"]["usd"] == 0.75 and r["custo"]["chamadas"] == 3
    achados = {(g["tipo"], x["nome"]): x for g in d["revisao"]["grupos"] for x in g["pontos"]}
    assert ("proposta_sem_contato", "Carla Modelo") not in achados                                       # a leitura derrubou o que o relógio achou
    assert [(x["nome"], x["por_que"]) for x in d["revisao"]["descartados"]] == [("Carla Modelo", "Ela combinou de falar com a equipe em outro número.")]
    assert achados["repetiu_pergunta", "Marta Modelo"]["origem"] == "leitura" and d["revisao"]["textos"]["resumo"]["proximo"] == SINTESE["resumo"]["proximo"]
    assert sum(k == ("repetiu_pergunta", "Marta Modelo") for k in achados) == 1
    pdf = _texto((await p.cliente.get(f"{BASE}/{id_}/pdf")).content)
    assert "A Ana contou o caso" in pdf and "0,75" not in pdf and "claude" not in pdf.lower()            # custo e modelo não vão para o PDF

    await p.cliente.post(f"{BASE}/{id_}/gerar", json={})
    await _terminar()
    assert len(LeitorFalso.lidos) == 1                                                                   # quem já foi lido não é lido (nem pago) de novo


@pg
async def test_leitura_pelo_claude_code_do_exportar_ao_painel(painel, monkeypatch, tmp_path, capsys):
    """O outro caminho, sem chave: exportar, ler em arquivo, conferir, escrever e gravar no relatório do painel."""
    import relatorio_atendimento as script
    p = painel
    id_ = (await _pedir(p))["relatorio"]["id"]
    await _terminar()

    class Con:
        """O banco de teste aceita uma conexão só: o script usa a do painel."""

        def __init__(self, con):
            self.con = con

        def __getattr__(self, nome):
            return getattr(self.con, nome)

        async def close(self):
            await p.pool.release(self.con)

    async def conectar():
        return Con(await p.pool.acquire())

    monkeypatch.setattr(script, "_conectar", conectar)
    pasta = tmp_path / "leitura-1"

    def args(**k):
        return SimpleNamespace(**{"id": None, "conta": None, "de": None, "ate": None, "pasta": str(pasta), "gravar": False, "modelo": "Claude Code", **k})

    await script.exportar(args(id=id_))
    assert "INSTRUCOES-leitura.md" in {x.name for x in pasta.iterdir()} and "JSON Schema" in (pasta / "INSTRUCOES-leitura.md").read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        await script.exportar(args(id=id_))                                                              # não passa por cima de uma leitura começada
    entrada = (pasta / "leitura" / "01.txt").read_text(encoding="utf-8")
    (pasta / "leitura" / "01.json").write_text("```json\n" + json.dumps(_resposta_da_leitura(entrada)) + "\n```", encoding="utf-8")
    script.validar(args(qual="leitura", lote="01"))
    assert "Tudo certo" in capsys.readouterr().out
    script.conferir(args())
    para_conferir = (pasta / "conferencia" / "01.txt").read_text(encoding="utf-8")
    (pasta / "conferencia" / "01.json").write_text(json.dumps(_resposta_da_conferencia(para_conferir)), encoding="utf-8")
    script.conferir(args())                                                                               # rodar de novo não repete o que já foi
    assert len(list((pasta / "conferencia").glob("*.txt"))) == 1
    script.validar(args(qual="conferencia", lote="01"))
    script.sintese(args())
    assert "ESCRITÓRIO: Modelo Advocacia" in (pasta / "sintese" / "entrada.txt").read_text(encoding="utf-8")
    (pasta / "sintese" / "saida.json").write_text(json.dumps(SINTESE), encoding="utf-8")
    await script.fechar(args(gravar=True))
    assert "Gravado no painel" in capsys.readouterr().out and (pasta / "relatorio.pdf").read_bytes()[:5] == b"%PDF-"

    d = await _abrir(p, id_)
    assert d["relatorio"]["resumo"]["leitura"]["situacao"] == "lida" and d["relatorio"]["custo"] is None and d["revisao"]["leitura"]["modelo"] == "Claude Code"
    assert d["revisao"]["textos"]["resumo"]["proximo"] == SINTESE["resumo"]["proximo"] and [x["nome"] for x in d["revisao"]["descartados"]] == ["Carla Modelo"]
    # gerar de novo no painel, sem chave, aproveita a leitura
    await p.cliente.post(f"{BASE}/{id_}/gerar", json={})
    await _terminar()
    d = await _abrir(p, id_)
    assert d["relatorio"]["resumo"]["leitura"]["situacao"] == "lida" and [x["nome"] for x in d["revisao"]["descartados"]] == ["Carla Modelo"]


@pg
async def test_numeros_iguais_aos_do_placar(painel):
    """Leads, contratos e conversas saem das mesmas funções do Placar: a prévia da tela, o relatório e o Placar dizem a mesma coisa."""
    from app.gestao import placar_calculo
    p = painel
    base = placar_base.BasePlacar()
    agora = await p.pool.fetchval("select now()")
    await base._ler_fixos(p.pool)
    await base._ler_leads(p.pool, list(p.leads.values()), agora)
    base.atualizado_em, base.pronto, base.versao = agora, True, 1
    ini, fim = relatorio.janela(p.dia, p.dia + timedelta(days=2))
    chegaram = [r for r in base.leads.values() if placar_calculo.dentro(r["criado_em"], ini, fim)]
    dados = await relatorio.montar(p.pool, p.conta, p.dia, p.dia + timedelta(days=2))
    assert dados["numeros"]["leads"] == len(chegaram) == 13
    assert dados["numeros"]["contratos"] == sum(placar_calculo.dentro(r["assinado_em"], ini, fim) for r in base.leads.values()) == 1
    assert [x["n"] for x in dados["numeros"]["funil"]] == [13, 11, 6, 2, 1]
