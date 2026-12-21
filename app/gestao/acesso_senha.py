"""Senha provisória por conta (dono, 15/12).

Cada escritório tem UMA senha provisória, guardada no cofre (vault) e mostrada só para a equipe LawChat em
Superadmin › Contas › Acesso ao painel. Todos os usuários da conta entram com o próprio e-mail e essa senha; no
primeiro acesso o painel obriga a criar uma senha própria (trocar_senha). Quem já tem senha própria não muda.

A sincronização de usuários (SincronizadorUsuarios, a cada AGENTESIA_SYNC_USUARIOS_H horas, padrão 6) traz para o
painel os usuários novos da conta de atendimento e já dá a eles a senha provisória da conta, se ela existir.
O login por código (sem senha) continua valendo para todos.

Senha LawChat (dono, 21/12): cada conta tem também UMA senha só da equipe LawChat (cofre, chave própria). Com ela, a
equipe entra no usuário de qualquer pessoa daquela conta (e-mail da pessoa + senha LawChat) para manutenção e orientação.
Não troca nem mostra a senha da pessoa, não pede senha nova, não conta como acesso dela, vale 4 horas e fica no histórico.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from typing import Any

from app.gestao import seguranca

CHAVE = "id_segredo_senha_provisoria"
CHAVE_LAWCHAT = "id_segredo_senha_lawchat"
PREFIXO_LAWCHAT = "LawChat-"
DURACAO_SUPORTE_S = 4 * 3600
_LETRAS = "ABCDEFGHJKMNPQRSTUVWXYZ"            # sem I, L e O (não confundem com 1 e 0)
log = logging.getLogger("agentesia.acesso_senha")


def gerar() -> str:
    """Fácil de ditar e de digitar, sem caracteres parecidos: Law-4821-KQ7M."""
    numeros = f"{secrets.randbelow(9000) + 1000}"
    resto = "".join(secrets.choice(_LETRAS + "23456789") for _ in range(4))
    return f"Law-{numeros}-{resto}"


def gerar_lawchat() -> str:
    """LawChat-XXXX-XXXX-XXXX-XXXX: só se copia e cola, então é longa (abre qualquer usuário da conta)."""
    return PREFIXO_LAWCHAT + "-".join("".join(secrets.choice(_LETRAS + "23456789") for _ in range(4)) for _ in range(4))


async def conferir_lawchat(repo: Any, id_escritorio: str | None, digitada: str) -> bool:
    """A senha digitada é a senha LawChat desta conta? Só lê o cofre quando o formato bate."""
    if not id_escritorio or not digitada.startswith(PREFIXO_LAWCHAT):
        return False
    certa = await repo.ler_segredo(await repo.pool.fetchval(
        "select config->>$2 from agentesia_escritorios where id = $1::uuid", id_escritorio, CHAVE_LAWCHAT))
    return bool(certa) and secrets.compare_digest(certa.encode(), digitada.encode())


async def ler(repo: Any, escritorio: dict[str, Any], chave: str = CHAVE) -> str | None:
    config = escritorio.get("config") or {}
    return await repo.ler_segredo(config.get(chave))


async def garantir(repo: Any, escritorio: dict[str, Any], *, nova: bool = False, chave: str = CHAVE) -> str:
    """A senha provisória da conta (ou a senha LawChat, com chave=CHAVE_LAWCHAT); cria (ou troca, com nova=True) e guarda no cofre."""
    config = escritorio.get("config") or {}
    atual = None if nova else await repo.ler_segredo(config.get(chave))
    if atual:
        return atual
    lawchat = chave == CHAVE_LAWCHAT
    senha = gerar_lawchat() if lawchat else gerar()
    nome = f"senha_{'lawchat' if lawchat else 'provisoria'}_{escritorio['id']}"
    id_segredo = await repo.guardar_segredo(nome, senha, config.get(chave))
    await repo.pool.execute(
        """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb) || jsonb_build_object($2::text, $3::text)
            where id = $1::uuid""", escritorio["id"], chave, id_segredo)
    escritorio["config"] = {**config, chave: id_segredo}
    return senha


async def aplicar(pool: Any, id_escritorio: str, senha: str, *, refazer_provisorias: bool) -> int:
    """Dá a senha provisória aos usuários ativos da conta que ainda não têm senha própria e marca a troca obrigatória.
    refazer_provisorias=True (botão "Liberar acesso"): também quem está com outra senha provisória ainda não trocada.
    Nunca mexe em quem já criou a própria senha nem em usuário sem e-mail de verdade (.helena.local)."""
    from app.gestao.usuarios_helena import SEM_SENHA
    hash_ = seguranca.gerar_hash(senha)
    linhas = await pool.fetch(
        """update agentesia_usuarios set senha_hash = $2, trocar_senha = true, atualizado_em = now()
            where id_escritorio = $1::uuid and ativo and email not like '%.helena.local'
              and (senha_hash = $3 or ($4 and trocar_senha))
           returning id""", id_escritorio, hash_, SEM_SENHA, refazer_provisorias)
    return len(linhas)


def situacao_da_senha(local: dict[str, Any] | None) -> str:
    """propria | provisoria | so_codigo | fora (ainda não está no painel: entra na próxima sincronização)."""
    from app.gestao.usuarios_helena import SEM_SENHA
    if not local:
        return "fora"
    if local.get("senha_hash") == SEM_SENHA:
        return "so_codigo"
    return "provisoria" if local.get("trocar_senha") else "propria"


async def sincronizar_escritorio(repo: Any, escritorio: dict[str, Any], url_helena: str,
                                 lista: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Traz os usuários da conta de atendimento para o painel, garante a senha provisória da conta (dono, 15/12: vale
    para todo mundo, sem clique) e a dá a quem ainda não tem senha. `lista` (de usuarios_helena.listar) evita ler de
    novo. None sem token."""
    from app.canal.helena_conta import HelenaConta
    from app.gestao import usuarios_helena
    if lista is None:
        integracao = await repo.integracao(escritorio["id"], "helena")
        token = await repo.ler_segredo((integracao or {}).get("id_segredo_vault"))
        if not token:
            return None
        helena = HelenaConta(token, url_helena)
        try:
            lista = await usuarios_helena.listar(helena)
        finally:
            fechar = getattr(getattr(helena, "_http", None), "aclose", None)
            if fechar:
                await fechar()
    feito = await usuarios_helena.sincronizar(repo=repo, id_escritorio=escritorio["id"], lista=lista, escritorio=escritorio)
    senha = await garantir(repo, escritorio)
    feito["com_senha_provisoria"] = await aplicar(repo.pool, escritorio["id"], senha, refazer_provisorias=False) if senha else 0
    return feito


class SincronizadorUsuarios:
    """Dono, 15/12: "a cada x hora" alinha os usuários de todas as contas ativas (uma conta por vez, sem pressa)."""

    def __init__(self, pool: Any, url_helena: str, horas: float = 6.0) -> None:
        self.pool, self.url_helena, self.horas = pool, url_helena, max(1.0, horas)

    async def uma_vez(self) -> dict[str, int]:
        from app.gestao.repositorio import RepositorioGestao
        repo = RepositorioGestao(self.pool)
        contas = await self.pool.fetch(
            "select * from agentesia_escritorios where situacao = 'ativo' and id_conta_helena is not null order by nome")
        total = {"contas": 0, "criados": 0, "desativados": 0, "com_senha_provisoria": 0, "erros": 0}
        for linha in contas:
            escritorio = dict(linha)
            if isinstance(escritorio.get("config"), str):
                import json
                escritorio["config"] = json.loads(escritorio["config"])
            escritorio["id"] = str(escritorio["id"])
            try:
                feito = await sincronizar_escritorio(repo, escritorio, self.url_helena)
            except Exception:                       # noqa: BLE001 - uma conta com problema não para as outras
                total["erros"] += 1
                log.exception("usuários de %s não sincronizados", escritorio.get("nome"))
                continue
            if feito is None:
                continue
            total["contas"] += 1
            for k in ("criados", "desativados", "com_senha_provisoria"):
                total[k] += int(feito.get(k) or 0)
            await asyncio.sleep(1.0)                # uma conta por segundo: não pesa na LawChat nem no banco
        return total

    async def rodar(self) -> None:
        await asyncio.sleep(float(os.environ.get("AGENTESIA_SYNC_USUARIOS_INICIO_S", "180")))
        while True:
            try:
                total = await self.uma_vez()
                log.info("usuários sincronizados: %s", total)
            except Exception:                       # noqa: BLE001 - tenta de novo na próxima volta
                log.exception("sincronização de usuários falhou")
            await asyncio.sleep(self.horas * 3600)
