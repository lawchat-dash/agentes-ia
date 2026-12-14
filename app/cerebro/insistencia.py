"""Pergunta insistente: a mesma pergunta no máximo 2 vezes na conversa (turno e follow-up juntos).

14/12 (leads reais da tarde): o mês do acidente foi pedido 4 a 5 vezes, inclusive depois de "vou ver a data, falo com
vc"; o nome foi pedido 4 vezes, com retomadas só para o nome. A trava da 3ª vez do turno comparava as frases e não via a
mesma pergunta com outras palavras ("Em que mês de 2016...?", "foi no começo, meio ou fim de 2016?", "Você lembra mais
ou menos quando foi?"), e o follow-up não contava nada: retomava "ESTA pergunta" a cada toque.

Aqui o assunto da pergunta é lido pelo que ela pede (o nome, para quem é o benefício, a data de quê), e a contagem soma
as perguntas da casa (IA e retomadas) desde a última resposta do lead àquele assunto. Sem regex de assunto, a pergunta
não é contada aqui (as outras travas continuam valendo).
"""
from __future__ import annotations

import re
from typing import Any

from app.cerebro.extrator import normalizar

MAXIMO = 2                                     # a 3ª vez da mesma pergunta não sai
FALAS_DA_CASA = ("você", "ia", "automacao")

_NOME = re.compile(r"\b(?:qual (?:e )?(?:o )?(?:seu |teu )?(?:primeiro )?nome|(?:seu|teu) (?:primeiro )?nome|"
                   r"como (?:voce )?se chama|como (?:posso|devo) (?:te|lhe) chamar)\b"
                   r"(?! complet)(?! (?:dele|dela|d[aeo]s?)\b)")
_PARA_QUEM = re.compile(r"\bpara quem (?:e|seria|vai ser|sera)\b|\bbeneficio seria para\b|\bseria para (?:o )?seu filho\b|"
                        r"\bpara voce ou para\b")
# "Na época do acidente" e "quando sofreu o acidente" não pedem data ("Você recebeu auxílio-doença na época?").
_DATA = re.compile(r"\b(?:mes|ano|data)\b|\b(?:comeco|inicio) meio ou (?:fim|final)\b|"
                   r"\bquando (?:foi|aconteceu|ocorreu|isso|voce (?:saiu|parou|nasceu|operou|fez))\b|"
                   r"\blembra (?:mais ou menos )?quando\b")
# De que é a data. A ordem conta: "trabalhou de carteira antes do acidente" é a data do emprego, não a do acidente.
_DE_QUE = (("seguro", re.compile(r"\bseguro\b")),
           ("emprego", re.compile(r"\b(?:carteira|emprego|demiss\w*|saiu|saida|trabalh\w*|registrad\w*|clt)\b")),
           ("afastamento", re.compile(r"\b(?:auxilio doenca|encost\w*|afastad\w*|afastamento|pericia)\b")),
           ("cirurgia", re.compile(r"\b(?:cirurgi\w*|operac\w*|operou)\b")),
           ("nascimento", re.compile(r"\bnasc\w*\b")),
           ("pedido", re.compile(r"\b(?:pedido|negad\w*|deu entrada|requerimento)\b")),
           ("acidente", re.compile(r"\b(?:acidente|aconteceu|ocorreu|machuc\w*|lesao|queda|aborto|problema)\b")))
# O lead respondeu ao assunto: a contagem recomeça (ano, mês, número; para quem é).
_RESPONDE = {"data": re.compile(r"\b(?:19|20)\d\d\b|\b\d{1,2}\b|\b(?:janeiro|fevereiro|marco|abril|maio|junho|julho|"
                                r"agosto|setembro|outubro|novembro|dezembro|comeco|inicio|meio|fim|final)\b"),
             "para_quem": re.compile(r"\b(?:eu|mim|meu|minha|filh\w*|mae|pai|espos\w*|marido|irm\w*|avo|net[oa]s?)\b")}
_FRASE = re.compile(r"[^.!?\n]+[.!?]*")


def _janelas(texto: str) -> list[str]:
    """Cada pergunta do balão com a frase de antes e a de depois ("Preciso só do seu nome... Você pode me dizer?")."""
    frases = [f.strip() for f in _FRASE.findall(texto or "") if f.strip()]
    return [" ".join(frases[max(0, i - 1):i + 2]) for i, f in enumerate(frases) if "?" in f]


def assuntos(texto: str, data_anterior: str | None = None) -> set[str]:
    """Assuntos das perguntas do texto: "nome", "para_quem", "data:<de quê>". Data sem dizer de quê ("foi no começo,
    meio ou fim de 2016?") é a da pergunta de data anterior da conversa (data_anterior)."""
    achados: set[str] = set()
    for janela in _janelas(texto):
        normal = normalizar(janela)
        if _NOME.search(normal):
            achados.add("nome")
        if _PARA_QUEM.search(normal):
            achados.add("para_quem")
        if _DATA.search(normal):
            # De quê: primeiro na própria pergunta, depois nas frases do lado ("O auxílio-doença depende de perícia.
            # Em que mês e ano aconteceu o acidente?" é a data do acidente).
            pergunta = normalizar(next((f for f in _FRASE.findall(janela) if "?" in f), janela))
            de_que = next((rotulo for texto in (pergunta, normal) for rotulo, padrao in _DE_QUE if padrao.search(texto)),
                          None)
            achados.add(f"data:{de_que}" if de_que else (data_anterior or "data:?"))
    return achados


def _respondeu(texto: str, assunto: str) -> bool:
    padrao = _RESPONDE.get(assunto.split(":")[0])
    return bool(padrao and padrao.search(normalizar(texto or "")))


def contagem(historico: list[dict[str, Any]]) -> tuple[dict[str, int], str | None]:
    """Quantas vezes a casa fez cada pergunta desde a última resposta do lead àquele assunto, e o assunto de data mais
    recente (para a pergunta de data que não diz de quê)."""
    vezes: dict[str, int] = {}
    data_anterior: str | None = None
    for m in historico or []:
        texto = str(m.get("texto") or "")
        if m.get("autor") == "lead":
            for assunto in [a for a in vezes if _respondeu(texto, a)]:
                vezes[assunto] = 0
            continue
        if m.get("autor") not in FALAS_DA_CASA or "?" not in texto:
            continue
        for assunto in assuntos(texto, data_anterior):
            vezes[assunto] = vezes.get(assunto, 0) + 1
            if assunto.startswith("data:"):
                data_anterior = assunto
    return vezes, data_anterior


def insistente(textos: list[str], historico: list[dict[str, Any]]) -> str | None:
    """A pergunta da resposta (a janela dela) cujo assunto a casa já perguntou MAXIMO vezes sem resposta; None se não há."""
    vezes, data_anterior = contagem(historico)
    for texto in textos:
        for janela in _janelas(str(texto or "")):
            if any(vezes.get(a, 0) >= MAXIMO for a in assuntos(janela, data_anterior)):
                return next((f.strip() for f in _FRASE.findall(janela) if "?" in f), janela).strip()
    return None


def pergunta_esgotada(historico: list[dict[str, Any]]) -> tuple[str, int] | None:
    """A última pergunta que a casa fez na conversa, se o assunto dela já foi perguntado MAXIMO vezes sem resposta:
    (a pergunta, quantas vezes). Para o follow-up não cobrar a mesma coisa pela 3ª vez. A fala do lead que não responde
    ("vou ver a data, falo com vc") não zera a contagem."""
    vezes, _ = contagem(historico)
    for i in range(len(historico or []) - 1, -1, -1):
        m = historico[i]
        texto = str(m.get("texto") or "")
        if m.get("autor") not in FALAS_DA_CASA or "?" not in texto:
            continue
        _, data_anterior = contagem(historico[:i])
        for assunto in sorted(assuntos(texto, data_anterior)):
            if vezes.get(assunto, 0) >= MAXIMO:
                pergunta = next(iter(_janelas(texto)), texto)
                return pergunta.strip()[:300], vezes[assunto]
        return None
    return None
