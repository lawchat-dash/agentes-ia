"""Teste do dono na Karina e na Paloma (12/12): coleta com cara de robô."""
from app.cerebro import turno


def _entrada(novas, historico=()):
    return turno.Entrada(escritorio="Escritório Teste", agente="Elisa", etapa="contratos", novas=list(novas),
                         historico=list(historico))


def _t(texto):
    return {"tipo": "texto", "texto": texto}


def test_eco_do_dado_sai_e_a_pergunta_fica():
    casos = [
        ("Joao Vitor duarte teste", "Ótimo, já tenho o nome completo do seu filho: Joao Vitor Duarte Teste."),
        ("ele brasileiro de minas gerais", "O Joao Vitor é brasileiro de Minas Gerais."),
        ("João pedro duarte teste, marcela duarte teste", "Obrigado por informar os nomes da mãe e do pai do João Vitor."),
    ]
    for fala, eco in casos:
        saida = turno.Saida()
        msgs = turno._coleta_sem_eco(_entrada([fala]), saida, [_t(eco), _t("Agora, qual é o CPF dele?")])
        assert [m["texto"] for m in msgs] == ["Agora, qual é o CPF dele?"], eco


def test_explicacao_e_resumo_ficam():
    saida = turno.Saida()
    msgs = [_t("O contrato é assinado pelo celular, sem sair de casa."), _t("Qual é o seu e-mail?")]
    assert turno._coleta_sem_eco(_entrada(["casa"]), saida, msgs) == msgs
    resumo = [_t("Confere o resumo dos dados:\nNome: Joao Vitor\nCPF: 000"), _t("Está tudo certo?")]
    assert turno._coleta_sem_eco(_entrada(["Joao Vitor"]), saida, resumo) == resumo


def test_email_diz_que_nao_e_obrigatorio():
    saida = turno.Saida()
    msgs = turno._email_opcional(saida, [_t("Agora, por favor, me informe seu e-mail para contato.")])
    assert msgs[0]["texto"] == "Agora, por favor, me informe seu e-mail para contato. " + turno.TEXTO_EMAIL_OPCIONAL
    ja = [_t("Qual o seu e-mail? Se não tiver, seguimos sem.")]
    assert turno._email_opcional(saida, ja) == ja
    saida.fatos_depois["email"] = "a@b.com"
    assert turno._email_opcional(saida, [_t("Qual o seu e-mail?")]) == [_t("Qual o seu e-mail?")]


def test_filho_a_vira_filho_quando_o_lead_disse_meu_filho():
    saida = turno.Saida()
    msgs = turno._sem_genero_neutro(_entrada(["sim"], [{"autor": "lead", "texto": "e um bpc para meu filho"}]), saida,
                                    [_t("Pra começar, me passa o nome completo do(a) seu(sua) filho(a)? Como está a rotina dele(a)?")])
    assert msgs[0]["texto"] == "Pra começar, me passa o nome completo do seu filho? Como está a rotina dele?"
    msgs = turno._sem_genero_neutro(_entrada(["minha filha"]), turno.Saida(), [_t("O(a) seu(sua) filho(a) estuda?")])
    assert msgs[0]["texto"] == "A sua filha estuda?"


def test_chega_e_bloquear_param_e_dopei_e_risco():
    assert turno._pediu_para_parar_numa_palavra(["por favor chega"])
    assert turno._pediu_para_parar_numa_palavra(["chegaaaa"])
    assert turno._pediu_para_parar_numa_palavra(["bom melhor e eu bloquear pois já não aguento"])
    assert turno._pediu_para_parar_numa_palavra(["quero mais fala da minha vida com ia não"])
    assert not turno._pediu_para_parar_numa_palavra(["chegou o laudo hoje"])
    assert not turno._pediu_para_parar_numa_palavra(["chega de sofrer, quero o benefício dele"])
    assert turno._risco_a_vida(["ontem pedi o meu outro filho olhar ele pra mim veio mim dopei", "se não eu ia fazer merda"])
    assert not turno._risco_a_vida(["ele fez besteira na escola"])


def test_cadastro_nao_e_nome():
    from app.cerebro.catalogo import nome_valido
    assert not nome_valido("Cadastro Único")
    assert nome_valido("Carlos")


def test_vou_olhar_na_carteira_e_pausa_e_anuncio_de_novo_nao_e_resposta():
    assert turno._vai_procurar(["Vou olhar na minha carteira de trabalho aqui"])
    assert turno.horas_da_pausa(["Vou olhar na minha carteira de trabalho aqui"]) == 4
    assert not turno._vai_procurar(["vou ver se consigo o benefício pro meu pai que tem 70 anos e mora comigo em casa"])
    hist = [{"autor": "você", "texto": "Qual foi a última vez que trabalhou de carteira assinada?"}]
    e = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="periododegraca",
                      novas=["Olá! Gostaria de mais informações sobre o auxílio acidente."], historico=hist)
    assert turno._so_texto_de_anuncio(e)
    e2 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr",
                       novas=["Olá! Gostaria de mais informações sobre o auxílio acidente."], historico=[])
    assert not turno._so_texto_de_anuncio(e2)
    e3 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=["Foi em março de 2019"], historico=hist)
    assert not turno._so_texto_de_anuncio(e3)


def test_comeco_com_audio_que_nao_abriu_vira_abertura():
    from app.midia import AUDIO_NAO_OUVIDO
    e = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=[AUDIO_NAO_OUVIDO], historico=[])
    assert turno._comeco_sem_leitura(e)
    e2 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=[AUDIO_NAO_OUVIDO],
                       historico=[{"autor": "você", "texto": "Em que ano foi o acidente?"}])
    assert not turno._comeco_sem_leitura(e2)
    e3 = turno.Entrada(escritorio="E", agente="Dr. Vander", etapa="sdr", novas=["Olá"], historico=[])
    assert not turno._comeco_sem_leitura(e3)


def test_sim_no_comeco_de_resposta_longa_confirma_o_resumo():
    """Baixinho (12/12): "É isso aí mesmo tá certo muito obrigado por enquanto se tiver mais alguma tem que esperar"
    não valia como sim (mais de 10 palavras) e o resumo saiu de novo."""
    from app.cerebro.extrator import normalizar
    from app.cerebro.turno import _confirma_o_resumo

    sim = ["É isso aí mesmo tá certo muito obrigado por enquanto se tiver mais alguma tem que esperar",
           "Sim", "Tá certo sim, pode gerar", "Certinho, muito obrigada pela atenção de vocês viu, Deus abençoe"]
    nao = ["Sim, mas o CPF tá errado", "Certo, só que o bairro é outro", "Isso mesmo, o número é 125",
           "Sim vou conferir depois", "Não está certo", "Ok vou ver com minha filha e te falo amanhã de manhã cedo"]
    for t in sim:
        assert _confirma_o_resumo(normalizar(t)), t
    for t in nao:
        assert not _confirma_o_resumo(normalizar(t)), t


def test_resumo_com_representante_legal_nao_troca_o_nome_da_crianca():
    """Baixinho (12/12): "Titular do contrato" + "Representante legal". O nome da mãe ia para o nome da criança e o
    contrato saiu com a criança errada e quem assina sem trocar."""
    from app.contrato.resumo_confirmado import dados_do_resumo

    bloco = ("*Titular do contrato*\nNome: Ana Teste Souza\nCPF: 529.982.247-25\nRG: não informado\n"
             "Data de nascimento: 31/08/2023\nEstado civil: solteira\n"
             "Endereço: Rua Um, nº 301, complemento quarto, bairro Centro, Vacaria/RS, CEP 95190-000\n"
             "*Representante legal*\nNome: Maria Teste Souza\nVínculo: mãe\nCPF: 111.444.777-35\n"
             "Estado civil: juntada\nEndereço: mesmo da Ana")
    d = dados_do_resumo(bloco)
    assert d["nome_menor"] == "Ana Teste Souza"
    assert d["cpf_menor"] == "529.982.247-25"
    assert d["nome_completo"] == "Maria Teste Souza"
    assert d["cpf"] == "111.444.777-35"
    assert d["estado_civil"] == "juntada"
    assert "mesmo" not in d.get("endereco", "")


def test_modelo_sem_campo_de_menor_contrato_no_nome_do_titular():
    """Baixinho (12/12): modelo LOAS do Fernando só tem CONTRATANTE. O titular do resumo vira quem assina."""
    from app.cerebro.turno import _resumo_no_modelo
    from app.contrato.resumo_confirmado import dados_do_resumo

    bloco = ("*Titular do contrato*\nNome: Ana Teste Souza\nCPF: 529.982.247-25\nEstado civil: solteira\n"
             "*Representante legal*\nNome: Maria Teste Souza\nVínculo: mãe\nCPF: 111.444.777-35\nEstado civil: juntada")
    loas = ("nome", "cpf", "endereco", "numero", "bairro", "cidade", "estado", "cep")
    d = _resumo_no_modelo(dados_do_resumo(bloco), loas)
    assert d["nome_completo"] == "Maria Teste Souza" and d["cpf"] == "111.444.777-35"
    assert "nome_menor" not in d and "cpf_menor" not in d
    so_titular = "*Titular do contrato*\nNome: Ana Teste Souza\nCPF: 529.982.247-25\nEstado civil: viúva"
    d = _resumo_no_modelo(dados_do_resumo(so_titular), loas)
    assert d["nome_completo"] == "Ana Teste Souza" and d["cpf"] == "529.982.247-25"
    com_menor = _resumo_no_modelo(dados_do_resumo(bloco), loas + ("nomecompletomenor",))
    assert com_menor["nome_menor"] == "Ana Teste Souza" and com_menor["nome_completo"] == "Maria Teste Souza"


def test_posso_seguir_nao_repete():
    """Elson (12/12): "Posso seguir com o próximo passo do seu caso?" saiu 3 vezes seguidas depois de "Sim"."""
    from app.cerebro.turno import TEXTO_DE_SEGUIR, TEXTO_SEM_O_BARRADO, Entrada, Saida, _pergunta_de_reserva

    hist = [{"autor": "você", "texto": TEXTO_SEM_O_BARRADO}, {"autor": "lead", "texto": "N"},
            {"autor": "você", "texto": TEXTO_DE_SEGUIR}, {"autor": "lead", "texto": "Sim"}]
    entrada = Entrada(escritorio={}, agente={}, etapa="sdr", historico=hist, novas=["Sim"], fatos={})
    assert _pergunta_de_reserva(entrada, Saida(fatos_depois={}), False, True) == ""


def test_mora_sozinha_vira_grupo_de_uma_pessoa():
    """Auditoria Fernando (12/12): "Moro sozinha" três vezes e a IA perguntava quem mora na casa."""
    from types import SimpleNamespace
    from app.cerebro import turno

    produto = SimpleNamespace(familia="bpc_idoso")
    for fala, esperado in (("Moro sozinha só vivo com o bolsa familia", 1), ("Eu moro sozinho", 1),
                           ("Moro com minha filha", None)):
        entrada = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=[fala], historico=[], fatos={})
        saida = turno.Saida(fatos_depois={"beneficiario_relacao": "proprio"})
        orig = turno._familia
        turno._familia = lambda p: "bpc_idoso"
        try:
            turno._mora_sozinho_pela_fala(entrada, produto, saida)
        finally:
            turno._familia = orig
        assert saida.fatos_depois.get("pessoas_na_casa") == esperado, fala


def test_followup_com_angulo_por_toque_e_etapa():
    """Varredura 12/12: o 2º toque padrão era "pergunte se ficou alguma dúvida"; no Closer cada toque tem um ângulo."""
    from app.followup import regras

    closer = [regras.instrucao_padrao(i, "closer") for i in range(4)]
    assert len(set(closer)) == 4 and "ficou alguma dúvida" not in closer[1]
    assert "documentos" in closer[1] and "só paga" in closer[1]
    assert regras.instrucao_padrao(9, "sdr") == regras.ANGULO_POR_ETAPA["sdr"][-1]
    assert regras.instrucao_padrao(1, "etapa_sem_angulo") == regras.INSTRUCAO_PASSO_PADRAO[1]


def test_closer_recebe_a_regra_de_fechamento():
    from app.cerebro import catalogo

    texto = catalogo.texto_do_bloco("papel_closer")
    assert "Adiamento" in texto and "OBJEÇÃO" in texto and "nunca \"que bom\"" in texto
    assert catalogo.REGRAS_DO_PAPEL["closer"] is catalogo.REGRA_FECHAMENTO


def test_preco_pesado_nao_vira_que_bom():
    """Elson (12/12): "Esse valor da pra mim / Sair pessado" → "Que bom que o valor cabe no seu orçamento!"."""
    from app.cerebro.turno import _preco_lido_ao_contrario

    assert _preco_lido_ao_contrario(["Esse valor da pra mim", "Sair pessado obrigada"],
                                    ["Que bom que o valor cabe no seu orçamento, fico feliz em ajudar!"])
    assert not _preco_lido_ao_contrario(["Pode ser, tá ótimo"], ["Que bom que deu certo!"])
    assert not _preco_lido_ao_contrario(["Ficou caro"], ["Entendo. Você só paga se o benefício sair."])


def test_tudo_certo_confirma_o_resumo():
    """Alves (13/12): "Sempre está tudo certo" (ditado de "Sim, está tudo certo") reenviou o resumo e o contrato não saiu."""
    from app.cerebro.extrator import normalizar
    from app.cerebro.turno import _confirma_o_resumo

    for t in ["Sempre está tudo certo", "Tá tudo certinho", "Olha, está tudo correto"]:
        assert _confirma_o_resumo(normalizar(t)), t
    for t in ["Não está tudo certo", "Tá tudo certo mas o CEP é outro", "Está tudo certo menos o número 12"]:
        assert not _confirma_o_resumo(normalizar(t)), t


def test_nome_curto_responde_a_pergunta_do_nome():
    """Coelho (12/12): "Lea" a "Antes de continuar, me diz seu nome?" virou "Não entendi bem, pode me explicar?"."""
    from types import SimpleNamespace
    from app.cerebro.turno import _responde_o_nome

    pediu = SimpleNamespace(historico=[{"autor": "você", "texto": "Antes de continuar, me diz seu nome?"}])
    outra = SimpleNamespace(historico=[{"autor": "você", "texto": "Em que ano foi o acidente?"}])
    assert _responde_o_nome(pediu, ["lea"])
    assert _responde_o_nome(pediu, ["ana", "lu"])
    assert not _responde_o_nome(outra, ["lea"])


async def test_rua_do_cep_vence_a_rua_anotada_que_nao_bate(monkeypatch):
    """Coelho (13/12, contrato assinado): o lead escreveu "Conselheiro nebias / Republica / Centro de SP" antes do CEP e o
    contrato saiu com "Republica" de rua. CEP de rua manda quando a rua anotada não tem nada dela."""
    from app.ferramentas import cep as ferramenta_cep
    from app.pipeline import Atendimento

    async def consultar(cep, **_):
        return ferramenta_cep.Endereco(cep="01203000", valido=True, mensagem="ok", tipo="rua",
                                       logradouro="Rua Conselheiro Nébias", bairro="Campos Elíseos", cidade="São Paulo",
                                       uf="SP", origem="teste")
    monkeypatch.setattr(ferramenta_cep, "consultar", consultar)
    fatos = {f["chave"]: f["valor"] for f in await Atendimento._enriquecer_por_cep(
        {"cep": "01203-000", "endereco": "Republica", "bairro": "Centro de Sp", "cidade": "São Paulo", "uf": "SP"})}
    assert fatos["endereco"] == "Rua Conselheiro Nébias" and fatos["bairro"] == "Campos Elíseos"
    # Rua que bate com a do CEP fica como o lead escreveu.
    fatos = {f["chave"]: f["valor"] for f in await Atendimento._enriquecer_por_cep(
        {"cep": "01203-000", "endereco": "R. Conselheiro Nebias", "bairro": "Centro", "cidade": "São Paulo", "uf": "SP"})}
    assert "endereco" not in fatos and "bairro" not in fatos


def test_aposentadoria_em_terceira_pessoa_nao_e_do_lead_e_auxilio_doenca_pergunta_se_ainda_recebe():
    """Fernando (13/12, Sergio): pediu o BPC para si, recebe auxílio-doença, e "Já é aposentada" (de outra pessoa) virou
    a aposentadoria dele: desqualificado. Fica a confirmar; e com auxílio-doença a IA pergunta se ainda é pago."""
    from app.cerebro import turno

    orig = turno._familia
    turno._familia = lambda p: "bpc_idoso"
    try:
        def rodar(trecho):
            entrada = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=[trecho], historico=[], fatos={})
            saida = turno.Saida(fatos_depois={"beneficiario_relacao": "proprio", "recebe_beneficio": "aposentadoria"},
                                fatos_novos=[{"chave": "recebe_beneficio", "valor": "aposentadoria", "trecho": trecho}])
            return turno._beneficio_a_confirmar(entrada, None, saida), saida
        linha, saida = rodar("Já é aposentada")
        assert linha == turno.LINHA_BENEFICIO_DE_QUEM
        assert saida.fatos_depois.get(turno.MARCA_BENEFICIO_A_CONFIRMAR) is True
        for trecho in ("Sou aposentado", "Eu já recebo aposentadoria"):
            assert rodar(trecho)[0] is None, trecho

        entrada = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=["ok"], historico=[], fatos={})
        assert turno._linha_auxilio_doenca(entrada, None, {"recebe_beneficio": "auxilio_doenca"}) == turno.LINHA_AUXILIO_DOENCA
        perguntou = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=["ok"], fatos={},
                                  historico=[{"autor": "você", "texto": "Você ainda recebe esse auxílio todo mês?"}])
        assert turno._linha_auxilio_doenca(perguntou, None, {"recebe_beneficio": "auxilio_doenca"}) is None
    finally:
        turno._familia = orig


def test_followup_varredura_13_12():
    """Varredura dos follow-ups (13/12): reserva sem "dúvida", cortesia não desfaz a pausa, profissão não vira nome e
    "vou mostrar pro meu marido" não é pausa temporária."""
    from app.cerebro.catalogo import nome_valido
    from app.cerebro.produto import DESCRICAO_INTENCOES_BASE
    from app.followup import regras, servico

    assert "dúvida" not in servico.TEXTO_RESERVA
    for t in ("🤝 obrigado", "Ok", "Obrigado, Deus abençoe"):
        assert servico._SO_CORTESIA.match(regras._sem_acento(t).strip()), t
    for t in ("voltei, quero seguir", "pode mandar o contrato"):
        assert not servico._SO_CORTESIA.match(regras._sem_acento(t).strip()), t
    assert nome_valido("Promotor") is None and nome_valido("Promotor de vendas") is None
    assert "mostrar/falar com meu" in DESCRICAO_INTENCOES_BASE["pausa_temporaria"]


def test_closer_confere_motivo_que_veio_do_sdr():
    """Varredura de 13/12 (Coelho c21da191): "já recebo auxílio-acidente" ficou gravado no SDR e o lead assinou contrato
    no Closer. O Closer confirma uma vez o motivo que já estava nos fatos (não desqualifica direto)."""
    from app.cerebro import turno

    config = {"catalogo": {"slug": "auxilio_acidente"}}
    entrada = turno.Entrada(escritorio={}, agente={}, etapa="closer", novas=["ok"], historico=[], fatos={})
    saida = turno.Saida(fatos_depois={"ja_recebe_auxilio_acidente": "sim"})
    linha = turno._motivo_que_veio_do_sdr(entrada, config, saida)
    assert linha and "Só pra eu não errar" in linha
    assert saida.fatos_depois.get(turno.MARCA_DESQ_DO_SDR_CONFERIDA) == "ja_recebe_auxilio_acidente"
    # Já conferido: não pergunta de novo.
    entrada2 = turno.Entrada(escritorio={}, agente={}, etapa="closer", novas=["ok"], historico=[],
                             fatos={turno.MARCA_DESQ_DO_SDR_CONFERIDA: "ja_recebe_auxilio_acidente"})
    assert turno._motivo_que_veio_do_sdr(entrada2, config, turno.Saida(fatos_depois={"ja_recebe_auxilio_acidente": "sim"})) is None


def test_toque_do_sdr_atrasado_demais_nao_sai():
    """13/12: toques da migração com base de 29/11 a 06/12 iam sair juntos na segunda. SDR atrasado > 3 dias não sai;
    do Closer em diante sai."""
    from datetime import datetime, timedelta, timezone
    from app.followup import regras, servico

    config = regras.Config.de({"ativo": True})
    agora = datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc)
    velho = {"passo": 0, "base": agora - timedelta(days=9)}
    recente = {"passo": 0, "base": agora - timedelta(hours=40)}
    assert servico.toque_velho_do_sdr(velho, "sdr", config, agora)
    assert not servico.toque_velho_do_sdr(velho, "closer", config, agora)
    assert not servico.toque_velho_do_sdr(recente, "sdr", config, agora)


async def test_lead_que_volta_perde_a_etiqueta_nunca_respondeu():
    """Pedido do dono (13/12): quem ganhou "Nunca Respondeu" e volta a responder perde a etiqueta."""
    from types import SimpleNamespace
    from app import automacoes
    from app.pipeline import Atendimento

    filas = []

    async def a_tirar(id_lead):
        return "m1" if id_lead == "L" else None

    async def enfileirar(**k):
        filas.append(k)

    eu = SimpleNamespace(repo=SimpleNamespace(nunca_respondeu_a_tirar=a_tirar, enfileirar_acoes=enfileirar))
    await Atendimento._tirar_nunca_respondeu(eu, SimpleNamespace(id="E"), SimpleNamespace(id="L"))
    await Atendimento._tirar_nunca_respondeu(eu, SimpleNamespace(id="E"), SimpleNamespace(id="X"))
    assert len(filas) == 1
    acao = filas[0]["acoes"][0]
    assert acao["chave_unica"] == "L:nunca_respondeu_saiu:m1"
    assert acao["dados"]["remover"] == [automacoes.ETIQUETA_NUNCA_RESPONDEU] and acao["dados"]["adicionar"] == []
