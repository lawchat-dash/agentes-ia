"""Extrator: lê o que o lead escreveu e devolve fatos, cada um com o trecho que prova.

É a principal defesa contra alucinação. O código confere se o trecho existe mesmo
nas mensagens do lead; fato sem prova é descartado e fica registrado.

Os campos vêm do produto do agente (pronto ou próprio).
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from app.cerebro import auxilio_acidente as aa
from app.cerebro import resposta_curta
from app.modelo import Chamada, Modelo

if TYPE_CHECKING:
    from app.cerebro.produto import Produto


REGRAS_GERAIS = """Você extrai fatos de uma conversa de WhatsApp entre um escritório de advocacia e {contexto}. \
Você não conversa com ninguém: só preenche campos.

Regras:
1. Registre apenas o que o LEAD disse. Nunca deduza, complete ou suponha. Na dúvida, não registre.
2. Para cada fato, copie em "trecho" as palavras exatas do lead que provam o fato, sem mudar nada. \
O trecho precisa existir, letra por letra, numa mensagem do lead.
3. Olhe só para as MENSAGENS NOVAS. A conversa anterior serve para entender respostas curtas \
("sim", "não", "faz uns 2 anos") à última pergunta feita.
4. Se o lead corrigir algo que já consta nos fatos conhecidos, registre o valor novo. No Auxílio-Acidente, trocar de \
acidente é correção: acidente_ano, acidente_mes e vinculo_na_data passam a ser os do acidente escolhido.
5. Não repita fato que já consta igual nos fatos conhecidos.
Quem fala por outra pessoa (mãe, filho, marido): nome é sempre de quem escreve; fatos em 1ª pessoa de quem fala por outra pessoa ("eu trabalhei 10 anos", "eu sou aposentada") não são do titular: não os grave como do titular.
Fato que desqualifica não se grava a partir da descrição de imagem ou PDF ("[O lead enviou uma imagem... O que dá para ver:]", "[O lead enviou o documento...]"); só pelo que o lead escreveu ou falou.
6. Cuidado com o tempo do verbo: o que vale hoje é diferente do que valia na época do fato.
7. Se nada novo foi dito, devolva a lista de fatos vazia e todas as intenções como false.
A mensagem pronta do anúncio, com ou sem código antes ("#51", "70G11 -"), não é fato: não grave condição, parentesco, \
idade nem produto a partir dela. Código ou número solto antes dela nunca é idade nem CID.
8. Data dita de forma relativa: converta usando a data de hoje que vem no conteúdo (linha "Hoje é"), só até onde a expressão \
permite saber. "Há 3 meses" ou "mês passado" dão mês e ano. "Ano passado" ou "faz uns 2 anos" dão só o ano: nunca \
preencha o mês (nem chute um). "Faz anos", sem número, não dá data nenhuma. "Hoje", "até hoje" e "hj" falando de \
dor, sequela ou benefício atual ("até hoje dói", "hoje anda de bengala", "recebo até hoje") NÃO são data de nada: \
nunca use a data de hoje como data do acidente ou da saída do emprego.
Data com números é sempre DIA/MÊS/ANO ("07/04/20" = abril de 2020). Ano com 2 dígitos: até o ano de hoje é 20xx, \
senão 19xx ("em 98" = 1998). Natal ou fim de ano = mês 12; Dia das Mães = mês 5; Dia dos Pais = mês 8; "na pandemia" = \
2020. Começo, meio ou fim do ano dá só o ano. Faixa ("1980 ou 81", "entre 2000 e 2004") = o primeiro ano. Faixa \
relativa ("faz uns 15 a 20 anos") = o meio. Se o lead não souber quando foi, preencha acidente_quando_incerto = sim só \
se esse campo estiver na lista de fatos possíveis.
9. Mensagens [áudio] são transcrição automática e podem trazer palavras trocadas pelo som: entenda pelo sentido \
(NSS/NPS/INPS = INSS; NCS = CNIS; Cate/Kátia de acidente = CAT; cardíaco/card único perto de cadastro, CRAS ou Bolsa = \
CadÚnico, nunca condição de saúde; "fichado" = carteira assinada; "encosto"/"me encostaram" = auxílio-doença). A marca \
de áudio não é pedido de áudio (quer_audio só com pedido explícito) e não faz parte do trecho: copie só as palavras \
depois dela. Se a palavra que decide o fato continuar duvidosa, não registre; fato de trava (advogado, aposentado, \
benefício que desqualifica) nunca sai de trecho sem sentido.
"""


def _descricao_dos_fatos_aa() -> str:
    linhas = []
    for chave, regra in aa.FATOS.items():
        if regra is None:
            aceita = "texto curto, nas palavras do lead"
        elif isinstance(regra, str):
            aceita = "número inteiro de " + regra[4:].replace("-", " a ")
        else:
            aceita = " | ".join(regra)
        linhas.append(f"- {chave}: {aceita}")
    return "\n".join(linhas)


GUIA_AUXILIO_ACIDENTE = f"""Fatos possíveis e valores aceitos:
{_descricao_dos_fatos_aa()}

Como preencher alguns deles:
- vinculo_na_data é a situação NA DATA DO ACIDENTE ("não trabalho" hoje é diferente de "não trabalhava" na época): \
clt (carteira assinada) | empregado_sem_registro (trabalhava para patrão ou empresa sem carteira) | desempregado | \
mei_autonomo_ci (por conta própria, MEI, bico, autônomo) | rural (roça, lavoura, agricultura familiar, pescador \
artesanal) | \
servidor_estatutario (concursado) | nunca_trabalhou | nao_sabe. {aa.GUIA_DO_VINCULO}
- tem_advogado_no_caso é só advogado cuidando DESTE caso. Advogado para outro assunto não conta.
- auxilio_doenca: {aa.GUIA_DO_AUXILIO_DOENCA}
- aposentado: {aa.GUIA_DO_APOSENTADO}
- aposentadoria_pedida: {aa.GUIA_DA_APOSENTADORIA_PEDIDA}
- ja_recebe_auxilio_acidente: {aa.GUIA_DO_JA_RECEBE}
- documento_medico: {aa.GUIA_DO_DOCUMENTO_MEDICO}
- dez_anos_contribuicao: {aa.GUIA_DOS_DEZ_ANOS}
- Mais de um acidente: as datas e o vínculo são do acidente escolhido; trocar de acidente é correção (regra 4).
- demissao_meses_antes_do_acidente: quando o lead diz há quanto tempo estava sem emprego ao sofrer o \
acidente ("uns 8 meses antes", "tinha saído fazia 1 ano" = 12).
- demissao_ha_muitos_anos: "sim" quando ele diz que saiu "faz anos", "há muito tempo", sem número.
- acidente_descricao: a mensagem pronta do anúncio ("Olá! Sofri um acidente e quero saber se tenho direito ao \
Auxílio-Acidente.") não é fato: não preencha acidente_descricao por ela.
- Datas: use acidente_mes/acidente_ano e demissao_mes/demissao_ano só com o que foi dito. \
"Em 2021" preenche só o ano. "Até hoje dói/incha/manco" fala da sequela, não é a data do acidente.
- "Fiquei X meses afastado/encostado pelo INSS" é tempo de auxílio-doença: nunca vai para demissao_*. \
"Sou registrado desde 2021" é vínculo, não demissão.

Sinais (marque só se o lead disse com as próprias palavras):
- nao_sabe_ler: diz que não sabe ler ou lê com dificuldade.
- quer_audio: pede para receber áudio.
- quer_videochamada: pede chamada de vídeo.
- cliente_antigo: diz que já é ou foi cliente DESTE escritório.
- outro_beneficio: pede outro benefício (BPC, aposentadoria, pensão...) e não o do acidente. NÃO é: a frase pronta do \
anúncio ("Quero falar com um especialista em X", com ou sem código), sozinha; vale o que o lead contar depois.
- dificuldade_assinatura: não consegue assinar o contrato (link não abre, erro, travou na selfie ou no código, a \
tela não deixa preencher um campo) ou desistiu porque achou difícil assinar.
- foto_contrato: mandou foto, print ou arquivo do contrato.
- muitas_objecoes: três ou mais objeções (golpe, honorários, família, 'vou pensar') e segue resistente. \
Reclamar que a atendente repetiu a pergunta ('já te falei', 'já respondi') NÃO é objeção.
- endereco_sem_falar: recusa passar o endereço ou desvia quando pedido.
- contrato_manual: pede contrato físico; quem assina não é pai, mãe ou tutor com guarda (procurador, avó ou tia sem \
guarda); adulto com curador ou que não consegue assinar; quem assina tem menos de 18 anos; ou não consegue assinatura \
digital de jeito nenhum. NÃO é: mãe ou pai assinando pelo filho menor; CPF da criança ainda não emitido; dificuldade \
pontual com o link.

Intenções (true só quando estiver claro nas mensagens novas):
- pediu_humano: pede uma pessoa no lugar da IA (atendente, humano, 'não quero falar com robô'). NÃO é: a mensagem pronta do anúncio ('Quero falar com um especialista em ...', 'quero mais informações'), querer conhecer o escritório pessoalmente, nem perguntar se são advogados.
- pediu_para_parar: pede para não receber mais mensagens. NÃO é: sossego só por um período ('não me incomoda no fim de \
semana') nem desistir porque achou difícil assinar.
- engano: diz que foi engano ou que não procurou o escritório.
- aceitou_honorarios: concorda de forma clara com os honorários apresentados.
- recusou: diz de forma clara que não quer seguir.
- diz_que_assinou: afirma que já assinou o contrato.
- confirmou_dados: confirma de forma clara que os dados do contrato mostrados pela IA estão certos ("sim, está certo").
- pediu_link: pede o link do contrato de novo ou diz que ele não chegou ("manda o link de novo", "perdi o link", \
"não recebi", "você enviou?"). NÃO é: não recebeu o código da ZapSign nem o benefício.

Dados do contrato (fatos nome_completo, cpf, rg, estado_civil, profissao, cep, endereco, numero_casa, complemento,
bairro, cidade, uf, email, telefone_contrato, nome_menor, cpf_menor): copie como o lead escreveu. endereco é só a rua,
sem o número; numero_casa é só o número ("S/N" se não tiver); complemento é o que vier junto do número (apto 12, \
bloco B, fundos, casa: "13 casa" = numero_casa 13 e complemento "casa"); se o lead disser que não tem complemento ("não \
tem", "só o número", "sem complemento"), complemento = "sem complemento"; uf é a sigla do estado: se o lead escrever o nome \
(Minas Gerais), converta para a sigla (MG), e nome de estado não vai para cidade; cep tem 8 dígitos (00000-000) e não \
se confunde com telefone; telefone_contrato só com DDD e número ("pode ser este do zap" = deixe vazio); email só se \
tiver @ ("não tenho" = deixe vazio, não registre). Se o lead corrigir um dado,
devolva o valor novo.
"""


def sistema_do_extrator(produto: "Produto") -> str:
    from app.cerebro import salario_minimo

    return salario_minimo.atualizar(REGRAS_GERAIS.format(contexto=produto.contexto) + "\n" + produto.guia_do_extrator())


def normalizar(texto: str) -> str:
    """Minúsculas, sem acento e sem pontuação: para comparar trechos com justiça. O NFKC antes do NFD desfaz as letras e
    números estilizados do WhatsApp ("𝐌𝐞𝐮 𝟓" vira "meu 5"; conversas reais de BPC, 01/2026: nada casava nos regex)."""
    sem_acento = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", texto))
    # 16/12 (Gasparotto, Inlead): o texto pronto veio com caracteres invisíveis de rastreio no meio ("O\u200c\u200blá")
    # e nada casava. Caractere de formatação (Cf: \u200b, \u200c, \u200d, \ufeff) sai sem virar espaço.
    sem_acento = "".join(c for c in sem_acento if unicodedata.category(c) not in ("Mn", "Cf"))
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


@dataclass
class FatoExtraido:
    chave: str
    valor: Any
    trecho: str


@dataclass
class Extracao:
    fatos: list[FatoExtraido] = field(default_factory=list)
    rejeitados: list[dict[str, Any]] = field(default_factory=list)
    sinais: list[str] = field(default_factory=list)
    intencoes: dict[str, bool] = field(default_factory=dict)
    bruto: dict[str, Any] = field(default_factory=dict)
    chamadas: list[Chamada] = field(default_factory=list)
    resolvidos: list[dict[str, Any]] = field(default_factory=list)  # fatos da resposta curta à última pergunta (código)
    falha: str | None = None        # motivo do erro do extrator de IA quando o turno seguiu sem ele (tolerar_falha)


# Fala transcrita (Acidente A03, Maternidade A02, Autismo A07, Acidente A04): a transcrição troca palavra pelo som
# ("fechada" = fichada, "NSS" = INSS, "cardíaco único" = CadÚnico) e inventa fórmula curta ("Obrigado." no lugar de
# "Não."). Só o conteúdo dos modelos (etapa e extrator) leva a marca, para eles lerem pelo sentido; entrada.novas, os
# regex, a resposta curta e as travas continuam com o texto puro. A marca nunca vai para o lead.
MARCA_AUDIO = "[áudio]"
MARCA_AUDIO_CURTO = "[áudio curto, a transcrição pode estar errada]"
_FORMULA = r"(?:muito obrigad[oa]|obrigad[oa]|muito bem|muito bom|vamos la|valeu|tchau|beijos?)"
_SO_FORMULA = re.compile(rf"^{_FORMULA}(?: {_FORMULA})*$")


def com_marca_de_audio(texto: str, de_audio: Any = ()) -> str:
    """O texto com a marca de áudio na frente quando veio de um áudio do lead (comparado sem acento nem pontuação)."""
    texto = str(texto)
    if not de_audio or texto.lstrip().startswith("[O lead enviou"):
        return texto                    # o marcador do áudio (não ouvido, encaminhado) já diz que é áudio
    normal = normalizar(texto)
    if not normal or normal not in {normalizar(str(a)) for a in de_audio}:
        return texto
    if len(normal.split()) <= 4 and _SO_FORMULA.match(normal):
        return f"{MARCA_AUDIO_CURTO} {texto}"
    return f"{MARCA_AUDIO} {texto}"


def montar_conteudo(fatos_conhecidos: dict[str, Any], historico: list[dict[str, str]], novas: list[str],
                    agora: datetime | None = None, de_audio: Any = ()) -> str:
    """Conteúdo do extrator. A data de hoje vai junto para ele converter "há 3 meses" em mês e ano.

    Ordem pensada para o cache do provedor (só vale prefixo idêntico): a conversa anterior só cresce no fim de um turno
    para o outro, então vem primeiro; o que muda a cada turno (a hora, os fatos conhecidos, as novas) vem depois."""
    from app.cerebro.contexto import linha_de_hoje

    partes = ["CONVERSA ANTERIOR (mais antiga primeiro):"]
    if historico:
        partes.extend(f"[{m['autor']}] {m['texto']}" for m in historico)
    else:
        partes.append("(nenhuma)")
    partes += ["", linha_de_hoje(agora), "", "FATOS CONHECIDOS:",
               json.dumps(fatos_conhecidos, ensure_ascii=False, sort_keys=True)]
    partes.append("\nMENSAGENS NOVAS DO LEAD:")
    # A nota do fim não transcrito é só para o modelo da etapa: o extrator não a usa como fato.
    partes.extend(f"[lead] {com_marca_de_audio(sem_nota_do_audio(texto), [sem_nota_do_audio(a) for a in de_audio])}"
                  for texto in novas)
    return "\n".join(partes)


# Trecho (já normalizado) que diz o mês: nome ou abreviação do mês, "há 3 meses", "semana passada", "03/2024".
_DIZ_O_MES = re.compile(r"\b(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|"
                        r"jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez|mes|meses|semana|semanas|dia|dias|ontem|"
                        r"anteontem|hoje|natal|fim de ano)\b|\b\d{1,2} \d{2,4}\b")   # Natal/fim de ano = 12 (regra 8)
_SO_O_ANO = re.compile(r"\banos?\b|\b(?:19|20)\d{2}\b")


def _mes_sem_prova(chave: str, trecho_normalizado: str) -> bool:
    """Mês tirado de um trecho que só diz o ano ("ano passado", "faz uns 2 anos", "em 2021"): o mês foi inventado.
    Com o mês chutado, a conta do período de graça vira um número exato e pode desqualificar o lead por engano."""
    return (chave.endswith("_mes") and not _DIZ_O_MES.search(trecho_normalizado)
            and bool(_SO_O_ANO.search(trecho_normalizado)))


# Campos de data que precisam de um marcador de data no trecho. "ate hj incha" virava acidente em 03/2026 (o mês de hoje)
# e a conta desqualificava o lead. Ficam de fora demissao_ha_muitos_anos ("faz anos", sem número, é válido) e
# demissao_meses_antes_do_acidente ("uns 8 meses" já traz o número).
CAMPOS_DE_DATA = ("acidente_mes", "acidente_ano", "demissao_mes", "demissao_ano")
_NUMERO_POR_EXTENSO = (r"(?:um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|quatorze|catorze"
                       r"|quinze|dezesseis|dezessete|dezoito|dezenove|vinte|trinta|quarenta|cinquenta|meio|meia)")
# Sobre o trecho normalizado (minúsculo, sem acento nem pontuação). "Hoje"/"hj" sozinho NÃO conta.
_TEM_DATA = re.compile(
    r"\b(?:1\s?9|2\s?0)\d{2}\b"                                                   # ano com 4 dígitos ("2.019" vira "2 019")
    # Ano digitado com erro que aa.validar_valor corrige (AA P04): "202o" (letra o), "20026"/"20007" (zero a mais). "2.24"
    # vira "2 24" e já cai no "3 24" do fim.
    r"|\b(?:19|20)[0-9o]{2}\b|\b(?:19|20)\d{3}\b"
    # Datas da regra 8 do extrator ("na pandemia" = 2020, "no Natal" = mês 12).
    r"|\b(?:pandemia|natal|dia das maes|dia dos pais|fim de ano|final de ano|final do ano)\b"
    r"|\b(?:dois\s+mil|mil\s+novecentos)\b"                                       # ano por extenso ("dois mil e vinte")
    r"|\b(?:em|de|no|ano)\s+(?:vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa)\b"  # "foi em vinte e um"
    r"|\b(?:em|de|no|ano)\s+\d{2}\b"                                              # "em 19", "de 21"
    r"|\b(?:janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"
    r"|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\b"                        # mês por nome
    r"|\b(?:\d+|" + _NUMERO_POR_EXTENSO + r")\s+(?:e\s+(?:meio|meia)\s+)?(?:dias?|semanas?|mes|meses|anos?)\b"  # "uns 2 anos"
    r"|\b(?:ano|mes|semana)\s+(?:passad[oa]|retrasad[oa])\b|\b(?:esse|este|neste|nesse)\s+(?:ano|mes)\b"
    r"|\b(?:ontem|anteontem)\b|\bdess[ea] ano\b|\bdeste ano\b"
    r"|(?<!\d)(?:19|20)\d{2}(?=[a-z])"                                             # "2019acho" (21/12, Elson 52d395ed)
    r"|\b\d{1,2}\s+\d{1,2}\s+\d{2,4}\b|\b\d{1,2}\s+\d{4}\b|\b\d{1,2}\s+\d{2}\b")   # "10 03 2024", "03 2024", "3 24"


_FALA_DO_AUXILIO_RECEBIDO = re.compile(r"\b(?:auxilio|acidente|peculio|beneficio|meio salario|metade do salario|b ?36|"
                                       r"b ?94|vitalicio|todo mes|mensal\w*|aposent\w*)\b")


# 17/12 (Coelho f56d4188): "entrar com processo pra me receber o auxílio acidente" é querer receber, e virou "já recebe".
_QUER_RECEBER = re.compile(r"^(?!.*\b(?:recebo|recebi|recebendo|ja recebe|ja tenho|ganho)\b).*\b(?:pra|para|quero|queria|"
                           r"gostaria|posso|poder|consigo|direito)\b.{0,20}\breceber\b")


def _data_sem_prova(chave: str, trecho_normalizado: str) -> bool:
    # Só um número ("11", "2019") é resposta curta à pergunta da data (regra 3 do extrator): vale.
    return (chave in CAMPOS_DE_DATA and not re.fullmatch(r"\d{1,4}", trecho_normalizado)
            and not _TEM_DATA.search(trecho_normalizado))


def conferir(dados: dict[str, Any], textos_do_lead: list[str], fatos_conhecidos: dict[str, Any],
             produto: "Produto | None" = None) -> Extracao:
    """Valida cada fato: chave conhecida, valor aceito e trecho presente nas mensagens do lead."""
    if produto is None:
        from app.cerebro.produto import AuxilioAcidente
        produto = AuxilioAcidente()
    base = normalizar(" \n ".join(textos_do_lead))
    extracao = Extracao(bruto=dados)
    for item in dados.get("fatos", []):
        chave, trecho = item.get("chave", ""), str(item.get("trecho", ""))
        valor = produto.validar_valor(chave, item.get("valor"))
        trecho_normalizado = normalizar(trecho)
        if valor is None and not str(item.get("valor") or "").strip():
            # 11/12 (produção, 7 dias): 154 "valor_nao_aceito", quase todos nome vazio. Vazio é "não achei", não é fato
            # sem prova: sai calado, sem evento.
            continue
        if valor is None:
            extracao.rejeitados.append({**item, "motivo": "valor_nao_aceito"})
        elif fatos_conhecidos.get(chave) == valor:
            # O extrator repetiu um fato já gravado, com o trecho de um turno antigo que não está mais na conversa que
            # ele recebe (reteste real B0679 r27: 12 fatos "descartados" por trecho_nao_encontrado, entre eles a idade e
            # o advogado). Não é novidade nem é prova perdida: segue o fato gravado, sem evento.
            continue
        elif not trecho_normalizado or trecho_normalizado not in base:
            extracao.rejeitados.append({**item, "motivo": "trecho_nao_encontrado"})
        elif chave == "ja_recebe_auxilio_acidente" and str(valor) == "sim" \
                and (not _FALA_DO_AUXILIO_RECEBIDO.search(trecho_normalizado)
                     or _QUER_RECEBER.search(trecho_normalizado)):
            # 17/12 (Claudio 18c77ff0): "Mas já recebi" respondia ao seguro-desemprego e virou "já recebe o
            # auxílio-acidente"; a IA desqualificou com motivo inventado. Sem falar do benefício no trecho, não vale
            # (o "sim" curto à pergunta do auxílio-acidente é ligado pelo código, não por aqui).
            extracao.rejeitados.append({**item, "motivo": "beneficio_nao_citado"})
        elif _mes_sem_prova(chave, trecho_normalizado):
            extracao.rejeitados.append({**item, "motivo": "mes_sem_prova"})
        elif _data_sem_prova(chave, trecho_normalizado):
            extracao.rejeitados.append({**item, "motivo": "data_sem_prova"})
        elif chave in _CHAVES_DE_NOME and _nome_tirado_de_frase(str(valor), trecho_normalizado):
            extracao.rejeitados.append({**item, "motivo": "nome_em_frase"})
        elif chave == "pedido_bpc" and str(valor).lower() in ("negado", "cortado") \
                and _ANUNCIO_DE_NEGADO.search(trecho_normalizado):
            # Simulação Karina (16/12): o texto pronto do anúncio ("Quero falar com um especialista em BPC/LOAS negado")
            # virava pedido_bpc = negado e o lead que nunca pediu ia para a equipe como "pedido negado".
            extracao.rejeitados.append({**item, "motivo": "texto_de_anuncio"})
        elif chave == "moradores_fora_do_grupo" and _parentes_que_ninguem_citou(str(valor), base):
            # 22/12 (Elson 1c50df48): "Mora minha mãe e eu e uma irmã" virou "avó e tia" (o exemplo da descrição do campo).
            extracao.rejeitados.append({**item, "motivo": "morador_nao_citado"})
        elif chave == "rg" and _NOME_NO_RG.match(normalizar(str(valor))) and not _SEM_RG.search(normalizar(str(valor))):
            # 20/12 (Coelho 488fce42): a leitura da foto do documento pôs o nome do titular no RG.
            extracao.rejeitados.append({**item, "motivo": "rg_sem_numero"})
        elif chave == "email" and "@" not in str(valor) and (consertado := _email_sem_arroba_consertado(valor)):
            if fatos_conhecidos.get(chave) != consertado:
                extracao.fatos.append(FatoExtraido(chave, consertado, trecho))
        elif chave == "email" and "@" not in str(valor):
            # "não tenho", "não uso": gravado em email, o contrato pedia a correção ao lead sem fim.
            extracao.rejeitados.append({**item, "motivo": "email_sem_arroba"})
        elif fatos_conhecidos.get(chave) == valor:
            continue  # já sabíamos; não é novidade
        else:
            extracao.fatos.append(FatoExtraido(chave, valor, trecho))
    extracao.sinais = [s for s in dados.get("sinais", []) if s in produto.sinais]
    intencoes = dados.get("intencoes", {}) or {}
    extracao.intencoes = {nome: bool(intencoes.get(nome)) for nome in produto.intencoes}
    return extracao


_PARENTE_DE_FORA = re.compile(r"\b(avo|avos|vo|tia|tio|sobrinh|cunhad|prim[oa]|cuidador|sogr|nora|genro|net[oa]|bisav)")


def _parentes_que_ninguem_citou(valor: str, base: str) -> bool:
    """Os parentes do valor não aparecem em nenhuma fala do lead: o valor foi inventado."""
    citados = _PARENTE_DE_FORA.findall(normalizar(valor))
    return bool(citados) and not any(re.search(rf"\b{p}", base) for p in citados)


_NOME_NO_RG = re.compile(r"^[a-z]{2,}(?: [a-z]+)+$")
_SEM_RG = re.compile(r"\b(?:nao|sem|depois|nunca|perdi|mando|vou|tenho|mesmo|cpf|cnh|novo|nova|igual|isent[oa]|vencid[oa]|"
                     r"extravi\w*|roubad\w*|roubaram)\b")     # resposta, fica
_ANUNCIO_DE_NEGADO = re.compile(r"especialista em [^.!?]{0,30}\b(?:negad|cortad)\w*")
_CHAVES_DE_NOME = ("nome", "nome_completo", "acidentado_nome", "beneficiario_nome", "nome_menor", "rogo_nome")
# 16/12 (lead real, Alves 423254b1): "Realmatismo glonico me trapalha muito trabalhar" (a doença, escrita errada) virou o
# nome; a IA chamou o lead de "Realmatismo". Nome tirado de um trecho que conta dor, doença ou o que atrapalha não é nome.
_FRASE_NAO_DE_NOME = frozenset("""trapalha atrapalha atrapalham atrapalhando trabalhar doi doem dor dores sinto sentindo
problema problemas doenca doencas muito bati cai sofri quebrei fiquei machuquei aconteceu trabalhando procurei
cep rua avenida bairro endereco lembro""".split())
# 17/12: "Sou morador de PORTO NACIONAL" virou o nome ("Bom dia, Morador!"); "Joel souza dos reis o cep não lembro"
# (a rua, pedida no endereço) trocou o nome da lead. Palavra que não é de nome no próprio valor também recusa.
_VALOR_NAO_E_NOME = frozenset("""morador moradora moro resido residente sou rua avenida travessa cep bairro""".split())


def _nome_tirado_de_frase(valor: str, trecho_normalizado: str) -> bool:
    do_nome = set(normalizar(valor).split())
    return bool(do_nome & _VALOR_NAO_E_NOME) or bool((set(trecho_normalizado.split()) - do_nome) & _FRASE_NAO_DE_NOME)


# 17/12 (Elson 61a8ba67): "fulanodetal2016gmail.com" foi ao resumo do contrato sem o @. Provedor conhecido no
# fim: o @ volta antes dele (o lead confere no resumo).
_PROVEDOR_SEM_ARROBA = re.compile(r"^([a-z0-9._%+-]+?)((?:gmail|hotmail|outlook|yahoo|icloud|live|bol|uol|terra)\."
                                  r"com(?:\.br)?)$", re.I)


def _email_sem_arroba_consertado(valor: str) -> str | None:
    achado = _PROVEDOR_SEM_ARROBA.match(str(valor or "").strip().replace(" ", ""))
    return f"{achado.group(1)}@{achado.group(2)}" if achado and achado.group(1) else None


# Teto de tokens de saída do extrator. A saída é curta (alguns fatos com o trecho); numa rodada real o modelo entrou em
# repetição ("autismo" no bairro...) e só parava no teto geral (4000 na OpenAI, 16000 na Anthropic), gastando o turno
# inteiro antes de falhar. Modelos sem raciocínio (gpt-4*) param em 1500; os de raciocínio gastam tokens pensando
# (max_completion_tokens conta o raciocínio), então ficam em 4000.
MAX_TOKENS_EXTRATOR = 1500
MAX_TOKENS_EXTRATOR_RACIOCINIO = 4000
# Falhas do extrator de IA que não derrubam o turno do catálogo (tolerar_falha=True): saída cortada pelo teto ou fora
# do formato, já depois da 2ª tentativa do modelo (app/modelo.py repete uma vez). Antes, o turno ia para
# pipeline._formato_invalido e o lead era pausado já na 1ª falha. Agora o turno segue sem os fatos de IA deste lote
# (a resposta curta à última pergunta continua ligada pelo código) e fica o evento "extrator_falhou". Provedor fora do
# ar, sem crédito ou chave recusada continuam no caminho de sempre (_falha -> nova tentativa do pipeline).
FALHAS_TOLERADAS = ("saida_cortada", "saida_invalida")


def max_tokens_do_extrator(nome_modelo: str) -> int:
    return MAX_TOKENS_EXTRATOR if str(nome_modelo or "").startswith("gpt-4") else MAX_TOKENS_EXTRATOR_RACIOCINIO


def _aceita_max_tokens(modelo: Any) -> bool:
    """O gerar() do modelo aceita max_tokens? (os falsos da avaliação e o cassete não aceitam). Desembrulha o
    pipeline.ModeloQueAnota, que repassa **pedido ao modelo de verdade."""
    import inspect

    alvo = modelo
    for _ in range(5):
        interno = getattr(alvo, "__dict__", {}).get("_modelo")
        if interno is None:
            break
        alvo = interno
    try:
        return "max_tokens" in inspect.signature(alvo.gerar).parameters
    except (TypeError, ValueError, AttributeError):
        return False


async def extrair(
    modelo: Modelo,
    *,
    nome_modelo: str,
    fatos_conhecidos: dict[str, Any],
    historico: list[dict[str, str]],
    novas: list[str],
    produto: "Produto | None" = None,
    agora: datetime | None = None,
    tolerar_falha: bool = False,
    de_audio: Any = (),
    conversa_inteira: bool = False,
) -> Extracao:
    from app.modelo import ErroModelo

    if produto is None:
        from app.cerebro.produto import AuxilioAcidente
        produto = AuxilioAcidente()
    conteudo = montar_conteudo(fatos_conhecidos, historico, novas, agora, de_audio)
    if conversa_inteira:
        # Lead importado (11/12): a ficha está vazia e a conversa já aconteceu em outro sistema.
        conteudo += ("\n\nATENÇÃO: este lead veio de outro sistema e a ficha está vazia. Extraia os fatos de TODA a "
                     "CONVERSA ANTERIOR (as falas [lead]) e das mensagens novas; o trecho de prova pode ser de qualquer "
                     "fala do lead.")
    extras = {"max_tokens": max_tokens_do_extrator(nome_modelo)} if _aceita_max_tokens(modelo) else {}
    textos_do_lead = [sem_nota_do_audio(t) for t in novas] + [m["texto"] for m in historico if m["autor"] == "lead"]
    try:
        resultado = await modelo.gerar(
            papel="extrator", sistema=sistema_do_extrator(produto), conteudo=conteudo,
            esquema=produto.esquema_extrator(), modelo=nome_modelo, esforco="low", **extras,
        )
    except ErroModelo as erro:
        if not tolerar_falha or erro.motivo not in FALHAS_TOLERADAS:
            raise
        extracao = conferir({}, textos_do_lead, fatos_conhecidos, produto)
        extracao.chamadas = list(getattr(erro, "chamadas", None) or [])
        extracao.falha = erro.motivo
        pela_pergunta(extracao, historico, novas, fatos_conhecidos, produto)
        return extracao
    extracao = conferir(resultado.dados, textos_do_lead, fatos_conhecidos, produto)
    extracao.chamadas = resultado.chamadas
    pela_pergunta(extracao, historico, novas, fatos_conhecidos, produto)
    return extracao


def _chaves_do_produto(produto: "Produto") -> set[str]:
    """Chaves que o extrator deste produto pode devolver (o enum do esquema)."""
    try:
        itens = produto.esquema_extrator()["properties"]["fatos"]["items"]["properties"]["chave"]
        return set(itens.get("enum") or [])
    except (KeyError, TypeError, AttributeError):
        return set(aa.FATOS)


def _chaves_travadas(produto: "Produto") -> set[str]:
    from app.cerebro import catalogo

    config = getattr(produto, "config", None) or {}
    motivos = catalogo.motivos_de_desqualificar(config)
    portao = [alt.partition("=")[0] for grupos in catalogo.portao_de_fatos(config).values()
              for grupo in grupos for alt in grupo]
    return resposta_curta.chaves_travadas(motivos, portao)


# O "não" do começo da frase a estas perguntas não desqualifica ninguém (11/12: "Não não eu nunca..." ao "já tem
# advogado?" ficava para o extrator de IA, que deixou passar, e a IA perguntou de novo).
_NAO_QUE_NAO_DESQUALIFICA = frozenset({"tem_advogado_no_caso", "aposentado"})
# Fatos que, mesmo sem desqualificar, só valem com o assunto na fala do lead ou na pergunta antes dela (14/12, leads
# reais: auxilio_doenca = sim saiu de "hoje estou sem trabalhar pq não aguento de dor" e de "tenho sim", resposta ao
# documento médico; a IA afirmou "Vi que você recebeu auxílio-doença").
# 17/12 (noite): "Sim" à pergunta da carteira virou documento_medico = sim (Meire 1ae8603d); "Comecei 05.06.80" e
# "Tem 13 anos que estou procurando meus direitos" viraram a demissão de 1980 e o lead com CLT foi desqualificado
# (Cleyton 38364377).
# 18/12 (Sousa & Costa d8bc1afb): "dei entrada" respondendo ao auxílio-doença gravou aposentadoria_pedida=sim e o lead
# foi desqualificado. A aposentadoria pedida só vale com "aposent..." na fala ou na pergunta antes dela.
_SEMPRE_NO_ASSUNTO = frozenset({"auxilio_doenca", "documento_medico", "demissao_ano", "demissao_mes",
                                "demissao_ha_muitos_anos", "aposentadoria_pedida"})


def pela_pergunta(extracao: Extracao, historico: list[dict[str, str]], novas: list[str],
                  fatos_conhecidos: dict[str, Any], produto: "Produto") -> Extracao:
    """Liga a resposta do lead à última pergunta da IA, sem chamar IA (app/cerebro/resposta_curta.py).

    B. Trava: fato que desqualifica, fato do portão e meses de demissão vindos do extrator de IA só ficam quando a
       pergunta da IA antes da resposta (ou a própria mensagem do lead) fala daquele assunto; senão vão para os
       rejeitados (motivo "fora_do_assunto", vira evento fato_sem_prova no turno).
    A. Resposta curta ("Não", "sim", "4 meses") à última pergunta: o código acha o fato pela pergunta e grava com
       trecho = resposta. Só a resposta (a mensagem inteira é "Não") vale mais que o extrator de IA para a mesma chave;
       começo de mensagem ("Não, nunca tive") só preenche o que o extrator deixou vazio."""
    travadas = _chaves_travadas(produto)
    _so_da_imagem(extracao, historico, novas, travadas)
    _so_da_fala_encaminhada(extracao, historico, novas, travadas)
    # 20/12 (Elson 40afbba6): "Não" e logo depois "Sim" à mesma pergunta (recebe benefício?) virou "não recebe". Resposta
    # contraditória não vira fato: a IA pergunta uma vez qual das duas vale.
    curtas = {normalizar(t) for t in novas}
    contraditoria = "sim" in curtas and "nao" in curtas
    if contraditoria:
        for f in [f for f in extracao.fatos if f.chave in travadas and normalizar(f.trecho) in ("sim", "nao")]:
            extracao.fatos.remove(f)
            extracao.rejeitados.append({"chave": f.chave, "valor": f.valor, "trecho": f.trecho, "motivo": "contraditoria"})
    ficam: list[FatoExtraido] = []
    for fato in extracao.fatos:
        if ((fato.chave in travadas or fato.chave in _SEMPRE_NO_ASSUNTO) and resposta_curta.fora_do_assunto(
                fato.chave, fato.trecho, historico, novas, normalizar)) \
                or resposta_curta.tempo_de_trabalho_como_saida(fato.chave, fato.trecho, normalizar):
            extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                        "motivo": "fora_do_assunto",
                                        "pergunta": resposta_curta.ultima_pergunta(historico)[-200:]})
        else:
            ficam.append(fato)
    extracao.fatos = ficam
    aceitas = _chaves_do_produto(produto)
    # Respostas do roteiro fora do esquema do catálogo (auxilio_doenca sempre; aposentado, advogado e sequela com o portão
    # desligado): o código anota o "Não" para a IA ver em DADOS JÁ INFORMADOS e não perguntar de novo.
    extras = {c for c in resposta_curta.SO_DO_RESOLVEDOR if c not in aceitas and c in aa.FATOS}
    for achado in ([] if contraditoria else resposta_curta.resolver(historico, novas, aceitas | extras, normalizar)):
        if not achado.sozinha and achado.chave in travadas and not (
                achado.chave in _NAO_QUE_NAO_DESQUALIFICA and achado.valor == "nao") and not re.search(
                r"\b(?:falei|disse|respondi|informei|acabei|mandei)\b", normalizar(" ".join(novas))):
            # "Sim, moramos em casa própria" respondendo "já tem advogado?": o "Sim," do começo não é a resposta a uma
            # pergunta que desqualifica (lote 2 do teste real, 28/11). Fica para o extrator de IA, que lê a frase toda.
            continue
        valor = (aa.validar_valor(achado.chave, achado.valor) if achado.chave in extras
                 else produto.validar_valor(achado.chave, achado.valor))
        if valor is None:
            continue
        do_extrator = next((f for f in extracao.fatos if f.chave == achado.chave), None)
        if do_extrator is not None and (not achado.sozinha or do_extrator.valor == valor):
            continue                                    # o extrator de IA já trouxe (ou a resposta não é só "não")
        if do_extrator is not None:
            extracao.fatos.remove(do_extrator)
            extracao.rejeitados.append({"chave": do_extrator.chave, "valor": do_extrator.valor,
                                        "trecho": do_extrator.trecho, "motivo": "resposta_curta_diz_outro"})
        if fatos_conhecidos.get(achado.chave) == valor:
            continue                                    # já sabíamos
        if achado.chave == "gastos_condicao_reais" and fatos_conhecidos.get(achado.chave) not in (None, "", 0, "0"):
            continue                                    # um "não" solto não apaga o gasto que o lead já contou (20/12)
        extracao.fatos.append(FatoExtraido(achado.chave, valor, achado.trecho))
        extracao.resolvidos.append({"chave": achado.chave, "valor": valor, "trecho": achado.trecho,
                                    "pergunta": resposta_curta.ultima_pergunta(historico)[-200:]})
    # 29/12: "chegou a trabalhar de carteira antes do acidente?" / "Muito tempo atrás" / "2010" não virava fato: sem o ano da
    # saída a conta do período de graça não fecha.
    ja_tem = {f.chave for f in extracao.fatos} | {c for c, v in fatos_conhecidos.items() if v not in (None, "")}
    da_saida = resposta_curta.saida_pela_pergunta(historico, novas, normalizar) if "demissao_ano" in aceitas else None
    if da_saida and not ja_tem & {"demissao_ano", "demissao_meses_antes_do_acidente", da_saida[0]} \
            and not any(f.chave == "acidente_ano" for f in extracao.fatos) \
            and not (da_saida[0] == "demissao_ano" and str(fatos_conhecidos.get("acidente_ano") or "9999") < str(da_saida[1])):
        extracao.fatos.append(FatoExtraido(*da_saida))
        extracao.resolvidos.append({"chave": da_saida[0], "valor": da_saida[1], "trecho": da_saida[2],
                                    "pergunta": resposta_curta.ultima_pergunta(historico)[-200:]})
    texto_lead = normalizar(" ".join(novas))
    _servidor_pelo_regime(extracao, historico, novas, aceitas | extras, normalizar)
    _desconto_em_folha(extracao, historico, novas, aceitas | extras, normalizar)
    from app.cerebro import catalogo

    if catalogo.familia_do_produto(getattr(produto, "config", {}) or {}) == "auxilio_acidente":
        _comissionado_na_data(extracao, historico, novas, aceitas | extras, normalizar)
    # Advogado de antes não é advogado de hoje (tickets TK-1557, TK-1589, TK-1361, TK-1552: "a advogada mexeu, foi negado
    # e eu falei pra ela deixar quieto" desqualificava). Só fica "sim" se o lead não disse que acabou.
    motivo_adv = ("advogado_de_antes" if _ADVOGADO_DE_ANTES.search(texto_lead) and not _ADVOGADO_HOJE.search(texto_lead)
                  else "advogado_de_outro_assunto" if _advogado_de_outro_assunto(texto_lead, produto) else "")
    if motivo_adv:
        for fato in [f for f in extracao.fatos if f.chave == "tem_advogado_no_caso" and f.valor == "sim"]:
            extracao.fatos.remove(fato)
            extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                        "motivo": motivo_adv})
    # AA P21: "sigo encostada, estou no B31" é auxílio-doença, não o auxílio-acidente de hoje (que desqualifica).
    if _SO_AUXILIO_DOENCA.search(texto_lead) and not _E_AUXILIO_ACIDENTE.search(texto_lead):
        for fato in [f for f in extracao.fatos if f.chave == "ja_recebe_auxilio_acidente" and f.valor == "sim"]:
            extracao.fatos.remove(fato)
            extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                        "motivo": "e_auxilio_doenca"})
    # 14/12 (Karina a5101c07): "Uns 300" + "Meu esposo" virou moradores_fora_do_grupo = "Meu esposo" e a renda da casa
    # saiu R$ 0 (o salário do marido ficou de fora). Cônjuge (ou o pai/padrasto, quando é para o filho) que mora junto entra no grupo: o
    # fato sai, e a renda somada sem eles no mesmo turno também (a IA segue com a renda dita e a conta é refeita).
    # Só quando o benefício é para quem fala ou para o filho dela: aí o "meu marido" é cônjuge ou pai/padrasto (entra);
    # para a mãe idosa de quem fala, "meu marido" é genro (fica fora mesmo).
    relacao = str(next((f.valor for f in extracao.fatos if f.chave == "beneficiario_relacao"),
                       fatos_conhecidos.get("beneficiario_relacao")) or "")
    conjuge_fora = [f for f in extracao.fatos if f.chave == "moradores_fora_do_grupo"
                    and relacao in ("proprio", "filho", "filha")
                    and _CONJUGE.search(normalizar(str(f.valor or "")))]
    for fato in conjuge_fora:
        extracao.fatos.remove(fato)
        extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                    "motivo": "conjuge_entra_no_grupo"})
    if conjuge_fora:
        for fato in [f for f in extracao.fatos if f.chave == "renda_total_reais"]:
            extracao.fatos.remove(fato)
            extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                        "motivo": "renda_sem_o_conjuge"})
    # Sequela contada na história ("até hoje com muita dificuldade de andar"): anota sim, para a IA não perguntar de novo
    # (teste do dono, 28/11). Só "sim": sequela não desqualifica ninguém.
    if ("sequela" in aceitas and fatos_conhecidos.get("sequela") in (None, "", "nao_sabe")
            and not any(f.chave == "sequela" for f in extracao.fatos)
            and (achado := _SEQUELA_CONTADA.search(texto_lead))):
        extracao.fatos.append(FatoExtraido("sequela", "sim", achado.group(0)))
        extracao.resolvidos.append({"chave": "sequela", "valor": "sim", "trecho": achado.group(0), "pergunta": ""})
    # Situação contada (Salário-Maternidade, teste com a IA real, 29/11): "meu filho nasceu em 2019", "to gravida",
    # "adotei", "perdi meu bebê" não viravam fato, e a IA abria com "Você está grávida?" para quem já tinha dito.
    # Maternidade A01: "Não, moça, eu não tô grávida, não." virava gestante (o "tô grávida" do meio casava). A negação é
    # lida no texto com a pontuação: "Não, tô grávida de 5 meses" (vírgula no meio) continua gestante.
    nega_gravidez = "situacao" in aceitas and bool(_NEGA_GRAVIDEZ.search(_minusculo_com_pontuacao(" ".join(novas))))
    if nega_gravidez:
        for fato in [f for f in extracao.fatos if f.chave == "situacao" and f.valor == "gestante"]:
            extracao.fatos.remove(fato)
            extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                        "motivo": "nega_gravidez"})
    if ("situacao" in aceitas and fatos_conhecidos.get("situacao") in (None, "")
            and not any(f.chave == "situacao" for f in extracao.fatos)):
        for valor, padrao in _SITUACAO_CONTADA:
            if valor == "gestante" and nega_gravidez:
                continue                    # segue para o pós-parto ("não estou grávida, meu filho nasceu em março")
            if achado := padrao.search(texto_lead):
                extracao.fatos.append(FatoExtraido("situacao", valor, achado.group(0)))
                extracao.resolvidos.append({"chave": "situacao", "valor": valor, "trecho": achado.group(0), "pergunta": ""})
                break
    if ("aposentado" in aceitas and fatos_conhecidos.get("aposentado") != "sim"
            and not any(f.chave == "aposentado" for f in extracao.fatos)
            and (achado := _APOSENTADO_NA_FALA.search(texto_lead)) and not _NAO_E_APOSENTADO_HOJE.search(texto_lead)):
        # Teste do dono (04/12, Auxílio, Closer): "posso ir te pagando com o dinheiro da minha aposentadoria?" e o
        # extrator não gravou aposentado; sem o fato, a confirmação e a desqualificação do Closer não disparavam.
        extracao.fatos.append(FatoExtraido("aposentado", "sim", achado.group(0)))
        extracao.resolvidos.append({"chave": "aposentado", "valor": "sim", "trecho": achado.group(0), "pergunta": ""})
    _conferir_vinculo(extracao)
    _conferir_bpc(extracao, historico, novas, produto, texto_lead, fatos_conhecidos)
    _conferir_valor_em_reais(extracao)
    return extracao


# Vínculo e contribuição do Auxílio-Acidente (14/12, leads reais):
# - "Assim que me acidentei eles assinaram minha carteira": a carteira veio DEPOIS; na data era sem registro (virava clt).
# - "Não estou trabalhando." (hoje) trocou o clt da época por desempregado.
# - "Não me lembro do mês nem do ano, mas sofri um acidente de trabalho" (a data) virou vinculo_na_data = nao_sabe e o
#   lead foi para o período de graça.
# - "Nao trabalho como mei" respondendo "estava de carteira assinada?" é "Não, trabalho como MEI": virava
#   contribuiu_por_conta_propria = nao.
_CARTEIRA_DEPOIS_DO_ACIDENTE = re.compile(
    r"\b(?:assim que|depois que|depois do|depois de|apos (?:o|a)?)\b.{0,25}\b(?:acident\w*|machuquei|me machuc\w*)\b"
    r".{0,40}\b(?:assinaram|assinou|registraram|registrou|fichou|ficharam)\b|"
    r"\b(?:assinaram|assinou|registraram|registrou|fichou|ficharam)\b.{0,40}\b(?:depois|apos|so quando|assim que)\b"
    r".{0,25}\b(?:acident\w*|machuc\w*)\b")
_SITUACAO_DE_HOJE = re.compile(r"\b(?:estou|to|tou|ando|sigo|continuo|fico|ta|esta)\s+(?:trabalhando|desempregad\w*|"
                               r"parad\w*|sem (?:trabalho|emprego|trabalhar|servico))\b|\bnao trabalho\b|\bhoje\b|"
                               r"\batualmente\b|\bagora\b")
_FALA_DA_EPOCA = re.compile(r"\b(?:trabalhava|era|estava|tava|eramos|fui|na epoca|no dia|naquela|quando (?:me )?"
                            r"acident\w*|quando (?:eu )?(?:cai|sofri|machuquei|bati))\b")
_FALA_DA_DATA = re.compile(r"\b(?:mes|meses|ano|anos|data|dia|quando)\b")
_FALA_DO_VINCULO = re.compile(r"\b(?:carteira|registr\w*|clt|fichad\w*|mei|autonom\w*|conta propria|patrao|"
                              r"empregad\w*|desempregad\w*|vinculo|contribu\w*|carne|bico\w*|informal)\b")
_NAO_TRABALHO_COMO_MEI = re.compile(r"^n[aã]o\s+(?:eu\s+)?(?:trabalho|sou|trabalhava|era|to|tou|estou)\s+(?:como\s+|de\s+)?"
                                    r"(?:mei|autonom\w*|microempreendedor\w*)\b")


_SERVIDOR_CONCURSADO = re.compile(r"\b(?:concursad\w*|estatutari\w*|servidor\w* public\w*|cargo efetivo|efetivad\w* "
                                  r"(?:na|da) prefeitura)\b")


def _conferir_vinculo(extracao: Extracao) -> None:
    for fato in list(extracao.fatos):
        trecho = normalizar(fato.trecho)
        if fato.chave == "vinculo_na_data":
            if fato.valor == "clt" and _CARTEIRA_DEPOIS_DO_ACIDENTE.search(trecho):
                _descartar(extracao, fato, "carteira_depois_do_acidente")
                extracao.fatos.append(FatoExtraido("vinculo_na_data", "empregado_sem_registro", fato.trecho))
            elif fato.valor == "clt" and _SERVIDOR_CONCURSADO.search(trecho):
                # 17/12 (Meire 0ccf6ead): "funcionário da prefeitura, concursado" virou clt e o caso foi ao Closer sem
                # saber se a previdência era o INSS ou regime próprio. Concursado não é carteira assinada.
                _descartar(extracao, fato, "servidor_nao_e_clt")
            elif _SITUACAO_DE_HOJE.search(trecho) and not _FALA_DA_EPOCA.search(trecho):
                _descartar(extracao, fato, "vinculo_de_hoje")
            elif fato.valor == "nao_sabe" and _FALA_DA_DATA.search(trecho) and not _FALA_DO_VINCULO.search(trecho):
                _descartar(extracao, fato, "nao_sabe_da_data")
        elif fato.chave == "contribuiu_por_conta_propria" and fato.valor == "nao" \
                and _NAO_TRABALHO_COMO_MEI.search(trecho):
            _descartar(extracao, fato, "nao_trabalho_como_mei")


# 14/12 (lead real, BPC): "Sim tenho e vó começa a fazer o tratamento dia 25 de janeiro" virou gastos_condicao_reais
# = 25. Número que é dia de data ("dia 25", "25 de janeiro", "25/01") não é valor em reais.
_NUMERO_DE_DATA = r"(?:\bdia\s+{n}\b|\b{n}\s+de\s+(?:janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|" \
                  r"outubro|novembro|dezembro)\b|\b{n}\s*/\s*\d{{1,2}}\b)"


def _conferir_valor_em_reais(extracao: Extracao) -> None:
    for fato in list(extracao.fatos):
        if not fato.chave.endswith("_reais"):
            continue
        numero = str(fato.valor)
        trecho = normalizar(fato.trecho)
        if re.search(_NUMERO_DE_DATA.format(n=re.escape(numero)), trecho) and not re.search(
                rf"\b{re.escape(numero)}\s*(?:reais|real|conto|contos|pila|mil)\b|\br\s*{re.escape(numero)}\b", trecho):
            _descartar(extracao, fato, "numero_de_data")


# Aposentadoria do próprio lead dita de passagem: "da minha aposentadoria", "me aposentei", "sou aposentado". Não vale
# para quem ainda vai pedir ("vou me aposentar", "dei entrada na minha aposentadoria") nem aposentadoria parada.
_APOSENTADO_NA_FALA = re.compile(r"\b(?:minha aposentadoria|me aposentei|sou aposentad[oa]|(?:to|estou) aposentad[oa]|"
                                 r"recebo (?:a |minha )?aposentadoria|"
                                 r"(?:eu (?:ja )?|ja )so aposentad[oa])\b")      # 21/12: "Eu ja so aposentado" (sou, digitado errado)
_NAO_E_APOSENTADO_HOJE = re.compile(
    r"\b(?:vou|quero|queria|pretendo|esperando|espero|antes de|entrada|pedir|pedido|encaminh\w*|processo)\b.{0,25}"
    r"\b(?:aposentar|aposentadoria)\b|\baposentadoria\b.{0,15}\b(?:cortad\w*|cessad\w*|suspens\w*|negad\w*|perdi)\b")


# BPC P08/P27/P33 (conversas reais): "como faço pra aposentar meu filho pelo LOAS?", "quero me aposentar" e "vai me
# aposentar?" são o pedido do próprio BPC, mas viravam recebe_beneficio=aposentadoria (motivo de desqualificar) e o
# sinal outro_beneficio (pausa). Só quem diz que JÁ é aposentado fica com a aposentadoria.
PEDIDO_DE_APOSENTAR = re.compile(r"\b(?:quero|queria|consigo|como fa[cç]o|d[aá] pra|posso|vai me)\b.{0,20}\baposentar\b|"
                                 r"aposentar\w* .{0,15}pel[oa] (?:loas|bpc)|aposentar (?:meu|minha) (?:filh\w*|crianca)")
_JA_APOSENTADO = re.compile(r"\bsou aposentad\w*|\brecebo aposentadoria\b|\bja (?:me )?aposentei\b")
# O BPC chamado por outro nome (de criança ou PcD que nunca trabalhou): não é outro benefício.
_BPC_COM_OUTRO_NOME = re.compile(r"aposentar\w* .{0,15}pel[oa] (?:loas|bpc)|aposentar (?:meu|minha) (?:filh\w*|crianca)|"
                                 r"\bauxilio do (?:autista|deficiente)\b|\baposentadoria (?:de|do) deficiente\b")
_OUTRO_BENEFICIO_NOMEADO = re.compile(r"\b(?:pensao por morte|salario maternidade|auxilio doenca|auxilio acidente|"
                                      r"aposentadoria (?:por idade|rural|por tempo|especial)|seguro desemprego)\b")
# BPC P13 / Autismo P09: valor do Bolsa Família ou de outro programa ("recebo bolsa família, somente... recebo 600",
# "uns 103 por cabeça no CAD único") virava a renda da casa. Fica vazio até o lead confirmar a renda de trabalho.
_PROGRAMA_SOCIAL = re.compile(
    r"\b(?:bolsa familia|bolsa|auxilio gas|vale gas|gas do povo|mais infancia|pe de meia|programa\w*|cad ?unico|"
    r"cadastro unico|cadiunico|cardunico|cadeado unico|do cadastro|no cadastro|por cabeca|por pessoa|per capita|"
    r"auxilio brasil|renda cidada|tarifa social|cesta basica)\b|\bauxilio\b(?! (?:doenca|acidente|maternidade|reclusao))")
_PENSAO_DE_MORTE = re.compile(r"\b(?:por morte|faleceu|falecid\w*|morreu|viuv\w*|obito)\b")
_CONTRIBUICAO_AO_INSS = re.compile(r"\b(?:carne\w*|contribu\w*|pag\w* (?:o )?inss|guia do inss)\b")
# Palavras que podem vir em volta de um número solto ("recebo 600", "uns 300 reais por mês").
_EM_VOLTA_DO_NUMERO = {"recebo", "recebe", "recebemos", "ganho", "ganha", "vem", "entra", "e", "da", "de", "do",
                       "uns", "umas", "mais", "ou", "menos", "cerca", "so", "somente", "apenas", "r", "rs", "reais",
                       "real", "por", "mes", "mensal", "no", "pouco", "o", "a", "valor", "um", "uma", "mil", "quase",
                       "tipo", "acho", "que", "sim", "isso", "ta", "to", "eu", "pila", "conto", "contos", "hoje"}


def _numero_solto(trecho_normal: str) -> bool:
    palavras = trecho_normal.split()
    return any(p.isdigit() for p in palavras) and all(p.isdigit() or p in _EM_VOLTA_DO_NUMERO for p in palavras)


# AA P34 / BPC P01 (conversas reais, 01/2026): a carta do INSS ou o laudo descritos pela visão ("aposentadoria por
# invalidez", "data de saída 07/2020") viravam fato que desqualifica sem o lead ter dito nada. O que está só dentro do
# marcador de imagem ou de documento lido não grava fato de trava: vai para os rejeitados ("so_da_imagem") e o turno pede
# a confirmação ao lead.
FATOS_DE_TRAVA = frozenset({"aposentado", "aposentadoria_pedida", "tem_advogado_no_caso", "demissao_mes", "demissao_ano",
                            "demissao_meses_antes_do_acidente", "vinculo_na_data", "recebe_beneficio"})
_CONTEUDO_DE_MIDIA = re.compile(r"\[O lead enviou (?:uma imagem|o documento|um documento)[^\]]*\][^\n]*\n?(.*?)"
                                r"(?=\nLegenda(?: d[oa] \w+)?:|\Z)", re.S)


def sem_conteudo_de_midia(texto: str) -> str:
    """O texto do lead sem a descrição da imagem nem o conteúdo do documento lido (a legenda fica)."""
    return _CONTEUDO_DE_MIDIA.sub(" ", str(texto or ""))


def _so_da_imagem(extracao: Extracao, historico: list[dict[str, str]], novas: list[str], travadas: set[str]) -> None:
    falas = list(novas) + [str(m.get("texto") or "") for m in historico if m.get("autor") == "lead"]
    if not any(_CONTEUDO_DE_MIDIA.search(str(t)) for t in falas):
        return
    escrito = normalizar(" \n ".join(sem_conteudo_de_midia(t) for t in falas))
    for fato in list(extracao.fatos):
        if fato.chave not in (FATOS_DE_TRAVA | travadas) or (fato.chave == "laudo_com_cid" and fato.valor == "sim"):
            continue                                    # a foto do laudo prova que ele existe
        trecho = normalizar(fato.trecho)
        if trecho and trecho not in escrito:
            _descartar(extracao, fato, "so_da_imagem")


# BPC Autismo A01 (conversas reais): a mãe encaminhou o áudio de outro escritório ("já possui o advogado, seja bem-vinda
# ao escritório", "o Bolsa Família conta como renda") e a fala virava fato do lead. Com a marca real de encaminhada do
# webhook (app/canal/helena._encaminhada), o que vem dentro do marcador não grava fato de trava ("fala_encaminhada"), e os
# detectores de risco e de desconfiança do turno leem o texto sem ele.
_FALA_ENCAMINHADA = re.compile(r"\[O lead enviou (?:um áudio|uma mensagem) encaminhad[ao] de outra pessoa\. "
                               r"O que (?:se ouve|diz): (.*?)\](?=\s*(?:\n\[|\Z))", re.S)


def sem_fala_encaminhada(texto: str) -> str:
    """O texto do lead sem o que outra pessoa falou no áudio ou na mensagem encaminhada."""
    return _FALA_ENCAMINHADA.sub(" ", str(texto or ""))


def _so_da_fala_encaminhada(extracao: Extracao, historico: list[dict[str, str]], novas: list[str],
                            travadas: set[str]) -> None:
    falas = list(novas) + [str(m.get("texto") or "") for m in historico if m.get("autor") == "lead"]
    if not any(_FALA_ENCAMINHADA.search(str(t)) for t in falas):
        return
    do_lead = normalizar(" \n ".join(sem_fala_encaminhada(t) for t in falas))
    for fato in list(extracao.fatos):
        if fato.chave not in (FATOS_DE_TRAVA | travadas) and not fato.chave.startswith("renda"):
            continue
        trecho = normalizar(fato.trecho)
        if trecho and trecho not in do_lead:
            _descartar(extracao, fato, "fala_encaminhada")


def sem_nota_do_audio(texto: str) -> str:
    """Sem a nota do fim não transcrito (app/midia/extrair.NOTA_FIM_NAO_TRANSCRITO): ela é só para o modelo da etapa."""
    from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO

    return str(texto).replace("\n" + NOTA_FIM_NAO_TRANSCRITO, "").replace(NOTA_FIM_NAO_TRANSCRITO, "")


def _descartar(extracao: Extracao, fato: FatoExtraido, motivo: str) -> None:
    extracao.fatos.remove(fato)
    extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho, "motivo": motivo})


# BPC, quem vai receber (14/12, leads reais do Elson):
# - "O benefício seria para o seu filho(a), para você ou para outra pessoa?" + "Sim" virou beneficiario_relacao =
#   proprio, e o caso dos filhos com TDAH seguiu como se fosse do pai. Sim/não não escolhe quem recebe.
# - A mãe do filho de 38 anos disse "Eu tenho 60 anos, só eu trabalho" (renda da casa) e a idade dela virou a do
#   beneficiário (e o sistema trocou para proprio). Idade de quem fala só vira a de quem recebe quando o lead conta o
#   próprio caso, com a condição dele ("eu tenho 69 anos e sou cadeirante").
_SO_SIM_OU_NAO = frozenset({"sim", "nao", "ok", "isso", "claro", "certo", "aham", "uhum", "s", "n", "ta", "beleza",
                            "pode", "exato", "correto", "com", "certeza", "e"})
_IDADE_EM_PRIMEIRA_PESSOA = re.compile(r"\beu (?:tenho|to com|tou com|estou com|fiz|vou fazer) (\d{1,3}) anos\b")
_CONDICAO_DE_QUEM_FALA = re.compile(
    r"\b(?:sou|estou|to|tou|fiquei|vivo)\s+(?:\w+\s+){0,2}?(?:cadeirante|deficiente|surd\w*|ceg[oa]|auditiv\w*|autista|"
    r"acamad\w*|paraplegic\w*|tetraplegic\w*|amputad\w*|doente|especial|pcd)\b|\bcadeira de rodas\b|"
    r"\b(?:eu tenho|tenho|to com|tou com|estou com|sofro de|sofro com)\s+(?:\w+\s+){0,2}?(?:autismo|tea|tdah|deficiencia|"
    r"cancer|doenca\w*|depressao|ansiedade|esquizofrenia|bipolar\w*|epilepsia|sindrome|paralisia|avc|hiv|sequela\w*|"
    r"transtorno\w*|problema\w* (?:de saude|na|no|nas|nos|psiq\w*|mental\w*)|artrose|hernia|lupus|diabetes)\b")


MOTIVO_VALOR_ILEGIVEL = "valor_ilegivel"
_NUMERO_ILEGIVEL = re.compile(r"\d\s*[:;]\s*\d")


def _numero_ilegivel(trecho: str, novas: list[str]) -> bool:
    """O trecho do fato (ou, sem trecho, o lote novo) tem número escrito de um jeito que não é valor ("1:8067")."""
    return bool(_NUMERO_ILEGIVEL.search(str(trecho or "") or " ".join(str(t or "") for t in novas)))


def _conferir_bpc(extracao: Extracao, historico: list[dict[str, str]], novas: list[str], produto: Any,
                  texto_lead: str, fatos_conhecidos: dict[str, Any] | None = None) -> None:
    """Conferências determinísticas dos fatos do BPC (pedido de aposentar, renda de programa social, carnê)."""
    from app.cerebro import bpc_tod, catalogo

    if not catalogo.e_bpc(catalogo.familia_do_produto(getattr(produto, "config", {}) or {})):
        return
    pede_aposentar = bool(PEDIDO_DE_APOSENTAR.search(texto_lead)) and not _JA_APOSENTADO.search(texto_lead)
    pergunta = normalizar(resposta_curta.ultima_pergunta(historico))
    conhecidos = fatos_conhecidos or {}
    relacao_nova = next((f.valor for f in extracao.fatos if f.chave == "beneficiario_relacao"), None)
    relacao = str(relacao_nova or conhecidos.get("beneficiario_relacao") or "")
    for fato in list(extracao.fatos):
        trecho = normalizar(fato.trecho)
        if fato.chave == "beneficiario_relacao" and trecho and set(trecho.split()) <= _SO_SIM_OU_NAO:
            _descartar(extracao, fato, "sim_nao_nao_diz_quem_recebe")
        elif (fato.chave == "beneficiario_idade" and relacao not in ("", "proprio")
              and (achado := _IDADE_EM_PRIMEIRA_PESSOA.search(trecho)) and achado.group(1) == str(fato.valor)
              and not _CONDICAO_DE_QUEM_FALA.search(texto_lead)):
            _descartar(extracao, fato, "idade_de_quem_fala")
        elif fato.chave == "recebe_beneficio" and pede_aposentar and (
                fato.valor == "aposentadoria" or (fato.valor == "bpc" and PEDIDO_DE_APOSENTAR.search(trecho))):
            _descartar(extracao, fato, "pedido_de_aposentar")
        elif fato.chave == "recebe_beneficio" and fato.valor == "pensao_morte" and not _PENSAO_DE_MORTE.search(
                texto_lead + " " + trecho):
            # BPC P21: "recebo pensão do pai dele" (alimentícia) virava pensão por morte, que desqualifica.
            _descartar(extracao, fato, "pensao_sem_morte")
        elif fato.chave in ("renda_total_reais", "renda_casa") and _numero_ilegivel(fato.trecho, novas):
            # 14/12 (949b179d): "O salário do meu marido é de 1:8067" virou renda de R$ 18.067. Número com ":" (ou
            # outro formato que não é valor) não vira renda: a IA pergunta de novo (turno.LINHA_VALOR_ILEGIVEL).
            _descartar(extracao, fato, MOTIVO_VALOR_ILEGIVEL)
        elif fato.chave == "renda_total_reais" and str(fato.valor) != "0":
            trecho, texto_lead_renda = bpc_tod.frase_da_renda(produto, trecho, novas, texto_lead)
            if _PROGRAMA_SOCIAL.search(trecho) or _CONTRIBUICAO_AO_INSS.search(trecho):
                _descartar(extracao, fato, "renda_de_programa_social")
            elif _numero_solto(trecho) and (_PROGRAMA_SOCIAL.search(pergunta) or _PROGRAMA_SOCIAL.search(texto_lead_renda)
                                            or _CONTRIBUICAO_AO_INSS.search(texto_lead_renda)):
                _descartar(extracao, fato, "renda_de_programa_social")
    if "outro_beneficio" in extracao.sinais and _BPC_COM_OUTRO_NOME.search(texto_lead) \
            and not _OUTRO_BENEFICIO_NOMEADO.search(texto_lead):
        extracao.sinais = [s for s in extracao.sinais if s != "outro_beneficio"]
        extracao.rejeitados.append({"chave": "sinal:outro_beneficio", "valor": True, "trecho": texto_lead[:200],
                                    "motivo": "e_o_proprio_bpc"})


# Na ordem: perda e adoção antes (falam de bebê/filho também); gestante antes de pós-parto ("to grávida de novo, meu
# filho nasceu em 2024" segue a PARTE A, com caso duplo).
_SITUACAO_CONTADA: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("perda", re.compile(r"\b(?:perdi|perdeu|perda) (?:o |a |meu |minha |do |da |de )?(?:bebe|nenem|filh\w*|gestacao|gravidez)\b|"
                         r"\b(?:aborto|abortei|natimorto|nasceu morto|nasceu sem vida)\b")),
    ("adocao", re.compile(r"\b(?:adotei|adotamos|adotou|adocao|guarda (?:judicial|provisoria|para adocao|pra adocao))\b")),
    ("gestante", re.compile(r"\b(?:(?:to|tou|estou|ta|esta|fiquei|ficou) gravida|gestante|gravida de|esperando (?:um |uma |o |a )?"
                            r"(?:bebe|nenem|filh\w*)|gravidez de)\b")),
    ("pos_parto", re.compile(r"\b(?:(?:o |a |meu |minha )?(?:bebe|nenem|filh[oa]|crianca) (?:ja )?nasceu|tive (?:o |a |meu |minha |um |uma )?"
                             r"(?:bebe|nenem|filh[oa]|neném)|ganhei (?:o |a |meu |minha |um |uma )?(?:bebe|nenem|filh[oa])|"
                             r"dei a luz)\b")),
)
# A gravidez negada por inteiro, sem vírgula nem ponto entre a negação e o verbo (texto sem acento, COM a pontuação).
# "Não sei se tô grávida" também não é gestante, a não ser com o tempo de gestação ("de 3 ou 4 meses").
_NEGA_GRAVIDEZ = re.compile(
    r"\b(?:nao|nem|nunca)\s+(?:eu\s+|mais\s+|nao\s+)?(?:to|tou|estou|ta|esta|tava|estava|fiquei|sou)\s+(?:gravida|gestante)\b|"
    r"\bnao sei se (?:eu )?(?:to|tou|estou|ta|esta)\s+gravida\b(?!\s+de\s+(?:\w+\s+){1,3}mes)")


def _minusculo_com_pontuacao(texto: str) -> str:
    """Minúsculo e sem acento, mas com a pontuação (normalizar() tira a vírgula que separa "Não," de "tô grávida")."""
    sem = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", texto or ""))
    return "".join(c for c in sem if unicodedata.category(c) != "Mn").lower()


# Servidor público (pedido do dono, 28/11, todos os produtos): prefeitura, estado ou "concursado" não decidem sozinhos.
# Contratado temporário, comissionado e servidor de cidade sem regime próprio contribuem para o INSS (Lei 8.213, art. 11)
# e podem ter direito. Quem decide é o código, pela resposta do lead à pergunta do contracheque, nunca a IA.
REGIME_PROPRIO = re.compile(r"\b(?:instituto|regime proprio|rpps|previdencia (?:propria|municipal|do estado|estadual|"
                            r"da prefeitura)|ipsemg|iprev\w*|ipsm|iapep|igeprev|ipasgo|iprem|funprev\w*|"
                            # Militar (AA P41): o desconto do contracheque vai para o sistema dos militares.
                            r"pensao militar|fundo de saude militar|sistema de protecao social dos militares|"
                            r"regime militar|"
                            r"nao (?:desconta\w*|paga\w*|contribu\w*|tem|tinha) (?:para |pro |o |de )?inss)\b")
PERGUNTA_DO_REGIME = re.compile(r"\binss\b.{0,80}\b(?:instituto|regime proprio|previdencia propria)\b|"
                                r"\b(?:instituto|regime proprio|previdencia propria)\b.{0,80}\binss\b")
_ERA_INSS = re.compile(r"\b(?:inss|era (?:o )?inss|descontava (?:o )?inss|desconta (?:o )?inss)\b")
_NAO_SABE_REGIME = re.compile(r"\bnao (?:sei|lembro|faco ideia|tenho certeza)\b")


# 28/12: "Na época do acidente, você pagava o INSS por conta própria?" + "meu salário vem com desconto do INSS" é
# emprego com INSS (contratada da prefeitura); a conta usou a saída do emprego antigo e dispensou quem estava coberta.
_PERGUNTA_DA_DATA = re.compile(r"\b(?:epoca|data|dia|quando|momento)\b.{0,25}\bacident\w*.{0,80}\b(?:inss|carteira|registr\w*)\b|"
                               r"\b(?:inss|carteira|registr\w*)\b.{0,80}\b(?:epoca|data|dia|quando|momento)\b.{0,25}\bacident\w*")
_DESCONTO_EM_FOLHA = re.compile(
    r"\b(?:pagamento|salario|folha|contracheque|holerite)\b.{0,40}\bdescont\w*\b.{0,20}\binss\b|"
    r"\bdescont\w*\b.{0,20}\binss\b.{0,40}\b(?:pagamento|salario|folha|contracheque|holerite)\b|"
    r"\binss\b.{0,25}\bdescontad\w*\b.{0,40}\b(?:pagamento|salario|folha|contracheque|holerite)\b")
_NAO_E_FOLHA = re.compile(r"\b(?:nao|nunca|sem|aposent\w*|beneficio|bpc|loas|pensao|depois do acidente|hoje em dia|agora)\b")


def desconto_em_folha(texto: Any) -> bool:
    return bool(_DESCONTO_EM_FOLHA.search(normalizar(str(texto or ""))))


def _desconto_em_folha(extracao: Extracao, historico: list[dict[str, str]], novas: list[str], aceitas: set[str],
                       normalizar: Callable[[str], str]) -> None:
    fala = normalizar(" ".join(novas))
    if "vinculo_na_data" not in aceitas or any("?" in str(n) for n in novas) or not _DESCONTO_EM_FOLHA.search(fala) \
            or _NAO_E_FOLHA.search(fala) or REGIME_PROPRIO.search(fala) \
            or not _PERGUNTA_DA_DATA.search(normalizar(resposta_curta.ultima_pergunta(historico))):
        return
    extracao.fatos = [f for f in extracao.fatos if f.chave not in ("vinculo_na_data", "contribuiu_por_conta_propria")]
    extracao.fatos.append(FatoExtraido("vinculo_na_data", "clt", " ".join(novas)[:120]))


def _servidor_pelo_regime(extracao: Extracao, historico: list[dict[str, str]], novas: list[str], aceitas: set[str],
                          normalizar: Callable[[str], str]) -> None:
    chave = "vinculo_na_data" if "vinculo_na_data" in aceitas else "categoria" if "categoria" in aceitas else ""
    if not chave:
        return
    servidor, comum = (("servidor_estatutario", "clt") if chave == "vinculo_na_data" else ("estatutaria", "clt_ativa"))
    agora = normalizar(" ".join(novas))
    pergunta = normalizar(resposta_curta.ultima_pergunta(historico))
    if PERGUNTA_DO_REGIME.search(pergunta):
        # Resposta à pergunta do contracheque: o código grava o vínculo pelo que o lead disse.
        if REGIME_PROPRIO.search(agora):
            valor = servidor
        elif _ERA_INSS.search(agora) and not re.search(r"\bnao\b.{0,15}\binss\b", agora):
            valor = comum
        else:
            if _NAO_SABE_REGIME.search(agora):
                extracao.rejeitados.append({"chave": chave, "valor": "", "trecho": agora[:120],
                                            "motivo": "regime_nao_sabe"})
            return
        extracao.fatos = [f for f in extracao.fatos if f.chave != chave] + [FatoExtraido(chave, valor, agora[:120])]
        return
    todo_lead = normalizar(" ".join([m.get("texto") or "" for m in historico if m.get("autor") == "lead"] + list(novas)))
    for fato in [f for f in extracao.fatos if f.chave == chave and f.valor == servidor]:
        if not REGIME_PROPRIO.search(todo_lead):
            extracao.fatos.remove(fato)
            extracao.rejeitados.append({"chave": fato.chave, "valor": fato.valor, "trecho": fato.trecho,
                                        "motivo": "servidor_sem_regime"})


# Dono (10/12, confirmado em 29/12): no Auxílio-Acidente, cargo comissionado ou de confiança no serviço público na data do
# acidente desqualifica, mesmo com desconto do INSS. "Era INSS" virava carteira assinada e o lead seguia para o Closer.
# Vendedor comissionado e cargo de confiança em empresa são carteira comum: só vale com o serviço público dito.
_COMISSIONADO = re.compile(r"\bcomissionad[oa]s?\b|\bcargo (?:em|de|por) (?:comissao|confianca)\b")
_NAO_COMISSIONADO = re.compile(r"\b(?:nao|nunca|nem|sem ser)\b(?: \w+){0,3}? (?:comissionad\w*|cargo (?:em|de|por) (?:comissao|confianca))\b|"
                               r"\b(?:hoje|agora|atualmente|depois do acidente|antes do acidente)\b")
_SERVICO_PUBLICO = re.compile(r"\b(?:prefeitura|municip\w*|camara|secretaria (?:de|da|do|municipal|estadual)|governo|vereador\w*|"
                              r"(?:servidora?|servico|funcionari[oa]|cargo|setor|orgao) public[oa]|assembleia legislativa|"
                              r"(?:pelo|do|no|para o|pro) estado)\b")
_COM_CARTEIRA = re.compile(r"(?<!sem )(?<!nao tinha )(?<!nao era de )\b(?:carteira assinada|de carteira|clt)\b")
_PERGUNTA_DO_VINCULO = re.compile(r"\b(?:carteira|registrad\w*|clt|vinculo|trabalhava|contratad\w*)\b")


def _comissionado_na_data(extracao: Extracao, historico: list[dict[str, str]], novas: list[str], aceitas: set[str],
                          normalizar: Callable[[str], str]) -> None:
    if "vinculo_na_data" not in aceitas:
        return
    # Com a pontuação: "Não, era comissionado" (a carteira é que não tinha) não é "não era comissionado".
    agora = _minusculo_com_pontuacao(" ".join(novas))
    antes = [_minusculo_com_pontuacao(m.get("texto") or "") for m in historico if m.get("autor") == "lead"]
    pergunta = normalizar(resposta_curta.ultima_pergunta(historico))
    do_regime = bool(PERGUNTA_DO_REGIME.search(pergunta))
    # A fala de agora responde ao vínculo na data, ou agora veio só o regime de quem já tinha contado do cargo.
    fala = agora if _COMISSIONADO.search(agora) and (do_regime or _PERGUNTA_DO_VINCULO.search(pergunta)) else next(
        (f for f in reversed(antes) if _COMISSIONADO.search(f)), "") if do_regime or _DESCONTO_EM_FOLHA.search(agora) else ""
    if not fala or _NAO_COMISSIONADO.search(fala) or _COM_CARTEIRA.search(fala) or _COM_CARTEIRA.search(agora) \
            or _NAO_COMISSIONADO.search(agora) or any("?" in str(n) for n in novas) \
            or not _SERVICO_PUBLICO.search(" | ".join([*antes, agora])):
        return
    extracao.fatos = [f for f in extracao.fatos if f.chave not in ("vinculo_na_data", "contribuiu_por_conta_propria")]
    extracao.fatos.append(FatoExtraido("vinculo_na_data", "servidor_estatutario", fala[:120]))
    extracao.rejeitados = [r for r in extracao.rejeitados
                           if not (r.get("chave") == "vinculo_na_data" and r.get("motivo") == "servidor_sem_regime")]


def disse_que_era_comissionado(falas: list[str]) -> bool:
    return any(_COMISSIONADO.search(f) and not _NAO_COMISSIONADO.search(f) and not _COM_CARTEIRA.search(f)
               for f in map(_minusculo_com_pontuacao, falas))


# 19/12 (dono, Elson 289c334c): "eu recebo o auxílio incapacitado" é o auxílio por incapacidade (o auxílio-doença).
_SO_AUXILIO_DOENCA = re.compile(r"\b(?:b31|b91|encostad\w*|afastad\w*|auxilio ?doenca|auxilio (?:por |de |da )?(?:incapa\w*|enfermidade)|"
                                r"incapacidade temporaria)\b")
_E_AUXILIO_ACIDENTE = re.compile(r"\b(?:auxilio ?acidente|b36|b94|peculio|meio salario|metade do salario|vitalici\w*)\b")
_ADV = resposta_curta.ADVOGADO        # advogado, adivogado, adevogado, avogado (AA P09)
# 19/12 (Cláudio 598ccec6): "Fiz uma consulta com um advogado alguns anos atrás, mas não segui em frente" virou advogado no caso.
_ADVOGADO_DE_ANTES = re.compile(
    rf"\b(?:{_ADV}|adv|doutor\w*|dra)\b.{{0,60}}\bnao (?:segui\w*|fui|foi|fomos|fechei|fechamos|contratei|assinei|continuei|dei (?:andamento|seguimento))\b|"
    rf"\b(?:so|apenas) (?:fiz |foi |tive )?(?:uma )?(?:consulta|conversa|conversei)\b.{{0,30}}\b(?:{_ADV}|adv)\b|"
    rf"\b(?:tive|tinha|teve|tivemos|ja tive|ja teve|era) (?:um |uma )?(?:{_ADV}|adv|doutor\w*|dra)\b|"
    rf"\b(?:{_ADV}|doutor\w*|dra) (?:tinha|tava|estava|era|que eu tinha)\b|"
    rf"\b(?:{_ADV}|adv|doutor\w*|dra)\b.{{0,140}}\b(?:nao (?:e|esta|ta|cuida|mexe|faz) mais|larg\w*|desist\w*|"
    r"abandon\w*|deixa(?:r)? quiet\w*|parou|saiu do caso|nao quis mais|dispensei|cancelei|perdeu|nao conseguiu|"
    # Maternidade A03: a advogada de antes "que não me responde mais", "sumiu". Quem diz "tenho advogado" continua com a
    # guarda de _ADVOGADO_HOJE (sem retorno: análise da equipe, pela regra da conversa).
    r"nao (?:me )?(?:responde\w*|retorna\w*|da (?:mais )?retorno|fala mais nada|atende mais)|sumiu|perdi o contato|"
    r"nao consigo (?:mais )?falar com (?:ela|ele))\b|"
    rf"\b(?:tinha|tive) (?:falado|conversado|ido) (?:ate )?com (?:um|uma|outr[ao]) (?:{_ADV}|doutor\w*)\b|"
    rf"\b(?:sem|nao tenho (?:mais )?|nao estou com|nao to com) (?:nenhum |mais )?(?:{_ADV}|adv)\b|"
    # AA P09 (conversas reais): procurou e o advogado recusou ou largou; o escritório disse que não dava; um escritório
    # ligou e o lead não assinou nada. "Disse"/"falou" sozinhos não entram: "procurei um advogado e ele falou que ia
    # entrar" é advogado de hoje. Sempre com a guarda de _ADVOGADO_HOJE, e só para recusar o "sim" (nunca grava "nao").
    r"\bprocurei (?:um|uma|o|a)\b.{0,80}\b(?:disse que nao|falou que nao|nao dava|nao tinha|abandon\w*|desist\w*)|"
    r"\b(?:escritorio|pessoal)\b.{0,100}\b(?:negad\w*|nao deu|nao dava|disse que nao)|"
    r"\b(?:entrou|entraram|ligou|ligaram) em contato\b.{0,60}\bnao assin\w*")
# Advogado de outro assunto não é advogado deste pedido (pedido do dono, 28/11: "Sim, tenho advogado no meu BPC" num
# atendimento de Auxílio-Acidente não desqualifica; vale para todos os produtos).
_ASSUNTOS_DO_ADVOGADO = {
    "auxilio_acidente": r"auxilio ?acidente|acidente",
    "bpc": r"bpc|loas|beneficio assistencial",
    "salario_maternidade": r"salario ?maternidade|maternidade|licenca maternidade",
}
_OUTROS_ASSUNTOS = (r"bpc|loas|aposentadoria|aposentar|pensao|trabalhist\w*|rescis\w*|divorcio|guarda|inventario|"
                    r"consignado|emprestimo|revisao|auxilio ?doenca|salario ?maternidade|maternidade|auxilio ?acidente|"
                    r"criminal|familia|outro (?:processo|caso|assunto|beneficio)|outra (?:causa|coisa|acao)")


_CONJUGE = re.compile(r"\b(?:marido|esposo|esposa|mulher|companheir[oa]|conjuge)\b")


def _advogado_de_outro_assunto(texto: str, produto: Any) -> bool:
    """O lead fala de advogado, mas de outro assunto (outro benefício, trabalhista...) e não deste pedido."""
    if not re.search(rf"\b(?:{_ADV}|adv|doutor\w*|dra)\b", texto):
        return False
    from app.cerebro import catalogo

    familia = catalogo.familia_do_produto(getattr(produto, "config", {}) or {})
    proprio = _ASSUNTOS_DO_ADVOGADO.get("bpc" if familia.startswith("bpc") else familia, "")
    outros = [m.group(0) for m in re.finditer(rf"\b(?:{_OUTROS_ASSUNTOS})\b", texto)]
    outros = [o for o in outros if not (proprio and re.fullmatch(rf"(?:{proprio})", o))]
    if not outros:
        return False
    # "advogado do acidente e do BPC": cita também este pedido, fica com o extrator (e a confirmação do motor).
    return not (proprio and re.search(rf"\b(?:{proprio})\b", texto))


_ADVOGADO_HOJE = re.compile(r"\b(?:ainda (?:tenho|esta|ta|cuida)|atualmente|hoje (?:tenho|ela|ele)|esta cuidando|"
                            rf"ta cuidando|meu {_ADV} (?:esta|ta|e)|ja tenho {_ADV}|tenho {_ADV}|"
                            # 24/12 (Karina 2805cf00): "aí já entrou com advogado... até agora não deu resultado ainda".
                            rf"ja (?:entrou|entrei|entramos|entraram|estou|estamos|to) com (?:um |uma |o |a )?{_ADV}"
                            r"(?!.{0,80}\b(?:nao deu certo|desist\w*|perdi|perdeu|larg\w*|abandon\w*|negad[oa] de novo)\b))\b")
_SEQUELA_CONTADA = re.compile(
    r"\b(?:ate hoje|ainda|ficou|fiquei|fico|tenho|sinto|sente|com) .{0,40}\b(?:dificuldade\w*|dor\w*|doi|limitac\w*|"
    r"sequela\w*|manc\w*|bengala|muleta\w*|nao consigo|nao consegue|nao dobra|travad\w*|inchad\w*|fraqueza|"
    r"formigament\w*|dormente|pino\w*|placa\w*|platina)\b|"
    r"\b(?:dificuldade|dificil) (?:de|pra|para) (?:andar|anda|trabalhar|subir|abaixar|carregar|segurar|mexer|dobrar)\b|"
    r"\bnao consigo (?:mais )?(?:andar|trabalhar|correr|subir|abaixar|carregar|segurar|mexer(?! (?:\w+ )?(?:no|com|nesse|nisso)\b)|dobrar|fazer forca)\b|"
    r"\b(?:perdi|perdeu|amputa\w*) (?:o |a |os |as |um |uma |parte )?(?:dedo|dedos|mao|perna|pe|braco|movimento\w*|forca|"
    r"visao|olho|audicao)\b")
