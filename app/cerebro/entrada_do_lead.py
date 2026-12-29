"""Entrada do lead: o que chega no lote e não é fala dele sobre o caso sai antes do extrator.

Sai: o texto pronto do anúncio da Meta ("#51 Olá! Estou grávida e gostaria de saber mais..."), o código de campanha
("70G11 - "), o link sozinho, o trecho da mensagem do escritório que o lead colou de volta, a resposta automática do
WhatsApp Business dele, a corrente encaminhada, o aviso de "mensagem que não chegou" e a mensagem igual repetida no
mesmo lote. O que sai não vai ao extrator de IA, ao resposta_curta nem aos regex de fatos e detectores do turno. O
modelo da etapa continua vendo a mensagem original, com linhas do sistema dizendo o que houve. Nada é apagado do
histórico.

Por quê (análise de ~3.200 conversas reais de WhatsApp, 01/2026): o texto do anúncio gravava situacao=gestante para
quem já tinha tido o bebê, condicao_saude=autismo e outro_beneficio a partir da frase pronta, e "70G11" virava idade.

Tudo aqui é determinístico (regex e difflib), sem IA, e sobre o texto minúsculo e sem acento (a pontuação fica).
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable

# Marcadores que o canal (app/canal/helena.py) escreve no lugar da mensagem. Ficam aqui (o cérebro não conhece a Helena)
# e o canal os importa: os dois lados usam o mesmo texto.
MARCA_NAO_CHEGOU = ("[O lead enviou algo que não chegou aqui (visualização única, enquete, localização ou formato não "
                    "suportado). Peça com gentileza, uma vez, para mandar de novo por texto ou áudio e refaça a pergunta "
                    "pendente.]")
MARCA_NAO_CHEGOU_DE_NOVO = ("[O lead enviou de novo algo que não chegou aqui. Você já pediu para mandar por texto ou "
                            "áudio: não peça outra vez; só refaça a pergunta pendente, com outras palavras.]")
MARCA_AUTOMATICA = "[Resposta automática do WhatsApp do lead (não foi ele quem escreveu):]"
MARCA_CORRENTE = "[O lead encaminhou uma corrente, propaganda ou link (não é informação do caso):]"

LINHA_ANUNCIO = ("(sistema) A 1ª mensagem é o texto pronto do anúncio (\"{trecho}\"): não é fato e pode não ser verdade. "
                 "Faça a pergunta de abertura do roteiro (ou confirme numa pergunta curta para quem é o benefício), a não "
                 "ser que o lead tenha contado a situação com as próprias palavras.")
LINHA_ANUNCIO_DE_NOVO = ("(sistema) O lead mandou de novo a mensagem do anúncio: cumprimente curto e refaça a pergunta "
                         "pendente com outras palavras, sem vídeo nem nova apresentação.")
LINHA_OUTRO_PRODUTO = ("(sistema) A mensagem parece ser do anúncio de {produto}: não use o roteiro deste produto (não "
                       "pergunte se está grávida, não mande o vídeo inicial); acolha em 1 frase e diga que vai avisar a "
                       "equipe.")
LINHA_TEMA_DE_OUTRO = ("(sistema) O lead veio pelo anúncio de {tema}. Apresente-se e pergunte em 1 frase o que ele "
                       "precisa e se é para ele ou para alguém da família, sem falar deste benefício antes da resposta.")
LINHA_CORRENTE = ("(sistema) O lead só encaminhou uma corrente, propaganda ou link, sem nada do caso: responda curto, em "
                  "1 frase, e refaça a pergunta pendente. Não comente o conteúdo encaminhado.")

# Fatos que o texto pronto do anúncio fingia provar: sem fala do lead no lote, nenhum deles é gravado.
FATOS_DO_ANUNCIO = ("situacao", "evento_mes_ano", "condicao_saude", "beneficiario_relacao", "beneficiario_idade",
                    "acidente_descricao")

# "#51 Olá! ..." (número do criativo): sai sempre.
_PREFIXO_NUMERO = re.compile(r"^\s*#\d+\s*")
# "70G11 - Olá! ..." (código de campanha): exige dígito, para nunca apagar "BPC -" ou "LOAS -"; só sai quando o resto
# é uma frase de anúncio.
_CODIGO = re.compile(r"^\s*(?=[0-9A-Z]*\d)([0-9A-Z]{3,6})\s*-\s*")
_LINK_SOZINHO = re.compile(r"^\s*(?:https?://|www\.)\S+\s*$", re.IGNORECASE)
# O que sobra do anúncio e não é fala do caso: cumprimento, pontuação, emoji.
_SO_CUMPRIMENTO = re.compile(r"[\W_]*(?:(?:ola|oi|opa|bom dia|boa tarde|boa noite|tudo bem|tudo bom)[\W_]*)*")
# Tema da frase geral -> família ("BPC para autistas" e "BPC para TDAH" são a mesma família de um BPC).
_TEMAS = (("salario_maternidade", re.compile(r"maternidade|gravid|gestant")),
          ("auxilio_acidente", re.compile(r"acidente|burn ?out|esgotamento")),
          ("bpc", re.compile(r"\bbpc\b|\bloas\b|autis|\btea\b|tdah|deficien|idos[oa]|transplant|assistencial")),
          ("aposentadoria", re.compile(r"aposenta")),
          ("pensao", re.compile(r"\bpensao\b")),
          ("auxilio_doenca", re.compile(r"auxilio ?doenca|incapacidade")))
# Fala colada da IA: "*Ana:* Você tem advogado?" (assinatura da Helena) ou um trecho longo igual a uma mensagem dela.
_ASSINATURA = re.compile(r"^\s*\*([^*:\n]{1,40}):\*\s*")
CITACAO_MINIMA = 40
CITACAO_SEMELHANCA = 0.8
# A última resposta da IA já pediu para o lead mandar de novo (o aviso de mensagem que não chegou).
_PEDIU_REENVIO = re.compile(r"\b(?:mand\w*|envi\w*|reenvi\w*|escrev\w*)\b.{0,60}\b(?:de novo|novamente|outra vez|por "
                            r"texto|por audio|por escrito)\b|\bnao (?:chegou|consegui (?:ver|abrir|ler|ouvir))\b")


def sem_acento(texto: str | None) -> str:
    """Minúsculo e sem acento, com a pontuação (NFKC antes: letras estilizadas do WhatsApp viram texto comum)."""
    return _com_mapa(str(texto or ""))[0]


def _com_mapa(texto: str) -> tuple[str, list[int]]:
    """Texto minúsculo e sem acento e, para cada letra dele, a posição no texto original (para cortar o original)."""
    letras: list[str] = []
    mapa: list[int] = []
    for i, c in enumerate(texto):
        for d in unicodedata.normalize("NFD", unicodedata.normalize("NFKC", c)):
            if unicodedata.category(d) == "Mn":
                continue
            for x in d.lower():
                letras.append(x)
                mapa.append(i)
    return "".join(letras), mapa


def _so_cumprimento(texto: str) -> bool:
    return bool(_SO_CUMPRIMENTO.fullmatch(sem_acento(texto).strip()))


def _corte(texto: str, mapa: list[int], inicio: int, fim: int) -> tuple[int, int]:
    """Posições no texto original do trecho [inicio, fim) do texto sem acento."""
    if fim <= inicio:
        return 0, 0
    return mapa[inicio], mapa[fim - 1] + 1


def familia_do_tema(tema: str | None) -> str:
    normal = sem_acento(tema)
    return next((familia for familia, padrao in _TEMAS if padrao.search(normal)), "")


def _mesma_familia(a: str, b: str) -> bool:
    return a == b or (a.startswith("bpc") and b.startswith("bpc"))


@dataclass
class Anuncio:
    resto: str               # a mensagem sem o anúncio, o código e o "#N"
    trecho: str = ""         # o trecho do anúncio (texto original)
    codigo: str = ""
    grupo: str = ""          # "proprio", "geral" ou o nome do outro produto
    tema: str = ""           # tema da frase geral


def tirar_anuncio(texto: str, grupos: Iterable[tuple[str, list[re.Pattern[str]]]]) -> Anuncio:
    """Tira de uma mensagem o "#N", o código de campanha (só antes de uma frase de anúncio) e a frase do anúncio."""
    sem_numero = _PREFIXO_NUMERO.sub("", texto, count=1)
    grupos = list(grupos)
    alvo, codigo = sem_numero, ""
    if (achado := _CODIGO.match(sem_numero)) and _casar(sem_numero[achado.end():], grupos):
        alvo, codigo = sem_numero[achado.end():], achado.group(1)
    casou = _casar(alvo, grupos)
    if not casou:
        return Anuncio(resto=sem_numero.strip())
    grupo, inicio, fim, tema = casou
    resto = (alvo[:inicio] + " " + alvo[fim:]).strip()
    if _so_cumprimento(resto):
        resto = ""
    return Anuncio(resto=resto, trecho=alvo[inicio:fim].strip(), codigo=codigo, grupo=grupo, tema=tema)


# Cartão do anúncio que o WhatsApp Business cola na 1ª mensagem: "anúncio | FACEBOOK", o link fb.me e o texto do
# anúncio; a pergunta pronta (ou a fala do lead) vem no último parágrafo. O texto do anúncio ("garante um salário
# mínimo ao idoso...") não é fala do lead: o agente antigo do Fernando respondia a ele e inventava requisito (12/12).
_CARTAO_ANUNCIO = re.compile(r"^\s*an[uú]ncio\s*[|:\-–]\s*(?:facebook|instagram|meta|whatsapp)\b", re.IGNORECASE)


def tirar_cartao_do_anuncio(texto: str) -> tuple[str, str]:
    """(cartão do anúncio, o que sobra). Sem o cabeçalho "anúncio | FACEBOOK", devolve ("", texto)."""
    if not _CARTAO_ANUNCIO.match(texto or ""):
        return "", texto
    paragrafos = [p.strip() for p in re.split(r"\n\s*\n", texto.strip()) if p.strip()]
    if len(paragrafos) > 1:
        return "\n\n".join(paragrafos[:-1]), paragrafos[-1]
    return texto.strip(), ""


def _casar(texto: str, grupos: list[tuple[str, list[re.Pattern[str]]]]) -> tuple[str, int, int, str] | None:
    normal, mapa = _com_mapa(texto)
    recuo = len(normal) - len(normal.lstrip())
    alvo = normal[recuo:].rstrip()
    for grupo, padroes in grupos:
        for padrao in padroes:
            if not (achado := padrao.search(alvo)):
                continue
            inicio, fim = _corte(texto, mapa, recuo + achado.start(), recuo + achado.end())
            tema = ""
            if padrao.groups and achado.group(1):
                a, b = _corte(texto, mapa, recuo + achado.start(1), recuo + achado.end(1))
                tema = texto[a:b].strip(" .!?")
            return grupo, inicio, fim, tema
    return None


def _remetentes(agente: str, historico: list[dict[str, Any]]) -> set[str]:
    """Nomes de quem fala pelo escritório: o da IA e os que assinam falas no histórico ("*Paula:* ...")."""
    nomes = {sem_acento(agente).strip()}
    for m in historico:
        if m.get("autor") != "lead" and (achado := _ASSINATURA.match(str(m.get("texto") or ""))):
            nomes.add(sem_acento(achado.group(1)).strip())
    nomes |= {n.split()[0] for n in list(nomes) if n}
    return {n for n in nomes if n}


def _falas_do_escritorio(historico: list[dict[str, Any]]) -> list[str]:
    falas = []
    for m in historico[-40:]:
        if m.get("autor") in ("você", "atendente"):
            texto = _ASSINATURA.sub("", str(m.get("texto") or ""), count=1)
            normal = re.sub(r"\s+", " ", sem_acento(texto)).strip()
            if len(normal) >= CITACAO_MINIMA and not normal.startswith("[midia enviada"):
                falas.append(normal)
    return falas[-20:]


def tirar_citacao(texto: str, historico: list[dict[str, Any]], agente: str = "") -> str:
    """O que o lead acrescentou à fala do escritório que ele colou de volta. Sem citação, devolve o texto como veio."""
    falas = _falas_do_escritorio(historico)
    if (achado := _ASSINATURA.match(texto)) and sem_acento(achado.group(1)).strip() in _remetentes(agente, historico):
        resto = texto[achado.end():]
        if "\n" in resto.strip():
            return resto.strip().split("\n", 1)[1].strip()          # a 1ª linha é a fala citada
        normal = sem_acento(resto)
        for fala in falas:
            if normal.startswith(fala):
                return _cortar_prefixo(resto, len(fala))
        if "?" in resto:
            return resto.split("?", 1)[1].strip()                  # a citação termina na pergunta
        return ""
    return _sem_trecho_parecido(texto, falas)


def _cortar_prefixo(texto: str, tamanho: int) -> str:
    _normal, mapa = _com_mapa(texto)
    return texto[mapa[tamanho - 1] + 1:].strip() if 0 < tamanho <= len(mapa) else texto.strip()


def _sem_trecho_parecido(texto: str, falas: list[str]) -> str:
    """Tira o trecho de 40+ letras parecido (> 0,8) com uma fala do escritório; o resto fica."""
    normal, mapa = _com_mapa(texto)
    if len(normal) < CITACAO_MINIMA or not falas:
        return texto
    melhor: tuple[int, int] | None = None
    for fala in falas:
        blocos = [b for b in difflib.SequenceMatcher(None, normal, fala, autojunk=False).get_matching_blocks()
                  if b.size >= 4][:30]
        if 2 * sum(b.size for b in blocos) <= CITACAO_SEMELHANCA * (CITACAO_MINIMA + len(fala)):
            continue                                       # nem tudo o que casou chega a 0,8: não há citação desta fala
        for i in range(len(blocos)):
            for j in range(len(blocos) - 1, i - 1, -1):
                inicio, fim = blocos[i].a, blocos[j].a + blocos[j].size
                if fim - inicio < CITACAO_MINIMA or (melhor and fim - inicio <= melhor[1] - melhor[0]):
                    continue
                if difflib.SequenceMatcher(None, normal[inicio:fim], fala, autojunk=False).ratio() > CITACAO_SEMELHANCA:
                    melhor = (inicio, fim)
                    break
    if not melhor:
        return texto
    a, b = _corte(texto, mapa, *melhor)
    return (texto[:a] + " " + texto[b:]).strip(" \n\t-:,;")


@dataclass
class Limpeza:
    novas: list[str]                                       # para o extrator, o resposta_curta e os detectores
    para_o_modelo: list[str]                               # o que o modelo da etapa vê (a mensagem original)
    historico: list[dict[str, Any]]                        # histórico para o extrator (anúncio do lead trocado)
    anuncio: str = ""                                      # 1º trecho de anúncio achado no lote
    codigo: str = ""                                       # código de campanha: vai para evento, nunca para fato
    so_link: bool = False                                  # a 1ª mensagem é só um link
    repetido: bool = False                                 # anúncio de novo, com resposta da IA no histórico
    outro_produto: str = ""                                # o anúncio é de outro produto ativo do escritório
    tema: str = ""                                         # tema da frase geral ("BPC para autistas")
    tema_de_outro: bool = False                            # tema de outra família, sem casar com lista nenhuma
    citacoes: int = 0
    repetidas: int = 0
    ruido: list[str] = field(default_factory=list)         # automatica | corrente | nao_chegou
    linhas: list[str] = field(default_factory=list)        # linhas (sistema) para o modelo da etapa

    @property
    def sobrou(self) -> bool:
        """Sobrou fala do lead depois da limpeza."""
        return any(t.strip() for t in self.novas)

    @property
    def so_ruido(self) -> str:
        """O lote inteiro é resposta automática ou corrente (sem nada do lead): "automatica" ou "corrente"; senão ""."""
        if self.sobrou or not self.ruido or "nao_chegou" in self.ruido or self.anuncio or self.so_link:
            return ""
        return "corrente" if set(self.ruido) == {"corrente"} else "automatica"

    def resumo(self) -> dict[str, Any]:
        return {"anuncio": self.anuncio[:200], "codigo": self.codigo, "so_link": self.so_link, "repetido": self.repetido,
                "outro_produto": self.outro_produto, "tema": self.tema[:80], "tema_de_outro": self.tema_de_outro,
                "citacoes": self.citacoes, "repetidas": self.repetidas, "ruido": list(self.ruido),
                "sobrou": self.sobrou}


def grupos_do_anuncio(config: dict[str, Any] | None, familia: str | None = None,
                      outros: Iterable[dict[str, Any]] = ()) -> list[tuple[str, list[re.Pattern[str]]]]:
    """Padrões na ordem de busca: os deste produto, os dos outros produtos ativos do escritório e a frase geral."""
    from app.cerebro import catalogo

    grupos = [("proprio", catalogo.mensagens_do_anuncio(config, familia, geral=False))]
    for outro in outros or ():
        padroes = []
        for bruto in outro.get("padroes") or ():
            try:
                padroes.append(re.compile(str(bruto), re.IGNORECASE))
            except re.error:
                continue
        if padroes and str(outro.get("nome") or "").strip():
            grupos.append((str(outro["nome"]).strip(), padroes))
    grupos.append(("geral", [re.compile(catalogo.ANUNCIO_GERAL, re.IGNORECASE)]))
    return grupos


def limpar_anuncio(novas: list[str], config: dict[str, Any] | None, historico: list[dict[str, Any]],
                   familia: str | None = None, outros: Iterable[dict[str, Any]] = ()) -> tuple[list[str], dict[str, Any]]:
    """Só a parte do anúncio: as mensagens limpas e o resumo do que saiu (ver limpar)."""
    limpeza = limpar(novas, config=config, historico=historico, familia=familia, outros=outros)
    return limpeza.novas, limpeza.resumo()


def limpar(novas: list[str], *, config: dict[str, Any] | None, historico: list[dict[str, Any]],
           familia: str | None = None, agente: str = "", outros: Iterable[dict[str, Any]] = ()) -> Limpeza:
    """Limpa o lote do lead (ver o topo do arquivo). `outros`: [{"nome", "familia", "padroes"}] dos outros produtos
    ativos do escritório (o pipeline monta na 1ª resposta)."""
    from app.cerebro import catalogo

    familia = familia or catalogo.familia_do_produto(config)
    grupos = grupos_do_anuncio(config, familia, outros)
    primeira = not any(m.get("autor") == "você" for m in historico or [])
    limpeza = Limpeza(novas=[], para_o_modelo=[], historico=_historico_do_extrator(historico or [], grupos))
    vistas: set[str] = set()
    vistos_anuncios: set[str] = set()
    pediu_reenvio = bool(_PEDIU_REENVIO.search(sem_acento(" ".join(_ultima_resposta(historico or [])))))
    for original in novas or []:
        texto = str(original or "")
        chave = re.sub(r"\s+", " ", sem_acento(texto)).strip()
        if chave in vistas:
            limpeza.repetidas += 1                             # a mesma mensagem duas vezes no lote conta uma vez
            continue
        vistas.add(chave)
        if texto.strip().startswith(MARCA_NAO_CHEGOU[:40]):
            limpeza.ruido.append("nao_chegou")
            if "nao_chegou" in limpeza.ruido[:-1]:
                continue                                       # vários avisos seguidos viram um
            limpeza.para_o_modelo.append(MARCA_NAO_CHEGOU_DE_NOVO if pediu_reenvio else texto)
            continue
        limpeza.para_o_modelo.append(texto)
        if texto.strip().startswith(MARCA_AUTOMATICA):
            limpeza.ruido.append("automatica")
            continue
        if texto.strip().startswith(MARCA_CORRENTE):
            limpeza.ruido.append("corrente")
            continue
        if _LINK_SOZINHO.match(texto):
            limpeza.so_link = limpeza.so_link or primeira
            if primeira and not limpeza.anuncio:
                limpeza.anuncio = texto.strip()
            continue
        cartao, texto = tirar_cartao_do_anuncio(texto)
        if cartao:
            trecho = next((linha.strip() for linha in cartao.splitlines()[1:]
                           if linha.strip() and not _LINK_SOZINHO.match(linha)), cartao.splitlines()[0].strip())
            if sem_acento(trecho) not in vistos_anuncios:
                vistos_anuncios.add(sem_acento(trecho))
                limpeza.anuncio = limpeza.anuncio or trecho
            if not texto.strip():
                continue
        sem_citacao = tirar_citacao(texto, historico or [], agente)
        if sem_citacao != texto.strip():
            limpeza.citacoes += 1
        anuncio = tirar_anuncio(sem_citacao, grupos)
        if anuncio.trecho:
            normal = sem_acento(anuncio.trecho)
            if normal not in vistos_anuncios:
                vistos_anuncios.add(normal)
                limpeza.anuncio = limpeza.anuncio or anuncio.trecho
                limpeza.codigo = limpeza.codigo or anuncio.codigo
                if anuncio.grupo not in ("proprio", "geral") and primeira:
                    limpeza.outro_produto = limpeza.outro_produto or anuncio.grupo
                if anuncio.grupo == "geral" and anuncio.tema:
                    limpeza.tema = limpeza.tema or anuncio.tema
                    tema = familia_do_tema(anuncio.tema)
                    if primeira and tema and not _mesma_familia(tema, familia):
                        limpeza.tema_de_outro = True
        if anuncio.resto:
            limpeza.novas.append(anuncio.resto)
    limpeza.repetido = bool(limpeza.anuncio) and not primeira and not limpeza.so_link
    limpeza.linhas = _linhas(limpeza, primeira)
    return limpeza


def _linhas(limpeza: Limpeza, primeira: bool) -> list[str]:
    if limpeza.outro_produto:
        return [LINHA_OUTRO_PRODUTO.format(produto=limpeza.outro_produto)]
    if limpeza.tema_de_outro:
        return [LINHA_TEMA_DE_OUTRO.format(tema=limpeza.tema)]
    if primeira and limpeza.anuncio:
        trecho = limpeza.anuncio if len(limpeza.anuncio) <= 140 else limpeza.anuncio[:137] + "..."
        return [LINHA_ANUNCIO.format(trecho=trecho.replace('"', "'"))]
    if limpeza.repetido and not limpeza.sobrou:
        # Com fala nova do lead junto, a IA responde a ela (refazer a pergunta pendente atropelaria o que ele contou).
        return [LINHA_ANUNCIO_DE_NOVO]
    return []


def _ultima_resposta(historico: list[dict[str, Any]]) -> list[str]:
    bloco: list[str] = []
    for mensagem in reversed(historico):
        if mensagem.get("autor") == "você":
            bloco.insert(0, str(mensagem.get("texto") or ""))
        elif bloco:
            break
    return bloco


def _historico_do_extrator(historico: list[dict[str, Any]], grupos: list[tuple[str, list[re.Pattern[str]]]]
                           ) -> list[dict[str, Any]]:
    """Histórico que vai ao extrator: a mensagem pronta do anúncio do lead sai (o extrator pegava "estou grávida" dela
    nos turnos seguintes). O histórico gravado não muda."""
    limpo: list[dict[str, Any]] = []
    for m in historico:
        if m.get("autor") != "lead":
            limpo.append(m)
            continue
        texto = str(m.get("texto") or "")
        anuncio = tirar_anuncio(texto, grupos)
        if anuncio.trecho:
            limpo.append({**m, "texto": anuncio.resto or "(mensagem pronta do anúncio)"})
        else:
            limpo.append(m)
    return limpo
