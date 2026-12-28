"""O que o extrator de IA lê para o sistema escolher o contrato do BPC (dono, 27/12). Só no agente com mais de um modelo.

No BPC quem escreve quase nunca é quem vai receber: a mãe pelo filho, a filha pela mãe idosa. O extrator de IA interpreta a conversa e
devolve os fatos daqui; quem escolhe o modelo é a regra fixa de app/contrato/escolha.py, e app/cerebro/leitura_do_caso.py confere
palavra por palavra as respostas curtas. As falas que provam estes textos estão em avaliacao/contratos_bpc/.
"""

from __future__ import annotations

from typing import Any

from app.contrato import dados as cdados
from app.contrato import donos, escolha
from app.contrato.donos import ADULTO, CRIANCA, FATO_ASSINA, FATO_DECIDE, FATO_MAIOR, OUTRO, PROPRIO

# De quem são os dados do contrato, com o que já se sabe da conversa ("" = ainda não dá para saber).
REPRESENTADO = "representado"          # quem vai receber é adulto e quem escreve é outra pessoa

# Valores aceitos (mesmo formato de catalogo.FATOS_BPC: None = texto livre).
FATOS: dict[str, tuple[str, ...] | None] = {"beneficiario_nome": None, **escolha.VALORES}
FATOS_DO_ROGO: dict[str, tuple[str, ...] | None] = dict.fromkeys(donos.DO_ROGO)        # só onde o contrato é coletado

GUIA = {
    "beneficiario_nome": (
        "nome de quem VAI RECEBER o benefício, quando quem escreve é outra pessoa (\"é pra minha mãe, a dona Josefa\" = Josefa; "
        "a resposta a \"qual é o nome dele?\"). Nunca o nome de quem escreve, nem o de outro parente citado na conversa"),
    FATO_MAIOR: (
        "sim | nao (quem vai receber já é maior de idade? Só quando o lead diz isso SEM dizer a idade: \"já é de maior\", \"é "
        "adulto\", \"passou dos 18\", \"já passou dos 65\", \"trinta e poucos\" = sim; \"é de menor\", \"ainda não fez 18\" = nao. "
        "Com a idade dita, deixe vazio. \"O menor dos três\" é o caçula e \"maior que eu\" é a altura: não são idade)"),
    FATO_ASSINA: (
        "sim | nao | nao_sabe (quem vai RECEBER consegue ler e assinar? Nunca é sobre quem escreve por ele). sim = lê e assina, mesmo "
        "devagar, com óculos ou com a mão tremendo. nao_sabe = o lead contou que ele não lê ou não consegue assinar: \"é "
        "analfabeta\", \"só faz o nome\", \"assina com o dedo\", \"assina mas não lê\", \"lê mas não assina\", cego dos dois olhos, "
        "não segura a caneta. nao = só respondeu \"não\" à pergunta se ele lê e assina, sem dizer por quê. Se ele se corrigir "
        "(\"sim... mas é só o nome que ele faz\"), vale o que disse por último. Deixe vazio: \"acho que sim\", \"mais ou menos\", "
        "\"depende do dia\", só até que série estudou, não mexer em celular nem em link (\"analfabeta digital\"), não QUERER "
        "assinar, não conseguir IR até aí, quem escreve dizendo que é ELE quem lê ou assina, carteira assinada, ler lábios e LER "
        "(a doença). Se quem escreve é quem vai receber, só preencha quando o corpo não deixa (perdeu a mão, ficou cego)"),
    FATO_DECIDE: (
        "sim | nao (quem vai receber decide por si?). nao = tem curador, foi interditado, o lead disse que outra pessoa decide "
        "tudo por ele, ou que ele não entende o que assina. sim = o lead disse que ele decide as próprias coisas, é lúcido ou "
        "entende tudo. Nunca deduza da doença (\"tem Alzheimer\", \"é autista\", \"esquizofrenia\" = vazio). Também não "
        "contam: responder que NÃO tem curador, cuidador, procuração, não entender de celular, precisar de ajuda para tomar banho, "
        "casa ou rua interditada, alguém só ter sugerido a curatela"),
    "rogo_nome": (
        "nome de quem vai assinar NO LUGAR de quem vai receber, quando ele é adulto e não lê ou não consegue assinar. Só quando a "
        "conversa trata disso. Se o lead diz que é ele mesmo (\"sou eu\"), sem o nome, deixe vazio"),
    "rogo_cpf": "CPF dessa pessoa que vai assinar no lugar; nunca o de quem vai receber",
    "rogo_parentesco": (
        "o que essa pessoa é de QUEM VAI RECEBER (a mãe recebe e a filha assina = \"Filha\"). \"É meu irmão\" diz o que ele é de "
        "quem escreve: só preencha se der para saber o parentesco com quem vai receber; na dúvida, vazio"),
}

# De quem é cada dado do contrato em cada situação (no lugar de catalogo.GUIA_DO_ASSINANTE, que é um texto por produto).
_ASSINANTE = {
    CRIANCA: (
        "Quem vai receber tem menos de 18 anos, então quem ASSINA é o responsável que está conversando (mãe, pai ou quem tem a guarda). "
        "nome_completo, cpf, rg, estado_civil, profissao, nacionalidade, naturalidade, filiacao, email e o endereço são do "
        "responsável; os campos com _menor são de quem vai receber, também quando ele já tem 16 ou 17 anos."),
    PROPRIO: (
        "Quem escreve é quem vai receber e assina por si: todos os dados do contrato são dele. Dado de filho, cônjuge ou outro "
        "parente não entra no contrato, e os campos com _menor ficam vazios."),
    REPRESENTADO: (
        "Quem vai receber é ADULTO e quem escreve é outra pessoa (filha, esposa, irmão). O contrato é de quem vai RECEBER: "
        "nome_completo, cpf, rg, estado_civil, profissao, nacionalidade, naturalidade, filiacao, email e o endereço são dessa "
        "pessoa, nunca de quem escreve. Se vier um dado de quem escreve (\"o meu CPF é\", \"eu sou solteira\"), não grave "
        "nesses campos; o nome e o CPF de quem vai assinar no lugar vão em rogo_nome e rogo_cpf. Os campos com _menor ficam vazios."),
    "": (
        "Ainda não se sabe quem vai receber ou a idade dele. Se tiver menos de 18 anos, quem assina é o responsável que está "
        "conversando: os campos sem _menor são do responsável e os com _menor são de quem vai receber. Se for adulto, os campos "
        "sem _menor são de quem vai receber, mesmo que outra pessoa esteja conversando."),
}
# Os quatro campos cujo texto padrão diz "de quem assina o contrato": no adulto representado por outra pessoa, isso está errado.
_DO_TITULAR = {
    "nome_completo": " (de quem VAI RECEBER o benefício; nunca o de quem escreve por ele, nem um nome tirado de uma filiação)",
    "nacionalidade": " (de quem vai receber, ex.: brasileira)",
    "naturalidade": " (cidade onde nasceu quem vai receber; não é a cidade do endereço)",
    "filiacao": (" (só os nomes do pai e da mãe de quem vai receber, no formato \"Nome da mãe e Nome do pai\"; estes nomes nunca vão "
                 "para nome_completo)"),
}

# "Contrato manual" (a IA sai e a equipe faz): com mais de um modelo, o adulto que não assina tem contrato próprio (a rogo) e o que
# tem curador é lido em titular_decide. Sem isto, o sinal tirava a IA da conversa antes de a regra escolher.
CONTRATO_MANUAL = (
    "(só na fase do contrato): pede contrato físico, de papel; ou quem vai receber tem MENOS de 18 anos e quem assina não é pai, mãe ou "
    "tutor com guarda (avó ou tia sem guarda, procurador) ou também é menor de idade. NÃO é: adulto que não sabe ler, só assina "
    "o nome, usa a digital ou não consegue assinar (isso é titular_assina); adulto com curador (isso é titular_decide); mãe ou "
    "pai assinando pelo filho menor; CPF da criança ainda não emitido (fica pendente); dificuldade pontual com o link (isso é "
    "dificuldade_assinatura).")
AUDITOR_DO_CONTRATO_MANUAL = (
    "NECESSÁRIO FAZER O CONTRATO MANUALMENTE", "a equipe prepara o contrato fora do fluxo automático",
    "pediu contrato físico, de papel; quem vai receber tem menos de 18 anos e quem assina NÃO é pai, mãe ou tutor com guarda (avó ou "
    "tia sem guarda, procurador) ou também é menor de idade",
    "o fluxo automático ainda é possível; adulto que não sabe ler, só assina o nome, usa a digital ou não consegue assinar (o "
    "escritório tem contrato próprio para isso); mãe ou pai assinando pelo filho menor; CPF da criança ainda não emitido; "
    "dificuldade pontual no link (isso seria dificuldade_assinatura)",
    "Diga que a equipe vai preparar o contrato do jeito certo para o caso dele e entrar em contato.",
    "Siga com o fluxo normal de assinatura.")


def situacao(fatos: dict[str, Any] | None) -> str:
    """crianca, proprio, representado ou vazio (falta a idade ou para quem é)."""
    faixa, fala = donos.faixa(fatos), donos.quem_fala(fatos)
    if faixa == CRIANCA:
        return CRIANCA
    if fala == PROPRIO:
        return PROPRIO                    # sem a idade também: seja qual for, os dados são de quem escreve
    return REPRESENTADO if faixa == ADULTO and fala == OUTRO else ""


def linhas_do_contrato(da_situacao: str, guia_do_campo: dict[str, str]) -> list[str]:
    """Os campos do contrato para o extrator, dizendo de quem é cada um NESTA conversa."""
    representado = da_situacao == REPRESENTADO
    pedir = {**cdados.PEDIR, **(cdados.PEDIR_TITULAR_ADULTO | cdados.PEDIR_DO_TITULAR if representado else {})}
    guia = {**guia_do_campo, **(_DO_TITULAR if representado else {})}
    adulto = da_situacao in (PROPRIO, REPRESENTADO)
    linhas = [f"- {fato}: {pedir.get(campo, campo)}{guia.get(fato, '')}" for campo, fato in cdados.CAMPOS.items()
              if not (adulto and fato in donos.DO_MENOR.values())]
    return [*linhas, _ASSINANTE.get(da_situacao, _ASSINANTE[""])]


def validar_valor(chave: str, valor: Any) -> str | None:
    """O valor de um fato do caso, ou None quando não é aceito ("minha mãe" não é nome, "talvez" não é resposta)."""
    texto = " ".join(str(valor or "").split())
    regra = {**FATOS, **FATOS_DO_ROGO}.get(chave)
    if regra:
        texto = texto.lower()
        return texto if texto in regra else None
    if chave in ("beneficiario_nome", "rogo_nome"):
        partes = texto.split()
        while len(partes) > 1 and partes[0].lower().strip(".") in donos._TRATAMENTO:      # "dona Josefa" vai Josefa no contrato
            partes = partes[1:]
        texto = " ".join(partes)
        return cdados.capitalizar(texto)[:120] if donos.nome_proprio(texto) else None
    if chave == "rogo_cpf":
        return cdados.formatar_cpf(texto) or texto[:30] or None
    return texto[:60] or None
