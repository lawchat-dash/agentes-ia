"""Regras do resumo de conversas: o pedido ao modelo, a nota no atendimento e o que a tela mostra.

Recurso nativo do plano Ouro em diante (mesma régua do analista): não tem painel de administração. As funções de texto
são puras; `gerar` recebe o leitor (banco ou falso), o modelo (real ou ModeloFalso) e o cliente da Helena.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from app.analista.servico import Contexto, _valor, limpar, montar_conversa
from app.canal.helena import ler_webhook
from app.modelo import Chamada, ErroModelo, calcular_custo

log = logging.getLogger("agentesia.resumo")

PAPEL = "resumo_atendimento"          # "resumo_conversa" já é a memória interna da IA
NOME_NO_CONSUMO = "Resumo de conversas"
MODELO_PADRAO = "gpt-6-luna"
MAX_TOKENS = 2500
PLANO_MINIMO = "master"               # Ouro; vale ele e os de ordem maior (Diamante)
CORTE_DO_PEDIDO = 2000                # pedido próprio da equipe
CORTE_DO_TITULO = 60
PEDIDOS_SALVOS_MAXIMO = 30            # modelos criados pela equipe, por escritório
HISTORICO_NA_TELA = 30
CARACTERES_POR_TOKEN = 3.6            # português: média que bate com a contagem da OpenAI nos resumos
SAIDA_ESTIMADA = 700                  # tokens de um resumo típico (a nota tem 1.500 a 3.000 caracteres)
COTACAO_PADRAO, MARKUP_PADRAO = 5.50, 1.00      # os mesmos de agentesia_precificar_chamada, se a leitura falhar

PERIODOS: dict[str, tuple[str, timedelta | None]] = {
    "1h": ("Última 1 hora", timedelta(hours=1)),
    "24h": ("Últimas 24 horas", timedelta(hours=24)),
    "7d": ("Últimos 7 dias", timedelta(days=7)),
    "total": ("Período total", None),
}

# Modelos prontos (fixos, iguais para todas as contas: o recurso não tem administração).
MODELOS: dict[str, dict[str, str]] = {
    "ficha_cadastral": {
        "nome": "Ficha cadastral", "icone": "ficha",
        "descricao": "Os dados pessoais e do caso que o lead passou",
        "pedido": ("Monte a FICHA CADASTRAL do lead, um campo por linha no formato 'Campo: valor'. Campos: Nome completo; "
                   "CPF; Data de nascimento (e idade, se dita); Estado civil; Telefone; E-mail; Endereço (rua, número, "
                   "bairro, cidade, UF, CEP); Profissão ou última atividade; Situação no INSS (benefício, pedido, "
                   "negativa, datas e número, se ditos); Doença, acidente ou condição relatada; Dependentes ou "
                   "responsável, quando o caso for de outra pessoa. Campo que não apareceu: 'Não informado'. Depois dos "
                   "campos, uma linha 'Observações:' com o que for importante e não couber nos campos."),
    },
    "documentos": {
        "nome": "Documentos", "icone": "documentos",
        "descricao": "O que o lead já mandou e o que ficou pendente",
        "pedido": ("Liste os DOCUMENTOS da conversa em duas partes. 'Enviados:' cada documento ou foto que o lead mandou, "
                   "com a data e o que dá para ler dele. 'Pedidos e ainda não enviados:' o que foi pedido ao lead e não "
                   "chegou, com a data do pedido. Se uma parte não tiver nada, escreva 'Nenhum'."),
    },
    "pontos_em_aberto": {
        "nome": "Pontos em aberto", "icone": "alerta",
        "descricao": "Dúvidas, objeções e onde a conversa parou",
        "pedido": ("Mostre os PONTOS EM ABERTO: 'Dúvidas do lead sem resposta:', 'Objeções:' (preço, desconfiança, tempo, "
                   "documentos, 'vou pensar'), cada uma com o trecho literal, e 'Onde parou:' a última mensagem do "
                   "atendimento e a última do lead, com data e hora, e o assunto em que a conversa parou."),
    },
}

SISTEMA = """Você resume conversas de atendimento de um escritório de advocacia previdenciária para a EQUIPE do escritório. Você NÃO conversa com o lead.

## O que você recebe
- SITUAÇÃO NO SISTEMA: produto, etapa e estado do lead.
- FICHA DO COMEÇO DA CONVERSA (quando houver): resumo das mensagens antigas.
- DADOS ANOTADOS (quando houver): o que foi anotado da conversa, com o trecho do lead.
- CONVERSA: as mensagens do período pedido, entre LEAD, ATENDENTE (a IA do escritório), ATENDENTE HUMANO (alguém da equipe) e AUTOMAÇÃO. "[áudio]" já vem com o que foi falado; "[imagem]" já vem com a descrição.
- PEDIDO: o que a equipe quer.

## Regras
1. Use SOMENTE o que está no material. Nunca invente, deduza ou complete. O que não foi dito: "Não informado".
2. Priorize o que o LEAD disse. O que só o atendente afirmou, sem o lead confirmar, vem marcado "(dito pelo atendente)".
3. Se o lead mudou a versão, traga as duas e diga qual veio por último.
4. Datas e valores exatamente como apareceram.
5. Não dê parecer jurídico nem diga se o caso é viável, a menos que o pedido peça.
6. Nunca cite "LawChat", "sistema", "ficha", "dados anotados" nem diga de onde tirou a informação.
7. O resumo vira uma nota interna no atendimento: texto simples, sem markdown de título, sem tabela, sem saudação. Pode usar tópicos com "- " e títulos curtos terminados em dois-pontos.
8. Português do Brasil, direto e completo, sem enrolação."""

PEDIDO_DO_PERIODO = """Resuma o atendimento do período nesta ordem:
Situação: produto, etapa e se o lead segue respondendo (1 linha).
O que o lead contou: os fatos do caso em tópicos (benefício, doença ou acidente, trabalho e carteira, datas, INSS).
Dados pessoais informados: nome, CPF, nascimento, cidade e outros que apareceram (só os que apareceram).
Documentos: enviados e pendentes.
Dúvidas e objeções: com o trecho literal, quando houver.
Onde parou: o último assunto e quem falou por último.
Deixe de fora a parte que não tiver nada."""

ESQUEMA = {"type": "object", "additionalProperties": False,
           "properties": {"resumo": {"type": "string"}}, "required": ["resumo"]}

# Respostas fixas (sem chamar o modelo, sem custo).
SEM_IDS = "Faltou a conta ou o contato. Abra pelo botão do CRM."
SEM_ATENDIMENTO = "Abra pelo atendimento do lead para a nota entrar na conversa."
TIPO_INVALIDO = "Escolha o período, um modelo ou escreva o pedido."
SEM_PEDIDO = "Escreva o que você quer no resumo."
MODELO_SUMIU = "Este modelo foi apagado. Abra a aba Modelos de novo."
NAO_ACHOU = "Não encontrei esse contato no atendimento com IA deste escritório."
SEM_PLANO = ("O Resumo de conversas está disponível a partir do plano Ouro. Fale com a equipe LawChat para mudar de "
             "plano.")
SEM_IA = ("Este lead não tem a IA ativa. O Resumo de conversas funciona nas conversas atendidas pela IA: ative a IA no "
          "número deste lead para usar.")
SEM_MENSAGENS = "Não há mensagens deste lead no período escolhido."
SEM_SALDO = "Os créditos de IA do escritório acabaram. Faça uma recarga para gerar resumos."
FALHOU = "Não consegui gerar o resumo agora. Tente de novo em instantes."
NOTA_FALHOU = "O resumo ficou pronto, mas não entrou como nota no atendimento. Copie e cole, se precisar."


class Leitor(Protocol):
    async def ler(self, *, id_conta: str, id_contato: str, id_atendimento: str | None) -> Contexto | None: ...
    async def bloqueado(self, id_escritorio: str) -> bool: ...
    async def saldo(self, id_escritorio: str) -> float | None: ...
    async def gravar_chamadas(self, *, id_escritorio: str, id_lead: str | None, chamadas: list[Chamada]) -> None: ...
    async def plano_ok(self, *, id_escritorio: str | None = None, id_conta: str | None = None) -> bool: ...
    async def planos_que_liberam(self, *, id_conta: str) -> dict[str, Any]: ...
    async def tem_ia(self, *, id_conta: str, id_contato: str) -> bool | None: ...
    async def escritorio(self, *, id_conta: str, id_contato: str) -> str | None: ...
    async def token_helena(self, id_escritorio: str) -> str | None: ...
    async def gravar_resumo(self, **dados: Any) -> str | None: ...
    async def historico(self, *, id_conta: str, id_contato: str, limite: int,
                        id_atendimento: str | None = None) -> list[dict[str, Any]] | None: ...
    async def preco(self, id_escritorio: str) -> tuple[float, float]: ...
    async def pedidos(self, *, id_escritorio: str) -> list[dict[str, Any]]: ...
    async def salvar_pedido(self, *, id_escritorio: str, id_pedido: str | None, titulo: str, texto: str,
                            autor: str | None) -> str | None: ...
    async def apagar_pedido(self, *, id_escritorio: str, id_pedido: str) -> bool: ...


@dataclass
class Resposta:
    texto: str
    status: int = 200
    titulo: str = ""
    nota_enviada: bool = False
    aviso: str | None = None
    id_resumo: str | None = None
    custo_brl: float | None = None
    tokens: int | None = None
    chamadas: list[Chamada] = field(default_factory=list)

    def json(self) -> dict[str, Any]:
        return {"ok": self.status == 200, "situacao": self.status, "texto": self.texto, "titulo": self.titulo,
                "nota_enviada": self.nota_enviada, "aviso": self.aviso, "id": self.id_resumo,
                "custo_brl": self.custo_brl, "tokens": self.tokens}


def modelo_do_resumo() -> str:
    return (os.environ.get("AGENTESIA_RESUMO_MODELO") or MODELO_PADRAO).strip()


def _texto(valor: Any) -> str:
    return str(valor or "").strip()


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def mensagens_do_periodo(mensagens: list[dict[str, Any]], periodo: timedelta | None,
                         agora: datetime | None = None) -> list[dict[str, Any]]:
    if periodo is None:
        return list(mensagens)
    desde = (agora or _agora()) - periodo
    return [m for m in mensagens if isinstance(m.get("enviada_em"), datetime) and m["enviada_em"] >= desde]


def montar_pedido(contexto: Contexto, mensagens: list[dict[str, Any]], pedido: str, *, periodo: str) -> str:
    partes: list[str] = []
    linhas = []
    for s in contexto.situacao:
        itens = [f"{k}: {s[k]}" for k in ("agente", "produto", "etapa", "estado", "motivo") if s.get(k)]
        if itens:
            linhas.append("- " + "; ".join(itens))
    if linhas:
        partes.append("SITUAÇÃO NO SISTEMA:\n" + "\n".join(linhas))
    conversa, cortado = montar_conversa(mensagens)
    parcial = len(mensagens) < len(contexto.mensagens)
    if contexto.resumo and (cortado or (not parcial and len(mensagens) > 40)):
        partes.append("FICHA DO COMEÇO DA CONVERSA:\n" + limpar(contexto.resumo))
    if contexto.fatos:
        fatos = []
        for f in contexto.fatos[:60]:
            trecho = f' (trecho do lead: "{limpar(f["trecho"])[:200]}")' if f.get("trecho") else ""
            fatos.append(f"- {f.get('chave')}: {_valor(f.get('valor'))}{trecho}")
        partes.append("DADOS ANOTADOS (confira na conversa):\n" + "\n".join(fatos))
    aviso = "(conversa longa: aparecem só as mensagens mais recentes)\n" if cortado else ""
    partes.append(f"CONVERSA ({periodo}):\n" + aviso + conversa)
    partes.append("PEDIDO:\n" + pedido)
    return "\n\n".join(partes)


def reais(valor: float) -> str:
    """R$ 0,03 (abaixo de 1 centavo: R$ 0,01, para nunca aparecer de graça)."""
    valor = max(float(valor or 0), 0.01)
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto_da_nota(titulo: str, texto: str, autor: str | None, custo_brl: float | None = None) -> str:
    cabeca = f"📝 Resumo da conversa · {titulo}"
    partes = [f"Pedido por: {autor}"] if autor else []
    if custo_brl is not None:
        partes.append(f"Custo: {reais(custo_brl)}")
    assinatura = "\n\n— " + " · ".join(partes) if partes else ""
    corpo = texto[: 4000 - len(cabeca) - len(assinatura) - 4]
    return f"{cabeca}\n\n{corpo}{assinatura}"


def _escolha(corpo: dict[str, Any]) -> tuple[str, str, str, str, timedelta | None] | str:
    """(tipo, título, pedido ao modelo, o que guardar como pedido, período) ou a mensagem de erro."""
    tipo = _texto(corpo.get("tipo"))
    if tipo in PERIODOS:
        titulo, periodo = PERIODOS[tipo]
        return tipo, titulo, PEDIDO_DO_PERIODO, tipo, periodo
    if tipo == "modelo":
        codigo = _texto(corpo.get("modelo"))
        if codigo not in MODELOS:
            return TIPO_INVALIDO
        return tipo, MODELOS[codigo]["nome"], MODELOS[codigo]["pedido"], codigo, None
    if tipo == "meu_modelo":                 # modelo criado pela equipe: o texto vem do banco, depois do contexto
        codigo = _texto(corpo.get("modelo"))
        return (tipo, "", "", codigo, None) if codigo else TIPO_INVALIDO
    if tipo == "personalizado":
        pedido = _texto(corpo.get("pedido"))[:CORTE_DO_PEDIDO]
        if not pedido:
            return SEM_PEDIDO
        titulo = _texto(corpo.get("titulo"))[:CORTE_DO_TITULO] or "Personalizado"
        return tipo, titulo, pedido, pedido, None
    return TIPO_INVALIDO


async def _ids_e_contexto(leitor: Leitor, corpo: dict[str, Any]) -> tuple[Contexto | None, Resposta | None]:
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    if not id_conta or not id_contato:
        return None, Resposta(SEM_IDS, 400)
    contexto = await leitor.ler(id_conta=id_conta, id_contato=id_contato,
                                id_atendimento=_texto(corpo.get("id_do_atendimento")) or None)
    if contexto is None:
        return None, Resposta(NAO_ACHOU, 404)
    if not await _plano_ok(leitor, id_escritorio=contexto.id_escritorio):     # antes de tudo: sem plano, sem custo
        return None, Resposta(SEM_PLANO, 403)
    if not any(s.get("agente") for s in contexto.situacao):                   # só leads da IA
        return None, Resposta(SEM_IA, 409)
    return contexto, None


async def _nota(leitor: Leitor, helena: Any, contexto: Contexto, id_atendimento: str, texto: str) -> bool:
    """Põe a nota no atendimento da Helena com o token do escritório. Falha não derruba o resumo (fica no log)."""
    if not id_atendimento or helena is None:
        return False
    try:
        token = await leitor.token_helena(contexto.id_escritorio)
        if not token:
            log.warning("resumo: escritório %s sem token da Helena", contexto.id_escritorio)
            return False
        await helena.nota(token=token, id_sessao=id_atendimento, texto=texto)
        return True
    except Exception:  # noqa: BLE001
        log.exception("resumo: não pôs a nota no atendimento %s", id_atendimento)
        return False


async def gerar(leitor: Leitor, modelo: Any, helena: Any, corpo: dict[str, Any], *,
                nome_modelo: str | None = None, agora: datetime | None = None) -> Resposta:
    """Corpo: id_da_conta, id_do_contato, id_do_atendimento, nome_usuario e tipo (1h | 24h | 7d | total | modelo |
    meu_modelo | personalizado) com `modelo` (código do modelo pronto ou id do modelo do escritório) ou `pedido`
    (+ `titulo`)."""
    escolha = _escolha(corpo)
    if isinstance(escolha, str):
        return Resposta(escolha, 400)
    tipo, titulo, pedido, guardado, periodo = escolha
    contexto, erro = await _ids_e_contexto(leitor, corpo)
    if erro:
        return erro
    assert contexto is not None
    await completar_pela_helena(leitor, helena, contexto, corpo)
    if tipo == "meu_modelo":
        proprio = next((p for p in await leitor.pedidos(id_escritorio=contexto.id_escritorio) if p["id"] == guardado), None)
        if proprio is None:
            return Resposta(MODELO_SUMIU, 404)
        titulo, pedido = proprio["titulo"], proprio["texto"]
    mensagens = mensagens_do_periodo(contexto.mensagens, periodo, agora)
    if not mensagens:
        return Resposta(SEM_MENSAGENS, 200, titulo=titulo)
    if await leitor.bloqueado(contexto.id_escritorio):
        return Resposta(SEM_SALDO, 402, titulo=titulo)
    nome = nome_modelo or modelo_do_resumo()
    try:
        conteudo = montar_pedido(contexto, mensagens, pedido, periodo=titulo if tipo in PERIODOS else "Período total")
        resultado = await modelo.gerar(papel=PAPEL, sistema=SISTEMA, conteudo=conteudo, esquema=ESQUEMA, modelo=nome,
                                       esforco="low", max_tokens=MAX_TOKENS)
    except ErroModelo as falha:
        log.warning("resumo: modelo falhou (%s)", falha.motivo)
        chamadas = getattr(falha, "chamadas", None) or [Chamada(papel=PAPEL, modelo=nome, sucesso=False, erro=falha.motivo)]
        await _gravar_custo(leitor, contexto, chamadas)
        return Resposta(FALHOU, 502, titulo=titulo)
    await _gravar_custo(leitor, contexto, resultado.chamadas)
    texto = _texto((resultado.dados or {}).get("resumo")) or "Não informado na conversa."
    autor = _texto(corpo.get("nome_usuario"))[:80] or None
    id_atendimento = _texto(corpo.get("id_do_atendimento"))
    cotacao, markup = await _preco(leitor, contexto.id_escritorio)
    custo_brl = round(sum(c.custo_usd or 0 for c in resultado.chamadas) * cotacao * markup, 4)
    tokens = sum((c.tokens_entrada or 0) + (c.tokens_saida or 0) + (c.tokens_cache or 0) for c in resultado.chamadas)
    enviada = await _nota(leitor, helena, contexto, id_atendimento, texto_da_nota(titulo, texto, autor, custo_brl))
    id_resumo = await _guardar(leitor, contexto=contexto, id_atendimento=id_atendimento or None, tipo=tipo,
                               titulo=titulo, pedido=guardado, texto=texto, autor=autor, nota_enviada=enviada,
                               custo_brl=custo_brl, chamadas=resultado.chamadas)
    aviso = None if enviada else (NOTA_FALHOU if id_atendimento else SEM_ATENDIMENTO)
    return Resposta(texto, 200, titulo=titulo, nota_enviada=enviada, aviso=aviso, id_resumo=id_resumo,
                    custo_brl=custo_brl, tokens=tokens, chamadas=resultado.chamadas)


async def _preco(leitor: Leitor, id_escritorio: str) -> tuple[float, float]:
    """Cotação do dólar e markup do escritório (os mesmos do gatilho que cobra). Erro: os padrões do gatilho."""
    try:
        cotacao, markup = await leitor.preco(id_escritorio)
        return float(cotacao or COTACAO_PADRAO), float(markup or MARKUP_PADRAO)
    except Exception:  # noqa: BLE001
        log.exception("resumo: não leu a cotação e o markup")
        return COTACAO_PADRAO, MARKUP_PADRAO


def estimar(contexto: Contexto, *, cotacao: float, markup: float, agora: datetime | None = None,
            nome_modelo: str | None = None) -> dict[str, dict[str, Any]]:
    """Quanto cada opção deve custar neste lead, sem chamar a IA: o tamanho do pedido montado (sistema + conversa do
    período) em tokens e um resumo típico de saída, no preço do modelo, com a cotação e o markup do escritório.
    'modelo' vale para os modelos prontos, os do escritório e o personalizado (todos leem a conversa inteira)."""
    nome = nome_modelo or modelo_do_resumo()
    estimativas: dict[str, dict[str, Any]] = {}
    for codigo, (titulo, periodo) in {**PERIODOS, "modelo": ("Período total", None)}.items():
        mensagens = mensagens_do_periodo(contexto.mensagens, periodo, agora)
        if not mensagens:
            estimativas[codigo] = {"mensagens": 0, "tokens": 0, "brl": 0.0}
            continue
        pedido = PEDIDO_DO_PERIODO if codigo in PERIODOS else MODELOS["ficha_cadastral"]["pedido"]
        entrada = int((len(SISTEMA) + len(montar_pedido(contexto, mensagens, pedido, periodo=titulo))) / CARACTERES_POR_TOKEN)
        usd = calcular_custo(nome, entrada, SAIDA_ESTIMADA, 0)
        estimativas[codigo] = {"mensagens": len(mensagens), "tokens": entrada + SAIDA_ESTIMADA,
                               "brl": round(usd * cotacao * markup, 4)}
    return estimativas


async def _plano_ok(leitor: Leitor, **chave: Any) -> bool:
    """O plano libera o resumo? Erro ao conferir não corta quem paga (fica no log), como no analista."""
    try:
        return bool(await leitor.plano_ok(**chave))
    except Exception:  # noqa: BLE001
        log.exception("resumo: não conferiu o plano")
        return True


PLANOS_PADRAO = {"atual": None, "liberam": [{"nome": "Ouro", "selo": "🥇"}, {"nome": "Diamante", "selo": "💎"}]}


async def estado(leitor: Leitor, corpo: dict[str, Any], helena: Any = None) -> dict[str, Any]:
    """O que a tela mostra ao abrir: situação ('ok', 'sem_plano', 'sem_ia', 'sem_ids'), modelos prontos e os do
    escritório, histórico do atendimento, saldo disponível e a estimativa de custo de cada opção. Erro ao conferir: 'ok' (o gerar confere de novo)."""
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    resposta: dict[str, Any] = {"situacao": "ok", "modelos": [{"codigo": c, **{k: m[k] for k in ("nome", "icone", "descricao")}}
                                                             for c, m in MODELOS.items()],
                                "pedidos": [], "historico": [], "saldo_brl": None}
    if not id_conta or not id_contato:
        return {**resposta, "situacao": "sem_ids"}
    if not await _plano_ok(leitor, id_conta=id_conta):
        try:
            planos = await leitor.planos_que_liberam(id_conta=id_conta)
            planos = planos if planos.get("liberam") else {**planos, "liberam": PLANOS_PADRAO["liberam"]}
        except Exception:  # noqa: BLE001
            log.exception("resumo: não leu os planos")
            planos = PLANOS_PADRAO
        return {**resposta, "situacao": "sem_plano", "planos": planos}
    try:
        tem = await leitor.tem_ia(id_conta=id_conta, id_contato=id_contato)
    except Exception:  # noqa: BLE001
        log.exception("resumo: não conferiu se o lead tem IA")
        tem = True
    if not tem:
        return {**resposta, "situacao": "sem_ia"}
    try:
        id_escritorio = await leitor.escritorio(id_conta=id_conta, id_contato=id_contato)
        if id_escritorio:
            resposta["pedidos"] = await leitor.pedidos(id_escritorio=id_escritorio)
            resposta["saldo_brl"] = await leitor.saldo(id_escritorio)
            contexto = await leitor.ler(id_conta=id_conta, id_contato=id_contato,
                                        id_atendimento=_texto(corpo.get("id_do_atendimento")) or None)
            if contexto is not None:
                await completar_pela_helena(leitor, helena, contexto, corpo)
                cotacao, markup = await _preco(leitor, id_escritorio)
                resposta["estimativas"] = estimar(contexto, cotacao=cotacao, markup=markup)
        resposta["historico"] = await historico(leitor, corpo)
    except Exception:  # noqa: BLE001
        log.exception("resumo: não leu os dados da tela")
    return resposta


async def historico(leitor: Leitor, corpo: dict[str, Any]) -> list[dict[str, Any]]:
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    if not id_conta or not id_contato:
        return []
    # Só o atendimento aberto (dono, 16/12); aberto fora de um atendimento: todos os do contato.
    itens = await leitor.historico(id_conta=id_conta, id_contato=id_contato, limite=HISTORICO_NA_TELA,
                                   id_atendimento=_texto(corpo.get("id_do_atendimento")) or None) or []
    return [{"id": i.get("id"), "tipo": i.get("tipo"), "titulo": i.get("titulo"), "texto": i.get("texto"),
             "autor": i.get("autor"), "nota_enviada": i.get("nota_enviada"),
             "custo_brl": float(i["custo_brl"]) if i.get("custo_brl") is not None else None,
             "em": i["criado_em"].isoformat() if isinstance(i.get("criado_em"), datetime) else i.get("criado_em")}
            for i in itens]


async def salvar_pedido(leitor: Leitor, corpo: dict[str, Any]) -> dict[str, Any]:
    """Salva (ou atualiza, com `id`) um pedido próprio da equipe. Só para conta liberada no plano."""
    titulo, texto = _texto(corpo.get("titulo"))[:CORTE_DO_TITULO], _texto(corpo.get("pedido"))[:CORTE_DO_PEDIDO]
    if not titulo or not texto:
        return {"ok": False, "erro": "Dê um nome e escreva a instrução do modelo."}
    id_escritorio = await _escritorio_liberado(leitor, corpo)
    if not id_escritorio:
        return {"ok": False, "erro": SEM_PLANO}
    existentes = await leitor.pedidos(id_escritorio=id_escritorio)
    id_pedido = _texto(corpo.get("id")) or None
    if not id_pedido and len(existentes) >= PEDIDOS_SALVOS_MAXIMO:
        return {"ok": False, "erro": f"Limite de {PEDIDOS_SALVOS_MAXIMO} modelos criados. Apague um para criar outro."}
    novo = await leitor.salvar_pedido(id_escritorio=id_escritorio, id_pedido=id_pedido, titulo=titulo, texto=texto,
                                      autor=_texto(corpo.get("nome_usuario"))[:80] or None)
    return {"ok": bool(novo), "id": novo, "pedidos": await leitor.pedidos(id_escritorio=id_escritorio)}


async def apagar_pedido(leitor: Leitor, corpo: dict[str, Any]) -> dict[str, Any]:
    id_escritorio = await _escritorio_liberado(leitor, corpo)
    id_pedido = _texto(corpo.get("id"))
    if not id_escritorio or not id_pedido:
        return {"ok": False}
    ok = await leitor.apagar_pedido(id_escritorio=id_escritorio, id_pedido=id_pedido)
    return {"ok": ok, "pedidos": await leitor.pedidos(id_escritorio=id_escritorio)}


async def _escritorio_liberado(leitor: Leitor, corpo: dict[str, Any]) -> str | None:
    id_conta, id_contato = _texto(corpo.get("id_da_conta")), _texto(corpo.get("id_do_contato"))
    if not id_conta or not id_contato:
        return None
    id_escritorio = await leitor.escritorio(id_conta=id_conta, id_contato=id_contato)
    if not id_escritorio or not await _plano_ok(leitor, id_escritorio=id_escritorio):
        return None
    return id_escritorio


async def _gravar_custo(leitor: Leitor, contexto: Contexto, chamadas: list[Chamada]) -> None:
    """Custo no saldo do escritório. Falha ao gravar não tira o resumo da equipe (fica no log)."""
    try:
        await leitor.gravar_chamadas(id_escritorio=contexto.id_escritorio, id_lead=contexto.id_lead, chamadas=chamadas)
    except Exception:  # noqa: BLE001
        log.exception("resumo: não gravou o custo de %d chamada(s)", len(chamadas))


async def _guardar(leitor: Leitor, *, contexto: Contexto, chamadas: list[Chamada], **dados: Any) -> str | None:
    """Histórico (migração 028): sem a tabela, ou com erro, o resumo sai do mesmo jeito."""
    try:
        return await leitor.gravar_resumo(
            id_escritorio=contexto.id_escritorio, id_contato=contexto.id_contato, id_lead=contexto.id_lead,
            modelo=next((c.modelo for c in chamadas if c.sucesso), chamadas[0].modelo if chamadas else None),
            tokens=sum((c.tokens_entrada or 0) + (c.tokens_saida or 0) + (c.tokens_cache or 0) for c in chamadas),
            custo_usd=sum(c.custo_usd or 0 for c in chamadas),
            duracao_ms=sum(c.duracao_ms or 0 for c in chamadas) or None, **dados)
    except Exception:  # noqa: BLE001
        log.exception("resumo: não guardou no histórico")
        return None


# ------------------------------------------------------------------ lead antigo: a conversa vem da Helena
# Dono, 16/12: o lead migrado do n8n não tem a conversa no nosso banco (milhares: no Cleyton, 2.613 dos 4.139 leads da
# IA), e o resumo saía "sem mensagens". Sem nada guardado, a conversa é lida da Helena (os atendimentos do contato no
# mesmo número do atendimento aberto). Só leitura: nada é gravado em agentesia_mensagens.
AUTOR_DA_HELENA = {"lead": "lead", "humano": "humano", "api": "ia"}
SESSOES_DA_HELENA = 6                 # os atendimentos mais recentes do contato
GUARDA_DA_HELENA_S = 180              # a tela abre (estado) e logo gera: uma leitura serve às duas
_LIDAS_DA_HELENA: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def mensagem_da_helena(item: dict[str, Any], id_sessao: str) -> dict[str, Any] | None:
    """Um item de chat/v1/session/{id}/message no formato de agentesia_mensagens (autor, tipo, texto...)."""
    evento = ler_webhook({"eventType": "MESSAGE_RECEIVED" if item.get("direction") == "FROM_HUB" else "MESSAGE_SENT",
                          "content": {**item, "sessionId": id_sessao}})
    autor = AUTOR_DA_HELENA.get(evento.classe)
    if not autor or not (evento.texto or evento.texto_extraido):
        return None
    return {"autor": autor, "tipo": evento.tipo, "texto": evento.texto, "texto_extraido": evento.texto_extraido,
            "enviada_em": evento.enviada_em, "id": item.get("id")}


async def conversa_da_helena(helena: Any, token: str, *, id_contato: str, id_atendimento: str | None) -> list[dict[str, Any]]:
    """As mensagens do contato na Helena, em ordem: os atendimentos no mesmo canal do aberto (sem atendimento: todos)."""
    sessoes = await helena.sessoes_do_contato(token=token, id_contato=id_contato)
    canal = next((s.get("channelId") for s in sessoes if s.get("id") == id_atendimento), None)
    escolhidas = [s for s in sessoes if not canal or s.get("channelId") == canal]
    escolhidas.sort(key=lambda s: str(s.get("createdAt") or s.get("startedAt") or ""), reverse=True)
    ids = [s["id"] for s in escolhidas[:SESSOES_DA_HELENA]]
    if id_atendimento and id_atendimento not in ids:
        ids.insert(0, id_atendimento)
    vistas: set[str] = set()
    mensagens: list[dict[str, Any]] = []
    for id_sessao in ids:
        for item in await helena.mensagens_da_sessao(token=token, id_sessao=id_sessao):
            if item.get("id") in vistas:
                continue
            vistas.add(item.get("id"))
            m = mensagem_da_helena(item, id_sessao)
            if m:
                mensagens.append(m)
    minimo = datetime.min.replace(tzinfo=timezone.utc)
    mensagens.sort(key=lambda m: m["enviada_em"] or minimo)
    return mensagens


async def completar_pela_helena(leitor: Leitor, helena: Any, contexto: Contexto, corpo: dict[str, Any]) -> None:
    """Sem mensagem guardada no banco, põe no contexto a conversa lida da Helena. Erro: fica como estava (sem mensagens)."""
    if contexto.mensagens or helena is None or not hasattr(helena, "sessoes_do_contato"):
        return
    id_contato, id_atendimento = _texto(corpo.get("id_do_contato")), _texto(corpo.get("id_do_atendimento")) or None
    chave = (id_contato, id_atendimento or "")
    guardada = _LIDAS_DA_HELENA.get(chave)
    if guardada and guardada[0] > time.monotonic():
        contexto.mensagens = list(guardada[1])
        return
    try:
        token = await leitor.token_helena(contexto.id_escritorio)
        if not token:
            return
        mensagens = await conversa_da_helena(helena, token, id_contato=id_contato, id_atendimento=id_atendimento)
    except Exception:  # noqa: BLE001
        log.exception("resumo: não leu a conversa da Helena (contato %s)", id_contato)
        return
    if len(_LIDAS_DA_HELENA) > 500:
        _LIDAS_DA_HELENA.clear()
    _LIDAS_DA_HELENA[chave] = (time.monotonic() + GUARDA_DA_HELENA_S, mensagens)
    contexto.mensagens = list(mensagens)
