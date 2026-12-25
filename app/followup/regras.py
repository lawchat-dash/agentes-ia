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
      "limites": {"max_toques_sem_resposta": 0, "oferecer_parar": true, "lead_parado_apos": 4},
      "decidir": true                                                      # o agente de follow-up decide antes (agente.py)
    }
Os tempos contam a partir da última resposta da IA (o momento em que o lead parou de responder).

Regras da OAB (Provimento 205/2021) e da Meta (docs/FOLLOWUP.md, seção 2):
- a cadência padrão tem no máximo 5 toques: 1 h, 5 h, 24 h, 72 h e 7 dias (CADENCIA_PADRAO; o de 5 h é do dono, 20/12);
- "limites" só existe em quem ligou com o padrão novo (ativação ou "Ligar com o padrão" a partir de 25/11/2026):
  max_toques_sem_resposta = quem nunca respondeu à IA recebe no máximo isso (0 = a cadência inteira, padrão desde 19/12); oferecer_parar = o penúltimo toque leva
  FRASE_PARAR. Config sem "limites" (cadência já configurada antes) segue como estava;
- lead_parado_apos (padrão 4, 0 desliga, vale para todos): 24 h depois desse toque sem resposta o lead vira tarefa da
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

# Cadência padrão (OAB/Meta, 25/11/2026): poucos toques. 20/12 (dono): entra o de 5 h, com urgência, para todos. Vale para quem ativa a partir de agora; quem já tem
# "passos" gravados segue com os seus (a antiga, do GERAL - Follow Up Unificado, era CADENCIA_ANTIGA).
CADENCIA_PADRAO = (1, 5, 24, 72, 168)
CADENCIA_ANTIGA = (1, 5, 24, 72, 168, 360, 720)
MAX_TOQUES_PADRAO = 5
LEAD_PARADO_APOS = 4                 # toque depois do qual o lead parado vira tarefa da equipe (todas as configs)
LEAD_PARADO_ESPERA_H = 24            # horas sem resposta depois desse toque
# 10/12 (dono, pedido da Coelho): sem a frase "Se preferir que eu não mande mais mensagens" (os advogados não gostam da
# saída oferecida). Pedido para parar dito pelo lead continua cancelando os follow-ups.
# 19/12 (dono): quem nunca respondeu segue a cadência inteira (0 = todas). Com 2, o lead era concluído por 24 h sem
# resposta (app/conclusao.py) sem nenhum follow-up agendado. O escritório ainda pode escolher um máximo na tela.
LIMITES_PADRAO = {"max_toques_sem_resposta": 0, "oferecer_parar": False, "lead_parado_apos": LEAD_PARADO_APOS}
FRASE_PARAR = "Se preferir que eu não mande mais mensagens, é só me avisar."
NOTA_LEAD_PARADO = "Lead parado: retomar contato"

# O geral, igual para todos os produtos. O que muda a cada toque (a abordagem, o que pode ser dito) vem de estrategia.py; o
# que muda por benefício e etapa (por que a pessoa trava, como facilitar cada pergunta) vem do produto (por_etapa).
PROMPT_PADRAO = """Você traz de volta uma pessoa que parou de responder no WhatsApp.
- Cada pessoa é um caso: leia a conversa inteira e descubra por que ELA parou antes de escrever.
- Cada contato tem uma ideia nova. Se ela não respondeu a pergunta da primeira vez, pedir de novo não adianta: mude o motivo, o ângulo e o jeito de perguntar.
- Fale da vida dela, não do nosso processo: o que ela contou, o que pode mudar, o que está travando.
- Seja gentil e firme, como uma atendente que se importa e sabe o que está fazendo.
- Deixe a resposta muito fácil: uma palavra, sim ou não, ou um áudio."""

# O texto do passo quando o painel precisa de um (a estratégia de verdade é por tempo: estrategia.PLANO).
INSTRUCAO_PASSO_PADRAO = {
    0: "Retoma a pergunta que ficou parada, mais simples e com o motivo dela.",
    1: "Tira o que atrapalhou a resposta ou dá um motivo verdadeiro para não deixar para depois.",
    2: "Mostra o que muda na vida da pessoa se o benefício for aprovado.",
    3: "Passa confiança e convida a decidir agora.",
}


def instrucao_padrao(passo: int, etapa: str | None = None) -> str:
    return INSTRUCAO_PASSO_PADRAO.get(passo, INSTRUCAO_PASSO_PADRAO[3])


# Nunca recebem follow-up, nem listadas em config.etapas: o lead que ouviu que não tem direito não recebe "ainda tem
# interesse?" e quem já assinou não recebe cobrança de resposta (como ETAPAS_SEM_FOLLOW do Weaver).
ETAPAS_SEM_FOLLOWUP = frozenset({"desqualificado", "contrato_assinado"})

NOTA_DESISTENCIA = "Lead não respondeu aos follow-ups. A IA encerrou a conversa; a equipe pode retomar quando quiser."


@dataclass
class Passo:
    apos_horas: float
    modo: str = "ia"                     # ia | texto | modelo
    instrucao: str = ""
    texto: str = ""
    abordagem: str = ""                  # código de estrategia.ABORDAGENS escolhido na tela ("" = automática)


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
                        str(p.get("texto") or ""), str(p.get("abordagem") or "")) for p in b.get("passos") or [] if isinstance(p, dict)]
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


# 20/12: com 1.500, o prompt do BPC Idoso ia para a IA cortado no meio da frase.
MAX_PROMPT_DA_ETAPA = 3000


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


_E_UMA_PROIBICAO = re.compile(r"\b(?:nunca|nao|jamais|proibid[oa]s?|evite|evitar|sem|nada de|nem)\b")


def termo_proibido_no_prompt(texto: str | None) -> str | None:
    """O mesmo para um PROMPT: a linha que proíbe ("nunca garanta resultado") pode citar o termo. 20/12: por causa dela, os
    prompts de follow-up do BPC inteiro eram descartados na ativação, calados (Elson, Karina, Frederico, Fernando)."""
    for linha in re.split(r"[\n.;]", str(texto or "")):
        if (termo := termo_proibido(linha)) and not _E_UMA_PROIBICAO.search(_sem_acento(linha)):
            return termo
    return None


def _sem_termo_proibido(texto: str, onde: str, *, prompt: bool = False) -> None:
    if termo := (termo_proibido_no_prompt if prompt else termo_proibido)(texto):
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
        novo = {"apos_horas": horas, "modo": modo, "instrucao": str(p.get("instrucao") or "").strip()[:1500], "texto": texto}
        if p.get("abordagem"):
            from app.followup import estrategia
            if p["abordagem"] not in estrategia.ABORDAGENS:
                raise ErroConfig("Abordagem de follow-up desconhecida.")
            novo["abordagem"] = str(p["abordagem"])
        passos.append(novo)
    if len(passos) > 12:
        raise ErroConfig("No máximo 12 passos de follow-up.")
    horas = [p["apos_horas"] for p in passos]
    if len(set(horas)) != len(horas):
        raise ErroConfig("Dois passos com o mesmo tempo: ajuste a cadência.")
    _sem_termo_proibido(str(bruto.get("prompt") or ""), "O prompt do follow-up", prompt=True)
    for etapa, texto in (bruto.get("por_etapa") or {}).items():
        _sem_termo_proibido(str(texto or ""), f"O follow-up da etapa {etapa}", prompt=True)
    desistir = bruto.get("desistir") or {}
    limites = _limites(bruto["limites"] if "limites" in bruto else (anterior or {}).get("limites"))
    limpo = {
        "ativo": bool(bruto.get("ativo")), "horario": {"inicio": inicio, "fim": fim, "dias": dias},
        "intervalo_minimo_min": max(5, min(1440, int(bruto.get("intervalo_minimo_min", 30)))),
        "etapas": [str(e) for e in bruto.get("etapas") or []],
        "prompt": str(bruto.get("prompt") or "").strip()[:4000] or PROMPT_PADRAO,
        "por_etapa": {str(k): str(v).strip()[:MAX_PROMPT_DA_ETAPA] for k, v in (bruto.get("por_etapa") or {}).items() if str(v).strip()},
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
                     minimo: datetime | None = None, fala_do_lead: datetime | None = None) -> datetime | None:
    """Quando sai o passo (0, 1, ...). None se acabaram os passos. `oficial`: número da API oficial (ver
    antes_da_janela_fechar); `minimo`: não sai antes disso; `fala_do_lead`: de quando conta a janela de 24 h."""
    if passo >= len(config.passos):
        return None
    bruto = base + timedelta(hours=config.passos[passo].apos_horas)
    quando = ajustar_ao_horario(bruto, config, f"{semente}:{passo}")
    return antes_da_janela_fechar(base, bruto, quando, config, minimo, fala_do_lead) if oficial else quando


MARGEM_JANELA_MIN = 60          # folga antes das 24 h (a janela conta da última fala do lead, um pouco antes da IA)


def no_horario(momento: datetime, config: Config) -> bool:
    local = momento.astimezone(fuso())
    return local.weekday() in config.dias and config.inicio <= local.hour < config.fim


def antes_da_janela_fechar(base: datetime, bruto: datetime, quando: datetime, config: Config,
                           minimo: datetime | None = None, fala_do_lead: datetime | None = None) -> datetime:
    """Número oficial (dono, 13/12): o toque que cairia dentro das 24 h, mas que o horário do escritório empurraria para
    depois delas (e aí sairia como mensagem aprovada, paga e contando no limite de marketing), é puxado para o último
    horário permitido antes da janela fechar. Sem horário permitido entre a última fala e o fim da janela, fica como estava."""
    limite = fim_da_janela(min(base, fala_do_lead) if fala_do_lead else base)
    if bruto > base + timedelta(hours=JANELA_OFICIAL_H) or quando <= limite:
        return quando
    return ultima_vaga(limite, config, max(minimo or base, base + timedelta(hours=1))) or quando


def fim_da_janela(fala_do_lead: datetime) -> datetime:
    """Até quando o número oficial aceita texto escrito pela IA (24 h da última fala do lead, com folga)."""
    return fala_do_lead + timedelta(hours=JANELA_OFICIAL_H) - timedelta(minutes=MARGEM_JANELA_MIN)


def ultima_vaga(limite: datetime, config: Config, piso: datetime) -> datetime | None:
    """O último horário permitido pelo escritório antes do limite e depois do piso."""
    candidato = limite.replace(second=0, microsecond=0)
    while candidato > piso:
        if no_horario(candidato, config):
            return candidato
        candidato -= timedelta(minutes=15)
    return None


ESPACO_NA_JANELA_H = 6           # entre um toque e o último da janela
JANELA_FECHANDO_H = 12           # faltando menos que isso, o toque do meio da cadência dá lugar ao último da janela


def toque_da_janela(config: Config) -> int | None:
    """O toque de 22 h do número oficial: o último que a IA ainda escreve antes da janela de 24 h fechar."""
    return next((i for i in range(len(config.passos) - 1, -1, -1) if 12 < config.passos[i].apos_horas <= JANELA_OFICIAL_H), None)


def toque_antes_de_fechar(config: Config, seguinte: int, fala_do_lead: datetime | None, agora: datetime) -> tuple[int, datetime] | None:
    """Número oficial, dono 20/12 ("aproveitar ao máximo a janela de 24 horas"): quem parou à noite recebe o 1º toque às
    8 h, e o de 22 h caía na manhã seguinte, com a janela fechada (saía mensagem aprovada ou nada). Se a janela fecha
    antes, o toque de 22 h sai no último horário permitido do mesmo dia, pulando o do meio (para não ir a 3 toques num
    dia). None = a cadência normal já cabe."""
    ultimo = toque_da_janela(config)
    if ultimo is None or fala_do_lead is None or seguinte > ultimo:
        return None
    vaga = ultima_vaga(fim_da_janela(fala_do_lead), config, agora + timedelta(hours=ESPACO_NA_JANELA_H))
    if vaga is None:
        return None
    if seguinte == ultimo:
        # O horário da cadência (22 h da última resposta da IA), se ainda cabe; senão, a vaga.
        normal = ajustar_ao_horario(fala_do_lead + timedelta(hours=min(22, config.passos[ultimo].apos_horas)), config)
        return ultimo, max(agora + timedelta(hours=ESPACO_NA_JANELA_H), normal) if normal <= vaga else vaga
    # O do meio só fica se couber com folga antes do último.
    meio = max(ajustar_ao_horario(fala_do_lead + timedelta(hours=config.passos[seguinte].apos_horas), config), agora)
    return (ultimo, vaga) if vaga - agora < timedelta(hours=JANELA_FECHANDO_H) or vaga - meio < timedelta(hours=ESPACO_NA_JANELA_H) else None


def pula_o_do_meio(config: Config, seguinte: int, quando: datetime, fala_do_lead: datetime | None) -> int | None:
    """Número oficial, 20/12: o toque do meio (5 h) só vale se a IA ainda escreve o de 22 h depois dele, com folga e dentro
    da janela. Senão seriam duas mensagens aprovadas (pagas) no mesmo dia, ou o de 22 h perderia a janela. Devolve o número
    do toque de 22 h, para onde pular; None = o do meio fica."""
    ultimo = toque_da_janela(config)
    if ultimo is None or fala_do_lead is None or seguinte >= ultimo:
        return None
    cabe = ultima_vaga(fim_da_janela(fala_do_lead), config, quando + timedelta(hours=ESPACO_NA_JANELA_H))
    return ultimo if cabe is None else None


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
    r"\b(tira|tire|tirar|remove|remova|remover|exclui|exclua|excluir|apaga|apague|apagar)\b.{0,25}\b(lista|numero|contato|cadastro|daqui)\b",
    r"\bdescadastr",
    r"\bme deix\w+ em paz\b",
    r"^\W*(?:(?:so|por favor)\W*)?(?:me|mi) deix[ae]\W*$",          # 25/12: "Só mi deixa"
    r"\bnao ativ(?:e|em|a) mais\b",
    r"\bnao (me )?(incomode|incomodem|perturbe|perturbem)\b",
    # BPC P18 / Autismo P38 (conversas reais): recusa, engano e "não preciso mais" seguiam recebendo lembrete.
    r"\bpode cancelar\b",
    r"^\W*cancel(a|e|ar)\W*$",
    r"\bnao tenho (mais )?interesse\b",
    r"\b(apertei|cliquei|mandei) (errado|sem querer)\b",
    r"\bfoi engano\b",
    r"\bnao (preciso|precisa|to precisando|estou precisando)( de)? (nada|ajuda|mais)\b",
    r"entraram no meu whats",
    # 24/12 (Elson 0ec48498): "não ligue mais pra mim, não, eu tenho meu advogado já". Trocar a ligação por mensagem não é parar.
    r"\bnao (me )?lig(ue|uem) mais\b(?!.*\b(mensage|msg|escrev|whats|zap|por aqui|texto|audio))",
)]


# 20/12 (Sousa & Costa 6d9055fb): "Por favor não me incômoda no meu final de semana" foi lido como parar de vez e o lead, que
# tinha marcado segunda-feira, foi encerrado. Sossego por um período é adiamento; com "mais", "nunca", "não quero", é parar.
_PERIODO_DE_SOSSEGO = r"(?:(?:fim|final|finais) de semana|hoje|sabado|domingo|feriado)\b(?! (?:em dia|passad))"
# Só pedido: "a dor não me incomoda hoje", "o INSS não me liga hoje" e "não me manda áudio hoje, escreve" são relato ou troca
# de meio. Por isso o que vem antes, no meio e depois da frase só pode ser palavra de pedido, nunca um sujeito ou um item.
_PERIODO_COM_MEU = r"(?:(?:no|na|nesse|neste|nesses|nestes|esse|este|meus?|nos|de|do|aos) ){0,3}" + _PERIODO_DE_SOSSEGO
_ANTES_DO_PEDIDO = re.compile(
    rf"^\W*(?:(?:{_PERIODO_COM_MEU}|por (?:favor|gentileza)|fa(?:z|ca) (?:o |um )?favor|favor|pfv?|voces?|vcs?|gente|moc[oa]|senhora?|"
    r"amig[oa]|doutora?|dra?|ola|oi|olha|ok|ta|bom|bem|dia|tarde|noite|entao|mas|e|so|agora|ja|eu|peco|pedi|que|"
    r"(?:estou|to|tou) (?:trabalhando|descansando|ocupad[oa]|viajando|de folga|(?:n[oa] |em )(?:meu |minha )?(?:trabalho|"
    r"servico|casa|igreja)|com (?:a |minha |meus )?(?:familia|filhos)))\b\W*)*$")
_MIUDEZA = r"(?:mensage\w*|msgs?|nada|por|favor|pfv?|aqui|agora|ok|ta|bom|viu|moc[oa]|nem|e|ate|durante|pra|para)"
_VERBO_DE_CHAMAR = (r"(?:me|mim) (?:cham(?:a|e|em|ar|ando)|mand(?:a|e|em|ar|ando)|envi(?:a|e|em|ar|ando)|lig(?:a|ue|uem|ar|ando)|"
                    r"escrev(?:a|e|am|er|endo))|(?:mand|envi)(?:a|e|em|ar) (?:mensage\w*|msg)")
_NAO_ME_CHAME = (rf"\bnao (?:(?:(?P<%s>precisa|e pra|vem|fica|fique) )?(?:(?:me|mim|eu) (?:incomod|perturb)(?:a|e|em|ar|ando)|"
                 rf"{_VERBO_DE_CHAMAR}))\b")
_SOSSEGO = re.compile(rf"{_NAO_ME_CHAME % 'aux1'} (?:{_MIUDEZA} )*(?P<depois_inteiro>{_PERIODO_COM_MEU})|"
                      rf"(?P<antes>{_PERIODO_COM_MEU})\W+(?:(?:eu|voces?|vcs?|por|favor) )*{_NAO_ME_CHAME % 'aux2'}"
                      rf"(?= *(?:$|[.!?]|(?:{_MIUDEZA}|me|estou|to|tou|que|so|eu|pois|porque)\b))")
# "Não me incomoda hoje", sozinho, também responde a "ainda sente dor?": precisa de uma marca de pedido.
_PEDE_MESMO = re.compile(r"\bfavor\b|\bpfv?\b|\bgentileza\b|\b(?:voces?|vcs?)\b|\bn(?:o|os) meus? |\bnao (?:precisa|e pra|vem|fica|fique)\b")
_INTENSIDADE = re.compile(r"\b(?:tanto|muito|nada|quando|como antes|igual)\b")
_SEGUE_POR_TEXTO = re.compile(r"\bescrev\w*|\bescrito\b|\bpor (?:aqui|mensagem|texto|whats\w*|zap)\b|\baudio\b|"
                              r"\bpode (?:falar|perguntar|continuar|seguir)\b|\b(?:manda|mande|mandar) (?:mensage\w*|msg|texto|aqui)\b")
_PARAR_DE_VEZ = re.compile(r"\b(?:mais|nunca|jamais|me tir\w+|sair|bloque\w*|nao (?:quero|preciso)|(?:sem|nao tenho) interesse|"
                           r"parem?|parar|chega|cancel\w*)\b")


def _pede_de_vez(resto: str) -> bool:
    from app.followup import agente

    return bool(_PARAR_DE_VEZ.search(resto) or any(p.search(resto) for p in _PEDIDOS_DE_PARAR) or agente.nao_quer_contato(
        [{"autor": "lead", "texto": resto}]) or agente.recusa_dita(resto))


def periodo_de_sossego(texto: str | None) -> str | None:
    """O período em que o lead pediu para não ser chamado ("fim de semana", "hoje"), ou None (pedido de vez não conta)."""
    t = re.sub(r"\s+", " ", re.sub(r"[^\w.!? ]+", " ", _sem_acento(texto or "").replace("\n", ". "))).strip()
    achado = _SOSSEGO.search(t)
    if not achado:
        return None
    antes, depois = re.split(r"[.!?]", t[:achado.start()])[-1], t[achado.end():]
    resto = f"{t[:achado.start()]} . {depois}"
    if not _ANTES_DO_PEDIDO.match(antes) or re.match(r"[^.!?]*\?", depois) or _SEGUE_POR_TEXTO.search(resto) or _pede_de_vez(resto):
        return None
    pedido = achado.group(0)
    if re.search(r"\b(?:incomod|perturb)", pedido) and (_INTENSIDADE.search(pedido + depois) or (
            re.search(r"\b(?:incomod|perturb)a\b", pedido) and not _PEDE_MESMO.search(f"{antes} {pedido} {depois}"))):
        return None
    if (achado["aux1"] or achado["aux2"]) == "precisa" and re.search(r"\bligar\b", pedido):
        return None                                       # "não precisa me ligar hoje" dispensa a ligação, não a conversa
    return re.search(_PERIODO_DE_SOSSEGO, achado["depois_inteiro"] or achado["antes"]).group(0)


def sossego_ate(texto: str | None, agora: datetime) -> datetime | None:
    """Quando voltar a chamar: o dia livre seguinte às 9 h (hoje = amanhã; feriado = 2 dias; fim de semana = segunda)."""
    periodo = periodo_de_sossego(texto)
    if not periodo:
        return None
    dias = 1 if periodo == "hoje" else 2 if periodo == "feriado" else 7 - agora.weekday()
    return (agora + timedelta(days=dias)).replace(hour=9, minute=0, second=0, microsecond=0)


def pediu_para_parar(texto: str | None) -> bool:
    """O lead pediu para não receber mais mensagens? ("pare", "não quero mais", "sair", "remover meu número"...)"""
    t = _sem_acento(texto or "").strip()
    if not t or periodo_de_sossego(texto):
        return False
    return bool(_SO_A_PALAVRA.match(t) or any(p.search(t) for p in _PEDIDOS_DE_PARAR))
