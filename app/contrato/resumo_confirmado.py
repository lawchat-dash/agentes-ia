"""Dados do contrato tirados do RESUMO que a IA mostrou e o lead confirmou. Puro (sem banco, sem IA).

Pedido do dono (07/12): no n8n quem passava os dados ao contrato era a própria IA, lendo a conversa inteira; aqui o
contrato saía só do que o extrator anotou, e quando ele falhava ("12" do número da casa nunca gravado, o CPF da criança
no campo de quem assina) o contrato pedia de novo o que a IA já tinha mostrado certo e o lead confirmado. Agora, quando
o lead diz "sim" ao resumo, o que está no resumo vale: preenche o que faltava e corrige o que o motor tinha gravado
diferente. O motor só confere (CPF válido, campos obrigatórios), como antes.

Vale para qualquer produto: a leitura é pelos rótulos do resumo ("Nome completo:", "CPF:", "Número:"...) e pelas
seções ("DADOS DA CRIANÇA" / "DADOS DO RESPONSÁVEL" / "ENDEREÇO"). Sem seção de criança, tudo é de quem assina.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# Valor que não é dado ("não informado", "pendente"): o campo fica como está.
_SEM_VALOR = re.compile(r"^(?:nao informad[oa]|nao (?:possui|tem|tenho)|sem|pendente|a confirmar|-+|—|n/?a|nenhum[a]?|"
                        r"nao se aplica|\?+|mesm[oa] (?:da|do|de|que)\b.*|igual (?:a|ao|da|do)\b.*)$")
_SEM_COMPLEMENTO = re.compile(r"^(?:nao informad[oa]|nao (?:possui|tem|tenho)|sem(?: complemento)?|nenhum[a]?|-+)$")

# Rótulo normalizado (começo da linha) -> fato de quem assina. A ordem importa: o mais específico antes.
_ROTULOS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(p), f) for p, f in (
    (r"^nacionalidade e naturalidade$", "_nac_nat"),
    (r"^nome(?: completo)?$", "nome_completo"),
    (r"^cpf$", "cpf"),
    (r"^(?:rg|identidade|carteira de identidade)$", "rg"),
    (r"^estado civil$", "estado_civil"),
    (r"^profissao$", "profissao"),
    (r"^nacionalidade$", "nacionalidade"),
    (r"^naturalidade$", "naturalidade"),
    (r"^filiacao$", "filiacao"),
    (r"^(?:endereco|rua|logradouro)$", "endereco"),
    (r"^(?:numero|n|no|numero da casa)$", "numero_casa"),
    (r"^complemento$", "complemento"),
    (r"^bairro$", "bairro"),
    (r"^cidade$", "cidade"),
    (r"^(?:estado|uf)$", "uf"),
    (r"^cep$", "cep"),
    (r"^e ?mail$", "email"),
    (r"^(?:telefone|celular|whatsapp|telefone whatsapp)$", "telefone_contrato"),
))
# Quem assina no lugar do titular (contrato a rogo, 27/12): bloco "*Quem assina pela Josefa*".
_DO_ROGO = {"nome_completo": "rogo_nome", "cpf": "rogo_cpf"}
_PARENTESCO = re.compile(r"^(?:grau de )?(?:parentesco|vinculo|relacao)\b")
_TITULO_DO_ROGO = re.compile(r"\ba rogo\b|\b(?:assina|assinar|assinante|assinatura) (?:por|pel[ao]|no lugar)\b")
# Fato de quem assina -> fato da criança (seção de dados da criança).
_DA_CRIANCA = {"nome_completo": "nome_menor", "cpf": "cpf_menor", "nacionalidade": "nacionalidade_menor",
               "naturalidade": "naturalidade_menor", "filiacao": "filiacao_menor"}
# Endereço é um só (da casa); nunca vai para campo da criança.
_DO_ENDERECO = {"endereco", "numero_casa", "complemento", "bairro", "cidade", "uf", "cep"}
# Campos que o resumo confirmado CORRIGE quando o motor gravou diferente. 22/12 (Elson 13116609, Renata 624976e1): rua,
# bairro, cidade e UF ficavam de fora ("veio do CEP") e o contrato assinado saiu com outra rua, com o lead tendo dito sim ao
# resumo com a rua certa. O que ele leu e confirmou é o que vai para o contrato.
CORRIGE = {"nome_completo", "nome_menor", "cpf", "cpf_menor", "rg", "estado_civil", "profissao", "numero_casa",
           "complemento", "email", "nacionalidade", "naturalidade", "filiacao", "nacionalidade_menor",
           "naturalidade_menor", "filiacao_menor", "rogo_nome", "rogo_cpf", "rogo_parentesco", "cep", "telefone_contrato", "endereco", "bairro", "cidade", "uf"}


# 14/12 (Elson b365da17): "Nacionalidade e naturalidade: São Paulo, Capital/SP" gravou a nacionalidade "São Paulo" e o
# contrato saiu assim. Nome de estado, "capital" ou "Cidade/UF" é lugar (naturalidade), nunca nacionalidade.
_ESTADOS = ("acre", "alagoas", "amapa", "amazonas", "bahia", "ceara", "distrito federal", "espirito santo", "goias",
            "maranhao", "mato grosso", "mato grosso do sul", "minas gerais", "para", "paraiba", "parana", "pernambuco",
            "piaui", "rio de janeiro", "rio grande do norte", "rio grande do sul", "rondonia", "roraima",
            "santa catarina", "sao paulo", "sergipe", "tocantins")


def parece_lugar(valor: str) -> bool:
    """O valor é um lugar (estado, capital, "Cidade/UF"), não uma nacionalidade ("brasileira")."""
    bruto = str(valor or "")
    n = _normal(bruto)
    return bool(n) and (n in _ESTADOS or bool(re.search(r"\bcapital\b", n))
                        or bool(re.search(r"[/-]\s*[A-Za-z]{2}\s*$", bruto.strip())))


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def _limpo(valor: str) -> str:
    return re.sub(r"[*_`]+", "", valor or "").strip().strip(".;").strip()


def _secao(linha: str) -> str | None:
    """Título de seção: 'crianca', 'assina', 'endereco' ou None (linha comum)."""
    texto = _limpo(linha).rstrip(":").strip()
    if ":" in texto or len(texto) > 60:
        return None
    n = _normal(texto)
    if not n:
        return None
    if re.search(r"\b(?:responsavel|representante)\b", n):
        return "assina"
    if re.search(r"\b(?:crianca|menor|beneficiari\w*|titular|filh[oa])\b", n):
        return "crianca"
    # "Representante legal" (Baixinho, 12/12): sem isso o "Nome:" da mãe caía no nome da criança.
    if re.search(r"\b(?:responsavel|representante|quem (?:vai )?assina|contratante|seus dados|seus|assinante)\b", n):
        return "assina"
    if re.search(r"\bendereco\b", n):
        return "endereco"
    return None


def _endereco_sem_rotulo(valor: str) -> dict[str, str]:
    """'Rua Petrínia Alves, bairro Goiânia, Belo Horizonte/MG' -> rua, bairro, cidade, UF (só o que dá para separar)."""
    partes = [p.strip() for p in valor.split(",") if p.strip()]
    saida: dict[str, str] = {}
    if not partes:
        return saida
    if re.match(r"(?i)^(?:rua|r\.|av\.?|avenida|travessa|tv\.?|alameda|estrada|rodovia|praca|praça|beco|largo|"
                r"servidao|servidão|quadra|viela)\b", partes[0]):
        saida["endereco"] = partes[0]
    for parte in partes[1:]:
        if m := re.match(r"(?i)^bairro\s+(.+)$", parte):
            saida["bairro"] = m.group(1).strip()
        elif m := re.match(r"^(.+?)\s*[/-]\s*([A-Za-z]{2})$", parte):
            saida["cidade"], saida["uf"] = m.group(1).strip(), m.group(2).upper()
    return saida


def _secao_do_caso(linha: str, caso: str) -> str | None:
    """Com mais de um modelo de contrato. No adulto o bloco do titular são os dados do contrato; o do representante não é de
    ninguém no contrato (com ele, o contrato da mãe sairia no nome da filha)."""
    titulo = _limpo(linha).rstrip(":").strip()
    if caso != "crianca" and ":" not in titulo and len(titulo) <= 60 and _TITULO_DO_ROGO.search(_normal(titulo)):
        return "rogo"
    secao = _secao(linha)
    if caso == "adulto" and secao in ("crianca", "assina"):
        return "fora" if re.search(r"\b(?:responsavel|representante)\b", _normal(titulo)) else "assina"
    return secao


def dados_do_resumo(texto: str, caso: str = "") -> dict[str, str]:
    """Fatos do contrato lidos do resumo (chave do fato -> valor como está no resumo). Só o que tem rótulo conhecido
    (ou a linha de endereço sem rótulo dentro da seção ENDEREÇO); "não informado" e afins ficam de fora. `caso` ("crianca" ou
    "adulto") só vem de quem tem mais de um modelo de contrato."""
    dados: dict[str, str] = {}
    secao = "assina"
    for linha in (texto or "").splitlines():
        linha = re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", linha).strip()
        if not linha:
            continue
        if (nova := _secao_do_caso(linha, caso) if caso else _secao(linha)) is not None:
            secao = nova
            continue
        if ":" not in linha:
            if secao == "endereco":
                for chave, valor in _endereco_sem_rotulo(_limpo(linha)).items():
                    dados.setdefault(chave, valor)
            continue
        rotulo, _, valor = linha.partition(":")
        rotulo_n, valor = _normal(_limpo(rotulo)), _limpo(valor)
        if secao == "fora":
            continue
        if secao == "rogo":
            chave = "rogo_parentesco" if _PARENTESCO.match(rotulo_n) else _DO_ROGO.get(
                next((f for padrao, f in _ROTULOS if padrao.match(rotulo_n)), ""))
            if chave and valor and not _SEM_VALOR.match(_normal(valor)):
                dados.setdefault(chave, valor)
            continue
        fato = next((f for padrao, f in _ROTULOS if padrao.match(rotulo_n)), None)
        if fato is None or not valor:
            continue
        if fato == "complemento" and _SEM_COMPLEMENTO.match(_normal(valor)):
            dados["complemento"] = "sem complemento"
            continue
        if _SEM_VALOR.match(_normal(valor)):
            continue
        if fato == "endereco" and "," in valor:
            for chave, v in _endereco_sem_rotulo(valor).items():
                dados.setdefault(chave, v)
            continue
        alvo = [fato] if fato != "_nac_nat" else ["nacionalidade", "naturalidade"]
        valores = [valor] if fato != "_nac_nat" else [p.strip() for p in valor.split(",", 1)]
        if fato == "_nac_nat" and parece_lugar(valores[0]):
            alvo, valores = ["naturalidade"], [valor]        # "São Paulo, Capital/SP": é só a naturalidade
        if fato == "nacionalidade" and parece_lugar(valor):
            continue
        if len(valores) != len(alvo):
            continue
        for chave, v in zip(alvo, valores):
            if chave == "filiacao":
                v = re.sub(r"(?i)\b(?:m[ãa]e|pai)\s*:?\s+", "", v).strip()
            if secao == "crianca" and chave not in _DO_ENDERECO:
                chave = _DA_CRIANCA.get(chave, "")
                if not chave:
                    continue          # estado civil, profissão, RG de criança: o contrato não usa
            dados[chave] = v
    return dados


def parece_resumo(texto: str) -> bool:
    """O bloco da IA é um resumo de dados do contrato: três ou mais campos com rótulo conhecido."""
    return len(dados_do_resumo(texto)) >= 3


def _digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def mudancas(resumo: dict[str, str], fatos: dict[str, Any]) -> dict[str, str]:
    """O que o resumo confirmado muda nos fatos: preenche o que falta (qualquer campo) e corrige o que está diferente
    (só os de CORRIGE). CPF inválido no resumo não entra (o motor pediria a correção do mesmo jeito)."""
    from app.contrato import dados as cdados

    saida: dict[str, str] = {}
    if (resumo.get("uf") and not cdados.normalizar_uf(resumo["uf"])) or re.search(r"\d", str(resumo.get("cidade") or "")):
        resumo = {k: v for k, v in resumo.items() if k not in ("cidade", "uf")}      # "Bloco 2 - AB" não é cidade/UF
    for chave, valor in resumo.items():
        if chave == "cidade":
            valor = re.sub(r"(?i)^(?:em|na|cidade(?: de)?)\s+", "", valor).strip()
        if chave in ("cpf", "cpf_menor", "rogo_cpf"):
            formatado = cdados.formatar_cpf(valor)
            if not formatado:
                continue
            valor = formatado
            igual = _digitos(fatos.get(chave)) == _digitos(valor)
        elif chave in ("cep", "telefone_contrato", "numero_casa"):
            igual = _digitos(fatos.get(chave)) == _digitos(valor) and bool(_digitos(valor))
            if chave == "numero_casa" and not _digitos(valor):
                igual = _normal(str(fatos.get(chave) or "")) == _normal(valor)
        elif chave == "estado_civil":
            # 14/12 (Paloma ee938637): "viúvo no papel, casado na prática há 6 anos" foi gravado como estado civil.
            # Do resumo vale só um dos estados civis da lista (o mesmo que o contrato usa).
            valor = cdados.normalizar_estado_civil(valor)
            igual = cdados.normalizar_estado_civil(fatos.get(chave)) == valor
        elif chave == "endereco":
            # A rua gravada mais completa ("Quadra Norte 10 Alameda 5") não encolhe para o pedaço antes da vírgula.
            igual = f"{_normal(str(fatos.get(chave) or ''))} ".startswith(f"{_normal(valor)} ")
        else:
            igual = _normal(str(fatos.get(chave) or "")) == _normal(valor)
        if igual:
            continue
        if fatos.get(chave) in (None, "") or chave in CORRIGE:
            saida[chave] = valor
    # O CPF da criança não pode ficar também como o de quem assina (e vice-versa).
    novo_cpf = _digitos(saida.get("cpf", fatos.get("cpf")))
    novo_menor = _digitos(saida.get("cpf_menor", fatos.get("cpf_menor")))
    if novo_cpf and novo_cpf == novo_menor:
        saida.pop("cpf", None)
        saida.pop("cpf_menor", None)
    return saida
