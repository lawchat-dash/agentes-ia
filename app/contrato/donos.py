"""De quem é cada dado do contrato no agente com mais de um modelo (dono, 27/12). Puro: sem banco e sem rede.

A ficha guarda nome_completo, cpf, rg, estado civil... sem dizer de quem são. No BPC quem escreve quase nunca é quem recebe:
- criança: esses dados são da mãe, do pai ou do responsável, e os da criança ficam nos campos "_menor";
- adulto falando por si: são dele;
- adulto com outra pessoa escrevendo (a filha pela mãe): são de quem VAI RECEBER, nunca de quem escreve.

Quando a idade é corrigida no meio da conversa (17 vira 19), os dados continuam na ficha e mudam de dono. Sem isto, o contrato
do rapaz saía com o RG, o estado civil e a profissão da mãe, sem nenhum erro. A única regra disso mora aqui.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from app.contrato import dados as cdados

CRIANCA, ADULTO = "crianca", "adulto"
PROPRIO, OUTRO = "proprio", "outro"
SIM, NAO, NAO_SABE = "sim", "nao", "nao_sabe"

# O que a conversa diz de quem vai receber, além da idade (beneficiario_idade) e da relação (beneficiario_relacao).
FATO_FAIXA = "beneficiario_faixa_idade"
FATO_MAIOR = "beneficiario_maior"      # "já é de maior", "é de menor ainda": sem a idade, diz a faixa
FATO_ASSINA = "titular_assina"         # consegue ler e assinar: sim, nao (sem dizer por quê) ou nao_sabe (não lê, só a digital)
FATO_DECIDE = "titular_decide"         # decide por si: nao = tem curador, está interditado ou outra pessoa decide por ele
FATO_PARENTE = "_quem_recebe"          # como o lead chama quem vai receber ("a sua mãe"), lido das palavras dele
FATO_CPF_DE_QUEM_ESCREVE = "_cpf_de_quem_escreve"      # a filha mandou o CPF dela antes de se saber que é ela quem assina

# Como a conversa chama quem vai receber -> o que quem escreve é dessa pessoa (o parentesco de quem assina a rogo).
COMO_CHAMA = {
    "a sua mãe": "Filho(a)", "o seu pai": "Filho(a)", "a sua filha": "Pai/Mãe", "o seu filho": "Pai/Mãe",
    "a sua esposa": "Cônjuge", "o seu marido": "Cônjuge", "a sua companheira": "Companheiro(a)",
    "o seu companheiro": "Companheiro(a)", "a sua avó": "Neto(a)", "o seu avô": "Neto(a)", "a sua neta": "Avô/Avó",
    "o seu neto": "Avô/Avó", "a sua irmã": "Irmão(ã)", "o seu irmão": "Irmão(ã)", "a sua tia": "Sobrinho(a)",
    "o seu tio": "Sobrinho(a)", "a sua sobrinha": "Tio(a)", "o seu sobrinho": "Tio(a)", "a sua sogra": "Genro/Nora",
    "o seu sogro": "Genro/Nora", "a sua nora": "Sogro(a)", "o seu genro": "Sogro(a)", "a sua cunhada": "Cunhado(a)",
    "o seu cunhado": "Cunhado(a)", "a sua madrasta": "Enteado(a)", "o seu padrasto": "Enteado(a)",
    "a sua enteada": "Padrasto/Madrasta", "o seu enteado": "Padrasto/Madrasta", "a sua prima": "Primo(a)",
    "o seu primo": "Primo(a)",
}
_PELA_RELACAO = {"pai_mae": "Filho(a)", "filho": "Pai/Mãe", "conjuge": "Cônjuge"}

# Fatos que são de uma pessoa (endereço e telefone são da casa) e o campo "_menor" que faz par com cada um.
DO_MENOR = {"nome_completo": "nome_menor", "cpf": "cpf_menor", "nacionalidade": "nacionalidade_menor",
            "naturalidade": "naturalidade_menor", "filiacao": "filiacao_menor"}
DA_PESSOA = (*DO_MENOR, "rg", "estado_civil", "profissao", "email")
DO_ROGO = tuple(cdados.CAMPOS_A_ROGO.values())

_TRATAMENTO = {"dona", "dna", "d", "seu", "sr", "sra", "srta", "senhor", "senhora", "dr", "dra", "a", "o"}
# "Minha mãe", "meu filho": o extrator às vezes guarda o parentesco no lugar do nome.
_NAO_E_NOME = {"minha", "meu", "sua", "nossa", "nosso", "mae", "mainha", "mamae", "pai", "painho", "papai", "filho", "filha",
               "avo", "vo", "vovo", "irma", "irmao", "tia", "tio", "esposa", "esposo", "marido", "mulher", "neto", "neta",
               "sogra", "sogro", "eu", "ele", "ela", "mim", "voce", "bebe", "crianca", "menino", "menina", "propria", "proprio",
               "mesma", "mesmo", "nao", "sim", "sou", "serei", "vou", "aqui", "isso", "titular", "beneficiario", "beneficiaria"}


def nome_proprio(valor: Any) -> str:
    """O primeiro nome, como se escreve ("dona josefa maria" -> "Josefa"). Vazio quando não é nome de gente."""
    for palavra in cdados._texto(valor).split():
        limpa = cdados._sem_acento(palavra).strip(".,;:")
        if limpa in _TRATAMENTO:
            continue
        return palavra.strip(".,;:").capitalize() if len(limpa) > 1 and limpa.isalpha() and limpa not in _NAO_E_NOME else ""
    return ""


def mesmo_nome(um: Any, outro: Any) -> bool:
    primeiro = cdados._sem_acento(nome_proprio(um))
    return bool(primeiro) and primeiro == cdados._sem_acento(nome_proprio(outro))


def idade(fatos: dict[str, Any] | None) -> int | None:
    """A idade de quem vai receber. O bebê de meses é 0, e 0 não é "ninguém disse" (cdados.idade_do_titular lê assim)."""
    dita = str((fatos or {}).get("beneficiario_idade", "")).strip()
    return int(dita) if re.fullmatch(r"\d{1,3}", dita) else None


def menor_de_idade(fatos: dict[str, Any] | None) -> bool | None:
    """True = até 17 anos; None = ninguém disse. A idade dita vale mais que o "já é de maior"."""
    anos = idade(fatos)
    if anos is not None:
        return anos < 18
    dito = {SIM: False, NAO: True}.get(str((fatos or {}).get(FATO_MAIOR) or "").strip().lower())
    # O formulário do anúncio guarda só a faixa ("7 a 11 anos", "18 anos ou mais"): serve se couber toda de um lado.
    numeros = [int(n) for n in re.findall(r"\d{1,3}", str((fatos or {}).get(FATO_FAIXA) or ""))]
    if dito is not None or not numeros:
        return dito
    return False if min(numeros) >= 18 else True if max(numeros) < 18 else None


def faixa(fatos: dict[str, Any] | None) -> str:
    """crianca, adulto ou vazio (ninguém disse a idade)."""
    menor = menor_de_idade(fatos)
    return "" if menor is None else CRIANCA if menor else ADULTO


def quem_fala(fatos: dict[str, Any] | None) -> str:
    """proprio (quem escreve é quem vai receber), outro ou vazio (ninguém disse e os nomes não contam)."""
    fatos = fatos or {}
    relacao = str(fatos.get("beneficiario_relacao") or "").strip().lower()
    if relacao in ("proprio", "próprio"):
        return PROPRIO
    if relacao not in ("", "nao_sabe"):
        return OUTRO
    escreve = fatos.get("nome")
    for quem in ("beneficiario_nome", "nome_menor"):
        if nome_proprio(fatos.get(quem)) and nome_proprio(escreve):
            return PROPRIO if mesmo_nome(fatos.get(quem), escreve) else OUTRO
    return ""                      # o nome completo igual ao de quem escreve não prova nada: pode ter sido pedido à pessoa errada


def nome_de_quem_recebe(fatos: dict[str, Any] | None) -> str:
    """O primeiro nome de quem vai receber quando não é quem escreve. nome_completo só serve se não for o de quem escreve."""
    fatos = fatos or {}
    for chave in ("nome_menor", "beneficiario_nome"):
        if nome := nome_proprio(fatos.get(chave)):
            return nome
    if faixa(fatos) == ADULTO and not mesmo_nome(fatos.get("nome_completo"), fatos.get("nome")):
        return nome_proprio(fatos.get("nome_completo"))
    return ""


def genero(fatos: dict[str, Any] | None) -> str:
    """'a' ou 'o' de quem vai receber, pelas palavras do lead ("minha mãe", "meu avô"); vazio = não dá para saber."""
    return (str((fatos or {}).get(FATO_PARENTE) or " ") + " ")[0].strip()


def como_chamar(fatos: dict[str, Any] | None) -> str:
    """Quem vai receber, para entrar numa frase dita ao lead: "a Josefa", "a sua mãe". Vazio = não sabe."""
    if nome := nome_de_quem_recebe(fatos):
        return f"{genero(fatos)} {nome}".strip()
    return str((fatos or {}).get(FATO_PARENTE) or "")


def de_quem(quem: str) -> str:
    """"a Josefa" -> "da Josefa"; "Josefa" -> "de Josefa"."""
    return ("d" if re.match(r"[ao] ", quem) else "de ") + quem


def parentesco_de_quem_escreve(fatos: dict[str, Any] | None) -> str:
    fatos = fatos or {}
    return COMO_CHAMA.get(str(fatos.get(FATO_PARENTE) or "")) or \
        _PELA_RELACAO.get(str(fatos.get("beneficiario_relacao") or "").strip().lower(), "")


def _dono(fatos: dict[str, Any]) -> str:
    """De quem são os dados sem "_menor": de quem escreve (o responsável, ou o adulto que fala por si) ou de outra pessoa."""
    return PROPRIO if faixa(fatos) == CRIANCA else quem_fala(fatos) if faixa(fatos) == ADULTO else ""


def _dono_pelo_nome(antes: dict[str, Any], depois: dict[str, Any]) -> str:
    """O nome completo guardado diz de quem eram os dados, mesmo que a conversa tenha pedido os da pessoa errada."""
    completo, escreve = antes.get("nome_completo"), antes.get("nome") or depois.get("nome")
    de_quem_escreve = mesmo_nome(completo, escreve)
    de_quem_recebe = any(mesmo_nome(completo, depois.get(c)) for c in ("nome_menor", "beneficiario_nome"))
    return "" if de_quem_escreve == de_quem_recebe else PROPRIO if de_quem_escreve else OUTRO


def do_adulto_representado(fatos: dict[str, Any]) -> dict[str, Any]:
    """Conversa que já ia longe quando o escritório cadastrou os outros modelos: quem recebe é adulto, outra pessoa escreve e os
    dados guardados são dela. {fato: valor certo} ("" = apagar); vazio = nada a acertar."""
    if faixa(fatos) != ADULTO or quem_fala(fatos) != OUTRO:
        return {}
    if not (mesmo_nome(fatos.get("nome_completo"), fatos.get("nome")) or nome_proprio(fatos.get("nome_menor"))):
        return {}
    certos = {c: fatos.get(DO_MENOR.get(c, "")) or "" for c in DA_PESSOA}
    certos.update({c: "" for c in DO_MENOR.values()})
    return {c: v for c, v in certos.items() if str(fatos.get(c) or "") != str(v)}


def acertar_donos(antes: dict[str, Any], depois: dict[str, Any], ditos: Iterable[str] = ()) -> dict[str, Any]:
    """{fato: valor novo} ("" = apagar) quando os dados da ficha mudam de dono; vazio = ninguém mudou.

    17 virou 19 (a mãe escreve pelo filho): o nome e o CPF dele passam para o lugar do titular, e os dela saem. 18 virou 17:
    o contrário. Endereço e telefone ficam (o lead confere no resumo). `ditos`: o que ele disse agora, que nunca é mexido."""
    era, agora = (_dono(antes), faixa(antes)), (_dono(depois), faixa(depois))
    if not agora[0] or era == agora:
        return {}
    ditos, trocas = set(ditos), {}

    def por(chave: str, valor: Any) -> None:
        if chave not in ditos and str(depois.get(chave) or "") != str(valor or ""):
            trocas[chave] = valor or ""

    guardados = _dono_pelo_nome(antes, depois) or era[0]
    # "Na verdade é pro meu outro filho, o Pedro, de 22": os campos "_menor" são do João, não do Pedro.
    de_outro = "beneficiario_nome" in ditos and nome_proprio(depois.get("nome_menor")) \
        and not mesmo_nome(depois.get("nome_menor"), depois.get("beneficiario_nome"))
    if agora[0] == OUTRO:
        for chave in DA_PESSOA:
            do_menor = None if de_outro else depois.get(DO_MENOR.get(chave, ""))
            if guardados == PROPRIO or (do_menor and not depois.get(chave)):
                por(chave, do_menor)
        for chave in DO_MENOR.values():
            por(chave, "")
    elif guardados == OUTRO:
        for chave in DA_PESSOA:
            menor = DO_MENOR.get(chave)
            if agora[1] == CRIANCA and menor and depois.get(chave) and not depois.get(menor) and chave not in ditos:
                por(menor, depois[chave])
            por(chave, "")
    if agora[1] == CRIANCA:
        for chave in (FATO_ASSINA, FATO_DECIDE, *DO_ROGO):
            por(chave, "")
    elif era[1] == ADULTO and era[0]:            # o titular agora é outra pessoa: se ela assina, ninguém disse ainda
        for chave in (FATO_ASSINA, FATO_DECIDE):
            por(chave, "")
    return trocas
