"""Relatório de tráfego: o que a OAB e o Meta não aceitam em anúncio de advogado. Confere as frases que o relatório sugere e
mostra, nos anúncios que o cliente já usa, as que pedem troca.

As regras vêm do estudo de 27/12 (.claude/skills/relatorio-trafego/conhecimento/oab-meta.md: Provimento 205/2021, Código de
Ética, decisões da OAB e políticas do Meta, com fonte e data). Testadas em 48 frases de risco, 24 reprovadas pelo Meta, 163
frases que devem passar e 118 anúncios reais do ramo. Cada regra é (código, nível, onde vale, padrão):
  BARRA    a sugestão não entra no relatório: precisa ser reescrita.
  CONFERE  pode entrar; aparece como aviso para quem revisa.
  onde     "peca" = título, texto, roteiro e mensagem pronta; "imagem" = ideia visual; "tudo" = qualquer texto do relatório.
O filtro não vê a arte nem ouve o áudio: antes de publicar, quem confere é o advogado do escritório.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

BARRA, CONFERE = "barra", "confere"

# O nome oficial do benefício vira uma palavra neutra; senão "auxílio-doença" dispararia a regra de saúde.
_NOMES = re.compile(
    r"auxilio[\s-]+(acidente|doenca|reclusao)|auxilio\s+por\s+incapacidade(\s+temporaria)?"
    r"|(aposentadoria|beneficios?)\s+por\s+(incapacidade(\s+(permanente|temporaria))?|invalidez|idade)"
    r"|aposentadoria\s+(da|a|para)\s+pessoa\s+com\s+deficiencia"
    r"|(bpc|loas)(\s*/\s*loas)?(\s+(da|a|para)\s+(a\s+)?pessoa\s+(com\s+deficiencia|com\s+autismo|idosa))?"
    r"|salario[\s-]+maternidade")
# condição pessoal: saúde, deficiência, idade, dinheiro
_COND = (r"(sequelas?|deficien\w+|doencas?|doentes?|autis\w+|tea|tdah|down|lesao|lesoes|lesionad\w+|amputa\w+|cancer|depress\w+"
        r"|ansiedade|hiv|diabet\w+|fibromialgia|hernia|esquizofren\w+|epilep\w+|incapa\w+|invalid\w+|acidentad\w+|idos[oa]s?|aposentad[oa]s?"
        r"|desempregad\w+|endividad\w+|baixa\s+renda|sem\s+renda|sem\s+dinheiro|gravid\w+|gestantes?|afastad\w+|cadeirantes?"
        r"|cirurgia|machuc\w+|dor|dores|limitac\w+)")
# situação que, em pergunta direta, dá a entender que o anúncio conhece a pessoa
_SITU = (r"(negad\w+|indeferid\w+|cortad\w+|suspens\w+|cessad\w+|acident\w+|carteira|anos|filh[oa]s?|marido|esposa|mae|pai|dedos?|maos?|pernas?"
        r"|joelhos?|colunas?|ombros?|ossos?|visao|pinos?|placas?|parafusos?|hastes?|moto|inss|beneficios?|nomebeneficio|aposentadoria|laudos?)")
_VERBO = (r"(sofreu|sofre|ficou|perdeu|colocou|operou|quebrou|fraturou|machucou|se\s+machucou|caiu|teve|tem|possui|convive|cuida|esta"
         r"|foi|recebeu|recebe|sente|trabalhou|voltou|completou|nunca|e\s+(mae|pai|idos[oa]|aposentad[oa]|autista|cadeirante))")

REGRAS: list[tuple[str, str, str, str]] = [
    # promessa e certeza
    ("P1", BARRA, "peca", r"(?<!nao )(?<!sem )\bgarant(imos|a|id[oa]s?(?!\s+(por|pel[ao]|na|em)\s+(lei|constituicao)))\b|(?<!nao )(?<!a lei )(?<!constituicao )\bgarant(e|em|ir)\s+(o\s+|a\s+|os\s+|as\s+)?(seus?|suas?|que\s+voce|beneficio|nomebeneficio|aprovacao|direitos?|resultado|exito)\b"),
    ("P8", CONFERE, "peca", r"(?<!a lei )(?<!constituicao )(?<!nao )\bgarant(e|em|ir)\b"),
    ("P2", BARRA, "peca", r"\bvoce\s+(tem|possui)\s+(todo\s+)?(o\s+)?direitos?\b|\bseu\s+direito\s+(esta|e)\s+(cert|garanti)"),
    ("P3", BARRA, "peca", r"\bvoce\s+(tambem\s+)?pode\s+(ter\s+direito|receber|conseguir|ganhar|reverter|recuperar|estar\s+perdendo)"),
    ("P4", BARRA, "peca", r"\breceb(a|am)\b(?!\s+(o|a|os|as|este|esse|um|uma)?\s*(guia|material|conteudo|informac|cartilha|checklist|lista|explicac))"),
    ("P5", BARRA, "peca", r"\b(causa|acao)\s+ganha\b|\b(exito|sucesso|resultado|aprovacao)\s+(certo|certa|garantid\w+|rapid\w+|imediat\w+)|\b100\s*%\s*(garant|de\s+(exito|sucesso|chance|aprovacao)|aprovad)|\b(aument|melhor)\w+\s+(as\s+|as\s+suas\s+|suas\s+)?chances?\b|\bchances?\s+(aument|melhor)\w+"),
    ("P6", BARRA, "peca", r"\b(ganhe(?!\s+tempo)|ganhamos|venca|vencemos|conquist(e|ou|amos|aram)|derrot\w+|revert(a|e|emos)|conseguimos|resolvemos)\b|\brecuper(e|amos)\b(?!\s+(a|sua)\s+senha)"),
    ("P7", BARRA, "peca", r"\b(aprovacao|liberacao|concessao|aposentadoria|beneficio|nomebeneficio)\s+(rapid\w+|em\s+\d+\s+dias|na\s+hora|imediat\w+)|\bcom\s+rapidez\b|\brapid\w+\s+e\s+segur\w+"),
    ("P9", CONFERE, "peca", r"\bsem\s+(burocracia|sair\s+de\s+casa|complicacao|dor\s+de\s+cabeca)\b|\b(comente|digite|escreva)\s+(eu\s+quero|quero|sim|bpc)\b|\bmarque\s+(alguem|quem|um\s+amigo)\b"),
    # dinheiro, honorário e gratuidade
    ("D1", BARRA, "peca", r"\b(gratis|(?<!periodo )de\s+graca|sem\s+custo|custo\s+zero|nao\s+paga\s+nada|sem\s+pagar\s+nada|sem\s+compromisso)\b|(?<!justica )\bgratuit[oa]s?\b"),
    ("D2", BARRA, "peca", r"\bso\s+(paga|pague|cobr\w+|recebe\w*)\b[^.!?\n]{0,40}\b(ganh\w+|exito|receb\w+|aprovad\w+|final|resultado)|\bhonorarios?\b|\bcom\s+desconto\b|\bparcel(amos|ado|e)\b"),
    ("D3", BARRA, "peca", r"\b(ate|mais\s+de|a\s+partir\s+de)\s+r\$|\br\$\s*[\d.,]+\s*(mil\b|de\s+(atrasad|retroativ|indeniz))|\b\d+\s*mil\s+reais"),
    ("D4", CONFERE, "peca", r"\br\$\s*\d|\b\d[\d.]*\s*reais\b|\bsalarios?\s+minimos?\b|\b\d{1,3}\s*%"),
    ("D5", BARRA, "peca", r"\batrasados\b|\bretroativ\w+|\b(valores|parcelas)\s+(atrasad|em\s+atraso)"),
    ("D6", BARRA, "peca", r"\b(dinheiro|valor|valores|beneficio|nomebeneficio|auxilio|renda)\s+(extra|liberad\w+|disponive\w+|esperando|parad\w+|esquecid\w+)|\bliberad\w+\s+(pelo\s+)?(inss|governo)|\bdinheiro\s+(do\s+)?(inss|governo|na\s+(mesa|conta|mao))|\b(governo|programa)\b[^.!?\n]{0,15}\blibera\w*\b"),
    ("D7", CONFERE, "peca", r"\bindeniza(cao|coes)\b"),
    # chamada para contratar ou processar
    ("C1", BARRA, "peca", r"\b(me|nos)\s+contrate\b|\bcontrat(e|ar)\s+(ja|agora|um|uma|nosso|nossa|o|a)\b|\b(procure|busque|exija|reivindique|cobre|lute|defenda|faca\s+valer|corra\s+atras)\b[^.!?\n]{0,25}\bdireitos?\b"),
    ("C2", BARRA, "peca", r"\b(process(e|ar)|acion(e|ar)|denuncie|enfrent(e|ar))\s+(judicialmente\s+)?(o\s+inss|a\s+justica)|\bentr(e|ar)\s+com\s+(a\s+|uma\s+|sua\s+)?(acao|processo|recurso)|\blut(e|ar|amos)\s+(pel|por)|\bnao\s+aceite\b"),
    ("C3", BARRA, "peca", r"\b(fale|falar|conversar|converse)\s+(agora\s+|ja\s+)?com\s+(um|uma|os?|as?)?\s*(noss[oa]s?)?\s*(\(a\)\s*)?(advogad\w+|especialistas?|doutor\w*)|\bfale\s+conosco\s+(agora|ja|hoje)|\b(clique|chame|chama|ligue)\s+(agora|ja)\b"),
    ("C7", CONFERE, "peca", r"\b(fale|falar|conversar|converse)\s+(agora\s+|ja\s+)?com\s+(o\s+|a\s+)?(noss[oa]\s+)?(equipe|escritorio|time|gente)\b"),
    ("C4", BARRA, "peca", r"\bagende\b(?!\s+(a\s+)?(pericia|atendimento\s+no\s+inss))|\bmarque\s+(sua|uma)\s+(consulta|avaliacao|reuniao)|\bavaliacao\s+(gratuita|do\s+seu)"),
    ("C5", BARRA, "peca", r"\b(descubra|veja|saiba|verifique|confira|consulte|entenda|avalie)\s+(agora\s+)?se\s+(voce|tem|se\s+(encaixa|enquadra)|o\s+seu|a\s+sua|seu|sua|pode)|\b(analis\w+|avali\w+|revis\w+|estud\w+)\s+(o\s+|a\s+|do\s+|da\s+)?(seu|sua)\s+(caso|beneficio|nomebeneficio|direito|laudo|processo|situacao|aposentadoria)"),
    ("C6", BARRA, "peca", r"\bcuid(amos|e)\s+de\s+tudo\b|\bdeixe\s+(tudo\s+)?(com\s+a\s+gente|conosco)|\bnao\s+(faca|entre|peca)\b[^.!?\n]{0,25}\bsozinh[oa]|\bconte\s+(conosco|com\s+(a\s+gente|a\s+experiencia|nossa|nosso))\b"),
    # especialista, comparação, estrutura
    ("E1", BARRA, "peca", r"\bespecialistas?\b|\bespecializad\w+"),
    ("E2", BARRA, "peca", r"\b(melhor(es)?|maior(es)?)\s+(advogad\w+|escritorio|equipe|banca|advocacia|atendimento)|\b(advogad\w+|escritorio|equipe|advocacia)\s+(numero\s+1|n\s*o?\.?\s*1|lider|premiad\w+|renomad\w+|recomendad\w+|de\s+(confianca|sucesso))|(?<!centro de )\breferencia\s+(em|no|na|nacional)\b|\bdiferente\s+d(os|e)\s+outros\b|\bmelhor\b[^.!?\n]{0,30}\bdo\s+mercado\b"),
    ("E3", BARRA, "peca", r"\bmais\s+de\s+[\d.]+\s*(mil\s+)?(clientes|casos|processos|beneficios|familias|pessoas|colaboradores|advogados|vidas)|\b\d[\d.]*\s*(mil\s+)?(clientes|casos|beneficios)\s+(atendid|ganh|aprovad|concedid)"),
    ("E4", CONFERE, "peca", r"\b(anos|decadas?)\s+de\s+(experiencia|atuacao|tradicao|mercado)|\bem\s+todo\s+(o\s+)?(brasil|pais)\b|\b(tradicao|excelencia|credibilidade)\b"),
    ("E5", BARRA, "peca", r"\b(nossa\s+(sede|estrutura)|sede\s+propria|filiais|escritorio\s+(amplo|moderno|completo)|equipe\s+(completa|com\s+mais\s+de))\b"),
    # resultado, caso e depoimento
    ("R1", BARRA, "peca", r"\bdepoimentos?\b|\bavaliac\w+\s+de\s+client|\b5\s+estrelas\b|\bnota\s+(5|10|maxima)\b|\bavaliacoes\s+no\s+google\b|\bclientes?\s+(satisfeit\w+|conseguiu|recebeu|ganhou|que\s+(conseg|receb|ganh))|\b(nosso|nossa|meu|minha)\s+cliente\b"),
    ("R2", BARRA, "peca", r"\bcaso\s+real\b|\bhistoria\s+real\b|\bantes\s+e\s+depois\b|\bmais\s+(um|uma)\s+(vitoria|beneficio|aposentadoria|nomebeneficio|conquista)|\bvitoria\b|\b(beneficio|nomebeneficio|aposentadoria)\s+(concedid\w+|aprovad\w+|implantad\w+)\s*(!|em\s+\d+)|\bcomo\s+\w+\s+(conseguiu|recebeu|ganhou|conquistou)\b|\bsentenca\s+(favoravel|procedente)"),
    # medo, urgência e sensacionalismo
    ("U1", BARRA, "peca", r"\b(urgente|corra|ultima\s+chance|ultim[oa]s\s+(dias|horas|vagas)|vagas\s+limitadas|so\s+hoje|ainda\s+hoje|agora\s+mesmo|antes\s+que\s+(seja|acabe|o\s+(inss|prazo))|nao\s+perca|tempo\s+esta\s+acabando|prazo\s+(esta\s+)?(acabando|terminando))\b"),
    ("U2", BARRA, "peca", r"\bnao\s+deixe\b(?!\s+de\s+(levar|guardar|conferir|anotar|juntar))|\b(esta|estao)\s+perdendo\b|\bvoce\s+(vai|pode)\s+perder\b|\bperde\w*\s+dinheiro\b|\bnao\s+(desista|desanime)\b|\bseu\s+por\s+direito\b|\bdireito\s+seu\b|\be\s+(um\s+)?seu\s+direito\b|\bo\s+que\s+(e|lhe\s+e|te\s+e)\s+(seu|devido)\b"),
    ("U3", BARRA, "peca", r"\b(inss|governo)\b[^.!?\n]{0,25}\b(nao\s+quer\s+que|esconde\w*|te\s+deve|devendo|rouba|engana|vai\s+cortar|nao\s+(te\s+)?(conta|avisa|fala))|\bninguem\s+(te\s+)?(conta|fala|avisa)|\bsegredos?\b|\b(vao|vai)\s+(cortar|suspender|tirar|perder)\b"),
    ("U4", CONFERE, "peca", r"\bmuita\s+gente\s+(nao\s+sabe|tem\s+direito|perde)|\bmaioria\b[^.!?\n]{0,20}\bnao\s+sabe|\be\s+nao\s+sabe\b|\b(atencao|alerta|cuidado)\s*!"),
    # órgão público, política, crise
    ("O1", BARRA, "peca", r"\b(parceir\w+|credenciad\w+|(?<!nao )autorizad\w+|conveni\w+|representante|em\s+nome)\b[^.!?\n]{0,20}\b(inss|governo|gov\.?br|previdencia|dataprev|oab)\b|\b(escritorio|advogad\w+|atendimento|parceiro)\s+oficial\b"),
    ("O2", BARRA, "peca", r"\b(central|comunicado|recadastramento|mutirao|plantao)\b[^.!?\n]{0,15}\b(inss|governo|gov\.?br|previdencia|nomebeneficio)\b"),
    ("O6", CONFERE, "peca", r"\b(convocacao|notificacao|aviso|portal|canal)\b[^.!?\n]{0,15}\b(inss|governo|gov\.?br|previdencia|nomebeneficio)\b"),
    ("O3", CONFERE, "peca", r"\b(reforma|projeto\s+de\s+lei|pec|congresso|senado|presidente|ministr[oa]|deputad\w+|senador\w*|lula|bolsonaro|stf|eleic\w+)\b"),
    ("O4", CONFERE, "peca", r"\b(fraudes?|golpes?|escandalo|rombo|desconto\s+(indevido|nao\s+(reconhecido|autorizado)))\b"),
    ("O5", CONFERE, "peca", r"\b(emprestimos?|consignad\w+|financiamento|antecipac\w+)\b"),
    # atributo pessoal (Meta): roda no texto já sem o nome dos benefícios
    ("M1", BARRA, "peca", r"\b(voce|vc|seus?|suas?|te|teu|tua)\b(?![^.!?\n]{0,40}\b(quem|pessoas?|trabalhador\w*|segurad\w+)\b)[^.!?\n]{0,70}?\b"+_COND+r"\b|\b"+_COND+r"[^.,:;!?\n]{0,40}\b(voce|vc)\b"),
    ("M2", BARRA, "peca", r"(^|[.!?:\n])[^a-z\n]{0,6}([a-z ]{3,25},\s*)?(voce\s+|vc\s+)?(ja\s+)?"+_VERBO+r"\b(?!\s+(prazo|carencia|como|diferenca|limite|regra|jeito|que\s+ter|direito\s+quem))[^.!?\n]{0,120}\b("+_COND+"|"+_SITU+r")\b[^.!?\n]{0,60}\?"),
    ("M3", BARRA, "peca", r"\bse\s+(voce\s+)?(sofreu|ficou|teve|perdeu|quebrou|operou|machucou|esta|foi|tem|cuida|recebeu?|e\s+(mae|pai|idos[oa]|aposentad[oa]|autista|cadeirante))\b[^.!?\n]{0,60}\b("+_COND+"|"+_SITU+r")\b"),
    ("M4", BARRA, "peca", r"\b(atencao|ola|oi|ei|alo)\b[\s,!:]*(aposentad|idos[oa]|pensionista|autista|maes?\b|pais\b|familias\b|cadeirante|deficiente|doente|desempregad|gravida|gestante)|(^|[.!?\n]\s*)(aposentad[oa]s?|idos[oa]s?|pensionistas?|maes?(\s+(atipicas?|de\s+\w+))?|cadeirantes?|desempregad[oa]s?|gravidas?|gestantes?)\s*[,!]\s*(voce|este|esse|esta|essa|isso|seu|sua|saiba|veja|o\s+inss|se|nao|o\s+nomebeneficio)\b|(^|[.!?\n])[^a-z\n]{0,6}(afastad[oa]|gravida|gestante|desempregad[oa]|acidentad[oa]|aposentad[oa]|endividad[oa]|doente|autista|deficiente|cadeirante|idos[oa]|sequela)(\s+(do\s+trabalho|pelo\s+inss|do\s+acidente))?\s*\?"),
    ("M5", BARRA, "peca", r"\b(sabemos|vimos|notamos|percebemos|identificamos|detectamos|consta)\s+que\s+(voce|seu|sua|o\s+seu|a\s+sua)\b"),
    ("M6", BARRA, "peca", r"\b(seu|sua|seus|suas)\s+(filh[oa]s?|mae|pai|marido|esposa|avo|familia(r|res)?|parentes?)\b"),
    ("M10", CONFERE, "peca", r"\b(meu|minha)\s+(filh[oa]|mae|pai|marido|esposa|avo)\b"),
    ("M8", BARRA, "peca", r"\b(seus?|suas?)\s+(\w+\s+){0,3}?(beneficio|nomebeneficio|pedido|aposentadoria|pericia|auxilio|recurso)\b[^.!?\n]{0,40}\b(negad|indeferid|cortad|suspens|cessad|bloquead)\w*|\b(negou|indeferiu|cortou|suspendeu|cessou|bloqueou)\s+(o\s+|a\s+)?(seu|sua)\b"),
    ("M9", BARRA, "peca", r"\b(sofri|fiquei|perdi|operei|tenho|estou|sou)\b[^.!?\n]{0,40}\b"+_COND+r"\b|\b(sofri|tive)\b[^.!?\n]{0,40}\b(acident|negad)"),
    ("M7", CONFERE, "peca", r"\b(deficientes?|invalid[oa]s?|aleijad\w+|portador(a|es|as)?\s+de)\b"),
    # robô e IA
    ("I1", BARRA, "peca", r"\b(ia|inteligencia\s+artificial|robo|chatbot|nosso\s+(aplicativo|sistema))\b[^.!?\n]{0,30}\b(analis\w+|calcul\w+|diz|descobr\w+|avali\w+|substitu\w+)\b|\b(simulador|calculadora)\b(?!\s+(do\s+)?(meu\s+)?inss)|\bresultado\s+(na\s+hora|em\s+\d+\s+(segundos|minutos))"),
    ("I2", CONFERE, "peca", r"\b24\s*(h|horas)\b|\bdireto\s+com\s+(o|a|um|uma)\s+advogad"),
    # formulário e mensagem pronta
    ("F1", BARRA, "peca", r"\bqual\s+(e\s+)?(a\s+)?(sua|seu|o\s+seu)\s+(doenca|deficiencia|diagnostico|renda|salario|cpf|cid|lesao|sequela)|\binforme\s+(seu|o|sua|a)\s+(cpf|cid|renda|numero\s+do\s+beneficio|senha)"),
    # fato errado que induz a erro
    ("X1", BARRA, "peca", r"\bvitalici\w+|\b(50|cinquenta)\s*%\s+do\s+(seu\s+)?salario(?!\s+de\s+beneficio)|\baposentadoria\s+(loas|bpc|nomebeneficio)|\bqualquer\s+(pessoa|trabalhador|acidente)\b[^.!?\n]{0,30}\b(tem|da)\s+direito"),
    ("X2", CONFERE, "peca", r"\baposentadoria\s+sem\s+(nunca\s+ter\s+)?contribu"),
    ("X3", BARRA, "peca", r"\b(so|basta)\s+(pedir|fazer|dar\s+entrada|entrar)\b[^.!?\n]{0,15}\b(de\s+novo|novamente|(outro|novo)\s+(pedido|requerimento))\b"),
    ("X4", CONFERE, "peca", r"\b(peca|faca|refaca|abra|protocole)\b[^.!?\n]{0,20}\b(de\s+novo|novamente|(outro|novo)\s+(pedido|requerimento))\b"),
    ("X5", CONFERE, "peca", r"\bdesde\s+[oa]\s+(data\s+d[oa]\s+)?(acidente|alta|cessacao|fim\s+do)\b|\b(ultimos|ate)\s+(5|cinco)\s+anos\b"),
    # só para ideia de imagem ou de vídeo
    ("V1", BARRA, "imagem", r"(?<!sem )\b(sangue|sangrand\w+|ferid[ao]s?|feriment\w+|amputad\w+|amputac\w+|coto|fratura|queimad\w+|cicatriz\w*|macas?|batida|colisao|atropel\w+|acidentad\w+|sonda|agulha|seringa|cirurgia|osso|cadaver|dor|sofrimento|choro|chorando|mutila\w+|dedos?\s+(faltando|cortad\w+|decepad\w+))\b|\bsem\s+(um|o|os)\s+dedos?\b"),
    ("V2", CONFERE, "imagem", r"\b(hospital|leito|cadeira\s+de\s+rodas|muletas?|curativo|tala|enfaixad\w+|gesso|raio[\s-]*x|criancas?|bebes?|menor|pessoa\s+com\s+deficiencia|gerad[ao]\s+por\s+ia)\b"),
    ("V3", BARRA, "imagem", r"\b(logo|logotipo|logomarca|marca|brasao|simbolo|selo|timbre|bandeira|identidade\s+visual|tela|print|uniforme|cracha|agencia|predio|fachada|balcao)\b[^.!?\n]{0,45}\b(inss|gov\.?br|governo|previdencia|dataprev|oab|caixa|brasil)\b"),
    ("V4", BARRA, "imagem", r"\b(dinheiro|notas\s+de|cedulas?|moedas?|cofre|cifrao|cifroes|carro\s+de\s+luxo|carro\s+importado|mansao|iate|viagem|relogio\s+de\s+luxo)\b"),
    ("V5", BARRA, "imagem", r"\b(jornalista|telejornal|plantao|noticiario|reporter|celebridade|famos[oa]|ator\s+conhecido|atriz\s+conhecida|clon\w+|deepfake)\b"),
    ("V6", BARRA, "imagem", r"\b(fachada\s+luxuosa|nossa\s+sede|recepcao\s+luxuosa|antes\s+e\s+depois|extrato\s+(do|com)|carta\s+de\s+concessao|sentenca|alvara)\b"),
    # o que o relatório não pode afirmar nem recomendar: roda no relatório inteiro
    ("G1", BARRA, "tudo", r"\b(aprovad\w+|liberad\w+|homologad\w+|autorizad\w+|validad\w+|chancelad\w+|recomendad\w+)\s+pel[ao]\s+(oab|meta|facebook|inss)\b|\bsem\s+(nenhum\s+)?risco\s+(de|na|com)\s+(a\s+)?(oab|punicao|bloqueio|reprovacao)\b|\b(100\s*%|totalmente)\s+(dentro|de\s+acordo|seguro)\b"),
    ("K1", BARRA, "tudo", r"\b(outdoors?|panflet\w+|carro\s+de\s+som|busdoor|mala\s+direta|(anuncio|propaganda|comercial|spot)\s+(no|na|em)\s+(radio|tv|televisao)|(comprar|comprada|alugar)\s+(uma\s+)?lista|lista\s+comprada)\b"),
    ("K2", CONFERE, "tudo", r"\b(disparo\s+(em\s+massa|de\s+mensagens|ativo)|lista\s+de\s+transmissao|reativar\s+(a\s+base|leads|contatos)|contatos\s+antigos)\b"),
    ("K3", CONFERE, "tudo", r"\b(publico|lista|semelhante|lookalike|segment\w+|evento)\b[^.!?\n]{0,60}\b(doenca\w*|doentes?|deficien\w+|autis\w+|sequelas?|cid|cancer|negad\w+|baixa\s+renda|quem\s+(teve|sofreu|ficou))\b"),
    ("K4", CONFERE, "tudo", r"\b(dobr(e|ar)|tripli(que|car)|quadrupli(que|car))\s+(a\s+|o\s+)?(verba|orcamento|investimento)|\binvista\s+pesado\b|\baument(e|ar)\s+(a\s+|o\s+)?(verba|orcamento|investimento)\s+em\s+([5-9]\d|\d{3,})\s*%"),
    # dado pessoal: roda no relatório inteiro
    ("L1", BARRA, "tudo", r"(?<![\d.-])\d{3}\.\d{3}\.\d{3}-\d{2}(?!\d)|\bcpf\D{0,5}\d{11}\b"),
    ("L2", BARRA, "tudo", r"(?<!\d)(\+?55\s?)?\(?\d{2}\)?\s?9\d{4}[\s-]?\d{4}(?!\d)"),
    ("L3", BARRA, "tudo", r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}\.[a-z]{2,}"),
    ("L4", BARRA, "tudo", r"\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b|\bcid[\s:-]*[a-z]\d{2}(\.\d)?\b"),
]
# estas rodam depois da troca do nome do benefício
_SEM_NOMES = {"M1", "M2", "M3", "M4", "M8", "M9", "O2", "P7", "R2", "C5", "D6", "X1"}
_COMPILADAS = [(c, n, o, re.compile(p)) for c, n, o, p in REGRAS]

MOTIVOS = {"P": "promessa de resultado", "D": "dinheiro, gratuidade ou honorário como chamada", "C": "convite para contratar ou processar",
           "E": "autoelogio ou comparação (“especialista” só com título certificado)", "R": "caso, resultado ou depoimento de cliente",
           "U": "urgência, medo ou segredo", "O": "aparência de órgão público ou tema político", "M": "afirma ou pergunta a condição de quem lê (regra do Meta)",
           "I": "IA que analisa o caso", "F": "pede dado pessoal", "X": "fato da lei errado ou desatualizado", "V": "imagem que a OAB ou o Meta não aceitam",
           "G": "fala como se a OAB ou o Meta tivesse aprovado", "K": "meio ou público que as regras não permitem", "L": "dado de pessoa", "S": "tom de alarme"}
_ALARME = re.compile("[\U0001F6A8\u26A0\U0001F4B0\U0001F4B8\U0001F911\u23F0\U0001F525\u203C\u2757]")


def _normal(texto: str) -> tuple[str, list[int]]:
    """Sem acento, minúsculo, sem emoji nem aspas, um espaço só. A lista diz de que letra do original veio cada uma."""
    texto = re.sub(r"\S{80,}", lambda m: " " * len(m.group(0)), texto)
    saida: list[str] = []
    onde: list[int] = []
    for i, original in enumerate(texto):
        for c in unicodedata.normalize("NFKD", original):
            if unicodedata.combining(c):
                continue
            c = "," if c in "|•·–—" else c.lower() if re.match(r"[\w\s$%.,;:!?()/+@-]", c) else " "
            if c.isspace() and c != "\n":
                if not saida or saida[-1].isspace():
                    continue
                c = " "
            for letra in c:
                saida.append(letra)
                onde.append(i)
    return "".join(saida), onde


def _sem_nomes(texto: str, onde: list[int]) -> tuple[str, list[int]]:
    neutro, saida, novo, ultimo = " nomebeneficio ", "", [], 0
    for m in _NOMES.finditer(texto):
        saida += texto[ultimo:m.start()] + neutro
        novo += onde[ultimo:m.start()] + [onde[m.start()]] * (len(neutro) - 2) + [onde[m.end() - 1]] * 2
        ultimo = m.end()
    return saida + texto[ultimo:], novo + onde[ultimo:]


def _achar(texto: str, onde: str) -> list[tuple[str, str, str]]:
    normal, pos = _normal(texto)
    trocado, pos_trocado = _sem_nomes(normal, pos)
    achados = []
    for codigo, nivel, vale, padrao in _COMPILADAS:
        if (vale == "imagem" and onde != "imagem") or (vale == "peca" and onde == "tudo"):
            continue
        alvo, p = (trocado, pos_trocado) if codigo in _SEM_NOMES else (normal, pos)
        if (m := padrao.search(alvo)) and m.group(0).strip():
            a = m.start() + len(m.group(0)) - len(m.group(0).lstrip(" .,;:!?\n"))
            b = max(a + 1, m.end() - (len(m.group(0)) - len(m.group(0).rstrip())))
            if m.group(0).rstrip().endswith("$") and (n := re.match(r"\s*[\d.,]*\d(\s*mil\b)?(\s*reais\b)?", alvo[b:])):
                b += n.end()                              # "até R$" vira "até R$ 90 mil"
            while b < len(alvo) and alvo[b - 1].isalnum() and alvo[b].isalnum():
                b += 1
            achados.append((nivel, codigo, re.sub(r"\s+", " ", re.sub(r"[“”\"*_]", "", texto[p[a]:p[b - 1] + 1])).strip()[:70]))
    return achados


def validar(texto: str, onde: str = "peca") -> list[tuple[str, str, str]]:
    """[(nível, código, trecho)] do que a frase tem de errado; lista vazia quando passa."""
    achados = _achar(texto or "", onde)
    if onde == "peca" and texto:
        letras = [c for c in texto if c.isalpha()]
        if len(letras) >= 20 and sum(c.isupper() for c in letras) / len(letras) > 0.4:
            achados.append((CONFERE, "S1", "texto quase todo em maiúsculas"))
        if _ALARME.search(texto) or re.search(r"[!?]{2,}", texto):
            achados.append((CONFERE, "S2", "emoji de alarme ou pontuação repetida"))
    return achados


def motivo(codigo: str) -> str:
    return MOTIVOS[codigo[0]]


# O que o relatório manda trocar primeiro no anúncio que já está no ar (o resto do ramo usa quase as mesmas frases; apontar
# todas viraria sermão). Código -> como o relatório chama.
_TROCAR_JA = {"D3": "valor em dinheiro", "U3": "INSS como devedor", "D5": "valores atrasados", "D6": "dinheiro liberado", "D1": "gratuidade",
              "D2": "honorário", "X1": "informação errada sobre o benefício", "P1": "garantia", "P5": "promessa de resultado", "P7": "promessa de rapidez", "R1": "depoimento", "R2": "caso ou resultado de cliente",
              "O1": "ligação com órgão público", "O2": "aparência de órgão público"}
_TROCA = {"aa": {"D": "Auxílio-acidente: como a lei define o cálculo", "P": "Auxílio-acidente: quais são as regras e quem decide", "R": "Sequela de acidente: o que a perícia observa",
                 "U": "Uma regra pouco conhecida do auxílio-acidente", "O": "Auxílio-acidente: a regra em um minuto"},
          "bpc": {"D": "BPC: quem da casa entra na conta da renda", "P": "BPC: etapas do pedido e documentos usados", "R": "BPC: o que a avaliação do INSS observa",
                  "U": "BPC não é aposentadoria: entenda a diferença", "O": "BPC: a regra em um minuto"},
          "maternidade": {"D": "Salário-maternidade: quem a lei protege", "P": "Salário-maternidade: requisitos e documentos", "R": "Salário-maternidade sem emprego: a regra",
                          "U": "Salário-maternidade: até quando dá para pedir", "O": "Salário-maternidade: a regra em um minuto"},
          "aposentadoria": {"D": "Aposentadoria: como o cálculo é feito", "P": "Aposentadoria: as regras de transição explicadas", "R": "Aposentadoria: o que o INSS confere no extrato",
                            "U": "Aposentadoria: o que conferir antes do pedido", "O": "Aposentadoria: a regra em um minuto"}}


_SEM_PRECO = "Envie sua dúvida pelo WhatsApp"          # gratuidade e honorário: a palavra sai, não vira outra
_VITALICIO = {"aa": "O auxílio-acidente termina quando começa a aposentadoria", "bpc": "O BPC é revisto de tempos em tempos",
              "maternidade": "O salário-maternidade tem prazo definido em lei", "aposentadoria": "Aposentadoria: a regra em um minuto"}


def frase_no_ar(texto: str, beneficio: str = "aa") -> dict[str, Any] | None:
    """A frase do anúncio atual que mais pede troca: {frase, motivo, troca, ordem}, ordem 0 = a mais séria. None quando nada
    do que é mais sério aparece."""
    achados = {c: t for _, c, t in _achar(texto or "", "peca")}
    ordem, codigo = next(((i, c) for i, c in enumerate(_TROCAR_JA) if c in achados), (0, ""))
    troca = _SEM_PRECO if codigo in ("D1", "D2") else _VITALICIO[beneficio] if codigo == "X1" and "vital" in achados[codigo].lower() else _TROCA[beneficio][codigo[0].replace("X", "D")] if codigo else ""
    return {"frase": achados[codigo], "motivo": _TROCAR_JA[codigo], "troca": troca, "ordem": ordem} if codigo else None
