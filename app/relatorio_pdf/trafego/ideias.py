"""Relatório de tráfego: banco de criativos para gravar. Serve aos textos por regra e ao Claude, que adapta ao cliente.

Como cada ideia foi escrita (pesquisa de 27/12, em .claude/skills/relatorio-trafego/conhecimento):
  - só informa: sem valor, sem gratuidade, sem promessa, sem caso de cliente (Provimento 205/2021 da OAB);
  - fala do tema, não de quem lê: o Meta proíbe afirmar ou perguntar a condição da pessoa ("você ficou com sequela?");
  - todas passam no filtro de oab.py (o teste confere);
  - o gancho traz a situação, e a condição que a lei exige (sequela, carteira na época, renda, idade) aparece logo depois:
    é ela que evita o lead fora do perfil;
  - a mensagem pronta liga ao assunto e não afirma nada sobre o caso: o lead só tocou em enviar.

`filtra`: motivos de perda (motivos.MOTIVOS) que a ideia ajuda a diminuir. `irma`: assuntos de anúncio (calculo.gancho) de
que ela é uma variação. O advogado do escritório confere cada texto antes de publicar.
"""

from __future__ import annotations

from typing import Any

VIDEO = "Vídeo de 20 a 40 s, com legenda"
IMAGEM = "Imagem parada, com letra grande"
FECHO = "Feche com o rosto do advogado, o nome e a inscrição na tela, e chame para o WhatsApp: a equipe faz algumas perguntas e explica o caso."

# código -> benefício, assunto, gancho, cena e fala (sem o fecho, que é igual em todas), mensagem pronta, filtra, irma
_BANCO: list[tuple[str, str, str, str, str, list[str], str, tuple[str, ...], tuple[str, ...]]] = [
    ("mao", "aa", "Sequela no dia a dia", VIDEO, "Depois do acidente, a mão não fecha como antes",
     ["Comece com uma mão tentando segurar uma caneca ou uma ferramenta, por 3 segundos.",
      "O advogado explica: quando a limitação fica e atrapalha o serviço, a lei prevê um benefício.",
      "Mostre na tela as três condições: acidente, limitação que ficou, carteira assinada na época."],
     "Vi o vídeo da mão que não fecha. Quero saber se serve para mim.", ("sem_sequela", "sem_acidente"),
     ("Sequela de acidente em geral", "Perda de dedo ou mão", "Profissão específica")),
    ("voltou", "aa", "Quem voltou a trabalhar", VIDEO, "Quem voltou a trabalhar com limitação ainda pode pedir",
     ["Mostre um trabalhador batendo o ponto e subindo uma escada com dificuldade.",
      "Explique que esse benefício é para quem trabalha com limitação e que ele se soma ao salário.",
      "Diga para quem não é: quem já se aposentou."],
     "Vi o vídeo de quem voltou a trabalhar. Quero tirar uma dúvida.", ("ja_recebe", "sem_sequela"),
     ("Já recebeu auxílio-doença", "Sequela de acidente em geral", "Dinheiro a receber do INSS")),
    ("fora_do_servico", "aa", "Acidente fora do trabalho", VIDEO, "Acidente em casa ou no futebol também conta",
     ["Três cortes rápidos: uma escada, um campo de terra, uma calçada.",
      "Explique que a lei fala em acidente de qualquer tipo.",
      "Diga o que pesa: ter ficado limitação e estar registrado na época."],
     "Vi que acidente fora do trabalho também conta. Quero entender.", (),
     ("Acidente no futebol", "Acidente em casa")),
    ("raio_x", "aa", "O raio-x na gaveta", VIDEO, "Pino ou placa: a perícia olha o que ficou limitado",
     ["Mãos tiram um raio-x antigo da gaveta, com o nome coberto.",
      "Explique que o parafuso sozinho não basta: conta se o movimento ou a força diminuiu.",
      "Lembre que precisava ter carteira assinada na época."],
     "Vi o vídeo do raio-x. Quero saber o que a perícia olha.", ("sem_sequela",), ("Pino ou placa",)),
    ("carteira", "aa", "A data na carteira", VIDEO, "Auxílio-acidente: a data na carteira faz diferença",
     ["Um dedo corre pela carteira de trabalho até a data de admissão e a de saída. Ao lado, a data do acidente.",
      "Explique que o INSS confere se havia registro naquele dia.",
      "Diga que autônomo e MEI seguem outra regra."],
     "Quero saber da cobertura do INSS no auxílio-acidente.", ("sem_inss",), ()),
    ("quem_tem", "aa", "Quem tem e quem não tem", IMAGEM, "Auxílio-acidente: quem tem e quem não tem",
     ["Divida a imagem em duas colunas, com três linhas cada.",
      "De um lado: acidente, limitação que ficou, carteira na época.",
      "Do outro: já aposentado, sempre autônomo, sem limitação."],
     "Vi a lista de quem tem e quem não tem. Quero saber se serve para mim.",
     ("ja_recebe", "ja_recebe_aa", "sem_inss", "sem_sequela", "outro_beneficio"), ()),
    ("dedo", "aa", "O dedo na máquina", VIDEO, "Quem perdeu parte do dedo na máquina, com carteira assinada",
     ["Mostre mãos trabalhando numa bancada, em close, sem mostrar a lesão.",
      "Explique que mesmo quem se adaptou perdeu parte da força, e é isso que a lei considera.",
      "Repita a condição: registro em carteira na época."],
     "Vi o vídeo da máquina. Quero entender o que a lei diz.", ("sem_inss", "sem_sequela"), ("Perda de dedo ou mão",)),
    ("moto", "aa", "Queda de moto indo trabalhar", VIDEO, "Queda de moto indo trabalhar, com carteira assinada",
     ["Um capacete sobre a mesa e um crachá ao lado.",
      "Explique com exemplos: clavícula, punho, tornozelo. O que conta é o movimento ou a força que não voltou.",
      "Diga que quem trabalhava por conta própria segue outra regra."],
     "Vi o vídeo da queda de moto. Quero saber se serve para mim.", ("sem_inss",), ("Acidente de moto",)),
    ("antigo", "aa", "Acidente antigo", VIDEO, "O acidente foi há anos. Ainda dá para pedir?",
     ["Mostre um calendário antigo e um raio-x amarelado.",
      "Explique que acidente antigo também é analisado e que o pagamento segue a data do pedido.",
      "Termine com as condições: limitação que ficou, carteira na época e ainda não estar aposentado."],
     "Quero saber se ainda dá para pedir depois de anos.", ("ja_recebe", "sem_inss"), ()),
    ("papeis", "aa", "Os papéis do acidente", VIDEO, "Onde pedir de novo os papéis do acidente",
     ["Três cartões na mesa: prontuário no hospital, boletim de ocorrência, histórico no Meu INSS.",
      "Uma frase para cada um, dizendo onde pedir.",
      "Explique que a falta do papel não encerra o caso."],
     "Quero saber onde pedir os papéis do acidente.", (), ("Sem documento ou B.O.",)),
    ("tres_perguntas", "aa", "Três perguntas", VIDEO, "Três perguntas sobre o auxílio-acidente",
     ["Cada pergunta aparece sozinha na tela: se houve acidente, se a limitação ficou e se havia carteira assinada.",
      "Uma frase curta de explicação para cada uma.",
      "Feche dizendo que cada caso depende de perícia e de documentos."],
     "Quero responder às três perguntas.", ("sem_acidente", "sem_sequela", "sem_inss", "outro_beneficio"), ()),
    ("rotina_tea", "bpc", "A rotina no autismo", VIDEO, "BPC no autismo: a rotina conta, não só o laudo",
     ["Mostre mochila, agenda de terapias e abafador de som. Nenhum rosto de criança.",
      "Explique que na avaliação importa o que a criança não consegue fazer sozinha.",
      "Diga as duas condições: laudo e renda baixa por pessoa da casa."],
     "Vi o vídeo da rotina. Quero entender o BPC no autismo.", ("renda",), ("Autismo e TDAH (BPC)",)),
    ("conta_renda", "bpc", "Quem entra na conta da renda", IMAGEM, "Renda do BPC: quem da casa entra na conta",
     ["Desenho simples de uma casa com bonecos: alguns entram na conta, outros ficam de fora.",
      "Explique com uma família de exemplo, com números pequenos.",
      "Diga que gasto com tratamento também pode ser olhado."],
     "Quero entender como é feita a conta da renda no BPC.", ("renda",), ("BPC/LOAS em geral",)),
    ("cadunico", "bpc", "CadÚnico parado", VIDEO, "CadÚnico desatualizado: o que conferir antes do pedido",
     ["Mostre a folha do cadastro com a data circulada.",
      "Explique que, antes do pedido, a família precisa atualizar no CRAS.",
      "Diga quais papéis levar."],
     "Quero saber o que fazer com o CadÚnico antes de pedir.", ("renda",), ("BPC/LOAS em geral", "BPC idoso")),
    ("so_laudo", "bpc", "Só o laudo não basta", IMAGEM, "Laudo não garante o BPC. Veja o que falta",
     ["Três cartões: laudo, renda da casa e avaliação do INSS.",
      "Deixe um ponto de interrogação nos dois últimos.",
      "Explique cada um em uma frase curta."],
     "Vi que só o laudo não basta. Quero saber o que falta.", ("renda",),
     ("Autismo e TDAH (BPC)", "Tratamento no CAPS (BPC)")),
    ("quem_cuida", "bpc", "Quem cuida o dia todo", VIDEO, "Quem cuida o dia todo vê a renda cair",
     ["Uma mulher organiza remédio, ônibus e terapia, em imagens calmas.",
      "Explique que a lei olha a renda da casa e a rotina de quem precisa de cuidado.",
      "Diga que o pedido precisa de laudo."],
     "Vi o vídeo de quem cuida. Quero entender o BPC.", ("renda",), ("Autismo e TDAH (BPC)",)),
    ("caps", "bpc", "Tratamento no CAPS", VIDEO, "Tratamento no CAPS e BPC: o que o INSS olha",
     ["O advogado mostra três cartões: laudo, tempo de tratamento e renda da casa.",
      "Explique que o tratamento de longa duração pesa na avaliação.",
      "Diga que quem já recebe outro benefício segue outra regra."],
     "Vi o vídeo sobre tratamento no CAPS. Quero saber se serve para mim.", ("ja_recebe", "renda"), ("Tratamento no CAPS (BPC)",)),
    ("sem_contribuir", "bpc", "Quem nunca pagou o INSS", VIDEO, "O BPC não exige ter pago o INSS",
     ["O advogado segura uma carteira de trabalho em branco.",
      "Explique que o BPC não pede contribuição: pede deficiência ou 65 anos, e renda baixa.",
      "Mostre as condições na mesma tela."],
     "Quero entender o BPC para quem nunca pagou o INSS.", ("sem_inss",), ("BPC/LOAS em geral", "BPC idoso")),
    ("negado_renda", "bpc", "BPC negado pela renda", VIDEO, "BPC negado pela renda: o que dá para conferir",
     ["Uma carta de exemplo com a linha “renda” marcada.",
      "Explique o que conferir: quem entrou na conta, gastos com saúde, dados errados no cadastro.",
      "Diga para separar a carta antes de chamar."],
     "Vi o vídeo do BPC negado pela renda. Quero entender o que dá para conferir.", ("renda",), ("BPC/LOAS em geral",)),
    ("idoso_65", "bpc", "65 anos sem aposentadoria", VIDEO, "65 anos completos, sem aposentadoria e com renda baixa",
     ["Uma senhora ou um senhor à mesa da cozinha, com documentos. Foto real, luz do dia.",
      "Fale devagar, uma condição por vez: idade, não ter aposentadoria, renda da casa.",
      "Diga que filhos podem ajudar com os papéis."],
     "Quero entender o BPC para quem já fez 65 anos.", ("ja_recebe", "renda"), ("BPC idoso",)),
    ("maternidade", "maternidade", "Mãe sem emprego no parto", VIDEO, "Mãe sem emprego quando o bebê nasceu: entenda a regra",
     ["Mãe com o bebê no colo, sem mostrar o rosto da criança, e uma carteira de trabalho na mesa.",
      "Explique que quem saiu do emprego há pouco pode continuar coberta por um tempo.",
      "Diga que o INSS olha a ligação com ele na data do parto."],
     "Vi o vídeo da mãe sem emprego. Quero saber se serve para mim.", ("sem_inss",), ("Salário-maternidade",)),
    ("maternidade_prazo", "maternidade", "Quem não pediu na época", VIDEO, "Salário-maternidade não pedido na época: veja o prazo",
     ["Um álbum de fotos do bebê e uma linha do tempo.",
      "Explique até quando dá para pedir depois do nascimento.",
      "Diga para quem não é: quem já recebeu por aquele filho."],
     "Quero saber se ainda dá para pedir depois do parto.", ("ja_recebe",), ("Salário-maternidade",)),
    ("extrato", "aposentadoria", "O tempo que não aparece", VIDEO, "Trabalhou registrado e o tempo não aparece no INSS",
     ["Um extrato de exemplo no celular, ao lado de uma carteira antiga, com um período marcado.",
      "Explique por que o período some e o que serve de prova.",
      "Diga para conferir antes de pedir a aposentadoria."],
     "Quero conferir se falta tempo no meu extrato.", ("ja_recebe",), ()),
    ("antes_de_pedir", "aposentadoria", "Antes de pedir, confira", VIDEO, "Três coisas para conferir antes de pedir a aposentadoria",
     ["Uma lista na tela: vínculos, salários, tempo especial ou rural.",
      "Uma frase de explicação para cada item.",
      "Diga para quem é: quem está a poucos anos de pedir."],
     "Quero conferir antes de pedir a aposentadoria.", ("ja_recebe",), ()),
    ("depois_da_mensagem", "todos", "O que acontece depois", VIDEO, "O que acontece depois que você manda mensagem",
     ["Quatro passos na tela: as perguntas, a resposta clara, os documentos, a decisão da pessoa.",
      "Mostre o rosto de quem atende.",
      "Diga em que horário alguém responde."],
     "Quero entender como funciona antes de decidir.", ("so_abriu", "nao_quis"), ()),
    ("conferir_oab", "todos", "Como conferir o advogado", VIDEO, "Como conferir se o advogado é de verdade",
     ["Mostre no celular a consulta pública da OAB.",
      "Diga o número da sua inscrição e onde a pessoa digita.",
      "Lembre que o pedido no INSS pode ser feito pelo Meu INSS ou pelo 135."],
     "Conferi e quero tirar uma dúvida.", ("so_abriu", "nao_quis"), ()),
]
IDEIAS: dict[str, dict[str, Any]] = {
    codigo: {"beneficio": ben, "assunto": assunto, "formato": formato, "gancho": gancho, "roteiro": [*passos, FECHO],
             "mensagem": mensagem, "filtra": filtra, "irma": irma}
    for codigo, ben, assunto, formato, gancho, passos, mensagem, filtra, irma in _BANCO}


def do_beneficio(beneficio: str) -> dict[str, dict[str, Any]]:
    return {k: v for k, v in IDEIAS.items() if v["beneficio"] in (beneficio, "todos")}


def profissao(area: str, chamado: str) -> dict[str, Any]:
    """Ideia montada com a área de trabalho que mais aparece nas conversas do cliente."""
    return {"beneficio": "aa", "assunto": f"Profissão: {area.lower()}", "formato": VIDEO,
            "gancho": f"{chamado}: quando a limitação do acidente atrapalha o serviço",
            "roteiro": ["Comece chamando a profissão pelo nome, com a ferramenta ou o uniforme na cena.",
                        "Mostre um exemplo do serviço: subir escada, carregar peso, segurar a ferramenta.",
                        "Diga as condições: acidente, limitação que ficou e carteira assinada na época.", FECHO],
            "mensagem": "Vi o vídeo da minha profissão. Quero saber se serve para mim.", "filtra": ("sem_inss",), "irma": ("Profissão específica",)}
