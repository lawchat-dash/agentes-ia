"""Produto Auxílio-Acidente: fatos, regras de qualificação e período de graça.

Tudo aqui é função pura: mesma entrada, mesma saída, sem IA e sem banco.
É o código, e não o modelo, que decide se o lead qualifica e para qual etapa vai.

ATENÇÃO: as regras vieram dos fluxos e prompts atuais e precisam da validação do
advogado responsável antes de irem para produção.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

PRODUTO = "auxilio_acidente"

SIM_NAO = ("sim", "nao")

# Fatos que o extrator pode devolver e os valores aceitos em cada um.
# None = texto livre; "int:a-b" = número inteiro no intervalo.
FATOS: dict[str, tuple[str, ...] | str | None] = {
    "nome": None,
    "acidentado_nome": None,          # AA P29: o nome do acidentado quando quem escreve fala por ele (texto livre)
    "acidente_descricao": None,
    "acidente_mes": "int:1-12",
    "acidente_ano": "int:1950-2100",
    "sequela": ("sim", "nao", "nao_sabe"),
    "sequela_descricao": None,
    "auxilio_doenca": SIM_NAO,
    # empregado_sem_registro (AA P06): trabalhava para patrão ou empresa sem carteira. Vai para a equipe (vínculo que se
    # prova na Justiça), nunca desqualifica e não entra na conta do período de graça.
    "vinculo_na_data": (
        "clt", "empregado_sem_registro", "desempregado", "mei_autonomo_ci", "rural",
        "servidor_estatutario", "nunca_trabalhou", "nao_sabe",
    ),
    "ja_foi_clt": SIM_NAO,
    "aposentado": SIM_NAO,
    # Dono, 17/12 (Sousa & Costa, Fernando 681e4c0d: "já dei entrada na aposentadoria, fiz a perícia, estou só
    # esperando sair"): a aposentadoria já pedida e esperando a resposta também desqualifica (não acumula com o
    # auxílio-acidente). "aposentado" continua só para quem já recebe.
    "aposentadoria_pedida": SIM_NAO,
    # AA P21: quem já recebe o auxílio-acidente por este acidente não segue (o Closer confirma antes; quem decide é a IA).
    "ja_recebe_auxilio_acidente": ("sim", "nao", "nao_sabe"),
    # Dono, 14/12: sem nenhum documento médico da época do acidente o caso não fecha (desqualifica, após confirmar).
    "documento_medico": ("sim", "nao", "nao_sabe"),
    "tem_advogado_no_caso": SIM_NAO,
    "demissao_mes": "int:1-12",
    "demissao_ano": "int:1950-2100",
    "demissao_meses_antes_do_acidente": "int:0-600",   # "uns 8 meses antes"
    "demissao_ha_muitos_anos": SIM_NAO,                # "faz anos", sem número
    "seguro_desemprego": SIM_NAO,
    "contribuiu_por_conta_propria": SIM_NAO,           # carnê, MEI, contribuinte individual
    "dez_anos_contribuicao": ("sim", "nao", "nao_sabe"),  # AA P19: 10 anos de carteira somam 12 meses ao prazo
    "documentos_rurais": SIM_NAO,
    # Dados do contrato (só pedidos na etapa coleta_dados, com a função de contrato ligada).
    "nome_completo": None, "cpf": None, "rg": None, "estado_civil": None, "profissao": None,
    "cep": None, "endereco": None, "numero_casa": None, "complemento": None, "bairro": None,
    "cidade": None, "uf": None, "email": None, "telefone_contrato": None, "nome_menor": None, "cpf_menor": None,
}

SINAIS = ("nao_sabe_ler", "quer_audio", "quer_videochamada", "cliente_antigo", "outro_beneficio",
          "dificuldade_assinatura", "foto_contrato", "muitas_objecoes", "endereco_sem_falar", "contrato_manual")

INTENCOES = (
    "pediu_humano", "pediu_para_parar", "engano",
    "aceitou_honorarios", "recusou", "diz_que_assinou", "confirmou_dados", "pediu_link",
)

# Como perguntar cada fato que falta (orientação para o agente, não texto pronto).
O_QUE_PERGUNTAR: dict[str, str] = {
    "acidente_descricao": "como foi o acidente (o que aconteceu)",
    "acidente_ano": "quando foi o acidente (mês e ano, pode ser aproximado)",
    "acidente_mes": "em que mês foi o acidente, mais ou menos",
    "sequela": "se ficou com alguma sequela ou limitação depois do acidente",
    "vinculo_na_data": "como estava a situação de trabalho na época do acidente (carteira assinada, desempregado, por conta própria, roça...)",
    "aposentado": "se já é aposentado",
    "tem_advogado_no_caso": "se já tem advogado cuidando deste caso",
    "documentos_rurais": "se tem documentos do trabalho na roça (bloco de produtor, contrato, declaração do sindicato...)",
    "demissao_quando": "quando saiu do último emprego de carteira assinada (pode ser aproximado)",
    "demissao_mes": "em que mês saiu do último emprego, mais ou menos",
    "seguro_desemprego": "se recebeu seguro-desemprego quando saiu do emprego",
    "contribuiu_por_conta_propria": "se pagou INSS por conta própria depois de sair (carnê, MEI)",
    "dez_anos_contribuicao": "Somando todos os empregos, você trabalhou de carteira assinada por mais de 10 anos?",
    "nome_completo": "o nome completo, como está no documento",
    "cpf": "o CPF",
    "cep": "o CEP de onde mora",
    "endereco": "o nome da rua ou avenida onde mora",
    "numero_casa": "o número da casa (ou se é sem número)",
    "bairro": "o bairro",
    "cidade": "a cidade",
    "uf": "o estado (a sigla, como MG ou SP)",
    "email": "o e-mail (se tiver)",
    "estado_civil": "o estado civil",
    "profissao": "a profissão",
    "rg": "o RG",
    "telefone_contrato": "o telefone com DDD",
    "nome_menor": "o nome completo do(a) menor",
    "cpf_menor": "o CPF do(a) menor",
}


PERGUNTA_DEZ_ANOS = O_QUE_PERGUNTAR["dez_anos_contribuicao"]

# Guias do extrator para os fatos do Auxílio-Acidente (o mesmo texto no produto pronto e no do catálogo). Conversas reais
# (AA P06, P12, P17, P19, P21): o vínculo de hoje virava o da época, "dei entrada na aposentadoria" virava aposentado,
# DPVAT e auxílio negado viravam auxílio-doença, e o "pecúlio" de quem já recebe passava despercebido.
GUIA_DO_VINCULO = (
    "Só preencha com o que o lead disse sobre o DIA DO ACIDENTE. Fala no presente ou sobre depois do acidente (hoje, "
    "agora, tô trabalhando, abri MEI depois) não preenche. Se tinha carteira na data, é clt mesmo que também fosse MEI. "
    "Também são clt: contrato de experiência, temporário, terceirizado, registrado pela empreiteira, doméstica "
    "registrada. empregado_sem_registro: trabalhava para patrão ou empresa sem carteira (\"não era registrado\", \"iam "
    "assinar\", \"o patrão pagava o INSS pra mim\", doméstica ou cuidadora sem registro, diária para o mesmo patrão). Com "
    "duas respostas seguidas, vale a que fala da época. Pescador ou pescadora artesanal (vive da pesca, com ou sem "
    "carteira de pescador) é rural: segurado especial, igual ao trabalhador da roça (decisão do dono, 10/12). Carteira "
    "assinada DEPOIS do acidente (\"assim que me acidentei assinaram minha carteira\") = empregado_sem_registro. CAT "
    "aberta (\"fizeram a CAT\", \"cati\") = clt, salvo se disse que não era registrado. nao_sabe só quando ele diz que não "
    "sabe o VÍNCULO; \"não lembro o mês nem o ano\" é da data, não do vínculo. \"Não trabalho como MEI\" respondendo à "
    "pergunta da carteira é \"Não, trabalho como MEI\".")
GUIA_DO_AUXILIO_DOENCA = (
    "sim | nao. sim só se o INSS PAGOU por causa DESTE acidente. INPS, encostado, me assistiram ou recebi do INSS = sim. "
    "Recebeu um tempo e depois cortaram ou negaram a prorrogação = sim. Pediu e o INSS negou, recurso negado, DPVAT, "
    "seguro de vida ou privado, indenização da empresa ou atestado de poucos dias sem pagamento do INSS = nao. Auxílio "
    "por outra doença = nao (anote em acidente_descricao). Afastado com a EMPRESA pagando = nao. \"Afastado\" ou "
    "\"parado\" sem dizer que o INSS pagou, \"hoje estou sem trabalhar\" ou um \"sim\" que responde a outra pergunta "
    "(documento, sequela): não preencha. Se o lead disser \"não\" e logo corrigir (\"foi sim, fiquei 3 meses\"), vale a "
    "correção.")
GUIA_DO_APOSENTADO = (
    "sim | nao: recebe aposentadoria HOJE, do próprio lead. Aposentadoria cortada, cessada, suspensa ou perdida = nao. "
    "Dei entrada, estou encaminhando, vou me aposentar, esperando aposentar ou está na justiça = nao. Encostado, afastado "
    "ou auxílio-doença = nao. Aposentadoria de outra pessoa da casa: não preencha. \"Sim\" a \"já pediu aposentadoria?\" "
    "diz que PEDIU, não que recebe: não preencha sim. O pedido de aposentadoria vai em aposentadoria_pedida.")
GUIA_DA_APOSENTADORIA_PEDIDA = (
    "sim | nao: o PRÓPRIO lead já deu entrada na aposentadoria e espera a resposta do INSS (dei entrada, já pedi, está "
    "em análise, fiz a perícia da aposentadoria, estou esperando sair, o benefício foi cancelado para passar para a "
    "aposentadoria). Só pensa em se aposentar, vai pedir um dia, pedido negado ou indeferido, ou aposentadoria de outra "
    "pessoa: não preencha sim.")
GUIA_DO_JA_RECEBE = (
    "sim | nao | nao_sabe. sim quando recebe HOJE, todo mês, o auxílio-acidente (B36/B94) por ESTE acidente. O lead pode "
    "chamar de pecúlio, auxílio vitalício, meio salário, metade do salário até aposentar ou ajuda que paga junto com o "
    "salário. B31/B91, encostado ou afastado é auxílio-doença, não este fato.")
GUIA_DO_DOCUMENTO_MEDICO = (
    "sim | nao | nao_sabe: existe algum documento médico da época do acidente (atestado, receita, exame, raio-x, laudo, "
    "prontuário, ficha do hospital, posto ou UPA), com o lead ou guardado no hospital. sim: tem, mesmo antigo, guardado "
    "com outra pessoa ou só no hospital/posto. nao: diz que não tem nenhum, que não foi ao médico nem ao hospital, ou "
    "\"não\" à pergunta do documento médico. nao_sabe: perdeu e não sabe se o hospital tem, ou vai procurar.")
GUIA_DOS_DEZ_ANOS = ("sim | nao | nao_sabe (somando tudo, contribuiu ou trabalhou de carteira por 10 anos ou mais; "
                     "\"não sei\" = nao_sabe)")

CAMPOS_DE_ANO = ("acidente_ano", "demissao_ano")


def _ano_atual() -> int:
    return datetime.now().year


def _ano_escrito(valor: Any) -> int | None:
    """Ano digitado com erro (AA P04, conversas reais): "202o" = 2020 (letra o no lugar do zero), "20026" = 2026 e
    "20007" = 2007 (um zero a mais, só se o resultado ficar entre 1950 e o ano de hoje), "2.24" = 2024, "2.024" = 2024.
    Ano depois do de hoje não vale (o acidente e a saída do emprego já aconteceram)."""
    texto = re.sub(r"\s+", "", str(valor if valor is not None else "")).lower().replace("o", "0")
    hoje = _ano_atual()
    if achado := re.fullmatch(r"2[.,](\d{2})", texto):
        texto = "20" + achado.group(1)
    texto = re.sub(r"[.,]", "", texto)
    if not texto.isdigit():
        return None
    if len(texto) == 5:
        candidatos = {texto[:i] + texto[i + 1:] for i in range(len(texto) - 1) if texto[i] == texto[i + 1] == "0"}
        validos = [int(c) for c in candidatos if 1950 <= int(c) <= hoje]
        return validos[0] if len(validos) == 1 else None
    numero = int(texto)
    return numero if 1950 <= numero <= hoje else None


def validar_valor(chave: str, valor: Any) -> Any | None:
    """Devolve o valor normalizado, ou None se a chave ou o valor não forem aceitos."""
    if chave not in FATOS:
        return None
    regra = FATOS[chave]
    if chave in ("nome", "acidentado_nome"):
        # 13/12 (lead real, Elson): "eu não tive acidente" virou acidentado_nome. Nome de pessoa passa pela mesma
        # conferência do nome do lead (saudação, frase, relato e tratamento não são nome).
        from app.cerebro.catalogo import nome_valido
        return nome_valido(valor)
    if chave == "uf":
        # Sigla, sempre: "Minas gerais" gravado em uf travava o contrato (cortava "MI") e o CEP não corrigia.
        from app.contrato.dados import normalizar_uf
        return normalizar_uf(valor)
    if regra is None:
        texto = str(valor).strip()
        return texto[:500] if texto else None
    if chave in CAMPOS_DE_ANO:
        return _ano_escrito(valor)
    if isinstance(regra, str) and regra.startswith("int:"):
        minimo, maximo = (int(x) for x in regra[4:].split("-"))
        try:
            numero = int(str(valor).strip())
        except ValueError:
            return None
        return numero if minimo <= numero <= maximo else None
    texto = str(valor).strip().lower()
    return texto if texto in regra else None


@dataclass(frozen=True)
class Regras:
    """Parâmetros que o escritório pode ajustar."""

    prazo_sem_seguro_meses: int = 12
    prazo_com_seguro_meses: int = 24
    acrescimo_dez_anos_meses: int = 12                 # 10 anos ou mais de contribuição (Lei 8.213, art. 15, §1º)
    prazo_maximo_meses: int = 36
    rural_sem_documentos: str = "analise_manual"       # ou "periodo_graca"
    sequela_nao_sabe: str = "analise_manual"           # ou "qualificado"
    perguntar_advogado: bool = True
    # Decisão 2 do dono: no Auxílio-Acidente a aposentadoria não é pergunta do fluxo, só regra (desqualifica quando o
    # lead diz). Fica o campo só para configs antigas: o motor nunca a indica como dado que falta.
    perguntar_aposentado: bool = False


@dataclass(frozen=True)
class Decisao:
    """Resultado de uma função de decisão, gravado junto com o turno."""

    funcao: str
    resultado: str                 # faltam_dados, qualificado, precisa_periodo_graca,
                                   # desqualificado, analise_manual, dentro, fora
    motivo: str = ""
    faltam: tuple[str, ...] = ()
    conta: dict[str, Any] = field(default_factory=dict)

    def como_dict(self) -> dict[str, Any]:
        return {
            "funcao": self.funcao, "resultado": self.resultado, "motivo": self.motivo,
            "faltam": list(self.faltam), "conta": self.conta,
        }


def decidir_qualificacao(fatos: dict[str, Any], regras: Regras = Regras()) -> Decisao:
    f = "decidir_qualificacao"

    # 1. O que desqualifica vale assim que aparece, mesmo com dados faltando.
    if fatos.get("aposentado") == "sim":
        return Decisao(f, "desqualificado", "aposentado")
    if fatos.get("vinculo_na_data") == "servidor_estatutario":
        return Decisao(f, "desqualificado", "servidor_estatutario")
    if fatos.get("tem_advogado_no_caso") == "sim":
        return Decisao(f, "desqualificado", "ja_tem_advogado")
    if fatos.get("sequela") == "nao":
        return Decisao(f, "desqualificado", "sem_sequela")
    if fatos.get("vinculo_na_data") == "nunca_trabalhou":
        return Decisao(f, "desqualificado", "nunca_trabalhou")

    # 2. O que falta perguntar, na ordem da conversa.
    # Sem "aposentado" (decisão 2 do dono, AA P12): ele só desqualifica quando o lead diz (passo 1), nunca é perguntado.
    ordem = ["acidente_descricao", "acidente_ano", "sequela", "vinculo_na_data"]
    if regras.perguntar_advogado:
        ordem.append("tem_advogado_no_caso")
    faltam = [chave for chave in ordem if fatos.get(chave) in (None, "")]
    if fatos.get("vinculo_na_data") == "rural" and fatos.get("documentos_rurais") is None:
        faltam.append("documentos_rurais")
    if faltam:
        return Decisao(f, "faltam_dados", faltam=tuple(faltam))

    # 3. Com tudo respondido, decide.
    if fatos["sequela"] == "nao_sabe" and regras.sequela_nao_sabe != "qualificado":
        return Decisao(f, "analise_manual", "sequela_incerta")

    vinculo = fatos["vinculo_na_data"]
    if vinculo == "clt":
        return Decisao(f, "qualificado", "clt_na_data")
    if vinculo == "empregado_sem_registro":
        # AA P06: sem carteira, mas para patrão ou empresa. O vínculo pode ser reconhecido: a equipe avalia, nunca
        # desqualifica e não é período de graça.
        return Decisao(f, "analise_manual", "empregado_sem_registro")
    if vinculo == "rural":
        if fatos["documentos_rurais"] == "sim":
            return Decisao(f, "qualificado", "rural_com_documentos")
        if regras.rural_sem_documentos == "periodo_graca":
            return Decisao(f, "precisa_periodo_graca", "rural_sem_documentos")
        return Decisao(f, "analise_manual", "rural_sem_documentos")
    if vinculo in ("desempregado", "mei_autonomo_ci"):
        return Decisao(f, "precisa_periodo_graca", vinculo)
    return Decisao(f, "analise_manual", "vinculo_incerto")


def _intervalo_meses_entre_demissao_e_acidente(fatos: dict[str, Any]) -> tuple[int, float] | None:
    """Menor e maior número de meses possíveis entre a demissão e o acidente."""
    if fatos.get("demissao_meses_antes_do_acidente") is not None:
        n = int(fatos["demissao_meses_antes_do_acidente"])
        margem = max(1, round(n * 0.15))               # "uns 8 meses" = de 7 a 9
        return max(0, n - margem), n + margem

    acidente_ano = fatos.get("acidente_ano")
    demissao_ano = fatos.get("demissao_ano")
    if acidente_ano is not None and demissao_ano is not None:
        acidente_mes = fatos.get("acidente_mes")
        demissao_mes = fatos.get("demissao_mes")
        acidente_min = int(acidente_ano) * 12 + (int(acidente_mes) if acidente_mes else 1)
        acidente_max = int(acidente_ano) * 12 + (int(acidente_mes) if acidente_mes else 12)
        demissao_min = int(demissao_ano) * 12 + (int(demissao_mes) if demissao_mes else 1)
        demissao_max = int(demissao_ano) * 12 + (int(demissao_mes) if demissao_mes else 12)
        return max(0, acidente_min - demissao_max), max(0, acidente_max - demissao_min)

    if fatos.get("demissao_ha_muitos_anos") == "sim":
        return 36, float("inf")
    return None


def calcular_periodo_graca(fatos: dict[str, Any], regras: Regras = Regras()) -> Decisao:
    """Diz se o acidente caiu dentro do período de graça depois da demissão.

    Aceita datas aproximadas: decide quando a margem permite e só pede o mês
    quando o caso fica perto do limite. A IA nunca cita esses prazos ao lead.
    """
    f = "calcular_periodo_graca"
    intervalo = _intervalo_meses_entre_demissao_e_acidente(fatos)
    if intervalo is None:
        return Decisao(f, "faltam_dados", faltam=("demissao_quando",))
    menor, maior = intervalo

    seguro = fatos.get("seguro_desemprego")
    # AA P19: 10 anos ou mais de contribuição somam 12 meses ao prazo, até o máximo de 36 (Lei 8.213, art. 15, §§1º e 2º).
    dez_anos = fatos.get("dez_anos_contribuicao")
    acrescimo = regras.acrescimo_dez_anos_meses if dez_anos == "sim" else 0
    prazo_menor = min(regras.prazo_maximo_meses, acrescimo + (
        regras.prazo_com_seguro_meses if seguro == "sim" else regras.prazo_sem_seguro_meses))
    prazo_maior = min(regras.prazo_maximo_meses, acrescimo + (
        regras.prazo_sem_seguro_meses if seguro == "nao" else regras.prazo_com_seguro_meses))
    conta = {
        "meses_minimo": menor,
        "meses_maximo": None if maior == float("inf") else maior,
        "seguro_desemprego": seguro,
        "dez_anos_contribuicao": dez_anos,
        "prazo_aplicado": prazo_menor if seguro in SIM_NAO else None,
    }

    if maior <= prazo_menor:
        return Decisao(f, "dentro", "dentro_do_prazo", conta=conta)

    if menor > prazo_maior:
        # Fora do prazo. Os 10 anos de contribuição ainda podem cobrir: sem saber, pergunta (uma vez, pelo roteiro);
        # "não sei" vai para a equipe. Só quando o acréscimo pode mudar a conta (com a margem de 2 meses abaixo).
        com_dez_anos = min(regras.prazo_maximo_meses, prazo_maior + regras.acrescimo_dez_anos_meses)
        if dez_anos not in ("sim", "nao") and menor <= com_dez_anos + 2:
            if dez_anos == "nao_sabe":
                return Decisao(f, "analise_manual", "dez_anos_incerto", conta=conta)
            return Decisao(f, "faltam_dados", faltam=("dez_anos_contribuicao",), conta=conta)
        if menor <= prazo_maior + 2:
            # Art. 15, §4º: a qualidade de segurado só se perde no dia 16 do 2º mês depois do fim do prazo. Sem o dia,
            # 1 ou 2 meses além do prazo é caso da equipe, nunca "fora".
            return Decisao(f, "analise_manual", "perto_do_limite", conta=conta)
        # Fora do prazo. Antes de desqualificar, confere se contribuiu por conta própria.
        contribuiu = fatos.get("contribuiu_por_conta_propria")
        if contribuiu is None:
            return Decisao(f, "faltam_dados", faltam=("contribuiu_por_conta_propria",), conta=conta)
        if contribuiu == "sim":
            return Decisao(f, "analise_manual", "contribuiu_por_conta_propria", conta=conta)
        return Decisao(f, "fora", "qualidade_de_segurado", conta=conta)

    # Zona de dúvida: falta saber do seguro ou a data está imprecisa.
    if seguro not in SIM_NAO:
        return Decisao(f, "faltam_dados", faltam=("seguro_desemprego",), conta=conta)
    if fatos.get("demissao_mes") is None:
        return Decisao(f, "faltam_dados", faltam=("demissao_mes",), conta=conta)
    if fatos.get("acidente_mes") is None:
        return Decisao(f, "faltam_dados", faltam=("acidente_mes",), conta=conta)
    return Decisao(f, "analise_manual", "perto_do_limite", conta=conta)


# Etapas do funil. As terminais não têm conversa de IA depois da mensagem de passagem.
ETAPAS = ("sdr", "periodo_graca", "closer", "coleta_dados", "analise_manual", "desqualificado")
ETAPAS_TERMINAIS = ("analise_manual", "desqualificado")
# Com a função de contrato ligada: o lead assina pelo link e o contrato assinado encerra a conversa da IA.
ETAPAS_CONTRATO = ("assinatura", "contrato_assinado")
ORDEM_PEDIDO_CONTRATO = ("nome_completo", "cpf", "cep", "endereco", "numero_casa", "bairro", "cidade", "uf")


@dataclass(frozen=True)
class Passo:
    """Para onde o lead vai neste turno e por quê."""

    etapa: str
    motivo: str
    decisoes: tuple[Decisao, ...]
    faltam: tuple[str, ...] = ()


def decidir_etapa(
    etapa_atual: str,
    fatos: dict[str, Any],
    intencoes: dict[str, bool] | None = None,
    regras: Regras = Regras(),
) -> Passo:
    """Transição de etapa decidida só pelos fatos. Só anda para frente."""
    intencoes = intencoes or {}
    decisoes: list[Decisao] = []

    if etapa_atual in ("sdr", "periodo_graca"):
        qualificacao = decidir_qualificacao(fatos, regras)
        decisoes.append(qualificacao)
        if qualificacao.resultado == "desqualificado":
            return Passo("desqualificado", qualificacao.motivo, tuple(decisoes))
        if qualificacao.resultado == "analise_manual":
            return Passo("analise_manual", qualificacao.motivo, tuple(decisoes))
        if qualificacao.resultado == "faltam_dados":
            # Em período de graça, uma pergunta da qualificação ainda pode estar aberta.
            return Passo(etapa_atual, "faltam_dados", tuple(decisoes), qualificacao.faltam)
        if qualificacao.resultado == "qualificado":
            return Passo("closer", qualificacao.motivo, tuple(decisoes))

        # precisa_periodo_graca: já tenta resolver neste mesmo turno.
        periodo = calcular_periodo_graca(fatos, regras)
        decisoes.append(periodo)
        if periodo.resultado == "dentro":
            return Passo("closer", "periodo_de_graca_dentro", tuple(decisoes))
        if periodo.resultado == "fora":
            return Passo("desqualificado", periodo.motivo, tuple(decisoes))
        if periodo.resultado == "analise_manual":
            return Passo("analise_manual", periodo.motivo, tuple(decisoes))
        return Passo("periodo_graca", "faltam_dados", tuple(decisoes), periodo.faltam)

    if etapa_atual == "closer":
        if intencoes.get("aceitou_honorarios"):
            return Passo("coleta_dados", "aceitou_honorarios", ())
        return Passo("closer", "em_andamento", ())

    return Passo(etapa_atual, "sem_mudanca", ())
