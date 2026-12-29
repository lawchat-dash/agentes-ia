"""Grupo de alerta por conta (dono, 17/12; migração 033).

Cada conta tem UM grupo de WhatsApp, criado pelo número da LawChat (a instância da Z-API do relatório diário):
"Alerta de Contrato | <escritório>", com a foto da LawChat (app/recursos/grupo_alerta.jpg), a descrição explicando
o grupo e o link de convite. A LawChat é a dona; o titular entra como participante e convida a equipe pelo link
(o painel mostra o link e adiciona membros por número). Todos os avisos da conta saem no grupo, sempre pelo número
da LawChat: vale para canal oficial e não oficial (a Helena não manda bem em grupo e o oficial não manda aviso).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from app import notificacoes

log = logging.getLogger("agentesia.grupo_alerta")

FOTO = Path(__file__).parent / "recursos" / "grupo_alerta.jpg"
PREFIXO_NOME = "Alerta de Contrato | "
MAX_NOME = 100            # limite do WhatsApp para o nome do grupo
MAX_MEMBROS_POR_VEZ = 20
# Números da equipe LawChat que entram em TODO grupo como admin (dono, 17/12: "coloque o 3140035627 como admin").
# AGENTESIA_GRUPO_ALERTA_ADMINS (vírgula) troca a lista sem mexer no código.
ADMINS_PADRAO = ("553140035627",)


def admins_lawchat() -> list[str]:
    import os
    bruto = os.environ.get("AGENTESIA_GRUPO_ALERTA_ADMINS", "").strip()
    itens = [x for x in (bruto.split(",") if bruto else ADMINS_PADRAO)]
    return list(dict.fromkeys(n for n in (numero_valido(x) for x in itens) if n))


class SemZapi(Exception):
    """A instância da Z-API da LawChat não está conectada (Superadmin > Relatório diário)."""


def nome_do_grupo(escritorio: str | None) -> str:
    return (PREFIXO_NOME + (str(escritorio or "").strip() or "Escritório"))[:MAX_NOME]


def descricao(escritorio: str | None, link: str | None) -> str:
    linhas = [
        f"🔔 Grupo de alerta da LawChat{(' para ' + str(escritorio).strip()) if str(escritorio or '').strip() else ''}.",
        "",
        "Aqui chegam, na hora, os avisos dos seus clientes: contrato assinado, contrato em assinatura, análise "
        "manual, lead quente e os outros que você ligar em Ferramentas > Avisos no WhatsApp.",
        "",
        "👥 Pode convidar o sócio, a secretária e quem mais precisa acompanhar pelo link abaixo.",
        "⚙️ Quais avisos chegam e o texto de cada um você escolhe no painel da LawChat.",
        "🛡️ O grupo é administrado pela LawChat: não remova o número da LawChat, senão os avisos param.",
    ]
    if link:
        linhas += ["", f"🔗 Convite: {link}"]
    return "\n".join(linhas)


def foto_base64() -> str | None:
    try:
        return "data:image/jpeg;base64," + base64.b64encode(FOTO.read_bytes()).decode()
    except OSError:
        return None


def numero_valido(valor: Any) -> str | None:
    numero = notificacoes.normalizar_numero(valor) or ""
    return numero if 12 <= len(numero) <= 15 else None


class _Cofre:
    """O mínimo do repositório que o cliente da Z-API usa (ler o token do Vault) a partir do pool."""

    def __init__(self, pool: Any) -> None:
        self.pool = pool

    async def ler_segredo(self, id_segredo: str | None) -> str | None:
        if not id_segredo:
            return None
        return await self.pool.fetchval("select decrypted_secret from vault.decrypted_secrets where id = $1::uuid", id_segredo)


async def cliente(pool: Any, http: httpx.AsyncClient | None = None) -> Any:
    from app.gestao import relatorio_diario as rd

    try:
        linha = await pool.fetchrow("select * from agentesia_zapi where id = 1")
    except Exception as erro:            # tabela da 024 ausente
        raise SemZapi("a instância da Z-API ainda não está no banco") from erro
    try:
        return await rd._cliente_zapi(_Cofre(pool), dict(linha) if linha else {}, http)
    except rd.ErroZapi as erro:
        raise SemZapi(str(erro)) from erro


async def do_escritorio(pool: Any, id_escritorio: str) -> dict[str, Any] | None:
    try:
        linha = await pool.fetchrow("select * from agentesia_grupo_alerta where id_escritorio = $1::uuid", id_escritorio)
    except Exception:                    # migração 033 ainda não aplicada: segue sem grupo
        return None
    return dict(linha) if linha else None


async def grupo_ativo(pool: Any, id_escritorio: str) -> str | None:
    g = await do_escritorio(pool, id_escritorio)
    return g["id_grupo"] if g and g.get("ativo") and g.get("id_grupo") else None


async def criar(pool: Any, id_escritorio: str, *, nome_escritorio: str | None, titular: str, extras: list[str],
                id_usuario: str | None, http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Cria o grupo, põe foto e descrição (com o link) e grava o vínculo. Foto e descrição que falharem não
    desfazem o grupo: ficam marcadas (foto_ok/descricao_ok) para tentar de novo."""
    from app.gestao.relatorio_diario import ErroZapi

    zapi = await cliente(pool, http)
    criado = await zapi.criar_grupo(nome_do_grupo(nome_escritorio), list(dict.fromkeys([titular, *extras, *admins_lawchat()])))
    id_grupo = str(criado["phone"])
    link, foto_ok, descricao_ok = await _arrumar(zapi, id_escritorio, id_grupo, criado.get("invitationLink"),
                                                 lambda convite: descricao(nome_escritorio, convite))
    await pool.execute(
        """insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome, link_convite, titular, foto_ok, descricao_ok,
                                                ativo, id_usuario)
           values ($1::uuid, $2, $3, $4, $5, $6, $7, true, $8::uuid)
           on conflict (id_escritorio) do update set id_grupo = excluded.id_grupo, nome = excluded.nome,
             link_convite = excluded.link_convite, titular = excluded.titular, foto_ok = excluded.foto_ok,
             descricao_ok = excluded.descricao_ok, ativo = true, id_usuario = excluded.id_usuario, atualizado_em = now()""",
        id_escritorio, id_grupo, nome_do_grupo(nome_escritorio), link, titular, foto_ok, descricao_ok, id_usuario)
    return {"id_grupo": id_grupo, "link": link, "nao_adicionados": criado.get("phonesNotAdded") or [],
            "foto_ok": foto_ok, "descricao_ok": descricao_ok}


async def _arrumar(zapi: Any, id_escritorio: str, id_grupo: str, link: str | None, texto: Any) -> tuple[str | None, bool, bool]:
    """Grupo recém-criado: equipe LawChat como admin, link, foto e descrição. O que falhar não desfaz o grupo."""
    from app.gestao.relatorio_diario import ErroZapi

    admins = admins_lawchat()
    foto_ok = descricao_ok = False
    if admins:
        try:
            await zapi.promover_admin(id_grupo, admins)
        except ErroZapi as erro:
            log.warning("grupo de alerta %s: admin da equipe não foi promovido (%s)", id_escritorio, erro)
    try:
        if not link:
            link = await zapi.link_do_grupo(id_grupo)
    except ErroZapi as erro:
        log.warning("grupo de alerta %s: link não veio (%s)", id_escritorio, erro)
    imagem = foto_base64()
    try:
        foto_ok = bool(imagem) and await zapi.foto_do_grupo(id_grupo, imagem)
    except ErroZapi as erro:
        log.warning("grupo de alerta %s: foto falhou (%s)", id_escritorio, erro)
    try:
        descricao_ok = await zapi.descricao_do_grupo(id_grupo, texto(link))
    except ErroZapi as erro:
        log.warning("grupo de alerta %s: descrição falhou (%s)", id_escritorio, erro)
    return link, foto_ok, descricao_ok


# 29/12 (dono): a Sousa & Costa (Diamante) quer um 2º grupo só com o contrato assinado. O aviso sai nos dois grupos; os
# outros avisos, só no de sempre. Ajuste interno da conta: fica em agentesia_escritorios.config, sem tela.
CONFIG_GRUPO_ASSINADO = "grupo_contrato_assinado"
EVENTOS_DO_ASSINADO = ("contrato_assinado", "etapa:contrato_assinado")
PREFIXO_ASSINADO = "Alerta de Contrato Assinado | "


def descricao_assinado(escritorio: str | None, link: str | None) -> str:
    linhas = [f"✅ Contratos assinados{(' de ' + str(escritorio).strip()) if str(escritorio or '').strip() else ''}.", "",
              "Aqui chega só o aviso de contrato assinado, na hora. Os outros avisos continuam no grupo de alerta de sempre.", "",
              "👥 Pode convidar quem precisa acompanhar pelo link abaixo.",
              "🛡️ O grupo é administrado pela LawChat: não remova o número da LawChat, senão os avisos param."]
    return "\n".join([*linhas, *(["", f"🔗 Convite: {link}"] if link else [])])


def grupo_do_assinado(config_escritorio: dict[str, Any] | None, evento: str) -> str | None:
    grupo = (config_escritorio or {}).get(CONFIG_GRUPO_ASSINADO)
    return (str(grupo.get("id_grupo") or "") or None) if evento in EVENTOS_DO_ASSINADO and isinstance(grupo, dict) else None


async def criar_do_assinado(pool: Any, id_escritorio: str, numeros: list[str], http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Cria o 2º grupo e já o vincula. Conta que tem o grupo não ganha outro; o vínculo é gravado logo depois de criar."""
    async def gravar(dados: dict[str, Any]) -> None:
        await pool.execute("""update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || jsonb_build_object($2::text, $3::jsonb)
                              where id = $1::uuid""", id_escritorio, CONFIG_GRUPO_ASSINADO, json.dumps(dados, ensure_ascii=False))

    conta = await pool.fetchrow("select nome, config from agentesia_escritorios where id = $1::uuid", id_escritorio)
    ja = dados_json(conta["config"]).get(CONFIG_GRUPO_ASSINADO)
    if isinstance(ja, dict) and ja.get("id_grupo"):
        return {**ja, "ja_existia": True}
    zapi = await cliente(pool, http)
    nome = (PREFIXO_ASSINADO + str(conta["nome"] or "Escritório").strip())[:MAX_NOME]
    criado = await zapi.criar_grupo(nome, list(dict.fromkeys([*numeros, *admins_lawchat()])))
    grupo = {"id_grupo": str(criado["phone"]), "nome": nome, "link": criado.get("invitationLink")}
    await gravar(grupo)
    grupo["link"], foto_ok, descricao_ok = await _arrumar(zapi, id_escritorio, grupo["id_grupo"], grupo["link"],
                                                          lambda convite: descricao_assinado(conta["nome"], convite))
    await gravar(grupo)
    return {**grupo, "foto_ok": foto_ok, "descricao_ok": descricao_ok, "nao_adicionados": criado.get("phonesNotAdded") or []}


async def vincular(pool: Any, id_escritorio: str, id_grupo: str, *, nome_escritorio: str | None, titular: str | None,
                   id_usuario: str | None, http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Usa um grupo que o número da LawChat JÁ tem (equipe LawChat, dono 17/12: muitos escritórios já têm o grupo de
    alerta do n8n). Troca nome, foto e descrição para o padrão, garante a equipe LawChat como admin (e o titular, se
    informado) e grava o vínculo. Cada passo que falhar só fica marcado; o vínculo vale mesmo assim."""
    from app.gestao.relatorio_diario import ErroZapi

    zapi = await cliente(pool, http)
    nome = nome_do_grupo(nome_escritorio)
    feito: dict[str, bool] = {}

    async def passo(chave: str, chamada: Any) -> Any:
        try:
            resultado = await chamada
            feito[chave] = bool(resultado)
            return resultado
        except ErroZapi as erro:
            log.warning("grupo de alerta %s: %s falhou (%s)", id_escritorio, chave, erro)
            feito[chave] = False
            return None

    await passo("nome", zapi.renomear_grupo(id_grupo, nome))
    admins = admins_lawchat()
    novos = list(dict.fromkeys([*( [titular] if titular else []), *admins]))
    if novos:
        await passo("membros", zapi.adicionar_ao_grupo(id_grupo, novos))
    if admins:
        await passo("admin", zapi.promover_admin(id_grupo, admins))
    link = await passo("link", zapi.link_do_grupo(id_grupo))
    imagem = foto_base64()
    foto_ok = bool(imagem) and bool(await passo("foto", zapi.foto_do_grupo(id_grupo, imagem)))
    descricao_ok = bool(await passo("descricao", zapi.descricao_do_grupo(id_grupo, descricao(nome_escritorio, link))))
    await pool.execute(
        """insert into agentesia_grupo_alerta (id_escritorio, id_grupo, nome, link_convite, titular, foto_ok, descricao_ok,
                                                ativo, id_usuario)
           values ($1::uuid, $2, $3, $4, $5, $6, $7, true, $8::uuid)
           on conflict (id_escritorio) do update set id_grupo = excluded.id_grupo, nome = excluded.nome,
             link_convite = excluded.link_convite, titular = coalesce(excluded.titular, agentesia_grupo_alerta.titular),
             foto_ok = excluded.foto_ok, descricao_ok = excluded.descricao_ok, ativo = true, id_usuario = excluded.id_usuario,
             atualizado_em = now()""",
        id_escritorio, id_grupo, nome, link, titular, foto_ok, descricao_ok, id_usuario)
    return {"id_grupo": id_grupo, "nome": nome, "link": link, "passos": feito}


class ListandoGrupos(Exception):
    """A lista ainda está sendo buscada no WhatsApp."""


GRUPOS_VALEM_S = 180
ESPERA_DOS_GRUPOS_S = 12
_busca_dos_grupos: asyncio.Task[Any] | None = None
_grupos_guardados: tuple[float, list[dict[str, str]]] | None = None


async def _grupos_do_numero(pool: Any, http: httpx.AsyncClient | None = None) -> list[dict[str, str]]:
    global _busca_dos_grupos, _grupos_guardados
    if _grupos_guardados and time.monotonic() - _grupos_guardados[0] < GRUPOS_VALEM_S:
        return _grupos_guardados[1]
    if _busca_dos_grupos is None:
        zapi = await cliente(pool, http)
        if _busca_dos_grupos is None:                    # outro pedido pode ter começado enquanto lia a chave
            _busca_dos_grupos = asyncio.create_task(zapi.grupos())
    busca = _busca_dos_grupos
    prontos, _ = await asyncio.wait({busca}, timeout=ESPERA_DOS_GRUPOS_S)
    if not prontos:
        raise ListandoGrupos
    if _busca_dos_grupos is busca:
        _busca_dos_grupos = None
    grupos = busca.result()                              # ErroZapi sobe para quem pediu; a próxima vez busca de novo
    _grupos_guardados = (time.monotonic(), grupos)
    return grupos


async def grupos_da_lawchat(pool: Any, http: httpx.AsyncClient | None = None) -> list[dict[str, str]]:
    """Os grupos em que o número da LawChat está, com o escritório que já usa cada um.

    26/12: a lista leva mais de 20 s na Evolution e a tela desistia (502). A busca roda por trás, uma só por vez, e fica
    guardada por GRUPOS_VALEM_S; quem pede espera até ESPERA_DOS_GRUPOS_S e, sem resposta, recebe ListandoGrupos (a tela
    pergunta de novo)."""
    grupos = await _grupos_do_numero(pool, http)
    usados = {r["id_grupo"]: r["nome"] for r in await pool.fetch(
        """select g.id_grupo, e.nome from agentesia_grupo_alerta g join agentesia_escritorios e on e.id = g.id_escritorio""")}
    return [{**g, "usado_por": usados.get(g["id"])} for g in grupos]


async def adicionar(pool: Any, id_escritorio: str, numeros: list[str], http: httpx.AsyncClient | None = None) -> bool:
    g = await do_escritorio(pool, id_escritorio)
    if not g:
        raise LookupError("sem grupo")
    zapi = await cliente(pool, http)
    return await zapi.adicionar_ao_grupo(g["id_grupo"], numeros)


async def novo_link(pool: Any, id_escritorio: str, nome_escritorio: str | None, http: httpx.AsyncClient | None = None) -> str | None:
    """Gera outro link (o antigo para de funcionar) e atualiza a descrição com ele."""
    g = await do_escritorio(pool, id_escritorio)
    if not g:
        raise LookupError("sem grupo")
    zapi = await cliente(pool, http)
    link = await zapi.novo_link_do_grupo(g["id_grupo"])
    descricao_ok = g.get("descricao_ok")
    if link:
        try:
            descricao_ok = await zapi.descricao_do_grupo(g["id_grupo"], descricao(nome_escritorio, link))
        except Exception as erro:  # noqa: BLE001
            log.warning("grupo de alerta %s: descrição com o link novo falhou (%s)", id_escritorio, erro)
    await pool.execute("""update agentesia_grupo_alerta set link_convite = coalesce($2, link_convite), descricao_ok = $3,
                          atualizado_em = now() where id_escritorio = $1::uuid""", id_escritorio, link, bool(descricao_ok))
    return link or g.get("link_convite")


async def enviar(pool: Any, id_grupo: str, texto: str, http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    zapi = await cliente(pool, http)
    return await zapi.enviar_texto(id_grupo, texto)


def para_tela(g: dict[str, Any] | None) -> dict[str, Any] | None:
    if not g:
        return None
    return {"nome": g.get("nome"), "link": g.get("link_convite"), "ativo": bool(g.get("ativo")),
            "titular": notificacoes.formatar_telefone(g.get("titular")) if g.get("titular") else None,
            "foto_ok": bool(g.get("foto_ok")), "descricao_ok": bool(g.get("descricao_ok")),
            "criado_em": g["criado_em"].isoformat() if hasattr(g.get("criado_em"), "isoformat") else g.get("criado_em")}


def dados_json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, dict):
        return valor
    try:
        return json.loads(valor or "{}")
    except (TypeError, ValueError):
        return {}
