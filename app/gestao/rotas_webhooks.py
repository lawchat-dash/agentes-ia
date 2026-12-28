"""Integrações › Webhooks (painel/src/telas/IntegracaoWebhooks.tsx): cadastrar o endereço do sistema do escritório,
escolher os eventos e o que vai junto, testar, ver o histórico e reenviar. Quem envia é app/webhooks/fila.py.

Tudo é do escritório da sessão (webhook de outra conta = "não encontrado"). A função nasce escondida dos clientes: a
trava é aqui (_pode), não só na tela. As chaves entram, vão para o Vault e nunca voltam inteiras: a de assinatura aparece
uma vez, ao criar ou trocar.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.gestao.rotas import ADMIN, DONO, GESTAO, Contexto, _repo
from app.gestao.rotas_controle_ia import _dentro_do_limite
from app.webhooks import acesso, eventos, fila, registro
from app.webhooks import dados as pacotes
from app.webhooks import envio as rede

api = APIRouter(prefix="/api")

MAX_WEBHOOKS = 10
MAX_CABECALHOS = 10
POR_PAGINA = 30
TESTES_POR_MINUTO = 20
REENVIAR_ATE = 500
DIAS_DO_RESUMO = 7
CHAVE_ANTIGA_H = 24

Autenticacao = Literal["nenhuma", "bearer", "basic", "cabecalho"]


class Cabecalho(BaseModel):
    nome: str = Field(max_length=80)
    valor: str | None = Field(default=None, max_length=2000)          # vazio = continua o que está guardado


class Campo(BaseModel):
    para: str = Field(max_length=480)
    de: str | None = Field(default=None, max_length=80)               # um dado do pacote...
    valor: str | int | float | bool | None = None                    # ...ou um valor fixo

    def limpo(self) -> dict[str, Any]:
        para = self.para.strip()
        if self.de:
            return {"para": para, "de": self.de}
        if isinstance(self.valor, float) and not math.isfinite(self.valor):
            _recusar(f"O valor fixo de “{para}” não é um número.")
        return {"para": para, "valor": self.valor[:500] if isinstance(self.valor, str) else self.valor}


class Dados(BaseModel):
    nome: str = Field(default="", max_length=80)
    tipo: Literal["webhook", "http"] = "webhook"
    url: str = Field(default="", max_length=4000)
    metodo: Literal["POST", "PUT", "PATCH"] = "POST"
    todos: bool = False
    eventos: list[str] = Field(default_factory=list, max_length=200)
    blocos: list[str] = Field(default_factory=lambda: list(pacotes.PADRAO), max_length=50)
    campos: list[Campo] | None = Field(default=None, max_length=200)
    autenticacao: Autenticacao = "nenhuma"
    usuario: str | None = Field(default=None, max_length=200)
    cabecalho: str | None = Field(default=None, max_length=80)
    chave_acesso: str | None = Field(default=None, max_length=4000)   # vazio = continua a guardada
    cabecalhos: list[Cabecalho] = Field(default_factory=list, max_length=50)
    ativo: bool = True


class Ligar(BaseModel):
    ligado: bool


class Previa(BaseModel):
    evento: str
    tipo: Literal["webhook", "http"] = "webhook"
    blocos: list[str] = Field(default_factory=list, max_length=50)
    campos: list[Campo] | None = Field(default=None, max_length=200)


class Teste(BaseModel):
    webhook: Dados
    evento: str
    id: uuid.UUID | None = None                                       # já salvo: usa as chaves guardadas


class Alcance(BaseModel):
    alcance: Literal["ninguem", "ouro", "todos"]


class LiberarConta(BaseModel):
    liberar: bool


def _recusar(texto: str) -> NoReturn:
    raise HTTPException(400, texto)


# ---------------------------------------------------------------------------- quem pode
async def _pode(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> Contexto:
    pool = _repo(pedido).pool
    if not await registro.tabela_existe(pool):
        raise HTTPException(409, "Os webhooks ainda não foram ligados neste servidor (falta a migração 040).")
    if not ctx.admin and not await acesso.liberada(pool, ctx.escritorio()):
        raise HTTPException(404, "Esta função ainda não está liberada para a sua conta.")
    ctx.escritorio()
    return ctx


async def _do_escritorio(pool: Any, ctx: Contexto, id_webhook: Any) -> dict[str, Any]:
    webhook = await fila.ler_webhook(pool, id_webhook)
    if not webhook or str(webhook["id_escritorio"]) != str(ctx.escritorio()):
        raise HTTPException(404, "Webhook não encontrado.")
    return webhook


async def _travar(c: Any, ctx: Contexto, id_webhook: Any) -> dict[str, Any]:
    """O webhook desta conta, reservado até o fim da transação: duas edições ao mesmo tempo não perdem uma chave."""
    await c.execute("select 1 from agentesia_webhooks where id = $1 and id_escritorio = $2::uuid for update", id_webhook, ctx.escritorio())
    return await _do_escritorio(c, ctx, id_webhook)


async def _registrar(pedido: Request, ctx: Contexto, id_webhook: Any, acao: str, resumo: str, **mais: Any) -> None:
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_webhooks",
                                            id_registro=str(id_webhook) if id_webhook else None, acao=acao, resumo=resumo, **mais)


# ---------------------------------------------------------------------------- conferir o que a tela manda
def _final(valor: str) -> str:
    """O que pode aparecer de uma chave: os 4 últimos, e só de chave comprida."""
    return valor[-4:] if len(valor) >= 12 else ""


def _campos(tipo: str, campos: list[Campo] | None) -> list[dict[str, Any]] | None:
    if tipo != "http" or campos is None:
        return None
    limpos = [c.limpo() for c in campos]
    if problema := pacotes.conferir_campos(limpos):
        _recusar(problema)
    return limpos


def _preparar(dados: Dados, guardado: dict[str, Any] | None, segredos: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(colunas da tabela, segredos do Vault) prontos para gravar ou testar. Recusa com o texto do que corrigir.
    O modo simples não tem método, chave nem cabeçalho: o que a tela não mostra não fica ligado escondido."""
    nome = " ".join(dados.nome.split())
    if not nome:
        _recusar("Dê um nome para este webhook.")
    try:
        url = rede.validar_url(dados.url)
    except rede.EnderecoInvalido as erro:
        _recusar(str(erro))
    escolhidos = eventos.conhecidos(dados.eventos)
    if not dados.todos and not escolhidos:
        _recusar("Escolha pelo menos um evento.")
    avancado = dados.tipo == "http"
    # Chave guardada só vai para o servidor em que ela foi cadastrada: trocou de servidor, digita de novo.
    mesmo = bool(guardado) and rede.host_de(guardado["url"]) == rede.host_de(url)
    autenticacao = dados.autenticacao if avancado else "nenhuma"
    publico: dict[str, Any] = {}
    novos = {k: segredos[k] for k in ("assinatura", "assinatura_anterior") if segredos.get(k)}
    if autenticacao != "nenhuma":
        guardada = segredos.get("acesso") if guardado and guardado["autenticacao"] == autenticacao else None
        chave = (dados.chave_acesso or "").strip() or (guardada if mesmo else "")
        if autenticacao == "bearer" and chave.lower().startswith("bearer "):
            chave = chave[7:].strip()
        if not chave:
            _recusar("O endereço mudou para outro servidor. Por segurança, digite a chave de acesso de novo." if guardada
                     else "Digite a senha." if autenticacao == "basic" else "Digite a chave de acesso.")
        if autenticacao == "cabecalho":
            publico["cabecalho"] = (dados.cabecalho or "").strip()
            if not publico["cabecalho"]:
                _recusar("Escreva o nome do cabeçalho em que a chave vai (ex.: X-Api-Key).")
            if problema := rede.conferir_cabecalho(publico["cabecalho"], chave):
                _recusar(problema)
        elif autenticacao == "bearer" and rede.conferir_cabecalho("Authorization", chave):
            _recusar("A chave de acesso não pode ter acento nem quebra de linha.")
        elif autenticacao == "basic":
            publico["usuario"] = (dados.usuario or "").strip()
            if not publico["usuario"] or ":" in publico["usuario"]:
                _recusar("Escreva o usuário (sem dois-pontos).")
        novos["acesso"], publico["final"] = chave, _final(chave)
    cabecalhos, valores = _cabecalhos(dados.cabecalhos if avancado else [], autenticacao, publico, mesmo, segredos)
    if valores:
        novos["cabecalhos"] = valores
    return {"nome": nome, "tipo": dados.tipo, "url": url, "metodo": dados.metodo if avancado else "POST", "todos": dados.todos,
            "eventos": escolhidos, "blocos": [b for b in pacotes.CHAVES_DE_BLOCO if b in dados.blocos],
            "campos": _campos(dados.tipo, dados.campos), "autenticacao": autenticacao, "acesso": publico,
            "cabecalhos": cabecalhos}, novos


def _cabecalhos(pedidos: list[Cabecalho], autenticacao: str, publico: dict[str, Any], mesmo: bool,
                segredos: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, str]]:
    if len(pedidos) > MAX_CABECALHOS:
        _recusar(f"São no máximo {MAX_CABECALHOS} cabeçalhos.")
    da_chave = {"bearer": "authorization", "basic": "authorization", "cabecalho": (publico.get("cabecalho") or "").lower()}.get(autenticacao)
    guardados = {n.lower(): v for n, v in (segredos.get("cabecalhos") or {}).items()}
    lista, valores, vistos = [], {}, set()
    for item in pedidos:
        nome, valor = item.nome.strip(), (item.valor or "").strip()
        if not nome and not valor:
            continue                                                  # linha em branco na tela
        if not valor and nome.lower() in guardados:
            if not mesmo:
                _recusar(f"O endereço mudou para outro servidor. Por segurança, digite de novo o valor do cabeçalho {nome}.")
            valor = guardados[nome.lower()]
        if problema := rede.conferir_cabecalho(nome, valor):
            _recusar(problema)
        if nome.lower() in vistos or nome.lower() == da_chave:
            _recusar(f"O cabeçalho {nome} está repetido.")
        vistos.add(nome.lower())
        valores[nome] = valor
        lista.append({"nome": nome, "final": _final(valor)})
    return lista, valores


_COLUNAS = ("nome", "tipo", "url", "metodo", "todos", "eventos", "blocos", "campos", "autenticacao", "acesso", "cabecalhos")
_JSON = {"campos", "acesso", "cabecalhos"}


def _valores(colunas: dict[str, Any]) -> list[Any]:
    return [None if colunas[c] is None else json.dumps(colunas[c], ensure_ascii=False) if c in _JSON else colunas[c]
            for c in _COLUNAS]


# ---------------------------------------------------------------------------- o que a tela recebe
def _iso(valor: Any) -> str | None:
    return valor.isoformat() if isinstance(valor, datetime) else None


def _publico(w: dict[str, Any], numeros: dict[str, int] | None = None) -> dict[str, Any]:
    ate = w["anterior_vale_ate"]
    return {
        "id": str(w["id"]), **{c: w[c] for c in _COLUNAS}, "final_assinatura": w["final_assinatura"],
        "chave_antiga_ate": _iso(ate) if ate and ate > datetime.now(timezone.utc) else None,
        "situacao": "desligado" if not w["ativo"] else "falhando" if w["falhando_desde"] else "ligado",
        "ativo": w["ativo"], "motivo_desligado": w["motivo_desligado"],
        **{c: _iso(w[c]) for c in ("ligado_em", "falhando_desde", "ultimo_envio_em", "ultimo_ok_em", "desligado_em", "criado_em")},
        "ultimo_erro": w["ultimo_erro"], "aviso": rede.aviso_do_endereco(w["url"]),
        "numeros": numeros or {"enviados": 0, "falharam": 0, "na_fila": 0}}


async def _numeros(pool: Any, ids: list[Any]) -> dict[str, dict[str, int]]:
    linhas = await pool.fetch(
        """select id_webhook::text as id, count(*) filter (where situacao = 'enviado')::int as enviados,
                  count(*) filter (where situacao = 'falhou')::int as falharam,
                  count(*) filter (where situacao in ('pendente', 'enviando'))::int as na_fila
             from agentesia_webhook_envios
            where id_webhook = any($1::uuid[]) and not teste and criado_em > now() - make_interval(days => $2) group by 1""",
        ids, DIAS_DO_RESUMO)
    return {l["id"]: {k: l[k] for k in ("enviados", "falharam", "na_fila")} for l in linhas}


async def _um(pool: Any, ctx: Contexto, id_webhook: Any) -> dict[str, Any]:
    webhook = await _do_escritorio(pool, ctx, id_webhook)
    return _publico(webhook, (await _numeros(pool, [webhook["id"]])).get(str(webhook["id"])))


@api.get("/integracoes/webhooks")
async def listar(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """A tela inteira. Conta sem a função: só {"liberada": false}, e a caixa não aparece."""
    pool = _repo(pedido).pool
    conta = ctx.escritorio()
    if not await registro.tabela_existe(pool):
        return {"liberada": False, **({"falta_migracao": True} if ctx.admin else {})}
    cliente_ve = await acesso.liberada(pool, conta)
    if not cliente_ve and not ctx.admin:
        return {"liberada": False}
    linhas = [fila._dict(l) for l in await pool.fetch(
        "select * from agentesia_webhooks where id_escritorio = $1::uuid order by criado_em", conta)]
    numeros = await _numeros(pool, [l["id"] for l in linhas]) if linhas else {}
    saida: dict[str, Any] = {
        "liberada": True, "limite": MAX_WEBHOOKS, "guarda_dias": fila.GUARDAR_DIAS, "dias_do_resumo": DIAS_DO_RESUMO,
        "max_campos": pacotes.MAX_CAMPOS, "max_cabecalhos": MAX_CABECALHOS,
        "webhooks": [_publico(l, numeros.get(str(l["id"]))) for l in linhas],
        "grupos": eventos.grupos_para_tela(), "principais": list(eventos.PRINCIPAIS),
        "sempre": [{"de": c, "nome": n} for c, n in pacotes.SEMPRE],
        "blocos": [{**{k: b.get(k) for k in ("chave", "nome", "descricao", "padrao", "sensivel", "selo")},
                    "campos": [{"de": c, "nome": n} for c, n in b["campos"]]} for b in pacotes.BLOCOS]}
    if ctx.admin:
        atual = await acesso.ler(pool)
        saida["acesso"] = {"alcance": atual["alcance"], "alcances": acesso.ALCANCES, "cliente_ve": cliente_ve,
                           "conta_liberada": acesso.liberada_a_parte(atual, conta),
                           "contas_liberadas": len(atual["escritorios"]), "pode_mudar_todos": ctx.dono}
    return saida


# ---------------------------------------------------------------------------- quem vê (LawChat)
@api.put("/integracoes/webhooks/acesso")
async def mudar_alcance(dados: Alcance, pedido: Request, ctx: Contexto = Depends(DONO)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if not await registro.tabela_existe(pool):
        raise HTTPException(409, "Falta a migração 040.")
    antes = await acesso.ler(pool)
    depois = await acesso.gravar(pool, id_usuario=ctx.id_usuario, alcance=dados.alcance)
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_webhooks_acesso", id_registro=None, acao="alterou",
        resumo=f"Webhooks no painel: {acesso.ALCANCES[antes['alcance']]} → {acesso.ALCANCES[depois['alcance']]}")
    return depois


@api.put("/integracoes/webhooks/acesso/conta")
async def liberar_conta(dados: LiberarConta, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    if not await registro.tabela_existe(pool):
        raise HTTPException(409, "Falta a migração 040.")
    depois = await acesso.gravar(pool, id_usuario=ctx.id_usuario, conta=ctx.escritorio(), liberar=dados.liberar)
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_webhooks_acesso", id_registro=None,
        acao="alterou", resumo="Webhooks " + ("liberados para esta conta" if dados.liberar else "escondidos desta conta"))
    return {"cliente_ve": await acesso.liberada(pool, ctx.escritorio()), "conta_liberada": acesso.liberada_a_parte(depois, ctx.escritorio())}


# ---------------------------------------------------------------------------- guia, prévia e teste
@api.get("/integracoes/webhooks/guia")
async def guia(pedido: Request, ctx: Contexto = Depends(_pode)) -> HTMLResponse:
    from app.webhooks import guia as pagina

    return HTMLResponse(pagina.html())


async def _escritorio_do_exemplo(pool: Any, conta: str) -> dict[str, Any]:
    return {"id": str(conta), "nome": await pool.fetchval("select nome from agentesia_escritorios where id = $1::uuid", conta)}


def _evento_ok(chave: str) -> str:
    if chave not in eventos.por_chave():
        _recusar("Escolha o evento do exemplo.")
    return chave


@api.post("/integracoes/webhooks/previa")
async def previa(dados: Previa, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """O JSON que vai, com o cliente de mentira: o mesmo que o botão Testar manda."""
    pacote = pacotes.exemplo(_evento_ok(dados.evento), escritorio=await _escritorio_do_exemplo(_repo(pedido).pool, ctx.escritorio()))
    return {"corpo": pacotes.moldar(pacote, {"blocos": dados.blocos, "campos": _campos(dados.tipo, dados.campos)})}


def _limite(ctx: Contexto) -> None:
    if not _dentro_do_limite(f"webhook:{ctx.escritorio()}", TESTES_POR_MINUTO):
        raise HTTPException(429, "Muitos envios seguidos. Espere um minuto e tente de novo.")


def _resultado(r: rede.Resultado, corpo: str) -> dict[str, Any]:
    return {"ok": r.ok, "status": r.status, "ms": r.ms, "resposta": r.resposta, "erro": r.erro, "corpo": corpo}


@api.post("/integracoes/webhooks/testar")
async def testar(dados: Teste, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """Manda o exemplo agora para o endereço que está na tela (salvo ou não) e mostra a resposta."""
    pool = _repo(pedido).pool
    guardado = await _do_escritorio(pool, ctx, dados.id) if dados.id else None
    segredos = await fila.ler_segredos(pool, guardado["id_segredo"]) if guardado else {}
    colunas, novos = _preparar(dados.webhook, guardado, segredos)
    _limite(ctx)
    id_evento, agora = "evt_teste_" + uuid.uuid4().hex, datetime.now(timezone.utc)
    pacote = pacotes.exemplo(_evento_ok(dados.evento), escritorio=await _escritorio_do_exemplo(pool, ctx.escritorio()),
                             id_evento=id_evento, quando=agora)
    corpo = pacotes.escrever(pacotes.moldar(pacote, colunas))
    webhook = {**colunas, "anterior_vale_ate": guardado["anterior_vale_ate"] if guardado else None}
    r = await rede.enviar(colunas["url"], metodo=colunas["metodo"], corpo=corpo.encode(),
                          cabecalhos=rede.montar_cabecalhos(webhook, novos, id_evento, corpo.encode()))
    if guardado:
        await pool.execute(
            """insert into agentesia_webhook_envios (id_webhook, id_escritorio, evento, chave, id_evento, corpo, montado_em, situacao,
                      tentativas, primeira_em, status_http, resposta, erro, duracao_ms, historico, teste, ocorrido_em, enviado_em)
               values ($1, $2::uuid, $3, $4, $5, $6, now(), $7, 1, now(), $8, $9, $10, $11, $12::jsonb, true, $13,
                       case when $7 = 'enviado' then now() end)""",
            guardado["id"], ctx.escritorio(), dados.evento, f"teste:{id_evento}", id_evento, corpo, "enviado" if r.ok else "falhou",
            r.status, r.resposta or None, r.erro, r.ms,
            json.dumps([{"em": pacotes.momento(agora), "status": r.status, "ms": r.ms, "erro": r.erro, "manual": True}], ensure_ascii=False),
            agora)
    return {**_resultado(r, corpo), "aviso": rede.aviso_do_endereco(colunas["url"]), "assinado": bool(novos.get("assinatura"))}


# ---------------------------------------------------------------------------- criar, editar, ligar, excluir
def _quais(colunas: dict[str, Any]) -> str:
    return "todas as notificações" if colunas["todos"] else f"{len(colunas['eventos'])} evento(s)"


@api.post("/integracoes/webhooks")
async def criar(dados: Dados, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    pool, conta = _repo(pedido).pool, ctx.escritorio()
    colunas, segredos = _preparar(dados, None, {})
    chave = segredos["assinatura"] = rede.nova_chave()
    id_webhook = uuid.uuid4()
    async with pool.acquire() as c, c.transaction():
        await c.execute("select pg_advisory_xact_lock(hashtext($1))", f"webhooks:{conta}")       # dois cliques não passam do limite
        if await c.fetchval("select count(*) from agentesia_webhooks where id_escritorio = $1::uuid", conta) >= MAX_WEBHOOKS:
            _recusar(f"São no máximo {MAX_WEBHOOKS} webhooks por conta. Exclua um que não usa mais.")
        id_segredo = await c.fetchval("select vault.create_secret($1, $2)", json.dumps(segredos, ensure_ascii=False),
                                      f"agentesia_webhook_{id_webhook}")
        await c.execute(
            f"""insert into agentesia_webhooks (id, id_escritorio, id_segredo, final_assinatura, id_usuario, ativo, {', '.join(_COLUNAS)})
                values ($1, $2::uuid, $3, $4, $5::uuid, $6, $7, $8, $9, $10, $11, $12, $13, $14::jsonb, $15, $16::jsonb, $17::jsonb)""",
            id_webhook, conta, id_segredo, chave[-4:], ctx.id_usuario, dados.ativo, *_valores(colunas))
    await _registrar(pedido, ctx, id_webhook, "criou",
                     f"Webhook “{colunas['nome']}” criado para {rede.host_de(colunas['url'])} ({_quais(colunas)})")
    return {"webhook": await _um(pool, ctx, id_webhook), "chave_assinatura": chave}


@api.put("/integracoes/webhooks/{id_webhook}")
async def editar(id_webhook: uuid.UUID, dados: Dados, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    async with pool.acquire() as c, c.transaction():
        antes = await _travar(c, ctx, id_webhook)
        segredos = await fila.ler_segredos(c, antes["id_segredo"])
        colunas, novos = _preparar(dados, antes, segredos)
        mudou = [col for col in _COLUNAS if colunas[col] != antes[col]]
        if novos != segredos:
            await c.execute("select vault.update_secret($1::uuid, $2)", antes["id_segredo"], json.dumps(novos, ensure_ascii=False))
        await c.execute(
            """update agentesia_webhooks
                  set nome = $2, tipo = $3, url = $4, metodo = $5, todos = $6, eventos = $7, blocos = $8, campos = $9::jsonb,
                      autenticacao = $10, acesso = $11::jsonb, cabecalhos = $12::jsonb,
                      atualizado_em = case when $13 then now() else atualizado_em end      -- o corpo muda: remonta o que está na fila
                where id = $1""", id_webhook, *_valores(colunas), bool({"tipo", "blocos", "campos"}.intersection(mudou)))
    if mudou or novos != segredos:
        nomes = {"url": f"endereço ({rede.host_de(colunas['url'])})", "eventos": "eventos", "todos": "eventos", "metodo": "método",
                 "blocos": "informações que vão", "campos": "campos", "autenticacao": "chave de acesso", "acesso": "chave de acesso",
                 "cabecalhos": "cabeçalhos", "tipo": "modo"}
        partes = list(dict.fromkeys(nomes.get(c, c) for c in mudou)) or ["chaves"]
        await _registrar(pedido, ctx, id_webhook, "alterou", f"Webhook “{colunas['nome']}” alterado: {', '.join(partes)}")
    return {"webhook": await _um(pool, ctx, id_webhook)}


@api.post("/integracoes/webhooks/{id_webhook}/ligar")
async def ligar(id_webhook: uuid.UUID, dados: Ligar, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """Ligar começa do zero: só sai o que acontecer daqui para a frente (a tela pergunta se reenvia o que falhou; quantos
    são vai em a_reenviar). Desligar tira da fila o que não saiu."""
    pool = _repo(pedido).pool
    webhook = await _do_escritorio(pool, ctx, id_webhook)
    if webhook["ativo"] != dados.ligado:
        if dados.ligado:
            await pool.execute(
                """update agentesia_webhooks set ativo = true, ligado_em = now(), falhando_desde = null, falhas_seguidas = 0,
                          ultimo_erro = null, desligado_em = null, motivo_desligado = null where id = $1""", id_webhook)
        else:
            async with pool.acquire() as c, c.transaction():
                await c.execute("""update agentesia_webhooks set ativo = false, desligado_em = now(), motivo_desligado = 'pessoa'
                                    where id = $1""", id_webhook)
                await c.execute("""update agentesia_webhook_envios set situacao = 'cancelado', erro = $2
                                    where id_webhook = $1 and situacao = 'pendente'""", id_webhook, fila.MOTIVO_DESLIGADO)
        await _registrar(pedido, ctx, id_webhook, "ativou" if dados.ligado else "pausou",
                         f"Webhook “{webhook['nome']}” {'ligado' if dados.ligado else 'desligado'}")
    return {"webhook": await _um(pool, ctx, id_webhook), "a_reenviar": await _a_reenviar(pool, id_webhook) if dados.ligado else 0}


@api.delete("/integracoes/webhooks/{id_webhook}")
async def excluir(id_webhook: uuid.UUID, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """Sai com o histórico; as chaves são apagadas do cofre."""
    pool = _repo(pedido).pool
    webhook = await _do_escritorio(pool, ctx, id_webhook)
    async with pool.acquire() as c, c.transaction():
        await c.execute("delete from agentesia_webhooks where id = $1", id_webhook)
        if webhook["id_segredo"]:
            await c.execute("select vault.update_secret($1::uuid, '')", webhook["id_segredo"])
    await _registrar(pedido, ctx, id_webhook, "apagou", f"Webhook “{webhook['nome']}” excluído ({rede.host_de(webhook['url'])})")
    return {"ok": True}


@api.post("/integracoes/webhooks/{id_webhook}/chave")
async def trocar_chave(id_webhook: uuid.UUID, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """Chave de assinatura nova, mostrada uma vez. A antiga continua assinando junto por 24 h, para dar tempo de trocar."""
    pool = _repo(pedido).pool
    chave = rede.nova_chave()
    async with pool.acquire() as c, c.transaction():
        webhook = await _travar(c, ctx, id_webhook)
        segredos = await fila.ler_segredos(c, webhook["id_segredo"])
        segredos = {**segredos, "assinatura": chave, "assinatura_anterior": segredos.get("assinatura") or ""}
        await c.execute("select vault.update_secret($1::uuid, $2)", webhook["id_segredo"], json.dumps(segredos, ensure_ascii=False))
        await c.execute("update agentesia_webhooks set final_assinatura = $2, anterior_vale_ate = $3 where id = $1", id_webhook,
                        chave[-4:], datetime.now(timezone.utc) + timedelta(hours=CHAVE_ANTIGA_H))
    await _registrar(pedido, ctx, id_webhook, "alterou", f"Webhook “{webhook['nome']}”: chave de assinatura trocada")
    return {"webhook": await _um(pool, ctx, id_webhook), "chave_assinatura": chave}


# ---------------------------------------------------------------------------- histórico
_FILTROS = {"todos": "true", "enviados": "e.situacao = 'enviado' and not e.teste", "falharam": "(e.situacao = 'falhou' or (e.situacao = 'pendente' and e.tentativas > 0)) and not e.teste",
            "na_fila": "e.situacao in ('pendente', 'enviando')", "testes": "e.teste"}

_SQL_ENVIOS = """
select e.*, ct.nome as cliente
  from agentesia_webhook_envios e
  left join agentesia_leads l on l.id = e.id_lead
  left join agentesia_contatos ct on ct.id = l.id_contato"""


def _envio(e: dict[str, Any], completo: bool = False) -> dict[str, Any]:
    saida = {
        "id": str(e["id"]), "evento": e["evento"], "evento_nome": eventos.nome(e["evento"]), "teste": e["teste"],
        "cliente": "Teste da tela" if e["teste"] else pacotes.limpo(e.get("cliente")) or "Cliente sem nome",
        "situacao": "pendente" if e["situacao"] == "enviando" else e["situacao"], "tentativas": e["tentativas"],
        "max_tentativas": len(fila.ESPERAS_S) + 1, "status": e["status_http"], "erro": e["erro"], "ms": e["duracao_ms"],
        "ocorrido_em": _iso(e["ocorrido_em"]), "enviado_em": _iso(e["enviado_em"]),
        "proxima_em": _iso(e["proxima_em"]) if e["situacao"] == "pendente" else None}
    if completo:
        try:
            corpo = json.loads(e["corpo"]) if e["corpo"] else None
        except ValueError:
            corpo = None
        saida |= {"id_evento": e["id_evento"], "id_webhook": str(e["id_webhook"]), "corpo": corpo, "resposta": e["resposta"],
                  "historico": e["historico"]}
    return saida


@api.get("/integracoes/webhooks/{id_webhook}/envios")
async def listar_envios(id_webhook: uuid.UUID, pedido: Request, filtro: Literal["todos", "enviados", "falharam", "na_fila", "testes"] = "todos",
                        pular: int = 0, busca: str = "", ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    webhook = await _do_escritorio(pool, ctx, id_webhook)
    nome, numeros = " ".join(busca.split())[:80], re.sub(r"\D", "", busca)[:13]
    linhas = await pool.fetch(
        f"""{_SQL_ENVIOS} where e.id_webhook = $1 and {_FILTROS[filtro]}
              and ($4 = '' or position(lower($4) in lower(ct.nome)) > 0
                   or (length($5) >= 4 and position($5 in ct.telefone_normalizado) > 0))
            order by e.criado_em desc, e.id limit $2 offset $3""",
        id_webhook, POR_PAGINA + 1, max(0, min(pular, 10000)), nome, numeros)
    return {"envios": [_envio(fila._dict(l)) for l in linhas[:POR_PAGINA]], "mais": len(linhas) > POR_PAGINA,
            "numeros": (await _numeros(pool, [webhook["id"]])).get(str(webhook["id"])) or {"enviados": 0, "falharam": 0, "na_fila": 0},
            "a_reenviar": await _a_reenviar(pool, id_webhook)}


# O que o botão "Reenviar os que falharam" pega.
_A_REENVIAR = "id_webhook = $1 and situacao = 'falhou' and not teste and criado_em > now() - make_interval(days => $2)"


async def _a_reenviar(pool: Any, id_webhook: Any) -> int:
    return await pool.fetchval(f"select count(*)::int from agentesia_webhook_envios where {_A_REENVIAR}", id_webhook, fila.GUARDAR_DIAS)


async def _envio_do_escritorio(pool: Any, ctx: Contexto, id_envio: Any) -> dict[str, Any]:
    linha = await pool.fetchrow(f"{_SQL_ENVIOS} where e.id = $1 and e.id_escritorio = $2::uuid", id_envio, ctx.escritorio())
    if not linha:
        raise HTTPException(404, "Envio não encontrado (o histórico guarda 30 dias).")
    return fila._dict(linha)


@api.get("/integracoes/webhooks/envios/{id_envio}")
async def ver_envio(id_envio: uuid.UUID, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    return {"envio": _envio(await _envio_do_escritorio(_repo(pedido).pool, ctx, id_envio), completo=True)}


@api.post("/integracoes/webhooks/envios/{id_envio}/reenviar")
async def reenviar(id_envio: uuid.UUID, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """Manda agora, com o mesmo código do evento (o outro sistema sabe que é o mesmo) e mostra a resposta."""
    pool = _repo(pedido).pool
    envio = await _envio_do_escritorio(pool, ctx, id_envio)
    webhook = await _do_escritorio(pool, ctx, envio["id_webhook"])
    segredos = await fila.ler_segredos(pool, webhook["id_segredo"])
    _limite(ctx)
    reservado = None if envio["situacao"] == "enviando" else await pool.fetchrow(
        """update agentesia_webhook_envios set situacao = 'enviando', travada_ate = now() + interval '1 minute'
            where id = $1 and situacao = $2 returning *""", id_envio, envio["situacao"])
    if not reservado:
        raise HTTPException(409, "Este envio está saindo agora. Atualize em alguns segundos.")
    try:
        r = await fila.entregar(pool, webhook, segredos, fila._dict(reservado), manual=True, situacao_antes=envio["situacao"])
    except BaseException:                                             # nem a pessoa fechando a tela deixa o envio preso
        await pool.execute("update agentesia_webhook_envios set situacao = $2, travada_ate = null where id = $1", id_envio, envio["situacao"])
        raise
    depois = await _envio_do_escritorio(pool, ctx, id_envio)
    if r is None:
        _recusar("Este atendimento foi apagado, então não há mais o que enviar.")
    return {**_resultado(r, depois["corpo"]), "envio": _envio(depois, completo=True)}


@api.post("/integracoes/webhooks/{id_webhook}/reenviar-falhas")
async def reenviar_falhas(id_webhook: uuid.UUID, pedido: Request, ctx: Contexto = Depends(_pode)) -> dict[str, Any]:
    """Volta para a fila o que falhou e ainda está no histórico; as tentativas começam de novo."""
    pool = _repo(pedido).pool
    webhook = await _do_escritorio(pool, ctx, id_webhook)
    if not webhook["ativo"]:
        _recusar("Ligue o webhook antes de reenviar.")
    voltaram = await pool.fetch(
        f"""update agentesia_webhook_envios set situacao = 'pendente', tentativas = 0, primeira_em = null, travada_ate = null,
                   proxima_em = now()
             where id in (select id from agentesia_webhook_envios where {_A_REENVIAR} order by ocorrido_em limit {REENVIAR_ATE})
         returning id""", id_webhook, fila.GUARDAR_DIAS)
    if voltaram:
        await _registrar(pedido, ctx, id_webhook, "reenviou", f"Webhook “{webhook['nome']}”: {len(voltaram)} envio(s) de volta na fila")
    return {"na_fila": len(voltaram)}
