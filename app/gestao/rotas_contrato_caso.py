"""A tela dos três contratos do BPC: criança, adulto e a rogo (dono, 27/12: "ele seleciona o modelo e pronto").

A mesma para a ZapSign e o TramitaSign. A tela só manda qual modelo vai em cada campo; quem lê o modelo, liga os campos aos
dados do lead e diz o que falta é o servidor. Um campo só preenchido = um contrato para todos os casos, como sempre foi.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.canal.zapsign import ErroZapSign
from app.cerebro.catalogo import contrato_por_caso
from app.contrato import assinador, escolha
from app.contrato import dados as cdados
from app.contrato import modelos as cmodelos
from app.gestao import rotas_tramitasign as rtramita
from app.gestao.rotas import GESTAO, Contexto, _mudar_config_zapsign, _normalizar_modelos, _produto_ativado, _repo, _zapsign_do_escritorio

api = APIRouter(prefix="/api/integracoes/contrato-por-caso")
Provedor = Literal["zapsign", "tramitasign"]
Uso = Literal["crianca", "adulto", "a_rogo"]

# O que o modelo de cada caso precisa mostrar, com o nome que o escritório entende.
_PRECISA: dict[str, dict[str, str]] = {
    "crianca": {"nomecompletomenor": "nome da criança", "cpfdomenor": "CPF da criança", "nome": "nome de quem assina",
                "cpf": "CPF de quem assina"},
    "adulto": {"nome": "nome do cliente", "cpf": "CPF do cliente"},
    "a_rogo": {"nome": "nome do cliente", "cpf": "CPF do cliente", "rogo_nome": "nome de quem assina no lugar",
               "rogo_cpf": "CPF de quem assina no lugar"},
}
_NOMES_DOS_CAMPOS = {**cdados.PEDIR_A_ROGO, "testemunha1_nome": "nome da testemunha 1", "testemunha1_cpf": "CPF da testemunha 1",
                     "testemunha2_nome": "nome da testemunha 2", "testemunha2_cpf": "CPF da testemunha 2"}
_DE_CRIANCA = re.compile(r"\b(?:menor|crianca|filh[oa])\b")


class ModeloDoCaso(BaseModel):
    id_modelo: str = Field(min_length=1, max_length=400)       # TramitaSign: um ou mais documentos ("301,302")
    mapeamento: list[dict[str, Any]] = Field(default_factory=list)      # só o que o servidor não reconheceu sozinho


class Testemunha(BaseModel):
    nome: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=200)
    cpf: str = Field(default="", max_length=20)
    id_usuario: str = Field(default="", max_length=100)


class Contratos(BaseModel):
    casos: dict[Uso, ModeloDoCaso]
    testemunhas: list[Testemunha] = Field(default_factory=list, max_length=2)
    id_usuario: str = Field(default="", max_length=100)


async def _produto_de_bpc(repo: Any, ctx: Contexto, id_ativado: str) -> tuple[dict[str, Any], bool]:
    produto = await _produto_ativado(repo, ctx.escritorio(), id_ativado)
    if not liberada(ctx.escritorio()):
        return produto, False
    linha = await repo.pool.fetchrow(
        """select b.slug, b.nome, a.config from agentesia_produtos_ativados p
             left join agentesia_biblioteca_produtos b on b.id = p.id_produto_biblioteca
             left join agentesia_agentes a on a.id = p.id_agente where p.id = $1::uuid""", produto["id"])
    if linha["slug"]:
        return produto, contrato_por_caso({"catalogo": {"slug": linha["slug"], "nome": linha["nome"]}})
    config = linha["config"]
    return produto, contrato_por_caso(assinador._json(config)) if config else False


# Dono, 28/12: por enquanto só nestas contas; as outras seguem na tela de um contrato só. None = todas as contas de BPC.
LIBERADAS: frozenset[str] | None = frozenset({"7db61663-774d-4e15-8aa5-69833861b8ba"})      # Frederico Matos


def liberada(id_escritorio: Any) -> bool:
    return LIBERADAS is None or str(id_escritorio) in LIBERADAS


async def _cliente(repo: Any, ctx: Contexto, provedor: str) -> Any:
    if provedor == "tramitasign":
        return (await rtramita._do_escritorio(repo, ctx.escritorio()))[0]
    return await _zapsign_do_escritorio(repo, ctx.escritorio())


def _explicar(erro: ErroZapSign, provedor: str) -> str:
    return rtramita._explicar(erro) if provedor == "tramitasign" else \
        f"A ZapSign respondeu com erro ({erro.motivo}). Tente de novo em alguns minutos."


async def _campos(c: Any, provedor: str, id_modelo: str, uso: str, varios: bool) -> dict[str, Any]:
    """O que o modelo pede: variaveis (ligadas aqui, vão no mapeamento) e do_cliente (o TramitaSign tira do cadastro)."""
    if provedor == "tramitasign":
        lido = await c.campos_dos_modelos(id_modelo)
        livres, cliente, erros = lido["livres"], lido["do_cliente"], lido["erros"]
    else:
        livres = [{"nome": v, "rotulo": v.strip(), "tipo": "text", "opcoes": []} for v in await c.variaveis_do_modelo(id_modelo)]
        cliente, erros = [], []

    def ligar(texto: str) -> str | None:
        return cdados.campo_da_variavel_do_caso(texto, uso) if varios else cdados.campo_da_variavel(texto)
    for v in livres:
        v["campo"] = ligar(v["nome"]) or ligar(v["rotulo"])
    return {"livres": livres, "do_cliente": cliente, "erros": erros}


@api.get("/{provedor}/{id_ativado}")
async def ler(provedor: Provedor, id_ativado: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """aplica=False: o produto não é de BPC e segue na tela de um contrato só."""
    repo = _repo(pedido)
    produto, bpc = await _produto_de_bpc(repo, ctx, id_ativado)
    if not bpc:
        return {"aplica": False}
    config = (await repo.integracao(ctx.escritorio(), provedor) or {}).get("config") or {}
    proprio = cmodelos.modelo_do_produto(config.get("modelos"), produto["id"], produto["id_agente"])
    padrao = cmodelos.padrao(config.get("modelos"))
    c = await _cliente(repo, ctx, provedor)
    try:
        modelos, pessoas = await asyncio.gather(c.modelos(), c.usuarios()) if provedor == "tramitasign" else (await c.modelos(), [])
    except ErroZapSign as erro:
        raise HTTPException(502, _explicar(erro, provedor)) from erro
    casos = {uso: {"id_modelo": m["id_modelo"], "nome": m.get("nome") or "", "mapeamento": m.get("mapeamento") or []}
             for uso, m in cmodelos.casos_do_item(proprio).items()}
    return {"aplica": True, "modelos": modelos, "pessoas": pessoas, "id_usuario": config.get("id_usuario"), "casos": casos,
            "padrao": None if proprio else (padrao or {}).get("nome"),
            "testemunhas": [{k: str(t.get(k) or "") for k in ("nome", "email", "cpf", "id_usuario")}
                            for t in config.get("testemunhas") or [] if isinstance(t, dict)]}


@api.get("/{provedor}/{id_ativado}/conferir")
async def conferir(provedor: Provedor, id_ativado: str, id_modelo: str, uso: Uso, pedido: Request,
                   ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """O modelo serve para este caso? Quantos dados a IA preenche, o que falta nele e o que sai em branco."""
    repo = _repo(pedido)
    await _produto_ativado(repo, ctx.escritorio(), id_ativado)
    try:
        lido = await _campos(await _cliente(repo, ctx, provedor), provedor, id_modelo, uso, True)
    except ErroZapSign as erro:
        raise HTTPException(502, _explicar(erro, provedor)) from erro
    todos = [*lido["livres"], *lido["do_cliente"]]
    tem = {v["campo"] for v in todos if v["campo"]}
    tramita = provedor == "tramitasign"
    return {
        "preenche": sum(1 for v in todos if v["campo"]),
        "faltam": [nome for campo, nome in _PRECISA[uso].items() if campo not in tem],
        "em_branco": [v["rotulo"] for v in (lido["do_cliente"] if tramita else todos) if not v["campo"]],
        "de_crianca": uso != "crianca" and any(_DE_CRIANCA.search(cdados._chave_variavel(v["nome"])) for v in todos),
        "cpf_das_testemunhas": bool(tem & {"testemunha1_cpf", "testemunha2_cpf"}),
        "erros": lido["erros"],
        # No TramitaSign campo livre vazio trava o contrato: o que não foi reconhecido o escritório diz de onde vem.
        "perguntar": [v for v in lido["livres"] if not v["campo"]] if tramita else [],
        "campos": {**{k: cdados.PEDIR.get(k, k) for k in cdados.CAMPOS}, **(_NOMES_DOS_CAMPOS if uso == "a_rogo" else {}),
                   "@data_geracao": "data da geração"} if tramita else {},
    }


async def _modelo(c: Any, provedor: str, uso: str, escolhido: ModeloDoCaso, varios: bool, nomes: dict[str, str]) -> dict[str, Any]:
    onde = f"Em \"{escolha.NOMES[uso]}\": "
    ids = list(dict.fromkeys(i.strip() for i in escolhido.id_modelo.split(",") if i.strip())) if provedor == "tramitasign" \
        else [escolhido.id_modelo.strip()]
    if not ids or any(i not in nomes for i in ids):
        raise HTTPException(400, onde + "este modelo não está mais na sua conta. Escolha outro.")
    lido = await _campos(c, provedor, ",".join(ids), uso, varios)
    if lido["erros"]:
        raise HTTPException(400, onde + "corrija o modelo no TramitaSign antes: " + "; ".join(lido["erros"])[:300])
    da_tela = {str(m.get("variavel") or ""): m for m in escolhido.mapeamento}
    mapeamento, sem = [], []
    for v in lido["livres"]:
        dito = da_tela.get(v["nome"]) or {}
        campo = v["campo"] or str(dito.get("campo") or "")
        valor = str(dito.get("valor") or "").strip()
        if not campo or (campo == "@fixo" and (not valor or (v["opcoes"] and valor not in v["opcoes"]))):
            sem.append(v["rotulo"])
        else:
            mapeamento.append({"variavel": v["nome"], "campo": campo, **({"valor": valor} if campo == "@fixo" else {})})
    if sem and provedor == "tramitasign":
        raise HTTPException(400, onde + "falta dizer de onde vem " + ", ".join(sem) + ".")
    pedidos = {m["campo"] for m in mapeamento} | {v["campo"] for v in lido["do_cliente"] if v["campo"]}
    if not pedidos - {"@fixo", "@data_geracao"}:
        raise HTTPException(400, onde + "não achamos nenhum campo do cliente neste modelo. Confira se as chaves estão escritas nele.")
    # Com um contrato só na ZapSign, o que a IA exige continua o de sempre.
    exige = provedor == "tramitasign" or varios
    obrigatorios = [*cdados.OBRIGATORIOS_PADRAO, *(sorted(pedidos - rtramita._NAO_OBRIGA) if exige else [])]
    return _normalizar_modelos([{"id_modelo": ",".join(ids), "nome": " + ".join(nomes[i] for i in ids), "mapeamento": mapeamento,
                                 "obrigatorios": list(dict.fromkeys(obrigatorios))}])[0]


def _testemunhas(dados: Contratos, provedor: str, pessoas: list[dict[str, str]], pede_cpf: bool) -> list[dict[str, str]]:
    limpas = []
    for t in dados.testemunhas:
        cpf = cdados.formatar_cpf(t.cpf) if t.cpf.strip() else ""
        if cpf is None:
            raise HTTPException(400, "Confira o CPF das testemunhas: os números não batem.")
        if provedor == "tramitasign":
            quem = next((p for p in pessoas if p["id"] == t.id_usuario), None)
            if quem:
                limpas.append({"id_usuario": quem["id"], "nome": quem["nome"], "cpf": cpf})
        elif len(t.nome.split()) > 1 and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", t.email.strip()):
            limpas.append({"nome": t.nome.strip(), "email": t.email.strip().lower(), "cpf": cpf})
    if len({x.get("id_usuario") or x.get("email") for x in limpas}) < 2:
        raise HTTPException(400, "O contrato a rogo precisa de duas testemunhas diferentes do escritório"
                                 + ("." if provedor == "tramitasign" else ", com nome completo e e-mail."))
    if pede_cpf and not all(x["cpf"] for x in limpas):
        raise HTTPException(400, "O modelo a rogo mostra o CPF das testemunhas. Preencha o das duas.")
    return [{k: v for k, v in x.items() if v} for x in limpas]


@api.put("/{provedor}/{id_ativado}")
async def salvar(provedor: Provedor, id_ativado: str, dados: Contratos, pedido: Request,
                 ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    repo = _repo(pedido)
    produto, bpc = await _produto_de_bpc(repo, ctx, id_ativado)
    if not bpc:
        raise HTTPException(409, "Só os produtos de BPC têm um contrato para cada caso.")
    if not dados.casos:
        raise HTTPException(400, "Escolha pelo menos um contrato.")
    # O mesmo modelo em todos os campos é um contrato só.
    escolhidos: dict[str, ModeloDoCaso] = {uso: dados.casos[uso] for uso in cmodelos.USOS if uso in dados.casos}   # type: ignore[index]
    varios = len({m.id_modelo for m in escolhidos.values()}) > 1
    if not varios:
        escolhidos = dict([next(iter(escolhidos.items()))])
    c = await _cliente(repo, ctx, provedor)
    try:
        lista, pessoas = await asyncio.gather(c.modelos(), c.usuarios()) if provedor == "tramitasign" else (await c.modelos(), [])
        nomes = {str(m["id"]): m["nome"] for m in lista}
        prontos = dict(zip(escolhidos, await asyncio.gather(*(_modelo(c, provedor, u, m, varios, nomes) for u, m in escolhidos.items()))))
    except ErroZapSign as erro:
        raise HTTPException(502, _explicar(erro, provedor)) from erro
    if provedor == "tramitasign" and not any(p["id"] == dados.id_usuario for p in pessoas):
        raise HTTPException(400, "Escolha o responsável pelos contratos (uma pessoa da sua conta do TramitaSign).")
    pede_cpf = any(m["campo"] in ("testemunha1_cpf", "testemunha2_cpf") for m in (prontos.get("a_rogo") or {}).get("mapeamento") or [])
    testemunhas = _testemunhas(dados, provedor, pessoas, pede_cpf) if varios and "a_rogo" in prontos else None

    async def reler(conexao: Any) -> None:                    # a ativação pode ter criado o agente com a tela aberta
        linha = await conexao.fetchrow("select id_agente from agentesia_produtos_ativados where id = $1::uuid", produto["id"])
        if not linha:
            raise HTTPException(404, "Produto não encontrado.")
        produto["id_agente"] = str(linha["id_agente"]) if linha["id_agente"] else None

    def mudar(atual: dict[str, Any]) -> dict[str, Any]:
        antes = cmodelos.modelo_do_produto(atual.get("modelos"), produto["id"], produto["id_agente"])
        if not varios and antes and not antes.get("casos") and antes["id_modelo"] == next(iter(prontos.values()))["id_modelo"]:
            item = {**antes, "uso": next(iter(prontos))}      # o mesmo contrato de antes: as ligações feitas à mão ficam
        else:
            item = cmodelos.item_dos_casos(prontos, antes)
        novo = {**atual, "modelos": cmodelos.salvar_do_produto(atual.get("modelos"), item, produto["id"], produto["id_agente"])}
        if testemunhas is not None:
            novo["testemunhas"] = testemunhas
        if provedor == "tramitasign":
            novo["id_usuario"] = dados.id_usuario
        return novo

    antes, integracao = await _mudar_config_zapsign(repo, ctx.escritorio(), mudar, ao_travar=reler, tipo=provedor)
    if produto["id_agente"] and integracao.get("situacao") == "ok":
        from app.gestao.produtos import contrato_do_agente
        await contrato_do_agente(repo.pool, produto["id_agente"], True)
    resumo = ", ".join(f"{escolha.NOMES[u]}: {m['nome']}" for u, m in prontos.items())
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_integracoes",
                                   id_registro=integracao["id"], acao="alterou",
                                   resumo=f"Contratos ({assinador.NOMES[provedor]}) do produto {produto['nome']}. {resumo}"[:500],
                                   antes={"modelos": antes.get("modelos")}, depois={"modelos": integracao["config"].get("modelos")})
    aviso = faltam = None
    if provedor == "tramitasign":
        faltam = await rtramita._ligar_ao_salvar(repo, ctx)
        aviso = await rtramita._ligar_aviso(repo, ctx, c)
    nome = " · ".join(m["nome"] for m in prontos.values())
    return {"nome": nome, "varios": varios, "aviso_de_assinatura": aviso, "nao_trocou": faltam}
