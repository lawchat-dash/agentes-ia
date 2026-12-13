"""Lições das conversas reais do Auxílio (09/12)."""
from __future__ import annotations

from app.cerebro import turno


def _e(novas, ultima):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas),
                         historico=[{"autor": "você", "texto": ultima}, ])


def test_profissao_curta_e_resposta():
    for fala in ("Bancário", "Rodoviário / Cobrador de ônibus", "Só remédios"):
        pergunta = "Você tem algum gasto fixo com o tratamento?" if "remédio" in fala else \
            "E qual era a sua profissão na época do acidente?"
        palavras = turno.normalizar_texto(fala).split()
        assert turno._responde_pergunta_aberta(_e([fala], pergunta), palavras), fala
    assert not turno._responde_pergunta_aberta(_e(["asdfg"], "Qual era a sua profissão?"), ["asdfg"])
    assert not turno._responde_pergunta_aberta(_e(["Prami"], "Você recebe benefício?"), ["prami"])


def test_pergunta_de_lugar_nao_e_golpe():
    assert turno._so_pergunta_de_lugar(turno.normalizar_texto("Onde fica o escritório de vc?"))
    assert turno._so_pergunta_de_lugar(turno.normalizar_texto("Vcs são de onde"))
    assert not turno._so_pergunta_de_lugar(turno.normalizar_texto("Onde fica? Tenho medo de golpe"))
    assert not turno._so_pergunta_de_lugar(turno.normalizar_texto("isso é verdade mesmo?"))


def test_reserva_nunca_pergunta_aposentadoria():
    from types import SimpleNamespace
    produto = SimpleNamespace(config={"familia": "auxilio_acidente"}, beneficio="auxilio_acidente")
    fatos = {"acidente_ano": 2018, "auxilio_doenca": "nao", "sequela": "sim", "vinculo_na_data": "clt"}
    pergunta = turno._proxima_pergunta_do_sdr(produto, "sdr", fatos) or ""
    assert "aposent" not in pergunta.lower()


def test_so_depois_que_acabar():
    ruins = ["Exatamente, Francisco. Você só pode pedir o auxílio-acidente depois que seu auxílio por incapacidade acabar, em maio.",
             "Você só pode iniciar o pedido do auxílio-acidente após o término do seu auxílio por incapacidade, que termina em maio.",
             "Francisco, enquanto você estiver recebendo auxílio-doença, não é possível pedir o auxílio-acidente."]
    for t in ruins:
        assert turno._so_depois_que_acabar([t]), t
    bom = ("O auxílio-acidente começa quando o auxílio-doença acabar, mas só pode dar entrada depois que ele terminar: "
           "assinando agora, a equipe já deixa tudo pronto e dá entrada na hora certa.")
    assert not turno._so_depois_que_acabar([bom])
    assert not turno._so_depois_que_acabar(["Você estava registrado com carteira assinada?"])


def test_advogado_inventado_no_encerramento():
    from types import SimpleNamespace
    textos = ["Entendi! Vi aqui que o seu caso já está sendo acompanhado por outro advogado.",
              "Por uma questão de ética profissional, não posso analisar o processo enquanto houver uma representação ativa."]
    hist = [{"autor": "lead", "texto": "Estava desempregado e agora estou de novo."},
            {"autor": "você", "texto": "Pelo que você me contou... me avisa se algo mudou."}]
    entrada = turno.Entrada(escritorio="e", agente="Graziele", etapa="desqualificado", novas=["Tudo certo"], historico=hist)
    saida = SimpleNamespace(fatos_depois={})                                   # nunca perguntado sobre advogado
    assert turno._advogado_negado(saida, "", "desqualificado", textos, entrada)
    com_advogado = turno.Entrada(escritorio="e", agente="Graziele", etapa="desqualificado",
                                 novas=["tenho um advogado que cuida disso"], historico=[])
    assert not turno._advogado_negado(saida, "", "desqualificado", textos, com_advogado)
    assert not turno._advogado_negado(SimpleNamespace(fatos_depois={"tem_advogado_no_caso": "sim"}), "",
                                      "desqualificado", textos, entrada)


def test_saida_depois_do_acidente():
    assert turno._saida_depois_do_acidente({"demissao_ano": 2008, "acidente_ano": "1996"})
    assert not turno._saida_depois_do_acidente({"demissao_ano": 1995, "acidente_ano": 1996})
    assert not turno._saida_depois_do_acidente({"acidente_ano": 1996})


def test_mensagem_antes_da_pergunta():
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from app.pipeline import Atendimento
    t = datetime(2026, 12, 9, 22, 38, tzinfo=timezone.utc)
    hist = [SimpleNamespace(autor="ia", texto="Essas vantagens fariam diferença no seu dia a dia?", enviada_em=t + timedelta(seconds=13))]
    antes = [SimpleNamespace(enviada_em=t + timedelta(seconds=1))]
    depois = [SimpleNamespace(enviada_em=t + timedelta(seconds=40))]
    assert Atendimento._novas_antes_da_pergunta(antes, hist)
    assert not Atendimento._novas_antes_da_pergunta(depois, hist)
    assert not Atendimento._novas_antes_da_pergunta(antes, [])


def test_respostas_claras_nao_viram_nao_entendi():
    from types import SimpleNamespace
    saida = SimpleNamespace(fatos_novos=[], intencoes={}, sinais=[])
    e = _e(["Com certeza"], "Essas vantagens fariam diferença no seu dia a dia?")
    assert turno._tipo_de_conteudo(e, saida) == "conteudo"
    e = _e(["Auxiliar de manutenção de máquina de padaria"], "E qual era a sua profissão na época do acidente?")
    assert turno._tipo_de_conteudo(e, saida) == "conteudo"


def test_respostas_claras_nao_viram_nao_entendi():
    from types import SimpleNamespace
    saida = SimpleNamespace(fatos_novos=[], intencoes={}, sinais=[])
    e = _e(["Com certeza"], "Essas vantagens fariam diferença no seu dia a dia?")
    assert turno._tipo_de_conteudo(e, saida) == "conteudo"
    e = _e(["Auxiliar de manutenção de máquina de padaria"], "E qual era a sua profissão na época do acidente?")
    assert turno._tipo_de_conteudo(e, saida) == "conteudo"


def test_assinou_com_outro_advogado():
    for fala in ("Eu até assinei com o advogado, mas ele não entrou em contato comigo mais.",
                 "ele pegou, mas nem começou, só assinei os contratos e não resolveu nada",
                 "fiz procuração pra uma doutora lá"):
        assert turno._assinou_com_outro_advogado(_e([fala], "Você já possui advogado?")), fala
    for fala in ("conversei com um advogado mas não assinei nada" , "assinei a carteira em 2019", "não tenho advogado"):
        assert not turno._assinou_com_outro_advogado(_e([fala], "Você já possui advogado?")), fala


def test_advogada_arrumada_e_enxurrada_da_antonia():
    fala = ("Ela arrebentou na minha viria, eu trabalhava na fábrica na época, e aí eu arrumei uma advogada aqui da "
            "cidade, ela tá mexendo com esse estranho, nunca dá resposta de nada")
    assert turno._assinou_com_outro_advogado(_e([fala], "Qual era sua profissão?"))
    audio = "Olá, aqui é do escritório X. Eu sou a advogada responsável pelo seu processo."
    assert turno._assinou_com_outro_advogado(_e([audio], "Me diz seu nome?"))
    assert not turno._assinou_com_outro_advogado(_e(["não tenho advogado nenhum"], "Você já possui advogado?"))
    lote = ["[O lead enviou uma imagem. O que dá para ver:] laudo"] * 8 + ["A sua PERÍCIA MÉDICA do INSS foi agendada " * 10]
    assert turno._enxurrada(_e(lote, "Me diz seu nome?"))
    assert not turno._enxurrada(_e(["[O lead enviou uma imagem. O que dá para ver:] laudo", "oi"], "Me diz seu nome?"))


def test_profissao_repetida_nao_e_liberada_por_fato_do_acidente():
    hist = [{"autor": "você", "texto": "E qual era a sua profissão na época do acidente?"},
            {"autor": "lead", "texto": "Recepcionista no hospital"}, {"autor": "lead", "texto": "Mas estava como cargo comicidado"}]
    e = turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=["Que e cargo de confiança"], historico=hist,
                      fatos={"nome": "Ana Maria Souza"})
    fatos = [{"chave": "acidente_tipo", "valor": "queda fora do trabalho", "fonte": "extrator"}]
    assert not turno._fatos_respondem(e, fatos, "Ana, qual era sua profissão na época do acidente?")
    assert turno._fatos_respondem(e, [{"chave": "profissao", "valor": "recepcionista", "fonte": "extrator"}],
                                  "Ana, qual era sua profissão na época do acidente?")


def test_pergunta_de_pensao_no_auxilio_e_barrada():
    assert "pensao_no_auxilio" in turno.TRAVAS_COM_RECORTE
    assert turno._PERGUNTA_DE_PENSAO.search(turno.normalizar_texto("Essa pensão é do INSS, por morte de alguém?"))


def test_numero_colado_no_texto_da_ia():
    from types import SimpleNamespace
    pergunta = "Achei aqui: Rua D, no bairro X, em Y/PA. Qual o número da casa? Se tiver complemento, me manda junto."
    e = turno.Entrada(escritorio="e", agente="Laura", etapa="contratos", historico=[{"autor": "você", "texto": pergunta}],
                      novas=["Achei aqui: Rua D, n° 41B, no bairro X, em Y/PA. Qual o número da casa?"])
    saida = SimpleNamespace(fatos_novos=[], fatos_depois={})
    turno._numero_da_casa_pela_resposta(e, saida)
    assert saida.fatos_depois.get("numero_casa") == "41B"
    e2 = turno.Entrada(escritorio="e", agente="Laura", etapa="contratos", historico=[{"autor": "você", "texto": pergunta}],
                       novas=["12"])
    saida2 = SimpleNamespace(fatos_novos=[], fatos_depois={})
    turno._numero_da_casa_pela_resposta(e2, saida2)
    assert saida2.fatos_depois.get("numero_casa") == "12"


def test_dados_descartados_vao_para_a_ia_conferir():
    from types import SimpleNamespace
    saida = SimpleNamespace(fatos_rejeitados=[
        {"chave": "acidente_ano", "valor": 2020, "motivo": "data_sem_prova"},
        {"chave": "nome", "valor": "Oii", "motivo": "valor_nao_aceito"},
        {"chave": "sequela", "valor": "sim", "motivo": "fora_do_assunto"}], fatos_depois={"sequela": "sim"})
    assert turno._dados_a_conferir(saida) == "acidente_ano=2020"
    assert "siga o que ele disse" in turno.LINHA_FICHA_E_RASCUNHO and "erro" not in turno.LINHA_FICHA_E_RASCUNHO


def test_renda_da_conversa_diverge_da_ficha_no_bpc():
    from types import SimpleNamespace
    from tests.test_noite_motor_3 import BPC as bpc
    lista = "Minha mãe recebe um salário mínimo. Minha filha recebe pensão alimentícia de uns 800 reais. E eu trabalho, ganho 1900"
    entrada = SimpleNamespace(historico=[{"autor": "você", "texto": "quem trabalha?"}, {"autor": "lead", "texto": lista}],
                              novas=["só isso mesmo"])
    fatos = {"renda_total_reais": 1000, "pessoas_na_casa": 3}
    linha = turno._renda_da_conversa_diverge(entrada, bpc, fatos)
    assert linha and "NÃO bate" in linha and "4.321" in linha
    entrada.historico.append({"autor": "você", "texto": "Somando tudo, a renda da casa fica uns R$ 4.321 por mês, certo?"})
    entrada.novas = ["isso"]
    assert "NÃO bate" not in (turno._renda_da_conversa_diverge(entrada, bpc, fatos) or "NÃO bate")
    assert turno._renda_da_conversa_diverge(entrada, bpc, {"renda_total_reais": 4300, "pessoas_na_casa": 3}) is None


def test_auditoria_10_12_casos_graves():
    from tests.test_noite_motor_3 import BPC
    n = turno.normalizar_texto
    assert turno._RISCO_A_VIDA.search(n("Até contra a minha própria vida já tentei não aguento mais"))
    assert not turno._RISCO_A_VIDA.search(n("minha vida está difícil com essa dor"))
    assert turno._para_e_pra_quem(["Para. Meu. Genrro"])
    assert turno._para_e_pra_quem(["pra minha filha"])
    assert not turno._para_e_pra_quem(["Para de me mandar mensagem"])
    assert not turno._para_e_pra_quem(["Pare"])
    fatos = {"beneficiario_relacao": "proprio", "condicao_saude": "dependente de crack"}
    if turno._familia(BPC) == "bpc_infantil":
        assert turno._adulto_so_hiv_ou_dependencia(BPC, fatos)
        assert not turno._adulto_so_hiv_ou_dependencia(BPC, {"beneficiario_relacao": "filho", "condicao_saude": "crack"})
    assert "comissionado ou de confiança" in turno.LINHA_PERGUNTA_DO_REGIME


def test_texto_quebrado_auditoria_10_12():
    from app.cerebro import sem_robo
    t = "O benefcio seria para o seu filho(a), para voc ou para outra pessoa da famlia?"
    assert sem_robo.limpar_texto(t) == "O benefício seria para o seu filho(a), para você ou para outra pessoa da família?"
    assert sem_robo.limpar_texto("Voc recebeu?") == "Você recebeu?"
    assert sem_robo.limpar_texto("Você recebeu o benefício?") == "Você recebeu o benefício?"
    assert turno._complemento_da_anterior("Pode ser aproximado. ")
    assert turno._complemento_da_anterior("Se sim, por quanto tempo? ")
    assert not turno._complemento_da_anterior("Você trabalhava de carteira assinada na época do acidente? ")


def test_ainda_nao_e_nao():
    from app.cerebro import resposta_curta
    from app.cerebro.extrator import normalizar
    assert resposta_curta.sim_nao(normalizar("Ainda não"), "Ainda não") == ("nao", True)
    assert resposta_curta.sim_nao(normalizar("ainda"), "ainda") is None


def test_profissao_ja_respondida():
    from types import SimpleNamespace
    h = [{"autor": "você", "texto": "Qual era a sua profissão na época do acidente?"},
         {"autor": "lead", "texto": "Encarregada Serviço Gerais"}]
    e = SimpleNamespace(historico=h, novas=["Em condomínio"])
    assert turno._profissao_ja_respondida(e, ["Me fala qual era sua profissão na época do acidente?"])
    e2 = SimpleNamespace(historico=[h[0]], novas=["não entendi"])
    assert not turno._profissao_ja_respondida(e2, ["Qual era a sua profissão na época do acidente?"])
    assert not turno._profissao_ja_respondida(e, ["Você trabalhava de carteira assinada?"])


def test_respostas_validas_nao_viram_nao_entendi():
    from types import SimpleNamespace
    h = [{"autor": "você", "texto": "O benefício seria para o seu filho(a), para você ou para outra pessoa da família?"}]
    for fala in ("Eu", "Sem problemas", "Solteiro", "Vou ter alguns contratos talvez alguma nota de café em vendas"):
        e = SimpleNamespace(novas=[fala], historico=h)
        s = SimpleNamespace(fatos_novos=[], intencoes={}, sinais=[])
        assert turno._tipo_de_conteudo(e, s) == "conteudo", fala
    e = SimpleNamespace(novas=["kkk"], historico=h)
    assert turno._tipo_de_conteudo(e, SimpleNamespace(fatos_novos=[], intencoes={}, sinais=[])) == "vazio"


def test_profissao_nao_vira_nome():
    from app.cerebro.catalogo import nome_valido
    assert nome_valido("Encarregada Serviço Gerais") is None
    assert nome_valido("Maria Aparecida") == "Maria Aparecida"


def test_pescador_artesanal_e_segurado_especial():
    from types import SimpleNamespace
    e = SimpleNamespace(historico=[{"autor": "lead", "texto": "Era segurado como pescador artesanal."}], novas=["sim"])
    assert turno._segurado_especial(e, SimpleNamespace(fatos_depois={}))
    e2 = SimpleNamespace(historico=[{"autor": "lead", "texto": "trabalhava numa loja"}], novas=["sim"])
    assert not turno._segurado_especial(e2, SimpleNamespace(fatos_depois={}))
    assert turno._segurado_especial(e2, SimpleNamespace(fatos_depois={"vinculo_na_data": "rural"}))


def test_cliente_pergunta_do_andamento():
    n = turno.normalizar_texto
    # 13/12: "andamento"/"novidade" saíram para _ANDAMENTO_DO_CASO (não vale no Pedido em Análise); fora dele, segue igual
    assert turno._ANDAMENTO_DO_CASO.search(n("Oi boa tarde como está o andamento das coisas"))
    assert turno._ANDAMENTO_DO_CASO.search(n("tem novidade do meu processo?"))
    assert not turno._CLIENTE_ANTIGO_PELA_FALA.search(n("como funciona o auxílio?"))
    assert not turno._CLIENTE_ANTIGO_PELA_FALA.search(n("já mandei os documentos pra vocês"))


def test_bpc_autismo_com_adulto():
    from types import SimpleNamespace
    from tests.test_noite_motor_3 import BPC
    assert turno._beneficiario_adulto_no_bpc_infantil(BPC, {"beneficiario_idade": 43})
    assert turno._beneficiario_adulto_no_bpc_infantil(BPC, {"beneficiario_relacao": "proprio"})
    assert not turno._beneficiario_adulto_no_bpc_infantil(BPC, {"beneficiario_idade": 7})
    saida = SimpleNamespace(fatos_depois={"beneficiario_idade": 41}, eventos=[])
    msgs = [{"tipo": "midia", "url": "https://x/audio/como-funciona-o-bpc-para-a-crianca.mp3"},
            {"tipo": "texto", "texto": "O BPC é um salário mínimo por mês."}]
    assert turno._sem_midia_de_crianca_para_adulto(BPC, saida, msgs) == msgs[1:]
    assert turno._sem_midia_de_crianca_para_adulto(BPC, saida, msgs[:1]) == msgs[:1]


def test_followup_nao_diz_que_explicou_o_que_nao_explicou():
    from app.followup.agente import retomada_insegura
    h = [{"autor": "você", "texto": "Posso te explicar como funciona o Auxílio Acidente?"}]
    t = ["Já te expliquei que o auxílio-acidente é um benefício mensal que você recebe mesmo trabalhando. Ficou alguma dúvida?"]
    assert retomada_insegura(t, h) == "disse que já explicou algo que não explicou"
    h2 = h + [{"autor": "você", "texto": "O auxílio-acidente é um benefício mensal que você recebe mesmo trabalhando."}]
    assert retomada_insegura(t, h2) is None


def test_reorganizacao_10_12_regras_no_motor():
    from app.cerebro import catalogo
    aa = catalogo.regras_do_motor("sdr", {"calculadora": True}, ["desqualificado", "closer"], familia="auxilio_acidente")
    assert "Período de Graça (faz a conta)" in aa and "pescador artesanal" in aa and "cliente_antigo" in aa
    bpc = catalogo.regras_do_motor("sdr", {"calculadora": True}, ["desqualificado"], familia="bpc_infantil")
    assert "data do acidente" not in bpc and "pescador" not in bpc
    assert "ASSINADOS com outro advogado" in bpc
