"""A versão do código no ar, para conferir depois de publicar (a imagem não leva o git).

`python -m app.versao` no código publicado tem de dar o mesmo valor que /saude mostra em "versao"."""
from __future__ import annotations

import hashlib
from pathlib import Path


def do_codigo() -> str:
    pasta, soma = Path(__file__).resolve().parent, hashlib.sha256()
    for arquivo in sorted(pasta.rglob("*.py"), key=lambda a: a.relative_to(pasta).as_posix()):
        soma.update(arquivo.relative_to(pasta).as_posix().encode())
        soma.update(arquivo.read_bytes().replace(b"\r\n", b"\n"))         # Windows e Linux dão o mesmo valor
    return soma.hexdigest()[:10]


if __name__ == "__main__":
    print(do_codigo())
