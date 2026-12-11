"""11/12: o aviso "🕘 Aguardando mensagem" do WhatsApp não é a equipe respondendo."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.pipeline import Atendimento

T0 = datetime(2026, 12, 11, 11, 15, tzinfo=timezone.utc)


def _m(autor, texto, minutos):
    return SimpleNamespace(autor=autor, texto=texto, tipo="texto", enviada_em=T0 + timedelta(minutes=minutos))


def test_aviso_aguardando_nao_e_resposta_da_equipe():
    aviso = _m("humano", "🕘 _Aguardando mensagem. Essa ação pode levar alguns instantes._\nSaiba mais: "
                         "https://faq.whatsapp.com/3398056720476987/", 3)
    assert not Atendimento._resposta_da_equipe(aviso, T0)


def test_fala_de_verdade_da_equipe_conta():
    assert Atendimento._resposta_da_equipe(_m("humano", "Bom dia! Vou te ligar agora para explicar.", 3), T0)
    assert not Atendimento._resposta_da_equipe(_m("humano", "Bom dia! Vou te ligar.", -3), T0)
