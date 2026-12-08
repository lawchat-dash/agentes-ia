"""Regra do dono (07/12): o nome "LawChat" nunca sai em mensagem para o lead (resposta, follow-up, automação, modelo)."""
import pytest

from app.canal.sem_marca import sem_lawchat


@pytest.mark.parametrize("texto,esperado", [
    ("Oi, Lawchat! Passando aqui.", "Oi! Passando aqui."),
    ("Oi Lawchat, tudo bem?", "Oi, tudo bem?"),
    ("A equipe da LawChat IA te ajuda.", "A equipe te ajuda."),
    ("Veja em lawchat.com.br agora", "Veja em agora"),
    ("Oi LAW CHAT", "Oi"),
])
def test_lawchat_sai_do_texto(texto, esperado):
    assert sem_lawchat(texto) == esperado


def test_link_e_texto_sem_marca_ficam_como_estao():
    assert sem_lawchat("Link: https://app.lawchat.com.br/x ok") == "Link: https://app.lawchat.com.br/x ok"
    assert sem_lawchat("Oi, Maria! Tudo certo?") == "Oi, Maria! Tudo certo?"
    assert sem_lawchat(None) is None


async def test_envio_ao_lead_e_modelo_oficial_sem_lawchat():
    """Nome do contato "Lawchat" sem nome dito: nada com "Lawchat" sai (texto nem parâmetro do modelo oficial)."""
    from app.canal.helena_conta import HelenaConta

    enviados = []

    class Falsa(HelenaConta):
        def __init__(self):
            pass

        async def _pedir(self, metodo, caminho, **kwargs):
            enviados.append(kwargs.get("json"))
            return {"id": "m1"}

    helena = Falsa()
    await helena.enviar_no_atendimento("s1", texto="Oi, Lawchat! Passando para saber de você.")
    await helena.enviar_modelo_no_atendimento("s1", "t1", {"nome": "Lawchat"})
    assert "lawchat" not in str(enviados).lower()


def test_travessao_nunca_vai_ao_lead():
    """Pedido do dono (08/12): "Entendi — obrigada por compartilhar, Adriana." não pode sair com o travessão."""
    assert sem_lawchat("Entendi — obrigada por compartilhar, Adriana.") == "Entendi, obrigada por compartilhar, Adriana."
    assert sem_lawchat("— Oi, tudo bem?") == "Oi, tudo bem?"
    assert sem_lawchat("Renda – só eu.") == "Renda, só eu."
    assert sem_lawchat("Veja https://x.com/a—b ok") == "Veja https://x.com/a—b ok"
