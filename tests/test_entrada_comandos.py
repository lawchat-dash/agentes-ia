"""App externo "comandos" (app/entrada_comandos.py): só a tela e o repasse. Não tem banco nem segredo, só repassa as rotas
fixas e diz o que houve quando o sistema não responde. Sem rede."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import entrada_comandos as entrada
from app.comandos import registro

RAIZ = Path(__file__).resolve().parents[1]


class Sistema:
    """O app "painel" de mentira: guarda o que chegou e responde o que o teste mandar."""

    def __init__(self, resposta: Any = None) -> None:
        self.pedidos: list[httpx.Request] = []
        self.resposta = resposta if resposta is not None else httpx.Response(200, json={"ok": True})

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


def _app(sistema: Sistema) -> httpx.AsyncClient:
    app = entrada.criar_app(httpx.AsyncClient(transport=httpx.MockTransport(sistema)))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("203.0.113.9", 5000)), base_url="http://comandos")


@pytest.fixture(autouse=True)
def endereco(monkeypatch):
    monkeypatch.setenv("AGENTESIA_URL_PAINEL", "http://painel.interno:8000/")


# ============================================================================ a tela
async def test_a_tela_so_roda_o_proprio_codigo_e_nao_conta_o_que_faz():
    async with _app(Sistema()) as http:
        r = await http.get("/", params={"id_da_conta": "x"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    regra = r.headers["content-security-policy"]
    for marca in ("script", "style"):
        blocos = re.findall(rf"<{marca}>(.*?)</{marca}>", r.text, re.S)
        assert len(blocos) == 1
        resumo = base64.b64encode(hashlib.sha256(blocos[0].encode()).digest()).decode()
        assert f"{marca}-src 'sha256-{resumo}'" in regra, "o navegador recusaria a própria tela"
    assert "unsafe" not in regra and "default-src 'none'" in regra and "connect-src 'self'" in regra
    marcacao = re.sub(r"<(script|style)>.*?</\1>", "", r.text, flags=re.S)
    assert not re.search(r"\s(style|on\w+)=", marcacao), "a regra acima bloqueia estilo e evento na marcação"
    # Quem abrir o endereço sem ser da equipe não fica sabendo dos comandos: a lista vem do sistema, depois do acesso.
    assert not [f.nome for f in registro.FUNCOES if f.nome in r.text]


async def test_as_letras_vem_do_proprio_app_e_nada_mais_sai_da_pasta():
    async with _app(Sistema()) as http:
        tela = await http.get("/")
        assert "font-src 'self'" in tela.headers["content-security-policy"]
        for caminho in re.findall(r'url\("(fonte/[^"]+)"\)', tela.text):
            r = await http.get("/" + caminho)
            assert r.status_code == 200 and r.headers["content-type"] == "font/woff2" and r.content[:4] == b"wOF2"
        assert (await http.get("/fonte/LICENCAS.txt")).status_code == 404


def test_o_codigo_da_tela_compila(tmp_path):
    if not (node := shutil.which("node")):
        pytest.skip("sem node no PATH")
    codigo = re.search(r"<script>(.*?)</script>", entrada.TELA.read_text(encoding="utf-8"), re.S)
    (tmp_path / "tela.js").write_text(codigo.group(1), encoding="utf-8")
    feito = subprocess.run([node, "--check", str(tmp_path / "tela.js")], capture_output=True, text=True, encoding="utf-8")
    assert feito.returncode == 0, feito.stderr


def test_a_tela_sabe_desenhar_tudo_que_as_funcoes_mandam():
    """Função nova com ícone ou campo que a tela não conhece ficaria com a bolinha vazia ou sem o campo."""
    tela = entrada.TELA.read_text(encoding="utf-8")
    icones = set(re.findall(r"^  (\w+): '<", tela, re.M))
    assert {f.icone for f in registro.FUNCOES} <= icones
    campos = set(re.findall(r"^  (\w+)\(campo", tela, re.M))
    usados = {tipo for arquivo in (RAIZ / "app" / "comandos").glob("*.py")
              for tipo in re.findall(r'"tipo": "(\w+)"', arquivo.read_text(encoding="utf-8"))}
    assert usados and usados <= campos


# ============================================================================ o repasse
async def test_repassa_so_o_que_precisa_e_devolve_como_veio():
    sistema = Sistema(httpx.Response(409, json={"erro": "A etapa mudou.", "mudou": True}))
    async with _app(sistema) as http:
        r = await http.post("/api/executar", json={"funcao": "ativar_ia"},
                            headers={"authorization": "Bearer abc", "cookie": "lc_sessao=x", "x-comandos-ip": "1.1.1.1"})
    assert r.status_code == 409 and r.json() == {"erro": "A etapa mudou.", "mudou": True}
    assert r.headers["cache-control"] == "no-store"
    pedido = sistema.pedidos[0]
    assert str(pedido.url) == "http://painel.interno:8000/api/comandos/executar" and json.loads(pedido.content) == {"funcao": "ativar_ia"}
    assert pedido.headers["authorization"] == "Bearer abc"
    assert pedido.headers["x-comandos-ip"] == "203.0.113.9", "o endereço de quem usa vem da conexão, não do que ele escreve"
    assert "cookie" not in pedido.headers


async def test_so_as_rotas_dos_comandos_e_com_tamanho():
    sistema = Sistema()
    async with _app(sistema) as http:
        for rota in ("situacao", "admin", "../admin/equipe", "%2e%2e%2fadmin", "abrir/outra"):
            assert (await http.post(f"/api/{rota}", json={})).status_code == 404
        assert (await http.get("/api/abrir")).status_code == 405
        assert (await http.post("/api/abrir", content=b"x" * (entrada.MAX_CORPO + 1))).status_code == 413
        for caminho in ("/docs", "/openapi.json", "/redoc"):
            assert (await http.get(caminho)).status_code == 404
    assert not sistema.pedidos


@pytest.mark.parametrize("rota, falha, texto", [
    ("previa", httpx.ReadTimeout("demorou"), entrada.FORA_DO_AR),
    ("executar", httpx.ReadTimeout("demorou"), entrada.SEM_CERTEZA),
    ("executar", httpx.RemoteProtocolError("caiu"), entrada.SEM_CERTEZA),
    ("executar", httpx.ConnectError("fora"), entrada.FORA_DO_AR),           # nem saiu daqui: com certeza não foi feito
    ("abrir", httpx.Response(502, text="<html>Bad Gateway</html>"), entrada.FORA_DO_AR),
    ("entrar", httpx.Response(404, json={"detail": "Not Found"}), entrada.VERSAO_ANTIGA),
    ("entrar", httpx.Response(405, json={"detail": "Method Not Allowed"}), entrada.VERSAO_ANTIGA),
])
async def test_diz_o_que_houve_quando_o_sistema_nao_responde(rota, falha, texto):
    async with _app(Sistema(falha)) as http:
        r = await http.post(f"/api/{rota}", json={})
    assert r.status_code == 502 and r.json() == {"erro": texto}


async def test_lead_nao_achado_nao_e_versao_antiga():
    sistema = Sistema(httpx.Response(404, json={"detail": "Este contato ainda não passou pela IA."}))
    async with _app(sistema) as http:
        r = await http.post("/api/abrir", json={})
    assert r.status_code == 404 and r.json()["detail"].startswith("Este contato")


# ============================================================================ saúde e deploy
@pytest.mark.parametrize("resposta, situacao", [
    (httpx.Response(200, json={"ok": True}), "ok"),
    (httpx.Response(404, json={"detail": "Not Found"}), entrada.VERSAO_ANTIGA),
    (httpx.Response(503), "respondeu 503"),
    (httpx.ConnectError("fora"), "não respondeu (ConnectError)"),
])
async def test_saude_diz_se_o_sistema_ja_tem_os_comandos(resposta, situacao):
    sistema = Sistema(resposta)
    async with _app(sistema) as http:
        for _ in range(3):                                  # o Easypanel pergunta toda hora: não repassa a cada uma
            r = await http.get("/saude")
            assert r.status_code == 200 and r.json() == {"ok": True, "app": "comandos", "sistema": situacao}
    assert len(sistema.pedidos) == 1 and str(sistema.pedidos[0].url).endswith("/api/comandos/situacao")


def test_endereco_padrao_e_o_do_painel(monkeypatch):
    monkeypatch.delenv("AGENTESIA_URL_PAINEL")
    assert entrada.endereco() == "https://painel.lawchat.com.br"
    monkeypatch.setenv("AGENTESIA_URL_PAINEL", " https://outro.exemplo/ ")
    assert entrada.endereco() == "https://outro.exemplo"


def test_o_app_externo_nao_carrega_banco_nem_segredo():
    codigo = "import sys, app.entrada_comandos; print(sorted(m for m in sys.modules if m == 'asyncpg' or m.startswith('app.')))"
    feito = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8")
    assert feito.stdout.strip() == "['app.entrada_comandos']", feito.stderr


def test_dockerfile():
    texto = (RAIZ / "Dockerfile.comandos").read_text(encoding="utf-8")
    assert "app.entrada_comandos:app" in texto and "USER lawchat" in texto and "/saude" in texto
    assert "--proxy-headers" in texto, "sem isto todo mundo teria o mesmo endereço no limite de tentativas"
    assert "AGENTESIA_" not in texto


def test_a_fala_aparece_sem_o_recado_interno_da_ia():
    from app import midia
    from app.comandos.base import texto_da_mensagem as ver
    imagem = "[O lead enviou uma imagem. O que dá para ver:]\n- **Tipo:** outra — cartão de saudação.\n- **Texto:** Feliz Natal\nLegenda do lead: pra vocês"
    assert ver("imagem", imagem, None) == "📷 Imagem: cartão de saudação.\nTexto: Feliz Natal\nLegenda do lead: pra vocês"
    assert ver("imagem", "", imagem).startswith("📷 Imagem: cartão")
    assert ver("documento", '[O lead enviou o documento "laudo: joelho.pdf". Conteúdo:]\nLaudo médico', None) == "📎 Documento: Laudo médico"
    assert ver("audio", "[O lead enviou um áudio encaminhado de outra pessoa. O que se ouve: vai [hoje] lá]", None) == "🎤 Áudio: vai [hoje] lá"
    assert ver("audio", midia.AUDIO_NAO_OUVIDO, None) == "🎤 Áudio: a IA não conseguiu abrir"
    assert ver("imagem", midia.IMAGEM_SEM_VER + "\nLegenda do lead: meu joelho", None) == "📷 Imagem: a IA não conseguiu abrir\nmeu joelho"
    assert ver("imagem", "[O atendente enviou uma imagem ao lead.]", None) == "📷 Imagem (sem transcrição)"
    assert ver("texto", "[quero] saber - do meu *direito*", None) == "[quero] saber - do meu direito"
    assert ver("texto", "", None) == "(mensagem vazia)"


def test_nenhum_comando_acontece_sem_confirmar():
    """O pedido que executa sai de um lugar só, o botão de confirmar do pop-up; clicar em etapa ou comando só abre a prévia (dono, 29/12)."""
    pagina = entrada.TELA.read_text(encoding="utf-8")
    assert pagina.count("pedir('executar'") == 1 and pagina.count("onclick: confirmar") == 1 and pagina.count("confirmar()") == 1
    assert "Nada mudou ainda." in pagina
