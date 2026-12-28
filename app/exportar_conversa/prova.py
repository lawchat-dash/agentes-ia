"""Gera um PDF com a conversa inventada, com fotos, e confere que ele saiu. O Dockerfile roda isto ao montar a imagem.

    python -m app.exportar_conversa.prova [arquivo.pdf]
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

from app.exportar_conversa import conversa, exemplo, imagens, pdf


async def provar() -> bytes:
    from pypdf import PdfReader

    caso = exemplo.com_ia()
    falas = conversa.montar(caso["itens"], nome_contato="Conceição Araújo", equipe=conversa.Equipe(exemplo.ATENDENTES),
                            do_banco=caso["banco"])
    async with exemplo.http_de_mentira() as http:
        fotos, fora = await imagens.preparar(falas, http, conferir=exemplo.sempre_publico)
    pronto = await asyncio.to_thread(pdf.gerar, falas, pdf.Capa(escritorio=exemplo.ESCRITORIO, contato="Conceição Araújo"),
                                     fotos, exemplo.BRASILIA)
    paginas = [p.extract_text() for p in PdfReader(io.BytesIO(pronto)).pages]
    assert fora == 0 and "Conceição Araújo" in paginas[0] and f"Página {len(paginas)} de {len(paginas)}" in paginas[-1]
    return pronto


if __name__ == "__main__":
    feito = asyncio.run(provar())
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_bytes(feito)
    print(f"PDF de prova: {len(feito) // 1024} KB")
