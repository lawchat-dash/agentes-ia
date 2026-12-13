"""Varredura das conversas reais de 08 e 09/12 (Emma, Elson) e do fluxo antigo do Auxílio (05/12). Dados inventados.

- renda de várias pessoas numa fala é somada pelo sistema; número solto fora de resposta de renda não troca a soma;
- "Cadastro Único", pensão alimentícia, quem já recebe e tratamento não viram "mais de um beneficiário";
- "Oii" e "primo" não viram nome;
- "mais tarde" adia o follow-up por horas, não por 30 dias;
- lead disse que NÃO tem advogado: a IA não diz que ele tem nem desqualifica por isso;
- CPF em duas partes não vira CEP;
- link de áudio com o nome certo e o caminho inventado vai como a mídia do roteiro;
- depois da equipe, a IA continua de onde ela parou.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import catalogo, turno

AGORA = datetime(2026, 12, 9, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
BPC = catalogo.carregar({"catalogo": {"slug": "bpc-loas-autismo-v2", "portao_de_fatos": False,
                                      "papeis": {"sdr": {"destinos": ["closer", "desqualificado"]}}}})


class _ProdutoBpc:
    config = {"catalogo": {"slug": "bpc-loas-autismo-v2"}}


def _entrada(novas, historico=(), fatos=None, etapa="sdr"):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas), produto=BPC,
                         instrucoes={"sdr": "Siga o roteiro."}, agora=AGORA, fatos=dict(fatos or {}),
                         modelo_extrator="gpt-4.1-mini", historico=list(historico))


PERGUNTA_RENDA = {"autor": "você", "texto": "E dessas pessoas, quem trabalha ou recebe algum dinheiro por mês, e mais "
                                            "ou menos quanto cada um recebe?"}


# ------------------------------------------------------------------ renda listada
@pytest.mark.parametrize("fala, esperado", [
    ("Minha mãe recebe um salário mínimo\nMinha filha recebe pensão alimentícia, 800 reais mais ou menos\n"
     "E eu trabalho, meu salário sujo é 1900", 1621 + 800 + 1900),
    ("eu ganho 1200 e meu marido 800", 2000),
    ("Meu pai é aposentado, ganha um salário. Minha mãe faz bico, uns 300 por mês", 1921),
    ("eu ganho 1200. meu marido trabalha", None),            # o valor do marido não veio: não soma
    ("meu marido ganha 1500", None),                         # uma renda só: fica com as regras de antes
    ("eu recebo 600 de bolsa familia e ele ganha 1000", None),   # programa social: não soma
    ("eu ganho 1200 e minha avó 900", None),                 # avó pode não ser do grupo
])
def test_renda_listada(fala, esperado):
    assert turno.renda_listada(fala) == esperado


def test_renda_listada_grava_a_soma():
    fala = ("Minha mãe recebe um salário mínimo\nMinha filha recebe pensão alimentícia, 800 reais mais ou menos\n"
            "E eu trabalho, meu salário sujo é 1900")
    entrada = _entrada([fala], [PERGUNTA_RENDA])
    saida = turno.Saida()
    turno._renda_listada_pela_fala(entrada, _ProdutoBpc(), saida)
    assert saida.fatos_depois["renda_total_reais"] == 4321
    assert saida.fatos_depois[turno.MARCA_RENDA_DO_SISTEMA] == 4321


def test_numero_solto_nao_troca_a_renda_somada():
    """'1000' respondendo a "tem mais algum adulto na casa?" não é renda."""
    pergunta = {"autor": "você", "texto": "Além das três pessoas, tem mais alguém maior de 18 anos na casa?"}
    entrada = _entrada(["Não", "1000"], [pergunta],
                       fatos={"renda_total_reais": 4321, turno.MARCA_RENDA_DO_SISTEMA: 4321})
    saida = turno.Saida()
    saida.fatos_depois.update({"renda_total_reais": 1000})
    saida.fatos_novos.append({"chave": "renda_total_reais", "valor": 1000, "fonte": "extrator"})
    turno._renda_listada_pela_fala(entrada, _ProdutoBpc(), saida)
    assert saida.fatos_depois["renda_total_reais"] == 4321
    assert not any(f.get("chave") == "renda_total_reais" for f in saida.fatos_novos)
    assert any(e["tipo"] == "renda_solta_ignorada" for e in saida.eventos)


def test_correcao_de_renda_vale():
    pergunta = {"autor": "você", "texto": "E quanto o seu marido ganha por mês?"}
    entrada = _entrada(["na verdade ele ganha 1000"], [pergunta],
                       fatos={"renda_total_reais": 4321, turno.MARCA_RENDA_DO_SISTEMA: 4321})
    saida = turno.Saida()
    saida.fatos_depois.update({"renda_total_reais": 2900})
    saida.fatos_novos.append({"chave": "renda_total_reais", "valor": 2900, "fonte": "extrator"})
    turno._renda_listada_pela_fala(entrada, _ProdutoBpc(), saida)
    assert saida.fatos_depois["renda_total_reais"] == 2900


# ------------------------------------------------------------------ outro beneficiário
@pytest.mark.parametrize("outros", ["Cadastro Único", "filha, recebe pensão alimentícia que sai do pagamento do pai, 800",
                                    "o pai já recebe LOAS", "tratamento no CAPS"])
def test_outro_que_nao_e_caso_nao_avisa(outros):
    entrada = _entrada(["ok"])
    saida = turno.Saida()
    saida.fatos_depois.update({"outros_beneficiarios": outros, "beneficiario_relacao": "proprio"})
    assert turno._mais_de_um_beneficiario(entrada, _ProdutoBpc(), saida, "sdr") is None
    assert "mais_de_um_beneficiario" not in saida.sinais


def test_outra_crianca_ainda_avisa():
    entrada = _entrada(["ok"])
    saida = turno.Saida()
    saida.fatos_depois.update({"outros_beneficiarios": "irmão de 5 anos, também autista",
                               "beneficiario_relacao": "filho", "beneficiario_nome": "Pedro"})
    turno._mais_de_um_beneficiario(entrada, _ProdutoBpc(), saida, "sdr")
    assert "mais_de_um_beneficiario" in saida.sinais


# ------------------------------------------------------------------ nome
@pytest.mark.parametrize("valor, esperado", [("Oii", None), ("Oiiee", None), ("primo", None), ("Boaaa", None),
                                             ("Vanessa", "Vanessa"), ("Anna Clara", "Anna Clara"),
                                             ("João Neto", "João Neto")])
def test_nome_valido(valor, esperado):
    assert catalogo.nome_valido(valor) == esperado


# ------------------------------------------------------------------ pausa
@pytest.mark.parametrize("fala, horas", [("Mais tarde", 4), ("agora não posso, to trabalhando", 4), ("Amanhã pode", 20),
                                         ("semana que vem eu vejo", 168),
                                         ("por enquanto não posso", turno.PAUSA_TEMPORARIA_HORAS)])
def test_horas_da_pausa(fala, horas):
    assert turno.horas_da_pausa([fala]) == horas


# ------------------------------------------------------------------ advogado negado
def test_advogado_negado_barra_a_frase():
    saida = turno.Saida()
    saida.fatos_depois["tem_advogado_no_caso"] = "nao"
    textos = ["Verifiquei aqui e vi que seu caso já está sendo acompanhado por outro advogado."]
    assert turno._advogado_negado(saida, "desqualificado", "sdr", textos)
    assert turno._advogado_negado(saida, "", "desqualificado", textos)
    assert not turno._advogado_negado(saida, "", "sdr", textos)
    saida.fatos_depois["tem_advogado_no_caso"] = "sim"
    assert not turno._advogado_negado(saida, "desqualificado", "sdr", textos)


def test_advogado_negado_nao_pega_quem_diz_que_nao_tem():
    saida = turno.Saida()
    saida.fatos_depois["tem_advogado_no_caso"] = "nao"
    assert not turno._advogado_negado(saida, "desqualificado", "sdr",
                                      ["Como você não tem advogado, seguimos com o seu caso."])


# ------------------------------------------------------------------ CPF que virou CEP
def test_cpf_em_duas_partes_nao_vira_cep():
    pedido = {"autor": "você", "texto": "Me passa o seu CPF, por favor."}
    entrada = _entrada(["067\n123.456 78"], [pedido], etapa="contratos")
    saida = turno.Saida()
    saida.fatos_novos += [{"chave": "cpf", "valor": "067.123.456-78", "fonte": "extrator"},
                          {"chave": "cep", "valor": "12345-678", "fonte": "extrator"}]
    saida.fatos_depois.update({"cpf": "067.123.456-78", "cep": "12345-678"})
    turno._cep_que_e_cpf(entrada, saida)
    assert "cep" not in saida.fatos_depois
    assert [f["chave"] for f in saida.fatos_novos] == ["cpf"]


def test_cep_pedido_continua():
    pedido = {"autor": "você", "texto": "Me passa o seu CEP, por favor."}
    entrada = _entrada(["12345-678"], [pedido], fatos={"cpf": "067.123.456-78"}, etapa="contratos")
    saida = turno.Saida()
    saida.fatos_novos.append({"chave": "cep", "valor": "12345-678", "fonte": "extrator"})
    saida.fatos_depois.update({"cpf": "067.123.456-78", "cep": "12345-678"})
    turno._cep_que_e_cpf(entrada, saida)
    assert saida.fatos_depois["cep"] == "12345-678"


def test_cpf_mandado_quando_pediu_o_cep_nao_vira_cep():
    """Baixinho (12/12): pedido o CEP, veio um CPF de 11 dígitos; o extrator gravou os 8 primeiros como CEP."""
    pedido = {"autor": "você", "texto": "Agora, me passa o CEP da casa onde ela mora, por favor."}
    entrada = _entrada(["52998224725"], [pedido], etapa="contratos")
    saida = turno.Saida()
    saida.fatos_novos.append({"chave": "cep", "valor": "52998-224", "fonte": "extrator"})
    saida.fatos_depois.update({"cep": "52998-224"})
    turno._cep_que_e_cpf(entrada, saida)
    assert "cep" not in saida.fatos_depois


# ------------------------------------------------------------------ mídia com o link inventado
BASE = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/d5364871-9694-469d-a8ab-83383e19b2e8/audio/"
ROTEIRO = {BASE + "17bac9d6-08-tenho-medo-de-golpe-ja-fui-enganado.ogg", BASE + "aa11bb22cc-05-laudo-ja-tem-o-laudo.ogg",
           BASE + "aa11bb22cd-06-laudo-simples-ou-incompleto.ogg", BASE + "aa11bb22ce-07-laudo-ainda-nao-tem.ogg",
           BASE + "ff11ee22-honorarios.ogg"}


@pytest.mark.parametrize("inventado, certo", [
    (BASE + "objeção-medodegolpe.mp3", "17bac9d6-08-tenho-medo-de-golpe-ja-fui-enganado.ogg"),
    ("https://x.supabase.co/storage/v1/object/public/agentesia-midia/d5364871bf410799b6-05-laudo-ja-tem-o-laudo.ogg",
     "aa11bb22cc-05-laudo-ja-tem-o-laudo.ogg"),
    (BASE + "laudo.ogg", None),                     # serve para três: não escolhe
    (BASE + "qualquer-coisa.ogg", None),
])
def test_midia_mais_parecida(inventado, certo):
    achada = catalogo.midia_mais_parecida(inventado, ROTEIRO)
    assert (achada.rsplit("/", 1)[-1] if achada else None) == certo


# ------------------------------------------------------------------ depois da equipe
def test_equipe_falou_por_ultimo():
    historico = [{"autor": "você", "texto": "Em que ano foi o acidente?"}, {"autor": "lead", "texto": "2021"},
                 {"autor": "atendente", "texto": "O senhor tem a senha do gov.br?"}, {"autor": "lead", "texto": "não"}]
    assert turno._equipe_falou_por_ultimo(_entrada(["consegui entrar"], historico))
    historico.append({"autor": "você", "texto": "Que bom!"})
    assert not turno._equipe_falou_por_ultimo(_entrada(["ok"], historico))
