"""A conta dos honorários é do sistema (dono, 26/12): cada forma de cobrar, a virada do salário mínimo, cadastro que não dá para
entender, e a IA que tenta fazer a própria conta."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.cerebro import catalogo, conta_honorarios as c, turno
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import entrada, extrai, resposta, tipos

HOJE, ANO_NOVO = date(2026, 12, 27), date(2027, 1, 1)
AUDIO = "https://exemplo.com/midia/04-honorarios.ogg"
PADRAO = ("- Você só paga se o benefício for aprovado. Hoje não sai nenhum centavo do seu bolso.\n"
          "- Do benefício mensal: o escritório recebe {{HONORARIOS QTD SALARIOS}} parcelas do benefício aprovado (nunca menos que "
          "{{HONORARIOS QTD SALARIOS}} salários mínimos).\n- O pagamento pode ser dividido em até 12x sem juros, no boleto.\n"
          "- Dos atrasados (retroativo), se houver: você fica com 70% e o escritório com 30%.")


def padrao(n):
    return PADRAO.replace("{{HONORARIOS QTD SALARIOS}}", str(n))


@pytest.mark.parametrize("n, total, parcela, piso", [(3, "5.400", "450", "4.863"), (4, "7.200", "600", "6.484"),
                                                    (5, "9.000", "750", "8.105"), (6, "10.800", "900", "9.726")])
def test_parcelas_do_beneficio(n, total, parcela, piso):
    texto = c.exemplo(padrao(n), "auxilio_acidente", HOJE)
    assert f"{n} vezes esse valor: R$ {total}, em até 12x de R$ {parcela}." in texto
    assert f"{n} salários mínimos: hoje, R$ {piso}." in texto
    assert "R$ 7.000 ficam com você e R$ 3.000 com o escritório" in texto and "Se for negado, você não paga nada." in texto


def test_virada_do_salario_minimo():
    assert "hoje, R$ 6.972." in c.exemplo(padrao(4), "auxilio_acidente", ANO_NOVO)
    assert c.exemplo(padrao(4), "auxilio_acidente", date(2028, 1, 1)) is None       # sem o valor do ano, nenhuma conta


@pytest.mark.parametrize("texto, familia, espera", [
    ("Só paga se for aprovado. O escritório cobra 4 salários mínimos. Pode ser parcelado em até 12x no boleto. Além dos 4 salários mínimos, "
     "o escritório cobra 30% desses atrasados.", "auxilio_acidente", "4 salários mínimos: hoje, R$ 6.484, em até 12x de cerca de R$ 540,33."),
    ("O escritório recebe o valor de 4 parcelas do benefício. Esse valor é parcelado em 12 vezes no boleto.", "auxilio_acidente",
     "R$ 7.200, em 12x de R$ 600."),
    ("O escritório recebe 30% de 12 parcelas. Dos atrasados: o escritório fica com 30%.", "auxilio_acidente",
     "R$ 540 por mês durante 12 meses: R$ 6.480 no total."),
    ("- Aprovado o benefício: 30% sobre os valores recebidos durante o primeiro ano de benefício.\n- 12 boletos mensais.", "bpc_infantil",
     "R$ 486,30 por mês durante 12 meses: R$ 5.835,60 no total."),
    ("- Aprovado o benefício: 3 salários mínimos.\n- Parcelado em até 6x.\n- Atrasados: 35% ficam com o escritório.", "bpc_idoso",
     "R$ 6.500 ficam com você e R$ 3.500 com o escritório"),
    ("Quando ganhar, nos paga 4 benefícios e 30% se houver algum valor de atrasado.", "bpc_infantil", "4 vezes esse valor: R$ 6.484."),
    ("O escritório recebe quatro salários do valor do benefício, que não podem ser inferiores a quatro salários mínimos. Parcelado em até "
     "dez vezes.", "auxilio_acidente", "R$ 7.200, em até 10x de R$ 720."),
    ("O escritório recebe 30% do valor total do salário-maternidade.", "salario_maternidade",
     "R$ 6.000 no total, R$ 4.200 ficam com você e R$ 1.800 com o escritório."),
    ("O escritório recebe o valor de 6 salários do benefício, nunca menos que 6 salários mínimos. Consultoria jurídica inicial, também só se "
     "ganhar: R$ 100 se o benefício for de até um salário mínimo, R$ 200 se for de um a dois salários e R$ 400 se for de mais de dois. Se for "
     "preciso entrar com recurso, acrescenta 2 salários do benefício e 5% nos atrasados.", "auxilio_acidente", "seria R$ 200."),
])
def test_cada_forma_de_cobrar(texto, familia, espera):
    assert espera in c.exemplo(texto, familia, HOJE)


@pytest.mark.parametrize("texto", [
    "", None, "Você só paga se for aprovado.",
    padrao(4) + "\n- Na fase judicial, 40% dos atrasados.", padrao(4) + "\n- Taxa de análise de R$ 150.",
    padrao(4) + "\n- Na Justiça, 6 parcelas do benefício.", padrao(4).replace("70%", "60%"), padrao(4).replace("30%", "30,5%"),
    padrao(4).replace("menos que 4", "menos que 5"), padrao(4) + "\n- No cartão, em até 10x."])
def test_cadastro_que_nao_da_para_entender_nao_gera_conta(texto):
    assert c.exemplo(texto, "auxilio_acidente", HOJE) is None


def test_toda_conta_do_exemplo_fecha():
    for n in range(2, 9):
        for vezes in (4, 6, 10, 12):
            for quando in (HOJE, ANO_NOVO):
                texto = c.exemplo(padrao(n).replace("12x", f"{vezes}x"), "auxilio_acidente", quando)
                valores = c.valores_em_reais(texto)
                assert {Decimal(1800) * n, c.SALARIOS_MINIMOS[quando.year] * n, Decimal(7000), Decimal(3000)} <= valores
                assert (Decimal(1800) * n / vezes).quantize(Decimal("0.01")) in valores


def test_valores_em_reais():
    assert c.valores_em_reais("R$ 1.621,50, 20 mil, 300 reais e R$ 2 mil") == {Decimal("1621.50"), Decimal(20000), Decimal(300), Decimal(2000)}
    assert not c.valores_em_reais("4 parcelas, 30% e 12x")


# --------------------------------------------------------------------------- na conversa
def produto(texto=PADRAO, qtd="4"):
    papeis = {p: {"destinos": ["contratos"]} for p in ("sdr", "closer", "contratos", "assinatura", "desqualificado")}
    return catalogo.carregar({"catalogo": {"papeis": papeis, "slug": "auxilio-acidente", "portao_de_fatos": False},
                              "variables": {"HONORARIOS QTD SALARIOS": qtd}, "conhecimento": {"honorarios": texto}})


def closer(novas, prod=None, historico=None, **k):
    e = entrada(novas, etapa="closer", prod=prod or produto(), fatos={"tem_advogado_no_caso": "nao", "sequela": "sim", "acidente_ano": 2023,
                "vinculo_na_data": "clt"}, historico=historico or [
        {"autor": "você", "texto": "Posso te explicar de forma simples como funcionam os honorários?"}])
    return replace(e, instrucoes={"closer": f"Enviar somente o link abaixo:\n{AUDIO}\nPerguntar se entendeu."},
                   midias_roteiro={"Honorários": AUDIO}, agora=datetime(2026, 12, 27, 10, tzinfo=timezone(timedelta(hours=-3))), **k)


COM_AUDIO = resposta(AUDIO, "Conseguiu entender certinho as condições dos honorários?")


async def _rodar(e, *respostas):
    modelo = ModeloFalso({"extrator": extrai(), "etapa": list(respostas)})
    return await turno.processar(modelo, e), modelo


async def test_exemplo_vai_logo_depois_do_audio_e_antes_da_pergunta():
    saida, modelo = await _rodar(closer(["Pode sim"]), COM_AUDIO, COM_AUDIO)
    onde = [i for i, m in enumerate(saida.mensagens) if m["tipo"] == "midia"][0]
    assert saida.mensagens[onde + 1]["texto"] == c.exemplo(padrao(4), "auxilio_acidente", HOJE)
    assert "honorários?" in saida.mensagens[-1]["texto"]
    assert "EXEMPLO PRONTO DOS HONORÁRIOS" in str(modelo.pedidos)


async def test_exemplo_vai_uma_vez_so():
    historico = [{"autor": "você", "texto": c.ABERTURA + " ..."}, {"autor": "você", "texto": "Conseguiu entender?"}]
    saida, _ = await _rodar(closer(["Não abriu o áudio, manda de novo"], historico=historico), COM_AUDIO, COM_AUDIO)
    assert c.ABERTURA not in " ".join(str(m.get("texto")) for m in saida.mensagens)


async def test_sem_regra_clara_o_audio_vai_sozinho():
    saida, modelo = await _rodar(closer(["Pode sim"], prod=produto(PADRAO + "\n- Taxa de R$ 150.")), COM_AUDIO, COM_AUDIO)
    assert "R$" not in " ".join(str(m.get("texto") or "") for m in saida.mensagens) and "EXEMPLO PRONTO" not in str(modelo.pedidos)


async def test_cadastros_que_nao_batem_nao_geram_conta():
    e = closer(["Pode sim"], honorarios=None)
    assert turno._exemplo_dos_honorarios(e, e.produto)
    assert turno._exemplo_dos_honorarios(replace(e, honorarios=padrao(6)), e.produto) is None


async def test_ia_que_insiste_na_propria_conta_e_trocada_pela_do_sistema():
    ruim = resposta("Se o seu retroativo for de R$ 20.000, o escritório fica com R$ 8.000 dos honorários. Ficou claro pra você?")
    saida, _ = await _rodar(closer(["e se der 20 mil?"]), ruim, ruim, ruim)
    final = " ".join(str(m.get("texto") or "") for m in saida.mensagens)
    assert "8.000" not in final and "R$ 3.000 com o escritório" in final and "Ficou claro" in final
    assert "conta_de_honorario_errada" in tipos(saida)


@pytest.mark.parametrize("texto, errada", [
    ("Os honorários são 4 parcelas e 30% dos atrasados, em até 12x.", False), (c.exemplo(padrao(4), "auxilio_acidente", HOJE), False),
    ("O escritório recebe R$ 7.200.", False), ("O escritório fica com R$ 6.000.", True), ("Os honorários ficam em 9 mil reais", True),
    ("Sobre a divisão da renda de R$ 1.935, a equipe do escritório explica certinho.", False),
    ("Seu CEP é 01001-000 e o número é 1500", False)])
def test_so_passa_valor_que_o_sistema_calculou(texto, errada):
    e = closer(["oi"])
    assert turno._conta_de_honorario_errada(texto, turno._valores_permitidos(e, e.produto, "closer")) is errada


async def test_vantagens_levam_direto_ao_preco():
    vantagens = resposta("Veja o que muda quando esse benefício é aprovado:\n✅ Renda extra mensal até a aposentadoria.")
    historico = [{"autor": "você", "texto": "Conseguiu entender certinho como funciona o benefício?"}]
    saida, _ = await _rodar(closer(["Entendi"], historico=historico), vantagens, vantagens)
    assert turno._proximo_passo_do_closer(closer(["Entendi"], historico=historico), saida, produto(), [
        {"tipo": "texto", "texto": "✅ Renda extra"}]) == turno.PERGUNTA_DOS_HONORARIOS
