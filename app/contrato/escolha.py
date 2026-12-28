"""Qual modelo de contrato vale para ESTE lead: criança, adulto ou a rogo (dono, 27/12). Puro: sem banco e sem rede.

O problema: o produto de BPC tinha um modelo só. O roteiro é bom e fecha tudo, então a conta com o modelo de criança mandava
esse mesmo contrato para um adulto (25 contratos entre 08/12 e 24/12, 17 deles assinados).

A IA entende a conversa e guarda as respostas; a escolha é esta regra fixa em cima delas, pelo CASO do lead e não pelo nome
do produto. No BPC quem recebe quase nunca é quem está escrevendo (a mãe pelo filho, a filha pela mãe idosa), por isso valem a
idade de quem RECEBE e, no adulto que tem outra pessoa falando por ele, se ELE consegue ler e assinar. De quem é cada dado da
ficha fica em app/contrato/donos.py; o lado da conversa (perguntar, ler a resposta, chamar a equipe), em
app/cerebro/caso_do_contrato.py.

- menos de 18 anos                                      -> criança (quem assina é a mãe, o pai ou o responsável)
- 18 ou mais, falando por si ou que lê e assina         -> adulto
- 18 ou mais, decide por si mas não lê ou não assina    -> a rogo (outra pessoa assina no lugar, com duas testemunhas)
- 18 ou mais, com curador ou que não decide por si      -> equipe (sempre foi assim)
- falta saber                                           -> uma pergunta por vez; duas sem resposta clara -> equipe

A idade diz DE QUEM são os dados, por isso vem primeiro. Se ele lê e assina vem por último, logo antes do resumo: o contrato de
adulto e o a rogo usam os mesmos dados do titular, e o a rogo só soma três.

Só vale para o agente com 2 ou 3 modelos (o item do produto tem "casos", app/contrato/modelos.py). Com um modelo só,
`conferir` é exatamente a validação de sempre.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from app.contrato import dados as cdados
from app.contrato import donos
from app.contrato import modelos as cmodelos
from app.contrato.dados import CampoInvalido
from app.contrato.donos import ADULTO, CRIANCA, FATO_ASSINA, FATO_DECIDE, FATO_MAIOR, NAO, NAO_SABE, OUTRO, PROPRIO, SIM

A_ROGO, EQUIPE = "a_rogo", "equipe"
NOMES = {CRIANCA: "Criança ou adolescente", ADULTO: "Adulto", A_ROGO: "A rogo"}
# O que o extrator pode gravar em cada fato do caso (fora disso, não grava).
VALORES = {FATO_MAIOR: (SIM, NAO), FATO_ASSINA: (SIM, NAO, NAO_SABE), FATO_DECIDE: (SIM, NAO)}

# O que pode faltar para escolher o modelo. Não são campos do contrato: cada um é uma pergunta.
FALTA_IDADE, FALTA_QUEM, FALTA_ASSINA, FALTA_DECIDE = "idade", "quem", "assina", "decide"
QUE_DECIDEM = (FALTA_IDADE, FALTA_QUEM, FALTA_ASSINA, FALTA_DECIDE)
FATO_DA_FALTA = {FALTA_IDADE: "beneficiario_idade", FALTA_QUEM: "beneficiario_relacao", FALTA_ASSINA: FATO_ASSINA,
                 FALTA_DECIDE: FATO_DECIDE}
# A pergunta já foi feita duas vezes e ninguém respondeu com clareza: vale o nome do que faltou (app/cerebro/caso_do_contrato.py).
SEM_CLAREZA = "_caso_sem_clareza"
_NAO_FICOU_CLARO = {FALTA_IDADE: "ninguém disse a idade de quem vai receber",
                    FALTA_QUEM: "não ficou claro para quem é o benefício",
                    FALTA_ASSINA: "não ficou claro se quem vai receber lê e assina",
                    FALTA_DECIDE: "não ficou claro se quem vai receber decide por si"}
ROTULOS = {FALTA_IDADE: "idade de quem vai receber", FALTA_QUEM: "para quem é o benefício",
           FALTA_ASSINA: "se quem vai receber consegue ler e assinar",
           FALTA_DECIDE: "se quem vai receber decide as próprias coisas", "rogo_nome": "nome de quem assina por ele(a)",
           "rogo_cpf": "CPF de quem assina por ele(a)", "rogo_parentesco": "parentesco de quem assina por ele(a)",
           "vinculo": "parentesco de quem assina", EQUIPE: "contrato feito pela equipe"}
_DO_TITULAR = "quem vai receber o benefício"
_PEDIR = {FALTA_IDADE: f"a idade de {_DO_TITULAR}", FALTA_QUEM: "para quem é o benefício",
          FALTA_ASSINA: f"se {_DO_TITULAR} consegue ler e assinar",
          FALTA_DECIDE: f"se {_DO_TITULAR} decide as próprias coisas"}

# Condição de saúde em que não ler pode ser não decidir: aí a IA pergunta antes de o a rogo valer (quem não decide por si não
# pode mandar outra pessoa assinar). Nas graves, perguntar se ele lê e assina é perguntar o que a família já contou.
_INTELECTUAL = re.compile(r"autis|\btea\b|asperger|\bdown\b|intelectual|retardo|mental|demenc|alzheimer|esquizofren|"
                          r"nao (?:fala|verbal)")
_GRAVE = re.compile(r"alzheimer|demenc|nao (?:fala|verbal)|\b(?:nivel|suporte|grau) (?:de suporte )?(?:3|tres|iii)\b|"
                    r"\b(?:grave|severo|severa|profundo|profunda)\b")


@dataclass(frozen=True)
class Escolha:
    caso: str = ""          # crianca | adulto | a_rogo | equipe; vazio = ainda falta saber
    falta: str = ""         # idade | quem | assina | decide
    motivo: str = ""        # por quê, em português, para a nota da equipe


# ------------------------------------------------------------------------------------------------ os modelos do agente
def item_do_agente(config: dict[str, Any] | None, id_agente: str | None) -> dict[str, Any] | None:
    """O item de modelo que vale para o agente: o dele vale mais que o padrão do escritório."""
    modelos = [m for m in (config or {}).get("modelos") or [] if m.get("id_modelo")]
    return next((m for m in modelos if id_agente and m.get("id_agente") == id_agente), None) or \
        next((m for m in modelos if m.get("padrao")), None) or (modelos[0] if len(modelos) == 1 else None)


def modelos_por_caso(config: dict[str, Any] | None, id_agente: str | None, bpc: bool = False) -> dict[str, dict[str, Any]]:
    """{caso: modelo} do agente. Vazio = um modelo só (ou nenhum): segue o caminho de sempre. O agente que usa o contrato padrão
    do escritório só herda os casos dele quando também é de BPC (`bpc`): o de acidente não pode passar a perguntar se a pessoa
    lê e assina porque o BPC tem três modelos."""
    item = item_do_agente(config, id_agente)
    if not item or not (bpc or (id_agente and item.get("id_agente") == id_agente)):
        return {}
    casos = item.get("casos")
    casos = {u: casos[u] for u in cmodelos.USOS if isinstance(casos.get(u), dict) and casos[u].get("id_modelo")} \
        if isinstance(casos, dict) else {}
    return casos if len(casos) > 1 else {}


def obrigatorios_do_agente(config: dict[str, Any] | None, id_agente: str | None) -> tuple[str, ...]:
    return tuple((item_do_agente(config, id_agente) or {}).get("obrigatorios") or cdados.OBRIGATORIOS_PADRAO)


# ------------------------------------------------------------------------------------------------ a regra
def _valor(fatos: dict[str, Any], chave: str) -> str:
    return str(fatos.get(chave) or "").strip().lower()


def _anos(idade: int) -> str:
    return "menos de 1 ano" if idade < 1 else "1 ano" if idade == 1 else f"{idade} anos"


def condicao_grave(fatos: dict[str, Any]) -> bool:
    saude = cdados._sem_acento(fatos.get("condicao_saude"))
    return bool(_INTELECTUAL.search(saude) and _GRAVE.search(saude))


def escolher(fatos: dict[str, Any] | None) -> Escolha:
    """O caso do lead pelas respostas guardadas. Não olha quais modelos o escritório tem."""
    fatos = fatos or {}

    def falta(item: str, motivo: str) -> Escolha:
        if _valor(fatos, SEM_CLAREZA) == item:
            return Escolha(EQUIPE, motivo=_NAO_FICOU_CLARO[item] + ", nem depois de perguntar")
        return Escolha(falta=item, motivo=motivo)

    menor, idade = donos.menor_de_idade(fatos), donos.idade(fatos)
    if menor is None:
        return falta(FALTA_IDADE, _NAO_FICOU_CLARO[FALTA_IDADE])
    tem = f"quem vai receber tem {_anos(idade)}" if idade is not None \
        else f"quem vai receber é {'menor' if menor else 'maior'} de idade"
    if menor:
        return Escolha(CRIANCA, motivo=tem)
    assina, decide, fala = _valor(fatos, FATO_ASSINA), _valor(fatos, FATO_DECIDE), donos.quem_fala(fatos)
    if decide == NAO:
        return Escolha(EQUIPE, motivo=f"{tem}, e tem curador ou não decide por si")
    if fala == PROPRIO:
        # Quem fala por si nunca é perguntado se lê e assina. Só muda se ele mesmo contar que não consegue.
        return Escolha(A_ROGO, motivo=f"{tem} e contou que não consegue assinar") if assina == NAO_SABE \
            else Escolha(ADULTO, motivo=tem)
    if not fala:
        return falta(FALTA_QUEM, f"{tem}, e ninguém disse para quem é o benefício")
    if assina == SIM:
        return Escolha(ADULTO, motivo=f"{tem} e lê e assina")
    if assina == NAO_SABE and (decide == SIM or not _INTELECTUAL.search(cdados._sem_acento(fatos.get("condicao_saude")))):
        return Escolha(A_ROGO, motivo=f"{tem} e não lê ou não consegue assinar")
    if assina == NAO and decide == SIM:
        return Escolha(A_ROGO, motivo=f"{tem}, decide por si e não consegue assinar")
    if assina in (NAO, NAO_SABE):
        return falta(FALTA_DECIDE, f"{tem} e não consegue ler e assinar; falta saber se decide por si")
    if not decide and condicao_grave(fatos):
        return falta(FALTA_DECIDE, f"{tem} e tem uma condição que pode impedir de decidir por si")
    return falta(FALTA_ASSINA, f"{tem} e quem está conversando é outra pessoa")


# ------------------------------------------------------------------------------------------------ como o sistema pergunta
def pergunta(item: str, fatos: dict[str, Any] | None = None, dados: dict[str, Any] | None = None) -> str:
    """A pergunta que o sistema faz quando a IA não fez (a IA escreve a dela, com as palavras da conversa). Vazio = o pedido
    comum ("me passa o CPF de...") já serve."""
    fatos, dados = fatos or {}, dados or {}
    proprio = donos.quem_fala(fatos) == PROPRIO
    quem = "" if proprio else donos.como_chamar(fatos)
    if item == FALTA_IDADE:
        return "Quantos anos você tem?" if proprio else f"Quantos anos {quem} tem?" if quem \
            else f"Quantos anos tem {_DO_TITULAR}?"
    if item == FALTA_QUEM:
        return "O benefício é pra você mesmo ou pra outra pessoa?"
    if item == FALTA_ASSINA:
        # Sem a palavra "benefício": o "não" a ela seria lido como "não recebe benefício". Com o motivo: sem ele, soa como dúvida
        # da capacidade da mãe de quem escreve.
        return f"Pra eu fazer o contrato certinho: {quem or 'quem vai receber'} consegue ler e assinar?"
    if item == FALTA_DECIDE:
        return {"a": "E ela mesma decide as coisas dela?", "o": "E ele mesmo decide as coisas dele?"}.get(
            donos.genero(fatos), f"E {quem or 'essa pessoa'} decide as próprias coisas?")
    return _pergunta_do_rogo(item, fatos, dados)


def por_quem(fatos: dict[str, Any]) -> str:
    """"por ela", "por ele" ou, sem saber o gênero, "por Josefa". Quem fala por si: "por você"."""
    if donos.quem_fala(fatos) == PROPRIO:
        return "por você"
    return {"a": "por ela", "o": "por ele"}.get(donos.genero(fatos)) \
        or f"por {donos.nome_de_quem_recebe(fatos) or 'quem vai receber'}"


def _pergunta_do_rogo(item: str, fatos: dict[str, Any], dados: dict[str, Any]) -> str:
    assina, proprio, por = donos.nome_proprio(dados.get("rogo_nome")), donos.quem_fala(fatos) == PROPRIO, por_quem(fatos)
    e_quem_escreve = bool(assina) and not proprio and donos.mesmo_nome(assina, fatos.get("nome"))
    com = "você" if proprio else donos.como_chamar(fatos)
    if item == "rogo_nome":
        if e_quem_escreve:
            return "Então me passa o seu nome completo, por favor?"
        if assina:
            return f"Qual é o nome completo de {assina}, que vai assinar {por}?"
        return "E quem vai assinar por você?" if proprio else f"E quem vai assinar {'no lugar' if por == 'por quem vai receber' else por} é você?"
    if not assina:
        return ""                                    # primeiro o nome: sem ele não dá para dizer de quem é o CPF
    if item == "rogo_cpf":
        return f"Como é você quem vai assinar {por}, me passa o seu CPF, por favor?" if e_quem_escreve \
            else f"Me passa o CPF de {assina}, que vai assinar {por}, por favor?"
    if item == "rogo_parentesco" and com:
        return f"E qual é o seu parentesco com {com}?" if e_quem_escreve else f"E qual é o parentesco de {assina} com {com}?"
    return ""


def _com_o_nome(erro: CampoInvalido, fatos: dict[str, Any]) -> CampoInvalido:
    """"o CPF de quem vai receber o benefício" -> "o CPF da Josefa", quando a conversa já disse quem é."""
    pedir, quem = erro.pedir.replace("por ele(a)", por_quem(fatos)), donos.como_chamar(fatos)
    if quem and donos.quem_fala(fatos) != PROPRIO:
        pedir = pedir.replace(f"de {_DO_TITULAR}", donos.de_quem(quem)).replace(_DO_TITULAR, quem)
    return replace(erro, pedir=pedir)


def _que_falta(item: str, fatos: dict[str, Any]) -> CampoInvalido:
    return _com_o_nome(CampoInvalido(item, _PEDIR[item], pergunta(item, fatos)), fatos)


# ------------------------------------------------------------------------------------------------ os dados que o caso exige
def _fatos_do_caso(fatos: dict[str, Any], caso: str) -> dict[str, Any]:
    """Os fatos como app/contrato/dados.py espera: uma idade que combina com o caso ("já é de maior" não tem número) e, no
    adulto que fala por si, sem os dados de um filho de quem se falou antes."""
    idade = donos.idade(fatos)
    if caso == CRIANCA:                                # o bebê de meses vai como 1: dados.py lê 0 como "sem idade"
        return {**fatos, "beneficiario_idade": max(idade, 1) if idade is not None and idade < 18 else 17}
    fatos = fatos if idade is not None and idade >= 18 else {**fatos, "beneficiario_idade": 18}
    if donos.quem_fala(fatos) != PROPRIO:
        return fatos
    completo = fatos.get("nome_completo")
    de_outro = donos.nome_proprio(completo) and donos.nome_proprio(fatos.get("nome_menor")) and not donos.mesmo_nome(
        completo, fatos.get("nome_menor"))
    return {c: v for c, v in fatos.items() if c not in donos.DO_MENOR.values() or not (
        de_outro or fatos.get(next(p for p, m in donos.DO_MENOR.items() if m == c)))}


def dados_do_caso(fatos: dict[str, Any], caso: str) -> dict[str, str]:
    """Os campos do contrato para este caso, tirados dos fatos do lead."""
    dados = cdados.dados_dos_fatos(_fatos_do_caso(fatos, caso))
    de_quem_recebe = cdados._texto(fatos.get("beneficiario_nome"))
    dito_inteiro = len(de_quem_recebe.split()) >= 3 and bool(donos.nome_proprio(de_quem_recebe))
    if caso == CRIANCA:
        if dito_inteiro and not dados.get("nomecompletomenor"):
            dados["nomecompletomenor"] = de_quem_recebe
        return dados
    if donos.quem_fala(fatos) == OUTRO and not fatos.get("nome_menor"):
        # "nome" é como quem ESCREVE quer ser chamado, nunca o titular; e nome_completo pode ter ficado com o de quem escreve.
        completo = fatos.get("nome_completo")
        if not completo or (donos.mesmo_nome(completo, fatos.get("nome")) and not donos.mesmo_nome(completo, de_quem_recebe)):
            dados.pop("nome", None)
            if dito_inteiro:
                dados["nome"] = de_quem_recebe
    if caso != A_ROGO:
        return dados
    for campo, fato in cdados.CAMPOS_A_ROGO.items():
        if valor := cdados._texto(fatos.get(fato)):
            dados[campo] = valor
    if dados.get("rogo_nome") and donos.quem_fala(fatos) != PROPRIO and donos.mesmo_nome(dados["rogo_nome"], fatos.get("nome")):
        # Quem assina é quem está escrevendo: o parentesco e o CPF dela já podem ter aparecido na conversa.
        for campo, sabido in (("rogo_parentesco", donos.parentesco_de_quem_escreve(fatos)),
                              ("rogo_cpf", cdados._texto(fatos.get(donos.FATO_CPF_DE_QUEM_ESCREVE)))):
            if sabido and not dados.get(campo):
                dados[campo] = sabido
    return dados


def _obrigatorios(modelo: dict[str, Any] | None, caso: str) -> tuple[str, ...]:
    """O que o contrato deste caso precisa ter: o básico e tudo o que o modelo escolhido mostra. No caso sem modelo, o básico
    (a equipe monta o contrato com os dados que a IA juntou)."""
    pedidos = tuple((modelo or {}).get("obrigatorios") or ()) or cdados.OBRIGATORIOS_PADRAO
    pedidos = tuple(dict.fromkeys((*cdados.OBRIGATORIOS_PADRAO, *pedidos)))
    if caso in (ADULTO, A_ROGO):
        pedidos = tuple(dict.fromkeys(cdados._PROPRIO_DO_MENOR.get(c, c) for c in pedidos))
    return pedidos


def campos_do_caso(modelos: dict[str, dict[str, Any]], caso: str) -> tuple[str, ...]:
    """O que aparece no "Falta" do contrato deste lead."""
    return (*_obrigatorios(modelos.get(caso), caso), *(cdados.CAMPOS_A_ROGO if caso == A_ROGO else ()))


def _erros_do_rogo(dados: dict[str, str], fatos: dict[str, Any]) -> list[CampoInvalido]:
    """Quem assina a rogo: outra pessoa, com nome completo, CPF dela e parentesco. Corrige o formato em `dados`."""
    errados = []
    nome = cdados.capitalizar(dados.get("rogo_nome"))
    if len(nome.split()) < 2 or re.search(r"\d", nome) or nome.lower() == str(dados.get("nome") or "").lower():
        errados.append("rogo_nome")
    else:
        dados["rogo_nome"] = nome
    cpf = cdados.formatar_cpf(dados.get("rogo_cpf"))
    if not cpf or cdados._digitos(cpf) == cdados._digitos(dados.get("cpf")):
        errados.append("rogo_cpf")
    else:
        dados["rogo_cpf"] = cpf
    if not dados.get("rogo_parentesco"):
        errados.append("rogo_parentesco")
    return [_com_o_nome(CampoInvalido(c, cdados.PEDIR_A_ROGO[c], pergunta(c, fatos, dados)), fatos) for c in errados]


def validar_do_caso(modelos: dict[str, dict[str, Any]], caso: str, brutos: dict[str, Any], telefone: str | None,
                    fatos: dict[str, Any]) -> tuple[dict[str, str], list[CampoInvalido]]:
    """Os dados prontos (com o caso junto) e o que falta para ESTE modelo. `fatos`: de quem são os dados pedidos."""
    pedidos = _obrigatorios(modelos.get(caso), caso)
    brutos = {k: v for k, v in (brutos or {}).items() if k != "caso"}
    dados, erros = cdados.validar_dados(brutos, telefone, pedidos,
                                        **({"fatos": _fatos_do_caso(fatos, caso)} if caso == CRIANCA else {}))
    if "profissao" in pedidos and not cdados._texto(brutos.get("profissao")):
        # validar_dados completa a profissão com "Não informado" antes de conferir: aqui o modelo mostra, então pergunta.
        erros = erros + [CampoInvalido("profissao", cdados.PEDIR["profissao"])]
    if caso != CRIANCA and donos.quem_fala(fatos) != PROPRIO:
        erros = [_com_o_nome(CampoInvalido(e.campo, cdados.PEDIR_DO_TITULAR.get(e.campo)
                                           or cdados.PEDIR_TITULAR_ADULTO.get(e.campo, e.pedir)), fatos) for e in erros]
    if caso == A_ROGO:
        erros = erros + _erros_do_rogo(dados, fatos)
    # "Não sei a filiação dele": dado que não é essencial não trava o contrato nem sai em branco. (A marca só recebe os campos
    # opcionais de turno._CAMPOS_OPCIONAIS; nome, CPF e endereço nunca entram nela.)
    pendentes = {str(c) for c in (fatos.get(cdados.MARCA_SEM_RESPOSTA) or []) if c}
    faltando = []
    for e in erros:
        if cdados._PROPRIO_DO_MENOR.get(e.campo, e.campo) in pendentes:
            dados[e.campo] = "Não informado"
        else:
            faltando.append(e)
    # O mesmo dado conferido duas vezes (ao confirmar e ao gerar) tem de sair igual: a capitalização mudaria o hash.
    dados = {k: "Não informado" if v.lower() == "não informado" else v for k, v in dados.items()}
    return {**dados, "caso": caso}, faltando


@dataclass(frozen=True)
class Pedido:
    """O contrato na hora de gerar: os dados, o que falta, o caso e o porquê."""
    dados: dict[str, str]
    erros: list[CampoInvalido]
    caso: str
    motivo: str


def do_pedido(modelos: dict[str, dict[str, Any]], pedido: dict[str, Any], fatos: dict[str, Any],
              telefone: str | None) -> Pedido:
    """Entre o "sim" do lead e a geração passam segundos (ou horas, se o assinador caiu). Vale o que está guardado agora: se
    ele corrigiu a idade nesse meio tempo, o caso e os dados são os novos, e se por causa disso falta saber alguma coisa, sai a
    pergunta e não o contrato antigo. Só quando a ficha não tem idade nenhuma vale o que ele confirmou."""
    agora, caso = escolher(fatos), str((pedido or {}).get("caso") or "")
    if agora.caso == EQUIPE:
        return Pedido(dict(pedido or {}), [], EQUIPE, agora.motivo)
    if caso in NOMES and (agora.caso == caso or agora.falta == FALTA_IDADE):
        dados, erros = validar_do_caso(modelos, caso, pedido, telefone, fatos)
        return Pedido(dados, erros, caso, agora.motivo if agora.caso else "")
    dados, erros = conferir(fatos, telefone, modelos=modelos)
    return Pedido(dados, erros, agora.caso, agora.motivo)


def conferir(fatos: dict[str, Any], telefone: str | None, obrigatorios: tuple[str, ...] | list[str] | None = None,
             modelos: dict[str, dict[str, Any]] | None = None) -> tuple[dict[str, str], list[CampoInvalido]]:
    """A conferência dos dados do contrato, a mesma em todo lugar (motor, pipeline, painel). Sem `modelos` (um modelo só) é
    a validação de sempre, sem tirar nem pôr. Com eles, a idade vem antes de qualquer dado e "ele lê e assina?" vem depois de
    todos. O caso da equipe sai com o campo EQUIPE, que nunca é um pedido ao lead."""
    if not modelos:
        return cdados.validar_dados(cdados.dados_dos_fatos(fatos), telefone, obrigatorios or cdados.OBRIGATORIOS_PADRAO, fatos=fatos)
    escolha = escolher(fatos)
    if escolha.falta in (FALTA_IDADE, FALTA_QUEM):
        return cdados.dados_dos_fatos(fatos), [_que_falta(escolha.falta, fatos)]
    if escolha.caso == EQUIPE:
        return dados_do_caso(fatos, ADULTO), [CampoInvalido(EQUIPE, ROTULOS[EQUIPE])]
    if escolha.falta:
        base = ADULTO if ADULTO in modelos else A_ROGO                  # os dados do titular são os mesmos nos dois
        dados, erros = validar_do_caso(modelos, base, dados_do_caso(fatos, ADULTO), telefone, fatos)
        return {k: v for k, v in dados.items() if k != "caso"}, \
            [e for e in erros if e.campo not in cdados.CAMPOS_A_ROGO] + [_que_falta(escolha.falta, fatos)]
    return validar_do_caso(modelos, escolha.caso, dados_do_caso(fatos, escolha.caso), telefone, fatos)


# ------------------------------------------------------------------------------------------------ para o contrato pronto
def caso_dos_dados(dados: dict[str, Any] | None) -> str:
    """O caso de um contrato já feito. O de antes de haver mais de um modelo não tem "caso": sai dos campos que ele levou."""
    dados = dados or {}
    if dados.get("caso") in NOMES:
        return str(dados["caso"])
    if dados.get("nomecompletomenor") or dados.get("cpfdomenor"):
        return CRIANCA
    return A_ROGO if dados.get("rogo_nome") else ADULTO


def quem_assina(dados: dict[str, Any] | None) -> str:
    """O nome de quem recebe o link: no contrato a rogo não é o titular, é quem assina por ele."""
    dados = dados or {}
    return str((dados.get("rogo_nome") if dados.get("caso") == A_ROGO else None) or dados.get("nome") or "")


def nota_da_escolha(modelo: dict[str, Any] | None, dados: dict[str, Any], motivo: str) -> str:
    """A linha da nota interna: qual modelo foi usado, por quê, e o que a equipe ainda precisa olhar."""
    caso = str(dados.get("caso") or "")
    if caso not in NOMES or not modelo:
        return ""
    linhas = [f"📄 Modelo usado: {NOMES[caso]} ({modelo.get('nome') or modelo.get('id_modelo')})."]
    if motivo:
        linhas.append(f"Por quê: {motivo}.")
    if caso == A_ROGO:
        linhas.append(f"Quem assina por ele(a): {dados.get('rogo_nome')}"
                      + (f" ({dados['rogo_parentesco']})" if dados.get("rogo_parentesco") else "") + ".")
    if re.search(r"\b1[67] anos\b", motivo):
        linhas.append("Tem 16 ou 17 anos: confira se ele(a) também precisa assinar.")
    return "\n".join(linhas)


def motivo_sem_modelo(caso: str, modelos: dict[str, dict[str, Any]], motivo: str) -> str:
    """Por que o contrato não saiu e o que fazer (nota e aviso da equipe)."""
    if caso == EQUIPE:
        return f"{motivo}. Este contrato é feito pela equipe (com o curador ou depois de avaliar o caso)."
    tem = " e ".join(f"\"{NOMES[u]}\"" for u in cmodelos.USOS if u in modelos)
    return (f"este contrato é do caso \"{NOMES.get(caso, caso)}\" ({motivo}) e o agente só tem os modelos de {tem}. "
            f"Escolha o modelo \"{NOMES.get(caso, caso)}\" no contrato do produto para a IA passar a mandar sozinha.")


# ------------------------------------------------------------------------------------------------ testemunhas do a rogo
def testemunhas(config: dict[str, Any] | None) -> list[dict[str, str]]:
    """As duas pessoas do escritório que assinam como testemunhas, só as que o assinador em uso aceita e sem repetir.
    ZapSign: nome e e-mail (o convite vai por e-mail). TramitaSign: usuários da conta deles (id_usuario)."""
    tramita = (config or {}).get("provedor") == "tramitasign"
    saida: dict[str, dict[str, str]] = {}
    for t in (config or {}).get("testemunhas") or []:
        if not isinstance(t, dict):
            continue
        limpa = {k: cdados._texto(t.get(k)) for k in ("nome", "email", "cpf", "id_usuario") if cdados._texto(t.get(k))}
        chave = limpa.get("id_usuario") if tramita else limpa.get("nome") and limpa.get("email", "").lower()
        if chave:
            saida.setdefault(chave, limpa)
    return list(saida.values())[:2]


def dados_das_testemunhas(config: dict[str, Any] | None) -> dict[str, str]:
    """Para as variáveis "Testemunha 1", "CPF da testemunha 2" do modelo. Não entram nos dados do lead nem no hash."""
    saida = {}
    for n, t in enumerate(testemunhas(config), start=1):
        saida.update({f"testemunha{n}_{c}": t[c] for c in ("nome", "cpf") if t.get(c)})
    return saida


def motivo_sem_testemunhas(config: dict[str, Any] | None) -> str:
    """O contrato a rogo só vale com as duas testemunhas: sem elas cadastradas ele não sai pela IA ("" = tudo certo)."""
    tem = len(testemunhas(config))
    if tem == 2:
        return ""
    return ("este contrato é a rogo e precisa de duas testemunhas do escritório, mas " + ("só há uma cadastrada" if tem else
            "nenhuma está cadastrada") + ". Escolha as duas no contrato do produto para a IA passar a mandar sozinha.")


def nota_das_testemunhas(config: dict[str, Any] | None) -> str:
    """A linha da nota do contrato a rogo: quem do escritório ainda precisa assinar, ou o que falta cadastrar."""
    quem = [t.get("nome") or t.get("email") or "usuário da conta" for t in testemunhas(config)]
    if len(quem) < 2:
        return ("⚠️ Contrato a rogo precisa de duas testemunhas e "
                + ("só há uma cadastrada" if quem else "não há nenhuma cadastrada")
                + " no contrato do produto. Peça a assinatura delas neste contrato.")
    return f"Falta assinar como testemunha: {quem[0]} e {quem[1]}."
