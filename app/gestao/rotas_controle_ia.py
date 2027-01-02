"""Controle da IA na Central de Atendimento (bolinha flutuante e app "Controle da IA" da plataforma de atendimento).

  GET  /api/controle-ia/lead?sessao=&contato=&telefone=   acha o lead do escritório: pelo atendimento (sessão), pelo
                                                          contato ou pelo telefone (DDD + 8 últimos dígitos, como o
                                                          fluxo antigo); devolve o status da IA e "por" (como achou)
  POST /api/controle-ia/desativar {id_lead, minutos?}     0 = até religar; 30, 120 ou 1440 = volta sozinha depois
  POST /api/controle-ia/reativar  {id_lead}
  GET  /api/controle-ia/atalhos?id_lead=                  rodinha do celular: os apps da conversa que a conta tem, com o link
  GET  /api/controle-ia/buscar?q=                         plano B: até 10 leads do escritório por nome ou telefone
  GET  /api/controle-ia/recentes                          rodinha do celular: as últimas conversas, para tocar no nome

Link da conversa (link FIXO cadastrado na plataforma de atendimento, aberto como popup na conversa, SEM login):
  GET  /api/controle-ia/publico/lead?id_da_conta=&segredo=&id_do_atendimento=&id_do_contato=&telefone_do_contato=
  POST /api/controle-ia/publico/desativar|reativar {id_da_conta, segredo, id_do_atendimento, id_do_contato,
                                                    telefone_do_contato, id_do_usuario?, minutos?}
O escritório é achado pela conta da plataforma (id_da_conta = agentesia_escritorios.id_conta_helena) e o link só vale
com o segredo DO escritório (canal.webhook.segredo_do_escritorio(id, "controle"), conferido com hmac.compare_digest):
saber o id da conta não basta. O segredo vai no link mostrado em Integrações (GET /api/integracoes). A ação vale só
no lead achado pelos dados da conversa dentro desse escritório (sessão → contato → telefone), nunca por um id de lead
vindo do navegador. Nota e histórico dizem "pelo link da conversa" (+ o nome do atendente, se o id_do_usuario da
plataforma for de um usuário do painel; o id vai no histórico). Limite em memória: 30 pedidos/min por conta e 60 por IP.

Desativar e reativar passam pelo MESMO serviço da tela Conversas (app/ia_controle.mudar_ia, origem 'painel'): estado
e prazo, follow-ups cancelados e histórico. Dono, 18/12: esta tela é a ÚNICA forma de ligar/desligar a IA; sem etiqueta
e sem nota no atendimento.
Clique repetido não duplica nota: o mudar_ia, numa conversa que já está no estado pedido, deixaria uma nota
"IA já estava ...". Aqui isso é conferido antes (e o mesmo prazo pedido de novo em segundos vale como repetição).
Telefone sempre mascarado na resposta.
"""

from __future__ import annotations

import hmac
import os
import re
import time
from collections import deque
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app import cobranca
from app.analista import assinatura
from app.canal.helena import normalizar_telefone, so_digitos
from app.canal.webhook import segredo_do_escritorio
from app.gestao.rotas import NOMES_ETAPAS, TODOS, Contexto, _repo
from app.gestao.rotas_execucoes import mascarar_telefone
from app.gestao.supervisao import sem_acento

api = APIRouter(prefix="/api/controle-ia")

UUID = re.compile(r"[0-9a-fA-F-]{36}")
ID_EXTERNO = re.compile(r"[0-9A-Za-z_.:-]{1,80}")
REPETICAO_S = 15            # o mesmo prazo pedido de novo dentro disto é clique repetido (não mexe nem deixa nota)
MOTIVOS = {
    "desativada_pela_equipe": "Desativada pela equipe",
    "humano_assumiu": "Um atendente assumiu a conversa",
    "lead_suspeito": "Desligada sozinha: comportamento suspeito (robô, repetição ou só figurinhas)",
    "pediu_humano": "O lead pediu um atendente",
    "pediu_parar": "O lead pediu para parar",
    "desqualificado": "Lead desqualificado",
    "encerrado_pela_equipe": "Encerrada pela equipe",
    "produto_trocado": "Arquivado: outro produto assumiu o número (a IA não responde mais este contato)",
}

_SELECAO = """
    select l.id, l.estado, l.motivo_estado, l.pausado_ate, l.id_sessao_helena, c.nome, c.telefone_normalizado,
           e.codigo as etapa, a.nome as agente,
           (es.ia_desligada or es.situacao <> 'ativo') as ia_desligada_escritorio
    from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
    join agentesia_escritorios es on es.id = l.id_escritorio
    left join agentesia_agente_etapas e on e.id = l.id_etapa
    left join agentesia_agentes a on a.id = l.id_agente
    where l.id_escritorio = $1::uuid"""
# Mais de um lead (o mesmo contato em dois números do escritório): o que não está encerrado e falou por último.
_ORDEM = " order by (l.estado = 'encerrado'), l.ultima_mensagem_lead_em desc nulls last, l.criado_em desc limit 1"


def _iso(momento: datetime | None) -> str | None:
    return momento.isoformat() if momento else None


async def _escritorio(pool: Any, ctx: Contexto, conta: str | None) -> str:
    """Escritório do pedido. A equipe LawChat pode vir pela ponte aberta fora do painel (sem o escritório escolhido no
    navegador): ali vale a conta da plataforma que veio na URL (id_da_conta). Gestor e atendente: sempre o deles."""
    conta = (conta or "").strip()
    if ctx.lawchat and conta and UUID.fullmatch(conta):
        achado = await pool.fetchval("select id from agentesia_escritorios where id_conta_helena = $1 limit 1", conta)
        if achado:
            return str(achado)
    return ctx.escritorio()


def _resumo(linha: Any, por: str | None = None) -> dict[str, Any]:
    estado = linha["estado"]
    etapa = linha["etapa"]
    return {
        "id_lead": str(linha["id"]), "nome": linha["nome"] or "Sem nome",
        "telefone": mascarar_telefone(linha["telefone_normalizado"]),
        "agente": linha["agente"], "etapa": etapa, "etapa_nome": NOMES_ETAPAS.get(etapa or "", etapa),
        "estado": estado, "ia_ligada": estado == "ativo", "encerrado": estado == "encerrado",
        "motivo": MOTIVOS.get(linha["motivo_estado"] or "", linha["motivo_estado"]),
        "pausado_ate": _iso(linha["pausado_ate"]), "tem_atendimento": bool(linha["id_sessao_helena"]),
        "ia_desligada_escritorio": bool(linha["ia_desligada_escritorio"]), **({"por": por} if por else {}),
    }


def _partes_do_telefone(bruto: str) -> tuple[str | None, str | None, str]:
    """(normalizado, DDD, 8 últimos dígitos). Sem DDD (8 ou 9 dígitos soltos), só os 8 últimos."""
    digitos = so_digitos(bruto).lstrip("0")
    if len(digitos) < 8:
        raise HTTPException(400, "Telefone curto demais: mande pelo menos os 8 últimos dígitos.")
    normalizado = normalizar_telefone(digitos) if len(digitos) >= 10 else None
    ddd = normalizado[2:4] if normalizado and normalizado.startswith("55") and len(normalizado) in (12, 13) else None
    return normalizado, ddd, digitos[-8:]


async def _por_telefone(pool: Any, id_escritorio: str, bruto: str) -> Any:
    normalizado, ddd, oito = _partes_do_telefone(bruto)
    if normalizado:
        exato = await pool.fetchrow(_SELECAO + " and c.telefone_normalizado = $2" + _ORDEM, id_escritorio, normalizado)
        if exato:
            return exato
    # Como o fluxo antigo: DDD + 8 últimos dígitos (a plataforma às vezes manda sem o nono dígito, ou com outro formato).
    contatos = await pool.fetch(
        """select id from agentesia_contatos
           where id_escritorio = $1::uuid and right(telefone_normalizado, 8) = $2
             and ($3::text is null or (telefone_normalizado like '55%' and substr(telefone_normalizado, 3, 2) = $3))
           limit 2""", id_escritorio, oito, ddd)
    if len(contatos) > 1:
        raise HTTPException(409, "Mais de um contato com esse final de telefone. Busque o lead pelo nome.")
    if not contatos:
        return None
    return await pool.fetchrow(_SELECAO + " and l.id_contato = $2" + _ORDEM, id_escritorio, contatos[0]["id"])


async def _achar(pool: Any, id_escritorio: str, sessao: str, contato: str, telefone: str) -> tuple[Any, str] | None:
    """Lead da conversa: pela sessão (atendimento), pelo contato e, por último, pelo telefone."""
    if sessao and ID_EXTERNO.fullmatch(sessao):
        linha = await pool.fetchrow(_SELECAO + " and l.id_sessao_helena = $2" + _ORDEM, id_escritorio, sessao)
        if linha:
            return linha, "sessao"
    if contato and ID_EXTERNO.fullmatch(contato):
        linha = await pool.fetchrow(_SELECAO + " and c.id_contato_helena = $2" + _ORDEM, id_escritorio, contato)
        if linha:
            return linha, "contato"
    if telefone:
        linha = await _por_telefone(pool, id_escritorio, telefone)
        if linha:
            return linha, "telefone"
    return None


NAO_ACHOU = "Esta conversa não tem lead da IA neste escritório (a IA ainda não atendeu este contato)."


@api.get("/lead")
async def lead_da_conversa(pedido: Request, sessao: str = "", contato: str = "", telefone: str = "", conta: str = "",
                           id_lead: str = "", ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Lead da conversa aberta na Central: pela sessão (atendimento), pelo contato e, por último, pelo telefone.
    A rodinha do celular já sabe qual é o lead (id_lead): vale ele, mesmo sem atendimento vinculado."""
    if id_lead.strip():
        if not UUID.fullmatch(id_lead.strip()):
            raise HTTPException(400, "Lead inválido.")
        pool = _repo(pedido).pool
        linha = await pool.fetchrow(_SELECAO + " and l.id = $2::uuid", await _escritorio(pool, ctx, conta), id_lead.strip())
        if not linha:
            raise HTTPException(404, NAO_ACHOU)
        return _resumo(linha)
    sessao, contato, telefone = sessao.strip(), contato.strip(), telefone.strip()
    if not (sessao or contato or telefone):
        raise HTTPException(400, "Informe o atendimento, o contato ou o telefone da conversa.")
    pool = _repo(pedido).pool
    id_escritorio = await _escritorio(pool, ctx, conta)
    achado = await _achar(pool, id_escritorio, sessao, contato, telefone)
    if not achado:
        if await _pode_guardar(pool, id_escritorio, telefone):
            return _resumo_sem_cadastro(telefone)        # ainda sem lead: Desativar grava o contato já desativado
        raise HTTPException(404, NAO_ACHOU)
    return _resumo(*achado)


# Rodinha do celular (dono, 29/12): no celular a plataforma não mostra os botões da conversa. Os apps são os mesmos dos
# botões do computador; cada um confere conta, plano e atendimento por conta própria. (código, variável, endereço, régua)
_APPS = (
    ("resumo", "AGENTESIA_RESUMO_URL_PUBLICA", "https://resumo.lawchat.com.br", "ouro"),
    ("agendar", "AGENTESIA_AGENDADOR_URL_PUBLICA", "https://agendador.lawchat.com.br", "todos"),
    ("analista", "AGENTESIA_ANALISTA_URL_PUBLICA", "https://analista.lawchat.com.br", "ouro"),
    ("exportar", "AGENTESIA_EXPORTAR_URL_PUBLICA", "https://conversaempdf.lawchat.com.br", "ouro"),
    ("comandos", "AGENTESIA_COMANDOS_URL_PUBLICA", "https://comandos.lawchat.com.br", "lawchat"),
)


@api.get("/atalhos")
async def atalhos(pedido: Request, id_lead: str = "", ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    """Os apps que abrem sobre a conversa deste lead, já com o link. Só lê; lead de outro escritório não existe aqui."""
    if not UUID.fullmatch(id_lead.strip()):
        raise HTTPException(400, "Lead inválido.")
    pool, id_escritorio = _repo(pedido).pool, ctx.escritorio()
    linha = await pool.fetchrow(
        """select c.nome, l.id_sessao_helena as sessao, c.id_contato_helena as contato, es.id_conta_helena::text as conta
           from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
           join agentesia_escritorios es on es.id = l.id_escritorio
           where l.id_escritorio = $1::uuid and l.id = $2::uuid""", id_escritorio, id_lead.strip())
    if not linha:
        raise HTTPException(404, "Lead não encontrado neste escritório.")
    apps: list[dict[str, str]] = []
    if linha["conta"] and linha["sessao"]:
        libera = {"todos": True, "lawchat": bool(ctx.lawchat),
                  "ouro": await cobranca.libera_no_plano(pool, id_escritorio, cobranca.PLANO_OURO)}
        ids = {"id_da_conta": linha["conta"], "id_do_atendimento": linha["sessao"], "id_do_contato": linha["contato"],
               "id_do_usuario": ctx.usuario.get("id_usuario_helena"), "nome_usuario": ctx.usuario.get("nome")}
        for codigo, variavel, endereco, regua in _APPS:
            if not libera[regua]:
                continue
            campos = {k: str(v) for k, v in ids.items() if v}
            if codigo == "analista" and assinatura.segredo():
                campos["assinatura"] = assinatura.assinar(linha["conta"])
            base = (os.environ.get(variavel, "").strip() or endereco).rstrip("/")
            apps.append({"codigo": codigo, "url": f"{base}/?{urlencode(campos)}"})
    return {"id_lead": id_lead.strip(), "nome": linha["nome"] or "Sem nome", "sessao": linha["sessao"], "contato": linha["contato"], "apps": apps}


RECENTES = 40
_FALOU_EM = "greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em)"
_NOME_SEM_ACENTO = "translate(lower(coalesce(c.nome, '')), 'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn')"


@api.get("/recentes")
async def recentes(pedido: Request, ctx: Contexto = Depends(TODOS)) -> list[dict[str, Any]]:
    """Rodinha do celular (dono, 29/12): as conversas que falaram por último, para a pessoa só tocar no nome."""
    linhas = await _repo(pedido).pool.fetch(
        _SELECAO.replace("select l.id,", f"select {_FALOU_EM} as falou_em, l.id,", 1)
        + f""" and coalesce(l.motivo_estado, '') <> 'produto_trocado'
               order by {_FALOU_EM} desc nulls last limit {RECENTES}""", ctx.escritorio())
    return [{**_resumo(linha), "falou_em": _iso(linha["falou_em"])} for linha in linhas]


@api.get("/buscar")
async def buscar(pedido: Request, q: str = "", conta: str = "", ctx: Contexto = Depends(TODOS)) -> list[dict[str, Any]]:
    """Plano B (a conversa aberta não foi identificada): até 10 leads por nome (com ou sem acento) ou telefone. Telefone
    inteiro vale pelos 8 últimos dígitos: com ou sem 55, DDD e o 9 a mais."""
    termo = sem_acento(re.sub(r"[%_\\]", "", q.strip())[:60]).strip()
    digitos = so_digitos(termo)
    if len(termo) < 2:
        return []
    pool = _repo(pedido).pool
    linhas = await pool.fetch(
        _SELECAO + f""" and ({_NOME_SEM_ACENTO} like '%' || $2 || '%' or ($3::text <> '' and c.telefone_normalizado like '%' || $3 || '%'))
        order by (l.estado = 'encerrado'), {_FALOU_EM} desc nulls last, l.criado_em desc limit 10""",
        await _escritorio(pool, ctx, conta), termo, digitos[-8:] if len(digitos) >= 4 else "")
    return [_resumo(linha) for linha in linhas]


class Desativar(BaseModel):
    id_lead: str = ""                # vazio = contato sem lead: vale a conversa (sessao/contato/telefone)
    conta: str | None = None
    minutos: Literal[0, 30, 120, 1440] = 0
    sessao: str | None = None
    contato: str | None = None
    telefone: str | None = None


class Reativar(BaseModel):
    id_lead: str
    conta: str | None = None


async def _lead(pool: Any, id_escritorio: str, id_lead: str) -> Any:
    if not UUID.fullmatch(id_lead or ""):
        raise HTTPException(404, "Conversa não encontrada.")
    linha = await pool.fetchrow(_SELECAO + " and l.id = $2::uuid", id_escritorio, id_lead)
    if not linha:
        raise HTTPException(404, "Conversa não encontrada.")
    if linha["estado"] == "encerrado":
        raise HTTPException(409, "Esta conversa está encerrada: a IA não atende mais. Para voltar, use a tela Conversas.")
    return linha


def _prazo(minutos: int) -> str:
    return {30: "30 minutos", 120: "2 horas", 1440: "24 horas"}.get(minutos, f"{minutos} min")


async def _mudar(pedido: Request, ctx: Contexto, id_lead: str, ligar: bool, minutos: int,
                 conta: str | None) -> dict[str, Any]:
    pool = _repo(pedido).pool
    id_escritorio = await _escritorio(pool, ctx, conta)
    antes = await _lead(pool, id_escritorio, id_lead)
    return await _aplicar(pool, id_escritorio, antes, ligar, minutos, origem="painel", id_usuario=ctx.id_usuario)


async def _aplicar(pool: Any, id_escritorio: str, antes: Any, ligar: bool, minutos: int, *, origem: str,
                   id_usuario: str | None, de_quem: str | None = None,
                   extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Desativa ou religa a IA do lead `antes` (já conferido: do escritório e não encerrado) pelo ia_controle.mudar_ia,
    sem nota repetida no clique repetido."""
    from app import ia_controle

    id_lead = str(antes["id"])
    desligada_pela_equipe = antes["estado"] == "pausado" and antes["motivo_estado"] == ia_controle.MOTIVO
    repetido = False
    if ligar:
        repetido = antes["estado"] == "ativo"
    elif desligada_pela_equipe and not minutos and antes["pausado_ate"] is None:
        repetido = True
    elif desligada_pela_equipe and minutos:
        repetido = bool(await pool.fetchval(
            """select true from agentesia_alteracoes
               where id_escritorio = $1::uuid and tabela = 'agentesia_leads' and id_registro = $2::uuid
                 and acao = 'desligou_ia' and (depois->>'minutos')::int = $3
                 and criado_em > now() - make_interval(secs => $4) limit 1""",
            id_escritorio, id_lead, minutos, REPETICAO_S))
    if repetido:
        return {"ok": True, "mudou": False, "lead": _resumo(antes),
                "mensagem": "A IA já estava ligada nesta conversa." if ligar else
                ("A IA já estava desativada nesta conversa." if not minutos else
                 f"A IA já foi desativada por {_prazo(minutos)} agora há pouco.")}
    r = await ia_controle.mudar_ia(pool, id_escritorio, ligar=ligar, origem=origem, id_lead=id_lead,
                                   minutos=minutos, id_usuario=id_usuario, de_quem=de_quem, extra=extra)
    depois = await pool.fetchrow(_SELECAO + " and l.id = $2::uuid", id_escritorio, id_lead)
    if not r.get("alterados"):
        raise HTTPException(409, f"Não deu para {'religar' if ligar else 'desativar'} a IA agora. Atualize e tente de novo.")
    if ligar:
        mensagem = "IA religada. Ela volta a responder na próxima mensagem do lead."
    elif minutos:
        mensagem = (f"IA desativada por {_prazo(minutos)} (volta sozinha em {ia_controle._quando(depois['pausado_ate'])}). "
                    "Ficou uma nota no atendimento.")
    else:
        mensagem = "IA desativada até alguém religar. Ficou uma nota no atendimento."
    return {"ok": True, "mudou": True, "codigo": r.get("codigo"), "mensagem": mensagem, "lead": _resumo(depois)}


@api.post("/desativar")
async def desativar(dados: Desativar, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    if not dados.id_lead:
        pool = _repo(pedido).pool
        id_escritorio = await _escritorio(pool, ctx, dados.conta)
        sessao, contato, telefone = _limpo(dados.sessao), _limpo(dados.contato), _limpo(dados.telefone, 30)
        if not (sessao or contato or telefone):
            raise HTTPException(400, "Informe o atendimento, o contato ou o telefone da conversa.")
        achado = await _achar(pool, id_escritorio, sessao, contato, telefone)
        if achado:                   # o lead apareceu nesse meio tempo (a pessoa escreveu): desativa ele
            return await _mudar(pedido, ctx, str(achado[0]["id"]), ligar=False, minutos=dados.minutos, conta=dados.conta)
        r, depois = await _desativar_novo(pool, id_escritorio, sessao, contato, telefone, dados.minutos, origem="painel",
                                          id_usuario=ctx.id_usuario)
        return {**r, "lead": _resumo(depois, "novo")}
    return await _mudar(pedido, ctx, dados.id_lead, ligar=False, minutos=dados.minutos, conta=dados.conta)


@api.post("/reativar")
async def reativar(dados: Reativar, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    return await _mudar(pedido, ctx, dados.id_lead, ligar=True, minutos=0, conta=dados.conta)


# ============================================================================ link da conversa (sem login)
LIMITE_POR_CONTA = 30            # pedidos por minuto com a mesma conta da plataforma
LIMITE_POR_IP = 60               # pedidos por minuto do mesmo IP (contas erradas incluídas)
JANELA_S = 60.0
_pedidos: dict[str, deque[float]] = {}
SEM_CONTA = ("O link veio sem a conta da plataforma (id_da_conta). Cadastre o link exatamente como mostrado no painel "
             "(Integrações › Link do Controle da IA).")
SEGREDO_ERRADO = ("Este link do Controle da IA está sem o segredo do escritório ou com um segredo errado. Copie o link de "
                  "novo no painel (Integrações › Link do Controle da IA) e cadastre outra vez na plataforma.")
CONTA_DESCONHECIDA = ("Esta conta da plataforma não está ligada a nenhum escritório da IA. Peça à equipe LawChat para "
                      "conferir a conta cadastrada no escritório.")


def _dentro_do_limite(nome: str, limite: int) -> bool:
    """Janela deslizante de 1 minuto, em memória (vale por processo: simples e suficiente contra abuso do link)."""
    agora = time.monotonic()
    fila = _pedidos.setdefault(nome, deque())
    while fila and agora - fila[0] > JANELA_S:
        fila.popleft()
    if len(fila) >= limite:
        return False
    fila.append(agora)
    if len(_pedidos) > 5000:                 # não cresce sem fim: tira as filas paradas
        for k in [k for k, f in _pedidos.items() if not f or agora - f[-1] > JANELA_S]:
            _pedidos.pop(k, None)
    return True


def _limpo(valor: str | None, tamanho: int = 80) -> str:
    """Variável da plataforma: vazia quando não foi preenchida (vem em branco ou como '{{id_do_card}}')."""
    valor = (valor or "").strip()
    return "" if not valor or "{{" in valor or "}}" in valor else valor[:tamanho]


def segredo_do_link(id_escritorio: str) -> str | None:
    """Segredo do link do Controle da IA do escritório (derivado do segredo geral do servidor, como o do webhook)."""
    return segredo_do_escritorio(id_escritorio, "controle")


async def _escritorio_da_conta(pedido: Request, conta: str, segredo: str = "", sessao: str = "",
                               contato: str = "") -> str:
    """Escritório pela conta da plataforma (id_da_conta = agentesia_escritorios.id_conta_helena), com limite de taxa.
    Com segredo no link: vale só o segredo daquele escritório. Sem segredo (link único cadastrado na plataforma para
    todas as contas, 07/12): o atendimento precisa existir na plataforma, conferido com o token do escritório."""
    ip = pedido.client.host if pedido.client else "?"
    if not _dentro_do_limite(f"ip:{ip}", LIMITE_POR_IP):
        raise HTTPException(429, "Muitos pedidos seguidos. Espere um minuto e tente de novo.")
    conta = _limpo(conta)
    if not conta:
        raise HTTPException(400, SEM_CONTA)
    if not UUID.fullmatch(conta):
        raise HTTPException(404, CONTA_DESCONHECIDA)
    conta = conta.lower()
    if not _dentro_do_limite(f"conta:{conta}", LIMITE_POR_CONTA):
        raise HTTPException(429, "Muitos pedidos seguidos desta conta. Espere um minuto e tente de novo.")
    achado = await _repo(pedido).pool.fetchval(
        "select id from agentesia_escritorios where id_conta_helena = $1::uuid order by criado_em limit 1", conta)
    if not achado:
        raise HTTPException(404, CONTA_DESCONHECIDA)
    recebido = _limpo(segredo, 100)
    if not recebido:
        await _conferir_na_plataforma(pedido, str(achado), _limpo(sessao), _limpo(contato))
        return str(achado)
    esperado = segredo_do_link(str(achado)) or ""
    if not esperado or not hmac.compare_digest(esperado.encode(), recebido.encode()):
        raise HTTPException(401, SEGREDO_ERRADO)
    return str(achado)


SEM_ATENDIMENTO = "Abra o Controle da IA pelo botão de dentro de uma conversa (o link veio sem o atendimento)."
NAO_CONFIRMOU = ("Não conseguimos confirmar esta conversa na plataforma de atendimento desta conta. Feche e abra o "
                 "Controle da IA de novo pelo botão da conversa.")
SEM_TOKEN = "O escritório está sem o token da plataforma cadastrado (Integrações): não dá para confirmar a conversa."
CONFERIDO_S = 600                 # atendimento já conferido na plataforma vale por 10 min (o popup atualiza a cada 30 s)
_conferidos: dict[tuple[str, str], tuple[float, str | None]] = {}


async def _conferir_na_plataforma(pedido: Request, id_escritorio: str, sessao: str, contato: str) -> None:
    """Link sem segredo: o atendimento tem de existir na plataforma com o token DO escritório (outra conta não acha)
    e, se o link trouxe o contato, ser desse contato. Sem isso, saber o id da conta não basta para mexer na IA."""
    from app.banco.postgres import token_helena
    from app.canal.helena_conta import ErroHelenaApi, HelenaConta

    if not sessao or not ID_EXTERNO.fullmatch(sessao):
        raise HTTPException(401, SEM_ATENDIMENTO)
    agora = time.monotonic()
    guardado = _conferidos.get((id_escritorio, sessao))
    if guardado and agora - guardado[0] < CONFERIDO_S:
        id_contato = guardado[1]
    else:
        token = await token_helena(_repo(pedido).pool, id_escritorio)
        if not token:
            raise HTTPException(401, SEM_TOKEN)
        try:
            async with httpx.AsyncClient(timeout=10) as http:
                id_contato = await HelenaConta(token, pedido.app.state.cfg.helena_url, http=http).contato_da_sessao(sessao)
        except ErroHelenaApi as erro:
            if erro.motivo in ("nao_encontrado", "token_recusado"):
                raise HTTPException(401, NAO_CONFIRMOU) from erro
            raise HTTPException(503, "A plataforma de atendimento não respondeu agora. Tente de novo em instantes.") from erro
        if len(_conferidos) > 5000:
            for k in [k for k, v in _conferidos.items() if agora - v[0] >= CONFERIDO_S]:
                _conferidos.pop(k, None)
        _conferidos[(id_escritorio, sessao)] = (agora, str(id_contato) if id_contato else None)
    if contato and id_contato and contato != id_contato:
        raise HTTPException(401, NAO_CONFIRMOU)


class NaoAchou(HTTPException):
    """Conversa sem lead no escritório (leva o escritório e os dados já limpos para gravar o contato novo)."""
    def __init__(self, id_escritorio: str, sessao: str, contato: str, telefone: str) -> None:
        super().__init__(404, NAO_ACHOU)
        self.id_escritorio, self.sessao, self.contato, self.telefone = id_escritorio, sessao, contato, telefone


async def _lead_do_link(pedido: Request, conta: str, segredo: str, sessao: str, contato: str,
                        telefone: str) -> tuple[str, Any, str]:
    id_escritorio = await _escritorio_da_conta(pedido, conta, segredo, sessao, contato)
    sessao, contato, telefone = _limpo(sessao), _limpo(contato), _limpo(telefone, 30)
    if not (sessao or contato or telefone):
        raise HTTPException(400, "O link veio sem os dados da conversa. Abra pelo botão dentro de uma conversa.")
    achado = await _achar(_repo(pedido).pool, id_escritorio, sessao, contato, telefone)
    if not achado:
        raise NaoAchou(id_escritorio, sessao, contato, telefone)
    return id_escritorio, achado[0], achado[1]


def _publico(resumo: dict[str, Any]) -> dict[str, Any]:
    """Resumo sem o id do lead: o navegador do link não precisa dele (e as ações não aceitam id vindo de lá)."""
    return {k: v for k, v in resumo.items() if k != "id_lead"}


class AcaoPublica(BaseModel):
    id_da_conta: str | None = None
    segredo: str | None = None
    id_do_atendimento: str | None = None
    id_do_contato: str | None = None
    telefone_do_contato: str | None = None
    id_do_usuario: str | None = None
    minutos: Literal[0, 30, 120, 1440] = 0


@api.get("/publico/lead")
async def lead_pelo_link(pedido: Request, id_da_conta: str = "", segredo: str = "", id_do_atendimento: str = "",
                         id_do_contato: str = "", telefone_do_contato: str = "") -> dict[str, Any]:
    """Popup do link da conversa: status da IA do lead (sem login; a conta da plataforma acha o escritório e o
    segredo do link prova que o link é daquele escritório)."""
    try:
        _id, linha, por = await _lead_do_link(pedido, id_da_conta, segredo, id_do_atendimento, id_do_contato,
                                              telefone_do_contato)
    except NaoAchou as falta:
        if await _pode_guardar(_repo(pedido).pool, falta.id_escritorio, falta.telefone):
            return _publico(_resumo_sem_cadastro(falta.telefone))   # Desativar grava o contato já desativado
        raise
    return _publico(_resumo(linha, por))


async def _mudar_pelo_link(pedido: Request, dados: AcaoPublica, ligar: bool) -> dict[str, Any]:
    try:
        id_escritorio, linha, por = await _lead_do_link(pedido, dados.id_da_conta or "", dados.segredo or "",
                                                        dados.id_do_atendimento or "",
                                                        dados.id_do_contato or "", dados.telefone_do_contato or "")
    except NaoAchou as falta:
        if ligar:
            raise
        return await _desativar_novo_pelo_link(pedido, falta, dados)
    if linha["estado"] == "encerrado":
        raise HTTPException(409, "Esta conversa está encerrada: a IA não atende mais. Para voltar, use a tela Conversas.")
    pool = _repo(pedido).pool
    usuario_plataforma = _limpo(dados.id_do_usuario)
    usuario = None
    if usuario_plataforma:           # o atendente que clicou, se ele tem usuário no painel (entrou pela plataforma)
        usuario = await pool.fetchrow(
            "select id, nome from agentesia_usuarios where id_escritorio = $1::uuid and id_usuario_helena = $2 limit 1",
            id_escritorio, usuario_plataforma)
    de_quem = "pelo link da conversa" + (f" ({usuario['nome']})" if usuario and usuario["nome"] else "")
    r = await _aplicar(pool, id_escritorio, linha, ligar, 0 if ligar else dados.minutos, origem="link",
                       id_usuario=str(usuario["id"]) if usuario else None, de_quem=de_quem,
                       extra={"id_usuario_plataforma": usuario_plataforma or None})
    return {**r, "lead": _publico({**r["lead"], "por": por})}


@api.post("/publico/desativar")
async def desativar_pelo_link(dados: AcaoPublica, pedido: Request) -> dict[str, Any]:
    return await _mudar_pelo_link(pedido, dados, ligar=False)


@api.post("/publico/reativar")
async def reativar_pelo_link(dados: AcaoPublica, pedido: Request) -> dict[str, Any]:
    return await _mudar_pelo_link(pedido, dados, ligar=True)


# ============================================================================ contato que a IA ainda não atendeu
# Decisão do dono (07/12): a equipe desativa a IA de um contato que ainda não tem lead (a IA nunca respondeu, ou o
# número chegou por outro caminho). O sistema grava o contato e um lead por número do escritório JÁ com a IA
# desativada; quando a pessoa escrever, o motor acha esse lead pausado e fica quieto (achar_ou_criar_lead não mexe no
# estado de um lead que já existe). origem.criado_por = 'controle_ia' marca esses leads.
SEM_TELEFONE = ("Não achamos este contato na IA e o link veio sem o telefone da conversa, então não dá para guardar "
                "o contato desativado. Confira se o link tem telefone_do_contato.")
SEM_NUMERO = "O escritório ainda não tem nenhum número ligado à IA: não há onde desativar."


def _resumo_sem_cadastro(telefone: str, nome: str | None = None) -> dict[str, Any]:
    """Resumo de um contato sem lead: a tela mostra 'IA ligada' e o botão Desativar (que grava o contato)."""
    return {
        "id_lead": "", "nome": nome or "Contato novo", "telefone": mascarar_telefone(normalizar_telefone(telefone)),
        "agente": None, "etapa": None, "etapa_nome": "ainda não atendido pela IA", "estado": "ativo",
        "ia_ligada": True, "encerrado": False, "motivo": None, "pausado_ate": None, "tem_atendimento": False,
        "ia_desligada_escritorio": False, "sem_cadastro": True, "por": "novo",
    }


def _telefone_valido(telefone: str) -> str | None:
    normalizado = normalizar_telefone(telefone) if telefone else None
    return normalizado if normalizado and normalizado.startswith("55") and len(normalizado) in (12, 13) else None


async def _pode_guardar(pool: Any, id_escritorio: str, telefone: str) -> bool:
    """Dá para guardar este contato desativado? (telefone de verdade e ao menos um número do escritório com agente)"""
    if not _telefone_valido(telefone):
        return False
    return bool(await pool.fetchval(
        """select 1 from agentesia_canais c join agentesia_v_agente_canais v on v.id_canal = c.id
           join agentesia_agentes a on a.id = v.id_agente
           where c.id_escritorio = $1::uuid and c.ativo and a.situacao <> 'arquivado' limit 1""", id_escritorio))


async def _guardar_contato(pool: Any, id_escritorio: str, sessao: str, contato: str, telefone: str) -> list[str]:
    """Grava o contato (ou reaproveita o que já existe) e um lead por número ativo do escritório, para a IA desativar.
    Devolve os ids dos leads (o primeiro é o desta conversa). Sem telefone válido ou sem número: HTTP 400/409."""
    normalizado = _telefone_valido(telefone)
    if not normalizado:
        raise HTTPException(400, SEM_TELEFONE)
    contato_ext = contato if contato and ID_EXTERNO.fullmatch(contato) else None
    sessao_ext = sessao if sessao and ID_EXTERNO.fullmatch(sessao) else None
    async with pool.acquire() as conexao, conexao.transaction():
        canais = await conexao.fetch(
            """select distinct on (c.id) c.id as id_canal, a.id as id_agente,
                      (select e.id from agentesia_agente_etapas e where e.id_agente = a.id and e.principal limit 1) as id_etapa
               from agentesia_canais c join agentesia_v_agente_canais v on v.id_canal = c.id
               join agentesia_agentes a on a.id = v.id_agente
               where c.id_escritorio = $1::uuid and c.ativo and a.situacao <> 'arquivado'
               order by c.id, (a.situacao = 'ativo') desc, a.criado_em desc""", id_escritorio)
        if not canais:
            raise HTTPException(409, SEM_NUMERO)
        _normal, _ddd, oito = _partes_do_telefone(normalizado)
        id_contato = await conexao.fetchval(
            """select id from agentesia_contatos where id_escritorio = $1::uuid
                 and (telefone_normalizado = $2 or ($3::text is not null and id_contato_helena = $3))
               order by (telefone_normalizado = $2) desc limit 1""", id_escritorio, normalizado, contato_ext)
        if id_contato is None:
            # Mesmo número gravado sem o nono dígito (DDD + 8 últimos): só se for UM contato.
            parecidos = await conexao.fetch(
                """select id from agentesia_contatos where id_escritorio = $1::uuid and right(telefone_normalizado, 8) = $2
                     and substr(telefone_normalizado, 1, 4) = $3 limit 2""", id_escritorio, oito, normalizado[:4])
            if len(parecidos) == 1:
                id_contato = parecidos[0]["id"]
        if id_contato is None:
            id_contato = await conexao.fetchval(
                """insert into agentesia_contatos (id_escritorio, telefone_normalizado, id_contato_helena)
                   values ($1::uuid, $2, $3)
                   on conflict (id_escritorio, telefone_normalizado) where telefone_normalizado is not null
                   do update set atualizado_em = now() returning id""", id_escritorio, normalizado, contato_ext)
        elif contato_ext:
            await conexao.execute(
                """update agentesia_contatos set id_contato_helena = $2 where id = $1 and id_contato_helena is null
                     and not exists (select 1 from agentesia_contatos o where o.id_escritorio = $3::uuid
                                       and o.id_contato_helena = $2)""", id_contato, contato_ext, id_escritorio)
        ids: list[str] = []
        for canal in canais:
            id_lead = await conexao.fetchval(
                """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena,
                                                origem)
                   values ($1::uuid, $2, $3::uuid, $4::uuid, $5::uuid, $6, '{"criado_por": "controle_ia"}'::jsonb)
                   on conflict (id_canal, id_contato) where motivo_estado is distinct from 'produto_trocado' do update
                     set id_sessao_helena = coalesce(agentesia_leads.id_sessao_helena, excluded.id_sessao_helena)
                   returning id""", id_escritorio, id_contato, canal["id_canal"], canal["id_agente"], canal["id_etapa"],
                sessao_ext)
            ids.append(str(id_lead))
    return ids


async def _desativar_novo(pool: Any, id_escritorio: str, sessao: str, contato: str, telefone: str, minutos: int, *,
                          origem: str, id_usuario: str | None, de_quem: str | None = None,
                          extra: dict[str, Any] | None = None) -> tuple[dict[str, Any], Any]:
    """Contato sem lead: grava e desativa. A nota/etiqueta saem uma vez (no lead desta conversa); os outros números do
    escritório recebem o mesmo estado, para a IA também não responder se a pessoa escrever por eles."""
    ids = await _guardar_contato(pool, id_escritorio, sessao, contato, telefone)
    primeiro = await pool.fetchrow(_SELECAO + " and l.id = $2::uuid", id_escritorio, ids[0])
    if primeiro["estado"] == "encerrado":
        raise HTTPException(409, "Esta conversa está encerrada: a IA não atende mais. Para voltar, use a tela Conversas.")
    r = await _aplicar(pool, id_escritorio, primeiro, False, minutos, origem=origem, id_usuario=id_usuario,
                       de_quem=de_quem, extra=extra)
    if len(ids) > 1:
        await pool.execute(
            """update agentesia_leads o set estado = p.estado, motivo_estado = p.motivo_estado,
                      pausado_ate = p.pausado_ate, atualizado_em = now()
               from agentesia_leads p
               where p.id = $1::uuid and o.id = any($2::uuid[]) and o.estado = 'ativo'""", ids[0], ids[1:])
    depois = await pool.fetchrow(_SELECAO + " and l.id = $2::uuid", id_escritorio, ids[0])
    return r, depois


async def _desativar_novo_pelo_link(pedido: Request, falta: NaoAchou, dados: AcaoPublica) -> dict[str, Any]:
    pool = _repo(pedido).pool
    usuario_plataforma = _limpo(dados.id_do_usuario)
    usuario = None
    if usuario_plataforma:
        usuario = await pool.fetchrow(
            "select id, nome from agentesia_usuarios where id_escritorio = $1::uuid and id_usuario_helena = $2 limit 1",
            falta.id_escritorio, usuario_plataforma)
    de_quem = "pelo link da conversa" + (f" ({usuario['nome']})" if usuario and usuario["nome"] else "")
    r, depois = await _desativar_novo(pool, falta.id_escritorio, falta.sessao, falta.contato, falta.telefone,
                                      dados.minutos, origem="link", id_usuario=str(usuario["id"]) if usuario else None,
                                      de_quem=de_quem, extra={"id_usuario_plataforma": usuario_plataforma or None,
                                                              "contato_novo": True})
    return {**r, "lead": _publico(_resumo(depois, "novo"))}
