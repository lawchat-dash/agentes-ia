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
    "properties": {"repete": {"type": "boolean"}, "pergunta": {"type": "string"}, "prova": {"type": "string"},
                   "motivo": {"type": "string"}, "duvida_ignorada": {"type": "string"}},
    "required": ["repete", "pergunta", "prova", "motivo", "duvida_ignorada"],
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
- perguntar o que o lead só deu a entender, sem dizer ("tenho direito ao BPC?" não diz para quem é o benefício; um
  documento na foto não diz a data do acidente nem o nome de quem escreve; "não trabalho" não diz quem mais da família
  tem doença ou deficiência).
Na dúvida, repete = false.

PROVA OBRIGATÓRIA: só marque repete = true se puder copiar, de uma mensagem do LEAD (nunca da atendente nem da equipe),
o trecho exato que traz a MESMA informação que a pergunta pede (ou a recusa/o "não sei" dela). Se o trecho do lead fala
de outra coisa, repete = false.

SEGUNDA CONFERÊNCIA (duvida_ignorada): nas MENSAGENS NOVAS (as marcadas "lead (nova)") o lead fez uma pergunta direta
à atendente sobre o caso, o benefício, documentos, pagamento, como funciona, prazo, se tem direito, ou pediu algo
(agendar, visita, falar com alguém)? Se a resposta não responde nem reconhece essa pergunta ou pedido (nem diz que o
escritório explica depois), duvida_ignorada = o trecho exato da pergunta do lead; senão "". Não conta: saudação, "tudo
bem?", pergunta retórica, pergunta que a própria resposta já responde, nem pergunta de mensagem antiga.

SAÍDA: repete; pergunta = a frase exata da resposta que é o erro ("" se não houver); prova = o trecho exato do lead que
já responde ("" se não houver); motivo = 1 frase; duvida_ignorada = o trecho exato da pergunta do lead ("" se não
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


def conteudo(historico: list[dict[str, Any]], novas: list[str], resposta: list[str], limite: int = 40) -> str:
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
    if duvida and not _do_lead(duvida, [], novas):
        duvida = ""                     # só vale pergunta que está nas mensagens novas do lead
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
