"""Relatório de atendimento: junta números, pontos medidos e leitura num só `dados` (JSON), que a tela revisa e o PDF imprime.

montar()       lê a conta e o período, mede, lê as conversas (se houver chave) e fecha.
fechar()       junta tudo de novo a partir do que já foi lido: é o que roda depois de importar a leitura do Claude Code.
com_edicoes()  o relatório como sai no PDF: aplica o que a equipe mudou na revisão e escreve os textos com as contas do que ficou.
Sem leitura o relatório sai do mesmo jeito, com os números do Placar, os pontos que os horários provam e os erros que as
auditorias já confirmaram; `leitura.situacao` diz isso na tela.
"""

from __future__ import annotations

import asyncio
import copy
import os
import re
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable

from app.cerebro.sinais import link_da_conversa
from app.gestao import atendimento_calculo as calculo
from app.gestao import atendimento_dados, atendimento_leitura as leitura, atendimento_pontos as pontos_
from app.gestao import atendimento_sumario as sumario
from app.gestao import placar_calculo as calc
from app.gestao.atendimento_dados import Conversa, DadosDaConta
from app.gestao.atendimento_pontos import BONS, ETAPA, LADOS, MENSAGEM, MOTIVOS, TIPOS

VERSAO = 1
EM_PARALELO = 3
MAX_RETORNOS = 24
TETO_USD = 15.0                  # um relatório nunca passa disto; muda por AGENTESIA_RELATORIO_TETO_USD
_ORDEM_PESO = {"alto": 0, "medio": 1, "baixo": 2}
A_CADA_PROPOSTA = 2              # na lista de quem chamar, uma proposta parada a cada dois contratos sem assinatura
_ORDEM_ETAPA = {"assinatura": 0, "contratos": 1, "analise": 2, "closer": 3, "sdr": 4}
Avisar = Callable[[str, int, int], Awaitable[None]]


async def _calado(_etapa: str, _feito: int, _total: int) -> None:
    return None


def janela(de: date, ate: date) -> tuple[datetime, datetime]:
    return datetime(de.year, de.month, de.day, tzinfo=calc.BRASILIA), datetime(ate.year, ate.month, ate.day, tzinfo=calc.BRASILIA) + timedelta(days=1)


# ------------------------------------------------------------------ a primeira parte: só o que o banco diz
def basico(d: DadosDaConta, de: date, ate: date, agora: datetime) -> dict[str, Any]:
    ini, fim = janela(de, ate)
    return {
        "versao": VERSAO, "conta": {"id": d.id, "nome": d.nome}, "de": de.isoformat(), "ate": ate.isoformat(), "lido_em": agora.isoformat(),
        "festivas": calculo.datas_festivas(de, ate), "numeros": calculo.numeros(d, de, ate, agora),
        "medidos": pontos_.medidos(d, ini, fim, agora) + pontos_.registrados(d, ini, fim),
        "leituras": {}, "leitura": {"situacao": "sem_leitura", "escolhidas": 0, "lidas": 0, "motivo": "", "recusados": []}, "sintese": None,
    }


def _ficha(c: Conversa, config: dict[str, Any], nome_dito: str = "") -> dict[str, Any]:
    return {"nome": atendimento_dados.nome_para_ver(c.nome), "nome_dito": nome_dito, "etapa": c.etapa, "etapa_nome": ETAPA.get(c.etapa, c.etapa), "link": link_da_conversa(config, c.sessao),
            "chegou": c.linha["criado_em"].isoformat(), "produto": c.produto, "com_perfil": c.linha["em_n2"] is not None, "assinou": c.assinou is not None}


def _antes(c: Conversa, ids: list[str], quantas: int = 3) -> list[dict[str, Any]]:
    """As falas logo antes da primeira citada: sem elas, um "ok" ou um "pode sim" sozinho não mostra o que estava acontecendo."""
    alvo = set(ids)
    i = next((i for i, m in enumerate(c.msgs) if m.id in alvo), 0)
    if not i:
        return []
    perto = [m.id for m in c.msgs[:i] if c.msgs[i].em - m.em <= timedelta(days=3)]
    return _falas(c, perto[-quantas:])


def _falas(c: Conversa, ids: list[str]) -> list[dict[str, Any]]:
    """As mensagens citadas, prontas para o balão do PDF e da revisão."""
    por_id = {m.id: m for m in c.msgs}
    saida = []
    for m in (por_id[i] for i in ids if i in por_id):
        texto = leitura.texto_da_mensagem(replace(m, texto=atendimento_dados.fala_limpa(m.texto)), 420)
        saida.append({"id": m.id, "autor": m.autor, "em": m.em.isoformat(), "quando": calculo.quando(m.em), "tipo": m.tipo, "texto": re.sub(r"^\(\w+\) ", "", texto)})
    return saida


# ------------------------------------------------------------------ a segunda parte: junta com a leitura
def _juntar(base: dict[str, Any], por_id: dict[str, Conversa]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(pontos do relatório, descartados com o motivo). A falta de contato que os horários já provaram ganha o detalhe da leitura em
    vez de virar dois pontos; tom, dúvida mal respondida e outro benefício são outro assunto e ficam no grupo deles."""
    ficam: list[dict[str, Any]] = []
    fora: list[dict[str, Any]] = []
    leituras = base["leituras"]
    for lead, lista in leitura.fatos_por_lead(base["medidos"]).items():
        lida = leituras.get(lead)
        for _k, p in lista:
            if lida and (por_que := lida["negados"].get(leitura.chave_do_ponto(p))) is not None:
                fora.append({"lead": lead, "tipo": p["tipo"], "por_que": por_que})
            else:
                ficam.append(dict(p))
    por_lead: dict[str, list[dict[str, Any]]] = {}
    for p in ficam:
        por_lead.setdefault(p["lead"], []).append(p)
    for lead, lida in leituras.items():
        for p in lida["pontos"]:
            if not lida["conferida"] and p["peso"] != "baixo":
                continue                                              # espera a segunda leitura: continua guardado, fora do relatório
            iguais = [x for x in por_lead.get(lead, []) if x["origem"] == "registrado" and p["lado"] == "ia"
                      and (x["tipo"] == p["tipo"] or set(x["mensagens"]) & set(p["mensagens"]))]
            if iguais:                                                # o texto da leitura é o que serve para o cliente
                ficam.remove(iguais[0])
                por_lead[lead].remove(iguais[0])
                ficam.append(p | {"corrigido": iguais[0].get("corrigido", False), "registro": iguais[0].get("registro")})
                continue
            aberto = next((x for x in por_lead.get(lead, []) if x["origem"] == "medido" and x["lado"] in ("equipe", "supervisao")), None)
            if p["tipo"] in pontos_.FALTOU_PESSOA and aberto is not None and not aberto.get("detalhe"):
                aberto["detalhe"], aberto["o_que_fazer"] = p["o_que_houve"], p.get("o_que_fazer") or ""
                aberto["mensagens"] = list(dict.fromkeys(aberto["mensagens"][:1] + p["mensagens"] + aberto["mensagens"][1:]))[:4]
                continue
            ficam.append(dict(p))
        for p in por_lead.get(lead, []):
            if p["origem"] == "medido" and not p.get("detalhe") and lida["resumo"]:
                p["detalhe"] = lida["resumo"]
    vistos: Counter[str] = Counter()
    for p in ficam:
        c = por_id.get(p["lead"])
        nome = f"{p['tipo']}:{p['lead'][:8]}"
        vistos[nome] += 1
        p["id"] = nome if vistos[nome] == 1 else f"{nome}:{vistos[nome]}"
        p["quando"] = calculo.quando(datetime.fromisoformat(p["em"]))
        p["falas"] = _falas(c, p["mensagens"]) if c else []
        p["antes"] = _antes(c, p["mensagens"]) if c else []
        # detalhe pequeno e erro registrado sem texto para o cliente nascem desmarcados: ficam na revisão, não no PDF
        p["incluir"] = p["peso"] != "baixo" and bool(p["o_que_houve"])
        if p["aberto"] and (leituras.get(p["lead"]) or {}).get("assinou"):
            p["incluir"] = False                                      # a conversa diz que assinou: a equipe LawChat confere antes
    ficam.sort(key=lambda p: (_ORDEM_PESO[p["peso"]], -p.get("uteis", 0), p["em"]))
    return ficam, fora


def _retornos(base: dict[str, Any], pontos: list[dict[str, Any]], por_id: dict[str, Conversa]) -> list[dict[str, Any]]:
    """Quem vale chamar hoje: da leitura; para quem não foi lido, do ponto em aberto com uma mensagem padrão."""
    saida = []
    for lead, lida in base["leituras"].items():
        c = por_id.get(lead)                                          # a leitura pode ser de ontem: vale a situação de agora
        if lida["retorno"] and c and not c.assinou and c.etapa != "desqualificado" and not calculo.fora_da_conta(c):
            depois = calculo.ultima(c, "lead", "equipe")
            # Alguém escreveu depois da leitura: o motivo e a mensagem podem não valer mais. Fica na revisão, desmarcado.
            saida.append({"lead": lead, **lida["retorno"], "incluir": True, "velho": bool(lida.get("ate") and depois and depois.em > datetime.fromisoformat(lida["ate"]))})
    for p in pontos:
        if p["aberto"] and p["tipo"] in MENSAGEM and p["lead"] not in base["leituras"]:
            saida.append({"lead": p["lead"], "prioridade": "alta" if p["peso"] == "alto" else "media", "motivo": p["o_que_houve"],
                          "mensagem": MENSAGEM[p["tipo"]], "incluir": True})
    ultima = {i: (m.em if (m := calculo.ultima(por_id[i], "lead")) else por_id[i].linha["criado_em"]) for i in {r["lead"] for r in saida}}
    esperando = {p["lead"] for p in pontos if p["peso"] == "alto" and (p["aberto"] or p["tipo"] == "ia_travou")}
    assinar = {i for i, l in base["leituras"].items() if l["motivo"] == "assinatura"}          # já disse sim, mesmo que o contrato não tenha chegado
    saida.sort(key=lambda r: (r["prioridade"] != "alta", r["lead"] not in esperando, -ultima[r["lead"]].timestamp()))
    com_contrato = [r for r in saida if _ORDEM_ETAPA.get(por_id[r["lead"]].etapa, 9) < 2 or por_id[r["lead"]].contrato or r["lead"] in assinar]
    resto = [r for r in saida if r not in com_contrato]
    intercalados: list[dict[str, Any]] = []
    while com_contrato or resto:
        intercalados += com_contrato[:A_CADA_PROPOSTA] + resto[:1]
        del com_contrato[:A_CADA_PROPOSTA], resto[:1]
    intercalados.sort(key=lambda r: (r.get("velho", False), r["prioridade"] != "alta"))
    for i, r in enumerate(intercalados):
        r["ultima"], r["incluir"] = calculo.quando(ultima[r["lead"]]), i < MAX_RETORNOS and not r.get("velho")
    return sorted(intercalados, key=lambda r: (not r["incluir"], r["prioridade"] != "alta", _ORDEM_ETAPA.get(por_id[r["lead"]].etapa, 9)))


def _motivos(base: dict[str, Any], por_id: dict[str, Conversa]) -> dict[str, Any]:
    """Por que quem está qualificado ainda não fechou, entre os que foram lidos."""
    lidos = [(i, l) for i, l in base["leituras"].items() if (c := por_id.get(i)) and c.linha["em_n2"] and not c.assinou and c.etapa != "desqualificado"]
    n = Counter(l["motivo"] for _i, l in lidos if l["motivo"])
    return {"lidos": n.total(), "lista": [{"codigo": k, "nome": MOTIVOS[k], "n": v} for k, v in n.most_common()]}


def nome_do_lead(lead: dict[str, Any] | None) -> str:
    """O nome que a pessoa disse na conversa; o do WhatsApp ("Família", apelido) fica ao lado quando é outro."""
    contato, dito = (lead or {}).get("nome") or "Lead sem nome", (lead or {}).get("nome_dito") or ""
    if not dito or calculo.simples(dito) in calculo.simples(contato).split():
        return contato
    return dito if contato == "Lead sem nome" else f"{dito} ({contato})"


def grupos(dados: dict[str, Any], lado: str | None = None, so_incluidos: bool = True) -> list[dict[str, Any]]:
    """Os pontos por tipo, na ordem do catálogo (equipe, supervisão) ou do que mais apareceu (IA)."""
    saida, textos = [], (dados.get("textos") or {}).get("grupos") or {}
    for tipo, t in TIPOS.items():
        if lado and t.lado != lado:
            continue
        lista = [p for p in dados["pontos"] if p["tipo"] == tipo and (p["incluir"] or not so_incluidos)]
        if lista:
            texto = textos.get(tipo) or {}
            saida.append({"tipo": tipo, "lado": t.lado, "titulo": t.titulo, "explica": texto.get("explica") or t.explica,
                          "fazer": texto.get("fazer") or t.fazer, "leads": len({p["lead"] for p in lista}), "pontos": lista})
    if lado == "ia":
        saida.sort(key=lambda g: (-sum(p["peso"] == "alto" for p in g["pontos"]), -g["leads"]))
    return saida


def fechar(base: dict[str, Any], d: DadosDaConta) -> dict[str, Any]:
    """O `dados` que vai para a tabela: a base mais pontos, retornos, bons exemplos e motivos."""
    por_id = {c.id: c for c in d.conversas}
    pontos, fora = _juntar(base, por_id)
    dados = {**base, "pontos": pontos, "descartados": fora, "motivos": _motivos(base, por_id), "retornos": _retornos(base, pontos, por_id)}
    dados["bons"] = [b | {"id": f"{b['tipo']}:{b['lead'][:8]}", "quando": calculo.quando(datetime.fromisoformat(b["em"])),
                          "falas": _falas(por_id[b["lead"]], b["mensagens"]), "antes": _antes(por_id[b["lead"]], b["mensagens"]), "incluir": True}
                     for l in base["leituras"].values() for b in l["bons"] if b["lead"] in por_id]
    ini, fim = janela(date.fromisoformat(base["de"]), date.fromisoformat(base["ate"]))
    dados |= {"quadro": sumario.quadro(d, ini, fim), "receita": sumario.receita(d, ini, fim), "situacao": sumario.situacao(base["leituras"], por_id)}
    # A conversa mostra a assinatura e o sistema não contou: é para a equipe LawChat conferir, não vai para o PDF.
    dados["conferir"] = [{"lead": i, "resumo": l["resumo"]} for i, l in base["leituras"].items() if l.get("assinou") and i in por_id]
    citados = {x["lead"] for k in ("pontos", "retornos", "bons", "conferir", "descartados") for x in dados[k]}
    dados["leads"] = {i: _ficha(por_id[i], d.config, (base["leituras"].get(i) or {}).get("nome") or "") for i in citados if i in por_id}
    return dados


# ------------------------------------------------------------------ a revisão
_CAMPOS = {"pontos": ("incluir", "o_que_houve", "detalhe", "o_que_fazer"), "bons": ("incluir", "o_que_houve"), "retornos": ("incluir", "motivo", "mensagem")}
_PODE_FICAR_VAZIO = {"detalhe", "o_que_fazer"}                        # nos outros, apagar o texto devolve o original


def com_edicoes(dados: dict[str, Any], edicoes: dict[str, Any] | None = None) -> dict[str, Any]:
    """O relatório como sai no PDF. As edições ficam guardadas à parte e são aplicadas aqui: gerar de novo não as perde, e os
    textos com conta ("54 leads ficaram sem contato") acompanham o que foi desmarcado."""
    e = edicoes or {}
    novo = dict(dados)
    for k, campos in _CAMPOS.items():
        mudou, chave = e.get(k) or {}, "lead" if k == "retornos" else "id"
        novo[k] = [x | {c: v for c, v in (mudou.get(x[chave]) or {}).items() if c in campos and v is not None and (v != "" or c in _PODE_FICAR_VAZIO)}
                   for x in dados[k]]
        for antes, x in zip(dados[k], novo[k]):
            if "curto" in x and x["o_que_houve"] != antes["o_que_houve"]:
                x.pop("curto")                                        # a equipe reescreveu a frase: sai a dela, inteira
    novo["textos"] = textos_padrao(novo)
    novo["textos_recusados"] = aplicar_sintese(dados["sintese"], novo) if dados.get("sintese") else []
    meus, t = e.get("textos") or {}, novo["textos"]
    for k, lados in (("plano_equipe", ("equipe", "supervisao")), ("plano_lawchat", ("ia",))):
        if not any(p["incluir"] and p["lado"] in lados for p in novo["pontos"]):
            t[k] = []                                                 # ninguém marcado daquele lado: o plano não cita o que saiu
    t["resumo"] = t["resumo"] | {k: v for k, v in (meus.get("resumo") or {}).items() if k in t["resumo"] and v}
    for tipo, x in (meus.get("grupos") or {}).items():
        if tipo in TIPOS:
            t["grupos"][tipo] = (t["grupos"].get(tipo) or {}) | {k: v for k, v in x.items() if k in ("explica", "fazer") and v}
    for k in ("bons", "plano_equipe", "plano_lawchat"):
        if isinstance(meus.get(k), list):
            t[k] = [{"titulo": str(x.get("titulo") or "").strip(), "texto": str(x.get("texto") or "").strip()} for x in meus[k] if (x.get("titulo") or "").strip()]
    return novo


def para_revisar(dados: dict[str, Any], edicoes: dict[str, Any] | None = None) -> dict[str, Any]:
    """O que a tela de revisão mostra, já com as edições: textos, pontos por grupo (marcados e desmarcados) e quem chamar."""
    r, n = com_edicoes(dados, edicoes), dados["numeros"]
    leads = dados["leads"]

    def de_quem(x: dict[str, Any]) -> dict[str, Any]:
        l = leads.get(x["lead"]) or {}
        return {"lead": x["lead"], "nome": nome_do_lead(l), "etapa": l.get("etapa_nome") or "", "link": l.get("link") or ""}

    grupos_ = [{k: g[k] for k in ("tipo", "lado", "titulo", "explica", "fazer")} | {"pontos": [
        de_quem(p) | {k: p.get(k) for k in ("id", "quando", "em", "o_que_houve", "detalhe", "o_que_fazer", "peso", "origem", "incluir", "mensagens", "falas", "corrigido")}
        for p in g["pontos"]]} for lado in LADOS for g in grupos(r, lado, so_incluidos=False)]
    return {"lados": [{"codigo": k, "titulo": v} for k, v in LADOS.items()], "textos": r["textos"], "textos_recusados": r["textos_recusados"], "grupos": grupos_,
            "retornos": [de_quem(x) | {k: x[k] for k in ("prioridade", "motivo", "mensagem", "ultima", "incluir")} for x in r["retornos"]],
            "exemplos": [de_quem(b) | {k: b[k] for k in ("id", "tipo", "quando", "em", "o_que_houve", "mensagens", "falas", "incluir")} | {"titulo": BONS[b["tipo"]]} for b in r["bons"]],
            "descartados": [de_quem(x) | {"titulo": TIPOS[x["tipo"]].titulo, "por_que": x["por_que"]} for x in dados["descartados"] if x["tipo"] in TIPOS],
            "conferir": [de_quem(x) | {"resumo": x["resumo"]} for x in dados.get("conferir") or []],
            "leitura": dados["leitura"], "lido_em": dados["lido_em"], "conversas": n["conversas"]}


def resumo(dados: dict[str, Any], edicoes: dict[str, Any] | None = None) -> dict[str, Any]:
    """O que a lista de relatórios mostra sem abrir o `dados` inteiro."""
    r, n = com_edicoes(dados, edicoes), dados["numeros"]
    return {"leads": n["leads"], "contratos": n["contratos"], "conversas": n["conversas"], "retornos": sum(x["incluir"] for x in r["retornos"]),
            "pontos": {lado: sum(p["incluir"] for p in r["pontos"] if p["lado"] == lado) for lado in LADOS},
            "leitura": {k: dados["leitura"].get(k) for k in ("situacao", "escolhidas", "lidas", "motivo")}}


# ------------------------------------------------------------------ textos
def _s(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def sem_contato(dados: dict[str, Any]) -> int:
    """Leads (não clientes) que ficaram sem contato de uma pessoa: os pontos em aberto da equipe e da supervisão."""
    return len({p["lead"] for p in dados["pontos"] if p["aberto"] and p["incluir"] and p["tipo"] != "cliente_sem_resposta"})


def textos_padrao(dados: dict[str, Any]) -> dict[str, Any]:
    """Os textos quando não há síntese: só números e o catálogo, sem opinião."""
    n = dados["numeros"]
    bons = [{"titulo": b["titulo"], "texto": b["texto"]} for b in calculo.bons_medidos(n)][:4]
    parados, chamar = sem_contato(dados), sum(r["incluir"] for r in dados["retornos"])
    da_equipe = [g for lado in ("equipe", "supervisao") for g in grupos(dados, lado) if g["tipo"] != "cliente_sem_resposta"]
    da_equipe.sort(key=lambda g: -g["leads"])
    da_ia = grupos(dados, "ia")
    fora = n["fora_do_horario"]["atendidos"]
    funcionou = (f"{_s(n['contratos'], 'contrato assinado', 'contratos assinados')} no período"
                 + (f" e {_s(fora, 'lead atendido', 'leads atendidos')} fora do horário comercial." if fora else "."))
    travou = (f"{_s(parados, 'lead ficou', 'leads ficaram')} sem contato de uma pessoa da equipe depois de pedir ajuda, ouvir a proposta ou receber o contrato."
              if parados else "Nenhum lead ficou parado sem contato da equipe no período.")
    proximo = (f"Chamar {'o lead' if chamar == 1 else f'os {chamar} leads'} da lista deste relatório, começando por quem já recebeu o contrato."
               if chamar else "Manter o ritmo e olhar os chamados da IA todos os dias.")
    return {"resumo": {"funcionou": funcionou, "travou": travou, "proximo": proximo}, "grupos": {}, "bons": bons,
            "plano_equipe": [{"titulo": g["titulo"], "texto": g["fazer"]} for g in da_equipe[:3]],
            "plano_lawchat": [{"titulo": g["titulo"], "texto": g["fazer"]} for g in da_ia[:3]]}


def texto_da_sintese(dados: dict[str, Any]) -> str:
    """O que a síntese recebe: números prontos e os casos de cada grupo. Sem nome de lead, que ela não precisa."""
    n, e = dados["numeros"], dados["numeros"]["equipe"]
    de, ate = date.fromisoformat(dados["de"]), date.fromisoformat(dados["ate"])
    linhas = [f"ESCRITÓRIO: {dados['conta']['nome']}", f"PERÍODO: {de:%d/%m} a {ate:%d/%m/%Y}"]
    if dados["festivas"]:
        linhas.append("DATAS FESTIVAS NO PERÍODO: " + ", ".join(f"{x['dia']} {x['nome']}" for x in dados["festivas"]))
    linhas += ["", "NÚMEROS", f"Leads que chegaram: {n['leads']}", f"Leads qualificados: {n['qualificados']} ({calculo.inteiro(n['qualificados_pct'])}% dos que chegaram)",
               f"Contratos assinados no período: {n['contratos']}", f"Leads que chegaram fora do horário comercial: {n['fora_do_horario']['leads']}",
               f"Contratos de quem chegou fora do horário comercial: {n['fora_do_horario']['contratos']}"]
    if n["antes"]:
        linhas.append(f"Período anterior: {n['antes']['leads']} leads e {n['antes']['assinados']} contratos")
    if n["lembretes"]["leads"]:
        linhas.append(f"Leads que tinham parado e receberam lembrete: {n['lembretes']['leads']}; voltaram a conversar: {n['lembretes']['voltaram']}")
    if n["horas_ate_assinar"] is not None:
        linhas.append(f"Metade dos contratos foi assinada em até {calculo.horas(n['horas_ate_assinar'])} depois da primeira mensagem")
    if e["esperas"]:
        linhas.append(f"Das mensagens do horário comercial que esperavam a equipe, {calculo.inteiro(e['ate_1h_pct'])}% tiveram resposta em até 1 hora")
    linhas += [f"Leads sem contato de uma pessoa da equipe: {sem_contato(dados)}",
               f"Leads para chamar agora: {sum(r['incluir'] for r in dados['retornos'])}, dos quais "
               f"{sum(r['incluir'] and r['prioridade'] == 'alta' for r in dados['retornos'])} com prioridade alta", "", "GRUPOS"]
    for lado, nome in LADOS.items():
        for g in grupos({**dados, "textos": None}, lado):
            linhas.append(f"[{g['tipo']}] {nome} > {g['titulo']} ({_s(g['leads'], 'lead', 'leads')})")
            linhas += [f"  - {p['o_que_houve']} {p.get('detalhe') or ''}".rstrip() for p in g["pontos"][:10]]
    if dados["motivos"]["lista"]:
        linhas += ["", f"POR QUE OS QUALIFICADOS AINDA NÃO FECHOU ({dados['motivos']['lidos']} conversas)"]
        linhas += [f"  - {m['nome']}: {m['n']}" for m in dados["motivos"]["lista"]]
    if dados["bons"]:
        linhas += ["", "BONS EXEMPLOS"] + [f"  - {b['o_que_houve']}" for b in dados["bons"][:20]]
    return "\n".join(linhas)


def aplicar_sintese(resposta: dict[str, Any], dados: dict[str, Any]) -> list[str]:
    """Troca os textos padrão pelos da síntese, um por um. Texto com número que não está nos dados fica de fora."""
    fonte, textos, recusas = texto_da_sintese(dados), dados["textos"], []

    def bom(texto: Any, maximo: int, onde: str) -> str:
        t = leitura._limpo(texto, maximo)
        if len(t) < 12:
            return ""
        if estranhos := leitura.numeros_estranhos(t, fonte):
            recusas.append(f"{onde}: número que não está nos dados: {', '.join(sorted(estranhos))}")
            return ""
        if re.search(r"(?i)\b(sdr|closer|follow-?up|handoff|prompt|motor)\b|\bs[oó] (?:da|pela) ia\b", t):
            recusas.append(f"{onde}: termo que o cliente não usa")
            return ""
        return t

    for k in ("funcionou", "travou", "proximo"):
        if t := bom((resposta.get("resumo") or {}).get(k), 210, f"resumo.{k}"):
            textos["resumo"][k] = t
    existem = {p["tipo"] for p in dados["pontos"]}
    for g in resposta.get("grupos") or []:
        if g.get("tipo") in existem:
            novo = {k: t for k, maximo in (("explica", 260), ("fazer", 200)) if (t := bom(g.get(k), maximo, f"{g['tipo']}.{k}"))}
            textos["grupos"][g["tipo"]] = novo
    for k, maximo in (("bons", 4), ("plano_equipe", 3), ("plano_lawchat", 3)):
        itens = [{"titulo": a, "texto": b} for x in (resposta.get(k) or [])[:maximo]
                 if (a := bom(x.get("titulo"), 80, k)) and (b := bom(x.get("texto"), 230, k))]
        if itens:
            textos[k] = itens
    return recusas


# ------------------------------------------------------------------ do começo ao fim
def preparar(d: DadosDaConta, base: dict[str, Any]) -> dict[str, Any]:
    """O que a leitura precisa: as conversas escolhidas, os fatos de cada uma e os lotes que faltam ler."""
    ini, fim = janela(date.fromisoformat(base["de"]), date.fromisoformat(base["ate"]))
    escolhidas = leitura.escolher(d, ini, fim, base["medidos"])
    fatos = leitura.fatos_por_lead(base["medidos"])
    faltam = [c for c in escolhidas if c.id not in base["leituras"]]
    base["leitura"]["escolhidas"] = len(escolhidas)
    return {"ini": ini, "fim": fim, "fatos": fatos, "por_id": {c.id: c for c in d.conversas}, "hoje": d.lido_em,
            "lotes": leitura.lotes(faltam, ini, fim, fatos, d.lido_em)}


async def ler_conversas(d: DadosDaConta, base: dict[str, Any], leitor: Any, avisar: Avisar = _calado,
                        guardar: Callable[[dict[str, Any]], Awaitable[None]] | None = None) -> None:
    """Leitura, conferência e síntese pela API. O que já foi lido fica guardado: se parar no meio, continua de onde estava."""
    plano = await asyncio.to_thread(preparar, d, base)
    marca, vez = base["leitura"], asyncio.Semaphore(EM_PARALELO)
    marca["situacao"], marca["modelo"], marca["motivo"] = "lendo", leitor.modelo, ""
    ini, fim, por_id = plano["ini"], plano["fim"], plano["por_id"]
    parou: list[Exception] = []
    try:
        teto = float(os.environ.get("AGENTESIA_RELATORIO_TETO_USD") or TETO_USD)
    except ValueError:
        teto = TETO_USD
    ja = dict(marca.get("custo") or {})                               # o que este relatório já gastou antes de parar

    def custo() -> dict[str, Any]:
        return {**leitor.custo, **{k: round((ja.get(k) or 0) + (leitor.custo.get(k) or 0), 4) for k in ("chamadas", "entrada", "saida", "cache", "usd")}}

    def passou() -> None:
        if (leitor.custo.get("usd") or 0) >= teto and not parou:      # cada rodada pedida por alguém tem o seu teto
            parou.append(leitura.ErroLeitura("teto_de_gasto", f"o relatório chegou ao teto de US$ {teto:.0f}", parar=True))

    async def tentar(lote: dict[str, Any], pedir: Callable[[str], Awaitable[dict[str, Any]]], usar: Callable[[dict[str, Any], dict[str, Any]], Awaitable[None]]) -> None:
        try:
            async with vez:
                if parou:
                    return
                try:
                    resposta = await pedir(lote["texto"])
                finally:
                    passou()                                          # chamada que deu errado também custa
            await usar(resposta, lote)
        except leitura.ErroLeitura as erro:
            if erro.parar:
                parou.append(erro)
            elif erro.dividir and (partes := leitura.dividir(lote)):
                for parte in partes:
                    await tentar(parte, pedir, usar)
            else:
                marca["recusados"].append(f"lote de {len(lote['ids'])}: {erro}")

    async def usar_leitura(resposta: dict[str, Any], lote: dict[str, Any]) -> None:
        lidas, recusas = await asyncio.to_thread(leitura.aplicar_leitura, resposta, lote, por_id, ini, fim, plano["fatos"])
        base["leituras"].update(lidas)
        marca["recusados"] += recusas

    async def usar_conferencia(resposta: dict[str, Any], lote: dict[str, Any]) -> None:
        do_lote = {lead: copy.deepcopy(base["leituras"][lead]) for lead, _i in lote["ids"].values()}
        recusas = await asyncio.to_thread(leitura.aplicar_conferencia, resposta, lote, do_lote, por_id, ini, fim)
        base["leituras"].update(do_lote)
        marca["recusados"] += recusas

    async def todos(lotes: list[dict[str, Any]], pedir: Any, usar: Any, etapa: str) -> None:
        feitos, tarefas = 0, [asyncio.create_task(tentar(x, pedir, usar)) for x in lotes]
        try:
            for tarefa in asyncio.as_completed(tarefas):
                await tarefa
                feitos += 1
                marca["lidas"], marca["custo"] = len(base["leituras"]), custo()
                await avisar(etapa, feitos, len(lotes))
                if guardar:
                    await guardar(base)
        finally:                                                      # cancelou no meio: nenhum lote continua gastando sozinho
            for tarefa in tarefas:
                tarefa.cancel()

    await avisar("Lendo as conversas", 0, len(plano["lotes"]))
    await todos(plano["lotes"], leitor.ler, usar_leitura, "Lendo as conversas")
    if not parou:
        conferir = await asyncio.to_thread(leitura.lotes_de_conferencia, base["leituras"], por_id, ini, fim, plano["hoje"])
        await avisar("Conferindo os pontos", 0, len(conferir))
        await todos(conferir, leitor.conferir, usar_conferencia, "Conferindo os pontos")
    if not parou and base["leituras"]:
        await avisar("Escrevendo o relatório", 0, 1)
        try:
            base["sintese"] = await leitor.escrever(texto_da_sintese(await asyncio.to_thread(fechar, base, d)))
        except leitura.ErroLeitura as erro:
            marca["recusados"].append(f"síntese: {erro}")
            parou += [erro] if erro.parar else []
    marca["lidas"], marca["custo"] = len(base["leituras"]), custo()
    marca["situacao"] = "lida" if len(base["leituras"]) >= marca["escolhidas"] and not parou else "parcial" if base["leituras"] else "sem_leitura"
    marca["motivo"] = str(parou[0].motivo) if parou else ""


async def montar(pool: Any, conta: str, de: date, ate: date, avisar: Avisar = _calado, anterior: dict[str, Any] | None = None,
                 guardar: Callable[[dict[str, Any]], Awaitable[None]] | None = None, leitor: Any = None, com_leitura: bool = True) -> dict[str, Any]:
    ini, fim = janela(de, ate)
    await avisar("Buscando os dados da conta", 0, 1)
    d = await atendimento_dados.ler(pool, conta, ini, fim, lambda feito, total: avisar("Buscando os dados da conta", feito, total))
    base = await asyncio.to_thread(basico, d, de, ate, d.lido_em)
    if anterior and anterior.get("versao") == VERSAO:
        validos = {c.id for c in d.conversas}
        base["leituras"] = {k: v for k, v in (anterior.get("leituras") or {}).items() if k in validos}
        base["sintese"] = anterior.get("sintese") if base["leituras"] else None
        if base["leituras"]:                                          # leitura já feita (pela API ou pelo Claude Code) continua valendo
            base["leitura"] |= {k: v for k, v in (anterior.get("leitura") or {}).items() if k != "motivo"} | {"lidas": len(base["leituras"])}
    leitor = leitor or leitura.leitor_do_servidor()
    if leitor is not None and com_leitura and d.conversas:
        await ler_conversas(d, base, leitor, avisar, guardar)
    if base["leitura"]["situacao"] == "lendo":                        # parou no meio e ninguém vai continuar agora
        base["leitura"]["situacao"] = "parcial" if base["leituras"] else "sem_leitura"
    return await asyncio.to_thread(fechar, base, d)
