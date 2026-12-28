"""Conversas de demonstração da ficha cadastral (dono, 27/12): uma por produto. Pessoas, CPFs e números são inventados.

"C:" é o cliente, "A:" é o atendente (a IA) e "C(foto):" é mídia que o cliente mandou, já em texto. Cada conversa tem
armadilhas de propósito: exemplo com número dito só pela IA, data pela metade, correção, senha, pergunta sem resposta."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_ENDERECO = {"endereco": "Rua das Acácias", "numero": "120", "complemento": "", "bairro": "Jardim Primavera",
             "cidade": "Contagem", "estado": "MG", "cep": "32000120"}

DEMOS: dict[str, dict] = {
    # ------------------------------------------------------------------------------------------ Auxílio-Acidente
    "auxilio-acidente-v2": {
        "nome": "Auxílio Acidente", "agente": "Júlia", "whatsapp": "5531988887777",
        "contrato": {**_ENDERECO, "nome": "Marcos Antônio Pereira", "cpf": "52998224725", "rg": "MG-12.345.678",
                     "estado_civil": "Casado", "profissao": "Porteiro", "telefone": "31988887777",
                     "email": "marcos.pereira@exemplo.com"},
        "conversa": """
C: Olá! Quero saber sobre o auxílio acidente
A: Oi! Aqui é a Júlia. Em que mês e ano aconteceu o acidente? Se não lembrar certinho, pode ser aproximado.
C: foi em março de 2018
C: não, desculpa, foi em março de 2019
A: Antes de continuar, me diz seu nome?
C: Marcos
A: E qual era a sua profissão na época do acidente?
C: eu era ajudante de pedreiro na Construtora Horizonte
A: Como aconteceu o acidente?
C(áudio): eu tava indo de moto pro serviço umas seis e meia da manhã aí um carro furou o pare e me pegou, eu quebrei o tornozelo direito, tive que operar e colocaram uma placa e seis parafusos
A: Sinto muito, Marcos. Você recebeu auxílio-doença na época do acidente?
C: recebi sim, fiquei uns 5 meses afastado pelo INSS
A: O acidente gerou alguma sequela ou limitação, mesmo que leve?
C: até hoje incha quando fico muito tempo em pé e não consigo agachar direito nem subir escada com peso
A: Você possui algum documento médico da época do acidente?
C: tenho os raio x e o laudo da cirurgia guardado
A: Você estava registrado com carteira assinada quando o acidente aconteceu?
C: sim, carteira assinada
A: Você já possui advogado atuando no Auxílio Acidente?
C: não
A: O Auxílio-Acidente paga metade do seu salário da época. Por exemplo: quem ganhava R$ 3.000 recebe R$ 1.500 por mês até se aposentar, junto com o salário. Ficou claro?
C: ok entendi
A: Me passa seu CPF, por favor?
C: 529.982.247-26
A: Esse CPF não confere. Pode me mandar de novo?
C: 529.982.247-25
A: E o endereço completo com CEP?
C: Rua das Acácias 120, Jardim Primavera, Contagem MG 32000-120
A: Contrato enviado, Marcos! É só assinar pelo link.
C: assinado
C: ah e eu tenho um empréstimo consignado que to pagando muito juros, vcs mexem com isso?
"""},
    # ------------------------------------------------------------------------------------------ BPC, criança
    "bpc-loas-autismo-v2": {
        "nome": "BPC LOAS Autismo", "agente": "Elisa", "whatsapp": "5511977776666",
        "contrato": {"nome": "Patrícia Souza Lima", "cpf": "11144477735", "rg": "33.444.555-6", "estado_civil": "Solteira",
                     "profissao": "Diarista", "telefone": "11977776666", "email": "", "endereco": "Rua do Limoeiro",
                     "numero": "45", "complemento": "casa 2", "bairro": "Vila Nova", "cidade": "Osasco", "estado": "SP",
                     "cep": "06000045", "nacionalidade": "Brasileira", "nomecompletomenor": "Davi Souza Lima",
                     "cpfdomenor": "16899535009", "naturalidadedomenor": "Osasco/SP"},
        "conversa": """
C: quero saber do bpc pro meu filho autista
A: Que bom que você chamou! Você é a mãe ou o pai dele?
C: sou a mãe
A: Antes de continuar, qual é o seu nome?
C: Patrícia
A: E qual é o nome dele?
C: Davi
A: Qual a idade dele?
C: 7 anos, nasceu 14/05/2019
A: Ele já tem laudo do autismo?
C: tem, o laudo é de agosto desse ano, do neuropediatra
C(foto): Laudo médico do neuropediatra, datado de 20/08/2026: Transtorno do Espectro Autista, nível 2 de suporte, CID F84.0. Legível.
A: Obrigada! Ele já recebe algum benefício do INSS hoje, como BPC ou pensão?
C: não recebe nada. eu pedi o bpc ano passado e negaram
A: Você sabe o motivo que veio na negativa?
C: disseram que a renda passava. foi pq meu ex marido ainda tava no cadunico
A: Quantas pessoas moram na mesma casa que ele, contando com ele?
C: 3, eu, ele e minha filha Ana de 12 anos
A: E dessas pessoas da casa, quem trabalha ou recebe algum dinheiro por mês, e mais ou menos quanto?
C: só eu, faço faxina, tiro uns 900 por mês. e o pai dá 300 de pensão mas nem todo mês
A: Recebem Bolsa Família?
C: sim, 600
A: A família tem o CadÚnico atualizado?
C: atualizei mês passado no cras
A: Ele faz algum acompanhamento ou toma remédio?
C(áudio): ele faz fono e terapia ocupacional na apae uma vez por semana e toma risperidona, ele não fala direito, não come sozinho e tem crise quando muda a rotina, eu não consigo trabalhar fixo por causa disso
A: Ele estuda?
C: sim na escola municipal, tem uma professora de apoio
A: Você já tem advogado cuidando desse pedido?
C: não
A: Me passa os dados dele e os seus para o contrato?
C: Davi Souza Lima cpf 168.995.350-09
C: o meu é Patrícia Souza Lima 111.444.777-35
A: Tudo certo, contrato enviado!
C: assinei
"""},
    # ------------------------------------------------------------------- BPC, adulta representada pela filha (sem *domenor*)
    "bpc-loas-geral-v2": {
        "nome": "BPC LOAS", "agente": "Fernanda", "whatsapp": "5541966665555",
        "contrato": {"nome": "Juliana Ferreira Alves", "cpf": "93541134780", "rg": "", "estado_civil": "Casada",
                     "profissao": "Costureira", "telefone": "41966665555", "email": "ju.alves@exemplo.com",
                     "endereco": "Avenida Brasil", "numero": "900", "complemento": "apto 12", "bairro": "Centro",
                     "cidade": "Curitiba", "estado": "PR", "cep": "80000900"},
        "conversa": """
C: boa tarde, é pra minha mãe, ela tem esquizofrenia
A: Boa tarde! Aqui é a Fernanda. Como posso te chamar?
C: Juliana, sou filha dela
A: E qual o nome da sua mãe?
C: Tereza Ferreira
A: Quantos anos ela tem?
C: 58
A: Ela tem laudo médico?
C: tem mas é de 2021, o médico do caps ficou de fazer outro
A: Ela consegue trabalhar hoje?
C: não, nunca mais trabalhou desde que adoeceu, faz uns 15 anos. não consegue sair de casa sozinha
A: Ela faz tratamento?
C: no caps, toma haldol e biperideno
A: Quem mora com ela?
C: ela, meu pai e eu
A: E alguém recebe algum dinheiro por mês?
C: meu pai recebe bpc de idoso, ele tem 70 anos. eu ganho 1.800 costurando
A: A família tem CadÚnico?
C: tem mas tá desatualizado
A: Ela já pediu o BPC alguma vez?
C: não, nunca pedimos
A: Ela tem curador ou alguém que responda por ela na Justiça?
C: não tem
A: Vou precisar dos seus dados para o contrato.
C: Juliana Ferreira Alves, cpf 935.411.347-80
C: a senha do meu inss dela é Tereza1968
A: Obrigada, Juliana. Por segurança, não precisa mandar senha por aqui. Contrato enviado!
C: pronto assinei
"""},
    # ------------------------------------------------------------------------------------------ BPC, idoso
    "bpc-loas-idoso-v2": {
        "nome": "BPC LOAS Idoso", "agente": "Dr. Fernando", "whatsapp": "5571955554444",
        "contrato": {"nome": "José Raimundo dos Santos", "cpf": "39053344705", "rg": "1234567 SSP/BA", "estado_civil": "Viúvo",
                     "profissao": "Do lar", "telefone": "71944443333", "email": "", "endereco": "Travessa do Sol", "numero": "8",
                     "complemento": "", "bairro": "Pirajá", "cidade": "Salvador", "estado": "BA", "cep": "41000008"},
        "conversa": """
C: queria saber se tenho direito ao loas
A: Claro! O pedido seria para o senhor mesmo?
C: sim pra mim
A: Como posso te chamar?
C: José Raimundo
A: E quantos anos o senhor tem?
C: 66 fiz em outubro
A: Hoje cai algum dinheiro do INSS todo mês para o senhor?
C: nada
A: Quem mora com o senhor?
C: moro sozinho, minha esposa faleceu
A: E como o senhor se mantém?
C: meu filho me ajuda com uns 200 reais e vendo picolé, tiro uns 300
A: Tem CadÚnico?
C: tenho sim, fiz esse ano
A: Já pediu o BPC antes?
C: dei entrada sozinho em julho e tá em análise até hoje
A: Alguém está acompanhando esse pedido?
C: não senhor
A: Contrato enviado, seu José!
C: já assinei
"""},
    # ------------------------------------------------------------------------------------------ Salário-Maternidade
    "salario-maternidade-v2": {
        "nome": "Salário Maternidade", "agente": "Camila", "whatsapp": "5581933332222",
        "contrato": {"nome": "Larissa Gomes da Silva", "cpf": "12345678909", "rg": "", "estado_civil": "Solteira",
                     "profissao": "Desempregada", "telefone": "81933332222", "email": "", "endereco": "Rua São João", "numero": "310",
                     "complemento": "", "bairro": "Alto do Céu", "cidade": "Recife", "estado": "PE", "cep": "50000310"},
        "conversa": """
C: Oi, vi o anúncio do salário maternidade
A: Oi! Você está gestante ou o bebê já nasceu?
C: já nasceu, em 10/02/2026
A: Parabéns! Antes de continuar, qual é o seu nome?
C: Larissa
A: Você já recebeu o salário-maternidade por esse mesmo filho?
C: não, nunca pedi
A: Na época do parto você estava trabalhando de carteira assinada?
C: não, eu tinha saído do mercado em agosto de 2025, trabalhei lá 2 anos de operadora de caixa
A: Recebeu seguro-desemprego?
C: recebi 4 parcelas
A: E antes desse emprego, já tinha trabalhado de carteira?
C: não, foi meu primeiro
A: Quantos anos você tem?
C: 24
A: Qual o nome do bebê?
C: Heitor
A: Você tem a certidão de nascimento dele?
C: tenho sim
A: O valor é de 4 parcelas. Uma cliente nossa recebeu R$ 6.972 no total. Quer que eu siga com o seu pedido?
C: quero
A: Você já tem advogado nesse caso?
C: não
A: Contrato enviado, Larissa!
C: assinei agora
"""},
    # ------------------------------------------------------------------------------------------ Pedido em Análise
    "pedido-em-analise-v2": {
        "nome": "Pedido em Análise", "agente": "Lorena", "whatsapp": "5562922221111",
        "contrato": {**_ENDERECO, "nome": "Antônio Carlos Ribeiro", "cpf": "39053344705", "rg": "", "estado_civil": "Divorciado",
                     "profissao": "Motorista", "telefone": "62922221111", "email": ""},
        "conversa": """
C: meu pedido no inss ta parado faz tempo
A: Oi! Aqui é a Lorena. O pedido foi de aposentadoria, BPC/LOAS, auxílio-doença, pensão por morte ou salário-maternidade?
C: auxílio doença
A: Me diz seu nome?
C: Antonio Carlos
A: Quando você deu entrada?
C: 15 de setembro
A: E a perícia, você já fez?
C: fiz dia 02/10/2026 e até agora nada
A: O INSS já negou esse benefício pra você alguma vez?
C: negou uma vez em 2024, falaram que eu não tinha incapacidade
A: E o que está parado agora é um recurso dessa negativa ou um pedido novo?
C: pedido novo
A: Qual é o problema de saúde?
C: hérnia de disco na lombar, sou motorista de caminhão e não aguento dirigir
A: Você tem atestados ou laudos do médico?
C: tenho ressonância e atestado do ortopedista
C(foto): Comprovante de requerimento do Meu INSS, protocolo 1234567890, benefício por incapacidade temporária, data 15/09/2026.
A: Está há quanto tempo sem receber?
C: desde que a empresa parou de pagar, em setembro
A: Tem alguém acompanhando esse pedido pra você?
C: não, tô sozinho
A: Contrato enviado!
C: feito, assinei
"""},
    # ------------------------------------------------------------------------------------------ Acidente de Trabalho
    "acidente-de-trabalho-v2": {
        "nome": "Acidente de Trabalho", "agente": "Renata", "whatsapp": "5547911110000",
        "contrato": {**_ENDERECO, "cidade": "Joinville", "estado": "SC", "cep": "89200120", "nome": "Edson Luiz Machado",
                     "cpf": "16899535009", "rg": "4.555.666", "estado_civil": "União estável", "profissao": "Operador de máquina",
                     "telefone": "47911110000", "email": ""},
        "conversa": """
C: sofri um acidente na firma e queria ver meus direitos
A: Oi! Aqui é a Renata. Quando foi o acidente?
C: foi dia 12/08/2025
A: Me diz seu nome?
C: Edson
A: O que aconteceu no seu acidente?
C(áudio): eu opero prensa na metalúrgica São Jorge, a prensa tava sem a proteção, já tinha reclamado com o encarregado, aí ela desceu e pegou minha mão esquerda, perdi a ponta de dois dedos
A: Sinto muito, Edson. Alguém viu?
C: viu sim, o Valdir e o Cleber que trabalham comigo
A: Você precisou de cirurgia ou ficou afastado do serviço?
C: fiz cirurgia no mesmo dia e fiquei 4 meses afastado
A: Você recebeu do INSS nesse período?
C: recebi o auxílio doença
A: Na época, você tinha carteira assinada nessa empresa?
C: sim, desde 2021
A: Você ainda trabalha nessa empresa?
C: não, me mandaram embora sem justa causa em março desse ano
A: A empresa abriu a CAT?
C: abriu depois que eu cobrei
A: E hoje, ficou alguma dificuldade?
C: não tenho mais força pra segurar peso com essa mão, e dói no frio
A: Você já entrou com processo contra essa empresa?
C: não
A: Tem documentos do acidente?
C: tenho a cat, os exames e umas fotos da máquina
A: Contrato enviado, Edson!
C: assinado
"""},
    # ------------------------------------------------------------------------------------------ Auxílio-Acidente Burnout
    "auxilio-acidente-burnout-v2": {
        "nome": "Auxílio Acidente Burnout", "agente": "Bia", "whatsapp": "5519900009999",
        "contrato": {**_ENDERECO, "cidade": "Campinas", "estado": "SP", "cep": "13000120", "nome": "Renata Oliveira Campos",
                     "cpf": "11144477735", "rg": "", "estado_civil": "Divorciada", "profissao": "Analista de cobrança",
                     "telefone": "19900009999", "email": "renata.campos@exemplo.com"},
        "conversa": """
C: tive burnout e queria saber se tenho direito
A: Oi! Aqui é a Bia. O que estava acontecendo no seu trabalho?
C(áudio): era call center de cobrança, meta que não dava pra bater, a supervisora gritava na frente de todo mundo e eu fazia hora extra quase todo dia, comecei a ter crise de choro antes de entrar
A: Sinto muito por isso. Antes de continuar, me diz seu nome?
C: Renata
A: Em que mês e ano isso começou a te atrapalhar no trabalho?
C: acho que no começo de 2023
A: Quando isso começou, você trabalhava de carteira assinada?
C: sim, clt, na Cobrafácil
A: Você chegou a ficar afastada recebendo auxílio-doença do INSS por causa disso?
C: sim, de junho a novembro de 2023
A: Você tem algum documento médico disso, como atestado, receita, laudo do psiquiatra ou relatório do psicólogo?
C: tenho o laudo da psiquiatra, F43 burnout, e as receitas da sertralina
A: E no trabalho, ficou alguma coisa que você não consegue mais fazer como antes?
C: não consigo mais atender telefone nem trabalhar com meta, me dá taquicardia
A: Você ainda está na empresa?
C: não, pedi pra sair em janeiro de 2024
A: Tem processo contra a empresa?
C: tenho um trabalhista das horas extras com outro advogado
A: E do auxílio-acidente, já tem advogado?
C: não
A: Contrato enviado!
C: assinei
"""},
    # ------------------------------------------------------------------------------------------ BPC Suspenso
    "bpc-suspenso-v2": {
        "nome": "BPC LOAS Suspenso", "agente": "Emma", "whatsapp": "5585988880000",
        "contrato": {"nome": "Francisca Lopes de Araújo", "cpf": "52998224725", "rg": "", "estado_civil": "Viúva", "profissao": "Do lar",
                     "telefone": "85988880000", "email": "", "endereco": "Rua Beira Rio", "numero": "77", "complemento": "",
                     "bairro": "Messejana", "cidade": "Fortaleza", "estado": "CE", "cep": "60000077"},
        "conversa": """
C: cortaram meu bpc
A: Sinto muito. Aqui é a Emma. Você sabe o motivo que apareceu pro corte?
C: disseram que o cadunico tava vencido
A: Quando parou de cair?
C: o último que caiu foi em outubro de 2026
A: O benefício era seu mesmo?
C: era meu, de idosa, tenho 71 anos
A: Me diz seu nome?
C: Francisca
A: Você já atualizou o CadÚnico?
C: atualizei semana passada no cras
A: Chegou alguma carta do INSS?
C: chegou uma dizendo que eu tinha 30 dias pra defesa
C(foto): Carta do INSS sobre suspensão do benefício assistencial ao idoso NB 701.234.567-8, motivo: CadÚnico desatualizado. Data 05/11/2026.
A: Você respondeu essa carta?
C: não, não sabia como
A: Quem mora com a senhora?
C: eu e meu neto Rafael de 19 anos, ele tá desempregado
A: O INSS cobrou alguma devolução?
C: não
A: Já teve advogado cuidando disso?
C: não minha filha
A: Contrato enviado, dona Francisca!
C: minha vizinha me ajudou e assinei
"""},
}


def mensagens(slug: str, inicio: datetime | None = None) -> list[dict]:
    return em_mensagens(DEMOS[slug]["conversa"], inicio)


def em_mensagens(conversa: str, inicio: datetime | None = None) -> list[dict]:
    """A conversa no formato de agentesia_mensagens (autor, tipo, texto, enviada_em), uma mensagem por minuto."""
    quando = inicio or datetime(2026, 12, 26, 13, 0, tzinfo=timezone.utc)
    tipos = {"foto": "imagem", "áudio": "audio", "documento": "documento"}
    saida = []
    for linha in conversa.strip().splitlines():
        autor, tipo, texto = re.match(r"([CA])(?:\(([^)]+)\))?:\s*(.+)", linha).groups()
        quando += timedelta(minutes=1)
        saida.append({"autor": "lead" if autor == "C" else "ia", "tipo": tipos.get(tipo, "texto"), "texto": texto, "enviada_em": quando})
    return saida
