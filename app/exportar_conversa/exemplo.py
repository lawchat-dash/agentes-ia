"""Conversas inventadas, no formato exato da Helena: servem a demonstração, os PDFs de exemplo e os testes.

Nenhum nome, telefone ou caso daqui é de verdade. As fotos são desenhadas na hora (Pillow), sem arquivo no repositório.
"""

from __future__ import annotations

import io
import random
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.notificacoes import fuso

CONTA = "00000000-0000-4000-8000-000000000001"
ESCRITORIO = "Almeida & Rocha Advogados"
NUMERO = "553130004444"
CANAL = "canal-demo"
ATENDENTES = [{"id": "ag-paula", "userId": "us-paula", "name": "Paula Souza", "shortName": "Paula"},
              {"id": "ag-rafael", "userId": "us-rafael", "name": "Rafael Lima", "shortName": "Rafael"}]
ARQUIVOS = "https://arquivos.exemplo.com/"
BRASILIA = fuso("America/Sao_Paulo")


class _Conversa:
    """Monta as mensagens com a hora de Brasília e guarda na ordem em que a Helena devolve."""

    def __init__(self, sessao: str, dia: datetime) -> None:
        self.sessao, self.dia, self.itens = sessao, dia, []

    def em(self, dias: int, hora: str) -> datetime:
        h, m = map(int, hora.split(":"))
        return (self.dia + timedelta(days=dias)).replace(hour=h, minute=m)

    def por(self, dias: int, hora: str, lado: str, tipo: str, texto: str | None = None, *, origem: str = "DEFAULT",
            status: str = "READ", usuario: str | None = None, ref: str | None = None, **detalhes: Any) -> str:
        n = len(self.itens) + 1
        quando = self.em(dias, hora).astimezone(timezone.utc) + timedelta(seconds=n % 50)
        ident = f"{self.sessao}-{n:05d}"
        self.itens.append({
            "id": ident, "sessionId": self.sessao, "createdAt": (quando + timedelta(milliseconds=400)).isoformat().replace("+00:00", "Z"),
            "timestamp": quando.isoformat().replace("+00:00", "Z"), "type": tipo, "text": texto,
            "direction": "FROM_HUB" if lado == "lead" else "TO_HUB", "origin": origem, "status": status, "userId": usuario,
            "refId": ref, "details": detalhes or None})
        return ident


def _arquivo(nome: str, mime: str, tamanho: int, quadro: str | None = None) -> dict[str, Any]:
    return {"id": "arq-" + nome, "name": nome, "extension": "." + nome.rsplit(".", 1)[-1], "mimeType": mime, "size": tamanho,
            "publicUrl": ARQUIVOS + nome.replace(" ", "%20") + "?Expires=1830000000", "thumbnail": {"publicUrl": ARQUIVOS + quadro} if quadro else None}


def com_ia() -> dict[str, Any]:
    """Lead atendido pela IA e depois pela equipe, com um pouco de tudo que existe numa conversa."""
    c = _Conversa("demo-com-ia", datetime(2026, 12, 8, tzinfo=BRASILIA))
    ia: dict[str, dict[str, Any]] = {}

    def lead(*a: Any, **k: Any) -> str:
        return c.por(*a[:2], "lead", *a[2:], **k)

    def julia(dias: int, hora: str, texto: str, **k: Any) -> str:
        ident = c.por(dias, hora, "nos", k.pop("tipo", "TEXT"), texto, origem="API", **k)
        ia[ident] = {"autor": "ia", "agente": "Júlia", "texto_extraido": None}
        return ident

    lead(0, "09:12", "TEXT", "Olá! Vi o anúncio e quero saber se tenho direito ao auxílio-acidente.")
    c.por(0, "09:12", "nos", "TRACK", None, origem="API", track={"campaign": "anuncio-interno"})
    julia(0, "09:13", "", tipo="VIDEO", file=_arquivo("apresentacao.mp4", "video/mp4", 8_812_000, "quadro.jpg"))
    julia(0, "09:13", "Oi, Maria! Eu sou a *Júlia*, do escritório Almeida & Rocha 😊\n\nVou te fazer algumas perguntas "
                      "rápidas para entender o seu caso, tudo bem?")
    julia(0, "09:14", "Me conta: o que aconteceu com você?")
    audio = lead(0, "09:17", "AUDIO", None, file=_arquivo("audio1.ogg", "audio/ogg", 91_000), transcription={"text": (
        "Bom dia, doutora. Eu caí da moto indo pro trabalho, foi em março de 2023. Quebrei o tornozelo direito, fiz "
        "cirurgia, coloquei placa e oito parafusos. Até hoje não consigo ficar muito tempo em pé, e no frio dói demais.")})
    julia(0, "09:18", "Sinto muito por isso, Maria. Quebrar o tornozelo e passar por cirurgia não é fácil. 😔\n\n"
                      "Na época você estava trabalhando de carteira assinada?", ref=audio)
    lead(0, "09:20", "TEXT", "Sim")
    lead(0, "09:20", "TEXT", "trabalhava de auxiliar de cozinha num restaurante, entrei em 2021 e saí só em 2024")
    julia(0, "09:21", "Entendi! E hoje, o que ficou mais difícil depois do acidente?\n\n- ficar muito tempo em pé\n"
                      "- subir escada ou carregar peso\n- mexer o pé como antes")
    lead(0, "09:24", "TEXT", "As três 😅 principalmente ficar em pé o dia todo", reactionToContact="LOVE")
    lead(0, "09:26", "IMAGE", "Esse é o laudo do médico", file=_arquivo("laudo.jpg", "image/jpeg", 2_140_000))
    lead(0, "09:26", "IMAGE", None, file=_arquivo("raio-x.jpg", "image/jpeg", 1_730_000))
    lead(0, "09:28", "DOCUMENT", None, file=_arquivo("CAT - Maria Aparecida.pdf", "application/pdf", 418_000))
    julia(0, "09:29", "Recebi o laudo, o raio-x e a CAT, obrigada! 🙏\n\nPelo que você contou, o seu caso tem o que é preciso "
                      "para pedir o benefício. Vou chamar a advogada para te explicar os próximos passos.")
    c.por(0, "09:30", "nos", "NOTE", "NOTA INTERNA: lead qualificado, passar para a Paula.", origem="API")
    lead(0, "09:31", "STICKER", None, file=_arquivo("figurinha.webp", "image/webp", 24_000))

    c.por(0, "19:42", "nos", "TEXT", "Nosso atendimento é de segunda a sexta, das 8h às 18h. Assim que abrirmos, a equipe te "
                                     "responde por aqui.", origem="OFFICE_HOURS", footerText="Mensagem automática do escritório")
    c.por(1, "08:03", "nos", "TRANSITION", "Transferido para Jurídico", origem="DEFAULT")
    c.por(1, "08:05", "nos", "TEXT", "*Paula Souza:*\nOi, Maria! Aqui é a Paula, advogada do escritório. Li a sua conversa com "
                                     "a Júlia e o seu laudo.", usuario="us-paula")
    c.por(1, "08:06", "nos", "AUDIO", None, usuario="us-paula", file=_arquivo("audio2.ogg", "audio/ogg", 143_000), transcription={
        "text": "Maria, o auxílio-acidente é um valor mensal que o INSS paga para quem ficou com alguma limitação depois de "
                "um acidente. Você continua podendo trabalhar normalmente, ele não atrapalha em nada."})
    lead(1, "08:15", "AUDIO", None, file=_arquivo("audio3.ogg", "audio/ogg", 12_000))
    lead(1, "08:16", "TEXT", "e quanto vocês cobram?")
    honorarios = c.por(1, "08:20", "nos", "TEXT", (
        "*Como funcionam os honorários*\n\n1. Você não paga nada para começar.\n2. O escritório só recebe se você ganhar.\n"
        "3. São 30% dos valores atrasados, _descontados no fim do processo_.\n\nSe quiser conferir a lei, está aqui: "
        "https://www.planalto.gov.br/ccivil_03/leis/l8213cons.htm"), usuario="us-paula", reactionFromContact="👍")
    c.por(1, "08:21", "nos", "TEXT", "Segue o contrato para você ler com calma.", usuario="us-paula", status="DELETED")
    c.por(1, "08:22", "nos", "DOCUMENT", "Segue o contrato para você ler com calma. Qualquer dúvida, me chama!", usuario="us-paula",
          file=_arquivo("Contrato de honorários.pdf", "application/pdf", 1_310_000))
    lead(1, "08:40", "TEXT", "Li tudo. O que é esse final, *\"valores atrasados\"*?", ref=honorarios)
    c.por(1, "08:43", "nos", "TEXT", "São as parcelas desde a data em que o benefício deveria ter começado até o dia em que o "
                                     "juiz decidir. Quanto mais cedo a gente entrar com o pedido, melhor.", usuario="us-paula")
    c.por(1, "08:44", "nos", "LOCATION", None, usuario="us-paula", location={
        "latitude": -19.932, "longitude": -43.938, "name": "Almeida & Rocha Advogados",
        "address": "Av. Exemplo, 1500, sala 802 - Savassi, Belo Horizonte - MG"})
    c.por(1, "08:44", "nos", "CONTACT", None, usuario="us-paula",
          contact={"name": "Dra. Paula Souza", "phoneNumberFormatted": "+55 (31) 3000-4444"})
    lead(1, "09:02", "TEXT", "Assinei!! 🎉🎉")
    lead(1, "09:02", "TEXT", "❤️")
    c.por(1, "09:10", "nos", "TEXT", "Parabéns pela decisão, Maria! Agora é com a gente. Te aviso a cada passo. 💚",
          usuario="us-paula")
    c.por(1, "09:11", "nos", "TEXT", "Pode me mandar uma foto do seu comprovante de endereço?", usuario="us-paula", status="FAILED")
    return {"itens": c.itens, "banco": ia, "sessao": sessao("demo-com-ia", "Maria Aparecida dos Santos", "5531987650001")}


def sem_ia() -> dict[str, Any]:
    """Cliente antigo atendido só pela equipe, pelo painel e pelo celular: nada disso existe no nosso banco."""
    c = _Conversa("demo-sem-ia", datetime(2026, 11, 3, tzinfo=BRASILIA))

    def lead(*a: Any, **k: Any) -> str:
        return c.por(*a[:2], "lead", *a[2:], **k)

    def rafael(dias: int, hora: str, tipo: str, texto: str | None = None, **k: Any) -> str:
        return c.por(dias, hora, "nos", tipo, texto, usuario=k.pop("usuario", "us-rafael"), **k)

    lead(0, "10:02", "TEXT", "Bom dia. Aqui é o João Batista, do processo da aposentadoria")
    lead(0, "10:02", "TEXT", "Queria saber se já tem novidade")
    rafael(0, "10:15", "TEXT", "*Rafael Lima:*\nBom dia, seu João! Tudo bem? Vou olhar agora mesmo.")
    rafael(0, "10:31", "TEXT", "*Rafael Lima:*\nO INSS pediu mais dois documentos:\n\n1. Carteira de trabalho (todas as páginas "
                               "escritas)\n2. Comprovante de endereço no seu nome\n\n*Prazo:* até 20/11/2026")
    lead(0, "10:40", "TEXT", "a carteira eu tenho aqui, vou tirar foto")
    fotos = [lead(0, h, "IMAGE", t, file=_arquivo(f"carteira-{n}.jpg", "image/jpeg", 1_900_000))
             for n, (h, t) in enumerate((("10:52", None), ("10:52", None), ("10:52", None), ("10:53", "essa é a última página")), 1)]
    rafael(0, "11:05", "TEXT", "Perfeito, deu para ler tudo. 👏", ref=fotos[-1], usuario=None, origem="GATEWAY")
    lead(0, "11:08", "TEXT", "o comprovante tá no nome da minha esposa, serve?")
    rafael(0, "11:12", "TEXT", "Serve sim, mas aí precisa de uma declaração dela. Vou te mandar o modelo, é só ela assinar.",
           usuario=None, origem="GATEWAY")
    rafael(0, "11:14", "DOCUMENT", None, file=_arquivo("Modelo de declaração de residência.docx",
           "application/vnd.openxmlformats-officedocument.wordprocessingml.document", 38_400))
    lead(6, "16:20", "DOCUMENT", None, file=_arquivo("declaracao_assinada_e_comprovante_de_endereco_da_esposa_novembro_2026.pdf",
                                                     "application/pdf", 2_204_000))
    lead(6, "16:21", "TEXT", "Pronto doutor, segue")
    rafael(7, "09:02", "TEXT", "*Rafael Lima:*\nRecebido, seu João! Já juntei os dois no processo. O número do protocolo é "
                               "`1234567890` e dá para acompanhar em https://meu.inss.gov.br")
    lead(7, "09:30", "TEXT", "Deus abençoe 🙏🏽")
    c.por(38, "10:00", "nos", "TEXT", "Olá, João! O escritório vai fechar de 21/12 a 02/01. Em caso de urgência, responda esta "
                                      "mensagem.", origem="CAMPAIGN", footerText="Almeida & Rocha Advogados")
    lead(38, "10:12", "TEXT", "Bom descanso a todos")
    return {"itens": c.itens, "banco": {}, "sessao": sessao("demo-sem-ia", "João Batista Ferreira", "5531987650002")}


_FRASES = ("Bom dia!", "Certo, obrigada", "Vou ver com meu marido e te falo", "Tem alguma novidade do processo?",
           "Ainda não, mas assim que sair eu te aviso por aqui mesmo.", "Pode deixar 👍", "Entendi. E demora muito?",
           "Em média de 6 a 8 meses, depende da agência do INSS e da perícia. O importante é não perder a data.",
           "A perícia ficou marcada para o dia 14, às 9h. Leve o laudo, os exames, a receita dos remédios e um documento com "
           "foto. Chegue meia hora antes e fale com calma de tudo que você sente, sem diminuir a dor.",
           "Ok", "Fiz a perícia hoje, o médico foi atencioso, perguntou bastante coisa e olhou todos os exames que eu levei",
           "Que bom! Agora é aguardar o resultado, costuma sair em até 45 dias.", "kkkkk tá bom", "Boa tarde",
           "Deu certo! O benefício foi *concedido* 🎉", "Meu Deus, nem acredito 😭🙏")


def longa(quantas: int = 3000, semente: int = 7) -> dict[str, Any]:
    """Conversa de meses, para provar que sai inteira: cada mensagem leva o número dela."""
    sorteio = random.Random(semente)
    c = _Conversa("demo-longa", datetime(2026, 3, 2, tzinfo=BRASILIA))
    banco: dict[str, dict[str, Any]] = {}
    for n in range(1, quantas + 1):
        dia, vez = divmod(n - 1, 15)                        # 15 por dia, sempre em ordem
        minuto = 8 * 60 + vez * 7
        lado = sorteio.choice(("lead", "ia", "equipe"))
        texto = f"[{n}] {sorteio.choice(_FRASES)}"
        ident = c.por(dia, f"{minuto // 60:02d}:{minuto % 60:02d}", "lead" if lado == "lead" else "nos",
                      "TEXT", texto, origem="API" if lado == "ia" else "DEFAULT", usuario="us-paula" if lado == "equipe" else None)
        if lado == "ia":
            banco[ident] = {"autor": "ia", "agente": "Júlia", "texto_extraido": None}
    return {"itens": c.itens, "banco": banco, "sessao": sessao("demo-longa", "Antônia Pereira", "5531987650003")}


def em_grupo() -> dict[str, Any]:
    """Um grupo de WhatsApp: de cada um a Helena só manda um código, às vezes o telefone, nunca o nome."""
    c = _Conversa("demo-grupo", datetime(2026, 12, 14, tzinfo=BRASILIA))
    for hora, quem, texto in (("09:00", "nos", "Bom dia! Criei este grupo para a família acompanhar o processo da dona Tereza."),
                              ("09:04", "5531987650011@s.whatsapp.net", "Bom dia, doutora. Eu sou a filha, a Sandra"),
                              ("09:05", "88812345678901@lid", "Oi gente, aqui é o neto"),
                              ("09:12", "5531987650011@s.whatsapp.net", "O laudo novo sai na quinta"),
                              ("09:20", "nos", "Ótimo! Assim que sair, mandem uma foto por aqui."),
                              ("09:31", "77712345678901@lid", "Pode deixar 👍"), ("09:32", "88812345678901@lid", "Combinado")):
        lado = "nos" if quem == "nos" else "lead"
        c.por(0, hora, lado, "TEXT", texto, usuario="us-paula" if lado == "nos" else None)
        c.itens[-1]["senderId"] = None if lado == "nos" else quem
    aberta = sessao("demo-grupo", "Família da dona Tereza", "")
    return {"itens": c.itens, "banco": {}, "sessao": {**aberta, "type": "GROUP"}}


def sessao(ident: str, nome: str, telefone: str, *, conta: str = CONTA, canal: str = CANAL) -> dict[str, Any]:
    return {"id": ident, "companyId": conta, "contactId": "contato-" + ident, "channelId": canal, "status": "IN_PROGRESS",
            "type": "INDIVIDUAL", "channelType": "WHATSAPP", "createdAt": "2026-12-08T12:12:00Z",
            "contactDetails": {"id": "contato-" + ident, "name": nome, "phonenumber": telefone},
            "channelDetails": {"id": canal, "number": NUMERO, "displayName": "Atendimento"}}


# ---------------------------------------------------------------------------------------------------------- fotos
def _desenhar(nome: str) -> tuple[bytes, str]:
    """Uma foto inventada com cara de foto: papel com linhas, raio-x, quadro de vídeo, figurinha, logo."""
    from PIL import Image, ImageDraw, ImageFilter

    saida = io.BytesIO()
    if nome.startswith("figurinha"):
        img = Image.new("RGBA", (320, 320), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((30, 30, 290, 290), fill=(255, 205, 60, 255), outline=(210, 150, 20, 255), width=8)
        d.ellipse((100, 110, 130, 150), fill=(60, 40, 10, 255))
        d.ellipse((190, 110, 220, 150), fill=(60, 40, 10, 255))
        d.arc((90, 120, 230, 235), 20, 160, fill=(60, 40, 10, 255), width=12)
        img.save(saida, "WEBP")
        return saida.getvalue(), "image/webp"
    if nome.startswith("logo"):
        img = Image.new("RGBA", (420, 420), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((20, 20, 400, 400), 70, fill=(28, 52, 84, 255))
        for x in (120, 190, 260):
            d.rectangle((x, 160, x + 40, 300), fill=(232, 200, 120, 255))
        d.polygon([(90, 150), (210, 80), (330, 150)], fill=(232, 200, 120, 255))
        d.rectangle((90, 310, 330, 335), fill=(232, 200, 120, 255))
        img.save(saida, "PNG")
        return saida.getvalue(), "image/png"
    if nome.startswith("raio-x"):
        img = Image.new("RGB", (1200, 1500), (10, 14, 20))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((430, 60, 610, 980), 70, fill=(188, 198, 206))
        d.rounded_rectangle((660, 80, 750, 960), 40, fill=(150, 162, 172))
        d.ellipse((400, 900, 800, 1160), fill=(176, 188, 198))
        d.rounded_rectangle((330, 1110, 980, 1300), 90, fill=(160, 172, 182))
        img = img.filter(ImageFilter.GaussianBlur(14))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((590, 560, 640, 990), 16, fill=(240, 244, 248))
        for y in range(600, 980, 55):
            d.rectangle((520, y, 660, y + 12), fill=(250, 252, 255))
    elif nome.startswith("quadro"):
        img = Image.new("RGB", (1280, 720), (24, 48, 74))
        d = ImageDraw.Draw(img)
        for y in range(720):
            d.line((0, y, 1280, y), fill=(24 + y // 18, 48 + y // 14, 74 + y // 10))
        d.ellipse((500, 130, 780, 420), fill=(226, 184, 152))
        d.pieslice((360, 400, 920, 1020), 180, 360, fill=(30, 34, 44))
        img = img.filter(ImageFilter.GaussianBlur(3))
        d = ImageDraw.Draw(img)
        d.ellipse((570, 290, 710, 430), fill=(0, 0, 0))
        d.polygon([(620, 325), (620, 395), (680, 360)], fill=(255, 255, 255))
    else:                                                   # papel fotografado em cima da mesa
        sorteio = random.Random(nome)
        img = Image.new("RGB", (1200, 1600), (126, 92, 62))
        d = ImageDraw.Draw(img)
        for y in range(0, 1600, 9):
            tom = sorteio.randint(-9, 9)
            d.line((0, y, 1200, y + 14), fill=(126 + tom, 92 + tom, 62 + tom), width=9)
        d.polygon([(110, 90), (1100, 130), (1070, 1510), (90, 1470)], fill=(244, 243, 236))
        d.rectangle((230, 190, 700, 226), fill=(52, 66, 88))
        y = 320
        while y < 1330:
            fim = sorteio.randint(620, 980)
            d.rectangle((210, y, fim, y + 13), fill=(120, 124, 130))
            y += sorteio.choice((38, 38, 38, 78))
        d.line((620, 1400, 960, 1390), fill=(40, 60, 140), width=6)
        d.arc((640, 1330, 800, 1430), 180, 360, fill=(40, 60, 140), width=7)
        img = img.filter(ImageFilter.GaussianBlur(1.2))
    img.save(saida, "JPEG", quality=88)
    return saida.getvalue(), "image/jpeg"


def http_de_mentira() -> httpx.AsyncClient:
    """Cliente que entrega as fotos inventadas, sem ir à internet."""

    def responder(pedido: httpx.Request) -> httpx.Response:
        nome = pedido.url.path.rsplit("/", 1)[-1]
        if not nome.endswith((".jpg", ".webp", ".png")):
            return httpx.Response(404)
        conteudo, tipo = _desenhar(nome)
        return httpx.Response(200, content=conteudo, headers={"content-type": tipo})

    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


async def sempre_publico(_host: str) -> bool:
    """No lugar da conferência do endereço: na demonstração nada sai deste computador."""
    return True
