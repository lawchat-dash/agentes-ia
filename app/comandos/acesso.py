"""Quem usa o painel de comandos: só a equipe LawChat, conferido no servidor a CADA pedido.

O id da conta diz de quem é a conversa, não quem está na tela: a equipe do escritório abre a mesma conta na Helena. Por
isso a pessoa entra com o e-mail e a senha dela do superadmin, uma vez por navegador. O token:
  - é assinado com um segredo derivado do das sessões: a sessão do painel (a do cliente ou a de suporte) não vale aqui, e
    este token não abre o painel;
  - leva uma marca da senha: trocar a senha ou desativar a pessoa derruba o acesso na hora;
  - não leva papel nem nome: quem manda é o cadastro, relido do banco a cada pedido (sem o cache do painel).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from typing import Any

from app.gestao import seguranca
from app.gestao.rotas import PAPEIS_LAWCHAT

DURACAO_S = 12 * 3600
DURACAO_GUARDADA_S = 7 * 24 * 3600            # "Manter conectado por 7 dias neste computador"

ENTRE = "Entre com o seu acesso da equipe LawChat."
SO_LAWCHAT = "Este painel é só da equipe LawChat."
ERRADO = "E-mail ou senha incorretos."
SENHA_PROVISORIA = "Sua senha ainda é a provisória. Entre no painel da LawChat, crie a sua senha e volte aqui."

_SELECT = "select id::text, nome, email, papel, ativo, senha_hash, trocar_senha from agentesia_usuarios where "


class SemAcesso(Exception):
    def __init__(self, status: int, texto: str) -> None:
        super().__init__(texto)
        self.status, self.texto = status, texto


def _assinador(geral: seguranca.Assinador) -> seguranca.Assinador:
    return seguranca.Assinador(hmac.new(geral._segredo, b"painel-de-comandos", hashlib.sha256).hexdigest())


def _marca(senha_hash: str | None) -> str:
    return hashlib.sha256((senha_hash or "").encode()).hexdigest()[:20]


async def entrar(pool: Any, geral: seguranca.Assinador, email: str, senha: str, *,
                 guardar: bool = False) -> tuple[str, dict[str, Any]]:
    """(token, pessoa). A senha LawChat da conta, que abre o usuário do cliente no painel, não vale aqui: só a da pessoa."""
    linha = await pool.fetchrow(_SELECT + "email = $1", email.strip().lower())
    # O scrypt leva dezenas de milissegundos: fora do laço, para não segurar o painel.
    if not linha or not linha["ativo"] or not await asyncio.to_thread(seguranca.conferir_senha, senha, linha["senha_hash"]):
        raise SemAcesso(401, ERRADO)
    if linha["papel"] not in PAPEIS_LAWCHAT:
        raise SemAcesso(403, SO_LAWCHAT)
    if linha["trocar_senha"]:
        raise SemAcesso(403, SENHA_PROVISORIA)
    token = _assinador(geral).criar(f"{linha['id']}.{_marca(linha['senha_hash'])}",
                                    DURACAO_GUARDADA_S if guardar else DURACAO_S)
    return token, _pessoa(linha)


async def conferir(pool: Any, geral: seguranca.Assinador, cabecalho: str | None) -> dict[str, Any]:
    """A pessoa do token (Authorization: Bearer ...), relida do banco. SemAcesso se não puder."""
    tipo, _, token = (cabecalho or "").partition(" ")
    sessao = _assinador(geral).ler(token.strip()) if tipo.lower() == "bearer" and token.isascii() else None
    if sessao is None:
        raise SemAcesso(401, ENTRE)
    id_usuario, _, marca = sessao.id_usuario.partition(".")
    linha = await pool.fetchrow(_SELECT + "id = $1::uuid", id_usuario)
    if not linha or not linha["ativo"] or not hmac.compare_digest(marca, _marca(linha["senha_hash"])):
        raise SemAcesso(401, "Seu acesso mudou. Entre de novo.")
    if linha["papel"] not in PAPEIS_LAWCHAT:
        raise SemAcesso(403, SO_LAWCHAT)
    return _pessoa(linha)


def _pessoa(linha: Any) -> dict[str, Any]:
    return {"id": linha["id"], "nome": linha["nome"], "email": linha["email"], "papel": linha["papel"]}
