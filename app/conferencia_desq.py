"""Conferência do lead desqualificado (dono, 19/12). Puro.

Altanair (Elson 289c334c) tinha direito, foi desqualificado por engano e só foi salvo porque o dono estava olhando a tela;
voltou e assinou no mesmo dia. Cada regra corrigida no motor evita o erro já visto; esta conferência pega o próximo: 3 min
depois de a IA desqualificar, um modelo mais forte relê a conversa inteira com a régua do dono. Se a desqualificação
parece errada, o dono recebe um aviso no WhatsApp (o lead ainda está com o celular na mão) e o caso fica nos eventos.

Nada muda no lead e nenhuma mensagem sai para ele: quem decide voltar é uma pessoa. São 10 a 20 por dia em todas as
contas, e o custo é da LawChat (não entra nos créditos do escritório).

Desligar: AGENTESIA_CONFERIR_DESQUALIFICADOS=0. Modelo: AGENTESIA_MODELO_CONFERENCIA (padrão gpt-6-luna; dono, 21/12, custo).
"""

from __future__ import annotations

import os
import re
from typing import Any

CHAVE = "conferir_desqualificacao"
PAPEL_IA = "conferencia_desqualificado"
ATRASO_S = 180                         # depois da despedida e antes de o atendimento ser concluído (15 min)
EVENTO_ERRADA = "desqualificacao_a_rever"
EVENTO_CERTA = "desqualificacao_conferida"

ESQUEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"veredito": {"type": "string", "enum": ["certa", "errada", "duvida"]},
                   "motivo_usado": {"type": "string"}, "prova": {"type": "string"}, "explicacao": {"type": "string"}},
    "required": ["veredito", "motivo_usado", "prova", "explicacao"],
}

SISTEMA = """Você revisa desqualificações feitas por uma IA de atendimento de escritórios de advocacia previdenciária no \
WhatsApp. A IA acabou de dizer ao lead que o caso não segue. Diga se ela acertou, pela régua do escritório abaixo e só \
pelo que o LEAD disse. O erro mais caro é perder quem tem direito.

Como decidir:
1. Ache o motivo que a IA usou (o que ela disse ao lead ou a última confirmação).
2. Procure nas falas do LEAD a prova desse motivo. Pergunta da atendente, texto do anúncio e descrição de imagem não são prova.
3. Veja se, depois, o lead corrigiu, duvidou ou explicou outra coisa.

veredito = "errada" quando o motivo não está provado na fala do lead, quando ele foi mal entendido, quando o motivo não \
desqualifica pela régua, ou quando o lead corrigiu e a IA não voltou atrás, E não há outro motivo válido na conversa.
veredito = "certa" quando há um motivo válido provado na fala do lead, mesmo que a IA tenha explicado mal ou usado outro.
veredito = "duvida" quando falta informação para saber.

RÉGUA: AUXÍLIO-ACIDENTE
Desqualifica:
- já é aposentado, ou já deu entrada na própria aposentadoria e espera sair ("já dei entrada na aposentadoria" basta, \
mesmo que ele ache que ainda falta tempo ou pedágio: quem decide é o INSS);
- recebe hoje o BPC/LOAS no próprio nome (os benefícios não se acumulam; dono, 20/12: desqualifica);
- já tem advogado no caso, ou já entrou com outro advogado;
- diz que recebe ou recebeu o auxílio-acidente (B36, B94, pecúlio, meio salário): desqualifica direto;
- não ficou nenhuma sequela, limitação ou dor;
- doença sem acidente (coração, AVC, câncer). Doença causada pelo trabalho (hérnia por esforço, LER) segue;
- na data do acidente era MEI, autônomo ou sem trabalho e fora do prazo de proteção do INSS (saiu do emprego de carteira \
há mais de 12 meses, ou mais de 24 se recebeu seguro-desemprego), ou nunca teve carteira antes do acidente. "Saí faz anos", \
"há muito tempo" basta, sem data exata;
- servidor público de regime próprio; criança na época do acidente; não quer seguir.
NÃO desqualifica:
- ter recebido auxílio-doença, auxílio por incapacidade, ou ter ficado afastado e voltado a trabalhar (isso ajuda o caso);
- pedido negado ou benefício cortado pelo INSS antes, mesmo várias vezes;
- ter sido demitido depois do acidente; não ter carteira hoje; não lembrar o mês; trabalhar hoje;
- acidente fora do trabalho, se estava de carteira; trabalhar para patrão sem registro (a equipe avalia); trabalhador rural \
ou pescador com documento;
- falta de documento médico, seja qual for o ano do acidente (dono, 20/12): a equipe ajuda a buscar.

RÉGUA: BPC/LOAS
Desqualifica: já recebe BPC, aposentadoria ou pensão (o próprio beneficiário); já tem advogado no pedido; renda por pessoa \
bem acima do limite (mais de R$ 1.000 por pessoa sem gasto comprovado); cota de pensão da própria criança; guarda sem adoção; \
no agente de autismo, adulto só com HIV ou dependência química; sem deficiência nem doença longa e com menos de 63 anos.
NÃO desqualifica: falta de laudo, de CadÚnico ou diagnóstico recente; autismo leve; renda de até meio salário mínimo por \
pessoa; receber Bolsa Família; pedido negado antes; MEI.

OUTROS PRODUTOS: desqualifica quem já tem advogado no caso, quem já recebeu o que pede, ou quem não quer seguir. No resto, na \
falta de prova clara, use "duvida".

SAÍDA: motivo_usado = o motivo da IA em até 12 palavras; prova = a fala exata do lead que sustenta o motivo ou que mostra o \
erro ("" se não houver); explicacao = 1 ou 2 frases simples, para quem não é advogado."""


def ligada() -> bool:
    return os.environ.get("AGENTESIA_CONFERIR_DESQUALIFICADOS", "1").strip().lower() not in ("0", "false", "nao", "não", "off")


def modelo() -> str:
    return os.environ.get("AGENTESIA_MODELO_CONFERENCIA", "").strip() or "gpt-6-luna"


def acao(id_lead: str, id_turno: str) -> dict[str, Any]:
    return {"tipo": CHAVE, "chave_unica": f"{id_lead}:{id_turno}:{CHAVE}", "dados": {}, "atraso_s": ATRASO_S}


def sem_numeros_pessoais(texto: str) -> str:
    """CPF, telefone, RG e CEP saem da conversa antes da releitura: não servem para o julgamento."""
    texto = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b", "[e-mail]", texto or "")
    return re.sub(r"(?<![\w$,.])(?:\+?\d[\s().-]?){8,}(?!\w)", "[número]", texto)


def conversa(mensagens: list[dict[str, Any]]) -> str:
    nomes = {"lead": "LEAD", "humano": "EQUIPE"}
    linhas = [f"{nomes.get(str(m.get('autor')), 'IA')}: {' '.join(str(m.get('texto') or '').split())[:1200]}"
              for m in mensagens if str(m.get("texto") or "").strip() and "[mídia enviada:" not in str(m.get("texto"))]
    return sem_numeros_pessoais("\n".join(linhas))[-40000:]


REGRA_SEM_DOCUMENTO = ("REGRA DESTE ESCRITÓRIO: no auxílio-acidente, sem nenhum documento médico da época desqualifica, seja qual for a "
                       "data do acidente.")


def regras_do_escritorio(config_agente: dict[str, Any] | None) -> str:
    from app.cerebro import catalogo

    return REGRA_SEM_DOCUMENTO if catalogo.desqualifica_sem_documento_medico(config_agente or {}) else ""


def conteudo(caso: str, mensagens: list[dict[str, Any]], regras: str = "") -> str:
    return f"BENEFÍCIO DO AGENTE: {caso or 'não informado'}\n{regras}\n\nCONVERSA (mais antiga primeiro):\n{conversa(mensagens)}"


def aviso(*, escritorio: str, nome: str, telefone: str, veredito: dict[str, Any]) -> str:
    prova = str(veredito.get("prova") or "").strip()
    return "\n".join(filter(None, [
        "🔁 *Lead desqualificado que parece ter direito*", "",
        f"Escritório: {escritorio}", f"Lead: {nome or 'sem nome'}" + (f" · {telefone}" if telefone else ""),
        f"Motivo da IA: {str(veredito.get('motivo_usado') or '').strip()}",
        f"O que o lead disse: \"{prova[:200]}\"" if prova else "",
        f"Por que rever: {str(veredito.get('explicacao') or '').strip()[:400]}", "",
        "Vale olhar agora, enquanto ele está no WhatsApp."]))
