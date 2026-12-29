"""Dados do contrato: validação, variáveis do modelo da ZapSign e textos. Tudo puro (sem banco, sem rede)."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any

UFS = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
       "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}
# Nome do estado (minúsculo, sem acento) -> sigla. O lead escreve "Minas gerais": sem a tabela, o contrato cortava "MI",
# pedia o estado de novo e, com o mesmo valor repetido, a conversa ia para a equipe (contrato_correcao_repetida).
NOMES_UF = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA", "ceara": "CE",
    "distrito federal": "DF", "espirito santo": "ES", "goias": "GO", "maranhao": "MA", "mato grosso": "MT",
    "mato grosso do sul": "MS", "minas gerais": "MG", "minas": "MG", "para": "PA", "paraiba": "PB", "parana": "PR",
    "pernambuco": "PE", "piaui": "PI", "rio de janeiro": "RJ", "rio grande do norte": "RN", "rio grande do sul": "RS",
    "rondonia": "RO", "roraima": "RR", "santa catarina": "SC", "sao paulo": "SP", "sergipe": "SE", "tocantins": "TO",
}


def normalizar_uf(valor: Any) -> str | None:
    """Sigla do estado a partir do que o lead escreveu: "MG", "mg.", "Minas Gerais", "minas gerais/MG", "Estado de SP".
    None = não reconhecido (o contrato pede o estado de novo)."""
    import unicodedata

    texto = unicodedata.normalize("NFD", str(valor or ""))
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn").lower()
    texto = re.sub(r"[^a-z]+", " ", texto).strip()
    texto = re.sub(r"^(?:estado|est|uf)(?: d[eoa])? ", "", texto)
    if not texto:
        return None
    if texto.upper() in UFS:
        return texto.upper()
    # O nome mais longo que aparece inteiro ("mato grosso do sul" antes de "mato grosso").
    for nome in sorted(NOMES_UF, key=len, reverse=True):
        if re.search(rf"\b{nome}\b", texto):
            return NOMES_UF[nome]
    partes = texto.split()
    siglas = {p.upper() for p in partes if p.upper() in UFS}
    return siglas.pop() if len(siglas) == 1 and len(partes) <= 3 else None


def formatar_cpf(valor: Any) -> str | None:
    """CPF válido formatado (000.000.000-00), em qualquer formato de entrada. None = dígitos não conferem."""
    if not cpf_valido(valor):
        return None
    c = _digitos(valor)
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}"

# Campo do contrato -> fato do lead que o preenche (o extrator usa as chaves da direita).
CAMPOS: dict[str, str] = {
    "nome": "nome_completo", "estado_civil": "estado_civil", "profissao": "profissao", "cpf": "cpf", "rg": "rg",
    "endereco": "endereco", "numero": "numero_casa", "complemento": "complemento", "bairro": "bairro",
    "cidade": "cidade", "estado": "uf", "cep": "cep", "telefone": "telefone_contrato", "email": "email",
    "nomecompletomenor": "nome_menor", "cpfdomenor": "cpf_menor",
    # Qualificação completa do BPC infantil (o n8n mandava; ficavam de fora). Sem _menor = de quem assina (o
    # responsável); com _menor = da criança. Opcionais: só são exigidos se o modelo da ZapSign do agente pedir
    # (obrigatorios do modelo, que chegam ao turno em entrada.obrigatorios_contrato).
    "nacionalidade": "nacionalidade", "naturalidade": "naturalidade", "filiacao": "filiacao",
    "nacionalidadedomenor": "nacionalidade_menor", "naturalidadedomenor": "naturalidade_menor",
    "filiacaodomenor": "filiacao_menor",
}
OBRIGATORIOS_PADRAO = ("nome", "cpf", "endereco", "numero", "bairro", "cidade", "estado", "cep")

# Contrato a rogo (27/12): quem recebe não sabe ou não consegue ler e assinar, e outra pessoa assina no lugar. Fora de
# CAMPOS de propósito: CAMPOS entra no extrator e na tela de todos os produtos; estes só valem para o agente que tem mais de
# um modelo de contrato (app/contrato/escolha.py).
CAMPOS_A_ROGO: dict[str, str] = {"rogo_nome": "rogo_nome", "rogo_cpf": "rogo_cpf", "rogo_parentesco": "rogo_parentesco"}
# As duas testemunhas são pessoas do escritório, cadastradas uma vez na tela; a IA nunca pergunta delas ao lead.
CAMPOS_DAS_TESTEMUNHAS = ("testemunha1_nome", "testemunha1_cpf", "testemunha2_nome", "testemunha2_cpf")

PEDIR = {
    "nome": "seu nome completo", "cpf": "o seu CPF", "endereco": "o nome da sua rua ou avenida",
    "numero": "o número da sua casa", "bairro": "o seu bairro", "cidade": "a sua cidade",
    "estado": "o seu estado (a sigla, como MG ou SP)", "cep": "o seu CEP", "email": "o seu e-mail",
    "cpfdomenor": "o CPF do(a) menor", "estado_civil": "o seu estado civil", "profissao": "a sua profissão",
    "rg": "o seu RG", "telefone": "o seu telefone com DDD",
    "nomecompletomenor": "o nome completo do(a) menor",
    "nacionalidade": "a sua nacionalidade", "naturalidade": "a sua naturalidade (cidade onde você nasceu)",
    "filiacao": "a sua filiação (nome do seu pai e da sua mãe)",
    "nacionalidadedomenor": "a nacionalidade do(a) menor",
    "naturalidadedomenor": "a naturalidade do(a) menor (cidade onde nasceu)",
    "filiacaodomenor": "a filiação do(a) menor (nome do pai e da mãe)",
}
PEDIR_A_ROGO = {
    "rogo_nome": "o nome completo de quem vai assinar por ele(a)",
    "rogo_cpf": "o CPF de quem vai assinar por ele(a)",
    "rogo_parentesco": "o parentesco de quem vai assinar por ele(a)",
}
# Contrato de um adulto combinado com outra pessoa (a filha pela mãe): os dados são de quem vai receber.
PEDIR_DO_TITULAR = {
    "nome": "o nome completo de quem vai receber o benefício", "cpf": "o CPF de quem vai receber o benefício",
    "rg": "o RG de quem vai receber o benefício", "endereco": "o nome da rua ou avenida de quem vai receber o benefício",
    "numero": "o número da casa de quem vai receber o benefício", "bairro": "o bairro de quem vai receber o benefício",
    "cidade": "a cidade de quem vai receber o benefício",
    "estado": "o estado de quem vai receber o benefício (a sigla, como MG ou SP)",
    "cep": "o CEP de quem vai receber o benefício",
}

# Mapeamento padrão: os 22 nomes do modelo usado pela LawChat (texto exato da variável na ZapSign).
MAPEAMENTO_PADRAO: list[dict[str, str]] = [
    {"variavel": "NOME", "campo": "nome"}, {"variavel": "Estado Civil", "campo": "estado_civil"},
    {"variavel": "Profissão", "campo": "profissao"}, {"variavel": "CPF", "campo": "cpf"},
    {"variavel": "RG", "campo": "rg"}, {"variavel": "Endereço", "campo": "endereco"},
    {"variavel": "Número", "campo": "numero"}, {"variavel": "Complemento", "campo": "complemento"},
    {"variavel": "Bairro", "campo": "bairro"}, {"variavel": "Cidade", "campo": "cidade"},
    {"variavel": "Estado", "campo": "estado"}, {"variavel": "CEP", "campo": "cep"},
    {"variavel": "Telefone", "campo": "telefone"}, {"variavel": "Email", "campo": "email"},
    {"variavel": "DATA", "campo": "@data_geracao"},
    {"variavel": "Qual o nome completo do(a) menor?", "campo": "nomecompletomenor"},
    {"variavel": "Qual o CPF do(a) menor?", "campo": "cpfdomenor"},
    # Nomes exatos do modelo do n8n (docs/n8n/contrato_zapsign.md, variáveis 18 a 22). "da mae" é o nome da variável
    # no modelo; o campo é de quem assina (o responsável), seja mãe, pai ou guardião.
    {"variavel": "Nacionalidade do(a) menor", "campo": "nacionalidadedomenor"},
    {"variavel": "Naturalidade do(a) menor", "campo": "naturalidadedomenor"},
    {"variavel": "filiação do(a) menor", "campo": "filiacaodomenor"},
    {"variavel": "Naturalidade da mae", "campo": "naturalidade"},
    {"variavel": "filiação da mae", "campo": "filiacao"},
]

# ---------------------------------------------------------------- reconhecer a variável do modelo (uma regra só)
# 12/12 (dono, migração da Karina): "mude isso no sistema de reconhecer caso tenha variáveis novas". A tela da ZapSign
# tinha uma lista própria, menor, e marcava "fora do padrão" (e tirava do contrato) os dados da criança e da mãe. A regra
# mora aqui e o painel usa a resposta do servidor (GET /integracoes/zapsign/modelos -> "sugestoes").
def _chave_variavel(nome: Any) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", str(nome or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[{}]", "", s)
    s = re.sub(r"\((?:a|o|sua|seu)\)", "", s)          # "do(a) menor" = "do menor"
    s = re.sub(r"[_\-?!.:;,()/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_SINONIMOS = {
    "nome": "nome", "nome completo": "nome", "nome do cliente": "nome", "nome do contratante": "nome",
    "cpf": "cpf", "rg": "rg", "identidade": "rg", "documento de identidade": "rg",
    "endereco": "endereco", "logradouro": "endereco", "rua": "endereco", "endereco completo": "endereco",
    "numero": "numero", "n": "numero", "no": "numero", "numero da casa": "numero",
    "complemento": "complemento", "bairro": "bairro", "cidade": "cidade", "municipio": "cidade",
    "estado": "estado", "uf": "estado", "cep": "cep",
    "telefone": "telefone", "celular": "telefone", "whatsapp": "telefone", "telefone de contato": "telefone",
    "email": "email", "e mail": "email", "endereco eletronico": "email",
    "profissao": "profissao", "ocupacao": "profissao", "estado civil": "estado_civil",
    "nacionalidade": "nacionalidade", "naturalidade": "naturalidade", "filiacao": "filiacao",
    "data": "@data_geracao", "data atual": "@data_geracao", "data de hoje": "@data_geracao",
    "data assinatura": "@data_geracao", "data da assinatura": "@data_geracao", "data do contrato": "@data_geracao",
}
_DO_MENOR = ((r"\bcpf\b", "cpfdomenor"), (r"\bnacionalidade\b", "nacionalidadedomenor"),
             (r"\bnaturalidade\b", "naturalidadedomenor"), (r"\bfiliacao\b", "filiacaodomenor"),
             (r"\bnome\b", "nomecompletomenor"))
_DE_QUEM_ASSINA = ((r"\bcpf\b", "cpf"), (r"\bnacionalidade\b", "nacionalidade"), (r"\bnaturalidade\b", "naturalidade"),
                   (r"\bfiliacao\b", "filiacao"), (r"\bnome\b", "nome"), (r"\bestado civil\b", "estado_civil"),
                   (r"\bprofissao\b", "profissao"), (r"\brg\b", "rg"), (r"\bidentidade\b", "rg"))


def campo_da_variavel(variavel: Any) -> str | None:
    """Campo do sistema para uma variável do modelo da ZapSign: o padrão da LawChat, um sinônimo conhecido ou o sentido
    (dado da criança: "menor", "criança", "filho(a)"; de quem assina: "mãe", "pai", "responsável", "genitora"...).
    None = o sistema não sabe preencher (fica "fora do padrão" na tela)."""
    chave = _chave_variavel(variavel)
    if not chave:
        return None
    for item in MAPEAMENTO_PADRAO:
        if _chave_variavel(item["variavel"]) == chave:
            return item["campo"]
    if chave in _SINONIMOS:
        return _SINONIMOS[chave]
    tabela = _DO_MENOR if re.search(r"\b(menor|crianca|filh[oa]|beneficiari[oa]|dependente)\b", chave) else \
        _DE_QUEM_ASSINA if re.search(r"\b(mae|pai|responsavel|representante|genitor[a]?|contratante|tutor[a]?|guardia[o]?)\b", chave) \
        else None
    for padrao, campo in tabela or ():
        if re.search(padrao, chave):
            return campo
    # Pergunta escrita no modelo ("Qual o seu CPF?", "Qual a sua profissão?"): tira o "qual o/a seu/sua" e tenta de novo.
    curta = re.sub(r"^(qual|quais) (e )?(o|a|os|as)? ?(seu|sua|seus|suas)? ?", "", chave).strip()
    return _SINONIMOS.get(curta) if curta != chave else None


# "Rogado" é quem assina no lugar; "rogante", quem não sabe ou não consegue assinar (o titular). No contrato a rogo o
# "representante" ou "responsável" do modelo também é quem assina no lugar.
_QUEM_ASSINA_A_ROGO = re.compile(r"\ba rogo\b|\brogad[oa]\b|\bassina(?:nte)? (?:por|pel[oa]|no lugar)\b|\bem nome d[eoa]\b"
                                 r"|\b(?:representante|responsavel|procurador[a]?)\b")
_REPRESENTANTE = re.compile(r"\b(?:representante|responsavel|tutor[a]?|guardia[o]?|genitor[a]?)\b")
_DO_ROGO = ((r"\bcpf\b", "rogo_cpf"), (r"\b(?:parentesco|vinculo|relacao)\b", "rogo_parentesco"),
            (r"\b(?:nome|assina(?:nte)?|assinatura|rogad[oa]|quem|a rogo)\b", "rogo_nome"))
_TITULAR = re.compile(r"\b(?:rogante|titular|contratante|outorgante|cliente|beneficiari[oa]|segurad[oa]|requerente)\b")


def campo_da_variavel_do_caso(variavel: Any, uso: str) -> str | None:
    """Como campo_da_variavel, para o modelo escolhido para um caso (tela dos três campos). Só ela conhece as variáveis do
    contrato a rogo e das testemunhas, que não existem para quem tem um modelo só."""
    chave = _chave_variavel(variavel)
    if uso == "a_rogo":
        if re.search(r"\btestemunhas?\b", chave):
            n = "2" if re.search(r"\b(?:2|segunda|dois|duas|ii)\b", chave) else "1"
            return f"testemunha{n}_cpf" if re.search(r"\bcpf\b", chave) else \
                f"testemunha{n}_nome" if not re.search(r"\b(?:rg|endereco|telefone|e mail|email)\b", chave) else None
        if _QUEM_ASSINA_A_ROGO.search(chave) or re.search(r"\b(?:parentesco|vinculo)\b", chave):
            return next((campo for padrao, campo in _DO_ROGO if re.search(padrao, chave)), None)
    if uso == "adulto" and _REPRESENTANTE.search(chave):
        return None                      # adulto assina por ele mesmo: não há representante para preencher
    if uso in ("adulto", "a_rogo") and re.search(r"\b(?:mae|pai)\b", chave) and re.search(r"\b(?:nome|cpf|rg)\b", chave):
        return None                      # "nome da mãe" aqui é a filiação dele(a), não quem contrata
    campo = campo_da_variavel(variavel)
    if campo is None and _TITULAR.search(chave):
        campo = next((c for padrao, c in _DE_QUEM_ASSINA if re.search(padrao, chave)), None)
    # Titular adulto: "nome do(a) beneficiário(a)" é ele, não uma criança.
    return _PROPRIO_DO_MENOR.get(campo or "", campo) if uso in ("adulto", "a_rogo") else campo


TEXTOS = {
    "link": "Segue o link de contrato:\n{link}",
    # Link mandado logo depois do áudio e do vídeo de como assinar (o roteiro do agente tem a seção de mídias).
    "link_com_midia": ("SUA DOCUMENTAÇÃO JÁ ESTÁ PRONTA PARA ASSINATURA 📝\n\nAssista o vídeo acima até o final antes de "
                       "assinar, para que a assinatura seja feita da maneira correta. É bem simples: toque no link "
                       "abaixo e siga o passo a passo.\n\n{link}\n\nConseguiu abrir o link certinho?"),
    "nova_versao": "Contrato atualizado. Segue o novo link para assinatura:\n{link}",
    "mesmo_link": "Segue novamente o link do seu contrato:\n{link}",
    "imprevisto": "Tive um imprevisto para gerar seu contrato agora. Vou tentar novamente em instantes, tudo bem?",
    "equipe_envia": "Recebi todos os seus dados. A nossa equipe já foi avisada e vai cuidar do seu contrato por aqui.",
    "limite": "Seu contrato já foi atualizado algumas vezes. Para essa nova alteração, nossa equipe vai falar com você por aqui.",
    "ja_assinado": "Seu contrato já está assinado. Está tudo certo por aqui!",
    "pos_assinatura": ("✅ Assinatura confirmada!\n\nAcabamos de verificar e seu contrato foi assinado com sucesso. "
                       "Está tudo certo por aqui! 🎉\n\nA partir de agora, nossa equipe dá andamento ao seu caso e você "
                       "será informado(a) sobre cada nova etapa. Se surgir qualquer dúvida, é só nos chamar por aqui.\n\n"
                       "Obrigado pela confiança! 🤝"),
    # 19/12 (dono): tom de ajuda, nunca de cobrança ("verifiquei que o senhor não concluiu" espanta quem achou que assinou).
    "pendente": ("Que bom que você me avisou! 😊 A sua assinatura ainda não apareceu para mim, às vezes fica faltando só uma "
                 "etapinha no final. Dá uma olhadinha no link, e se aparecer qualquer dúvida eu te ajudo por aqui:\n{link}"),
    "conferir": "Vou pedir para a nossa equipe conferir a sua assinatura e já te retorno.",
    "lembrete": "Oi! Passando para lembrar do seu contrato. É só tocar no link para assinar:\n{link}",
    # Lembrete para quem já abriu o link e não terminou (o lembrete contextual).
    "lembrete_abriu": ("Oi! Tudo bem? 😊 Ficou alguma dúvida na hora de assinar? Às vezes a selfie ou o código dão um "
                       "trabalhinho mesmo. Se quiser, eu te ajudo por aqui, sem pressa. O link é este:\n{link}"),
    # "Já assinei", mas abriu e não concluiu: pergunta onde travou.
    "travou": ("Que bom que você me avisou! 😊 Parece que faltou só uma etapinha no final para a assinatura ficar completa, e "
               "isso é bem comum. Pode ter sido a selfie, a foto do documento ou o código. Me conta em qual parte você parou "
               "que eu te ajudo. O link é este:\n{link}"),
    # Documento cancelado, recusado, excluído ou vencido: nunca o link velho.
    "cancelado": ("Conferi aqui e esse contrato não está mais disponível para assinatura. Nossa equipe vai falar com "
                  "você por aqui para resolver, tudo bem?"),
    # Telefone ou e-mail do signatário trocado sem contrato novo.
    "contato_atualizado": "Pronto, atualizei o seu contato no contrato. O link para assinar continua o mesmo:\n{link}",
}

from app.contrato.resumo import PROMPT_PADRAO as PROMPT_RESUMO  # noqa: E402  (o prompt de fábrica mora em resumo.py)

NOTAS_CAUSA = {
    "sem_credito": "a conta da ZapSign está sem créditos (documentos) no plano. Compre créditos ou mude o plano da ZapSign para a IA voltar a gerar contratos.",
    "plano_pendente": "o plano da ZapSign está com pagamento pendente ou vencido. Regularize o plano para a IA voltar a gerar contratos.",
    "pagamento": "a ZapSign recusou o pedido por falta de pagamento ou de créditos na conta. Regularize a conta da ZapSign para a IA voltar a gerar contratos.",
    "limite": "a conta da ZapSign atingiu o limite de documentos. Aumente o limite ou o plano da ZapSign.",
    "chave": "a ZapSign recusou a chave de acesso cadastrada (inválida, vencida ou sem permissão). Confira a chave em Integrações.",
    "modelo": "a ZapSign não aceitou o pedido (modelo de contrato não encontrado ou alterado). Confira o modelo em Integrações.",
    "modelo_excluido": "o modelo de contrato que a IA usa foi excluído na ZapSign. Escolha o modelo novo em Integrações › ZapSign para a IA voltar a gerar contratos.",
    "dados_em_branco": "o contrato sairia com dado em branco. Complete o cadastro ou ajuste o modelo na ZapSign.",
    "sem_integracao": "não há chave da ZapSign ou modelo de contrato cadastrado para este escritório.",
    # {caso} e {tem}: app/contrato/escolha.py motivo_sem_modelo
    "sem_modelo_do_caso": "este agente tem mais de um modelo de contrato, mas nenhum para este caso.",
    "fora_do_ar": "a ZapSign não respondeu. O sistema vai tentar de novo sozinho.",
}


@dataclass(frozen=True)
class CampoInvalido:
    campo: str
    pedir: str
    pergunta: str = ""      # a pergunta inteira, quando "me passa {pedir}" não serve ("Quantos anos tem quem vai receber?")


def _texto(valor: Any) -> str:
    return re.sub(r"\s+", " ", str(valor or "")).strip()


def _digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def cpf_valido(valor: Any) -> bool:
    cpf = _digitos(valor)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(cpf[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(cpf[tamanho]):
            return False
    return True


def idade_do_titular(fatos: dict[str, Any] | None) -> int | None:
    """Idade de quem vai receber o benefício (beneficiario_idade), se o lead disse."""
    try:
        return int(str((fatos or {}).get("beneficiario_idade") or "").strip())
    except ValueError:
        return None


_CAMPOS_DO_MENOR = ("nomecompletomenor", "cpfdomenor", "nacionalidadedomenor", "naturalidadedomenor", "filiacaodomenor")
_PROPRIO_DO_MENOR = {"nomecompletomenor": "nome", "cpfdomenor": "cpf", "nacionalidadedomenor": "nacionalidade",
                     "naturalidadedomenor": "naturalidade", "filiacaodomenor": "filiacao"}
# Titular com 18 anos ou mais num contrato coletado por outra pessoa (a mãe conversa pela filha adulta) ou num modelo
# infantil: os dados que o responsável daria (o BLOCO B do roteiro) passam a ser os do(a) titular. Reteste real
# (B0749): o contrato de uma beneficiária de 19 anos saiu só com nome, CPF e endereço ("profissao: Não informado").
CAMPOS_DO_TITULAR_ADULTO = ("nacionalidade", "naturalidade", "estado_civil", "profissao", "filiacao")
PEDIR_TITULAR_ADULTO = {
    "nacionalidade": "a nacionalidade de quem vai receber o benefício",
    "naturalidade": "a naturalidade de quem vai receber o benefício (cidade onde nasceu)",
    "estado_civil": "o estado civil de quem vai receber o benefício",
    "profissao": "a profissão de quem vai receber o benefício (\"do lar\" ou \"desempregado(a)\" também valem)",
    "filiacao": "a filiação de quem vai receber o benefício (nome do pai e da mãe)",
}
MARCA_SEM_RESPOSTA = "_campos_sem_resposta"     # o mesmo valor de turno.MARCA_SEM_RESPOSTA: "não sei" = pendente


def _faltam_do_titular_adulto(brutos: dict[str, Any], fatos: dict[str, Any], modelo_infantil: bool) -> list[CampoInvalido]:
    relacao = str(fatos.get("beneficiario_relacao") or "").strip().lower()
    if not modelo_infantil and relacao in ("", "proprio", "próprio", "nao_sabe"):
        return []
    pendentes = {str(c) for c in (fatos.get(MARCA_SEM_RESPOSTA) or []) if c}
    return [CampoInvalido(c, PEDIR_TITULAR_ADULTO[c]) for c in CAMPOS_DO_TITULAR_ADULTO
            if c not in pendentes and not _texto((brutos or {}).get(c))]


def dados_dos_fatos(fatos: dict[str, Any]) -> dict[str, str]:
    """Campos do contrato a partir dos fatos vigentes do lead."""
    dados = {campo: _texto(fatos.get(fato)) for campo, fato in CAMPOS.items() if _texto(fatos.get(fato))}
    idade = idade_do_titular(fatos)
    if idade is not None and idade >= 18:
        # Bateria real (B0749): beneficiária de 19 anos com o contrato infantil ("DADOS DA CRIANÇA", responsável). Com 18
        # anos ou mais ela é a titular e assina: os dados gravados como "do(a) menor" são os dela e valem no lugar.
        for proprio, do_menor in (("nome", "nomecompletomenor"), ("cpf", "cpfdomenor"),
                                  ("nacionalidade", "nacionalidadedomenor"), ("naturalidade", "naturalidadedomenor"),
                                  ("filiacao", "filiacaodomenor")):
            if do_menor in dados:
                dados[proprio] = dados[do_menor]
        for campo in _CAMPOS_DO_MENOR:
            dados.pop(campo, None)
    if "nome" not in dados and _texto(fatos.get("nome")) and len(_texto(fatos.get("nome")).split()) >= 2:
        dados["nome"] = _texto(fatos.get("nome"))
    # "sem complemento" é a resposta do lead (para a IA não perguntar de novo), não vai escrito no contrato.
    if re.fullmatch(r"(?i)\s*(sem complemento|n[aã]o tem|nenhum|-)\s*", dados.get("complemento", "")):
        dados.pop("complemento")
    return dados


def _assina_o_pai_ou_a_mae(dados: dict[str, Any]) -> bool:
    """29/12 (teste do BPC TOD): quem assina já está na filiação da criança com o mesmo nome completo: é a mãe ou o pai, e o
    contrato não para para perguntar o parentesco."""
    def limpo(valor: Any) -> str:
        sem_acento = "".join(c for c in unicodedata.normalize("NFKD", str(valor or "").lower()) if not unicodedata.combining(c))
        return re.sub(r"[^a-z ]+", " ", sem_acento).strip()

    quem = " ".join(limpo(dados.get("nome")).split())
    pais = [" ".join(limpo(p).split()) for p in re.split(r"\s+e\s+|[,;/()\n]", str(dados.get("filiacaodomenor") or ""))]
    return len(quem.split()) >= 2 and quem in pais


def validar_dados(brutos: dict[str, Any], telefone_da_conversa: str | None = None,
                  obrigatorios: tuple[str, ...] | list[str] = OBRIGATORIOS_PADRAO,
                  fatos: dict[str, Any] | None = None) -> tuple[dict[str, str], list[CampoInvalido]]:
    """Normaliza e confere. Devolve (dados prontos para o contrato, o que pedir de novo ao lead).

    Com `fatos` (os do lead): titular com menos de 18 anos (beneficiario_idade) exige os dados dele(a) como menor
    (nome completo e CPF válido, diferentes dos de quem assina) e o vínculo de quem assina (beneficiario_relacao).
    Bateria real (B0392, B2184): o contrato saiu com "Representante legal... CPF: não informado" e com a criança no
    lugar de quem assina."""
    idade = idade_do_titular(fatos)
    modelo_infantil = any(c in _CAMPOS_DO_MENOR for c in obrigatorios)
    if fatos is not None and idade is not None and idade >= 18:
        # Titular adulto: os obrigatórios "do(a) menor" do modelo são os dele(a) (dados_dos_fatos já os pôs nos campos
        # próprios); pedir "o nome do(a) menor" a uma beneficiária de 19 anos travava o contrato.
        obrigatorios = tuple(dict.fromkeys(_PROPRIO_DO_MENOR.get(c, c) for c in obrigatorios))
    dados, erros = _validar(brutos, telefone_da_conversa, obrigatorios)
    if fatos is None or idade is None:
        return dados, erros
    if idade >= 18:
        vistos = {e.campo for e in erros}
        return dados, erros + [e for e in _faltam_do_titular_adulto(brutos, fatos, modelo_infantil)
                               if e.campo not in vistos]
    extras: list[CampoInvalido] = []
    menor = dados.get("nomecompletomenor", "")
    if not menor or len(menor.split()) < 2 or re.search(r"\d", menor):
        extras.append(CampoInvalido("nomecompletomenor", PEDIR["nomecompletomenor"]))
    elif dados.get("nome") and dados["nome"].lower() == menor.lower():
        extras.append(CampoInvalido("nome", PEDIR_REPRESENTANTE["nome"]))
    if not cpf_valido(dados.get("cpfdomenor")) and not any(e.campo == "cpfdomenor" for e in erros):
        extras.append(CampoInvalido("cpfdomenor", PEDIR["cpfdomenor"]))
    if str(fatos.get("beneficiario_relacao") or "").strip().lower() in ("", "proprio", "próprio", "nao_sabe") \
            and not _assina_o_pai_ou_a_mae(dados):
        extras.append(CampoInvalido("vinculo", PEDIR_REPRESENTANTE["vinculo"]))
    erros = [CampoInvalido(e.campo, PEDIR_REPRESENTANTE.get(e.campo, e.pedir)) for e in erros]
    vistos = {e.campo for e in erros}
    return dados, erros + [e for e in extras if e.campo not in vistos]


# Titular menor: "nome" e "cpf" são de quem assina (o responsável legal); o pedido diz isso.
PEDIR_REPRESENTANTE = {"nome": "o seu nome completo (de quem vai assinar como responsável)",
                       "cpf": "o seu CPF (de quem vai assinar como responsável)",
                       "vinculo": "o seu parentesco com o(a) menor (mãe, pai, avó, tutor...)"}


def _validar(brutos: dict[str, Any], telefone_da_conversa: str | None,
             obrigatorios: tuple[str, ...] | list[str]) -> tuple[dict[str, str], list[CampoInvalido]]:
    d = {k: _texto(v) for k, v in (brutos or {}).items()}
    erros: list[CampoInvalido] = []

    def erro(campo: str) -> None:
        if campo in obrigatorios or d.get(campo):
            erros.append(CampoInvalido(campo, PEDIR.get(campo, campo)))

    for campo in ("nome", "endereco", "bairro", "cidade", "complemento", "nomecompletomenor", "naturalidade",
                  "naturalidadedomenor", "filiacao", "filiacaodomenor"):
        if d.get(campo):
            d[campo] = capitalizar(d[campo])
    if not d.get("nome") or len(d["nome"].split()) < 2 or re.search(r"\d", d["nome"]):
        erro("nome")
    if cpf_valido(d.get("cpf")):
        c = _digitos(d["cpf"])
        d["cpf"] = f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}"
    else:
        erro("cpf")
    if not d.get("endereco") or d["endereco"].replace(" ", "").isdigit():
        erro("endereco")
    if not d.get("numero"):
        erro("numero")
    if not d.get("bairro"):
        erro("bairro")
    if not d.get("cidade") or re.search(r"\d", d["cidade"]):
        erro("cidade")
    bruto = d.get("estado", "").upper()
    d["estado"] = normalizar_uf(d.get("estado")) or (bruto[:2] if bruto[:2] in UFS else bruto)
    if d["estado"] not in UFS:
        erro("estado")
    cep = _digitos(d.get("cep"))
    if len(cep) == 8:
        d["cep"] = f"{cep[:5]}-{cep[5:]}"
    elif str(d.get("cep") or "").strip().lower() == "não informado":
        d["cep"] = "Não informado"           # 21/12: o lead não sabe o CEP (turno._sem_cep_pela_resposta); o contrato sai sem ele
    else:
        erro("cep")
    telefone = _digitos(d.get("telefone"))
    if telefone.startswith("55") and len(telefone) in (12, 13):
        telefone = telefone[2:]
    if len(telefone) not in (10, 11):
        telefone = _digitos(telefone_da_conversa)
        if telefone.startswith("55") and len(telefone) in (12, 13):
            telefone = telefone[2:]
    d["telefone"] = telefone if len(telefone) in (10, 11) else ""
    if d.get("email"):
        # 24/12: o corretor do celular pôs acento no e-mail, e o assinador recusou o contrato.
        d["email"] = _sem_acento(d["email"].lower().replace(" ", "")).strip(".,;:")
        if not re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", d["email"]) or ".." in d["email"]:
            if "email" in obrigatorios:
                erro("email")
            else:
                # Não obrigatório: um "não tenho" (ou texto solto) gravado no campo vira vazio. Pedir a correção
                # travava o lead sem e-mail num laço: o zapsign era chamado de novo e o sistema pedia o e-mail de novo.
                d.pop("email")
    if d.get("cpfdomenor") and (not cpf_valido(d["cpfdomenor"]) or _digitos(d["cpfdomenor"]) == _digitos(d.get("cpf"))):
        # O CPF do(a) menor igual ao do titular (a mãe mandou o próprio CPF de novo) não vai para o contrato.
        erro("cpfdomenor")
    if d.get("estado_civil"):
        d["estado_civil"] = normalizar_estado_civil(d["estado_civil"])
    if d.get("rg"):
        rg = normalizar_rg(d["rg"])
        if rg is None:                       # sem número nenhum ("não tenho", "depois mando")
            d.pop("rg")
            if "rg" in obrigatorios:
                erros.append(CampoInvalido("rg", PEDIR["rg"]))
        else:
            d["rg"] = rg
    d["profissao"] = normalizar_profissao(d.get("profissao")) or "Não informado"
    for campo in obrigatorios:
        if campo not in ("nome", "cpf", "endereco", "numero", "bairro", "cidade", "estado", "cep") and not d.get(campo):
            erro(campo)
    vistos: set[str] = set()
    unicos = [e for e in erros if not (e.campo in vistos or vistos.add(e.campo))]  # type: ignore[func-returns-value]
    return {k: v for k, v in d.items() if v}, unicos


# Nome, endereço, bairro e cidade no contrato: "MARIA DA SILVA" / "maria da silva" -> "Maria da Silva".
_PARTICULAS = {"de", "da", "do", "das", "dos", "e", "d'"}
_ROMANO = re.compile(r"^[IVXLCDM]+$")


def _capitalizar_palavra(palavra: str, primeira: bool) -> str:
    if not palavra:
        return palavra
    if not primeira and palavra.lower() in _PARTICULAS:
        return palavra.lower()
    if re.search(r"\d", palavra) or (_ROMANO.match(palavra) and len(palavra) <= 4):
        return palavra.upper() if _ROMANO.match(palavra) else palavra   # "XV", "10A", "BR-116" ficam como vieram
    partes = re.split(r"([-'’])", palavra)                              # "Pereira-Lima", "D'Ávila"
    return "".join(p[:1].upper() + p[1:].lower() if p not in "-'’" else p for p in partes)


def capitalizar(valor: Any) -> str:
    """Cada palavra com a inicial maiúscula, menos as partículas (de, da, do, das, dos, e) fora do começo. Algarismos
    romanos e palavras com número ficam como estão."""
    palavras = _texto(valor).split(" ")
    return " ".join(_capitalizar_palavra(p, i == 0) for i, p in enumerate(palavras))


# Variáveis de qualificação: o texto do contrato costuma ser "brasileira, solteira, do lar". Com "formato":
# "minusculas" no item do mapeamento, o valor vai minúsculo (vale também para um @fixo como "Brasileira").
FORMATOS = ("minusculas", "maiusculas", "capitalizado")


def formatar_valor(valor: str, formato: str | None) -> str:
    if formato == "minusculas":
        return valor.lower()
    if formato == "maiusculas":
        return valor.upper()
    if formato == "capitalizado":
        return capitalizar(valor)
    return valor


def _sem_acento(valor: Any) -> str:
    import unicodedata

    texto = unicodedata.normalize("NFD", str(valor or ""))
    return re.sub(r"\s+", " ", "".join(c for c in texto if unicodedata.category(c) != "Mn").lower()).strip()


# Estado civil: lista fechada. O gênero sai do que o lead escreveu ("casada" -> "Casada"); sem gênero, "(a)".
_ESTADOS_CIVIS = (
    (r"uniao estavel|amasiad|juntad|moro junto|vivo junto|companheir|convivente", "União estável", "União estável", "União estável"),
    (r"divorciad|divorcio", "Divorciado", "Divorciada", "Divorciado(a)"),
    (r"separad|desquitad", "Separado", "Separada", "Separado(a)"),
    (r"viuv", "Viúvo", "Viúva", "Viúvo(a)"),
    (r"casad", "Casado", "Casada", "Casado(a)"),
    (r"solteir", "Solteiro", "Solteira", "Solteiro(a)"),
)


def normalizar_estado_civil(valor: Any) -> str:
    """Um dos seis da lista; o que não for reconhecido fica como o lead escreveu (não trava o contrato)."""
    texto = _sem_acento(valor)
    for padrao, masculino, feminino, neutro in _ESTADOS_CIVIS:
        achado = re.search(rf"\b(?:{padrao})(\w*)", texto)
        if achado:
            if masculino == feminino:
                return masculino
            palavra = achado.group(0)
            if re.search(r"\(a\)|o\(a\)|/a\b", texto):
                return neutro
            return feminino if palavra.endswith("a") else masculino if palavra.endswith("o") else neutro
    return _texto(valor)


def normalizar_rg(valor: Any) -> str | None:
    """RG sem espaços sobrando e em maiúsculas (o formato muda de estado para estado: pontos, hífen, X e o órgão
    emissor ficam). None = não tem número nenhum."""
    texto = re.sub(r"\s+", " ", str(valor or "")).strip().upper()
    texto = re.sub(r"^(?:RG|R\.G\.?|IDENTIDADE)\s*[:Nº°.]*\s*", "", texto)
    if not re.search(r"\d", texto):
        return None
    return re.sub(r"\s*([.\-/])\s*", r"\1", texto)


# Regra do roteiro (antes só no prompt): "do lar" e quem faz bico contam como desempregado no contrato.
_DESEMPREGADO = re.compile(
    r"^(?:sou |estou |to |tou |atualmente )?(?:do lar|dona de casa|dono de casa|desempregad[oa]s?|sem (?:emprego|trabalho|profissao)"
    r"|nenhuma|nao trabalho|nao tenho (?:emprego|trabalho|profissao)|(?:faco |fazendo |vivo de |so )?bicos?"
    r"|(?:trabalho (?:de|com|fazendo) )?bicos?(?: .*)?)$")


_LOCAL_DO_TRABALHO = re.compile(r"\b(?:empresa|escala|turno|banco|firma|\d+x\d+)\b")


def normalizar_profissao(valor: Any) -> str:
    texto = _texto(valor)
    if not texto:
        return ""
    # 25/12: a empresa, o local e a escala do lead iam junto da profissão para o contrato.
    partes = re.split(r"\s*,\s*", texto)
    if len(partes) > 1 and _LOCAL_DO_TRABALHO.search(_sem_acento(" ".join(partes[1:]))):
        texto = partes[0]
    return "Desempregado" if _DESEMPREGADO.match(_sem_acento(texto)) else texto


def nota_dos_dados(dados: dict[str, str]) -> str:
    """Nota interna organizada com os dados do contrato que o lead terminou de mandar (para a equipe conferir antes ou
    depois da ZapSign). Só os campos preenchidos."""
    def linha(rotulo: str, *campos: str, sep: str = ", ") -> str | None:
        valor = sep.join(dados[c] for c in campos if dados.get(c))
        return f"{rotulo}: {valor}" if valor else None

    rua = ", ".join(x for x in (dados.get("endereco"), dados.get("numero")) if x)
    if dados.get("complemento"):
        rua = f"{rua} ({dados['complemento']})" if rua else dados["complemento"]
    cidade = "/".join(x for x in (dados.get("cidade"), dados.get("estado")) if x)
    blocos = [
        ["📝 Dados do contrato preenchidos pelo lead"],
        [x for x in (linha("👤 Nome", "nome"), linha("🪪 CPF", "cpf"), linha("RG", "rg"),
                     linha("Estado civil", "estado_civil"), linha("Profissão", "profissao"),
                     linha("Nacionalidade", "nacionalidade"), linha("Naturalidade", "naturalidade"),
                     linha("Filiação", "filiacao")) if x],
        [x for x in (f"🏠 Endereço: {rua}" if rua else None, linha("Bairro", "bairro"),
                     f"Cidade: {cidade}" if cidade else None, linha("CEP", "cep")) if x],
        [x for x in (linha("📞 Telefone", "telefone"), linha("✉️ E-mail", "email")) if x],
        [x for x in (linha("👶 Menor", "nomecompletomenor"), linha("CPF do menor", "cpfdomenor"),
                     linha("Nacionalidade do menor", "nacionalidadedomenor"),
                     linha("Naturalidade do menor", "naturalidadedomenor"),
                     linha("Filiação do menor", "filiacaodomenor")) if x],
        [x for x in (linha("✍️ Quem assina a rogo", "rogo_nome"), linha("CPF de quem assina a rogo", "rogo_cpf"),
                     linha("Parentesco", "rogo_parentesco")) if x],
    ]
    return "\n\n".join("\n".join(b) for b in blocos if b)


def hash_dados(dados: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


_CAMPOS_DA_CRIANCA_E_DA_MAE = frozenset({"nomecompletomenor", "cpfdomenor", "nacionalidadedomenor", "naturalidadedomenor",
                                         "filiacaodomenor", "naturalidade", "filiacao"})


def montar_variaveis(dados: dict[str, str], mapeamento: list[dict[str, str]], agora: datetime) -> list[tuple[str, str]]:
    """Variáveis do modelo: campo do lead, data da geração (@data_geracao) ou texto fixo (@fixo).

    09/12 (lead real, ELSON, BPC Autismo): o escritório salvou o mapeamento do modelo de Acidente no modelo do BPC, sem
    as variáveis da criança e da mãe, e o contrato saiu com o nome e o CPF da criança em branco. O mapeamento salvo
    manda nas variáveis que ele tem; as do padrão que ele não tem entram também (variável que o modelo não usa, a
    ZapSign ignora)."""
    saida = []
    salvos = list(mapeamento or [])
    nomes = {str(i.get("variavel") or "").strip().lower() for i in salvos}
    campos_salvos = {str(i.get("campo") or "") for i in salvos}
    extras = [i for i in MAPEAMENTO_PADRAO
              if i["variavel"].strip().lower() not in nomes and i["campo"] in _CAMPOS_DA_CRIANCA_E_DA_MAE
              and i["campo"] not in campos_salvos and str(dados.get(i["campo"]) or "").strip()] \
        if salvos else []
    lista = (salvos + extras) or list(MAPEAMENTO_PADRAO)
    # No modelo do ELSON a variável é "{{Qual o CPF do(a) menor}}", sem o "?": vai também com essa grafia.
    if any(str(i.get("variavel") or "").strip() == "Qual o CPF do(a) menor?" for i in lista) \
            and not any(str(i.get("variavel") or "").strip() == "Qual o CPF do(a) menor" for i in lista):
        lista.append({"variavel": "Qual o CPF do(a) menor", "campo": "cpfdomenor"})
    for item in lista:
        # O nome vai como está no modelo: "{{ Estado}}" (modelo do Gasparotto, migração do n8n, 10/12) só casa com
        # " Estado"; sem o espaço o campo saía em branco no contrato.
        variavel = str(item.get("variavel") or "").strip("\r\n\t")
        if not variavel.strip():
            continue
        campo = item.get("campo") or ""
        if campo == "@data_geracao":
            valor = agora.strftime("%d-%m-%Y %H:%M")
        elif campo == "@fixo":
            valor = str(item.get("valor") or "")
        else:
            valor = dados.get(campo, "")
        # Formato pedido no mapeamento da variável ("minusculas" para "brasileira, solteira"); sem ele, como sempre.
        formato = str(item.get("formato") or "").strip().lower() or None
        saida.append((variavel, formatar_valor(valor, formato)))
    return saida


def pedir_correcao(erros: list[CampoInvalido]) -> str:
    if erros and erros[0].pergunta:              # o que decide o modelo vem primeiro e sozinho
        return erros[0].pergunta
    pedidos = [e.pedir for e in erros]
    if len(pedidos) == 1:
        return f"Para finalizar seu contrato, preciso confirmar uma informação: {pedidos[0]}. Pode me enviar novamente, por favor?"
    lista = ", ".join(pedidos[:-1]) + " e " + pedidos[-1]
    return f"Para finalizar seu contrato, preciso confirmar algumas informações: {lista}. Pode me enviar novamente, por favor?"


def texto(config: dict[str, Any], chave: str, **valores: Any) -> str:
    """Texto ao lead: o do escritório (config.mensagens) ou o padrão."""
    modelo = mensagem_do_escritorio(config, chave) or TEXTOS[chave]
    try:
        pronto = modelo.format(**valores)
    except (KeyError, IndexError, ValueError, AttributeError):   # ValueError: chave solta "{" (a geração ficava parada)
        return TEXTOS[chave].format(**valores)
    link = str(valores.get("link") or "")
    if link and "{link}" in TEXTOS[chave] and link not in pronto:
        pronto = f"{pronto.rstrip()}\n{link}"    # o escritório esqueceu o {link}: o lead não pode ficar sem ele
    return pronto


def mensagem_do_escritorio(config: dict[str, Any], chave: str) -> str | None:
    """O texto que o escritório escreveu para esta mensagem; None = usa o padrão (vazio ou igual ao padrão)."""
    modelo = str(((config or {}).get("mensagens") or {}).get(chave) or "").strip()
    return modelo if modelo and modelo != TEXTOS[chave].strip() else None


def problema_da_mensagem(chave: str, modelo: str) -> str | None:
    """Por que o texto do escritório não pode ser salvo (dito a quem escreveu). None = pode."""
    usadas = set(re.findall(r"\{([^{}]*)\}", modelo))
    aceitas = set(re.findall(r"\{([^{}]*)\}", TEXTOS[chave]))
    if estranhas := sorted(usadas - aceitas):
        return f"não existe o campo {{{estranhas[0]}}} nesta mensagem" + (": use só {link}" if "link" in aceitas else "")
    if re.search(r"[{}]", re.sub(r"\{[^{}]*\}", "", modelo)):
        return "há uma chave { ou } sobrando"
    if "link" in aceitas and "link" not in usadas:
        return "falta o {link}, que é onde o link do contrato aparece"
    return None


# Como a tela Integrações > ZapSign chama cada mensagem.
TITULOS = {"link": "Envio do link do contrato", "nova_versao": "Contrato atualizado", "lembrete": "Lembrete de assinatura",
           "pos_assinatura": "Depois que o lead assina", "equipe_envia": "Quando a ZapSign recusa"}

_TITULO_MIDIAS_DE_ASSINAR = re.compile(r"^#{1,6}\s*(?:primeira mensagem desta etapa|m[ií]dias de como assinar)\b",
                                       re.I | re.M)
_TITULO = re.compile(r"^#{1,6}\s", re.M)


def midias_de_como_assinar(instrucao: str | None, limite: int = 3) -> list[str]:
    """Links de mídia (na ordem) da seção "Primeira mensagem desta etapa" / "Mídias de como assinar" do roteiro da
    Assinatura. Marcador [[audio:Nome]] que não virou link (sem arquivo escolhido) não conta."""
    from app.cerebro import catalogo

    texto = instrucao or ""
    achado = _TITULO_MIDIAS_DE_ASSINAR.search(texto)
    if not achado:
        return []
    resto = texto[achado.end():]
    fim = _TITULO.search(resto)
    secao = resto[:fim.start()] if fim else resto
    urls: list[str] = []
    for url in re.findall(r"https?://[^\s<>`)\]]+", secao):
        url = url.rstrip(".,;:!?\"'*_")
        if catalogo.e_url_de_midia(url) and url not in urls:
            urls.append(url)
    return urls[:limite]
