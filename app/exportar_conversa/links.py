"""O link do botão de cada conta, já assinado. Rodar no console do app no Easypanel (lá estão o segredo e o banco):

    python -m app.exportar_conversa.links https://exportar.seudominio.com.br
    python -m app.exportar_conversa.links https://exportar.seudominio.com.br <id_da_conta> [<id_da_conta> ...]

Sem ids, lista todas as contas ativas do plano Ouro em diante. O link é da conta: no botão de uma, o de outra não abre.
Com AGENTESIA_EXPORTAR_CHAVE no lugar do segredo, sai um link só, igual para todas as contas.
"""

from __future__ import annotations

import asyncio
import re
import sys
from urllib.parse import quote

from app.exportar_conversa import acesso

CAMPOS = "id_da_conta={conta}&id_do_atendimento={{sessionId}}&id_do_usuario={{userId}}&assinatura={assinatura}"


def link(dominio: str, id_conta: str) -> str:
    """O id da conta vai escrito (não depende do botão trocar o campo); o do atendimento é o botão que preenche."""
    return f"{dominio.rstrip('/')}/?" + CAMPOS.format(conta=id_conta.strip().lower(), assinatura=acesso.assinar(id_conta))


def link_unico(dominio: str) -> str:
    """Um botão igual para todas as contas: aqui o id da conta também é o botão que preenche."""
    return (f"{dominio.rstrip('/')}/?id_da_conta={{companyId}}&id_do_atendimento={{sessionId}}&id_do_usuario={{userId}}"
            f"&chave={quote(acesso.chave_unica(), safe='')}")


async def _contas() -> list[dict[str, str]]:
    from app import config
    from app.exportar_conversa.banco import LeitorExportar, abrir_pool, fechar_pool

    url = config.carregar().banco_url
    if not url:
        sys.exit("AGENTESIA_BANCO_URL não configurada: rode no console do app no Easypanel, ou passe o id da conta.")
    pool = await abrir_pool(url)
    try:
        return await LeitorExportar(pool).contas_liberadas()
    finally:
        await fechar_pool(pool)


def principal(argumentos: list[str]) -> None:
    if not argumentos or not argumentos[0].startswith("https://"):
        sys.exit("Uso: python -m app.exportar_conversa.links https://<domínio do app> [<id_da_conta> ...]")
    if not acesso.configurado():
        sys.exit("Defina AGENTESIA_EXPORTAR_SEGREDO (ou AGENTESIA_EXPORTAR_CHAVE) no app antes de gerar os links.")
    if not acesso.segredo():
        print(f"Link único, igual para todas as contas\n  {link_unico(argumentos[0])}\n")
        return
    if errados := [c for c in argumentos[1:] if not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", c)]:
        sys.exit(f"Id de conta com letra faltando ou sobrando: {errados[0]}. Copie de novo do painel.")
    contas = [{"nome": "Conta", "id_conta": c, "plano": ""} for c in argumentos[1:]] or asyncio.run(_contas())
    for conta in contas:
        print(f"{conta['nome']}{' (' + conta['plano'] + ')' if conta['plano'] else ''}\n  {link(argumentos[0], conta['id_conta'])}\n")


if __name__ == "__main__":
    principal(sys.argv[1:])
