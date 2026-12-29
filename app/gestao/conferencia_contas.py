"""Conferência ao vivo das contas (Superadmin › Escritórios › "Conferir contas"): cada cliente consegue entrar e usar
o atendimento na própria conta? Roda só quando a equipe LawChat pede (não é laço de fundo).

Para cada escritório ativo, na ordem em que o cliente usa:
  conta        ligado a uma conta da plataforma (id_conta_helena)
  token        a chave da conta está salva e a plataforma aceita (lista os departamentos, só leitura)
  usuarios     há usuário ativo com e-mail (sem e-mail a aba Atendimento não abre)
  atendimento  a plataforma gera o link de entrada da aba Atendimento para um usuário do escritório
               (link de uso único, descartado aqui: nunca vai para log nem para a tela)
  mensagens    a plataforma está mandando os eventos das conversas (último recebido)

Cada item: {"codigo", "nome", "situacao": ok|aviso|erro, "detalhe"}. A conta fica "erro" se algum item der erro.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from app.canal.helena_conta import HelenaConta

TEMPO_POR_CONTA_S = 20.0
AO_MESMO_TEMPO = 4
SEM_EVENTO_AVISO_H = 72          # sem receber nenhum evento da plataforma há mais que isso: aviso


def _item(codigo: str, nome: str, situacao: str, detalhe: str) -> dict[str, str]:
    return {"codigo": codigo, "nome": nome, "situacao": situacao, "detalhe": detalhe}


def _tempo(desde: datetime | None) -> str:
    if not desde:
        return "nunca"
    horas = (datetime.now(timezone.utc) - desde).total_seconds() / 3600
    if horas < 1:
        return f"há {max(1, int(horas * 60))} min"
    if horas < 48:
        return f"há {int(horas)} h"
    return f"há {int(horas / 24)} dias"


async def conferir_uma(repo: Any, helena_url: str, esc: dict[str, Any]) -> dict[str, Any]:
    itens: list[dict[str, str]] = []
    id_esc = str(esc["id"])
    id_conta = esc.get("id_conta_helena")
    itens.append(_item("conta", "Conta da plataforma ligada", "ok" if id_conta else "erro",
                       "ligada" if id_conta else "o escritório não está ligado a uma conta da plataforma"))

    helena = None
    integracao = await repo.integracao(id_esc, "helena")
    token = await repo.ler_segredo((integracao or {}).get("id_segredo_vault")) if integracao else None
    if not token:
        itens.append(_item("token", "Chave da conta", "erro", "sem a chave da conta (Integrações › LawChat)"))
    else:
        helena = HelenaConta(token, helena_url)
        try:
            equipes = await helena.equipes()
            itens.append(_item("token", "Chave da conta", "ok", f"aceita ({len(equipes)} departamento(s))"))
        except Exception as erro:                            # noqa: BLE001  cada falha vira um item, nunca derruba a lista
            itens.append(_item("token", "Chave da conta", "erro", f"a plataforma recusou a chave ({_motivo(erro)})"))
            helena = None

    usuarios = await repo.pool.fetch(
        """select email, papel from agentesia_usuarios where id_escritorio = $1::uuid and ativo
           order by (papel = 'gestor') desc, criado_em""", id_esc)
    com_email = [u for u in usuarios if u["email"] and not str(u["email"]).endswith(".helena.local")]
    if not usuarios:
        itens.append(_item("usuarios", "Usuários", "aviso", "nenhum usuário ainda (o primeiro entra com o código)"))
    elif not com_email:
        itens.append(_item("usuarios", "Usuários", "erro", f"{len(usuarios)} usuário(s), nenhum com e-mail"))
    else:
        sem = len(usuarios) - len(com_email)
        itens.append(_item("usuarios", "Usuários", "aviso" if sem else "ok",
                           f"{len(com_email)} com e-mail" + (f", {sem} sem e-mail (não abrem o Atendimento)" if sem else "")))

    if helena and id_conta and com_email:
        try:
            resposta = await helena.login_integrado(email=str(com_email[0]["email"]).lower(), id_conta=str(id_conta),
                                                    destino="/chat2/sessions")
            ok = bool(resposta.get("urlRedirect") or resposta.get("url"))
            del resposta                                      # o link carrega um código de acesso: descartado
            itens.append(_item("atendimento", "Aba Atendimento", "ok" if ok else "erro",
                               "a plataforma gera a entrada já logada" if ok else "a plataforma não devolveu o link de entrada"))
        except Exception as erro:                            # noqa: BLE001
            itens.append(_item("atendimento", "Aba Atendimento", "erro", f"a plataforma recusou a entrada ({_motivo(erro)})"))
    else:
        itens.append(_item("atendimento", "Aba Atendimento", "aviso", "não conferida (falta conta, chave ou usuário com e-mail)"))

    ultimo = await repo.pool.fetchval(
        "select max(recebido_em) from agentesia_eventos_recebidos where id_escritorio = $1::uuid and tipo is distinct from 'atendimento'", id_esc)
    if ultimo is None:
        itens.append(_item("mensagens", "Mensagens chegando", "aviso", "nenhum evento recebido da plataforma ainda"))
    else:
        velho = (datetime.now(timezone.utc) - ultimo).total_seconds() > SEM_EVENTO_AVISO_H * 3600
        itens.append(_item("mensagens", "Mensagens chegando", "aviso" if velho else "ok", f"último evento {_tempo(ultimo)}"))

    situacao = "erro" if any(i["situacao"] == "erro" for i in itens) else \
        "aviso" if any(i["situacao"] == "aviso" for i in itens) else "ok"
    return {"id": id_esc, "nome": esc.get("nome"), "situacao": situacao, "itens": itens}


def _motivo(erro: BaseException) -> str:
    texto = str(getattr(erro, "motivo", "") or getattr(erro, "codigo", "") or type(erro).__name__)
    return texto[:120]


async def conferir_todas(repo: Any, helena_url: str, ids: list[str] | None = None) -> list[dict[str, Any]]:
    linhas = await repo.pool.fetch(
        """select id, nome, id_conta_helena from agentesia_escritorios
           where situacao = 'ativo' and ($1::uuid[] is null or id = any($1::uuid[])) order by nome""", ids or None)
    vez = asyncio.Semaphore(AO_MESMO_TEMPO)

    async def uma(esc: dict[str, Any]) -> dict[str, Any]:
        async with vez:
            try:
                return await asyncio.wait_for(conferir_uma(repo, helena_url, esc), TEMPO_POR_CONTA_S)
            except asyncio.TimeoutError:
                return {"id": str(esc["id"]), "nome": esc.get("nome"), "situacao": "erro",
                        "itens": [_item("tempo", "Plataforma", "erro", f"não respondeu em {int(TEMPO_POR_CONTA_S)} s")]}
            except Exception as erro:                        # noqa: BLE001
                return {"id": str(esc["id"]), "nome": esc.get("nome"), "situacao": "erro",
                        "itens": [_item("falha", "Conferência", "erro", _motivo(erro))]}

    resultado = await asyncio.gather(*(uma(dict(e)) for e in linhas))
    ordem = {"erro": 0, "aviso": 1, "ok": 2}
    return sorted(resultado, key=lambda r: (ordem[r["situacao"]], str(r["nome"] or "")))
