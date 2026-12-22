"""Catálogo de produtos, ativação, números e biblioteca de mídia (contrato em docs/API_PRODUTOS.md).

Mesmo desenho do agents-lawchat-main: o produto do catálogo é a equipe de agentes do funil; o escritório
ativa e vira um agente aqui (produto 'catalogo'), com uma etapa por papel e o prompt de cada uma.
As linhas voltam com os nomes de coluna das tabelas de lá, mais created_at/updated_at e id_conta.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import re
import secrets
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import armazenamento
from app.banco.postgres import MARCO_MEMORIA_ZERADA
from app.banco.tipos import MOTIVO_ARQUIVADO
from app.cerebro import catalogo as catalogo_motor
from app import cobranca
from app.gestao import log_plataforma
from app.gestao.cache_curto import CacheCurto, limpar_todos
from app.gestao.rotas import ADMIN, GESTAO, TODOS, Contexto, _repo
from app.gestao.log_plataforma import registrado

api = APIRouter(prefix="/api")

PAPEIS = ("sdr", "periododegraca", "closer", "contratos", "assinatura", "desqualificado")
NOMES_PAPEL = {"sdr": "SDR", "periododegraca": "Período de Graça", "closer": "Closer", "contratos": "Contratos",
               "assinatura": "Assinatura", "desqualificado": "Desqualificado"}
DESCRICOES_PAPEL = {"sdr": "Recebe, qualifica e agenda o lead", "periododegraca": "Confere a qualidade de segurado",
                    "closer": "Apresenta a solução e quebra objeções", "contratos": "Gera e personaliza o contrato",
                    "assinatura": "Conduz o cliente até a assinatura", "desqualificado": "Encerra com educação leads não viáveis"}
# Para onde cada agente pode passar o lead (como no sistema de referência; desqualificar vale sempre). Contratos não
# passa para Assinatura: quem põe o lead lá é a geração do contrato (o link já existe), como o fluxo 06 do n8n.
DESTINOS = {"sdr": ["periododegraca", "closer", "desqualificado"], "periododegraca": ["closer", "desqualificado"],
            "closer": ["contratos", "desqualificado"], "contratos": ["desqualificado"],
            "assinatura": [], "desqualificado": []}

JSONB = {"exemplos", "etiquetas", "config_modelo", "casos_de_uso", "faq", "objecoes", "padrao_followup", "blocos_prompt",
         "regras_handoff", "canais", "conhecimento", "integracoes", "rascunho", "tags", "biblioteca", "config"}


def _linha(registro: asyncpg.Record | dict | None) -> dict[str, Any] | None:
    if registro is None:
        return None
    saida: dict[str, Any] = {}
    for chave, valor in dict(registro).items():
        if chave in JSONB and isinstance(valor, str):
            try:
                valor = json.loads(valor)
            except json.JSONDecodeError:
                pass
        if hasattr(valor, "isoformat"):
            valor = valor.isoformat()
        elif valor is not None and type(valor).__name__ in ("UUID", "Decimal"):
            valor = str(valor) if type(valor).__name__ == "UUID" else float(valor)
        saida[chave] = valor
    if "criado_em" in saida:
        saida.setdefault("created_at", saida["criado_em"])
    if "atualizado_em" in saida:
        saida.setdefault("updated_at", saida["atualizado_em"])
    if "id_escritorio" in saida:
        saida.setdefault("id_conta", saida["id_escritorio"])
    return saida


def _linhas(registros: list) -> list[dict[str, Any]]:
    return [_linha(r) for r in registros]  # type: ignore[misc]


def _j(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, default=str)


def _pool(pedido: Request) -> asyncpg.Pool:
    return _repo(pedido).pool


def slugificar(texto: str) -> str:
    sem = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", sem).strip("-")[:60] or "produto"


# ============================================================================ catálogo
@api.get("/biblioteca/produtos")
async def listar_produtos(pedido: Request, todos: bool = False, ctx: Contexto = Depends(TODOS)) -> list[dict[str, Any]]:
    situacoes = ["publicado", "em_breve"] + (["rascunho"] if todos and ctx.admin else [])
    if todos and ctx.admin:
        # A tela Admin › Produtos (que muda o catálogo) lê sempre do banco: depois de trocar o status ou salvar um prompt
        # a lista não pode voltar ao estado anterior por uma cópia guardada.
        return await _listar_produtos(pedido, situacoes)
    # O catálogo é o mesmo para todos os escritórios e só muda pela LawChat: 60 s (escrita no painel apaga a cópia).
    return await _CACHE_CATALOGO.obter((id(pedido.app), tuple(situacoes)), lambda: _listar_produtos(pedido, situacoes))


_CACHE_CATALOGO = CacheCurto(60)


async def _listar_produtos(pedido: Request, situacoes: list[str]) -> list[dict[str, Any]]:
    return _linhas(await _pool(pedido).fetch(
        # n_agentes: papéis do núcleo (o período de graça é ramo opcional e não entra na contagem, como no painel).
        """select p.*, (select count(*) from agentesia_biblioteca_agentes a where a.id_produto_biblioteca = p.id
                          and a.papel in ('sdr', 'closer', 'contratos', 'assinatura', 'desqualificado'))::int as n_agentes
           from agentesia_biblioteca_produtos p where p.status = any($1::text[]) order by p.nome""", situacoes))


async def _produto(pool: asyncpg.Pool, chave: str, ctx: Contexto) -> dict[str, Any]:
    por_id = re.fullmatch(r"[0-9a-fA-F-]{36}", chave)
    linha = await pool.fetchrow(
        f"select * from agentesia_biblioteca_produtos where {'id = $1::uuid' if por_id else 'slug = $1'}", chave)
    if not linha or (linha["status"] == "rascunho" and not ctx.admin):
        raise HTTPException(404, "Produto não encontrado.")
    return _linha(linha)  # type: ignore[return-value]


@api.get("/biblioteca/produtos/{chave}")
async def ver_produto(chave: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> dict[str, Any]:
    return await _produto(_pool(pedido), chave, ctx)


@api.get("/biblioteca/produtos/{id_produto}/agentes")
async def agentes_do_produto(id_produto: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> list[dict[str, Any]]:
    produto = await _produto(_pool(pedido), id_produto, ctx)      # aceita id ou slug
    return _linhas(await _pool(pedido).fetch(
        "select * from agentesia_biblioteca_agentes where id_produto_biblioteca = $1::uuid order by ordem", produto["id"]))


@api.get("/biblioteca/produtos/{id_produto}/documentos")
async def documentos_do_produto(id_produto: str, pedido: Request, ctx: Contexto = Depends(TODOS)) -> list[dict[str, Any]]:
    produto = await _produto(_pool(pedido), id_produto, ctx)      # aceita id ou slug
    return _linhas(await _pool(pedido).fetch(
        """select id, nome, tipo, formato, tamanho_bytes, caracteres, ordem, criado_em, left(texto, 300) as previa
           from agentesia_documentos where id_produto_biblioteca = $1::uuid and ativo order by ordem, criado_em""", produto["id"]))


@api.get("/biblioteca/frases-troca")
async def frases_troca(pedido: Request, id_produto: str | None = None, ctx: Contexto = Depends(TODOS)) -> list[dict[str, Any]]:
    return _linhas(await _pool(pedido).fetch(
        """select * from agentesia_frases_troca
           where id_produto_biblioteca is null or ($1::uuid is not null and id_produto_biblioteca = $1::uuid)
           order by ordem, etapa_destino""", id_produto))


# ============================================================================ admin do catálogo
CAMPOS_PRODUTO = {
    "slug", "nome", "categoria", "icone", "capa_gradiente", "capa_imagem_url", "descricao_curta", "descricao_longa",
    "etiquetas", "modelo_recomendado", "config_modelo", "mensagem_boas_vindas", "casos_de_uso", "plano_minimo",
    "status", "versao", "faq", "objecoes", "regras_markdown", "dados_escritorio", "modo_midia", "id_produto_base",
    "oferece_periodo_graca", "padrao_followup", "mensagem_despedida", "mensagem_fallback", "mensagem_fora_horario",
    "idioma", "blocos_prompt", "exemplos",
}
CAMPOS_AGENTE = {"papel", "nome_exibicao", "descricao", "icone", "ordem", "blocos_prompt", "texto_prompt",
                 "mensagem_boas_vindas", "mensagem_despedida", "mensagem_fallback", "modelo_recomendado",
                 "config_modelo", "regras_handoff"}


def _sql_campos(dados: dict[str, Any], permitidos: set[str], inicio: int = 1) -> tuple[list[str], list[Any]]:
    nomes, valores = [], []
    for nome, valor in dados.items():
        if nome not in permitidos:
            continue
        nomes.append(nome)
        valores.append(_j(valor) if nome in JSONB else valor)
    return nomes, valores


def _cast(nome: str) -> str:
    return "::jsonb" if nome in JSONB else ("::uuid" if nome.startswith("id_") else "")


def _resumo_produto(_a: dict[str, Any], r: Any) -> dict[str, Any]:
    r = r if isinstance(r, dict) else {}
    return {k: r.get(k) for k in ("id", "slug", "nome", "status", "categoria") if k in r}


def _status_catalogo(a: dict[str, Any]) -> str | None:
    status = (a.get("dados") or {}).get("status")
    return {"publicado": "catalogo.publicado", "rascunho": "catalogo.despublicado",
            "em_breve": "catalogo.despublicado"}.get(status) if isinstance(status, str) else None


ROTULO_STATUS_CATALOGO = {"publicado": "Produto do catálogo publicado", "rascunho": "Produto do catálogo tirado de publicação (rascunho)",
                          "em_breve": "Produto do catálogo tirado de publicação (em breve)"}


@api.post("/admin/biblioteca/produtos")
@registrado("catalogo.produto_criado", "Produto do catálogo criado",
            referencia=lambda a: (a.get("dados") or {}).get("nome"),
            payload=lambda a: {k: v for k, v in (a.get("dados") or {}).items() if k in ("nome", "slug", "status", "categoria")},
            resultado=_resumo_produto, escritorio=None)
async def criar_produto(dados: dict[str, Any], pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    if not str(dados.get("nome") or "").strip():
        raise HTTPException(400, "O produto precisa de um nome.")
    dados = {**dados, "slug": slugificar(dados.get("slug") or dados["nome"])}
    nomes, valores = _sql_campos(dados, CAMPOS_PRODUTO)
    marcas = ", ".join(f"${i + 1}{_cast(n)}" for i, n in enumerate(nomes))
    try:
        linha = await _pool(pedido).fetchrow(
            f"insert into agentesia_biblioteca_produtos ({', '.join(nomes)}, criado_por) values ({marcas}, ${len(nomes) + 1}::uuid) returning *",
            *valores, ctx.id_usuario)
    except asyncpg.UniqueViolationError as erro:
        raise HTTPException(409, "Já existe um produto com esse endereço (slug).") from erro
    return _linha(linha)  # type: ignore[return-value]


@api.patch("/admin/biblioteca/produtos/{id_produto}")
@registrado(_status_catalogo, lambda a: ROTULO_STATUS_CATALOGO.get((a.get("dados") or {}).get("status"), "Produto do catálogo"),
            referencia=lambda a: a["id_produto"], payload=lambda a: {"status": (a.get("dados") or {}).get("status")},
            resultado=_resumo_produto, escritorio=None)
async def alterar_produto(id_produto: str, dados: dict[str, Any], pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    if "slug" in dados:
        dados["slug"] = slugificar(dados["slug"])
    if dados.get("status") not in (None, "rascunho", "em_breve", "publicado"):
        raise HTTPException(400, "Situação inválida.")
    if "config_modelo" in dados:
        dados["config_modelo"] = await _config_modelo_juntado(_pool(pedido), id_produto, dados["config_modelo"])
    nomes, valores = _sql_campos(dados, CAMPOS_PRODUTO)
    if not nomes:
        return await _produto(_pool(pedido), id_produto, ctx)
    sets = ", ".join(f"{n} = ${i + 2}{_cast(n)}" for i, n in enumerate(nomes))
    try:
        linha = await _pool(pedido).fetchrow(
            f"update agentesia_biblioteca_produtos set {sets} where id = $1::uuid returning *", id_produto, *valores)
    except asyncpg.UniqueViolationError as erro:
        raise HTTPException(409, "Já existe um produto com esse endereço (slug).") from erro
    if not linha:
        raise HTTPException(404, "Produto não encontrado.")
    limpar_todos()          # não depende só do middleware: o catálogo dos escritórios reflete o status na hora
    return _linha(linha)  # type: ignore[return-value]


async def _config_modelo_juntado(pool: asyncpg.Pool, id_produto: str, novo: Any) -> dict[str, Any]:
    """config_modelo do PATCH por cima do que está salvo (merge raso: as chaves que não vierem ficam). As regras do
    sistema (aba "Regras do sistema") são conferidas: bloco conhecido, placeholders obrigatórios mantidos."""
    if novo is not None and not isinstance(novo, dict):
        raise HTTPException(400, "config_modelo precisa ser um objeto.")
    salvo = await pool.fetchval("select config_modelo from agentesia_biblioteca_produtos where id = $1::uuid", id_produto)
    salvo = json.loads(salvo) if isinstance(salvo, str) else dict(salvo or {})
    juntado = {**salvo, **(novo or {})}
    if "regras_sistema" in (novo or {}):
        limpo, erros = catalogo_motor.limpar_regras_sistema(novo["regras_sistema"])
        if erros:
            raise HTTPException(400, " ".join(erros))
        juntado["regras_sistema"] = limpo
    return juntado


@api.get("/admin/biblioteca/regras-sistema")
async def regras_do_sistema(ctx: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    """Os blocos de texto que o motor põe no prompt (aba "Regras do sistema"), com o padrão do código."""
    return catalogo_motor.blocos_do_sistema()



def modelo_da_etapa(codigo: str, modelo: str) -> str:
    """Modelo gravado na etapa ao salvar o agente: o do agente, em toda etapa, sempre o Luna (dono, 21/12). Tela antiga
    que ainda mande outro modelo também grava o Luna."""
    from app.modelo import modelo_em_uso
    return modelo_em_uso(modelo)

class PreviaSistema(BaseModel):
    papel: str = "sdr"
    # As regras da aba como estão na tela (ainda sem salvar). None = as salvas no produto.
    regras_sistema: dict[str, Any] | None = None


@api.get("/admin/biblioteca/produtos/{id_produto}/previa-sistema")
async def previa_sistema(id_produto: str, pedido: Request, papel: str = "sdr", ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    return await _previa_sistema(_pool(pedido), ctx, id_produto, PreviaSistema(papel=papel))


@api.post("/admin/biblioteca/produtos/{id_produto}/previa-sistema")
async def previa_sistema_com_edicao(id_produto: str, dados: PreviaSistema, pedido: Request,
                                    ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    return await _previa_sistema(_pool(pedido), ctx, id_produto, dados)


async def _previa_sistema(pool: asyncpg.Pool, ctx: Contexto, id_produto: str, dados: PreviaSistema) -> dict[str, Any]:
    """O prompt de sistema completo que a IA do papel recebe, montado pela função real do turno, com o roteiro, o
    conteúdo e as frases de troca SALVOS do produto e as variáveis {{ }} sem valor."""
    if dados.papel not in PAPEIS:
        raise HTTPException(400, "Etapa inválida.")
    produto = await _produto(pool, id_produto, ctx)
    agentes = _linhas(await pool.fetch(
        "select papel, nome_exibicao, texto_prompt from agentesia_biblioteca_agentes where id_produto_biblioteca = $1::uuid "
        "order by ordem", produto["id"]))
    frases = await pool.fetch(
        """select etapa_destino, frase from agentesia_frases_troca
           where id_produto_biblioteca is null or id_produto_biblioteca = $1::uuid
           order by (id_produto_biblioteca is null), ordem""", produto["id"])
    entrada: dict[str, str] = {}
    for f in frases:
        entrada.setdefault(f["etapa_destino"], f["frase"])
    papeis_do_produto = [a["papel"] for a in agentes if a["papel"] in PAPEIS]
    if dados.papel not in papeis_do_produto:
        papeis_do_produto.append(dados.papel)
    papeis = {p: {"nome": NOMES_PAPEL.get(p, p), "mensagem_troca": entrada.get(p),
                  "destinos": [d for d in DESTINOS.get(p, []) if d in papeis_do_produto]} for p in papeis_do_produto}
    if dados.regras_sistema is not None:
        regras_sistema, erros = catalogo_motor.limpar_regras_sistema(dados.regras_sistema)
        if erros:
            raise HTTPException(400, " ".join(erros))
    else:
        regras_sistema = _regras_sistema_do_produto(produto)
    config = {"catalogo": {"slug": produto.get("slug"), "nome": produto.get("nome"), "papeis": papeis,
                           "regras": produto.get("regras_markdown"), "regras_sistema": regras_sistema},
              "funcoes": {"contrato_zapsign": True, "buscar_cep": True}}
    conhecimento = {
        "faq": [{"pergunta": f.get("pergunta") or f.get("q") or "", "resposta": f.get("resposta") or f.get("a") or ""}
                for f in produto.get("faq") or []],
        "objecoes": [{"objecao": o.get("titulo") or o.get("gatilho") or o.get("objecao") or "", "resposta": o.get("resposta") or ""}
                     for o in produto.get("objecoes") or []],
        "dados_escritorio": produto.get("dados_escritorio") or "",
        "honorarios": _honorarios_texto(Ativar(), produto),
    }
    roteiro = next((a.get("texto_prompt") or "" for a in agentes if a["papel"] == dados.papel), "")
    sistema = catalogo_motor.previa_do_sistema(config, dados.papel, roteiro, conhecimento)
    return {"papel": dados.papel, "nome": NOMES_PAPEL.get(dados.papel, dados.papel), "sistema": sistema,
            "caracteres": len(sistema), "editados": sorted(regras_sistema)}


def _regras_sistema_do_produto(produto: dict[str, Any]) -> dict[str, str]:
    """config_modelo.regras_sistema do produto da biblioteca, só com o que passa na conferência (o resto vale o padrão)."""
    config_modelo = produto.get("config_modelo")
    if isinstance(config_modelo, str):
        try:
            config_modelo = json.loads(config_modelo)
        except json.JSONDecodeError:
            config_modelo = {}
    bruto = (config_modelo or {}).get("regras_sistema") if isinstance(config_modelo, dict) else None
    if not isinstance(bruto, dict):
        return {}
    # Bloco a bloco: um texto que não passa (placeholder tirado no banco) cai no padrão sem derrubar os outros.
    limpo: dict[str, str] = {}
    for chave, texto in bruto.items():
        aceito, erros = catalogo_motor.limpar_regras_sistema({chave: texto})
        if not erros:
            limpo.update(aceito)
    return limpo


@api.delete("/admin/biblioteca/produtos/{id_produto}")
@registrado("catalogo.produto_excluido", "Produto do catálogo excluído", referencia=lambda a: a["id_produto"],
            escritorio=None)
async def apagar_produto(id_produto: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    feito = await _pool(pedido).fetchval("delete from agentesia_biblioteca_produtos where id = $1::uuid returning true", id_produto)
    if not feito:
        raise HTTPException(404, "Produto não encontrado.")
    return {"ok": True}


@api.post("/admin/biblioteca/produtos/{id_produto}/duplicar")
async def duplicar_produto(id_produto: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    pool = _pool(pedido)
    original = await _produto(pool, id_produto, ctx)
    copia = {k: v for k, v in original.items() if k in CAMPOS_PRODUTO}
    copia.update(nome=original["nome"] + " (cópia)", slug=f"{original['slug']}-copia-{secrets.token_hex(2)}", status="rascunho")
    nova = await criar_produto(copia, pedido, ctx)
    agentes = await pool.fetch("select * from agentesia_biblioteca_agentes where id_produto_biblioteca = $1::uuid", id_produto)
    await _gravar_agentes(pool, nova["id"], [{k: v for k, v in (_linha(a) or {}).items() if k in CAMPOS_AGENTE} for a in agentes])
    return nova


class ProdutoPadrao(BaseModel):
    nome: str = Field(min_length=2)
    area_juridica: str | None = None
    categoria: str = "Previdenciário"
    descricao: str = ""


def _prompt_padrao(papel: str, nome: str, area: str) -> str:
    objetivo = {
        "sdr": f"Receber o lead, entender o caso e qualificar para {nome}. Quando o caso se encaixar, passe para o Comercial com @Comercial; se não se encaixar, @Desqualificado.",
        "periododegraca": "Conferir a qualidade de segurado do lead (último vínculo e contribuições) antes da proposta.",
        "closer": "Apresentar como o escritório pode ajudar, explicar os honorários e quebrar objeções com calma. Com o aceite, passe para @Coleta de Dados.",
        "contratos": "Pedir os dados do contrato (nome completo, CPF, endereço com CEP), mostrar o resumo e, com a confirmação, gerar o contrato com @ZapSign.",
        "assinatura": "Acompanhar a assinatura do contrato: tirar dúvidas de como assinar e confirmar quando estiver assinado.",
        "desqualificado": "Encerrar com educação, explicando de forma simples por que o escritório não pode seguir com o caso.",
    }[papel]
    return (f"# 1. CONTEXTO\n\n{{{{NOME AGENTE}}}} atende pelo escritório {{{{NOME ESCRITORIO}}}} ({area or 'advocacia'}).\n\n"
            f"# 2. OBJETIVO | FUNÇÃO\n\n{objetivo}\n\n# 3. COMO FALAR\n\n- Frases curtas, sem juridiquês.\n- Uma pergunta por vez.\n")


@api.post("/admin/biblioteca/produtos/padrao")
async def criar_produto_padrao(dados: ProdutoPadrao, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    produto = await criar_produto({"nome": dados.nome.strip(), "categoria": dados.categoria, "descricao_curta": dados.descricao,
                                   "status": "rascunho"}, pedido, ctx)
    agentes = [{"papel": p, "nome_exibicao": NOMES_PAPEL[p], "descricao": DESCRICOES_PAPEL[p], "ordem": i,
                "blocos_prompt": [{"id": "freeform", "type": "freeform", "icon": "📝", "label": "Prompt",
                                   "content": _prompt_padrao(p, dados.nome, dados.area_juridica or "")},
                                  {"id": "handoff_trigger", "type": "handoff_trigger", "icon": "🔀", "label": "Gatilho de transferência", "content": ""}]}
               for i, p in enumerate(p for p in PAPEIS if p != "periododegraca")]
    await _gravar_agentes(_pool(pedido), produto["id"], agentes)
    return produto


async def _gravar_agentes(pool: asyncpg.Pool, id_produto: str, agentes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    papeis = []
    async with pool.acquire() as conexao, conexao.transaction():
        for i, agente in enumerate(agentes):
            papel = agente.get("papel")
            if papel not in PAPEIS:
                raise HTTPException(400, f"Papel inválido: {papel}")
            papeis.append(papel)
            dados = {"nome_exibicao": NOMES_PAPEL[papel], "ordem": i, **agente}
            nomes, valores = _sql_campos(dados, CAMPOS_AGENTE - {"papel"})
            colunas = ", ".join(nomes)
            marcas = ", ".join(f"${j + 3}{_cast(n)}" for j, n in enumerate(nomes))
            atualiza = ", ".join(f"{n} = excluded.{n}" for n in nomes)
            await conexao.execute(
                f"""insert into agentesia_biblioteca_agentes (id_produto_biblioteca, papel, {colunas}) values ($1::uuid, $2, {marcas})
                    on conflict (id_produto_biblioteca, papel) do update set {atualiza}""", id_produto, papel, *valores)
        await conexao.execute("delete from agentesia_biblioteca_agentes where id_produto_biblioteca = $1::uuid and not (papel = any($2::text[]))",
                              id_produto, papeis)
        await conexao.execute("update agentesia_biblioteca_produtos set atualizado_em = now() where id = $1::uuid", id_produto)
    limpar_todos()
    return _linhas(await pool.fetch("select * from agentesia_biblioteca_agentes where id_produto_biblioteca = $1::uuid order by ordem", id_produto))


@api.put("/admin/biblioteca/produtos/{id_produto}/agentes")
async def salvar_agentes_do_produto(id_produto: str, agentes: list[dict[str, Any]], pedido: Request,
                                    ctx: Contexto = Depends(ADMIN)) -> list[dict[str, Any]]:
    await _produto(_pool(pedido), id_produto, ctx)
    return await _gravar_agentes(_pool(pedido), id_produto, agentes)


class Frase(BaseModel):
    id: str | None = None
    id_produto_biblioteca: str | None = None
    etapa_destino: str
    nome: str
    frase: str
    descricao: str | None = None
    ordem: int = 0


@api.put("/admin/biblioteca/frases-troca")
async def salvar_frase(dados: Frase, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    frase = dados.frase.strip()
    if not 8 <= len(frase) <= 400 or "\n" in frase or re.search(r'[@{}"\\\[\]]', frase):
        raise HTTPException(400, "A frase precisa ter de 8 a 400 caracteres, numa linha só, sem @ { } \" \\ [ ].")
    pool = _pool(pedido)
    anterior = await pool.fetchval("select frase from agentesia_frases_troca where id = $1::uuid", dados.id) if dados.id else None
    linha = await pool.fetchrow(
        """insert into agentesia_frases_troca (id, id_produto_biblioteca, etapa_destino, nome, frase, descricao, ordem)
           values (coalesce($1::uuid, gen_random_uuid()), $2::uuid, $3, $4, $5, $6, $7)
           on conflict (id) do update set etapa_destino = excluded.etapa_destino, nome = excluded.nome, frase = excluded.frase,
             descricao = excluded.descricao, ordem = excluded.ordem returning *""",
        dados.id, dados.id_produto_biblioteca, dados.etapa_destino, dados.nome.strip(), frase, dados.descricao, dados.ordem)
    if anterior and anterior != frase:
        # Como no sistema de referência: o texto novo entra nos prompts dos agentes já ativados.
        await pool.execute(
            """update agentesia_agente_etapas e set instrucao = replace(e.instrucao, $1, $2)
               from agentesia_agentes a where a.id = e.id_agente and a.produto = 'catalogo' and position($1 in e.instrucao) > 0
                 and ($3::uuid is null or a.config -> 'catalogo' ->> 'id_produto_biblioteca' = $3::text)""",
            anterior, frase, dados.id_produto_biblioteca)
    return _linha(linha)  # type: ignore[return-value]


@api.delete("/admin/biblioteca/frases-troca/{id_frase}")
async def apagar_frase(id_frase: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    await _pool(pedido).execute("delete from agentesia_frases_troca where id = $1::uuid", id_frase)
    return {"ok": True}


class DocumentoNovo(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    tipo: str = "arquivo"
    conteudo_base64: str | None = None
    texto: str | None = None
    mime: str | None = None


def ler_documento(dados: DocumentoNovo) -> tuple[str, str, int]:
    """(texto, formato, tamanho). Arquivo: o servidor lê o texto; colar texto: guarda como está."""
    from app import conhecimento as base
    from app.midia.extrair import ErroArquivo, detectar_formato, extrair_texto

    if dados.tipo == "texto":
        texto = (dados.texto or "").strip()
        if len(texto) < 3:
            raise HTTPException(400, "Cole o texto que o agente deve conhecer.")
        return texto[:base.LIMITE_DOCUMENTO], "texto", len(texto.encode())
    try:
        bruto = base64.b64decode((dados.conteudo_base64 or "").split(",")[-1], validate=True)
    except (binascii.Error, ValueError) as erro:
        raise HTTPException(400, "Arquivo inválido (não veio em base64).") from erro
    if len(bruto) > base.LIMITE_ARQUIVO:
        raise HTTPException(413, "Arquivo grande demais: o limite é 8 MB.")
    formato = detectar_formato(bruto, dados.mime, dados.nome)
    if dados.nome.lower().endswith((".json", ".md", ".csv", ".txt")) and formato == "desconhecido":
        formato = "texto"
    if formato not in ("pdf", "docx", "xlsx", "texto"):
        raise HTTPException(400, "Formato não suportado. Use PDF, DOCX, TXT/MD ou cole o texto.")
    try:
        texto = extrair_texto(bruto, formato)[:base.LIMITE_DOCUMENTO]
    except ErroArquivo as erro:
        motivos = {"sem_texto": "Não consegui ler texto desse arquivo (PDF escaneado ou imagem). Envie a versão em texto.",
                   "protegido": "O PDF tem senha. Envie sem senha.", "corrompido": "Não foi possível abrir o arquivo."}
        raise HTTPException(400, motivos.get(erro.codigo, "Não foi possível ler o arquivo.")) from erro
    return texto, formato, len(bruto)


@api.post("/admin/biblioteca/produtos/{id_produto}/documentos")
async def criar_documento_padrao(id_produto: str, dados: DocumentoNovo, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    await _produto(_pool(pedido), id_produto, ctx)
    texto, formato, tamanho = ler_documento(dados)
    linha = await _pool(pedido).fetchrow(
        """insert into agentesia_documentos (id_produto_biblioteca, tipo, nome, formato, tamanho_bytes, texto, caracteres,
                                             situacao, origem, travado, criado_por)
           values ($1::uuid, $2, $3, $4, $5, $6, length($6), 'pronto', 'produto', true, $7::uuid)
           returning id, nome, tipo, formato, tamanho_bytes, caracteres, criado_em""",
        id_produto, "texto" if dados.tipo == "texto" else "arquivo", dados.nome.strip(), formato, tamanho, texto, ctx.id_usuario)
    return _linha(linha)  # type: ignore[return-value]


@api.delete("/admin/biblioteca/produtos/{id_produto}/documentos/{id_doc}")
async def apagar_documento_padrao(id_produto: str, id_doc: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    await _pool(pedido).execute("delete from agentesia_documentos where id = $1::uuid and id_produto_biblioteca = $2::uuid", id_doc, id_produto)
    return {"ok": True}


class ArquivoImportacao(BaseModel):
    nome: str = Field(min_length=1, max_length=300)
    conteudo_base64: str = Field(min_length=4)


class Importacao(BaseModel):
    arquivos: list[ArquivoImportacao] = Field(min_length=1, max_length=10)
    aplicar: bool = False                     # False = só mostra o que vai acontecer


@api.post("/admin/biblioteca/importar")
@registrado(lambda a: "catalogo.importado" if a["dados"].aplicar else None, "Catálogo importado",
            referencia=lambda a: ", ".join(f.nome for f in a["dados"].arquivos)[:200],
            payload=lambda a: {"arquivos": [f.nome for f in a["dados"].arquivos], "aplicar": a["dados"].aplicar},
            resultado=lambda _a, r: {k: (len(v) if isinstance(v, list) else v) for k, v in (r or {}).items()
                                     if not isinstance(v, dict)}, escritorio=None)
async def importar_catalogo(dados: Importacao, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Importa o catálogo exportado do agents-lawchat-main (docs/EXPORTAR_CATALOGO.sql). Prévia primeiro, depois aplica."""
    from app.catalogo_importar import ErroImportacao, importar, ler_arquivos

    arquivos = []
    for arquivo in dados.arquivos:
        try:
            bruto = base64.b64decode(arquivo.conteudo_base64.split(",")[-1], validate=True)
        except (binascii.Error, ValueError) as erro:
            raise HTTPException(400, f"{arquivo.nome}: arquivo inválido (não veio em base64).") from erro
        if len(bruto) > 40 * 1024 * 1024:
            raise HTTPException(413, f"{arquivo.nome}: arquivo grande demais (limite de 40 MB).")
        arquivos.append((arquivo.nome, bruto))
    try:
        lidos = ler_arquivos(arquivos)
        plano = await importar(_pool(pedido), lidos, simular=not dados.aplicar, criado_por=ctx.id_usuario)
    except ErroImportacao as erro:
        raise HTTPException(400, str(erro)) from erro
    except asyncpg.PostgresError as erro:     # nada foi gravado (a importação é uma transação só)
        raise HTTPException(400, f"O banco recusou a importação e nada foi gravado: {str(erro)[:300]}") from erro
    if plano.aplicado:
        await _repo(pedido).registrar_alteracao(
            id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_biblioteca_produtos", id_registro=None,
            acao="importou", resumo=f"Catálogo importado: {len(plano.produtos)} produto(s) do agents-lawchat-main")
    return plano.como_dict()


# ============================================================================ produtos ativados
_SELECT_ATIVADO = """select p.*, (select row_to_json(b) from (select id, slug, nome, icone, capa_gradiente, descricao_curta, categoria,
                            versao, oferece_periodo_graca, modo_midia from agentesia_biblioteca_produtos
                            where id = p.id_produto_biblioteca) b) as biblioteca,
                            -- Agente que PERDEU o número (foi para a lixeira e soltou o canal): precisa escolher o número e
                            -- ativar de novo. Quem ativou sem número ("pode ser depois") não entra aqui: antes a edição dele
                            -- abria como "Ativar de novo" (aviso de lixeira, passos travados) e salvar exigia número.
                            coalesce((select a.id_canal is null and a.canal_liberado_em is not null
                                      from agentesia_agentes a where a.id = p.id_agente), false) as precisa_ativar,
                            (select c.numero_normalizado from agentesia_agentes a join agentesia_canais c on c.id = a.id_canal_anterior
                              where a.id = p.id_agente and a.id_canal is null) as numero_liberado,
                            (select a.config->'followup' from agentesia_agentes a where a.id = p.id_agente) as followup_config,
                            -- Arquivado (migração 016): fora da lista principal e sem atender; o número continua com ele.
                            coalesce((select a.situacao = 'arquivado' from agentesia_agentes a where a.id = p.id_agente), false) as arquivado
                     from agentesia_produtos_ativados p"""


async def _ativado(pool: asyncpg.Pool, id_escritorio: str, id_ativado: str) -> dict[str, Any]:
    linha = await pool.fetchrow(_SELECT_ATIVADO + " where p.id = $1::uuid and p.id_escritorio = $2::uuid", id_ativado, id_escritorio)
    if not linha:
        raise HTTPException(404, "Produto não encontrado.")
    return _com_followup(_linha(linha))  # type: ignore[arg-type]


def _com_followup(linha: dict[str, Any]) -> dict[str, Any]:
    """followup: null (contrato antigo da API) e followup_situacao: ligado, cadência resumida (docs/FOLLOWUP.md)."""
    from app.followup import padrao as padrao_fu
    bruto = linha.pop("followup_config", None)
    if isinstance(bruto, str):
        bruto = json.loads(bruto or "null")
    linha["followup"] = None
    linha["followup_situacao"] = padrao_fu.situacao({"followup": bruto} if bruto is not None else {}) if linha.get("id_agente") else None
    return linha


@api.get("/produtos-ativados")
async def meus_produtos(pedido: Request, lixeira: int = 0, ctx: Contexto = Depends(GESTAO)) -> list[dict[str, Any]]:
    filtro = ("p.excluido_em is not null and p.excluido_em > now() - interval '30 days'" if lixeira else "p.excluido_em is null")
    linhas = _linhas(await _pool(pedido).fetch(
        _SELECT_ATIVADO + f" where p.id_escritorio = $1::uuid and {filtro} order by coalesce(p.excluido_em, p.criado_em) desc",
        ctx.escritorio()))
    for linha in linhas:
        # O rascunho (todos os prompts, ~50 KB por produto) só serve na lista para retomar ativação (rascunho) ou
        # reenviar (erro). Nos ativos/pausados a edição lê o produto inteiro em GET /produtos-ativados/{id}.
        if not lixeira and linha.get("status") not in ("rascunho", "erro"):
            linha["rascunho"] = None
    return [_com_followup(linha) for linha in linhas]


@api.get("/produtos-ativados/{id_ativado}")
async def ver_ativado(id_ativado: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    produto = await _ativado(pool, ctx.escritorio(), id_ativado)
    etapas: list[dict[str, Any]] = []
    variables: dict[str, Any] = {}
    comportamento: dict[str, Any] | None = None
    honorarios_texto: str | None = None
    if produto.get("id_agente"):
        # O agente e as etapas em paralelo (uma espera pelo banco em vez de duas).
        agente, linhas_etapas = await asyncio.gather(
            pool.fetchrow("select config, id_canal, minutos_pausa_humano from agentesia_agentes where id = $1::uuid", produto["id_agente"]),
            pool.fetch("""select id, codigo, ordem, instrucao, temperatura, modelo from agentesia_agente_etapas
                          where id_agente = $1::uuid and tipo = 'conversa' order by ordem""", produto["id_agente"]))
        config = json.loads(agente["config"]) if agente and isinstance(agente["config"], str) else (agente["config"] if agente else {}) or {}
        if agente:
            comportamento = {"id": produto["id_agente"], "modelo": (config.get("modelos") or {}).get("etapa") or "gpt-6-luna",
                             "temperatura": config.get("temperatura", 0.5), "delay_s": config.get("espera_s", 50),
                             "caracteres_msg": int(config.get("caracteres_por_mensagem") or 0),
                             "pausa_min": -1 if config.get("pausa_sem_volta") else agente["minutos_pausa_humano"],
                             "id_canal": str(agente["id_canal"]) if agente["id_canal"] else None}
        catalogo = config.get("catalogo") or {}
        variables = config.get("variables") or {}
        honorarios_texto = (config.get("conhecimento") or {}).get("honorarios")
        for e in linhas_etapas:
            papel = catalogo.get("papeis", {}).get(e["codigo"], {})
            etapas.append({"id": str(e["id"]), "id_agente": produto["id_agente"], "etapa": e["codigo"], "ordem": e["ordem"],
                           "prompt": e["instrucao"] or "", "nome": papel.get("nome") or NOMES_PAPEL.get(e["codigo"], e["codigo"]),
                           "mensagem_troca": papel.get("mensagem_troca"),
                           "config": {"welcome_message": papel.get("boas_vindas"), "boas_vindas": papel.get("boas_vindas"), "variables": variables,
                                      "model_config": {"temperature": float(e["temperatura"]), "model": e["modelo"]}}})
    return {**produto, "etapas": etapas, "variables": variables, "agente": comportamento, "honorarios_texto": honorarios_texto,
            "id_canal": comportamento["id_canal"] if comportamento else None}


class Rascunho(BaseModel):
    id_produto_biblioteca: str
    nome: str | None = None          # nome que o cliente deu ao agente (Identidade)
    numero_ia: str | None = None


@api.post("/produtos-ativados/rascunho")
async def rascunho(dados: Rascunho, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Acha ou cria o rascunho do escritório para o produto (um por produto)."""
    pool = _pool(pedido)
    catalogo = await _produto(pool, dados.id_produto_biblioteca, ctx)
    if catalogo["status"] != "publicado" and not ctx.admin:
        raise HTTPException(409, "Este produto ainda está em breve.")
    if motivo := await cobranca.motivo_bloqueio_produto(pool, ctx.escritorio(), catalogo.get("plano_minimo"), catalogo.get("modo_midia")):
        raise HTTPException(403, motivo)
    existente = await pool.fetchval(
        """select id from agentesia_produtos_ativados where id_escritorio = $1::uuid and id_produto_biblioteca = $2::uuid
           and status = 'rascunho' and excluido_em is null""", ctx.escritorio(), catalogo["id"])
    if not existente:
        existente = await pool.fetchval(
            """insert into agentesia_produtos_ativados (id_escritorio, id_produto_biblioteca, nome, descricao, faq, objecoes,
                                                      regras_markdown, dados_escritorio, versao_template)
               values ($1::uuid, $2::uuid, $3, $4, $5::jsonb, $6::jsonb, $7, $8, $9)
               on conflict do nothing returning id""",
            ctx.escritorio(), catalogo["id"], (dados.nome or "").strip()[:120] or catalogo["nome"], catalogo.get("descricao_curta"), _j(catalogo.get("faq") or []),
            _j(catalogo.get("objecoes") or []), catalogo.get("regras_markdown"), catalogo.get("dados_escritorio"), catalogo.get("versao"))
        if not existente:                    # outro pedido criou ao mesmo tempo
            existente = await pool.fetchval(
                """select id from agentesia_produtos_ativados where id_escritorio = $1::uuid and id_produto_biblioteca = $2::uuid
                   and status = 'rascunho' and excluido_em is null""", ctx.escritorio(), catalogo["id"])
    if dados.nome or dados.numero_ia:   # escolhas da Identidade valem também para o rascunho que já existia
        await pool.execute(
            """update agentesia_produtos_ativados set nome = coalesce($2, nome), numero_ia = coalesce($3, numero_ia)
               where id = $1::uuid""", existente, (dados.nome or "").strip()[:120] or None, dados.numero_ia or None)
    return await _ativado(pool, ctx.escritorio(), str(existente))


def _zapsign_do_produto(integracoes: Any) -> dict[str, Any]:
    """A parte da ZapSign nas integrações da linha do produto (o que a tela de contrato do produto grava)."""
    if isinstance(integracoes, str):
        try:
            integracoes = json.loads(integracoes)
        except json.JSONDecodeError:
            integracoes = None
    zapsign = (integracoes or {}).get("zapsign") if isinstance(integracoes, dict) else None
    return zapsign if isinstance(zapsign, dict) else {}


async def contrato_do_agente(conexao: Any, id_agente: str, ligado: bool) -> None:
    """Liga ou desliga só a função de contrato do agente (funcoes.contrato_zapsign), sem mexer no resto do config."""
    await conexao.execute(
        """update agentesia_agentes
              set config = jsonb_set(coalesce(config, '{}'::jsonb), '{funcoes}',
                                     coalesce(config->'funcoes', '{}'::jsonb) || jsonb_build_object('contrato_zapsign', $2::boolean), true),
                  atualizado_em = now()
            where id = $1::uuid""", id_agente, ligado)


SEM_NUMERO = ("Este produto está sem número de WhatsApp (o número foi liberado quando ele foi para a lixeira). "
              "Abra o produto, escolha o número e ative.")

CAMPOS_ATIVADO = {"nome", "descricao", "faq", "objecoes", "conhecimento", "dados_escritorio", "regras_markdown", "integracoes",
                  "numero_ia", "rascunho", "status", "versao_template", "periodo_graca_ativo", "excluido_em", "canais"}


@api.patch("/produtos-ativados/{id_ativado}")
async def alterar_ativado(id_ativado: str, dados: dict[str, Any], pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    atual = await _ativado(pool, ctx.escritorio(), id_ativado)
    if dados.get("status") not in (None, "rascunho", "ativo", "pausado", "erro"):
        raise HTTPException(400, "Situação inválida.")
    if dados.get("status") == "ativo" and atual.get("precisa_ativar"):
        raise HTTPException(409, SEM_NUMERO)
    if dados.get("status") == "ativo" and atual.get("arquivado"):
        raise HTTPException(409, ARQUIVADO)
    nomes, valores = _sql_campos({k: v for k, v in dados.items() if k != "excluido_em"}, CAMPOS_ATIVADO)
    if nomes:
        sets = ", ".join(f"{n} = ${i + 3}{_cast(n)}" for i, n in enumerate(nomes))
        await pool.execute(f"update agentesia_produtos_ativados set {sets} where id = $1::uuid and id_escritorio = $2::uuid",
                           id_ativado, ctx.escritorio(), *valores)
    if "integracoes" in dados and atual.get("id_agente") \
            and _zapsign_do_produto(atual.get("integracoes")).get("enabled") \
            and _zapsign_do_produto(dados.get("integracoes")).get("enabled") is False:
        # "Não usar contrato neste agente" (tela do produto) vale na hora para o agente (13/12). Antes só a linha do
        # produto mudava, o servidor nunca lia, e o agente seguia gerando contrato com a tela dizendo "Sem ZapSign".
        await contrato_do_agente(pool, str(atual["id_agente"]), False)
    if "excluido_em" in dados:
        # A data é a do servidor (o painel manda o ISO do navegador, que o asyncpg não aceita como timestamptz).
        if dados["excluido_em"]:
            await _para_a_lixeira(pool, ctx, atual)
            resumo = f"Produto na lixeira: {atual['nome']}" + (f" (número {atual['numero_ia']} liberado)" if atual.get("numero_ia") and atual.get("id_agente") else "")
        elif atual.get("excluido_em"):
            await _restaurar(pool, ctx, atual)
            resumo = f"Produto restaurado da lixeira: {atual['nome']} (sem número: precisa ativar)"
        else:
            resumo = None
        if resumo:
            await _repo(pedido).registrar_alteracao(
                id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_produtos_ativados",
                id_registro=id_ativado, acao="alterou", resumo=resumo)
            na_lixeira = bool(dados["excluido_em"])
            await log_plataforma.registrar(
                pedido, ctx=ctx, funcao="produto.lixeira" if na_lixeira else "produto.restaurado",
                rotulo="Produto na lixeira (número liberado)" if na_lixeira else "Produto restaurado da lixeira",
                referencia=f"{atual['nome']} · {id_ativado[:8]}", payload={"excluido": na_lixeira},
                resultado={"id": id_ativado, "nome": atual["nome"], "numero_desconectado": bool(na_lixeira and atual.get("id_agente"))})
    return await _ativado(pool, ctx.escritorio(), id_ativado)


async def _soltar_canal(conexao: Any, id_agente: str, motivo: str) -> str | None:
    """Solta o número do agente (decisão do dono: produto na lixeira libera o WhatsApp para outro produto).
    O agente fica pausado e sem número (o número anterior fica só de histórico) e os follow-ups pendentes dos
    leads dele são cancelados. O motor acha o agente pelo canal: número solto = ninguém responde nele até outro
    produto ativar ali. Leads e conversas ficam como estão (o lead é do número, não do agente).
    Devolve o id do canal que foi solto (None se já estava sem número)."""
    id_canal = await conexao.fetchval(
        """update agentesia_agentes a set id_canal_anterior = coalesce(a.id_canal, a.id_canal_anterior), id_canal = null,
                  canal_liberado_em = case when a.id_canal is null then a.canal_liberado_em else now() end, situacao = 'pausado'
           from agentesia_agentes antes where antes.id = a.id and a.id = $1::uuid returning antes.id_canal""", id_agente)
    # Os números EXTRAS (031) também são soltos: presos a um agente da lixeira, apareciam "em uso" e ninguém atendia neles.
    if await conexao.fetchval("select to_regclass('public.agentesia_agente_canais') is not null"):
        await conexao.execute("delete from agentesia_agente_canais where id_agente = $1::uuid", id_agente)
    await conexao.execute(
        """update agentesia_followups set situacao = 'cancelado', motivo = $2, atualizado_em = now()
           where situacao in ('pendente', 'reservado')
             and (id_agente = $1::uuid or id_lead in (select id from agentesia_leads where id_agente = $1::uuid))""",
        id_agente, motivo)
    return str(id_canal) if id_canal else None


async def _arquivo_de_leads_pronto(conexao: Any) -> bool:
    """A migração 022 rodou? (lead único só entre os não arquivados; sem ela, um arquivado prenderia o número)."""
    return bool(await conexao.fetchval(
        """select to_regclass('public.agentesia_leads_canal_contato_vivo') is not null
              and not exists (select 1 from pg_constraint where conname = 'agentesia_leads_id_canal_id_contato_key')"""))


# O lead já conversou com um agente (a IA respondeu ou um turno dela rodou): é dele, e na troca de produto fica arquivado.
# Turno em SILÊNCIO não conta (13/12): quem escreve com o número sem agente, com o agente pausado ou durante o teste
# ganha um turno 'silencio' sem a IA ter rodado, e era arquivado como se tivesse conversado. Em produção, 107 dos 108
# arquivados nunca tinham falado com IA nenhuma (ELSON 60, Coelho 41: escreveram antes de o agente ser ligado no
# número) e a IA nunca mais respondia esses contatos, nem quando voltavam a escrever.
_JA_CONVERSOU = """(exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'ia')
                    or exists (select 1 from agentesia_turnos t where t.id_lead = l.id and t.situacao <> 'silencio'))"""


async def _adotar_leads_do_numero(conexao: Any, id_agente: str, id_canal: str) -> int:
    """O agente que assume um número e os leads que já estavam nele (troca de produto: o antigo foi para a lixeira ou
    foi excluído). O motor acha o agente pelo canal.

    Com a migração 022 (o normal): os leads que já conversaram com o agente antigo ficam ARQUIVADOS, sem apagar nada:
    estado 'encerrado', motivo 'produto_trocado', a conversa e os dados guardados e visíveis no painel, os follow-ups
    cancelados. A IA não responde mais esses contatos, mesmo que voltem a escrever (decisão do dono, 29/11: a mensagem
    cai no lead arquivado e a equipe vê; nunca a IA do produto novo com quem começou no antigo). Só contato novo entra
    no produto novo, do zero. O "zerar memória" do número de teste apaga o arquivado (app/gestao/rotas_filtro.py).
    Os leads do número que nunca conversaram com IA nenhuma passam para o agente novo, no começo do funil.
    Os do próprio agente (reativou no mesmo número) não mudam. Devolve quantos leads mudaram.

    Sem a 022 (servidor novo antes da migração): modo antigo seguro. Todos passam para o agente novo, no começo do
    funil, com a memória zerada (dados arquivados em substituido_em, ficha apagada e o marco MARCO_MEMORIA_ZERADA,
    que corta o que a IA lê; app/banco/postgres.py)."""
    escritorio = "(select a.id_escritorio from agentesia_agentes a where a.id = $1::uuid)"
    principal = "(select e.id from agentesia_agente_etapas e where e.id_agente = $1::uuid and e.principal)"
    if await _arquivo_de_leads_pronto(conexao):
        arquivados = await conexao.fetchval(
            f"""with velhos as (
                 update agentesia_leads l
                    set estado = 'encerrado', motivo_estado = $3, pausado_ate = null, responder_apos = null,
                        processando_ate = null, atualizado_em = now()
                  where l.id_canal = $2::uuid and l.id_agente is distinct from $1::uuid and l.id_escritorio = {escritorio}
                    and l.motivo_estado is distinct from $3 and {_JA_CONVERSOU}
                 returning l.id, l.id_escritorio, l.id_agente
               ), fu as (
                 update agentesia_followups f set situacao = 'cancelado', motivo = 'produto_trocado', atualizado_em = now()
                   from velhos v where f.id_lead = v.id and f.situacao in ('pendente', 'reservado') returning 1
               ), aviso as (
                 insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                 select v.id_escritorio, v.id, 'lead_arquivado', 'info', 'cliente',
                        'Outro produto assumiu o número: este lead ficou arquivado e a IA não responde mais este contato.',
                        jsonb_build_object('id_agente_antigo', v.id_agente::text, 'id_agente_novo', $1::text)
                   from velhos v returning 1
               )
               select count(*) from velhos""", id_agente, id_canal, MOTIVO_ARQUIVADO)
        sem_conversa = await conexao.execute(
            f"""update agentesia_leads l set id_agente = $1::uuid, id_etapa = {principal}, atualizado_em = now()
                 where l.id_canal = $2::uuid and l.id_agente is distinct from $1::uuid and l.id_escritorio = {escritorio}
                   and l.motivo_estado is distinct from $3""", id_agente, id_canal, MOTIVO_ARQUIVADO)
        return int(arquivados or 0) + int(sem_conversa.split()[-1])
    resultado = await conexao.fetchval(
        f"""with movidos as (
             update agentesia_leads l
                set id_agente = $1::uuid, atualizado_em = now(), id_etapa = {principal}
              where l.id_canal = $2::uuid and l.id_agente is distinct from $1::uuid and l.id_escritorio = {escritorio}
             returning l.id, l.id_escritorio
           ), fatos as (
             update agentesia_lead_fatos f set substituido_em = now()
               from movidos m where f.id_lead = m.id and f.substituido_em is null returning 1
           ), ficha as (
             delete from agentesia_lead_resumo r using movidos m where r.id_lead = m.id returning 1
           ), marco as (
             insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
             select m.id_escritorio, m.id, $3, 'info', 'cliente',
                    'Outro produto assumiu o número: a IA recomeça a conversa do zero',
                    jsonb_build_object('id_agente', $1::text)
               from movidos m returning 1
           )
           select count(*) from movidos""",
        id_agente, id_canal, MARCO_MEMORIA_ZERADA)
    return int(resultado or 0)


async def _para_a_lixeira(pool: asyncpg.Pool, ctx: Contexto, produto: dict[str, Any]) -> None:
    """Lixeira: o produto fica pausado e SEM número (o canal volta a aparecer como disponível). A ativação salva
    perde o número, para que reenviar/restaurar nunca pegue de volta um número que outro produto pode ter usado."""
    async with pool.acquire() as conexao, conexao.transaction():
        await conexao.execute(
            """update agentesia_produtos_ativados set excluido_em = now(),
                      status = case when id_agente is null then status else 'pausado' end,
                      numero_ia = case when id_agente is null then numero_ia else null end,
                      rascunho = rascunho #- '{payload_ativacao,id_canal}' #- '{payload_ativacao,numero_ia}'
               where id = $1::uuid and id_escritorio = $2::uuid""", produto["id"], ctx.escritorio())
        if produto.get("id_agente"):
            await _soltar_canal(conexao, produto["id_agente"], "produto_na_lixeira")


async def _restaurar(pool: asyncpg.Pool, ctx: Contexto, produto: dict[str, Any]) -> None:
    """Restaurar NÃO devolve o número: o produto volta pausado e sem canal ("precisa ativar"). O cliente escolhe o
    número de novo na tela do produto e ativa (reaproveitando o agente, os prompts e o contrato)."""
    try:
        await pool.execute(
            """update agentesia_produtos_ativados set excluido_em = null,
                      status = case when id_agente is null then status else 'pausado' end
               where id = $1::uuid and id_escritorio = $2::uuid""", produto["id"], ctx.escritorio())
    except asyncpg.UniqueViolationError as erro:   # rascunho nunca ativado: já existe outro rascunho do mesmo produto
        raise HTTPException(409, "Já existe um rascunho deste produto em andamento. Continue por ele ou exclua-o antes de restaurar.") from erro


class AgenteDoFunil(BaseModel):
    papel: str
    nome: str | None = None
    boas_vindas: str | None = None
    prompt: str = ""
    mensagem_troca: str | None = None


class Ativar(BaseModel):
    nome: str | None = None
    numero_ia: str | None = None
    id_canal: str | None = None
    delay_s: int = 50                     # 10/12: 50 s recomendado (lead manda em várias mensagens)
    pausa_min: int = 30
    # Tamanho das mensagens da IA (caracteres por balão): 0 = padrão (~320); 160 curtas, 600 longas, 2000 uma só.
    caracteres_msg: int = 0
    temperatura: float = 0.5  # indicada (padrão)
    modelo: str = "gpt-6-luna"           # 15/12 (dono): Luna é o padrão de todo agente novo
    ativar_imediatamente: bool = True
    periodo_graca_ativo: bool = False
    agentes: list[AgenteDoFunil] = Field(default_factory=list)
    faq: list[dict[str, Any]] | None = None
    objecoes: list[dict[str, Any]] | None = None
    regras_markdown: str | None = None
    dados_escritorio: str | None = None
    # Honorários (transcrição do áudio) com os {{campos}} da Edição rápida. None = o texto do produto da biblioteca.
    honorarios_texto: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    reenviar: bool = False
    # Contrato pela ZapSign NESTE agente (13/12). None = quem chama não informou: o agente novo segue a ZapSign do
    # escritório e o que já existe fica como está. False = "Seguir sem contrato por enquanto" na ativação. True = o
    # contrato deste produto foi salvo na tela (só liga com a ZapSign conectada, ou se o agente já tinha).
    usar_contrato: bool | None = None
    # Etapa "Follow-up" da ativação. None = o padrão: liga na ativação; na sincronização de um agente que ainda não
    # tem follow-up, copia a cadência desligada (quem liga é o cliente ou o admin, nunca a sincronização sozinha).
    # Agente que já tem config.followup não muda por aqui (é a aba Follow-up que manda).
    followup_ativo: bool | None = None
    # Cadência escolhida na ativação (horas de cada tentativa, 1 a 4). Sem ela vale a padrão do produto.
    followup_horas: list[float] | None = None
    # O que mudou, como o assistente mostra na Revisão ("Prompt do Closer", "FAQ (+2)"): vai para a versão gravada
    # (app/gestao/versoes.py). Vazio = calculado aqui pela diferença com a versão anterior. Não fica no rascunho.
    resumo_mudancas: list[str] | None = None
    # Guia de ativação: o agente NOVO nasce em modo teste (só responde os numeros_teste) e liga depois, no último passo.
    modo_inicial: Literal["teste", "producao"] = "producao"
    numeros_teste: list[str] | None = None


async def _canal(pool: asyncpg.Pool, id_escritorio: str, dados: Ativar, id_agente_atual: str | None) -> dict[str, Any] | None:
    """O número escolhido na ativação. Sem número escolhido: None (o agente é criado e configurado sem número; o
    número entra depois, quando o WhatsApp for conectado). Número escolhido que não existe: 400."""
    from app.canal.helena import normalizar_telefone

    if not dados.id_canal and not (dados.numero_ia or "").strip():
        return None
    canal = None
    if dados.id_canal:
        canal = await pool.fetchrow("select * from agentesia_canais where id = $1::uuid and id_escritorio = $2::uuid", dados.id_canal, id_escritorio)
    elif dados.numero_ia:
        digitos = re.sub(r"\D", "", dados.numero_ia)
        canal = await pool.fetchrow(
            """select * from agentesia_canais where id_escritorio = $1::uuid
               and right(numero_normalizado, 11) = right($2, 11) order by ativo desc limit 1""",
            id_escritorio, normalizar_telefone(digitos) or digitos)
    if not canal:
        raise HTTPException(400, "Escolha o número de WhatsApp (use Sincronizar para buscar na LawChat).")
    ocupante = await pool.fetchrow(
        """select a.id, a.nome from agentesia_v_agente_canais v join agentesia_agentes a on a.id = v.id_agente
           where v.id_canal = $1::uuid limit 1""", canal["id"])
    if ocupante and str(ocupante["id"]) != (id_agente_atual or ""):
        raise HTTPException(409, f"Este número já está em uso pelo agente {ocupante['nome']}.")
    return dict(canal)


def _config_do_agente(dados: Ativar, catalogo: dict[str, Any], produto: dict[str, Any], tem_zapsign: bool) -> dict[str, Any]:
    # Boas-vindas só no SDR (o primeiro agente): os outros entram pela frase de entrada ("Maravilha!…"), que já é a
    # boas-vindas deles. Com as duas, o Closer cumprimentava de novo ("Oi! Vi aqui que você tem um caso…").
    papeis = {a.papel: {"nome": a.nome or NOMES_PAPEL.get(a.papel, a.papel),
                        "boas_vindas": ((a.boas_vindas or "").strip() or None) if a.papel == "sdr" else None,
                        "mensagem_troca": (a.mensagem_troca or "").strip() or None,
                        "destinos": [d for d in DESTINOS.get(a.papel, []) if d in {x.papel for x in dados.agentes}]}
              for a in dados.agentes}
    faq = dados.faq if dados.faq is not None else produto.get("faq") or []
    objecoes = dados.objecoes if dados.objecoes is not None else produto.get("objecoes") or []
    return {
        "espera_s": max(0, min(int(dados.delay_s), 120)),
        "caracteres_por_mensagem": max(0, min(int(dados.caracteres_msg or 0), 2000)),
        "pausa_sem_volta": dados.pausa_min < 0,
        "temperatura": max(0.0, min(float(dados.temperatura), 2.0)),
        "modelos": {"etapa": modelo_da_etapa("", dados.modelo), "extrator": "gpt-6-luna", "followup": "gpt-6-luna"},
        # Portão de fatos desligado (decisão do dono, 26/11): a troca é decidida só pelo prompt de cada agente.
        "catalogo": {"portao_de_fatos": False, "id_produto_biblioteca": catalogo.get("id"), "slug": catalogo.get("slug"), "modo_midia": catalogo.get("modo_midia"),
                     "papeis": papeis, "regras": dados.regras_markdown if dados.regras_markdown is not None else produto.get("regras_markdown"),
                     # Regras do sistema editadas pelo super admin no produto (aba "Regras do sistema"); vazio = o padrão.
                     "regras_sistema": _regras_sistema_do_produto(catalogo)},
        "conhecimento": {
            # `papeis` (escopo do item, salvo pela aba Conhecimento) continua quando o Editar salva.
            "faq": [{"pergunta": f.get("pergunta") or f.get("q") or "", "resposta": f.get("resposta") or f.get("a") or "",
                     **({"papeis": f["papeis"]} if f.get("papeis") else {})} for f in faq],
            "objecoes": [{"objecao": o.get("titulo") or o.get("gatilho") or o.get("objecao") or "", "resposta": o.get("resposta") or "",
                          **({"papeis": o["papeis"]} if o.get("papeis") else {})} for o in objecoes],
            "dados_escritorio": dados.dados_escritorio if dados.dados_escritorio is not None else produto.get("dados_escritorio") or "",
            **({"honorarios": honorarios} if (honorarios := _honorarios_texto(dados, catalogo)) else {}),
        },
        # "Seguir sem contrato por enquanto" (usar_contrato False): antes o agente nascia com o contrato ligado só por o
        # escritório ter a ZapSign conectada, e gerava o contrato com o modelo padrão, que é o de OUTRO produto.
        "funcoes": {"contrato_zapsign": tem_zapsign and dados.usar_contrato is not False, "buscar_cep": True},
        "variables": dados.variables or {},
    }


def _honorarios_texto(dados: Ativar, catalogo: dict[str, Any]) -> str:
    """Honorários (transcrição do áudio): o que o cliente editou na ativação, senão config_modelo.honorarios_texto do
    produto da biblioteca."""
    if dados.honorarios_texto is not None:
        return dados.honorarios_texto.strip()[:6000]
    config_modelo = catalogo.get("config_modelo")
    if isinstance(config_modelo, str):
        try:
            config_modelo = json.loads(config_modelo)
        except json.JSONDecodeError:
            config_modelo = {}
    return str((config_modelo or {}).get("honorarios_texto") or "").strip()[:6000] if isinstance(config_modelo, dict) else ""


def juntar_config(antigo: dict[str, Any], novo: dict[str, Any]) -> dict[str, Any]:
    """Config do agente ao reativar ou sincronizar o produto: a nova por cima da antiga, mas as funções se somam.
    Com o merge raso, crm, avisos e transferir_humano que o escritório ligou voltavam a desligadas a cada
    sincronização (o CRM parava de mover card e trocar etiqueta sem ninguém saber).

    contrato_zapsign e buscar_cep ficam como o agente já tem (13/12). Antes eram regravados a cada salvar com a
    situação da ZapSign naquele instante: quem desligou em Agente > Funções via a função religada no próximo salvar, e
    um "A ZapSign não respondeu" na hora do salvar desligava o contrato sem ninguém saber (consertar o token não
    religava). A escolha feita na tela do produto chega por usar_contrato (_montar_agente)."""
    antes = (antigo or {}).get("funcoes") or {}
    funcoes = {**antes, **(novo.get("funcoes") or {}),
               **{k: bool(antes[k]) for k in ("contrato_zapsign", "buscar_cep") if k in antes}}
    juntado = {**(antigo or {}), **novo, "funcoes": funcoes}
    # A tela só manda as variáveis que preencheu ali (no Editar, nenhuma): as outras, gravadas pelos Dados do escritório
    # (áreas, horário, apoio para laudo...), continuam. Antes, qualquer salvar apagava todas (20/12).
    juntado["variables"] = {**((antigo or {}).get("variables") or {}),
                            **{k: v for k, v in (novo.get("variables") or {}).items() if str(v or "").strip()}}
    # Os limites da busca que a aba Conhecimento grava (o Editar não tem esses campos) continuam.
    busca = {k: v for k, v in ((antigo or {}).get("conhecimento") or {}).items()
             if k in ("teto_documentos", "trechos_por_turno", "nota_minima")}
    if busca and isinstance(novo.get("conhecimento"), dict):
        juntado["conhecimento"] = {**busca, **novo["conhecimento"]}
    return juntado


async def _vincular_contrato(conexao: Any, id_escritorio: str, id_ativado: str, id_agente: str) -> None:
    """O modelo de contrato salvo pela tela do produto (antes de existir o agente) ganha o id_agente:
    é por ele que o motor escolhe o modelo do lead. Linha travada, como nas rotas da ZapSign."""
    from app.contrato import modelos as cmodelos
    await _mudar_modelos_zapsign(conexao, id_escritorio, lambda modelos: cmodelos.vincular_agente(modelos, id_ativado, id_agente))


async def _tirar_contrato(conexao: Any, id_escritorio: str, id_ativado: str, id_agente: str | None) -> None:
    """Exclusão do produto: o modelo de contrato dele sai da lista (o padrão vira modelo geral)."""
    from app.contrato import modelos as cmodelos
    await _mudar_modelos_zapsign(conexao, id_escritorio,
                                 lambda modelos: cmodelos.remover_do_produto(modelos, id_ativado, str(id_agente) if id_agente else None))


async def _mudar_modelos_zapsign(conexao: Any, id_escritorio: str, mudar: Any) -> None:
    """mudar(modelos) devolve a lista nova, ou None quando não há nada a mudar."""
    for linha in await conexao.fetch(
            """select id, config from agentesia_integracoes where id_escritorio = $1::uuid and tipo in ('zapsign', 'tramitasign')
               order by tipo for update""", id_escritorio):
        config = json.loads(linha["config"]) if isinstance(linha["config"], str) else dict(linha["config"] or {})
        novos = mudar(config.get("modelos"))
        if novos is not None:
            await conexao.execute("update agentesia_integracoes set config = $2::jsonb where id = $1::uuid",
                                  linha["id"], _j({**config, "modelos": novos}))


async def _montar_agente(pedido: Request, ctx: Contexto, id_ativado: str, dados: Ativar, sincronizar: bool) -> dict[str, Any]:
    pool = _pool(pedido)
    produto = await _ativado(pool, ctx.escritorio(), id_ativado)
    if produto.get("excluido_em"):
        # 13/12: outra aba com o Editar aberto ligava o agente de um produto na lixeira (com número, atendendo, e o
        # produto fora de Meus produtos).
        raise HTTPException(409, "Este produto está na lixeira. Restaure antes de salvar ou ativar.")
    if produto.get("arquivado") and not sincronizar:
        raise HTTPException(409, ARQUIVADO)
    if dados.reenviar and not dados.agentes:
        salvo = (produto.get("rascunho") or {}).get("payload_ativacao")
        if not salvo:
            raise HTTPException(409, "Não há ativação salva para reenviar. Abra o produto e ative de novo.")
        dados = Ativar(**salvo)
    papeis = [a.papel for a in dados.agentes]
    if not papeis or any(p not in PAPEIS for p in papeis):
        raise HTTPException(400, "Envie os agentes do funil (SDR, Closer, Contratos, Assinatura, Desqualificado).")
    catalogo = (await pool.fetchrow("select * from agentesia_biblioteca_produtos where id = $1::uuid", produto["id_produto_biblioteca"])
                if produto.get("id_produto_biblioteca") else None)
    catalogo = _linha(catalogo) or {}
    id_agente = produto.get("id_agente")
    canal = await _canal(pool, ctx.escritorio(), dados, id_agente)
    tem_zapsign = bool(await pool.fetchval(
        """select true from agentesia_integracoes where id_escritorio = $1::uuid and situacao = 'ok'
             and (tipo = 'zapsign' or (tipo = 'tramitasign' and config->'ativo' = 'true'::jsonb)) limit 1""", ctx.escritorio()))
    config = _config_do_agente(dados, catalogo, produto, tem_zapsign)
    nome = (dados.nome or produto["nome"]).strip()[:120]
    # Produto que voltou da lixeira (agente sem número): esta é a reativação, com o número escolhido agora.
    reativando = bool(id_agente and produto.get("precisa_ativar"))
    if reativando and canal is None:
        # Volta da lixeira: o número antigo foi liberado; para ativar de novo, escolha um número.
        raise HTTPException(400, "Escolha o número de WhatsApp para ativar de novo (use Sincronizar para buscar na LawChat).")
    pausa = 15 if dados.pausa_min < 0 else max(1, min(int(dados.pausa_min), 10080))
    etapas = [(p, "conversa") for p in PAPEIS if p in papeis] + [("contrato_assinado", "terminal")]
    prompts = {a.papel: a.prompt for a in dados.agentes}
    temperatura = max(0.0, min(float(dados.temperatura), 2.0))
    async with pool.acquire() as conexao, conexao.transaction():
        if id_agente:
            antigo = await conexao.fetchval("select config from agentesia_agentes where id = $1::uuid", id_agente)
            antigo = json.loads(antigo) if isinstance(antigo, str) else (antigo or {})
            config = juntar_config(antigo, config)
            if dados.usar_contrato is not None:    # escolha feita agora na tela do produto
                ja_tinha = bool((antigo.get("funcoes") or {}).get("contrato_zapsign"))
                config["funcoes"]["contrato_zapsign"] = bool(dados.usar_contrato) and (tem_zapsign or ja_tinha)
            # Sem número escolhido agora, vale o que o agente já tem.
            oficial = canal.get("tipo") == "oficial" if canal else bool(await conexao.fetchval(
                "select c.tipo = 'oficial' from agentesia_agentes a join agentesia_canais c on c.id = a.id_canal where a.id = $1::uuid", id_agente))
            config = _com_followup_padrao(config, catalogo, dados, sincronizar and not reativando, oficial)
            try:
                await conexao.execute(
                    """update agentesia_agentes set nome = $2, id_canal = coalesce($3::uuid, id_canal), minutos_pausa_humano = $4, config = $5::jsonb,
                              id_produto_ativado = $6::uuid, canal_liberado_em = null,
                              situacao = case when $7 then $8 else situacao end
                       where id = $1::uuid""",
                    # Ativar (não só salvar) também decide a situação: sem isto o produto virava "ativo" e o agente, que
                    # tinha nascido pausado ("ativar depois"), continuava sem atender.
                    id_agente, nome, canal["id"] if canal else None, pausa, _j(config), id_ativado, reativando or not sincronizar,
                    "ativo" if dados.ativar_imediatamente else "pausado")
            except asyncpg.UniqueViolationError as erro:     # outro produto pegou o número entre a conferência e agora
                raise HTTPException(409, "Este número acabou de ser usado por outro agente. Escolha outro.") from erro
        else:
            config = _com_followup_padrao(config, catalogo, dados, False, (canal or {}).get("tipo") == "oficial")
            try:
                id_agente = str(await conexao.fetchval(
                    """insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, situacao, modo, minutos_pausa_humano, config, id_produto_ativado)
                       values ($1::uuid, $2::uuid, $3, 'catalogo', $4, $8, $5, $6::jsonb, $7::uuid) returning id""",
                    ctx.escritorio(), canal["id"] if canal else None, nome, "ativo" if dados.ativar_imediatamente else "pausado", pausa, _j(config), id_ativado,
                    dados.modo_inicial))
                if dados.numeros_teste:
                    from app.canal.helena import normalizar_telefone
                    numeros = sorted({n for n in (normalizar_telefone(x) for x in dados.numeros_teste if x.strip()) if n})
                    await conexao.execute("update agentesia_agentes set numeros_teste = $2 where id = $1::uuid", id_agente, numeros)
            except asyncpg.UniqueViolationError as erro:     # dois produtos ativando no mesmo número ao mesmo tempo
                raise HTTPException(409, "Este número acabou de ser usado por outro agente. Escolha outro.") from erro
        codigos = [c for c, _ in etapas]
        em_uso = [r["codigo"] for r in await conexao.fetch(
            """select distinct e.codigo from agentesia_agente_etapas e join agentesia_leads l on l.id_etapa = e.id
               where e.id_agente = $1::uuid and not (e.codigo = any($2::text[]))""", id_agente, codigos)]
        if em_uso:
            raise HTTPException(409, f"Há leads nas etapas {', '.join(em_uso)}; não dá para tirar essas etapas agora.")
        await conexao.execute("delete from agentesia_agente_etapas where id_agente = $1::uuid and not (codigo = any($2::text[]))", id_agente, codigos)
        await conexao.execute("update agentesia_agente_etapas set principal = false where id_agente = $1::uuid", id_agente)
        for ordem, (codigo, tipo) in enumerate(etapas, start=1):
            await conexao.execute(
                """insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo, principal, instrucao, modelo, temperatura)
                   values ($1::uuid, $2, $3, $4, $5, $6, $7, $8)
                   on conflict (id_agente, codigo) do update set ordem = excluded.ordem, tipo = excluded.tipo, principal = excluded.principal,
                     instrucao = excluded.instrucao, modelo = excluded.modelo, temperatura = excluded.temperatura""",
                id_agente, codigo, ordem, tipo, ordem == 1, prompts.get(codigo), modelo_da_etapa(codigo, dados.modelo), temperatura)
        if canal:
            await _adotar_leads_do_numero(conexao, str(id_agente), str(canal["id"]))
        # Documentos padrão do produto: copiados travados, uma vez só (id_origem).
        if catalogo.get("id"):
            await conexao.execute(
                """insert into agentesia_documentos (id_escritorio, id_agente, id_origem, tipo, nome, formato, tamanho_bytes, texto,
                                                     caracteres, situacao, origem, travado, ordem)
                   select $1::uuid, $2::uuid, d.id, d.tipo, d.nome, d.formato, d.tamanho_bytes, d.texto, d.caracteres,
                          'processando', 'produto', true, d.ordem
                   from agentesia_documentos d where d.id_produto_biblioteca = $3::uuid and d.ativo
                   on conflict (id_agente, id_origem) where id_origem is not null do nothing""",
                ctx.escritorio(), id_agente, catalogo["id"])
        await _vincular_contrato(conexao, ctx.escritorio(), str(produto["id"]), str(id_agente))
        rascunho_salvo = {**(produto.get("rascunho") or {}), "payload_ativacao": dados.model_dump(exclude={"resumo_mudancas", "usar_contrato"})}
        if reativando or (produto.get("id_agente") and not sincronizar):      # volta da lixeira: ativa já (padrão) ou fica pausado; nunca "rascunho" (já tem agente)
            status = "ativo" if dados.ativar_imediatamente else "pausado"
        elif sincronizar and produto["status"] in ("ativo", "pausado"):
            status = produto["status"]
        else:
            status = "ativo" if dados.ativar_imediatamente else "rascunho"
        await conexao.execute(
            """update agentesia_produtos_ativados set id_agente = $2::uuid, nome = $3, numero_ia = coalesce($4, numero_ia), status = $5,
                      status_provisionamento = 'pronto', erro_provisionamento = null, periodo_graca_ativo = $6, rascunho = $7::jsonb,
                      faq = coalesce($8::jsonb, faq), objecoes = coalesce($9::jsonb, objecoes),
                      regras_markdown = coalesce($10, regras_markdown), dados_escritorio = coalesce($11, dados_escritorio),
                      versao_template = coalesce(versao_template, $12)
               where id = $1::uuid""",
            id_ativado, id_agente, nome, canal["numero_normalizado"] if canal else None, status, dados.periodo_graca_ativo, _j(rascunho_salvo),
            _j(dados.faq) if dados.faq is not None else None, _j(dados.objecoes) if dados.objecoes is not None else None,
            dados.regras_markdown, dados.dados_escritorio, catalogo.get("versao"))
    await _repo(pedido).registrar_alteracao(
        id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_produtos_ativados", id_registro=id_ativado,
        acao="sincronizou" if sincronizar else "ativou",
        resumo=f"{'Produto atualizado' if sincronizar else 'Produto ativado'}: {nome} ({len(papeis)} agentes, {('número ' + canal['numero_normalizado']) if canal else 'ainda sem número'})"
               + _resumo_followup(config))
    versao = await _gravar_versao(pool, ctx, id_ativado, dados, produto, "sincronizou" if sincronizar and not reativando else "ativou")
    # Webhook, alcance e o resto da conferência da ativação (o mesmo passo a passo dos outros agentes).
    verificacao: dict[str, Any] = {}
    try:
        from app.gestao.rotas import _guardar_preparacao, _preparar
        agente = await _repo(pedido).agente(ctx.escritorio(), id_agente)
        resultado = await _preparar(pedido, _repo(pedido), ctx.escritorio(), agente, (agente or {}).get("modo") or "producao", aplicar=True)
        await _guardar_preparacao(_repo(pedido), ctx, agente, resultado)
        verificacao = resultado.como_dict()
    except HTTPException:
        raise
    except Exception as erro:                  # a conferência não desfaz a ativação: mostra o que faltou
        verificacao = {"erro": str(erro)[:300]}
    _avisar_indexacao(pedido)
    return {"ok": True, "id_agente": id_agente, "verificacao": verificacao, "versao": versao}


async def _gravar_versao(pool: asyncpg.Pool, ctx: Contexto, id_ativado: str, dados: Ativar, produto: dict[str, Any],
                         origem: str) -> dict[str, Any] | None:
    """Versão dos prompts que acabou de ir ao ar (migração 008). Falha aqui não desfaz a ativação: só não grava."""
    from app.gestao import versoes
    try:
        novo = versoes.conteudo(
            agentes=[a.model_dump() for a in dados.agentes],
            faq=dados.faq if dados.faq is not None else produto.get("faq"),
            objecoes=dados.objecoes if dados.objecoes is not None else produto.get("objecoes"),
            regras_markdown=dados.regras_markdown if dados.regras_markdown is not None else produto.get("regras_markdown"),
            dados_escritorio=dados.dados_escritorio if dados.dados_escritorio is not None else produto.get("dados_escritorio"))
        return await versoes.gravar(pool, id_escritorio=ctx.escritorio(), id_ativado=id_ativado, id_usuario=ctx.id_usuario,
                                    autor=ctx.usuario.get("nome"), origem=origem, novo=novo, resumo_cliente=dados.resumo_mudancas)
    except Exception:
        import logging
        logging.getLogger("agentesia.versoes").exception("falha ao gravar a versão do produto %s", id_ativado)
        return None


def _com_followup_padrao(config: dict[str, Any], catalogo: dict[str, Any], dados: Ativar, sincronizando: bool,
                        oficial: bool = False) -> dict[str, Any]:
    """Opt-out (decisão do dono, docs/FOLLOWUP.md): agente sem follow-up recebe a cadência e os prompts padrão do
    produto da biblioteca, ligado na ativação. Quem já tem config.followup fica como está. `oficial`: número da API
    oficial (o toque de 24 h vira 22 h)."""
    if isinstance(config.get("followup"), dict):
        return config
    from app.followup import padrao as padrao_fu
    ligar = dados.followup_ativo if dados.followup_ativo is not None else not sincronizando
    horas = None
    if dados.followup_horas:
        try:
            horas = padrao_fu.horas_escolhidas(dados.followup_horas)
        except ValueError as erro:
            raise HTTPException(400, str(erro)) from None
    return {**config, "followup": padrao_fu.config_do_produto(catalogo, ativo=ligar, horas=horas, oficial=oficial)}


def _resumo_followup(config: dict[str, Any]) -> str:
    from app.followup import padrao as padrao_fu
    fu = config.get("followup") or {}
    return f"; follow-up {'ligado' if fu.get('ativo') else 'desligado'} ({', '.join(padrao_fu.resumo(fu))})"


def _avisar_indexacao(pedido: Request) -> None:
    sinal = getattr(pedido.app.state, "indexar_agora", None)
    if sinal is not None:
        sinal.set()


def _payload_ativar(a: dict[str, Any]) -> dict[str, Any]:
    dados = a.get("dados")
    if dados is None:
        return {}
    return {"nome": dados.nome, "id_canal": dados.id_canal, "modelo": dados.modelo,
            "ativar_imediatamente": dados.ativar_imediatamente, "followup_ativo": dados.followup_ativo,
            "periodo_graca_ativo": dados.periodo_graca_ativo, "delay_s": dados.delay_s, "pausa_min": dados.pausa_min,
            "agentes": [ag.papel for ag in dados.agentes]}


def _resultado_ativar(_a: dict[str, Any], r: Any) -> dict[str, Any]:
    r = r if isinstance(r, dict) else {}
    verificacao = r.get("verificacao") if isinstance(r.get("verificacao"), dict) else {}
    return {"id_agente": r.get("id_agente"), "pronto": verificacao.get("pronto"),
            "pendencias": verificacao.get("pendencias"), "versao": (r.get("versao") or {}).get("versao")
            if isinstance(r.get("versao"), dict) else r.get("versao")}


async def _falta_escolha_de_voz(pedido: Request, ctx: Contexto, id_produto: str) -> bool:
    """Produto com roteiro de áudio e o escritório sem escolha salva para ele (agentesia_voz_do_produto, migração 021):
    sem a linha o motor só manda o que já está gravado e as partes novas do produto saem sem áudio (13/12, Pedido em
    Análise na conta LawChat: a voz em uso em outro produto contou como escolha no painel e nada foi salvo). Plano sem
    mídia, produto sem roteiro ou banco sem a 021: não barra."""
    from app.gestao.rotas_roteiro_gravacao import _liberacao     # aqui dentro: aquele módulo importa este
    liberado, _motivo = await _liberacao(pedido, ctx)
    if not liberado:
        return False
    try:
        return bool(await _pool(pedido).fetchval(
            """select exists(select 1 from agentesia_roteiro_partes p where p.id_produto_biblioteca = $2::uuid and p.ativo)
                  and not exists(select 1 from agentesia_voz_do_produto e
                                  where e.id_escritorio = $1::uuid and e.id_produto_biblioteca = $2::uuid)""",
            ctx.escritorio(), id_produto))
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
        return False


@api.post("/produtos-ativados/{id_ativado}/ativar")
@registrado("produto.ativado", "Produto ativado", referencia=lambda a: a["id_ativado"], payload=_payload_ativar,
            resultado=_resultado_ativar)
async def ativar_produto(id_ativado: str, dados: Ativar, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    # O plano só barra a PRIMEIRA ativação (como no Weaver): agente que já existe continua editável se o plano cair.
    pool = _pool(pedido)
    novo = await pool.fetchrow(
        """select b.id as id_produto, b.plano_minimo, b.modo_midia from agentesia_produtos_ativados a join agentesia_biblioteca_produtos b on b.id = a.id_produto_biblioteca
           where a.id = $1::uuid and a.id_escritorio = $2::uuid and a.id_agente is null""", id_ativado, ctx.escritorio())
    if novo and (motivo := await cobranca.motivo_bloqueio_produto(pool, ctx.escritorio(), novo["plano_minimo"], novo["modo_midia"])):
        raise HTTPException(403, motivo)
    if novo and novo["modo_midia"] == "audio" and await _falta_escolha_de_voz(pedido, ctx, str(novo["id_produto"])):
        raise HTTPException(409, "Escolha como o agente manda os áudios (os áudios prontos da IA ou a sua voz) antes de ativar.")
    try:
        return await _montar_agente(pedido, ctx, id_ativado, dados, sincronizar=False)
    except HTTPException as erro:
        await _pool(pedido).execute(
            """update agentesia_produtos_ativados set status_provisionamento = 'falhou', erro_provisionamento = $3
               where id = $1::uuid and id_escritorio = $2::uuid and id_agente is null""", id_ativado, ctx.escritorio(), str(erro.detail)[:500])
        raise


@api.post("/produtos-ativados/{id_ativado}/sincronizar")
@registrado("produto.sincronizado", "Produto sincronizado", referencia=lambda a: a["id_ativado"], payload=_payload_ativar,
            resultado=_resultado_ativar)
async def sincronizar_produto(id_ativado: str, dados: Ativar, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    produto = await _ativado(_pool(pedido), ctx.escritorio(), id_ativado)
    if not produto.get("id_agente"):
        raise HTTPException(409, "Este produto ainda não foi ativado.")
    return await _montar_agente(pedido, ctx, id_ativado, dados, sincronizar=True)


class MudarStatus(BaseModel):
    status: str


def _resumo_ativado(_a: dict[str, Any], r: Any) -> dict[str, Any]:
    r = r if isinstance(r, dict) else {}
    return {k: r.get(k) for k in ("id", "nome", "status", "id_agente", "arquivado") if k in r}


@api.post("/produtos-ativados/{id_ativado}/status")
@registrado(lambda a: "produto.retomado" if a["dados"].status == "ativo" else "produto.pausado",
            lambda a: "Produto ligado (IA retomada)" if a["dados"].status == "ativo" else "Produto pausado (IA pausada)",
            referencia=lambda a: a["id_ativado"], payload=lambda a: {"status": a["dados"].status}, resultado=_resumo_ativado)
async def mudar_status(id_ativado: str, dados: MudarStatus, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    if dados.status not in ("ativo", "pausado"):
        raise HTTPException(400, "Situação inválida.")
    pool = _pool(pedido)
    produto = await _ativado(pool, ctx.escritorio(), id_ativado)
    if produto.get("arquivado"):              # ligar ou pausar aqui tiraria do arquivo sem querer
        raise HTTPException(409, ARQUIVADO)
    if dados.status == "ativo" and (produto.get("precisa_ativar") or produto.get("excluido_em")):
        # Sem número (voltou da lixeira) ou ainda na lixeira: ligar aqui deixaria "ativo" um agente que não atende.
        raise HTTPException(409, SEM_NUMERO if produto.get("precisa_ativar") else "Restaure o produto antes de ativar.")
    if produto.get("id_agente"):
        await pool.execute("update agentesia_agentes set situacao = $2 where id = $1::uuid", produto["id_agente"], dados.status)
    await pool.execute("update agentesia_produtos_ativados set status = $2 where id = $1::uuid", id_ativado, dados.status)
    return await _ativado(pool, ctx.escritorio(), id_ativado)


ARQUIVADO = "Este agente está arquivado. Restaure antes de ligar."


@api.post("/produtos-ativados/{id_ativado}/arquivar")
@registrado("produto.arquivado", "Agente arquivado", referencia=lambda a: a["id_ativado"], resultado=_resumo_ativado)
async def arquivar_produto(id_ativado: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Arquivar: o agente para de atender (situacao 'arquivado', o motor só responde 'ativo'), os follow-ups
    pendentes são cancelados e o produto sai da lista principal. Diferente da lixeira, o número continua com ele."""
    pool = _pool(pedido)
    produto = await _ativado(pool, ctx.escritorio(), id_ativado)
    if not produto.get("id_agente") or produto.get("excluido_em"):
        raise HTTPException(409, "Só dá para arquivar um agente já ativado e fora da lixeira.")
    if not produto.get("arquivado"):
        async with pool.acquire() as conexao, conexao.transaction():
            await conexao.execute("update agentesia_agentes set situacao = 'arquivado' where id = $1::uuid", produto["id_agente"])
            await conexao.execute("update agentesia_produtos_ativados set status = 'pausado' where id = $1::uuid", id_ativado)
            await conexao.execute(
                """update agentesia_followups set situacao = 'cancelado', motivo = 'agente_arquivado', atualizado_em = now()
                   where situacao in ('pendente', 'reservado')
                     and (id_agente = $1::uuid or id_lead in (select id from agentesia_leads where id_agente = $1::uuid))""",
                produto["id_agente"])
        await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_produtos_ativados",
                                                id_registro=id_ativado, acao="alterou", resumo=f"Agente arquivado: {produto['nome']}")
    return await _ativado(pool, ctx.escritorio(), id_ativado)


@api.post("/produtos-ativados/{id_ativado}/desarquivar")
@registrado("produto.desarquivado", "Agente restaurado do arquivo", referencia=lambda a: a["id_ativado"],
            resultado=_resumo_ativado)
async def desarquivar_produto(id_ativado: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Restaurar do arquivo: volta pausado, no mesmo número. Quem liga é o cliente (botão ligar)."""
    pool = _pool(pedido)
    produto = await _ativado(pool, ctx.escritorio(), id_ativado)
    if produto.get("arquivado"):
        await pool.execute("update agentesia_agentes set situacao = 'pausado' where id = $1::uuid and situacao = 'arquivado'",
                           produto["id_agente"])
        await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_produtos_ativados",
                                                id_registro=id_ativado, acao="alterou", resumo=f"Agente restaurado do arquivo: {produto['nome']}")
    return await _ativado(pool, ctx.escritorio(), id_ativado)


@api.delete("/produtos-ativados/{id_ativado}")
@registrado("produto.excluido", "Produto excluído (número liberado)", referencia=lambda a: a["id_ativado"])
async def excluir_produto(id_ativado: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Exclusão definitiva: solta o número sempre. O agente é apagado se não houver conversa; com conversa ele fica
    pausado e sem número (o histórico dos leads continua apontando para ele)."""
    pool = _pool(pedido)
    produto = await _ativado(pool, ctx.escritorio(), id_ativado)
    async with pool.acquire() as conexao, conexao.transaction():
        if produto.get("id_agente"):
            tem_leads = await conexao.fetchval("select exists(select 1 from agentesia_leads where id_agente = $1::uuid)", produto["id_agente"])
            if tem_leads:
                await _soltar_canal(conexao, produto["id_agente"], "produto_excluido")
            else:
                await conexao.execute("delete from agentesia_agentes where id = $1::uuid", produto["id_agente"])
        await _tirar_contrato(conexao, ctx.escritorio(), str(produto["id"]), produto.get("id_agente"))
        await conexao.execute("delete from agentesia_produtos_ativados where id = $1::uuid", id_ativado)
    await _repo(pedido).registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_produtos_ativados",
                                            id_registro=id_ativado, acao="apagou", resumo=f"Produto excluído: {produto['nome']}")
    return {"ok": True}


# ============================================================================ números
@api.get("/canais/disponiveis")
async def canais_disponiveis(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> list[dict[str, Any]]:
    """Números de WhatsApp do escritório; disponível = nenhum agente usando (como no sistema de referência)."""
    from app.notificacoes import formatar_telefone

    linhas = await _pool(pedido).fetch(
        """select c.id, c.numero_normalizado, c.id_canal_helena, c.tipo, c.ativo, c.atualizado_em, a.id as id_agente, a.nome as agente
           from agentesia_canais c left join agentesia_v_agente_canais v on v.id_canal = c.id
           left join agentesia_agentes a on a.id = v.id_agente
           where c.id_escritorio = $1::uuid and c.ativo order by (a.id is null) desc, c.numero_normalizado""", ctx.escritorio())
    return [{"id": str(l["id"]), "numero": l["numero_normalizado"], "numero_formatado": formatar_telefone(l["numero_normalizado"]),
             "nome": None, "tipo": l["tipo"], "id_canal_helena": l["id_canal_helena"], "disponivel": l["id_agente"] is None,
             "id_agente": str(l["id_agente"]) if l["id_agente"] else None,
             "em_uso_por": str(l["id_agente"]) if l["id_agente"] else None, "em_uso_por_nome": l["agente"],
             "sincronizado_em": l["atualizado_em"].isoformat() if l["atualizado_em"] else None} for l in linhas]


# ============================================================================ biblioteca de mídia
COTA_MIDIA = 200 * 1024 * 1024
# Só o que o WhatsApp entrega como mídia: voz em ogg/opus (chega como mensagem de voz), mp3 e m4a (chegam como arquivo
# de áudio), vídeo mp4 (H.264/AAC) e imagem jpg/png. Limites do WhatsApp: áudio e vídeo até 16 MB, imagem até 5 MB.
EXTENSOES = {"audio": ("ogg", "oga", "opus", "mp3", "m4a"), "video": ("mp4",), "imagem": ("jpg", "jpeg", "png")}
LIMITES_POR_TIPO = {"audio": 16 * 1024 * 1024, "video": 16 * 1024 * 1024, "imagem": 5 * 1024 * 1024}
LIMITE_MIDIA = max(LIMITES_POR_TIPO.values())
MIMES = {"ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg", "mp3": "audio/mpeg", "m4a": "audio/mp4",
         "mp4": "video/mp4", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}
# Formatos recusados com o motivo (o WhatsApp recusa ou entrega como documento).
RECUSADOS = {
    **{e: "Áudio em .{ext} não chega como mensagem de voz: converta para .ogg (opus) para chegar como mensagem de voz; "
          ".mp3 chega como arquivo de áudio." for e in ("wav", "flac", "aac", "wma", "amr", "aiff")},
    **{e: "Vídeo em .{ext} o WhatsApp não entrega: converta para .mp4 (H.264), até 16 MB." for e in ("mov", "webm", "avi", "mkv", "3gp", "wmv")},
    **{e: "Imagem em .{ext} não é aceita: use .jpg ou .png, até 5 MB." for e in ("webp", "gif", "heic", "heif", "bmp", "tif", "tiff")},
}
NOMES_DO_TIPO = {"audio": "áudio", "video": "vídeo", "imagem": "imagem"}


def pasta_midia() -> Path:
    """Pasta do modo local (app/armazenamento.py); no modo supabase a mídia vai para o bucket."""
    return armazenamento.pasta_local()


def url_midia(caminho: str) -> str:
    return armazenamento.ArmazenamentoLocal().url_publica(caminho)


class MidiaNova(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    conteudo_base64: str = Field(min_length=4)
    mime: str | None = None


async def _uso_midia(pool: asyncpg.Pool, id_escritorio: str) -> int:
    # Áudio de voz pronta (tag voz_pronta, migração 020) é arquivo compartilhado da LawChat: não gasta a cota do escritório.
    return int(await pool.fetchval("select coalesce(sum(tamanho_bytes), 0) from agentesia_biblioteca_midia where id_escritorio = $1::uuid "
                                   "and not (coalesce(tags, '[]'::jsonb) ? 'voz_pronta')",
                                   id_escritorio) or 0)


@api.get("/midia")
async def listar_midia(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    # Os áudios da voz pronta (tag voz_pronta) não aparecem na Biblioteca: o escritório ouve e troca a voz pelo popup
    # "Áudios do agente" do benefício (decisão do dono, 29/11). As linhas continuam (a gravação 'pronta' aponta para elas).
    linhas, usado = await asyncio.gather(
        pool.fetch("select * from agentesia_biblioteca_midia where id_escritorio = $1::uuid "
                   "and not (coalesce(tags, '[]'::jsonb) ? 'voz_pronta') order by criado_em desc", ctx.escritorio()),
        _uso_midia(pool, ctx.escritorio()))
    return {"itens": _linhas(linhas), "usado_bytes": usado, "limite_bytes": COTA_MIDIA}


@api.post("/midia")
async def enviar_midia(dados: MidiaNova, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    try:
        destino_midia = armazenamento.do_ambiente()
    except armazenamento.ErroArmazenamento as erro:
        raise HTTPException(409, str(erro)) from erro
    if destino_midia.modo == "local" and not os.environ.get("AGENTESIA_URL_PUBLICA", "").strip().lower().startswith("https://"):
        # Sem o endereço público, a URL ficaria relativa ("/midia/..."): a Helena não baixa e o lead recebe o link cru.
        raise HTTPException(409, "Configure o endereço público do servidor (AGENTESIA_URL_PUBLICA, com https://) antes de "
                                 "subir mídia.")
    extensao = (dados.nome.rsplit(".", 1)[-1] if "." in dados.nome else "").lower()
    tipo = next((t for t, exts in EXTENSOES.items() if extensao in exts), None)
    if not tipo:
        raise HTTPException(400, RECUSADOS[extensao].format(ext=extensao) if extensao in RECUSADOS else
                            "Formato não aceito. Áudio (.ogg/.opus para mensagem de voz, .mp3, .m4a), vídeo (.mp4) "
                            "ou imagem (.jpg, .png).")
    try:
        bruto = base64.b64decode(dados.conteudo_base64.split(",")[-1], validate=True)
    except (binascii.Error, ValueError) as erro:
        raise HTTPException(400, "Arquivo inválido (não veio em base64).") from erro
    if len(bruto) > LIMITES_POR_TIPO[tipo]:
        raise HTTPException(413, f"Arquivo grande demais: o limite para {NOMES_DO_TIPO[tipo]} é "
                                 f"{LIMITES_POR_TIPO[tipo] // 1_048_576} MB (o WhatsApp não entrega maior).")
    if await _uso_midia(pool, ctx.escritorio()) + len(bruto) > COTA_MIDIA:
        raise HTTPException(413, "O espaço da biblioteca de mídia (200 MB) acabou. Apague arquivos antigos para enviar este.")
    nome_base = slugificar(dados.nome.rsplit(".", 1)[0]) or "arquivo"
    caminho = f"{ctx.escritorio()}/{tipo}/{uuid.uuid4().hex}-{nome_base}.{extensao}"
    mime = MIMES.get(extensao) or dados.mime or "application/octet-stream"
    try:
        url = await destino_midia.enviar(caminho, bruto, mime)
    except armazenamento.ErroArmazenamento as erro:
        raise HTTPException(502, str(erro)) from erro
    try:
        linha = await pool.fetchrow(
            """insert into agentesia_biblioteca_midia (id_escritorio, nome, tipo, url, caminho_storage, mime_type, tamanho_bytes)
               values ($1::uuid, $2, $3, $4, $5, $6, $7) returning *""",
            ctx.escritorio(), dados.nome.rsplit(".", 1)[0][:200], tipo, url, caminho, mime, len(bruto))
    except Exception:
        try:                                             # sem a linha, o arquivo ficaria órfão no bucket
            await destino_midia.apagar(caminho)
        except armazenamento.ErroArmazenamento:
            pass
        raise
    return _linha(linha)  # type: ignore[return-value]


async def _quem_usa_a_midia(pool: asyncpg.Pool, id_escritorio: str, trecho: str | None) -> str | None:
    """Nome do agente (ou produto em configuração) do escritório cujo roteiro ainda cita o arquivo: prompt das etapas,
    config do agente (regras, objeções, mídias) ou o assistente do produto. None = ninguém usa."""
    if not trecho:
        return None
    return await pool.fetchval(
        """select nome from (
             select a.nome, 1 as ordem from agentesia_agentes a
              where a.id_escritorio = $1::uuid
                and (strpos(a.config::text, $2) > 0
                     or exists (select 1 from agentesia_agente_etapas e where e.id_agente = a.id and strpos(coalesce(e.instrucao, ''), $2) > 0))
             union all
             select p.nome, 2 from agentesia_produtos_ativados p
              where p.id_escritorio = $1::uuid and p.excluido_em is null
                and (strpos(p.rascunho::text, $2) > 0 or strpos(p.objecoes::text, $2) > 0
                     or strpos(coalesce(p.regras_markdown, ''), $2) > 0 or strpos(p.conhecimento::text, $2) > 0)
           ) usos order by ordem limit 1""", id_escritorio, trecho)


class RenomearMidia(BaseModel):
    nome: str = Field(min_length=1, max_length=200)


@api.patch("/midia/{id_midia}")
async def renomear_midia(id_midia: str, dados: RenomearMidia, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    linha = await _pool(pedido).fetchrow(
        "update agentesia_biblioteca_midia set nome = $3 where id = $1::uuid and id_escritorio = $2::uuid returning *",
        id_midia, ctx.escritorio(), dados.nome.strip())
    if not linha:
        raise HTTPException(404, "Arquivo não encontrado.")
    return _linha(linha)  # type: ignore[return-value]


@api.delete("/midia/{id_midia}")
async def apagar_da_biblioteca(id_midia: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """Apagar pela Biblioteca. A gravação do roteiro (migração 019) não sai por aqui (13/12): o vínculo caía em cascata
    e a parte passava a ir em texto sem aviso (e, no áudio pós-assinatura, a ZapSign ficava com um link morto). Trocar ou
    tirar é pela tela de Áudios do agente, que cuida disso. As rotas do roteiro chamam apagar_midia direto."""
    try:
        parte = await _pool(pedido).fetchval(
            """select coalesce(p.titulo, g.chave) from agentesia_roteiro_gravacoes g
                 left join agentesia_roteiro_partes p on p.id = g.id_parte
                where g.id_midia = $1::uuid and g.id_escritorio = $2::uuid limit 1""", id_midia, ctx.escritorio())
    except (asyncpg.UndefinedTableError, asyncpg.DataError):
        parte = None
    if parte:
        raise HTTPException(409, f"Este arquivo é a gravação do roteiro (\"{parte}\"). Para trocar ou tirar, use a tela de "
                                 "Áudios do agente: apagar aqui deixaria o agente sem esse áudio.")
    return await apagar_midia(id_midia, pedido, ctx)


async def apagar_midia(id_midia: str, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _pool(pedido)
    linha = await pool.fetchrow("select url, caminho_storage from agentesia_biblioteca_midia where id = $1::uuid and id_escritorio = $2::uuid",
                                id_midia, ctx.escritorio())
    if linha and (quem := await _quem_usa_a_midia(pool, ctx.escritorio(), linha["caminho_storage"] or linha["url"])):
        # Apagar o arquivo que o roteiro ainda cita deixaria um link morto que a IA continua mandando.
        raise HTTPException(409, f"Este arquivo ainda é usado no roteiro de {quem}. Tire o link do roteiro antes de apagar.")
    if linha:
        # Mensagem Agendada (16/12): sequência, modelo ou mensagem na fila que ainda manda este arquivo.
        from app.agendador.banco import RepoAgendador
        try:
            onde = await RepoAgendador(pool).quem_usa_a_url(ctx.escritorio(), linha["url"])
        except asyncpg.UndefinedTableError:
            onde = None
        if onde:
            raise HTTPException(409, f"Este arquivo ainda é usado em {onde} (Mensagens agendadas). Troque o arquivo lá antes de apagar.")
    if linha and linha["caminho_storage"]:
        # Onde o arquivo está vem da URL gravada: bucket (mídia nova) ou disco local (mídia antiga, /midia/...).
        # Apaga o arquivo antes da linha: se o Storage falhar, a linha fica e dá para tentar de novo.
        origem = armazenamento.de_uma_midia(linha["url"])
        if origem is None:
            armazenamento.log.warning("mídia %s está num bucket sem configuração aqui: só a linha é apagada", id_midia)
        else:
            try:
                await origem.apagar(linha["caminho_storage"])
            except armazenamento.ErroArmazenamento as erro:
                raise HTTPException(502, str(erro)) from erro
    try:                                                  # o roteiro desse áudio volta para "a gravar" (migração 009)
        await pool.execute("update agentesia_roteiros set id_midia = null, status = 'a_gravar' "
                           "where id_midia = $1::uuid and id_escritorio = $2::uuid", id_midia, ctx.escritorio())
    except asyncpg.UndefinedTableError:
        pass
    await pool.execute("delete from agentesia_biblioteca_midia where id = $1::uuid and id_escritorio = $2::uuid",
                       id_midia, ctx.escritorio())
    return {"ok": True}
