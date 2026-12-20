"""Follow-up: configuração e agenda (funções puras, sem banco).

Configuração em agentesia_agentes.config["followup"], editável no painel:
    {
      "ativo": true,
      "horario": {"inicio": 8, "fim": 20, "dias": [0, 1, 2, 3, 4, 5]},     # seg=0 ... dom=6; fuso de Brasília
      "intervalo_minimo_min": 30,
      "etapas": ["sdr", "closer", ...],                                    # vazio = todas as de conversa
      "prompt": "tom e regras gerais da mensagem de retomada",
      "por_etapa": {"closer": "lembre dos honorários combinados"},
      "passos": [{"apos_horas": 1, "modo": "ia", "instrucao": "..."},     # modo: ia | texto | modelo
                 {"apos_horas": 24, "modo": "texto", "texto": "Oi {nome}! ..."}, ...],
      "modelo_oficial": {"id_modelo": "...", "nome": "..."},              # reserva geral do canal oficial (janela fechada)
      "oficial": {"por_etapa": {"sdr": [{"id": "...", "texto": "..."}]}},  # mensagens aprovadas escolhidas por etapa (rodízio)
      "desistir": {"ativo": true, "apos_horas": 24, "nota": "..."},
      "limites": {"max_toques_sem_resposta": 0, "oferecer_parar": true, "lead_parado_apos": 3},
      "decidir": true                                                      # o agente de follow-up decide antes (agente.py)
    }
Os tempos contam a partir da última resposta da IA (o momento em que o lead parou de responder).

Regras da OAB (Provimento 205/2021) e da Meta (docs/FOLLOWUP.md, seção 2):
- a cadência padrão tem no máximo 4 toques: 1 h, 24 h, 72 h e 7 dias (CADENCIA_PADRAO);
- "limites" só existe em quem ligou com o padrão novo (ativação ou "Ligar com o padrão" a partir de 25/11/2026):
  max_toques_sem_resposta = quem nunca respondeu à IA recebe no máximo isso (0 = a cadência inteira, padrão desde 19/12); oferecer_parar = o penúltimo toque leva
  FRASE_PARAR. Config sem "limites" (cadência já configurada antes) segue como estava;
- lead_parado_apos (padrão 3, 0 desliga, vale para todos): 24 h depois desse toque sem resposta o lead vira tarefa da
  equipe (nota "Lead parado: retomar contato" e evento lead_parado);
- pedido para parar ("pare", "não quero mais", "sair", "remover"...) na última mensagem do lead cancela os follow-ups
  dele (lead_pediu_para_parar), em qualquer config.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.notificacoes import fuso

# Cadência padrão (OAB/Meta, 25/11/2026): no máximo 4 toques. Vale para quem ativa a partir de agora; quem já tem
# "passos" gravados segue com os seus (a antiga, do GERAL - Follow Up Unificado, era CADENCIA_ANTIGA).
CADENCIA_PADRAO = (1, 24, 72, 168)
CADENCIA_ANTIGA = (1, 5, 24, 72, 168, 360, 720)
MAX_TOQUES_PADRAO = 4
LEAD_PARADO_APOS = 3                 # toque depois do qual o lead parado vira tarefa da equipe (todas as configs)
LEAD_PARADO_ESPERA_H = 24            # horas sem resposta depois desse toque
# 10/12 (dono, pedido da Coelho): sem a frase "Se preferir que eu não mande mais mensagens" (os advogados não gostam da
# saída oferecida). Pedido para parar dito pelo lead continua cancelando os follow-ups.
# 19/12 (dono): quem nunca respondeu segue a cadência inteira (0 = todas). Com 2, o lead era concluído por 24 h sem
# resposta (app/conclusao.py) sem nenhum follow-up agendado. O escritório ainda pode escolher um máximo na tela.
LIMITES_PADRAO = {"max_toques_sem_resposta": 0, "oferecer_parar": False, "lead_parado_apos": LEAD_PARADO_APOS}
FRASE_PARAR = "Se preferir que eu não mande mais mensagens, é só me avisar."
NOTA_LEAD_PARADO = "Lead parado: retomar contato"

PROMPT_PADRAO = """Você está retomando uma conversa de WhatsApp com uma pessoa que parou de responder.
- Escreva como a mesma atendente da conversa: curto, gentil, natural, sem pressão.
- Retome pelo último assunto (o que faltou responder ou decidir), sem repetir a última mensagem.
- Uma pergunta simples no fim, fácil de responder.
- Não prometa resultado, prazo ou valor. Não mande link. Não diga que é mensagem automática.
- Nas últimas tentativas, não se despeça nem diga que fica à disposição: retome com um motivo concreto para responder."""

INSTRUCAO_PASSO_PADRAO = {
    0: "Primeira retomada: lembre com leveza onde a conversa parou.",
    1: "Segunda retomada: pergunte se ficou alguma dúvida.",
    2: "Mostre que o caso dela importa e que dá para seguir quando ela puder.",
    3: "Seja breve: pergunte se ainda tem interesse em seguir.",
}

# Nunca recebem follow-up, nem listadas em config.etapas: o lead que ouviu que não tem direito não recebe "ainda tem
# interesse?" e quem já assinou não recebe cobrança de resposta (como ETAPAS_SEM_FOLLOW do Weaver).
# Varredura de 12/12 (dono: "pensando como especialista de vendas"): os 4 toques repetiam a mesma pergunta ou o genérico
# "ficou alguma dúvida?" (2º toque padrão), e os leads sumiam no SDR e depois do áudio de honorários. Cada toque agora
# tem um ângulo diferente por etapa (ideia guardada de 26/11). Sem valores do benefício (REGRAS_DA_MENSAGEM).
ANGULO_POR_ETAPA: dict[str, tuple[str, ...]] = {
    "sdr": (
        "Retome a pergunta que ficou sem resposta, com um motivo concreto e ligado ao caso (\"só falta isso para eu "
        "ver se você tem direito\").",
        "Tire o peso: são poucas perguntas e a análise não custa nada. Refaça a pergunta pendente de um jeito mais "
        "fácil (de sim ou não, ou com 2 opções).",
        "Lembre, com as palavras do roteiro e sem valores, o que muda na vida da pessoa se o benefício sair, e refaça "
        "a pergunta pendente.",
        "A pergunta mais fácil possível, de sim ou não, ligada ao caso.",
    ),
    "closer": (
        # 14/12 (Coelho): "Posso começar a sua ficha?" saía antes das vantagens e dos honorários. A pergunta de avanço
        # é só depois dos honorários; antes deles, a pergunta pendente do Closer (agente.ponto_da_retomada).
        "Retome o ponto exato em que parou (a explicação, os honorários ou a pergunta pendente). Se os honorários já "
        "foram apresentados, termine com uma pergunta de avanço fechada (\"Posso começar a sua ficha?\"); se não, com "
        "a pergunta pendente do roteiro. Nunca \"ficou alguma dúvida?\".",
        "Quebre a dúvida mais comum: só paga se o benefício for aprovado, nada antes. Termine com a pergunta pendente "
        "(depois dos honorários, a de avanço: para começar basta nome, CPF e endereço, sem documentos agora).",
        "Confiança e facilidade: é tudo por aqui, pelo celular, com a equipe do escritório cuidando do pedido. Termine "
        "com a pergunta pendente (depois dos honorários, a de avanço).",
        "Pergunta direta de sim ou não: a pergunta pendente do roteiro (depois dos honorários, começar a ficha agora).",
    ),
    "contratos": (
        "Retome o próximo dado que falta, dizendo que falta pouco para o contrato ficar pronto.",
        "Facilidade: são poucos dados e o contrato chega aqui para assinar pelo celular. Peça o próximo dado.",
        "Segurança: os dados são usados só para o contrato e o pedido. Peça o próximo dado.",
        "Pergunta direta pelo próximo dado que falta.",
    ),
    "assinatura": (
        "Pergunte com leveza se conseguiu abrir o link do contrato.",
        "Facilidade: a assinatura é pelo celular e leva 1 minuto; pergunte se ficou alguma dificuldade no link.",
        "Lembre que, com a assinatura, a equipe já começa a cuidar do pedido; pergunte se pode ajudar com o link.",
        "Pergunta direta: conseguiu assinar?",
    ),
}
ANGULO_POR_ETAPA["periododegraca"] = ANGULO_POR_ETAPA["sdr"]


def instrucao_padrao(passo: int, etapa: str | None = None) -> str:
    angulos = ANGULO_POR_ETAPA.get(etapa or "")
    if angulos:
        return angulos[min(passo, len(angulos) - 1)]
    return INSTRUCAO_PASSO_PADRAO.get(passo, "Retomada breve e gentil.")


ETAPAS_SEM_FOLLOWUP = frozenset({"desqualificado", "contrato_assinado"})

NOTA_DESISTENCIA = "Lead não respondeu aos follow-ups. A IA encerrou a conversa; a equipe pode retomar quando quiser."


@dataclass
class Passo:
    apos_horas: float
    modo: str = "ia"                     # ia | texto | modelo
    instrucao: str = ""
    texto: str = ""


@dataclass
class Config:
    ativo: bool = False
    inicio: int = 8
    fim: int = 20
    dias: tuple[int, ...] = (0, 1, 2, 3, 4, 5)
    intervalo_minimo_min: int = 30
    etapas: tuple[str, ...] = ()
    prompt: str = PROMPT_PADRAO
    por_etapa: dict[str, str] = field(default_factory=dict)
    passos: list[Passo] = field(default_factory=lambda: [Passo(h) for h in CADENCIA_PADRAO])
    modelo_oficial: dict[str, Any] = field(default_factory=dict)
    oficial_por_etapa: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    desistir_ativo: bool = False
    desistir_apos_horas: float = 24
    desistir_nota: str = NOTA_DESISTENCIA
    modelo: str | None = None            # modelo de IA do agente de follow-up (vazio = padrão do servidor)
    max_sem_resposta: int | None = None  # quem nunca respondeu à IA recebe no máximo isso (None = sem limite)
    oferecer_parar: bool = False         # penúltimo toque com FRASE_PARAR
    lead_parado_apos: int = LEAD_PARADO_APOS
    decidir: bool = True                 # o agente de follow-up decide (enviar, adiar, não enviar) antes de escrever

    @classmethod
    def de(cls, bruto: dict[str, Any] | None) -> "Config":
        b = bruto or {}
        horario = b.get("horario") or {}
        desistir = b.get("desistir") or {}
        limites = b.get("limites") if isinstance(b.get("limites"), dict) else {}
        passos = [Passo(float(p.get("apos_horas") or 1), str(p.get("modo") or "ia"), str(p.get("instrucao") or ""),
                        str(p.get("texto") or "")) for p in b.get("passos") or [] if isinstance(p, dict)]
        return cls(
            ativo=bool(b.get("ativo")), inicio=int(horario.get("inicio", 8)), fim=int(horario.get("fim", 20)),
            dias=tuple(int(d) for d in horario.get("dias", (0, 1, 2, 3, 4, 5))),
            intervalo_minimo_min=int(b.get("intervalo_minimo_min", 30)), etapas=tuple(b.get("etapas") or ()),
            prompt=str(b.get("prompt") or PROMPT_PADRAO), por_etapa=dict(b.get("por_etapa") or {}),
            passos=sorted(passos, key=lambda p: p.apos_horas) or [Passo(h) for h in CADENCIA_PADRAO],
            modelo_oficial=dict(b.get("modelo_oficial") or {}),
            oficial_por_etapa=_por_etapa_oficial((b.get("oficial") or {}).get("por_etapa") if isinstance(b.get("oficial"), dict) else None),
            desistir_ativo=bool(desistir.get("ativo")), desistir_apos_horas=float(desistir.get("apos_horas", 24)),
            desistir_nota=str(desistir.get("nota") or NOTA_DESISTENCIA),
            modelo=str(b.get("modelo") or "") or None,
            max_sem_resposta=int(limites["max_toques_sem_resposta"]) if limites.get("max_toques_sem_resposta") else None,
            oferecer_parar=bool(limites.get("oferecer_parar")),
            lead_parado_apos=int(limites.get("lead_parado_apos", LEAD_PARADO_APOS) or 0),
            decidir=b.get("decidir") is not False,
        )

    def total_de_toques(self, respondeu_a_ia: bool) -> int:
        """Quantos toques este lead pode receber: quem nunca respondeu à IA fica no limite (se a config tem)."""
        if not respondeu_a_ia and self.max_sem_resposta:
            return min(len(self.passos), self.max_sem_resposta)
        return len(self.passos)

    def leva_opcao_de_parar(self, passo: int, total: int) -> bool:
        """O penúltimo toque (do total deste lead) oferece parar. Com 1 toque só não há penúltimo."""
        return self.oferecer_parar and total >= 2 and passo == total - 2

    def vale_para(self, etapa: str | None, etapas_de_conversa: set[str]) -> bool:
        if not etapa or etapa in ETAPAS_SEM_FOLLOWUP:
            return False
        return etapa in self.etapas if self.etapas else etapa in etapas_de_conversa


MAX_MENSAGENS_POR_ETAPA = 30      # por número: 18/12, 5 números com 16 cada no SDR; o limite na soma apagava os últimos
JANELA_OFICIAL_H = 24                # depois disso, sem o lead escrever, o número oficial só aceita mensagem aprovada


def _por_etapa_oficial(bruto: Any) -> dict[str, list[dict[str, str]]]:
    """{"sdr": [{"id": "...", "texto": "..."}]} limpo: ids únicos, no máximo MAX_MENSAGENS_POR_ETAPA por
    etapa em cada número (as sem número contam juntas)."""
    if not isinstance(bruto, dict):
        return {}
    limpo: dict[str, list[dict[str, str]]] = {}
    for etapa, itens in bruto.items():
        vistos: set[str] = set()
        por_canal: dict[str, int] = {}
        lista = []
        for item in itens if isinstance(itens, list) else []:
            item = {"id": item} if isinstance(item, str) else item
            if not isinstance(item, dict) or not str(item.get("id") or "").strip():
                continue
            ident = str(item["id"]).strip()[:120]
            if ident in vistos:
                continue
            vistos.add(ident)
            saida = {"id": ident, "texto": str(item.get("texto") or "").strip()[:1024]}
            # 17/12 (agente com vários números): de qual número é a mensagem. Cada número oficial tem as suas; o envio só
            # usa as do número do lead. Sem canal (agente de um número só, config antiga): vale para o número do agente.
            for campo in ("canal", "numero"):
                if str(item.get(campo) or "").strip():
                    saida[campo] = str(item[campo]).strip()[:64]
            # 17/12 (dono, Sousa & Costa): para qual toque a mensagem foi escrita ("[SDR]_..._3dias" só no toque de 3 dias).
            try:
                if item.get("horas") not in (None, ""):
                    saida["horas"] = max(0.0, min(2000.0, float(item["horas"])))
            except (TypeError, ValueError):
                pass
            canal = saida.get("canal", "")
            por_canal[canal] = por_canal.get(canal, 0) + 1
            if por_canal[canal] <= MAX_MENSAGENS_POR_ETAPA:
                lista.append(saida)
        if lista:
            limpo[str(etapa)] = lista
    return limpo


NOMES_DO_PARAMETRO_NOME = {"nome", "name", "1", "primeiro_nome", "primeironome", "cliente", "lead"}


def parametros_do_modelo(declarados: list[str] | None, primeiro_nome: str) -> dict[str, str]:
    """Parâmetros para a mensagem aprovada: só os que ela declara. Sem parâmetro (o recomendado no guia do painel), vai
    só o templateId, como o n8n sempre fez. Parâmetro de nome ([NOME], {{1}}) recebe o primeiro nome do lead."""
    saida: dict[str, str] = {}
    for nome in declarados or []:
        if str(nome).strip().lower() in NOMES_DO_PARAMETRO_NOME and primeiro_nome:
            saida[str(nome)] = primeiro_nome
    return saida


_TEMPO_NO_NOME = re.compile(r"_(\d+)\s*(horas?|dias?)(?:_|$)", re.IGNORECASE)


def horas_do_nome(nome: str | None) -> float | None:
    """Tempo do toque escrito no nome do modelo da Meta ("[SDR]_Mensagem01_3dias_Lawchat" = 72 h). None sem tempo."""
    achado = _TEMPO_NO_NOME.search(str(nome or ""))
    if not achado:
        return None
    n = float(achado.group(1))
    return n * 24 if achado.group(2).lower().startswith("dia") else n


def do_toque(candidatos: list[dict[str, Any]], horas: float | None) -> list[dict[str, Any]]:
    """Mensagens escritas para o tempo deste toque (17/12, Sousa & Costa: "Já passou um mês..." não pode sair no toque
    de 3 dias). Fica o grupo de "horas" mais perto das horas do toque; as sem "horas" servem para qualquer toque e só
    entram quando nenhuma tem tempo marcado. Sem horas do toque: todas."""
    com_tempo = [c for c in candidatos if c.get("horas") is not None]
    if horas is None or not com_tempo:
        return candidatos
    alvo = min({float(c["horas"]) for c in com_tempo}, key=lambda h: (abs(h - horas), h))
    return [c for c in com_tempo if float(c["horas"]) == alvo]


def escolher_modelo(candidatos: list[dict[str, str]], ja_recebidos: set[str], aprovados: set[str] | None,
                    semente: str = "") -> dict[str, str] | None:
    """Rodízio das mensagens aprovadas (docs/API_OFICIAL.md, 5.2): tira as que não estão aprovadas (quando a lista de
    aprovados é conhecida) e as que este lead já recebeu; entre as que sobram, sorteia pela semente (lead + passo), para
    espalhar o volume entre os modelos. Sem nenhuma, None."""
    livres = [c for c in candidatos if (aprovados is None or c["id"] in aprovados) and c["id"] not in ja_recebidos]
    if not livres:
        return None
    indice = int(hashlib.sha256(semente.encode()).hexdigest()[:8], 16) % len(livres) if semente else 0
    return livres[indice]


def _limites(bruto: Any) -> dict[str, Any] | None:
    if not isinstance(bruto, dict):
        return None
    try:
        return {"max_toques_sem_resposta": max(0, min(12, int(bruto.get("max_toques_sem_resposta") or 0))),
                "oferecer_parar": bool(bruto.get("oferecer_parar")),
                "lead_parado_apos": max(0, min(12, int(bruto.get("lead_parado_apos", LEAD_PARADO_APOS) or 0)))}
    except (TypeError, ValueError):
        raise ErroConfig("Limites do follow-up inválidos.") from None


class ErroConfig(ValueError):
    """Erro de uso na configuração do follow-up, com a mensagem pronta para a tela."""


# Promessa, urgência falsa e valor na retomada (AA P01, Autismo P26, conversas reais de 01/2026: "garanta seu
# retroativo", "o dinheiro fica com o governo", "cada dia que passa você perde"). Sem acento e em minúsculas; a primeira
# que aparecer é a citada no erro. Vale para o texto fixo de passo, o prompt e o por_etapa (ao salvar) e para a
# mensagem que a IA do follow-up escreve (servico._textos troca pelo texto de reserva).
TERMOS_PROIBIDOS = ("brecha", "garanti", "menos retroativo", "dinheiro fica com o governo", "prejudicado em silencio",
                    "cada dia que passa", "perder o que e seu", "perder parte", "provavelmente tem direito",
                    "retroativo", "vitalicio", "agenda cheia", "liberei", "r$", "%")


def termo_proibido(texto: str | None) -> str | None:
    """O primeiro termo de TERMOS_PROIBIDOS que aparece no texto (sem acento e sem caixa), ou None."""
    t = _sem_acento(texto or "")
    return next((termo for termo in TERMOS_PROIBIDOS if termo in t), None)


def _sem_termo_proibido(texto: str, onde: str) -> None:
    if termo := termo_proibido(texto):
        raise ErroConfig(f"{onde} tem \"{termo}\": a retomada não pode prometer, apressar nem falar de valor "
                         "(regras da OAB). Tire esse trecho.")


def validar(bruto: dict[str, Any], anterior: dict[str, Any] | None = None) -> dict[str, Any]:
    """Limpa a configuração vinda do painel. Erro de uso vira ValueError com mensagem para a tela (em português, também
    para número torto: "abc" no horário, passo que não é objeto...).

    "limites" (regras da OAB e da Meta) fica como veio; se não veio, fica o da config `anterior` (a tela de edição que
    não conhece o campo não apaga os limites de quem ligou com o padrão novo)."""
    if not isinstance(bruto, dict):
        raise ErroConfig("Configuração do follow-up inválida.")
    try:
        return _validar(bruto, anterior)
    except ErroConfig:
        raise
    except (TypeError, ValueError, AttributeError):
        raise ErroConfig("Configuração do follow-up inválida: confira o horário, o intervalo e o tempo de cada "
                         "tentativa (só números).") from None


def _validar(bruto: dict[str, Any], anterior: dict[str, Any] | None = None) -> dict[str, Any]:
    """validar sem a tradução dos erros de número (ver validar)."""
    horario = bruto.get("horario") or {}
    inicio, fim = int(horario.get("inicio", 8)), int(horario.get("fim", 20))
    if not (0 <= inicio < fim <= 24):
        raise ErroConfig("Horário inválido: o início tem de ser antes do fim (0 a 24 h).")
    dias = sorted({int(d) for d in horario.get("dias", [0, 1, 2, 3, 4, 5]) if 0 <= int(d) <= 6})
    if not dias:
        raise ErroConfig("Escolha pelo menos um dia da semana.")
    passos = []
    for p in bruto.get("passos") or []:
        horas = float(p.get("apos_horas") or 0)
        if not 10 / 60 - 1e-9 <= horas <= 24 * 90:
            raise ErroConfig("Cada passo precisa de um tempo entre 10 minutos e 90 dias.")
        modo = p.get("modo") if p.get("modo") in ("ia", "texto", "modelo") else "ia"
        texto = str(p.get("texto") or "").strip()[:1000]
        if modo == "texto" and not texto:
            raise ErroConfig("Passo com texto fixo precisa do texto.")
        _sem_termo_proibido(texto, "O texto fixo do passo")
        passos.append({"apos_horas": horas, "modo": modo, "instrucao": str(p.get("instrucao") or "").strip()[:1500], "texto": texto})
    if len(passos) > 12:
        raise ErroConfig("No máximo 12 passos de follow-up.")
    horas = [p["apos_horas"] for p in passos]
    if len(set(horas)) != len(horas):
        raise ErroConfig("Dois passos com o mesmo tempo: ajuste a cadência.")
    _sem_termo_proibido(str(bruto.get("prompt") or ""), "O prompt do follow-up")
    for etapa, texto in (bruto.get("por_etapa") or {}).items():
        _sem_termo_proibido(str(texto or ""), f"O follow-up da etapa {etapa}")
    desistir = bruto.get("desistir") or {}
    limites = _limites(bruto["limites"] if "limites" in bruto else (anterior or {}).get("limites"))
    limpo = {
        "ativo": bool(bruto.get("ativo")), "horario": {"inicio": inicio, "fim": fim, "dias": dias},
        "intervalo_minimo_min": max(5, min(1440, int(bruto.get("intervalo_minimo_min", 30)))),
        "etapas": [str(e) for e in bruto.get("etapas") or []],
        "prompt": str(bruto.get("prompt") or "").strip()[:4000] or PROMPT_PADRAO,
        "por_etapa": {str(k): str(v).strip()[:1500] for k, v in (bruto.get("por_etapa") or {}).items() if str(v).strip()},
        "passos": sorted(passos, key=lambda p: p["apos_horas"]) or [{"apos_horas": h, "modo": "ia", "instrucao": "", "texto": ""} for h in CADENCIA_PADRAO],
        "modelo_oficial": {k: str(v) for k, v in (bruto.get("modelo_oficial") or {}).items() if k in ("id_modelo", "nome") and v},
        "oficial": {"por_etapa": _por_etapa_oficial(_oficial_bruto(bruto, anterior).get("por_etapa"))},
        "modelo": str(bruto.get("modelo") or "").strip()[:60] or None,
        "desistir": {"ativo": bool(desistir.get("ativo")), "apos_horas": max(1.0, float(desistir.get("apos_horas", 24))),
                     "nota": str(desistir.get("nota") or "").strip()[:500] or NOTA_DESISTENCIA},
    }
    if limites is not None:
        limpo["limites"] = limites
    # O agente de follow-up decide por padrão; só sai se alguém desligar ("decidir": false). A tela que não conhece o
    # campo guarda o que a config anterior tinha.
    decidir = bruto["decidir"] if "decidir" in bruto else (anterior or {}).get("decidir", True)
    if decidir is False:
        limpo["decidir"] = False
    return limpo


def _oficial_bruto(bruto: dict[str, Any], anterior: dict[str, Any] | None) -> dict[str, Any]:
    """O bloco "oficial" que veio; se não veio, o da config anterior (tela que não conhece o campo não apaga a escolha)."""
    valor = bruto["oficial"] if "oficial" in bruto else (anterior or {}).get("oficial")
    return valor if isinstance(valor, dict) else {}


HORAS_OUTRO_DIA = 20            # pausa pedida a partir disto é "outro dia" (amanhã = 20 h)


def passo_de_outro_dia(config: Config) -> int:
    """O toque de 24 h da cadência (há contas com 20 h): é ele que sai quando o lead pediu para falar outro dia. Sem um
    assim, o último."""
    return next((i for i, p in enumerate(config.passos) if p.apos_horas >= HORAS_OUTRO_DIA), max(0, len(config.passos) - 1))


def ajustar_ao_horario(momento: datetime, config: Config, semente: str = "") -> datetime:
    """Leva o horário para dentro do expediente. Fora dele, vai para a próxima abertura com alguns minutos de
    espalhamento (pela semente), para não mandar tudo no mesmo segundo."""
    local = fuso()
    atual = momento.astimezone(local)
    for _ in range(15):
        dentro_do_dia = atual.weekday() in config.dias
        if dentro_do_dia and config.inicio <= atual.hour < config.fim:
            return atual
        if dentro_do_dia and atual.hour < config.inicio:
            abertura = atual.replace(hour=config.inicio, minute=0, second=0, microsecond=0)
        else:
            abertura = (atual + timedelta(days=1)).replace(hour=config.inicio, minute=0, second=0, microsecond=0)
            if abertura.weekday() not in config.dias:
                atual = abertura
                continue
        espalhar = int(hashlib.sha256(semente.encode()).hexdigest()[:6], 16) % 40 if semente else 0
        atual = abertura + timedelta(minutes=espalhar)
        if atual.weekday() in config.dias and config.inicio <= atual.hour < config.fim:
            return atual
    return atual


def horario_do_passo(base: datetime, passo: int, config: Config, semente: str = "", *, oficial: bool = False,
                     minimo: datetime | None = None) -> datetime | None:
    """Quando sai o passo (0, 1, ...). None se acabaram os passos. `oficial`: número da API oficial (ver
    antes_da_janela_fechar); `minimo`: não sai antes disso."""
    if passo >= len(config.passos):
        return None
    bruto = base + timedelta(hours=config.passos[passo].apos_horas)
    quando = ajustar_ao_horario(bruto, config, f"{semente}:{passo}")
    return antes_da_janela_fechar(base, bruto, quando, config, minimo) if oficial else quando


MARGEM_JANELA_MIN = 30          # folga antes das 24 h (a janela conta da última fala do lead, um pouco antes da IA)


def no_horario(momento: datetime, config: Config) -> bool:
    local = momento.astimezone(fuso())
    return local.weekday() in config.dias and config.inicio <= local.hour < config.fim


def antes_da_janela_fechar(base: datetime, bruto: datetime, quando: datetime, config: Config,
                           minimo: datetime | None = None) -> datetime:
    """Número oficial (dono, 13/12): o toque que cairia dentro das 24 h, mas que o horário do escritório empurraria para
    depois delas (e aí sairia como mensagem aprovada, paga e contando no limite de marketing), é puxado para o último
    horário permitido antes da janela fechar. Sem horário permitido entre a última fala e o fim da janela, fica como estava."""
    limite = base + timedelta(hours=JANELA_OFICIAL_H) - timedelta(minutes=MARGEM_JANELA_MIN)
    if bruto > limite or quando <= limite:
        return quando
    piso = max(minimo or base, base + timedelta(hours=1))
    candidato = limite.replace(second=0, microsecond=0)
    while candidato > piso:
        if no_horario(candidato, config):
            return candidato
        candidato -= timedelta(minutes=15)
    return quando


def preencher(texto: str, *, nome: str | None) -> str:
    primeiro = (nome or "").strip().split(" ")[0] if nome else ""
    return texto.replace("{nome}", primeiro).replace("  ", " ").replace(" !", "!").replace(" ,", ",").strip()


def com_opcao_de_parar(textos: list[str]) -> list[str]:
    """Põe FRASE_PARAR no fim da última mensagem (se a IA já não ofereceu parar com outras palavras)."""
    if not textos:
        return [FRASE_PARAR]
    if any(re.search(r"nao (te |lhe |vou )?(mande|mandar|mando|envie|enviar|envio|incomode|incomodar|incomodo) mais", _sem_acento(t)) for t in textos):
        return list(textos)
    return [*textos[:-1], textos[-1].rstrip() + "\n\n" + FRASE_PARAR]


# ------------------------------------------------------------------ pedido para parar
def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")


# Sem acento e em minúsculas. Errar para o lado de parar é o seguro: só cancela o lembrete (a IA segue respondendo).
_SO_A_PALAVRA = re.compile(r"^\W*(pare|parem|para|parar|chega|sair|remover|remova|remove|stop|descadastrar)\W*$")
_PEDIDOS_DE_PARAR = [re.compile(p) for p in (
    r"\bparem?\b(?! de (pensar|ver|falar com|trabalhar|doer))",
    r"\bpode parar\b",
    r"\bpar(a|e|ar|em) de (me )?(mandar|enviar|chamar|ligar|mandando|enviando|chamando|incomodar)",
    r"\bnao (me )?(mande|mandem|envie|enviem|manda|mandar|enviar) mais\b",
    r"\bnao quero (mais|receber)\b",
    r"\bquero sair\b",
    r"\b(sair|saia|saiam) (da|dessa|desta) lista\b",
    r"\b(tira|tire|tirar|remove|remova|remover|exclui|exclua|excluir)\b.{0,25}\b(lista|numero|contato|cadastro|daqui)\b",
    r"\bdescadastr",
    r"\bnao (me )?(incomode|incomodem|perturbe|perturbem)\b",
    # BPC P18 / Autismo P38 (conversas reais): recusa, engano e "não preciso mais" seguiam recebendo lembrete.
    r"\bpode cancelar\b",
    r"^\W*cancel(a|e|ar)\W*$",
    r"\bnao tenho (mais )?interesse\b",
    r"\b(apertei|cliquei|mandei) (errado|sem querer)\b",
    r"\bfoi engano\b",
    r"\bnao (preciso|precisa|to precisando|estou precisando)( de)? (nada|ajuda|mais)\b",
    r"entraram no meu whats",
)]


def pediu_para_parar(texto: str | None) -> bool:
    """O lead pediu para não receber mais mensagens? ("pare", "não quero mais", "sair", "remover meu número"...)"""
    t = _sem_acento(texto or "").strip()
    if not t:
        return False
    return bool(_SO_A_PALAVRA.match(t) or any(p.search(t) for p in _PEDIDOS_DE_PARAR))
