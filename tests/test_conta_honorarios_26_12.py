"""Honorários sem conta (dono, 28/12): o exemplo em reais de 26/12 saiu. Vão a mídia e a pergunta; valor que não está no cadastro
não sai; e o contrato segue sem poder sair antes de o lead conhecer as condições."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import ajustes
from app.cerebro import catalogo, conta_honorarios as c, salario_minimo, turno
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import entrada, extrai, resposta, tipos

AUDIO = "https://exemplo.com/midia/04-honorarios.ogg"
PADRAO = ("- Você só paga se o benefício for aprovado. Hoje não sai nenhum centavo do seu bolso.\n"
          "- Do benefício mensal: o escritório recebe {{HONORARIOS QTD SALARIOS}} parcelas do benefício aprovado (nunca menos que "
          "{{HONORARIOS QTD SALARIOS}} salários mínimos).\n- O pagamento pode ser dividido em até 12x sem juros, no boleto.\n"
          "- Dos atrasados (retroativo), se houver: você fica com 70% e o escritório com 30%.")


def padrao(n):
    return PADRAO.replace("{{HONORARIOS QTD SALARIOS}}", str(n))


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


def _textos(saida):
    return " ".join(str(m.get("texto") or "") for m in saida.mensagens)


async def test_depois_do_audio_vai_so_a_pergunta():
    saida, modelo = await _rodar(closer(["Pode sim"]), COM_AUDIO, COM_AUDIO)
    onde = [i for i, m in enumerate(saida.mensagens) if m["tipo"] == "midia"][0]
    assert len(saida.mensagens) == onde + 2 and "honorários?" in saida.mensagens[-1]["texto"]
    assert "R$" not in _textos(saida) and c.ABERTURA not in _textos(saida)
    assert "EXEMPLO PRONTO" not in str(modelo.pedidos) and turno.SEM_CONTA_DOS_HONORARIOS in str(modelo.pedidos)


async def test_so_o_audio_ganha_a_pergunta_e_nenhuma_conta():
    saida, _ = await _rodar(closer(["Pode sim"]), resposta(AUDIO), resposta(AUDIO))
    assert "?" in saida.mensagens[-1]["texto"] and "R$" not in _textos(saida)


async def test_conta_inventada_pela_ia_sai():
    ruim = resposta("Se o seu retroativo for de R$ 20.000, o escritório fica com R$ 8.000 dos honorários. Ficou claro pra você?")
    saida, _ = await _rodar(closer(["e se der 20 mil?"]), ruim, ruim, ruim)
    assert "8.000" not in _textos(saida) and turno.TEXTO_SEM_CONTA in _textos(saida) and "Ficou claro" in _textos(saida)
    assert "conta_de_honorario_errada" in tipos(saida)


@pytest.mark.parametrize("texto, errada", [
    ("Os honorários são 4 parcelas e 30% dos atrasados, em até 12x.", False), ("O escritório recebe R$ 7.200.", True),
    ("Os honorários ficam em 9 mil reais", True),
    ("Sobre a divisão da renda de R$ 1.935, a equipe do escritório explica certinho.", False),
    ("Seu CEP é 01001-000 e o número é 1500", False)])
def test_so_passa_valor_do_cadastro(texto, errada):
    e = closer(["oi"])
    assert turno._conta_de_honorario_errada(texto, turno._valores_permitidos(e, e.produto, "closer")) is errada


def test_quem_ja_recebeu_o_exemplo_pode_ouvir_dos_valores_dele():
    e = closer(["7.200 dá 600 por mês?"], historico=[{"autor": "você", "texto": c.ABERTURA + "\n• Honorários: R$ 7.200, em até 12x de R$ 600."}])
    assert not turno._conta_de_honorario_errada("Os honorários do exemplo são R$ 7.200, em 12x de R$ 600.",
                                                turno._valores_permitidos(e, e.produto, "closer"))


def test_condicoes_do_cadastro_para_quem_ia_assinar_sem_ouvir():
    e = closer(["oi"], honorarios=None, historico=[{"autor": "você", "texto": "Qual o seu CPF?"}])
    texto = turno._condicoes_dos_honorarios(e, e.produto)
    assert "4 parcelas do benefício" in texto and "30%" in texto and "R$" not in texto and c.diz_quanto_cobra(texto)
    assert turno._na_ficha_sem_honorarios(e, e.produto, [])
    prod = produto(PADRAO + "\n- Recurso: mais 5%. Diga isso só se o lead perguntar.\n- Pode ser em até x.")
    assert "Recurso" not in turno._condicoes_dos_honorarios(e, prod) and "até x" not in turno._condicoes_dos_honorarios(e, prod)


async def test_vantagens_levam_direto_ao_preco():
    vantagens = resposta("Veja o que muda quando esse benefício é aprovado:\n✅ Renda extra mensal até a aposentadoria.")
    historico = [{"autor": "você", "texto": "Conseguiu entender certinho como funciona o benefício?"}]
    saida, _ = await _rodar(closer(["Entendi"], historico=historico), vantagens, vantagens)
    assert turno._proximo_passo_do_closer(closer(["Entendi"], historico=historico), saida, produto(), [
        {"tipo": "texto", "texto": "✅ Renda extra"}]) == turno.PERGUNTA_DOS_HONORARIOS


EXEMPLO = ("Por exemplo, com um benefício de 1 salário mínimo (R$ 1.621), os 30% são R$ 486,30 por mês, só durante 12 meses. "
           "Depois disso, o benefício fica inteiro com você.")


@pytest.mark.parametrize("fala", [resposta(AUDIO), COM_AUDIO, resposta(AUDIO, EXEMPLO, "Conseguiu entender certinho as condições dos honorários?")])
async def test_exemplo_que_o_escritorio_pediu_sai_uma_vez_antes_da_pergunta(fala):
    """28/12: ajuste interno de uma conta (config.ajustes). As outras seguem sem exemplo."""
    prod = produto("- O escritório recebe 30% das 12 primeiras parcelas.\n- Dos atrasados, 30%.")
    bloco = {"midias": {"honorarios": {"frase_depois": EXEMPLO}}}
    prod.config["ajustes"] = bloco
    roteiro = ("[[audio:Honorários]]\n\nNão escreva outra conta nem outro exemplo em reais.\n\nPerguntar:\n"
               "**“Conseguiu entender certinho as condições dos honorários?”**")
    roteiro = ajustes.instrucao({"ajustes": bloco}, "closer", roteiro).replace("[[audio:Honorários]]", AUDIO)
    saida, modelo = await _rodar(replace(closer(["Pode sim"], prod=prod), instrucoes={"closer": roteiro}), fala, fala)
    textos = [m["texto"] for m in saida.mensagens if m["tipo"] == "texto"]
    assert _textos(saida).count("R$ 486,30") == 1 and "R$ 486,30" not in textos[-1] and textos[-1].endswith("honorários?")
    assert "conta_de_honorario_errada" not in tipos(saida)
    assert turno.SEM_CONTA_DOS_HONORARIOS not in str(modelo.pedidos) and turno.SO_O_EXEMPLO_DA_CONTA[:40] in str(modelo.pedidos)


def test_o_exemplo_acompanha_o_salario_minimo():
    assert "(R$ 1.743), os 30% são R$ 522,90 por mês" in salario_minimo.atualizar(EXEMPLO, date(2027, 1, 2))
