"""Migração do n8n (11/12): o que a IA lê de um lead importado."""
from datetime import datetime, timedelta, timezone

from app.banco.tipos import Mensagem
from app.cerebro.turno import Entrada, _conversa_antiga_sem_ficha, _midias_ja_enviadas, MARCA_FICHA_DA_CONVERSA_ANTIGA
from app.pipeline import _sem_eco_importado
from scripts.migrar_n8n import pecas_da_linha

T = datetime(2026, 12, 11, 15, tzinfo=timezone.utc)


def _m(autor, texto, s=0):
    return Mensagem(id=str(s), autor=autor, tipo="texto", texto=texto, texto_extraido=None, enviada_em=T + timedelta(seconds=s))


def test_chamada_de_ferramenta_nao_vai_para_a_ia():
    assert _m("ia", 'Calling desqualificado with input: {"id":"call_1"}').para_a_ia() == ""
    assert _m("lead", "Calling meu irmão").para_a_ia() == "Calling meu irmão"
    assert pecas_da_linha(1, "t", {"type": "ai", "content": 'Calling qualificado with input: {"x":1}'}) == []


def test_eco_do_webhook_sai():
    h = [_m("automacao", "Em qual mês de 2004 aconteceu o acidente?", 0), _m("ia", "Em qual mês de 2004 aconteceu o acidente?", 45),
         _m("lead", "março", 60)]
    assert [m.autor for m in _sem_eco_importado(h)] == ["ia", "lead"]


def test_midia_do_n8n_conta_como_enviada():
    e = Entrada(escritorio="E", agente="A", etapa="sdr", novas=["oi"], fatos={},
                historico=[{"autor": "você", "texto": "[Você enviou um vídeo ao lead: videoinicialPTV.]"}])
    url = "https://x.supabase.co/storage/v1/object/public/m/esc/video/abc123-videoinicialptv.mp4"
    assert url in _midias_ja_enviadas(e, {url, "https://x/outro-honorarios.ogg"})
    assert "https://x/outro-honorarios.ogg" not in _midias_ja_enviadas(e, {url, "https://x/outro-honorarios.ogg"})


def test_ficha_da_conversa_antiga_uma_vez():
    h = [{"autor": "lead", "texto": t} for t in ("oi", "foi em 2004", "era clt")]
    e = Entrada(escritorio="E", agente="A", etapa="sdr", novas=["03"], fatos={})
    assert len(_conversa_antiga_sem_ficha(e, h)) == 3
    e2 = Entrada(escritorio="E", agente="A", etapa="sdr", novas=["03"], fatos={MARCA_FICHA_DA_CONVERSA_ANTIGA: True})
    assert _conversa_antiga_sem_ficha(e2, h) == []
    e3 = Entrada(escritorio="E", agente="A", etapa="sdr", novas=["03"], fatos={"acidente_ano": 2004})
    assert _conversa_antiga_sem_ficha(e3, h) == []
