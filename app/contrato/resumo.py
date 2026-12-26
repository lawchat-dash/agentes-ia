"""Resumo da conversa quando o contrato é assinado (o "R1-R11" do fluxo CONTRATO ASSINADO do n8n). Puro.

Configuração, da mais forte para a mais fraca (como a contrato_resumo_config do n8n: a linha do agente vale mais que a
do cliente):
  1. agente: agentesia_agentes.config.contrato.resumo = {ligado, prompt, modelo, no_aviso} (tela Ferramentas >
     Resumo de contrato); o formato antigo config.resumo_contrato = {ativo, ...} ainda vale quando o novo não existe
  2. escritório: agentesia_integracoes(zapsign).config.resumo = {ativo, prompt, modelo, no_aviso}
  3. padrão de fábrica: o prompt do produto ("RESUMO PÓS-CONTRATO" do Auxílio-Acidente, ou o geral), gpt-6-luna, ligado
Prompt vazio herda o de baixo. `no_aviso` (padrão ligado, como no n8n) põe o resumo no aviso "contrato assinado" à
equipe (WhatsApp): o aviso espera o resumo (ou a falha dele).
"""

from __future__ import annotations

from typing import Any

MODELO_PADRAO = "gpt-6-luna"
LIMITE_CARACTERES = 6000
TITULO_NOTA = "📄 Contrato Assinado!"
FIM_NOTA = "Acompanhar lead pois gerou contrato!!"
PAPEL_IA = "contrato_resumo"                 # papel em agentesia_chamadas_ia (consumo e créditos)

# Os roteiros de fábrica, um por produto, ficam na biblioteca (app/contrato/resumo_modelos.py). O do Auxílio-Acidente
# é o "RESUMO PÓS-CONTRATO" do fluxo CONTRATO ASSINADO do n8n; os outros seguem a mesma estrutura, montados do SDR.
from app.contrato.resumo_modelos import PROMPT_AUXILIO_ACIDENTE, PROMPT_GERAL, texto_do  # noqa: E402

PROMPT_PADRAO = PROMPT_AUXILIO_ACIDENTE

# Aviso "contrato assinado" à equipe quando o escritório não escreveu um modelo próprio (o alerta do n8n).
MODELO_AVISO_ASSINADO = """📄 *Contrato Assinado!*

👤 *Cliente:* {{nome}}
📞 *Telefone de contato:* {{telefone}}
🔗 *Link do Chat:* {{link_conversa}}

📂 *Caso:* {{caso}}

{{resumo}}

🚀 *Vamos pra cima!* 💙"""


def _bloco(config: Any) -> dict[str, Any]:
    return config if isinstance(config, dict) else {}


def prompt_padrao(caso: str | None = None) -> str:
    """O roteiro de fábrica do produto (biblioteca resumo_modelos): Auxílio-Acidente, BPC, Salário-Maternidade ou o geral."""
    return texto_do(caso)


def bloco_do_agente(config_agente: dict[str, Any] | None) -> dict[str, Any]:
    """A configuração do resumo salva no agente, no formato novo {ligado, prompt, modelo, no_aviso}."""
    config_agente = config_agente or {}
    novo = _bloco(_bloco(config_agente.get("contrato")).get("resumo"))
    if novo:
        return novo
    antigo = _bloco(config_agente.get("resumo_contrato"))
    convertido = {k: v for k, v in antigo.items() if k != "ativo"}
    if "ativo" in antigo:
        convertido["ligado"] = antigo["ativo"]
    return convertido


# Nomes que não dizem o benefício: o agente do catálogo carrega como "Produto do catálogo" (app/cerebro/catalogo.py) e
# grava produto = 'catalogo'. Antes o aviso e a nota saíam com "📂 Caso: Produto do catálogo" e "Produto: catalogo".
_NOMES_GENERICOS = {"catalogo", "catálogo", "produto do catálogo", "produto do catalogo", "proprio", "próprio"}


def _nome_do_slug(slug: Any) -> str:
    texto = " ".join(str(slug or "").replace("-", " ").replace("_", " ").split())
    return texto[:1].upper() + texto[1:]


def nome_do_caso(produto: str | None, config_agente: dict[str, Any] | None, nome_biblioteca: str | None = None) -> str:
    """O benefício do agente (📂 Caso: ...), para a nota e o aviso.

    Agente do catálogo: o nome do produto da biblioteca (nome_biblioteca, ver nome_da_biblioteca), senão o nome ou o
    slug guardados no config.catalogo. Nunca o nome genérico."""
    nome = ""
    try:
        from app.cerebro import produto as produtos
        nome = str(produtos.carregar(produto, config_agente or {}).nome or "").strip()
    except Exception:                                    # produto sem definição válida
        nome = ""
    if not nome or nome.lower() in _NOMES_GENERICOS:
        bloco = _bloco((config_agente or {}).get("catalogo"))
        nome = (str(nome_biblioteca or "").strip() or str(bloco.get("nome") or "").strip()
                or _nome_do_slug(bloco.get("slug")))
    reserva = "" if str(produto or "").lower() in _NOMES_GENERICOS else _nome_do_slug(produto)
    return nome or reserva or "não informado"


async def nome_da_biblioteca(conexao: Any, config_agente: dict[str, Any] | None) -> str | None:
    """Nome do produto da biblioteca do agente do catálogo (config.catalogo.id_produto_biblioteca). Falha = None."""
    id_produto = _bloco(_bloco(config_agente).get("catalogo")).get("id_produto_biblioteca")
    if not id_produto:
        return None
    try:
        nome = await conexao.fetchval("select nome from agentesia_biblioteca_produtos where id::text = $1", str(id_produto))
    except Exception:                                    # o nome é um enfeite: nunca derruba a nota ou o aviso
        return None
    return str(nome).strip() or None if nome else None


def configuracao(config_agente: dict[str, Any] | None, config_zapsign: dict[str, Any] | None,
                 caso: str | None = None) -> dict[str, Any]:
    """{ativo, prompt, modelo, no_aviso, origem}: origem = agente | escritorio | padrao (de onde veio o prompt)."""
    agente = bloco_do_agente(config_agente)
    escritorio = _bloco((config_zapsign or {}).get("resumo"))
    ativo = agente.get("ligado") if agente.get("ligado") is not None else escritorio.get("ativo", True)
    prompt, origem = prompt_padrao(caso), "padrao"
    if str(escritorio.get("prompt") or "").strip():
        prompt, origem = str(escritorio["prompt"]).strip(), "escritorio"
    if str(agente.get("prompt") or "").strip():
        prompt, origem = str(agente["prompt"]).strip(), "agente"
    no_aviso = agente.get("no_aviso") if agente.get("no_aviso") is not None else escritorio.get("no_aviso", True)
    from app.cerebro import salario_minimo

    return {"ativo": bool(ativo), "prompt": salario_minimo.atualizar(prompt), "modelo": MODELO_PADRAO,
            "no_aviso": bool(no_aviso), "origem": origem}


ESQUEMA_RESUMO = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "resumo_caso": {"type": "string", "description": "A linha (ou linhas) do 'Resumo do caso', no formato do roteiro, sem o título."},
        "qualidade": {"type": "string", "description": "'Alta', 'Média' ou 'Baixa' — breve justificativa (sem o título)."},
        "potencial": {"type": "string", "description": "O potencial retorno, em uma ou duas frases (sem o título)."},
    },
    "required": ["resumo_caso", "qualidade", "potencial"],
}
_TITULOS = ("📄 Resumo do caso:", "📊 Qualidade do contrato:", "💰 Potencial retorno:")


def montar_resumo(dados: dict[str, Any] | None) -> str:
    """O resumo SEMPRE no formato do roteiro (dono, 18/12: "o resumo do contrato na notificação vem dessa forma"):
    📄 Resumo do caso / 📊 Qualidade do contrato / 💰 Potencial retorno. Antes a IA devolvia um texto livre e às vezes
    só a primeira linha. Aceita o formato antigo ({resumo}) para não quebrar roteiro próprio."""
    dados = dados or {}
    if not any(str(dados.get(k) or "").strip() for k in ("resumo_caso", "qualidade", "potencial")):
        return limpar_resumo(dados.get("resumo"))
    partes = []
    for titulo, chave in zip(_TITULOS, ("resumo_caso", "qualidade", "potencial")):
        valor = limpar_resumo(dados.get(chave))
        for t in _TITULOS:                                   # a IA às vezes repete o título dentro do campo
            valor = valor.replace(t, "").replace(t.split(" ", 1)[1], "").strip()
        if valor:
            partes.append(f"{titulo}\n{valor}")
    return "\n\n".join(partes)[:LIMITE_CARACTERES]


def limpar_resumo(texto: Any) -> str:
    """O resumo como vai para a nota, o card e o aviso: sem as cercas ``` que os roteiros usam para mostrar o formato."""
    linhas = [l for l in str(texto or "").splitlines() if not l.strip().startswith("```")]
    return "\n".join(linhas).strip()[:LIMITE_CARACTERES]


def conversa_para_resumo(mensagens: list[dict[str, Any]]) -> str:
    """Mensagens (mais antiga primeiro) em 'Cliente:'/'Atendente:'; longa demais fica com o final (onde estão os dados)."""
    linhas = [f"{'Cliente' if m.get('autor') == 'lead' else 'Atendente'}: {' '.join(str(m.get('texto') or '').split())}"
              for m in mensagens if str(m.get("texto") or "").strip()]
    return "\n".join(linhas)[-60000:]


def nota(resumo: str | None, caso: str | None = None, avisos: list[str] | None = None) -> str:
    """A nota do contrato assinado no atendimento: '📄 Contrato Assinado!', o caso, o resumo (quando houver), os alertas
    (versão substituída, assinatura confirmada pela verificação...) e o 'Acompanhar lead'."""
    partes = [TITULO_NOTA]
    if caso:
        partes.append(f"📂 Caso: {caso}")
    if str(resumo or "").strip():
        partes.append(str(resumo).strip())
    partes += [a for a in avisos or [] if a]
    partes.append(FIM_NOTA)
    return "\n\n".join(partes)


def descricao_do_card(descricao_base: str | None, resumo: str, titulo: str = TITULO_NOTA) -> str:
    """Descrição do card no CRM: a de sempre (origem do lead) + o resumo (a Helena corta em 4000)."""
    partes = [p for p in (str(descricao_base or "").strip(), f"{titulo}\n\n{resumo}") if p]
    return "\n\n".join(partes)[:4000]


def com_resumo_no_aviso(texto_aviso: str, resumo: str | None) -> str:
    """O aviso à equipe com o resumo no fim (quando o modelo do aviso não usa {resumo} sozinho)."""
    if not resumo:
        return texto_aviso
    return f"{texto_aviso.rstrip()}\n\n{resumo.strip()}"[:4000]
