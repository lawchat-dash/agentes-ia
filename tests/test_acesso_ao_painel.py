"""15/12 (dono): bloco "Acesso ao painel" na conta (Superadmin). Login sem senha: e-mail + código de 6 dígitos."""
from datetime import datetime, timezone

from app.gestao.rotas_enviar_acesso import mensagem_de_acesso, situacao_de_acesso


def test_situacao_de_quem_pode_entrar():
    agora = datetime.now(timezone.utc)
    assert situacao_de_acesso({"email": "ana@x.com", "ativo": True}, agora)[0] == "entrou"
    assert situacao_de_acesso({"email": "ana@x.com", "ativo": True}, None)[0] == "nunca"
    assert situacao_de_acesso({"email": "ana@x.com", "ativo": False}, None)[0] == "inativo"
    assert situacao_de_acesso({"email": None, "ativo": True}, None)[0] == "sem_email"
    assert situacao_de_acesso({"email": "123@conta.helena.local", "ativo": True}, None)[0] == "sem_email"


def test_mensagem_explica_que_nao_tem_senha():
    texto = mensagem_de_acesso(nome="Ana Souza", escritorio="Coelho", email="ana@x.com")
    assert "Ana" in texto and "ana@x.com" in texto and "Não tem senha" in texto and "6 dígitos" in texto
