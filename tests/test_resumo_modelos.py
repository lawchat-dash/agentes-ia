"""Biblioteca de roteiros do resumo de contrato: um por produto, todos na mesma estrutura, e o padrão de cada agente."""

from app.contrato import resumo as cresumo
from app.contrato import resumo_modelos as m


def test_cada_produto_do_catalogo_tem_o_seu_roteiro():
    casos = {
        "Auxílio Acidente · v2 (novo)": "auxilio_acidente",
        "BPC/LOAS Autismo, TDAH e TOD · v2 (novo)": "bpc_autismo",
        "BPC/LOAS Geral · v2 (novo)": "bpc_geral",
        "BPC/LOAS Idoso · v2 (novo)": "bpc_idoso",
        "Salário-Maternidade · v2 (novo)": "salario_maternidade",
        "Pensão por morte": "geral",
        "Proteção veicular": "geral",          # "tea"/"tod" só valem como palavra inteira
        None: "auxilio_acidente",
    }
    for caso, esperado in casos.items():
        assert m.sugerido_para(caso) == esperado, caso
        assert cresumo.prompt_padrao(caso) == m.texto_do(caso)


def test_todos_na_mesma_estrutura():
    for modelo in m.MODELOS:
        t = modelo["texto"]
        for parte in ("## AGENTE: RESUMO PÓS-CONTRATO", "### **FUNÇÃO PRINCIPAL**", "### **PROCESSO DE ANÁLISE**",
                      "### **REGRAS**", "### **FORMATO DE RESPOSTA**", "📄 Resumo do caso:", "📊 Qualidade do contrato:",
                      "💰 Potencial retorno:"):
            assert parte in t, (modelo["id"], parte)
    assert {x["id"] for x in m.para_tela()} == {x["id"] for x in m.MODELOS}


def test_resumo_sai_sem_as_cercas_do_formato():
    bruto = "```\n📄 Resumo do caso:\nAcidente: Moto\n```\n\n```text\n📊 Qualidade do contrato:\nAlta — ok\n```"
    assert cresumo.limpar_resumo(bruto) == "📄 Resumo do caso:\nAcidente: Moto\n\n📊 Qualidade do contrato:\nAlta — ok"
    assert cresumo.limpar_resumo(None) == ""
