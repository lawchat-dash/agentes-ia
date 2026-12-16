"""Passo "login_integrado" da ativação (dono, 16/12, Gasparotto): confere se a Central abre dentro do painel e diz o que
falta (IP na chave + liberação da WTS). O link de entrada é descartado e nunca aparece no detalhe."""
import asyncio

from app.canal.helena_conta import ErroHelenaApi
from app.gestao import onboarding


class HelenaFalsa:
    def __init__(self, resposta=None, erro=None):
        self.resposta, self.erro, self.pedidos = resposta, erro, []

    async def login_integrado(self, *, email, id_conta, destino=None):
        self.pedidos.append((email, id_conta, destino))
        if self.erro:
            raise self.erro
        return self.resposta


def conferir(helena):
    return asyncio.run(onboarding.conferir_login_integrado(helena, "conta-1"))


def test_liberado_descarta_o_link():
    h = HelenaFalsa(resposta={"urlRedirect": "https://web.helena.run/auth/external-login?code=segredo"})
    situacao, detalhe = conferir(h)
    assert situacao == "ok" and "segredo" not in detalhe and "liberado" in detalhe
    assert h.pedidos == [("admin@lawchat.com.br", "conta-1", "/chat2/sessions")]


def test_sem_login_integrado_diz_o_ip_e_a_wts(monkeypatch):
    monkeypatch.setenv("AGENTESIA_IP_SERVIDOR", "10.0.0.9")
    erro = ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"EXTERNAL_LOGIN_SETUP","text":"x"}', 400)
    situacao, detalhe = conferir(HelenaFalsa(erro=erro))
    assert situacao == "aviso" and "10.0.0.9" in detalhe and "WTS" in detalhe and "IA LawChat" in detalhe


def test_ip_padrao():
    erro = ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"EXTERNAL_LOGIN_SETUP"}', 400)
    assert "177.7.60.91" in conferir(HelenaFalsa(erro=erro))[1]


def test_email_fora_da_conta_prova_que_esta_liberado():
    erro = ErroHelenaApi("erro_helena", 'HTTP 400: {"key":"OTP_USER_NOT_FOUND"}', 400)
    assert conferir(HelenaFalsa(erro=erro))[0] == "ok"


def test_falha_qualquer_vira_aviso_sem_travar():
    situacao, _ = conferir(HelenaFalsa(erro=RuntimeError("caiu")))
    assert situacao == "aviso"
    assert "login_integrado" not in onboarding.OBRIGATORIOS
