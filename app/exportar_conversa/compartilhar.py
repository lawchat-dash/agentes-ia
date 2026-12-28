"""O "Copiar link": um endereço que abre a conversa exportada sem passar pela Helena (dono, 28/12).

O link leva tudo dentro, cifrado (AES-GCM): a conta, o atendimento, o que foi escolhido na tela e a hora. Quem recebe não
consegue ler os ids, trocar o período nem criar outro link; e nada da conversa fica guardado por causa dele. Ao abrir, o PDF
é feito de novo só com o que existia quando o link foi criado. Vale DIAS dias.
A chave sai da AGENTESIA_BANCO_URL (nada a configurar): trocar a senha do banco invalida os links já enviados.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DIAS = 30
MAXIMO = 1500
_MARCA = b"exportar:1"


@dataclass(frozen=True)
class Compartilhada:
    conta: str
    sessao: str
    criado: datetime                     # nada depois desta hora entra no PDF
    escopo: str = "completa"
    de: date | None = None
    ate: date | None = None
    fotos: bool = True
    marcar_ia: bool = True
    nome: str = ""

    @property
    def vence(self) -> datetime:
        return self.criado + timedelta(days=DIAS)


class Lacre:
    def __init__(self, chave: str = "") -> None:
        """Sem chave (testes e demonstração), sorteia uma: os links morrem com o app."""
        self._cifra = AESGCM(hashlib.sha256(b"lawchat-exportar-link:" + (chave or secrets.token_hex(32)).encode()).digest())

    def fechar(self, c: Compartilhada) -> str:
        dados = json.dumps([c.conta, c.sessao, int(c.criado.timestamp()), c.escopo, c.de and c.de.isoformat(),
                            c.ate and c.ate.isoformat(), int(c.fotos), int(c.marcar_ia), c.nome],
                           ensure_ascii=False, separators=(",", ":")).encode()
        sorte = secrets.token_bytes(12)
        return base64.urlsafe_b64encode(sorte + self._cifra.encrypt(sorte, dados, _MARCA)).decode().rstrip("=")

    def abrir(self, codigo: str) -> Compartilhada | None:
        """None quando não fui eu que fiz, ou mexeram nele."""
        if not codigo or len(codigo) > MAXIMO:
            return None
        try:
            bruto = base64.b64decode(codigo + "=" * (-len(codigo) % 4), altchars=b"-_", validate=True)
            conta, sessao, criado, escopo, de, ate, fotos, ia, nome = json.loads(self._cifra.decrypt(bruto[:12], bruto[12:], _MARCA))
        except (ValueError, InvalidTag):
            return None
        return Compartilhada(conta, sessao, datetime.fromtimestamp(criado, timezone.utc), escopo,
                             date.fromisoformat(de) if de else None, date.fromisoformat(ate) if ate else None,
                             bool(fotos), bool(ia), nome)
