"""O PDF no grupo do cliente, pelo número da LawChat (o mesmo do relatório diário: Evolution ou Z-API).

Só sai relatório fechado ("pronto") e com o PDF do texto atual, para o grupo que já está vinculado à conta no Relatório
diário. Quem manda é alguém da equipe, pelo botão; o envio automático de sábado começa desligado.
"""

from __future__ import annotations

import logging
from typing import Any

from app.relatorio_pdf import banco
from app.relatorio_pdf.tipos import nome_do_arquivo

log = logging.getLogger("agentesia.relatorio_pdf")


class ErroEnvio(Exception):
    """Mensagem pronta para a tela."""


class JaEnviado(ErroEnvio):
    """Já saiu, ou pode ter saído: só manda outra vez se a pessoa confirmar."""


async def enviar(repo: Any, id_relatorio: str, mensagem: str | None = None, id_usuario: str | None = None, automatico: bool = False, reenviar: bool = False) -> None:
    from app.gestao.relatorio_diario import ErroZapi, _cliente_zapi, _config
    pool = repo.pool
    r = await banco.abrir(pool, id_relatorio)
    if not r:
        raise ErroEnvio("Relatório não encontrado.")
    if r["situacao"] != "pronto":
        raise ErroEnvio("Feche o relatório antes de enviar.")
    if not r["id_grupo"]:
        raise ErroEnvio("Esta conta ainda não tem grupo vinculado no Relatório diário.")
    arquivo = await banco.pdf(pool, id_relatorio) if r["pdf_em_dia"] else None
    if not arquivo:
        if r["pdf_arquivado"]:
            await banco.imprimir_de_novo(pool, id_relatorio)
        raise ErroEnvio("O PDF ainda não está pronto. Espere um minuto e tente de novo.")
    texto = (mensagem if mensagem is not None else (r["analise"] or {}).get("mensagem") or "").strip()
    # Reserva antes de mandar, com a linha do relatório presa: dois cliques, duas pessoas ou dois servidores mandam uma vez só.
    async with pool.acquire() as con, con.transaction():
        agora = await con.fetchrow("select situacao, versao from agentesia_relatorios_pdf where id = $1::uuid for update", id_relatorio)
        if not agora or agora["situacao"] != "pronto" or agora["versao"] != r["versao"]:
            raise ErroEnvio("O relatório mudou agora há pouco. Confira e tente de novo.")
        ja = await con.fetchrow("""select situacao, incerto, criado_em > now() - interval '5 minutes' as agorinha from agentesia_relatorios_pdf_envios
                                    where id_relatorio = $1::uuid and (situacao <> 'erro' or incerto) order by criado_em desc limit 1""", id_relatorio)
        if ja and ja["situacao"] == "enviando" and ja["agorinha"]:
            raise JaEnviado("Este relatório está sendo enviado agora. Espere um minuto e confira o grupo.")
        if ja and not reenviar:
            raise JaEnviado("Este relatório já foi enviado, ou pode ter chegado. Confira o grupo antes de mandar outra vez.")
        id_envio = await con.fetchval(
            """insert into agentesia_relatorios_pdf_envios (id_relatorio, id_escritorio, automatico, id_grupo, nome_grupo, mensagem, id_usuario)
               values ($1::uuid, $2::uuid, $3, $4, $5, $6, $7::uuid) returning id""",
            id_relatorio, r["id_escritorio"], automatico, r["id_grupo"], r["nome_grupo"], texto or None, id_usuario)
    try:
        cliente = await _cliente_zapi(repo, await _config(pool))
        await cliente.enviar_documento(r["id_grupo"], arquivo, nome_do_arquivo(r["tipo"], (r["dados"] or {}).get("escritorio") or r["escritorio"], r["de"], r["ate"]), texto)
    except ErroZapi as erro:
        aviso = f"{erro}. Pode ter chegado: confira o grupo antes de mandar de novo." if erro.talvez_enviado else str(erro)
        await pool.execute("update agentesia_relatorios_pdf_envios set situacao = 'erro', erro = $2, incerto = $3 where id = $1", id_envio, aviso[:500], erro.talvez_enviado)
        raise ErroEnvio(f"O PDF não saiu: {aviso}") from erro
    except Exception as erro:
        await pool.execute("update agentesia_relatorios_pdf_envios set situacao = 'erro', erro = $2, incerto = true where id = $1", id_envio, type(erro).__name__)
        raise
    await pool.execute("update agentesia_relatorios_pdf_envios set situacao = 'enviado' where id = $1", id_envio)
