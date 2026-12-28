"""Dono, 27/12: nenhum contrato sai sem os honorários explicados, e quem pede para esperar não é cobrado. Conversas reais, sem nomes.
Sem IA paga."""
from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import catalogo, conta_honorarios as c, espera, turno
from app.followup import agente as agente_fu, servico
from app.modelo import ModeloFalso
from tests.test_auditoria_25_12 import _codigos, _m
from tests.test_auditoria_26_12 import _entrada, _saida
from tests.test_conta_honorarios_26_12 import AUDIO, PADRAO, closer as _closer
from tests.test_qualifica_14_12 import entrada, extrai, resposta, textos, tipos

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
precisa_pg = pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
BRASILIA = timezone(timedelta(hours=-3))
CINCO_ANOS = ("Quanto antes o pedido entra, melhor: as parcelas de mais de 5 anos podem ficar de fora.",
              "Posso te explicar de forma simples como funcionam os honorários?")
EXPLICADOS = "O escritório recebe 4 parcelas do benefício e 30% dos atrasados, só se for aprovado."


def closer(novas, **k):
    return replace(_closer(novas, **k), midias_roteiro={"honorarios": AUDIO})


async def _rodar(e, *respostas):
    modelo = ModeloFalso({"extrator": extrai(), "etapa": list(respostas) if len(respostas) > 1 else respostas[0]})
    return await turno.processar(modelo, e), modelo


def _final(saida):
    return " ".join(textos(saida))


# ------------------------------------------------------------------ 1. honorários antes do contrato
@pytest.mark.parametrize("texto, vale", [
    (EXPLICADOS, True), ("Você fica com 70% e o escritório com 30%.", True), ("Cobramos 30% de 12 parcelas.", True),
    ("Os honorários são de R$ 1.500.", True), ("Quando ganhar, nos paga 4 benefícios.", True), (CINCO_ANOS[0], False),
    ("Pode ter retroativo de até 5 anos se recebeu auxílio-doença.", False), ("Você só paga se o benefício for aprovado.", False),
    ("O auxílio-acidente é 50% do salário de benefício.", False), ("O pagamento pode ser em até 12x sem juros.", False),
    ("É um benefício mensal pago pelo INSS.", False)])
def test_o_que_conta_como_honorario_explicado(texto, vale):
    assert c.ja_apresentados([texto]) is vale


async def test_convite_dos_honorarios_com_cinco_anos_nao_e_barrado():
    saida, _ = await _rodar(closer(["Entendi"], historico=[_m("você", "Conseguiu entender certinho como funciona o benefício?")]),
                            resposta(*CINCO_ANOS))
    assert "honorários" in textos(saida)[-1] and not _codigos(saida) & {"honorarios_antes_de_contratos", "ficha_antes_dos_honorarios"}


async def test_parcela_antiga_nao_libera_a_ficha():
    """Sousa & Costa a3c6e205: "parcelas de mais de 5 anos" passava por honorários explicados e o contrato saiu."""
    historico = [_m("você", CINCO_ANOS[0]), _m("você", "Faz sentido para você?")]
    ruim = resposta("Perfeito! Vamos avançar para a formalização.", transferir="contratos")
    saida, _ = await _rodar(closer(["Sim"], historico=historico), ruim)
    assert saida.etapa_depois in (None, "", "closer") and "contratos_sem_honorarios" in tipos(saida)
    assert any(m.get("url") == AUDIO for m in saida.mensagens) or "honorários" in _final(saida)


async def test_ficha_antes_dos_honorarios_e_refeita():
    boa = resposta("Posso te explicar de forma simples como funcionam os honorários?")
    saida, _ = await _rodar(closer(["Sim"], historico=[_m("você", "Faz sentido para você?")]), resposta("Posso começar a sua ficha?"), boa)
    assert "ficha_antes_dos_honorarios" in _codigos(saida) and "honorários" in _final(saida)


async def test_com_os_honorarios_ditos_o_contrato_segue():
    historico = [_m("você", EXPLICADOS), _m("você", "Podemos seguir nessas condições?")]
    passa = resposta("Perfeito! Vamos avançar para a formalização.", transferir="contratos")
    saida, _ = await _rodar(closer(["Sim, pode seguir"], historico=historico), passa)
    assert saida.etapa_depois == "contratos" and "contratos_sem_honorarios" not in tipos(saida)


FICHA = {"nome": "Ana Teste Lima", "cpf": "529.982.247-25", "tem_advogado_no_caso": "nao"}


def _na_ficha(historico, novas=("Sim",), **k):
    papeis = {p: {"destinos": ["contratos"]} for p in ("sdr", "closer", "contratos", "assinatura", "desqualificado")}
    prod = catalogo.carregar({"catalogo": {"papeis": papeis, "slug": "auxilio-acidente", "portao_de_fatos": False},
                              "variables": {"HONORARIOS QTD SALARIOS": "4"}, "conhecimento": {"honorarios": PADRAO},
                              "funcoes": {"contrato_zapsign": True}})
    return entrada(list(novas), etapa="contratos", prod=prod, fatos=dict(FICHA), historico=historico, **k)


def test_na_ficha_sem_honorarios():
    sem = _na_ficha([_m("você", CINCO_ANOS[0]), _m("você", "Me passa o seu CEP?")])
    assert turno._na_ficha_sem_honorarios(sem, sem.produto, [])
    for fala in (_m("você", EXPLICADOS), _m("atendente", "Te expliquei tudo por telefone")):
        e = _na_ficha([fala, _m("você", "Me passa o seu CEP?")])
        assert not turno._na_ficha_sem_honorarios(e, e.produto, []), fala


async def test_ultima_porta_o_contrato_espera_os_honorarios():
    gera = {"mensagens": [{"texto": "Perfeito! Estamos gerando o seu contrato."}], "transferir_para": "", "ferramenta": "zapsign"}
    resumo = _m("você", "Confira: Ana Teste Lima, CPF 529.982.247-25. Está tudo certo?")
    saida, modelo = await _rodar(_na_ficha([_m("você", CINCO_ANOS[0]), resumo]), gera)
    assert saida.motivo != "dados_confirmados" and "contratos_sem_honorarios" in tipos(saida)
    assert c.ABERTURA not in _final(saida) and textos(saida)[-1] == turno.PERGUNTA_SEGUIR_NESSAS_CONDICOES
    assert "sem saber quanto o escritório cobra" in str(modelo.pedidos)
    # Honorários já explicados: o contrato sai como sempre.
    saida, _ = await _rodar(_na_ficha([_m("você", EXPLICADOS), resumo]), gera)
    assert "contratos_sem_honorarios" not in tipos(saida)


def test_follow_up_nao_pede_a_ficha_com_a_parcela_antiga():
    historico = [_m("lead", "sim"), {"autor": "ia", "texto": CINCO_ANOS[0]}, {"autor": "ia", "texto": "Faz sentido para você?"}]
    assert not agente_fu.honorarios_apresentados(historico)
    assert agente_fu.honorarios_apresentados(historico + [{"autor": "ia", "texto": EXPLICADOS}])


# ------------------------------------------------------------------ 2. quem pede para esperar
JURIDICO = "Só deixa eu receber o retorno do jurídico, por favor."
ESPERA_OK = "Claro, Ana. Quando tiver esse retorno, seguimos por aqui."


@pytest.mark.parametrize("fala, vale", [
    (JURIDICO, True), ("Vou esperar meu marido chegar", True), ("Preciso aguardar a resposta da minha filha", True),
    ("Estou esperando a perícia do INSS", False), ("Vou esperar o resultado do exame", False), ("Meu advogado está esperando", False),
    ("Meu marido trabalha na empresa", False), ("Quanto tempo vou esperar a resposta dele?", False)])
def test_espera_de_alguem(fala, vale):
    assert espera.espera_de_alguem(fala) is vale


def test_o_juridico_so_conta_depois_da_triagem():
    assert turno._espera_de_alguem(_entrada([JURIDICO], etapa="contratos")) and not turno._espera_de_alguem(_entrada([JURIDICO]))
    assert turno._espera_de_alguem(_entrada(["Vou esperar meu marido chegar"]))


@pytest.mark.parametrize("nova, vale", [
    ("Claro.", True), ("Sim. Já enviei lá.", True), ("Obgdo 🙌", True), ("Sim. Obrigado pela atenção.", True),
    ("Tô numa reunião", True), ("Pronto, já responderam", False), ("Pode seguir", False), ("Meu CPF é 529.982.247-25", False),
    ("Quanto vocês cobram?", False), ("O jurídico liberou", False), ("Quero assinar", False)])
def test_ainda_esperando(nova, vale):
    historico = [_m("você", "Qual é o seu CPF?"), _m("lead", JURIDICO), _m("você", ESPERA_OK)]
    assert espera.ainda_esperando(historico, [nova]) is vale
    assert not espera.ainda_esperando(historico[:-1] + [_m("você", "Entendi. Qual é o seu CPF?")], [nova])


def _contratos(novas, historico):
    return _na_ficha([_m("você", EXPLICADOS), *historico], novas)


async def test_ficha_quem_espera_o_juridico_nao_e_cobrado():
    """Sousa & Costa bb0b8fc7: três respostas certas refeitas, e na quarta a IA pediu o CPF."""
    pergunta = _m("você", "Qual é o seu CPF?")
    saida, modelo = await _rodar(_contratos([JURIDICO], [pergunta]), resposta(ESPERA_OK))
    assert textos(saida) == [ESPERA_OK] and not _codigos(saida)
    assert saida.contexto["pausa_temporaria"] == {"horas": 24} and "esperar a resposta de outra pessoa" in str(modelo.pedidos)
    historico = [pergunta, _m("lead", JURIDICO), _m("você", ESPERA_OK)]
    for nova in ("Sim. Obrigado pela atenção.", "Claro.", "Sim. Já enviei lá."):
        saida, _ = await _rodar(_contratos([nova], historico), resposta("Combinado, Ana. Fico no aguardo."))
        assert _final(saida) == "Combinado, Ana. Fico no aguardo." and not _codigos(saida), nova
        assert saida.contexto["pausa_temporaria"]["horas"] == 24 and "pausa_temporaria" in tipos(saida), nova


async def test_ia_que_cobra_quem_espera_refaz_uma_vez():
    historico = [_m("lead", JURIDICO), _m("você", ESPERA_OK)]
    saida, _ = await _rodar(_contratos(["Sim. Já enviei lá."], historico), resposta("Certo. Me informe o seu CPF, por favor."),
                            resposta("Ótimo, Ana. Fico no aguardo do retorno."))
    assert _codigos(saida) == {"cobrou_quem_espera"} and _final(saida) == "Ótimo, Ana. Fico no aguardo do retorno."


async def test_quem_volta_ao_assunto_segue_a_ficha():
    historico = [_m("lead", JURIDICO), _m("você", ESPERA_OK)]
    saida, _ = await _rodar(_contratos(["Pronto, o jurídico liberou. Pode seguir"], historico), resposta("Que bom! Me informe o seu CEP?"))
    assert "CEP" in _final(saida) and "cobrou_quem_espera" not in _codigos(saida) and not saida.contexto.get("esperando")


DESPEDIDAS = [
    (["Não eu era mei", "Eu vou estar dirigindo agora tá assim que eu visualizar outras mensagens eu respondo"],
     "Tudo bem, Ana. Boa viagem; quando puder, seguimos por aqui."),
    (["Ói não é pra mim vou passar prô meu amigo"], "Beleza! Pode pedir para ele me chamar por aqui, que sigo direto com ele."),
    (["Olá", "Ele ainda não chegou", "Do trabalho"], "Tudo bem. Quando ele chegar, pode me chamar por aqui e seguimos com a data."),
    (["Eu já falei com ele, entrará em contato com você."], "Combinado, fico à disposição por aqui quando ele entrar em contato."),
    (["Tô um pouco garrada com meu filho pequeno, assim que acabar aqui respondo"], "Tudo bem, cuide dele com calma. Fico por aqui.")]


@pytest.mark.parametrize("novas, ia", DESPEDIDAS)
async def test_despedida_certa_nao_e_refeita(novas, ia):
    """Em 10 dias foram 138 respostas certas refeitas para caber uma pergunta."""
    saida, _ = await _rodar(entrada(novas, historico=[_m("você", "Em que mês e ano aconteceu o acidente?")]), resposta(ia),
                            resposta(ia + " Você recebeu auxílio-doença na época?"))
    assert "?" not in _final(saida) and "sem_pergunta_no_fim" not in _codigos(saida)


async def test_contrato_com_a_equipe_e_blz_nao_pede_dado():
    da_equipe = _m("você", "Seu contrato será finalizado pela nossa equipe, que vai te enviar o link por aqui em breve.")
    saida, _ = await _rodar(_contratos(["Blz"], [da_equipe]), resposta("Certo, Ana. Estamos finalizando o seu documento."))
    assert _final(saida).endswith("Estamos finalizando o seu documento.") and not _codigos(saida)


@pytest.mark.parametrize("fala", ["Fiquei com dor no joelho", "Só senti depois do acidente", "Foi depois que saí de lá em 2019"])
async def test_quem_esta_na_conversa_continua_recebendo_a_pergunta(fala):
    saida, _ = await _rodar(entrada([fala], historico=[_m("você", "Você ficou com alguma sequela?")]), resposta("Certo, Ana."),
                            resposta("Certo, Ana. Você recebeu auxílio-doença na época?"))
    assert "sem_pergunta_no_fim" in _codigos(saida) and "?" in _final(saida)


async def test_adiar_a_explicacao_nao_recebe_o_audio():
    """6c8df8a3: "pode ser amanhã" a "posso te explicar?" recebia o áudio na mesma hora."""
    e = closer(["Oi pode ser amanhã"], historico=[_m("você", "Posso te explicar de forma simples como funcionam os honorários?")])
    saida, _ = await _rodar(e, resposta("Claro, Ana. Amanhã seguimos por aqui."), resposta(AUDIO, "Conseguiu entender os honorários?"))
    assert all(m["tipo"] == "texto" for m in saida.mensagens) and "midia_do_roteiro_faltando" not in _codigos(saida)


@pytest.mark.parametrize("fala, vale", [
    ("Voce pode mandar ai de pois eu vejo", True), ("Pode mandar sim, mais tarde eu escuto", True), ("Pode mandar o áudio, depois te respondo", True),
    ("Pode mandar amanhã", False), ("Depois eu vejo", False), ("Pode me chamar amanhã que eu te respondo", False)])
def test_manda_agora_que_depois_eu_vejo(fala, vale):
    assert turno._manda_agora_e_responde_depois([fala]) is vale


def test_bom_dia_no_dia_seguinte_e_o_lead_de_volta():
    agora = datetime(2026, 12, 27, 9, tzinfo=BRASILIA)
    ontem = [{"autor": "lead", "texto": "Amanhã a gente fala"}, {"autor": "você", "texto": "Combinado! Te chamo amanhã."}]
    historico = [{**m, "quando": agora - timedelta(hours=14)} for m in ontem]
    e = replace(_na_ficha(historico, ["Bom dia"]), etapa="closer", agora=agora)
    assert turno._voltou_com_saudacao(e) and not turno._ok_ao_dia_combinado(e) and not espera.ainda_esperando(historico, ["Bom dia"], agora)
    perto = [{**m, "quando": agora - timedelta(minutes=2)} for m in ontem]
    assert espera.ainda_esperando(perto, ["Boa noite"], agora)


def test_a_espera_conta_de_quando_o_lead_falou():
    agora = datetime(2026, 12, 27, 9, tzinfo=BRASILIA)
    def horas(fala, atras):
        historico = [{"autor": "lead", "texto": fala, "quando": agora - timedelta(hours=atras)}, _m("você", ESPERA_OK)]
        return turno._horas_da_espera(replace(_na_ficha(historico, ["Ok"]), agora=agora))
    assert horas(JURIDICO, 0) == 24 and horas(JURIDICO, 10) == 14 and horas(JURIDICO, 23.5) == 4
    assert horas("Amanhã eu assino", 0) > horas("Amanhã eu assino", 3) - 1 >= 3


@pytest.mark.parametrize("fala", ["Quero dormir e me isolar, já tentei suicídio", "Não quero mais viver"])
async def test_depois_do_cvv_o_motor_nao_pede_pergunta(fala):
    cvv = "Sinto muito por tudo isso, Ana. Ligue agora para o CVV no 188, gratuito e 24 horas."
    saida, _ = await _rodar(entrada([fala], historico=[_m("você", "Qual é o seu nome?")]), resposta(cvv))
    assert "188" in _final(saida) and "sem_pergunta_no_fim" not in _codigos(saida)


# ------------------------------------------------------------------ 3. o lembrete e o follow-up respeitam o combinado
DESDE = datetime(2026, 12, 27, 16, 37, tzinfo=timezone.utc)


def _msg(autor, texto, minutos):
    return {"autor": autor, "texto": texto, "enviada_em": DESDE + timedelta(minutes=minutos)}


@pytest.mark.parametrize("mensagens, voltou", [
    ([_msg("ia", "Combinado, Ana! Quando assinar, me avisa.", 1), _msg("lead", "Obgdo 🙌", 2)], False),
    ([_msg("lead", "Muito obrigado pela atenção", 2), _msg("lead", "[O lead enviou uma figurinha. Reação.]", 3)], False),
    ([_msg("lead", "pronto, consegui abrir", 5)], True), ([_msg("lead", "Bom dia", 700)], True), ([_msg("lead", "Boa noite", 3)], False),
    ([_msg("ia", "Você trabalhava de carteira assinada?", 1), _msg("lead", "Sim", 2)], True),
    ([_msg("ia", "Combinado, fico no aguardo.", 1), _msg("lead", "Sim", 2)], False)])
def test_obrigado_nao_acaba_com_a_espera(mensagens, voltou):
    """Sousa & Costa 35137c7c: "Amanhã, assim que ler, te mando assinado" + "Obgdo 🙌" e o lembrete saiu duas horas depois."""
    assert servico._voltou_a_conversar(mensagens, DESDE) is voltou


@precisa_pg
async def test_o_lembrete_do_contrato_sai_quando_a_espera_acaba():
    """Um só, no fim da espera: antes ele era descartado, ou saía no meio dela."""
    from app.banco.postgres import RepositorioPostgres
    from tests.test_zapsign_agente import FATOS, ZapSignFalsa, _drenar, _executor, _montar, _pedir_contrato

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        esc, lead, _ = await _montar(pool, config_zapsign={"lembretes": {"ativo": True, "horas": [2, 24]}})
        mensagens = []
        executor = _executor(pool, ZapSignFalsa(), mensagens, [])
        await _pedir_contrato(repo, esc, lead, FATOS)
        await _drenar(executor)
        await pool.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
                              values ($1, $2, 'pausa_temporaria', 'info', 'lead', 'pausa', '{"horas": 40}'::jsonb)""", esc, lead)
        await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                              values ($1, $2, 'lead', 'texto', 'Obgdo 🙌', now() + interval '1 second')""", esc, lead)
        antes = len(mensagens)
        pendentes = "select id, proxima_em from agentesia_acoes where id_lead = $1 and tipo = 'lembrar_assinatura' and situacao = 'pendente' order by proxima_em"
        for sobram in (1, 1):                       # o de 2 h fica para o de 24 h; o de 24 h vai para o fim da espera
            um = (await pool.fetch(pendentes, lead))[0]["id"]
            await pool.execute("update agentesia_acoes set proxima_em = now() where id = $1", um)
            await _drenar(executor)
            assert len(await pool.fetch(pendentes, lead)) == sobram and len(mensagens) == antes
        resta = (await pool.fetch(pendentes, lead))[0]["proxima_em"] - datetime.now(timezone.utc)
        assert timedelta(hours=39) < resta < timedelta(hours=41)
    finally:
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        await repo.fechar()


async def test_fico_no_aguardo_repetido_muda_as_palavras_e_nao_volta_a_cobrar():
    """A repetição pedia "siga o próximo passo do roteiro" e a cobrança voltava (Sousa & Costa e88a34c9)."""
    ja_dita = "Claro, cuide disso com calma. Quando puder, é só me chamar aqui que seguimos de onde paramos 💛"
    historico = [_m("lead", "Agora não posso, estou no trabalho"), _m("você", ja_dita), _m("lead", "Foi em 2019"),
                 _m("você", "Você ficou com alguma limitação?")]
    saida, modelo = await _rodar(entrada(["Vou procurar aqui e depois te falo direitinho"], historico=historico), resposta(ja_dita),
                                 resposta("Combinado! Procure com calma e me conta quando achar."))
    assert _final(saida) == "Combinado! Procure com calma e me conta quando achar." and _codigos(saida) == {"balao_ja_enviado"}
    assert saida.reprovacoes[0][0]["orientacao"] == turno.ORIENTACAO_OUTRAS_PALAVRAS


@precisa_pg
async def test_followup_lembra_dos_honorarios_ditos_ha_mais_de_quarenta_mensagens():
    from app.banco.postgres import RepositorioPostgres
    from tests.test_capacidade_e_lacunas import _cenario

    repo = await RepositorioPostgres.conectar(URL, max_conexoes=1)
    pool = repo._pool
    try:
        lead_ = await _cenario(pool)
        inicio = datetime.now(timezone.utc) - timedelta(days=2)
        falas = [("ia", EXPLICADOS)] + [("lead" if i % 2 else "ia", f"conversa {i}") for i in range(servico.HISTORICO + 5)]
        for i, (autor, texto) in enumerate(falas):
            await pool.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em)
                                  values ($1, $2, $3, 'texto', $4, $5)""", lead_.esc, lead_.lead, autor, texto, inicio + timedelta(minutes=i))
        lido = await servico.Disparador(pool, None, "http://helena.invalid")._historico(lead_.lead)
        assert lido[0]["texto"] == EXPLICADOS and len(lido) == servico.HISTORICO + 1 and agente_fu.honorarios_apresentados(lido)
    finally:
        await repo.fechar()
