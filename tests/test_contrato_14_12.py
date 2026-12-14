"""Dados do contrato de 14/12: o lead escreveu certo (ou corrigiu) e o contrato/resumo saiu errado. Dados inventados."""
from app.cerebro import turno
from app.contrato import resumo_confirmado


def _entrada(etapa="contratos", novas=("ok",), historico=(), fatos=None, de_audio=()):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, novas=list(novas), historico=list(historico),
                         fatos=dict(fatos or {}), novas_de_audio=list(de_audio))


def _saida(entrada, novos=()):
    saida = turno.Saida(fatos_depois=dict(entrada.fatos), fatos_novos=[dict(f, fonte="extrator") for f in novos])
    for f in novos:
        saida.fatos_depois[f["chave"]] = f["valor"]
    return saida


def _ia(texto):
    return {"autor": "você", "texto": texto}


# ---------------------------------------------------------------- caso 1 (Elson b365da17): Sorocaba virou São Paulo
def test_resposta_da_naturalidade_nao_troca_a_cidade_do_endereco():
    e = _entrada(novas=["Campinas. Capital"], fatos={"cidade": "Itu", "uf": "SP", "cep": "13300-000"},
                 historico=[_ia("Qual é a sua nacionalidade e naturalidade (cidade e estado onde você nasceu)?")])
    s = _saida(e, [{"chave": "cidade", "valor": "Campinas", "trecho": "Campinas. Capital"}])
    turno._naturalidade_nao_e_endereco(e, s)
    assert s.fatos_depois["cidade"] == "Itu"
    assert s.fatos_depois["naturalidade"] == "Campinas"
    assert not any(f["chave"] == "cidade" for f in s.fatos_novos)


def test_cidade_pedida_no_endereco_continua_valendo():
    e = _entrada(novas=["Campinas"], fatos={"cidade": "Itu"}, historico=[_ia("Em que cidade você mora?")])
    s = _saida(e, [{"chave": "cidade", "valor": "Campinas", "trecho": "Campinas"}])
    turno._naturalidade_nao_e_endereco(e, s)
    assert s.fatos_depois["cidade"] == "Campinas"


def test_cidade_e_uf_sozinhas_depois_do_resumo_corrigem_a_cidade():
    resumo = "DADOS DO BENEFICIÁRIO:\nNome completo: Fulano de Tal\nCPF: 529.982.247-25\nENDEREÇO:\nRua A, 1, Centro, São Paulo/SP"
    e = _entrada(novas=["Itu.sp"], fatos={"cidade": "São Paulo", "uf": "SP"},
                 historico=[_ia(resumo), _ia("Está tudo certo para eu gerar o contrato?")])
    s = _saida(e)
    turno._cidade_corrigida_pelo_lead(e, s)
    assert (s.fatos_depois["cidade"], s.fatos_depois["uf"]) == ("Itu", "SP")
    # Fora da coleta, ou respondendo à naturalidade, não mexe.
    for outra in (_entrada(etapa="sdr", novas=["Itu.sp"], fatos={"cidade": "São Paulo"}),
                  _entrada(novas=["Itu.sp"], fatos={"cidade": "São Paulo"},
                           historico=[_ia("Qual a sua naturalidade?")])):
        s2 = _saida(outra)
        turno._cidade_corrigida_pelo_lead(outra, s2)
        assert s2.fatos_depois["cidade"] == "São Paulo"


def test_resumo_com_lugar_na_nacionalidade_vira_naturalidade():
    dados = resumo_confirmado.dados_do_resumo(
        "Nome completo: Fulano de Tal\nCPF: 529.982.247-25\nNacionalidade e naturalidade: São Paulo, Capital/SP")
    assert "nacionalidade" not in dados and dados["naturalidade"] == "São Paulo, Capital/SP"
    dados = resumo_confirmado.dados_do_resumo(
        "Nome completo: Fulano de Tal\nCPF: 529.982.247-25\nNacionalidade e naturalidade: Brasileira, Itu/SP")
    assert dados["nacionalidade"] == "Brasileira" and dados["naturalidade"] == "Itu/SP"
    assert "nacionalidade" not in resumo_confirmado.dados_do_resumo("Nome: Fulano\nCPF: 1\nNacionalidade: Minas Gerais")


# ---------------------------------------------------------------- caso 2 (Fernando 264f78ca): Josué virou José
def test_nome_escrito_pelo_lead_com_outra_grafia_corrige_o_nome_lido_do_documento():
    e = _entrada(novas=["Brasileiro\nJoaquim Pereira de Souza"], fatos={"nome_completo": "Joaquin Pereira de Souza"})
    s = _saida(e, [{"chave": "nacionalidade", "valor": "Brasileiro", "trecho": "Brasileiro"}])
    turno._nome_reescrito_pelo_lead(e, s)
    assert s.fatos_depois["nome_completo"] == "Joaquim Pereira de Souza"


def test_nome_de_outra_pessoa_ou_do_audio_nao_troca_o_nome():
    fatos = {"nome_completo": "Joaquim Pereira de Souza"}
    for novas, audio in ((["Maria Marques de Sousa"], ()), (["Joaquin Pereira de Souza"], ["Joaquin Pereira de Souza"]),
                         (["Joaquim Pereira de Souza Lima"], ())):
        e = _entrada(novas=novas, fatos=fatos, de_audio=audio)
        s = _saida(e)
        turno._nome_reescrito_pelo_lead(e, s)
        assert s.fatos_depois["nome_completo"] == "Joaquim Pereira de Souza"


# ---------------------------------------------------------------- caso 3 (Paloma ce8324f9)
def test_rg_nao_apaga_o_cpf_valido():
    e = _entrada(novas=["010.491.494-0"], fatos={"cpf": "529.982.247-25"},
                 historico=[_ia("Agora me informe o seu RG, por favor.")])
    s = _saida(e, [{"chave": "cpf", "valor": "010.491.494-0", "trecho": "010.491.494-0"},
                   {"chave": "rg", "valor": "010.491.494-0", "trecho": "010.491.494-0"}])
    turno._cpf_valido_mantido(e, s)
    assert s.fatos_depois["cpf"] == "529.982.247-25" and s.fatos_depois["rg"] == "010.491.494-0"
    # CPF válido novo (correção) passa.
    s2 = _saida(e, [{"chave": "cpf", "valor": "111.444.777-35", "trecho": "111.444.777-35"}])
    turno._cpf_valido_mantido(e, s2)
    assert s2.fatos_depois["cpf"] == "111.444.777-35"


def test_cpf_com_ponto_no_lugar_do_hifen_fica_formatado():
    from app.contrato.dados import formatar_cpf
    assert formatar_cpf("529.982.247.25") == "529.982.247-25"


def test_email_sai_como_o_lead_escreveu():
    s = turno.Saida(fatos_depois={"email": "fulano.tal21@gmail.com"})
    msgs = [{"tipo": "texto", "texto": "Nome completo: Fulano\nE-mail: Fulano.tal21@gmail.com"}]
    assert turno._email_como_o_lead_escreveu(s, msgs)[0]["texto"].endswith("E-mail: fulano.tal21@gmail.com")


def test_frase_de_troca_nao_pede_o_nome_quando_a_ia_ja_pediu_um_dado():
    papeis = {"contratos": {"mensagem_troca": "Excelente! Por gentileza, me informe seu nome completo para darmos "
                                              "continuidade à formalização."}}
    for pedido in ("Agora, para continuarmos, preciso que você me informe seu nome completo para formalizarmos.",
                   "Excelente! Por gentileza, me informe seu CPF para darmos continuidade à formalização."):
        s = turno.Saida()
        msgs = [{"tipo": "texto", "texto": pedido}]
        assert turno._com_frase_de_troca(s, msgs, "contratos", papeis, "closer") == msgs
    # Sem pedido de dado, a frase entra como antes.
    s = turno.Saida()
    saida = turno._com_frase_de_troca(s, [{"tipo": "texto", "texto": "Perfeito, vamos seguir."}], "contratos", papeis,
                                      "closer")
    assert any("nome completo" in m.get("texto", "") for m in saida)


# ---------------------------------------------------------------- caso 4 (Paloma ee938637): estado civil em texto livre
def test_estado_civil_do_papel_vale_no_contrato():
    e = _entrada(novas=["No papel sou Viúvo mas sou casado há 6 anos"])
    s = _saida(e, [{"chave": "estado_civil", "valor": "casado", "trecho": "..."}])
    turno._estado_civil_do_papel(e, s)
    assert s.fatos_depois["estado_civil"] == "Viúvo"
    e = _entrada(novas=["Então no papel não tô casado estou viúvo mas tenho uma esposa"], fatos={"estado_civil": "casado"})
    s = _saida(e)
    turno._estado_civil_do_papel(e, s)
    assert s.fatos_depois["estado_civil"] == "Viúvo"


def test_resumo_confirmado_grava_so_o_estado_civil_da_lista():
    trocas = resumo_confirmado.mudancas({"estado_civil": "viúvo no papel, casado na prática há 6 anos"},
                                        {"estado_civil": "casado"})
    assert trocas == {"estado_civil": "Viúvo"}
    assert resumo_confirmado.mudancas({"estado_civil": "casado"}, {"estado_civil": "Casado"}) == {}


# ---------------------------------------------------------------- caso 5 (Alves 4e003cd7): "Sim correto" e o RG de novo
def test_sim_ao_resumo_em_uma_linha_gera_o_contrato():
    fatos = {"nome_completo": "Fulano Souza de Lima", "cpf": "529.982.247-25", "endereco": "Avenida Brasil",
             "numero_casa": "247", "bairro": "Centro", "cidade": "Itu", "uf": "SP", "cep": "13300-000"}
    historico = [_ia("Agora, vou confirmar com você os seus dados para gerar o contrato, tudo bem?"),
                 _ia("Nome completo: Fulano Souza de Lima CPF: 529. 982. 247-25 Estado civil: separado RG: não "
                     "informado Endereço: Avenida Brasil, Centro, Itu/SP CEP: 13300-000 Número: 247")]
    e = _entrada(novas=["Sim correto"], fatos=fatos, historico=historico)
    assert turno._resumo_aceito(e, turno.Saida(fatos_depois=dict(fatos)))


# ---------------------------------------------------------------- Coelho f0fd0dd9: dados só pessoalmente
def test_lead_que_so_passa_dados_pessoalmente_vai_para_a_equipe():
    for etapa, historico, novas in (
            ("closer", [_ia("Vamos avançar para a formalização. Podemos iniciar a coleta dos seus dados?")],
             ["Não só pessoalment"]),
            ("contratos", [_ia("Agora, por favor, me informe o seu CPF.")], ["Meu CPF só informo pessoalment"]),
            ("contratos", [_ia("Qual o seu estado civil?")], ["Não passo meus dados por aqui"])):
        fatos = {} if "pessoal" in novas[0] else {turno.MARCA_RECUSOU_DADOS: True}   # recusa sem "pessoalmente": a 2ª
        e = _entrada(etapa=etapa, novas=novas, historico=historico, fatos=fatos)
        s = turno.Saida(fatos_depois={})
        assert turno._recusa_dados_pelo_chat(e, s) is s
        assert s.estado_lead == "pausado" and s.motivo_estado == "sinal:analise_humana" and s.sinais == ["analise_humana"]
        texto = s.mensagens[0]["texto"]
        assert "?" in texto and "CPF" not in texto and "visita" not in texto
        assert s.fatos_depois[turno.MARCA_DADOS_SO_PESSOALMENTE] is True


def test_pessoalmente_fora_da_coleta_nao_para():
    casos = (("closer", [_ia("Essas vantagens fariam diferença?")], ["Eu só fui pessoalmente no INSS"]),
             ("sdr", [_ia("Me passa seus dados?")], ["Só pessoalmente"]),
             ("contratos", [_ia("Qual o seu CPF?")], ["529.982.247-25"]))
    for etapa, historico, novas in casos:
        assert turno._recusa_dados_pelo_chat(_entrada(etapa=etapa, novas=novas, historico=historico),
                                             turno.Saida(fatos_depois={})) is None
    # "Não vou passar meu CPF pelo WhatsApp" na 1ª vez é objeção (a IA responde); fica a marca para a 2ª.
    s = turno.Saida(fatos_depois={})
    e = _entrada(novas=["não vou passar meu CPF pelo WhatsApp"], historico=[_ia("Qual o seu CPF?")])
    assert turno._recusa_dados_pelo_chat(e, s) is None and s.fatos_depois[turno.MARCA_RECUSOU_DADOS] is True
    # Uma vez só: com a marca, não repete.
    e = _entrada(novas=["Só pessoalmente"], fatos={turno.MARCA_DADOS_SO_PESSOALMENTE: True})
    assert turno._recusa_dados_pelo_chat(e, turno.Saida(fatos_depois={})) is None


# ---------------------------------------------------------------- Coelho 1c0368e6: a mãe fala pelos dois filhos (AA)
def test_auxilio_acidente_contrato_no_nome_do_acidentado_um_por_vez():
    from types import SimpleNamespace

    aa = SimpleNamespace(config={"catalogo": {"slug": "auxilio_acidente"}})
    fatos = {"acidentado_nome": "Pedro Henrique Souza", "nome_completo": "Rita de Souza"}
    e = _entrada(novas=["Eles não moram comigo cada um tem sua casa"], fatos=fatos,
                 historico=[{"autor": "lead", "texto": "Meus dois meninos sofreram acidente de moto"}])
    linha = turno._linha_titular_do_aa(e, aa, turno.Saida(fatos_depois=dict(fatos)))
    assert "Pedro Henrique Souza" in linha and "nunca de quem está falando" in linha and "um contrato por vez" in linha
    # Um acidentado só: sem a parte de um por vez. Quem fala é o próprio acidentado, ou outro produto: sem linha.
    um = _entrada(novas=["ok"], fatos=fatos, historico=[{"autor": "lead", "texto": "Meu filho caiu da moto"}])
    assert "um contrato por vez" not in turno._linha_titular_do_aa(um, aa, turno.Saida(fatos_depois=dict(fatos)))
    proprio = {"acidentado_nome": "Carlos Lima", "nome": "Carlos Lima"}
    assert turno._linha_titular_do_aa(um, aa, turno.Saida(fatos_depois=proprio)) is None
    bpc = SimpleNamespace(config={"catalogo": {"slug": "bpc_loas_geral"}})
    assert turno._linha_titular_do_aa(um, bpc, turno.Saida(fatos_depois=dict(fatos))) is None


def test_frase_de_troca_do_aa_pede_o_nome_do_acidentado():
    papeis = {"contratos": {"mensagem_troca": "Excelente! Por gentileza, me informe seu nome completo para darmos "
                                              "continuidade à formalização."}}
    s = turno.Saida(fatos_depois={"acidentado_nome": "Pedro Henrique Souza"})
    msgs = turno._com_frase_de_troca(s, [{"tipo": "texto", "texto": "Perfeito, vamos seguir."}], "contratos", papeis,
                                     "closer")
    texto = " ".join(m.get("texto", "") for m in msgs)
    assert "o nome completo de Pedro Henrique Souza" in texto and "seu nome completo" not in texto
