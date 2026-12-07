"""O resumo dos dados que a IA mostrou e o lead confirmou vale para o contrato (pedido do dono, 07/12), em qualquer
produto. Os dois resumos são os das conversas de teste do dono de 07/12 (dados de teste)."""
from app.cerebro import turno
from app.contrato import resumo_confirmado as rc

RESUMO_BPC = """Vamos confirmar juntos todos os dados para garantir que está tudo certinho, tudo bem?
DADOS DA CRIANÇA:
Nome completo: Heitor de Itaca da Silva
Nacionalidade e naturalidade: Brasileiro, Belo Horizonte/MG
Filiação: mãe Maria da Dores da Silva e pai Leonardo da Costa Silva
CPF: 17459874442
DADOS DO RESPONSÁVEL:
Nome completo: Aquiles de Lima Nunes
Nacionalidade e naturalidade: Brasileiro, Belo Horizonte/MG
Estado civil: Solteiro
Profissão: Motorista de onibus
Filiação: mãe Maria Antonia de Las Neves e pai Jaiminho de Castro
CPF: 01950482103
ENDEREÇO:
Rua Petrínia Alves, bairro Goiânia, Belo Horizonte/MG
Número: 12
Complemento: não informado
Está tudo certo para eu gerar o contrato?"""

RESUMO_AUXILIO = """Vamos confirmar juntos os seus dados para ver se está tudo certinho:
Nome completo: Ana Julia Monteiro
CPF: 132.714.516-21
Estado civil: Casada
RG: não informado
Endereço: Rua Gustavo Valim, Goiânia, Belo Horizonte/MG
CEP: 31950-360
Número: 74
Complemento: não possui
E-mail: joaozim013@gmail.com
Está tudo correto?"""


def test_le_o_resumo_do_bpc_com_crianca_e_responsavel():
    d = rc.dados_do_resumo(RESUMO_BPC)
    assert d["nome_menor"] == "Heitor de Itaca da Silva" and d["cpf_menor"] == "17459874442"
    assert d["nome_completo"] == "Aquiles de Lima Nunes" and d["cpf"] == "01950482103"
    assert d["filiacao_menor"] == "Maria da Dores da Silva e Leonardo da Costa Silva"
    assert d["filiacao"] == "Maria Antonia de Las Neves e Jaiminho de Castro"
    assert d["nacionalidade"] == "Brasileiro" and d["naturalidade"] == "Belo Horizonte/MG"
    assert d["numero_casa"] == "12" and d["complemento"] == "sem complemento"
    assert d["endereco"] == "Rua Petrínia Alves" and d["bairro"] == "Goiânia" and d["uf"] == "MG"
    assert "rg" not in d and "estado_civil" in d


def test_le_o_resumo_do_auxilio_sem_secoes():
    d = rc.dados_do_resumo(RESUMO_AUXILIO)
    assert d["nome_completo"] == "Ana Julia Monteiro" and d["cpf"] == "132.714.516-21"
    assert d["numero_casa"] == "74" and d["email"] == "joaozim013@gmail.com" and d["cep"] == "31950-360"
    assert d["endereco"] == "Rua Gustavo Valim" and "rg" not in d
    assert not any(k.endswith("_menor") for k in d)


def test_resumo_confirmado_conserta_o_caso_do_heitor():
    """Fatos como estavam no banco em 07/12: o CPF da criança no campo de quem assina, sem cpf_menor e sem número."""
    fatos = {"cpf": "174.598.744-42", "nome_completo": "Aquiles de Lima Nunes", "nome_menor": "Heitor de Itaca da Silva",
             "endereco": "Rua Petrínia Alves", "bairro": "Goiânia", "cidade": "belo horizonte", "uf": "MG",
             "cep": "31950-340"}
    trocas = rc.mudancas(rc.dados_do_resumo(RESUMO_BPC), fatos)
    assert trocas["cpf"] == "019.504.821-03" and trocas["cpf_menor"] == "174.598.744-42"
    assert trocas["numero_casa"] == "12"
    assert "cidade" not in trocas and "endereco" not in trocas      # endereço do CEP não é trocado pelo resumo


def test_sim_ao_resumo_aplica_os_dados_no_turno():
    entrada = turno.Entrada(escritorio="e", agente="a", etapa="contratos", novas=["Sim"],
                            historico=[{"autor": "lead", "texto": "Aquiles de Lima Nunes"},
                                       {"autor": "você", "texto": RESUMO_BPC}])
    saida = turno.Saida()
    saida.fatos_depois.update({"cpf": "174.598.744-42", "nome_completo": "Aquiles de Lima Nunes",
                               "nome_menor": "Heitor de Itaca da Silva", "endereco": "Rua Petrínia Alves",
                               "bairro": "Goiânia", "cidade": "belo horizonte", "uf": "MG", "cep": "31950-340"})
    assert turno._lead_confirmou_dados(entrada, saida)
    assert saida.fatos_depois["cpf"] == "019.504.821-03"
    assert saida.fatos_depois["cpf_menor"] == "174.598.744-42"
    assert saida.fatos_depois["numero_casa"] == "12"
    assert any(e["tipo"] == "dados_do_resumo_confirmado" for e in saida.eventos)


def test_nao_ao_resumo_nao_aplica_nada():
    entrada = turno.Entrada(escritorio="e", agente="a", etapa="contratos", novas=["Não, o número está errado"],
                            historico=[{"autor": "você", "texto": RESUMO_BPC}])
    saida = turno.Saida()
    saida.fatos_depois.update({"cpf": "174.598.744-42"})
    turno._lead_confirmou_dados(entrada, saida)
    assert saida.fatos_depois["cpf"] == "174.598.744-42" and "numero_casa" not in saida.fatos_depois


def test_texto_comum_nao_e_resumo():
    assert not rc.parece_resumo("Perfeito! Agora me passa o seu CPF, por favor?")
    assert not rc.parece_resumo("Posso te explicar como funciona? Número de vagas: poucas.")


def test_cpf_invalido_no_resumo_nao_entra():
    assert "cpf" not in rc.mudancas({"cpf": "15625848955", "nome_completo": "Ana"}, {})
