"""Regras do analista: montar a conversa guardada, o pedido ao modelo e a resposta.

As funções de texto são puras. `perguntar` recebe o leitor (banco ou falso) e o modelo (real ou ModeloFalso).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.modelo import Chamada, ErroModelo
from app.notificacoes import fuso

log = logging.getLogger("agentesia.analista")

PAPEL = "analista_conversa"
MODELO_PADRAO = "gpt-6-luna"
MAX_TOKENS = 1500
# Modo escolhido na tela: quanto o modelo pensa antes de responder (mesmo modelo; o profundo gasta mais saída).
# Revisão de 16/12: o raciocínio conta dentro do teto; no profundo, conversa longa passava de 6 mil e cortava.
MODOS = {"rapido": ("low", MAX_TOKENS), "equilibrado": ("medium", 6000), "profundo": ("high", 16000)}
# E o jeito da resposta em cada modo (a equipe precisa ver a diferença, não só o modelo pensando mais).
JEITO_DO_MODO = {
    "rapido": "MODO RÁPIDO: responda curto e direto, no máximo 3 frases ou 3 tópicos. Só o essencial, com 1 trecho literal se ajudar.",
    "equilibrado": "MODO EQUILIBRADO: responda completo, mas sem sobrar: resposta direta e depois os pontos que importam, com os trechos.",
    "profundo": ("MODO PROFUNDO: faça uma análise completa. Percorra a conversa inteira, do começo ao fim; traga todos os trechos "
                 "relevantes com data e hora; aponte versões diferentes ou contradições do lead, o que ainda não foi informado e "
                 "os riscos para fechar. Organize em tópicos com títulos curtos em negrito (**Título**)."),
}
CORTE_POR_MENSAGEM = 2000        # caracteres de cada mensagem
CORTE_DA_CONVERSA = 120_000      # ~30 mil tokens; passou disso fica o FIM da conversa (a ficha cobre o começo)
CORTE_DA_PERGUNTA = 1000
HISTORICO_MAXIMO = 6            # perguntas anteriores da consulta que voltam ao modelo (as mais recentes)
CORTE_DO_HISTORICO = 1500       # caracteres de cada pergunta ou resposta anterior
FUSO = fuso("America/Sao_Paulo")

MIDIA = {"audio": "áudio", "video": "vídeo", "imagem": "imagem", "documento": "documento", "figurinha": "figurinha",
         "localizacao": "localização", "contato": "contato"}

SISTEMA = """Você é um ANALISTA de conversas de um escritório de advocacia. Você NÃO conversa com o lead e NÃO é o atendente.

## Contexto
Você recebe:
- SITUAÇÃO NO SISTEMA: produto, etapa e estado do lead no atendimento.
- FICHA DO COMEÇO DA CONVERSA (quando houver): resumo das mensagens antigas.
- DADOS ANOTADOS PELO SISTEMA (quando houver): o que a IA de atendimento anotou da conversa, com o trecho do lead.
- CONVERSA: a transcrição real do atendimento pelo WhatsApp entre:
  - LEAD: a pessoa interessada no serviço jurídico.
  - ATENDENTE: a IA de atendimento do escritório.
  - ATENDENTE HUMANO (nome): alguém da equipe.
  - AUTOMAÇÃO: mensagem automática (follow-up, aviso).
  "[áudio]" já vem com o que foi falado; "[imagem]" já vem com a descrição; "[link]" é um link enviado.
A PERGUNTA no final vem de alguém da equipe do escritório, não do lead.
CONSULTA ATÉ AQUI (quando houver): perguntas que a mesma pessoa já fez nesta consulta e o que você respondeu. Use para entender perguntas de continuação ("e quando foi?", "e ele aceitou?", "resume isso"), sem repetir o que já foi dito; os fatos continuam vindo só da CONVERSA.

## Sua tarefa
Responder à pergunta usando SOMENTE o que está no material recebido.

## Regras
1. Nunca invente, deduza ou complete informações. Se algo não foi dito, responda exatamente: "Não informado na conversa."
2. Se a informação aparece de forma parcial ou ambígua, diga o que foi dito e sinalize a dúvida.
3. Se o lead mudou a versão ao longo da conversa, traga as duas versões e indique qual veio por último.
4. Priorize o que o LEAD disse. Uma informação que só o ATENDENTE afirmou ou supôs, sem o lead confirmar, vem marcada como "(dito pelo atendente, não confirmado pelo lead)".
5. Sempre que ajudar, cite o trecho literal entre aspas.
6. Não dê parecer jurídico, não avalie se o caso é viável e não sugira próximos passos, a menos que isso seja pedido.
7. Não fale com o lead nem escreva mensagens para ele, a não ser quando pedirem sugestão de resposta.
8. Nunca cite "LawChat", "sistema", "ficha", "ficha inicial", "resumo" ou "dados anotados" na resposta, nem diga de onde tirou a informação: fale só da conversa ("o lead disse...").

## Formato da resposta
- Resposta direta primeiro, em 1 a 3 frases.
- Se houver mais de um dado relevante, use tópicos curtos.
- Português do Brasil, sem saudação e sem enrolação. Texto simples, sem markdown de título.

## Exemplos de perguntas
- "Quais objeções o lead levantou?" → liste cada objeção (preço/honorários, desconfiança, tempo, documentos, "vou pensar"...) com o trecho literal. Se não houve: "Nenhuma objeção explícita na conversa."
- "Em que ponto o lead parou de responder?" → cite a última mensagem do ATENDENTE e a última do LEAD, e o assunto em que a conversa parou.
- "Qual o nível de interesse do lead?" → Alto / Médio / Baixo, justificado com 1 ou 2 trechos.
- "Como contornar a objeção do lead?" → aqui você PODE sugerir: identifique a objeção principal (com trecho) e proponha 1 ou 2 respostas curtas, em tom de WhatsApp, que a equipe pode mandar. Não prometa resultado nem valor de benefício."""

ESQUEMA = {"type": "object", "additionalProperties": False,
           "properties": {"resposta": {"type": "string"}}, "required": ["resposta"]}

# Respostas fixas (sem chamar o modelo, sem custo).
SEM_PERGUNTA = "Escreva a pergunta sobre a conversa."
SEM_IDS = "Faltou a conta, o contato ou o atendimento. Abra pelo botão do CRM."
NAO_ACHOU = "Não encontrei esse contato no atendimento com IA deste escritório."
# Dono, 16/12: o analista é do plano Ouro em diante (Ouro, Diamante). Bronze, Prata e Prata Plus não têm.
PLANO_MINIMO = "master"          # código do Ouro em agentesia_planos; vale ele e os de ordem maior
SEM_PLANO = ("O Law IA · Analista de conversa está disponível a partir do plano Ouro. Fale com a equipe LawChat para "
             "mudar de plano.")
SEM_IA = ("Este lead não tem a IA ativa. A Law IA analisa as conversas atendidas pela IA: ative a IA no número deste "
          "lead para usar o analista.")
SEM_MENSAGENS = "Ainda não há mensagens guardadas desta conversa."
SEM_SALDO = "Os créditos de IA do escritório acabaram. Faça uma recarga para usar o analista."
MUITAS_PERGUNTAS = "Muitas perguntas seguidas desta conta. Espere um minuto e tente de novo."
FALHOU = "Não consegui analisar a conversa agora. Tente de novo em instantes."


@dataclass
class Contexto:
    id_escritorio: str
    id_lead: str | None                                   # lead cobrado (o do atendimento aberto, ou o mais recente)
    id_contato: str | None = None                         # contato no LawChat (o histórico do analista é por contato)
    situacao: list[dict[str, Any]] = field(default_factory=list)   # agente, produto, etapa, estado de cada lead
    resumo: str | None = None
    fatos: list[dict[str, Any]] = field(default_factory=list)
    mensagens: list[dict[str, Any]] = field(default_factory=list)


class Leitor(Protocol):
    async def ler(self, *, id_conta: str, id_contato: str, id_atendimento: str | None) -> Contexto | None: ...
    async def bloqueado(self, id_escritorio: str) -> bool: ...
    async def gravar_chamadas(self, *, id_escritorio: str, id_lead: str | None, chamadas: list[Chamada]) -> None: ...
    async def gravar_pergunta(self, *, contexto: Contexto, id_atendimento: str | None, pergunta: str, resposta: str,
                              chamadas: list[Chamada]) -> None: ...
    async def historico(self, *, id_conta: str, id_contato: str, limite: int) -> list[dict[str, Any]] | None: ...
    async def avaliar(self, *, id_conta: str, id_contato: str, id_pergunta: str, nota: int | None) -> bool: ...
    async def tem_ia(self, *, id_conta: str, id_contato: str, id_atendimento: str | None = None) -> bool | None: ...
    async def plano_liberado(self, *, id_escritorio: str | None = None, id_conta: str | None = None) -> bool: ...
    async def planos(self, *, id_conta: str) -> dict[str, Any]: ...


@dataclass
class Resposta:
    texto: str
    status: int = 200
    chamadas: list[Chamada] = field(default_factory=list)
    id_pergunta: str | None = None                 # a pergunta guardada (para a nota 👍/👎)


def modelo_do_analista() -> str:
    from app.modelo import modelo_em_uso
    return modelo_em_uso(os.environ.get("AGENTESIA_ANALISTA_MODELO"))


def _limpo(texto: Any) -> str:
    return (str(texto or "")
            .replace("‎", "").replace("‏", "")
            .translate({c: None for c in range(0x202a, 0x202f)}))


def limpar(texto: Any) -> str:
    t = _limpo(texto)
    t = re.sub(r"\n*>\s*Esta é uma mensagem de teste\s*$", "", t, flags=re.I)
    t = re.sub(r"https?://\S+", "[link]", t)
    t = re.sub(r"\*([^*\n]+)\*", r"\1", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _hora(valor: Any) -> str:
    if not isinstance(valor, datetime):
        return ""
    return valor.astimezone(FUSO).strftime("%d/%m %H:%M")


def linha_da_mensagem(m: dict[str, Any]) -> str | None:
    """Uma mensagem guardada vira '[dd/mm hh:mm] QUEM: texto'. Mensagem de 'sistema' e vazia não entram."""
    autor = m.get("autor")
    if autor not in ("lead", "ia", "humano", "automacao"):
        return None
    texto = str(m.get("texto") or "")
    quem = {"lead": "LEAD", "ia": "ATENDENTE", "automacao": "AUTOMAÇÃO"}.get(autor, "ATENDENTE HUMANO")
    if autor in ("humano", "ia"):
        # A Helena grava a mensagem de alguém da equipe como "*Nome*:\ntexto".
        achado = re.match(r"^\s*\*([^*\n]+)\*:\s*\n?", texto)
        if achado:
            quem, texto = f"ATENDENTE HUMANO ({achado.group(1).strip()})", texto[achado.end():]
    extraido = limpar(m.get("texto_extraido"))
    texto = limpar(texto)
    tipo = MIDIA.get(str(m.get("tipo") or ""))
    if tipo:
        partes = [p for p in (texto, extraido) if p]
        if extraido and texto and extraido == texto:
            partes = [texto]
        texto = f"[{tipo}] " + " | ".join(partes) if partes else f"[{tipo}]"
    elif extraido and not texto:
        texto = extraido
    if not texto:
        return None
    if len(texto) > CORTE_POR_MENSAGEM:
        texto = texto[:CORTE_POR_MENSAGEM] + " (...)"
    return f"[{_hora(m.get('enviada_em'))}] {quem}: {texto}"


def montar_conversa(mensagens: list[dict[str, Any]]) -> tuple[str, bool]:
    """Texto da conversa em ordem e se foi cortado (passou de CORTE_DA_CONVERSA: fica o fim)."""
    linhas = [l for l in (linha_da_mensagem(m) for m in mensagens) if l]
    total, guardadas = 0, []
    for linha in reversed(linhas):
        total += len(linha) + 2
        if total > CORTE_DA_CONVERSA:
            break
        guardadas.append(linha)
    cortado = len(guardadas) < len(linhas)
    return "\n\n".join(reversed(guardadas)), cortado


def _valor(valor: Any) -> str:
    if isinstance(valor, dict) and "valor" in valor:
        valor = valor["valor"]
    if isinstance(valor, bool):
        return "sim" if valor else "não"
    return limpar(valor)[:300]


def historico_valido(bruto: Any) -> list[dict[str, str]]:
    """Perguntas e respostas anteriores mandadas pela tela: só pares com texto, as mais recentes, cortadas."""
    if not isinstance(bruto, list):
        return []
    pares = []
    for item in bruto:
        if not isinstance(item, dict):
            continue
        p, r = _texto(item.get("pergunta"))[:CORTE_DO_HISTORICO], _texto(item.get("resposta"))[:CORTE_DO_HISTORICO]
        if p and r:
            pares.append({"pergunta": p, "resposta": r})
    return pares[-HISTORICO_MAXIMO:]


def montar_pedido(contexto: Contexto, pergunta: str, historico: list[dict[str, str]] | None = None,
                  modo: str = "rapido") -> str:
    partes: list[str] = []
    if contexto.situacao:
        linhas = []
        for s in contexto.situacao:
            itens = [f"{k}: {s[k]}" for k in ("agente", "produto", "etapa", "estado", "motivo") if s.get(k)]
            if itens:
                linhas.append("- " + "; ".join(itens))
        if linhas:
            partes.append("SITUAÇÃO NO SISTEMA:\n" + "\n".join(linhas))
    conversa, cortado = montar_conversa(contexto.mensagens)
    if contexto.resumo and (cortado or len(contexto.mensagens) > 40):
        partes.append("FICHA DO COMEÇO DA CONVERSA:\n" + limpar(contexto.resumo))
    if contexto.fatos:
        linhas = []
        for f in contexto.fatos[:60]:
            trecho = f' (trecho do lead: "{limpar(f["trecho"])[:200]}")' if f.get("trecho") else ""
            linhas.append(f"- {f.get('chave')}: {_valor(f.get('valor'))}{trecho}")
        partes.append("DADOS ANOTADOS PELO SISTEMA (confira na conversa):\n" + "\n".join(linhas))
    aviso = "(conversa longa: aparecem só as mensagens mais recentes; o começo está na ficha)\n" if cortado else ""
    partes.append("CONVERSA:\n" + aviso + conversa)
    if historico:
        partes.append("CONSULTA ATÉ AQUI:\n" + "\n\n".join(
            f"Pergunta: {h['pergunta']}\nSua resposta: {h['resposta']}" for h in historico))
    partes.append(JEITO_DO_MODO.get(modo, JEITO_DO_MODO["rapido"]))
    partes.append("PERGUNTA:\n" + pergunta)
    return "\n\n".join(partes)


def _texto(valor: Any) -> str:
    return str(valor or "").strip()


async def perguntar(leitor: Leitor, modelo: Any, corpo: dict[str, Any], *, nome_modelo: str | None = None,
                    helena: Any = None) -> Resposta:
    """O corpo é o mesmo que o botão do CRM mandava ao n8n: pergunta, id_da_conta, id_do_contato, id_do_atendimento;
    a tela manda também `historico` (perguntas e respostas anteriores da consulta) para a pergunta de continuação."""
    pergunta = _texto(corpo.get("pergunta"))[:CORTE_DA_PERGUNTA]
    if not pergunta:
        return Resposta(SEM_PERGUNTA, 400)
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    if not id_conta or not id_contato:
        return Resposta(SEM_IDS, 400)
    # Plano antes de ler a conversa (revisão de 16/12): a leitura é a consulta mais pesada e o pool é de 2 conexões.
    if not await _plano_ok(leitor, id_conta=id_conta):
        return Resposta(SEM_PLANO, 403)
    contexto = await leitor.ler(id_conta=id_conta, id_contato=id_contato,
                                id_atendimento=_texto(corpo.get("id_do_atendimento")) or None)
    if contexto is None:
        return Resposta(NAO_ACHOU, 404)
    if not any(s.get("agente") for s in contexto.situacao):        # número sem agente de IA: nada a analisar, sem custo
        return Resposta(SEM_IA, 409)
    # Lead antigo (migrado do n8n) sem conversa no banco: lê a conversa da Helena (dono, 16/12).
    from app import conversa_helena
    await conversa_helena.completar(leitor, helena, contexto, id_contato=id_contato,
                                    id_atendimento=_texto(corpo.get("id_do_atendimento")) or None)
    if not contexto.mensagens:
        return Resposta(SEM_MENSAGENS, 200)
    if await leitor.bloqueado(contexto.id_escritorio):
        return Resposta(SEM_SALDO, 402)
    nome = nome_modelo or modelo_do_analista()
    try:
        modo = _texto(corpo.get("modo"))
        modo = modo if modo in MODOS else "rapido"
        conteudo = montar_pedido(contexto, pergunta, historico_valido(corpo.get("historico")), modo)
        esforco, teto = MODOS[modo]
        resultado = await modelo.gerar(papel=PAPEL, sistema=SISTEMA, conteudo=conteudo,
                                       esquema=ESQUEMA, modelo=nome, esforco=esforco, max_tokens=teto)
    except ErroModelo as erro:
        log.warning("analista: modelo falhou (%s)", erro.motivo)
        chamadas = getattr(erro, "chamadas", None) or [Chamada(papel=PAPEL, modelo=nome, sucesso=False, erro=erro.motivo)]
        await _gravar(leitor, contexto, chamadas)
        return Resposta(FALHOU, 502)
    await _gravar(leitor, contexto, resultado.chamadas)
    texto = _texto((resultado.dados or {}).get("resposta")) or "Não informado na conversa."
    id_pergunta = None
    try:      # histórico (migração 025): sem a tabela, ou com erro, a resposta sai do mesmo jeito
        id_pergunta = await leitor.gravar_pergunta(contexto=contexto, id_atendimento=_texto(corpo.get("id_do_atendimento")) or None,
                                     pergunta=pergunta, resposta=texto, chamadas=resultado.chamadas)
    except Exception:  # noqa: BLE001
        log.exception("analista: não guardou a pergunta no histórico")
    return Resposta(texto, 200, resultado.chamadas, id_pergunta=id_pergunta)


async def avaliar(leitor: Leitor, corpo: dict[str, Any]) -> bool:
    """👍 (1), 👎 (-1) ou tirar a nota (0/vazio) de uma resposta. Só a pergunta deste contato desta conta."""
    nota = corpo.get("nota")
    nota = 1 if nota in (1, "1", "util") else -1 if nota in (-1, "-1", "nao_util") else None
    id_conta, id_contato, id_pergunta = (_texto(corpo.get(k)) for k in ("id_da_conta", "id_do_contato", "id_pergunta"))
    if not id_conta or not id_contato or not id_pergunta:
        return False
    try:
        return bool(await leitor.avaliar(id_conta=id_conta, id_contato=id_contato, id_pergunta=id_pergunta, nota=nota))
    except Exception:  # noqa: BLE001
        log.exception("analista: não guardou a nota")
        return False


HISTORICO_NA_TELA = 50           # perguntas guardadas que a tela mostra ao abrir (as mais recentes)


async def _plano_ok(leitor: Leitor, **chave: Any) -> bool:
    """O plano do escritório libera o analista? Erro ao conferir não corta quem paga (fica no log)."""
    try:
        return bool(await leitor.plano_liberado(**chave))
    except Exception:  # noqa: BLE001
        log.exception("analista: não conferiu o plano")
        return True


PLANOS_PADRAO = {"atual": None, "liberam": [{"nome": "Ouro", "selo": "🥇"}, {"nome": "Diamante", "selo": "💎"}]}


async def planos_do_cartao(leitor: Leitor, corpo: dict[str, Any]) -> dict[str, Any]:
    """Plano atual da conta e os que liberam o analista, para o cartão do plano. Erro: o padrão (Ouro e Diamante)."""
    try:
        dados = await leitor.planos(id_conta=_texto(corpo.get("id_da_conta")))
        return dados if dados.get("liberam") else {**dados, "liberam": PLANOS_PADRAO["liberam"]}
    except Exception:  # noqa: BLE001
        log.exception("analista: não leu os planos")
        return PLANOS_PADRAO


async def situacao_do_lead(leitor: Leitor, corpo: dict[str, Any]) -> str:
    """O que a tela mostra ao abrir: 'ok', 'sem_plano' (plano abaixo do Ouro), 'sem_ia' (contato sem agente de IA, ou
    que nunca passou pela IA) ou 'sem_ids' (aberta fora do CRM). Erro ao conferir: 'ok' (a pergunta confere de novo)."""
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    if not id_conta or not id_contato:
        return "sem_ids"
    if not await _plano_ok(leitor, id_conta=id_conta):
        return "sem_plano"
    try:
        tem = await leitor.tem_ia(id_conta=id_conta, id_contato=id_contato,
                                  id_atendimento=_texto(corpo.get("id_do_atendimento")) or None)
    except Exception:  # noqa: BLE001
        log.exception("analista: não conferiu se o lead tem IA")
        return "ok"
    return "ok" if tem else "sem_ia"


async def historico(leitor: Leitor, corpo: dict[str, Any]) -> list[dict[str, Any]]:
    """Perguntas já feitas sobre este contato, da mais antiga para a mais nova. Contato de fora ou sem a 025: vazio."""
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    if not id_conta or not id_contato:
        return []
    try:
        itens = await leitor.historico(id_conta=id_conta, id_contato=id_contato, limite=HISTORICO_NA_TELA)
    except Exception:  # noqa: BLE001
        log.exception("analista: não leu o histórico")
        return []
    return [{"id": i.get("id"), "avaliacao": i.get("avaliacao"), "pergunta": i["pergunta"], "resposta": i["resposta"],
             "em": i["criado_em"].isoformat() if isinstance(i.get("criado_em"), datetime) else i.get("criado_em"),
             "segundos": round((i.get("duracao_ms") or 0) / 1000, 1) or None}
            for i in (itens or [])]


async def _gravar(leitor: Leitor, contexto: Contexto, chamadas: list[Chamada]) -> None:
    """Custo no saldo do escritório. Falha ao gravar não tira a resposta da equipe (fica no log)."""
    try:
        await leitor.gravar_chamadas(id_escritorio=contexto.id_escritorio, id_lead=contexto.id_lead, chamadas=chamadas)
    except Exception:  # noqa: BLE001
        log.exception("analista: não gravou o custo de %d chamada(s)", len(chamadas))
