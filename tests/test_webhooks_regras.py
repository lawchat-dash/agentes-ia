"""Webhooks do escritório, as regras que não precisam de banco (27/12): endereço proibido, envio seguro, assinatura, o
pacote, os eventos e o guia do técnico. O caminho inteiro (conversa -> fila -> sistema de fora) está em
tests/test_webhooks_ponta_a_ponta.py."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.webhooks import dados, envio, eventos, fila, guia


# ============================================================================ endereço
@pytest.fixture(autouse=True)
def _sem_teste_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENTESIA_WEBHOOK_LOCAL", raising=False)
    monkeypatch.setenv("AGENTESIA_URL_PUBLICA", "https://ia.exemplo-lawchat.com.br")


@pytest.mark.parametrize("url", [
    "", "http://sistema.com.br/x", "ftp://sistema.com.br", "https://", "https://sistema com.br", "https://localhost/x", "https://painel.localhost",
    "https://127.0.0.1/x", "https://10.0.0.5/x", "https://192.168.0.1", "https://169.254.169.254/latest/meta-data", "https://[::1]/x",
    "https://[::ffff:127.0.0.1]/x", "https://2130706433/", "https://0x7f000001/", "https://0x7f.1/", "https://127.1/", "https://8.8.8.8/x",
    "https://servidor/x", "https://banco.internal", "https://nas.local/x", "https://api.svc.cluster.local", "https://usuario:senha@sistema.com.br/x",
    "https://sistema.com.br:22/x", "https://sistema.com.br:99999/x", "https://ia.exemplo-lawchat.com.br/webhook/helena", "https://sistema.com.br/{{id}}",
    "https://sistema.com.br/x\r\nHost: outro", "https://sistema.com.br\\@10.0.0.1/", "https://" + "a" * 2100 + ".com.br", "https://-x.com.br",
    "file:///etc/passwd", "gopher://sistema.com.br"])
def test_endereco_recusado(url: str) -> None:
    with pytest.raises(envio.EnderecoInvalido) as erro:
        envio.validar_url(url)
    assert str(erro.value).endswith(".") and "http" not in type(erro.value).__name__.lower()       # sempre uma frase para a pessoa


@pytest.mark.parametrize("url, certo", [
    ("https://sistema.com.br/webhook?chave=1", "https://sistema.com.br/webhook?chave=1"), ("  sistema.com.br/x ", "https://sistema.com.br/x"),
    ("HTTPS://Sistema.COM.br", "https://sistema.com.br/"), ("https://sistema.com.br:443/x", "https://sistema.com.br/x"),
    ("https://sistema.com.br:8443/x#topo", "https://sistema.com.br:8443/x"), ("https://advogados-são.com.br/olá", "https://xn--advogados-so-dcb.com.br/ol%C3%A1"),
    ("https://hook.us1.make.com/abc", "https://hook.us1.make.com/abc"), ("https://sistema.com.br/a%20b", "https://sistema.com.br/a%20b")])
def test_endereco_aceito(url: str, certo: str) -> None:
    assert envio.validar_url(url) == certo


@pytest.mark.parametrize("ip, publico", [
    ("8.8.8.8", True), ("200.147.3.157", True), ("2800:3f0:4001:80a::200e", True), ("10.1.2.3", False), ("172.16.0.1", False), ("192.168.1.1", False),
    ("127.0.0.1", False), ("0.0.0.0", False), ("169.254.169.254", False), ("100.64.0.1", False), ("224.0.0.1", False), ("240.0.0.1", False),
    ("255.255.255.255", False), ("192.0.2.1", False), ("198.18.0.1", False), ("::1", False), ("::", False), ("fe80::1", False), ("fe80::1%eth0", False),
    ("fc00::1", False), ("::ffff:10.0.0.1", False), ("::ffff:8.8.8.8", True), ("64:ff9b::a00:1", False), ("64:ff9b::808:808", True),
    ("2002:7f00:1::", False), ("isto não é ip", False)])
def test_so_ip_da_internet_aberta(ip: str, publico: bool) -> None:
    assert envio.ip_publico(ip) is publico


async def test_nome_publico_que_aponta_para_dentro_e_recusado_na_hora_de_conectar(monkeypatch: pytest.MonkeyPatch) -> None:
    """DNS trocado depois do cadastro (ou um nome bom com um IP interno no meio dos outros): nem conecta."""
    conectou: list[str] = []

    async def conectar(self, host: str, port: int, **_k):  # noqa: ANN001, ANN202
        conectou.append(host)
        raise AssertionError("não podia conectar")

    monkeypatch.setattr(envio.httpcore.AnyIOBackend, "connect_tcp", conectar)
    for ips in (["10.0.0.8"], ["169.254.169.254"], ["::1"], ["8.8.8.8", "127.0.0.1"]):
        async def resolver(_host: str, _porta: int, ips=ips) -> list[str]:  # noqa: ANN001
            return ips

        monkeypatch.setattr(envio, "_resolver", resolver)
        r = await envio.enviar("https://sistema.com.br/x", metodo="POST", corpo=b"{}", cabecalhos={})
        assert r.codigo == "interno" and not r.ok and "rede interna" in r.erro
    assert conectou == []


async def test_conecta_no_ip_conferido_e_nao_resolve_o_nome_de_novo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Entre conferir e conectar o DNS poderia mudar: a conexão vai para o IP que foi conferido."""
    para: list[str] = []

    async def conectar(self, host: str, port: int, **_k):  # noqa: ANN001, ANN202
        para.append(host)
        raise envio.httpcore.ConnectError("sem rede no teste")

    async def resolver(_host: str, _porta: int) -> list[str]:
        return ["200.147.3.157"]

    monkeypatch.setattr(envio.httpcore.AnyIOBackend, "connect_tcp", conectar)
    monkeypatch.setattr(envio, "_resolver", resolver)
    r = await envio.enviar("https://sistema.com.br/x", metodo="POST", corpo=b"{}", cabecalhos={})
    assert para == ["200.147.3.157"] and r.codigo == "conexao"


def test_porta_de_teste_nunca_abre_em_producao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTESIA_WEBHOOK_LOCAL", "1")
    monkeypatch.setenv("AGENTESIA_BANCO_URL", "postgresql://u:s@aws-0-sa-east-1.pooler.supabase.com:6543/postgres")
    assert not envio.teste_local_liberado()
    with pytest.raises(envio.EnderecoInvalido):
        envio.validar_url("http://127.0.0.1:8000/x")
    monkeypatch.setenv("AGENTESIA_BANCO_URL", "postgresql://postgres:postgres@127.0.0.1:55432/postgres")
    assert envio.validar_url("http://127.0.0.1:8000/x") == "http://127.0.0.1:8000/x"
    for interno in ("http://10.0.0.1/x", "http://192.168.0.10/x", "http://sistema.com.br/x"):       # só a própria máquina
        with pytest.raises(envio.EnderecoInvalido):
            envio.validar_url(interno)


# ============================================================================ envio (servidor de mentira na própria máquina)
_RESPOSTAS = {
    "/ok": b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 11\r\n\r\n{"ok":true}',
    "/204": b"HTTP/1.1 204 No Content\r\n\r\n", "/409": b"HTTP/1.1 409 X\r\nContent-Length: 0\r\n\r\n", "/410": b"HTTP/1.1 410 X\r\nContent-Length: 0\r\n\r\n",
    "/429": b"HTTP/1.1 429 X\r\nRetry-After: 120\r\nContent-Length: 0\r\n\r\n", "/405": b"HTTP/1.1 405 X\r\nContent-Length: 0\r\n\r\n",
    "/vai": b"HTTP/1.1 302 X\r\nLocation: /ok\r\nContent-Length: 0\r\n\r\n",
    "/html": b"HTTP/1.1 500 X\r\nContent-Type: text/html\r\nContent-Length: 73\r\n\r\n<html><style>a{}</style><body><h1>Erro &amp; tal</h1><p>oi</p></body></html>",
    "/lixo": b"nada a ver\r\n\r\n"}


@pytest.fixture
async def sistema(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    monkeypatch.setenv("AGENTESIA_WEBHOOK_LOCAL", "1")
    monkeypatch.delenv("AGENTESIA_BANCO_URL", raising=False)
    pedidos: list[str] = []

    async def atender(leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        try:
            cabeca = (await leitor.readuntil(b"\r\n\r\n")).decode()
            await leitor.readexactly(int(re.search(r"(?i)content-length: (\d+)", cabeca)[1]))
            pedidos.append(cabeca)
            caminho = cabeca.split(" ")[1]
            if caminho == "/gigante":                                 # resposta sem fim: só o começo interessa
                escritor.write(b"HTTP/1.1 200 OK\r\nContent-Length: 90000000\r\n\r\n")
                for _ in range(900):
                    escritor.write(b"x" * 100_000)
                    await escritor.drain()
            elif caminho != "/corta":
                escritor.write(_RESPOSTAS.get(caminho, _RESPOSTAS["/ok"]))
                await escritor.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            escritor.close()

    servidor = await asyncio.start_server(atender, "127.0.0.1", 0)
    yield f"http://127.0.0.1:{servidor.sockets[0].getsockname()[1]}", pedidos
    servidor.close()


@pytest.mark.parametrize("caminho, codigo, status, frase", [
    ("/ok", "ok", 200, None), ("/204", "ok", 204, None), ("/409", "ok", 409, None), ("/410", "desativado", 410, "desativado"),
    ("/429", "http", 429, "pediu para esperar"), ("/405", "http", 405, "não aceita o método POST"), ("/vai", "redireciona", 302, "redirecionamento"),
    ("/html", "http", 500, "erro do lado dele"), ("/lixo", "conexao", None, "cortou a conexão"), ("/corta", "conexao", None, "cortou a conexão")])
async def test_cada_resposta_vira_uma_frase(sistema, caminho: str, codigo: str, status: int | None, frase: str | None) -> None:  # noqa: ANN001
    base, pedidos = sistema
    r = await envio.enviar(base + caminho, metodo="POST", corpo='{"nome":"José"}'.encode(), cabecalhos={"X-Conta": "1"})
    assert (r.codigo, r.status, r.ok) == (codigo, status, codigo == "ok")
    assert (r.erro is None) if frase is None else frase in r.erro
    assert len(pedidos) == 1, "redirecionamento não é seguido e o próprio envio não insiste"
    if caminho == "/html":
        assert r.resposta == "Erro & tal oi"
    if caminho == "/429":
        assert r.esperar_s == 120


async def test_resposta_gigante_nao_enche_a_memoria_nem_segura(sistema) -> None:  # noqa: ANN001
    antes = time.monotonic()
    r = await envio.enviar(sistema[0] + "/gigante", metodo="POST", corpo=b"{}", cabecalhos={})
    assert r.ok and len(r.resposta) <= envio.GUARDAR_LETRAS + 1 and time.monotonic() - antes < 8


async def test_sistema_mudo_solta_no_prazo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTESIA_WEBHOOK_LOCAL", "1")
    monkeypatch.delenv("AGENTESIA_BANCO_URL", raising=False)
    monkeypatch.setattr(envio, "RESPONDER_S", 0.4)
    solta = asyncio.Event()

    async def mudo(_leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        await solta.wait()
        escritor.close()

    servidor = await asyncio.start_server(mudo, "127.0.0.1", 0)
    try:
        r = await envio.enviar(f"http://127.0.0.1:{servidor.sockets[0].getsockname()[1]}/x", metodo="POST", corpo=b"{}", cabecalhos={})
    finally:
        solta.set()
        servidor.close()
    assert r.codigo == "tempo" and r.sem_resposta and r.ms < 5000


@pytest.mark.parametrize("nome, valor, pode", [
    ("X-Api-Key", "abc", True), ("Authorization", "Token 1", True), ("X Api", "a", False), ("X-Ação", "a", False), ("X-A\r\nHost", "a", False),
    ("X-A", "a\r\nHost: outro", False), ("X-A", "", False), ("X-A", "chave-ção", False), ("Host", "a", False), ("webhook-signature", "a", False),
    ("Content-Length", "1", False), ("Proxy-Coisa", "a", False)])
def test_cabecalho_da_pessoa(nome: str, valor: str, pode: bool) -> None:
    assert (envio.conferir_cabecalho(nome, valor) is None) is pode


# ============================================================================ assinatura: os códigos do guia funcionam
CORPO = '{"evento":"contrato_assinado","cliente":{"nome":"José da Conceição"}}'


def _assinado(*chaves: str, quando: int | None = None) -> dict[str, str]:
    return envio.cabecalhos_de_assinatura(list(chaves), "evt_1", CORPO.encode(), quando)


def _casos() -> list[tuple[dict[str, str], str, str, bool]]:
    """(cabeçalhos, corpo, chave do escritório, tem de aceitar?)"""
    nova, antiga, outra = envio.nova_chave(), envio.nova_chave(), envio.nova_chave()
    certo = _assinado(nova)
    return [(certo, CORPO, nova, True), (_assinado(nova, antiga), CORPO, nova, True), (_assinado(nova, antiga), CORPO, antiga, True),
            (certo, CORPO, outra, False), (certo, CORPO.replace("José", "Jose"), nova, False), ({**certo, "webhook-id": "evt_2"}, CORPO, nova, False),
            (_assinado(nova, quando=int(time.time()) - 900), CORPO, nova, False), ({k: v for k, v in certo.items() if k != "webhook-signature"}, CORPO, nova, False),
            ({}, CORPO, nova, False)]


def test_codigo_em_python_do_guia() -> None:
    aqui: dict = {}
    exec(guia.PYTHON, aqui)  # noqa: S102 - é o próprio código que o guia entrega
    for cabecalhos, corpo, chave, certo in _casos():
        assert aqui["veio_da_lawchat"](cabecalhos, corpo.encode(), chave) is certo


@pytest.mark.skipif(not shutil.which("node"), reason="precisa do node")
def test_codigo_em_node_do_guia() -> None:
    casos = _casos()
    codigo = guia.NODE + "\nconst casos = JSON.parse(require('fs').readFileSync(0, 'utf8'));\nconsole.log(JSON.stringify(casos.map((c) => veioDaLawChat(c[0], c[1], c[2]))));"
    feito = subprocess.run([shutil.which("node"), "-e", codigo], input=json.dumps(casos).encode(), capture_output=True, timeout=60, check=True)
    assert json.loads(feito.stdout) == [c[3] for c in casos]


def test_chave_e_acesso_nos_cabecalhos() -> None:
    chave, antiga = envio.nova_chave(), envio.nova_chave()
    base = {"cabecalhos": [{"nome": "X-Conta"}], "acesso": {}, "autenticacao": "nenhuma", "anterior_vale_ate": None}
    segredos = {"assinatura": chave, "assinatura_anterior": antiga, "acesso": "segredo", "cabecalhos": {"X-Conta": "42"}}
    agora = datetime.now(timezone.utc)
    m = lambda **mais: envio.montar_cabecalhos({**base, **mais}, segredos, "evt_1", b"{}")        # noqa: E731
    assert m()["X-Conta"] == "42" and "Authorization" not in m() and m()["webhook-signature"].count("v1,") == 1
    assert m(autenticacao="bearer")["Authorization"] == "Bearer segredo"
    assert m(autenticacao="basic", acesso={"usuario": "ana"})["Authorization"] == "Basic YW5hOnNlZ3JlZG8="
    assert m(autenticacao="cabecalho", acesso={"cabecalho": "X-Api-Key"})["X-Api-Key"] == "segredo"
    assert m(anterior_vale_ate=agora + timedelta(hours=1))["webhook-signature"].count("v1,") == 2
    assert m(anterior_vale_ate=agora - timedelta(hours=1))["webhook-signature"].count("v1,") == 1


# ============================================================================ eventos e pacote
def test_toda_notificacao_que_existe_pode_disparar_webhook() -> None:
    """O pedido do dono: todos os avisos, mais a mudança de departamento. Aviso novo entra sozinho."""
    from app.gestao.rotas_avisos import CATALOGO, GRUPOS

    chaves = [e["chave"] for e in eventos.catalogo()]
    assert {a["chave"] for a in CATALOGO} <= set(chaves) and len(chaves) == len(set(chaves))
    assert set(eventos.PRINCIPAIS) <= set(chaves) and eventos.PRINCIPAIS[0] == "contrato_assinado"
    assert {e["grupo"] for e in eventos.catalogo()} <= {g for g, _ in GRUPOS}, "evento em grupo que a tela não mostra"
    for a in CATALOGO:
        # "Aguardando assinatura" sai do contrato gerado (é quando o link existe), não do card que muda de etapa.
        for gatilho in eventos._GATILHOS_PROPRIOS.get(a["chave"], a["chaves"]):
            assert a["chave"] in eventos.dos_gatilhos([gatilho])
    assert eventos.dos_gatilhos(["etapa:assinatura"]) == [] and eventos.dos_gatilhos(["contrato_gerado"]) == ["aguardando_assinatura"]
    for e in eventos.catalogo():
        assert e["nome"] and e["descricao"].endswith((".", ")", "?"))
    desenhos = (Path(__file__).parents[1] / "painel/src/telas/webhooks/icones.tsx").read_text(encoding="utf-8")
    for e in eventos.catalogo():
        assert re.search(rf'(?:"{e["icone"]}"|[ ,{{]{e["icone"]}): ', desenhos), f"{e['chave']}: a tela não tem o ícone {e['icone']}"


def test_exemplo_tem_todos_os_campos_que_a_tela_oferece() -> None:
    for e in eventos.catalogo():
        pacote = dados.exemplo(e["chave"], teste=False)
        for caminho in dados.CAMINHOS:
            pai, _, ultimo = caminho.rpartition(".")
            dentro = dados._pegar(pacote, pai) if pai else pacote
            assert dentro is None or ultimo in dentro, (e["chave"], caminho)
        assert json.loads(dados.escrever(pacote)) == pacote
    cheio = dados.exemplo("contrato_assinado")
    assert cheio["teste"] is True and cheio["contrato"]["situacao"] == "assinado" and cheio["departamento"]["codigo"] == "contrato_assinado"
    assert "(teste)" in cheio["cliente"]["nome"]


def test_o_minimo_por_padrao_e_os_nomes_escolhidos() -> None:
    pacote = dados.exemplo("contrato_assinado")
    padrao = dados.moldar(pacote, {"blocos": list(dados.PADRAO)})
    assert "dados_contrato" not in padrao and "mensagem" not in padrao and "529.982" not in dados.escrever(padrao)
    assert {"id", "evento", "cliente", "caso", "departamento", "atendimento", "contrato"} <= set(padrao)
    escolhido = dados.moldar(pacote, {"blocos": [], "campos": [{"para": "lead.nome", "de": "cliente.nome"}, {"para": "lead.fone", "de": "cliente.telefone"},
                                                               {"para": "origem", "valor": "IA"}, {"para": "uf", "de": "dados_contrato.endereco.estado"}]})
    assert escolhido == {"lead": {"nome": pacote["cliente"]["nome"], "fone": pacote["cliente"]["telefone"]}, "origem": "IA", "uf": "SP"}
    assert dados.moldar({**pacote, "dados_contrato": None}, {"campos": [{"para": "uf", "de": "dados_contrato.endereco.estado"}]}) == {"uf": None}


@pytest.mark.parametrize("campos, frase", [
    ([], "pelo menos um campo"), ([{"para": "", "de": "id"}], "não é válido"), ([{"para": "a..b", "de": "id"}], "não é válido"),
    ([{"para": "a", "de": "senha"}], "Escolha o que vai"), ([{"para": "a", "de": "id"}, {"para": "a", "valor": 1}], "repetido"),
    ([{"para": "a", "de": "id"}, {"para": "a.b", "valor": 1}], "dentro de outro"), ([{"para": f"c{n}", "valor": 1} for n in range(61)], "no máximo 60")])
def test_campos_recusados(campos: list[dict], frase: str) -> None:
    assert frase in dados.conferir_campos(campos)


def test_texto_e_data_do_pacote() -> None:
    assert dados.limpo("📝 *Resumo do caso:*\r\nMaria  caiu ✅\n\n\n\nJoão ❤️ 👨‍👩‍👧") == "Resumo do caso:\nMaria caiu\n\nJoão"
    assert dados.limpo("R$ 1.518,00 (50%) – 2ª via, nº 3 → ok") == "R$ 1.518,00 (50%) – 2ª via, nº 3 → ok"
    assert dados.limpo("  ") is None and dados.limpo(None) is None
    assert dados.momento(datetime(2026, 12, 27, 17, 32, 10, 999, tzinfo=timezone.utc)) == "2026-12-27T14:32:10-03:00"


# ============================================================================ tentativas
def test_esperas_entre_tentativas() -> None:
    falhou = envio.Resultado("http", 500)
    esperas = [fila.proxima_espera(n, falhou) for n in range(1, len(fila.ESPERAS_S) + 2)]
    assert esperas[-1] is None and all(0.89 * certo <= e <= 1.11 * certo for e, certo in zip(esperas, fila.ESPERAS_S))
    assert 2.5 * 86400 <= sum(fila.ESPERAS_S) <= 3.5 * 86400
    assert fila.proxima_espera(1, envio.Resultado("http", 429, esperar_s=900)) == 900                 # o sistema pediu 15 min
    assert fila.proxima_espera(4, envio.Resultado("http", 429, esperar_s=5)) > 6000                   # pediu menos: vale a nossa


# ============================================================================ guia
class _Conferente(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.abertas, self.texto, self.erros = [], [], []

    def handle_starttag(self, tag, attrs):  # noqa: ANN001, ANN201
        if tag not in ("meta", "br", "link"):
            self.abertas.append(tag)
        if tag in ("script", "iframe", "form") or any(n.startswith("on") for n, _ in attrs):
            self.erros.append(tag)

    def handle_endtag(self, tag):  # noqa: ANN001, ANN201
        if not self.abertas or self.abertas.pop() != tag:
            self.erros.append(f"</{tag}>")

    def handle_data(self, data):  # noqa: ANN001, ANN201
        self.texto.append(data)


def test_guia_tem_cada_evento_e_cada_campo() -> None:
    pagina = _Conferente()
    pagina.feed(guia.html())
    texto = "".join(pagina.texto)
    assert not pagina.erros and not pagina.abertas
    for e in eventos.catalogo():
        assert e["nome"] in texto and f'"evento": "{e["chave"]}"' in texto, e["chave"]
    for caminho, nome in dados.CAMINHOS.items():
        assert caminho in texto and nome in texto, caminho
    for trecho in ("webhook-id", "Standard Webhooks", "409", "410", "Retry-After", "9 tentativas em cerca de 3 dias", "1 minuto, 5 minutos, 30 minutos, 2 horas"):
        assert trecho in texto, trecho
    assert "—" not in texto and "openai" not in texto.lower() and "gpt" not in texto.lower()


def test_conta_de_exemplo_do_guia_bate() -> None:
    aqui: dict = {}
    exec(guia.PYTHON.replace("abs(time.time() - int(momento)) > 300", "False"), aqui)  # noqa: S102 - o horário do exemplo é fixo
    texto = guia.html()
    e = guia.EXEMPLO_DE_CONTA
    momento = re.search(r"webhook-timestamp:  (\d+)", texto)[1]
    assinatura = re.search(re.escape(e["corpo"].replace('"', "&quot;") if "&quot;" in texto else e["corpo"]) + r"\nwebhook-signature:  (\S+?)</code>", texto)[1]
    assert aqui["veio_da_lawchat"]({"webhook-id": e["id"], "webhook-timestamp": momento, "webhook-signature": assinatura}, e["corpo"].encode(), e["chave"])
