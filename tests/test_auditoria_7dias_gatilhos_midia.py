"""Auditoria de 7 dias (20/12), tema gatilhos falsos e mídia errada. As falas são as dos leads citados; os
contra-exemplos são o que não pode mudar. Links e escritórios inventados."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.cerebro import catalogo, turno

BASE = "https://x.supabase.co/storage/v1/object/public/agentesia-midia/esc/audio/"
MIDIAS = {catalogo.normalizar_marcador(k): BASE + v for k, v in {
    "Laudo - Tem": "05-laudo-ja-tem-o-laudo.ogg", "Laudo - Não tem": "07-laudo-ainda-nao-tem.ogg",
    "Laudo - Incompleto": "06-laudo-incompleto.ogg", "Explicando o Beneficio": "03-como-funciona-o-bpc-do-idoso.ogg",
    "audio_honorarios": "08-honorarios.ogg", "Objeção - Vou desistir": "11-vou-desistir.ogg"}.items()}
IMAGEM = "[O lead enviou uma imagem. O que dá para ver:]\n"


class AA:
    config = {"catalogo": {"slug": "auxilio-acidente-v2"}, "conhecimento": {"objecoes": [
        {"objecao": "OBJ 4 — Vou desistir", "resposta": "[[audio:Objeção - Vou desistir]]\nMe conta."}]}}


class Idoso:
    config = {"catalogo": {"slug": "bpc-loas-idoso-v2"}}


def e(novas, perguntou="", etapa="sdr", produto=AA, historico=None, **k):
    hist = historico if historico is not None else ([{"autor": "você", "texto": perguntou}] if perguntou else [])
    return turno.Entrada(escritorio="Paloma Louro Advocacia", agente="Camila", etapa=etapa, novas=novas,
                         historico=hist, produto=produto, midias_roteiro=dict(MIDIAS), **k)


# ------------------------------------------------------------------------------------------------- cliente antigo
@pytest.mark.parametrize("fala, antes", [
    ("Eu vou fazer com vcs", "Se houver retroativo, 70% ficam com você e 30% com o escritório. Ficou claro pra você?"),  # 8beee7e2
    ("eu quero fazer com vocês", "Esse pedido está com a gente ou foi por conta própria?"),
    ("Dra Paloma eu tenho como conseguir provar para o INSS que essa lesão está agravada", ""),       # 9a2a0f63
    ("Mais como assim me explica direito dra. Paloma por favor", ""),                                 # adccb70c
    ("Doutora Paloma, boa tarde. O acidente que aconteceu comigo foi com roçadeira", ""),              # 8d3ada51
    (IMAGEM + "Laudo pericial de processo trabalhista, com o número do processo. ", ""),              # ecae99e3
])
def test_quem_quer_fechar_ou_chama_pelo_nome_nao_e_cliente_antigo(fala, antes):
    assert turno._cliente_antigo_pela_fala(e([fala], antes)) == ""


@pytest.mark.parametrize("fala, inequivoco", [
    ("já sou cliente de vocês", True), ("o número do processo eu quero", True), ("e já estava falando com vcs", True),
    ("preciso estar com a doutora Paloma pessoalmente", False)])                                      # 650966fe
def test_so_a_fala_inequivoca_dispensa_o_auditor(fala, inequivoco):
    entrada = e([fala])
    assert turno._cliente_antigo_pela_fala(entrada)
    assert turno._cliente_antigo_inequivoco(entrada) is inequivoco


# ------------------------------------------------------------------------------------------------- "não entendeu"
ENTENDEU = "Conseguiu entender certinho como funciona o benefício?"


@pytest.mark.parametrize("fala", [
    "Não, sim, sim. É porque, tipo assim, eu tô esperando.", "Não, beleza. Eu vou passar esses documentos pra você.",
    "Não tentei ainda não", "Não, com certeza, senhora, pode dar entrada sim", "Não. Tá explicado ok",
    "Não, não, tranquilo. Foi bem explicado", "Não, nenhuma dúvida, muito obrigado", "não sei nem como agradecer"])
def test_nao_no_comeco_nao_e_sempre_nao_entendi(fala):
    assert not turno._nao_entendeu(e([fala], ENTENDEU))


@pytest.mark.parametrize("fala", ["Não", "não não", "Não senhora", "não entendi", "Ainda não, mim explica melhor",
                                  "Não faz muito sentido", "mais ou menos", "não ficou claro", "Eu não entendi",
                                  "3x o valor do benefício? Não consegui entender"])
def test_quem_nao_entendeu_continua_valendo(fala):
    assert turno._nao_entendeu(e([fala], ENTENDEU))


# ------------------------------------------------------------------------------------------------- desconfiança
@pytest.mark.parametrize("fala", [
    "Sim, eu tenho dificuldades mentalmente com desconfianças, aborrecimentos, estresses. Desconfio muito.",   # 93258d96
    "Ele não é casado, não é enganado", "por causa dessa doença falsa", "se eu não estou enganada foi em 2020",
    "o médico desconfiou que ele tinha autismo", "eu desconfiei dos ligamentos", "pisei em falso... piso em falso",
    "levei um golpe na cabeça", "o dono está meio enrolado, querendo me enrolar aqui"])
def test_palavra_de_desconfianca_em_outro_assunto(fala):
    assert not turno._lead_desconfia([fala])


@pytest.mark.parametrize("fala", [
    "isso é golpe?", "tô desconfiado de vocês", "tenho depressão e tô com medo de golpe", "já fui enganado uma vez",
    "meu esposo é desconfiado", "será que é verdade isso", "vocês tão me enrolando", "não confio"])
def test_desconfianca_de_verdade_continua(fala):
    assert turno._lead_desconfia([fala])


# ------------------------------------------------------------------------------------------------- objeções
@pytest.mark.parametrize("chave, fala", [
    ("desistir", "Aí eu desisti"), ("desistir", "Tinha um mais eu desisti"), ("desistir", "eu não vou desistir não"),
    ("desistir", "Aí desisti e arrumei um emprego."), ("nao_poder_trabalhar", "fiquei com sequela e não posso mais trabalhar"),
    ("nao_poder_trabalhar", "Estou puro, não posso trabalhar."), ("audio", "Deixa eu te mandar um áudio melhor."),
    ("audio", "posso enviar áudio? sou muito lenta pra escrever"), ("distancia", "Essa perícia seria presencial"),
    ("inseguro", "eu fico com medo dele quebrar novamente"), ("demora", "quanto vocês cobram? senão a gente vai perder tempo")])
def test_palavra_da_objecao_que_nao_e_objecao(chave, fala):
    assert not turno._trouxe_a_objecao(chave, [fala])


@pytest.mark.parametrize("chave, fala", [
    ("desistir", "Desisti"), ("desistir", "acho que vou desistir"), ("desistir", "eu desisto"),
    ("nao_poder_trabalhar", "tenho medo de mexer com isso e perder meu emprego"),
    ("nao_poder_trabalhar", "se eu receber não posso mais trabalhar?"), ("nao_poder_trabalhar", "vou ter que parar de trabalhar?"),
    ("audio", "manda um áudio me explicando direitinho"), ("audio", "pode mandar áudio"),
    ("distancia", "prefiro presencial"), ("distancia", "vocês são muito longe"), ("inseguro", "tô com medo de passar os dados"),
    ("demora", "não quero perder meu tempo"), ("negaram", "já tentei e me negaram")])
def test_objecao_de_verdade_continua(chave, fala):
    assert turno._trouxe_a_objecao(chave, [fala])


def test_objecao_so_parecida_sai_da_busca():
    def busca():
        return SimpleNamespace(trechos=[SimpleNamespace(titulo="OBJ 4 — Vou desistir", documento=""),
                                        SimpleNamespace(titulo="Posso pedir sozinho no INSS?", documento="")])
    b, saida = busca(), turno.Saida()
    turno._sem_objecao_parecida(b, e(["Ela pediu todos os exames, aí eu desisti"]), saida)
    assert [t.titulo for t in b.trechos] == ["Posso pedir sozinho no INSS?"] and saida.eventos
    for fala in ("Desisti", "quanto tempo demora?"):
        b = busca()
        turno._sem_objecao_parecida(b, e([fala]), turno.Saida())
        assert len(b.trechos) == 2, fala


# ------------------------------------------------------------------------------------------------- endereço
@pytest.mark.parametrize("fala, etapa", [
    ("Bati em um cachorro na pista, no centro da cidade", "sdr"), (IMAGEM + "Declaração com nome, CPF, endereço.", "sdr"),
    ("Eu posso colocar esse endereço? eu teria que ser no endereço que eu moro", "contratos"), ("Endereço", "contratos"),
    ("na hora que minha esposa chegar te mando endereço", "contratos"), ("endereço está errado", "assinatura"),
    ("fui auxiliar de escritório daqui da região", "sdr")])
def test_endereco_so_quando_perguntam(fala, etapa):
    assert not turno._perguntou_onde_fica(e([fala], etapa=etapa), etapa)


@pytest.mark.parametrize("fala", ["onde fica o escritório?", "Endereço", "manda o endereço", "qual seu endereço?",
                                  "conversar pessoalmente manda o endereço", "vcs são de onde", "vocês são daqui de Itaperuna?",
                                  "de que cidade você fala", "qual o endereço do escritório", "se você me der o endereço eu vou"])
def test_pergunta_de_lugar_continua(fala):
    assert turno._perguntou_onde_fica(e([fala]), "sdr")


# ------------------------------------------------------------------------------------------------- militar
@pytest.mark.parametrize("fala, militar", [
    ("eu tenho a ocorrência dos bombeiros, tenho entrada do hospital", False), ("fui levado de resgate do bombeiro", False),
    (IMAGEM + "Registro do Corpo de Bombeiros Militar do Estado", False),
    ("sou bombeiro militar", True), ("servi no exército", True), ("eu era da polícia militar", True)])
def test_bombeiro_que_socorreu_nao_e_o_trabalho_do_lead(fala, militar):
    assert turno._falou_de_militar(e([fala]), turno.Saida(), AA) is militar


# ------------------------------------------------------------------------------------------------- mídia
TEM, NAO_TEM = MIDIAS["laudo tem"], MIDIAS["laudo nao tem"]
LAUDO = "Você já tem algum laudo ou relatório sobre isso? Pode ser do médico ou do CAPS."


def _laudo(novas, pergunta=LAUDO, ja=()):
    saida = turno.Saida()
    msgs = [{"tipo": "midia", "url": TEM}, {"tipo": "texto", "texto": "Quem mora com você?"}]
    permitidas = {catalogo.normalizar_url(u) for u in MIDIAS.values()}
    return turno._com_o_audio_de_quem_nao_tem_laudo(e(novas, pergunta), saida, msgs, permitidas, set(ja))


@pytest.mark.parametrize("fala", ["Não", "Ainda não", "Não consegui levar ele no Caps",
                                  "Faço tratamento no caps, mas não pedi laudo"])
def test_sem_laudo_vai_o_audio_ainda_nao_tem(fala):
    assert _laudo([fala])[0]["url"] == NAO_TEM
    assert [m["tipo"] for m in _laudo([fala], ja=[NAO_TEM])] == ["texto"]        # já foi: não repete


@pytest.mark.parametrize("fala", ["Sim", "Não é simples, tenho o laudo sim", "Tenho laudo", IMAGEM + "Um laudo médico."])
def test_com_laudo_o_audio_nao_muda(fala):
    assert _laudo([fala])[0]["url"] == TEM
    assert _laudo(["Não"], "Fazer o laudo é depois. Você já tem advogado?")[0]["url"] == TEM


def test_audio_do_idoso_nao_vai_para_quem_tem_55():
    msgs = [{"tipo": "midia", "url": MIDIAS["explicando o beneficio"]}, {"tipo": "texto", "texto": "Conseguiu entender?"}]
    for idade, fica in ((55, 1), (61, 1), (63, 2), (70, 2), (None, 2)):
        saida = turno.Saida(fatos_depois={"beneficiario_idade": idade})
        assert len(turno._sem_midia_de_crianca_para_adulto(Idoso, saida, msgs)) == fica, idade
    entrada = e(["sim"], "Posso te explicar como funciona o BPC?", "closer", Idoso)
    permitidas = {catalogo.normalizar_url(u) for u in MIDIAS.values()}
    def cobra(idade):
        return turno._midia_do_roteiro_faltando(entrada, Idoso, [{"tipo": "texto", "texto": "O BPC é..."}], permitidas,
                                                set(), False, False, "closer", {"beneficiario_idade": idade})
    assert cobra(70) and not cobra(55)


def test_midia_enviada_e_lembrada_fora_das_40_mensagens():
    url = catalogo.normalizar_url(TEM)
    saida = turno.Saida()
    entrada = e(["oi"], historico=[{"autor": "você", "texto": f"[mídia enviada: {TEM}]"}])
    turno._guardar_midias_enviadas(entrada, saida, turno._midias_ja_enviadas(entrada))
    assert saida.fatos_depois[turno.MARCA_MIDIAS_ENVIADAS] == [url]
    depois = e(["sim"], "Posso seguir?", fatos=dict(saida.fatos_depois))        # o áudio já saiu das 40 lidas
    assert turno._midias_ja_enviadas(depois) == {url}
    outra = turno.Saida()
    turno._guardar_midias_enviadas(depois, outra, {url})
    assert not outra.fatos_novos                                                 # nada novo: não grava de novo
    assert turno._midias_ja_enviadas(e(["oi"])) == set()


def test_nota_do_atendimento_e_resposta():
    pergunta = "Antes de encerrar, pode me avaliar com uma nota de 1 a 5 sobre o atendimento?"
    assert turno._linha_sem_resposta(e(["5"], pergunta), turno.Saida()) is None
    assert turno._linha_sem_resposta(e(["5"], "Você tem advogado no caso?"), turno.Saida()) == turno.LINHA_SEM_RESPOSTA


def test_audio_que_nao_abriu_avisa_e_refaz_a_pergunta():
    """Já corrigido em 18/12 (dc93854): fica a prova."""
    pergunta = "Você recebeu auxílio-doença na época do acidente?"
    entrada = e(["[O lead enviou um áudio que não foi possível ouvir.]"], pergunta)
    assert turno._pendente_do_audio_nao_ouvido(entrada) == pergunta


# ------------------------------------------------------------------------------------------------- revisão (20/12)
@pytest.mark.parametrize("fala", ["Não estou entendendo nada", "não deu pra entender", "não consegui ouvir o áudio",
                                  "Não totalmente", "n to entendendo"])
def test_revisao_outras_formas_de_nao_entender(fala):
    assert turno._nao_entendeu(e([fala], ENTENDEU))


@pytest.mark.parametrize("fala", ["não quero ser enganado de novo", "já me enganaram uma vez, isso é golpe?",
                                  "a empresa de vocês tá querendo me enrolar"])
def test_revisao_desconfianca_que_nao_pode_sumir(fala):
    assert turno._lead_desconfia([fala])


@pytest.mark.parametrize("chave, fala", [
    ("desistir", "Não, vou desistir"), ("desistir", "Eu desisto, muita enrolação"), ("distancia", "é muito longe pra mim"),
    ("negaram", "já me negaram duas vezes, depois consegui uma advogada e nada")])
def test_revisao_objecao_que_nao_pode_sumir(chave, fala):
    assert turno._trouxe_a_objecao(chave, [fala])


def test_revisao_nao_vou_desistir_segue_fora():
    assert not turno._trouxe_a_objecao("desistir", ["Não, não vou desistir não"])
    assert not turno._trouxe_a_objecao("desistir", ["Não, mas eu não vou desistir, como eu te falei"])     # cf0434b1


@pytest.mark.parametrize("fala", ["Seu escritório é de onde", "seu escritório fica onde", "onde que fica o escritório",
                                  "Seu escritório fica aonde", "onde está localizado esse escritório"])    # dac3e249, 1c9a9980
def test_revisao_escritorio_de_onde(fala):
    assert turno._perguntou_onde_fica(e([fala]), "sdr")
    assert not turno._perguntou_onde_fica(e(["trabalhei em um escritório de contabilidade onde caí"]), "sdr")


@pytest.mark.parametrize("fala", ["tenho registro no exército", "fui socorrido, sou bombeiro militar",
                                  "veio a convocação e servi no exército", "fazia atendimento na polícia militar"])
def test_revisao_militar_de_verdade(fala):
    assert turno._falou_de_militar(e([fala]), turno.Saida(), AA)


def test_revisao_falou_com_a_doutora_segue_para_o_auditor():
    for fala in ("já falei com dra Paloma", "mandei os papéis pra doutora Paloma"):
        entrada = e([fala])
        assert turno._cliente_antigo_pela_fala(entrada) and not turno._cliente_antigo_inequivoco(entrada)


def test_revisao_nao_sobre_o_conteudo_do_laudo_nao_troca_o_audio():
    for pergunta in ("Esse laudo é recente?", "O laudo fala o CID dele?"):
        assert _laudo(["Não"], pergunta)[0]["url"] == TEM


def test_revisao_campos_vazios():
    vazia = e([], historico=[], fatos={turno.MARCA_MIDIAS_ENVIADAS: None})
    assert turno._midias_ja_enviadas(vazia) == set() and not turno._honorarios_apresentados(vazia, [])
    assert turno._cliente_antigo_pela_fala(vazia) == "" and not turno._trouxe_a_objecao("desistir", [])
    assert not turno._nao_entendeu(vazia) and not turno._lead_desconfia([""]) and not turno._perguntou_onde_fica(vazia, "sdr")


def test_revisao_midia_lembrada_sai_de_novo_se_o_lead_pede():
    url = catalogo.normalizar_url(TEM)
    msgs = [{"tipo": "midia", "url": TEM}]
    def codigos(fala):
        return [g.codigo for g in turno._guardas_de_midia(e([fala], fatos={turno.MARCA_MIDIAS_ENVIADAS: [url]}), msgs, {url}, {url})]
    assert "midia_repetida" in codigos("ok") and "midia_repetida" not in codigos("manda o áudio de novo")
