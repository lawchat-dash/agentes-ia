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


# 12/12 (migração da Karina): a regra única de reconhecer a variável do modelo (o painel usa a resposta do servidor).
def test_campo_da_variavel_reconhece_o_modelo_da_karina_e_variaveis_novas():
    from app.contrato.dados import campo_da_variavel
    karina = {
        "{{Qual o nome completo do(a) menor?}}": "nomecompletomenor", "Nacionalidade do(a) menor": "nacionalidadedomenor",
        "Naturalidade do(a) menor": "naturalidadedomenor", "filiação do(a) menor": "filiacaodomenor",
        "Qual o CPF do(a) menor": "cpfdomenor", "NOME": "nome", "Naturalidade da mae": "naturalidade",
        "Estado Civil": "estado_civil", "Profissão": "profissao", "filiação da mae": "filiacao", "CPF": "cpf",
        "Endereço": "endereco", "Número": "numero", "Complemento": "complemento", "Bairro": "bairro", "Cidade": "cidade",
        " Estado": "estado", "CEP": "cep", "Telefone": "telefone", "Email": "email", "DATA": "@data_geracao",
    }
    for variavel, campo in karina.items():
        assert campo_da_variavel(variavel) == campo, variavel
    # Nomes que nenhum modelo tinha, pelo sentido.
    assert campo_da_variavel("CPF da criança") == "cpfdomenor"
    assert campo_da_variavel("Nome do filho") == "nomecompletomenor"
    assert campo_da_variavel("RG da mãe") == "rg"
    assert campo_da_variavel("Nacionalidade do responsável") == "nacionalidade"
    assert campo_da_variavel("Qual o seu CPF?") == "cpf"
    assert campo_da_variavel("Celular") == "telefone" and campo_da_variavel("UF") == "estado"
    # O que o sistema não coleta continua fora do padrão (a tela mostra em vermelho).
    assert campo_da_variavel("Data de nascimento") is None
    assert campo_da_variavel("Valor da causa") is None
    assert campo_da_variavel("") is None
