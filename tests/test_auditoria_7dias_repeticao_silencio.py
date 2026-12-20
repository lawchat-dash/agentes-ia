"""Leitura de 13 a 19/12 (tema repetição e silêncio): pergunta já respondida feita de novo, resposta sem próximo passo e
lead quente jogado para 30 dias. Falas reais, com nomes e números trocados."""
from __future__ import annotations

from app.cerebro import turno
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import AGORA, entrada, extrai, produto, resposta, textos, tipos

CPF = "529.982.247-25"
FRASE = "Excelente! Por gentileza, me informe seu nome completo para darmos continuidade à formalização."
PAPEIS = {"contratos": {"mensagem_troca": FRASE}}


def _ia(t):
    return {"autor": "você", "texto": t}


def _lead(t):
    return {"autor": "lead", "texto": t}


def _t(*ts):
    return [{"tipo": "texto", "texto": t} for t in ts]


def _troca(fatos, *falas, historico=(), papeis=PAPEIS):
    e = entrada(["Sim"], etapa="closer", fatos=fatos, historico=list(historico) or [_ia("Podemos iniciar a coleta?")])
    s = turno.Saida(fatos_depois=dict(fatos))
    return [m["texto"] for m in turno._com_frase_de_troca(s, _t(*falas), "contratos", papeis, "closer", e)], s


# ------------------------------------------------------------------------ nome completo pedido de novo na coleta
def test_nome_completo_na_ficha_a_entrada_pede_o_cpf():
    for falas in (["Perfeito, Anderson!"], ["Perfeito! Seu nome completo já está registrado para darmos continuidade."],
                  ["Obrigado! Excelente, já tenho seu nome completo para darmos continuidade à formalização."]):
        saiu, s = _troca({"nome": "Anderson", "nome_completo": "Anderson Brito da Luz"}, *falas)
        assert saiu[:-1] == falas
        assert saiu[-1] == "Excelente! Por gentileza, me informe o seu CPF para darmos continuidade à formalização."
        assert "frase_de_troca_sem_o_nome" in tipos(s)


def test_a_propria_ia_escreveu_a_frase_do_nome():
    saiu, _ = _troca({"nome_completo": "Mauro César Silva Filho"}, "Obrigado, Mauro!", FRASE)
    assert saiu == ["Obrigado, Mauro!", FRASE.replace("seu nome completo", "o seu CPF")]


def test_com_cpf_na_ficha_pede_o_estado_civil_e_depois_o_endereco():
    fatos = {"nome_completo": "Francisco Santos Melo", "cpf": CPF}
    assert "me informe o seu estado civil" in _troca(fatos, "Certo!")[0][-1]
    assert "o nome da sua rua ou avenida" in _troca({**fatos, "estado_civil": "casado"}, "Certo!")[0][-1]
    tudo = {**fatos, "estado_civil": "casado", "endereco": "Rua A", "numero_casa": "1", "bairro": "Centro", "cidade": "Itu",
            "uf": "SP", "cep": "13300-000"}
    assert _troca(tudo, "Certo!")[0][-1].endswith("Posso te mostrar o resumo dos dados para você conferir?")


def test_nome_que_ficou_so_na_conversa():
    h = [_ia("Antes de continuar, me diz seu nome?"), _lead("Fabiano Augusto Ribeiro"), _ia("Podemos iniciar a coleta?")]
    saiu, s = _troca({}, "Perfeito, Fabiano!", historico=h)
    assert "o seu CPF" in saiu[-1] and s.fatos_depois["nome_completo"] == "Fabiano Augusto Ribeiro"
    h[1] = _lead("foi em dois mil")
    assert _troca({}, "Perfeito!", historico=h)[0][-1] == FRASE


def test_sem_sobrenome_ou_nome_de_outra_pessoa_continua_pedindo():
    assert _troca({"nome": "Luiz Claudio"}, "Perfeito, Luiz!")[0][-1] == FRASE
    assert _troca({"nome": "Nayara"}, "Perfeito!")[0][-1] == FRASE
    # Quem fala é a Marta; o acidentado é o Nelson.
    fatos = {"nome": "Marta", "nome_completo": "Marta Teles Moura", "acidentado_nome": "Nelson"}
    assert "o nome completo de Nelson" in _troca(fatos, "Perfeito!")[0][-1]
    assert "o CPF de Nelson" in _troca({**fatos, "nome_completo": "Nelson Gomes Moura"}, "Perfeito!")[0][-1]


def test_nome_da_crianca_lido_no_documento():
    papeis = {"contratos": {"mensagem_troca": "Excelente! Pra começar, me passa o nome completo do(a) seu(sua) filho(a), do "
                                              "jeito que está no documento?"}}
    fatos = {"beneficiario_relacao": "neto", "nome_completo": "Rosa Aparecida Lima"}
    assert "nome completo do(a)" in _troca(fatos, "Certo!", papeis=papeis)[0][-1]
    assert "o CPF do(a) seu(sua) filho(a)" in _troca({**fatos, "nome_menor": "Miguel Henrique Lima"}, "Certo!",
                                                     papeis=papeis)[0][-1]


# ------------------------------------------------------------------------ resposta que para a conversa
async def test_sdr_sem_pergunta_ganha_a_proxima_do_roteiro():
    h = [_ia("Em que mês e ano aconteceu o acidente?"), _lead("Não sei se foi em 2022 ou 2023"),
         _ia("Em que mês e ano aconteceu a queda?")]
    fala = "Sinto muito por toda essa situação. Os advogados acompanham os casos."
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta(fala)})
    s = await turno.processar(modelo, entrada(["Machuquei no final de 2022, fiquei tomando remédio"], historico=h,
                                              fatos={"acidente_ano": 2022}))
    assert textos(s)[-1] == "Você recebeu auxílio-doença na época do acidente?"
    assert "proximo_passo_incluido" in tipos(s) or "pergunta_depois_do_recorte" in tipos(s)


def _passo(etapa, fala, novas, fatos=None, historico=(), **saida):
    e = entrada(novas, etapa=etapa, fatos=fatos, historico=list(historico))
    s = turno.Saida(fatos_depois=dict(fatos or {}), mensagens=_t(fala), **saida)
    s.etapa_depois = etapa
    turno._com_proximo_passo(e, s, e.produto, etapa, "", ["zapsign"] if etapa == "contratos" else [])
    return [m["texto"] for m in s.mensagens]


def test_periodo_de_graca_e_coleta_tambem_seguem():
    assert "carteira assinada antes do acidente" in _passo("periododegraca", "Já tenho a data do acidente.", ["Pode"], {"acidente_ano": 2010})[-1]
    assert _passo("contratos", "Anotei o endereço.", ["Rua A, 12"], {"nome_completo": "Ana Maria Reis"})[-1] \
        == "Agora me passa o seu CPF, por favor?"


def test_nao_poe_pergunta_onde_a_resposta_curta_e_a_certa():
    casos = [("sdr", "Boa noite, Hildemar!", ["Blz tá certo então."]),
             ("sdr", "Tudo bem, quando quiser continuar é só me chamar.", ["No momento não"]),
             ("sdr", "Sem problema!", ["deixa pra lá"]),
             ("sdr", "Certo.", ["obrigada, fica com Deus"]),
             ("sdr", "A equipe vai olhar a decisão antes, e retornamos por aqui.", ["Creio que não"]),
             ("closer", "Entendi.", ["Certo"])]
    for etapa, fala, novas in casos:
        assert _passo(etapa, fala, novas) == [fala], fala
    # Tudo já perguntado: não repete nem inventa.
    perguntas = [_ia(q) for q in ("Em que mês e ano aconteceu o acidente?", "Você recebeu auxílio-doença?",
                                  "O acidente deixou alguma sequela?", "Trabalhava de carteira assinada?",
                                  "Você já tem advogado?")]
    assert _passo("sdr", "Certo.", ["sim"], historico=[x for q in perguntas for x in (q, _lead("sim"))]) == ["Certo."]
    assert _passo("sdr", "Claro, com calma.", ["amanhã"], contexto={"pausa_temporaria": {"horas": 20}}) == ["Claro, com calma."]


# ------------------------------------------------------------------------ documento médico confirmado uma vez
CONFIRMA = ("Só pra eu não errar: você não tem nenhum documento médico da época do acidente, nem atestado, exame ou registro "
            "no hospital ou posto?")
ANTIGO = {"acidente_ano": 1998, "documento_medico": "nao", "vinculo_na_data": "clt", "auxilio_doenca": "nao",
          "sequela": "sim", "nome": "Paulo"}


async def test_confirmou_que_nao_tem_documento_encerra_sem_outra_pergunta():
    modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Você já tem advogado cuidando desse pedido?")})
    s = await turno.processar(modelo, entrada(["Não tenho"], historico=[_ia(CONFIRMA)],
                                              fatos={**ANTIGO, turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}))
    assert s.etapa_depois == "desqualificado" and "?" not in " ".join(textos(s))
    assert "documento médico" in " ".join(textos(s))


async def test_hospital_ou_duvida_nao_encerra():
    for fala in ("Não tenho, mas posso pedir no hospital", "Não sei, vou procurar"):
        modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Você lembra em qual hospital foi atendido?")})
        s = await turno.processar(modelo, entrada([fala], historico=[_ia(CONFIRMA)],
                                                  fatos={**ANTIGO, turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}))
        assert s.etapa_depois != "desqualificado", fala


async def test_segunda_confirmacao_igual_nao_sai():
    h = [_ia(CONFIRMA), _lead("Foi no hospital regional"), _lead("Não nem um documento"), _ia("Estava registrado?"),
         _lead("Sim"), _ia("Você já tem advogado cuidando desse pedido?")]
    modelo = ModeloFalso({"extrator": extrai(("tem_advogado_no_caso", "nao", "Não")),
                          "etapa": resposta("Maravilha! Nós podemos te ajudar no seu caso.", transferir="closer")})
    s = await turno.processar(modelo, entrada(["Não"], historico=h, fatos=ANTIGO))
    assert s.etapa_depois == "desqualificado" and not any("não errar" in t for t in textos(s))


def test_quem_acha_que_tem_documento_respondeu():
    h = [_ia("Você tem algum exame, laudo ou prontuário médico dessa lesão?"), _lead("Tenho que procurar"),
         _lead("Mas creio que tenho"), _ia("Estava registrado?")]
    assert turno._acha_que_tem_documento(entrada(["Sim"], historico=h))
    for fala in ("Acho que não tenho", "Faz muito tempo", "Tenho que procurar"):
        assert not turno._acha_que_tem_documento(entrada(["Sim"], historico=[h[0], _lead(fala), h[3]])), fala


# ------------------------------------------------------------------------ dados ditos de outro jeito
def test_cpf_com_a_letra_o():
    valido = "01234567890"
    for fala in ("O1234567890", "o12.345.678-90", "0123456789O"):
        e = entrada([fala], etapa="contratos", historico=[_ia("Agora me passa o seu CPF, por favor?")])
        s = turno.Saida()
        turno._cpf_da_fala(e, s)
        assert turno.re.sub(r"\D", "", s.fatos_depois.get("cpf", "")) == valido, fala
    s = turno.Saida(fatos_novos=[{"chave": "cpf", "valor": "O1234567890"}], fatos_depois={"cpf": "O1234567890"})
    turno._cpf_da_fala(entrada(["O1234567890"], etapa="contratos"), s)
    assert s.fatos_depois["cpf"] == "012.345.678-90" == s.fatos_novos[0]["valor"]


def test_nasceu_no_brasil_e_brasileiro():
    q = [_ia("Para preencher seu contrato, qual é sua nacionalidade e em que cidade/UF você nasceu?")]
    for fala in ("Brumado bahia", "Jaú/ São Paulo", "Itu/SP", "Eu sou da Bahia e brasileiro ne"):
        s = turno.Saida()
        turno._nacionalidade_pelo_lugar(entrada([fala], etapa="contratos", historico=q), s)
        assert s.fatos_depois.get("nacionalidade") == "brasileira", fala
    for fala, h in (("Lisboa", q), ("Paraguai", q), ("não sei", q), ("Bahia", [_ia("Em que cidade você mora?")])):
        s = turno.Saida()
        turno._nacionalidade_pelo_lugar(entrada([fala], etapa="contratos", historico=h), s)
        assert "nacionalidade" not in s.fatos_depois, fala


def test_numero_junto_da_rua():
    def numero(fala, etapa="contratos"):
        s = turno.Saida()
        turno._numero_junto_da_rua(entrada([fala], etapa=etapa), s)
        return s.fatos_depois.get("numero_casa")
    assert numero("Rua maragogi 190 Canaa") == "190" == numero("Rua maragogi, 190", "closer")
    for fala in ("Rua 7 de Setembro", "Rua das Flores quadra 5 lote 3", "Avenida 15", "Rua Dom Pedro 2 de Julho",
                 "moro na rua maragogi faz 10 anos", "Rua A 12 apto 3"):
        assert numero(fala) is None, fala


def test_nao_recebe_nada_responde_o_beneficio():
    prod = produto("bpc-loas-autismo")
    def valor(fala, pergunta, relacao="proprio"):
        s = turno.Saida(fatos_depois={"beneficiario_relacao": relacao})
        turno._sem_beneficio_pela_fala(entrada([fala], prod=prod, historico=[_ia(pergunta)]), prod, s)
        return s.fatos_depois.get("recebe_beneficio")
    renda = "E você trabalha ou recebe algum dinheiro por mês?"
    inss = "Você já recebe algum benefício do INSS hoje, como BPC ou pensão?"
    assert turno._e_bpc(turno._familia(prod))
    assert valor("Não trabalho o nem recebo nada", renda) == "nenhum"
    assert valor("Não só bolsa família que não dá pra tudo não", inss) == "bolsa_familia"
    assert valor("Não trabalho nem recebo nada", renda, "filho") is None
    assert valor("Não recebo muito", renda) is None


def test_nota_do_atendimento_nao_vira_pergunta():
    q = _ia("Antes de encerrar, pode me avaliar com uma nota de 1 a 5 sobre o atendimento?")
    assert turno._nota_do_atendimento(entrada(["5"], etapa="desqualificado", historico=[q])) == "5"
    assert not turno._nota_do_atendimento(entrada(["5"], historico=[_ia("Quantas pessoas moram na casa?")]))
    assert not turno._nota_do_atendimento(entrada(["5 pessoas"], historico=[q]))


# ------------------------------------------------------------------------ follow-up de quem ficou de responder
def test_depois_sem_dia_e_no_dia_seguinte():
    for fala in ("Eu vou pensar direitinho e depois eu te respondo, tá?",
                 "Depois falo tô no trabalho mando a foto até dos atestado"):
        assert turno.horas_da_pausa([fala], AGORA) == 24, fala
    # O prazo dito continua valendo; quem não disse nada que aponte volta segue com os 30 dias.
    assert turno.horas_da_pausa(["mais tarde eu falo"], AGORA) == 4
    assert turno.horas_da_pausa(["quando ela melhorar eu volto"], AGORA) == 720
    assert turno.horas_da_pausa(["não me mande mensagem por agora, vou cuidar da minha mãe"], AGORA) == 720


# ------------------------------------------------------------------------ sequela contada no relato
def _sequela(*falas, historico=()):
    s = turno.Saida()
    turno._sequela_pela_fala(entrada(list(falas), historico=list(historico)), s)
    return s.fatos_depois.get("sequela")


def test_limitacao_contada_no_relato_responde_a_sequela():
    for fala in ("Acidente de moto amputei o pé e quebrei o fêmur", "Ele sente muita dormência na coluna, nas pernas",
                 "eu não estou aguentando subir a escada mais", "o braço direito eu não dobro e o esquerdo só dobra um pouco.",
                 "não consigo fazer minhas atividades físicas, nem meu trabalho", "não posso pegar pedra",
                 "não consigo mais exerce minha função normalmente", "Sofri um acidente em 2002 e fiquei com sequelas",
                 "Sim sinto muitas dores e manco um pouco", "hj em dia ele faz barulho, hoje ainda doi"):
        assert _sequela(fala) == "sim", fala
    assert _sequela("Sim", historico=[_lead("E os dedos eu não fecho totalmente"), _ia("Era registrado?")]) == "sim"


def test_dor_do_dia_e_outros_nao_consigo_nao_sao_sequela():
    for fala in ("na hora doeu muito", "sofri um acidente e não fiquei com sequela", "não consigo mandar a foto agora",
                 "não posso falar agora, tô no trabalho", "não sinto mais nada", "quebrei a perna em 2019",
                 "fiquei com sequela tenho direito?", "não consigo abrir o link",
                 "Olá! Sofri um acidente e fiquei com sequelas permanentes. Tenho direito ao benefício."):
        assert _sequela(fala) is None, fala
    assert _sequela("não posso pegar peso", historico=[_lead("estou bem, não fiquei com sequela")]) is None


# ------------------------------------------------------------------------ revisão de 20/12: o que não pode ser pego
def test_revisao_nacionalidade_de_outro_pais_nao_vira_brasileira():
    q = [_ia("qual é sua nacionalidade e em que cidade/UF você nasceu?")]
    for fala in ("Venezuelano, moro em Roraima", "Sou boliviana mas vivo em São Paulo", "Não sou brasileiro", "portuguesa, SP"):
        s = turno.Saida()
        turno._nacionalidade_pelo_lugar(entrada([fala], etapa="contratos", historico=q), s)
        assert "nacionalidade" not in s.fatos_depois, fala


def test_revisao_prazo_longo_ou_pedido_para_nao_chamar_segue_longo():
    for fala in ("vou pensar e depois eu chamo, não me mande mais mensagem", "não precisa me chamar, depois eu te chamo",
                 "depois eu falo, só em janeiro", "vou pensar, daqui 15 dias te chamo"):
        assert turno.horas_da_pausa([fala], AGORA) == 720, fala
    for fala in ("Vou pensar e retorno", "Depois eu vejo isso", "Eu tô no trabalho, pode demorar um pouco"):
        assert turno.horas_da_pausa([fala], AGORA) == 24, fala


def test_revisao_rua_com_sigla_e_texto_que_nao_e_numero():
    for fala, certo in (("Rua SC 024", None), ("Rua Antonio 2 andar", None), ("Rua Marechal, 25 anos que moro", None),
                        ("rua coronel valdomiro eiffrer n14 mario quintana porto alegre", "14"), ("Rua Tocantins 138.", "138"),
                        ("", None)):
        s = turno.Saida()
        turno._numero_junto_da_rua(entrada([fala], etapa="contratos"), s)
        assert s.fatos_depois.get("numero_casa") == certo, fala


def test_revisao_so_a_pensao_nao_e_sem_beneficio():
    prod = produto("bpc-loas-autismo")
    for fala in ("Não recebo nada, só pensão", "Só o bolsa família e o bpc do meu filho"):
        s = turno.Saida(fatos_depois={"beneficiario_relacao": "proprio"})
        turno._sem_beneficio_pela_fala(entrada([fala], prod=prod, historico=[_ia("Você recebe algum benefício do INSS?")]), prod, s)
        assert "recebe_beneficio" not in s.fatos_depois, fala


async def test_revisao_parafuso_ou_cirurgia_nao_encerra():
    # Sousa 2a069e09: logo depois veio "No hospital creio que sim".
    for falas in (["Não", "Só os parafusos no tornozelo"], ["Não tenho, mas fiz cirurgia"], ["Nao tenho", "Mais eu olho na medicina"]):
        modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Em qual hospital você foi atendido?")})
        s = await turno.processar(modelo, entrada(falas, historico=[_ia(CONFIRMA)],
                                                  fatos={**ANTIGO, turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}))
        assert s.etapa_depois != "desqualificado", falas
    for fala in ("Não tenho nada mais.", "Não, perdi tudo"):
        modelo = ModeloFalso({"extrator": extrai(), "etapa": resposta("Em qual hospital você foi atendido?")})
        s = await turno.processar(modelo, entrada([fala], historico=[_ia(CONFIRMA)],
                                                  fatos={**ANTIGO, turno.MARCA_DESQ_A_CONFIRMAR: "documento_medico"}))
        assert s.etapa_depois == "desqualificado", fala


def test_revisao_creio_que_tenho_direito_nao_e_documento():
    h = [_ia("Você tem algum laudo médico da época?"), _lead("Não sei, mas acredito que eu tenho direito a alguma coisa"), _ia("Certo.")]
    assert not turno._acha_que_tem_documento(entrada(["Sim"], historico=h))


def test_revisao_acidentado_sem_nome_continua_pedindo_o_nome():
    # Coelho ac7715db: "Meu nome é Lohuama, porém o acidente é com meu pai".
    fatos = {"nome": "Lohuama", "nome_completo": "Lohuama Reis Lima", "acidentado_nome": "meu pai"}
    assert "nome completo" in _troca(fatos, "Perfeito!")[0][-1]
