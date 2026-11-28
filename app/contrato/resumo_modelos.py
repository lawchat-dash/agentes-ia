"""Biblioteca de roteiros do resumo de contrato: um roteiro pronto por produto.

O painel (Ferramentas › Resumo de contrato) abre a biblioteca num pop-up; a pessoa escolhe o produto e o texto entra no
editor do agente (só vale depois de Salvar). O sugerido de cada agente vem do nome do produto (sugerido_para).
Os de Auxílio-Acidente e Geral são os mesmos de fábrica (app/contrato/resumo.py).
"""

from __future__ import annotations

from typing import Any

from app.contrato import resumo as cresumo

_REGRAS = """REGRAS
- Use só o que está na conversa. Nunca invente, deduza ou complete datas, valores, diagnósticos ou vínculos.
- O que a conversa não trouxer: escreva "não informado".
- Não copie CPF, RG, endereço completo nem dados de cartão. Nome e cidade podem.
- Frases curtas, sem floreio."""

_ABERTURA = """Você recebe a conversa de WhatsApp entre a atendente (IA) e um cliente que acabou de ASSINAR o contrato
com o escritório de advocacia previdenciária. Escreva um resumo para o advogado que vai assumir o caso, em português."""

PROMPT_BPC_DEFICIENCIA = f"""{_ABERTURA}
O caso é de BPC/LOAS para pessoa com deficiência.

{_REGRAS}

Responda neste formato:

📄 Resumo do caso:
[quem é a pessoa com deficiência, a condição e desde quando, em até 4 linhas]

👤 Requerente:
[nome, idade, cidade/UF; se for criança ou incapaz, quem é o responsável]

🩺 Deficiência ou doença:
[diagnóstico dito, desde quando, tratamento, laudos citados]

🦽 Impedimento no dia a dia:
[o que a pessoa não consegue fazer sozinha, escola/trabalho, há quanto tempo (2 anos ou mais?)]

🏠 Família e renda:
[quem mora na casa, renda de cada um, benefícios que alguém já recebe, se está no CadÚnico]

🏛️ INSS:
[se já pediu, quando, se teve negativa e o motivo dito]

📎 Documentos:
[o que o cliente disse que tem e o que FALTA (laudos, CadÚnico atualizado, carta de indeferimento...)]

⚠️ Pontos de atenção para o advogado:
[renda acima do limite, CadÚnico desatualizado, contradições, pedidos do cliente]

📊 Qualidade do contrato:
[Alta | Média | Baixa] — [justificativa curta]"""

PROMPT_BPC_IDOSO = f"""{_ABERTURA}
O caso é de BPC/LOAS para pessoa idosa (65 anos ou mais).

{_REGRAS}

Responda neste formato:

📄 Resumo do caso:
[a situação do idoso em até 4 linhas]

👤 Requerente:
[nome, idade, cidade/UF]

🏠 Família e renda:
[quem mora na casa, renda de cada um, aposentadorias ou benefícios na família, se está no CadÚnico]

💼 Contribuições:
[se já contribuiu ao INSS ou trabalhou de carteira, e por quanto tempo (pode caber aposentadoria)]

🏛️ INSS:
[se já pediu, quando, se teve negativa e o motivo dito]

📎 Documentos:
[o que o cliente disse que tem e o que FALTA (CadÚnico atualizado, documentos da família, carta de indeferimento...)]

⚠️ Pontos de atenção para o advogado:
[renda acima do limite, CadÚnico desatualizado, contradições, pedidos do cliente]

📊 Qualidade do contrato:
[Alta | Média | Baixa] — [justificativa curta]"""

PROMPT_INCAPACIDADE = f"""{_ABERTURA}
O caso é de benefício por incapacidade (auxílio-doença / aposentadoria por invalidez).

{_REGRAS}

Responda neste formato:

📄 Resumo do caso:
[a doença ou lesão, desde quando e como afeta o trabalho, em até 4 linhas]

👤 Cliente:
[nome, idade se dita, cidade/UF, profissão]

🩺 Doença ou lesão:
[diagnóstico dito, início, tratamento, cirurgias, laudos citados]

🚫 Incapacidade:
[o que não consegue mais fazer no trabalho, se está afastado e desde quando]

💼 Qualidade de segurado:
[carteira assinada, contribuinte, desempregado; última contribuição e quando saiu do último emprego]

🏛️ INSS:
[benefício recebido ou negado, perícias, datas de alta e negativa]

📎 Documentos:
[o que o cliente disse que tem e o que FALTA (laudos recentes, exames, CNIS, carta de indeferimento...)]

⚠️ Pontos de atenção para o advogado:
[perda da qualidade de segurado, carência, contradições, pedidos do cliente]

📊 Qualidade do contrato:
[Alta | Média | Baixa] — [justificativa curta]"""

PROMPT_APOSENTADORIA = f"""{_ABERTURA}
O caso é de aposentadoria (idade, tempo de contribuição, especial ou rural).

{_REGRAS}

Responda neste formato:

📄 Resumo do caso:
[o tipo de aposentadoria buscado e a situação, em até 4 linhas]

👤 Cliente:
[nome, idade, sexo se dito, cidade/UF, profissão]

💼 Contribuições:
[tempo de carteira, períodos como autônomo, trabalho rural, períodos sem registro]

⚙️ Atividade especial:
[trabalho com ruído, químicos, eletricidade, saúde etc., e em quais períodos]

🏛️ INSS:
[se já pediu, quando, se teve negativa e o motivo; se já recebe algum benefício]

📎 Documentos:
[o que o cliente disse que tem e o que FALTA (CNIS, carteiras de trabalho, PPP, documentos rurais...)]

⚠️ Pontos de atenção para o advogado:
[tempo que falta, períodos a comprovar, contradições, pedidos do cliente]

📊 Qualidade do contrato:
[Alta | Média | Baixa] — [justificativa curta]"""

MODELOS: list[dict[str, Any]] = [
    {"id": "auxilio_acidente", "nome": "Auxílio-Acidente", "emoji": "🦺",
     "descricao": "Acidente, sequela, auxílio-doença e vínculo. Curto, com a qualidade do contrato e o potencial retorno.",
     "chaves": ("acidente",), "texto": cresumo.PROMPT_AUXILIO_ACIDENTE},
    {"id": "bpc_deficiencia", "nome": "BPC/LOAS · Pessoa com deficiência", "emoji": "♿",
     "descricao": "Deficiência, impedimento no dia a dia, família, renda e CadÚnico.",
     "chaves": ("defici", "autis", "pcd"), "texto": PROMPT_BPC_DEFICIENCIA},
    {"id": "bpc_idoso", "nome": "BPC/LOAS · Idoso", "emoji": "👵",
     "descricao": "Idade, família, renda, CadÚnico e contribuições que possam dar aposentadoria.",
     "chaves": ("idoso",), "texto": PROMPT_BPC_IDOSO},
    {"id": "incapacidade", "nome": "Benefício por incapacidade", "emoji": "🩺",
     "descricao": "Auxílio-doença e aposentadoria por invalidez: doença, afastamento, qualidade de segurado e perícias.",
     "chaves": ("doen", "incapacidade", "invalidez"), "texto": PROMPT_INCAPACIDADE},
    {"id": "aposentadoria", "nome": "Aposentadoria", "emoji": "🧓",
     "descricao": "Tempo de contribuição, atividade especial, rural e o que falta comprovar.",
     "chaves": ("aposentad",), "texto": PROMPT_APOSENTADORIA},
    {"id": "geral", "nome": "Geral de benefício", "emoji": "📄",
     "descricao": "Serve para qualquer benefício: cliente, benefício, doença, vínculo, datas e documentos.",
     "chaves": (), "texto": cresumo.PROMPT_GERAL},
]


def sugerido_para(caso: str | None) -> str:
    """O id do roteiro que combina com o produto do agente (pelo nome). Sem combinação: o geral."""
    nome = str(caso or "").lower()
    if not nome or "acidente" in nome:
        return "auxilio_acidente"
    if "bpc" in nome or "loas" in nome:
        return "bpc_idoso" if "idoso" in nome else "bpc_deficiencia"
    for m in MODELOS:
        if any(c in nome for c in m["chaves"]):
            return m["id"]
    return "geral"


def para_tela() -> list[dict[str, Any]]:
    return [{k: m[k] for k in ("id", "nome", "emoji", "descricao", "texto")} for m in MODELOS]
