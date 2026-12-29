"""Estratégia do follow-up (dono, 20/12): cada ponto de contato tem uma abordagem diferente, ligada ao que o lead falou.

Auditoria de 20/12 (2.681 toques de 7 dias): 0% usavam o que a pessoa contou, 0,2% falavam de urgência e 5% do ganho;
quase todos eram "para eu continuar a análise, me diz X?". Resposta: 29% no 1º toque, 15% no 2º, 9,5% no 3º e 5% no 4º.

Aqui, sem banco e sem IA:
  momento(horas)        o ponto de contato pelo TEMPO do toque (1 h, 6 h, 22 h, 3 dias...), não pelo número dele: vale para
                        qualquer cadência que o escritório configure;
  menu(...)             as abordagens possíveis neste toque, em ordem, sem as que este lead já recebeu neste silêncio e
                        sem as que não têm argumento verdadeiro para o caso;
  escolher(...)         a do agente de follow-up, se está no menu; senão a que combina com o motivo do silêncio;
  fatos_permitidos(...) o que a mensagem pode afirmar: lei conferida em 20/12/2026, só quando vale para ESTE lead;
  reserva(...)          a mensagem pronta da abordagem, para quando a IA não escreve uma que passe nas travas.

A sequência segue o SPIN (situação, problema, implicação, necessidade de solução): a pergunta parada, o que atrapalha
responder, o que a espera custa, o que muda na vida, a decisão.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

# ------------------------------------------------------------------ o ponto de contato, pelo tempo
MOMENTOS: tuple[tuple[str, float], ...] = (("primeiro", 2.5), ("mesmo_dia", 12.0), ("um_dia", 36.0),
                                           ("tres_dias", 120.0), ("uma_semana", 264.0), ("longo", float("inf")))


def momento(apos_horas: float | None) -> str:
    """O ponto de contato do toque: 1 h = primeiro, 3 a 6 h = mesmo_dia, 20 a 24 h = um_dia, 72 h = tres_dias..."""
    horas = float(apos_horas or 0)
    return next(codigo for codigo, ate in MOMENTOS if horas <= ate)


OBJETIVO_DO_MOMENTO = {
    "primeiro": "A pessoa provavelmente se distraiu. Facilite a volta: a pergunta que ficou parada, mais simples.",
    "mesmo_dia": "Algo atrapalhou a resposta. Tire esse obstáculo (não lembra, acha que não vale para ela, cansaço).",
    "um_dia": "A pessoa ainda não viu motivo para responder hoje. Dê um motivo verdadeiro para não deixar para depois.",
    "tres_dias": "A pergunta esfriou. Faça a pessoa enxergar o que muda na vida dela se o benefício sair.",
    "uma_semana": "Confiança e decisão: mostre que é sério e simples, e convide a decidir agora.",
    "longo": "Reabra a conversa com algo novo e curto, sem falar de mensagens antigas sem resposta.",
}


# ------------------------------------------------------------------ as abordagens
@dataclass(frozen=True)
class Abordagem:
    codigo: str
    nome: str                    # para a equipe, na nota do atendimento
    como: str                    # instrução para quem escreve
    quando: str                  # uma linha para quem escolhe


ABORDAGENS: dict[str, Abordagem] = {a.codigo: a for a in (
    Abordagem("pergunta_com_motivo", "retomar a pergunta, com o porquê",
              "Volte à pergunta que ficou parada com palavras mais simples que as da primeira vez e diga, em meia frase, "
              "por que ela importa para o caso dela.",
              "a pessoa só se distraiu"),
    Abordagem("facilitar", "tirar o esforço da resposta",
              "Tire o peso da resposta: aceite valor ou data aproximada, uma palavra, sim ou não, duas opções prontas ou um "
              "áudio. Mostre que é rápido de verdade.",
              "não lembra, não sabe ou está sem tempo"),
    Abordagem("mito", "corrigir uma ideia errada",
              "Ensine UMA coisa que muita gente entende errado e que combina com o caso dela (use um dos FATOS PERMITIDOS). "
              "A pessoa tem de pensar \"ah, então pode servir para mim\". Depois convide a seguir.",
              "pode achar que não tem direito ou que não vale para ela"),
    Abordagem("dor", "o que a pessoa contou",
              "Parta do que ELA contou (a limitação, o trabalho, a rotina), com as palavras dela e com respeito. Mostre em "
              "uma frase por que isso conta na hora de ver o caso dela. Só a limitação no trabalho ou na rotina: tragédia, doença "
              "de parente e nervosismo não são argumento. Sem \"li que\", sem pena, sem drama e sem emoji.",
              "ela contou algo do corpo, do trabalho ou da família"),
    Abordagem("urgencia", "urgência verdadeira",
              "Mostre o que a espera custa, usando UM dos FATOS PERMITIDOS, com calma e clareza, como quem avisa uma amiga. Em "
              "seguida ofereça um passo pequeno e fácil para hoje. Se a proposta já foi explicada, a pergunta final é o convite "
              "para esse passo (começar a ficha, mandar o dado que falta, abrir o link), nunca se ela ficou tranquila nem se você "
              "pode explicar. Nada de ameaça nem de \"última chance\".",
              "não viu motivo para responder hoje"),
    Abordagem("ganho", "o que muda com o benefício",
              "Faça a pessoa enxergar o dinheiro entrando todo mês e o que isso alivia, usando os FATOS PERMITIDOS, sempre "
              "com \"se for aprovado\" ou \"para quem tem o direito reconhecido\". Ponha o ganho em *negrito* e no BPC, nunca ligue o "
              "dinheiro ao trabalho ou ao bico da pessoa; no auxílio-acidente, ele é pela sequela que ficou, não pela recuperação. Diga com "
              "as suas palavras o que esse dinheiro resolve na vida que ELA contou (o trabalho que ficou difícil, os dias sem "
              "serviço, quem depende dela). Se ela não contou nada, fale só do ganho. Nunca fome, luto ou crise.",
              "ainda não enxergou o valor"),
    Abordagem("custo_zero", "sem risco para começar",
              "Tire o medo de gastar, do jeito que se fala: ela não tira nada do bolso para começar, e os honorários só são "
              "pagos se o benefício for aprovado. Comece por isso; não deixe para o fim nem troque pelo valor do benefício. Se o SEU ROTEIRO diz que dá para parcelar, diga só que dá para parcelar. Sem "
              "número nem porcentagem. Feche perguntando se ficou alguma dúvida nessa parte ou convidando a começar. Se ela já disse que "
              "achou caro, não pergunte se foi o valor: dê razão em meia frase e responda.",
              "parou nos honorários ou tem medo de gastar"),
    Abordagem("confianca", "confiança e segurança",
              "Passe segurança: ela está falando com o escritório, é tudo por aqui mesmo, ela decide no tempo dela e pode "
              "perguntar o que quiser antes. Se ela já desconfiou, dê razão a ela com naturalidade. Não se "
              "apresente de novo, nem como advogado. Não mande endereço, CNPJ, OAB, telefone nem link e não use a palavra \"golpe\" se ela não usou.",
              "desconfia, tem receio de passar dados ou já sumiu há dias"),
    Abordagem("videochamada", "oferecer uma videochamada com a equipe",
              "Ofereça uma videochamada com alguém da nossa equipe, em duas frases curtas e leves. O motivo é o ponto em que ELA "
              "parou: entender o próximo passo, uma dúvida que ficou, decidir junto com a família. Só se ela falou em golpe, medo "
              "ou confiança, o motivo é ver com quem está falando; nos outros casos não fale em segurança, calma nem confiança. "
              "Não explique o benefício. Não diga quem vai atender, nem dia, hora ou duração: a equipe combina depois. A "
              "pergunta final usa a palavra videochamada ou vídeo e se responde com sim.",
              "está com receio ou já sumiu há dias, do Closer em diante"),
    Abordagem("responder_duvida", "responder o que ficou sem resposta",
              "Comece respondendo, em uma frase, o que a pessoa perguntou e ficou sem resposta clara, só com o que está no "
              "roteiro, nos FATOS PERMITIDOS ou na RESPOSTA QUE VOCÊ PODE DAR. Não diga que é uma boa pergunta nem prometa "
              "responder depois. Em seguida volte ao ponto em que pararam.",
              "ela perguntou algo e a conversa seguiu sem responder"),
    Abordagem("falta_pouco", "falta pouco",
              "Mostre o progresso real: o que ela já fez e o passo que falta, só um. Não diga quantos passos faltam se não "
              "souber.",
              "já respondeu bastante coisa"),
    Abordagem("ajuda_tecnica", "ajuda para assinar",
              "Parta de que a dificuldade é do celular, não dela: pergunte em que parte travou (abrir o link, código, foto do "
              "documento, assinar com o dedo) e ofereça ir junto, passo a passo.",
              "está com o link do contrato e não assinou"),
    Abordagem("passo_a_passo", "como funciona, passo a passo",
              "Explique em 3 linhas curtas, uma embaixo da outra, o que ela vai ver e fazer agora. Termine perguntando se "
              "quer fazer junto.",
              "não sabe o que vem depois"),
    Abordagem("decisao", "pergunta direta de decisão",
              "Seja direta e leve: uma frase sobre o que está em jogo para ela e uma pergunta com dois horários "
              "para seguir (por exemplo, agora ou hoje à noite). Não se despeça, não ofereça parar de "
              "mandar mensagem nem diga que é a última.",
              "já viu os outros ângulos"),
)}

# O que o agente de follow-up acha que fez a pessoa parar -> a abordagem que resolve isso.
SILENCIOS: dict[str, tuple[str, str]] = {
    "distracao": ("estava respondendo bem e parou sem sinal de problema", "pergunta_com_motivo"),
    "pergunta_dificil": ("não lembra, não sabe ou teria de procurar (data, valor, documento)", "facilitar"),
    "sem_tempo": ("disse ou deu sinal de que está ocupada", "facilitar"),
    "nao_entendeu": ("a resposta não combinou com a pergunta ou a mensagem era longa", "facilitar"),
    "acha_que_nao_serve": ("acha que não tem direito ou que é para outro tipo de caso", "mito"),
    "duvida_sem_resposta": ("perguntou algo e a conversa seguiu sem responder", "responder_duvida"),
    "preco": ("parou nos honorários ou falou de dinheiro para pagar", "custo_zero"),
    "desconfianca": ("perguntou se é verdade, quem são, de onde são, ou disse que não passa os dados", "confianca"),
    "emocional": ("contou dor, doença, dificuldade da família ou desânimo", "dor"),
    "familia": ("quer falar com alguém da família antes", "facilitar"),
    "dificuldade_tecnica": ("não conseguiu abrir, ouvir, tirar foto ou assinar", "ajuda_tecnica"),
    "so_clicou": ("só mandou a mensagem do anúncio e nunca respondeu nada", "mito"),
    "sem_sinal": ("nada na conversa mostra o motivo", "pergunta_com_motivo"),
}

# A ordem das abordagens em cada ponto de contato. A 1ª é a padrão (o que o dono pediu para o toque); as outras entram
# quando a 1ª já foi usada, não tem argumento verdadeiro para o caso ou o motivo do silêncio pede outra.
_SDR = {
    "primeiro": ("pergunta_com_motivo", "facilitar", "responder_duvida"),
    "mesmo_dia": ("facilitar", "mito", "dor", "responder_duvida"),
    "um_dia": ("urgencia", "dor", "mito", "ganho"),
    "tres_dias": ("ganho", "dor", "mito", "confianca"),
    "uma_semana": ("confianca", "decisao", "ganho", "mito"),
    "longo": ("decisao", "ganho", "mito", "urgencia", "dor", "confianca"),
}
_CLOSER = {
    "primeiro": ("pergunta_com_motivo", "responder_duvida", "facilitar"),
    # Dono, 20/12: toque de 5 h com urgência do Closer em diante (44 de 58 contratos da IA fecharam no mesmo dia). No de 24 h a
    # urgência já foi usada e entra a seguinte.
    "mesmo_dia": ("urgencia", "ganho", "custo_zero", "responder_duvida", "mito"),
    "um_dia": ("urgencia", "custo_zero", "ganho", "dor"),
    "tres_dias": ("ganho", "custo_zero", "confianca", "dor"),
    "uma_semana": ("videochamada", "confianca", "decisao", "custo_zero", "ganho"),
    "longo": ("videochamada", "decisao", "ganho", "custo_zero", "confianca", "urgencia"),
}
_CONTRATOS = {
    "primeiro": ("falta_pouco", "pergunta_com_motivo", "facilitar"),
    "mesmo_dia": ("urgencia", "falta_pouco", "facilitar", "confianca"),
    "um_dia": ("urgencia", "falta_pouco", "confianca"),
    "tres_dias": ("ganho", "confianca", "custo_zero"),
    "uma_semana": ("videochamada", "decisao", "custo_zero", "ganho", "confianca"),
    "longo": ("videochamada", "decisao", "ganho", "custo_zero", "confianca", "urgencia"),
}
_ASSINATURA = {
    "primeiro": ("ajuda_tecnica", "passo_a_passo"),
    "mesmo_dia": ("urgencia", "passo_a_passo", "ajuda_tecnica", "confianca"),
    "um_dia": ("urgencia", "ajuda_tecnica", "confianca"),
    "tres_dias": ("ganho", "confianca", "custo_zero"),
    "uma_semana": ("videochamada", "decisao", "custo_zero", "confianca", "ganho"),
    "longo": ("videochamada", "decisao", "ganho", "ajuda_tecnica", "confianca", "custo_zero"),
}
PLANO: dict[str, dict[str, tuple[str, ...]]] = {
    "sdr": _SDR, "periododegraca": _SDR, "closer": _CLOSER, "contratos": _CONTRATOS, "assinatura": _ASSINATURA}

# Antes do Closer não se fala de honorários (decisão de 29/11).
# Dono, 20/12: a videochamada com a equipe entra no follow-up de quem está com receio, do Closer em diante.
_SO_DO_CLOSER_EM_DIANTE = frozenset({"custo_zero", "videochamada"})
_PRECISA_DE_FATO = frozenset({"urgencia", "ganho", "mito"})
_PRECISA_DO_RELATO = frozenset({"dor"})


# ------------------------------------------------------------------ o que a mensagem pode afirmar
# Conferido em 20/12/2026 na lei e no gov.br (docs/FOLLOWUP_ESTRATEGIA.md tem a fonte de cada um). Cada fato leva a
# condição para ESTE lead: sem ela, não entra no prompt. Nada de R$ (muda todo ano) nem de promessa.
Condicao = Callable[[dict[str, str]], bool] | None


def _e(chave: str, *valores: str) -> Callable[[dict[str, str]], bool]:
    return lambda f: f.get(chave) in valores


def _numero(valor: str | None) -> int | None:
    digitos = "".join(c for c in str(valor or "") if c.isdigit())
    return int(digitos) if 0 < len(digitos) <= 4 else None


def _caso_antigo(f: dict[str, str]) -> bool:
    """Recebeu auxílio-doença e o acidente tem 10 anos ou mais: só aí é seguro falar dos últimos 5 anos (não se sabe quando o
    auxílio-doença acabou, e para quem parou de receber há pouco nada se perde)."""
    ano = _numero(f.get("acidente_ano"))
    return f.get("auxilio_doenca") == "sim" and ano is not None and 1900 < ano <= date.today().year - 10


ADOECEU = "_adoeceu_pelo_trabalho"       # produto Burnout (22/12): o caso é um esgotamento, não um acidente do corpo
SEM_TRABALHAR = "_sem_trabalhar"          # o lead disse que está parado: "continue trabalhando" não é argumento para ele


def _pode_estar_coberto(f: dict[str, str]) -> bool:
    """MEI, autônomo ou sem registro no dia do acidente: não se fala de ganho do auxílio-acidente antes de conferir."""
    return f.get("vinculo_na_data") not in ("mei_autonomo_ci", "empregado_sem_registro", "nunca_contribuiu")


def _trabalha(f: dict[str, str]) -> bool:
    return f.get(SEM_TRABALHAR) != "sim" and _pode_estar_coberto(f)


def _nunca_pediu_o_bpc(f: dict[str, str]) -> bool:
    """Sem pedido anterior: quem já pediu tem a data marcada, e a espera não muda nada."""
    return f.get("pedido_bpc") in (None, "", "nao", "nunca", "primeiro")


def _nao_dito(chave: str) -> Callable[[dict[str, str]], bool]:
    return lambda f: f.get(chave) not in ("sim", "nao")


_BPC_COMUM: dict[str, list[tuple[str, Condicao]]] = {
    "ganho": [
        ("Quando é aprovado, o BPC paga um salário mínimo por mês.", None),
        ("Para receber o BPC não precisa ter pago o INSS antes.", None),
    ],
    "urgencia": [
        ("Se for aprovado, o BPC costuma contar do dia do pedido: cada mês sem pedir pode ser um mês a menos.",
         _nunca_pediu_o_bpc),
    ],
    "mito": [
        ("Quem nunca pagou o INSS também pode pedir o BPC.", None),
        ("No BPC, a conta é a renda por pessoa da casa, não o total que entra.", None),
    ],
}

FATOS: dict[str, dict[str, list[tuple[str, Condicao]]]] = {
    "auxilio_acidente": {
        "ganho": [
            ("Se for aprovado, o INSS paga o auxílio-acidente todo mês, até a aposentadoria.", _pode_estar_coberto),
            ("Quem recebe o auxílio-acidente pode continuar trabalhando: o valor entra junto com o salário.", _trabalha),
            ("Para quem recebeu auxílio-doença por causa do acidente e ficou com sequela, pode haver valores atrasados desde "
             "que ele parou, no limite dos últimos 5 anos.", lambda f: f.get("auxilio_doenca") == "sim" and f.get(ADOECEU) != "sim"),
        ],
        "urgencia": [
            ("Para quem não recebeu auxílio-doença, o valor costuma contar só do dia do pedido: cada mês sem pedir pode ser um mês a menos.",
             _e("auxilio_doenca", "nao")),
            ("Em caso antigo, só entram os últimos 5 anos: com o tempo, parcelas mais velhas podem ficar de fora.", _caso_antigo),
            ("Dependendo do caso, o valor só começa a contar a partir do dia do pedido.", _nao_dito("auxilio_doenca")),
        ],
        "mito": [
            ("O esgotamento que vem do trabalho pode contar para esse benefício, mesmo sem ter tido um acidente.", _e(ADOECEU, "sim")),
            ("Não ter laudo agora não impede de seguir com a conversa.", _e(ADOECEU, "sim")),
            ("Não precisa estar parado nem incapaz: se ficou mais difícil fazer o mesmo serviço, já vale analisar.", None),
            ("O acidente não precisa ter sido no trabalho: moto, queda em casa e futebol também podem contar.",
             lambda f: (_numero(f.get("acidente_ano")) or 2000) >= 1996 and f.get(ADOECEU) != "sim"),           # antes de 1995 a lei era outra
            ("Continuar trabalhando não tira o auxílio-acidente.", _trabalha),
        ],
    },
    "bpc_infantil": {
        "ganho": _BPC_COMUM["ganho"], "urgencia": _BPC_COMUM["urgencia"],
        "mito": [*_BPC_COMUM["mito"],
                 ("Estudar em escola comum ou melhorar na terapia não tira a possibilidade do BPC.", None),
                 ("Dá para começar a conversa mesmo com o laudo ainda em andamento.", None)],
    },
    "bpc_tod": {                                      # o medo de quem cuida: "é só para autista"
        "ganho": _BPC_COMUM["ganho"], "urgencia": _BPC_COMUM["urgencia"],
        "mito": [("O BPC não é só para autismo: o que conta é o quanto a condição atrapalha a vida no dia a dia.", None),
                 ("Estudar em escola comum ou melhorar com o tratamento não tira a possibilidade do BPC.", None),
                 ("Dá para começar a conversa mesmo com o laudo ainda em andamento.", None)],
    },
    "bpc_idoso": {**_BPC_COMUM, "urgencia": [(texto, lambda f, c=condicao: c(f) and (_numero(f.get("beneficiario_idade")) or 0) >= 65)
                                             for texto, condicao in _BPC_COMUM["urgencia"]]},      # antes dos 65 não há o que pedir
    "bpc_geral": _BPC_COMUM,
    "salario_maternidade": {
        "ganho": [("O salário-maternidade é pago por 120 dias, perto de 4 meses, e cada mês não pode ser menor que o salário "
                   "mínimo da época.", None)],
        "mito": [("O bebê já ter nascido não fecha a porta: dá para pedir até 5 anos depois do parto.", None),
                 ("Estar sem emprego quando o bebê nasceu não tira o direito na hora: depende de quando foi o último trabalho.", None),
                 ("Quem trabalhava na roça pode ter direito mesmo sem ter pago o INSS.", None),
                 ],
    },
    "pedido_em_analise": {
        "ganho": [("Se for aprovado, os valores costumam contar desde o dia em que o pedido foi feito.", None)],
        "urgencia": [("Quando o INSS pede um documento e ninguém responde, o pedido pode ser encerrado.", None)],
        "mito": [("Pedido parado tem caminho: dá para cobrar uma decisão do INSS. Ele decide, e pode ser sim ou não.", None)],
    },
    "reativacao_bpc": {
        "ganho": [("O BPC paga um salário mínimo por mês; quando o corte é revertido, pode haver valores do tempo em que "
                   "ficou parado.", None)],
        "urgencia": [("O corte do BPC tem prazo para defesa e para recurso; por isso importa olhar a carta do INSS logo.", None)],
        "mito": [("Benefício cortado não é benefício perdido: dá para analisar o motivo do corte.", None)],
    },
    "previdenciario": {},
}
# O que a assinatura destrava vale para todos os produtos: é a urgência verdadeira da reta final.
def _urgencia_da_reta_final(familia: str, etapa: str, f: dict[str, str]) -> str:
    quando = "depois que o contrato é assinado" if etapa == "assinatura" else "depois do contrato pronto"
    if familia == "reativacao_bpc" or f.get("pedido_bpc") in ("negado", "cortado"):
        return f"O escritório só consegue cuidar do seu caso no INSS {quando}."
    if familia == "pedido_em_analise" or f.get("pedido_bpc") == "em_analise":
        return f"O escritório só consegue acompanhar o seu pedido no INSS {quando}."
    return f"O escritório só consegue entrar com o pedido por você {quando}."


def fatos_permitidos(familia: str, abordagem: str, fatos: dict[str, Any] | None, etapa: str | None) -> list[str]:
    """Os fatos que a mensagem desta abordagem pode afirmar para este lead (até 3)."""
    ditos = {str(c): str(v).strip().lower() for c, v in (fatos or {}).items()}
    lista = [texto for texto, condicao in FATOS.get(familia, {}).get(abordagem, []) if condicao is None or condicao(ditos)]
    if abordagem == "urgencia" and etapa in ("contratos", "assinatura"):
        return [_urgencia_da_reta_final(familia, str(etapa), ditos)]          # na reta final a pressa é só o passo que falta, não o dinheiro
    if abordagem == "responder_duvida":
        lista = [t for grupo in ("ganho", "mito") for t in fatos_permitidos(familia, grupo, fatos, etapa)]
    return lista[:3]


# ------------------------------------------------------------------ menu e escolha
def serve(codigo: str, etapa: str | None, familia: str, fatos: dict[str, Any] | None, *, contou_do_caso: bool) -> bool:
    """A abordagem tem argumento verdadeiro para este lead nesta etapa?"""
    inicio = (etapa or "sdr") in ("sdr", "periododegraca")
    if (codigo in _SO_DO_CLOSER_EM_DIANTE and inicio) or (codigo in _PRECISA_DO_RELATO and not contou_do_caso):
        return False
    if codigo in ("ajuda_tecnica", "passo_a_passo") and etapa != "assinatura":
        return False
    return codigo not in _PRECISA_DE_FATO or bool(fatos_permitidos(familia, codigo, fatos, etapa))


# Se a conversa mostra por que a pessoa parou, a abordagem que resolve isso entra mesmo fora do menu do toque.
RESOLVEM_MOTIVO = frozenset({"responder_duvida", "confianca", "custo_zero", "dor", "facilitar", "mito", "ajuda_tecnica", "videochamada"})

# Dúvida do lead que ficou no ar -> o que dá para responder sem inventar (nada de número, endereço nem promessa).
_DUVIDAS: tuple[tuple[str, str, str], ...] = (
    (r"\bquanto (?:custa|cobra|fica|voces cobram)\b|\b(?:preco|honorari\w*|valor do (?:servico|advogado))\b|\btem que pagar\b", "preco", ""),
    (r"\bonde (?:fica|voces|e o)\b|\bde onde (?:voces|e|sao)\b|\bqual (?:a )?cidade\b|\bendereco de voces\b", "lugar",
     "o atendimento é por aqui mesmo, pelo celular, para qualquer cidade; não dê nem ofereça o endereço"),
    (r"\b(?:mandad[oa] embora|perder (?:o|meu) emprego|patrao|empresa (?:sabe|fica sabendo))\b", "emprego",
     "receber o benefício não impede de trabalhar, e quem paga é o INSS, não a empresa"),
    (r"\b(?:que|quais) (?:documentos?|papeis)\b|\bprecisa de (?:documento|laudo)\b", "documento",
     "agora não precisa de papel nenhum para continuar a conversa; os documentos ficam para depois"),
    (r"\btenho direito\b|\bteria direito\b|\bconsigo receber\b", "direito",
     "é isso que vocês estão vendo juntos: a resposta que falta é a que mostra se o caso dela cabe; não diga que ela tem nem que "
     "não tem direito"),
)


def resposta_da_duvida(falas: str, etapa: str | None, familia: str, laudo_decide: bool = False) -> str:
    """A resposta curta da dúvida que o lead deixou nas últimas falas (texto já sem acento); "" se não há uma conhecida.
    `laudo_decide`: escritório que exige o laudo com CID de quem ainda não tem a idade (triagem_bpc)."""
    inicio = (etapa or "sdr") in ("sdr", "periododegraca")
    for padrao, tipo, resposta in _DUVIDAS:
        if not re.search(padrao, falas) or (tipo == "emprego" and familia != "auxilio_acidente"):
            continue
        if tipo == "preco":
            return ("o preço ela vê certinho logo depois de você entender o caso, antes de decidir qualquer coisa; sem número nem "
                    "condição" if inicio else "ela não tira nada do bolso para começar: os honorários só são pagos se o benefício for aprovado")
        if tipo == "documento" and laudo_decide:
            return ("o que conta agora é o laudo médico com o CID (se já tem ou não); não precisa mandar nada por aqui, e os "
                    "outros documentos ficam para depois")
        return resposta
    return ""


def menu(etapa: str | None, apos_horas: float | None, familia: str, fatos: dict[str, Any] | None, usadas: list[str],
         *, contou_do_caso: bool) -> list[str]:
    """As abordagens deste toque, em ordem. Fica de fora a que o lead já recebeu neste silêncio, a que não tem fato
    verdadeiro para o caso, a de honorários antes do Closer e a "dor" de quem não contou nada."""
    plano = PLANO.get(etapa or "sdr", _SDR)
    ordem = list(plano[momento(apos_horas)])
    # O que sobrou dos outros momentos entra no fim: cadência longa nunca fica sem ângulo novo.
    ordem += [a for m, _ in MOMENTOS for a in plano[m] if a not in ordem]

    possiveis = [a for a in dict.fromkeys(ordem) if serve(a, etapa, familia, fatos, contou_do_caso=contou_do_caso)]
    novas = [a for a in possiveis if a not in usadas]
    if novas:
        return novas[:4]
    # Já passou por todas: volta pela mais antiga, nunca pela última que ele recebeu.
    antigas = [a for a in dict.fromkeys(usadas) if a in possiveis and a != (usadas[-1] if usadas else None)]
    return (antigas or possiveis)[:3]


_SEM_EVIDENCIA = frozenset({"", "sem_sinal", "so_clicou", "distracao"})


# No toque de 5 h e no de 24 h (urgência) e no de 3 dias (ganho) o plano só cede ao que impede a pessoa de responder.
_VENCEM_O_PLANO = frozenset({"duvida_sem_resposta", "dificuldade_tecnica", "preco", "desconfianca"})


def escolher(pedida: str | None, silencio: str | None, opcoes: list[str], cabem: list[str] | None = None,
             momento_do_toque: str = "") -> str:
    """A abordagem do toque. Sem sinal na conversa do porquê do silêncio, vale a 1ª do menu (o plano do ponto de contato);
    com sinal, a que o agente escolheu, ou a que resolve aquele motivo."""
    do_plano = momento_do_toque in ("um_dia", "tres_dias") or (momento_do_toque == "mesmo_dia" and opcoes[0] == "urgencia")
    if (silencio or "") in _SEM_EVIDENCIA or (do_plano and silencio not in _VENCEM_O_PLANO):
        return opcoes[0]
    if pedida in opcoes or (pedida in RESOLVEM_MOTIVO and pedida in (cabem or [])):
        return str(pedida)
    pelo_motivo = SILENCIOS.get(silencio or "", ("", ""))[1]
    return pelo_motivo if pelo_motivo in [*opcoes, *(cabem or [])] else opcoes[0]


# ------------------------------------------------------------------ mensagem pronta (sem IA)
_CONVITE = {
    "sdr": ("Quer que eu veja como fica no seu caso?", "Posso seguir com as perguntas? É rapidinho.", "Vamos ver isso agora?"),
    "closer": ("Quer que eu te explique o próximo passo?", "Podemos seguir de onde paramos?", "Vamos continuar?"),
    "contratos": ("Podemos terminar agora? É rapidinho.", "Quer seguir com os dados agora?", "Vamos terminar juntos?"),
    "assinatura": ("Quer que eu te ajude a assinar agora?", "Conseguiu abrir o link do contrato?", "Vamos assinar juntos?"),
}
_CONVITE["periododegraca"] = _CONVITE["sdr"]

_PRONTA = {
    "facilitar": "Não precisa lembrar de tudo certinho.\n\n*Pode responder do seu jeito*, com poucas palavras ou por áudio.",
    "dor": "A sua rotina conta muito na hora de ver o seu caso.\n\n*Está tudo anotado aqui*, não precisa repetir.",
    "custo_zero": "Sobre os honorários, é simples.\n\n*Você só paga se o benefício for aprovado*, nada para começar.",
    "videochamada": "Se for mais fácil conversar do que ler, alguém da nossa equipe pode te explicar por *videochamada*, aqui no WhatsApp mesmo.",
    "confianca": "É tudo por aqui mesmo, e você decide no seu tempo.\n\nPode perguntar *qualquer coisa* antes de seguir.",
    "falta_pouco": "O que você já me passou está guardado.\n\n*Falta pouco* para a gente terminar.",
    "ajuda_tecnica": "Às vezes o link do contrato trava no celular mesmo.\n\nMe conta em que parte parou que *eu vou com você*, passo a passo.",
    "passo_a_passo": "É simples assim:\n\n✅ Toque no link do contrato\n✅ Confira o seu nome\n✅ Assine com o dedo na tela",
    "decisao": "Seu caso continua aberto aqui comigo.\n\nDá para seguir *agora* ou num horário melhor para você.",
    "pergunta_com_motivo": "Paramos no meio da nossa conversa.\n\nSuas respostas continuam guardadas aqui, não precisa repetir nada.",
}


_CONVITE["sdr"] += ("O que ficou mais difícil depois disso?",)


def reserva(abordagem: str, *, familia: str, fatos: dict[str, Any] | None, etapa: str | None, nome: str = "",
            enviados: list[str] | None = None, semente: int = 0) -> str | None:
    """A mensagem pronta da abordagem (sem IA). None se este lead já recebeu a mesma."""
    ola = f"Oi, {nome}!" if nome else "Oi!"
    convites = _CONVITE.get(etapa or "sdr", _CONVITE["sdr"])
    if abordagem in _SO_DO_CLOSER_EM_DIANTE and (etapa or "sdr") in ("sdr", "periododegraca"):
        return None
    if abordagem in _PRECISA_DE_FATO:
        permitidos = fatos_permitidos(familia, abordagem, fatos, etapa)
        corpos = [f"Uma coisa que pouca gente sabe:\n\n*{t}*" if abordagem == "mito" else
                  f"Um alerta importante ⏳\n\n*{t}*" if abordagem == "urgencia" else f"Pensa no que pode mudar:\n\n✅ *{t}*"
                  for t in permitidos]
    else:
        corpos = [_PRONTA[abordagem]] if abordagem in _PRONTA else []
    ja = {" ".join(str(e).split()) for e in enviados or []}
    if abordagem == "videochamada":
        convites = ("Quer que eu peça para te chamarem por vídeo?",)
    livres = [c for c in convites if not any(c in str(e) for e in enviados or [])] or list(convites)
    for i, corpo in enumerate(corpos):
        texto = f"{ola} {corpo}\n\n{livres[(semente + i) % len(livres)]}"
        if " ".join(texto.split()) not in ja and not any(" ".join(corpo.split()) in e for e in ja):
            return texto
    return None


# ------------------------------------------------------------------ texto para os dois agentes
# O tom, em mensagens inventadas (nenhum lead real). Quem vende BPC vê a do auxílio-acidente e o contrário: modelo pequeno
# copia o exemplo do próprio produto. problema_da_mensagem recusa a mensagem parecida com o exemplo.
EXEMPLOS: dict[str, dict[str, str]] = {
    "pergunta_com_motivo": {
        "aa": (
            "Marcos, sobre a queda da escada que você me contou: tem um detalhe que pesa bastante.\n"
            "\n"
            "O jeito que você trabalhava na época *muda o caminho do seu caso*, por isso eu pergunto.\n"
            "\n"
            "Quando caiu, você estava de carteira assinada?"
        ),
        "bpc": (
            "Dona Lourdes, a senhora me disse que hoje os filhos ajudam a fechar o mês.\n"
            "\n"
            "Antes de decidir qualquer coisa, é bom saber direitinho como o BPC funciona, *sem palavra difícil*. 🙂\n"
            "\n"
            "Posso explicar agora?"
        ),
    },
    "facilitar": {
        "aa": (
            "Data de acidente antigo some da cabeça mesmo, é normal.\n"
            "\n"
            "Esquece o dia e o mês. Pode ser *bem por alto*, ou um áudio contando do seu jeito.\n"
            "\n"
            "Sua queda de moto foi antes ou depois de 2020?"
        ),
        "bpc": (
            "Com criança em casa, parar pra digitar é difícil mesmo.\n"
            "\n"
            "Então vamos no seu ritmo: *um dado de cada vez*, e pode ser por áudio. Eu vou anotando por aqui.\n"
            "\n"
            "Consegue me dizer agora o nome completo do seu menino?"
        ),
    },
    "mito": {
        "aa": (
            "Tombo de moto, queda em casa, pancada no futebol: pouca gente imagina, mas *acidente fora do trabalho também entra* no auxílio-acidente.\n"
            "\n"
            "Se ficou alguma dificuldade no corpo depois disso, vale olhar com calma.\n"
            "\n"
            "Foi mais ou menos isso que aconteceu com você?"
        ),
        "bpc": (
            "Filho indo bem na escola e melhorando na terapia é coisa boa, e *não fecha a porta do BPC*.\n"
            "\n"
            "Tem mãe que desiste antes de perguntar por causa disso. O caso do seu menino dá pra olhar com calma, por aqui mesmo.\n"
            "\n"
            "Vamos ver isso agora?"
        ),
    },
    "dor": {
        "aa": (
            "Cirlene, tem dia que você não consegue segurar a tesoura. Pra quem costura, isso muda o serviço inteiro.\n"
            "\n"
            "É *essa dificuldade do dia a dia* que conta na hora de ver o seu caso.\n"
            "\n"
            "Quer me contar, até por áudio, como está a mão hoje?"
        ),
        "bpc": (
            "Dois ônibus pra ir à terapia e dois pra voltar. Foi isso que você me contou, Jussara.\n"
            "\n"
            "Essa rotina *precisa aparecer no pedido dele*, porque mostra o cuidado que ele exige toda semana.\n"
            "\n"
            "Posso te explicar como a gente leva isso pro pedido?"
        ),
    },
    "urgencia": {
        "aa": (
            "No auxílio-acidente, Wellington, o dia do pedido faz diferença. ⏳\n"
            "\n"
            "Pra quem não recebeu auxílio-doença, como no seu caso, em regra o valor *só conta do pedido pra frente*, se for aprovado.\n"
            "\n"
            "O tempo de espera fica fora dessa conta.\n"
            "\n"
            "Bora adiantar um pedacinho hoje?"
        ),
        "bpc": (
            "Seu Osvaldo, o senhor fez 65 anos em outubro e ainda não pediu o BPC.\n"
            "\n"
            "Quando é aprovado, em regra ele *conta a partir do dia do pedido*. ⏳\n"
            "\n"
            "O primeiro passo é pequeno e dá pra fazer por aqui. Quer começar hoje?"
        ),
    },
    "ganho": {
        "aa": (
            "Pensa no aluguel com uma ajuda a mais todo mês, Edvaldo.\n"
            "\n"
            "Se o seu auxílio-acidente for aprovado, *o valor entra junto com o salário*. Você não precisa largar a obra pra receber.\n"
            "\n"
            "Quer que eu te mostre como funciona?"
        ),
        "bpc": (
            "Remédio, gás, conta de luz. A senhora me contou que todo mês tem que escolher qual pagar.\n"
            "\n"
            "Se o BPC for aprovado, é *um salário mínimo por mês* pra ajudar nessas contas.\n"
            "\n"
            "Vamos olhar o seu caso hoje, dona Zefa?"
        ),
    },
    "custo_zero": {
        "aa": (
            "Fábio, o aperto de agora não te impede de conversar.\n"
            "\n"
            "Você não tira nada do bolso agora: os honorários só são pagos *se o benefício for aprovado*. ✅\n"
            "\n"
            "Podemos dar o próximo passo?"
        ),
        "bpc": (
            "Sua filha faz bem em perguntar do preço, dona Neide. 🙂\n"
            "\n"
            "Pode contar pra ela assim: os honorários *só são pagos se o BPC for aprovado*. Pra começar, nada.\n"
            "\n"
            "Quer terminar os dados hoje?"
        ),
    },
    "confianca": {
        "aa": (
            "Ter cuidado com o CPF é coisa certa, Luciana.\n"
            "\n"
            "Pode perguntar o que quiser antes, *quantas vezes precisar*. Não precisa ter pressa nenhuma.\n"
            "\n"
            "Quer me perguntar alguma coisa antes de seguir?"
        ),
        "bpc": (
            "Você está certa em querer saber com quem está falando, Rosângela.\n"
            "\n"
            "Aqui é o escritório mesmo, e a conversa toda fica guardada neste WhatsApp. *Quem decide é você*, no seu tempo.\n"
            "\n"
            "O que te deixaria mais tranquila pra continuar?"
        ),
    },
    "videochamada": {
        "aa": (
            "Você está certo em querer saber com quem está falando, Otávio. 🙂\n"
            "\n"
            "Se você quiser, alguém da nossa equipe faz uma *videochamada* com você. Aí você vê quem está do outro lado e pergunta o que quiser.\n"
            "\n"
            "Quer que eu peça pra marcarem?"
        ),
        "bpc": (
            "Dona Ivete, pra senhora e o seu filho decidirem juntos, às vezes conversar é mais fácil do que ler. 🙂\n"
            "\n"
            "Alguém da nossa equipe pode fazer uma *videochamada* com vocês, pelo WhatsApp mesmo.\n"
            "\n"
            "Posso pedir pra chamarem a senhora?"
        ),
    },
    "responder_duvida": {
        "aa": (
            "Não, Valdemir, você não precisa parar de trabalhar. 🙂\n"
            "\n"
            "Quem recebe o auxílio-acidente pode continuar no serviço: se for aprovado, *o valor entra junto com o salário*.\n"
            "\n"
            "Quer que eu te explique o resto, bem rapidinho?"
        ),
        "bpc": (
            "Dá pra pedir, sim, mesmo sem nunca ter pago o INSS.\n"
            "\n"
            "Essa era a sua pergunta, e *o BPC não exige pagamento antes*. O próximo passo é olhar o caso com calma. 🙂\n"
            "\n"
            "O pedido seria pra você ou pra alguém da sua casa?"
        ),
    },
    "falta_pouco": {
        "aa": (
            "Nome, CPF e endereço já estão anotados, Renildo. A parte mais demorada você já fez. ✅\n"
            "\n"
            "O que vem agora é *uma palavra só*, pra colocar no contrato: o seu estado civil.\n"
            "\n"
            "Você é casado, solteiro ou outro?"
        ),
        "bpc": (
            "Patrícia, o contrato do seu menino está quase pronto, e você já passou todos os dados.\n"
            "\n"
            "*Falta só uma conferida* no resumo que está aqui na conversa, pra nenhum nome sair errado.\n"
            "\n"
            "Está tudo certinho nele?"
        ),
    },
    "ajuda_tecnica": {
        "aa": (
            "Link de contrato às vezes empaca no celular, e a culpa não é sua. 🙂\n"
            "\n"
            "Pode ser na hora de abrir, no código ou na foto. Me diz onde parou e *eu vou junto com você*, uma tela de cada vez.\n"
            "\n"
            "O seu abriu ou travou?"
        ),
        "bpc": (
            "Dona Iracema, com o seu neto do lado fica bem mais fácil assinar.\n"
            "\n"
            "Ele abre o link e *a senhora assina com o dedo*, na tela mesmo. Se travar em alguma parte, eu explico devagar.\n"
            "\n"
            "Ele já está aí com a senhora?"
        ),
    },
    "passo_a_passo": {
        "aa": (
            "Assinar pelo celular é mais simples do que parece, Josué:\n"
            "\n"
            "1. Toque no link do contrato\n"
            "2. Leia e confira o seu nome\n"
            "3. Siga a tela e *assine com o dedo*\n"
            "\n"
            "Quer fazer agora comigo?"
        ),
        "bpc": (
            "Daiane, pra assinar o contrato do seu filho você nem precisa sair de casa.\n"
            "\n"
            "Primeiro, toque no link.\n"
            "Depois, leia com calma e confira os dados.\n"
            "Por último, *assine com o dedo* na tela.\n"
            "\n"
            "Vamos fazer agora, uma parte de cada vez?"
        ),
    },
    "decisao": {
        "aa": (
            "Genivaldo, vou direto ao ponto: o seu braço não levanta desde a batida, e *saber se existe um caminho pra isso* está a poucas perguntas daqui.\n"
            "\n"
            "Você escolhe o que fica melhor.\n"
            "\n"
            "Seguimos agora ou na hora do almoço?"
        ),
        "bpc": (
            "O seu contrato do BPC já está pronto aqui na conversa, Célia.\n"
            "\n"
            "Conversar com o marido é uma boa ideia, e *a decisão é de vocês*. Se quiserem, eu explico qualquer parte pros dois.\n"
            "\n"
            "Prefere assinar agora ou com ele do lado?"
        ),
    },
}


def exemplo(abordagem: str, familia: str) -> str:
    """Um exemplo da abordagem, de outro benefício."""
    par = EXEMPLOS.get(abordagem, {})
    return par.get("bpc" if familia == "auxilio_acidente" else "aa") or ""


def guia_do_menu(opcoes: list[str]) -> str:
    return "\n".join(f"- {c}: {ABORDAGENS[c].nome} ({ABORDAGENS[c].quando})" for c in opcoes)


def guia_dos_silencios() -> str:
    return "\n".join(f"- {c}: {descricao}" for c, (descricao, _) in SILENCIOS.items())


def bloco_da_abordagem(abordagem: str, *, familia: str, fatos: dict[str, Any] | None, etapa: str | None,
                       apos_horas: float | None, ultima_da_janela: bool = False) -> str:
    """A parte do prompt de quem escreve: o objetivo do toque, a abordagem e o que pode ser afirmado."""
    a = ABORDAGENS[abordagem]
    permitidos = fatos_permitidos(familia, abordagem, fatos, etapa)
    partes = [f"# ABORDAGEM DESTE TOQUE: {a.nome}\n{OBJETIVO_DO_MOMENTO[momento(apos_horas)]}\n{a.como}"]
    if permitidos:
        partes.append("FATOS PERMITIDOS (use no máximo um, com palavras simples e sem mudar o sentido):\n"
                      + "\n".join(f"- {t}" for t in permitidos))
    if modelo := exemplo(abordagem, familia):
        partes.append("EXEMPLO DE TOM (outra pessoa, outro benefício). Escreva com esse jeito simples e caloroso; não copie frase, nome, "
                      "fato nem pergunta dele:\n\"\"\"\n" + modelo + "\n\"\"\"")
    if ultima_da_janela:
        partes.append("Esta é a última mensagem escrita por você antes de o WhatsApp fechar a conversa: o que importa é "
                      "conseguir uma resposta agora, qualquer que seja. A pergunta final tem de ser respondida com uma "
                      "palavra. Não fale da janela nem de prazo do WhatsApp.")
    return "\n\n".join(partes)
