"""27/12: BPC/LOAS TOD, variação do BPC infantil. O formulário do anúncio vira ficha, a IA não pergunta de novo o que já foi
respondido, e tudo fica preso ao slug: os outros produtos do BPC continuam iguais. Nenhum dado é de lead real."""
from __future__ import annotations

from dataclasses import replace

import pytest

from app import inlead
from app.cerebro import bpc_tod, catalogo, turno
from app.followup import estrategia, prompts_por_produto
from app.modelo import ModeloFalso
from tests.test_noite_motor_4 import BPC, codigos, conteudos, entrada, extrai, produto, tipos, turno_com
from tests.test_noite_motor_4 import resposta as resposta_ia

SLUG = "bpc-loas-tod-v2"
TOD = produto(SLUG)
OUTROS = [produto(s) for s in ("bpc-loas-autismo-v2", "bpc-loas-v2", "bpc-loas-idoso-v2", "bpc-suspenso", "auxilio-acidente-v2",
                               "salario-maternidade-v2")]
EQUIPE = {"pedido": ["negado", "cortado"], "renda_por_pessoa_acima": 1000, "renda_total_ate": 4000, "perguntar_pedido": True,
          "ex_advogado": True, "sem_documento": True}
PERGUNTAS = {"diagnostico": "Qual é o diagnóstico?", "idade_crianca": "Qual é a idade do seu filho?",
             "tem_advogado": "Vocês já têm advogado cuidando do pedido do BPC?", "documentos": "Quais documentos vocês já têm?",
             "dificuldades": "O que mais pesa no dia a dia?", "situacao_pedido_inss": "Como está o pedido do BPC no INSS?",
             "bolsa_familia": "A família recebe o Bolsa Família?", "cadunico": "O CadÚnico está atualizado?",
             "relato": "Quer contar mais alguma coisa?", "autoriza_contato": "Autoriza o contato pelo WhatsApp?"}
COMPLETO = {"diagnostico": "TOD (Transtorno Opositivo Desafiador)", "idade_crianca": "7 a 11 anos", "tem_advogado": "Não",
            "documentos": "Laudo médico e relatórios", "dificuldades": "Crises de raiva", "situacao_pedido_inss": "Ainda não pedimos",
            "bolsa_familia": "Sim", "cadunico": "Sim", "autoriza_contato": "Sim"}


def lido(**muda):
    corpo = {"nome": "Mariana", "celular": "+55 (38) 90000-0000", **COMPLETO, **muda}
    return inlead.ler_formulario({k: v for k, v in corpo.items() if v is not None}, PERGUNTAS)


def form(**muda):
    return inlead.texto_para_ia(lido(**muda))


VAZIO = inlead.texto_para_ia(inlead.ler_formulario({"nome": "Mariana", "celular": "+55 (38) 90000-0000"}, PERGUNTAS))


async def com_formulario(texto, resposta="Há quanto tempo ele tem essas dificuldades?", prod=TOD, **extra):
    """A 1ª mensagem da conversa é o formulário: ninguém do escritório falou antes."""
    modelo = ModeloFalso({"extrator": extra.pop("extracao", None) or extrai(), "etapa": resposta_ia(resposta)})
    saida = await turno.processar(modelo, replace(entrada([texto], prod=prod, **extra), historico=[]))
    return modelo, saida


# ---------------------------------------------------------------- o produto
@pytest.mark.parametrize("slug,sim", [("bpc-loas-tod-v2", True), ("bpc-loas-tod", True), ("bpc_loas_tod_v3", True),
                                      ("bpc-loas-todos", False), ("bpc-loas-autismo-v2", False), ("", False)])
def test_so_o_slug_do_tod(slug, sim):
    assert bpc_tod.e_tod({"catalogo": {"slug": slug}}) is sim


def test_familia_e_chave_do_followup():
    assert catalogo.familia_do_produto(TOD.config) == "bpc_infantil"
    assert bpc_tod.chave_do_followup("bpc_infantil", TOD.config) == "bpc_tod"
    assert bpc_tod.chave_do_followup("bpc_infantil", BPC.config) == "bpc_infantil"
    assert "bpc_tod" in prompts_por_produto.PROMPTS and "bpc_tod" in estrategia.FATOS


@pytest.mark.parametrize("prod", OUTROS)
def test_os_outros_produtos_nao_mudam(prod):
    fatos = {"tem_advogado_no_caso": "nao", "documentos_do_caso": "nenhum", "advogado_anterior": "sim"}
    e = entrada([form(), "ele me bate e me chama de vagabunda"], prod=prod)
    assert bpc_tod.para_os_detectores(e, prod) is e
    assert bpc_tod.textos_das_travas(prod, ["ele me bate"]) == ["ele me bate"]
    assert bpc_tod.falas_do_lead(prod.config, [form()]) == [form()]
    assert not bpc_tod.fatos_do_extrator(prod.config) and not bpc_tod.guia_do_extrator(prod.config) and not bpc_tod.glossario(prod.config)
    assert bpc_tod.motivo_para_equipe(prod, EQUIPE, fatos) is None
    assert bpc_tod.linha_do_quiz(e, prod, replace(turno.Saida(etapa_depois="sdr"), fatos_depois=fatos), "sdr") is None
    assert not bpc_tod.sem_pergunta_do_beneficio(prod, fatos) and bpc_tod.limite_do_dia_a_dia(prod) == 1
    assert bpc_tod.nota_do_supervisor(prod) == "" and bpc_tod.triagem_no_fim(prod, fatos)
    assert not bpc_tod.reperguntas(["Qual a idade dele?"], e, {bpc_tod.MARCA_QUIZ: {"faixa": "7 a 11 anos", "respostas": 3}})
    assert not bpc_tod.confirmou_o_advogado(prod, {bpc_tod.MARCA_QUIZ: {"advogado": "sim"}}, ["Esse advogado está cuidando do pedido agora?"])
    assert not bpc_tod.ja_foi_para_a_equipe(prod, {"notificacao": "analise_humana"}, False)
    assert not {"documentos_do_caso", "advogado_anterior", "dificuldades_desde"} & set(prod.fatos_de_qualificacao)


async def test_formulario_no_bpc_autismo_segue_sem_a_ficha_do_tod():
    modelo, saida = await com_formulario(form(), prod=BPC)
    assert bpc_tod.MARCA_QUIZ not in saida.fatos_depois and "quiz_lido" not in tipos(saida)
    assert "O formulário já respondeu" not in conteudos(modelo)[0]


# ---------------------------------------------------------------- a leitura do formulário
@pytest.mark.parametrize("campo,resposta,atributo,valor", [
    ("tem_advogado", "Não", "advogado", "nao"), ("tem_advogado", "Sim, já tenho advogado", "advogado", "sim"),
    ("tem_advogado", "Já tive, mas não tenho mais", "advogado", "anterior"),
    ("documentos", "Laudo médico e relatórios", "documentos", "laudo"), ("documentos", "Somente laudo médico", "documentos", "laudo"),
    ("documentos", "Relatórios psicológicos ou escolares", "documentos", "so_relatorio"),
    ("documentos", "Estou providenciando", "documentos", "providenciando"),
    ("documentos", "Não possuo documentação", "documentos", "nenhum"),
    ("situacao_pedido_inss", "Nunca pedimos", "pedido", "primeiro"), ("situacao_pedido_inss", "Foi negado", "pedido", "negado"),
    ("situacao_pedido_inss", "Está em análise", "pedido", "em_analise"),
    ("situacao_pedido_inss", "Recebia e foi cessado", "pedido", "cortado"),
    ("idade_crianca", "18 anos ou mais", "adulto", True), ("idade_crianca", "7 a 11 anos", "adulto", False),
    ("idade_crianca", "9", "idade", 9), ("bolsa_familia", "Não", "bolsa_familia", "nao")])
def test_respostas_do_quiz(campo, resposta, atributo, valor):
    assert getattr(bpc_tod.ler(form(**{campo: resposta})), atributo) == valor


@pytest.mark.parametrize("resposta,bolsa,cad", [("Recebo Bolsa Família e tenho CadÚnico", "sim", "sim"),
                                                ("Tenho CadÚnico, mas não recebo Bolsa Família", "nao", "sim"),
                                                ("Não tenho nenhum dos dois", "nao", "nao"), ("Não", "nao", "nao")])
def test_bolsa_e_cadunico_numa_pergunta_so(resposta, bolsa, cad):
    corpo = {"nome": "Mariana", "celular": "+55 (38) 90000-0000", "cadastros": resposta}
    quiz = bpc_tod.ler(inlead.texto_para_ia(inlead.ler_formulario(corpo, {"cadastros": "Vocês têm CadÚnico e recebem Bolsa Família?"})))
    assert (quiz.bolsa_familia, quiz.cadunico) == (bolsa, cad)


def test_formulario_sem_respostas_e_vazio():
    assert bpc_tod.e_formulario(VAZIO) and bpc_tod.ler(VAZIO).vazio and not bpc_tod.ler(form()).vazio
    assert not bpc_tod.e_formulario("preenchi o formulário do quiz")


def test_autorizacao_de_contato():
    assert bpc_tod.autoriza_contato(lido().respostas)
    assert not bpc_tod.autoriza_contato(lido(autoriza_contato="Não autorizo").respostas)
    assert bpc_tod.autoriza_contato([]) and bpc_tod.autoriza_contato(lido(tem_advogado="Não", autoriza_contato=None).respostas)


# ---------------------------------------------------------------- a 1ª resposta
async def test_quiz_completo_vira_ficha_e_so_falta_o_essencial():
    modelo, saida = await com_formulario(form())
    f = saida.fatos_depois
    assert (f["pedido_bpc"], f["tem_advogado_no_caso"], f["documentos_do_caso"]) == ("primeiro", "nao", "laudo")
    assert f["beneficiario_faixa_idade"] == "7 a 11 anos" and not f.get("beneficiario_idade")
    conteudo = conteudos(modelo)[0]
    assert "O formulário já respondeu" in conteudo and "quem mora na casa" in conteudo and "a renda da casa" in conteudo
    assert "quiz_lido" in tipos(saida) and not codigos(saida) and len(conteudos(modelo)) == 1


async def test_quiz_com_advogado_pede_uma_confirmacao_e_nao_desqualifica():
    modelo, saida = await com_formulario(form(tem_advogado="Sim, já tenho advogado"),
                                         extracao=extrai(("tem_advogado_no_caso", "sim", "Sim, já tenho advogado")))
    assert not saida.fatos_depois.get("tem_advogado_no_caso") and saida.etapa_depois in ("sdr", None, "")
    assert bpc_tod.PERGUNTA_DO_ADVOGADO_DO_QUIZ in conteudos(modelo)[0]
    fatos = {bpc_tod.MARCA_QUIZ: {"advogado": "sim", "respostas": 9}}
    assert bpc_tod.confirmou_o_advogado(TOD, fatos, ["Oi!", bpc_tod.PERGUNTA_DO_ADVOGADO_DO_QUIZ])
    assert not bpc_tod.confirmou_o_advogado(TOD, fatos, ["Quantas pessoas moram na casa?"])


async def test_formulario_vazio_atende_do_comeco_ou_vai_para_a_equipe():
    modelo, saida = await com_formulario(VAZIO)
    assert "chegou SEM as respostas" in conteudos(modelo)[0] and "veio direto" in conteudos(modelo)[0]
    assert "quiz_sem_respostas" in tipos(saida)
    modelo, _ = await com_formulario(VAZIO, prod=produto(SLUG, quiz_falhou="equipe"))
    assert "analise_humana" in conteudos(modelo)[0] and bpc_tod.SEM_AS_RESPOSTAS in conteudos(modelo)[0]


async def test_quem_veio_direto_nao_recebe_linha_do_formulario():
    modelo, saida = await turno_com(["oi, meu filho tem TOD"], "Qual é a idade dele?", prod=TOD)
    assert "formulário já respondeu" not in conteudos(modelo)[0].lower() and bpc_tod.MARCA_QUIZ not in saida.fatos_depois


# ---------------------------------------------------------------- pergunta repetida
@pytest.mark.parametrize("pergunta", ["Qual é a idade dele?", "Vocês já têm advogado cuidando do pedido?", "Vocês já têm algum laudo dele?",
                                      "Vocês já pediram o BPC no INSS antes?", "Vocês recebem o Bolsa Família?",
                                      "O CadÚnico está atualizado?"])
async def test_o_que_o_formulario_respondeu_nao_e_perguntado_de_novo(pergunta):
    _, saida = await com_formulario(form(), pergunta)
    assert "pergunta_de_dado_informado" in codigos(saida)


@pytest.mark.parametrize("pergunta", ["Hoje ele faz algum tratamento ou acompanhamento?", "Quantas pessoas moram na mesma casa que ele?",
                                      "Quando saiu a resposta do pedido?", "Há quanto tempo ele tem essas dificuldades?"])
def test_pergunta_complementar_pode(pergunta):
    fatos = {bpc_tod.MARCA_QUIZ: {"faixa": "7 a 11 anos", "advogado": "nao", "documentos": "laudo", "pedido": "negado",
                                  "bolsa_familia": "sim", "cadunico": "sim", "respostas": 8}}
    assert bpc_tod.reperguntas([pergunta], entrada(["ok"], prod=TOD), fatos) == []


# ---------------------------------------------------------------- comportamento da criança não é ofensa nem crise
@pytest.mark.parametrize("fala", ["ele me bate e me xinga", "ele me chama de vagabunda", "vive em crise na escola", "é viciado em celular"])
async def test_relato_do_comportamento_nao_pausa(fala):
    _, saida = await turno_com([fala], "Imagino o quanto isso te cansa. Ele precisa de um adulto para se acalmar?", prod=TOD)
    assert not saida.estado_lead and not [t for t in tipos(saida) if t.startswith("sinal_")]


def test_perigo_de_verdade_fica_como_o_lead_escreveu():
    for fala in ("meu marido me bate", "ele me bate com uma faca", "vou me matar", "vocês são uns golpistas"):
        assert bpc_tod.textos_das_travas(TOD, [fala]) == [fala]


# ---------------------------------------------------------------- regras da equipe (só com a opção ligada no agente)
def test_ex_advogado_e_sem_documento():
    com = produto(SLUG, bpc_para_equipe=EQUIPE)
    assert turno._bpc_para_equipe(com, {"advogado_anterior": "sim"}) == "já teve advogado neste pedido"
    assert turno._bpc_para_equipe(com, {"documentos_do_caso": "nenhum"}) == "ainda sem laudo nem relatório"
    assert turno._bpc_para_equipe(com, {"documentos_do_caso": "providenciando"}) and turno._bpc_para_equipe(com, {"pedido_bpc": "negado"})
    assert turno._bpc_para_equipe(com, {"documentos_do_caso": "so_relatorio", "advogado_anterior": "nao"}) is None
    assert turno._bpc_para_equipe(TOD, {"advogado_anterior": "sim", "documentos_do_caso": "nenhum", "pedido_bpc": "negado"}) is None


async def test_na_1a_mensagem_do_formulario_a_regra_da_equipe_espera_a_triagem():
    _, saida = await com_formulario(form(tem_advogado="Já tive, não tenho mais", situacao_pedido_inss="Foi negado"),
                                    "Qual foi o motivo que o INSS deu?", prod=produto(SLUG, bpc_para_equipe=EQUIPE))
    assert not saida.estado_lead and "bpc_para_equipe" not in codigos(saida)


# ---------------------------------------------------------------- consentimento
class _Pool:
    def __init__(self, slug):
        self.slug = slug

    async def fetchval(self, *_a):
        return {"catalogo": {"slug": self.slug}}


async def test_quem_nao_autorizou_contato_nao_e_chamado_so_no_tod():
    nao, sim = lido(autoriza_contato="Não"), lido()
    assert await inlead._contato_nao_autorizado(_Pool(SLUG), "x", nao)
    assert not await inlead._contato_nao_autorizado(_Pool(SLUG), "x", sim)
    assert not await inlead._contato_nao_autorizado(_Pool("bpc-loas-autismo-v2"), "x", nao)


# ---------------------------------------------------------------- achados da leitura das conversas de exemplo (27/12)
def test_fim_da_triagem_pede_o_valor_da_renda_e_os_gastos():
    com = produto(SLUG, bpc_para_equipe=EQUIPE)
    e = entrada(["uns 3400"], prod=com)
    base = {"tem_advogado_no_caso": "nao", "pessoas_na_casa": 3}
    assert not turno._fim_do_sdr_bpc("sdr", "", {**base, "renda_casa": "trabalho de servente"}, com, e)
    assert turno._fim_do_sdr_bpc("sdr", "", {**base, "renda_total_reais": 1200}, com, e)
    assert not turno._fim_do_sdr_bpc("sdr", "", {**base, "renda_total_reais": 3400}, com, e)
    assert turno._fim_do_sdr_bpc("sdr", "", {**base, "renda_total_reais": 3400, "gastos_condicao_reais": 0}, com, e)
    assert turno._fim_do_sdr_bpc("sdr", "", {**base, "renda_casa": "trabalho de servente"}, BPC, e)


def test_teto_da_familia_so_com_a_opcao_e_so_no_tod():
    fatos = {"renda_total_reais": 4900, "pessoas_na_casa": 5}
    com = produto(SLUG, bpc_para_equipe=EQUIPE)
    assert bpc_tod.passou_do_teto(com, fatos) and not bpc_tod.passou_do_teto(com, {**fatos, "renda_total_reais": 4000})
    assert not bpc_tod.passou_do_teto(TOD, fatos)
    outro = produto("bpc-loas-autismo-v2", bpc_para_equipe=EQUIPE)
    assert not bpc_tod.passou_do_teto(outro, fatos)
    assert "teto da família" in turno._linha_da_renda_bpc(com, fatos) and "teto da família" not in turno._linha_da_renda_bpc(outro, fatos)
    texto = ["A renda da casa passa do limite."]
    saida = replace(turno.Saida(etapa_depois="sdr"), fatos_depois=fatos)
    assert turno._renda_nao_desqualifica(entrada(["isso"], prod=com), com, saida, "desqualificado", texto) is None
    assert turno._renda_nao_desqualifica(entrada(["isso"], prod=outro), outro, saida, "desqualificado", texto)


def test_frase_de_quem_ainda_nao_tem_documento():
    opcao = {**EQUIPE, "frase": "Vai para a equipe.", "frase_sem_documento": "A equipe orienta os papéis."}
    com, outro = produto(SLUG, bpc_para_equipe=opcao), produto("bpc-loas-autismo-v2", bpc_para_equipe=opcao)
    assert turno._frase_bpc_para_equipe(com, bpc_tod.SEM_DOCUMENTO) == "A equipe orienta os papéis."
    assert turno._frase_bpc_para_equipe(com, "pedido negado") == turno._frase_bpc_para_equipe(outro, bpc_tod.SEM_DOCUMENTO) == "Vai para a equipe."


def test_renda_da_faxina_nao_some_por_causa_do_bolsa_familia():
    solto = ["uns 700 tem mes q nem isso", "e o bolsa familia"]
    assert "bolsa" not in bpc_tod.frase_da_renda(TOD, "uns 700", solto, "uns 700 e o bolsa familia")[1]
    junto = bpc_tod.frase_da_renda(TOD, "da uns 600 por mes. e o bolsa", ["faço faxina, da uns 600 por mes. e o bolsa"], "x bolsa")
    assert "600" in junto[0] and "bolsa" not in junto[0] + junto[1]
    assert "bolsa" in bpc_tod.frase_da_renda(TOD, "600", ["recebo 600 do bolsa familia"], "")[1]
    assert bpc_tod.frase_da_renda(BPC, "uns 700", solto, "tudo") == ("uns 700", "tudo")


def test_alarmes_falsos_do_roteiro():
    tratamento = "Hoje ele faz algum tratamento ou acompanhamento, com médico, psicóloga ou na escola?"
    assert bpc_tod.pergunta_do_tratamento(TOD, tratamento) and not bpc_tod.pergunta_do_tratamento(BPC, tratamento)
    assert not bpc_tod.pergunta_do_tratamento(TOD, "A escola já te chamou por causa disso?")
    desde, idade = "Isso começou quando ele tinha mais ou menos quantos anos?", {"beneficiario_idade": 10}
    assert not turno._pergunta_de_dado_informado([desde], idade, [], True)
    assert turno._pergunta_de_dado_informado([desde], idade) and turno._pergunta_de_dado_informado(["Quantos anos ele tem?"], idade, [], True)
    assert bpc_tod.acolheu(TOD, "Esse medo é muito comum.") and not bpc_tod.acolheu(BPC, "Esse medo é muito comum.")
    assert bpc_tod.perguntou_outra_coisa(TOD, "O laudo já ajuda bastante. " + tratamento)
    assert not bpc_tod.perguntou_outra_coisa(TOD, "Vocês já têm algum laudo dele?") and not bpc_tod.perguntou_outra_coisa(BPC, tratamento)
    assert bpc_tod.linha_do_parente(TOD, ["minha sogra ta com a gente"]) and not bpc_tod.linha_do_parente(BPC, ["minha sogra"])
    assert not bpc_tod.linha_do_parente(TOD, ["minha sogra mora nos fundos"])


def test_data_de_nascimento_nao_vira_renda():
    """29/12: na ficha do contrato, "12/03/2017 ele e eu 05/06/1990" virou "a renda da casa fica uns R$ 4.007,00?"."""
    from app.cerebro.turno import renda_listada

    assert renda_listada("12/03/2017 ele e eu 05/06/1990") is None
    assert renda_listada("eu 03-2025 e meu marido 12.05.1988") is None
    assert renda_listada("minha mãe recebe 1500 e eu ganho 800") == 2300          # renda de verdade continua somando
    assert renda_listada("nasci em 05/06/1990; ganho 1.900 e meu marido ganha 2.000") == 3900


def test_relatorio_da_escola_e_documento_mesmo_esperando_o_neuro():
    """29/12: marcou "Só relatório da escola" no quiz e disse "ta esperando neuro pelo sus": não vai para a equipe."""
    opcao = {"sem_documento": True}
    assert bpc_tod.motivo_para_equipe(TOD, opcao, {"documentos_do_caso": "providenciando"}) == bpc_tod.SEM_DOCUMENTO
    for marcado in ("so_relatorio", "laudo"):
        fatos = {"documentos_do_caso": "providenciando", bpc_tod.MARCA_QUIZ: {"documentos": marcado, "respostas": 5}}
        assert bpc_tod.motivo_para_equipe(TOD, opcao, fatos) is None


def test_resumo_da_crianca_na_tela_nao_e_oferecido_de_novo(monkeypatch):
    """29/12: o resumo saiu com o CEP corrigido e, no mesmo turno, "Posso te mostrar o resumo dos dados?"."""
    from types import SimpleNamespace

    monkeypatch.setattr(turno, "_erros_do_contrato", lambda *_: [])
    monkeypatch.setattr(turno, "_nao_cabe_pergunta", lambda *_: False)
    saida = SimpleNamespace(intencoes={}, contexto={}, fatos_depois={})
    atuais = [{"tipo": "texto", "texto": "DADOS DA CRIANÇA\nNome: Davi Teste\nCPF: 529.982.247-25\nDADOS DO RESPONSÁVEL"}]
    pergunta = lambda ms: turno._pergunta_de_reserva(SimpleNamespace(historico=[]), saida, True, True, TOD, "contratos", ms)
    assert pergunta(atuais) == turno.TEXTO_GERAR_COM_OS_DADOS
    assert pergunta([{"tipo": "texto", "texto": "Atualizei o CEP."}]) == "Posso te mostrar o resumo dos dados para você conferir?"


def test_nome_da_crianca_sem_parenteses():
    """29/12: "o nome completo do(a) seu(sua) filho(a)" a quem não disse filho nem filha."""
    frase = "Pra começar, me passa o nome completo do(a) seu(sua) filho(a), do jeito que está no documento?"
    assert "nome completo da criança," in bpc_tod.sem_parenteses(TOD, {}, frase)
    assert "nome completo da pessoa que vai receber o benefício," in bpc_tod.sem_parenteses(TOD, {"beneficiario_idade": 21}, frase)
    assert all(bpc_tod.sem_parenteses(p, {}, frase) == frase for p in OUTROS)


def test_mae_na_filiacao_nao_precisa_dizer_o_parentesco():
    """29/12: a filiação da criança já trazia o nome de quem assina e o contrato parava para perguntar o parentesco."""
    from app.contrato import escolha

    fatos = {"beneficiario_idade": 5, "nome_menor": "Otavio Souza Lima", "cpf_menor": "529.982.247-25",
             "filiacao_menor": "Marli Souza Lima e Célio Lima", "nome_completo": "Marli Souza Lima", "cpf": "111.444.777-35",
             "endereco": "rua d", "numero_casa": "5", "bairro": "centro", "cidade": "janauba", "uf": "MG", "cep": "39440-000"}
    campos = lambda f: [e.campo for e in escolha.conferir(f, "+5538999990000")[1]]
    assert "vinculo" not in campos(fatos)
    assert "vinculo" in campos({**fatos, "filiacao_menor": "Joana Lima e Célio Lima"})      # a avó ou a tia ainda diz quem é
    assert "vinculo" in campos({**fatos, "filiacao_menor": ""})
