"""Relatório de tráfego: por que cada lead do anúncio não virou contrato e o que ele contou de si. Sem banco e sem IA.

O motivo sai do que o sistema já gravou na conversa (etapa, estado, conferência da desqualificação e fatos do lead). Cada
lead tem UM motivo, o mais adiantado na ordem de `motivo()`. Os nomes são os que o cliente lê: dizem o que aconteceu com
o lead, nunca de quem é a culpa.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

GRUPOS = {"assinou": "Assinou", "andamento": "Em andamento", "sumiu": "Parou no caminho", "fora": "Não qualificados"}
# código -> (nome no relatório, grupo)
MOTIVOS: dict[str, tuple[str, str]] = {
    "assinou": ("Assinou contrato", "assinou"),
    "contrato_enviado": ("Recebeu o contrato e ainda não assinou", "andamento"),
    "ja_recebe_aa": ("Já recebe o auxílio-acidente", "fora"),
    "ja_recebe": ("Já recebe aposentadoria ou outro benefício", "fora"),
    "tem_advogado": ("Já tem advogado no caso", "fora"),
    "sem_inss": ("Sem cobertura do INSS na época", "fora"),
    "sem_acidente": ("Doença, sem acidente", "fora"),
    "sem_sequela": ("Não ficou com sequela", "fora"),
    "renda": ("Renda da casa acima do limite", "fora"),
    "fora_da_regra": ("Outra regra do benefício", "fora"),
    "outro_beneficio": ("Procurava outro benefício", "fora"),
    "engano": ("Clicou sem querer", "fora"),
    "nao_quis": ("Disse que não quer seguir", "sumiu"),
    "com_a_equipe": ("Com a equipe do escritório", "andamento"),
    "so_abriu": ("Mandou só a primeira mensagem", "sumiu"),
    "na_proposta": ("Ouviu a proposta e ainda não decidiu", "andamento"),
    "conversando": ("Conversa aberta nas últimas 48 h", "andamento"),
    "parou": ("Parou no meio das perguntas", "sumiu"),
}


def simples(texto: Any) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r'["*_]', "", t)).strip()


# A ordem importa: "Já recebe aposentadoria e não pode acumular com auxílio-acidente" é aposentadoria; "Já tem advogada no
# pedido do BPC" é advogado.
_TEXTO = [
    ("engano", r"por engano|sem querer"),
    ("tem_advogado", r"advogad|procuracao|outro escritorio|outra banca"),
    ("ja_recebe", r"receb[^.]{0,40}(aposentad|bpc|loas|pensao|beneficio do inss)|\baposent(ad|ou)"),
    ("ja_recebe_aa", r"receb[^.]{0,30}auxilio.acidente"),
    ("sem_inss", r"carteira|contribu|cobertura|cobert[oa]|periodo de graca|prazo de protecao|protecao do inss|emprego|autonom|\bmei\b"
                 r"|regime proprio|servico publico|servidor|registro em|nao trabalhava|antes de comecar a trabalhar"),
    ("sem_acidente", r"(nao|nunca) (sofreu|teve|houve) [^.]{0,20}acidente|sem acidente|\bavc\b|infarto|doenca|nao e considerad[oa] acidente"
                     r"|derrame|por causa do trabalho"),
    ("sem_sequela", r"sequela|limitacao|nao sente|sem dor"),
    ("renda", r"\brenda\b|salario.minimo por pessoa"),
]


def pelo_texto(texto: str | None) -> str | None:
    """Motivo escrito na conferência da desqualificação."""
    t = simples(texto)
    return next((codigo for codigo, padrao in _TEXTO if re.search(padrao, t)), "fora_da_regra") if t else None


def pelos_fatos(f: dict[str, Any]) -> str:
    """Sem a conferência: o fato que explica, na ordem em que as regras costumam decidir."""
    if f.get("ja_recebe_auxilio_acidente") == "sim":
        return "ja_recebe_aa"
    if f.get("aposentado") == "sim" or f.get("recebe_beneficio") in ("aposentadoria", "bpc", "pensao", "pensao_por_morte"):
        return "ja_recebe"
    if f.get("tem_advogado_no_caso") == "sim":
        return "tem_advogado"
    if f.get("sequela") == "nao":
        return "sem_sequela"
    if (f.get("ja_foi_clt") == "nao" and f.get("contribuiu_por_conta_propria") != "sim") or f.get("contribuiu_por_conta_propria") == "nao" \
            or f.get("vinculo_na_data") == "empregado_sem_registro":
        return "sem_inss"
    return "fora_da_regra"


_EQUIPE = ("analise_humana", "ligacao_telefonica", "quer_videochamada", "atendimento_presencial", "nao_sabe_ler", "cliente_antigo",
           "quer_audio", "humano_assumiu", "desativada_pela_equipe", "analise_manual", "menor", "transferido")


def motivo(l: dict[str, Any], recente: bool = False) -> str:
    """Um motivo por lead. `recente`: a conversa andou nas últimas 48 h."""
    estado = str(l.get("motivo_estado") or "")
    if l.get("assinado_em"):
        return "assinou"
    if l.get("desq") or estado.startswith("desqualificado"):
        return pelo_texto(l.get("motivo_texto")) or pelos_fatos(l.get("fatos") or {})
    if l.get("em_n4"):
        return "contrato_enviado"
    if "outro_beneficio" in estado:
        return "outro_beneficio"
    if estado == "engano":
        return "engano"
    if estado in ("pediu_para_parar", "sinal:lead_hostil"):
        return "nao_quis"
    if any(e in estado for e in _EQUIPE):
        return "com_a_equipe"
    if not l.get("resp"):
        return "so_abriu"
    if recente:
        return "conversando"
    return "na_proposta" if l.get("nivel", 1) >= 2 or l.get("analise") else "parou"


def contagem(leads: list[dict[str, Any]]) -> dict[str, Any]:
    """Quantos leads em cada motivo e em cada um dos 4 grupos (a soma dá o total)."""
    n = len(leads)
    por = Counter(l["motivo"] for l in leads)
    grupos = Counter(MOTIVOS[l["motivo"]][1] for l in leads)
    return {"motivos": [{"codigo": c, "nome": MOTIVOS[c][0], "grupo": MOTIVOS[c][1], "n": q, "pct": round(100 * q / n, 1)}
                        for c, q in por.most_common()],
            "grupos": {g: grupos.get(g, 0) for g in GRUPOS}}


# ------------------------------------------------------------------ o que o lead contou (vira público e texto de anúncio)
_AREAS = [
    ("Motoristas e entregadores", r"motorist|moto ?boy|motoqueir|motociclist|entregador|caminhon|carreteir|tratorist|taxist|uber|cobrador"),
    ("Construção civil", r"pedreir|servente|carpinteir|pintor|gesseir|azulejist|obras?\b|construcao|encanador|armador|mestre de obra|ajudante de pedreiro"),
    ("Indústria e produção", r"producao|operador|industria|fabrica|soldador|torneir|metalurg|montador|prensist|marceneir|serralheir|maquinist|embalador|frigorific|acougueir"),
    ("Elétrica e mecânica", r"eletric|mecanic|borracheir|funileir|lanterneir|manutencao|refrigeracao"),
    ("Limpeza e serviços gerais", r"limpeza|servicos? gera|faxin|diarist|domestic|gari|zelador|copeir|lavand|jardineir|coletor"),
    ("Comércio e atendimento", r"vended|balconist|caixa|comerci|frentist|repositor|atendente|represent|estoquist|conferente|promotor|barbeir|cabelereir|manicur"),
    ("Cozinha e alimentação", r"cozinh|padeir|garco|confeit|salgad|lanche|churrasq"),
    ("Segurança e portaria", r"vigilant|vigia|porteir|seguranca|bombeir|policial"),
    ("Trabalho rural", r"agricult|lavrador|rural|roca|pescador|fazend|vaqueir|boia.fria|retireir|cortador de cana"),
    ("Saúde e cuidado", r"enfermag|enfermeir|cuidador|baba\b|tecnic[oa] (de|em) enferm"),
    ("Costura e confecção", r"costur|confeccao|textil|sapateir|calcad"),
    ("Ajudante geral", r"ajudante|auxiliar geral|auxiliar\b|carga e descarga|carregador|estivador"),
]


def area(profissao: Any) -> str | None:
    """A profissão falada vira área de trabalho (o anúncio fala com a área, não com cada nome de função)."""
    t = simples(profissao)
    return next((nome for nome, padrao in _AREAS if re.search(padrao, t)), None)


_VINCULOS = {"clt": "Carteira assinada", "desempregado": "Desempregado", "empregado_sem_registro": "Trabalhava sem registro",
             "mei_autonomo_ci": "Autônomo ou MEI", "rural": "Trabalhador rural"}
_SIM_NAO = {"sim": "Sim", "nao": "Não"}
_PEDIDO = {"primeiro": "Primeiro pedido", "negado": "Já teve pedido negado", "cortado": "Benefício cortado",
           "em_analise": "Pedido em análise", "na_justica": "Já está na Justiça"}
_QUEM = {"proprio": "Para si mesmo", "filho": "Para o filho", "pai_mae": "Para o pai ou a mãe", "conjuge": "Para o cônjuge", "outro": "Para outro parente"}


def _tempo_do_acidente(l: dict[str, Any]) -> str | None:
    try:
        anos = l["criado_em"].year - int(l["fatos"]["acidente_ano"])
    except (KeyError, TypeError, ValueError):
        return None
    if anos < 0 or anos > 80:
        return None
    return "Neste ano ou no passado" if anos <= 1 else "De 2 a 5 anos atrás" if anos <= 5 else "De 6 a 10 anos atrás" if anos <= 10 else "Há mais de 10 anos"


_ORDEM_TEMPO = ("Neste ano ou no passado", "De 2 a 5 anos atrás", "De 6 a 10 anos atrás", "Há mais de 10 anos")
PERGUNTAS: list[tuple[str, str, Any]] = [
    ("acidente", "Quando foi o acidente", _tempo_do_acidente),
    ("vinculo", "Como trabalhava na época", lambda l: _VINCULOS.get(l["fatos"].get("vinculo_na_data"))),
    ("area", "Área de trabalho", lambda l: area(l["fatos"].get("profissao"))),
    ("auxilio_doenca", "Recebeu auxílio-doença", lambda l: _SIM_NAO.get(l["fatos"].get("auxilio_doenca"))),
    ("documento", "Tem documento médico da época", lambda l: _SIM_NAO.get(l["fatos"].get("documento_medico"))),
    ("para_quem", "Para quem é o benefício", lambda l: _QUEM.get(l["fatos"].get("beneficiario_relacao"))),
    ("pedido", "Situação do pedido no INSS", lambda l: _PEDIDO.get(l["fatos"].get("pedido_bpc"))),
]
MIN_RESPOSTAS = 12                  # menos que isso não vira retrato de público


def perfil(leads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """O que os leads contaram, com quantos de cada resposta assinaram. Só entra pergunta com respostas suficientes.
    A conversão é entre quem respondeu (quem chega a responder já é lead mais interessado): serve para comparar uma
    resposta com a outra, nunca com a conversão geral."""
    saida = []
    for codigo, titulo, ler in PERGUNTAS:
        resp = [(r, l) for l in leads if l.get("fatos") and (r := ler(l))]
        if len(resp) < MIN_RESPOSTAS:
            continue
        itens = []
        for nome, n in Counter(r for r, _ in resp).most_common():
            c = sum(l["assinado_em"] is not None for r, l in resp if r == nome)
            itens.append({"nome": nome, "n": n, "pct": round(100 * n / len(resp), 1), "contratos": c, "conversao": round(100 * c / n, 1)})
        if codigo == "acidente":
            itens.sort(key=lambda i: _ORDEM_TEMPO.index(i["nome"]))
        saida.append({"codigo": codigo, "titulo": titulo, "respostas": len(resp), "assinaram": sum(i["contratos"] for i in itens), "itens": itens})
    return saida
