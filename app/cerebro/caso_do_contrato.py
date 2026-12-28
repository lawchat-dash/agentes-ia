"""O lado da conversa do contrato do BPC com 2 ou 3 modelos (dono, 27/12): criança, adulto e a rogo.

A regra que escolhe o modelo está em app/contrato/escolha.py e de quem é cada dado, em app/contrato/donos.py. Aqui fica o que é da
conversa: ler o que o lead disse de quem vai receber (o extrator de IA interpreta, app/cerebro/leitura_do_caso.py confere), pôr cada
dado com o dono certo, dizer à IA o que perguntar e chamar a equipe no caso que não é da IA.

O turno (app/cerebro/turno.py) chama, nesta ordem: preparar_produto, ler, antes_do_agente e linha. Com um modelo só (`vale` falso)
todas saem na primeira linha: para essas contas nada muda.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from app.cerebro import guia_do_caso, leitura_do_caso
from app.cerebro.leitura_do_caso import ASSINA, CELULAR, CURADOR, DECIDE, DIFICULDADE, IDADE, MOTIVO, NASCIMENTO, QUEM, ROGO, normal
from app.contrato import dados as cdados
from app.contrato import donos, escolha
from app.contrato.donos import ADULTO, CRIANCA, FATO_ASSINA, FATO_DECIDE, FATO_MAIOR, NAO, NAO_SABE, OUTRO, PROPRIO, SIM
from app.contrato.escolha import A_ROGO, EQUIPE

DO_CONTRATO = ("contratos", "assinatura")
IDADE_DO_LEAD = "beneficiario_idade"
RELACAO = "beneficiario_relacao"
DO_CASO = (IDADE_DO_LEAD, RELACAO, FATO_MAIOR, FATO_ASSINA, FATO_DECIDE)
# O que o lead pode dizer que muda o contrato: conta como dado novo na conferência antes de gerar.
FATOS_NOVOS_DO_CASO = (*DO_CASO, *donos.DO_ROGO)

MARCA_RELIDO = "_caso_relido"                    # as falas antigas já foram lidas (uma vez por conversa)
MARCA_IDADE_DA_DATA = "_caso_idade_da_data"      # a data de nascimento não bate com a idade dita: a IA pergunta qual vale
MARCA_EQUIPE = "_caso_da_equipe"                 # a IA já passou este caso para a equipe (motivo): não repete a passagem
MUDOU = "caso_do_contrato_mudou"                 # contexto do turno: o contrato que está com o lead é do caso errado (pipeline)
MOTIVO_DO_CONTRATO = "motivo_do_contrato"        # contexto do turno: por que a equipe foi chamada (nota e aviso)
FRASE_DA_EQUIPE = "Entendi! Nesse caso, a nossa equipe prepara o contrato do jeito certo e fala com você por aqui."

_ITEM = {IDADE: escolha.FALTA_IDADE, QUEM: escolha.FALTA_QUEM, ASSINA: escolha.FALTA_ASSINA, DIFICULDADE: escolha.FALTA_ASSINA,
         CELULAR: escolha.FALTA_ASSINA, MOTIVO: escolha.FALTA_DECIDE, DECIDE: escolha.FALTA_DECIDE, CURADOR: escolha.FALTA_DECIDE}

# Palavras (texto normalizado) que mostram que a fala é mesmo sobre ler e assinar, ou sobre decidir por si. Sem elas, o que a IA
# "leu" foi dedução ("ela tem Alzheimer" não diz que ela não decide) e não vale.
_FALA_DE_ASSINAR = re.compile(
    r"\b(?:ler?|leio|leitura|letra\w*|alfabet\w*|anal?fabet\w*|assin\w*|asin\w*|escrev\w*|nome|dedos?|dedao|digital|polegar|escola|"
    r"estud\w*|ceg[oa]s?|visao|vista|enxerg\w*|mao|maos|bracos?|caneta)\b")
_FALA_DE_DECIDIR = re.compile(
    r"\b(?:decid\w*|resolv\w*|entend\w*|compreend\w*|curador\w*|curatela|interdi\w*|juiz\w*|justica|lucid\w*|reconhec\w*|mand[ao]\w*|"
    r"cabeca|juizo|respond\w*|conscien\w*|nocao)\b")
# Com o link na mão, "com o dedo", "só o nome" e "não consigo assinar" são da tela do celular. Aqui só vale o que é da pessoa.
_NAO_LE_CLARO = re.compile(
    r"\banal?fabet\w*|\b(?:nao|n) (?:sabe|consegue|aprendeu|sabia|sei|aprendi)(?: a)? (?:ler|escrever|assinar o nome)\b|"
    r"\b(?:nao|n) (?:le|leio)\b|\bceg[oa]s?\b|\b(?:perdeu|perdi|sem) (?:a |as |o |os )?(?:mao|maos|visao|bracos?)\b")
_CORRIGE = re.compile(r"\b(?:errei|errad[oa]|engan\w+|na verdade|corrig\w+|quis dizer|quer dizer|digo|alias)\b")
_DE_OUTRO = re.compile(r"\boutr[oa]s? (?:filh\w+|menin\w+|crianca\w*|irm\w+|net\w+)\b|\b(?:mais velh[oa]|mais nov[oa]|cacula)\b|"
                       r"\btambem (?:tenho|tem)\b|\birma?o? del[ea]\b")
_MUDA_PARA_QUEM = re.compile(r"\bna verdade\b|\b(?:e|eh|seria|quero|agora e) (?:pra|pro|para)\b")
_PAPEL = re.compile(r"\b(?:papel|papeis|impress\w*|fisic[oa]s?|presencial\w*|cartorio|correios?|pessoalmente)\b")
_DATA_DE_QUEM = re.compile(r"\bd(?:ele|ela)\b|\btitular\b|\bbeneficiari[oa]\b|\bcrianca\b|\bmenor\b|\bquem vai receber\b|"
                           r"\b(?:do|da) (?:seu|sua) \w+\b")
_NASCEU = re.compile(r"\bnasc\w*|\bdn\b")


def vale(entrada: Any) -> bool:
    """O agente deste lead tem mais de um modelo de contrato."""
    return bool(getattr(entrada, "modelos_contrato", None))


def representado(entrada: Any, fatos: dict[str, Any] | None) -> bool:
    """Quem vai receber é adulto e quem escreve é outra pessoa: os dados do contrato nunca são de quem escreve."""
    return vale(entrada) and donos.faixa(fatos) == ADULTO and donos.quem_fala(fatos) == OUTRO


def preparar_produto(produto: Any, entrada: Any) -> Any:
    """O extrator passa a perguntar de quem vai receber e a saber de quem são os dados."""
    if not vale(entrada) or "casos_do_contrato" not in getattr(produto, "__dataclass_fields__", {}):
        return produto
    return replace(produto, casos_do_contrato=tuple(entrada.modelos_contrato),
                   situacao_do_contrato=guia_do_caso.situacao(entrada.fatos))


def partes_do_auditor(entrada: Any, partes: dict[str, tuple[str, ...]] | None) -> dict[str, tuple[str, ...]] | None:
    return {**partes, "contrato_manual": guia_do_caso.AUDITOR_DO_CONTRATO_MANUAL} if partes and vale(entrada) else partes


# ------------------------------------------------------------------------------------------------ a fala e a pergunta
def _falas_do(textos: Any) -> list[str]:
    """O que o lead escreveu ou disse, sem a descrição da foto, o documento lido nem a fala encaminhada de outra pessoa."""
    from app.cerebro.extrator import sem_conteudo_de_midia, sem_fala_encaminhada

    limpas = [sem_fala_encaminhada(sem_conteudo_de_midia(str(t or ""))) for t in textos or []]
    return [t for t in limpas if normal(t)]


def _bloco_da_casa(entrada: Any) -> list[str]:
    from app.cerebro.turno import _ultimo_bloco_sem_o_lead

    return _ultimo_bloco_sem_o_lead(entrada.historico)


def _pedido(entrada: Any) -> str:
    from app.cerebro.turno import _trecho_do_pedido, _ultima_pergunta_da_ia

    return _trecho_do_pedido(_ultima_pergunta_da_ia(entrada))


def _onde(trecho: Any, falas: list[str]) -> str:
    """A mensagem de agora em que o trecho está ("" = veio de uma foto ou de uma fala antiga)."""
    alvo = normal(trecho)
    inteiras = [f for f in falas if alvo and alvo in normal(f)]
    return inteiras[0] if inteiras else " ".join(falas) if alvo and alvo in normal(" ".join(falas)) else ""


def _trocas(entrada: Any) -> list[tuple[list[str], list[str]]]:
    """A conversa em pares (o que a casa mandou, o que o lead respondeu). O último par é o de agora."""
    from app.cerebro.turno import _conversa_toda

    trocas: list[tuple[list[str], list[str]]] = []
    casa: list[str] = []
    lead: list[str] = []
    for mensagem in _conversa_toda(entrada):
        texto = str(mensagem.get("texto") or "")
        if mensagem.get("autor") == "lead":
            lead.append(texto)
            continue
        if lead:
            trocas.append((casa, lead))
            casa, lead = [], []
        casa.append(texto)
    if lead:
        trocas.append((casa, lead))
        casa = []
    return [*trocas, (casa, [str(t or "") for t in entrada.novas or []])]


def _perguntou(casa: list[str], item: str) -> bool:
    return any(_ITEM.get(assunto) == item for texto in casa for assunto in leitura_do_caso.perguntas(texto))


# ------------------------------------------------------------------------------------------------ ler o turno
@dataclass
class _Leitura:
    entrada: Any
    extracao: Any
    saida: Any
    falas: list[str]
    pergunta: leitura_do_caso.Pergunta
    na_assinatura: bool
    do_sistema: dict[str, Any]

    @property
    def fatos(self) -> dict[str, Any]:
        """O que se sabe agora: a ficha, o que a IA leu neste turno e o que o sistema já desfez."""
        return {**self.entrada.fatos, **{f.chave: f.valor for f in self.extracao.fatos}, **self.do_sistema}

    @property
    def texto(self) -> str:
        return normal(" \n ".join(self.falas))

    def sem(self, *chaves: str) -> dict[str, Any]:
        """Os fatos com o valor de antes deste turno nestas chaves (a leitura do código não pode ver a da IA)."""
        return {**self.fatos, **{c: self.entrada.fatos.get(c) for c in chaves}}

    def da_ia(self, chave: str) -> Any:
        return next((f for f in reversed(self.extracao.fatos) if f.chave == chave and f.valor not in (None, "")), None)

    def tirar(self, chave: str, motivo: str = "") -> None:
        fato = self.da_ia(chave)
        self.extracao.fatos[:] = [f for f in self.extracao.fatos if f.chave != chave]
        if fato is not None and motivo:
            self.anotar(f"{chave} = {fato.valor} não vale: {motivo}.", valor=str(fato.valor), trecho=str(fato.trecho)[:200])

    def por(self, chave: str, valor: Any, trecho: Any) -> None:
        from app.cerebro.extrator import FatoExtraido

        self.extracao.fatos[:] = [f for f in self.extracao.fatos if f.chave != chave]
        self.do_sistema.pop(chave, None)
        if str(self.entrada.fatos.get(chave, "")) != str(valor):
            self.extracao.fatos.append(FatoExtraido(chave, valor, " ".join(str(trecho or "").split())[:200]))

    def apagar(self, chave: str) -> None:
        """O que se sabia deixou de valer: volta a faltar, e a IA pergunta."""
        self.tirar(chave)
        if self.entrada.fatos.get(chave) not in (None, ""):
            self.do_sistema[chave] = ""

    def anotar(self, texto: str, **detalhe: Any) -> None:
        from app.cerebro.turno import _evento

        self.saida.eventos.append(_evento("caso_do_contrato", "info", "lawchat", texto, **detalhe))


def ler(entrada: Any, extracao: Any, saida: Any) -> list[dict[str, Any]]:
    """Confere o que a IA leu de quem vai receber e completa com a leitura do código. Mexe em `extracao` (é o que vira fato do
    lead); devolve os fatos do sistema, que o turno grava depois. Na dúvida não grava: perguntar de novo custa uma mensagem, e o
    contrato errado custa o cliente."""
    if not vale(entrada):
        return []
    leitura = _Leitura(entrada, extracao, saida, _falas_do(entrada.novas), leitura_do_caso.perguntado(_bloco_da_casa(entrada)),
                       (entrada.etapa or "") == "assinatura", {})
    _sem_resposta_de_outro_assunto(leitura)
    _para_quem(leitura)
    _idade(leitura)
    _maior(leitura)
    _assina_e_decide(leitura)
    _quem_assina_por_ele(leitura)
    _como_chama(leitura)
    _contrato_manual(leitura)
    return [{"chave": c, "valor": v, "trecho": "(caso do contrato)", "fonte": "sistema"} for c, v in leitura.do_sistema.items()]


def _sem_resposta_de_outro_assunto(t: _Leitura) -> None:
    """"A sua mãe consegue ler e assinar?" + "não": o código da resposta curta liga o "não" a um fato do roteiro (já recebe
    benefício = não). Resposta à pergunta do caso só vale para o caso."""
    for item in list(t.extracao.resolvidos):
        if item.get("chave") not in DO_CASO and leitura_do_caso.perguntas(item.get("pergunta")):
            t.extracao.resolvidos.remove(item)
            t.extracao.fatos[:] = [f for f in t.extracao.fatos
                                   if not (f.chave == item.get("chave") and f.valor == item.get("valor"))]


def _para_quem(t: _Leitura) -> None:
    if QUEM in t.pergunta.assuntos and t.da_ia(RELACAO) is None and leitura_do_caso.pra_mim(t.falas) \
            and t.entrada.fatos.get(RELACAO) in (None, "", "nao_sabe"):
        t.por(RELACAO, PROPRIO, " ".join(t.falas))


def _idade(t: _Leitura) -> None:
    conhecida = donos.idade(t.entrada.fatos)
    antes = t.sem(IDADE_DO_LEAD)
    da_ia, dela, motivo = t.da_ia(IDADE_DO_LEAD), None, ""
    if da_ia is not None:
        onde, valor = _onde(da_ia.trecho, t.falas), donos.idade({IDADE_DO_LEAD: da_ia.valor})
        if not onde and (conhecida is not None or (t.entrada.etapa or "") in DO_CONTRATO):
            # O RG da mãe numa foto, ou o "17" de antes de o lead corrigir: só as palavras de agora mudam a idade.
            motivo = "não está no que o lead escreveu agora"
        elif valor is not None:
            dela = leitura_do_caso.idade_certa(onde or da_ia.trecho, valor, antes)
            motivo = "o número é de outra coisa" if dela is None else ""
    lida = leitura_do_caso.ler(t.pergunta, t.falas, antes, t.na_assinatura).get(IDADE_DO_LEAD)
    if dela is not None and lida and (dela < 18) != (lida[0] < 18):
        t.anotar(f"A idade ficou em dúvida ({dela} ou {lida[0]}): a IA pergunta de novo.")
        t.apagar(IDADE_DO_LEAD)
        return
    nova = dela if dela is not None else lida[0] if lida else None
    if nova is not None and conhecida is not None and (nova < 18) != (conhecida < 18) and _DE_OUTRO.search(t.texto) \
            and not _MUDA_PARA_QUEM.search(t.texto) and not _CORRIGE.search(t.texto):
        nova, motivo = None, "é a idade de outra pessoa da família"
    if nova is None:
        t.tirar(IDADE_DO_LEAD, motivo)
        _pela_data(t, conhecida)
        return
    t.por(IDADE_DO_LEAD, nova, da_ia.trecho if dela is not None else lida[1])
    _data_antiga_nao_vale(t, nova < 18)


def _data_antiga_nao_vale(t: _Leitura, menor: bool) -> None:
    """turno._idade_pela_data refaz a idade em todo turno pela data guardada: se o lead corrigiu para o outro lado dos 18, a data
    guardada (a do irmão, a digitada errado) não vale mais."""
    from app.cerebro.turno import MARCA_NASCIMENTO

    guardada = str(t.entrada.fatos.get(MARCA_NASCIMENTO) or "")
    if guardada and (anos := leitura_do_caso.idade_pela_data("/".join(reversed(guardada.split("-"))), _hoje(t.entrada))) is not None \
            and (anos < 18) != menor:
        t.do_sistema[MARCA_NASCIMENTO] = ""
    if t.entrada.fatos.get(MARCA_IDADE_DA_DATA) not in (None, ""):
        t.do_sistema[MARCA_IDADE_DA_DATA] = ""


def _hoje(entrada: Any) -> Any:
    from app.cerebro import contexto

    return contexto.agora_em_brasilia(entrada.agora).date()


def _pela_data(t: _Leitura, conhecida: int | None) -> None:
    """A data de nascimento de quem vai receber diz a idade quando ninguém disse. Quando ela contradiz a idade dita, a IA pergunta
    qual vale: data digitada errado não pode trocar o contrato sozinha."""
    guardada = t.entrada.fatos.get(MARCA_IDADE_DA_DATA)
    if guardada not in (None, ""):
        t.do_sistema[MARCA_IDADE_DA_DATA] = ""
        if leitura_do_caso.concorda(t.falas):
            t.por(IDADE_DO_LEAD, int(guardada), " ".join(t.falas))
            return
    datas = [(anos, f) for f in t.falas if (anos := leitura_do_caso.idade_pela_data(f, _hoje(t.entrada))) is not None]
    if len(datas) != 1 or not _data_e_de_quem_recebe(t, datas[0][1]):
        return
    anos, fala = datas[0]
    if conhecida is None and donos.menor_de_idade(t.sem(IDADE_DO_LEAD)) in (None, anos < 18):
        t.por(IDADE_DO_LEAD, anos, fala)
    elif (anos < 18) != donos.menor_de_idade(t.sem(IDADE_DO_LEAD)):
        t.do_sistema[MARCA_IDADE_DA_DATA] = anos
        t.anotar(f"A data de nascimento dá {anos} anos e a idade dita foi {conhecida}: a IA pergunta qual vale.")


def _data_e_de_quem_recebe(t: _Leitura, fala: str) -> bool:
    fala_do_proprio = donos.quem_fala(t.fatos) == PROPRIO
    pedidos = leitura_do_caso.frases_sobre(_bloco_da_casa(t.entrada), NASCIMENTO)
    texto = normal(fala)
    if any(re.search(r"\bassina(?:r|ndo)?\b", p) for p in pedidos) or re.search(r"\b(?:minha|meu nascimento|eu nasci)\b", texto) \
            and not fala_do_proprio:
        return False
    if fala_do_proprio:
        return bool(pedidos or _NASCEU.search(texto))
    nome = normal(donos.nome_de_quem_recebe(t.fatos))
    de_quem = any(_DATA_DE_QUEM.search(p) or (nome and re.search(rf"\b{re.escape(nome)}\b", p)) for p in pedidos)
    return de_quem or bool(not pedidos and _NASCEU.search(texto) and (
        _DATA_DE_QUEM.search(texto) or re.search(r"\b(?:ele|ela)\b", texto) or donos.faixa(t.fatos) == ADULTO))


def _maior(t: _Leitura) -> None:
    """"Já é de maior", "é de menor ainda": a faixa sem a idade."""
    if t.da_ia(IDADE_DO_LEAD) is not None:
        t.tirar(FATO_MAIOR)                              # a idade dita agora vale mais
        return
    da_ia = t.da_ia(FATO_MAIOR)
    dela = str(da_ia.valor) if da_ia is not None and _onde(da_ia.trecho, t.falas) else ""
    lida = leitura_do_caso.ler(t.pergunta, t.falas, t.sem(FATO_MAIOR), t.na_assinatura).get(FATO_MAIOR)
    if dela and lida and dela != lida[0]:
        t.anotar("Não ficou claro se quem vai receber é maior de idade: a IA pergunta a idade.")
        t.apagar(FATO_MAIOR)
        return
    valor, conhecida = dela or (lida[0] if lida else ""), donos.idade(t.entrada.fatos)
    if not valor:
        t.tirar(FATO_MAIOR)
    elif conhecida is None or t.do_sistema.get(IDADE_DO_LEAD) == "":
        t.por(FATO_MAIOR, valor, da_ia.trecho if dela else lida[1])
    elif (valor == SIM) == (conhecida >= 18) or not (lida or IDADE in t.pergunta.assuntos or _CORRIGE.search(t.texto)):
        t.tirar(FATO_MAIOR)                              # não acrescenta nada, ou é de outra pessoa ("a mais velha já é de maior")
    else:
        t.apagar(IDADE_DO_LEAD)                          # "não, ele já é de maior": a idade de antes estava errada
        _data_antiga_nao_vale(t, valor == NAO)
        t.por(FATO_MAIOR, valor, da_ia.trecho if dela else lida[1])


def _tem_prova(t: _Leitura, fato: Any) -> bool:
    """O que a IA leu sobre assinar ou decidir está nas palavras do lead, ou responde à pergunta disso."""
    onde, ultima = _onde(fato.trecho, t.falas), t.pergunta.ultima
    if not onde and t.entrada.fatos.get(fato.chave) not in (None, ""):
        return False                                     # fala antiga não muda o que já se sabe
    texto = normal(onde or fato.trecho)
    if fato.chave == FATO_ASSINA:
        if t.na_assinatura and fato.valor != SIM:
            return bool(_NAO_LE_CLARO.search(texto))
        return bool(_FALA_DE_ASSINAR.search(texto)) or ultima in (ASSINA, DIFICULDADE, MOTIVO) \
            or (ultima == CELULAR and fato.valor == SIM)
    if _FALA_DE_DECIDIR.search(texto):
        return True
    if ultima == CURADOR:                                # não ter curador não prova que ele decide, nem o contrário
        return fato.valor == NAO and not re.match(r"(?:nao|n)\b", texto)
    return ultima in (DECIDE, MOTIVO)


def _assina_e_decide(t: _Leitura) -> None:
    if donos.faixa(t.fatos) == CRIANCA:                  # de criança ninguém precisa saber se lê, assina ou decide
        for chave in (FATO_ASSINA, FATO_DECIDE, *donos.DO_ROGO):
            t.tirar(chave)
        return
    lidos = leitura_do_caso.ler(t.pergunta, t.falas, t.sem(FATO_ASSINA, FATO_DECIDE), t.na_assinatura)
    for chave in (FATO_ASSINA, FATO_DECIDE):
        da_ia, lida = t.da_ia(chave), lidos.get(chave)
        if da_ia is not None and not _tem_prova(t, da_ia):
            t.tirar(chave, "não está nas palavras do lead")
            da_ia = None
        if da_ia is not None and lida and str(da_ia.valor) != lida[0] and {str(da_ia.valor), lida[0]} != {NAO, NAO_SABE}:
            t.anotar(f"Não ficou claro {escolha.ROTULOS[_ITEM[ASSINA if chave == FATO_ASSINA else DECIDE]]}: a IA pergunta de novo.",
                     trecho=" ".join(t.falas)[:200])
            t.apagar(chave)
        elif lida:
            t.por(chave, lida[0], lida[1])
        elif da_ia is not None:
            t.por(chave, da_ia.valor, da_ia.trecho)


def _quem_assina_por_ele(t: _Leitura) -> None:
    """"E quem vai assinar por ela é você?" -> "sim": o nome é o de quem está escrevendo."""
    if donos.faixa(t.fatos) != ADULTO or not leitura_do_caso.eu_assino(t.pergunta, t.falas):
        return
    da_ia = t.da_ia("rogo_nome")
    if da_ia is not None and len(str(da_ia.valor).split()) > 1:
        return                                           # "sou eu, Ana Paula da Silva"
    if nome := cdados._texto(t.fatos.get("nome") or donos.nome_proprio((t.entrada.fatos_sistema or {}).get("nome"))):
        t.por("rogo_nome", nome, " ".join(t.falas))


def _como_chama(t: _Leitura) -> None:
    """"É pra minha mãe": as perguntas saem com "a sua mãe" até a conversa dizer o nome."""
    atual, mudou = t.entrada.fatos.get(donos.FATO_PARENTE), t.da_ia(RELACAO) is not None
    if atual and not mudou:
        return
    if chamado := leitura_do_caso.quem_recebe(t.falas, t.fatos):
        t.do_sistema[donos.FATO_PARENTE] = chamado
    elif atual:
        t.do_sistema[donos.FATO_PARENTE] = ""


def _contrato_manual(t: _Leitura) -> None:
    """O sinal tira a IA da conversa. Do adulto que não lê ou tem curador quem cuida é a regra do contrato; para ele, o sinal só
    vale quando o lead pede o contrato de papel."""
    if "contrato_manual" not in t.extracao.sinais or donos.faixa(t.fatos) == CRIANCA or _PAPEL.search(t.texto):
        return
    if donos.faixa(t.fatos) == ADULTO or _FALA_DE_ASSINAR.search(t.texto) or _FALA_DE_DECIDIR.search(t.texto):
        t.extracao.sinais = [s for s in t.extracao.sinais if s != "contrato_manual"]
        t.anotar("Contrato manual não vale aqui: quem escolhe o contrato deste adulto é a regra dos modelos.", trecho=t.texto[:200])


# ------------------------------------------------------------------------------------------------ não sabe ler: de quem se fala?
_PRIMEIRA_PESSOA = re.compile(r"\b(?:eu|sou|sei|leio|consigo|aprendi|entendo|conheco|enxergo|mim|tenho|to|tou|estou|minha (?:vista|visao))\b")
_NAO_LE = re.compile(r"\b(?:nao|n|nem|mal|pouco|dificuldade|anal?fabet\w*)\b")
_DE_LEITURA = re.compile(r"\b(?:ler?|leio|leitura|letra\w*|escrev\w*|escrit\w*|anal?fabet\w*|enxerg\w*|mensage\w*|vista|visao|audio\w*)\b")
_DE_ELE_OU_ELA = re.compile(r"\b(?:ele|ela|dele|dela)\b")


def quem_escreve_nao_le(entrada: Any) -> bool:
    """Quem está escrevendo disse que ELE não lê ("eu também não sei ler", "não entendo essas letras")."""
    for fala in _falas_do(entrada.novas):
        for parte in re.split(r"[.!?,;\n]|\b(?:mas|porém)\b", fala):
            texto = normal(parte)
            if _PRIMEIRA_PESSOA.search(texto) and _NAO_LE.search(texto) and _DE_LEITURA.search(texto) \
                    and not _DE_ELE_OU_ELA.search(texto):
                return True
    return False


def nao_le_e_de_quem_recebe(entrada: Any) -> bool:
    """Quem não lê é a pessoa que vai receber (é o contrato a rogo), não quem está escrevendo: a IA não sai da conversa."""
    if not vale(entrada) or donos.quem_fala(entrada.fatos) == PROPRIO or quem_escreve_nao_le(entrada):
        return False
    from app.cerebro.turno import _OUTRA_PESSOA

    if leitura_do_caso.perguntado(_bloco_da_casa(entrada)).ultima in (ASSINA, DIFICULDADE, MOTIVO, DECIDE, CELULAR, CURADOR):
        return True
    texto = normal(" ".join(_falas_do(entrada.novas)))
    return bool(_FALA_DE_ASSINAR.search(texto)) and (donos.quem_fala(entrada.fatos) == OUTRO or bool(_OUTRA_PESSOA.search(texto)))


# ------------------------------------------------------------------------------------------------ antes de a IA responder
def _gravar(saida: Any, chave: str, valor: Any, trecho: Any = "(caso do contrato)", fonte: str = "sistema") -> None:
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != chave]
    saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": " ".join(str(trecho or "").split())[:200], "fonte": fonte})
    saida.fatos_depois[chave] = valor


def _ditos_agora(saida: Any) -> list[str]:
    return [str(f.get("chave")) for f in saida.fatos_novos if f.get("fonte") != "sistema" and f.get("valor") not in (None, "")]


def antes_do_agente(entrada: Any, produto: Any, saida: Any) -> tuple[Any, Any, Any]:
    """Os dados com o dono certo e o caso resolvido, antes de a IA escrever. Devolve (entrada, produto, saida pronta ou None)."""
    if not vale(entrada):
        return entrada, produto, None
    etapa = entrada.etapa or produto.etapa_inicial()
    _reler(entrada, saida, etapa)
    for chave, valor in donos.acertar_donos(entrada.fatos, saida.fatos_depois, _ditos_agora(saida)).items():
        _gravar(saida, chave, valor, "(mudou de quem são os dados)")
    if representado(entrada, saida.fatos_depois):
        _nomes(entrada, saida)
        _cpfs(entrada, saida)
    if etapa not in DO_CONTRATO:
        return entrada, produto, None
    _sem_clareza(entrada, saida)
    if etapa == "assinatura":
        entrada, produto = _caso_mudou(entrada, produto, saida)
        if not saida.contexto.get(MUDOU):                # o contrato que está com o lead segue valendo: nada a passar
            return entrada, produto, None
    return entrada, produto, _da_equipe(entrada, saida)


def _reler(entrada: Any, saida: Any, etapa: str) -> None:
    """O que o lead contou antes de o escritório cadastrar o segundo modelo ("ela é analfabeta", dito na qualificação). Uma vez, só
    pela leitura do código: a IA já leu a conversa inteira, e aqui um erro escolheria o contrato."""
    if etapa not in DO_CONTRATO or saida.fatos_depois.get(MARCA_RELIDO):
        return
    _gravar(saida, MARCA_RELIDO, True)
    achados: dict[str, tuple[Any, str]] = {}
    parente = ""
    for casa, lead in _trocas(entrada)[:-1]:
        falas = _falas_do(lead)
        achados.update(leitura_do_caso.ler(leitura_do_caso.perguntado(casa), falas, saida.fatos_depois))
        parente = parente or leitura_do_caso.quem_recebe(falas, saida.fatos_depois)
    achados.pop(IDADE_DO_LEAD, None)                    # idade antiga pode ter sido corrigida: só a ficha e o lead dizem
    if donos.idade(saida.fatos_depois) is not None:
        achados.pop(FATO_MAIOR, None)
    for chave, (valor, trecho) in achados.items():
        if saida.fatos_depois.get(chave) in (None, ""):
            _gravar(saida, chave, valor, trecho)
    if parente and not saida.fatos_depois.get(donos.FATO_PARENTE):
        _gravar(saida, donos.FATO_PARENTE, parente)
    for chave, valor in donos.do_adulto_representado(saida.fatos_depois).items():
        if etapa != "assinatura" and chave not in _ditos_agora(saida):
            _gravar(saida, chave, valor, "(eram de quem está conversando)")


def _novo_do_lead(saida: Any, chave: str) -> dict[str, Any] | None:
    return next((f for f in reversed(saida.fatos_novos) if f.get("chave") == chave and f.get("fonte") != "sistema"
                 and f.get("valor") not in (None, "")), None)


def _nomes(entrada: Any, saida: Any) -> None:
    """O nome completo que chegou agora é da pessoa que a casa pediu: de quem vai receber, de quem escreve ou de quem assina."""
    from app.cerebro.turno import _desfaz_do_lead

    novo = _novo_do_lead(saida, "nome_completo")
    if novo is None:
        return
    fatos, valor, trecho = saida.fatos_depois, str(novo["valor"]), novo.get("trecho")
    dono = leitura_do_caso.dono_do_pedido(_pedido(entrada), {**fatos, "nome_completo": entrada.fatos.get("nome_completo")})
    if dono == leitura_do_caso.RECEBE:
        if not donos.mesmo_nome(fatos.get("beneficiario_nome"), valor):
            _gravar(saida, "beneficiario_nome", valor, trecho)
        return
    de_quem_escreve = donos.mesmo_nome(valor, fatos.get("nome")) and not donos.mesmo_nome(valor, fatos.get("beneficiario_nome"))
    if dono == ROGO or (dono == leitura_do_caso.ESCREVE and de_quem_escreve and donos.mesmo_nome(fatos.get("rogo_nome"), valor)):
        _desfaz_do_lead(entrada, saida, "nome_completo")
        _gravar(saida, "rogo_nome", valor, trecho, "extrator")
    elif de_quem_escreve:
        _desfaz_do_lead(entrada, saida, "nome_completo")     # a filha deu o nome dela: o contrato é da mãe
    elif not fatos.get("beneficiario_nome"):
        _gravar(saida, "beneficiario_nome", valor, trecho)


def _cpfs(entrada: Any, saida: Any) -> None:
    """Cada CPF com o dono certo. CPF de dono duvidoso nunca passa por cima de um que já conferiu."""
    from app.cerebro.turno import _LETRA_O_NO_NUMERO, _cpf_ditado, _desfaz_do_lead

    fatos, pedido = saida.fatos_depois, _pedido(entrada)
    falas = [_LETRA_O_NO_NUMERO.sub("0", f) for f in _falas_do(entrada.novas)]
    achados = leitura_do_caso.donos_dos_cpfs(falas, pedido, fatos) or [
        (cdados.formatar_cpf(c), leitura_do_caso.dono_do_pedido(pedido, fatos)) for c in _cpf_ditado(entrada, saida)]
    if not achados:
        return
    numeros = {cdados._digitos(cpf) for cpf, _ in achados}
    for chave in ("cpf", "cpf_menor", "rogo_cpf"):
        if (novo := _novo_do_lead(saida, chave)) and cdados._digitos(novo["valor"]) in numeros:
            _desfaz_do_lead(entrada, saida, chave)
    for cpf, dono in achados:
        e_o_do_titular = cdados.cpf_valido(fatos.get("cpf"))
        if dono == ROGO:
            chave = "rogo_cpf"
        elif dono == leitura_do_caso.ESCREVE:
            _gravar(saida, donos.FATO_CPF_DE_QUEM_ESCREVE, cpf)
            continue
        elif dono == leitura_do_caso.RECEBE or not e_o_do_titular:
            chave = "cpf"
        elif escolha.escolher(fatos).caso == A_ROGO and not cdados.cpf_valido(fatos.get("rogo_cpf")):
            chave = "rogo_cpf"
        else:
            continue
        if cdados._digitos(fatos.get(chave)) != cdados._digitos(cpf):
            _gravar(saida, chave, cpf, cpf, "extrator")


def _sem_clareza(entrada: Any, saida: Any) -> None:
    """A mesma pergunta do caso feita duas vezes e respondida sem clareza: a IA não pergunta a terceira, a equipe resolve."""
    falta = escolha.escolher(saida.fatos_depois).falta
    if not falta:
        return
    trocas = [(casa, lead) for casa, lead in _trocas(entrada) if _perguntou(casa, falta)]
    # "Por que você precisa saber?" não é resposta: a IA explica e pergunta de novo. Quatro vezes é o limite de qualquer jeito.
    respondidas = [1 for _, lead in trocas if any(normal(t) and not t.strip().endswith("?") for t in lead)]
    if _perguntou(_trocas(entrada)[-1][0], falta) and (len(respondidas) >= 2 or len(trocas) >= 4):
        _gravar(saida, escolha.SEM_CLAREZA, falta)


def _da_equipe(entrada: Any, saida: Any) -> Any:
    """Adulto com curador, que não decide por si ou que ninguém soube dizer: a equipe faz o contrato (como sempre foi). A IA avisa o
    lead uma vez e sai; se a equipe a ligar de novo, ela segue a conversa sem repetir a passagem."""
    from app.cerebro import formatador
    from app.cerebro.turno import _evento

    caso = escolha.escolher(saida.fatos_depois)
    if caso.caso != EQUIPE or saida.fatos_depois.get(MARCA_EQUIPE):
        return None
    _gravar(saida, MARCA_EQUIPE, caso.motivo)
    saida.etapa_antes = saida.etapa_antes or entrada.etapa
    saida.etapa_depois = entrada.etapa
    saida.contexto[MOTIVO_DO_CONTRATO] = escolha.motivo_sem_modelo(EQUIPE, entrada.modelos_contrato, caso.motivo)
    saida.sinais = list(dict.fromkeys([*saida.sinais, "contrato_manual"]))
    saida.estado_lead, saida.motivo_estado = "pausado", "sinal:contrato_manual"
    saida.motivo = saida.motivo_estado
    saida.mensagens = formatador.formatar([{"tipo": "texto", "texto": FRASE_DA_EQUIPE}])
    saida.eventos.append(_evento("sinal_contrato_manual", "aviso", "lead", "Contrato feito pela equipe: " + caso.motivo + "."))
    return saida


# ------------------------------------------------------------------------------------------------ o lead corrigiu com o link na mão
def _caso_mudou(entrada: Any, produto: Any, saida: Any) -> tuple[Any, Any]:
    """Na Assinatura, "na verdade ele já fez 19": o contrato que está com ele é do caso errado. A conversa volta para Contratos com
    o que falta, e o pipeline cancela o contrato antigo."""
    from app.cerebro.turno import _evento

    # Contrato feito já com a escolha do caso: compara sempre, porque a correção pode ter chegado enquanto ele era gerado. O
    # contrato mais antigo, sem o caso gravado, só muda com o que o lead diz agora.
    ditos = set(_ditos_agora(saida))
    if "outros_beneficiarios" in ditos or not ((entrada.contrato_atual or {}).get("com_caso")
                                               or ditos & {IDADE_DO_LEAD, FATO_MAIOR, FATO_ASSINA, FATO_DECIDE}):
        return entrada, produto
    do_contrato = str((entrada.contrato_atual or {}).get("caso") or "") or escolha.escolher(entrada.fatos).caso
    agora = escolha.escolher(saida.fatos_depois)
    if do_contrato not in escolha.NOMES or agora.caso == do_contrato or (
            not agora.caso and agora.falta in (escolha.FALTA_ASSINA, escolha.FALTA_QUEM) and do_contrato in (ADULTO, A_ROGO)):
        return entrada, produto                          # o mesmo caso, ou o contrato antigo de um adulto em que isto nunca foi dito
    saida.contexto[MUDOU] = {"de": do_contrato, "para": agora.caso or agora.falta, "motivo": agora.motivo}
    saida.eventos.append(_evento("caso_do_contrato_mudou", "aviso", "lead",
                                 f"O contrato que está com o lead é de {escolha.NOMES[do_contrato]} e agora {agora.motivo}: ele é "
                                 "cancelado e a coleta volta para o que falta."))
    saida.etapa_antes = saida.etapa_antes or "assinatura"
    return replace(entrada, etapa="contratos"), produto.para_o_papel("contratos", entrada.instrucoes.get("contratos"))


# ------------------------------------------------------------------------------------------------ o que a IA lê
def _ja_perguntou(entrada: Any, item: str) -> int:
    return sum(1 for casa, _ in _trocas(entrada) if _perguntou(casa, item))


def linha(entrada: Any, saida: Any, etapa: str) -> str | None:
    """Uma linha para a IA: qual contrato é o deste lead, de quem são os dados e o que ainda precisa perguntar."""
    if not vale(entrada) or etapa not in DO_CONTRATO:
        return None
    fatos = saida.fatos_depois
    if etapa == "assinatura":
        return _linha_da_assinatura(entrada, fatos)
    caso = escolha.escolher(fatos)
    partes = [_mudou_agora(saida), _linha_do_caso(entrada, fatos, caso), _linha_da_data(fatos)]
    return "QUAL CONTRATO (sistema): " + " ".join(p for p in partes if p)


def _mudou_agora(saida: Any) -> str:
    if not saida.contexto.get(MUDOU):
        return ""
    return ("O lead corrigiu um dado e o contrato que já foi enviado não serve mais: o sistema está cancelando. Diga em uma frase "
            "que você vai refazer o contrato com o dado certo e que não é para assinar o anterior.")


def _linha_da_data(fatos: dict[str, Any]) -> str:
    anos = fatos.get(MARCA_IDADE_DA_DATA)
    if anos in (None, ""):
        return ""
    dita = donos.idade(fatos)
    antes = f"{dita} anos" if dita is not None else "outra idade"
    return (f"ATENÇÃO: o lead tinha dito {antes} e esta data de nascimento dá {escolha._anos(int(anos))}. Antes de qualquer outra "
            f"coisa, pergunte uma vez qual está certa (ex.: \"Pela data, já são {anos} anos, é isso mesmo?\").")


def _pergunte(entrada: Any, fatos: dict[str, Any], item: str) -> str:
    texto = f"\"{escolha.pergunta(item, fatos)}\""
    if _ja_perguntou(entrada, item):
        return f"pergunte de outro jeito, uma última vez (já foi perguntado e não ficou claro): {texto}"
    return f"pergunte só isto, com as suas palavras: {texto}"


def _linha_do_caso(entrada: Any, fatos: dict[str, Any], caso: escolha.Escolha) -> str:
    quem = donos.como_chamar(fatos) or "quem vai receber"
    dela = donos.de_quem(quem)
    if caso.falta == escolha.FALTA_IDADE:
        return ("falta a idade de quem vai receber, e é ela que diz qual contrato fazer e de quem são os dados. Antes de qualquer "
                f"outro dado, {_pergunte(entrada, fatos, caso.falta)} (a data de nascimento também serve). Se já está na conversa, use.")
    if caso.falta == escolha.FALTA_QUEM:
        return f"falta saber para quem é o benefício. Antes de qualquer outro dado, {_pergunte(entrada, fatos, caso.falta)}."
    if caso.caso == CRIANCA:
        return (f"contrato de criança ou adolescente ({caso.motivo}). Quem assina é o responsável que está conversando (mãe, pai ou "
                "quem tem a guarda), também quando já tem 16 ou 17 anos: peça os dados dele e os da criança que estão na lista do que "
                "falta. Não pergunte se a criança lê, assina ou tem curador.")
    if caso.caso == EQUIPE:
        return (f"o contrato deste caso é feito pela equipe ({caso.motivo}), que já foi avisada. Não peça dados para o contrato nem "
                "diga que vai gerar; responda o que o lead perguntar.")
    if donos.quem_fala(fatos) == PROPRIO and caso.caso == ADULTO:
        return ("contrato de adulto. Quem vai receber é quem está conversando: todos os dados são dele(a) e é ele(a) quem assina. Não "
                "pergunte se lê, se assina ou se tem curador, nem peça dados de representante.")
    if caso.caso == A_ROGO:
        return _linha_do_rogo(entrada, fatos, quem, dela)
    de_quem = (f"quem vai receber é adulto e quem conversa é outra pessoa. O contrato é {dela}: nome, CPF, RG, estado civil, profissão e "
               f"endereço são {dela}, nunca de quem conversa; diga sempre de quem é o dado (\"o CPF {dela}\").")
    if caso.caso == ADULTO:
        return f"contrato de adulto: {de_quem} O lead já disse que lê e assina: não pergunte de novo."
    if caso.falta == escolha.FALTA_DECIDE:
        return (f"{de_quem} Falta saber se decide por si, porque isso muda o contrato: {_pergunte(entrada, fatos, caso.falta)}. "
                "Se já está na conversa, use.")
    return (f"{de_quem} Quando os outros dados estiverem completos, antes do resumo, {_pergunte(entrada, fatos, caso.falta)}. Esta "
            "pergunta vale no lugar de \"consegue assinar sozinho(a) pelo celular?\" do roteiro. Se já está na conversa, use.")


def _linha_do_rogo(entrada: Any, fatos: dict[str, Any], quem: str, dela: str) -> str:
    proprio = donos.quem_fala(fatos) == PROPRIO
    por = escolha.por_quem(fatos)
    texto = (f"{quem if not proprio else 'quem conversa'} decide por si, mas não lê ou não consegue assinar: outra pessoa de "
             f"confiança assina {por}. Você cuida deste contrato: onde o roteiro manda passar para a equipe quem não lê, só faz o nome "
             "ou usa a digital, siga por aqui e não passe. ")
    texto += ("Os dados do contrato são de quem está conversando. " if proprio else
              f"Os dados do contrato são {dela}, nunca de quem conversa (diga \"o CPF {dela}\"). ")
    texto += (f"De quem vai assinar {por}, peça só o nome completo, o CPF e o parentesco, depois dos outros dados. No resumo, ponha "
              f"por último o bloco *Quem assina {por}* com Nome, CPF e Parentesco. Não fale em \"a rogo\" nem em testemunhas.")
    return texto


def _linha_da_assinatura(entrada: Any, fatos: dict[str, Any]) -> str | None:
    atual = entrada.contrato_atual or {}
    if (atual.get("caso") or escolha.escolher(fatos).caso) != A_ROGO:
        return None
    assina = str(atual.get("assina") or fatos.get("rogo_nome") or "").strip()
    if not assina:
        return None
    parentesco = str(atual.get("parentesco") or fatos.get("rogo_parentesco") or "").strip()
    quem = donos.como_chamar(fatos) or "quem vai receber"
    return (f"QUEM ASSINA ESTE CONTRATO (sistema): {assina}{f' ({parentesco})' if parentesco else ''} assina no lugar do titular "
            f"({quem}), que não lê ou não consegue assinar. Onde o roteiro diz que só o titular pode assinar, aqui quem assina é "
            f"{donos.nome_proprio(assina) or assina}, no link que já foi enviado. Não fale em testemunhas.")


# ------------------------------------------------------------------------------------------------ usado pelas travas do turno
def proximo_pedido(entrada: Any, saida: Any) -> str:
    """O próximo dado do contrato como o sistema pede quando a IA não pediu ("a idade da Josefa", "o CPF da Josefa"). Vazio = a
    trava segue como sempre (um modelo só, criança ou o adulto que fala por si)."""
    from app.cerebro.turno import _conferir_contrato

    fatos = saida.fatos_depois
    if not vale(entrada):
        return ""
    caso = escolha.escolher(fatos)
    if caso.falta not in (escolha.FALTA_IDADE, escolha.FALTA_QUEM) and not representado(entrada, fatos):
        return ""
    _, erros = _conferir_contrato(entrada, fatos)
    pedidos = [e for e in erros if e.campo not in ("telefone", EQUIPE)]
    return pedidos[0].pedir if pedidos else ""


def so_do_titular(entrada: Any, fatos: dict[str, Any]) -> dict[str, Any]:
    """Os fatos sem o nome completo quando ele não é de quem escreve: turno._so_o_primeiro_nome troca o nome completo pelo primeiro
    nome de quem conversa, e "o CPF da Josefa Maria da Silva" virava "o CPF da Ana"."""
    return {c: v for c, v in fatos.items() if c != "nome_completo"} if representado(entrada, fatos) else fatos


def nome_vai_para_o_contrato(entrada: Any, fatos: dict[str, Any]) -> bool:
    """O nome com que o lead se apresenta pode completar o nome do contrato: criança (ele assina) ou ele mesmo recebe."""
    return not vale(entrada) or donos.faixa(fatos) == CRIANCA or donos.quem_fala(fatos) == PROPRIO


ROTULOS = escolha.ROTULOS


def faixa(entrada: Any, fatos: dict[str, Any]) -> str:
    """"crianca", "adulto" ou "" (não se sabe, ou conta de um modelo só)."""
    return donos.faixa(fatos) or "" if vale(entrada) else ""


def pede_cpf_de_outro(entrada: Any, saida: Any, frase: str) -> bool:
    """A frase pede o CPF de quem assina por ele: o CPF do titular já ter conferido não torna o pedido repetido."""
    return vale(entrada) and leitura_do_caso.dono_do_pedido(frase, saida.fatos_depois) in (ROGO, leitura_do_caso.ESCREVE)


def dados_confirmados_antes(entrada: Any, saida: Any) -> bool:
    """O lead já tinha confirmado os dados e só faltava a pergunta do caso ("quantos anos ela tem?"): a resposta a ela não pede um
    segundo resumo. De criança para adulto não vale: os dados passam a ser de outra pessoa."""
    from app.cerebro.turno import MARCA_DADOS_CONFIRMADOS

    if not vale(entrada) or not entrada.fatos.get(MARCA_DADOS_CONFIRMADOS) or saida.contexto.get(MUDOU) \
            or donos.faixa(entrada.fatos) not in ("", None, donos.faixa(saida.fatos_depois)):
        return False
    perguntado = any(_ITEM.get(a) for t in _bloco_da_casa(entrada) for a in leitura_do_caso.perguntas(t))
    return perguntado and bool(set(_ditos_agora(saida)) & set(DO_CASO))
