"""09/12 (lead real, ELSON, BPC Autismo): o mapeamento salvo do modelo do BPC era o do Acidente (sem as variáveis da
criança e da mãe) e o contrato saiu com o nome e o CPF da criança em branco. Dados inventados."""

from datetime import datetime

from app.contrato import dados as cdados

SALVO_SEM_CRIANCA = [{"variavel": "NOME", "campo": "nome"}, {"variavel": "CPF", "campo": "cpf"},
                     {"variavel": "Profissão", "campo": "profissao"}]
DADOS = {"nome": "Ana Souza", "cpf": "111.444.777-35", "profissao": "Do lar", "nomecompletomenor": "Pedro Souza",
         "cpfdomenor": "529.982.247-25", "filiacao": "Maria Souza e João Souza", "naturalidade": "Contagem, Minas Gerais"}


def test_mapeamento_salvo_ganha_as_variaveis_padrao_que_faltam():
    variaveis = dict(cdados.montar_variaveis(DADOS, SALVO_SEM_CRIANCA, datetime(2026, 12, 9)))
    assert variaveis["Qual o nome completo do(a) menor?"] == "Pedro Souza"
    assert variaveis["Qual o CPF do(a) menor"] == "529.982.247-25"          # sem "?", como no modelo do ELSON
    assert variaveis["Qual o CPF do(a) menor?"] == "529.982.247-25"
    assert variaveis["filiação da mae"] == "Maria Souza e João Souza"
    assert variaveis["Naturalidade da mae"] == "Contagem, Minas Gerais"


def test_variavel_salva_manda_no_lugar_da_padrao():
    salvo = SALVO_SEM_CRIANCA + [{"variavel": "Qual o nome completo do(a) menor?", "campo": "@fixo", "valor": "X"}]
    variaveis = cdados.montar_variaveis(DADOS, salvo, datetime(2026, 12, 9))
    assert [v for n, v in variaveis if n == "Qual o nome completo do(a) menor?"] == ["X"]
