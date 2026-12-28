"""As falas viram PDF com o Typst: uma biblioteca só (sem navegador, sem pacote do sistema, sem serviço de fora).

A montagem corre num processo à parte, que nasce e morre com o PDF: nada da conversa fica na memória do servidor
depois, um PDF pesado não trava os outros pedidos, e se algo travar o processo é encerrado no prazo. Tudo vai e volta
pela memória, sem arquivo em disco.

O montador gasta uns 90 MB a cada mil falas, e o servidor é o mesmo da IA. Por isso a conversa muito longa é montada em
partes, uma de cada vez, e as partes viram um PDF só, com as páginas numeradas em sequência.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable

from app.exportar_conversa.conversa import Arquivo, Fala, contar
from app.exportar_conversa.texto import linhas, nome, simples, so_emojis, trechos_simples

AQUI = Path(__file__).parent
FONTES = AQUI.parent / "recursos" / "fontes"
PRAZO_S, PRAZO_TOTAL_S = 180, 9 * 60           # de cada parte e do PDF inteiro
POR_PARTE = 2000                              # falas montadas de cada vez (uns 200 MB)
MAX_NO_GRUPO = 300                            # falas embaixo de um nome só: robô que não para também se divide
NUCLEOS = "2"                                 # o servidor é dividido com o atendimento: o montador não pega todos
DIAS = ("Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo")
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro",
         "dezembro")
FOTO_L, FOTO_A = 205.0, 265.0                 # o maior tamanho da foto na página, em pontos
FOTO_DUPLA = 165.0                            # a largura quando são várias no mesmo balão
JUNTO_S = 30 * 60                             # falas seguidas da mesma pessoa ficam num grupo só
LONGA = 900                                   # acima disto o balão pode atravessar a página


class Parada:
    """Deixa quem pediu o PDF desistir: encerra o processo que estiver montando."""

    def __init__(self) -> None:
        self.parou, self._processo = False, None

    def usar(self, processo: subprocess.Popen[bytes]) -> None:
        self._processo = processo
        if self.parou:
            processo.kill()

    def parar(self) -> None:
        self.parou = True
        if self._processo and self._processo.poll() is None:
            self._processo.kill()


class ErroPdf(RuntimeError):
    """O PDF não ficou pronto. A mensagem nunca traz conteúdo da conversa."""


class PassouDoPrazo(ErroPdf):
    """A conversa é grande demais para o tempo que temos."""


@dataclass
class Capa:
    """O que vai no cabeçalho."""

    escritorio: str
    contato: str
    telefone: str = ""
    canal: str = "Conversa pelo WhatsApp"
    numero: str = ""                          # o número (ou perfil) do escritório
    exportado_em: datetime | None = None
    periodo_pedido: str = ""                  # "01/12/2026 a 10/12/2026", quando a pessoa escolheu
    mostrar_ia: bool = True
    grupo: bool = False
    logo: tuple[str, int, int] | None = None  # (nome da imagem, largura, altura)
    avisos: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------------------------------------- dados
def _dia(em: datetime) -> str:
    return f"{DIAS[em.weekday()]}, {em.day}{'º' if em.day == 1 else ''} de {MESES[em.month - 1]} de {em.year}"


def tamanho_legivel(bytes_: int) -> str:
    if bytes_ <= 0:
        return ""
    if bytes_ < 1024 * 1024:
        return f"{max(1, round(bytes_ / 1024))} KB"
    return f"{bytes_ / 1048576:.1f} MB".replace(".", ",")


def _blocos(prontas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Linhas seguidas do mesmo jeito viram um bloco só; cada item de lista é um bloco. "v": tinha linha em branco antes."""
    saida: list[dict[str, Any]] = []
    for linha in prontas:
        if linha["k"] == "li":
            saida.append({"k": "li", "m": linha["m"], "r": linha["r"], "v": 0})
            continue
        tipo = "q" if linha["k"] == "q" else "p"
        if not saida or saida[-1]["k"] != tipo:
            saida.append({"k": tipo, "ls": [], "v": 0})
        saida[-1]["ls"].append(linha["r"])
    vazia = False                                          # a linha em branco entre blocos vira espaço entre eles
    for bloco in saida:
        bloco["v"], vazia = int(vazia), False
        if bloco["k"] == "p":
            while bloco["ls"] and not bloco["ls"][0]:
                bloco["ls"].pop(0)
                bloco["v"] = 1
            while bloco["ls"] and not bloco["ls"][-1]:
                bloco["ls"].pop()
                vazia = True
            vazia = vazia or (not bloco["ls"] and bloco["v"] == 1)
    return [b for b in saida if b["k"] == "li" or b["ls"]]


def _cabe(largura: int, altura: int, max_l: float, max_a: float) -> tuple[float, float]:
    escala = min(max_l / max(largura, 1), max_a / max(altura, 1), 0.75)      # nunca estica uma imagem pequena
    return round(max(largura * escala, 8), 1), round(max(altura * escala, 8), 1)


def _cartao(icone: str, titulo: Any, detalhe: str = "", *, fundo: bool = False, link: str = "", abrir: str = "") -> dict[str, Any]:
    return {"ic": icone, "t": titulo if isinstance(titulo, list) else trechos_simples(titulo), "s": detalhe, "l": link,
            "lt": abrir, "fundo": fundo}


def _dos_arquivos(fala: Fala, quando: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(fotos, cartões) da fala. Arquivo que não aparece como foto vira cartão: nada some."""
    fotos, cartoes = [], []
    for a in fala.arquivos:
        if a.imagem:
            imagem = {"figurinha": "Figurinha", "video": "Quadro do vídeo", "documento": "Primeira página do documento"}.get(
                a.tipo, "Foto")
            fotos.append({"img": a.imagem, "de": (a.largura, a.altura), "fig": a.tipo == "figurinha", "l": a.link,
                          "alt": f"{imagem} de {fala.quem}, {quando}"})
        if a.tipo in ("documento", "video"):
            cartoes.append(_do_arquivo(a))
        elif a.tipo == "audio":
            detalhe = "transcrição automática" if fala.transcricao else "sem transcrição"
            cartoes.append(_cartao("audio", "Áudio", detalhe, link=a.link, abrir="Ouvir o áudio"))
        elif not a.imagem:
            cartoes.append(_cartao("figurinha", "Figurinha") if a.tipo == "figurinha" else
                           _cartao("imagem", "Foto", "não incluída neste PDF", link=a.link, abrir="Abrir a foto"))
    if not fala.arquivos and fala.tipo in ("audio", "video", "imagem", "documento", "figurinha"):
        nomes = {"audio": "Áudio", "video": "Vídeo", "imagem": "Foto", "documento": "Documento", "figurinha": "Figurinha"}
        detalhe = "" if fala.tipo == "figurinha" else "arquivo não disponível"
        if fala.tipo == "audio":
            detalhe = "transcrição automática" if fala.transcricao else "sem transcrição"
        cartoes.append(_cartao(fala.tipo, nomes[fala.tipo], detalhe))
    if fala.tipo == "video" and fala.transcricao and cartoes:
        cartoes[-1]["s"] = " · ".join(x for x in (cartoes[-1]["s"], "transcrição automática") if x)
    return fotos, cartoes


def _medir(fotos: list[dict[str, Any]]) -> None:
    """O tamanho de cada foto na página: sozinha sai grande; várias, em duas colunas."""
    for f in fotos:
        largura, altura = f.pop("de")
        if f.pop("fig"):
            f["w"], f["h"] = _cabe(largura, altura, 95, 95)
            continue
        comprida = altura > 2.2 * largura                  # print de tela inteira: alto, para continuar legível
        f["w"], f["h"] = _cabe(largura, altura, FOTO_L if len(fotos) == 1 else FOTO_DUPLA, 420 if comprida else FOTO_A)


def _so_fotos(fala: Fala) -> bool:
    """Só foto, sem legenda nem nada em volta: pode entrar no mesmo balão das fotos de antes, como no WhatsApp."""
    return (fala.tipo == "imagem" and bool(fala.arquivos) and all(a.imagem for a in fala.arquivos)
            and not (fala.texto or fala.rodape or fala.reacoes or fala.situacao or fala.cita))


def _do_arquivo(a: Arquivo) -> dict[str, Any]:
    detalhes = [a.extensao.upper() if a.tipo == "documento" else "", tamanho_legivel(a.tamanho)]
    titulo = a.nome if a.tipo == "documento" and a.nome else ("Documento" if a.tipo == "documento" else "Vídeo")
    return _cartao(a.tipo, titulo, " · ".join(x for x in detalhes if x), fundo=a.tipo == "documento",
                   link=a.link, abrir="Abrir o documento" if a.tipo == "documento" else "Assistir ao vídeo")


def _balao(fala: Fala, fuso: tzinfo) -> dict[str, Any]:
    em = fala.em.astimezone(fuso)
    fotos, cartoes = _dos_arquivos(fala, em.strftime("%d/%m/%Y às %H:%M"))
    if fala.tipo == "localizacao":
        local = fala.local or {}
        cartoes.append(_cartao("localizacao", local.get("nome") or "Localização",
                               local.get("endereco") or "", link=local.get("mapa") or "", abrir="Ver no mapa"))
    if fala.tipo == "contato":
        for c in fala.contatos or [{}]:
            cartoes.append(_cartao("contato", c.get("nome") or "Contato",
                                   " · ".join(x for x in (c.get("telefone"), c.get("email")) if x), fundo=bool(c)))
    if fala.tipo == "apagada":
        cartoes.append(_cartao("apagada", "Mensagem apagada"))
    if fala.tipo == "outro" and not fala.texto:
        cartoes.append(_cartao("outro", "Mensagem que não pode ser mostrada aqui"))
    ditas = linhas(fala.transcricao) if fala.tipo in ("audio", "video") else []
    if ditas and fala.final_nao_transcrito:
        ditas.append({"r": [{"t": "(o final não foi transcrito)", "i": 1}], "k": ""})
    escritas = linhas(fala.texto)
    grande = so_emojis(fala.texto) and not fotos and not cartoes
    balao: dict[str, Any] = {
        "h": em.strftime("%H:%M"), "fotos": fotos, "cartoes": cartoes,
        "fala": _blocos(ditas), "p": _blocos(escritas), "pe": _blocos(linhas(fala.rodape)),
        "g": int(grande), "r": trechos_simples("".join(dict.fromkeys(fala.reacoes))),
        "aviso": {"nao_entregue": "Não entregue", "aguardando": "Aguardando envio"}.get(fala.situacao, ""),
        "l": int(len(fala.texto) + len(fala.transcricao) > LONGA or len(escritas) + len(ditas) > 16 or len(cartoes) > 6),
    }
    if fala.cita:
        balao["cita"] = {"q": trechos_simples(fala.cita[0], 60), "t": trechos_simples(fala.cita[1], 140)}
    return balao


def _itens(falas: list[Fala], fuso: tzinfo, mostrar_ia: bool) -> list[dict[str, Any]]:
    """Os dias e os grupos: falas seguidas da mesma pessoa ficam embaixo de um nome só, que se repete quando a página vira."""
    itens: list[dict[str, Any]] = []
    anterior: Fala | None = None
    for fala in falas:
        em = fala.em.astimezone(fuso)
        if anterior is None or anterior.em.astimezone(fuso).date() != em.date():
            itens.append({"k": "dia", "t": _dia(em)})
            anterior = None
        balao = _balao(fala, fuso)
        if anterior is None or (anterior.papel, anterior.quem) != (fala.papel, fala.quem) \
                or (fala.em - anterior.em).total_seconds() > JUNTO_S or len(itens[-1]["ms"]) >= MAX_NO_GRUPO:
            itens.append({"k": "g", "d": 0 if fala.papel == "contato" else 1, "q": trechos_simples(fala.quem, 60),
                          "ia": int(fala.papel == "ia" and mostrar_ia), "ms": [balao]})
        elif _so_fotos(anterior) and _so_fotos(fala) and itens[-1]["ms"][-1]["h"] == balao["h"]:
            itens[-1]["ms"][-1]["fotos"] += balao["fotos"]           # fotos mandadas de uma vez, no mesmo minuto
        else:
            itens[-1]["ms"].append(balao)
        anterior = fala
    for item in itens:
        if "ms" in item:
            item["ms"] = [parte for balao in item["ms"] for parte in _de_duas_em_duas(balao)]
    return itens


def _de_duas_em_duas(balao: dict[str, Any]) -> list[dict[str, Any]]:
    """Muitas fotos juntas: um balão para cada par, para nenhum partir no meio quando a página vira. A hora vai em todos;
    a legenda e o resto, no último; a citação, no primeiro."""
    _medir(balao["fotos"])
    pares = [balao["fotos"][n:n + 2] for n in range(0, len(balao["fotos"]), 2)] or [[]]
    antes: list[dict[str, Any]] = [{"h": balao["h"], "fotos": par, "cartoes": [], "fala": [], "p": [], "pe": [], "g": 0, "r": [],
                                    "aviso": "", "l": 0} for par in pares[:-1]]
    if antes and "cita" in balao:
        antes[0]["cita"] = balao.pop("cita")
    balao["fotos"] = pares[-1]
    return [*antes, balao]


def periodo(falas: list[Fala], fuso: tzinfo) -> str:
    if not falas:
        return ""
    de, ate = (f.em.astimezone(fuso).strftime("%d/%m/%Y") for f in (falas[0], falas[-1]))
    return de if de == ate else f"{de} a {ate}"


def montar_dados(falas: list[Fala], capa: Capa, fuso: tzinfo) -> dict[str, Any]:
    """Tudo que o molde escreve. Só texto, números, o nome das imagens e os links de abrir."""
    total = contar(falas)
    contato, escritorio = nome(capa.contato) or "Contato", nome(capa.escritorio, 120) or "Escritório"
    exportado = (capa.exportado_em or datetime.now(fuso)).astimezone(fuso)
    # (rótulo, valor, largura relativa da coluna)
    ficha = [("Período", capa.periodo_pedido or periodo(falas, fuso) or "sem mensagens", 5),
             ("Mensagens", f"{total['mensagens']:,}".replace(",", "."), 2.6)]
    if capa.numero:
        ficha.append(("Número do escritório" if re.search(r"\d{4}", capa.numero) else "Perfil do escritório",
                      simples(capa.numero, 40), 4.6))
    ficha.append(("Exportado em", exportado.strftime("%d/%m/%Y às %H:%M"), 4.4))
    notas = ["Horários de Brasília."]
    if total.get("tipo_audio", 0) > total["audios_sem_texto"]:
        notas.append("O texto dos áudios é uma transcrição automática e pode ter erros.")
    if prazos := [a.vence for f in falas for a in f.arquivos if a.link and a.vence]:
        notas.append(f"Os links para ouvir e abrir os arquivos funcionam até {min(prazos).astimezone(fuso):%d/%m/%Y}.")
    if capa.mostrar_ia and total.get("ia"):
        notas.append("IA: resposta da assistente virtual do escritório.")
    utc = exportado.astimezone(timezone.utc)               # a data interna do PDF: o Typst grava como UTC
    com = "Conversa do grupo" if capa.grupo else "Conversa com"
    dados: dict[str, Any] = {
        "titulo": f"{com} {contato}", "titulo_r": trechos_simples(f"{com} {contato}"),
        "data": {"year": utc.year, "month": utc.month, "day": utc.day, "hour": utc.hour, "minute": utc.minute,
                 "second": utc.second},
        "escritorio": escritorio, "escritorio_r": trechos_simples(escritorio),
        "rodape": trechos_simples(f"{com} {simples(contato, 45)} · {simples(escritorio, 45)}"),
        "fone": simples(capa.telefone, 60), "canal": simples(capa.canal, 60), "ficha": ficha, "notas": " ".join(notas),
        "avisos": capa.avisos,
        "capa": 1, "primeira": 1, "paginas": 0, "continua": 0,          # numa conversa em partes: só a 1ª tem capa, e o total vem de fora
        "itens": _itens(falas, fuso, capa.mostrar_ia)}
    if capa.logo:
        l, a = _cabe(*capa.logo[1:], 120, 34)
        dados["logo"] = {"img": capa.logo[0], "w": l, "h": a}
    return dados


def paginas(pronto: bytes) -> int:
    """Quantas folhas, para a tela dizer. Não deu para contar: 0, e o PDF segue."""
    try:
        from pypdf import PdfReader
        return len(PdfReader(io.BytesIO(pronto)).pages)
    except Exception:  # noqa: BLE001 - um número na tela nunca derruba o PDF que já está pronto
        return 0


def nome_do_arquivo(contato: str, em: datetime) -> str:
    """"Conversa - Maria da Silva - 27-12-2026.pdf": o nome que a pessoa vê ao receber."""
    limpo = "".join(c for c in nome(contato, 60) if c.isalnum() or c in " -_.'&" or unicodedata.combining(c))
    limpo = " ".join(re.sub(r"\.{2,}", ".", limpo).split()).strip(" .-_")
    return f"Conversa{f' - {limpo}' if limpo else ''} - {em.strftime('%d-%m-%Y')}.pdf"


# ------------------------------------------------------------------------------------------- no processo à parte
def _fontes() -> Any:
    import typst
    return typst.Fonts(include_system_fonts=False, include_embedded_fonts=True, font_paths=[str(FONTES)])


def _molde() -> bytes:
    return (AQUI / "molde.typ").read_bytes()


def montar(arquivos: dict[str, bytes]) -> bytes:
    """O PDF. As marcas para leitor de tela só vão no PDF de uma parte: juntar partes as quebra."""
    import typst
    inteiro = not json.loads(arquivos["dados.json"])["paginas"]
    return typst.compile({"main.typ": _molde(), **arquivos}, font_paths=_fontes(), format="pdf", pdf_tags=inteiro)


def contar_paginas(arquivos: dict[str, bytes]) -> bytes:
    import typst
    contador = b"\n#context [#metadata(here().page()) <paginas>]"
    return str(typst.query({"main.typ": _molde() + contador, **arquivos}, "<paginas>", field="value", one=True,
                           font_paths=_fontes())).encode()


def juntar(arquivos: dict[str, bytes]) -> bytes:
    """As partes num PDF só, com os links e o índice dos dias."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import Fit, NameObject, TextStringObject

    def itens(indice: list[Any]) -> list[Any]:
        return [i for x in indice for i in (itens(x) if isinstance(x, list) else [x])]

    sobre = json.loads(arquivos.pop("sobre.json"))
    junto, titulo, antes = PdfWriter(), None, 0
    for nome_da_parte in sorted(arquivos):
        parte = PdfReader(io.BytesIO(arquivos[nome_da_parte]))
        junto.append(parte, import_outline=False)
        for item in itens(parte.outline):                  # o 1º é o título da conversa; os dias ficam embaixo dele
            marca = junto.add_outline_item(item.title, antes + (parte.get_destination_page_number(item) or 0),
                                           parent=titulo, fit=Fit.xyz(left=item.left, top=item.top))
            titulo = titulo or marca
        antes += len(parte.pages)
    junto.add_metadata({"/Title": sobre["titulo"], "/Author": sobre["escritorio"], "/CreationDate": sobre["data"]})
    junto.root_object[NameObject("/Lang")] = TextStringObject("pt-BR")
    saida = io.BytesIO()
    junto.write(saida)
    return saida.getvalue()


PASSOS: dict[str, Callable[[dict[str, bytes]], bytes]] = {"montar": montar, "contar": contar_paginas, "juntar": juntar}


def _processo(passo: str) -> None:
    with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:
        arquivos = {n: z.read(n) for n in z.namelist()}
    sys.stdout.buffer.write(PASSOS[passo](arquivos))
    sys.stdout.buffer.flush()


# ----------------------------------------------------------------------------------------------- no servidor
def _em_svg(nome: str, imagem: bytes, largura: int, altura: int) -> bytes:
    """A foto dentro de um SVG: pela memória o Typst só recebe texto. No PDF entra o JPEG original, sem perder nada."""
    tipo = "image/png" if nome.endswith(".png") else "image/jpeg"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{largura}" '
            f'height="{altura}" viewBox="0 0 {largura} {altura}"><image width="{largura}" height="{altura}" '
            f'xlink:href="data:{tipo};base64,{base64.b64encode(imagem).decode()}"/></svg>').encode()


def _fotos(falas: list[Fala], capa: Capa, imagens: dict[str, bytes]) -> dict[str, bytes]:
    medidas = {a.imagem: (a.largura, a.altura) for f in falas for a in f.arquivos if a.imagem}
    if capa.logo:
        medidas[capa.logo[0]] = capa.logo[1:]
    return {f"{nome}.svg": _em_svg(nome, imagens[nome], *medida) for nome, medida in medidas.items()}


def _empacotar(arquivos: dict[str, bytes]) -> bytes:
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_STORED) as z:
        for nome, conteudo in arquivos.items():
            z.writestr(nome, conteudo)
    return saida.getvalue()


def _em_json(dados: Any) -> bytes:
    return json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode()


def dividir(itens: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """A conversa em partes de umas POR_PARTE falas. Corta na virada do dia; num dia sem fim, entre uma pessoa e outra, e
    a parte nova começa repetindo o dia."""
    partes: list[list[dict[str, Any]]] = [[]]
    quantas, dia = 0, ""
    for item in itens:
        if item["k"] == "dia":
            dia = item["t"]
        if quantas >= (POR_PARTE if item["k"] == "dia" else POR_PARTE * 1.5):
            partes.append([] if item["k"] == "dia" else [{"k": "dia", "t": f"{dia} (continuação)"}])
            quantas = 0
        partes[-1].append(item)
        quantas += len(item.get("ms", ()))
    return partes


def _rodar(passo: str, arquivos: dict[str, bytes], ate: float, parada: Parada) -> bytes:
    """Um passo num processo à parte, até o prazo."""
    ambiente = {k: v for k, v in os.environ.items() if not k.upper().startswith(("AGENTESIA_", "OPENAI_", "SUPABASE_"))}
    ambiente["PYTHONPATH"] = str(AQUI.parents[1])
    ambiente.setdefault("RAYON_NUM_THREADS", NUCLEOS)
    if parada.parou:
        raise ErroPdf("cancelado")
    with subprocess.Popen([sys.executable, "-m", "app.exportar_conversa.pdf", passo], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ambiente, cwd=str(AQUI.parents[1])) as processo:
        parada.usar(processo)
        try:
            pronto, erros = processo.communicate(_empacotar(arquivos), timeout=max(0.1, min(PRAZO_S, ate - time.monotonic())))
        except subprocess.TimeoutExpired:
            processo.kill()
            raise PassouDoPrazo("passou do prazo") from None    # o erro original carrega a conversa: não segue adiante
        except BaseException:
            processo.kill()
            raise
    if parada.parou:
        raise ErroPdf("cancelado")
    if processo.returncode or not pronto or (passo != "contar" and not pronto.startswith(b"%PDF-")):
        # O erro do Typst pode citar um pedaço do texto: só o tipo do erro sai daqui.
        fim = erros.decode("utf-8", "replace").strip().splitlines()
        tipo = re.match(r"[\w.]+", fim[-1]) if fim else None
        raise ErroPdf(f"o montador parou ({passo}: {tipo.group(0) if tipo else 'sem mensagem'}, código {processo.returncode})")
    return pronto


def gerar(falas: list[Fala], capa: Capa, imagens: dict[str, bytes], fuso: tzinfo, *,
          avisar: Callable[[int, int], None] | None = None, parada: Parada | None = None) -> bytes:
    """Monta o PDF em processos à parte. Chamar com asyncio.to_thread: espera terminar. `avisar(parte, partes)`."""
    ate, parada = time.monotonic() + PRAZO_TOTAL_S, parada or Parada()
    dados, fotos = montar_dados(falas, capa, fuso), _fotos(falas, capa, imagens)
    partes = dividir(dados.pop("itens"))
    if len(partes) == 1:
        return _rodar("montar", {"dados.json": _em_json({**dados, "itens": partes[0]}), **fotos}, ate, parada)

    def arquivos(n: int, **pagina: int) -> dict[str, bytes]:
        usadas = {f"{f['img']}.svg" for i in partes[n] for m in i.get("ms", ()) for f in m["fotos"]}
        if not n and capa.logo:
            usadas.add(f"{capa.logo[0]}.svg")
        parte = {**dados, "capa": int(n == 0), "continua": int(n < len(partes) - 1), "paginas": 1, **pagina, "itens": partes[n]}
        return {"dados.json": _em_json(parte), **{nome: fotos[nome] for nome in usadas}}

    folhas, prontas = [], {}
    for n in range(len(partes)):                            # primeiro conta, para cada folha dizer "Página X de Y"
        folhas.append(int(_rodar("contar", arquivos(n), ate, parada)))
        if avisar:
            avisar(n + 1, 2 * len(partes))
    for n in range(len(partes)):
        prontas[f"{n:04d}.pdf"] = _rodar("montar", arquivos(n, primeira=1 + sum(folhas[:n]), paginas=sum(folhas)), ate, parada)
        if avisar:
            avisar(len(partes) + n + 1, 2 * len(partes))
    exportado = (capa.exportado_em or datetime.now(fuso)).astimezone(fuso)
    fuso_do_pdf = exportado.strftime("%z")
    sobre = {"titulo": dados["titulo"], "escritorio": dados["escritorio"],
             "data": f"D:{exportado:%Y%m%d%H%M%S}{fuso_do_pdf[:3]}'{fuso_do_pdf[3:5]}'"}
    return _rodar("juntar", {"sobre.json": _em_json(sobre), **prontas}, ate, parada)


if __name__ == "__main__":
    _processo(sys.argv[1])
