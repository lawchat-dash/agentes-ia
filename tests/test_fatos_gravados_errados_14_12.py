"""Fatos gravados errados nas conversas reais de 14/12 (extrator e conferências do código).

Nome com frase ou com o tratamento da atendente, beneficiário do BPC trocado, auxílio-doença sem o lead dizer, vínculo
do Auxílio-Acidente lido errado, aposentado de "já pediu aposentadoria?", dia de data como valor em reais e frase como
nome do acidentado. Todos os dados de lead são inventados. Nenhuma IA de verdade é chamada.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cerebro import auxilio_acidente as aa, catalogo, extrator, resposta_curta as rc, turno

RAIZ = Path(__file__).resolve().parents[1]


def _aa():
    config = json.loads((RAIZ / "avaliacao/agentes/sousa_costa_corrigido.json").read_text(encoding="utf-8"))
    return catalogo.carregar(config["agente"]["config"])


BPC = catalogo.carregar({"catalogo": {"slug": "bpc-loas-autismo-v2", "portao_de_fatos": False,
                                      "papeis": {"sdr": {"destinos": ["closer", "desqualificado"]}}}})


def _extrair(produto, historico, novas, fatos_do_modelo, conhecidos=None):
    """O que o extrator de IA devolveu passa pelas conferências do código (conferir + pela_pergunta)."""
    conhecidos = conhecidos or {}
    textos = list(novas) + [m["texto"] for m in historico if m["autor"] == "lead"]
    extracao = extrator.conferir({"fatos": fatos_do_modelo}, textos, conhecidos, produto)
    extrator.pela_pergunta(extracao, historico, novas, conhecidos, produto)
    return {f.chave: f.valor for f in extracao.fatos}, {r["chave"]: r["motivo"] for r in extracao.rejeitados}


def _ia(texto):
    return {"autor": "você", "texto": texto}


def _lead(texto):
    return {"autor": "lead", "texto": texto}


# ============================================================================ 1. nome
@pytest.mark.parametrize("valor", ["Nunca procurei algum benefício", "Doutoura", "Doutora", "dotora", "Dra",
                                   "não tive acidente"])
def test_frase_e_tratamento_nao_sao_nome(valor):
    assert catalogo.nome_valido(valor) is None


@pytest.mark.parametrize("valor", ["Dora", "Ana Paula", "Jeferson", "Maria de Lourdes", "Sidnei"])
def test_nome_de_verdade_segue(valor):
    assert catalogo.nome_valido(valor) == valor


def test_guia_do_nome_fala_do_tratamento_e_da_frase():
    guia = _aa().guia_do_extrator()
    assert "Doutoura" in guia and "Nunca procurei algum benefício" in guia


def test_nome_do_acidentado_passa_pela_conferencia_do_nome():
    # 13/12: "eu não tive acidente" virou acidentado_nome.
    assert aa.validar_valor("acidentado_nome", "não tive acidente") is None
    assert aa.validar_valor("acidentado_nome", "Carlos") == "Carlos"
    produto = _aa()
    if "acidentado_nome" in produto.fatos_de_qualificacao:
        assert produto.validar_valor("acidentado_nome", "não tive acidente") is None


# ============================================================================ 2. quem vai receber o BPC
def test_sim_nao_diz_quem_vai_receber():
    historico = [_lead("Olá! Sou de baixa renda, tenho Cadastro Único, tenho direito ao BPC?"),
                 _ia("O benefício seria para o seu filho(a), para você ou para outra pessoa da família?")]
    fatos, rejeitados = _extrair(BPC, historico, ["Sim"],
                                 [{"chave": "beneficiario_relacao", "valor": "proprio", "trecho": "Sim"}])
    assert "beneficiario_relacao" not in fatos
    assert rejeitados["beneficiario_relacao"] == "sim_nao_nao_diz_quem_recebe"


def test_idade_da_mae_nao_vira_a_do_filho():
    # 14/12: filho de 38 anos; a mãe disse "Eu tenho 60 anos só eu trabalho" e o caso virou dela (proprio, 60).
    historico = [_lead("tenho um filho que é dependente químico"), _ia("Me conta só a idade dele?"),
                 _lead("Tem 38 anos"), _ia("Você já tem advogado cuidando desse pedido do BPC dele?"), _lead("Não"),
                 _ia("Posso te explicar rapidinho como funciona o BPC?")]
    conhecidos = {"beneficiario_relacao": "filho", "beneficiario_idade": 38}
    fatos, rejeitados = _extrair(BPC, historico, ["Eu tenho 60 anos só eu trabalho", "Sim"],
                                 [{"chave": "beneficiario_idade", "valor": "60", "trecho": "Eu tenho 60 anos"}],
                                 conhecidos)
    assert "beneficiario_idade" not in fatos
    assert rejeitados["beneficiario_idade"] == "idade_de_quem_fala"
    # E o sistema não troca quem recebe para o próprio lead.
    entrada = turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa="sdr",
                            novas=["Eu tenho 60 anos só eu trabalho", "Sim"], produto=BPC,
                            instrucoes={"sdr": "Siga o roteiro."}, fatos=conhecidos, modelo_extrator="gpt-4.1-mini",
                            historico=historico)
    saida = turno.Saida()
    saida.fatos_depois.update({**conhecidos, **fatos})
    turno._beneficiario_proprio_pela_fala(entrada, BPC, saida)
    assert saida.fatos_depois["beneficiario_relacao"] == "filho"


def test_lead_que_conta_o_proprio_caso_segue_trocando():
    # O caso de origem da troca: "Eu tenho 69 anos e sou auditiva... estou em cadeira de rodas".
    historico = [_ia("Quantos anos ele tem?")]
    fatos, _ = _extrair(BPC, historico, ["Eu tenho 69 anos e sou auditiva, estou em cadeira de rodas"],
                        [{"chave": "beneficiario_idade", "valor": "69", "trecho": "Eu tenho 69 anos"}],
                        {"beneficiario_relacao": "filho", "beneficiario_idade": 9})
    assert fatos["beneficiario_idade"] == 69


def test_guia_do_bpc_fala_da_condicao_dos_filhos_e_da_idade_de_quem_fala():
    guia = BPC.guia_do_extrator()
    assert "meu filho tem TDAH" in guia and "eu tenho 60" in guia


# ============================================================================ 3. auxílio-doença
def test_auxilio_doenca_de_resposta_a_outra_pergunta_cai():
    # 14/12: "tenho sim" respondendo ao documento médico virou auxilio_doenca = sim.
    historico = [_ia("Você recebeu auxílio-doença na época do acidente?"),
                 _lead("Auxílio doença que eu saiba não mas fiquei afastado do trabalho uns três meses"),
                 _ia("Você tem algum documento médico da época do acidente?")]
    novas = ["Eu vou ver aqui mas tenho sim só não está comigo está na casa da minha mãe"]
    fatos, rejeitados = _extrair(_aa(), historico, novas,
                                 [{"chave": "auxilio_doenca", "valor": "sim", "trecho": "tenho sim"}],
                                 {"auxilio_doenca": "nao"})
    assert "auxilio_doenca" not in fatos
    assert rejeitados["auxilio_doenca"] == "fora_do_assunto"


def test_auxilio_doenca_de_dor_contada_cai():
    # 14/12: "hoje estou sem trabalhar pq não aguento de tanta dor" (resposta à data) virou auxilio_doenca = sim.
    historico = [_ia("Em que mês e ano aconteceu o acidente? Pode ser aproximado.")]
    novas = ["Oi não tive acidente foi trabalhando e começou as dores nas costas e hoje estou sem trabalhar pq não "
             "aguento de tanta dor na lombar"]
    fatos, _ = _extrair(_aa(), historico, novas, [{"chave": "auxilio_doenca", "valor": "sim",
                                                    "trecho": "hoje estou sem trabalhar pq não aguento de tanta dor na lombar"}])
    assert "auxilio_doenca" not in fatos


def test_auxilio_doenca_respondendo_a_pergunta_segue():
    historico = [_ia("Você recebeu auxílio-doença na época do acidente?")]
    fatos, _ = _extrair(_aa(), historico, ["Recebi sim, uns 4 meses"],
                        [{"chave": "auxilio_doenca", "valor": "sim", "trecho": "Recebi sim, uns 4 meses"}])
    assert fatos["auxilio_doenca"] == "sim"


def test_nao_corrigido_no_mesmo_lote_vale_a_correcao():
    # 14/12: "Não" e logo "Foi sim fiquei 3 meses em cima" ficava "nao" (o "Não" sozinho valia mais que o extrator).
    historico = [_ia("Você recebeu auxílio-doença na época do acidente?")]
    novas = ["Não", "Foi sim fiquei 3 meses em cima e 6 meses internado"]
    fatos, _ = _extrair(_aa(), historico, novas, [{"chave": "auxilio_doenca", "valor": "sim",
                                                    "trecho": "Foi sim fiquei 3 meses em cima e 6 meses internado"}])
    assert fatos["auxilio_doenca"] == "sim"


def test_nao_sozinho_sem_correcao_segue_valendo():
    aceitas = extrator._chaves_do_produto(_aa()) | {"auxilio_doenca"}
    historico = [_ia("Você recebeu auxílio-doença na época do acidente?")]
    achados = rc.resolver(historico, ["Não", "fiquei uns dias em casa"], aceitas, extrator.normalizar)
    assert [(r.chave, r.valor) for r in achados] == [("auxilio_doenca", "nao")]


# ============================================================================ 4. vínculo do Auxílio-Acidente
def test_carteira_assinada_depois_do_acidente_nao_e_clt():
    historico = [_ia("Na época do acidente, você trabalhava de carteira assinada?")]
    trecho = "Assim que me acidentei eles assinaram minha carteira"
    fatos, rejeitados = _extrair(_aa(), historico, [trecho],
                                 [{"chave": "vinculo_na_data", "valor": "clt", "trecho": trecho}])
    assert fatos["vinculo_na_data"] == "empregado_sem_registro"
    assert rejeitados["vinculo_na_data"] == "carteira_depois_do_acidente"


def test_carteira_na_epoca_segue_clt():
    historico = [_ia("Na época do acidente, você trabalhava de carteira assinada?")]
    trecho = "Quando me acidentei eu trabalhava de carteira assinada"
    fatos, _ = _extrair(_aa(), historico, [trecho], [{"chave": "vinculo_na_data", "valor": "clt", "trecho": trecho}])
    assert fatos["vinculo_na_data"] == "clt"


def test_nao_lembrar_a_data_nao_e_vinculo_nao_sabe():
    historico = [_ia("Em que mês e ano aconteceu o acidente?")]
    trecho = "Não me lembro do mês nem do ano mas sofri um acidente de trabalho"
    fatos, rejeitados = _extrair(_aa(), historico, [trecho + " onde pus um parafuso no pé"],
                                 [{"chave": "vinculo_na_data", "valor": "nao_sabe", "trecho": trecho}])
    assert "vinculo_na_data" not in fatos
    assert rejeitados["vinculo_na_data"] == "nao_sabe_da_data"


def test_nao_estar_trabalhando_hoje_nao_troca_o_vinculo_da_epoca():
    historico = [_ia("Posso começar a sua ficha?")]
    fatos, rejeitados = _extrair(_aa(), historico, ["Não estou trabalhando."],
                                 [{"chave": "vinculo_na_data", "valor": "desempregado",
                                   "trecho": "Não estou trabalhando."}], {"vinculo_na_data": "clt"})
    assert "vinculo_na_data" not in fatos
    assert rejeitados["vinculo_na_data"] == "vinculo_de_hoje"


def test_desempregado_na_epoca_segue():
    historico = [_ia("Na época do acidente, você trabalhava?")]
    trecho = "Na época eu estava desempregado"
    fatos, _ = _extrair(_aa(), historico, [trecho],
                        [{"chave": "vinculo_na_data", "valor": "desempregado", "trecho": trecho}])
    assert fatos["vinculo_na_data"] == "desempregado"


def test_nao_trabalho_como_mei_nao_e_contribuicao_nao():
    historico = [_ia("Você estava registrado com carteira assinada (CLT) quando o acidente aconteceu?")]
    fatos, rejeitados = _extrair(_aa(), historico, ["Nao trabalho como mei"],
                                 [{"chave": "contribuiu_por_conta_propria", "valor": "nao",
                                   "trecho": "Nao trabalho como mei"}])
    assert "contribuiu_por_conta_propria" not in fatos
    assert rejeitados["contribuiu_por_conta_propria"] == "nao_trabalho_como_mei"


def test_guia_do_vinculo_fala_da_carteira_depois_da_cat_e_do_mei():
    assert "DEPOIS do acidente" in aa.GUIA_DO_VINCULO and "CAT" in aa.GUIA_DO_VINCULO
    assert "Não trabalho como MEI" in aa.GUIA_DO_VINCULO


# ============================================================================ 5. aposentado
def test_sim_a_ja_pediu_aposentadoria_nao_e_aposentado():
    aceitas = extrator._chaves_do_produto(_aa()) | {"aposentado"}
    historico = [_ia("Você mencionou que tem dificuldade para trabalhar e já pediu aposentadoria por invalidez, "
                     "certo? Só pra eu não errar.")]
    assert rc.resolver(historico, ["Sim"], aceitas, extrator.normalizar) == []
    assert "já pediu aposentadoria?" in aa.GUIA_DO_APOSENTADO


def test_sim_a_recebe_aposentadoria_segue_aposentado():
    aceitas = extrator._chaves_do_produto(_aa()) | {"aposentado"}
    historico = [_ia("Hoje você recebe alguma aposentadoria?")]
    achados = rc.resolver(historico, ["Sim"], aceitas, extrator.normalizar)
    assert [(r.chave, r.valor) for r in achados] == [("aposentado", "sim")]


# ============================================================================ 6. valor em reais e dia de data
def test_dia_de_data_nao_e_gasto_em_reais():
    historico = [_ia("Vocês já têm algum laudo ou relatório médico?")]
    trecho = "Sim tenho e vou começar a fazer o tratamento dia 25 de janeiro"
    fatos, rejeitados = _extrair(BPC, historico, [trecho],
                                 [{"chave": "gastos_condicao_reais", "valor": "25", "trecho": trecho}])
    assert "gastos_condicao_reais" not in fatos
    assert rejeitados["gastos_condicao_reais"] == "numero_de_data"


def test_gasto_dito_em_reais_segue():
    historico = [_ia("Quanto vocês gastam por mês com a condição?")]
    trecho = "uns 300 reais de remédio"
    fatos, _ = _extrair(BPC, historico, [trecho],
                        [{"chave": "gastos_condicao_reais", "valor": "300", "trecho": trecho}])
    assert fatos["gastos_condicao_reais"] == 300


def test_isso_a_estava_sem_carteira_nao_vira_clt():
    """16/12 (Alves 76fcd673): "Na época do acidente, você estava sem carteira assinada e sem pagar o INSS?" + "Isso"
    gravou vinculo_na_data = clt; o lead informal foi qualificado e fechou contrato."""
    aceitas = extrator._chaves_do_produto(_aa())
    historico = [_ia("Na época do acidente, você estava sem carteira assinada e sem pagar o INSS?")]
    assert rc.resolver(historico, ["Isso"], aceitas, extrator.normalizar) == []
    com_carteira = [_ia("Na época do acidente, você estava com carteira assinada?")]
    assert [(r.chave, r.valor) for r in rc.resolver(com_carteira, ["Isso"], aceitas, extrator.normalizar)] == [
        ("vinculo_na_data", "clt")]
    assert not rc.pergunta_negativa(extrator.normalizar("Sem problema! Você já tem advogado no caso?"))


def test_doenca_escrita_errada_nao_vira_nome():
    """16/12 (Alves 423254b1): "Realmatismo glonico me trapalha muito trabalhar" virou o nome ("Tudo bem, Realmatismo")."""
    ext = extrator.conferir({"fatos": [{"chave": "nome", "valor": "Realmatismo glonico",
                                        "trecho": "Realmatismo glonico me trapalha muito trabalhar"}]},
                            ["Realmatismo glonico me trapalha muito trabalhar"], {}, _aa())
    assert not ext.fatos and ext.rejeitados[0]["motivo"] == "nome_em_frase"
    ok = extrator.conferir({"fatos": [{"chave": "nome", "valor": "Lucas", "trecho": "meu nome é Lucas"}]},
                           ["meu nome é Lucas"], {}, _aa())
    assert [(f.chave, f.valor) for f in ok.fatos] == [("nome", "Lucas")]
