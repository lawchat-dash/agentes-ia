"""Lead real (09/12, BPC Autismo, contrato em elaboração): os CPFs da mãe e da criança trocaram de lugar quatro vezes e a
IA pedia o mesmo CPF sem parar. Regras: quando o lead diz de quem é o CPF, vale a fala; sem dono dito, o CPF da criança já
gravado não é trocado por outro número. CPFs inventados (válidos)."""

from __future__ import annotations

from app.cerebro import turno
from app.cerebro.extrator import Extracao, FatoExtraido

CPF_FILHO, CPF_MAE = "529.982.247-25", "111.444.777-35"
FILHO = "Anthony Alves Martins"


class _Produto:
    config = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


def _rodar(pergunta, novas, fatos_extraidos, conhecidos):
    entrada = turno.Entrada(escritorio="e", agente="a", etapa="contratos", novas=list(novas),
                            historico=[{"autor": "você", "texto": pergunta}], fatos=dict(conhecidos))
    extracao = Extracao(fatos=[FatoExtraido(c, v, v) for c, v in fatos_extraidos])
    turno._dados_da_crianca_pela_pergunta(entrada, _Produto(), extracao, turno.Saida())
    return {f.chave: f.valor for f in extracao.fatos}


BASE = {"beneficiario_relacao": "filho", "beneficiario_idade": 3, "nome_menor": FILHO}


def test_cpf_da_mae_com_o_nome_dela_nao_apaga_o_do_filho():
    """11:55 — 'o nome da pessoa que vai assinar, responsável legal dele' -> nome + CPF dela; o extrator pôs em cpf_menor."""
    pergunta = ("Obrigada por confirmar o número, Anthony tem CPF 529.982.247-25, correto? Agora, me passa o nome completo "
                "da pessoa que vai assinar o contrato, que é o responsável legal dele.")
    final = _rodar(pergunta, ["Isabelle Alves Pina", "11144477735"], [("cpf_menor", CPF_MAE)],
                   {**BASE, "cpf_menor": CPF_FILHO})
    assert final == {"cpf": CPF_MAE}


def test_o_cpf_dele_e_esse_e_meu():
    """12:10 — 'O CPF dele é ...' e 'Esse ... é meu' depois de 'Está tudo certo para eu gerar o contrato?'."""
    pergunta = "Está tudo certo para eu gerar o contrato?"
    assert _rodar(pergunta, ["O CPF dele e 529.982.247-25"], [("cpf", CPF_FILHO)], BASE) == {"cpf_menor": CPF_FILHO}
    assert _rodar(pergunta, ["Esse 11144477735 2 meu"], [("cpf_menor", CPF_MAE)], BASE) == {"cpf": CPF_MAE}


def test_o_cpf_do_anthony_depois_de_o_cpf_e_seu():
    """12:45 — a pergunta começava com 'o CPF ... é seu, correto?' e o CPF do Anthony ia para a mãe."""
    pergunta = ("Só para confirmar, o CPF 111.444.777-35 é seu, correto? Agora preciso do CPF do Anthony, que é o "
                "beneficiário, por favor.")
    assert _rodar(pergunta, ["O CPF do Anthony e 529.982.247-25"], [("cpf", CPF_FILHO)],
                  {**BASE, "cpf": CPF_MAE}) == {"cpf_menor": CPF_FILHO}


def test_meu_cpf_vai_para_quem_assina():
    pergunta = "Agora preciso do CPF do Anthony, por favor."
    assert _rodar(pergunta, ["Meu CPF e 111.444.777-35"], [("cpf_menor", CPF_MAE)], BASE) == {"cpf": CPF_MAE}


def test_sem_dono_e_sem_cpf_da_crianca_segue_a_pergunta():
    pergunta = "Agora, para o contrato, você pode me passar o CPF do Anthony, por favor?"
    assert _rodar(pergunta, ["529.982.247-25"], [("cpf", CPF_FILHO)], BASE) == {"cpf_menor": CPF_FILHO}


def test_cpf_da_fala_respeita_o_dono():
    entrada = turno.Entrada(escritorio="e", agente="a", etapa="contratos", novas=["O CPF do Anthony e 529.982.247-25"],
                            historico=[{"autor": "você", "texto": "Só para confirmar, o CPF é seu, correto?"}],
                            fatos=dict(BASE))
    saida = turno.Saida()
    saida.fatos_depois.update(BASE)
    turno._cpf_da_fala(entrada, saida)
    assert saida.fatos_depois.get("cpf_menor") == CPF_FILHO and "cpf" not in saida.fatos_depois
