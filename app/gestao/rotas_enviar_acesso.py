"""Enviar acesso (Superadmin › Escritórios): a equipe LawChat manda ao cliente, pelo WhatsApp da LawChat, como entrar
no painel. Antes confere na conta do WTS Chat que a pessoa existe com aquele e-mail e está ativa, porque o login por
código só deixa entrar quem é usuário da conta (sem isso o código chega e a entrada é recusada).

  POST /api/admin/escritorios/{id}/enviar-acesso   {email, whatsapp, nome?, enviar}
       enviar=false: só confere e devolve a prévia da mensagem (nada sai)
       enviar=true : confere de novo e manda pelo número não oficial da LawChat (o mesmo do alerta de queda)

Só equipe LawChat (ADMIN). O envio fica no histórico (agentesia_alteracoes) sem e-mail nem telefone.
"""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.canal.helena_conta import ErroHelenaApi
from app.gestao import usuarios_helena
from app.gestao.rotas import ADMIN, Contexto, _helena_do_escritorio, _repo
from app.notificacoes import formatar_telefone, normalizar_numero

api = APIRouter(prefix="/api")


class EnviarAcesso(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    whatsapp: str = Field(min_length=10, max_length=20)
    nome: str | None = Field(default=None, max_length=120)
    enviar: bool = False


def endereco_do_painel() -> str:
    return (os.environ.get("AGENTESIA_URL_PAINEL") or "https://painel.lawchat.com.br").rstrip("/")


def mensagem_de_acesso(*, nome: str, escritorio: str, email: str) -> str:
    painel = endereco_do_painel()
    primeiro = (nome or "").strip().split(" ")[0] or "tudo bem"
    return (f"Olá, {primeiro}! 👋 Seu acesso à LawChat ({escritorio}) está liberado.\n\n"
            "*Como entrar:*\n"
            f"1. Abra {painel.replace('https://', '')}\n"
            f"2. Digite o seu e-mail: {email}\n"
            "3. Vai chegar um código de 6 dígitos do *WTS Chat*, nosso parceiro de mensagens, no seu e-mail "
            "(se não achar, olhe o spam). É só digitar o código. Não tem senha.\n\n"
            "Lá dentro, a lista *Primeiros passos* mostra o que fazer, na ordem.\n"
            f"Dúvidas: {painel.replace('https://', '')}/ajuda")


def achar_usuario(usuarios: list[dict[str, Any]], email: str) -> dict[str, Any] | None:
    alvo = email.strip().lower()
    return next((u for u in usuarios if (u.get("email") or "") == alvo), None)


@api.post("/admin/escritorios/{id_escritorio}/enviar-acesso")
async def enviar_acesso(id_escritorio: str, dados: EnviarAcesso, pedido: Request,
                        ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    email = dados.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(422, "E-mail inválido.")
    numero = normalizar_numero(dados.whatsapp)
    if not numero or len(numero) not in (12, 13):
        raise HTTPException(422, "WhatsApp inválido: use DDD + número.")
    repo = _repo(pedido)
    escritorio = await repo.escritorio(id_escritorio)
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    if escritorio.get("situacao") != "ativo":
        raise HTTPException(409, "O escritório não está ativo: o cliente não conseguiria entrar.")

    helena = await _helena_do_escritorio(pedido, repo, id_escritorio)
    try:
        usuarios = await usuarios_helena.listar(helena)
    except ErroHelenaApi as erro:
        raise HTTPException(502, f"Não consegui ler os usuários da conta no WTS Chat ({erro.motivo}).") from erro
    finally:
        fechar = getattr(getattr(helena, "_http", None), "aclose", None)
        if fechar:
            await fechar()
    usuario = achar_usuario(usuarios, email)
    if not usuario:
        return {"ok": False, "motivo": "nao_achou",
                "detalhe": f"Ninguém com o e-mail {email} na conta do WTS Chat deste escritório. Cadastre a pessoa "
                           "lá (ou corrija o e-mail) antes de mandar o acesso: sem isso o código chega e a entrada é "
                           "recusada."}
    if not usuario.get("ativo"):
        return {"ok": False, "motivo": "inativo",
                "detalhe": f"{usuario['nome']} existe na conta do WTS Chat, mas está desativado lá. Ative antes."}

    nome = (dados.nome or "").strip() or usuario["nome"]
    texto = mensagem_de_acesso(nome=nome, escritorio=escritorio["nome"], email=email)
    papel = usuario.get("papel") or "atendente"
    resposta = {"ok": True, "nome": nome, "papel": papel, "whatsapp": formatar_telefone(numero), "mensagem": texto,
                "enviado": False}
    if not dados.enviar:
        return resposta

    from app.sentinela import _enviar_pela_lawchat
    try:
        await _enviar_pela_lawchat(repo.pool, texto, [numero])
    except Exception as erro:  # noqa: BLE001 - volta para a tela como erro legível e fica no histórico
        await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio,
                                       tabela="agentesia_escritorios", id_registro=id_escritorio, acao="enviou_acesso",
                                       resumo=f"Acesso de {nome} não enviado", situacao="erro",
                                       erro=type(erro).__name__)
        raise HTTPException(502, "Não consegui mandar pelo WhatsApp da LawChat. Confira se o número da LawChat está "
                                 "conectado e tente de novo.") from erro
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio,
                                   tabela="agentesia_escritorios", id_registro=id_escritorio, acao="enviou_acesso",
                                   resumo=f"Acesso enviado para {nome} ({papel})")
    resposta["enviado"] = True
    return resposta
