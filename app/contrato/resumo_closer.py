"""Resumo da conversa para quem assume o lead (dono, 11/12). Puro.

Quando a IA qualifica o lead e ele entra no Closer (ou pula direto para análise ou contrato), a IA escreve um resumo da
conversa até ali, focado na qualificação, e ele vai como nota no atendimento e na descrição do card do CRM, com
"📝 Resumo da conversa" no topo. Serve para a pessoa da equipe que assume entender o caso sem ler tudo: a IA ajuda o
colaborador. Uma vez por lead. Vale para todos os planos; desliga por agente em config.resumo_qualificacao.ligado.
Mesma base do resumo do contrato assinado (app/contrato/resumo.py): conversa_para_resumo e limpar_resumo.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MODELO_PADRAO = "gpt-4.1-mini"
TITULO = "📝 Resumo da conversa"
PAPEL_IA = "resumo_qualificacao"              # papel em agentesia_chamadas_ia (consumo e créditos)
CHAVE = "resumir_qualificacao"

# Mesmas fases do Placar (app/gestao/rotas_relatorios._CODIGOS_FASE), sem importar a camada de telas.
_CLOSER = {"closer", "comercial", "qualificado", "proposta"}
_QUALIFICADAS = _CLOSER | {"analisemanual", "analise", "contratos", "contrato", "coletadados", "coletadedados",
                           "dadosdocontrato", "assinatura", "acompanhamentoassinatura", "aguardandoassinatura",
                           "contratoassinado", "assinado"}
# Onde o resumo nasce: a primeira entrada numa etapa de lead qualificado antes do contrato assinado.
_GERA = _CLOSER | {"analisemanual", "analise", "contratos", "contrato", "coletadados", "coletadedados", "dadosdocontrato"}

PROMPT = """Você resume conversas de atendimento de um escritório de advocacia previdenciária para a pessoa da equipe \
que vai assumir o lead agora que ele foi qualificado. Ela não leu a conversa: precisa entender o caso em 30 segundos.

Escreva em português do Brasil, direto, sem inventar nada que não esteja na conversa. Use exatamente este formato \
(omita a linha que a conversa não respondeu, não escreva "não informado"):

👤 *Quem é:* nome, idade, cidade/UF, com quem mora (se falou)
📂 *Benefício:* o que busca e por quê
✅ *Por que está qualificado:* os fatos que fecham o perfil (ex.: tipo de acidente/doença, sequela, vínculo, \
qualidade de segurado, renda da família, laudos)
📎 *Documentos:* o que já tem ou mandou, e o que falta
⚠️ *Pontos de atenção:* dúvidas, objeções, receios, pressa, algo que pode desqualificar ou travar o fechamento
💬 *Como está a conversa:* a última coisa combinada e o próximo passo para a equipe

No máximo 12 linhas. Sem saudação, sem título (ele é posto fora) e sem falar de "IA" ou "robô"."""


def _normal(codigo: str | None) -> str:
    t = unicodedata.normalize("NFKD", str(codigo or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", t)


def entrou_qualificado(etapa_antes: str | None, etapa_depois: str | None) -> bool:
    """O lead acabou de entrar no Closer (ou pulou direto para análise ou contrato) vindo de uma etapa não qualificada."""
    depois, antes = _normal(etapa_depois), _normal(etapa_antes)
    return bool(depois) and depois != antes and depois in _GERA and antes not in _QUALIFICADAS


def ligado(config_agente: dict[str, Any] | None) -> bool:
    bloco = (config_agente or {}).get("resumo_qualificacao")
    return not (isinstance(bloco, dict) and bloco.get("ligado") is False)


def nota(resumo: str, caso: str | None = None) -> str:
    """A nota no atendimento: o título no topo, o caso e o resumo."""
    partes = [TITULO]
    if caso:
        partes.append(f"📂 Caso: {caso}")
    partes.append(resumo.strip())
    return "\n\n".join(partes)
