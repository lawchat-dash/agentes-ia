"""Auditoria de 7 dias (1.756 leads), tema coleta do contrato e texto quebrado. Falas reais, dados pessoais inventados."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.cerebro import extrator, formatador, turno

CPF = "529.982.247-25"
RESUMO = ("Vamos confirmar juntos os seus dados:\nNome completo: Joel da Silva Souza\nCPF: 529.982.247-25\n"
          "Estado civil: Solteiro\nRG: não informado\n"
          "Endereço: Rua Divinópolis, Residencial Fernando Costa, São Joaquim de Bicas/MG\nCEP: 32920-000\nNúmero: 370\n"
          "Complemento: casa")
FIM = "E-mail: não informado\nEstá tudo certo para eu gerar o seu contrato?"
FOTO = ("[O lead enviou uma imagem. O que dá para ver:]\nA imagem é uma foto de lesão na pele. Não há texto visível, mas não "
        "há dados.")
JOINHA = ("[O lead enviou uma imagem. O que dá para ver:]\nA imagem é uma foto de uma mão fazendo o gesto de “joinha”. Não "
          "se trata de nenhum documento.")
FATOS = {"nome_completo": "Joel da Silva Souza", "cpf": CPF, "endereco": "Rua Divinópolis", "numero_casa": "370",
         "cidade": "São Joaquim de Bicas", "uf": "MG", "cep": "32920-000"}


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _t(*textos):
    return [{"tipo": "texto", "texto": t} for t in textos]


def _ent(novas, historico=(), fatos=None, etapa="contratos"):
    return turno.Entrada(escritorio={}, agente={}, etapa=etapa, novas=list(novas), historico=list(historico),
                         fatos=dict(fatos or {}))


def _saida(e, novos=None):
    s = turno.Saida(fatos_depois={**e.fatos, **(novos or {})})
    s.fatos_novos = [{"chave": k, "valor": v, "trecho": str(v), "fonte": "extrator"} for k, v in (novos or {}).items()]
    return s


# ---------------------------------------------------------------- 1. "Se não tiver, pode deixar" no resumo
def test_frase_do_email_opcional_nao_cola_no_resumo():
    for msgs in (_t(FIM), _t(RESUMO + "\n" + FIM), _t("Está tudo certo? E-mail de contato: não informado. Posso gerar o contrato?")):
        assert turno._email_opcional(turno.Saida(), msgs) == msgs
    pedido = _t("Qual e-mail podemos usar no contrato?")
    assert turno._email_opcional(turno.Saida(), pedido)[0]["texto"].endswith(turno.TEXTO_EMAIL_OPCIONAL)


# ---------------------------------------------------------------- 2. o sim ao resumo
@pytest.mark.parametrize("novas", [
    ["TD certo"], ["T ok"], ["Simmm"], ["👍"], ["👍🏽"], [JOINHA], ["Ok", "Deus abençoe"],
    ["Sim", "E que Deus abençoe que da tudo certo", FOTO, FOTO, "Olha a diferença de um polo outro"]])
def test_sim_claro_confirma_o_resumo(novas):
    e = _ent(novas, [_ia(RESUMO), _ia(FIM)], FATOS)
    s = _saida(e)
    assert turno._lead_confirmou_dados(e, s)
    assert s.fatos_depois["bairro"] == "Residencial Fernando Costa"
    assert turno._resumo_aceito(e, s)


@pytest.mark.parametrize("novas", [
    ["Não"], ["Ok", "O bairro está errado"], ["Email joel@teste.com", "Sim"], ["Rua Tocantins 138", "Ok"], [FOTO],
    ["Tudo bem", "Assim que confirmar eu informo o que falta"], ["não tenho RG", "Ok"], ["🤔"], ["Vou conferir depois", "Ok"]])
def test_correcao_dado_novo_ou_foto_nao_confirmam(novas):
    assert not turno._confirma_no_lote(novas)


def test_sim_com_pergunta_nao_apaga_a_resposta_da_ia():
    e = _ent(["Onde fica o escritório de vcs?", "Sim"], [_ia(RESUMO), _ia(FIM)], {**FATOS, "bairro": "Centro"})
    s = _saida(e)
    assert turno._lead_confirmou_dados(e, s) and not turno._resumo_aceito(e, s)


def test_joinha_e_depois_pode_gera_o_contrato():
    """Gasparotto be4cda00: resumo, joinha, "com certeza", "pode" e três perguntas iguais."""
    e = _ent(["pode"], [_ia(RESUMO), _ia(FIM), _lead(JOINHA), _ia("Está tudo certo para eu gerar o seu contrato?"),
                        _lead("com certeza"), _ia("Posso gerar o seu contrato com esses dados?")], FATOS)
    s = _saida(e)
    assert turno._lead_confirmou_dados(e, s) and turno._resumo_aceito(e, s)
    e.historico[2] = _lead("o número está errado, é 371")
    assert not turno._resumo_sem_correcao_depois(e.historico)


# ---------------------------------------------------------------- 3. endereço na linha do resumo
@pytest.mark.parametrize("linha,esperado", [
    ("Endereço: Rua Divinópolis, Residencial Fernando Costa, São Joaquim de Bicas/MG", {"bairro": "Residencial Fernando Costa"}),
    ("Endereço: Linha 40 da Graciema, Vale dos Vinhedos, Bento Gonçalves/RS", {"bairro": "Vale dos Vinhedos"}),
    ("Rua República Argentina, 106, Jardim Batistão, Campo Grande/MS", {"bairro": "Jardim Batistão", "numero_casa": "106"}),
    ("ENDEREÇO: Rua Jair Machado, nº 48, bairro Industrial, Guarapuava/PR; complemento: casa; CEP não informado.",
     {"bairro": "Industrial", "numero_casa": "48"}),
    ("Endereço: Rua das Gardênias, quadra 45, lote 38, Goiânia/GO", {}),
    ("Endereço: Rua A, Centro, perto do mercado, Vila B, Goiânia/GO", {}),
    ("Naturalidade: Guarapuava/PR", {}), ("Atendemos em Florianópolis, Centro, e em Itajaí/SC", {})])
def test_endereco_numa_linha_so(linha, esperado):
    achados = turno._endereco_do_resumo("Nome completo: Joel\n" + linha)
    assert {k: v for k, v in achados.items() if k != "endereco"} == esperado


def test_rotulo_do_resumo_vence_a_linha_do_endereco():
    e = _ent(["sim"], [_ia(RESUMO.replace("Divinópolis,", "Divinópolis, 12,") + "\n" + FIM)], FATOS)
    s = _saida(e)
    turno._lead_confirmou_dados(e, s)
    assert s.fatos_depois["numero_casa"] == "370"


# ---------------------------------------------------------------- 4. CPF que não confere
def test_cpf_errado_e_pedido_com_o_motivo():
    fatos = {**FATOS, "bairro": "Centro", "cpf": "529.982.247-26"}
    e = _ent(["eu já mandei"], [], fatos)
    pergunta = turno._pergunta_de_reserva(e, _saida(e), True, False)
    assert "529.982.247-26" in pergunta and "trocado ou faltando" in pergunta
    e.historico = [_ia(pergunta), _lead("já mandei três vezes")]
    assert "foto do documento" in turno._pergunta_de_reserva(e, _saida(e), True, False)
    sem = _ent(["ok"], [], {**fatos, "cpf": None})
    assert turno._pergunta_de_reserva(sem, _saida(sem), True, False) == "Agora me passa o seu CPF, por favor?"


# ---------------------------------------------------------------- 5. abertura da coleta
AA = SimpleNamespace(config={"familia": "auxilio_acidente"}, codigo="catalogo", versao="1")
FRASE = "Excelente! Por gentileza, me informe seu nome completo para darmos continuidade à formalização."


@pytest.fixture(autouse=True)
def _familia_do_teste(monkeypatch):
    monkeypatch.setattr(turno, "_familia", lambda p: (getattr(p, "config", None) or {}).get("familia", ""))


def _abre(msgs, fatos, historico=(), produto=AA):
    e = _ent(["Pode"], historico, fatos, "closer")
    return [m["texto"] for m in turno._entrada_da_coleta(e, _saida(e), msgs, produto)]


def test_ja_tenho_seu_nome_ganha_o_pedido_do_cpf():
    textos = _abre(_t("Obrigado, Joel. Já tenho seu nome completo para darmos continuidade à formalização."),
                   {"nome_completo": "Joel da Silva Souza"})
    assert textos[-1] == "Agora me passa o seu CPF, por favor?" and len(textos) == 2


def test_frase_fixa_nao_pede_o_nome_que_ja_veio():
    assert _abre(_t("Perfeito!", FRASE), {"nome_completo": "Joel da Silva Souza", "cpf": CPF}) == [
        "Perfeito!", "Agora me passa o nome da sua rua ou avenida, por favor?"]


def test_sem_nome_completo_a_frase_fica():
    for fatos in ({}, {"nome": "Joel"}, {"nome": "Joel Souza"}, {"nome_completo": "Altair Luiz"}):
        assert _abre(_t("Perfeito!", FRASE), fatos) == ["Perfeito!", FRASE]


def test_nome_sem_sobrenome_e_pedido_uma_vez():
    assert _abre(_t("Perfeito, Rosemari! Já tenho seu nome completo e vou dar continuidade à formalização."),
                 {"nome": "Rosemari Aparecida"}) == ["Perfeito, Rosemari!", turno.PEDE_NOME_COM_SOBRENOME]
    e = _ent(["Altair Luiz"], [], {"nome_completo": "Altair Luiz"})
    assert "sobrenome" in turno._linha_dados_que_faltam(e, _saida(e))
    e.historico = [_ia(turno.PEDE_NOME_COM_SOBRENOME)]
    assert "sobrenome" not in turno._linha_dados_que_faltam(e, _saida(e))
    e = _ent(["Marlise Esser"], [], {"nome_completo": "Marlise Esser"})
    assert "sobrenome" not in turno._linha_dados_que_faltam(e, _saida(e))


def test_familiar_que_fala_pelo_acidentado():
    textos = _abre(_t(FRASE), {"nome_completo": "Maria de Souza Lima"},
                   [_lead("Foi meu esposo que sofreu um acidente de moto um cachorro")])
    assert textos == ["Excelente! Por gentileza, me informe o nome completo de quem sofreu o acidente para darmos "
                      "continuidade à formalização."]


def test_pedido_do_bpc_infantil_fica_como_esta():
    bpc = SimpleNamespace(config={"familia": "bpc_infantil"})
    msgs = _t("Pra começar, me passa o nome completo do seu filho?")
    assert _abre(msgs, {"beneficiario_relacao": "filho"}, produto=bpc) == [msgs[0]["texto"]]


# ---------------------------------------------------------------- 6. dado no campo errado
@pytest.mark.parametrize("pergunta", [
    "Para preencher seus dados no contrato, qual é sua nacionalidade e em que cidade/UF você nasceu?",
    "Qual é a sua nacionalidade e em que cidade e estado você nasceu?", "Qual é a sua nacionalidade?"])
def test_cidade_natal_nao_vira_endereco(pergunta):
    e = _ent(["cidade.. paranavai", "estado Paraná"], [_ia(pergunta)])
    s = _saida(e, {"cidade": "Paranavaí", "uf": "PR"})
    turno._naturalidade_nao_e_endereco(e, s)
    assert "cidade" not in s.fatos_depois and s.fatos_depois["naturalidade"] == "Paranavaí/PR"
    mora = _ent(["Campo Grande"], [_ia("Em qual cidade e estado você mora hoje?")])
    s = _saida(mora, {"cidade": "Campo Grande"})
    turno._naturalidade_nao_e_endereco(mora, s)
    assert s.fatos_depois["cidade"] == "Campo Grande"


def _no_lugar(novas, pergunta, fatos=None, novos=None):
    e = _ent(novas, [_ia(pergunta)], fatos)
    s = _saida(e, novos)
    turno._dados_do_contrato_no_lugar(e, s)
    return s.fatos_depois


def test_estado_civil_ouvido_errado_nao_e_cidade():
    assert "cidade" not in _no_lugar(["Caçador"], "Qual é o seu estado civil?", novos={"cidade": "Caçador"})


@pytest.mark.parametrize("novas,bairro", [
    (["Residencial Fernando Costa"], "Residencial Fernando Costa"), (["Bairro residencial Fernando Costa"], "residencial Fernando Costa"),
    (["Lopes de Oliveira", "Está aí"], "Lopes de Oliveira"), (["Centro"], "Centro"), (["o bairro não existe, é interior"], "Zona rural"),
    (["Já falei"], None), (["sim"], None), (["não sei"], None), (["Pra que precisa?"], None)])
def test_resposta_ao_bairro(novas, bairro):
    assert _no_lugar(novas, "Agora me passa o seu bairro, por favor?").get("bairro") == bairro
    assert _no_lugar(novas, "Qual é a rua, o número e o bairro?").get("bairro") is None


@pytest.mark.parametrize("rua,bairro,numero,certa", [
    ("Rua José Marum Vila Quintino", "CDHU Vila Quintino", "243", "Rua José Marum"),
    ("Roque Gabriel Vieira 40 Lopes de Oliveira", "Lopes de Oliveira", "40", "Roque Gabriel Vieira"),
    ("Rua Tocantins bairro Vila Jardini", "Vila Jardini", "138", "Rua Tocantins"),
    ("Rua Vila Nova", "Vila Nova", "10", "Rua Vila Nova"), ("Rua do Jardim América", "Jardim América", "1", "Rua do Jardim América"),
    ("Rua Professor Ipiranga", "Ipiranga", "1", "Rua Professor Ipiranga"), ("Rua 12", "Setor Itapuã", "12", "Rua 12"),
    ("Rua 15 de Novembro", "Centro", "15", "Rua 15 de Novembro")])
def test_rua_sem_bairro_nem_numero(rua, bairro, numero, certa):
    assert turno._rua_limpa(rua, bairro, numero) == certa


def test_estado_civil_e_profissao_falados():
    assert _no_lugar(["Amaciada"], "Qual é o seu estado civil?", novos={"estado_civil": "Amaciada"})["estado_civil"] == "União estável"
    assert _no_lugar(["Casada"], "Qual é o seu estado civil?", novos={"estado_civil": "Casada"})["estado_civil"] == "Casada"
    assert _no_lugar(["Não consigo trabalhar"], "Qual é a sua profissão?",
                     novos={"profissao": "Não consigo trabalhar"})["profissao"] == "Desempregado"


def test_nome_do_documento_nao_entra_no_rg():
    def rg(valor):
        saida = extrator.conferir({"fatos": [{"chave": "rg", "valor": valor, "trecho": valor}]}, [valor], {})
        return [f.valor for f in saida.fatos if f.chave == "rg"]
    assert rg("José Antonio Martins Filho") == []
    assert rg("MG 4.820.872") and rg("não tenho em mãos") and rg("depois mando")


# ---------------------------------------------------------------- 7. texto quebrado
def test_email_e_inicial_do_nome_nao_partem_a_frase():
    assert [f.strip() for f in turno._FRASE.findall("Anotei: joel.souza@gmail.com. Está tudo certo?")] == [
        "Anotei: joel.souza@gmail.com.", "Está tudo certo?"]
    rua = "Achei aqui: Rua Walfrides W. Martins, número 200."
    assert turno._FRASE.findall(rua) == [rua] and formatador.dividir(rua, 30) == [rua]
    assert len(turno._FRASE.findall("Certo. Agora vamos. Pode ser?")) == 3


def test_sobras_da_pergunta_cortada():
    for frase in ("Pode ser uma estimativa.", "Pode ser só um sim ou não mesmo.", "Preciso dela para preencher o contrato."):
        assert turno._complemento_da_anterior(frase, True), frase
    assert not turno._complemento_da_anterior("Preciso entender melhor o seu caso.", True)
    assert turno._sobra_quebrada("O BPC.", {}) and turno._sobra_quebrada("Ele não.", {})
    assert not turno._sobra_quebrada("Entendo.", {}) and not turno._sobra_quebrada("Sinto muito.", {})


def test_cnpj_vazio_nao_sai():
    texto = formatador.limpar("Fernando Henrique Advocacia\nCNPJ:\n📍 Endereço Tv. Rica, 82\nSite oficial:\nhttps://site.com.br")
    assert "CNPJ" not in texto and "Site oficial:\nhttps://site.com.br" in texto
    assert "CNPJ:\n11.222.333/0001-81" in formatador.limpar("Dados:\nCNPJ:\n11.222.333/0001-81\nfim")


def test_quem_so_paga_se_aprovado_e_o_lead():
    assert formatador.limpar("Ana, o BPC só paga se o benefício for aprovado.") == "Ana, você só paga se o benefício for aprovado."


# ---------------------------------------------------------------- 8. convite de avaliação sem link
CONVITE = ("Gostaria muito de saber a sua opinião sobre a qualidade do atendimento. Caso queira, você pode deixar uma avaliação "
           "contando como foi. Ficaríamos gratos se pudesse nos avaliar com 5 estrelas ✨✨! Segue o link para avaliação⬇️")
LINK = "https://g.page/r/abc/review"


def test_convite_sem_link_nao_sai():
    config = {"variaveis": {"LINK AVALIACAO GOOGLE": LINK}}
    def textos(msgs, cfg, desq):
        return [m["texto"] for m in turno._convite_de_avaliacao_com_link(turno.Saida(), msgs, cfg, desq)]
    assert textos(_t(CONVITE), {}, True) == [turno.TEXTO_AGRADECE_A_NOTA]
    assert textos(_t("Salva nosso número. " + CONVITE), {}, True) == ["Salva nosso número."]
    assert textos(_t(CONVITE, LINK), {}, True) == [CONVITE, LINK]
    assert textos(_t(CONVITE, LINK), config, False) == [CONVITE, LINK]
    from app.cerebro import catalogo
    if catalogo.valores_das_variaveis(None, None, None, config).get("LINK AVALIACAO GOOGLE") == LINK:
        assert textos(_t(CONVITE, LINK), config, True)[0] == turno.TEXTO_AGRADECE_A_NOTA
        assert textos(_t(CONVITE, LINK), {**config, "avaliacao_google_ao_desqualificado": True}, True) == [CONVITE, LINK]


# ---------------------------------------------------------------- 9. turno inteiro (modelo falso)
async def test_gerando_com_dado_faltando_nao_pede_duas_vezes(monkeypatch):
    """c49c07c0: "Estamos gerando o seu contrato." + "Agora me passa o seu bairro?" + o pedido do sistema, juntos."""
    from app.modelo import ModeloFalso
    from tests.test_catalogo_weaver import entrada, extrai

    etapa = {"mensagens": [{"texto": "Perfeito! Estamos gerando o seu contrato."}, {"texto": "Qual é o seu bairro?"}],
             "transferir_para": "", "ferramenta": "zapsign"}

    async def roda(resumo, fatos):
        e = entrada(["Sim"], etapa="contratos", fatos=dict(fatos), historico=[_ia(resumo), _ia(FIM)])
        e.instrucoes = {"contratos": "Roteiro."}
        return await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": etapa}), e)

    sem_bairro = RESUMO.replace("Residencial Fernando Costa, ", "")
    saida = await roda(sem_bairro, FATOS)
    assert [m["texto"] for m in saida.mensagens] == [turno.TEXTO_FALTA_UM_DETALHE] and saida.motivo == "dados_confirmados"
    saida = await roda(sem_bairro.replace("247-25", "247-26"), {**FATOS, "cpf": "529.982.247-26"})
    assert "529.982.247-26" in saida.mensagens[0]["texto"] and len(saida.mensagens) == 1
    saida = await roda(RESUMO, FATOS)
    assert "gerando" in saida.mensagens[0]["texto"] and saida.fatos_depois["bairro"] == "Residencial Fernando Costa"


async def test_passagem_para_contratos_termina_pedindo(monkeypatch):
    from app.cerebro import catalogo
    from app.modelo import ModeloFalso
    from tests.test_catalogo_weaver import entrada, extrai, resposta

    monkeypatch.undo()
    prod = catalogo.carregar({"catalogo": {"slug": "auxilio-acidente-v2", "familia": "auxilio_acidente", "portao_de_fatos": False, "papeis": {
        "sdr": {}, "closer": {}, "contratos": {"mensagem_troca": FRASE}, "assinatura": {}, "desqualificado": {}}},
        "funcoes": {"contrato_zapsign": True}})
    hist = [_lead("oi"), _ia("Olá!"), _lead("caí de moto"), _ia("Conseguiu entender as condições dos honorários?"), _lead("Sim"),
            _ia("Posso começar a sua ficha?")]
    texto = "Obrigado, Joel. Já tenho seu nome completo para darmos continuidade à formalização."
    e = entrada(["Pode"], etapa="closer", prod=prod, historico=hist, fatos={"nome_completo": "Joel da Silva Souza"})
    e.instrucoes = {"closer": "Quando o lead aceitar a coleta: acionar tool `contratos`."}
    saida = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": resposta(texto, transferir="contratos")}), e)
    assert saida.etapa_depois == "contratos", [(v["tipo"], v["descricao"]) for v in saida.eventos]
    assert "me informe o seu CPF" in saida.mensagens[-1]["texto"] and "nome completo" not in saida.mensagens[-1]["texto"]
    assert not any("me informe seu nome completo" in m["texto"] for m in saida.mensagens)


def test_promessa_de_pergunta_sem_pergunta():
    data = "Em que mês e ano aconteceu o acidente?"
    anuncio = "Olá! Sofri um acidente e gostaria de saber se possuo direito?"
    promete = _t("Pra te responder com segurança, preciso entender alguns detalhes do seu caso.")
    meio = _ent(["Moro em Cabo Frio"], [_lead("oi"), _ia(data)], etapa="sdr")
    assert turno._promete_e_nao_pergunta(meio, promete)
    assert not turno._promete_e_nao_pergunta(meio, promete + _t(data))
    assert not turno._promete_e_nao_pergunta(meio, _t("Sim, atendemos Cabo Frio pelo WhatsApp."))
    de_novo = _ent([anuncio], [_lead(anuncio), _ia(data)], etapa="sdr")
    assert turno._promete_e_nao_pergunta(de_novo, _t("Sinto muito pelo que aconteceu."))
    assert turno._anuncio_de_novo(de_novo) == data


# ---------------------------------------------------------------- revisão do conserto (20/12)
@pytest.mark.parametrize("novas", [
    ["Meu nome é Joel Souza Lima", "Sim"], ["Meu bairro é Jardim América", "Ok"], ["Solteira", "sim"],
    ["Espera um pouco", "ok"], ["Preciso falar com minha esposa", "Ok"], ["Já tenho advogado", "Sim"], ["Desisto", "Ok"]])
def test_sim_depois_de_dado_ou_adiamento_nao_gera_contrato(novas):
    assert not turno._confirma_no_lote(novas)
    assert turno._confirma_no_lote(["Bom dia", "Sim"]) and turno._confirma_no_lote(["Quanto tempo demora?", "Ok"])


@pytest.mark.parametrize("fala", ["Só um minuto", "Estou dirigindo agora", "Vou ver", "Tá bom", "Solteiro", "Casa 2",
                                  "Espera um pouco", "Que bairro", "joel@x.com", "agora não"])
def test_fala_solta_nao_vira_bairro(fala):
    assert _no_lugar([fala], "Agora me passa o seu bairro, por favor?").get("bairro") is None


def test_bairro_de_verdade_continua_valendo():
    for fala in ("Boa Vista", "Casa Verde", "Uberaba", "São José", "Popular"):
        assert _no_lugar([fala], "Agora me passa o seu bairro, por favor?").get("bairro") == fala
    assert _no_lugar(["Mato Grande.\nCidade de Canoas."], "Qual é o bairro?").get("bairro") == "Mato Grande"


@pytest.mark.parametrize("rua,bairro,numero", [
    ("Quadra 10 conjunto 5", "Gama", "5"), ("Rodovia BR 101", "Centro", "101"), ("Rua Projetada 3", "Centro", "3"),
    ("Rua A lote 7", "Centro", "7"), ("Rua do Bairro Novo", "Novo", "2"), ("", "", ""), ("Rua", "Rua", "")])
def test_numero_que_e_do_endereco_fica_na_rua(rua, bairro, numero):
    assert turno._rua_limpa(rua, bairro, numero) == rua
    assert turno._rua_limpa("Avenida Brasil, nº 1500", "Centro", "1500") == "Avenida Brasil"


def test_lista_de_dados_vazia_nao_perde_linha():
    lista = "Me envie:\nNome completo:\nE-mail:\nTelefone:\nEndereço:"
    assert formatador.limpar(lista) == lista
    assert formatador.limpar("Telefone:\n(31) 3333-0000").startswith("Telefone:")


@pytest.mark.parametrize("texto", [
    "Oi! Pra eu conseguir ajudar, só preciso saber mais ou menos quando foi o seu acidente, mês e ano.",
    "Marinalva, para continuar, preciso saber só se seu filho tem alguma condição de saúde como autismo ou TDAH.",
    "Preciso entender melhor o seu caso. Me conta como foi o acidente."])
def test_pedido_sem_interrogacao_nao_ganha_outra_pergunta(texto):
    assert not turno._promete_e_nao_pergunta(_ent(["oi"], [_lead("a"), _ia("b?")], etapa="sdr"), _t(texto))


async def test_dado_faltando_nao_apaga_a_resposta_a_duvida():
    from app.modelo import ModeloFalso
    from tests.test_catalogo_weaver import entrada, extrai

    e = entrada(["Onde fica o escritório?", "Sim"], etapa="contratos", fatos=dict(FATOS),
                historico=[_ia(RESUMO.replace("Residencial Fernando Costa, ", "")), _ia(FIM)])
    e.instrucoes = {"contratos": "Roteiro."}
    etapa = {"mensagens": [{"texto": "Ficamos em Belo Horizonte. Estamos gerando o seu contrato."}], "transferir_para": "",
             "ferramenta": "zapsign"}
    textos = [m["texto"] for m in (await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": etapa}), e)).mensagens]
    assert textos == ["Ficamos em Belo Horizonte.", turno.TEXTO_FALTA_UM_DETALHE]
