"""11/12 (dono): mídia de lead que a IA não vai atender não é lida (nem cobrada)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.pipeline import Atendimento

P = object.__new__(Atendimento)
ESC = SimpleNamespace(config={})
AG = SimpleNamespace(modo="producao", numeros_teste=[], config={})


def _lead(**k):
    return SimpleNamespace(**{"estado": "ativo", "pausado_ate": None, "telefone": "5531999999999", **k})


def test_ia_nao_atende():
    assert P._ia_nao_atende(ESC, AG, _lead()) is None
    assert P._ia_nao_atende(ESC, None, _lead()) == "canal_sem_agente"
    assert P._ia_nao_atende(ESC, SimpleNamespace(modo="teste", numeros_teste=["5531000000000"], config={}), _lead()) == "modo_teste"
    assert P._ia_nao_atende(ESC, AG, _lead(estado="encerrado")) == "lead_encerrado"
    assert P._ia_nao_atende(ESC, AG, _lead(estado="pausado")) == "ia_desligada"
    # pausa com hora para voltar: lê (a IA usa na volta)
    volta = datetime.now(timezone.utc) + timedelta(hours=1)
    assert P._ia_nao_atende(ESC, AG, _lead(estado="pausado", pausado_ate=volta)) is None
