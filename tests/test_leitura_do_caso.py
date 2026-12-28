"""O segundo leitor da fala do lead (app/cerebro/leitura_do_caso.py) contra a base interna do BPC (avaliacao/contratos_bpc).

A regra é uma: na dúvida ele não lê. Contrato errado custa o cliente; perguntar de novo custa uma mensagem. Por isso o teste não
cobra que ele entenda tudo (quem interpreta é o extrator de IA), e cobra que NUNCA escreva algo diferente do gabarito."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.cerebro import leitura_do_caso as leitura
from app.contrato import donos

PASTA = Path(__file__).resolve().parent.parent / "avaliacao" / "contratos_bpc"
FALAS = json.loads((PASTA / "falas.json").read_text(encoding="utf-8"))["falas"]
CASOS = json.loads((PASTA / "casos.json").read_text(encoding="utf-8"))["casos"]
CPFS = {"cpf_titular": "529.982.247-25", "cpf_crianca": "111.444.777-35", "cpf_responsavel": "168.995.350-09",
        "cpf_rogo": "987.654.321-00"}
FATO = {"idade": "beneficiario_idade", "maior": donos.FATO_MAIOR, "assina": donos.FATO_ASSINA, "decide": donos.FATO_DECIDE}


def _fatos(fala):
    fatos = {"beneficiario_relacao": fala["relacao"] or "", "nome": fala["quem_escreve"] or "",
             "beneficiario_nome": fala["quem_recebe"] or "", "beneficiario_idade": fala["idade_conhecida"]}
    return {c: v for c, v in fatos.items() if v not in ("", None)}


def _ler(fala):
    lidos = leitura.ler(leitura.perguntado(fala["casa"]), fala["lead"], _fatos(fala))
    return {nome: lidos[fato][0] for nome, fato in FATO.items() if fato in lidos}


# ------------------------------------------------------------------------------------------------ a base
def test_nunca_le_diferente_do_gabarito_nas_240_respostas():
    errados = [(f["id"], nome, valor, "certo:", f["certo"][nome], f["lead"]) for f in FALAS
               for nome, valor in _ler(f).items() if nome not in f["em_duvida"] and valor != f["certo"][nome]]
    assert not errados


def test_ainda_le_as_respostas_curtas_e_claras():
    """Se um ajuste deixar o leitor cego, ele também "nunca erra": aqui conta quantas ele acerta com valor."""
    assert sum(len(_ler(f)) for f in FALAS) >= 36


def turnos(conversa):
    """[(mensagens antes, mensagens novas do lead)] de uma conversa da base."""
    antes, novas, saida = [], [], []
    for m in conversa:
        texto = m["texto"]
        for chave, cpf in CPFS.items():
            texto = texto.replace("{" + chave + "}", cpf)
        if m["quem"] == "lead":
            novas.append(texto)
            continue
        if novas:
            saida.append((list(antes), novas))
            antes += [("lead", n) for n in novas]
            novas = []
        antes.append(("casa", texto))
    return saida + ([(antes, novas)] if novas else [])


def _bloco_da_casa(antes):
    bloco = []
    for quem, texto in reversed(antes):
        if quem == "lead":
            break
        bloco.insert(0, texto)
    return bloco


@pytest.mark.parametrize("caso", CASOS, ids=[c["id"] for c in CASOS])
def test_nas_conversas_da_base_nada_sai_errado(caso):
    fatos = {"beneficiario_relacao": caso["relacao"]} if caso.get("relacao") else {}
    for antes, novas in turnos(caso["conversa"]):
        fatos.update({c: v for c, (v, _) in leitura.ler(leitura.perguntado(_bloco_da_casa(antes)), novas, fatos).items()})
    assina = {"sim": donos.SIM, "nao_seco": donos.NAO, "nao_sabe": donos.NAO_SABE}.get(caso["assina"])
    if fatos.get("beneficiario_idade") is not None:
        assert fatos["beneficiario_idade"] == caso["idade"]
    if caso["assina"] != "nao_decide" and fatos.get(donos.FATO_ASSINA):
        assert fatos[donos.FATO_ASSINA] == assina
    assert (fatos.get(donos.FATO_DECIDE) == donos.NAO) <= (caso["assina"] == "nao_decide")


# ------------------------------------------------------------------------------------------------ a idade que a IA leu
def test_a_conferencia_da_idade_nunca_derruba_a_certa():
    derrubadas = [(f["id"], f["lead"]) for f in FALAS if f["certo"]["idade"] is not None
                  and leitura.idade_certa(" ".join(f["lead"]), f["certo"]["idade"], _fatos(f)) != f["certo"]["idade"]]
    assert not derrubadas


@pytest.mark.parametrize("texto, lido, relacao, certo", [
    ("ela tem 19 anos", 19, "filho", 19),
    ("vai fazer 18 em abril", 18, "filho", 17),
    ("eu tenho 41", 41, "filho", None),
    ("tenho 41", 41, "proprio", 41),
    ("recebia desde os 9 anos", 9, "filho", None),
    ("tá com 82 kilo", 82, "pai_mae", None),
    ("tem 8 mezes", 8, "filho", 0),
    ("fez 65 dia 3", 65, "pai_mae", 65),
    ("nasceu em 1959", 67, "pai_mae", 67),                       # o número é uma conta, não está na fala
    ("tem 30 anos mas tem idade mental de 6", 6, "filho", None),
    ("tem 30 anos mas tem idade mental de 6", 30, "filho", 30),
])
def test_o_numero_lido_e_a_idade_de_quem_recebe(texto, lido, relacao, certo):
    assert leitura.idade_certa(texto, lido, {"beneficiario_relacao": relacao}) == certo


@pytest.mark.parametrize("texto, anos", [
    ("12/03/2006", 20), ("28/12/2008", 17), ("27/12/2008", 18), ("12 de março de 1958", 68), ("5.6.58", 68), ("3-4-10", 16),
    ("31/02/2001", None), ("não lembro", None), ("12/03/2030", None)])
def test_idade_pela_data_de_nascimento(texto, anos):
    assert leitura.idade_pela_data(texto, date(2026, 12, 27)) == anos


# ------------------------------------------------------------------------------------------------ o que a casa perguntou
@pytest.mark.parametrize("texto, assuntos", [
    ("Quantos anos ela tem?", ["idade"]),
    ("Qual é a data de nascimento dela?", ["nascimento"]),
    ("Ela consegue ler e assinar?", ["assina"]),
    ("E ele consegue assinar sozinho pelo celular?", ["celular"]),
    ("Ele tem curador nomeado na Justiça?", ["curador"]),
    ("Ela tem alguma dificuldade para ler ou assinar?", ["dificuldade"]),
    ("É porque ela não sabe ler ou porque não entende o que está assinando?", ["motivo"]),
    ("E ela mesma decide as coisas dela?", ["decide"]),
    ("E quem vai assinar por ela é você?", ["rogo"]),
    ("O benefício é pra você mesmo ou pra outra pessoa?", ["quem"]),
    ("Qual a idade dela, e ela sabe ler e escrever?", ["idade", "assina"]),
    ("Você consegue assinar agora?", []),
    ("Me passa o CPF dela, por favor?", []),
])
def test_assunto_da_pergunta(texto, assuntos):
    assert leitura.perguntas(texto) == assuntos


@pytest.mark.parametrize("casa, lead, lido", [
    ("Ela consegue ler e assinar?", ["não"], {"titular_assina": "nao"}),
    ("Ela consegue ler e assinar?", ["consegue sim"], {"titular_assina": "sim"}),
    ("Ele consegue assinar sozinho pelo celular?", ["não"], {}),                            # pode ser só do aparelho
    ("Ele consegue assinar sozinho pelo celular?", ["sim"], {"titular_assina": "sim"}),
    ("Ela tem dificuldade para ler ou assinar?", ["não"], {"titular_assina": "sim"}),
    ("Ela tem curador?", ["não"], {}),
    ("Ela tem curador?", ["tem sim"], {"titular_decide": "nao"}),
    ("Ela consegue ler e assinar?", ["sim, mas é só o nome dela"], {}),                     # fica para a IA
    ("Você recebeu o áudio?", ["ela é analfabeta"], {"titular_assina": "nao_sabe"}),
    ("Pode falar.", ["não é analfabeta não"], {}),
])
def test_resposta_sobre_ler_e_assinar(casa, lead, lido):
    fatos = {"beneficiario_relacao": "pai_mae", "beneficiario_idade": 70}
    assert {c: v for c, (v, _) in leitura.ler(leitura.perguntado([casa]), lead, fatos).items()} == lido


def test_de_crianca_e_de_quem_fala_por_si_nao_se_le_assinatura():
    pergunta = leitura.perguntado(["Consegue ler e assinar?"])
    assert not leitura.ler(pergunta, ["não"], {"beneficiario_relacao": "filho", "beneficiario_idade": 9})
    assert not leitura.ler(pergunta, ["não"], {"beneficiario_relacao": "proprio", "beneficiario_idade": 40})


# ------------------------------------------------------------------------------------------------ quem é quem
@pytest.mark.parametrize("fala, relacao, chamado", [
    ("é pra minha mãe", "pai_mae", "a sua mãe"), ("o BPC do meu avô", "outro", "o seu avô"), ("minha vó tem 80", "outro", "a sua avó"),
    ("meu marido teve avc", "conjuge", "o seu marido"), ("minha irmã falou de vocês", "pai_mae", ""), ("quero saber do bpc", "outro", "")])
def test_como_o_lead_chama_quem_recebe(fala, relacao, chamado):
    assert leitura.quem_recebe([fala], {"beneficiario_relacao": relacao}) == chamado


def test_quem_assina_por_ela():
    pergunta = leitura.perguntado(["E quem vai assinar por ela é você?"])
    for sim in ("sim", "sou eu mesma", "eu, a filha", "isso, eu assino"):
        assert leitura.eu_assino(pergunta, [sim]), sim
    for nao in ("não, é meu irmão", "vai ser a Marta", "vou ver com ela"):
        assert not leitura.eu_assino(pergunta, [nao]), nao


MAE = {"beneficiario_relacao": "pai_mae", "beneficiario_idade": 78, "beneficiario_nome": "Josefa Maria da Silva", "nome": "Ana",
       donos.FATO_PARENTE: "a sua mãe"}


@pytest.mark.parametrize("pedido, dono", [
    ("Me passa o CPF da Josefa, por favor?", "recebe"), ("Agora o CPF dela?", "recebe"), ("Qual é o seu CPF?", "escreve"),
    ("Me passa o CPF de quem vai assinar por ela?", "rogo"), ("Me passa o CPF?", "")])
def test_de_quem_e_o_cpf_pedido(pedido, dono):
    assert leitura.dono_do_pedido(pedido, MAE) == dono


DELA, MEU = CPFS["cpf_titular"], CPFS["cpf_rogo"]


@pytest.mark.parametrize("fala, achados", [
    (f"o dela é {DELA} e o meu {MEU}", [(DELA, "recebe"), (MEU, "escreve")]),
    (f"{DELA} é o dela, {MEU} é o meu", [(DELA, "recebe"), (MEU, "escreve")]),
    (f"{DELA} dela {MEU} meu", [(DELA, "recebe"), (MEU, "escreve")]),
    (f"Josefa {DELA}, Ana {MEU}", [(DELA, "recebe"), (MEU, "escreve")]),
    (f"{DELA} e o meu eu mando depois", [(DELA, "recebe")]),                        # sem dono na fala: vale o que foi pedido
    (f"{MEU} é o meu", [(MEU, "escreve")]),
    (f"{DELA}", [(DELA, "recebe")]),
    ("111.111.111-11", [])])
def test_de_quem_e_cada_cpf_da_mensagem(fala, achados):
    assert leitura.donos_dos_cpfs([fala], "Me passa o CPF da Josefa?", MAE) == achados
