"""Auditoria da noite de 22/12: três casos reais anonimizados."""
from types import SimpleNamespace

from app.cerebro import contexto, resposta_curta, turno as T
from app.cerebro.extrator import normalizar

INFANTIL = SimpleNamespace(codigo="catalogo", config={"catalogo": {"slug": "bpc-loas-autismo-v2", "familia": "bpc_infantil"}})


def _e(novas, historico=(), fatos=None, etapa="sdr"):
    return T.Entrada(escritorio="e", agente="a", etapa=etapa, novas=list(novas), fatos=dict(fatos or {}),
                     historico=[{"autor": a, "texto": t} for a, t in historico])


# ---- estagiário em 2007, demitido em 2023
ESTAGIARIO = {"acidente_ano": 2007, "demissao_ano": 2023, "demissao_mes": 8, "contribuiu_por_conta_propria": "nao"}


def test_saida_depois_do_acidente_sem_vinculo_nao_da_cobertura():
    assert contexto.cobertura_na_data_do_acidente(ESTAGIARIO)[0] == "falta_saida_antes"
    assert "ANTES do acidente" in contexto.meses_entre_saida_e_acidente(ESTAGIARIO)


def test_quem_estava_de_carteira_ou_ainda_nao_respondeu_segue_como_antes():
    for f in ({**ESTAGIARIO, "vinculo_na_data": "clt"}, {k: v for k, v in ESTAGIARIO.items() if k != "contribuiu_por_conta_propria"}):
        assert contexto.cobertura_na_data_do_acidente(f)[0] == "dentro"


def test_tira_so_a_frase_que_afirma_cobertura():
    m = [{"tipo": "texto", "texto": "Entendo. Pelas datas, quando o acidente aconteceu você ainda estava protegido pelo INSS."}]
    assert T._sem_afirmar_cobertura(m)[0]["texto"] == "Entendo."
    for t in ("Você não estava coberto pelo INSS.", "Você estava coberto pelo INSS?"):
        assert T._sem_afirmar_cobertura([{"tipo": "texto", "texto": t}])[0]["texto"] == t


def test_quem_recusa_a_ia_e_quem_nao_recusa():
    assert T._recusa_a_ia(["Amanhã eu conversarei com um humano, não quero ficar repetindo para a IA"])
    assert T._recusa_a_ia(["Não quero falar com robô"])
    for fala in ("Quero falar com uma pessoa", "Não quero falar agora, ia sair", "Você é um robô?", "Não quero conversar por telefone"):
        assert not T._recusa_a_ia([fala]), fala


# ---- doença nos rins e "Sim isso" a uma pergunta com duas opções
DUPLA = ("você", "O trabalho contribuiu para o problema nos rins ou os sintomas só apareceram enquanto você estava trabalhando?")
RINS = ("lead", "Eu tive um acidente, não sei se é acidente de trabalho, perdi os dois rins")


def test_contribuiu_para_o_problema_nao_e_inss():
    h = [{"autor": "você", "texto": DUPLA[1]}]
    assert resposta_curta.fora_do_assunto("contribuiu_por_conta_propria", "Sim isso", h, ["Sim isso"], normalizar)
    regra = resposta_curta._regra_da_pergunta(normalizar(DUPLA[1]), {"contribuiu_por_conta_propria"})
    assert regra is None
    ok = "Depois que saiu, você contribuiu para o INSS por conta própria?"
    assert resposta_curta._regra_da_pergunta(normalizar(ok), {"contribuiu_por_conta_propria"}).chave == "contribuiu_por_conta_propria"


def test_sim_seco_a_duas_opcoes_nao_confirma_a_causa():
    e = _e(["Sim isso"], [RINS, DUPLA])
    assert not T._confirmou_a_causa(e) and T._causa_nao_confirmada(e)
    # resposta que diz qual, pergunta de uma opção só, e lesão contada: seguem
    assert T._confirmou_a_causa(_e(["Sim, foi do trabalho"], [RINS, DUPLA]))
    assert T._confirmou_a_causa(_e(["Sim"], [RINS, ("você", T.PERGUNTA_DA_CAUSA)]))
    assert not T._causa_nao_confirmada(_e(["Sim isso"], [("lead", "Caí da escada e machuquei os rins"), DUPLA]))
    depois = _e(["Sim, o médico disse"], [RINS, DUPLA, ("lead", "Sim isso"), ("você", T.PERGUNTA_DA_CAUSA)])
    assert not T._causa_nao_confirmada(depois)


# ---- BPC para si, só dependência química dita pelo CID
def _bpc(falas, relacao="proprio"):
    e = _e([falas[-1]], [("lead", f) for f in falas[:-1]], {"beneficiario_relacao": relacao, "beneficiario_idade": 37})
    s = T.Saida(fatos_depois=dict(e.fatos)); T._condicao_pelo_cid(e, INFANTIL, s)
    return T._adulto_so_hiv_ou_dependencia(INFANTIL, s.fatos_depois)


def test_cid_f19_para_si_e_dependencia_quimica():
    assert T._familia(INFANTIL) == "bpc_infantil"
    assert _bpc(["Seria para mim. Estou em tratamento em uma clínica de reabilitação com o CID F19"])
    assert _bpc(["É pra mim", "sou dependente químico"])
    assert not _bpc(["É pra mim, CID F19 e também tenho esquizofrenia"])
    assert not _bpc(["É pra mim", "meu pai é dependente químico"])
    assert not _bpc(["É pra mim, CID F84"])
    assert not _bpc(["É para o meu filho, CID F19"], "filho")
