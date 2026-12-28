"""Ficha cadastral na anotação do contrato assinado (dono, 27/12): app/contrato/ficha.py e a ação ficha_contrato.

A IA é de mentira: as respostas de tests/ficha/respostas foram feitas pelo Claude lendo as conversas de demonstração. Nada chama
a OpenAI, a Helena, a ZapSign ou o TramitaSign. As partes com banco usam AGENTESIA_TESTE_PG_URL."""

import asyncio
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import pytest

from app.acoes import Executor
from app.canal.helena_conta import HelenaConta
from app.canal.zapsign import ZapSign
from app.contrato import ficha, servico
from app.modelo import MAX_TOKENS_OPENAI, ErroModelo, ModeloFalso, ModeloOpenAI, proxima_tentativa_cortada
from tests import ficha as material_de_teste
from tests.ficha import CASOS, NOMES, caso, ficha_do_caso, modelo, prompt, resposta
from tests.ficha.demos import DEMOS, mensagens
from tests.test_contrato_assinado import RESUMO, _limpar, _preparar, _repo
from tests.test_zapsign_agente import FATOS, ZapSignFalsa, _drenar, _ja_assinei, _pedir_contrato, precisa_pg

ASSINADO_EM = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)
FIM_DA_NOTA = "Acompanhar lead pois gerou contrato!!"
SLUGS = list(DEMOS)


def _material(slug, **extra):
    d = DEMOS[slug]
    return ficha.Material(d["contrato"], mensagens(slug), whatsapp=d["whatsapp"], assinado_em=ASSINADO_EM, **extra)


def _pronta(slug, dados=None):
    return ficha.preencher(modelo(slug), dados or resposta(slug), _material(slug), atendente=DEMOS[slug]["agente"])


def _linhas(texto):
    """{seção: {campo: valor}} da ficha pronta (o último valor, quando o campo se repete na seção)."""
    saida, secao = {}, ""
    for l in texto.splitlines():
        if ": " in l and not l.startswith("- "):
            campo, valor = l.split(": ", 1)
            saida.setdefault(secao, {})[campo] = valor
        elif l and not l.startswith("- "):
            secao = l
    return saida


def _item(ficha_, rotulo, valor, trecho, secao=None):
    c = next(c for c in ficha_.campos if c.rotulo.startswith(rotulo) and (secao is None or c.secao.startswith(secao)))
    return {"numero": c.numero, "campo": c.rotulo, "trecho": trecho, "valor": valor}


def _preenche(slug, *itens, **listas):
    f = modelo(slug)
    dados = {"itens": [_item(f, *i) for i in itens], "diferencas": [], "observacoes": [], **listas}
    return ficha.preencher(f, dados, _material(slug), atendente="Júlia")


def _campo(pronta, rotulo, secao=None):
    return next(v for s, campos in _linhas(pronta.texto).items() if secao is None or s.startswith(secao)
                for c, v in campos.items() if c.startswith(rotulo))


# ----------------------------------------------------------------------------- ler o modelo cadastrado
@pytest.mark.parametrize("familia,campos,primeira,ultima", [
    ("auxilio_acidente", 36, "DADOS DO CLIENTE", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)"),
    ("bpc", 60, "MODALIDADE DO BENEFÍCIO", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)"),
    ("salario_maternidade", 48, "DADOS DA CLIENTE (quem vai receber o benefício)", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)"),
    ("pedido_em_analise", 50, "DADOS DO CLIENTE (titular do pedido)", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)"),
    ("acidente_de_trabalho", 48, "DADOS DO CLIENTE", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)"),
    ("auxilio_acidente_burnout", 47, "DADOS DO CLIENTE", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)"),
    ("bpc_suspenso", 56, "MODALIDADE DO BENEFÍCIO", "DOCUMENTOS A ANEXAR (marcar os mencionados/disponíveis)")])
def test_le_os_sete_modelos_na_ordem(familia, campos, primeira, ultima):
    f = ficha.ler_modelo(NOMES[familia], prompt(familia))
    assert len(f.campos) == campos and [c.numero for c in f.campos] == list(range(1, campos + 1))
    secoes = list(dict.fromkeys(c.secao for c in f.campos))
    assert (secoes[0], secoes[-1]) == (primeira, ultima)
    assert f.campos[-1].tipo == "atendido" and not any("invente" in c.rotulo.lower() for c in f.campos)
    # Cada campo do modelo está na ficha, na mesma ordem, e nada além do que está no modelo.
    corpo = prompt(familia).split("estrutura e ordem:")[1].split("Regras gerais")[0]
    pos = -1
    for c in f.campos:
        pos = corpo.index(c.rotulo + ":", pos + 1)
    assert {c.dado for c in f.campos if c.pessoa == "titular"} >= {"nome", "cpf", "rg", "endereco", "telefone", "email"}


def test_o_prompt_cadastrado_vai_inteiro_e_sem_mudanca():
    for familia in NOMES:
        texto = ficha.sistema(ficha.ler_modelo(NOMES[familia], prompt(familia)))
        assert texto.startswith(prompt(familia).strip() + "\n\n=== COMO DEVOLVER")
    texto = ficha.sistema(modelo("auxilio-acidente-v2"))
    assert "14. Empregador / função" in texto and "OPÇÕES: EMPREGADO (CLT) ; DOMÉSTICO" in texto and "Atendido por / Data" not in texto.split("CAMPOS\n")[-1]


def test_modelo_mudado_no_app_muda_a_ficha():
    novo = prompt("auxilio_acidente").replace("CID da sequela:", "CID da sequela:\n**Hospital do atendimento:** (nome e cidade)\n- Altura e peso:")
    f = ficha.ler_modelo("Ficha", novo)
    assert len(f.campos) == 38 and "Hospital do atendimento" in [c.rotulo for c in f.campos] and "Altura e peso" in [c.rotulo for c in f.campos]
    assert "Hospital do atendimento: NÃO INFORMADO" in ficha.preencher(f, {"itens": []}, _material("auxilio-acidente-v2")).texto


@pytest.mark.parametrize("nome,familia", [
    ("auxilio-acidente-v2", "auxilio_acidente"), ("auxilio-acidente-v2-texto", "auxilio_acidente"), ("Auxílio Acidente", "auxilio_acidente"),
    ("auxilio_acidente", "auxilio_acidente"), ("bpc-loas-autismo-v2", "bpc"), ("bpc-loas-geral-v2", "bpc"), ("bpc-loas-idoso-v2-texto", "bpc"),
    ("BPC LOAS TOD", "bpc"), ("bpc-suspenso-v2", "bpc_suspenso"), ("BPC LOAS Suspenso", "bpc_suspenso"), ("pedido-em-analise-v2", "pedido_em_analise"),
    ("salario-maternidade-v2-texto", "salario_maternidade"), ("acidente-de-trabalho-v2", "acidente_de_trabalho"),
    ("auxilio-acidente-burnout-v2", "auxilio_acidente_burnout"), ("pensao-por-morte", None), ("catalogo", None), ("", None)])
def test_cada_produto_acha_a_sua_ficha(nome, familia):
    assert ficha.familia(nome) == familia


def test_escolhe_o_modelo_pelo_id_e_se_ele_sumiu_pelo_nome():
    todos = [{"id": ficha.MODELOS[k], "nome": v, "prompt": "x", "ativo": k in ("auxilio_acidente", "bpc")} for k, v in NOMES.items()]
    todos.append({"id": "bf55518f", "nome": "Validador de Viabilidade Jurídica (Auxílio Acidente)", "prompt": "x", "ativo": True})
    for slug in SLUGS:
        assert ficha.escolher_modelo(todos, slug)["nome"] == NOMES[ficha.familia(slug)]
    trocado = [{**m, "nome": "Ficha nova do dono"} if m["id"] == ficha.MODELOS["auxilio_acidente"] else m for m in todos]
    assert ficha.escolher_modelo(trocado, "auxilio-acidente-v2")["nome"] == "Ficha nova do dono"
    sem_id = [{**m, "id": f"outro-{i}"} for i, m in enumerate(todos)]
    assert ficha.escolher_modelo(sem_id, "auxilio-acidente-v2")["nome"] == NOMES["auxilio_acidente"]
    assert ficha.escolher_modelo(sem_id, "acidente-de-trabalho-v2")["nome"] == NOMES["acidente_de_trabalho"]
    # Produto novo: basta o dono cadastrar a ficha com o nome dele. Sem ficha com esse nome, sai só o resumo.
    pensao = {"id": "p", "nome": "Ficha Cadastral (Pensão por Morte)", "prompt": "x", "ativo": False}
    assert ficha.escolher_modelo([*todos, pensao], "pensao-por-morte-v2")["id"] == "p"
    assert ficha.escolher_modelo(todos, "pensao-por-morte-v2") is None and ficha.escolher_modelo([], "auxilio-acidente-v2") is None


# ----------------------------------------------------------------------------- um exemplo de cada produto
ESPERADO = {
    "auxilio-acidente-v2": {
        "Nome completo": "Marcos Antônio Pereira", "CPF": "529.982.247-25", "Data de nascimento": "NÃO INFORMADO", "Profissão": "Porteiro",
        "Endereço completo": "Rua das Acácias, 120, Jardim Primavera, Contagem/MG, CEP 32000-120", "Categoria": "EMPREGADO (CLT)",
        "Data do acidente / início da doença": "03/2019", "Profissão habitual à época do acidente": "ajudante de pedreiro",
        "Lesão / parte do corpo": "tornozelo direito", "Recebeu auxílio-doença devido ao acidente sofrido": "SIM", "CID da sequela": "NÃO INFORMADO",
        "Natureza do fato gerador": "NÃO INFORMADO", "Relatório médico atualizado e exames": "DISPONÍVEL/MENCIONADO", "CTPS Digital / CNIS": "NÃO INFORMADO",
        "Senha do MEU INSS": "NÃO INFORMADO", "Atendido por / Data": "Júlia / 26/12/2026"},
    "bpc-loas-autismo-v2": {
        "Tipo de BPC": "PESSOA COM DEFICIÊNCIA", "Parentesco com o requerente": "mãe", "CID": "F84.0", "Total de pessoas na residência": "3",
        "Já houve requerimento de BPC para o requerente": "NEGADO", "Renda familiar per capita estimada": "NÃO INFORMADO",
        "Data do requerimento / da negativa": "ano passado (dito em 26/12/2026)", "Medicações em uso": "Risperidona"},
    "bpc-loas-geral-v2": {
        "Tipo de BPC": "PESSOA COM DEFICIÊNCIA", "Parentesco com o requerente": "filha", "Possui laudo médico": "SIM - DESATUALIZADO",
        "Possui NIS / inscrição no CadÚnico": "DESATUALIZADO", "Total de pessoas na residência": "3",
        "Já houve requerimento de BPC para o requerente": "A INICIAR"},
    "bpc-loas-idoso-v2": {
        "Tipo de BPC": "IDOSO 65+", "Data do requerimento / da negativa": "julho (dito em 26/12/2026)", "Já houve requerimento de BPC para o requerente": "EM ANÁLISE",
        "telefone": "(71) 94444-3333 / WhatsApp do atendimento: (71) 95555-4444", "Diagnóstico / condição de saúde": "NÃO INFORMADO"},
    "salario-maternidade-v2": {
        "Situação": "BEBÊ JÁ NASCEU", "Nome da criança": "Heitor", "Data do parto, da adoção ou da perda": "10/02/2026", "Data de nascimento / Idade": "24 anos",
        "Última contribuição ou saída do emprego (mês e ano)": "08/2025", "Requerimento administrativo": "A INICIAR",
        "Recebeu o salário da empresa na licença deste filho": "NÃO SE APLICA", "Data prevista do parto": "NÃO SE APLICA"},
    "pedido-em-analise-v2": {
        "Benefício pedido": "Auxílio-doença", "Situação do pedido": "NOVO PEDIDO DEPOIS DE NEGATIVA", "Protocolo / NB": "1234567890",
        "Data de entrada do pedido": "15/09/2026", "Data do recurso": "NÃO SE APLICA", "Perícia médica ou avaliação social": "FEITA", "Data da perícia ou da avaliação": "02/10/2026"},
    "acidente-de-trabalho-v2": {
        "Tipo de vínculo": "CARTEIRA ASSINADA (CLT)", "Data do acidente / início da doença": "12/08/2025", "CAT emitida": "SIM", "CAT": "DISPONÍVEL/MENCIONADO",
        "Já teve processo ou acordo com o mesmo objeto": "NÃO", "Testemunhas citadas": "Valdir; Cleber", "Situação atual na empresa": "JÁ SAIU",
        "Onde estava na hora": "Na metalúrgica São Jorge, operando a prensa", "Como era o trabalho sem registro ou como MEI/PJ": "NÃO SE APLICA"},
    "auxilio-acidente-burnout-v2": {
        "Motivo do pedido": "BURNOUT OU OUTRO ADOECIMENTO MENTAL PELO TRABALHO", "Categoria": "EMPREGADO (CLT)", "Quando começou a atrapalhar o trabalho": "começo de 2023",
        "Diagnóstico informado / CID": "F43 burnout", "Período do vínculo (admissão a saída)": "Saiu em janeiro de 2024",
        "Período do auxílio-doença": "De junho a novembro de 2023", "Lesão / parte do corpo": "NÃO SE APLICA"},
    "bpc-suspenso-v2": {
        "Situação atual": "SUSPENSO", "NB (número do benefício)": "701.234.567-8", "Motivo informado": "CADÚNICO DESATUALIZADO", "CadÚnico": "ATUALIZADO",
        "Defesa ou recurso já apresentado": "NÃO", "Data do corte ou do último pagamento": "10/2026", "Total de pessoas na residência": "2",
        "Data da última atualização do CadÚnico": "Semana passada (dito em 26/12/2026)", "Parentesco com o requerente": "NÃO SE APLICA"},
}


@pytest.mark.parametrize("slug", SLUGS)
def test_exemplo_de_cada_produto(slug):
    pronta, valores = _pronta(slug), {}
    for campos in _linhas(pronta.texto).values():
        valores |= {c: v for c, v in campos.items() if c not in valores}
    assert pronta.texto.startswith(f"📋 {NOMES[ficha.familia(slug)]}\n\n") and pronta.sem_prova == [] and pronta.diferencas == 0
    for campo, valor in ESPERADO[slug].items():
        assert valores[campo] == valor, campo
    # Todos os campos do modelo estão lá, na ordem, com valor ou "NÃO INFORMADO".
    pos = 0
    for c in modelo(slug).campos:
        rotulo = c.rotulo.split(" 1 ")[0] if c.tipo == "lista" else c.rotulo + ":"
        pos = pronta.texto.index(rotulo, pos) + 1
    assert "\n\n\n" not in pronta.texto and pronta.preenchidos >= 17


def _so_numeros(texto):
    """Os números de um texto, com os meses por extenso virando número (conferência feita à parte do código da ficha)."""
    t = texto.lower()
    for i, m in enumerate("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1):
        t = t.replace(m, f" {i} ")
    for palavra, n in (("dois", 2), ("um ", 1), ("uma ", 1), ("três", 3), ("seis", 6)):
        t = t.replace(palavra, f" {n} ")
    return {int(n) for n in re.findall(r"\d+", re.sub(r"(?<=\d)[.](?=\d{3})", "", t))}


def _confere_os_numeros(slug, contrato, whatsapp, conversa, texto, fora=()):
    ditos = _so_numeros(" ".join([*map(str, contrato.values()), whatsapp, conversa, "26/12/2026"]))
    soltos = "".join(re.findall(r"\d", " ".join([*map(str, contrato.values()), whatsapp, re.sub(r"\D", "", conversa)])))
    for linha in texto.split("\nOBSERVAÇÕES")[0].splitlines()[1:]:
        if ": " not in linha:
            continue
        rotulo, valor = linha.split(": ", 1)
        if rotulo.startswith("Total de pessoas") or valor in {o for c in modelo(slug).campos for o in c.opcoes}:
            continue
        for n in _so_numeros(valor):
            assert n in ditos or str(n) in soltos or n in fora, linha


@pytest.mark.parametrize("slug", SLUGS)
def test_nenhum_numero_da_ficha_foi_inventado(slug):
    """Conferência independente: todo número da ficha está no contrato ou na conversa."""
    d = DEMOS[slug]
    _confere_os_numeros(slug, d["contrato"], d["whatsapp"], d["conversa"], _pronta(slug).texto)


# ----------------------------------------------------------------------------- conversas difíceis, com erro de propósito na resposta da IA
# Números certos que ninguém escreveu assim: "nasceu dia 22/03/2018", "sou de 59", "3 mil".
DITO_DE_OUTRO_JEITO = {"avo_com_guarda": {8}, "idosa_casada": {1959}, "irmao_curador": {3000}, "domestica_dois_acidentes": {1981}}


@pytest.mark.parametrize("nome", CASOS)
def test_conversa_dificil_da_a_ficha_conferida(nome):
    """tests/ficha/casos/<nome>.txt é a ficha lida e conferida linha por linha contra a conversa. Mudou de propósito? Leia a
    diferença e regrave: python -m tests.ficha.documento --casos"""
    esperada = (material_de_teste.AQUI / "casos" / f"{nome}.txt").read_text(encoding="utf-8")
    c, pronta = caso(nome), ficha_do_caso(nome)
    assert pronta.texto == esperada.rstrip("\n")
    _confere_os_numeros(c["slug"], c["contrato"], c["whatsapp"], "\n".join(c["conversa"]), pronta.texto, fora=DITO_DE_OUTRO_JEITO.get(nome, ()))


def test_o_que_a_ia_errou_nas_conversas_dificeis_nao_entrou():
    def valor(nome, rotulo):
        return _campo(ficha_do_caso(nome), rotulo)
    inteiro = {n: ficha_do_caso(n).texto for n in CASOS}
    # "Tem advogado?" "não" não diz se já pediu ao INSS nem se houve processo.
    assert valor("domestica_dois_acidentes", "Requerimento administrativo de AA") == valor("domestica_dois_acidentes", "Já teve processo") == "NÃO INFORMADO"
    assert "Auxílio-doença de novembro de 2024" not in inteiro["domestica_dois_acidentes"]                       # o ano que ela não disse
    assert "R$ 885" not in inteiro["avo_com_guarda"] and "R$ 360" not in inteiro["irmao_curador"]                # renda por pessoa é conta
    assert valor("avo_com_guarda", "Renda familiar per capita") == valor("irmao_curador", "Renda familiar per capita") == "NÃO INFORMADO"
    assert "R$ 1.621" not in inteiro["idosa_casada"] and "4 meses" not in inteiro["idosa_casada"]                # exemplo do atendente
    assert "R$ 50 mil" not in inteiro["doenca_mei_de_fachada"] and "1.150" not in inteiro["bpc_cessado_por_renda"]
    assert "tio" not in inteiro["avo_com_guarda"] and "cunhada" not in inteiro["irmao_curador"]                  # parentesco que ninguém disse
    assert valor("burnout_que_era_futebol", "Laudo pericial") == "NÃO INFORMADO" and "Diego@2022" not in inteiro["burnout_que_era_futebol"]


# ----------------------------------------------------------------------------- nada inventado
AA = "auxilio-acidente-v2"
MOTO = "aí um carro furou o pare e me pegou, eu quebrei o tornozelo direito, tive que operar e colocaram uma placa e seis parafusos"


def test_o_que_ninguem_disse_nao_entra():
    p = _preenche(
        AA,
        ("CID da sequela", "S82.6", "eu quebrei o tornozelo direito"),                                    # CID que ninguém falou
        ("Data do acidente", "15/03/2019", "não, desculpa, foi em março de 2019"),                       # dia inventado
        ("Lesão / parte do corpo", "fratura do tornozelo esquerdo", MOTO),                                # lado trocado
        ("Empregador", "Construtora Aurora", "trabalhava na Construtora Aurora como pedreiro registrado"),   # frase que não existe
        ("NB", "123.456.789-0", "recebi sim, fiquei uns 5 meses afastado pelo INSS"),
        ("Sexo", "MASCULINO", "Marcos"),                                                                  # pelo nome, não
        ("Categoria", "SERVIDOR PÚBLICO", "sim, carteira assinada"),                                      # opção que não existe
        ("Número do processo", "NÃO INFORMADO", ""))
    assert _campo(p, "CID da sequela") == "NÃO INFORMADO" and "S82" not in p.texto
    assert _campo(p, "Data do acidente") == "03/2019" and "15/03" not in p.texto                      # fica só o mês que ele disse
    assert "esquerdo" not in p.texto and "tornozelo direito" in _campo(p, "Lesão")
    assert "Aurora" not in p.texto and "123.456.789" not in p.texto and "SERVIDOR" not in p.texto
    assert _campo(p, "Sexo") == _campo(p, "Categoria") == _campo(p, "Empregador") == "NÃO INFORMADO"
    assert p.na_fala_do_cliente == 1 and len(p.sem_prova) == 5


def test_explicacao_do_atendente_nao_e_dado_do_cliente():
    exemplo = "Por exemplo: quem ganhava R$ 3.000 recebe R$ 1.500 por mês até se aposentar, junto com o salário"
    p = _preenche(AA, ("Período do vínculo", "salário de R$ 3.000", exemplo), ("Limitações", "recebe R$ 1.500 por mês", exemplo),
                  # pergunta do atendente com resposta "não" não vira confirmação
                  ("Número do processo", "advogado atuando", "Você já possui advogado atuando no Auxílio Acidente?"),
                  ("Categoria", "EMPREGADO (CLT)", "Você estava registrado com carteira assinada quando o acidente aconteceu?"))
    assert "3.000" not in p.texto and "1.500" not in p.texto and _campo(p, "Número do processo") == "NÃO INFORMADO"
    assert _campo(p, "Categoria") == "EMPREGADO (CLT)"                       # o cliente respondeu "sim, carteira assinada"


def _conversa(*falas):
    """[("A", "..."), ("C", "...")] -> mensagens."""
    return [{"autor": "lead" if quem == "C" else "ia", "texto": texto} for quem, texto in falas]


@pytest.mark.parametrize("falas,rotulo,valor,trecho,fica", [
    # A resposta curta confirma a pergunta, não a explicação que veio antes dela (nem no balão anterior).
    ([("A", "Quem ganhava R$ 3.000 recebe R$ 1.500 por mês. Ficou claro?"), ("C", "ok entendi")], "Limitações", "recebe R$ 1.500 por mês",
     "Quem ganhava R$ 3.000 recebe R$ 1.500 por mês. Ficou claro? ... ok entendi", "NÃO INFORMADO"),
    ([("A", "O benefício é de R$ 1.500 por mês até se aposentar."), ("A", "Tudo certo?"), ("C", "sim")], "Limitações", "R$ 1.500 por mês",
     "O benefício é de R$ 1.500 por mês até se aposentar", "NÃO INFORMADO"),
    # Pergunta fechada confirmada: vale. Negada ou com duas opções: não vale o que o cliente não disse.
    ([("A", "Foi o joelho direito?"), ("C", "isso")], "Lesão", "joelho direito", "Foi o joelho direito?", "joelho direito"),
    ([("A", "Foi o joelho direito?"), ("C", "não")], "Lesão", "joelho direito", "Foi o joelho direito?", "NÃO INFORMADO"),
    ([("A", "Foi o joelho direito ou o esquerdo?"), ("C", "esquerdo")], "Lesão", "joelho esquerdo", "Foi o joelho direito ou o esquerdo? ... esquerdo", "joelho esquerdo"),
    ([("A", "Foi o joelho direito ou o esquerdo?"), ("C", "esquerdo")], "Lesão", "joelho direito", "Foi o joelho direito ou o esquerdo? ... esquerdo", "NÃO INFORMADO"),
    ([("A", "O acidente foi em 2018 ou 2019?"), ("C", "acho que 2019")], "Data do acidente", "2018", "O acidente foi em 2018 ou 2019? ... acho que 2019", '"acho que 2019"'),
    ([("A", "Então o acidente foi em março de 2019, certo?"), ("C", "certo")], "Data do acidente", "03/2019", "Então o acidente foi em março de 2019, certo?", "03/2019"),
    # Dados mandados para conferir: valem quando ele confirma.
    ([("A", "Confira seus dados. Nome: Ana Lima. Data de nascimento: 05/03/1980. CPF: 390.533.447-05. Está tudo certo?"), ("C", "tudo certo")],
     "Data de nascimento", "05/03/1980", "Data de nascimento: 05/03/1980", "05/03/1980"),
    ([("A", "Confira seus dados. Nome: Ana Lima. Data de nascimento: 05/03/1980. CPF: 390.533.447-05. Está tudo certo?"), ("C", "não, a data tá errada")],
     "Data de nascimento", "05/03/1980", "Data de nascimento: 05/03/1980", "NÃO INFORMADO"),
    # Resposta que não diz nada nunca prova sozinha.
    ([("A", "Você recebeu auxílio-doença?"), ("C", "ok entendi")], "Recebeu auxílio-doença", "SIM", "ok entendi", "NÃO INFORMADO")])
def test_so_o_cliente_prova(falas, rotulo, valor, trecho, fica):
    f = modelo(AA)
    p = ficha.preencher(f, {"itens": [_item(f, rotulo, valor, trecho)]}, ficha.Material({}, _conversa(*falas)))
    assert _campo(p, rotulo) == fica


@pytest.mark.parametrize("resposta_,vale", [
    *[(r, True) for r in ("é", "eh", "simm", "ss", "claro", "tava", "foi sim", "isso aí", "sim senhora", "Sim.", "aham", "👍")],
    *[(r, False) for r in ("foi não", "tenho não", "já falei que não", "certo mas foi o esquerdo", "não", "n", "nunca", "não lembro", "não, foi em 2018")]])
def test_do_jeito_que_o_cliente_confirma_e_nega(resposta_, vale):
    f, pergunta = modelo(AA), "O acidente foi em março de 2019 e você fraturou o joelho direito?"
    dados = {"itens": [_item(f, "Data do acidente", "03/2019", f"{pergunta} ... {resposta_}"), _item(f, "Lesão", "fratura no joelho direito", f"{pergunta} ... {resposta_}")]}
    p = ficha.preencher(f, dados, ficha.Material({}, _conversa(("A", pergunta), ("C", resposta_))))
    assert (_campo(p, "Data do acidente") == "03/2019", _campo(p, "Lesão") == "fratura no joelho direito") == (vale, vale)
    assert vale or "2019" not in p.texto


@pytest.mark.parametrize("falas,rotulo,trecho,valor,fica", [
    ([("C", "estourou o tendão do pé esquerdo"), ("C", "esquerdo nao, direito. direito")], "Lesão", "estourou o tendão do pé esquerdo", "Tendão do pé esquerdo", "NÃO INFORMADO"),
    ([("C", "estourou o tendão do pé esquerdo"), ("C", "esquerdo nao, direito. direito")], "Lesão", "estourou o tendão do pé esquerdo ... esquerdo nao, direito",
     "Tendão do pé direito", "Tendão do pé direito"),
    ([("C", "foi em março de 2019"), ("C", "março nao, abril")], "Data do acidente", "foi em março de 2019 ... março nao, abril", "04/2019", "04/2019"),
    ([("C", "foi em março de 2019"), ("C", "março nao, abril")], "Data do acidente", "foi em março de 2019", "03/2019", "2019"),
    ([("C", "15/03/2019"), ("C", "não foi 15/03/2019, foi 15/03/2018")], "Data do acidente", "15/03/2019", "15/03/2019", "NÃO INFORMADO"),
    ([("C", "15/03/2019"), ("C", "não foi 15/03/2019, foi 15/03/2018")], "Data do acidente", "não foi 15/03/2019, foi 15/03/2018", "15/03/2018", "15/03/2018"),
    ([("A", "Foi em março de 2019?"), ("C", "ok, mas não foi em 2019")], "Data do acidente", "Foi em março de 2019? ... ok, mas não foi em 2019", "03/2019", '"ok, mas não foi em 2019"'),
    ([("C", "não trabalho desde 2019")], "Período do vínculo", "não trabalho desde 2019", "Não trabalha desde 2019", "Não trabalha desde 2019"),
    ([("C", "quebrei o joelho direito"), ("C", "o inss falou que não é direito meu")], "Lesão", "quebrei o joelho direito", "Joelho direito quebrado", "Joelho direito quebrado"),
    ([("C", "fiquei 1 ano na firma"), ("A", "Teve cirurgia?"), ("C", "sim"), ("C", "não foi só 1 cirurgia, foram 3")], "Período do vínculo", "fiquei 1 ano na firma",
     "1 ano na firma", "1 ano na firma"),
    ([("A", "Teve cirurgia?"), ("C", "sim"), ("C", "não foi só 1 cirurgia, foram 3")], "Houve cirurgia", "não foi só 1 cirurgia, foram 3", "SIM, 3 cirurgias", "SIM, 3 cirurgias")])
def test_o_que_o_cliente_corrigiu_deixa_de_ser_prova(falas, rotulo, trecho, valor, fica):
    f = modelo(AA)
    p = ficha.preencher(f, {"itens": [_item(f, rotulo, valor, trecho)]}, ficha.Material({}, _conversa(*falas)))
    assert _campo(p, rotulo) == fica


def test_boleto_atrasado_nao_e_em_dia():
    f, pergunta = modelo("salario-maternidade-v2"), "Você paga a guia do INSS (ou o boleto do MEI) todo mês?"
    for fala, diz, fica in (("abri o mei em 2022 mas to com uns boleto atrasado", "NÃO", "NÃO"), ("abri o mei em 2022 mas to com uns boleto atrasado", "SIM", "NÃO INFORMADO"),
                            ("pago sim, nao tem nenhum atrasado", "SIM", "SIM"), ("pago sim, nao tem nenhum atrasado", "NÃO", "NÃO INFORMADO"), ("nunca atrasei", "SIM", "SIM"),
                            ("sim, certinho", "SIM", "SIM"), ("não", "NÃO", "NÃO"), ("não", "SIM", "NÃO INFORMADO"), ("parei de pagar em maio", "NÃO", "NÃO")):
        p = ficha.preencher(f, {"itens": [_item(f, "Guia do INSS ou", diz, f"{pergunta} ... {fala}")]}, ficha.Material({}, _conversa(("A", pergunta), ("C", fala))))
        assert _campo(p, "Guia do INSS ou") == fica, (fala, diz)


def test_a_opcao_precisa_ter_sido_respondida():
    falas = (("A", "Você recebeu auxílio-doença na época?"), ("C", "não recebi nada, voltei a trabalhar na mesma semana"), ("A", "Já tem processo sobre isso?"), ("C", "nunca tive"))
    f = modelo(AA)
    dados = {"itens": [_item(f, "Recebeu auxílio-doença", "SIM", "não recebi nada, voltei a trabalhar na mesma semana"), _item(f, "Já teve processo", "SIM", "nunca tive"),
                       _item(f, "Categoria", "SEGURADO ESPECIAL", "voltei a trabalhar na mesma semana")]}
    p = ficha.preencher(f, dados, ficha.Material({}, _conversa(*falas)))
    assert {_campo(p, r) for r in ("Recebeu auxílio-doença", "Já teve processo", "Categoria")} == {"NÃO INFORMADO"}
    dados = {"itens": [_item(f, "Recebeu auxílio-doença", "NÃO", "Você recebeu auxílio-doença na época? ... não recebi nada, voltei a trabalhar na mesma semana"),
                       _item(f, "Já teve processo", "NÃO", "Já tem processo sobre isso? ... nunca tive")]}
    p = ficha.preencher(f, dados, ficha.Material({}, _conversa(*falas)))
    assert _campo(p, "Recebeu auxílio-doença") == _campo(p, "Já teve processo") == "NÃO"


@pytest.mark.parametrize("fala,tem", [
    *[(r, False) for r in ("tenho não", "não senhora", "não kkk", "infelizmente não", "não tá comigo", "não, ficou tudo no hospital", "nao moça", "n", "tenho nada", "perdi tudo", "vou pedir")],
    *[(r, True) for r in ("tenho sim", "tá comigo sim, tenho", "tenho, só não tenho o raio x", "guardei tudo")]])
def test_documento_so_quando_ele_tem(fala, tem):
    f, pergunta = modelo(AA), "Você tem o laudo ou algum relatório médico do acidente?"
    p = ficha.preencher(f, {"itens": [_item(f, "Relatório médico", "DISPONÍVEL/MENCIONADO", f"{pergunta} ... {fala}")]}, ficha.Material({}, _conversa(("A", pergunta), ("C", fala))))
    assert _campo(p, "Relatório médico") == ("DISPONÍVEL/MENCIONADO" if tem else "NÃO INFORMADO")


def test_numero_trocado_nunca_poe_o_dado_no_campo_errado():
    f = modelo(AA)
    cid = next(c for c in f.campos if c.rotulo == "CID da sequela").numero
    dados = {"itens": [{"numero": cid, "campo": "Lesão / parte do corpo", "trecho": MOTO, "valor": "tornozelo direito"},
                       {"numero": 999, "campo": "campo que não existe", "trecho": MOTO, "valor": "x"}, "lixo", None]}
    p = ficha.preencher(f, dados, _material(AA))
    assert _campo(p, "Lesão") == "tornozelo direito" and _campo(p, "CID da sequela") == "NÃO INFORMADO"


def test_opcoes_documentos_e_tempo():
    p = _preenche("bpc-loas-autismo-v2",
                  ("Possui laudo médico", "SIM", "tem, o laudo é de agosto desse ano, do neuropediatra"),
                  ("Impedimento de longo prazo", "PERMANENTE", "ele não fala direito, não come sozinho"),
                  ("Laudos médicos", "DISPONÍVEL/MENCIONADO", "Laudo médico do neuropediatra, datado de 20/08/2026"),
                  ("Comprovante de endereço", "DISPONÍVEL/MENCIONADO", "Me passa os dados dele e os seus para o contrato?"),
                  ("Data do requerimento", "ano passado", "eu pedi o bpc ano passado e negaram"),
                  ("Já houve requerimento", "NEGADO, por renda", "eu pedi o bpc ano passado e negaram"))
    assert _campo(p, "Possui laudo médico") == "SIM" and _campo(p, "Impedimento de longo prazo") == "NÃO INFORMADO"
    assert _campo(p, "Laudos médicos") == "DISPONÍVEL/MENCIONADO" and _campo(p, "Comprovante de endereço") == "NÃO INFORMADO"
    assert _campo(p, "Data do requerimento") == "ano passado (dito em 26/12/2026)" and _campo(p, "Já houve requerimento") == "NEGADO"
    # "não tenho" não é documento disponível.
    sem = ficha.Material({}, [{"autor": "ia", "texto": "Você tem o laudo?"}, {"autor": "lead", "texto": "não tenho o laudo, perdi"}])
    f = modelo(AA)
    pronta = ficha.preencher(f, {"itens": [_item(f, "Relatório médico", "DISPONÍVEL/MENCIONADO", "não tenho o laudo, perdi")]}, sem)
    assert _campo(pronta, "Relatório médico") == "NÃO INFORMADO"


def test_total_de_pessoas_mostra_o_numero_so_quando_bate_com_a_lista():
    assert _campo(_pronta("bpc-suspenso-v2"), "Total de pessoas") == "2"                  # "eu e meu neto Rafael", com só o neto na lista
    pessoas = "ela, meu pai e eu"
    for total, membros, fica in (("3", ("Tereza Ferreira / mãe", "pai", "Juliana Ferreira Alves"), "3"),
                                 ("4", ("Tereza Ferreira / mãe", "pai", "Juliana Ferreira Alves"), f'"{pessoas}"'),       # contou errado
                                 ("3", (), f'"{pessoas}"')):
        p = _preenche("bpc-loas-geral-v2", ("Total de pessoas", total, pessoas), *[("Membro 1", m, pessoas) for m in membros])
        assert _campo(p, "Total de pessoas") == fica


def test_dois_itens_no_mesmo_campo_nao_se_perdem():
    p = _preenche(AA, ("Lesão", "tornozelo direito", MOTO), ("Houve cirurgia", "SIM - placa e seis parafusos", MOTO),
                  ("Limitações", "não consegue agachar direito", "não consigo agachar direito nem subir escada com peso"),
                  ("Limitações", "incha quando fica muito tempo em pé", "até hoje incha quando fico muito tempo em pé"))
    assert _campo(p, "Limitações") == "não consegue agachar direito; incha quando fica muito tempo em pé"


@pytest.mark.parametrize("falas,segredo", [
    ([("A", "Tem a senha do Meu INSS?"), ("C", "tenho, a senha é flamengo")], "flamengo"), ([("C", "vou te passar a senha do gov"), ("C", "Juca1985")], "Juca1985"),
    ([("A", "Me manda a senha do gov?"), ("A", "Assim eu já consulto aqui"), ("C", "Maria@Silva")], "Maria@Silva"), ([("C", "Teste123 essa é a senha do gov")], "Teste123"),
    ([("C", "a senha é 4321")], "4321"), ([("C", "senha: Meu Inss 2024")], "Inss 2024"), ([("C", "cpf 52998224725 e senha Gov#2020")], "Gov#2020")])
def test_senha_de_todo_jeito_fica_fora_do_que_a_ia_le(falas, segredo):
    m = ficha.Material({}, _conversa(*falas))
    assert m.senha_na_conversa and segredo not in m.texto and "[senha omitida]" in m.texto


def test_senha_do_cliente_nunca_e_copiada():
    material = _material("bpc-loas-geral-v2")
    assert material.senha_na_conversa and "Tereza1968" not in material.texto and "[senha omitida]" in material.texto
    pronta = _pronta("bpc-loas-geral-v2")
    assert "Tereza1968" not in pronta.texto and f"- {ficha.ALERTA_SENHA}" in pronta.texto and pronta.texto.count("ALERTA") == 1
    # No Auxílio-Acidente o modelo tem o campo: diz que foi informada, sem copiar. Resposta curta só com a senha também some.
    conversa = [{"autor": "ia", "texto": "Qual a senha do Meu INSS?"}, {"autor": "lead", "texto": "Marcos@123"}]
    m = ficha.Material(DEMOS[AA]["contrato"], conversa)
    f = modelo(AA)
    p = ficha.preencher(f, {"itens": [_item(f, "Senha do MEU INSS", "Marcos@123", "Marcos@123")]}, m)
    assert "Marcos@123" not in m.texto + p.texto and _campo(p, "Senha do MEU INSS") == ficha.SENHA_OMITIDA and "ALERTA" in p.texto
    assert "senha" not in _pronta(AA).texto.split("OBSERVAÇÕES")[1].lower()


# ----------------------------------------------------------------------------- contrato x conversa
def test_dado_pessoal_e_o_do_contrato_e_a_diferenca_e_apontada():
    f = modelo(AA)
    conversa = [*mensagens(AA), {"autor": "lead", "texto": "meu cpf certo é 390.533.447-05 e moro na Rua Azul 50, Betim"}]
    m = ficha.Material(DEMOS[AA]["contrato"], conversa, whatsapp="5531988887777")
    dados = {"itens": [_item(f, "CPF", "390.533.447-05", "meu cpf certo é 390.533.447-05")], "observacoes": [], "diferencas": [
        {"campo": "Endereço completo", "trecho": "moro na Rua Azul 50, Betim", "na_conversa": "Rua Azul 50, Betim"},
        {"campo": "Nome completo", "trecho": "Marcos", "na_conversa": "Marcos"},                        # o mesmo nome, mais curto
        {"campo": "Endereço completo", "trecho": "Rua das Acácias 120, Jardim Primavera, Contagem MG 32000-120",
         "na_conversa": "Rua das Acácias 120, Jardim Primavera, Contagem MG"},                             # o mesmo endereço
        {"campo": "Telefone", "trecho": "frase que não existe na conversa", "na_conversa": "(11) 90000-0000"}]}
    p = ficha.preencher(f, dados, m)
    assert _campo(p, "CPF") == "529.982.247-25" and p.diferencas == 2
    observacoes = p.texto.split("OBSERVAÇÕES\n")[1].splitlines()
    assert observacoes[0].startswith('- ⚠️ Diferença em CPF: no contrato está "529.982.247-25" e na conversa o cliente disse "390.533.447-05"')
    assert observacoes[1].startswith('- ⚠️ Diferença em Endereço completo: no contrato está "Rua das Acácias') and "Rua Azul 50, Betim" in observacoes[1]
    assert len(observacoes) == 2


def test_quem_assina_pelo_menor_ou_pela_mae_e_o_representante():
    criancas = _linhas(_pronta("bpc-loas-autismo-v2").texto)
    titular = criancas["DADOS DO REQUERENTE (titular do benefício)"]
    responsavel = criancas["DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)"]
    assert (titular["Nome completo"], titular["CPF"], titular["estado civil"]) == ("Davi Souza Lima", "168.995.350-09", "NÃO INFORMADO")
    assert (responsavel["Nome completo"], responsavel["CPF"]) == ("Patrícia Souza Lima", "111.444.777-35")
    adulta = _linhas(_pronta("bpc-loas-geral-v2").texto)
    titular = adulta["DADOS DO REQUERENTE (titular do benefício)"]
    responsavel = adulta["DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)"]
    assert (titular["Nome completo"], titular["CPF"]) == ("Tereza Ferreira", "NÃO INFORMADO")
    assert titular["Endereço completo (rua, número, complemento, bairro, cidade, UF, CEP)"].endswith("(de quem assinou o contrato; conferir)")
    assert (responsavel["Nome completo"], responsavel["CPF"], responsavel["Profissão / ocupação atual"]) == \
        ("Juliana Ferreira Alves", "935.411.347-80", "Costureira")
    # O idoso assina por ele mesmo: os dados são do titular e o representante fica vazio.
    idoso = _linhas(_pronta("bpc-loas-idoso-v2").texto)
    assert idoso["DADOS DO REQUERENTE (titular do benefício)"]["CPF"] == "390.533.447-05"
    assert set(idoso["DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)"].values()) == {"NÃO INFORMADO"}


def test_filha_adulta_que_assina_com_a_mae_conversando_e_a_titular():
    """Com 18 anos ou mais o contrato sai no nome de quem recebe, mesmo quando quem conversa é a mãe."""
    f = modelo("bpc-loas-geral-v2")
    contrato = {**DEMOS["bpc-loas-geral-v2"]["contrato"], "nome": "Bianca Alves Rocha", "profissao": "Não informado", "nomecompletomenor": "Bianca Alves Rocha"}
    m = ficha.Material(contrato, _conversa(("C", "é pra minha filha Bianca, ela tem 19 anos"), ("A", "Qual o seu nome?"), ("C", "Sônia Alves, sou a mãe dela")))
    dados = {"itens": [_item(f, "Nome completo", "Sônia Alves", "Sônia Alves, sou a mãe dela", "DADOS DO REPRESENTANTE"),
                       _item(f, "Parentesco", "mãe", "Sônia Alves, sou a mãe dela")]}
    linhas = _linhas(ficha.preencher(f, dados, m).texto)
    titular = linhas["DADOS DO REQUERENTE (titular do benefício)"]
    responsavel = linhas["DADOS DO REPRESENTANTE LEGAL (se requerente menor ou incapaz)"]
    assert (titular["Nome completo"], titular["CPF"], titular["profissão"]) == ("Bianca Alves Rocha", "935.411.347-80", "NÃO INFORMADO")
    assert (responsavel["Nome completo"], responsavel["Parentesco com o requerente"], responsavel["CPF"]) == ("Sônia Alves", "mãe", "NÃO INFORMADO")


def test_mae_e_filha_com_o_mesmo_primeiro_nome_e_quem_nao_se_sabe():
    f = modelo("bpc-loas-geral-v2")
    contrato = {**DEMOS["bpc-loas-geral-v2"]["contrato"], "nome": "Maria Aparecida Souza"}
    falas = _conversa(("C", "quero o bpc pra minha filha"), ("A", "Você é a mãe dela?"), ("C", "sou a mãe"), ("A", "Qual o nome dela?"), ("C", "Maria"),
                      ("A", "E o seu nome completo?"), ("C", "Maria Aparecida Souza"))
    itens = [_item(f, "Nome completo", "Maria", "Qual o nome dela? ... Maria", "DADOS DO REQUERENTE"), _item(f, "Parentesco", "Mãe", "sou a mãe"),
             _item(f, "Nome completo", "Maria Aparecida Souza", "E o seu nome completo? ... Maria Aparecida Souza", "DADOS DO REPRESENTANTE")]
    p = ficha.preencher(f, {"itens": itens}, ficha.Material(contrato, falas))
    assert _campo(p, "CPF", "DADOS DO REPRESENTANTE") == "935.411.347-80" and _campo(p, "CPF", "DADOS DO REQUERENTE") == "NÃO INFORMADO"
    # Só se sabe que é "minha filha": o que o atendimento guardou (de quem é o benefício e a idade) decide; sem isso, a ficha pede para conferir.
    conversa = _conversa(("C", "quero ver o bpc"), ("A", "É pra você?"), ("C", "vou te explicar"))
    for fatos, dono in (({"beneficiario_relacao": "filho", "beneficiario_idade": 9}, "DADOS DO REPRESENTANTE"),
                        ({"beneficiario_relacao": "filho", "beneficiario_idade": 23}, "DADOS DO REQUERENTE"), ({"beneficiario_relacao": "proprio"}, "DADOS DO REQUERENTE")):
        p = ficha.preencher(f, {"itens": []}, ficha.Material(contrato, conversa, fatos=fatos))
        assert _campo(p, "CPF", dono) == "935.411.347-80" and p.texto.count("935.411.347-80") == 1 and "Conferir se quem assinou" not in p.texto
    assert "- Conferir se quem assinou o contrato é o próprio titular do benefício." in ficha.preencher(f, {"itens": []}, ficha.Material(contrato, conversa)).texto


def test_cpf_do_marido_nao_e_diferenca():
    contrato = DEMOS[AA]["contrato"]
    for fala, aponta in (("o cpf do meu marido é 390.533.447-05", False), ("cpf 390.533.447-05", True), ("meu cpf é 529.982.247-25", False), ("cpf 111.111.111-11", False)):
        p = ficha.preencher(modelo(AA), {"itens": []}, ficha.Material(contrato, _conversa(("A", "Qual o CPF?"), ("C", fala))))
        assert ("Diferença em CPF" in p.texto) == aponta, fala


def test_titular_menor_em_ficha_sem_representante_diz_quem_assinou():
    contrato = {**DEMOS[AA]["contrato"], "nomecompletomenor": "Pedro Pereira", "cpfdomenor": "16899535009"}
    p = ficha.preencher(modelo(AA), {"itens": []}, ficha.Material(contrato, mensagens(AA), whatsapp="5531988887777"))
    assert (_campo(p, "Nome completo"), _campo(p, "CPF")) == ("Pedro Pereira", "168.995.350-09")
    assert "- O titular é menor de idade. Quem assinou o contrato foi o responsável: Marcos Antônio Pereira, CPF 529.982.247-25" in p.texto


def test_contrato_sem_dados_e_conversa_vazia_nao_quebram():
    p = ficha.preencher(modelo("bpc-loas-idoso-v2"), {}, ficha.Material(None, []))
    assert p.preenchidos == 0 and p.texto.count("NÃO INFORMADO") == p.campos and "Atendido por / Data: NÃO INFORMADO" in p.texto
    so_nome = ficha.preencher(modelo(AA), {"itens": []}, ficha.Material({"nome": "Joana Pereira Lima"}, []), atendente="Júlia")
    assert _campo(so_nome, "Nome completo") == "Joana Pereira Lima" and _campo(so_nome, "CPF") == "NÃO INFORMADO"


def test_observacoes_so_com_prova_ou_do_que_falta():
    f = modelo(AA)
    dados = {"itens": [], "diferencas": [], "observacoes": [
        {"trecho": "eu tenho um empréstimo consignado", "texto": "Pedido fora do assunto: empréstimo consignado."},
        {"trecho": "", "texto": "Falta a CTPS Digital ou o CNIS."},
        {"trecho": "", "texto": "O cliente vai ganhar R$ 1.500 por mês."},                                 # sem prova e não é pendência
        {"trecho": "frase que não existe", "texto": "Cliente disse que já tem processo."},
        {"trecho": "", "texto": "Falta o laudo de 14/02/2020 do Hospital das Clínicas."}]}                 # detalhe inventado
    texto = ficha.preencher(f, dados, _material(AA)).texto
    assert texto.split("OBSERVAÇÕES\n")[1].splitlines() == ["- Pedido fora do assunto: empréstimo consignado.", "- Falta a CTPS Digital ou o CNIS."]


def test_conferencia_refaz_so_os_campos_recusados():
    f = modelo(AA)
    ruim = {"itens": [_item(f, "Empregador", "Horizonte", "trabalhava lá na obra da firma nova"), _item(f, "Lesão", "tornozelo direito", MOTO)],
            "diferencas": [], "observacoes": []}
    primeira = ficha.preencher(f, ruim, _material(AA))
    numero = next(c.numero for c in f.campos if c.rotulo.startswith("Empregador"))
    assert primeira.sem_prova == [numero] and "Empregador / função" in ficha.pedir_prova(f, primeira.sem_prova)
    de_novo = {"itens": [_item(f, "Empregador", "Construtora Horizonte, ajudante de pedreiro", "eu era ajudante de pedreiro na Construtora Horizonte"),
                         _item(f, "Lesão", "joelho", MOTO)]}
    junta = ficha.preencher(f, ficha.juntar(ruim, de_novo, primeira.sem_prova, f), _material(AA))
    assert _campo(junta, "Empregador") == "Construtora Horizonte, ajudante de pedreiro" and _campo(junta, "Lesão") == "tornozelo direito"


# ----------------------------------------------------------------------------- liga/desliga, tamanho da anotação e limites da IA
def test_ligada_para_todos_e_desliga_so_por_dentro(monkeypatch):
    assert ficha.ligada(None, None) and ficha.ligada({}, {"ficha": {}}) and ficha.ligada({"contrato": {"resumo": {"ligado": False}}}, {})
    assert not ficha.ligada({"contrato": {"ficha": {"ligado": False}}}, {}) and not ficha.ligada({}, {"ficha": {"ativo": False}})
    assert ficha.ligada({"contrato": {"ficha": {"ligado": True}}}, {"ficha": {"ativo": False}})           # o agente manda
    monkeypatch.setenv("AGENTESIA_FICHA_CONTRATO", "0")
    assert not ficha.ligada({}, {})


@pytest.mark.parametrize("limite", [8000, 4000, 1500, 300])
def test_dividir_nao_perde_nenhuma_linha(limite):
    texto = f"📄 Contrato Assinado!\n\n{RESUMO}\n\n{ficha.SEPARADOR}\n\n{_pronta('bpc-loas-geral-v2').texto}"
    partes = ficha.dividir(texto, limite)
    assert all(len(p) <= limite for p in partes) and (len(partes) == 1) == (len(texto) <= limite)
    juntas = "\n".join(partes)
    assert all(l in juntas for l in texto.splitlines()) and partes[0].startswith("📄 Contrato Assinado!")
    uma_linha_so = "palavra " * 400
    assert "".join("".join(p.split("\n\n")[1 if i else 0]) for i, p in enumerate(ficha.dividir(uma_linha_so, limite))).count("palavra") == 400


def test_o_que_a_plataforma_cortou():
    texto = "Resumo do caso\n\nDADOS\nNome: Ana\n\nLESÃO\nParte: joelho\n\nOBSERVAÇÕES\n- falta o RG da cliente"
    assert ficha.o_que_faltou(texto, texto) is None and ficha.o_que_faltou(texto, texto.replace("\n", "\r\n") + "&nbsp;") is None
    assert ficha.o_que_faltou(texto, texto[:45]) == "LESÃO\nParte: joelho\n\nOBSERVAÇÕES\n- falta o RG da cliente"


def test_so_parte_a_anotacao_quando_o_problema_e_o_tamanho():
    resumo, so_ficha = "📄 Contrato Assinado!\n\n" + RESUMO, _pronta("bpc-loas-geral-v2").texto
    nota = f"{resumo}\n\n{ficha.SEPARADOR}\n\n{so_ficha}"
    menor = next(n for n in ficha.LIMITES_DA_NOTA if n < len(nota))
    partes = ficha.dividir(nota, menor)
    assert len(partes) > 1
    # O erro fala de tamanho: parte logo. 413 é tamanho sempre.
    assert ficha.depois_da_recusa(nota, 413, "HTTP 413", 1) == partes
    for detalhe in ('HTTP 400: {"error": "text length must be less than 5000"}', "HTTP 422: o texto excede o limite de caracteres", "HTTP 400: Text is too long"):
        assert ficha.depois_da_recusa(nota, 400, detalhe, 1) == partes
    # Sem explicação: a 1ª vez pode ser um soluço; da 2ª em diante a ficha sai de cima do resumo, que assim nunca se perde por ela.
    for status in (400, 422, 500):
        assert ficha.depois_da_recusa(nota, status, "HTTP 500: bad request", 1) == []
        assert ficha.depois_da_recusa(nota, status, "HTTP 500: bad request", 2) == [resumo, so_ficha]
    # Só o resumo, curto: não é tamanho, a fila repete igual a hoje. Token recusado, sessão que não existe e fora do ar também.
    assert ficha.depois_da_recusa(resumo, 400, "HTTP 400: bad request", 3) == []
    for status in (401, 403, 404, 429, 502, 503, None):
        assert ficha.depois_da_recusa(nota, status, "HTTP: bad request", 4) == []
    # A ficha já separada continua recusada: divide pelo tamanho seguinte, até a menor parte; daí a fila só repete.
    assert ficha.depois_da_recusa(so_ficha, 400, "HTTP 400: bad request", 1) == []
    assert ficha.depois_da_recusa(so_ficha, 400, "HTTP 400: bad request", 2) == ficha.dividir(so_ficha, next(n for n in ficha.LIMITES_DA_NOTA if n < len(so_ficha)))
    pequenas = ficha.dividir(so_ficha[:3900], 1500)
    assert len(pequenas) > 1 and all(p.startswith("📋") and len(p) <= 1500 and ficha.depois_da_recusa(p, 400, "HTTP 400: bad request", 2) == [] for p in pequenas)
    comprido = "\n\n".join(f"SEÇÃO {i}\n" + "linha de texto " * 20 for i in range(30))
    assert ficha.depois_da_recusa(comprido, 500, "HTTP 500", 2) == ficha.dividir(comprido, 8000)
    assert ficha.depois_da_recusa("x" * 1000, 413, "HTTP 413", 1) == []                   # menor que o menor limite: não adianta partir


async def test_so_a_ficha_tem_mais_tempo_e_mais_espaco_no_pedido_a_ia():
    from tests.test_modelo import ClienteGptFalso, resposta_gpt

    cliente = ClienteGptFalso([resposta_gpt(), resposta_gpt(), resposta_gpt()])
    ia = ModeloOpenAI(cliente)
    await ia.gerar(papel=ficha.PAPEL_IA, sistema="s", conteudo="c", esquema=ficha.ESQUEMA, modelo=ficha.MODELO_IA, esforco="medium", max_tokens=ficha.MAX_TOKENS)
    await ia.gerar(papel="etapa", sistema="s", conteudo="c", esquema=ficha.ESQUEMA, modelo=ficha.MODELO_IA, esforco="low", max_tokens=1500)
    await ia.gerar(papel="contrato_resumo", sistema="s", conteudo="c", esquema=ficha.ESQUEMA, modelo=ficha.MODELO_IA, esforco="low")
    da_ficha, da_conversa, do_resumo = cliente.pedidos
    assert (da_ficha["model"], da_ficha["max_completion_tokens"], da_ficha["timeout"].read, da_ficha["reasoning_effort"]) == ("gpt-6-luna", ficha.MAX_TOKENS, 120.0, "medium")
    assert da_ficha["response_format"]["json_schema"]["strict"] is True and "temperature" not in da_ficha
    # O atendimento não muda: o prazo é o do cliente (60 s) e o teto é o de cada um.
    assert "timeout" not in da_conversa and da_conversa["max_completion_tokens"] == 1500
    assert "timeout" not in do_resumo and do_resumo["max_completion_tokens"] == MAX_TOKENS_OPENAI


def test_a_resposta_longa_tem_espaco_e_tempo():
    assert ficha.MAX_TOKENS > MAX_TOKENS_OPENAI and proxima_tentativa_cortada("contrato_ficha", "gpt-6-luna", None, ficha.MAX_TOKENS)[0] == ficha.MAX_TOKENS
    assert proxima_tentativa_cortada("etapa", "gpt-6-luna", None, 1500)[0] == 3000 and proxima_tentativa_cortada("etapa", "gpt-6-luna", None, None)[0] == 4000
    assert ficha.PRAZO_S < 300 - 30                                          # a trava da ação é de 5 min


# ----------------------------------------------------------------------------- com banco: do contrato assinado à anotação
async def _por_modelos(pool, *familias):
    await pool.execute("""create table if not exists public.resumodeconversa_modelos (id uuid primary key default gen_random_uuid(), nome text not null,
        prompt text not null, icone text, ativo boolean not null default true, ordem int not null default 0,
        created_at timestamptz not null default now(), updated_at timestamptz not null default now())""")
    await pool.execute("delete from public.resumodeconversa_modelos")
    for i, k in enumerate(familias or NOMES):
        await pool.execute("insert into public.resumodeconversa_modelos (id, nome, prompt, ativo, ordem) values ($1::uuid, $2, $3, $4, $5)",
                           ficha.MODELOS[k], NOMES[k], prompt(k), k in ("auxilio_acidente", "bpc"), i)


async def _por_conversa(pool, esc, lead, slug):
    await pool.execute("delete from agentesia_mensagens where id_lead = $1", lead)
    for m in mensagens(slug):
        await pool.execute("insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, enviada_em) values ($1, $2, $3, $4, $5, $6)",
                           esc, lead, m["autor"], m["tipo"], m["texto"], m["enviada_em"])
    await pool.execute("update agentesia_agentes set nome = $2 where id = (select id_agente from agentesia_leads where id = $1)", lead, DEMOS[slug]["agente"])
    await pool.execute("update agentesia_contatos set telefone_normalizado = $2 where id = (select id_contato from agentesia_leads where id = $1)", lead, DEMOS[slug]["whatsapp"])


class Cenario:
    """Um lead com a conversa de demonstração do produto e o contrato gerado na ZapSign de mentira."""

    def __init__(self, repo, slug, modelo_ia, helena=None):
        self.repo, self.pool, self.slug, self.ia = repo, repo._pool, slug, modelo_ia
        self.zapsign, self.mensagens, self.notas = ZapSignFalsa(), [], []
        self._helena = helena
        self.executor = Executor(self.pool, "https://api.helena.run", modelo=modelo_ia,
                                 helena_por_token=lambda t, u: HelenaConta(t, u, httpx.AsyncClient(transport=httpx.MockTransport(self._responder))),
                                 zapsign_por_token=lambda t, u: ZapSign(t, u, httpx.AsyncClient(transport=httpx.MockTransport(self.zapsign))))

    def _responder(self, pedido):
        texto = json.loads(pedido.content).get("text") or "" if pedido.content else ""
        if pedido.url.path.endswith("/message"):
            self.mensagens.append(texto)
        if pedido.url.path.endswith("/note"):
            if self._helena and (resposta_ := self._helena(texto)) is not None:
                return resposta_
            self.notas.append(texto)
        return httpx.Response(200, json={"id": "m"})

    async def preparar(self, **extra):
        catalogo = {"slug": self.slug, "nome": DEMOS[self.slug]["nome"]} if self.slug in DEMOS else {"slug": self.slug}
        self.esc, self.lead, _ = await _preparar(self.pool, config_agente={"catalogo": catalogo, **extra.pop("config_agente", {})}, **extra)
        await _por_conversa(self.pool, self.esc, self.lead, self.slug if self.slug in DEMOS else AA)
        await _pedir_contrato(self.repo, self.esc, self.lead, FATOS)
        await _drenar(self.executor)
        await self.pool.execute("update agentesia_contratos set dados = $2::jsonb where id_lead = $1", self.lead,
                                json.dumps(DEMOS.get(self.slug, DEMOS[AA])["contrato"]))
        self.token = await self.pool.fetchval("select id_documento_externo from agentesia_contratos where id_lead = $1", self.lead)

    async def assinar(self, rodar=True):
        self.zapsign.assinar(1)
        assert await servico.receber_webhook(self.pool, str(self.esc), {"event_type": "doc_signed", "token": self.token}) == "processado"
        if rodar:
            await _drenar(self.executor, 20)

    async def passar_o_tempo(self):
        await self.pool.execute("update agentesia_acoes set proxima_em = now() where id_lead = $1 and situacao = 'pendente' and tipo <> 'lembrar_assinatura'", self.lead)
        await _drenar(self.executor, 20)

    async def acoes(self, tipo):
        return await self.pool.fetch("select * from agentesia_acoes where id_lead = $1 and tipo = $2 order by criado_em", self.lead, tipo)

    async def eventos(self, tipo):
        return await self.pool.fetch("select * from agentesia_eventos where id_lead = $1 and tipo = $2", self.lead, tipo)

    @property
    def do_contrato(self):
        return [n for n in self.notas if n.startswith("📄 Contrato Assinado!")]

    @property
    def com_ficha(self):
        return [n for n in self.notas if "Ficha Cadastral (" in n]


@asynccontextmanager
async def _cenario(slug=AA, *, ia=None, helena=None, familias=(), **extra):
    repo = await _repo()
    try:
        await _por_modelos(repo._pool, *familias)
        c = Cenario(repo, slug, ia or ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": resposta(slug if slug in DEMOS else AA)}), helena)
        await c.preparar(**extra)
        yield c
    finally:
        await repo._pool.execute("drop table if exists public.resumodeconversa_modelos")
        await _limpar(repo._pool, repo)


@precisa_pg
@pytest.mark.parametrize("slug", SLUGS)
async def test_zapsign_uma_anotacao_com_o_resumo_e_a_ficha_do_produto(slug, caplog):
    caplog.set_level(logging.INFO)
    async with _cenario(slug) as c:
        await c.assinar()
        assert len(c.do_contrato) == len(c.com_ficha) == 1 and c.do_contrato == c.com_ficha
        nota = c.do_contrato[0]
        de_hoje, da_ficha = nota.split(f"\n\n{ficha.SEPARADOR}\n\n")
        assert "Qualidade do contrato" in de_hoje and de_hoje.endswith(FIM_DA_NOTA)                         # o de hoje, sem mudança
        assert da_ficha.startswith(f"📋 {NOMES[ficha.familia(slug)]}\n\n")
        pronta = ficha.preencher(modelo(slug), resposta(slug), _material(slug), atendente=DEMOS[slug]["agente"]).texto
        assert da_ficha == pronta.replace(f"{DEMOS[slug]['agente']} / 26/12/2026", f"{DEMOS[slug]['agente']} / 25/11/2026")
        # O prompt cadastrado foi usado inteiro, no Luna, e o gasto ficou na conta do escritório.
        pedidos = [p for p in c.ia.pedidos if p["papel"] == "contrato_ficha"]
        assert len(pedidos) == 1 and pedidos[0]["sistema"].startswith(prompt(ficha.familia(slug)).strip()) and pedidos[0]["max_tokens"] == ficha.MAX_TOKENS
        assert await c.pool.fetchval("select count(*) from agentesia_chamadas_ia where id_escritorio = $1 and papel = 'contrato_ficha'", c.esc) == 1
        # Dado do cliente não aparece no log nem no resultado das ações; só contagem.
        acao = (await c.acoes("ficha_contrato"))[0]
        assert acao["situacao"] == "feita" and json.loads(acao["resultado"])["ficha"] == "feita"
        registrado = caplog.text + " ".join([str(a["resultado"]) for t in ("ficha_contrato", "nota") for a in await c.acoes(t)])
        registrado += " ".join(f"{e['descricao']} {e['detalhe']}" for e in await c.pool.fetch("select descricao, detalhe from agentesia_eventos where id_lead = $1", c.lead))
        d = DEMOS[slug]["contrato"]
        for dado in (d["nome"], d["cpf"], pronta.split("CPF: ")[1][:14], d["endereco"]):
            assert dado not in registrado


@precisa_pg
@pytest.mark.parametrize("slug", [AA, "bpc-loas-autismo-v2"])
async def test_tramitasign_uma_anotacao_com_o_resumo_e_a_ficha(slug):
    from db.testes.tramitasign_falso import TramitaFalso
    from tests import test_tramitasign as tramita

    repo = await _repo()
    pool = repo._pool
    try:
        await _por_modelos(pool)
        await pool.execute("update agentesia_acoes set situacao = 'cancelada' where situacao in ('pendente', 'executando')")
        falso, enviadas, notas = TramitaFalso(leituras_ate_o_link=1), [], []
        falso.numero = uuid.uuid4().int % 10**9
        esc, lead = await tramita._montar(pool, tramita.ATIVO)
        await pool.execute("update agentesia_agentes set config = config || $2::jsonb where id_escritorio = $1", esc,
                           json.dumps({"catalogo": {"slug": slug, "nome": DEMOS[slug]["nome"]}}))
        await _por_conversa(pool, esc, lead, slug)
        executor = tramita._executor(pool, falso, enviadas, notas)
        executor._modelo = ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": resposta(slug)})
        await tramita._pedir_contrato(repo, esc, lead)
        for _ in range(4):
            await tramita._passar_o_tempo(pool, lead)
            await executor.rodar_uma_vez()
        k = await pool.fetchrow("select * from agentesia_contratos where id_lead = $1", lead)
        assert (k["situacao"], k["provedor"]) == ("gerado", "tramitasign")
        await pool.execute("update agentesia_contratos set dados = $2::jsonb where id = $1", k["id"], json.dumps(DEMOS[slug]["contrato"]))
        falso.assinar(k["id_documento_externo"])
        corpo = {"event_type": "envelope.signed", "payload": {"envelope": {"id": int(k["id_documento_externo"])}, "signer": {"id": "s"}}}
        assert await servico.receber_webhook_tramitasign(pool, str(esc), corpo) == "na_fila"
        for _ in range(8):
            await tramita._passar_o_tempo(pool, lead)
            await executor.rodar_uma_vez()
        do_contrato = [n for n in notas if n.startswith("📄 Contrato Assinado!")]
        assert len(do_contrato) == 1 and [n for n in notas if "Ficha Cadastral (" in n] == do_contrato
        assert f"{FIM_DA_NOTA}\n\n{ficha.SEPARADOR}\n\n📋 {NOMES[ficha.familia(slug)]}\n\n" in do_contrato[0]
        assert f"Nome completo: {DEMOS[slug]['contrato']['nome']}" in do_contrato[0]
    finally:
        await pool.execute("drop table if exists public.resumodeconversa_modelos")
        await _limpar(pool, repo)


@precisa_pg
async def test_uma_vez_por_contrato():
    async with _cenario() as c:
        await c.assinar()
        antes = (len(c.notas), len(c.ia.pedidos))
        await servico.receber_webhook(c.pool, str(c.esc), {"event_type": "doc_signed", "token": c.token})
        await _ja_assinei(c.repo, c.esc, c.lead)
        await c.passar_o_tempo()
        assert (len(c.do_contrato), len([p for p in c.ia.pedidos if p["papel"] == "contrato_ficha"])) == (1, 1) and antes[1] == len(c.ia.pedidos)


class IaQueFalha:
    """Falha nas primeiras `vezes` chamadas da ficha; o resto responde certo."""

    def __init__(self, vezes, erro):
        self.vezes, self.erro, self.chamadas = vezes, erro, 0

    def __call__(self, sistema, conteudo):
        self.chamadas += 1
        if self.chamadas <= self.vezes:
            raise self.erro
        return resposta(AA)


@precisa_pg
@pytest.mark.parametrize("erro", [ErroModelo("provedor_fora_do_ar", "fora"), RuntimeError("Marcos 529.982.247-25"), ValueError("x")])
async def test_ficha_que_falha_nao_segura_o_resumo_e_sai_depois(erro, caplog):
    falha = IaQueFalha(2, erro)
    async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": falha})) as c:
        await c.assinar()
        # A nota de hoje saiu na hora, igual, sem a ficha; a mensagem ao lead também.
        assert len(c.do_contrato) == 1 and c.do_contrato[0].endswith(FIM_DA_NOTA) and "Qualidade do contrato" in c.do_contrato[0] and c.com_ficha == []
        assert any(m.startswith("✅ Assinatura confirmada!") for m in c.mensagens)
        depois = (await c.acoes("ficha_contrato"))[1]
        assert depois["situacao"] == "pendente" and json.loads(depois["dados"])["so_ficha"] is True
        assert await c.pool.fetchval("select proxima_em > now() + interval '8 minutes' from agentesia_acoes where id = $1", depois["id"])
        await c.passar_o_tempo()                                              # 2ª falha: volta para a fila
        assert (await c.acoes("ficha_contrato"))[1]["situacao"] == "pendente" and c.com_ficha == []
        await c.passar_o_tempo()                                              # agora foi: só a ficha, numa nota dela, uma vez
        await c.passar_o_tempo()
        assert len(c.do_contrato) == 1 and len(c.com_ficha) == 1 and c.com_ficha[0].startswith("📋 Ficha Cadastral (Auxílio Acidente)")
        assert "Marcos" not in caplog.text and "529.982" not in caplog.text


@precisa_pg
async def test_ficha_que_nunca_sai_vira_evento_sem_dado_do_cliente():
    async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": IaQueFalha(99, RuntimeError("Marcos 529.982.247-25"))})) as c:
        await c.assinar()
        for _ in range(7):
            await c.passar_o_tempo()
        evento = await c.pool.fetch("select descricao, detalhe from agentesia_eventos where id_lead = $1 and tipo = 'acao_falhou_ficha_contrato'", c.lead)
        assert len(evento) == 1 and "ficha cadastral" in evento[0]["descricao"] and "Marcos" not in str(evento[0]) and "529" not in evento[0]["descricao"]
        assert len(c.do_contrato) == 1 and c.com_ficha == []


@precisa_pg
async def test_ia_lenta_solta_a_nota_no_prazo(monkeypatch):
    async def lenta(sistema, conteudo):
        await asyncio.sleep(30)
    monkeypatch.setattr(ficha, "PRAZO_S", 0.3)
    async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": lenta})) as c:
        inicio = time.monotonic()
        await c.assinar()
        assert time.monotonic() - inicio < 15 and len(c.do_contrato) == 1 and c.com_ficha == []
        assert len(await c.acoes("ficha_contrato")) == 2


@precisa_pg
async def test_o_que_foi_gasto_entra_na_conta_mesmo_quando_o_prazo_acaba(monkeypatch):
    soltar = asyncio.Event()

    async def demora(sistema, conteudo):
        await soltar.wait()
        return resposta(AA)
    monkeypatch.setattr(ficha, "PRAZO_S", 0.3)
    async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": demora})) as c:
        await c.assinar()
        gasto = "select count(*) from agentesia_chamadas_ia where id_escritorio = $1 and papel = 'contrato_ficha'"
        assert await c.pool.fetchval(gasto, c.esc) == 0 and len(c.executor._leituras) == 1 and len(c.do_contrato) == 1
        soltar.set()                                                          # a leitura já paga termina depois do prazo
        for _ in range(100):
            if not c.executor._leituras:
                break
            await asyncio.sleep(0.05)
        assert await c.pool.fetchval(gasto, c.esc) == 1 and c.executor._leituras == set() and c.com_ficha == []


@precisa_pg
async def test_segunda_leitura_so_do_que_veio_sem_prova():
    f = modelo(AA)
    ruim = {"itens": [_item(f, "Empregador", "Horizonte", "trabalhava lá na obra da firma nova"), _item(f, "Lesão", "tornozelo direito", MOTO)],
            "diferencas": [], "observacoes": []}
    bom = {"itens": [_item(f, "Empregador", "Construtora Horizonte", "eu era ajudante de pedreiro na Construtora Horizonte")], "diferencas": [], "observacoes": []}
    async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": [ruim, bom]})) as c:
        await c.assinar()
        assert "Empregador / função: Construtora Horizonte\n" in c.com_ficha[0] and "Lesão / parte do corpo: tornozelo direito" in c.com_ficha[0]
        pedidos = [p["conteudo"] for p in c.ia.pedidos if p["papel"] == "contrato_ficha"]
        assert len(pedidos) == 2 and "=== CONFERÊNCIA ===" in pedidos[1] and pedidos[1].startswith(pedidos[0])
        assert await c.pool.fetchval("select count(*) from agentesia_chamadas_ia where id_escritorio = $1 and papel = 'contrato_ficha'", c.esc) == 2
    # A 2ª leitura falha ou vem torta: vale a primeira, com o campo sem prova em branco.
    for segunda in ([], [{"itens": "x"}], [{"itens": [{"numero": "x", "campo": None, "trecho": [1], "valor": {}}]}], [None]):
        async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": [ruim, *segunda]})) as c:
            await c.assinar()
            assert len(c.do_contrato) == 1 and "Empregador / função: NÃO INFORMADO" in c.com_ficha[0] and "Lesão / parte do corpo: tornozelo direito" in c.com_ficha[0]


@precisa_pg
async def test_produto_sem_ficha_ou_ficha_desligada_sai_so_o_resumo(monkeypatch):
    async with _cenario("pensao-por-morte-v2") as c:                          # produto que não tem ficha cadastrada
        await c.assinar()
        assert len(c.do_contrato) == 1 and c.do_contrato[0].endswith(FIM_DA_NOTA) and c.com_ficha == []
        assert json.loads((await c.acoes("ficha_contrato"))[0]["resultado"]) == {"ficha": "produto_sem_ficha"}
    async with _cenario(familias=("bpc",)) as c:                              # a ficha do produto foi apagada lá no app
        await c.assinar()
        assert len(c.do_contrato) == 1 and c.com_ficha == [] and not [p for p in c.ia.pedidos if p["papel"] == "contrato_ficha"]
        assert [e["gravidade"] for e in await c.eventos("ficha_contrato_sem_modelo")] == ["aviso"]           # e a LawChat fica sabendo
    async with _cenario(config_agente={"contrato": {"ficha": {"ligado": False}}}) as c:
        await c.assinar()
        assert len(c.do_contrato) == 1 and c.com_ficha == [] and await c.acoes("ficha_contrato") == []
    monkeypatch.setenv("AGENTESIA_FICHA_CONTRATO", "0")
    async with _cenario() as c:
        await c.assinar()
        assert len(c.do_contrato) == 1 and c.com_ficha == [] and await c.acoes("ficha_contrato") == []


@precisa_pg
async def test_com_o_resumo_desligado_a_ficha_sai_do_mesmo_jeito():
    async with _cenario(config_agente={"contrato": {"resumo": {"ligado": False}}}) as c:
        await c.assinar()
        assert len(c.do_contrato) == 1 and "Qualidade do contrato" not in c.do_contrato[0]
        assert f"{FIM_DA_NOTA}\n\n{ficha.SEPARADOR}\n\n📋 Ficha Cadastral (Auxílio Acidente)" in c.do_contrato[0]


@precisa_pg
async def test_sem_saldo_a_nota_sai_sem_a_ficha(monkeypatch):
    from app import cobranca

    async with _cenario() as c:
        async def sem_saldo(*_):
            return True
        monkeypatch.setattr(cobranca, "bloqueado", sem_saldo)
        await c.assinar()
        assert len(c.do_contrato) == 1 and c.com_ficha == [] and c.ia.pedidos == []
        acoes = await c.acoes("ficha_contrato")
        assert len(acoes) == 1 and json.loads(acoes[0]["resultado"]) == {"ficha": cobranca.MOTIVO}


@precisa_pg
async def test_modelo_editado_no_app_vale_no_proximo_contrato():
    async with _cenario() as c:
        await c.pool.execute("update public.resumodeconversa_modelos set nome = 'Ficha do Operacional', prompt = replace(prompt, 'CID da sequela:', E'CID da sequela:\\nHospital:') "
                             "where id = $1::uuid", ficha.MODELOS["auxilio_acidente"])
        await c.assinar()
        nota = c.do_contrato[0]
        assert "📋 Ficha do Operacional\n" in nota and "\nHospital: NÃO INFORMADO\n" in nota


@precisa_pg
async def test_modelo_sem_campos_no_app_nao_gasta_e_avisa_uma_vez():
    async with _cenario() as c:
        await c.pool.execute("update public.resumodeconversa_modelos set prompt = 'Faça um resumo do cliente em três linhas.' where id = $1::uuid", ficha.MODELOS["auxilio_acidente"])
        await c.assinar()
        for _ in range(3):
            await c.passar_o_tempo()
        assert len(c.do_contrato) == 1 and c.do_contrato[0].endswith(FIM_DA_NOTA) and c.com_ficha == []
        acoes = await c.acoes("ficha_contrato")
        assert [json.loads(a["resultado"])["ficha"] for a in acoes] == ["modelo_ilegivel"] and not [p for p in c.ia.pedidos if p["papel"] == "contrato_ficha"]
        assert len(await c.eventos("ficha_contrato_modelo_ilegivel")) == 1


@precisa_pg
async def test_lead_que_veio_de_outro_sistema_usa_a_conversa_da_plataforma(monkeypatch):
    async with _cenario() as c:
        await c.pool.execute("delete from agentesia_mensagens where id_lead = $1 and autor = 'ia'", c.lead)
        await c.pool.execute("update agentesia_mensagens set texto = 'oi' where id_lead = $1", c.lead)

        async def da_helena(self, contexto, lead):
            return [{**m, "texto_extraido": None} for m in mensagens(AA)]
        monkeypatch.setattr(Executor, "_conversa_da_helena", da_helena)
        await c.assinar()
        assert "Lesão / parte do corpo: tornozelo direito" in c.do_contrato[0]


# ----------------------------------------------------------------------------- tamanho da anotação na plataforma
def _recusa_acima_de(letras, status=400):
    return lambda texto: httpx.Response(status, json={"error": "bad request"}) if len(texto) > letras else None


@precisa_pg
@pytest.mark.parametrize("limite,status", [(1800, 400), (1500, 413), (3000, 422)])
async def test_anotacao_recusada_vai_em_partes_sem_perder_nada(limite, status):
    async with _cenario("bpc-loas-geral-v2", helena=_recusa_acima_de(limite, status)) as c:
        await c.assinar()
        for _ in range(8):
            await c.passar_o_tempo()
        assert len(c.do_contrato) == 1 and c.do_contrato[0].count("Acompanhar lead") == 1
        juntas = "\n".join(c.notas)
        de_hoje = c.do_contrato[0]
        assert "Qualidade do contrato" in de_hoje and all(len(n) <= limite for n in c.notas)
        esperado = ficha.preencher(modelo(c.slug), resposta(c.slug), _material(c.slug), atendente="Fernanda").texto.replace("26/12/2026", "25/11/2026", 0)
        for linha in esperado.splitlines():
            if linha and "Atendido por" not in linha:
                assert linha in juntas, linha
        assert not await c.pool.fetchval("select count(*) from agentesia_eventos where id_lead = $1 and tipo = 'acao_falhou_nota'", c.lead)


@precisa_pg
async def test_erro_interno_da_plataforma_na_segunda_vez_vai_em_partes():
    async with _cenario(helena=_recusa_acima_de(1500, 500)) as c:
        await c.assinar()
        assert c.do_contrato == []                                            # pode ter sido só um soluço: tenta igual de novo
        for _ in range(8):
            await c.passar_o_tempo()
        assert len(c.do_contrato) == 1 and "Atendido por / Data: Júlia" in "\n".join(c.notas)


@precisa_pg
async def test_plataforma_que_corta_calada_recebe_o_que_faltou():
    guardadas = []

    def corta(texto):
        if texto.startswith(("📄 Contrato Assinado!", ficha.CONTINUACAO)):
            guardadas.append(texto[:1700])
        return httpx.Response(200, json={"id": "n1", "text": texto[:1700]})
    async with _cenario(helena=corta) as c:
        await c.assinar()
        for _ in range(4):
            await c.passar_o_tempo()
        juntas = "\n".join(guardadas)
        assert guardadas[0].startswith("📄 Contrato Assinado!") and len(guardadas) > 1 and guardadas[1].startswith(ficha.CONTINUACAO)
        for linha in ficha.preencher(modelo(AA), resposta(AA), _material(AA), atendente="Júlia").texto.splitlines():
            if linha and "Atendido por" not in linha:
                assert linha in juntas, linha


async def test_nota_inteira_le_de_volta_quando_a_resposta_nao_traz_o_texto():
    pedidos = []

    def helena(p):
        pedidos.append((p.method, p.url.path))
        return httpx.Response(200, json={"id": "n1"} if p.method == "POST" else {"id": "n1", "text": "abc"})
    conta = HelenaConta("t", "https://x.test", httpx.AsyncClient(transport=httpx.MockTransport(helena)))
    assert await conta.nota_inteira("s", "abc" * 3000) == "abc" and pedidos == [("POST", "/chat/v1/session/s/note"), ("GET", "/chat/v1/session/note/n1")]
    fora = HelenaConta("t", "https://x.test", httpx.AsyncClient(transport=httpx.MockTransport(
        lambda p: httpx.Response(200, json={"id": "n1"}) if p.method == "POST" else httpx.Response(500))))
    assert await fora.nota_inteira("s", "abc") is None


# ----------------------------------------------------------------------------- o laço da fila
@precisa_pg
async def test_a_ficha_nao_segura_a_fila_e_o_desligamento_devolve_a_acao():
    comecou, soltar = asyncio.Event(), asyncio.Event()

    async def devagar(sistema, conteudo):
        comecou.set()
        await soltar.wait()
        return resposta(AA)
    async with _cenario(ia=ModeloFalso({"contrato_resumo": {"resumo": RESUMO}, "contrato_ficha": devagar})) as c:
        async def agendar(self=None):
            return 0
        c.executor.agendar_consultas = agendar
        await c.assinar(rodar=False)
        laco = asyncio.create_task(c.executor.rodar(intervalo_s=0.05))
        await asyncio.wait_for(comecou.wait(), 30)
        # Com a ficha parada na IA, a fila continua: a mensagem de outro atendimento sai na hora.
        await c.repo.enfileirar_acoes(id_escritorio=str(c.esc), id_lead=str(c.lead), id_turno=None, acoes=[
            {"tipo": "nota", "chave_unica": f"outra-{uuid.uuid4().hex}", "dados": {"texto": "nota de outro assunto"}}])
        for _ in range(100):
            if "nota de outro assunto" in c.notas:
                break
            await asyncio.sleep(0.05)
        assert "nota de outro assunto" in c.notas and c.do_contrato == [] and any(m.startswith("✅ Assinatura confirmada!") for m in c.mensagens)
        # Deploy no meio: a ficha volta para a fila sem gastar tentativa, e nada saiu pela metade.
        c.executor.parar()
        await asyncio.wait_for(laco, 10)
        acao = (await c.acoes("ficha_contrato"))[0]
        assert (acao["situacao"], acao["tentativas"]) == ("pendente", 0) and c.do_contrato == []
        # O servidor novo faz do começo: uma anotação só, com a ficha.
        soltar.set()
        novo = Cenario(c.repo, c.slug, c.ia)
        novo.esc, novo.lead, novo.token = c.esc, c.lead, c.token
        await novo.passar_o_tempo()
        await novo.passar_o_tempo()
        assert len(novo.do_contrato) == 1 and novo.com_ficha == novo.do_contrato


@precisa_pg
async def test_no_laco_a_ficha_pronta_sai_sozinha():
    async with _cenario() as c:
        async def agendar(self=None):
            return 0
        c.executor.agendar_consultas = agendar
        await c.assinar(rodar=False)
        laco = asyncio.create_task(c.executor.rodar(intervalo_s=0.05))
        for _ in range(200):
            if c.do_contrato:
                break
            await asyncio.sleep(0.05)
        c.executor.parar()
        await asyncio.wait_for(laco, 10)
        assert len(c.do_contrato) == 1 and c.com_ficha == c.do_contrato and (await c.acoes("ficha_contrato"))[0]["situacao"] == "feita"
        assert c.executor._por_tras == {}


@precisa_pg
async def test_cadastrar_as_fichas_novas_so_insere_e_desfaz_so_o_que_ninguem_editou():
    from scripts import cadastrar_fichas as script

    repo = await _repo()
    pool = repo._pool
    todos = "select id::text as id, nome, prompt, ativo, ordem from public.resumodeconversa_modelos order by ordem"
    try:
        await _por_modelos(pool, "auxilio_acidente", "bpc")
        antes = [dict(m) for m in await pool.fetch(todos)]
        assert all(l.startswith("cadastraria: Ficha Cadastral (") for l in await script.aplicar(pool, False))
        assert [dict(m) for m in await pool.fetch(todos)] == antes                                      # só mostrou
        assert len([l for l in await script.aplicar(pool, True) if l.startswith("cadastrada:")]) == 5
        depois = [dict(m) for m in await pool.fetch(todos)]
        assert depois[:2] == antes and [m["nome"] for m in depois[2:]] == list(script.NOVAS.values())
        assert not any(m["ativo"] for m in depois[2:]) and [m["ordem"] for m in depois] == list(range(7))   # não aparecem lá até publicar
        for slug in SLUGS:                                                                              # e já valem para o contrato
            achado = await ficha.modelo_do_produto(pool, None, {"catalogo": {"slug": slug}})
            assert achado["nome"] == NOMES[ficha.familia(slug)] and achado["prompt"].strip() == prompt(ficha.familia(slug)).strip()
        assert all(l.startswith("já existe") for l in await script.aplicar(pool, True))
        await pool.execute("update public.resumodeconversa_modelos set prompt = prompt || ' editada' where nome = 'Ficha Cadastral (BPC Suspenso)'")
        assert [l.split(":")[0] for l in await script.desfazer(pool, True)] == ["apagada"] * 4 + ["editada depois, fica"]
        assert [m["nome"] for m in await pool.fetch(todos)] == [m["nome"] for m in antes] + ["Ficha Cadastral (BPC Suspenso)"]
    finally:
        await pool.execute("drop table if exists public.resumodeconversa_modelos")
        await repo.fechar()


@precisa_pg
async def test_sem_a_tabela_do_app_de_resumo_sai_so_a_nota():
    async with _cenario() as c:
        await c.pool.execute("drop table public.resumodeconversa_modelos")
        await c.assinar()
        assert len(c.do_contrato) == 1 and c.com_ficha == [] and c.do_contrato[0].endswith(FIM_DA_NOTA)


def test_documento_das_fichas_em_dia():
    """docs/ficha_cadastral/FICHAS.md tem os exemplos e os modelos de agora. Mudou algo: python -m tests.ficha.documento"""
    from tests.ficha import documento

    assert documento.ARQUIVO.read_text(encoding="utf-8") == documento.montar()


def test_material_de_teste_e_ficticio():
    """Nenhum dado real no repositório: e-mail de exemplo e nada além das 9 demonstrações."""
    assert set(DEMOS) == {p.stem for p in (material_de_teste.AQUI / "respostas").glob("*.json")}
    assert all(d["contrato"]["email"] in ("",) or d["contrato"]["email"].endswith("@exemplo.com") for d in DEMOS.values())


def test_contrato_a_rogo_cada_dado_na_pessoa_certa():
    """O contrato é da Josefa e quem assinou no lugar dela foi a Ana: a ficha não pode trocar as duas."""
    contrato = {"caso": "a_rogo", "nome": "Josefa Maria da Silva", "cpf": "52998224725", "rogo_nome": "Ana Paula Souza",
                "rogo_cpf": "98765432100", "rogo_parentesco": "filha"}
    f = next(modelo(s) for s in SLUGS if {"titular", "representante"} <= {c.pessoa for c in modelo(s).campos})
    valores = {}
    notas = ficha._com_o_contrato(f, valores, ficha.Material(contrato, []))
    de = {(c.pessoa, c.dado): valores.get(c.numero) for c in f.campos if c.dado in ("nome", "cpf")}
    assert de["titular", "nome"] == "Josefa Maria da Silva" and de["titular", "cpf"] == "529.982.247-25"
    assert de.get(("representante", "nome")) in (None, "Ana Paula Souza") and de.get(("representante", "cpf")) in (None, "987.654.321-00")
    assert "a rogo" in notas[0] and "Ana Paula Souza" in notas[0]
