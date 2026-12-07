"""O sistema manda o áudio e o vídeo de como assinar antes do link (validação de 27/11)."""
from app.contrato import dados as cdados

ROTEIRO = """# CONTEXTO

Fala da assinatura. https://x.supabase.co/storage/v1/object/public/agent-media/a/audio/1-fora.ogg

---

# PRIMEIRA MENSAGEM DESTA ETAPA

Se ainda não estiverem no histórico, envie cada mídia sozinha:

https://x.supabase.co/storage/v1/object/public/agent-media/a/audio/2-como-assinar.ogg

https://x.supabase.co/storage/v1/object/public/agent-media/a/video/3-video-assinar.mp4

Depois: "Conseguiu abrir o link certinho?"

---

# OBJETIVO
https://x.supabase.co/storage/v1/object/public/agent-media/a/audio/4-outro.ogg
"""


def test_pega_so_as_midias_da_secao_na_ordem():
    assert cdados.midias_de_como_assinar(ROTEIRO) == [
        "https://x.supabase.co/storage/v1/object/public/agent-media/a/audio/2-como-assinar.ogg",
        "https://x.supabase.co/storage/v1/object/public/agent-media/a/video/3-video-assinar.mp4"]


def test_sem_secao_ou_sem_arquivo_nao_manda_nada():
    assert cdados.midias_de_como_assinar("# CONTEXTO\nnada") == []
    assert cdados.midias_de_como_assinar("### Primeira mensagem desta etapa\n\n[[audio:Como Fazer a Assinatura]]\n") == []
    assert cdados.midias_de_como_assinar(None) == []


def test_texto_do_link_com_midia():
    texto = cdados.texto({}, "link_com_midia", link="https://zapsign/x")
    assert "https://zapsign/x" in texto and "vídeo acima" in texto


def test_marcador_do_roteiro_vira_a_midia_de_hoje(monkeypatch):
    """Áudios dinâmicos (021): o roteiro guarda [[audio:Nome]]; o sistema troca pela mídia de hoje do escritório antes
    de mandar. Antes saía só o texto do link (07/12)."""
    import asyncio, json
    from app.acoes import Executor
    from app.gestao import midias_do_roteiro

    instrucao = ("# MÍDIAS DE COMO ASSINAR\n\n[[audio:Como Fazer a Assinatura]]\n\n"
                 "[[audio:Vídeo Como Fazer a Assinatura]]\n\n# OBJETIVO\n[[audio:Honorários]]\n")

    class Pool:
        async def fetchrow(self, sql, *args):
            return {"instrucao": instrucao, "id_escritorio": "e1",
                    "config": json.dumps({"catalogo": {"id_produto_biblioteca": "p1"}})}

    async def mapa(pool, id_escritorio, id_produto):
        assert (id_escritorio, id_produto) == ("e1", "p1")
        return {"como fazer a assinatura": "https://x.supabase.co/storage/v1/object/public/m/audio/a.ogg",
                "video como fazer a assinatura": "https://x.supabase.co/storage/v1/object/public/m/video/v.mp4",
                "honorarios": "https://x.supabase.co/storage/v1/object/public/m/audio/h.ogg"}

    monkeypatch.setattr(midias_do_roteiro, "midias_do_roteiro", mapa)
    executor = Executor.__new__(Executor)
    executor._pool = Pool()
    assert asyncio.run(executor._midias_do_link({"id_agente": "00000000-0000-0000-0000-000000000001"})) == [
        "https://x.supabase.co/storage/v1/object/public/m/audio/a.ogg",
        "https://x.supabase.co/storage/v1/object/public/m/video/v.mp4"]
