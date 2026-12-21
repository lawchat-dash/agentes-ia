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


def mensagem_de_acesso(*, nome: str, escritorio: str, email: str, senha: str | None = None) -> str:
    """Com `senha` (a provisória da conta, dono 15/12): entra com e-mail + senha e troca no primeiro acesso.
    Sem ela: entra com o código que chega no e-mail."""
    painel = endereco_do_painel()
    primeiro = (nome or "").strip().split(" ")[0] or "tudo bem"
    if senha:
        return (f"Olá, {primeiro}! 👋 Seu acesso à LawChat ({escritorio}) está liberado.\n\n"
                "*Como entrar:*\n"
                f"1. Abra {painel.replace('https://', '')}\n"
                "2. Toque em *Entrar com senha*\n"
                f"3. E-mail: {email}\n"
                f"4. Senha provisória: *{senha}*\n\n"
                "No primeiro acesso, o painel pede para você criar a sua própria senha. "
                "Se preferir, também dá para entrar com um código de 6 dígitos que chega no seu e-mail.\n\n"
                "Lá dentro, a lista *Primeiros passos* mostra o que fazer, na ordem.\n"
                f"Dúvidas: {painel.replace('https://', '')}/ajuda")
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
    # 15/12 (dono): a mensagem leva a senha provisória da conta (gerada na hora, se ainda não houver). Antes, traz a
    # pessoa para o painel (sincroniza os usuários) para a senha já valer; quem tem senha própria recebe o código.
    from app.gestao import acesso_senha
    senha: str | None = None
    try:
        senha = await acesso_senha.garantir(repo, escritorio)
        await acesso_senha.sincronizar_escritorio(repo, escritorio, pedido.app.state.cfg.helena_url)
        local = await repo.pool.fetchrow(
            "select senha_hash, trocar_senha from agentesia_usuarios where email = $1 and id_escritorio = $2::uuid",
            email, id_escritorio)
        if acesso_senha.situacao_da_senha(dict(local) if local else None) != "provisoria":
            senha = None                     # já tem senha própria (ou ficou fora): vai com o código, que sempre funciona
    except Exception:  # noqa: BLE001 - sem a senha, a mensagem explica o código
        senha = None
    texto = mensagem_de_acesso(nome=nome, escritorio=escritorio["nome"], email=email, senha=senha)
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


SUPORTE_LAWCHAT = os.environ.get("AGENTESIA_HELENA_EMAIL_SUPORTE", "admin@lawchat.com.br").strip().lower()


def situacao_de_acesso(u: dict[str, Any], ultimo: Any) -> tuple[str, str]:
    """(código, texto) de quem pode entrar no painel: o login é e-mail + código, sem senha."""
    email = (u.get("email") or "").strip().lower()
    if not email or email.endswith(".helena.local"):
        return "sem_email", "Sem e-mail no cadastro: não consegue entrar"
    if not u.get("ativo"):
        return "inativo", "Desativado na conta: não consegue entrar"
    if ultimo:
        return "entrou", "Já entrou no painel"
    return "nunca", "Pode entrar, ainda não entrou"


@api.get("/admin/escritorios/{id_escritorio}/acessos")
async def listar_acessos(id_escritorio: str, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Quem pode entrar no painel deste escritório (dono, 15/12): os usuários da conta de atendimento, com e-mail, papel
    e se já entrou. Não existe senha: a pessoa digita o e-mail e recebe um código de 6 dígitos."""
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    repo = _repo(pedido)
    escritorio = await repo.escritorio(id_escritorio)
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    base = {"painel": endereco_do_painel(), "escritorio": escritorio["nome"], "ativo": escritorio.get("situacao") == "ativo"}
    if not escritorio.get("id_conta_helena"):
        return {**base, "usuarios": [], "erro": "A conta ainda não está ligada à plataforma de atendimento."}
    try:
        helena = await _helena_do_escritorio(pedido, repo, id_escritorio)
    except HTTPException as erro:
        return {**base, "usuarios": [], "erro": str(erro.detail)}
    try:
        usuarios = await usuarios_helena.listar(helena)
    except ErroHelenaApi as erro:
        return {**base, "usuarios": [], "erro": f"Não consegui ler os usuários da conta ({erro.motivo})."}
    finally:
        fechar = getattr(getattr(helena, "_http", None), "aclose", None)
        if fechar:
            await fechar()
    from app.gestao import acesso_senha
    # 15/12 (dono: "coloque para todo mundo"): abrir a conta já traz os usuários e dá a senha provisória a quem não
    # tem. Se der problema, a lista aparece do mesmo jeito.
    try:
        await acesso_senha.sincronizar_escritorio(repo, escritorio, pedido.app.state.cfg.helena_url, lista=usuarios)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger("agentesia.acesso").exception("acesso de %s não sincronizado", escritorio.get("nome"))
    locais = {r["email"]: dict(r) for r in await repo.pool.fetch(
        """select lower(email) as email, ultimo_acesso_em, senha_hash, trocar_senha from agentesia_usuarios
            where id_escritorio = $1::uuid and email is not null""", id_escritorio)}
    senha = await acesso_senha.ler(repo, escritorio)
    saida = []
    for u in usuarios:
        email = (u.get("email") or "").strip().lower()
        if email == SUPORTE_LAWCHAT:
            continue                                   # o usuário da equipe LawChat existe em toda conta
        local = locais.get(email)
        ultimo = (local or {}).get("ultimo_acesso_em")
        codigo, texto = situacao_de_acesso(u, ultimo)
        senha_dele = acesso_senha.situacao_da_senha(local)
        saida.append({"nome": u.get("nome"), "email": email or None, "papel": u.get("papel") or "atendente",
                      "situacao": codigo, "situacao_texto": texto, "senha": senha_dele,
                      "ultimo_acesso_em": ultimo.isoformat() if ultimo else None,
                      "mensagem": mensagem_de_acesso(nome=u.get("nome") or "", escritorio=escritorio["nome"], email=email,
                                                     senha=senha if senha_dele == "provisoria" else None)
                      if codigo in ("entrou", "nunca") else None})
    ordem = {"entrou": 1, "nunca": 0, "inativo": 2, "sem_email": 3}
    saida.sort(key=lambda x: (ordem[x["situacao"]], x["papel"] != "gestor", (x["nome"] or "").lower()))
    return {**base, "usuarios": saida, "erro": None, "senha_provisoria": senha}


class SenhaLawChat(BaseModel):
    nova: bool = False


@api.post("/admin/escritorios/{id_escritorio}/acessos/senha-lawchat")
async def senha_lawchat(id_escritorio: str, dados: SenhaLawChat, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Senha LawChat da conta (dono, 21/12): criada no primeiro pedido, trocada com nova=True (a antiga para de valer).
    Só sai do cofre quando a equipe pede, e cada pedido fica no histórico (sem a senha)."""
    from app.gestao import acesso_senha
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    repo = _repo(pedido)
    escritorio = await repo.escritorio(id_escritorio)
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    senha = await acesso_senha.garantir(repo, escritorio, nova=dados.nova, chave=acesso_senha.CHAVE_LAWCHAT)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=None, tabela="agentesia_escritorios",
                                   id_registro=id_escritorio, acao="senha_lawchat",
                                   resumo=("Gerou uma senha LawChat nova: " if dados.nova else "Viu a senha LawChat: ") + escritorio["nome"])
    return {"senha": senha, "vale_horas": acesso_senha.DURACAO_SUPORTE_S // 3600}


class Liberar(BaseModel):
    nova: bool = False


@api.post("/admin/escritorios/{id_escritorio}/acessos/liberar")
async def liberar_acessos(id_escritorio: str, dados: Liberar, pedido: Request, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    """Liberar acesso para todos (dono, 15/12): gera a senha provisória da conta (ou uma nova), traz os usuários da conta
    para o painel e dá a senha a todos que ainda não criaram a própria. No primeiro acesso, cada um cria a sua."""
    from app.gestao import acesso_senha
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", id_escritorio):
        raise HTTPException(404, "Escritório não encontrado.")
    repo = _repo(pedido)
    escritorio = await repo.escritorio(id_escritorio)
    if not escritorio:
        raise HTTPException(404, "Escritório não encontrado.")
    senha = await acesso_senha.garantir(repo, escritorio, nova=dados.nova)
    try:
        feito = await acesso_senha.sincronizar_escritorio(repo, escritorio, pedido.app.state.cfg.helena_url)
    except ErroHelenaApi as erro:
        raise HTTPException(502, f"Não consegui ler os usuários da conta ({erro.motivo}).") from erro
    if feito is None:
        raise HTTPException(409, "A conta não tem o token da plataforma de atendimento: cadastre em Integrações.")
    aplicados = await acesso_senha.aplicar(repo.pool, id_escritorio, senha, refazer_provisorias=True)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=id_escritorio, tabela="agentesia_usuarios",
                                   id_registro=id_escritorio, acao="liberou_acesso",
                                   resumo=f"Senha provisória {'nova ' if dados.nova else ''}da conta para {aplicados} usuário(s)")
    return {"ok": True, "aplicados": aplicados, "criados": feito.get("criados", 0)}
