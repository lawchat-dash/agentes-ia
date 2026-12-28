"""Supervisor das trocas de etapa (dono, 20/12): "uma IA toma a decisão, a outra analisa se a IA foi certa".

Quando a IA passa o lead para o Closer (qualificou) ou para o Desqualificado, um modelo mais forte relê a conversa inteira,
com o roteiro da etapa de onde o lead sai (o do escritório, que o cliente edita) e a régua do dono, e diz se a decisão
está certa. Tudo fica nos eventos (EVENTO) e aparece no Placar da IA, quadro Supervisor.

Duas fases, sozinhas:
  silencioso  as primeiras LIGAR_DEPOIS_DE trocas julgadas: só julga e grava (ação na fila, depois do turno; nada muda
              para o lead).
  ativo       daí em diante: julga ANTES de a troca valer. Discordou: a IA recebe a correção e refaz; se insistir, a troca
              não acontece e sai a pergunta que o supervisor indicou. Sempre no sentido de seguir conversando: o
              supervisor nunca desqualifica nem qualifica sozinho, e julga uma vez por troca (sem pingue-pongue).

AGENTESIA_SUPERVISOR: auto (padrão: silencioso até LIGAR_DEPOIS_DE, depois ativo) | silencioso | ativo | desligado.
Modelo: AGENTESIA_MODELO_SUPERVISOR (padrão gpt-6-luna; dono, 21/12, custo). O custo vai na conta de cada escritório (dono, 20/12), como
"Supervisor" no relatório de consumo (papel "supervisor" em agentesia_chamadas_ia), em silêncio e decidindo.
"""

from __future__ import annotations

import os
import time
from typing import Any

from app import conferencia_desq

EVENTO = "supervisor_julgou"
PAPEL_IA = "supervisor"
ACAO = "supervisionar_troca"
LIGAR_DEPOIS_DE = 30
# 21/12: das 37 primeiras trocas ele discordou de 9, e 8 eram alarme falso: cobrava a "linha do sistema" (interna, que ele não
# via), seguro-desemprego quando a data já decidia e confirmação do que o lead tinha dito. Mudou o que ele lê e a regra: a
# contagem até decidir recomeça. Suba a versão sempre que mudar SISTEMA ou o conteúdo.
# 23/12: entrou a resposta duvidosa (item 8), sem subir a versão de propósito: a "errada", que segura a troca, não mudou, e a
# "duvida" só pede para a IA perguntar (leve, ela decide). Subir desligaria a proteção que já funciona por 30 trocas.
VERSAO = 2
TROCAS = {("sdr", "closer"), ("periododegraca", "closer"), ("sdr", "desqualificado"),
          ("periododegraca", "desqualificado"), ("closer", "desqualificado")}
_ROTEIRO_MAX = 12000

ESQUEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"veredito": {"type": "string", "enum": ["certa", "errada", "duvida"]},
                   "prova": {"type": "string"}, "explicacao": {"type": "string"}, "pergunta": {"type": "string"}},
    "required": ["veredito", "prova", "explicacao", "pergunta"],
}

_REGUA = conferencia_desq.SISTEMA[conferencia_desq.SISTEMA.index("RÉGUA: AUXÍLIO-ACIDENTE"):conferencia_desq.SISTEMA.index("SAÍDA:")]

SISTEMA = f"""Você é o supervisor de uma IA de atendimento de escritórios de advocacia previdenciária no WhatsApp. A IA \
acabou de decidir passar o lead de uma etapa para outra. Antes de a troca valer, você relê tudo e diz se a decisão está \
certa. Os dois erros custam caro: desqualificar quem tem direito (o pior) e mandar para a proposta quem tem um motivo \
claro para não seguir ou de quem faltou perguntar o que o roteiro exige.

Como decidir:
1. Leia o ROTEIRO DA ETAPA (é do escritório e vale) e a RÉGUA abaixo. Se o roteiro e a régua divergirem, vale o roteiro.
2. Passagem para o CLOSER (qualificou): só duas coisas contam. (a) O LEAD disse algo que desqualifica pela régua. (b) Nunca \
foi perguntado nem dito algo que DECIDE se ele tem direito: se já tem advogado neste pedido; no auxílio-acidente, mais ou \
menos quando foi o acidente e se trabalhava de carteira (ou era segurado) na época; no BPC, a renda da casa e se já recebe \
benefício. Pergunta feita e respondida vale, mesmo com poucas palavras; "não sei" vale. Resposta que não dá para entender \
não vale como resposta (item 8). Detalhe que não decide o direito (documento \
médico, papel do trabalho rural já perguntado, exames, por quanto tempo recebeu auxílio-doença, mês exato, outras rendas miúdas) a equipe vê depois: nunca é \
motivo de "errada", mesmo que o roteiro peça.
3. Passagem para o DESQUALIFICADO: ache o motivo e a prova dele na fala do LEAD. Pergunta da atendente, texto de anúncio e \
descrição de imagem não são prova. Veja se o lead corrigiu ou explicou outra coisa depois.

4. CONTA DO SISTEMA: quando vier, ela é a conferência oficial das datas e vale mais que o roteiro. "coberta" = pode ir ao CLOSER; "não coberta pelas datas" = pode ir ao DESQUALIFICADO. Nunca marque "errada" porque o roteiro fala de "linha do sistema" ou de confirmação do sistema: isso é interno e não aparece na conversa.
5. Seguro-desemprego só importa quando faz diferença: quem saiu do emprego menos de 1 ano antes do acidente já está coberto, e quem saiu mais de 3 anos antes já não está. Nesses casos, não ter perguntado do seguro nunca é "errada".
6. Já vale como resposta, sem precisar confirmar: recebeu auxílio-doença por este acidente, ou contou do emprego na época ("trabalhava no banco", "nas minhas férias", profissão na carteira) = era segurado; já tem processo deste pedido com outro escritório = tem advogado, desqualifica; "fiz sozinho" ou "pedi por conta própria" = não tem advogado. MEI, autônomo ou RPA na data, sem carteira recente, não dá direito.
7. Lead que hesitou ("vou agradecer", "faz muito tempo") mas continuou respondendo não desistiu: a passagem está certa. Um "sim" que responde a outra pergunta não vale como resposta da pergunta do advogado.

8. RESPOSTA DUVIDOSA. Só para o que DECIDE o direito (item 2 e o motivo da desqualificação), confira se a resposta do lead é \
clara. Não é clara quando: ele disse coisas opostas ("não", "não" e depois "sempre carteira assinada"); a frase não faz \
sentido e parece áudio mal transcrito ("carteira assim, nada"); foi um "sim" seco a uma pergunta com duas opções ("ou"); a \
resposta fala de outro acidente ou de outra pessoa; ou as datas não combinam (acidente em 2007, saída do emprego em 2023). \
Nesses casos, se ele não esclareceu depois, é "duvida", com a pergunta que esclarece. Resposta curta mas clara ("não", \
"registrado", "2019") nunca é duvidosa. Falta de papel ou de documento (médico ou rural) nunca é "duvida", e nunca peça para \
repetir uma pergunta que a atendente já fez duas vezes.

veredito = "certa" quando a troca segue o roteiro e a régua, mesmo que a IA tenha explicado mal.
veredito = "errada" só com razão concreta: falta uma pergunta que o roteiro exige antes da passagem, há um motivo de \
desqualificar dito pelo lead (na passagem ao Closer), ou o motivo da desqualificação não está provado ou não desqualifica.
veredito = "duvida" quando falta informação para saber. Na dúvida, "duvida", nunca "errada".

{_REGUA}
SAÍDA: prova = a fala exata do lead que sustenta o veredito ("" se não houver); explicacao = 1 ou 2 frases simples, para \
quem não é advogado; pergunta = se "errada" ou "duvida", a UMA pergunta curta e gentil que a atendente deve fazer agora ao lead para \
continuar a conversa (a que falta, ou a confirmação do motivo; na resposta duvidosa, de sim ou não, com as palavras do lead); \
se "certa", ""."""


def modo() -> str:
    valor = os.environ.get("AGENTESIA_SUPERVISOR", "auto").strip().lower()
    return valor if valor in ("auto", "silencioso", "ativo", "desligado") else "auto"


def modelo() -> str:
    return os.environ.get("AGENTESIA_MODELO_SUPERVISOR", "").strip() or "gpt-6-luna"


def julga(de: str | None, para: str | None) -> bool:
    return (str(de or ""), str(para or "")) in TROCAS


_contagem: dict[str, Any] = {"em": float("-inf"), "n": 0}


async def julgadas(pool: Any) -> int:
    """Quantas trocas o supervisor já julgou com o modelo de agora (todas as contas). Guardado por 2 min. Trocou de modelo
    (Sol -> Luna, 21/12): a contagem até ligar recomeça, porque quem vai decidir é outro."""
    if time.monotonic() - _contagem["em"] < 120:
        return int(_contagem["n"])
    n = await pool.fetchval("select count(*) from agentesia_eventos where tipo = $1 and detalhe->>'modelo' = $2 "
                            "and coalesce((detalhe->>'versao')::int, 1) = $3", EVENTO, modelo(), VERSAO)
    _contagem.update(em=time.monotonic(), n=int(n or 0))
    return int(n or 0)


async def ativo(pool: Any) -> bool:
    """O supervisor já decide (antes da troca valer)? No automático, liga sozinho na trigésima troca julgada."""
    atual = modo()
    if atual in ("ativo", "desligado", "silencioso"):
        return atual == "ativo"
    try:
        return await julgadas(pool) >= LIGAR_DEPOIS_DE
    except Exception:  # noqa: BLE001 - sem a contagem, continua em silêncio
        return False


def acao(id_lead: str, id_turno: str, de: str, para: str) -> dict[str, Any]:
    return {"tipo": ACAO, "chave_unica": f"{id_lead}:{id_turno}:{ACAO}", "dados": {"de": de, "para": para}, "atraso_s": 5}


def conta_do_sistema(fatos: dict[str, Any] | None, regras: Any = None) -> str:
    """O que a ficha e a conta do período de graça já dizem do Auxílio-Acidente: o supervisor cobrava sem ter como ver."""
    from app.cerebro import contexto

    fatos = fatos or {}
    ditos = {"acidente_ano": "ano do acidente", "vinculo_na_data": "trabalho na data do acidente", "auxilio_doenca": "recebeu auxílio-doença",
             "demissao_ano": "ano da saída do emprego", "seguro_desemprego": "recebeu seguro-desemprego",
             "tem_advogado_no_caso": "tem advogado neste pedido"}
    linhas = [f"- {rotulo}: {fatos[c]}" for c, rotulo in ditos.items() if fatos.get(c) not in (None, "")]
    if fatos.get("acidente_ano") not in (None, "") and str(fatos.get("vinculo_na_data") or "") != "clt" \
            and (conta := contexto.cobertura_na_data_do_acidente(fatos, regras)) and conta[0] in ("dentro", "fora"):
        linhas.append(f"- situação no INSS na data do acidente: {conta[1]}")
    return "CONTA DO SISTEMA (ficha do lead):\n" + "\n".join(linhas) if linhas else ""


def regras_da_troca(config: Any, fatos: dict[str, Any] | None, regras_do_periodo: Any = None) -> str:
    """O que vai antes do roteiro: a regra própria do escritório no BPC, se houver, e a conta do sistema."""
    from app.cerebro import catalogo

    regra = catalogo.triagem_bpc(config if isinstance(config, dict) else None)
    return "\n\n".join(t for t in (regra.para_quem_confere(fatos) if regra else "", conta_do_sistema(fatos, regras_do_periodo)) if t)


def conteudo(*, caso: str, de: str, para: str, roteiro: str | None, mensagens: list[dict[str, Any]], regras: str = "") -> str:
    """mensagens: [{autor: lead|ia|humano|você|atendente, texto}], mais antiga primeiro, até a resposta da troca."""
    normal = [{**m, "autor": {"você": "ia", "atendente": "humano"}.get(str(m.get("autor")), m.get("autor"))} for m in mensagens]
    roteiro_txt = (roteiro or "").strip()[:_ROTEIRO_MAX] or "(sem roteiro próprio: use a régua)"
    return (f"BENEFÍCIO DO AGENTE: {caso or 'não informado'}\nTROCA DECIDIDA PELA IA: de {de} para {para}\n{regras}\n\n"
            f"ROTEIRO DA ETAPA {de.upper()} (do escritório):\n{roteiro_txt}\n\n"
            f"CONVERSA (mais antiga primeiro; a última fala da IA é a resposta em que ela fez a troca):\n"
            f"{conferencia_desq.conversa(normal)}")


def detalhe(dados: dict[str, Any], *, de: str, para: str, modo_atual: str, chamadas: list[Any]) -> dict[str, Any]:
    veredito = str(dados.get("veredito") or "duvida")
    return {"veredito": veredito if veredito in ("certa", "errada", "duvida") else "duvida", "de": de, "para": para,
            "modo": modo_atual, "prova": str(dados.get("prova") or "")[:300],
            "explicacao": str(dados.get("explicacao") or "")[:500],
            "pergunta": str(dados.get("pergunta") or "").strip()[:300], "modelo": modelo(), "versao": VERSAO,
            "custo_usd": round(sum(float(getattr(c, "custo_usd", 0) or 0) for c in chamadas), 5)}


def orientacao(d: dict[str, Any]) -> str:
    return (f"O supervisor releu a conversa e discorda da passagem para {d['para']}: {d['explicacao']} Não faça a "
            "passagem nesta resposta (transferir_para vazio): continue a conversa"
            + (f" e pergunte: \"{d['pergunta']}\"" if d.get("pergunta") else "") + ".")


def orientacao_da_duvida(d: dict[str, Any]) -> str:
    """23/12 (auditoria de 22/12: Joselei, Vangleibson, Cleber, Luciano, Daniel): a resposta que decidia o direito era confusa ou
    contraditória, foi aceita como certa e o lead passou de etapa. Agora a IA esclarece uma vez antes."""
    return (f"Antes de passar para {d['para']}, releia a conversa: uma resposta que decide o caso não ficou clara. "
            f"{d['explicacao']} Se o lead não esclareceu, não passe agora (transferir_para vazio) e pergunte só isto: "
            f"\"{d['pergunta']}\" Se ele já esclareceu, siga.")


def descricao(d: dict[str, Any]) -> str:
    rotulo = {"certa": "concordou", "errada": "discordou", "duvida": "ficou em dúvida"}[d["veredito"]]
    return f"Supervisor {rotulo} da troca {d['de']} → {d['para']}: {d['explicacao'][:300]}"
