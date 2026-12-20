"""O turno do cérebro com um modelo de mentira: prova o que o CÓDIGO garante."""

from app.cerebro import turno
from app.cerebro.travas import conferir
from app.cerebro.formatador import formatar
from app.modelo import ErroModelo, ModeloFalso

SEM_INTENCAO = {n: False for n in (
    "pediu_humano", "pediu_para_parar", "engano", "aceitou_honorarios", "recusou", "diz_que_assinou")}


def extrai(fatos=(), sinais=(), **intencoes):
    return {
        "fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos],
        "sinais": list(sinais),
        "intencoes": {**SEM_INTENCAO, **intencoes},
    }


def fala(*textos):
    return {"mensagens": [{"tipo": "texto", "texto": t, "chave": ""} for t in textos]}


def entrada(novas, etapa="sdr", **extra):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas), **extra)


async def test_fato_com_trecho_e_aceito_e_a_ia_pergunta_o_que_falta():
    modelo = ModeloFalso({
        "extrator": extrai([("acidente_descricao", "caí da moto", "caí da moto"), ("acidente_ano", "2022", "em 2022")]),
        "etapa": fala("Poxa, sinto muito pelo acidente.", "Ficou com alguma sequela ou limitação?"),
    })
    saida = await turno.processar(modelo, entrada(["oi, caí da moto em 2022"]))
    assert saida.situacao == "respondido" and saida.etapa_depois == "sdr"
    assert saida.fatos_depois == {"acidente_descricao": "caí da moto", "acidente_ano": 2022}
    assert saida.faltam[0] == "sequela"
    assert [m["texto"] for m in saida.mensagens] == [
        "Poxa, sinto muito pelo acidente.", "Ficou com alguma sequela ou limitação?"]
    # O agente recebeu só a pergunta do que falta.
    assert "se ficou com alguma sequela" in modelo.pedidos[1]["conteudo"]


async def test_fato_inventado_e_descartado():
    modelo = ModeloFalso({
        "extrator": extrai([("aposentado", "sim", "sou aposentado")]),   # o lead não disse isso
        "etapa": fala("Me conta o que aconteceu?"),
    })
    saida = await turno.processar(modelo, entrada(["bom dia"]))
    assert saida.fatos_depois == {}
    assert saida.fatos_rejeitados[0]["motivo"] == "trecho_nao_encontrado"
    assert saida.etapa_depois == "sdr"                                   # não desqualificou por invenção
    assert saida.eventos[0]["tipo"] == "fato_sem_prova"


async def test_trecho_aceita_diferenca_de_acento_e_maiuscula():
    modelo = ModeloFalso({
        "extrator": extrai([("vinculo_na_data", "clt", "Tinha carteira assinada")]),
        "etapa": fala("Entendi."),
    })
    saida = await turno.processar(modelo, entrada(["tinha  CARTEIRA assinada sim"]))
    assert saida.fatos_depois == {"vinculo_na_data": "clt"}


async def test_troca_de_etapa_vale_no_mesmo_turno():
    fatos = {"acidente_descricao": "queda", "acidente_ano": 2023, "sequela": "sim",
             "aposentado": "nao", "tem_advogado_no_caso": "nao"}
    modelo = ModeloFalso({
        "extrator": extrai([("vinculo_na_data", "clt", "carteira assinada")]),
        "etapa": fala("Pelo que você contou, vale a pena o escritório cuidar do seu caso."),
    })
    saida = await turno.processar(modelo, entrada(["tinha carteira assinada"], fatos=fatos))
    assert (saida.etapa_antes, saida.etapa_depois) == ("sdr", "closer")
    assert "ETAPA: explicar como o escritório pode ajudar" in modelo.pedidos[1]["sistema"]
    assert saida.decisoes[0]["resultado"] == "qualificado"


async def test_desqualificado_encerra_depois_da_mensagem():
    modelo = ModeloFalso({
        "extrator": extrai([("aposentado", "sim", "já sou aposentado")]),
        "etapa": fala("Entendi. Nesse caso o escritório não consegue atuar, mas fico à disposição."),
    })
    saida = await turno.processar(modelo, entrada(["já sou aposentado"]))
    assert saida.etapa_depois == "desqualificado"
    assert (saida.estado_lead, saida.motivo_estado) == ("encerrado", "desqualificado:aposentado")
    assert "já é aposentada" in modelo.pedidos[1]["conteudo"]            # motivo em linguagem simples


async def test_promessa_e_refeita_uma_vez():
    modelo = ModeloFalso({
        "extrator": extrai(),
        "etapa": [fala("Pode ficar tranquilo, você vai ganhar!"), fala("Me conta como foi o acidente?")],
    })
    saida = await turno.processar(modelo, entrada(["tenho direito?"]))
    assert saida.reprovacoes[0][0]["codigo"] == "promessa" and saida.reprovacoes[1] == []
    assert saida.mensagens[0]["texto"] == "Me conta como foi o acidente?"
    assert "SUA RESPOSTA ANTERIOR FOI RECUSADA" in modelo.pedidos[2]["conteudo"]


async def test_reprovou_duas_vezes_nao_manda_o_texto_da_ia():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [fala("É garantido!"), fala("Com certeza você ganha.")]})
    saida = await turno.processar(modelo, entrada(["e aí?"]))
    assert saida.estado_lead == "pausado" and saida.motivo_estado == "trava_persistente"
    assert saida.mensagens[0]["texto"] == turno.MENSAGENS_FIXAS["seguranca"]
    assert saida.eventos[-1]["tipo"] == "trava_persistente"


async def test_pediu_humano_pausa_sem_chamar_o_agente():
    modelo = ModeloFalso({"extrator": extrai(pediu_humano=True)})
    saida = await turno.processar(modelo, entrada(["quero falar com uma pessoa"]))
    assert (saida.estado_lead, saida.motivo_estado) == ("pausado", "pediu_humano")
    assert len(modelo.pedidos) == 1


async def test_pediu_para_parar_encerra():
    modelo = ModeloFalso({"extrator": extrai(pediu_para_parar=True)})
    saida = await turno.processar(modelo, entrada(["para de me mandar mensagem"]))
    assert saida.estado_lead == "encerrado"


async def test_sinal_passa_para_a_equipe():
    modelo = ModeloFalso({"extrator": extrai(sinais=["quer_videochamada"])})
    saida = await turno.processar(modelo, entrada(["pode ser por chamada de vídeo?"]))
    assert saida.estado_lead == "pausado" and saida.eventos[0]["tipo"] == "sinal_quer_videochamada"


async def test_ia_fora_do_ar_fica_em_silencio_e_avisa():
    def cai(_sistema, _conteudo):
        raise ErroModelo("sem_credito")

    saida = await turno.processar(ModeloFalso({"extrator": cai}), entrada(["oi"]))
    assert saida.situacao == "erro" and saida.mensagens == []
    assert saida.eventos[0]["gravidade"] == "critico" and saida.eventos[0]["responsavel"] == "cliente"


def _texto(t):
    return [{"tipo": "texto", "texto": t}]


def _codigos(texto, etapa="sdr", honorarios=None, faltam=("sequela",)):
    return {r.codigo for r in conferir(_texto(texto), etapa=etapa, honorarios=honorarios, midias={}, faltam=faltam)}


def test_travas():
    assert _codigos("Me conta como foi o acidente?") == set()
    assert "link" in _codigos("Veja em https://exemplo.com")
    assert "termo_tecnico" in _codigos("Você perdeu a qualidade de segurado.")
    assert "dado_pessoal_fora_de_hora" in _codigos("Me passa seu CPF?")
    assert "dado_pessoal_fora_de_hora" not in _codigos("Me passa seu CPF?", etapa="coleta_dados")
    assert "muitas_perguntas" in _codigos("Tudo bem? Como foi o acidente?")
    assert "texto_interno" in _codigos("Vou te passar para o closer.")
    assert "honorarios" in _codigos("Cobramos 20% no final.")                          # fora do closer
    assert "honorarios" in _codigos("Cobramos 20% no final.", etapa="closer", honorarios="30% do valor recebido")
    assert "honorarios" not in _codigos("São 30% só no final.", etapa="closer", honorarios="30% do valor recebido")
    assert "pergunta_no_encerramento" in _codigos("Posso ajudar em algo mais?", etapa="desqualificado", faltam=())
    assert "resposta_vazia" in {r.codigo for r in conferir([], etapa="sdr", honorarios=None, midias={}, faltam=())}


def test_formatador():
    saida = formatar(_texto("**Oi, Maria!**\n\nMe conta — com calma — como foi?"))
    assert [m["texto"] for m in saida] == ["Oi, Maria!", "Me conta, com calma, como foi?"]
    longo = formatar(_texto(" ".join(["Esta é uma frase de tamanho médio para o teste."] * 12)))
    assert len(longo) > 1 and all(len(m["texto"]) <= 320 for m in longo)


async def test_auditor_confirma_recusa_ou_falha():
    # Confirmado: pausa e manda a mensagem do auditor.
    # (12/12: "não sabe ler" deixou de pausar; o exemplo de sinal que pausa passou a ser a videochamada.)
    modelo = ModeloFalso({"extrator": extrai(sinais=["quer_videochamada"]),
                          "auditor": {"valido": True, "motivo": "pediu videochamada", "mensagem": "Sem problema! Vou te mandar um áudio, tá bom?"}})
    saida = await turno.processar(modelo, entrada(["quero falar por videochamada"], modelo_auditor="gpt-6-luna"))
    assert saida.estado_lead == "pausado" and saida.sinais == ["quer_videochamada"]
    assert saida.mensagens[0]["texto"] == "Sem problema! Vou te mandar um áudio, tá bom?"
    assert saida.contexto["auditor"][0]["valido"] is True

    # Recusado: segue o atendimento normal, sem pausar.
    modelo = ModeloFalso({"extrator": extrai(sinais=["quer_audio"]),
                          "auditor": {"valido": False, "motivo": "só mandou áudio", "mensagem": "x"},
                          "etapa": fala("Entendi. Como foi o acidente?")})
    saida = await turno.processar(modelo, entrada(["(áudio) oi"], modelo_auditor="gpt-6-luna"))
    assert saida.estado_lead is None and saida.sinais == [] and saida.mensagens[0]["texto"] == "Entendi. Como foi o acidente?"
    assert any(e["tipo"] == "sinal_recusado" for e in saida.eventos)

    # Auditor fora do ar: chama a equipe por segurança, com a mensagem fixa.
    modelo = ModeloFalso({"extrator": extrai(sinais=["quer_videochamada"])})
    saida = await turno.processar(modelo, entrada(["dá pra fazer chamada de vídeo?"], modelo_auditor="gpt-6-luna"))
    assert saida.estado_lead == "pausado" and saida.mensagens[0]["texto"] == turno.MENSAGENS_FIXAS["sinal"]
    assert any(e["tipo"] == "auditor_falhou" for e in saida.eventos)


async def test_engano_explicito_encerra():
    modelo = ModeloFalso({"extrator": extrai(engano=True)})
    saida = await turno.processar(modelo, entrada(["Boa tarde, eu cliquei errado, foi engano. Desculpa"]))
    assert saida.estado_lead == "encerrado" and saida.motivo_estado == "engano"


async def test_fui_enganado_nao_encerra_por_engano():
    """Dono (15/12, todos os clientes): "fui enganado" foi lido como "foi engano" e o lead foi encerrado."""
    for fala_do_lead in ("Fui enganado pelo outro advogado", "Se não me engano foi em 2018", "não foi engano não"):
        modelo = ModeloFalso({"extrator": extrai(engano=True), "agente": fala("Entendo. Me conta o que aconteceu?")})
        saida = await turno.processar(modelo, entrada([fala_do_lead]))
        assert saida.estado_lead != "encerrado", fala_do_lead
        assert any(e["tipo"] == "engano_recusado" for e in saida.eventos)
    assert turno.engano_explicito(["número errado"]) and turno.engano_explicito(["mandei sem querer"])
    assert not turno.engano_explicito(["eles me enganaram no INSS"]) and not turno.engano_explicito(["me enganei na data"])


def test_pedido_de_ir_ao_escritorio_vira_presencial():
    """Paloma (15/12): "Marcar para ir no seu escritório" e "tenho que ir no seu escritório" não viravam pedido presencial."""
    assert turno._quer_ir_ao_escritorio(["Marcar para ir no seu escritório e você me mostrar uns processos"])
    assert turno._quer_ir_ao_escritorio(["Olha não faço nada assim tenho que ir no seu escritório pra vermos isso pode ser?"])
    assert turno._quer_ir_ao_escritorio(["Prefiro ir aí pessoalmente"])
    for frase in ("Onde fica o escritório de vcs", "não preciso ir no escritório né?", "vou ir no médico amanhã",
                  "ele vai ir lá na perícia", "moro perto de vargem grande"):
        assert not turno._quer_ir_ao_escritorio([frase]), frase


async def test_ir_ao_escritorio_marca_o_sinal_sem_o_extrator():
    modelo = ModeloFalso({"extrator": extrai(), "auditor": {"validos": []}, "agente": fala("Entendo! Por aqui é mais rápido. Qual é o seu nome completo?")})
    saida = await turno.processar(modelo, entrada(["tenho que ir no seu escritório pra vermos isso"], etapa="contratos"))
    assert "atendimento_presencial" in (saida.sinais or [])


def test_reserva_do_contrato_nao_oferece_resumo_ja_mostrado():
    """Meire (15/12): resumo mostrado e confirmado, "Estamos gerando o seu contrato." e a reserva oferecia o resumo de novo."""
    from unittest import mock
    from app.contrato import dados as cdados
    with mock.patch.object(cdados, "validar_dados", return_value=({}, [])):
        sem_resumo = turno.Entrada(escritorio="E", agente="J", etapa="contratos", novas=["Sim"], historico=[])
        assert turno._pergunta_de_reserva(sem_resumo, turno.Saida(), True, True) == \
            "Posso te mostrar o resumo dos dados para você conferir?"
        com_resumo = turno.Entrada(escritorio="E", agente="J", etapa="contratos", novas=["Sim"], historico=[
            {"autor": "você", "texto": "Nome completo: Maria Teste\nCPF: 000.000.000-00\nEstado civil: solteira"}])
        assert turno._pergunta_de_reserva(com_resumo, turno.Saida(), True, True) == ""
        # Andre (15/12, 6792fb3c): o resumo saiu nesta mesma resposta.
        nesta = [{"tipo": "texto", "texto": "Vamos confirmar:\nNome completo: Maria Teste\nCPF: 000.000.000-00"}]
        assert turno._pergunta_de_reserva(sem_resumo, turno.Saida(), True, True, atuais=nesta) == ""


def test_resumo_ja_mostrado_nao_sai_solto_de_novo():
    """15/12 (Alves 76fcd673): o bloco de dados saiu sozinho duas vezes depois de o lead confirmar."""
    from types import SimpleNamespace
    resumo = "Nome completo: Fulano de Tal\nCPF: 000.000.000-00\nEstado civil: Casado"
    e = SimpleNamespace(historico=[{"autor": "você", "texto": "Vamos confirmar juntos os seus dados:\n" + resumo}])
    s = SimpleNamespace(eventos=[])
    msgs = [{"tipo": "texto", "texto": "O prazo varia conforme a análise do INSS."}, {"tipo": "texto", "texto": resumo}]
    assert turno._sem_resumo_repetido_solto(e, s, msgs, "contratos") == msgs[:1]
    assert turno._sem_resumo_repetido_solto(e, s, [{"tipo": "texto", "texto": resumo}], "contratos") == [
        {"tipo": "texto", "texto": turno.TEXTO_GERAR_COM_OS_DADOS}]
    com_pergunta = [{"tipo": "texto", "texto": resumo}, {"tipo": "texto", "texto": "Está tudo certo agora?"}]
    assert turno._sem_resumo_repetido_solto(e, s, com_pergunta, "contratos") == com_pergunta
    novo = SimpleNamespace(historico=[])
    assert turno._sem_resumo_repetido_solto(novo, s, msgs, "contratos") == msgs


def test_lead_que_escreveu_sem_registro_nao_tem_o_periodo_de_graca_barrado():
    """16/12 (Alves 76fcd673): "Mas não era registrado" e um "Isso" mal lido gravou CLT; a trava barrou o Período de
    Graça pedido pela IA e o lead informal fechou contrato."""
    from types import SimpleNamespace
    sem = SimpleNamespace(historico=[{"autor": "lead", "texto": "Trabalhava de servente \nMas não era registrado"}],
                          novas=["Não tenho advogado"])
    assert turno._lead_disse_sem_registro(sem)
    assert turno._lead_disse_sem_registro(SimpleNamespace(historico=[], novas=["Tinha um mês q eu tinha saído da empresa"]))
    com = SimpleNamespace(historico=[{"autor": "lead", "texto": "Sim, era registrado de carteira"}], novas=["Não"])
    assert not turno._lead_disse_sem_registro(com)


def test_desempregado_na_data_do_acidente_pede_o_periodo_de_graca_antes_do_closer():
    """16/12 (Gasparotto 94349c47): saiu da empresa 1 mês antes do acidente e foi ao Closer sem o Período de Graça."""
    from types import SimpleNamespace
    e = SimpleNamespace(historico=[], novas=["Garçom"])
    assert turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois={"demissao_meses_antes_do_acidente": 1}))
    assert turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois={"vinculo_na_data": "desempregado"}))
    assert not turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois={"vinculo_na_data": "clt"}))
    assert not turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois={"vinculo_na_data": "rural"}))


def test_zero_meses_antes_do_acidente_e_ainda_empregado():
    """17/12 (Cleyton ad78a00e): "abandonei o emprego depois" gravou 0 meses antes do acidente, com CLT na data."""
    from types import SimpleNamespace
    e = SimpleNamespace(historico=[], novas=["Sim"])
    clt_zero = {"vinculo_na_data": "clt", "demissao_meses_antes_do_acidente": 0}
    assert not turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois=clt_zero))
    assert turno._sem_vinculo_na_data_pelo_lead(
        e, SimpleNamespace(fatos_depois={"vinculo_na_data": "clt", "demissao_meses_antes_do_acidente": 2}))


def test_saiu_da_empresa_antes_do_acidente_nao_e_clt_na_data():
    """Juiz 08-16/12 (Meire 74c0a0e5): saiu em 2020, por conta própria, acidente em 2023; o "clt" era o emprego antigo."""
    from types import SimpleNamespace
    e = SimpleNamespace(historico=[], novas=["Sim"])
    antes = {"vinculo_na_data": "clt", "demissao_ano": 2020, "acidente_ano": 2023}
    assert turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois=antes))
    depois = {"vinculo_na_data": "clt", "demissao_ano": 2008, "acidente_ano": 2006}
    assert not turno._sem_vinculo_na_data_pelo_lead(e, SimpleNamespace(fatos_depois=depois))


def test_motivo_de_desqualificar_anotado_segura_a_passagem_para_o_closer():
    """Juiz 08-16/12 (Coelho 2afa02ff): aposentado já anotado e a IA disse "Maravilha! Nós podemos te ajudar"."""
    from types import SimpleNamespace
    from tests.test_noite_motor_4 import produto
    aa = produto("auxilio-acidente-v2")
    e = SimpleNamespace(historico=[], novas=["Mas ele não aposentou por invalidez"], fatos={})
    com = turno.Saida(fatos_depois={"aposentado": "sim", "vinculo_na_data": "clt", "sequela": "sim"})
    orientacao = turno._motivo_na_passagem(e, aa, com)
    assert orientacao and "aposentado" in orientacao and "Não passe para o Closer" in orientacao
    sem = turno.Saida(fatos_depois={"aposentado": "nao", "vinculo_na_data": "clt", "sequela": "sim"})
    assert turno._motivo_na_passagem(e, aa, sem) is None


def test_apresentacao_vai_antes_da_resposta_na_primeira_mensagem():
    """16/12 (Elson ff2dd857): "Quem decide é o INSS..." saiu antes de "Olá! Sou a Emma"."""
    from types import SimpleNamespace
    msgs = [{"tipo": "texto", "texto": "Quem decide é o INSS, considerando a condição de saúde e a renda."},
            {"tipo": "texto", "texto": "Olá! Sou a Emma, do escritório X 😊 O benefício seria para você?"}]
    novo = turno._apresentacao_primeiro(SimpleNamespace(historico=[]), msgs)
    assert [m["texto"][:4] for m in novo] == ["Olá!", "Quem", "O be"]          # 19/12 (dono): a pergunta por último
    assert turno._apresentacao_primeiro(SimpleNamespace(historico=[{"autor": "você", "texto": "Oi"}]), msgs) == msgs


def test_texto_pronto_com_caracteres_invisiveis_e_texto_de_anuncio():
    """16/12 (Gasparotto, Inlead): "O\u200c\u200blá! Quero saber se tenho direito ao auxílio-acidente." depois da abertura."""
    from types import SimpleNamespace
    e = SimpleNamespace(historico=[{"autor": "você", "texto": "Em que mês e ano aconteceu o acidente?"}],
                        novas=["O\u200c\u200b\u200clá! Quero\u200b saber se tenho direito ao auxílio-acidente."])
    assert turno._so_texto_de_anuncio(e)


def test_sim_ao_resumo_seguido_de_outra_pergunta_vale_como_confirmacao():
    """16/12 (Elson 43f4a13c): "Certo" + "Qual procedimento depois do contrato.?" e o resumo saiu de novo."""
    assert turno._confirma_no_lote(["Certo", "Qual procedimento depois do contrato.?"])
    assert not turno._confirma_no_lote(["Certo", "Mas o CPF está errado"])
    assert turno._confirma_no_lote(["Sim, está tudo certo"])


def test_quero_saber_se_tenho_direito_sem_o_beneficio_nao_e_texto_de_anuncio():
    from types import SimpleNamespace
    e = SimpleNamespace(historico=[{"autor": "você", "texto": "Me conta o que aconteceu?"}],
                        novas=["quero saber se tenho direito"])
    assert not turno._so_texto_de_anuncio(e)


def test_travas_da_noite_16_12():
    """Juiz Claude 08-16/12 e leitura da noite: frase igual já respondida, formalização sem aceite, veredito da equipe e
    presunção do que o lead não disse."""
    from types import SimpleNamespace
    vinculo = "Agora vou confirmar algumas informações importantes sobre seu vínculo com o INSS, tudo bem?"
    e = SimpleNamespace(historico=[{"autor": "você", "texto": vinculo}, {"autor": "lead", "texto": "Sim"}], novas=["Ok"])
    assert turno._ja_mandou_igual(e, [vinculo]) == (vinculo, "Sim")
    assert turno._ja_mandou_igual(e, ["Em que mês e ano aconteceu o acidente?"]) is None
    resumo = "Nome: Ana\nCPF: 123\nEstá tudo certo?"
    e2 = SimpleNamespace(historico=[{"autor": "você", "texto": resumo}, {"autor": "lead", "texto": "o CPF tá errado"}], novas=[])
    assert turno._ja_mandou_igual(e2, [resumo]) is None                 # resumo corrigido sai de novo
    formalizar = "Perfeito! Vamos avançar para a formalização. Podemos iniciar a coleta dos seus dados?"
    assert turno._formaliza_sem_aceite(SimpleNamespace(novas=["E demora muito?"]), "closer", [formalizar])
    assert turno._formaliza_sem_aceite(SimpleNamespace(novas=["Pode sim"]), "closer", [formalizar]) is None
    assert turno._formaliza_sem_aceite(SimpleNamespace(novas=["vou pensar"]), "closer", [formalizar])
    assert turno._formaliza_sem_aceite(SimpleNamespace(novas=["não sei te dizer"]), "closer", [formalizar]) is None
    assert turno._formaliza_sem_aceite(SimpleNamespace(novas=["E demora?"]), "sdr", [formalizar]) is None
    eq = SimpleNamespace(historico=[{"autor": "atendente", "texto": "Infelizmente o senhor não tem direito, pois não tinha carteira."}])
    assert turno._equipe_disse_que_nao_segue(eq)
    assert turno._equipe_disse_que_nao_segue(SimpleNamespace(historico=[{"autor": "atendente", "texto": "Bom dia!"}])) is None
    p = SimpleNamespace(historico=[{"autor": "lead", "texto": "nunca pedi nada"}], novas=["ok"])
    assert turno._presume_o_que_o_lead_nao_disse(p, ["Como você já pediu, vou te explicar."])
    assert turno._presume_o_que_o_lead_nao_disse(p, ["Vou considerar que você recebeu auxílio-doença até 2018."])
    p2 = SimpleNamespace(historico=[{"autor": "lead", "texto": "dei entrada em março"}], novas=["sim"])
    assert turno._presume_o_que_o_lead_nao_disse(p2, ["Como você já pediu, vou te explicar."]) is None


def test_doenca_sem_acidente_nao_vai_ao_closer_do_auxilio():
    """Dono 16/12: doença sem acidente desqualifica (Coelho cf9b9ec8: válvula do coração); doença do trabalho segue."""
    from types import SimpleNamespace
    coracao = SimpleNamespace(historico=[{"autor": "lead", "texto": "tenho problema na válvula do coração"}], novas=["sim"])
    assert turno._doenca_sem_acidente(coracao)
    queda = SimpleNamespace(historico=[{"autor": "lead", "texto": "caí da escada e depois tive um infarto"}], novas=[])
    assert not turno._doenca_sem_acidente(queda)
    hernia = SimpleNamespace(historico=[{"autor": "lead", "texto": "hérnia de disco por carregar peso no serviço"}], novas=[])
    assert not turno._doenca_sem_acidente(hernia)
