"""Exportar conversa em PDF (app/exportar_conversa, app/entrada_exportar.py): o botão do atendimento na Helena.

Sem banco: o texto, as falas (com e sem IA, grupo), a leitura na Helena, as fotos, o PDF de verdade (aberto com pypdf),
o acesso por conta e plano, os limites e o app HTTP, com banco e Helena de mentira.
Com AGENTESIA_TESTE_PG_URL: a régua do plano, o isolamento entre contas, o token do cofre e o caminho inteiro.
"""

import asyncio
import io
import json
import logging
import os
import re
import time
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.canal.helena_conta import ErroHelenaApi
from app.entrada_exportar import criar_app
from app.exportar_conversa import acesso, conversa, exemplo, imagens, links, pdf, servico, texto
from app.exportar_conversa.helena import LeituraHelena, ident_valido

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
BRT = servico.BRASILIA
SEGREDO = "segredo-do-teste"
CONTA, OUTRA_CONTA = str(uuid.uuid4()), str(uuid.uuid4())


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setenv("AGENTESIA_EXPORTAR_SEGREDO", SEGREDO)
    for nome in ("AGENTESIA_EXPORTAR_CHAVE", "AGENTESIA_HELENA_TOKEN_PARCEIRO", "AGENTESIA_EXPORTAR_JUNTOS"):
        monkeypatch.delenv(nome, raising=False)


def _item(n, escrito="oi", **extra):
    hora = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc) + timedelta(minutes=n)
    base = {"id": f"m{n:04d}", "type": "TEXT", "text": escrito, "direction": "FROM_HUB", "origin": "DEFAULT", "status": "READ",
            "timestamp": hora.isoformat().replace("+00:00", "Z"), "createdAt": hora.isoformat(), "userId": None, "details": None}
    return {**base, **extra}


def _plano(linhas):
    return [t["t"] for l in linhas for t in l["r"]]


# ================================================================================================= texto da mensagem
def test_formatacao_do_whatsapp():
    linha, = texto.linhas("*negrito com _itálico_* e ~riscado~ `código` normal")
    assert [(t["t"], {k for k in t if k != "t"}) for t in linha["r"]] == [
        ("negrito com ", {"b"}), ("itálico", {"b", "i"}), (" e ", set()), ("riscado", {"s"}), (" ", set()), ("código", {"m"}),
        (" normal", set())]


@pytest.mark.parametrize("escrito", ["2*3*4 = 24", "nome_do_arquivo_novo", "*não fecha", "**", "preço ~ 10 e ~ 20", "a * b * c"])
def test_sinal_solto_nao_vira_formatacao(escrito):
    linhas = texto.linhas(escrito)
    assert "".join(_plano(linhas)) == escrito.strip() and all(set(t) == {"t"} for l in linhas for t in l["r"])


def test_listas_citacao_e_bloco():
    linhas = texto.linhas("> citado\n- um\n2. dois\n```a *b*```")
    assert [(l["k"], l.get("m")) for l in linhas] == [("q", None), ("li", "•"), ("li", "2."), ("", None)]
    assert linhas[3]["r"] == [{"t": "a *b*", "m": 1}]


@pytest.mark.parametrize("escrito, endereco", [
    ("veja https://meu.inss.gov.br.", "https://meu.inss.gov.br"),
    ("(www.planalto.gov.br/lei)", "https://www.planalto.gov.br/lei"),
    ("https://pt.wikipedia.org/wiki/Lei_(Brasil), ok", "https://pt.wikipedia.org/wiki/Lei_(Brasil)"),
    ("https://x.com/nome_de_arquivo_*b*?a=1", "https://x.com/nome_de_arquivo_*b*?a=1"),
    ("fale com ana.maria@exemplo.com.br!", "mailto:ana.maria@exemplo.com.br"),
])
def test_links_ficam_clicaveis_sem_a_pontuacao(escrito, endereco):
    achados = {t["l"] for l in texto.linhas(escrito) for t in l["r"] if "l" in t}
    assert achados == {endereco}
    assert "".join(_plano(texto.linhas(escrito))).replace("\u200b", "") == escrito


def test_palavra_comprida_ganha_onde_quebrar_sem_perder_nada():
    for escrito in ("k" * 700, "https://x.com/" + "aB3xYz9" * 60, "e\u0301" * 90):
        saiu = "".join(_plano(texto.linhas(escrito)))
        assert saiu.replace("\u200b", "") == escrito
        assert max(map(len, saiu.split("\u200b"))) <= 26 and "\u200b\u0301" not in saiu


def test_emoji_vai_na_fonte_dele_e_sozinho_sai_grande():
    trechos = texto.linhas("Oi 👩🏽‍⚕️👍 tudo ❤ bem ⚠️?")[0]["r"]
    assert [t["t"] for t in trechos if t.get("e")] == ["👩🏽‍⚕️👍", "❤", "⚠️"]
    assert texto.so_emojis("❤️") and texto.so_emojis("🎉🎉") and not texto.so_emojis("🎉" * 4) and not texto.so_emojis("ok 👍")
    assert not texto.so_emojis("123")


def test_o_que_nao_se_ve_sai_e_as_linhas_em_branco_nao_viram_pagina():
    assert texto.limpar("\u202eoi\u200b\ufeff \x00tudo\u00a0bem\r\nsim") == "oi tudo bem\nsim"
    assert texto.limpar("a" + "\n" * 300 + "b") == "a\n\n\nb"
    assert texto.linhas("  \n ") == [] and texto.linhas(None) == []


def test_letra_enfeitada_vira_letra_e_outro_alfabeto_e_indicado():
    assert texto.nome("꧁༺ 𝓜𝓪𝓻𝓲𝓪 ༻꧂ 🌻") == "Maria 🌻"
    assert texto.limpar("Ｊｏｓé 🅼🅰🆁 ᗩᑎᗩ ➊") == "José MAR ANA ❶"
    assert _plano(texto.linhas("oi 你好 tudo")) == ["oi [texto em outro alfabeto] tudo"]
    assert _plano(texto.linhas("oi ツ")) == ["oi □"]
    assert _plano(texto.linhas("```cod 你好 ✅```")) == ["cod [texto em outro alfabeto] ", "✅"]
    assert texto.nome("你好") == ""


def test_corte_nao_parte_emoji_nem_acento():
    assert texto.simples("*Oi*, tudo\nbem?") == "Oi, tudo bem?"
    assert texto.simples("abc 👩🏽‍⚕️ def", 7) == "abc…" and texto.simples("abcdef", 3) == "abc…"


def test_tudo_que_sai_tem_desenho():
    """Nenhuma letra sai como caixinha com defeito: o modo PDF/A do Typst recusa a que nenhuma fonte desenha. Se falhar
    depois de trocar uma fonte, refaça a lista _SEM_DESENHO de texto.py."""
    typst = pytest.importorskip("typst")
    todas = [chr(c) for c in range(0x20, 0x20000) if not 0xD800 <= c < 0xE000
             and unicodedata.category(chr(c)) not in ("Cn", "Cs", "Cc") and chr(c) not in "*_~`>"]
    chegam = [c for c in todas if any(c in t for t in _plano(texto.linhas("a" + c)))]
    assert len(chegam) > 6000
    grupos = [" ".join("a" + c for c in chegam[i:i + 60]) for i in range(0, len(chegam), 60)]
    fontes = typst.Fonts(include_system_fonts=False, include_embedded_fonts=True, font_paths=[str(pdf.FONTES)])
    for formato in ("{}", "*{}*", "_{}_", "```{}```"):
        falas = conversa.montar([_item(n, formato.format(g)) for n, g in enumerate(grupos)])
        dados = pdf.montar_dados(falas, pdf.Capa(escritorio="Escritório", contato="Contato"), BRT)
        typst.compile({"main.typ": (pdf.AQUI / "molde.typ").read_bytes(), "dados.json": json.dumps(dados).encode()},
                      font_paths=fontes, format="pdf", pdf_standards="a-2u")


# ======================================================================================================== as falas
def _falas(caso, **extra):
    return conversa.montar(caso["itens"], nome_contato=caso["sessao"]["contactDetails"]["name"],
                           equipe=conversa.Equipe(exemplo.ATENDENTES), do_banco=caso["banco"], **extra)


def test_conversa_com_ia_diz_quem_falou_e_esconde_o_interno():
    falas = _falas(exemplo.com_ia())
    assert len(falas) == 31 and falas == sorted(falas, key=lambda f: f.em)
    quem = {(f.papel, f.quem) for f in falas}
    assert quem == {("contato", "Maria Aparecida dos Santos"), ("ia", "Júlia"), ("equipe", "Paula Souza"),
                    ("automatica", "Mensagem automática")}
    tudo = json.dumps([vars(f) for f in falas], default=lambda o: vars(o) if hasattr(o, "__dict__") else str(o), ensure_ascii=False)
    for interno in ("NOTA INTERNA", "Transferido para", "anuncio-interno", "*Paula Souza:*"):
        assert interno not in tudo


def test_conversa_sem_ia_sai_igual_sem_nada_no_banco():
    falas = _falas(exemplo.sem_ia())
    assert len(falas) == 19 and conversa.contar(falas).get("ia") is None
    assert {f.quem for f in falas if f.papel == "equipe"} == {"Rafael Lima", "Equipe"}      # do celular a Helena não diz quem


def test_repetida_sai_uma_vez_e_o_empate_segue_o_registro():
    a, b = _item(1, "primeira"), _item(1, "segunda", id="z", createdAt="2026-12-08T12:01:05+00:00")
    assert [f.texto for f in conversa.montar([b, a, dict(a)])] == ["primeira", "segunda"]


def test_periodo_e_o_dia_de_brasilia():
    itens = [_item(1, "23h59 do dia 7", id="a1", timestamp="2026-12-08T02:59:59Z"), _item(2, "meia-noite do dia 8", id="a2", timestamp="2026-12-08T03:00:00Z"),
             _item(3, "fim do dia 8", id="a3", timestamp="2026-12-09T02:59:59Z"), _item(4, "dia 9", id="a4", timestamp="2026-12-09T03:00:00Z")]
    dia = datetime(2026, 12, 8, tzinfo=BRT)
    assert [f.texto for f in conversa.montar(itens, inicio=dia, fim=dia + timedelta(days=1))] == ["meia-noite do dia 8", "fim do dia 8"]


def test_citacao_mostra_quem_e_o_que_mesmo_fora_do_periodo():
    itens = [_item(1, "Você tem carteira assinada?", direction="TO_HUB", userId="us-paula"), _item(2, "Tenho", refId="m0001")]
    fala, = conversa.montar(itens, equipe=conversa.Equipe(exemplo.ATENDENTES), inicio=datetime(2026, 12, 8, 12, 2, tzinfo=timezone.utc))
    assert fala.cita == ("Paula Souza", "Você tem carteira assinada?")


@pytest.mark.parametrize("origem, no_banco, papel, quem", [
    ("API", {"autor": "ia", "agente": "Júlia"}, "ia", "Júlia"),
    ("API", {"autor": "ia", "agente": None}, "ia", "Assistente virtual"),
    ("API", {}, "automatica", "Mensagem automática"),                     # IA antiga (n8n) ou disparo: não inventa quem foi
    ("CAMPAIGN", {"autor": "automacao"}, "automatica", "Mensagem automática"),
    ("DEFAULT", {}, "equipe", "Paula Souza"),
    ("GATEWAY", {"autor": "humano"}, "equipe", "Paula Souza"),
])
def test_quem_falou_do_nosso_lado(origem, no_banco, papel, quem):
    item = _item(1, "Olá", direction="TO_HUB", origin=origem, userId="us-paula")
    fala, = conversa.montar([item], equipe=conversa.Equipe(exemplo.ATENDENTES), do_banco={"m0001": no_banco})
    assert (fala.papel, fala.quem) == (papel, quem)


@pytest.mark.parametrize("escrito, quem, sobra", [
    ("*Paula:* Olá", "Paula Souza", "Olá"), ("*Paula Souza:*\nOlá", "Paula Souza", "Olá"), ("*paula*:\nOlá", "Paula Souza", "Olá"),
    ("*Atenção:* traga o laudo", "Equipe", "*Atenção:* traga o laudo"), ("Olá *Paula:* tudo bem", "Equipe", "Olá *Paula:* tudo bem"),
])
def test_assinatura_da_equipe_vira_o_nome(escrito, quem, sobra):
    fala, = conversa.montar([_item(1, escrito, direction="TO_HUB")], equipe=conversa.Equipe(exemplo.ATENDENTES))
    assert (fala.quem, fala.texto) == (quem, sobra)


def test_audio_usa_a_transcricao_da_helena_e_completa_com_a_nossa():
    da_helena = _item(1, None, type="AUDIO", details={"transcription": {"text": "Eu caí da moto"}})
    nossa = _item(2, None, type="AUDIO")
    sem = _item(3, None, type="AUDIO")
    falas = conversa.montar([da_helena, nossa, sem], do_banco={
        "m0001": {"texto_extraido": "outra coisa"}, "m0002": {"texto_extraido": "[O atendente enviou um áudio. O que ele disse: Bom dia, Maria]"}})
    assert [f.transcricao for f in falas] == ["Eu caí da moto", "Bom dia, Maria", ""]
    assert conversa.contar(falas)["audios_sem_texto"] == 1


def test_anotacao_do_motor_nunca_sai_como_fala():
    from app.midia import AUDIO_NAO_OUVIDO
    from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO
    assert conversa.fala_do_banco(AUDIO_NAO_OUVIDO) == ("", False)
    assert conversa.fala_do_banco("[O lead enviou uma foto. O que aparece: um laudo com CID]") == ("", False)
    assert conversa.fala_do_banco("Quebrei o pé em 2023\n" + NOTA_FIM_NAO_TRANSCRITO) == ("Quebrei o pé em 2023", True)
    assert conversa.fala_do_banco("[O lead enviou um áudio encaminhado de outra pessoa. O que se ouve: Leve o exame]") == ("Leve o exame", False)


def test_apagada_e_nao_entregue_aparecem_como_sao():
    apagada, falhou, espera = conversa.montar([
        _item(1, "segredo apagado", direction="TO_HUB", status="DELETED"), _item(2, "oi", direction="TO_HUB", status="FAILED"),
        _item(3, "oi", direction="TO_HUB", status="WAIT_REPLY")])
    assert apagada.tipo == "apagada" and "segredo" not in str(vars(apagada))
    assert (falhou.situacao, espera.situacao) == ("nao_entregue", "aguardando")


def test_o_que_nao_da_para_mostrar_nunca_some_calado():
    falas = conversa.montar([_item(1, None, type="POLL"), _item(2, ""), _item(3, None, type="VIDEO"), _item(4, None, type="LOCATION")])
    itens = pdf.montar_dados(falas, pdf.Capa(escritorio="E", contato="C"), BRT)["itens"]
    titulos = [c["t"][0]["t"] for g in itens for b in g.get("ms", ()) for c in b["cartoes"]]
    assert titulos == ["Mensagem que não pode ser mostrada aqui"] * 2 + ["Vídeo", "Localização"]


def test_contato_local_e_documento():
    vcard = "BEGIN:VCARD\nVERSION:3.0\nFN:Dr. Caio\nitem1.TEL;waid=5531999990000:+55 31 99999-0000\nEND:VCARD"
    a, b, c = conversa.montar([
        _item(1, vcard, type="CONTACT"), _item(2, None, type="LOCATION", details={"location": {"latitude": -19.9, "longitude": -43.9, "name": "Fórum"}}),
        _item(3, "laudo.pdf", type="DOCUMENT", details={"file": {"id": "x", "name": "laudo.pdf", "mimeType": "application/pdf", "size": 2048}})])
    assert a.contatos == [{"nome": "Dr. Caio", "telefone": "+55 (31) 99999-0000", "email": ""}] and a.texto == ""
    assert b.local["mapa"] == "https://www.google.com/maps?q=-19.900000,-43.900000"
    assert (c.arquivos[0].nome, c.arquivos[0].extensao, c.texto) == ("laudo.pdf", "pdf", "")


def test_grupo_separa_quem_falou():
    itens = [_item(n, "oi", senderId=quem) for n, quem in enumerate(
        ["5531987650001@s.whatsapp.net", "4f0c", "9a1b", "4f0c", None, "123@lid"], 1)]
    assert [f.quem for f in conversa.montar(itens, nome_contato="Família Silva", grupo=True)] == [
        "+55 (31) 98765-0001", "Participante 1", "Participante 2", "Participante 1", "Família Silva", "Participante 3"]
    assert {f.quem for f in conversa.montar(itens, nome_contato="Maria")} == {"Maria"}


@pytest.mark.parametrize("bruto, legivel", [
    ("5531987650001", "+55 (31) 98765-0001"), ("+55 31 3000-4444", "+55 (31) 3000-4444"), ("31987650001", "+55 (31) 98765-0001"),
    ("+1 (305) 555-0100", "+13055550100"), ("123456789012345@lid", ""), ("", ""), (None, ""), ("abc", "")])
def test_telefone(bruto, legivel):
    assert conversa.telefone_legivel(bruto) == legivel


# =============================================================================================== a leitura na Helena
class Rede:
    """A API da Helena de mentira: cada token só enxerga os atendimentos da sua conta, como a de verdade."""

    def __init__(self, contas=None):
        self.contas = contas or {}                    # token -> {"conta":, "sessoes": {id: sessao}, "mensagens": {id: [...]}}
        self.pedidos, self.falhas, self.vazar = [], [], None

    def cliente(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.responder))

    def responder(self, pedido):
        self.pedidos.append(pedido)
        if pedido.url.host == "arquivos.exemplo.com":
            conteudo, tipo = exemplo._desenhar(pedido.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, content=conteudo, headers={"content-type": tipo})
        if self.falhas:
            return httpx.Response(self.falhas.pop(0))
        conta = self.contas.get(pedido.headers.get("authorization", "").removeprefix("Bearer "))
        if conta is None:
            return httpx.Response(401)
        caminho, q = pedido.url.path, pedido.url.params
        if achado := re.fullmatch(r"/chat/v2/session/([\w-]+)", caminho):
            sessao = conta["sessoes"].get(achado.group(1)) or (self.vazar or {}).get(achado.group(1))
            return httpx.Response(200, json=sessao) if sessao else httpx.Response(404)
        if achado := re.fullmatch(r"/chat/v1/session/([\w-]+)/message", caminho):
            itens = conta["mensagens"].get(achado.group(1), [])
            itens = itens if q.get("OrderDirection", "ASCENDING") == "ASCENDING" else itens[::-1]
            tamanho, pagina = int(q["PageSize"]), int(q["PageNumber"])
            return httpx.Response(200, json={"items": itens[(pagina - 1) * tamanho:pagina * tamanho], "totalItems": len(itens),
                                             "hasMorePages": pagina * tamanho < len(itens)})
        if caminho == "/chat/v1/session":
            itens = [s for s in conta["sessoes"].values() if s["contactId"] == q["ContactId"]]
            return httpx.Response(200, json={"items": itens, "hasMorePages": False})
        if caminho == "/chat/v1/channel":
            return httpx.Response(200, json=[{"id": c, "number": n, "companyId": conta["conta"]} for c, n in conta.get("canais", {}).items()])
        if caminho == "/core/v1/agent":
            return httpx.Response(200, json=exemplo.ATENDENTES)
        return httpx.Response(404)


def _sessao(ident, conta=CONTA, **extra):
    return {**exemplo.sessao(ident, "Maria da Silva", "5531987650001", conta=conta), "contactId": "contato-1", **extra}


def _conta(conta=CONTA, **sessoes):
    return {"conta": conta, "sessoes": {i.replace("_", "-"): _sessao(i.replace("_", "-"), conta) for i in sessoes},
            "mensagens": {i.replace("_", "-"): itens for i, itens in sessoes.items()}, "canais": {exemplo.CANAL: exemplo.NUMERO}}


async def _sem_esperar(_segundos):
    return None


def _leitura(rede, token="tk"):
    return LeituraHelena(token, "https://api.helena.teste", rede.cliente(), dormir=_sem_esperar)


async def test_le_todas_as_paginas_uma_de_cada_vez():
    rede, contagem = Rede({"tk": _conta(sessao_1=[_item(n) for n in range(250)])}), []
    itens, faltam = await _leitura(rede).mensagens("sessao-1", contagem.append)
    assert (len(itens), faltam, contagem) == (250, 0, [100, 200, 250]) and len(rede.pedidos) == 3


async def test_pagina_que_pula_mensagem_e_lida_de_novo_em_outra_ordem():
    todas, rede = [_item(n) for n in range(150)], Rede({"tk": _conta(sessao_1=[])})

    def responder(pedido):
        q = pedido.url.params
        certo = todas if q["OrderDirection"] == "ASCENDING" else todas[::-1]
        pagina = certo[(int(q["PageNumber"]) - 1) * 100:int(q["PageNumber"]) * 100]
        if q["OrderDirection"] == "ASCENDING" and q["PageNumber"] == "2":
            pagina = todas[97:147]                                         # a Helena repetiu 3 e pulou 3
        return httpx.Response(200, json={"items": pagina, "totalItems": 150, "hasMorePages": q["PageNumber"] == "1"})

    rede.responder = responder
    itens, faltam = await _leitura(rede).mensagens("sessao-1")
    assert (len({i["id"] for i in itens}), faltam) == (150, 0)


async def test_mensagem_que_a_helena_nao_entrega_e_contada():
    rede = Rede()
    rede.responder = lambda _p: httpx.Response(200, json={"items": [_item(1)], "totalItems": 4, "hasMorePages": False})
    itens, faltam = await _leitura(rede).mensagens("sessao-1")
    assert (len(itens), faltam) == (1, 3)


async def test_conversa_grande_deixa_folga_para_o_motor_da_ia():
    """Todas as leituras de uma conta somadas ficam na metade do limite da Helena (1.000 em 5 min)."""
    from app.exportar_conversa.helena import Ritmo
    relogio, feitos = [0.0], []
    ritmo = Ritmo(lambda: relogio[0])

    async def dormir(segundos):
        relogio[0] += segundos
    rede = Rede({"tk": _conta(sessao_1=[_item(n) for n in range(20_000)])})
    responder = rede.responder
    rede.responder = lambda p: feitos.append(relogio[0]) or responder(p)
    for _ in range(4):
        leitura = LeituraHelena("tk", "https://api.helena.teste", rede.cliente(), dormir=dormir, ritmo=ritmo)
        assert len((await leitura.mensagens("sessao-1"))[0]) == 20_000
    assert len(feitos) == 800 and max(sum(1 for f in feitos if i <= f < i + 300) for i in feitos[::20]) <= 520
    porteiro = acesso.Porteiro(BancoFalso())
    assert porteiro._criar_leitura("tk")._ritmo is porteiro._criar_leitura("tk")._ritmo is not porteiro._criar_leitura("tk2")._ritmo


@pytest.mark.parametrize("vazia", [b"", b"null", b"{}", b'{"message": "x"}'])
async def test_resposta_vazia_da_helena_nao_vira_conversa_sem_mensagem(vazia):
    rede = Rede()
    rede.responder = lambda _p: httpx.Response(200, content=vazia)
    for ler in (_leitura(rede).mensagens, _leitura(rede).amostra, _leitura(rede).atendimentos_do_contato):
        with pytest.raises(ErroHelenaApi, match="lista"):
            await ler("sessao-1")
    rede.responder = lambda _p: httpx.Response(200, json={"items": [], "totalItems": 0, "hasMorePages": False})
    assert await _leitura(rede).mensagens("sessao-1") == ([], 0)


async def test_pagina_repetida_nao_prende_a_leitura():
    rede = Rede()
    rede.responder = lambda _p: httpx.Response(200, json={"items": [_item(1)], "totalItems": 9, "hasMorePages": True})
    itens, faltam = await _leitura(rede).mensagens("sessao-1")
    assert (len(itens), faltam) == (1, 8) and len(rede.pedidos) <= 4
    rede.responder = lambda _p: httpx.Response(200, json={"items": [_item(1)], "hasMorePages": True})
    with pytest.raises(ErroHelenaApi):
        await _leitura(rede).mensagens("sessao-1")


async def test_limite_de_uso_espera_e_continua():
    rede = Rede({"tk": _conta(sessao_1=[_item(1)])})
    rede.falhas = [429, 503, 429]
    assert len((await _leitura(rede).mensagens("sessao-1"))[0]) == 1
    rede.falhas = [429] * 20
    with pytest.raises(ErroHelenaApi) as erro:
        await _leitura(rede).mensagens("sessao-1")
    assert erro.value.motivo == "limite_de_uso"


async def test_lista_de_outro_contato_e_recusada():
    rede = Rede()
    rede.responder = lambda _p: httpx.Response(200, json={"items": [_sessao("sessao-1"), {**_sessao("sessao-2"), "contactId": "outra"}]})
    with pytest.raises(ErroHelenaApi) as erro:
        await _leitura(rede).atendimentos_do_contato("contato-1")
    assert erro.value.motivo == "resposta_invalida"


async def test_id_do_link_nao_vira_caminho_da_api():
    for ruim in ("../../core/v1/agent", "a/b", "x?y=1", "", "a" * 65, None):
        assert not ident_valido(ruim)
    rede = Rede()
    with pytest.raises(ErroHelenaApi):
        await _leitura(rede).atendimento("../v1/channel")
    assert not rede.pedidos


# ======================================================================================================== as fotos
def _foto(largura=1600, altura=1200, formato="JPEG", modo="RGB", **salvar):
    from PIL import Image
    saida = io.BytesIO()
    Image.effect_noise((largura, altura), 60).convert(modo).save(saida, formato, **salvar)
    return saida.getvalue()


def test_foto_sai_menor_em_pe_e_sem_os_dados_do_celular():
    Image = pytest.importorskip("PIL.Image")
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "CelularDaMaria"                        # deitada; e a marca do aparelho
    pronta, extensao, largura, altura = imagens.reduzir(_foto(exif=exif), 1100, 78)
    assert (extensao, largura, altura) == ("jpg", 825, 1100) and b"CelularDaMaria" not in pronta
    assert imagens.reduzir(_foto(300, 300, "PNG", "RGBA"), 240, 80, transparente=True)[1:] == ("png", 240, 240)
    from unittest import mock
    with mock.patch.object(imagens, "LIMITE_INTEIRA", 50_000), pytest.raises(imagens.SemImagem, match="tamanho"):
        imagens.reduzir(_foto(300, 300, "PNG"), 240, 80)                     # formato que abre inteiro na memória tem limite menor
    for ruim in (b"nao e foto", b""):
        with pytest.raises(imagens.SemImagem):
            imagens.reduzir(ruim, 100, 80)


@pytest.mark.parametrize("url", ["http://arquivos.exemplo.com/a.jpg", "https://127.0.0.1/a.jpg", "https://10.0.0.5/a.jpg", "https://[::1]/a",
                                 "https://169.254.169.254/latest/meta-data", "https://localhost/a.jpg", "file:///etc/passwd", "ftp://x/y", ""])
async def test_foto_nunca_e_buscada_na_rede_interna(url):
    rede = Rede()
    with pytest.raises(imagens.SemImagem):
        await imagens.baixar(url, rede.cliente())
    assert not rede.pedidos


async def test_redirecionamento_tambem_e_conferido():
    async def conferir(host):
        return host == "arquivos.exemplo.com"

    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _p: httpx.Response(302, headers={"location": "https://interno.local/x"})))
    with pytest.raises(imagens.SemImagem, match="endereco"):
        await imagens.baixar("https://arquivos.exemplo.com/a.jpg", http, conferir=conferir)


async def test_foto_que_falha_vira_indicacao_e_o_total_tem_limite(monkeypatch):
    pytest.importorskip("PIL")

    def responder(pedido):
        nome = pedido.url.path.rsplit("/", 1)[-1]
        return httpx.Response(404) if nome.startswith("falta") else httpx.Response(200, content=_foto(900, 900))

    itens = [_item(n, None, type="IMAGE", details={"file": {"id": str(n), "mimeType": "image/jpeg", "publicUrl": f"https://a.com/{nome}"}})
             for n, nome in enumerate(("a.jpg", "falta.jpg", "b.jpg", "c.jpg"), 1)]
    http = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    falas = conversa.montar(itens)
    prontas, fora = await imagens.preparar(falas, http, conferir=exemplo.sempre_publico)
    assert len(prontas) == 3 and fora == 1 and [bool(f.arquivos[0].imagem) for f in falas] == [True, False, True, True]
    monkeypatch.setattr(imagens, "TOTAL_BYTES", 150_000)
    prontas, fora = await imagens.preparar(conversa.montar(itens), http, conferir=exemplo.sempre_publico)
    assert sum(map(len, prontas.values())) <= 150_000 and fora == 4 - len(prontas)


# =========================================================================================================== o PDF
def _ler_pdf(conteudo):
    from pypdf import PdfReader
    leitor = PdfReader(io.BytesIO(conteudo))
    return leitor, [p.extract_text() for p in leitor.pages]


def _capa(**extra):
    return pdf.Capa(**{"escritorio": exemplo.ESCRITORIO, "contato": "Maria Aparecida dos Santos", "telefone": "+55 (31) 98765-0001",
                       "numero": "+55 (31) 3000-4444", "exportado_em": datetime(2026, 12, 27, 18, 40, tzinfo=BRT), **extra})


async def test_pdf_da_conversa_com_ia():
    pytest.importorskip("typst")
    falas = _falas(exemplo.com_ia())
    async with exemplo.http_de_mentira() as http:
        fotos, _ = await imagens.preparar(falas, http, conferir=exemplo.sempre_publico)
    leitor, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(), fotos, BRT))
    tudo = "\n".join(paginas)
    for certo in ("Conversa com Maria Aparecida dos Santos", "Almeida & Rocha Advogados", "Terça-feira, 8 de dezembro de 2026", "Júlia",
                  "Paula Souza", "coloquei placa e oito parafusos", "transcrição automática", "sem transcrição", "CAT - Maria Aparecida.pdf",
                  "Mensagem apagada", "Não entregue", "Exportado em", "27/12/2026 às 18:40", "resposta da assistente virtual"):
        assert certo in tudo, certo
    for errado in ("NOTA INTERNA", "Transferido para", "anuncio-interno", "quadro.jpg", "us-paula"):
        assert errado not in tudo and errado.encode() not in leitor.stream.getvalue()
    for n, pagina in enumerate(paginas, 1):
        assert f"Página {n} de {len(paginas)}" in pagina
        alto = "".join(pagina.split("\n")[:2])
        assert n == 1 or "(continuação)" in alto or alto.startswith("Quarta-feira, 9")      # o dia se repete no alto, ou começa ali
    assert sum(len(p.images) for p in leitor.pages) >= 4                     # 2 fotos, a figurinha e o quadro do vídeo
    assert leitor.metadata.title == "Conversa com Maria Aparecida dos Santos"
    assert "https://www.planalto.gov.br/ccivil_03/leis/l8213cons.htm" in str(
        [a.get_object().get("/A") for p in leitor.pages for a in p.get("/Annots", [])])


async def test_muitas_fotos_juntas_saem_de_duas_em_duas():
    pytest.importorskip("typst")
    falas = _falas(exemplo.sem_ia())                                        # três fotos no mesmo minuto e uma com legenda
    async with exemplo.http_de_mentira() as http:
        fotos, fora = await imagens.preparar(falas, http, conferir=exemplo.sempre_publico)
    grupo = pdf.montar_dados(falas, _capa(), BRT)["itens"][3]
    assert [(len(m["fotos"]), m["h"], m["l"]) for m in grupo["ms"]] == [(0, "10:40", 0), (2, "10:52", 0), (1, "10:52", 0), (1, "10:53", 0)]
    leitor, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(), fotos, BRT))
    assert fora == 0 and sum(len(p.images) for p in leitor.pages) == 4 and "\n".join(paginas).count("10:52") == 2
    citada = conversa.Fala(id="x", em=falas[0].em, papel="contato", quem="João", tipo="imagem", cita=("Paula", "manda as fotos"),
                           arquivos=[conversa.Arquivo("imagem", imagem="a.jpg", largura=9, altura=9) for _ in range(5)])
    partes = pdf.montar_dados([citada], _capa(), BRT)["itens"][1]["ms"]
    assert [("cita" in m, len(m["fotos"])) for m in partes] == [(True, 2), (False, 2), (False, 1)]


async def test_pdf_de_um_grupo_diz_quem_falou():
    pytest.importorskip("typst")
    caso = exemplo.em_grupo()
    falas = conversa.montar(caso["itens"], nome_contato="Família da dona Tereza", equipe=conversa.Equipe(exemplo.ATENDENTES),
                            grupo=True)
    _, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(contato="Família da dona Tereza", telefone="", grupo=True,
                                                                          canal="Grupo do WhatsApp"), {}, BRT))
    for certo in ("Conversa do grupo Família da dona Tereza", "Grupo do WhatsApp", "+55 (31) 98765-0011", "Participante 1", "Participante 2",
                  "Paula Souza"):
        assert certo in paginas[0], certo
    assert "@lid" not in paginas[0] and "88812345678901" not in paginas[0]


async def test_pdf_sem_o_selo_da_ia_nao_fala_de_ia():
    pytest.importorskip("typst")
    _, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, _falas(exemplo.com_ia()), _capa(mostrar_ia=False), {}, BRT))
    tudo = "\n".join(paginas)
    assert "Júlia" in tudo and "assistente virtual" not in tudo and not re.search(r"\bIA\b", tudo)
    assert "não incluída neste PDF" in tudo                                 # sem as fotos, cada uma tem a indicação


async def test_conversa_longa_sai_inteira_na_ordem_e_cada_pagina_diz_quem_fala():
    pytest.importorskip("typst")
    falas = _falas(exemplo.longa(900))
    _, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(), {}, BRT))
    assert [int(n) for p in paginas for n in re.findall(r"\[(\d+)\]", p)] == list(range(1, 901))
    for pagina in paginas[1:]:
        alto = " ".join(pagina.split("\n")[:4])
        assert "de 2026" in alto and any(nome in alto for nome in ("Antônia Pereira", "Júlia", "Paula Souza"))


async def test_conversa_gigante_e_montada_em_partes_e_sai_num_pdf_so(monkeypatch):
    pytest.importorskip("typst")
    monkeypatch.setattr(pdf, "POR_PARTE", 100)                              # 260 falas, 15 por dia: 3 partes
    caso = exemplo.longa(260)
    caso["itens"][199]["text"] += " https://meu.inss.gov.br/lei"
    caso["itens"][130].update(type="IMAGE", text="[131] foto", details={"file": exemplo._arquivo("laudo.jpg", "image/jpeg", 9)})
    falas, passos = _falas(caso), []
    async with exemplo.http_de_mentira() as http:
        fotos, _ = await imagens.preparar(falas, http, conferir=exemplo.sempre_publico)
    leitor, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(contato="Antônia Pereira"), fotos, BRT,
                                                       avisar=lambda *a: passos.append(a)))
    assert passos == [(n, 6) for n in range(1, 7)]
    assert [int(n) for p in paginas for n in re.findall(r"\[(\d+)\]", p)] == list(range(1, 261))
    assert all(f"Página {n} de {len(paginas)}" in p for n, p in enumerate(paginas, 1))
    assert sum("Exportado em" in p for p in paginas) == 1 and "Exportado em" in paginas[0]
    titulo, dias = leitor.outline
    assert titulo.title == leitor.metadata.title == "Conversa com Antônia Pereira" and len(dias) == 18
    for dia in dias:
        assert dia.title in paginas[leitor.get_destination_page_number(dia)]
    assert sum(len(p.images) for p in leitor.pages) == 1 and leitor.root_object["/Lang"] == "pt-BR"
    assert "https://meu.inss.gov.br/lei" in str([a.get_object().get("/A") for p in leitor.pages for a in p.get("/Annots", [])])


def test_as_partes_cortam_na_virada_do_dia(monkeypatch):
    monkeypatch.setattr(pdf, "POR_PARTE", 10)
    grupo = lambda n: {"k": "g", "ms": [None] * n}                          # noqa: E731
    dia = lambda t: {"k": "dia", "t": t}                                    # noqa: E731
    partes = pdf.dividir([dia("A"), grupo(8), grupo(4), dia("B"), grupo(3), dia("C"), *[grupo(4)] * 5])
    assert [[i.get("t") or len(i["ms"]) for i in p] for p in partes] == [["A", 8, 4], ["B", 3, "C", 4, 4, 4], ["C (continuação)", 4, 4]]
    assert pdf.dividir([]) == [[]]
    robo = [_item(n, "oi") for n in range(700)]                              # um remetente que não para também se divide
    grupos = [i for i in pdf.montar_dados(conversa.montar(robo), _capa(), BRT)["itens"] if i["k"] == "g"]
    assert max(len(g["ms"]) for g in grupos) == pdf.MAX_NO_GRUPO and sum(len(g["ms"]) for g in grupos) == 700


async def test_o_que_a_pessoa_escreve_nunca_vira_comando():
    pytest.importorskip("typst")
    veneno = '#import "main.typ" #eval("1+1") #read("/etc/passwd") $x$ @ref <a> \\ // fim /* x'
    itens = [_item(1, veneno), _item(2, "k" * 5000), _item(3, "\n".join(f"{i}. linha" for i in range(200)))]
    _, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, conversa.montar(itens, nome_contato=veneno), _capa(contato=veneno), {}, BRT))
    assert '#read("/etc/passwd")' in " ".join("\n".join(paginas).split()) and "199." in paginas[-1]


def test_erro_do_montador_nao_leva_a_conversa(monkeypatch):
    chamado = {}

    class Processo:
        returncode, demora = 1, False

        def __init__(self, *_a, **k):
            chamado.update(k)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

        def communicate(self, _entrada, timeout):
            if self.demora:
                raise pdf.subprocess.TimeoutExpired("x", timeout, output=b"segredo da Maria")
            return b"", 'Traceback\n  File "x"\ntypst.TypstError: segredo da Maria'.encode()

        def kill(self):
            chamado["parou"] = True

        def poll(self):
            return 1

    monkeypatch.setenv("AGENTESIA_BANCO_URL", "postgres://segredo")
    monkeypatch.setattr(pdf.subprocess, "Popen", Processo)
    with pytest.raises(pdf.ErroPdf) as erro:
        pdf.gerar(conversa.montar([_item(1, "segredo da Maria")]), _capa(), {}, BRT)
    assert "Maria" not in str(erro.value) and "TypstError" in str(erro.value)
    assert not [n for n in chamado["env"] if n.upper().startswith(("AGENTESIA_", "OPENAI_", "SUPABASE_"))]
    monkeypatch.setattr(Processo, "demora", True)
    with pytest.raises(pdf.PassouDoPrazo, match="prazo") as erro:
        pdf.gerar(conversa.montar([_item(1)]), _capa(), {}, BRT)
    assert chamado["parou"]
    assert erro.value.__cause__ is None and erro.value.__suppress_context__


@pytest.mark.parametrize("contato, arquivo", [
    ("Maria Aparecida", "Conversa - Maria Aparecida - 27-12-2026.pdf"), ("../../etc/passwd", "Conversa - etcpasswd - 27-12-2026.pdf"),
    ("🌻", "Conversa - 27-12-2026.pdf"), ('João "Zé" <x>\n', "Conversa - João Zé x - 27-12-2026.pdf"), ("꧁𝓐𝓷𝓪꧂", "Conversa - Ana - 27-12-2026.pdf")])
def test_nome_do_arquivo(contato, arquivo):
    assert pdf.nome_do_arquivo(contato, datetime(2026, 12, 27, tzinfo=BRT)) == arquivo


# =========================================================================================================== acesso
class BancoFalso:
    """O que o LeitorExportar responde, com duas contas no Ouro e o que cada teste mudar."""

    def __init__(self, **extra):
        self.contas = {CONTA: self._escritorio("esc-1"), OUTRA_CONTA: self._escritorio("esc-2")}
        self.contas[CONTA].update(extra)
        self.tokens = {"esc-1": "tk", "esc-2": "tk-2"}
        self.do_banco, self.registros, self.pedidos_do_banco = {}, [], []

    @staticmethod
    def _escritorio(ident):
        return {"id": ident, "nome": "Almeida & Rocha", "logo": None, "ativo": True, "plano": "Ouro", "selo_do_plano": "🥇", "liberado": True}

    async def escritorio(self, id_conta):
        return self.contas.get(id_conta)

    async def planos_que_liberam(self, escritorio):
        return {"atual": {"nome": escritorio["plano"], "selo": None}, "liberam": [{"nome": "Ouro", "selo": "🥇"}]}

    async def token(self, id_escritorio):
        return self.tokens.get(id_escritorio)

    async def completar(self, id_escritorio, ids):
        self.pedidos_do_banco.append((id_escritorio, len(ids)))
        return {i: self.do_banco[i] for i in ids if i in self.do_banco}

    async def registrar(self, **dados):
        self.registros.append(dados)


def _ids(sessao="sessao-1", conta=CONTA, **extra):
    return {"id_da_conta": conta, "id_do_atendimento": sessao, "id_do_usuario": "us-paula", "assinatura": acesso.assinar(conta), **extra}


def _exportador(rede, banco=None, **extra):
    http = rede.cliente()
    porteiro = acesso.Porteiro(banco or BancoFalso(), criar_leitura=lambda token: LeituraHelena(
        token, "https://api.helena.teste", http, dormir=_sem_esperar))
    return servico.Exportador(porteiro, http=http, conferir_endereco=exemplo.sempre_publico, **extra)


def _rede():
    return Rede({"tk": _conta(sessao_1=[_item(n, f"mensagem {n}") for n in range(1, 4)]),
                 "tk-2": _conta(OUTRA_CONTA, sessao_2=[_item(9, "da outra conta")])})


async def test_abre_com_o_link_da_conta():
    aberto = await _exportador(_rede()).porteiro.abrir(acesso.ler_ids(_ids()))
    assert aberto.atendimento["id"] == "sessao-1" and aberto.contato["name"] == "Maria da Silva"


async def test_sem_os_ids_pede_para_abrir_pelo_botao():
    for ids in ({}, _ids(sessao=""), _ids(sessao="{sessionId}"), {**_ids(), "id_da_conta": "{companyId}"}):
        with pytest.raises(acesso.ErroAcesso) as erro:
            await _exportador(_rede()).porteiro.abrir(acesso.ler_ids(ids))
        assert erro.value.situacao == "sem_ids"


async def test_link_de_uma_conta_nunca_abre_a_conversa_de_outra():
    rede, banco = _rede(), BancoFalso()
    porteiro = _exportador(rede, banco).porteiro
    da_minha = acesso.hmac.new(SEGREDO.encode(), f"exportar:{CONTA}".encode(), "sha256").hexdigest()[:32]
    for ids in (_ids(conta=OUTRA_CONTA, sessao="sessao-2", assinatura=da_minha),       # troquei a conta no endereço
                _ids(assinatura=""), _ids(assinatura="0" * 32), _ids(assinatura=da_minha[:-1]), _ids(conta="1 or 1=1")):
        with pytest.raises(acesso.ErroAcesso) as erro:
            await porteiro.abrir(acesso.ler_ids(ids))
        assert erro.value.situacao == "sem_permissao"
    assert not rede.pedidos                                                             # nem chegou na Helena
    with pytest.raises(acesso.ErroAcesso) as erro:                                      # atendimento da outra com o meu link
        await porteiro.abrir(acesso.ler_ids(_ids(sessao="sessao-2")))
    assert erro.value.situacao == "nao_achado"


async def test_atendimento_de_outra_conta_e_barrado_mesmo_se_a_helena_entregar():
    rede = _rede()
    rede.vazar = {"sessao-2": _sessao("sessao-2", OUTRA_CONTA)}
    porteiro = _exportador(rede).porteiro
    with pytest.raises(acesso.ErroAcesso) as erro:
        await porteiro.abrir(acesso.ler_ids(_ids(sessao="sessao-2")))
    assert erro.value.situacao == "nao_achado"
    # Sem dizer a conta, vale o dono do token: token guardado no escritório errado também não abre.
    rede.vazar = {"sessao-3": {**_sessao("sessao-3"), "companyId": None}}
    assert (await porteiro.abrir(acesso.ler_ids(_ids(sessao="sessao-3")))).atendimento["id"] == "sessao-3"
    trocado = BancoFalso()
    trocado.tokens["esc-1"] = "tk-2"
    with pytest.raises(acesso.ErroAcesso) as erro:
        await _exportador(rede, trocado).porteiro.abrir(acesso.ler_ids(_ids(sessao="sessao-3")))
    assert erro.value.situacao == "nao_achado"


@pytest.mark.parametrize("extra, situacao, status", [
    ({"liberado": False, "plano": "Prata"}, "sem_plano", 403), ({"liberado": None}, "sem_plano", 403), ({"ativo": False}, "sem_conta", 403)])
async def test_plano_e_situacao_da_conta(extra, situacao, status):
    rede = _rede()
    with pytest.raises(acesso.ErroAcesso) as erro:
        await _exportador(rede, BancoFalso(**extra)).porteiro.abrir(acesso.ler_ids(_ids()))
    assert (erro.value.situacao, erro.value.status) == (situacao, status) and not rede.pedidos
    assert situacao != "sem_plano" or erro.value.extra["planos"]["liberam"][0]["nome"] == "Ouro"


async def test_conta_que_nao_e_nossa_e_conta_sem_token():
    desconhecida, banco = str(uuid.uuid4()), BancoFalso()
    porteiro = _exportador(_rede(), banco).porteiro
    with pytest.raises(acesso.ErroAcesso) as erro:
        await porteiro.abrir(acesso.ler_ids(_ids(conta=desconhecida)))
    assert erro.value.situacao == "sem_conta"
    banco.tokens = {}
    with pytest.raises(acesso.ErroAcesso) as erro:
        await porteiro.abrir(acesso.ler_ids(_ids()))
    assert erro.value.situacao == "sem_token"


async def test_token_trocado_no_painel_vale_na_proxima_tentativa():
    banco = BancoFalso()
    banco.tokens["esc-1"] = "vencido"
    porteiro = _exportador(_rede(), banco).porteiro
    with pytest.raises(acesso.ErroAcesso) as erro:
        await porteiro.abrir(acesso.ler_ids(_ids()))
    assert erro.value.situacao == "sem_token"
    banco.tokens["esc-1"] = "tk"
    assert (await porteiro.abrir(acesso.ler_ids(_ids()))).atendimento


async def test_sem_configurar_o_app_fica_fechado(monkeypatch):
    monkeypatch.delenv("AGENTESIA_EXPORTAR_SEGREDO")
    porteiro = _exportador(_rede()).porteiro
    with pytest.raises(acesso.ErroAcesso) as erro:
        await porteiro.abrir(acesso.ler_ids({**_ids(), "assinatura": acesso.assinar(CONTA, "")}))
    assert (erro.value.situacao, erro.value.status) == ("nao_configurado", 503)
    monkeypatch.setenv("AGENTESIA_EXPORTAR_CHAVE", "chave-de-todas")
    assert await porteiro.abrir(acesso.ler_ids(_ids(chave="chave-de-todas")))
    for chave in ("", "errada"):
        with pytest.raises(acesso.ErroAcesso):
            await porteiro.abrir(acesso.ler_ids(_ids(chave=chave)))
    monkeypatch.setenv("AGENTESIA_EXPORTAR_SEGREDO", SEGREDO)                           # com segredo, a chave única não vale mais
    with pytest.raises(acesso.ErroAcesso):
        await porteiro.abrir(acesso.ler_ids(_ids(chave="chave-de-todas", assinatura="")))


def test_link_do_botao(capsys):
    links.principal(["https://exportar.exemplo.com/", CONTA])
    saiu = capsys.readouterr().out
    assert (f"https://exportar.exemplo.com/?id_da_conta={CONTA}&id_do_atendimento={{sessionId}}&id_do_usuario={{userId}}"
            f"&assinatura={acesso.assinar(CONTA)}") in saiu and SEGREDO not in saiu
    with pytest.raises(SystemExit):
        links.principal(["http://sem-cadeado.com", CONTA])
    with pytest.raises(SystemExit, match="Copie de novo"):
        links.principal(["https://exportar.exemplo.com", CONTA[:-1]])


@pytest.mark.parametrize("modo", ["por conta", "único"])
async def test_link_gerado_abre_a_conversa_certa_e_so_ela(modo, monkeypatch, capsys):
    """Do comando ao clique: a Helena preenche os campos do link e a tela manda o que veio nele."""
    from urllib.parse import parse_qsl, urlsplit
    if modo == "único":
        monkeypatch.delenv("AGENTESIA_EXPORTAR_SEGREDO")
        monkeypatch.setenv("AGENTESIA_EXPORTAR_CHAVE", "chave longa+1&%")
        links.principal(["https://exportar.exemplo.com/"])
    else:
        await asyncio.to_thread(links.principal, ["https://exportar.exemplo.com/", CONTA.upper()])
    link = capsys.readouterr().out.split()[-1]

    def clicar(**campos):
        for campo, valor in campos.items():
            assert campo == "companyId" or f"{{{campo}}}" in link
        cheio = link
        for campo, valor in campos.items():
            cheio = cheio.replace(f"{{{campo}}}", valor)
        assert "{" not in cheio
        return dict(parse_qsl(urlsplit(cheio).query))
    async with _cliente(criar_app(_exportador(_rede()))) as c:
        certo = clicar(companyId=CONTA, sessionId="sessao-1", userId="us-paula")
        assert (await c.post("/estado", json=certo)).json()["situacao"] == "ok"
        assert (await c.post("/estado", json={**certo, "id_do_atendimento": "sessao-2"})).status_code == 404      # é da outra conta
        assert (await c.post("/estado", json={k: v for k, v in certo.items() if k not in ("assinatura", "chave")})).status_code == 401
        sem_preencher = dict(parse_qsl(urlsplit(link).query))
        assert (await c.post("/estado", json=sem_preencher)).json()["situacao"] == "sem_ids"
        if modo == "por conta":                                 # o link de uma conta com o id de outra não abre nada
            assert (await c.post("/estado", json={**certo, "id_da_conta": OUTRA_CONTA, "id_do_atendimento": "sessao-2"})).status_code == 401


def test_com_a_chave_unica_o_comando_da_um_link_so(monkeypatch, capsys):
    monkeypatch.delenv("AGENTESIA_EXPORTAR_SEGREDO", raising=False)
    monkeypatch.setenv("AGENTESIA_EXPORTAR_CHAVE", "chave longa+1")
    links.principal(["https://exportar.exemplo.com/"])
    endereco = capsys.readouterr().out.split()[-1]
    assert "id_da_conta={companyId}&id_do_atendimento={sessionId}" in endereco and endereco.endswith("&chave=chave%20longa%2B1")


# ======================================================================================================= o serviço
async def _esperar(exportador, trabalho):
    for _ in range(600):
        if not trabalho.rodando:
            return trabalho
        await asyncio.sleep(0.02)
    raise AssertionError("não terminou")


@pytest.fixture
def pdf_rapido(monkeypatch):
    """No lugar do montador: guarda o que ia para a página (os testes do PDF de verdade estão acima)."""
    feitos = []
    monkeypatch.setattr(pdf, "gerar", lambda falas, capa, fotos, fuso, **_k: feitos.append((falas, capa, fotos)) or b"%PDF-1.7 teste")
    return feitos


async def test_conversa_completa_junta_os_atendimentos_do_mesmo_numero(pdf_rapido):
    conta = _conta(sessao_1=[_item(5, "de hoje")], antiga_1=[_item(1, "do mês passado")], outro_numero=[_item(2, "no outro número")],
                   mesmo_numero=[_item(3, "no número antes da troca")], de_outra=[_item(4, "de outra pessoa")])
    conta["sessoes"]["outro-numero"]["channelId"], conta["sessoes"]["mesmo-numero"]["channelId"] = "canal-2", "canal-3"
    conta["sessoes"]["de-outra"]["contactId"] = "contato-2"
    conta["canais"] = {exemplo.CANAL: "553130004444", "canal-2": "553139990000", "canal-3": "+55 (31) 3000-4444"}
    exportador = _exportador(Rede({"tk": conta}))
    estado = await exportador.estado(acesso.ler_ids(_ids()))
    assert (estado["atendimentos"], estado["outros_numeros"], estado["mensagens"]) == (3, 1, 1)
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {"escopo": "completa"}))
    assert t.fase == "pronto" and [f.texto for f in pdf_rapido[0][0]] == ["do mês passado", "no número antes da troca", "de hoje"]
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {"escopo": "atendimento"}))
    assert [f.texto for f in pdf_rapido[1][0]] == ["de hoje"]


async def test_opcoes_do_pdf(pdf_rapido):
    banco, rede = BancoFalso(), _rede()
    banco.do_banco = {"m0002": {"autor": "ia", "agente": "Júlia"}}
    rede.contas["tk"]["mensagens"]["sessao-1"][1].update(direction="TO_HUB", origin="API")
    exportador = _exportador(rede, banco)
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {
        "escopo": "periodo", "de": "2026-12-08", "ate": "2026-12-08", "marcar_ia": False, "fotos": False, "nome": " Dona  *Maria* "}))
    capa = pdf_rapido[0][1]
    assert (capa.contato, capa.periodo_pedido, capa.mostrar_ia, capa.telefone) == ("Dona Maria", "08/12/2026", False, "+55 (31) 98765-0001")
    assert t.publico()["da_ia"] == 1 and t.publico()["paginas"] == 0 and t.nome.startswith("Conversa - Dona Maria - ")
    assert banco.pedidos_do_banco[-1] == ("esc-1", 3)


@pytest.mark.parametrize("corpo, trecho", [
    ({"escopo": "periodo"}, "data de início"), ({"escopo": "periodo", "de": "2026-12-10", "ate": "2026-12-01"}, "depois"),
    ({"escopo": "tudo"}, "Escolha"), ({"escopo": "periodo", "de": "2026-13-40", "ate": "x"}, "data de início")])
async def test_pedido_errado_explica(corpo, trecho):
    with pytest.raises(servico.ErroPedido, match=trecho):
        await _exportador(_rede()).iniciar(acesso.ler_ids(_ids()), corpo)


async def test_periodo_vazio_e_falha_na_leitura(pdf_rapido):
    rede = _rede()
    exportador = _exportador(rede)
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {"escopo": "periodo", "de": "2025-01-01", "ate": "2025-01-02"}))
    assert (t.fase, t.erro) == ("erro", "Não tem mensagem nesse período.") and not t.pdf
    normal = rede.responder
    rede.responder = lambda p: httpx.Response(500) if p.url.path.endswith("/message") else normal(p)
    exportador = _exportador(rede)
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    assert t.fase == "erro" and "Não consegui ler a conversa inteira" in t.erro and not pdf_rapido


async def test_mensagem_que_faltou_sai_avisada_na_tela_e_no_pdf(pdf_rapido):
    rede = _rede()
    normal = rede.responder
    rede.responder = lambda p: httpx.Response(200, json={"items": [_item(1)], "totalItems": 3, "hasMorePages": False}) \
        if p.url.path.endswith("/message") else normal(p)
    exportador = _exportador(rede)
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    assert t.fase == "pronto" and "2 mensagens não puderam ser lidas" in t.avisos[0]
    assert "2 mensagens não puderam ser lidas" in pdf_rapido[0][1].avisos[0]


async def test_desistir_do_pdf_encerra_o_montador():
    pytest.importorskip("typst")
    parada = pdf.Parada()
    tarefa = asyncio.create_task(asyncio.to_thread(pdf.gerar, _falas(exemplo.longa(1500)), _capa(), {}, BRT, parada=parada))
    while not parada._processo:
        await asyncio.sleep(0.01)
    parada.parar()
    with pytest.raises(pdf.ErroPdf, match="cancelado"):
        await asyncio.wait_for(tarefa, 20)
    assert parada._processo.poll() is not None


async def test_mensagem_com_muitos_contatos_nao_sai_da_folha():
    pytest.importorskip("typst")
    fala = conversa.Fala(id="x", em=datetime(2026, 12, 8, 12, tzinfo=BRT), papel="contato", quem="João", tipo="contato",
                         contatos=[{"nome": f"Pessoa Numero {n}", "telefone": "+55 (31) 98765-0001"} for n in range(1, 61)])
    leitor, _ = _ler_pdf(await asyncio.to_thread(pdf.gerar, [fala], _capa(), {}, BRT))
    vistos = []

    def visto(texto, cm, tm, *_resto):
        if "Pessoa" in texto:
            vistos.append(cm[5] + cm[3] * tm[5])
    for pagina in leitor.pages:
        pagina.extract_text(visitor_text=visto)
    juntos = " ".join(" ".join(p.extract_text().split()) for p in leitor.pages)
    assert all(f"Pessoa Numero {n} " in juntos + " " for n in range(1, 61)) and len(leitor.pages) >= 3 and min(vistos) > 0


@pytest.mark.parametrize("texto", [" " * 60_000 + "fim", " \n" * 20_000, "*" * 30_000, "_ " * 15_000, "https://" * 4_000, "a@" * 15_000,
                                   "```" * 10_000, "> " * 15_000, "1. " * 10_000, "\u200d" * 30_000, "😊" * 15_000, "+55 " * 8_000])
def test_texto_feito_para_travar_nao_trava(texto):
    from app.exportar_conversa.texto import linhas
    inicio = time.process_time()
    linhas(texto), servico.ler_opcoes({"nome": texto})
    assert time.process_time() - inicio < 2.5


async def test_sem_permissao_o_app_nem_le_o_pedido(monkeypatch):
    monkeypatch.setattr(servico, "ler_opcoes", lambda _c: pytest.fail("leu antes de conferir"))
    with pytest.raises(acesso.ErroAcesso):
        await _exportador(_rede()).iniciar(acesso.ler_ids(_ids(assinatura="0" * 32)), {"nome": "x"})


async def test_foto_so_e_baixada_quando_tem_lugar(monkeypatch):
    pytest.importorskip("PIL")
    na_memoria, pico = 0, 0
    foto, _tipo = exemplo._desenhar("laudo.jpg")

    async def baixar(*_a, **_k):
        nonlocal na_memoria, pico
        na_memoria += 1
        pico = max(pico, na_memoria)
        return foto
    reduzir = imagens.reduzir

    def contar(*a, **k):
        nonlocal na_memoria
        try:
            return reduzir(*a, **k)
        finally:
            na_memoria -= 1
    monkeypatch.setattr(imagens, "baixar", baixar)
    monkeypatch.setattr(imagens, "reduzir", contar)
    vagas = imagens.Vagas()
    conversas = [[conversa.Fala(id=str(n), em=datetime(2026, 12, 8, tzinfo=BRT), papel="contato", quem="x", tipo="imagem",
                                arquivos=[conversa.Arquivo("imagem", url="https://x/laudo.jpg")]) for n in range(12)] for _ in range(2)]
    prontas = await asyncio.gather(*(imagens.preparar(f, None, vagas=vagas) for f in conversas))
    assert [(len(p), fora) for p, fora in prontas] == [(12, 0), (12, 0)] and pico <= imagens.AO_MESMO_TEMPO


async def test_aviso_de_mensagem_que_faltou_tem_linha_propria_no_pdf():
    pytest.importorskip("typst")
    falas, aviso = _falas(exemplo.sem_ia()), "Atenção: 3 mensagens não puderam ser lidas nesta exportação."
    assert aviso not in pdf.montar_dados(falas, _capa(avisos=[aviso]), BRT)["notas"]
    _, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(avisos=[aviso]), {}, BRT))
    assert aviso in paginas[0].split("\n")


def test_logo_branca_de_fundo_transparente_fica_de_fora():
    Image = pytest.importorskip("PIL.Image")

    def png(cor, cheio=True):
        saida, imagem = io.BytesIO(), Image.new("RGBA", (40, 20), (0, 0, 0, 0))
        if cheio:
            imagem.paste(cor, (5, 5, 35, 15))
        imagem.save(saida, "PNG")
        return saida.getvalue()

    assert imagens._some_no_branco(png((255, 255, 255, 255))) and imagens._some_no_branco(png(None, cheio=False))
    assert not imagens._some_no_branco(png((0, 133, 42, 255))) and not imagens._some_no_branco(png((200, 160, 60, 255)))


async def test_limites_por_conta(pdf_rapido, monkeypatch):
    exportador = _exportador(_rede())
    solta = asyncio.Event()

    async def parado(*_a):
        await solta.wait()
        raise servico.ErroPedido("fim")
    monkeypatch.setattr(exportador, "_gerar", parado)
    feitos = [await exportador.iniciar(acesso.ler_ids(_ids()), {}) for _ in range(servico.POR_CONTA)]
    with pytest.raises(acesso.ErroAcesso) as erro:
        await exportador.iniciar(acesso.ler_ids(_ids()), {})
    assert erro.value.status == 429
    outra = await exportador.iniciar(acesso.ler_ids(_ids("sessao-2", OUTRA_CONTA)), {})                 # a outra conta segue livre
    await asyncio.sleep(0.02)
    assert [t.fase for t in (*feitos, outra)] == ["lendo", "fila", "fila", "lendo"]                     # e não espera por esta
    solta.set()
    for t in (*feitos, outra):
        await _esperar(exportador, t)
    for _ in range(servico.POR_JANELA - servico.POR_CONTA):
        await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    with pytest.raises(acesso.ErroAcesso, match="muitas conversas"):
        await exportador.iniciar(acesso.ler_ids(_ids()), {})


async def test_pdf_pronto_vence_e_a_guarda_tem_tamanho(pdf_rapido, monkeypatch):
    relogio = [1000.0]
    exportador = _exportador(_rede(), agora=lambda: relogio[0])
    t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    assert exportador.andamento(t.codigo) is t and len(t.codigo) >= 32
    relogio[0] += servico.VALIDADE_S + 1
    assert exportador.andamento(t.codigo) is None and not exportador.trabalhos
    monkeypatch.setattr(servico, "MAX_GUARDADO", 20)                                    # cabe um PDF de 14 bytes por vez
    velho = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    relogio[0] += 1
    novo = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    assert exportador.andamento(velho.codigo) is None and exportador.andamento(novo.codigo) is novo


async def test_registro_e_log_sem_nada_da_conversa(pdf_rapido, caplog):
    caplog.set_level(logging.DEBUG)
    banco, rede = BancoFalso(), _rede()
    exportador = _exportador(rede, banco)
    await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {"nome": "Maria Secreta"}))
    registro, = banco.registros
    assert (registro["funcao"], registro["id_escritorio"], registro["referencia"], registro["status"]) == ("conversa.exportada", "esc-1", "sessao-1", "ok")
    assert registro["payload"] == {"escopo": "completa", "fotos": True, "marcar_ia": True, "por": "Paula Souza"}

    def quebrar(*_a, **_k):
        raise RuntimeError("mensagem 2 da Maria")
    pdf_rapido.clear()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(pdf, "gerar", quebrar)
        t = await _esperar(exportador, await exportador.iniciar(acesso.ler_ids(_ids()), {}))
    assert t.fase == "erro" and banco.registros[1]["status"] == "erro"
    nosso = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("agentesia"))
    for conteudo in ("mensagem 1", "mensagem 2", "Maria", "98765"):
        assert conteudo not in nosso + json.dumps(banco.registros, ensure_ascii=False), conteudo


@pytest.mark.parametrize("contato, nome", [
    ({"name": "Maria 𝓢𝓲𝓵𝓿𝓪"}, "Maria Silva"), ({"name": ".", "nameWhatsapp": "Mari"}, "Mari"), ({"name": "5531987650001"}, "+55 (31) 98765-0001"),
    ({"name": "🌻", "phonenumber": "5531987650001"}, "+55 (31) 98765-0001"), ({"instagram": "maria.s"}, "@maria.s"), ({}, "Contato")])
def test_nome_do_contato(contato, nome):
    assert servico.nome_do_contato(acesso.Aberto({}, {}, None, acesso.Ids(), contato=contato)) == nome


# =========================================================================================================== HTTP
def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://exportar.teste")


async def test_app_inteiro_pela_rede(pdf_rapido):
    app = criar_app(_exportador(_rede()))
    async with _cliente(app) as c:
        tela = await c.get("/", params=_ids())
        assert tela.status_code == 200 and "Exportar conversa" in tela.text and "Helena" not in tela.text
        politica = tela.headers["content-security-policy"]
        assert "default-src 'none'" in politica and "'sha256-" in politica and "unsafe-inline" not in politica.split("script-src")[1]
        assert (tela.headers["cache-control"], tela.headers["referrer-policy"]) == ("no-store", "no-referrer")
        assert (await c.get("/saude")).json()["acesso"] == "assinatura por conta"
        assert (await c.get("/fonte/inter-400.woff2")).status_code == 200 and (await c.get("/fonte/LICENCAS.txt")).status_code == 404
        estado = await c.post("/estado", json=_ids())
        assert estado.json()["situacao"] == "ok" and estado.json()["mensagens"] == 3 and estado.json()["sem_ia"] is True
        inicio = await c.post("/gerar", json={**_ids(), "escopo": "completa", "nome": "João Sá"})
        assert inicio.status_code == 202
        for _ in range(200):
            passo = (await c.get(f"/andamento/{inicio.json()['codigo']}")).json()
            if passo["fase"] in ("pronto", "erro"):
                break
            await asyncio.sleep(0.02)
        assert passo["fase"] == "pronto" and passo["mensagens"] == 3
        baixado = await c.get(f"/baixar/{passo['codigo']}")
        assert baixado.content.startswith(b"%PDF-") and baixado.headers["content-type"] == "application/pdf"
        assert baixado.headers["content-disposition"].startswith('attachment; filename="Conversa - Joao Sa - ')
        assert "filename*=UTF-8''Conversa%20-%20Jo%C3%A3o%20S%C3%A1" in baixado.headers["content-disposition"]
        assert baixado.headers["cache-control"] == "no-store"
        assert (await c.get(f"/baixar/{passo['codigo']}", params={"ver": 1})).headers["content-disposition"].startswith("inline")
        assert (await c.get("/baixar/inventado")).status_code == 404 and (await c.get("/andamento/inventado")).status_code == 404


async def test_app_recusa_com_a_situacao_e_nao_aceita_corpo_enorme():
    app = criar_app(_exportador(_rede(), BancoFalso(liberado=False, plano="Prata")))
    async with _cliente(app) as c:
        r = await c.post("/gerar", json=_ids())
        assert r.status_code == 403 and r.json()["situacao"] == "sem_plano" and r.json()["planos"]["atual"]["nome"] == "Prata"
        assert (await c.post("/estado", json={**_ids(), "assinatura": "x"})).status_code == 401
        assert (await c.post("/estado", content=b"nao e json")).json()["situacao"] == "sem_ids"
        assert (await c.post("/estado", json={**_ids(), "nome": "x" * 50_000})).json()["situacao"] == "sem_ids"
        assert (await c.get("/docs")).status_code == 404 and (await c.get("/openapi.json")).status_code == 404


def test_a_tela_nao_busca_nada_de_fora():
    html = (pdf.AQUI / "tela.html").read_text(encoding="utf-8")
    assert not re.findall(r"https?://", html) and "innerHTML" not in html and "Helena" not in html


# ================================================================================================= banco de verdade
@pytest.fixture
async def banco_real():
    import asyncpg

    from app.exportar_conversa.banco import LeitorExportar, fechar_pool

    pool = await asyncpg.create_pool(URL, min_size=1, max_size=2, statement_cache_size=0)
    criados = []

    async def escritorio(nome, plano, *, situacao="ativo", token=None):
        conta = str(uuid.uuid4())
        segredo = await pool.fetchval("select vault.create_secret($1, 'helena')", token) if token else None
        esc = await pool.fetchval(
            """insert into agentesia_escritorios (nome, id_conta_helena, id_segredo_helena, situacao)
               values ($1, $2::uuid, $3, $4) returning id::text""", nome, conta, segredo, situacao)
        criados.append(esc)
        if plano:
            await pool.execute(
                """insert into agentesia_carteiras (id_escritorio, id_plano)
                   values ($1::uuid, (select id from agentesia_planos where codigo = $2))
                   on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", esc, plano)
        return conta, esc

    async def fala_da_ia(esc, id_externo, *, autor="ia", tipo="texto", extraido=None):
        canal = await pool.fetchval("insert into agentesia_canais (id_escritorio, id_canal_helena, numero_normalizado) values ($1::uuid, $2, $3) returning id",
                                    esc, uuid.uuid4().hex, "55" + str(uuid.uuid4().int)[:11])
        agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome) values ($1::uuid, $2, 'Júlia') returning id", esc, canal)
        contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, id_contato_helena) values ($1::uuid, $2) returning id", esc, uuid.uuid4().hex)
        lead = await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente) values ($1::uuid, $2, $3, $4) returning id",
                                   esc, contato, canal, agente)
        await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, id_externo, autor, tipo, texto, texto_extraido, enviada_em)
                              values ($1::uuid, $2, $3, $4, $5, 'oi', $6, now())""", esc, lead, id_externo, autor, tipo, extraido)

    leitor = LeitorExportar(pool)
    leitor.criar, leitor.fala_da_ia = escritorio, fala_da_ia
    try:
        yield leitor
    finally:
        for esc in criados:
            await pool.execute("delete from agentesia_escritorios where id = $1::uuid", esc)
        await fechar_pool(pool)


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_banco_regua_do_plano(banco_real):
    planos = [dict(p) for p in await banco_real.pool.fetch("select codigo, nome, ordem from agentesia_planos order by ordem")]
    ouro = next(p["ordem"] for p in planos if p["codigo"] == "master")
    assert {p["codigo"]: p["ordem"] >= ouro for p in planos}.get("pro") is False and any(p["ordem"] > ouro for p in planos)
    contas = {}
    for p in planos:
        conta, _ = await banco_real.criar(f"Escritório {p['nome']}", p["codigo"])
        contas[conta] = p["ordem"] >= ouro
        assert (await banco_real.escritorio(conta))["liberado"] is (p["ordem"] >= ouro), p["codigo"]
    sem_plano, _ = await banco_real.criar("Sem plano", None)
    suspenso, _ = await banco_real.criar("Suspenso", "master", situacao="suspenso")
    assert (await banco_real.escritorio(sem_plano))["liberado"] is False
    assert (await banco_real.escritorio(suspenso))["ativo"] is False
    assert await banco_real.escritorio(str(uuid.uuid4())) is None
    liberadas = {c["id_conta"] for c in await banco_real.contas_liberadas()}
    assert {c for c, pode in contas.items() if pode} <= liberadas and not {c for c, pode in contas.items() if not pode} & liberadas
    assert not {sem_plano, suspenso} & liberadas
    cartao = await banco_real.planos_que_liberam({"plano": "Prata", "selo_do_plano": "🥈"})
    assert cartao["atual"]["nome"] == "Prata" and cartao["liberam"] and "Prata" not in {p["nome"] for p in cartao["liberam"]}


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_banco_nome_e_logo_do_escritorio(banco_real):
    conta, esc = await banco_real.criar("Nome do cadastro", "master")
    linha = await banco_real.escritorio(conta)
    assert (linha["nome"], linha["logo"], linha["plano"]) == ("Nome do cadastro", None, linha["plano"])
    await banco_real.pool.execute(
        """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || $2::jsonb where id = $1::uuid""", esc,
        json.dumps({"dados_escritorio": {"nome": "Almeida & Rocha", "logo": "https://x.com/logo.png"}}))
    linha = await banco_real.escritorio(conta)
    assert (linha["nome"], linha["logo"]) == ("Almeida & Rocha", "https://x.com/logo.png")


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_banco_completa_so_com_as_falas_do_proprio_escritorio(banco_real):
    _, a = await banco_real.criar("A", "master", token="token-a")
    _, b = await banco_real.criar("B", "master")
    await banco_real.fala_da_ia(a, "msg-a")
    await banco_real.fala_da_ia(a, "audio-a", autor="lead", tipo="audio", extraido="Eu caí da moto")
    await banco_real.fala_da_ia(a, "foto-a", autor="lead", tipo="imagem", extraido="[instrução para a IA]")
    await banco_real.fala_da_ia(b, "msg-b")
    ids = ["msg-a", "audio-a", "foto-a", "msg-b", "nao-existe"] + [f"x{i}" for i in range(1500)]
    achadas = await banco_real.completar(a, ids)
    assert set(achadas) == {"msg-a", "audio-a", "foto-a"}
    assert achadas["msg-a"]["agente"] == "Júlia" and achadas["audio-a"]["texto_extraido"] == "Eu caí da moto"
    assert achadas["audio-a"]["agente"] is None and achadas["foto-a"]["texto_extraido"] is None
    assert await banco_real.completar(a, []) == {}
    assert await banco_real.token(a) == "token-a" and await banco_real.token(b) is None


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_ponta_a_ponta_com_o_banco(banco_real, caplog):
    """O caminho inteiro: banco de verdade, cliente real da Helena (só a rede é falsa), o montador de verdade e a API.
    Conta Ouro exporta a dela; com o link dela, o atendimento da outra não abre; a Prata é barrada; o registro fica."""
    pytest.importorskip("typst")
    caplog.set_level(logging.DEBUG)
    conta, esc = await banco_real.criar("Almeida & Rocha", "master", token="tk-a")
    vizinha, _ = await banco_real.criar("Vizinho", "master", token="tk-b")
    prata, _ = await banco_real.criar("Prata", "pro", token="tk-c")
    await banco_real.fala_da_ia(esc, "m0002")
    rede = Rede({
        "tk-a": _conta(conta, atendimento_a=[_item(1, "Oi, sou a Maria"), _item(2, "Olá, Maria!", direction="TO_HUB", origin="API"),
                                             _item(3, "Bom dia", direction="TO_HUB", userId="us-paula")]),
        "tk-b": _conta(vizinha, atendimento_b=[_item(1, "conversa do vizinho")]),
        "tk-c": _conta(prata, atendimento_c=[_item(1, "conversa da prata")])})
    http = rede.cliente()
    app = criar_app(servico.Exportador(acesso.Porteiro(banco_real, helena_url="https://api.helena.teste", http=http), http=http,
                                       conferir_endereco=exemplo.sempre_publico))
    async with _cliente(app) as c:
        assert (await c.post("/estado", json=_ids("atendimento-a", conta))).json()["contato"] == "Maria da Silva"
        for ids, status in ((_ids("atendimento-b", conta), 404), ({**_ids("atendimento-b", vizinha), "assinatura": acesso.assinar(conta)}, 401),
                            (_ids("atendimento-c", prata), 403)):
            assert (await c.post("/estado", json=ids)).status_code == status and (await c.post("/gerar", json=ids)).status_code == status
        codigo = (await c.post("/gerar", json={**_ids("atendimento-a", conta), "escopo": "completa"})).json()["codigo"]
        for _ in range(600):
            passo = (await c.get(f"/andamento/{codigo}")).json()
            if passo["fase"] in ("pronto", "erro"):
                break
            await asyncio.sleep(0.05)
        assert passo["fase"] == "pronto" and (passo["mensagens"], passo["da_ia"]) == (3, 1), passo
        _, paginas = _ler_pdf((await c.get(f"/baixar/{codigo}")).content)
    tudo = "\n".join(paginas)
    assert all(x in tudo for x in ("Oi, sou a Maria", "Júlia", "Paula Souza", "Almeida & Rocha")) and "vizinho" not in tudo
    registro = dict(await banco_real.pool.fetchrow(
        "select rotulo, status, referencia, payload, resultado from agentesia_log_plataforma where id_escritorio = $1::uuid", esc))
    assert (registro["rotulo"], registro["status"], registro["referencia"]) == ("Conversa exportada em PDF", "ok", "atendimento-a")
    assert json.loads(registro["payload"])["por"] == "Paula Souza" and json.loads(registro["resultado"])["mensagens"] == 3
    nosso = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("agentesia"))
    assert "Maria" not in nosso + str(registro) and "tk-a" not in nosso


# ------------------------------------------------------------------------------- links para ouvir e abrir (dono, 28/12)
def _links_do_pdf(leitor):
    return [str(a.get_object()["/A"].get("/URI")) for p in leitor.pages for a in p.get("/Annots", []) if "/A" in a.get_object()]


async def test_pdf_leva_o_link_para_ouvir_e_abrir_cada_arquivo():
    pytest.importorskip("typst")
    falas = _falas(exemplo.com_ia())
    async with exemplo.http_de_mentira() as http:
        fotos, _ = await imagens.preparar(falas, http, conferir=exemplo.sempre_publico)
    leitor, paginas = _ler_pdf(await asyncio.to_thread(pdf.gerar, falas, _capa(), fotos, BRT))
    tudo, links_no_pdf = " ".join(" ".join(paginas).split()), set(_links_do_pdf(leitor))
    for escrito in ("Ouvir o áudio", "Abrir o documento", "Assistir ao vídeo", "Os links para ouvir e abrir os arquivos funcionam até"):
        assert escrito in tudo, escrito
    esperados = {a.link for f in falas for a in f.arquivos if a.tipo != "figurinha"}
    assert len(esperados) >= 5 and esperados <= links_no_pdf               # áudio, vídeo, documento e foto
    assert not any(a.url in links_no_pdf for f in falas for a in f.arquivos if a.tipo == "figurinha")


@pytest.mark.parametrize("url", ["", "http://cdn.exemplo.com/a.mp3", "javascript:alert(1)", "https://localhost/a.mp3", "https://[::1",
                                 "https://a@b.com/a.mp3", "https://cdn.exemplo.com/a.mp3?Expires=1600000000", "https://a.com/" + "x" * 2100])
def test_link_vencido_ou_estranho_nao_vai_para_o_pdf(url):
    arquivo = conversa.Arquivo("audio", url=url)
    assert arquivo.link == ""
    fala = conversa.Fala(id="x", em=datetime(2026, 12, 8, 12, tzinfo=timezone.utc), papel="contato", quem="João", tipo="audio", arquivos=[arquivo])
    dados = pdf.montar_dados([fala], _capa(), BRT)
    assert dados["itens"][1]["ms"][0]["cartoes"][0]["l"] == "" and "funcionam até" not in dados["notas"]


def test_prazo_do_link_e_o_que_a_plataforma_escreveu():
    boa = conversa.Arquivo("audio", url="https://cdn.exemplo.com/a.mp3?Expires=1830000000&Signature=x%2Fy")
    assert conversa.Arquivo("documento", url="https://a.com/laudo é%20.pdf?x=1").link == "https://a.com/laudo%20%C3%A9%20.pdf?x=1"
    assert boa.link == boa.url and boa.vence == datetime.fromtimestamp(1830000000, timezone.utc)
    assert conversa.Arquivo("audio", url="https://cdn.exemplo.com/a.mp3?Expires=99999999999999999999").vence is None


def test_mensagem_apagada_nao_leva_link():
    itens = [_item(1, None, type="AUDIO", status="DELETED", details={"file": {"id": "1", "mimeType": "audio/ogg", "publicUrl": "https://a.com/x.ogg"}})]
    falas = conversa.montar(itens, nome_contato="Maria", equipe=conversa.Equipe({}), do_banco={})
    assert falas[0].tipo == "apagada" and "https://a.com" not in str(pdf.montar_dados(falas, _capa(), BRT))
