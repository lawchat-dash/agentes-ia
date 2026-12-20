"""Auditoria de 13 a 19/12: as três redes que põem pergunta no fim da resposta (próximo passo, pergunta obrigatória antes
do Closer e pergunta que falta) juntas. No máximo uma pergunta, sem repetir, e nenhuma quando o lead recusou, se despediu,
pediu um tempo ou falou de risco à vida."""
from __future__ import annotations

import collections
import random

import pytest

from app.cerebro import catalogo, turno
from app.cerebro.extrator import normalizar
from app.modelo import ModeloFalso
from tests.test_catalogo_weaver import entrada, extrai, resposta

TROCA = "Excelente! Por gentileza, me informe seu nome completo para darmos continuidade à formalização."
PAPEIS = {"sdr": {}, "periododegraca": {}, "closer": {}, "contratos": {"mensagem_troca": TROCA}, "assinatura": {},
          "desqualificado": {"mensagem_troca": "Analisei com atenção e, neste momento, não vamos conseguir seguir."}}


def _produto(slug, familia):
    return catalogo.carregar({"catalogo": {"slug": slug, "familia": familia, "portao_de_fatos": False, "papeis": PAPEIS},
                              "funcoes": {"contrato_zapsign": True}})


AUXILIO = _produto("auxilio-acidente-v2", "auxilio_acidente")
BPC = _produto("bpc-loas-autismo-v2", "bpc_infantil")
FATOS = {"acidente_ano": 2023, "auxilio_doenca": "sim", "sequela": "sim", "vinculo_na_data": "clt",
         "documento_medico": "sim", "tem_advogado_no_caso": "nao", "nome_completo": "Joel da Silva Souza"}
FATOS_BPC = {"beneficiario_idade": 12, "condicao_saude": "autismo", "recebe_beneficio": "nenhum", "pessoas_na_casa": 6,
             "renda_total_reais": 1621, "tem_advogado_no_caso": "nao", "beneficiario_relacao": "filho", "nome": "Ana"}


INSTRUCOES = {
    "sdr": "Sem registro na época: acionar tool `periododegraca`. Qualificado: acionar tool `closer`. Não cabe: acionar "
           "tool `desqualificado`.",
    "periododegraca": "Dentro do prazo: acionar tool `closer`. Fora: acionar tool `desqualificado`.",
    "closer": "Quando o lead aceitar a coleta: acionar tool `contratos`.", "contratos": "Dados certos: acionar tool `zapsign`."}


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _perguntas(textos):
    return [q.strip() for t in textos for q in turno._PERGUNTA.findall(t or "")]


async def _turno(fala, ia, *, etapa="sdr", prod=AUXILIO, fatos=None, historico=(), transferir=""):
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [resposta(ia, transferir=transferir)] * 2,
                          "auditor": {"resultado": "nao"}})
    e = entrada([fala], etapa=etapa, prod=prod, fatos=dict(fatos or {}), historico=list(historico))
    e.instrucoes = {etapa: INSTRUCOES[etapa]}
    saida = await turno.processar(modelo, e)
    return saida, _perguntas([m.get("texto") for m in saida.mensagens])


NAO_CABE = ["não quero mais, obrigado", "Vou pensar", "deixa quieto", "obrigada, boa noite", "mando amanhã",
            "vou falar com minha esposa primeiro", "vou me matar", "segunda a gente conversa", "ok, obrigado",
            "vou procurar e te mando depois"]


@pytest.mark.parametrize("fala", NAO_CABE)
@pytest.mark.parametrize("etapa, transferir", [("sdr", ""), ("sdr", "closer"), ("periododegraca", ""), ("closer", ""),
                                               ("closer", "contratos"), ("contratos", "")])
async def test_o_motor_nao_pergunta_a_quem_recusou_se_despediu_ou_pediu_tempo(fala, etapa, transferir):
    for ia in ("Entendi, obrigada por me contar.", "Pra te responder com segurança, preciso entender alguns detalhes do seu caso."):
        saida, perguntas = await _turno(fala, ia, etapa=etapa, transferir=transferir, fatos={"acidente_ano": 2023},
                                        historico=[_lead("oi"), _ia("Você tem algum documento médico da época?")])
        if saida.etapa_depois != etapa and "nome completo" in str(saida.mensagens[-1].get("texto")):
            continue                              # a frase de entrada da etapa, escrita no roteiro
        assert not perguntas, (fala, etapa, perguntas, [e["tipo"] for e in saida.eventos])


@pytest.mark.parametrize("fala", ["Vou pensar", "deixa quieto", "vou falar com minha esposa primeiro"])
async def test_recusa_com_tudo_respondido_nao_recebe_convite(fala):
    for prod, fatos in ((AUXILIO, FATOS), (BPC, FATOS_BPC)):
        _, perguntas = await _turno(fala, "Entendi, obrigada por me contar.", prod=prod, fatos=fatos, transferir="closer")
        assert not perguntas, (fala, perguntas)


async def test_recusa_na_coleta_nao_recebe_pedido_de_cpf():
    """A trava tirou a pergunta da IA e a reserva pedia o CPF a quem disse que não quer mais."""
    ia = "Você já tem advogado cuidando desse pedido?"
    saida, perguntas = await _turno("não quero mais, obrigado", ia, etapa="contratos", fatos=FATOS)
    assert not any("cpf" in normalizar(q) for q in perguntas)


async def test_relato_longo_com_depois_ainda_pede_a_pergunta():
    """"Depois do acidente" no relato não é adiar: a IA recebe o conselho de perguntar. Se ela insiste, sai como ela
    escreveu (dono, 20/12: "a IA manda no final")."""
    for fala in ("depois do acidente fiquei mancando", "Eu caí da moto indo pro trabalho e depois que tirei o gesso a perna "
                 "ficou dura, não dobra direito até hoje"):
        saida, perguntas = await _turno(fala, "Sinto muito por tudo isso.", fatos={"acidente_ano": 2023})
        assert "sem_pergunta_no_fim" in {g["codigo"] for g in saida.reprovacoes[0]}, fala
        assert perguntas == [], fala


async def test_passagem_sem_pergunta_obrigatoria_faz_uma_pergunta_so():
    saida, perguntas = await _turno("Sim", "Maravilha! Posso te explicar como funciona o benefício?", transferir="closer",
                                    fatos={k: v for k, v in FATOS.items() if k not in ("documento_medico", "tem_advogado_no_caso")},
                                    historico=[_ia("Você estava de carteira assinada na época?")])
    assert saida.etapa_depois == "sdr" and len(perguntas) == 1
    assert "documento" in normalizar(perguntas[0]) or "advogado" in normalizar(perguntas[0])


async def test_completo_convida_uma_vez_e_passa():
    """A resposta vazia ("Certo.") ganha o convite; a IA que convida com tudo respondido leva a passagem junto."""
    saida, perguntas = await _turno("Não tenho advogado", "Certo.", fatos=FATOS,
                                    historico=[_ia("Você já tem advogado cuidando desse pedido?")])
    assert perguntas == ["Posso te explicar como funciona o Auxílio-Acidente?"] and saida.etapa_depois == "closer"


async def test_sim_a_coleta_nao_ouve_o_convite_de_novo():
    """Coelho 9e4924d0: "Podemos iniciar a coleta dos seus dados?" / "Ok" e a resposta perguntava "Posso começar a sua
    ficha?". O nome já dito não é pedido de novo: a entrada pede o CPF."""
    h = [_ia("[mídia enviada: https://x/audio/04-honorarios.ogg]"), _lead("tudo certo"), _ia("Podemos iniciar a coleta dos seus dados?")]
    saida, _ = await _turno("Ok", "Perfeito, Joel. Posso começar a sua ficha?", etapa="closer", fatos=FATOS, historico=h)
    textos = " ".join(str(m.get("texto") or "") for m in saida.mensagens)
    assert saida.etapa_depois == "contratos" and "CPF" in textos and "ficha" not in textos, textos
    # Dúvida ou recusa no lugar do sim não passa; sem os honorários na conversa também não.
    for fala, hist in (("quanto custa?", h), ("Vou pensar", h), ("Ok", h[2:])):
        saida, _ = await _turno(fala, "Posso começar a sua ficha?", etapa="closer", fatos=FATOS, historico=hist)
        assert saida.etapa_depois == "closer", fala


async def test_coleta_nao_pede_o_mesmo_dado_para_sempre():
    h = [_ia("Agora me passa o seu CPF, por favor?"), _lead("2022"), _ia("Agora me passa o seu CPF, por favor?")]
    saida, perguntas = await _turno("ele tem laudo", "Entendi, obrigada por me contar.", etapa="contratos", fatos=FATOS, historico=h)
    assert not perguntas


FALAS = ["Sim", "Não", "foi em 2019, caí da moto", "não sei", "tá", "Já recebi auxílio-doença", "quanto vou receber?",
         "não tenho nenhum documento", "onde fica o escritório?", "é golpe?", "trabalhava registrado", "1500 reais", "não entendi",
         "pode começar", "Não, beleza"]
DA_IA = ["Entendi, obrigada por me contar.", "Maravilha! Nesse caso, conseguimos ajudar sim!", "Já tenho a data do acidente.",
         "Entendi. Você já tem advogado cuidando desse pedido?", "Sinto muito. O acidente deixou alguma sequela?",
         "Posso te explicar como funciona o benefício?", "Perfeito! Podemos iniciar a coleta dos seus dados?"]


@pytest.mark.parametrize("semente", range(6))
async def test_conversas_sorteadas_nunca_tem_duas_perguntas_nem_laco(semente):
    sorteio = random.Random(semente)
    for _ in range(12):
        prod, base = sorteio.choice([(AUXILIO, FATOS), (BPC, FATOS_BPC)])
        fatos = {k: v for k, v in base.items() if sorteio.random() < sorteio.choice([.3, .6, 1])}
        etapa, historico = sorteio.choice(["sdr", "sdr", "closer"]), [_lead("oi"), _ia("Em que mês e ano aconteceu o acidente?")]
        do_motor = collections.Counter()
        for _ in range(5):
            fala, ia = sorteio.choice(FALAS), sorteio.choice(DA_IA)
            saida, perguntas = await _turno(fala, ia, etapa=etapa, prod=prod, fatos=fatos, historico=historico,
                                            transferir=sorteio.choice(["", "", "closer", "contratos"]))
            assert len(perguntas) <= 1, (fala, ia, perguntas)
            assert not (saida.estado_lead and perguntas), (fala, ia, perguntas)
            do_motor.update(normalizar(q) for e in saida.eventos if e["tipo"] in (
                "proximo_passo_incluido", "proximo_passo_completado", "closer_adiado_falta_pergunta") for q in perguntas)
            assert not do_motor or max(do_motor.values()) <= 2, do_motor
            historico += [_lead(fala), *(_ia(m.get("texto") or "") for m in saida.mensagens)]
            fatos, etapa = dict(saida.fatos_depois), saida.etapa_depois or etapa
            if saida.estado_lead or etapa in ("assinatura", "desqualificado"):
                break


@pytest.mark.parametrize("fala", [
    "Você é de Varginha mesmo", "O senhor de Varginha mesmo", "Ba seria bom onde fica o escritório de voces em Porto Alegre",
    "Ô moça, deixa eu te falar, vocês não escondem aqui de Ribeirão Preto, né?", "é de Ribeirão Preto?", "Fica em Porto Alegre?",
    "Aqui só para mim saber eh esse escritório seu é aqui em Belo Horizonte porque eu estava vendo o DDD", "Vc e de Criciúma",
    "Vcs tem escritório aqui em Curitiba", "E confiável vcs atendem em Ribeirão Preto??"])
async def test_pergunta_da_cidade_leva_a_orientacao_de_que_atende_la(fala):
    """Viana 7d80e3c3, Coelho 6738ec56, Gasparotto 2e595085, Elson 9d24156c: "O escritório não fica em Varginha" e mais nada."""
    e = entrada([fala], prod=AUXILIO)
    assert turno._perguntou_da_cidade(e, "sdr")
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [resposta("Certo. Em que mês e ano aconteceu o acidente?")] * 2})
    await turno.processar(modelo, e)
    pedido = next(p for p in modelo.pedidos if p["papel"] == "etapa")["conteudo"]
    assert "atendem a cidade dele por aqui, online" in pedido and "sede" in pedido


@pytest.mark.parametrize("fala", [
    "vocês são de confiança?", "você é da equipe?", "é do INSS?", "o senhor é do escritório mesmo?", "Vocês atendem no sábado?",
    "É da perna direita?", "Minha carteira era assinada como auxiliar de escritório em geral", "Você e de honde", "sou de Varginha",
    "o acidente foi em Porto Alegre"])
def test_o_que_nao_e_pergunta_de_cidade(fala):
    assert not turno._perguntou_da_cidade(entrada([fala], prod=AUXILIO), "sdr"), fala
