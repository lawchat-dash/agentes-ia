"""Resposta curta do lead ligada à ÚLTIMA pergunta da IA, sem chamar IA nenhuma.

Duas peças, as duas determinísticas (rodam dentro de extrator.extrair, depois da conferência dos trechos):

  A. resolver(): "Sim", "Não", "não sei", "4 meses" sozinhos valem para a última pergunta da IA. Pelas palavras da
     pergunta ("aposentad", "advogad", "sequela"...) o código sabe qual fato é e grava com trecho = resposta do lead
     (fonte extrator). O extrator de IA esquecia esses fatos ("Não" para "Hoje você recebe alguma aposentadoria?") e o
     portão segurava a passagem para o Closer até mandar o lead para a equipe.
  B. fora_do_assunto(): fato que desqualifica (MOTIVOS_DE_DESQUALIFICAR), fato do portão e meses de demissão só valem do
     extrator de IA quando a pergunta da IA antes da resposta (ou a própria mensagem do lead) fala daquele assunto.
     "Não" para "Você tem algum documento médico?" virava documentos_rurais=nao (motivo de desqualificar) e "4 meses"
     para "quanto tempo recebeu auxílio-doença?" virava demissao_meses_antes_do_acidente=4.

Tudo sobre texto normalizado (minúsculo, sem acento, sem pontuação): ver extrator.normalizar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable

AUTORES_DA_IA = ("você", "ia", "atendente")

# ---------------------------------------------------------------------------- sim / não / não sei
_SIM = (r"sim+|s|ss|si|isso|isso mesmo|exato|exatamente|claro|claro que sim|com certeza|certeza|certo|correto|"
        r"positivo|afirmativo|aham|uhum|unhum|sim senhor|sim senhora|pode ser|recebi|recebo|tenho|tive|fiquei|estava|"
        r"era|sou|trabalhava|ja|e|eh|e sim|e isso")   # "é" sozinho (01/12: "é" ao "já é aposentado?" não valia)
_NAO = (r"nao+|n|nn|nunca|jamais|negativo|de jeito nenhum|nem|nada|nenhum|nenhuma|nao senhor|nao senhora|"
        r"nao tenho|nao recebo|nao recebi|nao sou|nao estava|nao era|nao fiquei|nunca tive|nunca recebi|"
        # Auditoria de 10/12: "Ainda não" ao "já tem advogado?" ficava sem leitura e a IA perguntava de novo (3 leads).
        r"ainda nao|nao ainda|ainda nao tenho|por enquanto nao|ainda nada|nenhum ainda|ainda nenhum")
_NAO_SEI = r"nao sei|sei la|nao lembro|nao me lembro|nao tenho certeza|talvez|nao sei dizer|nao sei te dizer"
# Cortesias que podem vir junto ("não, senhora, obrigado"): não mudam a resposta.
_COMPLEMENTO = r"(?:\s+(?:senhor|senhora|sr|sra|moca|doutor|doutora|obrigad[oa]|obg|viu|ta|tá|ok|kk+|rs+|hein|ne|uai|so|mesmo))*"
_SO_SIM = re.compile(rf"^(?:{_SIM})(?:\s+(?:{_SIM}))*{_COMPLEMENTO}$")
# 21/12 (consultoria dos 7 dias): o "sim" a uma letra de distância, sozinho na mensagem. Só vale depois de uma pergunta de
# sim ou não (resolver, abaixo); solto numa pergunta aberta continua sem leitura.
SIM_DIGITADO_ERRADO = re.compile(rf"^(?:som|sm|sum|sin|sjm|sim+n?){_COMPLEMENTO}$")
_SO_NAO = re.compile(rf"^(?:{_NAO})(?:\s+(?:{_NAO}))*{_COMPLEMENTO}$")
_SO_NAO_SEI = re.compile(rf"^(?:{_NAO_SEI}){_COMPLEMENTO}$")
# Começo da mensagem, separado do resto por pontuação ("Não, nunca tive advogado", "Sim! Fiquei mancando"). Sem a
# pontuação ("não entendi a pergunta", "sim eu acho que...") fica para o extrator de IA.
_COMECA_SIM = re.compile(r"^\s*(?:sim+|isso|claro|com certeza|exato)\s*(?:[,.!;:\-–—]|\s(?=(?:eu\s+)?(?:j[aá]\s+)?"
                         r"(?:te\s+)?(?:falei|disse|respondi|informei|expliquei|acabei|como)\b))", re.I)
# "Sim falei acima", "sim acabei de falar", "sim já disse": o sim reclamando da repetição, mesmo sem pontuação.
_COMECA_NAO = re.compile(r"^\s*(?:n[aã]o+|nunca)\s*[,.!;:\-–—]", re.I)
# 11/12 (lead real da Coelho, "Não não eu nunca interessei mexer com isso" / "Não eu nunca tive advogado"): o "não"
# reforçado, sem pontuação, é resposta. A IA perguntou o advogado quatro vezes porque o "não" ficava sem leitura.
_COMECA_NAO_REFORCADO = re.compile(r"^\s*n[aã]o+\s+(?:n[aã]o+|nunca|jamais|eu\s+(?:nunca|n[aã]o)|nenhum|nenhuma)\b"
                                   r"(?!\s+(?:sei|entendi|lembro|compreendi|me lembro)\b)", re.I)


def sim_nao(normal: str, bruto: str = "") -> tuple[str, bool] | None:
    """('sim'|'nao'|'nao_sabe', sozinha). sozinha=True: a mensagem é só a resposta; False: começa por ela, separada do
    resto por pontuação (`bruto` é o texto original, para ver essa pontuação)."""
    if not normal:
        return None
    if _SO_NAO_SEI.match(normal):
        return "nao_sabe", True
    if _SO_SIM.match(normal):
        return "sim", True
    if _SO_NAO.match(normal):
        return "nao", True
    if _COMECA_NAO.match(bruto) or _COMECA_NAO_REFORCADO.match(bruto or normal):
        return "nao", False
    if _COMECA_SIM.match(bruto):
        return "sim", False
    return None


# ---------------------------------------------------------------------------- número / tempo
_NUMEROS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
            "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "quatorze": 14, "catorze": 14,
            "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19, "vinte": 20,
            "trinta": 30, "quarenta": 40, "cinquenta": 50, "meio": 0.5, "meia": 0.5}
_PALAVRA_NUM = r"\d{1,3}|" + "|".join(sorted(_NUMEROS, key=len, reverse=True))
_TEMPO = re.compile(rf"^(?:(?:uns|umas|mais ou menos|quase|cerca de|acho que|faz|fazia|tinha|ha|de)\s+)*"
                    rf"({_PALAVRA_NUM})(?:\s+e\s+(meio|meia))?\s*(mes|meses|ano|anos)?(?:\s+e\s+(meio|meia))?"
                    rf"(?:\s+(?:mais ou menos|antes|atras|antes do acidente|por ai|so))*$")


def tempo_em_meses(normal: str) -> int | None:
    """'4 meses' -> 4, 'uns 2 anos' -> 24, 'ano e meio'... (não), '8' -> 8. Só quando a mensagem é só o tempo."""
    achado = _TEMPO.match(normal or "")
    if not achado:
        return None
    bruto, meio, unidade, meio_depois = achado.groups()
    meio = meio or meio_depois
    numero = float(bruto) if bruto.isdigit() else float(_NUMEROS[bruto])
    if meio:
        numero += 0.5
    if unidade and unidade.startswith("ano"):
        numero *= 12
    return int(round(numero))


# ---------------------------------------------------------------------------- A. resolvedor pela pergunta
@dataclass(frozen=True)
class _Regra:
    chave: str
    pergunta: re.Pattern[str]
    valores: dict[str, str] | None = None        # sim/nao/nao_sabe -> valor gravado (None = o próprio sim/nao)
    numero: bool = False                         # resposta é um tempo em meses
    nao_se: re.Pattern[str] | None = None        # pergunta que parece, mas é de outra coisa


def _re(padrao: str) -> re.Pattern[str]:
    return re.compile(padrao)


# Advogado do jeito que o lead escreve (conversas reais, AA P09: "adivogado", "adevogado", "avogado"). Sem o \b do
# começo: quem usa põe o seu.
ADVOGADO = r"a[dv]?[ei]?vogad\w*"

_DURACAO = _re(r"\b(?:quanto tempo|quantos meses|quantos anos|por quanto|ate quando|desde quando|ha quanto)\b")
# Reteste real (B2184 r29): "você recebe R$ 1.810 por mês no seu trabalho registrado, certo?" + "Sim" virava
# vinculo_na_data = clt. Pergunta de valor ou de renda não é a pergunta do vínculo.
_SOBRE_VALOR = _re(r"\b(?:reais|quanto|renda|por mes|valor|salario)\b|\br \d")
# 20/12: "depois dessa saída, já trabalhou de carteira em outro lugar?" não é "já teve carteira" nem o vínculo na data.
DEPOIS_DA_SAIDA = _re(r"\bdepois (?:disso|d[ea]ssa?|daquel[ea]|de (?:ter )?sair|que (?:voce |ele |ela )?(?:saiu|parou))\b|"
                      r"\bdesde (?:entao|la)\b|\b(?:em |n)?(?:um |uma )?outr[oa] (?:emprego|lugar|empresa|firma)\b")
# 20/12: "sua última carteira assinada antes do acidente terminou em março de 2012, é isso?" + "Sim" também não é.
_NAO_E_DO_VINCULO = _re(_DURACAO.pattern + "|" + _SOBRE_VALOR.pattern + r"|\bultima (?:vez|carteira)\b|"
                        + DEPOIS_DA_SAIDA.pattern)
# Auditoria de 20/12 (2a069e09): "Antes desse acidente, você já tinha trabalhado com carteira assinada?" + "Sim" virava
# vinculo_na_data = clt e o Período de Graça acabava sem a conta. É carteira em algum momento ANTES, não na data do acidente.
_CARTEIRA = r"\b(?:carteira|clt|registrad\w*|fichad\w*)\b"
# 22/12 (Sousa & Costa 53212760): "O trabalho contribuiu para o problema nos rins?" não é o INSS por conta própria.
_CONTRIBUIU_PARA_O_PROBLEMA = _re(r"\b(?:trabalho|servico|atividade|funcao|esforco) (?:\w+ )?contribuiu\b|"
                                  r"\bcontribuiu (?:para|pra|com) (?:o |a |os |as |esse |essa |seu |sua )?(?:problema|doenca|lesao|sequela|dor|acidente)")
_CARTEIRA_ANTES = _re(rf"\b(?:(?:tinha|havia) trabalhado|chegou a (?:trabalhar|ter))\b.*{_CARTEIRA}|"
                      rf"\bantes d(?:o|esse|este) acidente\b.{{0,40}}\b(?:trabalhou|teve)\b.*{_CARTEIRA}|"
                      rf"\b(?:trabalhou|teve)\b.*{_CARTEIRA}.*\bantes d(?:o|esse|este) acidente\b")
# "Na época OU antes?", "quando foi a última vez?": o sim ou o não a estas não diz nem uma coisa nem outra.
# A pergunta que cita o dia, a época ou o lugar do acidente é a do vínculo na data, mesmo com "seu último emprego".
_SOBRE_O_ACIDENTE = (r"\b(?:na|naquela) (?:epoca|data|ocasiao)\b|\bno (?:dia|momento)\b|"
                     r"\bquando (?:(?:voce|ele|ela|o|seu|esse|isso|se|sofreu|teve|foi|um) ){0,4}(?:acident\w*|aconteceu|machucou|caiu)\b|"
                     r"\b(?:onde|em que) (?:(?:voce|ele|ela|o|seu|esse|se|sofreu|teve|foi|aconteceu) ){0,4}(?:acident\w*|machucou|caiu)\b")
# 26/12 (Renata 6b5ecc9d): "Esse trabalho em São Paulo era de carteira assinada?" é outro emprego, não o da data do acidente.
_CARTEIRA_SEM_RESPOSTA_CURTA = _re(rf"^(?!.*(?:{_SOBRE_O_ACIDENTE})).*\b(?:ess[ea]|aquel[ea]) (?:trabalho|emprego|servico|empresa|firma) (?:em|n[oa]|de|d[oa]|la)\b|"
                                   r"\bultima (?:vez|carteira)\b|\bou\b.{0,60}\bantes\b|"
                                   rf"^(?!.*(?:{_SOBRE_O_ACIDENTE})).*\bultimo emprego\b")
# "Um pouco antes do acidente", "nos 12 meses antes": o "não" é só desse período, não é "nunca teve carteira".
_CARTEIRA_PERTO = _re(r"\b(?:pouco|logo) antes\b|\b(?:\d+|doze) meses\b|\bultim[oa]s\b")
_CARTEIRA_NA_DATA = _re(_SOBRE_O_ACIDENTE + r"|\bquando\b|\bou\b|\bmeses anteriores\b")


def carteira_de_outro_tempo(pergunta_normal: str) -> bool:
    """A pergunta fala de carteira assinada, mas não da data do acidente: "sim" não é vinculo_na_data = clt."""
    return bool(_CARTEIRA_SEM_RESPOSTA_CURTA.search(pergunta_normal) or (
        _CARTEIRA_ANTES.search(pergunta_normal) and not _CARTEIRA_NA_DATA.search(pergunta_normal)))
# 14/12 (Elson 6fad33c5): "Não" a "você tem algum gasto fixo com o tratamento?" não virava fato, e a conta da renda nunca
# fechava. Tempo gasto, "algum outro gasto" e pergunta de duas coisas ("ou tem mais alguém...") não são zero de gasto.
# Revisão de 20/12: "o SUS cobre os gastos?" e "consegue comprovar esses gastos?" + "Não" também não são zero.
_NAO_E_DO_GASTO = _re(r"\b(?:comprov\w*|notas?|recibos?|receitas?|cob\w*|sus|plano|governo|ajuda|pag[oa]s? por|quanto|total|"
                      r"ess[ea]s?|r \d+|reais)\b|\btempo\b|\boutr[oa]s?\b|\balem\b|"
                      r"\bmais algu\w+|\balguem\b|\bbeneficio\w*|\brenda\b|\baument\w*|"
                      r"\bou (?:ja |voce |ele |ela )?(?:tem|recebe|mora|faz|e)\b")
_DIZ_QUE_GASTA = _re(r"\d|\b(?:so|apenas|mas|compr\w*|pag[oa]\w*|gast\w*|reais|conto|cem|duzentos|trezentos|"
                     r"particular|plano|sus|receita|notas?)\b")
# Ordem importa: a primeira regra que casa com a pergunta decide (as mais específicas primeiro).
REGRAS: tuple[_Regra, ...] = (
    # Salário-Maternidade (só valem onde estes fatos estão no esquema). "Já recebeu o salário-maternidade por este
    # filho?" vem antes do benefício do BPC; "10 anos de contribuição" antes de "contribuiu" (conta própria); o
    # documento rural da família antes do documentos_rurais do Auxílio-Acidente.
    _Regra("ja_recebeu_por_esse_filho",
           _re(r"\breceb\w*\b.*\b(?:esse|este|essa|esta|desse|deste|dessa|desta|mesmo|mesma)\s+"
               r"(?:filh[oa]|bebe|crianca|parto|gravidez|gestacao|adocao)\b")),
    _Regra("menor_16_no_parto", _re(r"\b(?:menos de|menor de|abaixo de)\s+(?:16|dezesseis)\b")),
    _Regra("dez_anos_contribuicao", _re(r"\b(?:10|dez) anos\b"), nao_se=_re(r"\b(?:5|cinco) anos\b")),
    _Regra("rural_tem_documento",
           _re(r"\b(?:documento\w*|comprovante\w*|papel|papeis|nota\w*|bloco|declarac\w*|contrato\w*|itr|ccir|dap|caf)\b"
               r".*\b(?:rural|rurais|roca|lavoura|agricult\w*|sitio|fazenda|terra|produtor\w*|lavrador\w*|campo)\b"
               r"|\b(?:rural|rurais|roca|lavoura|agricult\w*|sitio|fazenda|produtor\w*|lavrador\w*)\b.*"
               r"\b(?:documento\w*|comprovante\w*|papel|papeis|nota\w*|bloco|declarac\w*)\b")),
    _Regra("demissao_meses_antes_do_acidente",
           _re(r"\b(?:sai\w*|demit\w*|demiss\w*|desligad\w*|dispensad\w*|mandad\w* embora|parou de trabalhar|"
               r"sem (?:emprego|trabalho|carteira))\b.*\bantes do acidente\b|\bantes do acidente\b.*\b(?:sai\w*|demit\w*|"
               r"demiss\w*|desligad\w*|dispensad\w*|sem (?:emprego|trabalho|carteira)|parou de trabalhar)\b"),
           numero=True),
    _Regra("documentos_rurais",
           _re(r"\b(?:documento\w*|comprovante\w*|papel|papeis|nota\w*|bloco|declarac\w*|contrato\w*|itr|ccir|dap|caf)\b"
               r".*\b(?:rural|rurais|roca|lavoura|agricult\w*|sitio|fazenda|terra|produtor\w*|lavrador\w*|campo)\b"
               r"|\b(?:rural|rurais|roca|lavoura|agricult\w*|sitio|fazenda|produtor\w*|lavrador\w*)\b.*"
               r"\b(?:documento\w*|comprovante\w*|papel|papeis|nota\w*|bloco|declarac\w*)\b")),
    # BPC: "Hoje ele recebe algum benefício, como aposentadoria ou pensão?" + "Não" = nenhum. "Sim" não diz qual
    # (fica para o extrator de IA). Antes da regra do aposentado: a pergunta do BPC cita aposentadoria como exemplo.
    # Só vale onde recebe_beneficio está no esquema (famílias BPC); no Auxílio-Acidente cai na regra seguinte.
    # "Você já tem advogado cuidando desse pedido do BPC?" cita o BPC mas é a pergunta do advogado (28/11: o "não" virava
    # recebe_beneficio=nenhum e o advogado nunca era gravado).
    # Só no escritório que exige o laudo com CID (a chave só está no esquema dele: app/cerebro/triagem_bpc.py).
    _Regra("laudo_com_cid",
           _re(r"\b(?:tem|temos|possui\w*|conseguiu|conseguiram|pegou|saiu|recebeu|existe)\b.{0,60}\b(?:laudo|relatorio)\w*\b"),
           nao_se=_re(r"\b(?:ajuda|quanto tempo|prazo|o que diz|qual|quando|mand\w*|envi\w*|foto\w*)\b")),
    _Regra("gastos_condicao_reais",
           _re(r"\b(?:tem|tinha|ha|existe|possuem?) (?:\w+ ){0,3}?(?:gastos?|despesas?|custos?)\b.*\b(?:"
               r"tratament\w*|remedio\w*|medicament\w*|medicac\w*|terapia\w*|"
               r"consulta\w*|condicao|fralda\w*|psicolog\w*|psiquiatr\w*)\b"),
           valores={"nao": "0"}, nao_se=_NAO_E_DO_GASTO),
    # 20/12 (Frederico b25aa6e2): "chegou a ser pago e depois parou, ou o pedido ainda está aguardando?" + "não" não diz
    # qual das duas situações: gravava "não recebe nada" de quem teve o BPC travado.
    _Regra("recebe_beneficio", _re(r"\b(?:beneficio\w*|bpc|loas|pensao|bolsa familia)\b"), valores={"nao": "nenhum"},
           nao_se=_re(rf"\b{ADVOGADO}|\b(?:pag[oa]|receb\w+)\b.*\b(?:parou|cortad\w*|cessad\w*|suspens\w*|bloquead\w*|"
                      r"travou)\b.*\bou (?:\w+ ){0,3}(?:ainda|aguard\w*|esper\w*|analise|nunca)\b")),
    _Regra("aposentado", _re(r"\baposentad\w*|\baposentadoria\w*")),
    _Regra("tem_advogado_no_caso", _re(rf"\b{ADVOGADO}|\bescritorio\w* (?:cuidando|olhando)|\bprocesso\b.*\bcaso\b")),
    _Regra("seguro_desemprego", _re(r"\bseguro desemprego\b")),
    # Pagar o INSS depois de sair do emprego. "Você atuava como MEI/autônomo?" é o vínculo (regra mais abaixo).
    _Regra("contribuiu_por_conta_propria",
           _re(r"\b(?:carne|contribuiu|contribuindo|recolheu|recolhia|pagou o inss|pagava o inss|pagou inss|"
               r"pagando o inss)\b"), nao_se=_CONTRIBUIU_PARA_O_PROBLEMA),
    _Regra("ja_foi_clt", _re(rf"^(?=.*(?:{_CARTEIRA_PERTO.pattern}))(?=.*(?:{_CARTEIRA_ANTES.pattern}))"), valores={"sim": "sim"},
           nao_se=_re(DEPOIS_DA_SAIDA.pattern + "|" + _CARTEIRA_NA_DATA.pattern + "|" + _CARTEIRA_SEM_RESPOSTA_CURTA.pattern)),
    _Regra("ja_foi_clt", _CARTEIRA_ANTES,
           nao_se=_re(DEPOIS_DA_SAIDA.pattern + "|" + _CARTEIRA_NA_DATA.pattern + "|" + _CARTEIRA_SEM_RESPOSTA_CURTA.pattern + "|" + _DURACAO.pattern)),
    _Regra("ja_foi_clt", _re(r"\b(?:alguma vez|ja trabalhou|ja teve)\b.*\b(?:carteira|clt|registrad\w*|fichad\w*)\b"),
           nao_se=DEPOIS_DA_SAIDA),
    _Regra("vinculo_na_data", _re(r"\b(?:carteira assinada|clt|registrad\w*|fichad\w*)\b"), valores={"sim": "clt"},
           nao_se=_re(_NAO_E_DO_VINCULO.pattern + "|" + _CARTEIRA_SEM_RESPOSTA_CURTA.pattern)),
    _Regra("vinculo_na_data", _re(r"\b(?:mei|autonom\w*|contribuinte individual|por conta propria)\b"),
           valores={"sim": "mei_autonomo_ci"}, nao_se=_NAO_E_DO_VINCULO),
    _Regra("vinculo_na_data",
           _re(r"\b(?:roca|lavoura|agricult\w*|rural|lavrador\w*|trabalho no campo|na terra)\b"), valores={"sim": "rural"},
           nao_se=_NAO_E_DO_VINCULO),
    _Regra("auxilio_doenca",
           _re(r"\b(?:auxilio doenca|beneficio por incapacidade|incapacidade temporaria|afastad\w*|encostad\w*|"
               r"pericia)\b"), nao_se=_DURACAO),
    _Regra("sequela", _re(r"\b(?:sequela\w*|limitac\w*|dificuldade\w*|limitad\w*|ficou com algum\w* problema)\b")),
    _Regra("aceite_honorarios",
           _re(r"\b(?:honorario\w*|nessas condicoes|nestas condicoes|seguir com a contratacao|podemos seguir|"
               r"fechar (?:o contrato|com a gente)|seguir com o contrato)\b"),
           valores={"sim": "sim", "nao": "nao", "nao_sabe": "nao_sabe"}),
)


@dataclass
class Resolvido:
    chave: str
    valor: Any
    trecho: str
    sozinha: bool        # a mensagem era só a resposta ("Não"): vale mais que o extrator de IA


# O ASSUNTO de uma resposta curta vem só da frase da PERGUNTA, nunca do resto do balão, e nunca do nome do escritório.
# Teste do dono (29/11): "Oi! Sou a Bia, assessora da Sousa & Costa Advogados. [...] Você está grávida?" e o "Sim" virou
# também tem_advogado_no_caso=sim (o "Advogados" do nome do escritório casava com o assunto "advogado"): a IA respondeu
# "Entendi que você já tem um advogado" e o lead foi zerado.
#   1. nome de escritório: palavras com inicial maiúscula (e "&", "e", "de") terminando em "Advogados"/"Advocacia"
#      com A maiúsculo ("Sousa & Costa Advogados", "Silva Advogados Associados", "SOUSA ADVOGADOS") sai do texto;
#      a pergunta de verdade usa a palavra em minúscula ("tem algum advogado cuidando do seu caso?");
#   2. do balão, ficam só as frases com "?" (sem pergunta nenhuma, o balão inteiro, já sem o nome do escritório).
_PALAVRA_DO_NOME = r"(?:[A-ZÀ-Ý][\wÀ-ÿ'.-]*|&|e|de|da|do|dos|das)"
_NOME_DE_ESCRITORIO = re.compile(
    r"(?:\b" + _PALAVRA_DO_NOME + r"\s+){0,8}\b(?:Advogad[oa]s|ADVOGAD[OA]S|Advocacia|ADVOCACIA)"
    r"(?:\s+(?:Associad[oa]s|ASSOCIAD[OA]S|S/?S|Ltda\.?|LTDA))?\b")
_FRASES = re.compile(r"[^.!?\n]*(?:[.!?]+|\n|$)")


def sem_nome_de_escritorio(texto: str) -> str:
    return _NOME_DE_ESCRITORIO.sub(" ", str(texto or ""))


def so_a_pergunta(texto: str) -> str:
    """Do balão da IA, só as frases que perguntam ("?"), sem o nome do escritório. Sem pergunta: o balão sem o nome."""
    limpo = sem_nome_de_escritorio(texto)
    perguntas = [f.strip() for f in _FRASES.findall(limpo) if "?" in f]
    return " ".join(perguntas) if perguntas else " ".join(limpo.split())


def ultima_pergunta(historico: list[dict[str, Any]]) -> str:
    """Última pergunta da IA antes das mensagens novas: o balão mais recente com "?" do último bloco da IA (senão o
    último balão dela). Vazio quando o lead falou por último antes deste lote sem a IA ter perguntado nada."""
    bloco: list[str] = []
    for mensagem in reversed(historico or []):
        if mensagem.get("autor") in AUTORES_DA_IA:
            bloco.insert(0, str(mensagem.get("texto") or ""))
        elif bloco:
            break
        else:
            return ""          # a última mensagem do histórico é do lead: o lote novo não responde à IA
    for texto in reversed(bloco):
        if "?" in texto:
            return so_a_pergunta(texto)
    return so_a_pergunta(bloco[-1]) if bloco else ""


def _regra_da_pergunta(pergunta_normal: str, aceitas: set[str]) -> _Regra | None:
    for regra in REGRAS:
        if regra.chave in aceitas and regra.pergunta.search(pergunta_normal) \
                and not (regra.nao_se and regra.nao_se.search(pergunta_normal)):
            return regra
    return None


def perguntas_do_bloco(historico: list[dict[str, Any]]) -> int:
    """Quantas perguntas ("?", "??" conta uma) a IA mandou desde a última fala do lead, somando todos os balões."""
    total = 0
    for mensagem in reversed(historico or []):
        if mensagem.get("autor") not in AUTORES_DA_IA:
            break
        total += len(re.findall(r"\?+", str(mensagem.get("texto") or "")))
    return total


# AA P07 (item 3, conversas reais): "Você tinha carteira assinada ou trabalhava por conta?" + "sim" não diz qual. Cada
# opção da pergunta (os pedaços entre "ou") vira o valor que o "sim" gravaria; opções com valores DIFERENTES = o "sim"
# não escolhe nada e fica para o extrator de IA. Opções que levam ao mesmo valor ("MEI, autônomo ou contribuinte
# individual?") gravam normalmente. As opções de trabalho que nenhuma regra pega sozinha ("por conta", "sem registro")
# só valem nesta conta: na regra, "por conta" pegaria "afastado por conta do acidente".
_OPCOES_DE_TRABALHO = (
    (_re(r"\b(?:por conta|bico\w*|diarista)\b"), "mei_autonomo_ci"),
    (_re(r"\bsem (?:registro|carteira)\b|\bnao (?:era )?registrad\w*|\binformal\b"), "empregado_sem_registro"),
    (_re(r"\b(?:desempregad\w*|parad[oa]|sem (?:emprego|trabalho|servico))\b"), "desempregado"),
)


def _valor_do_sim(opcao: str, aceitas: set[str]) -> tuple[str, Any] | None:
    regra = _regra_da_pergunta(opcao, aceitas)
    if regra is not None:
        return regra.chave, (regra.valores or {"sim": "sim"}).get("sim")
    if "vinculo_na_data" in aceitas:
        for padrao, valor in _OPCOES_DE_TRABALHO:
            if padrao.search(opcao):
                return "vinculo_na_data", valor
    return None


def sim_ambiguo(pergunta_normal: str, aceitas: Iterable[str]) -> bool:
    """A pergunta oferece opções ("A ou B?") em que o "sim" gravaria valores diferentes."""
    if not re.search(r"\bou\b", pergunta_normal):
        return False
    aceitas = set(aceitas)
    valores = {v for opcao in re.split(r"\bou\b", pergunta_normal) if opcao.strip()
               if (v := _valor_do_sim(opcao, aceitas)) is not None}
    return len(valores) > 1


# AA P12 (item 2): nas chaves que desqualificam ou decidem o caminho, um "sim"/"não" solto depois de 2 perguntas no mesmo
# bloco da IA ("Tem advogado cuidando?" + "Ficou sequela?") pode responder a qualquer uma das duas.
_CHAVES_DE_UMA_PERGUNTA = ("aposentado", "tem_advogado_no_caso", "sequela", "vinculo_na_data", "documentos_rurais",
                           "gastos_condicao_reais", "laudo_com_cid")
# AA P17: "sim" ao auxílio-doença e logo depois "mas veio negado", "foi o DPVAT", "seguro de vida": o INSS não pagou.
# Seguro-desemprego não entra (não fala do auxílio-doença).
_INSS_NAO_PAGOU = re.compile(r"\b(?:negad\w*|indeferid\w*|dpvat|seguro (?:de vida|privado|do carro)|indeniz\w*|"
                             r"outro motivo)\b")


# 16/12 (Alves 76fcd673): "você estava SEM carteira assinada e sem pagar o INSS?" + "Isso" virou vinculo_na_data = clt
# e o lead informal, fora do período de graça, foi qualificado e fechou contrato. "Sem" nega como o "não".
_NEGACAO_NA_PERGUNTA = re.compile(r"\b(?:nunca|nao|nem|jamais|nenhum\w*)\b|"
                                  r"\bsem (?!problema|pressa|compromisso|custo|pagar nada|cobranca)")
# Opção negativa no fim ("recebe algum benefício ou não?") não faz a pergunta negativa.
_OPCAO_NEGATIVA = re.compile(r"\bou (?:nao|nenhum\w*)\b|\bnao sei\b|"
                             # "Só pra eu não errar: você já é aposentado?" não é pergunta negativa
                             r"\b(?:pra|para) (?:eu )?nao (?:errar|esquecer|confundir)\b|\bse nao for incomodo\b")
# Pergunta de compreensão ("conseguiu entender?", "ficou claro?", "faz sentido?"): o "sim" não responde fato nenhum
# (B2020 r15: "Sim, entendi" à explicação da perícia virou auxilio_doenca = sim).
# 14/12 (lead real, Coelho, 40b74ee4): "Você ... já pediu aposentadoria por invalidez, certo?" + "Sim" virou aposentado =
# sim e o lead do Auxílio foi para a desqualificação. Pedir (dar entrada, tentar) não é receber.
_PEDIU_APOSENTADORIA = re.compile(r"\b(?:pediu|pedir|pedido|pediram|deu entrada|dar entrada|entrou com|entrar com|"
                                  r"solicit\w*|requer\w*|tentou|tentar|encaminh\w*)\b.{0,30}\baposentad\w*")
# 14/12 (lead real, Coelho, 320cd4a0): "Não" e, no mesmo lote, "Foi sim fiquei 3 meses em cima": o "Não" sozinho
# valia mais que o extrator e a correção do lead se perdia. Mensagem seguinte que desdiz a resposta curta (o sim/não
# contrário, ou "foi sim", "na verdade") deixa a decisão para o extrator de IA, que lê o lote inteiro.
# 14/12 (lead real, Fernando, 949b179d, BPC): "Seu marido recebe aposentadoria normalmente todo mês?" + "Sim" virou
# aposentado = sim da PRÓPRIA lead (e o BPC foi desqualificado). A aposentadoria de um parente não é a de quem fala.
_APOSENTADORIA_DE_PARENTE = re.compile(r"\b(?:seu|sua|o|a|do|da|teu|tua)\s+(?:marido|esposo|esposa|mulher|companheir\w*|"
                                       r"pai|mae|filh\w*|irma\w*|irmao|av[oo]\w*|sogr\w*|genro|nora|net[oa]s?)\b")
_CORRIGE_PARA_SIM = re.compile(r"\b(?:foi|era|tive|recebi|tinha|fiquei|estava|tenho|sou|trabalhava|recebia) sim\b|"
                               r"\b(?:na verdade|pensando bem|me enganei|errei|corrigindo)\b")
_CORRIGE_PARA_NAO = re.compile(r"\b(?:na verdade|pensando bem|me enganei|errei|corrigindo)\b")


def _corrigida_depois(valor_sn: str, depois: list[str], normalizar: Callable[[str], str]) -> bool:
    for texto in depois:
        normal = normalizar(texto)
        outra = sim_nao(normal, texto)
        if outra is not None and outra[0] in ("sim", "nao") and valor_sn in ("sim", "nao") and outra[0] != valor_sn:
            return True
        if (_CORRIGE_PARA_SIM if valor_sn == "nao" else _CORRIGE_PARA_NAO).search(normal):
            return True
    return False


_DE_COMPREENSAO = re.compile(r"\b(?:entend\w*|ficou claro|faz sentido|deu para ouvir|conseguiu ouvir|ouviu|assistiu)\b")


def pergunta_negativa(pergunta_normal: str) -> bool:
    """A pergunta afirma uma negação ("Você não tem advogado..., correto?", "você nunca trabalhou de carteira?").

    09/12 (lead real, Auxílio): "Você disse que não registraram como acidente de trabalho, MAS você estava afastado pelo
    INSS com auxílio-doença, correto?" + "Sim" virou auxilio_doenca = nao. Com "mas"/"porém", o que se pergunta é o que
    vem depois: a negação de antes é só o contexto."""
    texto = _OPCAO_NEGATIVA.sub(" ", pergunta_normal or "")
    partes = re.split(r"\b(?:mas|porem|entretanto|contudo)\b", texto)
    return bool(_NEGACAO_NA_PERGUNTA.search(partes[-1]))


def resolver(historico: list[dict[str, Any]], novas: list[str], aceitas: Iterable[str],
             normalizar: Callable[[str], str]) -> list[Resolvido]:
    """Fatos da resposta curta à última pergunta da IA. `aceitas` = chaves que o produto grava (o esquema do extrator)."""
    pergunta = normalizar(ultima_pergunta(historico))
    if not pergunta or not novas:
        return []
    # A pergunta só aceita UMA pergunta de verdade: "aposentado ou tem advogado?" fica para o extrator de IA.
    if len(re.findall(r"\?", ultima_pergunta(historico))) > 1:
        return []
    aceitas = set(aceitas)
    regra = _regra_da_pergunta(pergunta, aceitas)
    if regra is None or (regra.chave != "aceite_honorarios" and _DE_COMPREENSAO.search(pergunta)):
        return []
    if regra.chave in _CHAVES_DE_UMA_PERGUNTA and perguntas_do_bloco(historico) >= 2:
        return []
    if regra.chave == "aposentado" and (_PEDIU_APOSENTADORIA.search(pergunta)
                                        or _APOSENTADORIA_DE_PARENTE.search(pergunta)):
        return []           # "já pediu aposentadoria por invalidez?" + "Sim": pedir não é receber (fica para o extrator)
    for indice, texto in enumerate(novas):   # a primeira mensagem do lote que é uma resposta curta
        # Emoji sozinho ("👍", "✅") normaliza para vazio e não vira resposta (sim_nao devolve None): emoji nunca grava
        # fato, nem o que desqualifica (AA P07, item 3).
        normal = normalizar(texto)
        if regra.numero:
            if (meses := tempo_em_meses(normal)) is not None:
                return [Resolvido(regra.chave, meses, texto.strip(), True)]
            continue
        if (resposta := sim_nao(normal, texto)) is None and SIM_DIGITADO_ERRADO.match(normal):
            resposta = ("sim", True)        # 21/12: "Som", "Sm", "Sum" sozinhos a uma pergunta de sim ou não
        if resposta is None:
            continue
        valor_sn, sozinha = resposta
        if not sozinha:
            resto = normalizar(texto.strip()[len(re.split(r"[,.!;:\-–—]", texto.strip(), maxsplit=1)[0]):])
            # "Isso, não. Eu era registrada": o começo diz sim e o resto desdiz. Fica para o extrator de IA (lote 1 do
            # teste real, 28/11: virava MEI e o lead de carteira assinada ia para o período de graça).
            if (valor_sn == "sim" and re.search(r"\b(?:nao|nunca|nem|jamais)\b", resto)) or (
                    valor_sn == "nao" and re.match(r"\s*sim\b", resto)):
                continue
        valores = regra.valores or {"sim": "sim", "nao": "nao", "nao_sabe": "nao_sabe"}
        if valor_sn == "sim" and pergunta_negativa(pergunta):
            # Bateria real (C0935 r6, C0450 r6): "você nunca trabalhou de carteira assinada, certo?" + "Isso" virava
            # vinculo_na_data = clt. Reteste real (B2184 r26, B2020 r13): "Você não tem advogado cuidando do pedido...,
            # correto?" + "Isso" virava tem_advogado_no_caso = sim. O "sim" a uma pergunta negativa confirma a negação:
            # vale o "não" do campo (sim/não) e nunca escolhe uma categoria. O "não" a ela segue como "não" ("Não, não
            # tenho"), como antes.
            valor_sn = "nao"
            if valores.get("nao") is None or valores.get("sim") not in (None, "sim"):
                return []
        valor = valores.get(valor_sn)
        if valor is None:
            return []                         # "Não" a "estava registrado?" não diz qual era o vínculo
        if valor_sn == "sim" and sim_ambiguo(pergunta, aceitas):
            return []                         # "carteira ou por conta?" + "sim": não diz qual
        if _corrigida_depois(valor_sn, novas[indice + 1:], normalizar):
            return []                         # "Não" + "Foi sim, fiquei 3 meses": vale a correção (fica para o extrator)
        if regra.chave == "gastos_condicao_reais" and _DIZ_QUE_GASTA.search(normalizar(" ".join(
                [*([] if sozinha else [texto]), *novas[indice + 1:]]))):
            return []                         # "Não, só uns 200 de remédio": há gasto; fica para o extrator de IA
        trecho = texto.strip() if sozinha else re.split(r"[,.!;:\-–—]", texto.strip(), maxsplit=1)[0].strip()
        if regra.chave == "auxilio_doenca" and valor == "sim" and _INSS_NAO_PAGOU.search(
                normalizar(" ".join([texto.strip()[len(trecho):], *novas[indice + 1:]]))):
            return []                         # "sim" + "mas veio negado": o INSS não pagou; fica para o extrator de IA
        if "laudo_com_cid" in aceitas:        # só no escritório que exige o laudo (app/cerebro/triagem_bpc.py)
            if regra.chave == "laudo_com_cid" and valor == "nao" and valor_sn == "nao" and not re.search(
                    r"\b(?:nao|nem|nunca|nada|nenhum\w*)\b", normalizar(" ".join(novas))):
                if not re.search(r"\b(?:tenho|temos|tem|possuo|possui)\b", normalizar(" ".join(novas))):
                    return []                 # "sim" a "ainda não têm laudo?": não diz se tem
                valor = "sim"
            if regra.chave == "recebe_beneficio" and re.search(r"\b(?:condicao de saude|deficienc\w*|doenca)\b", pergunta):
                return [Resolvido("condicao_saude", "nenhuma", trecho, sozinha)] if valor == "nenhum" else []
        return [Resolvido(regra.chave, valor, trecho, sozinha)]
    return []


# ---------------------------------------------------------------------------- B. trava do assunto
# Palavras que mostram que a pergunta (ou a mensagem do lead) é daquele assunto. Mais largas que as do resolvedor: aqui
# é só para não aceitar um fato que caiu do céu.
# 18/12: quem trabalhava por conta responde a "última vez que você pagou o INSS", não a uma demissão; a data dele era
# descartada e a conta do período de graça não fechava (cenário 02 da bateria).
_ULTIMO_PAGAMENTO = (r"ultima contribuicao|(?:pag(?:uei|ou|ava|ar)|parei de pagar|recolh\w*) (?:o |a |ao |pelo )?"
                     r"(?:meu |minha )?(?:inss|carne|guia|gps|mei)|contribui(?:|a|u|ram)")
# 29/12: em 14 dias, dezenas de respostas à pergunta do roteiro ("Qual foi a última vez que você trabalhou de carteira?")
# foram descartadas por não terem "saiu" nem "demissão"; a conta não fechava e o lead caía na equipe.
_ULTIMA_CARTEIRA = (r"ultima vez que (?:\w+ ){0,4}?trabalh\w*|rescis\w*|baixa (?:na|da|em|de) (?:\w+ )?(?:carteira|firma|empresa)|"
                    r"carteira (?:\w+ ){0,3}?(?:dada|dado|deu|deram) baixa")
ASSUNTO: dict[str, re.Pattern[str]] = {
    "aposentado": _re(r"\baposent\w*"),
    "aposentadoria_pedida": _re(r"\baposent\w*"),
    # Só "advogado" e afins: "Seu escritório é...?" na fala do lead gravava advogado=sim (lote 2 do teste real, 28/11).
    "tem_advogado_no_caso": _re(rf"\b(?:{ADVOGADO}|adv|doutor\w*|dra|defensoria)\b"),
    # AA P21: o lead chama o auxílio-acidente de pecúlio, auxílio vitalício, meio salário, metade do salário até aposentar.
    "ja_recebe_auxilio_acidente": _re(r"\b(?:auxilio ?acidente|peculio|meio salario|metade do salario|b36|b94|"
                                      r"vitalici\w*|ajuda de custo|receb\w*)\b"),
    "sequela": _re(r"\b(?:sequela\w*|limitac\w*|limitad\w*|dificuldade\w*|dor\w*|doi\w*|manc\w*|andar|anda|ando|mexer|"
                   r"moviment\w*|forca|incha\w*|perd\w*|amput\w*|cicatriz\w*|consig\w*|consegu\w*|bengala|muleta\w*|"
                   r"trav\w*|deficien\w*|lesao|lesoes|machuc\w*|problema\w*|recuper\w*|normal|bem|sarou|sarei|curad\w*|"
                   r"pino\w*|placa\w*|platina|fisioterapia|mancando|cirurgia\w*|false\w*|escada\w*|sub\w*|abaix\w*|carreg\w*|"
                   r"peso|fraturad?\w*|quebr\w*|torc\w*|rompi\w*|tendao|joelho|perna|braco|mao|dedo\w*|pe|coluna|ombro|"
                   r"tornozelo|sinto|sente|ruim|piorou|melhorou)\b"),
    "vinculo_na_data": _re(r"\b(?:carteira|clt|registr\w*|trabalh\w*|emprego\w*|empregad\w*|desempreg\w*|autonom\w*|mei|"
                           r"bico\w*|conta propria|roca|lavoura|rural|agricult\w*|concurs\w*|servidor\w*|prefeitura|"
                           r"estatutari\w*|fichad\w*|firma|empresa|patrao|servico|lavrador\w*|sitio|fazenda|"
                           r"vinculo|contratad\w*)\b"),
    "documentos_rurais": _re(r"\b(?:rural|rurais|roca|lavoura|agricult\w*|sitio|fazenda|terra|terreno|plant\w*|"
                             r"colheita|sindicato|produtor\w*|lavrador\w*|itr|ccir|pronaf|dap|caf|incra|campo|"
                             r"rocado|gado|criacao)\b"),
    "demissao_meses_antes_do_acidente": _re(r"\b(?:" + _ULTIMA_CARTEIRA + r"|"
        r"demit\w*|demiss\w*|sai|saiu|sair|saido|desligad\w*|dispensad\w*|"
                                            r"mandad\w*|embora|desempreg\w*|sem (?:emprego|trabalho|carteira|servico)|"
                                            r"parei|parou|ultimo emprego|emprego)\b"),
    "seguro_desemprego": _re(r"\b(?:seguro\w*|desemprego)\b"),
    # 17/12 (noite): documento médico e a saída do emprego só valem com o assunto na fala ou na pergunta antes dela.
    "documento_medico": _re(r"\b(?:document\w*|laudo\w*|atestad\w*|exame\w*|raio\w*|ressonanc\w*|tomograf\w*|"
                            r"ultrass\w*|receita\w*|prontuario\w*|relatorio\w*|ficha\w*|hospital\w*|posto|upa|medic\w*|"
                            r"papel|papeis|cat|registro\w*|comprovante\w*)\b"),
    "laudo_com_cid": _re(r"\b(?:laudo\w*|relatorio\w*|atestad\w*|cid|medic[oa]s?|neuro\w*|psiquiatr\w*|document\w*|papel|"
                         r"papeis)\b"),
    "demissao_ano": _re(r"\b(?:demit\w*|demiss\w*|sai|saiu|sair|saido|saida|desligad\w*|dispensad\w*|mandad\w*|embora|" + _ULTIMA_CARTEIRA + r"|"
                        r"desempreg\w*|sem (?:emprego|trabalho|carteira|servico)|parei|parou|ultimo emprego|ultimo (?:mes|dia) de (?:trabalho|servico|carteira)|"
                        r"pedi (?:as )?contas?|pedi demissao|" + _ULTIMO_PAGAMENTO + r")\b"),
    "demissao_mes": _re(r"\b(?:demit\w*|demiss\w*|sai|saiu|sair|saido|saida|desligad\w*|dispensad\w*|mandad\w*|embora|" + _ULTIMA_CARTEIRA + r"|"
                        r"desempreg\w*|sem (?:emprego|trabalho|carteira|servico)|parei|parou|ultimo emprego|ultimo (?:mes|dia) de (?:trabalho|servico|carteira)|"
                        r"pedi (?:as )?contas?|pedi demissao|" + _ULTIMO_PAGAMENTO + r")\b"),
    "demissao_ha_muitos_anos": _re(r"\b(?:" + _ULTIMA_CARTEIRA + r"|"
        r"demit\w*|demiss\w*|sai|saiu|sair|saido|desligad\w*|dispensad\w*|embora|"
                                   r"desempreg\w*|sem (?:emprego|trabalho|carteira|servico)|parei|parou|"
                                   r"ultimo emprego|pedi (?:as )?contas?|" + _ULTIMO_PAGAMENTO + r")\b"),
    # 14/12 (leads reais, Coelho e Alves): "hoje estou sem trabalhar pq não aguento de dor" (resposta à data) e "tenho
    # sim" (resposta ao documento médico) viraram auxilio_doenca = sim e a IA disse "Vi que você recebeu auxílio-doença".
    "auxilio_doenca": _re(r"\b(?:auxilio\w*|beneficio\w*|inss|inps|b31|b91|encost\w*|afastad\w*|afastament\w*|"
                          r"pericia\w*|perito|incapacidade|receb\w*|pag\w*|assisti\w*)\b"),
    "contribuiu_por_conta_propria": _re(r"\b(?:carne\w*|inss|contribu\w*|recolh\w*|mei|pag\w*|guia\w*|gps|"
                                        r"conta propria|autonom\w*)\b"),
    # BPC: recebe_beneficio desqualifica (bpc, aposentadoria, pensão por morte): só vale quando o assunto apareceu.
    "recebe_beneficio": _re(r"\b(?:benefici\w*|bpc|loas|aposent\w*|pensao|pensionista|auxilio\w*|bolsa|inss|"
                            r"receb\w*|ganh\w*|encostad\w*|afastad\w*)\b"),
    # Salário-Maternidade: os fatos que desqualificam só valem quando o assunto apareceu.
    "ja_recebeu_por_esse_filho": _re(r"\b(?:receb\w*|pag\w*|salario\w*|maternidade|licenca|benefici\w*|inss|"
                                     r"dinheiro|parcela\w*)\b"),
    "categoria": _re(r"\b(?:concurs\w*|servidor\w*|servidora\w*|estatutari\w*|prefeitura|publico|publica|efetiv\w*|"
                     r"regime proprio|rpps|estado|municipio|governo|carteira|clt|registr\w*|trabalh\w*|emprego\w*|"
                     r"empregad\w*|desempreg\w*|empresa|firma|patra\w*|mei|autonom\w*|conta propria|domestic\w*|"
                     r"diarista|intermitente|facultativ\w*|bico\w*|rural|roca|lavoura|agricult\w*|pesca\w*|sai|saiu|"
                     r"demit\w*|demiss\w*|dona de casa|do lar|contribu\w*|inss)\b"),
    "rural_tem_documento": _re(r"\b(?:rural|rurais|roca|lavoura|agricult\w*|sitio|fazenda|terra|terreno|plant\w*|"
                               r"colheita|sindicato|produtor\w*|lavrador\w*|itr|ccir|pronaf|dap|caf|incra|campo|"
                               r"documento\w*|papel|papeis|comprovante\w*|pesca\w*)\b"),
    "menor_16_no_parto": _re(r"\b(?:idade|anos|menor|menos|16|dezesseis|nova|novinha|adolescente|nasceu|tinha)\b"),
}
# Fora da trava: aceite_honorarios (portão de Contratos). Não desqualifica ninguém e o aceite é dito de mil jeitos
# ("fechado", "bora", "pode mandar") depois de um vídeo com "O que acha?": a trava seguraria o contrato por engano.


# Chaves que entram na conta do período de graça (a calculadora pode desqualificar por elas): também sob a trava.
DO_PERIODO = ("demissao_meses_antes_do_acidente", "seguro_desemprego", "contribuiu_por_conta_propria")
# Respostas do roteiro que o resolvedor anota mesmo fora do esquema do extrator do catálogo. Com o portão de fatos
# desligado (config.catalogo.portao_de_fatos = false) o extrator de IA nem procura aposentado/advogado/sequela; o "Não"
# anotado pelo código aparece à IA em DADOS JÁ INFORMADOS e ela não pergunta de novo. Sem o portão nada decide por eles.
SO_DO_RESOLVEDOR = ("auxilio_doenca", "aposentado", "tem_advogado_no_caso", "sequela", "vinculo_na_data",
                    "documentos_rurais", "ja_foi_clt")


def chaves_travadas(motivos: Iterable[str], portao: Iterable[str]) -> set[str]:
    """Chaves sob a trava: as que desqualificam, as do portão e os meses de demissão (contas do período de graça)."""
    return {c for c in (*motivos, *portao, *DO_PERIODO) if c in ASSUNTO}


def _contexto_do_trecho(trecho_normal: str, historico: list[dict[str, Any]], novas: list[str],
                        normalizar: Callable[[str], str]) -> tuple[str, str]:
    """(mensagens do lead do bloco que tem o trecho, bloco da IA logo antes dele), normalizados. O bloco do lead são as
    mensagens seguidas dele (o lote: "caí de moto" / "machuquei o joelho" / "até hoje falseia")."""
    linha = [{"autor": str(m.get("autor") or ""), "texto": str(m.get("texto") or "")} for m in historico or []]
    linha += [{"autor": "lead", "texto": t} for t in novas]
    for indice in range(len(linha) - 1, -1, -1):
        mensagem = linha[indice]
        if mensagem["autor"] in AUTORES_DA_IA or f" {trecho_normal} " not in f" {normalizar(mensagem['texto'])} ":
            continue
        inicio = indice
        while inicio > 0 and linha[inicio - 1]["autor"] not in AUTORES_DA_IA:
            inicio -= 1
        fim = indice
        while fim + 1 < len(linha) and linha[fim + 1]["autor"] not in AUTORES_DA_IA:
            fim += 1
        do_lead = " ".join(m["texto"] for m in linha[inicio:fim + 1])
        bloco: list[str] = []
        for anterior in reversed(linha[:inicio]):
            if anterior["autor"] not in AUTORES_DA_IA:
                break
            bloco.insert(0, anterior["texto"])
        # Aqui a conferência DESCARTA um fato do extrator: o contexto é o bloco inteiro da IA, só sem o nome do
        # escritório ("Sousa & Costa Advogados" não é o assunto advogado). Só as frases com "?" descartavam resposta
        # certa: "…a prova do trabalho rural. Você tem algum documento dessa época?" -> "não tem nada disso" perdia
        # documentos_rurais=nao e o lead rural sem documento ficava preso (sc17, 29/11).
        return normalizar(do_lead), normalizar(" ".join(sem_nome_de_escritorio(t) for t in bloco))
    return "", ""


# 20/12 (Meire b5e8b628): "trabalhei na fazenda três meses com carteira assinada" virou "saiu 3 meses antes do acidente",
# e "pagava o MEI em 2019 pra 2020" virou saída do emprego em 2020. A conta deu "protegido pelo INSS" e ele foi ao Closer.
_TEMPO_DE_TRABALHO = _re(r"\b(?:trabalhei|trabalhava|trabalhou|fiquei|fichad\w*|registrad\w*|contribui|paguei|pagava)\b")
_FALA_DA_SAIDA = _re(r"\b(?:demit\w*|demiss\w*|sai|saiu|sair|saido|saida|desligad\w*|dispensad\w*|embora|desempreg\w*|"
                     r"sem (?:emprego|trabalho|carteira|servico|trabalhar|registro)|parei|parou|parad\w*|antes|depois que|"
                     r"fazia|faz|tinha|ate|ultimo|ultima|rescis\w*|baixa)\b")
_SO_MEI_OU_CARNE = _re(r"\b(?:mei|carne|autonom\w*|conta propria)\b")


def tempo_de_trabalho_como_saida(chave: str, trecho: str, normalizar: Callable[[str], str]) -> bool:
    """Quanto tempo ele TRABALHOU (ou pagou MEI) não diz quando ele SAIU do emprego."""
    normal = normalizar(trecho)
    if chave == "demissao_meses_antes_do_acidente":
        return bool(_TEMPO_DE_TRABALHO.search(normal)) and not _FALA_DA_SAIDA.search(
            normal.replace("depois do acidente", " "))
    if chave in ("demissao_ano", "demissao_mes"):
        return bool(_SO_MEI_OU_CARNE.search(normal)) and not _FALA_DA_SAIDA.search(normal) \
            and not re.search(r"\b(?:carteira|clt|empresa|firma|emprego)\b", normal)
    return False


def fora_do_assunto(chave: str, trecho: str, historico: list[dict[str, Any]], novas: list[str],
                    normalizar: Callable[[str], str]) -> bool:
    """True quando o fato travado não tem o assunto nem na mensagem do lead nem na pergunta da IA antes dela."""
    padrao = ASSUNTO.get(chave)
    if padrao is None:
        return False
    trecho_normal = normalizar(trecho)
    mensagem, pergunta = _contexto_do_trecho(trecho_normal, historico, novas, normalizar)
    if chave.startswith("demissao_") and pediu_a_ultima_carteira(historico):
        return False                 # "Só um momento" / "Fica à vontade 😊" / "18/04/2025": a pergunta é a de antes
    if not mensagem and not pergunta:
        return False                 # sem achar onde está o trecho, a conferência do trecho já decidiu
    if chave == "contribuiu_por_conta_propria" and _CONTRIBUIU_PARA_O_PROBLEMA.search(pergunta) and not padrao.search(mensagem):
        return True
    # 22/12 (Meire efb139eb): "Você chegou a assinar contrato ou procuração com ele?" / "Ainda não" era descartado por não ter
    # a palavra "advogado", e a IA repetiu a pergunta.
    if chave == "tem_advogado_no_caso" and re.search(r"\bassin\w+ (?:\w+ ){0,2}?contrato ou procuracao\b", pergunta):
        return False
    return not (padrao.search(mensagem) or padrao.search(pergunta))


# ---------------------------------------------------------------------------- C. a última carteira antes do acidente
_PEDIU_A_CARTEIRA = _re(r"\b(?:ultima vez que (?:\w+ ){0,4}?trabalh\w*|(?:saiu|saida) d\w+ (?:\w+ ){0,3}?emprego|"
                        r"antes d\w+ (?:acidente|queda|lesao)\b.{0,40}\btrabalh\w*\b.{0,20}\b(?:carteira|registrad\w*|clt)|"
                        r"trabalh\w*\b.{0,20}\b(?:carteira|registrad\w*|clt)\b.{0,30}\bantes d\w+ (?:acidente|queda|lesao))\b")
_NAO_E_A_DATA = _re(r"\bseguro desemprego\b|\b(?:10|dez) anos\b|\badvogad\w*\b")
_SO_O_ANO_DITO = _re(r"^(?:(?:foi|la|so|sim|em|no|ano|de|por volta|acho que|eu acho que|mais ou menos|antes do acidente) )*"
                     r"((?:19|20)\d\d)(?: (?:eu acho|acho|mais ou menos|por ai|se nao me engano))?$")
_FAZ_MUITO_TEMPO = _re(r"^(?:(?:ja|faz|fazia|tem|foi|ha|a|isso|sim|la|bem) )*muit[oa]s? (?:tempo|anos)(?: (?:atras|ja|isso|mesmo|que \w+))*$")


def pediu_a_ultima_carteira(historico: list[dict[str, Any]] | None) -> bool:
    """A última pergunta da casa (a "Fica à vontade 😊" no meio não conta) foi a da última carteira antes do acidente."""
    from app.cerebro.extrator import normalizar

    for mensagem in reversed(historico or []):
        texto = str(mensagem.get("texto") or "")
        if mensagem.get("autor") in AUTORES_DA_IA and "?" in texto:
            pergunta = normalizar(texto)
            return bool(_PEDIU_A_CARTEIRA.search(pergunta)) and not _NAO_E_A_DATA.search(pergunta)
    return False


def saida_pela_pergunta(historico: list[dict[str, Any]] | None, novas: list[str],
                        normalizar: Callable[[str], str]) -> tuple[str, Any, str] | None:
    """(chave, valor, trecho) da saída dita numa resposta seca ("2010", "muito tempo atrás")
    à pergunta da última carteira. O ano vale mais que o "faz tempo" do mesmo lote."""
    if not pediu_a_ultima_carteira(historico):
        return None
    falas = [(str(t), normalizar(str(t))) for t in novas or []]
    for texto, normal in falas:
        if achado := _SO_O_ANO_DITO.match(normal):
            return "demissao_ano", int(achado.group(1)), texto
    for texto, normal in falas:
        if _FAZ_MUITO_TEMPO.match(normal):
            return "demissao_ha_muitos_anos", "sim", texto
    return None
