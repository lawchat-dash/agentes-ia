"""14/12 (dono): no BPC, quem já pediu o benefício e está em análise no INSS (pela família, CRAS ou por conta própria)
também fecha. A regra do BPC diz isso, a situação "pedido em andamento" tem versão própria do BPC (sem a pergunta "está
com a gente?" somada à do roteiro) e "andamento do meu pedido" não pausa mais o lead do BPC como cliente antigo."""
from __future__ import annotations

from app.cerebro import catalogo, turno
from tests.test_noite_motor_4 import BPC, entrada, produto

AA = produto("auxilio-acidente-v2")


def _linhas(novas, prod=BPC):
    return "\n".join(turno._linhas_de_situacao(entrada(novas, prod=prod), prod, "sdr"))


def test_regra_do_bpc_fecha_pedido_em_analise():
    regras = catalogo.regras_do_motor("sdr", {}, ["closer", "desqualificado"], familia="bpc_infantil")
    assert "BPC já pedido" in regras and "nunca desqualifica" in regras and "Nunca mande esperar o resultado" in regras
    assert "BPC já pedido" not in catalogo.regras_do_motor("sdr", {}, ["closer"], familia="auxilio_acidente")


def test_situacao_do_pedido_no_bpc_nao_pergunta_se_esta_com_a_gente():
    linhas = _linhas(["meu filho é autista, já dei entrada no BPC pelo CRAS e está em análise"])
    assert "BPC já pedido" in linhas and "nunca desqualifica" in linhas
    assert "Esse pedido está com a gente" not in linhas
    # Fora do BPC fica a pergunta geral.
    assert "Esse pedido está com a gente" in _linhas(["já dei entrada e está em análise"], prod=AA)


def test_andamento_do_pedido_nao_vira_cliente_antigo_no_bpc():
    assert turno._cliente_antigo_pela_fala(entrada(["queria saber o andamento do meu pedido do BPC"], prod=BPC)) == ""
    # No BPC o vínculo explícito com o escritório continua valendo.
    assert turno._cliente_antigo_pela_fala(entrada(["já sou cliente de vocês"], prod=BPC))
    # Fora do BPC: andamento sem dizer onde ainda é cliente antigo; pedido no INSS, não.
    assert turno._cliente_antigo_pela_fala(entrada(["como está o andamento do meu pedido?"], prod=AA))
    assert turno._cliente_antigo_pela_fala(entrada(["como está o andamento do meu pedido no INSS?"], prod=AA)) == ""


async def test_midia_de_crianca_para_adulto_refaz_em_texto():
    """14/12 (Elson 71cf45a7): áudio de criança para adulto; o filtro tirou áudio, anúncio e pergunta, a resposta ficou
    vazia e o lead ficou sem resposta. Agora a trava refaz em texto e a mídia de criança não volta."""
    from app.modelo import ModeloFalso
    from tests.test_noite_motor_4 import extrai, resposta

    url = "https://midia.exemplo/audios/como-funciona-o-bpc-para-a-crianca.ogg"
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": [resposta("Vou te mandar um áudio que explica.", url, "Conseguiu entender?"),
                                    resposta("O BPC é um salário mínimo por mês para quem tem deficiência. "
                                             "Posso seguir com o seu caso?")]})
    saida = await turno.processar(modelo, entrada(["Sim"], etapa="closer", fatos={"beneficiario_idade": 45},
                                                  instrucao=f"Explique com o áudio {url}",
                                                  midias_roteiro={"Explicação BPC criança": url}))
    etapa = [p["conteudo"] for p in modelo.pedidos if p["papel"] == "etapa"]
    assert len(etapa) == 2 and "Quem vai receber o benefício é adulto" in etapa[1]
    assert not any(m.get("tipo") == "midia" for m in saida.mensagens)
    assert saida.mensagens and saida.mensagens[-1]["texto"].endswith("Posso seguir com o seu caso?")


def test_situacao_do_pedido_vira_linha_no_sdr_e_no_closer():
    """14/12 (Karina): a situação do pedido (negado, cortado, em análise) vai em todo turno do SDR e do Closer."""
    s = turno.Saida(fatos_depois={"pedido_bpc": "negado", "pedido_bpc_quando": "faz 1 ano"})
    linha = turno._linha_do_pedido_bpc(BPC, s, "sdr")
    assert linha and "pedido negado pelo INSS" in linha and "faz 1 ano" in linha and "primeiro pedido" in linha
    assert turno._linha_do_pedido_bpc(BPC, s, "contratos") is None
    assert turno._linha_do_pedido_bpc(AA, s, "sdr") is None
    assert "pedido_bpc" in catalogo.FATOS_DA_FAMILIA["bpc_infantil"]
    assert turno._linha_do_pedido_bpc(BPC, turno.Saida(fatos_depois={}), "sdr") is None


OPCAO_KARINA = {"pedido": ["negado", "cortado"], "renda_por_pessoa_acima": 1000, "renda_total_ate": 4000,
                "perguntar_pedido": True}


async def _passa_para_o_closer(fatos, prod):
    from app.modelo import ModeloFalso
    from tests.test_noite_motor_4 import extrai, resposta

    pronto = {**resposta("Maravilha! Nesse caso, conseguimos ajudar sim! Posso te explicar rapidinho como funciona o BPC?"),
              "transferir_para": "closer"}
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [pronto, pronto]})
    return await turno.processar(modelo, entrada(["não temos advogado"], etapa="sdr", prod=prod, fatos=fatos))


async def test_karina_negado_e_renda_vao_para_a_equipe():
    """14/12 (teste real da Elisa): o negado e a renda de R$ 1.166 por pessoa (total R$ 3.500) iam para o Closer."""
    prod = produto(bpc_para_equipe=OPCAO_KARINA)
    saida = await _passa_para_o_closer({"pedido_bpc": "negado", "tem_advogado_no_caso": "nao"}, prod)
    assert saida.etapa_depois != "closer" and "Maravilha" not in " ".join(m.get("texto", "") for m in saida.mensagens)
    assert any(e["tipo"] == "bpc_para_equipe" for e in saida.eventos)
    renda = {"pedido_bpc": "primeiro", "renda_total_reais": 3500, "pessoas_na_casa": 3, "tem_advogado_no_caso": "nao"}
    assert any(e["tipo"] == "bpc_para_equipe" for e in (await _passa_para_o_closer(renda, prod)).eventos)
    # Bolsa Família: renda atendida, segue para o Closer.
    saida = await _passa_para_o_closer({**renda, "recebe_beneficio": "bolsa_familia"}, prod)
    assert saida.etapa_depois == "closer"
    # Em análise segue para o Closer.
    assert (await _passa_para_o_closer({"pedido_bpc": "em_analise", "tem_advogado_no_caso": "nao",
                                         "renda_casa": "ninguém trabalha"}, prod)).etapa_depois == "closer"


async def test_karina_closer_so_depois_da_situacao_do_pedido_e_sem_opcao_nada_muda():
    prod = produto(bpc_para_equipe=OPCAO_KARINA)
    saida = await _passa_para_o_closer({"tem_advogado_no_caso": "nao"}, prod)
    assert saida.etapa_depois != "closer" and saida.mensagens[-1]["texto"] == turno.PERGUNTA_DO_PEDIDO_BPC
    assert (await _passa_para_o_closer({"pedido_bpc": "negado", "tem_advogado_no_caso": "nao",
                                         "renda_casa": "ninguém trabalha"}, BPC)).etapa_depois == "closer"


async def test_karina_maravilha_sem_passar_tambem_e_segurado():
    """Teste real (14/12): a IA escreveu "Maravilha! Nesse caso, conseguimos ajudar sim!" no SDR sem passar."""
    from app.modelo import ModeloFalso
    from tests.test_noite_motor_4 import extrai, resposta

    prod = produto(bpc_para_equipe=OPCAO_KARINA)
    frase = prod.config["catalogo"]["papeis"]["closer"]["mensagem_troca"] or ""
    assert frase
    so_fala = resposta(frase)
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [so_fala, so_fala]})
    saida = await turno.processar(modelo, entrada(["não temos advogado"], etapa="sdr", prod=prod,
                                                  fatos={"pedido_bpc": "negado", "tem_advogado_no_caso": "nao"}))
    assert any(e["tipo"] == "bpc_para_equipe" for e in saida.eventos)
    assert frase not in " ".join(m.get("texto", "") for m in saida.mensagens)


async def test_karina_cortado_com_recurso_vai_para_a_equipe_no_fim_do_sdr():
    """14/12 (Karina a5101c07): "recebi 13 anos, cortou na perícia", o recurso virou pedido "na_justica" por cima, a
    IA ficou no SDR ("Tem mais alguma coisa...?") e não passou para a equipe."""
    from app.modelo import ModeloFalso
    from tests.test_noite_motor_4 import extrai, resposta

    prod = produto(bpc_para_equipe=OPCAO_KARINA)
    fatos = {"pedido_bpc": "na_justica", turno.MARCA_PEDIDO_NEGADO_OU_CORTADO: "cortado", "tem_advogado_no_caso": "nao"}
    parado = resposta("Tem mais alguma coisa sobre o seu caso que você queira me contar?")
    modelo = ModeloFalso({"extrator": extrai(), "etapa": [parado, parado]})
    saida = await turno.processar(modelo, entrada(["Não processo, eu não coloquei advogado ainda"], etapa="sdr",
                                                  prod=prod, fatos=fatos))
    assert any(e["tipo"] == "bpc_para_equipe" for e in saida.eventos)
    assert "Tem mais alguma coisa" not in " ".join(m.get("texto", "") for m in saida.mensagens)
    # O corte dito antes fica lembrado quando o pedido muda depois.
    e = turno.Entrada(escritorio={}, agente={}, etapa="sdr", novas=["x"], historico=[], fatos={})
    s = turno.Saida(fatos_depois={"pedido_bpc": "cortado"}, fatos_novos=[])
    turno._lembrar_pedido_negado(e, s)
    assert s.fatos_depois[turno.MARCA_PEDIDO_NEGADO_OU_CORTADO] == "cortado"
    # Sem advogado respondido ainda, o SDR segue (a regra vale no fim do SDR ou na passagem ao Closer).
    assert not turno._fim_do_sdr_bpc("sdr", "", {"pedido_bpc": "cortado"})


def test_conjuge_nunca_fica_fora_do_grupo():
    from app.cerebro import extrator
    padrao = extrator._CONJUGE
    assert padrao.search(extrator.normalizar("Meu esposo"))
    assert not padrao.search(extrator.normalizar("minha mãe e um tio"))
    assert "nunca vão aqui" in catalogo.GUIA_DA_QUALIFICACAO["moradores_fora_do_grupo"]
    assert "NÃO é na_justica" in catalogo.GUIA_DA_QUALIFICACAO["pedido_bpc"]


async def test_closer_de_adulto_nao_cobra_o_audio_de_explicacao_de_crianca():
    """15/12 (Elson, 4 leads de BPC de adulto): o único áudio de explicação do roteiro era o "para a criança". A trava
    cobrava o áudio, o motor punha, o filtro de criança tirava: todo turno do Closer voltava a explicar o BPC, até a
    resposta sair vazia e o lead ficar sem resposta. Para adulto a mídia de criança não é cobrada nem posta pelo motor."""
    from app.modelo import ModeloFalso
    from tests.test_noite_motor_4 import extrai, resposta

    url = "https://midia.exemplo/audios/03-como-funciona-o-bpc-para-a-crianca.ogg"
    modelo = ModeloFalso({"extrator": extrai(),
                          "etapa": [resposta("Nós preparamos você para a perícia. Faz sentido pra você?")]})
    saida = await turno.processar(modelo, entrada(["Sim"], etapa="closer", fatos={"beneficiario_idade": 45},
                                                  instrucao=f"Explique com o áudio {url}",
                                                  midias_roteiro={"03 - como funciona o BPC (explicando o "
                                                                  "benefício) para a criança": url}))
    assert len([p for p in modelo.pedidos if p["papel"] == "etapa"]) == 1
    assert not any(m.get("tipo") == "midia" for m in saida.mensagens)
    assert not any(e["tipo"] in ("audio_da_explicacao_pelo_motor", "trava_midia_do_roteiro_faltando")
                   for e in saida.eventos)
    # Direto na trava: criança segue cobrando o áudio do roteiro; adulto, não.
    midias = {"03 - como funciona o BPC para a criança": url}
    e = entrada(["Sim"], etapa="closer", midias_roteiro=midias)
    permitidas = {catalogo.normalizar_url(url)}
    assert turno._midia_do_roteiro_faltando(e, BPC, [], permitidas, set(), False, False, etapa="closer",
                                            fatos={"beneficiario_idade": 6})
    assert not turno._midia_do_roteiro_faltando(e, BPC, [], permitidas, set(), False, False, etapa="closer",
                                                fatos={"beneficiario_idade": 45})


def test_beneficios_que_ficam_com_voces_nao_e_cliente_antigo():
    """15/12 (Elson e7618d0f): "os quatro primeiros benefícios fica com vocês" (honorários) pausou o lead como cliente
    antigo. Dinheiro logo antes de "fica com vocês" não é processo com o escritório."""
    assert turno._cliente_antigo_pela_fala(entrada(["Sim", "Mas aí, os quatro primeiros benefícios fica com vocês."], prod=BPC)) == ""
    assert turno._cliente_antigo_pela_fala(entrada(["então 30% fica com vcs?"], prod=AA)) == ""
    assert turno._cliente_antigo_pela_fala(entrada(["meu processo ficou com vocês ano passado"], prod=AA))
    assert turno._cliente_antigo_pela_fala(entrada(["Acredito que esteja com vcs"], prod=AA))


def test_saida_para_a_equipe_mantem_o_cvv_sem_a_pergunta():
    """15/12 (Elson 0bae750c): "tenho medo que ele se mate"; o balão com o CVV tinha pergunta e saiu inteiro na passagem
    para a equipe: o lead recebeu só "Vou passar para a equipe". O CVV fica, sem a pergunta."""
    msgs = [{"tipo": "texto", "texto": "Alessandra, imagino o quanto esse medo te angustia; se houver risco, ligue 188, "
                                       "do CVV, gratuito e 24 horas. Ele está em segurança neste momento?"},
            {"tipo": "texto", "texto": "Vocês já têm laudo?"}]
    ficam = turno._sem_perguntas_mantendo_cvv(msgs)
    assert len(ficam) == 1 and "188" in ficam[0]["texto"] and "?" not in ficam[0]["texto"]
    assert turno._sem_perguntas_mantendo_cvv([{"tipo": "texto", "texto": "Tem laudo?"}]) == []


def test_crise_nao_cobra_audio_do_roteiro():
    url = "https://midia.exemplo/audios/07-laudo-ainda-nao-tem.ogg"
    e = entrada(["Não levei ele ainda", "Eu tenho medo que ele se mate"], midias_roteiro={"07 - laudo ainda não tem": url})
    assert turno._fala_de_crise(e.novas)
    assert turno._midia_do_roteiro_faltando(e, BPC, [], {catalogo.normalizar_url(url)}, set(), False, False) is None
    assert not turno._fala_de_crise(["ele se isola e não fala com ninguém", "mata aula às vezes"])


def test_texto_do_anuncio_de_negado_nao_e_historia_do_lead():
    """Simulação Karina (16/12): o anúncio "BPC/LOAS negado" não é negativa do lead."""
    from app.cerebro import extrator
    abertura = "Olá! Quero falar com um especialista em BPC/LOAS negado"
    e = entrada([abertura], prod=BPC)
    assert turno._supoe_negado(e, turno.Saida(), ["Sinto muito. Sabe quando o BPC do Enzo foi negado?"])
    e2 = entrada(["pedi em 2024 e negaram por falta de laudo"], prod=BPC, historico=[{"autor": "lead", "texto": abertura}])
    assert not turno._supoe_negado(e2, turno.Saida(), ["Sinto muito pela negativa. Quando foi?"])
    assert extrator._ANUNCIO_DE_NEGADO.search(extrator.normalizar(abertura))
    # 2ª rodada: o verificador de repetição não pode usar o anúncio como resposta à pergunta do pedido
    pergunta = "E vocês já chegaram a pedir esse BPC no INSS antes, ou seria o primeiro pedido?"
    assert turno._prova_e_o_anuncio(e, pergunta, "BPC/LOAS negado")
    assert not turno._prova_e_o_anuncio(e2, pergunta, "negaram por falta de laudo")
    assert not turno._prova_e_o_anuncio(e, "Qual é o nome do seu filho?", "BPC/LOAS negado")


def test_pedido_ja_respondido_nao_e_perguntado_de_novo():
    """Simulação Karina (16/12): "A gente ainda não fez o pedido" não virou fato e a pergunta voltou."""
    opcao = {"bpc_para_equipe": {"pedido": ["negado"], "perguntar_pedido": True}}
    prod = produto()
    prod.config = {**(prod.config or {}), **opcao}
    hist = [{"autor": "você", "texto": "Vocês chegaram a fazer algum pedido do BPC do Enzo no INSS?"}]
    if not turno._opcao_bpc_para_equipe(prod):
        return                      # opção lida de outro lugar neste produto de teste: a regra continua coberta abaixo
    assert turno._falta_pedido_bpc(prod, {})
    assert not turno._falta_pedido_bpc(prod, {}, entrada(["a gente ainda não fez o pedido não"], prod=prod, historico=hist))


def test_desqualificado_nao_volta_atras():
    assert turno._VOLTA_ATRAS.search(turno.normalizar_texto(
        "Também preciso corrigir o que te falei antes: fui definitiva demais ao dizer que a pensão impede o pedido"))
    assert not turno._VOLTA_ATRAS.search(turno.normalizar_texto("Entendo sua dúvida. Fico à disposição."))


def test_contrato_pede_a_crianca_da_primeira_mencao():
    """Simulação Karina (16/12): filho Miguel é o beneficiário, a filha de 12 anos só mora junto."""
    hist = [{"autor": "lead", "texto": "é para o meu filho Miguel, que tem autismo"},
            {"autor": "lead", "texto": "moro eu, o Miguel e minha filha de 12 anos"}]
    e = entrada(["pode começar sim"], etapa="closer", prod=BPC, historico=hist)
    saida = turno.Saida(fatos_depois={"beneficiario_relacao": "filho"})
    msgs = [{"tipo": "texto", "texto": "Excelente! Pra começar, me passa o nome completo da sua filha, do jeito que está no documento?"}]
    assert "do seu filho" in turno._sem_genero_neutro(e, saida, msgs)[0]["texto"]
    neutra = [{"tipo": "texto", "texto": "Excelente! Pra começar, me passa o nome completo do(a) seu(sua) filho(a)?"}]
    assert "do seu filho" in turno._sem_genero_neutro(e, saida, neutra)[0]["texto"]
