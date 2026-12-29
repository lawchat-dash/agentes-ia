"""Causas da auditoria de 28/12 (649 leads lidos). Frases inventadas; sem IA paga."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.canal import filtro
from app.cerebro import extrator, situacoes as s, turno
from app.ferramentas import cep as ferramenta_cep
from app.pipeline import Atendimento
from tests.test_auditoria_25_12 import _m


def _entrada(novas, historico=(), etapa="sdr", **fatos):
    return SimpleNamespace(novas=novas, historico=list(historico), fatos=fatos, etapa=etapa, agora=datetime(2026, 12, 28), novas_de_audio=[])


def _saida(**depois):
    return SimpleNamespace(fatos_novos=[], fatos_depois=dict(depois), contexto={}, eventos=[], intencoes={}, sinais=[])


# ------------------------------------------------------------------ lote de fotos não é robô
def test_lote_de_fotos_nao_e_robo_mas_continua_tendo_teto():
    regras, controle = filtro.Regras(), filtro.ControleDeRajada()
    limite = regras.rajada_mensagens
    def foto(i):
        return filtro._marca_da_midia(SimpleNamespace(tipo="imagem", id_externo=f"foto-{i}"))
    passou = [controle.registrar("lead", regras, agora=i * 0.1, texto=foto(i)) for i in range(limite * filtro.MULTIPLO_TEXTO_VARIADO + 1)]
    assert not any(passou[:-1]) and passou[-1]
    repetido = [filtro.ControleDeRajada()]
    assert [repetido[0].registrar("robo", regras, agora=i * 0.1, texto="oi") for i in range(limite + 1)][-1]


# ------------------------------------------------------------------ descrição da foto não é fala do lead
def test_descricao_da_foto_nao_diz_que_o_lead_nao_le():
    foto = "[O lead enviou uma imagem. Conteúdo lido: laudo pouco legível, não consigo ler o texto]"
    assert not turno._nao_sabe_ler_pela_fala(_entrada([foto]))
    assert turno._nao_sabe_ler_pela_fala(_entrada(["eu não sei ler, manda áudio"]))


# ------------------------------------------------------------------ hostil
@pytest.mark.parametrize("fala,tipo", [
    ("Jamais eu estou dizendo que vocês são golpistas", None),
    ("não estou falando que vocês são ladrões, só quero conferir", None),
    ("será que vocês são golpistas?", None),
    ("vocês são golpistas", "ofensa"),
    ("não me mande mais mensagem, vocês são ladrões", "ofensa"),
    ("não quero nada, vocês são golpistas", "ofensa"),
])
def test_acusacao_negada_nao_e_ofensa(fala, tipo):
    assert turno.lead_hostil([fala]) == tipo


# ------------------------------------------------------------------ dispensa por falta de INSS
def test_sem_inss_nao_fica_preso_na_trava_do_documento():
    base = {"documento_medico": "nao", "vinculo_na_data": "empregado_sem_registro", "contribuiu_por_conta_propria": "nao"}
    assert turno._sem_inss_na_data(base)
    assert not turno._sem_inss_na_data({**base, "demissao_ano": 2019})
    assert not turno._sem_inss_na_data({**base, "contribuiu_por_conta_propria": None})
    assert not turno._sem_inss_na_data({**base, "vinculo_na_data": "clt"})


# ------------------------------------------------------------------ saída do emprego contada em meses
@pytest.mark.parametrize("fala,meses", [
    ("2 meses após sair da empresa aconteceu o acidente", 2),
    ("um mês depois que saí do serviço sofri o acidente", 1),
    ("o acidente foi três meses depois de sair do emprego", 3),
    ("20 dias depois que saí da firma sofri o acidente", 1),
    ("dois meses depois do acidente eu saí da empresa", None),
    ("saí da empresa e fiquei 2 meses parado", None),
])
def test_meses_da_saida_ao_acidente(fala, meses):
    assert s.meses_da_saida_ao_acidente(fala) == meses


# ------------------------------------------------------------------ auxílio-doença respondido com "sim ... afastado"
def test_sim_fui_afastado_responde_o_auxilio_doenca():
    pergunta = [_m("você", "Você recebeu auxílio-doença na época?")]
    entrada, saida = _entrada(["Sim eu era registrado e fiquei afastado"], pergunta), _saida()
    turno._auxilio_doenca_pelo_sim(entrada, saida)
    assert saida.fatos_depois["auxilio_doenca"] == "sim"
    for fala in ("Sim mas a empresa que pagou, fiquei afastado", "Sim", "Não, fiquei afastado sem receber", "Sim, afastado, mas não recebi"):
        assert not s.sim_ao_auxilio_doenca(pergunta, [fala])
    assert not s.sim_ao_auxilio_doenca([_m("você", "Você tinha carteira assinada?")], ["Sim e fui afastado"])


# ------------------------------------------------------------------ advogado
def test_advogado_da_aposentadoria():
    assert s.advogado_da_aposentadoria([], ["Só tenho advogada de aposentadoria, ela está resolvendo pra mim"])
    assert s.advogado_da_aposentadoria([], ["Tenho só advogado de aposentadoria, né? Ele está cuidando"])
    for fala in ("não tenho advogado de aposentadoria", "preciso de um advogado para aposentar", "minha esposa tem advogado da aposentadoria",
                 "vocês têm advogado de aposentadoria?"):
        assert not s.advogado_da_aposentadoria([], [fala])


# ------------------------------------------------------------------ visita
@pytest.mark.parametrize("fala,sim", [
    ("queria marcar um dia para conversar pessoalmente", True),
    ("se quiser marcar um horário eu iria no escritório", True),
    ("não pretendo ser atendido pelo whatsapp, quero ir no escritório", True),
    ("onde fica o escritório?", False),
    ("não preciso ir no escritório", False),
    ("posso marcar um horário para a perícia?", False),
    ("prefiro pelo whatsapp mesmo", False),
])
def test_visita_a_marcar(fala, sim):
    assert turno._visita_a_marcar([fala]) is sim


# ------------------------------------------------------------------ dúvidas que ficavam sem resposta
def test_copia_do_contrato_prescricao_e_medo_de_perder():
    assert s.linha_copia_do_contrato(["me manda o contrato em pdf antes de eu assinar"])
    assert not s.linha_copia_do_contrato(["quero o contrato"])
    assert "não tira o direito" in s.linha_prescricao(["mas isso já não prescreveu?"])
    for fala in ("o médico prescreveu um remédio", "já passou o prazo de ela me mandar o relatório"):
        assert not s.linha_prescricao([fala])
    assert not s.linha_copia_do_contrato(["vou te mandar o PDF"])
    assert s.linha_medo_de_perder(["tenho medo de perder meu auxílio doença"], {"auxilio_doenca": "sim"})
    corte = [{"autor": "lead", "texto": "meu auxílio foi cortado e vou fazer outra perícia"}]
    assert s.linha_medo_de_perder(["estou com medo de entrar e não receber mais"], {"auxilio_doenca": "nao"}, corte)
    assert not s.linha_medo_de_perder(["tenho medo de perder o benefício"], {"auxilio_doenca": "nao"})


# ------------------------------------------------------------------ CEP
def _cep(monkeypatch, **dados):
    async def consultar(_):
        return ferramenta_cep.Endereco(cep="99999-000", valido=True, mensagem="", tipo="rua", origem="teste", **dados)
    monkeypatch.setattr(ferramenta_cep, "consultar", consultar)


@pytest.mark.asyncio
async def test_uf_vem_do_cep_quando_a_cidade_e_a_mesma(monkeypatch):
    _cep(monkeypatch, logradouro="Rua das Flores", bairro="Centro", cidade="Cidade Nova", uf="RS")
    novos = {f["chave"]: f["valor"] for f in await Atendimento._enriquecer_por_cep(
        {"cep": "99999-000", "cidade": "Cidade Nova", "uf": "SC", "endereco": "Rua das Flores", "bairro": "Centro"})}
    assert novos["uf"] == "RS"
    outra = {f["chave"]: f["valor"] for f in await Atendimento._enriquecer_por_cep(
        {"cep": "99999-000", "cidade": "Vila Distante", "uf": "SC", "endereco": "Rua das Flores", "bairro": "Centro"})}
    assert "uf" not in outra                                     # outra cidade: a IA pergunta


@pytest.mark.asyncio
async def test_rua_diferente_da_do_cep_e_perguntada(monkeypatch):
    _cep(monkeypatch, logradouro="Rua das Flores", bairro="Centro", cidade="Cidade Nova", uf="RS")
    novos = {f["chave"]: f["valor"] for f in await Atendimento._enriquecer_por_cep(
        {"cep": "99999-000", "endereco": "Rua Sete de Abril", "bairro": "Alto"})}
    assert "pergunte, uma vez" in turno._cidade_do_cep_diverge(novos["_busca_cep"])
    igual = {f["chave"]: f["valor"] for f in await Atendimento._enriquecer_por_cep({"cep": "99999-000", "endereco": "Rua Flores 10"})}
    assert not turno._cidade_do_cep_diverge(igual["_busca_cep"])


# ------------------------------------------------------------------ desconto do INSS em folha na data do acidente
PERGUNTA = "Na época do acidente, você pagava o INSS por conta própria?"


@pytest.mark.parametrize("fala,pergunta,vale", [
    ("Todo mês meu salário vem com desconto do INSS", PERGUNTA, True),
    ("Meu pagamento nunca teve desconto do INSS", PERGUNTA, False),
    ("Hoje meu benefício tem desconto do INSS no pagamento", PERGUNTA, False),
    ("Meu pagamento vem com desconto do INSS", "Qual é a sua profissão?", False),
])
def test_desconto_em_folha_e_emprego_com_inss(fala, pergunta, vale):
    ex = extrator.Extracao()
    extrator._desconto_em_folha(ex, [{"autor": "você", "texto": pergunta}], [fala], {"vinculo_na_data"}, extrator.normalizar)
    assert bool([f for f in ex.fatos if (f.chave, f.valor) == ("vinculo_na_data", "clt")]) is vale


def test_desconto_em_folha_derruba_a_saida_do_emprego_antigo():
    saida = _saida(vinculo_na_data="clt", demissao_ano=2015, demissao_mes=7)
    saida.fatos_novos = [{"chave": "vinculo_na_data", "valor": "clt", "trecho": "Todo mês meu salário vem com desconto do INSS"}]
    turno._emprego_com_desconto(saida)
    assert not saida.fatos_depois["demissao_ano"] and not saida.fatos_depois["demissao_mes"]
    comum = _saida(vinculo_na_data="clt", demissao_ano=2015)
    comum.fatos_novos = [{"chave": "vinculo_na_data", "valor": "clt", "trecho": "eu era registrado"}]
    turno._emprego_com_desconto(comum)
    assert comum.fatos_depois["demissao_ano"] == 2015
