"""Verificador antes do envio: a resposta pergunta algo que o lead já respondeu? E deixou sem resposta a pergunta que o
lead acabou de fazer (11/12, varredura da noite: "como é que dá entrada?", "tenho direito ou não?", "quero agendar uma
visita" ficaram sem resposta em 6 leads)?

Dono, 11/12: "ela tem inteligência, consegue interpretar as palavras". Cada jeito novo de responder ("Não não eu
nunca...", áudio com duas respostas, "foi em 2000, o mês não lembro", mensagens cruzadas) virava uma regra nova no motor
e a pergunta repetida voltava. Os sistemas que resolvem isso (Rasa CALM, Parlant, guardrails da OpenAI) não usam regra
por frase: um modelo lê a conversa e confere a resposta antes de ela sair. Aqui é um modelo pequeno, uma pergunta só e
saída mínima. Se falhar, a resposta segue (o motor continua com as travas de sempre).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.modelo import Chamada, ErroModelo, Modelo

ESQUEMA = {
    "type": "object", "additionalProperties": False,
    # A ordem importa (20/12): o modelo escreve o que a pergunta pede e o que o trecho do lead informa ANTES de decidir.
    # Com "repete" na frente ele decidia primeiro e procurava uma prova depois ("Belém do Pará" provava a idade).
    "properties": {"pergunta": {"type": "string"}, "pergunta_pede": {"type": "string"}, "prova": {"type": "string"},
                   "prova_informa": {"type": "string"}, "motivo": {"type": "string"}, "repete": {"type": "boolean"},
                   "duvida_ignorada": {"type": "string"}},
    "required": ["pergunta", "pergunta_pede", "prova", "prova_informa", "motivo", "repete", "duvida_ignorada"],
}

SISTEMA = """Você confere, ANTES do envio, a resposta que a atendente vai mandar a um lead no WhatsApp (escritório de
advocacia previdenciária). Um erro só importa aqui: PERGUNTAR O QUE O LEAD JÁ RESPONDEU.

É ERRO (repete = true) quando a resposta pergunta, ou pede para confirmar, algo que o lead já informou na conversa, em
qualquer forma:
- por texto ou por áudio (a transcrição aparece como texto do lead);
- junto de outra resposta ("meu nome é Alberto e o desconto é do INSS" responde o nome E o desconto);
- com outras palavras, abreviado ou com erro de escrita ("Não não eu nunca" = não; "s" = sim; "amaziada" = mora junto);
- em parte, quando o que falta ele já disse que não sabe ("foi em 2000, o mês não lembro": não pergunte o mês nem o ano);
- recusou ou disse que não sabe/não tem ("não vou dizer", "não lembro", "não tenho"): não insista na mesma pergunta;
- disse "sim" (ou equivalente) a uma pergunta de seguir/começar e a resposta pergunta de novo se pode seguir;
- a atendente acabou de fazer a pergunta e a mensagem nova do lead foi enviada antes de ele ler (falou de outra coisa
  em seguida): repetir a mesma pergunta agora é erro.

NÃO é erro (repete = false):
- retomar uma pergunta que o lead ainda não respondeu (ele só cumprimentou, mandou foto ou figurinha, perguntou outra
  coisa, mudou de assunto, mandou o anúncio de novo);
- pedir um detalhe que ele ainda não deu e não disse que não sabe (deu o ano; a pergunta pede o mês);
- o resumo final dos dados do contrato para ele conferir, ou pedir um dado do contrato que ele não mandou;
- perguntar se ficou alguma dúvida depois de uma explicação nova;
- a resposta não tem pergunta;
- a pergunta pede uma coisa e o lead respondeu outra: "qual é a sua idade?" -> "Belém do Pará" não diz a idade; "eu moro
  em Petrópolis" não diz o bairro; "ele ainda cuida do pedido? -> está" não diz se assinou contrato;
- o "sim", "não" ou "entendi" do lead respondia OUTRA pergunta da atendente (olhe qual foi a pergunta logo antes dele):
  "sim" para "posso te explicar?" não responde "conseguiu entender?"; "entendi" os honorários não responde "posso começar
  a sua ficha?";
- a atendente vai explicar algo agora, nesta resposta, e pergunta se ele entendeu;
- o lead se contradisse ("não" e logo depois "sim") ou falou de um jeito que dá para entender de duas formas algo que
  decide o caso (recebe benefício ou aposentadoria, tem advogado, se já saiu do emprego): confirmar UMA vez é certo. Só é
  erro se a atendente já pediu essa confirmação antes e ele respondeu;
- perguntar o que o lead só deu a entender, sem dizer ("tenho direito ao BPC?" não diz para quem é o benefício; um
  documento na foto não diz a data do acidente nem o nome de quem escreve; "não trabalho" não diz quem mais da família
  tem doença ou deficiência).
Na dúvida, repete = false.

PROVA OBRIGATÓRIA: só marque repete = true se puder copiar, de uma mensagem do LEAD (nunca da atendente nem da equipe),
o trecho exato que traz a MESMA informação que a pergunta pede (ou a recusa/o "não sei" dela). Escreva primeiro
pergunta_pede (que dado a pergunta quer) e prova_informa (que dado o trecho do lead traz). Se não for o MESMO dado,
repete = false.

SEGUNDA CONFERÊNCIA (duvida_ignorada): nas MENSAGENS NOVAS (as marcadas "lead (nova)") o lead fez uma pergunta direta
à atendente sobre o caso, o benefício, documentos, pagamento, como funciona, prazo, se tem direito, ou pediu algo
(agendar, visita, falar com alguém)? Se a resposta não responde nem reconhece essa pergunta ou pedido (nem diz que o
escritório explica depois), duvida_ignorada = o trecho exato da pergunta do lead; senão "". Com duas ou mais perguntas,
confira cada uma: vale o trecho da que ficou sem resposta. Não conta: saudação, "tudo
bem?", pergunta retórica, pergunta que a própria resposta já responde, nem pergunta de mensagem antiga. Também não conta a
frase pronta do anúncio na abertura ("queria mais informações", "posso ter mais informações sobre isso?", "tenho direito
ao auxílio-acidente?", "gostaria de saber se possuo direito", "quero falar com um especialista"): a resposta para ela é
começar a qualificação.

SAÍDA: nesta ordem, pergunta = a frase exata da pergunta da resposta; pergunta_pede; prova = o trecho exato do lead que já
responde ("" se não houver); prova_informa ("" se não houver); motivo = 1 frase; repete; duvida_ignorada = o trecho exato da pergunta do lead ("" se não
houver)."""


@dataclass
class Verificacao:
    repete: bool
    pergunta: str = ""
    prova: str = ""
    motivo: str = ""
    duvida_ignorada: str = ""
    falhou: bool = False
    chamadas: list[Chamada] = field(default_factory=list)


def conteudo(historico: list[dict[str, Any]], novas: list[str], resposta: list[str], limite: int = 400) -> str:
    nomes = {"você": "atendente", "ia": "atendente", "atendente": "equipe", "lead": "lead"}
    linhas = [f"{nomes.get(str(m.get('autor')), m.get('autor'))}: {m.get('texto', '')}" for m in historico[-limite:]]
    linhas += [f"lead (nova): {t}" for t in novas]
    return ("CONVERSA (mais antiga primeiro; a última parte são as mensagens novas do lead):\n" + "\n".join(linhas)
            + "\n\nRESPOSTA QUE A ATENDENTE VAI ENVIAR AGORA:\n" + "\n".join(resposta))


async def verificar(modelo: Modelo, *, historico: list[dict[str, Any]], novas: list[str], resposta: list[str],
                    nome_modelo: str) -> Verificacao:
    if not any("?" in t for t in resposta) and not any(_PERGUNTA_DO_LEAD.search(_normal(t)) or "?" in t
                                                        for t in novas):
        return Verificacao(False)
    try:
        resultado = await modelo.gerar(papel="verificador", sistema=SISTEMA,
                                       conteudo=conteudo(historico, novas, resposta), esquema=ESQUEMA,
                                       modelo=nome_modelo, esforco="low")
    except ErroModelo as erro:
        return Verificacao(False, falhou=True, motivo=f"verificador falhou ({erro.motivo})",
                           chamadas=list(getattr(erro, "chamadas", [])))
    d = resultado.dados
    prova = str(d.get("prova") or "").strip()
    repete = bool(d.get("repete")) and _do_lead(prova, historico, novas) and any("?" in t for t in resposta)
    duvida = str(d.get("duvida_ignorada") or "").strip()
    if duvida and (not _do_lead(duvida, [], novas) or _frase_do_anuncio(duvida, historico)):
        duvida = ""                     # só vale pergunta que está nas mensagens novas do lead, e nunca a do anúncio
    if repete and _sim_de_outra_pergunta(prova, str(d.get("pergunta") or ""), historico, novas):
        repete = False
    return Verificacao(repete, str(d.get("pergunta") or "").strip(), prova, str(d.get("motivo") or "").strip(),
                       duvida_ignorada=duvida, chamadas=resultado.chamadas)


# Pergunta sem "?" (áudio transcrito, "como faz pra dar entrada"): também chama o verificador.
import re as _re  # noqa: E402

_PERGUNTA_DO_LEAD = _re.compile(r"\b(?:como (?:faz|e|funciona|que)|quanto|qual|quais|quando|onde|"
                                r"(?:tenho|tem|teria|tinha) direitos?|"
                                r"posso|da pra|consigo|precisa|quero (?:agendar|marcar|falar)|gostaria de (?:agendar|"
                                r"marcar|falar))\b")


def _normal(texto: str) -> str:
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _do_lead(prova: str, historico: list[dict[str, Any]], novas: list[str]) -> bool:
    """A prova tem de estar numa mensagem do lead (o modelo às vezes cita a própria atendente)."""
    alvo = _normal(prova.removeprefix("lead:"))
    if len(alvo) < 1:
        return False
    do_lead = [_normal(str(m.get("texto") or "")) for m in historico if m.get("autor") == "lead"] + [_normal(t) for t in novas]
    return any(alvo in t for t in do_lead)


# 20/12 (dono: "parece que não corrigimos nada"): 114 respostas do dia voltaram por "dúvida ignorada" e umas 90 eram a
# frase pronta do anúncio. A IA já tinha respondido certo (apresentação e a 1ª pergunta) e refazia à toa.
_FRASE_DO_ANUNCIO = _re.compile(
    r"^(?:(?:ola|oi|bom dia|boa tarde|boa noite|tenho interesse|sofri um acidente|e|fiquei com sequelas?|sou de baixa renda|"
    r"tenho cadastro unico) )*"
    r"(?:(?:eu )?(?:queria|gostaria de|quero|posso) (?:ter |receber |saber )?mais (?:informa\w*)?(?: por favor| sobre (?:isso|esse beneficio))*|"
    r"(?:gostaria de |quero |queria )?saber (?:mais|se (?:eu )?(?:possuo|tenho) (?:algum )?direito(?: ao? [\w ]{3,30})?|"
    r"sobre o (?:auxilio acidente|bpc)[\w ]{0,40})|"
    r"tenho direito(?: ao? (?:auxilio acidente|bpc(?: loas)?|beneficio))?|"
    r"(?:gostaria de|quero|queria) falar com (?:um |uma )?especialista[\w ]{0,40})$")


def _frase_do_anuncio(duvida: str, historico: list[dict[str, Any]]) -> bool:
    """A frase pronta do anúncio na abertura (o lead ainda não respondeu nada à atendente)."""
    fala_da_ia = False
    for m in historico:
        if m.get("autor") in ("você", "ia") and "?" in str(m.get("texto") or ""):
            fala_da_ia = True
        elif m.get("autor") == "lead" and fala_da_ia:
            return False                # já é conversa: "tenho direito?" aqui é pergunta de verdade
    return bool(_FRASE_DO_ANUNCIO.match(_normal(duvida)))


_SO_SIM_OU_NAO = _re.compile(r"^(?:sim|s|nao|n|ok|pode|pode sim|isso|entendi|sim entendi|entendi sim|claro|sim claro|certo|"
                             r"ta|ta bom|tudo bem|ainda nao|nao ainda)$")
_VAZIAS = {"voce", "para", "pode", "como", "esse", "essa", "isso", "aqui", "hoje", "algum", "alguma", "mais", "sobre", "seu",
           "sua", "qual", "quando", "entao", "agora", "posso", "conseguiu", "certinho", "simples", "forma"}


def _radicais(texto: str) -> set[str]:
    return {p[:5] for p in _normal(texto).split() if len(p) >= 4 and p not in _VAZIAS}


def _sim_de_outra_pergunta(prova: str, pergunta: str, historico: list[dict[str, Any]], novas: list[str]) -> bool:
    """Um "sim" ou "não" sozinho só responde à pergunta que veio logo antes dele. 20/12 (Elson 40afbba6): o "sim" para
    "posso te explicar como funciona?" virou prova de que ela já tinha entendido, e a explicação do BPC foi pulada."""
    alvo = _normal(prova.removeprefix("lead:"))
    if not _SO_SIM_OU_NAO.match(alvo):
        return False
    ultima = ""
    falas = [(str(m.get("autor")), str(m.get("texto") or "")) for m in historico] + [("lead", t) for t in novas]
    for autor, texto in falas:
        if autor in ("você", "ia") and "?" in texto:
            ultima = texto
        elif autor == "lead" and ultima and _normal(texto) == alvo:
            conhecidos, pedidos = _radicais(" ".join(_re.findall(r"[^.!?\n]*\?", ultima))), _radicais(pergunta)
            verbo = lambda t: bool(_re.search(r"\bentend", _normal(t)))      # noqa: E731
            if verbo(ultima) == verbo(pergunta) and pedidos and len(conhecidos & pedidos) >= max(1, len(pedidos) // 3):
                return False            # ele respondeu a esta mesma pergunta
    return True
