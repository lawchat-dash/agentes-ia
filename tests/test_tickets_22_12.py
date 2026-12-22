"""Casos da auditoria de 21 e 22/12 (dono, 22/12)."""

from datetime import datetime, timedelta, timezone

from app import acoes
from app.cerebro import extrator, turno
from tests.test_qualifica_14_12 import entrada, produto


def test_zapi_fora_so_vale_para_aviso_da_equipe():
    agora = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
    bloqueio = 'indisponivel: Z-API: HTTP 403: {"error":"You are blocked, contact support."}'
    assert acoes.zapi_fora("notificar", bloqueio, agora - timedelta(hours=3), agora)
    assert acoes.zapi_fora("alertar_dono", bloqueio, agora, agora)
    assert not acoes.zapi_fora("notificar", bloqueio, agora - timedelta(hours=49), agora)
    assert not acoes.zapi_fora("enviar_mensagem", bloqueio, agora, agora)
    assert not acoes.zapi_fora("notificar", "indisponivel: Z-API: HTTP 500: erro", agora, agora)


# ---- casos reais (nomes trocados)
def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _e(novas, historico=(), **k):
    e = entrada(novas, historico=list(historico), **k)
    e.historico = list(historico)
    return e


def test_giria_e_resposta_a_equipe_nao_sao_contato_interno():
    e = _e(["mas agora eu tô bem e tal, cara"])
    e.nomes_da_equipe = ["Carolina S.", "Fernando A."]
    assert not turno._contato_interno(e)
    equipe = [_ia("Posso te explicar como funciona?"), {"autor": "atendente", "texto": "[O atendente enviou um áudio ao lead.]"}]
    e = _e(["Bom dia Fernando. Estarei disponível as 16:30"], equipe)
    e.nomes_da_equipe = ["Fernando A."]
    assert not turno._contato_interno(e)
    e = _e(["oi Fernando"])
    e.nomes_da_equipe = ["Fernando A."]
    assert turno._contato_interno(e) == "chamou fernando"            # 1º contato chamando a equipe: segue valendo


def test_ano_colado_na_palavra_vale_como_data():
    for trecho in ("2019acho", "foi 2019acho porque", "agosto desse ano", "comeco desse ano"):
        assert not extrator._data_sem_prova("acidente_ano", trecho), trecho
    for trecho in ("faz tempo", "r 12019 x", "nao lembro"):
        assert extrator._data_sem_prova("acidente_ano", trecho), trecho


def test_nao_desisti_nao_e_recusa():
    assert not turno._recusou_ou_vai_pensar(_e(["Faz 9 anos que não desisti", "Pago pra um salário"]))
    assert turno._recusou_ou_vai_pensar(_e(["Desisti"]))


def test_complemento_da_pergunta_sai_junto_com_ela():
    padrao = turno._COMPLEMENTO_DA_PERGUNTA
    assert padrao.match("se nao lembrar, me diz mais ou menos ha quantos anos foi.")
    assert not padrao.match("se nao assinar hoje, sem problema.")


def test_sim_ao_contrato_com_advogado():
    p = "Karina, vocês assinaram contrato ou procuração com esse advogado para o pedido do BPC?"
    assert turno._assinou_com_outro_advogado(_e(["Sim"], [_ia(p)]))
    assert not turno._assinou_com_outro_advogado(_e(["Não"], [_ia(p)]))
    assert not turno._assinou_com_outro_advogado(_e(["Sim"], [_ia("Você já tem advogado cuidando desse pedido?")]))
    assert not turno._assinou_com_outro_advogado(_e(["Sim"], [_ia("Podemos te enviar o contrato para assinar?")]))


def test_nome_do_lead_e_nome_de_quem_recebe(monkeypatch):
    monkeypatch.setattr(turno, "_e_bpc", lambda f: True)
    F = extrator.FatoExtraido
    e = _e(["meu nome é Tatiana", "o nome Dela é iara Barros Pereira", "Sim"], [_ia("Qual é o nome dela?")],
           fatos={"nome": "Iara Barros Pereira", "nome_completo": "Iara Barros Pereira"})
    x = extrator.Extracao(fatos=[F("nome", "Tatiana", "meu nome é Tatiana")])
    turno._nome_de_quem_recebe(e, produto(), x, turno.Saida())
    assert {f.chave: f.valor for f in x.fatos} == {"nome": "Tatiana", "beneficiario_nome": "Iara Barros Pereira",
                                                   "nome_completo": "Tatiana"}
    x = extrator.Extracao(fatos=[F("nome", "Iara Barros", "Iara Barros")])
    turno._nome_de_quem_recebe(_e(["Iara Barros"], [_ia("Qual é o nome dela?")]), produto(), x, turno.Saida())
    assert [f.chave for f in x.fatos] == ["beneficiario_nome"]


# ---- as causas que faltavam (dono, 22/12: "corrija todos esses erros")
def _s(fatos=None, novos=()):
    return turno.Saida(fatos_depois=dict(fatos or {}), fatos_novos=[dict(f) for f in novos])


def test_cep_corrigido_e_cpf_que_virou_numero_da_casa():
    e = _e(["Eu moro em Campo Belo", "Esse é o CEP  12345-600"],
           [_ia("O CEP aponta para outra cidade. Qual dessas cidades é a correta?")], etapa="contratos")
    s = _s({"cep": "12345-100"})
    turno._cep_pelo_texto(e, s)
    assert s.fatos_depois["cep"] == "12345-600"
    s = _s({"numero_casa": "111"}, [{"chave": "numero_casa", "valor": "111"}])
    turno._numero_da_casa_que_e_cpf(_e(["O número é 111-222-333-44."]), s)
    assert "numero_casa" not in s.fatos_depois and not s.fatos_novos
    s = _s({"numero_casa": "111"}, [{"chave": "numero_casa", "valor": "111"}])
    turno._numero_da_casa_que_e_cpf(_e(["Rua A, 111, apto 12"]), s)
    assert s.fatos_depois["numero_casa"] == "111"


def test_ja_era_aposentado_no_meio_do_audio():
    for fala, vale in (("tem todos os laudos. Só que eu já tava aposentado, né, pela empresa", True), ("sou aposentado", True),
                       ("Me aposentei em 2019", True), ("não sou aposentado", False), ("meu pai já era aposentado", False),
                       ("quando me aposentei", False), ("quase me aposentei", False)):
        s = _s()
        turno._aposentado_pela_fala(_e([fala]), s)
        assert (s.fatos_depois.get("aposentado") == "sim") is vale, fala


def test_contrato_da_equipe_nao_recomeca_a_triagem():
    h = [{"autor": "atendente", "texto": "SUA DOCUMENTAÇÃO ESTÁ PRONTA! Vou te enviar um link para assinar."},
         _ia("Você conseguiu concluir a assinatura do contrato?")]
    e = _e(["Sim"], h)
    assert turno._contrato_enviado_pela_equipe(e, "sdr") and turno._nao_cabe_pergunta(e, _s())
    assert not turno._contrato_enviado_pela_equipe(_e(["Sim"], [_ia("O contrato chega por link para assinar")]), "sdr")
    assert turno._TRIAGEM_DEPOIS_DO_CONTRATO.search("em que mes e ano aconteceu o acidente")


def test_parente_que_escreve_nao_e_o_acidentado():
    assert turno._parente_que_escreve(_e(["ele sente dor ainda", "A esposa dele, do Caio."])) == ("esposa", "Caio")
    assert turno._parente_que_escreve(_e(["a esposa dele"], [_ia("Quem sofreu o acidente?")])) is None
    assert turno._parente_que_escreve(_e(["minha esposa sofreu um acidente"])) is None
    assert turno._PARENTE_COMO_ACIDENTADO.search("em que mes e ano aconteceu o acidente da esposa do caio")


def test_profissao_do_anuncio_nao_e_do_lead():
    e = _e(["Trabalho na limpeza"])
    e.fatos_sistema = {**(e.fatos_sistema or {}), "veio de anúncio": "Costureira, você ficou com limitação no punho?"}
    assert turno._profissao_so_do_anuncio(e, _s(), ["Isso pode atrapalhar na costura."]) == "costura"
    assert not turno._profissao_so_do_anuncio(e, _s({"profissao": "costureira"}), ["Isso pode atrapalhar na costura."])
    assert not turno._profissao_so_do_anuncio(e, _s(), ["Isso pode atrapalhar no trabalho."])


def test_dois_acidentes_pergunta_a_carteira_do_outro():
    h = [_ia("Qual dos acidentes deixou a limitação mais forte: o do pé ou o da clavícula?"), _lead("a clavícula")]
    s = _s({"vinculo_na_data": "empregado_sem_registro"})
    assert turno._dois_acidentes_falta_o_outro(_e(["Na data eu não pagava"], h), s, "sdr")
    assert not turno._dois_acidentes_falta_o_outro(_e(["sim"], h), _s({"vinculo_na_data": "clt"}), "sdr")
    assert not turno._dois_acidentes_falta_o_outro(_e(["não"], h + [_ia(turno.PERGUNTA_CARTEIRA_DO_OUTRO)]), s, "sdr")


def test_familia_inventada_e_renda_dos_dois():
    assert extrator._parentes_que_ninguem_citou("avó e tia", "mora minha mae e eu e uma irma")
    assert not extrator._parentes_que_ninguem_citou("avó materna", "mora eu e minha avo")
    assert turno.renda_listada("Minha mãe recebe salario mínimo e meu irmão tb mas é cada um por si") \
        == 2 * turno.renda_listada("Minha mãe recebe salário mínimo; ela recebe salário mínimo")
    assert turno._QUANTOS_MORAM.fullmatch("moram 3 pessoas")


async def test_endereco_pedido_na_primeira_mensagem_vai_mesmo_com_a_ia_insistindo():
    from tests.test_qualifica_14_12 import ModeloFalso, extrai, resposta

    e = _e(["Boa tarde aonde é o escritório seu?"])
    e.historico = []
    e.conhecimento = {"dados_escritorio": "Endereço: Rua das Flores, 104, Centro, Belo Horizonte"}
    s = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": resposta(
        "Olá! Me chamo Ana.\n\nEm que mês e ano aconteceu o acidente?")}), e)
    ditos = [m["texto"] for m in s.mensagens if m.get("tipo") == "texto"]
    assert any("Rua das Flores, 104" in t for t in ditos) and "?" in ditos[-1], ditos
    assert sum("Rua das Flores" in t for t in ditos) == 1


def test_coleta_nao_para_depois_do_cep_certo():
    e = _e(["Esse é o CEP 12345-600", "[O lead enviou uma imagem que não foi possível ver.]"],
           [_ia("Qual dessas cidades é onde você mora?")], etapa="contratos", fatos={"nome_completo": "Ana Maria Reis"})
    s = turno.Saida(fatos_depois={"nome_completo": "Ana Maria Reis", "cep": "12345-600"},
                    mensagens=[{"tipo": "texto", "texto": "Entendi, Ana: você mora em Campo Belo."}])
    s.etapa_depois = "contratos"
    turno._com_proximo_passo(e, s, e.produto, "contratos", "", ["zapsign"])
    assert "?" in s.mensagens[-1]["texto"], s.mensagens


# ---- ticket TK-1838: já recebia o auxílio-acidente, sem dizer o nome
def test_ja_recebe_o_auxilio_sem_dizer_o_nome():
    for fala, vale in (("Em 1983 fiquei recebendo até hoje 40% do salário mínimo", True), ("Recebo 40% do salário mínimo", True),
                       ("Recebo o auxílio há 46", True), ("recebo meio salário do INSS", True), ("recebo metade do salário", True),
                       ("Recebo o auxílio há 15 dias", False), ("recebo um salário mínimo", False), ("recebo bolsa família", False),
                       ("Recebo 40% de insalubridade do salário", False), ("não recebo o benefício desde 2010", False),
                       ("recebo o auxílio doença desde 2015", False), ("ele recebe 40% do salário", False)):
        s = _s()
        turno._ja_recebe_aa_pela_fala(_e([fala]), s)
        assert (s.fatos_depois.get("ja_recebe_auxilio_acidente") == "sim") is vale, fala


async def test_ja_recebe_o_auxilio_e_confirmado_antes_de_seguir():
    from tests.test_qualifica_14_12 import ModeloFalso, extrai, resposta

    for etapa, fala, da_ia in (("sdr", "Recebo 40% do salário mínimo", "Você tem algum documento médico da época?"),
                               ("closer", "Recebo o auxílio há 46", "Essas vantagens fariam diferença no seu dia a dia?")):
        s = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": resposta(da_ia)}), _e([fala], etapa=etapa))
        # a IA é avisada para confirmar (o motor não escreve por ela)
        assert "trava_motivo_sem_confirmar" in [e["tipo"] for e in s.eventos], (etapa, [e["tipo"] for e in s.eventos])
