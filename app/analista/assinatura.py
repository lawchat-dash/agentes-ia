"""Link assinado do analista (revisão de 16/12): sem login na Helena, quem tivesse o id da conta e o de um contato
conseguia ler a conversa e gastar o saldo do escritório. Com AGENTESIA_ANALISTA_SEGREDO, o link do painel de cada conta
leva `&assinatura=...` (HMAC do id da conta com o segredo do servidor) e o analista só responde quando a assinatura bate
com a conta pedida: o link de um escritório não abre a conversa de outro, e ninguém monta um link sem o segredo.

Gerar o pedaço do link de uma conta (o id é o companyId da Helena, o mesmo de agentesia_escritorios.id_conta_helena):
    python -m app.analista.assinatura <id_da_conta> [<id_da_conta> ...]
Sem o segredo, nada muda (compatível com o link sem assinatura).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sys


def segredo() -> str:
    return os.environ.get("AGENTESIA_ANALISTA_SEGREDO", "").strip()


def assinar(id_conta: str, chave: str | None = None) -> str:
    chave = segredo() if chave is None else chave
    return hmac.new(chave.encode(), str(id_conta).strip().lower().encode(), hashlib.sha256).hexdigest()[:32]


def confere(id_conta: str, dada: str | None) -> bool:
    """Sem segredo configurado, sempre vale. Com ele, a assinatura tem que ser a desta conta."""
    chave = segredo()
    if not chave:
        return True
    if not id_conta or not dada:
        return False
    return hmac.compare_digest(assinar(id_conta, chave), str(dada).strip().lower())


if __name__ == "__main__":
    if not segredo():
        sys.exit("Defina AGENTESIA_ANALISTA_SEGREDO (o mesmo do app analista no Easypanel).")
    for conta in sys.argv[1:] or sys.exit("Uso: python -m app.analista.assinatura <id_da_conta> [...]"):
        print(f"{conta}: acrescente ao link do painel  &assinatura={assinar(conta)}")
